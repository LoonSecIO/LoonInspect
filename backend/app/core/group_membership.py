"""Jamf's observed group definitions and connection-local membership projection."""

from sqlalchemy import and_, case, func, null, or_, select, true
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


def opposite_membership_span(change=DeviceChange):
    return case((change.change == "added", change.previous_span_id), else_=change.span_id)


def valid_group_id(gid):
    kind = func.jsonb_typeof(gid)
    return or_(
        and_(kind == "string", func.btrim(gid.astext) != ""),
        and_(kind == "number", gid.astext.regexp_match(r"^-?[0-9]+$")),
    )


def membership_edit_evidence(change=DeviceChange, *, use_inventory=True):
    """Qualify a retained add/remove using the entry's ID and the observation on its opposite side."""
    span, section, entry = ObservationSpan, ObservationSection, ObservationEntry
    gid = change.entry_identity["groupId"]
    membership_edit = and_(
        change.subject_kind == SUBJECT_COMPUTER,
        change.section == "group_memberships",
        change.entry_kind == "group_membership",
        change.change.in_(("added", "removed")),
    )
    evidence = "unverified_absence"
    if use_inventory:
        # The retained edit supplies one sighting. Check the *other* observation for the
        # same logical ID before interpreting coverage, including in pre-migration spans.
        digests = func.jsonb_array_elements_text(section.entry_digests).table_valued("value").render_derived()
        entry_id = entry.body["groupId"]
        listed = (
            select(1)
            .select_from(section)
            .join(digests, true())
            .join(entry, entry.digest == digests.c.value)
            .where(
                section.digest == span.section_digests["group_memberships"].astext,
                section.section == "group_memberships",
                entry.kind == "group_membership",
                valid_group_id(entry_id),
                entry_id.astext == gid.astext,
            )
            .correlate(span, change)
            .exists()
        )
        state = (
            select(_membership_state(listed, span.group_memberships_complete))
            .where(span.id == opposite_membership_span(change))
            .correlate(change)
            .scalar_subquery()
        )
        evidence = case({"in": "listed_both", "not_in": null()}, value=state, else_=evidence)
    return case((membership_edit, case((valid_group_id(gid).is_not(True), "unidentified"), else_=evidence)))


def membership_tracked(policy, group):
    return not policy.group_muted(group) and all(policy.entry_enabled("group_membership", op) for op in ("added", "removed"))


def group_section_members(group):
    section, entry = ObservationSection, ObservationEntry
    gid = entry.body["groupId"]
    matching = select(func.array_agg(entry.digest)).where(
        entry.kind == "group_membership", valid_group_id(gid), gid.astext == group
    )
    member = section.entry_digests.has_any(matching.scalar_subquery())
    return select(section.digest, member.label("member")).where(section.section == "group_memberships").cte()


def membership_transitions(pop, same_subject, connection, states, recorded_spans=None):
    """Observed transitions without a recorded edit, including suppressed removals and aperture changes."""
    span, previous = ObservationSpan, aliased(ObservationSpan)
    digest = span.section_digests["group_memberships"].astext
    was = previous.section_digests["group_memberships"].astext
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
