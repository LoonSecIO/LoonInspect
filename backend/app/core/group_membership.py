"""Jamf's observed group definitions and connection-local membership projection."""

from sqlalchemy import and_, case, func, null, select
from sqlalchemy.orm import aliased

from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP
from app.models.schema import DeviceGroupMembership, ObservationEntry, ObservationSection, ObservationSpan


def definitions():
    span, section = ObservationSpan, ObservationSection
    return (
        select(span, section.body)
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


def coverage_boundaries(pop, same_subject, connection, group):
    """Only aperture transitions: a covered section establishes a baseline, its loss establishes unknown."""
    span, previous = ObservationSpan, aliased(ObservationSpan)
    section, entry = ObservationSection, ObservationEntry
    digest = span.section_digests["group_memberships"].astext
    was = previous.section_digests["group_memberships"].astext
    member = (
        select(entry.id)
        .where(
            entry.kind == "group_membership", entry.body["groupId"].astext == group, section.entry_digests.has_key(entry.digest)
        )
        .correlate(section)
        .exists()
    )
    state = case((section.id.is_(None), "unknown"), (member, "in"), else_="not_in")
    return (
        select(
            pop.c.mdm_connection_id,
            pop.c.external_id,
            span.first_observed_at.label("stamp"),
            func.jsonb_build_object("value", "unknown").label("before"),
            func.jsonb_build_object("value", state).label("after"),
            pop.c.id,
            span.first_collected_at,
            null(),
        )
        .join_from(pop, span, same_subject(span))
        .outerjoin(previous, previous.id == span.previous_id)
        .outerjoin(section, section.digest == digest)
        .where(span.mdm_connection_id == connection, digest.is_(None) != was.is_(None))
    )
