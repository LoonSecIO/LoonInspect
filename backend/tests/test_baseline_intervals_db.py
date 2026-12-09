"""The interval query (#465): a fixture ledger reproducing the #219 spike's cases — device 4's
eight spans coalescing to one island, the zero-length device-time interval, the departed tail —
and the three prohibitions: never project to today, never drop a quiet device, never ask `runs`."""

from __future__ import annotations

import os
import uuid as uuidlib
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from app.baseline.intervals import DEPARTED, NOT_OBSERVED, OBSERVED, ledger_heartbeat, section_intervals  # noqa: E402

COMPUTER = "computer"
SECURITY, APPLICATIONS = "security", "applications"
SEC_A, SEC_B, SEC_C, APP = "v0:sec-locked", "v0:sec-open", "v0:sec-partial", "v0:app-steady"
BASE = datetime(2026, 3, 1, tzinfo=UTC)  # last March: months older than the 30-day run horizon
LAG = timedelta(hours=1)  # our clock trails the device's


def _at(day: float) -> datetime:
    return BASE + timedelta(days=day)


# (subject, day observed, security digest, applications digest). Device 4 is the spike's: eight
# weekly spans, `applications` churning on every one, `security` never moving.
LEDGER = (
    *(("4", day, SEC_A, f"v0:app-{n}") for n, day in enumerate(range(0, 50, 7))),
    ("5", 30, SEC_B, APP),  # first seen inside the window, so a not-observed head before it
    ("5", 50, SEC_C, APP),
    ("6", 0, SEC_A, APP),  # three single-observation spans: the naive-duration trap
    ("6", 9, SEC_B, APP),
    ("6", 20, SEC_A, APP),
    ("7", 0, SEC_C, APP),  # two spans, one security digest, then a departure in the tail
    ("7", 5, SEC_C, "v0:app-late"),
    ("8", 2, SEC_A, APP),  # quiet since before the window opened, and still in the report
    ("9", 0, SEC_A, APP),  # departed, then named again by a census under its own id
    ("10", 0, SEC_A, APP),  # departed, and back as a NEW record: this id is retired, #475
    ("10b", 30, SEC_B, APP),  # that new record, with its own spans and no departure of its own
)
# subject, prior id, departed, returned. Row two is a plain return — the id itself named again — and row
# three is a serial match's re-key, which retires id 10 rather than bringing it back (#475).
DEPARTURES = (("7", None, 12, None), ("9", None, 20, 30), ("10b", "10", 20, 30))
AS_OF = _at(60)  # named, so every boundary below lands on a whole day
HEARTBEAT = _at(50) + LAG


@pytest_asyncio.fixture(loop_scope="session")
async def ledger(db):
    """The connection and its spans; spans and departures cascade on the connection's delete."""
    from app.models.schema import MdmConnection, ObservationSpan, SubjectDeparture

    row = MdmConnection(name=f"intervals {uuidlib.uuid4().hex[:8]}", provider="jamf", base_url="https://ledger.test")
    db.add(row)
    await db.commit()
    connection_id = row.id
    newest = {subject: day for subject, day, _, _ in LEDGER}
    for subject, day, security, applications in LEDGER:
        db.add(
            ObservationSpan(
                mdm_connection_id=connection_id,
                subject_kind=COMPUTER,
                subject_id=subject,
                contract_version="v0",
                aperture_digest="v0:aperture",
                head_digest=f"v0:head-{uuidlib.uuid4().hex[:12]}",
                section_digests={SECURITY: security, APPLICATIONS: applications},
                first_observed_at=_at(day),
                last_observed_at=_at(day),
                first_collected_at=_at(day) + LAG,
                last_collected_at=_at(day) + LAG,
                observation_count=1,
                last_trigger="sweep",
                is_current=newest[subject] == day,
            )
        )
    for subject, prior, departed, returned in DEPARTURES:
        db.add(
            SubjectDeparture(
                mdm_connection_id=connection_id,
                subject_kind=COMPUTER,
                subject_id=subject,
                prior_jamf_pro_id=prior,
                departed_at=_at(departed),
                returned_at=None if returned is None else _at(returned),
            )
        )
    await db.commit()
    try:
        yield row
    finally:
        await db.rollback()
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))
        await db.commit()


async def _read(db, ledger, section: str = SECURITY, window_from: datetime = BASE, as_of: datetime | None = AS_OF):
    return await section_intervals(db, connection_id=ledger.id, section=section, window_from=window_from, as_of=as_of)


def _subject(result, subject_id: str):
    return next(s for s in result.subjects if s.subject_id == subject_id)


def _days(result, subject_id: str) -> list[tuple[str, int, int]]:
    """(state, the day it opened, the day it closed), in whole days off BASE."""
    return [(i.state, (i.starts_at - BASE).days, (i.ends_at - BASE).days) for i in _subject(result, subject_id).intervals]


def _held(result, subject_id: str) -> list:
    return [i for i in _subject(result, subject_id).intervals if i.state == OBSERVED]


async def test_eight_spans_sharing_a_security_digest_are_one_island(db, ledger) -> None:
    """Printing spans as rows would print one unchanged security stretch eight times."""
    security = await _read(db, ledger)
    (held,) = _held(security, "4")
    assert (held.digest, held.observation_count) == (SEC_A, 8)
    assert (held.starts_at, held.ends_at) == (_at(0), _at(49))
    assert held.longest_gap == timedelta(days=7)  # the widest stretch it was assumed, not seen
    assert (held.first_collected_at, held.last_collected_at) == (_at(0) + LAG, _at(49) + LAG)
    assert len(_held(await _read(db, ledger, APPLICATIONS), "4")) == 8  # the same spans, per section


async def test_single_observation_spans_still_have_length(db, ledger) -> None:
    """`observation_count` is 1 on every span here, so `last_observed_at - first_observed_at` is zero
    on every one. An interval runs to the NEXT observation — nine days, then eleven — and only the
    last, with nothing after it to run to, is a real zero."""
    held = _held(await _read(db, ledger), "6")
    assert [i.observation_count for i in held] == [1, 1, 1]
    assert [i.duration for i in held] == [timedelta(days=9), timedelta(days=11), timedelta(0)]
    assert [i.digest for i in held] == [SEC_A, SEC_B, SEC_A]


async def test_the_head_and_the_tail_are_not_observed_and_no_device_is_dropped(db, ledger) -> None:
    """Device 5 was first seen inside the window; device 8 was last seen eight days before it
    opened and has said nothing since. Dropping 8 is the one dishonest move available here."""
    security = await _read(db, ledger, window_from=_at(10))
    assert _days(security, "5")[:2] == [(NOT_OBSERVED, 10, 30), (OBSERVED, 30, 50)]  # carried to the next, not to today
    assert _days(security, "8") == [(NOT_OBSERVED, 10, 60)]
    for subject in security.subjects:
        assert subject.intervals[0].starts_at == _at(10)
        assert subject.intervals[-1].ends_at == AS_OF
        assert all(a.ends_at == b.starts_at for a, b in zip(subject.intervals, subject.intervals[1:], strict=False))
        for i in subject.intervals:  # both clocks on an observed interval, neither on a gap
            assert all((t is not None) is (i.state == OBSERVED) for t in (i.first_collected_at, i.last_collected_at))


async def test_a_departure_relabels_the_tail_and_only_a_plain_return_bounds_it(db, ledger) -> None:
    """A Mac that came back under a *new* id never came back under the old one: that id is retired, and it
    reads as an open departure everywhere else in the app (#475). Only a census naming the departed id itself
    bounds the stretch — the one shape that would otherwise print weeks of "we lost sight of it" for a Mac the
    fleet count has already written off."""
    from app.observations.departure import open_departures

    security = await _read(db, ledger)
    # Two spans, one digest, one interval; a week quiet; then the census found it gone.
    assert _days(security, "7") == [(OBSERVED, 0, 5), (NOT_OBSERVED, 5, 12), (DEPARTED, 12, 60)]
    # Named again under its own id: departed for the days it was gone, then unobserved again.
    assert _days(security, "9") == [(OBSERVED, 0, 0), (NOT_OBSERVED, 0, 20), (DEPARTED, 20, 30), (NOT_OBSERVED, 30, 60)]
    # Back as a different record: id 10 stays departed, and the id it came back as carries none of it.
    assert _days(security, "10") == [(OBSERVED, 0, 0), (NOT_OBSERVED, 0, 20), (DEPARTED, 20, 60)]
    assert _days(security, "10b") == [(NOT_OBSERVED, 0, 30), (OBSERVED, 30, 30), (NOT_OBSERVED, 30, 60)]
    assert all(i.digest is None for s in security.subjects for i in s.intervals if i.state != OBSERVED)
    # The invariant under all three: a tail still departed at `as_of` is exactly an id the present-tense
    # reader calls gone. The two readers keep the same half of `still_gone_under_this_id`.
    gone_now = {sid for cid, sid in await open_departures(db, subject_kind=COMPUTER) if cid == ledger.id}
    assert gone_now == {s.subject_id for s in security.subjects if s.intervals[-1].state == DEPARTED} == {"7", "10"}


async def test_the_clock_is_the_ledgers_and_history_outlives_the_runs(db, ledger) -> None:
    """`as_of` is `max(observation_spans.last_collected_at)`, never a run. Runs purge at 30 days
    and this ledger is months older than that, with no run row behind it at all."""
    from app.core.config import settings
    from app.models.schema import Run

    assert datetime.now(UTC) - timedelta(days=settings.run_retention_days) > HEARTBEAT
    runs = await db.execute(select(func.count()).select_from(Run).where(Run.mdm_connection_id == ledger.id))
    assert runs.scalar_one() == 0
    assert await ledger_heartbeat(db, connection_id=ledger.id) == HEARTBEAT

    security = await _read(db, ledger, as_of=None)
    assert security.as_of == HEARTBEAT
    assert {s.subject_id for s in security.subjects} == {"4", "5", "6", "7", "8", "9", "10", "10b"}
    assert all(i.ends_at <= HEARTBEAT for s in security.subjects for i in s.intervals)


async def test_an_island_stops_at_the_last_device_time_not_at_the_last_read(db) -> None:
    """Earlier builds filed each read of a sweep that did not read `general` under the instant it was collected, so a
    Mac that stopped reporting to Jamf on day 4 held a span on our clock running to day 40, and its island ran with it:
    observed, and compliant, for weeks it never reported. Those spans are history and are never purged. The island
    now stops at the subject's last device time; a state read only on our clock after it prints at that instant
    and no longer. A Mac only ever read without `general` has no device time at all and keeps its own clock."""
    from app.models.schema import MdmConnection, ObservationSpan

    row = MdmConnection(name=f"intervals clock {uuidlib.uuid4().hex[:8]}", provider="jamf", base_url="https://ledger.test")
    db.add(row)
    await db.commit()
    connection_id = row.id

    def span(subject: str, security: str, *, observed: tuple[int, int], ours: bool, current: bool) -> ObservationSpan:
        first, last = _at(observed[0]), _at(observed[1])
        lag = timedelta(0) if ours else LAG  # our clock is one instant in both columns, with no report time
        return ObservationSpan(
            mdm_connection_id=connection_id,
            subject_kind=COMPUTER,
            subject_id=subject,
            contract_version="v0",
            aperture_digest="v0:aperture",
            head_digest=f"v0:head-{uuidlib.uuid4().hex[:12]}",
            section_digests={SECURITY: security, APPLICATIONS: APP},
            report_at=None if ours else first,
            first_observed_at=first,
            last_observed_at=last,
            first_collected_at=first + lag,
            last_collected_at=last + lag,
            observation_count=1,
            last_trigger="sweep",
            is_current=current,
        )

    try:
        db.add_all(
            [
                span("20", SEC_A, observed=(0, 4), ours=False, current=False),  # reported days 0 to 4
                span("20", SEC_A, observed=(5, 40), ours=True, current=True),  # then read on our clock to day 40
                span("21", SEC_A, observed=(0, 4), ours=False, current=False),
                span("21", SEC_B, observed=(5, 40), ours=True, current=True),  # a new state, on our clock only
                span("22", SEC_A, observed=(5, 40), ours=True, current=True),  # never read with `general`
            ]
        )
        await db.commit()
        security = await section_intervals(db, connection_id=connection_id, section=SECURITY, window_from=BASE, as_of=AS_OF)
        assert _days(security, "20") == [(OBSERVED, 0, 4), (NOT_OBSERVED, 4, 60)]
        assert _days(security, "21") == [(OBSERVED, 0, 4), (OBSERVED, 4, 4), (NOT_OBSERVED, 4, 60)]
        assert [i.digest for i in _held(security, "21")] == [SEC_A, SEC_B]
        assert _days(security, "22") == [(NOT_OBSERVED, 0, 5), (OBSERVED, 5, 40), (NOT_OBSERVED, 40, 60)]
        for subject in security.subjects:
            assert all(a.ends_at == b.starts_at for a, b in zip(subject.intervals, subject.intervals[1:], strict=False))
            assert all(i.longest_gap <= i.duration for i in subject.intervals)
    finally:
        await db.rollback()
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))
        await db.commit()
