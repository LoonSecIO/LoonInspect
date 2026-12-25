"""The missing-privilege record of the Jamf baseline (#1242, part of #1227), on test_jamf_baseline_db.py's harness.
After a good first read of A and B, server A answers 403 to every computer read, list or detail, as Jamf does for
an API role without Read Computers. A sweep, a ComputerInventoryCompleted webhook and an update of A:1 then each
fail: what each moved and answered is kept in fixtures/jamf_baseline/missing_privilege_<step>.jsonl, and nothing
saved may move, on A or B. So is what Test connection answers with and without the privilege, for #1243, which
moves that check. Rewrite the files on purpose only, with UPDATE_JAMF_BASELINE=1, as there.
"""

from __future__ import annotations

import os

import httpx
import pytest

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

from tests.test_jamf_baseline_db import baseline  # noqa: E402, F401 - the fixture: servers, connections, purge

# The refused update's whole answer, and its run's error (#1267). A webhook's run says the same, and a sweep's names the list.
REFRESH_502 = (
    "Jamf Pro refused to read this computer (403): the connection's API Role needs Read Computers. In Jamf Pro, open Settings → "
    "System → API roles and clients, add it to the role, then try again."
)


async def test_a_missing_read_computers_fails_each_read_and_moves_nothing(baseline, monkeypatch) -> None:  # noqa: F811
    server, real_client = baseline.servers["A"], httpx.AsyncClient
    allowed = server.handler

    def without_read_computers(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/v4/computers-inventory"):
            return httpx.Response(403, json={"httpStatus": 403, "errors": []})
        return allowed(request)

    async def test_connection() -> list[dict]:
        """Test connection's answer with the privilege and without; its token exchange opens a client of its own."""
        payload = {
            "provider": "jamf",
            "baseUrl": baseline.connections["A"].base_url,
            "clientId": "client",
            "clientSecret": "secret",
        }
        answers = []
        for role, handler in (("with Read Computers", allowed), ("without Read Computers", without_read_computers)):
            with monkeypatch.context() as patch:
                transport = httpx.MockTransport(handler)
                patch.setattr(httpx, "AsyncClient", lambda transport=transport, **kw: real_client(transport=transport, **kw))
                answer = await baseline.client.post("/api/mdm/connections/test", json=payload)
            answers.append({"result": ["test connection", role, answer.status_code, answer.json()]})
        return answers

    async def refresh() -> list[dict]:
        refused.extend(await baseline.refresh("A", "1"))
        return refused

    await baseline.sweep("A", "B")
    await baseline.record("missing_privilege_test_connection", test_connection)
    server.handler, refused = without_read_computers, []
    before = await baseline.state()
    await baseline.record("missing_privilege_sweep", lambda: baseline.sweep("A"))
    await baseline.record("missing_privilege_webhook", lambda: baseline.webhook("A", 1))
    await baseline.record("missing_privilege_refresh", refresh)
    assert refused == [{"result": ["refresh", 502, {"detail": REFRESH_502}]}]
    after = await baseline.state()
    moved = {kind: [row for key, row in rows.items() if before[kind].get(key) != row] for kind, rows in after.items()}
    assert [kind for kind in ("change", "history", "span", "device") if moved[kind]] == []  # no removal, no app row lost
    assert {event["type"] for event in moved["event"]} == {"run.completed", "run.failed"}  # nothing else queued
    runs = sorted((run["connection"], run["trigger"], run["status"]) for run in moved["run"])
    assert runs == [("A", "manual", "failed"), ("A", "sweep", "failed"), ("A", "webhook", "failed")]  # B ran nothing
    errors = {run["trigger"]: run["error"] for run in moved["run"]}
    assert errors["manual"] == errors["webhook"] == REFRESH_502  # one computer, one sentence (#1378)
    assert errors["sweep"] == REFRESH_502.replace("read this computer", "list this connection's computers")
