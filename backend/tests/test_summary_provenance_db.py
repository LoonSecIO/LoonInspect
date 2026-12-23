# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""The destination belongs to the request that produced the summary (#1237)."""

import os
from importlib import import_module
from unittest.mock import AsyncMock

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text

from app.summaries.provenance import destination_id, matches_destination
from tests.test_inventory_summary import snapshot
from tests.test_inventory_summary_db import emit, summary_db  # noqa: F401

BASE = "http://127.0.0.1:1976/v1"


def test_automatic_requires_the_original_pin_even_when_the_host_is_a_literal():
    pin = "127.0.0.1"
    manual = destination_id(BASE, None)
    assert not matches_destination(None, BASE, pin)  # Pre-upgrade row.
    assert not matches_destination(manual, BASE, None)
    assert not matches_destination(manual, BASE, pin)
    assert not matches_destination(destination_id("https://hosted.example/v1", None), BASE, pin)


def test_verified_destination_survives_an_outage_without_a_new_resolution():
    saved = destination_id("https://Model.example:443/v1/", "fd00::1")
    assert len(saved) == 64
    assert matches_destination(saved, "https://model.example/v1", "fd00:0:0:0::1")
    assert not matches_destination(saved, "https://model.example/v1", "fd00::2")
    assert not matches_destination(saved, "https://model.example/other/v1", "fd00::1")
    assert not matches_destination(saved, "https://another.example/v1", "fd00::1")
    assert not matches_destination(saved, "https://model.example:8443/v1", "fd00::1")
    assert not matches_destination(saved, "http://model.example/v1", "fd00::1")


@pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres")
@pytest.mark.asyncio(loop_scope="session")
class TestSummaryProvenance:
    async def test_upgrade_keeps_manual_choices_and_never_guesses_old_destinations(self, db):
        migration = import_module("migrations.versions.a1237d35c410_inventory_summary_destination")

        def exercise(connection):
            connection.execute(text("CREATE SCHEMA summary_upgrade"))
            connection.execute(text("SET LOCAL search_path TO summary_upgrade"))
            for table in ("inventory_summary_settings", "inventory_summary_jobs"):
                connection.execute(text(f"CREATE TABLE {table} (provider varchar(32))"))
                connection.execute(text(f"INSERT INTO {table} VALUES ('openai_compatible')"))
            connection.execute(text("CREATE TABLE schema_release (id integer, min_readable_release varchar(32))"))
            connection.execute(text("INSERT INTO schema_release VALUES (1, 'v1.7.1')"))
            connection.execute(text("CREATE TABLE device_history_points (summary text)"))
            connection.execute(text("INSERT INTO device_history_points VALUES ('Original answer')"))
            with Operations.context(MigrationContext.configure(connection)):
                for operation in (migration.upgrade, migration.downgrade, migration.upgrade):
                    operation()
                    stamp = connection.execute(text("SELECT min_readable_release FROM schema_release")).scalar_one()
                    assert stamp == ("v1.7.1" if operation is migration.downgrade else "v1.8.0")
                    if operation is migration.downgrade:
                        assert connection.execute(text("SELECT * FROM device_history_points")).one() == ("Original answer",)
                        continue
                    settings = connection.execute(text("SELECT provider, automatic FROM inventory_summary_settings")).one()
                    job = connection.execute(text("SELECT provider, automatic, destination_id FROM inventory_summary_jobs")).one()
                    history = connection.execute(text("SELECT summary, summary_model FROM device_history_points")).one()
                    assert settings == ("openai_compatible", False)
                    assert job == ("openai_compatible", False, None)
                    assert history == ("Original answer", None)

        try:
            await (await db.connection()).run_sync(exercise)
        finally:
            await db.rollback()

    async def test_card_edit_during_request_never_relabels_the_answer(self, summary_db):
        from app.core.database import session_for_tenant
        from app.models.schema import AIProviderConfig, InventorySummaryJob
        from app.summaries.service import collect, now, work_one

        db, tenant = summary_db
        await emit(db, snapshot())
        await collect(db)
        await emit(db, snapshot(version="2"))
        await collect(db)
        edited = "http://127.0.0.1:8090/v1"

        async def reply(request):
            assert str(request.url) == BASE + "/chat/completions"
            async with session_for_tenant(tenant) as other:
                config = await other.scalar(select(AIProviderConfig))
                config.base_url = edited
                config.updated_at = now()
                await other.commit()
            return httpx.Response(200, json={"choices": [{"message": {"content": "Chrome updated to version 2."}}]})

        await work_one(tenant, transport=httpx.MockTransport(reply))
        await db.rollback()
        result = await db.scalar(select(InventorySummaryJob))
        assert result.reason == "configuration_changed"
        assert result.summary is None
        assert result.destination_id == destination_id(BASE, None)
        assert result.destination_id != destination_id(edited, None)

    async def test_card_edit_after_the_answer_leaves_its_attribution_alone(self, summary_db):
        from app.models.schema import AIProviderConfig, InventorySummaryJob
        from app.summaries.service import collect, now, work_one

        db, tenant = summary_db
        await emit(db, snapshot())
        await collect(db)
        await emit(db, snapshot(version="2"))
        await collect(db)
        reply = {"model": "system-2026", "choices": [{"message": {"content": "Chrome updated to version 2."}}]}
        await work_one(tenant, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=reply)))
        await db.rollback()
        config = await db.scalar(select(AIProviderConfig))
        config.base_url, config.updated_at = "http://127.0.0.1:8090/v1", now()
        await db.commit()
        # Neither pass may rewrite a finished receipt from the card as it reads now.
        await collect(db)
        await work_one(tenant, transport=httpx.MockTransport(lambda _: pytest.fail("a finished summary was asked again")))
        await db.rollback()
        result = await db.scalar(select(InventorySummaryJob))
        assert (result.status, result.summary) == ("completed", "Chrome updated to version 2.")
        assert result.destination_id == destination_id(BASE, None)
        assert (result.provider, result.requested_model, result.reported_model) == ("apple_fm", "system", "system-2026")

    @pytest.mark.parametrize("reported", ["system-2026", None])
    async def test_intake_cache_hit_preserves_provider_destination_and_history_model(self, summary_db, monkeypatch, reported):
        from app.models.schema import InventorySummaryJob
        from app.summaries import service

        db, tenant = summary_db
        remember = AsyncMock(wraps=service.retain_summary)
        monkeypatch.setattr(service, "retain_summary", remember)
        for device in ("1", "2"):
            await emit(db, snapshot(), device=device)
        await service.collect(db)
        first = await emit(db, snapshot(version="2"))
        await service.collect(db)
        response = {"model": reported, "choices": [{"message": {"content": "Chrome updated to version 2."}}]}
        await service.work_one(tenant, transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response)))
        second = await emit(db, snapshot(version="2"), device="2")
        await service.collect(db)
        await db.rollback()
        jobs = (await db.scalars(select(InventorySummaryJob).order_by(InventorySummaryJob.source_id))).all()
        assert [(job.source_id, job.status) for job in jobs] == [(first, "completed"), (second, "cached")]
        for job in jobs:
            assert not job.automatic
            assert job.destination_id == destination_id(BASE, None)
            assert job.requested_model == "system"
            assert job.reported_model == reported
            retained = [call for call in remember.await_args_list if call.args[1] == job.source_id][-1]
            assert retained.args[4] == "apple_fm"
            assert retained.kwargs["model"] == (reported or "system")
