"""Standing orders: a question the agent asks again every 24 hours for the person who kept it (#1169).

**What is kept.** Never typed text. A person keeps a run of their own that ended `answered` in the
last KEPT_WITHIN, by its id; the order takes that run's question, its read permissions, and its
checked facts as the first answer to compare with. So an order never holds a question that a
signed-in person did not ask and the check did not pass. A run that read with a permission its
person has since lost is not kept, as a read of that run refuses it, and the row keeps what its
stored answer was read with.

**What a kept fact says of its call.** A returned fact holds no arguments: the model chose those
values, and a run keeps them only on its trail, as text. `kept_facts` gives each fact that text
(`ran`) as the trail holds it, and it is the one function that makes an answer for an order, at the
keep and for every run recorded after it (`app.agent.findings`). The text is never read back into
an object that is stored.

**What the row stands for.** With nobody signed in, the row is what a run is granted from: the
account, its home organization, and how that session had signed in, when it was made, the
credential generation and the read permissions as they stood at the keep or the last renewal. A
renewal is one press from a signed-in session and writes all four again, so none was read more than
LIFE ago. When the session was made is what an administrator's removal of the author's second
factor or passkeys is compared with: that removal ends every session the account has, and an order
kept or last renewed from one of them reads nothing until a renewal from a session made since
(`app.core.auth.order_standing`).

**The limits.** PER_PERSON for a person in an organization and PER_ORGANIZATION for the
organization. A paused order counts; a stopped or an expired one does not. Both counts are read and
written under one lock for the organization, so two presses at once cannot both pass.

**Who reads a row.** The database's policy knows the organization and not the person. `mine`,
`renew` and `discard` take the account and touch only its rows. `every` is the administrator's
list: who kept each order, its question, its state and its last outcome word, and never an answer.

**When it runs** (`app.agent.worker`). `due` names the order that has waited longest, `claim` holds
it for one run under the same lock as the limits, with the organization's budget read under it,
and `release` gives it back with its next run INTERVAL after the claim. A refused grant that only
its author can put right holds the order (`hold`) until a renewal.

**A disable ends them.** An administrator's disable of an account stops every order it holds, in
every organization, in the disable's own transaction (`end_for_account`). Enabling the account again
brings none back: a stopped order is never renewed and never runs again.

**How long.** A stopped order (an administrator's stop, or its account's disable) goes, with its
findings, KEPT_AFTER its stop; one that expired goes KEPT_AFTER its expiry, unless its author renews
it first (`purge`, nightly).

Each write commits, but for `claim`, whose caller commits it with the run's row. A refusal undoes
only what the call itself began, lock included, and leaves the caller's session as it found it.
Nothing here reads a flag: whether standing orders are on in an organization is its caller's to ask.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, or_, select, text, update
from sqlalchemy import delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import runs
from app.core.database import bound_tenant_id
from app.core.run_grant import RUN_PERMISSIONS
from app.core.tenancy import TENANT_GUC
from app.models.schema import AgentOrder, Tenant

# The most orders that count for one person in an organization, and for the organization.
PER_PERSON = 3
PER_ORGANIZATION = 10
# An order's run is due this long after it was kept, and then this long after each run began.
INTERVAL = timedelta(hours=24)
# How long an order lasts from the keep or the last renewal.
LIFE = timedelta(days=30)
# How old the answered run an order is kept from may be, from its end.
KEPT_WITHIN = timedelta(minutes=15)
# How long a stopped or expired order is kept, from its stop or its expiry (ruled 2026-12-20).
KEPT_AFTER = timedelta(days=30)

# The one outcome word of a run that holds a checked answer.
ANSWERED = "answered"

ACTIVE = "active"
PAUSED = "paused"
STOPPED = "stopped"
STATES = (ACTIVE, PAUSED, STOPPED)
# Why an order is not active, as `state_reason` holds it: the state each word goes with and the
# sentence a page shows.
NO_CHECKED_ANSWER = "no_checked_answer"
BY_ADMINISTRATOR = "administrator"
ACCOUNT_DISABLED = "account_disabled"
# The words a run's grant is refused with that only the author can put right, by renewing the order
# from a sign-in that answers them (`app.core.auth.order_standing`). The order waits for that renewal.
WAITING: dict[str, str] = {
    "generation": "Paused: the password of the account that kept it was changed or reset since it was kept or last "
    "renewed. Its author renews it from a new sign-in.",
    "session_ended": "Paused: an administrator removed the second factor or the passkeys of the account that kept it, "
    "which ended the sign-in it was kept or last renewed from. Its author renews it from a new sign-in.",
    "second_factor_owed": "Paused: this organization requires two-step sign-in, and the sign-in it was kept or last "
    "renewed from does not answer that. Its author sets it up on My Account, signs in with it and renews the order.",
    "inactive": "Paused: the account that kept it is not active. Its author renews it once the account is active again.",
    "membership": "Paused: the account that kept it no longer holds a membership in this organization. Its author "
    "renews it once it holds one again.",
    "no_permissions": "Paused: the account that kept it holds none of the read permissions it was kept with. Its "
    "author renews it once their roles hold one.",
}
REASONS: dict[str, tuple[str, str]] = {
    NO_CHECKED_ANSWER: (PAUSED, "Paused: its last runs gave no answer that passed the check. Renew it to try again."),
    BY_ADMINISTRATOR: (STOPPED, "Stopped by an administrator"),
    ACCOUNT_DISABLED: (
        STOPPED,
        "Stopped: the account that kept it was disabled. Enabling the account again does not bring it back; "
        "its author keeps the question again.",
    ),
    **{word: (PAUSED, sentence) for word, sentence in WAITING.items()},
}
# A word an order's last outcome can hold that no run wrote: the organization's budget for standing
# orders had no room, so no run started. It is not a miss, and the order stays due.
BUDGET = "budget"
OUTCOMES: dict[str, str] = {
    BUDGET: "Not run: this organization's standing orders have used their model budget for the last 24 hours. "
    "It runs when there is room.",
}

# Why an order was not kept or renewed: the word, and the sentence for the person who pressed.
REFUSALS: dict[str, str] = {
    "no_run": "No run of yours with that id is kept here. Ask the question again, then keep it.",
    "permissions_lowered": "This answer was read with permissions this account no longer holds.",
    "not_answered": "Only a question that has just been answered can be kept, and that run did not end with a checked answer.",
    "too_old": f"That answer is more than {KEPT_WITHIN // timedelta(minutes=1)} minutes old. Ask it again, then keep it.",
    "already_kept": "A standing order was already kept from that run.",
    "person_limit": f"You have {PER_PERSON} standing orders here, the most one person can keep. Delete one first.",
    "organization_limit": (
        f"This organization has {PER_ORGANIZATION} standing orders, the most it can hold. One has to be deleted or expire first."
    ),
    "no_order": "No standing order of yours has that id.",
    "stopped": "This standing order was stopped, by an administrator or when its account was disabled, so it cannot be "
    "renewed. Delete it, then keep the question again.",
    "no_read_permissions": "Your roles here hold none of the read permissions a standing order's run needs.",
}

_READS = frozenset(permission.value for permission in RUN_PERMISSIONS)


class OrderRefused(Exception):
    """An order was not kept or renewed. `reason` is a word of REFUSALS and `detail` its sentence."""

    def __init__(self, reason: str) -> None:
        super().__init__(REFUSALS[reason])
        self.reason = reason
        self.detail = REFUSALS[reason]


@dataclass(frozen=True)
class Author:
    """The signed-in person keeping or renewing an order, as their session stands at that press."""

    account_id: str
    home_tenant_id: uuid.UUID
    label: str  # the email, as an audit actor's label is written
    auth_method: str  # how this session signed in: its row's `auth_method`, not a principal's, which says "session"
    session_created_at: datetime  # when this session was made: its row's `created_at`, never the time of the press
    credential_generation: int
    permissions: frozenset[str]  # what the person holds in the session's organization


@dataclass(frozen=True)
class Listed:
    """One row of the administrator's list. It has no field for an answer, a fact or a permission."""

    id: uuid.UUID
    author_label: str
    question: str
    state: str
    state_reason: str | None
    created_at: datetime
    expires_at: datetime
    last_outcome: str | None
    last_run_at: datetime | None


async def _lock(db: AsyncSession) -> None:
    """Hold the organization's keeps and renewals until this transaction ends."""
    material = f"agent-orders\x00{bound_tenant_id(db)}"
    key = int.from_bytes(hashlib.blake2b(material.encode(), digest_size=8).digest(), signed=True)
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


async def lock(db: AsyncSession) -> None:
    """`_lock`, for a caller that must hold the organization's lock before a lock of its own. The
    keep's route takes it before its author's account row: the worker holds it while its run's row
    is written, and that row's reference to the account waits on a lock of the account's row."""
    await _lock(db)


async def _room(db: AsyncSession, account_id: str, now: datetime) -> None:
    """Refuse unless one more order fits the person's limit and the organization's. Under `_lock`."""
    counted = select(func.count()).select_from(AgentOrder).where(AgentOrder.state != STOPPED, AgentOrder.expires_at > now)
    if (await db.scalar(counted.where(AgentOrder.account_id == account_id)) or 0) >= PER_PERSON:
        raise OrderRefused("person_limit")
    if (await db.scalar(counted) or 0) >= PER_ORGANIZATION:
        raise OrderRefused("organization_limit")


def _reads(permissions: Iterable[str]) -> list[str]:
    """The read permissions a run may use, of those given. Empty is refused."""
    cut = sorted(set(permissions) & _READS)
    if not cut:
        raise OrderRefused("no_read_permissions")
    return cut


def kept_facts(answer: Mapping[str, Any] | None, trail: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """An answered run's checked facts as an order keeps them: each as the run's row holds it, and
    with it `ran`, what its call ran with. `answer` and `trail` are the run row's own.

    `ran` is the trail's text for the fact's call, as it is: what the tool ran with after the
    bridge's page bound, never what the model wrote. It is one line of compact JSON with the
    trail's escapes, at most `run.TRAIL_CHARS` characters; one that was longer is cut, ends in `…`
    and is no longer JSON. None for a fact whose call the trail does not list. The fact's own
    `arguments` stays as the run returned it, empty."""
    ran = {entry.get("call"): entry.get("ran") for entry in trail or () if entry.get("call") is not None}
    return [{**fact, "ran": ran.get(fact.get("call"))} for fact in (answer or {}).get("facts") or ()]


async def keep(db: AsyncSession, run_id: uuid.UUID, author: Author) -> AgentOrder:
    """Keep the author's own run `run_id` as an order in the session's organization.

    Refused (`OrderRefused`) unless that run is theirs, here, read with nothing the author has
    since lost, ended `answered` with facts no more than KEPT_WITHIN ago, was not kept already, and
    both limits have room. The order's permissions are the ones that run read with; nothing is
    worked out again."""
    kept = await runs.read(db, run_id, author.account_id)
    if kept is None:
        raise OrderRefused("no_run")
    read_with = sorted(set(kept.permissions or []))
    if not set(read_with) <= author.permissions:  # asked before anything of the answer is said
        raise OrderRefused("permissions_lowered")
    facts = kept_facts(kept.answer, kept.trail) if kept.outcome == ANSWERED else None
    if not facts or kept.finished_at is None:
        raise OrderRefused("not_answered")
    now = datetime.now(UTC)
    if now - kept.finished_at > KEPT_WITHIN:
        raise OrderRefused("too_old")
    order = AgentOrder(
        account_id=author.account_id,
        home_tenant_id=author.home_tenant_id,
        author_label=author.label,
        question=kept.question,
        from_run_id=run_id,
        auth_method=author.auth_method,
        session_created_at=author.session_created_at,
        credential_generation=author.credential_generation,
        permissions=_reads(kept.permissions),
        state=ACTIVE,
        created_at=now,
        expires_at=now + LIFE,
        next_run_at=now + INTERVAL,
        last_answer=facts,
        last_answer_permissions=read_with,
        last_answered_at=kept.finished_at,
    )
    async with db.begin_nested():  # a refusal below gives the lock back
        await _lock(db)
        if await db.scalar(select(AgentOrder.id).where(AgentOrder.from_run_id == run_id)) is not None:
            raise OrderRefused("already_kept")
        await _room(db, author.account_id, now)
        db.add(order)
    await db.commit()
    return order


async def renew(db: AsyncSession, order_id: uuid.UUID, author: Author) -> AgentOrder:
    """Give the author's own order another LIFE from now, as their session stands now.

    Writes how the session signed in, when it was made, the credential generation and the read
    permissions again, makes a paused order active and clears its misses. Refused (`OrderRefused`)
    for an order that is not theirs, one an administrator stopped, an author with no read
    permission, and an expired order when a limit has no room for it. The write is one conditional
    UPDATE, so a stop that commits first holds."""
    permissions = _reads(author.permissions)
    own = (AgentOrder.id == order_id, AgentOrder.account_id == author.account_id)
    async with db.begin_nested():  # a refusal below gives the lock back
        await _lock(db)
        found = (await db.execute(select(AgentOrder.state, AgentOrder.expires_at).where(*own))).first()
        if found is None:
            raise OrderRefused("no_order")
        now = datetime.now(UTC)
        if found.state != STOPPED and found.expires_at <= now:
            await _room(db, author.account_id, now)  # expired, so it is not one of the counted
        renewed = await db.execute(
            update(AgentOrder)
            .where(*own, AgentOrder.state != STOPPED)
            .values(
                author_label=author.label,
                auth_method=author.auth_method,
                session_created_at=author.session_created_at,
                credential_generation=author.credential_generation,
                permissions=permissions,
                state=ACTIVE,
                state_reason=None,
                misses=0,
                renewed_at=now,
                expires_at=now + LIFE,
            )
        )
        if not renewed.rowcount:
            raise OrderRefused("stopped")
    await db.commit()
    return await db.scalar(select(AgentOrder).where(*own).execution_options(populate_existing=True))


async def mine(db: AsyncSession, account_id: str) -> list[AgentOrder]:
    """A person's own orders in the session's organization, the newest first."""
    own = select(AgentOrder).where(AgentOrder.account_id == account_id).execution_options(populate_existing=True)
    return list(await db.scalars(own.order_by(AgentOrder.created_at.desc(), AgentOrder.id)))


async def every(db: AsyncSession) -> list[Listed]:
    """The administrator's list: each order of the session's organization, the newest first. Only
    the columns `Listed` names are read, so no answer leaves the database for it."""
    columns = [getattr(AgentOrder, name) for name in Listed.__dataclass_fields__]
    rows = await db.execute(select(*columns).order_by(AgentOrder.created_at.desc(), AgentOrder.id))
    return [Listed(*row) for row in rows]


async def discard(db: AsyncSession, order_id: uuid.UUID, account_id: str) -> bool:
    """Delete a person's own order, and with it its findings. False when they have none by that id."""
    gone = await db.execute(sa_delete(AgentOrder).where(AgentOrder.id == order_id, AgentOrder.account_id == account_id))
    await db.commit()
    return bool(gone.rowcount)


async def stop(db: AsyncSession, order_id: uuid.UUID) -> bool:
    """An administrator's stop of any order in the session's organization. The order and its
    findings stay with their author, who can read and delete them and cannot renew it, until
    KEPT_AFTER from now. The claim of a run in progress is cleared, so its release changes nothing.
    False when no order here has the id or it is stopped already."""
    stopped = update(AgentOrder).where(AgentOrder.id == order_id, AgentOrder.state != STOPPED)
    values = {"state": STOPPED, "state_reason": BY_ADMINISTRATOR, "claimed_until": None, "stopped_at": datetime.now(UTC)}
    result = await db.execute(stopped.values(**values))
    await db.commit()
    return bool(result.rowcount)


async def end_for_account(db: AsyncSession, account_id: str) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """An administrator's disable of `account_id`: stop every order it holds that is not stopped
    already, in every organization, under ACCOUNT_DISABLED, with the claim of any run in progress
    cleared. (organization, order id) for each order stopped. An order an administrator stopped
    keeps its word and its stop time.

    Written in the caller's transaction and committed with the disable, so the two stand or fall
    together, and an account enabled again before the orders' next run finds them stopped: nothing
    that runs later has to tell a disable from a password change.

    Row-level security binds a session to one organization, and an account's orders can be in any:
    its home, an organization where it holds a membership, and one where it held a membership and
    lost it (that order waits under `membership`, and no membership row names the place any more).
    So every row of `tenants`, which is outside the policy set, is walked, and each organization is
    bound in turn in a savepoint on the caller's connection, which is bound again as it was before
    the savepoint ends. A failure rolls the savepoint back, binding included, and is raised.

    A run in progress holds its order's row until its claim commits with the run's row, and the
    stop waits for that. It takes no other lock here: see the disable's route for why that matters."""
    now = datetime.now(UTC)
    ended: list[tuple[uuid.UUID, uuid.UUID]] = []
    bound = await db.scalar(text("SELECT current_setting(:name, true)"), {"name": TENANT_GUC})
    for tenant_id in (await db.scalars(select(Tenant.id).order_by(Tenant.id))).all():
        async with db.begin_nested():
            await _bind(db, str(tenant_id))
            ended += [(tenant_id, order_id) for order_id in await _end_here(db, account_id, now)]
            await _bind(db, bound or "")
    return ended


async def _bind(db: AsyncSession, tenant: str) -> None:
    await db.execute(text("SELECT set_config(:name, :value, true)"), {"name": TENANT_GUC, "value": tenant})


async def _end_here(db: AsyncSession, account_id: str, now: datetime) -> list[uuid.UUID]:
    """The account's orders that are not stopped, in the organization the connection is bound to, stopped."""
    ended = update(AgentOrder).where(AgentOrder.account_id == account_id, AgentOrder.state != STOPPED)
    values = {"state": STOPPED, "state_reason": ACCOUNT_DISABLED, "claimed_until": None, "stopped_at": now}
    return list((await db.scalars(ended.values(**values).returning(AgentOrder.id))).all())


async def purge(db: AsyncSession) -> int:
    """Delete the orders of the session's organization, with their findings, that were stopped or
    expired more than KEPT_AFTER ago; the count. A renewal moves an expiry, so a renewed order
    stays. An order stopped before its stop had a time goes by its expiry, at most LIFE later."""
    cutoff = datetime.now(UTC) - KEPT_AFTER
    gone = or_(and_(AgentOrder.state == STOPPED, AgentOrder.stopped_at < cutoff), AgentOrder.expires_at < cutoff)
    # retention-clock: agent-orders — named in README.md and KNOWN_ISSUES.md §1; check-readme-claims.sh reads this token.
    result = await db.execute(sa_delete(AgentOrder).where(gone))
    await db.commit()
    return result.rowcount or 0


# --- The worker's reads and writes (app.agent.worker) ----------------------------------------------


@dataclass(frozen=True)
class Due:
    """An order whose run is due, as the worker needs it before the claim."""

    id: uuid.UUID
    account_id: str
    question: str


def _due(now: datetime) -> tuple[Any, ...]:
    """An order whose run may start at `now`: active, not expired, due, and held by no claim."""
    free = or_(AgentOrder.claimed_until.is_(None), AgentOrder.claimed_until <= now)
    return (AgentOrder.state == ACTIVE, AgentOrder.expires_at > now, AgentOrder.next_run_at <= now, free)


async def due(db: AsyncSession, now: datetime) -> Due | None:
    """The order of the session's organization that has waited longest for its run, or None."""
    columns = select(AgentOrder.id, AgentOrder.account_id, AgentOrder.question).where(*_due(now))
    found = (await db.execute(columns.order_by(AgentOrder.next_run_at, AgentOrder.id).limit(1))).first()
    return Due(*found) if found is not None else None


# Why `claim` did not hold an order: the budget had no room, or the order is not due now.
TAKEN = "taken"


@dataclass(frozen=True)
class Claim:
    """A claim the worker holds on an order: until when, and the order's renewal as the claim read it,
    which is what its run's grant reads. A pause for that grant's refusal is written on that order
    alone, never on one its author has renewed since (`hold`)."""

    until: datetime
    renewed_at: datetime | None


async def claim(db: AsyncSession, order_id: uuid.UUID, *, now: datetime, hold_for: timedelta, spend_up_to: int) -> Claim | str:
    """Hold an order due at `now` for one run, `hold_for` from when the organization's lock is held:
    a wait for the lock takes nothing from what the claim holds. The Claim when it is held; it is not
    committed, and the caller commits it with the run's row or rolls it back.

    Under the lock the keeps and renewals take, the organization's standing-order runs of the last
    INTERVAL are summed first (`runs.order_tokens`). Over `spend_up_to`, BUDGET: an active order's
    last outcome becomes that word, written and committed only when it changes, and nothing is held.
    Then one conditional UPDATE: TAKEN, with nothing held, when the order is no longer due or
    another worker holds it. A second process waits on the lock until the first has committed its
    claim and its row, so the two cannot both spend the last of the budget, or both hold the order."""
    await _lock(db)
    if await runs.order_tokens(db, now - INTERVAL) > spend_up_to:
        noted = update(AgentOrder).where(
            AgentOrder.id == order_id, AgentOrder.state == ACTIVE, AgentOrder.last_outcome.is_distinct_from(BUDGET)
        )
        await db.execute(noted.values(last_outcome=BUDGET))
        await db.commit()
        return BUDGET
    until = datetime.now(UTC) + hold_for
    held = update(AgentOrder).where(AgentOrder.id == order_id, *_due(now)).values(claimed_until=until)
    read = (await db.execute(held.returning(AgentOrder.renewed_at))).first()
    if read is None:
        await db.rollback()
        return TAKEN
    return Claim(until=until, renewed_at=read.renewed_at)


async def release(db: AsyncSession, order_id: uuid.UUID, *, claimed: datetime, until: datetime, interrupted: bool) -> bool:
    """Give back the claim `until` that was made at `claimed`; False, with nothing written, when it
    is no longer this one (a stop cleared it, or it ran out and another worker holds the order now).

    The next run is INTERVAL after the claim. A run the process's stop interrupted is owed once
    more: the first such leaves the order due and sets `ask_again`, and the second waits INTERVAL
    like any other and clears it. Read and written in one statement under the row's lock."""
    later = claimed + INTERVAL
    if interrupted:
        # Both read the row as it was before this statement: owed and not yet asked again, it
        # stays due; asked again already, it waits.
        values = {
            "next_run_at": case((AgentOrder.ask_again, later), else_=AgentOrder.next_run_at),
            "ask_again": ~AgentOrder.ask_again,
        }
    else:
        values = {"next_run_at": later, "ask_again": False}
    given = update(AgentOrder).where(AgentOrder.id == order_id, AgentOrder.claimed_until == until)
    result = await db.execute(given.values(claimed_until=None, **values))
    await db.commit()
    return bool(result.rowcount)


async def hold(db: AsyncSession, order_id: uuid.UUID, reason: str, claimed: Claim) -> bool:
    """Pause an active order under a word of WAITING: its run's grant was refused for a cause only
    its author can put right, and a renewal makes it active again. False, with nothing written,
    when the order is not active now (the first word holds), or when it is not the order the claim
    read: a renewal committed since the refusal has put right what the grant refused, and every
    renewal writes `renewed_at`."""
    if reason not in WAITING:
        raise ValueError(f"{reason!r} is not a word an order waits under")
    held = update(AgentOrder).where(
        AgentOrder.id == order_id,
        AgentOrder.state == ACTIVE,
        AgentOrder.renewed_at.is_not_distinct_from(claimed.renewed_at),
    )
    result = await db.execute(held.values(state=PAUSED, state_reason=reason, claimed_until=None))
    await db.commit()
    return bool(result.rowcount)
