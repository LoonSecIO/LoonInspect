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

from sqlalchemy import ColumnElement, Subquery, and_, distinct, func, select
from sqlalchemy.orm import aliased

from app.models.schema import AppCatalogVersion, VulnCorpusReleaseRow, VulnLibraryRow

LibraryRow = type[VulnLibraryRow] | type[VulnCorpusReleaseRow]


def answering_keys(
    asked: Subquery, row_type: LibraryRow, matching: Callable[[LibraryRow, ColumnElement], ColumnElement[bool]]
) -> Subquery:
    """`(id, key_full)` for every row of `asked`: the library key that answers for it, or NULL.

    `asked` supplies `id`, `key_full`, `bundle_id`, `version` and `by_build`. The last says whether the
    row may be asked about by bundle ID and version at all: Jamf's patch catalog lists Mac software by
    its short version, so a row of another platform, or one that carries both version strings, may not.
    A NULL `key_full` is a question nobody has formed, and is never answered here.

    `matching` is the caller's own join, because the caller knows which release it is reading.
    """
    own, listed, row = aliased(row_type), aliased(AppCatalogVersion), aliased(row_type)
    answer = func.jsonb_build_array(row.ids, row.counts, row.oldest_published, row.truncated)
    named = (
        select(asked.c.id, func.min(row.key_full).label("key_full"))
        .select_from(asked)
        .join(listed, and_(listed.bundle_id == asked.c.bundle_id, listed.version == asked.c.version))
        .outerjoin(row, matching(row, listed.key_full))
        .where(asked.c.by_build, asked.c.key_full.is_not(None), listed.key_full.is_not(None))
        .group_by(asked.c.id)
        # A listed name with no row is an array of nulls, so it counts as one more answer.
        .having(func.count(distinct(answer)) == 1)
        .subquery()
    )
    return (
        select(asked.c.id, func.coalesce(own.key_full, named.c.key_full).label("key_full"))
        .select_from(asked)
        .outerjoin(own, matching(own, asked.c.key_full))
        .outerjoin(named, named.c.id == asked.c.id)
        .subquery()
    )
