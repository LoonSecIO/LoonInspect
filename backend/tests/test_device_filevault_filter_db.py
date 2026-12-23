"""The device list by FileVault state (#1169), as the `list_devices` tool asks the real route for it.

Three states and no guess: on, off, and not reported. Each Mac here differs in what its inventory
says of `disk_encryption.fileVault2Enabled`, the one field the filter reads. Gated on RUN_DB_TESTS.
"""

# ruff: noqa: F811 — imported fixtures are injected by pytest.
from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete

from app.agent.answer import ToolResult, check_answer
from app.agent.bridge import ToolBridge
from app.ai.adapters import ToolCall
from app.mcp.dispatch import APIError
from app.mcp.tools import TOOLS
from app.mdm.jamf.contract import canonicalize_computer
from app.models.schema import Device, MdmConnection, SubjectDeparture
from app.observations.ledger import record_observation
from tests.agent import fleet
from tests.agent.test_agent_bridge_db import made_up  # noqa: F401
from tests.test_patching_policy_db import accounts, admin, viewer  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

STATES = ("on", "off", "not_reported")
# What each Mac's inventory said of FileVault, oldest report first. None is a null, "no section" a
# report without the disk section, and a Mac with no report has never been read.
SAID: dict[str, list[Any]] = {
    "on": [True],
    "off": [False],
    "null": [None],
    "no-section": ["no section"],
    "never-read": [],
    "turned-on": [False, True],
    "off-then-null": [False, None],
}
ON, OFF = {"on", "turned-on", "elsewhere"}, {"off"}
NOT_REPORTED = {"null", "no-section", "never-read", "off-then-null"}


def _asks(browser: httpx.AsyncClient):
    """The API as the person signed in on this browser reads it, for a tool."""

    async def request(method: str, path: str, *, params=None, json=None) -> Any:
        answer = await browser.request(method, path, params=params)
        if answer.status_code != 200:
            raise APIError(answer.status_code, answer.text)
        return answer.json()

    return request


def _report(subject: str, said: Any, at: datetime):
    """A computer as Jamf returns it. The person's own account is always FileVault-enabled: that is
    another field, and it is not the Mac's state."""
    record: dict[str, Any] = {
        "id": subject,
        "general": {"reportDate": at.isoformat()},
        "localUserAccounts": [{"uid": "501", "username": "ada", "fileVault2Enabled": True}],
    }
    if said == "no section":
        return canonicalize_computer(record, ["general", "local_user_accounts"])
    record["diskEncryption"] = {"fileVault2Enabled": said, "fileVault2EligibilityMessage": "Eligible"}
    return canonicalize_computer(record, ["general", "local_user_accounts", "disk_encryption"])


@pytest_asyncio.fixture(loop_scope="session")
async def macs(db):
    """One Mac for each entry of SAID, a Mac that left the fleet with FileVault off, an iPad with the
    id of the Mac that is off, and a Mac with that same id on another connection, which is on."""
    now, tag = datetime.now(UTC), f"fv-{uuid.uuid4().hex[:8]}"
    home, other = (
        MdmConnection(name=f"{tag}-{name}", provider="jamf", base_url=f"https://{name}.example.invalid", is_active=False)
        for name in ("home", "other")
    )
    db.add_all([home, other])
    await db.flush()
    connections = [home.id, other.id]

    def device(name: str, subject: str, connection: int, platform: str = "macos") -> Device:
        return Device(
            mdm_connection_id=connection,
            mdm_provider="jamf",
            external_id=subject,
            platform=platform,
            serial_number=f"{tag}-{name}-serial",
            hostname=f"{tag}-{name}",
            managed=name != "null",
        )

    async def observe(connection: int, subject: str, reports: list[Any]) -> None:
        for index, said in enumerate(reports):
            at = now - timedelta(days=len(reports) - index)
            await record_observation(
                db,
                connection_id=connection,
                observation=_report(subject, said, at),
                aperture_digest="fixture",
                trigger="sweep",
                collected_at=at,
            )

    ids = {name: str(number) for number, name in enumerate([*SAID, "departed"], start=1)}
    try:
        db.add_all([device(name, subject, home.id) for name, subject in ids.items()])
        db.add_all([device("ipad", ids["off"], home.id, "ipados"), device("elsewhere", ids["off"], other.id)])
        for name, reports in SAID.items():
            await observe(home.id, ids[name], reports)
        await observe(home.id, ids["departed"], [False])
        await observe(other.id, ids["off"], [True])
        gone = now - timedelta(days=30)
        db.add(SubjectDeparture(mdm_connection_id=home.id, subject_kind="computer", subject_id=ids["departed"], departed_at=gone))
        await db.commit()
        yield SimpleNamespace(tag=tag, home=home.id, other=other.id)
    finally:
        await db.rollback()
        await db.execute(delete(Device).where(Device.mdm_connection_id.in_(connections)))
        await db.execute(delete(MdmConnection).where(MdmConnection.id.in_(connections)))
        await db.commit()


async def _list(browser: httpx.AsyncClient, macs: SimpleNamespace, **arguments: Any) -> tuple[set[str], dict[str, Any]]:
    """The names of this test's own Macs a call lists, and the whole answer."""
    data = await TOOLS["list_devices"].execute({"q": macs.tag, **arguments}, _asks(browser))
    return {row["hostname"].removeprefix(f"{macs.tag}-") for row in data["items"]}, data


async def test_each_state_lists_the_macs_that_report_it_and_a_mac_is_in_one_list_only(viewer, macs) -> None:
    listed = {}
    for state, expected in zip(STATES, (ON, OFF, NOT_REPORTED), strict=True):
        listed[state], data = await _list(viewer, macs, filevault=state)
        assert listed[state] == expected, state
        assert data["total"] == len(expected), state
    everyone, whole = await _list(viewer, macs)
    assert set().union(*listed.values()) == everyone - {"ipad"} and whole["total"] == len(everyone)
    assert sum(map(len, listed.values())) == whole["total"] - 1, "no Mac is in two lists, and none is in no list"


async def test_a_list_of_on_or_off_counts_the_macs_it_leaves_out_under_the_same_filters(viewer, macs) -> None:
    for state in ("on", "off"):
        _, data = await _list(viewer, macs, filevault=state)
        assert data["fileVaultNotReported"] == len(NOT_REPORTED), state
    _, unfiltered = await _list(viewer, macs)
    _, missing = await _list(viewer, macs, filevault="not_reported")
    assert "fileVaultNotReported" not in unfiltered and "fileVaultNotReported" not in missing

    # Narrowed to a connection where every Mac reports it, none is off and none is left out.
    names, data = await _list(viewer, macs, filevault="off", connection_id=macs.other)
    assert (names, data["total"], data["fileVaultNotReported"]) == (set(), 0, 0)
    # Narrowed to the one unmanaged Mac, none is off, and the answer says that Mac did not report it.
    names, data = await _list(viewer, macs, filevault="off", managed=False)
    assert (names, data["total"], data["fileVaultNotReported"]) == (set(), 0, 1)


async def test_a_page_of_the_list_keeps_the_whole_total_and_the_whole_count(viewer, macs) -> None:
    seen: set[str] = set()
    for page in range(1, len(ON) + 1):
        names, data = await _list(viewer, macs, filevault="on", page=page, page_size=1)
        assert (len(names), data["page"], data["pageSize"]) == (1, page, 1)
        assert (data["total"], data["fileVaultNotReported"]) == (len(ON), len(NOT_REPORTED))
        seen |= names
    assert seen == ON


async def test_a_mac_that_left_the_fleet_is_in_no_state_and_asking_for_both_is_refused(viewer, macs) -> None:
    departed, _ = await _list(viewer, macs, include_departed=True)
    assert "departed" in departed, "the list itself has it, and its last report said off"
    outcome = await ToolBridge(_asks(viewer)).call(
        ToolCall("call_1", "list_devices", json.dumps({"filevault": "off", "include_departed": True}))
    )
    assert (outcome.ok, outcome.reason) == (False, "invalid_arguments")
    (problem,) = outcome.data["problems"]
    assert "filevault finds current Macs only. Leave include_departed out." in problem["problem"]


async def test_one_look_up_answers_ask_and_the_answer_check_writes_it(made_up) -> None:
    """The question Ask could not answer on this fleet of 24 within its 16 tool calls, by one call,
    for a person who may read devices and little else."""
    for person in (made_up.operator, made_up.viewer):
        outcome = await ToolBridge(person).call(ToolCall("call_1", "list_devices", '{"filevault": "off"}'))
        assert outcome.ok and [row["hostname"] for row in outcome.data["items"]] == list(fleet.FILEVAULT_OFF)
        assert (outcome.data["total"], outcome.data["fileVaultNotReported"]) == (1, 0)
        (name,) = fleet.FILEVAULT_OFF
        facts = [
            {"kind": "value", "cites": {"call": 1, "record": name, "field": "hostname"}, "says": name},
            {"kind": "count", "cites": {"call": 1, "field": "total"}, "says": "1"},
        ]
        result = ToolResult(call=1, tool=outcome.tool, arguments=outcome.ran, ok=True, result=outcome.data)
        checked = check_answer(json.dumps({"facts": facts, "likely_cause": None}), [result])
        assert checked.outcome == "answered", checked.refusal
        assert [fact.text for fact in checked.facts] == [f"{name}: hostname is {name}", "list_devices (call 1): total 1"]
        assert all('"filevault": "off"' in fact.source for fact in checked.facts), "the reader sees which list was counted"
