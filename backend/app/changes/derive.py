"""Turn a span boundary into change-log rows and events, under the tenant's policy.

Called right after the ledger reports `changed` for a subject. Loads, for each section
that moved, the contents of the last earlier read of that section (by digest — they are
content-addressed and still there), diffs them against the new observation, applies the
policy, writes `device_changes` rows, and enqueues one `device.change` outbox event per
row in the same transaction.

**The last read of each section, not the last span.** A narrower read — a Webhook
collection set to applications only, an hourly sweep of two sections — opens a span that
holds only the sections it read. The next full sweep's previous span therefore has no
security, local accounts or OS to compare with, and diffing against it alone took every
one of them as a first read: SIP turned off between two full sweeps wrote no row and no
event. So each section is diffed against the most recent earlier span that read it
(`_last_reads`), found in one walk back along the span chain per device, and only for a
boundary whose previous span lacks a section. A difference of EA quarantine between two
reads is the same narrowing at one EA's grain: what one read's quarantine hid counts as
unread for that comparison (`_hidden_by_quarantine`), not as removed and then added.

Two derived judgements live here because they need more than one section:

* **System-app collapse.** When the OS version (or build) changed in the same boundary,
  the version bumps of applications under /System are folded into the OS change as a
  count rather than logged one by one — unless the policy says otherwise.
* **Three-cause membership.** A group joined or left carries `criteriaChanged`: whether the
  group's own definition span moved since this device was last observed. Jamf cannot say; the
  ledger keeps both histories. The third cause is the object: an open `subject_departures` row
  (#181) means the group was deleted, and no device drifted anywhere.
* **The deletion echo (#182).** Deleting one smart group produces one removal row per member —
  forty thousand on a forty-thousand-device fleet. They are one event's detail, not N peers, so
  they collapse like system apps into the OS update: graded `low`, which the default preset does
  not record, and one run-log line per departed object says so. A deleted EA definition likewise.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from collections.abc import AsyncIterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import Text, and_, cast, false, func, literal_column, or_, select, true
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, array
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.changes.diff import Entry, EntryChange, FieldChange, diff_entries, diff_scalar
from app.changes.person_token import person_token
from app.changes.policy import (
    CHANGE_POLICY_VERSION,
    ENTRY_RULES_BY_KIND,
    LOW,
    EffectivePolicy,
    Overrides,
    is_system_app,
)
from app.core.context import get_request_id
from app.core.database import bound_tenant_id
from app.core.outbox import enqueue_events
from app.core.runs import event_time, get_run, pull_event_id, run_meta
from app.core.wire import ENVELOPE, envelope, instance_label
from app.core.wire_vocabulary import CHANGE_EVENT_TYPE
from app.mdm.jamf.client import COMPUTER_PLATFORM
from app.mdm.jamf.contract import (
    DEFINITION_SCRIPT_DIGEST,
    SECTIONS,
    SUBJECT_COMPUTER,
    SUBJECT_COMPUTER_GROUP,
    SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
    Observation,
    SectionContent,
    canonical_json,
    has_group_id,
)
from app.models.schema import (
    ChangePolicy,
    DeviceChange,
    MdmConnection,
    ObservationAperture,
    ObservationEntry,
    ObservationSection,
    ObservationSpan,
    SubjectDeparture,
)
from app.observations.ledger import RecordResult
from app.schemas.payload import WIRE_SCHEMA_VERSION

logger = logging.getLogger(__name__)

# The family's single subscribable type, taken from the vocabulary rather than spelled
# again here: `app.core.outbox._build_body` stamps the `:change` sourcetype on exactly this
# type, and a second literal is how a producer and its stamp drift apart.
EVENT_TYPE = CHANGE_EVENT_TYPE
_OS_VERSION_FIELDS = ("version", "build", "supplementalBuildVersion", "rapidSecurityResponse")
# The one section the `deviceMeta` block reads a value out of: `managed` lives in
# GENERAL's canonical body, where the current-state normalizer also reads it. The block's
# other device-half keys come off the observation itself (`_change_device_meta`).
_GENERAL_SECTION = "general"
# The Jamf ID space a subject's id lives in, for `eventID`'s name (#234). A computer's is
# the platform the computer client stamps on the row; a mobile subject maps to its own
# the day one exists, and an unknown subject kind derives no eventID at all rather than a
# colliding one.
_ID_SPACES: dict[str, str] = {SUBJECT_COMPUTER: COMPUTER_PLATFORM}

# The Mac's own dimensions, stamped on every change row of one boundary so the feed can be
# filtered by them without a join and without today's values (#447, ruling H1). The wire's
# `deviceMeta` block (`_change_device_meta`) is the same move made for the same reason — write
# the device onto the event, so a search needs no join — and the two carry different halves of
# it: that block is correlation (jobID, eventID, shortDate, and the identity keys #308 left it
# as the only home for), this stamp is attributes. Neither reads the `Device` row: in
# `ingest_computer` the derivation runs before `process_sync` updates it (#243), and a row that
# says "MacBook Air" must mean what the Mac was when the change was observed.
#
# Seventeen keys of eighteen, the last held open as #189 held its thirteenth, so the next one
# costs no migration. Spelled in this product's camelCase, not Jamf's section paths.
DEVICE_META_KEYS: tuple[str, ...] = (
    "model",
    "modelIdentifier",
    "appleSilicon",
    "osVersion",
    "osBuild",
    "fileVault",
    "siteId",
    "buildingId",
    "departmentId",
    "managed",
    "supervised",
    "enrolledAt",
    "username",
    "realName",
    "email",
    "position",
    # Derived, not read: the person as a keyed token, this being the dimension whose filter
    # value travels in a URL (#446). The three names above stay on the row and the feed still
    # matches them; a shared link carries only this.
    "userToken",
)
DEVICE_META_MAX_KEYS = 18
# (stamp key, contract section, path in that section's canonical body). The paths are the
# policy's own field names (app.changes.policy), so a section whose spelling moves fails the
# test that reads both rather than stamping nulls for ever.
_DEVICE_META_SOURCES: tuple[tuple[str, str, str], ...] = (
    ("model", "hardware", "model"),
    ("modelIdentifier", "hardware", "modelIdentifier"),
    ("appleSilicon", "hardware", "appleSilicon"),
    ("osVersion", "operating_system", "version"),
    ("osBuild", "operating_system", "build"),
    ("fileVault", "operating_system", "fileVault2Status"),
    # Ids, not names: Jamf keeps the names in catalogs of its own and a rename is not a change
    # to any Mac (docs/jamf-observations.md §2.2). `jamf_org_units` turns them into names when
    # a page or a filter needs one.
    ("siteId", "general", "site.id"),
    ("buildingId", "user_and_location", "buildingId"),
    ("departmentId", "user_and_location", "departmentId"),
    ("managed", "general", "remoteManagement.managed"),
    ("supervised", "general", "supervised"),
    ("enrolledAt", "general", "lastEnrolledDate"),
    # The assigned person, in for now (Kyle 2026-09-15): what the chip and a typed `user=` filter
    # read. A shared link carries `userToken` (#446), stamped below, never one of these.
    ("username", "user_and_location", "username"),
    ("realName", "user_and_location", "realname"),
    ("email", "user_and_location", "email"),
    ("position", "user_and_location", "position"),
)


# Entry kinds that echo a fleet-level object -> (its subject kind, the identity field holding
# its id, the operator's word for it).
_ECHOED_OBJECTS: dict[str, tuple[str, str, str]] = {
    "group_membership": (SUBJECT_COMPUTER_GROUP, "groupId", "smart group"),
    "extension_attribute": (SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, "definitionId", "extension attribute"),
}


@dataclass(slots=True)
class CollapsedDeparture:
    """One departed object and the per-device rows its deletion produced in this sweep."""

    object_kind: str  # the operator's word: "smart group", "extension attribute"
    object_id: str
    label: str | None
    departed_at: datetime
    rows: int = 0
    recorded: bool = False  # were the collapsed rows kept, or is level low off here?


# A context variable for the reason the run is (`app.core.runs`): the derivation runs six frames below the sweep, once per
# device, and "this deletion cost N rows across the fleet" exists only across the loop. A webhook opens one around its device.
_collapsed: ContextVar[dict[tuple[str, str], CollapsedDeparture] | None] = ContextVar("collapsed_departures", default=None)


@contextlib.asynccontextmanager
async def collecting_departures() -> AsyncIterator[dict[tuple[str, str], CollapsedDeparture]]:
    """Collect one run's echo. Async so a caller opens it beside its HTTP client."""
    tally: dict[tuple[str, str], CollapsedDeparture] = {}
    token = _collapsed.set(tally)
    try:
        yield tally
    finally:
        _collapsed.reset(token)


def _echoed(change: EntryChange) -> tuple[str, str, str] | None:
    """(subject kind, object id, the operator's word) for a change that echoes a fleet-level
    object; None for the rest. Only a removal echoes: a group that is gone adds nobody."""
    echoed = _ECHOED_OBJECTS.get(change.kind)
    if echoed is None or change.change != "removed":
        return None
    subject_kind, identity_field, object_kind = echoed
    if change.kind == "group_membership" and (change.old or {}).get("smartGroup") is False:
        object_kind = "static group"
    object_id = change.identity.get(identity_field)
    return None if object_id is None else (subject_kind, str(object_id), object_kind)


async def _departed_objects(
    db: AsyncSession, connection: MdmConnection, changes: list[EntryChange]
) -> dict[tuple[str, str], datetime]:
    """When each object this boundary lost departed, for the ones that did.

    One indexed read, only for a boundary that lost a group or an EA value, in place of the
    `_membership_cause` read those same removals used to cost. The census that explains them has
    committed already: the catalog pass runs before the device loop (#136)."""
    wanted: dict[str, set[str]] = {}
    for change in changes:
        echoed = _echoed(change)
        if echoed is not None:
            wanted.setdefault(echoed[0], set()).add(echoed[1])
    found: dict[tuple[str, str], datetime] = {}
    for subject_kind, ids in wanted.items():
        query = select(SubjectDeparture).where(
            SubjectDeparture.mdm_connection_id == connection.id,
            SubjectDeparture.subject_kind == subject_kind,
            SubjectDeparture.subject_id.in_(sorted(ids)),
            SubjectDeparture.returned_at.is_(None),
        )
        for row in (await db.execute(query)).scalars():
            found[(subject_kind, row.subject_id)] = row.departed_at
    return found


def _note_collapsed(object_kind: str, object_id: str, label: str | None, departed_at: datetime, recorded: bool) -> None:
    tally = _collapsed.get()
    if tally is None:
        return
    entry = tally.setdefault((object_kind, object_id), CollapsedDeparture(object_kind, object_id, label, departed_at))
    entry.rows += 1
    entry.recorded = recorded  # one policy for the whole run, so the last writer agrees with the first


async def merge_policy_settings(db: AsyncSession, settings: dict, **metadata) -> ChangePolicy:
    """Merge top-level settings atomically so separate admin controls cannot undo one another."""
    from sqlalchemy.dialects.postgresql import insert

    write = insert(ChangePolicy).values(version=CHANGE_POLICY_VERSION, overrides=settings, **metadata)
    updates = {
        "updated_at": func.now(),
        "version": CHANGE_POLICY_VERSION,
        **metadata,
        "overrides": ChangePolicy.overrides.op("||")(write.excluded.overrides),
    }
    return (
        await db.scalars(
            write.on_conflict_do_update(index_elements=[ChangePolicy.tenant_id], set_=updates).returning(ChangePolicy),
            execution_options={"populate_existing": True},
        )
    ).one()


async def load_policy(db: AsyncSession) -> EffectivePolicy:
    row = (await db.execute(select(ChangePolicy))).scalars().first()
    return EffectivePolicy(Overrides.from_document(row.overrides if row else None))


async def _load_section(db: AsyncSession, digest: str | None) -> tuple[dict | None, list[Entry]]:
    """The content behind a stored section digest: a scalar body, or the entries."""
    if not digest:
        return None, []
    row = (await db.execute(select(ObservationSection).where(ObservationSection.digest == digest))).scalars().first()
    if row is None:
        return None, []
    if row.entry_digests is None:
        return row.body or {}, []
    digests = list(row.entry_digests)
    if not digests:
        return None, []
    entries = (await db.execute(select(ObservationEntry).where(ObservationEntry.digest.in_(digests)))).scalars().all()
    return None, [Entry(digest=e.digest, body=e.body, label=e.label) for e in entries]


# How many spans back `_last_reads` looks for a section's last read before calling it a first
# read. A narrower reader opens a span only when what it read moved, or when it follows a wider
# read (the aperture is in the head): a daily full sweep beside recon webhooks puts one to a
# handful of narrow spans between two full reads, so 64 is weeks of them. The bound is what
# keeps a section no read ever held — one a collection has just been widened to — from walking
# every span the Mac has: it stops here, at a cost of 64 steps of a key lookup each (and one into
# the step's aperture), once per Mac.
LAST_READ_DEPTH = 64

_EXTENSION_ATTRIBUTES = "extension_attributes"


@dataclass(slots=True)
class _LastReads:
    """What each moved section of one boundary is diffed against (`_last_reads`).

    `sections` maps a section to its last earlier read; a section it does not name has none,
    and its read is a baseline. `hidden` and `admitted` refine `extension_attributes` one EA at
    a time, because an EA quarantine is a narrower read at that grain: `admitted` maps an EA the
    section's last read hid by quarantine, and this read admits, to the last earlier read that
    admitted it, which is what its old value is read from; `hidden` is every EA left out of
    the comparison on both sides — the ones this read hides, and the ones no earlier read
    admitted (a first read of that EA, a baseline).
    """

    sections: dict[str, ObservationSpan]
    hidden: frozenset[str] = frozenset()
    admitted: dict[str, ObservationSpan] = field(default_factory=dict)


async def _last_reads(
    db: AsyncSession, result: RecordResult, previous: ObservationSpan, names: list[str], aperture_digest: str | None
) -> _LastReads:
    """The span each section is diffed against: the most recent earlier span that read it.

    The previous span for every section it holds, which is every section on a connection
    whose collections all read the same ones — and then this costs nothing, `previous`
    being the span the ledger just closed and the session already holds. A section it does
    not hold (a narrower read opened it) is looked for further back by `_walk`, in ONE
    statement per device whatever the number of sections. A sweep after an applications-only
    webhook reads one span, the sweep before the webhook.

    An extension attribute is the same rule at its own grain. The quarantine reaches the
    ledger twice: `canonicalize_computer` drops those EAs from the section, and
    `build_aperture` lists them in the aperture every span is stamped with. Diffed across two
    apertures that disagree, an EA one of them hid read as removed, then added — a Webhook
    collection quarantining Battery Cycle Count beside a sweep that does not wrote both on
    every Mac, every round, though nothing moved. So an EA this read hides is left out on both
    sides, and an EA the section's last read hid but this read admits is diffed against the
    last read that admitted it, found by the same walk: a change made while a webhook between
    every pair of sweeps hides it is still logged, once, by the sweep. When the two apertures
    agree none of this runs and nothing is read.

    `aperture_digest` is this read's, which `ingest_computer` has in hand. Without it the
    span the ledger just opened is read back for it: the session holds that span only
    weakly, and once `record_observation` returns nothing else does, so it costs a SELECT.
    """
    held = previous.section_digests or {}
    reads = _LastReads({name: previous for name in names if name in held})
    missing = [name for name in names if name not in held]
    hidden: frozenset[str] = frozenset()
    rescue: frozenset[str] = frozenset()

    async def quarantines(base: ObservationSpan) -> tuple[frozenset[str], frozenset[str]]:
        """(what this read hid, what `base`'s read hid); both empty when the apertures agree."""
        nonlocal aperture_digest
        if aperture_digest is None:
            current = await db.get(ObservationSpan, result.span_id)
            aperture_digest = current.aperture_digest if current is not None else None
        if aperture_digest is None or aperture_digest == base.aperture_digest:
            return frozenset(), frozenset()
        known = await _quarantines(db, (aperture_digest, base.aperture_digest))
        return known[aperture_digest], known[base.aperture_digest]

    if _EXTENSION_ATTRIBUTES in names and _EXTENSION_ATTRIBUTES in held:
        hidden, then = await quarantines(previous)
        rescue = then - hidden
    if (missing or rescue) and previous.previous_id is not None:
        for span, quarantined in await _walk(db, previous.previous_id, missing, rescue):
            digests = span.section_digests or {}
            for name in missing:
                if name not in reads.sections and name in digests:
                    reads.sections[name] = span
            if _EXTENSION_ATTRIBUTES in digests:
                for definition in rescue - quarantined - reads.admitted.keys():
                    reads.admitted[definition] = span
    base = reads.sections.get(_EXTENSION_ATTRIBUTES)
    if base is not None and base is not previous:
        # The section's last read came off the walk, so what it hid is known only now: one more
        # walk, from there, for the EAs it hid. Only when a read that skipped the section sits
        # between two that read it under different quarantines.
        hidden, then = await quarantines(base)
        rescue = then - hidden
        if rescue and base.previous_id is not None:
            for span, quarantined in await _walk(db, base.previous_id, [], rescue):
                if _EXTENSION_ATTRIBUTES in (span.section_digests or {}):
                    for definition in rescue - quarantined - reads.admitted.keys():
                        reads.admitted[definition] = span
    reads.hidden = hidden | (rescue - reads.admitted.keys())
    return reads


async def _walk(
    db: AsyncSession, start: uuid.UUID, sections: list[str], admitting: frozenset[str]
) -> list[tuple[ObservationSpan, frozenset[str]]]:
    """Spans back along `previous_id` from `start`, newest first, each with the EAs its read
    quarantined: one statement, one primary-key step at a time.

    It steps on while some section in `sections` is unseen, or while no span yet has read
    `extension_attributes` under a quarantine that admits every EA in `admitting`, and stops
    at the chain's start or at `LAST_READ_DEPTH`. Each step carries the whole span and its
    aperture's quarantine, so the answer is read off the walk itself: joined back to the table
    by id, the planner chose a hash join over a scan of every span the tenant has (measured),
    where each step here is a primary-key lookup whatever it estimates."""
    spans, older = ObservationSpan.__table__, ObservationSpan.__table__.alias("older")
    apertures = ObservationAperture.__table__
    first_aperture, step_aperture = apertures.alias("first_aperture"), apertures.alias("step_aperture")

    def quarantine(aperture):
        return func.coalesce(aperture.c.document["quarantinedExtensionAttributes"], literal_column("'[]'::jsonb", JSONB))

    def admits(span, aperture):
        if not admitting:
            return true()
        reads_them = span.c.section_digests.has_key(_EXTENSION_ATTRIBUTES)
        return and_(reads_them, ~quarantine(aperture).has_any(cast(array(sorted(admitting)), ARRAY(Text))))

    def stamped(span, aperture):
        return and_(aperture.c.digest == span.c.aperture_digest, aperture.c.tenant_id == span.c.tenant_id)

    # `seen` is every section the walk has passed and `found` whether a span it passed admits
    # them all: the next step is taken only while one of the two is still wanting.
    walk = (
        select(
            *spans.c,
            spans.c.section_digests.label("seen"),
            admits(spans, first_aperture).label("found"),
            quarantine(first_aperture).label("quarantined"),
            literal_column("1").label("depth"),
        )
        .select_from(spans.outerjoin(first_aperture, stamped(spans, first_aperture)))
        .where(spans.c.id == start)
        .cte("last_reads", recursive=True)
    )
    wanting = []
    if sections:
        wanting.append(~walk.c.seen.has_all(cast(array(sections), ARRAY(Text))))
    if admitting:
        wanting.append(~walk.c.found)
    walk = walk.union_all(
        select(
            *older.c,
            walk.c.seen.op("||")(older.c.section_digests),
            or_(walk.c.found, admits(older, step_aperture)),
            quarantine(step_aperture),
            walk.c.depth + 1,
        )
        .select_from(older.join(walk, older.c.id == walk.c.previous_id).outerjoin(step_aperture, stamped(older, step_aperture)))
        .where(walk.c.depth < LAST_READ_DEPTH, or_(*wanting) if wanting else false())
    )
    read = aliased(ObservationSpan, walk, adapt_on_names=True)
    rows = await db.execute(select(read, walk.c.quarantined).order_by(walk.c.depth))
    return [(span, frozenset(str(item) for item in quarantined or ())) for span, quarantined in rows]


# Aperture digest -> the extension attributes that read's quarantine left out. An aperture is
# content-addressed (its digest is the hash of the document it names), so an entry can never be
# stale and is the same answer for every tenant that holds the digest. Held because a quarantine
# that differs between the Webhook collection and the sweep differs on every Mac of every read:
# the two or three apertures a fleet's reads use are read once, not once per device.
_QUARANTINED: dict[str, frozenset[str]] = {}
_QUARANTINED_MAX = 256


async def _quarantines(db: AsyncSession, digests: tuple[str, ...]) -> dict[str, frozenset[str]]:
    """The EAs each aperture quarantined, read once per process per aperture. An aperture the
    session cannot see is taken as quarantining nothing, and asked for again next time."""
    unknown = sorted(set(digests) - _QUARANTINED.keys())
    if unknown:
        listed = ObservationAperture.document["quarantinedExtensionAttributes"]
        rows = (await db.execute(select(ObservationAperture.digest, listed).where(ObservationAperture.digest.in_(unknown)))).all()
        if len(_QUARANTINED) + len(rows) > _QUARANTINED_MAX:
            _QUARANTINED.clear()
        for digest, ids in rows:
            _QUARANTINED[digest] = frozenset(str(item) for item in ids or ())
    return {digest: _QUARANTINED.get(digest, frozenset()) for digest in digests}


def _unhidden(entries: list[Entry], hidden: frozenset[str]) -> list[Entry]:
    return [entry for entry in entries if str(entry.body.get("definitionId")) not in hidden] if hidden else entries


async def _admitted_entries(db: AsyncSession, admitted: Mapping[str, ObservationSpan], content: SectionContent) -> list[Entry]:
    """The old side of each EA the section's last read hid: its entry in the last read that
    admitted it, or nothing, when that read admitted it and the Mac did not report it. Read
    from this observation where that read's section is this one's, so an EA that did not move
    costs nothing; otherwise one section load per read, which is almost always one."""
    entries: list[Entry] = []
    by_read: dict[str, set[str]] = {}
    for definition, span in admitted.items():
        by_read.setdefault(span.section_digests[_EXTENSION_ATTRIBUTES], set()).add(definition)
    for digest, definitions in by_read.items():
        found = _entries_of(content) if digest == content.digest else (await _load_section(db, digest))[1]
        entries.extend(entry for entry in found if str(entry.body.get("definitionId")) in definitions)
    return entries


def _entries_of(content: SectionContent) -> list[Entry]:
    return [Entry(digest=e.digest, body=e.body, label=e.label) for e in content.entries]


def _membership_entries(entries: list[Entry]) -> tuple[list[Entry], set[str]]:
    """One logical membership per Jamf ID for change derivation. Stored v0 entries retain their original types."""
    groups: dict[str, list[Entry]] = {}
    for entry in entries:
        if has_group_id(entry.body):
            groups.setdefault(str(entry.body["groupId"]), []).append(entry)
    normalized, conflicting = [], set()
    for gid, copies in groups.items():
        body = {"groupId": gid}
        flags = {canonical_json(e.body["smartGroup"]): e.body["smartGroup"] for e in copies if "smartGroup" in e.body}
        if len(flags) == 1:
            body["smartGroup"] = next(iter(flags.values()))
        elif flags:
            conflicting.add(gid)  # The ID was seen, but these copies disagree about its smart flag.
        label = min((e.label for e in copies if e.label), default=None)
        # diff_entries uses this key only to compare the two in-memory sets.
        normalized.append(Entry(canonical_json(body), body, label))
    return normalized, conflicting


def _at(body: object, path: str) -> object:
    """A dotted path through a section's canonical body, as the policy names its fields
    (`remoteManagement.managed`, `site.id`)."""
    value = body
    for step in path.split("."):
        if not isinstance(value, Mapping):
            return None
        value = value.get(step)
    return value


def device_dimensions(observation: Observation, *, tenant_id: uuid.UUID | None = None) -> dict[str, object] | None:
    """`DEVICE_META_KEYS` read out of this observation, for `device_changes.device_meta`.

    Null and empty values are dropped rather than stored, the rule the wire's block already
    lives under: Jamf sends "" for an unassigned user, and a stored "" would match a filter
    for the empty string and count as a value on a page. A section outside this aperture is
    absence of observation, not absence of the fact (#98), so its keys drop together — which
    is also why a webhook's narrow read stamps what it saw and nothing more.

    None for a subject that is not a device: a smart group has no model and no department, and
    an invented one is worse than an absent one.

    `userToken` is read out of no section: the person, keyed to `tenant_id` — the tenant whose
    session is writing the row — so the dimension whose filter value ends up in a shared URL
    travels as a token and not a name (#446). It drops with the person, and with no tenant.
    """
    if observation.subject_kind != SUBJECT_COMPUTER:
        return None
    stamp: dict[str, object] = {}
    for key, section, path in _DEVICE_META_SOURCES:
        content = observation.sections.get(section)
        if content is None:
            continue
        value = _at(content.body, path)
        if value is None or value == "":
            continue
        stamp[key] = value
    token = person_token(stamp, tenant_id=tenant_id)
    if token:
        stamp["userToken"] = token
    return stamp or None


async def derive_and_record(
    db: AsyncSession,
    *,
    connection: MdmConnection,
    observation: Observation,
    result: RecordResult,
    trigger: str,
    collected_at: datetime | None = None,
    definition_script_only: bool = False,
    aperture_digest: str | None = None,
) -> list[DeviceChange]:
    """Diff each moved section against its last earlier read and record what the policy keeps.
    Returns the rows written (not yet committed — the caller owns the transaction).

    `aperture_digest` is the aperture this observation was recorded under, passed by a
    caller that has it so the quarantine check (`_last_reads`) costs nothing."""
    if result.outcome != "changed" or result.previous_span_id is None or not result.changed_sections:
        return []

    previous = await db.get(ObservationSpan, result.previous_span_id)
    if previous is None:
        return []
    compared = [name for name in result.changed_sections if name in observation.sections]
    # The span each section is diffed against, and the one every row of that section names as
    # `previous_span_id`: what the change is walked back to, and the window it happened in.
    reads = await _last_reads(db, result, previous, compared, aperture_digest)
    bases = reads.sections
    policy = await load_policy(db)
    collected_at = collected_at or datetime.now(UTC)
    observed_at = observation.observed_at or collected_at

    field_changes: list[FieldChange] = []
    entry_changes: list[EntryChange] = []
    for name in compared:
        content = observation.sections[name]
        base = bases.get(name)
        if base is None:
            # No earlier span read this section (or none within LAST_READ_DEPTH) — an absent
            # digest is absence of observation, not an empty section (read-and-empty still
            # digests). Diffing against nothing would mint the whole section as "added" on
            # the first sweep after a narrower scope (#93); a section's first read is a
            # baseline, exactly as a device's first span is.
            continue
        base_digest = base.section_digests[name]
        rescued = reads.admitted if name == _EXTENSION_ATTRIBUTES else {}
        if base_digest == content.digest and not rescued:
            continue  # the ledger counted it as moved against a span that did not read it
        old_body, old_entries = await _load_section(db, base_digest)
        if content.is_list:
            spec = SECTIONS.get(name)
            kind = spec.entry_kind if spec and spec.entry_kind else name
            rule = ENTRY_RULES_BY_KIND.get(kind)
            identity = rule.identity if rule else ("name",)
            new_entries = _entries_of(content)
            if name == _EXTENSION_ATTRIBUTES:
                old_entries = _unhidden(old_entries, reads.hidden) + await _admitted_entries(db, rescued, content)
                new_entries = _unhidden(new_entries, reads.hidden)
            if name == "group_memberships":
                old_entries, old_conflicts = _membership_entries(old_entries)
                new_entries, new_conflicts = _membership_entries(new_entries)
                conflicts = old_conflicts | new_conflicts
                for change in diff_entries(name, kind, identity, old_entries, new_entries):
                    if change.change == "added" and not base.group_memberships_complete:
                        continue
                    if change.change == "removed" and not observation.group_memberships_complete:
                        continue
                    if change.change == "updated" and change.identity["groupId"] in conflicts:
                        continue
                    entry_changes.append(change)
            else:
                entry_changes.extend(diff_entries(name, kind, identity, old_entries, new_entries))
        else:
            if observation.subject_kind == "script" and DEFINITION_SCRIPT_DIGEST not in (old_body or {}):
                # A list-only observation can predate readable detail. The first
                # complete read establishes the source and interpreter baseline.
                continue
            changes = diff_scalar(name, old_body, content.body)
            if definition_script_only:
                changes = [change for change in changes if change.field == DEFINITION_SCRIPT_DIGEST]
            if (
                observation.flat_definition_input
                and name == "definition"
                and not (old_body or {}).get("inputType", {}).get("type")
            ):
                # The previous collector dropped flat input metadata. Baseline only newly
                # recovered leaves. Keep siblings and edits to already observed choices.
                changes = [
                    change
                    for change in changes
                    if change.old is not None or change.field not in {"inputType.type", "inputType.popupChoices"}
                ]
            field_changes.extend(changes)
    kind = observation.subject_kind
    field_changes = [kept for change in field_changes if (kept := _recordable(kind, change)) is not None]

    rows: list[DeviceChange] = []
    # Once per boundary, not once per row: every change here was observed on the same pull of
    # the same Mac, so they carry the same stamp — and re-reading it per row would only invite
    # the copies to disagree, the same argument as the wire block above.
    dimensions = device_dimensions(observation, tenant_id=bound_tenant_id(db))

    def _row(*, read: ObservationSpan | None = None, **kwargs) -> DeviceChange:
        # The read the old value came from: the section's last read, which is the boundary's
        # previous span unless a narrower read sits between — or, for an EA that read hid by
        # quarantine, the last read that admitted it.
        read = read or bases[kwargs["section"]]
        return DeviceChange(
            mdm_connection_id=connection.id,
            subject_kind=observation.subject_kind,
            subject_id=observation.subject_id,
            subject_label=observation.label,
            serial_number=observation.serial_number,
            udid=observation.udid,
            span_id=result.span_id,
            previous_span_id=result.previous_span_id if read is previous else read.id,
            observed_at=observed_at,
            collected_at=collected_at,
            trigger=trigger,
            device_meta=dimensions,
            policy_version=CHANGE_POLICY_VERSION,
            **kwargs,
        )

    os_row: DeviceChange | None = None
    os_changed = any(c.section == "operating_system" and c.field in _OS_VERSION_FIELDS for c in field_changes)
    for change in field_changes:
        if not policy.field_enabled(change.section, change.field):
            continue
        row = _row(
            section=change.section,
            field=change.field,
            change="changed",
            old_value=_wrap(change.old),
            new_value=_wrap(change.new),
            level=policy.field_level(change.section, change.field),
        )
        rows.append(row)
        if change.section == "operating_system" and change.field == "version":
            os_row = row

    collapsed_system_apps = 0
    departed = await _departed_objects(db, connection, entry_changes)
    for change in entry_changes:
        if change.kind == "group_membership" and policy.group_muted(str(change.identity.get("groupId"))):
            continue
        if change.kind == "extension_attribute" and policy.extension_attribute_muted(str(change.identity.get("definitionId"))):
            continue
        if change.change == "updated":
            enabled_fields = [f for f in change.changed_fields if policy.entry_enabled(change.kind, "updated", f)]
            if not enabled_fields:
                continue
            if (
                change.kind == "application"
                and os_changed
                and not policy.system_apps_individually
                and is_system_app(change.new or {})
            ):
                collapsed_system_apps += 1
                continue
            level = policy.entry_level(change.kind, "updated", enabled_fields)
            details: dict = {"changedFields": enabled_fields}
        else:
            if not policy.entry_enabled(change.kind, change.change):
                continue
            level = policy.entry_level(change.kind, change.change)
            details = {}
            echoed = _echoed(change)
            departed_at = departed.get(echoed[:2]) if echoed is not None else None
            if echoed is not None and departed_at is not None:
                # The object was deleted (#182) — the third cause, and the one the other two cannot express: a deleted
                # group's definition span is never closed, so `_membership_cause` would read it as drift, the one thing
                # that did not happen. `criteriaChanged: null` refuses the question, on the membership row only.
                _, object_id, object_kind = echoed
                details = {"objectDeparted": True, "departedAt": departed_at.isoformat()}
                if change.kind == "group_membership":
                    details["criteriaChanged"] = None
                # One click produced this row on every member, so it is that click's detail: graded `low`, which the
                # default preset drops. Tallied either way — what the run-log line reports is what the deletion cost.
                level = LOW
                kept = policy.keeps_level(level)
                _note_collapsed(object_kind, object_id, change.label, departed_at, kept)
                if not kept:
                    continue
            elif change.kind == "group_membership":
                details.update(await _membership_cause(db, connection, change, bases[change.section]))
        admitted = reads.admitted.get(str(change.identity.get("definitionId"))) if change.kind == "extension_attribute" else None
        rows.append(
            _row(
                read=admitted,
                section=change.section,
                entry_kind=change.kind,
                entry_identity=change.identity,
                entry_label=change.label,
                change=change.change,
                old_value=dict(change.old) if change.old is not None else None,
                new_value=dict(change.new) if change.new is not None else None,
                level=level,
                details=details or None,
            )
        )

    if collapsed_system_apps:
        if os_row is not None:
            os_row.details = {**(os_row.details or {}), "systemAppsUpdated": collapsed_system_apps}
        else:
            rows.append(
                _row(
                    section="applications",
                    entry_kind="application",
                    change="updated",
                    level="normal",
                    details={"collapsedSystemApps": collapsed_system_apps},
                )
            )

    for row in rows:
        db.add(row)
    await db.flush()
    # Built once per subject, not once per row: every change derived from one observation
    # describes the same device on the same pull, so the block is the same object for all
    # of them and re-deriving it per row would only invite the copies to disagree.
    device_meta = _change_device_meta(observation)
    # One batched write, not a round trip per row (#568). A Mac that installed 250 apps derived 250
    # events and paid an INSERT and a flush on each, inside that device's own transaction, while the
    # quiet device paid nothing — the cost fell on exactly the devices with the most to say. The
    # batched twin `enqueue_events` (#524, written for the departure pass's mass deletion) sends them
    # as multi-row INSERTs under the same contract, and nothing about the rows moves: same types, same
    # payloads, same order, same transaction, same request id. The list is one subject's kept changes,
    # already in memory as `rows`, so it is a batch a statement can carry rather than an unbounded pass.
    # A sibling vertical derives its changes through this same function, so it inherits the batching.
    await enqueue_events(
        db, EVENT_TYPE, [_event_payload(row, connection, device_meta) for row in rows], request_id=get_request_id()
    )
    if rows:
        logger.info(
            "changes recorded",
            extra={
                "connection_id": connection.id,
                "subject_id": observation.subject_id,
                "count": len(rows),
                "sections": sorted({r.section for r in rows}),
            },
        )
    return rows


async def _membership_cause(db: AsyncSession, connection: MdmConnection, change: EntryChange, previous: ObservationSpan) -> dict:
    """Did the group's criteria move since this device was last observed? If the group's
    current definition span opened after the device's previous span was last observed,
    the criteria changed in between; otherwise the device drifted. `previous` is the last
    span that read the memberships (`_last_reads`). Asked only once the third cause
    is ruled out: a deleted group's span is never closed, so the caller checks for an open
    departure first (#182) — this would read that as drift."""
    if (change.new or change.old or {}).get("smartGroup") is False:
        return {"criteriaChanged": None}
    group_id = str(change.identity.get("groupId"))
    definition = (
        (
            await db.execute(
                select(ObservationSpan).where(
                    ObservationSpan.mdm_connection_id == connection.id,
                    ObservationSpan.subject_kind == "computer_group",
                    ObservationSpan.subject_id == group_id,
                    ObservationSpan.is_current,
                )
            )
        )
        .scalars()
        .first()
    )
    if definition is None:
        return {"criteriaChanged": None}
    moved = definition.previous_id is not None and definition.first_observed_at > previous.last_observed_at
    return {"criteriaChanged": bool(moved), "groupDefinitionSpanId": str(definition.id)}


SCRIPT_FIELD = "script"  # what a script edit is recorded under, in place of the digest's own path


def _recordable(subject_kind: str, change: FieldChange) -> FieldChange | None:
    """What may be recorded of one field change: all of it, except a move of a definition's script
    digest (tracker #960, ruling 9). That is "script changed" with neither digest, so the row has
    none for a list, report, export or event to carry. The leaf is matched under any nesting of
    objects. A first digest, with nothing before it, is a baseline and not an edit (#977): nothing."""
    leaf = change.field.rpartition(".")[2]
    if subject_kind == "blueprint" and leaf == "activationDigest":
        return FieldChange(section=change.section, field="activation", old=None, new=None) if change.old is not None else None
    if subject_kind not in (SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, "script") or leaf != DEFINITION_SCRIPT_DIGEST:
        return change
    if change.old is None:
        return None
    return FieldChange(section=change.section, field=SCRIPT_FIELD, old=None, new=None)


def _wrap(value) -> dict | None:
    """Scalars and lists wrapped so old/new are always JSON objects in the row."""
    if value is None:
        return None
    return {"value": value}


def _change_device_meta(observation: Observation) -> dict[str, object]:
    """#189's `deviceMeta` block for one subject's changes — built from the observation
    and the run, never from the `Device` row.

    #223 filed the absence: a `device.change` carried no block at all, so a change joined
    to its own inventory pass through `jobID` + `jamfProID`, the two-term join #189
    rejected for the inventory family because a two-term join "can be half-used, returning
    a plausible superset with no error". #243 ruled the fix and named the constraint this
    function is written around: `mdm.service._device_meta` reads the `Device` row, and in
    `ingest_computer` the derivation runs BEFORE `process_sync` updates that row — so
    reading it here would ship the *previous* pull's hostname, report date and managed
    flag beside this pull's change, and the two device families would disagree about the
    device on the very pull the fold exists to correlate. The observation is this pull, by
    construction.

    Names are #189's and no others (`tests/test_device_meta.py::RULED_TWELVE`): nothing is
    added, nothing is renamed, and the null-drop rule the block already lives under is what
    covers a value this producer cannot know. A section outside the aperture is absence of
    observation, not absence of the fact (#98's discipline), so `managed`, `hostName` and
    `lastReportDate` — all three from GENERAL — drop together when GENERAL was not read,
    and `serialNumber` drops with HARDWARE.

    A `computer_group` subject keeps the run half and `jamfProID`, and nothing else:

    * **no `eventID`.** It is `uuid5(run, platform ␟ jamfProID)`, and a group has no
      place in `_ID_SPACES` (#234) — deriving one from the same formula would mint a
      correlation key for an object that is not a device. #243's rider.
    * **no `hostName`, no `serialNumber`.** A smart group is not a Mac; its label is a
      group name. The same ruling that keeps `host` off the envelope for this subject
      (`_event_payload` below) keeps the hostname out of the body, for the same reason —
      an absent identity is recoverable, an invented one is not.

    `jamfProID` stays the object's own id on both subjects, which is #212's ruling kept by
    #243: `subjectKind` says which kind of object it belongs to, and the sourcetype
    (`loon:jamf:mac:computerGroup:change`) is what separates the two id spaces at search
    time.
    """
    run = get_run()
    is_computer = observation.subject_kind == SUBJECT_COMPUTER
    general = observation.sections.get(_GENERAL_SECTION)
    remote_management = (general.body or {}).get("remoteManagement") if general is not None else None
    meta: dict[str, object | None] = {
        # The run's half — jobID, trigger, connectionID, shortDate — from the one producer
        # #189's refusals are enforced in, so `comparison` and `collectionID` cannot arrive
        # here by a route the inventory family closed.
        **run_meta(),
        # Derived, not minted: `pull_event_id` is the one formula `mdm.service._device_meta`
        # uses, over the same platform and id, so a change and the inventory event from the
        # same pull name that pull with one value without either side passing it along. The
        # ids agree on both call paths today but not by construction — the inventory side
        # falls back on a falsy id (`computer.id or general.id`) and the ledger side on a
        # null one — so the agreement is pinned in `tests/test_device_meta.py` rather than
        # inherited (PR #255's note to this issue).
        "eventID": (
            pull_event_id(run.id, _ID_SPACES[observation.subject_kind], observation.subject_id)
            if run and observation.subject_kind in _ID_SPACES
            else None
        ),
        "serialNumber": observation.serial_number if is_computer else None,
        "jamfProID": observation.subject_id,
        # The observation's label IS the hostname for a computer: both are Jamf's
        # `general.name`, which is also what the Device row stores and what the envelope
        # ships as `host`.
        "hostName": observation.label if is_computer else None,
        # The device's own report date, which is what `observed_at` was parsed from and
        # what the inventory family reads off the row it writes from the same field. NOT
        # the row's `observed_at`, which falls back to collection time when GENERAL was not
        # read — a fallback is the right answer for `_time` and a lie for a freshness key.
        "lastReportDate": observation.observed_at.isoformat() if observation.observed_at else None,
        "managed": remote_management.get("managed") if isinstance(remote_management, dict) else None,
        "schemaVersion": WIRE_SCHEMA_VERSION,
    }
    return {key: value for key, value in meta.items() if value is not None}


def _event_payload(row: DeviceChange, connection: MdmConnection, device_meta: dict[str, object]) -> dict:
    """One change row as it goes out on the wire.

    camelCase with the token `ID` uppercased (#188), spelled to agree with the
    `deviceMeta` block on `device.inventory.changed` rather than merely to be camelCase.
    Since #223 that block rides here whole, so a change joins the inventory event from
    the same pull on `deviceMeta.eventID` — one key, one path, both device families —
    rather than the two-term join #189 rejected.

    **The device is named once (#308, ruled 2026-09-04).** This payload was built flat,
    before #189 existed; #223 folded `deviceMeta` in and could only *add*, because clause
    3 of the freeze ("a key that ships is never removed") was already in force. The result
    shipped five values twice — `trigger`, `jamfProID`, `connectionID`, `serialNumber`,
    and `subjectLabel` against `deviceMeta.hostName` — under a comment calling the
    duplication deliberate by analogy to #220's `jobID` hoist. The analogy did not hold:
    #220 hoisted `jobID` so ONE bare predicate joins every family, and the hoisted copies
    here did the opposite, because the inventory sub-event carries no top-level identity
    at all (`app.core.hec_fanout`). A customer's bare `serialNumber=` matched changes and
    silently returned nothing from inventory — a plausible subset with no error, the very
    failure #189 refused the two-term join for. The four exact twins are gone; the block
    is where both families agree.

    Removals are licensed only because no customer SPL exists yet. Body keys freeze at the
    public flip, when SPL can first exist (docs/runs.md: "customer SPL written against
    these names makes them permanent"); sourcetype strings froze the day they were minted,
    and none moves here, so clause 5 is untouched.

    Two more keys came off on their own arguments:

    * `comparison` — #189 CUT it (it describes run history, not the row: `delta` on every
      device of every run after the first, so it partitions nothing) and #258 removed it
      from the block. It survived one level up because both refusal guards read the block.
      It rides `run.completed`, joined by `jobID`. `tests/test_device_meta.py` now reads
      this payload's top level too, so it cannot come back at either depth.
    * `jamfUrl` — `app.core.wire`'s opening doctrine: anything that fits the envelope is
      envelope-only, "that is why the instance URL is `source` and not a key". This was
      the only family carrying it, beside an envelope `source` holding the same instance.
      The friendly name for the connection is `connectionName` on the run family (#103,
      #287), a `jobID` join away; `deviceMeta.connectionID` is scope, not readability.

    **Nulls are dropped, one rule for the whole event.** `_change_device_meta` already
    filtered its own; this dict did not, so `field` and `entryLabel` — null on *every*
    event a list-section sourcetype will ever emit — reached the index, and a group
    change shipped five structural nulls beside a block that correctly dropped them.
    Clause 3's own second sentence licenses this: a key that stops being computed "is
    absent under the null-dropping rule that already governs deviceMeta". It also makes
    `field=*` a clean selector for scalar changes instead of a predicate matching
    everything.

    **`subjectLabel` stays, unconditionally** (Kyle, ruling the #308 carve-out). On the
    fourteen section sourcetypes it can only be `deviceMeta.hostName`; on the fifteenth,
    `loon:jamf:mac:computerGroup:change`, it is the ONLY name the event carries — the
    block drops `hostName` for a group, the envelope drops `host`, and a group-definition
    change is a scalar diff, so `entryLabel` is null too. Without it a criteria change
    pages as `jamfProID: "12"` and nothing else. It is the subject-kind-agnostic name
    where `hostName` answers the narrower "this Mac's hostname" — two keys that agree on
    a computer, not a duplicate. Emitting it only when `hostName` is absent was refused:
    that forces `deviceMeta.hostName ?? subjectLabel` on every consumer, the coalesce
    docs/runs.md refuses by name for `jobID`.

    `entryIdentity` stays for the same shape of reason (#308 Q5): it is kind-agnostic, so
    one SPL reads `entryIdentity.name` across `*:change` without knowing that an app's
    identity is name+path+bundleId while an EA's is a definition id. It restates fields
    already in `old`/`new`, and that is the price of not making every consumer carry a
    per-kind identity table.

    The event's `sourcetype` is not set here. It is decided by
    `wire_vocabulary.change_sourcetype` and stamped by `app.core.outbox._build_body` on
    Splunk HEC deliveries only (#243, #223): a sourcetype is not part of the event, it is
    part of the delivery, and every other destination type gets this payload verbatim.
    That is also why `section`, `entryKind` and `subjectKind` stay though the sourcetype
    implies all three — a generic webhook receives this body with no sourcetype at all.

    One spelling was genuinely ambiguous and is ruled here: `udid` unchanged. It is one
    acronym, not a name ending in an `Id` token, and camelCase puts the leading word in
    lower case — `UDID` breaks that and `udID` reads as nonsense. Jamf spells it `udid`
    too. (`jamfUrl` vs `jamfURL` was ruled the same way and is moot now the key is gone.)
    """
    run = get_run()
    payload = {
        # `event`, matching the inventory family and now the run families. One
        # discriminator key is the whole point: `event=device.*` and `event=run.*` from
        # a single SPL predicate, which `event_type` on two of four families made
        # impossible.
        "event": EVENT_TYPE,
        # The run that observed this change. Same jobID as the inventory events from the
        # same pull, which is what lets a search collect everything one sweep produced.
        # This hoist stays: #220 ruled it so one bare `jobID=$id$` joins every family and
        # every sub-event, and the inventory families carry it at the root too — which is
        # exactly what the identity keys removed above did NOT do.
        "jobID": str(run.id) if run else None,
        # #189's block, whole (`_change_device_meta`). With `event` and `jobID` above it,
        # this event carries all three of the keys #220 ruled every sub-event carries —
        # `wire_vocabulary.SUB_EVENT_KEYS` — though a change is not a fan-out sub-event:
        # it was already at sub-event grain, one outbox event per kept change row.
        #
        # It is the one place this event names the device. `serialNumber`, `jamfProID`,
        # `hostName`, `trigger` and `connectionID` are read from here on both device
        # families, so a predicate written once works on both (#308).
        "deviceMeta": device_meta,
        "subjectKind": row.subject_kind,
        # The subject's own name, on every subject kind — see the docstring. Equal to
        # `deviceMeta.hostName` for a computer; the group's name, and the only one, for a
        # `computer_group`.
        "subjectLabel": row.subject_label,
        "udid": row.udid,
        # The device's own report date where GENERAL was read, and collection time where
        # it was not (`observed_at` above). NOT interchangeable with
        # `deviceMeta.lastReportDate`, which has no fallback and is dropped instead —
        # they agree on the happy path and mean different things off it.
        "observedAt": row.observed_at.isoformat(),
        "collectedAt": row.collected_at.isoformat(),
        "section": row.section,
        "field": row.field,
        "entryKind": row.entry_kind,
        "entryIdentity": row.entry_identity,
        "entryLabel": row.entry_label,
        "change": row.change,
        "old": row.old_value,
        "new": row.new_value,
        "level": row.level,
        "details": row.details,
        "spanID": str(row.span_id) if row.span_id else None,
        "previousSpanID": str(row.previous_span_id) if row.previous_span_id else None,
        "policyVersion": row.policy_version,
    }
    # One null rule for the whole event (#308), the rule `_change_device_meta` already
    # applies to its own half. Built before the envelope is attached, so the reserved
    # key is never a candidate — and `deviceMeta` is a dict, never None, so the block
    # survives even when every key in it was dropped.
    payload = {key: value for key, value in payload.items() if value is not None}
    # The envelope, on the same rule the inventory family uses (app.core.wire). Without
    # it every device.change landed at Splunk's *receive* time, so a change the sweep
    # observed at 01:00 sorted beside whatever the outbox happened to drain at 09:00.
    #
    # `event_time` rather than `row.observed_at` directly: that is the one back-dating
    # rule in this codebase (app.core.runs), and running a second rule here would put
    # a device's change and its own inventory event — same pull, same jobID — at two
    # different `_time`s. Under a sweep both are the run window; under a webhook both
    # are Jamf's reportDate, which is exactly what `observed_at` was parsed from.
    #
    # `host` only for a computer. `derive_and_record` also runs for computer_group
    # subjects, whose `subject_label` is a group name — shipping that as `host` would
    # invent Macs named "Devices out of Checkin Compliance" and corrupt every
    # `dc(host)` in the customer's index. An absent hint is recoverable; a wrong one
    # is not. `source` carries the instance for every subject, which is why no
    # `jamfUrl` key rides the body (#308).
    payload[ENVELOPE] = envelope(
        occurred_at=event_time(row.observed_at),
        host=row.subject_label if row.subject_kind == SUBJECT_COMPUTER else None,
        source=instance_label(connection.base_url),
    )
    return payload
