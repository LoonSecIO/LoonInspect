from datetime import UTC, date, datetime
from unittest.mock import AsyncMock

import pytest

from app.core.sofa import assessment, catalog_for

CATALOG = {
    "models": {"Mac1,1": [14, 15]},
    "branches": {"15": {"version": "15.7", "builds": ["24H1", "24H2"]}, "26": {"version": "26.1", "builds": ["25B1"]}},
}


def test_patch_currency_and_hardware_are_independent():
    assert assessment("15.7", "24H2", "Mac1,1", "26", CATALOG) == ("current", "15.7", "incompatible")
    assert assessment("15.6", "24F1", "Mac1,1", "15", CATALOG) == ("available", "15.7", "compatible")
    assert assessment("15.7", "unlisted", "new-model", "15", CATALOG) == ("unknown", "15.7", "unknown")
    assert assessment("15.7", None, "Mac1,1", "15", CATALOG)[2] == "unknown"


def test_old_dates_never_inherit_future_catalog():
    assert catalog_for(date(2001, 1, 1)) is None


def test_version_families_are_whole_release_branches():
    from app.api.os_posture import version_family

    assert [version_family(v) for v in ("26", "26.1.2", "26.12", "260.1", "10.15.7", "10.14", "unknown")] == [
        "26",
        "26",
        "26",
        "260",
        "10.15",
        "10.14",
        "unknown",
    ]


@pytest.mark.asyncio
async def test_family_filters_devices_before_paging_without_narrowing_the_chart(monkeypatch):
    from app.api import os_posture

    observed = datetime(2026, 11, 1, tzinfo=UTC)
    versions = ["260.1", "15.1", None] + ["26.1"] * 100 + ["26.2.1"]
    rows = [
        {
            "id": i,
            "hostname": f"Mac-{i:03d}",
            "version": v,
            "build": None,
            "model": None,
            "observed": observed,
            "last_observed": observed,
        }
        for i, v in enumerate(versions)
    ]
    db = AsyncMock()
    db.scalars.return_value.all = lambda: [observed.date()]
    db.execute.return_value.mappings = lambda: rows
    monkeypatch.setattr(os_posture, "catalog_for", lambda _: None)
    result = await os_posture.adoption(day=observed.date(), target=26, family="26", page=1, db=db)
    assert result["total"] == 101
    assert [device["version"] for device in result["devices"]] == ["26.2.1"]
    assert result["series"][-1]["counts"] == {"26.1": 100, "26.2.1": 1, "260.1": 1, "unknown": 1, "15.1": 1}
