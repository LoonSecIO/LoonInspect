"""Read registry answers for device predicates and page rows through the shared ledger query."""

from fastapi import HTTPException
from sqlalchemy import select

from app.core.attribute_registry import attributes, visible_definitions
from app.core.attribute_values import answer_members, current_answers
from app.models.schema import Device, ObservationSpan


async def resolve_attributes(db, keys):
    if not keys:
        return {}
    found = {item.key: item for item in await attributes(db) if item.key in keys}
    if found.keys() != keys:
        raise HTTPException(422, "Inventory attribute unavailable. Check the registry key, connection and collection quarantine.")
    return found


def device_answers(key, device_ids=None):
    population = select(Device.id, Device.mdm_connection_id, Device.external_id).where(
        Device.mdm_provider == "jamf", Device.platform == "macos"
    )
    if device_ids is not None:
        population = population.where(Device.id.in_(device_ids))
    if key.startswith("ea:"):
        _, connection, definition = key.split(":", 2)
        population = population.where(
            visible_definitions()
            .where(ObservationSpan.mdm_connection_id == int(connection), ObservationSpan.subject_id == definition)
            .exists()
        )
    return current_answers(population.subquery(), key)


def attribute_predicate(rule):
    members = answer_members(device_answers(rule.key).subquery()).subquery()
    known = select(members.c.id)
    if rule.operator == "unknown":
        return Device.id.not_in(known)
    # Extract scalar text, so booleans compare as true/false and string IDs keep leading zeros.
    value = members.c.value[()].astext
    comparison = value.icontains(rule.value, autoescape=True) if rule.operator == "contains" else value == rule.value
    matching = known.where(comparison)
    if rule.operator == "is_not":
        return Device.id.in_(known) & Device.id.not_in(matching)
    return Device.id.in_(matching)


def display_values(answer):
    if answer is None:
        return None
    values = answer if isinstance(answer, list) else [answer]
    return [value for value in values if value is not None and value != ""]
