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
from app.models.schema import DeviceChange, ObservationSection, ObservationSpan
from app.observations.departure import open_departures
from app.schemas.patch_plans import DeviceScope

FIELDS_BY_SOURCE = {
    "inventory": frozenset({"membership", "criterion_device_value"}),
    "change_log": frozenset({"membership_since"}),
    "definitions": frozenset({"membership_basis", "criteria_changed", "criterion_field", "criterion_comparison"}),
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


async def criterion_keys(db, conn, criteria):
    """Resolve only unambiguous Jamf criterion names on this connection."""
    if not criteria:
        return {}
    span = ObservationSpan
    names = {item.get("name") for item in criteria if isinstance(item.get("name"), str)}
    candidates = defaultdict(list)
    visible = (
        visible_definitions()
        .where(span.mdm_connection_id == conn, span.label.in_(names))
        .with_only_columns(span.id)
        .correlate(None)
    )
    rows = select(span.label, span.subject_id, span.id.in_(visible)).where(
        span.is_current,
        span.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
        span.mdm_connection_id == conn,
        span.label.in_(names),
    )
    departed = await open_departures(db, subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, connection_id=conn)
    for label, definition, eligible in await db.execute(rows):
        key = f"ea:{conn}:{definition}" if eligible and (conn, definition) not in departed else None
        candidates[label].append(key)
    for name in names.intersection(CRITERION_FIELDS):
        candidates[name].append(CRITERION_FIELDS[name])
    return {name: keys[0] for name, keys in candidates.items() if len(keys) == 1 and keys[0] is not None}


async def _criterion_facts(db, pop, conn, criteria, ref):
    keys = await criterion_keys(db, conn, criteria)
    facts, answers = [], {}
    for position, item in enumerate(criteria, 1):
        name = item.get("name")
        name = name if isinstance(name, str) else ""
        key = keys.get(name)
        label = f"Criterion {position}"
        facts.append(Fact("criterion", label, json.dumps(item, ensure_ascii=False), ref))
        if key is None:
            facts.append(Fact("criterion_device_value", label + " · Mac", "Not collected", ref))
            continue
        if key not in answers:
            query = current_answers(pop, key).subquery()
            answers[key] = await scoped_read(db, db.scalar(select(query.c.answer)))
        value = answers[key]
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
