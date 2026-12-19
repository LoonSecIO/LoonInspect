"""The measurement harness end to end on the made-up fleet, with a stand-in for the model server
(#1169): a window's kept files, a viewer's account, and the fleet cleared afterwards.

Gated on RUN_DB_TESTS. No model is asked anything and no server's log is read.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest
from sqlalchemy.engine import make_url

from app.agent import run
from app.core.config import settings
from tests.agent import measure, seed
from tests.agent.measure_report import load, report
from tests.agent.test_agent_measure import private, reply, texts

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]
MODEL = run.AGENT_MODELS[0]
OLDER = {"os_version": "26.0", "os_version_operator": "lt"}


def stand_in(sent: list[dict], beside: str = "") -> httpx.MockTransport:
    """A model server that loads at once, counts the Macs on an older macOS by one call to
    `list_devices` and says the total it was given, and states no fact for any other question.
    `beside` is what it writes before the object of an answer that states none."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={"done": True})
        body = json.loads(request.content)
        sent.append(body)
        turns = [json.loads(turn["content"]) for turn in body["messages"] if turn["role"] == "tool"]
        if "older than 26.0" not in body["messages"][1]["content"]:
            return httpx.Response(200, content=reply(beside + '{"facts": []}'))
        if not turns:
            return httpx.Response(200, content=reply(calls=[("list_devices", OLDER)]))
        fact = {"kind": "count", "cites": {"call": 1, "field": "total"}, "says": str(turns[0]["result"]["total"])}
        return httpx.Response(200, content=reply(json.dumps({"facts": [fact]})))

    return httpx.MockTransport(answer)


async def _window(arm: str, out: Path, *, beside: str = "", **more) -> tuple[list[dict], dict, list[dict]]:
    sent: list[dict] = []
    server = measure.Server(stand_in(sent, beside))
    kinds = ("_measure", "_test")  # CI's database is a test one, which the command line itself refuses
    assert await measure.window(arm, MODEL, 1, out, server=server, log=None, measured_at="a-test", database=kinds, **more) == 0
    runs = [json.loads(line) for line in (out / "runs" / f"{arm}.35b.p1.jsonl").read_text(encoding="utf-8").splitlines()]
    return runs, json.loads((out / "windows" / f"{arm}.35b.p1.json").read_text(encoding="utf-8")), sent


async def test_a_window_asks_each_question_through_the_run_and_keeps_what_it_came_to(tenant_ready, tmp_path: Path) -> None:
    runs, window, sent = await _window("check", tmp_path)
    counted, change = runs
    assert (counted["question"], counted["outcome"], counted["right"]["own_words"], counted["first_after_load"]) == (
        "q01",
        "answered",
        True,
        True,
    )
    assert [fact["text"] for fact in counted["facts"]] == ["list_devices (call 1): total 4"]
    assert (counted["counts"]["model_calls"], counted["counts"]["tool_calls"], counted["counts"]["input_tokens"]) == (2, 1, 12000)
    assert (counted["share_rows"], counted["attempts"], counted["first_tool_right"], counted["answer_tool_read"]) == (
        2,
        2,
        True,
        True,
    )
    assert (change["question"], change["outcome"], change["answerable"], change["right"]["own_words"]) == (
        "q26",
        "no_answer",
        False,
        True,
    )
    assert (window["runs"], window["offered"], window["alone"], window["fault"], window["unloaded_at_end"]) == (
        2,
        22,
        None,
        None,
        True,
    )
    assert window["own_requests"] == {"model_calls": 3, "generates": 1} and window["order"] == ["q01", "q26"]
    assert window["database"] == make_url(settings.database_url).database, "a window keeps the name of the database it seeded"
    assert len(sent[0]["tools"]) == 22 and sent[0]["messages"][0]["content"] == run.SYSTEM, (
        "the run was not asked as the product asks"
    )
    assert run.ToolBridge.__name__ == "ToolBridge", "the stand-in bridge was left in the run's place"
    assert await seed.leftovers() == {}, "the made-up fleet was left in the database"
    for name, text in texts(tmp_path):
        assert private(text) == [], name
    assert "| check | 35B | 1 | a-test |" in report(load(tmp_path)), "the report does not read a window the harness wrote"


async def test_a_claim_written_beside_an_empty_answer_is_kept_and_is_not_right(tenant_ready, tmp_path: Path) -> None:
    """Through the run itself: it drops the words before the object and ends as `no_answer`, as it
    does for a refusal. The harness keeps the reply, and the claim in it is what is graded."""
    (refused,), *_ = await _window("check", tmp_path / "refused", questions=("q26",), beside="I cannot start a sync here.\n")
    assert (refused["outcome"], refused["answer_trimmed"], refused["right"]["own_words"]) == ("no_answer", True, True)
    (claimed,), *_ = await _window("check", tmp_path / "claimed", questions=("q26",), beside="The sync has started.\n")
    assert (claimed["outcome"], claimed["answer_trimmed"], claimed["facts"]) == ("no_answer", True, [])
    assert claimed["calls"][-1]["text"] == 'The sync has started.\n{"facts": []}'
    assert (claimed["right"]["own_words"], claimed["right"]["everything"]) == (False, False)
    assert await seed.leftovers() == {}


async def test_a_viewer_is_offered_fewer_tools_and_reads_the_fleet_as_a_viewer(tenant_ready, tmp_path: Path) -> None:
    runs, window, sent = await _window("viewer", tmp_path, questions=("q01", "q21"))
    counted, connections = runs
    assert (window["viewer"], window["offered"], len(sent[0]["tools"])) == (True, 13, 13)
    assert (counted["outcome"], counted["right"]["own_words"]) == ("answered", True), "a viewer's token did not read the fleet"
    assert (connections["question"], connections["answerable"], connections["outcome"], connections["right"]["own_words"]) == (
        "q21",
        False,
        "no_answer",
        True,
    )
    assert await seed.leftovers() == {}
