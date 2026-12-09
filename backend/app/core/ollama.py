"""Resolve a concrete model after the endpoint and disclosure controls have run."""

from fastapi import HTTPException

from app.ai.adapters import LISTENER_UNVERIFIED, AdapterError, discover_ollama
from app.ai.providers import Provider
from app.core.ai import AIRefused, metadata_admission, require_ai


def validate_policy(provider, base, policy):
    if policy and (provider != Provider.openai_compatible or not base.rstrip("/").endswith("/v1")):
        raise HTTPException(422, "Loaded-model mode needs an Ollama OpenAI-compatible base URL ending in /v1.")


async def select_model(
    db,
    *,
    provider,
    pinned,
    policy,
    base,
    destination,
    host,
    key,
    transport=None,
    connect_ip=None,
    preview=False,
    gate_at_admission=False,
):
    if not policy:
        return {"model": pinned, "reason": "pinned", "installed": [], "loaded": [], "digest": None}
    validate_policy(provider, base, policy)
    admit = None
    try:
        if gate_at_admission:
            admit = metadata_admission(db, "ollama_model_discovery", destination)
        else:
            await require_ai(db, feature="ollama_model_discovery", destination=destination, carries_no_fleet_data=True)
        return await discover_ollama(
            base,
            policy,
            api_key=key,
            host=host,
            transport=transport,
            connect_ip=connect_ip,
            preview=preview,
            admit_metadata=admit,
        )
    except AIRefused as exc:
        raise HTTPException(409, str(exc)) from exc
    except AdapterError as exc:
        if exc.kind == "busy":
            # This account's other call, not a discovery failure: falling back would only
            # meet the same refusal, and "Discovery failed" would send someone to Ollama.
            raise HTTPException(429, exc.message) from exc
        if exc.kind == LISTENER_UNVERIFIED:
            # Nothing was asked: the Mac app found no program of this account at the port. A
            # fallback model is the same port, and the sentence already names what to start.
            raise HTTPException(409, exc.message) from exc
        fallback = policy.get("fallback")
        return {
            "model": fallback,
            "reason": "discovery_failed_fallback" if fallback else "discovery_failed",
            "loaded": [],
            "installed": [],
            "digest": None,
            "detail": exc.kind,
        }


def selected(selection):
    if selection["model"]:
        return selection["model"]
    why = "Discovery failed" if selection["reason"] == "discovery_failed" else "No compatible loaded model was found"
    raise HTTPException(409, why + ". Load a chat model on the configured Ollama endpoint or select a fallback in Settings → AI.")
