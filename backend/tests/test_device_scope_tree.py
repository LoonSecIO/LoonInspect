"""Nested filter validation and readable evidence preserve operator parentheses."""

import pytest
from pydantic import ValidationError

from app.core.device_scope import scope_description
from app.schemas.patch_plans import DeviceScope

MANAGED = {"field": "managed", "operator": "is", "value": "true"}
CONTACT = {"field": "contact", "operator": "within", "value": "14"}


def test_flat_scopes_still_round_trip():
    scope = DeviceScope.model_validate({"match": "all", "rules": [MANAGED]})
    assert scope.model_dump(by_alias=True)["rules"][0]["field"] == "managed"
    assert DeviceScope.model_validate(scope.model_dump()).rules == scope.rules


def test_nested_groups_keep_parentheses_in_evidence():
    scope = DeviceScope.model_validate(
        {"rules": [MANAGED, {"match": "any", "rules": [CONTACT, {"field": "ea", "key": "Ring", "value": "Pilot"}]}]}
    )
    lines = scope_description(scope)
    assert "OR (" in lines and "  contact within 14 days" in lines and ")" in lines


@pytest.mark.parametrize(
    "invalid",
    [
        {"rules": [{"match": "any", "rules": []}]},
        {"rules": [{"match": "some", "rules": [MANAGED]}]},
        {"rules": [{"match": "all", "connectionId": 2, "rules": [MANAGED]}]},
        {"rules": [{"field": "managed", "value": "true", "injected": "ignored"}]},
        {"rules": [{"match": "all", "rules": [MANAGED] * 11}] * 2},
    ],
)
def test_invalid_or_over_budget_groups_are_refused(invalid):
    with pytest.raises(ValidationError):
        DeviceScope.model_validate(invalid)


def test_depth_is_bounded_before_recursive_model_validation():
    node = MANAGED
    for _ in range(100):
        node = {"match": "any", "rules": [node]}
    with pytest.raises(ValidationError, match="four group levels"):
        DeviceScope.model_validate(node)


def test_unknown_comparison_does_not_print_an_ignored_old_value():
    scope = DeviceScope.model_validate({"rules": [{"field": "contact", "operator": "unknown", "value": "14"}]})
    assert scope_description(scope)[-1] == "contact unknown"


@pytest.mark.parametrize("field", ["contact", "inventory"])
@pytest.mark.parametrize("value", ["2023-02-29", "2024-02-30", "2024-2-29", "0000-01-01", "2024-01-01T00:00:00Z"])
def test_invalid_calendar_dates_are_rejected(field, value):
    with pytest.raises(ValidationError):
        DeviceScope(rules=[{"field": field, "operator": "before", "value": value}])


def test_smart_group_rules_cannot_hide_managed_inside_brackets():
    with pytest.raises(ValidationError):
        DeviceScope(mode="smart_group", rules=[{"match": "any", "rules": [MANAGED]}])
    scope = DeviceScope(mode="smart_group", rules=[{"field": "inventory", "operator": "after", "value": "2024-02-29"}])
    assert "Smart group style: managed devices only." in scope_description(scope)
    assert scope_description(scope)[-1] == "inventory after 2024-02-29 (UTC; selected day excluded)"


@pytest.mark.parametrize("field", ["department", "building"])
def test_unit_scope_keeps_legacy_json_and_marks_the_difference_in_plan_text(field):
    rules = [
        {"field": field, "value": "17"},
        {"field": field, "value": "17", "operator": "is_not", "unitConnectionId": 9},
        {"field": field, "value": "7", "operator": "contains", "unitConnectionId": 2147483647},
        {"field": field, "operator": "unknown"},
    ]
    scope = DeviceScope(rules=[{"match": "any", "rules": rules}])
    stored = scope.model_dump(by_alias=True)["rules"][0]["rules"]
    assert "unitConnectionId" not in stored[0] and "unitConnectionId" not in stored[3]
    assert stored[1]["unitConnectionId"] == 9 and stored[2]["unitConnectionId"] == 2147483647
    assert DeviceScope.model_validate_json(scope.model_dump_json(by_alias=True)) == scope
    assert scope_description(scope)[-6:] == [
        "OR (",
        f"  {field} ID (any connection) is 17",
        f"  {field} ID [Jamf connection 9] is not 17",
        f"  {field} ID [Jamf connection 2147483647] contains 7",
        f"  {field} unknown",
        ")",
    ]


@pytest.mark.parametrize("connection", [False, True, "1", 1.0, 3.2, 0, -1, 2147483648, None])
def test_unit_connection_id_is_an_optional_positive_integer(connection):
    with pytest.raises(ValidationError):
        DeviceScope(rules=[{"field": "department", "value": "7", "unitConnectionId": connection}])


@pytest.mark.parametrize(
    "rule",
    [
        {"field": "department", "operator": "unknown", "unitConnectionId": 1},
        {"field": "building", "operator": "unknown", "key": "1"},
        {"field": "department", "value": "7", "key": "1"},
        {"field": "building", "value": "7", "unitConnectionId": 1, "key": "1"},
        {"field": "site", "value": "North", "unitConnectionId": 1},
        {"field": "group", "value": "7", "key": "1", "unitConnectionId": 1},
        {"field": "ea", "value": "yes", "key": "ring", "unitConnectionId": 1},
        {"field": "department", "value": "7", "unitConnectionId": 1, "unit_connection_id": 2},
    ],
)
def test_unit_qualification_cannot_be_ignored_or_repurposed(rule):
    with pytest.raises(ValidationError):
        DeviceScope(rules=[{"match": "any", "rules": [rule]}])
