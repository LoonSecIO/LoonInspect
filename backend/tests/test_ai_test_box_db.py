"""POST /api/system/ai/test through the whole door (#319): the URL rule, the reach
table, the gate, the disclosure row, the wire, and what comes back.

The endpoint is stood in for by an `httpx.MockTransport` installed on
`app.api.ai.transport_override`; the recorder notes when it was called so the
disclosure row's timestamp can be shown to precede the first byte. Needs a real
Postgres for the gate's rows, so it is gated on RUN_DB_TESTS like its siblings.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

ADMIN = ("ai-test-box-admin@example.com", "ai-test-box-admin-password")
AUDITOR = ("ai-test-box-auditor@example.com", "ai-test-box-auditor-password")
KEY = "sk-test-box-key-never-shown"

REPLY = {
    "model": "qwen3.5:2b-mlx",
    "choices": [{"message": {"content": "Because they don't have the guts.", "reasoning": "skeletons"}, "finish_reason": "stop"}],
    "usage": {"completion_tokens": 57},
}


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
        for (email, password), role in ((ADMIN, "admin"), (AUDITOR, "auditor")):
            if (await db.execute(select(Account).where(Account.email == email))).scalars().first() is None:
                await create_account(db, email=email, display_name=role, password=password, roles=(role,))
        await db.commit()


async def _signed_in(email: str, password: str) -> httpx.AsyncClient:
    from app.main import app

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://ai.example.com")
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
async def db(accounts):
    from app.core.database import session_for_tenant
    from app.core.tenancy import OPERATIONAL_TENANT_ID

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as session:
        yield session


async def _reset(db) -> None:
    from app.core.ai import AI_SHARE_TIER
    from app.core.feature_flags import AI_FEATURES_FLAG
    from app.models.schema import DataSharingSettings, FeatureFlag, ShareLog

    await db.rollback()
    await db.execute(delete(FeatureFlag).where(FeatureFlag.key == AI_FEATURES_FLAG))
    await db.execute(delete(ShareLog).where(ShareLog.tier == AI_SHARE_TIER))
    row = (await db.execute(select(DataSharingSettings))).scalar_one_or_none()
    if row is not None:
        row.ai_inference = False
    await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def clean(db):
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


async def _ai_rows(db) -> list:
    from app.core.ai import AI_SHARE_TIER
    from app.models.schema import ShareLog

    await db.rollback()
    # Sorted, so the rows come back as they were written and not as they lie in the table.
    return (await db.execute(select(ShareLog).where(ShareLog.tier == AI_SHARE_TIER).order_by(ShareLog.id))).scalars().all()


class Recorder:
    def __init__(self, status: int = 200, body: dict | None = None) -> None:
        self.status = status
        self.body = body if body is not None else REPLY
        self.requests: list[httpx.Request] = []
        self.called_at: datetime | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.called_at = datetime.now(UTC)
        return httpx.Response(self.status, json=self.body)


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr("app.api.ai.transport_override", httpx.MockTransport(recorder))
    return recorder


def _body(**overrides):
    body = {
        "provider": "openai_compatible",
        "baseUrl": "http://host.docker.internal:11434/v1",
        "model": "qwen3.5:2b-mlx",
        "prompt": "Tell me a joke.",
        "reasoningEffort": "none",
    }
    body.update(overrides)
    return body


async def test_flag_off_refuses_before_anything_is_dialled(client, db, clean, endpoint):
    response = await client.post("/api/system/ai/test", json=_body())
    assert response.status_code == 409
    assert "AI features are off" in response.json()["detail"]
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


async def test_consent_off_refuses_the_off_pod_call(client, db, clean, endpoint):
    await _switches(db, flag=True, consent=False)
    response = await client.post("/api/system/ai/test", json=_body())
    assert response.status_code == 409
    assert "consent is off" in response.json()["detail"]
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


async def test_a_permitted_send_writes_the_row_first_and_returns_the_reply(client, db, clean, endpoint):
    await _switches(db, flag=True, consent=True)
    # The reply names another model; the row keeps the one asked for (#739).
    endpoint.body = REPLY | {"model": "pcc"}
    response = await client.post("/api/system/ai/test", json=_body())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "answered"
    assert body["content"] == "Because they don't have the guts."
    assert body["reasoning"] == "skeletons"
    assert body["destination"] == "http://host.docker.internal:11434"
    assert body["completionTokens"] == 57
    assert body["error"] is None
    assert body["model"] == "pcc"

    # The wire carried exactly the documented shape, to the documented path.
    assert len(endpoint.requests) == 1
    request = endpoint.requests[0]
    assert str(request.url) == "http://host.docker.internal:11434/v1/chat/completions"
    assert "authorization" not in request.headers
    # Dialled through the Docker Desktop reach, so the Mac's loopback name is presented.
    assert request.headers["host"] == "127.0.0.1:11434"

    # One disclosure row, naming the destination, the model asked for and the one field
    # that left, and committed before the endpoint saw the first byte.
    rows = await _ai_rows(db)
    assert len(rows) == 1
    assert rows[0].endpoint == "http://host.docker.internal:11434"
    assert rows[0].payload == {"feature": "ai_test_box", "fields": ["prompt_text"], "model": "qwen3.5:2b-mlx"}
    assert rows[0].occurred_at <= endpoint.called_at


async def test_the_key_reaches_the_wire_and_nothing_else(client, db, clean, endpoint, caplog):
    await _switches(db, flag=True, consent=True)
    with caplog.at_level(logging.DEBUG):
        response = await client.post("/api/system/ai/test", json=_body(apiKey=KEY))
    assert response.status_code == 200, response.text
    assert endpoint.requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in response.text
    assert KEY not in caplog.text
    rows = await _ai_rows(db)
    assert KEY not in repr(rows[0].payload)


async def test_an_over_long_key_is_refused_without_being_echoed(client, db, clean, endpoint):
    """Bounded in the route, not the schema, for the test box and the listing alike: the
    route's refusal says what to check, where the schema's would only count characters,
    and neither sends the key back. Refused before the gate, as the schema's check was."""
    await _switches(db, flag=True, consent=True)
    too_long = KEY + "x" * 512
    listing = {"provider": "openai_compatible", "baseUrl": "http://host.docker.internal:11434/v1", "apiKey": too_long}
    for path, body in (("/api/system/ai/test", _body(apiKey=too_long)), ("/api/system/ai/models", listing)):
        response = await client.post(path, json=body)
        assert response.status_code == 422, path
        assert "longer than the 512 characters Settings › AI accepts" in response.json()["detail"], path
        assert KEY not in response.text, path
    assert endpoint.requests == []
    assert await _ai_rows(db) == []

    # 512 characters is still a key, and it reaches the wire.
    at_bound = await client.post("/api/system/ai/test", json=_body(apiKey="k" * 512))
    assert at_bound.status_code == 200, at_bound.text
    assert endpoint.requests[0].headers["authorization"] == f"Bearer {'k' * 512}"


async def test_anthropic_needs_a_key_and_speaks_its_own_wire(client, db, clean, endpoint):
    await _switches(db, flag=True, consent=True)
    anthropic = {"provider": "anthropic", "baseUrl": "https://api.anthropic.com", "model": "claude-fable-5-1"}
    refused = await client.post("/api/system/ai/test", json=_body(**anthropic))
    assert refused.status_code == 422
    assert "needs an API key" in refused.json()["detail"]
    assert endpoint.requests == []

    endpoint.body = {
        "model": "claude-fable-5-1",
        "content": [{"type": "text", "text": "A joke."}],
        "stop_reason": "end_turn",
        "usage": {"output_tokens": 3},
    }
    response = await client.post("/api/system/ai/test", json=_body(**anthropic, apiKey=KEY, reasoningEffort=None))
    assert response.status_code == 200, response.text
    assert response.json()["wire"] == "anthropic_messages"
    assert response.json()["content"] == "A joke."
    request = endpoint.requests[-1]
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == KEY
    assert request.headers["host"] == "api.anthropic.com"  # no reach, no presentation
    assert request.headers["anthropic-version"] == "2023-06-01"
    # The box's default temperature stays off Anthropic's wire, and thinking gets room above its 1024 (#1145).
    from app.ai.adapters import ANTHROPIC_THINKING_TOKENS

    sent = json.loads(request.content)
    assert "temperature" not in sent
    assert sent["max_tokens"] == 1024 + ANTHROPIC_THINKING_TOKENS


async def test_apple_takes_no_reasoning_effort_and_is_refused_before_the_gate(client, db, clean, endpoint):
    """`fm serve` answers 400 to any reasoning effort on its system model, "none" included,
    so a test that names one is refused here with the way out, before anything is dialled
    or disclosed. Without one, the Apple card's test goes out carrying no such field."""
    await _switches(db, flag=True, consent=True)
    apple = {"provider": "apple_fm", "baseUrl": "http://host.docker.internal:1976/v1", "model": "system"}
    for effort in ("none", "low"):
        refused = await client.post("/api/system/ai/test", json=_body(**apple, reasoningEffort=effort))
        assert refused.status_code == 422, effort
        assert refused.json()["detail"] == (
            "Apple's on-device model takes no reasoning effort — fm serve refuses it on the system model. "
            "Save the Apple Foundation Models card again from Settings › AI; the page sends none."
        )
    assert endpoint.requests == []
    assert await _ai_rows(db) == []

    answered = await client.post("/api/system/ai/test", json=_body(**apple, reasoningEffort=None))
    assert answered.status_code == 200, answered.text
    assert str(endpoint.requests[0].url) == "http://host.docker.internal:1976/v1/chat/completions"
    assert "reasoning_effort" not in json.loads(endpoint.requests[0].content)


SYSTEM_ONLY = (
    "The Apple card uses only Apple's on-device model, system. pcc is Private Cloud Compute, which runs on Apple's "
    "servers, not on this Mac. An admin saves the Apple Foundation Models card again in "
    "Settings › AI with the model system."
)


async def test_apple_takes_only_its_on_device_model_and_lists_only_that(client, db, clean, endpoint):
    """`fm serve` also serves `pcc`, Private Cloud Compute, on Apple's servers, behind the one
    origin the share log records (#738). A test naming it, or any model but `system`, is refused
    with the way out before anything is dialled or disclosed; Load models keeps only `system`."""
    await _switches(db, flag=True, consent=True)
    apple = {"provider": "apple_fm", "baseUrl": "http://host.docker.internal:1976/v1", "reasoningEffort": None}
    for model in ("pcc", "qwen3.5:2b-mlx"):
        refused = await client.post("/api/system/ai/test", json=_body(**apple, model=model))
        assert refused.status_code == 422, model
        assert refused.json()["detail"] == SYSTEM_ONLY
    assert endpoint.requests == []
    assert await _ai_rows(db) == []

    endpoint.body = {"object": "list", "data": [{"id": "system"}, {"id": "pcc"}]}
    listed = await client.post("/api/system/ai/models", json={"provider": "apple_fm", "baseUrl": apple["baseUrl"]})
    assert listed.status_code == 200, listed.text
    assert [m["id"] for m in listed.json()["models"]] == ["system"]
    entries = (await client.get("/api/system/ai/providers")).json()["entries"]
    assert next(e["models"] for e in entries if e["provider"] == "apple_fm") == ["system"]


async def test_a_reserved_reach_is_refused_by_name_before_the_gate(client, db, clean, endpoint):
    await _switches(db, flag=True, consent=True)
    response = await client.post("/api/system/ai/test", json=_body(hostReach="orbstack"))
    assert response.status_code == 400
    assert "orbstack" in response.json()["detail"]
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


async def test_a_blocked_url_is_refused_before_the_gate(client, db, clean, endpoint):
    await _switches(db, flag=True, consent=True)
    response = await client.post("/api/system/ai/test", json=_body(baseUrl="http://169.254.169.254/v1"))
    assert response.status_code == 422
    assert "link-local" in response.json()["detail"]
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


async def test_an_upstream_failure_is_reported_in_the_reply_and_the_attempt_is_on_record(client, db, clean, endpoint, caplog):
    await _switches(db, flag=True, consent=True)
    marker = "private-upstream-test-box-detail"
    endpoint.status = 500
    endpoint.body = {"error": {"message": f"{marker}: {KEY}"}}
    with caplog.at_level(logging.DEBUG):
        response = await client.post("/api/system/ai/test", json=_body(apiKey=KEY))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "error"
    assert body["error"]["kind"] == "http_status"
    assert body["error"]["status"] == 500
    assert "HTTP 500" in body["error"]["message"]
    assert "check the service's own log or status page" in body["error"]["message"]
    assert "Response body withheld" in body["error"]["message"]
    rows = await _ai_rows(db)
    assert len(rows) == len(endpoint.requests) == 1
    assert rows[0].payload == {"feature": "ai_test_box", "fields": ["prompt_text"], "model": "qwen3.5:2b-mlx"}
    assert rows[0].occurred_at <= endpoint.called_at
    assert endpoint.requests[0].headers["authorization"] == f"Bearer {KEY}"
    for private in (marker, KEY):
        assert private not in response.text
        assert private not in caplog.text
        assert private not in repr(rows[0].payload)


async def test_an_auditor_may_read_the_table_but_not_send(accounts, db, clean):
    # The flag first: the table is part of the AI area, so it is served only while the
    # area is on (#402). What this test is about is the permission, one switch further in.
    await _switches(db, flag=True, consent=False)
    auditor = await _signed_in(*AUDITOR)
    try:
        listing = await auditor.get("/api/system/ai/providers")
        assert listing.status_code == 200
        refused = await auditor.post("/api/system/ai/test", json=_body())
        assert refused.status_code == 403
    finally:
        await auditor.aclose()


@pytest.mark.parametrize("path", ["/api/system/ai/providers", "/api/system/ai/host"])
async def test_a_read_of_the_area_is_refused_while_the_flag_is_off(client, clean, path):
    """The flag gates the whole area, in both directions (#402): with it off, the two reads
    Settings > AI opens with say so rather than serving what is behind them."""
    response = await client.get(path)
    assert response.status_code == 409, response.text
    assert "AI features are off" in response.json()["detail"]


async def test_the_table_and_the_detection_are_served(client, db, clean):
    await _switches(db, flag=True, consent=False)
    providers = (await client.get("/api/system/ai/providers")).json()
    assert [e["provider"] for e in providers["entries"]] == ["apple_fm", "openai_compatible", "anthropic"]
    reaches = {r["reach"]: r for r in providers["reaches"]}
    assert reaches["docker_desktop"] == {"reach": "docker_desktop", "hostname": "host.docker.internal", "implemented": True}
    assert reaches["orbstack"]["implemented"] is False
    assert providers["reasoningEfforts"][0] == "none"

    host = (await client.get("/api/system/ai/host")).json()
    assert set(host) >= {"runtime", "hostOs", "appleSilicon", "aliasResolves", "dockerDesktopOnMacos", "evidence"}


# --- the model listing (#322) ---------------------------------------------------------------


MODELS_REPLY = {"object": "list", "data": [{"id": "qwen3.5:2b-mlx"}, {"id": "gemma4:26b"}]}


async def test_the_gate_takes_a_call_that_carries_nothing_of_the_fleet_only_when_declared(db, clean):
    from app.core.ai import require_ai

    await _switches(db, flag=True, consent=True)
    # Naming fields while declaring none is refused as the lie it is.
    with pytest.raises(ValueError):
        await require_ai(db, feature="ai_model_listing", destination="http://x", fields=["a"], carries_no_fleet_data=True)
    # An undeclared off-pod call with no fields is still the programming error it was.
    with pytest.raises(ValueError):
        await require_ai(db, feature="ai_model_listing", destination="http://x")
    await require_ai(db, feature="ai_model_listing", destination="http://x", carries_no_fleet_data=True)
    rows = await _ai_rows(db)
    assert len(rows) == 1
    assert rows[0].payload == {"feature": "ai_model_listing", "fields": []}


async def test_the_listing_is_gated_like_a_send(client, db, clean, endpoint):
    body = {"provider": "openai_compatible", "baseUrl": "http://host.docker.internal:11434/v1"}
    refused = await client.post("/api/system/ai/models", json=body)
    assert refused.status_code == 409
    assert endpoint.requests == []

    await _switches(db, flag=True, consent=False)
    refused = await client.post("/api/system/ai/models", json=body)
    assert refused.status_code == 409
    assert "consent" in refused.json()["detail"]
    assert endpoint.requests == []
    assert await _ai_rows(db) == []


async def test_a_permitted_listing_writes_an_empty_disclosure_and_returns_the_models(client, db, clean, endpoint):
    await _switches(db, flag=True, consent=True)
    endpoint.body = MODELS_REPLY
    body = {"provider": "openai_compatible", "baseUrl": "http://host.docker.internal:11434/v1", "apiKey": KEY}
    response = await client.post("/api/system/ai/models", json=body)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [m["id"] for m in body["models"]] == ["gemma4:26b", "qwen3.5:2b-mlx"]
    assert body["destination"] == "http://host.docker.internal:11434"
    assert body["error"] is None
    assert KEY not in response.text

    request = endpoint.requests[0]
    assert request.method == "GET"
    assert str(request.url) == "http://host.docker.internal:11434/v1/models"
    assert request.headers["authorization"] == f"Bearer {KEY}"

    rows = await _ai_rows(db)
    assert len(rows) == 1
    assert rows[0].payload == {"feature": "ai_model_listing", "fields": []}
    assert rows[0].endpoint == "http://host.docker.internal:11434"
    assert rows[0].occurred_at <= endpoint.called_at


async def test_a_listing_failure_is_reported_not_raised(client, db, clean, endpoint, caplog):
    await _switches(db, flag=True, consent=True)
    marker = "private-upstream-model-list-detail"
    endpoint.status = 401
    endpoint.body = {"error": {"message": f"{marker}: {KEY}", "type": "authentication_error"}}
    with caplog.at_level(logging.DEBUG):
        response = await client.post(
            "/api/system/ai/models", json={"provider": "anthropic", "baseUrl": "https://api.anthropic.com", "apiKey": KEY}
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["models"] == []
    assert body["error"]["kind"] == "http_status"
    assert body["error"]["status"] == 401
    assert "HTTP 401" in body["error"]["message"]
    assert "did not accept the API key" in body["error"]["message"]
    assert "expired or been revoked" in body["error"]["message"]
    assert "Response body withheld" in body["error"]["message"]
    assert str(endpoint.requests[0].url) == "https://api.anthropic.com/v1/models?limit=500"
    assert endpoint.requests[0].headers["x-api-key"] == KEY
    rows = await _ai_rows(db)
    assert len(rows) == len(endpoint.requests) == 1
    assert rows[0].payload == {"feature": "ai_model_listing", "fields": []}
    assert rows[0].occurred_at <= endpoint.called_at
    for private in (marker, KEY):
        assert private not in response.text
        assert private not in caplog.text
        assert private not in repr(rows[0].payload)


async def test_saved_key_only_works_at_the_same_revision_url_and_reach(clean, db, client, endpoint):
    from app.ai.providers import Provider
    from app.core.ai_configs import delete_config
    from app.models.schema import AIUsageAttempt

    await _switches(db, flag=True, consent=True)
    path = "/api/system/ai/configs/openai_compatible"
    card = {"baseUrl": "https://router.example.com/v1", "hostReach": "custom", "model": "tool-model", "apiKey": KEY}
    try:
        saved = await client.put(path, json=card | {"allowAsk": True})
        assert saved.status_code == 200 and saved.json()["allowAsk"] and KEY not in saved.text
        body = _body(baseUrl=card["baseUrl"], hostReach="custom", model="tool-model", savedKeyUpdatedAt=saved.json()["updatedAt"])
        response = await client.post("/api/system/ai/test", json=body)
        assert response.json()["outcome"] == "answered" and KEY not in response.text
        assert endpoint.requests[0].headers["Authorization"] == f"Bearer {KEY}"
        endpoint.body = {"data": [{"id": "tool-model"}]}
        listed = await client.post("/api/system/ai/models", json=body)
        assert listed.json()["models"][0]["id"] == "tool-model" and KEY not in listed.text
        assert endpoint.requests[1].headers["Authorization"] == f"Bearer {KEY}"
        for override in ({"baseUrl": card["baseUrl"] + "/other"}, {"hostReach": "docker_desktop"}, {"provider": "anthropic"}):
            refused = await client.post("/api/system/ai/test", json=body | override)
            assert refused.status_code == 409 and KEY not in refused.text
        conflict = await client.post("/api/system/ai/test", json=body | {"apiKey": "another"})
        assert conflict.status_code == 422
        discovery = await client.post("/api/system/ai/test", json=body | {"ollamaPolicy": {}})
        assert discovery.status_code == 409 and len(endpoint.requests) == 2
        endpoint.body = {"data": [{"id": KEY}]}
        reflected = await client.post("/api/system/ai/models", json=body)
        assert reflected.json()["error"]["kind"] == "malformed" and KEY not in reflected.text
        echo_time = datetime.now(UTC)
        endpoint.body = REPLY | {"model": KEY}
        reflected = await client.post("/api/system/ai/test", json=body)
        assert reflected.json()["outcome"] == "error" and KEY not in reflected.text
        attempts = await db.scalars(select(AIUsageAttempt.reported).where(AIUsageAttempt.finished_at >= echo_time))
        assert KEY not in attempts.all()
        updated = await client.put(path, json=card | {"model": "other-model"})
        assert updated.json()["allowAsk"] is False
        assert (await client.post("/api/system/ai/test", json=body)).status_code == 409
        assert len(endpoint.requests) == 4
    finally:
        await delete_config(db, Provider.openai_compatible)
