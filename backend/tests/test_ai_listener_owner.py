"""In the Mac app, an AI call to a loopback address goes only to a program of this macOS account.

Every user account on a Mac shares 127.0.0.1, so the port a card names (1976 for `fm serve`,
11434 for Ollama) belongs to whichever account's program bound it. The adapters' one door asks
lsof whether this account is listening at the address the call would reach, dials only an address
it proved, and otherwise refuses as `listener_unverified` before anything is built or sent. A
container's loopback is its own, so a container is not asked.

The listeners here are opened by this test process on free loopback ports, the other addresses
are answered by a mock transport, and the well-known ports are never dialled. The lsof cases run
only on macOS. A listener held by another account cannot be opened from one account, so that
case is the one these tests cannot show.
"""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
from dataclasses import replace

import httpx
import pytest

from app.ai import adapters, host_detect
from app.ai.adapters import (
    LISTENER_NOT_THIS_ACCOUNT,
    LISTENER_UNCHECKED,
    LISTENER_UNVERIFIED,
    AdapterError,
    CompletionRequest,
    complete,
    discover_ollama,
    list_models,
)
from app.ai.providers import Wire

KEY = "listener-owner-made-up-key"
REPLY = {"model": "m", "choices": [{"message": {"content": "answered"}, "finish_reason": "stop"}]}
macos = pytest.mark.skipif(sys.platform != "darwin", reason="lsof's answer is the Mac app's, so it is read on macOS")


@pytest.fixture(autouse=True)
def fresh_answers(monkeypatch):
    """Each test asks lsof afresh rather than reading another test's cached answer."""
    monkeypatch.setattr(host_detect, "_listeners", {})


@pytest.fixture
def mac_app(monkeypatch):
    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: True)


def _free_port(host: str = "127.0.0.1") -> tuple[socket.socket, int]:
    """A port bound here and never listened on: nothing can answer at it while the socket lives."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    held = socket.socket(family, socket.SOCK_STREAM)
    held.bind((host, 0))
    return held, held.getsockname()[1]


class Recorder:
    """A provider that records every request it is handed."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/api/ps"):
            return httpx.Response(200, json={"models": []})
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "m"}]})
        return httpx.Response(200, json=REPLY)


def _request(base_url: str) -> CompletionRequest:
    return CompletionRequest(base_url=base_url, model="m", prompt="facts that must not leave", api_key=KEY)


# --- the lookup -------------------------------------------------------------------------------


@macos
@pytest.mark.parametrize(
    ("bound", "dialled", "answers"),
    [
        ("127.0.0.1", "127.0.0.1", True),
        ("127.0.0.1", "::1", False),
        ("0.0.0.0", "127.0.0.1", True),
        ("::1", "::1", True),
        ("::1", "127.0.0.1", False),
    ],
)
async def test_a_listener_this_process_opens_is_this_accounts_where_it_answers(bound, dialled, answers):
    family = socket.AF_INET6 if ":" in bound else socket.AF_INET
    listener = socket.socket(family, socket.SOCK_STREAM)
    listener.bind((bound, 0))
    listener.listen()
    try:
        assert await host_detect.listening_in_this_account(dialled, listener.getsockname()[1]) is answers
    finally:
        listener.close()


@macos
async def test_a_port_nothing_listens_on_is_not_this_accounts():
    held, port = _free_port()
    try:
        assert await host_detect.listening_in_this_account("127.0.0.1", port) is False
    finally:
        held.close()


def test_lsof_lines_are_read_by_family_and_port(monkeypatch):
    # The shape lsof 4.91 printed on macOS 27.3 for a process listening on 127.0.0.1, ::1 and *.
    printed = "p2279\nf3\ntIPv4\nn127.0.0.1:6000\nf5\ntIPv6\nn[::1]:6000\nf6\ntIPv6\nn*:6000\nf7\ntIPv4\nn*:60001\n"
    monkeypatch.setattr(
        host_detect.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=printed, stderr="")
    )
    assert host_detect._own_listeners(6000) == (("IPv4", "127.0.0.1"), ("IPv6", "::1"), ("IPv6", "*"))


@pytest.mark.parametrize(
    ("returncode", "stderr", "expected"),
    [(1, "", ()), (1, "lsof: unknown service notaport for tcp\n", None), (2, "", None)],
)
def test_lsof_that_finds_nothing_is_told_apart_from_lsof_that_failed(monkeypatch, returncode, stderr, expected):
    monkeypatch.setattr(
        host_detect.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, returncode, stdout="", stderr=stderr),
    )
    assert host_detect._own_listeners(6000) == expected


def test_lsof_missing_cannot_say(monkeypatch):
    monkeypatch.setattr(host_detect, "LSOF", "/nonexistent/lsof")
    assert host_detect._own_listeners(6000) is None


@pytest.mark.parametrize(
    ("dialled", "family", "bound", "answers"),
    [
        ("127.0.0.1", "IPv4", "*", True),
        ("127.0.0.1", "IPv6", "*", True),  # dual-stack; lsof does not show v6-only
        ("::1", "IPv4", "*", False),
        ("::1", "IPv6", "*", True),
        ("127.0.0.1", "IPv6", "::ffff:127.0.0.1", True),
        ("127.0.0.2", "IPv4", "127.0.0.1", False),
    ],
)
def test_which_bound_address_takes_a_connection(dialled, family, bound, answers):
    dialled_address = host_detect._plain(host_detect.ipaddress.ip_address(dialled))
    assert host_detect._answers(dialled_address, family, bound) is answers


async def test_a_burst_of_calls_asks_lsof_once_per_port(monkeypatch):
    runs = []

    def run(*args, **kwargs):
        runs.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="p1\nf3\ntIPv4\nn127.0.0.1:6000\n", stderr="")

    monkeypatch.setattr(host_detect.subprocess, "run", run)
    answers = [await host_detect.listening_in_this_account("127.0.0.1", 6000) for _ in range(5)]
    assert answers == [True] * 5 and len(runs) == 1
    monkeypatch.setattr(host_detect, "LISTENER_CACHE_SECONDS", 0)
    host_detect._listeners.clear()
    await host_detect.listening_in_this_account("127.0.0.1", 6000)
    await host_detect.listening_in_this_account("127.0.0.1", 6000)
    assert len(runs) == 3, "an answer is not believed past its cache time"


# --- the door ---------------------------------------------------------------------------------


@macos
async def test_the_mac_app_sends_to_a_listener_this_account_opened(mac_app):
    received: list[tuple[str, dict[str, str], str]] = []

    async def own_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        request_line, *lines = head.strip().split("\r\n")
        headers = {name.lower(): value.strip() for name, value in (line.split(":", 1) for line in lines)}
        body = (await reader.readexactly(int(headers.get("content-length", "0")))).decode()
        received.append((request_line, headers, body))
        reply = json.dumps(REPLY).encode()
        writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nconnection: close\r\n")
        writer.write(f"content-length: {len(reply)}\r\n\r\n".encode() + reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(own_server, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        result = await complete(Wire.openai_chat, _request(f"http://127.0.0.1:{port}/v1"))
    finally:
        server.close()
        await server.wait_closed()
    assert result.content == "answered"
    ((request_line, headers, body),) = received
    assert request_line.startswith("POST /v1/chat/completions")
    assert headers["authorization"] == f"Bearer {KEY}" and "facts that must not leave" in body


@macos
async def test_the_mac_app_sends_nothing_where_no_program_of_this_account_listens(mac_app):
    provider = Recorder()
    held, port = _free_port()
    try:
        with pytest.raises(AdapterError) as refused:
            await complete(Wire.openai_chat, _request(f"http://127.0.0.1:{port}/v1"), transport=httpx.MockTransport(provider))
    finally:
        held.close()
    assert refused.value.kind == LISTENER_UNVERIFIED
    assert refused.value.message == LISTENER_NOT_THIS_ACCOUNT.format(where=f"127.0.0.1:{port}", port=port)
    assert provider.requests == []


@pytest.mark.parametrize("call", ["complete", "list_models", "discover_ollama"])
async def test_every_call_through_the_door_is_refused_before_its_key_or_facts_leave(mac_app, monkeypatch, call):
    async def nobody(address, port):
        return False

    monkeypatch.setattr(host_detect, "listening_in_this_account", nobody)
    provider = Recorder()
    transport = httpx.MockTransport(provider)
    base = "http://127.0.0.1:6001/v1"
    with pytest.raises(AdapterError) as refused:
        if call == "complete":
            await complete(Wire.openai_chat, _request(base), transport=transport)
        elif call == "list_models":
            await list_models(Wire.openai_chat, base, KEY, transport=transport)
        else:
            await discover_ollama(base, {"preferences": ["m"]}, api_key=KEY, transport=transport)
    assert refused.value.kind == LISTENER_UNVERIFIED
    assert "another user account on this Mac may hold that port" in refused.value.message
    assert provider.requests == []


async def test_lsof_that_cannot_answer_refuses_with_its_own_sentence(mac_app, monkeypatch):
    monkeypatch.setattr(host_detect, "_own_listeners", lambda port: None)
    provider = Recorder()
    with pytest.raises(AdapterError) as refused:
        await complete(Wire.openai_chat, _request("http://[::1]:6002/v1"), transport=httpx.MockTransport(provider))
    assert refused.value.kind == LISTENER_UNVERIFIED
    assert refused.value.message == LISTENER_UNCHECKED.format(where="[::1]:6002", port=6002)
    assert provider.requests == []


async def test_a_name_for_loopback_is_dialled_at_the_address_proved(mac_app, monkeypatch):
    held, port = _free_port()
    asked: list[str] = []

    async def only_ipv4(address, port):
        asked.append(address)
        return address == "127.0.0.1"

    monkeypatch.setattr(host_detect, "listening_in_this_account", only_ipv4)
    provider = Recorder()
    try:
        await complete(Wire.openai_chat, _request(f"http://localhost:{port}/v1"), transport=httpx.MockTransport(provider))
    finally:
        held.close()
    assert "127.0.0.1" in asked
    ((request,),) = [provider.requests]
    assert request.url.host == "127.0.0.1", "pinned to the proved address, not whichever localhost answers first"
    assert request.headers["host"] == f"localhost:{port}"


async def test_a_name_is_looked_up_as_it_will_be_dialled_before_it_is_taken_for_another_machine(mac_app, monkeypatch):
    """`fa\u00df.example` is dialled as `xn--fa-hia.example`. Python would look up `fass.example`."""

    async def lookup(name, port, **kwargs):
        address = {"fass.example": "203.0.113.7", "xn--fa-hia.example": "127.0.0.1"}[name.decode()]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    async def nobody(address, port):
        return False

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    monkeypatch.setattr(host_detect, "listening_in_this_account", nobody)
    provider = Recorder()
    with pytest.raises(AdapterError) as refused:
        await complete(Wire.openai_chat, _request("https://fa\u00df.example/v1"), transport=httpx.MockTransport(provider))
    assert refused.value.kind == LISTENER_UNVERIFIED and "fa\u00df.example:443" in refused.value.message
    assert provider.requests == []


async def test_a_loopback_address_written_as_one_long_number_is_still_loopback(mac_app, monkeypatch):
    """The C library reads it as 127.0.0.1. Python will not ask it about a label that long as a `str`."""

    async def nobody(address, port):
        return False

    monkeypatch.setattr(host_detect, "listening_in_this_account", nobody)
    provider = Recorder()
    with pytest.raises(AdapterError) as refused:
        await complete(Wire.openai_chat, _request(f"https://0x{'0' * 54}7f000001/v1"), transport=httpx.MockTransport(provider))
    assert refused.value.kind == LISTENER_UNVERIFIED and provider.requests == []


async def test_an_address_already_pinned_is_kept_whatever_its_name_says_now(mac_app, monkeypatch):
    async def lookup(name, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    provider = Recorder()
    pinned = replace(_request("https://model.internal/v1"), connect_ip="10.1.2.3")
    await complete(Wire.openai_chat, pinned, transport=httpx.MockTransport(provider))
    assert [request.url.host for request in provider.requests] == ["10.1.2.3"]


async def test_a_destination_that_is_not_loopback_is_not_asked_about(mac_app, monkeypatch):
    async def never(address, port):
        raise AssertionError("only a loopback destination is shared between accounts")

    monkeypatch.setattr(host_detect, "listening_in_this_account", never)
    provider = Recorder()
    await complete(Wire.openai_chat, _request("https://203.0.113.7/v1"), transport=httpx.MockTransport(provider))
    assert len(provider.requests) == 1


async def test_a_container_never_asks_whose_listener_it_is(monkeypatch):
    async def never(address, port):
        raise AssertionError("a container's loopback is its own")

    monkeypatch.setattr(host_detect, "is_native_mac_app", lambda: False)
    monkeypatch.setattr(host_detect, "listening_in_this_account", never)
    provider = Recorder()
    await complete(Wire.openai_chat, _request("http://127.0.0.1:6003/v1"), transport=httpx.MockTransport(provider))
    (request,) = provider.requests
    assert request.headers["authorization"] == f"Bearer {KEY}"


async def test_the_context_window_probe_passes_the_refusal_on_rather_than_reporting_no_window(mac_app, monkeypatch):
    async def nobody(address, port):
        return False

    monkeypatch.setattr(host_detect, "listening_in_this_account", nobody)
    provider = Recorder()
    with pytest.raises(AdapterError) as refused:
        await adapters.pinned_window(
            Wire.openai_chat,
            "http://127.0.0.1:6004/v1",
            "m",
            key=KEY,
            host=None,
            transport=httpx.MockTransport(provider),
            ollama=True,
        )
    assert refused.value.kind == LISTENER_UNVERIFIED and provider.requests == []
