# ruff: noqa: F811 — pytest injects imported fixtures by name.
"""Apple's three requirements through the running routes (#1185): the window measured against a
stand-in `fm serve`, and the refusal in each place an Apple call passes.

The stand-in answers as `fm serve` was measured to on macOS 27.3 (2026-12-19): 56 prompt tokens
of overhead and one a word, `usage.prompt_tokens` on every reply, and an HTTP 500 naming no size
for a prompt that leaves no room for one token back. Its window is the test's to set, which is
how 8,191 and 4,096 are reached on a Mac that has 8,192. The version and chip are the operator's
statements, as a container reads them, so macOS 27.1, macOS 26 and an M1 are stated, not real.

Every test here asks for `real_apple_requirements`: the stand-in Mac every other file runs
against (`conftest.apple_stand_in`) steps aside. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import json

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.ai.providers import Provider
from app.core import apple_requirements as requirements
from app.core.ai_configs import keep_window, save_config, saved_config
from app.core.audit import AuditAction
from app.core.config import settings
from tests.explain_http_fixtures import click  # noqa: F401
from tests.test_changes_prompt_db import (  # noqa: F401
    ADMIN,
    QUESTION,
    _ai_rows,
    _reset,
    _saved,
    _switches,
    accounts,
    audit_records,
    client,
    db,
    pytestmark,
    seeded,
    viewer,
)
from tests.test_departure_db import connection  # noqa: F401
from tests.test_inventory_summary import snapshot
from tests.test_inventory_summary_db import emit, summary_db  # noqa: F401

BASE = "http://host.docker.internal:1976/v1"
OTHER = "http://host.docker.internal:11434/v1"
REQUIREMENTS = "/api/system/ai/apple/requirements"
CHECK = REQUIREMENTS + "/check"
TEST_BOX = {"provider": "apple_fm", "baseUrl": BASE, "model": "system", "prompt": "hi"}
OVERHEAD = 56


class FakeFM:
    """`fm serve` with a window of the test's choosing, and what it was asked."""

    def __init__(self, window: int = 8192) -> None:
        self.window = window
        self.per_word = 1
        self.usage = True
        self.refusal = 500
        self.reports_at_most: int | None = None
        self.down = False
        # By request number, from 0: an HTTP status to answer with whatever the window is, and
        # something to do before answering (a Save made while the measurement runs).
        self.forced: dict[int, int] = {}
        self.during: dict[int, object] = {}
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        number = len(self.requests)
        self.requests.append(request)
        if number in self.during:
            await self.during[number]()
        if self.down:
            raise httpx.ConnectError("connection refused")
        if request.method == "GET":
            return httpx.Response(200, json={"object": "list", "data": [{"id": "system", "object": "model"}]})
        body = json.loads(request.content)
        counted = OVERHEAD + self.per_word * len(body["messages"][-1]["content"].split())
        if number in self.forced or counted >= self.window:
            error = {"message": "The session's transcript exceeded the model's context size.", "type": "server_error"}
            return httpx.Response(self.forced.get(number, self.refusal), json={"error": error})
        reply = {"model": "system", "choices": [{"message": {"role": "assistant", "content": "I"}, "finish_reason": "length"}]}
        if self.usage:
            reported = min(counted, self.reports_at_most or counted)
            reply["usage"] = {"prompt_tokens": reported, "completion_tokens": 2, "total_tokens": reported + 2}
        return httpx.Response(200, json=reply)

    @property
    def bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests if request.method == "POST"]

    @property
    def words(self) -> list[int]:
        return [len(body["messages"][-1]["content"].split()) for body in self.bodies]


def _state(monkeypatch, *, version: str = "27.2", chip: str = "Apple M2", endpoint: str = BASE) -> None:
    """What the operator states about the Mac that runs fm serve, as a container reads it."""
    for name, value in (("endpoint", endpoint), ("reach", "docker_desktop"), ("version", version), ("chip", chip)):
        monkeypatch.setattr(settings, f"apple_fm_host_{name}", value)


async def _keep(db, *, version: str = "27.2", chip: str = "Apple M2", outcome: str = "at_least") -> None:
    """A measurement already on the saved card, bound to this version and chip. Written as the
    record is stored, because `to_store` keeps none for a Mac that fails, and a test of such a
    Mac wants one on the card to show that it does not count."""
    card = requirements.card_of(BASE, None, "system")
    record = {
        "binding": requirements.binding(card, version, chip),
        "outcome": outcome,
        "tokens": requirements.MIN_WINDOW_TOKENS,
        "measured_at": "2026-12-19T06:35:01+00:00",
    }
    assert await keep_window(db, Provider.apple_fm, base_url=BASE, model="system", host_reach="docker_desktop", window=record)


@pytest_asyncio.fixture(loop_scope="session")
async def fm(db, monkeypatch, real_apple_requirements):
    """The flag and the consent on, both cards saved, a qualifying Mac stated, and one stand-in
    behind every route's transport, so a call to either card is seen."""
    await _reset(db)
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    await _saved(db, "openai_compatible")
    _state(monkeypatch)
    fake = FakeFM()
    for module in ("app.api.ai", "app.api.changes_prompt"):
        monkeypatch.setattr(f"{module}.transport_override", httpx.MockTransport(fake))
    yield fake
    await _reset(db)


def _codes(body: dict) -> list[str]:
    return [check["code"] for check in body["checks"]]


# --- the measurement -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("window", "verdict", "met"),
    [(8192, "window_ok", True), (16384, "window_ok", True), (8191, "window_too_small", False), (4096, "window_too_small", False)],
)
async def test_check_requirements_measures_the_window_and_keeps_the_verdict(client, db, fm, window, verdict, met):
    fm.window = window
    before = (await client.get(REQUIREMENTS)).json()
    assert before["saved"] and not before["met"] and not before["native"]
    assert _codes(before) == ["macos_ok", "chip_ok", "window_not_measured"] and fm.requests == []
    saved_at = (await client.get("/api/system/ai/configs")).json()["configs"][0]["updatedAt"]

    checked = await client.post(CHECK)
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert _codes(body) == ["macos_ok", "chip_ok", verdict] and body["met"] is met and body["measurementError"] is None
    assert [(check["value"], check["source"]) for check in body["checks"][:2]] == [
        ("27.2", "statement"),
        ("Apple M2", "statement"),
    ]
    assert body["checks"][2]["measuredAt"]

    # Two small requests a hundred words apart, then one of exactly 8,191 prompt tokens. Made-up
    # words only, one token asked back, and to the saved card's own address. A refusal is not
    # taken at its word: a small request is answered again and the large one refused again.
    assert fm.words == [1, 101, 8191 - OVERHEAD] + ([] if met else [1, 8191 - OVERHEAD])
    for request, sent in zip(fm.requests, fm.bodies, strict=True):
        assert request.url.path == "/v1/chat/completions" and request.headers["host"] == "127.0.0.1:1976"
        assert sent["model"] == "system" and sent["stream"] is False
        assert (sent["max_completion_tokens"], sent["max_tokens"]) == (1, 1)
        assert set(sent["messages"][-1]["content"].split()) == {requirements.MADE_UP_WORD} and len(sent["messages"]) == 1
    # One share-log row for the whole measurement: nothing of the fleet, and the model asked.
    assert [row.payload for row in await _ai_rows(db)] == [{"feature": requirements.FEATURE, "fields": [], "model": "system"}]

    # Kept on the card, and not as a Save: the stamp other features compare has not moved.
    after = (await client.get(REQUIREMENTS)).json()
    assert _codes(after) == _codes(body) and after["checks"][2]["measuredAt"] == body["checks"][2]["measuredAt"]
    card = (await client.get("/api/system/ai/configs")).json()["configs"][0]
    assert (card["provider"], card["updatedAt"], card["verifiedWindow"]) == ("apple_fm", saved_at, None)


@pytest.mark.parametrize(
    ("fault", "asked", "says"),
    [
        ({"per_word": 2}, 2, "counted 200 tokens for 100 added words"),
        ({"usage": False}, 2, "did not report how many tokens a request used"),
        # Accepted, but the reply says fewer tokens arrived than were sent: a 200 is not a pass.
        ({"window": 99999, "reports_at_most": 4096}, 3, "reported 4096 prompt tokens, not the 8,191 sent"),
        # Refused, but not as a prompt that is too long.
        ({"window": 4096, "refusal": 503}, 3, "503"),
        ({"window": 4096, "refusal": 429}, 3, "429"),
        ({"down": True}, 1, "Connection refused"),
    ],
)
async def test_a_measurement_that_does_not_add_up_is_never_a_verdict(client, db, fm, fault, asked, says):
    for name, value in fault.items():
        setattr(fm, name, value)
    body = (await client.post(CHECK)).json()
    assert _codes(body) == ["macos_ok", "chip_ok", "window_not_measured"] and not body["met"]
    assert says in body["measurementError"], body["measurementError"]
    assert len(fm.requests) == asked
    # Nothing was kept: the card reads as it did before the check.
    assert _codes((await client.get(REQUIREMENTS)).json()) == ["macos_ok", "chip_ok", "window_not_measured"]


@pytest.mark.parametrize("status", sorted(requirements._REFUSED_STATUSES))
async def test_a_refusal_repeated_around_an_answered_small_request_is_the_verdict(client, fm, status):
    fm.window, fm.refusal = 4096, status
    body = (await client.post(CHECK)).json()
    assert _codes(body) == ["macos_ok", "chip_ok", "window_too_small"] and body["measurementError"] is None
    assert fm.words == [1, 101, 8191 - OVERHEAD, 1, 8191 - OVERHEAD]


@pytest.mark.parametrize(
    ("forced", "asked", "says"),
    [
        # Refused once and accepted the second time: the refusal was the server's trouble, not its window.
        ({2: 500}, 5, "refused the measuring request once (HTTP 500) and accepted it the second time"),
        ({2: 413}, 5, "refused the measuring request once (HTTP 413) and accepted it the second time"),
        # Refused, and then a one-word request is not answered either: it is failing, not full.
        ({2: 500, 3: 500}, 4, "then did not answer a one-word request, so the refusal says nothing about its window"),
        ({2: 400, 3: 503}, 4, "then did not answer a one-word request"),
        # Refused, the small one answered, and the second try fails in a way that is not a refusal.
        ({2: 500, 4: 503}, 5, "and the second try failed another way"),
        ({2: 422, 4: 429}, 5, "and the second try failed another way"),
    ],
)
async def test_one_refusal_is_never_a_verdict(client, fm, forced, asked, says):
    """A Mac whose window is large enough, behind an `fm serve` that answers an error once. It
    must not be told its window is too small (#1185): nothing is kept, and the next check passes."""
    fm.window, fm.forced = 99999, forced
    body = (await client.post(CHECK)).json()
    assert _codes(body) == ["macos_ok", "chip_ok", "window_not_measured"] and not body["met"]
    assert says in body["measurementError"], body["measurementError"]
    assert len(fm.requests) == asked and fm.words[:3] == [1, 101, 8191 - OVERHEAD]
    assert _codes((await client.get(REQUIREMENTS)).json())[2] == "window_not_measured"
    fm.forced = {}
    assert (await client.post(CHECK)).json()["met"]


async def test_a_measurement_that_cannot_finish_leaves_the_last_verdict_standing(client, fm):
    assert (await client.post(CHECK)).json()["met"]
    fm.down = True
    again = (await client.post(CHECK)).json()
    assert again["met"] and _codes(again)[2] == "window_ok" and "Connection refused" in again["measurementError"]


@pytest.mark.parametrize(
    ("mac", "codes"),
    [
        # Unknown: nothing stated, a statement about another endpoint, a statement that cannot be read.
        ({"version": "", "chip": ""}, ["macos_not_stated", "chip_not_stated"]),
        ({"endpoint": "http://host.docker.internal:1977/v1"}, ["macos_stated_elsewhere", "chip_stated_elsewhere"]),
        ({"version": "27.2 beta"}, ["macos_statement_unreadable", "chip_ok"]),
        ({"chip": "M2Pro"}, ["macos_ok", "chip_statement_unreadable"]),
        # Known to fail: no window could make this Mac qualify, so it is sent nothing.
        ({"version": "26.4"}, ["macos_too_old", "chip_ok"]),
        ({"version": "27.1"}, ["macos_too_old", "chip_ok"]),
        ({"chip": "Apple M1"}, ["macos_ok", "chip_too_old"]),
        ({"version": "27.1", "chip": "Apple M1"}, ["macos_too_old", "chip_too_old"]),
    ],
)
async def test_only_a_mac_whose_version_and_chip_pass_is_measured(client, db, fm, monkeypatch, audit_records, mac, codes):
    """Check requirements, and the check the page runs by itself after a Save, dial nothing for a
    Mac that is unknown or already known to fail. The window line says that it waits."""
    _state(monkeypatch, **mac)
    for answer in (await client.get(REQUIREMENTS), await client.post(CHECK)):
        body = answer.json()
        assert answer.status_code == 200 and _codes(body) == [*codes, "window_waits"], answer.text
        assert not body["met"] and body["measurementError"] is None and body["checks"][2]["state"] == "unverified"
    assert fm.requests == [] and await _ai_rows(db) == []
    assert [record for record in audit_records if record["action"] == AuditAction.AI_APPLE_REQUIREMENTS_CHECKED] == []
    # A measurement left on the card for this very version and chip does not count either.
    await _keep(db, version=mac.get("version", "27.2"), chip=mac.get("chip", "Apple M2"))
    assert _codes((await client.get(REQUIREMENTS)).json()) == [*codes, "window_waits"]
    refused = await client.post("/api/system/ai/test", json=TEST_BOX)
    assert refused.status_code == 409 and fm.requests == []


async def test_the_audit_record_says_what_the_answer_says(client, db, fm, monkeypatch, audit_records):
    """One record for each check that dialled, with the outcome the answer shows. When a Save
    moves the card while its window is being measured, nothing is kept, and both say so."""
    from app.api.ai import APPLE_CARD_MOVED
    from app.models.schema import AIProviderConfig

    def checked() -> list[tuple]:
        mine = [record for record in audit_records if record["action"] == AuditAction.AI_APPLE_REQUIREMENTS_CHECKED]
        return [(record["outcome"], record["target_type"], record["target_id"], record["metadata"]) for record in mine]

    where = ("ai_endpoint", "http://host.docker.internal:1976", {"provider": "apple_fm"})
    assert (await client.post(CHECK)).json()["met"]
    fm.window = 4096
    assert _codes((await client.post(CHECK)).json())[2] == "window_too_small"
    fm.down = True
    assert "Connection refused" in (await client.post(CHECK)).json()["measurementError"]
    assert checked() == [("at_least", *where), ("smaller", *where), ("unmeasurable", *where)]

    # The large request is in flight when another administrator saves the card at another address.
    moved = "http://host.docker.internal:1977/v1"

    async def save_elsewhere() -> None:
        await save_config(
            db,
            Provider.apple_fm,
            host_reach=None,
            clear_key=False,
            updated_by=ADMIN[0],
            base_url=moved,
            model="system",
            reasoning_effort=None,
            api_key=None,
        )

    fm.down, fm.window = False, 8192
    fm.during = {len(fm.requests) + 2: save_elsewhere}
    body = (await client.post(CHECK)).json()
    assert body["measurementError"] == APPLE_CARD_MOVED and not body["met"]
    # The answer says the check counted for nothing because of the card, and carries the card it is of.
    assert body["cardChanged"] is True and body["card"]["baseUrl"] == moved
    assert checked()[-1] == ("not_kept", *where) and len(checked()) == 4
    # The answer is about the card as it is saved now, as the next read is, and nothing is on it.
    assert _codes(body) == _codes((await client.get(REQUIREMENTS)).json())
    assert _codes(body) == ["macos_stated_elsewhere", "chip_stated_elsewhere", "window_waits"]
    await db.rollback()
    kept = (await db.execute(select(AIProviderConfig.base_url, AIProviderConfig.verified_window))).all()
    assert (moved, None) in [tuple(row) for row in kept]


async def test_a_save_keeps_the_measurement_only_while_the_endpoint_stays(client, fm, monkeypatch):
    path, card = "/api/system/ai/configs/apple_fm", {"baseUrl": BASE, "model": "system"}
    assert (await client.post(CHECK)).json()["met"]
    # The page sends verifiedWindow: null with every Apple Save. It neither sets nor clears the measurement.
    assert (await client.put(path, json=card | {"verifiedWindow": None})).status_code == 200
    assert (await client.get(REQUIREMENTS)).json()["met"]
    assert (await client.put(path, json=card | {"verifiedWindow": card | {"tokens": 8192}})).status_code == 422
    moved = "http://host.docker.internal:1977/v1"
    assert (await client.put(path, json=card | {"baseUrl": moved})).status_code == 200
    _state(monkeypatch, endpoint=moved)
    assert _codes((await client.get(REQUIREMENTS)).json()) == ["macos_ok", "chip_ok", "window_not_measured"]
    # Moving back does not bring the old measurement with it.
    assert (await client.put(path, json=card)).status_code == 200
    _state(monkeypatch)
    assert _codes((await client.get(REQUIREMENTS)).json())[2] == "window_not_measured"


async def test_a_save_that_moves_the_reach_drops_the_measurement_from_the_card(client, db, fm):
    """Read from the row, not from a judgment: after such a Save the statement no longer covers
    the card and the binding no longer matches, and either would hide a measurement left behind."""
    from app.models.schema import AIProviderConfig

    async def on_the_card():
        await db.rollback()
        return await db.scalar(select(AIProviderConfig.verified_window).where(AIProviderConfig.provider == "apple_fm"))

    path, card = "/api/system/ai/configs/apple_fm", {"baseUrl": BASE, "model": "system"}
    assert (await client.post(CHECK)).json()["met"]
    assert (await on_the_card())["outcome"] == "at_least"
    assert (await client.put(path, json=card)).status_code == 200
    assert (await on_the_card())["outcome"] == "at_least"
    assert (await client.put(path, json=card | {"hostReach": "custom"})).status_code == 200
    assert await on_the_card() is None
    # Saved back as it was, the card has no measurement: the old one did not wait anywhere.
    assert (await client.put(path, json=card)).status_code == 200
    assert await on_the_card() is None


async def test_a_second_tenant_cannot_read_or_reuse_the_firsts_measurement(client, db, fm, summary_db, monkeypatch):
    """Two tenants with the same Apple card, behind the same Mac. One measures. The other's card
    holds nothing, is refused, and what it stores does not reach the first."""
    from app.models.schema import AIProviderConfig

    other, _ = summary_db
    await other.execute(update(AIProviderConfig).values(base_url=BASE, host_reach=None))
    await other.commit()
    assert (await client.post(CHECK)).json()["met"]

    card = requirements.card_of(BASE, None, "system")
    theirs = await saved_config(other, Provider.apple_fm)
    assert (theirs.base_url, theirs.model, theirs.verified_window) == (BASE, "system", None)
    judged = await requirements.judge(card, theirs.verified_window)
    assert [check.code for check in judged.checks] == ["macos_ok", "chip_ok", "window_not_measured"]
    with pytest.raises(requirements.AppleRequirementsUnmet):
        await requirements.refuse_unless_met(card, theirs.verified_window)

    # What the second tenant keeps is its own: the first still reads its own verdict.
    record = requirements.to_store(card, "27.2", "Apple M2", requirements.Measurement("smaller"))
    assert await keep_window(other, Provider.apple_fm, base_url=BASE, model="system", host_reach="docker_desktop", window=record)
    assert (await saved_config(other, Provider.apple_fm)).verified_window["outcome"] == "smaller"
    assert _codes((await client.get(REQUIREMENTS)).json()) == ["macos_ok", "chip_ok", "window_ok"]
    await db.rollback()
    assert (await saved_config(db, Provider.apple_fm)).verified_window["outcome"] == "at_least"


async def test_a_macos_minor_update_unbinds_the_measurement_and_a_patch_update_keeps_it(client, db, fm, monkeypatch):
    assert (await client.post(CHECK)).json()["met"]
    _state(monkeypatch, version="27.2.1")
    assert (await client.get(REQUIREMENTS)).json()["met"]
    _state(monkeypatch, version="27.3")
    assert _codes((await client.get(REQUIREMENTS)).json()) == ["macos_ok", "chip_ok", "window_not_measured"]
    refused = await client.post("/api/system/ai/test", json=TEST_BOX)
    assert refused.status_code == 409 and "has not been measured" in refused.json()["detail"]


async def test_check_requirements_needs_the_flag_the_consent_a_saved_card_and_write(client, viewer, db, fm):
    from app.api.ai import APPLE_CARD_NOT_SAVED

    assert (await viewer.post(CHECK)).status_code == 403 and (await viewer.get(REQUIREMENTS)).status_code == 403
    await _switches(db, flag=True, consent=False)
    refused = await client.post(CHECK)
    assert refused.status_code == 409 and "consent" in refused.json()["detail"]
    await _switches(db, flag=True, consent=True)
    assert (await client.delete("/api/system/ai/configs/apple_fm")).status_code == 204
    unsaved = await client.post(CHECK)
    assert unsaved.status_code == 409 and unsaved.json()["detail"] == APPLE_CARD_NOT_SAVED
    # With no card saved the read is about the card's defaults, and says so.
    reading = (await client.get(REQUIREMENTS)).json()
    assert reading["saved"] is False and _codes(reading) == ["macos_ok", "chip_ok", "window_not_measured"]
    await _reset(db)
    assert (await client.post(CHECK)).status_code == 409 and (await client.get(REQUIREMENTS)).status_code == 409
    assert fm.requests == [] and await _ai_rows(db) == []


# --- the card an answer is of, and the card a check is for ----------------------------------------

CARD_PATH = "/api/system/ai/configs/apple_fm"
SAME_CARD = {"baseUrl": BASE, "model": "system"}


async def _listed(client) -> dict | None:
    """The Apple card as the saved cards list it."""
    configs = (await client.get("/api/system/ai/configs")).json()["configs"]
    return next((config for config in configs if config["provider"] == "apple_fm"), None)


def _named(card: dict) -> dict:
    """What a page sends to say which saved card it holds."""
    return {key: card[key] for key in ("baseUrl", "model", "hostReach", "updatedAt")}


async def test_every_answer_carries_the_saved_card_it_is_of(client, fm):
    """A page shows the checks beside the saved card it holds. Both come from one read of the row,
    so a page that takes the answer's card as its own never shows one card's checks beside another."""
    listed = await _listed(client)
    read = (await client.get(REQUIREMENTS)).json()
    assert read["saved"] is True and read["card"] == listed and read["cardChanged"] is False
    checked = (await client.post(CHECK)).json()
    # A measurement is not a Save: it is the same card, saved when it was.
    assert checked["met"] and checked["cardChanged"] is False
    assert checked["card"] == await _listed(client) and checked["card"]["updatedAt"] == listed["updatedAt"]
    # Saved again at the same address: only the time of the Save moves, and that is another card to a page.
    assert (await client.put(CARD_PATH, json=SAME_CARD)).status_code == 200
    again = (await client.get(REQUIREMENTS)).json()
    assert again["card"] == await _listed(client) and again["card"]["updatedAt"] != listed["updatedAt"]
    assert (await client.delete(CARD_PATH)).status_code == 204
    gone = (await client.get(REQUIREMENTS)).json()
    assert gone["saved"] is False and gone["card"] is None and gone["cardChanged"] is False


async def test_a_check_measures_only_the_card_it_names(client, db, fm, audit_records):
    """A page asks about the card it holds. When another administrator has saved the card again or
    removed it since, fm serve is sent nothing, and the answer is the card as it is saved now."""
    from app.api.ai import APPLE_CARD_NOT_THE_ONE

    held = _named(await _listed(client))
    assert (await client.put(CARD_PATH, json=SAME_CARD)).status_code == 200
    now = await _listed(client)
    stale = (await client.post(CHECK, json={"card": held})).json()
    assert stale["cardChanged"] is True and stale["measurementError"] == APPLE_CARD_NOT_THE_ONE
    assert stale["card"] == now and not stale["met"] and _codes(stale)[2] == "window_not_measured"
    assert fm.requests == [] and await _ai_rows(db) == []
    assert not [record for record in audit_records if record["action"] == AuditAction.AI_APPLE_REQUIREMENTS_CHECKED]
    # The card that answer brought is the one to name next, and that one is measured.
    current = (await client.post(CHECK, json={"card": _named(stale["card"])})).json()
    assert current["met"] and current["cardChanged"] is False and len(fm.requests) == 3
    # Removed: no card is the one named. With no card named, the refusal is what it always was.
    assert (await client.delete(CARD_PATH)).status_code == 204
    removed = (await client.post(CHECK, json={"card": _named(now)})).json()
    assert removed["cardChanged"] is True and removed["saved"] is False and removed["card"] is None
    assert (await client.post(CHECK)).status_code == 409 and len(fm.requests) == 3
    assert (await client.post(CHECK, json={"card": held, "also": 1})).status_code == 422


async def test_a_check_for_a_card_with_no_measurement_leaves_a_measured_card_alone(client, fm):
    """What a Save sends with the measurement it starts by itself: the card it wrote, to be
    measured only while it has no measurement that counts. Measured meanwhile, it is not measured twice."""
    card = _named(await _listed(client))
    first = (await client.post(CHECK, json={"card": card, "onlyUnmeasured": True})).json()
    assert first["met"] and len(fm.requests) == 3
    second = (await client.post(CHECK, json={"card": card, "onlyUnmeasured": True})).json()
    assert second["met"] and second["cardChanged"] is False and second["measurementError"] is None
    assert len(fm.requests) == 3
    # A window found too small is a verdict as well, not a card still to be measured.
    fm.window = 4096
    assert _codes((await client.post(CHECK, json={"card": card})).json())[2] == "window_too_small"
    sent = len(fm.requests)
    assert _codes((await client.post(CHECK, json={"card": card, "onlyUnmeasured": True})).json())[2] == "window_too_small"
    assert len(fm.requests) == sent


# --- the refusal, in each place an Apple call passes ----------------------------------------------

OLD_MACOS, OLD_CHIP = "is on a macOS older than 27.2", "does not have an M2 or newer M-series chip"
EXCLUSIONS = [
    pytest.param({"version": "27.1"}, OLD_MACOS, id="macos-27.1"),
    pytest.param({"version": "27.0"}, OLD_MACOS, id="macos-27.0"),
    pytest.param({"version": "26.4"}, OLD_MACOS, id="macos-26"),
    pytest.param({"chip": "Apple M1"}, OLD_CHIP, id="m1"),
    pytest.param(
        {"outcome": "smaller"}, "refused a request of 8,192 tokens, so its context window is too small", id="window-small"
    ),
    pytest.param({"outcome": None}, "its context window has not been measured for this endpoint", id="window-unknown"),
]


async def _excluded(db, monkeypatch, mac: dict) -> None:
    """A Mac that fails one requirement and meets the other two."""
    facts = {"version": "27.2", "chip": "Apple M2"} | {key: mac[key] for key in ("version", "chip") if key in mac}
    _state(monkeypatch, **facts)
    if mac.get("outcome", "at_least"):
        await _keep(db, **facts, outcome=mac.get("outcome", "at_least"))


@pytest.mark.parametrize(("mac", "says"), EXCLUSIONS)
async def test_one_failed_requirement_refuses_apple_and_leaves_the_other_card_usable(
    client, db, seeded, fm, monkeypatch, mac, says
):
    await _excluded(db, monkeypatch, mac)

    # The test box: refused before the gate's row, with nothing sent.
    box = await client.post("/api/system/ai/test", json=TEST_BOX)
    assert box.status_code == 409 and says in box.json()["detail"], box.text
    assert box.json()["detail"].startswith("Nothing was sent to Apple's on-device model: ")
    assert box.json()["detail"].endswith("Another provider can be chosen there; LoonInspect does not switch by itself.")
    # The sentence reaches whoever asked the feature: it names what failed, never this Mac's version or chip.
    assert not any(value in box.json()["detail"] for value in ("27.1", "27.0", "26.4", "Apple M1"))

    # A feature naming the Apple card, and one naming none (Apple is the first saved card): the same
    # sentence, and neither endpoint is dialled. Nothing switched to the other card.
    for body in ({"question": QUESTION, "provider": "apple_fm"}, {"question": QUESTION}):
        refused = await client.post("/api/changes/prompt", json=body)
        assert refused.status_code == 409 and refused.json()["detail"] == box.json()["detail"], refused.text
    assert fm.requests == [] and await _ai_rows(db) == []

    # The other card, chosen by name, is asked and answers under its own rules.
    fm.window = 10**9
    chosen = await client.post("/api/changes/prompt", json={"question": QUESTION, "provider": "openai_compatible"})
    assert chosen.status_code == 200, chosen.text
    (request,) = fm.requests
    assert request.url.port == 11434 and json.loads(request.content)["model"] == "qwen3.5:2b-mlx"
    assert [row.payload["feature"] for row in await _ai_rows(db)] == ["changes_prompt"]

    # Save, Load models and Remove still work on the Apple card. Load models dials it, as it
    # must to show whether fm serve answers, and declares nothing of the fleet.
    card = {"baseUrl": BASE, "model": "system"}
    assert (await client.put("/api/system/ai/configs/apple_fm", json=card)).status_code == 200
    fm.requests.clear()
    listed = await client.post("/api/system/ai/models", json={"provider": "apple_fm", "baseUrl": BASE})
    assert listed.status_code == 200 and listed.json()["error"] is None, listed.text
    assert [model["id"] for model in listed.json()["models"]] == ["system"]
    (asked,) = fm.requests
    assert (asked.method, asked.url.path, asked.url.port) == ("GET", "/v1/models", 1976)
    assert {"feature": "ai_model_listing", "fields": []} in [row.payload for row in await _ai_rows(db)]
    assert (await client.delete("/api/system/ai/configs/apple_fm")).status_code == 204


async def test_a_mac_that_meets_all_three_at_the_minimum_is_used(client, db, seeded, fm):
    """macOS 27.2, an Apple M2, and a window of exactly 8,192 tokens, measured through the route."""
    assert (await client.post(CHECK)).json()["met"]
    fm.requests.clear()
    box = await client.post("/api/system/ai/test", json=TEST_BOX)
    assert box.status_code == 200 and box.json()["outcome"] == "answered", box.text
    (request,) = fm.requests
    assert request.url.port == 1976 and json.loads(request.content)["messages"][-1]["content"] == "hi"
    asked = await client.post("/api/changes/prompt", json={"question": QUESTION})
    assert asked.status_code == 200 and fm.requests[-1].url.port == 1976, asked.text
    assert [row.payload["feature"] for row in await _ai_rows(db)] == [requirements.FEATURE, "ai_test_box", "changes_prompt"]


async def test_a_short_prompt_cannot_get_past_the_minimum(client, db, fm):
    """A window of 4,096 tokens holds a two-letter prompt easily. It is still refused, measured or not:
    the requirement is the window, never whether this prompt would fit."""
    fm.window = 4096
    for measured in (False, True):
        if measured:
            assert _codes((await client.post(CHECK)).json())[2] == "window_too_small"
        refused = await client.post("/api/system/ai/test", json=TEST_BOX)
        assert refused.status_code == 409, refused.text
        assert ("is too small" if measured else "has not been measured") in refused.json()["detail"]
    # The stand-in answered every small measuring request, and none made a pass of it.
    assert fm.words == [1, 101, 8191 - OVERHEAD, 1, 8191 - OVERHEAD]
    assert all("hi" not in body["messages"][-1]["content"].split() for body in fm.bodies)
    assert [row.payload["feature"] for row in await _ai_rows(db)] == [requirements.FEATURE]


async def test_a_test_of_another_address_is_not_covered_by_the_saved_cards_measurement(client, fm, monkeypatch):
    assert (await client.post(CHECK)).json()["met"]
    fm.requests.clear()
    elsewhere = "http://host.docker.internal:1977/v1"
    _state(monkeypatch, endpoint=elsewhere)
    refused = await client.post("/api/system/ai/test", json=TEST_BOX | {"baseUrl": elsewhere})
    assert refused.status_code == 409 and "has not been measured" in refused.json()["detail"] and fm.requests == []


@pytest.mark.parametrize(("mac", "says"), [EXCLUSIONS[0], EXCLUSIONS[3], EXCLUSIONS[5]])
async def test_explain_says_apple_is_unavailable_and_asks_nothing(
    client, db, click, monkeypatch, real_apple_requirements, mac, says
):
    target, provider = click
    await _excluded(db, monkeypatch, mac)
    answer = (await client.post("/api/explain", json=target)).json()
    # The facts the page already holds still come back; only the model's part is withheld, with its own reason.
    assert answer["reason"] == "apple_unavailable" and answer["facts"] and answer["summary"] is None
    assert provider.requests == [] and await _ai_rows(db) == []


async def test_explain_answers_once_the_three_are_met(client, db, click, monkeypatch, real_apple_requirements):
    target, provider = click
    _state(monkeypatch)
    await _keep(db)
    provider.body = {
        "model": "system",
        "choices": [
            {"message": {"content": json.dumps({"summary": "Application changed.", "inference": None})}, "finish_reason": "stop"}
        ],
    }
    answer = (await client.post("/api/explain", json=target)).json()
    assert answer["reason"] is None and answer["summary"] == "Application changed.", answer
    # One call to the model. Its list names no window, so the measured one is what sized the request.
    assert len(provider.requests) == 1


@pytest.mark.parametrize(("mac", "says"), [EXCLUSIONS[0], EXCLUSIONS[3], EXCLUSIONS[5]])
async def test_the_summary_worker_fails_the_job_with_its_reason_and_dials_nothing(
    summary_db,
    monkeypatch,
    caplog,
    real_apple_requirements,
    mac,
    says,
):
    from app.ai import host_detect
    from app.models.schema import InventorySummaryJob as Job
    from app.models.schema import ShareLog
    from app.summaries.diagnostics import REASONS
    from app.summaries.service import collect, work_one

    session, tenant = summary_db
    # The summary fixture's card is at this address with a typed URL. Stated, as a container reads it.
    local = "http://127.0.0.1:1976/v1"
    monkeypatch.setattr(host_detect.platform, "system", lambda: "Linux")
    facts = {"version": "27.2", "chip": "Apple M2"} | {key: mac[key] for key in ("version", "chip") if key in mac}
    _state(monkeypatch, endpoint=local, **facts)
    monkeypatch.setattr(settings, "apple_fm_host_reach", "custom")
    if mac.get("outcome", "at_least"):
        card = requirements.card_of(local, "custom", "system")
        record = {
            "binding": requirements.binding(card, facts["version"], facts["chip"]),
            "outcome": mac.get("outcome", "at_least"),
        }
        assert await keep_window(session, Provider.apple_fm, base_url=local, model="system", host_reach="custom", window=record)
    await emit(session, snapshot())
    await collect(session)
    source = await emit(session, snapshot(version="2"))
    await collect(session)
    await work_one(tenant, transport=httpx.MockTransport(lambda r: pytest.fail("the Apple card was dialled")))
    await session.rollback()
    job = (await session.execute(select(Job.status, Job.reason).where(Job.source_id == source))).one()
    assert tuple(job) == ("failed", "apple_requirements_unmet")
    assert await session.scalar(select(ShareLog.id).where(ShareLog.tier == "ai")) is None
    assert REASONS["apple_requirements_unmet"] in caplog.text


async def test_the_summary_worker_asks_a_mac_that_meets_all_three(summary_db, monkeypatch, real_apple_requirements):
    """The real requirements, no stand-in, and a Mac that passes: the job completes on the Apple
    card. Without this a worker that failed every Apple job would pass the test above."""
    from app.ai import host_detect
    from app.models.schema import InventorySummaryJob as Job
    from app.models.schema import ShareLog
    from app.summaries.service import collect, work_one

    session, tenant = summary_db
    local = "http://127.0.0.1:1976/v1"
    monkeypatch.setattr(host_detect.platform, "system", lambda: "Linux")
    _state(monkeypatch, endpoint=local)
    monkeypatch.setattr(settings, "apple_fm_host_reach", "custom")
    card = requirements.card_of(local, "custom", "system")
    record = requirements.to_store(card, "27.2", "Apple M2", requirements.Measurement("at_least"))
    assert await keep_window(session, Provider.apple_fm, base_url=local, model="system", host_reach="custom", window=record)
    await emit(session, snapshot())
    await collect(session)
    source = await emit(session, snapshot(version="2"))
    await collect(session)
    calls = []

    async def respond(request):
        calls.append(request)
        reply = {"choices": [{"message": {"content": "Chrome moved to version 2."}, "finish_reason": "stop"}]}
        return httpx.Response(200, json=reply)

    await work_one(tenant, transport=httpx.MockTransport(respond))
    await session.rollback()
    job = (await session.execute(select(Job.status, Job.reason).where(Job.source_id == source))).one()
    assert tuple(job) == ("completed", None)
    assert [(call.url.host, call.url.port) for call in calls if call.method == "POST"] == [("127.0.0.1", 1976)]
    assert await session.scalar(select(ShareLog.id).where(ShareLog.tier == "ai")) is not None
