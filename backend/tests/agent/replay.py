"""Play recorded model replies back through the agent's run, with no model (#1169).

A recording is what real models replied to the question set: `measured/<when>/recorded.jsonl`, made
from one measured pass a model by

    uv run --frozen python -m tests.agent.replay <kept folder> <folder of the harness's raw files>

Its first line names, by hash, the instructions and the tool definitions the models were given. A
reply recorded for one prompt says nothing about another, so `tests/agent/test_agent_recorded_db.py`
refuses a recording whose prompt has moved and says to record again. That takes a Mac with both
models loaded in turn and about twenty minutes under the model lock; CI cannot make one.

To record again: measure a baseline pass of each model with `MEASURE_RAW` naming a folder outside
the repository (`tests/agent/measure.py` says how a pass is measured; the raw files hold whole
requests and are never committed), then run the command above on the kept folder and that one.

An id or a time differs in every seeded database. Where a recorded tool argument or a recorded
answer holds one, the recording keeps a pointer to where an earlier result of the same run held that
value, and `Replayed` writes the replaying run's own value in its place. Every other word a model
wrote is played back as it was written. A run is left out, and named in the first line, where the
clock or a fault ended it, where it holds an id or a time that no result of its own held, or where
one of its token checks came within `NEAR` of going the other way (`token_room`): those do not
come out the same twice.
"""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
import re
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import httpx

from app.agent import run
from app.agent.bridge import definitions

NAME = "recorded.jsonl"
# What a database or a clock hands out anew each time: a date or a time, a UUID, a long hex digest.
_VOLATILE = re.compile(r"\d{4}-\d\d-\d\d(T[\d:.]+(Z|[+-]\d\d:\d\d)?)?|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{16,}")
ID_ARGUMENTS = frozenset({"device_id", "connection_id"})  # the whole numbers a database counts out
# A run the clock stopped, or one a fault ended, does not come out the same with no model to wait for.
REPLAYABLE = frozenset(
    {"answered", "answer_refused", "no_answer", "model_call_cap", "tool_call_cap", "token_cap", "reply_cut_off", "empty_reply"}
)
NEAR = 2_000  # tokens: a tool result holds ids and times, so its size differs a little in every seeded database
HOW = "tests/agent/replay.py says how to record again"


def prompt() -> dict[str, str]:
    """The instructions and the 22 definitions as a run sends them today, by hash."""
    return {
        "instructions": hashlib.sha256(run.SYSTEM.encode()).hexdigest(),
        "definitions": hashlib.sha256(run._wire(list(definitions(None)))).hexdigest(),
    }


def volatile(value: Any, name: Any = None) -> bool:
    """Whether a database or a clock handed `value` out. `name` is the argument or the key it is under:
    a whole number is an id only as an id argument, and a string of digits only as a cited record."""
    if isinstance(value, str):
        return _VOLATILE.search(value) is not None or (name == "record" and value.isdigit())
    return name in ID_ARGUMENTS and type(value) is int


def leaves(data: Any, path: tuple = ()) -> Iterator[tuple[tuple, Any]]:
    if isinstance(data, dict | list):
        for key, inner in data.items() if isinstance(data, dict) else enumerate(data):
            yield from leaves(inner, (*path, key))
    else:
        yield path, data


def source(value: Any, results: dict[int, Any], calls: Sequence[int], named: Any = None) -> tuple[int, list] | None:
    """Where the earliest of `calls` held `value`. Text is looked for as it is, anywhere. A number is
    an id only where a result calls it one: under `id` in a result of `named`'s own kind of tool, or
    under a key that names that kind (`deviceId`, and `subjectId`, which a list of changes uses), as
    a number or as the digits a result holds as text. `named` is a dict of each call's tool and the
    kind, or None for a record a fact cites by number, which is an `id` of the call it cites."""
    numeric = type(value) is int or value.isdigit()
    same = {int(value), str(value)} if numeric else {value}

    def rank(number: int, path: tuple) -> int | None:
        key = str(path[-1]) if path else ""
        if not numeric:
            return 0
        if named is None:
            return 0 if key == "id" else None
        tools, kind = named
        if key == "id" and kind in tools.get(number, ""):
            return 0
        return 1 if key == "subjectId" or (key.lower().endswith("id") and kind in key.lower()) else None

    held = [
        (place, number, list(path))
        for number in calls
        for path, leaf in leaves(results.get(number))
        if type(leaf) in (int, str) and leaf in same and (place := rank(number, path)) is not None
    ]
    return min(held, key=lambda found: found[0])[1:] if held else None  # the first of the best rank


def at(data: Any, path: Sequence[Any]) -> Any:
    for key in path:
        data = data[key]
    return data


def results_in(request: bytes | str) -> dict[int, Any]:
    """Each tool result a request carries back to the model, by its call number."""
    turns = [json.loads(message["content"]) for message in json.loads(request)["messages"] if message["role"] == "tool"]
    return {turn["call"]: turn["result"] for turn in turns}


def _answer(text: str) -> tuple[str, Any]:
    """The answer's JSON object as the run finds it in a final reply, and what it holds."""
    found = run._object_text(text)[0]
    try:
        return found, json.loads(found)
    except ValueError:
        return found, None


def _points(reply: dict, results: dict[int, Any], made: int, tools: dict[int, str]) -> list[dict] | None:
    """The pointers one recorded reply needs, or None where it holds an id or a time no result held.
    `made` is how many tool calls the run had made before this reply: a reply saw those results alone."""
    points = []
    for place, asked in enumerate(reply["tool_calls"]):
        try:
            arguments = json.loads(asked["arguments"])
        except (TypeError, ValueError):
            continue
        for name, value in arguments.items() if isinstance(arguments, dict) else ():
            if volatile(value, name):
                kind = (tools, name.removesuffix("_id")) if type(value) is int else None
                if (held := source(value, results, range(1, made + 1), kind)) is None:
                    return None
                points.append({"tool_call": place, "argument": name, "call": held[0], "path": held[1]})
    if reply["tool_calls"]:
        return points
    answer = _answer(reply["text"])[1]
    if answer is None:  # prose: nothing in it is put right, so it may hold nothing that would need to be
        return None if _VOLATILE.search(reply["text"]) else points
    for path, leaf in leaves(answer):
        if not volatile(leaf, path[-1] if path else None):
            continue
        fact = at(answer, path[:2]) if len(path) > 2 and path[0] == "facts" else None
        cites = fact.get("cites") if isinstance(fact, dict) else None
        cited = [cites["call"]] if isinstance(cites, dict) and type(cites.get("call")) is int else []
        # A record named by a number is looked for in the call the fact cites and nowhere else.
        calls = cited if leaf.isdigit() else [*cited, *sorted(results)]
        if (held := source(leaf, results, calls)) is not None:
            points.append({"answer": list(path), "call": held[0], "path": held[1]})
            continue
        parts = list(dict.fromkeys(found[0] for found in _VOLATILE.finditer(leaf)))
        if not parts:
            return None
        for part in parts:
            if (held := source(part, results, calls)) is None:
                return None
            points.append({"answer": list(path), "part": part, "call": held[0], "path": held[1]})
    return points


def token_room(kept: dict) -> int | None:
    """How near a kept run's nearest token check came to going the other way, in tokens, or None
    for a run that made no such check.

    Before each model call after the first, the run stops if either of two lines is passed
    (`run._ask`): the input so far with an estimate of the next prompt, against the cap less its
    margin; and the input so far with the next prompt at a token a byte, against the cap. A check
    that let the run go on would have stopped it over either line, so its room is the smaller of the
    two. A check that stopped the run would have let it go on only under both, so its room is the
    larger of the two it passed. The first call's check is of the instructions and the definitions
    alone, far under both, and is not counted."""
    spent, rooms = 0, []
    for number, call in enumerate(kept["calls"], start=1):
        if call.get("prompt_tokens") is None:
            return None  # the clock or a fault ended it: `recorded` leaves it out for that
        spent += call["prompt_tokens"]
        results = [entry for entry in kept["trail"] if entry["model_call"] == number and entry["call"] is not None]
        new = sum(entry["block_bytes"] + len(f'{{"call":{entry["call"]},"result":}}') for entry in results)
        last = call["prompt_tokens"] + call["completion_tokens"]
        over = (
            spent + last + run._estimate(new) - (run.MAX_INPUT_TOKENS - run.TOKEN_MARGIN),
            spent + last + new + run._TURN_TOKENS * (1 + len(results)) - run.MAX_INPUT_TOKENS,
        )
        if number < len(kept["calls"]):
            rooms.append(-max(over))  # it went on: under both
        elif kept["outcome"] == "token_cap":
            rooms.append(max(over))  # it stopped here: over one at least
    return min(rooms, default=None)


def recorded(kept: dict, last_request: str) -> dict | None:
    """One kept run as a recording holds it, or None where it would not come out the same twice."""
    if kept["outcome"] not in REPLAYABLE or any("text" not in call for call in kept["calls"]):
        return None
    if (room := token_room(kept)) is not None and room < NEAR:
        return None
    results, replies, made = results_in(last_request) if last_request else {}, [], 0
    tools = {entry["call"]: entry["tool"] for entry in kept["trail"] if entry["call"]}
    for call in kept["calls"]:
        reply = {key: call[key] for key in ("text", "finish", "prompt_tokens", "completion_tokens", "tool_calls")}
        if (points := _points(reply, results, made, tools)) is None:
            return None
        made += len(call["tool_calls"])
        replies.append(reply | {"points": points})
    facts = []
    for fact in kept["facts"]:  # None where a seeded database hands out its own
        record, value = (None if volatile(fact[key], key) else fact[key] for key in ("record", "value"))
        facts.append([fact["kind"], record, fact["field"], value])
    counts = {key: kept["counts"][key] for key in ("model_calls", "tool_calls", "input_tokens")}
    trail = [[entry["tool"], entry["ok"], entry["reason"]] for entry in kept["trail"]]
    expect = {"outcome": kept["outcome"], "trail": trail, "facts": facts, "right": kept["right"], "counts": counts}
    return {"model": kept["model"], "question": kept["question"], "replies": replies, "expect": expect}


class Replayed(httpx.AsyncBaseTransport):
    """A model that says what a recorded one said, in order, with each pointer resolved against the
    tool results the request in hand carries."""

    def __init__(self, replies: Sequence[dict]) -> None:
        self.replies, self.asked = list(replies), 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.asked == len(self.replies):
            raise AssertionError(
                f"the run asked the model a {self.asked + 1}th time; the recording holds {self.asked} replies. {HOW}"
            )
        reply, results = copy.deepcopy(self.replies[self.asked]), results_in(request.content)
        self.asked += 1
        text, calls = reply["text"], reply["tool_calls"]
        found, answer = _answer(text) if not calls else ("", None)
        for point in reply["points"]:
            try:
                value = at(results[point["call"]], point["path"])
            except (LookupError, TypeError):
                raise AssertionError(
                    f"reply {self.asked} takes a value from call {point['call']} at {point['path']}, and this run's result "
                    f"holds none there. {HOW}"
                ) from None
            if "answer" in point:
                holder, key = at(answer, point["answer"][:-1]), point["answer"][-1]
                holder[key] = holder[key].replace(point["part"], str(value)) if "part" in point else str(value)
            else:  # a model may have written as a number what a result held as text
                arguments = json.loads(calls[point["tool_call"]]["arguments"])
                kind = type(arguments[point["argument"]])
                calls[point["tool_call"]]["arguments"] = json.dumps(arguments | {point["argument"]: kind(value)})
        if any("answer" in point for point in reply["points"]):
            text = text.replace(found, json.dumps(answer, ensure_ascii=False))
        message: dict[str, Any] = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = [
                {"id": call["id"], "type": "function", "function": {"name": call["name"], "arguments": call["arguments"]}}
                for call in calls
            ]
        usage = {"prompt_tokens": reply["prompt_tokens"], "completion_tokens": reply["completion_tokens"]}
        body = {"model": "recorded", "choices": [{"finish_reason": reply["finish"], "message": message}], "usage": usage}
        return httpx.Response(200, json=body, request=request)


def load(folder: Path) -> tuple[dict, list[dict]]:
    header, *runs = map(json.loads, (folder / NAME).read_text(encoding="utf-8").splitlines())
    return header, runs


def main(argv: Sequence[str] | None = None) -> int:
    folder, raw = map(Path, argv if argv is not None else sys.argv[1:])
    made, left_out = [], []
    for path in sorted(folder.glob("runs/baseline.*.p1.jsonl")):
        runs = map(json.loads, path.read_text(encoding="utf-8").splitlines())
        with gzip.open(raw / f"{path.name}.gz", "rt", encoding="utf-8") as bodies:
            for kept, body in zip(runs, map(json.loads, bodies), strict=True):
                assert kept["question"] == body["question"], path.name
                run_ = recorded(kept, body["last_request"])
                (made if run_ else left_out).append(run_ or f"{kept['model']} {kept['question']} {kept['outcome']}")
    lines = [{"prompt": prompt(), "from": "baseline pass 1", "left_out": left_out}, *made]
    text = "".join(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n" for line in lines)
    (folder / NAME).write_text(text, encoding="utf-8")
    print(f"{len(made)} runs recorded, {len(left_out)} left out: {left_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
