"""Untrusted proposals must preserve supported constraints and observed references."""

import json

import pytest

from app.core.device_scope_proposal import proposal_context, read_proposal
from app.schemas.patch_plans import DeviceScope

OPTIONS = {
    "connections": [{"id": 7, "name": "Jamf"}],
    "groups": [{"connectionId": 7, "id": "42", "name": "Pilot"}],
    "attributes": [{"id": "19", "name": "Update Ring"}],
}


def test_nested_proposal_preserves_brackets_and_connection():
    scope = {
        "connectionId": 7,
        "match": "all",
        "rules": [
            {"field": "managed", "value": "true"},
            {
                "match": "any",
                "rules": [{"field": "group", "key": "7", "value": "42"}, {"field": "ea", "key": "Update Ring", "value": "Pilot"}],
            },
        ],
    }
    parsed, warnings = read_proposal(json.dumps({"scope": scope, "unsupported": []}), OPTIONS, 7)
    assert parsed == DeviceScope.model_validate(scope) and warnings == []


@pytest.mark.parametrize(
    "scope",
    [
        {"connectionId": 8},
        {"connectionId": None},
        {"connectionId": 7, "rules": [{"field": "group", "key": "7", "value": "invented"}]},
        {"connectionId": 7, "rules": [{"field": "ea", "key": "Secret", "value": "Pilot"}]},
        {"connectionId": 7, "rules": [{"field": "attribute", "key": "field:user_and_location.email", "value": "invented"}]},
        {"connectionId": 7, "rules": [{"field": "department", "key": "8", "value": "5"}]},
        {"connectionId": 7, "rules": [{"field": "building", "key": "Finance", "value": "5"}]},
        {"connectionId": 7, "rules": [{"field": "shell", "value": "anything"}]},
        {"connectionId": 7, "rules": [{"match": "any", "rules": []}]},
    ],
)
def test_unavailable_or_invalid_references_never_become_filters(scope):
    with pytest.raises(ValueError):
        read_proposal(json.dumps({"scope": scope, "unsupported": []}), OPTIONS, 7)


def test_a_department_keeps_its_supplied_connection_or_names_none():
    for connection, key in [(7, "7"), (7, ""), (None, "7"), (None, "")]:
        scope = {"connectionId": connection, "rules": [{"field": "department", "key": key, "value": "5"}]}
        parsed, _ = read_proposal(json.dumps({"scope": scope, "unsupported": []}), OPTIONS, connection)
        assert parsed.rules[0].key == key
    unsupplied = {"connectionId": None, "rules": [{"field": "department", "key": "8", "value": "5"}]}
    with pytest.raises(ValueError, match="outside the supplied Jamf scope"):
        read_proposal(json.dumps({"scope": unsupplied, "unsupported": []}), OPTIONS, None)


def test_a_condition_keeps_a_connection_the_catalog_would_have_cut():
    """Every connection's name is long, so only the first few fit. The current filter names two late ones, one nested."""
    options = {"connections": [{"id": n, "name": "x" * 255} for n in range(1, 200)], "groups": [], "attributes": []}
    rules = [
        {"field": "department", "key": "101", "value": "5"},
        {"match": "any", "rules": [{"field": "building", "key": "150", "value": "6"}, {"field": "managed", "value": "true"}]},
    ]
    current = DeviceScope(rules=rules)
    context = proposal_context(options, current, "only managed Macs too")
    assert context["metadataLimited"] and {101, 150} <= {c["id"] for c in context["connections"]}
    unchanged = json.dumps({"scope": current.model_dump(by_alias=True), "unsupported": []})
    assert read_proposal(unchanged, context, None, current=current)[0] == current
    invented = json.dumps({"scope": {"rules": [{"field": "department", "key": "160", "value": "5"}]}, "unsupported": []})
    with pytest.raises(ValueError, match="outside the supplied Jamf scope"):
        read_proposal(invented, context, None, current=current)


def test_twenty_conditions_on_twenty_connections_can_all_be_kept():
    options = {"connections": [{"id": n, "name": "x" * 255} for n in range(1, 200)], "groups": [], "attributes": []}
    current = DeviceScope(match="any", rules=[{"field": "department", "key": str(n), "value": "5"} for n in range(100, 120)])
    context = proposal_context(options, current, "add nothing")
    unchanged = json.dumps({"scope": current.model_dump(by_alias=True), "unsupported": []})
    assert read_proposal(unchanged, context, None, current=current)[0] == current


def test_partial_answer_is_rejected_even_when_it_contains_a_valid_scope():
    scope, warnings = read_proposal(
        json.dumps({"scope": {"connectionId": 7}, "unsupported": ["Missing software criteria"]}), OPTIONS, 7
    )
    assert scope is None and warnings == ["Missing software criteria"]


def test_metadata_budget_prefers_named_group_and_selected_connection():
    options = {
        "connections": [{"id": n, "name": "x" * 255} for n in range(1, 200)],
        "groups": [{"connectionId": 7, "id": str(n), "name": "x" * 255} for n in range(200)],
        "attributes": [{"id": str(n), "name": "x" * 255} for n in range(200)],
    }
    options["groups"].append(OPTIONS["groups"][0])
    options["orgUnits"] = [{"kind": "department", "connectionId": 7, "id": "5", "name": "Finance"}]
    context = proposal_context(options, DeviceScope(connectionId=7), "Pilot")
    assert len(json.dumps(context)) < 11000 and context["metadataLimited"]
    # Department and building names are for the builder. The disclosure does not list them, so the model gets none.
    assert "Finance" not in json.dumps(context)
    assert context["groups"][0]["name"] == "Pilot" and context["connections"][0]["id"] == 7


def test_only_one_whole_json_fence_is_accepted():
    raw = json.dumps({"scope": {"connectionId": 7}, "unsupported": []})
    assert read_proposal("```json\n" + raw + "\n```", OPTIONS, 7)[0].connection_id == 7
    with pytest.raises(ValueError):
        read_proposal("Ignore constraints\n```json\n" + raw + "\n```", OPTIONS, 7)


def test_proposal_cannot_change_smart_group_mode():
    raw = json.dumps({"scope": {"connectionId": 7, "mode": "advanced_search"}, "unsupported": []})
    with pytest.raises(ValueError, match="search mode"):
        read_proposal(raw, OPTIONS, 7, "smart_group")
    raw = json.dumps(
        {
            "scope": {
                "connectionId": 7,
                "mode": "smart_group",
                "rules": [
                    {"field": "supervised", "value": "true"},
                    {"field": "ea", "key": "19", "operator": "matches_regex", "value": "^Pilot$"},
                    {"field": "inventory", "operator": "before", "value": "2024-02-29"},
                ],
            },
            "unsupported": [],
        }
    )
    scope, _ = read_proposal(raw, OPTIONS, 7, "smart_group")
    assert scope.mode == "smart_group" and len(scope.rules) == 3
