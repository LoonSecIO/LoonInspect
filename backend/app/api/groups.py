"""Census definitions and their three-way membership counts in the selected Mac population."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.devices import jamf_record_url
from app.api.smart_groups import group_definitions, ranked_groups
from app.changes.policy import FIELD_RULES
from app.core.attribute_registry import visible_definitions
from app.core.auth import require
from app.core.device_scope import parse_scope, scoped_devices
from app.core.device_scope_queries import get_scope_snapshot_db, prepare_scope
from app.core.group_membership import group_rows, membership_answers, projection_join
from app.core.permissions import Permission
from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP
from app.models.schema import DeviceGroupMembership, MdmConnection, ObservationSpan
from app.observations.departure import open_departures
from app.schemas.smart_groups import GroupDetail, GroupList, GroupOut

router = APIRouter(tags=["groups"])


async def membership_counts(db, scope):
    devices = scoped_devices(scope)
    p = DeviceGroupMembership
    population = select(devices.c.mdm_connection_id.label("connection"), p.group_ids).select_from(projection_join(devices)).cte()
    totals = (
        select(population.c.connection, func.count().label("total"), func.count(population.c.group_ids).label("known"))
        .group_by(population.c.connection)
        .subquery()
    )
    expanded = select(population.c.connection, func.unnest(population.c.group_ids).label("gid")).subquery()
    counts = (
        select(expanded.c.connection, expanded.c.gid, func.count().label("members"))
        .group_by(expanded.c.connection, expanded.c.gid)
        .subquery()
    )
    rows = select(totals, counts.c.gid, counts.c.members).outerjoin(counts, counts.c.connection == totals.c.connection)
    populations, members = {}, {}
    for conn, total, known, gid, count in await db.execute(rows):
        populations[conn] = total, known
        if gid is not None:
            members[conn, gid] = count
    return populations, members


def definition_changed(span, previous):
    current = span.section_digests[GROUP_DEFINITION_SECTION].astext
    return current.is_distinct_from(previous.section_digests[GROUP_DEFINITION_SECTION].astext)


@router.get("/api/groups", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def groups(
    device_scope: str | None = Query(None, alias="deviceScope", max_length=12000),
    db: AsyncSession = Depends(get_scope_snapshot_db),
) -> GroupList:
    scope = parse_scope(device_scope)
    await prepare_scope(db, scope)
    definitions = await group_definitions(db)
    departed = await open_departures(db, subject_kind=SUBJECT_COMPUTER_GROUP)
    ranked = await ranked_groups(db, definitions, departed)
    ranks = {(r.mdm_connection_id, r.id): i for i, r in enumerate(ranked, 1)}
    totals, counts = await membership_counts(db, scope)

    span, previous = ObservationSpan, aliased(ObservationSpan)
    changes = (
        select(span.mdm_connection_id, span.subject_id, func.max(span.first_observed_at))
        .join(previous, previous.id == span.previous_id)
        .where(
            span.subject_kind == SUBJECT_COMPUTER_GROUP,
            definition_changed(span, previous),
        )
        .group_by(span.mdm_connection_id, span.subject_id)
    )
    last_change = {(conn, gid): stamp for conn, gid, stamp in await db.execute(changes)}
    items = []
    for span, body in definitions:
        conn = span.mdm_connection_id
        if scope.connection_id is not None and conn != scope.connection_id:
            continue
        key = (conn, span.subject_id)
        total, known = totals.get(conn, (0, 0))
        members = counts.get(key, 0)
        items.append(
            GroupOut(
                mdm_connection_id=conn,
                id=span.subject_id,
                name=span.label or body.get("name"),
                smart_group=body.get("smartGroup") is not False,
                site_id=str(body["siteId"]) if body.get("siteId") is not None else None,
                members=members,
                not_members=known - members,
                unknown=total - known,
                criteria_count=len(body.get("criteria", [])),
                last_definition_change=last_change.get(key),
                departed_at=departed.get(key),
                cost_rank=ranks.get(key),
            )
        )
    items.sort(key=lambda row: (row.name or "", row.mdm_connection_id, row.id))
    return GroupList(items=items, total=len(items))


@router.get(
    "/api/groups/{connection_id}/{group_id}",
    dependencies=[Depends(require(Permission.DEVICE_READ))],
    response_model_exclude_unset=True,
)
async def group_detail(
    connection_id: int,
    group_id: str,
    device_scope: str | None = Query(None, alias="deviceScope", max_length=12000),
    db: AsyncSession = Depends(get_scope_snapshot_db),
) -> GroupDetail:
    scope = parse_scope(device_scope)
    await prepare_scope(db, scope)
    span = ObservationSpan
    lookup = connection_id if 0 < connection_id <= 2147483647 else None
    identity = (span.mdm_connection_id == lookup, span.subject_id == group_id)
    connection = (
        await db.execute(select(MdmConnection.base_url, MdmConnection.group_catalog_status).where(MdmConnection.id == lookup))
    ).one_or_none()
    status = (connection.group_catalog_status or {}) if connection else {}
    definition = (await db.execute(group_rows().where(*identity))).one_or_none() if connection else None
    if definition is None:
        if "denied" in status.values():
            raise HTTPException(
                404, "Group unavailable. Jamf denied a group catalog read. Check the connection's group read privileges."
            )
        raise HTTPException(404, "Group unavailable. Check the connection, group ID and catalog collection.")
    current, body = definition
    answers = membership_answers(scoped_devices(scope), connection_id, group_id).subquery()
    counts = dict((await db.execute(select(answers.c.answer, func.count()).group_by(answers.c.answer))).all())
    previous = aliased(span)
    revisions = (
        select(span.first_observed_at)
        .join(previous, previous.id == span.previous_id)
        .where(*identity, span.subject_kind == SUBJECT_COMPUTER_GROUP, definition_changed(span, previous))
    )
    dates = await db.scalars(revisions.order_by(span.first_observed_at.desc()))
    departed = await open_departures(db, subject_kind=SUBJECT_COMPUTER_GROUP)
    smart = body.get("smartGroup") is not False
    criteria = body.get("criteria", []) if smart else []
    names = {item.get("name") for item in criteria if isinstance(item.get("name"), str)}
    names.difference_update(rule.label for rule in FIELD_RULES)
    links = {}
    if names:
        eligible = visible_definitions().with_only_columns(span.id).correlate(None)
        rows = select(span.label, span.subject_id, span.id.in_(eligible)).where(
            span.is_current,
            span.subject_kind == "extension_attribute_definition",
            span.mdm_connection_id == connection_id,
            span.label.in_(names),
        )
        absent = await open_departures(db, subject_kind="extension_attribute_definition")
        for name, identity, visible in await db.execute(rows):
            links[name] = (
                f"ea:{connection_id}:{identity}"
                if name not in links and visible and "/" not in identity and (connection_id, identity) not in absent
                else None
            )
    kind = "smart" if smart else "static"
    return GroupDetail(
        jamf_url=jamf_record_url(connection.base_url, f"{kind}ComputerGroups.html", group_id) if connection else None,
        catalog_status=status.get(kind),
        criterion_attributes={name: key for name, key in links.items() if key},
        mdm_connection_id=connection_id,
        id=group_id,
        name=current.label or body.get("name"),
        kind=kind,
        site_id=str(body["siteId"]) if body.get("siteId") is not None else None,
        criteria=criteria,
        membership_basis="last_inventory" if smart else "manual_assignment",
        definition_changes=list(dates),
        departed_at=departed.get((connection_id, group_id)),
        attribute_key=f"group:{connection_id}:{group_id}",
        members=counts.get("in", 0),
        not_members=counts.get("not_in", 0),
        unknown=counts.get("unknown", 0),
    )
