"""Private device-summary routes, checked without retrieving a key or calling a model.

The settings routes enforce SYSTEM_READ / SYSTEM_WRITE. Workers have no browser
principal. Both must use the tenant's current consent, master switch and saved cards.
A listener being busy or stopped is a scheduling decision. It never authorizes a
different destination or invalidates a card by itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.providers import HostReach, Provider, Wire, apple_model_refused
from app.api.ai import judged_endpoint
from app.core import apple_requirements
from app.core.ai import ai_features_enabled
from app.core.ai_configs import SavedConfig, list_configs
from app.core.local_inference import pinned_address
from app.models.schema import DataSharingSettings


@dataclass(frozen=True, slots=True, repr=False)
class Target:
    """Use the pin for discovery and completion. Keep the original origin for the audit."""

    provider: Provider
    config: SavedConfig
    wire: Wire
    base: str
    destination: str
    host: str | None
    connect_ip: str

    @property
    def address(self) -> tuple[str, int]:
        # An alias, provider name or different path on the same socket is not capacity.
        url = urlsplit(self.base)
        ip = ip_address(self.connect_ip)
        if isinstance(ip, IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return str(ip), url.port or (443 if url.scheme == "https" else 80)


async def _target(config: SavedConfig) -> Target | None:
    if config.provider not in (Provider.apple_fm, Provider.openai_compatible):
        return None
    provider = Provider(config.provider)
    if not config.model.strip() or apple_model_refused(provider, config.model):
        return None
    try:
        reach = HostReach(config.host_reach) if config.host_reach else None
        wire, base, destination, host = await judged_endpoint(provider, reach, config.base_url, carries_key=config.has_key)
        # Manual inference also supports hosted services. Only Automatic requires
        # every DNS result to be private, and pins the chosen address for the call.
        if urlsplit(base).port == 0:
            return None
        connect_ip = await pinned_address(base)
    except (HTTPException, ValueError, OSError):
        # Unknown legacy reach, invalid URL, unresolvable or non-private address.
        # One refused card must not suppress another valid service.
        return None
    if provider is Provider.apple_fm:
        card = apple_requirements.card_of(base, config.host_reach, config.model)
        if not (await apple_requirements.judge(card, config.verified_window)).met:
            return None
    return Target(provider, config, wire, base, destination, host, connect_ip)


async def eligible_targets(db: AsyncSession) -> tuple[Target, ...]:
    """Return one eligible card per address, in the existing saved-card order.

    Never cache this decision across save, dispatch or publication. Scalar column
    reads also see consent withdrawal and card edits outside this session.
    """
    if not await ai_features_enabled(db) or not await db.scalar(select(DataSharingSettings.ai_inference)):
        return ()
    distinct: dict[tuple[str, int], Target] = {}
    for config in await list_configs(db):
        target = await _target(config)
        if target is not None:
            distinct.setdefault(target.address, target)
    return tuple(distinct.values())
