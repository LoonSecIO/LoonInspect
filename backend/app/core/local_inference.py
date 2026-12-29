"""Resolve and pin local-only inference destinations before inventory leaves the pod (#409).

Local means a loopback or private network address, never a hosted provider. It does not mean
the operator's own account: on a Mac, every user account shares loopback, so in the Mac app the
adapters also prove that a program of this macOS account is listening at the pinned address
before anything is sent (``app.ai.adapters._proven_listener``).
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass

from app.ai.providers import Provider
from app.core.egress import BlockedBaseUrl, dialled_host, inference_blocked_reason

LOCAL_ONLY = (
    "Exclusion ranking sends candidates only to Apple Foundation Models or an OpenAI-compatible endpoint at a "
    "loopback or private network address, never to a hosted provider. Save one in Settings › AI."
)
_NETWORKS = tuple(ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))


def _address(value: str):
    address = ipaddress.ip_address(value)
    return getattr(address, "ipv4_mapped", None) or address


def local_address(value: str) -> bool:
    address = _address(value)
    return inference_blocked_reason(address) is None and (
        address.is_loopback or any(address in network for network in _NETWORKS if address.version == network.version)
    )


async def pinned_address(url: str) -> str:
    return await _pin(url, allow_https_router=False)


async def pinned_router_address(url: str) -> str:
    """Only Ask's explicitly approved HTTPS card may use a public address."""
    if not url.startswith("https://"):
        raise BlockedBaseUrl(LOCAL_ONLY)
    return await _pin(url, allow_https_router=True)


async def _pin(url: str, *, allow_https_router: bool) -> str:
    host = dialled_host(url)
    if not host:
        raise BlockedBaseUrl(LOCAL_ONLY)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM), timeout=2)
            addresses = sorted({str(info[4][0]) for info in infos})
        except (OSError, UnicodeError) as exc:
            raise BlockedBaseUrl("The local AI endpoint could not be resolved. Check its address and DNS, then retry.") from exc
    else:
        addresses = [str(address)]
    if not addresses or not all(
        local_address(address)
        or (allow_https_router and _address(address).is_global and inference_blocked_reason(_address(address)) is None)
        for address in addresses
    ):
        raise BlockedBaseUrl(LOCAL_ONLY)
    return addresses[0]


@dataclass(frozen=True, slots=True)
class SensitiveTextDestination:
    connect_ip: str | None = None
    reason: str | None = None

    @property
    def allowed(self) -> bool:
        return self.connect_ip is not None


async def sensitive_text_destination(provider: Provider, base_url: str, model: str) -> SensitiveTextDestination:
    """Refuse until a trusted runtime can bind on-device execution to this request."""
    return SensitiveTextDestination(reason="on_device_execution_unverified")
