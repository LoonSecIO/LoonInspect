"""The agent's run on what real models replied (#1169): every recorded run played back over the
made-up fleet with no model, and held to what it came to when it was measured.

The recording is `measured/2026-12-filevault/recorded.jsonl` (`tests/agent/replay.py` says how it is made).
It is of one prompt. When the instructions or a tool's definition change, every test here fails and
says to record again: a reply to the old prompt says nothing about a run under the new one. A run
that comes out differently for any other reason fails with `DIFFERS`, which says the same: either
the change was meant and the recording is old, or the change broke the run.

Gated on RUN_DB_TESTS. No model is asked anything.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from app.agent import run
from app.agent.bridge import offered
from tests.agent import measure, replay, seed
from tests.agent.measure_report import graded
from tests.agent.questions import QUESTIONS
from tests.agent.reader import _SCOPE as SCOPE
from tests.agent.reader import Reader

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
FOLDER = Path(__file__).parent / "measured" / "2026-12-filevault"
HEADER, RUNS = replay.load(FOLDER)
Q = {question.id: question for question in QUESTIONS}
AGAIN = (
    "The agent's instructions or its tool definitions have changed since the model replies in "
    f"{FOLDER.name}/{replay.NAME} were recorded. Record again: tests/agent/replay.py says how."
)
DIFFERS = (
    f"A run recorded in {FOLDER.name}/{replay.NAME} no longer comes out as it was measured. If the run, the answer check, "
    f"a tool, the question set or the made-up fleet was changed on purpose, record again: {replay.HOW}. If none was, the "
    "change under test broke the run."
)


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def asked(tenant_ready):
    from app.main import app

    assert replay.prompt() == HEADER["prompt"], AGAIN
    async with seed.seeded() as seeded:
        reader = Reader(app, seeded.grant)
        try:

            async def request(method, path, *, params=None, json=None):
                return await reader.dispatcher.request(SCOPE, seeded.grant, method, path, params=params, json=json)

            expected = {question.id: await question.derive(reader) for question in QUESTIONS}
            targets = {model: await measure._target(model) for model in run.AGENT_MODELS}
            yield SimpleNamespace(request=request, expected=expected, targets=targets)
        finally:
            await reader.close()


def test_the_recording_holds_both_models_and_most_of_the_questions() -> None:
    held = {(recorded["model"], recorded["question"]) for recorded in RUNS}
    assert len(held) == len(RUNS), f"a run is recorded twice. {replay.HOW}"
    for model in run.AGENT_MODELS:
        assert sum(name == model for name, _ in held) >= 20, (
            f"{model}: too few runs are recorded to say much of the run. {replay.HOW}"
        )
    assert len(RUNS) + len(HEADER["left_out"]) == len(run.AGENT_MODELS) * len(QUESTIONS), (
        f"a model or a question is in neither the recording nor its list of runs left out. {replay.HOW}"
    )


@pytest.mark.parametrize("recorded", RUNS, ids=[f"{measure.short(each['model'])}-{each['question']}" for each in RUNS])
async def test_a_recorded_run_comes_out_as_it_did_when_it_was_measured(asked, recorded: dict) -> None:
    from app.core.database import session_for_tenant

    question, expect = Q[recorded["question"]], recorded["expect"]
    model = replay.Replayed(recorded["replies"])
    wire = measure.Recording(model)
    async with session_for_tenant(seed.TENANT_ID) as db:
        done = await run.run_question(
            db, question.text, target=asked.targets[recorded["model"]], request=asked.request, permissions=None, transport=wire
        )
    answerable = bool(question.answer_tools & set(offered(None)))
    kept = measure.run_record(done, wire.calls, wire.last, question, asked.expected[question.id], answerable)
    assert (done.outcome, model.asked) == (expect["outcome"], len(recorded["replies"])), (
        f"the run's end or how often it asked the model ({done.detail}). {DIFFERS}"
    )
    assert [[entry["tool"], entry["ok"], entry["reason"]] for entry in kept["trail"]] == expect["trail"], (
        f"the tool calls. {DIFFERS}"
    )
    stated = [[fact["kind"], fact["record"], fact["field"], fact["value"]] for fact in kept["facts"]]
    assert len(stated) == len(expect["facts"]), f"how many facts the answer states. {DIFFERS}"
    # `None` in the recording stands for an id or a time, which this database handed out anew.
    assert [
        [now if then is not None else None for now, then in zip(fact, wanted, strict=True)]
        for fact, wanted in zip(stated, expect["facts"], strict=True)
    ] == expect["facts"], f"the facts. {DIFFERS}"
    assert {key: kept["counts"][key] for key in expect["counts"]} == expect["counts"], f"the counts. {DIFFERS}"
    assert graded(kept, asked.expected[question.id]) == expect["right"], f"the same answer is graded differently. {DIFFERS}"
