"""Tenant settings and reader-visible availability for Explain."""

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Annotated, Literal, get_args

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.adapters import LISTENER_UNVERIFIED, AdapterError, thinking_tokens
from app.ai.changes_prompt import CALL_TIMEOUT_SECONDS
from app.ai.explain_evidence import KINDS, EvidenceKind, Source, build_evidence, disclosure_by_source
from app.ai.providers import Provider
from app.api.ai import judged_endpoint, selected_window
from app.api.changes_prompt import chosen_config
from app.core.ai import AIConsentMissing, AIFeaturesDisabled, AIRefused, ai_features_enabled
from app.core.ai_configs import saved_config
from app.core.apple_requirements import AppleRequirementsUnmet
from app.core.audit import AuditAction, audit
from app.core.auth import authenticate, require
from app.core.crypto import StoredValueUnreadable
from app.core.database import begin_snapshot, bound_tenant_id, get_db, session_for_tenant
from app.core.device_scope_queries import REGEX_TIMEOUT
from app.core.explain_attribute import FIELDS_BY_SOURCE as ATTRIBUTE_FIELDS
from app.core.explain_attribute import attribute_facts
from app.core.explain_change import FIELDS_BY_SOURCE, change_facts
from app.core.explain_completion import PendingExplainReply, complete_explain
from app.core.explain_group import FIELDS_BY_SOURCE as GROUP_FIELDS
from app.core.explain_group import group_facts
from app.core.ollama import select_model, selected
from app.core.permissions import Permission
from app.core.tenancy import set_tenant_id
from app.models.schema import DataSharingSettings, ExplainSettings
from app.schemas.explain import AttributeRequest, ChangeRequest, ExplainAnswer, GroupRequest, ReaderFact

RESERVE_TOKENS = 512
transport_override = None
LOCAL_READ_SECONDS = 5
read_devices = require(Permission.DEVICE_READ)

router = APIRouter(prefix="/api/explain", tags=["explain"])


class ExplainOptions(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    enabled: bool = False
    provider: Provider | None = None
    sources: list[Source] = Field(default_factory=lambda: ["inventory", "change_log", "definitions"])


class ExplainStatus(BaseModel):
    available: bool
    reason: Literal["flag_off", "consent_off", "setting_off", "no_provider"] | None
    provider: Provider | None


async def options(db: AsyncSession = Depends(get_db), *, lock=False) -> ExplainOptions:
    query = select(ExplainSettings).execution_options(populate_existing=True)
    row = await db.scalar(query.with_for_update(read=True) if lock else query)
    return ExplainOptions.model_validate(row) if row else ExplainOptions()


class ExplainSettingsView(ExplainOptions):
    disclosure: dict[Source, list[str]]


@router.get("/settings", dependencies=[Depends(require(Permission.SYSTEM_READ))])
async def read_settings(db: AsyncSession = Depends(get_db)) -> ExplainSettingsView:
    selected = await options(db)
    return ExplainSettingsView(**selected.model_dump(), disclosure=disclosure_by_source())


@router.put("/settings", dependencies=[Depends(require(Permission.SYSTEM_WRITE))])
async def save(payload: ExplainOptions, db: AsyncSession = Depends(get_db)) -> ExplainOptions:
    if payload.provider and not await saved_config(db, payload.provider):
        raise HTTPException(409, detail="no_provider")
    values = payload.model_dump(mode="json")
    write = insert(ExplainSettings).values(**values)
    await db.execute(write.on_conflict_do_update(index_elements=[ExplainSettings.tenant_id], set_=values))
    await db.commit()
    audit(AuditAction.AI_CONFIG_SAVED, target_type="explain_settings", enabled=payload.enabled, provider=payload.provider)
    return payload


@router.get("/status", dependencies=[Depends(require(Permission.DEVICE_READ))])
async def status(db: AsyncSession = Depends(get_db)) -> ExplainStatus:
    return await availability(db, await options(db))


async def availability(db, selected):
    reason = None
    if not await ai_features_enabled(db):
        reason = "flag_off"
    elif not await db.scalar(select(DataSharingSettings.ai_inference)):
        reason = "consent_off"
    elif not selected.enabled:
        reason = "setting_off"
    elif not selected.provider or not await saved_config(db, selected.provider):
        reason = "no_provider"
    return ExplainStatus(available=reason is None, reason=reason, provider=selected.provider)


async def _change(db: AsyncSession, change_id: int, *, settings=None):
    return await change_facts(db, change_id, (settings or await options(db)).sources)


KINDS["change"] = EvidenceKind(FIELDS_BY_SOURCE, _change)


async def _attribute(db: AsyncSession, device_id: int, key: str, *, device_scope=None, settings=None):
    return await attribute_facts(db, device_id, key, settings or await options(db), device_scope)


KINDS["attribute_value"] = EvidenceKind(ATTRIBUTE_FIELDS, _attribute)


async def _group(db: AsyncSession, device_id: int, key: str, *, device_scope=None, settings=None):
    return await group_facts(db, device_id, key, settings or await options(db), device_scope)


KINDS["group_membership"] = EvidenceKind(GROUP_FIELDS, _group)


async def subject_copy(db, payload, settings):
    if not settings.sources:
        return None, None
    subject = payload.subject
    try:
        if isinstance(payload, ChangeRequest):
            return await build_evidence(payload.kind, db, subject.changeId, settings=settings), None
        return await build_evidence(
            payload.kind, db, subject.deviceId, subject.key, device_scope=payload.deviceScope, settings=settings
        ), None
    except ValueError as exc:
        if str(exc) in {"change_unavailable", "attribute_subject_unavailable", "group_subject_unavailable"}:
            raise HTTPException(404, "subject_unavailable") from exc
        if str(exc) not in {"change_log_disabled", "inventory_disabled"}:
            raise
        return None, str(exc)


class LocalReadTimeout(Exception):
    """Current inventory or access could not be verified before the local deadline."""


async def current_reader(db, request: Request, response: Response, payload, tenant):
    """Read credentials, source choices, subject visibility and evidence in one acting-tenant snapshot."""
    reading_scope = False
    try:
        async with asyncio.timeout(LOCAL_READ_SECONDS):
            # Release the calling session before borrowing a fresh connection. A cancelled
            # credential lookup in the reader cannot leave the caller bound to the home tenant.
            await db.reset()
            async with session_for_tenant(tenant) as reader:
                # Wait for an existing settings writer before taking the snapshot. begin_snapshot
                # releases this lock, so the inventory read cannot block settings edits.
                await options(reader, lock=True)
                for _ in range(2):
                    await begin_snapshot(reader)
                    transaction = reader.get_transaction()
                    await authenticate(request, response, reader)
                    if read_devices(request).tenant_id != tenant:
                        raise HTTPException(403, "Insufficient permissions")
                    if reader.get_transaction() is transaction:
                        break
                    # Authentication can commit a periodic credential touch once per minute.
                    await reader.reset()
                else:
                    raise HTTPException(503, "Explain could not verify current access. Check the session and retry.")
                settings = await options(reader)
                saved = await saved_config(reader, settings.provider) if settings.provider else None
                try:
                    evidence, reason = await subject_copy(reader, payload, settings)
                except asyncio.CancelledError:
                    reading_scope = reader.info.get("scope_query_cancelled", False)
                    raise
                if evidence:
                    reason = (await availability(reader, settings)).reason
                await reader.commit()
                return settings, evidence, reason, saved
    except TimeoutError as exc:
        if reading_scope:
            raise HTTPException(408, REGEX_TIMEOUT) from exc
        raise LocalReadTimeout from exc
    except (DBAPIError, OSError) as exc:
        if isinstance(exc, DBAPIError) and getattr(exc.orig, "sqlstate", None) in {"55P03", "57014"}:
            raise LocalReadTimeout from exc
        raise HTTPException(503, "Explain could not read current inventory. Check database health and retry.") from exc
    finally:
        set_tenant_id(tenant)


async def complete_click(db, answer, deadline, refresh):
    provider = answer.provider
    try:
        config = await chosen_config(db, provider)
        # End the card read's transaction before any wait for model capacity. A click queued
        # for a slot must hold no pooled connection, or a burst of clicks holds the whole pool
        # and the slot holder, every organization's requests and the health check wait for one.
        await db.commit()
        key = config.api_key_encrypted
        wire, base, destination, host = await judged_endpoint(provider, config.host_reach, config.base_url, carries_key=bool(key))
        endpoint = {"base": base, "destination": destination, "host": host, "key": key, "transport": transport_override}
        selection = await select_model(
            db, provider=provider, pinned=config.model, policy=config.ollama_policy, gate_at_admission=True, **endpoint
        )
        model = answer.model = selected(selection)
        window = await selected_window(db, config, selection, base, destination, host, transport_override)
    except (StoredValueUnreadable, AdapterError, HTTPException) as exc:
        if isinstance(exc.__cause__, AIRefused):
            raise exc.__cause__ from exc
        if isinstance(exc, AppleRequirementsUnmet):
            # Not "could not answer in time": nothing was asked, and the card says which requirement (#1185).
            return "apple_unavailable"
        for error in (exc, exc.__cause__):
            if isinstance(error, AdapterError) and error.kind in {"busy", LISTENER_UNVERIFIED}:
                return error.kind
        return "unreachable"
    if window is None:
        return "context_window_unknown"

    async def prepare():
        try:
            fresh, evidence, reason, latest = await refresh()
        except asyncio.CancelledError:
            if deadline.expired():
                answer.reason = "budget_exhausted"
            raise
        if evidence is None or reason:
            raise FactsOnly(reason)
        if fresh.provider != provider or latest is None or latest.updated_at != config.updated_at:
            raise FactsOnly("unreachable")
        answer.omittedFacts = sum(fact.model_eligible for fact in evidence.facts)
        rendered = evidence.for_model(context_tokens=window, reserve_tokens=RESERVE_TOKENS + thinking_tokens(wire))
        answer.omittedFacts = json.loads(rendered.data)["omitted"]
        if not rendered.fields:
            raise FactsOnly("budget_exhausted" if answer.omittedFacts else None)
        return rendered

    fallback = "fallback" in selection["reason"]
    return await complete_explain(
        db, prepare, provider=provider, wire=wire, model=model, config=config, fallback=fallback, deadline=deadline, **endpoint
    )


class FactsOnly(Exception):
    """The dispatch check found a factual answer without a model call."""


@asynccontextmanager
async def while_connected(request):
    attempt = asyncio.current_task()

    async def listen():
        while (await request.receive())["type"] != "http.disconnect":
            continue
        attempt.cancel()

    watcher = asyncio.create_task(listen())
    try:
        yield
    except asyncio.CancelledError:
        if watcher.done() and not watcher.cancelled() and watcher.exception() is None:
            raise HTTPException(499, "Explain request disconnected") from None
        raise
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


class MeteredAnswer(JSONResponse):
    """Commit the display outcome after ASGI accepts the body, including a failed send."""

    def __init__(self, answer, headers, pending):
        super().__init__(answer.model_dump(mode="json"))
        self.raw_headers.extend(headers)
        self.finish = pending.finish
        self.has_summary = answer.summary is not None

    async def __call__(self, scope, receive, send):
        visible = False
        try:
            await super().__call__(scope, receive, send)
            visible = self.has_summary
        finally:
            await self.finish(visible)


@router.post("", dependencies=[Depends(read_devices)])
async def explain(
    payload: Annotated[AttributeRequest | GroupRequest | ChangeRequest, Body(discriminator="kind")],
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> ExplainAnswer:
    tenant = bound_tenant_id(db)
    answer = ExplainAnswer()
    evidence = reader_settings = None

    async def refresh():
        nonlocal evidence, reader_settings
        settings, current, reason, saved = await current_reader(db, request, response, payload, tenant)
        if (settings, current) != (reader_settings, evidence):
            if answer.summary:
                answer.reason = "evidence_changed"
            answer.summary = answer.inference = answer.omittedFacts = None
        reader_settings, evidence = settings, current
        return settings, current, reason, saved

    pending = None
    try:
        settings, evidence, answer.reason, saved = await refresh()
        answer.provider = settings.provider
        if saved and not saved.ollama_policy:
            answer.model = saved.model
        if evidence and not answer.reason:
            try:
                async with while_connected(request), asyncio.timeout(CALL_TIMEOUT_SECONDS) as deadline:
                    result = await complete_click(db, answer, deadline, refresh)
                    if isinstance(result, PendingExplainReply):
                        pending = result
                        answer.summary, answer.inference = result.reply.summary, result.reply.inference
                    else:
                        answer.reason = result
            except TimeoutError:
                answer.reason = answer.reason or "unreachable"
            except (AIFeaturesDisabled, AIConsentMissing) as exc:
                answer.reason = "flag_off" if isinstance(exc, AIFeaturesDisabled) else "consent_off"
            except FactsOnly as exc:
                answer.reason = exc.args[0]
            except ValueError as exc:
                if str(exc) != "budget_exhausted":
                    raise
                answer.reason = "budget_exhausted"
        settings, evidence, reason, _ = await refresh()
        if not evidence or reason:
            answer.reason = reason
            answer.summary = answer.inference = None
        answer.facts = [ReaderFact.model_validate(fact) for fact in evidence.for_reader()] if evidence else []
        answer.omittedSources = [source for source in get_args(Source) if source not in settings.sources]
        if pending:
            outgoing = MeteredAnswer(answer, response.raw_headers, pending)
            pending = None  # The response now owns finalization, including a transport error.
            return outgoing
        return answer
    except LocalReadTimeout:
        return ExplainAnswer(reason="local_read_timeout", provider=answer.provider, model=answer.model)
    finally:
        if pending:
            await pending.finish(False)
