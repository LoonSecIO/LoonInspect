"""Jamf's observed group definitions and connection-local membership projection."""

from sqlalchemy import and_, case, func, null, select
from sqlalchemy.orm import aliased

from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP
from app.models.schema import DeviceGroupMembership, ObservationEntry, ObservationSection, ObservationSpan


def group_rows(*columns):
    span, section = ObservationSpan, ObservationSection
    return (
        select(*(columns or (span, section.body)))
        .select_from(span)
        .join(section, section.digest == span.section_digests[GROUP_DEFINITION_SECTION].astext)
        .where(span.subject_kind == SUBJECT_COMPUTER_GROUP, span.is_current, section.section == GROUP_DEFINITION_SECTION)
    )


def projection_join(devices):
    p = DeviceGroupMembership
    return devices.outerjoin(p, and_(p.mdm_connection_id == devices.c.mdm_connection_id, p.subject_id == devices.c.external_id))


def membership_answers(devices, connection, group):
    ids = DeviceGroupMembership.group_ids
    state = case((ids.is_(None), "unknown"), (ids.contains([group]), "in"), else_="not_in")
    return (
        select(devices.c.id, func.to_jsonb(state).label("answer"))
        .select_from(projection_join(devices))
        .where(devices.c.mdm_connection_id == connection)
    )


def membership_tracked(policy, group):
    return not policy.group_muted(group) and all(policy.entry_enabled("group_membership", op) for op in ("added", "removed"))


def membership_transitions(pop, same_subject, connection, group, recorded_spans=None):
    """Observed transitions without a recorded edit, including suppressed removals and aperture changes."""
    span, previous = ObservationSpan, aliased(ObservationSpan)
    section, entry = ObservationSection, ObservationEntry
    digest = span.section_digests["group_memberships"].astext
    was = previous.section_digests["group_memberships"].astext
    matching = select(func.array_agg(entry.digest)).where(entry.kind == "group_membership", entry.body["groupId"].astext == group)
    state = case((section.entry_digests.has_any(matching.scalar_subquery()), "in"), else_="not_in")
    states = select(section.digest, state.label("value")).where(section.section == "group_memberships").cte()
    old = states.alias()
    before, after = func.coalesce(old.c.value, "unknown"), func.coalesce(states.c.value, "unknown")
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
