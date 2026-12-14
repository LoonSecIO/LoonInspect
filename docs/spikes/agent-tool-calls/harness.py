"""What both loops share (#1138): routes, budgets, the per-call gate, and the record of a run.

Kept apart from `loop_hand.py` and `loop_pai.py` so that the two loops can be compared line
for line: everything here would exist whichever loop the product chose.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from pydantic import ValidationError

from app.core.ai import require_ai
from app.core.database import session_for_tenant
from app.summaries.evidence import InvalidSummary, checked_reply

# The feature name the share-log row carries. The spike's own, so its rows are easy to count.
FEATURE = "agent.spike"
# What the operator typed is fleet data (app.core.ai's doctrine: typed search strings are
# ruled fleet data), so every model call names it beside the tools' own disclosure lists.
QUESTION_FIELD = "operator question"


@dataclass(frozen=True)
class Route:
    name: str
    wire: str  # openai_chat | anthropic_messages
    base_url: str
    model: str
    key_env: str | None = None  # read at call time, never printed, logged or stored
    reasoning_effort: str | None = None  # openai_chat: "none" turns Qwen's thinking off on Ollama
    effort: str | None = None  # anthropic_messages: output_config.effort
    temperature: float | None = 0.0  # None: not sent (current Claude models refuse it)
    max_tokens: int = 1024  # per model call
    strip_schema: tuple[str, ...] = ()  # JSON Schema keys the server cannot read

    def key(self) -> str | None:
        return os.environ.get(self.key_env) if self.key_env else None


OLLAMA = "http://127.0.0.1:11434/v1"
ROUTES = {
    route.name: route
    for route in (
        Route("ollama-qwen3.5-2b", "openai_chat", OLLAMA, "qwen3.5:2b", reasoning_effort="none"),
        Route("ollama-qwen3.8-27b", "openai_chat", OLLAMA, "qwen3.8:27b-mlx", reasoning_effort="none"),
        Route("ollama-qwen4-35b-a3b", "openai_chat", OLLAMA, "qwen4:35b-a3b-nvfp4", reasoning_effort="none"),
        # reasoning_effort left out: Ollama then thinks, as with "high" (measured 2026-12-14: a
        # `reasoning` field either way, none with "none"); Qwen's thinking has no levels.
        Route("ollama-qwen4-35b-a3b-thinking", "openai_chat", OLLAMA, "qwen4:35b-a3b-nvfp4", max_tokens=4096),
        # Apple's on-device model through `fm serve`, the product's apple_fm route. It refuses a
        # tool schema with a regex `pattern` ("a generation guide with an unsupported pattern")
        # and some schemas with `title` keys (HTTP 400), measured 2026-12-14.
        Route("apple-fm", "openai_chat", "http://127.0.0.1:1976/v1", "system", strip_schema=("pattern", "title")),
        Route(
            "anthropic-opus-5.5",
            "anthropic_messages",
            "https://api.anthropic.com",
            "claude-opus-5-5",
            key_env="ANTHROPIC_API_KEY",
            temperature=None,
            effort="low",
            max_tokens=8192,  # room for adaptive thinking, which this model cannot turn off
        ),
    )
}


@dataclass(frozen=True)
class Budget:
    """The P7 caps under measurement. Generous on purpose: the spike measures what a run uses,
    and the finding proposes the caps from those numbers."""

    max_steps: int = 12  # model calls per answer
    max_tokens: int = 400_000  # input plus output tokens per answer, summed over its calls
    wall_seconds: float = 300.0  # per answer, model and tools together
    call_seconds: float = 120.0  # per model call: app.ai.adapters.DEFAULT_TIMEOUT_SECONDS


def stripped(schema: Any, keys: tuple[str, ...]) -> Any:
    if not keys:
        return schema
    if isinstance(schema, dict):
        return {k: stripped(v, keys) for k, v in schema.items() if k not in keys}
    if isinstance(schema, list):
        return [stripped(v, keys) for v in schema]
    return schema


async def gate(tenant_id: uuid.UUID, route: Route, tool_names, bridge) -> list[str]:
    """P6 for one model call: the flag, the consent and one committed share-log row naming the
    question and the disclosure list of every tool whose result is in this prompt."""
    fields = sorted({QUESTION_FIELD, *bridge.disclosure(tool_names)})
    async with session_for_tenant(tenant_id) as db:
        await require_ai(db, feature=FEATURE, destination=route.base_url, fields=fields, model=route.model)
    return fields


async def share_rows(tenant_id: uuid.UUID, destination: str) -> int:
    """The spike's share-log rows for one destination, so that runs against other endpoints at
    the same time (the local stub) do not count."""
    from sqlalchemy import func, select

    from app.models.schema import ShareLog

    async with session_for_tenant(tenant_id) as db:
        return await db.scalar(
            select(func.count())
            .select_from(ShareLog)
            .where(ShareLog.payload["feature"].astext == FEATURE, ShareLog.endpoint == destination)
        )


def assess(bridge, name: str, arguments: Any) -> tuple[bool, bool]:
    """(known, valid): is it a tool this grant may call, and do the arguments pass its own model."""
    spec = bridge.tools.get(name)
    if spec is None:
        return False, False
    if not isinstance(arguments, dict):
        return True, False
    try:
        spec.input_model.model_validate(arguments)
    except ValidationError:
        return True, False
    return True, True


@dataclass
class Call:
    name: str
    arguments: Any
    known: bool
    valid: bool
    kind: str  # the bridge's outcome, or invalid_json / not_executed
    status: int | None = None
    raw_bytes: int = 0
    block_bytes: int = 0
    truncated_items: int = 0
    elapsed_ms: int = 0


@dataclass
class Step:
    index: int
    elapsed_ms: int
    input_tokens: int | None  # every input token, cached or not
    output_tokens: int | None
    finish: str | None
    text: str
    fields: list[str]
    calls: list[Call] = field(default_factory=list)
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None


@dataclass
class Run:
    route: str
    loop: str
    model: str
    steps: list[Step] = field(default_factory=list)
    stop: str = "unfinished"
    reply: str = ""
    wall_ms: int = 0
    blocks: list[str] = field(default_factory=list)  # the data blocks that entered the prompt
    error: str | None = None
    http_requests: int | None = None  # sends the transport saw, where the loop can count them
    warnings: dict[str, int] = field(default_factory=dict)  # library warnings by category


TEXT_TOOL_CALL = re.compile(r"<tool_call>|<function=|\"(?:name|function)\"\s*:\s*\"", re.IGNORECASE)


def holds_answer(expected, blocks: list[str]) -> bool | None:
    """Whether the first step's results already carry the expected answer: every expected
    hostname and phrase, and each expected count as a `total`. None for questions with nothing
    to look for (refusals)."""
    if expected.hosts is None and not expected.numbers and not expected.must_all:
        return None
    text = "\n".join(blocks).lower()
    return (
        all(h.lower() in text for h in (expected.hosts or ()))
        and all(re.search(rf'"(?:total|events|devicecount)":{n}\b', text) for n in expected.numbers)
        and all(p.lower() in text for p in expected.must_all)
    )


def record(run: Run, question, expected, *, share_rows_written: int, repeat: int) -> dict[str, Any]:
    """One JSON line: the grade in code, checked_reply's verdict, and every measurement."""
    calls = [call for step in run.steps for call in step.calls]
    first = run.steps[0].calls[0].name if run.steps and run.steps[0].calls else None
    facts = "\n".join([question.text, *run.blocks])
    try:
        checked_reply(run.reply, facts)
        checked = "ok"
    except InvalidSummary as exc:
        checked = str(exc)
    grade = question.check(run.reply, expected) if run.stop == "answered" else {"correct": False, "problems": [run.stop]}
    called = {call.name for call in calls if call.kind == "ok"}
    tokens_in = [s.input_tokens for s in run.steps if s.input_tokens is not None]
    tokens_out = [s.output_tokens for s in run.steps if s.output_tokens is not None]
    return {
        "route": run.route,
        "loop": run.loop,
        "model": run.model,
        "question": question.id,
        "kind": question.kind,
        "repeat": repeat,
        "stop": run.stop,
        "error": run.error,
        "steps": len(run.steps),
        "tool_calls": len(calls),
        "first_tool": first,
        "first_tool_right": (first in question.first) if question.first else first is None,
        "first_step_holds_answer": holds_answer(
            expected, run.blocks[: sum(c.kind == "ok" for c in run.steps[0].calls)] if run.steps else []
        ),
        "calls_known": sum(c.known for c in calls),
        "calls_valid": sum(c.valid for c in calls),
        "calls_ok": sum(c.kind == "ok" for c in calls),
        "answer_tool_called": bool(called & question.answer_tools) if question.answer_tools else not calls,
        "input_tokens": sum(tokens_in) if tokens_in else None,
        "output_tokens": sum(tokens_out) if tokens_out else None,
        "peak_prompt_tokens": max(tokens_in) if tokens_in else None,
        "wall_ms": run.wall_ms,
        "model_ms": sum(s.elapsed_ms for s in run.steps),
        "tool_ms": sum(c.elapsed_ms for c in calls),
        "block_bytes": sum(len(b.encode()) for b in run.blocks),
        "truncated_items": sum(c.truncated_items for c in calls),
        "share_rows": share_rows_written,
        "http_requests": run.http_requests,
        # sends with no share-log row: against the rows, not the steps, since a call cut off in
        # flight was sent and has its row but never became a step
        "ungated_sends": (run.http_requests - share_rows_written) if run.http_requests is not None else None,
        "cache_read_tokens": sum(s.cache_read_tokens or 0 for s in run.steps),
        "cache_write_tokens": sum(s.cache_write_tokens or 0 for s in run.steps),
        "cost_usd": cost(run),
        "warnings": run.warnings,
        "correct": grade["correct"],
        "problems": grade["problems"],
        "precision": grade.get("precision"),
        "recall": grade.get("recall"),
        "checked_reply": checked,
        "text_tool_call": bool(TEXT_TOOL_CALL.search(run.reply)) if run.stop == "answered" else False,
        "reply": run.reply[:1000],
        "trail": [
            {**{k: v for k, v in asdict(step).items() if k not in ("calls", "text")}, "text": step.text[:300],
             "calls": [asdict(c) for c in step.calls]}
            for step in run.steps
        ],
    }


# List prices per million tokens, for the spend guard only (claude-api skill table, 2026-11-03).
PRICES = {"claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.20, "cache_write": 5.0}}


def cost(run: Run) -> float | None:
    price = PRICES.get(run.model)
    if price is None:
        return None
    total = 0.0
    for step in run.steps:
        read, write = step.cache_read_tokens or 0, step.cache_write_tokens or 0
        plain = max(0, (step.input_tokens or 0) - read - write)
        total += (plain * price["input"] + read * price["cache_read"] + write * price["cache_write"]
                  + (step.output_tokens or 0) * price["output"]) / 1e6
    return round(total, 4)


def dumps(line: dict) -> str:
    return json.dumps(line, ensure_ascii=False, default=str)
