"""A viewer's list filters cost in proportion to what they ask for.

The devices list's *OS version matches regex* is matched by Postgres, under the statement time
limit the device scope's regex rules use, and never by Python's `re` on the event loop, where a
pattern that backtracks holds every other request, the scheduler and SIEM delivery with it.
Every free-text filter of the devices list and its export, the change feed and the Jamf Patch
titles is bounded at 255 characters, the bound the MCP tools' text arguments carry.
"""

import asyncio
import csv
import json
import os
import time
from contextlib import asynccontextmanager
from io import StringIO

import pytest
from sqlalchemy import text, update

from app.api import devices
from app.core import device_scope_queries
from app.core.device_scope_queries import OS_VERSION_REGEX_INVALID, REGEX_TIMEOUT
from app.models.schema import Device
from tests.patch_plan_fixtures import accounts, github, inventory, viewer  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]

# The longest the event loop may go without running anything else while one request is served.
STALL_BOUND_SECONDS = 0.5


@asynccontextmanager
async def _loop_watch():
    """Everything else the process does, stood in for by a coroutine that wants to run every
    10 ms. `stall["longest"]` is the longest it was kept waiting, in seconds."""
    stall = {"longest": 0.0}

    async def tick() -> None:
        last = time.perf_counter()
        while True:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            stall["longest"], last = max(stall["longest"], now - last), now

    ticker = asyncio.create_task(tick())
    await asyncio.sleep(0.05)
    try:
        yield stall
        await asyncio.sleep(0.05)
    finally:
        ticker.cancel()


def _by_pattern(source: int, pattern: str) -> dict[str, str | int]:
    return {"mdmConnectionId": source, "platform": "macos", "osVersionOperator": "regex", "osVersion": pattern}


async def test_an_os_version_pattern_is_matched_by_the_database_without_holding_the_event_loop(db, inventory, viewer):  # noqa: F811
    source, _, _ = inventory
    await db.execute(update(Device).where(Device.mdm_connection_id == source).values(os_version="15.6.1"))
    await db.execute(
        update(Device).where(Device.mdm_connection_id == source, Device.external_id == "2").values(os_version="14.7")
    )
    await db.commit()

    async def listed(pattern: str) -> tuple[list[str], int]:
        answer = await viewer.get("/api/devices", params=_by_pattern(source, pattern))
        assert answer.status_code == 200, answer.text
        return sorted(item["serialNumber"] for item in answer.json()["items"]), answer.json()["total"]

    assert await listed(r"^15\.6") == (["serial-1", "serial-3"], 2)
    assert await listed(r"^14\.") == (["serial-2"], 1)
    exported = await viewer.get("/api/devices/export.csv", params=_by_pattern(source, r"^15\.6"))
    assert exported.status_code == 200, exported.text
    assert sorted(row["Serial number"] for row in csv.DictReader(StringIO(exported.text))) == ["serial-1", "serial-3"]
    # A pattern whose backtracking doubles with every five more repetitions: about a second per
    # Mac on a backtracking engine, during which nothing else on the process runs.
    async with _loop_watch() as stall:
        assert await listed("(.?){45}x") == ([], 0)
    assert stall["longest"] < STALL_BOUND_SECONDS, (
        f"listing Macs by the OS version pattern (.?){{45}}x kept the event loop from running anything else"
        f" for {stall['longest']:.2f}s (bound {STALL_BOUND_SECONDS}s)"
    )


@pytest.mark.parametrize("route", ["/api/devices", "/api/devices/export.csv"])
async def test_an_invalid_os_version_pattern_is_refused_with_a_sentence_not_an_empty_list(inventory, viewer, route):  # noqa: F811
    source, _, _ = inventory
    scope = {"connectionId": source, "rules": [{"field": "ea", "key": "19", "operator": "matches_regex", "value": "^Pilot$"}]}
    # The sentence names the OS version even beside a scope regex, whose own refusal names an EA.
    for extra in ({}, {"deviceScope": json.dumps(scope)}):
        answer = await viewer.get(route, params={**_by_pattern(source, r"^15\.(6"), **extra})
        assert answer.status_code == 422, answer.text
        assert answer.json()["detail"] == OS_VERSION_REGEX_INVALID


async def test_an_os_version_pattern_past_the_time_limit_is_refused_and_the_limit_ends_with_the_request(
    inventory,  # noqa: F811
    viewer,  # noqa: F811
    monkeypatch,
):
    source, _, _ = inventory
    monkeypatch.setattr(device_scope_queries, "REGEX_STATEMENT_MS", 100)
    corpus = devices.earned_corpus

    async def slow_corpus(db):
        # A read of the selection that runs past the limit; Postgres stops a regex match the same way.
        await db.execute(text("SELECT pg_sleep(0.5)"))
        return await corpus(db)

    monkeypatch.setattr(devices, "earned_corpus", slow_corpus)
    answer = await viewer.get("/api/devices", params=_by_pattern(source, r"^15\."))
    assert answer.status_code == 408, answer.text
    assert answer.json()["detail"] == REGEX_TIMEOUT
    # The same slow read without a pattern is answered: the limit did not outlive its request.
    unbounded = await viewer.get("/api/devices", params={"mdmConnectionId": source, "osVersion": "15.6.1"})
    assert unbounded.status_code == 200, unbounded.text


SEARCHES = [
    *(("/api/devices", name) for name in ("q", "osVersion", "site", "building", "department")),
    *(("/api/devices/export.csv", name) for name in ("q", "osVersion")),
    *(("/api/changes", name) for name in ("q", "artifact", "version", "model", "osVersion", "user", "site", "department")),
    ("/api/jamf-patch/titles", "q"),
]
# Matched exactly or checked against a fixed vocabulary, and bounded all the same.
EXACT = [
    ("/api/changes", name)
    for name in (
        "subjectId",
        "subjectKind",
        "section",
        "level",
        "minLevel",
        "change",
        "trigger",
        "spanId",
        "fileVault",
        "managed",
    )
]


@pytest.mark.parametrize(("route", "name"), SEARCHES + EXACT)
async def test_a_free_text_filter_longer_than_255_characters_is_refused(viewer, route, name):  # noqa: F811
    answer = await viewer.get(route, params={name: "z" * 256})
    assert answer.status_code == 422, f"{route}?{name}=<256 characters> answered {answer.status_code}"
    (problem,) = answer.json()["detail"]
    assert problem["loc"] == ["query", name] and problem["ctx"] == {"max_length": 255}


@pytest.mark.parametrize(("route", "name"), SEARCHES)
async def test_a_search_of_255_characters_is_answered(viewer, route, name):  # noqa: F811
    answer = await viewer.get(route, params={name: "z" * 255})
    assert answer.status_code == 200, answer.text
