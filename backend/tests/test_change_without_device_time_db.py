"""A change first read by a sweep that does not read `general`: where the ledger and the evidence report put it.

A page from such a sweep carries no report time. While it says nothing the Mac's last report did not, the ledger files
it under that report's time, carried forward (`ledger.observed_clock`). When a section it read has changed, that time
is not when the change was seen, so the span goes on our clock, the instant it was read, and stays one instant; the
next read with `general` then places the state in device time. Filed under the carried time, a Mac that reported with
its firewall off, went silent for a month and reported with it on was recorded as on since the first report: the
evidence report printed the silent month as met, and a window that had closed inside it gained a row.

Written through the ledger's own write path (`record_observation`, the device's report time and our collection time
both given, which is the simulated clock), on a connection of its own, and read back through `section_intervals` and
`evidence_report`, as `tests/test_evidence_gaps_db.py` is.
"""

from __future__ import annotations

import os
import uuid as uuidlib
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from tests.test_observation_ledger import _raw

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

FIREWALL = "LI-0003"
SECURITY = "security"
NARROW = (SECURITY,)  # an hourly sweep of one section, `general` left out
BASE = datetime(2026, 8, 30, 1, tzinfo=UTC)
DAY = timedelta(days=1)
HOUR = 1 / 24  # of a day
LAG = timedelta(minutes=5)  # our clock trails the device's


def _at(day: float) -> datetime:
    return BASE + day * DAY


@pytest_asyncio.fixture(loop_scope="session")
async def ledger(db):
    """A connection of its own and its two apertures, the full sweep's and the narrow one's; spans cascade on its
    delete."""
    from app.mdm.jamf.contract import V0_SECTIONS, build_aperture
    from app.models.schema import MdmConnection
    from app.observations.ledger import ensure_aperture

    row = MdmConnection(name=f"undated {uuidlib.uuid4().hex[:8]}", provider="jamf", base_url="https://undated.test")
    db.add(row)
    await db.commit()
    connection_id = row.id
    digests = []
    for sections in (V0_SECTIONS, NARROW):
        aperture = build_aperture(host="undated.test", jamf_version="11.16.0", sections=sections, inventory_collection={})
        digests.append(await ensure_aperture(db, connection_id=connection_id, aperture=aperture))
    await db.commit()
    try:
        yield row, *digests
    finally:
        await db.rollback()
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))
        await db.commit()


async def _full_sweep(db, ledger, subject: str, *, reported: float, firewall: bool, read: float | None = None):
    """The Mac's report of day `reported`, read with every section on day `read`: five minutes after the report
    unless a later day is given."""
    from app.mdm.jamf.contract import canonicalize_computer
    from app.observations.ledger import record_observation

    connection, full, _ = ledger
    raw = _raw(subject_id=subject, report_at=_at(reported))
    raw["security"]["firewallEnabled"] = firewall
    result = await record_observation(
        db,
        connection_id=connection.id,
        observation=canonicalize_computer(raw),
        aperture_digest=full,
        trigger="sweep",
        collected_at=_at(reported) + LAG if read is None else _at(read),
    )
    await db.commit()
    return result


async def _narrow_sweep(db, ledger, subject: str, *, read: float, firewall: bool):
    """Jamf's record of the Mac as it stands on day `read`, on a page that asked for `security` alone: Jamf fills
    only the sections a page asked for, so there is no `general` on it and no report time."""
    from app.mdm.jamf.contract import canonicalize_computer
    from app.observations.ledger import record_observation

    connection, _, narrow = ledger
    raw = _raw(subject_id=subject)
    raw["general"] = None
    raw["security"]["firewallEnabled"] = firewall
    result = await record_observation(
        db,
        connection_id=connection.id,
        observation=canonicalize_computer(raw, NARROW),
        aperture_digest=narrow,
        trigger="sweep",
        collected_at=_at(read),
    )
    await db.commit()
    return result


async def _span(db, span_id):
    from app.models.schema import ObservationSpan

    span = (await db.execute(select(ObservationSpan).where(ObservationSpan.id == span_id))).scalar_one()
    await db.refresh(span)
    return span


async def _cover(db, ledger, subject: str, *, to: float) -> list[tuple]:
    """The `security` cover of day 0 to day `to`, as of day `to`: each interval with its digest, its two ends, and
    the reads it counts and cites."""
    from app.baseline.intervals import section_intervals

    result = await section_intervals(db, connection_id=ledger[0].id, section=SECURITY, window_from=BASE, as_of=_at(to))
    (found,) = [s.intervals for s in result.subjects if s.subject_id == subject]
    return [(i.state, i.digest, i.starts_at, i.ends_at, i.observation_count, i.last_collected_at) for i in found]


async def _rows(db, ledger, subject: str, *, to: float) -> list[tuple[str, str, str]]:
    """The firewall rule's rows for this Mac in the report of day 0 to day `to`: state, from, to. A row with no
    length is left out, so what is listed is every stretch of the window and what the report says of it. (A state
    read only on our clock after the Mac's last device time is such a row, printed at that instant:
    `tests/test_baseline_intervals_db.py`.)"""
    from app.baseline.report import evidence_report

    report = await evidence_report(db, connection=ledger[0], window_from=BASE, as_of=_at(to))
    rows = [row for row in report["rows"] if row["deviceID"] == subject and row["ruleID"] == FIREWALL]
    assert sum(row["seconds"] for row in rows) == int((to * DAY).total_seconds()), "the rows add up to the window"
    return [(row["state"], row["from"], row["to"]) for row in rows if row["seconds"]]


def _stretch(state: str, opens: float, closes: float) -> tuple[str, str, str]:
    return state, _at(opens).isoformat(), _at(closes).isoformat()


async def test_a_change_read_without_general_is_filed_when_it_was_read_and_dated_by_the_next_report(db, ledger) -> None:
    """The Mac reports on day 0 with its firewall off, is silent for a month, and reports on day 30 with it on. The
    hourly `security` sweep reads Jamf's record an hour before the full one does. The span it opens is on our clock
    at the instant of that read, so no day of the silent month is printed as met before or after the full sweep
    dates the state to day 30, and the window that closed on day 20 reads as it did while the Mac was silent."""
    from app.observations.ledger import clock_is_ours

    subject = f"month-{uuidlib.uuid4().hex[:8]}"
    await _full_sweep(db, ledger, subject, reported=0, firewall=False)
    closed = await _cover(db, ledger, subject, to=20)
    assert await _rows(db, ledger, subject, to=20) == [_stretch("noObservation", 0, 20)]

    narrow = await _narrow_sweep(db, ledger, subject, read=30 + HOUR, firewall=True)
    assert (narrow.outcome, narrow.changed_sections) == ("changed", (SECURITY,))
    span = await _span(db, narrow.span_id)
    assert clock_is_ours(span) and span.report_at is None
    assert span.first_observed_at == span.last_observed_at == _at(30 + HOUR), "the instant we read it, not day 0"
    firewall_on = span.section_digests[SECURITY]

    # Read without a report time, the change is not yet anywhere in device time: nothing past the Mac's last
    # report is observed, and no stretch of any window carries the new state.
    assert await _rows(db, ledger, subject, to=31) == [_stretch("noObservation", 0, 31)]
    assert await _cover(db, ledger, subject, to=20) == closed

    full = await _full_sweep(db, ledger, subject, reported=30, firewall=True, read=30 + 2 * HOUR)
    assert full.outcome == "changed", "a report made before our narrow read of it is not stale"
    assert await _rows(db, ledger, subject, to=31) == [_stretch("unmet", 0, 30), _stretch("noObservation", 30, 31)]
    on = [
        (starts, ends, reads)
        for _, digest, starts, ends, reads, _ in await _cover(db, ledger, subject, to=31)
        if digest == firewall_on
    ]
    assert on == [(_at(30), _at(30), 2)], "on from the day-30 report, read twice"
    assert await _cover(db, ledger, subject, to=20) == closed, "a window closed during the silence gains nothing"


async def test_reads_without_general_after_a_change_do_not_move_the_macs_clock(db, ledger) -> None:
    """After the changed read the narrow sweep keeps running and the full one does not, for ten days. Each of its
    reads is a repeat: the span on our clock stays the one instant it was opened at, so the Mac is not observed past
    its last report, and that report's successor is taken when a sweep with `general` at last reads it, though it
    was made ten days before our latest read. A narrow read that then says nothing new carries the report's time
    again without advancing it, and the guard refuses an older report as it did."""
    from app.observations.ledger import clock_is_ours

    subject = f"hourly-{uuidlib.uuid4().hex[:8]}"
    await _full_sweep(db, ledger, subject, reported=0, firewall=False)
    opened = await _narrow_sweep(db, ledger, subject, read=30 + HOUR, firewall=True)
    outcomes = [(await _narrow_sweep(db, ledger, subject, read=day, firewall=True)).outcome for day in range(31, 41)]
    assert outcomes == ["repeat"] * 10
    span = await _span(db, opened.span_id)
    assert span.is_current and span.observation_count == 1 and clock_is_ours(span)
    assert span.last_observed_at == span.last_collected_at == _at(30 + HOUR), "ten reads later, still the first one's instant"
    assert await _rows(db, ledger, subject, to=41) == [_stretch("noObservation", 0, 41)]

    report = await _full_sweep(db, ledger, subject, reported=30, firewall=True, read=41)
    assert report.outcome == "changed" and SECURITY not in report.changed_sections
    taken = await _span(db, report.span_id)
    assert taken.report_at == taken.last_observed_at == _at(30)
    dated = [_stretch("unmet", 0, 30), _stretch("noObservation", 30, 41)]
    assert await _rows(db, ledger, subject, to=41) == dated

    again = await _narrow_sweep(db, ledger, subject, read=41 + HOUR, firewall=True)
    assert (again.outcome, again.changed_sections) == ("changed", ()), "a new scope and nothing else"
    carried = await _span(db, again.span_id)
    assert not clock_is_ours(carried) and carried.report_at is None
    assert carried.first_observed_at == carried.last_observed_at == _at(30), "the report time on record, carried"
    assert (await _narrow_sweep(db, ledger, subject, read=41 + 2 * HOUR, firewall=True)).outcome == "repeat"
    assert (await _full_sweep(db, ledger, subject, reported=29, firewall=False, read=41 + 3 * HOUR)).outcome == "stale"
    assert await _rows(db, ledger, subject, to=41) == dated
    assert await _rows(db, ledger, subject, to=42) == [_stretch("unmet", 0, 30), _stretch("noObservation", 30, 42)]


async def test_a_second_change_read_without_general_opens_a_second_instant_and_extends_nothing(db, ledger) -> None:
    """The Mac reports twice in a morning, firewall on and then off again, and the narrow sweep reads each report
    before any sweep with `general` does. Each read is a span of its own on our clock, one instant each, the first
    closed as it was opened, and neither reaches back to the Mac's last report on record. Once the second report is
    read with its time, the hour the firewall was on is printed from our read of it, never from before, to the
    report that ended it."""
    from app.observations.ledger import clock_is_ours

    subject = f"twice-{uuidlib.uuid4().hex[:8]}"
    await _full_sweep(db, ledger, subject, reported=0, firewall=False)
    on = await _narrow_sweep(db, ledger, subject, read=30 + HOUR, firewall=True)  # the report of day 30
    off = await _narrow_sweep(db, ledger, subject, read=30 + 3 * HOUR, firewall=False)  # and of two hours later
    assert (off.outcome, off.changed_sections, off.previous_span_id) == ("changed", (SECURITY,), on.span_id)
    first, second = await _span(db, on.span_id), await _span(db, off.span_id)
    assert clock_is_ours(first) and clock_is_ours(second) and not first.is_current and second.is_current
    assert first.first_observed_at == first.last_observed_at == _at(30 + HOUR)
    assert second.first_observed_at == second.last_observed_at == _at(30 + 3 * HOUR)
    assert await _rows(db, ledger, subject, to=31) == [_stretch("noObservation", 0, 31)]

    report = await _full_sweep(db, ledger, subject, reported=30 + 2 * HOUR, firewall=False, read=30 + 4 * HOUR)
    assert report.outcome == "changed"
    assert await _rows(db, ledger, subject, to=31) == [
        _stretch("unmet", 0, 30 + HOUR),
        _stretch("met", 30 + HOUR, 30 + 2 * HOUR),
        _stretch("noObservation", 30 + 2 * HOUR, 31),
    ]
