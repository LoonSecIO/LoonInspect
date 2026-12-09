"""A string a Mac or a Jamf admin chooses is bounded where it enters (pure).

Every current-state column a Jamf string lands in is fixed-width, and one character over the width
used to be refused at the flush, rolling that Mac back on every sweep for as long as the value
stayed. Now a value that does not fit is cut to fit and ends in `contract.SHORTENED`, a null
application version records as empty, and the two characters no column holds (U+0000 and a lone
UTF-16 surrogate) are dropped. What fitted before is untouched: the literal digests in
tests/test_jamf_observation_contract.py are the proof for the ledger, and the fixture checks here
for the current-state view.

The database half is tests/test_fleet_strings_db.py.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from sqlalchemy.exc import DBAPIError

from app.mdm.jamf import contract as c
from app.mdm.jamf.client import COLUMN_WIDTHS, normalize_computer
from app.mdm.jamf.errors import refused_value_error
from app.mdm.snapshot import app_identity
from app.models.schema import Device, DeviceExtensionAttribute, InstalledApp, ObservationEntry, ObservationSpan

FIXTURES = Path(__file__).parent / "fixtures" / "jamf"
LONE = "\ud800"


@pytest.fixture
def real() -> dict:
    return json.loads((FIXTURES / "computer_inventory_detail_real.json").read_text())


# --- the cut --------------------------------------------------------------------------


def test_a_value_that_fits_is_returned_as_it_came() -> None:
    assert c.fit("9" * 64, 64) == "9" * 64
    assert c.fit("  Loon’s Mac  ", 64) == "  Loon’s Mac  ", "fit is not canonicalisation"
    assert c.fit("", 64) == ""


def test_one_character_over_is_cut_to_the_width_and_marked() -> None:
    cut = c.fit("9" * 65, 64)
    assert len(cut) == 64 and cut == "9" * 63 + c.SHORTENED
    assert c.fit("x" * 1000, 255) == "x" * 254 + c.SHORTENED


def test_a_nul_and_a_lone_surrogate_are_dropped_before_the_width_is_measured() -> None:
    assert c.storable(f"a\x00b{LONE}c\udfffd") == "abcd"
    assert c.fit("\x00" + "9" * 64, 64) == "9" * 64, "the NUL is not one of the 64"
    assert c.fit(f"{LONE}é", 64).encode("utf-8") == "é".encode()


def test_canonical_strings_drop_what_no_column_holds_and_keep_everything_else() -> None:
    assert c.canonical_string(f" Mac{LONE}\x00 mini ") == "Mac mini"
    # The rest of the recipe is as it was: NFC, stripped, the joiner removed.
    assert c.canonical_string(" é\x1f ") == "é"
    # A lone surrogate used to raise inside `digest`; now it hashes as the value without it.
    assert c.digest("entry:application", c.canonical_json({"name": c.canonical_string(f"Ma{LONE}ps")})) == c.digest(
        "entry:application", c.canonical_json({"name": "Maps"})
    )


# --- the widths are the schema's --------------------------------------------------------


def test_the_widths_are_the_columns_they_bound() -> None:
    columns = {
        "serial_number": Device.serial_number,
        "hostname": Device.hostname,
        "os_version": Device.os_version,
        "os_build": Device.os_build,
        "model_identifier": Device.model_identifier,
        "cpu_arch": Device.cpu_arch,
        "site": Device.site,
        "app_name": InstalledApp.name,
        "app_bundle_id": InstalledApp.bundle_id,
        "app_version": InstalledApp.version,
        "extension_attribute_name": DeviceExtensionAttribute.name,
    }
    assert set(columns) == set(COLUMN_WIDTHS)
    assert {key: column.type.length for key, column in columns.items()} == COLUMN_WIDTHS
    assert ObservationSpan.label.type.length == ObservationEntry.label.type.length == c.LABEL_WIDTH
    for column in (ObservationSpan.udid, ObservationSpan.serial_number, ObservationSpan.management_id):
        assert column.type.length == c.IDENTIFIER_WIDTH


# --- the current-state view ------------------------------------------------------------


def test_the_real_fixture_normalizes_exactly_as_jamf_sent_it(real: dict) -> None:
    device = normalize_computer(real)
    assert device.hostname == real["general"]["name"] and device.serial_number == real["hardware"]["serialNumber"]
    assert [(a.name, a.bundle_id, a.version) for a in device.apps] == [
        (a["name"], a["bundleId"] or a["name"], a["version"]) for a in real["applications"]
    ]


def test_an_application_version_too_long_or_null_still_normalizes(real: dict) -> None:
    real["applications"][0]["version"] = "9" * 65
    real["applications"][1]["version"] = None
    real["applications"][2]["bundleId"] = "com.example." + "x" * 300
    real["applications"][3]["name"] = None
    apps = normalize_computer(real).apps
    assert apps[0].version == "9" * 63 + c.SHORTENED
    assert apps[1].version == ""
    assert len(apps[2].bundle_id) == 255 and apps[2].bundle_id.endswith(c.SHORTENED)
    assert apps[3].name == "" and apps[3].bundle_id == real["applications"][3]["bundleId"]


def test_device_strings_and_extension_attributes_are_bounded(real: dict) -> None:
    real["general"]["name"] = "N" * 300
    real["hardware"]["serialNumber"] = "S" * 65
    real["operatingSystem"]["build"] = "B" * 33
    real["extensionAttributes"][0]["name"] = "E" * 256
    real["extensionAttributes"][0]["values"] = ["on\x00e", f"tw{LONE}o"]
    device = normalize_computer(real)
    assert device.hostname == "N" * 254 + c.SHORTENED
    assert device.serial_number == "S" * 63 + c.SHORTENED
    assert device.os_build == "B" * 31 + c.SHORTENED
    (attribute,) = [
        ea for ea in device.extension_attributes if ea.definition_id == real["extensionAttributes"][0]["definitionId"]
    ]
    assert attribute.name == "E" * 254 + c.SHORTENED
    assert attribute.values == ["one", "two"]


# --- the ledger -------------------------------------------------------------------------


def test_labels_and_identifiers_fit_their_columns_and_the_hashed_content_stays_whole(real: dict) -> None:
    whole = copy.deepcopy(real)
    real["general"]["name"] = whole["general"]["name"] = "N" * 300
    real["udid"] = "U" * 65
    real["configurationProfiles"][0]["displayName"] = "P" * 256
    observation = c.canonicalize_computer(real)
    assert observation.label == "N" * 254 + c.SHORTENED
    assert observation.udid == "U" * 63 + c.SHORTENED
    labels = [entry.label for entry in observation.sections["configuration_profiles"].entries]
    assert "P" * 254 + c.SHORTENED in labels
    # The section hashes the name whole: the cut is the label's, never the content's.
    assert observation.sections["general"].body["name"] == "N" * 300
    assert observation.sections["general"].digest == c.canonicalize_computer(whole).sections["general"].digest


def test_a_lone_surrogate_in_a_computer_name_no_longer_fails_the_digest(real: dict) -> None:
    real["general"]["name"] = f"Loon{LONE}’s Mac\x00"
    observation = c.canonicalize_computer(real)
    assert observation.label == "Loon’s Mac"
    assert observation.sections["general"].body["name"] == "Loon’s Mac"


def test_a_shortened_row_and_its_whole_entry_are_still_one_app() -> None:
    """The row keeps the cut version, the entry body the whole one; the snapshot pairs them."""
    whole = "9" * 80
    assert app_identity("Maps.app", "com.apple.Maps", c.fit(whole, 64)) == app_identity("Maps.app", "com.apple.Maps", whole)
    assert app_identity("Maps.app", "com.apple.Maps", "3.0") == ("Maps.app", "com.apple.Maps", "3.0")


# --- the words for what is left ---------------------------------------------------------


class _Refused(Exception):
    def __init__(self, sqlstate: str, message: str) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


SECRET = "synthetic-value-41a7"


def test_a_value_too_long_for_its_column_names_the_value_and_the_mac_not_the_database() -> None:
    exc = DBAPIError(
        "UPDATE devices SET hostname=$1::VARCHAR, department_id=$2::VARCHAR WHERE devices.id = $3::INTEGER",
        ("Loon’s Mac", SECRET * 4, 7),
        _Refused("22001", "value too long for type character varying(64)"),
    )
    words = refused_value_error(exc, jamf_id="31097", serial="LOONMINI0M4")
    assert words is not None
    assert "Jamf computer ID 31097 (serial LOONMINI0M4) was not recorded" in words
    assert "the department it reports is longer than the 64 characters LoonInspect stores" in words
    assert "User and Location" in words and "SQLSTATE 22001" in words
    assert SECRET not in words and "Check database health" not in words


def test_a_multi_row_insert_names_the_column_of_the_refused_value() -> None:
    exc = DBAPIError(
        "INSERT INTO installed_apps (device_id, name, bundle_id, version) VALUES "
        "($1::INTEGER, $2::VARCHAR, $3::VARCHAR, $4::VARCHAR), ($5::INTEGER, $6::VARCHAR, $7::VARCHAR, $8::VARCHAR)",
        (1, "Maps.app", "com.apple.Maps", "3.0", 1, "Odd.app", "com.example.odd", SECRET * 4),
        _Refused("22001", "value too long for type character varying(64)"),
    )
    words = refused_value_error(exc, jamf_id="7")
    assert "an application's version it reports is longer" in words and "Applications inventory" in words
    assert SECRET not in words and "serial" not in words


def test_a_nul_in_json_names_the_inventory_entries_and_a_statement_it_cannot_read_says_a_value() -> None:
    exc = DBAPIError(
        "INSERT INTO observation_entries (digest, kind, body, label) VALUES ($1::VARCHAR, $2::VARCHAR, $3::JSONB, $4::VARCHAR)",
        ("v0:ab", "certificate", json.dumps({"commonName": "a\x00b"}), None),
        _Refused("22P05", "unsupported Unicode escape sequence"),
    )
    assert "an entry in one of its inventory lists it reports holds a character LoonInspect cannot store" in (
        refused_value_error(exc, jamf_id="7") or ""
    )
    unreadable = DBAPIError("SELECT 1", None, _Refused("22021", 'invalid byte sequence for encoding "UTF8": 0x00'))
    assert "was not recorded: a value it reports holds a character" in (refused_value_error(unreadable, jamf_id="7") or "")


def test_any_other_database_failure_keeps_its_generic_words() -> None:
    exc = DBAPIError("INSERT INTO devices (hostname) VALUES ($1::VARCHAR)", ("x",), _Refused("22P02", "invalid input"))
    assert refused_value_error(exc, jamf_id="7") is None
    assert refused_value_error(RuntimeError("ingest failed for this device"), jamf_id="7") is None
