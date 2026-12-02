"""Read registry answers for device predicates and page rows through the shared ledger query."""

from typing import NamedTuple

from fastapi import HTTPException
from sqlalchemy import select, tuple_

from app.changes.policy import FIELD_DATA_TYPES, FIELD_RULES_BY_KEY
from app.core.attribute_registry import visible_definitions
from app.core.attribute_values import answer_members, current_answers
from app.core.group_membership import group_rows
from app.models.schema import Device, ObservationSpan


class ScopeAttribute(NamedTuple):
    label: str
    data_type: str | None


async def resolve_attributes(db, keys):
    found, ea_ids, group_ids = {}, [], []
    for key in keys:
        field = key.removeprefix("field:")
        if key.startswith("field:") and field in FIELD_DATA_TYPES:
            found[key] = ScopeAttribute(FIELD_RULES_BY_KEY[field].label, FIELD_DATA_TYPES[field])
        elif key.startswith(("ea:", "group:")):
            kind, _, identity = key.partition(":")
            connection, separator, definition = identity.partition(":")
            if separator and connection.isascii() and connection.isdecimal() and 0 < int(connection) <= 2147483647:
                (ea_ids if kind == "ea" else group_ids).append((int(connection), definition))
    if ea_ids:
        identity = tuple_(ObservationSpan.mdm_connection_id, ObservationSpan.subject_id)
        query = visible_definitions().where(identity.in_(ea_ids))
        for connection_id, definition, label, data_type in await db.execute(query):
            found[f"ea:{connection_id}:{definition}"] = ScopeAttribute(
                label or definition, data_type.lower() if data_type else None
            )
    if group_ids:
        span = ObservationSpan
        query = group_rows(span.mdm_connection_id, span.subject_id, span.label)
        for conn, group, label in await db.execute(query.where(tuple_(span.mdm_connection_id, span.subject_id).in_(group_ids))):
            found[f"group:{conn}:{group}"] = ScopeAttribute(label or group, "string")
    if found.keys() != keys:
        raise HTTPException(422, "Inventory attribute unavailable. Check the registry key, connection and collection quarantine.")
    return found


def device_answers(key, device_ids=None):
    population = select(Device.id, Device.mdm_connection_id, Device.external_id).where(
        Device.mdm_provider == "jamf", Device.platform == "macos"
    )
    if device_ids is not None:
        population = population.where(Device.id.in_(device_ids))
    if key.startswith(("ea:", "group:")):
        _, connection, definition = key.split(":", 2)
        population = population.where(
            (group_rows() if key.startswith("group:") else visible_definitions())
            .where(ObservationSpan.mdm_connection_id == int(connection), ObservationSpan.subject_id == definition)
            .exists()
        )
    return current_answers(population.subquery(), key)


def attribute_predicate(rule):
    members = answer_members(device_answers(rule.key).subquery()).subquery()
    ids = select(members.c.id)
    # Extract scalar text, so booleans compare as true/false and string IDs keep leading zeros.
    value = members.c.value[()].astext
    if rule.key.startswith("group:"):
        # A group returns one explicit state per Mac on its connection, including unknown.
        if rule.operator == "unknown":
            return Device.id.in_(ids.where(value == "unknown"))
        if rule.operator == "is_not":
            return Device.id.in_(ids.where(value.in_(("in", "not_in")), value != rule.value))
    if rule.operator == "unknown":
        return Device.id.not_in(ids)
    comparison = value.icontains(rule.value, autoescape=True) if rule.operator == "contains" else value == rule.value
    matching = ids.where(comparison)
    if rule.operator == "is_not":
        return Device.id.in_(ids) & Device.id.not_in(matching)
    return Device.id.in_(matching)


def display_values(answer):
    if answer is None:
        return None
    values = answer if isinstance(answer, list) else [answer]
    return [value for value in values if value is not None and value != ""]
