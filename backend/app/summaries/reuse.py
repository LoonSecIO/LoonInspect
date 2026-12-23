"""Reuse an Automatic result only while the original private route remains eligible (#1238)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ai_model_names import valid_ollama_name
from app.core.database import bound_tenant_id
from app.models.schema import InventorySummaryJob as Job
from app.models.schema import InventorySummarySettings
from app.summaries.dispatch import still_eligible
from app.summaries.eligibility import Target
from app.summaries.evidence import PROMPT_VERSION, SYSTEM, InvalidSummary, checked_reply, digest, prompt
from app.summaries.provenance import matches_destination


def automatic_key(settings: InventorySummarySettings) -> str:
    """Use the same preference cleanup and byte limit as the actual request.

    The caller adds the complete evidence separately. A device, a busy service
    and the administrator's saved manual selection do not affect that prompt.
    """
    rendered = prompt({"facts": "", "omitted": 0}, settings.preprompt)
    return digest(["automatic", PROMPT_VERSION, SYSTEM, rendered])


def _eligible_origin(result: Job, target: Target) -> bool:
    if not still_eligible(result, (target,)):
        return False
    if not matches_destination(result.destination_id, target.base, target.connect_ip):
        return False
    # The endpoint's reported name is attribution, never authority to send to a model.
    # Ollama preferences rank loaded models. Only the same saved policy revision can
    # vouch for its selection, and failed discovery never qualifies as verification.
    if result.correlation.get("automaticUnverifiedFallback") is not False:
        return False
    if target.config.ollama_policy:
        return valid_ollama_name(result.requested_model)
    return result.requested_model == target.config.model


async def reusable(db: AsyncSession, job: Job, targets: tuple[Target, ...], *, at: datetime | None = None) -> Job | None:
    """Call with the tenant's settings lock held and fresh eligible targets, before reserving a service."""
    if not targets or not job.automatic or job.status != "pending" or job.attempts or job.correlation.get("automaticRoute"):
        return None  # A retry belongs to the service that received the first attempt.
    tenant = bound_tenant_id(db)
    if job.tenant_id is not None and job.tenant_id != tenant:
        return None
    when = at or datetime.now(UTC)
    # Only original completions count. Copying a result onto another device cannot
    # restart its eight-day storage clock, even before the next cleanup pass.
    candidates = (
        select(Job)
        .where(
            Job.tenant_id == tenant,
            Job.cache_key == job.cache_key,
            Job.automatic.is_(True),
            Job.status == "completed",
            Job.destination_id.is_not(None),
            Job.created_at > when - timedelta(days=8),
            Job.finished_at <= when,
        )
        .order_by(Job.finished_at.desc(), Job.id)
    )
    for result in await db.scalars(candidates):
        if not result.summary or result.evidence != job.evidence:
            continue
        if not any(_eligible_origin(result, target) for target in targets):
            continue
        try:
            checked_reply(result.summary, job.evidence["facts"])
        except InvalidSummary:
            continue
        return result
    return None
