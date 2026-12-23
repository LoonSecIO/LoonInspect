"""The MCP fleet tools: a bounded allowlist over the authenticated REST API.

The injected request function must retain the caller's credential. Going through the
API preserves its permission checks, tenant binding, response models, and run locks;
calling endpoint functions directly would bypass FastAPI's dependencies.
"""

from __future__ import annotations

import json
import re
import string
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

from app.core.patch_policy_views import PAGE_SIZE as WALK_PAGE_SIZE
from app.core.permissions import Permission
from app.core.vuln import validate_finding_id
from app.mcp.dispatch import APIError
from app.mdm.jamf.contract import DEFINITION_SECTION, SECTIONS

PositiveID = Annotated[StrictInt, Field(gt=0)]
ShortText = Annotated[StrictStr, Field(min_length=1, max_length=255)]
ContentHash = Annotated[StrictStr, Field(min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")]
FindingID = Annotated[StrictStr, Field(min_length=1, max_length=80), AfterValidator(validate_finding_id)]
PageNumber = Annotated[StrictInt, Field(ge=1)]
PageSize = Annotated[StrictInt, Field(ge=1, le=200)]
ConnectionRef = Annotated[StrictInt, Field(gt=0, le=2147483647)]
# These three become path segments. Each pattern keeps to characters a segment can hold as
# written, so no slash, query, fragment, percent escape or whitespace reaches the dispatcher.
JamfID = Annotated[StrictStr, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-][A-Za-z0-9._-]*$")]
AttributeKey = Annotated[
    StrictStr,
    Field(
        # The shortest key the registry makes is six characters: `ea:3:1`.
        min_length=6,
        max_length=160,
        pattern=r"^(field:[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*|(ea|group):[1-9][0-9]{0,9}:[A-Za-z0-9_-][A-Za-z0-9._-]{0,63})$",
    ),
]
PolicyRef = Annotated[StrictStr, Field(min_length=1, max_length=128)]
# Where a change is filed: a section of the computer contract, or a group's or an extension
# attribute's own definition. The feed matches `section` exactly, so any other word answered an
# empty page that read as "nothing changed". Listed, the sections tell a model where to look.
ChangeSection = Literal[(*SECTIONS, DEFINITION_SECTION)]
# The walk route answers this many pages of CVE rows, `WALK_PAGE_SIZE` to a page, and refuses a later one.
WALK_PAGES = 10_000
# The most CVE rows one page of the patch delay comparison holds.
WALK_ROWS = 50


class ApiRequest(Protocol):
    async def __call__(
        self, method: str, path: str, *, params: dict[str, Any] | None = None, json: dict[str, Any] | None = None
    ) -> Any: ...


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    permissions: tuple[Permission, ...]
    read_only: bool
    disclosure: tuple[str, ...]
    execute: Callable[[dict[str, Any], ApiRequest], Awaitable[Any]]


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Paged(Arguments):
    page: PageNumber = 1
    page_size: PageSize = 50


class Search(Paged):
    q: ShortText | None = None


class DeviceFilters(Search):
    connection_id: PositiveID | None = None
    os_version: ShortText | None = None
    os_version_operator: Literal["eq", "lt", "lte", "gt", "gte"] = "eq"
    site: ShortText | None = None
    building: ShortText | None = None
    department: ShortText | None = None
    managed: StrictBool | None = None
    supervised: StrictBool | None = None
    last_check_in_after: AwareDatetime | None = None
    last_check_in_before: AwareDatetime | None = None
    last_inventory_after: AwareDatetime | None = None
    last_inventory_before: AwareDatetime | None = None
    include_departed: StrictBool = False


class Devices(DeviceFilters):
    filevault: Literal["on", "off", "not_reported"] | None = None

    @model_validator(mode="after")
    def current_macs(self) -> Devices:
        # The state is read through the API's device scope, which lists current Macs whatever
        # `include_departed` says. Refused, so that no Mac is left out without a word.
        if self.filevault is not None and self.include_departed:
            raise ValueError("filevault finds current Macs only. Leave include_departed out.")
        return self


class VulnerableDevices(DeviceFilters):
    findings: Literal["findings", "kev"] = "findings"


class DeviceID(Arguments):
    device_id: PositiveID


class DeviceDetail(DeviceID):
    page: PageNumber = 1
    page_size: PageSize = 50


# `get_device`'s arguments: a Mac by its ID, or by the name a question calls it. No docstring,
# because a model's schema would carry it into every call.
class DeviceLookup(Arguments):
    device_id: PositiveID | None = None
    name: ShortText | None = None
    page: PageNumber = 1
    page_size: PageSize = 50

    @model_validator(mode="after")
    def one_mac(self) -> DeviceLookup:
        if (self.device_id is None) == (self.name is None):
            raise ValueError("Name the Mac by device_id or by name, not both.")
        return self


class DeviceHistory(DeviceID):
    page: PageNumber = 1


class DeviceHistoryPoint(DeviceDetail):
    point: Annotated[StrictStr, Field(min_length=1, max_length=40)]
    q: ShortText | None = None  # Narrows the available fields; the read lists at most 1,000 of them.


class ApplicationDetail(Paged):
    app_hash: ContentHash
    installed_only: StrictBool = True


class ApplicationDevices(Paged):
    app_hash: ContentHash
    version_hash: ContentHash | None = None
    connection_id: PositiveID | None = None
    include_departed: StrictBool = False


class Catalog(Search):
    app_hash: ContentHash | None = None
    installed_only: StrictBool = True
    jamf: Literal["all", "matched", "unmatched"] = "all"
    findings: Literal["all", "findings", "kev", "unknown_app", "clean", "patchable"] = "all"
    band: Literal["critical", "high", "medium", "low"] | None = None
    order: Literal["exposure", "age", "payoff"] = "exposure"


class Vulnerability(Paged):
    finding_id: FindingID


class Changes(Search):
    connection_id: PositiveID | None = None
    subject_id: ShortText | None = None
    section: ChangeSection | None = None
    level: ShortText | None = None
    min_level: ShortText | None = None
    artifact: ShortText | None = None
    since: AwareDatetime | None = None
    trigger: Literal["sweep", "manual", "webhook"] | None = None


class Alerts(Paged):
    open_only: StrictBool = True
    kind: Literal["new_app"] | None = None


class Runs(Paged):
    connection_id: PositiveID | None = None
    status: Literal["running", "succeeded", "failed"] | None = None
    trigger: Literal["sweep", "manual", "webhook"] | None = None


class RunID(Arguments):
    job_id: UUID


class RunLog(RunID):
    after: Annotated[StrictInt, Field(ge=0)] = 0
    page_size: PageSize = 50


class Posture(Paged):
    keys: Annotated[list[ShortText], Field(min_length=1, max_length=100)] | None = None
    platform: Literal["macos", "ios", "ipados", "tvos", "visionos"] = "macos"
    days: Annotated[StrictInt, Field(ge=1, le=400)] | None = None
    since: AwareDatetime | None = None

    @model_validator(mode="after")
    def one_window(self) -> Posture:
        if self.days is not None and self.since is not None:
            raise ValueError("Use days or since for the posture window, never both.")
        return self


class Evidence(Paged):
    connection_id: PositiveID
    start: AwareDatetime | None = None
    as_of: AwareDatetime | None = None

    @model_validator(mode="after")
    def ordered_window(self) -> Evidence:
        if self.start is not None and self.as_of is not None and self.start >= self.as_of:
            raise ValueError("The evidence window start must be earlier than as_of.")
        return self


class ConnectionID(Arguments):
    connection_id: PositiveID


class PatchCatalog(Arguments):
    source: Literal["jamf", "fleet"] = "jamf"


class PatchPlan(Paged):
    plan_id: UUID


_NAMED_POLICIES = ("kev-only", "critical-only", "30d-or-kev")


class PatchDelayComparison(Paged):
    app: PolicyRef
    track: PolicyRef | None = None
    source: Literal["public", "jamf", "fleet"] = "public"
    years: Annotated[StrictInt, Field(ge=2, le=3)] = 2
    align: Literal["common"] | None = None
    # `reference` is the route with no calendar: the reference walk, which also runs the named policies.
    calendar: Literal["published", "complete", "reference"] = "published"
    stop: Literal["0d", "1d", "3d", "7d", "14d", "30d", "60d", "never", "kev-only", "critical-only", "30d-or-kev"] | None = None
    # A CVE row carries an outcome for every delay, 1 to 3 KB in all, so a page holds fewer rows
    # here than in other lists: fifty of the largest rows still fit a result with one delay's series.
    page_size: Annotated[StrictInt, Field(ge=1, le=WALK_ROWS)] = 25
    # The route's last page ends at row 2,000,000, which is page 40,000 of fifty here. So no page
    # this takes is one the route refuses.
    page: Annotated[StrictInt, Field(ge=1, le=WALK_PAGES * WALK_PAGE_SIZE // WALK_ROWS)] = 1

    @model_validator(mode="after")
    def stop_in_calendar(self) -> PatchDelayComparison:
        if self.calendar != "reference" and self.stop in _NAMED_POLICIES:
            raise ValueError("A named policy definition is walked under calendar=reference only.")
        return self


class AttributeBreakdown(Arguments):
    key: AttributeKey
    connection_id: ConnectionRef | None = None
    exact: StrictBool = False
    # How many of the most held values the route ranks, and how many rows a page holds.
    limit: Annotated[StrictInt, Field(ge=1, le=200)] = 25
    page: PageNumber = 1


class AttributeHistory(Arguments):
    key: AttributeKey
    connection_id: ConnectionRef | None = None
    days: Annotated[StrictInt, Field(ge=1, le=365)] = 30


class Groups(Paged):
    connection_id: ConnectionRef | None = None


class Group(Paged):
    connection_id: ConnectionRef
    group_id: JamfID


Transform = Callable[[Any, dict[str, Any]], Any]
_PAGE_QUERY = {"page_size": "pageSize"}
_DEVICE_QUERY = {
    **_PAGE_QUERY,
    "connection_id": "mdmConnectionId",
    "os_version": "osVersion",
    "os_version_operator": "osVersionOperator",
    "last_check_in_after": "lastCheckInAfter",
    "last_check_in_before": "lastCheckInBefore",
    "last_inventory_after": "lastInventoryAfter",
    "last_inventory_before": "lastInventoryBefore",
    "include_departed": "includeDeparted",
    "findings": "vuln",
}


def _page(values: list, args: dict[str, Any]) -> tuple[list, dict[str, Any]]:
    page, size = args.get("page", 1), args.get("page_size", 50)
    start = (page - 1) * size
    return values[start : start + size], {
        "page": page,
        "pageSize": size,
        "total": len(values),
        "hasMore": start + size < len(values),
    }


def _connections(data: list, args: dict[str, Any]) -> dict:
    # An allowlist makes new credential/configuration fields in the REST model stay
    # out of MCP until their disclosure has been reviewed explicitly.
    rows = [{key: row[key] for key in ("id", "name", "provider", "isActive")} for row in sorted(data, key=lambda r: r["id"])]
    items, pagination = _page(rows, args)
    return {"items": items, **pagination}


def _nested(*keys: str) -> Transform:
    def transform(data: dict, args: dict[str, Any]) -> dict:
        result = dict(data)
        pagination = {}
        for key in keys:
            result[key], pagination[key] = _page(data.get(key, []), args)
        result["pagination"] = pagination
        return result

    return transform


_device = _nested("apps", "extensionAttributes")
_group = _nested("criteria", "definitionChanges")


def _listed(data: list, args: dict[str, Any]) -> dict:
    items, pagination = _page(data, args)
    return {"items": items, **pagination}


_GROUP_ROW = (
    "mdmConnectionId",
    "id",
    "name",
    "smartGroup",
    "siteId",
    "members",
    "notMembers",
    "unknown",
    "criteriaCount",
    "lastDefinitionChange",
    "departedAt",
)


def _groups(data: dict, args: dict[str, Any]) -> dict:
    # An allowlist, as for connections. `costRank` is a smart group's place in an advisory ordering.
    # The cost page serves it with the heuristic's name and its caveat; a list row alone would pass
    # it off as a measurement, so it stays in the product.
    return _listed([{key: row[key] for key in _GROUP_ROW} for row in data["items"]], args)


def _attributes(data: list, args: dict[str, Any]) -> dict:
    # The route orders built-in fields and extension attributes and leaves groups as the database
    # returns them. Two pages are two reads, so a fixed order is paged: by key, which is unique.
    return _listed(sorted(data, key=lambda row: row["key"]), args)


def _breakdown(data: dict, args: dict[str, Any]) -> dict:
    # The route returns every configured choice of a pop-up attribute, and every range, whatever
    # `limit` is. They are paged here, `limit` to a page, so no answer holds more rows than asked.
    rows, pagination = _page(data["rows"], {"page": args["page"], "page_size": args["limit"]})
    answer = {**data, "rows": rows, "rowsPagination": pagination}
    if data["unique"]:
        # An identifier or personal attribute: the route returns no values and counts none as
        # "other", so its zeros would read as no other values. `distinctCount` says how many are held.
        answer["otherValues"] = answer["otherDevices"] = None
    return answer


_PLAN_FIELDS = ("id", "title", "createdAt", "createdBy", "revision", "researchStatus", "researchStartedAt")
# What a saved plan's snapshot gives an AI connection, level by level. True passes a value as
# stored, a mapping names the keys kept inside one, and a one-item list does that for each entry.
# A key that is not named here stays in the product until its disclosure is reviewed.
_PLAN_SNAPSHOT: dict[str, Any] = {
    "asOf": True,
    "status": True,
    "scope": True,
    "scopeDescription": True,
    "applicationScope": True,
    "applicationScopeDescription": True,
    "vulnerabilitySource": {"asOf": True, "release": True},
    "scopedDevices": True,
    "applicationDevices": True,
    "sources": [
        {
            "connectionId": True,
            "name": True,
            "mdm": True,
            "devices": True,
            "oldestInventoryAt": True,
            "newestInventoryAt": True,
            "unknownInventoryDates": True,
        }
    ],
    "applications": [
        {
            "appHash": True,
            "name": True,
            "bundleId": True,
            "devices": True,
            "vulnerabilities": True,
            "status": True,
            "targetVersion": True,
            "versions": [{"version": True, "shortVersion": True, "devices": True, "relation": True, "patchEvaluatedAt": True}],
            "options": [
                {
                    "source": True,
                    "status": True,
                    "title": True,
                    "reference": True,
                    "targetVersion": True,
                    "observedAt": True,
                    "sourceRevision": True,
                    "detail": True,
                }
            ],
            "gaps": True,
            "steps": True,
        }
    ],
    "limitations": True,
    "operatorReview": {
        "owner": True,
        "window": True,
        "pilot": True,
        "recovery": True,
        "exceptions": True,
        "approval": True,
        "recordedBy": True,
        "recordedAt": True,
    },
}
# Left out on purpose, and named in every answer. `research` holds what an investigation wrote, a
# model's step codes and the model name its reply gave among them, and no MCP tool reads it
# (docs/ai-threat-model.md, "Patch plan research boundary"). `sha256` is computed over `research`:
# the plan's id and revision name the report. A catalog option's `url` is built from this
# instance's patch catalog address, so it names a mirror where one is configured, which no
# connection is granted. The organization's name is in no other tool's answer.
_PLAN_WITHHELD = ("research", "sha256", "snapshot.organization", "snapshot.applications.options.url")


def _kept(value: Any, shape: Any) -> Any:
    """`value` cut to `shape`. A value that is not the kind its shape names is left out, never passed on."""
    if shape is True or value is None:
        return value
    if isinstance(shape, list):
        return [_kept(item, shape[0]) for item in value if isinstance(item, dict)] if isinstance(value, list) else None
    if not isinstance(value, dict):
        return None
    return {key: _kept(value[key], inner) for key, inner in shape.items() if key in value}


def _patch_plan(data: dict, args: dict[str, Any]) -> dict:
    # An allowlist at every level, as for connections.
    snapshot = _kept(data["snapshot"], _PLAN_SNAPSHOT) or {}
    snapshot["applications"], pagination = _page(snapshot.get("applications") or [], args)
    return {
        **{key: data[key] for key in _PLAN_FIELDS},
        "snapshot": snapshot,
        "applicationsPagination": pagination,
        "withheld": list(_PLAN_WITHHELD),
    }


def _patch_delay_apps(data: dict, args: dict[str, Any]) -> dict:
    # An allowlist. The feed's sentence, host and detail can name a mirror or a local file, and
    # each source's sentence quotes this instance's catalogs: the state words stand in for them.
    feed = {key: data["feed"].get(key) for key in ("state", "asOf", "coverageSince", "until")}
    if data["apps"] is None:
        # Null, never empty, while no copy answers for this organization: feed.state says why.
        return {"feed": feed, "apps": None}
    rows = [
        {
            "app": app["app"],
            "name": app["name"],
            "bundleIds": app["bundleIds"],
            "tracks": [{key: track[key] for key in ("track", "label", "default")} for track in app["tracks"]],
            "sources": {
                name: {
                    "available": source["available"],
                    "state": source["state"],
                    "tracks": [{key: track[key] for key in ("track", "available", "state")} for track in source["tracks"]],
                }
                for name, source in app["sources"].items()
            },
        }
        for app in data["apps"]
    ]
    apps, pagination = _page(rows, args)
    return {"feed": feed, "apps": apps, **pagination}


def _vulnerability(data: dict, args: dict[str, Any]) -> dict:
    builds, pagination = _page(data["builds"], args)
    return {**data, "builds": builds, "buildsPagination": pagination}


def _history_point(data: dict, args: dict[str, Any]) -> dict:
    choices, pagination = _page(data["choices"], args)
    return {**data, "choices": choices, "choicesPagination": pagination}


def _run_log(data: dict, args: dict[str, Any]) -> dict:
    lines = data["lines"][: args["page_size"]]
    return {
        **data,
        "lines": lines,
        "nextAfter": lines[-1]["id"] if lines else args["after"],
        # complete describes the RUN's terminal state; hasMore describes this batch.
        "hasMore": len(data["lines"]) > len(lines),
    }


def _evidence(data: dict, args: dict[str, Any]) -> dict:
    rows, pagination = _page(data["rows"], args)
    devices = {row["deviceID"] for row in rows}
    totals = data["totals"]
    return {
        **data,
        "rows": rows,
        "devices": [row for row in data["devices"] if row["deviceID"] in devices],
        "totals": {**totals, "byDevice": {key: value for key, value in totals["byDevice"].items() if key in devices}},
        "pagination": {
            **pagination,
            "collection": "rows",
            "deviceTotal": len(data["devices"]),
            "scope": (
                "Rows are one page of intervals. Devices and byDevice totals name that page's devices. "
                "Fleet and byRule totals cover the full report window; the header and caveats apply to every page."
            ),
        },
    }


@contextmanager
def _reworded(refusals: dict[int, str] | None) -> Iterator[None]:
    """The dispatcher has one sentence for each status. Where a route's refusal means something
    narrower, the tool says that instead. It never passes on the route's own text."""
    try:
        yield
    except APIError as exc:
        if refusals and exc.status in refusals:
            raise APIError(exc.status, refusals[exc.status]) from None
        raise


def _route(
    name: str,
    description: str,
    input_model: type[BaseModel],
    permissions: tuple[Permission, ...],
    disclosure: tuple[str, ...],
    path: str,
    *,
    method: str = "GET",
    path_keys: tuple[str, ...] = (),
    query_names: dict[str, str] | None = None,
    local_keys: tuple[str, ...] = (),
    transform: Transform | None = None,
    device_scope: bool = False,
    refusals: dict[int, str] | None = None,
) -> ToolSpec:
    async def execute(arguments: dict[str, Any], request: ApiRequest) -> Any:
        args = input_model.model_validate(arguments).model_dump(mode="json", exclude_none=True)
        query = {k: v for k, v in args.items() if k not in (*path_keys, *local_keys)}
        if isinstance(query.get("keys"), list):
            query["keys"] = ",".join(query["keys"])
        if device_scope and "connection_id" in query:
            # These routes take the page's device filter. A connection is the one condition offered here.
            query["deviceScope"] = json.dumps({"connectionId": query.pop("connection_id")}, separators=(",", ":"))
        params = {(query_names or {}).get(k, k): v for k, v in query.items()}
        with _reworded(refusals):
            result = await request(method, path.format(**{k: args[k] for k in path_keys}), params=params or None)
        return transform(result, args) if transform else result

    return ToolSpec(name, description, input_model, permissions, method == "GET", disclosure, execute)


# The one inventory field `filevault` reads: Jamf's "FileVault enabled", which a Mac's history shows as
# FileVault. True is on and false is off. A Mac whose current inventory holds neither has not reported
# it, and is in neither list.
_FILEVAULT_KEY = "field:disk_encryption.fileVault2Enabled"
_FILEVAULT_RULES = {
    "on": {"operator": "is", "value": "true"},
    "off": {"operator": "is", "value": "false"},
    "not_reported": {"operator": "unknown"},
}


async def _list_devices(arguments: dict[str, Any], request: ApiRequest) -> dict:
    """The device list. A FileVault state is asked for as a device scope, so the attribute registry's
    own comparison answers it, under the list's other filters and the same permission. A list of the
    Macs that are on, or off, leaves out those that report neither, so it is returned with their count
    under the same other filters: a second read, of the count alone."""
    args = Devices.model_validate(arguments).model_dump(mode="json", exclude_none=True)
    state = args.pop("filevault", None)
    params = {_DEVICE_QUERY.get(key, key): value for key, value in args.items()}
    if state is None:
        return await request("GET", "/api/devices", params=params)

    async def in_state(name: str, **page: int) -> dict:
        rule = {"field": "attribute", "key": _FILEVAULT_KEY, **_FILEVAULT_RULES[name]}
        scope = json.dumps({"rules": [rule]}, separators=(",", ":"))
        return await request("GET", "/api/devices", params={**params, "deviceScope": scope, **page})

    data = await in_state(state)
    if state == "not_reported":
        return data
    return {**data, "fileVaultNotReported": (await in_state("not_reported", page=1, pageSize=1))["total"]}


# `get_device` by name reads the device list's search, which finds a name anywhere in a hostname
# or serial number, and keeps the Macs whose hostname or serial number is the name, whole. It
# reads at most this many of the list's largest pages before it calls the name too common.
_NAME_PAGES = 5
_NAME_PAGE_SIZE = 200
# macOS writes a Mac's name with U+2019, the typographic apostrophe, and Jamf reports it so;
# nobody types one. The search's pattern also reads `%`, `_` and `\` as its own. So the search is
# asked for the longest run of the name that holds none of these, and the name is compared whole here.
_NOT_LITERAL = re.compile(r"['\u2019%_\\]")
_NAME_MISSING = (
    "No current Mac has this hostname or serial number. Check the name with list_devices, whose q finds part of "
    "one. A Mac that left the fleet is read by its device_id: list_devices returns it with include_departed=true."
)
_NAME_SHARED = (
    "More than one current Mac has this hostname or serial number. List them with list_devices, q set to the name, "
    "and read the one meant by its device_id."
)
_NAME_COMMON = (
    "Too many Macs have this name inside their hostname or serial number to look it up whole. Find the Mac with "
    "list_devices, then read it by its device_id."
)


# The search lowers both sides one character at a time, by the database's collation: A to Z
# alone in the C locale, more letters in others, never `ß` to `ss` or `ﬁ` to `fi`. So the whole
# name is compared with A to Z lowered and every other character as stored, and two names counted
# as one are lowered alike by any collation but a Turkish one, which lowers `I` to a dotless i. A Mac
# counted is then one the search has found. A Unicode case fold counted Straße as STRASSE, which
# the search never finds, and so could read another Mac as the only one with the name.
_FOLD = str.maketrans(string.ascii_uppercase + "\u2019", string.ascii_lowercase + "'")


def _folded(text: str) -> str:
    return text.strip().translate(_FOLD)


async def _device_named(name: str, request: ApiRequest) -> int:
    """The ID of the one current Mac whose hostname or serial number is `name`, ignoring A to Z's case.
    None, two, or more than the pages read hold, is a refusal: never the first of several."""
    wanted = _folded(name)
    needle = max(_NOT_LITERAL.split(name), key=len).strip()
    # Postgres stores no NUL, so no hostname or serial number holds one, and the search fails on it.
    if not needle or "\x00" in name:
        raise APIError(404, _NAME_MISSING)
    matches: set[int] = set()
    for page in range(1, _NAME_PAGES + 1):
        data = await request("GET", "/api/devices", params={"q": needle, "page": page, "pageSize": _NAME_PAGE_SIZE})
        matches |= {row["id"] for row in data["items"] if wanted in (_folded(row["hostname"]), _folded(row["serialNumber"]))}
        if len(matches) > 1:
            raise APIError(409, _NAME_SHARED)
        if page * _NAME_PAGE_SIZE >= data["total"]:
            break
    else:
        raise APIError(422, _NAME_COMMON)
    if not matches:
        raise APIError(404, _NAME_MISSING)
    return matches.pop()


# The read a name resolves to: the device route by ID, with its pages and bounds as they were.
_device_by_id = _route(
    "get_device",
    "",
    DeviceDetail,
    (),
    (),
    "/api/devices/{device_id}",
    path_keys=("device_id",),
    local_keys=("page", "page_size"),
    transform=_device,
).execute


async def _get_device(arguments: dict[str, Any], request: ApiRequest) -> dict:
    args = DeviceLookup.model_validate(arguments).model_dump(mode="json", exclude_none=True)
    if "name" in args:
        args["device_id"] = await _device_named(args.pop("name"), request)
    return await _device_by_id(args, request)


async def _instance_status(arguments: dict[str, Any], request: ApiRequest) -> dict:
    Arguments.model_validate(arguments)
    # These are independent source facts, not a second implementation of the
    # Overview's canonical Needs Attention composition or an invented all-clear.
    return {
        "version": await request("GET", "/api/system/version"),
        "updates": await request("GET", "/api/system/update-status"),
    }


async def _patch_catalog(arguments: dict[str, Any], request: ApiRequest) -> Any:
    args = PatchCatalog.model_validate(arguments)
    path = "/api/jamf-patch/sync" if args.source == "jamf" else "/api/fleet-catalog/refresh"
    return await request("POST", path)


_WALK_REFUSED = (
    "The patch delay comparison is refused for this app, track, source or window. Check each source's state with "
    "list_patch_delay_apps, or open Posture > Vulnerabilities > Patch policy in LoonInspect to read why."
)
_WALK_MOVED = "The patch-policy data changed while this page was read. Request the page again."
# How many versions each of the timeline's lists shows.
_WALK_VERSIONS = 50


def _cut(node: Any) -> Any:
    """A timeline report with each list of versions cut to its first fifty. `<name>_total` beside a
    cut list counts them all: a catalog can hold thousands of versions the track does not."""
    if isinstance(node, list):
        return [_cut(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if isinstance(value, list) and len(value) > _WALK_VERSIONS and not any(isinstance(item, dict | list) for item in value):
            out[key], out[f"{key}_total"] = value[:_WALK_VERSIONS], len(value)
        else:
            out[key] = _cut(value)
    return out


async def _patch_delay_comparison(arguments: dict[str, Any], request: ApiRequest) -> dict:
    """The walk answers 200 CVE rows a page with every stop's daily series, which is several
    times an MCP result. This reads the one or two route pages an MCP page spans, and keeps the
    series and installs of the stop asked for alone. Every stop's totals stay. The route also
    answers every excluded CVE and every unmatched version on each page: the excluded rows are
    paged here beside the counted ones, and the version lists are cut."""
    args = PatchDelayComparison.model_validate(arguments).model_dump(mode="json", exclude_none=True)
    page, size, calendar = args.pop("page"), args.pop("page_size"), args.pop("calendar")
    if calendar != "reference":
        args["calendar"] = calendar
    start = (page - 1) * size
    first = start // WALK_PAGE_SIZE

    async def read(number: int) -> dict:
        with _reworded({409: _WALK_REFUSED}):
            return await request("GET", "/api/patch-policy/walk", params={**args, "page": number + 1})

    walk = await read(first)
    rows, total = walk["cves"], walk["cves_page"]["total"]
    offset = start - first * WALK_PAGE_SIZE
    if offset + size > WALK_PAGE_SIZE and total > (first + 1) * WALK_PAGE_SIZE:
        more = await read(first + 1)
        if more["run_id"] != walk["run_id"]:
            raise APIError(409, _WALK_MOVED)
        rows = rows + more["cves"]
    # A named policy the walk could not run on this data is in `policy_refusals`, with its
    # sentence, and never in `policies`: there is no series to name then, and no CVE row
    # carries intervals for it.
    stop = walk["intervals_for"] if walk["intervals_for"] in walk["policies"] else None
    excluded, excluded_page = _page(walk["exclusions"]["cves"], {"page": page, "page_size": size})
    window = walk["window"]
    if "aligned" in window:
        # A source left out of the common window carries the sentence the route refuses that
        # source with, which can quote a failed catalog check. Its state word stays.
        left_out = [{"source": left["source"], "reason": left["reason"]} for left in window["aligned"]["left_out"]]
        window = {**window, "aligned": {**window["aligned"], "left_out": left_out}}
    return {
        **{key: value for key, value in walk.items() if key != "cves_page"},
        "inputs": {**walk["inputs"], "timeline": _cut(walk["inputs"]["timeline"])},
        "window": window,
        "exclusions": {**walk["exclusions"], "cves": excluded, "cvesPagination": excluded_page},
        "policies": {
            name: {key: value for key, value in outcome.items() if name == stop or key not in ("series", "installs")}
            for name, outcome in walk["policies"].items()
        },
        "series_for": stop,
        "intervals_for": stop,
        "cves": rows[offset : offset + size],
        "cvesPagination": {"page": page, "pageSize": size, "total": total, "hasMore": start + size < total},
    }


_INVENTORY = (
    "device identifiers",
    "hostnames",
    "serial numbers",
    "inventory timestamps",
    "organization fields",
    "operating system versions",
    "management state",
)
_APPS = (
    "application names",
    "bundle identifiers",
    "versions",
    "content hashes",
    "installation counts",
    "patch assessments",
    "release and observation timestamps",
)
_VULNS = ("vulnerability assessments", "finding identifiers", "corpus dates", "detection timestamps")
_RUNS = (
    "run identifiers",
    "connection and collection identifiers",
    "run timestamps",
    "run outcomes",
    "run counts",
    "run actor labels and email addresses",
    "run error messages",
)

_ATTRIBUTE_VALUES = ("attribute keys", "inventory field and extension attribute values", "device counts")
_ATTRIBUTE_REFUSALS = {
    403: "This attribute's values are not available to this connection. Value charts may be off for this extension "
    "attribute: an administrator checks Allow value charts for its definition under Devices > Attributes. Otherwise "
    "review this connection's scopes, roles and feature settings.",
    404: "The attribute was not found in this organization. Check its key with list_attributes; a quarantined or "
    "removed definition is not listed.",
}
_GROUPS = (
    "group identifiers and names",
    "connection identifiers",
    "site identifiers",
    "membership counts",
    "criteria counts",
    "definition change and departure timestamps",
)
_PLANS = ("patch plan identifiers and titles", "plan timestamps and revisions", "investigation status")

_SPECS = [
    ToolSpec(
        "get_instance_status",
        "Read the running build and stored update-check status. Does not run an update or assert fleet health.",
        Arguments,
        (Permission.SYSTEM_READ,),
        True,
        ("build version", "update status", "update-check timestamps and disclosed payload"),
        _instance_status,
    ),
    _route(
        "list_connections",
        "List configured Jamf connections by ID, name, provider, and active state. Credentials and URLs are omitted.",
        Paged,
        (Permission.CONNECTION_READ,),
        ("connection identifiers", "connection names", "provider", "active state"),
        "/api/mdm/connections",
        local_keys=("page", "page_size"),
        transform=_connections,
    ),
    ToolSpec(
        "list_devices",
        "Search current fleet devices with bounded pages. Dates require an ISO 8601 timezone. Departed Macs are opt-in. "
        "filevault lists the Macs reporting FileVault on or off. Macs reporting neither are not_reported, never off, and "
        "fileVaultNotReported counts them.",
        Devices,
        (Permission.DEVICE_READ,),
        True,
        (*_INVENTORY, "vulnerable application counts", "FileVault state"),
        _list_devices,
    ),
    _route(
        "list_vulnerable_devices",
        "List Macs carrying assessed findings or KEV findings. Missing assessment is a refusal, never an empty clean fleet. "
        "For a specific CVE, use get_vulnerability then list_application_devices with each returned build's hashes.",
        VulnerableDevices,
        (Permission.DEVICE_READ, Permission.VULN_READ),
        _INVENTORY + _VULNS,
        "/api/devices",
        query_names=_DEVICE_QUERY,
    ),
    ToolSpec(
        "get_device",
        "Read one device, by device_id or by name (its whole hostname or serial number), and one page each of its "
        "apps and extension attributes. Each array has explicit pagination; vulnerability assessment off or "
        "unknown_app must not be described as clean.",
        DeviceLookup,
        (Permission.DEVICE_READ, Permission.APP_READ, Permission.VULN_READ),
        True,
        _INVENTORY + _APPS + _VULNS + ("extension attribute names and values", "Jamf record URL"),
        _get_device,
    ),
    _route(
        "get_device_history",
        "Read the device's observation timeline, twelve points per page, with observed and collected timestamps.",
        DeviceHistory,
        (Permission.DEVICE_READ,),
        ("device identifier", "observation identifiers", "observation timestamps and kinds"),
        "/api/devices/{device_id}/history",
        path_keys=("device_id",),
    ),
    _route(
        "get_device_history_point",
        "Read recorded evidence at a point returned by get_device_history. Preserves missing-observation states; "
        "available historical fields are paged separately from the saved fields and summary. They are read at most "
        "1,000 at a time: choicesTotal counts all of them, and q keeps those whose label, identity or value contains it.",
        DeviceHistoryPoint,
        (Permission.DEVICE_READ, Permission.APP_READ, Permission.VULN_READ),
        _INVENTORY
        + _APPS
        + _VULNS
        + (
            "historical account, profile, certificate and extension attribute values",
            "historical file paths",
            "recorded inventory summary text, provider and model",
        ),
        "/api/devices/{device_id}/history/point",
        path_keys=("device_id",),
        local_keys=("page", "page_size"),
        transform=_history_point,
    ),
    _route(
        "list_attributes",
        "List the attribute registry: built-in inventory fields, extension attribute definitions and groups, each with "
        "the key the two attribute tools take, ordered by key. A departed definition stays listed and says so.",
        Paged,
        (Permission.DEVICE_READ,),
        (
            "attribute keys and labels",
            "extension attribute names",
            "group names",
            "connection identifiers",
            "change-tracking levels and settings",
        ),
        "/api/attributes",
        local_keys=("page", "page_size"),
        transform=_attributes,
    ),
    _route(
        "get_attribute_breakdown",
        "Count Macs by their current answer to one attribute, for the fleet or one connection. Integers and dates come "
        "as ranges unless exact=true. notReported and noValue are not zero. limit is how many of the most held values "
        "are ranked and how many rows a page holds; otherValues and otherDevices count the values no page holds. A "
        "pop-up attribute also lists each configured choice, so follow rowsPagination. An identifier or personal "
        "attribute (unique is true) has no rows by design: otherValues and otherDevices are null, and distinctCount "
        "says how many values are held.",
        AttributeBreakdown,
        (Permission.DEVICE_READ,),
        _ATTRIBUTE_VALUES,
        "/api/attributes/{key}/breakdown",
        path_keys=("key",),
        local_keys=("page",),
        transform=_breakdown,
        device_scope=True,
        refusals=_ATTRIBUTE_REFUSALS,
    ),
    _route(
        "get_attribute_history",
        "Read end-of-day counts for one attribute's twelve most held values over up to 365 UTC days, from the retained "
        "change log. reason says why the chart is missing or partial (not_chartable, not_tracked, muted, "
        "too_many_values, no_changes_recorded); a day with counts need not have had an edit.",
        AttributeHistory,
        (Permission.DEVICE_READ,),
        (*_ATTRIBUTE_VALUES, "daily device counts"),
        "/api/attributes/{key}/history",
        path_keys=("key",),
        device_scope=True,
        refusals=_ATTRIBUTE_REFUSALS,
    ),
    _route(
        "list_groups",
        "List Jamf computer groups with three membership counts each: members, notMembers and unknown. Unknown is a Mac "
        "whose group list is not complete, never a non-member. A group ID belongs to its connection.",
        Groups,
        (Permission.DEVICE_READ,),
        _GROUPS,
        "/api/groups",
        local_keys=("page", "page_size"),
        device_scope=True,
        transform=_groups,
    ),
    _route(
        "get_group",
        "Read one group's definition and membership counts, using mdmConnectionId and id from list_groups. Criteria "
        "are Jamf's own, paged with the dates the definition changed. Smart membership is as of each Mac's last "
        "inventory.",
        Group,
        (Permission.DEVICE_READ,),
        (*_GROUPS, "group criteria names and values", "attribute keys", "catalog status", "Jamf record URL"),
        "/api/groups/{connection_id}/{group_id}",
        path_keys=("connection_id", "group_id"),
        local_keys=("page", "page_size"),
        transform=_group,
        refusals={
            404: "The group was not found on that connection. Check both identifiers with list_groups. If Jamf denied "
            "a group catalog read, check the connection's group read privileges."
        },
    ),
    _route(
        "list_applications",
        "Search applications grouped across installed versions, each with its known findings by severity. Device "
        "counts are distinct Macs, not finding counts. An off or unknown_app assessment is not a clean result.",
        Search,
        # The route asks for app:read alone. Each application it lists carries its finding summary,
        # and a grant picks its scopes one by one, so this asks for vuln:read as well, the way
        # get_patch_plan does.
        (Permission.APP_READ, Permission.VULN_READ),
        (*_APPS, "vulnerability assessments", "corpus date and release"),
        "/api/applications",
        query_names=_PAGE_QUERY,
    ),
    _route(
        "get_application",
        "Read a bounded page of builds for an app_hash from list_applications, with patch and vulnerability evidence.",
        ApplicationDetail,
        (Permission.APP_READ, Permission.VULN_READ),
        _APPS + _VULNS,
        "/api/catalog",
        query_names={**_PAGE_QUERY, "app_hash": "appHash", "installed_only": "installedOnly"},
    ),
    _route(
        "list_application_devices",
        "List Macs carrying one application, optionally one exact build. Use appHash and versionHash from a "
        "get_vulnerability build to inspect that build's affected Macs; do not sum pages across builds as unique Macs.",
        ApplicationDevices,
        (Permission.DEVICE_READ, Permission.APP_READ),
        (*_INVENTORY, "application and build hashes", "vulnerable application counts"),
        "/api/devices",
        query_names={**_DEVICE_QUERY, "app_hash": "appHash", "version_hash": "versionHash"},
    ),
    _route(
        "search_catalog",
        "Search installed build evidence by exposure, severity, known exploitation, or patch payoff. Unknown and off "
        "assessments remain distinct from clean. Every result names its corpus date.",
        Catalog,
        (Permission.APP_READ, Permission.VULN_READ),
        _APPS + _VULNS,
        "/api/catalog",
        query_names={**_PAGE_QUERY, "app_hash": "appHash", "installed_only": "installedOnly", "findings": "vuln"},
    ),
    _route(
        "list_patch_plans",
        "List saved application patch plans, newest first, at most the 100 most recent. A plan is a proposal saved from "
        "inventory at one time; it does not show that anything was deployed. Reading one with get_patch_plan also needs "
        "the vulnerability scope.",
        Paged,
        (Permission.APP_READ, Permission.DEVICE_READ),
        (*_PLANS, "application names", "content hashes"),
        "/api/application-patch-plans",
        local_keys=("page", "page_size"),
        transform=_listed,
    ),
    _route(
        "get_patch_plan",
        "Read one saved patch plan: its device scope, the applications as they were at snapshot.asOf (paged), catalog "
        "options, open review items, rollout steps and review notes. Counts are the saved ones, not current. "
        "Investigation findings and AI review priorities are withheld, with the checksum computed over them; "
        "researchStatus says whether an investigation ran. Each catalog option's link and the organization's "
        "name are withheld too, and withheld lists all four. This read changes nothing: running with a "
        "researchStartedAt more than six minutes old is an investigation that stopped, which the app records as "
        "interrupted when the plan is next opened there.",
        PatchPlan,
        # The route asks for the first two. Each application in a plan carries the finding counts the
        # plan saved, and a grant picks its scopes one by one, so this asks for the third as well, the
        # way get_application does over a route that asks for app:read alone.
        (Permission.APP_READ, Permission.DEVICE_READ, Permission.VULN_READ),
        (
            *_APPS,
            *_PLANS,
            "plan author email address",
            "device scope conditions",
            "application filter conditions",
            "device counts",
            "connection identifiers and names",
            "inventory timestamps",
            "vulnerability assessments",
            "corpus date and release",
            "catalog sources and target versions",
            "review items and rollout steps",
            "operator review notes and reviewer email address",
        ),
        "/api/application-patch-plans/{plan_id}",
        path_keys=("plan_id",),
        local_keys=("page", "page_size"),
        transform=_patch_plan,
        refusals={404: "The patch plan was not found in this organization. Check its identifier with list_patch_plans."},
    ),
    _route(
        "list_patch_delay_apps",
        "List the apps LoonSec's patch-policy data covers, with each one's tracks and whether its public, Jamf and "
        "Fleet release dates can be walked. Use app and track in get_patch_delay_comparison. apps is null, not empty, "
        "while no data answers for this organization; feed.state says why.",
        Paged,
        (Permission.APP_READ,),
        (
            "patch-policy app identifiers and names",
            "bundle identifiers",
            "release tracks",
            "release-date source states",
            "patch-policy data state and dates",
        ),
        "/api/patch-policy/apps",
        local_keys=("page", "page_size"),
        transform=_patch_delay_apps,
    ),
    ToolSpec(
        "get_patch_delay_comparison",
        "Compare patch delays for one app track: a model of one Mac that installs each release 0, 1, 3, 7, 14, 30 or 60 "
        "days after it ships, or never, against the CVEs published in a two- or three-year window. It reads no "
        "devices and is not a measurement of this fleet. Every delay's totals are returned; stop adds that delay's "
        "daily series, installs and CVE intervals, and series_for and intervals_for name it. calendar=published "
        "counts from publication, complete from a verified record, and reference is the reference walk with the "
        "named policies. A named policy the data cannot run is in policy_refusals, and both names are null. CVE rows "
        "and the excluded CVEs in exclusions.cves are paged together, 25 by default and at most 50: follow "
        "cvesPagination and exclusions.cvesPagination. A list of versions under inputs.timeline shows its first 50, "
        "with <name>_total beside one that was cut.",
        PatchDelayComparison,
        (Permission.APP_READ,),
        True,
        (
            "patch-policy app and track identifiers",
            "release versions and dates",
            "catalog title identifiers",
            "CVE identifiers, severities and dates",
            "modelled exposure counts",
            "counting rules and exclusions",
        ),
        _patch_delay_comparison,
    ),
    _route(
        "get_vulnerability_status",
        "Read the corpus date answering for this organization. Null means no vulnerability answer, not zero findings.",
        Arguments,
        (Permission.VULN_READ,),
        ("corpus date",),
        "/api/vulnerabilities/status",
    ),
    _route(
        "get_vulnerability",
        "Find currently installed builds whose served assessment names a CVE or LoonVD finding ID. Builds are paged; "
        "truncatedBuilds is the source's coverage caveat, not this page's size. Drill into Macs with list_application_devices.",
        Vulnerability,
        (Permission.VULN_READ, Permission.APP_READ),
        _APPS + _VULNS,
        "/api/vulnerabilities/{finding_id}",
        path_keys=("finding_id",),
        local_keys=("page", "page_size"),
        transform=_vulnerability,
    ),
    _route(
        "list_changes",
        "Read observed fleet changes, newest first. q searches device identity. artifact searches the names of changed "
        "apps, accounts, profiles, groups and extension attributes, never fields: find a field change by section. "
        "since requires an ISO 8601 timezone.",
        Changes,
        (Permission.DEVICE_READ,),
        (*_INVENTORY, "change fields and values", "application and account names", "observation identifiers"),
        "/api/changes",
        query_names={**_PAGE_QUERY, "connection_id": "connectionId", "subject_id": "subjectId", "min_level": "minLevel"},
    ),
    _route(
        "list_alerts",
        "Read open alerts oldest first, or closed alert history with open_only=false. Does not dismiss alerts.",
        Alerts,
        (Permission.DEVICE_READ, Permission.APP_READ),
        _INVENTORY + _APPS + ("alert state and timestamps",),
        "/api/alerts",
        query_names={**_PAGE_QUERY, "open_only": "open"},
    ),
    _route(
        "list_runs",
        "Read recent inventory runs, newest first, optionally filtered by connection, status, or trigger.",
        Runs,
        (Permission.CONNECTION_READ,),
        _RUNS,
        "/api/runs",
        query_names={**_PAGE_QUERY, "connection_id": "connectionId"},
    ),
    _route(
        "get_run",
        "Read a run's current state using the job ID returned by start_inventory_sync. A running job is not complete.",
        RunID,
        (Permission.CONNECTION_READ,),
        _RUNS,
        "/api/runs/{job_id}",
        path_keys=("job_id",),
    ),
    _route(
        "get_run_log",
        "Read a bounded batch of operator log lines. Continue with nextAfter while hasMore is true; complete describes "
        "the run, so a completed run may still have unread lines.",
        RunLog,
        (Permission.CONNECTION_READ,),
        (*_RUNS, "operator log messages and fields"),
        "/api/runs/{job_id}/log",
        path_keys=("job_id",),
        local_keys=("page_size",),
        transform=_run_log,
    ),
    _route(
        "get_delivery_status",
        "Read held events, pending SIEM deliveries, dead letters, and retention deadlines. Does not send or retry anything.",
        Arguments,
        (Permission.DESTINATION_READ,),
        ("delivery queue counts", "queue age and retention", "delivery-blocking reason"),
        "/api/outbox",
    ),
    _route(
        "get_posture_registry",
        "Read posture metric definitions and absence semantics. A metric absent from a capture is not zero.",
        Arguments,
        (Permission.AUDIT_READ,),
        ("posture metric definitions",),
        "/api/posture/registry",
    ),
    _route(
        "get_posture",
        "Read recorded fleet metrics for one platform. Omit days and since for the latest capture, or supply exactly "
        "one window. Missing rows must not be filled with zeros.",
        Posture,
        (Permission.AUDIT_READ,),
        ("posture metric names and values", "capture timestamps", "run identifiers"),
        "/api/posture",
        query_names=_PAGE_QUERY,
    ),
    _route(
        "get_evidence_report",
        "Read observation-ledger evidence for one connection and time window. Defaults to the ninety days before its "
        "last collection. Interval rows are paged; global totals and all methodological caveats are retained. "
        "Pass the returned header window as start/as_of on later pages to keep the same reporting window.",
        Evidence,
        (Permission.AUDIT_READ, Permission.DEVICE_READ),
        (*_INVENTORY, "compliance rule observations", "evidence intervals", "evidence totals and limitations"),
        "/api/evidence/report",
        query_names={"connection_id": "connectionID", "as_of": "asOf"},
        local_keys=("page", "page_size"),
        transform=_evidence,
    ),
    _route(
        "refresh_device",
        "Refresh one Mac's inventory from its existing Jamf connection. Makes outbound Jamf requests and writes "
        "observations; does not deploy software or send a command to the Mac.",
        DeviceID,
        (Permission.DEVICE_READ, Permission.DEVICE_SYNC),
        ("device identifier", "run identifier", "refresh outcome", "inventory changes"),
        "/api/devices/{device_id}/refresh",
        method="POST",
        path_keys=("device_id",),
    ),
    _route(
        "start_inventory_sync",
        "Start an inventory sweep for an existing active connection. Returns jobId immediately; poll get_run/get_run_log. "
        "If a sweep is running, returns its jobId with started=false instead of starting another.",
        ConnectionID,
        (Permission.DEVICE_SYNC,),
        _RUNS,
        "/api/mdm/connections/{connection_id}/sync",
        method="POST",
        path_keys=("connection_id",),
    ),
    ToolSpec(
        "refresh_patch_catalog",
        "Refresh Jamf's public patch catalog, or Fleet's catalog when its feature is enabled. Performs outbound reads "
        "and updates cached assessments. Jamf's first refresh can take minutes; a timeout does not prove it did not run.",
        PatchCatalog,
        (Permission.PATCH_CATALOG_SYNC,),
        False,
        ("catalog source", "catalog refresh counts and outcome"),
        _patch_catalog,
    ),
]

TOOLS: dict[str, ToolSpec] = {spec.name: spec for spec in _SPECS}
