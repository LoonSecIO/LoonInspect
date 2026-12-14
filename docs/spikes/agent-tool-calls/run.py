"""Run the question set on one route with one loop; one JSON line per answer (#1138).

    cd backend && uv run --frozen python ../docs/spikes/agent-tool-calls/run.py \
        --route ollama-qwen4-35b-a3b --loop hand --out ../docs/spikes/agent-tool-calls/results/x.jsonl

The Pydantic AI loop needs its packages beside the backend's, never in its lock:
`uv run --frozen --with 'pydantic-ai-slim[openai,anthropic]==2.81.0' python ...`.
SPIKE_STATE names the seed's state file (the synthetic grant); its token is never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import sys
import time
import uuid
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
# In a checkout the backend is two levels up; in the loop container it is /app (SPIKE_BACKEND).
BACKEND = os.environ.get("SPIKE_BACKEND") or str(HERE.parents[2] / "backend")
sys.path[:0] = [BACKEND, str(HERE)]


def ollama(route) -> bool:
    return "11434" in route.base_url


async def reload(route) -> None:
    """Ollama's mlx runner grows with every prompt it keeps (app.ai.adapters.OLLAMA_GROWING_RUNNER):
    unload every loaded model, then load this one with a one-word prompt outside any measurement,
    so no question pays the load and memory stays bounded."""
    if not ollama(route):
        return
    from app.ai.adapters import _ollama_api, unload_ollama

    for _ in range(120):
        loaded = [m["name"] for m in (await _ollama_api(route.base_url, "/api/ps")).get("models", [])]
        if not loaded:
            break
        for name in loaded:
            await unload_ollama(route.base_url, name)
        await asyncio.sleep(1)
    from app.ai.adapters import _json_or_raise, _request

    root = route.base_url.removesuffix("/v1")
    body = {"model": route.model, "prompt": "OK", "stream": False, "options": {"num_predict": 1}}
    _json_or_raise(await _request("POST", root + "/api/generate", headers={}, json_body=body, transport=None,
                                  timeout_seconds=600))


async def held_bytes(route) -> int | None:
    if not ollama(route):
        return None
    from app.ai.adapters import _ollama_api

    for model in (await _ollama_api(route.base_url, "/api/ps")).get("models", []):
        if model.get("name") == route.model:
            return model.get("size")
    return None


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--route", required=True)
    parser.add_argument("--loop", choices=["hand", "pai", "classify"], default="hand")
    parser.add_argument("--questions", default="all")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--wall", type=float)
    parser.add_argument("--no-unload", action="store_true")
    parser.add_argument("--unload-every", type=int, default=10)
    parser.add_argument("--base-url", help="send this route to another endpoint (the local stub)")
    parser.add_argument("--model", help="ask for another model on this route")
    parser.add_argument("--strip", help="schema keys to strip, comma-separated; the route is renamed to match")
    parser.add_argument("--max-requests", type=int, help="stop the pass once this many model calls are spent")
    parser.add_argument("--max-dollars", type=float, help="stop the pass once this much list-price spend is estimated")
    args = parser.parse_args()

    from bridge import open_bridge
    from harness import ROUTES, Budget, dumps, record, share_rows
    from questions import QUESTIONS

    route = ROUTES[args.route]
    if args.base_url:
        route = replace(route, base_url=args.base_url)
    if args.model:
        route = replace(route, model=args.model)
    if args.strip:
        keys = tuple(args.strip.split(","))
        route = replace(route, name=f"{route.name}-strip-{'-'.join(keys)}", strip_schema=keys)
    if route.key_env and not route.key():
        raise SystemExit(f"{route.name} needs {route.key_env} in the environment")
    budget = Budget()
    if args.max_steps:
        budget = replace(budget, max_steps=args.max_steps)
    if args.max_tokens:
        budget = replace(budget, max_tokens=args.max_tokens)
    if args.wall:
        budget = replace(budget, wall_seconds=args.wall)
    if args.loop == "classify":
        budget = replace(budget, max_steps=1)

    state = json.loads(Path(os.environ["SPIKE_STATE"]).read_text())
    tenant = uuid.UUID(state["tenant"])
    bridge = await open_bridge(state)
    selected = QUESTIONS if args.questions == "all" else [q for q in QUESTIONS if q.id in args.questions.split(",")]
    expected = {q.id: await q.reference(bridge) for q in selected}

    module = importlib.import_module("loop_pai" if args.loop == "pai" else "loop_hand")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    requests = 0
    dollars = 0.0
    with out.open("a") as sink:
        for repeat in range(args.repeat):
            for number, question in enumerate(selected):
                if args.max_requests is not None and requests >= args.max_requests:
                    print(f"pass stopped: {requests} model calls reached the ceiling of {args.max_requests}", flush=True)
                    return
                if args.max_dollars is not None and dollars >= args.max_dollars:
                    print(f"pass stopped: ${dollars:.2f} reached the ceiling of ${args.max_dollars:.2f}", flush=True)
                    return
                if not args.no_unload and number % args.unload_every == 0:
                    await reload(route)
                before = await share_rows(tenant, route.base_url)
                if args.loop == "classify":
                    run = await module.answer(route, bridge, question.text, budget, tenant, classify=True)
                else:
                    run = await module.answer(route, bridge, question.text, budget, tenant)
                line = record(run, question, expected[question.id], share_rows_written=await share_rows(tenant, route.base_url) - before,
                              repeat=repeat)
                line["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                line["held_bytes"] = await held_bytes(route)
                requests += max(line["steps"], line["http_requests"] or 0)
                dollars += line["cost_usd"] or 0.0
                sink.write(dumps(line) + "\n")
                sink.flush()
                print(f"{question.id} {line['stop']:<12} correct={line['correct']!s:<5} first={line['first_tool']} "
                      f"steps={line['steps']} calls={line['tool_calls']} valid={line['calls_valid']} "
                      f"in={line['input_tokens']} out={line['output_tokens']} wall={line['wall_ms']}ms "
                      f"checked={line['checked_reply']} rows={line['share_rows']} http={line['http_requests']} "
                      f"cost={line['cost_usd']} warn={line['warnings'] or ''} | {line['reply'][:110]!r}", flush=True)
        print(f"pass done: {requests} model calls, ${dollars:.2f} estimated at list price", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
