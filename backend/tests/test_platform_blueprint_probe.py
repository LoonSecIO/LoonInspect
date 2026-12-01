"""Exercise the #997 probe with only synthetic responses."""

import json
from unittest.mock import patch

from scripts import probe_jamf_platform_blueprints as probe


def test_environment_headers_selected_mac_and_no_raw_content():
    device_id = "9123"
    component = "com.jamf.ddm.software-update-settings"
    private = "hidden-fixture-value"
    replies = [
        {"access_token": private, "expires_in": 900},
        {"results": [{"name": private}]},
        {
            "id": "fixture-blueprint",
            "scope": {"deviceGroups": ["fixture-group"]},
            "steps": [
                {
                    "activationPredicate": private,
                    "components": [
                        {"identifier": component, "configuration": {"customSettings": private}},
                        {"identifier": private},
                    ],
                }
            ],
        },
        {"results": [{"id": device_id, "udid": private, "general": {"name": private}}]},
    ]
    with patch.object(probe, "request", side_effect=[({"status": 200}, x) for x in replies]) as req:
        report = probe.measure("eu", "fixture-env", private, private, "fixture-blueprint", "fixture-group", device_id, private)
    assert all(c.args[0] == "eu.api.jamfcloud.com" for c in req.call_args_list)
    assert req.call_args_list[0].args[1] == "/auth/token"
    for call in req.call_args_list[1:]:
        assert len(call.args) == 3
        assert call.args[2]["X-Environment-Id"] == "fixture-env"
    assert "filter=id%3D%3D9123" in req.call_args_list[-1].args[1]
    assert report["token"]["ttl_seconds"] == 900
    assert report["blueprint_detail"]["component_types"] == {component: 1, "unrecognized": 1}
    assert report["blueprint_detail"]["expected_group_present"] and report["blueprint_detail"]["steps_with_predicate"] == 1
    assert report["pro_inventory"]["expected_udid_matches"] and report["pro_inventory"]["expected_id_matches"]
    assert all(x not in json.dumps(report) for x in (private, device_id, "fixture-group", "fixture-env", "fixture-blueprint"))


def test_denied_and_unknown_reads_stay_distinct_from_empty_lists():
    replies = [({"status": 200}, {"access_token": "token"}), ({"status": 200}, {"results": []}), ({"status": 403}, {})]
    with patch.object(probe, "request", side_effect=replies) as req:
        report = probe.measure("us", "env", "id", "secret", "blueprint", "group", "", "")
    assert req.call_count == 3
    assert report["blueprint_detail"] == {"status": 403} and report["blueprint_list"]["page_count"] == 0
    assert probe.shape({}, "group") == {"group_count": None, "step_count": None}
    with patch.object(probe, "request", return_value=({"status": 401}, {})) as req:
        denied = probe.measure("us", "env", "id", "secret", "blueprint", "", "", "")
    assert req.call_count == 1 and denied["token"] == {"status": 401}


def test_custom_declarations_count_only_known_types():
    kind = "com.apple.configuration.package"
    components = [
        {
            "identifier": "com.jamf.ddm.custom-declarations",
            "configuration": {"declarations": [{"type": kind, "payload": {"ManifestURL": "private"}}, {"type": "private"}]},
        },
        {"identifier": "com.jamf.ddm.custom-declarations"},
    ]
    report = probe.shape({"steps": [{"components": components}]}, "")
    assert report["custom_declarations_by_component"] == [{kind: 1, "unrecognized": 1}, None]
    assert "private" not in json.dumps(report)
