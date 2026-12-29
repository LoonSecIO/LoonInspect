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
        {"connectionId": 7, "rules": [{"field": "shell", "value": "anything"}]},
        {"connectionId": 7, "rules": [{"match": "any", "rules": []}]},
    ],
)
def test_unavailable_or_invalid_references_never_become_filters(scope):
    with pytest.raises(ValueError):
        read_proposal(json.dumps({"scope": scope, "unsupported": []}), OPTIONS, 7)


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
    context = proposal_context(options, DeviceScope(connectionId=7), "Pilot")
    assert len(json.dumps(context)) < 11000 and context["metadataLimited"]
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


@pytest.mark.parametrize("field", ["department", "building"])
def test_proposal_can_only_name_a_supplied_jamf_server_for_a_unit(field):
    options = {
        **OPTIONS,
        "connections": [
            {"id": 1, "name": "West", "provider": "jamf"},
            {"id": 2, "name": "East", "provider": "addigy"},
            {"id": 3, "name": "No provider"},
        ],
    }
    condition = {"field": field, "value": "7", "operator": "is_not", "unitConnectionId": 1}
    response = {"scope": {"rules": [{"match": "any", "rules": [condition]}]}, "unsupported": []}
    valid, _ = read_proposal(json.dumps(response), options, None)
    assert valid.rules[0].rules[0].unit_connection_id == 1
    for unavailable in (2, 3, 4):
        condition["unitConnectionId"] = unavailable
        with pytest.raises(ValueError, match="supplied Jamf"):
            read_proposal(json.dumps(response), options, None)


@pytest.mark.parametrize("count", [1, 20])
def test_bounded_context_reserves_even_nested_server_references_without_disclosing_unit_names(count):
    options = {
        **OPTIONS,
        "connections": [{"id": i, "name": "x" * 255, "provider": "jamf"} for i in range(1, 151)],
        "orgUnits": [{"kind": "department", "connectionId": 101, "id": "7", "name": "Secret Division"}],
    }
    rules = [{"field": "department", "value": "7", "unitConnectionId": i} for i in range(101, 101 + count)]
    scope = DeviceScope(rules=[{"match": "any", "rules": [{"match": "all", "rules": rules}]}])
    context = proposal_context(options, scope, "keep my filter")
    assert context["metadataLimited"] and "Secret Division" not in json.dumps(context)
    assert set(range(101, 101 + count)) <= {item["id"] for item in context["connections"]}
    assert len(json.dumps(context)) < 11000
    result, _ = read_proposal(json.dumps({"scope": scope.model_dump(by_alias=True), "unsupported": []}), context, None)
    assert result == scope
