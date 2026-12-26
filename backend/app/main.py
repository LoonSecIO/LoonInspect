"""The process: the FastAPI app, what runs at startup, what runs on a timer, what wraps a request.

Assembly, not behaviour. The lifespan applies migrations, bootstraps tenants and loads the
vulnerability library before the first request is served; the scheduler declares the ticks — sign-in,
collections, patch sync, sharing exchange, outbox, session and run cleanup — whose work lives in
app.core and app.mdm. Middleware order is decided here and is load-bearing, and so is the global
`Depends(authenticate)` that makes the API default-deny: a router mounted below inherits it, and
opening a route up means editing the allowlist in app.core.auth. Route logic is app.api.*, the
schedule arithmetic app.core.scheduling, and the headers, request context and logging
app.core.middleware.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from email.utils import parsedate
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.routing import Route

from app.agent import orders as agent_orders
from app.agent import runs as agent_runs
from app.agent import worker as order_worker
from app.alerts.service import purge_closed_alerts
from app.api.accounts import router as accounts_router
from app.api.agent import Refused as AgentRefused
from app.api.agent import refusal_response as agent_refusal_response
from app.api.agent import router as agent_router
from app.api.agent_orders import Refused as AgentOrderRefused
from app.api.agent_orders import refusal_response as agent_order_refusal_response
from app.api.agent_orders import router as agent_orders_router
from app.api.ai import router as ai_router
from app.api.alerts import router as alerts_router
from app.api.application_patch_plans import router as application_patch_plans_router
from app.api.applications import router as applications_router
from app.api.attributes import router as attributes_router
from app.api.auth import router as auth_router
from app.api.catalog import router as catalog_router
from app.api.changes import router as changes_router
from app.api.changes_prompt import router as changes_prompt_router
from app.api.collections import router as collections_router
from app.api.connections import router as connections_router
from app.api.destinations import router as destinations_router
from app.api.device_history import router as device_history_router
from app.api.devices import router as devices_router
from app.api.evidence import router as evidence_router
from app.api.exclusion_ranking import router as exclusion_ranking_router
from app.api.explain import router as explain_router
from app.api.feature_flags import router as feature_flags_router
from app.api.fleet_briefing import router as fleet_briefing_router
from app.api.fleet_catalog import router as fleet_catalog_router
from app.api.fleet_migration import router as fleet_migration_router
from app.api.groups import router as groups_router
from app.api.intelligence import router as intelligence_router
from app.api.inventory_summaries import router as inventory_summaries_router
from app.api.jamf_patch import router as jamf_patch_router
from app.api.mcp import router as mcp_router
from app.api.mfa import router as mfa_router
from app.api.os_posture import router as os_posture_router
from app.api.outbox import router as outbox_router
from app.api.passkeys import router as passkeys_router
from app.api.patch_policy import router as patch_policy_router
from app.api.patch_policy_rules import router as patch_policy_rules_router
from app.api.posture import router as posture_router
from app.api.promotions import router as promotions_router
from app.api.routes import router as api_router
from app.api.runs import router as runs_router
from app.api.settings import router as settings_router
from app.api.shell import router as shell_router
from app.api.smart_groups import router as smart_groups_router
from app.api.submissions import router as submissions_router
from app.api.system import router as system_router
from app.api.tokens import router as tokens_router
from app.api.vulnerabilities import router as vulnerabilities_router
from app.api.vulnerabilities_prompt import router as vulnerabilities_prompt_router
from app.api.webhooks import router as webhooks_router
from app.catalog.index import rebuild_index
from app.catalog.service import refresh_tenant
from app.changes.retention import purge_changes
from app.core import work_hold
from app.core.audit import configure_audit_logging
from app.core.auth import authenticate, public_page
from app.core.bootstrap import bootstrap_accounts, bootstrap_tenants, migrate_legacy_siem_webhook
from app.core.config import settings
from app.core.context import SYSTEM, reset_actor, set_actor
from app.core.crypto import StoredValueUnreadable, validate_encryption_key
from app.core.database import init_db, unscoped_session
from app.core.diagnostics import database_error_message
from app.core.fleet_catalog import tick as fleet_catalog_check
from app.core.fleet_history import run_worker as fleet_history_worker
from app.core.logging import configure_logging
from app.core.middleware import (
    RequestBodyLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
    content_security_policy_mode,
)
from app.core.outbox import PURGE_HOUR, PURGE_MINUTE, deliver_pending, fan_out_pending, outbox_tick_lock, purge_delivered_events
from app.core.patch_policy_feed import load_feed_file as load_patch_policy_feed_file
from app.core.rekey import rekey_stored_values
from app.core.runs import AcquisitionBusy, NewRunsHeld, ends_at_stop, purge_runs, stop_held_runs
from app.core.sharing import deliver_corpus, exchange_due, exchange_lock, run_exchange
from app.core.submissions import forget_closed
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.core.tenant_jobs import operational_tenant_ids, tenant_job
from app.core.update_check import startup_line as update_check_line
from app.core.update_check import tick as update_check
from app.core.vuln_library import refresh_from_db
from app.core.vuln_selection import CorpusSelectionRefused
from app.mcp.server import MCPRuntime
from app.mdm.collections import tick_tenant
from app.mdm.concurrency import IngestBusy
from app.mdm.credentials import CredentialUnusable
from app.mdm.factory import keep_sign_in
from app.mdm.jamf.sign_in import MODE_NO_CACHE, MODE_PERPETUAL, SIGN_INS
from app.mdm.patch.jamf_catalog import JamfPatchCatalogUnconfigured, JamfPatchCatalogUnreachable, sync_catalog
from app.models.schema import MdmConnection, UserSession
from app.summaries.diagnostics import safe_exception
from app.summaries.service import run_worker as inventory_summary_worker

# Before anything else in the process emits a line, so migration output and startup
# failures are formatted the same way as request logs rather than escaping as plain
# text from whatever logger got there first.
configure_logging()

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone=settings.sync_timezone)


async def sign_in_tick() -> None:
    """Keep each Jamf connection's held sign-in in step with its row (#412).

    Starts the Perpetual cache renewals — at startup, and within a minute of a connection
    being switched to it, so its first webhook finds a token ready — and retires what a
    connection no longer needs: deleted, deactivated, or switched to No cache. Cache and
    hold asks nothing of this tick; a run builds that sign-in when it first needs one.
    The API retires a held sign-in the moment its connection's settings change; this is
    the sweep that catches everything else, and the one that starts renewals at boot.
    """
    for tenant_id in await operational_tenant_ids():
        keep: set[int] = set()
        async with tenant_job(tenant_id) as db:
            # Jamf's sign-in only: an Addigy token is sent with each request, so there is nothing to hold.
            jamf = select(MdmConnection).where(MdmConnection.is_active.is_(True), MdmConnection.provider == "jamf")
            connections = (await db.execute(jamf)).scalars().all()
            for connection in connections:
                if connection.token_cache_mode == MODE_NO_CACHE:
                    continue
                keep.add(connection.id)
                if connection.token_cache_mode != MODE_PERPETUAL:
                    continue
                try:
                    keep_sign_in(connection)
                except CredentialUnusable as exc:
                    # Nothing can be sent with what is saved. The sentence is the whole diagnosis, as it is on a run.
                    logger.warning(
                        "perpetual cache could not hold this connection's Jamf Pro sign-in: %s",
                        exc,
                        extra={"tenant_id": str(tenant_id), "connection_id": connection.id},
                    )
                except Exception:
                    # Credentials this container cannot read are every run's problem too,
                    # and the run log says so; the renewal simply has nothing to renew.
                    logger.warning(
                        "perpetual cache could not hold this connection's Jamf Pro sign-in; "
                        "its stored credentials could not be read",
                        extra={"tenant_id": str(tenant_id), "connection_id": connection.id},
                        exc_info=True,
                    )
        await SIGN_INS.retire_absent(str(tenant_id), keep)


@ends_at_stop
async def collections_tick() -> None:
    """The minute tick that replaced the single nightly cron (#27, docs/ingest-scheduling.md
    §5): ask the database which collections are due, claim each with a conditional
    UPDATE, run it. Schedule changes are ordinary row writes; no live scheduler state,
    identical behaviour on one process or six. Runs sequentially within a tick, and
    APScheduler's max_instances=1 keeps ticks from overlapping, so a long sweep simply
    delays the next tick rather than doubling up. A tick the process's stop cancels mid-sweep
    ends there; the stop closes its run as interrupted (`ends_at_stop`, #1089).
    """
    if work_hold.held():  # a managed update of the Mac app is waiting (#1116); what is due stays due
        return
    for tenant_id in await operational_tenant_ids():
        async with tenant_job(tenant_id) as db:
            try:
                results = await tick_tenant(db)
            except Exception:
                logger.exception("collections tick failed", extra={"tenant_id": str(tenant_id)})
                continue
        if results:
            logger.info(
                "collections tick ran",
                extra={
                    "tenant_id": str(tenant_id),
                    "ran": len(results),
                    "failed": sum(1 for r in results if not r.ok),
                    "devices": sum(r.device_count for r in results),
                },
            )


async def hourly_jamf_patch_sync() -> None:
    # The one job with no tenant: the Jamf patch catalog is the global app corpus,
    # deliberately outside tenancy because it carries no customer data and no
    # per-tenant credentials. An unscoped session can reach it and nothing else.
    actor_token = set_actor(SYSTEM)
    try:
        async with unscoped_session() as db:
            await sync_catalog(db)
            await rebuild_index(db)
        logger.info("jamf patch catalog synced")
        # Then every tenant's app catalog against the catalog that just moved — rows judged
        # against an older catalog are re-judged; a sync that changed nothing costs nothing.
        #
        # `tenant_job` rather than a bare `session_for_tenant` (#381). This half is a
        # per-tenant job and now reads a per-tenant *consent* row — the data-sharing tier
        # that decides whether the corpus answers for this tenant at all — and that gate
        # reads the acting tenant from context, not from the session's RLS scope. Without
        # the binding it would answer `off` for everyone and the hourly pass would erase
        # vulnerability answers the sweep had just written. It also closes the attribution
        # drift `app.core.context.system_actor_for` names: the refresh's audit label now
        # says whose data it touched.
        for tenant_id in await operational_tenant_ids():
            async with tenant_job(tenant_id) as db:
                judged = await refresh_tenant(db)
                await db.commit()
            if judged:
                logger.info("app catalog refreshed", extra={"tenant_id": str(tenant_id), "rows": judged})
    except (JamfPatchCatalogUnconfigured, JamfPatchCatalogUnreachable) as exc:
        # The two ways this job fails for a reason that is not ours — an address that is
        # not an address, and a server this container cannot read — and the container log
        # is the only surface it has. One sentence at ERROR with no traceback, so
        # `docker compose logs app` reads the line that names the setting, or the host and
        # what to check, instead of a stack that names httpx (docs/diagnosability.md rule
        # 3). Nothing was written: the catalog the container already had still answers,
        # and the next tick tries again.
        logger.error(str(exc))
    finally:
        reset_actor(actor_token)


async def read_patch_policy_feed_file(db: AsyncSession) -> None:
    """`PATCH_POLICY_FEED_FILE`, at startup and from the exchange tick (#614), never raising.

    `load_feed_file` words every refusal and records it, so this catches only a defect: the
    container still starts, and the tick still runs the exchanges after it."""
    try:
        await load_patch_policy_feed_file(db)
    except Exception:
        logger.exception(
            "patch-policy data not read from PATCH_POLICY_FEED_FILE: an unexpected failure, not a refusal; the copy "
            "already held keeps answering. Report this line (docs/troubleshooting.md §32)"
        )


async def sharing_exchange_tick() -> None:
    """Community data-sharing exchange (docs/data-sharing.md). Runs every five
    minutes but sends at most once per tenant per day, at a minute-of-day derived
    from the tenant's submission UUID — herd prevention without operator-facing
    scheduling. A tick that isn't due touches one settings row and stops.

    It shares a per-tenant lock with Send now (#408) and never waits on it: a tenant whose
    lock is held is skipped, because the send in flight writes the row that decides
    whether today's slot is still owed, and the next tick reads it.

    First, once per tick and for no tenant: `PATCH_POLICY_FEED_FILE`, the air-gapped stand-in
    for the exchange's patch-policy link (#614), read only when the file has changed since this
    process last read it, so an unset or unchanged file costs nothing."""
    try:
        async with unscoped_session() as db:
            await read_patch_policy_feed_file(db)
    except Exception:
        # The session itself failed, opening or closing: the database, not the file.
        logger.exception(
            "patch-policy data not read from PATCH_POLICY_FEED_FILE: the database session failed; check database "
            "availability, and the next tick tries again (docs/troubleshooting.md §32)"
        )
    for tenant_id in await operational_tenant_ids():
        lock = exchange_lock(tenant_id)
        if lock.locked():
            continue
        async with lock, tenant_job(tenant_id) as db:
            try:
                # A withdrawal waits on no schedule and on no consent: it is how consent
                # that already ended reaches the service (#622). run_exchange also tries
                # it first, before any upload.
                from app.core import participation

                if await participation.withdrawal_due(db):
                    await participation.withdraw(db)
                if await exchange_due(db):
                    await run_exchange(db)
                if await participation.redemption_due(db):
                    # What the day's exchange did not bring, fetched with the receipt alone.
                    pointer = await participation.redeem(db)
                    if pointer is not None:
                        delivered = await deliver_corpus(db, pointer)
                        missed = None if delivered else "not_acquired"
                        await participation.after_delivery(db, missed, delay=participation.REDEEM_RETRY)
            except Exception:
                # A failure here must never take the scheduler down with it; the
                # share log carries the per-attempt record.
                logger.exception("sharing exchange tick failed", extra={"tenant_id": str(tenant_id)})
                await db.rollback()
            try:
                from app.core.intelligence import refresh as refresh_intelligence

                await refresh_intelligence(db, scheduled=True)
            except Exception:
                # Unknown exceptions must not expose paid request details in a traceback.
                await db.rollback()
                logger.error(
                    "Paid intelligence refresh could not complete. Check database availability and service configuration "
                    "(docs/troubleshooting.md: Paid intelligence preview).",
                    extra={"tenant_id": str(tenant_id)},
                )


async def fleet_catalog_tick() -> None:
    """Fleet's maintained-apps catalogue (#794, docs/fleet-catalog.md). Looks every hour and
    checks at most once a day, or within the hour after a check that got no answer, and only
    while some organization has the `fleet_maintained_apps` flag on: with it off everywhere
    this asks GitHub nothing. A check that fails writes its sentence to the catalogue's state
    row and to the container log itself; what is caught here is everything else."""
    try:
        await fleet_catalog_check()
    except Exception:
        # A failure here must never take the scheduler down with it. The check's own
        # failures (GitHub refusing, no route out) never reach this line.
        logger.exception(
            "Fleet catalog check could not run; the titles already held stay and the next hour tries again. "
            "Check the database container is healthy (docker compose ps db)"
        )


async def update_check_tick() -> None:
    """The update check (#819): looks every minute; `app.core.update_check.due` decides from its row."""
    try:
        await update_check()
    except SQLAlchemyError:
        # Both lines begin `update check could not run`: the Updates block's *Owed now* hint
        # and docs/troubleshooting.md §10 send the operator to that phrase.
        logger.exception(
            "update check could not run: it could not read or save its database state; Settings › Support › Updates "
            "keeps the last answer stored. Check database health and connectivity (docker compose ps db for the "
            "bundled database)"
        )
    except Exception as exc:
        # An unexpected provider/plugin failure can still carry a URL or credential.
        # Keep its type and its frames' file:line:function, never the exception text,
        # locals or chained traceback.
        logger.error(
            "update check could not run because of an unexpected internal failure (%s); Settings › Support › Updates "
            "keeps the last answer stored. Report this error type, the stack locations logged with it, and the build "
            "shown in Settings › Support",
            type(exc).__name__,
            extra=safe_exception(exc),
        )


async def hourly_session_cleanup() -> None:
    """Expired and revoked sessions are dead weight once they're past use — without
    this the table grows for the life of the deployment."""
    # A day's grace after expiry, so a session row still exists long enough to be
    # useful when investigating "I was logged out, what happened?".
    cutoff = datetime.now(UTC) - timedelta(days=1)

    for tenant_id in await operational_tenant_ids():
        async with tenant_job(tenant_id) as db:
            # retention-clock: sessions — named in README.md and KNOWN_ISSUES.md §1; check-readme-claims.sh reads this token.
            result = await db.execute(
                delete(UserSession).where(
                    or_(
                        UserSession.expires_at < cutoff,
                        UserSession.revoked_at < cutoff,
                    )
                )
            )
            await db.commit()

            if result.rowcount:
                logger.info(
                    "stale sessions purged",
                    extra={"tenant_id": str(tenant_id), "count": result.rowcount},
                )


async def outbox_worker_tick() -> None:
    """Fan out newly-produced events to subscribed destinations, then attempt every
    delivery that's due. Runs frequently and independently of every sync job — that
    decoupling is the entire point: a slow or dead destination here can never slow
    down a device sync, and can never delay an inbound webhook's ACK to its sender.
    """
    # Per tenant, and that is the load-bearing detail. fan_out_pending() is the one
    # place that knows which destinations exist, so it is also the one place a missing
    # tenant predicate would deliver tenant A's device inventory to tenant B's SIEM —
    # silently, outbound, to a third party, with no API request involved. The
    # predicate is the RLS policy on `destinations`, which only applies to a session
    # that named a tenant, which is what this loop does.
    #
    # And one tenant's bad luck is its own (#466). Without the guard the first tenant
    # whose destination row raises ends the tick for every tenant sorted after it, for
    # ever, while their Destinations pages show `pendingCount` climbing and
    # `lastError: null` — nothing failed for them, nothing was attempted.
    #
    # Per process too, and that is the advisory lock (#467). This is the one scheduled
    # loop that claims nothing in the database — `collections_tick` races for a run row
    # whose partial unique index is the mutex — so two of these would select the same due
    # deliveries and POST them both. The lock spans fan-out and delivery together, because
    # fan-out decides which rows delivery will find.
    for tenant_id in await operational_tenant_ids():
        try:
            async with outbox_tick_lock(tenant_id) as held:
                if not held:
                    # Refusing out loud is the feature. A second process that silently
                    # did nothing would be indistinguishable from a second process that
                    # is broken, and this is the only line that tells an operator which
                    # of their containers is delivering.
                    logger.info(
                        "outbox tick skipped: another process holds this tenant's outbox lock; that process is "
                        "fanning out and delivering this tenant's events, this tick did nothing, and the next one "
                        "tries again — expected on every app process but one when more than one runs with "
                        "SCHEDULER_ENABLED=true (docs/operations.md §7)",
                        extra={"tenant_id": str(tenant_id)},
                    )
                    continue
                async with tenant_job(tenant_id) as db:
                    await fan_out_pending(db)
                    await deliver_pending(db)
        except Exception:
            logger.exception(
                "outbox tick failed for this tenant; none of its events were fanned out or delivered this pass "
                "and the next tick retries them; check its Destinations page for a destination whose URL or "
                "stored secret this container cannot use",
                extra={"tenant_id": str(tenant_id)},
            )


async def outbox_cleanup() -> None:
    """Purge outbox events past age-based retention, including held events with no deliveries.

    A pending delivery protects its event regardless of age; a dead letter protects
    its event within `dead_letter_retention_days`. Held events otherwise expire on
    `event_outbox_retention_days`, so a pod without destinations cannot grow forever.
    """
    for tenant_id in await operational_tenant_ids():
        async with tenant_job(tenant_id) as db:
            try:
                purged = await purge_delivered_events(
                    db, settings.event_outbox_retention_days, settings.dead_letter_retention_days
                )
            except Exception:
                logger.exception(
                    "outbox cleanup failed for this tenant; nothing was purged for it tonight and its outbox keeps "
                    "growing until a later night succeeds; check the database container is healthy "
                    "(docker compose ps db) and has room to write",
                    extra={"tenant_id": str(tenant_id)},
                )
                continue
        if purged:
            logger.info(
                "purged old outbox events",
                extra={"tenant_id": str(tenant_id), "count": purged},
            )


async def run_cleanup() -> None:
    """Purges finished runs and their log lines past retention, and closed alerts with
    them.

    Follows `run_retention_days` (`RUN_RETENTION_DAYS`, default 30) — the run log's own clock, not
    the audit log's `audit_retention_days` and not the outbox's seven: the run log is what
    someone opens to answer "did this run last month", so a week cannot serve its own
    purpose. Runs alongside the other purges rather than at startup, so a long-lived
    process still prunes.

    Closed alerts ride the same clock and the same setting on purpose. They cannot be
    deleted the moment they close — that would silently redefine the posture key
    `alerts.opened_24h` from "alerts opened in the trailing 24h" to "…that are still
    open" — so without a purge the table would grow for the life of the pod. Giving them
    a retention setting of their own would be one more knob an operator has to have an
    opinion about, for a row that is run history in the same sense a finished run is.

    A submission case's URL, text and contact ride the same night on the service's own clock (#623): 90 days
    after the case closed, or once it expired. Theirs is a step of its own, so neither purge's failure keeps the
    other from running.

    The change log rides the same night on its own clock (#785), `change_log_retention_days`, and
    only once an operator has set it: at the default of 0 every `device_changes` row is kept for
    ever, as it always was. A step of its own as well, for the same reason.

    The agent's run records ride the same night on a clock of their own (#1169): `agent_runs.RETENTION_DAYS`
    from a run's start. A step of its own again.

    So do standing orders an administrator stopped or that expired (#1169), with their findings,
    `agent_orders.KEPT_AFTER` from the stop or the expiry. A step of its own as well: the worker passes
    over an organization whose switch is off, and the days keep counting there.
    """
    for tenant_id in await operational_tenant_ids():
        await _forget_closed_cases(tenant_id)
        await _purge_change_log(tenant_id)
        await _tidy_agent_runs(tenant_id)
        await _purge_agent_orders(tenant_id)
        async with tenant_job(tenant_id) as db:
            try:
                purged = await purge_runs(db, settings.run_retention_days)
                closed_alerts = await purge_closed_alerts(db, settings.run_retention_days)
            except Exception:
                logger.exception(
                    "run cleanup failed for this tenant; nothing was purged for it tonight and its run log and "
                    "closed alerts keep growing until a later night succeeds; check the database container is "
                    "healthy (docker compose ps db) and has room to write",
                    extra={"tenant_id": str(tenant_id)},
                )
                continue
        if purged:
            logger.info(
                "purged old runs",
                extra={"tenant_id": str(tenant_id), "count": purged},
            )
        if closed_alerts:
            logger.info(
                "purged closed alerts",
                extra={"tenant_id": str(tenant_id), "count": closed_alerts},
            )


async def _tidy_agent_runs(tenant_id: uuid.UUID) -> None:
    """The agent's run records' step of the night (#1169): a row that a stopped process left running gets
    its ending, and rows past their days go. A failure names the next check and keeps no other purge from its own."""
    try:
        async with tenant_job(tenant_id) as db:
            interrupted = await agent_runs.settle(db)
            purged = await agent_runs.purge(db)
    except Exception:
        logger.exception(
            "agent run cleanup failed for this tenant; nothing was purged for it tonight and its agent run records "
            "keep growing until a later night succeeds; check the database container is healthy (docker compose ps db) "
            "and has room to write",
            extra={"tenant_id": str(tenant_id)},
        )
        return
    if interrupted or purged:
        logger.info(
            "tidied agent run records",
            extra={
                "tenant_id": str(tenant_id),
                "interrupted": interrupted,
                "count": purged,
                "retention_days": agent_runs.RETENTION_DAYS,
            },
        )


async def _purge_agent_orders(tenant_id: uuid.UUID) -> None:
    """The standing orders' step of the night (#1169): stopped and expired orders past their days go,
    with their findings. A failure names the next check and keeps no other purge from its own."""
    try:
        async with tenant_job(tenant_id) as db:
            purged = await agent_orders.purge(db)
    except Exception:
        logger.exception(
            "standing order cleanup failed for this tenant; no stopped or expired order was deleted for it tonight and "
            "they stay until a later night succeeds; check the database container is healthy (docker compose ps db)",
            extra={"tenant_id": str(tenant_id)},
        )
        return
    if purged:
        logger.info(
            "deleted stopped and expired standing orders",
            extra={"tenant_id": str(tenant_id), "count": purged, "kept_days": agent_orders.KEPT_AFTER.days},
        )


async def _purge_change_log(tenant_id: uuid.UUID) -> None:
    """The change log's step of the night (#785): nothing while its clock is off, and a failure
    that names the next check without keeping the run and alert purges from their own."""
    days = settings.change_log_retention_days
    if days <= 0:
        return
    try:
        async with tenant_job(tenant_id) as db:
            purged = await purge_changes(db, days)
    except Exception:
        logger.exception(
            "change-log purge failed for this tenant; nothing was purged for it tonight and its change log keeps "
            "growing until a later night succeeds; check the database container is healthy (docker compose ps db) "
            "and has room to write, then that CHANGE_LOG_RETENTION_DAYS is the value you meant",
            extra={"tenant_id": str(tenant_id)},
        )
        return
    if purged:
        logger.info(
            "purged old change-log rows",
            extra={"tenant_id": str(tenant_id), "count": purged, "retention_days": days},
        )


async def _rekey_for_rotation() -> None:
    """The rewrite behind an ENCRYPTION_KEY rotation (#144), at every start while
    ENCRYPTION_KEY_PREVIOUS is set, and the one line that says where the rotation stands:
    complete, incomplete and naming the columns, or not run. Never fatal — until the previous
    key is unset every value opens under either, and the rewrite runs again next start."""
    try:
        summary = await rekey_stored_values()
    except Exception:
        logger.exception(
            "ENCRYPTION_KEY rotation did not run: the stored values could not be read or rewritten; every value "
            "still opens under either key, and the rewrite is tried again at the next start; check the database "
            "container is healthy (docker compose ps db)"
        )
        return
    counts = {"rewritten": summary.rewritten, "already_current": summary.current, "unreadable": summary.unreadable}
    if summary.complete:
        logger.info(
            "ENCRYPTION_KEY rotation complete: every stored value is under ENCRYPTION_KEY and none remains under "
            "ENCRYPTION_KEY_PREVIOUS; remove ENCRYPTION_KEY_PREVIOUS from the environment and restart",
            extra=counts,
        )
        return
    logger.error(
        f"ENCRYPTION_KEY rotation incomplete: {summary.unreadable} stored value(s) in "
        f"{', '.join(summary.unreadable_in)} open under neither ENCRYPTION_KEY nor ENCRYPTION_KEY_PREVIOUS, so they "
        "were written under a third key; put that key in ENCRYPTION_KEY_PREVIOUS and restart, or re-enter those "
        "secrets (KNOWN_ISSUES.md §5)",
        extra=counts,
    )


async def _forget_closed_cases(tenant_id: uuid.UUID) -> None:
    """One line a night per tenant, with the count and never a case's words (docs/troubleshooting.md §21)."""
    async with tenant_job(tenant_id) as db:
        try:
            cleared = await forget_closed(db)
        except Exception:
            logger.exception(
                "submission cleanup failed for this tenant; no case's URL, text or contact was cleared tonight, and the "
                "next night tries again; check the database container is healthy (docker compose ps db)",
                extra={"tenant_id": str(tenant_id)},
            )
            return
    logger.info(
        "cleared the URL, text and contact of submission cases closed over 90 days ago or expired",
        extra={"tenant_id": str(tenant_id), "count": cleared},
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Keep database values out of Starlette's preformatted startup/shutdown failures."""
    phase = "startup"
    try:
        async with _application_lifespan(app) as state:
            phase = "shutdown"
            yield state
    except Exception as exc:
        safe = database_error_message(exc)
        if safe is None:
            raise
        # Starlette serializes lifespan failures before Uvicorn logs them, so that
        # message never reaches our exception formatter. Log safe stack locations
        # here, then give Starlette only the safe diagnosis with its cause hidden.
        logger.exception("application %s failed: %s", phase, safe)
        raise RuntimeError(f"Application {phase} failed. {safe}") from None


@asynccontextmanager
async def _application_lifespan(app: FastAPI):
    # Deliberately called again here, not just at import. fastapi-cli imports this
    # module to resolve the app object *before* uvicorn applies its own dictConfig,
    # so the import-time call gets overwritten and uvicorn's loggers come back with
    # their own handlers and propagate=False. Re-running once uvicorn has finished
    # setting up reclaims them. Idempotent by design.
    configure_logging()
    configure_audit_logging()

    logger.info(
        "starting",
        extra={
            "app": settings.app_name,
            "debug": settings.debug,
            # Dialect only. The DATABASE_URL carries a password now that the
            # database is a separate service, and startup banners are exactly where
            # connection strings get copied out of.
            "database_dialect": settings.database_url.split("://", 1)[0],
            "log_format": settings.resolved_log_format,
            "scheduler_enabled": settings.scheduler_enabled,
            # 0 is the default and means the change log is kept for ever (#785).
            "change_log_retention_days": settings.change_log_retention_days,
            "siem_webhook_configured": bool(settings.siem_webhook_url),
            # A rotation is under way while ENCRYPTION_KEY_PREVIOUS is set (#144).
            "encryption_key_rotation": bool(settings.encryption_key_previous),
            # "custom" says an override is in force and never what it says (#187).
            "content_security_policy": content_security_policy_mode(),
        },
    )

    validate_encryption_key()
    ready = "migrations applied" if await init_db() else "at a newer release's schema, nothing migrated"
    logger.info(f"database ready, {ready}")

    # Before anything else touches the database: every other table's row-level
    # security compares against a tenant id, and these are the rows that make one
    # exist.
    async with unscoped_session() as db:
        await bootstrap_tenants(db)
        # The vulnerability library this container holds, into this process (#248). One
        # of the handful of global tables an unscoped session may touch, like the Jamf
        # patch corpus, and the whole of the refresh rule beside the importer itself:
        # `loaded_corpus()` answers from what this reads until an exchange replaces it.
        # A container with no epoch imported logs nothing here and every app reads
        # `assessment: off`, which is every v0 build.
        library = await refresh_from_db(db)
        if library is not None:
            logger.info(
                "vulnerability library loaded",
                extra={
                    "epoch_id": library.epoch_id,
                    "corpus_as_of": library.as_of.isoformat(),
                    "rows": len(library.rows),
                    "titles": len(library.titles),
                },
            )
        # LoonSec's patch-policy document from PATCH_POLICY_FEED_FILE, when an air-gapped
        # instance sets it (#614): at startup, so a web-only process reads it too, and again by
        # the exchange tick whenever the file changes. Unset, this reads nothing. A file that
        # cannot be read or checked is a logged sentence, never a container that will not start.
        await read_patch_policy_feed_file(db)

    # A rotation under way (#144): every stored value opens under ENCRYPTION_KEY or
    # ENCRYPTION_KEY_PREVIOUS, and this rewrites the ones still under the previous key so the
    # operator can take it out of the environment. One line says which of the three states
    # the rotation is in; the step-through is docs/troubleshooting.md §4.
    if settings.encryption_key_previous:
        await _rekey_for_rotation()

    # First-run setup is a property of the deployment rather than of a tenant — there
    # is one claim token and one first administrator — so it runs against the single
    # operational tenant rather than the loop below. #30's management surface is what
    # turns this into a per-tenant action.
    async with tenant_job(OPERATIONAL_TENANT_ID) as db:
        await bootstrap_accounts(db)
        await migrate_legacy_siem_webhook(db)

    # The blanket "mark every syncing connection failed" sweep that used to live here is
    # gone (#31). It was correct for exactly one deployment shape — a single process
    # recovering from its own crash — and actively wrong for every other: with a second
    # worker or during a rolling restart, the starting instance failed a run that a
    # healthy instance was still performing, which then carried on writing under a status
    # saying it had died.
    #
    # Recovery is the run's heartbeat instead (app.core.runs). A run whose process
    # stopped beating is reclaimed by the next acquisition — which is a path exercised
    # constantly rather than only at startup, and which cannot mistake a live run on
    # another process for a dead one.

    summary_task = None
    history_task = None
    order_task = None
    if settings.scheduler_enabled:
        scheduler.add_job(
            collections_tick,
            IntervalTrigger(minutes=1),
            id="collections_tick",
            replace_existing=True,
        )
        scheduler.add_job(
            sign_in_tick,
            IntervalTrigger(minutes=1),
            id="sign_in_tick",
            # Also once at startup, so Perpetual cache connections have a token before the
            # first webhook after a restart rather than a minute after it.
            next_run_time=datetime.now(UTC),
            replace_existing=True,
        )
        scheduler.add_job(
            hourly_jamf_patch_sync,
            CronTrigger(minute=0),
            id="hourly_jamf_patch_sync",
            replace_existing=True,
        )
        scheduler.add_job(
            hourly_session_cleanup,
            CronTrigger(minute=30),
            id="hourly_session_cleanup",
            replace_existing=True,
        )
        scheduler.add_job(
            fleet_catalog_tick,
            # Twenty past, clear of the Jamf catalogue's sync on the hour. Hourly is how soon
            # a flag just turned on gets its first check, not how often GitHub is asked.
            CronTrigger(minute=20),
            id="fleet_catalog_tick",
            replace_existing=True,
        )
        scheduler.add_job(update_check_tick, IntervalTrigger(minutes=1), id="update_check_tick", replace_existing=True)
        scheduler.add_job(
            sharing_exchange_tick,
            IntervalTrigger(minutes=5),
            id="sharing_exchange_tick",
            replace_existing=True,
        )
        scheduler.add_job(
            outbox_worker_tick,
            IntervalTrigger(seconds=30),
            id="outbox_worker_tick",
            # APScheduler's default max_instances=1 per job already prevents a tick
            # from overlapping a still-running one; nothing here relies on that as
            # anything more than "don't double-attempt the same delivery."
            replace_existing=True,
        )
        scheduler.add_job(
            outbox_cleanup,
            CronTrigger(hour=PURGE_HOUR, minute=PURGE_MINUTE),  # published by GET /api/outbox
            id="outbox_cleanup",
            replace_existing=True,
        )
        scheduler.add_job(
            run_cleanup,
            CronTrigger(hour=2, minute=50),
            id="run_cleanup",
            replace_existing=True,
        )
        scheduler.start()
        summary_task = asyncio.create_task(inventory_summary_worker(), name="inventory_summaries")
        # Fleet's version history (#838): one title at a time, two minutes apart, only while an
        # organization has the Fleet catalog flag on and only for titles installed there. A
        # loop rather than a job, so a slow title is never an overlapping run.
        history_task = asyncio.create_task(fleet_history_worker(), name="fleet_version_history")
        # Standing orders (#1169): one pass a minute, at most one order's run in it, and the run
        # itself awaited. A loop rather than a job, so a run is never cut by a tick's overlap rule.
        order_task = asyncio.create_task(order_worker.run_worker(app), name="standing_orders")
        logger.info(
            "scheduler started",
            extra={
                "jobs": [job.id for job in scheduler.get_jobs()],
                "timezone": settings.sync_timezone,
            },
        )
        if line := update_check_line():  # said before the first check is sent (#819)
            logger.info(line)

    async with app.state.mcp.lifespan():
        yield

    # The last stop (#1089), the backstop. app.serve's server already ended every run this process held
    # when it was told to stop, the tick's included, before uvicorn drained its requests. This one closes
    # a run entered during that drain, and every held run under a server other than app.serve's (a test's,
    # `uvicorn app.main:app`), which never made the first stop. Before the scheduler stops, whose shutdown
    # would cancel a tick mid-sweep and leave its run `running`, and with the scheduler paused first, so no
    # tick starts one meanwhile.
    if scheduler.running:
        scheduler.pause()
    await stop_held_runs(last=True)
    # The standing orders' worker first, so it records its run's ending and owes the order once more.
    await order_worker.stop(order_task)
    # An agent's run is a task and no request, so no drain waits for it: each ends here as
    # interrupted, with its grant.
    await agent_runs.stop_all()

    for task in (summary_task, history_task):
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    if scheduler.running:
        scheduler.shutdown()
        logger.info("scheduler stopped")

    # Every Perpetual cache renewal stopped and every pooled connection to Jamf closed,
    # rather than left for the event loop to find mid-teardown (#412).
    await SIGN_INS.close_all()

    logger.info("shutdown complete")


# The global dependency is what makes this default-deny: it runs for every route on
# the app, so a router added later is protected the moment it's mounted. Opening a
# route up means editing the allowlist in app.core.auth, which is a visible diff.
app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    dependencies=[Depends(authenticate)],
    # FastAPI mounts its built-in docs as plain Starlette routes, which route-level
    # dependencies never run for — so the default-deny above would silently not cover
    # them, leaving the full API surface readable by anyone who can reach the port.
    # Disabled here and re-registered below as real API routes instead.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


# A wrong ENCRYPTION_KEY (#374): the one failure every restore can produce, answered as a
# sentence rather than a traceback. The seam raises `StoredValueUnreadable` wherever a
# credential is read; this turns it into a 503 whose `detail` says what failed, why and
# what to check, and logs that sentence once per process with no traceback — so
# `docker compose logs app` reads it at the top instead of after a stack trace per
# request. 503, not 500: the service is up and every other request works; what is
# unavailable is the stored credential, until the key is restored.
_unreadable_reported = False


@app.exception_handler(AcquisitionBusy)
@app.exception_handler(IngestBusy)
async def _ingest_busy(request: Request, exc: RuntimeError) -> JSONResponse:
    # A lost race is over in a second. A managed update's hold (#1116) lasts until somebody answers it.
    wait = "60" if isinstance(exc, NewRunsHeld) else "1"
    return JSONResponse(status_code=503, content={"detail": str(exc)}, headers={"Retry-After": wait})


@app.exception_handler(StoredValueUnreadable)
async def _stored_value_unreadable(request: Request, exc: StoredValueUnreadable) -> JSONResponse:
    global _unreadable_reported
    # The exception's own sentence, not the constant: a value under a key id this build
    # does not know is also unreadable, and its fix is the image rather than the key
    # (#480). For the wrong-key case this is `STORED_VALUE_UNREADABLE`, unchanged.
    sentence = str(exc)
    if not _unreadable_reported:
        _unreadable_reported = True
        logger.error(sentence, extra={"path": request.url.path})
    return JSONResponse(status_code=503, content={"detail": sentence})


# A refused corpus selection (#932). Under VULN_TENANT_SELECTION every read of stored
# vulnerability answers first binds this organization's selected release, and a selection
# this database cannot serve is refused with an operator's sentence: most often a restore
# that brought the pointer back without the release it names. It used to escape every route
# as a bare 500. Answered as its own sentence, 503 for the reason the handler above gives:
# the service is up and every page that does not read vulnerability answers works; what is
# unavailable is the selected intelligence, until the database is restored. Logged once
# per process with no traceback, so the container log reads it at the top.
_selection_refusal_reported = False


@app.exception_handler(CorpusSelectionRefused)
async def _corpus_selection_refused(request: Request, exc: CorpusSelectionRefused) -> JSONResponse:
    global _selection_refusal_reported
    sentence = str(exc)
    if not _selection_refusal_reported:
        _selection_refusal_reported = True
        logger.error(sentence, extra={"path": request.url.path})
    return JSONResponse(status_code=503, content={"detail": sentence})


# A refused body is answered without the body. FastAPI's own 422 returns pydantic's errors
# as they stand, and every one carries `input`: the value it refused — which, for a
# missing field or a rule over the whole model, is the whole body. So a sign-in without
# its email sent the password back, a destination refused for its header name sent the
# auth secret back, and a Settings > AI test without its prompt sent the API key back:
# into devtools, HAR files, and any proxy that logs response bodies. The answer keeps
# FastAPI's shape — `detail` a list of {type, loc, msg}, which frontend/src/config/api.ts
# joins into the sentence the page shows — and drops `input`, and every `ctx` entry that
# is not the schema's own bound, pattern or allowed values: `ctx` can hold the refused
# value too (a validator's exception, serialised attribute by attribute, is one way).
_SCHEMA_CTX_KEYS = frozenset(
    {"min_length", "max_length", "gt", "ge", "lt", "le", "multiple_of", "max_digits", "decimal_places", "pattern", "expected"}
)


@app.exception_handler(RequestValidationError)
async def _request_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    detail = []
    for error in exc.errors():
        refusal = {key: error[key] for key in ("type", "loc", "msg") if key in error}
        ctx = error.get("ctx") or {}
        kept = {key: value for key, value in ctx.items() if key in _SCHEMA_CTX_KEYS}
        # One more, FastAPI's own: a body that is not JSON at all carries the parser's
        # reason ("Expecting value"), a fixed phrase that never quotes the body.
        if error.get("type") == "json_invalid" and isinstance(ctx.get("error"), str):
            kept["error"] = ctx["error"]
        if kept:
            refusal["ctx"] = kept
        detail.append(refusal)
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(detail)})


# Registered before everything so it ends up innermost, directly ahead of routing: a body
# over MAX_REQUEST_BODY_BYTES is refused with a 413 before any route has buffered it, and
# before the global `authenticate` dependency runs, since FastAPI reads a body before it
# solves dependencies. Its 413 still leaves through every layer registered after it, so
# it is logged under a request id and carries the security headers like any other response.
app.add_middleware(RequestBodyLimitMiddleware)

# Registered next so it ends up just outside that, close to the router — it only needs to
# compress what a route actually produced. #172: 964 KB of static payload (a ~500 KB JS
# bundle, ~230 KB of woff/woff2) was going out uncompressed on every load; the default
# `exclude_content_types` already leaves woff/woff2 alone (already-compressed formats),
# so this mainly buys the JS/CSS/HTML. The Vary: Accept-Encoding it adds is also what
# keeps a cache from handing a gzip'd body to a client that never asked for one — a
# free complement to the conditional-GET support added below, not a competing concern.
# Picked over precompressed assets as the smaller, safer change: one line, well-tested
# upstream, no frontend build step or new dependency, and it compresses API JSON
# responses too as a side effect.
app.add_middleware(GZipMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

# Registered last so it ends up outermost — Starlette prepends each added middleware,
# so this wraps CORS and sees every request, including preflights and anything an
# inner layer rejects before a route matches. SecurityHeadersMiddleware is registered
# after this one for the same reason: it must end up outermost of *both*, so the four
# headers (plus a relayed HSTS, #186) land on every response this process sends,
# including a CORS preflight and a 401 from auth.py.
app.add_middleware(RequestContextMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

# Plain ASGI routes do not inherit FastAPI dependencies. MCPRuntime authenticates
# every request itself, and its allowlisted API calls then traverse normal RBAC/RLS.
app.state.mcp = MCPRuntime(app)
app.router.routes.extend(
    [
        Route("/mcp", endpoint=app.state.mcp, methods=["GET", "POST", "DELETE"]),
        Route("/mcp/", endpoint=app.state.mcp, methods=["GET", "POST", "DELETE"]),
    ]
)

app.include_router(auth_router)
app.include_router(mfa_router)
app.include_router(passkeys_router)
app.include_router(accounts_router)
app.include_router(tokens_router)
app.include_router(mcp_router)
app.include_router(api_router)
app.include_router(webhooks_router)
app.include_router(connections_router)
app.include_router(collections_router)
app.include_router(runs_router)
app.include_router(attributes_router)
app.include_router(changes_router)
app.include_router(changes_prompt_router)
app.include_router(alerts_router)
app.include_router(destinations_router)
app.include_router(outbox_router)
app.include_router(system_router)
app.include_router(shell_router)
app.include_router(promotions_router)
app.include_router(settings_router)
app.include_router(ai_router)
app.include_router(agent_router)
app.add_exception_handler(AgentRefused, agent_refusal_response)
app.include_router(agent_orders_router)
app.add_exception_handler(AgentOrderRefused, agent_order_refusal_response)
app.include_router(inventory_summaries_router)
app.include_router(explain_router)
app.include_router(device_history_router)
app.include_router(devices_router)
app.include_router(applications_router)
app.include_router(catalog_router)
app.include_router(jamf_patch_router)
app.include_router(application_patch_plans_router)
app.include_router(fleet_migration_router)
app.include_router(fleet_briefing_router)
app.include_router(fleet_catalog_router)
app.include_router(smart_groups_router)
app.include_router(groups_router)
app.include_router(feature_flags_router)
app.include_router(posture_router)
app.include_router(os_posture_router)
app.include_router(evidence_router)
# Before the router that owns `/api/vulnerabilities/{vuln_id}`: FastAPI matches in
# declaration order, and that dynamic segment would otherwise swallow GET /prompt as an id.
app.include_router(vulnerabilities_prompt_router)
app.include_router(exclusion_ranking_router)
app.include_router(patch_policy_rules_router)
app.include_router(patch_policy_router)
app.include_router(intelligence_router)
app.include_router(submissions_router)
app.include_router(vulnerabilities_router)


@app.get("/openapi.json", include_in_schema=False)
async def openapi_schema() -> JSONResponse:
    return JSONResponse(app.openapi())


# Both pages take the arguments that keep their third parties to one: the favicon is our
# own rather than fastapi.tiangolo.com's, and ReDoc's hard-coded Google Fonts link is off,
# so DOCS_CONTENT_SECURITY_POLICY (app.core.middleware) names jsdelivr and nothing else.
# The favicon URL carries the same ?v= as frontend/index.html's icon links: browsers key their
# favicon cache by URL, so a changed icon needs a changed URL. Bump both together.
FAVICON_URL = "/favicon.svg?v=2"


@app.get("/docs", include_in_schema=False)
async def swagger_ui() -> HTMLResponse:
    return get_swagger_ui_html(openapi_url="/openapi.json", title=f"{settings.app_name} API", swagger_favicon_url=FAVICON_URL)


@app.get("/redoc", include_in_schema=False)
async def redoc_ui() -> HTMLResponse:
    return get_redoc_html(
        openapi_url="/openapi.json",
        title=f"{settings.app_name} API",
        redoc_favicon_url=FAVICON_URL,
        with_google_fonts=False,
    )


static_dir = Path(__file__).parent / "static"

# Vite's default build.assetsDir: every JS/CSS chunk and imported asset is fingerprinted
# into assets/<name>-<hash>.<ext>, so the filename *is* the cache key — a rebuild ships
# under a new URL and the old one is simply orphaned, never requested again. Anything
# else under static_dir — index.html, and files copied verbatim from frontend/public/
# (the favicons, loon.svg, logos/) — keeps the same URL across a rebuild, so it
# must revalidate every time instead of being cached blindly.
_ASSETS_PREFIX = "assets/"
_IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"
_NO_CACHE_CACHE_CONTROL = "no-cache"


def _resolve_static_asset(full_path: str) -> Path | None:
    """Resolve a request path to a file inside static_dir, or None.

    The containment check is the whole point. `static_dir / full_path` happily escapes
    the directory when full_path contains `..` (or is absolute, since that discards the
    left operand entirely), which turns this route into an unauthenticated read of any
    file the process can open — the audit log, a mounted TLS key, the container's own
    environment. The path is resolved first so `..` segments and symlinks are collapsed
    before the comparison, rather than pattern-matching on the raw string.
    """
    if not full_path:
        return None

    root = static_dir.resolve()
    candidate = (root / full_path).resolve()

    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None

    return candidate


def _not_modified(etag: str | None, last_modified: str | None, request: Request) -> bool:
    """Mirrors starlette.staticfiles.StaticFiles.is_not_modified — this app has no
    StaticFiles mount to inherit that check from (#170's finding: FileResponse stamps
    ETag/Last-Modified but never looks at the request, so a correct If-None-Match used
    to re-send the full body every time). If-None-Match wins when both are present, per
    RFC 9110 §13.1.1/§13.1.3; a `W/` weak-validator prefix is ignored on either side.
    """
    if_none_match = request.headers.get("if-none-match")
    if etag and if_none_match:
        sent = (tag.strip(" W/") for tag in if_none_match.split(","))
        return etag.strip(" W/") in sent

    if_modified_since = request.headers.get("if-modified-since")
    if last_modified and if_modified_since:
        since = parsedate(if_modified_since)
        modified = parsedate(last_modified)
        if since is not None and modified is not None:
            return since >= modified

    return False


def _static_response(request: Request, path: Path, *, cache_control: str) -> Response:
    """Serve `path` with a deliberate response policy (#172): a validator that
    actually earns a 304, and the Cache-Control the caller decided for this class of
    file. `HEAD` needs no special handling here — `FileResponse.__call__` already
    suppresses the body for a HEAD request once it is registered for the route (see
    the `methods=` on the catch-all below); it is the route registration that was
    missing, not this function.

    `stat_result` is read once, up front, and handed to `FileResponse` explicitly —
    not only to avoid a second stat when `FileResponse.__call__` runs, but because it
    is the only way to actually control the ETag/Last-Modified it stamps.
    `del response.headers["etag"]` after construction is a silent no-op: `__call__`
    re-stats and re-adds the header via `setdefault` whenever `stat_result` is None.
    """
    stat_result = path.stat()
    response = FileResponse(path, stat_result=stat_result, headers={"Cache-Control": cache_control})

    etag = response.headers.get("etag")
    last_modified = response.headers.get("last-modified")
    if _not_modified(etag, last_modified, request):
        not_modified_headers = {"Cache-Control": cache_control}
        if etag:
            not_modified_headers["ETag"] = etag
        if last_modified:
            not_modified_headers["Last-Modified"] = last_modified
        return Response(status_code=304, headers=not_modified_headers)

    return response


if static_dir.exists():
    # Accepted exposure, ruled 2026-08-30 on #170 (closed as documented): every response
    # below still carries a `Last-Modified` of the image build time, because
    # `FileResponse` stamps it from the file's mtime — the CalVer half of the version
    # #130 took off the sign-in page, readable by anyone who can reach the port. Kept,
    # knowingly; nothing in #172 touches that mtime or that trade.
    #
    # What #172 changes is the response *policy* around it, which #170 explicitly left
    # for this issue: the shell now gets `Cache-Control: no-cache`, so a returning
    # browser always revalidates instead of leaning on RFC 9111 heuristic freshness —
    # and revalidation now actually earns a 304 (`_static_response`) instead of
    # re-sending the body every time. A content-hashed asset under assets/ gets
    # `public, max-age=31536000, immutable` instead, because the filename is the cache
    # key and a stale copy is simply never requested again.
    #
    # Catch-all so client-side routes (e.g. /devices) resolve to the SPA shell on a
    # direct navigation/refresh, not a 404 — real static assets are served as-is.
    # Unmatched /api or /webhooks paths still 404. So, now, does a miss under assets/
    # specifically: a stale index.html asking for a bundle this build no longer ships
    # used to get the SPA shell back as 200 text/html, which a `<script type="module">`
    # then silently rejected on MIME grounds — the failure that would have made a bad
    # deploy invisible in an access log full of 200s. A traversal attempt anywhere
    # *else* still gets the same harmless HTML as a typo — main.py's long-standing
    # contract, unchanged outside assets/. GET and HEAD both route here (methods=);
    # FastAPI's own `@app.get` does not register HEAD the way plain Starlette routes do.
    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    @public_page
    async def serve_spa(full_path: str, request: Request) -> Response:
        if full_path.startswith(("api/", "webhooks/", "mcp/")):
            raise HTTPException(status_code=404, detail="Not Found")

        asset = _resolve_static_asset(full_path)
        if asset is not None:
            cache_control = _IMMUTABLE_CACHE_CONTROL if full_path.startswith(_ASSETS_PREFIX) else _NO_CACHE_CACHE_CONTROL
            return _static_response(request, asset, cache_control=cache_control)

        if full_path.startswith(_ASSETS_PREFIX):
            raise HTTPException(status_code=404, detail="Not Found")

        return _static_response(request, static_dir / "index.html", cache_control=_NO_CACHE_CACHE_CONTROL)
