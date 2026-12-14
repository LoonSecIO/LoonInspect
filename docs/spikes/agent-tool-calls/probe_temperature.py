"""Does the product's own Anthropic request get a 400 today (#1138)? Run only with Kyle's yes.

For each model: request A is what `app.ai.adapters.build_request` writes for a feature call
(temperature 0, as every feature sets it; anthropic-version 2023-06-01), sent through the
product's `_request` door; request B is the same body without `temperature`, as a control.
max_tokens is 1, so an acceptance costs one output token. The prompt is a fixed sentence: no
fleet data. Prints each status and the API's own error type and message, never a header.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = os.environ.get("SPIKE_BACKEND") or str(HERE.parents[2] / "backend")
sys.path[:0] = [BACKEND, str(HERE)]

MODELS = ("claude-fable-5-1", "claude-opus-5-5")  # the product's default, and the spike's model


async def main() -> None:
    from app.ai.adapters import CompletionRequest, _request, build_request
    from app.ai.providers import Wire

    base = os.environ.get("SPIKE_ANTHROPIC_BASE") or "https://api.anthropic.com"
    for model in MODELS:
        req = CompletionRequest(base_url=base, model=model, prompt="Reply with OK.", api_key=os.environ["ANTHROPIC_API_KEY"],
                                max_tokens=1, temperature=0)
        url, headers, body = build_request(Wire.anthropic_messages, req)
        control = {k: v for k, v in body.items() if k != "temperature"}
        for name, sent in (("product", body), ("without temperature", control)):
            reply = await _request("POST", url, headers=headers, json_body=sent, transport=None, timeout_seconds=30)
            line = {"model": model, "request": name, "status": reply.status}
            try:
                payload = json.loads(reply.body)
            except ValueError:
                payload = {}
            if reply.status >= 300:
                error = payload.get("error") or {}
                line.update(error_type=error.get("type"), message=str(error.get("message"))[:300])
            else:
                line.update(stop_reason=payload.get("stop_reason"), usage=payload.get("usage"))
            print(json.dumps(line), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
