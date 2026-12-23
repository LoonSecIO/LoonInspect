"""The observation ledger — storage for what the contract produced.

`app.mdm.jamf.contract` turns a raw Jamf record into digests and canonical content;
this module writes that into the four ledger tables with span semantics:

  new        first observation of this subject → one span, all content written
  changed    head digest differs from the current span → old span closed, new one
             opened with `previous_id` pointing back; only the sections whose digest
             changed have content written (the rest already exist by construction)
  unchanged  same head, newer device time → the current span's count and
             last_observed_at advance; nothing else is written. Unless the device time is
             more than SPAN_GAP_LIMIT after the span's last one: then the span is closed
             and a new one opens on the same head and digests, `previous_id` pointing
             back, so the silence between them is a hole the evidence report can measure
             rather than a stretch one span papers over. Still `unchanged` to every
             caller — no section content, no change log, no event
  repeat     same head, same device time → we read a record Jamf already served us
             (a sweep after a webhook); no write at all. A computer read with no device
             time — a sweep that did not ask for `general` — is a repeat on the same head
             too: it cannot say the Mac reported again (`observed_clock`)
  stale      older device time than the current span → ignored. This is the monotonic
             guard from docs/ingest-scheduling.md §4.4: a sweep that read a device
             before a webhook wrote it cannot roll the record back afterwards. A
             computer's device time is compared with device time only, never with our
             clock (`is_stale`).

Nothing here commits. The caller owns the transaction — in the sync path the ledger
write and the `devices`/`installed_apps` update for the same device commit together.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.mdm.jamf.contract import CONTRACT_VERSION, compute_head_digest, has_group_id
from app.models.schema import (
    DeviceGroupMembership,
    ObservationAperture,
    ObservationEntry,
    ObservationSection,
    ObservationSpan,
)
from app.observations.contract import (
    SUBJECT_COMPUTER,
    SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION,
    Aperture,
    Observation,
    SectionContent,
)

logger = logging.getLogger(__name__)

Outcome = Literal["new", "changed", "unchanged", "repeat", "stale"]

# asyncpg caps a statement at 32767 bind parameters; entries carry six columns each.
_ENTRY_BATCH = 1000

# Subject kinds whose spans are never loaded whole, because their subjects are streamed a
# page at a time — `current_spans` refuses them. A mobile-device kind (#238) belongs here
# the day it exists; a catalog kind, Jamf's or a second MDM's, does not.
_STREAMED_KINDS = frozenset({SUBJECT_COMPUTER})

# Subject kinds whose source keeps the device's own clock — Jamf's `general.reportDate` for a
# computer — so that a read arriving without it is a read that did not ask, not a subject
# that has none (`observed_clock`). A group or a definition has no device time at all, and
# both of its clocks are ours. A mobile-device kind (#238) belongs here the day it exists.
_DEVICE_TIME_KINDS = frozenset({SUBJECT_COMPUTER})

# The widest silence one span may bridge, in device time. A span keeps its first and last
# read and a count, nothing between, so an identical read after fifty days of silence would
# otherwise extend the span across all fifty and the evidence report would print them as
# witnessed (`app.baseline.intervals` measures holes between spans, never inside one). Past
# this, an unchanged read opens a new span instead, and the hole is on the record.
#
# Two days because Jamf inventory normally reports daily, and a daily report does not land
# on the same minute each day: it waits for a check-in, and for the Mac to be awake. A
# one-day limit would split a healthy Mac on most days and cost a span row per report for no
# information. Two days absorbs that drift while a weekend with the lid shut, a fortnight
# away, or a Mac whose agent is blocked shows as a gap. A fleet that inventories weekly
# opens a span per report, each week between them a printed gap, which is what its evidence
# is. Only computers: a group or a definition has no device time, and its census runs on a
# schedule that is ours. Changing this moves where the evidence report draws gaps, and its
# words in docs/compliance-evidence.md, docs/troubleshooting.md §17 and `app.baseline.page`
# name the figure.
SPAN_GAP_LIMIT = timedelta(days=2)
# The subject kinds whose spans the limit bounds — `after_silence` splits these and nothing
# else — and, within them, only a span on device time from its first read. The interval
# query reads the same set to decide how far a span open past `as_of` may be held.
SPAN_GAP_KINDS = _DEVICE_TIME_KINDS


@dataclass(frozen=True, slots=True)
class RecordResult:
    outcome: Outcome
    head_digest: str
    span_id: uuid.UUID | None = None
    changed_sections: tuple[str, ...] = ()
    # The span this one closed, when the outcome is `changed` — what the change log
    # diffs against.
    previous_span_id: uuid.UUID | None = None


def _utcnow() -> datetime:
    return datetime.now(UTC)


async def ensure_aperture(db: AsyncSession, *, connection_id: int, aperture: Aperture) -> str:
    """Upsert the aperture row and return its digest. Called once per run, not per
    device — the aperture is a property of how the run looked at Jamf."""
    now = _utcnow()
    statement = (
        pg_insert(ObservationAperture)
        .values(
            mdm_connection_id=connection_id,
            digest=aperture.digest,
            contract_version=CONTRACT_VERSION,
            document=aperture.document,
            first_seen_at=now,
            last_seen_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_observation_aperture_digest",
            set_={"last_seen_at": now},
        )
    )
    await db.execute(statement)
    return aperture.digest


async def current_span(db: AsyncSession, *, connection_id: int, subject_kind: str, subject_id: str) -> ObservationSpan | None:
    result = await db.execute(
        select(ObservationSpan).where(
            ObservationSpan.mdm_connection_id == connection_id,
            ObservationSpan.subject_kind == subject_kind,
            ObservationSpan.subject_id == subject_id,
            ObservationSpan.is_current,
        )
    )
    return result.scalar_one_or_none()


@dataclass(slots=True)
class CensusSpans:
    """One subject kind's current spans, read once for a whole census and handed out one
    subject at a time (#569).

    `take` answers the two arguments `record_observation` takes: the span this subject
    held when the census began, and whether that answer may be trusted. It may be trusted
    once. A census that names the same subject twice gets `current_loaded=False` on the
    repeat, so `record_observation` reads that one subject itself and sees the row the
    first pass has already written.

    That repeat is not hypothetical and the fallback is not politeness. The censuses read
    offset-paginated endpoints (`page`/`page-size`) over a tenant being edited underneath
    them, and a duplicate across two pages is the ordinary hazard of that read shape.
    Handing the same stale `None` out twice would take `record_observation`'s `new` branch
    twice, and the second insert would trip the partial unique index
    `uq_observation_spans_current_subject` — failing not that one object but the whole
    catalog pass, groups and definitions and departures with it, over a duplicate the
    per-object read shrugged off. This lives in the MDM-agnostic half so that a second
    MDM's catalog pass inherits the fallback instead of having to remember it.
    """

    spans: dict[str, ObservationSpan]
    _taken: set[str] = field(default_factory=set)

    def take(self, subject_id: str) -> tuple[ObservationSpan | None, bool]:
        """This subject's current span, and `True`, the first time it is asked for.
        `(None, False)` on a repeat, which reads as "not loaded — go and look"."""
        if subject_id in self._taken:
            return None, False
        self._taken.add(subject_id)
        return self.spans.get(subject_id), True


async def current_spans(db: AsyncSession, *, connection_id: int, subject_kind: str) -> CensusSpans:
    """Every current span of one subject kind, keyed by subject id: one select for a whole
    census rather than one per object (#569).

    For the catalog kinds, whose censuses are tens to hundreds of objects read whole on
    every pass — smart groups, extension-attribute definitions, and whatever a second
    MDM's catalog pass takes a census of. Not for a streamed kind, which is refused below
    rather than discouraged in prose: a fleet is read a page at a time precisely so that
    40k spans are never resident at once, and `ingest_computer` reads one span per device
    on purpose.

    A subject the map does not name has no current span, which is what a per-object miss
    meant: hand `record_observation` that `None` and it reads the subject as `new`.
    """
    if subject_kind in _STREAMED_KINDS:
        raise ValueError(
            f"current_spans is for catalog kinds counted whole; {subject_kind!r} is streamed a page at a time. "
            "Read one span per object with current_span, the way ingest_computer does."
        )
    result = await db.execute(
        select(ObservationSpan).where(
            ObservationSpan.mdm_connection_id == connection_id,
            ObservationSpan.subject_kind == subject_kind,
            ObservationSpan.is_current,
        )
    )
    return CensusSpans({span.subject_id: span for span in result.scalars().all()})


def clock_is_ours(span: ObservationSpan) -> bool:
    """Whether a span's `last_observed_at` is our collection clock rather than device time.

    Always true of a group or a definition, which have no device time. True of a computer
    span only when the ledger had no device time to file it under when it wrote it: a sweep
    that did not read `general` met the Mac first, or found a section changed since the report
    on record (`observed_clock`), or an earlier build wrote it, when every such read was filed
    under the instant it was collected. The ledger puts
    our clock into both columns from one value and nowhere else, so the mark is the pair
    agreeing with no report time behind them. Device time is whole seconds (Jamf's
    reportDate with the fraction dropped) and is never the instant we read it. The interval
    query reads the same mark in SQL (`app.baseline.intervals`); change both together."""
    return span.report_at is None and span.last_observed_at == span.last_collected_at


def is_stale(current: ObservationSpan | None, observed_at: datetime | None) -> bool:
    """Strictly older than what the current span has already seen. Equal is allowed —
    the same reportDate through a different aperture is a legitimate new head.

    For a computer, device time against device time, never against our clock. A read
    without device time (`None`: a sweep page from a collection that did not ask for
    `general`) has nothing to compare and is never stale. A computer span whose clock is
    ours refuses nothing: its `last_observed_at` says when we read Jamf, not when the Mac
    reported, and a Mac's next report is almost always older than our last read of it.
    Comparing the two is what turned every full sweep after an applications-only one into
    `stale`, leaving the device row on old OS, security and user data while every run
    reported success. So the guard is open for a Mac from a read that put its current span
    on our clock until the next dated one. Reads without device time come only from device
    sweeps, and a connection runs one device sweep at a time, so the page the guard exists
    to refuse — read before a webhook wrote, reached after — is never in flight across one.
    A group or a definition has only our clock, and is compared on it."""
    if current is None or observed_at is None:
        return False
    if current.subject_kind in _DEVICE_TIME_KINDS and clock_is_ours(current):
        return False
    return observed_at < current.last_observed_at


def observed_clock(observation: Observation, current: ObservationSpan | None, collected_at: datetime) -> datetime:
    """The instant a read is filed under as `observed_at` — device time wherever the ledger
    has any to file it under, and our clock only where there is none.

    - The read carries device time (Jamf's reportDate) → that.
    - The subject has none by nature (a group, a definition) → our clock, as always.
    - A computer read without it — a sweep page from a collection that did not ask for
      `general`, which is where Jamf keeps reportDate — files under the latest device time
      the Mac's current span holds, carried forward. Jamf's copy is at least that new, so
      the read is never stale, and it never makes the Mac's next real report look stale.
      It never advances that time either: an undated read cannot say the Mac reported
      again, so on an unchanged head it is a `repeat`. Filing it under the instant we read
      it, as earlier builds did, moved `last_observed_at` to *now* on every narrow run: the
      next full sweep refused every Mac that had not reported since, and the evidence report
      printed a Mac that had stopped reporting to Jamf as observed through today.
    - Unless that read opens a span on a section that reads differently from the current
      span's. The carried time is the Mac's last report on record, and that report did not
      say this, so `record_observation` files the span under our clock instead, the instant
      we read it, marked as ours. Carried, a Mac that reported with its firewall off, went
      silent for a month and reported with it on, read first by such a sweep, held a span
      saying the firewall was on from the first report: the evidence report printed the
      silent month as on, and a window already closed inside it gained the state. The span
      is one instant and stays one: the same read again is still a `repeat`, so it never
      advances as an earlier build's did, and the interval query holds it to the Mac's last
      device time until a dated read arrives (`app.baseline.intervals`).
    - A computer with no device time on record yet → our clock, the instant we first saw
      it: the only clock there is, marked as ours (`clock_is_ours`) so it refuses nothing.
    """
    if observation.observed_at is not None:
        return observation.observed_at
    if current is not None and observation.subject_kind in _DEVICE_TIME_KINDS and not clock_is_ours(current):
        return current.last_observed_at
    return collected_at


def after_silence(current: ObservationSpan, observed_at: datetime) -> bool:
    """Whether an unchanged read comes more than `SPAN_GAP_LIMIT` after the span's last one,
    so it opens a span of its own rather than stretching this one over the silence.

    Device time against device time, like `is_stale`, and only there: a read filed under a
    carried time is a `repeat` before it gets here, and a span whose clock is ours has no
    device time to measure from — the gap would be between two different clocks. So the limit
    bounds the reads of a `SPAN_GAP_KINDS` span on device time from its first read, and no
    other span: one on our clock, or of a kind with no device time, can bridge any silence."""
    if current.subject_kind not in SPAN_GAP_KINDS or clock_is_ours(current):
        return False
    return observed_at - current.last_observed_at > SPAN_GAP_LIMIT


async def _write_sections(db: AsyncSession, sections: Iterable[SectionContent]) -> None:
    now = _utcnow()
    section_rows = []
    entry_rows: dict[str, dict] = {}
    for content in sections:
        section_rows.append(
            {
                "digest": content.digest,
                "section": content.name,
                "body": content.body,
                "entry_digests": content.entry_digests if content.is_list else None,
                "entry_count": len(content.entries),
                "first_seen_at": now,
            }
        )
        for entry in content.entries:
            entry_rows.setdefault(
                entry.digest,
                {
                    "digest": entry.digest,
                    "kind": entry.kind,
                    "body": entry.body,
                    "label": entry.label,
                    "first_seen_at": now,
                },
            )

    if section_rows:
        await db.execute(
            pg_insert(ObservationSection)
            .values(sorted(section_rows, key=lambda row: row["digest"]))
            .on_conflict_do_nothing(constraint="uq_observation_section_digest")
        )

    rows = [entry_rows[digest] for digest in sorted(entry_rows)]
    for start in range(0, len(rows), _ENTRY_BATCH):
        statement = pg_insert(ObservationEntry).values(rows[start : start + _ENTRY_BATCH])
        # Content rows are immutable except for the label, which the contract keeps
        # out of the hash precisely so it can follow a rename.
        await db.execute(
            statement.on_conflict_do_update(
                constraint="uq_observation_entry_digest",
                set_={"label": statement.excluded.label},
                where=(statement.excluded.label.isnot(None) & ObservationEntry.label.is_distinct_from(statement.excluded.label)),
            )
        )


async def record_observation(
    db: AsyncSession,
    *,
    connection_id: int,
    observation: Observation,
    aperture_digest: str,
    trigger: str,
    collected_at: datetime | None = None,
    current: ObservationSpan | None = None,
    current_loaded: bool = False,
) -> RecordResult:
    """Write one observation into the ledger and say what it meant.

    `observed_at` is the device's own time when the source has one (Jamf's reportDate)
    and our clock otherwise — groups have no device time. The monotonic guard compares
    device time, which is why the two are never conflated: a computer read that arrives
    without device time is filed under the device time already on record while it says
    nothing that report did not, and under the instant we read it, marked as our clock,
    when there is no such time or a section it read has changed since (`observed_clock`).

    Pass `current` (with `current_loaded=True`) when the caller already fetched the
    span to decide whether to proceed at all; otherwise it is fetched here.
    """
    collected_at = collected_at or _utcnow()
    from app.core.runs import fence_write, get_run

    fence_write(db)
    head_digest = compute_head_digest(
        observation.subject_kind, observation.subject_id, aperture_digest, observation.section_digests
    )

    if not current_loaded:
        current = await current_span(
            db,
            connection_id=connection_id,
            subject_kind=observation.subject_kind,
            subject_id=observation.subject_id,
        )

    observed_at = observed_clock(observation, current, collected_at)
    # A computer read without device time: the guard has nothing to compare it on, and it
    # cannot say the Mac reported again.
    undated = observation.observed_at is None and observation.subject_kind in _DEVICE_TIME_KINDS
    same_coverage = current is not None and current.group_memberships_complete == observation.group_memberships_complete
    if current is not None:
        if is_stale(current, None if undated else observed_at):
            return RecordResult(outcome="stale", head_digest=head_digest, span_id=current.id)

        # v0 hashes contents alone. A fresh empty census can match a legacy or incomplete head byte for byte.
        if current.head_digest == head_digest and same_coverage:
            if observation.subject_kind == SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION:
                current.description = observation.description
            if undated or observed_at == current.last_observed_at:
                return RecordResult(outcome="repeat", head_digest=head_digest, span_id=current.id)
            if not after_silence(current, observed_at):
                current.last_observed_at = observed_at
                current.last_collected_at = collected_at
                current.observation_count = current.observation_count + 1
                current.last_trigger = trigger
                if observation.label and observation.label != current.label:
                    current.label = observation.label
                return RecordResult(outcome="unchanged", head_digest=head_digest, span_id=current.id)
            # Back after a silence, saying the same thing: a new span on the same head, so the
            # silence is a hole between two spans rather than days inside one. Nothing changed,
            # so no content is written and the outcome stays `unchanged` — the change log
            # derives only from `changed`, and the device's events are sent either way.
            changed: tuple[str, ...] = ()
            outcome: Outcome = "unchanged"
        else:
            previous_digests = current.section_digests or {}
            changed = tuple(
                name for name, content in observation.sections.items() if previous_digests.get(name) != content.digest
            )
            await _write_sections(db, (observation.sections[name] for name in changed))
            outcome = "changed"
            if undated and changed:
                # These sections read differently from the span the carried time comes from, so
                # that time is not when this was seen: on our clock instead (`observed_clock`).
                observed_at = collected_at

        # Close the old span before the new insert so the partial unique index sees
        # one current row at a time. Explicit rather than left to flush ordering.
        await db.execute(update(ObservationSpan).where(ObservationSpan.id == current.id).values(is_current=False))
        current.is_current = False
        previous_id: uuid.UUID | None = current.id
    else:
        changed = tuple(observation.sections)
        await _write_sections(db, observation.sections.values())
        previous_id = None
        outcome = "new"

    if observation.subject_kind == SUBJECT_COMPUTER:
        section = observation.sections.get("group_memberships")
        previous = current.section_digests.get("group_memberships") if current else None
        if section and (section.digest != previous or not same_coverage):
            ids = sorted({str(e.body["groupId"]) for e in section.entries if has_group_id(e.body)})
            insert = pg_insert(DeviceGroupMembership).values(
                mdm_connection_id=connection_id, subject_id=observation.subject_id, group_ids=ids
            )
            await db.execute(
                insert.on_conflict_do_update(
                    index_elements=["tenant_id", "mdm_connection_id", "subject_id"],
                    set_={"group_ids": insert.excluded.group_ids},
                    where=DeviceGroupMembership.group_ids != insert.excluded.group_ids,
                )
            )
        elif previous and not section:
            await db.execute(
                delete(DeviceGroupMembership).where(
                    DeviceGroupMembership.mdm_connection_id == connection_id,
                    DeviceGroupMembership.subject_id == observation.subject_id,
                )
            )

    span = ObservationSpan(
        id=uuid.uuid4(),
        mdm_connection_id=connection_id,
        subject_kind=observation.subject_kind,
        subject_id=observation.subject_id,
        label=observation.label,
        description=observation.description,
        udid=observation.udid,
        serial_number=observation.serial_number,
        management_id=observation.management_id,
        contract_version=CONTRACT_VERSION,
        aperture_digest=aperture_digest,
        head_digest=head_digest,
        group_memberships_complete=observation.group_memberships_complete,
        section_digests=observation.section_digests,
        first_run_id=run.id if (run := get_run()) else None,
        report_at=observation.observed_at,
        first_observed_at=observed_at,
        last_observed_at=observed_at,
        first_collected_at=collected_at,
        last_collected_at=collected_at,
        observation_count=1,
        last_trigger=trigger,
        previous_id=previous_id,
        is_current=True,
    )
    db.add(span)
    await db.flush()
    return RecordResult(
        outcome=outcome,
        head_digest=head_digest,
        span_id=span.id,
        changed_sections=changed,
        # Only a change has something to diff against; a span opened after a silence points
        # back through `previous_id` on the row, and hands the change log nothing.
        previous_span_id=previous_id if outcome == "changed" else None,
    )
