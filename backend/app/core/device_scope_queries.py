"""Validate EA and OS version regex with the query engine and bound its work on inventory routes."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, HTTPException
from sqlalchemy import literal, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.attribute_scope import resolve_attributes
from app.core.database import get_db, get_snapshot_db, get_vuln_read_db
from app.schemas.patch_plans import ScopeGroup

REGEX_TIMEOUT = (
    "The regex device filter exceeded the database time limit. "
    "Simplify the expression or select a narrower Jamf connection and retry."
)
OS_VERSION_REGEX_INVALID = (
    "The OS version regular expression is invalid. Check brackets and escapes, or choose 'OS version is' for one exact version."
)
# The longest one statement may run, in milliseconds, once a caller's regular expression is part
# of the request's queries. A stricter limit already in force is kept.
REGEX_STATEMENT_MS = 5000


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


async def scoped_read(db, operation):
    """Translate failures only while an Explain query evaluates the device scope."""
    async with guard_scope_queries(db):
        try:
            return await operation
        except asyncio.CancelledError:
            if db.info.get("scope_regex"):
                db.info["scope_query_cancelled"] = True
            raise


async def prepare_scope(db, scope):
    pending, patterns = list(scope.rules) if scope else [], set()
    attribute_rules = []
    while pending:
        rule = pending.pop()
        if isinstance(rule, ScopeGroup):
            pending.extend(rule.rules)
        elif rule.field == "attribute":
            attribute_rules.append(rule)
        elif rule.operator in {"matches_regex", "does_not_match_regex"}:
            patterns.add(rule.value)
    keys = {rule.key for rule in attribute_rules}
    registry = await resolve_attributes(db, keys)
    for rule in attribute_rules:
        if rule.operator == "contains" and registry[rule.key].data_type != "string":
            raise HTTPException(422, "Contains requires a string inventory attribute. Choose an exact comparison or unknown.")
    if not patterns:
        return registry
    db.info["scope_regex"] = True
    async with guard_scope_queries(db):
        await _bound_statement_time(db)
        for pattern in sorted(patterns):
            await db.scalar(select(literal("").regexp_match(pattern, flags="i")))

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
    the guard, which would name an EA when the same request also carries a scope regex."""
    db.info["version_regex"] = True
    await _bound_statement_time(db)
    try:
        await db.scalar(select(literal("").regexp_match(pattern)))
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) == "2201B":
            raise HTTPException(422, OS_VERSION_REGEX_INVALID) from exc
        raise


async def get_scope_db(db: AsyncSession = Depends(get_db)):
    async with guard_scope_queries(db):
        yield db


async def get_scope_snapshot_db(db: AsyncSession = Depends(get_snapshot_db)):
    async with guard_scope_queries(db):
        yield db


async def get_scope_vuln_read_db(db: AsyncSession = Depends(get_vuln_read_db)):
    async with guard_scope_queries(db):
        yield db
