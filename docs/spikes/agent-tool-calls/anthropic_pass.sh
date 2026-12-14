#!/bin/sh
# The Anthropic route of #1138, run inside the loop container only, after the key arrived on
# stdin (see the finding's "How to rerun"). One keychain read covers the probe and both loops.
# Never add tracing or print the environment here: the key is in it.
set -eu

OUT=${SPIKE_OUT:-/out}
BASE=${SPIKE_ANTHROPIC_BASE:-}
CAPS="--max-steps 8 --max-tokens 100000 --max-requests 120 --max-dollars 3"

echo "== probe: the product's own request" >&2
/app/.venv/bin/python /spike/probe_temperature.py > "$OUT/anthropic-probe.jsonl"

echo "== hand-written loop" >&2
/app/.venv/bin/python /spike/run.py --route anthropic-opus-5.5 --loop hand $CAPS \
    ${BASE:+--base-url "$BASE"} --out "$OUT/anthropic-opus-5.5.hand.jsonl"

echo "== Pydantic AI loop" >&2
uv run --offline --frozen --no-sync --with "pydantic-ai-slim[openai,anthropic]==2.81.0" \
    python /spike/run.py --route anthropic-opus-5.5 --loop pai $CAPS \
    ${BASE:+--base-url "$BASE"} --out "$OUT/anthropic-opus-5.5.pai.jsonl"
