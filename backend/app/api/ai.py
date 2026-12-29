"""Settings > AI: the test box (#319) and the model listing (#322), the first callers
of the AI gate.

One prompt to an endpoint the admin names, the reply shown as it came back; and one
question to that endpoint, "what do you serve?", answered as a list. The order inside
both is the whole security story and is not to be reshuffled:

1. the URL is judged (``validate_inference_base_url`` and a resolution check —
   loopback and private hosts allowed, link-local and the rest refused);
2. the gate is asked (``require_ai``: the master flag, the AI-inference consent,
   and one share-log row naming the destination and what leaves — ``prompt_text`` for
   a send, nothing of the fleet for a listing — committed *before* the first byte);
3. the adapter dials through its one bounded door, and whatever it says is bounded
   in turn.

A key comes from the request or the matching saved card and goes only to that endpoint. It is never
logged, not audited, not echoed. Every model call in this product is made here in
Python, never by the browser (Kyle, 2026-09-05).

Since 2026-09-14 a card's Save also keeps what it holds (``/configs``, app.core.ai_configs):
the key encrypted at rest like a Jamf client secret, and write-only — a config comes back
saying whether a key is stored, never what it is. A Save is judged exactly as a test is
(step 1) and asks only the flag of the gate, because saving sends nothing anywhere; the
feature that later dials the saved URL judges it again and asks the whole gate.
"""

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from typing import NoReturn

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.adapters import MAX_MODEL_ID_CHARS, AdapterError, CompletionRequest, complete, list_models, pinned_window
from app.ai.host_detect import is_native_mac_app, read_host_detection
from app.ai.providers import (
    ANTHROPIC_MODELS,
    APPLE_FM_MODELS,
    BUILTIN_APPLE,
    DEFAULTS,
    IMPLEMENTED_REACH,
    WIRE_FOR,
    HostReach,
    Provider,
    ReachNotImplemented,
    Wire,
    apple_model_refused,
    default_base_url,
    effective_reach,
    hostname_for,
    presented_host,
)
from app.core import apple_requirements
from app.core.ai import AIConsentMissing, AIFeaturesDisabled, metadata_admission, require_ai
from app.core.ai_activity import activity_report, live_report
from app.core.ai_configs import (
    ConfigAlreadyExists,
    KeySavedForAnotherUrl,
    SavedConfig,
    delete_config,
    get_config,
    keep_window,
    keeps_key,
    list_configs,
    save_config,
    saved_config,
    saved_test_key,
)
from app.core.ai_usage import RETENTION_DAYS, accepted, recorder, usage_report
from app.core.audit import AuditAction, audit
from app.core.auth import Principal, current_principal, require
from app.core.database import get_db
from app.core.egress import (
    BlockedBaseUrl,
    destination_for_log,
    inference_blocked_reason,
    refuse_blocked_resolution,
    validate_inference_base_url,
)
from app.core.ollama import is_ollama, select_model, selected, validate_policy
from app.core.permissions import Permission
from app.schemas.ai import (
    API_KEY_MAX_LENGTH,
    AIConfigIn,
    AIConfigOut,
    AIConfigsOut,
    AIErrorOut,
    AIModelOut,
    AIModelsIn,
    AIModelsOut,
    AITestIn,
    AITestOut,
    AppleCheckOut,
    AppleRequirementsOut,
    HostDetectionOut,
    HostReachOut,
    OllamaPreviewIn,
    ProviderEntryOut,
    ProvidersOut,
)

router = APIRouter(prefix="/api/system/ai", tags=["ai"])

AI_TEST_BOX_FEATURE = "ai_test_box"
AI_MODEL_LISTING_FEATURE = "ai_model_listing"
# Saving a config is on-pod work: the gate is asked for the flag only, and logs nothing.
AI_CONFIG_FEATURE = "ai_config"
# The two reads Settings > AI opens with: on-pod work like a Save, gated the same way (#402).
AI_PROVIDER_TABLE_FEATURE = "ai_provider_table"
AI_HOST_DETECTION_FEATURE = "ai_host_detection"
# Reading the Apple card's three requirements: on-pod work too. Measuring the window is not, and
# asks the whole gate under its own name (app.core.apple_requirements.FEATURE).
AI_APPLE_REQUIREMENTS_FEATURE = "ai_apple_requirements"
DISCLOSED_FIELDS = ("prompt_text",)
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high")

# A test stands in for the endpoint by setting this; production leaves it None.
transport_override: httpx.AsyncBaseTransport | None = None

# The names on the Settings > AI cards. An operator reads these; the wire values
# (apple_fm, openai_compatible) are nobody's vocabulary (docs/diagnosability.md §3).
CARD_LABELS: dict[Provider, str] = {
    Provider.apple_fm: "Apple Foundation Models",
    Provider.openai_compatible: "OpenAI-compatible",
    Provider.anthropic: "Anthropic",
}

# What failed, why, and what to check (docs/diagnosability.md rule 3) — and never the key.
API_KEY_TOO_LONG = (
    f"The API key is longer than the {API_KEY_MAX_LENGTH} characters Settings › AI accepts. "
    "Check that only the key was pasted, with nothing before or after it."
)
# `fm serve` answers 400 to any `reasoning_effort` on its on-device model, "none" included
# (docs/ai-layer.md, measured 2026-09-05; again 2026-09-15 on macOS 27.0), so an Apple card
# carrying one fails every call made with it. Kyle's ruling: refused where it is set, a
# test or a Save, and never sent where a saved card is dialled (app.api.changes_prompt).
APPLE_FM_TAKES_NO_EFFORT = (
    "Apple's on-device model takes no reasoning effort — fm serve refuses it on the system model. "
    f"Save the {CARD_LABELS[Provider.apple_fm]} card again from Settings › AI; the page sends none."
)
# `fm serve` also serves `pcc`, Private Cloud Compute, on Apple's servers (#738). Kyle's ruling,
# 2026-10-04: refused where it is set, a test or a Save, and where a saved card naming it is
# dialled (``chosen_config``, the summary worker), before the share-log row; never sent as `system`.
APPLE_FM_SYSTEM_ONLY = (
    "The Apple card uses only Apple's on-device model, system. pcc is Private Cloud Compute, which runs on "
    f"Apple's servers, not on this Mac. An admin saves the {CARD_LABELS[Provider.apple_fm]} card again in "
    "Settings › AI with the model system."
)
APPLE_CARD_NOT_SAVED = (
    f"The {CARD_LABELS[Provider.apple_fm]} card is not saved in Settings › AI. Save it, then choose Check requirements."
)
# Shown after "LoonInspect could not measure the context window:" on the card.
APPLE_CARD_MOVED = "The card was saved with other settings while the measurement ran, so its result was not kept."


def _bounded_key(api_key: str | None) -> None:
    """The key's length, refused here rather than by the schema, for the sentence: it
    says what to check, where the schema's refusal would only count characters
    (``API_KEY_MAX_LENGTH``). First in every route that takes one, where the schema's
    check used to run."""
    if api_key is not None and len(api_key) > API_KEY_MAX_LENGTH:
        raise HTTPException(status_code=422, detail=API_KEY_TOO_LONG)


def _effort_accepted(provider: Provider, reasoning_effort: str | None) -> None:
    """Apple's card takes no reasoning effort (``APPLE_FM_TAKES_NO_EFFORT``). A rule
    about the body, like the key's bound, so it runs beside it: before the URL is judged
    or the gate is asked, and so before anything is dialled or disclosed."""
    if provider is Provider.apple_fm and reasoning_effort is not None:
        raise HTTPException(status_code=422, detail=APPLE_FM_TAKES_NO_EFFORT)


def _model_accepted(provider: Provider, model: str) -> None:
    """Apple's card takes Apple's on-device model only (``APPLE_FM_SYSTEM_ONLY``), refused
    beside the effort's rule and for the same reason: before anything is dialled or disclosed."""
    if apple_model_refused(provider, model):
        raise HTTPException(status_code=422, detail=APPLE_FM_SYSTEM_ONLY)


async def _flag_or_409(db: AsyncSession, feature: str) -> None:
    """The master flag alone, for on-pod work that sends nothing anywhere (#402).

    The flag switches the whole AI area, in both directions: with it off, Settings > AI is
    neither listed nor reachable, and the two reads that page opens with — and a Save —
    answer the gate's sentence. ``destination=None`` for every caller, so nothing leaves,
    nothing is logged, and ``AIConsentMissing``, the gate's other half, cannot be raised.
    """
    try:
        await require_ai(db, feature=feature)
    except AIFeaturesDisabled as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _reach_hostname(reach: HostReach) -> str | None:
    try:
        return hostname_for(reach)
    except (ReachNotImplemented, ValueError):
        return None


async def judged_endpoint(
    provider: Provider, host_reach: HostReach | None, base_url: str, *, carries_key: bool
) -> tuple[Wire, str, str, str | None]:
    """Step 1 of the module docstring, shared by every route that names an endpoint —
    the test box, the listing, a config's Save, and the Changes Prompt bar's call: the
    wire, the URL as it may be dialled, the origin the share log will record, and the
    `Host` the reach presents (``presented_host``). Raises the HTTP refusal itself.

    ``carries_key`` is whether a key will travel with the request, sent or stored: the
    required-key rule and the plain-http rule are both about that, never its value."""
    defaults = DEFAULTS[provider]
    if base_url == BUILTIN_APPLE:
        if provider is not Provider.apple_fm or not is_native_mac_app() or carries_key:
            raise HTTPException(422, "Built-in Apple Foundation Models needs the Mac app and no API key. Use fm serve in Docker.")
        return defaults.wire, BUILTIN_APPLE, BUILTIN_APPLE, None
    if defaults.key == "required" and not carries_key:
        raise HTTPException(status_code=422, detail=f"{provider.value} needs an API key")

    reach = effective_reach(provider, host_reach)
    if reach not in IMPLEMENTED_REACH:
        try:
            hostname_for(reach)
        except ReachNotImplemented as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        judged = validate_inference_base_url(base_url, carries_key=carries_key)
        await refuse_blocked_resolution(judged, reason_for=inference_blocked_reason)
    except BlockedBaseUrl as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return WIRE_FOR[provider], judged, destination_for_log(judged), presented_host(reach, judged)


async def selected_window(db, config, selection, base, destination, host, transport, *, background_check=None):
    """A window belongs to the exact endpoint and the concrete model this selection will call."""
    provider, model = Provider(config.provider), selected(selection)
    if apple_model_refused(provider, model):
        return None
    window = selection.get("contextTokens")
    if window is None and selection["reason"] == "pinned" and base != BUILTIN_APPLE:
        admit = metadata_admission(db, AI_MODEL_LISTING_FEATURE, destination)

        async def admit_window():
            if background_check is not None:
                await background_check()
            await admit()

        window = await pinned_window(
            WIRE_FOR[provider],
            base,
            model,
            ollama=is_ollama(config, base),
            key=config.api_key_encrypted,
            host=host,
            transport=transport,
            admit_metadata=admit_window,
            background=background_check is not None,
        )
    if window is not None:
        return window
    if provider is Provider.apple_fm:
        # `fm serve` lists no window, so the Apple card's is the one LoonInspect measured for it,
        # and only while all three requirements hold (#1185).
        card = apple_requirements.card_of(base, config.host_reach, model)
        return (await apple_requirements.judge(card, config.verified_window)).window_tokens
    return (matching_window(config, base, model, host) or {}).get("tokens")


def matching_window(config, base, model, host):
    if Provider(config.provider) is Provider.apple_fm:
        # The Apple card keeps a measurement there, which app.core.apple_requirements alone reads.
        return None
    confirmed = config.verified_window or {}
    bound_host = presented_host(effective_reach(config.provider, confirmed.get("host_reach")), base)
    identity = (confirmed.get("base_url"), confirmed.get("model"), bound_host)
    return confirmed if identity == (base, model, host) else None


@router.get(
    "/providers",
    response_model=ProvidersOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def list_providers(db: AsyncSession = Depends(get_db)) -> ProvidersOut:
    """What the cards fill in, served rather than duplicated in the SPA so there is
    one table (``app.ai.providers``). Behind the flag, like everything else in the area."""
    await _flag_or_409(db, AI_PROVIDER_TABLE_FEATURE)
    from app.agent.run import ask_fields

    native = is_native_mac_app()
    return ProvidersOut(
        ask_fields=ask_fields(),
        entries=[
            ProviderEntryOut(
                provider=d.provider,
                wire=d.wire,
                base_url=BUILTIN_APPLE
                if native and d.provider is Provider.apple_fm
                else d.base_url.format(host="127.0.0.1")
                if native
                else default_base_url(d.provider),
                model=d.model,
                key=d.key,
                reasoning_effort=d.reasoning_effort,
                uses_host_reach=d.uses_host_reach and not native,
                models=(
                    list(ANTHROPIC_MODELS)
                    if d.provider is Provider.anthropic
                    else list(APPLE_FM_MODELS)
                    if d.provider is Provider.apple_fm
                    else [d.model]
                ),
            )
            for d in DEFAULTS.values()
        ],
        reaches=[
            HostReachOut(reach=reach, hostname=_reach_hostname(reach), implemented=reach in IMPLEMENTED_REACH)
            for reach in HostReach
        ],
        reasoning_efforts=list(REASONING_EFFORTS),
    )


@router.get(
    "/host",
    response_model=HostDetectionOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def host(db: AsyncSession = Depends(get_db)) -> HostDetectionOut:
    """A hint with its evidence; a gate on one card, and on nothing here (#404, ``app.ai.host_detect``).
    Behind the flag all the same: with the area off, nothing reads this container's `/proc` or asks
    DNS about the Docker Desktop alias on a page nobody may open."""
    await _flag_or_409(db, AI_HOST_DETECTION_FEATURE)
    d = await read_host_detection()
    return HostDetectionOut(
        runtime=d.runtime,
        host_os=d.host_os,
        apple_silicon=d.apple_silicon,
        alias=d.alias,
        alias_resolves=d.alias_resolves,
        docker_desktop_on_macos=d.docker_desktop_on_macos,
        evidence=d.evidence,
    )


async def _test_key(db: AsyncSession, payload: AITestIn | AIModelsIn) -> str | None:
    """A draft may borrow a saved key only for the exact card the operator saw."""
    _bounded_key(payload.api_key)
    if payload.saved_key_updated_at is None:
        return payload.api_key
    if payload.api_key is not None or payload.provider is Provider.apple_fm:
        raise HTTPException(422, "Choose either a new API key or the saved key for this provider.")
    key = await saved_test_key(
        db,
        payload.provider,
        payload.base_url.strip().rstrip("/"),
        payload.host_reach,
        payload.saved_key_updated_at,
        discovery=isinstance(payload, (AITestIn, OllamaPreviewIn)) and payload.ollama_policy is not None,
    )
    if not key:
        raise HTTPException(
            409, "The saved key does not match this endpoint or the card changed. Reload Settings › AI or enter a new key."
        )
    return key


@router.post(
    "/models",
    response_model=AIModelsOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def list_endpoint_models(payload: AIModelsIn, db: AsyncSession = Depends(get_db)) -> AIModelsOut:
    """What the endpoint says it serves, to fill the model field's suggestions. A POST
    because the body carries the key; nothing is stored."""
    api_key = await _test_key(db, payload)
    wire, base_url, destination, host_header = await judged_endpoint(
        payload.provider, payload.host_reach, payload.base_url, carries_key=bool(api_key)
    )

    # The gate, declared honestly: nothing of the fleet leaves, and the row says so.
    try:
        await require_ai(db, feature=AI_MODEL_LISTING_FEATURE, destination=destination, carries_no_fleet_data=True)
    except (AIFeaturesDisabled, AIConsentMissing) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    started = time.monotonic()
    try:
        models = await list_models(wire, base_url, api_key, host_header=host_header, transport=transport_override)
        if (
            payload.saved_key_updated_at
            and api_key
            and any(api_key in item.id or api_key in (item.label or "") for item in models)
        ):
            raise AdapterError(
                "malformed", "The endpoint returned a credential in its model list. Check the service and rotate the key."
            )
    except AdapterError as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        audit(
            AuditAction.AI_MODELS_LISTED,
            target_type="ai_endpoint",
            target_id=destination,
            provider=payload.provider.value,
            outcome="error",
            error_kind=exc.kind,
            latency_ms=latency_ms,
        )
        return AIModelsOut(
            provider=payload.provider,
            wire=wire,
            destination=destination,
            models=[],
            latency_ms=latency_ms,
            error=AIErrorOut(kind=exc.kind, message=exc.message, status=exc.status),
        )

    latency_ms = int((time.monotonic() - started) * 1000)
    audit(
        AuditAction.AI_MODELS_LISTED,
        target_type="ai_endpoint",
        target_id=destination,
        provider=payload.provider.value,
        outcome="listed",
        count=len(models),
        latency_ms=latency_ms,
    )
    # The Apple card offers what it accepts: `fm serve` lists `pcc` too (``APPLE_FM_SYSTEM_ONLY``).
    offered = [m for m in models if not apple_model_refused(payload.provider, m.id)]
    return AIModelsOut(
        provider=payload.provider,
        wire=wire,
        destination=destination,
        models=[AIModelOut(id=m.id, label=m.label) for m in offered],
        latency_ms=latency_ms,
    )


@router.post(
    "/test",
    response_model=AITestOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def test_endpoint(payload: AITestIn, db: AsyncSession = Depends(get_db)) -> AITestOut:
    api_key = await _test_key(db, payload)
    _effort_accepted(payload.provider, payload.reasoning_effort)
    _model_accepted(payload.provider, payload.model)
    wire, base_url, destination, host_header = await judged_endpoint(
        payload.provider, payload.host_reach, payload.base_url, carries_key=bool(api_key)
    )
    if payload.provider is Provider.apple_fm:
        # Apple's three requirements, judged for the endpoint this test names against the measurement
        # the saved card holds: refused before the gate writes a row, and nothing is sent (#1185).
        stored = await saved_config(db, Provider.apple_fm)
        await apple_requirements.refuse_unless_met(
            apple_requirements.card_of(base_url, payload.host_reach, payload.model), stored.verified_window if stored else None
        )

    selection = await select_model(
        db,
        provider=payload.provider,
        pinned=payload.model,
        policy=payload.ollama_policy.model_dump() if payload.ollama_policy else None,
        base=base_url,
        destination=destination,
        host=host_header,
        key=api_key,
        transport=transport_override,
    )
    if payload.saved_key_updated_at and payload.ollama_policy and api_key and api_key in str(selection):
        raise HTTPException(502, "The endpoint returned a credential during discovery. Check the service and rotate the key.")
    model = selected(selection)
    if payload.ollama_policy and payload.expected_model and payload.expected_model != model:
        raise HTTPException(409, "The loaded model changed. Preview the selection again before sending the test.")

    # The gate, before anything is dialled. Refusals are the operator's switches, so
    # they answer 409 with the gate's own sentence rather than a generic error.
    try:
        await require_ai(db, feature=AI_TEST_BOX_FEATURE, destination=destination, fields=DISCLOSED_FIELDS, model=model)
    except (AIFeaturesDisabled, AIConsentMissing) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    request = CompletionRequest(
        record_usage=recorder(
            db,
            AI_TEST_BOX_FEATURE,
            payload.provider.value,
            model,
            config=payload,
            fallback="fallback" in selection.get("reason", ""),
        ),
        serial=payload.provider is Provider.apple_fm,
        base_url=base_url,
        model=model,
        prompt=payload.prompt,
        api_key=api_key,
        guard_key_echo=payload.saved_key_updated_at is not None,
        reasoning_effort=payload.reasoning_effort,
        max_tokens=payload.max_tokens,
        host_header=host_header,
    )
    started = time.monotonic()
    try:
        result = await complete(wire, request, transport=transport_override)
    except AdapterError as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        audit(
            AuditAction.AI_TEST_SENT,
            target_type="ai_endpoint",
            target_id=destination,
            provider=payload.provider.value,
            outcome="error",
            error_kind=exc.kind,
            latency_ms=latency_ms,
        )
        return AITestOut(
            provider=payload.provider,
            wire=wire,
            destination=destination,
            model=None,
            outcome="error",
            content="",
            reasoning=None,
            finish_reason=None,
            completion_tokens=None,
            latency_ms=latency_ms,
            error=AIErrorOut(kind=exc.kind, message=exc.message, status=exc.status),
        )

    latency_ms = int((time.monotonic() - started) * 1000)
    await accepted(result, "completed" if result.outcome == "answered" else "unusable")
    audit(
        AuditAction.AI_TEST_SENT,
        target_type="ai_endpoint",
        target_id=destination,
        provider=payload.provider.value,
        outcome=result.outcome,
        latency_ms=latency_ms,
    )
    return AITestOut(
        provider=payload.provider,
        wire=wire,
        destination=destination,
        # Bounded: the endpoint chose this string.
        model=(result.model or payload.model)[:MAX_MODEL_ID_CHARS],
        outcome=result.outcome,
        content=result.content,
        reasoning=result.reasoning,
        finish_reason=result.finish_reason,
        completion_tokens=result.completion_tokens,
        latency_ms=latency_ms,
    )


# --- saved configs (2026-09-14) ----------------------------------------------------------


def config_out(config: SavedConfig) -> AIConfigOut:
    host = presented_host(effective_reach(config.provider, config.host_reach), config.base_url)
    return AIConfigOut(
        provider=config.provider,
        service_id=str(config.service_id) if config.service_id else None,
        service_label=config.service_label,
        service_kind=config.service_kind,
        host_reach=config.host_reach,
        base_url=config.base_url,
        model=config.model,
        reasoning_effort=config.reasoning_effort,
        has_key=config.has_key,
        allow_ask=config.allow_ask,
        updated_at=config.updated_at,
        updated_by=config.updated_by,
        verified_window=matching_window(config, config.base_url, config.model, host),
        ollama_policy=config.ollama_policy,
    )


def _refuse_key_move(provider: Provider, destination: str) -> NoReturn:
    """The refusal of a Save that would send the stored key to a URL it was not saved
    against, whether the route's read or the write itself found the move."""
    audit(
        AuditAction.AI_CONFIG_SAVED,
        outcome="refused",
        target_type="ai_provider_config",
        target_id=provider.value,
        provider=provider.value,
        destination=destination,
        reason="base_url_moved_without_key",
    )
    raise HTTPException(
        status_code=422,
        detail=(
            "Changing this provider's base URL requires re-entering its API key, or removing the "
            "stored one. A stored key is only ever sent to the URL it was saved against."
        ),
    )


@router.get(
    "/configs",
    response_model=AIConfigsOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def list_saved_configs(db: AsyncSession = Depends(get_db)) -> AIConfigsOut:
    """What each card last saved, in card order. ``hasKey`` in place of the key."""
    return AIConfigsOut(configs=[config_out(c) for c in await list_configs(db)])


def _stale_config(current: SavedConfig | None) -> NoReturn:
    raise HTTPException(
        status_code=409,
        detail={
            "code": "card_changed",
            "message": "The saved AI card changed. Read it again before saving or removing it.",
            "updatedAt": current.updated_at.isoformat() if current and current.updated_at else None,
            "updatedBy": current.updated_by if current else None,
        },
    )


async def _lock_revision(db: AsyncSession, provider: Provider, expected: datetime) -> bool:
    """Lock the expected row or refuse a newer one. Absence is a conflict only for Save."""
    # Lock only after endpoint checks. Removal or replacement cannot pass the check then race the write.
    current = await saved_config(db, provider, lock=True)
    if current is None:
        return False
    if current.updated_at != expected:
        _stale_config(current)
    return True


@router.put(
    "/configs/{provider}",
    response_model=AIConfigOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def save_provider_config(
    provider: Provider,
    payload: AIConfigIn,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AIConfigOut:
    """Keep what the card holds, judged as a test is. Refused while the flag is off: a
    saved endpoint is standing permission for a feature to dial it, and the flag is what
    says the AI area is on at all. ``apiKey`` omitted keeps the stored key, so the key
    rules are judged against the key the row will hold, not only the one sent."""
    _bounded_key(payload.api_key)
    _effort_accepted(provider, payload.reasoning_effort)
    _model_accepted(provider, payload.model)
    await _flag_or_409(db, AI_CONFIG_FEATURE)

    stored = await saved_config(db, provider)
    guarded = "expected_updated_at" in payload.model_fields_set
    expected = payload.expected_updated_at
    if guarded and (stored.updated_at if stored else None) != expected:
        _stale_config(stored)
    has_key = keeps_key(stored is not None and stored.has_key, payload.api_key, payload.clear_key)
    _, base_url, destination, _ = await judged_endpoint(provider, payload.host_reach, payload.base_url, carries_key=has_key)
    # A stored key is only ever sent to the URL it was saved against, as for an MDM
    # connection (#132): omitting apiKey keeps it, so a move has to send it again. Judged
    # here on the read, and again by the write on the row as it then is (`save_config`):
    # another Save can store a key for another URL while this one waits on the URL check.
    if has_key and not payload.api_key and base_url != stored.base_url:
        _refuse_key_move(provider, destination)

    if payload.allow_ask and (
        provider is not Provider.openai_compatible
        or not base_url.startswith("https://")
        or not has_key
        or payload.ollama_policy is not None
        or not payload.model.strip()
        or payload.model in APPLE_FM_MODELS
    ):
        raise HTTPException(
            422, "To allow Ask on a router, choose OpenAI-compatible, HTTPS, a pinned tool-calling model and an API key."
        )
    validate_policy(provider, base_url, payload.ollama_policy)
    window = payload.verified_window
    if window and (
        provider is Provider.apple_fm
        or window.base_url.strip().rstrip("/") != base_url
        or window.model != payload.model
        or effective_reach(provider, window.host_reach) != effective_reach(provider, payload.host_reach)
    ):
        raise HTTPException(422, "Confirm the context limit for the non-Apple endpoint, host reach and model on this card.")
    if expected is not None and not await _lock_revision(db, provider, expected):
        _stale_config(None)
    try:
        config = await save_config(
            db,
            provider,
            host_reach=payload.host_reach.value if payload.host_reach else None,
            base_url=base_url,
            model=payload.model,
            reasoning_effort=payload.reasoning_effort,
            api_key=payload.api_key,
            clear_key=payload.clear_key,
            allow_ask=payload.allow_ask,
            verified_window={**window.model_dump(), "base_url": base_url} if window else None,
            # The Apple card's window is a measurement, never the client's to set or to clear: a Save
            # that keeps the endpoint keeps it, and one that moves the endpoint drops it (`save_config`).
            update_window=provider is not Provider.apple_fm and "verified_window" in payload.model_fields_set,
            updated_by=principal.account.email,
            ollama_policy=payload.ollama_policy.model_dump() if payload.ollama_policy else None,
            service_label=payload.service_label,
            service_kind=payload.service_kind,
            create_only=guarded and expected is None,
        )
    except ConfigAlreadyExists:
        _stale_config(await saved_config(db, provider))
    except KeySavedForAnotherUrl:
        _refuse_key_move(provider, destination)
    audit(
        AuditAction.AI_CONFIG_SAVED,
        target_type="ai_provider_config",
        target_id=provider.value,
        provider=provider.value,
        destination=destination,
        model=config.model,
        has_key=config.has_key,
        **({"allow_ask": True} if config.allow_ask else {}),
    )
    return config_out(config)


@router.delete(
    "/configs/{provider}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def delete_provider_config(
    provider: Provider,
    db: AsyncSession = Depends(get_db),
    expected_updated_at: AwareDatetime | None = Header(default=None, alias="X-Expected-Updated-At"),
) -> None:
    """Forget what the card saved, key included. Not flag-gated: turning the AI area off
    must not strand a stored key where nobody can remove it."""
    # Never issue a DELETE after an absent locked read: it could remove a newly created card.
    can_delete = expected_updated_at is None or await _lock_revision(db, provider, expected_updated_at)
    if not can_delete or not await delete_config(db, provider):
        raise HTTPException(status_code=404, detail=f"No saved config for {provider.value}.")
    audit(AuditAction.AI_CONFIG_REMOVED, target_type="ai_provider_config", target_id=provider.value, provider=provider.value)


# --- Apple's three requirements (#1185) ---------------------------------------------------


def _requirements_out(saved: bool, requirements, measurement_error: str | None = None) -> AppleRequirementsOut:
    return AppleRequirementsOut(
        saved=saved,
        met=requirements.met,
        native=requirements.native,
        checks=[
            AppleCheckOut(
                name=check.name,
                state=check.state,
                code=check.code,
                value=check.value,
                source=check.source,
                measured_at=check.measured_at,
            )
            for check in requirements.checks
        ],
        measurement_error=measurement_error,
    )


@router.get(
    "/apple/requirements",
    response_model=AppleRequirementsOut,
    dependencies=[Depends(require(Permission.SYSTEM_READ))],
)
async def read_apple_requirements(db: AsyncSession = Depends(get_db)) -> AppleRequirementsOut:
    """The three checks as the saved Apple card stands, or as the card's defaults stand when none
    is saved. Reads this Mac or the operator's statements and the stored measurement; sends nothing."""
    await _flag_or_409(db, AI_APPLE_REQUIREMENTS_FEATURE)
    return await _apple_reading(db)


async def _apple_reading(db: AsyncSession, measurement_error: str | None = None) -> AppleRequirementsOut:
    """The Apple card as it is saved now, judged. Both routes answer with this, so what Check
    requirements returns is what the next read returns, plus why a measurement did not finish."""
    stored = await saved_config(db, Provider.apple_fm)
    if stored is not None:
        card = apple_requirements.card_of(stored.base_url, stored.host_reach, stored.model)
    else:
        defaults = DEFAULTS[Provider.apple_fm]
        base = BUILTIN_APPLE if is_native_mac_app() else default_base_url(Provider.apple_fm)
        card = apple_requirements.card_of(base, None, defaults.model)
    requirements = await apple_requirements.judge(card, stored.verified_window if stored else None)
    return _requirements_out(stored is not None, requirements, measurement_error)


@router.post(
    "/apple/requirements/check",
    response_model=AppleRequirementsOut,
    dependencies=[Depends(require(Permission.SYSTEM_WRITE))],
)
async def check_apple_requirements(db: AsyncSession = Depends(get_db)) -> AppleRequirementsOut:
    """Check requirements: read the version and chip again, measure the window through `fm serve`
    with made-up words, and keep the result on the saved card. The order is the test box's: the
    URL is judged, the gate is asked (inside ``measure``), then the adapter dials. The window is
    measured only for a Mac whose version and chip both pass: one already known to fail, or one
    whose version or chip is unknown, is sent nothing, and the answer says which line to fix."""
    await _flag_or_409(db, AI_APPLE_REQUIREMENTS_FEATURE)
    config = await get_config(db, Provider.apple_fm)
    if config is None:
        raise HTTPException(status_code=409, detail=APPLE_CARD_NOT_SAVED)
    _model_accepted(Provider.apple_fm, config.model)
    wire, base_url, destination, host_header = await judged_endpoint(
        Provider.apple_fm,
        HostReach(config.host_reach) if config.host_reach else None,
        config.base_url,
        carries_key=bool(config.api_key_encrypted),
    )
    card = apple_requirements.card_of(base_url, config.host_reach, config.model)
    _, macos, chip = await apple_requirements.host_facts(card)
    measurement_error = None
    if apple_requirements.may_measure(macos, chip):
        try:
            measurement = await apple_requirements.measure(
                db,
                card,
                config,
                wire=wire,
                destination=destination,
                host=host_header,
                key=config.api_key_encrypted,
                transport=transport_override,
            )
        except (AIFeaturesDisabled, AIConsentMissing) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        outcome, measurement_error = measurement.outcome, measurement.reason
        record = apple_requirements.to_store(card, macos, chip, measurement)
        if record is not None and not await keep_window(
            db, Provider.apple_fm, base_url=card.base_url, model=card.model, host_reach=card.host_reach, window=record
        ):
            # A Save moved the card while its window was being measured. Nothing was kept, and the
            # answer and the audit record both say so, where the verdict would be read as stored.
            outcome, measurement_error = "not_kept", APPLE_CARD_MOVED
        audit(
            AuditAction.AI_APPLE_REQUIREMENTS_CHECKED,
            target_type="ai_endpoint",
            target_id=destination,
            provider=Provider.apple_fm.value,
            outcome=outcome,
        )
    return await _apple_reading(db, measurement_error)


@router.get("/usage", dependencies=[Depends(require(Permission.SYSTEM_READ))])
async def historical_usage(start: date | None = None, end: date | None = None, db: AsyncSession = Depends(get_db)):
    await _flag_or_409(db, "ai_usage")
    today = datetime.now(UTC).date()
    end = end or today
    start = start or end - timedelta(days=29)
    if end < start or end > today or (end - start).days >= RETENTION_DAYS:
        raise HTTPException(422, "Choose a UTC date range of 1–90 days ending today or earlier.")
    return await usage_report(db, start, end)


@router.get("/activity", dependencies=[Depends(require(Permission.SYSTEM_READ))])
async def ai_activity(
    start: date | None = None,
    end: date | None = None,
    service: str | None = Query(None, max_length=64),
    provider: str | None = Query(None, max_length=32),
    purpose: str | None = Query(None, max_length=64),
    model: str | None = Query(None, max_length=200),
    outcome: str | None = Query(None, max_length=64),
    db: AsyncSession = Depends(get_db),
):
    """Read metadata-only activity, including retained history while AI is disabled."""
    today = datetime.now(UTC).date()
    end = end or today
    start = start or end - timedelta(days=29)
    if end < start or end > today or (end - start).days >= RETENTION_DAYS:
        raise HTTPException(422, "Choose a UTC date range of 1–90 days ending today or earlier.")
    return await activity_report(
        db, start, end, service=service, provider=provider, purpose=purpose, model=model, outcome=outcome
    )


@router.get("/activity/live", dependencies=[Depends(require(Permission.SYSTEM_READ))])
async def ai_activity_live(db: AsyncSession = Depends(get_db)):
    """Current measured workload, independent of historical filters and provider configuration writes."""
    return await live_report(db)


@router.post("/ollama/preview", dependencies=[Depends(require(Permission.SYSTEM_WRITE))])
async def preview_ollama(payload: OllamaPreviewIn, db: AsyncSession = Depends(get_db)):
    await _flag_or_409(db, "ollama_model_selection")
    api_key = await _test_key(db, payload)
    _, base, destination, host = await judged_endpoint(
        payload.provider, payload.host_reach, payload.base_url, carries_key=bool(api_key)
    )
    selection = await select_model(
        db,
        provider=payload.provider,
        pinned=payload.model,
        policy=payload.ollama_policy.model_dump() if payload.ollama_policy else None,
        base=base,
        destination=destination,
        host=host,
        key=api_key,
        transport=transport_override,
        preview=True,
    )
    if payload.saved_key_updated_at and payload.ollama_policy and api_key and api_key in str(selection):
        raise HTTPException(502, "The endpoint returned a credential during discovery. Check the service and rotate the key.")
    return selection
