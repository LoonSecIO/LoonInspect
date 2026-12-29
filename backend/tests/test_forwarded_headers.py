"""Whose X-Forwarded-For the server believes, as `app.serve` hands it to uvicorn.

No database. `app.serve.main()` runs with `run_uvicorn` replaced by a recorder, and what it
recorded wraps a stand-in app the way uvicorn would: the stand-in answers with the client
address and scheme it was handed, which is what the real app counts a sign-in failure
against and writes on a session and an audit record.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
import pytest
import uvicorn

from app import serve
from app.core.config import Settings

REPO = Path(__file__).resolve().parents[2]
PROXY, REAL_CLIENT = "10.0.0.5", "203.0.113.9"


async def _client_as_handed(scope, receive, send) -> None:
    if scope["type"] != "http":
        return
    body = f"{scope['client'][0]} {scope['scheme']}".encode()
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": body})


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    """Serve with these environment variables; returns the wrapped app and what start warned."""

    def serve_with(**environment: str):
        for name in ("INSTANCE_KIND", "FORWARDED_ALLOW_IPS", "TLS_MODE"):
            monkeypatch.delenv(name, raising=False)
        for name, value in environment.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(serve, "settings", Settings(_env_file=None))
        # configure_logging replaces the root handlers for the whole process, pytest's
        # capture handler among them.
        monkeypatch.setattr(serve, "configure_logging", lambda: None)
        recorded: dict = {}
        monkeypatch.setattr(serve, "run_uvicorn", lambda target, listener, **options: recorded.update(options))
        caplog.clear()
        caplog.set_level(logging.INFO, logger="app.serve")
        assert serve.main() == 0  # a warning, never a refusal
        config = uvicorn.Config(_client_as_handed, **recorded)
        config.load()
        warned = [r.getMessage() for r in caplog.records if r.name == "app.serve" and r.levelno >= logging.WARNING]
        return config.loaded_app, [message for message in warned if "FORWARDED_ALLOW_IPS" in message]

    return serve_with


async def _seen(app, peer: str, headers: dict[str, str]) -> str:
    transport = httpx.ASGITransport(app=app, client=(peer, 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:49152") as client:
        return (await client.get("/", headers=headers)).text


@pytest.mark.parametrize("trusted", [None, "127.0.0.1", "*"], ids=["as-the-shell-starts-it", "localhost", "wildcard"])
async def test_the_mac_app_believes_no_forwarded_header(served, trusted) -> None:
    """LoonInspect.app has nothing in front of it, so every caller is 127.0.0.1 and none is a
    proxy: a local process naming another address is still counted as 127.0.0.1."""
    app, warned = served(INSTANCE_KIND="mac-app", **({"FORWARDED_ALLOW_IPS": trusted} if trusted else {}))
    named = {"X-Forwarded-For": "not-an-address-9f3", "X-Forwarded-Proto": "https"}
    assert await _seen(app, "127.0.0.1", named) == "127.0.0.1 http"
    assert warned == []


async def test_a_container_believes_its_proxy_and_counts_the_address_the_proxy_saw(served) -> None:
    app, warned = served(FORWARDED_ALLOW_IPS=PROXY)
    # An appending proxy: what the caller wrote, then the address the proxy saw.
    assert await _seen(app, PROXY, {"X-Forwarded-For": f"198.51.100.10, {REAL_CLIENT}"}) == f"{REAL_CLIENT} http"
    # Anyone else's header is not believed.
    assert await _seen(app, "198.51.100.20", {"X-Forwarded-For": "198.51.100.10"}) == "198.51.100.20 http"
    assert warned == []


@pytest.mark.parametrize("trusted", ["*", "0.0.0.0/0", "::/0", f"{PROXY}, *"])
async def test_trusting_every_address_starts_with_a_warning_that_names_the_fix(served, trusted) -> None:
    app, warned = served(FORWARDED_ALLOW_IPS=trusted)
    (warning,) = warned
    assert "trusts every address" in warning and "the reverse proxy's address or subnet" in warning
    if trusted == "*":
        # What the warning is about: behind an appending proxy the caller's own entry wins.
        assert await _seen(app, PROXY, {"X-Forwarded-For": f"198.51.100.10, {REAL_CLIENT}"}) == "198.51.100.10 http"


@pytest.mark.parametrize("trusted", [None, "127.0.0.1", PROXY, "172.18.0.0/16", f"{PROXY},10.0.0.6", "not-an-address"])
def test_a_proxy_address_or_subnet_starts_without_one(served, trusted) -> None:
    _, warned = served(**({"FORWARDED_ALLOW_IPS": trusted} if trusted else {}))
    assert warned == []


def test_the_compose_file_advises_the_proxys_address_or_subnet_and_never_a_wildcard() -> None:
    lines = (REPO / "docker-compose.yml").read_text(encoding="utf-8").splitlines()
    at = next(n for n, line in enumerate(lines) if line.strip().startswith("FORWARDED_ALLOW_IPS:"))
    advice = []
    while lines[at - 1 - len(advice)].strip().startswith("#"):
        advice.insert(0, lines[at - 1 - len(advice)].strip().lstrip("# "))
    advice = " ".join(advice)
    assert "X-Forwarded-For" in advice and "subnet" in advice, advice
    assert '"*"' not in advice and "'*'" not in advice, advice
