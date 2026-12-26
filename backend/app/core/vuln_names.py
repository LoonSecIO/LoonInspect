"""Which library row answers for a build: its own, or the one Jamf lists the same build under.

The corpus key hashes the app's name, so a Mac whose copy carries another name asked about a key
nobody publishes and read `unknown_app` for a build the library holds: "Google Chrome 2.app" beside
the copy it was meant to replace, or "Codex.app" the week Jamf renamed that app "ChatGPT.app".

The name was never part of the claim. The corpus is compiled per bundle ID: every name Jamf lists
for one bundle ID and version gets the row that bundle ID and version earned. So a build whose own
key has no row is asked about again under those listed names (`app_catalog_versions`), by exact bundle
ID and exact version. That repeats what the library says about the build. It infers nothing, and
ruling R-D stands: a row in the library is still the only thing that means "assessed"
(docs/vulnerabilities.md §4f).

It answers only when **every** name listed for the build has a row and the rows agree. A name with no
row, or two rows that differ, means the bundle ID and version do not settle which software this is,
and the build stays `unknown_app`.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import ColumnElement, Lateral, distinct, func, select, true
from sqlalchemy.orm import aliased

from app.models.schema import AppCatalogVersion, VulnCorpusReleaseRow, VulnLibraryRow

LibraryRow = type[VulnLibraryRow] | type[VulnCorpusReleaseRow]


def answering_key(
    row_type: LibraryRow,
    matching: Callable[[LibraryRow, ColumnElement], ColumnElement[bool]],
    *,
    key_full: ColumnElement,
    bundle_id: ColumnElement,
    version: ColumnElement,
    by_build: ColumnElement[bool] | None = None,
) -> Lateral:
    """The library key that answers for the build the enclosing row describes, as `key_full`, or NULL. Join it
    `ON true`: it always holds one row.

    `by_build` says whether the build may be asked about by bundle ID and version at all: Jamf's patch
    catalog lists Mac software by its short version, so a row of another platform, or one that carries both
    version strings, may not. A NULL `key_full` is a question nobody has formed, and is never answered here.

    `matching` is the caller's own join, because the caller knows which release it is reading.

    **One build at a time, through two indexes, on purpose.** Joining the asking rows to themselves reads
    better and runs as fast while the planner's row counts are right. On an organization whose rows the
    statistics have not caught up with it nested those joins, and the work grew with the cube of the builds.
    `OFFSET 0` keeps the lookup from being folded into the caller's join, where it could run once per pair.
    """
    own, listed, row = aliased(row_type), aliased(AppCatalogVersion), aliased(row_type)
    answer = func.jsonb_build_array(row.ids, row.counts, row.oldest_published, row.truncated)
    mine = select(own.key_full).where(matching(own, key_full)).correlate_except(own).scalar_subquery()
    named = (
        select(func.min(row.key_full))
        .select_from(listed)
        .outerjoin(row, matching(row, listed.key_full))
        .where(listed.bundle_id == bundle_id, listed.version == version, listed.key_full.is_not(None))
        .where(true() if by_build is None else by_build, key_full.is_not(None))
        # A listed name with no row is an array of nulls, so it counts as one more answer.
        .having(func.count(distinct(answer)) == 1)
        .correlate_except(listed, row)
        .scalar_subquery()
    )
    return select(func.coalesce(mine, named).label("key_full")).offset(0).lateral()
