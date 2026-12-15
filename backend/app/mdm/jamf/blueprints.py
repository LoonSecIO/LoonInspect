"""Read Jamf Platform Blueprints using an environment-scoped integration.

The Platform gateway has a separate token audience and permission model. Keep the
entire session local to one sweep. Only metadata selected below crosses the response
boundary, even when a component contains a legacy profile, asset or credential.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import time
from collections.abc import Awaitable, Callable

import httpx

from app.core.user_agent import build_user_agent
from app.mdm.jamf.client import _retry_delay, _token_lifetime
from app.mdm.jamf.contract import LABEL_WIDTH, fit, parse_jamf_datetime
from app.mdm.tracked_types import CollectionResult, TrackedObject

_HOSTS = {region: f"https://{region}.api.jamfcloud.com" for region in ("us", "eu", "apac")}
_BASE = "/blueprints/v1/blueprints"
_UUID = re.compile(r"[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}")
_PAGE_SIZE = 100
_MAX_PAGES = 1000
_MAX_BYTES = 8 * 1024 * 1024
_RETRIES = 2
_AUTH = "Platform sign-in was refused. Check the Jamf Account integration's region, credentials and expiry."
_PERMISSION = "Platform access was denied. Check environment scope, the environment ID and blueprints:read in Jamf Account."
_INVALID = "Jamf Platform returned incomplete or invalid Blueprint data. Check the environment and retry the sweep."
_RETRY = "The Blueprint service did not respond reliably. Check regional gateway connectivity and retry the sweep."
_INCOMPLETE = "The Blueprint list was incomplete or changed during collection. Retry the sweep to confirm coverage."
_Heartbeat = Callable[[], Awaitable[None]]


class _Failure(Exception):
    """A safe, actionable reason. Never include response bodies or exception text."""

    def __init__(self, state: str, reason: str, *, stop: bool = False) -> None:
        super().__init__(reason)
        self.state = state
        self.stop = stop


def _require(valid: bool, reason: str = _INVALID) -> None:
    if not valid:
        raise _Failure("failed", reason)


def _uuid(value: object) -> str:
    _require(isinstance(value, str) and _UUID.fullmatch(value) is not None)
    return value.lower()


def _name(value: object) -> str:
    _require(isinstance(value, str) and 0 < len(value) <= 200)
    name = fit(value, LABEL_WIDTH)
    _require(bool(name.strip()))
    return name


def _wait(response: httpx.Response, attempt: int) -> float:
    # Gateway limits reset at a Unix timestamp. Service limits (notably /report)
    # can be hit even when gateway allowance remains.
    if response.headers.get("x-ratelimit-remaining") == "0":
        reset = response.headers.get("x-ratelimit-reset", "")
        if reset.isascii() and reset.isdecimal():
            return min(30.0, max(0.1, float(reset) - time.time()))
    return min(30.0, _retry_delay(response, attempt, cap=None))


async def _body(response: httpx.Response) -> dict:
    payload = bytearray()
    async for chunk in response.aiter_bytes():
        _require(len(payload) + len(chunk) <= _MAX_BYTES, "Blueprint response exceeded 8 MiB. Check the size of its components.")
        payload.extend(chunk)
    try:
        value = json.loads(payload)
    except (ValueError, RecursionError):
        raise _Failure("failed", _INVALID) from None
    _require(isinstance(value, dict))
    return value


class _Platform:
    def __init__(self, http: httpx.AsyncClient, environment: str, client_id: str, secret: str, heartbeat: _Heartbeat | None):
        self.http = http
        self.environment = environment
        self.form = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret}
        self.heartbeat = heartbeat
        self.token = ""
        self.expiry = 0.0

    async def _send(self, path: str, *, params: dict | None = None, sign_in: bool = False) -> dict:
        limited = False
        for attempt in range(_RETRIES + 1):
            if self.heartbeat:
                await self.heartbeat()
            headers = {} if sign_in else {"X-Environment-Id": self.environment, "Authorization": f"Bearer {self.token}"}
            try:
                async with (
                    asyncio.timeout(30),
                    self.http.stream(
                        "POST" if sign_in else "GET", path, params=params, headers=headers, data=self.form if sign_in else None
                    ) as response,
                ):
                    status = response.status_code
                    if status == 200:
                        return await _body(response)
                    if status == 401 and not sign_in:
                        raise _Failure("expired", _AUTH)
                    if sign_in and status in (400, 401, 403):
                        raise _Failure("inaccessible", _AUTH)
                    if status == 403:
                        raise _Failure("inaccessible", _PERMISSION)
                    if status == 404:
                        raise _Failure("unavailable", "Blueprint data was unavailable. Check the environment and deployment.")
                    if status in (405, 501):
                        raise _Failure("unsupported", "This Blueprint read is unsupported. Check Platform API availability.")
                    if status not in (429, 500, 502, 503, 504):
                        raise _Failure("failed", f"Platform returned HTTP {status}. Check the region and integration settings.")
                    limited = status == 429
                    delay = _wait(response, attempt)
            except (httpx.TransportError, TimeoutError):
                limited = False
                delay = 2**attempt
            except (httpx.HTTPError, httpx.InvalidURL):
                raise _Failure("failed", _INVALID) from None
            if attempt < _RETRIES:
                await asyncio.sleep(delay)
        if limited:
            raise _Failure("failed", "Jamf Platform is limiting Blueprint reads. Retry after the rate limit resets.")
        raise _Failure("failed", _RETRY)

    async def _authenticate(self) -> None:
        start = time.monotonic()
        try:
            auth = await self._send("/auth/token", sign_in=True)
        except _Failure as exc:
            # All remaining reads need this token. Never try the same rejected
            # credentials separately for every remaining Blueprint and report.
            raise _Failure(exc.state, str(exc), stop=True) from None
        token = auth.get("access_token")
        try:
            lifetime = _token_lifetime(auth)
        except OverflowError:
            lifetime = None
        if not (isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token) and lifetime and math.isfinite(lifetime)):
            raise _Failure("inaccessible", _AUTH, stop=True)
        self.token, self.expiry = token, start + lifetime

    async def get(self, path: str, *, params: dict | None = None) -> dict:
        for _ in range(2):
            if time.monotonic() >= self.expiry:
                await self._authenticate()
            try:
                return await self._send(path, params=params)
            except _Failure as exc:
                if exc.state != "expired":
                    raise
                self.expiry = 0
        raise _Failure("inaccessible", _AUTH, stop=True)


# From Jamf's Blueprints OpenAPI component discriminator. Only known component
# types get declarative semantics. New identifiers remain visible as unknown.
_NATIVE = {
    "com.jamf.ddm-strict",
    "com.jamf.ddm.custom-declarations",
    "com.jamf.ddm.audio-accessory-settings",
    "com.jamf.ddm.disk-management",
    "com.jamf.ddm.math-settings",
    "com.jamf.ddm.passcode-settings",
    "com.jamf.ddm.safari-bookmarks",
    "com.jamf.ddm.safari-extensions",
    "com.jamf.ddm.safari-settings",
    "com.jamf.ddm.software-update-settings",
    "com.jamf.ddm.sw-updates",
    "com.jamf.ddm.app-managed",
}


def _declaration(raw: dict) -> dict:
    _require(isinstance(raw, dict))
    kind, channel, identifier = raw.get("kind"), raw.get("channelType"), raw.get("type")
    _require(channel in ("USER", "SYSTEM") and kind in ("CONFIGURATION", "ASSET"))
    _require(isinstance(identifier, str) and re.fullmatch(r"com\.apple\.[A-Za-z0-9._-]{1,200}", identifier) is not None)
    return {"type": identifier, "channelType": channel, "kind": kind}


def _component(raw: dict) -> dict:
    _require(isinstance(raw, dict))
    identifier = raw.get("identifier")
    _require(
        isinstance(identifier, str)
        and len(identifier) <= 200
        and re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)+", identifier) is not None
    )
    kind = "declarative" if identifier in _NATIVE else "unknown"
    if identifier == "com.jamf.ddm-configuration-profile":
        kind = "legacy_profile"
    item = {"identifier": identifier, "kind": kind}
    if identifier in ("com.jamf.ddm.custom-declarations", "com.jamf.ddm-strict"):
        config = raw.get("configuration")
        _require(isinstance(config, dict) and isinstance(config.get("declarations"), list))
        _require(1 <= len(config["declarations"]) <= 100)
        item["declarations"] = [_declaration(d) for d in config["declarations"]]
    return item


def _definition(raw: dict, object_id: str) -> TrackedObject:
    _require(_uuid(raw.get("id")) == object_id)
    scope = raw.get("scope")
    groups = None
    if scope is not None:
        _require(isinstance(scope, dict) and isinstance(scope.get("deviceGroups"), list))
        groups = sorted({_uuid(group) for group in scope["deviceGroups"]})
    steps = raw.get("steps")
    _require(isinstance(steps, list) and len(steps) <= 100)
    metadata, conditions = [], []
    for index, step in enumerate(steps):
        _require(isinstance(step, dict))
        parts = step.get("components")
        _require(isinstance(parts, list) and 1 <= len(parts) <= 100)
        predicate = step.get("activationPredicate")
        _require(predicate is None or (isinstance(predicate, str) and len(predicate) <= 10000))
        if predicate:
            conditions.append((index, predicate))
        metadata.append({"conditional": bool(predicate), "components": [_component(part) for part in parts]})
    # The ledger compares the private marker but suppresses both values in reports.
    marker = hashlib.sha256(json.dumps(conditions).encode()).hexdigest()
    fields = {"deviceGroups": groups, "steps": metadata, "activationDigest": marker}
    return TrackedObject(object_id, _name(raw.get("name")), fields)


def _status(summary: dict, report: dict, object_id: str) -> TrackedObject:
    deployment = summary.get("deploymentState")
    _require(isinstance(deployment, dict) and deployment.get("state") in ("DEPLOYED", "NOT_DEPLOYED", "OUT_OF_DATE"))
    fields = {"deploymentState": deployment["state"], "lastDeployment": None}
    last = deployment.get("lastDeployment")
    if last is not None:
        _require(isinstance(last, dict) and last.get("state") in ("PENDING", "DEPLOYING", "SUCCEEDED", "FAILED"))
        stamp = last.get("started")
        _require(isinstance(stamp, str))
        try:
            started = parse_jamf_datetime(stamp)
        except OverflowError:
            started = None
        _require(started is not None)
        fields["lastDeployment"] = {"started": started.isoformat(), "state": last["state"]}
    for key in ("succeeded", "failed", "pending"):
        count = report.get(key)
        _require(type(count) is int and 0 <= count <= 2**31 - 1)
        fields[key] = count
    return TrackedObject(object_id, _name(summary.get("name")), fields)


async def _discover(client: _Platform, summaries: dict[str, dict]) -> None:
    """Read the list before details so a long report pass cannot move the page boundaries."""
    expected = None
    for page in range(_MAX_PAGES):
        envelope = await client.get(_BASE, params={"page": page, "page-size": _PAGE_SIZE, "sort": "created:asc,id:asc"})
        rows = envelope.get("results")
        total = envelope.get("totalCount")
        _require(isinstance(rows, list) and len(rows) <= _PAGE_SIZE, _INCOMPLETE)
        _require(type(total) is int and total >= 0 and (expected is None or expected == total), _INCOMPLETE)
        reported_page = envelope.get("page", page)
        _require(type(reported_page) is int and reported_page == page, _INCOMPLETE)
        expected = total
        for row in rows:
            _require(isinstance(row, dict))
            object_id = _uuid(row.get("id"))
            _require(object_id not in summaries and len(summaries) < total, _INCOMPLETE)
            summaries[object_id] = {"name": row.get("name"), "deploymentState": row.get("deploymentState")}
        more = len(summaries) < expected
        _require(envelope.get("hasNext", more) is more, _INCOMPLETE)
        if not more:
            return
        _require(bool(rows), _INCOMPLETE)
    raise _Failure("failed", _INCOMPLETE)


def _miss(result: CollectionResult, failure: _Failure) -> None:
    if result.state == "complete":
        result.state, result.reason = failure.state, str(failure)


async def _collect(client: _Platform, definitions: CollectionResult, reports: CollectionResult) -> None:
    summaries: dict[str, dict] = {}
    try:
        await _discover(client, summaries)
    except _Failure as exc:
        for result in (definitions, reports):
            _miss(result, exc)
        if not summaries or exc.stop or exc.state == "inaccessible":
            return

    definitions.discovered = reports.discovered = len(summaries)
    for object_id, summary in summaries.items():
        path = f"{_BASE}/{object_id}"
        try:
            detail = await client.get(path)
            definitions.objects.append(_definition(detail, object_id))
        except _Failure as exc:
            _miss(definitions, exc)
            if exc.stop:
                _miss(reports, exc)
                break
        try:
            report = await client.get(f"{path}/report")
            reports.objects.append(_status(summary, report, object_id))
        except _Failure as exc:
            _miss(reports, exc)
            if exc.stop:
                if len(definitions.objects) < len(summaries):
                    _miss(definitions, exc)
                break
    for result in (definitions, reports):
        if result.objects and result.reason:
            result.state = "partial"


async def collect_blueprints(
    *,
    region: str,
    environment_id: str,
    client_id: str,
    client_secret: str,
    between_waves: _Heartbeat | None = None,
) -> list[CollectionResult]:
    """Observe definitions and deployment reports independently of Jamf Pro."""
    definitions = CollectionResult("blueprint", "complete")
    reports = CollectionResult("blueprint_status", "complete")
    if not (
        region in _HOSTS
        and isinstance(environment_id, str)
        and _UUID.fullmatch(environment_id)
        and client_id
        and client_id.strip()
        and client_secret
        and client_secret.strip()
    ):
        reason = "Blueprint access is unconfigured. Check the Platform region, environment UUID and integration credentials."
        return [CollectionResult(item.kind, "unavailable", reason=reason) for item in (definitions, reports)]
    async with httpx.AsyncClient(
        base_url=_HOSTS[region],
        headers={"User-Agent": build_user_agent("jamf-blueprints"), "Accept": "application/json"},
        timeout=20,
        follow_redirects=False,
        trust_env=False,
    ) as http:
        client = _Platform(http, environment_id.lower(), client_id, client_secret, between_waves)
        await _collect(client, definitions, reports)
    return [definitions, reports]
