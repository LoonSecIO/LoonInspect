"""Inventory mode is independent of the saved manual choice (#1239)."""

import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers import Provider
from app.api import inventory_summaries as api
from tests.test_inventory_summary_db import summary_db  # noqa: F401


@pytest.fixture
def store(monkeypatch):
    db = AsyncMock(spec=AsyncSession)
    db.scalar.return_value = SimpleNamespace(**api.Options(provider="openai_compatible").model_dump())
    services = [SimpleNamespace(provider=p) for p in (Provider.apple_fm, Provider.openai_compatible)]
    monkeypatch.setattr(api, "eligible_targets", AsyncMock(return_value=services))
    monkeypatch.setattr(api, "get_or_create_settings", AsyncMock(return_value=SimpleNamespace(ai_inference=True)))
    monkeypatch.setattr(api, "ai_features_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(api, "saved_config", AsyncMock(return_value=True))
    monkeypatch.setattr(api, "audit", Mock())
    return db, services


async def test_opt_in_rechecks_services_and_ignores_a_forged_list(store):
    db, services = store
    response = (await api.options(db)).model_dump(by_alias=True)
    assert response["eligibleServices"] == ["apple_fm", "openai_compatible"]
    services.pop()
    payload = api.Options(**{**response, "automatic": True})
    assert "eligibleServices" not in payload.model_dump(by_alias=True)
    with pytest.raises(HTTPException, match="two eligible private services") as caught:
        await api.save(payload, db)
    assert caught.value.status_code == 409
    db.commit.assert_not_awaited()
    assert not db.scalar.return_value.automatic


async def test_saved_automatic_survives_card_removal_and_legacy_disable(store):
    db, services = store
    chosen = await api.save(api.Options(enabled=True, automatic=True), db)
    assert chosen.automatic and chosen.provider == "openai_compatible"
    services.pop()
    reduced = await api.options(db)
    assert reduced.automatic and reduced.eligible_services == ["apple_fm"]
    changed = await api.save(api.Options(enabled=True, automatic=True, preprompt="Concise"), db)
    assert changed.provider == "openai_compatible"
    services.clear()
    disabled = await api.save(api.Options(enabled=False), db)
    assert not disabled.enabled and disabled.automatic and disabled.eligible_services == []
    api.saved_config.assert_not_awaited()
    manual = await api.save(api.Options(enabled=True, automatic=False), db)
    assert not manual.automatic and manual.provider == "openai_compatible"
    api.saved_config.assert_awaited_once_with(db, Provider.openai_compatible)


async def test_enabling_automatic_still_requires_consent(store):
    db, _ = store
    api.get_or_create_settings.return_value.ai_inference = False
    with pytest.raises(HTTPException, match="consent"):
        await api.save(api.Options(enabled=True, automatic=True), db)
    db.commit.assert_not_awaited()


@pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres")
@pytest.mark.asyncio(loop_scope="session")
async def test_empty_list_distinguishes_policy_refusal_from_no_saved_service(summary_db):  # noqa: F811
    from sqlalchemy import delete, update

    from app.models.schema import AIProviderConfig, DataSharingSettings, FeatureFlag

    db, _ = summary_db
    await db.execute(update(api.Settings).values(automatic=True))
    await db.execute(update(DataSharingSettings).values(ai_inference=False))
    await db.commit()
    refused = await api.options(db)
    assert refused.automatic and not refused.eligible_services
    assert refused.model_dump(by_alias=True)["automaticBlockedBy"] == "consent_missing"
    disabled = await api.save(api.Options(enabled=False, automaticBlockedBy=None), db)
    assert disabled.automatic and disabled.automatic_blocked_by == "consent_missing"
    await db.execute(update(FeatureFlag).where(FeatureFlag.key == "ai_features").values(enabled=False))
    await db.commit()
    assert (await api.options(db)).automatic_blocked_by == "ai_disabled"
    await db.execute(update(FeatureFlag).where(FeatureFlag.key == "ai_features").values(enabled=True))
    await db.execute(update(DataSharingSettings).values(ai_inference=True))
    await db.execute(delete(AIProviderConfig))
    await db.commit()
    empty = await api.options(db)
    assert empty.automatic and not empty.eligible_services and empty.automatic_blocked_by is None


@pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres")
@pytest.mark.asyncio(loop_scope="session")
async def test_metrics_separate_manual_from_automatic_work_on_same_service(summary_db):  # noqa: F811
    db, _ = summary_db
    settings = await db.scalar(select(api.Settings))
    clock = api.now()
    for number, auto in enumerate((True, False), start=1):
        db.add(
            api.Job(
                source_id=number,
                created_at=clock,
                expires_at=clock + timedelta(hours=1),
                source_at=clock,
                provider="apple_fm",
                automatic=auto,
                config_key="key",
                cache_key="key",
                evidence={},
                correlation={},
                attempts=number,
            )
        )
        db.add(api.Metric(provider="automatic" if auto else "apple_fm", bucket_at=clock, status="completed", count=number))
    for number, auto in enumerate((True, False), start=1):
        settings.automatic = auto
        await db.flush()
        data = await api.metrics(db)
        assert data["provider"] == ("automatic" if auto else "apple_fm")
        assert data["attempts"] == number
        assert data["counts"] == {"pending": 1, "completed": number}


@pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres")
@pytest.mark.asyncio(loop_scope="session")
async def test_real_cards_required_and_preference_survives_a_deleted_card(summary_db):  # noqa: F811
    from sqlalchemy import delete

    from app.models.schema import AIProviderConfig

    db, _ = summary_db
    with pytest.raises(HTTPException, match="two eligible private services"):
        await api.save(api.Options(enabled=True, automatic=True), db)
    await db.rollback()
    card = AIProviderConfig(provider="openai_compatible", base_url="https://10.0.0.2/v1", host_reach="custom", model="local")
    db.add(card)
    await db.commit()
    await api.save(api.Options(enabled=True, provider="openai_compatible"), db)
    result = await api.save(api.Options(enabled=True, automatic=True), db)
    assert result.eligible_services == ["apple_fm", "openai_compatible"]
    assert result.automatic and result.provider == "openai_compatible"

    await db.execute(delete(AIProviderConfig).where(AIProviderConfig.provider == "apple_fm"))
    await db.commit()
    reduced = await api.options(db)
    assert reduced.automatic and reduced.eligible_services == ["openai_compatible"]
    manual = await api.save(api.Options(enabled=True, automatic=False), db)
    assert not manual.automatic and manual.provider == "openai_compatible"
