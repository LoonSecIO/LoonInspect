"""A Mac's own build is asked about by both of its version strings, then by the short one (`catalog.service._exact_row`).

A Mac app has a short version, which its catalog row is keyed on, and a long one that names the build. When a fix
landed between two builds of one short version, the release has no row for that version and one for each build it can
tell apart. These tests pin that each Mac gets its own build's answer on every path that writes one, that an answer
written by one path is not undone by the next, and that a build with no row of its own reads exactly as it did before.
"""

import pytest
from sqlalchemy import select, text, update

from app.catalog.service import _repair_answer_copies, copy_vuln_answers, record_device_apps, refresh_tenant, rejudge_epoch
from app.core.content_keys import app_exact_key, app_full_key
from app.core.vuln_library import load_epoch_if_new
from app.core.vuln_selection import record_acquisition, selected_signature
from app.models.schema import AppCatalogEntry, InstalledApp
from tests.test_vuln_answer_db import (  # noqa: F401
    HERE,
    NOW,
    _block,
    _device,
    _entry,
    _epoch_with_target,
    _judge,
    _set_tier,
    _statements,
    _update,
    _with_titles,
    acting_tenant,
    fleet,
    pytestmark,
)
from tests.test_vuln_library import SIGNATURE, WIRESHARK_BUILD, _rewritten, _row
from tests.test_vuln_library_db import _pointer, _serving, empty, foreign_tenant  # noqa: F401
from tests.test_vuln_names_db import CLEAN, COPY, COPY_BUILD, _listed, nothing_listed  # noqa: F401
from tests.test_vuln_retention_db import retained  # noqa: F401
from tests.test_vuln_selected_serving_db import selected  # noqa: F401

pytestmark = pytestmark

AUTOUPDATE = ("Microsoft AutoUpdate.app", "com.microsoft.autoupdate2", "4.77")
SHORT = app_full_key(*AUTOUPDATE, None)
OPEN, FIXED = "4.77.24111204", "4.77.24121924"  # The fix is in the second, and both are 4.77 to an admin.
ROWS = [_row(key_full=app_exact_key(*AUTOUPDATE, OPEN)), _row(key_full=app_exact_key(*AUTOUPDATE, FIXED), **CLEAN)]
WIRESHARK = ("Wireshark.app", "org.wireshark.Wireshark", "4.2.0")


async def _mac(db, connection, serial: str, long: str | None, app=AUTOUPDATE):
    """A Mac carrying `app`, as a read that reported `long` beside its short version leaves it."""
    device = await _device(db, connection, serial, [app])
    await _reports(db, device, long, app)
    return device


async def _judged(db, connection, serial: str, long: str | None):
    device = await _mac(db, connection, serial, long)
    await _judge(db, device)
    return device


async def _reports(db, device, long: str | None, app=AUTOUPDATE) -> None:
    row = (await db.execute(select(InstalledApp).where(InstalledApp.device_id == device.id))).scalar_one()
    row.bundle_version, row.key_exact = long, app_exact_key(*app, long)
    await db.commit()


async def _total(db, device) -> int | None:
    """What the database holds, and never the identity map's copy of it (`_stored`'s reason). None is unassessed."""
    counts, assessment = (
        await db.execute(
            select(InstalledApp.vuln_counts, InstalledApp.vuln_assessment).where(InstalledApp.device_id == device.id)
        )
    ).one()
    assert (counts is None) == (assessment is None)
    return counts["total"] if counts else None


def _writes(issued: list[str]) -> list[str]:
    return [sql for sql in issued if sql.startswith("UPDATE installed_apps")]


async def test_two_macs_on_one_short_version_each_get_their_own_builds_answer(db, fleet) -> None:  # noqa: F811
    """The whole point. The version has no row, because one answer is not true of every build of it. A Mac that reports
    the short string alone still reads `unknown_app`, and so does the version's own catalog row."""
    connection, _ = fleet
    counts = {**CLEAN["counts"], "total": 60, "high": 60}
    capped = _row(key_full=app_exact_key(*AUTOUPDATE, "4.77.24100100"), counts=counts, truncated=True)
    await _epoch_with_target(db, None, extra=[*ROWS, capped])
    longs = (OPEN, FIXED, None, "4.77.1", "4.77.24100100")
    macs = [await _mac(db, connection, f"C02EXACT000{n}", long) for n, long in enumerate(longs)]
    for mac in macs:
        await _judge(db, mac)
    assert [await _total(db, mac) for mac in macs] == [1, 0, None, None, 60]
    assert (await _entry(db, SHORT)).vuln_assessment is None
    blocks = [await _block(db, mac, SHORT) for mac in macs]
    assert [block.assessment for block in blocks] == ["covered", "covered", "unknown_app", "unknown_app", "covered"]
    assert blocks[0].vuln_ids == ["CVE-2026-1000"]
    assert [block.vuln_ids_truncated for block in (blocks[0], blocks[4])] == [False, True]


@pytest.mark.parametrize(("long", "total"), [("4.2.0.1", 0), ("4.2.0.2", 17), (None, 17)])
async def test_the_exact_build_answers_before_its_short_version(db, fleet, long, total) -> None:  # noqa: F811
    """Where both have a row, the build's own is the closer claim. A build with none keeps its version's answer."""
    connection, _ = fleet
    await _epoch_with_target(db, None, extra=[_row(key_full=app_exact_key(*WIRESHARK, "4.2.0.1"), **CLEAN)])
    mac = await _mac(db, connection, "C02EXACT0010", long, WIRESHARK)
    await _judge(db, mac)
    assert await _total(db, mac) == total
    assert (await _entry(db, WIRESHARK_BUILD)).vuln_counts["total"] == 17


async def test_the_answer_survives_every_later_pass_and_costs_none_of_them_a_write(db, fleet) -> None:  # noqa: F811
    """This row differs from its catalog row for good. A pass that took that for a stale copy would put the version's
    answer back, and the next would undo it, every sweep and every hour."""
    connection, _ = fleet
    await _epoch_with_target(db, None, extra=ROWS)
    mac = await _mac(db, connection, "C02EXACT0020", OPEN)
    await _judge(db, mac)
    with _statements() as issued:
        await record_device_apps(db, mac)
        await db.commit()
    assert _writes(issued) == [] and len([sql for sql in issued if "vuln_library_rows" in sql]) == 1
    assert await _repair_answer_copies(db, now=NOW) == 0
    written = text("SELECT xmin::text FROM installed_apps WHERE device_id = :mac").bindparams(mac=mac.id)
    before = await db.scalar(written)
    assert await copy_vuln_answers(db) == 0
    assert await db.scalar(written) == before
    await refresh_tenant(db, force=True)
    await db.commit()
    assert await _total(db, mac) == 1


async def test_a_quiet_mac_whose_builds_read_as_their_version_asks_the_library_nothing(db, fleet) -> None:  # noqa: F811
    """The ordinary sweep: the two rows agree, so the stored copy is its catalog row's and there is nothing to look up."""
    connection, _ = fleet
    await _epoch_with_target(db, None)
    mac = await _mac(db, connection, "C02EXACT0021", "4.2.0.1", WIRESHARK)
    await _judge(db, mac)
    with _statements() as issued:
        await record_device_apps(db, mac)
        await db.commit()
    assert _writes(issued) == [] and [sql for sql in issued if "vuln_library_rows" in sql] == []


async def test_a_mac_rebuilt_under_one_short_version_is_asked_about_again(db, fleet) -> None:  # noqa: F811
    """AutoUpdate went from one 4.77 to the next, out of a build the release has no row for. The version, its catalog row
    and the release all stand still, and the Mac's copy is its catalog row's, so nothing on the row says to ask: the read
    that saw it does (`rebuilt`). A Mac nobody tells is put right by the hourly pass."""
    connection, _ = fleet
    await _epoch_with_target(db, None, extra=ROWS)
    told, untold = [await _mac(db, connection, f"C02EXACT003{n}", "4.77.9") for n in range(2)]
    for mac in (told, untold):
        await _judge(db, mac)
        await _reports(db, mac, FIXED)
    version_hash = await db.scalar(select(InstalledApp.version_hash).where(InstalledApp.device_id == told.id))
    await record_device_apps(db, told, rebuilt={version_hash})
    await record_device_apps(db, untold)
    await db.commit()
    assert [await _total(db, mac) for mac in (told, untold)] == [0, None]
    assert await _repair_answer_copies(db, now=NOW) == 1
    assert await _total(db, untold) == 0
    # And back to a build the release says nothing about: the old build's answer must not stay.
    await _reports(db, told, "4.77.9")
    await record_device_apps(db, told, rebuilt={version_hash})
    await db.commit()
    assert await _total(db, told) is None


async def test_a_new_release_moves_the_exact_answers_with_the_rest(db, fleet) -> None:  # noqa: F811
    """The pass an import runs, for Macs that are not checking in. The second release drops one build's row and gives
    the version one of its own, so that Mac reads its version's answer and never the last release's."""
    connection, _ = fleet
    await _epoch_with_target(db, None, extra=ROWS)
    macs = [await _mac(db, connection, f"C02EXACT004{n}", long) for n, long in enumerate((OPEN, FIXED, None))]
    for mac in macs:
        await _judge(db, mac)
    counts = {**CLEAN["counts"], "total": 2, "high": 2}
    dated = {band: "2026-01-01T00:00:00Z" if counts[band] else None for band in CLEAN["oldest_published"]}
    version = _row(key_full=SHORT, ids=["CVE-2026-1000", "CVE-2026-1001"], counts=counts, oldest_published=dated)
    signature = await _epoch_with_target(db, None, extra=[ROWS[1], version])
    await rejudge_epoch(db, now=NOW)
    await db.commit()
    assert [await _total(db, mac) for mac in macs] == [2, 0, 2]
    held = select(InstalledApp.vuln_signature).where(InstalledApp.device_id.in_([mac.id for mac in macs]))
    assert set((await db.execute(held)).scalars()) == {signature}


async def test_an_organization_with_sharing_off_gets_no_exact_answer_either(db, fleet) -> None:  # noqa: F811
    """The library stays loaded for the others on this box, so its rows are there to be found (docs/vulnerabilities.md §8)."""
    connection, _ = fleet
    await _epoch_with_target(db, None, extra=ROWS)
    macs = [await _mac(db, connection, f"C02EXACT005{n}", OPEN) for n in range(2)]
    for mac in macs:
        await _judge(db, mac)
    assert [await _total(db, mac) for mac in macs] == [1, 1]
    await _set_tier(db, "off")
    with _statements() as issued:
        await _judge(db, macs[0])
        assert await _total(db, await _judged(db, connection, "C02EXACT0052", OPEN)) is None
    assert [sql for sql in issued if "vuln_library" in sql] == []
    assert [await _total(db, mac) for mac in macs] == [None, 1]
    await refresh_tenant(db)
    await rejudge_epoch(db, now=NOW)
    await db.commit()
    assert [await _total(db, mac) for mac in macs] == [None, None]


async def test_the_update_line_is_still_about_the_release_jamf_names(db, fleet) -> None:  # noqa: F811
    """The build's half is the exact answer, the update's is the catalog row's: what updating this Mac closes."""
    connection, _ = fleet
    await _with_titles(db)
    clean_target = {"ids": [], "counts": CLEAN["counts"]}
    await _epoch_with_target(db, clean_target, extra=[_row(key_full=app_exact_key(*WIRESHARK, "4.2.0.1"))])
    mac = await _mac(db, connection, "C02EXACT0060", "4.2.0.1", WIRESHARK)
    await _judge(db, mac)
    line = await _update(db, mac, WIRESHARK_BUILD)
    assert (line.version, line.assessment, line.closes, line.opens) == ("4.6.8", "covered", 1, 0)


async def test_a_renamed_copy_keeps_its_versions_answer(db, fleet) -> None:  # noqa: F811
    """The exact key hashes the name too, and no list of names is kept for it: it misses, and the version answers."""
    connection, _ = fleet
    await _with_titles(db)
    await _listed(db, "Wireshark.app")
    await _epoch_with_target(db, None, extra=[_row(key_full=app_exact_key(*WIRESHARK, "4.2.0.1"), **CLEAN)])
    mac = await _mac(db, connection, "C02EXACT0070", "4.2.0.1", COPY)
    await _judge(db, mac)
    assert (await _block(db, mac, COPY_BUILD)).vuln_ids == HERE


async def test_a_retained_release_answers_from_its_own_exact_rows(db, selected) -> None:  # noqa: F811
    """With tenant selection on, a newer release this organization has not selected calls the build clean, and must not be
    read on any path."""
    connection, _ = selected
    mine, digest = _rewritten(rows=ROWS)
    await load_epoch_if_new(db, _pointer(digest), transport=_serving(mine))
    await record_acquisition(db, digest)
    newer, other = _rewritten(rows=[_row(key_full=ROWS[0]["key_full"], **CLEAN)], manifest={"asof": "2026-09-11T20:00:00Z"})
    await load_epoch_if_new(db, _pointer(other), transport=_serving(newer))
    mac = await _mac(db, connection, "C02EXACT0080", OPEN)
    await _judge(db, mac)
    assert await selected_signature(db) == digest != SIGNATURE
    assert await _total(db, mac) == 1
    assert await _repair_answer_copies(db, now=NOW) == 0
    await db.execute(update(InstalledApp).where(InstalledApp.device_id == mac.id).values(vuln_signature=None))
    await copy_vuln_answers(db)
    await db.commit()
    assert await _total(db, mac) == 1
    assert await db.scalar(select(AppCatalogEntry.vuln_assessment).where(AppCatalogEntry.key_full == SHORT)) is None
