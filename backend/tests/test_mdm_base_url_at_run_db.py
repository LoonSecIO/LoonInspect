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


async def test_scheduled_runs_and_webhooks_raise_one_alarm_a_day(db, jamf, lab) -> None:
    """It lasts until someone edits the connection, so it is rationed as an unusable credential is (#393)."""
    from app.models.schema import EventOutbox

    for _ in range(2):
        await _collect(db, lab.id, "device_sweep")
        await _collect(db, lab.id, "catalog")
        assert (await _webhook(db, lab.id, jamf.real["id"])).status_code == 503

    assert len(await _refused_runs(db, lab.id)) == 6, "every refusal is recorded"
    alarms = select(func.count(func.distinct(EventOutbox.payload["jobID"].astext))).where(
        EventOutbox.event_type == "run.failed", EventOutbox.payload["connectionID"].astext == str(lab.id)
    )
    assert await db.scalar(alarms) == 1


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
