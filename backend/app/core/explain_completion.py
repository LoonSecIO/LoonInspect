"""One gated Explain completion using exactly the evidence rendered for this click."""

import asyncio
import json

from app.ai.adapters import OUTCOME_ANSWERED, OUTCOME_BUDGET_EXHAUSTED_THINKING, AdapterError, CompletionRequest, complete
from app.ai.changes_prompt import MAX_REPLY_TOKENS
from app.ai.explain_evidence import ModelEvidence
from app.ai.providers import Provider, Wire
from app.core.ai import require_ai
from app.core.ai_usage import accepted, recorder
from app.schemas.explain import CompletionFailure, ModelReply


async def complete_explain(
    db,
    rendered: ModelEvidence,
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
) -> ModelReply | CompletionFailure:
    """The caller owns the enclosing click deadline, including model selection and the disclosure check."""
    rows = json.loads(rendered.data)["facts"]
    await require_ai(db, feature="explain", destination=destination, fields=rendered.fields, model=model)
    request = CompletionRequest(
        base_url=base,
        model=model,
        prompt=rendered.data,
        system=rendered.system,
        api_key=key,
        max_tokens=MAX_REPLY_TOKENS,
        temperature=0,
        host_header=host,
        serial=provider is Provider.apple_fm,
        reasoning_effort=None if provider is Provider.apple_fm else config.reasoning_effort,
        request_deadline=deadline,
        record_usage=recorder(db, "explain", provider.value, model, config=config, fallback=fallback),
    )
    try:
        result = await complete(wire, request, transport=transport)
    except AdapterError as exc:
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
    await accepted(result)
    return reply
