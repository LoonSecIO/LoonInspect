"""One device predicate for Installed Applications, patch plans, and audit exports."""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import and_, false, func, or_, select, true

from app.core.attribute_scope import attribute_predicate
from app.core.group_membership import current_memberships
from app.models.schema import Device, DeviceExtensionAttribute
from app.observations.departure import gone_for_good
from app.schemas.patch_plans import ORG_UNIT_FIELDS, DeviceScope, ScopeGroup


def parse_scope(raw: str | None) -> DeviceScope:
    try:
        return DeviceScope.model_validate_json(raw) if raw else DeviceScope()
    except (ValidationError, ValueError) as exc:
        raise HTTPException(422, "The device filter is invalid. Check each condition or clear the filter and try again.") from exc


def _org_unit_predicate(rule):
    """A department or building on the Jamf connection the rule names: the pair, never the number alone, because two
    Jamf servers can use one number for different departments (`app.mdm.org_units`).

    A Mac has one department, so `is_not` is every Mac whose department is known and is not this pair. That includes a
    Mac on another connection, whatever its number. A group condition differs: a Mac's membership of a group is known
    only on the group's own connection.

    A rule with no connection never reaches here. Links and filters from before connections were asked for hold one,
    and it still matches the number on every connection.
    """
    column = Device.department_id if rule.field == "department" else Device.building_id
    connection = int(rule.key)
    if rule.operator == "is_not":
        elsewhere = Device.mdm_connection_id.is_distinct_from(connection)
        return and_(column.is_not(None), column != "", or_(elsewhere, column != rule.value))
    match = column.icontains(rule.value, autoescape=True) if rule.operator == "contains" else column == rule.value
    return and_(Device.mdm_connection_id == connection, match)


def rule_predicate(rule, now):
    if rule.field == "attribute":
        return attribute_predicate(rule)
    if rule.field in {"contact", "inventory"}:
        stamp = Device.last_check_in if rule.field == "contact" else Device.last_inventory_at
        if rule.operator == "unknown":
            return or_(stamp.is_(None), stamp > now)
        if rule.operator in {"before", "after"}:
            boundary = datetime.fromisoformat(rule.value).replace(tzinfo=UTC)
            if rule.operator == "before":
                return and_(stamp < boundary, stamp <= now)
            if rule.value == "9999-12-31":
                return false()
            return stamp.between(boundary + timedelta(days=1), now)
        cutoff = now - timedelta(days=int(rule.value))
        return stamp.between(cutoff, now) if rule.operator == "within" else stamp < cutoff
    if rule.field in {"managed", "supervised"}:
        flag = Device.managed if rule.field == "managed" else Device.supervised
        return flag.is_(None) if rule.operator == "unknown" else flag.is_(rule.value == "true")
    if rule.field == "ea":
        ea = DeviceExtensionAttribute
        known = select(ea.id).where(ea.device_id == Device.id, or_(ea.definition_id == rule.key, ea.name == rule.key))
        if rule.operator == "unknown":
            return ~known.where(ea.values != []).exists()
        if rule.operator in {"is", "is_not"}:
            match = ea.values.contains([rule.value])
        else:
            values = func.jsonb_array_elements_text(ea.values).table_valued("value").render_derived()
            value = values.c.value
            comparison = (
                value.icontains(rule.value, autoescape=True)
                if rule.operator in {"like", "not_like"}
                else value.regexp_match(rule.value, flags="i")
            )
            match = select(1).select_from(values).where(comparison).correlate(ea).exists()
        matching = known.where(match).exists()
        return (
            matching
            if rule.operator in {"is", "like", "matches_regex"}
            else and_(known.where(ea.values != []).exists(), ~matching)
        )
    if rule.field == "group":
        projection = current_memberships().c
        member = projection.group_ids.contains([rule.value])
        return and_(
            Device.mdm_connection_id == int(rule.key),
            select(1)
            .where(
                projection.mdm_connection_id == Device.mdm_connection_id,
                projection.subject_id == Device.external_id,
                member if rule.operator == "is" else and_(projection.complete, ~member),
            )
            .exists(),
        )
    if rule.field in ORG_UNIT_FIELDS and rule.key:
        return _org_unit_predicate(rule)
    column = {
        "site": Device.site,
        "department": Device.department_id,
        "building": Device.building_id,
        "os_version": Device.os_version,
    }[rule.field]
    if rule.operator == "unknown":
        return or_(column.is_(None), column == "")
    if rule.operator == "contains":
        return column.icontains(rule.value, autoescape=True)
    return column == rule.value if rule.operator == "is" else and_(column.is_not(None), column != "", column != rule.value)


# The conditions that compile to a subquery of their own: an extension attribute, a group membership,
# a registry attribute. Under a top-level AND, Postgres pulls each such subquery up into the outer
# query as a join and searches the orders of all of them together; the memory that search takes
# grows far faster than the count, and twenty of them in one scope once planned in about 470 MB.
_SUBQUERY_FIELDS = frozenset({"ea", "group", "attribute"})


def _planned_alone(rule, now):
    """`… IS true` keeps the condition's subquery out of that search: Postgres pulls up only a
    subquery that stands directly in an AND, so each is planned on its own, as it already is under
    `any`. The meaning is unchanged where it is used, inside AND and OR with no NOT above it:
    a condition that is NULL selects no Mac either way."""
    predicate = rule_predicate(rule, now)
    return predicate.is_(true()) if rule.field in _SUBQUERY_FIELDS else predicate


def group_predicate(group, now):
    combine = and_ if group.match == "all" else or_
    return combine(
        *(group_predicate(node, now) if isinstance(node, ScopeGroup) else _planned_alone(node, now) for node in group.rules)
    )


def scoped_devices(scope: DeviceScope, now: datetime | None = None, *, include_historical=False, jamf_only=False):
    """The Macs a scope selects, whichever MDM reported them. `jamf_only` is for an answer that is carried out in Jamf Pro:
    a patch plan's steps and a smart group's criteria name nothing an Addigy Mac could be reached through."""
    now = now or datetime.now(UTC)
    stmt = select(Device.id, Device.mdm_connection_id, Device.external_id, Device.last_check_in, Device.last_inventory_at).where(
        Device.platform == "macos",
    )
    if jamf_only or scope.mode == "smart_group":
        stmt = stmt.where(Device.mdm_provider == "jamf")
    if not include_historical:
        stmt = stmt.where(~gone_for_good(Device.mdm_connection_id, Device.external_id, at=now))
    if scope.connection_id is not None:
        stmt = stmt.where(Device.mdm_connection_id == scope.connection_id)
    if scope.mode == "smart_group":
        stmt = stmt.where(Device.managed.is_(True))
    if scope.rules:
        stmt = stmt.where(group_predicate(scope, now))
    return stmt.cte("patch_plan_devices")


def scope_description(scope: DeviceScope, attributes=None) -> list[str]:
    lines = [f"Jamf connection: {scope.connection_id or 'all'}", f"Match {scope.match} conditions; current Jamf macOS inventory."]
    lines.append(
        "Smart group style: managed devices only."
        if scope.mode == "smart_group"
        else "Advanced search: Managed is an explicit condition, if selected."
    )

    def describe(rule, depth):
        indent = "  " * depth
        if isinstance(rule, ScopeGroup):
            lines.append(f"{indent}{'AND' if rule.match == 'all' else 'OR'} (")
            for child in rule.rules:
                describe(child, depth + 1)
            lines.append(f"{indent})")
            return
        key = f" [{rule.key}]" if rule.key else ""
        if rule.field in ORG_UNIT_FIELDS and rule.operator != "unknown":
            # The number means nothing without its connection, so the line says which one it was read on.
            connection = rule.key or scope.connection_id
            key = f" ID [Jamf connection {connection}]" if connection else " ID [any Jamf connection]"
        if rule.field == "attribute" and attributes:
            key = f" [{attributes[rule.key].label}]"
        suffix = (
            " days"
            if rule.operator in {"within", "older"}
            else " (UTC; selected day excluded)"
            if rule.operator in {"before", "after"}
            else ""
        )
        if rule.operator in {"like", "not_like"}:
            suffix = " (case-insensitive literal substring)"
        elif rule.operator in {"matches_regex", "does_not_match_regex"}:
            suffix = " (case-insensitive regex search)"
        value = "" if rule.operator == "unknown" else rule.value
        lines.append(indent + f"{rule.field}{key} {rule.operator.replace('_', ' ')} {value}{suffix}".strip())

    for rule in scope.rules:
        describe(rule, 0)
    return lines
