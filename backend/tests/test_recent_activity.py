from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.scheduling import Schedule, latest_due, next_due, validate_schedule
from app.mdm.jamf.contract import Aperture
from app.mdm.jamf.inventory import inventory_question
from app.mdm.recent_activity import activity_selector, classify

T = datetime(2026, 10, 1, 10, tzinfo=UTC)
SCOPE = {"selector": "department.id==1", "sections": ["operating_system"], "quarantine": []}
POLL = {**SCOPE, "start": T.isoformat(), "end": (T + timedelta(minutes=15)).isoformat(), "complete": True}


def test_recent_scope_includes_both_clocks_and_groups_the_saved_selector():
    for version, contact in [("11.30", "lastContactTime"), ("11.31", "lastContact")]:
        query = activity_selector(POLL, version)
        assert query.startswith("(department.id==1);(")
        assert f"general.{contact}>=" in query and "general.reportDate<=" in query


@pytest.mark.parametrize(("version", "api"), [("11.30.2", 3), ("11.31.1-t1787060595569", 4)])
def test_a_recent_run_asks_by_its_window_and_keeps_the_filter_it_sent(version, api):
    """The run's coverage holds the filter Jamf was sent (`effectiveSelector`), which Daily coverage shows."""
    aperture = Aperture(document={"collector": {"version": version}}, digest="v0:x")
    run = SimpleNamespace(coverage_scope={**POLL, "kind": "recent_activity"})
    sent = activity_selector(POLL, version)
    assert inventory_question(run, aperture, "department.id==1") == (sent, api)
    assert run.coverage_scope == {**POLL, "kind": "recent_activity", "effectiveSelector": sent}


@pytest.mark.parametrize("scope", [None, {"kind": "device_sweep"}])
def test_any_other_run_asks_by_its_own_selector(scope):
    run = SimpleNamespace(coverage_scope=scope)
    aperture = Aperture(document={"collector": {}}, digest="v0:x")  # no version read, and none needed
    assert inventory_question(run, aperture, "department.id==1") == ("department.id==1", 4)
    assert inventory_question(None, aperture, None) == (None, 4)
    assert run.coverage_scope == scope


def test_coverage_fixture():
    reported = T + timedelta(minutes=7)
    assert classify(reported, "operating_system", SCOPE, [POLL]) == ("coveredMiss", POLL)
    assert classify(reported, "hardware", SCOPE, [POLL])[0] == "incomparableScope"
    assert classify(reported, "operating_system", SCOPE, [{**POLL, "complete": False}])[0] == "failedWindow"
    assert classify(T + timedelta(minutes=16), "operating_system", SCOPE, [POLL])[0] == "afterLastWindow"
    assert classify(T - timedelta(minutes=1), "operating_system", SCOPE, [POLL])[0] == "uncovered"


def test_catchup_uses_last_quarter_hour():
    schedule = Schedule("quarter_hourly", "UTC")
    validate_schedule("recent_activity", schedule)
    now = T + timedelta(days=4, minutes=47)
    assert latest_due(schedule, T, now) == now - timedelta(minutes=2)
    assert next_due(schedule, now) == now + timedelta(minutes=13)
