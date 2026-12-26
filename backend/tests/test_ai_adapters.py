"""The AI test box's pure half (#319): request shapes, reply parsing, the four
failures, the URL rule, and the provider table. No database, no network — the
endpoint is an `httpx.MockTransport` where one is needed at all.

Two of these pin findings from a real endpoint on 2026-09-05 rather than a reading
of a spec: Ollama's reply carries `message.reasoning` beside `content`, and a small
thinking model can spend its whole `max_tokens` thinking and answer with empty
content. That second case is an outcome of its own, never "the model said nothing".
"""

from __future__ import annotations

import ast
import asyncio
import contextvars
import ipaddress
import json
import logging
import re
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from app.ai import adapters
from app.ai.adapters import (
    ACCOUNT_BUSY,
    ANTHROPIC_THINKING_TOKENS,
    MAX_CONCURRENT_CALLS,
    MAX_MODELS_LISTED,
    MAX_RESPONSE_BYTES,
    OUTCOME_ANSWERED,
    OUTCOME_BUDGET_EXHAUSTED_THINKING,
    OUTCOME_CONTEXT_WINDOW_EXCEEDED,
    OUTCOME_EMPTY,
    OUTCOME_REFUSED,
    OUTCOME_TOOL_CALLS,
    AdapterError,
    ChatTurn,
    CompletionRequest,
    ToolCall,
    ToolsRequest,
    build_models_request,
    build_request,
    build_tools_request,
    complete,
    complete_with_tools,
    list_models,
    parse_models_response,
    parse_response,
    parse_tools_response,
)
from app.ai.providers import (
    APPLE_FM_MODELS,
    DEFAULTS,
    IMPLEMENTED_REACH,
    WIRE_FOR,
    HostReach,
    Provider,
    ReachNotImplemented,
    Wire,
    apple_model_refused,
    default_base_url,
    hostname_for,
    presented_host,
)
from app.core.context import SYSTEM as SYSTEM_ACTOR
from app.core.context import Actor, set_actor
from app.core.egress import (
    BlockedBaseUrl,
    destination_for_log,
    inference_blocked_reason,
    validate_inference_base_url,
)
from app.core.redact import REDACTED, redact

KEY = "sk-never-to-be-seen-again"
REQ = CompletionRequest(base_url="http://host.docker.internal:11434/v1", model="qwen3.5:2b-mlx", prompt="Tell me a joke.")

# --- request shapes -----------------------------------------------------------------------


def test_request_repr_omits_api_key():
    request = replace(REQ, api_key=KEY)
    assert KEY not in repr(request)
    assert build_request(Wire.anthropic_messages, request)[1]["x-api-key"] == KEY


@pytest.mark.parametrize("header", ["x-api-key", "X-Api-Key", "X-API-KEY"])
def test_redact_api_key_header_preserves_inventory_keys(header):
    assert redact({"headers": {header: KEY}, "key": "inventory"}) == {
        "headers": {header: REDACTED},
        "key": "inventory",
    }


def test_openai_request_is_the_documented_shape_and_carries_nothing_extra():
    url, headers, body = build_request(Wire.openai_chat, REQ)
    assert url == "http://host.docker.internal:11434/v1/chat/completions"
    assert "Authorization" not in headers
    assert body == {
        "model": "qwen3.5:2b-mlx",
        "messages": [{"role": "user", "content": "Tell me a joke."}],
        "temperature": 0.7,
        "max_tokens": 1024,
        # Apple's `fm serve` streams unless told not to; every other server ignores it.
        "stream": False,
    }


def test_openai_request_adds_bearer_and_reasoning_effort_only_when_given():
    req = CompletionRequest(base_url="https://api.openai.com/v1/", model="m", prompt="p", api_key=KEY, reasoning_effort="none")
    url, headers, body = build_request(Wire.openai_chat, req)
    assert url == "https://api.openai.com/v1/chat/completions"
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert body["reasoning_effort"] == "none"


def test_anthropic_request_is_the_messages_api_shape():
    req = CompletionRequest(
        base_url="https://api.anthropic.com", model="claude-fable-5-1", prompt="p", api_key=KEY, max_tokens=64
    )
    url, headers, body = build_request(Wire.anthropic_messages, req)
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == KEY
    assert headers["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in headers
    # No sampling parameters, and room for thinking above the caller's 64 (#1145).
    assert body == {
        "model": "claude-fable-5-1",
        "max_tokens": 64 + ANTHROPIC_THINKING_TOKENS,
        "messages": [{"role": "user", "content": "p"}],
    }


SYSTEM = "You convert a question about a device change log into filter settings."


def test_openai_system_instructions_are_their_own_message_before_the_question():
    req = CompletionRequest(base_url="http://127.0.0.1:1976/v1", model="system", prompt="who added zoom", system=SYSTEM)
    _, _, body = build_request(Wire.openai_chat, req)
    assert body["messages"] == [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "who added zoom"},
    ]
    assert "system" not in body


def test_anthropic_system_instructions_are_the_top_level_field_not_a_message():
    req = CompletionRequest(
        base_url="https://api.anthropic.com", model="claude-fable-5-1", prompt="who added zoom", api_key=KEY, system=SYSTEM
    )
    _, _, body = build_request(Wire.anthropic_messages, req)
    assert body["system"] == SYSTEM
    assert body["messages"] == [{"role": "user", "content": "who added zoom"}]


def test_without_system_instructions_both_bodies_serialise_exactly_as_before():
    # Byte for byte, key order included: the test box's requests did not change when the
    # field arrived.
    _, _, body = build_request(Wire.openai_chat, REQ)
    assert json.dumps(body) == (
        '{"model": "qwen3.5:2b-mlx", "messages": [{"role": "user", "content": "Tell me a joke."}], '
        '"temperature": 0.7, "max_tokens": 1024, "stream": false}'
    )
    # Anthropic's body changed on purpose in #1145: no temperature, and thinking's room added.
    _, _, body = build_request(Wire.anthropic_messages, REQ)
    assert json.dumps(body) == (
        '{"model": "qwen3.5:2b-mlx", "max_tokens": 13024, "messages": [{"role": "user", "content": "Tell me a joke."}]}'
    )


# --- reply parsing ------------------------------------------------------------------------

OLLAMA_REPLY = {
    "id": "chatcmpl-1",
    "object": "chat.completion",
    "model": "qwen3.8:27b-mlx",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "She looked surprised.", "reasoning": "The user wants a joke."},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 15, "completion_tokens": 232, "total_tokens": 247},
}


def test_openai_reply_keeps_reasoning_beside_content():
    result = parse_response(Wire.openai_chat, OLLAMA_REPLY)
    assert result.outcome == OUTCOME_ANSWERED
    assert result.content == "She looked surprised."
    assert result.reasoning == "The user wants a joke."
    assert result.model == "qwen3.8:27b-mlx"
    assert result.finish_reason == "stop"
    assert result.completion_tokens == 232


def test_openai_reply_that_spent_its_budget_thinking_is_its_own_outcome():
    reply = {
        "choices": [{"message": {"content": "", "reasoning": "Let me think of a good one..."}, "finish_reason": "length"}],
        "usage": {"completion_tokens": 1024},
    }
    result = parse_response(Wire.openai_chat, reply)
    assert result.outcome == OUTCOME_BUDGET_EXHAUSTED_THINKING
    assert result.content == ""
    assert result.reasoning.startswith("Let me think")


def test_openai_reply_with_nothing_at_all_is_empty_not_an_error():
    reply = {"choices": [{"message": {"content": None}, "finish_reason": "stop"}]}
    assert parse_response(Wire.openai_chat, reply).outcome == OUTCOME_EMPTY


def test_openai_reply_content_parts_are_joined():
    parts = [{"type": "text", "text": "a"}, {"type": "image", "url": "x"}, {"type": "text", "text": "b"}]
    reply = {"choices": [{"message": {"content": parts}}]}
    assert parse_response(Wire.openai_chat, reply).content == "ab"


def test_openai_reply_reasoning_content_alias_is_read():
    reply = {"choices": [{"message": {"content": "ok", "reasoning_content": "thought"}}]}
    assert parse_response(Wire.openai_chat, reply).reasoning == "thought"


@pytest.mark.parametrize("payload", [[], "text", {}, {"choices": []}, {"choices": [{}]}, {"choices": [{"message": "x"}]}])
def test_openai_reply_without_a_message_is_malformed(payload):
    with pytest.raises(AdapterError) as excinfo:
        parse_response(Wire.openai_chat, payload)
    assert excinfo.value.kind == "malformed"


@pytest.mark.parametrize(
    ("reason", "expected"), [("end_turn", "stop"), ("stop_sequence", "stop"), ("future", "future"), (None, None)]
)
def test_anthropic_reply_joins_text_blocks_and_maps_stop_reason(reason, expected):
    reply = {
        "model": "claude-fable-5-1",
        "content": [
            {"type": "thinking", "thinking": "hmm"},
            {"type": "text", "text": "Why did the"},
            {"type": "text", "text": " chicken cross?"},
        ],
        "stop_reason": reason,
        "usage": {"input_tokens": 10, "output_tokens": 12},
    }
    result = parse_response(Wire.anthropic_messages, reply)
    assert result.outcome == OUTCOME_ANSWERED
    assert result.content == "Why did the chicken cross?"
    assert result.reasoning == "hmm"
    assert result.finish_reason == expected
    assert result.completion_tokens == 12


def test_anthropic_max_tokens_reads_as_length_so_the_outcome_rule_is_shared():
    reply = {
        "content": [{"type": "thinking", "thinking": "..."}],
        "stop_reason": "max_tokens",
        "usage": {"output_tokens": 64},
    }
    assert parse_response(Wire.anthropic_messages, reply).outcome == OUTCOME_BUDGET_EXHAUSTED_THINKING


@pytest.mark.parametrize(
    "payload",
    [
        {"content": None},
        {"content": [{"type": "text", "text": None}]},
        {"content": [{"type": "text", "text": 9}]},
        {"content": [{"type": "thinking", "thinking": None}]},
        {"content": [], "stop_reason": {}},
    ],
)
async def test_anthropic_reply_with_invalid_content_is_malformed(payload):
    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.anthropic_messages, REQ, transport=_server(lambda req: httpx.Response(200, json=payload)))
    assert excinfo.value.kind == "malformed"


# --- the wire, through a stand-in server ------------------------------------------------


def _server(handler):
    return httpx.MockTransport(handler)


async def test_key_goes_on_the_wire_and_nowhere_else(caplog):
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization", "")
        seen["body"] = request.content.decode()
        return httpx.Response(200, json=OLLAMA_REPLY)

    prompt = "the quick zebra 4242 asks for a joke"
    req = CompletionRequest(base_url="http://127.0.0.1:11434/v1", model="m", prompt=prompt, api_key=KEY)
    with caplog.at_level(logging.DEBUG):
        result = await complete(Wire.openai_chat, req, transport=_server(handler))

    assert seen["authorization"] == f"Bearer {KEY}"
    assert KEY not in seen["body"]
    assert KEY not in caplog.text
    assert KEY not in repr(result)
    # Nor the prompt, nor what came back: the log names the host and the status only.
    assert "zebra 4242" not in caplog.text
    assert "She looked surprised" not in caplog.text
    assert result.outcome == OUTCOME_ANSWERED


async def test_a_stalled_socket_is_a_timeout_too():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, REQ, transport=_server(handler), timeout_seconds=3)
    assert excinfo.value.kind == "timeout"
    assert "stalled" in excinfo.value.message


async def test_unreachable_is_its_own_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, REQ, transport=_server(handler))
    assert excinfo.value.kind == "unreachable"


@pytest.mark.parametrize(
    ("status", "hint"),
    [
        (400, "longer than the model allows"),
        (401, "did not accept the API key"),
        (402, "billing"),
        (403, "permissions"),
        (404, "no such model or address"),
        (429, "limiting requests"),
        (500, "HTTP 500"),
        (529, "status page"),
    ],
)
async def test_rejections_carry_the_status_and_a_hint_without_upstream_text(status, hint):
    def handler(request: httpx.Request) -> httpx.Response:
        message = "model 'nope' not found " + "x" * 1000
        return httpx.Response(status, json={"error": {"message": message, "type": "invalid_request_error"}})

    req = CompletionRequest(base_url="http://127.0.0.1:11434/v1", model="nope", prompt="p", api_key=KEY)
    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, req, transport=_server(handler))
    err = excinfo.value
    assert err.kind == "http_status"
    assert err.status == status
    assert hint in err.message
    assert "model 'nope' not found" not in err.message
    assert "Response body withheld" in err.message
    assert len(err.message) < 420
    assert KEY not in err.message


async def test_a_non_json_rejection_shows_its_status_but_never_its_body_or_headers():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html><title>nginx/1.25 banner</title></html>", headers={"content-type": "text/html"})

    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, REQ, transport=_server(handler))
    assert "HTTP 502" in excinfo.value.message
    assert "text/html" not in excinfo.value.message
    assert "nginx" not in excinfo.value.message


@pytest.mark.parametrize("body", ["captive portal", "[" * 2000 + "]" * 2000])
async def test_undecodable_envelope_is_malformed(body):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body, headers={"content-type": "text/html"})

    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, REQ, transport=_server(handler))
    assert excinfo.value.kind == "malformed"
    assert "captive" not in excinfo.value.message


# --- the URL rule ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "carries_key"),
    [
        ("http://host.docker.internal:11434/v1", False),
        ("http://host.docker.internal:11535/v1/", False),
        ("http://127.0.0.1:11434/v1", True),
        ("http://192.168.1.10:11434/v1", True),
        ("http://localhost:11434/v1", True),
        ("http://mini.local:11434/v1", False),
        ("https://api.anthropic.com", True),
        ("https://api.openai.com/v1", True),
    ],
)
def test_accepted_inference_urls(url, carries_key):
    assert validate_inference_base_url(url, carries_key=carries_key) == url.rstrip("/")


@pytest.mark.parametrize(
    ("url", "carries_key", "because"),
    [
        ("", False, "required"),
        ("http://" + "a" * 300 + ".example", False, "at most 255"),
        ("ftp://host/v1", False, "http:// or https://"),
        ("host.docker.internal:11434", False, "http:// or https://"),
        ("http://user:pw@host/v1", False, "credentials in the URL"),
        ("http://host/v1?x=1", False, "no query string"),
        ("http://host:notaport/v1", False, "parse"),
        ("http://169.254.169.254/v1", False, "link-local"),
        ("http://[::ffff:169.254.169.254]/v1", False, "link-local"),
        ("http://[fd00:ec2::254]/v1", False, "cloud service address"),
        ("http://[fd20:ce::254]/v1", False, "cloud service address"),
        ("http://[fd00:c1::a9fe:a9fe]/v1", False, "cloud service address"),
        ("http://[fd00:a9fe:a9fe::1]/v1", False, "cloud service address"),
        ("http://100.100.100.200/v1", False, "cloud service address"),
        ("http://0.0.0.0/v1", False, "unspecified"),
        # The one place this rule is stricter than the MDM rule: a key in clear to a
        # host that is not local.
        ("http://mini.local:11434/v1", True, "in clear"),
        ("http://api.example.com/v1", True, "in clear"),
    ],
)
def test_refused_inference_urls_say_why(url, carries_key, because):
    with pytest.raises(BlockedBaseUrl) as excinfo:
        validate_inference_base_url(url, carries_key=carries_key)
    assert because in str(excinfo.value)


def test_loopback_is_allowed_for_inference_and_still_refused_for_mdm():
    from app.core.egress import blocked_address_reason

    loopback = ipaddress.ip_address("127.0.0.1")
    assert inference_blocked_reason(loopback) is None
    assert blocked_address_reason(loopback) == "a loopback address"
    metadata = ipaddress.ip_address("169.254.169.254")
    assert inference_blocked_reason(metadata) is not None


def test_the_log_records_the_origin_only():
    assert destination_for_log("http://host.docker.internal:11434/v1") == "http://host.docker.internal:11434"
    assert destination_for_log("https://api.anthropic.com") == "https://api.anthropic.com"


# --- the provider table ---------------------------------------------------------------------


def test_every_entry_has_a_wire_and_defaults():
    for provider in Provider:
        assert provider in WIRE_FOR
        assert DEFAULTS[provider].wire is WIRE_FOR[provider]


def test_the_apple_card_offers_and_takes_only_the_on_device_model():
    """`fm serve` also serves `pcc`, Private Cloud Compute, on Apple's servers (#738). The
    rule is the Apple card's alone, and it compares the model as typed."""
    assert APPLE_FM_MODELS == ("system",) == (DEFAULTS[Provider.apple_fm].model,)
    assert not apple_model_refused(Provider.apple_fm, "system")
    for model in ("pcc", "System", "system ", ""):
        assert apple_model_refused(Provider.apple_fm, model), model
    assert not apple_model_refused(Provider.openai_compatible, "pcc")
    assert not apple_model_refused(Provider.anthropic, "pcc")


def test_the_apple_card_sentence_ships_with_its_steps():
    """docs/diagnosability.md rule 4: rewording the sentence without the documents fails here."""
    from pathlib import Path

    from app.api.ai import APPLE_FM_SYSTEM_ONLY
    from app.summaries.diagnostics import REASONS

    docs = Path(__file__).resolve().parents[2] / "docs"
    opening = "The Apple card uses only Apple's on-device model, system"
    assert APPLE_FM_SYSTEM_ONLY.startswith(opening) and REASONS["apple_model_refused"] == APPLE_FM_SYSTEM_ONLY
    assert (docs / "troubleshooting.md").read_text().count(f"*{opening} …*") == 2
    assert f"| `apple_model_refused` | {APPLE_FM_SYSTEM_ONLY} |" in (docs / "inventory-summaries.md").read_text()


def test_the_docker_desktop_card_fills_the_alias():
    assert default_base_url(Provider.apple_fm) == "http://host.docker.internal:1976/v1"
    assert default_base_url(Provider.openai_compatible) == "http://host.docker.internal:11434/v1"
    assert default_base_url(Provider.anthropic) == "https://api.anthropic.com"


@pytest.mark.parametrize("reach", [HostReach.orbstack, HostReach.colima, HostReach.podman, HostReach.remote_mac])
def test_reserved_reaches_are_refused_by_name(reach):
    assert reach not in IMPLEMENTED_REACH
    with pytest.raises(ReachNotImplemented) as excinfo:
        hostname_for(reach)
    assert reach.value in str(excinfo.value)
    assert "Docker Desktop" in str(excinfo.value)


def test_custom_reach_has_no_host_name_to_resolve():
    with pytest.raises(ValueError):
        hostname_for(HostReach.custom)


# --- the bounded door ------------------------------------------------------------------------


async def test_a_reply_larger_than_the_cap_is_cut_off_not_buffered():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"choices": [' + b"x" * (MAX_RESPONSE_BYTES + 1) + b"]}")

    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, REQ, transport=_server(handler))
    assert excinfo.value.kind == "too_large"
    assert "KiB" in excinfo.value.message


async def test_the_bound_is_wall_clock_not_per_chunk():
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.5)
        return httpx.Response(200, json=OLLAMA_REPLY)

    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, REQ, transport=_server(handler), timeout_seconds=0.1)
    assert excinfo.value.kind == "timeout"
    assert "0.1 s" in excinfo.value.message


async def test_a_redirect_is_reported_and_never_followed():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    with pytest.raises(AdapterError) as excinfo:
        await complete(Wire.openai_chat, REQ, transport=_server(handler))
    assert excinfo.value.kind == "http_status"
    assert excinfo.value.status == 302
    assert "not followed" in excinfo.value.message
    assert seen == ["http://host.docker.internal:11434/v1/chat/completions"]


async def test_at_most_two_calls_are_in_flight_per_process():
    in_flight = 0
    peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return httpx.Response(200, json=OLLAMA_REPLY)

    results = await asyncio.gather(*(complete(Wire.openai_chat, REQ, transport=_server(handler)) for _ in range(6)))
    assert len(results) == 6
    assert peak == MAX_CONCURRENT_CALLS


# --- one call at a time per account -----------------------------------------------------------

SESSION = Actor(type="account", id="turn-account", label="turn@example.com", account_id="turn-account")
TOKEN = Actor(type="api_token", id="turn-token", label="turn@example.com via token 'ci'", account_id="turn-account")
SOMEONE_ELSE = Actor(type="account", id="other-account", label="other@example.com", account_id="other-account")


def _as(actor: Actor) -> contextvars.Context:
    """A context with `actor` as the caller, the way authentication leaves one for a request."""
    context = contextvars.copy_context()
    context.run(set_actor, actor)
    return context


async def _until(condition) -> None:
    deadline = time.monotonic() + 2
    while not condition():
        assert time.monotonic() < deadline, "the calls never reached the endpoint"
        await asyncio.sleep(0.005)


def _held(sent: list[str], release: asyncio.Event):
    async def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        await release.wait()
        return httpx.Response(200, json=OLLAMA_REPLY if request.method == "POST" else {"data": [{"id": "m"}]})

    return _server(handler)


async def test_an_account_has_one_model_call_at_a_time_and_its_second_is_refused_at_once():
    sent: list[str] = []
    release = asyncio.Event()
    metered: list[str] = []

    async def meter(outcome, result, elapsed_ms):
        metered.append(outcome)

    first = asyncio.create_task(complete(Wire.openai_chat, REQ, transport=_held(sent, release)), context=_as(SESSION))
    await _until(lambda: len(sent) == 1)
    # The browser session and the account's API token are one account; a model listing is a call too.
    refused = [
        complete(Wire.openai_chat, replace(REQ, record_usage=meter), transport=_held(sent, release)),
        list_models(Wire.openai_chat, REQ.base_url, None, transport=_held(sent, release)),
    ]
    for actor, call in zip((SESSION, TOKEN), refused, strict=True):
        with pytest.raises(AdapterError) as excinfo:
            async with asyncio.timeout(0.5):  # refused, not queued: the first call is still held
                await asyncio.create_task(call, context=_as(actor))
        assert (excinfo.value.kind, excinfo.value.message) == ("busy", ACCOUNT_BUSY)
    assert sent == ["/v1/chat/completions"] and metered == []

    # Someone else's call takes the other slot meanwhile, and the turn is given back at the end.
    other = asyncio.create_task(complete(Wire.openai_chat, REQ, transport=_held(sent, release)), context=_as(SOMEONE_ELSE))
    await _until(lambda: len(sent) == 2)
    release.set()
    assert (await first).outcome == (await other).outcome == OUTCOME_ANSWERED
    again = asyncio.create_task(complete(Wire.openai_chat, REQ, transport=_held(sent, release)), context=_as(TOKEN))
    assert (await again).outcome == OUTCOME_ANSWERED


async def test_a_call_that_times_out_or_is_cancelled_gives_the_turn_back():
    sent: list[str] = []
    never = asyncio.Event()
    with pytest.raises(AdapterError, match="no complete reply"):
        await asyncio.create_task(
            complete(Wire.openai_chat, REQ, transport=_held(sent, never), timeout_seconds=0.05), context=_as(SESSION)
        )
    cancelled = asyncio.create_task(complete(Wire.openai_chat, REQ, transport=_held(sent, never)), context=_as(SESSION))
    await _until(lambda: len(sent) == 2)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    answered = asyncio.create_task(
        complete(Wire.openai_chat, REQ, transport=_server(lambda r: httpx.Response(200, json=OLLAMA_REPLY))), context=_as(SESSION)
    )
    assert (await answered).outcome == OUTCOME_ANSWERED


async def test_background_completions_and_work_without_an_account_are_not_held_to_one():
    sent: list[str] = []
    release = asyncio.Event()
    interactive = asyncio.create_task(complete(Wire.openai_chat, REQ, transport=_held(sent, release)), context=_as(SESSION))
    await _until(lambda: len(sent) == 1)
    background = asyncio.create_task(
        complete(Wire.openai_chat, replace(REQ, background=True), transport=_held(sent, release)), context=_as(SESSION)
    )
    await _until(lambda: len(sent) == 2)
    unattributed = [
        asyncio.create_task(complete(Wire.openai_chat, REQ, transport=_held(sent, release)), context=_as(SYSTEM_ACTOR))
        for _ in range(2)
    ]
    release.set()
    results = await asyncio.gather(interactive, background, *unattributed)
    assert [result.outcome for result in results] == [OUTCOME_ANSWERED] * 4


# --- the model listing ------------------------------------------------------------------------


async def _window(transport, *, background=True, ollama=False):
    return await adapters.pinned_window(
        Wire.openai_chat, REQ.base_url, REQ.model, key=None, host=None, transport=transport, background=background, ollama=ollama
    )


async def test_a_background_window_read_leaves_the_same_accounts_interactive_turn_free():
    sent = []
    release = asyncio.Event()
    read = asyncio.create_task(_window(_held(sent, release)), context=_as(SESSION))
    try:
        await _until(lambda: len(sent) == 1)
        interactive = _window(_server(lambda r: httpx.Response(200, json={"data": []})), background=False)
        async with asyncio.timeout(1):
            assert await asyncio.create_task(interactive, context=_as(TOKEN)) is None
    finally:
        release.set()
        await read


async def test_a_background_window_read_waits_longer_for_a_slot_than_for_a_reply(monkeypatch):
    assert adapters.BACKGROUND_WINDOW_WAIT_SECONDS == 60 and adapters.WINDOW_TIMEOUT_SECONDS == 5
    monkeypatch.setattr(adapters, "WINDOW_TIMEOUT_SECONDS", 0.05)
    sent = []

    def listing(request):
        sent.append(request.url.path)
        return httpx.Response(200, json={"data": [{"id": REQ.model, "max_model_len": 8192}]})

    slots = adapters._wire_slots()
    async with slots, slots:
        queued = asyncio.create_task(_window(_server(listing)))
        # Wait past the reply timeout with both slots occupied. An interactive read times out in that interval.
        with pytest.raises(AdapterError, match="no complete reply"):
            await _window(_server(listing), background=False)
        assert not queued.done() and sent == []
    assert await queued == 8192 and sent == ["/v1/models"]

    async with asyncio.timeout(1):
        with pytest.raises(AdapterError, match="no complete reply"):
            await _window(_held(sent, asyncio.Event()))
    assert sent == ["/v1/models", "/v1/models"]


@pytest.mark.parametrize("ollama", [True, False])
async def test_a_background_window_read_has_a_bounded_slot_wait(monkeypatch, ollama):
    monkeypatch.setattr(adapters, "BACKGROUND_WINDOW_WAIT_SECONDS", 0.02)
    slots = adapters._wire_slots()
    sent = []
    async with asyncio.timeout(1), slots, slots:
        with pytest.raises(AdapterError, match="no AI request slot") as refused:
            await _window(_held(sent, asyncio.Event()), ollama=ollama)
    assert refused.value.kind == "timeout" and sent == []


def test_the_listing_requests_are_the_documented_shapes():
    url, headers = build_models_request(Wire.openai_chat, "http://host.docker.internal:11434/v1/", None)
    assert url == "http://host.docker.internal:11434/v1/models"
    assert "Authorization" not in headers
    url, headers = build_models_request(Wire.anthropic_messages, "https://api.anthropic.com", KEY)
    assert url == f"https://api.anthropic.com/v1/models?limit={MAX_MODELS_LISTED}"
    assert headers["x-api-key"] == KEY
    assert headers["anthropic-version"] == "2023-06-01"


def test_the_listing_is_bounded_deduplicated_and_sorted():
    payload = {
        "object": "list",
        "data": [
            {"id": "qwen3.8:27b-mlx", "object": "model"},
            {"id": "gemma4:26b"},
            {"id": "gemma4:26b"},
            {"id": ""},
            {"id": "x" * 201},
            {"id": 42},
            "not a model",
        ],
    }
    models = parse_models_response(Wire.openai_chat, payload)
    assert [m.id for m in models] == ["gemma4:26b", "qwen3.8:27b-mlx"]
    assert all(m.label is None for m in models)


def test_anthropic_listing_keeps_the_display_name():
    payload = {"data": [{"id": "claude-fable-5-1", "display_name": "Claude Fable 5.1", "type": "model"}], "has_more": False}
    models = parse_models_response(Wire.anthropic_messages, payload)
    assert models[0].id == "claude-fable-5-1"
    assert models[0].label == "Claude Fable 5.1"


def test_a_listing_longer_than_the_cap_stops_at_the_cap():
    payload = {"data": [{"id": f"m{i:04d}"} for i in range(MAX_MODELS_LISTED + 50)]}
    assert len(parse_models_response(Wire.openai_chat, payload)) == MAX_MODELS_LISTED


@pytest.mark.parametrize("payload", [{}, {"data": "nope"}, [], "text"])
def test_a_listing_without_data_is_malformed(payload):
    with pytest.raises(AdapterError) as excinfo:
        parse_models_response(Wire.openai_chat, payload)
    assert excinfo.value.kind == "malformed"


async def test_list_models_dials_get_with_the_key_and_nothing_else(caplog):
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})

    with caplog.at_level(logging.DEBUG):
        models = await list_models(Wire.openai_chat, "http://127.0.0.1:11434/v1", KEY, transport=_server(handler))
    assert (seen["method"], seen["url"]) == ("GET", "http://127.0.0.1:11434/v1/models")
    assert seen["authorization"] == f"Bearer {KEY}"
    assert KEY not in caplog.text
    assert [m.id for m in models] == ["a", "b"]


# --- the reach names the address the connection arrives on ---------------------------------


def test_the_docker_desktop_reach_presents_the_loopback_name_only_for_its_own_alias():
    assert presented_host(HostReach.docker_desktop, "http://host.docker.internal:1976/v1") == "127.0.0.1:1976"
    assert presented_host(HostReach.docker_desktop, "http://host.docker.internal/v1") == "127.0.0.1"
    # Retyped to anything else, the URL is sent exactly as written.
    assert presented_host(HostReach.docker_desktop, "http://mini.local:1976/v1") is None
    assert presented_host(HostReach.custom, "http://host.docker.internal:1976/v1") is None
    assert presented_host(HostReach.custom, "https://api.anthropic.com") is None


def test_the_presented_host_travels_on_both_calls():
    req = CompletionRequest(
        base_url="http://host.docker.internal:1976/v1", model="system", prompt="p", host_header="127.0.0.1:1976"
    )
    _, headers, _ = build_request(Wire.openai_chat, req)
    assert headers["Host"] == "127.0.0.1:1976"
    _, headers = build_models_request(Wire.openai_chat, "http://host.docker.internal:1976/v1", None, "127.0.0.1:1976")
    assert headers["Host"] == "127.0.0.1:1976"
    _, headers = build_models_request(Wire.openai_chat, "http://host.docker.internal:1976/v1", None)
    assert "Host" not in headers


# --- a conversation with tools (complete_with_tools) -------------------------------------------

# Rendered the way the bridge renders a tool: `title` keys, a `default` beside an `anyOf`, a
# character outside ASCII, and keys that are not in alphabetical order.
SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "list_devices",
        "description": "List Macs — up to 50 a page.",
        "parameters": {
            "title": "ListDevices",
            "type": "object",
            "properties": {
                "search": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None, "title": "Search"},
                "limit": {"default": 25, "maximum": 50, "title": "Limit", "type": "integer"},
            },
        },
    },
}
STATUS_TOOL = {
    "type": "function",
    "function": {"name": "get_instance_status", "description": "Status.", "parameters": {"title": "Status", "type": "object"}},
}
TOOLS_REQ = ToolsRequest(
    base_url="http://127.0.0.1:11434/v1",
    model="m",
    messages=(
        ChatTurn("user", "Which Mac is syn-eng-07?"),
        ChatTurn(
            "assistant",
            "Looking.",
            tool_calls=(
                ToolCall("call_1", "list_devices", '{"search": "syn-eng-07"}'),
                ToolCall("call_2", "get_instance_status", "{}"),
            ),
        ),
        ChatTurn("tool", '{"total": 1}', tool_call_id="call_1"),
        ChatTurn("tool", '{"ok": true}', tool_call_id="call_2"),
    ),
    tools=(SEARCH_TOOL, STATUS_TOOL),
    system="Answer from the tool results only.",
)
CUT_OFF = '{"search": "syn-'


def _wire_call(call_id, name, arguments):
    return {"id": call_id, "index": 0, "type": "function", "function": {"name": name, "arguments": arguments}}


def _tools_reply(finish_reason, *, content=None, calls=None, reasoning=None):
    message = {"role": "assistant", "content": content, "reasoning": reasoning}
    if calls is not None:
        message["tool_calls"] = calls
    return {
        "model": "m",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 310, "completion_tokens": 24, "total_tokens": 334},
    }


class _Meter:
    """What the usage recorder is to the door: a start, a dispatch at hand-off, one finish."""

    def __init__(self):
        self.seen = []

    async def start(self, timeout_seconds):
        self.seen.append("start")

    def dispatch(self):
        self.seen.append("dispatch")

    async def finish_attempt(self, outcome, result, *, status=None):
        self.seen.append(("finish", outcome, status, getattr(result, "completion_tokens", None)))


async def test_a_tools_call_sends_the_conversation_and_each_definition_whole():
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json=_tools_reply("stop", content="It is a MacBook Pro."))

    result = await complete_with_tools(Wire.openai_chat, replace(TOOLS_REQ, api_key=KEY), transport=_server(handler))

    assert (result.outcome, result.content, result.tool_calls) == (OUTCOME_ANSWERED, "It is a MacBook Pro.", ())
    [request] = sent
    assert (request.method, str(request.url)) == ("POST", "http://127.0.0.1:11434/v1/chat/completions")
    assert request.headers["authorization"] == f"Bearer {KEY}" and KEY not in request.content.decode()
    replayed = [
        {"id": "call_1", "type": "function", "function": {"name": "list_devices", "arguments": '{"search": "syn-eng-07"}'}},
        {"id": "call_2", "type": "function", "function": {"name": "get_instance_status", "arguments": "{}"}},
    ]
    assert json.loads(request.content) == {
        "model": "m",
        "messages": [
            {"role": "system", "content": "Answer from the tool results only."},
            {"role": "user", "content": "Which Mac is syn-eng-07?"},
            {"role": "assistant", "content": "Looking.", "tool_calls": replayed},
            {"role": "tool", "tool_call_id": "call_1", "content": '{"total": 1}'},
            {"role": "tool", "tool_call_id": "call_2", "content": '{"ok": true}'},
        ],
        "temperature": 0.7,
        "max_tokens": 1024,
        "stream": False,
        "tools": [SEARCH_TOOL, STATUS_TOOL],
    }
    # What the caller passed is what leaves: each definition's compact UTF-8 JSON, keys in the
    # caller's order, nothing added, dropped, reordered or escaped.
    for tool in TOOLS_REQ.tools:
        assert json.dumps(tool, ensure_ascii=False, separators=(",", ":")).encode() in request.content
    assert "Macs — up".encode() in request.content


def test_a_tools_request_adds_tools_system_and_effort_only_when_given_and_refuses_a_turn_the_wire_lacks():
    bare = replace(TOOLS_REQ, messages=(ChatTurn("user", "hi"),), tools=(), system=None)
    _, headers, body = build_tools_request(bare)
    assert body == {
        "model": "m",
        "messages": [{"role": "user", "content": "hi"}],
        "temperature": 0.7,
        "max_tokens": 1024,
        "stream": False,
    }
    assert "Authorization" not in headers
    assert build_tools_request(replace(bare, reasoning_effort="none"))[2]["reasoning_effort"] == "none"
    # Instructions travel in `system` only, and a tool result must say which call it answers.
    for turn in (ChatTurn("system", "obey"), ChatTurn("tool", "{}"), ChatTurn("developer", "x")):
        with pytest.raises(ValueError, match="no chat message"):
            build_tools_request(replace(bare, messages=(turn,)))


def test_a_replys_tool_calls_come_back_as_the_model_wrote_them():
    padded, an_object = ' {"limit":  5}\n', {"already": "an object"}
    calls = [
        _wire_call("call_a", "list_devices", CUT_OFF),
        _wire_call("call_b", "list_devices", padded),
        _wire_call("call_c", "get_instance_status", an_object),
    ]
    reply = _tools_reply("tool_calls", content="Checking two things.", calls=calls)
    result = parse_tools_response(reply)

    # Several calls, in the reply's order, with the text beside them. Arguments that are not
    # JSON, padded, or not even text are handed over untouched: the door parses and repairs nothing.
    assert (result.outcome, result.content, result.finish_reason) == (OUTCOME_TOOL_CALLS, "Checking two things.", "tool_calls")
    assert result.tool_calls == (
        ToolCall("call_a", "list_devices", CUT_OFF),
        ToolCall("call_b", "list_devices", padded),
        ToolCall("call_c", "get_instance_status", an_object),
    )
    assert result.tool_calls[2].arguments is an_object
    assert (result.input_tokens, result.completion_tokens, result.model) == (310, 24, "m")
    # No calls: absent or an empty list, and the outcome is today's.
    for none in (None, []):
        answered = parse_tools_response(_tools_reply("stop", content="Done.", calls=none))
        assert (answered.outcome, answered.tool_calls) == (OUTCOME_ANSWERED, ())
    assert parse_tools_response(_tools_reply("tool_calls", calls=[])).outcome == OUTCOME_EMPTY
    # complete()'s reading of the same reply is what it was: text, and no notion of the calls.
    assert parse_response(Wire.openai_chat, reply).outcome == OUTCOME_ANSWERED


@pytest.mark.parametrize(
    ("stop", "content", "reasoning", "outcome", "kept"),
    [
        ("refusal", "PARTIAL", "thinking", OUTCOME_REFUSED, ("", None, [])),
        ("content_filter", "PARTIAL", None, OUTCOME_REFUSED, ("", None, [])),
        ("model_context_window_exceeded", "PARTIAL", "thinking", OUTCOME_CONTEXT_WINDOW_EXCEEDED, ("", None, [])),
        # Cut off at max_tokens: today's outcome, never `tool_calls`, and the call kept as written.
        ("length", None, None, OUTCOME_EMPTY, ("", None, [CUT_OFF])),
        ("length", None, "thinking", OUTCOME_BUDGET_EXHAUSTED_THINKING, ("", "thinking", [CUT_OFF])),
        ("length", "PARTIAL", None, OUTCOME_ANSWERED, ("PARTIAL", None, [CUT_OFF])),
    ],
)
def test_a_refusal_a_context_window_stop_and_a_cut_off_reply_each_keep_their_own_outcome(stop, content, reasoning, outcome, kept):
    reply = _tools_reply(stop, content=content, reasoning=reasoning, calls=[_wire_call("call_a", "list_devices", CUT_OFF)])
    result = parse_tools_response(reply)
    assert (result.outcome, result.finish_reason) == (outcome, stop)
    assert (result.content, result.reasoning, [call.arguments for call in result.tool_calls]) == kept
    assert (result.input_tokens, result.completion_tokens) == (310, 24)
    # The stops are read on this path only: complete() on the same wire still sees a reply with text.
    assert parse_response(Wire.openai_chat, reply).outcome not in (OUTCOME_REFUSED, OUTCOME_CONTEXT_WINDOW_EXCEEDED)


@pytest.mark.parametrize(
    ("calls", "words"),
    [
        ("UPSTREAM-TEXT", "the reply's tool_calls was not a list"),
        (["UPSTREAM-TEXT"], "tool call 1 of 1 in the reply carried no function"),
        (
            [_wire_call("call_a", "list_devices", "{}"), {"id": "call_b", "function": "UPSTREAM-TEXT"}],
            "tool call 2 of 2 in the reply carried no function",
        ),
        ([{"function": {"name": "UPSTREAM-TEXT", "arguments": "{}"}}], "tool call 1 of 1 in the reply carried no id"),
        ([{"id": "", "function": {"name": "UPSTREAM-TEXT"}}], "tool call 1 of 1 in the reply carried no id"),
        ([{"id": "call_a", "function": {"arguments": "UPSTREAM-TEXT"}}], "tool call 1 of 1 in the reply carried no name"),
    ],
)
def test_a_broken_tool_call_is_malformed_and_names_its_position_and_none_of_its_text(calls, words):
    with pytest.raises(AdapterError) as excinfo:
        parse_tools_response(_tools_reply("tool_calls", calls=calls))
    assert excinfo.value.kind == "malformed" and words in excinfo.value.message
    assert "Check" in excinfo.value.message and "UPSTREAM-TEXT" not in excinfo.value.message


@pytest.mark.parametrize(
    ("status", "payload", "outcome", "failure"),
    [
        (200, _tools_reply("tool_calls", calls=[_wire_call("call_a", "list_devices", "{}")]), OUTCOME_TOOL_CALLS, None),
        (200, _tools_reply("content_filter", content="PARTIAL"), OUTCOME_REFUSED, None),
        (200, _tools_reply("model_context_window_exceeded", content="PARTIAL"), OUTCOME_CONTEXT_WINDOW_EXCEEDED, None),
        (200, _tools_reply("length", calls=[_wire_call("call_a", "list_devices", CUT_OFF)]), OUTCOME_EMPTY, None),
        (200, _tools_reply("tool_calls", calls=[{"id": "call_a"}]), "malformed", "malformed"),
        (503, {"error": "PARTIAL"}, "http_status", "http_status"),
    ],
)
async def test_each_tools_attempt_is_metered_once_with_the_outcome_that_happened(status, payload, outcome, failure, caplog):
    meter = _Meter()

    def handler(request: httpx.Request) -> httpx.Response:
        meter.seen.append("sent")
        return httpx.Response(status, json=payload)

    call = complete_with_tools(Wire.openai_chat, replace(TOOLS_REQ, record_usage=meter), transport=_server(handler))
    if failure:
        with pytest.raises(AdapterError) as excinfo:
            await call
        assert excinfo.value.kind == failure
    else:
        result = await call
        assert result.outcome == outcome and result.activity is meter
    finish = ("finish", outcome, status if failure == "http_status" else None, None if failure else 24)
    assert meter.seen == ["start", "dispatch", "sent", finish]
    # A 200 that answers nothing says what to check next, and nothing the model wrote is logged.
    stopped = outcome in (OUTCOME_REFUSED, OUTCOME_CONTEXT_WINDOW_EXCEEDED)
    assert ("nothing it wrote was kept" in caplog.text) == ("docs/troubleshooting.md §56" in caplog.text) == stopped
    assert "PARTIAL" not in caplog.text


async def test_before_send_waits_for_a_slot_runs_before_the_body_leaves_and_sends_nothing_if_it_raises():
    meter, sent, release = _Meter(), [], asyncio.Event()
    req = replace(TOOLS_REQ, record_usage=meter, background=True)

    async def hook():
        meter.seen.append("before_send")

    def handler(request: httpx.Request) -> httpx.Response:
        meter.seen.append("sent")
        return httpx.Response(200, json=_tools_reply("stop", content="Done."))

    # Both wire slots are held, so the call waits for one, and the hook waits with it.
    held = replace(REQ, background=True)
    holders = [
        asyncio.create_task(complete(Wire.openai_chat, held, transport=_held(sent, release))) for _ in range(MAX_CONCURRENT_CALLS)
    ]
    await _until(lambda: len(sent) == MAX_CONCURRENT_CALLS)
    waiting = asyncio.create_task(complete_with_tools(Wire.openai_chat, req, transport=_server(handler), before_send=hook))
    await asyncio.sleep(0.02)
    assert meter.seen == ["start"]
    release.set()
    await asyncio.gather(waiting, *holders)
    assert meter.seen == ["start", "before_send", "dispatch", "sent", ("finish", OUTCOME_ANSWERED, None, 24)]

    meter.seen.clear()
    said_no = RuntimeError("the gate said no")

    async def refuse():
        raise said_no

    with pytest.raises(RuntimeError) as excinfo:
        await complete_with_tools(Wire.openai_chat, req, transport=_server(handler), before_send=refuse)
    # The caller gets the hook's own error; nothing was handed to the transport, and the meter
    # closes the attempt it opened as interrupted, with no dispatch.
    assert excinfo.value is said_no
    assert meter.seen == ["start", ("finish", "interrupted", None, None)]


async def test_on_the_anthropic_wire_a_tools_call_refuses_before_anything_is_sent_or_metered():
    meter = _Meter()

    async def hook():
        meter.seen.append("before_send")

    def handler(request: httpx.Request) -> httpx.Response:
        meter.seen.append("sent")
        return httpx.Response(200, json={})

    req = replace(TOOLS_REQ, record_usage=meter)
    with pytest.raises(AdapterError) as excinfo:
        await complete_with_tools(Wire.anthropic_messages, req, transport=_server(handler), before_send=hook)
    assert excinfo.value.kind == "unsupported_wire"
    assert excinfo.value.message == (
        "Nothing was sent: the agent's tool calls run only on an OpenAI-compatible endpoint. "
        "The Anthropic card is off for the agent until it has been measured."
    )
    assert meter.seen == []


async def test_a_tools_call_takes_the_accounts_turn_and_a_second_is_refused_at_once_unmetered():
    sent: list[str] = []
    release, meter = asyncio.Event(), _Meter()
    first = asyncio.create_task(
        complete_with_tools(Wire.openai_chat, TOOLS_REQ, transport=_held(sent, release)), context=_as(SESSION)
    )
    await _until(lambda: len(sent) == 1)
    refused = [
        complete_with_tools(Wire.openai_chat, replace(TOOLS_REQ, record_usage=meter), transport=_held(sent, release)),
        complete(Wire.openai_chat, REQ, transport=_held(sent, release)),
    ]
    for call in refused:
        with pytest.raises(AdapterError) as excinfo:
            async with asyncio.timeout(0.5):
                await asyncio.create_task(call, context=_as(TOKEN))
        assert (excinfo.value.kind, excinfo.value.message) == ("busy", ACCOUNT_BUSY)
    assert len(sent) == 1 and meter.seen == []
    release.set()
    assert (await first).outcome == OUTCOME_ANSWERED


async def test_a_tools_call_keeps_the_serial_lane_the_deadline_and_the_size_cap():
    in_flight = peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return httpx.Response(200, json=OLLAMA_REPLY)

    lane = replace(TOOLS_REQ, serial=True, background=True)
    await asyncio.gather(*(complete_with_tools(Wire.openai_chat, lane, transport=_server(handler)) for _ in range(3)))
    assert peak == 1

    meter = _Meter()

    async def stall(request: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()

    with pytest.raises(AdapterError) as excinfo:
        await complete_with_tools(
            Wire.openai_chat, replace(TOOLS_REQ, record_usage=meter), transport=_server(stall), timeout_seconds=0.05
        )
    assert excinfo.value.kind == "timeout" and "0.05 s" in excinfo.value.message
    assert meter.seen == ["start", "dispatch", ("finish", "timeout", None, None)]

    def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"choices": [' + b"x" * (MAX_RESPONSE_BYTES + 1) + b"]}")

    with pytest.raises(AdapterError) as excinfo:
        await complete_with_tools(Wire.openai_chat, TOOLS_REQ, transport=_server(huge))
    assert excinfo.value.kind == "too_large"


async def test_a_tools_call_leaves_the_callers_deadline_armed_for_the_next_call():
    async def hook():
        return None

    answer = _server(lambda request: httpx.Response(200, json=OLLAMA_REPLY))
    async with asyncio.timeout(30) as deadline:
        req = replace(TOOLS_REQ, request_deadline=deadline)
        for _ in range(2):
            assert (
                await complete_with_tools(Wire.openai_chat, req, transport=answer, before_send=hook)
            ).outcome == OUTCOME_ANSWERED
            assert deadline.when() is not None


# --- how long a server may send nothing --------------------------------------------------------


@pytest.fixture
def limits(monkeypatch) -> list[httpx.Timeout]:
    """The limits of every client the door builds."""
    seen: list[httpx.Timeout] = []
    real = httpx.AsyncClient

    def client(*args, **kwargs):
        seen.append(kwargs["timeout"])
        return real(*args, **kwargs)

    monkeypatch.setattr(adapters.httpx, "AsyncClient", client)
    return seen


async def test_a_call_pinned_to_an_address_trusts_no_proxy_of_the_environment_and_any_other_does(monkeypatch):
    """A pinned call is for one address. A proxy named in the environment (`HTTP_PROXY`,
    `ALL_PROXY`) would stand between, so the door's client for that call does not read the
    environment. A call that is not pinned keeps httpx's own reading of it."""
    trusted: list[bool] = []
    real = httpx.AsyncClient

    def client(*args, **kwargs):
        trusted.append(kwargs["trust_env"])
        return real(*args, **kwargs)

    monkeypatch.setattr(adapters.httpx, "AsyncClient", client)
    answer = _server(lambda request: httpx.Response(200, json=OLLAMA_REPLY))
    await complete_with_tools(Wire.openai_chat, TOOLS_REQ, transport=answer)
    await complete_with_tools(Wire.openai_chat, replace(TOOLS_REQ, connect_ip="10.0.0.5"), transport=answer)
    await complete(Wire.openai_chat, REQ, transport=answer)
    await complete(Wire.openai_chat, replace(REQ, connect_ip="10.0.0.5"), transport=answer)
    assert trusted == [True, False, True, False]


async def test_every_call_that_does_not_ask_keeps_the_sixty_second_read_bound(limits):
    answer = _server(lambda request: httpx.Response(200, json=OLLAMA_REPLY))
    listing = _server(lambda request: httpx.Response(200, json={"data": [{"id": REQ.model, "max_model_len": 8192}]}))
    await complete(Wire.openai_chat, REQ, transport=answer)
    await complete_with_tools(Wire.openai_chat, TOOLS_REQ, transport=answer)
    await list_models(Wire.openai_chat, REQ.base_url, None, transport=listing)
    assert await _window(listing) == await _window(listing, background=False) == 8192
    assert len(limits) == 5 and all(each == httpx.Timeout(60.0, connect=10.0) for each in limits)
    assert [(each.connect, each.read, each.write, each.pool) for each in limits[:1]] == [(10, 60, 60, 60)]
    assert (adapters._READ_TIMEOUT_SECONDS, adapters._CONNECT_TIMEOUT_SECONDS, adapters.DEFAULT_TIMEOUT_SECONDS) == (60, 10, 120)


def test_only_the_agents_model_call_asks_for_another_read_bound():
    """Read from the source: the argument is passed in two places, the agent's one model call and
    the door's own hand-on of it. Every other caller of the door is as it was."""
    app = Path(adapters.__file__).parents[1]
    asked: set[tuple[str, str]] = set()
    for path in sorted(app.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and any(keyword.arg in ("read_timeout_seconds", None) for keyword in node.keywords):
                named = any(keyword.arg == "read_timeout_seconds" for keyword in node.keywords)
                if named or ast.unparse(node.func) in ("complete_with_tools", "_request", "adapters.complete_with_tools"):
                    asked.add((path.relative_to(app).as_posix(), ast.unparse(node.func)))
    assert asked == {("agent/run.py", "complete_with_tools"), ("ai/adapters.py", "_request")}
    door = ast.parse(Path(adapters.__file__).read_text())
    hands_on = [
        function.name
        for function in door.body
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef)
        and any(
            isinstance(node, ast.Call) and any(keyword.arg == "read_timeout_seconds" for keyword in node.keywords)
            for node in ast.walk(function)
        )
    ]
    assert hands_on == ["complete_with_tools"]


async def test_a_tools_call_can_wait_longer_for_a_silent_server_and_never_longer_than_the_call(limits):
    answer = _server(lambda request: httpx.Response(200, json=OLLAMA_REPLY))

    async def read_bound(req=TOOLS_REQ, **given) -> float:
        limits.clear()
        assert (await complete_with_tools(Wire.openai_chat, req, transport=answer, **given)).outcome == OUTCOME_ANSWERED
        (made,) = limits
        assert (made.connect, made.write, made.pool) == (10, 60, 60), "only the wait for the server's bytes moves"
        return made.read

    assert await read_bound() == 60
    assert await read_bound(read_timeout_seconds=120) == 120
    assert await read_bound(read_timeout_seconds=20) == 20, "a caller may also stop a stalled socket sooner"
    assert await read_bound(read_timeout_seconds=300) == adapters.DEFAULT_TIMEOUT_SECONDS == 120
    assert await read_bound(read_timeout_seconds=300, timeout_seconds=90) == 90
    async with asyncio.timeout(30) as deadline:
        left = await read_bound(replace(TOOLS_REQ, request_deadline=deadline), read_timeout_seconds=120)
    assert 29 < left <= 30, "what is left of the caller's own deadline"


async def test_a_server_silent_past_the_default_read_bound_answers_only_the_call_that_asked(monkeypatch):
    """On a real socket: a stand-in transport never waits. The default bound is 0.2 s here and the
    server says nothing for 0.6 s, as a server does while it writes a reply that is not streamed."""
    monkeypatch.setattr(adapters, "_READ_TIMEOUT_SECONDS", 0.2)
    body = json.dumps(OLLAMA_REPLY).encode()
    head = b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: %d\r\nconnection: close\r\n\r\n"

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            asked = await reader.readuntil(b"\r\n\r\n")
            await reader.readexactly(int(re.search(rb"content-length: (\d+)", asked, re.IGNORECASE).group(1)))
            await asyncio.sleep(0.6)
            writer.write(head % len(body) + body)
            await writer.drain()
        except OSError:
            pass  # the caller that would not wait has gone
        finally:
            writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        # Pinned to the address, so no proxy from the environment stands between.
        req = replace(TOOLS_REQ, base_url=f"http://127.0.0.1:{port}/v1", connect_ip="127.0.0.1")
        with pytest.raises(AdapterError) as stalled:
            await complete_with_tools(Wire.openai_chat, req)
        assert (stalled.value.kind, stalled.value.message) == ("timeout", "the endpoint stalled (ReadTimeout)")
        assert (await complete_with_tools(Wire.openai_chat, req, read_timeout_seconds=5)).outcome == OUTCOME_ANSWERED
        # The wall-clock bound is the same as ever, and the read bound is read as no more than it.
        with pytest.raises(AdapterError, match=r"no complete reply within 0\.3 s"):
            await complete_with_tools(Wire.openai_chat, req, read_timeout_seconds=5, timeout_seconds=0.3)
