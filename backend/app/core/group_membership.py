"""Jamf's observed group definitions and connection-local membership projection."""

from sqlalchemy import and_, case, func, null, or_, select
from sqlalchemy.orm import aliased

from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER, SUBJECT_COMPUTER_GROUP
from app.models.schema import DeviceChange, DeviceGroupMembership, ObservationEntry, ObservationSection, ObservationSpan


def group_rows(*columns):
    span, section = ObservationSpan, ObservationSection
    return (
        select(*(columns or (span, section.body)))
        .select_from(span)
        .join(section, section.digest == span.section_digests[GROUP_DEFINITION_SECTION].astext)
        .where(span.subject_kind == SUBJECT_COMPUTER_GROUP, span.is_current, section.section == GROUP_DEFINITION_SECTION)
    )


def current_memberships():
    p, span = DeviceGroupMembership, ObservationSpan
    return (
        select(p.mdm_connection_id, p.subject_id, p.group_ids, span.group_memberships_complete.label("complete"))
        .join(span, and_(span.mdm_connection_id == p.mdm_connection_id, span.subject_id == p.subject_id))
        .where(span.subject_kind == SUBJECT_COMPUTER, span.is_current)
        .subquery()
    )


def projection_join(devices, memberships):
    p = memberships.c
    return devices.outerjoin(
        memberships, and_(p.mdm_connection_id == devices.c.mdm_connection_id, p.subject_id == devices.c.external_id)
    )


def _membership_state(member, complete):
    return case((member, "in"), (complete, "not_in"), else_="unknown")


def membership_answers(devices, connection, group):
    memberships = current_memberships()
    state = _membership_state(memberships.c.group_ids.contains([group]), memberships.c.complete)
    return (
        select(devices.c.id, func.to_jsonb(state).label("answer"))
        .select_from(projection_join(devices, memberships))
        .where(devices.c.mdm_connection_id == connection)
    )


def membership_absent_span():
    return case((DeviceChange.change == "added", DeviceChange.previous_span_id), else_=DeviceChange.span_id)


def membership_unknown_side(*, use_inventory=True):
    """Which side of a retained group edit lacks evidence of absence, if either."""
    change = DeviceChange
    membership_edit = and_(
        change.subject_kind == SUBJECT_COMPUTER,
        change.section == "group_memberships",
        change.entry_kind == "group_membership",
        change.change.in_(("added", "removed")),
    )
    side = case((change.change == "added", "previous"), else_="current")
    if use_inventory:
        complete = (
            select(ObservationSpan.id)
            .where(ObservationSpan.id == membership_absent_span(), ObservationSpan.group_memberships_complete.is_(True))
            .correlate(change)
            .exists()
        )
        side = case((~complete, side))
    return case((membership_edit, side))


def membership_tracked(policy, group):
    return not policy.group_muted(group) and all(policy.entry_enabled("group_membership", op) for op in ("added", "removed"))


def membership_transitions(pop, same_subject, connection, group, recorded_spans=None):
    """Observed transitions without a recorded edit, including suppressed removals and aperture changes."""
    span, previous = ObservationSpan, aliased(ObservationSpan)
    section, entry = ObservationSection, ObservationEntry
    digest = span.section_digests["group_memberships"].astext
    was = previous.section_digests["group_memberships"].astext
    gid = entry.body["groupId"]
    gid_type = func.jsonb_typeof(gid)
    matching = select(func.array_agg(entry.digest)).where(
        entry.kind == "group_membership",
        gid.astext == group,
        or_(gid_type == "string", and_(gid_type == "number", gid.astext.regexp_match(r"^-?[0-9]+$"))),
    )
    member = section.entry_digests.has_any(matching.scalar_subquery())
    states = select(section.digest, member.label("member")).where(section.section == "group_memberships").cte()
    old = states.alias()
    before = _membership_state(old.c.member, previous.group_memberships_complete)
    after = _membership_state(states.c.member, span.group_memberships_complete)
    subject = pop.c.mdm_connection_id, pop.c.external_id
    values = func.jsonb_build_object("value", before), func.jsonb_build_object("value", after)
    transitions = (
        select(*subject, span.first_observed_at, *values, pop.c.id, span.first_collected_at, null())
        .join_from(pop, span, same_subject(span))
        .outerjoin(previous, previous.id == span.previous_id)
        .outerjoin(states, states.c.digest == digest)
        .outerjoin(old, old.c.digest == was)
        .where(span.mdm_connection_id == connection, before != after)
    )
    return transitions if recorded_spans is None else transitions.where(span.id.not_in(recorded_spans))
