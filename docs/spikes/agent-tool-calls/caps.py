"""The P7 caps from the results (#1138): what each candidate cap would cost in right answers, and
what the failures spent before a measuring cap stopped them.

    python3 caps.py results
"""
import json, glob, sys
from collections import defaultdict
rows = [json.loads(l) for f in sorted(glob.glob(sys.argv[1] + "/*.jsonl")) for l in open(f)]
groups = defaultdict(list)
for r in rows:
    if r["loop"] != "classify" and "-strip-" not in r["route"]:
        groups[(r["route"].replace("ollama-", ""), r["loop"])].append(r)

def q(values, p):
    v = sorted(values)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))] if v else None

print("| Route | Loop | Correct | Steps, correct: max (p95) | Correct lost at 4 / 6 / 8 steps | Input tokens, correct: p95 / max | Lost at 50k / 100k | Wall s, correct: p95 / max | Lost at 30 / 60 / 120 s | Failed runs ended by a cap | Their median input tokens / wall s |")
print("|---|---|---|---|---|---|---|---|---|---|---|")
for (route, loop), g in groups.items():
    ok = [r for r in g if r["correct"]]
    if not ok:
        continue
    bad = [r for r in g if not r["correct"]]
    capped = [r for r in bad if r["stop"] in ("step_cap", "token_cap", "wall_cap", "error:timeout")]
    steps = [r["steps"] for r in ok]; tok = [r["input_tokens"] for r in ok]; wall = [r["wall_ms"] / 1000 for r in ok]
    lost = lambda vals, cap: sum(v > cap for v in vals)
    print(f"| {route} | {loop} | {len(ok)}/{len(g)} | {max(steps)} ({q(steps, .95)}) | {lost(steps, 4)} / {lost(steps, 6)} / {lost(steps, 8)} "
          f"| {q(tok, .95):,} / {max(tok):,} | {lost(tok, 50_000)} / {lost(tok, 100_000)} "
          f"| {q(wall, .95):.1f} / {max(wall):.1f} | {lost(wall, 30)} / {lost(wall, 60)} / {lost(wall, 120)} "
          f"| {len(capped)} | {q([r['input_tokens'] for r in capped], .5) or 0:,} / {(q([r['wall_ms'] for r in capped], .5) or 0) / 1000:.0f} |")

print()
for (route, loop), g in groups.items():
    ok = [r for r in g if r["correct"]]
    if ok:
        calls = [s["elapsed_ms"] / 1000 for r in ok for s in r["trail"]]
        print(f"{route} {loop}: tool calls in a correct answer max {max(r['tool_calls'] for r in ok)}; slowest model call in a correct answer {max(calls):.1f} s")
