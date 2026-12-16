"""The limits a passkey's answer is held to before fido2 reads it (app.core.passkeys, `_within_limits`).

Each part fido2 reads is base64url text of at most `MAX_ANSWER_PART_CHARACTERS`, and an attestation object is a map
whose fields are the types WebAuthn gives them. Anything else is the one unreadable refusal, 400 and its sentence,
before fido2 reads any of the answer. No database: the sign-in route refuses such an answer before its first query,
and the ceremonies themselves are tests/test_passkeys_db.py.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import struct
import time
import tracemalloc
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fido2 import cbor
from fido2.webauthn import AuthenticationResponse, RegistrationResponse

from app.core import passkeys
from tests.soft_passkey import SoftPasskey, b64, unb64

HOST = "inspect.example.com"
ORIGIN = f"https://{HOST}"
MIB = 1024 * 1024
_UP_UV, _ED = 0x05, 0x80
# A part sent as something other than text: a number, a fraction, a flag, a list, an object.
NOT_TEXT = [64 * MIB, 2.5, True, ["AAAA"], {"AAAA": "AAAA"}]
SIGN_IN_PATHS = [
    ("rawId",),
    ("id",),
    ("type",),
    ("response", "clientDataJSON"),
    ("response", "authenticatorData"),
    ("response", "signature"),
    ("response", "userHandle"),
]
REGISTRATION_PATHS = [("rawId",), ("id",), ("type",), ("response", "clientDataJSON"), ("response", "attestationObject")]


def _challenge() -> str:
    return b64(os.urandom(32))


def sign_in_answer(key: SoftPasskey | None = None) -> dict[str, Any]:
    """A sign-in answer as a browser writes one, user handle included."""
    key = key or SoftPasskey()
    return key.get({"challenge": _challenge(), "rpId": HOST}, origin=ORIGIN, user_handle=b"account-id")


def registration_answer(key: SoftPasskey | None = None) -> dict[str, Any]:
    key = key or SoftPasskey()
    return key.create({"challenge": _challenge(), "rp": {"id": HOST}, "user": {"id": b64(b"account-id")}}, origin=ORIGIN)


def _with(answer: dict[str, Any], path: tuple[str, ...], value: object) -> dict[str, Any]:
    """The answer with one part replaced; with `id` too when the part is `rawId`, which fido2 compares it against."""
    changed = json.loads(json.dumps(answer))
    *parents, last = path
    target = changed
    for key in parents:
        target = target[key]
    target[last] = value
    if path == ("rawId",):
        changed.pop("id", None)
    return changed


def _kind(answer: dict[str, Any]) -> type[AuthenticationResponse] | type[RegistrationResponse]:
    return RegistrationResponse if "attestationObject" in answer["response"] else AuthenticationResponse


@pytest.fixture
def handed_to_fido2(monkeypatch) -> list[object]:
    """Every answer fido2's `from_dict` is handed, and every byte string its CBOR reader starts on."""
    handed: list[object] = []
    for kind in (AuthenticationResponse, RegistrationResponse):
        real = kind.from_dict.__func__

        def spy(cls, data, real=real):
            handed.append(data)
            return real(cls, data)

        monkeypatch.setattr(kind, "from_dict", classmethod(spy))
    real_decode_from = cbor.decode_from

    def decode_from(data):
        handed.append(bytes(data[:8]))
        return real_decode_from(data)

    monkeypatch.setattr(cbor, "decode_from", decode_from)
    return handed


def _refused(answer: dict[str, Any]) -> passkeys.PasskeyRefused:
    with pytest.raises(passkeys.PasskeyRefused) as refused:
        passkeys._parse(_kind(answer), answer)
    return refused.value


def _is_unreadable(refused: passkeys.PasskeyRefused) -> bool:
    return (refused.status, refused.detail, refused.reason) == (400, passkeys.UNREADABLE, "unreadable")


# --- what a browser sends is read as before ---------------------------------------------------------------------------


def test_a_browsers_sign_in_answer_is_read_as_it_was_sent() -> None:
    sent = sign_in_answer()
    answer = passkeys._parse(AuthenticationResponse, sent)
    assert answer.raw_id == unb64(sent["rawId"])
    assert answer.response.signature == unb64(sent["response"]["signature"])
    assert answer.response.user_handle == b"account-id"
    assert answer.response.client_data.origin == ORIGIN


def test_a_browsers_registration_answer_is_read_as_it_was_sent() -> None:
    key = SoftPasskey(credential_id=os.urandom(passkeys.MAX_CREDENTIAL_ID_BYTES))
    sent = registration_answer(key)
    answer = passkeys._parse(RegistrationResponse, sent)
    assert answer.raw_id == key.credential_id
    assert answer.response.attestation_object.auth_data.credential_data.credential_id == key.credential_id


def test_a_sign_in_answer_with_no_user_handle_or_id_is_read() -> None:
    sent = sign_in_answer()
    sent.pop("id")
    sent["response"]["userHandle"] = None
    assert passkeys._parse(AuthenticationResponse, sent).response.user_handle is None
    del sent["response"]["userHandle"]
    assert passkeys._parse(AuthenticationResponse, sent).response.user_handle is None


def test_the_parts_nothing_reads_are_not_handed_on(handed_to_fido2) -> None:
    sent = registration_answer()
    sent["clientExtensionResults"] = {"credProps": {"rk": True}, "anything": [1, 2, 3]}
    sent["response"]["publicKey"] = b64(b"key")
    passkeys._parse(RegistrationResponse, sent)
    (whole,) = [item for item in handed_to_fido2 if isinstance(item, dict)]
    assert set(whole) == {"id", "rawId", "type", "response"}
    assert set(whole["response"]) == {"clientDataJSON", "attestationObject"}


def test_a_credential_id_a_little_past_1023_bytes_still_meets_its_own_sentence() -> None:
    """The limit is far above WebAuthn's 1,023 bytes, so a 1,024-byte id is read, and finish_registration answers it
    with `too_long`'s sentence rather than the unreadable one."""
    key = SoftPasskey(credential_id=os.urandom(passkeys.MAX_CREDENTIAL_ID_BYTES + 1))
    assert len(passkeys._parse(RegistrationResponse, registration_answer(key)).raw_id) == 1024


def test_the_limit_is_16_kib_decoded_and_its_base64_length_in_characters() -> None:
    assert passkeys.MAX_ANSWER_PART_BYTES == 16 * 1024
    longest = b64(os.urandom(passkeys.MAX_ANSWER_PART_BYTES))
    assert len(longest) <= len(longest + "==") == passkeys.MAX_ANSWER_PART_CHARACTERS


# --- a part that is not text ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", NOT_TEXT, ids=lambda value: type(value).__name__)
@pytest.mark.parametrize("path", SIGN_IN_PATHS, ids=".".join)
def test_a_sign_in_answers_part_that_is_not_text_is_unreadable_before_fido2_reads_it(handed_to_fido2, path, value) -> None:
    assert _is_unreadable(_refused(_with(sign_in_answer(), path, value)))
    assert handed_to_fido2 == []


@pytest.mark.parametrize("value", NOT_TEXT, ids=lambda value: type(value).__name__)
@pytest.mark.parametrize("path", REGISTRATION_PATHS, ids=".".join)
def test_a_registration_answers_part_that_is_not_text_is_unreadable_before_fido2_reads_it(handed_to_fido2, path, value) -> None:
    assert _is_unreadable(_refused(_with(registration_answer(), path, value)))
    assert handed_to_fido2 == []


@pytest.mark.parametrize("credential", [[], "answer", 7, {"rawId": "AAAA"}, {"rawId": "AAAA", "response": "AAAA"}])
def test_an_answer_that_is_not_an_object_with_a_response_object_is_unreadable(handed_to_fido2, credential) -> None:
    with pytest.raises(passkeys.PasskeyRefused) as refused:
        passkeys._parse(AuthenticationResponse, credential)
    assert _is_unreadable(refused.value)
    assert handed_to_fido2 == []


@pytest.mark.parametrize(
    ("make", "path"),
    [
        (sign_in_answer, ("rawId",)),
        (sign_in_answer, ("response", "clientDataJSON")),
        (sign_in_answer, ("response", "authenticatorData")),
        (sign_in_answer, ("response", "signature")),
        (sign_in_answer, ("response", "userHandle")),
        (registration_answer, ("rawId",)),
        (registration_answer, ("response", "attestationObject")),
    ],
    ids=lambda item: ".".join(item) if isinstance(item, tuple) else item.__name__,
)
def test_a_number_where_text_belongs_is_refused_as_the_number_it_is(make, path) -> None:
    """Refused as it stands: nothing the size of the number is made on the way to the refusal."""
    answer = _with(make(), path, 64 * MIB)
    tracemalloc.start()
    try:
        refused = _refused(answer)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert _is_unreadable(refused)
    assert peak < MIB, f"{peak:,} bytes held on the way to the refusal"


# --- a part past the limit ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [p for p in SIGN_IN_PATHS if p != ("type",)], ids=".".join)
def test_a_sign_in_answers_part_past_the_limit_is_unreadable_and_none_of_it_is_decoded(handed_to_fido2, path) -> None:
    past = "A" * (passkeys.MAX_ANSWER_PART_CHARACTERS + 4)
    assert _is_unreadable(_refused(_with(sign_in_answer(), path, past)))
    assert handed_to_fido2 == []


@pytest.mark.parametrize("path", [("rawId",), ("response", "clientDataJSON"), ("response", "attestationObject")], ids=".".join)
def test_a_registration_answers_part_past_the_limit_is_unreadable_and_none_of_it_is_decoded(handed_to_fido2, path) -> None:
    past = "A" * (passkeys.MAX_ANSWER_PART_CHARACTERS + 4)
    assert _is_unreadable(_refused(_with(registration_answer(), path, past)))
    assert handed_to_fido2 == []


def _authenticator_data_at_the_limit(more: int = 0) -> bytes:
    """Authenticator data MAX_ANSWER_PART_BYTES long, plus `more`: the header with extension data flagged, then a CBOR
    array of one-byte elements filling the rest, the largest count of CBOR values a part of that size can hold."""
    header = hashlib.sha256(HOST.encode()).digest() + struct.pack(">BI", _UP_UV | _ED, 0)
    count = passkeys.MAX_ANSWER_PART_BYTES + more - len(header) - 5
    data = header + b"\x9a" + struct.pack(">I", count) + b"\0" * count
    assert len(data) == passkeys.MAX_ANSWER_PART_BYTES + more
    return data


def test_authenticator_data_at_the_limit_is_read_and_in_well_under_a_second(handed_to_fido2) -> None:
    answer = _with(sign_in_answer(), ("response", "authenticatorData"), b64(_authenticator_data_at_the_limit()))
    started = time.perf_counter()
    parsed = passkeys._parse(AuthenticationResponse, answer)
    elapsed = time.perf_counter() - started
    assert len(parsed.response.authenticator_data.extensions) == passkeys.MAX_ANSWER_PART_BYTES - 42
    assert handed_to_fido2, "an answer within the limits is handed to fido2"
    assert elapsed < 1, f"{elapsed:.3f} s to read {passkeys.MAX_ANSWER_PART_BYTES:,} bytes of authenticator data"


def test_authenticator_data_whose_text_is_past_the_limit_is_unreadable(handed_to_fido2) -> None:
    """Three bytes more is the first length whose unpadded text is longer than the limit's padded one; the same answer
    would otherwise be read, as the one at the limit is."""
    answer = _with(sign_in_answer(), ("response", "authenticatorData"), b64(_authenticator_data_at_the_limit(more=3)))
    assert len(answer["response"]["authenticatorData"]) > passkeys.MAX_ANSWER_PART_CHARACTERS
    assert _is_unreadable(_refused(answer))
    assert handed_to_fido2 == []


# --- the attestation object's fields --------------------------------------------------------------------------------


def _attestation(**fields: object) -> str:
    good = cbor.decode(unb64(registration_answer()["response"]["attestationObject"]))
    return b64(cbor.encode({**good, **fields}))


@pytest.mark.parametrize(
    "attestation_object",
    [
        pytest.param(_attestation(authData=64 * MIB), id="authData-number"),
        pytest.param(_attestation(authData="bytes as text"), id="authData-text"),
        pytest.param(_attestation(authData=[1, 2, 3]), id="authData-list"),
        pytest.param(_attestation(fmt=7), id="fmt-number"),
        pytest.param(_attestation(attStmt=[]), id="attStmt-list"),
        pytest.param(b64(cbor.encode([1, 2, 3])), id="a-list"),
        pytest.param(b64(b"\xff\xff"), id="not-cbor"),
        pytest.param("!!!!", id="not-base64"),
    ],
)
def test_an_attestation_object_whose_fields_are_not_their_types_is_unreadable_before_fido2_reads_it(
    monkeypatch, attestation_object
) -> None:
    handed: list[object] = []
    real = RegistrationResponse.from_dict.__func__
    monkeypatch.setattr(RegistrationResponse, "from_dict", classmethod(lambda cls, data: handed.append(data) or real(cls, data)))
    answer = _with(registration_answer(), ("response", "attestationObject"), attestation_object)
    tracemalloc.start()
    try:
        refused = _refused(answer)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert _is_unreadable(refused)
    assert handed == []
    assert peak < MIB, f"{peak:,} bytes held on the way to the refusal"


# --- what the refusal says, and where --------------------------------------------------------------------------------


def test_the_debug_line_names_the_part_and_the_route_keeps_the_reason(caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="app.core.passkeys")
    _refused(_with(sign_in_answer(), ("response", "authenticatorData"), 5))
    _refused(_with(sign_in_answer(), ("response", "clientDataJSON"), b64(b"not json")))
    lines = [record for record in caplog.records if record.getMessage() == "passkey answer unreadable"]
    assert [(line.levelno, getattr(line, "part", None)) for line in lines] == [
        (logging.DEBUG, "response.authenticatorData"),
        (logging.DEBUG, None),
    ]
    assert lines[1].error


class _NoDatabase:
    """The sign-in route's session, which an unreadable answer is refused before it uses."""

    async def rollback(self) -> None:
        return None

    def __getattr__(self, name: str):
        raise AssertionError(f"the session was used for {name} before the answer was read")


async def test_the_sign_in_route_answers_400_with_the_sentence_before_its_first_query(monkeypatch, handed_to_fido2) -> None:
    """The route as a browser reaches it, with a session that fails any use: the answer is refused first."""
    from app.api import passkeys as route
    from app.core import audit
    from app.core.database import get_db

    # The records as the audit trail is handed them, kept here rather than in a file.
    recorded: list[dict] = []
    trail = logging.getLogger("tests.passkey_answer_limits.trail")
    trail.handlers, trail.propagate = [logging.Handler()], False
    trail.handlers[0].emit = lambda record: recorded.append(json.loads(record.getMessage()))
    trail.setLevel(logging.INFO)
    monkeypatch.setattr(audit, "_audit_logger", lambda tenant_key: trail)
    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[get_db] = _NoDatabase
    sent = _with(sign_in_answer(), ("rawId",), 64 * MIB)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        tracemalloc.start()
        try:
            answered = await client.post("/api/auth/login/passkey", json={"credential": sent})
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert (answered.status_code, answered.json()["detail"]) == (400, passkeys.UNREADABLE)
    assert handed_to_fido2 == []
    assert [(record["action"], record["metadata"]["reason"]) for record in recorded] == [("auth.passkey.refused", "unreadable")]
    assert peak < 8 * MIB, f"{peak:,} bytes held on the way to the refusal"
