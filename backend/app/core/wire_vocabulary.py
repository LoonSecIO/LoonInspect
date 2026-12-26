"""The frozen v0 Splunk wire vocabulary — the sourcetype tree and its wrapper keys (#188).

The vocabulary had been ruled three times, differently, and no artifact held the answer.
This module is that artifact: every sourcetype string and every body wrapper key the
product will ever mint is derived here, and `docs/splunk-wire-vocabulary.md` is generated
from it. `props.conf [<sourcetype>]` stanzas accept no wildcards, so each string minted
is a hand-written stanza in a customer's Splunk forever, and SPL field names are
case-sensitive — a wrong one returns zero rows with no error.

Amendments are additive and owned by the issue that rules them — #229 added the `alert`
enrichment and #220 the sub-event keys on 2026-09-02, #243 the `:change` family and #242
the run-family event types on 2026-09-03 — and #188 stays closed: the ruling issue edits
this module, regenerates the doc, pins the refused spelling in
`tests/test_wire_vocabulary.py`, and leaves one pointer on #188.

Where the rest of the contract lives: the casing law and the `deviceMeta` block are in
`docs/runs.md` (#189); the envelope — `time` / `host` / `source` — is `app.core.wire`;
the read aperture that decides which sections are fetched at all is
`app.mdm.jamf.contract.SECTIONS`, which this module reads rather than restates, so a
section cannot be collected without a name to travel under.

What is stamped, and by whom. Five families carry a sourcetype on Splunk HEC deliveries,
and every string comes from this module and nowhere else (#222's acceptance): the
`:change` family (#223, 2026-09-03 — the first the product ever stamped, because
`device.change` was already at sub-event grain); the section tree, on the sub-events the
fan-out (#242, 2026-09-03) expands one `device.inventory` snapshot into — `sourcetype()`
read through `registry_rows()`; the run family, `run.completed` and `run.failed`, under
`ASSERTION_SOURCETYPE`; and the delta family, `device.inventory.changed`, under
`DELTA_SOURCETYPE` (#277, 2026-09-03, stamped the day before the flip); and the departure
family, `subject.departure` AND `subject.returned` — two types, one string — under
`DEPARTURE_SOURCETYPE` (#179, 2026-09-16). `app.core.outbox`
stamps all five, on the `splunk_hec` destination type only. Still under the HEC input's
own default: only `destination.test` (deliberately identifiable). The three enrichment
strings are minted with no writer, because an enrichment rides inline on the app sub-event.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.mdm.jamf.contract import SUBJECT_COMPUTER, SectionSpec, sections_for

# The producer token leads because `loon:*` is then the one search that finds everything
# this product wrote, in an index it shares with EDR, DHCP and identity logs. The vendor
# segment is insurance for Addigy / Fleet / SimpleMDM, whose raw records genuinely differ
# in shape: `loon:*:mac:app` covers them all in one dashboard. `pro` is dropped — Jamf
# School, if it ever happens, is `loon:jamfschool:*`.
PRODUCER = "loon"

# LoonInspect's own assertions carry no vendor segment: they are statements about a run,
# not about a fleet. This is also the answer to open question 4 of
# docs/splunk-event-shaping.md — augmentations are namespaced, not flattened into Jamf's
# native fields.
ASSERTION_SOURCETYPE = f"{PRODUCER}:run"
INVENTORY_SUMMARY_EVENT_TYPE = "device.inventory.summary"
INVENTORY_SUMMARY_SOURCETYPE = f"{PRODUCER}:inventory:summary"

# The two event types that string carries — stamped since #242 (2026-09-03), in the same
# change as the section tree (#81's close-out: "`loon:run` on the run family in the same
# change"). The "shape about to change" reason that held the section tree back never
# applied to a run event. Named here rather than only in `app.core.runs` for the reason
# `CHANGE_EVENT_TYPE` is: the module that mints the string and the module that emits the
# event must not be able to drift apart, so `runs.RUN_COMPLETED_EVENT` and
# `runs.RUN_FAILED_EVENT` are these constants.
RUN_COMPLETED_EVENT_TYPE = "run.completed"
RUN_FAILED_EVENT_TYPE = "run.failed"
ASSERTION_EVENT_TYPES: frozenset[str] = frozenset({RUN_COMPLETED_EVENT_TYPE, RUN_FAILED_EVENT_TYPE})

# The delta family's own string — ruled 2026-09-03 (#277), stamped before the public flip
# so a customer's `props.conf` stanza and saved searches can key on
# `device.inventory.changed` by name rather than the HEC input's own default, which is
# free to move out from under an unstamped family before the flip and breaking the day it
# does after. Named under #188 ruling 3's assertion form, the way `loon:run` is: the delta
# is LoonInspect's own derivation — what happened to a device's app list between two
# pulls, computed in `app.mdm.service.process_sync` — not a wrapper around one Jamf
# object, so ruling 5 (the leaf equals the body's wrapper key) has no answer for it; the
# delta carries root-level `addedApps[]` / `removedApps[]`, not one wrapper key to be a
# leaf of. `loon:delta` was set aside on the ambiguity rule — `comparison=delta` on
# `run.completed` already means something else (docs/runs.md §4) — and the
# vendor-stamped alternative, `loon:jamf:mac:app:delta`, was on the record and refused:
# unlike `:change` and `vuln`, the delta is not a claim about a Jamf object's own fields,
# so the cross-vendor argument that won for those does not carry here.
DELTA_SOURCETYPE = f"{PRODUCER}:inventory:changed"

# Ruling 4 (#188): short where the fan-out is high, long where the section is one-per-
# device or low fan-out. Ambiguity overrides brevity — `user` / `account` was rejected
# because `userAndLocation` and `localUserAccounts` become indistinguishable, the same
# failure the contract's "readable English, no abbreviations" rule exists to prevent.
#
# Keyed by the contract's section name. Every entry in SECTIONS — the COMPUTER object's
# table (#235; `WRAPPER_REGISTRIES` below is where a second object's table would hang)
# — must appear here and nothing else may: tests/test_wire_vocabulary.py refuses the
# drift in both directions, so a section cannot be added to the read aperture without
# being given a name on the wire, and a name cannot outlive the section it travels for.
SECTION_WRAPPERS: dict[str, str] = {
    # one per device — long
    "general": "general",
    "hardware": "hardware",
    "operating_system": "operatingSystem",
    "user_and_location": "userAndLocation",
    "purchasing": "purchasing",
    "security": "security",
    "disk_encryption": "diskEncryption",
    "local_user_accounts": "localUserAccount",
    # many per device — short
    "applications": "app",
    "extension_attributes": "ea",
    "group_memberships": "group",
    "configuration_profiles": "profile",
    "certificates": "cert",
    "software_updates": "update",
}

# The platform segment, mapped to the Jamf object whose registry it reads (#235). The
# read branches by object — computers-inventory and mobile-devices are two endpoints and
# two section tables — while the wire branches by OS: `mac` reads the computer table, and
# `ios`, `ipados`, `tvos` and `visionos` will all read the one mobile table
# (docs/mobile-devices.md §2). Those four are deliberately absent until that table exists:
# `registry_rows(platform="ios")` used to iterate the computer sections whatever it was
# handed and emit `loon:jamf:ios:diskEncryption` — a stanza for a section iOS has no
# concept of — and a sourcetype string, once minted, is permanent (clause 5). So an
# unregistered platform raises, and the four strings are never minted by accident.
PLATFORM_SUBJECTS: dict[str, str] = {
    "mac": SUBJECT_COMPUTER,
}

# The wrapper tables, keyed like `contract.SECTION_REGISTRIES`: one per Jamf object, each
# in lock-step with its section table (tests/test_wire_vocabulary.py refuses drift in
# both directions, per object). The fourteen computer strings are ruled (#188) and none
# of them changes.
WRAPPER_REGISTRIES: dict[str, dict[str, str]] = {
    SUBJECT_COMPUTER: SECTION_WRAPPERS,
}


def registry_for(platform: str) -> tuple[dict[str, SectionSpec], dict[str, str]]:
    """`(sections, wrappers)` for one platform, or a ValueError naming the platform that
    has no registry yet — never the computer table by default."""
    subject = PLATFORM_SUBJECTS.get(platform)
    if subject is None:
        raise ValueError(
            f"no section registry for platform {platform!r}; the wire knows "
            f"{sorted(PLATFORM_SUBJECTS)} (docs/mobile-devices.md §2, #235)"
        )
    return sections_for(subject), WRAPPER_REGISTRIES[subject]


# Subjects that are not device sections. The ledger observes a smart group's definition as
# its own subject (`contract.SUBJECT_COMPUTER_GROUP`), canonicalized into a single
# `definition` section that SECTION_WRAPPERS has no answer for — so a group-definition
# change had no sourcetype at all until #243 ruled one on 2026-09-03.
#
# The entity segment names the SUBJECT, not the section: `computerGroup`, the camelCase of
# the ledger's subject kind and of the changes API's `subjectKind`. `groupDefinition` was
# refused because it says what changed and hides whose; `definition` alone because
# ambiguity overrides brevity (ruling 4) — `group` is already the device's
# `group_memberships` section, and a group has to stay distinguishable from the definition
# of a group. Long is right here: one event per group per edit is the lowest fan-out on the
# wire, which is exactly where ruling 4 keeps names long.
#
# The bare `loon:jamf:mac:computerGroup` is implied by the tree and deliberately not
# minted — nothing writes it. Only the `:change` compound enters the registry, so no string
# exists that nothing will ever produce (clause 5, and #222's own rule).
SUBJECT_WRAPPERS: dict[str, str] = {
    "computer_group": "computerGroup",
    "extension_attribute_definition": "extensionAttributeDefinition",
}

# Enrichment sections: LoonInspect's own answers about a Jamf object, carried on the
# object's sub-event rather than as sub-events of their own. All three are short by the
# same rule — they ride the highest fan-out object the product emits, one per app per
# device.
#
# `vuln` and `patch` were ruled 2026-09-01 against the competing `vulnerabilities{}` /
# `patching{}` spellings carried by #81 ruling 5 and the #113 CVE scope; those records
# were corrected rather than honoured, because the brevity rule applies cleanly where
# nothing is ambiguous.
#
# `alert` was ruled 2026-09-02 (#229) against the plural `alerts{}` that #81 ruling 5
# parked and #101 carries: singular, like every other wrapper. It is LoonInspect's own
# latch on the app — the NEW-app latch first (#101) — and never the customer's Splunk
# saved-search alert, which is the thing a LoonInspect `alert` is fired *on*. The latch
# is a fact about the app on this pull, so it rides inline; a lifecycle fan-out of what
# happened, if one is ever built, takes the reserved `loon:jamf:mac:app:alert` string
# the way #113's vulnerability design pairs an inline summary with lifecycle records.
# Nothing writes it in v0 — #101 shipped the alerts table and the Needs Attention rows
# (2026-09-04) with nothing on the wire, and emitting the block later is additive under
# clause 1. The shape it will take when someone does is written down in docs/alerts.md
# §8 — always present, `{"open": false}` or `{"open": true, "kinds": [...]}` — so the
# emitting session has a shape to freeze under clause 2 rather than one to invent.
# The field that grades an alert is `level`, reusing `app.changes.policy.LEVELS`, never
# `severity`. `app` is the only carrier: a device-scoped alert kind, if #101's close-out
# ever names one, is a carrier decision on the structure #243 rules for `change`, not a
# naming one — the leaf and its sense are fixed here, and moving the declaration between
# dicts changes nothing a customer can see.
ENRICHMENTS: dict[str, tuple[str, ...]] = {
    "app": ("patch", "vuln", "alert"),
}


# The third structure: a family marker, neither a section nor an enrichment. Ruled
# 2026-09-03 (#243), carrying #81 ruling 6 — "changes are their own sourcetypes, not
# inline; inline keys describe what IS, sourcetypes describe what HAPPENED" — onto the
# frozen tree.
#
# Why neither of the other two dicts could hold it. SECTION_WRAPPERS must equal SECTIONS in
# both directions, and `change` is not a section. ENRICHMENTS is keyed by carrier, so
# `change` under `app` would pass the guard and quietly make it an *app* enrichment —
# thirteen other sections and the group subject would get no `:change` at all — and this
# module defines an enrichment as something carried on the object's sub-event "rather than
# as sub-events of their own", which is the exact opposite of ruling 6.
#
# `:change` is a FAMILY MARKER, not a wrapper-key promise. #188 ruling 5 — the leaf equals
# the body's wrapper key — is scoped here to section and enrichment leaves. `device.change`
# already ships `change` as a scalar verb (`changed` / `added` / `removed` / `updated`,
# app.changes.derive), clause 2 forbids changing a shipped key's type or meaning, and that
# scalar is the one an analyst's `change=removed` search wants. What `:change` gets instead
# is ruling 2's property: `*:change` pulls every change across every subject and every
# vendor, the way `*:vuln` does. `vuln` is the precedent for the vendor segment too — it is
# equally LoonInspect's own derivation about a Jamf object, and it took the vendor-stamped
# compound leaf rather than a bare `loon:change`, so `loon:*:mac:app:change` stays the
# cross-vendor search the segment was declared as insurance for.
CHANGE_LEAF = "change"

# The event type the family travels under, and the only type this module stamps. #243's
# rider on ruling 1: the event TYPE does not split — `device.change` stays the family's
# single subscribable type, one entry in `app.core.outbox.KNOWN_EVENT_TYPES` and the unit
# a destination subscribes to, while the sourcetype fans out by entity. It is named here
# rather than only in the producer so the module that mints the string and the module
# that emits the event cannot drift apart: `app.changes.derive.EVENT_TYPE` is this
# constant.
CHANGE_EVENT_TYPE = "device.change"

# The departure family — ruled 2026-09-16 on #179, carrying #135's R3. **Two event types, one
# sourcetype**, and the pair is the design: `subject.departure` carries every departing subject
# kind on `subjectKind` (a SIEM asking "what left the fleet last night" must not subscribe three
# times), while a return is its own NAME rather than a `state` on the departure, so a search for
# departures is not one that has to exclude the returns hiding inside it. Named here for the
# reason `CHANGE_EVENT_TYPE` is: the module that mints the string and the module that emits the
# event must not be able to drift apart.
#
# `loon:departure` is #188 ruling 3's no-vendor assertion form, the way `loon:run` is — a
# departure is LoonInspect asserting something about the fleet, derived from an absence, not a
# vendor-shaped record of a Mac. ONE `props.conf` stanza carries both types, because `event=`
# separates them at search time and two stanzas for one shape would be two to keep in step plus
# a `loon:departure*` wildcard to remember. An object departure is also the first event in the
# vocabulary with no device in it: `host` is absent from the envelope and `deviceMeta` degrades
# to the run half plus the object's own id (#243's rider, applied unchanged).
DEPARTURE_EVENT_TYPE = "subject.departure"
RETURNED_EVENT_TYPE = "subject.returned"
DEPARTURE_EVENT_TYPES: frozenset[str] = frozenset({DEPARTURE_EVENT_TYPE, RETURNED_EVENT_TYPE})
DEPARTURE_SOURCETYPE = f"{PRODUCER}:departure"


# What survives the split: the body keys every fan-out sub-event carries, whatever
# sourcetype it lands under. Ruled 2026-09-02 on #220 — D1, carried over from #81's
# close-out — and named here rather than in the builder because the fan-out (#242) was not
# written yet, and the first sub-event ever emitted had to be right. `app.core.hec_fanout`
# reads this tuple; it spells none of the three by hand.
#
# `event` — the snapshot's own type, verbatim, on every sub-event it expands into. NOT a
#   per-sub-event discriminator: nothing mints `device.inventory.app`. `sourcetype` is
#   what says an event is an app rather than a certificate (#188 ruling 5, below: the
#   leaf is the wrapper key), and `event` is what keeps `event=device.*` selecting the
#   whole fan-out from one predicate — the same single-discriminator argument that moved the
#   run families off `event_type` (docs/runs.md §4). It also keeps a sub-event legible
#   on a destination that carries no sourcetype at all.
# `jobID` — the run, at the sub-event root. #220's hoist: one bare `jobID=$id$` joins
#   every family and every sub-event, rather than the two-term join the nested-only path
#   forced. Carried a second time inside `deviceMeta`, deliberately.
# `deviceMeta` — #189's block, whole. It is the reason the cap is thirteen keys: every
#   key in it is written once per app, per EA, per certificate and per profile.
#
# Three keys, and the last one is the expensive one. Anything proposed as a fourth is a
# #189 decision about a cost measured in fields x events x devices x syncs — ruff
# rejects the multiplication sign in a comment, so the doc carries the typography.
SUB_EVENT_KEYS: tuple[str, ...] = ("event", "jobID", "deviceMeta")


# Named once rather than spelled in `ordered_event_keys` and `hec_fanout` both: the block
# that trails every event it appears on is the same block `SUB_EVENT_KEYS` ends with.
_DEVICE_META_KEY = "deviceMeta"


def ordered_event_keys(body: Mapping[str, object]) -> dict[str, object]:
    """One delivered event, its keys in the order a person reads them (#286).

    **The family's own keys first**, in their existing relative order; then `event` and
    `jobID`; then `deviceMeta` last. The thing you opened the event to read is the first
    thing in it.

    **Why the head does not lead** (Kyle, 2026-09-04, ruling this against the
    head-first draft): `event` and `jobID` are *search* keys, not *reading* keys. Within
    one result set they are the same two values repeated on every row, so putting them
    first spends the most valuable screen space in Splunk on the least informative bytes
    on the event. You reach for them in SPL — `jobID=$id$`, `event=device.*` — where
    position is irrelevant, and a field's worth to a search does not depend on where it
    sits in the document. This is the shape the Jamf Pro Add-on for Splunk (v2) shipped, where the
    section object led every event and the meta block trailed it.

    `deviceMeta` trails for the same reason twice over: it is the largest block on the
    event — #189's thirteen keys, written once per app, per EA, per certificate and per
    profile — and it too is identical across every sub-event of one device.

    **Why anything had to impose it.** `event_outbox.payload` is `jsonb`, and Postgres
    normalises object keys by length then bytewise. Whatever order a producer wrote is
    gone before delivery reads the row, so `device.inventory.changed` was shipping
    `deviceMeta` wedged between `addedApps` and `occurredAt` — not a choice anyone made,
    just what the storage engine happened to return. A dict literal at the producer, the
    technique the add-on used, cannot survive that round trip; this is the same idea
    applied one layer later, where the row is read rather than written.

    Key order is semantically nothing: no consumer may depend on it, and none can, since
    JSON objects are unordered by specification. That is exactly why this is safe to
    impose after the vocabulary froze — it changes no name, no type, no value, and no
    sourcetype, so it sits outside the additive-only clauses rather than needing one.

    Deterministic, and that matters: delivery retries the same stored row up to ten times,
    and the bytes must not move between attempts. This is a pure function of `body`, so
    they do not.

    A key added later under clause 1 joins the content, ahead of the head — the
    alternative, a per-family table of key orders, would have to be updated by every
    future amendment and would be wrong the first time someone forgot.
    """
    head = tuple(key for key in SUB_EVENT_KEYS if key != _DEVICE_META_KEY)
    trailing = (*head, _DEVICE_META_KEY)
    ordered: dict[str, object] = {key: value for key, value in body.items() if key not in trailing}
    ordered.update({key: body[key] for key in trailing if key in body})
    return ordered


# The `deviceMeta` key that holds the device's own ID in its MDM, by vendor. Slot 2 of #189's block for Jamf; Addigy's
# (Kyle, 2026-12-24) is the thirteenth and last, and an event carries one of the two, never both.
DEVICE_ID_KEYS: dict[str, str] = {"jamf": "jamfProID", "addigy": "addigyAgentID"}


def device_id_of(meta: Mapping[str, object]) -> object | None:
    """The device's ID in its MDM, whichever key this `deviceMeta` block carries it under."""
    return next((meta[key] for key in DEVICE_ID_KEYS.values() if meta.get(key)), None)


def object_id_keys(vendor: str, object_id: str) -> dict[str, object]:
    """`deviceMeta`'s ID for an object that is not a device: a group or an attribute definition. Jamf's have always been
    `jamfProID`. Addigy's ruled key names an agent, which a policy is not, so an Addigy object is named by `subjectKind`
    and `subjectLabel` and carries no ID until one is ruled (docs/addigy-preview.md)."""
    return {DEVICE_ID_KEYS["jamf"]: object_id} if vendor == "jamf" else {}


def sourcetype(wrapper: str, *, vendor: str = "jamf", platform: str = "mac", leaf: str | None = None) -> str:
    """`loon:<vendor>:<platform>:<entity>`, with an optional trailing compound leaf.

    Ruling 5 (#188): the leaf equals the body's wrapper key, so `sourcetype=loon:jamf:mac:app`
    implies `app.*` and there is one vocabulary rather than two. Ruling 2: the trailing
    compound survives — `loon:jamf:mac:app:vuln` — so `*:vuln` still pulls every
    vulnerability across every subject and every vendor.
    """
    parts = [PRODUCER, vendor, platform, wrapper]
    if leaf is not None:
        parts.append(leaf)
    return ":".join(parts)


def registry_rows(*, vendor: str = "jamf", platform: str = "mac") -> list[tuple[str, str, str, str]]:
    """The registry, generated from the read aperture: one row per collected section.

    `(section, jamf response key, wrapper key, sourcetype)`, ordered as the platform's
    section table is — which is the order the contract itself declares them, not
    alphabetical, so the doc reads in the same order as the code. The table is the
    platform's own (`registry_for`): a platform with none raises here rather than
    minting the computer sections under its name (#235).
    """
    sections, wrappers = registry_for(platform)
    rows: list[tuple[str, str, str, str]] = []
    for name, spec in sections.items():
        wrapper = wrappers[name]
        rows.append((name, spec.response_key, wrapper, sourcetype(wrapper, vendor=vendor, platform=platform)))
    return rows


def enrichment_rows(*, vendor: str = "jamf", platform: str = "mac") -> list[tuple[str, str, str]]:
    """`(carrier wrapper, enrichment wrapper, sourcetype)` for every enrichment section
    whose carrier the platform's registry has — an enrichment rides an object's own
    sub-event, so a platform with no such object carries none of it."""
    _sections, wrappers = registry_for(platform)
    carried = set(wrappers.values())
    rows: list[tuple[str, str, str]] = []
    for carrier, leaves in ENRICHMENTS.items():
        if carrier not in carried:
            continue
        for leaf in leaves:
            rows.append((carrier, leaf, sourcetype(carrier, vendor=vendor, platform=platform, leaf=leaf)))
    return rows


def change_rows(*, vendor: str = "jamf", platform: str = "mac") -> list[tuple[str, str, str]]:
    """`(subject, wrapper key, sourcetype)` for every entity a `device.change` can name.

    Sections first, in the contract's order, then the subjects that are not sections.
    Sixteen strings — which is sixteen `props.conf` stanzas in a customer's Splunk, because
    a sourcetype stanza takes no wildcards. That count is the argument for a LoonInspect TA,
    recorded on #243 and not built here.
    """
    sections, wrappers = registry_for(platform)
    rows: list[tuple[str, str, str]] = []
    for name in sections:
        wrapper = wrappers[name]
        rows.append((name, wrapper, sourcetype(wrapper, vendor=vendor, platform=platform, leaf=CHANGE_LEAF)))
    for subject, wrapper in SUBJECT_WRAPPERS.items():
        rows.append((subject, wrapper, sourcetype(wrapper, vendor=vendor, platform=platform, leaf=CHANGE_LEAF)))
    return rows


def change_sourcetype(
    event: str | None,
    *,
    subject_kind: str | None,
    section: str | None,
    vendor: str = "jamf",
    platform: str = "mac",
) -> str | None:
    """The `:change` string one emitted event carries — or None if it carries none.

    One of the three places a delivered event's sourcetype is decided, all in this module
    (#222: "`sourcetype` comes from `app.core.wire_vocabulary` and nowhere else") — the
    other two are `registry_rows()` for the fan-out sub-events and `ASSERTION_SOURCETYPE`
    for the run family. Its caller is `app.core.outbox`, for the `splunk_hec` destination
    type only; every other destination gets the canonical event with no sourcetype at all.

    **The subject decides first, the section second.** A `computer_group`'s only section
    is `definition`, which `SECTION_WRAPPERS` has no answer for, and #243 ruled the entity
    segment names the *subject* there — `loon:jamf:mac:computerGroup:change`, never the
    section's own name. A computer subject is not in `SUBJECT_WRAPPERS`, so it falls
    through to its section and gets the fourteen section strings.

    **None rather than a raise, deliberately.** This runs inside the delivery path, where
    an exception is retried ten times and then dead-lettered — so an event whose section
    has no wrapper (a shape from a future aperture arriving on an older worker, a payload
    replayed from the retention window) must cost one unstamped event, not a delivery that
    fails for ever. Unstamped means the HEC input's own sourcetype applies, which is
    exactly where every event was before this stamp existed.

    `vendor` and `platform` are the v0 constants, and both are arguments rather than
    literals so the day a second value exists is an argument change and not a rewrite. The
    platform is `mac` while v0 is computers-only; when a second value exists it is derived
    from the device's own OS at enqueue and reaches this function on the payload, the same
    way `subjectKind` and `section` do — the same source the per-device snapshot reads, so
    the two families cannot disagree about a device's platform (#243's rider on ruling 1,
    `docs/mobile-devices.md` §2).
    """
    if event != CHANGE_EVENT_TYPE:
        return None
    # The platform's own wrapper table, and None — unstamped, per the paragraph above —
    # for a platform that has none yet, rather than the raise `registry_rows` gives a
    # caller outside the delivery path (#235).
    subject = PLATFORM_SUBJECTS.get(platform)
    section_wrappers = WRAPPER_REGISTRIES.get(subject or "", {})
    wrapper = SUBJECT_WRAPPERS.get(subject_kind or "") or section_wrappers.get(section or "")
    if wrapper is None:
        return None
    return sourcetype(wrapper, vendor=vendor, platform=platform, leaf=CHANGE_LEAF)


# The additive-only policy, in testable clauses. Clause one is verbatim from #188's
# acceptance list and is what licenses shipping `patch{}` and `vuln{}` after v0 at all:
# without it in writing, adding a key later is a breaking change by default.
ADDITIVE_ONLY_CLAUSES: tuple[str, ...] = (
    "New keys may appear; consumers must ignore unknown keys.",
    "A key's name, type and meaning never change once shipped. A different meaning is a different key.",
    "A key that ships is never removed. A key that stops being computed ships its "
    "null-equivalent, or is absent under the null-dropping rule that already governs "
    "deviceMeta.",
    "Absence of a key means the event predates it, never that its value is 'none'. A "
    "vocabulary needing to say 'never' says so with a sentinel, which is why "
    "daysOldestPublished uses -1.",
    "A sourcetype string, once minted, is permanent. New shapes get new sourcetypes; existing ones are not repurposed.",
    "schemaVersion rides the deviceMeta block and never the sourcetype. A version in the "
    "sourcetype breaks every dashboard on every bump, so it never gets bumped, so it is "
    "a lie.",
)
