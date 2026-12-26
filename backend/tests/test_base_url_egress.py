"""Where a connection may point, and how much of the answer comes back (#131).

`base_url` is a destination the caller picks and the server then visits carrying a Jamf
client secret, so these are the two halves of one rule: `app.core.egress` bounds the
set of reachable destinations, and `app.api.connections._upstream_detail` bounds what a
reachable destination may say back through the test endpoint.

The accepted cases matter as much as the refused ones. Jamf Pro is routinely
on-premises, so an RFC 1918 address and an internal hostname have to keep working — a
rule that breaks a legitimate install is a worse outcome than the SSRF it prevents.

No database and no network: the resolver is replaced where a test needs an answer from
it, which is also the only way to write down what happens when there is no resolver at
all.
"""

from __future__ import annotations

import asyncio
import json
import socket

import httpx
import pytest
from pydantic import ValidationError

from app.api.connections import _DETAIL_MAX_CHARS, _upstream_detail
from app.core.config import settings
from app.core.egress import (
    BlockedBaseUrl,
    blocked_address_reason,
    dialled_host,
    inference_blocked_reason,
    refuse_blocked_resolution,
    validate_inference_base_url,
    validate_mdm_base_url,
)
from app.schemas.connections import MdmConnectionCreate, MdmConnectionUpdate

# --- the refused classes, each answering with the reason ------------------------------


@pytest.mark.parametrize(
    ("url", "because"),
    [
        ("", "required"),
        ("https://" + "a" * 600 + ".example.com", "at most 512"),
        # No scheme at all: a bare host reads as a path to urlsplit, and the client
        # would have concatenated it into a relative request.
        ("jamf.example.com", "absolute https"),
        ("ftp://jamf.example.com", "absolute https"),
        ("file:///etc/passwd", "absolute https"),
        ("http://jamf.example.com", "ALLOW_INSECURE_MDM_BASE_URL"),
        ("https://someone:hunter2@jamf.example.com", "credentials in the URL"),
        ("https://jamf.example.com/?redirect=1", "query string"),
        ("https://jamf.example.com/#fragment", "fragment"),
        ("https://jamf.example.com:notaport", "not a URL this server can parse"),
        ("https://", "must name a host"),
        ("https://.", "must name a host"),
        # Loopback, by literal and by every spelling of it.
        ("https://127.0.0.1:8443", "loopback address"),
        ("https://127.16.3.4", "loopback address"),
        ("https://[::1]", "loopback address"),
        ("https://[::ffff:127.0.0.1]", "loopback address"),
        ("https://localhost:8443", "loopback name"),
        ("https://jamf.localhost", "loopback name"),
        # The same places with a last dot, or with another script's full stops.
        ("https://localhost.:8443", "loopback name"),
        ("https://jamf.localhost.", "loopback name"),
        ("https://127.0.0.1.", "loopback address"),
        ("https://169.254.169.254./latest/meta-data/", "link-local"),
        ("https://jamf\u3002localhost", "loopback name"),
        ("https://localhost\uff61", "loopback name"),
        ("https://127\u30020\u30020\u30021", "loopback address"),
        ("https://169\uff0e254\uff0e169\uff0e254", "link-local"),
        ("https://%6c.LOCALHOST", "loopback name"),
        # A zone id made of dots does not turn an address into a name.
        ("https://[::1%.]", "loopback address"),
        ("https://[::ffff:169.254.169.254%.]", "link-local"),
        ("https://[fe80::1%\u3002]", "link-local"),
        # And as an IPv6-only network writes them.
        ("https://[64:ff9b::7f00:1]", "loopback address"),
        ("https://[64:ff9b::a9fe:a9fe]", "link-local"),
        # The point of the finding: cloud instance metadata and the ECS task
        # credential endpoint are both link-local.
        ("https://169.254.169.254/latest/meta-data/", "link-local"),
        ("https://169.254.170.2/v2/credentials", "link-local"),
        ("https://[fe80::1]", "link-local"),
        ("https://[::ffff:169.254.169.254]", "link-local"),
        # Over IPv6, Amazon's metadata and the EKS pod credentials have unique-local addresses,
        # so the range they are in is refused, up to its last address.
        ("https://[fd00:ec2::254]/latest/meta-data/", "cloud service address"),
        ("https://[FD00:0EC2:0:0::254%eth0]", "cloud service address"),
        ("https://[fd00:ec2::23]/v1/credentials", "cloud service address"),
        ("https://[fd00:ec2:ffff:ffff:ffff:ffff:ffff:ffff]", "from fd00:ec2::/32"),
        # The other four have one address each outside link-local, and are named by it.
        ("https://[fd20:ce::254]/computeMetadata/v1", "Google serves instance metadata over IPv6 at fd20:ce::254"),
        ("https://[FD20:00CE:0:0::254%eth0]", "Google serves"),
        ("https://[fd00:c1::a9fe:a9fe]/opc/v2/", "Oracle serves instance metadata over IPv6 at fd00:c1::a9fe:a9fe"),
        ("https://[fd00:c1::169.254.169.254]", "Oracle serves"),
        ("https://[fd00:a9fe:a9fe::1]/v1/token", "Akamai serves instance metadata over IPv6 at fd00:a9fe:a9fe::1"),
        ("https://[FD00:A9FE:A9FE:0::0001%eth0]", "Akamai serves"),
        ("https://100.100.100.200/latest/meta-data/", "Alibaba serves instance metadata at 100.100.100.200"),
        ("https://100.100.100.200.", "Alibaba serves"),
        ("https://[::ffff:100.100.100.200]", "Alibaba serves"),
        ("https://[64:ff9b::6464:64c8]", "Alibaba serves"),
        # An IPv4 address inside a 6to4 one.
        ("https://[2002:6464:64c8::]", "Alibaba serves"),
        ("https://[2002:a9fe:a9fe::]", "link-local"),
        ("https://0.0.0.0", "unspecified"),
        ("https://224.0.0.1", "multicast"),
        ("https://240.0.0.1", "reserved"),
    ],
)
def test_a_refused_base_url_says_which_rule_refused_it(url: str, because: str) -> None:
    with pytest.raises(BlockedBaseUrl) as refusal:
        validate_mdm_base_url(url)
    assert because in str(refusal.value), f"{url!r} was refused, but not legibly: {refusal.value}"


# --- the accepted classes, which are the ones that break a customer -------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://acme.jamfcloud.com",
        "https://acme.jamfcloud.com/",
        # On-premises Jamf Pro: an internal name, and each of the RFC 1918 ranges by
        # address. Refusing these to stop the SSRF would break the deployment this
        # product is bought for.
        "https://jamf.corp.internal:8443",
        "https://jss:8443",
        "https://10.0.5.20:8443",
        "https://172.16.4.9:8443",
        "https://192.168.1.50",
        # IPv6 unique-local is the same case as 10/8.
        "https://[fd00:1234::20]:8443",
        # Right beside that range, on either side.
        "https://[fd00:ec1:ffff:ffff:ffff:ffff:ffff:ffff]",
        "https://[fd00:ec3::]",
        # And beside the single addresses, where customers' own networks are.
        "https://[fd20:ce::253]",
        "https://[fd20:ce::255]",
        "https://[fd00:c1::a9fe:a9fd]",
        "https://[fd00:c1::a9fe:a9ff]",
        "https://[fd00:a9fe:a9fe::]",
        "https://[fd00:a9fe:a9fe::2]",
        "https://100.100.100.199",
        "https://100.100.100.201",
        # Carrier-grade NAT: where a Tailscale or similar overlay puts the host.
        "https://100.64.0.20",
        "https://jamf.example.com/context/path",
        # A name written to its root, and names the spelling rules must leave alone.
        "https://jamf.corp.internal.:8443",
        "https://m\u00fcnchen.example",
        "https://jamf\u3002example\u3002com",
        "https://localhost.example.com",
        "https://notlocalhost",
        # 10.0.5.20 behind a translator: private, so allowed as it is by itself.
        "https://[64:ff9b::a00:514]:8443",
    ],
)
def test_a_legitimate_jamf_url_is_accepted(url: str) -> None:
    assert validate_mdm_base_url(url) == url


def test_surrounding_whitespace_is_trimmed_rather_than_refused() -> None:
    assert validate_mdm_base_url("  https://acme.jamfcloud.com  ") == "https://acme.jamfcloud.com"


def test_http_is_an_opt_in_and_not_a_way_round_the_address_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    """ALLOW_INSECURE_MDM_BASE_URL buys plaintext for a lab, not a wider address space."""
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)

    assert validate_mdm_base_url("http://jamf.corp.internal:8080") == "http://jamf.corp.internal:8080"
    with pytest.raises(BlockedBaseUrl, match="link-local"):
        validate_mdm_base_url("http://169.254.169.254/latest/meta-data/")


def test_security_the_connection_schemas_refuse_an_unvalidated_base_url() -> None:
    """SECURITY: the rule binds the row, not one route.

    `base_url` is read by the sweep, the scheduler and `POST /collections/{id}/run`,
    none of which pass through a route that could check it — so the check has to be on
    the schemas that *write* the column. This fails if either field goes back to a bare
    `str`, which is how it stood before #131.
    """
    for blocked in ("https://169.254.169.254", "http://jamf.example.com", "https://127.0.0.1:8443"):
        with pytest.raises(ValidationError):
            MdmConnectionCreate(name="probe", provider="jamf", base_url=blocked)
        with pytest.raises(ValidationError):
            MdmConnectionUpdate(base_url=blocked)

    # And the legitimate ones still construct, or the rule has broken the product.
    assert (
        MdmConnectionCreate(name="on-prem", provider="jamf", base_url="https://jamf.corp.internal:8443").base_url
        == "https://jamf.corp.internal:8443"
    )


# --- the resolver pass ----------------------------------------------------------------


def _resolves_to(*addresses: str):
    async def _getaddrinfo(host, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0)) for address in addresses]

    return _getaddrinfo


async def test_security_a_hostname_that_resolves_to_the_metadata_address_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SECURITY: the literal check alone is defeated by owning a DNS name.

    `https://metadata.attacker.example` passes every syntactic rule; what makes it an
    SSRF is the A record. Two forms are covered here — the name, and the integer
    spelling of an address, which `ipaddress` does not read as a literal but
    `getaddrinfo` does.
    """
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _resolves_to("169.254.169.254"))

    for url in ("https://metadata.attacker.example", "https://2852039166/"):
        with pytest.raises(BlockedBaseUrl) as refusal:
            await refuse_blocked_resolution(url)
        assert "169.254.169.254" in str(refusal.value)
        assert "link-local" in str(refusal.value)


async def test_a_name_that_also_resolves_somewhere_legitimate_is_still_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One blocked answer is enough: which address httpx picks is not ours to assume."""
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _resolves_to("203.0.113.10", "127.0.0.1"))
    with pytest.raises(BlockedBaseUrl, match="loopback"):
        await refuse_blocked_resolution("https://split.example.com")


async def test_an_unresolvable_hostname_is_allowed_rather_than_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fails open, deliberately: a connection saved before its DNS exists (split
    horizon, a VPN that is not up, an air-gapped install) must still save. Refusing
    here would make the resolver an availability dependency of the settings page."""

    async def _fails(host, port, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _fails)
    await refuse_blocked_resolution("https://jamf.corp.internal:8443")


async def test_an_address_literal_is_not_sent_to_the_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    """validate_mdm_base_url already judged it, exhaustively — asking DNS about a
    literal only adds a way for a hostile resolver to answer for one."""

    async def _explodes(host, port, **kwargs):
        raise AssertionError(f"resolved {host}, which is already an address")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _explodes)
    await refuse_blocked_resolution("https://10.0.5.20:8443")


@pytest.mark.parametrize("reason_for", [blocked_address_reason, inference_blocked_reason])
@pytest.mark.parametrize("host", ["169.254.169.254.", "169\u3002254\u3002169\u3002254"])
async def test_another_spelling_of_an_address_is_judged_here_with_no_resolver_to_ask(
    monkeypatch: pytest.MonkeyPatch, host: str, reason_for
) -> None:
    """Not left to the caller, which may have judged only the plain spelling, nor to a
    resolver, whose silence would allow it."""

    async def _explodes(host, port, **kwargs):
        raise AssertionError(f"resolved {host}, which is already an address")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _explodes)
    with pytest.raises(BlockedBaseUrl, match="link-local"):
        await refuse_blocked_resolution(f"https://{host}/", reason_for=reason_for)


@pytest.mark.parametrize(
    ("host", "reason_for"),
    [
        ("10.0.5.20.", blocked_address_reason),
        ("10.0.5.20.", inference_blocked_reason),
        ("127.0.0.1.", inference_blocked_reason),
        ("localhost.", inference_blocked_reason),
    ],
)
async def test_an_allowed_address_with_a_last_dot_is_still_looked_up(
    monkeypatch: pytest.MonkeyPatch, host: str, reason_for
) -> None:
    """With the dot it is a name: the C library asks DNS, which may answer with anything, and
    so will the request."""
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _resolves_to("169.254.169.254"))
    with pytest.raises(BlockedBaseUrl, match="which is a link-local address"):
        await refuse_blocked_resolution(f"https://{host}/", reason_for=reason_for)
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _resolves_to("10.0.5.20"))
    await refuse_blocked_resolution(f"https://{host}/", reason_for=reason_for)


@pytest.mark.parametrize(
    ("host", "dialled"),
    [
        # The last dot decides whether the resolver tries its search domains.
        ("jamf.example.com.", "jamf.example.com."),
        ("10.0.5.20.", "10.0.5.20."),
        ("jamf\u3002example\u3002com", "jamf.example.com"),
        ("m\u00fcnchen.example", "xn--mnchen-3ya.example"),
        # Python's own rules make `fass.example` of the first, somebody else's name, and cannot
        # write the second at all.
        ("fa\u00df.example", "xn--fa-hia.example"),
        ("\u05d01.example", "xn--1-zhc.example"),
        ("xn--fa-hia.example", "xn--fa-hia.example"),
    ],
)
async def test_a_name_is_looked_up_as_the_request_will_look_it_up(
    monkeypatch: pytest.MonkeyPatch, host: str, dialled: str
) -> None:
    """Asked about in any other spelling, it could be a different host from the one dialled. The
    request here is httpx's own, up to its lookup."""
    asked: list[str] = []

    async def _notes(name, port, **kwargs):
        # The resolver writes a `str` for DNS itself, and takes bytes as they are.
        asked.append((name if isinstance(name, bytes) else name.encode("idna")).decode())
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _notes)
    await refuse_blocked_resolution(f"https://{host}/")
    assert asked == [dialled]

    async with httpx.AsyncClient(trust_env=False) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(f"https://{host}/")
    assert asked == [dialled, dialled]


@pytest.mark.parametrize("reason_for", [blocked_address_reason, inference_blocked_reason])
@pytest.mark.parametrize("host", ["fa\u00df.example", "\u05d01.example"])
async def test_security_a_name_is_judged_by_where_the_request_would_go(
    monkeypatch: pytest.MonkeyPatch, host: str, reason_for
) -> None:
    """SECURITY: the harmless name beside it says nothing about this one, and neither does a
    name Python cannot write."""
    leads = {"fass.example": "203.0.113.10", "xn--fa-hia.example": "169.254.169.254", "xn--1-zhc.example": "169.254.169.254"}

    async def _getaddrinfo(name, port, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (leads[name.encode("idna").decode()], 0))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _getaddrinfo)
    with pytest.raises(BlockedBaseUrl) as refusal:
        await refuse_blocked_resolution(f"https://{host}/", reason_for=reason_for)
    assert f"may not point at {host}: it resolves to 169.254.169.254, which is a link-local" in str(refusal.value)


@pytest.mark.parametrize(
    "host",
    [
        # Python reads each of these as a name or an address. httpx takes none of them.
        "\ufb00.example",
        "\u24dbocalhost",
        "\uff11\uff12\uff17.0.0.1",
        "010.0.5.20",
        # httpx reads this one, and then cannot build a request from it.
        "xn--a.example",
        # A good host is no use with a line break after it, and nor is an address with a zone id
        # that cannot be sent.
        "10.0.5.20/a\nb",
        "jamf.example.com/a\nb",
        "[fd12::1%\u3002]",
    ],
)
async def test_a_host_no_request_can_go_to_is_refused_and_not_looked_up(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    async def _explodes(host, port, **kwargs):
        raise AssertionError(f"resolved {host}, which httpx will not dial")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _explodes)
    with pytest.raises(BlockedBaseUrl, match="baseUrl is not a URL this server can parse: check the host"):
        await refuse_blocked_resolution(f"https://{host}/")
    with pytest.raises((httpx.InvalidURL, UnicodeError)):
        httpx.Request("GET", f"https://{host}/")


@pytest.mark.parametrize("host", ["a..example", "a" * 64 + ".example", "0x" + "0" * 54 + "a9fea9fe"])
async def test_a_name_python_will_not_ask_about_is_refused_rather_than_allowed(host: str) -> None:
    """The loop's own lookup, which refuses these before it asks anybody. The request's would
    not, so it is no "no answer"."""
    with pytest.raises(BlockedBaseUrl, match="baseUrl is not a URL this server can parse"):
        await refuse_blocked_resolution(f"https://{host}/")


def test_the_dialled_host_is_none_where_httpx_has_none() -> None:
    assert dialled_host("https://[::1]:8443/v1") == "::1"
    for nowhere in ("https://\ufb00.example", "https://xn--a.example", " https://jamf.example.com", "https:///v1", ""):
        assert dialled_host(nowhere) is None, nowhere


async def test_an_ipv4_only_host_on_an_ipv6_only_network_is_judged_by_its_ipv4_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DNS64 answers with the IPv4 address inside 64:ff9b::/96, a range Python calls reserved.
    Judged whole, every IPv4-only Jamf Pro is refused there; allowed whole, so is the
    metadata address."""
    for ordinary in ("64:ff9b::5db8:d822", "64:ff9b::a00:514"):
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _resolves_to(ordinary))
        await refuse_blocked_resolution("https://jamf.example.com")
    for blocked, because in (("64:ff9b::a9fe:a9fe", "link-local"), ("64:ff9b::7f00:1", "loopback"), ("64:ff9b::", "unspecified")):
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", _resolves_to(blocked))
        with pytest.raises(BlockedBaseUrl, match=because):
            await refuse_blocked_resolution("https://jamf.example.com")


def test_an_ai_endpoint_may_be_this_machine_with_a_last_dot_and_never_a_translated_loopback() -> None:
    """The AI rule allows loopback because the model runs on the operator's own machine.
    127.0.0.1 behind an IPv6 translator is the translator."""
    for url in ("http://localhost.:11434/v1", "http://127.0.0.1.:11434/v1"):
        assert validate_inference_base_url(url, carries_key=False) == url
    for url, because in (("https://169.254.169.254./v1", "link-local"), ("http://[64:ff9b::7f00:1]:11434/v1", "loopback")):
        with pytest.raises(BlockedBaseUrl, match=because):
            validate_inference_base_url(url, carries_key=False)


# --- what may come back ---------------------------------------------------------------


def _upstream(status: int, body: str, content_type: str) -> httpx.Response:
    return httpx.Response(
        status_code=status,
        content=body.encode(),
        headers={"content-type": content_type},
        request=httpx.Request("POST", "https://jamf.example.com/api/oauth/token"),
    )


def test_security_an_upstream_body_is_bounded_before_it_is_echoed() -> None:
    """SECURITY: the test endpoint's `detail` is a read of a caller-chosen server.

    Bounded on two axes, and this pins both. A JSON error still comes back — that is
    what makes a bad credential diagnosable — but only as far as _DETAIL_MAX_CHARS.
    Anything that is not JSON comes back as a description, never as content: an HTML
    page from a host that is not Jamf is the read this endpoint must not perform.
    """
    long_json = json.dumps({"errors": ["x" * 4000], "canary": "CANARY-AT-THE-END"})
    detail = _upstream_detail(_upstream(401, long_json, "application/json"))
    assert "CANARY-AT-THE-END" not in detail
    assert "truncated" in detail
    assert len(detail) < _DETAIL_MAX_CHARS + 100

    short_json = '{"error":"invalid_client"}'
    assert "invalid_client" in _upstream_detail(_upstream(401, short_json, "application/json;charset=UTF-8"))

    page = "<html><title>CANARY-INTERNAL-SERVICE</title>" + "y" * 200 + "</html>"
    html_detail = _upstream_detail(_upstream(200, page, "text/html"))
    assert "CANARY" not in html_detail
    assert "text/html" in html_detail
    assert str(len(page)) in html_detail

    untyped = _upstream_detail(_upstream(500, "CANARY-PLAIN", ""))
    assert "CANARY" not in untyped


class _MockHttpx:
    """Stands in for the `httpx` name inside app.mdm.jamf.client.

    `test_connection` opens its own client (it is one request, outside the sweep's
    shared-client seam), so there is no transport to inject; replacing the module
    reference is the smallest thing that reaches it, and every other httpx attribute
    still resolves to the real module so `raise_for_status` raises the real error.
    """

    def __init__(self, handler) -> None:
        self._handler = handler

    # Capitalised because it is standing in for a class.
    def AsyncClient(self, **kwargs) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._handler), **kwargs)

    def __getattr__(self, name: str):
        return getattr(httpx, name)


async def test_security_a_token_response_gives_back_only_known_non_secret_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SECURITY: the success path is a read primitive too, and a quieter one.

    A 200 from anything that speaks JSON used to have its whole body returned as the
    success detail, minus the single key `access_token`. This pins the allowlist that
    replaced it: the token never comes back, and neither does anything the client did
    not ask for.
    """
    from app.mdm.jamf import client as jamf_client

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "access_token": "SECRET-TOKEN",
                "expires_in": 1799,
                "token_type": "Bearer",
                "internal_note": "CANARY-SOMEONE-ELSES-JSON",
            },
        )

    monkeypatch.setattr(jamf_client, "httpx", _MockHttpx(_handler))
    client = jamf_client.JamfClient(base_url="https://acme.jamfcloud.com", client_id="id", client_secret="secret")

    assert await client.test_connection() == {"token_type": "Bearer", "expires_in": 1799}


async def test_a_200_that_is_not_a_token_response_raises_rather_than_returning_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A JSON array (or anything else that is not an object) used to reach `.items()`
    and 500 the route. The endpoint answers "that is not Jamf" instead."""
    from app.mdm.jamf import client as jamf_client

    monkeypatch.setattr(
        jamf_client,
        "httpx",
        _MockHttpx(lambda request: httpx.Response(200, json=["CANARY-LIST"])),
    )
    client = jamf_client.JamfClient(base_url="https://acme.jamfcloud.com", client_id="id", client_secret="secret")

    with pytest.raises(ValueError, match="JSON object"):
        await client.test_connection()
