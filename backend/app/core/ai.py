"""The AI gate (INSPECT-0112): the socket every future AI feature plugs into.

LoonInspect's own model calls use two independent switches, both default OFF:

- the master feature flag (``ai_features``, app.core.feature_flags): turns the AI
  feature area on at all;
- the AI-inference consent (``ai_inference`` on the data-sharing settings row): the
  same consent surface as community data sharing, governing whether any byte may
  leave the pod for inference.

The flag without consent still permits on-device work; consent without the flag
permits nothing. Every permitted off-pod call writes one row to the share log —
the same log the community exchange writes — carrying the feature name, the
destination, the model asked for, and the field-level disclosure of what left. Field
names only, never payload contents: the log answers "what kind of thing left, and where
to", and the row is committed before the first byte moves, so a crash mid-call can lose
the answer but never the question.

External MCP connections use the same master flag and a separate default-off
``mcp_access`` consent, checked by ``app.mcp.access.resolve_grant``. They return data
to a user-configured client whose downstream provider/model are unknown, rather than
calling a model here. ``disclose`` commits their field-category share-log row before
the result is returned. The setup and boundary are in ``docs/mcp.md``.

Standing doctrine for every implementer who calls this gate (founder-ruled;
``docs/v-never.md`` restated — these four bind the product, not just this module,
so a feature that never reaches the gate is still bound by them):

- **No model-sourced numbers anywhere.** Counts, versions, CVE data, dates — every
  number in the product comes from a real data path. A model may explain numbers;
  it may never be the source of one.
- **Fleet-identifying payloads run BYO-key or on-device only, never a hosted
  default.** Run logs, hostnames, serials — and typed search strings are ruled
  fleet data. If it can identify a fleet, it does not go to a vendor endpoint the
  product configured on its own.
- **Everything defaults off.** The flag, the consent, and any feature behind them.
  Enabling an AI feature must show field-level disclosure of exactly what leaves
  the pod and to where.
- **No silent egress.** If the gate did not log it, the call was not permitted to
  happen. For model calls, call ``require_ai`` before the request is made, not after;
  MCP uses its dedicated access and disclosure gates above.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.adapters import MAX_MODEL_ID_CHARS
from app.core.database import bound_tenant_id, session_for_tenant
from app.core.feature_flags import AI_FEATURES_FLAG
from app.core.sharing import get_or_create_settings
from app.models.schema import FeatureFlag, ShareLog

# The tier value AI rows carry in the share log. Community-exchange rows carry the
# sharing tier (off | keys | reveal); "ai" marks the other consent lane, and is what
# the exchange's due-ness and last-exchange readers filter out (app.core.sharing,
# app.api.system).
AI_SHARE_TIER = "ai"

_LOG_RETENTION = timedelta(days=90)


class AIRefused(Exception):
    """The gate said no. Callers treat this as "the feature is not available",
    never as an error to retry: the operator's switches are the reason."""


class AIFeaturesDisabled(AIRefused):
    """The master flag is off — no AI feature may run at all."""


class AIConsentMissing(AIRefused):
    """The flag is on but AI-inference consent is not granted — nothing may leave
    the pod, though on-device work may proceed."""

    @classmethod
    def for_destination(cls, feature, destination):
        return cls(f"AI-inference consent is off; {feature} may not send bytes to {destination}")


async def ai_features_enabled(db: AsyncSession) -> bool:
    """The master flag, read the way the flags API reads it: an absent row and
    False are the same state."""
    flag = (await db.execute(select(FeatureFlag).where(FeatureFlag.key == AI_FEATURES_FLAG))).scalar_one_or_none()
    return flag is not None and flag.enabled


async def prune_ai_share_log(db: AsyncSession) -> None:
    expired = (
        select(ShareLog.id).where(ShareLog.occurred_at < datetime.now(UTC) - _LOG_RETENTION).with_for_update(skip_locked=True)
    )
    # retention-clock: share-log — locked rows remain eligible on the next write.
    await db.execute(delete(ShareLog).where(ShareLog.id.in_(expired)).execution_options(synchronize_session=False))


async def require_ai(
    db: AsyncSession,
    *,
    feature: str,
    destination: str | None = None,
    fields: Sequence[str] = (),
    model: str | None = None,
    carries_no_fleet_data: bool = False,
    retention_checked: bool = False,
) -> None:
    """The one call every AI feature makes before doing anything.

    ``destination=None`` declares on-pod/no-egress work: only the master flag is
    checked, and nothing is logged because nothing leaves. A destination declares
    an off-pod inference call: the flag AND the consent must both be on, ``fields``
    must name every field that will leave (an off-pod call disclosing nothing is a
    programming error, not a consent question), and one share-log row is committed
    — feature, destination, field names, model — before this returns. Make the network
    call after, never before.

    ``model`` is the model the call puts on the wire (#739). A destination is an origin,
    and one origin can answer for two places: `fm serve` serves ``system`` on the Mac and
    ``pcc`` on Apple's servers. It is what LoonInspect asked for, never the name a reply
    gives back (the endpoint is hostile on the way back), bounded like every other model
    string. Naming fields without it is the same programming error as naming none, and
    is refused before anything is logged or sent.

    ``carries_no_fleet_data=True`` declares a control-plane call — a model listing
    (#322), a reachability probe — that leaves the pod carrying nothing of the fleet:
    the flag, the consent (any byte leaving is still the operator's decision) and the
    row are all still required, and the row records ``fields: []``, which is the
    honest disclosure. What the declaration removes is only the programming-error
    guard below, and only by name: a caller that names fields *and* declares it
    carries none is lying to one of them, and is refused. A listing asks no model, so
    its row records none.
    """
    if not await ai_features_enabled(db):
        raise AIFeaturesDisabled(f"AI features are off; {feature} may not run")

    if destination is None:
        return

    if carries_no_fleet_data:
        if fields:
            raise ValueError(f"{feature} declares it carries no fleet data but names fields {sorted(set(fields))}")
    elif not fields:
        raise ValueError(f"off-pod inference for {feature} must disclose the fields it sends")
    elif not model:
        raise ValueError(f"off-pod inference for {feature} must name the model it asks for beside the fields it sends")

    settings_row = await get_or_create_settings(db)
    if not settings_row.ai_inference:
        raise AIConsentMissing.for_destination(feature, destination)

    # Field names, destination and model only, never payload contents: the log's job is
    # disclosure, and contents would make it a second copy of the very data whose leaving
    # it records.
    payload: dict[str, object] = {"feature": feature, "fields": sorted(set(fields))}
    if model:
        payload["model"] = model[:MAX_MODEL_ID_CHARS]
    now = datetime.now(UTC)
    db.add(
        ShareLog(
            occurred_at=now,
            tier=AI_SHARE_TIER,
            endpoint=destination,
            outcome="sent",
            payload=payload,
        )
    )
    if not retention_checked:
        await prune_ai_share_log(db)
    await db.commit()


def metadata_admission(db, feature, destination):
    """One disclosure per discovery operation. Recheck both switches on every exchange."""
    tenant = bound_tenant_id(db)
    recorded = False

    async def admit():
        nonlocal recorded
        if not recorded:
            async with session_for_tenant(tenant) as maintenance:
                await prune_ai_share_log(maintenance)
                await maintenance.commit()
        async with session_for_tenant(tenant) as live:
            await live.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            if recorded:
                await require_ai(live, feature=feature)
                settings = await get_or_create_settings(live)
                if not settings.ai_inference:
                    raise AIConsentMissing.for_destination(feature, destination)
            else:
                await require_ai(
                    live, feature=feature, destination=destination, carries_no_fleet_data=True, retention_checked=True
                )
                recorded = True

    return admit
