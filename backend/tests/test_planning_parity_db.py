"""Totals that disagree refuse the planning calendars as they refuse the reference walk (#1124).

`tests/test_patch_policy_walk_db.py` holds the refusal for requests with no `calendar`. The patch-delay
comparison on the Vulnerabilities page asks with `calendar=published` or `calendar=complete`, which
are computed and cached apart from the reference walk. This asks the same questions with a calendar, so a
planning chart can never be drawn from a document whose published totals this instance could not reproduce.
"""

from __future__ import annotations

import os

import pytest

from tests.test_patch_policy_walk_db import _document, _flag, _hold, _walk, fleet, held, jamf  # noqa: F401
from tests.test_patching_policy_db import accounts, viewer  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="requires a disposable PostgreSQL database"),
    pytest.mark.asyncio(loop_scope="session"),
]

APP = {"app": "wireshark", "track": "wireshark/newest"}
PLANNING = [
    {"source": source, "calendar": calendar, **align}
    for source in ("public", "jamf", "fleet")
    for calendar in ("published", "complete")
    for align in ({}, {"align": "common"})
]


async def test_totals_that_disagree_refuse_every_planning_calendar(db, held, jamf, fleet, viewer) -> None:  # noqa: F811
    await _flag(db, True)
    # While the totals agree each of these is answered, so the refusals below are the disagreement's. The
    # answers are also now cached, and a cached planning answer must not outlive the check either.
    for query in PLANNING:
        answered = await _walk(viewer, **APP, **query)
        assert answered["inputs"]["calendar"] == query["calendar"], query
        assert answered["policies"], query
    await _hold(db, _document(tamper=True))
    for query in PLANNING:
        refused = await _walk(viewer, 409, **APP, **query)
        # The refusal is the reference walk's own, filed under the source that was asked.
        assert (refused["reason"], refused["source"]) == ("parity", query["source"]), query
        assert refused["detail"].startswith("The walk of LoonSec's published dates for Wireshark (newest line)"), query
        # Beside it, the totals that disagreed as that walk found them.
        assert (refused["facts"]["stop"], refused["facts"]["key"]) == ("never", "exposed"), query
        assert refused["facts"]["published"] == refused["facts"]["walked"] + 1, query
    # The document as published is answered again: the refusal was not a state the instance kept.
    await _hold(db, _document())
    for query in PLANNING:
        assert (await _walk(viewer, **APP, **query))["inputs"]["calendar"] == query["calendar"], query
