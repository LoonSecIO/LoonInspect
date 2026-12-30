"""Saved AI provider configs: what Save on a Settings > AI card keeps (ruled by Kyle,
2026-09-14), so a feature a viewer can use — the Changes Prompt bar first — can call the
endpoint without the admin's browser in the loop.

One row per provider per tenant. The key is encrypted at rest like a Jamf client secret
(``EncryptedString``) and is write-only above this module. Listing and saving never
decrypt it: whether a key is stored is a NULL test in SQL, and a save writes a new key or
leaves the stored one where it is. Only a caller about to send the key loads the whole
row (``get_config``, ``first_config``). So a wrong ENCRYPTION_KEY breaks only the call
that needs the key, and re-entering the key on the card is still a way out.

Nothing here judges a URL or asks the AI gate; the routes do both, in the order
``app.api.ai`` sets out. This module only reads and writes the rows — with one rule the
write keeps itself, because only the write sees the row as it is: a stored key stays with
the URL it was saved against (``KeySavedForAnotherUrl``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers import HostReach, Provider, effective_reach
from app.models.schema import AIProviderConfig

# The order the cards are shown in, and the order a feature falls back through when it
# is not told which provider to use: the on-device model first.
PROVIDER_ORDER: tuple[Provider, ...] = (Provider.apple_fm, Provider.openai_compatible, Provider.anthropic)

_ORDERED = case(
    {provider.value: rank for rank, provider in enumerate(PROVIDER_ORDER)},
    value=AIProviderConfig.provider,
    else_=len(PROVIDER_ORDER),
)


@dataclass(frozen=True)
class SavedConfig:
    """A saved config as any page may see it: everything but the key, and whether one is
    stored."""

    provider: str
    host_reach: str | None
    base_url: str
    model: str
    reasoning_effort: str | None
    has_key: bool
    updated_at: datetime | None
    updated_by: str | None
    ollama_policy: dict | None = None
    service_id: uuid.UUID | None = None
    service_label: str | None = None
    service_kind: str | None = None
    verified_window: dict | None = None
    allow_ask: bool = False


# The columns of a `SavedConfig`, in its field order. The key is tested, never selected.
_SAVED_COLUMNS = (
    AIProviderConfig.provider,
    AIProviderConfig.host_reach,
    AIProviderConfig.base_url,
    AIProviderConfig.model,
    AIProviderConfig.reasoning_effort,
    AIProviderConfig.api_key_encrypted.is_not(None),
    AIProviderConfig.updated_at,
    AIProviderConfig.updated_by,
    AIProviderConfig.ollama_policy,
    AIProviderConfig.service_id,
    AIProviderConfig.service_label,
    AIProviderConfig.service_kind,
    AIProviderConfig.verified_window,
    AIProviderConfig.allow_ask,
)


async def list_configs(db: AsyncSession) -> list[SavedConfig]:
    """Every saved config, in ``PROVIDER_ORDER``."""
    rows = (await db.execute(select(*_SAVED_COLUMNS).order_by(_ORDERED))).all()
    return [SavedConfig(*row) for row in rows]


async def saved_config(db: AsyncSession, provider: Provider, *, lock: bool = False) -> SavedConfig | None:
    query = select(*_SAVED_COLUMNS).where(AIProviderConfig.provider == provider.value)
    if lock:
        query = query.with_for_update()
    row = (await db.execute(query)).one_or_none()
    return SavedConfig(*row) if row is not None else None


async def saved_test_key(
    db: AsyncSession, provider: Provider, base_url: str, reach: HostReach | None, revision: datetime, *, discovery: bool
) -> str | None:
    """Decrypt only the key for the exact saved destination, within the current tenant."""
    if provider is Provider.apple_fm:
        return None
    query = select(AIProviderConfig.api_key_encrypted).where(
        AIProviderConfig.provider == provider.value,
        AIProviderConfig.base_url == base_url,
        AIProviderConfig.updated_at == revision,
        func.coalesce(AIProviderConfig.host_reach, effective_reach(provider, None)) == effective_reach(provider, reach),
    )
    # Ollama discovery uses sibling paths outside /v1. Only loaded-model cards authorized those.
    if discovery:
        query = query.where(func.jsonb_typeof(AIProviderConfig.ollama_policy) == "object")
    return await db.scalar(query)


async def get_config(db: AsyncSession, provider: Provider) -> AIProviderConfig | None:
    """The whole row, key decrypted — for a caller about to send it."""
    return (await db.execute(select(AIProviderConfig).where(AIProviderConfig.provider == provider.value))).scalar_one_or_none()


async def first_config(db: AsyncSession) -> AIProviderConfig | None:
    """The saved config a feature uses when it is not told which: the first in
    ``PROVIDER_ORDER``, key decrypted."""
    return (await db.execute(select(AIProviderConfig).order_by(_ORDERED).limit(1))).scalar_one_or_none()


class ConfigAlreadyExists(Exception):
    """An insert-only Save lost a race with another first Save."""


class KeySavedForAnotherUrl(Exception):
    """A save that keeps the stored key found, at the write, a key saved against another URL
    than the one it writes. Nothing was written; the route refuses it as the move it is."""


def keeps_key(stored: bool, api_key: str | None, clear_key: bool) -> bool:
    """Whether the row holds a key after a save. A new key replaces whatever was stored;
    with none sent, ``clear_key`` removes the stored one and its absence keeps it. The
    browser never holds the stored key, so "no key sent" has to mean "no change"."""
    return bool(api_key) or (stored and not clear_key)


async def save_config(
    db: AsyncSession,
    provider: Provider,
    *,
    host_reach: str | None,
    base_url: str,
    model: str,
    reasoning_effort: str | None,
    api_key: str | None,
    clear_key: bool,
    updated_by: str | None,
    ollama_policy: dict | None = None,
    service_label: str | None = None,
    service_kind: str | None = None,
    verified_window: dict | None = None,
    update_window: bool = False,
    create_only: bool = False,
    allow_ask: bool = False,
) -> SavedConfig:
    """Save one provider card in Settings. The key follows
    ``keeps_key``: written when sent, NULLed when cleared, and otherwise not in the
    statement at all — so the stored one is neither read nor rewritten.

    A save that keeps the stored key replaces the row only if it holds no key, or holds one
    saved against the URL this save writes; otherwise nothing is written and this raises
    ``KeySavedForAnotherUrl``. The route judges the same rule on its own read, but that read
    can be stale by the write: a save that read an absent or keyless card, then waited on
    the URL check while an admin saved a key for another URL, would move that key to its own
    URL. In the statement the condition is judged on the row as the write finds it, locked,
    and an absent row is inserted keyless, which moves nothing."""
    values: dict[str, object] = {
        "provider": provider.value,
        "host_reach": host_reach,
        "base_url": base_url,
        "model": model,
        "allow_ask": allow_ask,
        "ollama_policy": ollama_policy,
        "reasoning_effort": reasoning_effort,
        # Stamped on every Save, changed or not: the card says when an admin last stood
        # behind these settings, which a no-op save still is.
        "updated_at": datetime.now(UTC),
        "updated_by": updated_by,
        "service_id": uuid.uuid4(),
    }
    # Omission preserves an existing name/type; an empty label explicitly returns to
    # the safe automatic label. Snapshot identity changes only for service changes.
    if service_label is not None:
        values["service_label"] = service_label or None
    if service_kind is not None:
        values["service_kind"] = service_kind
    if update_window:
        values["verified_window"] = verified_window
    if api_key:
        values["api_key_encrypted"] = api_key
    elif clear_key:
        values["api_key_encrypted"] = None
    statement = pg_insert(AIProviderConfig).values(**values)
    if create_only:
        insert = statement.on_conflict_do_nothing(constraint="uq_ai_provider_configs_tenant_provider")
        row = (await db.execute(insert.returning(*_SAVED_COLUMNS))).one_or_none()
        if row is None:
            raise ConfigAlreadyExists(provider.value)
        await db.commit()
        return SavedConfig(*row)
    changed = [
        AIProviderConfig.base_url.is_distinct_from(statement.excluded.base_url),
        # Enabling/disabling automatic Ollama policy can change the automatic label.
        # SQLAlchemy stores Python None as JSON null, distinct from SQL NULL.
        func.coalesce(func.jsonb_typeof(AIProviderConfig.ollama_policy), "null")
        != func.coalesce(func.jsonb_typeof(statement.excluded.ollama_policy), "null"),
    ]
    for name in ("service_label", "service_kind"):
        if name in values:
            changed.append(getattr(AIProviderConfig, name).is_distinct_from(statement.excluded[name]))
    updates = {name: statement.excluded[name] for name in values if name not in ("provider", "service_id")}
    # A second Save in the same clock tick must still invalidate the first draft.
    updates["updated_at"] = func.greatest(statement.excluded.updated_at, AIProviderConfig.updated_at + timedelta(microseconds=1))
    if not update_window:
        same_pair = (AIProviderConfig.base_url == statement.excluded.base_url) & (
            AIProviderConfig.model == statement.excluded.model
        )
        same_reach = func.coalesce(AIProviderConfig.host_reach, effective_reach(provider, None)) == effective_reach(
            provider, host_reach
        )
        updates["verified_window"] = case((same_pair & same_reach, AIProviderConfig.verified_window), else_=None)
    updates["service_id"] = case(
        (or_(*changed), statement.excluded.service_id),
        else_=func.coalesce(AIProviderConfig.service_id, statement.excluded.service_id),
    )
    # A key kept by omission stays with the URL it was saved against (see the docstring).
    key_stays_with_its_url = or_(
        AIProviderConfig.api_key_encrypted.is_(None), AIProviderConfig.base_url == statement.excluded.base_url
    )
    statement = statement.on_conflict_do_update(
        constraint="uq_ai_provider_configs_tenant_provider",
        set_=updates,
        where=key_stays_with_its_url if "api_key_encrypted" not in values else None,
    ).returning(*_SAVED_COLUMNS)
    row = (await db.execute(statement)).one_or_none()
    if row is None:
        # ON CONFLICT DO UPDATE locks the row it declines to update: let it go now.
        await db.rollback()
        raise KeySavedForAnotherUrl(provider.value)
    await db.commit()
    return SavedConfig(*row)


async def keep_window(db: AsyncSession, provider: Provider, *, base_url: str, model: str, host_reach: str, window: dict) -> bool:
    """Write ``verified_window`` alone, and only while the row still names the endpoint the window
    was measured against. False when a Save moved the card meanwhile, and nothing was written.

    Not a Save: ``updated_at`` and ``updated_by`` say when an admin last stood behind the settings,
    and a feature compares that stamp to notice a Save made while it waited (Explain, patch-plan
    research). So the stamp is written back as it stands, which also keeps the column's own
    on-update default from moving it."""
    same_reach = func.coalesce(AIProviderConfig.host_reach, effective_reach(provider, None)) == host_reach
    result = await db.execute(
        update(AIProviderConfig)
        .where(
            AIProviderConfig.provider == provider.value,
            AIProviderConfig.base_url == base_url,
            AIProviderConfig.model == model,
            same_reach,
        )
        .values(verified_window=window, updated_at=AIProviderConfig.updated_at)
    )
    await db.commit()
    return bool(result.rowcount)


async def delete_config(db: AsyncSession, provider: Provider) -> bool:
    """Remove the provider's row. False when there was none."""
    result = await db.execute(delete(AIProviderConfig).where(AIProviderConfig.provider == provider.value))
    await db.commit()
    return bool(result.rowcount)
