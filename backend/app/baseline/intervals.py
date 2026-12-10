"""The interval query: the observation ledger read as one section's history (#465, #219 R5).

`observation_spans` is a temporal table and not an interval table for a rule. Five corrections — three the #219
spike verified, one the departures table imposes, one the clocks do — each of which prints a wrong report if it is
missed.

**A span's timestamps bound when we SAW a state, not how long it held.** Their difference is zero on every span
whose `observation_count` is 1 — every span in the demo data — and wrong in the direction that flatters us. An
interval runs to the *next* interval's first observation: the state is carried forward between observations,
where both ends are witnessed (R5 5.2), and outside that bracket — before the first, after the last — it is NOT
OBSERVED, printed as its own number.

**Spans are coalesced per section.** A span opens when any section's content changes, or the aperture does, so a
Mac whose `applications` churns weekly opens a span weekly while `security` sits on one digest all quarter:
printing spans as rows prints one stretch fifty times. So, gaps-and-islands over `section_digests ->> section`,
by subject, in device time (R5 5.4).

**A departure is a label on the tail, never a span.** Absence opens and closes no span (#135 rider 4): the days
are the same days and only the word is better, and the id it is labelled under is the id the row is gone under,
which for a Mac that came back under a new one is the retired id, still gone (#475, `departure_windows`).

**Nothing is observed past the subject's last device time.** Earlier builds filed each read of a sweep that did not
read `general` under the instant it was collected, so a Mac that had stopped reporting to Jamf kept a span advancing
to today, and its island ran to the last sweep rather than to its last report. The ledger no longer writes that
(`ledger.observed_clock`), but those spans are history and history has no purge path. One span it does still put
on our clock after a Mac has device time: a read without `general` that finds a section changed since the report on
record, filed at the instant it was read and never extended. So every instant an island
is built from is held to the latest one the subject's spans carry in device time (`ledger.clock_is_ours` is the
mark, read here in SQL): past it is the not-observed tail. A subject with no device time anywhere — a Mac only ever
read without `general`, a group — has only our clock, and keeps it.

**A silence is a hole between spans, never days inside one.** A span keeps its first and last read and a count,
nothing between, so the only gaps this query can measure are the ones between spans. The ledger opens a new span
when an unchanged read comes more than `ledger.SPAN_GAP_LIMIT` (two days) after the last one, so a Mac silent for
fifty days that comes back saying the same thing is two spans with one digest: one island, carried forward across
the silence as the design is, and the silence is the island's `inner_gap`, printed as `longestGap`. A gap shorter
than the limit stays inside a span and is not measured. The split is only for a computer span on device time, so a
span on our clock, a group's or a definition's may bridge a longer one, and so may a span an earlier build wrote.
Each hole is cut to the window before the widest is taken, so the figure is the longest silence inside the printed
stretch: one that ended before the window opened is not on it, and one the window opens inside counts from the
opening. Taking the widest first and cutting it to the printed length afterwards put a silence that had ended
before the window opened on every later window, at up to that window's whole length.

**A window closed before a span's last read gets only what is provably its own.** A span is admitted when its first
read is at or before `as_of`, and one still open past `as_of` cannot say how many of its reads came before that
instant, nor which was the last. So it says less rather than more, and never cites a read made after `as_of`: it
counts once, its collection clocks are both its first read's, and its state is held to the latest instant its last
read at or before `as_of` is known not to precede. The rest, to `as_of`, is the not-observed tail. How late that is
depends on whether the limit bounds the span:

- A span of a `ledger.SPAN_GAP_KINDS` kind (a computer) on device time from its first read — a report time behind
  it, or a first read filed under a carried report time — is split by the ledger rather than let two of its reads
  sit further apart than the limit (`ledger.after_silence`), so its last read at or before `as_of` is no earlier than
  `as_of - SPAN_GAP_LIMIT`. It is held there, or to its first read if that is later.
- Any other span bridges silences of any length: one on our clock (a Mac only ever read without `general`, a
  change read without `general` since the Mac's last report, or a read an earlier build filed under the instant it
  was collected), and every span of a kind without device time (a group, a definition). Only its first read is
  provably at or before `as_of`, and it is held there.

Spans an earlier build wrote may bridge a longer silence and cannot be told apart from this build's; for those the
first rule is a bound the report states rather than one it can prove, and still no later than earlier builds printed.
So a window read again after its `as_of` prints no more than it did on the day, and often a little less.

Three prohibitions the result's shape enforces rather than discourages — never project to today, never drop a
quiet device, never ask `runs` what time it is — are each kept by one function below and documented there.

No verdicts here: an observed interval carries the **section digest** it held, the key #464's evaluator memoises
on (*cache, don't calculate*); a `None` digest is a span that did not carry the section at all, and reads
downstream as `not_reported`, never `unmet`. No display name either — `subject_id` is `devices.external_id` on
the same connection.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import groupby
from typing import Literal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.mdm.jamf.contract import SUBJECT_COMPUTER
from app.models.schema import ObservationSpan
from app.observations.departure import departure_windows
from app.observations.ledger import SPAN_GAP_KINDS, SPAN_GAP_LIMIT

IntervalState = Literal["observed", "not_observed", "departed"]
OBSERVED: IntervalState = "observed"
NOT_OBSERVED: IntervalState = "not_observed"
DEPARTED: IntervalState = "departed"

_ZERO = timedelta(0)
_Window = tuple[datetime, datetime | None]

# `same` is `IS NOT DISTINCT FROM` rather than `=`: a section the aperture never read is a NULL digest, and two
# adjacent NULLs are one continuous stretch, not two. The whole history below `as_of` is read rather than the
# window alone, because the span current when the window opened is what the opening state is carried forward
# *from*. The index this walk wants is `ix_observation_spans_subject`; the GIN `jsonb_path_ops` index on
# `section_digests` answers the inverse question ("every subject carrying digest X") and is not this query's.
# Tenancy is RLS, as everywhere else in the ledger.
#
# `reported` is the subject's latest device time: `last_observed_at` over the spans whose clock is not ours, the
# negation of `ledger.clock_is_ours` (no report time behind it and the observed clock equal to the collected one).
# Every instant an island is built from is held to it with `least`, which skips a NULL — so a subject with no device
# time at all keeps its own clock — and clamping by one constant keeps the islands in the order they were found.
#
# `admitted` is each span as far as `as_of` can see it: a span whose last read is past `as_of` is cut to its first
# read for the count and both collection clocks, and for the state to `:held_to` (`as_of - SPAN_GAP_LIMIT`, or its
# first read if later) when the limit bounds it, and to its first read when it does not — the module docstring's
# rule. `:gap_bounded` is the kind half of that (`ledger.SPAN_GAP_KINDS`); the span half asks whether the span was on
# device time from its FIRST read, not whether it is now (`dated`): the ledger measures a silence only from a span
# already on device time, so one opened on our clock and dated by a later read bridged the stretch before that read.
# Both marks are read off the stored columns, before the cut.
_ISLANDS = text("""
WITH admitted AS (
    SELECT id, subject_id, first_observed_at, first_collected_at, section_digests ->> :section AS digest,
           report_at IS NOT NULL OR last_observed_at <> last_collected_at AS dated,
           CASE WHEN last_observed_at <= :as_of THEN last_observed_at
                WHEN CAST(:gap_bounded AS boolean)
                     AND (report_at IS NOT NULL OR first_observed_at <> first_collected_at)
                    THEN greatest(first_observed_at, CAST(:held_to AS timestamptz))
                ELSE first_observed_at END AS last_observed_at,
           CASE WHEN last_observed_at <= :as_of THEN last_collected_at ELSE first_collected_at END AS last_collected_at,
           CASE WHEN last_observed_at <= :as_of THEN observation_count ELSE 1 END AS observation_count
      FROM observation_spans
     WHERE mdm_connection_id = :connection_id AND subject_kind = :subject_kind AND first_observed_at <= :as_of
), ordered AS (
    SELECT *, lag(last_observed_at) OVER w AS prior_last, digest IS NOT DISTINCT FROM lag(digest) OVER w AS same,
           max(last_observed_at) FILTER (WHERE dated) OVER (PARTITION BY subject_id) AS reported
      FROM admitted
    WINDOW w AS (PARTITION BY subject_id ORDER BY first_observed_at, first_collected_at, id)
), marked AS (
    -- Only a span continuing its island measures a gap inside it; the first span of one would
    -- otherwise measure the distance back to the island before it. The gap is cut to the window
    -- here, before the island takes its widest: what lies before :window_from is not counted, and
    -- a gap that closed before it comes out negative, which _cover reads as none. No gap reaches
    -- past :as_of, since a span opening after it is not admitted. A subject's first span has no
    -- prior_last and is still `same` when it carries no digest; `greatest` skips a NULL, so
    -- without the second test that span would measure back to :window_from.
    SELECT *, sum(CASE WHEN same THEN 0 ELSE 1 END) OVER w AS island,
              CASE WHEN same AND prior_last IS NOT NULL
                   THEN least(first_observed_at, reported)
                        - greatest(least(prior_last, reported), CAST(:window_from AS timestamptz)) END AS inner_gap
      FROM ordered WINDOW w AS (PARTITION BY subject_id ORDER BY first_observed_at, first_collected_at, id
                                ROWS UNBOUNDED PRECEDING)
)
SELECT subject_id, min(digest) AS digest, least(min(first_observed_at), min(reported)) AS starts_at,
       least(max(last_observed_at), min(reported)) AS last_observed_at,
       min(first_collected_at) AS first_collected_at, max(last_collected_at) AS last_collected_at,
       sum(observation_count) AS observations, max(inner_gap) AS inner_gap
  FROM marked GROUP BY subject_id, island ORDER BY subject_id, min(first_observed_at)
""")


@dataclass(frozen=True)
class Interval:
    """One closed stretch of one subject's history of one section.

    `starts_at` / `ends_at` are **device time**; the two collection timestamps are our clock beside them, R5 5.4's
    "both, always" — `None` on an unobserved stretch, never borrowed, and naming the observations themselves, so
    an interval clipped to the window's opening still cites the read it came from. `longest_gap` is the longest
    run inside it over which the state was *assumed* rather than witnessed: the widest hole between the island's
    spans, or the carry-forward to the next observation, each cut to the window before the widest is taken, so a
    silence that ended before the window opened is not in it. Reads of one computer span on device time sit no more than
    `ledger.SPAN_GAP_LIMIT` apart and the holes between them are not measured, so a `longest_gap` under the limit,
    or none, says no hole was wider than the limit — for computer spans this build wrote on device time; a span on
    our clock, a group's or a definition's, or one an earlier build wrote may hide a wider one.
    `observation_count` and `last_collected_at` never reach past `as_of` (the module docstring's rule). The count is
    not cut at the window's opening, though: it is every read of the island at or before `as_of`, the ones before
    the window included, as `first_collected_at` cites the first of them. A span keeps a count and not each read, so
    it cannot say how many fell inside a window that opens within it."""

    state: IntervalState
    digest: str | None
    starts_at: datetime
    ends_at: datetime
    observation_count: int = 0
    longest_gap: timedelta = _ZERO
    first_collected_at: datetime | None = None
    last_collected_at: datetime | None = None

    @property
    def duration(self) -> timedelta:
        """Zero is a real answer: "seen once, under one reporting interval" (R5 5.4)."""
        return self.ends_at - self.starts_at


@dataclass(frozen=True)
class SubjectIntervals:
    """One subject's contiguous, closed cover of the window, oldest first."""

    subject_id: str
    intervals: tuple[Interval, ...]


@dataclass(frozen=True)
class IntervalLedger:
    section: str
    subject_kind: str
    window_from: datetime
    as_of: datetime
    subjects: tuple[SubjectIntervals, ...]


async def ledger_heartbeat(db: AsyncSession, *, connection_id: int) -> datetime | None:
    """`max(observation_spans.last_collected_at)` for one connection — where `as_of` comes from when a report does
    not name one, and the only place it comes from. **Never `runs`:** runs purge at 30 days
    (`run_retention_days`) while the ledger has no retention and no purge path, so last March is answerable long
    after the run that collected it is gone, and an `as_of` taken from `runs` would silently shrink the
    answerable window to a month. A named `as_of` is never clamped down to this either — the stretch between
    heartbeat and `as_of` is the not-observed tail, and losing it is how a headline gets pretty."""
    return (
        await db.execute(
            select(func.max(ObservationSpan.last_collected_at)).where(ObservationSpan.mdm_connection_id == connection_id)
        )
    ).scalar_one_or_none()


def _gap(state: IntervalState, opens: datetime, closes: datetime) -> Interval:
    """A stretch nobody witnessed: no digest, neither collection clock, and every day of it assumed."""
    return Interval(state=state, digest=None, starts_at=opens, ends_at=closes, longest_gap=closes - opens)


def _tail(start: datetime, end: datetime, gone: tuple[_Window, ...]) -> list[Interval]:
    """The unobserved stretch after a subject's last observation, cut where a departure covers it — the same days,
    a better word. `gone` is `departure_windows`: keyed on the id the row is gone under and open-ended unless a
    census named that id again, so a Mac that came back under its own id is departed for the days it was gone
    rather than since, and an id a serial match retired is departed to `as_of`, as every other reader of that
    table already reports it."""
    pieces: list[Interval] = []
    cursor = start
    for departed_at, ended_at in gone:
        opens, closes = max(departed_at, cursor), min(ended_at or end, end)
        if closes <= opens:
            continue
        if cursor < opens:
            pieces.append(_gap(NOT_OBSERVED, cursor, opens))
        pieces.append(_gap(DEPARTED, opens, closes))
        cursor = closes
    if cursor < end:
        pieces.append(_gap(NOT_OBSERVED, cursor, end))
    return pieces


def _cover(islands: list, *, gone: tuple[_Window, ...], window_from: datetime, as_of: datetime) -> tuple[Interval, ...]:
    """One subject's islands as a contiguous cover of `[window_from, as_of]`, clipped at the window's opening:
    what closed before it is not printed, and the one straddling it starts there, with only the gap inside the
    window. The holes between an island's spans arrive already cut to it (`_ISLANDS`). The gap an interval ends on —
    the carry-forward, or all of an unobserved one — runs to the interval's end, so holding it to the printed length
    is cutting it to the window, which `clip` does. The head before the first observation is plainly not observed —
    a subject needs a current span to be departed at all, so nothing can have departed before it — and only the tail
    is relabelled."""
    out: list[Interval] = []
    if window_from < islands[0].starts_at:
        out.append(_gap(NOT_OBSERVED, window_from, islands[0].starts_at))
    for index, island in enumerate(islands):
        # Carried forward to the next island's FIRST observation — the moment the new state was witnessed,
        # which is where the old one stops being the best answer. The last island stops at its own last
        # observation: past that, nothing is witnessed at either end.
        ends_at = islands[index + 1].starts_at if index + 1 < len(islands) else island.last_observed_at
        ends_at = min(max(ends_at, island.starts_at), as_of)
        out.append(
            Interval(
                state=OBSERVED,
                digest=island.digest,
                starts_at=island.starts_at,
                ends_at=ends_at,
                observation_count=int(island.observations),
                longest_gap=max(island.inner_gap or _ZERO, ends_at - island.last_observed_at, _ZERO),
                first_collected_at=island.first_collected_at,
                last_collected_at=island.last_collected_at,
            )
        )
    out += _tail(min(islands[-1].last_observed_at, as_of), as_of, gone)

    def clip(i: Interval) -> Interval:
        if i.starts_at >= window_from:
            return i
        return replace(i, starts_at=window_from, longest_gap=min(i.longest_gap, i.ends_at - window_from))

    return tuple(clip(i) for i in out if i.ends_at > window_from or (i.ends_at == window_from == i.starts_at))


async def section_intervals(
    db: AsyncSession,
    *,
    connection_id: int,
    section: str,
    window_from: datetime,
    as_of: datetime | None = None,
    subject_kind: str = SUBJECT_COMPUTER,
) -> IntervalLedger:
    """Every subject's history of one section, as closed labelled intervals over the window. One section per call:
    ten rules across four sections is four queries, not ten. `as_of` defaults to `ledger_heartbeat`, and to
    `window_from` when the ledger is empty; nothing extends past it. Every subject the ledger holds a span for
    below `as_of` is here, observed inside the window or not — a quiet Mac cannot be dropped, only printed with
    its gap — and each one's intervals are contiguous and cover `[window_from, as_of]` exactly, because the
    identity the artefact prints (met + unmet + not observed = the window) only holds if nothing is lost here."""
    at = as_of or await ledger_heartbeat(db, connection_id=connection_id) or window_from
    bound = {"connection_id": connection_id, "subject_kind": subject_kind, "section": section, "as_of": at}
    bound |= {"held_to": at - SPAN_GAP_LIMIT, "gap_bounded": subject_kind in SPAN_GAP_KINDS, "window_from": window_from}
    rows = (await db.execute(_ISLANDS, bound)).all()
    gone = await departure_windows(db, connection_id=connection_id, subject_kind=subject_kind)
    subjects = tuple(
        SubjectIntervals(
            subject_id=subject_id,
            intervals=_cover(list(islands), gone=gone.get(subject_id, ()), window_from=window_from, as_of=at),
        )
        for subject_id, islands in groupby(rows, key=lambda row: row.subject_id)
    )
    return IntervalLedger(section=section, subject_kind=subject_kind, window_from=window_from, as_of=at, subjects=subjects)
