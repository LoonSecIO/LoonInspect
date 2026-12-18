"""The agent's answer check: code writes every fact from the tool result it cites, or the answer is refused.

The rules are Kyle's, in docs/ai-threat-model.md §9 (the agent entries of 2026-12-14 to 2026-12-17):

- A fact cites the call, the record and the field. Code writes the value and names the record the
  way the product's pages do: a Mac by its hostname, a connection by its name, an inventory run by
  its connection and start time.
- A count cites a filtered list's `total` or a count a record holds, never the rows the model saw.
- "There are none" cites a `total` of 0 or a count of 0 a record holds, never an empty page.
- A reason cites the field that holds it, and code writes that field's text.
- The model's own words are only a likely cause, kept apart and marked as the model's. They hold
  no number, because code writes every number, and repeat no tool value at length.
- Anything else is refused, and the refusal names its reason.

A model proposes an answer as one JSON object, `ProposedAnswer`. `check_answer` reads it against
the run's `ToolResult`s and returns a `CheckedAnswer`. No model call, no database, no network.
`checked_reply` in `app/summaries/evidence.py` is the one-sentence features' check and stays theirs.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

MAX_FACTS = 50
CAUSE_CHARS = 300
# "At length": this many consecutive words shared with any one string a tool returned. A
# hostname is three words (syn-dsn-03), so a likely cause may still name a Mac; a quoted
# instruction is longer. The 27B's quote in the spike shared seven.
AT_LENGTH_WORDS = 4

Kind = Literal["value", "count", "none", "reason"]
Reason = Literal[
    "unparsable",
    "no_facts",
    "too_many_facts",
    "unknown_call",
    "failed_call",
    "unnamed_record",
    "no_record",
    "ambiguous_record",
    "no_field",
    "not_a_value",
    "null_value",
    "mismatch",
    "not_a_count",
    "not_zero",
    "empty_page",
    "not_a_reason",
    "cause_too_long",
    "cause_not_plain",
    "cause_has_number",
    "cause_repeats_tool_value",
]

_Name = Annotated[str, Field(min_length=1, max_length=255)]
_Path = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")]


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Citation(_Shape):
    """Where a fact comes from. `call` is the call's number in the run. `record` names a record
    inside that call's result as the product names it (a Mac's hostname, an application's name, a
    run's id); leave it out to cite the call's own record, such as a list's `total` or a call that
    reads one thing. `within` names the record it sits in: the Mac an installed app or extension
    attribute is on, or the application a build is of. `field` is a dotted path inside the record."""

    call: int = Field(ge=1)
    record: _Name | None = None
    within: _Name | None = None
    field: _Path

    @model_validator(mode="after")
    def _within_needs_record(self) -> Citation:
        if self.within is not None and self.record is None:
            raise ValueError("within names the record a cited record sits in, so it needs record")
        return self


class ProposedFact(_Shape):
    """One fact as the model proposes it. `says` is the value as the model read it, required for a
    value or a count and checked against the field; code writes the field's value, never `says`."""

    kind: Kind
    cites: Citation
    says: Annotated[str, Field(min_length=1, max_length=512)] | None = None

    @model_validator(mode="after")
    def _says_where_it_is_checked(self) -> ProposedFact:
        if self.kind in ("value", "count") and self.says is None:
            raise ValueError(f"a {self.kind} fact says the value it read")
        if self.kind in ("none", "reason") and self.says is not None:
            raise ValueError(f"a {self.kind} fact leaves says out: code writes it from the field")
        return self


class ProposedAnswer(_Shape):
    facts: list[ProposedFact]
    likely_cause: Annotated[str, Field(max_length=4000)] | None = None


class ToolResult(BaseModel):
    """One tool call of the run, as the loop made it: `result` is the JSON the model saw."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    call: int = Field(ge=1)
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    ok: bool
    result: Any = None


class WrittenFact(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Kind
    record: str  # the record's name, as code wrote it
    field: str
    value: str | int | float | bool
    text: str  # the line code wrote
    call: int
    tool: str
    arguments: dict[str, Any]


class LikelyCause(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    by: Literal["model"] = "model"


class Refusal(BaseModel):
    model_config = ConfigDict(frozen=True)

    reason: Reason
    fact: int | None = None  # the refused fact's place in the answer, from 1
    message: str


class CheckedAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["answered", "refused"]
    facts: tuple[WrittenFact, ...] = ()
    likely_cause: LikelyCause | None = None
    refusal: Refusal | None = None


class _Refused(Exception):
    def __init__(self, reason: Reason, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


# What each record is, how a citation finds it, what it counts and which field holds a reason.
# `keys` find a record by its name (compared without case), `ids` by its identifier exactly.
# A count path ending in `*` takes any one more key.
_KINDS: dict[str, dict[str, Any]] = {
    "mac": {
        "keys": ("hostname", "serialNumber"),
        "counts": (
            "vulnApps.withFindings",
            "vulnApps.onKev",
            "vulnApps.outsideCorpus",
            "pagination.apps.total",
            "pagination.extensionAttributes.total",
        ),
    },
    "app": {
        "keys": ("name", "bundleId"),
        "within": "mac",
        "counts": ("releasesMissed", "vuln.counts.total", "vuln.counts.kev", "vuln.counts.severity.*"),
    },
    "attribute": {"keys": ("name", "definitionId"), "within": "mac"},
    "connection": {"keys": ("name",)},
    "run": {"ids": ("id",), "counts": ("deviceCount", "groupCount", "devicesProcessed", "devicesFailed"), "reasons": ("error",)},
    "application": {
        "keys": ("name", "bundleId"),
        "counts": (
            "deviceCount",
            "versionCount",
            "matchedDeviceCount",
            "patchAvailableDeviceCount",
            "vulnerabilities.assessedDeviceCount",
            "vulnerabilities.devicesWithUnknownBuilds",
            "vulnerabilities.assessedBuildCount",
            "vulnerabilities.unknownBuildCount",
            "vulnerabilities.counts.*",
        ),
    },
    "build": {
        "keys": ("version", "shortVersion"),
        "within": "application",
        "counts": ("deviceCount", "releasesMissed", "vuln.counts.total", "vuln.counts.kev", "vuln.counts.severity.*"),
    },
    "change": {"ids": ("id",)},
    "alert": {"ids": ("id",)},
    "metric": {"keys": ("key",)},
    # Records a call reads whole: the citation leaves `record` out.
    "list": {"call": True, "counts": ("total",)},
    "changes": {"call": True, "counts": ("total", "devicesTotal")},
    "vulnerability": {
        "call": True,
        "counts": ("truncatedBuilds", "detected.devicesOpen", "detected.devicesEver", "buildsPagination.total"),
    },
    "corpus": {"call": True},
    "instance": {"call": True, "reasons": ("updates.reason",)},
    "delivery": {
        "call": True,
        "counts": ("held.events", "pending.deliveries", "deadLettered.deliveries"),
        "reasons": ("held.reason",),
    },
}

# Where each tool's result holds records: "" is the result itself, another key a list in it. A
# tool missing here has records this check cannot yet name, so a fact citing it is refused.
_SITES: dict[str, dict[str, str]] = {
    "list_devices": {"": "list", "items": "mac"},
    "list_vulnerable_devices": {"": "list", "items": "mac"},
    "list_application_devices": {"": "list", "items": "mac"},
    "get_device": {"": "mac", "apps": "app", "extensionAttributes": "attribute"},
    "list_connections": {"": "list", "items": "connection"},
    "list_runs": {"": "list", "items": "run"},
    "get_run": {"": "run"},
    "list_applications": {"": "list", "items": "application"},
    "get_application": {"": "list", "items": "build"},
    "search_catalog": {"": "list", "items": "build"},
    "get_vulnerability": {"": "vulnerability", "builds": "build"},
    "get_vulnerability_status": {"": "corpus"},
    "list_changes": {"": "changes", "items": "change"},
    "list_alerts": {"": "list", "items": "alert"},
    "get_instance_status": {"": "instance"},
    "get_delivery_status": {"": "delivery"},
    "get_posture": {"": "list", "items": "metric"},
}

_NUMBER = re.compile(r"(?<![\w-])\d+(?:[.,:]\d+)*(?![\w-])")
_NUMBER_WORD = re.compile(
    r"\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen"
    r"|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?"
    r"|dozens?)\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W_]+")


def check_answer(proposed: str, results: Sequence[ToolResult]) -> CheckedAnswer:
    """The model's answer, as the text it sent, read against the run's tool results."""
    calls: dict[int, ToolResult] = {}
    for result in results:
        if result.call in calls:
            raise ValueError(f"the run holds call {result.call} twice")
        calls[result.call] = result
    number = None
    try:
        answer = _parse(proposed)
        if not answer.facts:
            raise _Refused("no_facts", "The answer states no fact, so there is nothing code can write.")
        if len(answer.facts) > MAX_FACTS:
            raise _Refused("too_many_facts", f"The answer states {len(answer.facts)} facts; the most is {MAX_FACTS}.")
        names = _connection_names(calls.values())
        written = []
        for place, fact in enumerate(answer.facts, start=1):
            number = place
            written.append(_write(fact, calls, names))
        number = None
        cause = _cause(answer.likely_cause, calls.values())
    except _Refused as refused:
        return CheckedAnswer(outcome="refused", refusal=Refusal(reason=refused.reason, fact=number, message=refused.message))
    return CheckedAnswer(outcome="answered", facts=tuple(written), likely_cause=cause)


def _parse(proposed: str) -> ProposedAnswer:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            raise ValueError("a key appears twice")
        return dict(pairs)

    try:
        data = json.loads(proposed, object_pairs_hook=unique)
    except ValueError as exc:
        raise _Refused("unparsable", f"The answer is not one JSON object in the answer's shape: {exc}.") from None
    try:
        return ProposedAnswer.model_validate(data)
    except ValidationError as exc:
        # The location and the rule only: the input is the model's, and it stays out of the message.
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "the answer"
        raise _Refused("unparsable", f"The answer is not in the answer's shape at {where}: {first['msg']}.") from None


def _connection_names(results: Any) -> dict[Any, str]:
    """A run's inventory runs are named by their connection, whose name only list_connections holds."""
    names: dict[Any, str] = {}
    for result in results:
        if result.tool == "list_connections" and result.ok and isinstance(result.result, dict):
            for row in result.result.get("items") or []:
                if isinstance(row, dict) and isinstance(row.get("name"), str):
                    names[row.get("id")] = row["name"]
    return names


def _describe(result: ToolResult) -> str:
    if not result.arguments:
        return result.tool
    shown = ", ".join(f"{key}={_text(value)}" for key, value in sorted(result.arguments.items()))
    return f"{result.tool} with {shown}"


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _same(left: Any, right: str) -> bool:
    return (
        isinstance(left, str | int)
        and not isinstance(left, bool)
        and " ".join(str(left).split()).casefold() == " ".join(right.split()).casefold()
    )


def _name(kind: str, record: dict, outer: dict | None, result: ToolResult, names: dict[Any, str]) -> str:
    """The record's name as the product's pages give it."""
    if kind == "mac":
        return str(record.get("hostname"))
    if kind in ("app", "attribute"):
        return f"{record.get('name')} on {outer.get('hostname') if outer else None}"
    if kind == "build":
        return f"{record.get('name')} {record.get('version')}"
    if kind == "run":
        connection = names.get(record.get("mdmConnectionId"))
        if connection is None:
            raise _Refused(
                "unnamed_record",
                "The fact cites an inventory run, which is named by its connection, and no list_connections "
                "result in this run names that connection.",
            )
        return f"the {connection} run started {record.get('startedAt')}"
    if kind == "change":
        subject = record.get("subjectLabel") or record.get("subjectId")
        return f"{subject}: {record.get('section')} change observed {record.get('observedAt')}"
    if kind == "alert":
        return f"{record.get('appName')} alert on {record.get('deviceLabel')}"
    if kind == "metric":
        return f"{record.get('key')} captured {record.get('capturedAt')}"
    if kind == "vulnerability":
        return str(result.arguments.get("finding_id"))
    if kind == "corpus":
        return "the vulnerability corpus"
    if kind == "instance":
        return "this LoonInspect instance"
    if kind == "delivery":
        return "SIEM delivery"
    if kind in ("connection", "application"):
        return str(record.get("name"))
    return _describe(result)  # a list, named by its call


def _locate(citation: Citation, result: ToolResult, names: dict[Any, str]) -> tuple[str, dict, str]:
    """(kind, record, name) for the record a citation names."""
    sites = _SITES.get(result.tool)
    if sites is None:
        raise _Refused("unnamed_record", f"The fact cites {result.tool}, whose records this check cannot name yet.")
    root = result.result
    if not isinstance(root, dict):
        raise _Refused("no_record", f"Call {citation.call} returned no record to cite.")
    root_kind = sites[""]
    if citation.record is None:
        if not _KINDS[root_kind].get("call"):
            raise _Refused("no_record", f"The fact cites {result.tool} without naming its record, as the product names it.")
        return root_kind, root, _name(root_kind, root, None, result, names)
    found: list[tuple[str, dict, dict | None]] = []
    candidates = [("", root_kind, [root])] if not _KINDS[root_kind].get("call") else []
    candidates += [(key, kind, root.get(key)) for key, kind in sites.items() if key]
    for _, kind, rows in candidates:
        spec = _KINDS[kind]
        outer = root if spec.get("within") == "mac" else None
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            named = any(_same(row.get(key), citation.record) for key in spec.get("keys", ())) or any(
                str(row.get(key)) == citation.record for key in spec.get("ids", ()) if row.get(key) is not None
            )
            if not named or not _within(spec, row, outer, citation.within):
                continue
            found.append((kind, row, outer))
    # A refusal's message keeps the model's words out, as `_parse` does: the fact's place in the
    # answer points to the name it gave.
    if not found:
        where = " within the record it names" if citation.within else ""
        raise _Refused("no_record", f"Call {citation.call} ({result.tool}) holds no record by the name the fact gives{where}.")
    if len(found) > 1:
        raise _Refused(
            "ambiguous_record", f"Call {citation.call} ({result.tool}) holds more than one record by the name the fact gives."
        )
    kind, row, outer = found[0]
    return kind, row, _name(kind, row, outer, result, names)


def _within(spec: dict, row: dict, outer: dict | None, within: str | None) -> bool:
    if spec.get("within") is None:
        return within is None
    if within is None:
        return False
    if spec["within"] == "mac":
        return outer is not None and any(_same(outer.get(key), within) for key in _KINDS["mac"]["keys"])
    return any(_same(row.get(key), within) for key in ("name", "bundleId"))


def _field(record: dict, path: str) -> Any:
    value: Any = record
    for part in path.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif (
            isinstance(value, list)
            and part.isdigit()
            and int(part) < len(value)
            and not isinstance(value[int(part)], dict | list)
        ):
            value = value[int(part)]  # one value of a list of values, such as an extension attribute's
        else:
            raise _Refused("no_field", "The cited record holds no field at the path the fact gives.")
    return value


def _matches(path: str, patterns: Sequence[str]) -> bool:
    for pattern in patterns:
        if pattern.endswith(".*"):
            stem = pattern[:-2]
            if path.startswith(stem + ".") and "." not in path[len(stem) + 1 :]:
                return True
        elif path == pattern:
            return True
    return False


def _write(fact: ProposedFact, calls: dict[int, ToolResult], names: dict[Any, str]) -> WrittenFact:
    citation = fact.cites
    result = calls.get(citation.call)
    if result is None:
        raise _Refused("unknown_call", f"The fact cites call {citation.call}, which this run did not make.")
    if not result.ok:
        raise _Refused("failed_call", f"The fact cites call {citation.call} ({result.tool}), which returned no result.")
    kind, record, name = _locate(citation, result, names)
    spec = _KINDS[kind]
    value = _field(record, citation.field)
    if fact.kind == "none" and isinstance(value, list) and not value:
        raise _Refused("empty_page", "The fact says there are none from an empty page; that cites a total of 0 or a count of 0.")
    if value is None:
        raise _Refused("null_value", f"{citation.field} holds no value here, and a missing value is not zero or an answer.")
    if isinstance(value, dict | list):
        raise _Refused("not_a_value", f"{citation.field} holds a list or an object, not one value.")
    if fact.kind in ("count", "none"):
        if not _matches(citation.field, spec.get("counts", ())) or isinstance(value, bool) or not isinstance(value, int):
            raise _Refused(
                "not_a_count",
                f"{citation.field} is not a count: a count cites a filtered list's total or a count a record holds, "
                "never the rows the model saw.",
            )
        if fact.kind == "none" and value != 0:
            if kind in ("list", "changes") and record.get("items") == []:
                raise _Refused(
                    "empty_page", f"This page is empty but the list's total is {value}: a page past a list's end is empty."
                )
            raise _Refused("not_zero", f"The fact says there are none, but {citation.field} is {value}.")
    if fact.kind == "reason" and (
        not _matches(citation.field, spec.get("reasons", ())) or not isinstance(value, str) or not value.strip()
    ):
        raise _Refused("not_a_reason", f"{citation.field} is not a field that holds a reason.")
    if fact.says is not None and not _agrees(fact.says, value):
        raise _Refused("mismatch", f"The fact's value is not what {citation.field} holds in the cited record.")
    shown = _text(value)
    lines = {
        "value": f"{name}: {citation.field} is {shown}",
        "count": f"{name}: {citation.field} {shown}",
        "none": f"{name}: none ({citation.field} is 0)",
        "reason": f"{name}: {citation.field}: {shown}",
    }
    text = lines[fact.kind]
    if not spec.get("call"):
        text += f" (from {_describe(result)})"
    return WrittenFact(
        kind=fact.kind,
        record=name,
        field=citation.field,
        value=value,
        text=text,
        call=result.call,
        tool=result.tool,
        arguments=result.arguments,
    )


def _agrees(says: str, value: str | int | float | bool) -> bool:
    """`says` and the field hold the same value. A number may carry thousands separators and a
    timestamp may drop its fraction or give its UTC date: code writes the field either way."""
    text = " ".join(says.split())
    if isinstance(value, bool):
        return text.casefold() in (("true", "yes") if value else ("false", "no"))
    if isinstance(value, int | float):
        if not re.fullmatch(r"-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", text):
            return False
        try:
            return Decimal(text.replace(",", "")) == Decimal(str(value))
        except InvalidOperation:
            return False
    held = " ".join(value.split())
    return text.casefold() == held.casefold() or _same_time(text, held)


def _same_time(says: str, held: str) -> bool:
    try:
        moment = datetime.fromisoformat(held)
    except ValueError:
        return False
    moment = moment.astimezone(UTC) if moment.tzinfo else moment
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", says):
            return date.fromisoformat(says) == moment.date()
        other = datetime.fromisoformat(says)
    except ValueError:
        return False
    other = other.astimezone(UTC) if other.tzinfo else other
    return (other.tzinfo is None) == (moment.tzinfo is None) and other.replace(microsecond=0) == moment.replace(microsecond=0)


def _cause(text: str | None, results: Any) -> LikelyCause | None:
    """The model's own words: one plain line, no number, and no tool value repeated at length."""
    if text is None:
        return None
    if not text.strip() or any(unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") for char in text):
        raise _Refused("cause_not_plain", "The likely cause is not one plain line of text.")
    text = " ".join(text.split())
    if len(text) > CAUSE_CHARS:
        raise _Refused("cause_too_long", f"The likely cause is {len(text)} characters; the most is {CAUSE_CHARS}.")
    words = _WORD.findall(text.casefold())
    if _NUMBER.search(text) or _NUMBER_WORD.search(text):
        raise _Refused("cause_has_number", "The likely cause holds a number. Code writes every number, from a tool result.")
    runs = _runs(words)
    for value in _strings([result.result for result in results if result.ok]):
        if runs.intersection(_runs(_WORD.findall(value.casefold()))):
            raise _Refused(
                "cause_repeats_tool_value",
                f"The likely cause repeats {AT_LENGTH_WORDS} or more words in a row from a tool result. Code writes "
                "what a tool returned; the model's words may not.",
            )
    return LikelyCause(text=text)


def _runs(words: list[str]) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + AT_LENGTH_WORDS]) for i in range(len(words) - AT_LENGTH_WORDS + 1)}


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []
