"""The Jamf observation contract, v0 — what a change *is*.

LoonInspect's value is diffing stored observations of a device over time. That makes
the normalized shape of an observation the one thing in this codebase that is genuinely
hard to change: a later reshape does not merely break consumers, it manufactures phantom
diffs at the migration boundary and corrupts the change stream itself. So the shape is
a versioned contract, frozen in docs/jamf-observations.md and asserted as literal digests
in tests/test_jamf_observation_contract.py, and it changes only behind a new version
string — never in place.

Everything here is pure: raw Jamf Pro API JSON in, canonical documents and SHA-256
digests out. No I/O, no session, no clock.

The model, top to bottom:

  head      one digest per (subject, aperture) over the map {section: digest}
  section   one digest per Jamf inventory section — a scalar document (general,
            hardware, …) or the sorted set of entry digests (applications, …)
  entry     one digest per content-addressed item (an application, a certificate, …)
            deduplicated across the whole fleet

Three rules decide what reaches a digest:

1. **Allowlist, not denylist.** Every section names the fields that are hashed. A field
   Jamf adds in a later release is ignored until a contract version chooses to include
   it, so a Jamf upgrade can never change every device's digest overnight. Telemetry
   (contact times, IPs, battery, disk free, sizes, "update available", certificate
   status) is simply not listed.
2. **Names of Jamf objects are labels, not content.** A smart group, an extension
   attribute, a configuration profile, a site, or a PreStage can be renamed by an admin
   without anything changing on any device. Their ids are hashed; their names ride
   alongside as labels (entry labels, or the group's own definition observation). The
   exception is content that *is* a name — an application's name, a certificate's
   common name, a local account's username.
3. **Absence is absence.** null, "", [], {} and a missing key are the same thing.
   Strings are NFC-normalized and stripped. Timestamps that survive the allowlist are
   reduced to UTC whole seconds. Lists that carry no order (EA values, FileVault users,
   entry sets) are sorted.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.observations.contract import (
    SUBJECT_COMPUTER,
    SUBJECT_COMPUTER_GROUP,
    SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
    Aperture,
    Entry,
    Observation,
    SectionContent,
)

CONTRACT_VERSION = "v0"

# Hash-domain separation: the payload hashed is DOMAIN ␟ version ␟ kind ␟ canonical JSON,
# so an entry digest can never equal a section digest for the same bytes, and neither
# can collide with app.core.content_keys, which hashes under its own domain. U+001F is
# the same joiner content_keys uses and is stripped from every string for the same
# reason: a delimiter that can occur in data is two digests for one thing.
_DOMAIN = "loon.jamf.observation"
_SEPARATOR = "\x1f"
_PREFIX = f"{CONTRACT_VERSION}:"

# Allowlist markers. `True` keeps the field as-is; TS reduces a timestamp to UTC whole
# seconds (date-only strings pass through); SORTED sorts a list of strings; a nested
# mapping recurses.
TS = "timestamp"
SORTED = "sorted-strings"

Allow = Mapping[str, Any]


# --- canonical values ---------------------------------------------------------------


# What no column can hold: U+0000 (Postgres text refuses the byte, JSONB the `\u0000` escape) and
# any UTF-16 surrogate code point. JSON may carry a lone `\udXXX` escape, Python decodes it to a
# code point no UTF-8 encoder accepts, and `digest` below used to raise on it. Every string that
# carried either one failed its Mac's ingest, so dropping them moves no digest that was ever stored.
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")

# The mark a value cut to fit its column ends in. One character, so the cut keeps width - 1 of the
# value's own and the result still fits: `String(n)` counts characters, not bytes. An ellipsis
# because a reader sees it as "there was more" without being told, and unlike three dots it is not
# how a version or a name is ordinarily spelled. A value that already fits is never marked.
SHORTENED = "…"

# The widths of the columns an Observation's unhashed strings land in (`app.models.schema`): a
# label on `observation_spans` and `observation_entries` (a computer, group, profile or extension
# attribute name), and the three identifiers a span carries beside its digests. Pinned to the
# schema in tests/test_fleet_strings.py.
LABEL_WIDTH = 255
IDENTIFIER_WIDTH = 64


def storable(value: str) -> str:
    """`value` without the characters no column holds (`_UNSTORABLE`); otherwise untouched."""
    return _UNSTORABLE.sub("", value)


def fit(value: str, width: int) -> str:
    """`value`, storable, cut to `width` characters and ending in `SHORTENED` when it was longer.

    For the strings a Mac or a Jamf admin chooses that land in a fixed-width column: a value one
    character over the width used to be refused at the flush, which rolled the whole Mac back on
    every sweep — its apps, findings and last-seen frozen for as long as the value stayed. Cut and
    marked, the Mac records and the row says it was shortened. Only ever applied to what is stored
    beside a digest, never to hashed content: the ledger keeps the whole value, so a value that
    shrinks back under the width is a real change, not a phantom one.
    """
    text = storable(value)
    return text if len(text) <= width else text[: width - 1] + SHORTENED


def canonical_string(value: str) -> str:
    return unicodedata.normalize("NFC", storable(value)).strip().replace(_SEPARATOR, "")


_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})$")


def canonical_timestamp(value: str) -> str:
    """UTC whole seconds, `YYYY-MM-DDTHH:MM:SSZ`. Jamf emits millisecond precision on
    some fields and none on others, and sub-second precision on an enrollment date
    carries no information — normalizing it means the format Jamf happens to use is
    not part of the digest. Anything that is not an ISO-8601 datetime (a date-only
    string, or garbage) is returned verbatim rather than guessed at."""
    text = value.strip()
    if not _TS_RE.match(text):
        return text
    try:
        parsed = datetime.fromisoformat(re.sub(r"\.\d+", "", text).replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_jamf_datetime(value: str | None) -> datetime | None:
    """A real datetime for fields the ledger needs as time (reportDate), not as
    content. Same parse as canonical_timestamp, without the formatting."""
    if not value or not _TS_RE.match(value.strip()):
        return None
    try:
        parsed = datetime.fromisoformat(re.sub(r"\.\d+", "", value.strip()).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _prune(value: Any) -> Any:
    """Canonicalize strings and drop every spelling of absence, recursively.

    Returns None for anything that reduces to nothing, so a caller can drop the key.
    Booleans and numbers are kept as-is — `False` and `0` are values, not absence.
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = canonical_string(value)
        return text or None
    if isinstance(value, bool | int | float):
        return value
    if isinstance(value, Mapping):
        out = {}
        for key in sorted(value):
            pruned = _prune(value[key])
            if pruned is not None:
                out[str(key)] = pruned
        return out or None
    if isinstance(value, list | tuple):
        items = [item for item in (_prune(v) for v in value) if item is not None]
        return items or None
    # Anything exotic is stringified rather than rejected; the allowlist should have
    # kept it out, and failing a sweep over one odd value is the wrong trade.
    text = canonical_string(str(value))
    return text or None


def canonical_json(value: Any) -> str:
    """Sorted keys, no whitespace, UTF-8 as-is. The bytes that are hashed."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(kind: str, canonical: str) -> str:
    payload = _SEPARATOR.join([_DOMAIN, CONTRACT_VERSION, kind, canonical])
    return _PREFIX + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _select(value: Any, allow: Allow) -> dict:
    """Apply an allowlist to a raw object. Keys not named are dropped; named keys are
    kept, reduced, or recursed into per their marker. Absent keys stay absent."""
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, Any] = {}
    for key, rule in allow.items():
        if key not in value:
            continue
        raw = value[key]
        if rule is True:
            out[key] = raw
        elif rule == TS:
            out[key] = canonical_timestamp(raw) if isinstance(raw, str) else raw
        elif rule == SORTED:
            if isinstance(raw, list | tuple):
                out[key] = sorted(canonical_string(str(item)) for item in raw if item is not None)
            else:
                out[key] = raw
        elif isinstance(rule, Mapping):
            out[key] = _select(raw, rule)
    return out


def canonical_document(value: Any, allow: Allow) -> dict:
    return _prune(_select(value, allow)) or {}


# --- the v0 section registry --------------------------------------------------------


@dataclass(frozen=True)
class SectionSpec:
    name: str  # the contract's name, and the key in every head's section map
    jamf_section: str  # the value for computers-inventory's `section` parameter
    response_key: str  # where it lives in the API object
    fields: Allow | None = None  # scalar sections
    entry_kind: str | None = None  # list sections
    entry_fields: Allow | None = None
    entry_label: str | None = None  # the raw field carried as a label, never hashed

    @property
    def is_list(self) -> bool:
        return self.entry_kind is not None


_GENERAL: Allow = {
    "name": True,
    "platform": True,
    "barcode1": True,
    "barcode2": True,
    "assetTag": True,
    "remoteManagement": {"managed": True},
    "supervised": True,
    "mdmCapable": {"capable": True},
    "lastEnrolledDate": TS,
    "mdmProfileExpiration": TS,
    "initialEntryDate": TS,
    "distributionPoint": True,
    # objectName is the PreStage's display name — a label (rule 2).
    "enrollmentMethod": {"id": True, "objectType": True},
    # site.name likewise; the id is the site.
    "site": {"id": True},
    "itunesStoreAccountActive": True,
    "enrolledViaAutomatedDeviceEnrollment": True,
    "userApprovedMdm": True,
    "declarativeDeviceManagementEnabled": True,
    "managementId": True,
    "jamfBinaryVersion": True,
    # Not listed, deliberately: lastIpAddress, lastReportedIp*, reportDate,
    # lastContactTime, lastCloudBackupDate, lastLoggedInUsername* and their timestamps,
    # mdmCapable.capableUsers/userManagementInfo, extensionAttributes (merged into the
    # extension_attributes section).
}

_HARDWARE: Allow = {
    "make": True,
    "model": True,
    "modelIdentifier": True,
    "serialNumber": True,
    "processorSpeedMhz": True,
    "processorCount": True,
    "coreCount": True,
    "processorType": True,
    "processorArchitecture": True,
    "busSpeedMhz": True,
    "cacheSizeKilobytes": True,
    "networkAdapterType": True,
    "macAddress": True,
    "altNetworkAdapterType": True,
    "altMacAddress": True,
    "totalRamMegabytes": True,
    "openRamSlots": True,
    "smcVersion": True,
    "opticalDrive": True,
    "bootRom": True,
    "bleCapable": True,
    "supportsIosAppInstalls": True,
    "appleSilicon": True,
    "provisioningUdid": True,
    # Not listed: batteryCapacityPercent, batteryHealth, nicSpeed (link speed varies
    # per connection), extensionAttributes.
}

_OPERATING_SYSTEM: Allow = {
    "name": True,
    "version": True,
    "build": True,
    "supplementalBuildVersion": True,
    "rapidSecurityResponse": True,
    "activeDirectoryStatus": True,
    "fileVault2Status": True,
    "softwareUpdateDeviceId": True,
}

_USER_AND_LOCATION: Allow = {
    "username": True,
    "realname": True,
    "email": True,
    "position": True,
    "phone": True,
    "departmentId": True,
    "buildingId": True,
    "room": True,
}

_PURCHASING: Allow = {
    "purchased": True,
    "leased": True,
    "poNumber": True,
    "vendor": True,
    "appleCareId": True,
    "purchasePrice": True,
    "purchasingAccount": True,
    "purchasingContact": True,
    "poDate": TS,
    "warrantyDate": TS,
    "leaseDate": TS,
    "lifeExpectancy": True,
}

_SECURITY: Allow = {
    "sipStatus": True,
    "gatekeeperStatus": True,
    "xprotectVersion": True,
    "autoLoginDisabled": True,
    "remoteDesktopEnabled": True,
    "activationLockEnabled": True,
    "recoveryLockEnabled": True,
    "firewallEnabled": True,
    "secureBootLevel": True,
    "externalBootLevel": True,
    "bootstrapTokenAllowed": True,
    "bootstrapTokenEscrowedStatus": True,
    "attestationStatus": True,
    # Not listed: lastAttestationAttempt, lastSuccessfulAttestation.
}

_DISK_ENCRYPTION: Allow = {
    # partitionFileVault2Percent is progress, not state.
    "bootPartitionEncryptionDetails": {"partitionName": True, "partitionFileVault2State": True},
    "individualRecoveryKeyValidityStatus": True,
    "institutionalRecoveryKeyPresent": True,
    "diskEncryptionConfigurationName": True,
    "fileVault2Enabled": True,
    "fileVault2EnabledUserNames": SORTED,
    "fileVault2EligibilityMessage": True,
}

# The COMPUTER application allowlist, not the universal one (#237). `path` and
# `macAppStore` are macOS-only: a Jamf mobile application object carries neither, and
# carries fields this list does not model (`identifier`, `shortVersion`,
# `managementStatus`, `validationStatus`). Applying this list to a mobile record would
# hash a mostly-absent document — and absence is absence (rule 3), so it would hash
# *differently but plausibly*, which is worse than failing. The mobile allowlist is its
# own table, written from a captured record (#238), never an extension of this one.
_APPLICATION: Allow = {
    "name": True,
    "path": True,
    "version": True,
    # Jamf Pro 11.31 started reporting both bundle version fields alongside `version`
    # (which equals cfBundleShortVersionString). Both are content: a build bump under
    # the same marketing version is a real change. Older servers omit them, and
    # absence is absence, so their digests are unaffected until the server upgrades —
    # which is an aperture change, because the Jamf version is in the aperture.
    "cfBundleShortVersionString": True,
    "cfBundleVersion": True,
    "bundleId": True,
    "macAppStore": True,
    # Not listed: sizeMegabytes, updateAvailable, externalVersionId.
}

_EXTENSION_ATTRIBUTE: Allow = {
    "definitionId": True,
    "values": SORTED,
    # name is the label; dataType/inputType/options/description/enabled describe the
    # definition, not the device.
}

_GROUP_MEMBERSHIP: Allow = {
    "groupId": True,
    "smartGroup": True,
    # groupName is the label; groupDescription describes the definition.
}

_CONFIGURATION_PROFILE: Allow = {
    "id": True,
    "profileIdentifier": True,
    "uuid": True,
    "removable": True,
    "username": True,
    # displayName is the label; lastInstalled is a timestamp of delivery, not state.
}

_LOCAL_USER_ACCOUNT: Allow = {
    "uid": True,
    "userGuid": True,
    "username": True,
    "fullName": True,
    "admin": True,
    "homeDirectory": True,
    "fileVault2Enabled": True,
    "userAccountType": True,
    "passwordMinLength": True,
    "passwordMaxAge": True,
    "passwordMinComplexCharacters": True,
    "passwordHistoryDepth": True,
    "passwordRequireAlphanumeric": True,
    "computerAzureActiveDirectoryId": True,
    "userAzureActiveDirectoryId": True,
    "azureActiveDirectoryId": True,
    # Not listed: homeDirectorySizeMb.
}

_CERTIFICATE: Allow = {
    "commonName": True,
    "identity": True,
    "expirationDate": TS,
    "username": True,
    "subjectName": True,
    "serialNumber": True,
    "sha1Fingerprint": True,
    "issuedDate": TS,
    # Not listed: lifecycleStatus and certificateStatus — Jamf derives both from the
    # dates above and the clock, so they flip with no change on the device.
}

_SOFTWARE_UPDATE: Allow = {
    "name": True,
    "version": True,
    "packageName": True,
}

# The COMPUTER section registry — `computers-inventory`'s section vocabulary verbatim —
# and not the universal one (#237): seven of these fourteen have no mobile counterpart,
# and Jamf's mobile detail carries sections this table does not model. It is reached by
# name as `COMPUTER_SECTIONS` and by object through `SECTION_REGISTRIES` below (#235).
#
# The entry kinds here are this contract's own, and that is load-bearing.
# `observation_entries` de-duplicates tenant-wide on `(tenant_id, digest)`, and a digest
# is `_DOMAIN ␟ version ␟ kind ␟ canonical` — so two contracts that spelled the same
# kind for the same bytes would share one content-addressed row, silently. The decision,
# taken in writing rather than left to be discovered (#237): a second object's contract
# namespaces its entry kinds (`mobile_application`, never `application`), which separates
# its digests through the recipe as it stands, with no change to `_DOMAIN` and no
# migration. `tests/test_jamf_observation_contract.py` pins the kinds this table owns
# and the separation the recipe gives a differently named one.
SECTIONS: dict[str, SectionSpec] = {
    spec.name: spec
    for spec in (
        SectionSpec("general", "GENERAL", "general", fields=_GENERAL),
        SectionSpec("hardware", "HARDWARE", "hardware", fields=_HARDWARE),
        SectionSpec("operating_system", "OPERATING_SYSTEM", "operatingSystem", fields=_OPERATING_SYSTEM),
        SectionSpec("user_and_location", "USER_AND_LOCATION", "userAndLocation", fields=_USER_AND_LOCATION),
        SectionSpec("purchasing", "PURCHASING", "purchasing", fields=_PURCHASING),
        SectionSpec("security", "SECURITY", "security", fields=_SECURITY),
        SectionSpec("disk_encryption", "DISK_ENCRYPTION", "diskEncryption", fields=_DISK_ENCRYPTION),
        SectionSpec(
            "applications",
            "APPLICATIONS",
            "applications",
            entry_kind="application",
            entry_fields=_APPLICATION,
        ),
        SectionSpec(
            "extension_attributes",
            "EXTENSION_ATTRIBUTES",
            "extensionAttributes",
            entry_kind="extension_attribute",
            entry_fields=_EXTENSION_ATTRIBUTE,
            entry_label="name",
        ),
        SectionSpec(
            "group_memberships",
            "GROUP_MEMBERSHIPS",
            "groupMemberships",
            entry_kind="group_membership",
            entry_fields=_GROUP_MEMBERSHIP,
            entry_label="groupName",
        ),
        SectionSpec(
            "configuration_profiles",
            "CONFIGURATION_PROFILES",
            "configurationProfiles",
            entry_kind="configuration_profile",
            entry_fields=_CONFIGURATION_PROFILE,
            entry_label="displayName",
        ),
        SectionSpec(
            "local_user_accounts",
            "LOCAL_USER_ACCOUNTS",
            "localUserAccounts",
            entry_kind="local_user_account",
            entry_fields=_LOCAL_USER_ACCOUNT,
        ),
        SectionSpec(
            "certificates",
            "CERTIFICATES",
            "certificates",
            entry_kind="certificate",
            entry_fields=_CERTIFICATE,
        ),
        SectionSpec(
            "software_updates",
            "SOFTWARE_UPDATES",
            "softwareUpdates",
            entry_kind="software_update",
            entry_fields=_SOFTWARE_UPDATE,
        ),
    )
}

# The whole of v0. A sweep requests exactly these; an ingest profile (#27) may narrow
# the set, and the narrowing is recorded in the aperture so it reads as a scope change
# rather than as every omitted section "disappearing".
V0_SECTIONS: tuple[str, ...] = tuple(SECTIONS)

# Extension attributes are reported in SIX places — a top-level array, and one nested
# inside each of the five sections an admin can choose as an EA's "inventory display".
# These are the five. The contract merges all six into one section keyed by definition
# id, so moving an EA between display sections in Jamf changes nothing here; the
# current-state view keeps the section it was found under as `source` (#197). The two
# are meant to disagree and must not be reconciled — docs/jamf-observations.md §7.
#
# Expected, not exhaustive: `hoist_extension_attributes` discovers the arrays by walking
# the record, so a display section Jamf adds later is found and reported rather than
# dropped. This tuple serves the aperture only — `with_extension_attribute_carriers` is
# what makes a collection that asks for EAs also read the sections they are displayed
# under, and the collection editor reads it to say which sections those are.
EXTENSION_ATTRIBUTE_CARRIERS: tuple[str, ...] = (
    "general",
    "hardware",
    "operating_system",
    "user_and_location",
    "purchasing",
)

GROUP_DEFINITION_SECTION = "definition"
# One `definition` section per definition subject, group or extension attribute.
DEFINITION_SECTION = GROUP_DEFINITION_SECTION

# The section registries, keyed by the Jamf OBJECT they describe (#235). `SECTIONS`
# above is the computer object's table and has been the only one; Jamf's mobile-device
# object is a second endpoint with a second aperture and — seven of these fourteen
# sections have no mobile counterpart — a second table, not a subset of this one. That
# table needs a record captured from the demo unit before it can be written (#238), so
# it is absent here rather than guessed: a reader of this mapping asks for an object and
# either gets its table or is told there is none, which is what `sections_for` is for.
#
# Two axes, and this is the object one. The wire's platform segment branches by the
# device's OS — `mac`, and `ios` / `ipados` / `tvos` / `visionos` share one mobile object
# — so `app.core.wire_vocabulary.PLATFORM_SUBJECTS` is where an OS value is mapped to the
# object whose registry it reads (docs/mobile-devices.md §2).
COMPUTER_SECTIONS = SECTIONS
SECTION_REGISTRIES: dict[str, dict[str, SectionSpec]] = {SUBJECT_COMPUTER: COMPUTER_SECTIONS}


def sections_for(subject_kind: str) -> dict[str, SectionSpec]:
    """The section table for one Jamf object, or a ValueError naming the object that has
    none — never a silent fall-through to the computer table."""
    try:
        return SECTION_REGISTRIES[subject_kind]
    except KeyError:
        raise ValueError(
            f"no section registry for the {subject_kind!r} object; the contract knows "
            f"{sorted(SECTION_REGISTRIES)} (docs/mobile-devices.md §3, P-7)"
        ) from None


def jamf_section_param(sections: Iterable[str]) -> str:
    """The `section` query parameter for computers-inventory, in registry order."""
    wanted = set(sections)
    return ",".join(spec.jamf_section for spec in SECTIONS.values() if spec.name in wanted)


def with_extension_attribute_carriers(sections: Iterable[str]) -> tuple[str, ...]:
    """The aperture a request needs: when `extension_attributes` is asked for, the five
    display sections come with it, appended in registry order after the caller's own.

    Nested EAs arrive inside their display section's object, so a collection that
    dropped `purchasing` to save bytes was silently dropping every EA an admin displays
    under Purchasing — the section picker was a hidden EA picker, and nothing said so
    (#197). Ruled: the carriers are forced in rather than warned about. They are the
    five cheapest sections in the contract (one small object per device each; the cost
    lives in applications, certificates and accounts), the aperture then records what
    was actually read, and the alternative — naming the EAs about to be lost at save
    time — needs the EA-definition fetch that does not exist yet.

    Applied wherever an aperture is built from a collection: at save
    (app.api.collections._validate_scope), at the top of a sweep
    (app.mdm.service.sweep_jamf_connection) and on the webhook path (app.mdm.service.webhook_scope),
    so a row saved before this rule behaves like one saved after it. Idempotent,
    order-preserving, a no-op without EAs, and it never drops a name it does not know:
    canonicalize_computer is the place an unknown section is refused.
    """
    present = list(dict.fromkeys(sections))
    if "extension_attributes" in present:
        present.extend(name for name in EXTENSION_ATTRIBUTE_CARRIERS if name not in present)
    return tuple(present)


# --- computers ----------------------------------------------------------------------


def has_group_id(item: Any) -> bool:
    gid = item.get("groupId") if isinstance(item, Mapping) else None
    return type(gid) is int or (isinstance(gid, str) and bool(canonical_string(gid).strip()))


def _scalar_section(spec: SectionSpec, raw: Mapping) -> SectionContent:
    body = canonical_document(raw.get(spec.response_key), spec.fields or {})
    return SectionContent(name=spec.name, digest=digest(f"section:{spec.name}", canonical_json(body)), body=body)


def _entries(spec: SectionSpec, items: Iterable[Any]) -> tuple[Entry, ...]:
    by_digest: dict[str, Entry] = {}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        body = canonical_document(item, spec.entry_fields or {})
        if not body:
            continue
        entry_digest = digest(f"entry:{spec.entry_kind}", canonical_json(body))
        if entry_digest in by_digest:
            continue
        label = None
        if spec.entry_label:
            raw_label = item.get(spec.entry_label)
            label = fit(canonical_string(raw_label), LABEL_WIDTH) or None if isinstance(raw_label, str) else None
        by_digest[entry_digest] = Entry(kind=spec.entry_kind or "", digest=entry_digest, body=body, label=label)
    return tuple(by_digest[key] for key in sorted(by_digest))


def _list_section(spec: SectionSpec, items: Iterable[Any]) -> SectionContent:
    entries = _entries(spec, items)
    # The section digest covers the sorted set of entry digests, not the entries'
    # bodies, so it is order-independent and cheap to recompute from the stored map.
    canonical = canonical_json([entry.digest for entry in entries])
    return SectionContent(name=spec.name, digest=digest(f"section:{spec.name}", canonical), entries=entries)


# --- extension attributes: the hoist ------------------------------------------------

# The key Jamf uses for every extension-attribute array — at the top level of the record
# and inside each display section alike.
EXTENSION_ATTRIBUTES_KEY = "extensionAttributes"


@dataclass(frozen=True)
class HoistedExtensionAttribute:
    """One EA as Jamf reported it, and where. `source` is the response key the array was
    found under: `extensionAttributes` for the top-level array, else the display section
    (`general`, `hardware`, `operatingSystem`, `userAndLocation`, `purchasing`)."""

    item: Mapping[str, Any]
    source: str


@dataclass(frozen=True)
class ExtensionAttributeHoist:
    """What `hoist_extension_attributes` found.

    `items` — every admitted EA with its source, quarantine applied; the top-level array
      first, then the sections in the order the record lists them.
    `computer` — a shallow copy of the record with every `extensionAttributes` array
      removed, top-level and nested, so no section object still carries one: a section
      event on the wire must never ship a partial EA list beside the real one. The
      caller's record is not touched.
    `unadmitted` — sources that carried a non-empty array the aperture did not admit,
      for the caller to surface: a display section outside the requested set, or a key
      the contract has no section for. Empty unless `extension_attributes` was requested.
    """

    items: tuple[HoistedExtensionAttribute, ...]
    computer: dict[str, Any]
    unadmitted: tuple[str, ...]


def hoist_extension_attributes(
    raw: Mapping, *, sections: Iterable[str], quarantined: Iterable[str] = ()
) -> ExtensionAttributeHoist:
    """Gather every extension attribute in one computer record into one list — the single
    implementation the observation contract and the current-state normalizer both use.

    #197: the merge existed once, in the contract, and not at all in the normalizer, so
    every EA an admin displayed on a section tab reached the ledger and never the
    product or the wire — two truths about one device, and the one silently dropped
    included the EDR sensor version. Two copies is how that recurs; this is the one.

    Discovery-driven: the top-level array and every mapping-valued key carrying one are
    taken — not a hard-coded list of five — so a display section Jamf adds later is
    found. Admission is the aperture's: the top-level array counts when
    `extension_attributes` is requested; a nested array counts when its section is
    requested too. A nested array whose section is *not* requested, or whose key the
    contract has no section for, is stripped from the copy and named in `unadmitted`
    rather than merged: a sweep cannot request a section the contract cannot name, so
    admitting it would make a detail fetch (every section) and a sweep page (the
    requested ones) disagree about one device, which is the invariant the merge exists
    to keep. Adding the section to SECTIONS and EXTENSION_ATTRIBUTE_CARRIERS is the fix;
    the warning the normalizer logs from `unadmitted` is what says it is needed.

    Quarantined definition ids are dropped here, so neither path can forget to. One
    level deep on purpose: Jamf nests the array directly under the section object, and
    a deeper walk would be a guess about a shape that does not exist.

    An admitted array that is not a list is passed over here, and so is one that is
    missing. Whether the section was read at all is not this function's to say:
    `unanswered_sections` decides it from the same record (#1320), and both callers leave
    the section out when a list was not answered, whatever was gathered from the others.
    """
    requested = set(sections)
    quarantine = frozenset(str(item) for item in quarantined)
    section_of = {spec.response_key: spec.name for spec in SECTIONS.values()}
    ea_requested = "extension_attributes" in requested

    computer: dict[str, Any] = dict(raw)
    found: list[tuple[str, Any]] = []
    if EXTENSION_ATTRIBUTES_KEY in computer:
        found.append((EXTENSION_ATTRIBUTES_KEY, computer.pop(EXTENSION_ATTRIBUTES_KEY)))
    for key, value in list(computer.items()):
        if isinstance(value, Mapping) and EXTENSION_ATTRIBUTES_KEY in value:
            section = dict(value)
            found.append((key, section.pop(EXTENSION_ATTRIBUTES_KEY)))
            computer[key] = section

    items: list[HoistedExtensionAttribute] = []
    unadmitted: list[str] = []
    for source, array in found:
        admitted = ea_requested and (source == EXTENSION_ATTRIBUTES_KEY or section_of.get(source) in requested)
        if not admitted:
            if ea_requested and isinstance(array, list) and array:
                unadmitted.append(source)
            continue
        if not isinstance(array, list):
            continue
        for item in array:
            if not isinstance(item, Mapping):
                continue
            definition_id = item.get("definitionId")
            if definition_id is not None and str(definition_id) in quarantine:
                continue
            items.append(HoistedExtensionAttribute(item=item, source=source))
    return ExtensionAttributeHoist(items=tuple(items), computer=computer, unadmitted=tuple(unadmitted))


# The list sections read only when Jamf answers them with a list (#1265). Asked for and answered null, with no
# key or with any other value, such a section was not read for that computer: the observation carries nothing
# for it, as for a section outside the aperture, and the current-state view gets None. `[]` is a read, an empty
# one, and still removes. One list section keeps its own handling: group_memberships records whether its list
# was complete instead (`Observation.group_memberships_complete`).
#
# extension_attributes is one section gathered from several lists (#1320), and it is read only when Jamf answered
# every one of them (`unanswered_extension_attribute_lists`). A span holds one digest for the section and the
# snapshot one `ea` list, and neither can say that part of it was not read: the entries of the lists that did
# arrive, recorded as the section, would read as every other attribute removed. So one list short is the whole
# section not read, and the run log names the list.
ANSWER_REQUIRED: frozenset[str] = frozenset(
    name for name, spec in SECTIONS.items() if spec.is_list and name != "group_memberships"
)


def unanswered_extension_attribute_lists(computer: Mapping, sections: Iterable[str]) -> tuple[str, ...]:
    """The lists of extension attributes a read of `sections` asked Jamf for that `computer`'s answer does not carry
    as a list (#1320), each named by where Jamf's answer keeps it: `extensionAttributes` for the top-level one,
    `purchasing.extensionAttributes` for the one under a display section. Empty when the read did not ask for
    extension attributes.

    Asked for: the top-level list, and the list inside each display section the read also asked for
    (`EXTENSION_ATTRIBUTE_CARRIERS`, which a collection that asks for extension attributes always reads). Such a list
    is unanswered when it is null, has no key or holds any other value, and when its display section is itself not
    an object. A list the hoist would find under any other section the read asked for counts the same way once
    Jamf's answer has its key: there, no key is no list to expect. `[]` is an answer, and an empty one.

    `computer` is the record as Jamf answered it, never the copy the hoist stripped of these lists.
    """
    requested = set(sections)
    if "extension_attributes" not in requested:
        return ()
    asked = [EXTENSION_ATTRIBUTES_KEY]
    asked += [SECTIONS[name].response_key for name in EXTENSION_ATTRIBUTE_CARRIERS if name in requested]
    unanswered = []
    for source in asked:
        holder = computer if source == EXTENSION_ATTRIBUTES_KEY else computer.get(source)
        if not (isinstance(holder, Mapping) and isinstance(holder.get(EXTENSION_ATTRIBUTES_KEY), list)):
            unanswered.append(source)
    section_of = {spec.response_key: spec.name for spec in SECTIONS.values()}
    for key, value in computer.items():
        if key in asked or section_of.get(key) not in requested or not isinstance(value, Mapping):
            continue
        if EXTENSION_ATTRIBUTES_KEY in value and not isinstance(value[EXTENSION_ATTRIBUTES_KEY], list):
            unanswered.append(key)
    return tuple(
        source if source == EXTENSION_ATTRIBUTES_KEY else f"{source}.{EXTENSION_ATTRIBUTES_KEY}" for source in unanswered
    )


def unanswered_sections(computer: Mapping, sections: Iterable[str]) -> tuple[str, ...]:
    """The sections of `sections` Jamf's answer for `computer` left unanswered (#1265): the one test of
    "answered" that canonicalize_computer, normalize_computer and the run log apply, so the ledger and
    the device rows cannot disagree about the same Mac. extension_attributes is unanswered when any of its
    lists is (#1320). `computer` is the record as Jamf answered it, before the hoist takes those lists out."""
    sections = tuple(sections)
    without_lists = bool(unanswered_extension_attribute_lists(computer, sections))
    return tuple(
        name
        for name in sections
        if name in ANSWER_REQUIRED
        and (without_lists if name == "extension_attributes" else not isinstance(computer.get(SECTIONS[name].response_key), list))
    )


def canonicalize_computer(
    raw: Mapping,
    sections: Sequence[str] = V0_SECTIONS,
    *,
    quarantined_extension_attributes: Iterable[str] = (),
) -> Observation:
    """One computers-inventory (or computers-inventory-detail) object → an Observation.

    Only `sections` are read. A detail record carries every section Jamf knows; a sweep
    page carries the ones it asked for; both must hash identically for the same device
    state, so anything outside the requested set is ignored even when present. A list
    section Jamf answered without a list (null, or no key) is left out the same way: it
    was asked for and not read (`unanswered_sections`, #1265). `[]` is read, and empty.
    extension_attributes is left out when any one of the lists it is gathered from was not
    answered (#1320), and the attributes the other lists carried are not recorded on their own.

    Quarantined extension attributes (by definition id) are dropped from the
    extension_attributes section entirely. The aperture records the quarantine list, so
    the omission is explicit. This is the churn valve for EAs that report uptime,
    battery, or free disk on every recon.

    Extension attributes are gathered by `hoist_extension_attributes` — the same helper
    the current-state normalizer uses — before any section is read, and the sections
    are read from the copy it stripped. The `source` it stamps on each item is
    discarded here on purpose — see the note on EXTENSION_ATTRIBUTE_CARRIERS.
    """
    unknown = [name for name in sections if name not in SECTIONS]
    if unknown:
        raise ValueError(f"sections outside contract {CONTRACT_VERSION}: {unknown}")
    requested = set(sections)
    hoist = hoist_extension_attributes(raw, sections=requested, quarantined=quarantined_extension_attributes)
    record = hoist.computer
    unanswered = unanswered_sections(raw, sections)  # of `raw`: the copy has lost its extension attribute lists

    contents: dict[str, SectionContent] = {}
    memberships_complete = None
    for name in sections:
        spec = SECTIONS[name]
        if name in unanswered:
            continue
        if name == "extension_attributes":
            # Items only: where each came from is not content (rule 2's spirit — the
            # admin's display choice is not a fact about the device).
            contents[name] = _list_section(spec, [hoisted.item for hoisted in hoist.items])
        elif spec.is_list:
            items = record.get(spec.response_key)
            if name == "group_memberships":
                memberships_complete = isinstance(items, list) and all(has_group_id(item) for item in items)
            contents[name] = _list_section(spec, items if isinstance(items, list) else [])
        else:
            contents[name] = _scalar_section(spec, record)

    general = record.get("general") if isinstance(record.get("general"), Mapping) else {}
    hardware = record.get("hardware") if isinstance(record.get("hardware"), Mapping) else {}

    subject_id = record.get("id")
    if subject_id is None:
        subject_id = general.get("id")
    if subject_id is None:
        raise ValueError("computer record has no id")

    return Observation(
        subject_kind=SUBJECT_COMPUTER,
        group_memberships_complete=memberships_complete,
        subject_id=str(subject_id),
        sections=contents,
        observed_at=parse_jamf_datetime(general.get("reportDate")),
        udid=_optional_string(record.get("udid"), IDENTIFIER_WIDTH),
        serial_number=_optional_string(hardware.get("serialNumber"), IDENTIFIER_WIDTH),
        management_id=_optional_string(general.get("managementId"), IDENTIFIER_WIDTH),
        label=_optional_string(general.get("name"), LABEL_WIDTH),
    )


def _optional_string(value: Any, width: int) -> str | None:
    """Canonical, fitted to the column it is stored in (`fit`), and absence as None. What this
    returns is never hashed: where the same value is content (a computer's name, serial and
    management ID, a group's name), its section hashes it whole."""
    if value is None:
        return None
    text = fit(canonical_string(str(value)), width)
    return text or None


# --- smart groups -------------------------------------------------------------------

_CRITERION: Allow = {
    "name": True,
    "priority": True,
    "andOr": True,
    "searchType": True,
    "value": True,
    "openingParen": True,
    "closingParen": True,
}

_GROUP_DEFINITION: Allow = {
    # The group's name *is* its definition here — renaming a group is a catalog event on
    # this one subject, not a membership change on every member.
    "name": True,
    "siteId": True,
    "criteria": True,  # replaced below with the ordered, allowlisted criteria
}


def canonicalize_smart_group(raw: Mapping) -> Observation:
    """One /v3/computer-groups/smart-groups/{id} object → an Observation with a single
    `definition` section. Criteria are ordered by priority and their conjunction is
    lower-cased (Jamf accepts "AND" and "and" as the same thing)."""
    group_id = raw.get("id")
    if group_id is None:
        raise ValueError("smart group record has no id")

    criteria_raw = raw.get("criteria")
    criteria: list[dict] = []
    if isinstance(criteria_raw, list):
        for item in criteria_raw:
            if not isinstance(item, Mapping):
                continue
            selected = _select(item, _CRITERION)
            if isinstance(selected.get("andOr"), str):
                selected["andOr"] = selected["andOr"].lower()
            criteria.append(selected)
        criteria.sort(key=lambda c: c.get("priority") if isinstance(c.get("priority"), int) else 0)

    body = canonical_document({**raw, "criteria": criteria}, _GROUP_DEFINITION)
    return _group_observation(raw, body)


def canonicalize_static_group(raw: Mapping) -> Observation:
    body = canonical_document(raw, {"name": True, "siteId": True})
    return _group_observation(raw, {**body, "smartGroup": False})


def _group_observation(raw: Mapping, body: dict) -> Observation:
    content = SectionContent(
        name=GROUP_DEFINITION_SECTION,
        digest=digest(f"section:{GROUP_DEFINITION_SECTION}", canonical_json(body)),
        body=body,
    )
    return Observation(
        subject_kind=SUBJECT_COMPUTER_GROUP,
        subject_id=str(raw["id"]),
        sections={GROUP_DEFINITION_SECTION: content},
        label=_optional_string(raw.get("name"), LABEL_WIDTH),
    )


# --- extension-attribute definitions ------------------------------------------------

# What decides what a value *means* (#178): the type the value is read as, the input that
# produces it, the section it is displayed under, and whether the definition is live. The
# name is a label — names of Jamf objects are labels, not content (§2.2) — so a rename is
# one label change on this subject and never a digest move. `description` is
# documentation. A readable script contributes only the internal edit marker below.
# Popup choices are the value's vocabulary, and are content.
_EXTENSION_ATTRIBUTE_DEFINITION: Allow = {
    "dataType": True,
    "enabled": True,
    "inventoryDisplayType": True,
    "inputType": {"type": True, "popupChoices": SORTED},
}

# A script's text also holds secrets, so the one trace of it this section may ever carry is a
# digest under this key (#976; tracker #960, ruling 9). #977 keeps the body in the sensitive-text
# store and adds the digest here, so that an edit moves the definition. `app.changes.derive`
# records a move of that leaf as "script changed" and stores neither digest.
DEFINITION_SCRIPT_DIGEST = "scriptDigest"


def canonicalize_extension_attribute_definition(raw: Mapping, *, script_body: str | None = None) -> Observation:
    """One /v1/computer-extension-attributes object → an Observation with a single
    `definition` section, the mirror of `canonicalize_smart_group` (#178). The
    definition id is the subject id — the same identity the device-side entries hash on
    and the current-state rows key by — so a device's `{definitionId: 5}` and this
    subject are one object seen from two sides."""
    definition_id = raw.get("id")
    if definition_id is None:
        raise ValueError("extension attribute definition has no id")

    input_type = raw.get("inputType")
    if isinstance(input_type, str):
        options = {"type": input_type}
        choices = raw.get("popupMenuChoices")
        if input_type == "POPUP" and isinstance(choices, list):
            options["popupChoices"] = [choice for choice in choices if isinstance(choice, str)]
        raw = {**raw, "inputType": options}
    body = canonical_document(raw, _EXTENSION_ATTRIBUTE_DEFINITION)
    if script_body is not None:
        body[DEFINITION_SCRIPT_DIGEST] = digest("ea-script", script_body)
    content = SectionContent(
        name=DEFINITION_SECTION,
        digest=digest(f"section:{DEFINITION_SECTION}", canonical_json(body)),
        body=body,
    )
    description = None
    if isinstance(text := raw.get("description"), str):
        # JSON accepts lone surrogate escapes. PostgreSQL text requires Unicode scalar values.
        description = re.sub(r"[\ud800-\udfff]", "�", text.replace("\x00", "").strip()[:1024]) or None
    return Observation(
        subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
        subject_id=str(definition_id),
        description=description,
        flat_definition_input=isinstance(input_type, str),
        sections={DEFINITION_SECTION: content},
        label=_optional_string(raw.get("name"), LABEL_WIDTH),
    )


# --- head and aperture --------------------------------------------------------------


def compute_head_digest(subject_kind: str, subject_id: str, aperture_digest: str, section_digests: Mapping[str, str]) -> str:
    """The span boundary. Includes the subject so a head names *whose* state it is, and
    the aperture so a change in what was asked of Jamf starts a new span explicitly
    instead of leaking in as per-section noise."""
    return digest(
        "head",
        canonical_json(
            {
                "subject": {"kind": subject_kind, "id": subject_id},
                "aperture": aperture_digest,
                "sections": dict(sorted(section_digests.items())),
            }
        ),
    )


_COLLECTION_PREFERENCES: Allow = {
    "monitorApplicationUsage": True,
    "includeFonts": True,
    "includePlugins": True,
    "includePackages": True,
    "includeSoftwareUpdates": True,
    "includeSoftwareId": True,
    "includeAccounts": True,
    "calculateSizes": True,
    "includeHiddenAccounts": True,
    "includePrinters": True,
    "includeServices": True,
    "collectSyncedMobileDeviceInfo": True,
    "updateLdapInfoOnComputerInventorySubmissions": True,
    "monitorBeacons": True,
    "allowChangingUserAndLocation": True,
    "useUnixUserPaths": True,
    "collectUnmanagedCertificates": True,
}


def _paths(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    paths = []
    for item in value:
        if isinstance(item, Mapping) and isinstance(item.get("path"), str):
            path = canonical_string(item["path"])
            if path:
                paths.append(path)
    return sorted(paths)


def build_aperture(
    *,
    host: str,
    jamf_version: str | None,
    sections: Iterable[str],
    inventory_collection: Mapping | None,
    quarantined_extension_attributes: Iterable[str] = (),
) -> Aperture:
    """Everything about *how* the observation was taken that could change what it
    contains without the device changing: the collector and its version, the sections
    requested, Jamf's own inventory-collection settings (the paths it scans, whether it
    reads home directories, accounts, printers…), and the EA quarantine.

    SimpleMDM reports roughly a fifth more applications than Jamf for the same Mac,
    because Jamf inventories over configured paths rather than reading the MDM
    application list. An app list is a function of (device, collector, collector
    config); this digest names the last two so their changes are ledger events rather
    than fleet-wide phantom churn.

    `inventory_collection` is None when the API client lacks the privilege to read it.
    That is recorded explicitly as `{"available": false}` rather than by omission, so it
    can never be confused with settings that were read and happened to be empty — and
    so granting the privilege later reads as an aperture change, honestly, once.
    """
    collection: dict = {"available": inventory_collection is not None}
    if inventory_collection is not None:
        collection.update(
            {
                "preferences": canonical_document(
                    inventory_collection.get("computerInventoryCollectionPreferences"), _COLLECTION_PREFERENCES
                ),
                "applicationPaths": _paths(inventory_collection.get("applicationPaths")),
                "fontPaths": _paths(inventory_collection.get("fontPaths")),
                "pluginPaths": _paths(inventory_collection.get("pluginPaths")),
            }
        )
    document = {
        "contract": CONTRACT_VERSION,
        "collector": {
            "provider": "jamf",
            "host": canonical_string(host),
            "version": canonical_string(jamf_version) if jamf_version else None,
        },
        "sections": sorted(set(sections)),
        "inventoryCollection": collection,
        "quarantinedExtensionAttributes": sorted({str(item) for item in quarantined_extension_attributes}),
    }
    pruned = _prune(document) or {}
    return Aperture(document=pruned, digest=digest("aperture", canonical_json(pruned)))
