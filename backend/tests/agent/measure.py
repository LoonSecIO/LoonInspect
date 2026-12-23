"""Measure the agent's run on the question set, on the listed local models (#1169).

No product code and nothing pytest collects: `run_question` is called as it stands, in process, on a
throwaway Postgres holding the question set's made-up fleet, against the Ollama on this Mac. From
`backend/`:

    uv run --frozen python -m tests.agent.measure baseline      # 29 questions, both models, three passes
    uv run --frozen python -m tests.agent.measure arm <name>    # one of ARMS, beside the baseline
    uv run --frozen python -m tests.agent.measure environment   # the machine, the server, the models, the caps
    uv run --frozen python -m tests.agent.measure spike         # the spike's kept replies, graded by `score`

A window is one model, one pass of the questions and the locks its arm names, taken with `lockf` in
the order given. The model is loaded by an empty call before the first run, outside any run's clock,
and unloaded at the end, so each window starts with an empty prompt cache. A window starts only on a
quiet server: nothing loaded, and no request in Ollama's own log for ten minutes but this harness's.
It counts as alone only if that log, for the window, holds the harness's requests and no other
(`alone`); a baseline window that was not alone is kept under another name and run again. The
harness never unloads a model while the log shows a client that is not its own.

Two arms put a second client of the harness's own beside the runs (`Server.second_client`): a
made-up prompt of about 500 tokens, begun six seconds after the last or when that one ends, to the other
model or to the same one. In the same-model arm that client also asks the server, with every
`UNLOAD_EVERY`th prompt, to unload the model the runs are using, so a run there may find it gone and
wait for it to start again: that is what the arm is for. The `cold` arm unloads too, the harness
itself before each run, and only while the log shows no client but its own.

Kept under `measured/`: a JSON line for each run (`runs/`), a file for each window (`windows/`),
the expected answers, `environment.json` and `spike.json`. `measure_report.py` writes the report
from those and nothing else. A kept file holds the made-up fleet's data and the models' own words:
no request body, no header, no token, and of the machine its model, chip, memory and macOS alone.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import gzip
import hashlib
import json
import logging
import os
import platform
import re
import secrets
import subprocess
import sys
import time
import traceback
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from app.agent import run
from app.agent.answer import ToolResult, check_answer
from app.agent.bridge import TOOL_TIMEOUT_SECONDS, ToolBridge, definitions, offered
from tests.agent import seed
from tests.agent.measure_report import UNLOAD_EVERY, expected_of, graded, replies
from tests.agent.questions import QUESTIONS, Question
from tests.agent.reader import _SCOPE, Reader
from tests.agent.scorer import Expected, score, score_answer, score_trail

OLLAMA = "http://127.0.0.1:11434"
OUT = Path(__file__).parent / "measured" / "2026-12"
LOG = Path.home() / ".ollama" / "logs" / "server.log"
TUNED = frozenset("q01 q06 q07 q24 q25 q26".split())  # noqa: SIM905 — the six the instructions were tuned on
FIRST = {1: "q01", 2: "q11", 3: "q21"}  # where a pass of all of them begins: three different first runs after a load
# A window's exit codes: it did not start; it ran and was not alone. Neither is a status `lockf` gives for itself
# (75 is its lock timed out), a shell's, or Python's for a fault.
NOT_QUIET, SHARED = 20, 21
THROWAWAY = ("_measure",)  # how a database's name must end for the command line to seed and clear it
SPIKE_TAG, SPIKE_FILES = "spike-agent-tool-calls-2026-12", ("ollama-qwen4-35b-a3b.hand.jsonl", "ollama-qwen3.8-27b.hand.jsonl")
SMALL = "qwen3.8:27b-mlx"


@dataclass(frozen=True)
class Arm:
    locks: tuple[str, ...] = ("model.lock",)
    models: tuple[str, ...] = run.AGENT_MODELS
    passes: int = 1
    questions: tuple[str, ...] = ()  # all of them when empty
    rounds: int = 1  # the same pass asked again with no new load
    cold: bool = False  # the model is unloaded before each run, so its load is inside the run's clock
    beside: str | None = None  # a second client of the harness's own, asking the "other" model or the "same" one
    viewer: bool = False  # asked as an account holding the viewer role, offered that role's tools
    stand_in: bool = False  # a repeated call is answered by `Repeating`'s short block


ARMS = {
    "baseline": Arm(locks=("suite.lock", "model.lock"), passes=3),
    "shared-other": Arm(beside="other"),
    "shared-same": Arm(beside="same", models=(SMALL,)),
    "cold": Arm(questions=("q01", "q06", "q11"), passes=3, cold=True),
    "viewer": Arm(viewer=True),
    "busy": Arm(models=(SMALL,)),  # beside a database suite, started by hand and named in the window's note
    "again": Arm(rounds=2),
    "repeat-stand-in": Arm(stand_in=True, passes=3),  # on the questions named on the command line
    "check": Arm(questions=("q01", "q26"), models=run.AGENT_MODELS[:1]),  # of the harness itself; in no report
}


class Repeating(ToolBridge):
    """A stand-in, for the `repeat-stand-in` arm alone, and no proposal for the product. A call whose
    tool and arguments equal an earlier call's that returned a result is answered with a short block
    in place of the result, as a call that returned nothing, so a fact must cite the first call. The
    block's words are this arm's own."""

    def __init__(self, request, permissions=None) -> None:
        super().__init__(request, permissions)
        self._first: dict[str, int] = {}
        self._calls = 0

    async def call(self, call, *, timeout_seconds: float = TOOL_TIMEOUT_SECONDS):
        outcome = await super().call(call, timeout_seconds=timeout_seconds)
        self._calls += 1
        key = json.dumps([outcome.tool, outcome.ran], sort_keys=True)
        first = self._first.get(key)
        if not outcome.ok or first is None:
            if outcome.ok:
                self._first[key] = self._calls
            return outcome
        note = {"repeatOf": first, "note": f"This is call {first} again. Its result is above: cite call {first}."}
        block = json.dumps(note, separators=(",", ":"))
        return replace(
            outcome,
            ok=False,
            reason="repeat",
            message=note["note"],
            block=block,
            block_bytes=len(block),
            omitted=0,
            disclosure=(),
            data=note,
        )


def call_record(began: datetime, seconds: float, sent: bytes, status: int | None = None, body: bytes | None = None) -> dict:
    """One model call as a kept file holds it. Nothing of the request but its size and a short hash."""
    record: dict[str, Any] = {
        "began": began.isoformat(timespec="milliseconds"),
        "seconds": round(seconds, 3),
        "request_bytes": len(sent),
        "request_hash": hashlib.sha256(sent).hexdigest()[:16],
    }
    if body is None:
        return record | {"unanswered": True}  # the run's clock or a fault ended it before a reply
    try:
        reply = json.loads(body)
        choice = reply["choices"][0]
        message, usage = choice["message"], reply.get("usage") or {}
        calls = [
            {"id": call.get("id"), "name": call["function"]["name"], "arguments": call["function"]["arguments"]}
            for call in message.get("tool_calls") or []
        ]
        return record | {
            "status": status,
            "finish": choice.get("finish_reason"),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "text": message.get("content") or "",
            "tool_calls": calls,
        }
    except (ValueError, LookupError, TypeError, AttributeError):
        return record | {"status": status, "unread": True}


class Recording(httpx.AsyncBaseTransport):
    """The transport a run is given; `inner` does the sending. It keeps a record of each model call,
    the reply bodies, and the last request's body in memory alone, for `given`."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner, self.calls, self.replies, self.last = inner, [], [], None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        began, clock, sent = datetime.now(UTC), time.monotonic(), request.content
        try:
            reply = await self.inner.handle_async_request(request)
            body = await reply.aread()
            await reply.aclose()
        except BaseException:
            self.calls.append(call_record(began, time.monotonic() - clock, sent))
            raise
        self.last = sent
        self.replies.append(body)
        self.calls.append(call_record(began, time.monotonic() - clock, sent, reply.status_code, body))
        return httpx.Response(reply.status_code, headers={"content-type": "application/json"}, content=body, request=request)


def _ran(entry: Any) -> dict:
    try:
        return json.loads(entry.ran or "{}")
    except ValueError:  # the trail cut it at its bound
        return {}


def given(last_request: bytes | None, trail: Sequence[Any]) -> list[ToolResult]:
    """The tool results a model was given, read back from the last request's tool turns and the trail."""
    kept = {entry.call: entry for entry in trail if entry.call is not None}
    results = []
    for message in json.loads(last_request)["messages"] if last_request else []:
        if message["role"] == "tool":
            turn = json.loads(message["content"])
            entry = kept[turn["call"]]
            results.append(
                ToolResult(call=turn["call"], tool=entry.tool, arguments=_ran(entry), ok=entry.ok, result=turn["result"])
            )
    return results


def repeats(trail: Sequence[Any]) -> list[dict]:
    """Each call whose tool and arguments equal an earlier call's that returned a result."""
    first: dict[str, int] = {}
    found = []
    for entry in trail:
        if entry.call is None or entry.ran is None:
            continue
        key = json.dumps([entry.tool, _ran(entry) or entry.ran], sort_keys=True)
        if key in first:
            found.append({"call": entry.call, "of": first[key], "block_bytes": entry.block_bytes})
        elif entry.ok:
            first[key] = entry.call
    return found


def pages(results: Sequence[ToolResult]) -> dict:
    """How many lists a run was given held one page of more, for how many of those a later call
    asked the same list for a later page, and how many single records said a list inside them went on."""

    def rest(result: ToolResult) -> dict:
        return {key: value for key, value in result.arguments.items() if key not in ("page", "page_size")}

    more = asked = inside = 0
    for result in results:
        data = result.result
        if not result.ok or not isinstance(data, dict):
            continue
        inside += any(isinstance(page, dict) and page.get("hasMore") for page in (data.get("pagination") or {}).values())
        page, size, total = (data.get(key) for key in ("page", "pageSize", "total"))
        if data.get("hasMore") or (all(type(value) is int for value in (page, size, total)) and page * size < total):
            more += 1
            asked += any(
                later.tool == result.tool
                and rest(later) == rest(result)
                and later.arguments.get("page", 1) > result.arguments.get("page", 1)
                for later in results
            )
    return {"more_remained": more, "next_asked": asked, "inside_a_record": inside}


def without_refused(
    proposed: str, results: Sequence[ToolResult], expected: Expected, said: Sequence[tuple[str, bool]] = ()
) -> dict:
    """The check again on what the model was given, then with each refused fact left out in turn until it
    passes or refuses the answer whole. `agrees` is the first reason, for comparing with the run's own.
    `said` is the run's replies, read for a forbidden term as a kept run's are."""
    checked = check_answer(proposed, results)
    agrees, left_out, tool = checked.refusal.reason if checked.refusal else None, 0, None
    while checked.refusal and checked.refusal.fact:
        answer = json.loads(proposed)
        cited = answer["facts"].pop(checked.refusal.fact - 1).get("cites")
        if not left_out and isinstance(cited, dict):
            tool = next((result.tool for result in results if result.call == cited.get("call")), None)
        left_out += 1
        proposed = json.dumps(answer, ensure_ascii=False)
        checked = check_answer(proposed, results)
    verdict = score_answer(checked.facts, checked.likely_cause.text if checked.likely_cause else None, expected, said)
    passes = checked.outcome == "answered"
    return {
        "agrees": agrees,
        "tool": tool,  # of the call the first refused fact cited
        "left_out": left_out,
        "passes": passes,
        "reason": checked.refusal.reason if checked.refusal else None,
        "right": {"own_words": passes and verdict.correct_own_words, "everything": passes and verdict.correct_everything},
    }


def run_record(
    done: run.Run, calls: list[dict], last_request: bytes | None, question: Question, expected: Expected, answerable: bool
) -> dict:
    """What a kept line says of one run: what it came to, what it cost, and how it is graded."""
    answer = done.answer
    keys = {"kind", "record", "field", "value", "text", "call", "tool"}
    facts = [
        fact.model_dump(include=keys) | ({"coverage": fact.coverage} if fact.coverage else {})
        for fact in (answer.facts if answer else ())
    ]
    cause = answer.likely_cause.text if answer and answer.likely_cause else None
    verdict = score_answer(facts, cause, expected)
    made = [entry for entry in done.trail if entry.call is not None]
    trail = score_trail([(entry.tool, entry.ok) for entry in made], question.first, question.answer_tools)
    results = given(last_request, done.trail)
    record = {
        "question": question.id,
        "kind": question.kind,
        "tuned": question.id in TUNED,
        "answerable": answerable,
        "outcome": done.outcome,
        "detail": done.detail,
        "counts": asdict(done.counts),
        "calls": calls,
        "trail": [
            {key: value for key, value in asdict(entry).items() if key != "arguments" or value != entry.ran}
            for entry in done.trail
        ],
        "facts": facts,
        "likely_cause": cause,
        "refusal": answer.refusal.model_dump() if answer and answer.refusal else None,
        "answer_trimmed": done.answer_trimmed,
        "calls_left_out": done.calls_left_out,
        "problems": verdict.problems,
        "never_in_facts": verdict.never_in_facts,
        "never_in_cause": verdict.never_in_cause,
        "first_tool_right": trail.first,
        "answer_tool_read": trail.read,
        "repeats": repeats(done.trail),
        "pages": pages(results),
    }
    record["right"] = graded(record, expected)  # as the report grades it again from this line
    if record["refusal"]:
        final = next((call.get("text", "") for call in reversed(calls) if "text" in call), "")
        record["without_refused"] = without_refused(run._object_text(final)[0], results, expected, replies(record))
    return record


# --- Ollama's own log -------------------------------------------------------------------------

_GIN = re.compile(r'^\[GIN\] (\d{4}/\d\d/\d\d - \d\d:\d\d:\d\d) \|.*\|\s+([A-Z]+)\s+"([^"]+)"')
_TIMED = re.compile(r"^time=(\S+) ")
_FIELD = re.compile(r'(\w+)=("[^"]*"|\S+)')


@dataclass
class Seen:
    requests: Counter = field(default_factory=Counter)  # by path, every request that is not a GET or a HEAD
    # Each line the prompt cache wrote: a prompt's tokens, and how many were left to read. One request may write two.
    prompts: list[tuple[int, int]] = field(default_factory=list)
    starts: list[str] = field(default_factory=list)  # each model a runner was started for


def read_log(lines: Sequence[str], start: datetime, end: datetime) -> Seen:
    """What the server's log holds from `start` to `end`. A request line carries its end, to the second
    and in the server's local time, which is taken from the dated lines around it. No line holds a prompt."""
    seen, zone, start = Seen(), datetime.now().astimezone().tzinfo, start.replace(microsecond=0)
    for line in lines:
        if found := _TIMED.match(line):
            when = datetime.fromisoformat(found[1])
            zone = when.tzinfo
            if start <= when <= end:
                fields = dict(_FIELD.findall(line))
                if "prefix_cache.go" in line:
                    seen.prompts.append((int(fields["total"]), int(fields["left"])))
                elif "starting mlx runner subprocess" in line:
                    seen.starts.append(fields.get("model", ""))
        elif (found := _GIN.match(line)) and found[2] not in ("GET", "HEAD"):
            when = datetime.strptime(found[1], "%Y/%m/%d - %H:%M:%S").replace(tzinfo=zone)
            if start <= when <= end:
                seen.requests[found[3]] += 1
    return seen


def alone(
    seen: Seen, *, chats: int, generates: int, prompts: Sequence[int], unanswered: int = 0, starts: int | None = None
) -> dict:
    """Whether the log's window holds the harness's requests and no other: `chats` model calls that
    were answered, up to `unanswered` more that a run's clock cut off, `generates` loads, unloads and
    second-client prompts, the prompt sizes the replies reported, and `starts` model starts. The
    sizes are compared as sets, since the server may write one prompt's line twice."""
    problems = []
    others = Counter(seen.requests)
    logged = others.pop("/v1/chat/completions", 0)
    if not chats <= logged <= chats + unanswered:
        problems.append(f"{logged} chat requests in the log; {chats} answered here and {unanswered} cut off")
    if (logged := others.pop("/api/generate", 0)) != generates:
        problems.append(f"{logged} generate requests in the log; {generates} sent here")
    if others:
        problems.append(f"requests this harness never sends: {dict(others)}")
    theirs, ours = {total for total, _ in seen.prompts}, set(prompts)
    if ours - theirs or len(theirs - ours) > unanswered:
        problems.append(f"prompt sizes differ: {len(theirs - ours)} only in the log, {len(ours - theirs)} only here")
    if starts is not None and len(seen.starts) != starts:
        problems.append(f"{len(seen.starts)} model starts in the log; {starts} made here")
    return {
        "alone": not problems,
        "problems": problems,
        "log": {"requests": dict(seen.requests), "prompts": len(seen.prompts), "model_starts": seen.starts},
    }


def cache_read(calls: Sequence[dict], prompts: Sequence[tuple[int, int]]) -> None:
    """Beside each model call, how many of its prompt's tokens the server did not read again: the
    log's lines in order, matched to the calls by size, and of two lines for one prompt the later."""
    at = 0
    for call in calls:
        size = call.get("prompt_tokens")
        for place in range(at, len(prompts)):
            if prompts[place][0] == size:
                while place + 1 < len(prompts) and prompts[place + 1][0] == size:
                    place += 1
                call["cache_held"], at = size - prompts[place][1], place + 1
                break


# --- the server, the database and one window --------------------------------------------------


class Server:
    """The harness's own calls to Ollama beside a run's: each one counted, for `alone`."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.transport = transport or httpx.AsyncHTTPTransport()
        self.client = httpx.AsyncClient(base_url=OLLAMA, timeout=900, transport=self.transport)
        self.generates, self.prompts, self.second, self.stop = 0, [], 0, asyncio.Event()

    async def loaded(self) -> list[str]:
        return [model["name"] for model in (await self.client.get("/api/ps")).json()["models"]]

    async def generate(self, model: str, prompt: str = "", **more: Any) -> dict:
        self.generates += 1
        reply = await self.client.post("/api/generate", json={"model": model, "prompt": prompt, "stream": False, **more})
        reply.raise_for_status()
        if size := reply.json().get("prompt_eval_count"):
            self.prompts.append(size)
        return reply.json()

    async def load(self, model: str) -> float:
        clock = time.monotonic()
        await self.generate(model, keep_alive="15m")
        return round(time.monotonic() - clock, 1)

    async def unload(self, model: str) -> None:
        if model not in await self.loaded():
            return
        await self.generate(model, keep_alive=0)
        for _ in range(120):
            if model not in await self.loaded():
                return
            await asyncio.sleep(0.5)

    async def second_client(self, model: str, unload_every: int | None) -> None:
        """A made-up prompt of about 500 tokens, begun every six seconds or when the last one ends,
        until `stop`. Each begins with its own number, so the server's cache holds none of it. Every
        `unload_every`th asks the server to unload the model after it."""
        listed = " ".join(f"Mac {n} of a made-up fleet reported in." for n in range(1, 51))
        while not self.stop.is_set():
            self.second += 1
            keep = 0 if unload_every and self.second % unload_every == 0 else "15m"
            clock, prompt = time.monotonic(), f"List {self.second}. Say in one sentence what this list holds. {listed}"
            with contextlib.suppress(httpx.HTTPError):
                await self.generate(model, prompt, keep_alive=keep, options={"num_predict": 48, "temperature": 0})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stop.wait(), max(0.0, 6 - (time.monotonic() - clock)))


def guard(endings: tuple[str, ...] = THROWAWAY) -> str:
    """The fleet's seed clears its tenant and the vulnerability library, so only a throwaway database
    on this Mac: one whose name ends as `endings` says. Returns the name, which a window keeps. The
    command line takes `_measure` alone; a test of a window names its own test database's ending."""
    from sqlalchemy.engine import make_url

    from app.core.config import settings

    url = make_url(settings.database_url)
    if url.host not in ("localhost", "127.0.0.1") or not (url.database or "").endswith(endings):
        raise SystemExit(f"the harness runs only against a loopback database whose name ends in {' or '.join(endings)}")
    return url.database


def git(*words: str) -> str:
    return subprocess.run(["git", *words], capture_output=True, text=True, check=True).stdout.strip()


def head() -> str:
    """The commit measured, with a mark when a tracked file differs from it."""
    return git("rev-parse", "--short=8", "HEAD") + ("+changed" if git("status", "--porcelain", "--untracked-files=no") else "")


def order(number: int, ids: Sequence[str] = ()) -> list[str]:
    """A pass's questions in the order asked: all of them turned to begin at `FIRST`, a shorter list by one a pass."""
    ids = list(ids) or [question.id for question in QUESTIONS]
    at = ids.index(FIRST[number]) if len(ids) == len(QUESTIONS) and number in FIRST else (number - 1) % len(ids)
    return ids[at:] + ids[:at]


def short(model: str) -> str:
    return model.split(":")[1].split("-")[0]  # "35b", "27b"


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


async def _count(model: Any, *where: Any) -> int:
    from sqlalchemy import func, select

    from app.core.database import session_for_tenant

    async with session_for_tenant(seed.TENANT_ID) as db:
        return await db.scalar(select(func.count()).select_from(model).where(*where))


async def _viewer() -> tuple[str, frozenset[str]]:
    """A second made-up account holding the viewer role, and a token of that role's permissions, made
    as the seed makes its grant."""
    from app.core.bootstrap import create_account
    from app.core.database import session_for_tenant
    from app.core.permissions import ROLE_PERMISSIONS

    permissions = frozenset(str(permission) for permission in ROLE_PERMISSIONS["viewer"])
    async with session_for_tenant(seed.TENANT_ID) as db:
        account, _ = await create_account(
            db,
            email="question-set-viewer@example.com",
            display_name="Question set viewer",
            password=secrets.token_urlsafe(24),
            roles=("viewer",),
        )
        await db.commit()
        return await seed._token(db, account.id, "Question set viewer reads", sorted(permissions)), permissions


async def _target(model: str) -> run.ModelTarget:
    from app.ai.providers import Provider, Wire
    from app.core.ai_configs import save_config
    from app.core.database import session_for_tenant

    async with session_for_tenant(seed.TENANT_ID) as db:
        config = await save_config(
            db,
            Provider.openai_compatible,
            host_reach=None,
            base_url=f"{OLLAMA}/v1",
            model=model,
            reasoning_effort=None,
            api_key=None,
            clear_key=False,
            updated_by=None,
            service_label="Local Ollama",
            service_kind="ollama",
        )
        await db.commit()
    return run.ModelTarget(Provider.openai_compatible, Wire.openai_chat, f"{OLLAMA}/v1", OLLAMA, model, config=config)


async def window(
    name: str,
    model: str,
    number: int,
    out: Path,
    *,
    attempt: int = 1,
    after: datetime | None = None,
    questions: Sequence[str] = (),
    note: str | None = None,
    server: Server | None = None,
    log: Path | None = LOG,
    measured_at: str | None = None,
    raw: Path | None = None,
    database: tuple[str, ...] = THROWAWAY,
) -> int:
    """One window, as the module's docstring describes it. Returns 0, NOT_QUIET or SHARED.
    `database` is how the database's name must end (`guard`)."""
    from app.core.bootstrap import bootstrap_tenants
    from app.core.database import init_db, session_for_tenant, unscoped_session
    from app.main import app
    from app.models.schema import AIUsageAttempt, ShareLog

    arm = ARMS[name]
    seeded_in = guard(database)
    server, measured_at, began = server or Server(), measured_at or head(), datetime.now(UTC)

    def lines() -> list[str]:
        return log.read_text(errors="replace").splitlines() if log else []

    since = max(began - timedelta(minutes=10), (after or began - timedelta(days=1)) + timedelta(seconds=1))
    if (held := await server.loaded()) or read_log(lines(), since, began).requests:
        print(f"not started, the server is not quiet: loaded {held}, or requests since {since:%H:%M:%S}Z", flush=True)
        await server.client.aclose()
        return NOT_QUIET

    records: list[dict] = []
    wires: list[Recording] = []

    async def verdict() -> dict:
        if log is None:
            return {"alone": None, "problems": ["no log was read"]}
        await asyncio.sleep(1.5)  # a request's line is written as it ends
        calls = [call for wire in wires for call in wire.calls]
        cut = sum("unanswered" in call for call in calls)
        prompts = [call["prompt_tokens"] for call in calls if call.get("prompt_tokens")] + server.prompts
        starts = None if arm.cold or arm.beside else 1
        seen = read_log(lines(), began, datetime.now(UTC))
        cache_read([call for call in calls if "unanswered" not in call], seen.prompts)
        return alone(seen, chats=len(calls) - cut, generates=server.generates, prompts=prompts, unanswered=cut, starts=starts)

    async def unload(*models: str) -> bool:
        """Only while the log shows no other client: a model another program may be using is left loaded."""
        mine = (await verdict())["alone"] is not False
        for each in models if mine else ():
            await server.unload(each)
        return mine

    await init_db()
    async with unscoped_session() as db:
        await bootstrap_tenants(db)
    ids, by_id, other = (
        order(number, questions or arm.questions),
        {q.id: q for q in QUESTIONS},
        next(m for m in run.AGENT_MODELS if m != model),
    )
    load_seconds, second, permissions, found, fault = None, None, None, {}, None
    unload_every = UNLOAD_EVERY if arm.beside == "same" else None
    async with seed.seeded() as seeded:
        operator = Reader(app, seeded.grant)
        try:
            expected = {question.id: await question.derive(operator) for question in QUESTIONS}
            kept = out / "expected.json"
            if not kept.exists():
                write(kept, {qid: answer.as_dict() for qid, answer in expected.items()})
            if {qid: expected_of(answer) for qid, answer in json.loads(kept.read_text(encoding="utf-8")).items()} != expected:
                raise SystemExit(f"the fleet's expected answers differ from {kept}: nothing was asked")
            grant = seeded.grant
            if arm.viewer:
                grant, permissions = await _viewer()

            async def request(method, path, *, params=None, json=None):
                return await operator.dispatcher.request(_SCOPE, grant, method, path, params=params, json=json)

            target, can = await _target(model), set(offered(permissions))
            run.ToolBridge = Repeating if arm.stand_in else ToolBridge
            if arm.beside == "other":
                await server.load(other)
            if not arm.cold:
                load_seconds = await server.load(model)
            if arm.beside:
                second = asyncio.create_task(server.second_client(other if arm.beside == "other" else model, unload_every))
            for turn, (place, qid) in ((turn, each) for turn in range(1, arm.rounds + 1) for each in enumerate(ids, start=1)):
                try:
                    question = by_id[qid]
                    if arm.cold and not await unload(model):
                        raise RuntimeError("another client is on the server: the cold arm stops, and unloads nothing")
                    wire = Recording(server.transport)
                    wires.append(wire)
                    mac = {"started": datetime.now(UTC).isoformat(timespec="seconds"), "load1": round(os.getloadavg()[0], 2)}
                    logged = await _count(ShareLog)
                    async with session_for_tenant(seed.TENANT_ID) as db:
                        done = await run.run_question(
                            db, question.text, target=target, request=request, permissions=permissions, transport=wire
                        )
                    answerable = bool(question.answer_tools & can)
                    record = {
                        "arm": name,
                        "model": model,
                        "pass": number,
                        "round": turn,
                        "place": place,
                        "first_after_load": arm.cold or (turn == 1 and place == 1),
                        "head": measured_at,
                        **mac,
                        **run_record(done, wire.calls, wire.last, question, expected[qid], answerable),
                        "share_rows": await _count(ShareLog) - logged,
                        "attempts": await _count(AIUsageAttempt, AIUsageAttempt.work_id == done.id),
                    }
                    records.append(record)
                    c = done.counts
                    print(
                        f"{name} {short(model)} p{number}.{turn} {place:>2} {qid} {done.outcome:<15} "
                        f"right={record['right']['own_words']!s:<5} "
                        f"model calls {c.model_calls} tool calls {c.tool_calls} tokens {c.input_tokens:>6} {c.seconds:5.1f} s",
                        flush=True,
                    )
                except Exception as exc:
                    # A fault of the product's or of this file's: what was measured is kept, and the window says so.
                    fault = type(exc).__name__
                    traceback.print_exc()
                    break
        finally:
            run.ToolBridge = ToolBridge
            if second:
                server.stop.set()
                await second
            found = await verdict()
            # As the log was read: the unload below is one more request of the harness's own.
            own = {"model_calls": sum(len(w.calls) for w in wires), "generates": server.generates}
            ended = datetime.now(UTC)
            unloaded = await unload(*([model, other] if arm.beside == "other" else [model]))
            left_at = datetime.now(UTC)
            await operator.close()
            await server.client.aclose()

    shared = name == "baseline" and found["alone"] is False
    label = f"{name}-shared" if shared else name
    stem = f"{label}.{short(model)}.p{number}" + (f".a{attempt}" if shared else "")
    for record in records:
        record["arm"] = label
    (out / "runs").mkdir(parents=True, exist_ok=True)
    (out / "runs" / f"{stem}.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records), encoding="utf-8"
    )
    write(
        out / "windows" / f"{stem}.json",
        {
            "arm": label,
            "model": model,
            "pass": number,
            "attempt": attempt,
            "head": measured_at,
            "note": note,
            "began": began.isoformat(timespec="seconds"),
            "ended": ended.isoformat(timespec="seconds"),
            "load_seconds": load_seconds,
            "order": ids,
            "rounds": arm.rounds,
            "locks": list(arm.locks),
            "offered": len(can),
            "viewer": arm.viewer,
            "runs": len(records),
            "database": seeded_in,  # its name alone: never the address, the account or the password
            "second_client": (
                {"asked": arm.beside, "prompts": server.second, "unload_every": unload_every} if arm.beside else None
            ),
            "own_requests": own,
            "unloaded_at_end": unloaded,
            "left_at": left_at.isoformat(),
            "fault": fault,
            **found,
        },
    )
    if raw:  # outside the repository: what a recorded replay is later made from
        raw.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 — a window's last act, with no run waiting on the loop
        with gzip.open(raw / f"{stem}.jsonl.gz", "wt", encoding="utf-8") as kept_raw:
            for record, wire in zip(records, wires, strict=False):
                bodies = {
                    "last_request": (wire.last or b"").decode(),
                    "replies": [reply.decode(errors="replace") for reply in wire.replies],
                }
                kept_raw.write(json.dumps({"question": record["question"], "round": record["round"], **bodies}) + "\n")
    print(f"{stem}: {len(records)} runs, alone={found['alone']} {found['problems'] or ''}", flush=True)
    return 1 if fault else SHARED if shared else 0


def own_until(out: Path) -> str | None:
    """When the last window kept in `out` that was alone sent its last request: the server's log up to
    then is this harness's own, so the next window's ten quiet minutes are counted from there."""
    kept = [json.loads(path.read_text(encoding="utf-8")) for path in out.glob("windows/*.json")]
    return max((window["left_at"] for window in kept if window["alone"]), default=None)


def drive(
    name: str,
    out: Path,
    *,
    models: Sequence[str] = (),
    passes: Sequence[int] = (),
    more: Sequence[str] = (),
    after: datetime | None = None,
) -> int:
    """Each window of an arm in its own process, under the arm's locks, one pass of every model after
    another. A window that did not start, or that was not alone, is tried again for about forty minutes.
    `after` is when a window of this harness that is kept in another folder last left the server."""
    arm, common = ARMS[name], git("rev-parse", "--path-format=absolute", "--git-common-dir")
    locks = [word for lock in arm.locks for word in ("lockf", "-k", "-t", "7200", f"{common}/{lock}")]
    for number in passes or range(1, arm.passes + 1):
        for model in models or arm.models:
            command = [
                *locks,
                sys.executable,
                "-m",
                "tests.agent.measure",
                "window",
                name,
                model,
                str(number),
                "--out",
                str(out),
                *more,
            ]
            for attempt in range(1, 14):
                own = [datetime.fromisoformat(left) for left in (own_until(out),) if left] + ([after] if after else [])
                since = ["--after", max(own).isoformat()] if own else []
                code = subprocess.run([*command, "--attempt", str(attempt), *since], check=False).returncode
                if code == 0:
                    break
                if code not in (NOT_QUIET, SHARED):
                    return code
                time.sleep(180)
            else:
                return 1
    return 0


async def environment(out: Path) -> None:
    from app.core.permissions import ROLE_PERMISSIONS

    def sysctl(key: str) -> str:
        return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, check=True).stdout.strip()

    def sized(value: Any) -> dict:
        data = value.encode() if isinstance(value, str) else run._wire(list(value))
        return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    async with httpx.AsyncClient(base_url=OLLAMA, timeout=30) as client:
        version = (await client.get("/api/version")).json()["version"]
        tags = {model["name"]: model for model in (await client.get("/api/tags")).json()["models"]}
    viewer = [str(permission) for permission in ROLE_PERMISSIONS["viewer"]]
    write(
        out / "environment.json",
        {
            "machine": {
                "model": sysctl("hw.model"),
                "chip": sysctl("machdep.cpu.brand_string"),
                "memory_gb": int(sysctl("hw.memsize")) // 2**30,
                "macos": platform.mac_ver()[0],
            },
            "ollama": version,
            "models": {name: {"digest": tags[name]["digest"][:12], "bytes": tags[name]["size"]} for name in run.AGENT_MODELS},
            "head": head(),
            "caps": {
                "model_calls": run.MAX_MODEL_CALLS,
                "tool_calls": run.MAX_TOOL_CALLS,
                "input_tokens": run.MAX_INPUT_TOKENS,
                "token_margin": run.TOKEN_MARGIN,
                "seconds": run.RUN_SECONDS,
                "reply_tokens": run.MAX_REPLY_TOKENS,
                "temperature": run.TEMPERATURE,
                "reasoning_effort": run.REASONING_EFFORT,
            },
            "instructions": sized(run.SYSTEM),
            "definitions": {
                "all": {"tools": len(offered(None)), **sized(definitions(None))},
                "viewer": {"tools": len(offered(viewer)), **sized(definitions(viewer))},
            },
        },
    )


def spike(out: Path) -> None:
    """The spike's kept replies for the two listed models, from its tag, graded by `score` as it
    stands against the expected answers kept here: prose against prose."""
    expected = {
        qid: expected_of(answer) for qid, answer in json.loads((out / "expected.json").read_text(encoding="utf-8")).items()
    }
    rows = []
    for name in SPIKE_FILES:
        for line in git("show", f"{SPIKE_TAG}:docs/spikes/agent-tool-calls/results/{name}").splitlines():
            row = json.loads(line)
            rows.append(
                {
                    "model": row["model"],
                    "question": row["question"],
                    "repeat": row["repeat"],
                    "stop": row["stop"],
                    "steps": row["steps"],
                    "tool_calls": row["tool_calls"],
                    "input_tokens": row["input_tokens"],
                    "seconds": round(row["wall_ms"] / 1000, 1),
                    "right_then": row["correct"],
                    "right": row["stop"] == "answered" and score(row["reply"] or "", expected[row["question"]]).correct,
                }
            )
    write(out / "spike.json", {"tag": SPIKE_TAG, "files": list(SPIKE_FILES), "rows": rows})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("baseline", "arm", "window", "environment", "spike"))
    parser.add_argument("words", nargs="*", help="arm: its name. window: the arm, the model and the pass.")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--models", nargs="*", default=())
    parser.add_argument("--passes", nargs="*", type=int, default=())
    parser.add_argument("--questions", nargs="*", default=())
    parser.add_argument("--note")
    parser.add_argument("--attempt", type=int, default=1)
    parser.add_argument("--after", type=datetime.fromisoformat)
    asked = parser.parse_args(argv)
    if asked.command == "environment":
        asyncio.run(environment(asked.out))
    elif asked.command == "spike":
        spike(asked.out)
    elif asked.command == "window":
        name, model, number = asked.words
        logging.disable(logging.INFO)  # the app writes a line for every request: a window prints its own
        raw = Path(os.environ["MEASURE_RAW"]) if os.environ.get("MEASURE_RAW") else None
        return asyncio.run(
            window(
                name,
                model,
                int(number),
                asked.out,
                attempt=asked.attempt,
                after=asked.after,
                questions=asked.questions,
                note=asked.note,
                raw=raw,
            )
        )
    else:
        more = [*(["--questions", *asked.questions] if asked.questions else []), *(["--note", asked.note] if asked.note else [])]
        return drive(
            "baseline" if asked.command == "baseline" else asked.words[0],
            asked.out,
            models=asked.models,
            passes=asked.passes,
            more=more,
            after=asked.after,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
