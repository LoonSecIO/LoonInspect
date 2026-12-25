"""The audit trail: one JSONL file per tenant on the data volume, written by `audit()` for every action worth evidence.

It owns the record's shape, the file each tenant's records go to and its daily rotation, and `audit_repeated`. That
call writes a run of the same sign-in refusal as its first record plus one record with the count. It does not own the
application log (app.core.logging), the request context a record reads (app.core.context), or redaction
(app.core.redact). docs/auth-design.md §6.4 is its design.
"""

from __future__ import annotations

import atexit
import heapq
import itertools
import json
import logging
import os
import threading
from collections.abc import Hashable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.context import NO_CLIENT, Actor, ClientInfo, get_actor, get_client, get_request_id
from app.core.redact import redact

logger = logging.getLogger(__name__)

# Dedicated logger with propagate=False. Audit records are evidence with their own
# destination and retention — not a severity level of the application log, which gets
# sampled and dropped under pressure.
_audit = logging.getLogger("looninspect.audit")

# One logger, and one file, per tenant. Built on first use rather than at startup,
# because the set of tenants is data and can grow while the process is running.
_audit_loggers: dict[str, logging.Logger] = {}
_audit_lock = threading.Lock()

# Where records that belong to no tenant go: startup, the global catalog refresh, and
# any failed authentication that never got far enough to name one. A directory rather
# than the deployment root, so every audit file sits at the same depth and a log
# shipper can glob one level without special-casing this one.
SYSTEM_AUDIT_KEY = "system"


class AuditAction(StrEnum):
    """Namespaced so a SIEM can alert on a prefix (`auth.login.*`) rather than
    enumerating every action we might add later."""

    LOGIN_SUCCEEDED = "auth.login.succeeded"
    LOGIN_FAILED = "auth.login.failed"
    LOGIN_BLOCKED = "auth.login.blocked"
    # The sign-ins after the first one blocked while a lock on an (identifier, address) pair lasts: one record when
    # the lock ends, with how many there were (`repeated`) and between when, rather than one record each.
    LOGIN_BLOCKED_REPEATED = "auth.login.blocked.repeated"
    LOGOUT = "auth.logout"
    MFA_ENROLLED = "auth.mfa.enrolled"
    MFA_CHALLENGE_FAILED = "auth.mfa.challenge.failed"
    # Too many refused codes for one account, from every address together: its second step is
    # locked for an hour. In the account's tenant trail, unlike the failures before it.
    MFA_LOCKED = "auth.mfa.locked"
    MFA_RECOVERY_CODE_USED = "auth.mfa.recovery-code.used"
    MFA_RECOVERY_CODES_REGENERATED = "auth.mfa.recovery-codes.regenerated"
    # The actor is the administrator; the target, the account whose second factor went (#653).
    MFA_REMOVED = "auth.mfa.removed"
    # Passkeys (#955): one added; one removed by its owner, or every one by an administrator, who is
    # then the actor and the account the target; and a passkey sign-in refused, with the refusal's reason.
    PASSKEY_ADDED = "auth.passkey.added"
    PASSKEY_REMOVED = "auth.passkey.removed"
    PASSKEY_REFUSED = "auth.passkey.refused"
    # The same refusal again, for the same reason and naming no account, in the minute after one was written: one
    # record when the minute is up, with how many there were (`repeated`) and between when.
    PASSKEY_REFUSED_REPEATED = "auth.passkey.refused.repeated"
    # A switch lands in two trails, the tenant left and the tenant entered (#36).
    TENANT_SWITCHED = "auth.tenant.switched"
    SETUP_COMPLETED = "auth.setup.completed"
    SETUP_REJECTED = "auth.setup.rejected"

    AUTHZ_DENIED = "authz.denied"

    CONNECTION_CREATED = "connection.created"
    CONNECTION_UPDATED = "connection.updated"
    CONNECTION_DELETED = "connection.deleted"
    CONNECTION_RETIRED = "connection.retired"
    CONNECTION_RECONNECTED = "connection.reconnected"
    CONNECTION_CREDENTIALS_UPDATED = "connection.credentials.updated"
    CONNECTION_TESTED = "connection.tested"
    CONNECTION_SYNC_TRIGGERED = "connection.sync.triggered"
    DEVICE_EXPORTED = "device.exported"
    DEVICE_REFRESH_REQUESTED = "device.refresh.requested"
    CONNECTION_RE_EMIT_TRIGGERED = "connection.re-emit.triggered"

    COLLECTION_CREATED = "collection.created"
    COLLECTION_UPDATED = "collection.updated"
    COLLECTION_DELETED = "collection.deleted"
    COLLECTION_RUN_TRIGGERED = "collection.run.triggered"

    EA_CHARTABILITY_UPDATED = "extension-attribute.chartability-updated"
    CHANGE_POLICY_UPDATED = "change-policy.updated"
    PATCHING_POLICY_UPDATED = "patching-policy.updated"
    # Who must hold a second factor (#653), before and after.
    MFA_POLICY_CHANGED = "settings.mfa_policy.changed"

    FEATURE_FLAG_UPDATED = "feature-flag.updated"
    # A person's check of Fleet's maintained-apps catalogue (#794), with what it found. The
    # daily check is the scheduler's and is in the container log, not here.
    FLEET_CATALOG_CHECKED = "fleet-catalog.checked"
    # A person's read of one title's version history from Fleet's commits (#838). The
    # background reads are the scheduler's and are in the container log, not here.
    FLEET_CATALOG_HISTORY_READ = "fleet-catalog.history.read"
    # The once-only notice that the update check now asks LoonSec (#819), dismissed for every
    # administrator; `cleared` is false when it already was.
    UPDATE_NOTICE_DISMISSED = "update-check.notice.dismissed"

    INTELLIGENCE_ACTIVATED = "intelligence.activated"
    INTELLIGENCE_ROTATED = "intelligence.credential.rotated"
    INTELLIGENCE_DISCONNECTED = "intelligence.disconnected"

    SHARING_SETTINGS_UPDATED = "sharing.settings.updated"
    # The AI test box (#319): who sent a prompt where, and how it went. Never the
    # prompt, never the key.
    AI_TEST_SENT = "ai.test.sent"
    AI_MODELS_LISTED = "ai.models.listed"
    AI_APPLE_REQUIREMENTS_CHECKED = "ai.apple-requirements.checked"
    # A Settings > AI card's Save, and its removal: which provider, where, which model,
    # whether a key is stored. Never the key.
    AI_CONFIG_SAVED = "ai.config.saved"
    AI_CONFIG_REMOVED = "ai.config.removed"
    # The Changes Prompt bar: which provider was asked, how it went and how long it took.
    # Never the question, never the reply (docs/ai-threat-model.md, F5).
    AI_CHANGES_PROMPT = "ai.changes-prompt.sent"
    # The Vulnerabilities page's AI lever (#534), the same three facts about slot 2.
    AI_VULNERABILITIES_PROMPT = "ai.vulnerabilities-prompt.sent"
    AI_EXCLUSION_RANKING = "ai.exclusion-ranking.sent"
    # A patching rule drafted from the stated policy. The draft is never saved; confirming
    # one is `patching-policy.updated`.
    AI_PATCH_POLICY_RULES = "ai.patch-policy-rules.sent"
    # The migration report's AI briefing (#910): which highlights a provider chose, or why none. Never the counts.
    AI_FLEET_CATALOG_BRIEFING = "ai.fleet-catalog-briefing.sent"
    SHARING_UUID_RESET = "sharing.uuid.reset"
    # An administrator's Send now (#408): data left the box because a person asked, not
    # because the schedule came round, so it is on the trail beside the tier it sent under.
    SHARING_EXCHANGE_SENT = "sharing.exchange.sent"
    # A title promoted or withdrawn (#793): an administrator's decision that an application's
    # name and bundle ID leave in plain text with each exchange, so it is on the trail with the
    # title it named.
    SHARING_PROMOTION_ADDED = "sharing.promotion.added"
    SHARING_PROMOTION_REMOVED = "sharing.promotion.removed"
    # Request coverage / Report an incorrect match (#623): a case sent (once, by the click that made it),
    # withdrawn, or sent although the data-sharing exclusions hold its app back. Never the case key.
    SUBMISSION_SENT = "submission.sent"
    SUBMISSION_WITHDRAWN = "submission.withdrawn"
    SUBMISSION_EXCLUDED_OVERRIDE = "submission.excluded-override"

    TOKEN_CREATED = "token.created"
    TOKEN_REVOKED = "token.revoked"
    MCP_ACCESS_CHANGED = "mcp.access.changed"
    MCP_TOOL_CALLED = "mcp.tool.called"
    # An agent's run began to read as the person who asked (#1169): the run, the permissions it may
    # use at most and when it stops. Written before its first read. The reads it then makes carry an
    # `agent_run` actor with the run's id, on a refusal's record and on each log line from the moment
    # the run's grant is found live. A request naming a run that is not in progress has none to carry.
    AGENT_RUN_STARTED = "agent.run.started"
    # The run is over: `outcome` is its outcome word, beside the run's id and how many model and tool
    # calls it made. Written once for every start record, by the account that asked; for a standing
    # order's run, as its start is, by the system for the organization, naming the order and its author.
    AGENT_RUN_ENDED = "agent.run.ended"
    # A standing order (#1169): kept from an answered run, given another 30 days by its author,
    # stopped by an administrator, and deleted by its author. The target is the order's id. Beside it
    # are ids and words only: the run it was kept from, when it expires and the names of its read
    # permissions; for a stop, the reason word and the author's email as an actor's label holds one;
    # for a delete, nothing. Never the question or a value. Written once the write has committed, and
    # a refusal writes none.
    AGENT_ORDER_CREATED = "agent.order.created"
    AGENT_ORDER_RENEWED = "agent.order.renewed"
    AGENT_ORDER_STOPPED = "agent.order.stopped"
    AGENT_ORDER_DELETED = "agent.order.deleted"
    # The worker paused a standing order (#1169): its third run in a row with no checked answer, or a
    # refusal of its run's grant that only its author can put right. Written by the system for the
    # organization, once the pause has committed, and only by the write that paused it. The target is
    # the order's id; beside it the reason word, the author's account id and the run's id: the run
    # that missed, or the one whose grant was refused, which never started.
    AGENT_ORDER_PAUSED = "agent.order.paused"

    ACCOUNT_CREATED = "account.created"
    ACCOUNT_UPDATED = "account.updated"
    ACCOUNT_DISABLED = "account.disabled"
    ACCOUNT_ENABLED = "account.enabled"
    ACCOUNT_ROLES_CHANGED = "account.roles.changed"
    PASSWORD_CHANGED = "account.password.changed"
    PASSWORD_RESET = "account.password.reset"

    DESTINATION_CREATED = "destination.created"
    DESTINATION_UPDATED = "destination.updated"
    DESTINATION_DELETED = "destination.deleted"
    # An operator returned a destination's dead letters to the queue (#91): a write
    # whose effect is egress of tenant data, so it is on the trail beside the delete.
    DESTINATION_REDRIVEN = "destination.redriven"
    DELIVERY_DEAD_LETTERED = "destination.delivery.dead_lettered"


class _SecureTimedRotatingFileHandler(TimedRotatingFileHandler):
    """Forces 0600 on the audit file, including the ones rotation creates.

    The data volume is meant to be mountable by a log shipper; that shouldn't make the
    audit trail readable by everything else sharing the volume.
    """

    def _open(self):
        stream = super()._open()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            logger.warning(
                "could not restrict audit file permissions",
                extra={"path": self.baseFilename},
            )
        return stream


def audit_path_for(tenant_key: str) -> Path:
    """Where one tenant's audit file lives.

    `audit_log_path` is a template rather than a literal path: the tenant is inserted
    as a directory above the filename, so ./data/audit/audit.jsonl becomes
    ./data/audit/<tenant-id>/audit.jsonl. Splitting by directory rather than by
    filename means a tenant's whole trail — current file and every rotated one — can be
    shipped, exported, or handed over by naming one path.

    The tenant id and not the slug: a slug can be renamed, and an audit trail that
    moves directories when someone edits a display name is not evidence.
    """
    template = Path(settings.audit_log_path)
    return template.parent / tenant_key / template.name


def _build_audit_logger(tenant_key: str) -> logging.Logger:
    path = audit_path_for(tenant_key)

    # Created here because the directory isn't in the image and the data volume mounts
    # empty — without this the first boot dies on a missing path, and it presents as a
    # Docker problem rather than an application one. 0700 so the per-tenant directory
    # is no more readable than the file it holds.
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    handler = _SecureTimedRotatingFileHandler(
        filename=str(path),
        when="midnight",
        utc=True,
        # retention-clock: audit-log — named in README.md and KNOWN_ISSUES.md §1; check-readme-claims.sh reads this token.
        # backupCount *is* the retention policy: the handler drops the oldest file on
        # each rotation, so N daily files is a rolling N-day window with no cron job,
        # no cleanup task, and nothing to forget.
        backupCount=settings.audit_retention_days,
        encoding="utf-8",
    )
    # The payload is already JSON by the time it reaches here; re-encoding it would
    # only nest it inside another envelope.
    handler.setFormatter(logging.Formatter("%(message)s"))

    tenant_logger = logging.getLogger(f"{_audit.name}.{tenant_key}")
    tenant_logger.handlers = [handler]
    tenant_logger.setLevel(logging.INFO)
    # Without this a record would also travel up to the parent audit logger, and every
    # tenant's events would land in a shared file as well as their own — which is the
    # thing this split exists to prevent.
    tenant_logger.propagate = False

    logger.info(
        "audit log configured",
        extra={
            "tenant": tenant_key,
            "path": str(path),
            "retention_days": settings.audit_retention_days,
        },
    )
    return tenant_logger


def _audit_logger(tenant_key: str) -> logging.Logger:
    existing = _audit_loggers.get(tenant_key)
    if existing is not None:
        return existing

    with _audit_lock:
        # Re-checked under the lock: two concurrent requests for a tenant seen for the
        # first time both miss above, and two handlers on one file would double-write
        # and fight over rotation.
        existing = _audit_loggers.get(tenant_key)
        if existing is None:
            existing = _build_audit_logger(tenant_key)
            _audit_loggers[tenant_key] = existing
        return existing


def configure_audit_logging() -> None:
    """Prepare audit logging. Called at startup, before anything can emit an event.

    Per-tenant loggers are built on demand, so the only thing set up eagerly is the
    system one — which doubles as the check that the configured path is writable at
    all. Discovering that at the first audit write instead would mean discovering it
    from the one log line that says an audit write failed.

    Idempotent: called twice at startup (see the note in app.main.lifespan), and the
    old handlers are closed rather than leaked.
    """
    with _audit_lock:
        for tenant_logger in _audit_loggers.values():
            for handler in tenant_logger.handlers:
                handler.close()
            tenant_logger.handlers = []
        _audit_loggers.clear()

    _audit.setLevel(logging.INFO)
    _audit.propagate = False

    _audit_logger(SYSTEM_AUDIT_KEY)


def audit(
    action: AuditAction | str,
    *,
    outcome: str = "success",
    target_type: str | None = None,
    target_id: str | int | None = None,
    actor: Actor | None = None,
    **metadata: Any,
) -> None:
    """Append one audit event.

    Actor, tenant, request id, IP, and user agent come from the request context, so
    call sites only supply what's specific to the action. `actor` is an override for
    the one case the context can't cover: a login, where the principal isn't
    established until the event being recorded has already succeeded — and which is
    also why the tenant is read off the actor rather than from context, so that
    override carries it too.

    Any run of refusals (`audit_repeated`, below) whose time is up is written first.
    """
    _write_runs_due()
    _write(
        action,
        outcome=outcome,
        target_type=target_type,
        target_id=target_id,
        actor=actor or get_actor(),
        client=get_client(),
        request_id=get_request_id(),
        metadata=metadata,
    )


def _write(
    action: AuditAction | str,
    *,
    outcome: str,
    target_type: str | None,
    target_id: str | int | None,
    actor: Actor,
    client: ClientInfo,
    request_id: str | None,
    metadata: dict[str, Any],
) -> None:
    tenant_key = str(actor.tenant_id) if actor.tenant_id is not None else SYSTEM_AUDIT_KEY

    payload = {
        "occurred_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "action": str(action),
        "outcome": outcome,
        # Written into the record as well as deciding the file. The file answers
        # "whose trail is this" for anyone holding it; the field answers the same
        # question for a SIEM that has already merged every tenant's events into one
        # index, which is the normal end state.
        "tenant_id": str(actor.tenant_id) if actor.tenant_id is not None else None,
        "actor_type": actor.type,
        "actor_id": actor.id,
        # Captured at the moment of the action rather than resolved on read: a rename,
        # or an IdP rewriting an email during a domain migration, must not retroactively
        # change who a past action appears to have been.
        "actor_label": actor.label,
        "target_type": target_type,
        "target_id": str(target_id) if target_id is not None else None,
        "request_id": request_id,
        "ip": client.ip,
        "user_agent": client.user_agent,
        # Redacted even though call sites are expected to pass only safe fields — this
        # file is plaintext on a shared volume, and a credential reaching it would be a
        # real incident rather than a cosmetic bug.
        "metadata": redact(metadata),
    }

    try:
        _audit_logger(tenant_key).info(json.dumps(payload, default=str))
    except Exception:
        # An audit write must never take down the action it was recording. Failing loud
        # in the application log is the right trade here; refusing the request instead
        # would turn a full disk into a total outage.
        logger.exception("audit write failed", extra={"audit_action": str(action)})


# --- a run of the same refusal ------------------------------------------------------------
#
# `audit_repeated` is the audit write for a sign-in refusal that can be sent again at once, as
# often as the sender likes: a passkey answer refused before any account is known, and a
# password sign-in refused while its (identifier, address) pair is locked. The first of a run
# is written as `audit` writes any record. The same refusal again a moment later adds only
# that it happened again, so the rest are counted, and when the run's time is up one
# `<action>.repeated` record says how many there were. The count is kept in this process (one
# worker, `serve.py`). A run whose time is up is written at the next audit write, and every
# run still held is written when the process exits.

# How long a run lasts when its caller names no end: the first record, then at most one
# more for every minute the same refusal keeps coming.
REPEATS_HELD_FOR = timedelta(minutes=1)
# The most runs held at once. A refusal that would start one more joins a run of its
# action alone, for REPEATS_HELD_FOR, whose closing record names no key.
MAX_HELD_RUNS = 1000
_SEVERAL_KEYS = object()


@dataclass
class _Run:
    """A run's first record's fields, and what was counted after it: how many, when the
    first and the last came, and the last one's metadata, request id and client."""

    action: str
    outcome: str
    target_type: str | None
    target_id: str | int | None
    actor: Actor
    until: datetime
    several_keys: bool = False
    count: int = 0
    first_at: datetime | None = None
    last_at: datetime | None = None
    address: str | None = None
    several_addresses: bool = False
    client: ClientInfo = NO_CLIENT
    request_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


_runs: dict[tuple[str, Hashable], _Run] = {}
_runs_due: list[tuple[datetime, int, tuple[str, Hashable]]] = []
_runs_lock = threading.Lock()
_run_numbers = itertools.count()


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z") if moment else None


def _take_runs_due(now: datetime | None = None) -> list[_Run]:
    """Under `_runs_lock`: the runs whose time is up, out of the table, those with a count."""
    now = now or _now()
    done = []
    while _runs_due and _runs_due[0][0] <= now:
        _, _, key = heapq.heappop(_runs_due)
        run = _runs.pop(key, None)
        if run is not None and run.count:
            done.append(run)
    return done


def _write_run(run: _Run) -> None:
    """The `<action>.repeated` record that closes a run, with the last counted refusal's
    metadata plus how many came after the first record (`repeated`) and between when. Its
    address is theirs when they all came from one address, and null when they did not
    (`several_addresses`). Its user agent and request id are the last one's. A run of
    refusals past MAX_HELD_RUNS (`several_keys`) names no target and no metadata of theirs,
    since those differed."""
    closing = {} if run.several_keys else dict(run.metadata)
    closing.update(
        repeated=run.count,
        first_repeat_at=_iso(run.first_at),
        last_repeat_at=_iso(run.last_at),
        several_addresses=run.several_addresses,
        several_keys=run.several_keys,
    )
    _write(
        f"{run.action}.repeated",
        outcome=run.outcome,
        target_type=None if run.several_keys else run.target_type,
        target_id=None if run.several_keys else run.target_id,
        actor=run.actor,
        client=ClientInfo(ip=None if run.several_addresses else run.address, user_agent=run.client.user_agent),
        request_id=run.request_id,
        metadata=closing,
    )


def _write_runs_due() -> None:
    if not _runs_due:
        return
    with _runs_lock:
        done = _take_runs_due()
    for run in done:
        _write_run(run)


def audit_repeated(
    action: AuditAction | str,
    *,
    key: Hashable,
    until: datetime | None = None,
    outcome: str = "failure",
    target_type: str | None = None,
    target_id: str | int | None = None,
    actor: Actor | None = None,
    **metadata: Any,
) -> bool:
    """Append one audit event for a refusal that may come again at once, and say whether
    it was written now.

    The first of a run is written as `audit` writes any record, and the run lasts until
    `until` (REPEATS_HELD_FOR from now when it is None). The same action with the same
    `key` before then is counted, not written. When the run's time is up, one
    `<action>.repeated` record closes it if anything was counted (`_write_run`). A caller
    logs its own line only when this returns True, so its application log follows the run.
    """
    resolved = actor or get_actor()
    client = get_client()
    now = _now()
    run_key: tuple[str, Hashable] = (str(action), key)
    with _runs_lock:
        done = _take_runs_due(now)
        run = _runs.get(run_key)
        if run is None and len(_runs) >= MAX_HELD_RUNS:
            run_key, until = (str(action), _SEVERAL_KEYS), None
            run = _runs.get(run_key)
        first = run is None
        if first:
            end = max(until or now + REPEATS_HELD_FOR, now)
            _runs[run_key] = _Run(
                action=str(action),
                outcome=outcome,
                target_type=target_type,
                target_id=target_id,
                actor=resolved,
                until=end,
                several_keys=run_key[1] is _SEVERAL_KEYS,
            )
            heapq.heappush(_runs_due, (end, next(_run_numbers), run_key))
        else:
            if not run.count:
                run.first_at, run.address = now, client.ip
            elif client.ip != run.address:
                run.several_addresses = True
            run.count += 1
            run.last_at, run.client, run.request_id, run.metadata = now, client, get_request_id(), dict(metadata)
    for closed in done:
        _write_run(closed)
    if not first:
        return False
    _write(
        action,
        outcome=outcome,
        target_type=target_type,
        target_id=target_id,
        actor=resolved,
        client=client,
        request_id=get_request_id(),
        metadata=metadata,
    )
    return True


def write_held_runs() -> None:
    """Close every run now, its time up or not: at exit, so no count held is lost with the
    process."""
    with _runs_lock:
        held = [run for run in _runs.values() if run.count]
        _runs.clear()
        _runs_due.clear()
    for run in held:
        _write_run(run)


def forget_held_runs() -> None:
    """Drop every run without writing it. For tests, which each start with none held."""
    with _runs_lock:
        _runs.clear()
        _runs_due.clear()


atexit.register(write_held_runs)
