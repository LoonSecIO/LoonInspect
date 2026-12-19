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
from sqlalchemy import select

from app.ai.providers import Provider
from app.core import apple_requirements as requirements
from app.core.ai_configs import keep_window
from app.core.config import settings
from tests.explain_http_fixtures import click  # noqa: F401
from tests.test_changes_prompt_db import (  # noqa: F401
    QUESTION,
    _ai_rows,
    _reset,
    _saved,
    _switches,
    accounts,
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
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("connection refused")
        body = json.loads(request.content)
        counted = OVERHEAD + self.per_word * len(body["messages"][-1]["content"].split())
        if counted >= self.window:
            error = {"message": "The session's transcript exceeded the model's context size.", "type": "server_error"}
            return httpx.Response(self.refusal, json={"error": error})
        reply = {"model": "system", "choices": [{"message": {"role": "assistant", "content": "I"}, "finish_reason": "length"}]}
        if self.usage:
            reported = min(counted, self.reports_at_most or counted)
            reply["usage"] = {"prompt_tokens": reported, "completion_tokens": 2, "total_tokens": reported + 2}
        return httpx.Response(200, json=reply)

    @property
    def bodies(self) -> list[dict]:
        return [json.loads(request.content) for request in self.requests]

    @property
    def words(self) -> list[int]:
        return [len(body["messages"][-1]["content"].split()) for body in self.bodies]


def _state(monkeypatch, *, version: str = "27.2", chip: str = "Apple M2", endpoint: str = BASE) -> None:
    """What the operator states about the Mac that runs fm serve, as a container reads it."""
    for name, value in (("endpoint", endpoint), ("reach", "docker_desktop"), ("version", version), ("chip", chip)):
        monkeypatch.setattr(settings, f"apple_fm_host_{name}", value)


async def _keep(db, *, version: str = "27.2", chip: str = "Apple M2", outcome: str = "at_least") -> None:
    """A measurement already on the saved card, taken against this version and chip."""
    card = requirements.card_of(BASE, None, "system")
    record = requirements.to_store(card, version, chip, requirements.Measurement(outcome))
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
    # words only, one token asked back, and to the saved card's own address.
    assert fm.words == [1, 101, 8191 - OVERHEAD]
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


async def test_a_measurement_that_cannot_finish_leaves_the_last_verdict_standing(client, fm):
    assert (await client.post(CHECK)).json()["met"]
    fm.down = True
    again = (await client.post(CHECK)).json()
    assert again["met"] and _codes(again)[2] == "window_ok" and "Connection refused" in again["measurementError"]


async def test_nothing_is_measured_until_the_version_and_chip_are_known(client, db, fm, monkeypatch):
    _state(monkeypatch, version="", chip="")
    body = (await client.post(CHECK)).json()
    assert _codes(body) == ["macos_not_stated", "chip_not_stated", "window_not_measured"] and body["measurementError"] is None
    assert fm.requests == [] and await _ai_rows(db) == []
    # A statement about another endpoint is no statement about this one.
    _state(monkeypatch, endpoint="http://host.docker.internal:1977/v1")
    assert _codes((await client.post(CHECK)).json())[:2] == ["macos_not_stated", "chip_not_stated"] and fm.requests == []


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


# --- the refusal, in each place an Apple call passes ----------------------------------------------

EXCLUSIONS = [
    pytest.param({"version": "27.1"}, "is on macOS 27.1, and LoonInspect needs 27.2 or later", id="macos-27.1"),
    pytest.param({"version": "27.0"}, "is on macOS 27.0, and LoonInspect needs 27.2 or later", id="macos-27.0"),
    pytest.param({"version": "26.4"}, "is on macOS 26.4, and LoonInspect needs 27.2 or later", id="macos-26"),
    pytest.param({"chip": "Apple M1"}, "has an Apple M1, and LoonInspect needs an M2 or newer M-series chip", id="m1"),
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

    # Save, Load models and Remove still work on the Apple card.
    card = {"baseUrl": BASE, "model": "system"}
    assert (await client.put("/api/system/ai/configs/apple_fm", json=card)).status_code == 200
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
    # The stand-in answered both small measuring requests, and neither made a pass of it.
    assert fm.words == [1, 101, 8191 - OVERHEAD]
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
        record = requirements.to_store(card, facts["version"], facts["chip"], requirements.Measurement("at_least"))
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
