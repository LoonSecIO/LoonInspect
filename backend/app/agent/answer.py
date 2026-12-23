"""The agent's answer check: code writes every fact from the tool result it cites, or the answer is refused.

The rules are Kyle's, in docs/ai-threat-model.md §9 (the agent entries of 2026-12-14 to 2026-12-17):

- A fact cites the call, the record and the field. Code writes the value and names the record the
  way the product's pages do: a Mac by its hostname, a connection by its name, an inventory run by
  its connection and start time.
- A count cites a filtered list's `total` or a count a record holds, never the rows the model saw.
- "There are none" cites a `total` of 0 or a count of 0 a record holds, never an empty page. A
  zero whose record says how much it covers (Macs with apps outside the corpus, builds a capped
  list left out) is written with that coverage, or refused when the record does not hold it.
- A reason cites the field that holds it, and code writes that field's text.
- The model's own words are only a likely cause, kept apart and marked as the model's. They hold
  no number, because code writes every number, and repeat no tool value at length. A number is a
  numeral, any character Unicode gives a numeric value as written or once folded (a digit of any
  script, a Roman or circled numeral, a fraction, a CJK numeral), or an English number word,
  joined to another word or not. Words are read as written and as folded (compatibility forms as
  the letters they stand for, marks dropped), and either reading can refuse. The one token with a
  numeral they may hold is the hostname or serial number of a Mac, read from that Mac's own record
  (a Mac, an alert on it, a change to it), and only when it holds a letter that is not a numeral:
  a group or a Mac named 24 or 三 does not let a likely cause say it.
- A likely cause whose only fault is a number is withheld alone (ruled 2026-12-19): the answer is
  its written facts with no likely cause, and `cause_withheld` says why for the page. Less of the
  model is shown, never more. Any other fault of the cause refuses the whole answer, and so does a
  number in a cause that also repeats a tool value at length.
- Anything else is refused, and the refusal names its reason.

Within those rules, a citation finds its record by the record's own name first (`_KINDS`). Three
more ways are read only when that finds nothing, and each still ends at exactly one record of the
cited call, which code names in full:

- A build cited by its application alone, or a change cited by its Mac alone, when the call holds
  one such record. Where it holds several builds, the version the fact gives must be held by
  exactly one of them. Several changes to one Mac are never told apart this way: the fact is
  refused, and a change is then cited by its id (`_OWNED`). The name finds the Mac and the Mac's
  changes are then counted by the Mac itself, its connection and its id there: a change keeps the
  label its Mac had then, so a renamed Mac has changes under two names.
- A row cited by its place, `items.0.deviceCount`, when the list holds exactly one row.
- A run log's line cited by its id within its run, and that run as any other run.

A model proposes an answer as one JSON object, `ProposedAnswer`. `check_answer` reads it against
the run's `ToolResult`s and returns a `CheckedAnswer`. No model call, no database, no network.
A written fact's `text` holds tool values and the product's field names only; the call it came
from, with the model's arguments, travels apart in `source` as escaped JSON. A refusal's message
holds none of the model's words.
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
    "unqualified_zero",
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
    attribute is on, the application a build is of, or the run a log line is of. `field` is a
    dotted path inside the record."""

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
    """One fact as the model proposes it. `says` is the value as the model read it: required for a
    value or a count, optional for a reason or a "none", and checked against the field wherever
    it is given. Code writes the field's value, never `says`."""

    kind: Kind
    cites: Citation
    says: Annotated[str, Field(min_length=1, max_length=512)] | None = None

    @model_validator(mode="after")
    def _says_where_it_is_checked(self) -> ProposedFact:
        if self.kind in ("value", "count") and self.says is None:
            raise ValueError(f"a {self.kind} fact says the value it read")
        return self


class ProposedAnswer(_Shape):
    facts: list[ProposedFact]
    likely_cause: Annotated[str, Field(max_length=4000)] | None = None


class ToolResult(BaseModel):
    """One tool call of the run, as the loop made it: `result` is the JSON the model saw, under this
    call's number or, where the call returned an earlier call's result again, under that call's."""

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
    # What a zero leaves out, from the same record: field -> value, written into `text` too.
    coverage: dict[str, str | int | float | bool] = Field(default_factory=dict)
    text: str  # the line code wrote: tool values and field names, never the model's words
    source: str  # the call it came from, its arguments as escaped JSON: "call 2: list_runs {...}"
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
    # Why an answered answer shows no likely cause though the model wrote one: the check's reason and
    # its own sentence, and none of the model's words. Only ever `cause_has_number`.
    cause_withheld: Refusal | None = None
    refusal: Refusal | None = None


class _Refused(Exception):
    def __init__(self, reason: Reason, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


# What each record is, how a citation finds it, what it counts and which field holds a reason.
# `keys` find a record by its name (compared without case), `ids` by its identifier exactly.
# A count path ending in `*` takes any one more key. `coverage` maps a count whose zero is not a
# clean bill on its own to the fields of the same record that say what it leaves out.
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
        # A Mac whose apps are all outside the corpus has none with findings (DeviceVulnAppsOut).
        "coverage": {
            "vulnApps.withFindings": ("vulnApps.outsideCorpus",),
            "vulnApps.onKev": ("vulnApps.outsideCorpus",),
        },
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
        # Known findings per assessed build (ApplicationRisk): unassessed builds count nothing.
        "coverage": {
            "vulnerabilities.counts.*": ("vulnerabilities.assessment", "vulnerabilities.devicesWithUnknownBuilds"),
        },
    },
    "build": {
        "keys": ("version", "shortVersion"),
        "within": "application",
        "counts": ("deviceCount", "releasesMissed", "vuln.counts.total", "vuln.counts.kev", "vuln.counts.severity.*"),
    },
    "change": {"ids": ("id",)},
    "alert": {"ids": ("id",)},
    # A run log: its run is a run like any other, and a line is found by its id within that run.
    "log": {},
    "line": {"ids": ("id",), "within": "run"},
    "metric": {"keys": ("key",)},
    # Records a call reads whole: the citation leaves `record` out.
    # A list of the Macs whose FileVault is on, or off, holds how many report neither; no other list does.
    "list": {"call": True, "counts": ("total", "fileVaultNotReported"), "leaves_out": {"total": ("fileVaultNotReported",)}},
    "changes": {"call": True, "counts": ("total", "devicesTotal")},
    "vulnerability": {
        "call": True,
        "counts": ("truncatedBuilds", "detected.devicesOpen", "detected.devicesEver", "buildsPagination.total"),
        # A capped id list leaves builds named nowhere; the caveat rides an empty answer too.
        "coverage": {
            "buildsPagination.total": ("truncatedBuilds",),
            "detected.devicesOpen": ("truncatedBuilds",),
            "detected.devicesEver": ("truncatedBuilds",),
        },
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
    "get_run_log": {"": "log", "run": "run", "lines": "line"},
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

# A record a citation may also name by the record it belongs to, leaving `within` out: the fields
# that hold that owner's name, and the fields whose value may tell the owner's records apart when
# it has several (None: any field; none listed: nothing does, so several are ambiguous). A
# change's owner is its Mac, so only a computer's change, and only where the call holds one change
# to that Mac: a Mac's section changes several fields at once, and a value two of them could hold
# is no way to say which was meant. Such a change is cited by its id. Which changes are one Mac's
# is read from the Mac and not from the name (`_subject`).
_OWNED: dict[str, tuple[tuple[str, ...], tuple[str, ...] | None]] = {
    "build": (("name", "bundleId"), ("version", "shortVersion")),
    "change": (("subjectLabel", "serialNumber"), ()),
}

_EDGES = "\"'`()[]{}<>.,;:!?*\u2018\u2019\u201c\u201d"
# The fields that hold a Mac's name, by the kind of record that holds them. A change names a Mac
# only when its subject is a computer: a group's or an attribute definition's label is not a Mac's.
_MAC_NAMED_BY = {"mac": ("hostname", "serialNumber"), "alert": ("deviceLabel",), "change": ("subjectLabel", "serialNumber")}
# The Changes page shows a subject that is not a Mac with its kind under the label (en.ts subjectKinds).
_SUBJECT_KINDS = {"computer_group": "computer group", "extension_attribute_definition": "extension attribute definition"}
# English number words. A unit word counts standing alone, as one and ten begin other words
# (OneDrive, tenant); a tens word counts at a word's start (twentyfour), a scale word anywhere (onehundred).
_NUMBER_WORDS = frozenset(
    {
        *("zero", "one", "two", "twice", "thrice", "three", "four", "five", "six", "seven", "eight", "nine", "ten"),
        *("eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"),
    }
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SCALES = ("hundred", "thousand", "million", "billion", "dozen")
_WORD = re.compile(r"[^\W_]+")
# The answer's own key names: a refusal names where the shape broke with these and list places only.
_SHAPE_KEYS = frozenset({"facts", "likely_cause", "kind", "cites", "says", "call", "record", "within", "field"})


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
        cause, withheld = _cause(answer.likely_cause, calls.values())
    except _Refused as refused:
        return CheckedAnswer(outcome="refused", refusal=Refusal(reason=refused.reason, fact=number, message=refused.message))
    return CheckedAnswer(outcome="answered", facts=tuple(written), likely_cause=cause, cause_withheld=withheld)


def _parse(proposed: str) -> ProposedAnswer:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            raise ValueError("a key appears twice")
        return dict(pairs)

    try:
        data = json.loads(proposed, object_pairs_hook=unique)
    except ValueError as exc:  # the decoder's own words: a position, never the text
        raise _Refused("unparsable", f"The answer is not one JSON object in the answer's shape: {exc}.") from None
    except RecursionError:
        raise _Refused("unparsable", "The answer is not one JSON object in the answer's shape: it nests too deep.") from None
    try:
        return ProposedAnswer.model_validate(data)
    except ValidationError as exc:
        # The location and the rule only: the input is the model's, and so is a key the shape does
        # not have, so both stay out of the message.
        first = exc.errors()[0]
        parts = [
            part if isinstance(part, int) or part in _SHAPE_KEYS else "(a key the shape does not have)" for part in first["loc"]
        ]
        where = ".".join(str(part) for part in parts) or "the answer"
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


def _source(result: ToolResult) -> str:
    """The call a fact came from. Its arguments are the model's, so they travel as escaped JSON,
    apart from the fact's text: two filters stay two, and no argument can start a line."""
    return f"call {result.call}: {result.tool} {json.dumps(result.arguments, sort_keys=True, ensure_ascii=True)}"


def _identity(identity: Any) -> str:
    """An entry's identity as the Changes page reads it (features/changes/render.ts, identityOf)."""
    if not isinstance(identity, dict):
        return ""
    for key in ("name", "username", "groupId", "profileIdentifier", "definitionId", "commonName"):
        if identity.get(key) is not None:
            return str(identity[key])
    return " ".join(str(value) for value in identity.values())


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
        # The device page shows an unnamed attribute by its definition ID (DevicePage.tsx).
        label = record.get("name") or f"{record.get('definitionId')} (no name)"
        return f"{label} on {outer.get('hostname') if outer else None}"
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
        # The row's id keeps the citation stable, and the field or entry tells apart two changes to
        # one Mac's section seen at once, as the Changes page's What column does (render.ts, whatOf).
        subject_kind = record.get("subjectKind")
        if not isinstance(subject_kind, str) or not subject_kind:
            raise _Refused(
                "unnamed_record", "The cited change does not say what kind of record it is about, so code cannot name it."
            )
        subject = record.get("subjectLabel") or record.get("subjectId")
        if subject_kind != "computer":
            subject = f"the {_SUBJECT_KINDS.get(subject_kind, subject_kind)} {subject}"
        what = record.get("field") or record.get("entryLabel") or _identity(record.get("entryIdentity"))
        section = f"{record.get('section')} {what}" if what else str(record.get("section"))
        return f"change {record.get('id')} on {subject} ({section}, observed {record.get('observedAt')})"
    if kind == "line":
        # The run's log shows a line by its time and level (RunLogPanel.tsx); the id keeps the citation stable.
        run = _name("run", outer or {}, None, result, names)
        return f"log line {record.get('id')} ({record.get('level')}, {record.get('ts')}) of {run}"
    if kind == "alert":
        return f"{record.get('appName')} alert on {record.get('deviceLabel')}"
    if kind == "metric":
        return f"{record.get('key')} captured {record.get('capturedAt')}"
    if kind == "vulnerability":
        return str(result.arguments.get("finding_id"))  # the tool's FindingID validated it
    if kind == "corpus":
        return "the vulnerability corpus"
    if kind == "instance":
        return "this LoonInspect instance"
    if kind == "delivery":
        return "SIEM delivery"
    if kind in ("connection", "application"):
        return str(record.get("name"))
    return f"{result.tool} (call {result.call})"  # a list, named by its call; `source` holds the filters


def _locate(fact: ProposedFact, result: ToolResult, names: dict[Any, str]) -> tuple[str, dict, str, str]:
    """(kind, record, name, path) for the record a fact cites: `path` is the field inside that record."""
    citation = fact.cites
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
        only = _only_row(citation.field, sites, root)
        if only is not None:
            kind, row, path = only
            return kind, row, _name(kind, row, None, result, names), path
        return root_kind, root, _name(root_kind, root, None, result, names), citation.field
    found: list[tuple[str, dict, dict | None]] = []
    candidates = [("", root_kind, [root])] if not _KINDS[root_kind].get("call") else []
    candidates += [(key, kind, root.get(key)) for key, kind in sites.items() if key]
    for _, kind, rows in candidates:
        spec = _KINDS[kind]
        outer = root if spec.get("within") == "mac" else root.get("run") if spec.get("within") == "run" else None
        for row in rows if isinstance(rows, list) else [rows]:  # a record held alone, such as a log's run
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
        owned = _owned(fact, result, sites, root)
        if owned is not None:
            return owned[0], owned[1], _name(owned[0], owned[1], None, result, names), citation.field
        where = " within the record it names" if citation.within else ""
        raise _Refused("no_record", f"Call {citation.call} ({result.tool}) holds no record by the name the fact gives{where}.")
    if len(found) > 1:
        raise _Refused(
            "ambiguous_record", f"Call {citation.call} ({result.tool}) holds more than one record by the name the fact gives."
        )
    kind, row, outer = found[0]
    return kind, row, _name(kind, row, outer, result, names), citation.field


def _only_row(path: str, sites: dict[str, str], root: dict) -> tuple[str, dict, str] | None:
    """A path through a list's first row, `items.0.deviceCount`, cites that row when the list holds
    exactly one: (kind, row, the rest of the path). In a list of two or more a place names no
    record, so such a path is left to be refused as a path through a list of records."""
    key, _, rest = path.partition(".")
    place, _, rest = rest.partition(".")
    rows = root.get(key) if key in sites else None
    if place != "0" or not rest or not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return None
    return sites[key], rows[0], rest


def _owned(fact: ProposedFact, result: ToolResult, sites: dict[str, str], root: dict) -> tuple[str, dict] | None:
    """The one build a fact cites by its application alone, or the one change it cites by its Mac
    alone (`_OWNED`); None when the call holds no record of that owner.

    One such record is the record. Of several builds, the one that holds the value the fact gives
    at the cited field, and only if exactly one does: two that hold it are ambiguous, and a value
    none holds is a mismatch. A count, a reason and a "none" give no value that tells records
    apart, and nothing tells several changes to one Mac apart: those are ambiguous.

    The name a fact gives finds a Mac; it does not count that Mac's changes. A change row keeps the
    label its Mac had when the change was derived, so a renamed Mac has rows under two names, or
    under none, and one name finds only some of them. Every change in the call to the Mac a named
    row is about (`_subject`) is counted, and a row that does not say which Mac it is about cannot
    be counted for, so it is not cited this way."""
    citation = fact.cites
    if citation.within is not None:
        return None
    for key, kind in sites.items():
        owners, apart = _OWNED.get(kind, ((), None))
        held = root.get(key) if key and owners else None
        held = [
            row
            for row in (held if isinstance(held, list) else [])
            if isinstance(row, dict) and (kind != "change" or row.get("subjectKind") == "computer")
        ]
        rows = [row for row in held if any(_same(row.get(owner), citation.record) for owner in owners)]
        if not rows:
            continue
        if kind == "change":
            macs = {_subject(row) for row in rows}
            if None in macs:
                raise _Refused(
                    "ambiguous_record",
                    f"Call {citation.call} ({result.tool}) does not say which Mac that change is about, so that Mac's "
                    "changes cannot be counted.",
                )
            if len(rows := [row for row in held if _subject(row) in macs]) > 1:
                raise _Refused(
                    "ambiguous_record",
                    f"Call {citation.call} ({result.tool}) holds more than one change to the Mac the fact names.",
                )
        if len(rows) == 1:
            return kind, rows[0]
        many = _Refused(
            "ambiguous_record", f"Call {citation.call} ({result.tool}) holds more than one record by the name the fact gives."
        )
        if fact.kind != "value" or fact.says is None or (apart is not None and citation.field not in apart):
            raise many
        held = [(row, value) for row in rows if (value := _plain(row, citation.field)) is not None]
        agreeing = [row for row, value in held if _agrees(fact.says, value)]
        if len(agreeing) == 1:
            return kind, agreeing[0]
        if agreeing:
            raise many
        if not held:
            raise _Refused("no_field", "No record by the name the fact gives holds a value at the path the fact gives.")
        raise _Refused(
            "mismatch",
            f"Call {citation.call} ({result.tool}) holds more than one record by the name the fact gives, and none "
            "holds the fact's value at the cited field.",
        )
    return None


def _subject(row: dict) -> tuple[int | str, int | str] | None:
    """The Mac a change row is about, as the product tells one subject from another: the connection
    it was read through and its id there. An MDM numbers its own Macs, so the id alone is not a
    Mac. None when the row holds either as nothing a row can be counted by."""
    connection, subject = row.get("mdmConnectionId"), row.get("subjectId")
    if isinstance(connection, bool | float) or not isinstance(connection, int | str):
        return None
    if isinstance(subject, bool | float) or not isinstance(subject, int | str) or subject == "":
        return None
    return connection, subject


def _plain(record: dict, path: str) -> str | int | float | bool | None:
    """The one value a record holds at a path, or None where it holds none."""
    try:
        value = _field(record, path)
    except _Refused:
        return None
    return None if isinstance(value, dict | list) else value


def _within(spec: dict, row: dict, outer: dict | None, within: str | None) -> bool:
    if spec.get("within") is None:
        return within is None
    if within is None:
        return False
    if spec["within"] == "mac":
        return outer is not None and any(_same(outer.get(key), within) for key in _KINDS["mac"]["keys"])
    if spec["within"] == "run":
        return isinstance(outer, dict) and outer.get("id") is not None and str(outer["id"]) == within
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
    kind, record, name, path = _locate(fact, result, names)
    spec = _KINDS[kind]
    value = _field(record, path)
    if fact.kind == "none" and isinstance(value, list) and not value:
        raise _Refused("empty_page", "The fact says there are none from an empty page; that cites a total of 0 or a count of 0.")
    if value is None:
        raise _Refused("null_value", f"{path} holds no value here, and a missing value is not zero or an answer.")
    if isinstance(value, dict | list):
        raise _Refused("not_a_value", f"{path} holds a list or an object, not one value.")
    if fact.kind in ("count", "none"):
        if not _matches(path, spec.get("counts", ())) or isinstance(value, bool) or not isinstance(value, int):
            raise _Refused(
                "not_a_count",
                f"{path} is not a count: a count cites a filtered list's total or a count a record holds, "
                "never the rows the model saw.",
            )
        if fact.kind == "none" and value != 0:
            if kind in ("list", "changes") and record.get("items") == []:
                raise _Refused(
                    "empty_page", f"This page is empty but the list's total is {value}: a page past a list's end is empty."
                )
            raise _Refused("not_zero", f"The fact says there are none, but {path} is {value}.")
    if fact.kind == "reason" and (not _matches(path, spec.get("reasons", ())) or not isinstance(value, str) or not value.strip()):
        raise _Refused("not_a_reason", f"{path} is not a field that holds a reason.")
    if fact.says is not None and not _agrees(fact.says, value):
        raise _Refused("mismatch", f"The fact's value is not what {path} holds in the cited record.")
    coverage = _coverage(spec, record, path, value)
    shown = _text(value)
    held = "; ".join(f"{field} is {_text(item)}" for field, item in coverage.items())
    lines = {
        "value": f"{name}: {path} is {shown}" + (f" ({held})" if held else ""),
        "count": f"{name}: {path} {shown}" + (f" ({held})" if held else ""),
        "none": f"{name}: none ({path} is 0" + (f"; {held}" if held else "") + ")",
        "reason": f"{name}: {path}: {shown}",
    }
    return WrittenFact(
        kind=fact.kind,
        record=name,
        field=path,
        value=value,
        coverage=coverage,
        text=lines[fact.kind],
        source=_source(result),
        call=result.call,
        tool=result.tool,
        arguments=result.arguments,
    )


def _coverage(spec: dict, record: dict, path: str, value: Any) -> dict[str, str | int | float | bool]:
    """For a zero that is not a clean bill on its own, the record's fields that say what it leaves
    out. A zero whose record does not hold them is refused: it would read as a clean bill."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value != 0:
        return {}
    held: dict[str, str | int | float | bool] = {}
    for pattern, fields in spec.get("coverage", {}).items():
        if not _matches(path, (pattern,)):
            continue
        for field in fields:
            try:
                item = _field(record, field)
            except _Refused:
                item = None
            if item is None or isinstance(item, dict | list):
                raise _Refused(
                    "unqualified_zero",
                    f"{path} is 0, but the cited record does not hold {field}, which says what that zero leaves "
                    "out; without it a zero reads as a clean bill.",
                )
            held[field] = item
    # Said beside a zero when the record holds it. Its absence is another list, not a gap.
    return held | {field: record[field] for field in spec.get("leaves_out", {}).get(path, ()) if field in record}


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
    """A time that cannot be held in UTC, such as the year 1 an hour east of it, agrees with nothing."""
    try:
        moment = datetime.fromisoformat(held)
        moment = moment.astimezone(UTC) if moment.tzinfo else moment
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", says):
            return date.fromisoformat(says) == moment.date()
        other = datetime.fromisoformat(says)
        other = other.astimezone(UTC) if other.tzinfo else other
    except (ValueError, OverflowError):
        return False
    return (other.tzinfo is None) == (moment.tzinfo is None) and other.replace(microsecond=0) == moment.replace(microsecond=0)


def _cause(text: str | None, results: Any) -> tuple[LikelyCause | None, Refusal | None]:
    """The model's own words: one plain line, no number, and no tool value repeated at length.

    Returns the cause to show, or why it is withheld alone. A cause whose only fault is a number is
    withheld and the facts stand without it: the number was the model's to leave out, and nothing
    of the cause is shown. Every other fault raises, which refuses the whole answer. The repeat of
    a tool value is read before a number is acted on, so a cause with both faults is refused whole:
    words copied from a result are a reason to doubt the answer, not only its last line."""
    if text is None:
        return None, None
    if not text.strip() or any(unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") for char in text):
        raise _Refused("cause_not_plain", "The likely cause is not one plain line of text.")
    text = " ".join(text.split())
    if len(text) > CAUSE_CHARS:
        raise _Refused("cause_too_long", f"The likely cause is {len(text)} characters; the most is {CAUSE_CHARS}.")
    results = [result for result in results if result.ok]
    readings = _readings(text)
    runs = [_runs(words) for words in readings]
    for value in _strings([result.result for result in results]):
        if any(mine.intersection(_runs(theirs)) for mine, theirs in zip(runs, _readings(value), strict=True)):
            raise _Refused(
                "cause_repeats_tool_value",
                f"The likely cause repeats {AT_LENGTH_WORDS} or more words in a row from a tool result. Code writes "
                "what a tool returned; the model's words may not.",
            )
    if _has_number(text, readings, _mac_names(results)):
        message = "The likely cause holds a number. Code writes every number, from a tool result."
        return None, Refusal(reason="cause_has_number", message=message)
    return LikelyCause(text=text), None


def _has_number(text: str, readings: Any, macs: set[str]) -> bool:
    """Whether a likely cause holds a number, as the module's account of a number reads one."""
    for token in text.split():
        if not any(_numeral(char) for char in token):
            continue
        core = re.sub(r"['\u2019]s$", "", token.strip(_EDGES)).strip(_EDGES)
        # A token whose only letters are numerals (24, 三) is a bare number, even where a Mac is named it.
        if not any(char.isalpha() and not _numeral(char) for char in core) or core.casefold() not in macs:
            return True
    return any(
        word in _NUMBER_WORDS or word.startswith(_TENS) or any(scale in word for scale in _SCALES)
        for words in readings
        for word in words
    )


def _mac_names(results: Sequence[ToolResult]) -> set[str]:
    """The hostnames and serial numbers the results hold, read from Mac records only (`_MAC_NAMED_BY`):
    the names a likely cause may use. A key of the same name elsewhere, nested in a change's values or
    in a tool this check cannot name, is not read."""
    names: set[str] = set()
    for result in results:
        sites = _SITES.get(result.tool)
        if sites is None or not isinstance(result.result, dict):
            continue
        for key, kind in sites.items():
            rows = [result.result] if key == "" else result.result.get(key)
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict) or (kind == "change" and row.get("subjectKind") != "computer"):
                    continue
                names.update(row[field].casefold() for field in _MAC_NAMED_BY.get(kind, ()) if isinstance(row.get(field), str))
    return names


def _numeral(char: str) -> bool:
    """Whether Unicode gives the character, or what it folds to, a numeric value: Ⅻ has one, and
    ㍙ folds to 1点."""
    return any(unicodedata.numeric(part, None) is not None for part in char + unicodedata.normalize("NFKD", char))


def _readings(text: str) -> tuple[list[str], list[str]]:
    """A text's words as written and as folded, case ignored in both. Folding reads compatibility
    forms as the letters they stand for (fullwidth letters, ligatures) and drops marks (sİx). A check
    refuses when either reading breaks it, so folding adds refusals and never removes one: one™
    folds to "onetm", and as written it is still "one"."""
    folded = unicodedata.normalize("NFKD", unicodedata.normalize("NFKD", text).casefold())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    return _WORD.findall(text.casefold()), _WORD.findall(folded)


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
