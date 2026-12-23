"""Select a private route for one Automatic job while holding the tenant's settings lock.

Eligibility belongs to the caller. This module sees only pre-approved destinations.
An expired worker lease is not evidence that the earlier call never left the process.
"""

from datetime import datetime, timedelta
from ipaddress import ip_address
from uuid import UUID

from sqlalchemy import or_, select

from app.ai import host_detect
from app.core.ai_usage import queue_event
from app.core.auth import as_utc
from app.models.schema import InventorySummaryJob as Job
from app.summaries.evidence import digest

WAITING = "waiting_for_service"
_TRANSIENT = ("overload", "timeout", "unreachable")
_REFUSAL_COOLDOWN = timedelta(seconds=30)
_MAX_COOLDOWNS = 1024
# Both drains share this process-local scheduling hint. Keep it independent
# of the job's provider, which can change immediately after a refusal.
_refused_until: dict[tuple[UUID, tuple[str, int]], datetime] = {}


def record_refusal(job, target, clock):
    """Give no new job to this socket for 30 seconds.

    For a confirmed connection refusal, and for an answer that says the service cannot do this
    work at all (`cannot_answer`). Either comes back in milliseconds, so without a pause a stopped
    or misconfigured service would take every queued job while a healthy one is busy with one.
    """
    key = (job.tenant_id, target.address)
    _refused_until.pop(key, None)
    while _refused_until:
        oldest = next(iter(_refused_until))
        if len(_refused_until) < _MAX_COOLDOWNS and _refused_until[oldest] > clock:
            break
        del _refused_until[oldest]
    _refused_until[key] = clock + _REFUSAL_COOLDOWN


def _cooling(job, target, clock):
    key = (job.tenant_id, target.address)
    until = _refused_until.get(key)
    if until is None:
        return False
    if clock < until:
        return True
    del _refused_until[key]
    return False


def cannot_answer(exc):
    """The service, not this prompt, is at fault: a wrong key, path or API, or an error of its own."""
    return exc.kind == "malformed" or (exc.kind == "http_status" and exc.status not in (400, 413, 422, 429))


class RouteChanged(Exception):
    """The original service can no longer receive this job."""


def _route(target):
    # Keep a retry on the exact card revision and socket without writing either
    # the endpoint or a credential into correlation or the event envelope.
    config = target.config
    return digest([target.provider.value, str(config.service_id), str(config.updated_at), target.base, target.address])


def _card(provider, config):
    return digest([str(provider), str(config.service_id), str(config.updated_at)])


def on_same_card(job, config):
    """Whether the job is pinned to this saved card, unedited, whatever its name resolves to now."""
    return job.correlation.get("automaticCard") == _card(config.provider, config)


def pin_target(job, target):
    """Persist with the processing lease before any network call."""
    job.provider = target.provider.value
    card = _card(target.provider.value, target.config)
    job.correlation = {**job.correlation, "automaticRoute": _route(target), "automaticCard": card}
    job.reason = None


def still_eligible(job, targets):
    """Recheck after waiting for a wire slot and again before publication."""
    route = job.correlation.get("automaticRoute")
    return any(job.provider == target.provider.value and _route(target) == route for target in targets)


async def choose_target(db, job, targets, clock, *, refused=None, unsent=False):
    """Return a free route or None. Only a proven pre-send refusal releases a pin.

    `unsent` says that every attempt so far was such a refusal, so no service has seen this job.

    A transport failure puts *that service* on the job's existing retry timer.
    The second drain can take a different job to another service in parallel.
    The caller checks expiry and policy before selection and commits the lease
    before releasing the lock, so another worker sees this reservation.
    """
    route = job.correlation.get("automaticRoute")
    if refused is not None:
        # Neither a new address on the same card nor an alias of the same
        # socket counts as another service.
        targets = [t for t in targets if t.provider != refused.provider and t.address != refused.address]
    elif route or job.attempts or job.status == "processing":
        pinned = [target for target in targets if target.provider.value == job.provider and _route(target) == route]
        if not pinned:
            raise RouteChanged
        # A service that has not refused this job is worth waiting for while it is busy. Trying the
        # stopped one again would only use up the remaining attempts.
        refused_by = job.correlation.get("refusedBy", ())
        others = [t for t in targets if unsent and t.provider.value not in refused_by and not _cooling(job, t, clock)]
        targets = others or pinned
    if not targets:
        return None
    busy = set(
        await db.scalars(
            select(Job.provider).where(
                Job.id != job.id,
                Job.next_attempt_at > clock,
                or_(Job.status == "processing", (Job.status == "pending") & Job.reason.in_(_TRANSIENT)),
            )
        )
    )
    for target in targets:
        if target.provider.value in busy or _cooling(job, target, clock):
            continue
        # A stopped loopback server on the Mac fails account proof before
        # connecting, so it never enters the transport retry cooldown. Skip it
        # before pinning new work. The adapter still checks again at the wire.
        address, port = target.address
        local = host_detect.is_native_mac_app() and ip_address(address).is_loopback
        if local and not await host_detect.listening_in_this_account(address, port):
            continue
        return target
    return None


async def defer_job(db, job, clock):
    """Leave attempts and source deadline intact. Count one wait per transition."""
    job.status = "pending"
    job.next_attempt_at = min(as_utc(job.expires_at), clock + timedelta(seconds=5))
    if job.reason != WAITING:
        job.reason = WAITING
        await queue_event(db, job.provider, "waiting", clock, work_id=job.id, reason=WAITING, deadline_at=job.expires_at)
    await db.commit()
