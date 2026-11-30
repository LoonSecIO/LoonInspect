"""Observed group membership and criterion evidence. Jamf alone evaluates criteria."""

import json
from collections import defaultdict

from sqlalchemy import Text, and_, case, func, select
from sqlalchemy.orm import aliased

from app.ai.explain_evidence import Fact, Reference
from app.changes.policy import EffectivePolicy
from app.core.attribute_registry import inventory_attributes, visible_definitions
from app.core.attribute_values import current_answers
from app.core.device_scope import scoped_devices
from app.core.device_scope_queries import prepare_scope, scoped_read
from app.core.explain_attribute import display_value, shareable_value
from app.core.group_membership import (
    group_rows,
    group_section_members,
    membership_answers,
    membership_edit_evidence,
    membership_transitions,
)
from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
from app.models.schema import DeviceChange, MdmConnection, ObservationSection, ObservationSpan, SubjectDeparture
from app.observations.departure import still_gone_under_this_id
from app.schemas.patch_plans import DeviceScope

FIELDS_BY_SOURCE = {
    "inventory": frozenset({"membership", "criterion_device_value", "nested_membership"}),
    "change_log": frozenset({"membership_since"}),
    "definitions": frozenset(
        {
            "membership_basis",
            "criteria_changed",
            "criterion_field",
            "criterion_comparison",
            "criterion_structure",
            "nested_definition",
        }
    ),
}

# Jamf Computer Inventory and Criteria Reference. Only the listed names may
# resolve via a matching registry label; other aliases need an explicit key.
SAME_LABEL = (
    "Computer Name",
    "Platform",
    "Managed",
    "Supervised",
    "Asset Tag",
    "Make",
    "Model",
    "Model Identifier",
    "Serial Number",
    "Apple silicon",
    "MAC Address",
    "SMC Version",
    "Boot ROM",
    "Optical Drive",
    "Position",
    "Room",
    "Vendor",
    "Purchase Price",
    "Purchasing Account",
    "Purchasing Contact",
    "PO Date",
    "Life Expectancy",
    "System Integrity Protection",
    "Gatekeeper",
    "Activation Lock",
    "Recovery Lock",
    "Firewall",
    "Bootstrap Token Allowed",
)
BUILTINS = {a.key: a for a in inventory_attributes(EffectivePolicy())}
REGISTRY_KEYS = {a.label.casefold(): a.key for a in BUILTINS.values()}
CRITERION_FIELDS = {name: REGISTRY_KEYS[name.casefold()] for name in SAME_LABEL}
CRITERION_FIELDS.update(
    {
        "Operating System": "field:operating_system.name",
        "Operating System Version": "field:operating_system.version",
        "Operating System Build": "field:operating_system.build",
        "Operating System Supplemental Build Version": "field:operating_system.supplementalBuildVersion",
        "Operating System Rapid Security Response": "field:operating_system.rapidSecurityResponse",
        "Software Update Device ID": "field:operating_system.softwareUpdateDeviceId",
        "Active Directory Status": "field:operating_system.activeDirectoryStatus",
        "Number of Processors": "field:hardware.processorCount",
        "Total Number of Cores": "field:hardware.coreCount",
        "Total RAM MB": "field:hardware.totalRamMegabytes",
        "Processor Speed MHz": "field:hardware.processorSpeedMhz",
        "Processor Type": "field:hardware.processorType",
        "Architecture Type": "field:hardware.processorArchitecture",
        "Primary Network Adapter Type": "field:hardware.networkAdapterType",
        "Secondary Network Adapter Type": "field:hardware.altNetworkAdapterType",
        "Secondary MAC Address": "field:hardware.altMacAddress",
        "Available RAM Slots": "field:hardware.openRamSlots",
        "Jamf Pro Management ID": "field:general.managementId",
        "jamf binary Version": "field:general.jamfBinaryVersion",
        "Bar Code 1": "field:general.barcode1",
        "Bar Code 2": "field:general.barcode2",
        "Last Enrollment": "field:general.lastEnrolledDate",
        "MDM Profile Expiration Date": "field:general.mdmProfileExpiration",
        "MDM Capability": "field:general.mdmCapable.capable",
        "Enrolled via Automated Device Enrollment": "field:general.enrolledViaAutomatedDeviceEnrollment",
        "User Approved MDM": "field:general.userApprovedMdm",
        "Declarative Device Management": "field:general.declarativeDeviceManagementEnabled",
        "Supports iOS and iPadOS App Installations": "field:hardware.supportsIosAppInstalls",
        "Bluetooth Low Energy Capability": "field:hardware.bleCapable",
        "Logged in to the App Store": "field:general.itunesStoreAccountActive",
        "Assigned User": "field:user_and_location.username",
        "Username": "field:user_and_location.username",
        "Full Name": "field:user_and_location.realname",
        "Phone Number": "field:user_and_location.phone",
        "Email Address": "field:user_and_location.email",
        "Email address": "field:user_and_location.email",
        "PO": "field:purchasing.poNumber",
        "AppleCare ID": "field:purchasing.appleCareId",
        "Warranty Expiration": "field:purchasing.warrantyDate",
        "Lease Expiration": "field:purchasing.leaseDate",
        "Remote Desktop Enabled": "field:security.remoteDesktopEnabled",
        "XProtect Definitions Version": "field:security.xprotectVersion",
        "Disable Automatic Login": "field:security.autoLoginDisabled",
        "Secure Boot Level": "field:security.secureBootLevel",
        "External Boot Level": "field:security.externalBootLevel",
        "Bootstrap Token Escrowed": "field:security.bootstrapTokenEscrowedStatus",
    }
)
OPERATORS = {"is", "is not", "more than", "less than", "greater than or equal", "less than or equal"}


async def _since(db, pop, mac, conn, gid, state):
    change, span = DeviceChange, ObservationSpan

    def same_mac(table):
        return and_(table.subject_kind == "computer", table.subject_id == mac.external_id, table.mdm_connection_id == conn)

    transitions = membership_transitions(pop, same_mac, conn, group_section_members(gid)).with_only_columns(span.id)
    latest = transitions.order_by(span.first_observed_at.desc(), span.first_collected_at.desc(), span.id.desc()).limit(1)
    direction = {"in": "added", "not_in": "removed"}.get(state)
    if direction:
        row = await db.scalar(
            select(change).where(
                same_mac(change),
                change.span_id == latest.scalar_subquery(),
                change.section == "group_memberships",
                change.entry_kind == "group_membership",
                change.entry_identity["groupId"].astext == gid,
                change.change == direction,
                membership_edit_evidence().is_(None),
            )
        )
        if row:
            ref = Reference("change", str(row.id))
            return Fact("membership_since", "Membership since", row.observed_at.isoformat(), ref, model_eligible=True)
    return Fact("membership_since", "Membership since", "No confirming membership change recorded")


def _current_named(conn, kind, names):
    span, departure = ObservationSpan, SubjectDeparture
    gone = (
        select(departure.id)
        .where(
            departure.mdm_connection_id == span.mdm_connection_id,
            departure.subject_kind == span.subject_kind,
            func.coalesce(departure.prior_jamf_pro_id, departure.subject_id) == span.subject_id,
            still_gone_under_this_id(),
        )
        .exists()
    )
    return select(span.subject_id).where(
        span.is_current, span.mdm_connection_id == conn, span.subject_kind == kind, span.label.in_(names), ~gone
    )


def _ea_name_candidates(conn, names):
    span = ObservationSpan
    visible = (
        visible_definitions()
        .where(span.mdm_connection_id == conn, span.label.in_(names))
        .with_only_columns(span.id)
        .correlate(None)
    )
    # One row per name, including a null marker for an ambiguous or hidden definition.
    unique_visible = case((func.count() == 1, func.min(span.subject_id).filter(span.id.in_(visible))))
    rows = _current_named(conn, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, names).with_only_columns(span.label, unique_visible)
    return rows.group_by(span.label)


async def criterion_keys(db, conn, criteria):
    """Resolve only unambiguous Jamf criterion names on this connection."""
    names = {item.get("name") for item in criteria if isinstance(item.get("name"), str)}
    if not names:
        return {}
    candidates = defaultdict(list)
    for label, definition in await db.execute(_ea_name_candidates(conn, names)):
        candidates[label].append(f"ea:{conn}:{definition}" if definition is not None else None)
    for name in names.intersection(CRITERION_FIELDS):
        candidates[name].append(CRITERION_FIELDS[name])
    return {name: keys[0] for name, keys in candidates.items() if len(keys) == 1 and keys[0] is not None}


# Expand one referenced definition per answer, one level deep, with a bounded operand read.
NESTED_CRITERIA_LIMIT = 4
NESTED_OPERAND_BYTES = 4096


async def _nested_group(db, pop, conn, name, operator, label, ref):
    def status(message, target=ref):
        return Fact("nested_definition", label, f"{label} · {message}", target, model_eligible=True)

    span = ObservationSpan
    catalog = await db.scalar(select(MdmConnection.group_catalog_status).where(MdmConnection.id == conn))
    catalog = catalog or {}
    if "ambiguous" in catalog.values():
        return [status("Unknown: conflicting smart and static group catalogs")]
    if any(catalog.get(kind) not in ("observed", "empty") for kind in ("smart", "static")):
        return [status("Unknown: incomplete smart or static group catalog")]
    if catalog.get("census") != "complete":
        return [status("Unknown: group census has not confirmed current definitions")]
    ea_collision = _current_named(conn, SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, ["Computer Group"]).correlate(None).exists()
    groups = _current_named(conn, SUBJECT_COMPUTER_GROUP, [name]).where(~ea_collision).limit(2)
    matches = (await db.scalars(groups)).all()
    if len(matches) != 1:
        return [status("Unknown: no unambiguous current group")]
    gid = matches[0]
    target = Reference("group", f"group:{conn}:{gid}")
    body = ObservationSection.body
    criteria = body["criteria"]
    bounded = [
        case((func.octet_length(criteria[i].cast(Text)) <= NESTED_OPERAND_BYTES, criteria[i]))
        for i in range(NESTED_CRITERIA_LIMIT)
    ]
    length = case((func.jsonb_typeof(criteria) == "array", func.jsonb_array_length(criteria)))
    row = (
        await db.execute(
            group_rows(body["smartGroup"], length, *bounded).where(span.mdm_connection_id == conn, span.subject_id == gid)
        )
    ).one_or_none()
    if row is None:
        return [status("Unknown: referenced definition not collected", target)]
    if catalog["static" if row[0] is False else "smart"] != "observed":
        return [status("Unknown: no current definition in the reported catalog")]
    answer = membership_answers(pop, conn, gid).subquery()
    state = await scoped_read(db, db.scalar(select(answer.c.answer)))
    facts = [
        Fact(
            "nested_membership",
            label + " · Referenced group",
            f"{label} · {operator}; observed membership: {state}",
            target,
            model_eligible=True,
        )
    ]
    if target == ref:
        return [*facts, status("Self-reference; definition not expanded", target)]
    if row[0] is False:
        return [*facts, status("Referenced group is assigned by hand", target)]
    facts.append(status("Referenced smart group", target))
    count = row[1]
    if count is None:
        return [*facts, status("No recorded criteria", target)]
    operands = [operand if isinstance(operand, dict) else {} for operand in row[2 : 2 + count]]
    if not count:
        facts.append(status("No recorded criteria", target))
    facts.extend(await _criterion_facts(db, pop, conn, operands, target, parent=label))
    if count > NESTED_CRITERIA_LIMIT:
        facts.append(status("Additional criteria not read", target))
    return facts


def _criterion_structure(label, item, key, ref):
    """Only recorded, allowlisted syntax and an authorized operand class enter this fact."""
    tokens = []
    conjunction = item.get("andOr")
    if conjunction in ("and", "or"):
        tokens.append("AND" if conjunction == "and" else "OR")
    for field, marker in (("openingParen", "open"), ("closingParen", "close")):
        value = item.get(field)
        if type(value) is bool:
            tokens.append(f"{marker}={'true' if value else 'false'}")
    if key and key.startswith("ea:"):
        tokens.append("extension attribute")
    if tokens:
        return Fact("criterion_structure", label + " · Structure", f"{label} · {', '.join(tokens)}", ref, model_eligible=True)
    return None


async def _criterion_facts(db, pop, conn, criteria, ref, *, parent=None):
    keys = await criterion_keys(db, conn, criteria)
    facts, answers = [], {}
    expanded = False
    for position, item in enumerate(criteria, 1):
        name = item.get("name")
        name = name if isinstance(name, str) else ""
        key = keys.get(name)
        label = f"{parent}.{position}" if parent else f"Criterion {position}"
        # Computer Group is resolved separately and may collide with a same-name EA.
        structure = _criterion_structure(label, item, key if name != "Computer Group" else None, ref)
        if structure:
            facts.append(structure)
        if parent and not item:
            facts.append(
                Fact("nested_definition", label, f"{label} · Unknown: missing or oversized operand", ref, model_eligible=True)
            )
            continue
        # Unresolved nested fields may be quarantined. Retain the recorded grouping without exposing their operands.
        reader_item = (
            item
            if not parent or key
            else {k: item[k] for k in ("priority", "andOr", "openingParen", "closingParen") if k in item}
        )
        if reader_item:
            facts.append(Fact("criterion", label, json.dumps(reader_item, ensure_ascii=False), ref))
        if name == "Computer Group":
            child_name, operator = item.get("value"), item.get("searchType")
            if not isinstance(child_name, str) or not child_name.strip() or operator not in ("member of", "not member of"):
                facts.append(
                    Fact("nested_definition", label, f"{label} · Unknown: unsupported group criterion", ref, model_eligible=True)
                )
            elif parent or expanded:
                limitation = "Further group reference not followed (depth limit)" if parent else "Additional group not read"
                facts.append(Fact("nested_definition", label, f"{label} · {limitation}", ref, model_eligible=True))
            else:
                facts.extend(await _nested_group(db, pop, conn, child_name, operator, label, ref))
                expanded = True
            continue
        if key is None:
            facts.append(Fact("criterion_device_value", label + " · Mac", "Not collected", ref))
            continue
        if key not in answers:
            query = current_answers(pop, key).subquery()
            if parent:
                large = func.octet_length(query.c.answer.cast(Text)) > NESTED_OPERAND_BYTES
                bounded = select(case((large, None), else_=query.c.answer).label("bounded_operand"), large.label("too_large"))
                answers[key] = (await scoped_read(db, db.execute(bounded))).one_or_none() or (None, False)
            else:
                answers[key] = await scoped_read(db, db.scalar(select(query.c.answer))), False
        value, too_large = answers[key]
        target = Reference("attribute", key)
        attribute = BUILTINS.get(key)
        plain = attribute is not None and attribute.classification == "plain"
        facts.append(Fact("criterion_field", label + " · Field", name, target, model_eligible=plain))
        operator, threshold = item.get("searchType"), item.get("value")
        comparable = name in {"Operating System Version", "Model Identifier"}
        if name in {"Total Number of Cores", "Total RAM MB", "Number of Processors", "Available RAM Slots"}:
            comparable = isinstance(threshold, str) and threshold.isascii() and threshold.isdecimal() and len(threshold) <= 9
            threshold = int(threshold) if comparable else None
        if (
            comparable
            and isinstance(operator, str)
            and operator.casefold() in OPERATORS
            and shareable_value(attribute, threshold)
        ):
            comparison = f"{label} · {name}: {operator.casefold()} {threshold}"
            facts.append(Fact("criterion_comparison", label + " · Comparison", comparison, target, model_eligible=True))
        if too_large:
            facts.append(
                Fact(
                    "criterion_device_value",
                    label + " · Mac",
                    f"{label} · Not read: Mac value exceeds 4 KiB",
                    target,
                    model_eligible=True,
                )
            )
            continue
        shown = display_value(value, key.startswith("ea:") and value is not None)
        # Preserve the pairing in the model JSON, which deliberately drops reader labels.
        share = shareable_value(attribute, value)
        shown = f"{label} · {name}: {shown}" if share else shown
        facts.append(Fact("criterion_device_value", label + " · Mac", shown, target, model_eligible=share))
    return facts


async def group_facts(db, device_id, key, settings, device_scope):
    if "inventory" not in settings.sources:
        raise ValueError("inventory_disabled")
    scope = device_scope or DeviceScope()
    await scoped_read(db, prepare_scope(db, scope))
    selected = scoped_devices(scope)
    pop = select(selected).where(selected.c.id == device_id).subquery()
    mac = (await scoped_read(db, db.execute(select(pop)))).one_or_none()
    prefix = f"group:{mac.mdm_connection_id}:" if mac else ""
    gid = key.removeprefix(prefix)
    if not mac or not gid or gid == key:
        raise ValueError("group_subject_unavailable")
    conn = mac.mdm_connection_id
    span = ObservationSpan
    identity = (span.mdm_connection_id == conn, span.subject_id == gid, span.subject_kind == SUBJECT_COMPUTER_GROUP)
    if await db.scalar(select(span.id).where(*identity, span.is_current)) is None:
        raise ValueError("group_subject_unavailable")
    ref = Reference("group", key)
    answer = membership_answers(pop, conn, gid).subquery()
    state = await scoped_read(db, db.scalar(select(answer.c.answer)))
    facts = [Fact("membership", "Membership at last inventory", state, ref, model_eligible=True)]
    if "change_log" in settings.sources:
        facts.append(await scoped_read(db, _since(db, pop, mac, conn, gid, state)))
    if "definitions" not in settings.sources:
        return facts
    body = await db.scalar(group_rows(ObservationSection.body).where(*identity))
    if body is None:
        return [*facts, Fact("definition_status", "Group definition", "Not collected", ref)]
    static = body.get("smartGroup") is False
    basis = "Assigned by hand" if static else "Jamf smart group membership at last inventory"
    facts.append(Fact("membership_basis", "Membership basis", basis, ref, model_eligible=True))
    if static:
        return facts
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
    last_edit = stamp.isoformat() if stamp else "No recorded criteria change"
    facts.append(Fact("criteria_changed", "Last criteria change", last_edit, ref, model_eligible=bool(stamp)))
    return facts + await _criterion_facts(db, pop, conn, body.get("criteria", []), ref)
