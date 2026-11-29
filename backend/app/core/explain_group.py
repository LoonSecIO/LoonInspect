"""Observed group membership and criterion evidence. Jamf alone evaluates criteria."""

import json
from collections import defaultdict

from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from app.ai.explain_evidence import Fact, Reference
from app.changes.policy import EffectivePolicy
from app.core.attribute_registry import inventory_attributes, visible_definitions
from app.core.attribute_values import current_answers
from app.core.device_scope import scoped_devices
from app.core.device_scope_queries import prepare_scope
from app.core.explain_attribute import display_value, shareable_value
from app.core.group_membership import group_rows, membership_answers, membership_transitions
from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
from app.models.schema import DeviceChange, ObservationSection, ObservationSpan
from app.observations.departure import open_departures
from app.schemas.patch_plans import DeviceScope

FIELDS_BY_SOURCE = {
    "inventory": frozenset({"membership", "criterion_device_value"}),
    "change_log": frozenset({"membership_since"}),
    "definitions": frozenset({"membership_basis", "criteria_changed", "criterion_field"}),
}

# Jamf display names are not registry keys. An exact name outside this table must
# identify one visible EA on this connection or its value is unavailable.
CRITERION_FIELDS = {
    "Operating System Version": "field:operating_system.version",
    "Model Identifier": "field:hardware.modelIdentifier",
    "Computer Name": "field:general.name",
    "Serial Number": "field:hardware.serialNumber",
}


async def _since(db, pop, mac, conn, gid, state):
    change, span = DeviceChange, ObservationSpan
    row = await db.scalar(
        select(change)
        .filter_by(
            mdm_connection_id=conn,
            subject_kind="computer",
            subject_id=mac.external_id,
            section="group_memberships",
            entry_kind="group_membership",
        )
        .where(change.entry_identity["groupId"].astext == gid, change.change.in_(("added", "removed")))
        .order_by(change.observed_at.desc(), change.collected_at.desc(), change.id.desc())
        .limit(1)
    )
    if row and state == ("in" if row.change == "added" else "not_in"):

        def same_subject(table):
            return and_(
                table.mdm_connection_id == pop.c.mdm_connection_id,
                table.subject_id == pop.c.external_id,
                table.subject_kind == "computer",
            )

        boundaries = membership_transitions(pop, same_subject, conn, gid)
        latest = (
            await db.execute(
                boundaries.with_only_columns(span.id, span.first_observed_at, span.first_collected_at)
                .order_by(span.first_observed_at.desc(), span.first_collected_at.desc())
                .limit(1)
            )
        ).one_or_none()
        if (
            latest is None
            or latest.id == row.span_id
            or (latest.first_observed_at, latest.first_collected_at) < (row.observed_at, row.collected_at)
        ):
            return Fact(
                "membership_since",
                "Membership since",
                row.observed_at.isoformat(),
                Reference("change", str(row.id)),
                model_eligible=True,
            )
    return Fact("membership_since", "Membership since", "No confirming membership change recorded")


async def _criterion_facts(db, pop, conn, criteria, ref):
    if not criteria:
        return []
    span = ObservationSpan
    names = {item.get("name") for item in criteria if isinstance(item.get("name"), str)}
    candidates = defaultdict(list)
    rows = select(span.label, span.subject_id).where(
        span.is_current,
        span.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
        span.mdm_connection_id == conn,
        span.label.in_(names),
    )
    for label, definition in await db.execute(rows):
        candidates[label].append(definition)
    visible = set(
        await db.scalars(
            visible_definitions().with_only_columns(span.subject_id).where(span.mdm_connection_id == conn, span.label.in_(names))
        )
    )
    departed = await open_departures(db, subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION)
    builtin = {a.key: a for a in inventory_attributes(EffectivePolicy())}
    facts, answers = [], {}
    for position, item in enumerate(criteria, 1):
        name = item.get("name")
        name = name if isinstance(name, str) else ""
        ids = candidates[name]
        key = CRITERION_FIELDS.get(name) if not ids else None
        if name not in CRITERION_FIELDS and len(ids) == 1 and ids[0] in visible and (conn, ids[0]) not in departed:
            key = f"ea:{conn}:{ids[0]}"
        label = f"Criterion {position}"
        facts.append(Fact("criterion", label, json.dumps(item, ensure_ascii=False), ref))
        if key is None:
            facts.append(Fact("criterion_device_value", label + " · Mac", "Not collected", ref))
            continue
        if key not in answers:
            query = current_answers(pop, key).subquery()
            answers[key] = await db.scalar(select(query.c.answer))
        value = answers[key]
        target = Reference("attribute", key)
        facts.append(Fact("criterion_field", label + " · Field", name, target, model_eligible=key in builtin))
        shown = display_value(value, key.startswith("ea:") and value is not None)
        # Preserve the pairing in the model JSON, which deliberately drops reader labels.
        share = shareable_value(builtin.get(key), value)
        facts.append(
            Fact("criterion_device_value", label + " · Mac", f"{name}: {shown}" if share else shown, target, model_eligible=share)
        )
    return facts


async def group_facts(db, device_id, key, settings, device_scope):
    if "inventory" not in settings.sources:
        raise ValueError("inventory_disabled")
    scope = device_scope or DeviceScope()
    await prepare_scope(db, scope)
    selected = scoped_devices(scope)
    pop = select(selected).where(selected.c.id == device_id).subquery()
    mac = (await db.execute(select(pop))).one_or_none()
    kind, _, identity_key = key.partition(":")
    connection, separator, gid = identity_key.partition(":")
    if not mac or not separator or not gid or kind != "group" or connection != str(mac.mdm_connection_id):
        raise ValueError("group_subject_unavailable")
    conn = mac.mdm_connection_id
    span = ObservationSpan
    identity = (span.mdm_connection_id == conn, span.subject_id == gid, span.subject_kind == SUBJECT_COMPUTER_GROUP)
    if await db.scalar(select(span.id).where(*identity, span.is_current)) is None:
        raise ValueError("group_subject_unavailable")
    ref = Reference("group", key)
    answer = membership_answers(pop, conn, gid).subquery()
    state = await db.scalar(select(answer.c.answer))
    facts = [Fact("membership", "Membership at last inventory", state, ref, model_eligible=True)]
    if "change_log" in settings.sources:
        facts.append(await _since(db, pop, mac, conn, gid, state))
    if "definitions" in settings.sources:
        body = await db.scalar(group_rows(ObservationSection.body).where(*identity))
        if body is None:
            facts.append(Fact("definition_status", "Group definition", "Not collected", ref))
        else:
            static = body.get("smartGroup") is False
            basis = "Assigned by hand" if static else "Jamf smart group membership at last inventory"
            facts.append(Fact("membership_basis", "Membership basis", basis, ref, model_eligible=True))
            if not static:
                previous = aliased(span)
                old = aliased(ObservationSection)
                criteria = ObservationSection.body["criteria"]
                query = (
                    select(span.first_observed_at)
                    .join(previous, previous.id == span.previous_id)
                    .join(ObservationSection, ObservationSection.digest == span.section_digests[GROUP_DEFINITION_SECTION].astext)
                    .join(old, old.digest == previous.section_digests[GROUP_DEFINITION_SECTION].astext)
                    .where(*identity, criteria.is_distinct_from(old.body["criteria"]))
                    .order_by(span.first_observed_at.desc())
                )
                stamp = await db.scalar(query.limit(1))
                facts.append(
                    Fact(
                        "criteria_changed",
                        "Last criteria change",
                        stamp.isoformat() if stamp else "No recorded criteria change",
                        ref,
                        model_eligible=bool(stamp),
                    )
                )
                facts.extend(await _criterion_facts(db, pop, conn, body.get("criteria", []), ref))
    return facts
