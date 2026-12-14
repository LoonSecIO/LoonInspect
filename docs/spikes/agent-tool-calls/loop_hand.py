"""The agent loop written here (#1138), on the product's own model door.

Every model call goes through `app.ai.adapters._request`: one bounded exchange (wall timeout,
1 MiB reply cap, no redirects, the two process-wide slots, the account's one turn, the Mac
app's listener proof). Before each call, `harness.gate` commits the call's own share-log row.
The loop owns the P7 caps directly: steps, tokens and wall time are plain counters here.

Two wires, the two the product already speaks: OpenAI chat completions (Ollama, `fm serve`)
and Anthropic Messages. Tool results go back as each wire's tool-result message, carrying the
bridge's sanitised data block and nothing else (P2, P3).
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any

from app.ai.adapters import AdapterError, _headers, _json_or_raise, _request
from app.ai.providers import Wire
from harness import Budget, Call, Route, Run, Step, assess, gate, stripped

from bridge import INSTRUCTIONS


@dataclass
class Turn:
    text: str
    calls: list[tuple[str, str, Any, bool]]  # (id, name, arguments, parsed)
    input_tokens: int | None
    output_tokens: int | None
    finish: str | None
    keep: Any = None  # what the wire must send back as the assistant's turn
    cache_read: int | None = None
    cache_write: int | None = None
    detail: str | None = None  # a refusal's category


@dataclass
class OpenAIChat:
    route: Route
    tools: list[dict]
    messages: list[dict] = field(default_factory=list)

    def start(self, question: str) -> None:
        self.messages = [{"role": "system", "content": INSTRUCTIONS}, {"role": "user", "content": question}]

    def request(self) -> tuple[str, dict, dict]:
        body: dict[str, Any] = {
            "model": self.route.model,
            "messages": self.messages,
            "tools": [{"type": "function", "function": {**t, "parameters": stripped(t["parameters"], self.route.strip_schema)}}
                      for t in self.tools],
            "max_tokens": self.route.max_tokens,
            "stream": False,
        }
        if self.route.temperature is not None:
            body["temperature"] = self.route.temperature
        if self.route.reasoning_effort:
            body["reasoning_effort"] = self.route.reasoning_effort
        headers = {"Content-Type": "application/json", **_headers(Wire.openai_chat, self.route.key())}
        return self.route.base_url.rstrip("/") + "/chat/completions", headers, body

    def read(self, payload: dict) -> Turn:
        choice = (payload.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        calls = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") or {}
            arguments, parsed = function.get("arguments"), True
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments) if arguments.strip() else {}
                except ValueError:
                    parsed = False
            calls.append((call.get("id") or f"call_{index}", function.get("name") or "", arguments, parsed))
        usage = payload.get("usage") or {}
        keep = {"role": "assistant", "content": message.get("content") or "", "tool_calls": message.get("tool_calls") or []}
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        return Turn(message.get("content") or "", calls, usage.get("prompt_tokens"), usage.get("completion_tokens"),
                    choice.get("finish_reason"), keep, cache_read=cached)

    def answer(self, turn: Turn, results: list[tuple[str, str, bool]]) -> None:
        self.messages.append(turn.keep)
        self.messages.extend({"role": "tool", "tool_call_id": call_id, "content": block} for call_id, block, _ in results)


@dataclass
class AnthropicMessages:
    route: Route
    tools: list[dict]
    messages: list[dict] = field(default_factory=list)

    def start(self, question: str) -> None:
        self.messages = [{"role": "user", "content": question}]

    def request(self) -> tuple[str, dict, dict]:
        body: dict[str, Any] = {
            "model": self.route.model,
            "max_tokens": self.route.max_tokens,
            # Tools render before the system prompt, so one breakpoint here caches both.
            "system": [{"type": "text", "text": INSTRUCTIONS, "cache_control": {"type": "ephemeral"}}],
            "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in self.tools],
            "messages": self.messages,
        }
        if self.route.effort:
            body["output_config"] = {"effort": self.route.effort}
        if self.route.temperature is not None:
            body["temperature"] = self.route.temperature
        headers = {"Content-Type": "application/json", **_headers(Wire.anthropic_messages, self.route.key())}
        return self.route.base_url.rstrip("/") + "/v1/messages", headers, body

    def read(self, payload: dict) -> Turn:
        blocks = payload.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        calls = [(b.get("id"), b.get("name") or "", b.get("input"), True) for b in blocks if b.get("type") == "tool_use"]
        usage = payload.get("usage") or {}
        input_tokens = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        details = payload.get("stop_details") or {}
        # The whole content goes back, thinking blocks included: current models refuse a
        # history whose thinking was edited.
        return Turn(text, calls, input_tokens, usage.get("output_tokens"), payload.get("stop_reason"),
                    {"role": "assistant", "content": blocks}, usage.get("cache_read_input_tokens"),
                    usage.get("cache_creation_input_tokens"), details.get("category"))

    def answer(self, turn: Turn, results: list[tuple[str, str, bool]]) -> None:
        self.messages.append(turn.keep)
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": block, "is_error": not ok} for call_id, block, ok in results
        ]})


WIRES = {"openai_chat": OpenAIChat, "anthropic_messages": AnthropicMessages}


async def answer(route: Route, bridge, question: str, budget: Budget, tenant_id, *, classify: bool = False) -> Run:
    """One question, model and tools alternating until a plain answer or a cap.

    `classify` stops after the first model call and its tool calls: the one-step use the
    on-device route is ruled to (#1138)."""
    run = Run(route.name, "classify" if classify else "hand", route.model)
    wire = WIRES[route.wire](route, bridge.definitions())
    wire.start(question)
    started = time.monotonic()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget.wall_seconds
    in_prompt: set[str] = set()  # tools whose results the next prompt carries
    spent = 0
    pending_bytes = 0
    try:
        async with asyncio.timeout(budget.wall_seconds):
            for index in range(budget.max_steps):
                if run.steps and spent + (run.steps[-1].input_tokens or 0) + pending_bytes // 3 > budget.max_tokens:
                    run.stop = "token_cap"
                    break
                fields = await gate(tenant_id, route, in_prompt, bridge)
                url, headers, body = wire.request()
                call_started = time.monotonic()
                reply = await _request("POST", url, headers=headers, json_body=body, transport=None,
                                       timeout_seconds=min(budget.call_seconds, max(1.0, deadline - loop.time())))
                turn = wire.read(_json_or_raise(reply))
                step = Step(index, int((time.monotonic() - call_started) * 1000), turn.input_tokens, turn.output_tokens,
                            turn.finish, turn.text, fields, cache_read_tokens=turn.cache_read, cache_write_tokens=turn.cache_write)
                run.steps.append(step)
                spent += (turn.input_tokens or 0) + (turn.output_tokens or 0)
                if turn.finish == "refusal":
                    run.stop, run.error = "refusal", turn.detail
                    break
                if turn.finish in ("length", "max_tokens"):
                    # A call cut off mid-way may carry half its arguments: run nothing.
                    run.stop = "length"
                    break
                if not turn.calls:
                    run.reply = turn.text.strip()
                    run.stop = "answered" if run.reply else f"empty:{turn.finish}"
                    break
                results = []
                pending_bytes = 0
                for call_id, name, arguments, parsed in turn.calls:
                    known, valid = assess(bridge, name, arguments) if parsed else (name in bridge.tools, False)
                    if not parsed:
                        block = json.dumps({"error": "The tool arguments were not valid JSON."})
                        step.calls.append(Call(name, None, known, False, "invalid_json"))
                        results.append((call_id, block, False))
                        continue
                    outcome = await bridge.call(name, arguments)
                    step.calls.append(Call(name, arguments, known, valid, outcome.kind, outcome.status, outcome.raw_bytes,
                                           outcome.block_bytes, outcome.truncated_items, outcome.elapsed_ms))
                    results.append((call_id, outcome.block, outcome.ok))
                    pending_bytes += outcome.block_bytes
                    if outcome.ok:
                        run.blocks.append(outcome.block)
                        in_prompt.add(name)
                if classify:
                    run.stop = "classified"
                    break
                wire.answer(turn, results)
            else:
                run.stop = "step_cap"
    except TimeoutError:
        run.stop = "wall_cap"
    except AdapterError as exc:
        run.stop, run.error = f"error:{exc.kind}", exc.message
    run.wall_ms = int((time.monotonic() - started) * 1000)
    return run
