"""Daily check of this build against the latest published release (#43, #407), from the scheduler (#819).

**What "update available" means.** Kyle, 2026-09-11: `main` is staging, and publishing a
GitHub Release is the release. So an update is available when this build does not contain
the latest published release — never merely because `main` moved. The check
before #407 compared against `main`'s HEAD, which told every install that a newer build
existed after every merge, docs-only included, and told a pod built from a release the
same the first time anything landed after its tag.

**LoonSec's update service is asked by default** (#819; the block under `provider()`): `latest.tag`
against `RELEASE`, by number. A GitHub-shaped `UPDATE_CHECK_URL` is asked as v1.1.0 asks, by commit:

1. `GET /releases/latest` — the tag. GitHub's answer skips drafts and
   prereleases, and a `404` means no release has been published yet.
2. `GET /compare/<tag>...<build sha>` — whether this build contains that tag: `ahead` or
   `identical` is current, `behind` or `diverged` is an update, and a `404` means GitHub
   does not know this build's commit (a local or forked build). Both stamp widths work
   as they are: a compose build carries the 7-character sha and CI stamps all 40 (#176).

Not by the stamp's date: the `YYYY.MM.DD` half is when the image was built, not when its
commit was made (`Dockerfile`), so an old tag built today would read as current.

**Every unknown names its reason** (`docs/diagnosability.md` rule 1). Unknown still hides
the banner — #43's rule: a check that could not answer must never look like "current" or
like "behind" — and Settings > Support's Updates block is where the reason is read.

**The release link is built here, from the tag, and never taken from an answer.** The banner links
it beside the steps to update, and for LoonInspect.app that page is where the disk image to drag
onto Applications is taken from. A link the provider named would let whoever answers the check
choose where that download comes from: another host, or the project's own older, genuinely
notarized image under a newer tag. So the link is the project's release page for the tag the
notice names, and a tag that is not `vMAJOR.MINOR.PATCH` gets no link (the pages then link the
list of releases). LoonSec's `latest.url` and GitHub's `html_url` are not read.

**`refused` is a shared limit, on either provider.** LoonSec's update service answers `429`
while its throttle, which every instance shares, is full. Unauthenticated api.github.com allows
60 requests per hour per source address, so every instance behind one egress address — a
corporate NAT, one customer's whole fleet — draws against that same budget without knowing
it; before #407 a `403` from it was swallowed exactly like being offline. Either is `refused`
now, logged once per attempt, and asked again an hour later.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import release_key, session_for_tenant, unscoped_session
from app.core.user_agent import build_user_agent
from app.core.version import _DEV_VERSION, RELEASE, get_app_version
from app.models.schema import Tenant, UpdateCheckState

logger = logging.getLogger(__name__)

# Retry sooner after a failure, but not so soon that an air-gapped instance is
# hammering a wall. A rate-limit refusal resets within the hour too.
_RETRY = timedelta(hours=1)
# No time of day belongs to an instance (#819): each moment is drawn afresh, from nothing else it holds.
_FIRST = timedelta(hours=24)  # a new instance's first check falls in its first day
_NEXT, _SPREAD = timedelta(hours=20), timedelta(hours=3)  # an answer owes the next 20 to 23 hours on
_AHEAD = timedelta(days=1)  # a moment further ahead than this means the clock went back: owed at once
_STATE = UpdateCheckState.__table__
_STORED = ("update_available", "latest_sha", "checked_at", "latest_tag", "release_url", "reason")

# What a stamp's sha must look like before it goes into a URL path. Anything else — the
# dev sentinel, "unknown" from an image built without GIT_SHA, a hand-typed build arg —
# is a build with nothing comparable, and is never sent anywhere.
_SHA = re.compile(r"[0-9a-f]{7,40}")

UpdateReason = Literal[
    "disabled", "managed", "dev_build", "not_checked", "unreachable", "refused", "no_release", "unknown_commit"
]
REASON_DISABLED: UpdateReason = "disabled"  # UPDATE_CHECK=false; nothing is asked
REASON_MANAGED: UpdateReason = "managed"  # UPDATE_AUTHORITY=mdm: an organization installs updates (#1115); nothing is asked
REASON_DEV_BUILD: UpdateReason = "dev_build"  # no build_info.json; a GitHub-shaped base also wants a commit stamped
REASON_NOT_CHECKED: UpdateReason = "not_checked"  # no check of this build is stored yet
REASON_UNREACHABLE: UpdateReason = "unreachable"  # no answer, or not one the provider gives
REASON_REFUSED: UpdateReason = "refused"  # a shared limit: LoonSec's 429, or GitHub's rate limit on a 403 or 429
REASON_NO_RELEASE: UpdateReason = "no_release"  # none published: no `latest.tag` from LoonSec, or releases/latest said 404
REASON_UNKNOWN_COMMIT: UpdateReason = "unknown_commit"  # compare answered 404

# The two reasons that are a failure to get an answer, asked again an hour on. The others
# are answers — the provider said "no release", or GitHub "no such commit" — and owe the next
# check, as does an answer from LoonSec whose tag cannot be read, though it reads `unreachable`.
_RETRIED = frozenset({REASON_UNREACHABLE, REASON_REFUSED})

_CURRENT = frozenset({"ahead", "identical"})
_BEHIND = frozenset({"behind", "diverged"})


@dataclass
class UpdateStatus:
    enabled: bool
    current_version: str
    # None means "unknown", and `reason` then says which unknown it is. Distinct from
    # False, which is "checked, and this build contains the latest release".
    update_available: bool | None
    # The commit the latest release's tag points at, from the compare answer.
    latest_sha: str | None
    checked_at: datetime | None
    latest_tag: str | None = None
    release_url: str | None = None
    reason: UpdateReason | None = None


@dataclass(frozen=True)
class _Answer:
    """What one check found out, cached whole — the verdict and every name it carries. Not a link: that is the
    tag's, built when the status is read (`release_page`)."""

    update_available: bool | None
    latest_sha: str | None = None
    latest_tag: str | None = None
    reason: UpdateReason | None = None


def _current_sha() -> str | None:
    """The sha this build was stamped with, 7 or 40 characters, or None when the version
    carries nothing comparable (the dev sentinel, or an image built without GIT_SHA)."""
    _, _, sha = get_app_version().partition("+")
    sha = sha.lower()
    return sha if _SHA.fullmatch(sha) else None


# LoonSec's update service (#819): who is asked, what is sent and how the answer is read, all of it in this
# block so that a change to that wire is one edit. A v1.2.0 build asks this interim name for as long as it runs.
_LOONSEC_UPDATE = "https://api.next.loonsec.io/v1/update"
# One tenant's account, MDM connection, and collection run completed since :since (`last_success_at` outlives runs).
_SETUP = text(
    "SELECT EXISTS (SELECT FROM accounts), EXISTS (SELECT FROM mdm_connections), "
    "EXISTS (SELECT FROM collections WHERE last_success_at >= :since)"
)


def provider() -> tuple[Literal["loonsec", "github"], str]:
    """Who is asked: ending /v1/update, less any trailing slash, the five keys; else a GitHub-shaped base, as v1.1.0."""
    address = (settings.update_check_url or _LOONSEC_UPDATE).rstrip("/")
    return ("loonsec" if address.endswith("/v1/update") else "github"), address


_UNREADABLE = (
    "update check: UPDATE_CHECK_URL cannot be asked as an address (%s), so nothing was sent. Correct the value, or "
    "remove it to ask LoonSec's update service, then start this instance again (a container: docker compose up -d, "
    "since a restart does not re-read .env); until then the check is tried again every hour"
)


def _unreadable(address: str) -> str | None:
    """Why `address` cannot be asked at all, or None: a value httpx refuses to read, a scheme it does not speak, or
    a port no host has. The words never quote the value: a password can sit where a port was looked for."""
    try:
        url = httpx.URL(address)
        scheme, port, host = url.scheme, url.port, url.host  # .host decodes an xn-- name, as the client would
    except httpx.InvalidURL as exc:  # httpx's words up to what it quotes: "Invalid port", "Invalid IPv6 address"
        said = re.split(r"[:,]", str(exc), maxsplit=1)[0]
        return said if re.fullmatch(r"[A-Za-z0-9 -]{1,60}", said) else "it cannot be read as an address"
    except ValueError:  # an xn-- name that does not decode, or an undecodable byte (read as a lone surrogate)
        return "its host name or a character in it cannot be encoded"
    if scheme not in ("http", "https"):
        return "its scheme is not http or https"
    if not host:
        return "it names no host"
    return None if port is None or 0 <= port <= 65535 else "its port is not one a host has"


# What loading the CA bundle named by SSL_CERT_FILE raises when the client is built: a missing
# path, a directory, an unreadable file, or one that is not PEM (ssl.SSLError). A connect or
# handshake failure never arrives as one of these: httpx raises its own ConnectError for those.
# A bad SSL_CERT_DIR raises nothing here (httpx 0.28.1 ignores it or reads it lazily).
_TRUST_STORE_FAULTS = (ssl.SSLError, FileNotFoundError, IsADirectoryError, NotADirectoryError, PermissionError)


def _provider_fault(exc: Exception) -> tuple[int, str] | None:
    """Classify only expected provider/transport failures, without quoting their values: the level to log it at, and why.

    AnyIO can group a socket failure. Every leaf must be recognized so an unrelated
    programming error still reaches the scheduler's internal-failure diagnostic.

    Debug, not warning, for no route to the provider and for an answer that is not JSON (a
    captive portal's page): an offline or air-gapped deployment hits these on every hourly
    retry forever, and that is a configuration, not a fault. The Updates block on Settings >
    Support says `unreachable` to the operator who goes looking. A setting that can never
    work (a proxy, a CA bundle) or an answer no parser can hold is a warning.
    """
    if isinstance(exc, ExceptionGroup):
        faults = [_provider_fault(child) for child in exc.exceptions]
        known = [fault for fault in faults if fault is not None]
        return max(known) if known and len(known) == len(faults) else None
    if isinstance(exc, RecursionError):
        return logging.WARNING, (
            "the provider response exceeds the JSON nesting limit; check the provider or proxy response format"
        )
    if isinstance(exc, OverflowError):
        return logging.WARNING, (
            "a redirect or proxy port is outside the supported range; check redirect targets and proxy port settings"
        )
    if isinstance(exc, ImportError):
        return logging.WARNING, (
            "the configured proxy transport is unavailable; check HTTPS_PROXY/ALL_PROXY and use a supported HTTP proxy"
        )
    if isinstance(exc, httpx.InvalidURL):
        return logging.WARNING, "a redirect or proxy address is invalid; check redirect targets and proxy settings"
    if isinstance(exc, json.JSONDecodeError | UnicodeDecodeError):
        return logging.DEBUG, "the provider's answer is not JSON; check that no proxy or captive portal answers for it"
    if isinstance(exc, ValueError):
        return logging.WARNING, (
            "the provider response or proxy configuration is unreadable; check JSON responses and proxy settings"
        )
    if isinstance(exc, httpx.HTTPError):
        return logging.DEBUG, "the provider could not be reached; check network access, TLS and proxy settings"
    if isinstance(exc, _TRUST_STORE_FAULTS):
        return logging.WARNING, "the TLS trust store could not be loaded; check that SSL_CERT_FILE names a readable PEM bundle"
    return None


def _record_provider_fault(exc: Exception) -> bool:
    if (fault := _provider_fault(exc)) is None:
        return False
    level, why = fault
    logger.log(level, "update check unreachable: %s; the check will retry in an hour", why)
    return True


def request_body(stage: str, last: int | None) -> dict:
    """Five keys and no others; `last`, the `day` the last answered check was given, is absent before one, never null."""
    body = {"contract": "v1", "release": RELEASE, "kind": settings.instance_kind, "stage": stage}
    return body if last is None else body | {"last": last}


async def stage(now: datetime, tenant_ids: tuple | None = None) -> str:
    """How far setup has got, one word for the instance: the furthest any tenant has got, each bound in turn, since
    row-level security shows a tenant's rows only then. Nothing about the fleet: no row is counted."""
    if tenant_ids is None:
        async with unscoped_session() as db:
            tenant_ids = tuple((await db.execute(select(Tenant.id))).scalars())
    reached = 0
    for tenant_id in tenant_ids:
        async with session_for_tenant(tenant_id) as db:
            account, connection, collected = (await db.execute(_SETUP, {"since": now - timedelta(days=7)})).one()
        reached = max(reached, 3 if collected else 2 if connection else int(account))
    return ("unclaimed", "claimed", "connected", "collecting")[reached]


async def _ask_service(address: str, body: dict) -> tuple[dict | None, UpdateReason | None]:
    """One POST, answered by a 200 whose body is a JSON object with an integer `day` of zero or more: its columns, or the reason.
    No redirect is followed and the client lives for this request: the body goes nowhere else and no cookie is kept."""
    headers = {"User-Agent": f"LoonSecIO/{RELEASE} update-check"}  # the release, not the build stamp or its setting
    if (fault := _unreadable(address)) is not None:
        logger.warning(_UNREADABLE, fault)
        return None, REASON_UNREACHABLE
    try:
        async with httpx.AsyncClient(timeout=5.0, headers=headers, follow_redirects=False) as client:
            response = await client.post(address, json=body)
        answer = response.json() if response.status_code == 200 else None
    except Exception as exc:
        if not _record_provider_fault(exc):
            raise
        return None, REASON_UNREACHABLE
    day = answer.get("day") if isinstance(answer, dict) else None
    if type(day) is int and 0 <= day < 2**31:  # the ceiling is the column's; the service's days are far below it
        latest = answer["latest"] if isinstance(answer.get("latest"), dict) else {}
        tag = latest["tag"] if isinstance(latest.get("tag"), str) else None
        # `latest.url` is not read. The tag's page is stored in its column instead, for an older build stepped back
        # onto this database, which serves the column as it finds it.
        return {"last_day": day, "release_url": release_page(tag)} | vars(_judged(tag)) | {"reason": None}, None
    if response.status_code == 429:
        logger.info("update check refused (429) by LoonSec's update service, its limit shared by all; asks again in an hour")
        return None, REASON_REFUSED
    logger.debug("update check got HTTP %s from the provider", response.status_code)
    return None, REASON_UNREACHABLE


def _release(tag: str | None) -> tuple[int, ...] | None:
    """A tag as the numbers of a vMAJOR.MINOR.PATCH release, or None: over 64 characters, which no release is, is
    None before it is read as numbers (a longer run of digits than Python converts would raise)."""
    return release_key(tag) if len(tag or "") <= 64 else None


def _judged(tag: str | None) -> _Answer:
    """LoonSec's answer as the running build reads it: a higher vMAJOR.MINOR.PATCH than RELEASE, by number. No tag is
    `no_release`; one of another form or over 64 characters, which the service never sends, is no notice: `unreachable`."""
    if (latest := _release(tag)) is None:
        return _Answer(update_available=None, reason=REASON_UNREACHABLE if tag else REASON_NO_RELEASE, latest_tag=tag)
    return _Answer(update_available=latest > release_key(RELEASE), latest_tag=tag)


# The project's releases, under which each release's page is `tag/<tag>` (`frontend/src/features/support/links.ts`
# links the list itself, the fallback when there is no page to name).
_RELEASES = "https://github.com/LoonSecIO/LoonInspect/releases/"


def release_page(tag: str | None) -> str | None:
    """The link the notice gives for `tag`: the project's page for that release, where its notes and LoonInspect.app's
    disk image are. Built from the tag and nothing else (the module docstring says why no answer's link is taken), and
    only for a vMAJOR.MINOR.PATCH tag, which is all URL-safe; any other tag gets None, and the pages link the list."""
    return f"{_RELEASES}tag/{tag}" if _release(tag) is not None else None


def _rate_limited(response: httpx.Response) -> bool:
    """Whether a refusal is GitHub's rate limit rather than anything else that answers 403.

    GitHub's primary limit answers 403 with `x-ratelimit-remaining: 0`, its secondary limit
    403 or 429 with `retry-after`, and 429 means a limit wherever it comes from. A corporate
    proxy's "Access denied" page is a 403 with none of those, and naming it the shared 60-an-
    hour budget would send its operator to turn the check off on every instance but one —
    it is `unreachable`, whose words already name a proxy.
    """
    headers = response.headers
    return response.status_code == 429 or headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers


def _unanswered(response: httpx.Response, *, not_found: UpdateReason, **names: str | None) -> _Answer | None:
    """The reason a non-200 answer carries, or None when the answer is a 200 to read."""
    if response.status_code == 200:
        return None
    if response.status_code == 404:
        return _Answer(update_available=None, reason=not_found, **names)
    if response.status_code in (403, 429) and _rate_limited(response):
        logger.info(
            "update check refused by the provider (%s); unauthenticated api.github.com allows 60 requests an hour "
            "per address, shared by every instance behind it — the check asks again in an hour",
            response.status_code,
        )
        return _Answer(update_available=None, reason=REASON_REFUSED, **names)
    logger.debug("update check got HTTP %s from the provider", response.status_code)
    return _Answer(update_available=None, reason=REASON_UNREACHABLE, **names)


async def _ask(current_sha: str) -> _Answer:
    _, base = provider()
    headers = {"Accept": "application/vnd.github+json", "User-Agent": build_user_agent("update-check")}
    if (fault := _unreadable(base)) is not None:
        logger.warning(_UNREADABLE, fault)
        return _Answer(update_available=None, reason=REASON_UNREACHABLE)
    try:
        # Redirects followed: GitHub answers a renamed repository with a 301 to its new
        # name, and the rename should not read as "unreachable" for a year.
        async with httpx.AsyncClient(timeout=5.0, headers=headers, follow_redirects=True) as client:
            release = await client.get(f"{base}/releases/latest")
            refused = _unanswered(release, not_found=REASON_NO_RELEASE)
            if refused is not None:
                return refused
            body = release.json()
            tag = body.get("tag_name") if isinstance(body, dict) else None
            if not isinstance(tag, str) or not tag:
                # A 200 that is not a release: a captive portal, a proxy's page.
                logger.debug("update check: the latest-release answer carried no tag_name")
                return _Answer(update_available=None, reason=REASON_UNREACHABLE)
            names = {"latest_tag": tag}  # and not `html_url`: the link is the tag's (`release_page`)

            compare = await client.get(f"{base}/compare/{quote(tag, safe='')}...{current_sha}")
            refused = _unanswered(compare, not_found=REASON_UNKNOWN_COMMIT, **names)
            if refused is not None:
                return refused
            data = compare.json()
            status = data.get("status") if isinstance(data, dict) else None
            # Only a string can be one of GitHub's four words; anything else from a provider
            # that is not GitHub is no answer, never a TypeError that surfaces as a 500.
            status = status if isinstance(status, str) else None
            base_commit = data.get("base_commit") if isinstance(data, dict) else None
            release_sha = base_commit.get("sha") if isinstance(base_commit, dict) else None
            latest_sha = release_sha if isinstance(release_sha, str) and release_sha else None
            if status in _CURRENT:
                return _Answer(update_available=False, latest_sha=latest_sha, **names)
            if status in _BEHIND:
                return _Answer(update_available=True, latest_sha=latest_sha, **names)
            logger.debug("update check: the compare answer carried no recognized status")
            return _Answer(update_available=None, reason=REASON_UNREACHABLE, **names)
    except Exception as exc:
        if not _record_provider_fault(exc):
            raise
        return _Answer(update_available=None, reason=REASON_UNREACHABLE)


def _unasked(version: str) -> UpdateStatus | None:  # managed, the check off, or a dev build (GitHub-shaped: no commit)
    if settings.update_authority == "mdm" or not settings.update_check:  # an organization's, first: it overrides the switch
        return UpdateStatus(
            enabled=False,
            current_version=version,
            update_available=None,
            latest_sha=None,
            checked_at=None,
            reason=REASON_MANAGED if settings.update_authority == "mdm" else REASON_DISABLED,
        )
    if (version == _DEV_VERSION) if provider()[0] == "loonsec" else (_current_sha() is None):  # LoonSec's needs no sha
        return UpdateStatus(
            enabled=True,
            current_version=version,
            update_available=None,
            latest_sha=None,
            checked_at=None,
            reason=REASON_DEV_BUILD,
        )
    return None


async def get_update_status(now: datetime | None = None) -> UpdateStatus:
    """One check, asked now and stored nowhere; `tick` stores it, and a page reads `read_update_status`."""
    version = get_app_version()
    if (unasked := _unasked(version)) is not None:
        return unasked
    return _status_from(version, now or datetime.now(UTC), await _ask(_current_sha()))


async def read_update_status(db: AsyncSession) -> UpdateStatus:
    """What the route serves, never asking: the answer stored, judged for this build, or `not_checked`."""
    version, (shape, _) = get_app_version(), provider()
    if (unasked := _unasked(version)) is not None:
        return unasked
    state = await db.get(UpdateCheckState, 1)
    if state is None or state.checked_at is None or (shape == "github" and state.checked_version != version):
        return _status_from(version, None, _Answer(update_available=None, reason=REASON_NOT_CHECKED))
    if shape == "github" or state.reason in _RETRIED:  # GitHub's is about one commit; an unanswered one names why
        return _status_from(version, state.checked_at, state)  # the row's columns carry an answer's names
    return _status_from(version, state.checked_at, _judged(state.latest_tag))  # against RELEASE


def _host(address: str) -> str | None:
    try:  # a bracketed host urlsplit cannot read stops neither startup nor the status route; the check fails at its tick
        return None if _unreadable(address) else urlsplit(address).hostname  # one the check will not ask names none
    except ValueError:
        return None


def startup_line() -> str | None:  # while the check is on: the host it asks, and the switch that turns it off
    host = _host(provider()[1]) or "UPDATE_CHECK_URL's unreadable address"
    return None if _unasked(get_app_version()) else f"update check on: it asks {host} once a day; UPDATE_CHECK=false turns it off"


def _status_from(version: str, checked_at: datetime | None, answer: _Answer | UpdateCheckState) -> UpdateStatus:
    return UpdateStatus(
        enabled=True,
        current_version=version,
        update_available=answer.update_available,
        latest_sha=answer.latest_sha,
        checked_at=checked_at,
        latest_tag=answer.latest_tag,
        # From the tag, here, for every path: the row's `release_url` is never served, so a link an older build
        # stored from an answer goes nowhere once this build reads it.
        release_url=release_page(answer.latest_tag),
        reason=answer.reason,
    )


def _draw(span: timedelta) -> timedelta:
    """An offset at random within `span`, to the microsecond, from the OS's generator: drawn afresh each time."""
    return timedelta(microseconds=secrets.randbelow(span // timedelta(microseconds=1)))


def due(state: UpdateCheckState, now: datetime) -> bool:
    """Owed from the stored moment on until a check is answered, and at once when that moment is over a day ahead."""
    return now >= state.next_check_at or state.next_check_at - now > _AHEAD


async def _check(now: datetime, last: int | None) -> tuple[dict, bool]:
    """Ask once: the columns to store, and whether the check was answered."""
    shape, address = provider()
    if shape == "github":  # v1.1.0's answer, about this build's commit; nothing is sent in a body
        status = await get_update_status(now)
        stored = {name: getattr(status, name) for name in _STORED} | {"checked_version": status.current_version}
        return stored | {"last_sent": None}, status.reason not in _RETRIED
    body = request_body(await stage(now), last)
    answer, reason = await _ask_service(address, body)
    stored = {"checked_at": now, "reason": reason, "last_sent": body, "checked_version": None, "latest_sha": None}
    if answer is None:  # unanswered: the day and the release last given are kept
        return stored | {"update_available": None}, False
    return stored | answer, True  # the verdict is judged again when read


async def tick(now: datetime | None = None, draw: Callable[[timedelta], timedelta] = _draw) -> bool:
    """The scheduler's look, True when it asked. One UPDATE claims the attempt (`attempted_at` as read) and owes
    the retry an hour on, so of two processes one asks and one dying mid-check is asked again in an hour."""
    if _unasked(get_app_version()) is not None:
        return False
    now = (now or datetime.now(UTC)).astimezone(UTC)
    async with unscoped_session() as db:
        if (state := await db.get(UpdateCheckState, 1)) is None:  # its migration made it; something removed it
            await db.execute(insert(_STATE).values(id=1, next_check_at=now + draw(_FIRST)).on_conflict_do_nothing())
            await db.commit()
            state = await db.get(UpdateCheckState, 1)
        if not due(state, now):
            return False
        unchanged = _STATE.c.attempted_at.is_not_distinct_from(state.attempted_at)
        claim = update(_STATE).where(_STATE.c.id == 1, unchanged).values(attempted_at=now, next_check_at=now + _RETRY)
        won = (await db.execute(claim.returning(_STATE.c.last_day))).first()  # `last` as the claim won it; a retry's too
        await db.commit()
        if won is None:
            return False
        stored, answered = await _check(now, won.last_day)
        if answered:
            stored["next_check_at"] = now + _NEXT + draw(_SPREAD)
        await db.execute(update(_STATE).where(_STATE.c.id == 1, _STATE.c.attempted_at == now).values(**stored))
        await db.commit()
    if answered:
        logger.info("update check answered", extra={name: stored[name] for name in ("update_available", "latest_tag")})
    return True


async def disclosed(db: AsyncSession, now: datetime) -> dict:
    """What the check sends and to whom, for the status route, read and never asked (#819): the host and shape asked,
    the body the last check sent and, while the check asks LoonSec, the one the next would carry, built now. Then when
    that is owed, and whether the once-only notice is pending."""
    shape, address = provider()
    state, asks = await db.get(UpdateCheckState, 1), _unasked(get_app_version()) is None
    sent = state.last_sent if state is not None and shape == "loonsec" else None  # a GitHub-shaped base takes no body
    if sent:  # in the order sent, which JSONB does not keep; a key of another version's stays, last
        sent = {key: sent[key] for key in request_body("", 0) if key in sent} | sent
    owed = state.next_check_at if state is not None and asks else None
    return {
        "provider": shape,
        "provider_host": _host(address),
        "kind": settings.instance_kind,
        "last_body": sent,
        "next_body": request_body(await stage(now), getattr(state, "last_day", None)) if asks and shape == "loonsec" else None,
        "next_check_at": min(owed, now) if owed and due(state, now) else owed,  # over a day ahead, the clock went back: now
        "notice_pending": state is not None and state.notice_pending,
    }


async def dismiss_notice(db: AsyncSession) -> bool:
    """The once-only notice that the check now asks LoonSec, cleared for good (only its migration sets it); True when
    this call cleared it."""
    pending = update(UpdateCheckState).where(UpdateCheckState.id == 1, UpdateCheckState.notice_pending.is_(True))
    cleared = (await db.execute(pending.values(notice_pending=False))).rowcount == 1
    await db.commit()
    return cleared
