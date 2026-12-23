"""One Mac on two Jamf servers (#1244, #1245), on test_jamf_baseline_db.py's harness: what one server says of a computer never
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
from tests.test_jamf_baseline_db import _mac, baseline  # noqa: E402, F401 - `baseline` is the fixture: servers, connections, purge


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


async def test_repeated_late_and_incomplete_events_stay_on_their_connection_and_add_no_change(baseline) -> None:  # noqa: F811
    """A and B know one Mac by the same ID, serial and UDID, and only A's Jamf sends events for it."""
    a, b = baseline.servers["A"], baseline.servers["B"]

    def twin(day: int, *apps: str) -> dict:
        return _mac("A", "1", day, *apps)

    a.macs, b.macs = [twin(2, "Editor 1.0", "Notes 2.3")], [twin(2, "Editor 1.0", "Notes 2.3")]
    await baseline.sweep("A", "B")

    async def held(key: str) -> dict[str, list]:
        """The rows that move only when the Mac does, and the change events queued for a SIEM."""
        state, sent = await baseline.state(), {"device.change", "device.inventory.changed"}
        events = [row for row in state["event"].values() if row["type"] in sent]
        return {
            "change": [row for row in state["change"].values() if row["connection"] == key],
            "history": [row for row in state["history"].values() if row["device"] == f"{key}:1"],
            "device": [row for row in state["device"].values() if row["device"] == f"{key}:1"],
            "event": [row for row in events if row["hec"][0]["source"] == f"jamf-{key.lower()}.example.com"],
        }

    async def spans_and_runs_of_b() -> list[dict]:
        state = await baseline.state()
        return [row for kind in ("span", "run") for row in state[kind].values() if row["connection"] == "B"]

    async def event(outcome: str) -> None:
        answer = [{"result": ["webhook", 200, {"status": "accepted", "outcome": outcome}]}]
        assert await baseline.webhook("A", 1) == answer

    on_b, kept_on_b = await held("B"), await spans_and_runs_of_b()
    assert on_b["device"] and on_b["history"] and [row["status"] for row in kept_on_b if "status" in row] == ["succeeded"]

    a.macs = [twin(3, "Editor 1.1", "Notes 2.3")]
    await event("changed")
    after_change = await held("A")
    assert [(row["change"], row["new_value"]["version"]) for row in after_change["change"]] == [("updated", "1.1")]
    assert {row["type"] for row in after_change["event"]} == {"device.change", "device.inventory.changed"}

    await event("repeat")  # Jamf sent it twice
    assert await held("A") == after_change

    a.macs = [twin(2, "Editor 1.0")]  # an older inventory, delivered late
    await event("stale")
    assert await held("A") == after_change

    a.macs = [twin(4) | {"applications": None}]  # newer, and answered without the app list
    await event("changed")
    incomplete = await held("A")
    assert (incomplete["change"], incomplete["event"]) == (after_change["change"], after_change["event"])
    assert incomplete["device"][0]["apps"] == after_change["device"][0]["apps"]
    assert (await held("B"), await spans_and_runs_of_b()) == (on_b, kept_on_b)
