"""A run may use a saved base URL only if a save would accept its scheme, its shape and any address written in it.

`app.core.egress.validate_mdm_base_url` judges a connection's URL when it is saved. The setting it reads,
ALLOW_INSECURE_MDM_BASE_URL, belongs to the process and the URL to the row, so the row is judged again where a run's
client is built (`app.mdm.jamf.connection`). What a name resolves to is not judged there: a save and Test connection
ask that.

No database and no network. What each kind of run records and answers is in test_mdm_base_url_at_run_db.py.
"""

from __future__ import annotations

import json
import socket
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings, settings
from app.mdm.credentials import CredentialUnusable
from app.mdm.factory import get_mdm_client, keep_sign_in
from app.mdm.jamf.sign_in import SIGN_INS
from tests.jamf_fake import FakeJamf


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


async def test_a_run_never_waits_for_the_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    """Decided, not missed: a lookup on each run would cost one per webhook, wait out a silent resolver where a proxy
    does the resolving, and refuse networks that work (a link-local answer beside a private one). Over https the
    server's certificate is what says a moved name is still Jamf Pro.

    The whole sign-in, with only the transport replaced: the one part that has to look the name up, to connect."""
    jamf, asked = FakeJamf(), []

    def lookup(host, *args, **kwargs):
        asked.append(host)
        raise socket.gaierror

    async def answer(transport, request: httpx.Request) -> httpx.Response:
        return jamf.handler(request)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)  # the event loop's own lookup calls this one
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    await get_mdm_client(_row("https://jamf.corp.internal:8443")).sign_in()
    assert jamf.requests == ["POST /api/oauth/token"]
    assert asked == []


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
        raise AssertionError("a run never waits for the resolver")

    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    assert client_for_run(_addigy("https://api.addigy.com")).host == "api.addigy.com"
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    assert client_for_run(_addigy("http://lab.example.com")).host == "lab.example.com"


def test_the_runbook_quotes_addigys_refusal() -> None:
    from pathlib import Path

    from app.mdm.addigy.connection import HTTP_REFUSED

    runbook = " ".join((Path(__file__).parents[2] / "docs" / "troubleshooting.md").read_text().split())
    assert HTTP_REFUSED.split(" Set ")[0] in runbook and "nothing is sent to Addigy" in runbook
