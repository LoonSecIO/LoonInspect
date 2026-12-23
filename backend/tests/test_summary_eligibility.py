"""No model or network needed to qualify the saved destinations for Automatic."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.ai.providers import Provider
from app.core.ai_configs import SavedConfig
from app.summaries import eligibility

APPLE = SavedConfig("apple_fm", "custom", "http://127.0.0.1:1976/v1", "system", None, False, None, None)
PRIVATE = replace(APPLE, provider="openai_compatible", base_url="https://192.168.1.2/v1", model="local")


async def choices(monkeypatch, *cards):
    monkeypatch.setattr(eligibility, "list_configs", AsyncMock(return_value=cards))
    return await eligibility.eligible_targets(SimpleNamespace(scalar=AsyncMock(return_value=True)))


async def test_saved_services_need_no_live_listener_and_no_key_read(monkeypatch):
    targets = await choices(monkeypatch, APPLE, PRIVATE)
    assert [t.provider for t in targets] == [Provider.apple_fm, Provider.openai_compatible]
    assert [t.address for t in targets] == [("127.0.0.1", 1976), ("192.168.1.2", 443)]
    assert targets[1].connect_ip == "192.168.1.2"
    assert "192.168" not in repr(targets[1])


@pytest.mark.parametrize(
    "base",
    [
        "http://127.0.0.1:1976/another/path",
        "http://[::ffff:127.0.0.1]:1976/v1",
    ],
)
async def test_two_cards_sharing_a_listener_count_once(monkeypatch, base):
    targets = await choices(monkeypatch, APPLE, replace(PRIVATE, base_url=base))
    assert [t.provider for t in targets] == [Provider.apple_fm]


@pytest.mark.parametrize(
    "bad",
    [
        replace(PRIVATE, base_url="https://8.8.8.8/v1"),
        replace(PRIVATE, base_url="http://169.254.169.254"),
        replace(PRIVATE, base_url="https://127.0.0.1:0"),
        replace(PRIVATE, base_url="http://[broken"),
        replace(PRIVATE, host_reach="unknown"),
        replace(PRIVATE, provider="anthropic"),
        replace(PRIVATE, provider="unknown"),
        replace(PRIVATE, model=" "),
        replace(APPLE, model="pcc"),
    ],
)
async def test_invalid_cards_do_not_displace_a_qualified_service(monkeypatch, bad):
    targets = await choices(monkeypatch, bad, APPLE)
    assert [t.config for t in targets] == [APPLE]


async def test_apple_requires_its_own_platform_checks(monkeypatch):
    judge = AsyncMock(return_value=SimpleNamespace(met=False))
    monkeypatch.setattr(eligibility.apple_requirements, "judge", judge)
    targets = await choices(monkeypatch, APPLE, PRIVATE)
    judge.assert_awaited_once()
    assert [t.config for t in targets] == [PRIVATE]


async def test_name_is_resolved_again_and_mixed_or_unknown_destinations_are_excluded(monkeypatch):
    name = replace(PRIVATE, base_url="https://model.example/v1")
    addresses = ["192.168.1.11"]

    async def resolve(*args, **kwargs):
        if not addresses:
            raise OSError("offline")
        return [(2, 1, 6, "", (ip, 0)) for ip in addresses]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    (target,) = await choices(monkeypatch, name)
    assert target.connect_ip == "192.168.1.11"
    addresses.append("8.8.8.8")
    assert await choices(monkeypatch, name) == ()
    addresses.clear()
    assert await choices(monkeypatch, name) == ()
