"""Validate EA and OS version regex with the query engine and bound its work on inventory routes."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, HTTPException
from sqlalchemy import literal, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.attribute_scope import resolve_attributes
from app.core.database import get_db, get_snapshot_db, get_vuln_read_db
from app.core.regex_cost import REGEX_COST_LIMIT, RegexSyntaxNotCounted, regex_cost
from app.models.schema import Device, MdmConnection
from app.schemas.patch_plans import ORG_UNIT_FIELDS, ScopeGroup
from app.schemas.payload import MdmProvider

REGEX_TIMEOUT = (
    "The regex device filter exceeded the database time limit. "
    "Simplify the expression or select a narrower Jamf connection and retry."
)
OS_VERSION_REGEX_INVALID = (
    "The OS version regular expression is invalid. Check brackets and escapes, or choose 'OS version is' for one exact version."
)
# `{subject}` is "EA" or "OS version": the filter the pattern came from.
REGEX_TOO_COSTLY = (
    "The {subject} regular expression would take the database too much memory to prepare. "
    "Use smaller repeat counts and fewer optional or word-boundary parts in a row, then try again."
)
REGEX_SYNTAX_REFUSED = (
    "The {subject} regular expression starts with '***' or an option that changes its syntax "
    "('(?b)', '(?e)', '(?q)' or '(?x)'). Write it in PostgreSQL's default syntax, then try again."
)
# Only Jamf numbers departments and buildings, so a condition on any other connection could never mean one.
NOT_A_JAMF_CONNECTION = (
    "Connection {id} is not a Jamf connection in this organization, so a department or building condition cannot use it. "
    "Enter the ID of the Jamf connection the department or building belongs to, or clear it to match the ID on every connection."
)
REGEX_BUSY = "The database is still preparing other regex filters. Try again in a few seconds."
# The longest one statement may run, in milliseconds, once a caller's regular expression is part
# of the request's queries. A stricter limit already in force is kept.
REGEX_STATEMENT_MS = 5000
# The longest a request waits, in milliseconds, for its turn to have a pattern compiled (`_compile_in_turn`).
REGEX_TURN_WAIT_MS = 1000
_compile_turn = asyncio.Lock()


@asynccontextmanager
async def guard_scope_queries(db):
    try:
        yield
    except DBAPIError as exc:
        state = getattr(exc.orig, "sqlstate", None)
        if db.info.get("scope_regex") and state == "2201B":
            raise HTTPException(
                422, "The EA regular expression is invalid. Check brackets and escapes, or use 'like' for a literal substring."
            ) from exc
        if db.info.get("version_regex") and state == "2201B":
            raise HTTPException(422, OS_VERSION_REGEX_INVALID) from exc
        if (db.info.get("scope_regex") or db.info.get("version_regex")) and state == "57014":
            raise HTTPException(408, REGEX_TIMEOUT) from exc
        raise


async def _bound_statement_time(db) -> None:
    # LOCAL settings disappear at commit/rollback and cannot leak through the pool.
    existing = int(await db.scalar(text("SELECT setting FROM pg_settings WHERE name = 'statement_timeout'")))
    limit = min(existing or REGEX_STATEMENT_MS, REGEX_STATEMENT_MS)
    await db.execute(text("SELECT set_config('statement_timeout', :limit, true)"), {"limit": str(limit)})


def _refuse_costly(pattern: str, subject: str, *, fold_case: bool = False) -> None:
    """Refuse, before Postgres sees it, a pattern whose automaton would be too large (`regex_cost`)."""
    try:
        cost = regex_cost(pattern, fold_case=fold_case)
    except RegexSyntaxNotCounted:
        raise HTTPException(422, REGEX_SYNTAX_REFUSED.format(subject=subject)) from None
    if cost > REGEX_COST_LIMIT:
        raise HTTPException(422, REGEX_TOO_COSTLY.format(subject=subject))


async def _compile_in_turn(db, patterns, flags: str | None = None) -> None:
    """Have Postgres compile each counted pattern while no other request of this process has one compiling.

    The count is a model of Postgres's compiler, and a pattern it misjudges could still ask for
    the compiler's whole allowance, some 160 MB. Taking turns keeps that to one such compile at a
    time, however many requests carry one. The connection keeps the compiled pattern, so the
    request's own statements find it ready and compile nothing. A pattern the count accepts
    compiles in milliseconds, so a burst of requests is through in well under the wait allowed.
    A request still waiting after `REGEX_TURN_WAIT_MS` is told to retry: it holds a pooled
    connection while it waits, and a queue behind one slow compile would otherwise hold them all.
    The turn is this process's. A second app container on the same database takes its own.
    """
    try:
        async with asyncio.timeout(REGEX_TURN_WAIT_MS / 1000):
            await _compile_turn.acquire()
    except TimeoutError:
        raise HTTPException(503, REGEX_BUSY) from None
    try:
        for pattern in patterns:
            await db.scalar(select(literal("").regexp_match(pattern, flags=flags)))
    finally:
        _compile_turn.release()


async def scoped_read(db, operation):
    """Translate failures only while an Explain query evaluates the device scope."""
    async with guard_scope_queries(db):
        try:
            return await operation
        except asyncio.CancelledError:
            if db.info.get("scope_regex"):
                db.info["scope_query_cancelled"] = True
            raise


async def _refuse_other_connections(db, named: set[int]) -> None:
    """Refuse a department or building on a connection that is not one of this organization's Jamf servers.

    `is not` is why this cannot be left to match nothing. No Mac has a department on an Addigy or a deleted connection,
    so every Mac with a known one *is not* it, and the filter would return the Macs it was written to leave out."""
    if not named:
        return
    jamf = select(MdmConnection.id).where(MdmConnection.id.in_(named), MdmConnection.provider == MdmProvider.jamf)
    if other := named - set(await db.scalars(jamf)):
        raise HTTPException(422, NOT_A_JAMF_CONNECTION.format(id=min(other)))


async def prepare_scope(db, scope):
    pending, patterns = list(scope.rules) if scope else [], set()
    attribute_rules, unit_connections = [], set()
    while pending:
        rule = pending.pop()
        if isinstance(rule, ScopeGroup):
            pending.extend(rule.rules)
        elif rule.field == "attribute":
            attribute_rules.append(rule)
        elif rule.field in ORG_UNIT_FIELDS and rule.key:
            unit_connections.add(int(rule.key))
        elif rule.operator in {"matches_regex", "does_not_match_regex"}:
            patterns.add(rule.value)
    await _refuse_other_connections(db, unit_connections)
    keys = {rule.key for rule in attribute_rules}
    registry = await resolve_attributes(db, keys)
    for rule in attribute_rules:
        if rule.operator == "contains" and registry[rule.key].data_type != "string":
            raise HTTPException(422, "Contains requires a string inventory attribute. Choose an exact comparison or unknown.")
    if not patterns:
        return registry
    for pattern in sorted(patterns):
        _refuse_costly(pattern, "EA", fold_case=True)
    db.info["scope_regex"] = True
    async with guard_scope_queries(db):
        await _bound_statement_time(db)
        await _compile_in_turn(db, sorted(patterns), flags="i")

    return registry


async def prepare_version_regex(db, pattern: str) -> None:
    """The device list's *OS version matches regex*, checked and bounded before any inventory read.

    The pattern is the caller's, so the list matches it in Postgres, in its own WHERE clause, and
    never with Python's `re` on the event loop: `re` has no step limit and cannot be interrupted,
    so one pattern such as `(.?){200}x` held the whole process (every other request, the
    scheduler, delivery to the SIEM) until it was restarted. Postgres's engine checks for
    cancellation while it matches, so the statement time limit the device scope's regex rules
    use bounds it too, and the guard above turns that limit into a 408 with a sentence. An
    invalid pattern is refused here with its own sentence, where it used to be answered with an
    empty list that read as *no Mac runs that version*; it is translated in place rather than by
    the guard, which would name an EA when the same request also carries a scope regex.

    The time limit does not bound the memory Postgres takes to compile a pattern, so one that
    would take too much is refused first, by count, and the rest compile one at a time."""
    _refuse_costly(pattern, "OS version")
    db.info["version_regex"] = True
    await _bound_statement_time(db)
    try:
        await _compile_in_turn(db, [pattern])
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) == "2201B":
            raise HTTPException(422, OS_VERSION_REGEX_INVALID) from exc
        raise


async def reported_versions_matching(db, pattern: str) -> list[str]:
    """The OS versions this organization's devices report that the pattern matches, case-sensitively.

    The pattern runs here, once, over each distinct reported version, and the device list then
    selects by those versions. So a request's regex work is this one statement under the time
    limit, however many statements read the selection afterwards (a count and a page, or the
    export's two passes), and it is refused before an export has begun to stream. MATERIALIZED
    keeps the planner from moving the match below DISTINCT, onto every device row.
    """
    await prepare_version_regex(db, pattern)
    reported = (
        select(Device.os_version)
        .where(Device.os_version.is_not(None))
        .distinct()
        .cte("reported_versions")
        .prefix_with("MATERIALIZED")
    )
    return list(await db.scalars(select(reported.c.os_version).where(reported.c.os_version.regexp_match(pattern))))


async def get_scope_db(db: AsyncSession = Depends(get_db)):
    async with guard_scope_queries(db):
        yield db


async def get_scope_snapshot_db(db: AsyncSession = Depends(get_snapshot_db)):
    async with guard_scope_queries(db):
        yield db


async def get_scope_vuln_read_db(db: AsyncSession = Depends(get_vuln_read_db)):
    async with guard_scope_queries(db):
        yield db
