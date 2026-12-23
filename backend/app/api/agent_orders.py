"""The routes of standing orders (#1169): keep an answered question, list, renew and delete one's
own, read an order's findings, and an administrator's list and stop.

Each route goes through `app.agent.orders` and `app.agent.findings`, which hold who may read a row.
Nothing here names either table, compares an answer or works out a permission.

**Who.** A signed-in browser session, on every route, reads included. A personal API token and an
MCP connection's credential are refused, and a run's own grant reaches none of these. An
administrator, for the list of every order and the stop, is whoever may change feature flags.

**The switch.** `agent_standing_orders`. This build does not offer it (`WITHHELD_FLAGS`), so it reads
as off. As a registry key it is off until an administrator turns it on. Off, a keep and a renewal
answer 409, and so they do while the `agent` switch, AI features or the AI-inference consent is off.
The other five routes read no switch: a person can always read and delete what they kept, and an
administrator can always list and stop. No card is asked for, since none of these routes calls a
model.

**Not yours.** The database's policy knows the organization and not the person, so the modules
take the account. Another person's order, another organization's and an id nobody holds answer
the same 404 on renew, delete and findings, and an administrator is no exception there. On renew
the 404 comes before the switches, so that answer never depends on one. An administrator's stop
reaches any order of the organization and no other's.

**What is kept.** A run's id and nothing typed: the order takes its question, its read permissions
and its first answer from that run (`orders.keep`). The author is the session as it stands at the
press, built in `_author` and from nothing a request carries.

**What an answer holds.** An order for its author has no answer, fact or permission. The
administrator's row is `orders.Listed`'s columns: who kept it, its question, its state and its
last outcome word. A finding goes to its author alone, through `findings.read`, which gives only
the id and the time of one read with a permission since lost. Each change of a finding says how it
differs (`findings.told`), and each side's `ran` is the trail's text as stored.

**Refusals.** Each has a status, a sentence a person reads (`detail`) and a word for a page
(`reason`): `REFUSALS`. The words and sentences of a keep or a renewal the module refuses are
`orders.REFUSALS`'s own.

**Audit.** A keep, a renewal, a delete and a stop each write one record once the write has
committed, with the order's id as the target and ids and words beside it. A refusal writes none,
and neither does a delete of an order that is not the caller's or a stop of an order that is
stopped already.
"""

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import findings, orders
from app.agent import runs as agent_runs
from app.agent.run import AGENT_OFF, OUTCOMES
from app.api.agent import switched_on as agent_switched_on
from app.core.ai import ai_features_enabled
from app.core.audit import AuditAction, audit
from app.core.auth import Principal, current_principal, lock_account_as_signed_in, require, require_session
from app.core.database import get_db
from app.core.feature_flags import AGENT_STANDING_ORDERS_FLAG, FEATURE_FLAG_REGISTRY
from app.core.permissions import Permission
from app.core.sharing import get_or_create_settings
from app.models.schema import FeatureFlag
from app.schemas.agent_orders import (
    AgentFindingChangeOut,
    AgentFindingOut,
    AgentFindingSideOut,
    AgentFindingsOut,
    AgentOrderKeep,
    AgentOrderListedOut,
    AgentOrderOut,
    AgentOrderRefusedOut,
    AgentOrdersListedOut,
    AgentOrdersOut,
)

logger = logging.getLogger(__name__)

SESSION_ONLY = "Only a signed-in session can keep, read or change a standing order."
ORGANIZATION_CHANGED = "Your active organization changed. Reload the page, then try again."
NOT_AN_ADMINISTRATOR = "Listing or stopping every standing order here needs the permission to change feature flags."
NO_ORDER_HERE = "No standing order in this organization has that id."
ORDERS_OFF = (
    "Standing orders are off for this organization. An administrator turns them on under Settings › Feature Flags."
    if AGENT_STANDING_ORDERS_FLAG in FEATURE_FLAG_REGISTRY
    else "Standing orders are off. This release does not offer them."
)
AI_OFF = OUTCOMES["ai_off"][0]

# What an audit record calls an order.
TARGET = "agent_order"

# The status of each word a keep or a renewal is refused with by `app.agent.orders`. A word that
# module gains answers 409 until it has a row here, which `tests/agent/test_agent_order_routes.py` asks for.
MODULE_STATUS = {
    "no_run": 404,
    "permissions_lowered": 403,
    "not_answered": 409,
    "too_old": 409,
    "already_kept": 409,
    "person_limit": 409,
    "organization_limit": 409,
    "no_order": 404,
    "stopped": 409,
    "no_read_permissions": 403,
}
# Each refusal of these routes: its word for a page, its status and the sentence a person reads.
REFUSALS: dict[str, tuple[int, str]] = {
    "not_a_session": (403, SESSION_ONLY),
    "organization_changed": (409, ORGANIZATION_CHANGED),
    "not_an_administrator": (403, NOT_AN_ADMINISTRATOR),
    "no_order_here": (404, NO_ORDER_HERE),
    "orders_off": (409, ORDERS_OFF),
    "agent_off": (409, AGENT_OFF),
    "ai_off": (409, AI_OFF),
    **{word: (MODULE_STATUS.get(word, 409), sentence) for word, sentence in orders.REFUSALS.items()},
}


class Refused(HTTPException):
    """One refusal of `REFUSALS`. An HTTPException, so whatever reads a status and a detail from
    one still does; `refusal_response` adds the word."""

    def __init__(self, reason: str) -> None:
        status, sentence = REFUSALS[reason]
        super().__init__(status_code=status, detail=sentence)
        self.reason = reason


async def refusal_response(_: Request, refused: Refused) -> JSONResponse:
    """The body of a refusal: the sentence and its word. Never stored."""
    body = AgentOrderRefusedOut(detail=refused.detail, reason=refused.reason)
    return JSONResponse(
        status_code=refused.status_code,
        content=body.model_dump(mode="json", by_alias=True),
        headers={"Cache-Control": "no-store"},
    )


_session = require_session(SESSION_ONLY)
_may_change_flags = require(Permission.FEATURE_FLAG_WRITE)


def _session_only(request: Request) -> Principal:
    """A token is refused. The check, its log line and its audit record are `require_session`'s."""
    try:
        return _session(request)
    except HTTPException as no_session:
        if no_session.status_code != 403:
            raise
        raise Refused("not_a_session") from None


def _same_organization(
    expected: UUID | None = Header(default=None, alias="X-Expected-Tenant-ID"),
    principal: Principal = Depends(current_principal),
) -> None:
    """A page may name the organization it shows. When that is no longer the session's, nothing
    of an order is kept, read or changed. A request that names none is the session's own."""
    if expected is not None and expected != principal.tenant_id:
        raise Refused("organization_changed")


def _administrator(request: Request) -> Principal:
    """Whoever may change feature flags. The check, its log line and its audit record are `require`'s."""
    try:
        return _may_change_flags(request)
    except HTTPException as denied:
        if denied.status_code != 403:
            raise
        raise Refused("not_an_administrator") from None


def _not_stored(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


_REFUSED = {"model": AgentOrderRefusedOut, "description": "Refused: `detail` is the sentence, `reason` its word."}
router = APIRouter(
    prefix="/api/agent/orders",
    tags=["agent"],
    # In this order: a token is refused before anything is read, then a page of another
    # organization. No switch is asked here: only a keep and a renewal read one.
    dependencies=[Depends(_session_only), Depends(_same_organization), Depends(_not_stored)],
    responses={403: _REFUSED, 409: _REFUSED},
)


def _author(principal: Principal) -> orders.Author:
    """The person keeping or renewing, as their session stands at this press. Every value is the
    sign-in's own: the session's row, its account and the permissions it holds in the organization
    it acts in. Nothing a request carries is read."""
    session = principal.session
    return orders.Author(
        account_id=principal.account.id,
        home_tenant_id=principal.home_tenant_id,
        label=principal.account.email,
        auth_method=session.auth_method,  # how the session signed in; the principal's says only "session"
        session_created_at=session.created_at,  # when the session was made, as its row holds it; never the time of this press
        credential_generation=session.credential_generation,
        permissions=_held(principal),
    )


def _held(principal: Principal) -> frozenset[str]:
    return frozenset(permission.value for permission in principal.permissions)


async def switched_on(db: AsyncSession) -> bool:
    """The organization's `agent_standing_orders` switch, as a keep, a renewal and the worker read it. An
    absent row is off, as for every registry key. While the key is not in the registry it is off whatever
    a row says: nobody could turn off what an earlier build turned on."""
    if AGENT_STANDING_ORDERS_FLAG not in FEATURE_FLAG_REGISTRY:
        return False
    return bool(await db.scalar(select(FeatureFlag.enabled).where(FeatureFlag.key == AGENT_STANDING_ORDERS_FLAG)))


async def _on(db: AsyncSession) -> None:
    """What a keep and a renewal need on: the orders' own switch, the agent's, AI features and the
    AI-inference consent. Each has its word."""
    if not await switched_on(db):
        raise Refused("orders_off")
    if not await agent_switched_on(db):
        raise Refused("agent_off")
    if not await ai_features_enabled(db) or not (await get_or_create_settings(db)).ai_inference:
        raise Refused("ai_off")


async def _own(db: AsyncSession, order_id: UUID, principal: Principal) -> Any:
    """The caller's own order in the organization they act in, or the one 404."""
    for order in await orders.mine(db, principal.account.id):
        if order.id == order_id:
            return order
    raise Refused("no_order")


def _labels(state_reason: str | None, last_outcome: str | None) -> dict[str, str | None]:
    """The sentence code wrote for each of an order's two words."""
    reason = orders.REASONS.get(state_reason) if state_reason else None
    return {
        "state_label": reason[1] if reason else None,
        "last_outcome_label": (orders.OUTCOMES.get(last_outcome) or agent_runs.LABELS.get(last_outcome))
        if last_outcome
        else None,
    }


def _shown(order: Any) -> AgentOrderOut:
    """An order as its author reads it."""
    return AgentOrderOut(
        id=order.id,
        question=order.question,
        state=order.state,
        state_reason=order.state_reason,
        expired=order.expires_at <= datetime.now(UTC),
        created_at=order.created_at,
        renewed_at=order.renewed_at,
        expires_at=order.expires_at,
        next_run_at=order.next_run_at,
        from_run_id=order.from_run_id,
        last_run_id=order.last_run_id,
        last_run_at=order.last_run_at,
        last_outcome=order.last_outcome,
        last_answered_at=order.last_answered_at,
        misses=order.misses,
        **_labels(order.state_reason, order.last_outcome),
    )


def _listed(row: orders.Listed) -> AgentOrderListedOut:
    """An order as an administrator reads it: `orders.Listed`'s columns and what code says of two of them."""
    return AgentOrderListedOut(
        id=row.id,
        author=row.author_label,
        question=row.question,
        state=row.state,
        state_reason=row.state_reason,
        expired=row.expires_at <= datetime.now(UTC),
        created_at=row.created_at,
        expires_at=row.expires_at,
        last_outcome=row.last_outcome,
        last_run_at=row.last_run_at,
        **_labels(row.state_reason, row.last_outcome),
    )


def _sides(value: Any, read: Any) -> list[AgentFindingSideOut]:
    """One side of a stored change, as a list: empty when the place was not stated that time, and
    an entry for each value when two records share the place. `ran` is the stored text as it is."""
    if read is None:
        return []
    stated = zip(value, read, strict=True) if isinstance(read, list) else [(value, read)]
    return [AgentFindingSideOut(value=said, ran=how.get("ran"), coverage=how.get("coverage") or {}) for said, how in stated]


def _finding(shown: findings.Shown) -> AgentFindingOut:
    """A finding as `findings.read` gave it. One it withheld has nothing here but its id, its time and the word."""
    if shown.withheld is not None:
        return AgentFindingOut(id=shown.id, created_at=shown.created_at, withheld=shown.withheld)
    return AgentFindingOut(
        id=shown.id,
        created_at=shown.created_at,
        kind=shown.kind,
        run_id=shown.run_id,
        changes=[
            AgentFindingChangeOut(
                tool=change["tool"],
                record=change["record"],
                field=change["field"],
                how=findings.told(change),
                before=_sides(change["before"], change["before_read"]),
                after=_sides(change["after"], change["after_read"]),
            )
            for change in shown.changes or []
        ],
        provider=shown.provider or None,
        model=shown.model or None,
        tools=list(shown.tools or []),
    )


def _when(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


@router.post("", status_code=201, response_model=AgentOrderOut, responses={404: _REFUSED})
async def keep_order(
    body: AgentOrderKeep,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AgentOrderOut:
    """Keep an answered run of the caller's own as a standing order. The body is that run's id."""
    await _on(db)
    # Under the author's account row, as a disable moves it: the keep comes wholly before a disable,
    # which then stops the order it made (`orders.end_for_account`), or wholly after, and is refused.
    # The organization's lock first. The worker holds it while its run's row is written, and that
    # row's reference to the account waits on a FOR UPDATE of the account's row: a keep holding the
    # row while it waited for the lock would deadlock with the worker.
    await orders.lock(db)
    await lock_account_as_signed_in(db, principal)
    try:
        order = await orders.keep(db, body.run_id, _author(principal))
    except orders.OrderRefused as refused:
        raise Refused(refused.reason) from None
    audit(
        AuditAction.AGENT_ORDER_CREATED,
        target_type=TARGET,
        target_id=str(order.id),
        run_id=str(order.from_run_id),
        expires_at=_when(order.expires_at),
        permissions=list(order.permissions),
    )
    return _shown(order)


@router.get("", response_model=AgentOrdersOut)
async def my_orders(principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> AgentOrdersOut:
    """The caller's own orders in the organization they act in, the newest first."""
    return AgentOrdersOut(orders=[_shown(order) for order in await orders.mine(db, principal.account.id)])


@router.get("/all", response_model=AgentOrdersListedOut, dependencies=[Depends(_administrator)])
async def every_order(db: AsyncSession = Depends(get_db)) -> AgentOrdersListedOut:
    """Every order of the organization, for an administrator: who kept each, its question, its
    state and its last outcome word."""
    return AgentOrdersListedOut(orders=[_listed(row) for row in await orders.every(db)])


@router.post("/{order_id}/renew", response_model=AgentOrderOut, responses={404: _REFUSED})
async def renew_order(
    order_id: UUID,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AgentOrderOut:
    """Give the caller's own order another 30 days, as their session stands now."""
    await _own(db, order_id, principal)  # before a switch is read: an id that is not theirs never depends on one
    await _on(db)
    try:
        order = await orders.renew(db, order_id, _author(principal))
    except orders.OrderRefused as refused:
        raise Refused(refused.reason) from None
    audit(
        AuditAction.AGENT_ORDER_RENEWED,
        target_type=TARGET,
        target_id=str(order.id),
        expires_at=_when(order.expires_at),
        permissions=list(order.permissions),
    )
    return _shown(order)


@router.delete("/{order_id}", status_code=204, responses={404: _REFUSED})
async def delete_order(
    order_id: UUID,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the caller's own order, and with it its findings."""
    if not await orders.discard(db, order_id, principal.account.id):
        raise Refused("no_order")
    audit(AuditAction.AGENT_ORDER_DELETED, target_type=TARGET, target_id=str(order_id))


@router.get("/{order_id}/findings", response_model=AgentFindingsOut, responses={404: _REFUSED})
async def order_findings(
    order_id: UUID,
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AgentFindingsOut:
    """The findings of the caller's own order, the newest first. One read with a permission the
    caller no longer holds is given as its id, its time and the word."""
    await _own(db, order_id, principal)
    read = await findings.read(db, order_id, principal.account.id, _held(principal))
    return AgentFindingsOut(findings=[_finding(shown) for shown in read])


async def _here(db: AsyncSession, order_id: UUID) -> orders.Listed:
    """An order of the organization as the administrator's list holds it, or the 404."""
    for row in await orders.every(db):
        if row.id == order_id:
            return row
    raise Refused("no_order_here")


@router.post(
    "/{order_id}/stop",
    response_model=AgentOrderListedOut,
    dependencies=[Depends(_administrator)],
    responses={404: _REFUSED},
)
async def stop_order(order_id: UUID, db: AsyncSession = Depends(get_db)) -> AgentOrderListedOut:
    """An administrator's stop of any order of the organization. The order and its findings stay
    with their author, who can read and delete them and cannot renew it. An order that is stopped
    already is answered as it is, and nothing is written."""
    found = await _here(db, order_id)
    if await orders.stop(db, order_id):
        audit(
            AuditAction.AGENT_ORDER_STOPPED,
            target_type=TARGET,
            target_id=str(order_id),
            reason=orders.BY_ADMINISTRATOR,
            author=found.author_label,
        )
    return _listed(await _here(db, order_id))
