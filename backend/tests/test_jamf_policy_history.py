"""Offline checks for the single-computer Jamf policy history pilot (#996)."""

import io
import json
import sys

import httpx
import pytest

from app.mdm.jamf.client import JamfClient
from scripts import jamf_policy_history as pilot
from scripts.jamf_policy_rows import parse_history

BASE = "https://example.invalid"
AUTH = BASE + "/api/oauth/token"
HISTORY = BASE + "/JSSResource/computerhistory/id/17/subset/PolicyLogs"
WHEN = "2026-01-01T00:00:00.123Z"
ROW = {"policy_id": 23, "date_time_epoch": 1767225600123, "status": "Failed"}
OTHER = {"policy_id": "23", "date_time_utc": "2026-01-01T02:00:00+0100", "status": "Failed"}
HEADER = f"17 23 {WHEN}\n"
DETAILS = """Executing Policy Example
Running script Example...
Script exit code: 66
Script result: CHECK-EXAMPLE-07: required test input file is missing
Error running script: return code was 66.
"""


def history(*rows):
    return httpx.Response(200, json={"computer_history": {"id": "17", "policy_logs": rows}})


def completion(index):
    return {
        "policy_id": 23,
        "policy_name": "Example policy",
        "username": "doodle",
        "status": "Failed",
        "date_completed": "display only",
        "date_completed_epoch": 1735689600123 + index,
        "date_completed_utc": f"2025-01-01T00:00:00.{123 + index}+0000",
    }


def body(*rows):
    return json.dumps({"computer_history": {"policy_logs": rows}}).encode()


@pytest.fixture
def client():
    return JamfClient(BASE, "toy", "pretend", user_agent_override="ExampleAgent")


@pytest.fixture
def serve(monkeypatch):
    """Intercept the guarded client at the transport, including any unexpected destination."""
    requests = []
    replies = []

    def handler(request):
        assert "trace" in request.extensions
        assert all(request.extensions["timeout"].values())
        requests.append(request)
        return replies.pop(0)

    monkeypatch.setattr(httpx.AsyncClient, "_transport_for_url", lambda *_: httpx.MockTransport(handler))

    def queue(*responses):
        replies.extend(responses)
        return requests

    return queue


def token(value="toy"):
    return httpx.Response(200, json={"access_token": value})


@pytest.fixture
def command(monkeypatch, capsys):
    monkeypatch.setenv("JAMF_URL", BASE + "/")
    monkeypatch.setenv("JAMF_CLIENT_ID", "doodle")
    monkeypatch.setenv("JAMF_CLIENT_SECRET", "pretend")

    def run(details, expected_exit):
        monkeypatch.setattr(sys, "stdin", io.StringIO(details) if isinstance(details, str) else details)
        args = ["17", "23"]
        if details is not None:
            args.append("--details-stdin")
        assert pilot.main(args) == expected_exit
        out, err = capsys.readouterr()
        assert not err
        return json.loads(out)

    return run


def test_command_observed_history_with_and_without_details(command, serve):
    rows = [completion(i) for i in range(6)]
    data = body(*rows, dict(rows[2], policy_id=24))
    headers = {"Content-Type": "text/plain", "Content-Encoding": "identity"}
    requests = serve(token(), httpx.Response(200, content=data, headers=headers))
    runs = [
        {
            "time_utc": f"2025-01-01T00:00:00.{123 + i}Z",
            "status": "failed",
            "reason": "unknown",
            "next_check": "Jamf Pro History > Policy Logs > Details",
        }
        for i in range(6)
    ]
    expected = {"state": "ok", "computer_id": 17, "policy_id": 23, "executions": runs}
    assert command(None, 0) == expected
    assert requests[1].headers["accept-encoding"] == "identity"
    serve(token(), httpx.Response(200, content=data, headers=headers))
    runs[2] = {
        "time_utc": "2025-01-01T00:00:00.125Z",
        "status": "failed",
        "source": "operator_details",
        "action": "script",
        "reason": "missing_required_input",
        "exit_code": 66,
    }
    assert command("17 23 2025-01-01T00:00:00.125Z\n" + DETAILS, 0) == expected


@pytest.mark.parametrize("media", ["Application/JSON; charset=UTF-8", 'TEXT/PLAIN; charset="utf-8"'])
@pytest.mark.parametrize(
    "timestamps",
    [
        {"date_completed_epoch": 1767225600123},
        {"date_completed_utc": "2026-01-01T01:00:00.123+01:00"},
        {"date_time_epoch": "1767225600123"},
        {"date_time_utc": WHEN},
        {
            "date_completed_epoch": 1767225600123,
            "date_completed_utc": "2026-01-01T00:00:00.123+0000",
            "date_time_epoch": 1767225600123,
            "date_time_utc": WHEN,
        },
    ],
)
async def test_media_and_timestamp_variants(client, serve, media, timestamps):
    data = body({"policy_log": {"policy_id": 23, "status": "Completed", **timestamps}})
    serve(token(), httpx.Response(200, content=data, headers={"Content-Type": media}))
    report = await pilot.policy_history(client, 17, 23)
    assert report["executions"] == [{"time_utc": WHEN, "status": "completed"}]


@pytest.mark.parametrize(
    "timestamps",
    [
        {},
        {"date_completed_epoch": True},
        {"date_completed_epoch": 0},
        {"date_completed_epoch": 253402300800000},
        {"date_completed_utc": "2025-01-01T00:00:00"},
        {"date_completed_utc": "2025-01-01T00:00:00+0060"},
        {"date_completed_utc": "2025-01-01T00:00:00.1230001Z"},
        {"date_completed_utc": "0001-01-01T00:00:00+01:00"},
        {"date_completed_epoch": 1735689600123, "date_completed_utc": "2025-01-01T00:00:00.124Z"},
        {"date_completed_epoch": 1735689600123, "date_time_utc": WHEN},
        {"date_completed_utc": WHEN, "date_time_epoch": False},
        {"date_time_utc": WHEN, "date_completed_epoch": None},
        {"date_time_epoch": 1767225600123, "date_completed_utc": "private"},
    ],
)
def test_every_selected_timestamp_must_be_valid_and_agree(timestamps):
    row = {"policy_id": 23, "status": "Failed", "date_completed": WHEN, **timestamps}
    report = parse_history(body(completion(0), row), "text/plain", 17, 23)
    assert report["state"] == "malformed"
    assert "executions" not in report and "private" not in json.dumps(report)
    other = dict(row, policy_id=24)
    assert parse_history(body(other), "text/plain", 17, 23)["state"] == "empty"


@pytest.mark.parametrize(
    "data",
    [
        b"<html>private</html>",
        body(ROW) + b" private",
        body(ROW).decode().encode("utf-16"),
        body(ROW).replace(b"Failed", b"Failed\xff"),
        b'{"computer_history":{"policy_logs":[],"policy_logs":[]}}',
        b'{"computer_history":{"policy_logs":[null]}}',
        body(dict(ROW, username=float("nan"))),
        body(dict(ROW, username=float("inf"))),
        body(dict(ROW, username=float("-inf"))),
    ],
)
async def test_plain_text_still_requires_strict_json_history(client, serve, data):
    serve(token(), httpx.Response(200, content=data, headers={"Content-Type": "text/plain"}))
    report = await pilot.policy_history(client, 17, 23)
    assert report["state"] == "malformed"
    assert "executions" not in report and "private" not in json.dumps(report)


@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "text/html"},
        {"Content-Type": "text/plain; charset=utf-16"},
        {"Content-Encoding": "gzip"},
        {"Content-Length": str(pilot.MAX_HISTORY + 1)},
    ],
)
async def test_reject_unsupported_or_oversize_history_before_reading(client, serve, headers):
    async def chunks():
        pytest.fail("read a rejected response")
        yield body(ROW)

    serve(token(), httpx.Response(200, content=chunks(), headers={"Content-Type": "text/plain", **headers}))
    assert (await pilot.policy_history(client, 17, 23))["state"] == "malformed"


def test_standalone_parser_size_limit():
    data = body(ROW).ljust(pilot.MAX_HISTORY)
    assert parse_history(data, "text/plain", 17, 23)["state"] == "ok"
    assert parse_history(data + b" ", "text/plain", 17, 23)["state"] == "malformed"


def test_completion_details_need_one_failed_run_and_consistent_evidence():
    row = completion(0)
    header = "17 23 2025-01-01T00:00:00.123Z\n"
    for rows in ([row, row], [completion(1)], [dict(row, details="Script exit code: 7")]):
        report = parse_history(body(*rows), "text/plain", 17, 23, details=header + DETAILS)
        assert report["state"] == "invalid_details"
        assert "executions" not in report and "Example" not in json.dumps(report)
    report = parse_history(body(row), "text/plain", 17, 23, details=header + DETAILS.replace("was 66", "was 7"))
    run = report["executions"][0]
    assert run["reason"] == "unknown" and "exit_code" not in run
    assert run["next_check"] == "Jamf Pro History > Policy Logs > Details"


def test_command_selects_one_execution(command, serve):
    requests = serve(token(), history({"policy_log": OTHER}, ROW, dict(ROW, policy_id=230)))
    report = command(HEADER + DETAILS, 0)
    assert [(r.method, str(r.url)) for r in requests] == [("POST", AUTH), ("GET", HISTORY)]
    assert requests[1].headers["authorization"] == "Bearer toy"
    assert requests[1].headers["accept"] == "application/json"
    assert report == {
        "state": "ok",
        "computer_id": 17,
        "policy_id": 23,
        "executions": [
            {
                "time_utc": "2026-01-01T01:00:00Z",
                "status": "failed",
                "reason": "unknown",
                "next_check": "Jamf Pro History > Policy Logs > Details",
            },
            {
                "time_utc": WHEN,
                "status": "failed",
                "source": "operator_details",
                "action": "script",
                "exit_code": 66,
                "reason": "missing_required_input",
            },
        ],
    }


@pytest.mark.parametrize("errors", ["strict", "surrogateescape"])
def test_command_rejects_invalid_utf8_before_sign_in(command, serve, errors):
    requests = serve()
    data = io.BytesIO((HEADER + DETAILS).encode() + b"private\xff")
    report = command(io.TextIOWrapper(data, encoding="utf-8", errors=errors), 1)
    assert report["state"] == "invalid_details"
    assert "UTF-8" in report["next_check"]
    assert "private" not in json.dumps(report)
    assert not requests


@pytest.mark.parametrize("separator", ["\r\n", "  \r\n\r\n  "])
def test_command_accepts_matching_details_across_line_formats(command, serve, separator):
    serve(token(), history(dict(ROW, details=DETAILS.replace("\n", separator))))
    run = command(HEADER + DETAILS, 0)["executions"][0]
    assert run["source"] == "operator_details"
    assert run["reason"] == "missing_required_input"


def test_command_never_prints_error_or_partial_history(command, serve):
    async def interrupted():
        yield b'{"computer_history":'
        raise httpx.ReadTimeout("pretend /Users/Example doodle@example.invalid")

    serve(token(), httpx.Response(200, content=interrupted(), headers={"Content-Type": "application/json"}))
    report = command(HEADER + DETAILS, 1)
    assert report["state"] == "unavailable"
    assert not any(word in json.dumps(report).lower() for word in ("pretend", "users", "example", "doodle", "computer_history"))


def test_command_rejects_oversize_details_before_sign_in(command, serve):
    requests = serve()
    assert command(HEADER + DETAILS + " " * pilot.MAX_DETAILS, 1)["state"] == "invalid_details"
    assert not requests


def test_blank_history_details_are_absent_and_allow_matching_input(command, serve):
    row = dict(ROW, details=" \t\r\n  \n")
    serve(token(), history(row))
    run = command(None, 0)["executions"][0]
    assert run["reason"] == "unknown" and "source" not in run
    serve(token(), history(row))
    run = command(HEADER + DETAILS, 0)["executions"][0]
    assert (run["source"], run["reason"], run["exit_code"]) == ("operator_details", "missing_required_input", 66)


@pytest.mark.parametrize("source", ["policy_log", "operator_details"])
def test_empty_script_result_keeps_code_without_guessing_reason(source):
    text = "Script exit code: 1\r\nScript result: \t\r\nError running script: return code was 1."
    row = dict(ROW, details=text) if source == "policy_log" else ROW
    details = HEADER + text if source == "operator_details" else None
    run = parse_history(body(row), "text/plain", 17, 23, details=details)["executions"][0]
    assert (run["source"], run["action"], run["exit_code"]) == (source, "script", 1)
    assert run["reason"] == "unknown" and run["next_check"] == "Jamf Pro History > Policy Logs > Details"


def test_empty_script_result_does_not_hide_conflicting_return_code():
    text = "Script exit code: 1\nScript result:\nError running script: return code was 2."
    run = parse_history(body(dict(ROW, details=text)), "application/json", 17, 23)["executions"][0]
    assert run["reason"] == "unknown" and "exit_code" not in run


async def test_history_filters_ids_and_ignores_names_and_other_free_text(client, serve):
    serve(
        token(),
        history(
            dict(ROW, policy_id=123),
            dict(ROW, status="Pending"),
            dict(OTHER, status="Completed", details=DETAILS),
            dict(ROW, policy_name=DETAILS, exit_code=66, user="doodle@example.invalid"),
        ),
        history(dict(ROW, policy_id=123)),
    )
    report = await pilot.policy_history(client, 17, "23")
    assert [r["status"] for r in report["executions"]] == ["pending", "completed", "failed"]
    assert report["executions"][-1]["reason"] == "unknown"
    assert all("action" not in row and "exit_code" not in row for row in report["executions"])
    assert "example" not in json.dumps(report).lower()
    assert (await pilot.policy_history(client, 17, 23))["state"] == "empty"


@pytest.mark.parametrize("result", ["required test input file is missing", "X-1: Missing required parameter 5."])
async def test_action_text_without_a_fixed_marker_name_or_code(client, serve, result):
    text = f"Running script Sample...\nScript exit code: 12\nScript result: {result}"
    serve(token(), history(dict(ROW, details=text)))
    run = (await pilot.policy_history(client, 17, 23))["executions"][0]
    assert run["source"] == "policy_log"
    assert (run["reason"], run["exit_code"]) == ("missing_required_input", 12)


@pytest.mark.parametrize(
    "text",
    [
        DETAILS.replace("Script result: CHECK-EXAMPLE-07: required test input file is missing\n", ""),
        DETAILS.replace("required test input file is missing", "Missing required input check passed"),
        "Script exit code: 66\nScript result: Missing required parameter 5, using default\nError: download failed",
        DETAILS + "Input present. Download failed.",
        DETAILS.replace("Error running", "using default\nError running"),
        DETAILS.replace("was 66", "was 7"),
        DETAILS + "Script exit code: 1",
        DETAILS + DETAILS,
        "Script exit code: 0\nScript result: Missing required input",
        "Script exit code: 66\nScript result: /Users/Example doodle@example.invalid pretend",
    ],
)
async def test_incomplete_or_conflicting_evidence(client, serve, text):
    serve(token(), history(ROW))
    run = (await pilot.policy_history(client, 17, 23, details=HEADER + text))["executions"][0]
    assert run["reason"] == "unknown"
    assert run["next_check"] == "Jamf Pro History > Policy Logs > Details"
    assert not any(word in json.dumps(run).lower() for word in ("example", "users", "pretend", "doodle", "download"))
    if "was 7" in text or text == DETAILS + DETAILS:
        assert "exit_code" not in run


@pytest.mark.parametrize(
    ("header", "rows"),
    [
        (f"18 23 {WHEN}", [ROW]),
        (f"17 24 {WHEN}", [ROW]),
        ("17 23 2026-01-01T00:00:00.124Z", [ROW, OTHER]),
        ("17 23 2026-01-01T00:00:00.1230001Z", [ROW]),
        (HEADER.strip(), [ROW, dict(OTHER, date_time_utc=WHEN)]),
        (HEADER.strip(), [dict(ROW, status="Completed")]),
        (HEADER.strip(), [dict(ROW, details="Script exit code: 12")]),
    ],
)
async def test_details_need_exactly_one_matching_failed_run(client, serve, header, rows):
    serve(token(), history(*rows))
    report = await pilot.policy_history(client, 17, 23, details=header + "\n" + DETAILS)
    assert report["state"] == "invalid_details"
    assert "Example" not in json.dumps(report)


@pytest.mark.parametrize("bad", [dict(OTHER, computer_id=18), dict(OTHER, date_completed_utc=WHEN)])
def test_malformed_history_takes_precedence_over_conflicting_details(command, serve, bad):
    conflict = dict(ROW, details="Script exit code: 12")
    for rows in ((conflict, bad), (bad, conflict)):
        serve(token(), history(*rows))
        report = command(HEADER + DETAILS, 1)
        assert report["state"] == "malformed"
        assert "executions" not in report and "Example" not in json.dumps(report)


@pytest.mark.parametrize("bad", [0, -1, True, 2.4, "１７", "17/../8", "17?doodle", "17#8"])
async def test_bad_id_never_signs_in(client, serve, bad):
    requests = serve()
    for ids in ((bad, 23), (17, bad)):
        assert (await pilot.policy_history(client, *ids))["state"] == "invalid_input"
    assert not requests


@pytest.mark.parametrize("base", ["http://example.invalid", BASE + "/other", "https://127.0.0.1", BASE + "?x"])
async def test_refuse_unsafe_server_before_authentication(serve, base, monkeypatch):
    monkeypatch.setenv("ALLOW_INSECURE_MDM_BASE_URL", "true")
    requests = serve()
    report = await pilot.policy_history(JamfClient(base, "toy", "pretend"), 17, 23)
    assert report["state"] == "invalid_input"
    assert not requests


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, json={"computer_history": {"id": 18, "policy_logs": [ROW]}}),
        httpx.Response(200, json={"computer_history": {"general": {"id": 18}, "policy_logs": [ROW]}}),
        httpx.Response(200, json={"computer_history": {"policy_logs": {}}}),
        httpx.Response(200, json={}),
        httpx.Response(200, text="{}", headers={"Content-Type": "text/html"}),
        httpx.Response(200, content=b"doodle@example.invalid", headers={"Content-Type": "application/json"}),
        httpx.Response(
            200, content=b'{"computer_history":{"id":18,"id":17,"policy_logs":[]}}', headers={"Content-Type": "application/json"}
        ),
        history({"policy_log": None}),
        history({"policy_id": 23}),
        history(dict(ROW, policy_id=True)),
        history(dict(ROW, computer_id=18)),
        history(dict(ROW, date_time_epoch=False)),
        history(dict(ROW, date_time_utc="2026-01-01T00:00:01Z")),
        history(dict(OTHER, date_time_utc="2026-02-30T00:00:00Z")),
        history(dict(ROW, status="Failed doodle@example.invalid")),
    ],
)
async def test_malformed_is_never_empty(client, serve, reply):
    serve(token(), reply)
    report = await pilot.policy_history(client, 17, 23)
    assert report["state"] == "malformed"
    assert "example" not in json.dumps(report)


@pytest.mark.parametrize(
    ("reply", "state"),
    [(httpx.Response(200, json={}), "malformed"), (httpx.Response(404), "unavailable"), (httpx.Response(429), "unavailable")],
)
async def test_cooldown_is_not_a_new_denial(client, serve, reply, state):
    requests = serve(reply)
    assert (await pilot.policy_history(client, 17, 23))["state"] == state
    again = await pilot.policy_history(client, 17, 23)
    assert again["state"] == "unavailable" and "retry" in again["next_check"]
    assert [(r.method, str(r.url)) for r in requests] == [("POST", AUTH)]


@pytest.mark.parametrize("status", [401, 403, 307])
async def test_refused_sign_in_never_reads_history(client, serve, status):
    requests = serve(httpx.Response(status, headers={"Location": BASE + "/other"}, text="pretend"))
    report = await pilot.policy_history(client, 17, 23)
    assert report["state"] == ("unavailable" if status == 307 else "denied")
    assert "pretend" not in json.dumps(report)
    assert [(r.method, str(r.url)) for r in requests] == [("POST", AUTH)]


@pytest.mark.parametrize("status", [401, 403])
def test_refused_history_names_status_and_next_check(command, serve, status):
    if status == 401:
        serve(token(), httpx.Response(401))
    requests = serve(token("plum"), httpx.Response(status, text="private response"))
    report = command(None, 1)
    assert report["state"] == "denied"
    message = report["next_check"]
    assert "policy history" in message and str(status) in message
    assert all(value not in message for value in ("private response", "plum", BASE))
    if status == 401:
        assert "sign-in" in message and "Authorization" in message and "enabled" in message
        assert "Read Computers" not in message
    else:
        assert "API Role" in message and "Read Computers" in message
    assert [r.method for r in requests] == ["POST", "GET"] * (2 if status == 401 else 1)


@pytest.mark.parametrize(("status", "state"), [(200, "ok"), (401, "denied"), (403, "denied"), (302, "unavailable")])
async def test_held_token_retries_only_the_same_request(client, serve, status, state):
    final = history(ROW) if status == 200 else httpx.Response(status, headers={"Location": BASE + "/other"})
    requests = serve(token(), httpx.Response(401), token("plum"), final)
    await client.sign_in()
    assert (await pilot.policy_history(client, 17, 23))["state"] == state
    assert [(r.method, str(r.url)) for r in requests] == [("POST", AUTH), ("GET", HISTORY)] * 2
    assert [r.headers["authorization"] for r in requests[1::2]] == ["Bearer toy", "Bearer plum"]
    assert all(r.headers["user-agent"].startswith("ExampleAgent/") for r in requests)
    assert client._live_token() == (None if status == 401 else "plum")


async def test_size_limit_stops_stream_after_reauthentication(client, serve):
    async def chunks():
        yield b" " * pilot.MAX_HISTORY
        yield b" "
        pytest.fail("read past limit")

    response = httpx.Response(200, content=chunks(), headers={"Content-Type": "application/json"})
    serve(token(), httpx.Response(401), token("plum"), response)
    assert (await pilot.policy_history(client, 17, 23))["state"] == "malformed"
    assert response.is_closed
