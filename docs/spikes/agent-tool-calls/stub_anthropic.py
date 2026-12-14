"""A local stand-in for Anthropic's Messages API, to test both loops' Anthropic wire without a key (#1138).

It answers on 127.0.0.1 only and refuses what the live API documents as refused for
claude-opus-5-5: sampling parameters, a forced tool_choice, disabled thinking or a thinking
budget. It also refuses a history that is not append-only (the previous request's messages, then
the previous reply's content unchanged, then one new user turn), and tool results that are split
across messages or miss a tool_use id. Each reply carries an empty thinking block with a
signature, the way current models return one, so a loop that drops or edits it is caught.

    python3 stub_anthropic.py --port 18765        # GET /stats reports what it saw

--refuse TEXT answers any question containing TEXT with stop_reason "refusal" (category cyber);
--cut TEXT answers it with stop_reason "max_tokens" and only a thinking block.
"""

from __future__ import annotations

import argparse
import json
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
CONVERSATIONS: dict[str, dict] = {}
STATS: Counter = Counter()
SEEN: dict[str, set] = {"versions": set(), "efforts": set(), "cache": set(), "keys": set()}
TRIGGERS = {"refuse": None, "cut": None}


def refuse(message: str) -> tuple[int, dict]:
    STATS["refused"] += 1
    STATS[f"refused:{message}"] += 1
    return 400, {"type": "error", "error": {"type": "invalid_request_error", "message": message}}


def first_text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


def norm(message: dict) -> tuple:
    """What the history check compares: roles, text, tool calls and results, and each thinking
    block's signature. Field order and absent optional fields do not count as edits."""
    content = message.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    out = []
    for b in blocks:
        kind = b.get("type")
        if kind == "text":
            if b.get("text"):
                out.append(("text", b["text"]))
        elif kind == "thinking":
            out.append(("thinking", b.get("signature")))
        elif kind == "tool_use":
            out.append(("tool_use", b.get("id"), b.get("name"), json.dumps(b.get("input"), sort_keys=True)))
        elif kind == "tool_result":
            out.append(("tool_result", b.get("tool_use_id")))
        else:
            out.append((kind,))
    return message.get("role"), tuple(out)


def plan(question: str) -> list[tuple[str, dict]]:
    if "Lab Jamf" in question:
        return [("list_connections", {}), ("list_runs", {"status": "failed"})]
    if "version of LoonInspect" in question:
        return [("get_instance_status", {})]
    return [("list_connections", {})]


def answer(question: str, results: dict[str, str]) -> str:
    if "version of LoonInspect" in question:
        data = json.loads(results["get_instance_status"])
        return f"LoonInspect {data['version']['version']} is running."
    if "Lab Jamf" in question:
        failed = json.loads(results["list_runs"])["items"]
        return "No, it failed." if failed else "Yes, it succeeded."
    data = json.loads(results["list_connections"])
    names = [c["name"] for c in data["items"] if not c["isActive"]]
    return f"The inactive connection is {', '.join(names)}."


def handle(body: dict, headers) -> tuple[int, dict]:
    STATS["requests"] += 1
    SEEN["versions"].add(headers.get("anthropic-version", "?"))
    SEEN["keys"].add("x-api-key" if headers.get("x-api-key") else ("bearer" if headers.get("authorization") else "none"))
    for name in ("temperature", "top_p", "top_k"):
        if name in body:
            return refuse(f"{name} is not supported on this model")
    if (body.get("tool_choice") or {}).get("type") in ("any", "tool"):
        return refuse("forced tool_choice is not supported on this model")
    thinking = body.get("thinking") or {}
    if thinking.get("type") == "disabled" or "budget_tokens" in thinking:
        return refuse("thinking cannot be disabled or budgeted on this model")
    SEEN["efforts"].add((body.get("output_config") or {}).get("effort"))
    system = body.get("system")
    if isinstance(system, list) and any(b.get("cache_control") for b in system):
        SEEN["cache"].add("system")
    if any(t.get("cache_control") for t in body.get("tools", [])):
        SEEN["cache"].add("tools")
    if body.get("cache_control"):
        SEEN["cache"].add("top-level")

    messages = body.get("messages") or []
    question = first_text(messages[0]["content"])
    with LOCK:
        state = CONVERSATIONS.get(question)
        if state is None or len(messages) == 1:
            state = CONVERSATIONS[question] = {"sent": None, "reply": None, "turn": 0}
        else:
            expected = [norm(m) for m in [*state["sent"], {"role": "assistant", "content": state["reply"]}]]
            if [norm(m) for m in messages[: len(expected)]] != expected or len(messages) != len(expected) + 1:
                return refuse("the history was edited: send the previous messages and the reply content unchanged")
            last = messages[-1]
            ids = {b["id"] for b in state["reply"] if b.get("type") == "tool_use"}
            results = {b.get("tool_use_id") for b in last["content"]} if isinstance(last["content"], list) else set()
            if last["role"] != "user" or results != ids:
                return refuse("every tool_use needs its tool_result, all in the next user message")
        state["turn"] += 1
        turn = state["turn"]
        thinking_block = {"type": "thinking", "thinking": "", "signature": f"stub-signature-{STATS['requests']}"}
        stop_details = None
        if TRIGGERS["refuse"] and TRIGGERS["refuse"] in question:
            content, stop = [thinking_block], "refusal"
            stop_details = {"type": "refusal", "category": "cyber", "explanation": "stub refusal"}
        elif TRIGGERS["cut"] and TRIGGERS["cut"] in question:
            content, stop = [thinking_block], "max_tokens"
        elif turn == 1:
            calls = plan(question)
            content = [thinking_block, {"type": "text", "text": "Checking."}] + [
                {"type": "tool_use", "id": f"toolu_stub_{STATS['requests']}_{i}", "name": name, "input": args}
                for i, (name, args) in enumerate(calls)
            ]
            stop = "tool_use"
        else:
            by_name = {}
            previous = {b["id"]: b["name"] for b in state["reply"] if b.get("type") == "tool_use"}
            for block in messages[-1]["content"]:
                text = block.get("content")
                text = text if isinstance(text, str) else first_text(text)
                by_name[previous[block["tool_use_id"]]] = text
            content = [thinking_block, {"type": "text", "text": answer(question, by_name)}]
            stop = "end_turn"
        state["sent"], state["reply"] = messages, content
    cached = 4000 if STATS["requests"] > 1 else 0
    usage = {"input_tokens": 300 * turn, "cache_creation_input_tokens": 0 if cached else 4000,
             "cache_read_input_tokens": cached, "output_tokens": 40}
    reply = {"id": f"msg_stub_{STATS['requests']}", "type": "message", "role": "assistant", "model": body.get("model"),
             "content": content, "stop_reason": stop, "stop_sequence": None, "usage": usage}
    if stop_details:
        reply["stop_details"] = stop_details
    return 200, reply


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/stats":
            self._send(200, {**STATS, **{k: sorted(map(str, v)) for k, v in SEEN.items()}})
        else:
            self._send(404, {})

    def do_POST(self):
        if self.path != "/v1/messages":
            return self._send(404, {"type": "error", "error": {"type": "not_found_error", "message": self.path}})
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        self._send(*handle(body, self.headers))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--refuse")
    parser.add_argument("--cut")
    args = parser.parse_args()
    TRIGGERS.update(refuse=args.refuse, cut=args.cut)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
