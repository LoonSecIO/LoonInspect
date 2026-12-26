"""The `deviceMeta` block against the ruling that spent its slots (#189).

#189 ruled the starting keys on 2026-08-31: **twelve of thirteen slots spent, the
thirteenth held open deliberately** — adding a key costs one release, removing one is a
breaking change to every saved search a customer ever wrote. PR #191 built the block and
carried two keys the ruling's own *Refused* table had cut, `comparison` and
`collectionID`, because the code they came from (`run_meta`) predated the ruling and
nothing held it to the table. This suite is that mechanism.

It matters more than the two keys. `deviceMeta` is the one object whose cost is measured
in fields x events x devices x syncs: it is stamped onto every app, every extension
attribute, every certificate and every profile a device produces, and the fan-out
([#242](https://github.com/LoonSecIO/LoonInspect/issues/242)) multiplies it again. A key
that drifts in here is not one wrong field, it is one wrong field written a hundred-odd
times per device per sync — and after the public flip it can never be taken back, because
additive-only clause 3 (`docs/splunk-wire-vocabulary.md` §5) says a key that ships is
never removed.

Since #223 (2026-09-03) it judges the set on **both** device families. `device.change`
carries the same block, built by `app.changes.derive._change_device_meta` from the
observation and the run rather than from the `Device` row — the fold #243 ruled — so the
membership question is now asked of two producers, and the second half of this file is
what holds them to one vocabulary and one `eventID` derivation.

Pure logic, no database: both builders read a `RunContext` out of a ContextVar, and a
`Device` row and an `Observation` can be built in hand. `tests/test_runs.py` asserts the
inventory block end to end against a real sweep, `tests/test_wire_casing.py` judges the
casing of every family at once and pins the two blocks against each other on real
payloads; this file is the one that judges the *membership* of the set.
"""

from __future__ import annotations

import uuid as uuidlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.changes.derive import _change_device_meta, _event_payload
from app.core.runs import (
    LOCK_DEVICE_SWEEP,
    TRIGGER_SWEEP,
    RunContext,
    pull_event_id,
    reset_run,
    run_meta,
)
from app.core.runs import set_run as _set_run
from app.core.wire import ENVELOPE
from app.core.wire_vocabulary import DEVICE_ID_KEYS
from app.mdm.jamf.contract import (
    SUBJECT_COMPUTER,
    SUBJECT_COMPUTER_GROUP,
    Observation,
    SectionContent,
)
from app.mdm.service import _device_meta
from app.models.schema import Device, DeviceChange
from app.schemas.payload import WIRE_SCHEMA_VERSION

# The ruling's table, in its own order, in the casing the wire ships today. The table was
# written the day before #188 froze `ID` uppercase on LoonInspect-minted names, so it
# spells slots 5 and 7 `jobId` and `connectionId`; #188 ruled the narrow uppercase clause
# and the code, `docs/runs.md` and `docs/splunk-wire-vocabulary.md` §4 all carry `jobID`
# and `connectionID`. The names are the ruling's; the casing is #188's.
RULED_TWELVE: tuple[str, ...] = (
    "serialNumber",  # 1  identity   — the join key across every sourcetype
    "jamfProID",  # 2  identity   — the only identity that costs zero aperture
    "hostName",  # 3  identity   — what every OTHER sourcetype in the customer's Splunk knows
    "eventID",  # 4  correlation— one device's one pull, exactly
    "jobID",  # 5  provenance — the run (`jobId` in the ruling's table, #188 recased)
    "shortDate",  # 6  correlation— the cheap daily grain
    "connectionID",  # 7  scope      — a security control, not readability (#188 recased)
    "trigger",  # 8  provenance — sweep | manual | webhook
    "lastReportDate",  # 9  freshness  — current app list, or six weeks stale
    "managed",  # 10 scope      — the compliance filter, two values fleet-wide
    "schemaVersion",  # 11 integrity
    "custom",  # 12 reserved   — NAME ONLY, zero bytes in v0
)

# Slot 12 reserves a name and ships nothing: "Reserve the name, freeze the shape, ship no
# code." The feature is its own issue for the first post-flip release. Reserving is what
# closes the 2029 hazard structurally — with customer keys in the flat namespace a
# customer who picks `osVersion` in 2026 permanently blocks the product from adding it.
RESERVED = "custom"
SHIPPED_ELEVEN: tuple[str, ...] = tuple(key for key in RULED_TWELVE if key != RESERVED)

# The ruling's *Refused* table, plus the two this file exists for. Each was cut on its own
# argument and each has a stated home elsewhere; what is asserted here is only that none
# of them is in `deviceMeta`.
REFUSED: dict[str, str] = {
    # The two that shipped anyway in PR #191, and the reason this suite exists.
    "comparison": "describes run history, not the row — `_comparison_for` returns "
    "`delta` for every device of every run after the first. Rides `run.completed`, "
    "joined by jobID.",
    "collectionID": "verified null on the entire webhook path, so a BY clause over it "
    "produces a null bucket that silently means `webhook`. Belongs on the run's own "
    "event, joined by jobID.",
    # The rest of the refused table, pinned so a later round has to re-argue rather than
    # rediscover.
    "assignedUser": "drags USER_AND_LOCATION into the mandatory aperture — serial-keyed lookup",
    "department": "structurally empty (Jamf 11.31 returns departmentId) — lookup",
    "building": "structurally empty (Jamf 11.31 returns buildingId) — lookup",
    "site": 'Jamf\'s no-site sentinel is the literal string "None" — connectionID, then custom.groups',
    "udid": "the closest call — lineage is the observation ledger's job, not Splunk's",
    "osVersion": "mortgages OPERATING_SYSTEM permanently — the os sub-event",
    "supervised": "already first-class on the general sub-event",
    "lastReportDays": "decays into a lie the day after indexing — compute at search time",
    "daysSince": "same, and unreachable at delivery anyway",
    "tenantID": "one constant repeated millions of times a night — the index and the token",
    "apertureDigest": "a property of the run — loon:run, joined by jobID",
    "contractVersion": "a property of the run — loon:run, joined by jobID",
    "collectorVersion": "a property of the run — loon:run, joined by jobID",
    "occurredAt": "already on the payload top level and in the HEC time envelope",
    "jamfHost": "~104 GB/yr for legibility the HEC `source` slot gives away",
}

_RUN_ID = uuidlib.UUID("6f1b6f7e-6d2b-4d4a-9c6d-0f4c2a7f9c11")
_WINDOW = datetime(2026, 8, 31, 2, 0, tzinfo=UTC)


@pytest.fixture
def run() -> Iterator[RunContext]:
    """A sweep run with BOTH refused values populated.

    Deliberately not null: a test whose fixture happened to carry `collection_id=None`
    would pass against the null-dropping rule rather than against the ruling, and would
    keep passing the day someone put the key back.
    """
    context = RunContext(
        id=_RUN_ID,
        connection_id=1,
        collection_id=4,
        trigger=TRIGGER_SWEEP,
        comparison="delta",
        lock_class=LOCK_DEVICE_SWEEP,
        window_start=_WINDOW,
    )
    token = _set_run(context)
    try:
        yield context
    finally:
        reset_run(token)


def _device(**overrides) -> Device:
    """A device with every ruled key's source populated, so the emitted set is the whole
    shipped eleven rather than whatever survived the null drop."""
    fields = {
        "mdm_provider": "jamf",
        "external_id": "1743",
        # The ID space the id lives in (#233); a row always carries one, and a Python-side
        # `Device()` gets the column default only at INSERT, so it is set here.
        "platform": "macos",
        "serial_number": "C02EXAMPLE01",
        "hostname": "kyle-mbp",
        "last_inventory_at": datetime(2026, 8, 31, 21, 44, 3, tzinfo=UTC),
        "managed": True,
    }
    return Device(**(fields | overrides))


def test_the_block_is_exactly_the_ruled_eleven(run: RunContext) -> None:
    """The whole ruling in one assertion: the names, and nothing but the names.

    Equality, not containment, in both directions. A subset check would miss the defect
    this suite was written for — `comparison` and `collectionID` were *extra*, not
    missing — and a superset check would miss a key silently dropped.

    A set, not a sequence: JSON objects carry no order and Splunk's extraction does not
    see one, so pinning the emitted order would be a test asserting something the wire
    does not promise.
    """
    assert set(_device_meta(_device())) == set(SHIPPED_ELEVEN)


def test_the_two_keys_the_ruling_cut_are_gone(run: RunContext) -> None:
    """#189's *Refused* table, held against the block PR #191 actually built.

    The run context above carries a real `comparison` and a real `collection_id`, so this
    fails on the code rather than on the fixture.
    """
    meta = _device_meta(_device())
    for key, why in REFUSED.items():
        assert key not in meta, f"#189 refused `{key}`: {why}"
    assert {"comparison", "collectionID"} & set(meta) == set()


def test_the_run_half_is_four_keys_not_six(run: RunContext) -> None:
    """`run_meta()` is the producer, so the refusal is enforced where the keys were born.

    Removing them at `_device_meta` and leaving `run_meta` spreading six would put the
    block one `**` away from carrying them again.
    """
    assert set(run_meta()) == {"jobID", "trigger", "connectionID", "shortDate"}
    assert set(run_meta()) < set(SHIPPED_ELEVEN)


def test_the_reserved_slot_ships_no_bytes(run: RunContext) -> None:
    """Slot 12 is a name, not a key. `custom` is ruled and emitted by nothing in v0 — the
    shape (`custom.groups`, `custom.ea`) is frozen precisely so that adding it later is
    not a shape change to `| fields deviceMeta.*`."""
    assert RESERVED in RULED_TWELVE
    assert RESERVED not in _device_meta(_device())


def test_the_cap_holds_with_room_for_the_open_slot(run: RunContext) -> None:
    """Thirteen keys, twelve spent, one held open. The unspent slot is the only insurance
    against being wrong about something nobody has thought of yet, so the assertion is on
    the cap and on the ruling's own budget, not just on today's count."""
    assert len(RULED_TWELVE) == 12
    assert len(_device_meta(_device())) == 11
    assert len(_device_meta(_device())) <= 13


def test_an_addigy_mac_takes_the_thirteenth_key_in_place_of_jamfs(run: RunContext) -> None:
    """Kyle, 2026-12-24 (#1228): the ID goes under a key of its own and `jamfProID` is absent, never both. That is the
    last slot, so the next key anyone proposes has to displace a ruling. A policy is not an agent and carries neither."""
    jamf, addigy = _device_meta(_device()), _device_meta(_device(mdm_provider="addigy"))
    assert set(addigy) == set(jamf) - {"jamfProID"} | {"addigyAgentID"} and addigy["addigyAgentID"] == jamf["jamfProID"]
    assert len({*RULED_TWELVE, *DEVICE_ID_KEYS.values()}) == 13
    change = _change_device_meta(_observation(), "addigy")
    assert set(change) == set(_change_device_meta(_observation())) - {"jamfProID"} | {"addigyAgentID"}
    assert change["eventID"] == _change_device_meta(_observation())["eventID"]
    policy = _change_device_meta(_observation(subject_kind=SUBJECT_COMPUTER_GROUP), "addigy")
    assert not set(policy) & set(DEVICE_ID_KEYS.values())


def test_nulls_are_dropped_rather_than_shipped(run: RunContext) -> None:
    """The rule that pays for the block being over half the raw feed. A device Jamf has
    never completed inventory on ships without `lastReportDate`, not with a null — and the
    emitted set stays a subset of the ruled names either way."""
    meta = _device_meta(_device(last_inventory_at=None, hostname="", managed=None))
    assert "lastReportDate" not in meta
    assert "hostName" not in meta
    assert "managed" not in meta
    assert all(value is not None for value in meta.values())
    assert set(meta) < set(SHIPPED_ELEVEN)


def test_the_values_are_the_ruled_ones(run: RunContext) -> None:
    """Names alone are not the contract — a key carrying the wrong value is the same
    zero-rows-with-no-error failure as a misspelled one.

    `eventID` is asserted as its derivation rather than as a literal: it is derived, not
    minted, ON PURPOSE, so a retry recomputes the same id and any other producer of this
    pull can arrive at it without either side passing it along.
    """
    meta = _device_meta(_device())
    assert meta["jobID"] == str(_RUN_ID)
    assert meta["trigger"] == TRIGGER_SWEEP
    assert meta["connectionID"] == 1
    assert meta["shortDate"] == "2026-08-31"
    assert meta["eventID"] == pull_event_id(_RUN_ID, "macos", "1743")
    assert meta["serialNumber"] == "C02EXAMPLE01"
    assert meta["jamfProID"] == "1743"
    assert meta["hostName"] == "kyle-mbp"
    assert meta["lastReportDate"] == "2026-08-31T21:44:03+00:00"
    assert meta["managed"] is True
    assert meta["schemaVersion"] == WIRE_SCHEMA_VERSION


def test_outside_a_run_the_block_is_the_device_half_alone() -> None:
    """No run fixture. `run_meta()` returns `{}` outside a run, so the block degrades to
    the device's own keys instead of raising — and `eventID`, which needs the run, drops
    out under the null rule rather than shipping a half-derived id."""
    meta = _device_meta(_device())
    assert "eventID" not in meta
    assert set(meta) == {"serialNumber", "jamfProID", "hostName", "lastReportDate", "managed", "schemaVersion"}
    assert set(meta) < set(SHIPPED_ELEVEN)


# --- the same block on the other device family (#223, on the fold #243 ruled) --------


def _observation(subject_kind: str = SUBJECT_COMPUTER, **overrides) -> Observation:
    """One pull as the ledger saw it. GENERAL is present with the one field the block
    reads out of a section, so the emitted set is what a full aperture produces."""
    general = SectionContent(
        name="general", digest="sha256:general", body={"name": "kyle-mbp", "remoteManagement": {"managed": True}}
    )
    fields = {
        "subject_kind": subject_kind,
        "subject_id": "1743",
        "sections": {"general": general},
        "observed_at": datetime(2026, 8, 31, 21, 44, 3, tzinfo=UTC),
        "serial_number": "C02EXAMPLE01",
        "label": "kyle-mbp",
    }
    return Observation(**(fields | overrides))


def test_a_change_carries_the_ruled_names_and_no_others(run: RunContext) -> None:
    """#223: `device.change` carried no block at all, so a change joined to its own
    inventory pass through `jobID` + `jamfProID` — the two-term join #189 rejected because
    it "can be half-used, returning a plausible superset with no error".

    The names are the ruling's, in both directions: nothing invented for this family, and
    nothing here that `deviceMeta` does not already mean on the other one. A key minted on
    one family only would be the fan-out's cost paid twice for one fact.
    """
    meta = _change_device_meta(_observation())
    assert set(meta) < set(RULED_TWELVE)
    assert RESERVED not in meta
    assert set(meta) == {
        "jobID",
        "trigger",
        "connectionID",
        "shortDate",
        "eventID",
        "serialNumber",
        "jamfProID",
        "hostName",
        "lastReportDate",
        "managed",
        "schemaVersion",
    }
    assert all(value is not None for value in meta.values())


def test_the_two_device_families_derive_one_event_id_from_one_formula(run: RunContext) -> None:
    """#243 question 4, and PR #255's note asking #223 to pin it rather than inherit it.

    `eventID` is derivable ON PURPOSE so that any other producer of the same pull can
    arrive at the value without either side passing it along — this is the second producer,
    and this assertion is what makes "same formula, same value" a fact rather than a
    coincidence of two call paths.

    The one seam left open, honestly: the two ids are reached differently — the inventory
    side is `str(computer.get("id") or general.get("id"))` and the ledger side is
    `raw.get("id")` with a null fallback — so at a Jamf id of `0` they would diverge and
    produce a silently wrong join key. Jamf Pro numbers objects from 1.
    """
    device_meta = _device_meta(_device())
    change_meta = _change_device_meta(_observation())

    # The name is the platform and the id, joined by a byte neither can contain (#234).
    assert change_meta["eventID"] == device_meta["eventID"] == str(uuidlib.uuid5(_RUN_ID, "macos\x1f1743"))
    assert device_meta["eventID"] == pull_event_id(_RUN_ID, "macos", "1743")
    # And the whole block agrees, key for key, on the pull both families are describing.
    assert {key: change_meta[key] for key in change_meta} == {key: device_meta[key] for key in change_meta}


def test_a_change_reads_this_pull_rather_than_the_row_the_last_one_left(run: RunContext) -> None:
    """Why the block is built from the observation and not from the `Device` row.

    In `mdm.service.ingest_computer` the derivation runs BEFORE `process_sync` writes the
    row, so a block read from the row would carry the PREVIOUS pull's hostname, report date
    and managed flag beside this pull's change — and the two families would disagree about
    the device on exactly the pull the fold exists to correlate. A renamed Mac is the case
    that shows it.
    """
    stale = _device(hostname="old-name", last_inventory_at=datetime(2026, 8, 30, tzinfo=UTC))
    renamed = _observation(label="kyle-mbp-2")

    assert _change_device_meta(renamed)["hostName"] == "kyle-mbp-2" != _device_meta(stale)["hostName"]
    assert _change_device_meta(renamed)["lastReportDate"] == "2026-08-31T21:44:03+00:00"


def test_a_narrow_aperture_drops_keys_rather_than_inventing_them(run: RunContext) -> None:
    """The null-drop rule, on the keys a section feeds.

    A collection that does not ask Jamf for GENERAL gets a record with no `general` object,
    so `canonicalize_computer` has no name, no report date and no managed flag to carry —
    and HARDWARE is where the serial lives. Absence of observation is not absence of the
    fact (#98's discipline on the current-state row), so those keys are absent rather than
    null, empty or guessed at, exactly as they are on the inventory family.
    """
    meta = _change_device_meta(_observation(sections={}, label=None, observed_at=None, serial_number=None))

    assert set(meta) == {"jobID", "trigger", "connectionID", "shortDate", "eventID", "jamfProID", "schemaVersion"}
    assert set(meta) < set(SHIPPED_ELEVEN)
    # The pull's own identity survives any aperture: this is still the join key.
    assert meta["eventID"] == pull_event_id(_RUN_ID, "macos", "1743")


def test_a_group_subject_gets_the_run_half_and_its_own_id_only(run: RunContext) -> None:
    """A smart group's definition is a subject, not a Mac.

    No `eventID`, because it is `uuid5(run, platform ␟ jamfProID)` over an id from a different id
    space (#234) — deriving one from the same formula would mint a correlation key that
    collides with a computer's by construction. No `hostName` and no `serialNumber`, for
    the reason the envelope's `host` is also left absent: an absent identity is
    recoverable, an invented one is not.

    `jamfProID` stays the object's own id, which is #212's ruling kept by #243 — the
    sourcetype `loon:jamf:mac:computerGroup:change` is what separates the id spaces.
    """
    meta = _change_device_meta(
        Observation(
            subject_kind=SUBJECT_COMPUTER_GROUP,
            subject_id="12",
            sections={},
            label="Devices out of Checkin Compliance",
        )
    )
    assert set(meta) == {"jobID", "trigger", "connectionID", "shortDate", "jamfProID", "schemaVersion"}
    assert meta["jamfProID"] == "12"
    assert set(meta) < set(SHIPPED_ELEVEN)


def test_outside_a_run_a_change_block_is_the_subject_half_alone() -> None:
    """No run fixture. `run_meta()` is empty outside a run and `eventID` needs the run, so
    the block degrades instead of raising or shipping a half-derived id — the same
    behaviour the inventory family has."""
    meta = _change_device_meta(_observation())
    assert "eventID" not in meta and "jobID" not in meta
    assert set(meta) == {"serialNumber", "jamfProID", "hostName", "lastReportDate", "managed", "schemaVersion"}


def test_the_docs_name_the_same_keys() -> None:
    """`docs/runs.md` §4 carries the block's own JSON example, and it is what a reader
    reaches for before the code. It drifting is how PR #191's two extra keys stayed
    invisible for three days."""
    docs = Path(__file__).resolve().parents[2] / "docs" / "runs.md"
    text = docs.read_text()
    example = text.split("The `deviceMeta` block on `device.inventory` and `device.inventory.changed`, ruled in #189:", 1)[1]
    example = example.split("```", 2)[1]
    assert set(REFUSED) & set(RULED_TWELVE) == set()
    for key in SHIPPED_ELEVEN:
        assert f'"{key}"' in example, f"docs/runs.md's deviceMeta example is missing {key}"
    for key in ("comparison", "collectionID"):
        assert f'"{key}"' not in example, f"docs/runs.md still shows the refused key {key}"


# --- the level a refused key can hide at (#308) ---------------------------------------

# `_event_payload` reads two attributes off the connection and nothing else, so the row
# is stood up in hand here exactly as tests/test_wire.py does — this file stays pure
# logic, no database.
_CONNECTION = SimpleNamespace(id=1, provider="jamf", base_url="https://acme.jamfcloud.com")


def _change_row(**overrides) -> DeviceChange:
    """One kept change as `derive_and_record` writes it — an app version bump by default,
    the shape Kyle pasted onto #308."""
    fields = {
        "subject_kind": SUBJECT_COMPUTER,
        "subject_id": "1743",
        "subject_label": "kyle-mbp",
        "serial_number": "C02EXAMPLE01",
        "udid": "0F0E0D0C-0B0A-4908-8706-050403020100",
        "observed_at": datetime(2026, 8, 31, 21, 44, 3, tzinfo=UTC),
        "collected_at": datetime(2026, 8, 31, 21, 44, 27, tzinfo=UTC),
        "trigger": TRIGGER_SWEEP,
        "section": "applications",
        "entry_kind": "application",
        "entry_identity": {"name": "Google Chrome.app", "bundleId": "com.google.Chrome"},
        "change": "updated",
        "old_value": {"name": "Google Chrome.app", "version": "152.0.7977.65"},
        "new_value": {"name": "Google Chrome.app", "version": "152.0.7977.83"},
        "level": "normal",
        "details": {"changedFields": ["version"]},
        "policy_version": "v0",
    }
    return DeviceChange(**(fields | overrides))


# The subset of REFUSED that is refused at EVERY depth of a device event, not merely from
# the block. #189's table is a *block* table — most of it turns on what `deviceMeta` costs
# when written once per app, per EA, per cert and per profile, and `udid` and `occurredAt`
# are refused there while riding the top level by design ("already on the payload top
# level" is the table's own note on `occurredAt`). These five are different: each was cut
# because the fact belongs to another event family or to the envelope, joined by `jobID`,
# which is an argument about the device event as a whole and does not stop at a depth.
#
# `jamfHost` is the one to read twice. #189 refused it because "the HEC `source` slot gives
# it away" — and `device.change` shipped exactly that fact at its root under the spelling
# `jamfUrl` until #308. Same argument, different spelling, one level up.
REFUSED_ANYWHERE: tuple[str, ...] = (
    "comparison",
    "collectionID",
    "apertureDigest",
    "contractVersion",
    "collectorVersion",
    "jamfHost",
)


def test_a_refused_key_cannot_return_one_level_up(run: RunContext) -> None:
    """#308: the defect this file's own mechanism missed for a day.

    `comparison` was cut by #189 and removed from the block by #258 — and `device.change`
    went on shipping it at the event's TOP LEVEL, where both guards above, which read
    `_device_meta` and `_change_device_meta`, could not see it. A refusal that only holds
    at one depth is not a refusal; it is a place for the key to move to.

    So the run-scoped half of the table is now held against the whole delivered event, at
    both depths. The run fixture carries a real `comparison` and a real `collection_id`,
    so this fails on the code rather than on the fixture.
    """
    payload = _event_payload(_change_row(), _CONNECTION, _change_device_meta(_observation()))
    assert set(REFUSED_ANYWHERE) < set(REFUSED), "the subset is #189's table, not a second list"
    for key in REFUSED_ANYWHERE:
        assert key not in payload, f"#189 refused `{key}` and it is back at the top level: {REFUSED[key]}"
        assert key not in payload["deviceMeta"], f"#189 refused `{key}`: {REFUSED[key]}"
    # The block's own table still holds at the block, whole — including the entries that
    # ride the top level on purpose (`udid`, `occurredAt`) and are refused only from here.
    for key, why in REFUSED.items():
        assert key not in payload["deviceMeta"], f"#189 refused `{key}`: {why}"
    assert payload["udid"] == "0F0E0D0C-0B0A-4908-8706-050403020100"


def test_the_change_event_names_the_device_in_the_block_and_nowhere_else(run: RunContext) -> None:
    """#308 Q1. Five values were written twice, and the cost was not the bytes.

    The inventory sub-event carries no top-level identity at all (`app.core.hec_fanout`),
    so the hoisted copies made a customer's bare `serialNumber=` match changes and return
    nothing from inventory — a plausible subset with no error, which is the exact failure
    #189 refused the two-term join for. One depth, both families.

    `jobID` is the deliberate exception and stays hoisted: #220 ruled it so that one bare
    predicate joins every family, and the inventory families carry it at the root too.
    """
    payload = _event_payload(_change_row(), _CONNECTION, _change_device_meta(_observation()))
    meta = payload["deviceMeta"]
    for key in ("serialNumber", "jamfProID", "trigger", "connectionID"):
        assert key in meta
        assert key not in payload, f"`{key}` is `deviceMeta.{key}` on both families, not a root key (#308)"
    assert payload["jobID"] == meta["jobID"] != None  # noqa: E711 — the one ruled hoist (#220)
    # And the instance is the envelope's, never a body key: `jamfUrl` duplicated a
    # `source` that costs no licence volume (app.core.wire's opening doctrine).
    assert "jamfUrl" not in payload
    assert payload[ENVELOPE]["source"] == "acme.jamfcloud.com"


def test_subject_label_survives_because_a_group_has_no_other_name(run: RunContext) -> None:
    """#308's carve-out, ruled by Kyle: `subjectLabel` stays on every subject kind.

    On the fourteen section sourcetypes it can only be `deviceMeta.hostName`. On the
    fifteenth it is the only name the event has — the block drops `hostName` for a group,
    the envelope drops `host`, and a group-definition change is a scalar diff, so
    `entryLabel` is null too. Removing it would page an admin with `jamfProID: "12"`.
    """
    computer = _event_payload(_change_row(), _CONNECTION, _change_device_meta(_observation()))
    assert computer["subjectLabel"] == computer["deviceMeta"]["hostName"] == "kyle-mbp"

    group_meta = _change_device_meta(_observation(subject_kind=SUBJECT_COMPUTER_GROUP))
    group = _event_payload(
        _change_row(
            subject_kind=SUBJECT_COMPUTER_GROUP,
            subject_label="Devices out of Checkin Compliance",
            serial_number=None,
            udid=None,
            section="definition",
            field="criteria",
            entry_kind=None,
            entry_identity=None,
            change="changed",
            details=None,
        ),
        _CONNECTION,
        group_meta,
    )
    assert "hostName" not in group_meta and "host" not in group[ENVELOPE]
    assert group["subjectLabel"] == "Devices out of Checkin Compliance"


def test_the_event_drops_its_nulls_at_both_depths(run: RunContext) -> None:
    """#308 Q2. `_change_device_meta` filtered its own nulls and the payload did not, so
    one event shipped under two rules — which is how `"field": null` and
    `"entryLabel": null` reached a customer's index on every app change ever emitted.

    Licensed by clause 3's own second sentence: a key that stops being computed "is absent
    under the null-dropping rule that already governs deviceMeta". It also makes `field=*`
    a selector for scalar changes rather than a predicate matching everything.
    """
    app_change = _event_payload(_change_row(), _CONNECTION, _change_device_meta(_observation()))
    # `field` is set only by the scalar-section path, so on a list section it is null on
    # every event that will ever be emitted; `entryLabel` needs a SectionSpec.entry_label,
    # which `applications` does not declare.
    assert "field" not in app_change and "entryLabel" not in app_change
    assert app_change["entryKind"] == "application"

    group = _event_payload(
        _change_row(
            subject_kind=SUBJECT_COMPUTER_GROUP,
            subject_label="Stale check-ins",
            serial_number=None,
            udid=None,
            section="definition",
            field="criteria",
            entry_kind=None,
            entry_identity=None,
            change="changed",
            details=None,
        ),
        _CONNECTION,
        _change_device_meta(_observation(subject_kind=SUBJECT_COMPUTER_GROUP)),
    )
    for key in ("serialNumber", "udid", "entryKind", "entryIdentity", "entryLabel", "details"):
        assert key not in group, f"a group change still ships a structural null `{key}` (#308)"
    assert group["field"] == "criteria"
    assert all(value is not None for key, value in group.items() if key != ENVELOPE)


def test_two_id_spaces_sharing_a_jamf_id_derive_two_event_ids(run: RunContext) -> None:
    """#234: a computer and a mobile device can share `1743` in Jamf's two ID spaces, and
    `eventID` is the selector analysts use across sourcetypes — so the platform is in the
    name, read off the row, and the two devices' pulls are two keys."""
    mac = _device_meta(_device(platform="macos"))
    ipad = _device_meta(_device(platform="ios"))
    assert mac["eventID"] != ipad["eventID"]
    # `jamfProID` stays the bare id on both, by decision: the sourcetype says which object.
    assert mac["jamfProID"] == ipad["jamfProID"] == "1743"


def test_one_device_derives_one_event_id_across_calls_in_one_run(run: RunContext) -> None:
    """Derived, not minted: a retry within the run recomputes the same id."""
    assert _device_meta(_device())["eventID"] == _device_meta(_device())["eventID"]
    assert _device_meta(_device())["eventID"] == pull_event_id(_RUN_ID, "macos", "1743")


# --- the third producer: a departure, and the one return that is not symmetric ---------


def test_a_departure_carries_no_event_id_and_a_return_carries_the_pull_that_read_it(run: RunContext) -> None:
    """#179's 4.2, and the one asymmetry 4.6 rules.

    `eventID` is `uuid5(run, platform ␟ jamfProID)` and names *a pull of that subject*. A
    departure is derived from an ABSENCE — there is no pull — so minting one would fabricate
    a correlation key for a read that never happened, and the key is withheld on either
    subject. A return is the exception, and only for a Mac: the Mac was genuinely read, so
    the id it is handed is real rather than invented. An object's return coincides with a
    census of every object, not with a pull of that one, so it is handed none.

    Judged beside `_change_device_meta` because the two blocks must degrade the same way:
    this is the third producer of #189's block, and a third rule would be a third vocabulary.
    """
    from app.observations.departure_events import _mac_device_meta, _object_device_meta

    departed = _object_device_meta("101")
    assert set(departed) == {"jobID", "trigger", "connectionID", "shortDate", "jamfProID", "schemaVersion"}
    assert "eventID" not in departed and "hostName" not in departed and "serialNumber" not in departed
    assert departed["jamfProID"] == "101"
    assert set(departed) < set(SHIPPED_ELEVEN), "a departure mints no name the block does not already have"

    # A Mac takes the WHOLE block as its `Device` row last knew it (#495) and drops the same key
    # for the same reason; its return keeps it, handed the id of the pull that read it — the same
    # key the inventory family and `device.change` agree on, never a second spelling.
    gone = _mac_device_meta(_device(), subject_id="1743", pulled=False)
    returned = _mac_device_meta(_device(), subject_id="1743", pulled=True)
    assert set(gone) == set(SHIPPED_ELEVEN) - {"eventID"}
    assert set(returned) == set(SHIPPED_ELEVEN)
    assert returned["eventID"] == pull_event_id(run.id, "macos", "1743")
    # A Mac whose Device row is gone degrades to the object block rather than inventing identity.
    assert _mac_device_meta(None, subject_id="101", pulled=False) == departed
