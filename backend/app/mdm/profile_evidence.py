"""Explain one computer's observed profile scope independently of installation."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.mdm.jamf.client import computer_id as jamf_id
from app.mdm.jamf.contract import SUBJECT_COMPUTER
from app.models.schema import ObservationEntry, ObservationSection
from app.observations.ledger import current_span


async def _ids(db: AsyncSession, digests: dict, section: str, kind: str, field: str) -> tuple[set[str], bool]:
    """Read only the IDs. An incomplete section can prove a match but never absence."""
    digest = digests.get(section)
    if not digest:
        return set(), False
    row = (
        await db.execute(
            select(ObservationSection.entry_digests, ObservationSection.entry_count).where(
                ObservationSection.digest == digest, ObservationSection.section == section
            )
        )
    ).one_or_none()
    if row is None or not isinstance(row.entry_digests, list):
        return set(), False
    keys = row.entry_digests
    if not keys:
        return set(), row.entry_count == 0
    values = await db.scalars(
        select(ObservationEntry.body[field]).where(ObservationEntry.kind == kind, ObservationEntry.digest.in_(keys))
    )
    ids = [jamf_id(value) for value in values]
    return {key for key in ids if key is not None}, len(ids) == len(keys) == row.entry_count and None not in ids


async def profile_evidence(
    db: AsyncSession, connection_id: int, computer_id: str, profile_id: str, fields: dict, *, current: bool
) -> dict:
    """A match uses the Jamf ID on this connection, never a label or a payload identifier."""
    span = await current_span(db, connection_id=connection_id, subject_kind=SUBJECT_COMPUTER, subject_id=computer_id)
    digests = span.section_digests if span else {}
    profiles, inventory_complete = await _ids(db, digests, "configuration_profiles", "configuration_profile", "id")
    installed = True if profile_id in profiles else False if inventory_complete else None

    targets = fields.get("targets", {})
    exclusions = fields.get("exclusions", {})
    all_computers = fields.get("allComputers") is True
    direct = computer_id in targets.get("computers", [])
    excluded = computer_id in exclusions.get("computers", [])
    target_ids = set(targets.get("computerGroups", []))
    excluded_ids = set(exclusions.get("computerGroups", []))
    memberships, complete = await _ids(db, digests, "group_memberships", "group_membership", "groupId")
    groups_complete = complete and span is not None and span.group_memberships_complete is True
    target_groups = sorted(memberships & target_ids)
    excluded_groups = sorted(memberships & excluded_ids)
    matched = all_computers or direct or bool(target_groups)

    # Unsupported target kinds and hidden or runtime conditions cannot safely
    # establish inclusion. An explicit exclusion still wins over any target.
    limited = bool(fields.get("redacted")) or any(fields.get("limitations", {}).values())
    unresolved = any(
        ids for section in (targets, exclusions) for key, ids in section.items() if key not in ("computers", "computerGroups")
    )
    needs_groups = bool(excluded_ids or (target_ids and not matched))
    scope = "unknown"
    if current and span is not None and isinstance(fields.get("allComputers"), bool):
        if excluded or excluded_groups:
            scope = "excluded"
        elif not limited and not unresolved and (groups_complete or not needs_groups):
            scope = "included" if matched else "outside"

    return {
        "scope": scope,
        "installed": installed,
        "inventoryObservedAt": span.last_observed_at if span else None,
        "targetGroups": target_groups,
        "excludedGroups": excluded_groups,
        "directTarget": direct,
        "directExclusion": excluded,
        "allComputers": all_computers,
        "limited": limited,
        "complete": scope != "unknown",
    }
