"""A silence in the evidence report: a Mac that stops reporting and comes back saying the same thing.

A span keeps its first and last read and a count, nothing between, so the ledger opens a new span on the same head
when an unchanged read comes more than `ledger.SPAN_GAP_LIMIT` after the last one. The interval query then measures
the silence as the hole between two spans with one digest, the report carries it as `longestGap`, and the page prints
it beside the interval. The figure on a row is the longest silence inside the window: one that ended before the
window opened is not on it. A window already closed reads the same after the Mac is heard from again, and one closed
inside a span's run of reads cites no read made after its `asOf`.

Written through the ledger's own write path (`record_observation`, the device's report time and our collection time
both given, which is the simulated clock), on a connection of its own, and read back through `evidence_report` and
`render_evidence_page` as the endpoint assembles them.
"""

from __future__ import annotations

import os
import re
import uuid as uuidlib
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select

from tests.test_observation_ledger import _raw

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

FIREWALL = "LI-0003"
BASE = datetime(2026, 8, 30, 1, tzinfo=UTC)
LAG = timedelta(minutes=5)  # our clock trails the device's
DAY = timedelta(days=1)
NOW = datetime(2026, 12, 9, tzinfo=UTC)


def _at(day: float) -> datetime:
    return BASE + day * DAY


@pytest_asyncio.fixture(loop_scope="session")
async def ledger(db):
    """A connection of its own and its aperture; spans cascade on its delete."""
    from app.mdm.jamf.contract import V0_SECTIONS, build_aperture
    from app.models.schema import MdmConnection
    from app.observations.ledger import ensure_aperture

    row = MdmConnection(name=f"gaps {uuidlib.uuid4().hex[:8]}", provider="jamf", base_url="https://gaps.test")
    db.add(row)
    await db.commit()
    connection_id = row.id
    aperture = build_aperture(host="gaps.test", jamf_version="11.16.0", sections=V0_SECTIONS, inventory_collection={})
    digest = await ensure_aperture(db, connection_id=connection_id, aperture=aperture)
    await db.commit()
    try:
        yield row, digest
    finally:
        await db.rollback()
        await db.execute(delete(MdmConnection).where(MdmConnection.id == connection_id))
        await db.commit()


async def _reports(db, ledger, subject: str, day: float):
    """The Mac reports on `day` with the firewall on, and we collect it five minutes later."""
    from app.mdm.jamf.contract import canonicalize_computer
    from app.observations.ledger import record_observation

    connection, aperture_digest = ledger
    raw = _raw(subject_id=subject, report_at=_at(day))
    raw["security"]["firewallEnabled"] = True
    result = await record_observation(
        db,
        connection_id=connection.id,
        observation=canonicalize_computer(raw),
        aperture_digest=aperture_digest,
        trigger="sweep",
        collected_at=_at(day) + LAG,
    )
    await db.commit()
    return result


async def _spans(db, ledger, subject: str) -> list:
    from app.models.schema import ObservationSpan

    query = (
        select(ObservationSpan)
        .where(ObservationSpan.mdm_connection_id == ledger[0].id, ObservationSpan.subject_id == subject)
        .order_by(ObservationSpan.first_observed_at)
    )
    spans = (await db.execute(query)).scalars().all()
    for span in spans:
        await db.refresh(span)
    return spans


async def _report(db, ledger, *, to: float, opens: float = 0) -> dict:
    """The window day `opens` to day `to`, as of day `to`, carrying its own caveats as every rendering of it does."""
    from app.baseline.page import with_read_this_first
    from app.baseline.report import evidence_report

    report = await evidence_report(db, connection=ledger[0], window_from=_at(opens), as_of=_at(to))
    return with_read_this_first(report, heartbeat=_at(to), now=NOW)


def _rows(report: dict, subject: str) -> list[dict]:
    return [row for row in report["rows"] if row["deviceID"] == subject and row["ruleID"] == FIREWALL]


def _stretches(report: dict, subject: str) -> list[tuple]:
    """The Mac's firewall rows as (state, the day it opens, the day it closes, `longestGap` in days), in days off
    BASE. The gap is None where the row carries no `longestGap`, which is how the report prints none."""

    def day(stamp: str) -> float:
        return (datetime.fromisoformat(stamp) - BASE) / DAY

    return [(r["state"], day(r["from"]), day(r["to"]), r.get("longestGap", {}).get("days")) for r in _rows(report, subject)]


async def test_daily_reads_of_the_same_record_stay_one_span(db, ledger) -> None:
    """Jamf inventory normally reports daily, so reads a day apart, and one exactly at the limit, are one span —
    a span per report would cost a row a day per Mac and say nothing. A read past the limit opens a span of its own
    on the same head and digests, which every caller still sees as `unchanged`: nothing for the change log."""
    from app.observations.ledger import SPAN_GAP_LIMIT, current_span

    subject = f"daily-{uuidlib.uuid4().hex[:8]}"
    outcomes = [(await _reports(db, ledger, subject, day)).outcome for day in range(10)]
    limit_days = SPAN_GAP_LIMIT / DAY
    outcomes.append((await _reports(db, ledger, subject, 9 + limit_days)).outcome)
    assert outcomes == ["new"] + ["unchanged"] * 10
    (span,) = await _spans(db, ledger, subject)
    assert (span.observation_count, span.first_observed_at, span.last_observed_at) == (11, _at(0), _at(9 + limit_days))

    back = await _reports(db, ledger, subject, 9 + 2 * limit_days + 1 / 1440)  # one minute past the limit
    assert (back.outcome, back.changed_sections, back.previous_span_id) == ("unchanged", (), None)
    closed, opened = await _spans(db, ledger, subject)
    assert (closed.id, closed.is_current, closed.observation_count) == (span.id, False, 11)
    assert (opened.id, opened.is_current, opened.previous_id, opened.observation_count) == (back.span_id, True, span.id, 1)
    assert (opened.head_digest, opened.section_digests) == (closed.head_digest, closed.section_digests)
    current = await current_span(db, connection_id=ledger[0].id, subject_kind="computer", subject_id=subject)
    assert current is not None and current.id == opened.id


async def test_a_silence_ending_in_the_same_report_is_printed_as_the_longest_gap(db, ledger) -> None:
    """Four daily reports, fifty-seven days of nothing, then the same record again. The state is carried forward
    across the silence — that design stays — and the silence is on the row and on the page, not inside one span."""
    from app.baseline.page import render_evidence_page
    from app.models.schema import DeviceChange

    subject = f"silent-{uuidlib.uuid4().hex[:8]}"
    for day in (0, 1, 2, 3):
        await _reports(db, ledger, subject, day)
    assert (await _reports(db, ledger, subject, 60)).outcome == "unchanged"
    changes = select(func.count()).select_from(DeviceChange).where(DeviceChange.subject_id == subject)
    assert (await db.execute(changes)).scalar_one() == 0, "nothing changed, so the change log has nothing to say"

    report = await _report(db, ledger, to=65)
    held, tail = _rows(report, subject)
    assert (held["state"], held["from"], held["to"]) == ("met", _at(0).isoformat(), _at(60).isoformat())
    assert held["observations"] == 5
    assert held["longestGap"] == {"seconds": int((57 * DAY).total_seconds()), "days": 57}
    assert held["collectedTo"] == (_at(60) + LAG).isoformat()
    assert (tail["state"], tail["from"], tail["to"]) == ("noObservation", _at(60).isoformat(), _at(65).isoformat())

    page = render_evidence_page(report)
    row = re.search(rf'<td class="mono nb">{FIREWALL}</td><td>met</td>.*?</tr>', page)
    assert row, "the met row is missing from Every interval"
    cells = re.findall(r'<td class="n">([^<]*)</td>', row.group(0))
    assert cells == ["60 days", "5", "57 days"], "For, Observations and Longest gap, in that order"
    assert "<th>Observations</th><th>Longest gap</th>" in page


async def test_a_window_read_during_the_silence_reads_the_same_after_the_return(db, ledger) -> None:
    """An archived copy and a regenerated one of the same window must not disagree because the Mac was heard from
    again later: the days it printed as no observation stay no observation."""
    subject = f"archived-{uuidlib.uuid4().hex[:8]}"
    for day in (0, 1, 2, 3):
        await _reports(db, ledger, subject, day)
    during = await _report(db, ledger, to=30)
    assert [r["state"] for r in _rows(during, subject)] == ["met", "noObservation"]

    assert (await _reports(db, ledger, subject, 60)).outcome == "unchanged"
    after = await _report(db, ledger, to=30)
    assert after == during


async def _away_and_back(db, ledger) -> str:
    """A Mac that reports on days 0 to 3, says nothing for fifty-seven days, and reports the same record daily from
    day 60 to day 100."""
    subject = f"back-{uuidlib.uuid4().hex[:8]}"
    for day in (0, 1, 2, 3, *range(60, 101)):
        await _reports(db, ledger, subject, day)
    return subject


async def test_the_longest_gap_is_the_longest_silence_inside_the_window(db, ledger) -> None:
    """The stretch is one row on every window that reaches it, and its gap is the part of the silence the window
    holds: all fifty-seven days, the thirty left where the window opens inside it, and none where the window opens
    once it has ended. The widest gap in the stretch's whole history, held only to the row's length, printed 39 days
    for day 61 to day 100: forty daily reports and no silence among them."""
    subject = await _away_and_back(db, ledger)

    assert _stretches(await _report(db, ledger, to=100), subject) == [("met", 0, 100, 57)]
    assert _stretches(await _report(db, ledger, opens=30, to=100), subject) == [("met", 30, 100, 30)]
    assert _stretches(await _report(db, ledger, opens=59.5, to=100), subject) == [("met", 59.5, 100, 0.5)]
    for opens in (60, 61):  # at the read that ended the silence, and the day after it
        assert _stretches(await _report(db, ledger, opens=opens, to=100), subject) == [("met", opens, 100, None)]


async def test_a_window_closed_inside_a_silence_prints_it_as_no_observation(db, ledger) -> None:
    """A window that closes during the silence holds no read after it to carry the state to, so the silence is the
    not-observed tail on a row of its own, and the reads before it are a row with no gap. Where the window opens
    inside the silence as well, the one row is what the window holds of it. The Mac's return, after the window
    closed, is in neither."""
    subject = await _away_and_back(db, ledger)

    assert _stretches(await _report(db, ledger, to=30), subject) == [("met", 0, 3, None), ("noObservation", 3, 30, 27)]
    assert _stretches(await _report(db, ledger, opens=10, to=30), subject) == [("noObservation", 10, 30, 20)]


async def test_a_silence_before_the_window_does_not_stand_in_for_a_shorter_one_inside_it(db, ledger) -> None:
    """Two silences in one stretch, fifty-seven days and then ten. Each is cut to the window before the widest is
    taken, so a window that opens between them prints the ten, one that opens inside the second prints what is left
    of it, and one that closes inside the second carries the first only as far back as the window reaches."""
    subject = f"twice-{uuidlib.uuid4().hex[:8]}"
    for day in (0, 1, 2, 3, *range(60, 71), *range(80, 101)):
        await _reports(db, ledger, subject, day)

    assert _stretches(await _report(db, ledger, to=100), subject) == [("met", 0, 100, 57)]
    assert _stretches(await _report(db, ledger, opens=65, to=100), subject) == [("met", 65, 100, 10)]
    assert _stretches(await _report(db, ledger, opens=75, to=100), subject) == [("met", 75, 100, 5)]
    assert _stretches(await _report(db, ledger, opens=81, to=100), subject) == [("met", 81, 100, None)]
    closed = await _report(db, ledger, opens=30, to=75)
    assert _stretches(closed, subject) == [("met", 30, 70, 30), ("noObservation", 70, 75, 5)]


async def test_a_mac_that_reports_every_day_prints_no_gap_and_every_read_of_its_stretch(db, ledger) -> None:
    """Forty-one daily reports are one span, and a window over the last ten days of them has no gap to print. Its
    `observations` is 41 all the same, and `collectedFrom` is day 0's: the count is every read behind the row's
    state, not the reads inside the window. A span keeps a count and not each read, so how many of them a window
    that opens inside it holds is not on record, and the report prints the count it has rather than a guess."""
    subject = f"daily-{uuidlib.uuid4().hex[:8]}"
    for day in range(41):
        await _reports(db, ledger, subject, day)

    report = await _report(db, ledger, opens=30, to=40)
    assert _stretches(report, subject) == [("met", 30, 40, None)]
    (row,) = _rows(report, subject)
    assert (row["observations"], row["collectedFrom"]) == (41, (_at(0) + LAG).isoformat())


async def test_a_window_closed_inside_a_run_of_reads_cites_no_read_made_after_it(db, ledger) -> None:
    """Daily reads straight through the window's close: the span holds them all, and which came before `asOf` is
    not known any more. Read again later, the window says less than it did on the day rather than more — its first
    read only, its state to `asOf` less the limit — and cites no collection made after `asOf`."""
    from app.observations.ledger import SPAN_GAP_LIMIT

    subject = f"steady-{uuidlib.uuid4().hex[:8]}"
    for day in range(21):
        await _reports(db, ledger, subject, day)
    close = 20.5
    (during, during_tail) = _rows(await _report(db, ledger, to=close), subject)
    assert (during["observations"], during["to"], during["collectedTo"]) == (21, _at(20).isoformat(), (_at(20) + LAG).isoformat())

    for day in range(21, 41):
        await _reports(db, ledger, subject, day)
    later = await _report(db, ledger, to=close)
    (after, after_tail) = _rows(later, subject)
    assert all(r["collectedTo"] <= _at(close).isoformat() for r in later["rows"] if r.get("collectedTo"))
    first_read = (_at(0) + LAG).isoformat()
    assert (after["observations"], after["collectedFrom"], after["collectedTo"]) == (1, first_read, first_read)
    assert after["to"] == (_at(close) - SPAN_GAP_LIMIT).isoformat()
    assert after["seconds"] <= during["seconds"] and after_tail["seconds"] >= during_tail["seconds"]
    assert after_tail["state"] == "noObservation" and after_tail["to"] == _at(close).isoformat()


async def test_a_span_the_limit_does_not_bound_is_held_to_its_first_read(db, ledger) -> None:
    """The hold to `asOf` less the limit rests on the ledger splitting a span rather than let two of its reads sit
    further apart, and it splits only a computer span on device time. A span on our clock — the shape an earlier
    build left for every read without `general` — and a group's span bridge any silence, so a window closed inside
    one is held to its first read, the only read provably before `asOf`. A computer span on report time beside them
    is held to `asOf` less the limit."""
    from app.baseline.intervals import NOT_OBSERVED, OBSERVED, section_intervals
    from app.mdm.jamf.contract import GROUP_DEFINITION_SECTION, SUBJECT_COMPUTER_GROUP, canonicalize_smart_group
    from app.models.schema import ObservationSpan
    from app.observations.ledger import SPAN_GAP_LIMIT, record_observation

    connection, aperture_digest = ledger
    close = 20
    ours, reported = f"ours-{uuidlib.uuid4().hex[:8]}", f"reported-{uuidlib.uuid4().hex[:8]}"
    for subject, report_at, lag in ((ours, None, timedelta(0)), (reported, _at(40), LAG)):
        db.add(
            ObservationSpan(
                mdm_connection_id=connection.id,
                subject_kind="computer",
                subject_id=subject,
                contract_version="v0",
                aperture_digest=aperture_digest,
                head_digest=f"v0:head-{uuidlib.uuid4().hex[:12]}",
                section_digests={"security": "v0:sec-steady"},
                report_at=report_at,
                first_observed_at=_at(0),
                last_observed_at=_at(40),
                first_collected_at=_at(0) + lag,
                last_collected_at=_at(40) + lag,
                observation_count=30,
                last_trigger="sweep",
                is_current=True,
            )
        )
    await db.commit()
    group = canonicalize_smart_group({"id": uuidlib.uuid4().int % 10**9, "name": "Steady", "criteria": []})
    for day in range(41):  # our clock every day, and never split: a group has no device time
        await record_observation(
            db,
            connection_id=connection.id,
            observation=group,
            aperture_digest=aperture_digest,
            trigger="sweep",
            collected_at=_at(day),
        )
    await db.commit()

    def cover(result, subject):
        (found,) = [s.intervals for s in result.subjects if s.subject_id == subject]
        return [(i.state, i.starts_at, i.ends_at, i.observation_count, i.last_collected_at) for i in found]

    computers = await section_intervals(db, connection_id=connection.id, section="security", window_from=BASE, as_of=_at(close))
    assert cover(computers, ours) == [(OBSERVED, _at(0), _at(0), 1, _at(0)), (NOT_OBSERVED, _at(0), _at(close), 0, None)]
    held = _at(close) - SPAN_GAP_LIMIT
    first = _at(0) + LAG
    assert cover(computers, reported) == [(OBSERVED, _at(0), held, 1, first), (NOT_OBSERVED, held, _at(close), 0, None)]

    groups = await section_intervals(
        db,
        connection_id=connection.id,
        section=GROUP_DEFINITION_SECTION,
        window_from=BASE,
        as_of=_at(close),
        subject_kind=SUBJECT_COMPUTER_GROUP,
    )
    expected = [(OBSERVED, _at(0), _at(0), 1, _at(0)), (NOT_OBSERVED, _at(0), _at(close), 0, None)]
    assert cover(groups, group.subject_id) == expected


async def test_a_first_span_that_never_carried_the_section_measures_no_gap_back_to_the_opening(db, ledger) -> None:
    """A subject's first span has no read before it to measure a silence from. One that never carried the section
    reads to the query as continuing a stretch with no digest, and on a subject with no device time nothing else
    holds it back, so it must not take the days since the window opened for a gap inside its own stretch: they are
    the not-observed head, a row of their own."""
    from app.baseline.intervals import NOT_OBSERVED, OBSERVED, section_intervals
    from app.models.schema import ObservationSpan

    connection, aperture_digest = ledger
    subject = f"unread-{uuidlib.uuid4().hex[:8]}"
    db.add(
        ObservationSpan(
            mdm_connection_id=connection.id,
            subject_kind="computer",
            subject_id=subject,
            contract_version="v0",
            aperture_digest=aperture_digest,
            head_digest=f"v0:head-{uuidlib.uuid4().hex[:12]}",
            section_digests={"applications": "v0:app-steady"},
            first_observed_at=_at(10),
            last_observed_at=_at(12),
            first_collected_at=_at(10),
            last_collected_at=_at(12),
            observation_count=3,
            last_trigger="sweep",
            is_current=True,
        )
    )
    await db.commit()

    result = await section_intervals(db, connection_id=connection.id, section="security", window_from=BASE, as_of=_at(20))
    (cover,) = [s.intervals for s in result.subjects if s.subject_id == subject]
    assert [(i.state, i.starts_at, i.ends_at, i.longest_gap) for i in cover] == [
        (NOT_OBSERVED, _at(0), _at(10), 10 * DAY),
        (OBSERVED, _at(10), _at(12), timedelta(0)),
        (NOT_OBSERVED, _at(12), _at(20), 8 * DAY),
    ]
