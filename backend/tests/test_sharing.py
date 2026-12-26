"""The exchange half of docs/data-sharing.md, tested without a database: response
semantics against a plain settings object, transport behavior against a mock
endpoint, and the due-ness rule as pure time arithmetic. Snapshot assembly is SQL and is
exercised against the live schema by the preview endpoint instead — except for the shape
of the rows the builder wraps around those query results, which is contract and is pinned
here (#231) against a stub session."""

from __future__ import annotations

import asyncio
import gzip
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from app.core import sharing
from app.core.sharing import _due, apply_response, post_exchange
from app.models.schema import DataSharingSettings


def _row(tier: str = "reveal") -> DataSharingSettings:
    row = DataSharingSettings()
    row.tier = tier
    row.submission_uuid = uuid.uuid4()
    row.pending_reveal_keys = []
    return row


# --- the consent default ----------------------------------------------------------
#
# The database-backed half of this property — what a real INITIAL_ADMIN_* install ends
# up sharing, and what the wizard records — is in test_sharing_consent_db.py. These two
# need no database and so run in every lane, which is the point: they are the cheapest
# possible tripwire on a default that must never drift back.


def test_an_unanswered_install_defaults_to_off() -> None:
    """The regression guard. Sharing must be something an operator turned on, so the
    tier a row is born with is `off` — an absent or freshly-materialized row is an
    install nobody has answered for, and this used to be `reveal`, the most permissive
    tier. Anything that flips this literal back re-opens the finding: bootstrap through
    INITIAL_ADMIN_* never renders the wizard, so on that path a permissive default is
    egress of employee device inventory that nobody was ever asked about.
    """
    assert DataSharingSettings.__table__.c.tier.default.arg == "off"


def test_a_setup_request_that_omits_the_choice_does_not_share() -> None:
    """The wire's own fail-safe. An older UI build, or somebody's script written
    against last month's API, sends no sharing field at all; the answer to a question
    that was never asked is no."""
    from app.schemas.auth import SetupRequest

    payload = SetupRequest(
        claim_token="t",
        email="admin@example.com",
        display_name="Admin",
        password="correct-horse-battery",
    )
    assert payload.share_community_data is False


# --- apply_response ---------------------------------------------------------------


def test_reveal_requests_are_never_stored_while_reveals_are_paused() -> None:
    """#624: "Suppress/clear pending reveal replies in v2". A stored request would be
    answered in plaintext by the next exchange, so none is stored, at the `reveal` tier
    either; one an older build queued is dropped; and the tier stays what was chosen."""
    row = _row("reveal")
    row.pending_reveal_keys = ["v1:aa"]
    apply_response(row, {"reveal_requests": ["v1:bb", "v1:cc"]})
    assert row.pending_reveal_keys == []
    assert row.tier == "reveal"


def test_keys_tier_never_stores_requests() -> None:
    """The tier is the client-side enforcement of "never answers reveals" — a server
    request must not be able to queue one anyway."""
    row = _row("keys")
    apply_response(row, {"reveal_requests": ["v1:aa"]})
    assert row.pending_reveal_keys == []


def test_answered_requests_are_cleared_by_an_empty_response() -> None:
    row = _row("reveal")
    row.pending_reveal_keys = ["v1:aa"]
    apply_response(row, {})
    assert row.pending_reveal_keys == []


def test_revoke_flips_the_tier_off() -> None:
    """The server-side kill switch: stop sharing until an admin re-consents."""
    row = _row("reveal")
    row.pending_reveal_keys = ["v1:aa"]
    apply_response(row, {"revoke": True, "reveal_requests": ["v1:bb"]})
    assert row.tier == "off"
    assert row.pending_reveal_keys == []


def test_unknown_fields_and_garbage_are_ignored() -> None:
    """A collector answering {} — or a future server speaking a richer v1 — is a
    valid peer; nothing in the response may be load-bearing."""
    row = _row("reveal")
    apply_response(row, {"verdicts": [{"whatever": 1}], "future_field": True, "reveal_requests": "not-a-list"})
    assert row.tier == "reveal"
    assert row.pending_reveal_keys == []


# --- post_exchange ----------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sharing, "_RETRY_DELAYS", (0, 0, 0))


@pytest.mark.asyncio
async def test_successful_exchange_returns_the_response_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"contract": "v1", "reveal_requests": []})

    result = await post_exchange({"contract": "v1"}, transport=httpx.MockTransport(handler))
    assert result.response == {"contract": "v1", "reveal_requests": []}
    # Nothing was given up to earn that 200, and the share log must be able to say so.
    assert result.reveals_shed is False


@pytest.mark.asyncio
async def test_413_sheds_the_reveals_and_resends_the_same_snapshot() -> None:
    """The contract's 413 rule, as implemented: the reveals are shed and the snapshot
    is resent byte-for-byte. Nothing halves the snapshot — docs/data-sharing.md used
    to say it did (INSPECT-0083), and this is the shape it now describes."""
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content)
        seen.append(body)
        if body["reveals"]:
            return httpx.Response(413)
        return httpx.Response(200, json={})

    snapshot = {"apps": [{"title": "v1:aa", "full": "v1:bb", "count": 2}]}
    result = await post_exchange(
        {"contract": "v1", "snapshot": snapshot, "reveals": [{"title": "v1:aa"}]},
        transport=httpx.MockTransport(handler),
    )
    assert result.response == {}
    assert [bool(b["reveals"]) for b in seen] == [True, False]
    # The snapshot is untouched by the shed: only the reveals were given up.
    assert [b["snapshot"] for b in seen] == [snapshot, snapshot]


@pytest.mark.asyncio
async def test_a_shed_is_reported_to_the_caller() -> None:
    """A 200 to a reveal-less retry is byte-identical to a 200 to the whole
    submission, so the response cannot carry this — the result object does, and the
    share log row is the thing that would otherwise overclaim."""

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        return httpx.Response(413 if json.loads(request.content)["reveals"] else 200, json={})

    result = await post_exchange(
        {"contract": "v1", "reveals": [{"title": "v1:aa"}]},
        transport=httpx.MockTransport(handler),
    )
    assert result.reveals_shed is True


@pytest.mark.asyncio
async def test_413_sheds_the_promotions_with_the_reveals_and_says_which() -> None:
    """Promoted applications (#793) are plaintext beside the snapshot, like reveals, so a 413
    gives them up in the same step and the retry is the snapshot alone. The result names what
    was shed separately: a day that lost its promotions is not a day that lost reveals."""
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content)
        seen.append(body)
        return httpx.Response(413 if "promotions" in body else 200, json={})

    snapshot = {"apps": [{"title": "v1:aa", "full": "v1:bb", "count": 2}]}
    result = await post_exchange(
        {"contract": "v1", "snapshot": snapshot, "reveals": [], "promotions": [{"title": "v1:aa", "app_name": "A"}]},
        transport=httpx.MockTransport(handler),
    )
    # Absent on the retry, never an empty list: the body is the one a build without the area sends.
    assert seen[1] == {"contract": "v1", "snapshot": snapshot, "reveals": []}
    assert (result.promotions_shed, result.reveals_shed) == (True, False)


@pytest.mark.asyncio
async def test_a_413_against_a_reveal_less_body_is_an_ordinary_failure() -> None:
    """The container has nothing left to give up, which is why the contract requires
    the server never to 413 a reveal-less snapshot: the run burns its remaining
    attempts and the day is lost rather than degraded."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(413)

    with pytest.raises(httpx.HTTPError):
        await post_exchange(
            {"contract": "v1", "reveals": [{"title": "v1:aa"}]},
            transport=httpx.MockTransport(handler),
        )
    # Four attempts total: the shed consumes one of them rather than adding a fifth.
    assert calls == 4


@pytest.mark.asyncio
async def test_persistent_failure_raises_after_the_delays() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    with pytest.raises(httpx.HTTPError):
        await post_exchange({"contract": "v1"}, transport=httpx.MockTransport(handler))
    assert calls == 4  # the initial attempt plus one per delay


@pytest.mark.asyncio
async def test_a_200_that_is_not_json_is_a_failed_attempt_not_an_escape() -> None:
    """A captive portal or a misconfigured CDN answering 200 text/html. The decode
    error is a ValueError, not an httpx.HTTPError, so it used to sail past the retry
    loop and out of run_exchange before the share-log row was written. It is a
    failed attempt like any other now: retried, then raised to the caller to log."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, text="<html>Sign in to the guest network</html>")

    with pytest.raises(ValueError):
        await post_exchange({"contract": "v1"}, transport=httpx.MockTransport(handler))
    assert calls == 4


# --- how much of an answer is read ------------------------------------------------
#
# Over a real connection: a mock transport's answer is in memory before the code under test
# sees it, so it cannot show what was left unread.

LIMIT = 64 * 1024


@asynccontextmanager
async def _collector(monkeypatch: pytest.MonkeyPatch, head: bytes, *pieces: bytes) -> AsyncIterator[list[int]]:
    """A collector on a loopback port that answers every request with `head`, then `pieces`
    for as long as it is read. Yields how many bytes of body each connection could write."""
    from app.core.config import settings as app_settings

    monkeypatch.setattr(sharing, "_MAX_ANSWER_BYTES", LIMIT)
    monkeypatch.setattr(sharing, "_RETRY_DELAYS", ())
    written: list[int] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        at = len(written)
        written.append(0)
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            assert b"accept-encoding: identity\r\n" in request.lower()
            await reader.readexactly(len(b'{"contract":"v1"}'))
            writer.write(b"HTTP/1.1 " + head + b"\r\nConnection: close\r\n\r\n")
            for piece in pieces:
                writer.write(piece)
                await writer.drain()
                written[at] += len(piece)
        except ConnectionError:
            pass
        finally:
            writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(app_settings, "sharing_endpoint", f"http://127.0.0.1:{port}/v1/exchange")
        yield written


@pytest.mark.asyncio
async def test_an_answer_is_read_up_to_the_limit_and_no_further(monkeypatch) -> None:
    whole = b'"' + b"a" * (LIMIT - 2) + b'"'
    async with _collector(monkeypatch, b"200 OK", whole[:1000], whole[1000:]):
        assert len((await post_exchange({"contract": "v1"})).response) == LIMIT - 2

    async with _collector(monkeypatch, b"200 OK", whole, b" "):
        with pytest.raises(sharing.AnswerTooLarge):
            await post_exchange({"contract": "v1"})


@pytest.mark.asyncio
async def test_an_endless_answer_is_dropped_where_it_passes_the_limit(monkeypatch) -> None:
    """Dropped, not read and then measured: the collector cannot get the rest of it out."""
    pieces = [b" " * LIMIT] * 1000
    async with _collector(monkeypatch, b"200 OK", *pieces) as written:
        with pytest.raises(sharing.AnswerTooLarge):
            await post_exchange({"contract": "v1"})
    assert written[0] < len(pieces) * LIMIT


@pytest.mark.asyncio
async def test_a_compressed_answer_is_never_unpacked(monkeypatch) -> None:
    """Nobody asked for one, and a small one can unpack to a thousand times its size."""
    packed = gzip.compress(b'{"contract":"v1","pad":"' + b"0" * (LIMIT * 100) + b'"}')
    assert len(packed) < LIMIT
    async with _collector(monkeypatch, b"200 OK\r\nContent-Encoding: gzip", packed):
        with pytest.raises(ValueError) as refused:
            await post_exchange({"contract": "v1"})
    assert "a body that is not JSON" in sharing._failure_sentence(refused.value)


@pytest.mark.asyncio
async def test_the_body_of_a_refusal_is_not_read(monkeypatch) -> None:
    """The status is the whole answer, so an endless error page costs nothing either."""
    pieces = [b" " * LIMIT] * 1000
    async with _collector(monkeypatch, b"503 Service Unavailable", *pieces) as written:
        with pytest.raises(httpx.HTTPStatusError):
            await post_exchange({"contract": "v1"})
    assert written[0] < len(pieces) * LIMIT


@pytest.mark.asyncio
async def test_an_answer_nested_too_deeply_is_a_failed_attempt() -> None:
    """`json` raises a RecursionError for one, which is not a ValueError: it went past the
    retries and past `run_exchange`, so the day had no row and the next tick sent again."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=b"[" * 200_000)

    with pytest.raises(ValueError):
        await post_exchange({"contract": "v1"}, transport=httpx.MockTransport(handler))
    assert calls == 4


@pytest.mark.asyncio
async def test_an_empty_answer_brings_nothing() -> None:
    result = await post_exchange({"contract": "v1"}, transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    assert result.response == {}


# --- due-ness ---------------------------------------------------------------------


def _at(hour: int, minute: int) -> datetime:
    return datetime(2026, 8, 20, hour, minute, tzinfo=UTC)


def test_not_due_before_the_jittered_minute() -> None:
    assert _due(_at(9, 0), None, minute_of_day=10 * 60) is False


def test_due_at_first_tick_past_the_slot_even_hours_late() -> None:
    """A container that was down at its slot sends at the first tick after it."""
    assert _due(_at(23, 55), None, minute_of_day=10 * 60) is True


def test_one_attempt_per_day_regardless_of_outcome() -> None:
    assert _due(_at(14, 0), _at(10, 5), minute_of_day=10 * 60) is False


def test_yesterdays_attempt_does_not_satisfy_today() -> None:
    yesterday = datetime(2026, 8, 19, 10, 5, tzinfo=UTC)
    assert _due(_at(10, 30), yesterday, minute_of_day=10 * 60) is True


def test_a_send_now_before_the_slot_leaves_the_slot_owed() -> None:
    """Send now (#408) does not move the schedule. Its row counts like any attempt, so one
    sent at 09:00 for a 10:00 slot does not stand in for the scheduled exchange."""
    assert _due(_at(10, 5), _at(9, 0), minute_of_day=10 * 60) is True


def test_a_send_now_after_the_slot_is_that_days_exchange() -> None:
    assert _due(_at(14, 0), _at(11, 30), minute_of_day=10 * 60) is False


# --- the failure sentence (#408) --------------------------------------------------
#
# Send now puts a failed row's `error` on the page, so it is written for an operator, not
# as httpx's own text. Each shape below is produced the way the exchange produces it —
# post_exchange against a mock endpoint, every retry spent — rather than constructed by
# hand, so a change in what httpx raises shows up here first.

ENDPOINT = "https://collector.example.test/v1/exchange"


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch) -> str:
    from app.core.config import settings as app_settings

    monkeypatch.setattr(app_settings, "sharing_endpoint", ENDPOINT)
    return ENDPOINT


async def _sentence_for(handler) -> str:
    with pytest.raises((httpx.HTTPError, ValueError)) as caught:
        await post_exchange({"contract": "v1"}, transport=httpx.MockTransport(handler))
    return sharing._failure_sentence(caught.value)


@pytest.mark.asyncio
async def test_a_refusal_names_the_host_status_and_next_check_without_upstream_text(endpoint) -> None:
    """The shape a default endpoint with no collector behind it answers today: API
    Gateway's 403 for a route that does not exist."""

    def handler(request: httpx.Request) -> httpx.Response:
        # The bytes API Gateway sends, verbatim, rather than json= and whatever
        # separators this httpx happens to encode with.
        return httpx.Response(
            403,
            content=b'{"message":"Missing Authentication Token"}',
            headers={"Content-Type": "application/json"},
        )

    assert await _sentence_for(handler) == (
        "The collector at collector.example.test answered HTTP 403: No collector takes the exchange at that address. "
        "Check SHARING_ENDPOINT. Response body withheld. Tried 4 times."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "check"),
    [
        (401, "Check SHARING_ENDPOINT."),
        (403, "Check SHARING_ENDPOINT."),
        (404, "Check SHARING_ENDPOINT."),
        (400, "Report the status to support (state M)."),
        (413, "Report the status to support (state M)."),
        (429, "the next exchange tries again."),
        (503, "the next exchange tries again."),
    ],
)
async def test_a_refusal_names_a_check_the_exchange_has(endpoint, status, check) -> None:
    """The exchange sends no key and has no batch size an operator sets, and the collector's
    logs are LoonSec's: the next check is SHARING_ENDPOINT, support, or the next exchange."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": "unsupported contract"})

    sentence = await _sentence_for(handler)
    assert sentence.startswith(f"The collector at collector.example.test answered HTTP {status}: ")
    assert check in sentence
    for word in ("key", "batch", "service logs"):
        assert word not in sentence, f"{word!r} is not on the exchange's path: {sentence}"


@pytest.mark.asyncio
async def test_a_long_html_error_page_is_one_bounded_line(endpoint) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html>\n  <body>\n" + "Bad gateway. " * 400 + "</body></html>")

    sentence = await _sentence_for(handler)
    assert sentence.startswith("The collector at collector.example.test answered HTTP 502:")
    assert "<html>" not in sentence and "Response body withheld" in sentence
    assert "\n" not in sentence
    assert len(sentence) < 300


@pytest.mark.asyncio
async def test_a_redirect_does_not_copy_its_untrusted_target(endpoint) -> None:
    """A captive portal's redirect: the host says who is answering; its query string may
    carry a session and has no business in the share log."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://portal.example.net/login?session=s3cr3t"})

    sentence = await _sentence_for(handler)
    assert "HTTP 302" in sentence and "redirects are not followed" in sentence
    assert "s3cr3t" not in sentence and "portal.example.net" not in sentence


@pytest.mark.asyncio
async def test_no_answer_says_how_long_it_waited(endpoint) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    assert await _sentence_for(handler) == "No answer from collector.example.test within 10 seconds. Tried 4 times."


@pytest.mark.asyncio
async def test_an_unreachable_host_names_the_connection_checks_without_exception_text(endpoint) -> None:
    """The shape httpx raises for a name that does not resolve: the resolver's error behind it."""

    def handler(request: httpx.Request) -> httpx.Response:
        try:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        except socket.gaierror as resolver:
            raise httpx.ConnectError("[Errno -2] Name or service not known", request=request) from resolver

    assert await _sentence_for(handler) == (
        "Could not connect to collector.example.test: The endpoint's host name did not resolve. "
        "Check the configured address and DNS. Tried 4 times."
    )


@pytest.mark.asyncio
async def test_a_200_that_is_not_json_says_something_else_answered(endpoint) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>Sign in to the guest network</html>")

    sentence = await _sentence_for(handler)
    assert sentence.startswith("collector.example.test answered 200 with a body that is not JSON")
    assert "captive portal" in sentence


@pytest.mark.asyncio
async def test_an_answer_too_large_says_so(endpoint, monkeypatch) -> None:
    handler = httpx.MockTransport(lambda _: httpx.Response(200, content=b" " * (8 * 1024 * 1024 + 1)))
    with pytest.raises(sharing.AnswerTooLarge) as refused:
        await post_exchange({"contract": "v1"}, transport=handler)
    assert sharing._failure_sentence(refused.value) == (
        "collector.example.test answered with more than 8 MiB, far more than the collector sends, so something else "
        "probably answered — usually a proxy or a captive portal. Tried 4 times."
    )


def test_every_failure_shape_has_its_line_in_the_step_through(endpoint) -> None:
    """`docs/diagnosability.md` rule 4: the words ship with their step-through. Each shape
    the sentence can take is looked for, by its opening words, in troubleshooting.md §5
    step 6 — so rewording the code without the document fails here, and so does the
    reverse."""
    from pathlib import Path

    document = (Path(__file__).resolve().parents[2] / "docs" / "troubleshooting.md").read_text()
    marker = "6. **Settings › Data Sharing says the last exchange *failed*.**"
    assert marker in document
    step = document.split(marker, 1)[1].split("\n**H.**", 1)[0]

    request = httpx.Request("POST", ENDPOINT)
    for exc, words in (
        (httpx.HTTPStatusError("refused", request=request, response=httpx.Response(403, request=request)), "The collector at"),
        (httpx.ReadTimeout("timed out", request=request), "No answer from"),
        (httpx.ConnectError("[Errno -2] Name or service not known", request=request), "Could not connect to"),
        (ValueError("Expecting value"), "answered 200 with a body that is not JSON"),
        (sharing.AnswerTooLarge("too large"), "answered with more than 8 MiB"),
    ):
        sentence = sharing._failure_sentence(exc)
        assert words in sentence, f"the sentence no longer says {words!r}: {sentence}"
        assert words in step, f"troubleshooting.md §5 step 6 has no line for: {sentence}"


def test_the_re_judge_after_import_has_its_lines_in_the_step_through() -> None:
    """#554, under the same rule 4: the pass that follows an import writes one of two
    sentences per organization, and both are looked for in troubleshooting.md §5 step 3 —
    the step an operator reads when every app says *outside the corpus* under a fresh date.
    """
    from pathlib import Path

    from app.catalog.service import REJUDGE_AFTER_IMPORT_FAILED, REJUDGED_AFTER_IMPORT

    document = (Path(__file__).resolve().parents[2] / "docs" / "troubleshooting.md").read_text()
    marker = "3. **A date is on the banner, and every app under it says *outside the corpus*.**"
    assert marker in document
    step = document.split(marker, 1)[1].split("\n4. **", 1)[0]
    for words in (REJUDGED_AFTER_IMPORT, REJUDGE_AFTER_IMPORT_FAILED):
        assert words in step, f"troubleshooting.md §5 step 3 has no line for: {words}"


# --- the exchange lock (#408) -----------------------------------------------------


def test_one_lock_per_tenant_shared_by_every_caller() -> None:
    """The tick and Send now must reach the same lock for a tenant, and different
    tenants must never share one — one tenant's slow collector would stall the rest."""
    first, second = uuid.uuid4(), uuid.uuid4()
    assert sharing.exchange_lock(first) is sharing.exchange_lock(uuid.UUID(str(first)))
    assert sharing.exchange_lock(first) is not sharing.exchange_lock(second)


# --- the snapshot names its platform (#231) ---------------------------------------
#
# Assembly is SQL, but the property under test is not: it is what the builder puts in the
# dicts around the query results. A stub session that answers the two aggregates with fixed
# rows pins that down in the lane that runs everywhere, which is the point — this key can
# only be added before the first exchange, and a tripwire that needs a Postgres is a
# tripwire that is not watching on the day someone deletes the key.


class _StubResult:
    def __init__(self, rows: list) -> None:
        self._rows = rows

    def all(self) -> list:
        return self._rows

    def scalar_one_or_none(self):
        # The `app_promotion` flag's row (#793): absent, which is off.
        return None


class _StubSession:
    """Answers `build_exchange_request`'s three aggregates in order: apps, os, hardware. Then
    the builder reads the `app_promotion` flag (#793), which is off here, so these tests also
    pin that a build with the area off asks nothing more and adds nothing to the body."""

    def __init__(self, app_rows: list, os_rows: list, hw_rows: list) -> None:
        self._results = [app_rows, os_rows, hw_rows, []]

    async def execute(self, _statement):
        return _StubResult(self._results.pop(0))


def _app_row(title: str, full: str, bundle_id: str, count: int, bundle: str | None = None) -> SimpleNamespace:
    # `platform` is what the join on `devices.platform` hands the builder per row (#233).
    # `key_bundle` is `max(key_bundle)` over the group (#245) and is None for a group whose
    # rows have not been restamped since the column was added — the default here, so every
    # test that does not care about it exercises the omission.
    return SimpleNamespace(key_title=title, key_full=full, bundle_id=bundle_id, count=count, platform="macos", key_bundle=bundle)


async def _snapshot(*, exclude_globs: list[str] | None = None, bundle: str | None = None) -> dict:
    row = _row("reveal")
    row.exclude_globs = exclude_globs or []
    db = _StubSession(
        [
            _app_row("v1:title-chrome", "v1:full-chrome", "com.google.Chrome", 412, bundle),
            _app_row("v1:title-tool", "v1:full-tool", "com.vendor.tool", 31),
            _app_row("v1:title-acme", "v1:full-acme", "com.acme.payroll", 7),
        ],
        [
            # `os_build` is None on the second row on purpose (#481): the columns are
            # un-backfilled, so a fleet mid-restamp holds devices that have not been
            # re-read since the upgrade and still key on the build-less tuple.
            SimpleNamespace(platform="macos", os_version="14.6.1", os_build="23G93", count=380),
            SimpleNamespace(platform="macos", os_version="15.0", os_build=None, count=12),
        ],
        [SimpleNamespace(platform="macos", model_identifier="Mac15,7", cpu_arch="arm64", count=380)],
    )
    return await sharing.build_exchange_request(db, row)


@pytest.mark.asyncio
async def test_every_app_row_names_the_platform_it_was_counted_on() -> None:
    """The cloud corpus is partitioned by platform (R4), so a row that does not carry one
    cannot be routed — and rows already summed cloud-side can never be told afterwards
    which fleet they came from. Every row, not the envelope: one container will read
    computers and mobile from one connection."""
    apps = (await _snapshot())["snapshot"]["apps"]
    assert apps, "the fixture must produce rows, or this asserts nothing"
    assert all(app["platform"] == "macos" for app in apps), apps
    # The rest of the row is untouched — this is an additive key, not a reshape.
    assert apps[0] == {
        "title": "v1:title-chrome",
        "full": "v1:full-chrome",
        "count": 412,
        "platform": "macos",
    }


@pytest.mark.asyncio
async def test_an_apps_row_carries_its_bundle_key_when_it_has_one() -> None:
    """#245: the rename-proof key rides beside the other two, and the row is otherwise
    untouched — additive, not a reshape."""
    apps = (await _snapshot(bundle="v1:bundle-chrome"))["snapshot"]["apps"]
    assert apps[0] == {
        "title": "v1:title-chrome",
        "full": "v1:full-chrome",
        "bundle": "v1:bundle-chrome",
        "count": 412,
        "platform": "macos",
    }


@pytest.mark.asyncio
async def test_a_row_with_no_bundle_key_omits_the_field_rather_than_sending_null() -> None:
    """Absent, never null. A row has no bundle key either because the app has no bundle
    identifier or because no ingest has restamped it since the column was added with no
    backfill — and in both cases the shape must be the one an older container already
    produces by not having the key at all. `"bundle": null` would make the server invent a
    second meaning for a field the contract tells it to ignore."""
    apps = (await _snapshot(bundle="v1:bundle-chrome"))["snapshot"]["apps"]
    assert "bundle" not in apps[1], apps[1]
    assert set(apps[1]) == {"title", "full", "count", "platform"}
    # And the omission is per row: the one that has a key still sends it.
    assert apps[0]["bundle"] == "v1:bundle-chrome"


@pytest.mark.asyncio
async def test_an_excluded_app_is_still_excluded() -> None:
    """The added key must not have moved the exclude filter's ground: the operator's
    globs run on the bundle id, which no longer sits beside it in the emitted dict."""
    apps = (await _snapshot(exclude_globs=["com.acme.*"]))["snapshot"]["apps"]
    assert [app["title"] for app in apps] == ["v1:title-chrome", "v1:title-tool"]


@pytest.mark.asyncio
async def test_os_rows_state_the_platform_they_already_hash() -> None:
    """`os_key` hashes the platform, but a sha256 is not a routing token — a reader would
    have to guess-and-check the whole OS vocabulary to partition on it. Both rows come from
    the one constant, so a submission can never claim two platforms."""
    os_rows = (await _snapshot())["snapshot"]["os"]
    assert all(row["platform"] == "macos" for row in os_rows), os_rows
    assert [row["count"] for row in os_rows] == [380, 12]


@pytest.mark.asyncio
async def test_the_os_key_hashes_a_real_build_and_hardware_is_no_longer_empty() -> None:
    """#481. Both keys were published over these fields and neither had them: every `os`
    row ever sent hashed the build as the empty string — one digest for every build of a
    point release — and `hardware` was `[]` from every container shipped, because `hw_key`
    had no caller at all.

    Asserted by calling the key functions rather than against literals. This issue changes
    what is passed to the keys and never how they hash; the digests themselves are pinned
    by the frozen vectors in test_content_keys.py, which it must not touch."""
    from app.core.content_keys import hw_key, os_key

    snapshot = (await _snapshot())["snapshot"]
    assert snapshot["os"][0] == {"key": os_key("macos", "14.6.1", "23G93"), "count": 380, "platform": "macos"}
    # And a device not yet re-read still sends the build-less key it has always sent —
    # the same shape an older container produces, not a second one for the cloud to learn.
    assert snapshot["os"][1]["key"] == os_key("macos", "15.0", None)
    assert snapshot["hardware"] == [{"key": hw_key("Mac15,7", "arm64"), "count": 380, "platform": "macos"}]


@pytest.mark.asyncio
async def test_the_platform_rides_the_rows_and_not_the_envelope() -> None:
    """The recorded decision on #231. A submission-level field is cheaper today and wrong
    the day one container sweeps both platforms — and a field in a frozen v1 contract has
    to be deprecated rather than extended. Guarding the negative is the only way that
    decision survives the next person who finds the per-row key repetitive."""
    body = await _snapshot()
    assert "platform" not in body
    assert "platform" not in body["snapshot"]


def test_replacing_the_os_literal_did_not_move_a_hash() -> None:
    """#231 changes what the submission *says*, never what it hashes. The platform the os
    key hashes is read off `devices.platform` per row since #233 — the constant that stood
    in until then was deleted, as its comment promised — so the value every existing row
    carries is asserted against the published vector from docs/data-sharing.md, not
    against a literal that would only prove the two agree with each other."""
    from app.core.content_keys import os_key
    from app.models.schema import Device

    assert not hasattr(sharing, "SNAPSHOT_PLATFORM"), "deleted with #233, not renamed"
    assert Device.__table__.c.platform.server_default.arg == "macos"
    assert os_key("macos", "14.6.1", "23G93") == "v1:f74565fbdda8b8036799e1e3a67b22ee909acac8840f2a6ae040b3d5a4e18867"
