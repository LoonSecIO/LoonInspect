"""Findings: what differed between two checked answers to one standing order (#1169).

**What is compared.** The checked facts of a run that ended `answered` against the checked facts of
the order's last such run, which the order's row keeps. A fact's place is the tool, the arguments
the call ran with, the record and the field; its value is what code read there from the tool's
result. The model's likely cause is never compared and never stored here.

**Where a place's arguments come from.** Not from the fact: a run returns its facts with none. They
are on the run's trail, as the text of what each call ran with, and `orders.kept_facts` puts that
text on each fact an order keeps as `ran`. `place` reads the text back into an object to compare
by, and that object is never stored. A `ran` that is not the whole of the arguments (the trail cut
it at its limit, it is not a JSON object, or the trail lists no such call) is a place by its text
as it stands, the page included, and such a place never says CHANGED: what list it is cannot be
known, so a value that differs there is stated differently.

**What a reader of a finding is given.** For each side of a change, the value, what a zero left
out, and `ran`: that same text, which says the list and the page. The page that shows a finding
draws it as it draws a trail. A finding holds no arguments as an object.

**A place holds no call number and no kind.** A run numbers its calls as it makes them, so the same
count cited from call 2 the next day is the same fact: the arguments stand for the call, with the
page left out, and a list's own name `list_devices (call 1)` is read without its number. A record's
name tells records apart inside one call's result and not across two calls, which is why the
arguments are part of the place. The value is read from the field whatever kind the model gave the
fact, so a "none" that becomes a count, or a count stated as a value, is the same place.

**How a list was read is not a fact about the fleet.** A fact at a list's own PAGE_FIELDS is left
out of both answers, and so is one at the same fields of the page envelope a record holds for a
list inside it (a Mac's `pagination.apps`, an application's `buildsPagination`): the page a call
asked for, and a page read again smaller because it did not fit, move those from one day to the
next when nothing else did. A `total` counts every page and is compared.

**Three kinds.** CHANGED: a fact stated both times has another value. STATED_DIFFERENTLY: facts
appeared or dropped out and no fact stated both times changed. The second says the answer was put
another way, or a list gained or lost a row; it does not say a record changed. NOT_COMPARED: the
two answers were read with different permissions, more or fewer, so a difference could be the read
and not the fleet. Nothing is compared then: the finding holds no changes, and the new answer is
the one the next is compared with.

**How one change differs.** A reader is told for each change, by `told`: CHANGED, NOW_STATED,
NO_LONGER_STATED, or AMBIGUOUS where the values differ and the place does not say which record or
which list. It is read from the stored change and nothing is compared again. A finding is CHANGED
exactly when one of its changes is.

**A run that did not end `answered`** writes no finding and leaves the answer to compare with as
it was. If the model was asked and no answer passed the check (COUNTED) it is a miss, and
MISSES_TO_PAUSE misses in a row pause the order until its author renews it. A stop that is the
model server's or the product's own (NOT_COUNTED) is stored as the order's last outcome and is not
a miss; it does not end a row of misses either.

**Who reads a finding.** Its author alone, and only while they hold every permission its two
answers were read with, which the row keeps. The database's policy knows the organization and not
the person, so `read` is the only function here that hands out a finding: it takes the account and
what the person holds now, and of a finding read with more it gives the id, the time and the word
LOWERED, and nothing else. `tests/agent/test_agent_findings.py` fails when another module under
`app/` names the table.

**How many.** The latest KEPT for each order; an older one is deleted when a newer one is stored.
A finding also goes with its order and with its account, by the foreign keys.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import runs
from app.agent.orders import ACTIVE, ANSWERED, NO_CHECKED_ANSWER, PAUSED, STOPPED, kept_facts
from app.agent.run import INTERNAL_ERROR
from app.models.schema import AgentFinding, AgentOrder

# Findings kept for each order.
KEPT = 30
# Misses in a row that pause an order.
MISSES_TO_PAUSE = 3

CHANGED = "changed"
STATED_DIFFERENTLY = "stated_differently"
NOT_COMPARED = "not_compared"
KINDS = (CHANGED, STATED_DIFFERENTLY, NOT_COMPARED)
# How one change of a finding differs (`told`). CHANGED is the kind's own word.
NOW_STATED = "now_stated"
NO_LONGER_STATED = "no_longer_stated"
AMBIGUOUS = "ambiguous"
HOWS = (CHANGED, NOW_STATED, NO_LONGER_STATED, AMBIGUOUS)
# Why a finding is given without what it holds: its author has lost a permission it was read with.
# The word a keep is refused with for the same reason (`orders.REFUSALS`).
LOWERED = "permissions_lowered"

# The outcome words that are a miss: the model was asked and no answer passed the check.
COUNTED = frozenset(
    {
        "answer_refused",
        "no_answer",
        "model_call_cap",
        "tool_call_cap",
        "token_cap",
        "model_refused",
        "context_window_exceeded",
        "reply_cut_off",
        "empty_reply",
    }
)
# The words that are not: the model server's stops and the product's own. Every word a run's row can
# hold is ANSWERED or in one of these two sets, which `tests/agent/test_agent_findings.py` holds.
NOT_COUNTED = frozenset(
    {
        "time_cap",
        "call_timeout",
        "busy",
        "model_error",
        "access_ended",
        "ai_off",
        "agent_off",
        "card_changed",
        "model_not_listed",
        "apple_model",
        "anthropic_route",
        INTERNAL_ERROR,
        runs.STOPPED,
        runs.INTERRUPTED,
    }
)

# The arguments that say which page of a list a call read, and nothing about which list.
PAGING = frozenset({"page", "page_size", "after"})
# What a page envelope says of the page that was read, as every paged list echoes it: beside a
# list's own rows, or under `pagination` or a `...Pagination` key for a list inside a record.
# `total` is the one field beside them, and it counts every page.
PAGE_FIELDS = frozenset({"page", "pageSize", "hasMore"})

Place = tuple[str, str, str, str]  # tool, what the call ran with less the page, record, field
# What begins the second part of a place whose `ran` is not the whole of its call's arguments. The
# whole ones are a JSON object's text, which begins with a brace.
NOT_WHOLE = "…"


@dataclass(frozen=True)
class Recorded:
    """What `record` wrote for one run of an order."""

    outcome: str
    finding: uuid.UUID | None  # the finding stored, when the answer differed from the last
    paused: bool  # this run was the miss that paused the order


@dataclass(frozen=True)
class Shown:
    """One finding as its author may see it now. When `withheld` is LOWERED the finding was read
    with a permission the person no longer holds, and everything after it here is None."""

    id: uuid.UUID
    created_at: datetime
    withheld: str | None = None
    run_id: uuid.UUID | None = None
    kind: str | None = None
    changes: list[dict[str, Any]] | None = None
    provider: str | None = None
    model: str | None = None
    tools: list[str] | None = None


def _asked(fact: Mapping[str, Any]) -> dict[str, Any] | None:
    """What a kept fact's call ran with, read back from the trail's text (`ran`) to compare by and
    never stored. None when the text is not the whole of it: cut, not a JSON object, or missing."""
    try:
        asked = json.loads(fact.get("ran") or "")
    except (TypeError, ValueError, RecursionError):
        return None
    return asked if isinstance(asked, dict) else None


def place(fact: Mapping[str, Any]) -> Place:
    """Where a kept fact is, the same from one run to the next."""
    tool = str(fact["tool"])
    if (asked := _asked(fact)) is None:
        listed = NOT_WHOLE + str(fact.get("ran") or "")
    else:
        listed = json.dumps({name: asked[name] for name in asked.keys() - PAGING}, sort_keys=True, ensure_ascii=True)
    record = str(fact["record"]).replace(f"{tool} (call {fact['call']})", tool)
    return (tool, listed, record, str(fact["field"]))


def _whole(where: Place) -> bool:
    """Whether a place's arguments are all of what its call ran with, so that it names one list."""
    return not where[1].startswith(NOT_WHOLE)


def _same(before: Any, after: Any) -> bool:
    # True is not 1: a flag that became a count is another value. 4 and 4.0 are one number.
    return isinstance(before, bool) is isinstance(after, bool) and before == after


def _read(fact: Mapping[str, Any]) -> dict[str, Any]:
    """How a fact was read, kept beside its value and never compared: what its call ran with, as
    the trail's own text, and what the check wrote that a zero leaves out."""
    return {"ran": fact.get("ran"), "coverage": dict(fact.get("coverage") or {})}


def _of_the_page(where: Place) -> bool:
    """Whether a place says which page of a list was read: a PAGE_FIELDS field of a list's own
    record, or of the page envelope a record holds for a list inside it (`buildsPagination.hasMore`,
    `pagination.apps.pageSize`)."""
    tool, _, record, field = where
    *within, name = field.split(".")
    if name not in PAGE_FIELDS:
        return False
    return (not within and record == tool) or any(part == "pagination" or part.endswith("Pagination") for part in within)


def _stated(facts: Sequence[Mapping[str, Any]]) -> dict[Place, list[Mapping[str, Any]]]:
    """Each place with the facts stated at it that hold different values, in the order stated. More
    than one is two records the check wrote under one name, such as two Macs with one hostname.
    A fact about the page a list was read with is at no place."""
    stated: dict[Place, list[Mapping[str, Any]]] = {}
    for fact in facts:
        if _of_the_page(where := place(fact)):
            continue
        held = stated.setdefault(where, [])
        if not any(_same(other["value"], fact["value"]) for other in held):
            held.append(fact)
    return stated


def _side(held: Sequence[Mapping[str, Any]]) -> tuple[Any, Any]:
    """A place's value and how it was read on one day: None for "not stated that time", and a list
    of each where two records share the place."""
    if not held:
        return None, None
    if len(held) == 1:
        return held[0]["value"], _read(held[0])
    return [fact["value"] for fact in held], [_read(fact) for fact in held]


def compare(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]) -> tuple[str, list[dict[str, Any]]] | None:
    """The kind of finding two answers' facts make and its changes, or None when they say the same.

    Each change names a place with its value before and after, and beside each how it was read
    (`_read`), which is stored for the reader and makes no difference here. The facts' order, the
    numbers of the calls they cite, their kinds, and a fact at a list's own PAGE_FIELDS make no
    difference either.

    A value is `changed` only where each answer holds one value at the place and the place's
    arguments are whole. Where either answer holds two, the name does not say which record a value
    is of; where the arguments are not whole, the place does not say which list. Values that differ
    there are stated differently and never changed."""
    was, now = _stated(before), _stated(after)
    differs = {
        where
        for where in was.keys() & now.keys()
        if len(was[where]) != len(now[where])
        or not all(any(_same(old["value"], new["value"]) for new in now[where]) for old in was[where])
    }
    changed = {where for where in differs if len(was[where]) == len(now[where]) == 1 and _whole(where)}
    moved = (was.keys() ^ now.keys()) | (differs - changed)
    if not changed and not moved:
        return None
    changes = []
    for where in sorted(changed | moved):
        tool, _, record, field = where
        (old, old_read), (new, new_read) = _side(was.get(where, ())), _side(now.get(where, ()))
        changes.append(
            {
                "tool": tool,
                "record": record,
                "field": field,
                "before": old,
                "after": new,
                "before_read": old_read,
                "after_read": new_read,
            }
        )
    return (CHANGED if changed else STATED_DIFFERENTLY), changes


def told(change: Mapping[str, Any]) -> str:
    """How one stored change differs, as `compare` judged it when it wrote the change: one of HOWS.

    NOW_STATED and NO_LONGER_STATED: the place was stated one of the two times. AMBIGUOUS: it was
    stated both times with values that differ, and the place does not say which record or which
    list, because two records share its name or its call's arguments are not whole. CHANGED: stated
    both times with one value each at a place whose arguments are whole. Nothing is compared again:
    how each side was read says which it was."""
    before, after = change["before_read"], change["after_read"]
    if before is None:
        return NOW_STATED
    if after is None:
        return NO_LONGER_STATED
    if isinstance(before, list) or isinstance(after, list) or _asked(before) is None or _asked(after) is None:
        return AMBIGUOUS
    return CHANGED


class _NothingWritten(Exception):
    """Leaves `record`'s savepoint, which gives the order's row back."""


async def _record(db: AsyncSession, order: AgentOrder | None, run_id: uuid.UUID) -> Recorded | None:
    if order is None or order.state == STOPPED or order.last_run_id == run_id:
        return None
    ended = await runs.read(db, run_id, order.account_id)
    if ended is None or ended.outcome is None:
        raise ValueError("the run is not an ended run of this order's author")

    order.last_run_id, order.last_outcome, order.last_run_at = run_id, ended.outcome, ended.started_at
    facts = kept_facts(ended.answer, ended.trail) if ended.outcome == ANSWERED else None
    finding, paused = None, False
    if facts:
        read_with, last_read_with = sorted(set(ended.permissions or [])), order.last_answer_permissions
        # Read with other permissions than the last answer, more or fewer: not compared.
        apart = set(read_with) != set(last_read_with)
        if (difference := (NOT_COMPARED, []) if apart else compare(order.last_answer, facts)) is not None:
            kind, changes = difference
            finding = AgentFinding(
                order_id=order.id,
                run_id=run_id,
                account_id=order.account_id,
                kind=kind,
                changes=changes,
                permissions=sorted({*read_with, *last_read_with}),  # every one either answer was read with
                provider=ended.provider,
                model=ended.model,
                # The tools whose calls returned: a name the model made up never returned anything.
                tools=sorted({call["tool"] for call in ended.trail if call.get("ok") and call.get("call") is not None}),
            )
            db.add(finding)
        order.last_answer, order.last_answer_permissions = facts, read_with
        order.last_answered_at, order.misses = ended.finished_at, 0
    elif ended.outcome in COUNTED:
        order.misses += 1
        if order.misses >= MISSES_TO_PAUSE and order.state == ACTIVE:
            order.state, order.state_reason, paused = PAUSED, NO_CHECKED_ANSWER, True
    await db.flush()
    if finding is not None:
        latest = select(AgentFinding.id).where(AgentFinding.order_id == order.id)
        latest = latest.order_by(AgentFinding.created_at.desc(), AgentFinding.id.desc()).limit(KEPT)
        # By count when a newer finding is stored, never by age.
        await db.execute(sa_delete(AgentFinding).where(AgentFinding.order_id == order.id, AgentFinding.id.not_in(latest)))
    return Recorded(outcome=ended.outcome, finding=finding.id if finding is not None else None, paused=paused)


async def record(db: AsyncSession, order_id: uuid.UUID, run_id: uuid.UUID) -> Recorded | None:
    """Write on the order what its run `run_id` came to, in the session's organization.

    The run is read as the order's author's own, and it has ended. Which of the author's runs is
    this order's is the caller's to vouch for: any ended run of theirs is written, so only what
    started the run for the order may call this with it.

    Stores the outcome word. For an answered run it compares the facts with the last answer, stores
    a finding when they differ, keeps the new facts and what they were read with to compare with,
    and clears the misses; when the two were read with different permissions it compares nothing
    and stores a NOT_COMPARED finding. For a miss it counts it and pauses the order at
    MISSES_TO_PAUSE.

    None, with nothing written, when no order here has the id, an administrator stopped it, or this
    run is already the one recorded. The order's row is held until the commit, so a stop or a
    renewal lands before all of this or after it. Commits what it wrote; when it wrote nothing, or
    raises, it lets the row go and leaves the caller's session as it found it."""
    held = select(AgentOrder).where(AgentOrder.id == order_id).with_for_update().execution_options(populate_existing=True)
    try:
        async with db.begin_nested():
            recorded = await _record(db, await db.scalar(held), run_id)
            if recorded is None:
                raise _NothingWritten
    except _NothingWritten:
        return None
    await db.commit()
    return recorded


async def read(db: AsyncSession, order_id: uuid.UUID, account_id: str, permissions: Iterable[str]) -> list[Shown]:
    """A person's own findings for one order in the session's organization, the newest first.

    `permissions` is what the person holds now. A finding either of whose answers was read with a
    permission they no longer hold comes back as its id, its time and LOWERED, as a read of a run
    refuses an answer read with more. One they hold again is given again: nothing is deleted."""
    holds = {str(permission) for permission in permissions}
    own = select(AgentFinding).where(AgentFinding.order_id == order_id, AgentFinding.account_id == account_id)
    shown = []
    for row in await db.scalars(own.order_by(AgentFinding.created_at.desc(), AgentFinding.id.desc()).limit(KEPT)):
        if not set(row.permissions) <= holds:
            shown.append(Shown(id=row.id, created_at=row.created_at, withheld=LOWERED))
            continue
        shown.append(
            Shown(
                id=row.id,
                created_at=row.created_at,
                run_id=row.run_id,
                kind=row.kind,
                changes=row.changes,
                provider=row.provider,
                model=row.model,
                tools=row.tools,
            )
        )
    return shown
