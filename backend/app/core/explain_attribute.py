"""Facts about one Mac's current attribute, built inside the reader's tenant session."""

import json
import re
from datetime import datetime

from sqlalchemy import func, or_, select

from app.ai.explain_evidence import Fact, Reference
from app.changes.policy import EffectivePolicy
from app.core.ai_configs import saved_config
from app.core.attribute_registry import ea_chartable, inventory_attributes, visible_definitions
from app.core.attribute_scope import display_values
from app.core.attribute_values import answer_members, current_answers
from app.core.device_scope import scoped_devices
from app.core.device_scope_queries import prepare_scope, scoped_read
from app.core.explain_change import OS_VERSION
from app.core.local_inference import sensitive_text_destination
from app.mdm.jamf.contract import SUBJECT_COMPUTER
from app.models.schema import ChangePolicy, Device, DeviceChange, ObservationSection, ObservationSpan
from app.schemas.patch_plans import DeviceScope
from app.schemas.payload import PROVIDER_NAMES, MdmProvider

FIELDS_BY_SOURCE = {
    "inventory": frozenset({"current_value", "attribute_label", "origin", "data_type", "same_value_count", "top_value"})
    | frozenset({"os", "model", "managed", "last_inventory"}),
    "change_log": frozenset({"last_change", "old_value", "new_value"}),
    "definitions": frozenset({"attribute_label", "data_type", "input_type", "script_status"}),
}


_MAC_MODEL = re.compile(r"(?:Mac(?:Book(?:Air|Pro)?|mini|Pro|Studio)?|iMac(?:Pro)?|VirtualMac|Xserve)[0-9]{1,3},[0-9]{1,3}")


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def shareable_value(attribute, value):
    if attribute is None or not attribute.chartable or attribute.classification != "plain":
        return False
    if attribute.dataType == "integer":
        return type(value) is int
    if attribute.dataType == "boolean":
        return type(value) is bool
    if attribute.dataType == "date" and isinstance(value, str) and re.fullmatch(r"[0-9T:.+Z-]+", value):
        try:
            datetime.fromisoformat(value)
            return True
        except ValueError:
            return False
    if attribute.key == "field:hardware.modelIdentifier":
        return _matches(_MAC_MODEL, value)
    return attribute.key == "field:operating_system.version" and _matches(OS_VERSION, value)


def _text(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def display_value(value, reported_ea):
    members = display_values(value)
    if members and all(isinstance(item, (str, bool, int, float)) for item in members):
        return _text(members if isinstance(value, list) else value)
    return "No value" if reported_ea and not members else "Not reported"


async def _frequencies(db, answers, device_id, show_top):
    """Count a Mac once per literal, even if its answer repeats. Keep the subject's values below rank three."""
    members = answer_members(answers).cte()
    n = func.count()
    ranks = select(members.c.value, n.label("macs"), func.row_number().over(order_by=(n.desc(), members.c.value)).label("rank"))
    scalars = func.jsonb_typeof(members.c.value).in_(("string", "number", "boolean"))
    ranked = ranks.where(scalars).group_by(members.c.value).subquery()
    mine = ranked.c.value.in_(select(members.c.value).where(members.c.id == device_id))
    wanted = or_(mine, ranked.c.rank <= 3) if show_top else mine
    return (await db.execute(select(ranked, mine.label("mine")).where(wanted).order_by(ranked.c.rank))).all()


async def _last_change(db, mac, key, ea):
    change = DeviceChange
    query = select(change).filter_by(
        mdm_connection_id=mac.mdm_connection_id, subject_kind=SUBJECT_COMPUTER, subject_id=mac.external_id
    )
    if ea:
        query = query.where(
            change.entry_kind == "extension_attribute",
            change.entry_identity["definitionId"].astext == key.split(":", 2)[2],
            or_(change.change.in_(("added", "removed")), change.old_value["values"].is_distinct_from(change.new_value["values"])),
        )
    else:
        section, field = key.removeprefix("field:").split(".", 1)
        query = query.where(change.section == section, change.field == field, change.entry_kind.is_(None))
    return await db.scalar(query.order_by(change.observed_at.desc(), change.id.desc()).limit(1))


async def _definition_facts(db, definition, ref, provider):
    body = ObservationSection.body
    input_field = body["inputType"]
    query = definition.with_only_columns(
        ObservationSpan.label, ObservationSpan.description, body["dataType"], input_field["type"], input_field["popupChoices"]
    )
    row = (await db.execute(query)).one_or_none()
    if row is None:
        raise ValueError("attribute_subject_unavailable")
    label, description, data_type, input_type, choices = row
    input_type = (input_type.strip() if isinstance(input_type, str) else "") or "Unknown"
    facts = [Fact("attribute_label", "Attribute", label or ref.key, ref, model_eligible=bool(label))]
    if description:
        facts.append(Fact("description", "Description", description, ref))
    for kind, name, value in (("data_type", "Data type", data_type), ("input_type", "Input type", input_type)):
        if isinstance(value, str) and value:
            facts.append(Fact(kind, name, value, ref, model_eligible=True))
    if input_type.upper() == "POPUP" and isinstance(choices, list):
        facts.append(Fact("choices", "Pop-up choices", _text([choice for choice in choices if isinstance(choice, str)]), ref))
    if input_type.upper() == "SCRIPT":
        config = await saved_config(db, provider) if provider else None
        reason = "No model provider is configured"
        if config:
            destination = await sensitive_text_destination(provider, config.base_url, config.model)
            reason = "On-device execution is unverified" if not destination.allowed else "Script collection is unavailable"
        facts.append(Fact("script_status", "Script", f"Script exists and was withheld. {reason}.", ref, model_eligible=True))
    return facts


async def attribute_facts(db, device_id, key, settings, device_scope):
    if "inventory" not in settings.sources:
        raise ValueError("inventory_disabled")
    scope = device_scope or DeviceScope()
    await scoped_read(db, prepare_scope(db, scope))
    population = scoped_devices(scope)
    device = select(Device).join(population, population.c.id == Device.id).where(Device.id == device_id)
    mac = await scoped_read(db, db.scalar(device))
    if mac is None:
        raise ValueError("attribute_subject_unavailable")
    ref = Reference("attribute", key)
    mdm = PROVIDER_NAMES[MdmProvider(mac.mdm_provider)]
    ea = key.startswith("ea:")
    attribute = None
    if ea:
        parts = key.split(":", 2)
        if len(parts) != 3 or parts[1] != str(mac.mdm_connection_id):
            raise ValueError("attribute_subject_unavailable")
        definition = visible_definitions().where(
            ObservationSpan.mdm_connection_id == mac.mdm_connection_id, ObservationSpan.subject_id == parts[2]
        )
        metadata = []
        if "definitions" in settings.sources:
            metadata = await _definition_facts(db, definition, ref, settings.provider)
        elif await db.scalar(definition.with_only_columns(ObservationSpan.id)) is None:
            raise ValueError("attribute_subject_unavailable")
        chartable = ea_chartable(await db.scalar(select(ChangePolicy.overrides)) or {}, key)
        origin = f"{mdm} extension attribute"
    else:
        attribute = next((item for item in inventory_attributes(EffectivePolicy()) if item.key == key), None)
        if attribute is None:
            raise ValueError("attribute_subject_unavailable")
        origin = f"{mdm} inventory"
        chartable = attribute.chartable
        metadata = [
            Fact("attribute_label", "Attribute", attribute.label, ref, model_eligible=True),
            Fact("data_type", "Data type", attribute.dataType, ref, model_eligible=True),
        ]
    answers = current_answers(population, key).cte()
    value = await scoped_read(db, db.scalar(select(answers.c.answer).where(answers.c.id == device_id)))
    counts = await scoped_read(db, _frequencies(db, answers, device_id, chartable)) if chartable or not ea else []
    current = display_value(value, ea and value is not None)
    share_current = shareable_value(attribute, value)
    facts = [Fact("current_value", "Current value", current, ref, model_eligible=share_current)]
    if not share_current:
        facts.append(Fact("privacy", "Model disclosure", "The current value is withheld from the model.", ref))
    if "change_log" in settings.sources:
        change = await _last_change(db, mac, key, ea)
        link = Reference("change", str(change.id)) if change else None
        when = change.observed_at.isoformat() if change else "No recorded change"
        facts.append(Fact("last_change", "Last recorded change", when, link, model_eligible=True))
        if change:
            for kind, name, side in (
                ("old_value", "Previous value", change.old_value),
                ("new_value", "New value", change.new_value),
            ):
                raw = side.get("values" if ea else "value") if isinstance(side, dict) else None
                shown = display_value(raw, ea and isinstance(side, dict))
                facts.append(Fact(kind, name, shown, link, model_eligible=shareable_value(attribute, raw)))
    facts.extend(metadata)
    facts.append(Fact("origin", "Origin", origin, ref, model_eligible=True))
    for row in counts:
        label = _text(row.value)
        share = shareable_value(attribute, row.value)
        if row.mine:
            facts.append(Fact("same_value_count", f"Macs with {label}", str(row.macs), ref, model_eligible=share))
        if chartable and row.rank <= 3:
            facts.append(Fact("top_value", "Frequent fleet value", f"{row.macs} × {label}", ref, model_eligible=share))
    if ea and not chartable:
        facts.append(Fact("chart_status", "Fleet distribution", "Value charts are off for this extension attribute.", ref))
    last_inventory = mac.last_inventory_at.isoformat() if mac.last_inventory_at else None
    for kind, label, entry, safe in (
        ("os", "OS version", mac.os_version, _matches(OS_VERSION, mac.os_version)),
        ("model", "Model", mac.model_identifier, _matches(_MAC_MODEL, mac.model_identifier)),
        ("managed", "Managed", mac.managed, isinstance(mac.managed, bool)),
        ("last_inventory", "Last inventory", last_inventory, last_inventory is not None),
    ):
        facts.append(Fact(kind, label, "Not reported" if entry is None else _text(entry), model_eligible=safe))
    return facts
