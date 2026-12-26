# ruff: noqa: F811 — imported pytest fixtures are injected by name.
"""An http:// Jamf URL after ALLOW_INSECURE_MDM_BASE_URL is turned off, against a real Postgres.

The connection was saved, and read once, while the setting was on. With it off, every kind of run is refused before
anything leaves for Jamf Pro, and each place an operator looks says why in one sentence: the run, the page, the answer
to a webhook or to Update this device, and the log line of a sign-in kept ready.

Gated on RUN_DB_TESTS like the other database-backed suites.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.core.config import settings
from tests.test_device_history_db import ingest
from tests.test_jamf_sign_in_db import _drop_connection, _make_connection, _webhook
from tests.test_tenant_switch_db import accounts, admin  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]


@pytest_asyncio.fixture(loop_scope="session")
async def lab(db, jamf, monkeypatch):
    connection = await _make_connection(db, "no_cache")
    connection.base_url = "http://jamf.corp.internal:8080"
    await db.commit()
    seen = SimpleNamespace(id=connection.id, name=connection.name, url=f"/api/mdm/connections/{connection.id}")
    try:
        monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
        seen.device_id = (await ingest(db, connection, jamf)).id
        monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", False)
        jamf.requests.clear()
        yield seen
    finally:
        await _drop_connection(db, seen.id)


async def _collect(db, connection_id: int, kind: str) -> None:
    """One collection, the way the scheduler's tick runs it."""
    from app.mdm.collections import run_one_collection
    from app.models.schema import Collection

    row = await db.scalar(select(Collection).where(Collection.mdm_connection_id == connection_id, Collection.kind == kind))
    await run_one_collection(db, row, trigger="sweep")


async def _refused_runs(db, connection_id: int) -> list[str]:
    from app.models.schema import Run

    rows = await db.execute(select(Run.error).where(Run.mdm_connection_id == connection_id, Run.status == "failed"))
    return list(rows.scalars())


@pytest.mark.parametrize(
    ("path", "log_line"),
    [
        ("device_sweep", "jamf sweep refused"),
        ("catalog", "jamf catalog refresh refused"),
        ("sync now", "jamf sweep refused"),
        ("webhook", "jamf webhook refused"),
        ("update this device", "Update this device failed"),
    ],
)
async def test_security_no_run_sends_the_secret_over_http_once_the_opt_in_is_off(
    admin, db, jamf, lab, caplog, path: str, log_line: str
) -> None:
    """SECURITY: on every path a run can start from. The caller of a webhook is told 503, not that Jamf Pro failed:
    nothing was asked of it."""
    if path == "sync now":
        answer, expected = await admin.post(f"{lab.url}/sync"), 202
    elif path == "webhook":
        answer, expected = await _webhook(db, lab.id, jamf.real["id"]), 503
    elif path == "update this device":
        answer, expected = await admin.post(f"/api/devices/{lab.device_id}/refresh"), 409
    else:
        answer, expected = await _collect(db, lab.id, path), None

    assert jamf.requests == [], "nothing may leave for Jamf Pro"
    shown = (await admin.get(lab.url)).json()["credentialProblem"]
    assert lab.name in shown and "Set ALLOW_INSECURE_MDM_BASE_URL=true" in shown
    assert await _refused_runs(db, lab.id) == [shown], "the run and the connection's row say the same"
    assert f"{log_line}: {shown}" in caplog.messages, "and so does the container log"
    if answer is not None:
        assert answer.status_code == expected, answer.text
        assert path == "sync now" or answer.json()["detail"] == shown


async def test_security_no_sign_in_is_kept_ready_over_http_once_the_opt_in_is_off(admin, db, jamf, lab, caplog) -> None:
    from app.main import sign_in_tick
    from app.mdm.jamf.sign_in import SIGN_INS
    from app.models.schema import MdmConnection

    connection = await db.get(MdmConnection, lab.id)
    connection.token_cache_mode, tenant_id = "perpetual", str(connection.tenant_id)
    await db.commit()

    await sign_in_tick()

    assert SIGN_INS.get(tenant_id, lab.id) is None and jamf.requests == []
    shown = (await admin.get(lab.url)).json()["credentialProblem"]
    (line,) = [record for record in caplog.records if getattr(record, "connection_id", None) == lab.id]
    assert shown in line.getMessage() and line.exc_info is None


async def test_with_the_credential_unusable_too_the_row_and_the_run_name_that_first(admin, db, lab) -> None:
    """Two problems, one sentence at a time, and the same one in both places."""
    from app.models.schema import MdmConnection

    (await db.get(MdmConnection, lab.id)).credentials_encrypted = json.dumps({})
    await db.commit()
    await _collect(db, lab.id, "device_sweep")

    shown = (await admin.get(lab.url)).json()["credentialProblem"]
    assert shown.startswith("Re-enter the Jamf API client") and await _refused_runs(db, lab.id) == [shown]


async def _alarms(db, connection_id: int) -> int:
    from app.models.schema import EventOutbox

    alarms = select(func.count(func.distinct(EventOutbox.payload["jobID"].astext))).where(
        EventOutbox.event_type == "run.failed", EventOutbox.payload["connectionID"].astext == str(connection_id)
    )
    return await db.scalar(alarms)


async def test_scheduled_runs_and_webhooks_raise_one_alarm_a_day(db, jamf, lab) -> None:
    """It lasts until someone edits the connection, so it is rationed as an unusable credential is (#393)."""
    for _ in range(2):
        await _collect(db, lab.id, "device_sweep")
        await _collect(db, lab.id, "catalog")
        assert (await _webhook(db, lab.id, jamf.real["id"])).status_code == 503

    assert len(await _refused_runs(db, lab.id)) == 6, "every refusal is recorded"
    assert await _alarms(db, lab.id) == 1


@pytest.mark.parametrize("sweeps", [1, 2])
async def test_sync_now_shares_the_days_one_alarm(admin, db, lab, sweeps: int) -> None:
    """Pressed again, and beside the schedule. With two sweeps on the connection the run says the sentence once, or its text
    would not be the one the day's alarm carried."""
    from app.models.schema import Collection, Run, RunLogLine

    if sweeps == 2:
        db.add(Collection(mdm_connection_id=lab.id, name="A second sweep", kind="device_sweep", enabled=True))
        await db.commit()
    await _collect(db, lab.id, "device_sweep")
    for _ in range(3):
        assert (await admin.post(f"{lab.url}/sync")).status_code == 202

    shown = (await admin.get(lab.url)).json()["credentialProblem"]
    assert await _refused_runs(db, lab.id) == [shown] * 4, "every refusal is recorded, in the row's own words"
    tried = select(Collection.last_run_status).where(Collection.mdm_connection_id == lab.id, Collection.kind == "device_sweep")
    assert list(await db.scalars(tried)) == ["failed"] * sweeps, "a refused sweep does not keep the next one from its turn"
    assert await _alarms(db, lab.id) == 1
    withheld = "run.failed not emitted: this connection already reported this failure today"
    lines = select(func.count()).select_from(RunLogLine).join(Run, Run.id == RunLogLine.run_id)
    lines = lines.where(Run.mdm_connection_id == lab.id, RunLogLine.message == withheld)
    assert await db.scalar(lines) == 3, "and each run whose alarm was withheld says so"


@pytest.mark.parametrize(("lasting", "alarms"), [([False], 2), ([True, False], 2), ([True, True], 1)])
async def test_sync_now_still_raises_every_ordinary_failure(
    admin, db, lab, monkeypatch, lasting: list[bool], alarms: int
) -> None:
    """Only a failure that lasts until a person changes something is held to one alarm. An ordinary one beside it is news."""
    from app.mdm import collections
    from app.mdm.service import ConnectionSyncResult
    from app.models.schema import Collection

    db.add_all(
        Collection(mdm_connection_id=lab.id, name=f"Sweep {n}", kind="device_sweep", enabled=True) for n in range(1, len(lasting))
    )
    await db.commit()
    kinds: list[bool] = []

    async def fails(_db, _collection, **_kwargs) -> ConnectionSyncResult:
        standing = lasting[len(kinds) % len(lasting)]
        kinds.append(standing)
        return ConnectionSyncResult(connection_id=lab.id, ok=False, error=f"made up, lasting: {standing}", standing=standing)

    monkeypatch.setattr(collections, "run_one_collection", fails)
    for _ in range(2):
        assert (await admin.post(f"{lab.url}/sync")).status_code == 202
    assert kinds == lasting * 2 and await _alarms(db, lab.id) == alarms


@pytest.mark.parametrize(
    ("said", "alarms"),
    [
        # One refusal, named by what each run was reading: one thing to fix.
        ([("refused a list", ("refused one",)), ("refused one", ("refused a list",))], 1),
        # A lasting failure nobody listed is another thing to fix, and has its own alarm.
        ([("refused a list", ("refused one",)), ("something else", ())], 2),
    ],
)
async def test_one_failure_in_another_runs_words_is_still_one_alarm(admin, db, lab, monkeypatch, said, alarms: int) -> None:
    from app.mdm import collections
    from app.mdm.service import ConnectionSyncResult

    turn = iter(said * 2)

    async def fails(_db, _collection, **_kwargs) -> ConnectionSyncResult:
        error, others = next(turn)
        return ConnectionSyncResult(connection_id=lab.id, ok=False, error=error, standing=True, also_said_as=others)

    monkeypatch.setattr(collections, "run_one_collection", fails)
    for _ in range(4):
        assert (await admin.post(f"{lab.url}/sync")).status_code == 202
    assert len(await _refused_runs(db, lab.id)) == 4 and await _alarms(db, lab.id) == alarms


async def test_two_failures_in_one_press_are_not_hidden_by_one_of_them(admin, db, lab, monkeypatch) -> None:
    """Joined, their text is their own: the day's alarm for the first says nothing of the second."""
    from app.mdm import collections
    from app.mdm.service import ConnectionSyncResult
    from app.models.schema import Collection

    def failed(error: str) -> ConnectionSyncResult:
        return ConnectionSyncResult(connection_id=lab.id, ok=False, error=error, standing=True, also_said_as=("refused one",))

    async def press(*errors: str) -> int:
        turn = iter(errors)

        async def fails(_db, _collection, **_kwargs) -> ConnectionSyncResult:
            return failed(next(turn))

        monkeypatch.setattr(collections, "run_one_collection", fails)
        assert (await admin.post(f"{lab.url}/sync")).status_code == 202
        return await _alarms(db, lab.id)

    assert await press("refused one") == 1
    db.add(Collection(mdm_connection_id=lab.id, name="A second sweep", kind="device_sweep", enabled=True))
    await db.commit()
    assert await press("refused a list", "refused a list") == 1, "the same failure, twice in one press"
    assert await press("refused a list", "something else") == 2, "and one that is news"


async def test_sync_now_runs_the_next_sweep_after_one_that_lost_a_device(admin, db, jamf, lab, monkeypatch) -> None:
    """A sweep that tolerates one device's failure rolled the session back too, and still says it went well."""
    from app.mdm import service
    from app.models.schema import Collection, Run

    db.add(Collection(mdm_connection_id=lab.id, name="A second sweep", kind="device_sweep", enabled=True))
    await db.commit()
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    jamf.seed(3)
    ingest_one, refused = service.ingest_computer, []

    async def one_bad_device(session, *args, **kwargs):
        if not refused:
            refused.append(True)
            # Part way through, as a real one is. With no statement sent there is no transaction, and the rollback does nothing.
            await session.scalar(select(func.count()).select_from(Collection))
            raise RuntimeError("one device could not be recorded")
        return await ingest_one(session, *args, **kwargs)

    monkeypatch.setattr(service, "ingest_computer", one_bad_device)
    assert (await admin.post(f"{lab.url}/sync")).status_code == 202

    run = await db.scalar(
        select(Run).where(Run.mdm_connection_id == lab.id, Run.trigger == "manual").order_by(Run.started_at.desc())
    )
    assert refused and (run.status, run.devices_failed) == ("succeeded", 1), run.error
    tried = select(Collection.last_run_status).where(Collection.mdm_connection_id == lab.id, Collection.kind == "device_sweep")
    assert list(await db.scalars(tried)) == ["ok", "ok"]


@pytest.mark.parametrize("problem", ["the base url", "the credential"])
async def test_update_this_device_shares_the_days_one_alarm(admin, db, jamf, lab, problem: str) -> None:
    """Pressed again and again, beside the schedule and Sync now. It says what they say, or the day's alarm is not found."""
    from app.models.schema import MdmConnection

    if problem == "the credential":
        connection = await db.get(MdmConnection, lab.id)
        connection.base_url, connection.credentials_encrypted = "https://jamf.example.com", json.dumps({})
        await db.commit()
    shown = (await admin.get(lab.url)).json()["credentialProblem"]
    for _ in range(3):
        answer = await admin.post(f"/api/devices/{lab.device_id}/refresh")
        assert (answer.status_code, answer.json()["detail"]) == (409, shown)
    await _collect(db, lab.id, "device_sweep")
    assert (await admin.post(f"{lab.url}/sync")).status_code == 202

    assert await _refused_runs(db, lab.id) == [shown] * 5 and jamf.requests == []
    assert await _alarms(db, lab.id) == 1


async def test_update_this_device_still_raises_every_ordinary_failure(admin, db, jamf, lab, monkeypatch) -> None:
    from app.models.schema import Device

    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    external_id = (await db.get(Device, lab.device_id)).external_id
    for _ in range(2):
        jamf.transient.append((f"computers-inventory-detail/{external_id}", 404, {}))
        assert (await admin.post(f"/api/devices/{lab.device_id}/refresh")).status_code == 502
    errors = await _refused_runs(db, lab.id)
    assert len(errors) == 2 and errors[0] == errors[1], "the same words twice"
    assert await _alarms(db, lab.id) == 2, "and Jamf may answer the next press, so neither is held back"


async def test_either_way_out_clears_the_row_and_the_next_run_works(admin, db, jamf, lab, monkeypatch) -> None:
    """The two fixes docs/troubleshooting.md §12 gives: the setting back on, or the URL moved to https."""
    from app.mdm.collections import run_enabled_collections
    from app.models.schema import MdmConnection

    async def works() -> bool:
        assert (await admin.get(lab.url)).json()["credentialProblem"] is None
        connection = await db.get(MdmConnection, lab.id, populate_existing=True)
        return (await run_enabled_collections(db, connection, trigger="sweep")).ok

    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", True)
    assert await works()
    monkeypatch.setattr(settings, "allow_insecure_mdm_base_url", False)

    # An address, so the save has no name to look up.
    moved = {"baseUrl": "https://10.0.5.20:8443", "credentials": {"clientSecret": "secret"}}
    assert (await admin.patch(lab.url, json=moved)).status_code == 200
    assert await works()
