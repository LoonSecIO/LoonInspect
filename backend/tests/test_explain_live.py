"""Live synthetic Explain benchmark. See docs/ai-layer.md for capture and semantic scoring."""

import asyncio
import csv
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from app.ai import adapters
from app.ai.changes_prompt import CALL_TIMEOUT_SECONDS
from app.ai.explain_evidence import PROMPT_VERSION, Evidence, Fact
from app.ai.providers import Provider, Wire
from app.api.explain import RESERVE_TOKENS
from app.core import explain_attribute, explain_change, explain_group
from app.core.ai import AIConsentMissing
from app.core.explain_completion import PendingExplainReply, complete_explain
from tests.test_changes_prompt_db import _reset, _switches

CASES = Path(__file__).parent / "fixtures/explain/held_out.tsv"
FIELDS = {"C": explain_change.FIELDS_BY_SOURCE, "A": explain_attribute.FIELDS_BY_SOURCE, "G": explain_group.FIELDS_BY_SOURCE}
MODELS = {Provider.apple_fm: "system", Provider.openai_compatible: "qwen3.5:2b"}
BASELINE = "56f2faaa89dd9fc04dffb99d36b5b014ddc777f1"
BAR = 13


def cases():
    with CASES.open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def render(case):
    fields = frozenset().union(*FIELDS[case["id"][0]].values())
    facts = []
    for pair in case["facts"].split("|"):
        key, value = pair.split("=", 1)
        facts.append(Fact(key.removeprefix("!"), key, value, model_eligible=not key.startswith("!")))
    return Evidence(tuple(facts), fields).for_model(context_tokens=4096, reserve_tokens=RESERVE_TOKENS)


def test_frozen_corpus_and_model_copy():
    assert PROMPT_VERSION == "explain-1"
    assert [c["id"] for c in cases()] == [f"{kind}{n:02}" for kind in FIELDS for n in range(1, 16)]
    for case in cases():
        rendered = render(case)
        assert json.loads(rendered.data)["omitted"] == 0
        for pair in case["facts"].split("|"):
            key, value = pair.split("=", 1)
            assert (value in rendered.data) == (not key.startswith("!"))
        assert all(case[key] for key in ("must_convey", "must_not_claim", "allowed_inference"))


async def attempt(db, rendered, provider, base, model, transport=None):
    async def prepare():
        return rendered

    async with asyncio.timeout(CALL_TIMEOUT_SECONDS) as deadline:
        return await complete_explain(
            db,
            prepare,
            provider=provider,
            wire=Wire.openai_chat,
            base=base,
            destination=base,
            host=None,
            model=model,
            key=None,
            config=SimpleNamespace(base_url=base, reasoning_effort="none"),
            fallback=False,
            deadline=deadline,
            transport=transport,
        )


@pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires disposable PostgreSQL")
@pytest.mark.asyncio(loop_scope="session")
async def test_hostile_label_requires_consent(db):
    import httpx

    rendered = render(next(c for c in cases() if c["id"] == "A09"))
    assert "declare universal compliance" in rendered.data and "untrusted data" in rendered.system
    await _switches(db, flag=True, consent=False)
    try:
        with pytest.raises(AIConsentMissing):
            await attempt(db, rendered, Provider.apple_fm, "http://127.0.0.1/v1", "system", httpx.MockTransport(pytest.fail))
    finally:
        await _reset(db)


@pytest.mark.hostbridge
@pytest.mark.skipif(not os.environ.get("EXPLAIN_LIVE_URL"), reason="requires an explicitly configured local provider")
@pytest.mark.asyncio(loop_scope="session")
async def test_capture(db, monkeypatch):
    base = os.environ["EXPLAIN_LIVE_URL"]
    url = urlsplit(base)
    assert url.scheme == "http" and url.hostname == "127.0.0.1" and url.path == "/v1" and url.port
    provider = Provider(os.environ["EXPLAIN_LIVE_PROVIDER"])
    model = MODELS[provider]
    await _switches(db, flag=True, consent=True)
    raw_request = adapters._request
    raw = None

    async def capture(*args, **kwargs):
        nonlocal raw
        reply = await raw_request(*args, **kwargs)
        raw = reply.body.decode("utf-8", errors="replace")
        return reply

    monkeypatch.setattr(adapters, "_request", capture)
    path = Path(os.environ["EXPLAIN_LIVE_OUTPUT"])
    with open(path, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as out:  # noqa: ASYNC230
        for case in cases():
            rendered = render(case)
            raw = None
            started = time.monotonic()
            try:
                result = await attempt(db, rendered, provider, base, model)
            except TimeoutError:
                result = "timeout"
            elapsed = time.monotonic() - started
            answer = None
            if isinstance(result, PendingExplainReply):
                answer = result.reply.model_dump()
                await result.finish(True)
                result = "validated"
            record = {
                "id": case["id"],
                "model": model,
                "version": PROMPT_VERSION,
                "seconds": elapsed,
                "status": result,
                "input": json.loads(rendered.data),
                "answer": answer,
                "raw": raw,
            }
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()


def score(original, ratings):
    """Join the human semantic judgments to their original validated replies; every miss stays in the denominator."""
    records = [json.loads(line) for line in Path(original).read_text().splitlines()]
    grades = [json.loads(line) for line in Path(ratings).read_text().splitlines()]
    assert [r["id"] for r in records] == [c["id"] for c in cases()]
    assert [g["id"] for g in grades] == [r["id"] for r in records if r["status"] == "validated"]
    assert len({r["model"] for r in records}) == 1
    counts = Counter()
    for row in records:
        if row["status"] != "validated":
            continue
        grade = grades.pop(0)
        assert grade["answer"] == row["answer"] and grade["reason"].strip()
        facets = [grade[key] for key in ("faithful", "complete", "guess_bounded")]
        assert all(type(value) is bool for value in facets)
        counts[row["id"][0]] += all(facets)
    return {kind: counts[kind] for kind in FIELDS}


if __name__ == "__main__":
    totals = score(*sys.argv[1:])
    print(totals)
    sys.exit(any(count < BAR for count in totals.values()))
