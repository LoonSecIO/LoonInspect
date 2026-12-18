import json

import httpx
import pytest
from fastapi import HTTPException

from app.ai.adapters import MAX_MODEL_ID_CHARS, discover_ollama
from app.ai.providers import Provider
from app.core.ollama import select_model, validate_policy


@pytest.mark.parametrize(
    "loaded,preferences,fallback,model,reason",
    [
        (["embed", "gemma"], ["embed"], None, "gemma", "loaded"),
        (["gemma", "qwen"], ["qwen", "gemma"], None, "qwen", "loaded"),
        (["embed"], [], None, None, "no_compatible_loaded"),
        ([], [], None, None, "no_compatible_loaded"),
        ([], [], "qwen", "qwen", "fallback"),
    ],
)
async def test_selection_and_capability(loaded, preferences, fallback, model, reason, monkeypatch):
    async def gate(*args, **kwargs):
        assert kwargs["carries_no_fleet_data"]

    monkeypatch.setattr("app.core.ollama.require_ai", gate)

    def handler(req):
        assert req.url.host == "127.0.0.1" and req.headers["host"] == "configured.local:11434"
        if req.url.path in ["/proxy/api/ps", "/proxy/api/tags"]:
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": n, "digest": "digest-" + n}
                        for n in (loaded if req.url.path.endswith("ps") else ["embed", "gemma", "qwen"])
                    ]
                },
            )
        assert req.url.path == "/proxy/api/show"
        name = json.loads(req.content)["model"]
        return httpx.Response(200, json={"capabilities": ["embedding" if name == "embed" else "completion"]})

    selection = await select_model(
        None,
        provider=Provider.openai_compatible,
        pinned="qwen",
        policy={"preferences": preferences, "fallback": fallback},
        base="http://configured.local:11434/proxy/v1",
        destination="http://configured.local:11434",
        host=None,
        key=None,
        connect_ip="127.0.0.1",
        transport=httpx.MockTransport(handler),
        preview=True,
    )
    assert (selection["model"], selection["reason"]) == (model, reason)
    assert selection["installed"] == ["embed", "gemma", "qwen"] and selection["loaded"] == sorted(loaded)


@pytest.mark.parametrize("valid", [None, "team/model:tag", "x" * MAX_MODEL_ID_CHARS])
async def test_discovery_skips_non_plain_names_without_asking_for_a_rewritten_model(valid, caplog):
    rejected = ["bad\nmodel", "hidden\u200b", "[INST]", "  ", "x" * (MAX_MODEL_ID_CHARS + 1)]
    accepted = [valid] if valid else []
    asked = []

    def handler(request):
        if request.url.path in {"/api/ps", "/api/tags"}:
            return httpx.Response(200, json={"models": [{"name": name} for name in rejected + accepted]})
        assert request.url.path == "/api/show"
        asked.append(json.loads(request.content)["model"])
        return httpx.Response(200, json={"capabilities": ["completion"]})

    result = await discover_ollama(
        "http://localhost/v1",
        {"preferences": rejected, "fallback": rejected[0]},
        preview=True,
        transport=httpx.MockTransport(handler),
    )
    assert result["installed"] == result["loaded"] == asked == accepted
    skipped = [line for line in caplog.messages if "Ollama discovery skipped" in line]
    assert len(skipped) == 2
    for path, line in zip(("/api/ps", "/api/tags"), skipped, strict=True):
        assert f"skipped {len(rejected)} entries with invalid model IDs from {path}" in line
        assert "Settings > AI" in line and all(name not in line for name in rejected)
    assert result["model"] == valid
    assert result["reason"] == ("loaded" if valid else "no_compatible_loaded")


async def test_unreachable_endpoint_and_pinned_default(monkeypatch):
    async def gate(*args, **kwargs):
        pass

    monkeypatch.setattr("app.core.ollama.require_ai", gate)
    calls = []

    def fail(request):
        calls.append(request.url.path)
        raise httpx.ConnectError("offline")

    args = {
        "provider": Provider.openai_compatible,
        "pinned": "qwen",
        "base": "http://localhost/v1",
        "destination": "localhost",
        "host": None,
        "key": None,
        "transport": httpx.MockTransport(fail),
    }
    assert (await select_model(None, policy=None, **args))["model"] == "qwen"
    assert not calls
    for fallback, expected in ((None, None), ("qwen", "qwen"), ("qwen\nother", None)):
        result = await select_model(None, policy={"preferences": [], "fallback": fallback}, **args)
        assert result["model"] == expected and result["reason"].startswith("discovery_failed")
    with pytest.raises(HTTPException):
        validate_policy(Provider.apple_fm, args["base"], {"preferences": []})
