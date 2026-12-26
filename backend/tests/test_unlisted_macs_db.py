"""A Mac Jamf's pages did not name is asked for by its Jamf ID before it may depart (#1345).

`computers-inventory` is paged by position, so a computer deleted from a page already read moves
every later row up by one and a computer that is still there lands on no page. Only Jamf's own 404
on that computer says it is gone.

Gated on RUN_DB_TESTS like the other database-backed suites.
"""

from __future__ import annotations

import asyncio
import os
import random
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from app.core.runs import TRIGGER_SWEEP  # noqa: E402
from tests.jamf_fake import FakeJamf  # noqa: E402
from tests.test_departure_db import COMPUTER, _departures, _events, _high_water, connection  # noqa: E402, F401

_ROOT = Path(__file__).resolve().parents[2]
RUNBOOK, INVENTORY, CENSUS = (
    " ".join((_ROOT / path).read_text(encoding="utf-8").split())
    for path in ("docs/troubleshooting.md", "backend/app/mdm/jamf/inventory.py", "backend/app/mdm/census.py")
)
DETAIL = "GET /api/v4/computers-inventory-detail/"


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def no_catalog_rows_left(db, connection):  # noqa: F811
    """`app_catalog` is not the connection's, so its teardown leaves the rows these sweeps made for the fixture Macs'
    apps, and a later file that judges the same builds finds them already judged."""
    from app.models.schema import AppCatalogEntry, Device, InstalledApp

    connection_id = connection.id
    yield
    await db.rollback()
    devices = select(Device.id).where(Device.mdm_connection_id == connection_id)
    builds = select(InstalledApp.version_hash).where(InstalledApp.device_id.in_(devices))
    await db.execute(delete(AppCatalogEntry).where(AppCatalogEntry.version_hash.in_(builds)))
    await db.commit()


async def _sweep(db, connection):  # noqa: F811
    from app.mdm.collections import run_enabled_collections

    return await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)


async def _departed(db, connection_id: int) -> list[str]:
    return [row.subject_id for row in await _departures(db, connection_id, COMPUTER)]


def _asked(jamf: FakeJamf) -> list[str]:
    """The Jamf ID of every computer read on its own since the last call."""
    asked = [request.removeprefix(DETAIL) for request in jamf.requests if request.startswith(DETAIL)]
    jamf.requests.clear()
    return asked


async def _lines(db, connection_id: int) -> list:
    """The newest run's log."""
    from app.models.schema import Run, RunLogLine

    newest = select(Run.id).where(Run.mdm_connection_id == connection_id).order_by(Run.started_at.desc()).limit(1)
    query = select(RunLogLine).where(RunLogLine.run_id == newest.scalar_subquery()).order_by(RunLogLine.id)
    return list((await db.scalars(query)).all())


async def _line(db, connection_id: int, phrase: str):
    (line,) = [line for line in await _lines(db, connection_id) if phrase in line.message]
    return line


async def test_a_mac_the_pages_skipped_is_read_by_id_and_does_not_depart(db, jamf: FakeJamf, connection) -> None:  # noqa: F811
    """Three pages of two. The second computer of page 0 is deleted once that page is answered, so
    the first computer of page 1 moves onto page 0, which is not read again."""
    jamf.seed(4)
    skipped, deleted = jamf._extra[0]["id"], jamf.synthetic["id"]
    connection.sweep_page_size = 2
    await db.commit()
    assert (await _sweep(db, connection)).ok
    assert _asked(jamf) == [], "a sweep whose pages named every Mac asks for none of them again"

    mark = await _high_water(db)
    jamf.delete_after_first_page = {deleted}
    result = await _sweep(db, connection)
    assert result.ok and skipped in [computer["id"] for computer in jamf.computers]
    assert await _departed(db, connection.id) == [], "the skipped Mac is still in Jamf"
    assert [event.payload["deviceMeta"]["jamfProID"] for event in await _events(db, mark, "subject.departure")] == []
    assert _asked(jamf) == [skipped] and result.devices_processed == 6, "it was read, not only counted present"
    line = await _line(db, connection.id, "inventory pages did not name 1 Mac on record")
    assert line.level == "info" and line.fields | {"gone": 0, "present": 1, "failed": 0, "notAsked": 0} == line.fields
    assert (await _line(db, connection.id, "device census: ")).fields["unconfirmed"] == 0

    # The one that was deleted was on page 0 before it went, so the next sweep is the one that misses it.
    assert (await _sweep(db, connection)).ok
    assert _asked(jamf) == [deleted]
    assert await _departed(db, connection.id) == [deleted]
    (event,) = await _events(db, mark, "subject.departure")
    assert event.payload["deviceMeta"]["jamfProID"] == deleted and event.payload["state"] == "departed"
    assert await _events(db, mark, "subject.returned") == []

    # Gone is asked once: an open departure is not asked about on every sweep of its tail.
    assert (await _sweep(db, connection)).ok
    assert _asked(jamf) == []


# What Jamf can answer that is not a 404. A 200 from the fake's `transient` carries no computer, and a 502 outlasts the
# client's three retries.
@pytest.mark.parametrize(
    ("answers", "why"),
    [
        ([500], "could not answer the read of this computer (500)"),
        ([403], "the connection's API Role needs Read Computers"),
        ([401, 401], "although it accepted the sign-in"),
        ([200], "invalid inventory for the requested computer"),
        ([502] * 4, "could not answer the read of this computer (502)"),
    ],
)
async def test_an_answer_that_is_not_a_404_departs_nobody(
    db,
    jamf: FakeJamf,
    connection,  # noqa: F811
    monkeypatch,
    answers,
    why,
) -> None:
    from app.mdm.jamf.client import JamfClient

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(JamfClient, "_sleep", staticmethod(no_wait))
    jamf.seed(1)
    deleted = jamf._extra[0]["id"]
    assert (await _sweep(db, connection)).ok

    jamf.deleted = {deleted}
    jamf.transient = [(f"detail/{deleted}", status, {}) for status in answers]
    assert (await _sweep(db, connection)).ok, "one computer that cannot be checked does not fail the sweep"
    assert jamf.transient == [] and await _departed(db, connection.id) == []
    line = await _line(db, connection.id, "Could not be checked: 1 Mac")
    assert line.level == "warning" and why in line.message and f"Jamf ID {deleted}" in line.message
    census = await _line(db, connection.id, "device census: ")
    assert "1 Mac on record that Jamf neither returned nor said are gone counted as present, not departed" in census.message
    assert census.fields["unconfirmed"] == 1 and census.fields["departed"] == 0

    # Jamf answers again, and the Mac it says is gone departs.
    assert (await _sweep(db, connection)).ok
    assert await _departed(db, connection.id) == [deleted]


async def test_a_refused_sign_in_fails_the_sweep_and_departs_nobody(db, jamf: FakeJamf, connection) -> None:  # noqa: F811
    """A token refused while a Mac is asked for is the connection's failure, as it is on any page, and
    a sweep that failed takes no census."""
    jamf.seed(1)
    deleted = jamf._extra[0]["id"]
    assert (await _sweep(db, connection)).ok
    jamf.deleted = {deleted}
    _asked(jamf)

    def refuse_the_next_sign_in(request):
        response = handler(request)
        if request.url.path.endswith(deleted):
            jamf.transient = [("/api/oauth/token", 401, {})]
        return response

    handler, jamf.handler = jamf.handler, refuse_the_next_sign_in
    jamf.transient = [(f"detail/{deleted}", 401, {})]
    assert not (await _sweep(db, connection)).ok
    assert _asked(jamf) == [deleted] and await _departed(db, connection.id) == []


async def test_a_mass_deletion_is_asked_for_in_bounded_steps_and_says_so(
    db,
    jamf: FakeJamf,
    connection,  # noqa: F811
    monkeypatch,
) -> None:
    from app.mdm.jamf import inventory

    beats, beat = [], inventory.beat

    async def counted(session, run) -> None:
        beats.append(run.id)
        await beat(session, run)

    monkeypatch.setattr(inventory, "UNLISTED_ASKED_AT_MOST", 2)
    monkeypatch.setattr(inventory, "beat", counted)
    jamf.seed(8)
    gone = sorted(computer["id"] for computer in jamf._extra[:5])
    assert (await _sweep(db, connection)).ok
    _asked(jamf)
    jamf.deleted = set(gone)

    asked = []
    for left in (3, 1):
        assert (await _sweep(db, connection)).ok
        asked += _asked(jamf)
        assert len(asked) == len(gone) - left
        assert sorted(await _departed(db, connection.id)) == sorted(asked), "a 404 departs a Mac; not having asked does not"
        line = await _line(db, connection.id, f"Not asked for: {left} Mac")
        assert line.level == "warning" and line.fields["notAsked"] == left
        assert "because a sweep asks for at most 2. Counted as present, not departed." in line.message
        assert (await _line(db, connection.id, "device census: ")).fields["unconfirmed"] == left

    assert (await _sweep(db, connection)).ok
    assert sorted(await _departed(db, connection.id)) == gone
    assert len(beats) == len(gone), "a long run of 404s yields no record, so each ask keeps the run alive itself"
    assert not [line for line in await _lines(db, connection.id) if "Not asked for" in line.message]


async def test_a_jamf_that_stops_answering_is_not_asked_for_every_mac(
    db,
    jamf: FakeJamf,
    connection,  # noqa: F811
    monkeypatch,
) -> None:
    from app.mdm.jamf import inventory
    from app.mdm.jamf.inventory import UNLISTED_FAILURES_IN_A_ROW

    # This test is about which failures follow each other, so it asks in the order the IDs sort.
    monkeypatch.setattr(inventory, "random", SimpleNamespace(sample=lambda missing, count: missing[:count]))
    jamf.seed(8)
    gone = sorted(computer["id"] for computer in jamf._extra[:5])
    assert (await _sweep(db, connection)).ok
    _asked(jamf)
    jamf.deleted = set(gone)
    # One answer between failures starts the count again: two fail, one is a 404, then three fail.
    jamf.transient = [(f"detail/{jamf_id}", 500, {}) for jamf_id in (*gone[:2], *gone[3:])]
    assert (await _sweep(db, connection)).ok
    assert _asked(jamf) == gone, "never three in a row, so every one was asked for"
    assert await _departed(db, connection.id) == [gone[2]]

    jamf.transient = [("computers-inventory-detail", 500, {})] * UNLISTED_FAILURES_IN_A_ROW
    assert (await _sweep(db, connection)).ok
    assert len(_asked(jamf)) == UNLISTED_FAILURES_IN_A_ROW < len(gone) - 1
    assert await _departed(db, connection.id) == [gone[2]]
    line = await _line(db, connection.id, "Not asked for: 1 Mac that")
    assert "because it stopped after 3 reads in a row had no usable answer" in line.message


async def test_computers_jamf_always_fails_on_do_not_hold_back_the_rest(
    db,
    jamf: FakeJamf,
    connection,  # noqa: F811
    monkeypatch,
) -> None:
    """Enough computers to end the asking fail on every sweep, and their Jamf IDs sort first. Asked in that order each
    time, the deleted Mac behind them would never be asked for and would stay listed for good."""
    from app.mdm.jamf import inventory

    jamf.seed(12)
    missing = sorted(computer["id"] for computer in jamf._extra[:6])
    failing, deleted = missing[:-1], missing[-1]
    assert len(failing) > inventory.UNLISTED_FAILURES_IN_A_ROW
    assert (await _sweep(db, connection)).ok
    jamf.deleted = set(missing)
    _asked(jamf)
    monkeypatch.setattr(inventory, "random", random.Random(0))

    for _ in range(12):
        jamf.transient = [(f"detail/{jamf_id}", 500, {}) for jamf_id in failing]
        assert (await _sweep(db, connection)).ok
        assert _asked(jamf), "the census judged this sweep, so it asked"
        if departed := await _departed(db, connection.id):
            break
    assert departed == [deleted], "and not one of those that Jamf never answered for"


async def test_a_sweep_that_judges_nobody_asks_for_nobody(db, jamf: FakeJamf, connection) -> None:  # noqa: F811
    """A selector's sweep takes no census, and a listing the breaker refuses departs nobody whatever Jamf would say."""
    from app.mdm.service import sweep_jamf_connection

    jamf.seed(10)
    assert (await _sweep(db, connection)).ok
    _asked(jamf)
    jamf.deleted = {jamf._extra[0]["id"]}
    scoped = await sweep_jamf_connection(db, connection, trigger="sweep", selector="general.remoteManagement.managed==true")
    assert scoped.ok and _asked(jamf) == []

    jamf.deleted = {computer["id"] for computer in jamf._extra[:8]}
    assert (await _sweep(db, connection)).ok
    assert _asked(jamf) == [] and await _departed(db, connection.id) == []
    assert await _line(db, connection.id, "device census refused: only 4 of 12 Macs came back")


async def test_a_mac_a_webhook_records_after_the_last_page_does_not_depart(
    db,
    jamf: FakeJamf,
    connection,  # noqa: F811
    monkeypatch,
) -> None:
    """It enrolled after the page it would have been on, so it is on record and on no page."""
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.mdm import service
    from app.models.schema import MdmConnection

    assert (await _sweep(db, connection)).ok
    _asked(jamf)
    connection_id, ingest = connection.id, service.ingest_computer

    async def by_webhook(jamf_id: str) -> None:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
            payload = {"webhook": {"webhookEvent": "ComputerAdded"}, "event": {"jssID": jamf_id}}
            assert await service.ingest_webhook(session, await session.get(MdmConnection, connection_id), payload)

    async def enrol_during_the_first_ingest(*args, **kwargs):
        if not jamf._extra:
            jamf.seed(1)
            await asyncio.create_task(by_webhook(jamf._extra[0]["id"]))
        return await ingest(*args, **kwargs)

    monkeypatch.setattr(service, "ingest_computer", enrol_during_the_first_ingest)
    assert (await _sweep(db, connection)).ok
    enrolled = jamf._extra[0]["id"]
    assert await _departed(db, connection.id) == []
    assert _asked(jamf) == [enrolled, enrolled], "read once for the webhook and once for the sweep"


async def test_only_the_macs_jamf_said_are_gone_depart(db, jamf: FakeJamf, connection) -> None:  # noqa: F811
    """A Mac recorded later still, once the sweep has done its asking, is absent and nobody asked about it."""
    from app.observations.departure import absent_from, reconcile_census

    jamf.seed(2)
    late, deleted = (computer["id"] for computer in jamf._extra)
    assert (await _sweep(db, connection)).ok
    census = {"connection_id": connection.id, "subject_kind": COMPUTER}
    listed = [jamf.real["id"], jamf.synthetic["id"]]
    assert await absent_from(db, **census, listed=listed) == sorted([late, deleted])
    verdict = await reconcile_census(db, **census, observed_ids=listed, at=datetime.now(UTC), confirmed_gone={deleted})
    assert [row.subject_id for row in verdict.departed] == [deleted] and verdict.unconfirmed == 1
    await db.rollback()


async def test_the_runbook_quotes_the_lines_a_run_writes() -> None:
    for phrase in (
        "Jamf's inventory pages did not name",
        "Could not be checked:",
        "Not asked for:",
        "a sweep asks for at most",
    ):
        assert phrase in INVENTORY and phrase in RUNBOOK, phrase
    # The census names the MDM the sweep read (#1228); the runbook's path is Jamf's.
    phrase = "on record that {mdm} neither returned nor said are gone counted as present, not departed"
    assert phrase in CENSUS and phrase.replace("{mdm}", "Jamf") in RUNBOOK
