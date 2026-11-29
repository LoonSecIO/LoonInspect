"""Attribute metadata for inventory fields and observed extension attribute definitions."""

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.policy import FIELD_DATA_TYPES, FIELD_RULES, EffectivePolicy, Overrides
from app.core.group_membership import definitions, membership_tracked
from app.mdm.jamf.contract import DEFINITION_SECTION, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
from app.models.schema import ChangePolicy, Collection, ObservationSection, ObservationSpan
from app.observations.departure import open_departures


class Attribute(BaseModel):
    key: str
    label: str
    origin: str
    section: str
    dataType: str | None
    level: str
    tracked: bool
    classification: str = Field(serialization_alias="class")
    chartable: bool
    departed: bool


_IDENTIFIER = {
    "general.name",
    "purchasing.appleCareId",
    "purchasing.poNumber",
    "purchasing.purchasingAccount",
    "general.assetTag",
    "general.barcode1",
    "general.barcode2",
    "hardware.serialNumber",
    "hardware.provisioningUdid",
    "hardware.macAddress",
    "hardware.altMacAddress",
    "general.managementId",
}
_PERSONAL = {
    "user_and_location.username",
    "user_and_location.realname",
    "user_and_location.email",
    "user_and_location.phone",
    "user_and_location.position",
    "disk_encryption.fileVault2EnabledUserNames",
    "purchasing.purchasingContact",
}


def inventory_attributes(policy: EffectivePolicy) -> list[Attribute]:
    return [
        Attribute(
            key=f"field:{rule.key}",
            label=rule.label,
            section=rule.section,
            origin="jamf_inventory",
            dataType=FIELD_DATA_TYPES[rule.key],
            level=rule.level,
            tracked=policy.field_enabled(rule.section, rule.field),
            classification="identifier" if rule.key in _IDENTIFIER else "personal" if rule.key in _PERSONAL else "plain",
            chartable=rule.key not in _IDENTIFIER and rule.key not in _PERSONAL,
            departed=False,
        )
        for rule in FIELD_RULES
        if rule.section != DEFINITION_SECTION
    ]


def visible_definitions():
    span = ObservationSpan
    body = ObservationSection.body
    quarantined = (
        select(Collection.id)
        .where(
            Collection.mdm_connection_id == span.mdm_connection_id,
            Collection.quarantined_extension_attributes.has_key(span.subject_id),
        )
        .exists()
    )
    return (
        select(span.mdm_connection_id, span.subject_id, span.label, body["dataType"].astext)
        .join(ObservationSection, ObservationSection.digest == span.section_digests[DEFINITION_SECTION].astext)
        .where(span.is_current, span.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, ~quarantined)
        .order_by(span.mdm_connection_id, span.subject_id)
    )


def ea_chartable(settings: dict, key: str) -> bool:
    return settings.get(key) is True


async def attributes(db: AsyncSession) -> list[Attribute]:
    settings = await db.scalar(select(ChangePolicy.overrides)) or {}
    policy = EffectivePolicy(Overrides.from_document(settings))
    entries = inventory_attributes(policy)
    departures = await open_departures(db, subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION)
    for connection, definition, label, data_type in await db.execute(visible_definitions()):
        entries.append(
            Attribute(
                key=f"ea:{connection}:{definition}",
                label=label or definition,
                origin="jamf_extension_attribute",
                section="extension_attributes",
                dataType=data_type.lower() if data_type else None,
                level=policy.entry_level("extension_attribute", "updated", ("values",)),
                tracked=policy.extension_attribute_summarised(definition),
                classification="plain",
                chartable=ea_chartable(settings, f"ea:{connection}:{definition}"),
                departed=(connection, definition) in departures,
            )
        )
    departed_groups = await open_departures(db, subject_kind="computer_group")
    span = ObservationSpan
    for conn, group, label in await db.execute(
        definitions().with_only_columns(span.mdm_connection_id, span.subject_id, span.label)
    ):
        entries.append(
            Attribute(
                key=f"group:{conn}:{group}",
                label=label or group,
                origin="jamf_group",
                section="group_memberships",
                dataType="string",
                level=policy.entry_level("group_membership", "added"),
                tracked=membership_tracked(policy, group),
                classification="plain",
                chartable=True,
                departed=(conn, group) in departed_groups,
            )
        )
    return entries
