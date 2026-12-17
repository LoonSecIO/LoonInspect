"""Run both Alembic entry points up to the connection boundary, without contacting a database."""

import pytest
from alembic import command
from alembic.runtime.environment import EnvironmentContext
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import settings
from app.core.database import _alembic_config


@pytest.mark.parametrize("offline", [False, True])
def test_migrations_preserve_connection_settings(offline, monkeypatch):
    url = "postgresql+asyncpg://operator@db.example.invalid/inventory%25test?application_name=release%2Ftest"

    class SettingsObserved(Exception):
        pass

    def connect(engine):
        assert engine.url == make_url(url)
        raise SettingsObserved

    def configure(context, **kwargs):
        assert kwargs["url"] == url
        raise SettingsObserved

    monkeypatch.setattr(settings, "database_url", url)
    if offline:
        monkeypatch.setattr(EnvironmentContext, "configure", configure)
    else:
        monkeypatch.setattr(AsyncEngine, "connect", connect)
    config = _alembic_config()
    original = config.get_main_option("sqlalchemy.url")
    with pytest.raises(SettingsObserved):
        command.upgrade(config, "head", sql=offline)
    assert config.get_main_option("sqlalchemy.url") == original
