"""The Addigy transport: every request to one Addigy organization, and the reply it hands back (#1228).

Reads only. One request at a time and at most ten a second, a tenth of what Addigy allows, because Addigy locks a token
that overruns its limit. A 429 is therefore never retried. Nothing here touches the database, and no organization but the
connection's own is asked for: Addigy's `multitenancy` parameter, which adds child organizations, is never sent.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any, NamedTuple
from urllib.parse import quote, urlsplit

import httpx

from app.core.user_agent import build_user_agent
from app.mdm.addigy.errors import (
    AddigyPermissionRefused,
    AddigyThrottled,
    AddigyTokenRefused,
    AddigyUnexpected,
    AddigyUnreachable,
    AddigyWrongOrganization,
)
from app.mdm.transport import connection_checks

API_PATH = "/api/v2"
_SECONDS_BETWEEN_REQUESTS = 0.1
_TRANSIENT_STATUSES = (502, 503, 504)
_TRANSIENT_RETRIES = 2
_RETRY_BASE_SECONDS = 1.0
_DEVICES_PER_PAGE = 50
_APPS_PER_PAGE = 100  # Addigy treats a larger number as this one


class Read(NamedTuple):
    """One kind of read: what it is called in a sentence, and the token permission Addigy asks for it."""

    what: str
    permission: str


TOKEN = Read("the token's organization", "a permission to read its own organization")
FACTS = Read("the list of device facts", "View Custom Facts")
POLICIES = Read("policies", "permission to view policies")
DEVICES = Read("Macs", "View Devices")
APPS = Read("installed apps", "View Devices")

# What the connection form shows, in Addigy's own names, which are never translated. A token with these two reads
# everything here: Addigy names no permission for the policy list, and answered it without one (2026-12-24).
REQUIRED_PERMISSIONS = ("View Devices", "View Custom Facts")


class TokenIdentity(NamedTuple):
    organization_id: str
    token_name: str


class AddigyClient:
    def __init__(self, *, base_url: str, organization_id: str, api_token: str, user_agent_override: str | None = None) -> None:
        # The form asks for Addigy's address; an operator who pastes the API's own gets the same requests.
        self.base_url = base_url.strip().rstrip("/").removesuffix(API_PATH)
        self.organization_id = organization_id
        self._api_token = api_token
        self._user_agent = build_user_agent("sync", user_agent_override)
        self._next_request_at = 0.0
        self.request_count = 0

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).netloc

    @asynccontextmanager
    async def http(self) -> AsyncIterator[httpx.AsyncClient]:
        # Redirects stay off: following one would send the token to an address nobody saved.
        async with httpx.AsyncClient(timeout=30, follow_redirects=False, event_hooks=connection_checks("Addigy")) as client:
            yield client

    async def _ask(self, http: httpx.AsyncClient, read: Read, method: str, path: str, body: Mapping | None = None) -> Any:
        """One reply's JSON, or one of this module's errors. Every read here is safe to repeat, so a gateway's failure or a
        dropped connection is tried again; a refusal or a throttle is not."""
        for attempt in range(_TRANSIENT_RETRIES + 1):
            if attempt:
                await asyncio.sleep(_RETRY_BASE_SECONDS * attempt)
            await self._wait_for_turn()
            self.request_count += 1
            try:
                response = await http.request(
                    method,
                    f"{self.base_url}{API_PATH}{path}",
                    json=body,
                    headers={"x-api-key": self._api_token, "Accept": "application/json", "User-Agent": self._user_agent},
                )
            except httpx.RequestError as exc:
                if attempt < _TRANSIENT_RETRIES:
                    continue
                raise AddigyUnreachable(type(exc).__name__) from exc
            if response.status_code not in _TRANSIENT_STATUSES or attempt == _TRANSIENT_RETRIES:
                break
        return _answer(response, read)

    async def _wait_for_turn(self) -> None:
        clock = asyncio.get_running_loop().time
        if (early := self._next_request_at - clock()) > 0:
            await asyncio.sleep(early)
        self._next_request_at = clock() + _SECONDS_BETWEEN_REQUESTS

    async def identify(self, http: httpx.AsyncClient) -> TokenIdentity:
        """Which organization the token belongs to, by Addigy's own answer."""
        reply = await self._ask(http, TOKEN, "GET", "/configuration/whoami")
        organization = reply.get("organization_id") if isinstance(reply, Mapping) else None
        if not organization or not isinstance(organization, str):
            raise AddigyUnexpected(TOKEN.what, "it names no organization")
        return TokenIdentity(organization, str(reply.get("name") or ""))

    async def require_own_organization(self, http: httpx.AsyncClient) -> TokenIdentity:
        """Refuse a token of another organization before anything else is read."""
        identity = await self.identify(http)
        if identity.organization_id.casefold() != self.organization_id.casefold():
            raise AddigyWrongOrganization(chosen=self.organization_id, actual=identity.organization_id)
        return identity

    async def fetch_fact_definitions(self, http: httpx.AsyncClient) -> list[dict]:
        return _rows(await self._ask(http, FACTS, "GET", f"/o/{self._organization}/facts"), FACTS)

    async def fetch_policies(self, http: httpx.AsyncClient) -> list[dict]:
        rows = _rows(await self._ask(http, POLICIES, "POST", "/oa/policies/query", {"policies": None}), POLICIES)
        return [row for row in rows if self.owns(row)]

    async def iter_devices(self, http: httpx.AsyncClient, fact_identifiers: list[str]) -> AsyncIterator[dict]:
        """Every device of the organization, a page at a time and sorted by the ID that never changes. Addigy pages by
        position, so a device deleted between two pages moves the rest up and one of them is on neither: a caller that
        misses a Mac asks for it with `fetch_device` before believing it is gone."""
        page, fetched = 1, 0
        while True:
            # The trailing slash is Addigy's: without it the same request answers 307, which is not followed.
            reply = await self._ask(
                http,
                DEVICES,
                "POST",
                f"/o/{self._organization}/devices/",
                {
                    "page": page,
                    "per_page": _DEVICES_PER_PAGE,
                    "sort_field": "agentid",
                    "sort_direction": "asc",
                    "desired_fact_identifiers": fact_identifiers,
                },
            )
            rows, total = _page(reply, DEVICES)
            for row in rows:
                yield row
            # By what came, not by what was asked for: a page Addigy keeps shorter than asked is not the last one.
            fetched += len(rows)
            if not rows or fetched >= total:
                return
            page += 1

    async def fetch_device(self, http: httpx.AsyncClient, fact_identifiers: list[str], agent_id: str) -> dict | None:
        """One device by its agent ID, or None when Addigy says it has no such device, which is the one answer that lets a
        Mac be counted as gone. An answer about another device, or a count with no device, is not that answer."""
        reply = await self._ask(
            http,
            DEVICES,
            "POST",
            f"/o/{self._organization}/devices/",
            {
                "page": 1,
                "per_page": 1,
                "desired_fact_identifiers": fact_identifiers,
                "query": {"filters": [{"audit_field": "agentid", "operation": "=", "value": agent_id}]},
            },
        )
        rows, total = _page(reply, DEVICES)
        if found := next((row for row in rows if row.get("agentid") == agent_id), None):
            return found
        if rows or total:
            raise AddigyUnexpected(DEVICES.what, "it does not answer for the Mac that was asked about")
        return None

    async def fetch_apps(self, http: httpx.AsyncClient, agent_id: str) -> list[dict] | None:
        """The apps MDM reports for one Mac, or None when Addigy's pages name different totals or do not add up to them: a
        list that moved while it was read is not a list to compare with the last one."""
        apps: list[dict] = []
        totals: set[int] = set()
        while True:
            reply = await self._ask(
                http,
                APPS,
                "POST",
                "/oa/installed-apps/mdm/query",
                {
                    "agent_ids": [agent_id],
                    "limit": _APPS_PER_PAGE,
                    "skip": len(apps),
                    "sort_field": "identifier",
                    "sort_direction": "asc",
                },
            )
            rows, total = _page(reply, APPS)
            totals.add(total)
            if len(apps) + len(rows) < total:
                # The identifier sorted by is not unique, and Addigy promises no order among equals: two copies of one app
                # split between two pages could come as the same copy twice. They are read together, on the next page.
                last = next((row.get("identifier") for row in reversed(rows)), None)
                rows = [row for row in rows if row.get("identifier") != last] or rows
            apps.extend(rows)
            if not rows or len(apps) >= total:
                break
        if totals != {len(apps)} or not all(self.owns(row) and row.get("agent_id") == agent_id for row in apps):
            return None
        return apps

    def owns(self, row: Mapping) -> bool:
        """Whether Addigy says this row belongs to the connection's organization."""
        return str(row.get("orgid") or "").casefold() == self.organization_id.casefold()

    @property
    def _organization(self) -> str:
        return quote(self.organization_id, safe="")


def _answer(response: httpx.Response, read: Read) -> Any:
    status = response.status_code
    if status == 401:
        raise AddigyTokenRefused
    if status == 403:
        raise AddigyPermissionRefused(read.what, read.permission)
    if status == 429:
        raise AddigyThrottled
    if status != 200:
        raise AddigyUnexpected(read.what, f"HTTP {status}")
    try:
        return response.json()
    except (ValueError, RecursionError):
        raise AddigyUnexpected(read.what, "it is not JSON") from None


def _rows(value: Any, read: Read) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise AddigyUnexpected(read.what, "it holds no list")
    return value


def _page(reply: Any, read: Read) -> tuple[list[dict], int]:
    """One page's rows and the total Addigy names. An answer with no list is refused rather than read as an empty fleet or as
    a Mac with no apps. When there is nothing, Addigy sends the empty list and leaves the total out."""
    metadata = reply.get("metadata") if isinstance(reply, Mapping) else None
    if not isinstance(metadata, Mapping):
        raise AddigyUnexpected(read.what, "it holds no page")
    rows, total = _rows(reply.get("items"), read), metadata.get("total")
    if total is None and not rows:
        return [], 0
    if type(total) is not int or total < 0:
        raise AddigyUnexpected(read.what, "it names no total")
    return rows, total
