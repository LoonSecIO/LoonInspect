"""Database failure messages shared by request logs and persisted run diagnostics."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePath
from traceback import extract_tb, format_exception_only

from sqlalchemy.exc import SQLAlchemyError

# The SQLSTATEs that mean the database refused one VALUE rather than being unwell: 22001 a string
# longer than its column, 22021 a byte text cannot hold (a NUL), 22P05 a character JSON storage
# cannot hold (`\u0000`). The value came from somewhere, and that is where the next check is, so
# "check database health" is the wrong sentence for all three (`refused_value`).
VALUE_REFUSED_SQLSTATES = frozenset({"22001", "22021", "22P05"})

# Connection setup can fail before SQLAlchemy produces a typed database error.
_DATABASE_URL = re.compile(r"postgres(?:ql)?(?:\+\w+)?://", re.IGNORECASE)

# The table a refused INSERT or UPDATE wrote and its columns, read off the statement SQLAlchemy
# compiled, and the width Postgres names for a 22001. None of them carries the value.
_WRITTEN_TABLE = re.compile(r"\s*(?:INSERT\s+INTO|UPDATE)\s+\"?([a-z_][a-z0-9_]*)\"?", re.IGNORECASE)
_INSERT_COLUMNS = re.compile(r"\s*INSERT\s+INTO\s+\"?[a-z_][a-z0-9_]*\"?\s*\(([^)]*)\)", re.IGNORECASE)
_ROW = re.compile(r"\(([^()]*)\)")
_UPDATE_SET = re.compile(r"\"?([a-z_][a-z0-9_]*)\"?\s*=\s*\$(\d+)", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"\$(\d+)")
_VARCHAR_WIDTH = re.compile(r"character varying\((\d+)\)")


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """`exc`, its causes and its contexts, and every member of an exception group, once each.

    A context hidden by `raise ... from None` is skipped, as Python's traceback skips it: that
    error was replaced by a fixed sentence such as a retry instruction.
    """
    pending = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        context = None if current.__suppress_context__ else current.__context__
        pending.extend(cause for cause in (current.__cause__, context) if cause is not None)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)


def database_error_message(exc: BaseException) -> str | None:
    """Describe a database failure without its SQL, parameters or server detail.

    Driver messages can contain the rejected value even when SQLAlchemy hides bound
    parameters. Wrappers and exception groups keep the same rule for their causes.
    """
    for current in _chain(exc):
        # Include exception notes in the same check as the text Python would print.
        if isinstance(current, SQLAlchemyError) or any(_DATABASE_URL.search(line) for line in format_exception_only(current)):
            code = getattr(getattr(current, "orig", None), "sqlstate", None)
            code = code if isinstance(code, str) and re.fullmatch(r"[0-9A-Z]{5}", code) else None
            identity = type(current).__name__ + (f"; SQLSTATE {code}" if code else "")
            return (
                f"The database operation failed ({identity}). Check database health and that this build's migrations "
                "completed. If it repeats, report the run or request ID and the error type/code."
            )
    return None


def cause_without_text(exc: BaseException) -> str:
    """A failure's class and the last three places in LoonInspect it passed through, for a log line that must hold no
    value. An exception's own text can quote a reply's body or an address, and so a token or a proxy's password (#1267)."""
    origin = exc.__cause__ or exc  # a time limit's own frame says nothing; the wait it cut short does
    frames = extract_tb(origin.__traceback__)
    ours = [frame for frame in frames if "site-packages" not in frame.filename and "/lib/python" not in frame.filename]
    places = [f"{PurePath(frame.filename).name}:{frame.lineno} in {frame.name}" for frame in (ours or frames)[-3:]]
    return " < ".join([type(exc).__name__, *reversed(places)])


def error_text(exc: BaseException) -> str:
    """Keep existing operator errors while withholding database values before storage."""
    return database_error_message(exc) or str(exc)


@dataclass(frozen=True, slots=True)
class RefusedValue:
    """A value the database would not store, as far as the failure says without showing it.

    `identity` is the `DBAPIError; SQLSTATE 22001` a support report quotes, as
    `database_error_message` spells it; None, like `sqlstate`, for text Python could not encode.
    """

    sqlstate: str | None  # one of VALUE_REFUSED_SQLSTATES, or None for an unpaired surrogate
    table: str | None = None  # the table the refused statement wrote, when it names one
    width: int | None = None  # the column width a 22001 names
    columns: frozenset[str] = frozenset()  # the columns whose bound value is the refused kind
    identity: str | None = None


def refused_value(exc: BaseException) -> RefusedValue | None:
    """The value-refused failure in `exc`'s chain, or None when the failure is anything else.

    The first database error in the chain decides, as it does for `database_error_message`: one
    with another SQLSTATE is a database failure, and its generic words stand. An unpaired UTF-16
    surrogate never reaches the database — the driver cannot encode it — so it is recognised by
    Python's own error instead, with no table to name.
    """
    for current in _chain(exc):
        if isinstance(current, SQLAlchemyError):
            orig = getattr(current, "orig", None)
            code = getattr(orig, "sqlstate", None)
            if code not in VALUE_REFUSED_SQLSTATES:
                return None
            statement = getattr(current, "statement", None)
            statement = statement if isinstance(statement, str) else ""
            written = _WRITTEN_TABLE.match(statement)
            found = _VARCHAR_WIDTH.search(str(orig)) if code == "22001" else None
            width = int(found.group(1)) if found else None
            return RefusedValue(
                sqlstate=code,
                table=written.group(1).lower() if written else None,
                width=width,
                columns=_refused_columns(statement, getattr(current, "params", None), code, width),
                identity=f"{type(current).__name__}; SQLSTATE {code}",
            )
        if isinstance(current, UnicodeEncodeError) and current.reason == "surrogates not allowed":
            return RefusedValue(sqlstate=None)
    return None


def _refused_columns(statement: str, params: object, code: str, width: int | None) -> frozenset[str]:
    """The columns an INSERT or UPDATE bound a value of the refused kind to, or none when it cannot tell.

    Each bound value is only measured — longer than `width`, or carrying a NUL — and never kept
    or shown. asyncpg binds positionally (`$1`, `$2`, …), so a placeholder's place in a VALUES row
    is its column's place in the INSERT's column list, and an UPDATE names it beside `col=$n`.
    """
    if not isinstance(params, tuple | list):
        return frozenset()
    if code == "22001":
        refused = {n for n, value in enumerate(params, 1) if isinstance(value, str) and width and len(value) > width}
    else:
        # A NUL in text arrives as the byte, in JSON as the escape the driver serialised it to.
        refused = {n for n, value in enumerate(params, 1) if isinstance(value, str) and ("\x00" in value or "\\u0000" in value)}
    if not refused:
        return frozenset()
    if inserted := _INSERT_COLUMNS.match(statement):
        columns = [name.strip().strip('"') for name in inserted.group(1).split(",")]
        found = set()
        for row in _ROW.finditer(statement, inserted.end()):
            for place, item in enumerate(row.group(1).split(",")):
                bound = _PLACEHOLDER.search(item)
                if bound and int(bound.group(1)) in refused and place < len(columns):
                    found.add(columns[place])
        return frozenset(found)
    return frozenset(name.lower() for name, n in _UPDATE_SET.findall(statement) if int(n) in refused)
