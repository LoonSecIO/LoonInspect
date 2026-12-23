"""One Mac on two Jamf servers (#1244), on test_jamf_baseline_db.py's harness: what one server says of a computer never
reaches the other connection's record of it, though both know it by the same Jamf ID, serial number and UDID."""

from __future__ import annotations

import json
import os

import pytest
from sqlalchemy import select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from app.models.schema import SubjectDeparture  # noqa: E402
from tests.test_jamf_baseline_db import baseline  # noqa: E402, F401 - the fixture: servers, connections, purge


async def test_a_mac_that_leaves_one_server_stays_on_the_other_and_returns_only_where_it_left(baseline) -> None:  # noqa: F811
    async def departures() -> list[tuple[str, str, bool]]:
        rows = await baseline.db.scalars(
            select(SubjectDeparture)
            .where(SubjectDeparture.mdm_connection_id.in_(baseline.label))
            .execution_options(populate_existing=True)
        )
        return [(baseline.label[row.mdm_connection_id], row.subject_id, row.returned_at is not None) for row in rows]

    a, b = baseline.servers["A"], baseline.servers["B"]
    twin = json.dumps(a.macs[0])
    b.macs = [json.loads(twin)]
    await baseline.sweep("A", "B")
    held = await baseline.state()
    assert sorted(row["device"] for row in held["device"].values()) == ["A:1", "A:2", "B:1"]

    del a.macs[0]
    await baseline.sweep("A", "B")
    assert await departures() == [("A", "1", False)]
    after = await baseline.state()
    assert [kind for kind in ("change", "history", "device") if after[kind] != held[kind]] == []  # its apps kept on both

    a.macs.append(json.loads(twin) | {"id": "9"})
    await baseline.sweep("B")
    assert await departures() == [("A", "1", False)]  # B still names that serial and UDID, and it closes nothing on A
    await baseline.sweep("A")
    assert await departures() == [("A", "9", True)]  # the row closes under the id the Mac came back with
    after = await baseline.state()
    assert {key: row for key, row in after["device"].items() if key in held["device"]} == held["device"]
