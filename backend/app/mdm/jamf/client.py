"""The Jamf transport: every HTTP call to a Jamf Pro tenant, and the raw record it hands back.

Owns the sign-in exchange, the paged reads (computers, smart groups, extension-attribute definitions,
departments and buildings), the throttle and retry behaviour, and `normalize_computer`, which turns
one raw record into the provider-neutral device of app.schemas.payload. Jamf-specific — what an
Addigy sibling writes for itself — is the OAuth token exchange, the versioned REST paths (declared
once, with the privilege each needs, in app.mdm.jamf.privileges), the RSQL selector, the section
names of app.mdm.jamf.contract, and `parse_webhook_event`.
Provider-neutral in substance, and what that sibling should lift rather than reinvent: the adaptive
concurrency wave (`AdaptiveConcurrency`, `ThrottleCounters`), the transient-status retry ladder with
its capped Retry-After, the resend on a pooled connection the tenant dropped, and taking a token's
lifetime from the token response rather than from a constant. Nothing here touches the database; the
caller is app.mdm.service.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypeVar

import httpx

from app.core.user_agent import build_user_agent
from app.core.wire import instance_label
from app.mdm.jamf.contract import (
    SECTIONS,
    V0_SECTIONS,
    HoistedExtensionAttribute,
    fit,
    hoist_extension_attributes,
    jamf_section_param,
    parse_jamf_datetime,
    storable,
    unanswered_sections,
)
from app.mdm.jamf.errors import JamfResponseError, JamfSignInError, json_object
from app.mdm.jamf.sign_in import HeldSignIn, TokenState, clock
from app.mdm.transport import MdmAddressRefused, connection_checks
from app.schemas.payload import (
    MdmProvider,
    NormalizedApp,
    NormalizedDevice,
    NormalizedExtensionAttribute,
)

logger = logging.getLogger(__name__)

_PAGE_SIZE = 100

# Devices per computers-inventory page when the connection doesn't say otherwise.
# Field-tested at full sections; the limiter is sections, not the API — Jamf accepts
# pages up to 2000, but a full-section page that size is an enormous body for no
# latency win. The connection's sweep_page_size overrides this (#71).
DEFAULT_SWEEP_PAGE_SIZE = 400

# Pages (and smart-group detail reads) in flight at once — the ceiling. Internal
# rather than a setting: this is the knob that causes 429s, which makes it the knob
# the dynamic response (AdaptiveConcurrency, #74) owns — the admin's knob is the
# page size.
_CONCURRENCY = 4
# Clean waves in a row before a halved width earns one step back up.
_RECOVERY_WAVES = 3

# The tenant telling us to back off (429) or a hop failing transiently (502/503/504).
# Retried because a sweep is hundreds of idempotent GETs and one transient must not
# abort it; bounded because a tenant that is actually down should fail, loudly.
_TRANSIENT_STATUSES = (429, 502, 503, 504)
_MAX_TRANSIENT_RETRIES = 3
_RETRY_BASE_SECONDS = 1.0
# Retry-After is honored but capped: a sweep stalled minutes per request on a
# hostile or misconfigured header is worse than the failure it avoids.
_RETRY_AFTER_CAP_SECONDS = 30.0

# What of an OAuth token response may be shown to whoever asked for the test. See
# JamfClient.test_connection; `access_token` is absent on purpose and always will be.
_TOKEN_RESPONSE_ECHOED = ("token_type", "expires_in", "scope")

# How far ahead of its stated expiry a token is replaced. The only constant here on
# purpose: the lifetime itself is whatever the token response says, never a number
# this code believes. See _token_lifetime.
_TOKEN_REFRESH_MARGIN_SECONDS = 30.0

# What a request on a connection the server has already closed raises: the pooled
# connection a held sign-in lends (#412) can be closed by Jamf while it sits idle. Sent
# once more on a new connection; see JamfClient._send_once_more_if_dropped.
_DROPPED_CONNECTION = (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)

_T = TypeVar("_T")


@dataclass(slots=True)
class ThrottleCounters:
    """What the transport did to survive the tenant's rate limits.

    Accumulated on the client instance — one client is one run — and copied onto
    `Run.observations` by the sweep, so throttling is visible on the run an admin
    opens rather than buried in log lines, and a future dynamic tuner (#74) reads
    structured counters instead of parsing text.
    """

    throttled_429: int = 0
    retried_5xx: int = 0
    backoff_ms_total: int = 0

    def observations(self) -> dict[str, int]:
        """The nonzero counters, in Run.observations' flat integer vocabulary."""
        fields = {
            "throttled_429": self.throttled_429,
            "retried_5xx": self.retried_5xx,
            "backoff_ms_total": self.backoff_ms_total,
        }
        return {key: value for key, value in fields.items() if value}


@dataclass(slots=True)
class AdaptiveConcurrency:
    """AIMD over the sweep's in-flight width, scoped to one run (#74).

    Retry (_get) rescues the current request; this shapes the next wave. Any 429
    observed during a wave halves the width (multiplicative decrease, floor 1);
    after _RECOVERY_WAVES clean waves in a row the width steps back up by one
    (additive increase), to the ceiling. The page size is untouched — it is the
    admin's knob (#71), and the machine adjusts only the knob it owns. Nothing
    persists across runs: a fresh client starts at the ceiling.
    """

    width: int = _CONCURRENCY
    clean_waves: int = 0
    reductions: int = 0
    floor_seen: int = _CONCURRENCY
    changes: list[str] = field(default_factory=list)

    def after_wave(self, saw_429: bool) -> None:
        if saw_429:
            reduced = max(1, self.width // 2)
            if reduced < self.width:
                logger.warning(
                    "throttled by jamf; reducing sweep width",
                    extra={"width_before": self.width, "width_after": reduced},
                )
                self.changes.append(f"{self.width} → {reduced}")
                self.width = reduced
                self.reductions += 1
                self.floor_seen = min(self.floor_seen, self.width)
            self.clean_waves = 0
        else:
            self.clean_waves += 1
            if self.clean_waves >= _RECOVERY_WAVES and self.width < _CONCURRENCY:
                self.width += 1
                self.clean_waves = 0

    def observations(self) -> dict[str, int]:
        """Nonzero only, beside ThrottleCounters' keys in Run.observations."""
        if not self.reductions:
            return {}
        return {"concurrency_reductions": self.reductions, "concurrency_floor": self.floor_seen}


def _token_lifetime(body: dict) -> float | None:
    """How long a just-issued token may be used, from the token response's own
    `expires_in`; None when the response doesn't say and only a 401 can find out.

    Measured, not assumed. This module used to state that API client tokens last "30
    minutes by default"; one production tenant on Jamf Pro 11.31.1 answered
    expires_in=179 on three consecutive samples (2026-08-31) — seconds, off by an
    order of magnitude from the comment reviewers were trusting. Whether that 179 is a
    Jamf default, a per-API-client setting, or one tenant's own configuration is not
    something this code can see — so nothing is hardcoded. 179 seconds is what one real
    tenant returned; what gets used is whatever each tenant's response says.

    The margin is subtracted so the token is replaced before it dies in flight rather
    than after a wasted 401. Halving is the floor for a lifetime shorter than the
    margin — subtracting there would put the deadline in the past and re-authenticate
    before every request, which is the amplification this whole path exists to avoid.
    """
    raw = body.get("expires_in")
    try:
        # Tolerant of the string form: it is not what Jamf sends, but a token response
        # that spells the number differently is no reason to fall back to 401s.
        seconds = float(raw)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    return max(seconds - _TOKEN_REFRESH_MARGIN_SECONDS, seconds / 2)


def _retry_delay(response: httpx.Response, attempt: int, *, cap: float | None = _RETRY_AFTER_CAP_SECONDS) -> float:
    """Sweeps retain capped numeric waits. Webhooks honor numeric and HTTP-date
    Retry-After fully; their optional elapsed-time budget can expire during the wait.
    Other responses use exponential backoff with jitter."""
    header = response.headers.get("Retry-After", "").strip()
    if header.isascii() and header.isdecimal():
        seconds = float(header)
        return seconds if cap is None else min(seconds, cap)
    if header and cap is None:
        from email.utils import parsedate_to_datetime

        try:
            return max(0.0, (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            pass
    return _RETRY_BASE_SECONDS * (2**attempt) + random.uniform(0, 0.5)


# The computer events that warrant the fetch: a new device, or inventory just
# submitted. Everything else is parsed, named in the log, and dropped before a run
# row or an API call exists — above all ComputerCheckIn, a heartbeat every ~15
# minutes times every active device, whose reaction would be a run and three API
# reads per heartbeat for a record whose reportDate has not moved. That load stays
# outside this container by design (#76). An allowlist rather than a CheckIn
# denylist because the question is which events warrant the reaction, and the
# answer enumerates the warranted ones.
REACTIVE_WEBHOOK_EVENTS = frozenset({"ComputerAdded", "ComputerInventoryCompleted"})

# The platform every record this client reads belongs to (#233): `computers-inventory`
# is the Mac endpoint, and `devices.platform` is stamped from here rather than defaulted
# somewhere generic, so the client declares what it read. A mobile client stamps its own
# value from the device's OS — one of `ios` / `ipados` / `tvos` / `visionos`, the
# content-key spelling (docs/mobile-devices.md §2) — never this constant.
COMPUTER_PLATFORM = "macos"


@dataclass(frozen=True, slots=True)
class JamfWebhookEvent:
    """What a Jamf Pro computer webhook actually carries: an identity, not an inventory.

    Computer webhook payloads name the computer (jssID, udid, serial, a few general
    fields) and nothing else — no applications, no groups, no EAs. The ingest path
    therefore fetches the full record by id rather than normalizing the payload;
    treating the payload as inventory would diff an empty app list against the last
    one and report everything removed. Only REACTIVE_WEBHOOK_EVENTS earn that fetch;
    ComputerCheckIn in particular is parsed (its computer nests one level deeper)
    so the drop can name what it dropped, and deliberately nothing more.
    """

    event_name: str | None
    jamf_id: str | None
    udid: str | None
    serial_number: str | None
    id_present: bool = False
    id_type: str | None = None
    id_length: int | None = None


def computer_id(value: object) -> str | None:
    """A bounded ASCII decimal Jamf computer id, safe to use as one URL segment."""
    if type(value) is int:
        return str(value) if 0 <= value < 10**20 else None
    if isinstance(value, str) and 0 < len(value) <= 20 and value.isascii() and value.isdecimal():
        return value.lstrip("0") or "0"
    return None


def parse_webhook_event(payload: dict) -> JamfWebhookEvent:
    event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
    # ComputerCheckIn nests the computer one level deeper than the others.
    computer = event.get("computer") if isinstance(event.get("computer"), dict) else event
    webhook = payload.get("webhook") if isinstance(payload.get("webhook"), dict) else {}
    jamf_id = computer.get("jssID")
    if jamf_id is None:
        jamf_id = computer.get("id")
    event_name = webhook.get("webhookEvent")
    return JamfWebhookEvent(
        event_name=event_name if isinstance(event_name, str) else None,
        jamf_id=computer_id(jamf_id),
        udid=computer.get("udid"),
        serial_number=computer.get("serialNumber"),
        id_present="jssID" in computer or "id" in computer,
        id_type=type(jamf_id).__name__,
        id_length=len(jamf_id) if isinstance(jamf_id, (str, list, dict)) else None,
    )


class JamfClient:
    deadline: float | None = None
    provider = MdmProvider.jamf.value

    def __init__(
        self,
        base_url: str,
        client_id: str,
        client_secret: str,
        user_agent_override: str | None = None,
        held: HeldSignIn | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._user_agent_override = user_agent_override
        # The connection's held sign-in (#412), or None under No cache, where this run
        # signs in for itself on its own connection, as every run did before.
        self._held = held
        # The token, when to stop sending it, and the lock that makes one expiry cost one
        # token request (#221). Without the lock every coroutine in a wave that meets an
        # expired token POSTs for its own — _CONCURRENCY tokens issued where one was
        # needed, against a tenant that rate-limits. Borrowed from the held sign-in when
        # there is one, so every run and webhook of the connection shares one token.
        self._tokens = held.tokens if held is not None else TokenState()
        # Per run, always — never borrowed: the run copies these onto its own row, and a
        # client shared across runs would mix one sweep's throttling into a webhook's.
        self.throttle = ThrottleCounters()
        self.denied_group_reads: set[str] = set()
        self.adaptive = AdaptiveConcurrency()
        self.request_count = 0

    # Seam for tests: retry waits go through this so a scripted 429 doesn't cost the
    # suite real seconds. An attribute, not a wrapper method, so monkeypatching the
    # class reaches every instance.
    _sleep = staticmethod(asyncio.sleep)

    @property
    def host(self) -> str:
        """The collector's identity for the aperture: the Jamf Pro instance, exactly as
        Splunk's `source` names it (#226).

        Reconciled to `app.core.wire.instance_label` rather than reimplemented — the
        aperture and the HEC envelope must agree on one instance's identity, or two Jamf
        Pro instances behind one hostname on different ports (`jamf.corp.local:8443` and
        `:8444`) are two distinct `source` values in Splunk but one collector identity to
        the read aperture, silently merging their fleets there.
        """
        return instance_label(self._base_url)

    def _user_agent(self, comment: str) -> str:
        return build_user_agent(comment, self._user_agent_override)

    # --- transport -------------------------------------------------------------------

    @asynccontextmanager
    async def http(self) -> AsyncIterator[httpx.AsyncClient]:
        """One HTTP client for one run. Every fetch below takes it as an argument so a
        sweep reuses connections and a token across thousands of requests instead of
        opening a client per call. Under a cache mode it is the connection's pooled
        client, lent for the run (#412), so a webhook that follows another inside the
        keep-alive skips the TLS handshake too."""
        if self._held is not None:
            async with self._held.lease() as client:
                yield client
        else:
            async with httpx.AsyncClient(timeout=30, event_hooks=connection_checks("Jamf Pro")) as client:
                yield client

    async def sign_in(self) -> None:
        """Make sure a live token is held, requesting one only if it is not. The
        Perpetual cache renewal's whole job (#412); a run never needs it, since `_get`
        signs in as it goes."""
        async with self.http() as client:
            await self._authenticate(client)

    def _live_token(self) -> str | None:
        """The held token, if it is still worth sending. Monotonic, not wall clock: a
        sweep must not re-authenticate early (or, worse, late) because NTP stepped the
        clock under it."""
        tokens = self._tokens
        if tokens.token is None:
            return None
        if tokens.expires_at is not None and clock() >= tokens.expires_at:
            return None
        return tokens.token

    def _forget(self, token: str) -> None:
        """Drop the held token, but only if it is still the one that just failed.

        `self._token = None` was the old line, and with a wave in flight it could wipe
        a peer's freshly issued token: one coroutine refreshes, another's 401 — carrying
        the token that already expired — lands a moment later and clears the new one.
        Comparing first makes a late 401 harmless — and matters more now that the token
        may be shared by every run of the connection (#412).
        """
        tokens = self._tokens
        if tokens.token == token:
            tokens.token = None
            tokens.expires_at = None

    async def _authenticate(self, client: httpx.AsyncClient) -> str:
        token = self._live_token()
        if token:
            return token

        async with self._tokens.lock:
            # Re-checking here is the point of the lock, not belt and braces: whoever
            # waited almost always waited for a peer's refresh, and POSTing anyway
            # after acquiring it would issue exactly the tokens the lock exists to
            # stop being issued.
            token = self._live_token()
            if token:
                return token

            if self._tokens.failure_message is not None and clock() < self._tokens.failed_until:
                raise JamfSignInError(self._tokens.failure_message)
            try:
                response = await self._send_once_more_if_dropped(
                    lambda: client.post(
                        f"{self._base_url}/api/oauth/token",
                        data={
                            "grant_type": "client_credentials",
                            "client_id": self._client_id,
                            "client_secret": self._client_secret,
                        },
                        headers={"User-Agent": self._user_agent("auth")},
                    ),
                    path="/api/oauth/token",
                )
                response.raise_for_status()
                body = json_object(response, "token")
                token = body.get("access_token")
                if not isinstance(token, str) or not token.strip() or not token.isascii() or any(ord(c) < 33 for c in token):
                    raise JamfResponseError("Jamf Pro returned an invalid token response")
            except JamfResponseError:
                message = (
                    "Jamf Pro returned an invalid token response from /api/oauth/token — "
                    "Check the connection's base URL and run Test connection."
                )
                self._tokens.failed_until = clock() + 5.0
                self._tokens.failure_message = message
                raise JamfSignInError(message) from None
            except httpx.HTTPError as exc:
                # Only persistent credential/endpoint failures are shared. A cancelled
                # webhook or temporary outage must leave the next caller free to try.
                status = (
                    f"Jamf Pro answered {exc.response.status_code} on /api/oauth/token — "
                    if isinstance(exc, httpx.HTTPStatusError)
                    else ""
                )
                message = (
                    f"Signing in to Jamf Pro failed. {status}"
                    "Check the connection's base URL and credentials, then run Test connection."
                )
                if isinstance(exc, httpx.HTTPStatusError) and 400 <= exc.response.status_code < 500:
                    self._tokens.failed_until = clock() + 5.0
                    self._tokens.failure_message = message
                raise JamfSignInError(message, network=exc if isinstance(exc, httpx.RequestError) else None) from None
            lifetime = _token_lifetime(body)
            self._tokens.expires_at = None if lifetime is None else clock() + lifetime
            self._tokens.token = token
            self._tokens.failed_until = 0.0
            self._tokens.failure_message = None
            return token

    async def _send_once_more_if_dropped(self, send: Callable[[], Awaitable[httpx.Response]], *, path: str) -> httpx.Response:
        """Send, and if the connection turns out to have been closed under us, send once
        more on a new one. A pooled connection Jamf closed while it sat idle surfaces as
        a protocol or read error on the next request (#412); the pool's keep-alive
        expiry is set below Jamf's own, so this is the rare race, and one retry is its
        whole cost. A second failure is a real one and propagates."""
        try:
            self.request_count += 1
            return await send()
        except _DROPPED_CONNECTION:
            logger.info("jamf closed a kept-alive connection; sending again on a new one", extra={"path": path})
            self.request_count += 1
            return await send()

    async def _get(self, client: httpx.AsyncClient, path: str, *, comment: str, params: dict | None = None) -> httpx.Response:
        """Authenticated GET with one retry on 401 and a bounded retry on transients.

        Two failure modes, two answers. An API client token is short-lived — see
        _token_lifetime for what one real tenant actually returns — and a sweep of a
        large tenant outlives several: _authenticate replaces one before it expires,
        and the 401 retry stays as the backstop for the token that dies early anyway,
        revoked or its API client disabled mid-sweep. The first 401 drops that token,
        re-authenticates, and retries once — a second 401 is a real failure and
        propagates. 429/502/503/504 are transient by definition:
        before this, one 502 anywhere in a 400-request sweep aborted the whole run,
        and with pages in flight the exposure only grows. Those are retried up to
        _MAX_TRANSIENT_RETRIES times with Retry-After honored, every wait counted on
        `self.throttle` for the run row.
        """
        reauthenticated = False
        transient_retries = 0
        while True:
            token = await self._authenticate(client)
            response = await self._send_once_more_if_dropped(
                lambda token=token: client.get(
                    f"{self._base_url}{path}",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/json",
                        "User-Agent": self._user_agent(comment),
                    },
                    params=params,
                ),
                path=path,
            )
            if response.status_code == 401 and not reauthenticated:
                self._forget(token)
                reauthenticated = True
                continue
            if response.status_code in _TRANSIENT_STATUSES and transient_retries < _MAX_TRANSIENT_RETRIES:
                delay = _retry_delay(
                    response, transient_retries, cap=None if self.deadline is not None else _RETRY_AFTER_CAP_SECONDS
                )
                if response.status_code == 429:
                    self.throttle.throttled_429 += 1
                else:
                    self.throttle.retried_5xx += 1
                if self.deadline is not None and delay >= self.deadline - asyncio.get_running_loop().time():
                    logger.info(
                        "Jamf retry delay exceeds the webhook retry window; returning the upstream response",
                        extra={"status": response.status_code, "path": path},
                    )
                    return response
                self.throttle.backoff_ms_total += int(delay * 1000)
                logger.info(
                    "transient response from jamf; backing off and retrying",
                    extra={"status": response.status_code, "path": path, "delay_seconds": round(delay, 2)},
                )
                await self._sleep(delay)
                transient_retries += 1
                continue
            return response

    async def test_connection(self) -> dict:
        """Attempt the OAuth client-credentials exchange. Raises on failure (the caller
        inspects the response body/status for diagnostics). Returns only the known,
        non-secret fields of the token response — never the token itself, and never a
        key this client did not expect.

        An allowlist rather than `access_token` alone (#131): base_url is caller-chosen,
        so a 200 from anything that speaks JSON used to have its whole body handed back
        as the success detail. `expires_in` and `token_type` are what a human reads to
        confirm the exchange worked; `scope` is the one Jamf sometimes adds. A body that
        is not a JSON object is not a token response at all, and saying so is the
        caller's cue that the URL is wrong."""
        async with httpx.AsyncClient(timeout=10, event_hooks=connection_checks("Jamf Pro")) as client:
            response = await client.post(
                f"{self._base_url}/api/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
                headers={"User-Agent": self._user_agent("auth")},
            )
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict):
                raise ValueError("the token endpoint did not return a JSON object")
            return {key: body[key] for key in _TOKEN_RESPONSE_ECHOED if key in body}

    # --- the aperture ----------------------------------------------------------------

    async def fetch_version(self, client: httpx.AsyncClient) -> str | None:
        """Jamf Pro's own version. Part of the aperture because an upgrade can change
        what inventory contains without any device changing. Unavailable is None, not
        an error — the sweep must not depend on a read privilege the client may lack."""
        try:
            response = await self._get(client, "/api/v1/jamf-pro-version", comment="aperture")
            response.raise_for_status()
            version = json_object(response, "version").get("version")
            return str(version) if version else None
        except JamfSignInError:
            raise
        except httpx.HTTPError:
            logger.warning("jamf version unavailable for aperture", exc_info=True)
            return None

    async def fetch_inventory_collection_settings(self, client: httpx.AsyncClient) -> dict | None:
        """Jamf's inventory-collection preferences: which paths it scans for
        applications, whether it reads accounts, printers… The part of the aperture
        that decides what an app list even means. v2 of the endpoint no longer reports
        font/plugin paths (v1 did); the aperture records their absence as absence, so
        the switch reads as one honest aperture transition per tenant. Needs "Read
        Computer Inventory Collection Settings" (app.mdm.jamf.privileges); without it
        this is None and the aperture records that absence."""
        try:
            response = await self._get(client, "/api/v2/computer-inventory-collection-settings", comment="aperture")
            if response.status_code in (401, 403, 404):
                logger.info(
                    "inventory collection settings not readable; aperture records absence",
                    extra={"status": response.status_code},
                )
                return None
            response.raise_for_status()
            return json_object(response, "inventory collection settings")
        except JamfSignInError:
            raise
        except httpx.HTTPError:
            logger.warning("inventory collection settings unavailable for aperture", exc_info=True)
            return None

    # --- concurrency -----------------------------------------------------------------

    async def _wave(self, coroutines: Sequence[Coroutine[Any, Any, _T]]) -> list[_T]:
        """One wave of requests in flight together, results in argument order.

        Waves rather than a semaphore over everything: the consumer processes each
        device against the database, and a semaphore only bounds fetches in flight —
        completed pages would pile up behind a slow consumer without limit. A wave is
        fetched, drained, and only then is the next begun, so memory is bounded at one
        wave of pages. A failure cancels the wave's siblings and propagates — _get has
        already retried transients by the time it raises, so a wave failure is real.
        """
        try:
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(coroutine) for coroutine in coroutines]
        except BaseExceptionGroup as eg:
            # Several new connections in the same wave can meet the same address refusal.
            if all(isinstance(exc, MdmAddressRefused) for exc in eg.exceptions):
                raise eg.exceptions[0] from eg
            # The single real cause reads better on the run row than the group wrapper.
            if len(eg.exceptions) == 1 and isinstance(eg.exceptions[0], Exception):
                raise eg.exceptions[0] from eg
            raise
        return [task.result() for task in tasks]

    # --- computers -------------------------------------------------------------------

    async def iter_computers(
        self,
        client: httpx.AsyncClient,
        sections: Sequence[str] = V0_SECTIONS,
        *,
        rsql_filter: str | None = None,
        page_size: int = DEFAULT_SWEEP_PAGE_SIZE,
        inventory_version: int = 4,
    ) -> AsyncIterator[dict]:
        """Page through computers-inventory with pages in flight, yielding raw records
        one at a time so a 40,000-device tenant is never held in memory at once.

        Page 0 is fetched alone: its totalCount sizes the fan-out. The known pages are
        then fetched _CONCURRENCY at a time in waves, and totalCount is treated as a
        floor, not gospel — after the fanned-out pages land, fetching continues
        serially until a short page, so a device enrolling mid-sweep is still picked
        up (`sort=id:asc` pins new enrollments to the tail). Records within a run are
        order-independent (the ledger keys by device), so yielding wave by wave is
        sound.

        `sections` are contract names (app.mdm.jamf.contract.SECTIONS); they are
        translated to Jamf's section parameter here. `rsql_filter` is Jamf's own RSQL
        (`general.remoteManagement.managed==true`), the hook #27's ingest profiles push
        their selector through. `page_size` is the connection's sweep_page_size — or a
        collection's override — resolved by the caller.
        """
        params: dict[str, Any] = {
            "section": jamf_section_param(sections),
            "page-size": page_size,
            "sort": "id:asc",
        }
        if rsql_filter:
            params["filter"] = rsql_filter

        path = "/api/v3/computers-inventory" if inventory_version == 3 else "/api/v4/computers-inventory"

        async def fetch_page(page: int) -> dict:
            response = await self._get(client, path, comment="inventory", params={**params, "page": page})
            response.raise_for_status()
            body = response.json()
            return body if isinstance(body, dict) else {}

        def page_results(body: dict) -> list[dict]:
            results = body.get("results", [])
            return results if isinstance(results, list) else []

        body = await fetch_page(0)
        first = page_results(body)
        for computer in first:
            yield computer
        if len(first) < page_size:
            return

        total = body.get("totalCount")
        known_pages = -(-total // page_size) if isinstance(total, int) and total > 0 else 1

        page = 1
        short_page_seen = False
        while page < known_pages:
            wave = range(page, min(page + self.adaptive.width, known_pages))
            throttled_before = self.throttle.throttled_429
            for wave_body in await self._wave([fetch_page(number) for number in wave]):
                results = page_results(wave_body)
                for computer in results:
                    yield computer
                if len(results) < page_size:
                    # The fleet shrank between page 0 and this wave; the serial tail
                    # below would only re-find the shrink.
                    short_page_seen = True
            self.adaptive.after_wave(self.throttle.throttled_429 > throttled_before)
            page = wave.stop

        if short_page_seen:
            return
        while True:
            results = page_results(await fetch_page(page))
            for computer in results:
                yield computer
            if len(results) < page_size:
                return
            page += 1

    async def fetch_computer_detail(self, client: httpx.AsyncClient, jamf_id: str) -> dict:
        """Every section of one computer. The webhook path's fetch: one device already
        known to have changed, so the full record is cheap and maximally useful."""
        identifier = computer_id(jamf_id)
        if identifier is None:
            raise ValueError("Jamf computer id must be an ASCII decimal identifier of at most 20 digits")
        response = await self._get(client, f"/api/v4/computers-inventory-detail/{identifier}", comment="detail")
        response.raise_for_status()
        body = json_object(response, "computer inventory")
        general = body.get("general")
        returned_id = body.get("id")
        if returned_id is None and isinstance(general, dict):
            returned_id = general.get("id")
        if computer_id(returned_id) != identifier or not isinstance(general, dict):
            raise JamfResponseError(
                "Jamf Pro returned invalid inventory for the requested computer. "
                "Check the connection's base URL and run Test connection."
            )

        def invalid_shape(field: str) -> None:
            raise JamfResponseError(
                f"Jamf Pro returned invalid computer inventory: {field} has an unexpected shape. "
                "Check the connection's base URL and run Test connection."
            )

        def object_list(value: object, field: str) -> None:
            if value is not None and (not isinstance(value, list) or any(not isinstance(item, dict) for item in value)):
                invalid_shape(field)

        for spec in SECTIONS.values():
            value = body.get(spec.response_key)
            if spec.entry_kind:
                object_list(value, spec.response_key)
            elif value is not None and not isinstance(value, dict):
                invalid_shape(spec.response_key)
        # EAs may be carried by any top-level object as well as their own section.
        for value in body.values():
            if isinstance(value, dict):
                object_list(value.get("extensionAttributes"), "extensionAttributes")
        if general.get("reportDate") is not None and not isinstance(general["reportDate"], str):
            invalid_shape("general.reportDate")
        if general.get("remoteManagement") is not None and not isinstance(general["remoteManagement"], dict):
            invalid_shape("general.remoteManagement")
        return body

    # --- smart groups ----------------------------------------------------------------

    async def fetch_computer_extension_attributes(
        self, client: httpx.AsyncClient, *, page_size: int = _PAGE_SIZE
    ) -> tuple[list[dict], bool] | None:
        """Readable EA observations and whether their IDs form a complete census for departures.

        The v1 list carries the whole definition, so this is a paged read and nothing per
        item — tens of rows, a catalog read that rides beside the smart-group census
        (#178). Needs "Read Computer Extension Attributes"; a tenant without the
        privilege (or an older Jamf Pro without the endpoint) yields **None** and a log
        line rather than failing the sweep it rides along with.

        None, never an empty list, for "not allowed to look": a census that is absent
        from is how a departure is detected (#181), and an empty list is exactly what must
        not stand in for a refusal — it would read as "every definition departed at once".
        """
        definitions: list[dict] = []
        first_by_id: dict[str, dict] = {}
        ambiguous: set[str] = set()
        total = None
        page = 0
        while True:
            response = await self._get(
                client,
                "/api/v1/computer-extension-attributes",
                comment="extension attribute definitions",
                params={"page": page, "page-size": page_size, "sort": "id:asc"},
            )
            if response.status_code in (401, 403, 404):
                logger.info(
                    "computer extension attributes not readable; definitions not observed",
                    extra={"status": response.status_code},
                )
                return None
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError:
                return None
            if not isinstance(payload, dict):
                return None
            count, rows = payload.get("totalCount"), payload.get("results")
            if type(count) is not int or count < 0 or (total is not None and count != total):
                return None
            total = count
            if not isinstance(rows, list) or len(rows) != min(page_size, total - len(definitions)):
                return None
            for row in rows:
                value = row.get("id") if isinstance(row, dict) else None
                if type(value) not in (int, str):
                    return None
                key = str(value)
                if not key.strip() or len(key) > 255 or "\x00" in key or re.search(r"[\ud800-\udfff]", key):
                    return None
                definition = {**row, "id": key}
                if first_by_id.setdefault(key, definition) != definition:
                    ambiguous.add(key)
                definitions.append(definition)
            if len(definitions) == total:
                break
            page += 1
        complete = len(first_by_id) == total
        if not complete:
            logger.warning("Duplicate EA definition IDs; check the Jamf list. Definition departures skipped.")
        return [row for row in definitions if row["id"] not in ambiguous], complete

    async def fetch_static_groups(
        self,
        client: httpx.AsyncClient,
        *,
        page_size: int = _PAGE_SIZE,
        between_waves: Callable[[], Awaitable[None]] | None = None,
    ) -> list[dict] | None:
        """Static definitions are complete on the paged list. Membership comes from inventory."""
        return await self._group_list(client, "/api/v3/computer-groups/static-groups", page_size, between_waves)

    async def fetch_smart_groups(
        self,
        client: httpx.AsyncClient,
        *,
        page_size: int = _PAGE_SIZE,
        between_waves: Callable[[], Awaitable[None]] | None = None,
    ) -> list[dict] | None:
        """Every smart computer group with its criteria.

        The v3 list endpoint returns ids and names; criteria come from the per-group
        detail, so this is one request per group — tens to hundreds per tenant, a
        catalog read rather than a sweep, fetched _CONCURRENCY at a time because
        hundreds of serial round-trips was the slowest part of a group-heavy tenant's
        refresh. Needs "Read Smart Computer Groups"; a tenant without the privilege
        (or an older Jamf Pro without the v3 endpoint) yields None and a log
        line rather than failing the device sweep it rides along with.

        `between_waves` is awaited after each list page and each wave of detail reads. The
        caller passes its run's heartbeat: past a thousand groups, or under throttling, this
        read alone can outlast the stale window, and nothing here may touch the database.
        """
        groups = await self._group_list(client, "/api/v3/computer-groups/smart-groups", page_size, between_waves)
        return None if groups is None else await self._smart_group_details(client, groups, between_waves)

    async def _group_list(
        self, client: httpx.AsyncClient, path: str, page_size: int, between_waves: Callable[[], Awaitable[None]] | None
    ) -> list[dict] | None:
        """Only a complete list can be compared with the previous census for departures."""
        kind = "static" if path.endswith("/static-groups") else "smart"
        self.denied_group_reads.discard(kind)
        groups: dict[str, dict] = {}
        total = None
        page = 0
        while True:
            response = await self._get(
                client,
                path,
                comment="groups",
                params={"page": page, "page-size": page_size, "sort": "id:asc"},
            )
            if response.status_code == 403:
                self.denied_group_reads.add(kind)
            if response.status_code in (401, 403, 404):
                return None
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError:
                return None
            if not isinstance(payload, dict):
                return None
            count, rows = payload.get("totalCount"), payload.get("results")
            if type(count) is not int or count < 0 or (total is not None and count != total):
                return None
            total = count
            if not isinstance(rows, list) or len(rows) != min(page_size, total - len(groups)):
                return None
            for row in rows:
                if not isinstance(row, dict):
                    return None
                group_id = computer_id(row.get("id"))
                if group_id is None:
                    logger.warning("Jamf Pro returned an invalid group id at %s; check the group list in Jamf Pro.", path)
                    return None
                if group_id in groups or not isinstance(row.get("name"), str) or not row["name"].strip():
                    return None
                if not isinstance(row.get("siteId"), str | None):
                    return None
                groups[group_id] = {**row, "id": group_id}
            if between_waves is not None:
                await between_waves()
            if len(groups) == total:
                return list(groups.values())
            page += 1

    async def _smart_group_details(
        self, client: httpx.AsyncClient, groups: list[dict], between_waves: Callable[[], Awaitable[None]] | None
    ) -> list[dict] | None:
        incomplete = False

        async def fetch_detail(group: dict) -> dict | None:
            nonlocal incomplete
            group_id = group["id"]
            response = await self._get(client, f"/api/v3/computer-groups/smart-groups/{group_id}", comment="groups")
            if response.status_code == 403:
                self.denied_group_reads.add("smart")
            if response.status_code in (401, 403):
                incomplete = True
                return None
            if response.status_code == 404:
                return None  # deleted between the list and the read
            response.raise_for_status()
            try:
                detail = response.json()
            except ValueError:
                detail = None
            if (
                not isinstance(detail, dict)
                or computer_id(detail.get("id", group_id)) != group_id
                or not isinstance(detail.get("name"), str)
                or not detail["name"].strip()
                or not isinstance(detail.get("siteId"), str | None)
                or not isinstance(detail.get("criteria"), list)
                or not all(isinstance(criterion, dict) for criterion in detail["criteria"])
            ):
                incomplete = True
                return None
            return {**group, **detail, "id": group_id}

        detailed: list[dict] = []
        start = 0
        while start < len(groups):
            wave = groups[start : start + self.adaptive.width]
            throttled_before = self.throttle.throttled_429
            details = await self._wave([fetch_detail(group) for group in wave])
            if incomplete:
                return None
            detailed.extend(detail for detail in details if detail is not None)
            self.adaptive.after_wave(self.throttle.throttled_429 > throttled_before)
            start += len(wave)
            if between_waves is not None:
                await between_waves()
        return detailed

    # --- departments and buildings ----------------------------------------------------

    async def fetch_departments(self, client: httpx.AsyncClient, *, page_size: int = _PAGE_SIZE) -> list[dict] | None:
        """Every department, as `{"id", "name"}`, or None when this API client may not read
        them. Needs "Read Departments"."""
        return await self._fetch_named_objects(client, "/api/v1/departments", "departments", page_size)

    async def fetch_buildings(self, client: httpx.AsyncClient, *, page_size: int = _PAGE_SIZE) -> list[dict] | None:
        """Every building, as `{"id", "name"}`, or None when this API client may not read
        them. Needs "Read Buildings"."""
        return await self._fetch_named_objects(client, "/api/v1/buildings", "buildings", page_size)

    async def _fetch_named_objects(self, client: httpx.AsyncClient, path: str, kind: str, page_size: int) -> list[dict] | None:
        """One of Jamf's small id-and-name catalogs, paged.

        Departments and buildings are the two objects a computer record names by id and
        never by name, so without these reads a device's `departmentId` is an integer
        nobody can act on. Tens of rows per tenant, two requests per sweep — a catalog
        read, not a sweep, which is why it is fetched whole rather than per device.

        Two failures, answered differently, and neither costs a sweep the inventory it came
        for — names are display:

        * **The API client may not read the catalog** (401, 403 or 404 after `_get`'s one
          re-authentication): None. The names already cached for this connection are then
          cleared rather than left standing, because a name the client can no longer read is
          a name nobody can vouch for, and it would travel on every page and filter that
          shows one (Kyle, 2026-09-16, #450). The ids stay, and a warning names the privilege
          to grant.
        * **The read failed** — a 5xx past the retry budget, a timeout, a body that is not
          JSON: an empty list, which changes nothing cached. One bad hour must not strip
          every department name from the fleet until the next good read.
        """
        objects: list[dict] = []
        page = 0
        try:
            while True:
                response = await self._get(
                    client, path, comment="catalog", params={"page": page, "page-size": page_size, "sort": "id:asc"}
                )
                if response.status_code in (401, 403, 404):
                    logger.warning(
                        "jamf catalog not readable by this API client; its cached names are cleared until it is — "
                        "grant the Jamf Pro API role the Read %s privilege",
                        kind.capitalize(),
                        extra={"status": response.status_code, "catalog": kind},
                    )
                    return None
                response.raise_for_status()
                results = response.json().get("results", [])
                if not isinstance(results, list):
                    return objects
                objects.extend(
                    {"id": str(item["id"]), "name": item.get("name") or ""}
                    for item in results
                    if isinstance(item, dict) and item.get("id") is not None
                )
                if len(results) < page_size:
                    return objects
                page += 1
        except (httpx.HTTPError, ValueError):
            # ValueError covers a 200 carrying something that is not JSON (#82).
            logger.warning(
                "jamf catalog read failed; ids will not resolve to names",
                extra={"catalog": kind},
                exc_info=True,
            )
            return []


# The width of every current-state column `normalize_computer` fills with a string Jamf reports
# (`app.models.schema`: `devices`, `installed_apps`, `device_extension_attributes`). A value longer
# than its column is cut to fit and marked (`contract.fit`) instead of being refused at the flush,
# which rolled the whole Mac back on every sweep and kept everything installed afterwards off the
# record. Ids are deliberately absent: an id cut to fit names some other object, so one that does
# not fit still fails its Mac, and the run log says which value it was. Pinned to the schema in
# tests/test_fleet_strings.py.
COLUMN_WIDTHS: dict[str, int] = {
    "serial_number": 64,
    "hostname": 255,
    "os_version": 64,
    "os_build": 32,
    "model_identifier": 64,
    "cpu_arch": 32,
    "site": 255,
    "app_name": 255,
    "app_bundle_id": 255,
    "app_version": 64,
    "extension_attribute_name": 255,
}


def normalize_computer(
    computer: dict,
    sections: Sequence[str] = V0_SECTIONS,
    *,
    quarantined_extension_attributes: Iterable[str] = (),
) -> NormalizedDevice:
    """The `devices` / `installed_apps` shape the UI reads, from a raw inventory object.

    This is the *current-state* view and is deliberately looser than the observation
    contract: it keeps telemetry the UI shows (last contact, last inventory) that the
    contract excludes from hashing.

    `sections` are what the run asked Jamf for — the same read aperture the ledger
    records. Applications outside that aperture come back as None, never [], so a
    scoped read can't be mistaken for a device with no apps (#93); extension
    attributes get the same sentinel, and a section outside the aperture is not
    consumed at all, so its scalars normalize to their defaults and the returned
    `sections` tells process_sync not to write them (#98). Keyed off the request first:
    a detail fetch carrying sections we did not ask for is still not an observation of
    them. Then off the answer (#1265): a list section we asked for that Jamf answered
    without a list (null, or no key) was not read either, by the observation contract's
    own test (`unanswered_sections`), so applications come back None and `sections`
    leaves it out, as the ledger does. This used to say that Jamf omitting a key we
    asked for *is* an empty read (#93, #98), which removed every app on record; `[]`
    is still that read. Extension attributes follow the same rule over all their lists
    (#1320): with any one of them unanswered they come back None, where the lists that
    did arrive used to be taken for all of them and every other row was deleted.

    Extension attributes come through `hoist_extension_attributes`, the one merge the
    observation contract also uses (#197). Jamf spreads them over six arrays — the
    top-level one and one inside each display section — and this view used to read only
    the first, so every EA an admin displayed on a section tab was invisible to the
    product and the wire while the ledger recorded it changing. Each item keeps the
    section it was found under as `source`; the quarantine is applied in the same place,
    so a quarantined definition is absent from every path rather than only the ledger.

    Every string bound for a column is fitted to it here, where it enters (`COLUMN_WIDTHS`), and
    every string at all loses what no column holds (`contract.storable`). A value that fits and
    holds neither is passed through exactly as Jamf sent it, so nothing that recorded before moves.
    An application whose version Jamf reports as null records with an empty one, as one with no
    `version` key always has.
    """
    requested = set(sections)
    hoist = hoist_extension_attributes(computer, sections=requested, quarantined=quarantined_extension_attributes)
    _report_unadmitted(hoist.unadmitted, computer_id=computer.get("id"))
    # Judged on the record as Jamf answered it: the copy below has lost its extension attribute lists.
    read = requested.difference(unanswered_sections(computer, requested))
    # Every section read below comes from the copy the hoist stripped, so no section
    # object still carries an `extensionAttributes` array beside the real list.
    computer = hoist.computer
    general = computer.get("general", computer) if "general" in requested else {}
    hardware = computer.get("hardware", {}) if "hardware" in requested else {}
    operating_system = computer.get("operatingSystem", {}) if "operating_system" in requested else {}
    user_and_location = computer.get("userAndLocation", {}) if "user_and_location" in requested else {}
    applications = computer["applications"] if "applications" in read else None
    extension_attributes = (
        [_extension_attribute(hoisted) for hoisted in hoist.items if _definition_id(hoisted.item) is not None]
        if "extension_attributes" in read
        else None
    )

    remote_management = general.get("remoteManagement", {})
    site = general.get("site", {})

    return NormalizedDevice(
        mdm_provider=MdmProvider.jamf,
        external_id=str(computer.get("id") or general.get("id")),
        platform=COMPUTER_PLATFORM,
        # Verified against a live tenant: the serial is under HARDWARE, not GENERAL,
        # and the OS version is under OPERATING_SYSTEM, not HARDWARE. The webhook
        # fallbacks stay because a HEC payload is shaped differently from an
        # inventory record.
        serial_number=_fitted(
            hardware.get("serialNumber") or general.get("serialNumber") or computer.get("serialNumber"),
            COLUMN_WIDTHS["serial_number"],
            absent="",
        ),
        hostname=_fitted(general.get("name") or computer.get("name"), COLUMN_WIDTHS["hostname"], absent=""),
        managed=remote_management.get("managed"),
        supervised=general.get("supervised"),
        os_version=_fitted(operating_system.get("version") or hardware.get("osVersion"), COLUMN_WIDTHS["os_version"]),
        # The three the v1 content keys hash and nothing else read (#481). No new section
        # and no new request: `build` is already in the OPERATING_SYSTEM allow-list and
        # the other two in HARDWARE's (app.mdm.jamf.contract), so these come out of the
        # dicts above. No `or` fallbacks — unlike the serial and the OS version, there is
        # no second spelling of any of them to fall back to, and a guess would be hashed.
        os_build=_fitted(operating_system.get("build"), COLUMN_WIDTHS["os_build"]),
        model_identifier=_fitted(hardware.get("modelIdentifier"), COLUMN_WIDTHS["model_identifier"]),
        cpu_arch=_fitted(hardware.get("processorArchitecture"), COLUMN_WIDTHS["cpu_arch"]),
        site=_fitted(site.get("name"), COLUMN_WIDTHS["site"]),
        # Ids, not names. Jamf's inventory API carries `departmentId` and `buildingId`
        # and nothing else — verified against the 11.31 record in
        # tests/fixtures/jamf/computer_inventory_detail_real.json, whose userAndLocation
        # has no `department` or `building` key at all. Those are the classic API's
        # names, which this endpoint has never returned, so unlike lastContactTime
        # below there is no older spelling to fall back to: reading them was simply
        # wrong, and both columns held NULL on every device until it was fixed.
        # app.mdm.org_units resolves the ids to names for display and filtering.
        building_id=_org_unit_id(user_and_location.get("buildingId")),
        department_id=_org_unit_id(user_and_location.get("departmentId")),
        # Jamf Pro 11.31 renamed the field: `lastContact` (MDM) and `lastCheckIn`
        # (binary) replace the documented `lastContactTime`. All three are read so an
        # older server and a current one both populate the column.
        last_check_in=_parse_datetime(general.get("lastContactTime") or general.get("lastContact") or general.get("lastCheckIn")),
        last_inventory_at=_parse_datetime(general.get("reportDate")),
        apps=None
        if applications is None
        else [
            NormalizedApp(
                name=_fitted(app.get("name"), COLUMN_WIDTHS["app_name"], absent=""),
                bundle_id=_fitted(app.get("bundleId") or app.get("name"), COLUMN_WIDTHS["app_bundle_id"], absent=""),
                version=_fitted(app.get("version"), COLUMN_WIDTHS["app_version"], absent=""),
                # Pinned, though Jamf Pro 11.31 and Addigy report both strings: filling
                # it would move `key_full` and `version_hash` for the whole fleet, and
                # the corpus is joined on the short version alone (#383). The long
                # string travels beside it, for the second question.
                short_version=None,
                bundle_version=_long_version(app),
            )
            for app in applications
        ],
        extension_attributes=extension_attributes,
        sections=frozenset(read),
    )


def _org_unit_id(value: object) -> str | None:
    """A department or building id as a string, and absence as None.

    Jamf sends these as quoted strings, but the column is a string either way, and
    absence is absence (docs/jamf-observations.md §2.2 rule 3): "" is not a department.
    """
    if value is None or value == "":
        return None
    return str(value)


def _extension_attribute(hoisted: HoistedExtensionAttribute) -> NormalizedExtensionAttribute:
    """Jamf's EA object, typed, plus where it was found. Verbatim in spirit: nothing is
    renamed or dropped, values and options are the whole lists, and absence stays
    absence — a `description` Jamf sent as null is null, one it sent as "" is ""."""
    item = hoisted.item
    return NormalizedExtensionAttribute(
        definition_id=str(item["definitionId"]),
        name=_text(item.get("name"), COLUMN_WIDTHS["extension_attribute_name"]),
        description=_text(item.get("description")),
        enabled=_flag(item.get("enabled")),
        multi_value=_flag(item.get("multiValue")),
        values=_strings(item.get("values")),
        data_type=_text(item.get("dataType")),
        options=_strings(item.get("options")),
        input_type=_text(item.get("inputType")),
        source=hoisted.source,
    )


def _definition_id(item: Mapping[str, object]) -> str | None:
    """The EA's identity, or None for an item that has none — which is not an EA."""
    value = item.get("definitionId")
    if value is None or str(value) == "":
        return None
    return str(value)


def _fitted(value: Any, width: int, *, absent: str | None = None) -> Any:
    """A string Jamf reports, fitted to its column (`contract.fit`), and absence as `absent`. Anything
    that is not a string passes through for the model to accept or refuse, as it always has."""
    if value is None:
        return absent
    return fit(value, width) if isinstance(value, str) else value


def _long_version(app: Mapping[str, Any]) -> str | None:
    """The app's `cfBundleVersion`, where the record gives both of its strings and `version` is the short one.

    Otherwise None, and the build is asked about by `version` alone. With no short string reported, nothing says
    which of the two `version` is. Where they differ, pairing `version` with the long string would describe a build
    the record does not. One too long for its column is None as well: cut to fit, it names another build."""
    version, short, long = (app.get(key) for key in ("version", "cfBundleShortVersionString", "cfBundleVersion"))
    if not (isinstance(version, str) and isinstance(short, str) and isinstance(long, str)):
        return None
    if not long.strip() or version.strip() != short.strip():
        return None
    return long if fit(long, COLUMN_WIDTHS["app_version"]) == long else None


def _text(value: object, width: int | None = None) -> str | None:
    if value is None:
        return None
    return storable(str(value)) if width is None else fit(str(value), width)


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [storable(str(item)) for item in value if item is not None]


# Sources of extension attributes the aperture did not admit, already reported. Once per
# process per source: the case this catches — a display section the contract has no
# name for — repeats on every device of every sweep, and forty thousand copies of one
# warning say less than one.
_UNADMITTED_EA_SOURCES_REPORTED: set[str] = set()


def _report_unadmitted(sources: Sequence[str], *, computer_id: object) -> None:
    new = [source for source in sources if source not in _UNADMITTED_EA_SOURCES_REPORTED]
    if not new:
        return
    _UNADMITTED_EA_SOURCES_REPORTED.update(new)
    logger.warning(
        "extension attributes found under keys outside the read aperture were not merged; a "
        "section the contract knows is admitted by requesting it (a collection that asks for "
        "extension attributes reads its five carriers automatically), one it does not know needs "
        "adding to app.mdm.jamf.contract.SECTIONS and EXTENSION_ATTRIBUTE_CARRIERS",
        extra={"sources": new, "computer_id": computer_id},
    )


def _parse_datetime(value: str | None) -> datetime | None:
    return parse_jamf_datetime(value)
