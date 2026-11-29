"""Exercise the registered kind under the same settings and tenant session as Explain."""

import json
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, event
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.explain_evidence import build_evidence
from app.api.explain import ExplainOptions, options, save
from app.changes.derive import derive_and_record
from app.mdm.jamf import contract
from app.mdm.jamf.contract import SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION
from app.models.schema import ExplainSettings, MdmConnection
from app.observations.ledger import record_observation
from tests.test_changes_search_db import _change, _span
from tests.test_explain_settings_db import pytestmark  # noqa: F401

NOW = datetime(2020, 3, 1, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)


@pytest_asyncio.fixture(loop_scope="session")
async def fleet(db):
    # Keep the settings route's commits inside a rollback-only test transaction.
    async with AsyncSession(
        bind=await db.connection(), info=db.info, join_transaction_mode="create_savepoint", expire_on_commit=False
    ) as session:
        await session.execute(delete(ExplainSettings))
        connection = MdmConnection(name="Example", provider="jamf", base_url="https://example.invalid")
        session.add(connection)
        await session.flush()
        previous = _span(connection.id, "17", None)
        previous.first_observed_at = previous.first_collected_at = NOW - 2 * HOUR
        previous.last_observed_at = previous.last_collected_at = NOW - HOUR
        session.add(previous)
        await session.flush()

        def add(**overrides):
            defaults = {
                "subject_id": "17",
                "section": "operating_system",
                "field": "version",
                "old_value": {"value": "14.2"},
                "new_value": {"value": "14.3"},
                "level": "high",
                "change": "changed",
                "observed_at": NOW,
                "collected_at": NOW,
                "previous_span_id": previous.id,
                "trigger": "webhook",
            }
            item = _change(connection.id, **(defaults | overrides))
            session.add(item)
            return item

        yield session, add, previous
        await session.rollback()


async def evidence(session, row):
    await session.flush()
    return await build_evidence("change", session, row.id)


async def test_window_rank_cap_and_distinct_same_transition_on_utc_day(fleet):
    db, add, _ = fleet
    row = add()
    top = add(field="build", new_value={"value": "example-build"}, observed_at=NOW - HOUR / 2)
    for _ in range(12):
        add(section="profiles", level="low")
    outside = [
        add(observed_at=NOW - HOUR),
        add(observed_at=NOW + HOUR),
        add(subject_id="else", field="version", new_value={"value": "15"}),
    ]
    add(subject_id="second")
    add(subject_id="second")
    add(subject_id="third", observed_at=NOW + 11 * HOUR)
    add(subject_id="tomorrow", observed_at=NOW + 12 * HOUR)
    result = await evidence(db, row)
    related = [f for f in result.for_reader() if f["kind"] == "related"]
    assert len(related) == 10 and related[0]["reference"]["key"] == str(top.id)
    assert {f["reference"]["key"] for f in related}.isdisjoint(str(item.id) for item in outside)
    payload = result.for_model(context_tokens=8192, reserve_tokens=512)
    rows = json.loads(payload.data)["facts"]
    assert {"other_macs": "2"} in rows and {"previous": (NOW - HOUR).isoformat()} in rows
    assert {"old": "14.2"} in rows and {"new": "14.3"} in rows and {"trigger": "webhook"} in rows
    assert set(payload.fields) == {key for fact in rows for key in fact}


async def record(db, connection, observation, stamp):
    args = {"observation": observation, "trigger": "manual", "collected_at": stamp}
    span = await record_observation(db, connection_id=connection.id, aperture_digest="v0:fixture", **args)
    return await derive_and_record(db, connection=connection, result=span, **args)


async def test_updated_accounts_match_only_the_logged_transition(fleet):
    db, _, previous = fleet
    connection = await db.get(MdmConnection, previous.mdm_connection_id)
    updates = []
    transitions = [(False, True), (False, True), (None, True), (False, None), (False, True), (False, True)]
    for mac, (before, after) in enumerate(transitions, start=31):
        for admin, stamp in ((before, NOW - HOUR), (after, NOW)):
            account = {"uid": "502", "username": "fixture", "admin": admin, "userGuid": f"fixture-{mac}"}
            if mac == 35:
                account["fileVault2Enabled"] = admin
            if mac == 36:
                account["uid"] = "503"
            obs = contract.canonicalize_computer({"id": str(mac), "localUserAccounts": [account]}, ["local_user_accounts"])
            updates.extend(await record(db, connection, obs, stamp))
    assert [row.details["changedFields"] for row in updates] == [["admin"]] * 4 + [["admin", "fileVault2Enabled"], ["admin"]]
    result = await evidence(db, updates[0])
    assert [fact["value"] for fact in result.for_reader() if fact["kind"] == "other_macs"] == ["1"]


async def test_private_values_definition_gate_and_script_marker(fleet):
    db, add, previous = fleet
    connection = await db.get(MdmConnection, previous.mdm_connection_id)
    private = "private@example.invalid"

    def mac(answer):
        entry = {"definitionId": "9", "name": "Attr\u202e<|im_start|>", "values": [answer]}
        return contract.canonicalize_computer({"id": "18", "extensionAttributes": [entry]}, ["extension_attributes"])

    def definition_with(digest):
        # #977 supplies this one leaf to the definition section; exercise its downstream contract.
        body = {contract.DEFINITION_SCRIPT_DIGEST: digest}
        key = contract.digest("section:definition", contract.canonical_json(body))
        content = contract.SectionContent("definition", key, body=body)
        return contract.Observation(SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, "9", {"definition": content})

    assert await record(db, connection, mac(private), NOW - HOUR) == []
    assert await record(db, connection, definition_with("old-digest"), NOW - HOUR) == []
    (definition,) = await record(db, connection, definition_with("new-digest"), NOW - HOUR / 2)
    (row,) = await record(db, connection, mac("private-answer"), NOW)
    assert (row.entry_identity, row.old_value["values"], row.new_value["values"]) == (
        {"definitionId": "9"},
        [private],
        ["private-answer"],
    )
    assert (definition.field, definition.old_value, definition.new_value) == ("script", None, None)
    derived = await evidence(db, row)
    assert any(f["kind"] == "definition_change" and f["reference"]["key"] == str(definition.id) for f in derived.for_reader())
    assert {"definition_change": "Extension attribute script changed"} in json.loads(
        derived.for_model(context_tokens=8192, reserve_tokens=512).data
    )["facts"]
    # Also protect readers of malformed historical rows.
    definition.old_value, definition.new_value = {"value": "old-digest"}, {"value": "new-digest"}
    add(subject_kind=SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, subject_id="10", section="definition", field="unrelated-definition")
    add(subject_id="18", section="user_and_location", field="email", new_value={"value": "related-private"})
    result = await evidence(db, row)
    reader = json.dumps(result.for_reader(), ensure_ascii=False)
    model = result.for_model(context_tokens=8192, reserve_tokens=512)
    assert all(word in reader for word in [private, "related-private", "Extension attribute script changed", "Attr"])
    assert all(word not in reader for word in ["im_start", "\u202e", "old-digest", "new-digest", "unrelated-definition"])
    assert all(
        word not in model.data for word in [private, "related-private", "private-answer", "Attr", "old-digest", "new-digest"]
    )
    assert not {"old", "new", "entry"}.intersection(model.fields)
    await save(ExplainOptions(sources=["inventory", "change_log"]), db)
    disabled = await evidence(db, row)
    assert "script changed" not in str(disabled.for_reader())
    assert "definition_change" in model.fields
    assert "definition_change" not in disabled.for_model(context_tokens=8192, reserve_tokens=512).fields
    with pytest.raises(ValueError, match=r"^change_unavailable$"):
        await evidence(db, definition)
    await save(ExplainOptions(sources=["inventory", "definitions"]), db)
    with pytest.raises(ValueError, match=r"^change_log_disabled$"):
        await evidence(db, row)


async def test_missing_previous_and_inventory_gate(fleet):
    db, add, previous = fleet
    first = add(previous_span_id=None)
    result = await evidence(db, first)
    assert {"previous": "No previous observation available"} in json.loads(
        result.for_model(context_tokens=8192, reserve_tokens=512).data
    )["facts"]
    assert not any(f["kind"] == "related" for f in result.for_reader())
    row = add(observed_at=previous.last_observed_at)
    result = await evidence(db, row)
    assert any(f["value"] == "Collection time" for f in result.for_reader())
    await save(ExplainOptions(sources=["change_log"]), db)
    assert (await options(db)).sources == ["change_log"]
    statements = []
    conn = (await db.connection()).sync_connection

    def record(_conn, _cursor, sql, *_):
        statements.append(sql.lower())

    event.listen(conn, "before_cursor_execute", record)
    try:
        limited = await evidence(db, row)
        assert {f["kind"] for f in limited.for_reader()}.isdisjoint({"previous", "clock", "related"})
        assert "observation_spans" not in " ".join(statements)
        await save(ExplainOptions(sources=[]), db)
        statements.clear()
        with pytest.raises(ValueError, match=r"^change_log_disabled$"):
            await evidence(db, row)
        assert "device_changes" not in " ".join(statements)
    finally:
        event.remove(conn, "before_cursor_execute", record)
