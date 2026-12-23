"""Automatic reuse compares what was requested, independently of a model's display name (#1238)."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.ai.providers import Provider, Wire
from app.core.ai_configs import SavedConfig
from app.models.schema import InventorySummaryJob as Job
from app.models.schema import InventorySummarySettings as Settings
from app.summaries import reuse
from app.summaries.dispatch import pin_target
from app.summaries.eligibility import Target
from app.summaries.provenance import destination_id

BASE = "https://192.168.10.2/v1"
CARD = SavedConfig("openai_compatible", "custom", BASE, "local", None, False, datetime(2026, 1, 1, tzinfo=UTC), None)
TARGET = Target(Provider.openai_compatible, CARD, Wire.openai_chat, BASE, "https://192.168.10.2", None, "192.168.10.2")


def test_key_uses_the_effective_preference_and_prompt_version(monkeypatch):
    first = Settings(provider="apple_fm", preprompt="Keep it short")
    second = Settings(provider="openai_compatible", preprompt=" Keep  it short ")
    key = reuse.automatic_key(first)
    assert reuse.automatic_key(second) == key
    assert reuse.automatic_key(Settings(preprompt="Explain the impact")) != key
    # The wire sends at most 800 UTF-8 bytes of the administrator's preference.
    assert reuse.automatic_key(Settings(preprompt="ü" * 400 + "a")) == reuse.automatic_key(Settings(preprompt="ü" * 400 + "b"))
    monkeypatch.setattr(reuse, "PROMPT_VERSION", "changed")
    assert reuse.automatic_key(first) != key


def original(target):
    job = Job(
        correlation={"automaticUnverifiedFallback": False},
        destination_id=destination_id(target.base, target.connect_ip),
        requested_model="local",
        reported_model="local-2026",
    )
    pin_target(job, target)
    return job


def test_a_reported_alias_cannot_make_a_different_model_eligible():
    result = original(TARGET)
    assert reuse._eligible_origin(result, TARGET)
    assert not reuse._eligible_origin(result, replace(TARGET, config=replace(CARD, model="local-2026")))
    assert not reuse._eligible_origin(result, replace(TARGET, connect_ip="192.168.10.3"))
    assert not reuse._eligible_origin(result, replace(TARGET, config=replace(CARD, updated_at=None)))
    result.destination_id = destination_id("https://hosted.example/v1", None)
    assert not reuse._eligible_origin(result, TARGET)
    result.destination_id = None
    assert not reuse._eligible_origin(result, TARGET)


def test_ollama_discovery_failure_never_authorizes_a_shared_fallback():
    target = replace(TARGET, config=replace(CARD, ollama_policy={"preferences": ["other"], "fallback": "local"}))
    result = original(target)
    assert reuse._eligible_origin(result, target)
    result.correlation["automaticUnverifiedFallback"] = True
    assert not reuse._eligible_origin(result, target)
    del result.correlation["automaticUnverifiedFallback"]
    assert not reuse._eligible_origin(result, target)


@pytest.mark.parametrize(
    "changed",
    [{"automatic": False}, {"attempts": 1}, {"status": "processing"}, {"correlation": {"automaticRoute": "pinned"}}],
)
async def test_no_cache_selection_on_manual_or_started_work(changed):
    values = {"status": "pending", "attempts": 0, "automatic": True, "correlation": {}}
    assert await reuse.reusable(None, Job(**(values | changed)), (TARGET,)) is None
