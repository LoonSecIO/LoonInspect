"""Synthetic profile assignment examples and an opt-in Postgres ledger round trip."""

import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.mdm import profile_evidence as evidence
from app.mdm.jamf.contract import SUBJECT_COMPUTER, canonicalize_computer
from app.models.schema import MdmConnection
from app.observations.ledger import record_observation

_NOW = datetime(2026, 1, 1, tzinfo=UTC)
_SCOPE = {
    "allComputers": False,
    "targets": {"computerGroups": ["4", "7"]},
    "exclusions": {"computerGroups": ["8"]},
    "limitations": {},
    "redacted": [],
}


async def _explain(monkeypatch, *, groups=(), profiles=(), complete=True, current=True, **changes):
    digests = {}
    rows = []
    values = []
    for name, ids in (("configuration_profiles", profiles), ("group_memberships", groups)):
        if ids is None:
            continue
        digests[name] = name
        rows.append(SimpleNamespace(entry_count=len(ids), entry_digests=[f"{name}-{n}" for n in range(len(ids))]))
        if ids:
            values.append(ids)
    span = SimpleNamespace(section_digests=digests, group_memberships_complete=complete, last_observed_at=_NOW)
    current_span = AsyncMock(return_value=span)
    monkeypatch.setattr(evidence, "current_span", current_span)
    db = AsyncMock()
    db.execute.side_effect = [SimpleNamespace(one_or_none=lambda row=r: row) for r in rows]
    db.scalars.side_effect = values
    result = await evidence.profile_evidence(db, 1, "11", "22", _SCOPE | changes, current=current)
    current_span.assert_awaited_once_with(db, connection_id=1, subject_kind=SUBJECT_COMPUTER, subject_id="11")
    return result


async def test_excluded_but_installed(monkeypatch):
    result = await _explain(monkeypatch, groups=[8, "7", "04"], profiles=[None, 22])
    assert result == {
        "scope": "excluded",
        "installed": True,
        "inventoryObservedAt": _NOW,
        "targetGroups": ["4", "7"],
        "excludedGroups": ["8"],
        "directTarget": False,
        "directExclusion": False,
        "allComputers": False,
        "limited": False,
        "complete": True,
    }


@pytest.mark.parametrize(
    "options,scope",
    [
        ({"groups": ["7"]}, "included"),
        ({"groups": ["3"]}, "outside"),
        ({"groups": None}, "unknown"),
        ({"groups": ["7"], "complete": False}, "unknown"),
        ({"groups": ["7", None]}, "unknown"),
        ({"groups": ["8"], "complete": False}, "excluded"),
        ({"groups": ["8"], "current": False}, "unknown"),
        ({"groups": ["7"], "limitations": {"networkSegments": ["4"]}}, "unknown"),
        ({"groups": ["7"], "redacted": ["limitations.users"]}, "unknown"),
        ({"groups": ["7"], "exclusions": {"buildings": ["9"]}}, "unknown"),
        ({"groups": None, "targets": {"computers": ["11"]}, "exclusions": {}}, "included"),
        ({"groups": None, "targets": {"computers": ["11"]}}, "unknown"),
        ({"groups": None, "allComputers": True, "exclusions": {}}, "included"),
        ({"groups": None, "allComputers": True, "exclusions": {"computers": ["11"]}}, "excluded"),
    ],
)
async def test_scope_requires_enough_evidence(monkeypatch, options, scope):
    result = await _explain(monkeypatch, profiles=["22"], **options)
    assert result["scope"] == scope and result["complete"] == (scope != "unknown")
    assert result["installed"] is True
    assert result["directTarget"] == ("11" in options.get("targets", {}).get("computers", []))
    assert result["directExclusion"] == ("11" in options.get("exclusions", {}).get("computers", []))
    assert result["limited"] == bool(options.get("limitations") or options.get("redacted"))


@pytest.mark.parametrize("profiles,installed", [(None, None), ([None], None), ([23, None], None), ([], False), ([21], False)])
async def test_installation_decision_is_independent_of_scope(monkeypatch, profiles, installed):
    result = await _explain(monkeypatch, groups=["4"], profiles=profiles)
    assert result["scope"] == "included"
    assert result["installed"] is installed


async def test_no_observation_is_unknown(monkeypatch):
    monkeypatch.setattr(evidence, "current_span", AsyncMock(return_value=None))
    result = await evidence.profile_evidence(None, 7, "11", "22", _SCOPE, current=True)
    assert result["scope"] == "unknown" and not result["complete"]
    assert result["inventoryObservedAt"] is None and result["installed"] is None


@pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs Postgres")
@pytest.mark.asyncio(loop_scope="session")
async def test_real_ledger_matches_ids_only_on_selected_connection(db):
    connections = [
        MdmConnection(name=f"profile-{uuid4()}", provider="jamf", base_url="https://example.invalid") for _ in range(2)
    ]
    db.add_all(connections)
    await db.flush()
    for connection, profile, group in zip(connections, [22, 23], ["8", "7"], strict=True):
        raw = {
            "id": "11",
            "configurationProfiles": [{"id": profile, "displayName": "Shared name", "profileIdentifier": "shared"}],
            "groupMemberships": [{"groupId": group, "groupName": "Shared group"}],
        }
        observation = canonicalize_computer(raw, ["configuration_profiles", "group_memberships"])
        await record_observation(
            db,
            connection_id=connection.id,
            observation=observation,
            aperture_digest="v0:fixture",
            trigger="manual",
            collected_at=_NOW,
        )
    first, second = [await evidence.profile_evidence(db, c.id, "11", "22", _SCOPE, current=True) for c in connections]
    assert first["scope"] == "excluded" and first["installed"] is True
    assert second["scope"] == "included" and second["installed"] is False
    assert first["inventoryObservedAt"] == second["inventoryObservedAt"] == _NOW
