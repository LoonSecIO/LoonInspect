"""Snapshot assembly for community data sharing (docs/data-sharing.md).

Builds the exact request body the v1 exchange sends — which is also what the
Settings page's "show exactly what would be sent now" button renders. One code
path for both is the point: the preview cannot drift from the wire.

The exchange job itself (scheduling, transport, the share log) landed as
INSPECT-0048 and lives in the second half of this file — main.py's
sharing_exchange_tick drives it. Since INSPECT-0408 an administrator's **Send now**
drives it too, through the same `run_exchange`, so the module has three callers: the
preview endpoint, the scheduler, and the button.

The conversation carries a second half now (#248): the response may point at the
published vulnerability corpus, and `run_exchange` hands that pointer to
`app.core.vuln_library`, which downloads and verifies an epoch only when its signature
has moved. That is where the reciprocity in the paragraph above stops being a claim —
the feed and the sharing are literally one request.

A third rides beside it (#614): the response may also point at LoonSec's patch-policy
reference document under `patch_policy`, keyed by algorithm, and `run_exchange` hands that to
`app.core.patch_policy_feed` after the corpus, on the same terms — downloaded only when its
signature moves, checked whole, and held for the organizations whose tier earns it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatch
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.service import rejudge_every_tenant
from app.core import participation, patch_policy_feed
from app.core.config import settings as app_settings
from app.core.content_keys import hw_key, os_key
from app.core.feature_flags import APP_PROMOTION_FLAG
from app.core.outbound_errors import http_failure, transport_failure
from app.core.tenancy import get_tenant_id
from app.core.user_agent import build_user_agent
from app.core.version import get_app_version
from app.core.vuln import install_tenant_tier
from app.core.vuln_library import CorpusPointer, corpus_pointer, load_epoch_if_new
from app.models.schema import AppPromotion, DataSharingSettings, Device, FeatureFlag, InstalledApp, ShareLog

CONTRACT_VERSION = "v1"

# The population every snapshot row came from (#231) is read off `devices.platform` per
# row since #233 — the constant that stood in while the column did not exist was deleted
# rather than edited, as its own comment said it would be. Both row kinds group by the
# column, so one submission states a platform per row and can never state it two ways.
#
# Spelling is the content-key OS domain's, not the sourcetype segment's (Kyle, 2026-09-02):
# `macos` in the column, `mac` in `app.core.wire_vocabulary`. Both are frozen, they are
# different namespaces, and neither was renamed to match the other.


async def get_or_create_settings(db: AsyncSession, *, refresh: bool = False) -> DataSharingSettings:
    """The tenant's consent row, created with the defaults on first access.

    Lazy creation mirrors FeatureFlag: an absent row and the defaults are the same
    state, and materializing it on first touch gives the submission UUID a single
    stable birth rather than a special case in every reader.

    Which is exactly why the default has to be `off` (see the column's comment): this
    runs from `exchange_due` on the scheduler tick, so on any install nobody has
    answered for, the first thing that touches consent is the machinery that acts on
    it. A permissive default here is consent manufactured by the reader.
    """
    query = select(DataSharingSettings).execution_options(populate_existing=refresh)
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None:
        row = DataSharingSettings()
        db.add(row)
        await db.commit()
        await db.refresh(row)
    remember_tier(row)
    return row


def remember_tier(row: DataSharingSettings) -> None:
    """Tell the corpus gate what this tenant's consent row now says (#248, §8).

    Called wherever the row is read and again wherever it is written, so a tier changed in
    this process takes effect on the next page rather than at the next exchange. The gate
    itself is `app.core.vuln.loaded_corpus`, and it is fail-closed: forgetting this call
    costs a tenant its summary until the next read, never the other way round.
    """
    tenant_id = get_tenant_id()
    if tenant_id is not None:
        install_tenant_tier(tenant_id, row.tier)


async def record_setup_choice(db: AsyncSession, *, share: bool) -> None:
    """Write the first-run wizard's answer, including when the answer is yes.

    A "yes" used to be recorded by writing nothing at all — the box was pre-checked,
    the default was "reveal", so a checked box and an unanswered install were the same
    row. That is the whole finding: it made the two indistinguishable in the one place
    that decides whether bytes leave. Now both answers are written, and `updated_at` is
    stamped either way, so the row says *someone answered* and not merely *what it
    says today*.

    Called by the setup endpoint after the account commit rather than folded into it:
    `get_or_create_settings` commits, and hoisting that above `create_session` would
    land the first administrator without the session that signs them in if anything
    below it failed.
    """
    row = await get_or_create_settings(db)
    row.tier = "reveal" if share else "off"
    row.updated_at = datetime.now(UTC)
    await db.commit()
    remember_tier(row)


def _excluded(bundle_id: str, globs: list[str]) -> bool:
    return any(fnmatch(bundle_id, pattern) for pattern in globs)


async def build_exchange_request(db: AsyncSession, settings_row: DataSharingSettings) -> dict:
    """The v1 exchange request body, aggregated in SQL: distinct tuples with counts,
    never per-device rows. `reveals` is always empty, and while automatic reveals are
    paused (docs/vulnerability-service-v2.md §8, #624) the exchange sends it that way
    too, so the preview is the literal next body there as well.

    Every snapshot row names its platform (#231). The cloud corpus tables are partitioned
    by platform (Kyle, R4), so the content key alone cannot route a row to a table — and a
    sha256 is not a routing token even when the platform was hashed into it. Per row rather
    than once per submission because one container will read computers *and* mobile from a
    single connection (docs/mobile-devices.md §2), at which point an envelope field would
    have to be deprecated rather than extended.

    Stating it is additive and costs one key. Not stating it means the cloud holds older
    rows with no platform and newer rows with one, and nothing but the container release
    history to date the boundary — the same argument #230 made at `posture_snapshot`, here
    with someone else's data and no way to backfill summed counts."""
    globs = list(settings_row.exclude_globs or [])

    app_rows = (
        await db.execute(
            select(
                InstalledApp.key_title,
                InstalledApp.key_full,
                Device.platform,
                func.max(InstalledApp.bundle_id).label("bundle_id"),
                # Aggregated rather than grouped by (#245). Every row in a `key_full` group
                # holds the same `key_bundle` — the tuple one hashes contains the tuple the
                # other does — so `max` cannot pick between disagreeing values; what it does
                # do is ignore NULLs, which keeps a fleet mid-upgrade on ONE row. Grouping by
                # the column instead would split each app into a stamped group and an
                # un-stamped one and halve both counts, which is a prevalence lie told to the
                # corpus for as long as the restamp takes.
                func.max(InstalledApp.key_bundle).label("key_bundle"),
                func.count(distinct(InstalledApp.device_id)).label("count"),
            )
            .join(Device, Device.id == InstalledApp.device_id)
            .group_by(InstalledApp.key_title, InstalledApp.key_full, Device.platform)
        )
    ).all()

    apps = [
        {
            "title": row.key_title,
            "full": row.key_full,
            "count": row.count,
            "platform": row.platform,
            # Absent, never null, when this app has no bundle key — either it has no bundle
            # identifier at all or no ingest has restamped the row since the column was
            # added. The contract's own rule for an unknown field is "ignore it", and a
            # server reading `"bundle": null` would have to invent a second meaning for a
            # key it is told to skip. The same shape an older container produces by not
            # having the key: one case for the cloud, not two.
            **({"bundle": row.key_bundle} if row.key_bundle else {}),
        }
        for row in app_rows
        if not _excluded(row.bundle_id, globs)
    ]

    # Since #481 the os key hashes a real build and `hardware` is a list rather than a
    # promise: the three columns exist and are lifted from the sections Jamf already
    # admits. Neither shape changed — both were published this way — and neither key's
    # canonicalization moved; what moved is what is passed in.
    #
    # Grouped BY the build, not aggregated over it the way `key_bundle` is (#245): two
    # builds of one point release are genuinely two os keys, so splitting them is the
    # grain, not a halved count. The consequence during a restamp is a group of devices
    # not yet re-read landing on the build-less key — which is the key this container
    # sent for every device until today, so the cloud already handles it.
    os_rows = (
        await db.execute(
            select(Device.platform, Device.os_version, Device.os_build, func.count(Device.id).label("count"))
            .where(Device.os_version.is_not(None))
            .group_by(Device.platform, Device.os_version, Device.os_build)
        )
    ).all()
    # The os key already hashes the platform, and the row states it anyway: the hash is not
    # reversible into a partition name, so a reader routing os rows would otherwise have to
    # guess-and-check the whole OS vocabulary against every key. The same column as the app
    # rows above, so a row's key and its stated platform cannot disagree.
    os_tuples = [
        {
            "key": os_key(row.platform, row.os_version, row.os_build),
            "count": row.count,
            "platform": row.platform,
        }
        for row in os_rows
    ]

    # A device with no model identifier produces no hardware row at all — absent, never a
    # key over the empty string. That is `app_bundle_key`'s rule applied to the domain it
    # was argued for: `hw` is identified by the model alone, so every unidentified Mac
    # would otherwise land on one shared digest and be counted as one machine. The
    # architecture is allowed to be null beside it and hashes as "" like any other missing
    # field — it narrows a model, it does not identify one. `_excluded` does not apply
    # here: it is a bundle-id filter, and these are not apps.
    hw_rows = (
        await db.execute(
            select(Device.platform, Device.model_identifier, Device.cpu_arch, func.count(Device.id).label("count"))
            .where(Device.model_identifier.is_not(None), Device.model_identifier != "")
            .group_by(Device.platform, Device.model_identifier, Device.cpu_arch)
        )
    ).all()
    hardware = [
        {
            "key": hw_key(row.model_identifier, row.cpu_arch),
            "count": row.count,
            "platform": row.platform,
        }
        for row in hw_rows
    ]

    body = {
        "contract": CONTRACT_VERSION,
        "submission": str(settings_row.submission_uuid),
        "tier": settings_row.tier,
        "build": get_app_version(),
        "snapshot": {"apps": apps, "os": os_tuples, "hardware": hardware},
        "reveals": [],
    }
    # Promoted applications (#793) are an administrator's own choice, so they are built here and
    # ride the same body the preview shows. Absent, never `[]`, when there is nothing to send:
    # with the flag off or nothing promoted the request is byte for byte what it was before.
    promotions = await build_promotions(db, settings_row)
    if promotions:
        body["promotions"] = promotions
    return body


async def promotion_enabled(db: AsyncSession) -> bool:
    """The `app_promotion` flag, read the way the flags API reads it: an absent row is off."""
    flag = (await db.execute(select(FeatureFlag.enabled).where(FeatureFlag.key == APP_PROMOTION_FLAG))).scalar_one_or_none()
    return bool(flag)


async def build_promotions(db: AsyncSession, settings_row: DataSharingSettings) -> list[dict]:
    """The plaintext an administrator chose to send (#793): for each promoted title this
    organization still has installed, its name, bundle ID and versions, each version with the
    `full` key the snapshot already carries for it, its install count and its platform.

    This is the operator's bypass of the paused five-submitter reveal rule, and it is not that
    rule resumed: nothing here answers a server's request, and no title is sent that a person
    did not choose on this instance. Empty while the `app_promotion` flag is off, so switching
    the area off stops the names leaving at the next exchange without deleting the choices.

    The exclude list applies, as it does to everything that sends app data: an excluded bundle
    ID is held back although promoted, and the page says which pattern holds it. A promoted
    title nothing has installed any more sends nothing, because there is no version to state.

    Ordered by key so two builds of one body are the same bytes."""
    if not await promotion_enabled(db):
        return []
    promoted = (await db.execute(select(AppPromotion))).scalars().all()
    globs = list(settings_row.exclude_globs or [])
    wanted = {row.key_title: row for row in promoted if not _excluded(row.bundle_id, globs)}
    if not wanted:
        return []

    rows = (
        await db.execute(
            select(
                InstalledApp.key_title,
                InstalledApp.key_full,
                InstalledApp.version,
                InstalledApp.short_version,
                Device.platform,
                func.count(distinct(InstalledApp.device_id)).label("count"),
            )
            .join(Device, Device.id == InstalledApp.device_id)
            .where(InstalledApp.key_title.in_(wanted))
            .group_by(
                InstalledApp.key_title,
                InstalledApp.key_full,
                InstalledApp.version,
                InstalledApp.short_version,
                Device.platform,
            )
        )
    ).all()

    versions: dict[str, list[dict]] = {}
    for row in rows:
        versions.setdefault(row.key_title, []).append(
            {
                "full": row.key_full,
                "version": row.version,
                "short_version": row.short_version,
                "count": row.count,
                "platform": row.platform,
            }
        )
    return [
        {
            "title": key_title,
            "app_name": wanted[key_title].app_name,
            "bundle_id": wanted[key_title].bundle_id,
            "versions": sorted(found, key=lambda v: (v["platform"] or "", v["full"])),
        }
        for key_title, found in sorted(versions.items())
    ]


# --- The daily exchange -----------------------------------------------------------
#
# One conversation per tenant per day (docs/data-sharing.md): the snapshot above goes
# up, whatever the server currently implements comes back; a collector answering {} is a
# valid peer. Reveal requests are paused (#624): the share log records one, and nothing
# here stores or answers it.

logger = logging.getLogger(__name__)

_RETRY_DELAYS = (2, 8, 30)
_TIMEOUT_SECONDS = 10.0
# The most of an answer that is read. Today's is a few kilobytes, and the collector runs where
# an answer cannot pass 6 MB, so a richer one still fits.
_MAX_ANSWER_BYTES = 8 * 1024 * 1024
_LOG_RETENTION = timedelta(days=90)

# What started an exchange, on its share-log row (#408). `manual` is the runs table's word
# for an operator's click; the scheduled case is `scheduled`, the contract's word, because
# `sweep` — what runs call it — would name the wrong job. AI rows share the log and carry
# neither: they are not exchanges.
TRIGGER_SCHEDULED = "scheduled"
TRIGGER_MANUAL = "manual"


async def build_reveals(db: AsyncSession, settings_row: DataSharingSettings) -> list[dict]:
    """Answers to the previous response's requests — plaintext for the title keys the
    server asked about, version tuples included. Empty unless the tier permits.

    Paused (docs/vulnerability-service-v2.md §8, #624): `run_exchange` does not call this.
    It stays, with its exclusion test, as the implementation path the design preserves;
    resuming it takes a container release, never a saved tier or a server's request."""
    pending = list(settings_row.pending_reveal_keys or [])
    if settings_row.tier != "reveal" or not pending:
        return []

    # The exclude list has to be applied here too, and this is the path where it
    # actually matters: the snapshot sends content-hash keys, while this one sends the
    # plaintext name. An operator who excluded com.acme.* and watched it drop out of
    # the preview would otherwise still have those names cross the wire the moment the
    # server asked about the title (INSPECT-0174).
    globs = list(settings_row.exclude_globs or [])

    rows = (
        await db.execute(
            select(
                InstalledApp.key_title,
                InstalledApp.name,
                InstalledApp.bundle_id,
                InstalledApp.version,
                InstalledApp.short_version,
                func.count(distinct(InstalledApp.device_id)).label("count"),
            )
            .where(InstalledApp.key_title.in_(pending))
            .group_by(
                InstalledApp.key_title,
                InstalledApp.name,
                InstalledApp.bundle_id,
                InstalledApp.version,
                InstalledApp.short_version,
            )
        )
    ).all()

    by_title: dict[str, dict] = {}
    for row in rows:
        if _excluded(row.bundle_id, globs):
            continue
        entry = by_title.setdefault(
            row.key_title,
            {"title": row.key_title, "app_name": row.name, "bundle_id": row.bundle_id, "versions": []},
        )
        entry["versions"].append({"version": row.version, "short_version": row.short_version, "count": row.count})
    return list(by_title.values())


def apply_response(settings_row: DataSharingSettings, response: dict) -> CorpusPointer | None:
    """Response semantics, tolerant by contract: every field optional, unknown fields
    ignored, absent capabilities mean "nothing today" — never an error.

    Returns the response's **corpus pointer** (#248) — `{signature, asof, url}`, where the
    vulnerability library is and whether it moved — or `None` for a response that names
    none, which is every response a V0 collector sends. Returned rather than acted on:
    this function is pure and synchronous, and importing an epoch is a download and a
    transaction. `run_exchange` does that below, once the day's share-log row is durable.
    """
    if response.get("revoke") is True:
        # Server-side kill switch: stop sharing until an admin re-consents. No corpus is
        # imported on a revoke day — a container told to stop sharing does not then help
        # itself to the half of the exchange that sharing pays for.
        settings_row.tier = "off"
        settings_row.pending_reveal_keys = []
        # And the corpus this tenant already holds stops answering for it from here (§8).
        # The rows stay — they are a global artifact other tenants are entitled to — but a
        # tenant that has been told to stop sharing reads `assessment: off` again.
        remember_tier(settings_row)
        return None

    # Automatic reveals are paused (docs/vulnerability-service-v2.md §8, #624): a request is
    # never stored to be answered, at either tier, and whatever an older build queued is
    # dropped. The share log still records the server's list (`run_exchange`), so an ask
    # stays visible beside the empty `reveals` this container sent.
    settings_row.pending_reveal_keys = []

    # response["verdicts"] is deliberately untouched: reserved in the v1 contract,
    # schema unsettled, activated server-side post-V0. Parsing it here would freeze
    # a shape the design doc explicitly leaves open. The Jamf-derived corpus below is a
    # SEPARATE channel and does not touch that reservation (Kyle, 2026-09-10): it ships
    # complete, keyed by content key, while `verdicts` stays the per-key community half.
    return corpus_pointer(response.get("corpus"))


@dataclass(frozen=True)
class ExchangeResult:
    """What came back, and whether the reveals had to be shed to get it.

    The response body alone cannot tell the caller that: a 200 to a reveal-less retry
    is byte-identical to a 200 to the whole submission. The share log needs the
    difference, because on a shed day the row's payload is a superset of the body the
    server actually accepted (docs/data-sharing.md, "The share log")."""

    response: dict
    reveals_shed: bool = False
    promotions_shed: bool = False


class AnswerTooLarge(ValueError):
    """The exchange was answered with more than `_MAX_ANSWER_BYTES`."""


async def _read_answer(response: httpx.Response) -> dict:
    """The answer's JSON, `{}` for an empty body, or a `ValueError` when it cannot be read.

    Bounded while it streams, so what is refused is never held whole. Counted as sent, because
    httpx undoes a Content-Encoding before it hands a chunk over, which is too late for a limit.
    The exchange asks for `identity`, so an answer compressed anyway reads as not JSON.
    """
    body = bytearray()
    # A transport that answers from memory, as the test suite's does, has nothing left to stream.
    async for chunk in response.aiter_bytes() if response.is_stream_consumed else response.aiter_raw():
        body += chunk
        if len(body) > _MAX_ANSWER_BYTES:
            raise AnswerTooLarge(f"the answer passed {_MAX_ANSWER_BYTES} bytes")
    try:
        return json.loads(body) if body else {}
    except RecursionError:
        # Not a ValueError, so it would pass every handler between here and the share log.
        raise ValueError("the answer is nested too deeply to read") from None


async def post_exchange(request_body: dict, *, transport: httpx.AsyncBaseTransport | None = None) -> ExchangeResult:
    """POST with in-run backoff. A 413 sheds the reveals and resends on the next
    attempt in the same schedule, per the contract; anything else exhausts the delays
    and raises to the caller, whose job is to log a failed attempt and wait for
    tomorrow. The snapshot is never shrunk — shedding the reveals is the only relief
    the container has, which is why the contract requires the server never to 413 a
    reveal-less body.

    Promoted applications (#793) are shed in the same step, and for the same reason: they
    are plaintext beside the snapshot, the snapshot is what the exchange is for, and a
    body too large with them must still be able to arrive without them.

    "Anything else" includes a 200 whose body is not JSON — a captive portal or a
    misconfigured CDN answering with text/html — and one too large to read.
    `_read_answer` raises a `ValueError` for both, not an `httpx.HTTPError`, so it is
    caught alongside one here (the same pairing `update_check._ask` uses against the
    same hazard). Without it the decode error escaped the loop and the
    caller both, and the day's attempt was never logged."""
    headers = {"User-Agent": build_user_agent("exchange"), "Accept-Encoding": "identity"}
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, transport=transport) as client:
        body = request_body
        # Sticky rather than recomputed from `body`: it is the record of what this run
        # gave up, and it has to survive into the result that reports the eventual 200.
        reveals_shed = False
        promotions_shed = False
        last_error: Exception | None = None
        for delay in (0, *_RETRY_DELAYS):
            if delay:
                await asyncio.sleep(delay)
            try:
                async with client.stream("POST", app_settings.sharing_endpoint, json=body, headers=headers) as response:
                    if response.status_code == 413 and (body.get("reveals") or body.get("promotions")):
                        reveals_shed = reveals_shed or bool(body.get("reveals"))
                        promotions_shed = promotions_shed or bool(body.get("promotions"))
                        body = {key: value for key, value in body.items() if key != "promotions"} | {"reveals": []}
                        continue
                    response.raise_for_status()  # a refusal's body is never read
                    return ExchangeResult(await _read_answer(response), reveals_shed, promotions_shed)
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
        raise last_error if last_error else RuntimeError("exchange failed")


def _failure_sentence(exc: Exception) -> str:
    """A failed attempt's `error`, in the operator's words: who failed, and the detail
    that says why (docs/troubleshooting.md §5, step 6 maps each shape to the next check).

    Upstream text can echo the submitted payload or credentials. Keep the configured host,
    status and next check, never response bodies, redirect targets or exception strings.
    """
    try:
        host = urlsplit(app_settings.sharing_endpoint).hostname or "the configured host"
    except ValueError:
        host = "the configured host"
    tried = f" Tried {len(_RETRY_DELAYS) + 1} times."
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return f"The collector at {host} answered {http_failure(status, _collector_hint(status))}" + tried
    if isinstance(exc, httpx.TimeoutException):
        return f"No answer from {host} within {_TIMEOUT_SECONDS:g} seconds." + tried
    if isinstance(exc, httpx.ConnectError):
        return f"Could not connect to {host}: {transport_failure(exc)}" + tried
    if isinstance(exc, AnswerTooLarge):
        return (
            f"{host} answered with more than {_MAX_ANSWER_BYTES // 1024**2} MiB, far more than the collector sends, so "
            "something else probably answered — usually a proxy or a captive portal." + tried
        )
    if isinstance(exc, ValueError):
        # post_exchange's undecodable-200 case (#82).
        return (
            f"{host} answered 200 with a body that is not JSON, so something other than the collector "
            "answered — usually a proxy or a captive portal." + tried
        )
    detail = transport_failure(exc) if isinstance(exc, httpx.HTTPError) else "Check the collector and server logs."
    return f"The exchange to {host} failed. {detail}" + tried


def _collector_hint(status: int) -> str:
    """The next check for a refused exchange, in this path's words (troubleshooting.md §5, step 6).

    The generic hints name a key and a batch size; the exchange sends neither, and the
    collector's service logs are LoonSec's, not the operator's.
    """
    if 300 <= status < 400:
        return (
            "Something other than the collector answered, usually a proxy or captive portal; redirects are not followed. "
            "Check who answers at SHARING_ENDPOINT."
        )
    if status in (401, 403, 404):
        return "No collector takes the exchange at that address. Check SHARING_ENDPOINT."
    if status == 429 or status >= 500:
        return "The collector is throttling or unavailable. Nothing to fix here; the next exchange tries again."
    return "The collector refused what this container sent. Report the status to support (state M)."


def _jitter_minute_of_day(settings_row: DataSharingSettings) -> int:
    """Stable per-tenant minute in [0, 1440): the herd-prevention the contract
    promises, derived from the submission UUID so operators never schedule to the
    minute themselves."""
    return settings_row.submission_uuid.int % 1440


async def _last_attempt_at(db: AsyncSession) -> datetime | None:
    # AI-inference rows share the log (app.core.ai writes tier "ai" — one log is the
    # point) but are not exchange attempts: without this filter, one permitted
    # inference call after the day's slot would suppress the community exchange.
    # The literal rather than ai.AI_SHARE_TIER because ai imports this module.
    row = (await db.execute(select(func.max(ShareLog.occurred_at)).where(ShareLog.tier != "ai"))).scalar_one_or_none()
    return row


def _due(now: datetime, last: datetime | None, minute_of_day: int) -> bool:
    """Due once per day, at or after the jittered minute. A container that was down
    at its slot sends at the first tick after it; one that already attempted today
    (any outcome) waits for tomorrow.

    A Send now counts like any other attempt (#408), which is what keeps the button from
    moving the schedule: one sent after today's slot is that day's exchange, and one sent
    before the slot leaves the slot owed, so the scheduled exchange still runs."""
    target = now.replace(hour=minute_of_day // 60, minute=minute_of_day % 60, second=0, microsecond=0)
    if now < target:
        return False
    return last is None or last < target


async def run_exchange(
    db: AsyncSession,
    *,
    trigger: str = TRIGGER_SCHEDULED,
    expected: tuple[str, list[str]] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ShareLog | None:
    """One tenant's exchange, with a tenant-bound session: from the scheduler tick, which
    has already decided it is due, or from Send now (`trigger="manual"`, #408), which does
    not ask. Either way the caller holds the tenant's `exchange_lock`.

    Returns the share-log row it wrote — the button shows it — or None when the tier is
    off and nothing was attempted."""
    settings_row = await get_or_create_settings(db, refresh=expected is not None)
    if settings_row.tier == "off":
        return None
    if expected is not None:
        _check_sharing_choice(settings_row, expected)
    # Reveals are paused (#624): the body below keeps the builder's `"reveals": []`, and a
    # request an older build queued is dropped first, so every row this run writes drops it.
    settings_row.pending_reveal_keys = []

    now = datetime.now(UTC)

    if not app_settings.community_sharing:
        # The env override wins, visibly: one skipped row per day keeps the share
        # log honest about why nothing is leaving.
        skipped = ShareLog(
            occurred_at=now,
            tier=settings_row.tier,
            trigger=trigger,
            endpoint=app_settings.sharing_endpoint,
            outcome="skipped_env",
        )
        db.add(skipped)
        await db.commit()
        return skipped

    if participation.pending(settings_row) and not await participation.withdraw(db, transport=transport):
        # Serialize withdrawal before re-consent (Support's participation contract): an
        # upload now would earn a receipt the late withdrawal could still cancel. Logged
        # as a failed attempt, so the share log says why nothing left the box today.
        held = ShareLog(
            occurred_at=now,
            tier=settings_row.tier,
            trigger=trigger,
            endpoint=app_settings.sharing_endpoint,
            outcome="failed",
            error=participation.HELD,
        )
        db.add(held)
        await db.commit()
        return held

    # A receipt withdrawal can refresh the consent row. Check the very same
    # settings that the builder uses, including for promotions.
    if expected is not None:
        _check_sharing_choice(settings_row, expected)
    request_body = await build_exchange_request(db, settings_row)
    participation.opt_in(settings_row, request_body)

    pointer: CorpusPointer | None = None
    # The patch-policy half (#614): what the response said about LoonSec's patch-policy document.
    # None on a failed exchange and on a revoke, which bring nothing.
    patch_offer: patch_policy_feed.Offer | None = None
    log = ShareLog(
        occurred_at=now,
        tier=settings_row.tier,
        trigger=trigger,
        endpoint=app_settings.sharing_endpoint,
        # The body this run assembled, which on a 413 day is a superset of the one the
        # server accepted — `reveals_shed` below is what records the difference.
        payload=request_body,
        outcome="failed",
        reveals_shed=False,
        promotions_shed=False,
    )
    try:
        result = await post_exchange(request_body, transport=transport)
    except (httpx.HTTPError, ValueError) as exc:
        # Debug, not warning: an air-gapped instance with sharing left on is a
        # supported configuration, not a daily fault.
        #
        # ValueError is post_exchange's undecodable-body case (see its docstring),
        # and it has to be caught *here* too or the row below is never added: an
        # unlogged attempt is also an unconsumed day, so `exchange_due` would say
        # yes again on the next tick and a persistently bad upstream would become a
        # crash loop instead of one logged failure a day.
        log.error = _failure_sentence(exc)[:2000]
        logger.debug("exchange failed: %s", log.error)
    else:
        response = result.response
        log.outcome = "sent"
        # Only ever true on the success path: a run that shed and then failed anyway
        # sent nothing the server kept, so "failed" is the whole story of that row.
        log.reveals_shed = result.reveals_shed
        log.promotions_shed = result.promotions_shed
        log.reveal_requests = response.get("reveal_requests") if isinstance(response, dict) else None
        pointer = apply_response(settings_row, response if isinstance(response, dict) else {})
        if isinstance(response, dict) and response.get("revoke") is not True:
            patch_offer = patch_policy_feed.read_offer(response.get("patch_policy"))
        asked = request_body.get("participation_receipt") is True
        if asked or (settings_row.tier == "off" and settings_row.participation_receipt is not None):
            # Before the day's commit, so the receipt and the row that earned it land together.
            await participation.after_exchange(db, participation.parse(response) if asked else None)

    db.add(log)
    # retention-clock: share-log — named in README.md and KNOWN_ISSUES.md §1; check-readme-claims.sh reads this token.
    await db.execute(delete(ShareLog).where(ShareLog.occurred_at < now - _LOG_RETENTION))
    await db.commit()
    # Delivery/assessment may roll back their later transaction. Keep the durable
    # receipt readable by Send now even when rollback expires the session's objects.
    db.expunge(log)

    # The corpus channel, after the day's row is durable and in its own transaction
    # (#248). Deliberately last and deliberately separate: a download and a whole-library
    # replacement must not be able to roll back the record of what left the box, and a
    # refused epoch is a logged sentence rather than an exception — the previous epoch
    # keeps answering and tomorrow's exchange tries again. An unmoved signature does not
    # download at all, which is what makes this affordable daily.
    if pointer is not None:
        delivered = await deliver_corpus(db, pointer, transport=transport)
        missed = None if delivered else "not_acquired"
    else:
        missed = "upload_failed" if log.outcome == "failed" else "no_corpus"
    # A receipt can fetch what the exchange did not bring, without another upload (#622).
    await participation.after_delivery(db, missed)

    # LoonSec's patch-policy document (#614), after the corpus and in its own transaction for
    # the corpus's reasons: a download and a refusal must not touch the record of what left the
    # box. Downloaded only when its signature moved; a refusal is a state row and a logged
    # sentence, the copy already held keeps answering, and it never raises into the exchange.
    if patch_offer is not None:
        try:
            await patch_policy_feed.deliver_from_exchange(db, patch_offer, transport=transport)
        except Exception:
            # A defect, not a refusal: every refusal is caught and worded inside. The day's row is
            # already durable, so Send now still answers with it.
            await db.rollback()
            logger.exception(
                "patch-policy data not updated: an unexpected failure, not a refusal; the copy already held keeps "
                "answering. Report this line (docs/troubleshooting.md §32)"
            )
    return log


async def deliver_corpus(db: AsyncSession, pointer: CorpusPointer, *, transport: httpx.AsyncBaseTransport | None = None) -> bool:
    """Import a pointer's epoch and, under tenant selection, grant and select it for this
    tenant: the exchange's corpus half, and a contribution receipt's (#622). True when the
    tenant now holds that release. The legacy model has no grant to fail, so it is True."""
    library = await load_epoch_if_new(db, pointer, transport=transport)
    if app_settings.vuln_tenant_selection:
        from app.core.vuln_selection import assess_and_select, record_acquisition
        from app.models.schema import VulnCorpusRelease

        # A successful response authorizes this tenant, even when another tenant
        # already downloaded these bytes. A refused/absent release grants nothing.
        if await db.get(VulnCorpusRelease, pointer.signature) is None:
            return False
        try:
            await record_acquisition(db, pointer.signature)
            await db.commit()
            await assess_and_select(db, pointer.signature)
            await db.commit()
        except Exception:
            await db.rollback()
            logger.exception(
                "Intelligence update could not be assessed; this organization's previous answers remain selected. "
                "Check database availability and free storage, then retry Send now "
                "(docs/troubleshooting.md §5)."
            )
            return False
        return True
    if library is not None:
        # The join follows the import (#554). Every stored answer on this box is
        # stamped with the epoch that judged it and is not served under a newer one, so
        # a new epoch with no re-judge behind it was an hour of *not yet judged* on the
        # Vulnerabilities page of every organization — the hourly refresh being the only
        # pass that ran. One pass per organization, here, before the exchange is done;
        # it logs one line each and never raises.
        await rejudge_every_tenant(library.epoch_id)
    return True


async def exchange_due(db: AsyncSession) -> bool:
    settings_row = await get_or_create_settings(db)
    if settings_row.tier == "off":
        return False
    return _due(
        datetime.now(UTC),
        await _last_attempt_at(db),
        _jitter_minute_of_day(settings_row),
    )


# --- Send now (#408) ---------------------------------------------------------------
#
# Until #408 the tick was the only caller of `run_exchange`, and APScheduler's default
# max_instances=1 kept it from overlapping itself. The button is a second caller, and the
# two must not overlap for one tenant: both would POST, and both could reach
# `load_epoch_if_new`, whose replacement is delete-then-insert. The container is one
# process with one event loop (app/serve.py starts uvicorn with no workers), so a lock per
# tenant is the whole of the serialization. Neither caller ever waits on it: the tick
# skips a tenant whose lock is held — the send in flight writes the row that decides
# whether today's slot is still owed — and the button answers busy.

_exchange_locks: dict[uuid.UUID | None, asyncio.Lock] = {}


def exchange_lock(tenant_id: uuid.UUID | None) -> asyncio.Lock:
    """The tenant's exchange lock, shared by the tick and Send now. Callers test
    `locked()` and then enter it with no await in between, which on one event loop is an
    atomic claim: an uncontended `acquire` does not yield."""
    return _exchange_locks.setdefault(tenant_id, asyncio.Lock())


class ExchangeRefused(Exception):
    """Send now said no, and why, in the operator's words. The API answers 409 with the
    sentence. A refusal does not write an exchange row."""


REFUSED_ENV = (
    "Nothing can be sent while COMMUNITY_SHARING=false is set in the environment (the .env file beside "
    "docker-compose.yml). Remove that line and restart the container to send."
)
REFUSED_OFF = "Sharing is off for this organization, so there is nothing to send. Choose a tier under Participation first."
REFUSED_BUSY = (
    "An exchange is already running for this organization. Its row lands in the share log when it finishes; "
    "send again after that if you still need to."
)


def _check_sharing_choice(row: DataSharingSettings, expected: tuple[str, list[str]]) -> None:
    if (row.tier, list(row.exclude_globs or [])) != expected:
        raise ExchangeRefused(
            "No inventory was sent because the sharing tier or exclusions changed. "
            "Check the saved tier and exclusions on Data Sharing before pressing Send now again."
        )


async def send_exchange_now(
    db: AsyncSession, *, expected: tuple[str, list[str]] | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> ShareLog:
    """Send now (#408): this tenant's exchange, immediately, through `run_exchange` — the
    body, the 413 handling, the share-log row and the corpus import that follows are the
    daily run's, because a second builder would break the preview's promise that it
    cannot drift from the wire.

    Refuses in words rather than writing a row: under the environment override nothing is
    attempted, so there is nothing to log (the daily `skipped_env` row stays the day's
    record), and an off tier has nothing to send. The schedule does not move — see `_due`.
    """
    settings_row = await get_or_create_settings(db)
    if not app_settings.community_sharing:
        raise ExchangeRefused(REFUSED_ENV)
    if settings_row.tier == "off":
        raise ExchangeRefused(REFUSED_OFF)

    lock = exchange_lock(get_tenant_id())
    if lock.locked():
        raise ExchangeRefused(REFUSED_BUSY)
    async with lock:
        row = await run_exchange(db, trigger=TRIGGER_MANUAL, expected=expected, transport=transport)
    if row is None:
        # The tier was turned off between the check above and the run's own read of it.
        raise ExchangeRefused(REFUSED_OFF)
    return row
