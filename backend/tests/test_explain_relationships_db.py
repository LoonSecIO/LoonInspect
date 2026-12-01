"""The #1076 lab swept through the product, then read back from the extension attribute.

Spike regression (`docs/spikes/explain-ea-to-policy-scope.md`): the ring case from the click,
facts only, with every row written by the real sweep of `tests.explain_lab.LabJamf`.
"""

import json
import os
from contextlib import asynccontextmanager

import httpx
import pytest
from sqlalchemy import select

from app.ai.explain_evidence import build_evidence
from app.api.explain import ExplainOptions
from app.core.explain_relationships import POLICY_STOP
from app.core.runs import TRIGGER_SWEEP
from tests import explain_lab as lab
from tests.test_collections import connection  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.environ.get("RUN_DB_TESTS"), reason="needs Postgres; set RUN_DB_TESTS=1"),
    pytest.mark.asyncio(loop_scope="session"),
]

STOP = POLICY_STOP.format(groups="that group puts")
PILOT = "This Mac's LI Lab - OS Update Ring is Pilot."
LISTED = "Jamf lists it in LI Lab - Pilot Macs, whose criteria test this attribute (is Pilot)."
NOT_LISTED = "Jamf does not list it in LI Lab - Pilot Macs, whose criteria test this attribute (is Pilot)"


@pytest.fixture
def tenant(monkeypatch):
    from app.mdm.jamf.client import JamfClient

    fake = lab.LabJamf()

    @asynccontextmanager
    async def lab_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as client:
            yield client

    monkeypatch.setattr(JamfClient, "http", lab_http)
    return fake


async def test_ring_value_leads_to_its_groups_and_stops_before_policy_scope(db, tenant, connection):  # noqa: F811
    from app.mdm.collections import run_enabled_collections
    from app.models.schema import Device

    async def sweep():
        tenant.submit_inventory()
        result = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
        assert result.ok, result

    async def click(mac, definition=lab.RING_ID, **settings):
        device = await db.scalar(select(Device.id).where(Device.mdm_connection_id == connection.id, Device.external_id == mac))
        key = f"ea:{connection.id}:{definition}"
        copy = await build_evidence("attribute_value", db, device, key, settings=ExplainOptions(**settings))
        return [fact["value"] for fact in copy.for_reader() if fact["kind"] == "lead"], copy

    # R1: the reported click. The value, the group Jamf lists the Mac in, and where the chain stops.
    await sweep()
    lead, copy = await click(lab.MAC_A)
    assert lead == [PILOT, LISTED, STOP]
    reader = copy.for_reader()
    assert [fact["kind"] for fact in reader[:3]] == ["lead"] * 3
    assert [fact["reference"] and fact["reference"]["key"] for fact in reader[:3]] == [
        f"ea:{connection.id}:{lab.RING_ID}",
        f"group:{connection.id}:{lab.PILOT_MACS_ID}",
        None,
    ]
    model = copy.for_model(context_tokens=8192, reserve_tokens=512)
    sent = json.loads(model.data)["facts"]
    assert sent[:2] == [
        {"group_reference": "Referencing group 1 · criteria test this attribute; observed membership: in"},
        {"policy_scope": "Not collected"},
    ]
    # Neither the value, a group's name nor a criterion's operand reaches a model.
    assert "Pilot" not in model.data and "Test Macs" not in model.data
    assert not any("polic" in request.casefold() for request in tenant.requests)

    # R2: another value. The definition still tests the attribute; Jamf's current list decides.
    lead, _ = await click(lab.MAC_B)
    assert lead == ["This Mac's LI Lab - OS Update Ring is Broad.", NOT_LISTED + ".", STOP]

    # R4: the attribute clause still pairs with the value, and Jamf no longer lists the Mac.
    tenant.static_members[lab.TEST_MACS_ID].discard(lab.MAC_A)
    await sweep()
    lead, _ = await click(lab.MAC_A)
    assert lead == [
        PILOT,
        NOT_LISTED + " and also require membership of LI Lab - Test Macs, where Jamf does not list this Mac.",
        STOP,
    ]
    tenant.static_members[lab.TEST_MACS_ID].add(lab.MAC_A)

    # R8: a matching literal under another attribute and an unrelated membership add nothing.
    decoy = {**lab.DEFINITIONS[0], "id": "204", "name": "LI Lab - Decoy Ring"}
    tenant.extension_attribute_definitions.append(decoy)
    tenant.values[lab.MAC_A]["204"] = ["Pilot"]
    tenant.smart_groups.append(
        {
            "id": "315",
            "name": "LI Lab - Decoy Literal",
            "siteId": "-1",
            "criteria": lab.lab_criteria(decoy["name"], "is", "Pilot"),
        }
    )
    await sweep()
    assert tenant.lists("315", lab.MAC_A)
    lead, copy = await click(lab.MAC_A)
    assert lead == [PILOT, LISTED, STOP] and "Decoy" not in str(copy.for_reader())

    # R8: once the name stops resolving to one definition, the reference is not attributed.
    tenant.extension_attribute_definitions.append({**lab.DEFINITIONS[0], "id": "205"})
    await sweep()
    lead, _ = await click(lab.MAC_A)
    assert lead[0] == PILOT and len(lead) == 2 and "does not resolve to this definition alone" in lead[1]
    tenant.extension_attribute_definitions = [d for d in tenant.extension_attribute_definitions if d["id"] != "205"]

    # R9: both named membership steps while the outer group exists, one after it is deleted.
    tenant.smart_groups.append(
        {
            "id": lab.NESTED_PILOT_ID,
            "name": lab.NESTED_PILOT,
            "siteId": "-1",
            "criteria": [lab.criterion("Computer Group", "member of", lab.PILOT_MACS)],
        }
    )
    await sweep()
    lead, _ = await click(lab.MAC_A)
    nested = "Jamf also lists it in LI Lab - Nested Pilot, which requires membership of LI Lab - Pilot Macs."
    assert lead == [PILOT, LISTED, nested, STOP]
    tenant.smart_groups = [group for group in tenant.smart_groups if group["id"] != lab.NESTED_PILOT_ID]
    await sweep()
    lead, _ = await click(lab.MAC_A)
    assert lead == [PILOT, LISTED, STOP]

    # Evidence settings: with definitions off the reader is the 1.5.1 attribute reader.
    lead, copy = await click(lab.MAC_A, sources=["inventory", "change_log"])
    assert lead == [] and "group_reference" not in {fact["kind"] for fact in copy.for_reader()}
    # A key from another connection never reaches the lookup.
    with pytest.raises(ValueError, match="attribute_subject_unavailable"):
        device = await db.scalar(select(Device.id).where(Device.mdm_connection_id == connection.id))
        await build_evidence("attribute_value", db, device, f"ea:{connection.id + 1}:{lab.RING_ID}", settings=ExplainOptions())
