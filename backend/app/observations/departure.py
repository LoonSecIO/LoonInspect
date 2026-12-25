"""Departure: an object absent from a clean census is gone (#181).

The ruling (#135, 2026-08-31): a smart group vanishing is not an edge case — large orgs
delete them constantly, because a group is how a phased rollout is expressed and a finished
rollout is a group nobody needs — and extension-attribute definitions go the same way. This
is **detection and state**. The wire format is #179's and lives in
`app.observations.departure_events`, which reads the rows this module returns; nothing here
emits.

Four rules, in the order they are applied:

* **Census.** The catalog pass already reads every smart group and, since #178, every
  extension-attribute definition. A subject whose current span exists and that the census
  did not name is absent, and absent from a clean census means gone.
* **Circuit breaker, mandatory.** Both fetches degrade on a missing privilege or an older
  Jamf Pro. An empty census, or one sharply smaller than the population it is measured
  against, departs nobody and says so loudly: "every group departed at once" must be
  unreachable by that path. Returns are still honoured on a collapsed census — a subject the
  census *did* name is present, whatever else the census failed to say.
* **Or the provider's own word.** A list read a page at a time can miss a computer that is still there
  (#1345), so a Jamf sweep asks for each one its pages did not name and passes the ids Jamf said do
  not exist (`confirmed_gone`). Then those alone depart, and every other absent subject is counted
  present and said to be (`CensusVerdict.unconfirmed`).
* **The ledger stays clean.** Absence was never observed, so it opens and closes no span
  (#135 rider 4). Departure is a `subject_departures` row: derived, timestamped, and
  re-derivable from the spans and the census that found it. A return closes the row, and a return
  under a *new* id retires the old one (#475).

A Mac also leaves the fleet when its **connection is retired** (`retired_connections`). That is an operator's word and
not a census's, so it writes no departure row and has no tail: it holds from that instant, and ends when the connection
is given new credentials.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.schema import MdmConnection, ObservationSpan, SubjectDeparture
from app.observations.contract import SUBJECT_COMPUTER

logger = logging.getLogger(__name__)

# The breaker's two thresholds. Below MIN_POPULATION_FOR_COLLAPSE a drop is a small
# number of deletions, not a collapse: two of three groups gone is a Tuesday in a small
# org. At or above it, a census naming fewer than COLLAPSE_RATIO of the present
# population is refused — a role that lost a privilege between two passes, an endpoint
# that paged short — and logged at warning, because the alternative is forty thousand
# "departed" rows from one bad read.
MIN_POPULATION_FOR_COLLAPSE = 10
COLLAPSE_RATIO = 0.5

# How a return was recognised (#475, Kyle's R3), spelled as #179's `matchedBy` carries it: wiped,
# rebuilt or re-enrolled, a Mac comes back under a *new* computer id, so matched on that alone its
# departure never closes. The batch is asyncpg's 32767-bind cap; the census's own keys never bind.
MATCHED_BY_JAMF_ID = "jamfProID"
MATCHED_BY_SERIAL = "serialNumber"
_DEPARTED_BATCH = 1000
# One census's second key, both halves of it: (serial, UDID) -> the id it carried them under.
_Lineage = Mapping[tuple[str, str], str]

SKIP_NOT_READABLE = "not_readable"
SKIP_EMPTY = "empty_census"
SKIP_COLLAPSED = "collapsed_census"

# The seven-day tail (#183, from the same ruling): an open departure row IS the tail — no column,
# no timer, because a row's age is the whole state and cannot drift from what it is derived from.
DEPARTURE_TAIL_DAYS = 7
DEPARTURE_TAIL = timedelta(days=DEPARTURE_TAIL_DAYS)


def left_the_fleet(departed_at: datetime | ColumnElement[datetime], *, at: datetime) -> Any:
    """Has this departure's tail run out by `at`? The ONE place the seven days are counted,
    because "departed_at plus a week" spelled in two languages is two definitions waiting to
    disagree about one Mac. Handed a `datetime` it answers a bool — the run log's tally; handed
    `SubjectDeparture.departed_at`, the same question as a SQL predicate — the device list, the
    fleet count. `still_gone_under_this_id` is the caller's half, and every caller below filters on it.
    """
    return departed_at <= at - DEPARTURE_TAIL


def still_gone_under_this_id() -> ColumnElement[bool]:
    """Gone under the id it departed under: never returned, or returned under *another* id (#475) — a
    serial match re-keys the row to the Mac's new life, leaving `prior_jamf_pro_id` to name and retire
    the old one. A retired id reads everywhere like an open departure — it keeps its tail, leaves on
    day seven, rejoins no census population — until a census names it, which takes the retirement
    back (`reconcile_census`): a Mac Jamf hands over is here, whatever a serial match decided."""
    return or_(SubjectDeparture.returned_at.is_(None), SubjectDeparture.prior_jamf_pro_id.isnot(None))


def gone_for_good(connection_id: Any, external_id: Any, *, at: datetime) -> ColumnElement[bool]:
    """EXISTS: this Mac's tail has run out, or its connection was retired, so it is no longer part of
    the fleet. Correlated rather than `IN` over a tuple subquery: a device whose `mdm_connection_id`
    is NULL — its connection deleted out from under it (#185) — makes `NOT IN` answer NULL and would
    vanish the row from every list. An orphan has nobody to be absent from.
    """
    # An alias: a caller that joins mdm_connections itself must not have its row stand in for this one.
    connection = aliased(MdmConnection)
    retired = select(connection.id).where(connection.id == connection_id, connection.retired_at <= at).exists()
    tail_ran_out = (
        select(SubjectDeparture.id)
        .where(
            SubjectDeparture.mdm_connection_id == connection_id,
            SubjectDeparture.subject_kind == SUBJECT_COMPUTER,
            func.coalesce(SubjectDeparture.prior_jamf_pro_id, SubjectDeparture.subject_id) == external_id,
            still_gone_under_this_id(),
            left_the_fleet(SubjectDeparture.departed_at, at=at),
        )
        .exists()
    )
    return or_(tail_ran_out, retired)


async def retired_connections(db: AsyncSession) -> dict[int, datetime]:
    """When each retired connection was retired, by its ID."""
    rows = await db.execute(select(MdmConnection.id, MdmConnection.retired_at).where(MdmConnection.retired_at.is_not(None)))
    return {row.id: row.retired_at for row in rows}


@dataclass(frozen=True)
class CensusVerdict:
    """What one census did to one subject kind under one connection.

    `departed` and `returned` are the ROWS, not tallies (#179): the emitter needs the subject
    each row names, and it enqueues inside the caller's transaction — before the commit, so the
    event and the row land together — so a count here would mean re-reading what this function
    just wrote. The run log still reads numbers; `as_log` takes their lengths.
    """

    subject_kind: str
    observed: int
    population: int
    departed: tuple[SubjectDeparture, ...] = ()
    returned: tuple[SubjectDeparture, ...] = ()
    skipped: str | None = None
    unconfirmed: int = 0  # absent, and left present because the provider did not say they are gone (#1345)

    @property
    def returned_by_serial(self) -> int:
        """How many of `returned` came back under a *new* id (#475): the rows say so themselves."""
        return sum(1 for row in self.returned if row.matched_by == MATCHED_BY_SERIAL)

    def as_log(self) -> dict[str, object]:
        return {
            "subjectKind": self.subject_kind,
            "observed": self.observed,
            "population": self.population,
            "departed": len(self.departed),
            "returned": len(self.returned),
            "returnedBySerial": self.returned_by_serial,
            "skipped": self.skipped,
        }


async def _returned_by_serial(
    db: AsyncSession, *, connection_id: int, subject_kind: str, subject_ids: list[str], lineage: _Lineage | None
) -> dict[str, str]:
    """Which of these departed Macs is the census naming under a *different* Jamf id, and as what
    (#475)? `{departed id -> the id it came back under}`. The key is **serial and UDID together**,
    off the Mac's current span — the ledger's own lineage keys (`docs/jamf-observations.md` §3) — and
    within the connection, that walk across instances being nobody's build yet. Same serial and same
    UDID under a new id is the duplicate-record shape a re-enrolment makes; same serial under a *new*
    UDID is a board replacement, a lineage event and not a return, so it matches nothing. Computers
    only."""
    if subject_kind != SUBJECT_COMPUTER or not subject_ids or not lineage:
        return {}
    census = {(s.strip(), u.strip()): jamf_id for (s, u), jamf_id in lineage.items() if s.strip() and u.strip()}
    found: dict[str, str] = {}
    for start in range(0, len(subject_ids), _DEPARTED_BATCH):
        mine = (
            ObservationSpan.mdm_connection_id == connection_id,
            ObservationSpan.is_current,
            ObservationSpan.subject_id.in_(subject_ids[start : start + _DEPARTED_BATCH]),
        )
        keys = select(ObservationSpan.subject_id, ObservationSpan.serial_number, ObservationSpan.udid)
        rows = await db.execute(keys.where(*mine, ObservationSpan.subject_kind == SUBJECT_COMPUTER))
        found.update({d: census[k] for d, s, u in rows if (k := ((s or "").strip(), (u or "").strip())) in census})
    return found


def _refusal(observed: int, population: int) -> str | None:
    """Why the breaker refuses a census that named `observed` of `population`, or None when it may judge."""
    if population and not observed:
        return SKIP_EMPTY
    if population >= MIN_POPULATION_FOR_COLLAPSE and observed < COLLAPSE_RATIO * population:
        return SKIP_COLLAPSED
    return None


def _current_ids(connection_id: int, subject_kind: str) -> Select[tuple[str]]:
    return select(ObservationSpan.subject_id).where(
        ObservationSpan.mdm_connection_id == connection_id,
        ObservationSpan.subject_kind == subject_kind,
        ObservationSpan.is_current,
    )


async def absent_from(db: AsyncSession, *, connection_id: int, subject_kind: str, listed: Iterable[str]) -> list[str]:
    """The subjects on record, less those already gone, that a listing did not name: who a sweep has to ask about
    before its census may call them gone (#1345). Empty when the breaker would refuse that listing, which departs
    nobody whatever the answers are. Reads only."""
    on_record = set(await db.scalars(_current_ids(connection_id, subject_kind)))
    gone = await open_departures(db, subject_kind=subject_kind, connection_id=connection_id)
    population, named = on_record - {subject_id for _, subject_id in gone}, set(listed)
    return [] if _refusal(len(named), len(population)) else sorted(population - named)


async def reconcile_census(
    db: AsyncSession,
    *,
    connection_id: int,
    subject_kind: str,
    observed_ids: Iterable[str] | None,
    at: datetime,
    census_run_id: uuid.UUID | None = None,
    observed_lineage: _Lineage | None = None,
    confirmed_gone: Collection[str] | None = None,
) -> CensusVerdict:
    """Apply one census to the departures table. Commits nothing; the caller does.

    `observed_ids` is every subject id the census named, or None when the census could
    not be taken at all (a refused read) — which departs nobody and returns nobody.

    `observed_lineage` maps every (serial, UDID) the same census carried to the id it carried them
    under (#475); `None` is "none to carry" — no `hardware` section — so the match is id-only and the
    run says so.

    `confirmed_gone` is every id the provider itself said does not exist (#1345). Only those may depart, and
    whoever else is absent is counted present; empty, it departs nobody. `None` is a census that did not ask,
    whose absences are departures on their own.
    """
    current_ids = set(await db.scalars(_current_ids(connection_id, subject_kind)))
    # Keyed by the id each row is gone under — for a row a serial match re-keyed, the one it departed
    # under, not the one it came back as (#475). The population is what the ledger holds minus exactly
    # these: absence closes no span, so a retired id left in departs again next census, forever.
    gone_rows = {
        row.prior_jamf_pro_id or row.subject_id: row
        for row in (
            await db.execute(
                select(SubjectDeparture).where(
                    SubjectDeparture.mdm_connection_id == connection_id,
                    SubjectDeparture.subject_kind == subject_kind,
                    still_gone_under_this_id(),
                )
            )
        )
        .scalars()
        .all()
    }
    population = current_ids - set(gone_rows)

    if observed_ids is None:
        return CensusVerdict(subject_kind, 0, len(population), (), (), SKIP_NOT_READABLE)
    observed = set(observed_ids)

    # Returns first: a subject the census named is present, whatever else it says — including an id a
    # serial match retired. Jamf handing it back says that retirement was wrong (a reused id, a
    # duplicate record, one serial on two records), so the row becomes the plain return it should have
    # been rather than holding a Mac that is right there out of the fleet for good.
    returned: list[SubjectDeparture] = []
    absent = []
    for gone_id, row in gone_rows.items():
        if gone_id not in observed:
            if row.returned_at is None:
                absent.append(gone_id)
            continue
        row.subject_id, row.prior_jamf_pro_id = gone_id, None
        row.returned_at, row.matched_by = at, MATCHED_BY_JAMF_ID
        returned.append(row)

    # Then by serial and UDID (#475), before the breaker for the reason the id match is: a Mac the
    # census *did* name, under any id, is present. The close re-keys the row to the id it came back
    # under; `prior_jamf_pro_id`, the one it departed under, is what retires that old id.
    by_serial = await _returned_by_serial(
        db, connection_id=connection_id, subject_kind=subject_kind, subject_ids=absent, lineage=observed_lineage
    )
    for departed_id, came_back_as in sorted(by_serial.items()):
        row = gone_rows[departed_id]
        row.subject_id, row.prior_jamf_pro_id = came_back_as, departed_id
        row.returned_at, row.matched_by = at, MATCHED_BY_SERIAL
        returned.append(row)

    refused = _refusal(len(observed), len(population))
    if refused == SKIP_EMPTY:
        logger.warning(
            "census returned nothing; departing nobody",
            extra={"connection_id": connection_id, "subject_kind": subject_kind, "population": len(population)},
        )
        return CensusVerdict(subject_kind, 0, len(population), (), tuple(returned), SKIP_EMPTY)
    if refused == SKIP_COLLAPSED:
        logger.warning(
            "census collapsed against the population; departing nobody",
            extra={
                "connection_id": connection_id,
                "subject_kind": subject_kind,
                "observed": len(observed),
                "population": len(population),
            },
        )
        return CensusVerdict(subject_kind, len(observed), len(population), (), tuple(returned), SKIP_COLLAPSED)

    departed: list[SubjectDeparture] = []
    unnamed = population - observed
    gone = unnamed if confirmed_gone is None else unnamed.intersection(confirmed_gone)
    for subject_id in sorted(gone):
        row = SubjectDeparture(
            mdm_connection_id=connection_id,
            subject_kind=subject_kind,
            subject_id=subject_id,
            departed_at=at,
            census_run_id=census_run_id,
        )
        db.add(row)
        departed.append(row)
    return CensusVerdict(
        subject_kind,
        len(observed),
        len(population),
        tuple(departed),
        tuple(returned),
        unconfirmed=len(unnamed) - len(gone),
    )


async def open_departures(
    db: AsyncSession, *, subject_kind: str, connection_id: int | None = None
) -> dict[tuple[int, str], datetime]:
    """`(connection id, the id it is gone under) -> departed_at` for every subject of the kind that is
    currently gone, retired ids included (#475) — what a surface listing current spans consults."""
    query = select(SubjectDeparture).where(SubjectDeparture.subject_kind == subject_kind, still_gone_under_this_id())
    if connection_id is not None:
        query = query.where(SubjectDeparture.mdm_connection_id == connection_id)
    rows = (await db.scalars(query)).all()
    return {(row.mdm_connection_id, row.prior_jamf_pro_id or row.subject_id): row.departed_at for row in rows}


async def gone_definitions(db: AsyncSession, *, subject_kind: str) -> dict[tuple[int, str], datetime]:
    """`open_departures` for a list of groups or attribute definitions, plus every one a retired connection holds: nobody
    reads that MDM again, so none of them is a live definition."""
    span = ObservationSpan
    held = await db.execute(
        select(span.mdm_connection_id, span.subject_id, MdmConnection.retired_at)
        .join(MdmConnection, MdmConnection.id == span.mdm_connection_id)
        .where(span.subject_kind == subject_kind, span.is_current, MdmConnection.retired_at.is_not(None))
    )
    retired = {(connection_id, subject_id): retired_at for connection_id, subject_id, retired_at in held}
    return retired | await open_departures(db, subject_kind=subject_kind)


async def departure_windows(
    db: AsyncSession, *, connection_id: int, subject_kind: str
) -> dict[str, tuple[tuple[datetime, datetime | None], ...]]:
    """`the id it is gone under -> ((departed_at, ended_at or None), …)`, oldest first — every departure this
    connection recorded for the kind, ended ones included. `open_departures` answers the present tense, for a
    surface listing current spans; a report over last March needs the past one, a stretch that has since ended
    still relabelling the days it covered (#465). Same key as every other reader — `prior_jamf_pro_id or
    subject_id`, the id the row is gone under — and the same half of it, asked in SQL rather than spelled a
    second time here: a row `still_gone_under_this_id` ends at `None`, whatever `returned_at` says. A serial
    match's `returned_at` is the day the Mac came back as a *different* subject, under its own id and with its
    own spans; under the prior id it never came back, and bounding the stretch there would print weeks of "we
    lost sight of it" for an id the rest of the app calls gone for good (#475). Only a plain return — the
    departed id itself named again by a census — bounds one."""
    rows = (
        await db.execute(
            select(
                func.coalesce(SubjectDeparture.prior_jamf_pro_id, SubjectDeparture.subject_id).label("gone_id"),
                SubjectDeparture.departed_at,
                SubjectDeparture.returned_at,
                still_gone_under_this_id().label("still_gone"),
            )
            .where(
                SubjectDeparture.mdm_connection_id == connection_id,
                SubjectDeparture.subject_kind == subject_kind,
            )
            .order_by(SubjectDeparture.departed_at, SubjectDeparture.id)
        )
    ).all()
    windows: dict[str, list[tuple[datetime, datetime | None]]] = {}
    for row in rows:
        windows.setdefault(row.gone_id, []).append((row.departed_at, None if row.still_gone else row.returned_at))
    return {gone_id: tuple(seen) for gone_id, seen in windows.items()}


async def tail_counts(db: AsyncSession, *, connection_id: int, subject_kind: str, at: datetime) -> tuple[int, int]:
    """`(still in their tail, left the fleet)` among the subjects this connection is missing — the
    two halves of the census line on the run, counted through the same `left_the_fleet` the surfaces
    ask, so the run and the list cannot disagree about one Mac."""
    gone = func.count().filter(left_the_fleet(SubjectDeparture.departed_at, at=at))
    open_rows, left = (
        await db.execute(
            select(func.count(), gone).where(
                SubjectDeparture.mdm_connection_id == connection_id,
                SubjectDeparture.subject_kind == subject_kind,
                still_gone_under_this_id(),
            )
        )
    ).one()
    return open_rows - left, left
