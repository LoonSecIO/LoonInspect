"""The Changes page's Prompt bar through the running routes (/api/changes/prompt): the
switches in order, the saved config chosen, one disclosure row before the first byte,
only the instructions and the question on the wire, the reply forced into the page's
vocabulary (and proposed rather than applied when a repair widened it), and a summary
counted by Postgres with the page's own WHERE clause.

The endpoint is stood in for by an `httpx.MockTransport` on
`app.api.changes_prompt.transport_override`, answering the way an OpenAI-style server
does. Change rows are inserted directly, as test_changes_search_db.py does: what is under
test is the route and the query, not the derive path. The test database is shared with
the rest of the suite, so assertions about the whole tenant compare the summary with the
page's own answer for the same filters, and the exact counts use names only this file
seeds. Gated on RUN_DB_TESTS like the other database suites.
"""

from __future__ import annotations

import json
import logging
import os
import uuid as uuidlib
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("changes-prompt-admin@example.com", "changes-prompt-admin-password")
VIEWER = ("changes-prompt-viewer@example.com", "changes-prompt-viewer-password")

# Distinctive, so an absence assertion means what it says.
QUESTION = "which computers installed wireshark, asked by the vvq prompt probe"
# macOS names a Mac with U+2019; both of Kyle's minis carry the same name.
MAC_MINI = "Kyle\u2019s Mac mini"

# Every answer to the instructions carries a `change`, "any" when the question names none.
WIRESHARK = {
    "search": None, "filter": "Wireshark", "level": "any", "section": "Applications", "change": "any", "unsupported": None,
}  # fmt: skip
# What the derive path stamps on a row (#447): the Air installed Wireshark and is managed, the
# mini updated it and is not. A repair can only move a Search into a dimension the fleet has.
AIR = {"model": "MacBook Air (M3, 2024)", "osVersion": "26.6.2", "departmentId": "5", "managed": True}
MINI = {"model": "Mac mini (2024) M4", "osVersion": "27.0", "departmentId": "9", "managed": False}

# A key saved on a card, for the restore that cannot open it, and the one typed again.
KEY = "sk-ant-changes-prompt-key-vvq-7d2e91"
REENTERED_KEY = "sk-ant-changes-prompt-reentered-vvq-40b8c5"


def _reply(content: str) -> dict:
    """An OpenAI-shaped completion carrying `content`, as `fm serve` answers."""
    return {"model": "system", "choices": [{"message": {"content": content}, "finish_reason": "stop"}]}


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def accounts() -> None:
    from app.core.bootstrap import bootstrap_tenants, create_account
    from app.core.database import init_db, session_for_tenant, unscoped_session
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import Account

    await init_db()
    async with unscoped_session() as db:
        await bootstrap_tenants(db)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        for (email, password), role in ((ADMIN, "admin"), (VIEWER, "viewer")):
            if (await db.execute(select(Account).where(Account.email == email))).scalars().first() is None:
                await create_account(db, email=email, display_name=role, password=password, roles=(role,))
        await db.commit()


def _change(connection_id: int, **kwargs):
    from app.models.schema import DeviceChange

    now = datetime.now(UTC)
    defaults = {
        "mdm_connection_id": connection_id,
        "subject_kind": "computer",
        "observed_at": now,
        "collected_at": now,
        "trigger": "sweep",
        "change": "added",
        "level": "normal",
        "policy_version": "v0",
        "section": "applications",
        "entry_kind": "application",
    }
    return DeviceChange(**{**defaults, **kwargs})


def _app(name: str, bundle_id: str) -> dict:
    return {"name": name, "bundleId": bundle_id, "path": f"/Applications/{name}.app"}


def _span(connection_id: int, subject_id: str, *, observed_at: datetime, collected_at: datetime):
    """An observation a change moved away from: its last inventory time is the lower bound of
    the window the change happened in (#443). Never `is_current`, so several can share a
    subject without meeting the one-open-span index."""
    from app.models.schema import ObservationSpan

    return ObservationSpan(
        mdm_connection_id=connection_id,
        subject_kind="computer",
        subject_id=subject_id,
        contract_version="v1",
        aperture_digest="v1:" + "e" * 64,
        head_digest="v1:" + subject_id.rjust(64, "0"),
        section_digests={"applications": "v1:" + "0" * 64},
        first_observed_at=observed_at,
        last_observed_at=observed_at,
        first_collected_at=collected_at,
        last_collected_at=collected_at,
        last_trigger="sweep",
        is_current=False,
    )


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def seeded(accounts):
    """One connection of this file's own. Two minis both named "Kyle's Mac mini" (the
    typographic apostrophe), one of which added Wireshark and one of which updated it an
    hour later; a Mac that added Slack and must never be counted; a probe app on one Mac
    and in one smart group's definition, for the rows that are not devices; and 26 Macs
    with one more probe, for the cap. Newer than anything else in the tenant, so this
    file's devices lead the newest-first list."""
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.models.schema import JamfOrgUnit, MdmConnection

    base = datetime.now(UTC) + timedelta(hours=1)
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        connection = MdmConnection(
            name=f"changes prompt jamf {uuidlib.uuid4().hex[:8]}", provider="jamf", base_url="https://prompt.jamfcloud.com"
        )
        db.add(connection)
        await db.flush()
        cid = connection.id
        wireshark = _app("Wireshark", "org.wireshark.Wireshark")
        # The observation each of those two moved away from. The mini's inventory time moved
        # half an hour before its update, so the window is the device's own; the Slack Mac's
        # did not move at all, so only our clock bounds that one.
        before_302 = _span(cid, "302", observed_at=base + timedelta(minutes=30), collected_at=base + timedelta(minutes=40))
        before_303 = _span(cid, "303", observed_at=base, collected_at=base - timedelta(hours=2))
        db.add_all([before_302, before_303])
        db.add(
            JamfOrgUnit(
                mdm_connection_id=cid,
                kind="department",
                external_id="5",
                name="Finance",
                first_seen_at=base,
                last_seen_at=base,
            )
        )
        await db.flush()
        db.add_all(
            [
                _change(cid, subject_id="301", subject_label=MAC_MINI, serial_number="TESTMAC001", entry_identity=wireshark,
                        observed_at=base, collected_at=base, device_meta=AIR),
                _change(cid, subject_id="302", subject_label=MAC_MINI, serial_number="TESTMAC002", entry_identity=wireshark,
                        change="updated", observed_at=base + timedelta(hours=1), collected_at=base + timedelta(hours=1),
                        previous_span_id=before_302.id, device_meta=MINI),
                _change(cid, subject_id="303", subject_label="design-mbp", serial_number="PRMSER303",
                        entry_identity=_app("Slack", "com.tinyspeck.slackmacgap"), observed_at=base, collected_at=base,
                        previous_span_id=before_303.id),
                _change(cid, subject_id="304", subject_label="probe-mac", serial_number="PRMSER304",
                        entry_identity=_app("PromptProbeVvq", "io.example.promptprobe")),
                # One install a month old and one fresh, same app: what a window set from the
                # question's own words has to tell apart (#444).
                _change(cid, subject_id="305", subject_label="window-old", serial_number="PRMSER305",
                        entry_identity=_app("PromptWindowVvq", "io.example.promptwindow"),
                        observed_at=base - timedelta(days=30), collected_at=base - timedelta(days=30)),
                _change(cid, subject_id="306", subject_label="window-new", serial_number="PRMSER306",
                        entry_identity=_app("PromptWindowVvq", "io.example.promptwindow"),
                        observed_at=base, collected_at=base),
                _change(cid, subject_kind="computer_group", subject_id="g-prompt", subject_label="Probe owners",
                        section="definition", entry_kind="criterion", entry_identity=None,
                        entry_label="Application Title is PromptProbeVvq"),
                *(
                    _change(cid, subject_id=f"4{n:02d}", subject_label=f"many-{n:02d}", serial_number=f"PRMMANY{n:02d}",
                            entry_identity=_app("PromptManyVvq", "io.example.promptmany"),
                            observed_at=base - timedelta(minutes=n), collected_at=base - timedelta(minutes=n))
                    for n in range(26)
                ),
            ]
        )  # fmt: skip
        await db.commit()

    try:
        yield {"connection_id": cid, "base": base}
    finally:
        async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
            await db.execute(delete(MdmConnection).where(MdmConnection.id == cid))  # changes cascade
            await db.commit()


async def _signed_in(email: str, password: str) -> httpx.AsyncClient:
    from app.main import app

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://changes-prompt.example.com")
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


@pytest_asyncio.fixture(loop_scope="session")
async def viewer(accounts):
    signed_in = await _signed_in(*VIEWER)
    try:
        yield signed_in
    finally:
        await signed_in.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def db(accounts):
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
        yield session


async def _reset(db) -> None:
    from app.core.ai import AI_SHARE_TIER
    from app.core.feature_flags import AI_FEATURES_FLAG
    from app.models.schema import AIProviderConfig, DataSharingSettings, FeatureFlag, ShareLog

    await db.rollback()
    await db.execute(delete(FeatureFlag).where(FeatureFlag.key == AI_FEATURES_FLAG))
    await db.execute(delete(ShareLog).where(ShareLog.tier == AI_SHARE_TIER))
    await db.execute(delete(AIProviderConfig))
    row = (await db.execute(select(DataSharingSettings))).scalar_one_or_none()
    if row is not None:
        row.ai_inference = False
    await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def clean(db, seeded):
    await _reset(db)
    yield
    await _reset(db)


async def _switches(db, *, flag: bool, consent: bool) -> None:
    from app.api.feature_flags import update_feature_flag
    from app.api.system import update_data_sharing
    from app.core.feature_flags import AI_FEATURES_FLAG
    from app.schemas.feature_flags import FeatureFlagUpdate
    from app.schemas.system import DataSharingUpdate

    if flag:
        await update_feature_flag(AI_FEATURES_FLAG, FeatureFlagUpdate(enabled=True), db)
    await update_data_sharing(DataSharingUpdate(ai_inference=consent), db)


async def _saved(db, provider: str = "apple_fm", model: str | None = None) -> None:
    """A card's Save, written the way the route writes it; with `model`, as an older build may
    have left it (#738)."""
    from app.ai.providers import Provider
    from app.core.ai_configs import save_config

    if provider == "apple_fm":
        values = {"base_url": "http://host.docker.internal:1976/v1", "model": "system", "reasoning_effort": None, "api_key": None}
    else:
        values = {"base_url": "http://host.docker.internal:11434/v1", "model": "qwen3.5:2b-mlx", "reasoning_effort": "none",
                  "api_key": None}  # fmt: skip
    if model is not None:
        values["model"] = model
    await save_config(db, Provider(provider), host_reach=None, clear_key=False, updated_by=ADMIN[0], **values)


async def _ai_rows(db) -> list:
    """The AI rows of the share log, in the order they were written. The sort is what makes that
    true: with none, Postgres answers in the order the rows lie in the table, and each pooled
    connection goes on writing to the page it last wrote to, so a row one connection writes later
    can lie ahead of a row another wrote earlier. A test that reads a sequence here would then
    fail on rows that were all written, and in order."""
    from app.core.ai import AI_SHARE_TIER
    from app.models.schema import ShareLog

    await db.rollback()
    return (await db.execute(select(ShareLog).where(ShareLog.tier == AI_SHARE_TIER).order_by(ShareLog.id))).scalars().all()


class Recorder:
    def __init__(self) -> None:
        self.status = 200
        self.body: dict = _reply(json.dumps(WIRESHARK))
        self.fail: Exception | None = None
        self.requests: list[httpx.Request] = []
        self.called_at: datetime | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.called_at = datetime.now(UTC)
        if self.fail is not None:
            raise self.fail
        return httpx.Response(self.status, json=self.body)


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr("app.api.changes_prompt.transport_override", httpx.MockTransport(recorder))
    return recorder


@pytest.fixture
def audit_records() -> list[dict]:
    """The tenant's audit events, read off the logger rather than the rotated file."""
    from app.core.audit import _audit_logger
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    captured: list[dict] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(json.loads(record.getMessage()))

    tenant_logger = _audit_logger(str(OPERATIONAL_TENANT_ID))
    handler = _Capture()
    tenant_logger.addHandler(handler)
    try:
        yield captured
    finally:
        tenant_logger.removeHandler(handler)


async def _ask(client, question: str = QUESTION, **extra) -> httpx.Response:
    return await client.post("/api/changes/prompt", json={"question": question, **extra})


def _wire(moment: datetime) -> str:
    """A time as the API writes it: ISO 8601 with the Z the app's encoder uses for UTC."""
    return moment.isoformat().replace("+00:00", "Z")


def _filters(**set_by_the_answer: object) -> dict:
    """Every key the answer carries, unset but for the ones named — the five the model fills,
    the four dimensions a repair can move a Search into (#447), and the start the question's
    own words set (#444)."""
    return {
        "q": None, "artifact": None, "level": None, "section": None, "change": None,
        "model": None, "osVersion": None, "department": None, "managed": None, "departmentName": None,
        "since": None, "connectionId": None,
        **set_by_the_answer,
    }  # fmt: skip


def _mine(summary: dict, seeded: dict) -> dict[str, dict]:
    return {d["subjectId"]: d for d in summary["devices"] if d["connectionId"] == seeded["connection_id"]}


# --- whether the bar is shown -------------------------------------------------------------------


async def test_the_status_names_the_first_switch_that_is_off(viewer, db, clean):
    async def status(who) -> dict:
        response = await who.get("/api/changes/prompt")
        assert response.status_code == 200, response.text
        return response.json()

    await _saved(db)
    assert await status(viewer) == {
        "available": False,
        "reason": "flag_off",
        "providers": [{"provider": "apple_fm", "model": "system"}],
    }

    await _switches(db, flag=True, consent=False)
    assert (await status(viewer))["reason"] == "consent_off"

    await _switches(db, flag=True, consent=True)
    await _saved(db, "openai_compatible")
    body = await status(viewer)
    assert body == {
        "available": True,
        "reason": None,
        "providers": [{"provider": "apple_fm", "model": "system"}, {"provider": "openai_compatible", "model": "qwen3.5:2b-mlx"}],
    }
    # Provider and model only: a viewer is never shown where the endpoint is.
    assert "host.docker.internal" not in json.dumps(body)


async def test_the_status_says_when_no_provider_is_saved(viewer, db, clean):
    await _switches(db, flag=True, consent=True)
    response = await viewer.get("/api/changes/prompt")
    assert response.status_code == 200, response.text
    assert response.json() == {"available": False, "reason": "no_provider", "providers": []}


# --- a question, answered ------------------------------------------------------------------------


async def test_a_question_comes_back_as_the_pages_filters_with_a_summary(
    client, db, clean, seeded, endpoint, audit_records, caplog
):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    with caplog.at_level(logging.DEBUG):
        response = await _ask(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "applied"
    assert body["filters"] == _filters(artifact="Wireshark", section="applications")
    assert body["unsupported"] is None
    assert body["repairs"] == []
    assert body["widening"] == []
    assert body["error"] is None
    assert body["provider"] == "apple_fm"
    assert body["model"] == "system"
    assert body["destination"] == "http://host.docker.internal:1976"
    assert isinstance(body["latencyMs"], int)

    # The two minis, by serial, each with the one change it made; the Slack Mac nowhere.
    summary = body["summary"]
    mine = _mine(summary, seeded)
    assert mine["301"] == {
        "connectionId": seeded["connection_id"], "subjectId": "301", "label": MAC_MINI, "serial": "TESTMAC001",
        "added": 1, "removed": 0, "updated": 0, "changed": 0,
        "lastObservedAt": _wire(seeded["base"]),
    }  # fmt: skip
    assert mine["302"]["serial"] == "TESTMAC002"
    assert (mine["302"]["added"], mine["302"]["updated"]) == (0, 1)
    assert "303" not in mine
    # Newest first: the update an hour after the install leads.
    assert list(mine) == ["302", "301"]

    # The count the box states is the count the page shows for the same filters.
    page = (await client.get("/api/changes?artifact=Wireshark&section=applications&pageSize=200")).json()
    assert summary["total"] == page["total"]
    if page["total"] <= 200:
        computers = {(r["mdmConnectionId"], r["subjectId"]) for r in page["items"] if r["subjectKind"] == "computer"}
        assert summary["devicesTotal"] == len(computers)

    # The wire: the static instructions and the question, and nothing else.
    assert len(endpoint.requests) == 1
    request = endpoint.requests[0]
    assert str(request.url) == "http://host.docker.internal:1976/v1/chat/completions"
    assert request.headers["host"] == "127.0.0.1:1976"
    sent = json.loads(request.content)
    from app.ai.changes_prompt import MAX_REPLY_TOKENS, SYSTEM_INSTRUCTION

    assert sent["messages"] == [{"role": "system", "content": SYSTEM_INSTRUCTION}, {"role": "user", "content": QUESTION}]
    assert sent["temperature"] == 0
    assert sent["stream"] is False
    assert sent["max_tokens"] == MAX_REPLY_TOKENS
    # No device row reached the model: the minis' second serial and their name are in
    # the database and not in the instructions, so either on the wire would be a leak.
    wire = json.dumps(sent, ensure_ascii=False)
    assert "TESTMAC002" not in wire and MAC_MINI not in wire

    # One disclosure row, naming the destination, the model asked for (#739) and the one
    # field that left, committed before the endpoint saw the first byte.
    rows = await _ai_rows(db)
    assert len(rows) == 1
    assert rows[0].endpoint == "http://host.docker.internal:1976"
    assert rows[0].payload == {"feature": "changes_prompt", "fields": ["query_text"], "model": "system"}
    assert rows[0].occurred_at <= endpoint.called_at

    # On the trail: who asked where and how it went. Never the question.
    asked = [r for r in audit_records if r["action"] == "ai.changes-prompt.sent"]
    assert len(asked) == 1
    assert asked[0]["outcome"] == "applied"
    assert asked[0]["target_id"] == "http://host.docker.internal:1976"
    assert asked[0]["metadata"]["provider"] == "apple_fm"
    assert asked[0]["metadata"]["repairs"] == 0
    assert isinstance(asked[0]["metadata"]["latency_ms"], int)
    assert QUESTION not in json.dumps(audit_records)
    assert "wireshark, asked" not in json.dumps(audit_records)

    # And never in the application log, as a message or as an extra.
    assert QUESTION not in caplog.text
    assert all(QUESTION not in repr(vars(record)) for record in caplog.records)
    # Nor in the reply or the disclosure row.
    assert QUESTION not in response.text
    assert QUESTION not in repr(rows[0].payload)


async def test_the_summary_counts_exactly_what_the_filters_match(client, db, clean, seeded, endpoint):
    """Names only this file seeds, so the numbers are exact: two change rows, both
    computers, both named with the typographic apostrophe the model wrote as ASCII."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "Kyle's Mac mini"}))
    body = (await _ask(client, "wireshark on Kyle's Mac mini")).json()
    assert body["filters"]["q"] == "Kyle's Mac mini"
    summary = body["summary"]
    assert (summary["total"], summary["devicesTotal"], summary["otherSubjects"], summary["truncated"]) == (2, 2, 0, False)
    assert [d["serial"] for d in summary["devices"]] == ["TESTMAC002", "TESTMAC001"]


async def test_the_change_the_model_names_narrows_the_summary(client, db, clean, seeded, endpoint):
    """New installs: the model says added, the filters carry it, and the mini that only
    updated Wireshark is not counted. The page, asked for the same filters, agrees."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "Kyle's Mac mini", "change": "added"}))
    body = (await _ask(client, "new installs of wireshark on Kyle's Mac mini")).json()
    assert body["outcome"] == "applied", body
    assert body["filters"] == _filters(q="Kyle's Mac mini", artifact="Wireshark", section="applications", change="added")
    summary = body["summary"]
    assert (summary["total"], summary["devicesTotal"], summary["otherSubjects"], summary["truncated"]) == (1, 1, 0, False)
    assert [(d["serial"], d["added"], d["updated"]) for d in summary["devices"]] == [("TESTMAC001", 1, 0)]

    page = await client.get(
        "/api/changes",
        params={"q": "Kyle's Mac mini", "artifact": "Wireshark", "section": "applications", "change": "added"},
    )
    assert page.status_code == 200, page.text
    assert [(r["serialNumber"], r["change"]) for r in page.json()["items"]] == [("TESTMAC001", "added")]


async def test_the_summary_says_when_and_the_window_the_newest_change_happened_in(client, db, clean, seeded, endpoint):
    """Ruling R1 on #443: the observed time is Jamf's report time, so the box states it with
    the inventory before it — the change happened between the two — and never as an install."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    base = seeded["base"]
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "Kyle's Mac mini"}))
    summary = (await _ask(client, "when was wireshark last touched on Kyle's Mac mini")).json()["summary"]
    assert summary["when"] == {
        # The update an hour after the install is the newest of the two; the install is the oldest.
        "observedAt": _wire(base + timedelta(hours=1)),
        "oldestObservedAt": _wire(base),
        "collectedAt": _wire(base + timedelta(hours=1)),
        "previousObservedAt": _wire(base + timedelta(minutes=30)),
        "previousCollectedAt": _wire(base + timedelta(minutes=40)),
        "deviceTimeMoved": True,
    }
    # Each Mac's line carries its own newest, which is the column the list is ordered by.
    mine = _mine(summary, seeded)
    assert mine["302"]["lastObservedAt"] == _wire(base + timedelta(hours=1))
    assert mine["301"]["lastObservedAt"] == _wire(base)
    # And it is the first row the page shows for the same filters.
    page = await client.get("/api/changes", params={"q": "Kyle's Mac mini", "artifact": "Wireshark"})
    assert page.json()["items"][0]["observedAt"] == summary["when"]["observedAt"]


async def test_a_change_whose_inventory_time_did_not_move_says_so(client, db, clean, seeded, endpoint):
    """Same report time on both reads: nothing on the Mac dated the change, so the window is
    our clock's and `deviceTimeMoved` is false rather than a window of zero length."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    base = seeded["base"]
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "Slack"}))
    summary = (await _ask(client, "when was slack installed")).json()["summary"]
    assert summary["when"]["deviceTimeMoved"] is False
    assert summary["when"]["previousObservedAt"] == summary["when"]["observedAt"] == _wire(base)
    assert summary["when"]["previousCollectedAt"] == _wire(base - timedelta(hours=2))
    assert summary["when"]["collectedAt"] == _wire(base)


async def test_a_change_whose_earlier_observation_is_gone_states_no_window(client, db, clean, seeded, endpoint):
    """The span carries the lower bound and may have been deleted (`ON DELETE SET NULL`).
    Then the box states the observed time and no window, never a guessed one."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "PromptManyVvq"}))
    when = (await _ask(client, "when did PromptManyVvq arrive")).json()["summary"]["when"]
    assert when["previousObservedAt"] is None and when["previousCollectedAt"] is None
    assert when["deviceTimeMoved"] is False
    assert when["observedAt"] > when["oldestObservedAt"]


async def test_nothing_matched_states_no_time(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "NoSuchAppVvq"}))
    summary = (await _ask(client, "when was NoSuchAppVvq installed")).json()["summary"]
    assert (summary["total"], summary["devicesTotal"]) == (0, 0)
    assert summary["when"] is None


async def test_a_search_that_names_no_device_is_read_as_the_macs_model(client, db, clean, seeded, endpoint):
    """Ruling H4 on #447. Asked "which MacBook Airs installed Wireshark", the model puts the
    model name in Search, where it matches no device name, no serial, no Jamf id and no UDID —
    an empty answer with nothing to say why. The repair moves it and says so; the instructions
    never learn a sixth field, because #443 measured what that costs."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "MacBook Air", "change": "added"}))
    body = (await _ask(client, "which MacBook Airs installed wireshark")).json()
    assert body["outcome"] == "applied", body
    assert body["filters"]["q"] is None
    assert body["filters"]["model"] == "MacBook Air"
    assert body["widening"] == []
    assert any("as Model" in repair and "names no device" in repair for repair in body["repairs"])
    # The Air's install, and not the mini's update of the same app.
    assert [d["serial"] for d in body["summary"]["devices"]] == ["TESTMAC001"]
    # And the page, asked for those filters, agrees.
    page = await client.get("/api/changes", params={"artifact": "Wireshark", "model": "MacBook Air", "change": "added"})
    assert [r["serialNumber"] for r in page.json()["items"]] == ["TESTMAC001"]


async def test_a_device_name_always_wins_over_a_dimension(client, db, clean, seeded, endpoint):
    """A Mac can be named after anything — "Kyle's Mac mini" is a device name, and so is a Mac
    named after its department. A Search that matches a device is never read as a dimension."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "Kyle's Mac mini"}))
    body = (await _ask(client, "wireshark on Kyle's Mac mini")).json()
    assert body["filters"]["q"] == "Kyle's Mac mini"
    assert (body["filters"]["model"], body["filters"]["department"], body["filters"]["managed"]) == (None, None, None)
    assert body["repairs"] == []


async def test_a_word_for_management_state_and_a_department_name_are_read_too(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "unmanaged"}))
    body = (await _ask(client, "what changed on unmanaged macs")).json()
    assert (body["filters"]["q"], body["filters"]["managed"]) == (None, "false")
    assert any("does not manage" in repair for repair in body["repairs"])
    assert [d["serial"] for d in body["summary"]["devices"]] == ["TESTMAC002"]

    # A department by the name Jamf's own catalog holds, moved to the id the row carries.
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "Finance"}))
    body = (await _ask(client, "wireshark changes in Finance")).json()
    assert (body["filters"]["q"], body["filters"]["department"]) == (None, "5")
    assert any("Department Finance" in repair and "department 5" in repair for repair in body["repairs"])
    assert [d["serial"] for d in body["summary"]["devices"]] == ["TESTMAC001"]


async def test_a_department_read_as_a_profile_is_moved_and_its_guessed_section_cleared(client, db, clean, seeded, endpoint):
    """#450, as it happened on the demo pod: asked "What changed on Macs in Engineering :
    Product?", the model put the department in Named-entry search and chose Configuration
    profiles beside it — zero rows. No item has that name and Jamf's catalog does, so it is
    read as the department, and the section it only chose from the misread goes too. One
    correction of one reading: applied, not proposed."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "Finance", "section": "Configuration profiles"}))
    body = (await _ask(client, "What changed on Macs in Finance?")).json()
    assert body["outcome"] == "applied", body
    assert body["widening"] == []
    assert body["filters"] == _filters(connectionId=seeded["connection_id"], department="5", departmentName="Finance")
    assert any("as Department Finance" in r and "no app, profile, group or account" in r for r in body["repairs"])
    assert any(r.startswith("Cleared Section Configuration profiles") for r in body["repairs"])
    # The Air is department 5; the mini is not.
    assert [d["serial"] for d in body["summary"]["devices"]] == ["TESTMAC001"]


async def test_a_section_the_question_named_stays_beside_the_department(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "Finance", "section": "Applications"}))
    body = (await _ask(client, "which apps changed in Finance")).json()
    assert body["filters"] == _filters(
        connectionId=seeded["connection_id"], department="5", departmentName="Finance", section="applications"
    )
    assert not any(r.startswith("Cleared Section") for r in body["repairs"])


async def test_a_department_name_two_ids_share_moves_nothing(client, db, clean, seeded, endpoint):
    """The page's filter is one id. A name that means 5 in one place and 12 in another cannot
    be one filter, and picking either would narrow the answer silently."""
    from app.models.schema import JamfOrgUnit

    await _switches(db, flag=True, consent=True)
    await _saved(db)
    now = datetime.now(UTC)
    twin = JamfOrgUnit(
        mdm_connection_id=seeded["connection_id"], kind="department", external_id="12", name="Finance",
        first_seen_at=now, last_seen_at=now,
    )  # fmt: skip
    db.add(twin)
    await db.commit()
    try:
        endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "Finance", "section": "Configuration profiles"}))
        body = (await _ask(client, "What changed on Macs in Finance?")).json()
        assert body["outcome"] == "invalid"
        assert body["error"]["kind"] == "department_unresolved"
        assert body["filters"] is None and body["summary"] is None
        assert body["repairs"] == []
    finally:
        await db.delete(twin)
        await db.commit()


async def test_an_os_version_in_search_is_read_as_one(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "27.0"}))
    body = (await _ask(client, "wireshark on macs running 27.0")).json()
    assert (body["filters"]["q"], body["filters"]["osVersion"]) == (None, "27.0")
    assert any("as OS version" in repair for repair in body["repairs"])
    assert [d["serial"] for d in body["summary"]["devices"]] == ["TESTMAC002"]


async def test_a_search_the_fleet_has_nothing_for_is_left_alone(client, db, clean, seeded, endpoint):
    """No device, no model, no version, no department: the Search stands as the model set it and
    the answer is honestly empty. Moving it to a dimension that matches nothing either would
    only make the corrections line lie."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "search": "ThinkPad X1"}))
    body = (await _ask(client, "wireshark on ThinkPad X1")).json()
    assert body["filters"]["q"] == "ThinkPad X1"
    assert body["repairs"] == []
    assert (body["summary"]["total"], body["summary"]["when"]) == (0, None)


# --- the window the question's own words set (#444) ----------------------------------------------


async def test_a_time_bound_in_the_question_sets_the_pages_since_and_the_summary_counts_it(client, db, clean, seeded, endpoint):
    """Kyle's ruling on #444: the start is read from the question's own words against this
    server's clock and the zone the browser sent, never asked of the model — whose instructions
    do not mention time at all (`tests/test_changes_prompt.py` pins their digest). It rides the
    page's own `since` key, so the box and the page count the same rows; a question with no
    phrase this list holds sets no window, and the answer is what it was before #444."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "PromptWindowVvq"}))
    asked = datetime.now(UTC)
    body = (await _ask(client, "PromptWindowVvq installs in the last 24 hours", zone="America/Chicago")).json()
    assert body["outcome"] == "applied", body
    since = datetime.fromisoformat(body["filters"]["since"])
    assert timedelta(hours=23, minutes=59) < asked - since < timedelta(hours=24, minutes=1), body["filters"]
    # The month-old install is outside it; the fresh one is not, and the page agrees.
    assert (body["summary"]["total"], [d["serial"] for d in body["summary"]["devices"]]) == (1, ["PRMSER306"])
    page = await client.get("/api/changes", params={"artifact": "PromptWindowVvq", "since": body["filters"]["since"]})
    assert [r["serialNumber"] for r in page.json()["items"]] == ["PRMSER306"]

    body = (await _ask(client, "which macs installed PromptWindowVvq", zone="America/Chicago")).json()
    assert body["filters"] == _filters(artifact="PromptWindowVvq", section="applications")
    assert (body["repairs"], body["summary"]["total"]) == ([], 2)


async def test_rows_that_are_not_devices_are_counted_apart(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "PromptProbeVvq", "section": "any"}))
    summary = (await _ask(client, "who has PromptProbeVvq")).json()["summary"]
    assert (summary["total"], summary["devicesTotal"], summary["otherSubjects"]) == (2, 1, 1)
    assert [d["serial"] for d in summary["devices"]] == ["PRMSER304"]


async def test_the_device_list_stops_at_25_and_says_how_many_more(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "PromptManyVvq"}))
    summary = (await _ask(client, "which macs have PromptManyVvq")).json()["summary"]
    assert (summary["total"], summary["devicesTotal"], summary["truncated"]) == (26, 26, True)
    assert len(summary["devices"]) == 25
    # Newest first: many-00 is the newest of the 26, many-25 the one left off.
    assert summary["devices"][0]["serial"] == "PRMMANY00"
    assert "PRMMANY25" not in {d["serial"] for d in summary["devices"]}


async def test_a_viewer_can_ask(viewer, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    response = await _ask(viewer)
    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "applied"


async def test_the_provider_asked_for_is_the_one_dialled(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    await _saved(db, "openai_compatible")
    response = await _ask(client, provider="openai_compatible")
    assert response.status_code == 200, response.text
    assert response.json()["provider"] == "openai_compatible"
    assert str(endpoint.requests[0].url) == "http://host.docker.internal:11434/v1/chat/completions"
    assert json.loads(endpoint.requests[0].content)["reasoning_effort"] == "none"

    missing = await _ask(client, provider="anthropic")
    assert missing.status_code == 409
    assert missing.json()["detail"] == "The Anthropic card is not saved in Settings › AI. An admin saves it there."


async def test_an_apple_card_saved_with_a_reasoning_effort_never_sends_it(client, db, clean, seeded, endpoint):
    """A row saved before the Save refused an effort on the Apple card (app.api.ai),
    written here as it would stand. `fm serve` answers 400 to any effort on its system
    model, so sending the row as it is would fail every question: the bar leaves it out,
    for Apple alone (an OpenAI-compatible card sends its own, in the test above)."""
    from app.ai.providers import Provider
    from app.core.ai_configs import save_config

    await _switches(db, flag=True, consent=True)
    await save_config(
        db, Provider.apple_fm, host_reach=None, base_url="http://host.docker.internal:1976/v1", model="system",
        reasoning_effort="low", api_key=None, clear_key=False, updated_by=ADMIN[0],
    )  # fmt: skip
    response = await _ask(client)
    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "applied"
    assert "reasoning_effort" not in json.loads(endpoint.requests[0].content)


@pytest.mark.parametrize("path", ["/api/changes/prompt", "/api/vulnerabilities/prompt"])
async def test_an_apple_card_saved_naming_another_model_is_refused_before_the_gate(
    client, db, clean, seeded, endpoint, monkeypatch, path
):
    """`pcc` is Private Cloud Compute, on Apple's servers, behind the origin the share log names
    (#738). A row an older build saved naming it is refused with the Save's own sentence, never
    sent as `system`: nothing leaves, and nothing is logged as sent. The Vulnerabilities lever
    chooses its card through the same door, and is given a corpus so that is what it reaches."""
    from types import SimpleNamespace

    from app.api.ai import APPLE_FM_SYSTEM_ONLY

    async def answering(_db):
        return SimpleNamespace(as_of=datetime.now(UTC))

    monkeypatch.setattr("app.api.vulnerabilities_prompt.earned_corpus", answering)
    monkeypatch.setattr("app.api.vulnerabilities_prompt.transport_override", httpx.MockTransport(endpoint))
    await _switches(db, flag=True, consent=True)
    await _saved(db, model="pcc")
    refused = await client.post(path, json={"question": QUESTION})
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"] == APPLE_FM_SYSTEM_ONLY
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


# --- a repair that widens the answer: proposed, not applied (ruled 1C, #436) -----------------------

# The whitelist's refusal, as the page shows it: what a name may hold, never what this one held.
REFUSED_FILTER = (
    "Dropped the model's value for Named-entry search: a name here takes only letters and digits in any script, "
    "spaces, and . _ @ ' ’ ( ) + / - & # ! , : — it held another character."
)


def _asked(audit_records: list[dict]) -> list[tuple[str, int]]:
    return [(r["outcome"], r["metadata"]["repairs"]) for r in audit_records if r["action"] == "ai.changes-prompt.sent"]


async def test_a_name_the_whitelist_refuses_is_proposed_with_its_filters_and_summary(
    client, db, clean, seeded, endpoint, audit_records
):
    """Dropped, the name would leave every added application: more than the model named.
    The answer comes back as a proposal, with the filters and the summary an applied one
    carries, so the page can show both beside its Apply button."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    refused = 'Wireshark"; DROP TABLE devices;--'
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": refused, "change": "added"}))
    response = await _ask(client, "which macs installed wireshark")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "proposed"
    assert body["filters"] == _filters(section="applications", change="added")
    assert body["repairs"] == [REFUSED_FILTER]
    assert body["widening"] == [REFUSED_FILTER]
    assert body["error"] is None

    # The summary is the page's own count for the proposed filters, as for an applied answer.
    page = (await client.get("/api/changes", params={"section": "applications", "change": "added"})).json()
    assert body["summary"]["total"] == page["total"]
    assert "301" in _mine(body["summary"], seeded)

    # On the trail as a proposal. The refused value is nowhere: not the reply, not the trail.
    assert _asked(audit_records) == [("proposed", 1)]
    assert "DROP" not in response.text
    assert "DROP" not in json.dumps(audit_records)


async def test_a_section_the_page_does_not_have_is_proposed(client, db, clean, seeded, endpoint, audit_records):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "PromptProbeVvq", "section": "Apps"}))
    body = (await _ask(client, "who has PromptProbeVvq")).json()
    assert body["outcome"] == "proposed"
    assert body["filters"] == _filters(artifact="PromptProbeVvq")
    assert body["widening"] == ["The model named a section this page does not have, so it was read as any section."]
    # Any section, proposed: the probe app on one Mac and in one smart group's definition.
    summary = body["summary"]
    assert (summary["total"], summary["devicesTotal"], summary["otherSubjects"]) == (2, 1, 1)
    assert _asked(audit_records) == [("proposed", 1)]


async def test_a_repair_that_narrows_is_still_applied(client, db, clean, seeded, endpoint, audit_records):
    """The serial the model missed, filled from the question: narrower, so it runs on Enter."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": None, "section": "any"}))
    body = (await _ask(client, "what happened on TESTMAC002")).json()
    assert body["outcome"] == "applied"
    assert body["filters"] == _filters(q="TESTMAC002")
    assert body["repairs"] == ["Filled Device search with the one serial-number-shaped word in the question."]
    assert body["widening"] == []
    assert "302" in _mine(body["summary"], seeded)
    assert _asked(audit_records) == [("applied", 1)]


async def test_a_name_in_any_script_is_applied_whole(client, db, clean, seeded, endpoint, audit_records):
    """#436's own question: the ASCII whitelist dropped the name and ran every added app."""
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "Café Manager", "change": "added"}))
    body = (await _ask(client, "which macs installed Café Manager")).json()
    assert body["outcome"] == "applied"
    assert body["filters"]["artifact"] == "Café Manager"
    assert (body["repairs"], body["widening"]) == ([], [])
    assert _asked(audit_records) == [("applied", 0)]


# --- text that is not a question about device changes: invalid (Kyle, 2026-09-15) -------------------


async def test_a_refusal_is_invalid_runs_nothing_and_says_why(client, db, clean, seeded, endpoint, audit_records):
    """Asked "What model are you?", the model answered every control any, and the page listed
    every device. Now the model refuses: no filters to run, no summary, the page's sentence."""
    from app.api.changes_prompt import NOT_A_CHANGES_QUESTION

    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply('{"invalid":true}')
    response = await _ask(client, "What model are you?")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "invalid"
    assert (body["filters"], body["summary"], body["unsupported"]) == (None, None, None)
    assert (body["repairs"], body["widening"]) == ([], [])
    assert body["error"] == {"kind": "not_about_changes", "message": NOT_A_CHANGES_QUESTION, "status": None}
    # The page's words, never the question's.
    assert "model are you" not in response.text.lower()

    # The question still left the box, so its disclosure row stands; the trail says invalid.
    assert len(await _ai_rows(db)) == 1
    asked = [r for r in audit_records if r["action"] == "ai.changes-prompt.sent"]
    assert [(r["outcome"], r["metadata"]["reason"]) for r in asked] == [("invalid", "not_about_changes")]
    assert "model are you" not in json.dumps(audit_records).lower()


async def test_a_refusal_beside_filters_still_runs_nothing(client, db, clean, seeded, endpoint, audit_records):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({"invalid": True, **WIRESHARK, "change": "removed"}))
    body = (await _ask(client, "uninstall wireshark from every mac")).json()
    assert body["outcome"] == "invalid"
    assert (body["filters"], body["summary"]) == (None, None)


# --- what the endpoint gets wrong -----------------------------------------------------------------


async def test_an_endpoint_failure_is_an_outcome_not_an_error(client, db, clean, seeded, endpoint, audit_records):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    marker = "private-upstream-changes-prompt-detail"
    endpoint.status = 500
    endpoint.body = {"error": {"message": f"{marker}: {KEY}"}}
    response = await _ask(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "error"
    assert body["error"]["kind"] == "http_status"
    assert body["error"]["status"] == 500
    assert "HTTP 500" in body["error"]["message"]
    assert "check the service's own log or status page" in body["error"]["message"]
    assert "Response body withheld" in body["error"]["message"]
    assert body["filters"] is None and body["summary"] is None
    # The attempt is on record: the row went in before the byte left.
    rows = await _ai_rows(db)
    assert len(rows) == len(endpoint.requests) == 1
    assert rows[0].payload == {"feature": "changes_prompt", "fields": ["query_text"], "model": "system"}
    assert rows[0].occurred_at <= endpoint.called_at
    asked = [r for r in audit_records if r["action"] == "ai.changes-prompt.sent"]
    assert [(r["outcome"], r["metadata"]["error_kind"]) for r in asked] == [("error", "http_status")]
    for private in (marker, KEY):
        assert private not in response.text
        assert private not in repr(rows[0].payload)
        assert private not in json.dumps(audit_records)


async def test_an_unreachable_endpoint_is_an_outcome_not_an_error(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.fail = httpx.ConnectError("connection refused")
    response = await _ask(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "error"
    assert body["error"]["kind"] == "unreachable"
    assert body["error"]["status"] is None
    assert body["filters"] is None and body["summary"] is None


async def test_an_answer_that_is_not_filters_applies_nothing(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply("I'm sorry, I can only help with questions about your fleet.")
    response = await _ask(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "unparseable"
    assert body["filters"] is None and body["summary"] is None and body["unsupported"] is None
    assert body["error"] == {
        "kind": "malformed",
        "message": "The model's answer was not the filter settings the Prompt bar needs. "
        "Rephrase the question, or use the filters directly.",
        "status": None,
    }
    # The reply itself never comes back.
    assert "I'm sorry" not in response.text


async def test_an_empty_answer_is_unparseable_by_its_own_kind(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply("")
    body = (await _ask(client)).json()
    assert body["outcome"] == "unparseable"
    assert body["error"]["kind"] == "empty"


# --- refusals --------------------------------------------------------------------------------------


async def test_no_saved_config_is_refused_with_the_way_out(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    response = await _ask(client)
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "No AI provider is saved. An admin saves one in Settings › AI; then the Prompt bar can use it."
    )
    assert endpoint.requests == []


async def test_a_saved_key_this_instance_cannot_read_names_the_card_to_re_enter_it_on(
    client, db, clean, seeded, endpoint, monkeypatch, caplog
):
    """A restore that brought the database and not its ENCRYPTION_KEY: the key saved on
    the Anthropic card can no longer be opened. The refusal names that card and the way
    out, rather than the generic 503 about every connection's and destination's secret,
    and nothing is dialled or disclosed. Asked for by name or by default, the same."""
    from cryptography.fernet import Fernet

    from app.ai.providers import Provider
    from app.core.ai_configs import save_config
    from app.core.config import settings
    from app.core.crypto import STORED_VALUE_UNREADABLE

    await _switches(db, flag=True, consent=True)
    await save_config(
        db, Provider.anthropic, host_reach=None, base_url="https://api.anthropic.com", model="claude-fable-5-1",
        reasoning_effort=None, api_key=KEY, clear_key=False, updated_by=ADMIN[0],
    )  # fmt: skip
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())

    caplog.set_level(logging.WARNING, logger="app.api.changes_prompt")
    for extra in ({}, {"provider": "anthropic"}):
        response = await _ask(client, **extra)
        assert response.status_code == 503, response.text
        assert response.json()["detail"] == (
            "The API key saved on the Anthropic card cannot be read: this server's ENCRYPTION_KEY is not the one it "
            "was saved under. An admin re-enters the key on that card in Settings › AI and saves it, or restores the "
            "original ENCRYPTION_KEY (docs/operations.md §1)."
        )
        assert response.json()["detail"] != STORED_VALUE_UNREADABLE
    # The container log says it too, naming the next check, since main.py's handler never sees it.
    warned = [r.getMessage() for r in caplog.records if r.name == "app.api.changes_prompt"]
    assert warned and all("ENCRYPTION_KEY" in m and "Settings › AI" in m and "Anthropic" in m for m in warned)
    assert endpoint.requests == []
    assert await _ai_rows(db) == []

    # The way out works: the card still lists, its Save never opens the stored key, and
    # the key re-entered there is written under the ENCRYPTION_KEY the environment holds,
    # so the next ask gets past it and dials with the new key.
    listed = await client.get("/api/system/ai/configs")
    assert [(c["provider"], c["hasKey"]) for c in listed.json()["configs"]] == [("anthropic", True)]
    reentered = await client.put(
        "/api/system/ai/configs/anthropic",
        json={"baseUrl": "https://api.anthropic.com", "model": "claude-fable-5-1", "apiKey": REENTERED_KEY},
    )
    assert reentered.status_code == 200, reentered.text
    again = await _ask(client)
    assert again.status_code == 200, again.text
    assert [r.headers["x-api-key"] for r in endpoint.requests] == [REENTERED_KEY]


async def test_a_saved_key_from_a_newer_build_is_not_reported_as_a_wrong_key(client, db, clean, seeded, endpoint):
    """The other way a saved key can be unreadable (#480): a key id this build does not
    know. The card's own sentence would have an admin re-enter a key that is fine and a
    rollback that is not fixed by re-entering it, so this surface leaves that failure to
    the sentence naming the image. Written through raw SQL — the type decorator would
    restamp it `k1` on the way in, which is the point of it."""
    from cryptography.fernet import Fernet
    from sqlalchemy import text

    from app.ai.providers import Provider
    from app.core.ai_configs import save_config
    from app.core.crypto import get_encryption_key

    await _switches(db, flag=True, consent=True)
    await save_config(
        db, Provider.anthropic, host_reach=None, base_url="https://api.anthropic.com", model="claude-fable-5-1",
        reasoning_effort=None, api_key=KEY, clear_key=False, updated_by=ADMIN[0],
    )  # fmt: skip
    newer = "k2:" + Fernet(get_encryption_key()).encrypt(KEY.encode()).decode()
    await db.execute(
        text("UPDATE ai_provider_configs SET api_key_encrypted = :value WHERE provider = 'anthropic'"), {"value": newer}
    )
    await db.commit()

    response = await _ask(client)

    assert response.status_code == 503, response.text
    detail = response.json()["detail"]
    assert "key id k2" in detail and "older than the database" in detail
    assert "re-enters the key" not in detail and "Settings › AI" not in detail
    assert endpoint.requests == []


async def test_the_flag_off_refuses_before_anything_is_dialled(client, db, clean, seeded, endpoint):
    await _saved(db)
    response = await _ask(client)
    assert response.status_code == 409
    assert "AI features are off" in response.json()["detail"]
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


async def test_consent_off_refuses_before_anything_is_dialled(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=False)
    await _saved(db)
    response = await _ask(client)
    assert response.status_code == 409
    assert "consent is off" in response.json()["detail"]
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


async def test_an_empty_question_is_refused(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    for question in ("", "   "):
        response = await _ask(client, question)
        assert response.status_code == 422, question
        assert response.json()["detail"] == "Type a question first."
    # Something was typed, and sanitising removed all of it: the sentence says what went.
    for question in ("\u200b\u202e\t\n", "<|im_start|><|im_end|>"):
        response = await _ask(client, question)
        assert response.status_code == 422, question
        assert response.json()["detail"].startswith("The question held only what the Prompt bar removes before sending")
    assert endpoint.requests == []


async def test_a_question_too_long_is_refused_without_being_echoed(client, db, clean, seeded, endpoint):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    question = "wireshark " * 201
    response = await _ask(client, question)
    assert response.status_code == 422
    assert "Shorten it" in response.json()["detail"]
    assert "wireshark wireshark" not in response.text
    assert endpoint.requests == []


@pytest_asyncio.fixture(loop_scope="session")
async def second_jamf(db, seeded):
    """Sales and Finance share a department number, a subject ID and an application."""
    from app.models.schema import JamfOrgUnit, MdmConnection

    other = MdmConnection(
        name=f"changes prompt second {uuidlib.uuid4().hex[:8]}", provider="jamf", base_url="https://two.jamfcloud.com"
    )
    db.add(other)
    await db.flush()
    cid = other.id
    now = datetime.now(UTC)
    sales = JamfOrgUnit(
        mdm_connection_id=cid, kind="department", external_id="5", name="Sales", first_seen_at=now, last_seen_at=now
    )
    db.add_all(
        [
            sales,
            _change(
                cid,
                subject_id="301",
                subject_label="Second Jamf",
                serial_number="OTHER301",
                device_meta={"departmentId": "5"},
                entry_identity=_app("Wireshark", "org.wireshark.Wireshark"),
                observed_at=seeded["base"] + timedelta(days=1),
                collected_at=seeded["base"] + timedelta(days=1),
            ),
        ]
    )
    await db.commit()
    try:
        yield sales
    finally:
        await db.rollback()
        await db.execute(delete(MdmConnection).where(MdmConnection.id == cid))
        await db.commit()


@pytest.mark.parametrize("term", ["search", "filter"])
async def test_resolved_department_uses_the_same_connection_in_prompt_and_feed(
    client, db, clean, seeded, endpoint, second_jamf, term
):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    endpoint.body = _reply(json.dumps({**WIRESHARK, term: "Finance"}))
    question = "wireshark changes in Finance" if term == "search" else "which apps changed in Finance"
    response = await _ask(client, question)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "applied", body
    filters = body["filters"]
    assert filters["department"] == "5" and filters["connectionId"] == seeded["connection_id"]
    params = {key: value for key, value in filters.items() if value is not None and key != "departmentName"}
    feed = (await client.get("/api/changes", params=params)).json()
    summary = body["summary"]
    assert summary["total"] == summary["devicesTotal"] == feed["total"] == feed["devicesTotal"] == 1
    assert summary["when"]["observedAt"] == feed["items"][0]["observedAt"] == _wire(seeded["base"])
    assert [row["serialNumber"] for row in feed["items"]] == ["TESTMAC001"]
    assert [row["serial"] for row in summary["devices"]] == ["TESTMAC001"]
    assert all(row["connectionId"] == filters["connectionId"] for row in summary["devices"])

    # A legacy raw ID on its own still means every matching stamp across connections.
    raw = (await client.get("/api/changes", params={"department": "5", "subjectId": "301"})).json()
    assert {row["serialNumber"] for row in raw["items"]} >= {"TESTMAC001", "OTHER301"}
    policy = (await client.get("/api/changes/policy")).json()
    assert {"connectionId": seeded["connection_id"], "id": "5", "name": "Finance"} in policy["knownDepartments"]
    assert {"connectionId": second_jamf.mdm_connection_id, "id": "5", "name": "Sales"} in policy["knownDepartments"]


@pytest.mark.parametrize("term", ["search", "filter"])
async def test_same_name_same_id_on_two_connections_is_not_one_department(client, db, clean, seeded, endpoint, second_jamf, term):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    second_jamf.name = "FINANCE"
    await db.commit()
    endpoint.body = _reply(json.dumps({**WIRESHARK, term: "Finance"}))
    body = (await _ask(client, "which apps changed in Finance")).json()
    assert body["outcome"] == "invalid", body
    assert body["filters"] is None and body["summary"] is None
    assert body["error"]["kind"] == "department_unresolved"
    assert "Connection ID and Department ID" in body["error"]["message"]


@pytest.mark.parametrize("bad_id", ["", " 5 ", "0", "5.0"])
async def test_unusable_department_id_does_not_turn_into_an_unfiltered_question(client, db, clean, endpoint, second_jamf, bad_id):
    await _switches(db, flag=True, consent=True)
    await _saved(db)
    second_jamf.external_id = bad_id
    await db.commit()
    endpoint.body = _reply(json.dumps({**WIRESHARK, "filter": "Sales"}))
    body = (await _ask(client, "which apps changed in Sales")).json()
    assert body["outcome"] == "invalid", body
    assert body["filters"] is None and body["summary"] is None
