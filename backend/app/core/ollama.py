"""Resolve a concrete model after the endpoint and disclosure controls have run, and hold
Ollama's memory to a limit during background work."""

import asyncio
import logging
import time

import httpx
from fastapi import HTTPException

from app.ai.adapters import LISTENER_UNVERIFIED, AdapterError, discover_ollama, ollama_growth, unload_ollama
from app.ai.providers import HostReach, Provider, hostname_for
from app.core.ai import AIRefused, metadata_admission, require_ai
from app.core.ai_model_names import valid_ollama_name
from app.core.config import settings as deployment
from app.core.outbound_errors import is_connection_refused

logger = logging.getLogger(__name__)

# The share-log name of the memory check: a control-plane exchange that carries no fleet data.
MEMORY_LIMIT_FEATURE = "ollama_memory_limit"
# Background calls between two looks at Ollama's memory. Each look is a share-log row and a
# request, so it is not every call; the limit may be overshot by what this many prompts add.
MEMORY_CHECK_EVERY = 5
# Ollama unloads a model once no request is running on it, so background work stops sending
# while one unloads. The wait covers a call already in flight at its 60-second limit.
UNLOAD_WAIT_SECONDS = 75
UNLOAD_POLL_SECONDS = 1
_MAX_TRACKED = 64
_background_calls: dict[tuple[str, str], int] = {}
# What the last check that did not hold the limit said, per endpoint, so a standing state is one log line.
_unheld: dict[str, str] = {}
# Set for as long as a model is being unloaded; ``unload_finished`` waits on it.
_unloading: asyncio.Event | None = None


def validate_policy(provider, base, policy):
    if policy and (provider != Provider.openai_compatible or not base.rstrip("/").endswith("/v1")):
        raise HTTPException(422, "Loaded-model mode needs an Ollama OpenAI-compatible base URL ending in /v1.")


def is_ollama(config, base) -> bool:
    """Whether this saved card talks to Ollama: said so on the card, set to prefer a loaded
    model, or left on the standard local address by a save older than the service type."""
    if Provider(config.provider) is not Provider.openai_compatible:
        return False
    if config.service_kind == "ollama" or config.ollama_policy:
        return True
    url = httpx.URL(base)
    return (
        config.service_kind in (None, "auto")
        and url.host in {"127.0.0.1", "localhost", "::1", hostname_for(HostReach.docker_desktop)}
        and url.port == 11434
        and url.path == "/v1"
    )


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
    before_send=None,
    background=None,
    report_refusal=False,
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
            before_send=before_send,
            background=background,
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
        if not valid_ollama_name(fallback):
            fallback = None
        return {
            "model": fallback,
            "reason": "discovery_failed_fallback" if fallback else "discovery_failed",
            **({"connection_refused": True} if report_refusal and is_connection_refused(exc.__cause__) else {}),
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


def sibling_key(config):
    """The key Ollama's own routes may see. A pinned card's key belongs to its /v1 path;
    only loaded-model mode already sends it there (pinned_window makes the same distinction)."""
    return config.api_key_encrypted if config.ollama_policy else None


async def unload_finished() -> None:
    """Wait out an unload in progress, before starting background work that would call the model.

    An unload request alone does nothing under load: two drains sending back to back never
    leave the model idle (measured 2026-12-03: three requests accepted, none took, 18.7 GiB
    grew to 26.3 GiB)."""
    while (unloading := _unloading) is not None:
        await unloading.wait()


async def _unload(base, model, name, limit, wire) -> bool:
    """Whether ``model`` came back under ``limit``: gone, or loaded afresh by a request that
    was already on its way. Background work is held off until this returns."""
    global _unloading
    _unloading = done = asyncio.Event()
    try:
        await unload_ollama(base, name, **wire)
        deadline = time.monotonic() + UNLOAD_WAIT_SECONDS
        while True:
            # Not ``answered``: a model seen part-way through loading is not a size to measure from.
            left = await ollama_growth(base, model, **wire)
            if not left or left[1] <= limit:
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(UNLOAD_POLL_SECONDS)
    finally:
        _unloading = None
        done.set()


def _say_once(base, state, message, *args) -> None:
    if _unheld.get(base) != state:
        if len(_unheld) >= _MAX_TRACKED:
            _unheld.clear()
        _unheld[base] = state
        logger.warning(message, *args)


async def hold_memory_limit(db, *, base, destination, host, model, api_key=None, transport=None, connect_ip=None) -> None:
    """After a background call an Ollama card answered: every few calls, unload the model if
    it has outgrown ``OLLAMA_MEMORY_GROWTH_LIMIT_GIB``. Never raises for the endpoint's sake;
    a limit that could not be held is said once in the container log and the work goes on."""
    limit_gib = deployment.ollama_memory_growth_limit_gib
    if not limit_gib or _unloading is not None:
        return
    key = (base, model)
    if key not in _background_calls and len(_background_calls) >= _MAX_TRACKED:
        _background_calls.clear()
    _background_calls[key] = calls = _background_calls.get(key, 0) + 1
    if calls % MEMORY_CHECK_EVERY:
        return
    limit = int(limit_gib * 2**30)
    wire = {
        "api_key": api_key,
        "host": host,
        "transport": transport,
        "admit_metadata": metadata_admission(db, MEMORY_LIMIT_FEATURE, destination),
    }
    if connect_ip is not None:
        wire["connect_ip"] = connect_ip
    try:
        growth = await ollama_growth(base, model, answered=True, **wire)
        if not growth or growth[1] <= limit:
            _unheld.pop(base, None)
            return
        name, grown, started = growth
        start = time.monotonic()
        unloaded = await _unload(base, model, name, limit, wire)
    except AIRefused:
        # The switches changed after the call this follows; the next call is refused by name.
        return
    except AdapterError as exc:
        _say_once(
            base,
            f"{exc.kind}:{exc.status}",
            "Ollama memory limit not checked: %s Inventory summaries continue without the limit. "
            "Check that %s answers /api/ps, /api/tags and /api/generate beside /v1 (a reverse proxy "
            "may route only /v1), or set OLLAMA_MEMORY_GROWTH_LIMIT_GIB=0 to stop the check.",
            exc.message,
            destination,
        )
        return
    if not unloaded:
        _say_once(
            base,
            "busy",
            "Ollama model %s did not unload: it is %.1f GiB past its starting size of %.1f GiB, over the %g GiB limit "
            "(OLLAMA_MEMORY_GROWTH_LIMIT_GIB), and stayed loaded for the %d s inventory summaries paused for it. "
            "Ollama unloads a model only while no request is running on it, so something else is using this model. "
            "Inventory summaries continue and pause again at the next check. Run `ollama ps` on the Ollama host, "
            "and look for another app sending requests to %s; raise the limit or set it to 0 if that use is expected.",
            model,
            grown / 2**30,
            started / 2**30,
            limit_gib,
            UNLOAD_WAIT_SECONDS,
            destination,
        )
        return
    _unheld.pop(base, None)
    logger.info(
        "Ollama model %s unloaded by LoonInspect: it had grown %.1f GiB past its starting size of %.1f GiB, over "
        "the %g GiB limit (OLLAMA_MEMORY_GROWTH_LIMIT_GIB). Inventory summaries paused %.0f s for it, and it loads "
        "again on the next request. Raise the limit if the Ollama host has memory to spare, or set it to 0 to never unload.",
        model,
        grown / 2**30,
        started / 2**30,
        limit_gib,
        time.monotonic() - start,
    )
