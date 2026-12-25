"""Invalid Jamf replies and failed token refreshes have bounded, safe outcomes."""

import asyncio
import re
from pathlib import Path

import httpx
import pytest

from app.core.diagnostics import cause_without_text
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.computer import webhook_failure
from app.mdm.jamf.errors import (
    JamfResponseError,
    JamfSignInError,
    computer_read_error,
    fetch_error,
    inventory_read_error,
    refused_read_sentences,
)
from app.mdm.jamf.sign_in import TokenState


@pytest.mark.parametrize("body", [None, [], {}, {"id": "2"}, {"general": {"id": []}}, {"id": "1", "general": []}, {"id": "1"}])
async def test_detail_must_name_the_requested_computer(body):
    client = JamfClient("https://jamf.test", "id", "secret")
    client._tokens.token = "token"
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))) as http:
        with pytest.raises(JamfResponseError, match="Jamf Pro returned"):
            await client.fetch_computer_detail(http, "1")


@pytest.mark.parametrize("body", [None, [], {}, {"access_token": []}, {"access_token": ""}, {"access_token": "bad\nvalue"}])
async def test_invalid_token_is_not_swallowed_by_optional_reads(body):
    requests = []

    def answer(request):
        requests.append(request.url.path)
        return httpx.Response(200, json=body)

    client = JamfClient("https://jamf.test", "id", "secret")
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        with pytest.raises(JamfSignInError, match="invalid token response from /api/oauth/token"):
            await client.fetch_version(http)
        with pytest.raises(JamfSignInError):
            await client.fetch_inventory_collection_settings(http)
    assert requests == ["/api/oauth/token"]


async def test_credential_failure_is_shared_then_retried_after_cooldown(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("app.mdm.jamf.client.clock", lambda: now[0])
    shared = TokenState()
    clients = [JamfClient("https://jamf.test", "id", "secret") for _ in range(12)]
    for client in clients:
        client._tokens = shared
    calls = 0

    async def answer(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return httpx.Response(401) if calls == 1 else httpx.Response(200, json={"access_token": "ok"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        results = await asyncio.gather(*(client._authenticate(http) for client in clients), return_exceptions=True)
        assert all(isinstance(result, JamfSignInError) for result in results)
        assert calls == 1
        now[0] += 5.0
        assert await clients[0]._authenticate(http) == "ok"
        assert await clients[1]._authenticate(http) == "ok"
    assert calls == 2
    assert shared.failure_message is None


def test_empty_timeout_has_an_operator_diagnostic():
    assert "Timed out reading computer inventory" in fetch_error(httpx.ReadTimeout(""))


async def test_cancelled_webhook_sign_in_leaves_shared_sweep_free_to_try():
    connected, closed = asyncio.Event(), asyncio.Event()

    async def silent(reader, writer):
        try:
            await reader.read(4096)
            connected.set()
            await reader.read()
        finally:
            writer.close()
            await writer.wait_closed()
            closed.set()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = JamfClient(f"http://127.0.0.1:{port}", "id", "secret")
    try:
        async with server, httpx.AsyncClient(timeout=30, trust_env=False) as http:
            start = asyncio.get_running_loop().time()
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.2):
                    await client._authenticate(http)
            assert connected.is_set()
            assert asyncio.get_running_loop().time() - start < 1
            sweep = JamfClient("https://jamf.test", "id", "secret")
            sweep._tokens = client._tokens
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "ok"}))
            ) as healthy:
                assert await sweep._authenticate(healthy) == "ok"
            await asyncio.wait_for(closed.wait(), 1)
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.parametrize("header", ["3600", "Wed, 01 Jan 2031 00:00:00 GMT"])
@pytest.mark.parametrize("budget", [0, 4])
async def test_webhook_deadline_never_retries_before_retry_after(header, budget):
    client = JamfClient("https://jamf.test", "id", "secret")
    client.deadline = asyncio.get_running_loop().time() + (budget or 4)
    client._tokens.token = "token"
    calls = []

    def answer(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": header})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        with pytest.raises(httpx.HTTPStatusError) as failure:
            async with asyncio.timeout(0.1):
                await client.fetch_computer_detail(http, "1")
        assert failure.value.response.status_code == 429
    assert len(calls) == 1
    assert client.throttle.throttled_429 == 1
    assert client.throttle.backoff_ms_total == 0


def test_sweep_retry_cap_and_non_decimal_header():
    from app.mdm.jamf.client import _retry_delay

    assert _retry_delay(httpx.Response(429, headers={"Retry-After": "3600"}), 0) == 30
    response = httpx.Response(429, headers=[(b"Retry-After", b"\xb2")])
    assert 1 <= _retry_delay(response, 0) <= 1.5


@pytest.mark.parametrize("failure", [503, httpx.ConnectError(""), httpx.ReadTimeout("")])
async def test_transient_refresh_failure_does_not_refuse_a_shared_sweep(failure):
    webhook = JamfClient("https://jamf.test", "id", "secret")
    sweep = JamfClient("https://jamf.test", "id", "secret")
    sweep._tokens = webhook._tokens

    def fail(request):
        if isinstance(failure, int):
            return httpx.Response(failure)
        raise failure

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as http:
        with pytest.raises(JamfSignInError):
            await webhook._authenticate(http)
    assert webhook._tokens.failure_message is None
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "ok"}))
    ) as http:
        assert await sweep._authenticate(http) == "ok"


async def test_invalid_smart_group_id_is_skipped_before_detail_request(caplog):
    client = JamfClient("https://jamf.test", "id", "secret")
    client._tokens.token = "token"
    paths = []

    def answer(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"totalCount": 1, "results": [{"id": "../invalid-private-value"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        assert await client.fetch_smart_groups(http) is None
    assert len(paths) == 1 and "invalid group id" in caplog.text
    assert "invalid-private-value" not in caplog.text


@pytest.mark.parametrize("kind", ["smart", "static"])
@pytest.mark.parametrize(
    "second",
    [
        None,  # complete second page
        403,  # access lost after the first page
        [],
        {"totalCount": 2},
        {"results": []},
        {"totalCount": True, "results": []},
        {"totalCount": 2, "results": {}},
        {"totalCount": 2, "results": []},
        {"totalCount": 1, "results": []},
        {"totalCount": 2, "results": [{"id": "01", "name": "Duplicate"}]},
        {"totalCount": 2, "results": [None]},
        {"totalCount": 2, "results": [{"name": "No ID"}]},
        {"totalCount": 2, "results": [{"id": "2"}]},
    ],
)
async def test_group_paging_stops_at_total_and_discards_incomplete_census(kind, second):
    client = JamfClient("https://jamf.test", "id", "secret")
    client._tokens.token = "token"
    groups = [{"id": "1", "name": "First"}, {"id": "2", "name": "Second"}]

    def answer(request):
        path = f"/api/v3/computer-groups/{kind}-groups"
        if kind == "smart" and request.url.path.startswith(path + "/"):
            assert second is None, "requested smart detail from an incomplete list"
            group = groups[int(request.url.path.rsplit("/", 1)[1]) - 1]
            return httpx.Response(200, json={**group, "criteria": []})
        assert request.url.path == path
        page = int(request.url.params["page"])
        assert request.url.params["sort"] == "id:asc" and request.url.params["page-size"] == "1"
        assert page < len(groups), "requested another page after receiving totalCount distinct IDs"
        if page == 1 and second is not None:
            return httpx.Response(403) if second == 403 else httpx.Response(200, json=second)
        return httpx.Response(200, json={"totalCount": len(groups), "results": groups[page : page + 1]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        fetch = client.fetch_smart_groups if kind == "smart" else client.fetch_static_groups
        rows = await fetch(http, page_size=1)
    if second is None:
        assert rows == ([{**g, "criteria": []} for g in groups] if kind == "smart" else groups)
    else:
        assert rows is None


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (302, "with an unexpected status (302). Check the connection's base URL"),
        (400, "with an unexpected status (400). Check the connection's base URL"),
        (401, "(401), although it accepted the sign-in. Check that no proxy in front of Jamf Pro drops the Authorization header"),
        (403, "(403): the connection's API Role needs Read Computers"),
        (404, "This computer was not found in Jamf. The saved inventory has been kept."),
        (429, "is limiting this connection's requests (429). Wait a few minutes"),
        (500, "could not answer the read of this computer (500). Check that Jamf Pro is working"),
        (503, "could not answer the read of this computer (503). Check that Jamf Pro is working"),
    ],
)
def test_a_refused_read_of_one_computer_names_its_status_and_next_check(status, said):
    """And never httpx's text, the address or the body (#1267)."""
    request = httpx.Request(
        "GET", "https://jamf.test/api/v4/computers-inventory-detail/1", headers={"Authorization": "Bearer tok"}
    )
    with pytest.raises(httpx.HTTPStatusError) as refused:
        httpx.Response(status, request=request, text="a body").raise_for_status()
    sentence = computer_read_error(refused.value)
    assert said in sentence
    assert not [word for word in ("https://", "tok", "a body") if word in sentence]


def _answered(status: int, path: str = "/api/v4/computers-inventory?page=0") -> httpx.HTTPStatusError:
    request = httpx.Request("GET", f"https://jamf.test{path}", headers={"Authorization": "Bearer tok"})
    with pytest.raises(httpx.HTTPStatusError) as refused:
        httpx.Response(status, request=request, text="a body").raise_for_status()
    return refused.value


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (
            403,
            "(403): the connection's API Role needs Read Computers. In Jamf Pro, open Settings → System → API roles and "
            "clients, add it to the role, then try again.",
        ),
        (
            401,
            "(401), although it accepted the sign-in. Check that no proxy in front of Jamf Pro drops the Authorization "
            "header, and that the connection's API client is still enabled.",
        ),
    ],
)
def test_a_refused_sweep_or_webhook_read_names_the_read_and_the_privilege(status, said):
    """#1378: the read, the status, why and what to check, as Update this device says them. Never httpx's text."""
    refused = _answered(status)
    sweep, webhook = inventory_read_error(refused), webhook_failure(refused, jamf_id="1")
    assert sweep == f"Jamf Pro refused to read computer inventory {said}"
    assert webhook == f"Jamf Pro refused to read the computer a webhook named {said}"
    assert computer_read_error(refused) == f"Jamf Pro refused to read this computer {said}"
    assert not [word for word in ("https://", "tok", "a body", "Client error") if word in sweep + webhook]


def test_only_a_refused_inventory_page_is_given_the_sweeps_refusal():
    """Pages asked for together can be refused together (`JamfClient._wave`); any other failure keeps its own words."""
    refused, said = _answered(403), inventory_read_error(_answered(403))
    assert inventory_read_error(ExceptionGroup("a wave", [refused, _answered(403, "/api/v4/computers-inventory?page=2")])) == said
    for other in (ExceptionGroup("a wave", [refused, _answered(500)]), ExceptionGroup("a wave", [refused, _answered(401)])):
        assert inventory_read_error(other) is None
    for other in (_answered(404), _answered(429), _answered(500), httpx.ReadTimeout("private"), ValueError("private")):
        assert inventory_read_error(other) is None
    assert inventory_read_error(JamfSignInError("Signing in to Jamf Pro failed.")) is None


def test_pages_refused_together_are_one_refusal_only_when_they_agree() -> None:
    alone = refused_read_sentences(_answered(403))
    assert len(set(alone)) == 3
    assert (
        refused_read_sentences(ExceptionGroup("a wave", [_answered(403), _answered(403, "/api/v4/computers-inventory?page=2")]))
        == alone
    )
    for other in ([_answered(403), _answered(401)], [_answered(403), _answered(500)], [ValueError("private")]):
        assert refused_read_sentences(ExceptionGroup("a wave", other)) == ()
    for other in (_answered(404), _answered(500), httpx.ReadTimeout("private"), ValueError("private")):
        assert refused_read_sentences(other) == ()


def test_a_webhook_failure_that_is_not_a_refusal_keeps_its_words():
    assert "Timed out reading computer inventory" in webhook_failure(httpx.ReadTimeout(""), jamf_id="1")
    assert webhook_failure(JamfSignInError("Signing in to Jamf Pro failed."), jamf_id="1") == "Signing in to Jamf Pro failed."
    assert webhook_failure(ValueError("The stored words."), jamf_id="1") == "The stored words."


def test_the_runbook_quotes_each_refusal():
    """The words and their step-through ship together (docs/diagnosability.md rule 4): §1 has the sweep's two
    sentences and §7 the webhook's, whole."""
    runbook = (Path(__file__).resolve().parents[2] / "docs" / "troubleshooting.md").read_text(encoding="utf-8")
    sections = re.split(r"^## (\d+)\. ", runbook, flags=re.M)
    said = {sections[n]: re.sub(r"\s+", " ", sections[n + 1]).replace("*", "") for n in range(1, len(sections), 2)}
    for status in (401, 403):
        assert inventory_read_error(_answered(status)) in said["1"]
        assert webhook_failure(_answered(status), jamf_id="1") in said["7"]


def test_a_failure_that_is_not_jamfs_is_not_given_jamfs_words():
    assert "took too long" in computer_read_error(httpx.ReadTimeout("private"))
    assert "could not reach Jamf Pro" in computer_read_error(httpx.ConnectError("private"))
    assert "could not reach Jamf Pro" in computer_read_error(JamfSignInError("words", network=httpx.ConnectError("private")))
    assert computer_read_error(JamfSignInError("fixed words")) == "fixed words"
    assert computer_read_error(JamfResponseError("fixed words")) == "fixed words"
    assert computer_read_error(ValueError("private")) is None


async def test_a_time_limit_names_the_wait_it_cut_short():
    async def stuck_read():
        await asyncio.sleep(10)

    with pytest.raises(TimeoutError) as cut:
        async with asyncio.timeout(0.01):
            await stuck_read()
    innermost, *_ = cause_without_text(cut.value).removeprefix("TimeoutError < ").split(" < ")
    assert innermost.startswith("test_jamf_responses.py:") and innermost.endswith(" in stuck_read")
