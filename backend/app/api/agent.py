"""The routes a signed-in person asks the agent through (#1169): start a run, read it, stop it.

A question starts a run and is answered 202 at once. The run works in a task this process holds,
so no request stays open while a model thinks, and the page asks for the run until it has ended.
One id names the run everywhere: its row (`app.agent.runs`), its grant (`app.core.run_grant`),
its two audit records and the work id AI Activity shows.

**Who.** A signed-in browser session, in an organization whose `agent` switch is on. A personal
API token, an MCP connection and a run's own reads are refused. There is no permission of its
own: a run reads with the read permissions its person holds, and a person with none starts no run.

**Who may ask is settled first.** The session, the organization the page names, the switch, then
the person: a second factor owed and no read permission are answered before the AI switches, the
card and the place are read, so someone who may not ask learns nothing of them.

**Where the model is.** Only the OpenAI-compatible card, at this machine or a private network, by
two rules that are the product's own and are called as they stand. `app.core.egress` judges the
card's host as it is written. `app.core.local_inference.pinned_address` then looks the name up,
once, when the question is asked: every address it answers with must be this machine's or a private
network's, and one of them is the address the run dials, for its model selection and for every
model call, whatever the name answers later. A call to a pinned address uses no proxy named in the
environment. Nothing here judges an address, and no sentence that names the card's address is
stored on a run or shown to the person who asked.

**One at a time.** One run on a pod and no queue: the next person is told to wait. A standing
order's run (`app.agent.worker`) holds the same place, and whoever asks meanwhile, its author
included, is told the same: the agent is answering another question.

**Who reads a run.** The person who asked, in the organization they asked in. A standing order's
run is its author's, who reads and stops it here as their own. Another person's run, another
organization's and an id nobody holds answer the same 404. A stored answer is refused
to its own asker once they hold fewer permissions than it was read with.

**Refusals.** Each has a status, a sentence a person reads (`detail`) and a word for a page
(`reason`): `REFUSALS`. A person's own 429 also names their run that is still going. Nobody is
told anything of another person's run but that the agent is busy.

**Endings.** Each writes the row once, ends the grant and frees the place: an answer, a stop the
run names, the person's stop, the switch turned off or the card saved again or removed (the run
ends at its next model call), the application stopping, and a fault. A run stopped or faulted
part-way keeps the calls it had made and its counts, up to the moment its result is written; from
then a stop only waits, as it does while a fault's ending is written. A run does not stop when the
page is left.

**One end record.** `agent.run.ended` is written by whichever write ended the row, with the word
and the counts that write put there. A task whose write ended nothing writes no record: another
process settled the row and recorded it, or the row is still running and whoever settles it will.
An ending's write is given ENDING_SECONDS; past that the place is freed and the row is left to be
settled.
"""

import asyncio
import logging
import time
import traceback
import uuid
from collections.abc import Coroutine
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import runs as agent_runs
from app.agent.run import AGENT_OFF, INTERNAL_ERROR, OUTCOMES, RUN_SECONDS, Counts, ModelTarget, Run, run_question
from app.ai.providers import Provider
from app.api.ai import judged_endpoint
from app.api.changes_prompt import chosen_config
from app.core import run_grant
from app.core.ai import AIRefused, ai_features_enabled
from app.core.ai_configs import list_configs, saved_config
from app.core.auth import (
    MFA_ENROLMENT_REQUIRED,
    Principal,
    current_principal,
    order_refusal,
    order_standing,
    require_session,
)
from app.core.database import get_db, session_for_tenant
from app.core.egress import BlockedBaseUrl, _is_local_host
from app.core.feature_flags import AGENT_FLAG
from app.core.local_inference import pinned_address
from app.core.ollama import select_model, selected
from app.core.sharing import get_or_create_settings
from app.mcp.dispatch import Dispatcher
from app.models.schema import FeatureFlag
from app.schemas.agent import (
    AgentAnswerOut,
    AgentCountsOut,
    AgentQuestion,
    AgentRefusalOut,
    AgentRequestRefusedOut,
    AgentRunOut,
    AgentTrailOut,
)

logger = logging.getLogger(__name__)

# The sentences a person can meet here (ruled 2026-12-20). The two a grant refuses with are
# `app.core.run_grant`'s.
FLAG_OFF = AGENT_OFF  # also the sentence of a run the switch ended
ORGANIZATION_CHANGED = "Your active organization changed. Reload the page before you ask again."
NO_CARD = (
    "The agent needs a saved OpenAI-compatible card with one of its listed models. An administrator adds it under Settings › AI."
)
NOT_LOCAL = (
    "The agent runs only on a model on this machine or a private network. The OpenAI-compatible card points somewhere else."
)
OWN_RUN = "Your last question is still being answered. Wait for it or stop it, then ask again."
OTHER_RUN = (
    f"The agent is answering another question. It takes one at a time, and each ends within {RUN_SECONDS:g} seconds. "
    "Ask again then."
)
PERMISSIONS_LOWERED = "This answer was read with permissions this account no longer holds."
ELSEWHERE = "This run is held by another LoonInspect process. It ends on its own within three minutes."
AI_OFF = OUTCOMES["ai_off"][0]
NOT_FOUND = "Run not found"
# The sentence of a run that ends as `card_changed`.
CARD_CHANGED = (
    "The OpenAI-compatible card was changed or removed while this question was being answered, so nothing more was sent "
    "to its model. Ask again."
)

# How long the card's address may take to judge and its model to choose, before the run's own clock.
SETUP_SECONDS = 10.0
# How long one write of a run's ending, or the close of its reads, may take. Past it the place is
# freed, and a row left running is settled later.
ENDING_SECONDS = 10.0
# A test's stand-in for the model server. None dials the card.
transport_override = None


async def switched_on(db: AsyncSession) -> bool:
    """The organization's `agent` switch. An absent row is off, as for every registry key."""
    return bool(await db.scalar(select(FeatureFlag.enabled).where(FeatureFlag.key == AGENT_FLAG)))


# Each refusal of these routes: its word for a page, its status and the sentence a person reads.
# The three a grant refuses with are `app.core.run_grant`'s words and sentences.
REFUSALS: dict[str, tuple[int, str]] = {
    "not_a_session": (403, run_grant.SESSION_ONLY),
    "organization_changed": (409, ORGANIZATION_CHANGED),
    "agent_off": (409, FLAG_OFF),
    "ai_off": (409, AI_OFF),
    "no_card": (409, NO_CARD),
    "card_not_local": (409, NOT_LOCAL),
    "own_run": (429, OWN_RUN),
    "other_run": (429, OTHER_RUN),
    "second_factor_owed": (403, MFA_ENROLMENT_REQUIRED),
    "no_read_permissions": (403, run_grant.NO_READ_PERMISSIONS),
    "not_found": (404, NOT_FOUND),
    "permissions_lowered": (403, PERMISSIONS_LOWERED),
    "held_elsewhere": (409, ELSEWHERE),
}


class Refused(HTTPException):
    """One refusal of `REFUSALS`. An HTTPException, so whatever reads a status and a detail from
    one still does; `refusal_response` adds the word. `run_id` goes only with `own_run`."""

    def __init__(self, reason: str, run_id: UUID | None = None) -> None:
        status, sentence = REFUSALS[reason]
        super().__init__(status_code=status, detail=sentence)
        self.reason = reason
        self.run_id = run_id


async def refusal_response(_: Request, refused: Refused) -> JSONResponse:
    """The body of a refusal: the sentence, its word, and the caller's own run when there is one."""
    body = AgentRequestRefusedOut(detail=refused.detail, reason=refused.reason, run_id=refused.run_id)
    return JSONResponse(
        status_code=refused.status_code,
        content=body.model_dump(mode="json", by_alias=True, exclude_none=True),
        headers={"Cache-Control": "no-store"},
    )


_session = require_session(run_grant.SESSION_ONLY)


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
    """A page names the organization it shows. When that is no longer the session's, nothing of a
    run is started, read or stopped. Before the switch, which would be the other organization's."""
    if expected is not None and expected != principal.tenant_id:
        raise Refused("organization_changed")


async def _switched_on(db: AsyncSession = Depends(get_db)) -> None:
    """Every route here: the organization's switch, before anything of a run is read."""
    if not await switched_on(db):
        raise Refused("agent_off")


def _not_stored(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


_REFUSED = {"model": AgentRequestRefusedOut, "description": "Refused: `detail` is the sentence, `reason` its word."}
router = APIRouter(
    prefix="/api/agent",
    tags=["agent"],
    # In this order: a token is refused before anything is read, and an organization that changed
    # before the switch.
    dependencies=[Depends(_session_only), Depends(_same_organization), Depends(_switched_on), Depends(_not_stored)],
    responses={403: _REFUSED, 409: _REFUSED},
)


def _shown(row: Any, going: bool = False) -> AgentRunOut:
    """The run as the person who asked may read it. `going` is a run this process still holds: its
    row is written an instant before its task is done, and until then it reads as running. So a
    run that reads as ended here is over: its grant has ended and its place is free."""
    if row.outcome is None or going:
        return AgentRunOut(id=row.id, status="running", question=row.question, asked_at=row.started_at)
    stored = row.answer or {}
    return AgentRunOut(
        id=row.id,
        status="ended",
        outcome=row.outcome,
        outcome_label=agent_runs.LABELS.get(row.outcome),
        question=row.question,
        asked_at=row.started_at,
        ended_at=row.finished_at,
        provider=row.provider or None,
        model=row.model or None,
        answer=AgentAnswerOut.model_validate(stored) if stored.get("outcome") == "answered" else None,
        refusal=AgentRefusalOut.model_validate(stored["refusal"]) if stored.get("refusal") else None,
        detail=row.detail,
        trail=[AgentTrailOut.model_validate(entry) for entry in row.trail or []],
        calls_left_out=row.calls_left_out,
        answer_trimmed=row.answer_trimmed,
        counts=AgentCountsOut(
            model_calls=row.model_calls,
            tool_calls=row.tool_calls,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            seconds=row.seconds,
        ),
    )


async def _own(db: AsyncSession, run_id: UUID, principal: Principal) -> Any:
    """The caller's own run in the organization they act in, or the one 404."""
    row = await agent_runs.read(db, run_id, principal.account.id)
    if row is None:
        raise Refused("not_found")
    return row


def _still_permitted(row: Any, principal: Principal) -> None:
    """A run read with permissions its person has since lost is not shown to them again."""
    if not set(row.permissions or []) <= {str(permission) for permission in principal.permissions}:
        raise Refused("permissions_lowered")


def _may_ask(principal: Principal) -> None:
    """The grant's own two refusals of a person, asked before anything of the organization's AI is
    read. The grant decides again when it is made."""
    if principal.mfa_enrolment_required:
        raise Refused("second_factor_owed")
    if not frozenset(principal.permissions) & run_grant.RUN_PERMISSIONS:
        raise Refused("no_read_permissions")


async def _card(db: AsyncSession) -> tuple[Any, str]:
    """The saved card the agent may run on and the one address its run dials, or the refusal. The
    card is read from the database and its name is looked up once; nothing is dialled. A name that
    cannot be looked up, or that answers with any address that is not this machine's or a private
    network's, is refused as a card that points somewhere else."""
    provider = Provider.openai_compatible
    if not any(saved.provider == provider.value for saved in await list_configs(db)):
        raise Refused("no_card")
    card = await chosen_config(db, provider)
    host = urlsplit(card.base_url).hostname
    if not host or not _is_local_host(host):
        raise Refused("card_not_local")
    try:
        return card, await pinned_address(card.base_url)
    except BlockedBaseUrl:
        raise Refused("card_not_local") from None


def _asked_from(request: Request) -> dict[str, Any]:
    """What a run's reads keep of the request that asked: where it came from, its user agent and
    its request id. Not the scope itself, which holds the session's cookie and the principal."""
    scope = request.scope
    kept = [(name, value) for name, value in scope.get("headers", []) if name in {b"user-agent", b"x-request-id"}]
    where = {key: scope[key] for key in ("type", "asgi", "http_version", "scheme", "server", "client") if key in scope}
    return {**where, "headers": kept}


def _record_end(grant: run_grant.RunGrant, outcome: str, counts: Counts | None = None) -> None:
    agent_runs.record_end(
        grant.run_id,
        grant.acting_tenant_id,
        grant.account_id,
        outcome,
        email=grant.email,
        model_calls=counts.model_calls if counts else 0,
        tool_calls=counts.tool_calls if counts else 0,
        order_id=grant.order_id,
    )


def _where(fault: BaseException) -> str:
    """A fault as a log line may hold it: its type and the line that raised it. Never its text, which
    can hold a question, what a tool returned, or the values of a statement the database refused."""
    raised = traceback.extract_tb(fault.__traceback__)
    return type(fault).__name__ + (f" at {Path(raised[-1].filename).name}:{raised[-1].lineno}" if raised else "")


_left_behind: set[asyncio.Task] = set()


def _leave(work: asyncio.Task) -> None:
    """Cancel work that is not waited for, and keep it until it is done: what it waits on may never
    answer. Its fault, if it ends with one, is read here so that the loop does not log its text."""
    work.cancel()
    _left_behind.add(work)
    work.add_done_callback(lambda done: (_left_behind.discard(done), done.cancelled() or done.exception()))


async def _within(seconds: float, work: Coroutine[Any, Any, Any]) -> Any:
    """What `work` returns, or TimeoutError once it has taken `seconds`. Then it is cancelled and
    left behind, not waited for: a wait for work to unwind is as long as the stall it was cut for."""
    working = asyncio.ensure_future(work)
    try:
        done, _ = await asyncio.wait({working}, timeout=seconds)
    except asyncio.CancelledError:
        _leave(working)
        raise
    if not done:
        _leave(working)
        raise TimeoutError
    return working.result()


async def _write(grant: run_grant.RunGrant, ending, *given: Any) -> bool:
    """One ending on the run's row, in a session of its own: the request's has closed, and a
    cancelled run's is not to be trusted. True when this write is the one that ended the row: the
    first ending holds, and it may be another process's. False for that, and for a write that
    failed or was not done in ENDING_SECONDS: a row left running is settled by the nightly step or
    the person's next read."""

    async def write() -> bool:
        async with session_for_tenant(grant.acting_tenant_id) as db:
            return bool(await ending(db, *given))

    try:
        return await _within(ENDING_SECONDS, write())
    except Exception as fault:
        logger.error(
            "an agent run's ending was not written: %s (run %s); a row left running is settled later",
            _where(fault),
            grant.run_id,
        )
        return False


async def _finished(grant: run_grant.RunGrant, run: Run) -> bool:
    """Write what a run returned, and the end record when that write is the one that ended the row."""
    ended = await _write(grant, agent_runs.finish, run)
    if ended:
        _record_end(grant, run.outcome, run.counts)
    return ended


async def _cut(grant: run_grant.RunGrant, word: str, so_far: Run | None = None) -> bool:
    """End a run that returned nothing under `word`, keeping what it had done, and write the end
    record when this write is the one that ended the row."""
    ended = await _write(grant, agent_runs.end, grant.run_id, word, so_far)
    if ended:
        _record_end(grant, word, so_far.counts if so_far else None)
    return ended


def _shown_host(url: str) -> str | None:
    """The card's host as the model door's own sentences show it. httpx decodes a name written in
    its encoded form (`xn--`), so the sentence can hold letters the card's address does not. None
    when httpx cannot read the name at all."""
    try:
        return httpx.URL(url).host
    except (httpx.InvalidURL, UnicodeError):
        return None


def _unaddressed(run: Run, card: Any, address: str) -> Run:
    """The run without a sentence that says where its model is: the card's host as written or as
    the model door shows it, or the address dialled. The person who asked may not be one who may
    read the card. The log keeps the sentence, for whoever runs the deployment."""
    named = (urlsplit(card.base_url).hostname, _shown_host(card.base_url), address)
    said = (run.detail or "").casefold()  # a sentence can carry the name as it was typed
    if not any(name and name.casefold() in said for name in named):
        return run
    logger.warning("an agent run's ending named its card's address and is kept without it: %s", run.detail)
    return replace(run, detail=None)


async def _card_changed(db: AsyncSession, saved_at: Any) -> bool:
    """Whether the saved card is no longer the one a run began with: saved since, or removed. No
    administrator then stands behind the address, key and model the run holds. Every save moves the
    stamp, one that changes nothing included, and a measured context window does not. Explain and
    patch-plan research ask the same."""
    latest = await saved_config(db, Provider.openai_compatible)
    return latest is None or latest.updated_at != saved_at


async def _order_ended(grant: run_grant.RunGrant) -> bool:
    """Whether a standing order's run may send nothing more: the rule each of its reads is held to
    (`order_standing`), asked of its model calls too. A person's run is held to it by its reads alone
    (docs/auth-design.md §4.11). In a session of its own: that function binds it to the account's home."""
    if grant.order_id is None:
        return False
    async with session_for_tenant(grant.acting_tenant_id) as own:
        _, _, refused = await order_standing(own, grant)
    if refused is None:
        return False
    logger.warning(
        "a standing order's run ended before its next model call, and nothing more was sent to its model: %s",
        order_refusal(refused).replace("; nothing was read", ""),  # written for a read, and the run may have read
        extra={
            "reason": refused,
            "run_id": str(grant.run_id),
            "account_id": grant.account_id,
            "order_id": str(grant.order_id),
        },
    )
    return True


async def _target(db: AsyncSession, run_id: UUID, card: Any, address: str) -> ModelTarget | Run:
    """Where the run's model is, or the run's ending when the card cannot be used now. `address` is
    the one the card's name was pinned to: the model selection dials it, and so will the run."""
    provider, key, named = Provider.openai_compatible, card.api_key_encrypted, {"run_id": str(run_id)}

    def ended(outcome: str, detail: str | None = None) -> Run:
        return Run(run_id, outcome, provider.value, card.model, detail=detail)

    try:
        async with asyncio.timeout(SETUP_SECONDS):
            wire, base, destination, host = await judged_endpoint(provider, card.host_reach, card.base_url, carries_key=bool(key))
            if card.ollama_policy:
                # Such a card is asked which model it has loaded, with its key, before any model call.
                if await _card_changed(db, card.updated_at):
                    return ended("card_changed", CARD_CHANGED)
                await db.commit()  # asking waits for a slot, and holds no pooled connection meanwhile
            selection = await select_model(
                db,
                provider=provider,
                pinned=card.model,
                policy=card.ollama_policy,
                base=base,
                destination=destination,
                host=host,
                key=key,
                transport=transport_override,
                connect_ip=address,
                gate_at_admission=True,
            )
            model = selected(selection)
    except TimeoutError:
        logger.warning("an agent run could not use its card: not judged in %g seconds", SETUP_SECONDS, extra=named)
        return ended("model_error")
    except HTTPException as refused:
        if isinstance(refused.__cause__, AIRefused):
            return ended("ai_off", str(refused.__cause__))
        if refused.status_code == 429:
            return ended("busy", refused.detail)
        if refused.status_code == 409:  # a sentence of the product's own about the model
            return ended("model_error", refused.detail)
        # Any other refusal is about the card's address, and names it. The log says so for whoever
        # runs the deployment; the person who asked is not shown it.
        logger.warning("an agent run could not use its card: %s", refused.detail, extra=named)
        return ended("model_error")
    return ModelTarget(provider, wire, base, destination, model, api_key=key, host_header=host, config=card, connect_ip=address)


async def _answer(
    place: agent_runs.Held,
    grant: run_grant.RunGrant,
    card: Any,
    address: str,
    question: str,
    asked_from: dict[str, Any],
    app: Any,
) -> None:
    """The run's task: one question to one ending on the row, and that ending's record. Bounded by
    the grant's own time, past which nothing could be read."""
    place.entered = True
    run_id, tenant = grant.run_id, grant.acting_tenant_id
    dispatcher = Dispatcher(app)
    did: list[Run] = []  # what the run has done, handed on until its ending is written

    async def read(method: str, path: str, *, params=None, json=None):
        return await dispatcher.read(asked_from, grant, method, path, params=params, json=json)

    try:
        async with asyncio.timeout(max(0.0, grant.deadline - time.monotonic())), session_for_tenant(tenant) as db:
            saved_at = card.updated_at  # taken now: a later read of the card must not move what it is compared with

            async def still_on() -> bool:
                return await switched_on(db)

            async def stopped_by() -> tuple[str, str | None] | None:
                if await _card_changed(db, saved_at):
                    return "card_changed", CARD_CHANGED
                return ("access_ended", None) if await _order_ended(grant) else None

            run = await _target(db, run_id, card, address)
            if isinstance(run, ModelTarget):
                run = await run_question(
                    db,
                    question,
                    target=run,
                    request=read,
                    permissions={str(permission) for permission in grant.permissions},
                    transport=transport_override,
                    run_id=run_id,
                    unfinished=did,
                    switched_on=still_on,
                    stopped_by=stopped_by,
                )
            # The run has returned. From here a stop only waits, and the first ending holds.
            place.returned = True
            run = _unaddressed(run, card, address)
            did.append(run)
        await _finished(grant, run)
    except asyncio.CancelledError:
        await _cut(grant, place.ending, *did[-1:])
        raise
    except Exception as fault:
        logger.error("an agent run failed: %s (run %s)", _where(fault), run_id)
        # The run is over, as one that returned is. A stop from here only waits: cancelled, this
        # write would be dropped and the row left running with nothing of what the run did.
        place.returned = True
        await _cut(grant, INTERNAL_ERROR, *did[-1:])
    finally:
        await _within(ENDING_SECONDS, dispatcher.close())


_settling: set[asyncio.Task] = set()


def _over(place: agent_runs.Held, grants: ExitStack, grant: run_grant.RunGrant, task: asyncio.Task) -> None:
    """The task is done, however it ended: the grant ends and the place is free. A done task's
    callback and not the task's own last line, so that a task cancelled before it ran a line is
    closed too; that one has written no ending, so its row is written from here, and recorded."""
    grants.close()
    agent_runs.give_back(place.run_id)
    if task.cancelled():
        if not place.entered:
            late = asyncio.ensure_future(_cut(grant, place.ending))
            _settling.add(late)
            late.add_done_callback(_settling.discard)
    elif (fault := task.exception()) is not None:
        logger.error("an agent run's task failed: %s (run %s)", _where(fault), place.run_id)


@router.post("/runs", status_code=202, response_model=AgentRunOut, responses={429: _REFUSED})
async def start_run(
    payload: AgentQuestion,
    request: Request,
    expected: UUID | None = Header(default=None, alias="X-Expected-Tenant-ID"),
    principal: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
) -> AgentRunOut:
    """Start a run for one question. Nothing of a run is written before the grant is made; reading
    the consent makes the organization's settings row with its defaults when there is none."""
    if expected is None:  # a start names its organization; one that names another is refused above
        raise Refused("organization_changed")
    _may_ask(principal)
    if not await ai_features_enabled(db) or not (await get_or_create_settings(db)).ai_inference:
        raise Refused("ai_off")
    card, address = await _card(db)

    run_id = uuid.uuid4()
    try:
        place = agent_runs.take(run_id, principal.account.id, principal.tenant_id)
    except agent_runs.Busy as busy:
        raise (Refused("own_run", busy.run_id) if busy.own else Refused("other_run")) from None
    grants, grant, rowed = ExitStack(), None, False
    try:
        try:
            grant = grants.enter_context(run_grant.acting_for(principal, run_id))
        except run_grant.RunRefused as no_grant:
            raise Refused(no_grant.reason) from None
        await agent_runs.start(
            db,
            run_id,
            account_id=principal.account.id,
            question=payload.question,
            permissions=(str(permission) for permission in grant.permissions),
        )
        rowed = True
        shown = _shown(await _own(db, run_id, principal))
        place.task = asyncio.create_task(
            _answer(place, grant, card, address, payload.question, _asked_from(request), request.app),
            name=f"agent-run-{run_id}",
        )
    except BaseException:
        # No task holds the run, so this request closes what it opened.
        grants.close()
        agent_runs.give_back(run_id)
        if grant is not None and rowed:
            # A row this request wrote a moment ago, ended and recorded as any other.
            await _cut(grant, INTERNAL_ERROR)
        elif grant is not None:
            # The start is recorded with the grant. No row was written, so nothing settles it later.
            _record_end(grant, INTERNAL_ERROR)
        raise
    place.task.add_done_callback(lambda task: _over(place, grants, grant, task))
    return shown


@router.get("/runs/{run_id}", response_model=AgentRunOut, responses={404: _REFUSED})
async def read_run(
    run_id: UUID, principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
) -> AgentRunOut:
    """The caller's own run. One left running by a process that stopped reads as interrupted."""
    row = await _own(db, run_id, principal)
    if row.outcome is None and agent_runs.held(run_id) is None and await agent_runs.settle(db, only=run_id):
        await db.refresh(row)
    _still_permitted(row, principal)
    return _shown(row, going=agent_runs.held(run_id) is not None)


@router.post("/runs/{run_id}/stop", response_model=AgentRunOut, responses={404: _REFUSED})
async def stop_run(
    run_id: UUID, principal: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
) -> AgentRunOut:
    """End the caller's own run. One that has ended comes back as it is."""
    row = await _own(db, run_id, principal)
    if row.outcome is None:
        if not await agent_runs.stop(run_id):
            # Not held here: it ended a moment ago, a process that stopped left it, or another holds it.
            await db.refresh(row)
            if row.outcome is None and not await agent_runs.settle(db, only=run_id):
                raise Refused("held_elsewhere")
        await db.refresh(row)
    _still_permitted(row, principal)
    return _shown(row, going=agent_runs.held(run_id) is not None)
