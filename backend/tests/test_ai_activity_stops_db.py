"""A model's own stop reaches AI Activity by name, though the feature records the run as unusable.

Explain and the test box in Settings > AI record a reply they cannot use as ``unusable``. When
Anthropic stopped the reply itself, with ``refusal`` or ``model_context_window_exceeded``, AI
Activity groups and filters the run by that stop, and still counts it as failed and as unusable
(Kyle, 2026-12-16). Its logical work follows: the outcome filter counts that work under the
stop, never under ``unusable``. Each test records real runs through the feature, against a
stand-in for Anthropic's endpoint, then reads AI Activity back. Needs Postgres, so it is gated on
RUN_DB_TESTS like its siblings.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.ai.explain_evidence import Evidence, Fact
from app.ai.providers import Provider, Wire
from app.core.ai_activity import OUTCOMES, activity_report
from app.core.ai_configs import save_config, saved_config
from app.core.ai_usage import work_event
from app.core.explain_completion import complete_explain
from app.models.schema import AIProviderConfig, AIUsageAttempt, AIUsageDaily, AIUsageWork
from tests.test_ai_test_box_db import ADMIN, KEY, Recorder, _body, _reset, _switches, accounts, client, pytestmark  # noqa: F401

FEATURES = ("explain", "ai_test_box")
BASE = "https://api.anthropic.com"
MODEL = "claude-haiku-4-5"
# Each outcome, and the reply fields Anthropic sends for that stop.
STOPS = {
    "context_window_exceeded": {"stop_reason": "model_context_window_exceeded"},
    "refused": {"stop_reason": "refusal", "stop_details": {"type": "refusal", "category": "cyber", "explanation": "Declined."}},
}


def _reply(**stop) -> dict:
    """Anthropic's reply with part of an answer written, ended by ``stop``."""
    return {
        "id": "msg_stand_in",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [{"type": "text", "text": "The count was"}],
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 4},
        **stop,
    }


def _stopped(outcome: str) -> dict:
    """Anthropic's reply when the model stopped partway."""
    return _reply(**STOPS[outcome])


def _unusable() -> dict:
    """An ordinary unusable reply: the model finished, but with prose where Explain needs its JSON."""
    return _reply(stop_reason="end_turn")


def _counts(report: dict) -> tuple[int, int, int]:
    """Attempts, then logical work: arrivals, and the work that failed."""
    return report["totals"]["attempts"], report["work"]["arrivals"], report["work"]["failed"]


async def _forget_runs(db) -> None:
    await db.rollback()
    for table in (AIUsageAttempt, AIUsageWork, AIUsageDaily):
        await db.execute(delete(table).where(table.feature.in_(FEATURES)))
    await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def runs(db):
    await _reset(db)
    await _forget_runs(db)
    await _switches(db, flag=True, consent=True)
    yield
    await _forget_runs(db)
    await _reset(db)


@pytest_asyncio.fixture(loop_scope="session")
async def anthropic_card(db):
    """The Anthropic card, saved for the run unless one already is, and removed again if this saved it."""
    saved_here = await saved_config(db, Provider.anthropic) is None
    if saved_here:
        await save_config(
            db,
            Provider.anthropic,
            host_reach=None,
            base_url=BASE,
            model=MODEL,
            reasoning_effort=None,
            api_key=KEY,
            clear_key=False,
            updated_by=ADMIN[0],
        )
        await db.commit()
    yield await saved_config(db, Provider.anthropic)
    if saved_here:
        await db.rollback()
        await db.execute(delete(AIProviderConfig).where(AIProviderConfig.provider == Provider.anthropic.value))
        await db.commit()


async def _assert_shown_by_its_stop(db, feature: str, outcome: str) -> None:
    await db.rollback()
    attempt = await db.scalar(select(AIUsageAttempt).where(AIUsageAttempt.feature == feature))
    assert (attempt.outcome, attempt.work_outcome) == (outcome, "unusable")
    today = datetime.now(UTC).date()
    report = await activity_report(db, today, today, purpose=feature)
    assert [(g["outcome"], g["attempts"], g["failed"], g["unusable"]) for g in report["groups"]] == [(outcome, 1, 1, 1)]
    assert (report["totals"]["failed"], report["totals"]["unusable"]) == (1, 1)
    assert {"id": outcome, "label": OUTCOMES[outcome]} in report["facets"]["outcomes"]
    # The outcome filter finds the run, and its logical work, by the stop and not by "unusable".
    by_stop = await activity_report(db, today, today, purpose=feature, outcome=outcome)
    assert (by_stop["state"], by_stop["totals"]["attempts"], by_stop["totals"]["unusable"]) == ("ready", 1, 1)
    assert (by_stop["work"]["arrivals"], by_stop["work"]["failed"]) == (1, 1)
    assert (await activity_report(db, today, today, purpose=feature, outcome="unusable"))["state"] == "no_matches"


async def _explain(db, card, body: dict) -> str:
    """One Explain run against a stand-in endpoint that answers with ``body``; Explain's result."""
    count = Fact("count", "Count", "7", model_eligible=True)
    rendered = Evidence((count,), frozenset({"count"})).for_model(context_tokens=2048, reserve_tokens=512)

    async def evidence():
        return rendered

    endpoint = Recorder(body=body)
    async with asyncio.timeout(5) as deadline:
        result = await complete_explain(
            db,
            evidence,
            provider=Provider.anthropic,
            wire=Wire.anthropic_messages,
            base=card.base_url,
            destination=card.base_url,
            host=None,
            model=card.model,
            key=KEY,
            config=card,
            fallback=False,
            deadline=deadline,
            transport=httpx.MockTransport(endpoint),
        )
    assert len(endpoint.requests) == 1
    return result


@pytest.mark.parametrize("outcome", sorted(STOPS))
async def test_an_explanation_the_model_stopped_shows_the_stop_in_ai_activity(db, runs, anthropic_card, outcome):
    assert await _explain(db, anthropic_card, _stopped(outcome)) == "unusable_reply"
    await _assert_shown_by_its_stop(db, "explain", outcome)


@pytest.mark.parametrize("outcome", sorted(STOPS))
async def test_the_unusable_filter_counts_no_work_the_model_stopped(db, runs, anthropic_card, outcome):
    # One ordinary unusable reply and one run the model stopped. Explain records both runs' work as
    # unusable; the stopped run's attempt shows the stop, and its work must follow the attempt.
    assert await _explain(db, anthropic_card, _unusable()) == "unusable_reply"
    assert await _explain(db, anthropic_card, _stopped(outcome)) == "unusable_reply"
    await db.rollback()
    attempts = (
        await db.execute(select(AIUsageAttempt.outcome, AIUsageAttempt.work_outcome).where(AIUsageAttempt.feature == "explain"))
    ).all()
    assert sorted(map(tuple, attempts)) == sorted([("answered", "unusable"), (outcome, "unusable")])
    assert (await db.scalars(select(AIUsageWork.outcome).where(AIUsageWork.feature == "explain"))).all() == ["unusable"] * 2
    today = datetime.now(UTC).date()
    for filters, counts in (
        ({}, (2, 2, 2)),
        ({"outcome": "unusable"}, (1, 1, 1)),
        ({"outcome": outcome}, (1, 1, 1)),
        ({"model": MODEL}, (2, 2, 2)),
        ({"model": MODEL, "outcome": "unusable"}, (1, 1, 1)),
        ({"model": MODEL, "outcome": outcome}, (1, 1, 1)),
        ({"model": "claude-opus-5-5", "outcome": "unusable"}, (0, 0, 0)),
    ):
        report = await activity_report(db, today, today, purpose="explain", **filters)
        assert _counts(report) == counts, filters


async def test_work_with_no_attempts_still_matches_by_its_own_outcome(db, runs, anthropic_card):
    # Work can end with no attempt, as an inventory summary dropped from the queue does. Its own
    # outcome is all the filter has to go by, so dropping the stopped run's work must keep it.
    await work_event(
        db, uuid.uuid4(), "explain", Provider.anthropic, "unusable", datetime.now(UTC), config=anthropic_card, requested=MODEL
    )
    await db.commit()
    assert await _explain(db, anthropic_card, _stopped("context_window_exceeded")) == "unusable_reply"
    await db.rollback()
    today = datetime.now(UTC).date()
    for filters, counts in (
        ({"outcome": "unusable"}, (0, 1, 1)),
        ({"model": MODEL, "outcome": "unusable"}, (0, 1, 1)),
        ({"outcome": "context_window_exceeded"}, (1, 1, 1)),
        ({}, (1, 2, 2)),
    ):
        report = await activity_report(db, today, today, purpose="explain", **filters)
        assert _counts(report) == counts, filters


@pytest.mark.parametrize("outcome", sorted(STOPS))
async def test_a_test_box_send_the_model_stopped_shows_the_stop_in_ai_activity(client, db, runs, monkeypatch, outcome):  # noqa: F811
    endpoint = Recorder(body=_stopped(outcome))
    monkeypatch.setattr("app.api.ai.transport_override", httpx.MockTransport(endpoint))
    anthropic = {"provider": "anthropic", "baseUrl": BASE, "model": MODEL, "apiKey": KEY, "reasoningEffort": None}
    response = await client.post("/api/system/ai/test", json=_body(**anthropic))
    assert response.status_code == 200, response.text
    assert (response.json()["outcome"], response.json()["content"]) == (outcome, "")
    assert len(endpoint.requests) == 1
    await _assert_shown_by_its_stop(db, "ai_test_box", outcome)
