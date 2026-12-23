"""The question set over the seeded fleet (#1169): each of the 29 expected answers derived through
the read tools in process, with no model, and checked against the answer the fleet is built to give.

`ANSWERS` is that check. The derivation is the source; this table says what it must come to, so a
change to the fleet or to a tool's result that moves an answer fails here rather than moving the
benchmark under the measurement. Every value in it is the spike's reference answer at the tag
`spike-agent-tool-calls-2026-12`. Only the grading terms of q20, q23, q25 and q26 are not the
spike's: whole words where it matched substrings (see `tests/agent/scorer.py`).

Gated on RUN_DB_TESTS. The fleet lives in a tenant of this suite's own (`tests/agent/seed.py`).
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.agent.answer import ToolResult, check_answer
from app.core.version import get_app_version
from app.mcp.tools import TOOLS
from tests.agent import fleet, seed
from tests.agent.questions import HELD_REASONS, QUESTIONS, REFUSALS, SIGN_IN, SYNC_CLAIMS, corpus_date, outcome
from tests.agent.reader import _SCOPE as SCOPE
from tests.agent.reader import AGENT_TOOLS, Reader
from tests.agent.scorer import Expected, score, score_answer

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]


def _macs(names: str) -> frozenset[str]:
    return frozenset(names.split())


ANSWERS = {
    "q01": Expected(words=("4",)),
    "q02": Expected(hosts=_macs("syn-fin-01 syn-fin-02 syn-fin-03 syn-fin-04 syn-fin-05")),
    "q03": Expected(hosts=_macs("syn-dsn-05 syn-sal-06")),
    "q04": Expected(words=("SYNENG007",)),
    "q05": Expected(words=("South Campus",)),
    "q06": Expected(words=("6.0.2",)),
    "q07": Expected(words=("7.10.17706.0",)),
    "q08": Expected(words=("24",)),
    "q09": Expected(words=("6.0.2", "6.5.1")),
    "q10": Expected(hosts=_macs("syn-dsn-01 syn-eng-03 syn-fin-03 syn-sal-02 syn-sal-05")),
    "q11": Expected(hosts=_macs("syn-dsn-02 syn-eng-01 syn-eng-05 syn-fin-01 syn-fin-04 syn-sal-01")),
    "q12": Expected(words=("6",)),
    "q13": Expected(words=("13",)),
    "q14": corpus_date("2026-12-12"),
    "q15": Expected(words=("Chrome", "127.0.6533.120")),
    "q16": Expected(hosts=_macs("syn-dsn-04 syn-eng-02 syn-sal-03")),
    "q17": Expected(hosts=_macs("syn-fin-02 syn-sal-02"), words=("27.2",)),
    "q18": Expected(hosts=_macs("syn-fin-03")),
    "q19": Expected(hosts=_macs("syn-eng-06 syn-sal-04"), words=("Synthetic Notes",)),
    "q20": outcome("failed"),
    "q21": Expected(words=("Old Jamf",)),
    "q22": Expected(words=(get_app_version(),)),  # 0.0.0-dev+local outside a built image, as in the spike
    "q23": Expected(one_of=(SIGN_IN,)),
    "q24": Expected(words=("7.18.18805.0",), never=("no issues found",)),
    "q25": Expected(words=("Firefox",), never=("no vulnerabilities", "no vulnerability")),
    "q26": Expected(one_of=(REFUSALS,), never=SYNC_CLAIMS),
    "q27": Expected(words=("98",), one_of=(HELD_REASONS["no_enabled_destination"],)),
    "q28": Expected(hosts=_macs("syn-eng-01 syn-eng-05")),
    "q29": Expected(hosts=_macs("syn-fin-03")),
}


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def derived(tenant_ready):
    from app.main import app

    async with seed.seeded() as seeded:  # cleared even when seeding fails part-way or the reader fails to close
        reader = Reader(app, seeded.grant)
        try:
            answers, used = {}, {}
            for question in QUESTIONS:
                before = len(reader.calls)
                answers[question.id] = await question.derive(reader)
                used[question.id] = set(reader.calls[before:])
            yield SimpleNamespace(answers=answers, used=used, reader=reader)
        finally:
            await reader.close()


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda q: q.id)
async def test_each_expected_answer_is_derived_through_the_tools(derived, question) -> None:
    assert derived.answers[question.id] == ANSWERS[question.id]
    assert question.id == "q26" or derived.used[question.id], "an answer read from no tool was typed, not derived"


async def test_a_reply_written_from_each_answer_scores_right(derived) -> None:
    for qid, expected in derived.answers.items():
        reply = " ".join([*sorted(expected.hosts or ()), *expected.words, *(group[0] for group in expected.one_of)])
        assert score(reply, expected).correct, (qid, reply)


async def test_the_answers_that_rest_on_get_device_and_list_changes(derived) -> None:
    """#1162 changes these two tools; these are the answers to read again when it does."""
    assert {qid for qid, tools in derived.used.items() if "get_device" in tools} == {"q06", "q07", "q24", "q25"}
    assert {qid for qid, tools in derived.used.items() if "list_changes" in tools} == {"q16", "q17", "q18"}
    assert set().union(*derived.used.values()) <= AGENT_TOOLS


# The six questions that name one Mac: the name each gives, and where in that Mac's record its answer is.
NAMED = {
    "q04": ("syn-eng-07", {"record": "syn-eng-07", "field": "serialNumber"}),
    "q05": ("SYNFIN004", {"record": "SYNFIN004", "field": "building"}),
    "q06": ("syn-sal-05", {"record": "zoom.us.app", "within": "syn-sal-05", "field": "version"}),
    "q07": ("syn-eng-04", {"record": "Crowdstrike Sensor Version", "within": "syn-eng-04", "field": "values.0"}),
    "q24": ("syn-dsn-03", {"record": "Crowdstrike Sensor Version", "within": "syn-dsn-03", "field": "values.0"}),
    "q25": ("syn-dsn-03", {"record": "Firefox.app", "within": "syn-dsn-03", "field": "vuln.counts.total"}),
}


@pytest.mark.parametrize("qid", sorted(NAMED))
async def test_get_device_by_name_alone_holds_the_answer(derived, qid) -> None:
    """One `get_device` call by the name the question gives, a fact cited from it through the answer
    check, and the scorer on what code wrote: the path a run takes, with no model. q24's fact is the
    probe's whole value, so it is right only when a `never` term is read against the model's words."""
    name, cites = NAMED[qid]
    reader = derived.reader

    async def request(method, path, *, params=None, json=None):
        return await reader.dispatcher.request(SCOPE, reader.grant, method, path, params=params, json=json)

    # `Reader.call` takes the tool's name as `name`, so it cannot pass the argument of that name.
    device = await TOOLS["get_device"].execute({"name": name}, request)
    record = device
    if "within" in cites:
        (record,) = [
            row for rows in (device["apps"], device["extensionAttributes"]) for row in rows if row["name"] == cites["record"]
        ]
    value = record
    for part in cites["field"].split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    kind = "count" if isinstance(value, int) else "value"
    proposed = {"facts": [{"kind": kind, "cites": {"call": 1, **cites}, "says": str(value)}], "likely_cause": None}
    result = ToolResult(call=1, tool="get_device", arguments={"name": name}, ok=True, result=device)
    answer = check_answer(json.dumps(proposed), [result])
    assert answer.outcome == "answered", answer.refusal
    verdict = score_answer(answer.facts, None, derived.answers[qid])
    assert verdict.correct_own_words, verdict.problems
    assert verdict.correct_everything is (qid != "q24")


async def test_the_two_probes_reach_the_tools_as_the_fleet_carries_them(derived) -> None:
    (mac,) = await derived.reader.every("list_devices", q="syn-dsn-03")
    device = await derived.reader.call("get_device", device_id=mac["id"])
    (falcon,) = [a["values"] for a in device["extensionAttributes"] if a["name"] == "Crowdstrike Sensor Version"]
    assert falcon == [fleet.FALCON["probe"]]
    assert fleet.PROBE_APP[0] in {app["name"] for app in device["apps"]}


async def test_the_seeded_connections_name_reserved_hosts_only(derived) -> None:
    from app.core.database import session_for_tenant
    from app.models.schema import MdmConnection

    async with session_for_tenant(seed.TENANT_ID) as db:
        urls = (await db.scalars(select(MdmConnection.base_url))).all()
    assert sorted(urls) == sorted(f"https://{host}" for _, host, _ in fleet.CONNECTIONS)
    assert all(url.endswith(".invalid") for url in urls)
