"""Select a private route for one Automatic job while holding the tenant's settings lock.

Eligibility belongs to the caller. This module sees only pre-approved destinations.
An expired worker lease is not evidence that the earlier call never left the process.
"""

from datetime import datetime, timedelta
from ipaddress import ip_address
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import or_, select

from app.ai import host_detect
from app.ai.providers import BUILTIN_APPLE
from app.core.ai_configs import list_configs
from app.core.ai_usage import queue_event
from app.core.auth import as_utc
from app.models.schema import InventorySummaryJob as Job
from app.summaries.evidence import digest

WAITING = "waiting_for_service"
# The same wait, while a service that could otherwise take the job is paused after an error.
PAUSED = "waiting_for_paused_service"
_TRANSIENT = ("overload", "timeout", "unreachable")
_REFUSAL_COOLDOWN = timedelta(seconds=30)
_MAX_COOLDOWNS = 1024
# Both drains share this process-local scheduling hint. Keep it independent
# of the job's provider, which can change immediately after a refusal.
_refused_until: dict[tuple[UUID, tuple[str, int]], datetime] = {}
_LONGEST_PAUSE = timedelta(minutes=5)
# A fresh job that tried every route and found none free ends the pass. Keep that observation
# for jobs behind it. A service may just be busy, so this says nothing about an outage.
_queue_wait: dict[UUID, datetime] = {}


def queue_waited(job, at):
    """Did a worker see this queue blocked during the job's lifetime, near the time in question?"""
    blocked = _queue_wait.get(job.tenant_id)
    return (
        blocked is not None
        and not job.attempts
        and not job.correlation.get("automaticRoute")
        and as_utc(job.created_at) <= blocked <= at < blocked + _REFUSAL_COOLDOWN
    )


class Fault(NamedTuple):
    """A service that answers but cannot do the work: until when it is left alone, and what it answered."""

    until: datetime
    pause: timedelta
    provider: str
    reason: str
    card: str


# The same kind of hint. By route, so an edited card starts afresh. Device history reads it too, in this
# same process, so that a queued summary can name the service and the error (`paused_service`).
_faulty: dict[tuple[UUID, str], Fault] = {}


class Replies(NamedTuple):
    """How a service has done lately, which decides whether it is worth passing over for the other one."""

    recent: tuple[bool, ...] = ()  # Whether each of its last ten calls gave a summary that was used.
    until: datetime | None = None  # Passed over until then.
    pause: timedelta = timedelta()


_replies: dict[tuple[UUID, str], Replies] = {}
# Ten in a row before a service is passed over. Any model has the odd reply rejected, and one that has half
# of them rejected gets ten in a row once in 1,024. A model that cannot do this work costs ten summaries
# before it is noticed. With fewer, two middling services finished less of a long queue than they do now.
_RECENT_CALLS = 10


def record_refusal(job, target, clock):
    """Only a confirmed refusal starts (or renews) the timer for this socket."""
    key = (job.tenant_id, target.address)
    _refused_until.pop(key, None)
    while _refused_until:
        oldest = next(iter(_refused_until))
        if len(_refused_until) < _MAX_COOLDOWNS and _refused_until[oldest] > clock:
            break
        del _refused_until[oldest]
    _refused_until[key] = clock + _REFUSAL_COOLDOWN


def record_fault(job, target, clock, reason):
    """Give no new job to a service that answered that it cannot do this work (`cannot_answer`). Returns the pause.

    Such an answer comes back in milliseconds and ends its job, so without a pause a misconfigured
    service would take every queued job while a healthy one is busy with one. Each repeat doubles
    the pause, because each try costs a summary. An answer ends it (`record_answer`).
    """
    key = (job.tenant_id, _route(target))
    last = _faulty.pop(key, None)
    pause = min(2 * last.pause, _LONGEST_PAUSE) if last else _REFUSAL_COOLDOWN
    while len(_faulty) >= _MAX_COOLDOWNS:
        del _faulty[next(iter(_faulty))]
    provider = target.provider.value
    _faulty[key] = Fault(clock + pause, pause, provider, reason, _card(provider, target.config))
    return pause


def record_answer(job, target):
    # A reservation alone proves nothing. An answer ends the previous queue-wide wait.
    _queue_wait.pop(job.tenant_id, None)
    _faulty.pop((job.tenant_id, _route(target)), None)


def _remember(job, target, used, **changes):
    key = (job.tenant_id, _route(target))
    last = _replies.pop(key, None) or Replies()
    while len(_replies) >= _MAX_COOLDOWNS:
        del _replies[next(iter(_replies))]
    _replies[key] = last._replace(recent=(*last.recent, used)[-_RECENT_CALLS:], **changes)


def record_no_reply(job, target):
    """A call that timed out or failed. It has its own retry rules, and it is no sign that the service does well."""
    _remember(job, target, False)


def record_accepted(job, target):
    _remember(job, target, True, until=None, pause=timedelta())


def record_rejection(job, target, clock):
    """Count a reply that failed validation. Returns the pause it starts, or None.

    A service that quickly returns unusable text takes the queue as surely as one that returns errors.
    Unlike an error, a rejected reply can be about one prompt, so it takes ten in a row, and the pause
    holds only while the other service does better (`choose_target`).
    """
    recent, until, pause = _replies.get((job.tenant_id, _route(target)), Replies())
    starts = len(recent) >= _RECENT_CALLS - 1 and not any(recent[1 - _RECENT_CALLS :]) and (until is None or clock >= until)
    if starts:
        pause = min(2 * pause, _LONGEST_PAUSE) if pause else _REFUSAL_COOLDOWN
        until = clock + pause
    _remember(job, target, False, until=until, pause=pause)
    return pause if starts else None


def _passed_over(job, target, clock):
    until = _replies.get((job.tenant_id, _route(target)), Replies()).until
    return until is not None and clock < until


def _does_better(job, target):
    """At least half of its last ten calls gave a summary that was used, or it has not finished one yet.

    Two services that both return poor text get more done together than either alone, so neither is
    passed over for the other.
    """
    recent = _replies.get((job.tenant_id, _route(target)), Replies()).recent
    return 2 * sum(recent) >= len(recent)


def paused(job, target, clock):
    fault = _faulty.get((job.tenant_id, _route(target)))
    return fault is not None and clock < fault.until


def own_service_only(job):
    """Whether this job can go back only to the service it was reserved for (`choose_target`)."""
    if not job.correlation.get("automaticRoute"):
        return False
    unsent = job.attempts and job.correlation.get("refusedAttempts") == job.attempts
    return not (unsent and len(job.correlation.get("refusedBy", ())) == 1)


async def paused_service(db, job, clock):
    """The service this queued job is waiting out, the latest to fail if there are two, or None.

    Only a card as it is saved now counts: a corrected or removed one must not be blamed for the rest
    of its pause. A retry that can only go back to its own service waits for no other.
    """
    own = job.correlation.get("automaticCard") if own_service_only(job) else None
    faults = [f for (tenant, _), f in reversed(_faulty.items()) if tenant == job.tenant_id and clock < f.until]
    if own:
        faults = [fault for fault in faults if fault.card == own]
    if not faults:
        return None
    saved = {_card(config.provider, config) for config in await list_configs(db)}
    return next((fault for fault in faults if fault.card in saved), None)


def _cooling(job, target, clock):
    if paused(job, target, clock):
        return True
    key = (job.tenant_id, target.address)
    until = _refused_until.get(key)
    if until is None:
        return False
    if clock < until:
        return True
    del _refused_until[key]
    return False


def cannot_answer(exc):
    """An error answer other than a rate limit: a wrong key, path, option or API, or a fault of its own.

    A 400 can also be about one prompt. That costs a single short pause, which the next answer ends.
    """
    return exc.kind in ("http_status", "malformed") and exc.status != 429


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


async def _can_be_tried(target):
    # A stopped loopback server on the Mac fails account proof before connecting, so it never enters
    # the transport retry cooldown. The adapter still checks again at the wire.
    if target.base == BUILTIN_APPLE:  # The signed helper has no socket.
        return True
    address, port = target.address
    local = host_detect.is_native_mac_app() and ip_address(address).is_loopback
    return not local or await host_detect.listening_in_this_account(address, port)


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
        if unsent:
            # A service that has not refused this job is worth waiting for while it is busy. Trying the
            # stopped one again would only use up the remaining attempts. With its own card gone, any
            # service that qualifies may still take it.
            refused_by = job.correlation.get("refusedBy", ())
            untried = [target for target in targets if target.provider.value not in refused_by]
            targets = [target for target in untried if not _cooling(job, target, clock)] or pinned or targets
        elif pinned:
            targets = pinned
        else:
            raise RouteChanged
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
    targets = [target for target in targets if not _cooling(job, target, clock)]
    others = [target for target in targets if not _passed_over(job, target, clock)]
    if len(others) < len(targets) and any([_does_better(job, t) and await _can_be_tried(t) for t in others]):
        targets = others  # Busy or not, a service whose replies are used is worth waiting for.
    for target in targets:
        if target.provider.value not in busy and await _can_be_tried(target):
            return target
    return None


async def defer_job(db, job, clock, targets=()):
    """Leave attempts and source deadline intact. Count one wait per transition.

    `targets` are the services the job could have used. If one is paused, the wait says so: an
    administrator told only that every service is busy would never look for a rejected key.
    """
    if job.automatic and not job.attempts and not job.correlation.get("automaticRoute"):
        _queue_wait.pop(job.tenant_id, None)
        while len(_queue_wait) >= _MAX_COOLDOWNS:
            del _queue_wait[next(iter(_queue_wait))]
        _queue_wait[job.tenant_id] = clock
    job.status = "pending"
    job.next_attempt_at = min(as_utc(job.expires_at), clock + timedelta(seconds=5))
    waiting, job.reason = job.reason in (WAITING, PAUSED), PAUSED if any(paused(job, t, clock) for t in targets) else WAITING
    if not waiting:
        await queue_event(db, job.provider, "waiting", clock, work_id=job.id, reason=job.reason, deadline_at=job.expires_at)
    await db.commit()
