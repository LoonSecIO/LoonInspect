"""Address checks for a new Jamf Pro or Addigy connection, including a reconnect within a run."""

from __future__ import annotations

import ipaddress
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.core.egress import BlockedBaseUrl, blocked_address_reason, refuse_blocked_resolution
from app.mdm.credentials import CredentialUnusable


class MdmAddressRefused(CredentialUnusable):
    """The same standing refusal as a saved Base URL that cannot be used, found when connecting."""


def connection_checks(provider: str) -> dict[str, list[Callable[[httpx.Request], Awaitable[None]]]]:
    """Use HTTPX's trace extension at the two ends of TCP connect, before TLS or the first HTTP write.

    A pooled socket already has a checked peer. A fresh socket, even for a retry on a held sign-in,
    needs a new decision. Keep the trace local to the request so concurrent connections cannot share it.
    """
    blocked = (
        f"LoonInspect stopped the {provider} request because the Base URL resolves to a blocked address. "
        "Every IPv4 and IPv6 answer must be allowed. Check DNS and the Base URL in Settings › Connections, "
        "then run Test connection."
    )

    async def on_request(request: httpx.Request) -> None:
        url = request.url
        direct = False

        async def trace(event: str, info: dict[str, Any]) -> None:
            nonlocal direct
            if event.endswith(".connect_tcp.started"):
                # HTTPX has already selected the proxy (including NO_PROXY) and spelled the host for DNS.
                # Judge the MDM name even through a proxy, where only the proxy may have an answer.
                direct = info["host"] == url.raw_host.decode("ascii")
                try:
                    await refuse_blocked_resolution(str(url), judge_literals=True)
                except BlockedBaseUrl:
                    raise MdmAddressRefused(blocked) from None
            elif direct and event.endswith(".connect_tcp.complete"):
                # The transport resolves independently. Check the actual peer even if the first lookup
                # timed out. A proxy's socket ends at the operator's proxy, which can itself be local.
                stream = info["return_value"]
                try:
                    peer = stream.get_extra_info("server_addr")
                    address = ipaddress.ip_address(peer[0]) if peer else None
                except (OSError, ValueError):
                    address = None
                if address is None or blocked_address_reason(address):
                    await stream.aclose()
                    if address is None:
                        # A reset can leave no peer to inspect. Treat it like any other dropped connection.
                        raise httpx.ReadError(
                            f"LoonInspect could not verify the {provider} server address. "
                            "Check network access and retry Test connection."
                        )
                    raise MdmAddressRefused(blocked)

        request.extensions["trace"] = trace

    return {"request": [on_request]}
