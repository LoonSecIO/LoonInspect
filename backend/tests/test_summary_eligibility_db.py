"""The same tenant must still authorize the original destination after a queue wait."""

import os

import pytest
from sqlalchemy import select, update

from tests.test_inventory_summary_db import summary_db  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_recheck_before_dispatch_and_publication_observes_committed_edits(summary_db):  # noqa: F811
    from app.core.database import session_for_tenant
    from app.models.schema import AIProviderConfig, DataSharingSettings, FeatureFlag, ShareLog
    from app.summaries.eligibility import eligible_targets

    db, tenant = summary_db
    db.add(AIProviderConfig(provider="openai_compatible", base_url="https://10.0.0.8/v1", model="local", host_reach="custom"))
    await db.commit()
    original = await eligible_targets(db)
    assert len(original) == 2

    async with session_for_tenant(tenant) as editor:
        await editor.execute(
            update(AIProviderConfig).where(AIProviderConfig.provider == "openai_compatible").values(base_url="https://8.8.8.8/v1")
        )
        await editor.commit()
        assert await eligible_targets(db) == original[:1]

        await editor.execute(update(DataSharingSettings).values(ai_inference=False))
        await editor.commit()
        assert await eligible_targets(db) == ()

        await editor.execute(update(DataSharingSettings).values(ai_inference=True))
        await editor.execute(update(FeatureFlag).where(FeatureFlag.key == "ai_features").values(enabled=False))
        await editor.commit()
        assert await eligible_targets(db) == ()

    assert await db.scalar(select(ShareLog.id)) is None
