"""One gated Explain completion using exactly the evidence rendered for this click."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.ai.adapters import (
    LISTENER_UNVERIFIED,
    OUTCOME_ANSWERED,
    OUTCOME_BUDGET_EXHAUSTED_THINKING,
    AdapterError,
    CompletionRequest,
    build_request,
    complete,
)
from app.ai.changes_prompt import MAX_REPLY_TOKENS
from app.ai.explain_evidence import ModelEvidence
from app.ai.providers import Provider, Wire
from app.core.ai import prune_ai_share_log, require_ai
from app.core.ai_usage import UsageRecorder, accepted
from app.core.database import bound_tenant_id, session_for_tenant
from app.schemas.explain import CompletionFailure, ModelReply

# A disconnected request may exit while its bounded, tenant-scoped Activity write finishes.
_accounting_tasks: set[asyncio.Task] = set()


def _persist(write):
    task = asyncio.create_task(write)
    _accounting_tasks.add(task)
    task.add_done_callback(_accounting_tasks.discard)
    return task


class ExplainActivity(UsageRecorder):
    async def finish_attempt(self, outcome, result, *, status=None):
        finished = _persist(super().finish_attempt(outcome, result, status=status))
        try:
            await asyncio.shield(finished)
        except asyncio.CancelledError:
            if outcome == OUTCOME_ANSWERED:
                # The adapter cannot return this reply. Order disposition after its attempt.
                async def discard_reply():
                    await finished
                    await self.accepted("unusable")

                _persist(discard_reply())
            raise

    async def accepted(self, outcome):
        await asyncio.shield(_persist(super().accepted(outcome)))


@dataclass
class PendingExplainReply:
    reply: ModelReply
    _activity: UsageRecorder

    async def finish(self, visible: bool):
        await self._activity.accepted("completed" if visible else "unusable")


async def complete_explain(
    db,
    prepare: Callable[[], Awaitable[ModelEvidence]],
    *,
    provider: Provider,
    wire: Wire,
    base: str,
    destination: str,
    host: str | None,
    model: str,
    key: str | None,
    config,
    fallback: bool,
    deadline: asyncio.Timeout,
    transport=None,
) -> PendingExplainReply | CompletionFailure:
    """Use the selection deadline through dispatch and inference. Under capacity, prepare
    rechecks local access and renders with the selected model window. It must not call a provider.
    """
    rows = []
    request = CompletionRequest(
        base_url=base,
        model=model,
        prompt="",
        api_key=key,
        host_header=host,
        serial=provider is Provider.apple_fm,
        request_deadline=deadline,
        record_usage=ExplainActivity(db, "explain", provider.value, model, config=config, fallback=fallback),
    )
    reasoning = None if provider is Provider.apple_fm else config.reasoning_effort

    async def prepare_body():
        nonlocal rows
        async with session_for_tenant(bound_tenant_id(db)) as maintenance:
            await prune_ai_share_log(maintenance)
            await maintenance.commit()
        rendered = await prepare()
        rows = json.loads(rendered.data)["facts"]
        payload = CompletionRequest(
            base_url=base,
            model=model,
            prompt=rendered.data,
            system=rendered.system,
            max_tokens=MAX_REPLY_TOKENS,
            temperature=0,
            reasoning_effort=reasoning,
        )
        _, _, body = build_request(wire, payload)
        if (end := deadline.when()) is not None and asyncio.get_running_loop().time() >= end:
            raise TimeoutError
        await require_ai(
            db, feature="explain", destination=destination, fields=rendered.fields, model=model, retention_checked=True
        )
        return body

    try:
        result = await complete(wire, request, transport=transport, prepare_body=prepare_body)
    except AdapterError as exc:
        if exc.kind in {"busy", LISTENER_UNVERIFIED}:
            return exc.kind
        return "unusable_reply" if exc.kind in {"malformed", "too_large"} else "unreachable"
    if result.outcome == OUTCOME_BUDGET_EXHAUSTED_THINKING or result.finish_reason == "length":
        await accepted(result, "unusable")
        return "budget_exhausted"
    try:
        if result.outcome != OUTCOME_ANSWERED:
            raise ValueError("unusable_reply")
        reply = ModelReply.checked(result.content, rows)
    except (ValueError, RecursionError):
        await accepted(result, "unusable")
        return "unusable_reply"
    return PendingExplainReply(reply, result.activity)
