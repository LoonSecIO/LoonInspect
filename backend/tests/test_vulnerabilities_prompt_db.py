"""Who may ask the Vulnerabilities page's AI lever, through the running route
(`POST /api/vulnerabilities/prompt`).

The count in its answer is `GET /api/catalog`'s own, so asking takes that route's `app:read`
beside `vuln:read`. Every role holds both, so only an API token narrowed to one of them can be
without the other, and that is the caller these tests mint, as `tests/test_alerts_db.py` does.

The endpoint is an `httpx.MockTransport` that reads every question as *which builds are clean*,
which the fixture fleet answers with one build. The vocabulary and the declared guard are
`tests/test_vulnerabilities_prompt.py`'s; the switches, the saved card and the share-log row are
the Changes Prompt bar's, held in `tests/test_changes_prompt_db.py`. Gated on RUN_DB_TESTS.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio

from tests.test_changes_prompt_db import (
    ADMIN,
    Recorder,
    _ai_rows,
    _reply,
    _reset,
    _saved,
    _signed_in,
    _switches,
    accounts,  # noqa: F401
    audit_records,  # noqa: F401
    client,  # noqa: F401
    viewer,  # noqa: F401
)
from tests.test_vuln_answer_db import _judge, acting_tenant, fleet  # noqa: F401
from tests.test_vuln_library import BUNDLE
from tests.test_vuln_library_db import _pointer, _serving

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ROUTE = "/api/vulnerabilities/prompt"
QUESTION = {"question": "which builds are clean"}
CLEAN = {"app": None, "state": "clean", "band": "any", "order": "exposure", "unsupported": None}


@pytest_asyncio.fixture(loop_scope="session")
async def model(db, fleet, accounts, monkeypatch) -> AsyncIterator[Recorder]:  # noqa: F811
    """Everything the lever needs before it can answer: a corpus judging the fixture fleet, the
    flag, the consent, a saved card, and the endpoint that card names."""
    from app.core.vuln_library import load_epoch_if_new

    _, device = fleet
    await load_epoch_if_new(db, _pointer(), transport=_serving(BUNDLE))
    await _judge(db, device)
    await _reset(db)
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint = Recorder()
    endpoint.body = _reply(json.dumps(CLEAN))
    monkeypatch.setattr("app.api.vulnerabilities_prompt.transport_override", httpx.MockTransport(endpoint))
    try:
        yield endpoint
    finally:
        await _reset(db)


@pytest_asyncio.fixture(loop_scope="session")
async def narrowed(accounts):  # noqa: F811
    """A factory for clients bearing an admin's API token narrowed to exactly the given scopes."""
    from app.main import app

    admin = await _signed_in(*ADMIN)
    opened = [admin]

    async def _client(*scopes: str) -> httpx.AsyncClient:
        body = {"name": f"lever {'+'.join(scopes)}", "scopes": list(scopes), "expiresInDays": 1}
        minted = await admin.post("/api/auth/tokens", json=body)
        assert minted.status_code == 201, minted.text
        bearer = {"Authorization": f"Bearer {minted.json()['token']}"}
        transport = httpx.ASGITransport(app=app)
        opened.append(httpx.AsyncClient(transport=transport, base_url="https://lever.example.com", headers=bearer))
        return opened[-1]

    try:
        yield _client
    finally:
        for each in opened:
            await each.aclose()


@pytest.mark.parametrize(("held", "missing"), [("vuln:read", "app:read"), ("app:read", "vuln:read")])
async def test_a_token_holding_only_one_is_refused_and_nothing_is_sent(db, model, narrowed, audit_records, held, missing):  # noqa: F811
    caller = await narrowed(held)
    refused = await caller.post(ROUTE, json=QUESTION)

    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == "Insufficient permissions"
    assert model.requests == []
    assert await _ai_rows(db) == []
    # Which one is missing is in the audit entry, where the guide sends the reader.
    denied = [r["metadata"] for r in audit_records if r["action"] == "authz.denied" and r["target_id"] == ROUTE]
    assert [entry["missing_permissions"] for entry in denied] == [[missing]]


async def test_a_token_holding_both_gets_the_lists_own_count(db, model, narrowed) -> None:
    caller = await narrowed("vuln:read", "app:read")
    answered = await caller.post(ROUTE, json=QUESTION)
    listed = await caller.get("/api/catalog", params={"vuln": "clean", "pageSize": 1})

    assert answered.status_code == 200, answered.text
    assert answered.json()["summary"] == {"total": listed.json()["total"]} == {"total": 1}
    assert len(model.requests) == 1


async def test_a_viewer_and_an_admin_still_ask(model, client, viewer) -> None:  # noqa: F811
    for session in (viewer, client):
        answered = await session.post(ROUTE, json=QUESTION)
        assert (answered.status_code, answered.json()["summary"]) == (200, {"total": 1}), answered.text


async def test_whether_the_lever_is_drawn_takes_the_pages_permission_alone(model, narrowed) -> None:
    """It counts nothing, so it is not held to the list's guard. A `vuln:read` token is told the
    lever is available and is then refused the question; the guide says so."""
    caller = await narrowed("vuln:read")
    status = await caller.get(ROUTE)
    assert (status.status_code, status.json()["available"]) == (200, True), status.text
