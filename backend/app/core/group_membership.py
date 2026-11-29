"""Jamf's observed group definitions and connection-local membership projection."""

from sqlalchemy import and_, case, func, null, select
from sqlalchemy.orm import aliased

from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP
from app.models.schema import DeviceGroupMembership, ObservationEntry, ObservationSection, ObservationSpan


def group_rows():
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
    containing = (
        select(section.digest)
        .join_from(entry, section, section.entry_digests.has_key(entry.digest))
        .where(entry.kind == "group_membership", entry.body["groupId"].astext == group)
        .correlate(None)
    )
    state = case((section.id.is_(None), "unknown"), (digest.in_(containing), "in"), else_="not_in")
    subject = pop.c.mdm_connection_id, pop.c.external_id
    unknown = func.jsonb_build_object("value", "unknown")
    baseline = func.jsonb_build_object("value", state)
    return (
        select(*subject, span.first_observed_at, unknown, baseline, pop.c.id, span.first_collected_at, null())
        .join_from(pop, span, same_subject(span))
        .outerjoin(previous, previous.id == span.previous_id)
        .outerjoin(section, section.digest == digest)
        .where(span.mdm_connection_id == connection, digest.is_(None) != was.is_(None))
    )
