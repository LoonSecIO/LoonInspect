"""Attribute metadata for inventory fields and observed extension attribute definitions."""

import re

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.changes.policy import FIELD_DATA_TYPES, FIELD_RULES, EffectivePolicy, Overrides
from app.core.group_membership import group_rows, membership_tracked
from app.mdm.jamf.contract import DEFINITION_SECTION, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
from app.models.schema import ChangePolicy, Collection, ObservationSection, ObservationSpan
from app.observations.departure import gone_definitions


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
    departures = await gone_definitions(db, subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION)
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
    departed_groups = await gone_definitions(db, subject_kind="computer_group")
    span = ObservationSpan
    for conn, group, label in await db.execute(group_rows(span.mdm_connection_id, span.subject_id, span.label)):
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


def definition_query(key: str):
    match = re.fullmatch(r"ea:([1-9][0-9]{0,9}):(.+)", key)
    if match and (connection := int(match[1])) <= 2147483647:
        return visible_definitions().where(
            ObservationSpan.mdm_connection_id == connection, ObservationSpan.subject_id == match[2]
        )
    return None


class AttributeDefinition(BaseModel):
    label: str
    description: str | None = None
    reason: str | None = None
    dataType: str | None = None
    inputType: str | None = None
    popupChoices: list[str] | None = None
    enabled: bool | None = None
    inventoryDisplayType: str | None = None


async def attribute_definition(db: AsyncSession, key: str) -> AttributeDefinition:
    for rule in FIELD_RULES:
        if rule.section != DEFINITION_SECTION and key == f"field:{rule.key}":
            return AttributeDefinition(label=rule.label, reason=rule.why, dataType=FIELD_DATA_TYPES[rule.key])
    query = definition_query(key)
    if query is not None:
        body = ObservationSection.body
        row = (
            await db.execute(
                query.add_columns(
                    ObservationSpan.description,
                    body["inputType"]["type"],
                    body["inputType"]["popupChoices"],
                    body["enabled"],
                    body["inventoryDisplayType"],
                )
            )
        ).one_or_none()
        if row is not None:
            _, subject, label, data_type, description, input_type, choices, enabled, section = row
            return AttributeDefinition(
                label=label or subject,
                description=description,
                dataType=data_type,
                inputType=input_type if isinstance(input_type, str) else None,
                popupChoices=[v for v in choices if isinstance(v, str)]
                if isinstance(input_type, str) and input_type.strip().upper() == "POPUP" and isinstance(choices, list)
                else None,
                enabled=enabled if isinstance(enabled, bool) else None,
                inventoryDisplayType=section if isinstance(section, str) else None,
            )
    raise HTTPException(404, "Attribute unavailable. Check its registry key, connection and collection quarantine.")
