"""Two wire adapters, one bounded wire, one normalised result (#319, #322).

``openai_chat`` speaks ``POST {base}/chat/completions`` and ``GET {base}/models`` —
Ollama, OpenAI itself, a gateway, LM Studio, vLLM, and the Apple Foundation Models shim
all answer them. ``anthropic_messages`` speaks ``POST {base}/v1/messages`` and
``GET {base}/v1/models``. Both take the same request shapes and return the same result
shapes so the endpoint and the page never branch on the wire.

Things this module is strict about, each learned against a real endpoint on 2026-09-05
or named in the attack-surface review (``docs/ai-threat-model.md``) rather than assumed:

- **The endpoint is hostile on the way back.** Every call goes through one door,
  ``_request``: a wall-clock bound on the whole exchange (``asyncio.timeout``, because
  httpx's read timeout is per chunk and a one-byte-per-minute drip would otherwise hold
  a worker for as long as it liked; that per-chunk bound is 60 seconds for every caller
  but one that asks: ``complete_with_tools`` takes ``read_timeout_seconds`` for a server that
  writes nothing until its whole reply is ready, and never reads it as more than that
  call's own wall-clock bound), a size cap read while streaming (a reply to "tell
  me a joke" is bytes, and a gigabyte is an attack), redirects never followed (a 302 to
  ``169.254.169.254`` would turn the URL rule into a bypass), at most two calls in
  flight per process (never a fan-out, by mechanism), and at most one call in flight or
  waiting per signed-in account (``MAX_CALLS_PER_ACCOUNT``): a second is refused at once
  as ``busy``, so one person's questions can never hold both slots and queue everyone
  else's behind them until their deadlines pass.
- **Thinking is a separate field, and it can eat the whole budget.** Ollama returns
  ``message.reasoning`` beside ``content`` (other servers say ``reasoning_content``);
  a small thinking model given 1024 tokens spent every one of them thinking and
  answered with empty content. That is reported as its own outcome,
  ``budget_exhausted_thinking``, with the reasoning attached, never as "the model
  said nothing". Sending OpenAI's ``reasoning_effort`` is what actually stops it
  (``think: false`` was ignored), so the request carries that field when asked.
- **Anthropic's wire sends no sampling parameters, and gives thinking room of its own.**
  Claude Fable 5.x, Opus 5.5 to 4.7 and Sonnet 5 refuse ``temperature``, ``top_p`` and
  ``top_k`` with a 400, and Opus 5.6, Sonnet 5.6 and 5.5 and Haiku 5.5 refuse any value but the default,
  so ``req.temperature`` reaches ``openai_chat`` only. Most of them (not Opus 4.8 or 4.7)
  think unasked, and thinking counts against ``max_tokens``, so the request adds
  ``ANTHROPIC_THINKING_TOKENS`` to the caller's answer budget. A ``refusal`` stop is its own outcome, ``refused``, and
  keeps none of the text. This is from Anthropic's documentation, not a live call (#1145).
  A ``model_context_window_exceeded`` stop is handled the same way, as ``context_window_exceeded``:
  the model's context window filled before it finished (Kyle, 2026-12-15).
- **The key never appears anywhere but the wire.** Not in an exception, not in a log
  line, not in the reply. Errors describe the response, never the request.
- **Failures expose status and next checks, never upstream text.** An error body or
  transport exception can echo the saved key or prompt, even when it is valid JSON.
- **In the Mac app, a loopback port is not proof of this account.** Every user account on a
  Mac shares 127.0.0.1, so whoever bound 1976 or 11434 after the operator's own server quit
  would receive the facts, the question and the saved key. Before anything is built or sent,
  the door asks lsof whether a program of this macOS account is listening at the loopback
  address the call would reach, dials only an address it proved, and otherwise refuses as
  ``listener_unverified`` (``_proven_listener``). A container's loopback is its own, so a
  container is not asked.
- **A reply that asks for tools is not an answer, and it comes back as written.**
  ``complete_with_tools`` carries a conversation and tool definitions on the OpenAI chat wire
  only, through the same door and the same meter. The definitions leave as the caller passed
  them, and a reply's tool calls return with their arguments exactly as the reply carried them,
  never parsed or repaired, under an outcome of their own, ``tool_calls``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import socket
import time
import weakref
from collections import Counter
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.ai import host_detect
from app.ai.providers import BUILTIN_APPLE, Wire
from app.ai.status_words import ai_listing_message, ai_status_message
from app.core.ai_model_names import MAX_MODEL_ID_CHARS, valid_ollama_name
from app.core.context import get_actor
from app.core.egress import dialled_host
from app.core.outbound_errors import transport_failure

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"
# Wall clock for one whole exchange, including waiting for a slot.
DEFAULT_TIMEOUT_SECONDS = 120.0
# Background model-limit reads may wait longer for a slot, never longer for a reply.
BACKGROUND_WINDOW_WAIT_SECONDS = 60
WINDOW_TIMEOUT_SECONDS = 5
_CONNECT_TIMEOUT_SECONDS = 10.0
# Per chunk. The total above is the real bound; this only stops a stalled socket sooner. Every
# caller gets this one. `complete_with_tools` alone can be given another for one call, never
# more than that call's whole bound (`read_timeout_seconds`).
_READ_TIMEOUT_SECONDS = 60.0
MAX_RESPONSE_BYTES = 1_048_576
MAX_CONCURRENT_CALLS = 2
# Per signed-in account (a browser session or any of the account's API tokens), per
# process. Below the slot count on purpose: one account can never hold every slot, so
# another person's question waits for at most one other person's call, never a backlog.
MAX_CALLS_PER_ACCOUNT = 1
# Whoever asked may be a viewer, so the sentence names what to wait for, not a setting.
ACCOUNT_BUSY = (
    "Another AI request from this account is still running, and each account gets one at a time "
    "so that one person's questions cannot keep the model from everyone else's. Wait for that "
    "answer (it may be in another tab, or a script using one of this account's API tokens), then ask again."
)
LISTENER_UNVERIFIED = "listener_unverified"
LISTENER_NOT_THIS_ACCOUNT = (
    "Nothing was sent to {where}: no program in the macOS user account running LoonInspect is listening "
    "there, and another user account on this Mac may hold that port. Start fm serve or your model server "
    "in this user account, then retry."
)
LISTENER_UNCHECKED = (
    "Nothing was sent to {where}: LoonInspect could not check which macOS user account is listening there, "
    "and another user account on this Mac may hold that port. Retry; if this repeats, check that "
    "lsof -nP -iTCP:{port} -sTCP:LISTEN answers in Terminal."
)
# A name the Mac app must resolve to learn whether it means loopback; a dead resolver costs this.
_RESOLVE_SECONDS = 2.0
MAX_MODELS_LISTED = 500

OUTCOME_ANSWERED = "answered"
OUTCOME_EMPTY = "empty"
OUTCOME_BUDGET_EXHAUSTED_THINKING = "budget_exhausted_thinking"
# Anthropic declined the request, by its safety classifiers or the model itself: HTTP 200 with
# ``stop_reason: "refusal"`` (#1145).
OUTCOME_REFUSED = "refused"
# Anthropic stopped because the request and the reply together filled the model's context
# window: HTTP 200 with ``stop_reason: "model_context_window_exceeded"``. Not the caller's
# ``max_tokens``, which reads ``length`` (Kyle, 2026-12-15).
OUTCOME_CONTEXT_WINDOW_EXCEEDED = "context_window_exceeded"
# Anthropic's stop reasons that end a reply without an answer, each its own outcome. None of
# the text written before the stop is kept (``parse_response``).
_STOPS_WITHOUT_ANSWER = {
    "refusal": OUTCOME_REFUSED,
    "model_context_window_exceeded": OUTCOME_CONTEXT_WINDOW_EXCEEDED,
}

# The reply asks for tools instead of answering (``complete_with_tools`` only).
OUTCOME_TOOL_CALLS = "tool_calls"
# The stops that end a tool-calling reply without an answer, read from ``finish_reason`` on the
# OpenAI chat wire: Anthropic's two words, for a gateway that passes them through, and OpenAI's
# own ``content_filter``. ``complete()`` does not read them on that wire.
_TOOL_STOPS_WITHOUT_ANSWER = {**_STOPS_WITHOUT_ANSWER, "content_filter": OUTCOME_REFUSED}
UNSUPPORTED_WIRE = "unsupported_wire"
TOOLS_NEED_OPENAI_CHAT = (
    "Nothing was sent: the agent's tool calls run only on an OpenAI-compatible endpoint. "
    "The Anthropic card is off for the agent until it has been measured."
)

# Room for thinking on Anthropic's wire, added to the caller's answer budget (#1145).
# Thinking counts against ``max_tokens`` and runs unasked on most current models. With
# only a feature's answer budget, a reply can stop at the cap before its first word.
# Added, not shared, so a feature's budget still means room for its answer. The largest
# request (the test box's 4096) comes to 16,096: Anthropic's guidance is to stream above
# about 16,000 output tokens, and this module does not stream.
ANTHROPIC_THINKING_TOKENS = 12_000
# Anthropic's effort availability table (2026-12-16, #1159; the 5.6 models 2026-12-23, #1204).
# A card can also hold a typed model ID. Do not infer support from the family or send new fields to
# unknown endpoints. In particular Haiku 4.5 rejects effort under both of its IDs.
_ANTHROPIC_EFFORT_MODELS = frozenset(
    {
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-fable-5",
        "claude-mythos-5-2",
        "claude-mythos-5-1",
        "claude-mythos-5",
        "claude-mythos-preview",
        "claude-opus-5-6",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-opus-4-8",
        "claude-opus-4-7",
        "claude-opus-4-6",
        "claude-opus-4-5",
        "claude-opus-4-5-20251101",
        "claude-sonnet-5-6",
        "claude-sonnet-5-5",
        "claude-sonnet-5",
        "claude-sonnet-4-6",
        "claude-haiku-5-5",
    }
)
# Low is the least effort available. It does not disable thinking.
_ANTHROPIC_EFFORT = {"none": "low", "minimal": "low", "low": "low", "medium": "medium", "high": "high"}
# What a refusal's category may look like when kept: a bare token such as ``cyber``.
_REFUSAL_CATEGORY = re.compile(r"[a-z][a-z_]{0,39}")


@dataclass(frozen=True)
class CompletionRequest:
    base_url: str
    model: str
    prompt: str
    serial: bool = False
    background: bool = False
    minimum_interval: float = 0
    api_key: str | None = field(default=None, repr=False)
    # The card's value. Each wire translates it only when explicitly set.
    reasoning_effort: str | None = None
    max_tokens: int = 1024
    temperature: float = 0.7
    # The `Host` to present when the reach says so (``app.ai.providers.presented_host``).
    host_header: str | None = None
    # Our static instructions, never a fleet value: a system message, or Anthropic's top-level field.
    system: str | None = None
    # Local-only slots pin a previously checked address, preserving Host and TLS identity.
    connect_ip: str | None = None
    record_usage: Callable[[str, CompletionResult | None, int], Awaitable[None]] | None = field(
        default=None, repr=False, compare=False
    )
    request_deadline: asyncio.Timeout | None = field(default=None, repr=False, compare=False)
    # A test using the stored key returns provider text verbatim to a browser.
    guard_key_echo: bool = False


@dataclass(frozen=True)
class CompletionResult:
    outcome: str
    content: str
    reasoning: str | None
    model: str | None
    finish_reason: str | None
    completion_tokens: int | None
    input_tokens: int | None = None
    cached_tokens: int | None = None
    provider_ms: int | None = None
    activity: Any = field(default=None, repr=False, compare=False)
    # For ``refused`` only: the category Anthropic names (``cyber``, ``bio`` and so on), when it
    # names one. Never its explanation, which is upstream text.
    refusal_category: str | None = None


@dataclass(frozen=True)
class ToolCall:
    """One tool call as a reply wrote it. ``arguments`` is whatever the reply carried (JSON text
    from a conforming server): never parsed, trimmed or repaired here."""

    id: str
    name: str
    arguments: Any


@dataclass(frozen=True)
class ChatTurn:
    role: str  # "user" | "assistant" | "tool"
    content: str = ""
    # An assistant turn: the calls that reply made, sent back as they came.
    tool_calls: tuple[ToolCall, ...] = ()
    # A tool turn: the id of the call this result answers.
    tool_call_id: str | None = None


@dataclass(frozen=True)
class ToolsRequest:
    """A conversation and the tools offered with it. The fields after ``system`` have
    ``CompletionRequest``'s names, meanings and defaults."""

    base_url: str
    model: str
    messages: tuple[ChatTurn, ...]
    # The wire's ``tools`` entries, ``{"type": "function", "function": {...}}``, sent as given.
    tools: tuple[dict[str, Any], ...]
    # Our static instructions, never a fleet value: the first message.
    system: str | None = None
    serial: bool = False
    background: bool = False
    minimum_interval: float = 0
    api_key: str | None = field(default=None, repr=False)
    reasoning_effort: str | None = None
    max_tokens: int = 1024
    temperature: float = 0.7
    host_header: str | None = None
    connect_ip: str | None = None
    record_usage: Callable[[str, CompletionResult | None, int], Awaitable[None]] | None = field(
        default=None, repr=False, compare=False
    )
    request_deadline: asyncio.Timeout | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class ToolsResult(CompletionResult):
    # In the reply's order. Run them only when ``outcome`` is ``tool_calls``.
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str | None


class AdapterError(Exception):
    """The call did not produce a usable answer, and which way it failed.

    ``kind`` is one of ``unreachable`` | ``timeout`` | ``http_status`` | ``malformed`` |
    ``too_large`` | ``busy`` | ``listener_unverified`` | ``unsupported_wire``; ``status`` is
    set for ``http_status``. ``busy`` sent nothing and waited for nothing: the calling account
    already had a call in progress (``MAX_CALLS_PER_ACCOUNT``). ``listener_unverified``
    sent nothing either: in the Mac app, no program of this macOS account was found
    listening at the loopback address (``_proven_listener``). ``unsupported_wire`` sent
    nothing and metered nothing: ``complete_with_tools`` was asked for a wire other than the
    OpenAI chat wire. The message is safe to show verbatim.
    """

    def __init__(self, kind: str, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status


# --- request shapes ---------------------------------------------------------------------------


def _joined_base(base_url: str, path: str) -> str:
    return base_url.rstrip("/") + path


def _headers(wire: Wire, api_key: str | None, host_header: str | None = None) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if host_header:
        headers["Host"] = host_header
    if wire is Wire.anthropic_messages:
        headers["anthropic-version"] = ANTHROPIC_VERSION
        if api_key:
            headers["x-api-key"] = api_key
    elif api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def thinking_tokens(wire: Wire) -> int:
    """Extra output space to count in both the input check and the outgoing request."""
    return ANTHROPIC_THINKING_TOKENS if wire is Wire.anthropic_messages else 0


def build_request(wire: Wire, req: CompletionRequest) -> tuple[str, dict[str, str], dict[str, Any]]:
    """The URL, headers and JSON body of a completion. Pure, and the one place either
    request shape is written down."""
    headers = {"Content-Type": "application/json", **_headers(wire, req.api_key, req.host_header)}
    user = {"role": "user", "content": req.prompt}
    if wire is Wire.openai_chat:
        body: dict[str, Any] = {
            "model": req.model,
            "messages": [{"role": "system", "content": req.system}, user] if req.system else [user],
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
            # Said out loud: Apple's `fm serve` streams unless told not to (measured
            # 2026-09-05), and the OpenAI spec's default is only a default.
            "stream": False,
        }
        if req.reasoning_effort:
            body["reasoning_effort"] = req.reasoning_effort
        return _joined_base(req.base_url, "/chat/completions"), headers, body

    if wire is Wire.anthropic_messages:
        # No temperature, top_p or top_k (module docstring). A model that still accepts
        # one, such as Haiku 4.5, now samples at its default rather than the caller's 0.
        body = {
            "model": req.model,
            "max_tokens": req.max_tokens + thinking_tokens(wire),
            "messages": [user],
        }
        if req.reasoning_effort and req.model in _ANTHROPIC_EFFORT_MODELS:
            effort = _ANTHROPIC_EFFORT.get(req.reasoning_effort)
            if effort:
                body["output_config"] = {"effort": effort}
        if req.system:
            # The Messages API has no system role; the instructions are a field of their own.
            body["system"] = req.system
        return _joined_base(req.base_url, "/v1/messages"), headers, body

    raise ValueError(f"unknown wire {wire!r}")


def build_tools_request(req: ToolsRequest) -> tuple[str, dict[str, str], dict[str, Any]]:
    """The URL, headers and JSON body of a tool-calling completion on the OpenAI chat wire. Pure.

    Each turn becomes the wire's message. Each tool definition is placed as the caller passed
    it, with nothing added, dropped or reordered, so its compact UTF-8 JSON is found whole in
    the bytes that leave. A turn the wire has no message for is the caller's mistake and a
    ``ValueError`` before anything is sent."""
    messages: list[dict[str, Any]] = [{"role": "system", "content": req.system}] if req.system else []
    for turn in req.messages:
        if turn.role == "tool" and turn.tool_call_id:
            messages.append({"role": "tool", "tool_call_id": turn.tool_call_id, "content": turn.content})
        elif turn.role in ("user", "assistant"):
            message: dict[str, Any] = {"role": turn.role, "content": turn.content}
            if turn.role == "assistant" and turn.tool_calls:
                message["tool_calls"] = [
                    {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}
                    for call in turn.tool_calls
                ]
            messages.append(message)
        else:
            raise ValueError(f"no chat message for a {turn.role!r} turn with tool_call_id {turn.tool_call_id!r}")
    body: dict[str, Any] = {
        "model": req.model,
        "messages": messages,
        "temperature": req.temperature,
        "max_tokens": req.max_tokens,
        "stream": False,
    }
    if req.tools:
        body["tools"] = list(req.tools)
    if req.reasoning_effort:
        body["reasoning_effort"] = req.reasoning_effort
    headers = {"Content-Type": "application/json", **_headers(Wire.openai_chat, req.api_key, req.host_header)}
    return _joined_base(req.base_url, "/chat/completions"), headers, body


def build_models_request(
    wire: Wire, base_url: str, api_key: str | None, host_header: str | None = None
) -> tuple[str, dict[str, str]]:
    """The URL and headers of a model listing. OpenAI-style servers list at
    ``{base}/models``; Anthropic pages at ``{base}/v1/models`` and takes ``limit``."""
    if wire is Wire.openai_chat:
        return _joined_base(base_url, "/models"), _headers(wire, api_key, host_header)
    if wire is Wire.anthropic_messages:
        return _joined_base(base_url, f"/v1/models?limit={MAX_MODELS_LISTED}"), _headers(wire, api_key, host_header)
    raise ValueError(f"unknown wire {wire!r}")


# --- reply parsing ----------------------------------------------------------------------------


def _block_text(blocks: list, kind: str, separator: str) -> str:
    parts = [block.get(kind) for block in blocks if isinstance(block, dict) and block.get("type") == kind]
    if any(not isinstance(value, str) for value in parts):
        raise AdapterError("malformed", f"the reply contained a non-string {kind} part")
    return separator.join(parts)


def _text_of(content: Any) -> str:
    """OpenAI ``content`` is a string, null, or a list of parts; only the text parts
    are an answer."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return _block_text(content, "text", "")
    raise AdapterError("malformed", "the reply's content was neither text nor a list of parts")


def _outcome(content: str, reasoning: str | None, finish_reason: str | None, *, thought: bool = False) -> str:
    """``thought`` says the reply held thinking whose text was not returned (Anthropic omits it by default)."""
    if content.strip():
        return OUTCOME_ANSWERED
    if (reasoning or thought) and finish_reason == "length":
        return OUTCOME_BUDGET_EXHAUSTED_THINKING
    return OUTCOME_EMPTY


def _refusal_category(details: Any) -> str | None:
    """``stop_details.category`` as a bare token, or None. Anthropic may send no details at
    all, so the stop reason decides a refusal and this only names it."""
    category = details.get("category") if isinstance(details, dict) else None
    return category if isinstance(category, str) and _REFUSAL_CATEGORY.fullmatch(category) else None


def measurement(value):
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


def provider_time(payload):
    duration = measurement(payload.get("total_duration"))
    return duration // 1_000_000 if duration is not None else None


def parse_response(wire: Wire, payload: Any) -> CompletionResult:
    """A 2xx JSON body into the normalised result, or ``AdapterError('malformed')``
    naming what was missing. Pure."""
    if not isinstance(payload, dict):
        raise AdapterError("malformed", "the reply was JSON but not an object")

    if wire is Wire.openai_chat:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AdapterError("malformed", "the reply carried no choices")
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message")
        if not isinstance(message, dict):
            raise AdapterError("malformed", "the reply's first choice carried no message")
        content = _text_of(message.get("content"))
        reasoning = message.get("reasoning") or message.get("reasoning_content") or None
        if reasoning is not None and not isinstance(reasoning, str):
            reasoning = None
        finish_reason = first.get("finish_reason")
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        details = usage.get("prompt_tokens_details")
        details = details if isinstance(details, dict) else {}
        tokens = usage.get("completion_tokens")
        return CompletionResult(
            outcome=_outcome(content, reasoning, finish_reason),
            content=content,
            reasoning=reasoning,
            model=payload.get("model") if isinstance(payload.get("model"), str) else None,
            finish_reason=finish_reason if isinstance(finish_reason, str) else None,
            completion_tokens=measurement(tokens),
            input_tokens=measurement(usage.get("prompt_tokens")),
            cached_tokens=measurement(details.get("cached_tokens")),
            provider_ms=provider_time(payload),
        )

    if wire is Wire.anthropic_messages:
        blocks = payload.get("content")
        if not isinstance(blocks, list):
            raise AdapterError("malformed", "the reply carried no content blocks")
        content = _text_of(blocks)
        thinking = _block_text(blocks, "thinking", "\n")
        # The current models omit thinking text by default: the block arrives with an empty
        # string and a signature. That it is there, not what it says, is what shows the
        # budget went to thinking.
        thought = any(isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking") for b in blocks)
        stop_reason = payload.get("stop_reason")
        if stop_reason is not None and not isinstance(stop_reason, str):
            raise AdapterError("malformed", "the reply contained a non-string stop reason")
        # Anthropic's vocabulary into OpenAI's, so the outcome rule above is the same
        # rule for both wires.
        finish_reason = {"max_tokens": "length", "end_turn": "stop", "stop_sequence": "stop"}.get(stop_reason, stop_reason)
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        tokens = usage.get("output_tokens")
        reasoning = thinking or None
        if stop_reason in _STOPS_WITHOUT_ANSWER:
            # Declined, or stopped at the context window, before writing or partway through.
            # Partial text is not an answer, and a caller that reads content without checking
            # the outcome must find none.
            return CompletionResult(
                outcome=_STOPS_WITHOUT_ANSWER[stop_reason],
                content="",
                reasoning=None,
                model=payload.get("model") if isinstance(payload.get("model"), str) else None,
                finish_reason=finish_reason,
                completion_tokens=measurement(tokens),
                input_tokens=measurement(usage.get("input_tokens")),
                cached_tokens=measurement(usage.get("cache_read_input_tokens")),
                provider_ms=provider_time(payload),
                refusal_category=_refusal_category(payload.get("stop_details")) if stop_reason == "refusal" else None,
            )
        return CompletionResult(
            outcome=_outcome(content, reasoning, finish_reason, thought=thought),
            content=content,
            reasoning=reasoning,
            model=payload.get("model") if isinstance(payload.get("model"), str) else None,
            finish_reason=finish_reason,
            completion_tokens=measurement(tokens),
            input_tokens=measurement(usage.get("input_tokens")),
            cached_tokens=measurement(usage.get("cache_read_input_tokens")),
            provider_ms=provider_time(payload),
        )

    raise ValueError(f"unknown wire {wire!r}")


def _tool_calls(raw: Any) -> tuple[ToolCall, ...]:
    """The reply's tool calls in its own order, or ``AdapterError('malformed')`` naming the
    position and what was missing, and none of the text. ``arguments`` is not looked at."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise AdapterError("malformed", "the reply's tool_calls was not a list. Check the endpoint's API format.")
    calls = []
    for position, item in enumerate(raw, start=1):
        function = item.get("function") if isinstance(item, dict) else None
        if not isinstance(function, dict):
            missing = "function"
        elif not isinstance(item.get("id"), str) or not item["id"]:
            missing = "id"
        elif not isinstance(function.get("name"), str) or not function["name"]:
            missing = "name"
        else:
            calls.append(ToolCall(id=item["id"], name=function["name"], arguments=function.get("arguments")))
            continue
        raise AdapterError(
            "malformed",
            f"tool call {position} of {len(raw)} in the reply carried no {missing}. "
            "Check that the endpoint and the model support tool calling in the OpenAI chat format.",
        )
    return tuple(calls)


def parse_tools_response(payload: Any) -> ToolsResult:
    """A 2xx JSON body from the OpenAI chat wire into a tool-calling result. Pure.

    Everything but the outcome and the calls is ``parse_response``'s reading. The first rule
    that matches decides the outcome: a refusal or a context-window stop keeps the counts and
    none of the text or calls; a reply cut off at ``max_tokens`` keeps today's outcome and
    whatever it had written, never ``tool_calls``, because its last call may stop inside its
    arguments; a reply with one or more calls is ``tool_calls``, text beside them kept; any
    other reply keeps today's outcome."""
    base = parse_response(Wire.openai_chat, payload)
    stop = base.finish_reason
    if stop in _TOOL_STOPS_WITHOUT_ANSWER:
        return ToolsResult(**{**vars(base), "outcome": _TOOL_STOPS_WITHOUT_ANSWER[stop], "content": "", "reasoning": None})
    calls = _tool_calls(payload["choices"][0]["message"].get("tool_calls"))
    outcome = OUTCOME_TOOL_CALLS if calls and stop != "length" else base.outcome
    return ToolsResult(**{**vars(base), "outcome": outcome, "tool_calls": calls})


def parse_models_response(wire: Wire, payload: Any) -> list[ModelInfo]:
    """``{"data": [{"id": ...}]}`` on both wires (Anthropic adds ``display_name``) into
    a bounded, de-duplicated, sorted list. Pure."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise AdapterError("malformed", "the reply carried no model list")
    seen: dict[str, ModelInfo] = {}
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id")
        if not isinstance(model_id, str) or not model_id.strip() or len(model_id) > MAX_MODEL_ID_CHARS:
            continue
        label = item.get("display_name") if wire is Wire.anthropic_messages else None
        seen.setdefault(model_id, ModelInfo(id=model_id, label=label if isinstance(label, str) else None))
        if len(seen) >= MAX_MODELS_LISTED:
            break
    return sorted(seen.values(), key=lambda m: m.id)


# --- the wire, one door -----------------------------------------------------------------------


@dataclass(frozen=True)
class _Reply:
    status: int
    content_type: str
    body: bytes


class _WireSlots(asyncio.Semaphore):
    """Give waiting interactive calls first refusal on the next available slot."""

    def __init__(self):
        super().__init__(MAX_CONCURRENT_CALLS)
        self.interactive_waiters = 0
        self.quiet = asyncio.Event()
        self.quiet.set()

    async def __aenter__(self):
        # Count only interactive callers. Both paths still use the same
        # semaphore acquisition point, including for queued metadata reads.
        self.interactive_waiters += 1
        self.quiet.clear()
        try:
            return await super().__aenter__()
        finally:
            self.interactive_waiters -= 1
            if not self.interactive_waiters:
                self.quiet.set()

    @asynccontextmanager
    async def background(self):
        while True:
            await self.quiet.wait()
            await self.acquire()
            # An interactive caller may have queued behind us on the semaphore.
            # Hand the slot back before starting the exchange in that case.
            if self.quiet.is_set():
                break
            self.release()
        try:
            yield
        finally:
            self.release()


# Per event loop rather than per module: a semaphore binds to the loop that first
# waits on it, and the test lanes run more than one loop per process.
_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _WireSlots] = weakref.WeakKeyDictionary()


def _wire_slots() -> _WireSlots:
    loop = asyncio.get_running_loop()
    slots = _slots.get(loop)
    if slots is None:
        slots = _slots[loop] = _WireSlots()
    return slots


# Calls in progress per account, per event loop for the same reason as the slots.
_turns: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Counter[str]] = weakref.WeakKeyDictionary()
# Set while this task's call is counted, so the exchange a completion makes inside its own
# turn is not refused as the account's second call.
_turn_taken: ContextVar[bool] = ContextVar("model_turn_taken", default=False)


@asynccontextmanager
async def _account_turn(*, background: bool = False):
    """The calling account's turn at the model, or ``AdapterError('busy')`` before any wait.

    The account is the authenticated caller (``app.core.context``): a browser session and the
    account's API tokens share one count. Work with no account (the scheduler, the inventory
    summary worker), background completions and their background input-limit reads are
    not counted. The two slots still bound them."""
    if _turn_taken.get():
        yield
        return
    account = None if background else get_actor().account_id
    turns = _turns.setdefault(asyncio.get_running_loop(), Counter())
    if account is not None:
        if turns[account] >= MAX_CALLS_PER_ACCOUNT:
            raise AdapterError("busy", ACCOUNT_BUSY)
        turns[account] += 1
    taken = _turn_taken.set(True)
    try:
        yield
    finally:
        _turn_taken.reset(taken)
        if account is not None:
            turns[account] -= 1
            if turns[account] <= 0:
                del turns[account]


PreparedBody = Callable[[], Awaitable[dict[str, Any]]]


async def _loopback_addresses(host: str, port: int) -> list[str]:
    """The loopback addresses a connection to ``host`` may reach, in the resolver's order:
    the literal itself, or what a name such as ``localhost`` resolves to. An unresolvable
    name has none here, and its dial fails the same way, as ``unreachable``."""
    try:
        candidates = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            async with asyncio.timeout(_RESOLVE_SECONDS):
                # Bytes, as the request's own lookup sends them: Python refuses some of these as a `str`.
                infos = await asyncio.get_running_loop().getaddrinfo(host.encode("ascii"), port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError, TimeoutError):
            return []
        candidates = []
        for info in infos:
            with suppress(ValueError):
                candidates.append(ipaddress.ip_address(info[4][0]))
    plain = (getattr(address, "ipv4_mapped", None) or address for address in candidates)
    return list(dict.fromkeys(str(address) for address in plain if address.is_loopback))


async def _proven_listener(url: str, connect_ip: str | None) -> str | None:
    """The address to dial: in the Mac app, for a loopback destination, one a program of this
    macOS account is listening at, or ``AdapterError('listener_unverified')`` before anything
    is sent. Every other destination, and every call in a container, keeps ``connect_ip``.

    The proved address is pinned (``connect_ip``), so a name with more than one loopback
    answer (``localhost`` is ``::1`` and ``127.0.0.1``) cannot connect to the one another
    account holds, and no proxy from the environment stands between. What remains is the
    moment between lsof's answer and the connection, at most ``LISTENER_CACHE_SECONDS`` plus
    building the request: a server of this account that quits inside it can be replaced."""
    if not host_detect.is_native_mac_app():
        return connect_ip
    target = httpx.URL(url)
    port = target.port or (443 if target.scheme == "https" else 80)
    addresses = await _loopback_addresses(connect_ip or dialled_host(url) or target.host, port)
    if not addresses:
        return connect_ip
    unchecked = False
    for address in addresses:
        owned = await host_detect.listening_in_this_account(address, port)
        if owned:
            return address
        unchecked = unchecked or owned is None
    # Named as the card names it (``localhost``), so the operator recognises their Base URL.
    shown = target.host
    where = f"[{shown}]:{port}" if ":" in shown else f"{shown}:{port}"
    words = LISTENER_UNCHECKED if unchecked else LISTENER_NOT_THIS_ACCOUNT
    logger.warning(
        "ai wire: nothing sent to %s: no program of this macOS user account was proved listening there "
        "(lsof %s); start fm serve or the model server in this account, another account may hold the port",
        where,
        "did not answer" if unchecked else "found none",
    )
    raise AdapterError(LISTENER_UNVERIFIED, words.format(where=where, port=port))


_APPLE_HELPER = Path(__file__).resolve().parents[3] / "LoonInspect-AppleFM"
_APPLE_OPERATIONS = {
    ("GET", BUILTIN_APPLE + "/models"): "models",
    ("GET", BUILTIN_APPLE + "/context"): "context",
    ("POST", BUILTIN_APPLE + "/chat/completions"): "generate",
}


async def _framework(operation: str, body: dict | None) -> _Reply:
    """Run the signed app helper under the same deadline and slots as a network call."""
    if not host_detect.is_native_mac_app():
        raise AdapterError("unreachable", "Built-in Apple Foundation Models requires the Mac app. Select fm serve instead.")
    data = json.dumps(body, ensure_ascii=False).encode() if body else b""
    if len(data) > 1_048_576:
        raise AdapterError("too_large", "The on-device request exceeded 1 MiB. Ask about fewer records.")
    try:
        process = await asyncio.create_subprocess_exec(
            str(_APPLE_HELPER),
            operation,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={},
        )
        try:
            answer, _ = await process.communicate(data)
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
    except OSError as exc:
        raise AdapterError("unreachable", "The Apple helper could not start. Reinstall the Mac app or select fm serve.") from exc
    if process.returncode == 2:
        raise AdapterError(
            "unreachable", "The on-device model is unavailable. Check macOS and Apple Intelligence in System Settings."
        )
    if process.returncode == 5:
        raise AdapterError("malformed", "The built-in model did not report token usage. Update the Mac app or choose fm serve.")
    if process.returncode:
        raise AdapterError(
            "unreachable", "Apple Foundation Models could not finish. Check Apple Intelligence and try a shorter prompt."
        )
    if len(answer) > MAX_RESPONSE_BYTES:
        raise AdapterError("too_large", "The on-device reply was too large. Ask for a shorter answer.")
    return _Reply(200, "application/json", answer)


async def framework_window() -> bool | None:
    """Read capacity without generation. An older SDK needs a separate measured request."""
    reply = await _request("GET", BUILTIN_APPLE + "/context", headers={}, transport=None, timeout_seconds=DEFAULT_TIMEOUT_SECONDS)
    result = _json_or_raise(reply)
    if isinstance(result, dict) and result.get("requiresProbe") is True:
        return None
    if not isinstance(result, dict) or type(result.get("sufficient")) is not bool:
        raise AdapterError("malformed", "The Mac app could not verify the model window. Check requirements again.")
    return result["sufficient"]


async def _request(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None,
    timeout_seconds: float,
    background_slot_deadline: float | None = None,
    background: bool = False,
    connect_ip: str | None = None,
    admit_metadata: Callable[[], Awaitable[None]] | None = None,
    on_dispatch: Callable[[], None] | None = None,
    prepare_body: PreparedBody | None = None,
    before_send: Callable[[], Awaitable[None]] | None = None,
    read_timeout_seconds: float | None = None,
) -> _Reply:
    """One exchange with a caller-chosen server, bounded four ways (module docstring)."""
    # Only the wait for the server's next bytes moves. Writing and the pool keep the default.
    read = _READ_TIMEOUT_SECONDS if read_timeout_seconds is None else read_timeout_seconds
    limits = httpx.Timeout(_READ_TIMEOUT_SECONDS, connect=_CONNECT_TIMEOUT_SECONDS, read=read)
    loop = asyncio.get_running_loop()
    waiting = background_slot_deadline is not None
    try:
        async with asyncio.timeout_at(background_slot_deadline if waiting else loop.time() + timeout_seconds) as deadline:
            low_priority = waiting or background
            slots = _wire_slots()
            async with _account_turn(background=waiting), slots.background() if low_priority else slots:
                if waiting:
                    waiting = False
                    deadline.reschedule(loop.time() + timeout_seconds)
                # Asked holding the slot, so the answer is as fresh as it can be when the request
                # leaves; before the body is built, so a refusal has built and sent nothing.
                if operation := _APPLE_OPERATIONS.get((method, url)):
                    if prepare_body is not None:
                        json_body = await prepare_body()
                    if before_send is not None:
                        await before_send()
                    if on_dispatch:
                        on_dispatch()
                    if admit_metadata is not None:
                        await admit_metadata()
                    return await _framework(operation, json_body)
                connect_ip = await _proven_listener(url, connect_ip)
                extensions = {}
                if connect_ip is not None:
                    original = httpx.URL(url)
                    headers = {"Host": original.netloc.decode(), **headers}
                    extensions["sni_hostname"] = original.host
                    url = str(original.copy_with(host=connect_ip))
                async with httpx.AsyncClient(
                    timeout=limits, transport=transport, follow_redirects=False, trust_env=connect_ip is None
                ) as client:
                    if prepare_body is not None:
                        json_body = await prepare_body()
                    if before_send is not None:
                        await before_send()
                    if on_dispatch:
                        on_dispatch()
                    if admit_metadata is not None:
                        await admit_metadata()
                    async with client.stream(method, url, headers=headers, json=json_body, extensions=extensions) as response:
                        chunks: list[bytes] = []
                        size = 0
                        async for chunk in response.aiter_bytes():
                            size += len(chunk)
                            if size > MAX_RESPONSE_BYTES:
                                raise AdapterError(
                                    "too_large",
                                    f"the reply exceeded {MAX_RESPONSE_BYTES // 1024} KiB and was cut off",
                                )
                            chunks.append(chunk)
                        return _Reply(
                            status=response.status_code,
                            content_type=response.headers.get("content-type", ""),
                            body=b"".join(chunks),
                        )
    except TimeoutError as exc:
        if waiting:
            raise AdapterError("timeout", "no AI request slot became available in time") from exc
        raise AdapterError("timeout", f"no complete reply within {timeout_seconds:g} s") from exc
    except (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
        raise AdapterError("timeout", f"the endpoint stalled ({type(exc).__name__})") from exc
    except httpx.HTTPError as exc:
        raise AdapterError("unreachable", transport_failure(exc)) from exc


def _json_or_raise(reply: _Reply, wire: Wire = Wire.openai_chat, words: Callable[[Wire, int], str] = ai_status_message) -> Any:
    if reply.status < 200 or reply.status >= 300:
        # A viewer may read this error, but may not read the administrator's saved key.
        raise AdapterError("http_status", words(wire, reply.status), status=reply.status)
    try:
        return json.loads(reply.body)
    except (ValueError, RecursionError) as exc:
        raise AdapterError(
            "malformed",
            f"HTTP {reply.status} but the body was not JSON ({len(reply.body)} bytes). Check the endpoint's API format.",
        ) from exc


class _SerialLane:
    def __init__(self):
        self.condition = asyncio.Condition()
        self.busy = False
        self.interactive_waiters = 0
        self.last_finished = 0.0

    async def acquire(self, req):
        loop = asyncio.get_running_loop()
        async with self.condition:
            if not req.background:
                self.interactive_waiters += 1
            try:
                while True:
                    pause = max(0, self.last_finished + req.minimum_interval - loop.time())
                    if not self.busy and (not req.background or not self.interactive_waiters) and pause == 0:
                        self.busy = True
                        return
                    # Waiting for a background pause does not occupy the lane. An
                    # interactive call may overtake it, but never interrupts an active call.
                    delay = pause if pause and not self.busy else None
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self.condition.wait(), timeout=delay)
            finally:
                if not req.background:
                    self.interactive_waiters -= 1
                self.condition.notify_all()

    async def release(self):
        async with self.condition:
            self.busy = False
            self.last_finished = asyncio.get_running_loop().time()
            self.condition.notify_all()


_serial_slots: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


async def _serial_complete(req, exchange):
    loop = asyncio.get_running_loop()
    lane = _serial_slots.setdefault(loop, _SerialLane())
    await lane.acquire(req)
    try:
        return await exchange()
    finally:
        await lane.release()


async def complete(
    wire: Wire,
    req: CompletionRequest,
    *,
    transport=None,
    timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
    prepare_body: PreparedBody | None = None,
    before_send: Callable[[], Awaitable[None]] | None = None,
) -> CompletionResult:
    """Share one Apple FM lane; the inference deadline includes local lane and wire-slot waits.

    The calling account's turn is taken first, before anything is metered: a ``busy`` refusal
    waited for nothing and sent nothing, so AI Activity has no attempt for it.
    before_send can refuse after the serial and wire waits and before dispatch."""
    async with _account_turn(background=req.background):
        return await _metered(
            wire, req, transport=transport, timeout_seconds=timeout_seconds, prepare_body=prepare_body, before_send=before_send
        )


async def _metered(
    wire: Wire,
    req: CompletionRequest | ToolsRequest,
    *,
    transport,
    timeout_seconds: float,
    prepare_body: PreparedBody | None,
    before_send: Callable[[], Awaitable[None]] | None = None,
    unmetered: Callable[[float, Callable[[], None] | None], Awaitable[CompletionResult]] | None = None,
) -> CompletionResult:
    """Meter one attempt. ``unmetered`` is the exchange to run in place of ``complete()``'s own;
    it is given the bounded timeout and the meter's dispatch hook."""
    started = time.monotonic()
    deadline = req.request_deadline
    if deadline is not None and (end := deadline.when()) is not None:
        timeout_seconds = max(0, min(timeout_seconds, end - asyncio.get_running_loop().time()))
    result = None
    outcome = "interrupted"
    status = None
    meter = req.record_usage

    async def exchange():
        if unmetered is not None:
            return await unmetered(timeout_seconds, getattr(meter, "dispatch", None))
        return await _complete_unmetered(
            wire,
            req,
            transport=transport,
            timeout_seconds=timeout_seconds,
            on_dispatch=getattr(meter, "dispatch", None),
            prepare_body=prepare_body,
            before_send=before_send,
        )

    try:
        if hasattr(meter, "start"):
            await meter.start(timeout_seconds)
        async with asyncio.timeout(timeout_seconds):
            result = await _serial_complete(req, exchange) if req.serial else await exchange()
            outcome = result.outcome
            result = replace(result, activity=meter)
            return result
    except asyncio.CancelledError:
        if deadline is not None and deadline.expired():
            outcome = "timeout"
        raise
    except TimeoutError as exc:
        outcome = "timeout"
        raise AdapterError("timeout", f"no complete reply within {timeout_seconds:g} s") from exc
    except AdapterError as exc:
        outcome = exc.kind
        status = exc.status
        raise
    finally:
        # Finish metering outside the request deadline and serial lane. A slow database
        # write must not turn a completed inference into a retry or block the next caller.
        if hasattr(meter, "finish_attempt"):
            await meter.finish_attempt(outcome, result, status=status)
        elif meter:
            await meter(outcome, result, int((time.monotonic() - started) * 1000))


async def _complete_unmetered(
    wire: Wire,
    req: CompletionRequest,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    on_dispatch: Callable[[], None] | None = None,
    prepare_body: PreparedBody | None = None,
    before_send: Callable[[], Awaitable[None]] | None = None,
) -> CompletionResult:
    """One prompt, one reply, one of five failures. ``transport`` exists so a test can
    stand in for the server, the way ``app.core.sharing.post_exchange`` allows."""
    url, headers, body = build_request(wire, req)
    reply = await _request(
        "POST",
        url,
        headers=headers,
        json_body=body,
        transport=transport,
        timeout_seconds=timeout_seconds,
        connect_ip=req.connect_ip,
        background=req.background,
        on_dispatch=on_dispatch,
        prepare_body=prepare_body,
        before_send=before_send,
    )
    if prepare_body is not None and req.request_deadline is not None:
        # Transport has finished. Status checks, parsing and Activity use the actual wire outcome.
        req.request_deadline.reschedule(None)
    logger.info("ai wire: %s POST %s -> %s", wire.value, httpx.URL(url).host, reply.status)
    result = parse_response(wire, _json_or_raise(reply, wire))
    # Refuse before Activity can record the provider's model field or the log can name its refusal category.
    if (
        req.guard_key_echo
        and req.api_key
        and any(
            req.api_key in (value or "")
            for value in (result.model, result.content, result.reasoning, result.finish_reason, result.refusal_category)
        )
    ):
        raise AdapterError("malformed", "The endpoint returned a credential in its reply. Check the service and rotate the key.")
    if result.outcome == OUTCOME_REFUSED:
        # A 200 that answers nothing, so the line names the next check. The category is a
        # bare token; nothing the model wrote reaches the log.
        logger.warning(
            "ai wire: %s declined the request (refusal, category: %s), and nothing it wrote was kept. "
            "Sending it again to the same model is not the fix (docs/troubleshooting.md §54)",
            httpx.URL(url).host,
            result.refusal_category or "none given",
        )
    elif result.outcome == OUTCOME_CONTEXT_WINDOW_EXCEEDED:
        # Also a 200 that answers nothing. The input count shows how much of the window the
        # request took; nothing the model wrote reaches the log.
        logger.warning(
            "ai wire: %s stopped at the model's context window (model_context_window_exceeded; input tokens: %s), "
            "and nothing it wrote was kept. Ask about less at once, or choose a model with a larger window "
            "(docs/troubleshooting.md §54)",
            httpx.URL(url).host,
            result.input_tokens if result.input_tokens is not None else "not reported",
        )
    return result


async def complete_with_tools(
    wire: Wire,
    req: ToolsRequest,
    *,
    transport=None,
    timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
    before_send: Callable[[], Awaitable[None]] | None = None,
    read_timeout_seconds: float | None = None,
) -> ToolsResult:
    """One model call that carries a conversation and tool definitions, on the OpenAI chat wire only.

    Bounded and metered as ``complete()`` is: the account's turn, the serial lane, the wire
    slots, the deadline, and the meter's start, dispatch and finish once for this attempt. On
    any other wire it raises ``AdapterError('unsupported_wire')`` before the turn and the
    meter, so nothing is sent and AI Activity has no attempt.

    **Run the returned tool calls only when the outcome is ``tool_calls``.** A reply cut off at
    ``max_tokens`` keeps the calls it had written, as written, and the last may stop inside its
    arguments. Nothing here parses or repairs arguments.

    ``before_send`` is awaited once the call holds its wire slot and before the body leaves. It
    returns nothing, so it cannot change the request. If it raises, nothing is sent, the error
    reaches the caller as raised (a ``TimeoutError`` as the door's ``timeout``, as from
    ``prepare_body``), and the meter finishes the attempt as ``interrupted`` without a dispatch.
    Unlike ``complete()`` with ``prepare_body``, the caller's ``request_deadline`` stays armed
    when the call returns, so one deadline can bound a run of several calls.

    ``read_timeout_seconds`` is how long the server may send nothing before the call ends as a
    stalled ``timeout``. Left out, it is the door's 60 seconds, as for every other call. A
    caller whose server writes nothing until its whole reply is ready passes the time that
    reply may take. It is read as no more than this call's own wall-clock bound. That bound is
    not ``timeout_seconds`` as given: the meter first cuts it to what is left of
    ``request_deadline`` and hands the result to the exchange below as ``bound``. The wall-clock
    bound, the size cap, the slots and the account's turn are as they were, so the most one call
    can hold a slot is unchanged: ``timeout_seconds``."""
    if wire is not Wire.openai_chat:
        raise AdapterError(UNSUPPORTED_WIRE, TOOLS_NEED_OPENAI_CHAT)
    url, headers, body = build_tools_request(req)

    async def prepare_body() -> dict[str, Any]:
        await before_send()
        return body

    async def unmetered(bound: float, on_dispatch: Callable[[], None] | None) -> ToolsResult:
        reply = await _request(
            "POST",
            url,
            headers=headers,
            json_body=body,
            transport=transport,
            timeout_seconds=bound,
            connect_ip=req.connect_ip,
            background=req.background,
            on_dispatch=on_dispatch,
            prepare_body=prepare_body if before_send is not None else None,
            read_timeout_seconds=None if read_timeout_seconds is None else min(read_timeout_seconds, bound),
        )
        logger.info("ai wire: %s POST %s -> %s", wire.value, httpx.URL(url).host, reply.status)
        result = parse_tools_response(_json_or_raise(reply))
        if result.outcome in (OUTCOME_REFUSED, OUTCOME_CONTEXT_WINDOW_EXCEEDED):
            # A 200 that answers nothing, so the line names the next check. The stop is one of
            # three known words; nothing the model wrote reaches the log.
            logger.warning(
                "ai wire: %s ended a tool-calling reply without an answer (finish_reason %s; input tokens: %s), "
                "and nothing it wrote was kept. For a refusal or a content filter, sending it again to the same "
                "model is not the fix; for a full context window, ask about less at once or choose a model with "
                "a larger window (docs/troubleshooting.md §56)",
                httpx.URL(url).host,
                result.finish_reason,
                result.input_tokens if result.input_tokens is not None else "not reported",
            )
        return result

    async with _account_turn(background=req.background):
        return await _metered(
            wire, req, transport=transport, timeout_seconds=timeout_seconds, prepare_body=None, unmetered=unmetered
        )


async def list_models(
    wire: Wire,
    base_url: str,
    api_key: str | None,
    *,
    host_header: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[ModelInfo]:
    """What the endpoint says it serves. Same door, same bounds, nothing of the fleet on
    the wire — the key is the only thing sent."""
    url, headers = build_models_request(wire, base_url, api_key, host_header)
    reply = await _request("GET", url, headers=headers, transport=transport, timeout_seconds=timeout_seconds)
    logger.info("ai wire: %s GET %s -> %s", wire.value, httpx.URL(url).host, reply.status)
    return parse_models_response(wire, _json_or_raise(reply, wire, ai_listing_message))


def positive_window(value):
    return value if type(value) is int and value > 0 else None


async def pinned_window(wire, base, model, *, key, host, transport, admit_metadata=None, ollama=False, background=False):
    """Only model metadata from this endpoint. Output-token limits say nothing about input capacity."""
    if wire is Wire.anthropic_messages and model in {".", ".."}:
        return None

    # The optional Ollama probe and the models endpoint share one deadline for capacity.
    slot_deadline = asyncio.get_running_loop().time() + BACKGROUND_WINDOW_WAIT_SECONDS if background else None

    async def metadata(url, api_key):
        if slot_deadline is not None and asyncio.get_running_loop().time() >= slot_deadline:
            raise AdapterError("timeout", "no AI request slot became available in time")
        reply = await _request(
            "GET",
            url,
            headers=_headers(wire, api_key, host),
            transport=transport,
            timeout_seconds=WINDOW_TIMEOUT_SECONDS,
            background_slot_deadline=slot_deadline,
            admit_metadata=admit_metadata,
        )
        return _json_or_raise(reply)

    if ollama and base.endswith("/v1"):
        try:
            # Pinned-model credentials belong to the configured base path. An optional
            # probe of its sibling must never forward them to a different route.
            running = await metadata(base.removesuffix("/v1") + "/api/ps", None)
        except AdapterError as exc:
            if exc.kind in {"busy", LISTENER_UNVERIFIED}:
                raise
            running = None
        if isinstance(running, dict) and isinstance(running.get("models"), list):
            # A valid running census is authoritative, including when the model is unloaded.
            for row in running["models"]:
                if isinstance(row, dict) and row.get("name") == model:
                    return positive_window(row.get("context_length"))
            return None

    anthropic = wire is Wire.anthropic_messages
    path = "/v1/models/" + quote(model, safe="") if anthropic else "/models"
    try:
        data = await metadata(_joined_base(base, path), key)
        if isinstance(data, dict):
            rows = [data] if anthropic else data.get("data")
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("id") == model:
                        return positive_window(row.get("max_input_tokens" if anthropic else "max_model_len"))
    except AdapterError as exc:
        # Busy is the caller's own other call, and an unproved listener was never asked: neither
        # is a fact about this endpoint's window.
        if exc.kind in {"timeout", "unreachable", "busy", LISTENER_UNVERIFIED}:
            raise
        return None


async def discover_ollama(
    base_url,
    policy,
    *,
    api_key=None,
    host=None,
    transport=None,
    connect_ip=None,
    preview=False,
    admit_metadata=None,
    before_send=None,
    background=None,
):
    """Ollama control-plane calls share inference's bounded, no-redirect transport and optional DNS pin.

    ``background`` is whether they wait behind people's calls. Unsaid, a call with a ``before_send`` does."""
    low_priority = before_send is not None if background is None else background
    root = base_url.rstrip("/").removesuffix("/v1")
    headers = _headers(Wire.openai_chat, api_key, host)

    async def fetch(path, body=None):
        reply = await _request(
            "POST" if body else "GET",
            root + path,
            headers=headers,
            json_body=body,
            transport=transport,
            timeout_seconds=5,
            connect_ip=connect_ip,
            admit_metadata=admit_metadata,
            before_send=before_send,
            background=low_priority,
        )
        payload = _json_or_raise(reply)
        if not isinstance(payload, dict):
            raise AdapterError("malformed", "Ollama discovery returned an unexpected response.")
        return payload

    async def models(path):
        entries = (await fetch(path)).get("models")
        if not isinstance(entries, list):
            raise AdapterError("malformed", "Ollama did not return its model list.")
        eligible = {}
        skipped = 0
        for entry in entries[:MAX_MODELS_LISTED]:
            if isinstance(entry, dict) and valid_ollama_name(entry.get("name")):
                eligible[entry["name"]] = entry
            else:
                skipped += 1
        if skipped:
            logger.warning(
                "Ollama discovery skipped %d entries with invalid model IDs from %s. "
                "Check model names in Settings > AI (troubleshooting §30).",
                skipped,
                path,
            )
        return eligible

    async def compatible(name):
        try:
            info = await fetch("/api/show", {"model": name, "verbose": False})
        except AdapterError as exc:
            if exc.status == 404:
                return False
            raise
        caps = info.get("capabilities")
        return isinstance(caps, list) and "completion" in caps

    try:
        async with asyncio.timeout(15):
            running = await models("/api/ps")
            installed = await models("/api/tags") if preview else {}
            ordered = dict.fromkeys([*policy.get("preferences", []), *sorted(running)])
            response = {
                "model": None,
                "digest": None,
                "reason": "no_compatible_loaded",
                "loaded": sorted(running),
                "installed": sorted(installed),
            }
            for name in ordered:
                if name in running and await compatible(name):
                    entry = running[name]
                    window = positive_window(entry.get("context_length"))
                    if not preview and window:
                        response["contextTokens"] = window
                    return {**response, "model": name, "digest": entry.get("digest"), "reason": "loaded"}
            fallback = policy.get("fallback")
            if valid_ollama_name(fallback) and fallback not in running and await compatible(fallback):
                return {**response, "model": fallback, "digest": installed.get(fallback, {}).get("digest"), "reason": "fallback"}
            return response
    except TimeoutError as exc:
        raise AdapterError("timeout", "Ollama discovery exceeded its time limit.") from exc


# Ollama names its runner on every loaded and installed model. Only this one grows with use:
# it keeps each prompt it has answered as reusable history and offers no setting to bound it
# (measured 2026-12-03 on Ollama 0.40.19: 17 GiB idle to 36 GiB after 47 summary-sized prompts).
OLLAMA_GROWING_RUNNER = "mlx"
# The bytes a model's growth is measured from, per endpoint and digest: its installed size,
# lowered to the least it has held just after answering. A model can load well under its
# installed size (measured 2026-12-04 on Ollama 0.40.21: 33.4 GiB installed, 22.8 GiB loaded),
# and measured from the installed size it would grow that much further before the limit saw it.
_ollama_start_bytes: dict[tuple[str, str], int] = {}


async def _ollama_api(
    base_url, path, body=None, *, api_key=None, host=None, transport=None, admit_metadata=None, connect_ip=None
):
    reply = await _request(
        "POST" if body else "GET",
        base_url.rstrip("/").removesuffix("/v1") + path,
        headers=_headers(Wire.openai_chat, api_key, host),
        json_body=body,
        transport=transport,
        timeout_seconds=5,
        admit_metadata=admit_metadata,
        connect_ip=connect_ip,
        background=True,
    )
    return _json_or_raise(reply)


async def ollama_growth(base_url, model, *, answered=False, **wire):
    """How far ``model`` has grown on Ollama: its loaded name, the bytes grown, and the bytes
    it grew from (its starting size).

    ``answered`` says the model has just answered a request, so what it holds is a whole
    model and may lower the starting size; a look taken while it unloads or loads may not.
    ``None`` when there is nothing to hold down: the model is not loaded, its runner takes
    its memory once at load, or Ollama did not report both sizes. ``wire`` is the key, host
    header, transport and admission of every Ollama control-plane call.
    """
    names = {model, model + ":latest"}

    async def named(path):
        payload = await _ollama_api(base_url, path, **wire)
        entries = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            raise AdapterError("malformed", "Ollama did not return its model list.")
        return next((e for e in entries[:MAX_MODELS_LISTED] if isinstance(e, dict) and e.get("name") in names), None)

    loaded = await named("/api/ps")
    if not loaded or loaded.get("runner") != OLLAMA_GROWING_RUNNER:
        return None
    held, digest = loaded.get("size"), loaded.get("digest")
    if type(held) is not int or not isinstance(digest, str):
        return None
    start = _ollama_start_bytes.get((base_url, digest))
    if start is None:
        entry = await named("/api/tags")
        start = entry.get("size") if entry and entry.get("digest") == digest else None
        if type(start) is not int or start <= 0:
            return None
        if len(_ollama_start_bytes) >= MAX_MODELS_LISTED:
            _ollama_start_bytes.clear()
    if answered and 0 < held < start:
        start = held
    _ollama_start_bytes[base_url, digest] = start
    return loaded["name"], held - start, start


async def unload_ollama(base_url, name, **wire):
    """Ask Ollama to unload ``name``, the only bound it offers its growing runner: context
    length is a sizing hint there. Ollama unloads once no request is running on the model,
    which can be long after this returns, and loads it again on the next request that names it."""
    await _ollama_api(base_url, "/api/generate", {"model": name, "keep_alive": 0, "stream": False}, **wire)
    logger.info("ai wire: ollama unload POST %s", httpx.URL(base_url).host)
