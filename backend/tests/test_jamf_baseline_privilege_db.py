"""The missing-privilege record of the Jamf baseline (#1242, part of #1227), on test_jamf_baseline_db.py's harness.
After a good first read of A and B, server A answers 403 to every computer read, list or detail, as Jamf does for
an API role without Read Computers. A sweep, a ComputerInventoryCompleted webhook and an update of A:1 then each
fail, and each run's error names the read Jamf refused and the privilege it needs (#1378): what each moved and
answered is kept in fixtures/jamf_baseline/missing_privilege_<step>.jsonl, and nothing saved may move, on A or B. So
is what Test connection answers with and without the privilege, for #1243, which moves that check. Rewrite the files
on purpose only, with UPDATE_JAMF_BASELINE=1, as there.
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

# What a refused read says, whichever run asked: one sentence but for the read's name (#1267, #1378).
REFUSED_403 = (
    "Jamf Pro refused to read {read} (403): the connection's API Role needs Read Computers. In Jamf Pro, open Settings → "
    "System → API roles and clients, add it to the role, then try again."
)
REFUSED_401 = (
    "Jamf Pro refused to read {read} (401), although it accepted the sign-in. Check that no proxy in front of Jamf Pro drops "
    "the Authorization header, and that the connection's API client is still enabled."
)
READS = {"sweep": "computer inventory", "webhook": "the computer a webhook named", "manual": "this computer"}
# The refused update's whole answer, and its run's error.
REFRESH_502 = REFUSED_403.format(read=READS["manual"])
WEBHOOK_502 = {"result": ["webhook", 502, {"detail": "Inventory fetch from Jamf Pro failed"}]}  # Jamf Pro is told no more


def _failed(before: dict, after: dict) -> tuple[dict, dict]:
    """By trigger, the error of each run that closed between two states, and the error its `run.failed` event carries."""
    runs = {run["trigger"]: run["error"] for key, run in after["run"].items() if before["run"].get(key) != run}
    events = [row for key, row in after["event"].items() if key not in before["event"] and row["type"] == "run.failed"]
    return runs, {hec["event"]["trigger"]: hec["event"]["error"] for row in events for hec in row["hec"]}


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
    errors, sent = _failed(before, after)
    assert errors == {trigger: REFUSED_403.format(read=read) for trigger, read in READS.items()}  # each names its read
    assert sent == {"sweep": errors["sweep"]}  # a SIEM is sent the first one's, and one refusal is one alarm a day


async def test_a_401_after_an_accepted_sign_in_says_so_for_each_read(baseline) -> None:  # noqa: F811
    """Server A accepts every sign-in and answers 401 to every computer read, as behind a proxy that drops the
    Authorization header. A sweep, a webhook and an update of A:1 each say which read was refused and what to check
    (#1378), on the run and on its `run.failed` event. Compared here, with no recorded file."""
    server = baseline.servers["A"]
    allowed = server.handler

    def signed_in_and_refused(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/v4/computers-inventory"):
            return httpx.Response(401, json={"httpStatus": 401, "errors": []})
        return allowed(request)

    await baseline.sweep("A")
    server.handler = signed_in_and_refused
    before = await baseline.state()
    await baseline.sweep("A")
    assert await baseline.webhook("A", 1) == [WEBHOOK_502]
    assert await baseline.refresh("A", "1") == [
        {"result": ["refresh", 502, {"detail": REFUSED_401.format(read=READS["manual"])}]}
    ]
    errors, sent = _failed(before, await baseline.state())
    assert errors == {trigger: REFUSED_401.format(read=read) for trigger, read in READS.items()}
    assert sent == {"sweep": errors["sweep"]}
