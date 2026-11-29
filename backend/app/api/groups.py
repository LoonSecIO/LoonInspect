"""Census definitions and their three-way membership counts in the selected Mac population."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.smart_groups import group_definitions, ranked_groups
from app.core.auth import require
from app.core.device_scope import parse_scope, scoped_devices
from app.core.device_scope_queries import get_scope_snapshot_db, prepare_scope
from app.core.permissions import Permission
from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP
from app.models.schema import DeviceGroupMembership, ObservationSpan
from app.observations.departure import open_departures
from app.schemas.smart_groups import GroupList, GroupOut

router = APIRouter(tags=["groups"])


async def membership_counts(db, scope):
    devices = scoped_devices(scope)
    p = DeviceGroupMembership
    population = (
        select(devices.c.mdm_connection_id.label("connection"), p.group_ids)
        .select_from(
            devices.outerjoin(p, and_(p.mdm_connection_id == devices.c.mdm_connection_id, p.subject_id == devices.c.external_id))
        )
        .cte()
    )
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


@router.get("/api/groups", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def groups(
    device_scope: str | None = Query(None, alias="deviceScope", max_length=12000),
    db: AsyncSession = Depends(get_scope_snapshot_db),
) -> GroupList:
    scope = parse_scope(device_scope)
    await prepare_scope(db, scope)
    definitions = await group_definitions(db)
    departed = await open_departures(db, subject_kind=SUBJECT_COMPUTER_GROUP)
    ranked = await ranked_groups(db, [(s, b) for s, b in definitions if b.get("smartGroup") is not False], departed)
    ranks = {(r.mdm_connection_id, r.id): i for i, r in enumerate(ranked, 1)}
    totals, counts = await membership_counts(db, scope)

    span, previous = ObservationSpan, aliased(ObservationSpan)
    changes = (
        select(span.mdm_connection_id, span.subject_id, func.max(span.first_observed_at))
        .join(previous, previous.id == span.previous_id)
        .where(
            span.subject_kind == SUBJECT_COMPUTER_GROUP,
            span.section_digests[GROUP_DEFINITION_SECTION].astext.is_distinct_from(
                previous.section_digests[GROUP_DEFINITION_SECTION].astext
            ),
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
