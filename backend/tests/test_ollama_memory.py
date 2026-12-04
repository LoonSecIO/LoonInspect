"""Ollama's growing runner is held to a memory limit during background summaries."""

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.ai.adapters import AdapterError, ollama_growth, unload_ollama
from app.core import ollama
from app.core.ai import AIConsentMissing

GIB = 2**30
BASE = "http://ollama.test:11434/v1"


def server(calls, *, runner="mlx", held=20 * GIB, installed=16 * GIB, name="qwen:27b", loaded_digest="sha-27b"):
    def handler(req):
        calls.append((req.method, req.url.path, json.loads(req.content) if req.content else None))
        assert req.url.host == "ollama.test" and "authorization" not in req.headers
        if req.url.path == "/api/ps":
            entry = {"name": name, "digest": loaded_digest, "runner": runner}
            return httpx.Response(200, json={"models": [entry if held is None else {**entry, "size": held}]})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": name, "digest": "sha-27b", "size": installed}]})
        assert req.url.path == "/api/generate"
        return httpx.Response(200, json={"done": True, "done_reason": "unload"})

    return httpx.MockTransport(handler)


async def test_growth_is_what_ollama_holds_past_the_installed_size_asked_once():
    calls = []
    for answered in (False, True):
        grown = await ollama_growth(BASE, "qwen:27b", answered=answered, transport=server(calls))
        assert grown == ("qwen:27b", 4 * GIB, 16 * GIB)
    assert calls == [("GET", "/api/ps", None), ("GET", "/api/tags", None), ("GET", "/api/ps", None)]


async def test_a_model_that_loads_under_its_installed_size_grows_from_the_least_it_held_after_answering():
    """Measured 2026-12-04: a 33.4 GiB model loads at 22.8 GiB. From its installed size the
    limit would not see the first 10.6 GiB it grew."""

    async def look(held, *, base=BASE, **how):
        return await ollama_growth(base, "qwen:27b", transport=server([], held=held, installed=33 * GIB), **how)

    # A look that follows no answer may be a model part-way through loading: it lowers nothing.
    assert await look(5 * GIB) == ("qwen:27b", -28 * GIB, 33 * GIB)
    assert await look(23 * GIB, answered=True) == ("qwen:27b", 0, 23 * GIB)
    assert await look(28 * GIB, answered=True) == ("qwen:27b", 5 * GIB, 23 * GIB)
    assert await look(28 * GIB) == ("qwen:27b", 5 * GIB, 23 * GIB)
    assert await look(22 * GIB, answered=True) == ("qwen:27b", 0, 22 * GIB)
    # Another Ollama holding the same weights has its own starting size.
    assert await look(28 * GIB, base="http://ollama.test:11435/v1", answered=True) == ("qwen:27b", 0, 28 * GIB)


@pytest.mark.parametrize(
    "shape,asked",
    [
        # A runner that takes its memory at load has no growth to hold down, however large its context made it.
        ({"runner": "llama", "held": 60 * GIB}, ["/api/ps"]),
        ({"runner": None}, ["/api/ps"]),
        ({"name": "another:model"}, ["/api/ps"]),
        ({"held": None}, ["/api/ps"]),
        # The installed entry is a different build of the same tag: no size to compare against.
        ({"loaded_digest": "sha-rebuilt"}, ["/api/ps", "/api/tags"]),
    ],
)
async def test_nothing_to_hold_down_has_no_growth(shape, asked):
    calls = []
    assert await ollama_growth(BASE, "qwen:27b", transport=server(calls, **shape)) is None
    assert [path for _, path, _ in calls] == asked


async def test_a_model_saved_without_a_tag_is_found_as_latest():
    assert await ollama_growth(BASE, "qwen", transport=server([], name="qwen:latest")) == ("qwen:latest", 4 * GIB, 16 * GIB)


async def test_a_reply_that_is_not_ollamas_list_is_a_named_failure():
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
    with pytest.raises(AdapterError) as refused:
        await ollama_growth(BASE, "qwen:27b", transport=transport)
    assert refused.value.kind == "malformed"


async def test_an_unload_is_ollamas_keep_alive_of_zero():
    calls = []
    await unload_ollama(BASE, "qwen:27b", transport=server(calls))
    assert calls == [("POST", "/api/generate", {"model": "qwen:27b", "keep_alive": 0, "stream": False})]


def card(**values):
    return SimpleNamespace(
        **{"provider": "openai_compatible", "service_kind": None, "ollama_policy": None, "api_key_encrypted": "k", **values}
    )


@pytest.mark.parametrize(
    "values,base,expected",
    [
        ({"service_kind": "ollama"}, "https://models.example.com/v1", True),
        ({"ollama_policy": {"preferences": []}}, "https://models.example.com/v1", True),
        ({}, "http://host.docker.internal:11434/v1", True),
        ({"service_kind": "auto"}, "http://127.0.0.1:11434/v1", True),
        ({}, "https://models.example.com/v1", False),
        ({"service_kind": "openai"}, "http://127.0.0.1:11434/v1", False),
        ({"service_kind": "compatible"}, "http://127.0.0.1:11434/v1", False),
        ({}, "http://127.0.0.1:1976/v1", False),
        ({"provider": "apple_fm"}, "http://127.0.0.1:11434/v1", False),
        ({"provider": "anthropic", "service_kind": "ollama"}, "https://api.anthropic.com", False),
    ],
)
def test_which_cards_talk_to_ollama(values, base, expected):
    assert ollama.is_ollama(card(**values), base) is expected


def test_a_pinned_cards_key_stays_on_its_own_path():
    assert ollama.sibling_key(card()) is None
    assert ollama.sibling_key(card(ollama_policy={"preferences": []})) == "k"


@pytest.fixture
def fake(monkeypatch):
    """Stand in for Ollama and the gate. ``sizes`` is what each look at the model finds, in
    order: GiB grown past a 16 GiB starting size, ``None`` for not loaded, or an error to raise.
    An empty list is not loaded."""
    seen = SimpleNamespace(looks=[], unloads=[], sizes=[])

    async def growth(base, model, **wire):
        seen.looks.append({"base": base, "model": model, **wire})
        found = seen.sizes.pop(0) if seen.sizes else None
        if isinstance(found, Exception):
            raise found
        return None if found is None else (model, int(found * GIB), 16 * GIB)

    async def unload(base, name, **wire):
        seen.unloads.append(name)

    monkeypatch.setattr(ollama, "ollama_growth", growth)
    monkeypatch.setattr(ollama, "unload_ollama", unload)
    monkeypatch.setattr(ollama, "metadata_admission", lambda db, feature, destination: (feature, destination))
    monkeypatch.setattr(ollama, "UNLOAD_POLL_SECONDS", 0)
    return seen


@pytest.fixture
def every_call(fake, monkeypatch):
    monkeypatch.setattr(ollama, "MEMORY_CHECK_EVERY", 1)
    return fake


async def call(model="qwen:27b", base=BASE):
    await ollama.hold_memory_limit(
        "db", base=base, destination="http://ollama.test:11434", host="127.0.0.1:11434", model=model, api_key=None
    )


def said(caplog):
    return [(record.levelno, record.getMessage()) for record in caplog.records]


async def test_the_check_runs_every_fifth_call_per_model(fake):
    for _ in range(4):
        await call()
        await call("other:model")
    assert fake.looks == []
    await call()
    assert fake.looks == [
        {
            "base": BASE,
            "model": "qwen:27b",
            "api_key": None,
            "host": "127.0.0.1:11434",
            "transport": None,
            "admit_metadata": ("ollama_memory_limit", "http://ollama.test:11434"),
            # The model has just answered, so this look may lower its starting size.
            "answered": True,
        }
    ]
    for _ in range(5):
        await call()
    assert [look["model"] for look in fake.looks] == ["qwen:27b", "qwen:27b"]


async def test_a_limit_of_zero_never_checks(fake, monkeypatch):
    monkeypatch.setattr(ollama.deployment, "ollama_memory_growth_limit_gib", 0)
    for _ in range(10):
        await call()
    assert fake.looks == []


async def test_a_model_at_or_under_the_limit_is_left_alone(every_call, caplog):
    every_call.sizes.extend([4, 0.5, None])
    with caplog.at_level(logging.INFO, logger="app.core.ollama"):
        for _ in range(3):
            await call()
    assert every_call.unloads == [] and not caplog.records


@pytest.mark.parametrize("after", [[5, None], [0.2]], ids=["gone", "loaded afresh by a request already on its way"])
async def test_an_unload_is_said_once_ollama_confirms_it(every_call, caplog, after):
    every_call.sizes.extend([5, *after])
    with caplog.at_level(logging.INFO, logger="app.core.ollama"):
        await call()
    assert every_call.unloads == ["qwen:27b"] and every_call.sizes == []
    ((level, line),) = said(caplog)
    assert level == logging.INFO and line.startswith("Ollama model qwen:27b unloaded by LoonInspect: it had grown 5.0 GiB past")
    assert "past its starting size of 16.0 GiB, over the 4 GiB limit (OLLAMA_MEMORY_GROWTH_LIMIT_GIB)" in line
    assert "loads again on the next request" in line
    # Only the look that follows an answer may lower the starting size; the looks while it unloads may not.
    assert [look.get("answered", False) for look in every_call.looks] == [True] + [False] * len(after)


async def test_background_work_waits_while_a_model_unloads(every_call, monkeypatch):
    every_call.sizes.extend([5, None])
    asked, answered = asyncio.Event(), asyncio.Event()

    async def unload(base, name, **wire):
        asked.set()
        await answered.wait()

    monkeypatch.setattr(ollama, "unload_ollama", unload)
    await asyncio.wait_for(ollama.unload_finished(), 1)
    holding = asyncio.create_task(call())
    await asked.wait()
    waiting = asyncio.create_task(ollama.unload_finished())
    # The other drain's call finishing meanwhile neither looks again nor asks twice.
    await call()
    await asyncio.sleep(0)
    assert not waiting.done() and len(every_call.looks) == 1
    answered.set()
    await asyncio.wait_for(asyncio.gather(holding, waiting), 1)


async def test_a_model_something_else_keeps_busy_is_said_once_and_work_resumes(every_call, monkeypatch, caplog):
    monkeypatch.setattr(ollama, "UNLOAD_WAIT_SECONDS", 0)
    every_call.sizes.extend([6, 6, 6, 6, 1, 6, 6])
    with caplog.at_level(logging.INFO, logger="app.core.ollama"):
        for _ in range(4):
            await call()
            await asyncio.wait_for(ollama.unload_finished(), 1)
    # Twice over the limit and still loaded is one line; back under it, the next time is said again.
    assert [level for level, _ in said(caplog)] == [logging.WARNING, logging.WARNING] and len(every_call.unloads) == 3
    line = said(caplog)[0][1]
    assert line.startswith(
        "Ollama model qwen:27b did not unload: it is 6.0 GiB past its starting size of 16.0 GiB, over the 4 GiB limit"
    )
    assert "stayed loaded for the 0 s inventory summaries paused" in line and "something else is using this model" in line
    assert "Run `ollama ps` on the Ollama host" in line and "requests to http://ollama.test:11434" in line


async def test_a_check_that_cannot_run_is_said_once_and_never_raises(every_call, caplog):
    refused = AdapterError("http_status", "The server answered HTTP 404.", status=404)
    every_call.sizes.extend([refused, refused, 1, refused, AdapterError("timeout", "no complete reply within 5 s")])
    with caplog.at_level(logging.INFO, logger="app.core.ollama"):
        for _ in range(5):
            await call()
    lines = [line for _, line in said(caplog)]
    # The standing 404 once, again after a check got through, and the timeout as its own state.
    assert len(lines) == 3 and all(level == logging.WARNING for level, _ in said(caplog))
    assert lines[0].startswith("Ollama memory limit not checked: The server answered HTTP 404. Inventory summaries continue")
    assert "http://ollama.test:11434 answers /api/ps, /api/tags and /api/generate" in lines[0]
    assert "OLLAMA_MEMORY_GROWTH_LIMIT_GIB=0" in lines[0] and "no complete reply within 5 s" in lines[2]


async def test_an_unload_ollama_refuses_lets_work_resume(every_call, monkeypatch, caplog):
    async def unload(base, name, **wire):
        raise AdapterError("http_status", "The server answered HTTP 403.", status=403)

    monkeypatch.setattr(ollama, "unload_ollama", unload)
    every_call.sizes.append(5)
    with caplog.at_level(logging.INFO, logger="app.core.ollama"):
        await call()
    await asyncio.wait_for(ollama.unload_finished(), 1)
    ((level, line),) = said(caplog)
    assert level == logging.WARNING and line.startswith("Ollama memory limit not checked: The server answered HTTP 403.")


async def test_switches_turned_off_since_the_call_end_the_check_quietly(every_call, caplog):
    every_call.sizes.append(AIConsentMissing.for_destination("ollama_memory_limit", "http://ollama.test:11434"))
    with caplog.at_level(logging.INFO, logger="app.core.ollama"):
        await call()
    assert len(every_call.looks) == 1 and not caplog.records


def test_the_step_through_routes_by_the_lines_the_log_writes():
    """docs/troubleshooting.md §37 greps for the opening the lines share and routes by their next words."""
    root = Path(__file__).resolve().parents[2]
    step_through = (root / "docs" / "troubleshooting.md").read_text().split("\n## 37. ")[1]
    code = (root / "backend/app/core/ollama.py").read_text() + (root / "backend/app/summaries/service.py").read_text()
    lines = [
        "Ollama model %s unloaded by LoonInspect",
        "Ollama model %s did not unload",
        "Ollama memory limit not checked",
        "Ollama memory limit check failed unexpectedly",
    ]
    assert 'grep "Ollama m"' in step_through and all(line.startswith("Ollama m") and line in code for line in lines)
    assert all(line.split("%s ")[-1] in step_through for line in lines)
    assert f"{ollama.UNLOAD_WAIT_SECONDS} seconds" in step_through and "every fifth summary" in step_through
    assert ollama.MEMORY_CHECK_EVERY == 5 and "**AF.**" in step_through
