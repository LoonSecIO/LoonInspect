"""Serve device inventory, scope-filtered lists and CSV exports using app.core.device_scope and app.core.device_csv."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Annotated, Literal, NamedTuple, TypeVar
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.dependencies.utils import get_dependant
from fastapi.responses import StreamingResponse
from sqlalchemy import ARRAY, ColumnElement, Integer, Select, String, and_, any_, cast, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.catalog.service import title_names
from app.core.attribute_scope import device_answers, display_values, resolve_attributes
from app.core.audit import AuditAction, audit
from app.core.auth import Principal, current_principal, require
from app.core.config import settings
from app.core.database import get_db, get_vuln_read_db
from app.core.device_csv import encode_rows
from app.core.device_scope import parse_scope, scoped_devices
from app.core.device_scope_queries import (
    get_scope_snapshot_db,
    get_scope_vuln_read_db,
    prepare_scope,
    reported_versions_matching,
    require_jamf_connections,
)
from app.core.egress import BlockedBaseUrl, validate_mdm_base_url
from app.core.permissions import Permission
from app.core.runs import successful_device_sweep
from app.core.vuln import VulnCorpus
from app.core.vuln_answer import counted, served, stored_corpus
from app.core.vuln_library import earned_corpus, loaded_epoch_signature
from app.core.vuln_read import NO_ANSWER, assess, corpus_as_of, today, update_line
from app.core.vuln_targets import load_title_updates
from app.mdm.collections import RETIRED_NEEDS_CREDENTIALS
from app.mdm.device_refresh import DeviceRefreshError, refresh_device
from app.mdm.jamf.contract import SUBJECT_COMPUTER
from app.mdm.org_units import BUILDING, DEPARTMENT, OrgUnitNames, ids_for_name, load_names, name_for
from app.models.schema import Device, DeviceExtensionAttribute, InstalledApp, MdmConnection, ObservationSpan, Run
from app.observations.departure import gone_for_good, open_departures, retired_connections
from app.observations.read import device_observation
from app.schemas.catalog import CatalogTitleRef, VulnTitleUpdateOut
from app.schemas.devices import (
    DeviceDetailOut,
    DeviceListItemOut,
    DeviceListResponse,
    DeviceObservationOut,
    DeviceOut,
    DeviceVulnAppsOut,
    ExtensionAttributeFilter,
    VersionOperator,
)
from app.schemas.payload import MdmProvider

# Applied at router level rather than per route: every endpoint here reads device
# inventory, so a route added later inherits the requirement instead of needing it
# remembered.
router = APIRouter(
    prefix="/api/devices",
    tags=["devices"],
    dependencies=[Depends(require(Permission.DEVICE_READ))],
)

_DeviceOutT = TypeVar("_DeviceOutT", bound=DeviceOut)


def jamf_computer_url(base_url: str | None, external_id: str) -> str | None:
    """A record link from the device's own connection, never a credential-bearing URL."""
    return jamf_record_url(base_url, "computers.html", external_id, o="r")


def jamf_record_url(base_url: str | None, page: str, external_id: str, **params: str) -> str | None:
    if not base_url or not external_id:
        return None
    try:
        base = validate_mdm_base_url(base_url).rstrip("/")
    except BlockedBaseUrl:
        return None
    return f"{base}/{page}?{urlencode({'id': external_id, **params})}"


@router.post("/{device_id}/refresh", dependencies=[Depends(require(Permission.DEVICE_SYNC))])
async def update_device_from_jamf(
    device_id: int, principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
) -> dict:
    device = await db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    if device.mdm_provider == MdmProvider.addigy.value:
        raise HTTPException(
            status_code=409,
            detail="Updating one Addigy Mac is not available yet. Run the connection's device sweep on Settings › Connections.",
        )
    if device.mdm_provider != "jamf" or device.platform != "macos" or device.mdm_connection_id is None:
        raise HTTPException(status_code=409, detail="This device has no supported Jamf connection.")
    connection = await db.get(MdmConnection, device.mdm_connection_id)
    if connection is None or not connection.is_active:
        retired = connection is not None and connection.retired_at is not None
        detail = RETIRED_NEEDS_CREDENTIALS if retired else "The Jamf connection is unavailable or inactive."
        raise HTTPException(status_code=409, detail=detail)
    audit(AuditAction.DEVICE_REFRESH_REQUESTED, target_type="device", target_id=device_id, connection_id=connection.id)
    try:
        return await refresh_device(db, connection, device.external_id, actor_label=principal.account.email)
    except DeviceRefreshError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


# How many `ea` terms one request may carry, and how long each may be. The terms are folded into
# one predicate below, so the count no longer multiplies what Postgres plans; the cap keeps a
# request's work in proportion to what a person or a script asks, like the device scope's twenty
# conditions (`schemas/patch_plans.py`).
MAX_EA_TERMS = 20
MAX_EA_TERM_LENGTH = 1024


def _parse_ea_filters(ea: list[str] | None) -> list[ExtensionAttributeFilter]:
    """`ea=<definition id or name>:<value>`, repeated. A term with no colon asks only
    that the device carry the attribute, whatever its value."""
    if len(ea or []) > MAX_EA_TERMS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"At most {MAX_EA_TERMS} extension-attribute filters (ea) per request; this one has {len(ea or [])}. "
                "Drop some, or use a device scope (deviceScope)."
            ),
        )
    if any(len(item) > MAX_EA_TERM_LENGTH for item in ea or []):
        raise HTTPException(
            status_code=422,
            detail=f"An extension-attribute filter (ea) is longer than {MAX_EA_TERM_LENGTH} characters. Shorten the value.",
        )
    filters: list[ExtensionAttributeFilter] = []
    for item in ea or []:
        key, colon, value = item.partition(":")
        if not key:
            continue
        filters.append(ExtensionAttributeFilter(key=key, value=value if colon else None))
    return filters


def _ea_term(ea_filter: ExtensionAttributeFilter) -> ColumnElement[bool]:
    """One `ea` term as a predicate on a `device_extension_attributes` row. By definition id
    or by name (#197): the id is the identity a script can rely on across a rename, the name
    is what a person types."""
    term = or_(DeviceExtensionAttribute.definition_id == ea_filter.key, DeviceExtensionAttribute.name == ea_filter.key)
    if ea_filter.value is not None:
        # Containment, not equality: a multi-value EA matches on any of its elements.
        term = and_(term, DeviceExtensionAttribute.values.contains([ea_filter.value]))
    return term


async def _org_unit_where(db: AsyncSession, kind: str, column: ColumnElement[str | None], value: str) -> ColumnElement[bool]:
    """The department / building filter: a name in, the device rows out.

    Devices carry Jamf's ids, so the typed name is resolved to `(connection, id)` pairs
    first and matched as pairs — department 7 at one Jamf Pro instance is not
    department 7 at another, and matching the id alone would pull a second instance's
    unrelated department into the same answer.

    The raw id is accepted too. Resolving names needs the "Read Departments" /
    "Read Buildings" privilege, and where an API client lacks it the id is all anyone
    has — the filter should still work for them, rather than becoming the second
    version of the bug this replaced.
    """
    pairs = await ids_for_name(db, kind=kind, name=value)
    by_id = column == value
    if not pairs:
        return by_id
    return or_(tuple_(Device.mdm_connection_id, column).in_(pairs), by_id)


def _stamped(
    out: _DeviceOutT,
    device: Device,
    names: OrgUnitNames,
    departed: Mapping[tuple[int, str], datetime],
    retired: Mapping[int, datetime],
) -> _DeviceOutT:
    """Stamp the per-request lookups onto a serialized device: the resolved department and building,
    the census that first did not name this Mac (#183), and when its connection was retired. One dict
    lookup each against tables of tens of rows, rather than a join per device row."""
    connection_id = device.mdm_connection_id
    return out.model_copy(
        update={
            "building": name_for(names, connection_id=connection_id, kind=BUILDING, external_id=device.building_id),
            "department": name_for(names, connection_id=connection_id, kind=DEPARTMENT, external_id=device.department_id),
            "departed_at": departed.get((connection_id, device.external_id)) if connection_id is not None else None,
            "connection_retired_at": retired.get(connection_id) if connection_id is not None else None,
        }
    )


def _counted(band: str):
    """One count off a device's own copy of the answer — `vuln_answer.counted`, scoped to
    this table. NULL where the copy will not parse, which is the row the cell reads as
    `unknown_app` rather than raising."""
    return counted(InstalledApp.vuln_counts, band)


async def _vuln_apps(db: AsyncSession, device_ids: Sequence[int], *, epoch: str | None) -> dict[int, DeviceVulnAppsOut]:
    """Apps with findings, apps on KEV and apps outside the corpus — per device, in ONE
    grouped read bounded by the page's ids (the `_device_counts` shape, `app.api.catalog`),
    stamped onto the rows like the org-unit names and the departure census above. Never a
    query per row and never a count over the tenant: the fleet-wide totals are the night's
    tape (§4g, §7). **Apps, not findings** — two vulnerable builds is *2*, and a per-Mac sum
    of `counts.total` is a number nobody ruled.

    **The three buckets partition, and the unknowns are why.** *Served* is
    `vuln_answer.served`, the rule the cell obeys, so a copy from an epoch that has moved is
    outside the corpus here exactly as on the Mac's own page (§4f). The third count is
    `IS NOT TRUE` over that rule — never `NOT (…)`, since an unassessed row's assessment is
    NULL — widened by the copy whose counts will not parse. `total` decides readable, KEV
    included: a corrupted answer can carry a good `kev: 1` beside a `total` that is not a
    number, and counting it would report *0 with findings · 1 on KEV* for a row the cell
    reads as outside the corpus. An app falling out of all three would be §4a's silent zero.
    """
    if not device_ids:
        return {}
    covered = served(InstalledApp.vuln_assessment, InstalledApp.vuln_signature, epoch=epoch)
    total_findings = _counted("total")
    readable, outside = and_(covered, total_findings.is_not(None)), or_(covered.is_not(True), total_findings.is_(None))
    rows = await db.execute(
        select(
            InstalledApp.device_id,
            func.count().filter(and_(readable, total_findings > 0)),
            func.count().filter(and_(readable, _counted("kev") > 0)),
            func.count().filter(outside),
        )
        .where(InstalledApp.device_id.in_(device_ids))
        .group_by(InstalledApp.device_id)
    )
    return {
        device_id: DeviceVulnAppsOut(with_findings=findings, on_kev=kev, outside_corpus=outside)
        for device_id, findings, kev, outside in rows
    }


def _parse_version(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", value))


# The comparisons evaluated in Python over the SQL-filtered set (see the note at the end of
# `device_selection`). `eq` and `regex` are never among them: both are WHERE clauses.
_ORDERED_VERSION_OPERATORS = frozenset({VersionOperator.lt, VersionOperator.lte, VersionOperator.gt, VersionOperator.gte})

# The bound on every free-text filter of the list and its export, the one the MCP tools' text
# arguments carry (`app.mcp.tools.ShortText`). `q` is an ILIKE over two columns per row and a
# regex is compiled from `osVersion`, so the work a request asks for grows with these strings;
# 255 is longer than any hostname, serial, version or org-unit name Jamf reports.
FILTER_TEXT_MAX = 255


def _version_matches(device_version: str | None, operator: VersionOperator, value: str) -> bool:
    if device_version is None:
        return False

    device_tuple = _parse_version(device_version)
    target_tuple = _parse_version(value)

    if operator == VersionOperator.lt:
        return device_tuple < target_tuple
    if operator == VersionOperator.lte:
        return device_tuple <= target_tuple
    if operator == VersionOperator.gt:
        return device_tuple > target_tuple
    if operator == VersionOperator.gte:
        return device_tuple >= target_tuple

    return device_version == value


class DeviceSelection(NamedTuple):
    stmt: Select
    corpus: VulnCorpus
    epoch: str | None
    version: str | None
    operator: VersionOperator
    page: int
    page_size: int
    attribute_keys: set[str]


async def device_selection(
    db: AsyncSession = Depends(get_db),
    q: str | None = Query(default=None, max_length=FILTER_TEXT_MAX),
    os_version: str | None = Query(default=None, alias="osVersion", max_length=FILTER_TEXT_MAX),
    os_version_operator: VersionOperator = Query(
        default=VersionOperator.eq,
        alias="osVersionOperator",
        description=(
            "How `osVersion` is compared. `regex` reads it as a PostgreSQL regular expression, case-sensitive; "
            "an invalid one is refused (422), so is one the database would need too much memory to prepare, and "
            "one that runs past the database's time limit answers 408."
        ),
    ),
    site: str | None = Query(default=None, max_length=FILTER_TEXT_MAX),
    building: str | None = Query(default=None, max_length=FILTER_TEXT_MAX),
    department: str | None = Query(default=None, max_length=FILTER_TEXT_MAX),
    managed: bool | None = Query(default=None),
    supervised: bool | None = Query(default=None),
    platform: str | None = Query(default=None, max_length=16),
    last_check_in_after: datetime | None = Query(default=None, alias="lastCheckInAfter"),
    last_check_in_before: datetime | None = Query(default=None, alias="lastCheckInBefore"),
    last_inventory_after: datetime | None = Query(default=None, alias="lastInventoryAfter"),
    last_inventory_before: datetime | None = Query(default=None, alias="lastInventoryBefore"),
    mdm_connection_id: int | None = Query(default=None, alias="mdmConnectionId"),
    app_hash: str | None = Query(default=None, alias="appHash", max_length=32),
    version_hash: str | None = Query(default=None, alias="versionHash", max_length=32),
    ea: list[str] | None = Query(default=None, description="Repeated key:value extension-attribute filters"),
    # Macs carrying at least one app with findings, or one on CISA's KEV list (#535). SERVED,
    # not stored: a copy judged by an epoch that has moved is outside the corpus here too.
    vuln: Literal["findings", "kev"] | None = Query(default=None),
    include_departed: bool = Query(
        default=False,
        alias="includeDeparted",
        description=(
            "Also list Macs that left the fleet — absent from every clean census for seven days. "
            "Has no effect with `deviceScope`, which lists current Macs only."
        ),
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200, alias="pageSize"),
    device_scope: Annotated[
        str | None,
        Query(
            alias="deviceScope",
            max_length=12000,
            description=(
                "JSON device scope to intersect with the list filters. A scope lists current Macs only, "
                "whatever `includeDeparted` says."
            ),
        ),
    ] = None,
) -> DeviceSelection:
    attribute_keys = set()
    stmt = select(Device)
    if device_scope is not None:
        scope = parse_scope(device_scope)
        attribute_keys = set(await prepare_scope(db, scope))
        population = scoped_devices(scope)
        stmt = stmt.where(Device.id.in_(select(population.c.id)))
    elif not include_departed:
        # The default answer is the current fleet (#183), pushed into the WHERE clause rather
        # than filtered after paging, so `total` and page 2 are about the same population.
        stmt = stmt.where(~gone_for_good(Device.mdm_connection_id, Device.external_id, at=datetime.now(UTC)))

    if q:
        like = f"%{q}%"
        stmt = stmt.where((Device.hostname.ilike(like)) | (Device.serial_number.ilike(like)))
    if os_version and os_version_operator == VersionOperator.eq:
        stmt = stmt.where(Device.os_version == os_version)
    elif os_version and os_version_operator == VersionOperator.regex:
        # Matched by Postgres under a statement time limit, never by Python's `re` on the event
        # loop (`prepare_version_regex` says why), and once for the request, over the versions
        # reported rather than in each statement's WHERE clause. Case-sensitive, as `re.search` was.
        matching = await reported_versions_matching(db, os_version)
        stmt = stmt.where(Device.os_version == any_(cast(matching, ARRAY(String))))
    if site:
        stmt = stmt.where(Device.site == site)
    if (building or department) and mdm_connection_id is not None:
        if not 1 <= mdm_connection_id <= 2147483647:
            raise HTTPException(422, "Enter a valid Jamf connection ID for the department or building.")
        await require_jamf_connections(db, {mdm_connection_id})
    if building:
        stmt = stmt.where(await _org_unit_where(db, BUILDING, Device.building_id, building))
    if department:
        stmt = stmt.where(await _org_unit_where(db, DEPARTMENT, Device.department_id, department))
    if managed is not None:
        stmt = stmt.where(Device.managed == managed)
    if supervised is not None:
        stmt = stmt.where(Device.supervised == supervised)
    if platform is not None:
        stmt = stmt.where(Device.platform == platform)
    if last_check_in_after:
        stmt = stmt.where(Device.last_check_in >= last_check_in_after)
    if last_check_in_before:
        stmt = stmt.where(Device.last_check_in <= last_check_in_before)
    if last_inventory_after:
        stmt = stmt.where(Device.last_inventory_at >= last_inventory_after)
    if last_inventory_before:
        stmt = stmt.where(Device.last_inventory_at <= last_inventory_before)
    if mdm_connection_id is not None:
        stmt = stmt.where(Device.mdm_connection_id == mdm_connection_id)
    if app_hash or version_hash:
        # The carriers of one application or of one build (#299), in the idiom the EA
        # filter below uses, served by the indexes on installed_apps.app_hash and
        # version_hash. Both together narrow to one build of one app; the application
        # record page links here per row.
        carrying = select(InstalledApp.device_id)
        if app_hash:
            carrying = carrying.where(InstalledApp.app_hash == app_hash)
        if version_hash:
            carrying = carrying.where(InstalledApp.version_hash == version_hash)
        stmt = stmt.where(Device.id.in_(carrying))

    # One corpus object for the whole response (#535): the gate this filter is refused by,
    # the rule the rollup judges a copy against, and the stamp under the list — three reads
    # of a moving fact would let a column disagree with the header above it.
    corpus, epoch = await earned_corpus(db), loaded_epoch_signature()
    if vuln is not None:
        if corpus.as_of is None:
            # Refused, never empty: an empty page under `vuln=kev` reads as *no Mac carries
            # one*, which is §4a's failure written in a query string.
            raise HTTPException(status_code=409, detail=NO_ANSWER)
        # The carriers of a finding, in the idiom `versionHash` uses above — one semi-join
        # over this Mac's own copies, served by `ix_installed_apps_vuln_served`. `kev` keeps
        # the redundant `total > 0`: KEV findings are a subset, so it excludes nothing and
        # one predicate serves both.
        carrying = select(InstalledApp.device_id).where(
            served(InstalledApp.vuln_assessment, InstalledApp.vuln_signature, epoch=epoch),
            _counted("total") > 0,
        )
        if vuln == "kev":
            carrying = carrying.where(_counted("kev") > 0)
        stmt = stmt.where(Device.id.in_(carrying))

    if terms := [_ea_term(ea_filter) for ea_filter in _parse_ea_filters(ea)]:
        # Every term must hold for one of the Mac's attributes. One grouped read over the rows any
        # term matches, never a semi-join per term: Postgres plans N semi-joins by trying their
        # orders, and the memory that takes grows about eightfold each time N doubles, so a few
        # dozen terms in one URL could exhaust the database's memory.
        carrying = (
            select(DeviceExtensionAttribute.device_id)
            .where(or_(*terms))
            .group_by(DeviceExtensionAttribute.device_id)
            .having(and_(*(func.bool_or(term) for term in terms)))
        )
        stmt = stmt.where(Device.id.in_(carrying))

    # os_version is a free-text string, and comparing it as one misorders multi-digit
    # segments (e.g. "14.9" > "14.10"), so lt/lte/gt/gte are evaluated in Python
    # over the SQL-filtered set instead of pushed into the WHERE clause. Postgres could
    # express this natively — string_to_array(os_version, '.')::int[] compares
    # correctly and is indexable — but only for values that are strictly numeric dotted
    # segments, and MDM-reported versions are not reliably that ("14.5 (23F79)",
    # "10.15.7 Beta"). A cast that raises on one device's version string would take out
    # the whole page. Revisit if this list ever gets large enough for the in-Python
    # pass to matter. The eq case (the default) stays a normal indexed SQL filter, and
    # regex is a WHERE clause above: its cost is the caller's to choose, so it is not
    # spent on the event loop.
    version = os_version if os_version_operator in _ORDERED_VERSION_OPERATORS else None
    return DeviceSelection(
        stmt.order_by(Device.hostname, Device.id), corpus, epoch, version, os_version_operator, page, page_size, attribute_keys
    )


@router.get("", response_model=DeviceListResponse)
async def list_devices(
    db: AsyncSession = Depends(get_scope_vuln_read_db),
    selection: DeviceSelection = Depends(device_selection),
    with_attribute: Annotated[str | None, Query(alias="withAttribute", max_length=255)] = None,
):
    stmt, corpus, epoch, version, operator, page, page_size, keys = selection
    if with_attribute is not None and with_attribute not in keys:
        await resolve_attributes(db, {with_attribute})
    if version:
        result = await db.execute(stmt)
        matching = [device for device in result.scalars().all() if _version_matches(device.os_version, operator, version)]
        total = len(matching)
        start = (page - 1) * page_size
        devices = matching[start : start + page_size]
    else:
        count_result = await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
        total = count_result.scalar_one()

        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(stmt)
        devices = result.scalars().all()

    names = await load_names(db)
    departed = await open_departures(db, subject_kind=SUBJECT_COMPUTER)
    retired = await retired_connections(db)
    # Nothing answering, no column: the rollup is not computed, the rows carry no `vulnApps`
    # and `corpusAsOf` is null, which is how the page knows there is no column to render
    # rather than a row of zeros to explain away (§4a).
    rollup = {} if corpus.as_of is None else await _vuln_apps(db, [device.id for device in devices], epoch=epoch)
    values = {}
    if with_attribute is not None and devices:
        query = device_answers(with_attribute, [device.id for device in devices])
        values = {device_id: display_values(answer) for device_id, answer in await db.execute(query)}
    return DeviceListResponse(
        items=[
            _stamped(DeviceListItemOut.model_validate(device), device, names, departed, retired).model_copy(
                update={"vuln_apps": rollup.get(device.id), "attribute_values": values.get(device.id)}
            )
            for device in devices
        ],
        total=total,
        page=page,
        page_size=page_size,
        corpus_as_of=corpus_as_of(corpus),
    )


_CSV_BATCH = 256
_EXPORT_FILTER_KEYS = {p.alias for p in get_dependant(path="", call=device_selection).query_params} - {"page", "pageSize"}


async def _export_population(db: AsyncSession, selection: DeviceSelection, cap: int) -> tuple[int, set[int]]:
    stmt = selection.stmt.order_by(None).with_only_columns(Device.mdm_connection_id, Device.os_version)
    if not selection.version:
        stmt = stmt.limit(cap + 1)
    rows = await db.stream(stmt.execution_options(yield_per=_CSV_BATCH))
    count, connections = 0, set()
    try:
        async for connection, version in rows:
            if selection.version and not _version_matches(version, selection.operator, selection.version):
                continue
            count += 1
            if count > cap:
                break
            if connection is not None:
                connections.add(connection)
    finally:
        await rows.close()
    return count, connections


async def _sweep_checkpoints(db: AsyncSession, connections: set[int]) -> dict[str, str | None]:
    checkpoints = dict.fromkeys(str(connection) for connection in sorted(connections))
    if connections:
        rows = await db.execute(
            select(Run.mdm_connection_id, Run.id)
            .where(
                Run.mdm_connection_id == any_(cast(list(connections), ARRAY(Integer))),
                successful_device_sweep(),
                Run.finished_at.is_not(None),
            )
            .distinct(Run.mdm_connection_id)
            .order_by(Run.mdm_connection_id, Run.finished_at.desc(), Run.id.desc())
        )
        checkpoints.update((str(connection), str(run)) for connection, run in rows)
    return checkpoints


@router.get(
    "/export.csv", response_class=StreamingResponse, responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}}
)
async def export_devices(
    request: Request, db: AsyncSession = Depends(get_scope_snapshot_db), selection: DeviceSelection = Depends(device_selection)
):
    """Download every matching device. Pagination controls only the interactive list."""
    cap = settings.device_export_row_cap
    count, connections = await _export_population(db, selection, cap)
    if count > cap:
        raise HTTPException(
            413, f"The export exceeds {cap} devices. Narrow the device filter by connection, site, or department and retry."
        )
    names = await load_names(db)
    span = ObservationSpan
    stmt = (
        selection.stmt.add_columns(span.udid, MdmConnection.name)
        .outerjoin(MdmConnection, Device.mdm_connection_id == MdmConnection.id)
        .outerjoin(
            span,
            and_(
                Device.platform == "macos",
                span.is_current,
                span.subject_kind == SUBJECT_COMPUTER,
                span.mdm_connection_id == Device.mdm_connection_id,
                span.subject_id == Device.external_id,
            ),
        )
    )

    async def chunks():
        yield (
            "Hostname,Serial number,OS version,Site,Department,Managed,Supervised,Last check-in,"
            "Apps with findings,Apps on KEV,Apps outside corpus,UDID,Jamf ID,Connection\r\n"
        )
        result = await db.stream(stmt.execution_options(yield_per=_CSV_BATCH))
        try:
            async for batch in result.partitions(_CSV_BATCH):
                rows = [
                    (d, udid, connection)
                    for d, udid, connection in batch
                    if not selection.version or _version_matches(d.os_version, selection.operator, selection.version)
                ]
                counts = await _vuln_apps(db, [d.id for d, _, _ in rows], epoch=selection.epoch) if selection.corpus.as_of else {}
                output = []
                for d, udid, connection in rows:
                    apps = counts.get(d.id)
                    department = name_for(names, connection_id=d.mdm_connection_id, kind=DEPARTMENT, external_id=d.department_id)
                    output.append(
                        [
                            d.hostname,
                            d.serial_number,
                            d.os_version,
                            d.site,
                            department,
                            d.managed,
                            d.supervised,
                            d.last_check_in.isoformat() if d.last_check_in else None,
                            apps.with_findings if apps else None,
                            apps.on_kev if apps else None,
                            apps.outside_corpus if apps else None,
                            udid,
                            d.external_id if d.mdm_provider == "jamf" else None,
                            connection,
                        ]
                    )
                if output:
                    yield encode_rows(output)
        finally:
            await result.close()

    filters = {key: request.query_params.getlist(key) for key in _EXPORT_FILTER_KEYS if key in request.query_params}
    at = datetime.now(UTC)
    checkpoints = await _sweep_checkpoints(db, connections)
    checkpoint = "multiple" if len(connections) > 1 else next(iter(checkpoints.values()), None) or "none"
    filename = f"devices_{at:%Y%m%dT%H%M%SZ}_{checkpoint}.csv"
    audit(
        AuditAction.DEVICE_EXPORTED,
        row_count=count,
        filters=filters,
        exported_at=at.isoformat(),
        checkpoints=checkpoints,
        filename=filename,
    )
    return StreamingResponse(
        chunks(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


def _assessed(
    out: DeviceDetailOut,
    rows: Sequence[InstalledApp],
    *,
    corpus: VulnCorpus,
    title_updates: Mapping[tuple[str, str], list[VulnTitleUpdateOut]] | None = None,
) -> DeviceDetailOut:
    """LoonInspect's own answer for each of this device's apps, and the stamp it came from
    (#251, `docs/vulnerabilities.md` §4a).

    The answer is **read off the rows**, never derived here (#381): the local join ran once
    per distinct build at judge time, so a device page with 250 apps issues no per-app
    lookup of any kind. `stored_corpus` turns the rows this response already loaded into
    the same two-member seam `vuln_block` has always been asked, so a person reading this
    response and a person reading the Splunk event still see the same three words. Under
    the corpus every container ships today (`NO_CORPUS`) it is one `is None` and no per-row
    work at all.

    The corpus is a parameter rather than a call here because reading it now costs one
    query — this tenant's data-sharing tier (#248, §8) — and that question is asked once
    per response, above, not once per app.

    Rows are paired by id rather than by position: `model_validate` does preserve list
    order, but `selectinload` does not promise one, and pairing a `vuln` block with the
    wrong app is the kind of wrong that looks right.
    """
    as_of = today()
    by_id = {row.id: row for row in rows}
    stored = stored_corpus(corpus, rows)
    return out.model_copy(
        update={
            # The stamp stays the corpus's own, not the stored answer's: `corpusAsOf` names
            # the epoch answering now, which is exactly why an answer judged against a
            # different one is not served under it.
            "corpus_as_of": corpus_as_of(corpus),
            "apps": [
                app.model_copy(
                    update={
                        "vuln": assess(stored, by_id[app.id], as_of=as_of),
                        # And what updating would do to it (#482), off the same row.
                        "vuln_update": update_line(by_id[app.id], corpus=stored),
                        "vuln_updates": (title_updates or {}).get((out.platform, app.version_hash), []),
                    }
                )
                for app in out.apps
            ],
        }
    )


def _titled(out: DeviceDetailOut, names: dict[str, str]) -> DeviceDetailOut:
    """The matched titles by name on every app (#313), from one read of the global catalog
    for the whole page — `title_names` in `app.catalog.service` says why per request.

    A title the read could not name is left out of `jamf_titles` and stays on
    `jamf_title_ids`: the page then knows it has an unnamed title rather than a shorter
    match, and never prints an id as if it were a name.
    """
    return out.model_copy(
        update={
            "apps": [
                app.model_copy(
                    update={
                        "jamf_titles": [
                            CatalogTitleRef(id=title_id, name=names[title_id])
                            for title_id in (app.jamf_title_ids or [])
                            if title_id in names
                        ]
                    }
                )
                for app in out.apps
            ]
        }
    )


@router.get("/{device_id}/observation", response_model=DeviceObservationOut)
async def get_device_observation(device_id: int, db: AsyncSession = Depends(get_db)) -> DeviceObservationOut:
    """What the ledger currently holds for one Mac, by section, with the four-state
    absence vocabulary explicit (#368): present, empty, not observed, outside the
    aperture. Groups ride beside the sections, named from their own spans and marked when
    departed. Its own endpoint rather than a bigger device payload: the detail read stays
    two cheap selects and flat in fleet size, and this read — up to fourteen digest
    lookups and their bodies — is lazy on the page. Gated like the device."""
    device = await db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return DeviceObservationOut.model_validate(await device_observation(db, device))


@router.get("/{device_id}", response_model=DeviceDetailOut)
async def get_device(device_id: int, db: AsyncSession = Depends(get_vuln_read_db)) -> DeviceDetailOut:
    result = await db.execute(
        select(Device).where(Device.id == device_id).options(selectinload(Device.apps), selectinload(Device.extension_attributes))
    )
    device = result.scalar_one_or_none()
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    departed = await open_departures(db, subject_kind=SUBJECT_COMPUTER)
    # One read for both: this page's statements are counted (`tests/test_vuln_answer_db.py`).
    found = await db.execute(
        select(MdmConnection.base_url, MdmConnection.retired_at).where(MdmConnection.id == device.mdm_connection_id)
    )
    base_url, retired_at = found.one_or_none() or (None, None)
    retired = {} if retired_at is None else {device.mdm_connection_id: retired_at}
    detail = _stamped(DeviceDetailOut.model_validate(device), device, await load_names(db), departed, retired)
    if device.mdm_provider == "jamf" and device.platform == "macos":
        detail.jamf_url = jamf_computer_url(base_url, device.external_id)
    # One read of this tenant's data-sharing tier for the whole response, not one per app:
    # the corpus a tenant has earned is a per-tenant fact and the gate reads it here
    # (#248, docs/vulnerabilities.md §8).
    corpus = await earned_corpus(db)
    targets = await load_title_updates(db, device.apps, corpus=corpus, platform=device.platform)
    assessed = _assessed(detail, device.apps, corpus=corpus, title_updates=targets)
    # One read of the global catalog for every title this Mac's apps matched (#313): the
    # names a person can read, beside the ids the rows store.
    return _titled(assessed, await title_names(db, (title_id for app in device.apps for title_id in (app.jamf_title_ids or []))))
