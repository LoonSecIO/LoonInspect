"""A regex filter costs the database a bounded amount of memory, whatever the pattern.

Postgres compiles a caller's pattern before it matches anything, and the statement time limit
does not bound the memory that takes: sixteen viewers' requests with `((.?){40}){40}` took the
database's memory several times over. So a pattern is counted first (`app.core.regex_cost`) and
one over the limit is refused before Postgres sees it, on the devices list's *OS version matches
regex* and on a device scope's EA regex rules alike. The patterns that pass compile one at a
time, and the OS version pattern is matched in one statement of the request, so the time limit
can no longer stop that match after the export has begun to stream.
"""

import asyncio
import csv
import json
import os
import time
from io import StringIO

import pytest
from fastapi import HTTPException
from sqlalchemy import event, update

from app.core import device_scope_queries
from app.core.database import engine
from app.core.device_scope_queries import (
    REGEX_BUSY,
    REGEX_SYNTAX_REFUSED,
    REGEX_TOO_COSTLY,
    prepare_scope,
    prepare_version_regex,
)
from app.models.schema import Device
from app.schemas.patch_plans import DeviceScope
from tests.patch_plan_fixtures import accounts, github, inventory, viewer  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]

ROUTES = ["/api/devices", "/api/devices/export.csv"]
# Each asked one backend for 40 to 150 MB when Postgres compiled it. The fourth has no counted
# repeat; the fifth ends in text that is a repeat of none only if U+0660 is read as a digit; the
# last is built before its `{0}` drops it.
COSTLY = [
    "((.?){35}){35}",
    "((.?){40}){40}",
    "^((.?){30}){30}$",
    r"\ya?" * 17,
    "((.?){30}){30}{\u0660}",
    r"((([\w]{255}){2,5}){255}){0}",
]


def _by_pattern(source: int, pattern: str) -> dict[str, str | int]:
    return {"mdmConnectionId": source, "platform": "macos", "osVersionOperator": "regex", "osVersion": pattern}


def _by_ea(source: int, pattern: str, operator: str = "matches_regex") -> dict[str, str]:
    scope = {"connectionId": source, "rules": [{"field": "ea", "key": "19", "operator": operator, "value": pattern}]}
    return {"deviceScope": json.dumps(scope)}


@pytest.fixture
def no_compile(monkeypatch):
    """Fail the test if a pattern reaches Postgres at all."""

    async def reached(db, patterns, flags=None):
        raise AssertionError(f"Postgres was asked to compile {list(patterns)}")

    monkeypatch.setattr(device_scope_queries, "_compile_in_turn", reached)


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("pattern", COSTLY)
async def test_an_os_version_pattern_too_costly_to_compile_is_refused_before_postgres_sees_it(
    inventory,  # noqa: F811
    viewer,  # noqa: F811
    no_compile,
    route,
    pattern,
):
    source, _, _ = inventory
    answer = await viewer.get(route, params=_by_pattern(source, pattern))
    assert answer.status_code == 422, answer.text
    assert answer.json()["detail"] == REGEX_TOO_COSTLY.format(subject="OS version")


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("operator", ["matches_regex", "does_not_match_regex"])
async def test_an_ea_pattern_too_costly_to_compile_is_refused_before_postgres_sees_it(
    inventory,  # noqa: F811
    viewer,  # noqa: F811
    no_compile,
    route,
    operator,
):
    source, _, _ = inventory
    for pattern in COSTLY:
        answer = await viewer.get(route, params=_by_ea(source, pattern, operator))
        assert answer.status_code == 422, answer.text
        assert answer.json()["detail"] == REGEX_TOO_COSTLY.format(subject="EA")


async def test_every_route_that_takes_a_device_scope_refuses_a_costly_ea_pattern_through_one_check(db, no_compile):
    # `prepare_scope` is the one place a scope's patterns are read, for the list, the export, the
    # catalog, the plans and Explain. The costly rule is refused wherever it sits in the scope.
    costly = {"field": "ea", "key": "19", "operator": "matches_regex", "value": "((.?){40}){40}"}
    fine = {"field": "ea", "key": "19", "operator": "matches_regex", "value": "^Pilot$"}
    for rules in ([costly], [fine, {"match": "any", "rules": [fine, {"match": "all", "rules": [costly]}]}]):
        with pytest.raises(HTTPException) as refused:
            await prepare_scope(db, DeviceScope(rules=rules))
        assert refused.value.status_code == 422
        assert refused.value.detail == REGEX_TOO_COSTLY.format(subject="EA")
    await db.rollback()


@pytest.mark.parametrize("pattern", ["***=15.6", "(?x) ^15 \\. 6", "(?q)15.6"])
async def test_a_pattern_that_changes_its_own_syntax_is_refused_with_a_sentence(inventory, viewer, no_compile, pattern):  # noqa: F811
    source, _, _ = inventory
    for params, subject in ((_by_pattern(source, pattern), "OS version"), (_by_ea(source, pattern), "EA")):
        answer = await viewer.get("/api/devices", params=params)
        assert answer.status_code == 422, answer.text
        assert answer.json()["detail"] == REGEX_SYNTAX_REFUSED.format(subject=subject)


async def test_ordinary_patterns_still_select_by_os_version_on_the_list_and_the_export(db, inventory, viewer):  # noqa: F811
    source, _, _ = inventory
    for external_id, version in (("1", "15.6.1"), ("2", "14.7"), ("3", "15.7 Beta"), ("4", "15.6.1")):
        await db.execute(
            update(Device).where(Device.mdm_connection_id == source, Device.external_id == external_id).values(os_version=version)
        )
    await db.commit()

    async def selected(pattern: str) -> list[str]:
        listed = await viewer.get("/api/devices", params=_by_pattern(source, pattern))
        assert listed.status_code == 200, listed.text
        serials = sorted(item["serialNumber"] for item in listed.json()["items"])
        assert listed.json()["total"] == len(serials)
        exported = await viewer.get("/api/devices/export.csv", params=_by_pattern(source, pattern))
        assert exported.status_code == 200, exported.text
        assert sorted(row["Serial number"] for row in csv.DictReader(StringIO(exported.text))) == serials
        return serials

    assert await selected(r"^15\.6") == ["serial-1"]
    assert await selected(r"^1[34]\.") == ["serial-2"]
    assert await selected(r"^15\.[0-6](\.\d+)?$") == ["serial-1"]
    assert await selected(r"\d{1,3}") == ["serial-1", "serial-2", "serial-3"]
    # Case-sensitive, and a pattern no reported version matches is an empty list, not a refusal.
    assert await selected("Beta") == ["serial-3"]
    assert await selected("beta") == []
    assert await selected("(?i)BETA$") == ["serial-3"]
    assert await selected(r"^16\.") == []
    # The Mac that left the fleet reports 15.6.1 too, and is listed only when asked for.
    departed = await viewer.get("/api/devices", params={**_by_pattern(source, r"^15\.6"), "includeDeparted": "true"})
    assert sorted(item["serialNumber"] for item in departed.json()["items"]) == ["serial-1", "serial-4"]


@pytest.mark.parametrize("route", ROUTES)
async def test_the_os_version_pattern_is_matched_in_one_statement_of_the_request(inventory, viewer, route):  # noqa: F811
    source, _, _ = inventory
    matching = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if " ~ " in statement:
            matching.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        answer = await viewer.get(route, params=_by_pattern(source, r"^15\."))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)
    assert answer.status_code == 200, answer.text
    # The compile against an empty string, then the one match over the versions reported. The
    # count, the page and both passes of the export select by the versions that matched.
    assert len(matching) == 2, matching
    assert [("devices" in statement, "DISTINCT" in statement) for statement in matching] == [(False, False), (True, True)]
    assert "AS MATERIALIZED" in matching[1]


async def test_patterns_compile_one_at_a_time_and_a_request_kept_waiting_is_told_to_retry(inventory, viewer, monkeypatch):  # noqa: F811
    source, _, _ = inventory
    monkeypatch.setattr(device_scope_queries, "REGEX_TURN_WAIT_MS", 200)
    # Another request's compile, stood in for by this test holding the turn.
    await device_scope_queries._compile_turn.acquire()
    try:
        for params in (_by_pattern(source, r"^15\."), _by_ea(source, "^Pilot$")):
            for route in ROUTES:
                started = time.perf_counter()
                waited = await viewer.get(route, params=params)
                assert waited.status_code == 503, waited.text
                assert waited.json()["detail"] == REGEX_BUSY
                assert time.perf_counter() - started >= 0.2
        # A request with no pattern never waits for a turn.
        assert (await viewer.get("/api/devices", params={"mdmConnectionId": source, "osVersion": "15.6.1"})).status_code == 200
    finally:
        device_scope_queries._compile_turn.release()
    for params in (_by_pattern(source, r"^15\."), _by_ea(source, "^Pilot$")):
        assert (await viewer.get("/api/devices", params=params)).status_code == 200


async def test_a_burst_of_requests_each_gets_its_turn(inventory, viewer):  # noqa: F811
    source, _, _ = inventory
    # Twelve at once, each with a pattern of its own to compile: a compile takes milliseconds,
    # so the last of them waits far less than the second a request may.
    answers = await asyncio.gather(
        *(viewer.get("/api/devices", params=_by_pattern(source, rf"^1{digit}\.(\d{{1,3}}\.)?\d+$")) for digit in range(6)),
        *(viewer.get("/api/devices", params=_by_ea(source, f"^(pilot|ring-{ring})$")) for ring in range(6)),
    )
    assert [answer.status_code for answer in answers] == [200] * 12
    assert not device_scope_queries._compile_turn.locked()


async def test_a_turn_ends_with_the_compile_not_with_the_request(db, inventory, viewer):  # noqa: F811
    source, _, _ = inventory
    # This session has compiled its patterns and is still inside its transaction, as a request
    # reading its selection is. Others compile meanwhile.
    await prepare_version_regex(db, r"^15\.")
    await prepare_scope(db, DeviceScope(rules=[{"field": "ea", "key": "19", "operator": "matches_regex", "value": "^Pilot$"}]))
    assert not device_scope_queries._compile_turn.locked()
    assert (await viewer.get("/api/devices", params=_by_pattern(source, r"^14\."))).status_code == 200
    # An invalid pattern gives its turn back as well.
    with pytest.raises(HTTPException) as invalid:
        await prepare_version_regex(db, r"^15\.(6")
    assert invalid.value.status_code == 422
    await db.rollback()
    assert not device_scope_queries._compile_turn.locked()
    assert (await viewer.get("/api/devices", params=_by_pattern(source, r"^14\."))).status_code == 200
