"""Provider context provenance through an authenticated card save, real selection and the bounded adapter."""

import asyncio

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException

from app.ai import adapters
from app.ai.providers import Provider
from app.api.ai import judged_endpoint, selected_window
from app.core.ai import AIConsentMissing, AIFeaturesDisabled
from app.core.ai_configs import get_config
from app.core.config import settings
from app.core.database import bound_tenant_id, session_for_tenant
from app.core.ollama import select_model
from tests.test_ai_configs_db import accounts, client, db, pytestmark  # noqa: F401
from tests.test_changes_prompt_db import _ai_rows, _reset, _switches

BASE = "https://127.0.0.1:8443/v1"


@pytest_asyncio.fixture(autouse=True, loop_scope="session")
async def consent(db):  # noqa: F811
    await _reset(db)
    await _switches(db, flag=True, consent=True)
    yield
    await _reset(db)


async def resolve(session, provider, respond):
    await session.rollback()  # Observe saves committed through the API's separate session.
    config = await get_config(session, provider)
    transport = httpx.MockTransport(respond)
    key = config.api_key_encrypted
    _, base, destination, host = await judged_endpoint(provider, config.host_reach, config.base_url, carries_key=bool(key))
    selection = await select_model(
        session,
        provider=provider,
        pinned=config.model,
        policy=config.ollama_policy,
        base=base,
        destination=destination,
        host=host,
        key=key,
        transport=transport,
        gate_at_admission=True,
    )
    return await selected_window(session, config, selection, base, destination, host, transport)


@pytest.mark.parametrize("provider", [Provider.openai_compatible, Provider.anthropic])
async def test_pinned_input_window_and_exact_confirmation(db, client, provider):  # noqa: F811
    anthropic = provider is Provider.anthropic
    base = BASE.removesuffix("/v1") if anthropic else "https://host.docker.internal:11434/v1"
    card = {
        "baseUrl": base,
        "model": "fixture",
        "apiKey": "synthetic-key",
        "hostReach": "custom" if anthropic else "docker_desktop",
    }
    if not anthropic:
        card["serviceKind"] = "compatible"
    path = f"/api/system/ai/configs/{provider.value}"
    assert (await client.put(path, json=card)).status_code == 200
    metadata = {"id": "fixture", "max_tokens": 9999}
    calls = []

    def respond(req):
        assert req.method == "GET" and not req.content
        assert req.url.path == ("/v1/models/fixture" if anthropic else "/v1/models")
        calls.append(req.headers["host"])
        display_page = [{"id": f"other-{i}"} for i in range(500)]
        return httpx.Response(200, json=metadata if anthropic else {"data": [*display_page, metadata]})

    assert await resolve(db, provider, respond) is None
    window = {"baseUrl": base, "model": "fixture", "tokens": 4096}
    pasted = {"baseUrl": " " + base + "/ "}
    assert (await client.put(path, json=card | pasted | {"verifiedWindow": window | pasted})).json()["verifiedWindow"] == window
    assert (await client.put(path, json=card)).json()["verifiedWindow"] == window
    assert await resolve(db, provider, respond) == 4096
    metadata["max_input_tokens" if anthropic else "max_model_len"] = 2048
    assert await resolve(db, provider, respond) == 2048
    metadata["id"] = "unselected"
    assert await resolve(db, provider, respond) == 4096
    assert [r.payload for r in await _ai_rows(db)] == [{"feature": "ai_model_listing", "fields": []}] * 4
    for edit in ({"model": "another"}, {"baseUrl": base + "/other"}, {"hostReach": "docker_desktop" if anthropic else "custom"}):
        changed = card | edit
        assert (await client.put(path, json=changed | {"verifiedWindow": window})).status_code == 422
        assert (await client.put(path, json=changed)).json()["verifiedWindow"] is None
        if "hostReach" in edit:
            assert await resolve(db, provider, respond) is None
            if not anthropic:
                assert calls[-2:] == ["127.0.0.1:11434", "host.docker.internal:11434"]
            confirmed = window | edit
            assert (await client.put(path, json=changed | {"verifiedWindow": confirmed})).json()["verifiedWindow"] == confirmed
            assert await resolve(db, provider, respond) == 4096
        assert (await client.put(path, json=card | {"verifiedWindow": window})).status_code == 200
    old_writer = await get_config(db, provider)
    old_writer.model = "changed-by-older-version"
    await db.commit()
    assert (await client.get("/api/system/ai/configs")).json()["configs"][0]["verifiedWindow"] is None
    assert (await client.put(path, json=card | {"verifiedWindow": None})).json()["verifiedWindow"] is None
    await _switches(db, flag=True, consent=False)
    with pytest.raises(AIConsentMissing):
        await resolve(db, provider, respond)
    assert len(calls) == 6


@pytest.mark.parametrize("custom", [False, True], ids=["native-auto", "configured-proxy"])
async def test_pinned_ollama_uses_exact_running_model_then_its_saved_limit(db, client, custom):  # noqa: F811
    base = BASE.replace("/v1", "/team/v1") if custom else "http://127.0.0.1:11434/v1"
    pair = {"baseUrl": base, "model": "fixture:27b"}
    card = pair | ({"serviceKind": "ollama", "apiKey": "synthetic-key"} if custom else {})
    path = "/api/system/ai/configs/openai_compatible"
    assert (await client.put(path, json=card)).status_code == 200
    rows = [{"name": "fixture:2b", "context_length": 99999}]

    def running(req):
        assert req.url.path == ("/team/api/ps" if custom else "/api/ps")
        assert req.method == "GET" and not req.content and "authorization" not in req.headers
        return httpx.Response(200, json={"models": rows})

    assert await resolve(db, Provider.openai_compatible, running) is None
    assert (await client.put(path, json=card | {"verifiedWindow": pair | {"tokens": 4096}})).status_code == 200
    for reported, expected in [(None, 4096), (False, 4096), ("32768", 4096), (8192, 8192), (2048, 2048)]:
        rows[:] = [rows[0], {"name": pair["model"], "context_length": reported}]
        assert await resolve(db, Provider.openai_compatible, running) == expected
    assert [row.payload for row in await _ai_rows(db)] == [{"feature": "ai_model_listing", "fields": []}] * 6


async def test_pinned_optional_census_preserves_compatible_metadata_and_consent(db, client):  # noqa: F811
    card = {"baseUrl": BASE, "model": "fixture", "serviceKind": "ollama", "apiKey": "synthetic-key"}
    assert (await client.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200
    paths = []
    withdraw = False

    async def reply(req):
        paths.append(req.url.path)
        if req.url.path == "/api/ps":
            assert "authorization" not in req.headers
            if withdraw:
                async with session_for_tenant(bound_tenant_id(db)) as admin:
                    await _switches(admin, flag=True, consent=False)
            return httpx.Response(404)
        assert req.headers["authorization"] == "Bearer synthetic-key"
        return httpx.Response(200, json={"data": [{"id": "fixture", "max_model_len": 2048}]})

    assert await resolve(db, Provider.openai_compatible, reply) == 2048
    withdraw = True
    with pytest.raises(AIConsentMissing):
        await resolve(db, Provider.openai_compatible, reply)
    assert paths == ["/api/ps", "/v1/models", "/api/ps"]
    assert len(await _ai_rows(db)) == 2


@pytest.mark.parametrize("reported", [2048, None])
async def test_apple_uses_a_listed_window_then_the_one_measured_for_its_card(
    db,  # noqa: F811
    client,  # noqa: F811
    monkeypatch,
    real_apple_requirements,
    reported,
):
    """A window `fm serve` lists is used as any endpoint's is. It lists none today, and then the
    Apple card's window is the one LoonInspect measured (#1185): none until then, 8,192 once all
    three requirements hold, and gone when the Mac's facts or a Save move away from it."""
    from app.core import apple_requirements
    from app.core.ai_configs import keep_window

    base = "http://host.docker.internal:1976/v1"
    card = {"baseUrl": base, "model": "system"}
    path = "/api/system/ai/configs/apple_fm"
    assert (await client.put(path, json=card)).status_code == 200
    assert (await client.put(path, json=card | {"verifiedWindow": card | {"tokens": 4096}})).status_code == 422
    for name, value in (("endpoint", base), ("version", "27.2"), ("chip", "Apple M2")):
        monkeypatch.setattr(settings, f"apple_fm_host_{name}", value)

    hosts = []

    def respond(req):
        hosts.append(req.headers["host"])
        assert req.method == "GET" and req.url.path == "/v1/models" and not req.content
        models = [{"id": "pcc", "max_model_len": 9999}, {"id": "system", "max_model_len": reported}]
        return httpx.Response(200, json={"data": models})

    assert await resolve(db, Provider.apple_fm, respond) == reported
    assert (await _ai_rows(db))[0].payload == {"feature": "ai_model_listing", "fields": []}
    measured = apple_requirements.to_store(
        apple_requirements.card_of(base, None, "system"), "27.2", "Apple M2", apple_requirements.Measurement("at_least")
    )
    kept = {"base_url": base, "model": "system", "host_reach": "docker_desktop"}
    assert await keep_window(db, Provider.apple_fm, **kept, window=measured)
    assert await resolve(db, Provider.apple_fm, respond) == (reported or 8192)
    # A statement that stops being about this Mac leaves the measurement nothing to count for.
    monkeypatch.setattr(settings, "apple_fm_host_version", "27.1")
    assert await resolve(db, Provider.apple_fm, respond) == reported
    monkeypatch.setattr(settings, "apple_fm_host_version", "27.2")
    assert await resolve(db, Provider.apple_fm, respond) == (reported or 8192)
    # A Save that moves the reach drops the measurement with it.
    assert (await client.put(path, json=card | {"hostReach": "custom"})).status_code == 200
    assert await resolve(db, Provider.apple_fm, respond) == reported
    assert hosts == ["127.0.0.1:1976"] * 4 + ["host.docker.internal:1976"]


@pytest.mark.parametrize(("active", "expected"), [(2048, 2048), (None, None), (False, None), ("8192", None)])
async def test_loaded_window_belongs_to_the_selected_model(db, client, active, expected):  # noqa: F811
    pair = {"baseUrl": BASE, "model": "pinned"}
    card = pair | {"verifiedWindow": pair | {"tokens": 4096}, "ollamaPolicy": {"preferences": ["loaded"]}}
    assert (await client.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200

    def respond(req):
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "loaded", "context_length": active}]})
        assert req.url.path == "/api/show"
        return httpx.Response(200, json={"capabilities": ["completion"]})

    assert await resolve(db, Provider.openai_compatible, respond) == expected
    assert [r.payload for r in await _ai_rows(db)] == [{"feature": "ollama_model_discovery", "fields": []}]


@pytest.mark.parametrize("dynamic", [False, True], ids=["pinned", "ollama"])
@pytest.mark.parametrize("outcome", ["consent_off", "flag_off", "timeout"])
async def test_queued_discovery(db, client, monkeypatch, dynamic, outcome):  # noqa: F811
    from app.api.feature_flags import update_feature_flag
    from app.core.feature_flags import AI_FEATURES_FLAG
    from app.schemas.feature_flags import FeatureFlagUpdate

    card = {"baseUrl": BASE, "model": "fixture", "apiKey": "synthetic-key"}
    if dynamic:
        card["ollamaPolicy"] = {"preferences": ["loaded"]}
    assert (await client.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200

    slots = adapters._wire_slots()
    queued = asyncio.Event()

    def shared_slots():
        queued.set()
        return slots

    monkeypatch.setattr(adapters, "_wire_slots", shared_slots)
    calls = []
    async with asyncio.timeout(8):
        for _ in range(adapters.MAX_CONCURRENT_CALLS):
            await slots.acquire()
        task = asyncio.create_task(resolve(db, Provider.openai_compatible, calls.append))
        try:
            await queued.wait()
            async with session_for_tenant(bound_tenant_id(db)) as admin:
                assert not await _ai_rows(admin)
                if outcome == "timeout":
                    expected = HTTPException if dynamic else adapters.AdapterError
                    with pytest.raises(expected) as exc:
                        await task
                    if dynamic:
                        assert exc.value.status_code == 409
                    else:
                        assert exc.value.kind == "timeout"
                elif outcome == "consent_off":
                    await _switches(admin, flag=True, consent=False)
                else:
                    await update_feature_flag(AI_FEATURES_FLAG, FeatureFlagUpdate(enabled=False), admin)
        finally:
            for _ in range(adapters.MAX_CONCURRENT_CALLS):
                slots.release()
        if outcome != "timeout":
            refused = AIConsentMissing if outcome == "consent_off" else AIFeaturesDisabled
            with pytest.raises(HTTPException if dynamic else refused) as exc:
                await task
            if dynamic:
                assert exc.value.status_code == 409
    assert calls == []
    assert not await _ai_rows(db)


async def test_ollama_rechecks_between_discovery_exchanges(db, client):  # noqa: F811
    card = {"baseUrl": BASE, "model": "fixture", "apiKey": "synthetic-key", "ollamaPolicy": {"preferences": ["loaded"]}}
    assert (await client.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200
    paths = []

    async def respond(req):
        paths.append(req.url.path)
        assert req.headers["authorization"] == "Bearer synthetic-key"
        async with session_for_tenant(bound_tenant_id(db)) as admin:
            assert [r.payload for r in await _ai_rows(admin)] == [{"feature": "ollama_model_discovery", "fields": []}]
            await _switches(admin, flag=True, consent=False)
        return httpx.Response(200, json={"models": [{"name": "loaded"}]})

    with pytest.raises(HTTPException) as exc:
        await resolve(db, Provider.openai_compatible, respond)
    assert exc.value.status_code == 409
    assert paths == ["/api/ps"]
    assert len(await _ai_rows(db)) == 1


@pytest.mark.parametrize("dynamic", [False, True], ids=["pinned", "ollama"])
async def test_discovery_checks_consent_after_retention(db, client, monkeypatch, dynamic):  # noqa: F811
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from app.core import ai
    from app.models.schema import ShareLog

    card = {"baseUrl": BASE, "model": "fixture", "apiKey": "synthetic-key"}
    if dynamic:
        card["ollamaPolicy"] = {"preferences": ["loaded"]}
    assert (await client.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200
    expired = {
        "occurred_at": datetime.now(UTC) - timedelta(days=91),
        "tier": "off",
        "endpoint": "fixture",
        "outcome": "sent",
        "payload": {},
    }
    locked, available = ShareLog(**expired), ShareLog(**expired)
    db.add_all([locked, available])
    await db.commit()
    locked_id, available_id = locked.id, available.id
    tenant = bound_tenant_id(db)
    prune = ai.prune_ai_share_log
    calls = []

    async with session_for_tenant(tenant) as holder, session_for_tenant(tenant) as admin:
        await holder.scalar(select(ShareLog.id).where(ShareLog.id == locked_id).with_for_update())

        async def withdraw_during_maintenance(maintenance):
            await prune(maintenance)
            await _switches(admin, flag=True, consent=False)

        with monkeypatch.context() as patch:
            patch.setattr(ai, "prune_ai_share_log", withdraw_during_maintenance)
            with pytest.raises(HTTPException if dynamic else AIConsentMissing) as exc:
                await resolve(db, Provider.openai_compatible, calls.append)
            if dynamic:
                assert exc.value.status_code == 409
        assert not calls and not await _ai_rows(admin)
        assert await admin.get(ShareLog, available_id) is None
        assert await admin.get(ShareLog, locked_id) is not None

    await _switches(db, flag=True, consent=True)
    transport_reply = {"models": []} if dynamic else {"data": []}
    if dynamic:
        card["ollamaPolicy"]["fallback"] = "fixture"
        assert (await client.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200

    def respond(request):
        return httpx.Response(200, json={"capabilities": ["completion"]} if request.method == "POST" else transport_reply)

    assert await resolve(db, Provider.openai_compatible, respond) is None
    assert await db.scalar(select(ShareLog.id).where(ShareLog.id == locked_id)) is None
    assert len(await _ai_rows(db)) == 1
