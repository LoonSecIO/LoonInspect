import os

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers import Provider
from app.api.explain import ExplainOptions, options, save, status
from app.core.feature_flags import AI_FEATURES_FLAG
from app.core.sharing import get_or_create_settings
from app.models.schema import AIProviderConfig, DataSharingSettings, ExplainSettings, FeatureFlag

pytestmark = [
    pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_explain_defaults_and_status(db):
    # Keep the route's commits inside the test transaction.
    async with AsyncSession(
        bind=await db.connection(), join_transaction_mode="create_savepoint", expire_on_commit=False
    ) as session:
        await session.execute(delete(ExplainSettings))
        await session.execute(delete(FeatureFlag).where(FeatureFlag.key == AI_FEATURES_FLAG))
        await session.execute(delete(AIProviderConfig))
        assert not (await options(session)).enabled
        assert (await status(session)).reason == "flag_off"
        session.add(FeatureFlag(key=AI_FEATURES_FLAG, enabled=True))
        await session.execute(delete(DataSharingSettings))
        assert (await status(session)).reason == "consent_off"
        assert await session.scalar(select(DataSharingSettings.tenant_id)) is None
        consent = await get_or_create_settings(session)
        consent.ai_inference = False
        assert (await status(session)).reason == "consent_off"
        consent.ai_inference = True
        assert (await status(session)).reason == "setting_off"
        selected = ExplainOptions(enabled=True, provider=Provider.anthropic, sources=["change_log"])
        with pytest.raises(HTTPException) as error:
            await save(selected, session)
        assert error.value.detail == "no_provider"
        session.add(AIProviderConfig(provider=selected.provider, base_url="https://model.example", model="test"))
        await save(selected, session)
        assert await options(session) == selected
        assert (await status(session)).available
        await session.execute(delete(AIProviderConfig))
        result = await status(session)
        assert (result.available, result.reason, result.provider) == (False, "no_provider", selected.provider)
