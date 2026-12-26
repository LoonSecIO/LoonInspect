"""What an Addigy Mac is, in the observation contract every MDM's Macs are recorded under (#1228).

Pure: Addigy's replies in, an observation and a current-state view out. Addigy's facts are spelled into the section
documents of app.mdm.jamf.contract, the shape the ledger, the change log, the exports and the pages read, and go through
its canonicalizer, so one rule decides what a change is whichever MDM reported it. A field is written only where Addigy
gave a value for the same thing; nothing is derived to fill a gap (docs/addigy-preview.md lists what stays empty).

Three rules of Addigy's own:

1. **A fact is a value only when Addigy says so.** One answered "n/a" or empty has no value. One that failed on the Mac, or
   did not come, says nothing about it: its field keeps what is on record, so a failure is never logged as a change.
2. **An app is named the way its bundle is on disk.** Addigy says "Wireshark" where the Mac, Jamf and the vulnerability
   data say "Wireshark.app", and every content key hashes the name.
3. **A list Addigy could not give is not an empty one.** The section is left out of the observation, and the Mac keeps the
   list it had.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.mdm.jamf.client import normalize_computer
from app.mdm.jamf.contract import (
    CONTRACT_VERSION,
    EXTENSION_ATTRIBUTE_CARRIERS,
    EXTENSION_ATTRIBUTES_KEY,
    canonical_json,
    canonicalize_computer,
    canonicalize_extension_attribute_definition,
    canonicalize_static_group,
    digest,
)
from app.mdm.jamf.contract import SECTIONS as CONTRACT_SECTIONS
from app.observations.contract import Aperture, Observation
from app.schemas.payload import MdmProvider, NormalizedDevice

# The sections Addigy can answer, in the contract's own order. The other five are outside every Addigy read, which the
# device page says in those words: Addigy has no fact for purchasing, and user_and_location (its identity facts),
# local_user_accounts, certificates and software_updates are not read yet.
SECTIONS: tuple[str, ...] = (
    "general",
    "hardware",
    "operating_system",
    "security",
    "disk_encryption",
    "applications",
    "extension_attributes",
    "group_memberships",
    "configuration_profiles",
)

_NO_VALUE = ("", "n/a", "null")

_CUSTOM_FACT_PROVIDER = "custom-fact"
_DATA_TYPES = {"number": "INTEGER", "date": "DATE"}

# Addigy's word on the left, the contract's on the right. A word not listed is not guessed at.
_SECURE_BOOT = {"full": "FULL_SECURITY", "medium": "MEDIUM_SECURITY", "off": "NO_SECURITY"}
_EXTERNAL_BOOT = {
    "allowed": "ALLOW_BOOTING_FROM_EXTERNAL_MEDIA",
    "disallowed": "DISALLOW_BOOTING_FROM_EXTERNAL_MEDIA",
}
_ALLOWED = {"allowed": True, "disallowed": False}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _times(factor: int) -> Callable[[Any], int | None]:
    return lambda value: round(value * factor) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _either(yes: str, no: str) -> Callable[[Any], str | None]:
    return lambda value: None if _flag(value) is None else yes if value else no


def _spelled(words: Mapping[str, Any]) -> Callable[[Any], Any]:
    return lambda value: words.get(value) if isinstance(value, str) else None


# Every scalar field Addigy can fill: the contract's section, the path in its document, Addigy's fact, and how the fact's
# value is spelled there. One table, so that the facts asked for, the record built and what a failed fact leaves alone are
# the same list.
FIELDS: tuple[tuple[str, tuple[str, ...], str, Callable[[Any], Any]], ...] = (
    ("general", ("name",), "device_name", _text),
    ("general", ("remoteManagement", "managed"), "has_mdm", _flag),
    ("general", ("supervised",), "is_supervised", _flag),
    ("general", ("userApprovedMdm",), "has_mdm_profile_approved", _flag),
    ("general", ("enrolledViaAutomatedDeviceEnrollment",), "enrolled_via_dep", _flag),
    ("general", ("lastEnrolledDate",), "registration_date", _text),
    ("hardware", ("model",), "device_model_name", _text),
    ("hardware", ("modelIdentifier",), "hardware_model", _text),
    ("hardware", ("serialNumber",), "serial_number", _text),
    ("hardware", ("processorType",), "processor_type", _text),
    ("hardware", ("processorArchitecture",), "is_apple_silicon", _either("arm64", "x86_64")),
    ("hardware", ("processorSpeedMhz",), "processor_speed_ghz", _times(1000)),
    ("hardware", ("macAddress",), "ethernet_mac_address", _text),
    ("hardware", ("totalRamMegabytes",), "total_memory_gb", _times(1024)),
    ("hardware", ("appleSilicon",), "is_apple_silicon", _flag),
    ("operating_system", ("version",), "os_version", _text),
    ("operating_system", ("build",), "build_version", _text),
    ("operating_system", ("softwareUpdateDeviceId",), "software_update_device_id", _text),
    ("security", ("sipStatus",), "system_integrity_protection_enabled", _either("ENABLED", "DISABLED")),
    ("security", ("gatekeeperStatus",), "gatekeeper_enabled", _either("APP_STORE_AND_IDENTIFIED_DEVELOPERS", "DISABLED")),
    ("security", ("firewallEnabled",), "firewall_enabled", _flag),
    ("security", ("remoteDesktopEnabled",), "remote_desktop_enabled", _flag),
    ("security", ("activationLockEnabled",), "is_activation_lock_enabled", _flag),
    ("security", ("recoveryLockEnabled",), "is_recovery_lock_enabled", _flag),
    ("security", ("secureBootLevel",), "secure_boot_level", _spelled(_SECURE_BOOT)),
    ("security", ("externalBootLevel",), "external_boot_level", _spelled(_EXTERNAL_BOOT)),
    ("security", ("bootstrapTokenAllowed",), "bootstrap_token_allowed_for_authentication", _spelled(_ALLOWED)),
    ("disk_encryption", ("fileVault2Enabled",), "filevault_enabled", _flag),
)
SCALAR_SECTIONS: tuple[str, ...] = tuple(dict.fromkeys(section for section, *_ in FIELDS))

# The facts asked for, and no others: a page of Macs carries these and the organization's custom facts.
FACTS: tuple[str, ...] = tuple(
    sorted({fact for _, _, fact, _ in FIELDS} | {"udid", "last_online", "policy_ids", "installed_profiles"})
)


@dataclass(frozen=True)
class Held:
    """What is on record for a Mac, for the facts that did not come this time: each scalar section's document, and each
    custom fact's values."""

    sections: Mapping[str, Mapping[str, Any]]
    attributes: Mapping[str, list[str]]


NOTHING_HELD = Held({}, {})


class Facts:
    """One device's facts. `value` answers None for everything that is not a value (rule 1); `failed` says whether that is
    because the fact did not come, which is no statement about the Mac."""

    def __init__(self, device: Mapping[str, Any]) -> None:
        facts = device.get("facts")
        self._facts: Mapping[str, Any] = facts if isinstance(facts, Mapping) else {}

    def failed(self, name: str) -> bool:
        fact = self._facts.get(name)
        return not isinstance(fact, Mapping) or bool(fact.get("error_msg"))

    def value(self, name: str) -> Any:
        value = None if self.failed(name) else self._facts[name].get("value")
        return None if isinstance(value, str) and value.strip().casefold() in _NO_VALUE else value

    def strings(self, name: str) -> list[str] | None:
        """The list, or None when Addigy gave none: a list fact with no value is not an empty list (rule 3)."""
        value = self.value(name)
        return [str(item) for item in value if item is not None] if isinstance(value, list) else None


def failed_facts(device: Mapping[str, Any], attributes: Iterable[str]) -> int:
    """How many of the facts asked for did not come: failed on the Mac, or missing from the reply."""
    facts = Facts(device)
    return sum(facts.failed(name) for name in (*(fact for _, _, fact, _ in FIELDS), *attributes))


def is_mac(device: Mapping[str, Any]) -> bool | None:
    """Whether this device is a Mac, by its model identifier. None when Addigy has not learned the model yet."""
    model = _text(Facts(device).value("hardware_model"))
    return None if model is None else "Mac" in model


def custom_facts(definitions: Iterable[Mapping[str, Any]]) -> dict[str, dict]:
    """The organization's own facts by identifier, which are what an extension attribute is in Jamf. Addigy's built-in
    facts are not: the ones that describe a Mac are in its sections. The script behind a fact is dropped here, because a
    script can hold a secret."""
    return {
        str(row["identifier"]): {
            "id": str(row["identifier"]),
            "name": row.get("name"),
            "description": row.get("notes"),
            "dataType": _DATA_TYPES.get(str(row.get("return_type")), "STRING"),
        }
        for row in definitions
        if row.get("provider") == _CUSTOM_FACT_PROVIDER and row.get("identifier")
    }


def policy_names(policies: Iterable[Mapping[str, Any]]) -> dict[str, str | None]:
    return {str(row["policyId"]): row.get("name") for row in policies if row.get("policyId")}


def to_record(
    device: Mapping[str, Any],
    apps: list[dict] | None,
    *,
    attributes: Mapping[str, Mapping[str, Any]] | None,
    policies: Mapping[str, str | None],
    held: Held = NOTHING_HELD,
) -> dict[str, Any]:
    """One Addigy device as the record the contract canonicalizes. `apps` and `attributes` are None when Addigy did not
    say which there are. A fact that failed leaves its field as `held` has it, so a failure is never recorded as a change."""
    fact = Facts(device)
    documents: dict[str, dict[str, Any]] = {
        "general": {
            "platform": "Mac",
            "reportDate": device.get("agent_audit_date") or device.get("audit_date"),
            "lastCheckIn": _text(fact.value("last_online")),
        },
        "hardware": {"make": "Apple"},
        "operating_system": {"name": "macOS"},
    }
    for section, path, name, spelled in FIELDS:
        value = _at(held.sections.get(section), path) if fact.failed(name) else spelled(fact.value(name))
        document = documents.setdefault(section, {})
        for step in path[:-1]:
            document = document.setdefault(step, {})
        document[path[-1]] = value
    # Addigy keeps an organization's own facts in one list and none under a display section. The contract reads the
    # attributes only from a record that carries every list it gathers them from (#1320), so each of those is said
    # here to be empty. The contract takes the lists out before it reads a section, so no section's document changes.
    for section in EXTENSION_ATTRIBUTE_CARRIERS:
        if section in documents:
            documents[section][EXTENSION_ATTRIBUTES_KEY] = []
    return {
        "id": str(device["agentid"]),
        "udid": _text(fact.value("udid")),
        **{CONTRACT_SECTIONS[section].response_key: document for section, document in documents.items()},
        "applications": None if apps is None else [_application(app) for app in apps if app.get("identifier")],
        "extensionAttributes": None
        if attributes is None
        else [_attribute(fact, row, held.attributes) for row in attributes.values()],
        "groupMemberships": _listed(
            fact.strings("policy_ids"), lambda each: {"groupId": each, "groupName": policies.get(each), "smartGroup": False}
        ),
        "configurationProfiles": _listed(
            fact.strings("installed_profiles"), lambda each: {"profileIdentifier": each, "displayName": each}
        ),
    }


def _at(document: Mapping[str, Any] | None, path: tuple[str, ...]) -> Any:
    found: Any = document
    for step in path:
        found = found.get(step) if isinstance(found, Mapping) else None
    return found


def interpret(record: Mapping[str, Any]) -> tuple[Observation, Callable[[], NormalizedDevice]]:
    """The observation the ledger hashes and the view the current-state tables take, under the same sections."""
    sections = _sections_read(record)
    return (
        canonicalize_computer(record, sections),
        lambda: normalize_computer(dict(record), sections).model_copy(update={"mdm_provider": MdmProvider.addigy}),
    )


def _sections_read(record: Mapping[str, Any]) -> tuple[str, ...]:
    """The sections this Mac's facts answered. The three that name a Mac need the value that names it, and the two lists
    the shared contract would record as empty when they are missing are left out here."""
    named = {
        "general": record["general"]["name"],
        "hardware": record["hardware"]["serialNumber"],
        "operating_system": record["operatingSystem"]["version"],
        "group_memberships": record["groupMemberships"] is not None,
        "extension_attributes": record["extensionAttributes"] is not None,
    }
    return tuple(name for name in SECTIONS if named.get(name, True))


def build_aperture(*, host: str, organization_id: str) -> Aperture:
    """How these observations were taken: from which Addigy organization, and which sections were asked for."""
    document = {
        "contract": CONTRACT_VERSION,
        "collector": {"provider": MdmProvider.addigy.value, "host": host, "organization": organization_id},
        "sections": sorted(SECTIONS),
    }
    return Aperture(document=document, digest=digest("aperture", canonical_json(document)))


def policy_observation(policy_id: str, name: str | None) -> Observation:
    """A policy as a group whose members are assigned by hand, which is how a Mac comes to be in one."""
    return canonicalize_static_group({"id": policy_id, "name": name})


def attribute_observation(definition: Mapping[str, Any]) -> Observation:
    return canonicalize_extension_attribute_definition(definition)


def _application(app: Mapping[str, Any]) -> dict[str, Any]:
    name = str(app.get("name") or app["identifier"])
    return {
        "name": name if name.casefold().endswith(".app") else f"{name}.app",
        "bundleId": app["identifier"],
        "version": app.get("short_version") or app.get("version"),
        "cfBundleShortVersionString": app.get("short_version"),
        "cfBundleVersion": app.get("version"),
    }


def _attribute(fact: Facts, definition: Mapping[str, Any], held: Mapping[str, list[str]]) -> dict[str, Any]:
    value = held.get(definition["id"]) if fact.failed(definition["id"]) else fact.value(definition["id"])
    values = value if isinstance(value, list) else [] if value is None else [value]
    return {
        "definitionId": definition["id"],
        "name": definition["name"],
        "description": definition["description"],
        "dataType": definition["dataType"],
        "enabled": True,
        "multiValue": isinstance(value, list),
        "values": [str(each).lower() if isinstance(each, bool) else str(each) for each in values if each is not None],
    }


def _listed(values: list[str] | None, entry: Callable[[str], dict]) -> list[dict] | None:
    return None if values is None else [entry(value) for value in values]
