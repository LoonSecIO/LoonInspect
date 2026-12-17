"""The walk routes share a single result for each matching input, even on a cold read."""

from __future__ import annotations

import asyncio
import threading

import pytest

from app.core import patch_policy_timelines as timelines
from app.core import patch_policy_views as views
from app.core import patch_policy_walk as walk
from app.core import patch_policy_work as work
from tests.test_patch_policy_timelines import mozilla_document


@pytest.fixture(autouse=True)
def cold():
    views.reset_for_tests()
    yield
    views.reset_for_tests()


async def test_matching_cold_reads_compute_once(monkeypatch) -> None:
    document = mozilla_document()
    timeline = timelines.public(document, "firefox", "firefox/release")
    calls = []

    def calculate(*args, **kwargs):
        calls.append(1)
        return {"calls": len(calls)}

    monkeypatch.setattr(walk, "walk", calculate)

    def read():
        return views._walked(document, app="firefox", track="firefox/release", timeline=timeline, years=2)

    first, second = await asyncio.gather(read(), read())
    assert first is second and len(calls) == 1


async def _read(cache, owner, key, calculate):
    token = work.reader.set(owner)
    try:
        return await cache.read(key, calculate)
    finally:
        work.reader.reset(token)


async def test_cancellation_leaves_the_job_running_for_other_readers_and_reserves_its_slot() -> None:
    walks = work.Cache(8, 1024)
    windows = work.Cache(8, 1024)
    loop = asyncio.get_running_loop()
    finish = threading.Event()
    started = [asyncio.Event(), asyncio.Event()]

    def hold(slot):
        def calculate(check):
            loop.call_soon_threadsafe(started[slot].set)
            assert finish.wait(timeout=5)
            return {"slot": slot}

        return calculate

    def unexpected(check):
        pytest.fail("A duplicate or over-budget calculation started")

    first = asyncio.create_task(_read(walks, "one", "target", hold(0)))
    try:
        await asyncio.wait_for(started[0].wait(), timeout=3)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        with pytest.raises(work.Unavailable, match="busy"):
            await _read(windows, "one", "other", unexpected)
        second = asyncio.create_task(_read(windows, "two", "target", hold(1)))
        await asyncio.wait_for(started[1].wait(), timeout=3)
        with pytest.raises(work.Unavailable, match="busy"):
            await _read(windows, "three", "third", unexpected)
        joined = asyncio.create_task(_read(walks, "three", "target", unexpected))
        await asyncio.sleep(0)
        assert not joined.done()
    finally:
        finish.set()
    assert await joined == {"slot": 0}
    assert await second == {"slot": 1}
    assert await _read(windows, "one", "other", lambda _: {"ok": True}) == {"ok": True}


async def test_deadline_is_shared_and_late_work_is_not_cached(monkeypatch) -> None:
    cache = work.Cache(8, 1024)
    finish = threading.Event()
    started = asyncio.Event()
    loop = asyncio.get_running_loop()

    def slow(check):
        loop.call_soon_threadsafe(started.set)
        assert finish.wait(timeout=5)
        check()
        return {"late": True}

    now = 0
    monkeypatch.setattr(work, "monotonic", lambda: now)
    request = asyncio.create_task(_read(cache, "one", "target", slow))
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        running = work._jobs[cache, "target"].future
        now += work.SECONDS
        with pytest.raises(work.Unavailable, match="too long"):
            await _read(cache, "two", "target", slow)
        with pytest.raises(work.Unavailable, match="busy"):
            await _read(cache, "one", "other", slow)
    finally:
        finish.set()
    with pytest.raises(work.Unavailable, match="too long"):
        await request
    assert running.done()
    assert len(cache) == 0
    assert await _read(cache, "one", "target", lambda _: {}) == {}


async def test_only_input_refusals_are_remembered_and_each_waiter_gets_a_new_exception() -> None:
    cache = work.Cache(8, 4096)

    def refuse(check):
        raise walk.WalkRefused("no_dates", "No dates", {"reason": "test"})

    def broken(check):
        raise ValueError("incomplete")

    with pytest.raises(ValueError, match="incomplete"):
        await cache.read("key", broken)
    with pytest.raises(walk.WalkRefused) as first:
        await cache.read("key", refuse)
    with pytest.raises(walk.WalkRefused) as second:
        await cache.read("key", broken)
    assert first.value is not second.value
    assert second.value.detail == first.value.detail == {"reason": "test"}


async def test_budget_evicts_the_least_recent_and_skips_oversized_results() -> None:
    small = {"days": [1, 2, 3]}
    charge = work._size(small)
    cache = work.Cache(8, 2 * charge)
    for key in ("a", "b", "a", "c"):
        await cache.read(key, lambda _: small)
    assert list(cache.values) == ["a", "c"] and cache.used == 2 * charge
    big = {"text": "x" * (3 * charge)}
    assert await cache.read("b", lambda _: big) == big
    assert list(cache.values) == ["a", "c"] and cache.used == 2 * charge


def test_a_walk_can_stop_between_stops() -> None:
    document = mozilla_document()
    timeline = timelines.public(document, "firefox", "firefox/release")
    seen = []

    def checkpoint():
        seen.append(1)
        if len(seen) == 2:
            raise work.Unavailable("over time")

    with pytest.raises(work.Unavailable, match="over time"):
        walk.walk(document, app="firefox", track="firefox/release", timeline=timeline.walk_input(), checkpoint=checkpoint)
