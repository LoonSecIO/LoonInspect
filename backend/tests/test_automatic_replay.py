"""Deterministic device-summary release checks with no model or database (#1241)."""

import asyncio
import json
from dataclasses import replace

import httpx
import pytest

from app.ai import adapters
from app.ai.providers import Wire
from app.summaries.evidence import compact, compare, digest, prompt
from tests.test_inventory_summary import snapshot


def observations(count, at, *, baseline=False, macs="mac", again=False):
    """One change on each of `count` Macs. The same `count` on differently named `macs` is the same evidence."""
    return [
        {
            **snapshot(version="1" if baseline else f"{3 if again else 2}.{index}"),
            "event": "device.inventory",
            "occurredAt": at.isoformat(),
            "deviceMeta": {"connectionID": 1, "jamfProID": f"{macs}-{index}", "eventID": f"{macs}-{index}-{baseline}-{again}"},
        }
        for index in range(1, count + 1)
    ]


def test_500_distinct_prompts_and_a_repeat_that_adds_no_changes():
    from datetime import UTC, datetime

    at = datetime(2026, 12, 1, tzinfo=UTC)
    baseline = compact(snapshot())
    evidence, prompts = set(), set()
    for event in observations(500, at):
        current = compact(event)
        delta = compare(baseline, current)
        assert delta["kind"] == "changed"
        evidence.add(digest(delta))
        prompts.add(prompt(delta, ""))
        assert compare(current, current)["kind"] == "unchanged"
    assert len(evidence) == len(prompts) == 500


@pytest.mark.parametrize("serial", [False, True], ids=["compatible", "apple"])
async def test_interactive_request_takes_the_next_slot_before_the_queued_batch(serial):
    # Hold a call in flight. Even with summaries already queued, a person using
    # the tools path gets the next slot. This is an ordering test, not a speed test.
    started, resume = asyncio.Event(), asyncio.Event()
    sequence = []

    async def answer(request):
        sequence.append(json.loads(request.content)["messages"][-1]["content"])
        if len(sequence) == 1:
            started.set()
            await resume.wait()
        return httpx.Response(200, json={"choices": [{"message": {"content": "Done."}, "finish_reason": "stop"}]})

    transport = httpx.MockTransport(answer)
    base = "http://127.0.0.1:1976/v1"
    summary = adapters.CompletionRequest(base, "system", "first", serial=serial, background=True)
    person = adapters.ToolsRequest(base, "system", (adapters.ChatTurn("user", "human"),), (), serial=serial)
    wire = Wire.openai_chat
    async with asyncio.timeout(5), adapters._wire_slots(), asyncio.TaskGroup() as pool:
        pool.create_task(adapters.complete(wire, summary, transport=transport))
        await started.wait()
        for index in range(8):
            pool.create_task(adapters.complete(wire, replace(summary, prompt=str(index)), transport=transport))
        await asyncio.sleep(0)
        pool.create_task(adapters.complete_with_tools(wire, person, transport=transport))
        await asyncio.sleep(0)
        assert sequence == ["first"]
        resume.set()
    assert sequence[:2] == ["first", "human"]
    assert sorted(sequence[2:]) == [str(index) for index in range(8)]
