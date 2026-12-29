"""Proposals use the AI gate, local inventory counts, and never write a saved scope or plan."""

import json

import httpx
from sqlalchemy import func, select

from app.ai.adapters import MAX_MODEL_ID_CHARS
from app.core import device_scope_proposal as proposals
from app.models.schema import ApplicationPatchPlan
from tests.patch_plan_fixtures import accounts, admin, flag_off, github, inventory  # noqa: F401
from tests.test_application_patch_plans_db import pytestmark as pytestmark
from tests.test_changes_prompt_db import _ai_rows, _reset, _saved, _switches


async def test_proposal_consent_disclosure_count_and_no_plan_write(db, admin, inventory, monkeypatch):  # noqa: F811
    source, _, _ = inventory
    scope = {
        "connectionId": source,
        "match": "all",
        "rules": [
            {"field": "contact", "operator": "within", "value": "14"},
            {"match": "any", "rules": [{"field": "managed", "operator": "unknown"}, {"field": "site", "value": "HQ"}]},
        ],
    }
    sent = []
    answer = {"scope": scope, "unsupported": []}

    def endpoint(request):
        sent.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "reported\nmodel\u200b " + "m" * 5000,
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(answer)}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 60},
            },
        )

    monkeypatch.setattr(proposals, "transport_override", httpx.MockTransport(endpoint))
    await _reset(db)
    try:
        await _switches(db, flag=True, consent=False)
        await _saved(db, "openai_compatible", "qwen3.8:27b-mlx")
        payload = {
            "question": "Contact within 14 days AND (managed unknown OR site HQ)",
            "scope": {"connectionId": source},
            "provider": "openai_compatible",
        }
        response = await admin.post("/api/application-patch-plans/propose-scope", json=payload)
        assert response.status_code == 409 and not sent
        await _switches(db, flag=True, consent=True)
        before = await db.scalar(select(func.count()).select_from(ApplicationPatchPlan))
        response = await admin.post("/api/application-patch-plans/propose-scope", json=payload)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["outcome"] == "proposed" and body["matchedDevices"] == 1
        assert body["model"] == "qwen3.8:27b-mlx"
        assert body["reportedModel"] == ("reported model " + "m" * 5000)[:MAX_MODEL_ID_CHARS]
        assert body["scope"]["rules"][1]["match"] == "any"
        logs = await _ai_rows(db)
        assert any(row.payload.get("feature") == "device_scope_proposal" for row in logs)
        assert await db.scalar(select(func.count()).select_from(ApplicationPatchPlan)) == before
        assert "serial-" not in json.dumps(sent) and "host-" not in json.dumps(sent)
        answer["unsupported"] = ["Cannot scope FileVault here"]
        body = (await admin.post("/api/application-patch-plans/propose-scope", json=payload)).json()
        assert body["outcome"] == "unsupported" and body["scope"] is None
    finally:
        await _reset(db)


async def test_scope_options_do_not_borrow_attribute_ids_from_another_jamf(db, admin, inventory):  # noqa: F811
    from app.models.schema import Device, DeviceExtensionAttribute, InstalledApp

    source, app_hash, _ = inventory
    selected = await db.scalar(
        select(Device.id).where(Device.mdm_connection_id == source, Device.external_id == "1", Device.platform == "macos")
    )
    other = await db.scalar(select(InstalledApp.device_id).where(InstalledApp.app_hash == app_hash, InstalledApp.version == "88"))
    db.add_all(
        [
            DeviceExtensionAttribute(
                device_id=selected, definition_id="19", name="Update Ring", values=["Pilot"], source="general"
            ),
            DeviceExtensionAttribute(
                device_id=other, definition_id="19", name="Unrelated attribute", values=["Pilot"], source="general"
            ),
        ]
    )
    await db.commit()
    response = await admin.get(
        "/api/application-patch-plans/scope-options", params={"deviceScope": json.dumps({"connectionId": source})}
    )
    assert response.status_code == 200
    assert response.json()["attributes"] == [{"id": "19", "name": "Update Ring"}]


async def test_unit_proposal_checks_local_provider_and_never_sends_unit_names(db, admin, inventory, monkeypatch):  # noqa: F811
    from app.mdm.org_units import record_org_units
    from app.models.schema import Device, MdmConnection

    source, _, _ = inventory
    name = (await db.get(MdmConnection, source)).name
    preview = MdmConnection(name=name + "-other-mdm", provider="addigy", base_url="https://preview.example.invalid")
    db.add(preview)
    mac = await db.scalar(
        select(Device).where(Device.mdm_connection_id == source, Device.external_id == "1", Device.platform == "macos")
    )
    mac.department_id = "711"
    for kind in ("department", "building"):
        await record_org_units(db, connection_id=source, kind=kind, units=[{"id": "711", "name": f"Confidential {kind}"}])
    await db.commit()
    sent = []
    rule = {"field": "department", "operator": "is", "value": "711", "unitConnectionId": source}
    draft = {"connectionId": source, "rules": [{"match": "any", "rules": [rule]}]}

    def endpoint(request):
        sent.append(json.loads(request.content))
        content = json.dumps({"scope": draft, "unsupported": []})
        return httpx.Response(
            200,
            json={"model": "model", "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": content}}]},
        )

    monkeypatch.setattr(proposals, "transport_override", httpx.MockTransport(endpoint))
    await _reset(db)
    try:
        await _switches(db, flag=True, consent=True)
        await _saved(db, "openai_compatible", "qwen3.8:27b-mlx")
        payload = {
            "question": "Keep the department filter",
            "scope": json.loads(json.dumps(draft)),
            "provider": "openai_compatible",
        }
        path = "/api/application-patch-plans/propose-scope"
        response = await admin.post(path, json=payload)
        body = response.json()
        assert body["outcome"] == "proposed" and body["matchedDevices"] == 1
        assert body["scope"]["rules"][0]["rules"][0]["unitConnectionId"] == source
        supplied = json.loads(sent[0]["messages"][-1]["content"])["available"]
        assert "orgUnits" not in supplied and "Confidential" not in json.dumps(sent)
        assert all("provider" not in item for item in supplied["connections"])
        rule.update(unitConnectionId=preview.id, operator="is_not")
        invalid = (await admin.post(path, json=payload)).json()
        assert invalid["outcome"] == "unusable" and invalid["scope"] is None
        # A malformed starting scope must fail before any model request.
        response = await admin.post(path, json={**payload, "scope": draft})
        assert response.status_code == 422 and len(sent) == 2
    finally:
        await db.delete(preview)
        await db.commit()
        await _reset(db)
