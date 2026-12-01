"""The policies-and-history capture (#996, #1068), run against a mock tenant and never a real one.

Like the mobile capture, this runs once against the maintainer's tenant and its output is committed to a public
repository, so there is no second chance to notice that a script body, a log line or a profile payload got
through. Every marker below is a string that must appear in *no* written file and on *no* stream; the mock tenant
plants each one under the key Jamf would really use and under a key nobody has read yet.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx
import pytest

from scripts import capture_jamf_policies_history as capture

HOST = "zztenant.example.invalid"
TOKEN = "ZZTOKEN-0a1b2c3d4e5f"
CLIENT_ID = "ZZCLIENT-id-0a1b2c3d"
CLIENT_SECRET = "ZZSECRET-0a1b2c3d4e5f"
MANAGEMENT_ID = "5a1b2c3d-1111-4222-8333-444455556666"
BODY = "ZZBODY rm -rf /Users/zzvictim"
PARAMETER = "ZZPARAM --api-key=ZZAPIKEY"
LOG = "ZZLOG installer: Error 42 on host zzmachine"
DEVICE = "ZZDEVICE Studio Mac"
SERIAL = "ZZSERIAL9X7Q2"
USERNAME = "zzuser.kpazandak"
PAYLOAD = "ZZPAYLOAD <key>PSK</key><string>zzwifi</string>"
POLICY_NAME = "ZZPOLICY Install Chrome"
SCRIPT_NAME = "ZZSCRIPT cleanup"
PROFILE_NAME = "ZZPROFILE Wi-Fi"
CUSTOM_EVENT = "ZZEVENT custom-trigger"
NOVEL = "ZZNOVEL a value under a key no rule has read"
MARKERS = (
    HOST,
    TOKEN,
    CLIENT_ID,
    CLIENT_SECRET,
    MANAGEMENT_ID,
    BODY,
    PARAMETER,
    "ZZAPIKEY",
    LOG,
    "zzmachine",
    DEVICE,
    SERIAL,
    USERNAME,
    PAYLOAD,
    "zzwifi",
    POLICY_NAME,
    SCRIPT_NAME,
    PROFILE_NAME,
    CUSTOM_EVENT,
    NOVEL,
)
STAMP = "2026-11-30T10:00:00.000Z"


def tenant(requests: list[httpx.Request], refuse: tuple[str, ...] = (), unreachable: str = ""):
    """A mock tenant whose every response carries the markers; `refuse` makes paths containing a fragment 403."""

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": TOKEN, "expires_in": 1800})
        if unreachable and unreachable in path:
            raise httpx.ConnectError(f"cannot reach {HOST}", request=request)
        if any(fragment in path for fragment in refuse):
            return httpx.Response(403, json={"httpStatus": 403, "errors": [{"description": f"no, {HOST}"}]})
        script = {
            "id": "9",
            "name": SCRIPT_NAME,
            "scriptContents": BODY,
            "parameter4": PARAMETER,
            "priority": "AFTER",
            "categoryId": "-1",
            "notes": NOVEL,
            "scriptNovelty": NOVEL,
        }
        history = {
            "policy_logs": [
                {
                    "policy_id": 3,
                    "policy_name": POLICY_NAME,
                    "username": USERNAME,
                    "date_time": STAMP,
                    "date_time_epoch": 1796032800000,
                    "status": "Completed",
                    "output": LOG,
                    "log_line": LOG,
                }
            ],
            "commands": {"completed": [{"name": "DeviceLock", "status": "Acknowledged", "completed": STAMP}]},
            "general": {"name": DEVICE, "serial_number": SERIAL, "udid": MANAGEMENT_ID, "username": USERNAME},
        }
        bodies = {
            "/api/v1/jamf-pro-version": {"version": "11.99.0-t1"},
            "/api/v4/computers-inventory": {"totalCount": 1, "results": [{"id": "7", "general": {"name": DEVICE}}]},
            "/api/v4/computers-inventory-detail/7": {
                "id": "7",
                "udid": MANAGEMENT_ID,
                "general": {"name": DEVICE, "managementId": MANAGEMENT_ID},
                "hardware": {"serialNumber": SERIAL},
                "userAndLocation": {"username": USERNAME},
            },
            "/JSSResource/policies": {"policies": [{"id": 3, "name": POLICY_NAME}]},
            "/JSSResource/policies/id/3": {
                "policy": {
                    "general": {
                        "id": 3,
                        "name": POLICY_NAME,
                        "trigger": "EVENT",
                        "trigger_other": CUSTOM_EVENT,
                        "frequency": "Once per computer",
                        "enabled": True,
                        "notes": NOVEL,
                    },
                    "scope": {
                        "all_computers": False,
                        "computers": [{"id": 7, "name": DEVICE}],
                        "exclusions": {"computer_groups": [{"id": 2, "name": "ZZGROUP excluded"}]},
                    },
                    "scripts": {
                        "size": 1,
                        "script": {"id": "9", "name": SCRIPT_NAME, "priority": "After", "parameter4": PARAMETER},
                    },
                    "package_configuration": {"packages": {"size": 0}},
                    "files_processes": {"run_command": BODY},
                }
            },
            "/api/v1/scripts": {"totalCount": 1, "results": [script]},
            "/api/v1/scripts/9": script,
            "/api/v1/scripts/9/history": {
                "totalCount": 1,
                "results": [{"id": 1, "username": USERNAME, "date": STAMP, "note": LOG, "details": BODY}],
            },
            "/api/v2/mdm/commands": {
                "totalCount": 1,
                "results": [
                    {
                        "uuid": MANAGEMENT_ID,
                        "clientManagementId": MANAGEMENT_ID,
                        "commandType": "DEVICE_LOCK",
                        "commandState": "Acknowledged",
                        "dateSent": STAMP,
                    }
                ],
            },
            f"/api/v1/ddm/{MANAGEMENT_ID}/status-items": {
                "statusItems": [{"key": "device.identifier.serial-number", "value": SERIAL, "lastUpdateTime": STAMP}]
            },
            "/JSSResource/osxconfigurationprofiles": {"os_x_configuration_profiles": [{"id": 4, "name": PROFILE_NAME}]},
            # A hostile Scope answer: a tenant whose scope subset also carries the payload must still not leak it.
            "/JSSResource/osxconfigurationprofiles/id/4/subset/Scope": {
                "os_x_configuration_profile": {
                    "scope": {"all_computers": True},
                    "general": {"payloads": PAYLOAD, "payload": PAYLOAD},
                }
            },
        }
        if path.startswith("/JSSResource/computerhistory/id/7"):
            return httpx.Response(200, json={"computer_history": history})
        return httpx.Response(200, json=bodies[path]) if path in bodies else httpx.Response(404, json={})

    return httpx.MockTransport(answer)


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JAMF_URL", f"https://{HOST}/")
    monkeypatch.setenv("JAMF_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("JAMF_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.delenv("JAMF_COMPUTER_ID", raising=False)
    monkeypatch.delenv("JAMF_POLICY_ID", raising=False)


def trip(tmp_path: Path, capsys: pytest.CaptureFixture[str], **options) -> tuple[list[httpx.Request], str, str]:
    requests: list[httpx.Request] = []
    assert capture.main(transport=tenant(requests, **options), out_dir=str(tmp_path)) == 0
    out = capsys.readouterr()
    return requests, out.out, out.err


def test_no_marker_reaches_a_file_or_a_stream(environment, tmp_path, capsys) -> None:
    requests, out, err = trip(tmp_path, capsys)
    written = {path.name: path.read_text() for path in tmp_path.iterdir()}
    assert "classic_policy_real.json" in written and capture.LEDGER in written and capture.SHAPES in written
    everything = "\n".join([out, err, *written.values()])
    for marker in MARKERS:
        assert marker not in everything, f"{marker!r} was written or printed"
    # The mock tenant was read in full, so the clean result is not an empty run.
    assert len(requests) > 20


def test_structure_and_vendor_vocabulary_survive(environment, tmp_path, capsys) -> None:
    trip(tmp_path, capsys)
    policy = json.loads((tmp_path / "classic_policy_real.json").read_text())["policy"]
    assert policy["general"]["trigger"] == "EVENT" and policy["general"]["frequency"] == "Once per computer"
    assert policy["general"]["id"] == 3 and policy["general"]["enabled"] is True
    assert policy["scripts"]["script"]["priority"] == "After" and policy["scripts"]["script"]["id"] == "9"
    assert policy["general"]["trigger_other"] != CUSTOM_EVENT and policy["files_processes"]["run_command"] != BODY
    # one pseudonym per tenant-chosen name, across files: the policy's own name and the log line naming it
    history = json.loads((tmp_path / "classic_computer_history_policylogs_real.json").read_text())["computer_history"]
    assert history["policy_logs"][0]["policy_name"] == policy["general"]["name"]
    assert history["commands"]["completed"][0]["name"] == "DeviceLock"  # Apple's word for it, not the tenant's
    assert history["policy_logs"][0]["date_time"] == STAMP and history["policy_logs"][0]["status"] == "Completed"
    shapes = (tmp_path / capture.SHAPES).read_text()
    assert "policy_logs[].output: string" in shapes and "scripts.script.parameter4: string" in shapes


def test_only_get_after_the_token_call(environment, tmp_path, capsys) -> None:
    requests, _, _ = trip(tmp_path, capsys)
    assert [r.method for r in requests[:1]] == ["POST"] and requests[0].url.path == "/api/oauth/token"
    assert {r.method for r in requests[1:]} == {"GET"}
    assert all(
        r.headers["Authorization"] == f"Bearer {TOKEN}" and r.headers["Accept"] == "application/json" for r in requests[1:]
    )
    assert "Authorization" not in requests[0].headers  # the token call sends the client credentials in its form only


def test_no_full_profile_or_general_subset_is_ever_requested(environment, tmp_path, capsys) -> None:
    requests, _, _ = trip(tmp_path, capsys)
    profile_paths = [r.url.path for r in requests if "configurationprofiles" in r.url.path.lower()]
    assert profile_paths == [
        "/JSSResource/osxconfigurationprofiles",
        "/JSSResource/osxconfigurationprofiles/id/4/subset/Scope",
    ]


@pytest.mark.parametrize(
    "path",
    [
        "/JSSResource/osxconfigurationprofiles/id/4",
        "/JSSResource/osxconfigurationprofiles/id/4/subset/General",
        "/JSSResource/osxconfigurationprofiles/id/4/subset/General&Scope",
        "/JSSResource/osxconfigurationprofiles/name/Wi-Fi",
        "/JSSResource/OSXConfigurationProfiles/id/4",
        "/JSSResource/osxconfigurationprofiles/id/4/subset/Scope/extra",
        "/JSSResource/mobiledeviceconfigurationprofiles/id/4",
        "/api/../etc/passwd",
    ],
)
def test_the_guard_refuses_a_profile_read_that_could_carry_the_payload(path: str) -> None:
    with pytest.raises(ValueError):
        capture._guard(path)


def test_the_guard_admits_the_list_and_the_scope_subset() -> None:
    capture._guard("/JSSResource/osxconfigurationprofiles")
    capture._guard("/JSSResource/osxconfigurationprofiles/id/4/subset/Scope")


def test_credentials_come_from_the_environment_only(monkeypatch, tmp_path, capsys) -> None:
    for name in ("JAMF_URL", "JAMF_CLIENT_ID", "JAMF_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    # a file in the working directory and an argument on the command line are both ignored
    (tmp_path / ".env").write_text(f"JAMF_URL=https://{HOST}\nJAMF_CLIENT_ID={CLIENT_ID}\nJAMF_CLIENT_SECRET={CLIENT_SECRET}\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["capture", f"--secret={CLIENT_SECRET}", CLIENT_ID])
    requests: list[httpx.Request] = []
    with pytest.raises(SystemExit) as stopped:
        capture.main(transport=tenant(requests), out_dir=str(tmp_path))
    assert "JAMF_URL, JAMF_CLIENT_ID, JAMF_CLIENT_SECRET not set" in str(stopped.value)
    assert requests == [] and CLIENT_SECRET not in str(stopped.value)
    assert sorted(path.name for path in tmp_path.iterdir()) == [".env"]


def test_a_refused_token_stops_before_anything_is_written(environment, tmp_path) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(401, json={}))
    with pytest.raises(SystemExit) as stopped:
        capture.main(transport=transport, out_dir=str(tmp_path))
    assert "401" in str(stopped.value) and CLIENT_SECRET not in str(stopped.value) and HOST not in str(stopped.value)
    assert list(tmp_path.iterdir()) == []


def test_a_refused_read_is_reported_and_the_run_continues(environment, tmp_path, capsys) -> None:
    requests, out, err = trip(tmp_path, capsys, refuse=("/api/v1/scripts", "/JSSResource/policies"))
    assert "! 403  GET /api/v1/scripts  needs 'Read Scripts'" in out
    assert "! 403  GET /JSSResource/policies  needs 'Read Policies'" in out
    paths = [r.url.path for r in requests]
    assert f"/api/v1/ddm/{MANAGEMENT_ID}/status-items" in paths and "/JSSResource/osxconfigurationprofiles" in paths
    ledger = (tmp_path / capture.LEDGER).read_text()
    assert "scripts\t/api/v1/scripts\t403\tRead Scripts" in ledger and "skipped" in ledger
    assert HOST not in out + err + ledger


def test_removing_a_privilege_between_runs_shows_what_it_gates(environment, tmp_path, capsys) -> None:
    trip(tmp_path, capsys, refuse=("/api/v1/ddm",))
    trip(tmp_path, capsys)  # ticked: answers now
    assert "\t200 (needed)\tRead Computers" in (tmp_path / capture.LEDGER).read_text()
    trip(tmp_path, capsys, refuse=("/api/v1/ddm",))  # unticked again
    assert "\t403 (gated)\tRead Computers" in (tmp_path / capture.LEDGER).read_text()
    assert (tmp_path / "ddm_status_items_real.json").exists()  # a refused re-run does not delete what an answered one wrote


def test_a_transport_failure_names_its_class_and_not_the_host(environment, tmp_path, capsys) -> None:
    _, out, err = trip(tmp_path, capsys, unreachable="/computerhistory/")
    assert "ConnectError" in out and HOST not in out + err


def test_unrecognised_strings_are_replaced_not_held() -> None:
    sample = {
        "aKeyNoRuleNames": NOVEL,
        "frequency": "Ongoing",
        "status": f"Completed for kyle@loonsec.io {MANAGEMENT_ID}",
        "date_time_utc": "2026-11-30T10:00:00.000+0000",
        "date_note": "ZZDATENOTE not a date",
        "categoryId": "12",
        "labelId": "ZZLABEL not an id",
        "scriptContents": BODY,
        "parameter11": PARAMETER,
        "output": LOG,
        "name": POLICY_NAME,
        "other": {"name": POLICY_NAME},
        "serial_number": SERIAL,
        "count": 4,
    }
    redacted, scrub = capture.redact(sample)
    written = json.dumps(redacted)
    for marker in (NOVEL, BODY, PARAMETER, LOG, POLICY_NAME, SERIAL, "kyle@loonsec.io", MANAGEMENT_ID, "ZZDATENOTE", "ZZLABEL"):
        assert marker not in written
    assert redacted["frequency"] == "Ongoing" and redacted["date_time_utc"] == sample["date_time_utc"]
    assert redacted["categoryId"] == "12" and redacted["count"] == 4
    assert redacted["name"] == redacted["other"]["name"] and redacted["serial_number"].startswith("LOONMAC")
    assert redacted["scriptContents"] == "[script body replaced]" and redacted["parameter11"] == "[parameter replaced]"
    assert "aKeyNoRuleNames" in scrub.defaulted and "labelId" in scrub.defaulted and "frequency" not in scrub.defaulted


def test_keys_that_look_like_identifiers_are_not_kept() -> None:
    redacted, _ = capture.redact({SERIAL + "@loonsec.io": {"id": 1}, "fine_key": 2, MANAGEMENT_ID: 3})
    assert "fine_key" in redacted and SERIAL not in json.dumps(redacted) and MANAGEMENT_ID not in json.dumps(redacted)


def test_the_script_writes_nowhere_but_the_fixtures_directory() -> None:
    assert capture.FIXTURES.endswith(os.path.join("tests", "fixtures", "jamf"))
