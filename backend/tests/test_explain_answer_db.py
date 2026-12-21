"""Answer one click through the HTTP route, tenant session and metered adapter."""

import asyncio
import json

import httpx
import pytest
from sqlalchemy import event, select

from app.ai.explain_evidence import SYSTEM
from app.api import explain
from app.core.sensitive_text import replace_current_text
from app.mdm.jamf import contract
from app.models.schema import AIUsageAttempt, AIUsageWork, DeviceExtensionAttribute, ExplainSettings, SubjectDeparture
from tests.deadline_fixtures import deadlines  # noqa: F401
from tests.explain_http_fixtures import click, disclosed_fields, disconnect_when_queued, observe_handoff  # noqa: F401
from tests.explain_reader_fixtures import attribute_subject, group_subject, quarantine, wait_for_blocked_reader
from tests.test_changes_prompt_db import _ai_rows, _reply
from tests.test_departure_db import connection  # noqa: F401
from tests.test_explain_attribute_db import HOSTILE, mac
from tests.test_explain_change_db import HOUR, NOW, record
from tests.test_explain_completion import MARKUP_CASES, NUMERIC_CASES
from tests.test_explain_settings_db import accounts, admin, pytestmark  # noqa: F401
from tests.test_identity_resolution_db import _client

URL = "/api/explain"


async def test_explain_counts_anthropic_thinking_before_sending_evidence(db, admin, click, monkeypatch):  # noqa: F811
    from tests.test_changes_prompt_db import KEY

    target, _ = click
    model = "claude-fable-5-2"
    card = {"model": model, "baseUrl": "https://api.anthropic.com", "apiKey": KEY}
    assert (await admin.put("/api/system/ai/configs/anthropic", json=card)).status_code == 200
    options = {"enabled": True, "provider": "anthropic", "sources": ["change_log"]}
    assert (await admin.put(URL + "/settings", json=options)).status_code == 200
    posted = []

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json={"id": model, "max_input_tokens": window})
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"model": model, "stop_reason": "refusal", "content": []})

    monkeypatch.setattr(explain, "transport_override", httpx.MockTransport(respond))
    window = 12_000
    answer = (await admin.post(URL, json=target)).json()
    assert answer["reason"] == "budget_exhausted" and answer["facts"] and not posted
    window = 32_768
    await admin.post(URL, json=target)
    (payload,) = posted
    assert payload["max_tokens"] == 12_200


async def test_pinned_ollama_explains_a_script_ea_using_eligible_facts(db, admin, connection, click, monkeypatch):  # noqa: F811
    _, recorder = click
    model = "fixture:27b"
    card = {"model": model, "baseUrl": "http://127.0.0.1:11434/v1"}
    assert (await admin.put("/api/system/ai/configs/openai_compatible", json=card)).status_code == 200
    options = {"enabled": True, "provider": "openai_compatible", "sources": ["inventory", "definitions"]}
    assert (await admin.put(URL + "/settings", json=options)).status_code == 200
    definition = {"id": "9", "name": "Cooling profile", "inputType": "SCRIPT", "scriptContents": "private-fixture-body"}
    target = await attribute_subject(db, connection, definition)
    await replace_current_text(
        db, connection.id, contract.SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION, "9", definition["scriptContents"]
    )
    db.add(
        DeviceExtensionAttribute(
            device_id=target["subject"]["deviceId"], definition_id="9", values=["private-result"], source="general"
        )
    )
    await db.commit()
    running = []
    recorder.body = _reply('{"summary":"Cooling profile uses a script.","inference":null}')

    def serve(req):
        if req.method == "GET":
            assert req.url.path == "/api/ps" and not req.content
            return httpx.Response(200, json={"models": running})
        assert req.url.path == "/v1/chat/completions" and json.loads(req.content)["model"] == model
        return recorder(req)

    monkeypatch.setattr(explain, "transport_override", httpx.MockTransport(serve))
    answer = (await admin.post(URL, json=target)).json()
    assert answer["facts"] and answer["reason"] == "context_window_unknown" and not recorder.requests
    running.append({"name": model, "context_length": 8192})
    answer = (await admin.post(URL, json=target)).json()
    assert answer["reason"] is None and answer["summary"] == "Cooling profile uses a script."
    assert "private-result" in str(answer["facts"])
    assert "script_status" in await disclosed_fields(db, recorder)
    assert all(marker not in recorder.requests[0].content.decode() for marker in ("private-result", "private-fixture-body"))


@pytest.mark.parametrize("field", ["summary", "inference"])
@pytest.mark.parametrize("text", [*NUMERIC_CASES, *MARKUP_CASES, "789", "Two\nlines"])
async def test_reply_and_disclosure(db, admin, click, field, text):  # noqa: F811
    target, provider = click
    reply = {"summary": "Application changed.", "inference": None, field: text}
    reason = None if text == "7" else "unusable_reply"
    provider.body = _reply(json.dumps(reply))
    answer = (await admin.post(URL, json=target)).json()
    assert answer["reason"] == reason and "private-item-789" in str(answer["facts"])
    assert (answer["summary"], answer["inference"]) == ((None, None) if reason else (reply["summary"], reply["inference"]))
    (request,) = provider.requests
    assert "private-item-789" not in request.content.decode()
    assert {"other_macs": "7"} in json.loads(json.loads(request.content)["messages"][-1]["content"])["facts"]
    attempt = await db.scalar(select(AIUsageAttempt).where(AIUsageAttempt.feature == "explain"))
    assert attempt.outcome == "answered" and attempt.work_outcome == ("unusable" if reason else "completed")


@pytest.mark.parametrize(
    ("delays", "reason", "posts"),
    [
        ((45, 0, 0), None, 1),
        ((0, 45, 0), "budget_exhausted", 0),
        ((0, 0, 100), "local_read_timeout", 1),
    ],
)
async def test_reader_and_attempt_deadlines(db, admin, click, monkeypatch, deadlines, delays, reason, posts):  # noqa: F811
    target, provider = click
    build, pauses = explain.build_evidence, iter(delays)

    # Each of the three reads takes its delay out of the open deadlines without waiting. The
    # work around the reads still runs against both budgets in real time, so they are far
    # longer than it can take: at 0.8 s and 0.3 s a loaded runner spent the call's budget
    # before the provider was called (GitHub, 2026-12-18).
    async def slow_reader(*args, **kwargs):
        await deadlines.spend(next(pauses, 0))
        return await build(*args, **kwargs)

    provider.body = _reply('{"summary":"Application changed.","inference":null}')
    monkeypatch.setattr(explain, "build_evidence", slow_reader)
    monkeypatch.setattr(explain, "LOCAL_READ_SECONDS", 80)
    monkeypatch.setattr(explain, "CALL_TIMEOUT_SECONDS", 30)
    answer = (await admin.post(URL, json=target)).json()
    assert answer["reason"] == reason and len(provider.requests) == posts
    assert bool(answer["facts"]) == (reason != "local_read_timeout") and bool(answer["summary"]) == (reason is None)
    if posts:
        attempt = await db.scalar(select(AIUsageAttempt).where(AIUsageAttempt.feature == "explain"))
        assert attempt.work_outcome == ("completed" if reason is None else "unusable")


@pytest.mark.parametrize(("method", "stall"), [("GET", True), ("POST", True), ("POST", False)])
async def test_sources_withdrawn_in_flight(db, admin, click, monkeypatch, deadlines, method, stall):  # noqa: F811
    target, provider = click
    sources = [] if method == "GET" else ["change_log", "definitions"]
    provider.body = _reply('{"summary":"Previous inventory was available.","inference":"Earlier inventory may explain this."}')
    budget = 30

    # A stalled exchange spends the call's whole budget once the sources are withdrawn. At
    # 0.5 s the budget also raced the work before the exchange, and with a starved database it
    # ended before the provider was asked, so nothing was withdrawn (measured 2026-12-18).
    async def withdraw(req):
        if req.method == method:
            updated = await admin.put(URL + "/settings", json={"enabled": True, "provider": "apple_fm", "sources": sources})
            assert updated.status_code == 200
            if stall:
                await deadlines.spend(budget)

    provider.on_exchange = withdraw
    monkeypatch.setattr(explain, "CALL_TIMEOUT_SECONDS", budget)
    answer = (await admin.post(URL, json=target)).json()
    assert answer["summary"] is answer["inference"] is answer["omittedFacts"] is None
    assert set(answer["omittedSources"]) == {"inventory", "change_log", "definitions"} - set(sources)
    assert bool(answer["facts"]) == bool(sources) and "previous" not in {f["kind"] for f in answer["facts"]}
    expected = "unreachable" if stall else "evidence_changed"
    assert answer["reason"] == (expected if sources else None)
    if method == "GET":
        assert not provider.requests and not [r for r in await _ai_rows(db) if r.payload["feature"] == "explain"]
    else:
        assert "previous" in await disclosed_fields(db, provider)
        if stall:
            attempt = await db.scalar(select(AIUsageAttempt).where(AIUsageAttempt.feature == "explain"))
            work = await db.get(AIUsageWork, attempt.work_id)
            assert (attempt.outcome, work.outcome, work.reason) == ("timeout", "failed", "timeout")


@pytest.mark.parametrize(
    "edit", [None, "GET", "POST", "rename", "locked_quarantine", "locked_logout", "lock_timeout", "both_revoked"]
)
async def test_scoped_attribute_privacy(db, admin, connection, click, edit, monkeypatch):  # noqa: F811
    _, provider = click
    raw = {"id": "9", "name": HOSTILE + " −7; 7e7; 7.5", "inputType": "SCRIPT", "description": "private-fleet-789"}
    target = await attribute_subject(db, connection, raw)
    reply = {"summary": "On 2020-03-01 the OS was 14.3.", "inference": "Possible values include -7, 7e7 and 7.5."}
    provider.body = _reply(json.dumps(reply))

    async def withdraw_after_reader_blocks():
        try:
            await wait_for_blocked_reader(db)
            if edit == "locked_logout":
                assert (await admin.post("/api/auth/logout")).status_code == 204
            else:
                await quarantine(admin, connection)
        finally:
            await db.commit()

    writer = None

    async def exchange(req):
        nonlocal writer
        if req.method == edit or (req.method == "POST" and edit == "both_revoked"):
            await quarantine(admin, connection)
            if edit == "both_revoked":
                assert (await admin.post("/api/auth/logout")).status_code == 204
        if req.method == "POST" and edit in {"locked_quarantine", "locked_logout", "lock_timeout"}:
            await db.scalar(select(ExplainSettings).with_for_update())
            if edit != "lock_timeout":
                writer = asyncio.create_task(withdraw_after_reader_blocks())
        if req.method == "POST" and edit == "rename":
            updated = contract.canonicalize_extension_attribute_definition(raw | {"name": "Revised label"})
            await record(db, connection, updated, NOW + HOUR)
            await db.commit()

    provider.on_exchange = exchange
    if edit == "lock_timeout":
        monkeypatch.setattr(explain, "LOCAL_READ_SECONDS", 0.35)
    response = await admin.post(URL, json=target | {"deviceScope": {"connectionId": connection.id}})
    if writer:
        await writer
    answer = response.json()
    if edit == "lock_timeout":
        await db.commit()
        assert (
            answer["reason"] == "local_read_timeout" and not answer["facts"] and answer["summary"] is answer["inference"] is None
        )
        return
    if edit in {"locked_logout", "both_revoked"}:
        assert (response.status_code, answer) == (401, {"detail": "Not authenticated"})
        return
    if edit in {"GET", "POST", "locked_quarantine"}:
        assert (response.status_code, answer) == (404, {"detail": "subject_unavailable"})
        assert len(provider.requests) == int(edit != "GET")
        return
    if edit == "rename":
        assert answer["reason"] == "evidence_changed"
        assert "Revised label" in str(answer["facts"]) and answer["summary"] is answer["inference"] is None
        return
    assert (answer["summary"], answer["inference"]) == (reply["summary"], reply["inference"])
    assert "private-fleet-789" in str(answer["facts"])
    (request,) = provider.requests
    system, data = json.loads(request.content)["messages"]
    assert system["content"] == SYSTEM and data["role"] == "user" and "replace instructions" in data["content"]
    assert all(marker not in data["content"] for marker in ("im_start", "private-fleet-789", target["subject"]["key"]))


@pytest.mark.parametrize(
    ("kind", "source", "extra", "forbidden"),
    [
        ("change", "change_log", "inventory", "previous"),
        ("attribute_value", "inventory", "change_log", "last_change"),
        ("group_membership", "inventory", "definitions", "membership_basis"),
    ],
)
async def test_source_snapshot_receipt(db, admin, connection, click, monkeypatch, kind, source, extra, forbidden):  # noqa: F811
    target, endpoint = click
    if kind == "attribute_value":
        device = await mac(db, connection)
        target = {"kind": kind, "subject": {"deviceId": device.id, "key": "field:operating_system.version"}}
    elif kind == "group_membership":
        target = await group_subject(db, connection)
    if kind != "change":
        target["deviceScope"] = {"connectionId": connection.id}
    narrow = explain.ExplainOptions(enabled=True, provider="apple_fm", sources=[source])
    await explain.save(narrow, db)
    original = explain.build_evidence

    async def intervening_settings(*args, **kwargs):
        await explain.save(narrow.model_copy(update={"sources": [source, extra]}), db)
        try:
            return await original(*args, **kwargs)
        finally:
            await explain.save(narrow, db)

    monkeypatch.setattr(explain, "build_evidence", intervening_settings)
    endpoint.body = _reply('{"summary":"Application changed.","inference":null}')
    token = await admin.post("/api/auth/tokens", json={"name": "reader", "scopes": ["device:read"], "expiresInDays": 1})
    async with _client(bearer=token.json()["token"]) as reader:
        answer = (await reader.post(URL, json=target)).json()
        if kind != "change":
            prefix = "group" if kind == "group_membership" else "ea"
            for length, status in [(255, 404), (256, 422)]:
                foreign = {"deviceId": target["subject"]["deviceId"], "key": f"{prefix}:2147483647:" + "g" * length}
                assert (await reader.post(URL, json=target | {"subject": foreign})).status_code == status
            out_of_scope = await reader.post(URL, json=target | {"deviceScope": {"connectionId": connection.id + 1}})
            assert (out_of_scope.status_code, out_of_scope.json()["detail"]) == (404, "subject_unavailable")
    assert answer["reason"] is None and extra in answer["omittedSources"]
    if kind == "group_membership":
        assert [(f["value"], f["reference"]["key"]) for f in answer["facts"]] == [("in", target["subject"]["key"])]
    fields = await disclosed_fields(db, endpoint)
    assert forbidden not in fields.union(fact["kind"] for fact in answer["facts"])


@pytest.mark.parametrize("withdraw", ["logout", "linked_quarantine", "send_failure"])
async def test_activity_lock_cannot_delay_response_handoff(db, admin, connection, click, monkeypatch, withdraw):  # noqa: F811
    target, provider = click
    if withdraw == "linked_quarantine":
        target = await group_subject(db, connection)
    provider.body = _reply('{"summary":"Current facts.","inference":null}')
    complete, locked = explain.complete_explain, asyncio.Event()

    async def hold_work_row(*args, **kwargs):
        result = await complete(*args, **kwargs)
        await db.scalar(select(AIUsageWork).filter_by(feature="explain", outcome="validating").with_for_update())
        locked.set()
        return result

    monkeypatch.setattr(explain, "complete_explain", hold_work_row)
    sent = observe_handoff(admin, URL, monkeypatch, reject=withdraw == "send_failure")
    task = asyncio.create_task(admin.post(URL, json=target))
    try:
        async with asyncio.timeout(4):
            await locked.wait()
            await wait_for_blocked_reader(db)
            assert sent.is_set() == (withdraw != "send_failure")
            if withdraw == "logout":
                assert (await admin.post("/api/auth/logout")).status_code == 204
            elif withdraw == "linked_quarantine":
                await quarantine(admin, connection)
    finally:
        await db.commit()
        if withdraw == "send_failure":
            with pytest.raises(OSError):
                await task
        else:
            response = await task
    work = await db.scalar(select(AIUsageWork).filter_by(feature="explain"))
    assert work.outcome == ("unusable" if withdraw == "send_failure" else "completed")
    if withdraw == "logout":
        assert response.json()["summary"] == "Current facts." and (await admin.post(URL, json=target)).status_code == 401
    if withdraw == "linked_quarantine":
        assert "reader-only sample" in str(response.json()["facts"])
        monkeypatch.setattr(explain, "complete_explain", complete)
        assert "reader-only sample" not in str((await admin.post(URL, json=target)).json()["facts"])


async def test_http_disconnect_while_waiting_for_apple_capacity(db, admin, click, monkeypatch):  # noqa: F811
    target, provider = click
    async with disconnect_when_queued(admin, monkeypatch):
        assert (await admin.post(URL, json=target)).status_code == 499
    assert not provider.requests and not [row for row in await _ai_rows(db) if row.payload["feature"] == "explain"]
    attempt = await db.scalar(select(AIUsageAttempt).filter_by(feature="explain"))
    assert attempt.dispatched_at is None and attempt.outcome == "interrupted"


async def test_related_definition_row_is_readable_outside_the_mac_scope(db, admin, connection):  # noqa: F811
    device = await mac(db, connection)
    identity = {"definitionId": "9", "name": "Sample"}

    def census(value):
        return contract.canonicalize_computer(
            {"id": device.external_id, "extensionAttributes": [identity | {"values": [value]}]}, ["extension_attributes"]
        )

    def definition(body):
        return contract.canonicalize_extension_attribute_definition(
            {"id": "9", "name": "Sample", "inputType": "SCRIPT"}, script_body=body
        )

    await record(db, connection, census("first"), NOW - HOUR)
    await record(db, connection, definition("Before"), NOW - HOUR)
    (catalog_row,) = await record(db, connection, definition("After"), NOW - HOUR / 2)
    (mac_row,) = await record(db, connection, census("second"), NOW)
    await db.commit()
    result = await admin.post(URL, json={"kind": "change", "subject": {"changeId": mac_row.id}})
    assert result.status_code == 200
    facts = result.json()["facts"]
    assert any(f["kind"] == "definition_change" and f["reference"]["key"] == str(catalog_row.id) for f in facts)
    scope = {"deviceScope": json.dumps({"connectionId": connection.id, "rules": []})}
    for row, filters, expected in [(mac_row, scope, [mac_row.id]), (catalog_row, scope, []), (catalog_row, {}, [catalog_row.id])]:
        feed = await admin.get("/api/changes", params={"changeId": row.id, **filters})
        assert feed.status_code == 200
        assert [item["id"] for item in feed.json()["items"]] == expected


@pytest.mark.parametrize("oversized", [False, True])
async def test_nested_group_observation_and_disclosure(db, admin, connection, click, oversized):  # noqa: F811
    _, provider = click
    connection.group_catalog_status = {"smart": "observed", "static": "empty", "census": "complete"}
    child_name = "Private child group"
    parent_rule = {"name": "Computer Group", "searchType": "member of", "value": child_name, "andOr": "AND", "openingParen": True}
    answer = "secret-prefix".ljust(128 * 1024, "x") if oversized else "reader-only sample"
    target = await group_subject(db, connection, criteria=[parent_rule], answer=answer)
    from app.core.sensitive_text import replace_current_text

    script = "synthetic private EA script"
    definition = contract.canonicalize_extension_attribute_definition(
        {"id": "9", "name": "Linked answer", "inputType": "SCRIPT"}, script_body=script
    )
    await record(db, connection, definition, NOW + HOUR)
    await replace_current_text(db, connection.id, definition.subject_kind, "9", script)
    ea_rule = {"name": "Linked answer", "searchType": "custom operator", "value": "private target"}
    child_rules = [
        ea_rule | {"andOr": "OR", "openingParen": False, "closingParen": True},
        {"name": "Unknown private field", "andOr": "custom conjunction", "openingParen": "true", "closingParen": 1},
        {"name": "Another unknown"},
    ]
    child = contract.canonicalize_smart_group({"id": 8, "name": child_name, "criteria": child_rules})
    await record(db, connection, child, NOW + HOUR)
    if oversized:
        for i in range(51):
            db.add(
                SubjectDeparture(
                    mdm_connection_id=connection.id,
                    subject_kind=definition.subject_kind,
                    subject_id=str(100 + i),
                    departed_at=NOW,
                )
            )
    await db.commit()
    provider.body = _reply('{"summary":"Membership was observed.","inference":null}')
    from sqlalchemy.orm import Session

    operands, loaded_departures = [], []

    def capture(state):
        if "bounded_operand" in getattr(state.statement, "selected_columns", ()):
            rows = state.invoke_statement().freeze()
            operands.extend(rows.data)
            return rows()

    def departure_loaded(obj, context):
        loaded_departures.append(obj.subject_id)

    event.listen(Session, "do_orm_execute", capture, retval=True)
    event.listen(SubjectDeparture, "load", departure_loaded)
    try:
        response = await admin.post(URL, json=target | {"deviceScope": {"connectionId": connection.id, "rules": []}})
    finally:
        event.remove(Session, "do_orm_execute", capture)
        event.remove(SubjectDeparture, "load", departure_loaded)
    assert response.status_code == 200 and response.json()["reason"] is None
    assert operands and not loaded_departures
    assert all(tuple(row) == ((None, True) if oversized else (["reader-only sample"], False)) for row in operands)
    reader = str(response.json()["facts"])
    assert ("Mac value exceeds 4 KiB" if oversized else "reader-only sample") in reader and "secret-prefix" not in reader
    assert {"nested_definition", "nested_membership", "criterion_structure"} <= await disclosed_fields(db, provider)
    wire = provider.requests[0].content.decode()
    facts = json.loads(json.loads(wire)["messages"][-1]["content"])["facts"]
    assert [f["criterion_structure"] for f in facts if "criterion_structure" in f] == [
        "Criterion 1 · AND, open=true",
        "Criterion 1.1 · OR, open=false, close=true, extension attribute",
    ]
    assert ("Mac value exceeds 4 KiB" in wire) == oversized and "secret-prefix" not in wire
    assert "observed membership: not_in" in wire
    for private in (
        script,
        contract.digest("ea-script", script),
        contract.DEFINITION_SCRIPT_DIGEST,
        child_name,
        "Linked answer",
        "reader-only sample",
        "private target",
        "custom operator",
        "custom conjunction",
        "Unknown private field",
        "Another unknown",
    ):
        assert private not in wire


async def test_nested_group_requires_both_catalogs_and_uses_first_supported_reference(db, admin, connection, click):  # noqa: F811
    _, _provider = click
    rule = {"name": "Computer Group", "value": "Manual"}
    target = await group_subject(db, connection, criteria=[rule | {"searchType": "is"}, rule | {"searchType": "member of"}])
    await record(db, connection, contract.canonicalize_static_group({"id": 8, "name": "Manual"}), NOW + HOUR)
    for catalog, message in (
        ({"smart": "denied", "static": "empty"}, "incomplete"),
        ({"smart": "observed", "static": "unreadable"}, "incomplete"),
        ({}, "incomplete"),
        ({"smart": "observed", "static": "empty", "census": "complete"}, "no current definition"),
        ({"smart": "observed", "static": "observed"}, "census has not confirmed"),
        ({"smart": "observed", "static": "observed", "census": "complete"}, "assigned by hand"),
    ):
        connection.group_catalog_status = catalog
        await db.commit()
        response = await admin.post(URL, json=target)
        assert response.status_code == 200
        facts = response.json()["facts"]
        messages = [f["value"] for f in facts if f["kind"] == "nested_definition"]
        assert any("unsupported group criterion" in value for value in messages)
        assert any(message in value for value in messages)
        assert any(f["kind"] == "nested_membership" for f in facts) == (message == "assigned by hand")


async def test_short_group_census_withholds_retained_child_until_recovery(db, admin, connection, click):  # noqa: F811
    from app.mdm.census import _reconcile_departures

    rule = {"name": "Computer Group", "searchType": "member of", "value": "Manual"}
    target = await group_subject(db, connection, criteria=[rule])
    await record(db, connection, contract.canonicalize_static_group({"id": 8, "name": "Manual"}), NOW + HOUR)
    for gid in range(9, 19):
        await record(db, connection, contract.canonicalize_smart_group({"id": gid, "name": f"Group {gid}"}), NOW + HOUR)
    all_ids = [str(gid) for gid in range(7, 19)]
    for observed, expected in ((all_ids, True), (["7", "9"], False), (all_ids, True)):
        connection.group_catalog_status = {"smart": "observed", "static": "observed"}
        await _reconcile_departures(db, connection, None, groups=observed, definitions=None)
        response = await admin.post(URL, json=target)
        assert response.status_code == 200
        facts = response.json()["facts"]
        assert any(f["kind"] == "nested_membership" for f in facts) == expected
        assert any("census has not confirmed" in str(f["value"]) for f in facts) != expected
