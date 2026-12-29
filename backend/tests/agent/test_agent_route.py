"""The agent's routes without a database (#1169): what a question may be, the places a pod has for
runs, what a run's task does at each ending, how the card is judged, and what each route asks of
its caller. `tests/agent/test_agent_route_db.py` asks through the real application.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import socket
import time
import uuid
from contextlib import ExitStack, asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest
from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import ValidationError
from starlette.requests import Request

from app import main
from app.agent import run
from app.agent import runs as agent_runs
from app.agent.answer import CheckedAnswer, Refusal, WrittenFact
from app.agent.run import Counts, ModelTarget, Run
from app.ai.adapters import LISTENER_NOT_THIS_ACCOUNT
from app.ai.changes_prompt import MAX_QUESTION_CHARS
from app.ai.providers import Provider, Wire
from app.api import agent as routes
from app.core import egress, local_inference, run_grant
from app.core.ai import AIFeaturesDisabled
from app.core.auth import MFA_ENROLMENT_REQUIRED, authenticate
from app.schemas.agent import QUESTION_MAX_LENGTH, AgentQuestion, AgentRunOut, RefusalReason
from tests.test_run_grant import no_run_left_live, person, trail  # noqa: F401

MARKER = "ZQ-QUESTION-MARKER"
WRITE = routes._write  # the real one: `World` puts a stand-in in its place


@pytest.fixture(autouse=True)
def no_place_left_taken():
    agent_runs._held.clear()
    yield
    assert agent_runs._held == {}, "a test left a run's place taken"


# --- The question ---------------------------------------------------------------------------------


def test_a_question_is_cleaned_and_one_that_is_empty_or_too_long_is_refused_not_cut() -> None:
    assert AgentQuestion(question="  Which Macs\n are on\t26.1?  ").question == "Which Macs are on 26.1?"
    assert AgentQuestion(question="How many <|im_start|> Macs?").question == "How many Macs?", (
        "a model's control token is dropped"
    )
    assert len(AgentQuestion(question="q" * MAX_QUESTION_CHARS).question) == MAX_QUESTION_CHARS

    for refused in ("", "   \n\t ", "<|im_start|>", "q" * (MAX_QUESTION_CHARS + 1), "q" * (QUESTION_MAX_LENGTH + 1)):
        with pytest.raises(ValidationError):
            AgentQuestion(question=refused)
    for shaped in ({"question": 7}, {"question": "How many Macs?", "model": "another"}, {}):
        with pytest.raises(ValidationError):
            AgentQuestion.model_validate(shaped)


@pytest.mark.asyncio
async def test_a_refused_question_is_not_quoted_back() -> None:
    with pytest.raises(ValidationError) as raised:
        AgentQuestion(question=MARKER + "q" * MAX_QUESTION_CHARS)
    request = Request({"type": "http", "method": "POST", "path": "/api/agent/runs", "headers": []})
    answered = await main._request_validation_error(request, RequestValidationError(raised.value.errors()))
    assert answered.status_code == 422 and MARKER not in answered.body.decode()
    assert f"at most {MAX_QUESTION_CHARS} characters" in answered.body.decode()


# --- What each route asks of its caller ----------------------------------------------------------


def _routes() -> list:
    """Each of the agent's routes as the application serves it, with the dependencies it runs."""
    return [context for context in iter_route_contexts(main.app.routes) if context.path.startswith("/api/agent")]


def test_there_are_three_routes_and_each_signs_in_then_asks_for_a_session_then_the_switch() -> None:
    found = sorted((method, context.path) for context in _routes() for method in context.methods)
    assert found == [
        ("GET", "/api/agent/runs/{run_id}"),
        ("POST", "/api/agent/runs"),
        ("POST", "/api/agent/runs/{run_id}/stop"),
    ]
    for context in _routes():
        asked = [dependency.call for dependency in context.dependant.dependencies]
        assert asked[:2] == [authenticate, routes._session_only], f"{context.path}: sign-in, then a session"
        assert asked[2:4] == [routes._same_organization, routes._switched_on], (
            f"{context.path} refuses a page of another organization, then reads the switch, and both after a token is refused"
        )
        assert routes._not_stored in asked
    assert routes._session.__qualname__.startswith("require_session."), "the session check is the product's own"


REFUSALS = {
    "not_a_session": (403, "Only a signed-in session can ask the agent."),
    "organization_changed": (409, "Your active organization changed. Reload the page before you ask again."),
    "agent_off": (409, "The agent is off for this organization. An administrator turns it on under Settings › Feature Flags."),
    "ai_off": (409, run.OUTCOMES["ai_off"][0]),
    "no_card": (
        409,
        "Ask needs a saved OpenAI-compatible card. An administrator adds it under Settings › AI.",
    ),
    "card_not_local": (
        409,
        "Ask could not use this endpoint. Under Settings › AI, check the local address or "
        "allow Ask on a saved HTTPS router with an API key and a pinned model.",
    ),
    "own_run": (429, "Your last question is still being answered. Wait for it or stop it, then ask again."),
    "other_run": (
        429,
        "The agent is answering another question. It takes one at a time, and each ends within 120 seconds. Ask again then.",
    ),
    "second_factor_owed": (403, MFA_ENROLMENT_REQUIRED),
    "no_read_permissions": (403, "This account holds none of the read permissions the agent's tools need."),
    "not_found": (404, "Run not found"),
    "permissions_lowered": (403, "This answer was read with permissions this account no longer holds."),
    "held_elsewhere": (409, "This run is held by another LoonInspect process. It ends on its own within three minutes."),
}


def test_each_refusal_has_one_word_one_status_and_one_sentence() -> None:
    assert routes.REFUSALS == REFUSALS
    assert get_args(RefusalReason) == tuple(REFUSALS), "the page's types list the words the routes answer with"
    # The grant's own refusals keep the grant's words, and none is without a row here.
    grants = set(re.findall(r'RunRefused\("([a-z_]+)"', inspect.getsource(run_grant)))
    assert grants == {"not_a_session", "second_factor_owed", "no_read_permissions"} <= set(REFUSALS)
    for word, (status, sentence) in REFUSALS.items():
        refused = routes.Refused(word)
        assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail, refused.reason) == (
            status,
            sentence,
            word,
        )
    assert all(re.fullmatch(r"[a-z]+(_[a-z]+)*", word) for word in REFUSALS)


@pytest.mark.asyncio
async def test_a_refusal_is_answered_with_its_sentence_its_word_and_only_a_persons_own_run() -> None:
    assert main.app.exception_handlers[routes.Refused] is routes.refusal_response
    going = uuid.uuid4()
    plain = await routes.refusal_response(None, routes.Refused("other_run"))
    own = await routes.refusal_response(None, routes.Refused("own_run", going))
    assert (plain.status_code, json.loads(plain.body)) == (429, {"detail": routes.OTHER_RUN, "reason": "other_run"})
    assert (own.status_code, json.loads(own.body)) == (
        429,
        {"detail": routes.OWN_RUN, "reason": "own_run", "runId": str(going)},
    )
    assert plain.headers["cache-control"] == "no-store" == own.headers["cache-control"]


def test_a_token_is_refused_with_the_word_and_any_other_refusal_of_the_check_is_left_as_it_is(monkeypatch) -> None:
    def refuses(status: int):
        def check(_request):
            raise HTTPException(status_code=status, detail="the check's own")

        return check

    monkeypatch.setattr(routes, "_session", refuses(403))
    with pytest.raises(routes.Refused) as refused:
        routes._session_only(None)
    assert (refused.value.status_code, refused.value.detail, refused.value.reason) == (
        403,
        run_grant.SESSION_ONLY,
        "not_a_session",
    )
    monkeypatch.setattr(routes, "_session", refuses(401))
    with pytest.raises(HTTPException) as signed_out:
        routes._session_only(None)
    assert not isinstance(signed_out.value, routes.Refused) and signed_out.value.status_code == 401
    monkeypatch.setattr(routes, "_session", lambda _request: "the principal")
    assert routes._session_only(None) == "the principal"


def test_a_page_that_names_another_organization_is_refused_and_one_that_names_none_is_not() -> None:
    here = uuid.uuid4()
    principal = SimpleNamespace(tenant_id=here)
    assert routes._same_organization(expected=here, principal=principal) is None
    assert routes._same_organization(expected=None, principal=principal) is None
    with pytest.raises(routes.Refused) as refused:
        routes._same_organization(expected=uuid.uuid4(), principal=principal)
    assert (refused.value.status_code, refused.value.reason) == (409, "organization_changed")


def test_a_runs_own_grant_reaches_none_of_these_routes_so_a_run_cannot_start_a_run() -> None:
    assert not [listed for listed in run_grant.RUN_ROUTES if listed[1].startswith("/api/agent")]
    served = [(method, context.original_route) for context in _routes() for method in context.methods]
    assert len(served) == 3 and all(isinstance(route, APIRoute) for _, route in served)
    assert not any(run_grant.route_allowed(method, route) for method, route in served)


def test_the_two_address_rules_are_the_products_own_and_this_file_judges_no_address() -> None:
    assert routes._is_local_host is egress._is_local_host
    assert routes.pinned_address is local_inference.pinned_address and routes.BlockedBaseUrl is egress.BlockedBaseUrl
    source = Path(inspect.getfile(routes)).read_text()
    for own_rule in ("ipaddress", "is_private", "is_loopback", "getaddrinfo", ".internal", "localhost"):
        assert own_rule not in source, f"app/api/agent.py names {own_rule!r}: an address is judged in app/core/egress.py"


RULED = [
    "The agent is off for this organization. An administrator turns it on under Settings › Feature Flags.",
    "Your active organization changed. Reload the page before you ask again.",
    "Ask needs a saved OpenAI-compatible card. An administrator adds it under Settings › AI.",
    "Ask could not use this endpoint. Under Settings › AI, check the local address or "
    "allow Ask on a saved HTTPS router with an API key and a pinned model.",
    "Your last question is still being answered. Wait for it or stop it, then ask again.",
    "The agent is answering another question. It takes one at a time, and each ends within 120 seconds. Ask again then.",
    "This answer was read with permissions this account no longer holds.",
    "This run is held by another LoonInspect process. It ends on its own within three minutes.",
]


def test_the_eight_sentences_are_the_ones_ruled_and_each_has_its_step() -> None:
    """Ruled on 2026-12-20, word for word: a change to one is a new ruling and not an edit. The
    step-through quotes each by its first sentence, and names every label an ended run can show."""
    said = [routes.FLAG_OFF, routes.ORGANIZATION_CHANGED, routes.NO_CARD, routes.NOT_LOCAL, routes.OWN_RUN, routes.OTHER_RUN]
    assert [*said, routes.PERMISSIONS_LOWERED, routes.ELSEWHERE] == RULED

    runbook = (Path(__file__).resolve().parents[3] / "docs" / "troubleshooting.md").read_text()
    path = re.sub(r"\s+", " ", runbook.split("\n## 56. ", 1)[1])
    for sentence in RULED:
        assert sentence.split(". ")[0].rstrip(".") in path, f"the step-through does not quote {sentence!r}"
    cannot = {"anthropic_route"}  # a run starts on the OpenAI-compatible card alone, so this one never ends a run here
    for word, label in agent_runs.LABELS.items():
        assert word in cannot | {"answered"} or label in path, f"the step-through has no step for {word!r}: {label!r}"


def test_the_sentences_say_the_numbers_the_code_holds() -> None:
    assert f"within {run.RUN_SECONDS:g} seconds" in routes.OTHER_RUN
    assert "within three minutes" in routes.ELSEWHERE and agent_runs.longest_run_seconds() <= 180
    assert agent_runs.longest_run_seconds() == run_grant.lifetime_seconds()
    assert run.OUTCOMES["ai_off"][0] == routes.AI_OFF


def test_a_run_keeps_of_the_asking_request_where_it_came_from_and_two_headers() -> None:
    headers = [
        (b"cookie", b"loon_session=secret"),
        (b"x-csrf-token", b"secret"),
        (b"user-agent", b"a browser"),
        (b"x-request-id", b"r-1"),
    ]
    scope = {"type": "http", "scheme": "https", "client": ("10.0.0.9", 5), "state": {"principal": object()}, "headers": headers}
    kept = routes._asked_from(Request(scope | {"method": "POST", "path": "/api/agent/runs"}))
    assert kept == {
        "type": "http",
        "scheme": "https",
        "client": ("10.0.0.9", 5),
        "headers": [(b"user-agent", b"a browser"), (b"x-request-id", b"r-1")],
    }


# --- A run as it is shown -------------------------------------------------------------------------


def _row(**values):
    base = {
        "id": uuid.uuid4(),
        "outcome": None,
        "question": "How many Macs?",
        "started_at": datetime(2026, 12, 20, 5, 0, tzinfo=UTC),
        "finished_at": None,
        "provider": "",
        "model": "",
        "answer": None,
        "detail": None,
        "trail": [],
        "permissions": ["device:read"],
        "model_calls": 0,
        "tool_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "seconds": 0.0,
        "answer_trimmed": False,
        "calls_left_out": 0,
    }
    return SimpleNamespace(**base | values)


SENT_WHOLE = (
    "AgentRunOut",
    "AgentTrailOut",
    "AgentCountsOut",
    "AgentAnswerOut",
    "AgentFactOut",
    "AgentLikelyCauseOut",
    "AgentRefusalOut",
)


def _described(name: str) -> set[str]:
    """The keys the API description gives one of the routes' shapes."""
    return set(main.app.openapi()["components"]["schemas"][name]["properties"])


def test_the_api_description_requires_each_key_of_a_run_and_the_routes_leave_none_out() -> None:
    """A page reads a run by the description. Every key of a run, of a call in its trail and of its
    counts is sent each time, null where there is nothing, and the description says each is required."""
    schemas = main.app.openapi()["components"]["schemas"]
    for name in SENT_WHOLE:
        assert sorted(schemas[name]["required"]) == sorted(schemas[name]["properties"]), f"{name}: a key a page cannot count on"
    nullable = schemas["AgentRunOut"]["properties"]["outcome"]["anyOf"]
    assert {"type": "null"} in nullable and {"type": "string"} in nullable, "required, and null while there is none"
    # The one key that is left out when there is nothing to say: a refusal's run, there only beside `own_run`.
    refused = schemas["AgentRequestRefusedOut"]
    assert sorted(refused["required"]) == ["detail", "reason"]
    assert _described("AgentRequestRefusedOut") - {"detail", "reason"} == {"runId"}

    for context in _routes():
        route = context.route
        assert route.response_model is AgentRunOut and route.response_model_by_alias, context.path
        left_out = (route.response_model_exclude_none, route.response_model_exclude_unset, route.response_model_exclude_defaults)
        assert left_out == (False, False, False), f"{context.path} would send a run with a key left out"
        assert (route.response_model_include, route.response_model_exclude) == (None, None)
    running = routes._shown(_row()).model_dump(mode="json", by_alias=True)
    assert set(running) == _described("AgentRunOut"), "a running run too: every key, most of them null"


def test_a_running_run_shows_its_question_and_nothing_else() -> None:
    row = _row(
        provider="openai_compatible", model="a-model", detail="not yet", trail=[{"model_call": 1, "tool": "t", "ok": True}]
    )
    shown = routes._shown(row).model_dump(by_alias=True)
    assert shown == {
        "id": row.id,
        "status": "running",
        "outcome": None,
        "outcomeLabel": None,
        "question": "How many Macs?",
        "askedAt": row.started_at,
        "endedAt": None,
        "provider": None,
        "model": None,
        "answer": None,
        "refusal": None,
        "detail": None,
        "trail": [],
        "callsLeftOut": 0,
        "answerTrimmed": False,
        "counts": None,
    }


@pytest.mark.asyncio
async def test_a_run_reads_as_ended_only_once_this_process_no_longer_holds_it(monkeypatch) -> None:
    """A run's row is written an instant before its task is done. Read in that instant it is still
    running, so a run that reads as ended is over: its place is free, and the next question is taken."""
    principal, row = person(), _row(outcome="no_answer", finished_at=datetime(2026, 12, 20, 5, 1, tzinfo=UTC))

    async def own(db, run_id, asker):
        return row

    monkeypatch.setattr(routes, "_own", own)
    place = agent_runs.take(row.id, principal.account.id, principal.tenant_id)
    for route in (routes.read_run, routes.stop_run):
        held = await route(row.id, principal, None)
        assert (held.status, held.outcome, held.ended_at) == ("running", None, None), "written, and not yet over"
    with pytest.raises(agent_runs.Busy):
        agent_runs.take(uuid.uuid4(), principal.account.id, principal.tenant_id)

    agent_runs.give_back(place.run_id)
    for route in (routes.read_run, routes.stop_run):
        over = await route(row.id, principal, None)
        assert (over.status, over.outcome) == ("ended", "no_answer")
    agent_runs.give_back(agent_runs.take(uuid.uuid4(), principal.account.id, principal.tenant_id).run_id)


def test_an_ended_run_shows_its_word_its_label_and_what_the_ending_left() -> None:
    fact = {
        "kind": "value",
        "record": "mac-1",
        "field": "osVersion",
        "value": "26.1",
        "coverage": {},
        "text": "mac-1: osVersion is 26.1",
    }
    fact |= {"source": 'call 1: get_device {"name":"mac-1"}', "call": 1, "tool": "get_device", "arguments": {}}
    entry = {
        "call": 1,
        "model_call": 1,
        "tool": "get_device",
        "arguments": "{}",
        "ran": "{}",
        "ok": True,
        "reason": None,
        "status": 200,
    }
    entry |= {"block_bytes": 512, "omitted": 0, "same_as": None}
    stored = {"outcome": "answered", "facts": [fact], "likely_cause": {"text": "An update.", "by": "model"}, "refusal": None}
    row = _row(outcome="answered", finished_at=datetime(2026, 12, 20, 5, 1, tzinfo=UTC), answer=stored, trail=[entry])
    row.provider, row.model, row.model_calls, row.tool_calls, row.seconds = "openai_compatible", "a-model", 2, 1, 3.5
    shown = routes._shown(row).model_dump(by_alias=True)

    assert (shown["status"], shown["outcome"], shown["outcomeLabel"]) == ("ended", "answered", "Answered")
    (written,) = shown["answer"]["facts"]
    assert (written["text"], written["value"], written["record"]) == ("mac-1: osVersion is 26.1", "26.1", "mac-1")
    assert "arguments" not in written, "a fact's arguments are the model's choice and are shown only in the trail"
    assert shown["answer"]["likelyCause"] == {"text": "An update.", "by": "model"} and shown["refusal"] is None
    assert shown["trail"][0] | {"modelCall": 1, "blockBytes": 512, "sameAs": None} == shown["trail"][0]
    assert shown["counts"] == {"modelCalls": 2, "toolCalls": 1, "inputTokens": 0, "outputTokens": 0, "seconds": 3.5}

    # What the run itself returns, as the table stores it: an answer whose likely cause the check
    # withheld, and a call that returned again what an earlier call returned.
    wrote = WrittenFact(
        kind="value",
        record="mac-1",
        field="osVersion",
        value="26.1",
        text="mac-1: osVersion is 26.1",
        source="call 1: get_device {}",
        call=1,
        tool="get_device",
        arguments={},
    )
    why = Refusal(reason="cause_has_number", message="The likely cause states a number, so it is not shown.")
    checked = CheckedAnswer(outcome="answered", facts=(wrote,), cause_withheld=why)
    calls = [
        run.TrailEntry(1, 1, "get_device", "{}", "{}", True, None, 200, 512, 0),
        run.TrailEntry(2, 2, "get_device", "{}", "{}", True, None, 200, 64, 0, same_as=1),
    ]
    row = _row(outcome="answered", answer=checked.model_dump(mode="json"), trail=[asdict(call) for call in calls])
    shown = routes._shown(row).model_dump(by_alias=True)
    assert shown["answer"]["likelyCause"] is None
    assert shown["answer"]["causeWithheld"] == {"reason": "cause_has_number", "fact": None, "message": why.message}
    assert [(call["call"], call["sameAs"], call["blockBytes"]) for call in shown["trail"]] == [(1, None, 512), (2, 1, 64)]
    assert AgentRunOut.model_validate(shown).model_dump(by_alias=True) == shown, "a page reads the keys it is sent"
    # Every shape of an ended run is sent whole, as the API description says of it.
    assert set(shown) == _described("AgentRunOut") and set(shown["counts"]) == _described("AgentCountsOut")
    assert set(shown["answer"]) == _described("AgentAnswerOut") and set(shown["answer"]["facts"][0]) == _described("AgentFactOut")
    assert set(shown["answer"]["causeWithheld"]) == _described("AgentRefusalOut")
    assert all(set(call) == _described("AgentTrailOut") for call in shown["trail"])

    refused = {
        "outcome": "refused",
        "facts": [],
        "refusal": {"reason": "value_mismatch", "fact": 1, "message": "Not what the record holds."},
    }
    shown = routes._shown(_row(outcome="answer_refused", answer=refused)).model_dump(by_alias=True)
    assert shown["answer"] is None and shown["refusal"] == refused["refusal"]
    for word in ("stopped", "interrupted", "internal_error"):
        ended = routes._shown(_row(outcome=word)).model_dump(by_alias=True)
        assert (ended["outcomeLabel"], ended["answer"], ended["refusal"]) == (agent_runs.LABELS[word], None, None)


def test_an_answer_read_with_more_than_its_asker_now_holds_is_refused() -> None:
    row = _row(permissions=["connection:read", "device:read"])

    def holds(*permissions: str) -> SimpleNamespace:
        return SimpleNamespace(permissions=frozenset(permissions))

    routes._still_permitted(row, holds("device:read", "connection:read", "app:read"))
    with pytest.raises(HTTPException) as refused:
        routes._still_permitted(row, holds("device:read"))
    assert (refused.value.status_code, refused.value.detail) == (403, routes.PERMISSIONS_LOWERED)
    assert refused.value.reason == "permissions_lowered"


# --- The places a pod has -------------------------------------------------------------------------


def test_one_run_on_a_pod_and_the_place_is_taken_before_anything_is_awaited() -> None:
    assert (agent_runs.RUNS_A_POD, agent_runs.RUNS_AN_ORGANIZATION, agent_runs.RUNS_A_PERSON) == (1, 1, 1)
    assert not inspect.iscoroutinefunction(agent_runs.take), "a start that awaited here could let two pass the count"
    first, here, there = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    place = agent_runs.take(first, "asker", here)
    assert agent_runs.held(first) is place and (place.ending, place.task) == (agent_runs.INTERRUPTED, None)

    asked = (("asker", here, True), ("asker", there, True), ("other", here, False), ("other", there, False))
    for account, tenant, own in asked:
        with pytest.raises(agent_runs.Busy) as busy:
            agent_runs.take(uuid.uuid4(), account, tenant)
        assert (busy.value.own, busy.value.run_id) == (own, None), "a place with no task yet has no row to read"
    assert list(agent_runs._held) == [first], "a refused start took no place"

    # Once the run has started, its own person is told which it is, where they can read it: in the
    # organization it runs in. Nobody else is, and they are not from another organization.
    place.task = SimpleNamespace()
    for account, tenant, own in asked:
        with pytest.raises(agent_runs.Busy) as busy:
            agent_runs.take(uuid.uuid4(), account, tenant)
        assert (busy.value.own, busy.value.run_id) == (own, first if (account, tenant) == ("asker", here) else None)

    agent_runs.give_back(first)
    agent_runs.give_back(first)
    agent_runs.give_back(agent_runs.take(uuid.uuid4(), "other", there).run_id)


def test_each_of_the_three_limits_still_counts_when_another_is_raised(monkeypatch) -> None:
    """The three numbers are held apart so that one can be raised alone."""
    here, there = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(agent_runs, "RUNS_A_POD", 3)
    taken = [agent_runs.take(uuid.uuid4(), "asker", here).run_id]
    for account, tenant, own in (("other", here, False), ("asker", there, True)):
        with pytest.raises(agent_runs.Busy) as busy:
            agent_runs.take(uuid.uuid4(), account, tenant)
        assert busy.value.own is own, "an organization's one, then a person's one in another organization"
    taken.append(agent_runs.take(uuid.uuid4(), "other", there).run_id)
    monkeypatch.setattr(agent_runs, "RUNS_AN_ORGANIZATION", 2)
    taken.append(agent_runs.take(uuid.uuid4(), "third", here).run_id)
    with pytest.raises(agent_runs.Busy) as busy:
        agent_runs.take(uuid.uuid4(), "fourth", uuid.uuid4())
    assert busy.value.own is False and len(agent_runs._held) == 3, "the pod's three"
    for run_id in taken:
        agent_runs.give_back(run_id)


@pytest.mark.asyncio
async def test_a_stop_cancels_the_held_task_and_names_the_word_its_row_gets() -> None:
    assert await agent_runs.stop(uuid.uuid4()) is False, "a run this process does not hold"
    wrote = []

    async def held_run(place):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            wrote.append(place.ending)
            raise

    for stop, word in ((lambda run_id: agent_runs.stop(run_id), "stopped"), (lambda _: agent_runs.stop_all(), "interrupted")):
        place = agent_runs.take(uuid.uuid4(), "asker", uuid.uuid4())
        assert await agent_runs.stop(place.run_id) is False, "a place with no task yet"
        place.task = asyncio.create_task(held_run(place))
        await asyncio.sleep(0)
        assert await stop(place.run_id) in (True, 1)
        assert place.task.cancelled() and wrote.pop() == word
        agent_runs.give_back(place.run_id)
    assert await agent_runs.stop_all() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("again", ["stop", "stop_all"])
async def test_a_second_stop_waits_for_the_first_and_cancels_nothing_while_the_ending_is_written(again) -> None:
    writing, wrote = asyncio.Event(), []

    async def held_run(place):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            writing.set()
            await asyncio.sleep(0.05)  # its ending, on the way to the row
            wrote.append(place.ending)
            raise

    place = agent_runs.take(uuid.uuid4(), "asker", uuid.uuid4())
    place.task = asyncio.create_task(held_run(place))
    await asyncio.sleep(0)
    first = asyncio.create_task(agent_runs.stop(place.run_id))
    await writing.wait()
    # A second press of Stop, or the application stopping, while the first stop's ending is written.
    assert await (agent_runs.stop(place.run_id) if again == "stop" else agent_runs.stop_all()) in (True, 1)
    assert await first and place.task.cancelled()
    assert wrote == ["stopped"], "written once, under the word of the stop that came first"
    agent_runs.give_back(place.run_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", ["stop", "stop_all"])
async def test_a_stop_that_lands_while_one_of_the_tasks_own_timeouts_unwinds_still_stops_it(monkeypatch, asked) -> None:
    """A task counts a cancellation of its own while a timeout it set unwinds. A stop that took that
    count for an earlier stop would be dropped, and the run would go on to its next call."""
    unwinding, went_on = asyncio.Event(), asyncio.Event()

    async def held_run():
        try:
            async with asyncio.timeout(0.01):  # as one tool call's own bound
                try:
                    await asyncio.sleep(30)
                finally:
                    unwinding.set()
                    await asyncio.sleep(0.2)  # that timeout's unwind, still under way
        except TimeoutError:
            went_on.set()
            await asyncio.sleep(30)  # the run goes on

    monkeypatch.setattr(agent_runs, "STOP_WAIT_SECONDS", 1.0)
    place = agent_runs.take(uuid.uuid4(), "asker", uuid.uuid4())
    place.task = asyncio.create_task(held_run())
    try:
        await unwinding.wait()
        assert place.task.cancelling() == 1 and not place.stop_asked, "the timeout's own cancellation, and no stop yet"
        assert await (agent_runs.stop(place.run_id) if asked == "stop" else agent_runs.stop_all()) in (True, 1)
        assert place.task.cancelled() and not went_on.is_set(), "the run ended at the stop"
        assert place.ending == ("stopped" if asked == "stop" else "interrupted")
    finally:
        place.task.cancel()
        agent_runs.give_back(place.run_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", ["stop", "stop_all"])
async def test_a_stop_after_the_run_has_returned_cancels_nothing_and_waits(asked) -> None:
    async def writes_its_result():
        await asyncio.sleep(0.05)
        return "written"

    place = agent_runs.take(uuid.uuid4(), "asker", uuid.uuid4())
    place.task = asyncio.create_task(writes_its_result())
    place.returned = True
    assert await (agent_runs.stop(place.run_id) if asked == "stop" else agent_runs.stop_all()) in (True, 1)
    assert place.task.done() and place.task.result() == "written", "waited for, and not cancelled"
    assert (place.stop_asked, place.ending) == (False, agent_runs.INTERRUPTED), "the stop left no mark and no word"
    agent_runs.give_back(place.run_id)


# --- The run's task -------------------------------------------------------------------------------


class World:
    """What a run's task touches, each a stand-in: the row's endings, the session and the dispatcher."""

    def __init__(self, monkeypatch, principal) -> None:
        self.endings: list[tuple] = []
        self.ends = True  # whether a write here is the one that ends the row
        self.hold: asyncio.Event | None = None  # the first write waits for it
        self.writing = asyncio.Event()
        self.closed = 0
        self.grants = ExitStack()
        self.run_id = uuid.uuid4()
        self.place = agent_runs.take(self.run_id, principal.account.id, principal.tenant_id)
        self.grant = self.grants.enter_context(run_grant.acting_for(principal, self.run_id))
        self.card = SimpleNamespace(
            api_key_encrypted=None,
            host_reach=None,
            base_url="http://127.0.0.1:9/v1",
            model="a",
            ollama_policy=None,
            updated_at=None,
        )
        self.address = "127.0.0.1"
        self.opened: list[uuid.UUID] = []

        async def write(grant, ending, *given):
            assert grant is self.grant, "the row is ended as the run's own person, in the organization they asked in"
            self.endings.append((grant.acting_tenant_id, ending.__name__, *given))
            self.writing.set()
            if self.hold is not None and len(self.endings) == 1:
                await self.hold.wait()
            return self.ends

        @asynccontextmanager
        async def session(tenant):
            self.opened.append(tenant)
            yield SimpleNamespace(tenant=tenant)

        world = self

        class Dispatches:
            def __init__(self, application) -> None:
                self.application = application

            async def close(self) -> None:
                world.closed += 1

        async def target(db, run_id, card, address):
            assert (card, address) == (self.card, self.address), "the address the start pinned, and no other"
            return ModelTarget(
                Provider.openai_compatible, Wire.openai_chat, card.base_url, "http://127.0.0.1:9", "a", config=card
            )

        monkeypatch.setattr(routes, "_write", write)
        monkeypatch.setattr(routes, "session_for_tenant", session)
        monkeypatch.setattr(routes, "Dispatcher", Dispatches)
        monkeypatch.setattr(routes, "_target", target)

    def start(self) -> asyncio.Task:
        task = asyncio.create_task(
            routes._answer(self.place, self.grant, self.card, self.address, "How many Macs?", {"type": "http"}, object())
        )
        self.place.task = task
        task.add_done_callback(lambda done: routes._over(self.place, self.grants, self.grant, done))
        return task

    def over(self) -> bool:
        """Nothing of the run is left: no grant, no place, and the dispatcher closed once."""
        return run_grant.live(self.grant) is None and agent_runs.held(self.run_id) is None and self.closed == 1


def _ended_records(trail, world: World) -> list[tuple]:  # noqa: F811
    written = trail(world.grant.acting_tenant_id, "agent.run.ended")
    return [(row["target_id"], row["outcome"], row["metadata"]) for row in written]


async def _done(task: asyncio.Task) -> None:
    """The task is over, and so is whatever its ending left to be written after it."""
    await asyncio.wait({task})
    await asyncio.sleep(0)
    await asyncio.gather(*routes._settling, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_run_that_returns_writes_what_it_returned_under_the_one_id(monkeypatch, trail) -> None:  # noqa: F811
    world = World(monkeypatch, person())
    given = {}

    async def returns(db, question, **keywords):
        given.update(keywords, question=question, db=db)
        return Run(keywords["run_id"], "no_answer", "openai_compatible", "a", counts=Counts(model_calls=3, tool_calls=2))

    monkeypatch.setattr(routes, "run_question", returns)
    assert await world.start() is None
    await asyncio.sleep(0)

    assert (given["run_id"], given["question"]) == (world.run_id, "How many Macs?")
    assert given["permissions"] == {str(permission) for permission in world.grant.permissions}, "the grant's cut, as plain words"
    assert world.opened == [world.grant.acting_tenant_id] and given["db"].tenant == world.grant.acting_tenant_id
    (written,) = world.endings
    assert written[:2] == (world.grant.acting_tenant_id, "finish") and written[2].id == world.run_id
    assert world.over() and world.place.returned and not world.place.stop_asked
    assert _ended_records(trail, world) == [(str(world.run_id), "no_answer", {"model_calls": 3, "tool_calls": 2})]


@pytest.mark.asyncio
async def test_the_run_is_handed_the_organizations_switch_read_in_its_own_session(monkeypatch) -> None:
    world = World(monkeypatch, person())
    read, answers = [], [True, False]

    async def switched_on(db):
        read.append(db.tenant)
        return answers.pop(0)

    async def asks_twice(db, question, **keywords):
        said = [await keywords["switched_on"](), await keywords["switched_on"]()]
        return Run(keywords["run_id"], "agent_off" if said == [True, False] else "no_answer", "openai_compatible", "a")

    monkeypatch.setattr(routes, "switched_on", switched_on)
    monkeypatch.setattr(routes, "run_question", asks_twice)
    await _done(world.start())
    assert read == [world.grant.acting_tenant_id] * 2, "the switch of the organization asked in, each time it is asked"
    assert world.endings[0][2].outcome == "agent_off"


@pytest.mark.asyncio
@pytest.mark.parametrize("word", ["stopped", "interrupted"])
async def test_a_cancelled_run_writes_the_word_it_was_cancelled_with(monkeypatch, trail, word) -> None:  # noqa: F811
    world = World(monkeypatch, person())
    reached, handed_on = asyncio.Event(), []

    async def waits(db, question, **keywords):
        reached.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:  # as `run_question` does: what it had done, then the cancellation
            handed_on.append(Run(keywords["run_id"], "interrupted", "openai_compatible", "a", counts=Counts(2, 1, 900)))
            keywords["unfinished"].extend(handed_on)
            raise

    monkeypatch.setattr(routes, "run_question", waits)
    task = world.start()
    await reached.wait()
    assert await (agent_runs.stop(world.run_id) if word == "stopped" else agent_runs.stop_all())
    # The row gets the word of the stop, and what the run had done by then with it.
    assert task.cancelled() and world.endings == [(world.grant.acting_tenant_id, "end", world.run_id, word, *handed_on)]
    assert len(handed_on) == 1 and world.over()
    # This write ended the row, so the record is this task's: the stop's word and the run's counts.
    assert _ended_records(trail, world) == [(str(world.run_id), word, {"model_calls": 2, "tool_calls": 1})]


@pytest.mark.asyncio
async def test_a_stop_after_the_run_returned_waits_for_its_result_and_changes_nothing(monkeypatch, trail) -> None:  # noqa: F811
    """Between the model's last reply and the row's last write, a stop is too late: the result is
    written whole, calls and counts with it."""
    world = World(monkeypatch, person())
    world.hold = asyncio.Event()

    async def returns(db, question, **keywords):
        return Run(keywords["run_id"], "no_answer", "openai_compatible", "a", counts=Counts(model_calls=3, tool_calls=2))

    monkeypatch.setattr(routes, "run_question", returns)
    task = world.start()
    await world.writing.wait()  # the result is on its way to the row
    stopping = asyncio.create_task(agent_runs.stop(world.run_id))
    await asyncio.sleep(0.02)
    assert not stopping.done() and not task.done(), "the stop waits"
    world.hold.set()
    assert await stopping is True
    await _done(task)
    assert not task.cancelled() and [ending[1] for ending in world.endings] == ["finish"]
    assert _ended_records(trail, world) == [(str(world.run_id), "no_answer", {"model_calls": 3, "tool_calls": 2})]
    assert world.over()


@pytest.mark.asyncio
async def test_a_run_cut_after_it_returned_keeps_what_it_did_until_its_result_is_written(monkeypatch, trail) -> None:  # noqa: F811
    """A cancellation that is no stop, as when the loop is closing, can still land on the write of
    the result. What the run did is handed on until then, so the ending written in its place has it."""
    world = World(monkeypatch, person())
    world.hold = asyncio.Event()
    returned = []

    async def returns(db, question, **keywords):
        returned.append(Run(keywords["run_id"], "no_answer", "openai_compatible", "a", counts=Counts(3, 2, 2500, 90)))
        return returned[0]

    monkeypatch.setattr(routes, "run_question", returns)
    task = world.start()
    await world.writing.wait()
    task.cancel()
    await _done(task)
    assert [ending[1] for ending in world.endings] == ["finish", "end"]
    assert world.endings[1] == (world.grant.acting_tenant_id, "end", world.run_id, "interrupted", returned[0])
    assert _ended_records(trail, world) == [(str(world.run_id), "interrupted", {"model_calls": 3, "tool_calls": 2})]
    assert run_grant.live(world.grant) is None and agent_runs.held(world.run_id) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("ends", ["returns", "is stopped", "raises", "never ran a line"])
async def test_a_task_whose_write_ended_nothing_writes_no_end_record(monkeypatch, trail, ends) -> None:  # noqa: F811
    """The first ending on a row holds, and it can be another process's: that one recorded it. Or the
    write failed, and whoever settles the row records it then. Either way this task writes no record,
    so no run has two and none has one that differs from its row."""
    world = World(monkeypatch, person())
    world.ends = False
    reached = asyncio.Event()

    async def run_question(db, question, **keywords):
        reached.set()
        if ends == "raises":
            raise RuntimeError("the run broke")
        if ends == "is stopped":
            await asyncio.sleep(30)
        return Run(keywords["run_id"], "no_answer", "openai_compatible", "a", counts=Counts(model_calls=1, tool_calls=1))

    monkeypatch.setattr(routes, "run_question", run_question)
    task = world.start()
    if ends == "never ran a line":
        task.cancel()
    else:
        await reached.wait()
    if ends == "is stopped":
        assert await agent_runs.stop(world.run_id)
    await _done(task)

    wrote = {"returns": "finish", "is stopped": "end", "raises": "end", "never ran a line": "end"}[ends]
    assert [ending[1] for ending in world.endings] == [wrote], "this process still tried its own ending, once"
    assert _ended_records(trail, world) == []
    assert run_grant.live(world.grant) is None and agent_runs.held(world.run_id) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("by", ["the loop", "a stop"])
async def test_a_task_cancelled_before_its_first_line_still_ends_its_grant_and_frees_its_place(monkeypatch, trail, by) -> None:  # noqa: F811
    world = World(monkeypatch, person())
    task = world.start()
    if by == "a stop":  # the person's own, before the task has run a line: its row gets their word
        assert await agent_runs.stop(world.run_id) is True
    else:
        task.cancel()
    await _done(task)
    word = "stopped" if by == "a stop" else "interrupted"

    assert not world.place.entered, "the task ran no line, so it wrote no ending of its own"
    assert world.endings == [(world.grant.acting_tenant_id, "end", world.run_id, word, None)], "written for it"
    assert run_grant.live(world.grant) is None and agent_runs.held(world.run_id) is None and world.closed == 0
    assert _ended_records(trail, world) == [(str(world.run_id), word, {"model_calls": 0, "tool_calls": 0})]


@pytest.mark.asyncio
async def test_a_task_that_never_ran_and_whose_rows_write_is_cut_off_writes_no_record(monkeypatch, trail) -> None:  # noqa: F811
    world = World(monkeypatch, person())

    async def cut_off(grant, ending, *given):
        raise asyncio.CancelledError  # the loop is closing: nothing more is awaited

    monkeypatch.setattr(routes, "_write", cut_off)
    task = world.start()
    task.cancel()
    await _done(task)
    assert _ended_records(trail, world) == [], "the row is still running, and its settle writes the record"
    assert run_grant.live(world.grant) is None and agent_runs.held(world.run_id) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["raises", "outlives its grant"])
async def test_a_fault_or_a_run_past_its_grants_time_ends_as_the_products_own_error(monkeypatch, trail, caplog, fault) -> None:  # noqa: F811
    world = World(monkeypatch, person())

    handed_on = []

    async def broken(db, question, **keywords):
        if fault == "raises":
            handed_on.append(Run(keywords["run_id"], "internal_error", "openai_compatible", "a", counts=Counts(1, 1, 40)))
            keywords["unfinished"].extend(handed_on)
            raise RuntimeError("the run broke: How many Macs?")
        await asyncio.sleep(0.2)  # longer than a grant already past its time allows
        return Run(keywords["run_id"], "answered", "openai_compatible", "a")

    monkeypatch.setattr(routes, "run_question", broken)
    if fault != "raises":
        # The route's own reading of the clock. The event loop's is left alone: frozen, no sleep ends.
        monkeypatch.setattr(routes, "time", SimpleNamespace(monotonic=lambda: world.grant.deadline + 1))
    assert await world.start() is None
    await asyncio.sleep(0)
    # A fault keeps what the run had done where it handed any on, at no cost beyond the stop's.
    kept = handed_on[0] if handed_on else None
    assert world.endings == [(world.grant.acting_tenant_id, "end", world.run_id, "internal_error", kept)]
    counted = {"model_calls": 1, "tool_calls": 1} if handed_on else {"model_calls": 0, "tool_calls": 0}
    assert world.over() and _ended_records(trail, world) == [(str(world.run_id), "internal_error", counted)]
    # The log names the fault's type, where it was raised and the run. Its text can hold a question.
    (line,) = [record.getMessage() for record in caplog.records if "an agent run failed" in record.getMessage()]
    kind = "RuntimeError at test_agent_route.py:" if fault == "raises" else "TimeoutError at "
    assert line.startswith(f"an agent run failed: {kind}") and line.endswith(f"(run {world.run_id})")
    assert "the run broke" not in caplog.text and "How many Macs?" not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", ["stop", "stop_all"])
async def test_a_stop_while_a_faults_ending_is_written_waits_and_cancels_nothing(monkeypatch, trail, asked) -> None:  # noqa: F811
    """A run that raised is over, as one that returned is. A stop that cancelled the task while its
    ending was on the way to the row would drop that write: the row would stay running, and be
    settled later as interrupted with nothing of what the run did."""
    world = World(monkeypatch, person())
    world.hold = asyncio.Event()
    handed_on = []

    async def broken(db, question, **keywords):
        handed_on.append(Run(keywords["run_id"], "internal_error", "openai_compatible", "a", counts=Counts(2, 1, 900)))
        keywords["unfinished"].extend(handed_on)
        raise RuntimeError("the run broke")

    monkeypatch.setattr(routes, "run_question", broken)
    task = world.start()
    await world.writing.wait()  # the fault's ending is on its way to the row
    stopping = asyncio.create_task(agent_runs.stop(world.run_id) if asked == "stop" else agent_runs.stop_all())
    await asyncio.sleep(0.02)
    assert not stopping.done() and not task.done(), "the stop waits"
    world.hold.set()
    assert await stopping in (True, 1)
    await _done(task)
    assert not task.cancelled() and not world.place.stop_asked, "nothing was cancelled, and the stop left no word"
    assert world.endings == [(world.grant.acting_tenant_id, "end", world.run_id, "internal_error", handed_on[0])]
    assert _ended_records(trail, world) == [(str(world.run_id), "internal_error", {"model_calls": 2, "tool_calls": 1})]
    assert world.over()


LISTENER = LISTENER_NOT_THIS_ACCOUNT.format(where="{where}", port=11434)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base_url", "address", "where"),
    [
        ("http://127.0.0.1:11434/v1", "127.0.0.1", "127.0.0.1:11434"),
        ("http://models.internal:11434/v1", "10.0.0.5", "models.internal:11434"),
        ("http://models.internal:11434/v1", "10.0.0.5", "10.0.0.5:11434"),
        ("http://Models.Internal:11434/v1", "10.0.0.5", "Models.Internal:11434"),
        ("http://models.internal:11434/v1", "FD00::5", "[fd00::5]:11434"),
        ("http://xn--mnchen-3ya.internal:11434/v1", "10.0.0.5", "münchen.internal:11434"),
        ("http://xn--a.internal:11434/v1", "10.0.0.5", "xn--a.internal:11434"),
        ("http://a\x00b.internal:11434/v1", "10.0.0.5", "a\x00b.internal:11434"),
    ],
    ids=[
        "a literal",
        "the card's name",
        "the address pinned",
        "the name as it was typed",
        "the address in other letters",
        "an encoded name as the door decodes it",
        "a name the door cannot decode",
        "a name the door cannot read",
    ],
)
@pytest.mark.parametrize("said_by", ["the run", "the model selection"])
async def test_a_sentence_that_names_where_the_model_is_is_not_kept_on_the_run(
    monkeypatch, caplog, base_url, address, where, said_by
) -> None:
    """The Mac app's own sentence about a port no program of this account listens at names the host
    and the port. It is for whoever runs the deployment: the log has it, and the run's row does not."""
    world = World(monkeypatch, person())
    world.card.base_url, world.address = base_url, address
    sentence = LISTENER.format(where=where)
    assert where in sentence and "Nothing was sent to" in sentence

    async def names_it(*_, **keywords):
        run_id = keywords.get("run_id") or world.run_id
        return Run(run_id, "model_error", "openai_compatible", "a", detail=sentence, counts=Counts(1, 0, 50))

    monkeypatch.setattr(routes, "run_question" if said_by == "the run" else "_target", names_it)
    await _done(world.start())
    ((_, wrote, kept),) = world.endings
    assert (wrote, kept.outcome, kept.detail) == ("finish", "model_error", None)
    assert kept.counts == Counts(1, 0, 50), "nothing else of the run is changed"
    assert f"an agent run's ending named its card's address and is kept without it: {sentence}" in caplog.text


@pytest.mark.asyncio
async def test_a_sentence_that_names_no_address_is_kept_as_it_is(monkeypatch) -> None:
    world = World(monkeypatch, person())

    async def returns(db, question, **keywords):
        return Run(keywords["run_id"], "model_error", "openai_compatible", "a", detail=run.NOT_SENDABLE)

    monkeypatch.setattr(routes, "run_question", returns)
    await _done(world.start())
    assert world.endings[0][2].detail == run.NOT_SENDABLE


@pytest.mark.asyncio
async def test_an_ending_whose_write_does_not_answer_holds_no_place_and_writes_no_record(monkeypatch, trail, caplog) -> None:  # noqa: F811
    """A database that stalls, and whose connection does not even answer a cancel at once. The write
    is given its seconds and then left behind: the place is free, and the row is left to be settled."""
    world = World(monkeypatch, person())
    monkeypatch.setattr(routes, "_write", WRITE)
    monkeypatch.setattr(routes, "ENDING_SECONDS", 0.05)
    opened = []

    @asynccontextmanager
    async def session(tenant):
        opened.append(tenant)
        if len(opened) > 1:  # the ending's own session
            try:
                await asyncio.sleep(30)
            finally:
                await asyncio.sleep(0.4)  # and its unwind stalls as well
        yield SimpleNamespace(tenant=tenant)

    async def returns(db, question, **keywords):
        return Run(keywords["run_id"], "no_answer", "openai_compatible", "a", counts=Counts(model_calls=1))

    monkeypatch.setattr(routes, "session_for_tenant", session)
    monkeypatch.setattr(routes, "run_question", returns)
    began = time.monotonic()
    await _done(world.start())
    assert time.monotonic() - began < 0.3, "not held for the stall, nor for its unwind"
    assert world.over() and opened == [world.grant.acting_tenant_id] * 2
    assert _ended_records(trail, world) == [], "no record for a row this task did not end"
    said = "an agent run's ending was not written: TimeoutError at agent.py:"
    assert said in caplog.text and f"(run {world.run_id}); a row left running is settled later" in caplog.text
    assert len(routes._left_behind) == 1, "the write, cancelled and kept until it has unwound"
    await asyncio.sleep(0.5)
    assert routes._left_behind == set()


@pytest.mark.asyncio
async def test_an_endings_fault_is_logged_by_its_type_and_never_its_text(monkeypatch, trail, caplog) -> None:  # noqa: F811
    world = World(monkeypatch, person())
    monkeypatch.setattr(routes, "_write", WRITE)

    async def refused(db, *given):  # as a database refuses a statement: its text holds the values
        raise RuntimeError("[parameters: {'question': 'How many Macs?', 'answer': 'ZQ-ANSWER'}]")

    async def returns(db, question, **keywords):
        return Run(keywords["run_id"], "no_answer", "openai_compatible", "a")

    monkeypatch.setattr(agent_runs, "finish", refused)
    monkeypatch.setattr(routes, "run_question", returns)
    await _done(world.start())
    assert world.over() and _ended_records(trail, world) == []
    assert "an agent run's ending was not written: RuntimeError at test_agent_route.py:" in caplog.text
    assert "parameters" not in caplog.text and "ZQ-ANSWER" not in caplog.text and "How many Macs?" not in caplog.text


@pytest.mark.asyncio
async def test_a_close_of_the_runs_reads_that_does_not_end_holds_no_place(monkeypatch, trail, caplog) -> None:  # noqa: F811
    world = World(monkeypatch, person())
    monkeypatch.setattr(routes, "ENDING_SECONDS", 0.05)

    class NeverCloses:
        def __init__(self, application) -> None:
            pass

        async def close(self) -> None:
            await asyncio.sleep(30)

    async def returns(db, question, **keywords):
        return Run(keywords["run_id"], "no_answer", "openai_compatible", "a")

    monkeypatch.setattr(routes, "Dispatcher", NeverCloses)
    monkeypatch.setattr(routes, "run_question", returns)
    began = time.monotonic()
    await _done(world.start())
    assert time.monotonic() - began < 0.3
    assert run_grant.live(world.grant) is None and agent_runs.held(world.run_id) is None
    assert [row[1] for row in _ended_records(trail, world)] == ["no_answer"], "the row and its record were written first"
    assert "an agent run's task failed: TimeoutError at agent.py:" in caplog.text
    await asyncio.sleep(0)
    assert routes._left_behind == set()


@pytest.mark.asyncio
async def test_a_grant_entered_in_one_task_is_closed_by_another_and_is_no_grant_after(trail) -> None:  # noqa: F811
    principal, run_id, grants = person(), uuid.uuid4(), ExitStack()

    async def enters():
        return grants.enter_context(run_grant.acting_for(principal, run_id))

    async def closes():
        grants.close()

    grant = await asyncio.create_task(enters())
    assert run_grant.live(grant) is grant
    await asyncio.create_task(closes())
    assert run_grant.live(grant) is None and run_grant._live == {}
    grants.close()
    written = [row["action"] for row in trail(grant.acting_tenant_id)]
    assert written == ["agent.run.started"], "closing a grant twice writes nothing"


def test_the_application_ends_the_runs_it_holds_when_it_stops() -> None:
    """A run is a task and no request, so no drain waits for it. The application's own shutdown ends
    each as interrupted, after the sweeps it holds and before its tasks and connections go."""
    shutdown = inspect.getsource(main._application_lifespan).split("        yield\n", 1)[1]
    assert shutdown.index("await stop_held_runs()") < shutdown.index("await agent_runs.stop_all()")
    # Runs may start again last of all: a tick can go on until the scheduler has cancelled it.
    assert shutdown.index("await stop_held_runs()") < shutdown.index("scheduler.shutdown()")
    assert shutdown.index("scheduler.shutdown()") < shutdown.index("await SIGN_INS.close_all()") < shutdown.index("allow_runs()")
    assert "scheduler.shutdown()\n        await asyncio.sleep(0)" in shutdown, "it cancels them on the loop's next step"
    assert isinstance(main.scheduler._lookup_executor("default"), main.Jobs), "what its shutdown cancels is the stop's"
    assert shutdown.index("await agent_runs.stop_all()") < shutdown.index("for task in (summary_task, history_task)")


# --- The card, when the run begins ----------------------------------------------------------------


def _refusing(status: int, detail: str, cause: Exception | None = None):
    async def judged(*_, **__):
        raise HTTPException(status_code=status, detail=detail) from cause

    return judged


@pytest.mark.asyncio
async def test_a_card_that_cannot_be_used_now_ends_the_run_with_a_word_and_never_its_address(monkeypatch, caplog) -> None:
    card = SimpleNamespace(
        api_key_encrypted=None, host_reach=None, base_url="http://127.0.0.1:9/v1", model="a", ollama_policy=None
    )
    run_id = uuid.uuid4()

    async def local(provider, reach, base_url, *, carries_key):
        return Wire.openai_chat, base_url, "http://127.0.0.1:9", None

    dialled = []

    async def chosen(db, **given):
        dialled.append(given["connect_ip"])
        return {"model": given["pinned"], "reason": "pinned"}

    monkeypatch.setattr(routes, "judged_endpoint", local)
    monkeypatch.setattr(routes, "select_model", chosen)
    target = await routes._target(None, run_id, card, "10.0.0.5")
    assert isinstance(target, ModelTarget) and (target.base_url, target.destination, target.model) == (
        card.base_url,
        "http://127.0.0.1:9",
        "a",
    )
    assert target.config is card and target.provider is Provider.openai_compatible
    # The one address the start pinned: the model selection dials it, and the run is handed it.
    assert dialled == ["10.0.0.5"] and target.connect_ip == "10.0.0.5"

    address = "baseUrl may not point at models.internal: it resolves to 169.254.169.254"
    cases = [
        (_refusing(422, address), local, "model_error", None),
        (local, _refusing(409, "No compatible loaded model was found."), "model_error", "No compatible loaded model was found."),
        (local, _refusing(429, "Another AI request is running."), "busy", "Another AI request is running."),
        (
            local,
            _refusing(409, "off", AIFeaturesDisabled("AI features are off; discovery may not run")),
            "ai_off",
            "AI features are off; discovery may not run",
        ),
    ]
    for judged, selects, outcome, detail in cases:
        monkeypatch.setattr(routes, "judged_endpoint", judged)
        monkeypatch.setattr(routes, "select_model", selects)
        ended = await routes._target(None, run_id, card, "10.0.0.5")
        assert isinstance(ended, Run) and (ended.id, ended.outcome, ended.detail) == (run_id, outcome, detail)
        assert ended.outcome in run.OUTCOMES and ended.counts == Counts()
    # The address's refusal is in the log, once, for whoever runs the deployment; no other ending is.
    said = [record for record in caplog.records if "could not use its card" in record.getMessage()]
    assert [(record.getMessage(), record.run_id) for record in said] == [
        (f"an agent run could not use its card: {address}", str(run_id))
    ]

    async def never(*_, **__):
        await asyncio.sleep(30)

    monkeypatch.setattr(routes, "judged_endpoint", never)
    monkeypatch.setattr(routes, "SETUP_SECONDS", 0.01)
    ended = await routes._target(None, run_id, card, "10.0.0.5")
    assert (ended.outcome, ended.detail) == ("model_error", None)
    assert "an agent run could not use its card: not judged in 0.01 seconds" in caplog.text


# --- The card, when the question is asked ---------------------------------------------------------


def _answering(monkeypatch, answer) -> list[str]:
    """Name lookups answered by `answer`: a list of addresses, or what the lookup raises. The names
    asked for are returned as they come."""
    asked: list[str] = []

    async def lookup(host, port, **_):
        asked.append(host)
        if isinstance(answer, BaseException):
            raise answer
        if answer is None:
            await asyncio.sleep(30)
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in answer]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    return asked


def _saved(monkeypatch, base_url: str) -> SimpleNamespace:
    card = SimpleNamespace(provider=Provider.openai_compatible.value, base_url=base_url, model="a", allow_ask=False)

    async def listed(db):
        return [card]

    async def chosen(db, provider):
        return card

    monkeypatch.setattr(routes, "list_configs", listed)
    monkeypatch.setattr(routes, "chosen_config", chosen)
    return card


NAMED = "http://models.internal:11434/v1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base_url", "answer", "looked_up"),
    [
        (NAMED, ["93.184.216.34"], True),
        (NAMED, ["10.0.0.5", "93.184.216.34"], True),
        (NAMED, ["169.254.169.254"], True),
        (NAMED, [], True),
        (NAMED, socket.gaierror(), True),
        (NAMED, TimeoutError(), True),
        ("http://169.254.169.254/v1", ["10.0.0.5"], False),
        ("http://[fe80::1]:11434/v1", ["10.0.0.5"], False),
        ("https://models.example.com/v1", ["10.0.0.5"], False),
        ("http://models:11434/v1", ["10.0.0.5"], False),
    ],
    ids=[
        "a private-looking name that answers with a public address",
        "one public address among its answers",
        "a name that answers with a link-local address",
        "a name with no answer",
        "a name that cannot be looked up",
        "a lookup that fails as one that timed out does",
        "a link-local literal",
        "a link-local IPv6 literal",
        "a public name, refused as written",
        "a bare name, refused as written",
    ],
)
async def test_a_card_whose_name_does_not_answer_with_a_local_address_starts_no_run(
    monkeypatch, base_url, answer, looked_up
) -> None:
    """The host as written is judged first, by the egress rule. That rule takes a name by its ending
    and a link-local literal as private, so the pin's rule is asked next: what the name answers with."""
    _saved(monkeypatch, base_url)
    asked = _answering(monkeypatch, answer)
    with pytest.raises(routes.Refused) as refused:
        await routes._card(None)
    assert (refused.value.reason, refused.value.status_code, refused.value.detail) == ("card_not_local", 409, routes.NOT_LOCAL)
    assert asked == (["models.internal"] if looked_up else []), "looked up once, and only a name the first rule took"


@pytest.mark.asyncio
async def test_a_lookup_that_does_not_answer_is_cut_and_refused(monkeypatch) -> None:
    _saved(monkeypatch, NAMED)
    asked = _answering(monkeypatch, None)
    began = time.monotonic()
    with pytest.raises(routes.Refused) as refused:
        await routes._card(None)
    assert refused.value.reason == "card_not_local" and asked == ["models.internal"]
    assert time.monotonic() - began < 5, "the pin's own two seconds, and no run's clock"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("base_url", "answer", "address", "looked_up"),
    [
        (NAMED, ["10.0.0.5"], "10.0.0.5", True),
        (NAMED, ["192.168.7.2", "10.0.0.5"], "10.0.0.5", True),
        (NAMED, ["fd12::5"], "fd12::5", True),
        ("http://127.0.0.1:9/v1", ["93.184.216.34"], "127.0.0.1", False),
        ("http://[::1]:9/v1", ["93.184.216.34"], "::1", False),
        ("http://172.20.3.4:9/v1", ["93.184.216.34"], "172.20.3.4", False),
    ],
)
async def test_a_card_at_this_machine_or_a_private_network_is_pinned_to_one_address(
    monkeypatch, base_url, answer, address, looked_up
) -> None:
    card = _saved(monkeypatch, base_url)
    asked = _answering(monkeypatch, answer)
    assert await routes._card(None) == (card, address)
    assert asked == (["models.internal"] if looked_up else []), "a literal is its own address: nothing is looked up"


@pytest.mark.asyncio
async def test_no_saved_card_is_refused_before_any_name_is_looked_up(monkeypatch) -> None:
    _saved(monkeypatch, NAMED)

    async def none(db):
        return [SimpleNamespace(provider=Provider.anthropic.value)]

    monkeypatch.setattr(routes, "list_configs", none)
    asked = _answering(monkeypatch, ["10.0.0.5"])
    with pytest.raises(routes.Refused) as refused:
        await routes._card(None)
    assert refused.value.reason == "no_card" and asked == []


# --- Who may ask, before anything else is read ----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("lacks", ["second_factor_owed", "no_read_permissions"])
async def test_a_person_who_may_not_ask_is_refused_before_anything_of_the_organizations_ai_is_read(lacks) -> None:
    """The AI switches, the consent, the card and whether the pod is busy are not told to someone
    who could not ask anyway. Nothing can be read here: the session given is no session."""
    asker = person(mfa_enrolment_required=True) if lacks == "second_factor_owed" else person(permissions=[])
    place = agent_runs.take(uuid.uuid4(), "another person", asker.tenant_id)  # and the pod is busy
    try:
        with pytest.raises(routes.Refused) as refused:
            await routes.start_run(AgentQuestion(question="How many Macs?"), None, asker.tenant_id, asker, object())
        assert (refused.value.reason, refused.value.status_code) == (lacks, 403)
    finally:
        agent_runs.give_back(place.run_id)
    # The grant's own rule, word for word, so the two cannot come apart.
    with pytest.raises(run_grant.RunRefused) as by_the_grant, run_grant.acting_for(asker, uuid.uuid4()):
        pass
    assert by_the_grant.value.reason == lacks
