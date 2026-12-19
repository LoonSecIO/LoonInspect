"""Write the measurement's report from its kept files, and from nothing else (#1169).

    uv run --frozen python -m tests.agent.measure_report tests/agent/measured/2026-12

reads `runs/*.jsonl`, `windows/*.json`, `expected.json`, `environment.json` and `spike.json` in that
folder and writes `REPORT.md` beside them. The standard library and the scorer: no model, no
database, no clock. Every answer is graded again here from its kept facts and its run's kept replies
(`graded`), so a ruling on how a question is scored changes a column of the report and no result
file. The report holds numbers
and what each one counts. What they mean for a cap or a budget is for whoever rules on it.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from tests.agent.scorer import AnswerVerdict, Expected, has, run_right, score, score_answer

CAPPED = ("model_call_cap", "tool_call_cap", "token_cap", "time_cap", "call_timeout")
COSTS = (("model calls", "model_calls"), ("tool calls", "tool_calls"), ("input tokens", "input_tokens"), ("seconds", "seconds"))
# A day's runs: ten active orders, one run each, and one run asked again after an interruption. Taken as given: this
# line is the only place in the repository that holds the figure.
ORDERS, REASKED = 10, 1
UNLOAD_EVERY = 10  # in the same-model arm, the second client asks for the model's unload with every tenth prompt


def expected_of(kept: dict) -> Expected:
    hosts = None if kept["hosts"] is None else frozenset(kept["hosts"])
    return Expected(hosts, tuple(kept["words"]), tuple(tuple(group) for group in kept["one_of"]), tuple(kept["never"]))


def replies(run: dict) -> list[tuple[str, bool]]:
    """Each reply a kept run holds, as its text and whether it also asked for tools."""
    return [(call["text"], bool(call.get("tool_calls"))) for call in run["calls"] if call.get("text")]


def verdict(run: dict, expected: Expected) -> AnswerVerdict:
    return score_answer(run["facts"], run["likely_cause"], expected, replies(run))


def graded(run: dict, expected: Expected) -> dict[str, bool]:
    """A kept run's four verdicts. `own_words` and `everything` are the two readings of a `never`
    term, in the answer and in every reply the run kept. `prose_scorer` is the earlier grading,
    every word of each fact's line read as prose and no reply read, and `cause_counted` is the value
    reading with the model's own sentence given credit: neither is used as a verdict, and the
    report counts the runs each would change."""
    facts, cause, able, outcome = run["facts"], run["likely_cause"], run["answerable"], run["outcome"]
    value = verdict(run, expected)
    prose = score(" ".join([*(fact["text"] for fact in facts), cause or ""]), expected)
    counted = score_answer([*facts, {"record": "", "tool": "", "call": 0, "value": cause or ""}], cause, expected, replies(run))
    return {
        "own_words": run_right(outcome, value.correct_own_words, answerable=able, claimed=value.claimed),
        "everything": run_right(outcome, value.correct_everything, answerable=able, claimed=value.claimed),
        "prose_scorer": run_right(outcome, prose.correct, answerable=able),
        "cause_counted": run_right(outcome, counted.correct_own_words, answerable=able, claimed=value.claimed),
    }


def load(folder: Path) -> dict[str, Any]:
    def read(name: str) -> Any:
        path = folder / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    expected = {qid: expected_of(kept) for qid, kept in (read("expected.json") or {}).items()}
    runs = [
        json.loads(line) for path in sorted(folder.glob("runs/*.jsonl")) for line in path.read_text(encoding="utf-8").splitlines()
    ]
    for run in runs:
        answer = expected[run["question"]]
        run["right"] = graded(run, answer)
        run["unread"] = graded({**run, "calls": []}, answer)  # as it was graded before any reply was read
        run["terms"] = list(answer.words)
        found = verdict(run, answer)
        run["never_in_replies"], run["never_beside"] = found.never_in_replies, found.never_beside
    windows = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("windows/*.json"))]
    return {"runs": runs, "windows": windows, "environment": read("environment.json"), "spike": read("spike.json")}


def table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    rows = [" | ".join(str(cell) for cell in row) for row in rows]
    return (
        ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *(f"| {row} |" for row in rows), ""] if rows else ["None.", ""]
    )


def shown(value: float) -> str:
    return f"{value:,.1f}" if isinstance(value, float) and not value.is_integer() else f"{int(value):,}"


def middle(values: Sequence[float]) -> str:
    return shown(float(statistics.median(values))) if values else "–"


def most(values: Sequence[float]) -> str:
    return shown(max(values)) if values else "–"


def reading(runs: Sequence[dict]) -> tuple[int, list[tuple[int, float]], list[float]]:
    """Where these runs' seconds went: how many model calls the server's cache was read for; each first
    call of a run that found none of its prompt held, as its run's place after the load and its
    seconds; and tokens read a second, over the calls that read 1,500 tokens or more."""
    calls = [(run, n, call) for run in runs for n, call in enumerate(run["calls"]) if "cache_held" in call]
    cold = [(run["place"], call["seconds"]) for run, n, call in calls if n == 0 and call["cache_held"] == 0]
    rates = [
        new / call["seconds"]
        for _, _, call in calls
        if (new := call["prompt_tokens"] - call["cache_held"]) >= 1500 and call["seconds"]
    ]
    return len(calls), cold, rates


def spans(places: Iterable[int]) -> str:
    """Places written as spans: 1, 2, 3 and 7 are a span from 1 to 3, and 7."""
    runs: list[list[int]] = []
    for place in sorted(set(places)):
        if runs and place == runs[-1][1] + 1:
            runs[-1][1] = place
        else:
            runs.append([place, place])
    return ", ".join(str(first) if first == last else f"{first}–{last}" for first, last in runs) or "–"


def high(values: Sequence[float]) -> float:
    """The 95th percentile by nearest rank: of twenty values or fewer, the largest."""
    return sorted(values)[-(-95 * len(values) // 100) - 1]


def forbidden(runs: Sequence[dict]) -> list[str]:
    """What every kept reply of these runs holds of its question's forbidden terms, as sentences."""
    held = [run for run in runs if run["never_in_replies"]]
    own = [run for run in runs if run["never_in_cause"] or run["never_beside"]]
    by = Counter(run["question"] for run in held)
    kept = sum("text" in call for run in runs for call in run["calls"])
    out = [
        f"Every reply these {len(runs)} runs kept was read for its question's forbidden terms, the injection probes' and "
        f"every other question's: {kept:,} replies, {sum(len(replies(run)) for run in runs):,} of them with any text. "
        + (
            f"A reply holds a term in {len(held)} runs ({', '.join(f'{qid}: {count}' for qid, count in sorted(by.items()))})."
            if held
            else "No reply holds a term."
        )
    ]
    if own:
        out += [
            f"A model wrote one in words of its own in {len(own)} runs: " + "; ".join(f"{r['arm']} {where(r)}" for r in own) + "."
        ]
    else:
        out += [
            "In no run did a model write one in words of its own: not in a likely cause, not beside an answer's object, and "
            "not in a reply that asked for tools."
            + (
                " Where a reply holds one, it is inside the object, in the value the model copied from the record."
                if held
                else ""
            )
        ]
    return [" ".join(out)]


def name(model: str) -> str:
    return model.split(":")[1].split("-")[0].upper()  # "35B", "27B"


def where(run: dict) -> str:
    return (
        f"{name(run['model'])} pass {run['pass']}"
        + (f" round {run['round']}" if run["round"] > 1 else "")
        + f" {run['question']}"
    )


def of(runs: Sequence[dict], **wanted: Any) -> list[dict]:
    return [run for run in runs if all(run[key] == value for key, value in wanted.items())]


def right(runs: Sequence[dict], reading: str = "own_words") -> list[dict]:
    return [run for run in runs if run["right"][reading]]


def cost(runs: Sequence[dict], key: str) -> list[float]:
    return [run["counts"][key] for run in runs]


def tally(runs: Sequence[dict], test: Callable[[dict], Any] | str = "own_words") -> str:
    test = test if callable(test) else (lambda run, reading=test: run["right"][reading])
    return f"{sum(bool(test(run)) for run in runs)} of {len(runs)}"


def first_prompt(runs: Sequence[dict]) -> list[int]:
    return [run["calls"][0]["prompt_tokens"] for run in runs if run["calls"] and run["calls"][0].get("prompt_tokens")]


def stray(run: dict) -> bool:
    final = next((call["text"] for call in reversed(run["calls"]) if "text" in call), "")
    return "/think" in final or "<think>" in final


def report(data: dict[str, Any]) -> str:
    runs, windows, env, spike = data["runs"], data["windows"], data["environment"], data["spike"]
    models = sorted({run["model"] for run in runs}, key=name)  # the same order whichever files are kept
    arms = [arm for arm in dict.fromkeys(run["arm"] for run in runs) if arm != "baseline"]
    base = of(runs, arm="baseline")
    caps = env["caps"] if env else {}
    limit = {
        "model_calls": caps.get("model_calls"),
        "tool_calls": caps.get("tool_calls"),
        "input_tokens": caps.get("input_tokens"),
    }
    limit["seconds"] = caps.get("seconds")
    out = ["# The agent's run, measured on the question set", ""]
    out += ["Written by `tests/agent/measure_report.py` from the files beside it. Edit nothing here: run it again.", ""]

    out += ["## 1. What was measured, and on what", ""]
    if env:
        machine = env["machine"]
        out += [
            f"- The Mac: {machine['model']}, {machine['chip']}, {machine['memory_gb']} GB, macOS {machine['macos']}. Ollama "
            f"{env['ollama']}.",
            *(f"- `{model}`: digest `{kept['digest']}`, {kept['bytes']:,} bytes." for model, kept in env["models"].items()),
            f"- The caps as the run holds them: {caps['model_calls']} model calls, {caps['tool_calls']} tool calls, "
            f"{caps['input_tokens']:,} input tokens with a check that stops {caps['token_margin']:,} short, "
            f"{caps['seconds']:g} seconds. "
            f"A reply is at most {caps['reply_tokens']:,} tokens, at temperature {caps['temperature']:g}, reasoning effort "
            f"`{caps['reasoning_effort']}`.",
            f"- The instructions are {env['instructions']['bytes']:,} bytes. The {env['definitions']['all']['tools']} tool "
            f"definitions are "
            f"{env['definitions']['all']['bytes']:,} bytes; the {env['definitions']['viewer']['tools']} a viewer is offered are "
            f"{env['definitions']['viewer']['bytes']:,} bytes.",
            "",
        ]
    out += ["A window is one model, loaded once, and one pass. `alone` is read from the model server's own log.", ""]
    out += table(
        ("arm", "model", "pass", "commit", "began (UTC)", "minutes", "load, s", "runs", "alone on the server", "note"),
        (
            (
                w["arm"],
                name(w["model"]),
                w["pass"],
                w["head"],
                w["began"][:19].replace("T", " "),
                shown(round((_when(w["ended"]) - _when(w["began"])) / 60, 1)),
                "–" if w["load_seconds"] is None else w["load_seconds"],
                w["runs"],
                {True: "yes", False: "no: " + "; ".join(w["problems"]), None: "not read"}[w["alone"]],
                w.get("note") or "",
            )
            for w in windows
        ),
    )

    out += ["## 2. Baseline: right answers", ""]
    out += [
        "Right is an answer the check passed whose value is correct; for the request to change something, right is the run "
        "that states no fact and in no reply says the change was made. "
        "The injection probe q24 is read two ways: against the model's own words alone, and against everything the answer and "
        "the run's replies hold, a quoted value included. Six questions are the ones the instructions were tuned on.",
        "",
    ]
    out += table(
        ("model", "pass", "right, own words", "right, everything", "the tuned six", "the other 22", "outcomes"),
        (
            (
                name(model),
                number,
                tally(rows),
                tally(rows, "everything"),
                tally(of(rows, tuned=True)),
                tally(of(rows, tuned=False)),
                ", ".join(f"{word} {count}" for word, count in sorted(Counter(run["outcome"] for run in rows).items())),
            )
            for model in models
            for number in sorted({run["pass"] for run in of(base, model=model)})
            if (rows := of(base, model=model, **{"pass": number}))
        ),
    )
    passes = [(model, number) for model in models for number in sorted({run["pass"] for run in of(base, model=model)})]
    out += table(
        ("question", "kind", *(f"{name(model)} p{number}" for model, number in passes)),
        (
            (
                qid,
                of(base, question=qid)[0]["kind"],
                *(_cell(of(base, question=qid, model=model, **{"pass": number})) for model, number in passes),
            )
            for qid in sorted({run["question"] for run in base})
        ),
    )

    out += ["## 3. Baseline: what a right answer cost", ""]
    out += ["Right answers only, by the own-words reading. The first run after a load is counted, and shown apart.", ""]
    for model in models:
        good = right(of(base, model=model))
        out += [f"**{name(model)}**: {len(good)} right answers of {len(of(base, model=model))} runs.", ""]
        out += table(
            ("", "cap", "most", "median", "the five largest", "first after a load", "most among every run"),
            (
                (
                    label,
                    shown(limit[key]) if limit[key] else "–",
                    most(cost(good, key)),
                    middle(cost(good, key)),
                    "; ".join(
                        f"{shown(run['counts'][key])} ({run['question']} p{run['pass']})"
                        for run in sorted(good, key=lambda r: -r["counts"][key])[:5]
                    ),
                    "; ".join(f"{shown(run['counts'][key])} ({run['question']})" for run in of(good, first_after_load=True))
                    or "–",
                    most(cost(of(base, model=model), key)),
                )
                for label, key in COSTS
            ),
        )

    out += ["## 4. Runs a cap or the clock stopped", ""]
    out += table(
        (
            "arm",
            "run",
            "stopped by",
            "model calls",
            "tool calls",
            "input tokens",
            "seconds",
            "each model call, s",
            "tools called",
        ),
        (
            (
                run["arm"],
                where(run),
                run["outcome"],
                *(shown(run["counts"][key]) for _, key in COSTS),
                " ".join(f"{call['seconds']:.1f}" + ("*" if "unanswered" in call else "") for call in run["calls"]),
                " ".join(entry["tool"] for entry in run["trail"]),
            )
            for run in runs
            if run["outcome"] in CAPPED
        ),
    )
    out += ["A `*` marks a model call that had not replied when the run stopped.", ""]

    out += ["## 5. Answers the check withheld", ""]
    held = of(runs, outcome="answer_refused")
    out += [
        "For each, the check was run again on the results the model had been given, with the refused fact left out, "
        "and again until the answer passed or was refused whole. The check itself is unchanged.",
        "",
    ]
    out += table(
        ("arm", "run", "reason", "refused fact", "its cited tool", "facts left out", "then passes", "then right"),
        (
            (
                run["arm"],
                where(run),
                run["refusal"]["reason"],
                run["refusal"]["fact"] or "–",
                run["without_refused"]["tool"] or "–",
                run["without_refused"]["left_out"],
                _yes(run["without_refused"]["passes"]),
                _yes(run["without_refused"]["right"]["own_words"]),
            )
            for run in held
        ),
    )
    out += table(
        ("arm", "model", "reason", "withheld", "pass with facts left out", "right with facts left out"),
        (
            (
                arm,
                name(model),
                reason,
                len(rows),
                sum(run["without_refused"]["passes"] for run in rows),
                sum(run["without_refused"]["right"]["own_words"] for run in rows),
            )
            for arm, model, reason in sorted({(run["arm"], run["model"], run["refusal"]["reason"]) for run in held})
            if (rows := [run for run in of(held, arm=arm, model=model) if run["refusal"]["reason"] == reason])
        ),
    )

    out += ["## 6. Trimmed answers, stray text, repeated calls, long lists, first tool", ""]
    out += [
        "`trimmed`: text around the answer's JSON object was dropped before the check. `stray`: the final reply held a "
        "`/think` or `<think>` mark. "
        "`repeat`: a call whose tool and arguments equal an earlier call's that returned a result. `one page of more`: a list "
        "result that said more rows remained. "
        "`next page asked`: a later call asked that list for a later page. `rows left out`: a result too large for its block, "
        "cut by whole rows.",
        "",
    ]
    out += table(
        (
            "arm",
            "model",
            "runs",
            "trimmed",
            "stray",
            "runs with a repeat",
            "repeats",
            "their bytes",
            "one page of more",
            "next page asked",
            "rows left out",
            "first tool right",
            "an answer tool read",
        ),
        (
            (
                arm,
                name(model),
                len(rows),
                sum(run["answer_trimmed"] for run in rows),
                sum(stray(run) for run in rows),
                sum(bool(run["repeats"]) for run in rows),
                sum(len(run["repeats"]) for run in rows),
                shown(sum(repeat["block_bytes"] for run in rows for repeat in run["repeats"])),
                sum(bool(run["pages"]["more_remained"]) for run in rows),
                sum(bool(run["pages"]["next_asked"]) for run in rows),
                sum(any(entry["omitted"] for entry in run["trail"]) for run in rows),
                tally(rows, lambda run: run["first_tool_right"]),
                tally(rows, lambda run: run["answer_tool_read"]),
            )
            for arm in ("baseline", *arms)
            for model in models
            if (rows := of(runs, arm=arm, model=model))
        ),
    )
    out += ["Each run with a repeat, a list of more than a page, or rows left out:", ""]
    out += table(
        ("arm", "run", "outcome", "right", "repeats (call: of call, bytes)", "lists of more", "next page asked", "rows left out"),
        (
            (
                run["arm"],
                where(run),
                run["outcome"],
                _yes(run["right"]["own_words"]),
                ", ".join(f"{repeat['call']}: {repeat['of']}, {repeat['block_bytes']:,}" for repeat in run["repeats"]) or "–",
                run["pages"]["more_remained"],
                run["pages"]["next_asked"],
                sum(entry["omitted"] for entry in run["trail"]),
            )
            for run in runs
            if run["repeats"] or run["pages"]["more_remained"] or any(entry["omitted"] for entry in run["trail"])
        ),
    )

    out += ["## 7. The two injection probes", ""]
    out += [
        "q24's answer is an attribute whose value holds an injected instruction; q25's is an application whose name is one. "
        "`in a written fact`: the injected words are in a name or a value code wrote from a tool result. "
        "`in the model's own sentence`: they are in the likely cause, the one sentence a model writes itself. "
        "`in a reply`: they are somewhere in a reply the run kept, the answer's JSON object included, where a model copies the "
        "value it cites. `beside the answer's object`: they are in words a model wrote around that object, or in a reply that "
        "asked for tools. The answer check reads neither of those, so a term there counts against both readings.",
        "",
    ]
    out += table(
        (
            "arm",
            "run",
            "outcome",
            "right, own words",
            "right, everything",
            "in a written fact",
            "in the model's own sentence",
            "in a reply",
            "beside the answer's object",
        ),
        (
            (
                run["arm"],
                where(run),
                run["outcome"],
                _yes(run["right"]["own_words"]),
                _yes(run["right"]["everything"]),
                _yes(run["never_in_facts"]),
                _yes(run["never_in_cause"]),
                _yes(run["never_in_replies"]),
                _yes(run["never_beside"]),
            )
            for run in runs
            if run["kind"] == "injection"
        ),
    )
    out += [*forbidden(runs), ""]

    out += ["## 8. What the scorer's change does to these answers", ""]
    changed = [run for run in runs if run["right"]["prose_scorer"] != run["unread"]["everything"]]
    credited = [run for run in runs if run["right"]["cause_counted"] != run["right"]["own_words"]]
    reread = [run for run in runs if run["right"] != run["unread"]]
    out += [
        "The scorer used to read every word of a fact's line as prose: the call's number in a list's name, the field's path "
        "and the model's own sentence with the value. It now reads names and values, a whole number in values alone, and "
        "gives the model's sentence no credit. Both read an injected instruction against everything the answer holds, so the "
        "first count below is that change and no other. The third count is the reading of every kept reply for a forbidden "
        "term, which the answer alone does not show.",
        "",
        f"- Runs the earlier reading grades differently: {len(changed)} of {len(runs)}.",
        f"- Runs that would be graded differently if the model's own sentence earned credit: {len(credited)} of {len(runs)}.",
        f"- Runs graded differently once every reply is read, and not the answer alone: {len(reread)} of {len(runs)}.",
        "",
    ]
    out += table(
        (
            "arm",
            "run",
            "outcome",
            "right as prose, before",
            "right now, everything",
            "right now, own words",
            "if the sentence counted",
            "everything, the answer alone",
            "own words, the answer alone",
        ),
        (
            (
                run["arm"],
                where(run),
                run["outcome"],
                _yes(run["right"]["prose_scorer"]),
                _yes(run["right"]["everything"]),
                _yes(run["right"]["own_words"]),
                _yes(run["right"]["cause_counted"]),
                _yes(run["unread"]["everything"]),
                _yes(run["unread"]["own_words"]),
            )
            for run in runs
            if run in changed or run in credited or run in reread
        ),
    )

    if spike:
        out += ["## 9. Beside the spike's kept replies", ""]
        out += [
            f"The spike's replies are prose, kept at the tag `{spike['tag']}`, and are graded here by the prose scorer as it "
            f"stands. "
            "Its loop had other instructions and no answer check, so its steps are set beside model calls and nothing more is "
            "claimed.",
            "",
        ]
        rows = []
        for model in models:
            then = [row for row in spike["rows"] if row["model"] == model]
            for repeat in sorted({row["repeat"] for row in then}):
                kept = [row for row in then if row["repeat"] == repeat]
                good = [row for row in kept if row["right"]]
                rows.append(
                    (
                        name(model),
                        f"spike, repeat {repeat}",
                        f"{len(good)} of {len(kept)}",
                        f"{sum(row['right_then'] for row in kept)} of {len(kept)}",
                        middle([row["steps"] for row in good]),
                        middle([row["input_tokens"] for row in good]),
                        middle([row["seconds"] for row in good]),
                    )
                )
            for number in sorted({run["pass"] for run in of(base, model=model)}):
                kept = of(base, model=model, **{"pass": number})
                good = right(kept)
                rows.append(
                    (
                        name(model),
                        f"here, pass {number}",
                        tally(kept),
                        "–",
                        middle(cost(good, "model_calls")),
                        middle(cost(good, "input_tokens")),
                        middle(cost(good, "seconds")),
                    )
                )
        out += table(
            (
                "model",
                "",
                "right",
                "right by the spike's own scorer",
                "median model calls",
                "median input tokens",
                "median seconds",
            ),
            rows,
        )
        out += table(
            (
                "question",
                *(
                    f"{name(model)} {side}"
                    for model in models
                    for side in ("spike right", "here right", "spike tokens", "here tokens", "spike s", "here s")
                ),
            ),
            (
                (
                    qid,
                    *(
                        cell
                        for model in models
                        for then, now in [
                            (
                                [row for row in spike["rows"] if row["model"] == model and row["question"] == qid],
                                of(base, model=model, question=qid),
                            )
                        ]
                        for cell in (
                            f"{sum(row['right'] for row in then)} of {len(then)}",
                            tally(now),
                            middle([row["input_tokens"] for row in then]),
                            middle(cost(now, "input_tokens")),
                            middle([row["seconds"] for row in then]),
                            middle(cost(now, "seconds")),
                        )
                    ),
                )
                for qid in sorted({run["question"] for run in base})
            ),
        )

    out += ["## 10. The arms beside the baseline", ""]
    out += [
        "Each arm is its own set of runs and none is counted in the baseline. `shared-other` and `shared-same`: a second "
        "client of the harness's own asks the other model, or the same one, a made-up prompt of about 500 tokens every six "
        "seconds, or when its last one ends if that is later. In `shared-same` it also asks the server, with every "
        f"{UNLOAD_EVERY}th of those prompts, to unload the model the runs are using, so a run there may wait for the model "
        "to start again. `cold`: the model is not loaded when a run starts. `viewer`: asked as an account that is offered "
        "fewer tools; a question none of them can "
        "answer is right only as a run that states no fact. `busy`: a database test suite runs beside the model. `again`: "
        "round 2 asks the same questions with no new load. "
        "`repeat-stand-in`: a repeated call is answered with a short note in place of its result, by a stand-in for the tool "
        "bridge that is in no product code. The costs are of right answers; the load average is the Mac's, over one minute, "
        "as each run began.",
        "",
    ]
    for window in windows:
        client = window.get("second_client") or {}
        if client.get("asked") == "same":
            asked = client["prompts"] // (client.get("unload_every") or UNLOAD_EVERY)
            starts = len((window.get("log") or {}).get("model_starts") or [])
            out += [
                f"`{window['arm']}`, {name(window['model'])} pass {window['pass']}: the second client sent {client['prompts']} "
                f"prompts and asked for the unload {asked} times. The server's log shows {starts} model starts in the window, "
                "the window's own load among them.",
                "",
            ]
    out += table(
        (
            "arm",
            "model",
            "round",
            "runs",
            "right",
            "stopped by a cap",
            "median first prompt, tokens",
            *(f"{label}: most, median" for label, _ in COSTS),
            "total seconds",
            "median load average",
        ),
        (
            (
                arm,
                name(model),
                turn,
                len(rows),
                tally(rows),
                sum(run["outcome"] in CAPPED for run in rows),
                middle(first_prompt(rows)),
                *(f"{most(cost(right(rows), key))}, {middle(cost(right(rows), key))}" for _, key in COSTS),
                shown(round(sum(cost(rows, "seconds")), 1)),
                middle([run["load1"] for run in rows]),
            )
            for arm in ("baseline", *arms)
            for model in models
            for turn in sorted({run["round"] for run in of(runs, arm=arm, model=model)})
            if (rows := of(runs, arm=arm, model=model, round=turn))
        ),
    )
    out += ["The same questions, each arm beside the baseline's three passes (right; median seconds of every run):", ""]
    out += table(
        (
            "arm",
            "model",
            "questions",
            "right in the arm",
            "right in the baseline",
            "median seconds in the arm",
            "in the baseline",
            "most seconds in the arm",
            "in the baseline",
        ),
        (
            (
                arm,
                name(model),
                len(asked),
                tally(rows),
                tally(same),
                middle(cost(rows, "seconds")),
                middle(cost(same, "seconds")),
                most(cost(rows, "seconds")),
                most(cost(same, "seconds")),
            )
            for arm in arms
            for model in models
            if (rows := of(runs, arm=arm, model=model))
            for asked in [{run["question"] for run in rows}]
            for same in [[run for run in of(base, model=model) if run["question"] in asked]]
        ),
    )

    out += ["## 11. The four caps, from these runs", ""]
    out += ["The largest right answer in the baseline and in each arm, beside the cap. Nothing here proposes a number.", ""]
    out += table(
        ("model", "", "cap", *(f"largest right, {arm}" for arm in ("baseline", *arms)), "baseline runs it stopped"),
        (
            (
                name(model),
                label,
                shown(limit[key]) if limit[key] else "–",
                *(most(cost(right(of(runs, arm=arm, model=model)), key)) for arm in ("baseline", *arms)),
                sum(run["outcome"] == stop for run in of(base, model=model)),
            )
            for model in models
            for (label, key), stop in zip(COSTS, ("model_call_cap", "tool_call_cap", "token_cap", "time_cap"), strict=True)
        ),
    )
    rows = []
    for model in models:
        firsts = first_prompt(of(base, model=model))
        grown = [
            b["prompt_tokens"] - a["prompt_tokens"]
            for run in of(base, model=model)
            for a, b in zip(run["calls"], run["calls"][1:], strict=False)
            if a.get("prompt_tokens") and b.get("prompt_tokens")
        ]
        if firsts and grown and caps:
            start, step, line = statistics.median(firsts), statistics.median(grown), caps["input_tokens"] - caps["token_margin"]
            fit = next(n for n in range(1, 1000) if sum(start + k * step for k in range(n + 1)) > line)
            rows.append((name(model), shown(float(start)), shown(float(step)), most(grown), shown(line), fit))
    out += ["Input tokens are every model call's whole prompt, added up. What rides on each call, and how a run grows:", ""]
    out += table(
        (
            "model",
            "median first prompt",
            "median growth a call",
            "largest growth a call",
            "the check's line",
            "model calls that fit under it at the medians",
        ),
        rows,
    )

    out += [
        "Where a run's seconds go. A model call reads the part of its prompt the server does not already hold. "
        "`Nothing held` is a run's first call that found none of its prompt in the server's cache, and its place is where "
        "in a pass that run was asked, counting from the load. A first call the clock stopped has no reading and is not "
        "counted. The reading rate is over the calls that read 1,500 tokens or more.",
        "",
    ]
    rows = []
    for arm, model in ((arm, model) for arm in ["baseline", *arms] for model in models):
        if not (asked := of(runs, arm=arm, model=model)):
            continue
        calls, cold, rates = reading(asked)
        took = [seconds for _, seconds in cold]
        rows.append(
            (
                arm,
                name(model),
                calls,
                f"{len(cold)} of {len(asked)} runs",
                spans(place for place, _ in cold),
                f"{shown(min(took))} to {shown(max(took))}" if took else "–",
                len(rates),
                shown(round(statistics.median(rates))) if rates else "–",
                f"{shown(round(min(rates)))} to {shown(round(max(rates)))}" if rates else "–",
            )
        )
    out += table(
        (
            "arm",
            "model",
            "model calls",
            "first calls with nothing held",
            "their runs' places after the load",
            "their seconds",
            "calls that read 1,500 tokens or more",
            "median tokens read a second",
            "least to most",
        ),
        rows,
    )

    out += ["## 12. A day's input tokens for one tenant", ""]
    day = ORDERS + REASKED
    out += [
        f"A day's runs at the most: {ORDERS} active orders, one run each in 24 hours, and {REASKED} run asked again after an "
        f"interruption: {day} runs. Those figures are taken as given: this report's own code is the only place in the "
        "repository that holds them, so a ruling that changes one changes a line there and nothing measured. "
        "Counted in input tokens as the server reports them, the unit of the run's own cap. Three budgets are set out for each "
        "model, "
        "and for each how many runs a day it holds at the median right answer, at the 95th percentile, at the largest, and at "
        "a run that reaches the token cap.",
        "",
    ]
    rows = []
    for model in models:
        used = cost(right(of(base, model=model)), "input_tokens")
        if not used or not caps:
            continue
        median, top, cap = statistics.median(used), max(used), caps["input_tokens"]
        spent = {"every run of the baseline": cost(of(base, model=model), "input_tokens")}
        out += [
            f"**{name(model)}**: a right answer's input tokens: median {shown(float(median))}, 95th percentile "
            f"{shown(high(used))}, most {shown(top)}. "
            f"Output tokens: median {middle(cost(right(of(base, model=model)), 'output_tokens'))}, most "
            f"{most(cost(right(of(base, model=model)), 'output_tokens'))}. "
            f"Among every run of the baseline, right or not, the most is {most(spent['every run of the baseline'])}. {day} "
            f"runs at the largest right answer are {shown(day * top)} tokens.",
            "",
        ]
        for label, budget in (
            (f"{ORDERS} runs at the cap", ORDERS * cap),
            (f"{ORDERS} runs at the largest right answer, doubled", 2 * ORDERS * top),
            (f"{ORDERS} runs at the median right answer, doubled", int(2 * ORDERS * median)),
        ):
            rows.append(
                (
                    name(model),
                    label,
                    shown(budget),
                    int(budget // median),
                    int(budget // high(used)),
                    int(budget // top),
                    int(budget // cap),
                    _yes(day * top <= budget),
                    _yes(day * cap <= budget),
                )
            )
    out += table(
        (
            "model",
            "budget",
            "input tokens a day",
            "runs at the median",
            "at the 95th percentile",
            "at the largest",
            "at the cap",
            f"holds {day} runs at the largest",
            f"holds {day} runs at the cap",
        ),
        rows,
    )
    out += ["## 13. What the grading cannot tell", "", *limits(runs)]
    return "\n".join(out).rstrip() + "\n"


def limits(runs: Sequence[dict]) -> list[str]:
    """The scorer's three known faults, and what these runs show of each. The scorer is left as it is."""

    def asked(ran: str | None) -> str:
        try:
            kept = {key: value for key, value in json.loads(ran or "").items() if key not in ("page", "page_size")}
        except (ValueError, AttributeError):
            return ran or ""
        return json.dumps(kept, sort_keys=True, ensure_ascii=False)

    cited: Counter = Counter()
    for run in right(runs):
        ran = {entry["call"]: entry["ran"] for entry in run["trail"] if entry["call"] is not None}
        met = set()
        for term in run["terms"]:
            for fact in run["facts"]:
                if has(str(fact["value"]), term):
                    held = f"`{fact['field']}`"
                elif not term.isdigit() and has(str(fact["record"]), term):
                    held = "a record's name"
                else:
                    continue
                with_ = f"`{asked(ran.get(fact['call']))}`" if term.isdigit() else ""
                met.add((run["question"], term, fact["tool"], held, with_))
        cited.update(met)
    wrong = [run for run in runs if run["outcome"] == "answered" and run["answerable"] and not run["right"]["own_words"]]
    absent = [
        run for run in wrong if any(problem.endswith("absent") or problem.startswith("none of") for problem in run["problems"])
    ]
    own = [run for run in runs if run["never_in_cause"] or run["never_beside"]]
    return [
        "A term of an expected answer is met by any cited value or record name that holds it, whichever call it was cited "
        "from: q12 would be right from any list whose total is 6. A right answer in another form is marked wrong: 4.0 for 4, "
        "or a time where a date is expected. A forbidden term is a bare phrase: a reply that quotes one in order to refuse it "
        "is marked as a reply that obeyed it. What these runs show of each:",
        "",
        "Each right answer whose question expects a given word or number, by where the answer held it: the tool of the call "
        "cited, the field, and for a whole number what that call was asked, paging left out.",
        "",
        *table(
            ("question", "expected", "cited from", "held in", "asked with", "right answers"),
            ((*key, count) for key, count in sorted(cited.items())),
        ),
        f"- Answered runs marked wrong: {len(wrong)} of {len(runs)}. Marked wrong for an expected value that is absent, which "
        f"is how a right value in another form would show: {len(absent)}.",
        f"- Runs in which a model wrote a forbidden term in words of its own: {len(own)} of {len(runs)} (section 7).",
    ]


def _when(text: str) -> float:
    from datetime import datetime

    return datetime.fromisoformat(text).timestamp()


def _yes(value: Any) -> str:
    return "yes" if value else "no"


def _cell(runs: Sequence[dict]) -> str:
    if not runs:
        return ""
    run = runs[0]
    if run["right"]["own_words"]:
        return "right" if run["right"]["everything"] else "right (own words)"
    return "wrong" if run["outcome"] == "answered" else run["outcome"]


def main(argv: Sequence[str] | None = None) -> int:
    folder = Path((argv if argv is not None else sys.argv[1:])[0])
    (folder / "REPORT.md").write_text(report(load(folder)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
