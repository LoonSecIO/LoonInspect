"""End-of-day inventory counts over the retained change log, within today's device filter."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from itertools import groupby
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import and_, case, func, select

from app.changes.derive import load_policy
from app.core.attribute_breakdown import chart_policy
from app.core.attribute_values import current_answers
from app.core.config import settings
from app.core.device_scope import scoped_devices
from app.core.group_membership import (
    group_section_members,
    membership_tracked,
    membership_transitions,
    opposite_membership_span,
    valid_group_id,
)
from app.models.schema import DeviceChange, ObservationSpan
from app.observations.departure import departure_windows

DAY = timedelta(days=1)
Value = str | bool | int | float


class HistoryDay(BaseModel):
    day: date
    counts: list[int]
    total: int
    notReported: int
    noValue: int
    other: int


class History(BaseModel):
    since: date | None = None
    reason: Literal["not_chartable", "not_tracked", "muted", "too_many_values", "no_changes_recorded"] | None = None
    values: list[Value] = []
    days: list[HistoryDay] = []


def members(answer, ea):
    if answer is None:
        return None
    values = answer if isinstance(answer, list) else [answer]
    # Include type in the identity: Python treats False and 0 as the same dictionary key.
    distinct = frozenset(
        ("number" if type(v) in (int, float) else type(v).__name__, v) for v in values if v is not None and v != ""
    )
    return distinct if distinct or ea else None


def recorded(document, ea):
    if document is None:
        return None
    answer = (document.get("values") or []) if ea else document.get("value")
    return members(answer, ea)


def intervals(start, stop, current, edits, absences, ea):
    """Half-open runs of one answer. Clip them to the days this Jamf ID was present."""

    def present(lo, hi, answer):
        for gone, returned in absences:
            if gone >= hi:
                break
            if lo < gone:
                yield lo, gone, answer
            lo = max(lo, returned)
        if lo < hi:
            yield lo, hi, answer

    if start >= stop:
        return
    hi = stop - DAY
    held = members(current, ea)
    yield from present(hi, stop, held)
    for changed, rows in groupby(edits, key=lambda row: row.stamp.date()):
        if changed < start:
            held = recorded(next(rows).after, ea)
            break
        daily = list(rows)
        # The latest new value holds through silent days. Undo the earliest edit to reach the preceding day.
        yield from present(changed, hi, recorded(daily[0].after, ea))
        hi, held = changed, recorded(daily[-1].before, ea)
    yield from present(start, hi, held)


def chart(runs, start, stop, since, changed):
    # Rank values by device-days. Count a Mac only once in 'other', even when it holds several omitted values.
    weights = Counter()
    for (lo, hi, values), n in runs.items():
        for value in values or ():
            weights[value] += (hi - lo).days * n
    top = sorted(weights, key=lambda v: (-weights[v], v))[:12]
    indexes = {v: i for i, v in enumerate(top)}
    deltas = defaultdict(Counter)
    for (lo, hi, values), n in runs.items():
        columns = {"total"}
        if values is None:
            columns.add("notReported")
        elif not values:
            columns.add("noValue")
        else:
            columns.update(indexes.get(v, "other") for v in values)
        for col in columns:
            deltas[lo][col] += n
            deltas[hi][col] -= n
    rows, counts = [], Counter()
    day = start
    while day < stop:
        counts.update(deltas[day])
        buckets = [counts[i] for i in range(len(top))]
        coverage = {name: counts[name] for name in ("total", "other", "noValue", "notReported")}
        rows.append(HistoryDay(day=day, counts=buckets, **coverage))
        day += DAY
    reason = "too_many_values" if len(weights) > 12 else None if changed else "no_changes_recorded"
    return History(since=since, reason=reason, values=[v for _, v in top], days=rows)


def attribute_change_predicate(key):
    change = DeviceChange
    if key.startswith("field:"):
        section, field = key.removeprefix("field:").split(".", 1)
        return and_(change.section == section, change.field == field)
    kind, connection, identity = key.split(":", 2)
    source = change.mdm_connection_id == int(connection)
    if kind == "group":
        return and_(
            source,
            change.section == "group_memberships",
            change.entry_kind == "group_membership",
            valid_group_id(change.entry_identity["groupId"]),
            change.entry_identity["groupId"].astext == identity,
            change.change.in_(("added", "removed")),
        )
    return and_(
        source,
        change.section == "extension_attributes",
        change.entry_kind == "extension_attribute",
        change.entry_identity["definitionId"].astext == identity,
    )


async def history(db, key, scope, days):
    if not (await chart_policy(db, key))[0]:
        return History(reason="not_chartable")
    policy = await load_policy(db)
    ea = key.startswith("ea:")
    change = DeviceChange
    group = key.startswith("group:")
    if group:
        _, connection, gid = key.split(":", 2)
        if policy.group_muted(gid):
            return History(reason="muted")
        tracked = membership_tracked(policy, gid)
    elif ea:
        _, _, definition = key.split(":", 2)
        if policy.extension_attribute_muted(definition):
            return History(reason="muted")
        tracked = all(policy.entry_enabled("extension_attribute", op, "values") for op in ("added", "removed", "updated"))
    else:
        section, field = key.removeprefix("field:").split(".", 1)
        tracked = policy.field_enabled(section, field)
    if not tracked:
        return History(reason="not_tracked")

    now = datetime.now(UTC)
    span = ObservationSpan
    source = select(func.min(change.observed_at)).where(change.observed_at <= now)
    if group:
        source = select(func.min(span.first_observed_at)).where(
            span.mdm_connection_id == int(connection), span.subject_kind == "computer", span.first_observed_at <= now
        )
    earliest = await db.scalar(source)
    if earliest is None:
        return History(reason="no_changes_recorded")
    since = earliest.date()
    if retention := settings.change_log_retention_days:
        since = max(since, now.date() - DAY * retention)
    stop = now.date() + DAY
    start = max(since, stop - DAY * days)
    pop = scoped_devices(scope, now, include_historical=True)
    mac = pop.c

    def same_subject(table):
        return and_(
            table.mdm_connection_id == mac.mdm_connection_id,
            table.subject_id == mac.external_id,
            table.subject_kind == "computer",
        )

    if group:
        first_definition = await db.scalar(
            select(func.min(span.first_observed_at)).where(
                span.subject_kind == "computer_group", span.mdm_connection_id == int(connection), span.subject_id == gid
            )
        )
    first = (
        select(mac.id, func.min(span.first_observed_at).label("enrolled"))
        .join_from(pop, span, same_subject(span))
        .group_by(mac.id)
        .cte()
    )
    answers = current_answers(pop, key).subquery()
    fleet = (
        await db.execute(
            select(mac.mdm_connection_id, mac.external_id, first.c.enrolled, answers.c.answer).select_from(
                pop.join(first, first.c.id == mac.id).join(answers, answers.c.id == mac.id)
            )
        )
    ).all()
    edits = defaultdict(list)
    stamp = change.observed_at.label("stamp")
    before, after = change.old_value.label("before"), change.new_value.label("after")
    if group:
        added = change.change == "added"
        states = group_section_members(gid)
        opposite = case((states.c.member, "in"), (span.group_memberships_complete, "not_in"), else_="unknown")
        before = func.jsonb_build_object("value", case((added, opposite), else_="in")).label("before")
        after = func.jsonb_build_object("value", case((added, "in"), else_=opposite)).label("after")
    predicate = attribute_change_predicate(key)
    query = (
        select(mac.mdm_connection_id, mac.external_id, stamp, before, after)
        .join_from(pop, change, same_subject(change))
        .where(predicate)
    )
    cutoff = datetime.combine(start, time.min, UTC)
    identity, latest = mac.id, (stamp.desc(), change.id.desc())
    if group:
        # A raw ID can change JSON type while both observations still list the same group.
        recorded_edits = (
            query.outerjoin(span, span.id == opposite_membership_span())
            .outerjoin(states, states.c.digest == span.section_digests["group_memberships"].astext)
            .add_columns(mac.id, change.collected_at, case((opposite == "not_in", change.id)).label("edit_id"))
        )
        recorded_spans = select(change.span_id).where(predicate, change.span_id.is_not(None))
        observed = membership_transitions(pop, same_subject, int(connection), states, recorded_spans)
        events = recorded_edits.union_all(observed).subquery()
        query = select(events)
        identity, stamp = events.c.id, events.c.stamp
        latest = (stamp.desc(), events.c.collected_at.desc(), events.c.edit_id.desc().nulls_last())
    changed = False
    for row in await db.execute(query.where(stamp.between(cutoff, now)).order_by(*latest)):
        edits[row.mdm_connection_id, row.external_id].append(row)
        changed |= not group or row.edit_id is not None
    prior = query.where(stamp < cutoff).distinct(identity).order_by(identity, *latest)
    for row in await db.execute(prior):
        edits[row.mdm_connection_id, row.external_id].append(row)
    windows = {
        cid: await departure_windows(db, connection_id=cid, subject_kind="computer")
        for cid in {r.mdm_connection_id for r in fleet}
    }
    runs = Counter()
    for cid, subject, enrolled, current in fleet:
        absent = [(gone.date(), returned.date() if returned else stop) for gone, returned in windows[cid].get(subject, ())]
        for lo, hi, answer in intervals(max(enrolled.date(), start), stop, current, edits.get((cid, subject), ()), absent, ea):
            # A positive inventory answer is direct evidence even before the first catalog observation.
            if group and answer == members("not_in", False) and lo < first_definition.date():
                boundary = min(hi, first_definition.date())
                runs[lo, boundary, members("unknown", False)] += 1
                lo = boundary
            if lo < hi:
                runs[lo, hi, answer] += 1
    return chart(runs, start, stop, since, changed)
