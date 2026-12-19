"""The agent's tool bridge: one tool call a model wrote in, one bounded JSON block out (#1169).

The rules are Kyle's, in docs/ai-threat-model.md §9 (the agent entries of 2026-12-14 to 2026-12-17):

- The agent is offered the 22 read tools in `AGENT_TOOLS` and no other. A tool added to
  `app.mcp.tools` joins the list only by an edit here. A call that names anything else is refused
  before anything is dispatched.
- The tools are rendered one way (`definitions`), `title` keys kept, and that rendering is pinned
  line by line in `tests/agent/tool_definitions.jsonl`: the run's caps were measured on it.
- A result reaches the model as one JSON data block of at most `BLOCK_BYTES`. What does not fit is
  left out as whole rows or whole items and the block says so. Nothing is cut inside a value.

The bridge reads as its caller. Every read goes through the `ApiRequest` it is given, so the API's
own sign-in, permissions and row-level security answer it. It holds no token, principal or database
session, asks no model anything, and keeps none of a run's caps: the loop that calls it does.

Nothing a model or the API does makes `ToolBridge.call` raise. Each such case is a `ToolOutcome`
with `ok` false, a reason word and a sentence the model can act on. Cancellation passes through.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.ai.adapters import ToolCall
from app.ai.changes_prompt import plain_text
from app.mcp.dispatch import APIError
from app.mcp.tools import TOOLS, ApiRequest, ToolSpec

logger = logging.getLogger(__name__)

# In `TOOLS` order. Every read-only tool on `main` on 2026-12-16 but the nine #1137 added.
AGENT_TOOLS: tuple[str, ...] = (
    "get_instance_status",
    "list_connections",
    "list_devices",
    "list_vulnerable_devices",
    "get_device",
    "get_device_history",
    "get_device_history_point",
    "list_applications",
    "get_application",
    "list_application_devices",
    "search_catalog",
    "get_vulnerability_status",
    "get_vulnerability",
    "list_changes",
    "list_alerts",
    "list_runs",
    "get_run",
    "get_run_log",
    "get_delivery_status",
    "get_posture_registry",
    "get_posture",
    "get_evidence_report",
)
REASONS = ("unknown_tool", "not_permitted", "invalid_arguments", "api_refused", "timeout", "too_large", "failed")
# The most one result adds to a prompt, in UTF-8 bytes.
BLOCK_BYTES = 12 * 1024
# The agent's own `page_size` maximum: the tools' default. The rendering says so, and a larger one is read at this.
AGENT_PAGE_SIZE = 50
# One call, its smaller re-reads included: the MCP server's bound for a read.
TOOL_TIMEOUT_SECONDS = 30
MAX_FIELD_CHARS = 256
# A page that does not fit a block is read again at the largest of these that fits and has a page
# starting at the same row. So one call reads its tool at most `MAX_READS` times: once, then once
# for each smaller size. They all sit inside the call's timeout and are one tool call to the run.
_SMALLER_PAGES = (25, 20, 10, 5, 2, 1)
MAX_READS = 1 + len(_SMALLER_PAGES)
# A string is read this far and no further, so one enormous value costs what a long one does.
_READ_CHARS = 4096
_OMITTED = "omittedFromPrompt"

_UNKNOWN = (
    "That tool cannot be called. Only the tools offered with this question can be, and they only read. "
    "Answer with those, or say that the tools cannot answer."
)
_NOT_PERMITTED = "The person who asked may not read this. Answer from the other tools, or say what could not be read."
_SIGNED_OUT = "This run can no longer read as the person who asked. Stop, and say the question could not be answered."
_NOT_AN_OBJECT = "The arguments were not one JSON object. Send a JSON object that holds the tool's own argument names."
_INVALID = "The arguments do not fit this tool. Correct what problems lists and call again."
_TIMEOUT = "The tool did not answer in time. Ask for less at once: a narrower filter or a smaller page."
_TOO_LARGE = "One record of this result is too large to read here. Narrow the question with the tool's filters."
_FAILED = "The tool could not complete. That is a fault, not a fact about the fleet: say what could not be read."


@dataclass(frozen=True)
class ToolOutcome:
    """What one tool call came to: the block for the next prompt, and what a run records about it.

    `data` is the object `block` encodes, so it is what the model saw and what an answer check reads
    as the call's result. For a call that ran, `ran` is the call that produced it, and is what that
    check takes as the call's arguments; `arguments` is what the model wrote. The two differ when
    the page bound changed `page` or `page_size`. A run's trail keeps both."""

    call_id: str  # ToolCall.id, for the tool turn
    tool: str  # the tool's name; for a name not on the list, what the call wrote, cut to 64 plain characters
    ok: bool
    reason: str | None  # None when ok, else one of REASONS
    message: str | None  # a refusal's sentence; the block holds it too
    status: int | None  # the API's status, for `api_refused` only
    arguments: dict[str, Any] | None  # the call's arguments, parsed; None when they were not an object
    ran: dict[str, Any] | None  # the arguments the tool last ran with; None when nothing was dispatched
    block: str  # the one JSON text for the next prompt
    block_bytes: int
    omitted: int  # whole items left out; the block says so in `omittedFromPrompt`
    disclosure: tuple[str, ...]  # the tool's disclosure fields when ok, else ()
    data: Any


def offered(permissions: Collection[str] | None = None) -> tuple[str, ...]:
    """The listed tools a caller holding `permissions` may use, in `AGENT_TOOLS` order: the MCP
    server's own test (`app.mcp.server`). `None` is all 22. It decides what a model is offered,
    never what it may read: the API checks each call again."""
    return tuple(name for name in AGENT_TOOLS if permissions is None or set(TOOLS[name].permissions) <= set(permissions))


def definitions(permissions: Collection[str] | None = None) -> tuple[dict[str, Any], ...]:
    """What `ToolsRequest.tools` takes: one wire entry for each tool `offered`, a fresh copy on each
    call. `parameters` is the tool's own schema with one change, the agent's `page_size` maximum."""
    return tuple(_definition(TOOLS[name]) for name in offered(permissions))


def _definition(spec: ToolSpec) -> dict[str, Any]:
    schema = copy.deepcopy(spec.input_model.model_json_schema())
    if "page_size" in schema.get("properties", {}):
        schema["properties"]["page_size"]["maximum"] = AGENT_PAGE_SIZE
    return {"type": "function", "function": {"name": spec.name, "description": spec.description, "parameters": schema}}


def _bounded(text: str, limit: int = MAX_FIELD_CHARS) -> str:
    """One plain line of at most `limit` characters, a cut marked with `…`: no control or format
    character, and no whole model control token (`plain_text`).

    `<` and `>` stay. Code writes an answer's facts from `ToolOutcome.data`, and `counts.total > 0`
    with its sign replaced would be a wrong fact with code's authority. `_encode` keeps them off the wire."""
    value = plain_text(text[:_READ_CHARS])
    return value[: limit - 1] + "…" if len(value) > limit or len(text) > _READ_CHARS else value


def _plain(value: Any, taken: frozenset[str] = frozenset()) -> Any:
    """`value` as a block holds it: every string and every key bounded, a number that is not
    finite as null, and anything JSON has no word for as its bounded text.

    Two keys of one object that bounding makes equal both stay: the later one gains ` (2)`, then
    ` (3)`. `taken` are names the object may not use, for the bridge's own key."""
    if isinstance(value, str):
        return _bounded(value)
    if isinstance(value, dict):
        plain: dict[str, Any] = {}
        for key, item in value.items():
            name = base = _bounded(str(key))
            count = 1
            while name in plain or name in taken:
                count += 1
                name = f"{base} ({count})"
            plain[name] = _plain(item)
        return plain
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if value is None or isinstance(value, bool | int | float) else _bounded(str(value))


def _whole(result: Any) -> dict[str, Any]:
    # Every listed tool answers an object, and a test holds that. Anything else is still one object here.
    return _plain(result if isinstance(result, dict) else {"result": result}, frozenset({_OMITTED}))


def _encode(data: Any) -> str:
    """Compact JSON, non-ASCII kept, with `<` and `>` written as `\\u003c` and `\\u003e`. In compact
    JSON those two occur only inside strings, so the text parses back to exactly `data`, and no
    angle-bracket token of any model family can form in a prompt, a tool-call marker included."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e")


def _size(data: Any) -> int:
    return len(_encode(data).encode())


def _rows_that_fit(data: dict[str, Any], most: int) -> int:
    """The largest `n` up to `most` for which `data`, with each of its lists cut to its first `n`
    items, fits a block. An estimate of the rows a smaller page can hold, over if anything: a list
    that is not the page is cut too. The page read at that size is measured again."""
    low, high = 0, most
    while low < high:
        middle = (low + high + 1) // 2
        cut = {key: value[:middle] if isinstance(value, list) else value for key, value in data.items()}
        low, high = (middle, high) if _size(cut) <= BLOCK_BYTES else (low, middle - 1)
    return low


def _lists(value: Any) -> Iterator[list[Any]]:
    if isinstance(value, list):
        yield value
    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    for item in children:
        yield from _lists(item)


def _dropped(data: dict[str, Any]) -> int | None:
    """Drop whole items from `data`, in place, until it fits a block, and say how many in
    `omittedFromPrompt`. Items go from the end of the largest list that still holds more than one.
    Returns the count, or None when every list is down to one item and it still does not fit."""
    omitted = 0
    while _size(data) > BLOCK_BYTES:
        candidates = [found for found in _lists(data) if len(found) > 1]
        if not candidates:
            return None
        largest = max(candidates, key=_size)
        items = list(largest)
        low, high = 1, len(items) - 1
        while low < high:
            middle = (low + high + 1) // 2
            largest[:] = items[:middle]
            data[_OMITTED] = omitted + len(items) - middle
            low, high = (middle, high) if _size(data) <= BLOCK_BYTES else (low, middle - 1)
        largest[:] = items[:low]
        omitted += len(items) - low
        data[_OMITTED] = omitted
    return omitted


def _parsed(arguments: Any) -> dict[str, Any] | None:
    """The call's arguments as an object, or None when they are not one. Nothing sent at all, which
    is null or blank text, is `{}`: that is not a repair, and four of the tools take no arguments."""
    if isinstance(arguments, str):
        if not arguments.strip():
            return {}
        try:
            arguments = json.loads(arguments)
        except (ValueError, RecursionError):
            return None
    if arguments is None:
        return {}
    return arguments if isinstance(arguments, dict) else None


def _problems(exc: ValidationError) -> list[dict[str, str]]:
    """Up to ten fields and the input model's message for each. Never a value that was sent: a
    validator of the product's own may quote the one it refused, and that is taken out. A test
    sends every listed tool's fields a marked value and looks for it in the block."""
    problems = []
    for error in exc.errors(include_url=False, include_context=False)[:10]:
        message, sent = error["msg"], error.get("input")
        if isinstance(sent, str):
            message = message.replace(repr(sent), "this value")
        field = ".".join(str(part) for part in error["loc"]) or "(the arguments together)"
        problems.append({"field": _bounded(field, 64), "problem": _bounded(message)})
    return problems


def _refusal(
    call: ToolCall,
    reason: str,
    message: str,
    *,
    status: int | None = None,
    arguments: dict[str, Any] | None = None,
    ran: dict[str, Any] | None = None,
    problems: list[dict[str, str]] | None = None,
) -> ToolOutcome:
    data: dict[str, Any] = {"error": message, "reason": reason}
    if problems:
        data["problems"] = problems
    block = _encode(data)
    return ToolOutcome(
        call_id=str(call.id),
        tool=_bounded(str(call.name), 64),
        ok=False,
        reason=reason,
        message=message,
        status=status,
        arguments=arguments,
        ran=ran,
        block=block,
        block_bytes=len(block.encode()),
        omitted=0,
        disclosure=(),
        data=data,
    )


class ToolBridge:
    """One run's bridge. `request` reads the API as the person who asked. `permissions` is that
    person's, as a plain set: a model is then offered, and may call, only the listed tools whose
    permissions it holds. `None` offers all 22 and leaves every refusal to the API."""

    def __init__(self, request: ApiRequest, permissions: Collection[str] | None = None) -> None:
        self._request = request
        self._offered = offered(permissions)
        # A tool's page size once a page of it was read smaller: a ceiling for the rest of the run,
        # whether or not a later call names a size. A next page number, counted from the model's own
        # call or from the block, then starts at or before the first row not yet shown, never after it.
        self._held: dict[str, int] = {}

    def definitions(self) -> tuple[dict[str, Any], ...]:
        return tuple(_definition(TOOLS[name]) for name in self._offered)

    async def call(self, call: ToolCall, *, timeout_seconds: float = TOOL_TIMEOUT_SECONDS) -> ToolOutcome:
        """Check the call, run it, and bound what it returned. In order, and the first failure is the
        outcome: the name, the caller's permissions, the arguments' form, the tool's own input model,
        the page bound, the read."""
        name = str(call.name)
        if name not in AGENT_TOOLS:
            return _refusal(call, "unknown_tool", _UNKNOWN)
        if name not in self._offered:
            return _refusal(call, "not_permitted", _NOT_PERMITTED)
        spec = TOOLS[name]
        arguments = _parsed(call.arguments)
        if arguments is None:
            return _refusal(call, "invalid_arguments", _NOT_AN_OBJECT)
        ran = dict(arguments)
        paged = "page_size" in spec.input_model.model_fields
        if paged and type(ran.get("page_size")) is int and ran["page_size"] > AGENT_PAGE_SIZE:
            ran["page_size"] = AGENT_PAGE_SIZE
        try:
            checked = spec.input_model.model_validate(ran)
        except ValidationError as exc:
            return _refusal(call, "invalid_arguments", _INVALID, arguments=arguments, problems=_problems(exc))
        if paged:
            ran["page_size"] = min(checked.page_size, self._held.get(name, AGENT_PAGE_SIZE))
        try:
            async with asyncio.timeout(timeout_seconds):
                data, omitted = await self._read(spec, ran)
        except APIError as exc:
            # 401 and 403 in the agent's words: the dispatcher's speak of AI connections, which is MCP's
            # vocabulary. Any other status keeps the sentence raised, which is the product's own and fixed.
            message = {401: _SIGNED_OUT, 403: _NOT_PERMITTED}.get(exc.status) or _bounded(str(exc), 600)
            return _refusal(call, "api_refused", message, status=exc.status, arguments=arguments, ran=ran)
        except TimeoutError:
            return _refusal(call, "timeout", _TIMEOUT, arguments=arguments, ran=ran)
        except Exception as exc:
            # The type and never the message, which may hold what the tool read.
            logger.warning(
                "agent tool call failed before it returned a result; read this request's API and database logs for the cause",
                extra={"tool": name, "error_type": type(exc).__name__},
            )
            return _refusal(call, "failed", _FAILED, arguments=arguments, ran=ran)
        if data is None:
            return _refusal(call, "too_large", _TOO_LARGE, arguments=arguments, ran=ran)
        block = _encode(data)
        return ToolOutcome(
            call_id=str(call.id),
            tool=name,
            ok=True,
            reason=None,
            message=None,
            status=None,
            arguments=arguments,
            ran=ran,
            block=block,
            block_bytes=len(block.encode()),
            omitted=omitted,
            disclosure=spec.disclosure,
            data=data,
        )

    async def _read(self, spec: ToolSpec, ran: dict[str, Any]) -> tuple[dict[str, Any] | None, int]:
        """The tool's result as a block holds it, and how many items were left out of it; `(None, 0)`
        when one record alone does not fit. `ran` is left as the arguments of the last read.

        A page is never cut. One that does not fit is read again smaller from the same first row, so
        the block is the tool's own answer for that page and its `total` and `hasMore` are true as
        written. Only a list that is not a page, or one row that is too large alone, loses items."""
        data = _whole(await spec.execute(ran, self._request))
        size = ran.get("page_size")
        if size is not None and _size(data) > BLOCK_BYTES:
            numbered = "page" in spec.input_model.model_fields
            first = (ran.get("page", 1) - 1) * size if numbered else 0
            fit = max(_rows_that_fit(data, size - 1), 1)
            for smaller in _SMALLER_PAGES:
                if smaller >= size or smaller > fit or first % smaller:
                    continue
                ran["page_size"] = self._held[spec.name] = smaller
                if numbered:
                    ran["page"] = first // smaller + 1
                data = _whole(await spec.execute(ran, self._request))
                if _size(data) <= BLOCK_BYTES:
                    break
        omitted = _dropped(data)
        return (None, 0) if omitted is None else (data, omitted)
