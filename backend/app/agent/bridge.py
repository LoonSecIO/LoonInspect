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
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.ai.adapters import ToolCall
from app.ai.changes_prompt import _INVISIBLE, plain_text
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
# Bounding a result is work the call's timeout cannot stop, on the event loop every other request
# waits for, so it has limits of its own. Walking a value costs `_NODE`, and a string one more for
# each character read. A result that costs more than `_WALK`, or nests deeper than `_DEPTH`, is not
# walked to its end: a page is read again at one row, and anything else is `too_large`.
#
# Fitting a walked result to a block then encodes parts of it again and again, and may encode `_CUT`
# bytes and no more. That is the largest result walked four times over, at four bytes a character,
# where cutting one list of it costs three. What multiplies the work is lists inside lists, each
# measured with all it holds. Past `_CUT` the estimate of the rows that fit is what it has so far,
# and dropping items gives up, which is `too_large` too.
_NODE = 8
_WALK = 64 * BLOCK_BYTES
_DEPTH = 16
_CUT = 16 * _WALK
_OMITTED = "omittedFromPrompt"
# What says where a page starts and how long it is: no part of the question a page size is kept
# for. `after` is `get_run_log`'s, the one paged tool with no `page`, and no other listed tool's.
_PLACE = frozenset({"page", "page_size", "after"})
# Characters that draw nothing and are letters or marks to Unicode, which `plain_text` therefore keeps.
_UNSEEN = dict.fromkeys(map(ord, _INVISIBLE))
# A `[` that could open a bracket control token: `[INST]`, `[/INST]`, `[TOOL_CALLS]`, `[THINK]`.
_BRACKET = re.compile(r"\[(?=[/A-Z])")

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
    """One plain line of at most `limit` characters, a cut marked with `…`: no control, format or
    other invisible character, and no whole model control token (`plain_text`). The invisible ones
    go first, so a token one of them was hiding is whole when the tokens are taken out.

    `<` and `>` stay. Code writes an answer's facts from `ToolOutcome.data`, and `counts.total > 0`
    with its sign replaced would be a wrong fact with code's authority. `_encode` keeps them off the wire."""
    value = plain_text(text[:_READ_CHARS].translate(_UNSEEN))
    return value[: limit - 1] + "…" if len(value) > limit or len(text) > _READ_CHARS else value


class _TooMuch(Exception):
    """A result that costs more than `_WALK` to walk or `_CUT` to fit, or nests deeper than `_DEPTH`."""


class _Walk:
    """What is left of a limit on the bridge's own work for one result: `_WALK`, or `_CUT`."""

    __slots__ = ("left",)

    def __init__(self, most: int = _WALK) -> None:
        self.left = most

    def spend(self, cost: int) -> None:
        self.left -= cost
        if self.left < 0:
            raise _TooMuch


def _numbered(base: str, count: int) -> str:
    """`base` with ` (count)` after it, the base cut so that the two together keep the bound."""
    suffix = f" ({count})"
    room = MAX_FIELD_CHARS - len(suffix)
    return (base if len(base) <= room else base[: room - 1] + "…") + suffix


def _text(value: Any, walk: _Walk) -> str:
    text = value if isinstance(value, str) else str(value)
    walk.spend(min(len(text), _READ_CHARS))
    return _bounded(text)


def _plain(value: Any, walk: _Walk, taken: frozenset[str] = frozenset(), depth: int = 1) -> Any:
    """`value` as a block holds it: every string and every key bounded, a number that is not
    finite as null, and anything JSON has no word for as its bounded text. `walk` pays for it and
    raises `_TooMuch` when it runs out.

    Two keys of one object that bounding makes equal both stay: the later one gains ` (2)`, then
    ` (3)`, and stays inside the bound. `taken` are names the object may not use, for the bridge's own key."""
    walk.spend(_NODE)
    if isinstance(value, str):
        return _text(value, walk)
    if isinstance(value, dict | list | tuple):
        if depth > _DEPTH:
            raise _TooMuch
        if not isinstance(value, dict):
            return [_plain(item, walk, depth=depth + 1) for item in value]
        plain: dict[str, Any] = {}
        last: dict[str, int] = {}  # the last number given to each name, so a thousand equal keys are numbered once each
        for key, item in value.items():
            name = base = _text(key, walk)
            count = last.get(base, 1)
            while name in plain or name in taken:
                walk.spend(_NODE)
                count += 1
                name = _numbered(base, count)
            last[base] = count
            plain[name] = _plain(item, walk, depth=depth + 1)
        return plain
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if value is None or isinstance(value, bool | int | float) else _text(value, walk)


def _whole(result: Any) -> dict[str, Any]:
    # Every listed tool answers an object, and a test holds that. Anything else is still one object here.
    return _plain(result if isinstance(result, dict) else {"result": result}, _Walk(), frozenset({_OMITTED}))


def _encode(data: Any) -> str:
    """Compact JSON, non-ASCII kept, with `<` and `>` written as `\\u003c` and `\\u003e`, and `[` as
    `\\u005b` where `/` or an upper-case letter follows it. In compact JSON `<` and `>` occur only
    inside strings, and the `[` that opens an array is followed by neither of those, so the text
    parses back to exactly `data`. No angle-bracket token of any model family can form in a prompt,
    a tool-call marker included, and no bracket token such as `[INST]` or `[TOOL_CALLS]`."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return _BRACKET.sub(r"\\u005b", text.replace("<", "\\u003c").replace(">", "\\u003e"))


def _size(data: Any, work: _Walk | None = None) -> int:
    """The bytes `data` is as a block. `work` pays for them, and raises `_TooMuch` once it has run out."""
    size = len(_encode(data).encode())
    if work is not None:
        work.spend(size)
    return size


def _rows_that_fit(data: dict[str, Any], most: int) -> int:
    """The largest `n` up to `most` for which `data`, with each of its lists cut to its first `n`
    items, fits a block. An estimate of the rows a smaller page can hold: a list that is not the
    page is cut too, and when `_CUT` runs out it is what was seen to fit so far. The page read at
    that size is measured again."""
    work, low, high = _Walk(_CUT), 0, most
    try:
        while low < high:
            middle = (low + high + 1) // 2
            cut = {key: value[:middle] if isinstance(value, list) else value for key, value in data.items()}
            low, high = (middle, high) if _size(cut, work) <= BLOCK_BYTES else (low, middle - 1)
    except _TooMuch:
        pass
    return low


def _lists(value: Any, found: list[list[Any]]) -> None:
    """The lists that dropping items can reach, each before the lists inside it. Only a list's first
    item is looked into: a list inside a later item is smaller than the list that holds it, so that
    one is cut first, and then the result either fits or the later item is gone."""
    if isinstance(value, list):
        found.append(value)
        if value:
            _lists(value[0], found)
    elif isinstance(value, dict):
        for item in value.values():
            if isinstance(item, list | dict):
                _lists(item, found)


def _least(value: Any) -> Any:
    """`value` with every list cut to its first item: the least that dropping items can leave."""
    if isinstance(value, list):
        return [_least(value[0])] if value else value
    if isinstance(value, dict):
        return {key: _least(item) if isinstance(item, list | dict) else item for key, item in value.items()}
    return value


def _note(count: int) -> int:
    """The bytes `omittedFromPrompt` adds to a result that says `count`."""
    return len(f',"{_OMITTED}":{count}') if count else 0


def _dropped(data: dict[str, Any]) -> int | None:
    """Drop whole items from `data`, in place, until it fits a block, and say how many in
    `omittedFromPrompt`. Items go from the end of the largest list that still holds more than one.
    Returns the count, or None when every list is down to one item and it still does not fit.

    Each list is measured once, and a cut measures only the list it shortens, so the work grows
    with the result and not with the result times the number of its lists. Two facts make that the
    same answer as measuring everything again at each step. In compact JSON a list is the same text
    alone and inside the result. And a list is larger than any list inside it, so it is cut before
    them: no list changes size between being measured and being cut, and largest-first is one
    order, fixed at the start. The block is still measured whole before it is returned.

    A list holds its inner lists, so each is measured again inside the one around it, and a kept
    part is measured again at each halving. All of it is paid from `_CUT`, and `_TooMuch` is raised
    when that runs out."""
    work = _Walk(_CUT)
    total = _size(data, work)
    if total <= BLOCK_BYTES:
        return 0
    if _size(_least(data), work) > BLOCK_BYTES:
        return None
    found: list[list[Any]] = []
    _lists(data, found)
    # Largest first, and of two as large the one met first.
    order = sorted((-_size(items, work), at) for at, items in enumerate(found) if len(items) > 1)
    omitted = 0
    for size, at in order:
        if total <= BLOCK_BYTES:
            break
        largest = found[at]
        items = list(largest)
        bare = total + size - _note(omitted)  # the result without this list and without the count
        low, high = 1, len(items) - 1
        while low < high:
            middle = (low + high + 1) // 2
            fits = bare + _size(items[:middle], work) + _note(omitted + len(items) - middle) <= BLOCK_BYTES
            low, high = (middle, high) if fits else (low, middle - 1)
        largest[:] = items[:low]
        omitted += len(items) - low
        total = bare + _size(largest, work) + _note(omitted)
    if total > BLOCK_BYTES:
        return None
    data[_OMITTED] = omitted
    if _size(data) != total:
        raise RuntimeError("the bridge measured a block wrong")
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
        # One call at a time. The sizes below are read before a call's reads and written after them,
        # so of two calls in flight together each could miss what the other was about to keep.
        self._turn = asyncio.Lock()
        # Page sizes kept for the run, so that a next page number starts at or before the first row
        # not yet shown and never after it, whether a model counts from its own call or from the
        # block. A question is a tool and its checked arguments other than `_PLACE`, so what is kept
        # for one Mac or one filter is not another's.
        #
        # `_held` is the size a question is held to for the rest of the run, its first page included.
        # It is set when a block is returned for a page the bridge had to read smaller to fit, and
        # lowered to any smaller size a block of that question is returned at, the model's own
        # choice included. A read that returned no block holds nothing.
        #
        # `_last` is the size of the last block returned, for each question and for each tool. A page
        # past the first is read no larger than either, whatever its other arguments: a model that
        # changes them between pages, as `get_evidence_report` tells it to, still gets the next
        # rows. A first page is not touched, so one Mac with an oversize record does not shrink the
        # next Mac's. A smaller page can show rows again. It cannot skip them.
        #
        # What is left: two lists of one tool read in turn, with the arguments changed between the
        # pages of one of them. That page is read at the other list's size and can start after rows
        # not yet shown. `get_run_log` has no part in this: it is read on from a line, not a number.
        self._held: dict[tuple[str, str], int] = {}
        self._last: dict[str | tuple[str, str], int] = {}

    def definitions(self) -> tuple[dict[str, Any], ...]:
        return tuple(_definition(TOOLS[name]) for name in self._offered)

    async def call(self, call: ToolCall, *, timeout_seconds: float = TOOL_TIMEOUT_SECONDS) -> ToolOutcome:
        """Check the call, run it, and bound what it returned. In order, and the first failure is the
        outcome: the name, the caller's permissions, the arguments' form, the tool's own input model,
        the page bound, the read. A call waits its turn behind the one before it, inside its own time.

        Every step is inside the guard, the making of a refusal included, so a fault in any of them is
        a `failed` outcome made of fixed words and the call's own id and name."""
        name, arguments, ran = "", None, None
        try:
            try:
                name = str(call.name)
                if name not in AGENT_TOOLS:
                    return _refusal(call, "unknown_tool", _UNKNOWN)
                if name not in self._offered:
                    return _refusal(call, "not_permitted", _NOT_PERMITTED)
                spec = TOOLS[name]
                arguments = _parsed(call.arguments)
                if arguments is None:
                    return _refusal(call, "invalid_arguments", _NOT_AN_OBJECT)
                sent = dict(arguments)
                paged = "page_size" in spec.input_model.model_fields
                if paged and type(sent.get("page_size")) is int and sent["page_size"] > AGENT_PAGE_SIZE:
                    sent["page_size"] = AGENT_PAGE_SIZE
                try:
                    checked = spec.input_model.model_validate(sent)
                except ValidationError as exc:
                    return _refusal(call, "invalid_arguments", _INVALID, arguments=arguments, problems=_problems(exc))
                async with asyncio.timeout(timeout_seconds), self._turn:
                    if paged:
                        question = (name, json.dumps(checked.model_dump(mode="json", exclude=_PLACE), sort_keys=True))
                        most = self._held.get(question, AGENT_PAGE_SIZE)
                        if getattr(checked, "page", 1) > 1:
                            most = min(most, self._last.get(question, most), self._last.get(name, most))
                        asked = sent["page_size"] = min(checked.page_size, most)
                    ran = sent
                    data, omitted = await self._read(spec, ran)
                    if paged and data is not None:
                        if ran["page_size"] < asked or question in self._held:
                            self._held[question] = ran["page_size"]
                        self._last[question] = self._last[name] = ran["page_size"]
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
                extra={"tool": name if name in AGENT_TOOLS else "(not a listed tool)", "error_type": type(exc).__name__},
            )
            return _refusal(call, "failed", _FAILED, arguments=arguments, ran=ran)

    async def _read(self, spec: ToolSpec, ran: dict[str, Any]) -> tuple[dict[str, Any] | None, int]:
        """The tool's result as a block holds it, and how many items were left out of it; `(None, 0)`
        when one record alone does not fit. `ran` is left as the arguments of the last read.

        A page is never cut. One that does not fit is read again smaller from the same first row, so
        the block is the tool's own answer for that page and its `total` and `hasMore` are true as
        written. Only a list that is not a page, or one row that is too large alone, loses items."""
        data = await self._once(spec, ran)
        size = ran.get("page_size")
        if size is not None and (data is None or _size(data) > BLOCK_BYTES):
            numbered = "page" in spec.input_model.model_fields
            first = (ran.get("page", 1) - 1) * size if numbered else 0
            # A page that was too much to walk says nothing of how many rows fit: one row is read.
            fit = 1 if data is None else max(_rows_that_fit(data, size - 1), 1)
            for smaller in _SMALLER_PAGES:
                if smaller >= size or smaller > fit or first % smaller:
                    continue
                ran["page_size"] = smaller
                if numbered:
                    ran["page"] = first // smaller + 1
                data = await self._once(spec, ran)
                if data is not None and _size(data) <= BLOCK_BYTES:
                    break
        try:
            omitted = None if data is None else _dropped(data)
        except _TooMuch:
            logger.warning(
                "agent tool result was read to its end, but cutting it to one block took more work than the bridge does "
                "for one result, so it is refused as too_large: it is one row of a page, or a result that is not a page, "
                "and it is hundreds of blocks large or holds long lists inside lists; open the same record or list in the "
                "app to see what in it is this large",
                extra={"tool": spec.name, "page_size": ran.get("page_size")},
            )
            omitted = None
        return (None, 0) if omitted is None else (data, omitted)

    async def _once(self, spec: ToolSpec, ran: dict[str, Any]) -> dict[str, Any] | None:
        """One read as a block holds it, or None for a result that is too much to walk."""
        result = await spec.execute(ran, self._request)
        try:
            return _whole(result)
        except _TooMuch:
            logger.warning(
                "agent tool result was larger than the bridge reads in one go and was not read to its end: a page is "
                "read again at one row, and any other result is refused as too_large; open the same record or list in "
                "the app to see what in it is this large",
                extra={"tool": spec.name, "page_size": ran.get("page_size")},
            )
            return None
