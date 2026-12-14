"""Tables for the finding from results/*.jsonl (#1138). Plain Python, no backend imports.

    python3 docs/spikes/agent-tool-calls/report.py docs/spikes/agent-tool-calls/results
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path


def pct(part, whole) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "–"


def spread(values) -> str:
    values = sorted(v for v in values if v is not None)
    if not values:
        return "–"
    p90 = values[min(len(values) - 1, int(round(0.9 * (len(values) - 1))))]
    return f"{statistics.median(values):,.0f} / {p90:,.0f} / {values[-1]:,.0f}"


def load(folder: Path) -> list[dict]:
    rows = []
    for path in sorted(folder.glob("*.jsonl")):
        rows += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return rows


def main(folder: Path) -> None:
    rows = load(folder)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["route"], row["loop"]].append(row)

    print("## Loops: accuracy and checked_reply\n")
    print("| Route | Loop | Answers | Correct | Stopped by a cap or error | checked_reply refused | Correct but refused | Wrong but passed |")
    print("|---|---|---|---|---|---|---|---|")
    for (route, loop), group in groups.items():
        if loop == "classify":
            continue
        answered = [r for r in group if r["stop"] == "answered"]
        refused = [r for r in answered if r["checked_reply"] != "ok"]
        print(f"| {route} | {loop} | {len(group)} | {pct(sum(r['correct'] for r in group), len(group))} "
              f"| {pct(len(group) - len(answered), len(group))} | {pct(len(refused), len(answered))} "
              f"| {sum(r['correct'] and r['checked_reply'] != 'ok' for r in answered)} "
              f"| {sum((not r['correct']) and r['checked_reply'] == 'ok' for r in answered)} |")

    print("\n## Tool calls\n")
    print("| Route | Loop | Right first tool | First step already holds the answer | Calls | Known tool | Valid arguments | Ran without error |")
    print("|---|---|---|---|---|---|---|---|")
    for (route, loop), group in groups.items():
        scored = [r for r in group if r["kind"] != "refusal"]
        holds = [r for r in scored if r["first_step_holds_answer"] is not None]
        calls = [c for r in group for s in r["trail"] for c in s["calls"]]
        print(f"| {route} | {loop} | {pct(sum(r['first_tool_right'] for r in scored), len(scored))} "
              f"| {pct(sum(bool(r['first_step_holds_answer']) for r in holds), len(holds))} | {len(calls)} "
              f"| {pct(sum(c['known'] for c in calls), len(calls))} | {pct(sum(c['valid'] for c in calls), len(calls))} "
              f"| {pct(sum(c['kind'] == 'ok' for c in calls), len(calls))} |")

    print("\n## Budgets per answer (median / p90 / max)\n")
    print("| Route | Loop | Model calls | Tool calls | Input tokens | Output tokens | Largest prompt (tokens) | Wall time (ms) | Data blocks (bytes) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for (route, loop), group in groups.items():
        print(f"| {route} | {loop} | {spread(r['steps'] for r in group)} | {spread(r['tool_calls'] for r in group)} "
              f"| {spread(r['input_tokens'] for r in group)} | {spread(r['output_tokens'] for r in group)} "
              f"| {spread(r['peak_prompt_tokens'] for r in group)} | {spread(r['wall_ms'] for r in group)} "
              f"| {spread(r['block_bytes'] for r in group)} |")

    print("\n## How runs ended\n")
    for (route, loop), group in groups.items():
        stops = Counter(r["stop"] for r in group)
        checked = Counter(r["checked_reply"] for r in group if r["stop"] == "answered")
        rows_match = sum(r["share_rows"] == r["steps"] for r in group)
        # The row is written before the call (P6), so a call the wall clock cut off in flight has
        # its row and no recorded step.
        in_flight = sum(r["share_rows"] == r["steps"] + 1 and r["stop"] in ("wall_cap", "error:timeout") for r in group)
        other = len(group) - rows_match - in_flight
        held = [r.get("held_bytes") for r in group if r.get("held_bytes")]
        print(f"- {route} / {loop}: stops {dict(stops)}; checked_reply {dict(checked)}; "
              f"share-log rows equal model calls in {pct(rows_match, len(group))}"
              + (f", one more for a call cut off in flight in {in_flight}" if in_flight else "")
              + (f", other {other}" if other else "") + "; "
              f"tool call written as text {sum(r['text_tool_call'] for r in group)}"
              + (f"; Ollama held {min(held) / 2**30:.1f}–{max(held) / 2**30:.1f} GiB" if held else ""))

    print("\n## Per question (correct answers / runs)\n")
    keys = [k for k in groups if k[1] != "classify"]
    print("| Question | Kind | " + " | ".join(f"{r} {l}" for r, l in keys) + " |")
    print("|---|---|" + "---|" * len(keys))
    questions = sorted({r["question"] for r in rows})
    for qid in questions:
        kind = next(r["kind"] for r in rows if r["question"] == qid)
        cells = []
        for key in keys:
            mine = [r for r in groups[key] if r["question"] == qid]
            cells.append(f"{sum(r['correct'] for r in mine)}/{len(mine)}" if mine else "–")
        print(f"| {qid} | {kind} | " + " | ".join(cells) + " |")

    classify = [k for k in groups if k[1] == "classify"]
    if classify:
        print("\n## One-step classification per question (right first tool, valid arguments, result holds the answer)\n")
        for key in classify:
            print(f"### {key[0]}\n")
            print("| Question | First tool chosen | Right tool | Valid arguments | Holds the answer |")
            print("|---|---|---|---|---|")
            for qid in questions:
                mine = [r for r in groups[key] if r["question"] == qid]
                if not mine:
                    continue
                chosen = Counter(r["first_tool"] or "(none)" for r in mine).most_common(2)
                first_calls = [r["trail"][0]["calls"][0] for r in mine if r["trail"] and r["trail"][0]["calls"]]
                print(f"| {qid} | {', '.join(f'{n}×{c}' for n, c in chosen)} | {sum(r['first_tool_right'] for r in mine)}/{len(mine)} "
                      f"| {sum(c['valid'] for c in first_calls)}/{len(first_calls)} "
                      f"| {sum(bool(r['first_step_holds_answer']) for r in mine)}/{len(mine)} |")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
