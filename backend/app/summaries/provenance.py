"""Destination identity for a summary at dispatch (#1237)."""

from ipaddress import ip_address

import httpx

from app.ai.providers import BUILTIN_APPLE
from app.summaries.evidence import digest


def destination_id(base: str, connect_ip: str | None) -> str:
    """Bind the validated endpoint, including its path, to the transport's address pin.

    No lookups here. A later DNS answer or card edit says nothing about a past
    call. An unpinned manual request gets its own identity even for an IP literal.
    """
    url = httpx.URL(base.rstrip("/"))
    port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
    pin = str(ip_address(connect_ip)) if connect_ip is not None else None
    return digest([url.scheme, url.raw_host.decode("ascii"), port, url.raw_path.decode("ascii"), pin])


def matches_destination(stored: str | None, base: str, connect_ip: str | None) -> bool:
    """Automatic reuse needs a known original destination and a current, validated pin."""
    return bool(stored and (connect_ip or base == BUILTIN_APPLE) and stored == destination_id(base, connect_ip))
