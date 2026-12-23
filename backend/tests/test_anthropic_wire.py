"""Anthropic's Messages API as its documentation describes it, and the adapter against it (#1145).

No key and no network. The stand-in is an ``httpx.MockTransport``. It refuses and answers
the way Anthropic documents for the models the Anthropic card offers. Nothing here was
sent to the live API. These are the rules as the documentation stood on 2026-11-03, and for
Opus 5.6 and Sonnet 5.6 on 2026-12-23:

- Fable 5, 5.1 and 5.2, Opus 5.5, 5, 4.8 and 4.7, and Sonnet 5 answer any ``temperature``,
  ``top_p`` or ``top_k`` with ``400 invalid_request_error``. Opus 5.6, Sonnet 5.6 and 5.5
  and Haiku 5.5 refuse any value but the default: ``temperature`` 1, ``top_p`` 0.99, and no
  ``top_k`` at all. Haiku 4.5 still takes them.
- Fable 5.x, Opus 5.6, 5.5 and 5, Sonnet 5.6, 5.5 and 5, and Haiku 5.5 think when ``thinking`` is
  left out. Fable 5.x, Opus 5.6 and 5.5 and Sonnet 5.6 and 5.5 refuse ``{"type": "disabled"}`` and
  ``budget_tokens``. Thinking counts against ``max_tokens``. Its text is omitted by default,
  so the block arrives with an empty string and a signature.
- Effort (#1159, checked 2026-12-16) belongs in output_config. The stand-in checks
  the card's supported effort levels and rejects effort on both Haiku 4.5 IDs.
- A declined request returns HTTP 200 with ``stop_reason: "refusal"``. ``stop_details``
  may name a category or may be null. The content is empty, or holds the text written
  before the decline.
- A reply that fills the model's context window returns HTTP 200 with
  ``stop_reason: "model_context_window_exceeded"``. That is not ``max_tokens``, the cap the
  request asked for. The content holds whatever was written by then.

The stand-in spends ``THOUGHT`` tokens thinking before it answers. That number is an
assumption: the live spend varies with the question and the effort, and nobody measured it.
Its context window is whatever a test passes, far below the real 1,000,000 or 200,000
tokens, so that a short question can reach it.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace

import httpx
import pytest

from app.ai.adapters import (
    ANTHROPIC_THINKING_TOKENS,
    OUTCOME_ANSWERED,
    OUTCOME_BUDGET_EXHAUSTED_THINKING,
    OUTCOME_CONTEXT_WINDOW_EXCEEDED,
    OUTCOME_EMPTY,
    OUTCOME_REFUSED,
    AdapterError,
    CompletionRequest,
    build_request,
    complete,
    parse_response,
)
from app.ai.providers import ANTHROPIC_MODELS, DEFAULTS, Provider, Wire
from app.core.ai_activity import FAILURES, OUTCOMES, UNUSABLE_REPLIES, shown_outcome

KEY = "sk-never-to-be-seen-again"
BASE = "https://api.anthropic.com"
QUESTION = "Which Macs miss the zebra 4242 update?"
ANSWER = "Two Macs miss it."
ANSWER_TOKENS = 6
PARTIAL = "Two Macs mi"
EXPLANATION = "stand-in explanation, upstream text"
THOUGHT = 4_000
# What the stand-in reports the question took.
INPUT_TOKENS = 120

NO_SAMPLING = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-fable-5",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-opus-4-8",
    "claude-opus-4-7",
    "claude-sonnet-5",
}
DEFAULT_SAMPLING = {"temperature": 1, "top_p": 0.99}
DEFAULT_SAMPLING_ONLY = {"claude-opus-5-6", "claude-sonnet-5-6", "claude-sonnet-5-5", "claude-haiku-5-5"}
THINKS_UNASKED = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-fable-5",
    "claude-opus-5-6",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-6",
    "claude-sonnet-5",
    "claude-sonnet-5-5",
    "claude-haiku-5-5",
}
ALWAYS_THINKS = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-fable-5",
    "claude-opus-5-6",
    "claude-opus-5-5",
    "claude-sonnet-5-6",
    "claude-sonnet-5-5",
}

# What the card offers, and what it no longer lists. Haiku 4.5's dated id was listed until the
# list moved to its alias (2026-12-15). A card saved with it keeps it, so it must work too.
OFFERED = tuple(dict.fromkeys((DEFAULTS[Provider.anthropic].model, *ANTHROPIC_MODELS)))
UNLISTED = ("claude-haiku-4-5-20251001",)
HAIKU_4_5 = {"claude-haiku-4-5", "claude-haiku-4-5-20251001"}
# Every caller's answer budget: summaries 180; Change Detection, vulnerability questions, fleet
# briefings, explanations and patch-policy drafting 200; exclusion ranking 768; the test box
# 1024 by default and 4096 at most; patch-plan research 1800; device-filter proposals 3000.
BUDGETS = (180, 200, 768, 1024, 1800, 3000, 4096)


def _error(status: int, kind: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"type": "error", "error": {"type": kind, "message": message}})


def _reply(model: str, content: list, stop: str, output: int, details: dict | None = None) -> httpx.Response:
    body = {
        "id": "msg_stand_in",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": INPUT_TOKENS, "output_tokens": output},
    }
    if stop == "refusal":
        body["stop_details"] = details
    return httpx.Response(200, json=body)


def stand_in(*, thought: int = THOUGHT, decline: str | None = None, details: dict | None = None, window: int | None = None):
    """A handler answering as the documentation says, and the bodies it was sent. ``window`` is
    the model's context window in tokens: the question and the reply together, at most."""
    sent: list[dict] = []
    details = details if details is not None else {"type": "refusal", "category": "cyber", "explanation": EXPLANATION}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        model = body["model"]
        if request.headers.get("anthropic-version") != "2023-06-01" or request.headers.get("x-api-key") != KEY:
            return _error(401, "authentication_error", "invalid x-api-key")
        for name in ("temperature", "top_p", "top_k"):
            moved = model in DEFAULT_SAMPLING_ONLY and body.get(name) != DEFAULT_SAMPLING.get(name)
            if name in body and (model in NO_SAMPLING or moved):
                return _error(400, "invalid_request_error", f"{name} is not supported on this model")
        if "reasoning_effort" in body:
            return _error(400, "invalid_request_error", "unexpected field reasoning_effort")
        if "output_config" in body:
            effort = body["output_config"].get("effort")
            if model in HAIKU_4_5 or effort not in {"low", "medium", "high", "xhigh", "max"}:
                return _error(400, "invalid_request_error", "unsupported effort")
        thinking = body.get("thinking") or {}
        if model in ALWAYS_THINKS and (thinking.get("type") == "disabled" or "budget_tokens" in thinking):
            return _error(400, "invalid_request_error", "thinking cannot be disabled or budgeted on this model")
        thinks = model in THINKS_UNASKED or thinking.get("type") in ("adaptive", "enabled")
        blocks = [{"type": "thinking", "thinking": "", "signature": "stand-in-signature"}] if thinks else []
        spent = thought if thinks else 0
        if decline == "before":
            return _reply(model, [], "refusal", 0, details)
        if decline == "partway":
            return _reply(model, [*blocks, {"type": "text", "text": PARTIAL}], "refusal", spent + 3, details)
        if window is not None and window - INPUT_TOKENS < min(spent + ANSWER_TOKENS, body["max_tokens"]):
            # The window filled before the answer was finished and before the cap: whatever
            # was written by then, thinking first.
            written = window - INPUT_TOKENS
            text = [{"type": "text", "text": PARTIAL}] if written > spent else []
            return _reply(model, [*blocks, *text], "model_context_window_exceeded", written)
        if spent + ANSWER_TOKENS > body["max_tokens"]:
            # The cap arrived first: everything written so far, which is thinking alone.
            return _reply(model, blocks, "max_tokens", body["max_tokens"])
        return _reply(model, [*blocks, {"type": "text", "text": ANSWER}], "end_turn", spent + ANSWER_TOKENS)

    return handler, sent


def _request(model: str, budget: int = 200, temperature: float = 0) -> CompletionRequest:
    return CompletionRequest(base_url=BASE, model=model, prompt=QUESTION, api_key=KEY, max_tokens=budget, temperature=temperature)


async def _complete(handler, req: CompletionRequest):
    return await complete(Wire.anthropic_messages, req, transport=httpx.MockTransport(handler))


# --- the request ------------------------------------------------------------------------------


@pytest.mark.parametrize("model", OFFERED + UNLISTED)
@pytest.mark.parametrize("budget", BUDGETS)
async def test_every_model_answers_at_every_callers_budget(model, budget):
    handler, sent = stand_in()
    result = await _complete(handler, _request(model, budget))
    assert result.outcome == OUTCOME_ANSWERED, (model, budget, result)
    assert result.content == ANSWER
    assert sent[0]["max_tokens"] == budget + ANTHROPIC_THINKING_TOKENS
    assert {"temperature", "top_p", "top_k", "thinking", "output_config"}.isdisjoint(sent[0])


@pytest.mark.parametrize("model", OFFERED + UNLISTED + ("claude-opus-4-5-20251101", "claude-sonnet-4-6"))
@pytest.mark.parametrize(
    "saved,expected", [("none", "low"), ("minimal", "low"), ("low", "low"), ("medium", "medium"), ("high", "high")]
)
async def test_saved_effort_on_the_messages_wire(model, saved, expected):
    handler, sent = stand_in()
    req = replace(_request(model), reasoning_effort=saved, system="Answer briefly.")
    assert (await _complete(handler, req)).outcome == OUTCOME_ANSWERED
    _, _, original = build_request(Wire.anthropic_messages, replace(req, reasoning_effort=None))
    assert "output_config" not in original
    if model not in HAIKU_4_5:
        original["output_config"] = {"effort": expected}
    assert sent == [original]


@pytest.mark.parametrize("model", ["claude-sonnet-4-5", "claude-opus-5-custom", "my-gateway"])
def test_unrecognised_or_unsupported_model_keeps_its_request(model):
    req = _request(model)
    assert build_request(Wire.anthropic_messages, replace(req, reasoning_effort="high")) == build_request(
        Wire.anthropic_messages, req
    )


async def test_the_test_boxs_default_temperature_is_not_sent_either():
    handler, sent = stand_in()
    result = await _complete(handler, _request("claude-fable-5-2", 1024, temperature=0.7))
    assert result.outcome == OUTCOME_ANSWERED
    assert "temperature" not in sent[0]


@pytest.mark.parametrize("model", OFFERED)
def test_the_body_before_this_fix_is_refused_or_cut_off(model):
    """What the adapter sent until #1145: the caller's temperature and budget as they were.
    The stand-in refuses its temperature on every offered model but Haiku 4.5. Without the
    temperature, every thinking model is cut off while thinking at a feature's 200 tokens."""
    handler, _ = stand_in()
    _, headers, body = build_request(Wire.anthropic_messages, _request(model))
    before = {**body, "max_tokens": 200, "temperature": 0}
    reply = handler(httpx.Request("POST", BASE + "/v1/messages", headers=headers, json=before))
    if model in HAIKU_4_5:
        assert reply.status_code == 200  # Haiku 4.5 still takes a temperature
    else:
        assert reply.status_code == 400
        assert reply.json()["error"]["message"] == "temperature is not supported on this model"
    del before["temperature"]
    reply = handler(httpx.Request("POST", BASE + "/v1/messages", headers=headers, json=before))
    assert reply.status_code == 200
    if model in THINKS_UNASKED:
        assert reply.json()["stop_reason"] == "max_tokens"
        assert [b["type"] for b in reply.json()["content"]] == ["thinking"]


def test_the_openai_wire_still_sends_the_callers_temperature():
    req = CompletionRequest(base_url="http://127.0.0.1:11434/v1", model="m", prompt="p", max_tokens=200, temperature=0)
    _, _, body = build_request(Wire.openai_chat, req)
    assert body["temperature"] == 0
    assert body["max_tokens"] == 200


def test_a_new_card_starts_on_sonnet_5_6_and_the_list_still_offers_every_other_model():
    assert DEFAULTS[Provider.anthropic].model == "claude-sonnet-5-6"
    # "Endpoint default": the card names no effort, so the model runs at its own.
    assert DEFAULTS[Provider.anthropic].reasoning_effort is None
    assert ANTHROPIC_MODELS == (
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-opus-5-6",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-6",
        "claude-sonnet-5-5",
        "claude-sonnet-5",
        "claude-haiku-5-5",
        "claude-haiku-4-5",
    )


@pytest.mark.parametrize("model", ["claude-sonnet-5-6", "claude-opus-5-6"])
@pytest.mark.parametrize("effort", [None, "none", "high"])
@pytest.mark.parametrize("system", [None, "Answer briefly."])
def test_the_5_6_models_are_sent_nothing_their_request_requirements_refuse(model, effort, system):
    """Anthropic's migration guides list what answers 400: thinking turned off or budgeted, a
    sampling parameter, a forced tool choice, and an assistant message at the end (read
    2026-12-23). The whole body is compared, so a field added later has to be judged here."""
    _, _, body = build_request(Wire.anthropic_messages, replace(_request(model), reasoning_effort=effort, system=system))
    assert body == {
        "model": model,
        "max_tokens": 200 + ANTHROPIC_THINKING_TOKENS,
        "messages": [{"role": "user", "content": QUESTION}],
        **({"output_config": {"effort": {"none": "low", "high": "high"}[effort]}} if effort else {}),
        **({"system": system} if system else {}),
    }


def test_the_stand_in_has_rules_for_every_model_it_is_asked_about():
    """The stand-in treats a model it has no rules for as Haiku 4.5, which takes every parameter
    and thinks only when asked. A model added to the list without rules here would be tested as
    Haiku 4.5, so each one is named in the rules or is Haiku 4.5."""
    for model in OFFERED + UNLISTED:
        assert model in NO_SAMPLING | DEFAULT_SAMPLING_ONLY | HAIKU_4_5, model


# --- thinking that eats the budget -------------------------------------------------------------


async def test_a_reply_cut_off_while_thinking_is_budget_exhausted_not_empty():
    handler, _ = stand_in(thought=50_000)
    result = await _complete(handler, _request("claude-fable-5-2", 200))
    assert result.outcome == OUTCOME_BUDGET_EXHAUSTED_THINKING
    assert result.content == ""
    assert result.reasoning is None  # omitted text stays omitted, never an empty string
    assert result.finish_reason == "length"


@pytest.mark.parametrize("kind", ["thinking", "redacted_thinking"])
def test_a_thinking_block_without_text_still_counts_as_thinking(kind):
    block = {"type": kind, "signature": "s"} | ({"thinking": ""} if kind == "thinking" else {"data": "opaque"})
    reply = {"content": [block], "stop_reason": "max_tokens", "usage": {"output_tokens": 200}}
    assert parse_response(Wire.anthropic_messages, reply).outcome == OUTCOME_BUDGET_EXHAUSTED_THINKING


def test_a_cut_off_reply_that_never_thought_is_still_empty():
    reply = {"content": [], "stop_reason": "max_tokens", "usage": {"output_tokens": 200}}
    assert parse_response(Wire.anthropic_messages, reply).outcome == OUTCOME_EMPTY


# --- refusals ----------------------------------------------------------------------------------


@pytest.mark.parametrize("decline", ["before", "partway"])
async def test_a_refusal_is_its_own_outcome_and_keeps_none_of_the_text(decline, caplog):
    handler, _ = stand_in(decline=decline)
    with caplog.at_level(logging.INFO, logger="app.ai.adapters"):
        result = await _complete(handler, _request("claude-fable-5-2"))
    assert result.outcome == OUTCOME_REFUSED
    assert result.content == ""
    assert result.reasoning is None
    assert result.finish_reason == "refusal"
    assert result.refusal_category == "cyber"
    # The usage the reply reports is kept, for AI Activity's token counts.
    assert result.input_tokens == 120
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "api.anthropic.com declined the request (refusal, category: cyber)" in warnings[0]
    assert "docs/troubleshooting.md §54" in warnings[0]
    for secret in (KEY, EXPLANATION, PARTIAL, "zebra 4242"):
        assert secret not in caplog.text
        assert secret not in repr(result)


@pytest.mark.parametrize(
    ("details", "category"),
    [
        ({"type": "refusal", "category": None, "explanation": None}, None),
        ({"type": "refusal", "category": "frontier_llm"}, "frontier_llm"),
        ({"type": "refusal", "category": "Cyber <b>now</b>"}, None),
        ({"type": "refusal", "category": "x" * 41}, None),
        ({"type": "refusal", "category": 7}, None),
        ("not an object", None),
    ],
)
def test_the_category_is_kept_only_as_a_bare_token(details, category):
    reply = {"content": [], "stop_reason": "refusal", "stop_details": details}
    result = parse_response(Wire.anthropic_messages, reply)
    assert result.outcome == OUTCOME_REFUSED
    assert result.refusal_category == category


async def test_a_refusal_without_details_is_still_a_refusal(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "claude-fable-5-2", "content": [], "stop_reason": "refusal"})

    with caplog.at_level(logging.WARNING, logger="app.ai.adapters"):
        result = await _complete(handler, _request("claude-fable-5-2"))
    assert result.outcome == OUTCOME_REFUSED
    assert result.refusal_category is None
    assert "(refusal, category: none given)" in caplog.text


def test_ai_activity_counts_a_refusal_as_a_failure_with_its_own_words():
    assert OUTCOMES[OUTCOME_REFUSED] == "Declined by the provider"
    assert OUTCOME_REFUSED in FAILURES


async def test_what_the_stand_in_refuses_is_still_an_http_status_failure():
    """The stand-in's 400 reaches the caller the way any rejection does: status and hint,
    no upstream text. Sent here by hand, since the adapter no longer sends a temperature."""
    handler, _ = stand_in()

    def with_temperature(request: httpx.Request) -> httpx.Response:
        body = {**json.loads(request.content), "temperature": 0}
        return handler(httpx.Request("POST", request.url, headers=request.headers, json=body))

    with pytest.raises(AdapterError) as excinfo:
        await _complete(with_temperature, _request("claude-fable-5-2"))
    assert excinfo.value.kind == "http_status"
    assert excinfo.value.status == 400
    assert "not supported on this model" not in excinfo.value.message


# --- the context window ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "window", "written"),
    [
        ("claude-fable-5-2", INPUT_TOKENS + THOUGHT + 3, ["thinking", "text"]),
        ("claude-fable-5-2", INPUT_TOKENS + 1_000, ["thinking"]),
        ("claude-haiku-4-5", INPUT_TOKENS + 3, ["text"]),
    ],
    ids=["partway-through-the-answer", "while-thinking", "a-model-that-does-not-think"],
)
async def test_a_full_context_window_is_its_own_outcome_and_keeps_none_of_the_text(model, window, written, caplog):
    handler, _ = stand_in(window=window)
    replies: list[dict] = []

    def recorded(request: httpx.Request) -> httpx.Response:
        reply = handler(request)
        replies.append(json.loads(reply.content))
        return reply

    with caplog.at_level(logging.INFO, logger="app.ai.adapters"):
        result = await _complete(recorded, _request(model))
    # What the stand-in wrote before the window filled, so the test shows what was dropped.
    assert [block["type"] for block in replies[0]["content"]] == written
    assert result.outcome == OUTCOME_CONTEXT_WINDOW_EXCEEDED
    assert result.content == ""
    assert result.reasoning is None
    assert result.finish_reason == "model_context_window_exceeded"
    assert result.refusal_category is None
    # The usage the reply reports is kept, for AI Activity's token counts.
    assert (result.input_tokens, result.completion_tokens) == (INPUT_TOKENS, window - INPUT_TOKENS)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert (
        "api.anthropic.com stopped at the model's context window (model_context_window_exceeded; input tokens: 120)"
        in warnings[0]
    )
    assert "docs/troubleshooting.md §54" in warnings[0]
    for secret in (KEY, PARTIAL, "zebra 4242"):
        assert secret not in caplog.text
        assert secret not in repr(result)


@pytest.mark.parametrize(
    "content",
    [
        [],
        [{"type": "thinking", "thinking": "", "signature": "s"}],
        [{"type": "thinking", "thinking": "a summarised thought", "signature": "s"}, {"type": "text", "text": PARTIAL}],
        [{"type": "redacted_thinking", "data": "opaque"}, {"type": "text", "text": PARTIAL}],
    ],
    ids=["nothing", "thinking", "thinking-and-text", "redacted-thinking-and-text"],
)
def test_the_window_stop_is_never_read_as_an_answer_or_a_spent_budget(content):
    """``max_tokens`` with thinking alone reads ``budget_exhausted_thinking``, and its fix is a
    narrower question. A full window is a different fix, so it never reads as either."""
    reply = {"content": content, "stop_reason": "model_context_window_exceeded", "usage": {"output_tokens": 900}}
    result = parse_response(Wire.anthropic_messages, reply)
    assert (result.outcome, result.content, result.reasoning) == (OUTCOME_CONTEXT_WINDOW_EXCEEDED, "", None)
    assert result.finish_reason == "model_context_window_exceeded"


async def test_a_full_window_without_usage_still_names_the_next_check(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        body = {"model": "claude-fable-5-2", "content": [], "stop_reason": "model_context_window_exceeded"}
        return httpx.Response(200, json=body)

    with caplog.at_level(logging.WARNING, logger="app.ai.adapters"):
        result = await _complete(handler, _request("claude-fable-5-2"))
    assert result.outcome == OUTCOME_CONTEXT_WINDOW_EXCEEDED
    assert result.input_tokens is None
    assert "(model_context_window_exceeded; input tokens: not reported)" in caplog.text
    assert "docs/troubleshooting.md §54" in caplog.text


def test_ai_activity_counts_a_full_context_window_as_an_unusable_reply_with_its_own_words():
    assert OUTCOMES[OUTCOME_CONTEXT_WINDOW_EXCEEDED] == "Context window exceeded"
    assert OUTCOME_CONTEXT_WINDOW_EXCEEDED in FAILURES
    # Every way an answer can fail to arrive on this wire counts as an unusable reply.
    assert {OUTCOME_EMPTY, OUTCOME_BUDGET_EXHAUSTED_THINKING, OUTCOME_REFUSED, OUTCOME_CONTEXT_WINDOW_EXCEEDED} <= (
        UNUSABLE_REPLIES
    )


@pytest.mark.parametrize("stop", [OUTCOME_CONTEXT_WINDOW_EXCEEDED, OUTCOME_REFUSED])
def test_ai_activity_shows_the_models_stop_over_a_features_unusable(stop):
    # Explain and the test box record such a run as unusable; AI Activity still shows the stop.
    assert shown_outcome("unusable", stop) == shown_outcome(None, stop) == stop
    # Every other outcome keeps the feature's verdict, as before.
    assert shown_outcome("unusable", OUTCOME_EMPTY) == shown_outcome("unusable", OUTCOME_BUDGET_EXHAUSTED_THINKING) == "unusable"
    assert shown_outcome("completed", OUTCOME_ANSWERED) == "completed"
    assert shown_outcome(None, "timeout") == "timeout"
