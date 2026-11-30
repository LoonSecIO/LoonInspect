"""Tenant-scoped reads for the Explain change kind. The AI layer receives only facts."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, case, distinct, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.ai.explain_evidence import Fact, Reference
from app.changes.derive import SCRIPT_FIELD
from app.changes.policy import ENTRY_RULES_BY_KIND, FIELD_RULES_BY_KEY, LEVELS
from app.core.group_membership import membership_edit_evidence
from app.core.runs import TRIGGER_MANUAL, TRIGGER_SWEEP, TRIGGER_WEBHOOK
from app.mdm.jamf.contract import DEFINITION_SCRIPT_DIGEST, SUBJECT_COMPUTER, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
from app.models.schema import DeviceChange as Change
from app.models.schema import ObservationSpan

OS_VERSION = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){0,3}")
RELATED_LIMIT = 10
FIELDS_BY_SOURCE = {
    "change_log": frozenset({"what", "operation", "level", "old", "new", "current", "trigger", "related", "other_macs"}),
    "inventory": frozenset({"previous", "clock"}),
    "definitions": frozenset({"definition_change"}),
}


def _values(row):
    """Only validated posture scalars can leave. Entries, arbitrary JSON and custom EAs are reader-only."""
    for name, raw in (("old", row.old_value), ("new", row.new_value)):
        if raw is None:
            continue
        value = raw["value"] if isinstance(raw, dict) and raw.keys() == {"value"} else raw
        safe = False
        if (row.section, row.field) == ("operating_system", "version") and isinstance(value, str):
            safe = OS_VERSION.fullmatch(value) is not None
        elif row.section == "general" and isinstance(value, bool):
            safe = row.field in {"remoteManagement.managed", "supervised", "mdmCapable.capable"}
        yield name, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), safe


def membership_operation(operation, qualification):
    if qualification is None:
        return operation
    label = "Recorded addition." if operation == "added" else "Recorded removal."
    if qualification == "unidentified":
        return f"{label} The entry has no usable Jamf group ID. Which group it refers to is unknown."
    if qualification == "listed_both":
        return f"{label} Both observations listed the Mac in this group."
    if operation == "added":
        return f"{label} The Mac was listed as a member. Earlier membership is unverified."
    return f"{label} The Mac was previously listed as a member. Membership at this observation is unverified."


def _facts(row, qualification, *, related=False):
    ref = Reference("change", str(row.id))
    is_definition = row.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
    script = is_definition and (row.field or "").rpartition(".")[2] in {SCRIPT_FIELD, DEFINITION_SCRIPT_DIGEST}
    rule = FIELD_RULES_BY_KEY.get(f"{row.section}.{row.field}") or ENTRY_RULES_BY_KIND.get(row.entry_kind)
    what = "Extension attribute script changed" if script else rule.label if rule else row.field or row.section
    field = "definition_change" if is_definition else "related" if related else "what"
    yield Fact(field, "Related change" if related else "Change", what, ref, model_eligible=script or bool(rule))
    if row.entry_label and not script:
        yield Fact("entry", "Entry", row.entry_label, ref)
    operation = membership_operation(row.change, qualification)
    yield Fact("operation", "Operation", operation, ref, model_eligible=row.change in {"added", "removed", "updated", "changed"})
    yield Fact("level", "Level", row.level, ref, model_eligible=row.level in LEVELS)
    if not script:
        for name, value, safe in _values(row):
            yield Fact(name, name.capitalize(), value, ref, model_eligible=safe and not is_definition)


@dataclass(frozen=True)
class WindowEvent:
    rank: int
    time: datetime
    order: int
    facts: list[Fact]


async def _logged_events(db, row, start, end, collected, sources):
    subjects = [and_(Change.subject_kind == SUBJECT_COMPUTER, Change.subject_id == row.subject_id)]
    definition = (row.entry_identity or {}).get("definitionId") if row.entry_kind == "extension_attribute" else None
    if "definitions" in sources and definition is not None:
        subjects.append(and_(Change.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, Change.subject_id == str(definition)))
    rank = case({level: i for i, level in enumerate(LEVELS)}, value=Change.level, else_=len(LEVELS))
    time = Change.collected_at if collected else Change.observed_at
    query = (
        select(Change, rank, time, membership_edit_evidence(use_inventory="inventory" in sources))
        .where(
            Change.id != row.id,
            Change.mdm_connection_id == row.mdm_connection_id,
            or_(*subjects),
            time > start,
            time <= end,
        )
        .order_by(rank, time.desc(), Change.id.desc())
        .limit(RELATED_LIMIT)
    )
    return [
        WindowEvent(priority, stamp, item.id, list(_facts(item, qualification, related=True)))
        for item, priority, stamp, qualification in await db.execute(query)
    ]


# Future sources return timed facts without having to store Jamf activity as Change rows.
WINDOW_SOURCES = (("change_log", _logged_events),)


async def _other_macs(db, row):
    day = row.observed_at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    target = aliased(Change)
    device = tuple_(Change.mdm_connection_id, Change.subject_id)
    compare = [(Change.old_value, target.old_value), (Change.new_value, target.new_value)]
    fields = (row.details or {}).get("changedFields") if row.entry_kind and row.change == "updated" else None
    same_fields = []
    if isinstance(fields, list) and fields and all(isinstance(key, str) for key in fields):
        changed = Change.details["changedFields"]
        same_fields = [changed.contains(fields), changed.contained_by(fields)]
        compare = [(side[key], other[key]) for side, other in compare for key in fields]
    elif row.entry_kind and row.change == "updated":
        same_fields = [Change.details["changedFields"].is_not_distinct_from(target.details["changedFields"])]
    query = (
        select(func.count(distinct(device)))
        .select_from(Change)
        .join(target, target.id == row.id)
        .where(
            Change.subject_kind == SUBJECT_COMPUTER,
            device != tuple_(target.mdm_connection_id, target.subject_id),
            Change.observed_at >= day,
            Change.observed_at < day + timedelta(days=1),
            Change.section == target.section,
            Change.change == target.change,
            Change.field.is_not_distinct_from(target.field),
            Change.entry_kind.is_not_distinct_from(target.entry_kind),
            Change.entry_identity.is_not_distinct_from(target.entry_identity),
            *same_fields,
            *(side.is_not_distinct_from(other) for side, other in compare),
        )
    )
    # Jamf entry identities (e.g. group or EA definition IDs) are connection-local.
    if row.entry_kind in {"extension_attribute", "group_membership"}:
        query = query.where(Change.mdm_connection_id == row.mdm_connection_id)
    return await db.scalar(query)


async def change_facts(db: AsyncSession, change_id: int, sources: list[str]) -> list[Fact]:
    if "change_log" not in sources:
        raise ValueError("change_log_disabled")
    query = select(Change, membership_edit_evidence(use_inventory="inventory" in sources)).where(Change.id == change_id)
    if "definitions" not in sources:
        query = query.where(Change.subject_kind == SUBJECT_COMPUTER)
    result = (await db.execute(query)).one_or_none()
    if result is None:
        raise ValueError("change_unavailable")
    row, qualification = result
    facts = list(_facts(row, qualification))
    stamp = row.observed_at
    collected = False
    previous = None
    if "inventory" in sources and row.previous_span_id:
        clocks = select(ObservationSpan.last_observed_at, ObservationSpan.last_collected_at).filter_by(
            id=row.previous_span_id,
            mdm_connection_id=row.mdm_connection_id,
            subject_kind=row.subject_kind,
            subject_id=row.subject_id,
        )
        previous = (await db.execute(clocks)).one_or_none()
    start = previous.last_observed_at if previous else None
    if start and start >= stamp:
        start, stamp, collected = previous.last_collected_at, row.collected_at, True
        facts.append(Fact("clock", "Window clock", "Collection time", model_eligible=True))
    if "inventory" in sources:
        lower = start.isoformat() if start else "No previous observation available"
        facts.append(Fact("previous", "Previous observation", lower, model_eligible=True))
    facts.append(Fact("current", "Current observation", stamp.isoformat(), model_eligible=True))
    known_trigger = row.trigger in {TRIGGER_MANUAL, TRIGGER_SWEEP, TRIGGER_WEBHOOK}
    facts.append(Fact("trigger", "Trigger", row.trigger, model_eligible=known_trigger))
    if row.subject_kind != SUBJECT_COMPUTER:
        return facts
    if start:
        events = []
        for name, load in WINDOW_SOURCES:
            if name in sources:
                events.extend(await load(db, row, start, stamp, collected, sources))
        events.sort(key=lambda event: (event.rank, -event.time.timestamp(), -event.order))
        for event in events[:RELATED_LIMIT]:
            facts.extend(event.facts)
    count = await _other_macs(db, row)
    facts.append(
        Fact("other_macs", "Other Macs with the same recorded edit on the same UTC day", str(count), model_eligible=True)
    )
    return facts
