"""Saved Base URL checks at client construction and when connecting to either MDM.

`app.core.egress.validate_mdm_base_url` judges a connection's URL when it is saved. The setting it reads,
ALLOW_INSECURE_MDM_BASE_URL, belongs to the process and the URL to the row, so the row is judged again where a run's
client is built. The HTTP pool checks the destination each time it needs a new socket.

No database and no network. What each kind of run records and answers is in test_mdm_base_url_at_run_db.py.
"""

from __future__ import annotations

import asyncio
import json
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpcore
import pytest

from app.core.config import Settings, settings
from app.core.egress import refuse_blocked_resolution
from app.mdm import service
from app.mdm.addigy import client as addigy
from app.mdm.addigy.connection import client_for_run as addigy_client
from app.mdm.credentials import CredentialUnusable
from app.mdm.factory import check_connection, get_mdm_client, keep_sign_in
from app.mdm.jamf import sign_in
from app.mdm.jamf.sign_in import SIGN_INS
from app.schemas.payload import MdmProvider


def _row(base_url: str, mode: str = "no_cache") -> SimpleNamespace:
    return SimpleNamespace(
        id=1,
        tenant_id="tenant",
        name="lab",
        provider="jamf",
        base_url=base_url,
        user_agent_override=None,
        token_cache_mode=mode,
        credentials_encrypted=json.dumps({"client_id": "client", "client_secret": "secret"}),
    )


@pytest.fixture(autouse=True)
def opt_in_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", False)


@pytest.mark.parametrize(
    ("url", "because"),
    [
        ("http://jamf.example.com", "Set ALLOW_INSECURE_MDM_BASE_URL=true"),
        ("https://169.254.169.254", "link-local"),
        ("https://127.0.0.1:8443", "loopback address"),
        ("https://localhost:8443", "loopback name"),
        ("https://localhost.:8443", "loopback name"),
        ("https://[::1%.]:8443", "loopback address"),
        ("https://jamf.example.com/?a=1", "query string"),
    ],
)
async def test_security_a_saved_url_no_save_would_accept_builds_no_client(url: str, because: str) -> None:
    """SECURITY: neither a run nor a held sign-in gets a client, so nothing can carry the client secret there."""
    for build in (get_mdm_client, keep_sign_in):
        with pytest.raises(CredentialUnusable) as refused:
            build(_row(url, "cache_and_hold"))
        said = str(refused.value)
        assert '"lab"' in said and "Settings › Connections" in said, "it names the connection and where to change it"
        assert because in said
    assert SIGN_INS.get("tenant", 1) is None


def _reply(**fields) -> bytes:
    body = json.dumps(fields).encode()
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body


@pytest.fixture
async def network(monkeypatch):
    """Keep the real clients, proxy selection, pool and HTTP protocol. Replace DNS, TCP and TLS."""
    net = SimpleNamespace(
        answers=["10.0.5.20"],
        peer="10.0.5.20",
        lookups=[],
        connects=[],
        tls=[],
        writes=[],
        closed=0,
        replies=[_reply(access_token="test-token", expires_in=180)],
    )
    monkeypatch.setenv("no_proxy", "*")

    async def lookup(host, port, **kwargs):
        net.lookups.append(host)
        if isinstance(net.answers, OSError):
            raise net.answers
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in net.answers]

    class Socket(httpcore.AsyncMockStream):
        def get_extra_info(self, info):
            if info == "server_addr":
                return (net.peer, 443) if net.peer else None
            return super().get_extra_info(info)

        async def start_tls(self, ssl_context, server_hostname=None, *args, **kwargs):
            net.tls.append(server_hostname)
            return self

        async def write(self, buffer, *args, **kwargs):
            net.writes.append(buffer)

        async def aclose(self):
            net.closed += 1
            await super().aclose()

    async def connect(self, host, port, **kwargs):
        net.connects.append((host, port))
        return Socket(net.replies)

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    try:
        yield net
    finally:
        await SIGN_INS.forget("tenant", 1)


@pytest.mark.parametrize("provider", ["Jamf Pro", "Addigy"])
async def test_a_run_checks_every_answer_before_connecting(network, provider):
    url = "https://faß.example:8443"
    await refuse_blocked_resolution(url)
    network.answers.append("127.0.0.1")
    with pytest.raises(CredentialUnusable, match=provider) as refused:
        if provider == "Jamf Pro":
            await get_mdm_client(_row(url)).sign_in()
        else:
            client = addigy_client(_addigy(url))
            async with client.http() as http:
                await client.identify(http)
    assert "Settings › Connections" in str(refused.value) and "DNS" in str(refused.value)
    assert "Every IPv4 and IPv6 answer must be allowed" in str(refused.value)
    assert "secret" not in str(refused.value) and "not-a-real-token" not in str(refused.value)
    assert network.lookups == ["xn--fa-hia.example"] * 2
    assert not network.connects and not network.writes


async def test_an_open_connection_needs_no_lookup_but_a_held_token_on_a_new_socket_does(network):
    row = _row("https://jamf.example:8443", "cache_and_hold")
    network.replies.append(_reply(version="11").replace(b"200 OK", b"200 OK\r\nConnection: close"))
    await get_mdm_client(row).sign_in()
    client = get_mdm_client(row)
    async with client.http() as http:
        assert await client.fetch_version(http) == "11"
    assert network.lookups == network.tls == ["jamf.example"]
    assert network.connects == [("jamf.example", 8443)]
    assert b"Host: jamf.example:8443" in b"".join(network.writes)
    assert b"Bearer test-token" in b"".join(network.writes)

    # The server closed the socket but the held token is still live.
    network.answers = ["::1"]
    network.writes.clear()
    client = get_mdm_client(row)
    async with client.http() as http:
        with pytest.raises(CredentialUnusable, match="blocked address"):
            await client.fetch_version(http)
    assert network.lookups == ["jamf.example"] * 2
    assert len(network.connects) == 1 and not network.writes


async def test_perpetual_renewal_reports_a_refusal_and_backs_off(network, monkeypatch, caplog):
    backed_off = asyncio.Event()

    async def wait(delay):
        if delay == sign_in.RENEWAL_BACKOFF_START_SECONDS:
            backed_off.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(sign_in, "_sleep", wait)
    network.answers = ["127.0.0.1"]
    keep_sign_in(_row("https://jamf.example", "perpetual"))
    await asyncio.wait_for(backed_off.wait(), 2)
    assert "blocked address" in caplog.text and "Check DNS" in caplog.text and "secret" not in caplog.text
    assert not network.connects and not network.writes


async def test_cancelling_a_lookup_releases_the_shared_sign_in(network, monkeypatch):
    row = _row("https://jamf.example", "cache_and_hold")
    resolving = asyncio.Event()

    async def silent(*args, **kwargs):
        resolving.set()
        await asyncio.Event().wait()

    with monkeypatch.context() as patch:
        patch.setattr(asyncio.get_running_loop(), "getaddrinfo", silent)
        signing_in = asyncio.create_task(get_mdm_client(row).sign_in())
        await asyncio.wait_for(resolving.wait(), 2)
        signing_in.cancel()
        with pytest.raises(asyncio.CancelledError):
            await signing_in
    assert not network.connects
    await asyncio.wait_for(get_mdm_client(row).sign_in(), 2)
    assert network.lookups == ["jamf.example"]


@pytest.mark.parametrize("provider", [MdmProvider.jamf, MdmProvider.addigy])
async def test_test_connection_checks_the_actual_peer_before_writing(network, provider):
    network.peer = "127.0.0.1"
    url = "https://mdm.example"
    row = _row(url) if provider is MdmProvider.jamf else _addigy(url)
    result = await check_connection(provider, url, json.loads(row.credentials_encrypted), None)
    assert not result.success and "Check DNS" in result.message
    assert result.audit_fields == {"reason": "blocked_base_url"}
    assert network.closed and not network.tls and not network.writes


@pytest.mark.parametrize("provider", [MdmProvider.jamf, MdmProvider.addigy])
async def test_a_lost_peer_is_unreachable_and_never_receives_a_request(network, provider, monkeypatch):
    monkeypatch.setattr(addigy, "_RETRY_BASE_SECONDS", 0)
    monkeypatch.setattr(addigy, "_SECONDS_BETWEEN_REQUESTS", 0)
    network.peer = None
    url = "https://mdm.example"
    row = _row(url) if provider is MdmProvider.jamf else _addigy(url)
    result = await check_connection(provider, url, json.loads(row.credentials_encrypted), None)
    assert not result.success and result.audit_fields == {"reason": "unreachable"}
    assert network.closed == (1 if provider is MdmProvider.jamf else 3)
    assert not network.tls and not network.writes


async def test_a_lost_peer_gets_the_usual_jamf_retry(network):
    from app.mdm.jamf.errors import JamfSignInError

    network.peer = None
    with pytest.raises(JamfSignInError):
        await get_mdm_client(_row("https://jamf.example")).sign_in()
    assert network.closed == 2 and not network.tls and not network.writes


async def test_a_refused_reconnect_keeps_the_sweeps_request_count(network, monkeypatch):
    # The sign-in and version read succeed. The next aperture read needs a fresh connection.
    network.replies.append(_reply(version="11").replace(b"200 OK", b"200 OK\r\nConnection: close"))
    row = _row("https://jamf.example")
    monkeypatch.setattr(service, "read_tenant_tier", AsyncMock())
    monkeypatch.setattr(service, "set_sync_status", AsyncMock())
    lookup = asyncio.get_running_loop().getaddrinfo

    async def answers(*args, **kwargs):
        if network.lookups:
            network.answers = ["::1"]
        return await lookup(*args, **kwargs)

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", answers)
    result = await service.sweep_jamf_connection(AsyncMock(), row, trigger="schedule")
    assert not result.ok and result.standing and "blocked address" in result.error
    assert result.observations == {"requests": 3}
    assert b"GET /api/v1/jamf-pro-version" in b"".join(network.writes)
    assert len(network.connects) == 1


async def test_proxy_only_dns_and_a_local_proxy_are_supported(network, monkeypatch):
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:8080")
    network.peer = "127.0.0.1"
    network.answers = socket.gaierror()
    network.replies.insert(0, b"HTTP/1.1 200 Connection Established\r\n\r\n")
    await get_mdm_client(_row("https://jamf.example")).sign_in()
    assert network.lookups == network.tls == ["jamf.example"]
    assert network.connects == [("127.0.0.1", 8080)]
    assert b"CONNECT jamf.example:443" in b"".join(network.writes)


async def test_a_proxy_does_not_override_a_local_refusal(network, monkeypatch):
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:8080")
    network.answers = ["::1"]
    client = addigy_client(_addigy("https://mdm.example"))
    async with client.http() as http:
        with pytest.raises(CredentialUnusable, match="Addigy"):
            await client.identify(http)
    assert network.lookups == ["mdm.example"]
    assert not network.connects


async def test_a_direct_connection_checks_the_peer_even_after_a_dns_timeout(network, monkeypatch):
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:8080")
    monkeypatch.setenv("no_proxy", "mdm.example")
    network.answers = TimeoutError()
    network.peer = "::1"
    client = addigy_client(_addigy("https://mdm.example"))
    async with client.http() as http:
        with pytest.raises(CredentialUnusable, match="Addigy"):
            await client.identify(http)
    assert network.connects == [("mdm.example", 443)]
    assert network.closed and not network.tls and not network.writes


async def test_a_lab_uses_the_same_check_and_recovers_on_the_next_attempt(network, monkeypatch):
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    row = _row("http://jamf.example", "cache_and_hold")
    network.peer = "::1"
    with pytest.raises(CredentialUnusable, match="blocked address"):
        await get_mdm_client(row).sign_in()
    assert network.closed and not network.writes
    network.peer = "10.0.5.20"
    await get_mdm_client(row).sign_in()
    assert len(network.lookups) == 2
    assert not network.tls and b"POST /api/oauth/token" in b"".join(network.writes)


def test_the_opt_in_still_lets_a_lab_use_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    assert get_mdm_client(_row("http://jamf.corp.internal:8080")).host == "jamf.corp.internal:8080"
    with pytest.raises(CredentialUnusable, match="link-local"):
        get_mdm_client(_row("http://169.254.169.254"))


@pytest.mark.parametrize("line", ["ALLOW_INSECURE_MDM_BASE_URL=true\n", ""])
def test_the_opt_in_is_read_from_a_dotenv_in_the_working_directory(monkeypatch, tmp_path, line: str) -> None:
    """Where docs/troubleshooting.md §12 sends LoonInspect.app, whose backend runs in its support folder."""
    (tmp_path / ".env").write_text(line)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ALLOW_INSECURE_MDM_BASE_URL", raising=False)
    assert Settings().allow_insecure_mdm_base_url is bool(line)


def _addigy(base_url: str) -> SimpleNamespace:
    row = _row(base_url)
    row.provider = "addigy"
    row.credentials_encrypted = json.dumps({"organization_id": "an-organization", "api_token": "not-a-real-token"})
    return row


@pytest.mark.parametrize(
    ("url", "because"),
    [
        ("http://api.addigy.com", "Addigy's API token goes out with every request"),
        ("HTTP://api.addigy.com", "Addigy's API token goes out with every request"),
        ("https://169.254.169.254", "link-local"),
        ("https://localhost:8443", "loopback name"),
    ],
)
def test_security_an_addigy_connection_is_held_to_the_same_rule_in_its_own_words(url: str, because: str) -> None:
    from app.mdm.addigy.connection import client_for_run

    with pytest.raises(CredentialUnusable) as refused:
        client_for_run(_addigy(url))
    said = str(refused.value)
    assert because in said and '"lab"' in said and "nothing is sent to Addigy" in said
    assert "Jamf" not in said and "client secret" not in said and "not-a-real-token" not in said


@pytest.mark.parametrize(
    ("url", "because"),
    [
        ("http://127.0.0.1", "loopback address"),
        ("http://169.254.169.254", "link-local"),
        ("http://lab.example.com/?a=1", "query string"),
    ],
)
def test_with_the_lab_setting_on_the_sentence_names_the_rule_that_refused(monkeypatch, url: str, because: str) -> None:
    """It must not tell an administrator to turn on what is on."""
    from app.mdm.addigy.connection import client_for_run

    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    with pytest.raises(CredentialUnusable) as refused:
        client_for_run(_addigy(url))
    assert because in str(refused.value) and "ALLOW_INSECURE" not in str(refused.value)


def test_an_addigy_connection_a_save_would_accept_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.mdm.addigy.connection import client_for_run

    def no_lookup(*_args, **_kwargs):
        raise AssertionError("building a client does not ask DNS")

    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    assert client_for_run(_addigy("https://api.addigy.com")).host == "api.addigy.com"
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    assert client_for_run(_addigy("http://lab.example.com")).host == "lab.example.com"


def test_the_runbook_quotes_addigys_refusal() -> None:
    from pathlib import Path

    from app.mdm.addigy.connection import HTTP_REFUSED

    runbook = " ".join((Path(__file__).parents[2] / "docs" / "troubleshooting.md").read_text().split())
    assert HTTP_REFUSED.split(" Set ")[0] in runbook and "nothing is sent to Addigy" in runbook
