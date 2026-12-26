"""#1243: app/api/connections.py and app/api/routes.py import nothing from app.mdm.jamf; Test connection answers as before.

The route keeps the half every provider shares. app.mdm.jamf.connection holds Jamf's half: the token exchange and,
for each failure, the sentence, the detail and the audit reason. The answers below are the route's from before the
move, word for word. That editing a sign-in field or deleting a connection retires the held sign-in, through the
factory now, is asserted by tests/test_jamf_sign_in_db.py (test_a_settings_change_retires_the_held_sign_in_at_once,
test_deleting_the_connection_retires_its_sign_in), so it is not repeated here.

app/mdm/factory.py imports nothing from app.mdm.credentials and calls no JamfClient constructor: validating the
stored credential and building the client happen in app.mdm.jamf.connection. The client, the held sign-in and the
refusal sentence themselves are asserted by tests/test_jamf_sign_in.py, tests/test_jamf_sign_in_db.py and
tests/test_credential_refusal_db.py.
"""

from __future__ import annotations

import ast
import functools
import json
import os
from pathlib import Path

import httpx
import pytest

from tests.test_connection_test_endpoint_db import accounts, audit_records, client  # noqa: F401

URL = "https://jamf-checks.example.com"
CONNECTED = "Connected — received a short-lived access token."
TOKEN_DETAIL = '{\n  "token_type": "Bearer",\n  "expires_in": 179\n}'
# A refusal longer than the 500 characters of it that may come back.
REFUSAL = json.dumps({"error": "invalid_client", "error_description": "x" * 600})
BACKEND = Path(__file__).parents[1]


def _imported(tree: ast.Module) -> list[str]:
    """Every name the module imports, as a dotted path, imports inside functions included."""
    return [
        f"{node.module}.{alias.name}" if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    ]


@pytest.mark.parametrize("path", ["app/api/connections.py", "app/api/routes.py"])
def test_the_connection_routes_import_nothing_from_the_jamf_package(path: str) -> None:
    names = _imported(ast.parse((BACKEND / path).read_text()))
    assert [name for name in names if f"{name}.".startswith("app.mdm.jamf.")] == []


def test_the_factory_neither_validates_a_credential_nor_builds_a_client_itself() -> None:
    tree = ast.parse((BACKEND / "app/mdm/factory.py").read_text())
    assert [name for name in _imported(tree) if f"{name}.".startswith("app.mdm.credentials.")] == []
    calls = [ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert [call for call in calls if call.rsplit(".", 1)[-1] == "JamfClient"] == []


def _token(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"access_token": "tok", "expires_in": 179, "token_type": "Bearer"})


def _without_read_computers(request: httpx.Request) -> httpx.Response:
    if request.url.path.startswith("/api/v4/computers-inventory"):
        return httpx.Response(403)
    return _token(request)


def _unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("synthetic: connection refused")


async def _no_lookup(*args: object, **kwargs: object) -> None:
    """Stands in for the DNS check of the URL, so no name leaves the process."""


@pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1")
@pytest.mark.asyncio(loop_scope="session")
@pytest.mark.parametrize(
    ("jamf", "answer", "audited"),
    [
        pytest.param(_token, {"success": True, "message": CONNECTED, "detail": TOKEN_DETAIL}, ("success", {}), id="valid"),
        pytest.param(
            _without_read_computers,
            {"success": True, "message": CONNECTED, "detail": TOKEN_DETAIL},
            ("success", {}),
            id="without Read Computers",
        ),
        pytest.param(
            lambda request: httpx.Response(401, content=REFUSAL.encode(), headers={"content-type": "application/json"}),
            {
                "success": False,
                "message": "Jamf rejected the request (401).",
                "detail": f"HTTP 401\n{REFUSAL[:500]}\n[truncated at 500 characters]",
            },
            ("failure", {"reason": "rejected", "status_code": 401}),
            id="token refused",
        ),
        pytest.param(
            _unreachable,
            {"success": False, "message": f"Could not reach {URL}.", "detail": "synthetic: connection refused"},
            ("failure", {"reason": "unreachable"}),
            id="unreachable",
        ),
        pytest.param(
            lambda request: httpx.Response(200, text="<html>sign in</html>"),
            {"success": False, "message": f"{URL} answered, but not with a Jamf token response.", "detail": None},
            ("failure", {"reason": "not_a_token_response"}),
            id="not a token",
        ),
    ],
)
async def test_test_connection_answers_and_audits_as_before(client, audit_records, monkeypatch, jamf, answer, audited) -> None:  # noqa: F811
    """A role without Read Computers still answers Connected: nothing past the token is read (fixtures/jamf_baseline)."""
    monkeypatch.setattr("app.api.connections.refuse_blocked_resolution", _no_lookup)
    monkeypatch.setattr(httpx, "AsyncClient", functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(jamf)))

    response = await client.post(
        "/api/mdm/connections/test",
        json={"provider": "jamf", "baseUrl": URL, "clientId": "client", "clientSecret": "secret"},
    )

    assert response.status_code == 200, response.text
    assert response.json() == answer | {"organizationId": None}  # an Addigy token's, so never Jamf's (#1228)
    [record] = [record for record in audit_records if record["action"] == "connection.tested"]
    reason = {key: value for key, value in record["metadata"].items() if key in ("reason", "status_code")}
    assert (record["outcome"], reason) == audited
