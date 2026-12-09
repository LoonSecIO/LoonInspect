"""A Mac whose values do not fit still records, and a Mac that still fails does not stop departures.

Against a real Postgres, through the real sweep and the suite's FakeJamf:

1. One fixture Mac reports an application version longer than `installed_apps` holds and another
   with no version at all. The Mac records — the first version shortened and marked, the second
   empty — and the sweep fails no device. Both used to fail that Mac on every sweep. So does an
   app two Jamf patch titles match, with its version null or missing, once the catalog is loaded:
   its patch answer carries both titles and no sentence, which the wire accepts.
2. A Mac whose ingest still fails (a department id longer than its column: ids are not cut) counts
   as present, so it does not depart, and the Mac deleted in Jamf beside it still does. Its run-log
   line names the value and the Mac instead of telling the operator to check database health.

The pure half is tests/test_fleet_strings.py. Gated on RUN_DB_TESTS like the other database suites.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.core.runs import TRIGGER_SWEEP
from app.mdm.jamf.contract import SHORTENED
from tests.jamf_fake import FakeJamf
from tests.test_departure_db import COMPUTER, _departures, connection  # noqa: F401
from tests.test_patch_matching_db import _forget_fixture_apps, catalog_rows  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def _forget_catalog_rows(db, connection):  # noqa: F811
    """Catalog rows outlive devices by design, and a shortened or empty version is a build no
    other suite expects to find: remove this connection's, as tests/test_patch_matching_db.py
    does for its own, before the connection's own teardown removes the devices."""
    connection_id = connection.id  # read now: the rollback below expires it
    yield
    from app.models.schema import AppCatalogEntry, Device, InstalledApp

    await db.rollback()
    device_ids = select(Device.id).where(Device.mdm_connection_id == connection_id)
    hashes = select(InstalledApp.version_hash).where(InstalledApp.device_id.in_(device_ids))
    await db.execute(delete(AppCatalogEntry).where(AppCatalogEntry.version_hash.in_(hashes)))
    await db.commit()


async def _lines(db, connection_id: int, message: str) -> list:
    from app.models.schema import Run, RunLogLine

    query = (
        select(RunLogLine)
        .join(Run, RunLogLine.run_id == Run.id)
        .where(Run.mdm_connection_id == connection_id, RunLogLine.message.like(f"{message}%"))
        .order_by(RunLogLine.id)
    )
    return list((await db.execute(query)).scalars().all())


async def test_a_version_too_long_and_a_null_one_record_the_mac_shortened_and_empty(db, jamf: FakeJamf, connection) -> None:  # noqa: F811
    from app.mdm import service
    from app.models.schema import Device, InstalledApp

    # Maps and Python Launcher: no Jamf patch title matches either, so what is judged here is the
    # value and nothing the patch catalog an earlier test loaded says about it.
    long_app, null_app = jamf.real["applications"][0], jamf.real["applications"][2]
    long_app["version"] = "9" * 70
    null_app["version"] = None

    result = await service.sweep_jamf_connection(db, connection, trigger="sweep")
    assert result.ok and result.devices_failed == 0, result

    rows = (
        await db.execute(
            select(InstalledApp.name, InstalledApp.version)
            .join(Device, Device.id == InstalledApp.device_id)
            .where(Device.mdm_connection_id == connection.id, Device.external_id == jamf.real["id"])
        )
    ).all()
    versions = dict(rows)
    assert len(rows) == len(jamf.real["applications"])
    assert versions[long_app["name"]] == "9" * 63 + SHORTENED
    assert versions[null_app["name"]] == ""


@pytest.mark.parametrize("absent", ["null", "missing"])
async def test_an_app_two_patch_titles_match_records_with_no_version(
    db,
    jamf: FakeJamf,
    connection,  # noqa: F811
    catalog_rows,  # noqa: F811
    absent: str,
) -> None:
    from app.mdm import service
    from app.mdm.patch.matching import cached_title_names
    from app.mdm.snapshot import patch_answer
    from app.models.schema import Device, InstalledApp

    camtasia = next(app for app in jamf.real["applications"] if app["bundleId"] == "com.techsmith.camtasia2022")
    if absent == "null":
        camtasia["version"] = None
    else:
        del camtasia["version"]
    await _forget_fixture_apps(db, jamf)

    result = await service.sweep_jamf_connection(db, connection, trigger="sweep")
    assert result.ok and result.devices_failed == 0, result

    row = (
        await db.execute(
            select(InstalledApp)
            .join(Device, Device.id == InstalledApp.device_id)
            .where(Device.mdm_connection_id == connection.id, Device.external_id == jamf.real["id"])
            .where(InstalledApp.bundle_id == camtasia["bundleId"])
        )
    ).scalar_one()
    assert row.version == "" and sorted(row.jamf_title_ids) == ["514", "608"]
    assert row.sentence_title_id is None and row.releases_missed is None and row.patch_available_since is None
    answer = patch_answer([row], cached_title_names())[(row.name, row.bundle_id, "")]
    assert answer.supported and answer.jamf_patch.reference_title_id in {"514", "608"}
    assert answer.jamf_patch.sentence_title_id is None


async def test_a_mac_that_fails_to_record_counts_as_present_and_a_deleted_one_still_departs(
    db,
    jamf: FakeJamf,
    connection,  # noqa: F811
) -> None:
    from app.mdm.collections import run_enabled_collections

    jamf.seed(1)
    (deleted,) = jamf._extra
    assert (await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)).ok

    jamf._extra = []
    jamf.real["userAndLocation"]["departmentId"] = "7" * 65
    for _ in range(2):
        result = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
        assert result.ok and result.devices_failed == 1, result

    departed = [row.subject_id for row in await _departures(db, connection.id, COMPUTER)]
    assert departed == [deleted["id"]], "the deleted Mac departs once; the Mac that failed to record does not"

    failed = (await _lines(db, connection.id, "device failed; sweep continues"))[-1]
    assert failed.fields["jamfId"] == jamf.real["id"]
    error = failed.fields["error"]
    assert f"Jamf computer ID {jamf.real['id']}" in error and "was not recorded" in error
    assert "the department it reports is longer than the 64 characters LoonInspect stores" in error
    assert "7" * 65 not in error and "Check database health" not in error

    census = (await _lines(db, connection.id, "device census: "))[-1]
    assert census.fields["devicesFailed"] == 1
    assert "1 Mac Jamf returned but this sweep failed to record counted as present" in census.message
    assert await _lines(db, connection.id, "device census not taken") == []
