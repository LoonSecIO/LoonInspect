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
from app.core.device_scope_queries import prepare_scope
from app.core.explain_attribute import display_value, shareable_value
from app.core.group_membership import group_rows, membership_answers, membership_transitions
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
REGISTRY_KEYS = {a.label.casefold(): a.key for a in inventory_attributes(EffectivePolicy())}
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

    transitions = membership_transitions(pop, same_mac, conn, gid).with_only_columns(span.id)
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
            )
        )
        if row:
            ref = Reference("change", str(row.id))
            return Fact("membership_since", "Membership since", row.observed_at.isoformat(), ref, model_eligible=True)
    return Fact("membership_since", "Membership since", "No confirming membership change recorded")


async def _criterion_facts(db, pop, conn, criteria, ref):
    if not criteria:
        return []
    span = ObservationSpan
    names = {item.get("name") for item in criteria if isinstance(item.get("name"), str)}
    candidates = defaultdict(list)
    rows = select(span.label, span.subject_id).where(
        span.is_current,
        span.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
        span.mdm_connection_id == conn,
        span.label.in_(names),
    )
    for label, definition in await db.execute(rows):
        candidates[label].append(definition)
    visible = set(
        await db.scalars(
            visible_definitions().with_only_columns(span.subject_id).where(span.mdm_connection_id == conn, span.label.in_(names))
        )
    )
    departed = await open_departures(db, subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION)
    builtin = {a.key: a for a in inventory_attributes(EffectivePolicy())}
    facts, answers = [], {}
    for position, item in enumerate(criteria, 1):
        name = item.get("name")
        name = name if isinstance(name, str) else ""
        ids = candidates[name]
        key = CRITERION_FIELDS.get(name) if not ids else None
        if name not in CRITERION_FIELDS and len(ids) == 1 and ids[0] in visible and (conn, ids[0]) not in departed:
            key = f"ea:{conn}:{ids[0]}"
        label = f"Criterion {position}"
        facts.append(Fact("criterion", label, json.dumps(item, ensure_ascii=False), ref))
        if key is None:
            facts.append(Fact("criterion_device_value", label + " · Mac", "Not collected", ref))
            continue
        if key not in answers:
            query = current_answers(pop, key).subquery()
            answers[key] = await db.scalar(select(query.c.answer))
        value = answers[key]
        target = Reference("attribute", key)
        facts.append(
            Fact(
                "criterion_field",
                label + " · Field",
                name,
                target,
                model_eligible=key in builtin and builtin[key].classification == "plain",
            )
        )
        operator, threshold = item.get("searchType"), item.get("value")
        comparable = name in {"Operating System Version", "Model Identifier"}
        if name in {"Total Number of Cores", "Total RAM MB", "Number of Processors", "Available RAM Slots"}:
            comparable = isinstance(threshold, str) and threshold.isascii() and threshold.isdecimal() and len(threshold) <= 9
            threshold = int(threshold) if comparable else None
        if (
            comparable
            and isinstance(operator, str)
            and operator.casefold() in OPERATORS
            and shareable_value(builtin.get(key), threshold)
        ):
            comparison = f"{label} · {name}: {operator.casefold()} {threshold}"
            facts.append(Fact("criterion_comparison", label + " · Comparison", comparison, target, model_eligible=True))
        shown = display_value(value, key.startswith("ea:") and value is not None)
        # Preserve the pairing in the model JSON, which deliberately drops reader labels.
        share = shareable_value(builtin.get(key), value)
        facts.append(
            Fact(
                "criterion_device_value",
                label + " · Mac",
                f"{label} · {name}: {shown}" if share else shown,
                target,
                model_eligible=share,
            )
        )
    return facts


async def group_facts(db, device_id, key, settings, device_scope):
    if "inventory" not in settings.sources:
        raise ValueError("inventory_disabled")
    scope = device_scope or DeviceScope()
    await prepare_scope(db, scope)
    selected = scoped_devices(scope)
    pop = select(selected).where(selected.c.id == device_id).subquery()
    mac = (await db.execute(select(pop))).one_or_none()
    kind, _, identity_key = key.partition(":")
    connection, separator, gid = identity_key.partition(":")
    if not mac or not separator or not gid or kind != "group" or connection != str(mac.mdm_connection_id):
        raise ValueError("group_subject_unavailable")
    conn = mac.mdm_connection_id
    span = ObservationSpan
    identity = (span.mdm_connection_id == conn, span.subject_id == gid, span.subject_kind == SUBJECT_COMPUTER_GROUP)
    if await db.scalar(select(span.id).where(*identity, span.is_current)) is None:
        raise ValueError("group_subject_unavailable")
    ref = Reference("group", key)
    answer = membership_answers(pop, conn, gid).subquery()
    state = await db.scalar(select(answer.c.answer))
    facts = [Fact("membership", "Membership at last inventory", state, ref, model_eligible=True)]
    if "change_log" in settings.sources:
        facts.append(await _since(db, pop, mac, conn, gid, state))
    if "definitions" in settings.sources:
        body = await db.scalar(group_rows(ObservationSection.body).where(*identity))
        if body is None:
            facts.append(Fact("definition_status", "Group definition", "Not collected", ref))
        else:
            static = body.get("smartGroup") is False
            basis = "Assigned by hand" if static else "Jamf smart group membership at last inventory"
            facts.append(Fact("membership_basis", "Membership basis", basis, ref, model_eligible=True))
            if not static:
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
                facts.append(
                    Fact(
                        "criteria_changed",
                        "Last criteria change",
                        stamp.isoformat() if stamp else "No recorded criteria change",
                        ref,
                        model_eligible=bool(stamp),
                    )
                )
                facts.extend(await _criterion_facts(db, pop, conn, body.get("criteria", []), ref))
    return facts
