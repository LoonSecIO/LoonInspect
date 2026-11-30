"""The current span is asked for in a spelling PostgreSQL can match to its partial index.

`uq_observation_spans_current_subject` is `WHERE is_current`. PostgreSQL 17 proves that from a query's
`is_current` or `is_current = true`, and not from `is_current IS true`, which is what `.is_(True)`
renders. Written that way a read falls back to an index that also holds every closed span, so its
cost grows with the ledger's history (docs/spikes/attribute-breakdown-at-40k.md measured 1.4 to 1.9
seconds against 0.5 to 0.9 for one device filter with a group rule).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql

from app.core.database import session_for_tenant
from app.core.tenancy import OPERATIONAL_TENANT_ID
from app.models.schema import ObservationSpan

_APP = Path(__file__).resolve().parents[1] / "app"
_IS_TRUE = re.compile(r"is_current\s*\.\s*is_\(\s*(True|true\(\))")
_INDEX = "uq_observation_spans_current_subject"


def test_no_read_asks_for_the_current_span_with_is_true() -> None:
    found = [
        f"{path.relative_to(_APP)}:{number}"
        for path in sorted(_APP.rglob("*.py"))
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if _IS_TRUE.search(line)
    ]
    assert not found, found


_SPELLINGS = [(ObservationSpan.is_current, True), (ObservationSpan.is_current.is_(True), False)]
_OTHER_INDEXES = text(
    "SELECT indexname FROM pg_indexes WHERE tablename = 'observation_spans' "
    f"AND indexname NOT LIKE '%_pkey' AND indexname <> '{_INDEX}'"
)


@pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1")
@pytest.mark.asyncio(loop_scope="session")
@pytest.mark.parametrize(("spelling", "reaches_it"), _SPELLINGS, ids=["plain", "IS true"])
async def test_only_the_plain_spelling_reaches_the_partial_index(tenant_ready, spelling, reaches_it) -> None:
    """Every other index on the table is dropped inside a transaction that is rolled back, so the plan
    shows what the planner can prove and not what it happens to prefer on an empty table."""
    span = ObservationSpan
    subject = (span.mdm_connection_id == 1, span.subject_kind == "computer", span.subject_id == "5")
    read = select(span.id).where(*subject, spelling)
    sql = str(read.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        await db.execute(text("SET LOCAL lock_timeout = '5s'"))
        await db.execute(text("DROP INDEX " + ", ".join((await db.execute(_OTHER_INDEXES)).scalars())))
        await db.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join((await db.execute(text(f"EXPLAIN (COSTS OFF) {sql}"))).scalars())
        await db.rollback()
    assert (_INDEX in plan) is reaches_it, plan
