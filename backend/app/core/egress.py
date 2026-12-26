"""Where this server may send an authenticated request of its own.

An MDM connection's `base_url` is a destination the caller chooses and the server then
visits holding a credential (`app/mdm/jamf/client.py` puts the client secret in the
body of a POST to `{base_url}/api/oauth/token`). That makes the column a server-side
request forgery sink with several drivers: the sweep, the scheduler, and
`POST /connections/test`. #200 and #208 pinned the stored *secret* to the stored URL;
this bounds which URLs may be stored at all, and which the test endpoint may dial
(#131).

**Private addresses are allowed on purpose.** Jamf Pro is frequently on-premises,
reached at an RFC 1918 address or through the operator's own DNS, and a product that
refuses `https://jamf.corp.internal` has broken a legitimate install to prevent an
attack its own admin has no need to mount — a worse outcome than the SSRF. What is
refused is the narrower set nothing legitimate is served from and an attacker wants
most: loopback (the app's own container, and anything sharing its network namespace),
link-local (169.254.169.254 on AWS/Azure/GCP, and the ECS task credential endpoint at
169.254.170.2 — the reason this is HIGH on a pod rather than a lab curiosity), the places
outside link-local where five clouds serve such things (`_CLOUD_SERVICES`), and the
unspecified/multicast/reserved space.

Destinations have separate transport and host choices: local exceptions and an optional
exact deployment allowlist. These do not change the MDM rules described above.

Rejected: an allowlist of `*.jamfcloud.com`. It is the tightest rule available and it
would refuse every on-premises Jamf Pro in existence, which is most of the ones this
product is bought for.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

from app.core.config import settings

# mdm_connections.base_url is String(512); a longer value reaches the database as an
# error rather than a refusal the caller can read.
MAX_BASE_URL_LENGTH = 512

# Long enough for a slow resolver, short enough that a dead one costs one save a
# two-second pause instead of a timeout the operator reads as a hang.
_RESOLVE_TIMEOUT_SECONDS = 2.0

_IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# Where a DNS64 resolver puts an IPv4 address for a network that has only IPv6 (RFC 6052).
_NAT64 = ipaddress.ip_network("64:ff9b::/96")

# Where these clouds answer their own machines at an address that is not link-local, so no other
# rule here covers it: unique-local, or for Alibaba carrier-grade NAT. Amazon has a range, with
# instance metadata at ::254 and EKS pod credentials at ::23. The others are one address each and
# refused no wider, because the space around them is where customers number their own networks.
_CLOUD_SERVICES = (
    (ipaddress.ip_network("fd00:ec2::/32"), "Amazon serves instance metadata over IPv6 from fd00:ec2::/32"),
    (ipaddress.ip_network("fd20:ce::254"), "Google serves instance metadata over IPv6 at fd20:ce::254"),
    (ipaddress.ip_network("fd00:c1::a9fe:a9fe"), "Oracle serves instance metadata over IPv6 at fd00:c1::a9fe:a9fe"),
    (ipaddress.ip_network("fd00:a9fe:a9fe::1"), "Akamai serves instance metadata over IPv6 at fd00:a9fe:a9fe::1"),
    (ipaddress.ip_network("100.100.100.200"), "Alibaba serves instance metadata at 100.100.100.200"),
)

# The other full stops that end a label in an international host name (RFC 3490). httpx turns
# each into "." before it dials.
_FULL_STOPS = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": "."})


class BlockedBaseUrl(ValueError):
    """A base_url this server refuses to send a credential to, and why.

    A ValueError so a pydantic validator can raise it and get a 422 for free; the
    routes that check outside the schema (POST /test) catch it by type to answer with
    the reason instead.
    """


class BlockedDestinationUrl(ValueError):
    """A destination URL this server refuses to deliver to, and why (#131, the other
    half). The outbox POSTs every event to `destinations.url` holding that destination's
    own credential — a HEC token, an Elastic API key, a bearer token — so the column is
    the same sink `base_url` is, with the scheduler as its driver."""


class BlockedCorpusUrl(ValueError):
    """A corpus link this server refuses to fetch, and why (#248).

    The third sink, and the one nobody in this deployment typed: the daily exchange's
    response names where the vulnerability library is, and the container dials it. No
    credential of ours travels with the request, so this is narrower than the two above —
    but a URL chosen by a remote party and fetched by a server inside the customer's
    network is the definition of the sink, and the metadata endpoints refused below are
    exactly what it would be pointed at.
    """


def _unwrap(ip: _IpAddress) -> _IpAddress:
    """The v4 address an IPv6 literal is really carrying, if it is carrying one.

    `IPv6Address("::ffff:127.0.0.1").is_loopback` is False — the v6 predicates only
    look at the v6 space — so the tests below have to run against the embedded address
    or `::ffff:169.254.169.254` walks straight through. Teredo is deliberately not
    unwrapped: its embedded v4 is the *client* behind the NAT, not the host the request
    would reach, so refusing on it would block the wrong thing.
    """
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip.sixtofour is not None:
            return ip.sixtofour
    return ip


def blocked_address_reason(address: _IpAddress) -> str | None:
    """Why this address may not be dialled, or None if it may.

    Deliberately does not test `is_private`: 10/8, 172.16/12, 192.168/16 and IPv6
    unique-local are where on-premises Jamf Pro lives (see the module docstring). What
    `_CLOUD_SERVICES` lists is refused all the same.
    """
    return _blocked_reason(address, allow_loopback=False)


def inference_blocked_reason(address: _IpAddress) -> str | None:
    """The same rule for an AI endpoint (#319), with loopback allowed.

    A model endpoint lives on the operator's own machine — Ollama on the Mac host, the
    Apple Foundation Models shim — and the URL that names it from inside a container
    is `host.docker.internal`, which resolves to whatever the runtime chose (an IPv6
    unique-local address on Docker Desktop, the bridge on Docker Engine). Loopback
    literals are allowed because a developer running the backend outside compose types
    `http://127.0.0.1:11434/v1`, and refusing that helps no one. Link-local stays
    refused: nothing legitimate serves chat completions at 169.254.169.254.

    Allowed is not owned. On a Mac every user account shares loopback, so in the Mac app
    the adapters also prove the listener is this account's before sending
    (``app.ai.adapters._proven_listener``); in a container, loopback is the container's own.
    """
    # IPv6 ::1 is also classified as reserved; explicit inference loopback permission wins.
    if _unwrap(address).is_loopback:
        return None
    return _blocked_reason(address, allow_loopback=True)


def _blocked_reason(address: _IpAddress, *, allow_loopback: bool) -> str | None:
    ip = _unwrap(address)
    if ip in _NAT64:
        # Judged by the IPv4 address inside. The whole reads as reserved, which would refuse
        # every IPv4-only host on such a network. A loopback address in there is the
        # translator's and never this machine's, so no exception for loopback covers it.
        ip, allow_loopback = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF), False
    if ip.is_loopback and not allow_loopback:
        return "a loopback address"
    if ip.is_link_local:
        return "a link-local address — cloud instance metadata is served at 169.254.169.254"
    for addresses, what in _CLOUD_SERVICES:
        if ip in addresses:
            return f"a cloud service address — {what}"
    if ip.is_unspecified:
        return "the unspecified address"
    if ip.is_multicast:
        return "a multicast address"
    if ip.is_reserved:
        return "a reserved address"
    return None


def _as_ip(host: str) -> _IpAddress | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _judged_host(host: str) -> str:
    """The host as the refusals that go by spelling read it: small letters, every full stop a
    dot, and none at the end, so `localhost.` is refused wherever `localhost` is. An IPv6
    address is left as it is: a dot in its zone id ends no label, and without it the address
    would read as a name.

    Only for refusing. What is stored stays as typed, what is looked up is `dialled_host`, and
    passing here does not say where a host leads: with a last dot even an address is a name to
    look up.
    """
    # `urlsplit` leaves whatever follows a "%" in the case it was typed in.
    return host if ":" in host else host.translate(_FULL_STOPS).rstrip(".").lower()


def dialled_host(url: str) -> str | None:
    """The host httpx will connect to, spelled as it will look it up, or None for a URL it cannot
    send a request to.

    Python's resolver and httpx write a name with letters outside ASCII for DNS by different
    rules (IDNA 2003 and IDNA 2008). `faß.example` is `fass.example` under one and
    `xn--fa-hia.example` under the other, which can be two owners' names, and some names only
    one of them can write at all. So whatever looks a name up for a request asks about this one.
    """
    try:
        parsed = httpx.URL(url)
        _ = parsed.host  # Every request reads it, and not every `xn--` name can be read back.
        return parsed.raw_host.decode("ascii") or None
    except (httpx.InvalidURL, UnicodeError):
        return None


def _allowed_schemes() -> tuple[str, ...]:
    # Read at call time, not import time, so the setting is honest in a test and in a
    # process that reloads configuration.
    return ("https", "http") if settings.allow_insecure_mdm_base_url else ("https",)


# What a URL that will not parse is told, instead of the parser's own words: those quote
# what was typed ("Port could not be cast to integer value as '<…>'"), and a basic-auth URL
# missing its host puts the password exactly there — and this sentence reaches the 422.
UNPARSEABLE_URL = "check the host and the port, which is a number after the host"

# destinations.url is String(1024).
MAX_DESTINATION_URL_LENGTH = 1024


def _destination_schemes(allow_insecure: bool | None = None) -> tuple[str, ...]:
    allowed = settings.allow_insecure_destination_url if allow_insecure is None else allow_insecure
    return ("https", "http") if allowed else ("https",)


# Shared save/delivery refusal: the operator can resolve it in the destination editor.
# docs/troubleshooting.md §3 explains both the explicit and inherited choices.
INSECURE_DESTINATION_AT_DELIVERY = (
    "url is http:// and this destination does not allow unencrypted delivery. Credentials and events would "
    "travel in clear. Edit the destination to https://, or choose Allow HTTP for a lab SIEM without TLS. "
    "Inherited destinations use ALLOW_INSECURE_DESTINATION_URL on the delivering container."
)


def refuse_insecure_destination_scheme(url: str, *, allow_insecure: bool | None = None) -> None:
    """Check the saved transport choice at delivery; null inherits the legacy setting."""
    if urlsplit(url).scheme == "http" and "http" not in _destination_schemes(allow_insecure):
        raise BlockedDestinationUrl(INSECURE_DESTINATION_AT_DELIVERY)


def _refuse_blocked_host(
    host: str,
    *,
    field: str,
    refusal: type[ValueError],
    reason_for: Callable[[_IpAddress], str | None] = blocked_address_reason,
) -> None:
    """The host rules shared by both sinks: a loopback name is as good as the literal,
    and a literal is judged here, exhaustively, so the resolver is never asked about
    one written plainly."""
    name = _judged_host(host)
    if not name:
        raise refusal(f"{field} must name a host")

    # RFC 6761 reserves these for the loopback interface, so the name is as good as the
    # literal and refusing it by name makes the answer deterministic when the container
    # has no resolver to ask.
    if (name == "localhost" or name.endswith(".localhost")) and reason_for(ipaddress.ip_address("127.0.0.1")):
        raise refusal(f"{field} may not point at {host}: that is a loopback name")

    literal = _as_ip(name)
    if literal is not None:
        reason = reason_for(literal)
        if reason is not None:
            raise refusal(f"{field} may not point at {host}: that is {reason}")


def _destination_address_policy(host: str) -> Callable[[_IpAddress], str | None]:
    """Restrict external hosts; internal names and the named loopbacks are built-in exceptions."""
    host = host.lower().rstrip(".")
    literal = _as_ip(host)
    if literal is not None:
        host = str(literal)
    local = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".internal")
    allowed = settings.destination_allowed_hosts
    if allowed and host not in allowed and not local:
        raise BlockedDestinationUrl(
            "url host is not in DESTINATION_ALLOWED_HOSTS. Ask the deployment administrator to add the exact host."
        )
    if local or host in allowed:
        return lambda address: None if _unwrap(address).is_loopback else blocked_address_reason(address)
    return blocked_address_reason


async def refuse_destination_resolution(url: str) -> None:
    """Apply the deployment host policy and DNS safety at save and every delivery."""
    try:
        parsed = urlsplit(url)
        _, host = parsed.port, parsed.hostname
    except ValueError as exc:  # A row the schema never judged can hold one.
        raise BlockedDestinationUrl(f"url is not a URL this server can parse: {UNPARSEABLE_URL}") from exc
    if not host:
        raise BlockedDestinationUrl("url must name a host")
    await refuse_blocked_resolution(
        url,
        field="url",
        refusal=BlockedDestinationUrl,
        judge_literals=True,
        reason_for=_destination_address_policy(host),
    )


def validate_destination_url(value: str, *, allow_insecure: bool | None = None) -> str:
    """The destination URL as it should be stored, or BlockedDestinationUrl naming what
    is wrong with it.

    The destination's transport choice overrides the legacy deployment flag. Host
    policy permits built-in local names and supports an exact deployment allowlist.
    A query string is allowed: webhook receivers carry tokens or source ids there, and the
    outbox POSTs the URL exactly as entered. A fragment is still refused — httpx drops
    it silently, which would store a URL that is not the one delivered to.

    Syntax and literal addresses only; a hostname is judged by
    `refuse_blocked_resolution`, which needs an event loop.
    """
    url = value.strip()
    if not url:
        raise BlockedDestinationUrl("url is required")
    if len(url) > MAX_DESTINATION_URL_LENGTH:
        raise BlockedDestinationUrl(f"url must be at most {MAX_DESTINATION_URL_LENGTH} characters")

    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError as exc:
        raise BlockedDestinationUrl(f"url is not a URL this server can parse: {UNPARSEABLE_URL}") from exc

    if parsed.scheme not in _destination_schemes(allow_insecure):
        if parsed.scheme == "http":
            raise BlockedDestinationUrl(INSECURE_DESTINATION_AT_DELIVERY)
        raise BlockedDestinationUrl(f"url must be an absolute https:// URL, not {parsed.scheme or 'a bare hostname'!r}")

    if parsed.username or parsed.password:
        raise BlockedDestinationUrl("url must not carry credentials in the URL (user:password@host)")
    if parsed.fragment:
        raise BlockedDestinationUrl("url must not carry a fragment: it would be dropped before delivery")

    host = parsed.hostname
    if not host:
        raise BlockedDestinationUrl("url must name a host")
    _refuse_blocked_host(host, field="url", refusal=BlockedDestinationUrl, reason_for=_destination_address_policy(host))
    return url


def validate_mdm_base_url(value: str) -> str:
    """The URL as it should be stored, or BlockedBaseUrl naming what is wrong with it.

    Syntax and literal addresses only — a hostname is judged by
    `refuse_blocked_resolution`, which needs an event loop and so cannot live in a
    pydantic validator.
    """
    url = value.strip()
    if not url:
        raise BlockedBaseUrl("baseUrl is required")
    if len(url) > MAX_BASE_URL_LENGTH:
        raise BlockedBaseUrl(f"baseUrl must be at most {MAX_BASE_URL_LENGTH} characters")

    try:
        parsed = urlsplit(url)
        # urlsplit defers parsing the port; reading it here turns "https://host:notaport"
        # into a refusal instead of an exception thrown later, out of httpx.
        _ = parsed.port
    except ValueError as exc:
        raise BlockedBaseUrl(f"baseUrl is not a URL this server can parse: {UNPARSEABLE_URL}") from exc

    if parsed.scheme not in _allowed_schemes():
        if parsed.scheme == "http":
            raise BlockedBaseUrl(
                "baseUrl must use https: the client-credentials POST carries the Jamf "
                "client secret in its body, and http puts it on the wire in clear. Set "
                "ALLOW_INSECURE_MDM_BASE_URL=true to accept that for a lab instance."
            )
        raise BlockedBaseUrl(f"baseUrl must be an absolute https:// URL, not {parsed.scheme or 'a bare hostname'!r}")

    if parsed.username or parsed.password:
        raise BlockedBaseUrl("baseUrl must not carry credentials in the URL (user:password@host)")
    if parsed.query or parsed.fragment:
        raise BlockedBaseUrl("baseUrl must be a server URL with no query string or fragment")

    host = parsed.hostname
    if not host:
        raise BlockedBaseUrl("baseUrl must name a host")
    _refuse_blocked_host(host, field="baseUrl", refusal=BlockedBaseUrl)
    return url


async def refuse_blocked_resolution(
    url: str,
    *,
    reason_for: Callable[[_IpAddress], str | None] = blocked_address_reason,
    field: str = "baseUrl",
    refusal: type[ValueError] = BlockedBaseUrl,
    judge_literals: bool = False,
) -> None:
    """Second pass on a hostname: refuse it if it resolves somewhere blocked.

    The literal check alone is defeated by naming a host that resolves to
    169.254.169.254 — and by `https://2852039166/`, which is not an IP literal to
    `ipaddress` but is one to `getaddrinfo`. This closes both.

    It is a speed bump, not a wall, and the difference is worth stating: the address a
    name resolves to here is not necessarily the one httpx connects to later, so a DNS
    rebind still gets through. Pinning the resolved address into the transport would
    close that, and was rejected for this change as a rewrite of every outbound path
    for the last increment of a threat that already requires connection:write.

    Fails *open* when resolution fails or times out. An operator can legitimately save
    a connection before the name resolves from inside the container — split-horizon
    DNS, a VPN that is not up yet, an air-gapped install with no resolver at all — and
    refusing to save a Jamf URL because DNS is down is an outage this product should
    not cause on its own. A URL httpx cannot send a request to is another matter, and refused.

    `field` and `refusal` name the sink in the message and the exception (#131 covers
    two). `judge_literals` is for the outbox: at write time a literal was already judged
    by the schema, but a destination row stored before the rule existed can still carry
    one, and delivery is the only place left to refuse it.
    """
    unusable = f"{field} is not a URL this server can parse: {UNPARSEABLE_URL}"
    host, dialled = urlsplit(url).hostname, dialled_host(url)
    if host is None or dialled is None:
        raise refusal(unusable)
    name = _judged_host(host)
    if _as_ip(name) is not None or name == "localhost" or name.endswith(".localhost"):
        # A caller may only have judged the plain spelling, so another one is judged here for all.
        if judge_literals or name != host:
            _refuse_blocked_host(host, field=field, refusal=refusal, reason_for=reason_for)
        if name == host:
            return  # otherwise a literal was already judged, exhaustively, by the schema
        # Not the end of it for another spelling: `10.0.5.20.` is a name to the resolver, which
        # may send it anywhere, and the request will ask.

    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(loop.getaddrinfo(dialled, None, type=socket.SOCK_STREAM), _RESOLVE_TIMEOUT_SECONDS)
    except UnicodeError as exc:
        # Python will not ask about a label DNS cannot carry: an empty one, or one of more than 63
        # characters. The request would, so this is no answer to go by.
        raise refusal(unusable) from exc
    except OSError:
        # gaierror and TimeoutError are both OSError. They mean "no answer", not "blocked".
        return

    for info in infos:
        address = _as_ip(str(info[4][0]))
        if address is None:
            continue
        reason = reason_for(address)
        if reason is not None:
            raise refusal(f"{field} may not point at {host}: it resolves to {address}, which is {reason}")


# --- AI endpoints (#319) ----------------------------------------------------------------

# The gate records the destination in ShareLog.endpoint, a String(255): a URL that
# cannot be recorded cannot be dialled.
INFERENCE_MAX_BASE_URL_LENGTH = 255

_LOCAL_SUFFIXES = (".internal", ".localhost")


def _is_local_host(host: str) -> bool:
    """A host the plain-http exception below applies to: the machine itself, the
    container runtime's alias for it, or a private network. `.local` is deliberately
    not here — mDNS names are the LAN, and the LAN is still the wire."""
    lowered = host.lower().rstrip(".")
    if lowered == "localhost" or lowered.endswith(_LOCAL_SUFFIXES):
        return True
    ip = _as_ip(host)
    if ip is None:
        return False
    ip = _unwrap(ip)
    return ip.is_loopback or ip.is_private


def validate_inference_base_url(value: str, *, carries_key: bool) -> str:
    """The base URL of a model endpoint as it may be dialled, or BlockedBaseUrl.

    Looser than `validate_mdm_base_url` in two places, on purpose: plain http is
    allowed (the endpoints this feature exists for are on the host, over http), and
    loopback literals are allowed (see `inference_blocked_reason`). Stricter in one: a
    key over plain http to a host that is not local is refused, because that is a
    credential on the wire in clear to somewhere the operator does not own. A local host
    is not proof of ownership either: a Mac's loopback is every account's, which the Mac
    app answers by proving the listener (``app.ai.adapters._proven_listener``).
    """
    url = value.strip()
    if not url:
        raise BlockedBaseUrl("baseUrl is required")
    if len(url) > INFERENCE_MAX_BASE_URL_LENGTH:
        raise BlockedBaseUrl(f"baseUrl must be at most {INFERENCE_MAX_BASE_URL_LENGTH} characters")
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError as exc:
        raise BlockedBaseUrl(f"baseUrl is not a URL this server can parse: {UNPARSEABLE_URL}") from exc
    if parsed.scheme not in ("http", "https"):
        raise BlockedBaseUrl(f"baseUrl must be an absolute http:// or https:// URL, not {parsed.scheme or 'a bare hostname'!r}")
    if parsed.username or parsed.password:
        raise BlockedBaseUrl("baseUrl must not carry credentials in the URL (user:password@host)")
    if parsed.query or parsed.fragment:
        raise BlockedBaseUrl("baseUrl must be a server URL with no query string or fragment")
    host = parsed.hostname
    if not host:
        raise BlockedBaseUrl("baseUrl names no host")
    literal = _as_ip(_judged_host(host))
    if literal is not None:
        reason = inference_blocked_reason(literal)
        if reason is not None:
            raise BlockedBaseUrl(f"baseUrl points at {reason}, which this server will not dial")
    if carries_key and parsed.scheme == "http" and not _is_local_host(host):
        raise BlockedBaseUrl(
            "a key over plain http to a host that is not local would travel in clear; use https or a local address"
        )
    return url.rstrip("/")


def destination_for_log(url: str) -> str:
    """What the share log records for a dialled endpoint: the origin only. The path
    is the wire's, and the query string can never exist (refused above)."""
    parsed = urlsplit(url)
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname}{port}"


# A signed link is longer than an operator-typed URL — a query string carrying an
# expiry and a signature — so the ceiling is the destination's, doubled, rather than
# the same number for a different shape of URL.
MAX_CORPUS_URL_LENGTH = 2048


def validate_corpus_url(value: str, *, name: str = "the corpus link") -> str:
    """The corpus link as it may be dialled, or `BlockedCorpusUrl` naming what is wrong.

    `https` only, with **no plaintext opt-in**: unlike a lab SIEM, the far end of this one
    is our own published store, so there is no legitimate configuration in which it is
    plain http, and an epoch fetched in clear is one a network can substitute. A query
    string is expected — the link is signed — and only a fragment is refused, because
    `httpx` drops it and the URL dialled would not be the URL named.

    Syntax and literal addresses only, like its two siblings: a hostname is judged when it
    resolves. The refusals it shares with them are the point — loopback would name this
    container's own network namespace, and link-local is the cloud metadata endpoint.

    `name` is what the sentences call the link. The exchange's second signed link, LoonSec's
    patch-policy document (#614, `app.core.patch_policy_feed`), is held to the same rules and
    named as itself; the corpus's sentences are unchanged.
    """
    url = value.strip()
    if not url:
        raise BlockedCorpusUrl(f"{name} is empty")
    if len(url) > MAX_CORPUS_URL_LENGTH:
        raise BlockedCorpusUrl(f"{name} is longer than {MAX_CORPUS_URL_LENGTH} characters")
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError as exc:
        raise BlockedCorpusUrl(f"{name} is not a URL this server can parse: {UNPARSEABLE_URL}") from exc
    if parsed.scheme != "https":
        raise BlockedCorpusUrl(f"{name} must be an absolute https:// URL, not {parsed.scheme or 'a bare hostname'!r}")
    if parsed.username or parsed.password:
        raise BlockedCorpusUrl(f"{name} must not carry credentials in the URL (user:password@host)")
    if parsed.fragment:
        raise BlockedCorpusUrl(f"{name} must not carry a fragment: it would be dropped before the request")
    host = parsed.hostname
    if not host:
        raise BlockedCorpusUrl(f"{name} must name a host")
    _refuse_blocked_host(host, field=name, refusal=BlockedCorpusUrl)
    return url


def corpus_url_for_log(url: str) -> str:
    """The origin only, for the one line an operator reads. **The query string is the
    credential** — a signed link is a capability — so it never reaches a log, a share-log
    payload, or the database; nothing stores the link at all."""
    return destination_for_log(url)
