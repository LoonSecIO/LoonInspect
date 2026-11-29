"""Provider context provenance through an authenticated card save, real selection and the bounded adapter."""

import httpx
import pytest
import pytest_asyncio

from app.ai.providers import Provider
from app.api.ai import judged_endpoint, selected_window
from app.core.ai import AIConsentMissing
from app.core.ai_configs import get_config
from app.core.config import settings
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
    _, base, destination, host = await judged_endpoint(provider, None, config.base_url, carries_key=bool(key))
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
    )
    return await selected_window(session, config, selection, base, destination, host, transport)


@pytest.mark.parametrize("provider", [Provider.openai_compatible, Provider.anthropic])
async def test_pinned_input_window_and_exact_confirmation(db, client, provider):  # noqa: F811
    anthropic = provider is Provider.anthropic
    base = BASE.removesuffix("/v1") if anthropic else BASE
    card = {"baseUrl": base, "model": "fixture", "apiKey": "synthetic-key"}
    path = f"/api/system/ai/configs/{provider.value}"
    assert (await client.put(path, json=card)).status_code == 200
    metadata = {"id": "fixture", "max_tokens": 9999}
    calls = []

    def respond(req):
        assert req.method == "GET" and not req.content
        assert req.url.path == ("/v1/models/fixture" if anthropic else "/v1/models")
        calls.append(req.method)
        return httpx.Response(200, json=metadata if anthropic else {"data": [metadata]})

    assert await resolve(db, provider, respond) is None
    window = {"baseUrl": base, "model": "fixture", "tokens": 4096}
    assert (await client.put(path, json=card | {"verifiedWindow": window})).json()["verifiedWindow"] == window
    assert (await client.put(path, json=card)).json()["verifiedWindow"] == window
    assert await resolve(db, provider, respond) == 4096
    metadata["max_input_tokens" if anthropic else "max_model_len"] = 2048
    assert await resolve(db, provider, respond) == 2048
    metadata["id"] = "unselected"
    assert await resolve(db, provider, respond) == 4096
    for edit in ({"model": "another"}, {"baseUrl": base + "/other"}):
        assert (await client.put(path, json=card | edit | {"verifiedWindow": window})).status_code == 422
        assert (await client.put(path, json=card | edit)).json()["verifiedWindow"] is None
        assert (await client.put(path, json=card | {"verifiedWindow": window})).status_code == 200
    assert (await client.put(path, json=card | {"verifiedWindow": None})).json()["verifiedWindow"] is None
    assert len(calls) == 4
    assert [r.payload for r in await _ai_rows(db)] == [{"feature": "ai_model_listing", "fields": []}] * 4
    await _switches(db, flag=True, consent=False)
    with pytest.raises(AIConsentMissing):
        await resolve(db, provider, respond)
    assert len(calls) == 4


@pytest.mark.parametrize(("reported", "version", "expected"), [(2048, "27.3", 2048), (None, "27.3", 8192), (None, "26.4", 4096)])
async def test_apple_uses_the_selected_system_window_then_its_serving_mac(db, client, monkeypatch, reported, version, expected):  # noqa: F811
    card = {"baseUrl": BASE, "model": "system"}
    path = "/api/system/ai/configs/apple_fm"
    assert (await client.put(path, json=card)).status_code == 200
    assert (await client.put(path, json=card | {"verifiedWindow": card | {"tokens": 4096}})).status_code == 422
    monkeypatch.setattr(settings, "apple_fm_host_endpoint", BASE)
    monkeypatch.setattr(settings, "apple_fm_host_version", version)

    def respond(req):
        assert req.method == "GET" and req.url.path == "/v1/models" and not req.content
        models = [{"id": "pcc", "max_model_len": 9999}, {"id": "system", "max_model_len": reported}]
        return httpx.Response(200, json={"data": models})

    assert await resolve(db, Provider.apple_fm, respond) == expected
    assert (await _ai_rows(db))[0].payload == {"feature": "ai_model_listing", "fields": []}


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
    assert (await _ai_rows(db))[0].payload == {"feature": "ollama_model_discovery", "fields": []}
