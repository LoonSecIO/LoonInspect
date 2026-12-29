"""Send now (#408): POST /api/system/data-sharing/send through the whole door.

The route runs the exchange the tick runs, so what is pinned here is what the button adds
around it: the row it answers with is the row the run wrote, byte for byte what the
collector received; a failure is still an answer and says why in words; the
refusals write nothing and dial nothing; a read-only role cannot send; the lock keeps the
button and the tick from overlapping for one tenant, without either waiting on the other;
and the download says which kind of send each row was, as the NDJSON its document names.

The collector is stood in for by an `httpx.MockTransport` on
`app.api.system.transport_override`, and nothing in this file reaches a real network.
Needs a real Postgres: the consent row and the share log are tenant-scoped rows.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("send-now-admin@example.com", "send-now-admin-password")
AUDITOR = ("send-now-auditor@example.com", "send-now-auditor-password")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def accounts(tenant_ready) -> None:
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Account

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for (email, password), role in ((ADMIN, "admin"), (AUDITOR, "auditor")):
            if (await db.execute(select(Account).where(Account.email == email))).scalars().first() is None:
                await create_account(db, email=email, display_name=role, password=password, roles=(role,))
        await db.commit()


async def _signed_in(email: str, password: str) -> httpx.AsyncClient:
    from app.main import app

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://send-now.example.com")
    response = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, f"login failed: {response.status_code} {response.text}"
    client.headers["X-CSRF-Token"] = client.cookies.get("loon_csrf", "")
    return client


@pytest_asyncio.fixture(loop_scope="session")
async def client(accounts):
    signed_in = await _signed_in(*ADMIN)
    try:
        yield signed_in
    finally:
        await signed_in.aclose()


async def _exchange_rows(db) -> list:
    from app.models.schema import ShareLog

    await db.rollback()
    return (await db.execute(select(ShareLog).where(ShareLog.tier != "ai").order_by(ShareLog.occurred_at))).scalars().all()


@pytest_asyncio.fixture(loop_scope="session")
async def clean(db, monkeypatch):
    """A consenting tenant with no exchange rows, no backoff, and the override lifted —
    then the tier this suite found, put back, and its rows removed. Other suites share
    the tenant; the AI rows that share the log are left alone."""
    from app.core import sharing
    from app.core.config import settings as app_settings
    from app.core.sharing import get_or_create_settings
    from app.models.schema import ShareLog

    monkeypatch.setattr(sharing, "_RETRY_DELAYS", (0, 0, 0))
    monkeypatch.setattr(app_settings, "community_sharing", True)

    await db.rollback()
    row = await get_or_create_settings(db)
    original, exclusions = row.tier, row.exclude_globs
    await db.execute(delete(ShareLog).where(ShareLog.tier != "ai"))
    row.tier = "reveal"
    row.pending_reveal_keys = []
    await db.commit()
    yield
    await db.rollback()
    await db.execute(delete(ShareLog).where(ShareLog.tier != "ai"))
    row = await get_or_create_settings(db)
    row.tier, row.exclude_globs = original, exclusions
    await db.commit()


class Collector:
    """The far end: records every body it was sent, and answers with `status`."""

    def __init__(self, status: int = 200, body: bytes = b'{"contract":"v1"}') -> None:
        self.status = status
        self.body = body
        self.received: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.received.append(json.loads(request.content))
        return httpx.Response(self.status, content=self.body, headers={"Content-Type": "application/json"})


def _never_dials(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"a refused send must not dial anything; it dialled {request.url}")


def _audit_events(action: str) -> list[dict]:
    from app.core.audit import audit_path_for
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    path = audit_path_for(str(OPERATIONAL_TENANT_ID))
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [row for row in rows if row.get("action") == action]


async def test_send_now_answers_with_the_row_it_wrote_and_the_row_is_what_left(client, db, clean, monkeypatch) -> None:
    from app.core.config import settings as app_settings

    collector = Collector()
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(collector))
    audited_before = len(_audit_events("sharing.exchange.sent"))

    response = await client.post("/api/system/data-sharing/send")

    assert response.status_code == 200, response.text
    exchange = response.json()["exchange"]
    assert exchange["outcome"] == "sent"
    assert exchange["trigger"] == "manual"
    assert exchange["endpoint"] == app_settings.sharing_endpoint
    assert exchange["error"] is None
    assert exchange["revealsShed"] is False
    # What the box shows is what the collector received: one body, and the same one.
    assert collector.received == [exchange["payload"]]
    assert exchange["payload"]["contract"] == "v1"

    settings_out = response.json()["settings"]
    assert settings_out["lastExchangeOutcome"] == "sent"
    assert settings_out["lastExchangeError"] is None
    assert datetime.fromisoformat(settings_out["lastExchangeAt"]) == datetime.fromisoformat(exchange["occurredAt"])
    assert exchange["payload"]["submission"] == settings_out["submissionUuid"]

    (row,) = await _exchange_rows(db)
    assert (row.trigger, row.outcome) == ("manual", "sent")

    audited = _audit_events("sharing.exchange.sent")
    assert len(audited) == audited_before + 1
    assert audited[-1]["outcome"] == "success"
    assert audited[-1]["metadata"]["exchange_outcome"] == "sent"


@pytest.mark.parametrize("late_save", [{"excludeGlobs": ["one.*"]}, {"tier": "keys"}])
async def test_send_requires_the_tier_and_exclusions_seen_before_a_late_save(client, db, clean, monkeypatch, late_save):
    """A previous save finishes after the page reread the newer settings. No inventory leaves on a mismatch."""
    url = "/api/system/data-sharing"
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(_never_dials))
    assert (await client.put(url, json={"excludeGlobs": ["one.*", "two.*"]})).status_code == 200
    seen = (await client.get(url)).json()
    expected = {"tier": seen["tier"], "excludeGlobs": seen["excludeGlobs"]}
    assert (await client.put(url, json=late_save)).status_code == 200
    refused = await client.post(url + "/send", json=expected)
    assert refused.status_code == 409
    assert "Check the saved tier and exclusions" in refused.json()["detail"]
    assert await _exchange_rows(db) == []

    collector = Collector()
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(collector))
    accepted = await client.post(url + "/send", json={**expected, **late_save})
    assert accepted.status_code == 200
    assert collector.received == [accepted.json()["exchange"]["payload"]]


async def test_send_rechecks_the_settings_after_a_pending_withdrawal(client, db, clean, monkeypatch):
    from app.core import participation, sharing

    async def withdraw(session, **kwargs):
        row = await sharing.get_or_create_settings(session)
        row.exclude_globs = ["changed.*"]
        await session.commit()
        return True

    url = "/api/system/data-sharing"
    seen = (await client.get(url)).json()
    expected = {"tier": seen["tier"], "excludeGlobs": seen["excludeGlobs"]}
    monkeypatch.setattr(participation, "pending", lambda _: True)
    monkeypatch.setattr(participation, "withdraw", withdraw)
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(_never_dials))
    response = await client.post(url + "/send", json=expected)
    assert response.status_code == 409
    assert "Check the saved tier and exclusions" in response.json()["detail"]
    assert await _exchange_rows(db) == []


async def test_a_failed_send_is_still_an_answer_and_says_why(client, db, clean, monkeypatch) -> None:
    """Send now records the failed attempt and safe next check, withholding the collector's body."""
    marker = "private-upstream-sharing-detail"
    key = "synthetic-upstream-sharing-key"
    collector = Collector(status=403, body=json.dumps({"message": f"{marker}: {key}"}).encode())
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(collector))

    response = await client.post("/api/system/data-sharing/send")

    assert response.status_code == 200, response.text
    exchange = response.json()["exchange"]
    assert exchange["outcome"] == "failed"
    assert "answered HTTP 403" in exchange["error"]
    assert "No collector takes the exchange at that address. Check SHARING_ENDPOINT." in exchange["error"]
    assert "Response body withheld" in exchange["error"]
    assert exchange["error"].endswith("Tried 4 times.")
    assert len(collector.received) == 4
    assert response.json()["settings"]["lastExchangeError"] == exchange["error"]

    (row,) = await _exchange_rows(db)
    assert (row.trigger, row.outcome) == ("manual", "failed")
    assert row.error == exchange["error"]
    audited = _audit_events("sharing.exchange.sent")
    assert audited[-1]["outcome"] == "failure"
    for private in (marker, key):
        assert private not in response.text
        assert private not in row.error
        assert private not in json.dumps(audited[-1])


async def test_a_corpus_link_no_request_can_be_built_for_does_not_end_the_exchange(client, clean, monkeypatch, caplog) -> None:
    """`0177.0.0.1` passes the link's own check and is no address httpx accepts. The corpus is
    refused in its own words, the press is answered, and the patch-policy download that comes
    after it in the same exchange still runs."""
    link = {"signature": "a" * 64, "asof": "2026-11-23T20:00:00Z"}
    offered = {"patch_walk/2": {**link, "url": "https://store.example.com/p"}}
    answer = {"contract": "v1", "corpus": {**link, "url": "https://0177.0.0.1/e"}, "patch_policy": offered}
    dialled: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        dialled.append(f"{request.method} {request.url.path}")
        return httpx.Response(200, json=answer) if request.method == "POST" else httpx.Response(404)

    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(handler))
    with caplog.at_level("WARNING"):
        response = await client.post("/api/system/data-sharing/send")

    assert response.status_code == 200, response.text
    assert response.json()["exchange"]["outcome"] == "sent"
    assert dialled == ["POST /v1/exchange", "GET /p"]
    refused = "vulnerability library not updated: the corpus link points somewhere this container refuses"
    assert refused in caplog.text


async def test_an_off_tier_is_refused_and_nothing_is_written(client, db, clean, monkeypatch) -> None:
    from app.core.sharing import REFUSED_OFF, get_or_create_settings

    row = await get_or_create_settings(db)
    row.tier = "off"
    await db.commit()
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(_never_dials))

    response = await client.post("/api/system/data-sharing/send")

    assert response.status_code == 409
    assert response.json()["detail"] == REFUSED_OFF
    assert await _exchange_rows(db) == []


async def test_the_override_refuses_without_writing_a_skipped_row(client, db, clean, monkeypatch) -> None:
    """Under COMMUNITY_SHARING=false nothing is attempted, so nothing is logged: the daily
    `skipped_env` row stays that day's record, and a click does not add a second."""
    from app.core.config import settings as app_settings
    from app.core.sharing import REFUSED_ENV

    monkeypatch.setattr(app_settings, "community_sharing", False)
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(_never_dials))

    response = await client.post("/api/system/data-sharing/send")

    assert response.status_code == 409
    assert response.json()["detail"] == REFUSED_ENV
    assert await _exchange_rows(db) == []


async def test_a_send_while_one_is_running_is_refused_not_queued(client, db, clean, monkeypatch) -> None:
    from app.core.sharing import REFUSED_BUSY, exchange_lock
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(_never_dials))

    async with exchange_lock(OPERATIONAL_TENANT_ID):
        response = await client.post("/api/system/data-sharing/send")

    assert response.status_code == 409
    assert response.json()["detail"] == REFUSED_BUSY
    assert await _exchange_rows(db) == []


async def test_a_read_only_role_sees_what_would_be_sent_but_cannot_send(accounts, db, clean, monkeypatch) -> None:
    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(_never_dials))
    auditor = await _signed_in(*AUDITOR)
    try:
        assert (await auditor.get("/api/system/data-sharing/preview")).status_code == 200
        assert (await auditor.post("/api/system/data-sharing/send")).status_code == 403
    finally:
        await auditor.aclose()
    assert await _exchange_rows(db) == []


async def test_the_tick_skips_a_tenant_whose_send_is_in_flight_and_runs_once_it_lands(db, clean, monkeypatch) -> None:
    """Neither caller waits on the lock. While it is held the tick passes the tenant over
    — the send in flight writes the row that decides the day — and the next tick, with
    the lock free and the slot owed, runs the scheduled exchange."""
    from app import main
    from app.core import sharing
    from app.core.sharing import ExchangeResult, exchange_lock
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    # Only this tenant, and a midnight slot so "due" is decided by the log alone.
    async def only_this_tenant() -> list:
        return [OPERATIONAL_TENANT_ID]

    monkeypatch.setattr(main, "operational_tenant_ids", only_this_tenant)
    monkeypatch.setattr(sharing, "_jitter_minute_of_day", lambda _row: 0)
    posted: list[dict] = []

    async def fake_post(body: dict, *, transport=None) -> ExchangeResult:
        posted.append(body)
        return ExchangeResult({"contract": "v1"})

    monkeypatch.setattr(sharing, "post_exchange", fake_post)

    async with exchange_lock(OPERATIONAL_TENANT_ID):
        await main.sharing_exchange_tick()
    assert posted == []
    assert await _exchange_rows(db) == []

    await main.sharing_exchange_tick()
    assert len(posted) == 1
    (row,) = await _exchange_rows(db)
    assert (row.trigger, row.outcome) == ("scheduled", "sent")


async def test_the_download_says_which_kind_of_send_each_row_was(client, db, clean, monkeypatch) -> None:
    from app.core.sharing import run_exchange

    monkeypatch.setattr("app.api.system.transport_override", httpx.MockTransport(Collector()))
    await run_exchange(db, transport=httpx.MockTransport(Collector()))
    assert (await client.post("/api/system/data-sharing/send")).status_code == 200

    response = await client.get("/api/system/share-log")
    assert response.status_code == 200, response.text
    lines = [json.loads(line) for line in response.text.splitlines()]
    assert [line["trigger"] for line in lines if line["tier"] != "ai"] == ["scheduled", "manual"]


async def test_the_download_is_served_as_the_media_type_its_document_names(client) -> None:
    """The share log's 200 in /openapi.json names the media type the download is served with, NDJSON, which a
    browser saves as share-log.ndjson; the document used to say text/plain."""
    from app.main import app

    response = await client.get("/api/system/share-log")
    assert response.status_code == 200, response.text
    published = app.openapi()["paths"]["/api/system/share-log"]["get"]["responses"]["200"]["content"]
    assert list(published) == [response.headers["content-type"]] == ["application/x-ndjson"]
    assert response.headers["content-disposition"] == 'attachment; filename="share-log.ndjson"'
