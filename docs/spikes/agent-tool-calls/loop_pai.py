"""The same agent loop on Pydantic AI 2.81 (#1138), for comparison with `loop_hand.py`.

Pydantic AI runs the loop. What the product must still own is attached at the three places the
library leaves open:

- the P6 gate and share-log row: a `WrapperModel` whose `request` calls `harness.gate` first;
- the P7 caps: `UsageLimits` (requests, tokens) and `Agent.run(timeout=...)`;
- the one model door: a transport that hands each HTTP request the SDK builds to
  `app.ai.adapters._request`. The OpenAI provider still takes an httpx client (deprecated, gone
  in Pydantic AI v3); the Anthropic SDK takes only httpx2, so the same transport is built twice.

The SDKs' own retries are turned off (`max_retries=0`): a retry below the wrapper would send the
prompt again without passing the gate. The transport counts every send, so a resend the library
makes below the wrapper shows up as `ungated_sends`.
"""

from __future__ import annotations

import json
import os
import time
import warnings
from collections import Counter
from typing import Any

# Pydantic AI 2.81 prints a banner on an interactive first run and then checks for updates at
# info.pydantic.dev once a day, from a daemon thread, unless one of these is set. In the product
# that is an unlogged request to an outside host; here it is simply turned off before import.
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

import httpx  # noqa: E402
import httpx2  # noqa: E402
from pydantic_ai import Agent, Tool, UsageLimits  # noqa: E402
from pydantic_ai.exceptions import (  # noqa: E402
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    OutputTokenLimitExceeded,
    RunTimedOut,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import ModelRequest, TextPart, ToolCallPart, ToolReturnPart  # noqa: E402
from pydantic_ai.models.wrapper import WrapperModel  # noqa: E402

from app.ai.adapters import AdapterError, _request  # noqa: E402
from bridge import INSTRUCTIONS  # noqa: E402
from harness import Budget, Call, Route, Run, Step, assess, gate, stripped  # noqa: E402


def door(module, seconds: float, run: Run):
    """An httpx or httpx2 transport: the SDK's request, sent through the product's one bounded door."""

    class DoorTransport(module.AsyncBaseTransport):
        async def handle_async_request(self, request):
            run.http_requests = (run.http_requests or 0) + 1
            body = json.loads(await request.aread() or b"null")
            dropped = {"host", "content-length", "accept-encoding", "connection", "transfer-encoding"}
            headers = {k: v for k, v in request.headers.items() if k.lower() not in dropped}
            reply = await _request(request.method, str(request.url), headers=headers, json_body=body, transport=None,
                                   timeout_seconds=seconds)
            return module.Response(reply.status, headers={"content-type": reply.content_type}, content=reply.body,
                                   request=request)

    return DoorTransport()


class Gated(WrapperModel):
    """Every model request passes the gate first and is measured."""

    def __init__(self, wrapped, route: Route, bridge, tenant_id, run: Run):
        super().__init__(wrapped)
        self.route, self.bridge, self.tenant_id, self.run = route, bridge, tenant_id, run

    async def request(self, messages, model_settings, model_request_parameters):
        in_prompt = {p.tool_name for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)}
        fields = await gate(self.tenant_id, self.route, in_prompt, self.bridge)
        started = time.monotonic()
        response = await super().request(messages, model_settings, model_request_parameters)
        text = "".join(p.content for p in response.parts if isinstance(p, TextPart))
        usage = response.usage
        step = Step(len(self.run.steps), int((time.monotonic() - started) * 1000), usage.input_tokens,
                    usage.output_tokens, response.finish_reason, text, fields,
                    cache_read_tokens=usage.cache_read_tokens, cache_write_tokens=usage.cache_write_tokens)
        for part in response.parts:
            if isinstance(part, ToolCallPart):
                try:
                    arguments, parsed = part.args_as_dict(), True
                except ValueError:
                    arguments, parsed = None, False
                known, valid = assess(self.bridge, part.tool_name, arguments) if parsed else (part.tool_name in self.bridge.tools, False)
                # Executed or not is filled in by the tool function; Pydantic AI answers an unknown
                # name or unparseable arguments itself, with a retry prompt.
                step.calls.append(Call(part.tool_name, arguments, known, valid, "not_executed" if parsed else "invalid_json"))
        self.run.steps.append(step)
        return response


def _tool(bridge, run: Run, definition: dict, strip: tuple[str, ...]) -> Tool:
    name = definition["name"]

    async def call(**arguments: Any) -> str:
        outcome = await bridge.call(name, arguments)
        for recorded in run.steps[-1].calls:
            if recorded.name == name and recorded.kind == "not_executed" and recorded.arguments == arguments:
                recorded.kind, recorded.status = outcome.kind, outcome.status
                recorded.raw_bytes, recorded.block_bytes = outcome.raw_bytes, outcome.block_bytes
                recorded.truncated_items, recorded.elapsed_ms = outcome.truncated_items, outcome.elapsed_ms
                break
        if outcome.ok:
            run.blocks.append(outcome.block)
        return outcome.block

    return Tool.from_schema(call, name=name, description=definition["description"],
                            json_schema=stripped(definition["parameters"], strip))


def _model(route: Route, budget: Budget, run: Run):
    if route.wire == "openai_chat":
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        client = httpx.AsyncClient(transport=door(httpx, budget.call_seconds, run), timeout=budget.call_seconds)
        provider = OpenAIProvider(base_url=route.base_url, api_key=route.key() or "local", http_client=client)
        settings: dict[str, Any] = {"max_tokens": route.max_tokens, "max_retries": 0}
        if route.temperature is not None:
            settings["temperature"] = route.temperature
        if route.reasoning_effort:
            settings["openai_reasoning_effort"] = route.reasoning_effort
        return OpenAIChatModel(route.model, provider=provider), settings
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    settings = {"max_tokens": route.max_tokens, "max_retries": 0,
                "anthropic_cache_tool_definitions": True, "anthropic_cache_instructions": True}
    if route.effort:
        settings["anthropic_effort"] = route.effort
    if route.temperature is not None:
        settings["temperature"] = route.temperature
    client = httpx2.AsyncClient(transport=door(httpx2, budget.call_seconds, run), timeout=budget.call_seconds)
    provider = AnthropicProvider(api_key=route.key(), base_url=route.base_url, http_client=client)
    return AnthropicModel(route.model, provider=provider), settings


async def answer(route: Route, bridge, question: str, budget: Budget, tenant_id) -> Run:
    run = Run(route.name, "pai", route.model)
    # Warnings are counted from the provider's construction on: the httpx client's deprecation is
    # raised there. The sampling and stale-thinking warnings come from inside the run.
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        model, settings = _model(route, budget, run)
        agent = Agent(Gated(model, route, bridge, tenant_id, run), instructions=INSTRUCTIONS,
                      tools=[_tool(bridge, run, d, route.strip_schema) for d in bridge.definitions()])
        limits = UsageLimits(request_limit=budget.max_steps, total_tokens_limit=budget.max_tokens)
        started = time.monotonic()
        try:
            result = await agent.run(question, model_settings=settings, usage_limits=limits, timeout=budget.wall_seconds)
            run.reply = str(result.output).strip()
            run.stop = "answered" if run.reply else "empty"
            if run.steps and run.steps[-1].finish == "content_filter":
                run.stop = "refusal"  # refused after some text: the text is not an answer
        except UsageLimitExceeded as exc:
            run.stop, run.error = ("step_cap" if "request" in str(exc) else "token_cap"), str(exc)[:300]
        except RunTimedOut:
            run.stop = "wall_cap"
        except AdapterError as exc:
            run.stop, run.error = f"error:{exc.kind}", exc.message
        except ModelHTTPError as exc:
            run.stop, run.error = "error:http_status", f"HTTP {exc.status_code}"
        except ModelAPIError as exc:
            run.stop, run.error = "error:model_api", f"{type(exc).__name__}: {str(exc)[:200]}"
        except ContentFilterError as exc:
            # Anthropic's stop_reason "refusal" (a safety classifier), counted apart from errors.
            run.stop, run.error = "refusal", str(exc)[:300]
        except OutputTokenLimitExceeded as exc:
            run.stop, run.error = "length", str(exc)[:300]
        except UnexpectedModelBehavior as exc:
            run.stop, run.error = "error:unexpected", str(exc)[:300]
        run.wall_ms = int((time.monotonic() - started) * 1000)
    run.warnings = dict(Counter(type(w.message).__name__ for w in seen))
    return run
