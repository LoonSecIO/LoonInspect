"""The entrypoint's keep-alive (#399), and the setting that feeds it.

No database. uvicorn closes an idle connection after its shipped five seconds, while a
reverse proxy or load balancer reuses its connections to the app for as long as its own
idle timeout — so behind one, a keep-alive at or under that timeout is an occasional blank
502 from a healthy app. `KEEP_ALIVE_TIMEOUT_SECONDS` is the operator's lever: these pin
that it parses, that a value out of range is refused with the rule in the sentence, and
that `app.serve` hands it to uvicorn and says so on the `binding` line. And the socket
LoonInspect.app hands to `app.serve`, which is the one served.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from unittest.mock import Mock

import pytest
import uvicorn
from pydantic import ValidationError

from app import serve
from app.core import runs
from app.core.config import Settings, settings

_RULE = "a proxy's idle timeout must be shorter than the app's keep-alive"


def test_the_keep_alive_defaults_to_uvicorns_own_five_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KEEP_ALIVE_TIMEOUT_SECONDS", raising=False)
    assert Settings.model_fields["keep_alive_timeout_seconds"].default == 5
    assert Settings(_env_file=None).keep_alive_timeout_seconds == 5


def test_the_keep_alive_is_read_from_its_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    """135 is what a pod behind pods-ingress sets: that ALB idles 130 s (#401)."""
    monkeypatch.setenv("KEEP_ALIVE_TIMEOUT_SECONDS", "135")
    assert Settings(_env_file=None).keep_alive_timeout_seconds == 135


@pytest.mark.parametrize("value", ["1", "600"])
def test_the_bounds_themselves_are_accepted(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("KEEP_ALIVE_TIMEOUT_SECONDS", value)
    assert Settings(_env_file=None).keep_alive_timeout_seconds == int(value)


@pytest.mark.parametrize("value", ["0", "601"])
def test_a_keep_alive_out_of_range_is_refused_with_the_rule(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("KEEP_ALIVE_TIMEOUT_SECONDS", value)
    with pytest.raises(ValidationError, match=_RULE) as refused:
        Settings(_env_file=None)
    assert "KEEP_ALIVE_TIMEOUT_SECONDS must be between 1 and 600 seconds" in str(refused.value)


def test_the_mac_apps_socket_is_the_one_served(monkeypatch: pytest.MonkeyPatch) -> None:
    # LoonInspect.app keeps its port and hands the socket over; the container has uvicorn bind HOST and PORT.
    served: list[list[socket.socket] | None] = []

    def run(server: serve.Server, sockets: list[socket.socket] | None = None) -> None:
        served.append(sockets)
        server.started = True

    monkeypatch.setattr(serve.Server, "run", run)
    monkeypatch.setattr(serve, "configure_logging", lambda: None)
    monkeypatch.setattr(settings, "tls_mode", "off")
    with socket.socket() as held:
        assert serve.main(held) == 0 and serve.main() == 0
        assert served == [[held], None]


async def test_whoever_asked_before_the_server_was_up_is_hung_up_on(monkeypatch: pytest.MonkeyPatch) -> None:
    # On the Mac app's socket a request can wait while no server runs, and its caller give up meanwhile. This one is sent
    # while the application starts, which is when most of the wait is.
    asked: list[str] = []
    starting, may_start = asyncio.Event(), asyncio.Event()
    # Stopping the server below tells the process to accept no more runs; the tests after this one start some.
    monkeypatch.setattr(runs, "_stopping", False)
    monkeypatch.setattr(runs, "_ending", {})

    async def app(scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            await receive()
            starting.set()
            await may_start.wait()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            await send({"type": "lifespan.shutdown.complete"})
            return
        asked.append(scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})

    async def ask(path: str, sent: asyncio.Event) -> bytes:
        reader, writer = await asyncio.open_connection(*listener.getsockname())
        writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
        sent.set()
        try:
            return await reader.read()
        except ConnectionResetError:
            return b""
        finally:
            writer.close()

    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = serve.Server(uvicorn.Config(app, lifespan="on", log_config=None, access_log=False))
        running = asyncio.create_task(server.serve(sockets=[listener.dup()]))
        await asyncio.wait_for(starting.wait(), 10)
        sent = asyncio.Event()
        early = asyncio.create_task(ask("/early", sent))
        await asyncio.wait_for(sent.wait(), 10)
        may_start.set()
        assert await asyncio.wait_for(early, 10) == b""
        assert (await asyncio.wait_for(ask("/late", asyncio.Event()), 10)).startswith(b"HTTP/1.1 200")
        server.should_exit = True
        await asyncio.wait_for(running, 10)
    assert asked == ["/late"]


@pytest.mark.parametrize("ending", [BlockingIOError(), OSError(24, "Too many open files")])
def test_a_caller_who_hung_up_first_does_not_end_the_hanging_up(ending: OSError, caplog: pytest.LogCaptureFixture) -> None:
    first, second = Mock(), Mock()
    listener = Mock()
    listener.accept.side_effect = [(first, None), ConnectionAbortedError(), (second, None), ending]
    with caplog.at_level(logging.WARNING, logger="app.serve"):
        serve._hang_up_on_waiting(listener, 10)
    first.close.assert_called_once_with()
    second.close.assert_called_once_with()
    # Nobody being left is the ordinary end; anything else is said.
    assert ["could not hang up" in line for line in caplog.messages] == ([] if isinstance(ending, BlockingIOError) else [True])


def test_serve_hands_the_keep_alive_to_uvicorn_and_logs_it(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(serve, "run_uvicorn", lambda app, **kwargs: calls.append({"app": app, **kwargs}))
    # configure_logging replaces the root handlers for the whole process, pytest's
    # capture handler among them.
    monkeypatch.setattr(serve, "configure_logging", lambda: None)
    monkeypatch.setattr(settings, "tls_mode", "off")
    monkeypatch.setattr(settings, "keep_alive_timeout_seconds", 135)
    caplog.set_level(logging.INFO, logger="app.serve")

    assert serve.main() == 0

    (call,) = calls
    assert call["app"] == "app.main:app"
    assert call["timeout_keep_alive"] == 135
    (binding,) = [record for record in caplog.records if record.getMessage() == "binding"]
    assert binding.keep_alive_timeout_seconds == 135
