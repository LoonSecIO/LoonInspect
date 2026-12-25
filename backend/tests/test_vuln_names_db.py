"""A build carried under another name keeps the library's answer (`app.core.vuln_names`).

The corpus key hashes the app's name, so "Wireshark 2.app" asked about a key nobody publishes and
read `unknown_app` while the library held that exact bundle ID and version. These tests pin the
answer it now gets, and the cases where the bundle ID and version do not settle which software this
is, where it must still read `unknown_app`.
"""

import pytest
import pytest_asyncio
from sqlalchemy import delete, event, func, insert, select, text, update

from app.catalog.service import _repair_answer_copies, judge_vuln, refresh_tenant
from app.core.content_keys import app_full_key
from app.core.database import engine
from app.core.vuln_library import load_epoch_if_new
from app.core.vuln_selection import record_acquisition, selected_signature
from app.models.schema import AppCatalogEntry, AppCatalogTitleMatch, AppCatalogVersion, InstalledApp, VulnLibraryRow
from tests.test_vuln_answer_db import (  # noqa: F401
    HERE,
    NOW,
    TARGET_TITLE_ID,
    _block,
    _device,
    _entry,
    _epoch_with_target,
    _judge,
    _statements,
    _stored,
    _update,
    _with_titles,
    acting_tenant,
    fleet,
    pytestmark,
)
from tests.test_vuln_library import SIGNATURE, WIRESHARK_BUILD, _rewritten, _row
from tests.test_vuln_library_db import _pointer, _serving, empty, foreign_tenant  # noqa: F401
from tests.test_vuln_retention_db import retained  # noqa: F401
from tests.test_vuln_selected_serving_db import selected  # noqa: F401

# Re-exported so the fixtures and the Postgres gate above apply to this file.
pytestmark = pytestmark

BUNDLE_ID = "org.wireshark.Wireshark"
COPY = ("Wireshark 2.app", BUNDLE_ID, "4.2.0")
COPY_BUILD = app_full_key(*COPY, None)
CLEAN = {
    "ids": [],
    "counts": dict.fromkeys(("total", "kev", "critical", "high", "medium", "low"), 0),
    "oldest_published": dict.fromkeys(("total", "critical", "high", "medium", "low")),
}


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def nothing_listed(db) -> None:
    """`app_catalog_versions` is global and `test_catalog_db.py` leaves the index it built, which lists this very bundle
    ID. Each test here says what Jamf lists, so it starts from nothing listed."""
    await db.execute(delete(AppCatalogVersion).where(AppCatalogVersion.bundle_id == BUNDLE_ID))
    await db.commit()


async def _listed(db, *names: str, version: str = "4.2.0") -> None:
    """Jamf's listing of Wireshark `version` under each of `names`, as `rebuild_index` writes it. The rows hang off
    the title `_with_titles` adds, so the `fleet` teardown takes them with it."""
    for name in names:
        db.add(
            AppCatalogVersion(
                title_id=TARGET_TITLE_ID,
                title_name="Wireshark",
                app_name=name,
                bundle_id=BUNDLE_ID,
                version=version,
                key_full=app_full_key(name, BUNDLE_ID, version, None),
            )
        )
    await db.commit()


async def test_a_renamed_copy_keeps_the_answer_its_build_has(db, fleet) -> None:  # noqa: F811
    """The whole point, on both ends of the update line: what the copy carries now, and what updating it closes. Its
    own keys stay its own: only the row that answers is found under the listed name. One statement, as before."""
    connection, _ = fleet
    await _with_titles(db)
    await _listed(db, "Wireshark.app")
    await _listed(db, "Wireshark.app", version="4.6.8")
    await _epoch_with_target(db, {"ids": [], "counts": CLEAN["counts"]})
    device = await _device(db, connection, "C02NAMES0001", [COPY])
    with _statements() as issued:
        await _judge(db, device)
    assert len([sql for sql in issued if "vuln_library_rows" in sql]) == 1

    entry = await _entry(db, COPY_BUILD)
    assert (entry.vuln_assessment, entry.vuln_ids, entry.vuln_counts["total"]) == ("covered", HERE, 17)
    assert entry.vuln_target_key == app_full_key("Wireshark 2.app", BUNDLE_ID, "4.6.8", None)
    assert (await _block(db, device, COPY_BUILD)).counts.total == 17
    line = await _update(db, device, COPY_BUILD)
    assert (line.assessment, line.closes, line.opens) == ("covered", 17, 0)
    match = AppCatalogTitleMatch  # And each named title's own line (#526), about the update and not the installed build.
    titles = select(match.vuln_target_counts).where(match.app_catalog_id == entry.id, match.title_id == TARGET_TITLE_ID)
    assert await db.scalar(titles) == CLEAN["counts"]


async def test_a_target_nobody_formed_a_key_for_is_not_answered_by_name(db, fleet) -> None:  # noqa: F811
    """A NULL target key means no lookup was asked for, whatever `latest_version` says beside it (#482). Finding the
    release under its listed name anyway would store an answer about a version the row does not name."""
    connection, _ = fleet
    await _with_titles(db)
    await _listed(db, "Wireshark.app")
    await _listed(db, "Wireshark.app", version="4.6.8")
    await _epoch_with_target(db, {"ids": [], "counts": CLEAN["counts"]})
    device = await _device(db, connection, "C02NAMES0006", [COPY])
    await _judge(db, device)
    entry = await _entry(db, COPY_BUILD)
    for model, mine in ((AppCatalogEntry, AppCatalogEntry.id), (AppCatalogTitleMatch, AppCatalogTitleMatch.app_catalog_id)):
        await db.execute(update(model).where(mine == entry.id).values(vuln_target_key=None))
        await judge_vuln(db, [entry], now=NOW)
        stored = (await db.execute(select(model.vuln_target_version, model.vuln_target_assessment).where(mine == entry.id))).all()
        assert set(stored) == {(None, None)}


@pytest.mark.parametrize("app", [("Wireshark 2.app", BUNDLE_ID, "4.2.1"), ("Wireshark.app", "org.wireshark.Fork", "4.2.0")])
async def test_another_version_or_bundle_id_is_another_build(db, fleet, app) -> None:  # noqa: F811
    connection, _ = fleet
    await _with_titles(db)
    await _listed(db, "Wireshark.app")
    await _epoch_with_target(db, None)
    device = await _device(db, connection, "C02NAMES0002", [app])
    await _judge(db, device)
    assert (await _block(db, device, app_full_key(*app, None))).assessment == "unknown_app"


@pytest.mark.parametrize("sibling", ["no row", "a different answer", "the same answer"])
async def test_every_listed_name_must_have_the_same_answer(db, fleet, sibling) -> None:  # noqa: F811
    """Two products can share a bundle ID. When one listed name has no row, or the rows differ, the bundle ID and
    version do not say which product this is, and picking one would publish the other's findings."""
    connection, _ = fleet
    await _with_titles(db)
    await _listed(db, "Wireshark.app", "Wireshark Preview.app")
    key = app_full_key("Wireshark Preview.app", BUNDLE_ID, "4.2.0", None)
    counts = {"total": 17, "kev": 0, "critical": 0, "high": 9, "medium": 8, "low": 0}
    same = {band: "2026-01-01T00:00:00Z" if counts[band] else None for band in CLEAN["oldest_published"]}
    extra = {
        "no row": [],
        "a different answer": [_row(key_full=key, **CLEAN)],
        "the same answer": [_row(key_full=key, ids=HERE, counts=counts, oldest_published=same)],
    }[sibling]
    await _epoch_with_target(db, None, extra=extra)
    device = await _device(db, connection, "C02NAMES0003", [COPY])
    await _judge(db, device)
    expected = "covered" if sibling == "the same answer" else "unknown_app"
    assert (await _block(db, device, COPY_BUILD)).assessment == expected


async def test_a_builds_own_row_answers_before_a_listed_name(db, fleet) -> None:  # noqa: F811
    connection, _ = fleet
    await _with_titles(db)
    await _listed(db, "Wireshark.app")
    await _epoch_with_target(db, None, extra=[_row(key_full=COPY_BUILD, **CLEAN)])
    device = await _device(db, connection, "C02NAMES0004", [COPY])
    await _judge(db, device)
    assert (await _block(db, device, COPY_BUILD)).counts.total == 0


@pytest.mark.parametrize("change", [{"platform": "ios"}, {"short_version": "4.2.0"}])
async def test_only_a_mac_build_read_by_its_short_version_is_asked_by_bundle_id(db, fleet, change) -> None:  # noqa: F811
    """Jamf's catalog lists Mac software by its short version. The same bundle ID and version on an iPad is other
    software, and a row carrying both strings holds its bundle version in the slot this would compare."""
    connection, _ = fleet
    await _with_titles(db)
    await _listed(db, "Wireshark.app")
    await _epoch_with_target(db, None)
    device = await _device(db, connection, "C02NAMES0005", [COPY])
    if "platform" in change:
        device.platform = change["platform"]
    else:
        await db.execute(update(InstalledApp).where(InstalledApp.device_id == device.id).values(**change))
    await db.commit()
    await _judge(db, device)
    assert (await _stored(db, device, COPY_BUILD))[0] is None


async def test_an_answer_found_under_an_unmoved_epoch_reaches_every_mac(db, fleet) -> None:  # noqa: F811
    """The upgrade, and every hour Jamf adds a name: the epoch is the same and no Jamf column moves, so the epoch
    alone would call each Mac's stale copy current until the next release. The pass after it writes nothing."""
    connection, _ = fleet
    await _with_titles(db)
    await _epoch_with_target(db, None)
    macs = [await _device(db, connection, f"C02NAMES001{n}", [COPY]) for n in range(3)]
    for mac in macs:
        await _judge(db, mac)
        assert (await _stored(db, mac, COPY_BUILD))[0] is None
    await _listed(db, "Wireshark.app")
    entry = AppCatalogEntry.key_full == COPY_BUILD
    await db.execute(update(AppCatalogEntry).where(entry).values(evaluated_signature="titles-v2:0:"))
    await db.commit()

    await _judge(db, macs[0])
    await _judge(db, macs[1])  # Its own check-in notices, with nothing left for it to judge.
    assert [(await _stored(db, mac, COPY_BUILD))[0] for mac in macs] == ["covered", "covered", None]
    await refresh_tenant(db)
    await db.commit()
    assert (await _stored(db, macs[2], COPY_BUILD))[0] == "covered"
    assert await _repair_answer_copies(db, now=NOW) == 0


@pytest.mark.parametrize("half", ["the build", "its update"])
async def test_a_changed_answer_under_an_unmoved_epoch_reaches_every_mac(db, fleet, half) -> None:  # noqa: F811
    """Jamf lists the build under a new name whose row differs. Both rows are `covered` in one epoch, so neither the
    epoch nor the assessment says the answer moved: only the findings do, and each Mac's copy must follow them."""
    connection, _ = fleet
    await _with_titles(db)
    version = "4.2.0" if half == "the build" else "4.6.8"
    await _listed(db, "Wireshark.app", version=version)
    renamed = _row(key_full=app_full_key("Wireshark Preview.app", BUNDLE_ID, version, None), **CLEAN)
    await _epoch_with_target(db, {"ids": HERE, "counts": {**CLEAN["counts"], "total": 17, "high": 17}}, extra=[renamed])
    macs = [await _device(db, connection, f"C02NAMES003{n}", [COPY]) for n in range(3)]
    column = InstalledApp.vuln_counts if half == "the build" else InstalledApp.vuln_target_counts

    async def totals() -> list[int]:
        held = {mac.id: await db.scalar(select(column).where(InstalledApp.device_id == mac.id)) for mac in macs}
        return [counts["total"] for counts in held.values()]

    for mac in macs:
        await _judge(db, mac)
    assert await totals() == [17, 17, 17]
    listed = AppCatalogVersion.title_id == TARGET_TITLE_ID
    await db.execute(
        update(AppCatalogVersion).where(listed).values(app_name="Wireshark Preview.app", key_full=renamed["key_full"])
    )
    await db.execute(update(AppCatalogEntry).where(AppCatalogEntry.key_full == COPY_BUILD).values(evaluated_signature="moved"))
    await db.commit()

    await _judge(db, macs[0])
    await _judge(db, macs[1])
    assert await totals() == [0, 0, 17]
    await refresh_tenant(db)
    await db.commit()
    assert await totals() == [0, 0, 0]
    assert await _repair_answer_copies(db, now=NOW) == 0


async def test_a_wrong_row_estimate_does_not_multiply_the_work(db, fleet) -> None:  # noqa: F811
    """The statistics say no build is due and a thousand are, as when a release has just moved. The first version of
    this lookup nested joins of the builds to themselves there, and ran out two timeouts in the suite over 95 builds.
    Rows handled, not seconds: a count is the same on a laptop and in CI. Nothing here is committed."""
    await _with_titles(db)
    signature = await _epoch_with_target(db, None)
    builds = 1000
    await db.execute(
        insert(AppCatalogEntry),
        [
            {"name": f"App {n}.app", "bundle_id": f"org.example.n{n}", "version": "1", "platform": "macos"}
            | {"app_hash": f"names-{n}", "version_hash": f"names-{n}", "key_title": f"names-{n}", "key_full": f"names-{n}"}
            | {"first_seen_at": NOW, "last_seen_at": NOW, "vuln_signature": signature}
            for n in range(builds)
        ],
    )
    listed = {"title_id": TARGET_TITLE_ID, "title_name": "App", "version": "1"}
    names = [{"app_name": "App.app", "bundle_id": f"org.example.n{n}", "key_full": f"listed-{n}"} | listed for n in range(builds)]
    await db.execute(insert(AppCatalogVersion), names)
    answers = {"ids": HERE, "counts": CLEAN["counts"], "oldest_published": CLEAN["oldest_published"], "truncated": False}
    await db.execute(insert(VulnLibraryRow), [{"key_full": f"listed-{n}"} | answers for n in range(builds)])
    for table in ("app_catalog", "app_catalog_versions", "vuln_library_rows"):
        await db.execute(text(f"ANALYZE {table}"))
    await db.execute(update(AppCatalogEntry).values(vuln_signature="earlier").execution_options(synchronize_session=False))
    sent: list[tuple] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        sent.append((statement, parameters))

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        async with db.begin_nested() as judged_once:
            assert await judge_vuln(db, None, now=NOW) >= builds
            answered = AppCatalogEntry.vuln_assessment == "covered", AppCatalogEntry.app_hash.like("names-%")
            assert await db.scalar(select(func.count()).select_from(AppCatalogEntry).where(*answered)) == builds
            await judged_once.rollback()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)
    ((statement, parameters),) = [one for one in sent if "vuln_library_rows" in one[0]]
    driver = (await (await db.connection()).get_raw_connection()).driver_connection
    plan = (await driver.fetchval(f"EXPLAIN (ANALYZE, FORMAT JSON) {statement}", *parameters))[0]["Plan"]
    await db.rollback()

    def handled(node: dict) -> float:
        rows = sum(node.get(name, 0) for name in ("Actual Rows", "Rows Removed by Join Filter", "Rows Removed by Filter"))
        return rows * node["Actual Loops"] + sum(handled(child) for child in node.get("Plans", ()))

    assert handled(plan) <= 100 * builds, f"{handled(plan):,.0f} rows handled to judge {builds}"


async def test_a_retained_release_answers_a_renamed_copy_from_its_own_rows(db, selected) -> None:  # noqa: F811
    """With tenant selection on, both the row and the check that listed names agree read the selected release. A newer
    one this organization has not selected calls the build clean, and must not be read."""
    connection, _ = selected
    await _with_titles(db)
    await _listed(db, "Wireshark.app")
    await record_acquisition(db, SIGNATURE)
    newer, digest = _rewritten(rows=[_row(key_full=WIRESHARK_BUILD, **CLEAN)], manifest={"asof": "2026-09-11T20:00:00Z"})
    await load_epoch_if_new(db, _pointer(digest), transport=_serving(newer))
    device = await _device(db, connection, "C02NAMES0020", [COPY])
    await _judge(db, device)
    assert await selected_signature(db) == SIGNATURE
    total = select(AppCatalogEntry.vuln_counts["total"].as_integer()).where(AppCatalogEntry.key_full == COPY_BUILD)
    assert await db.scalar(total) == 17
