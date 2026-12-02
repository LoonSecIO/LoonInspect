"""Exercise the current answer reader, admin gate and SQL aggregates through HTTP."""

import csv
import json
import os
import uuid
from io import StringIO

import pytest

from app.core.database import session_for_tenant
from app.mdm.jamf.contract import canonicalize_computer, canonicalize_extension_attribute_definition
from app.models.schema import Collection, Device, DeviceExtensionAttribute, MdmConnection
from app.observations.ledger import record_observation
from tests.test_route_sweep_db import _client, tenants  # noqa: F401

pytestmark = [
    pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="requires PostgreSQL"),
    pytest.mark.asyncio(loop_scope="session"),
]


async def test_current_scoped_attribute_breakdown(tenants):  # noqa: F811
    tenant = tenants["t1"]
    marker = uuid.uuid4().hex
    async with session_for_tenant(tenant["tenant_id"]) as db:
        conn = MdmConnection(name=marker, provider="jamf", base_url="https://example.invalid")
        db.add(conn)
        await db.flush()
        cid = conn.id
        definition = canonicalize_extension_attribute_definition(
            {"id": marker, "name": "Test choices", "inputType": {"type": "POPUP", "popupChoices": ["A", "Unused"]}}
        )
        await record_observation(db, connection_id=cid, observation=definition, aperture_digest=marker, trigger="sweep")
        for i, answers in enumerate((["A", "A", "B", "C"], ["A"], [], None)):
            subject = f"{marker}-{i}"
            mac = Device(
                mdm_connection_id=cid,
                external_id=subject,
                hostname=subject,
                serial_number=subject,
                mdm_provider="jamf",
                managed=i % 2 == 0,
            )
            db.add(mac)
            await db.flush()
            if answers is not None:
                db.add(DeviceExtensionAttribute(device_id=mac.id, definition_id=marker, values=answers, source="general"))
            if i == 0:
                older = canonicalize_computer({"id": subject, "hardware": {"model": "Retired model"}})
                await record_observation(db, connection_id=cid, observation=older, aperture_digest=marker, trigger="sweep")
            model_field = ({"model": "Mini"}, {}, {"model": None}, {"model": ""})[i]
            observation = canonicalize_computer(
                {
                    "id": subject,
                    "general": {"remoteManagement": {"managed": i % 2 == 0}},
                    "hardware": {
                        "serialNumber": subject,
                        **model_field,
                        "openRamSlots": 0,
                        "modelIdentifier": 1 if i == 0 else "1",
                    },
                    "userAndLocation": {"email": f"{subject}@example.invalid"},
                }
            )
            await record_observation(db, connection_id=cid, observation=observation, aperture_digest=marker, trigger="sweep")
        # Same definition id, same tenant, another connection. Include this Mac in a separate scope.
        peer = Device(
            mdm_connection_id=tenant["connection_id"],
            external_id=marker,
            hostname=marker,
            serial_number=marker,
            mdm_provider="jamf",
        )
        db.add(peer)
        await db.flush()
        db.add(DeviceExtensionAttribute(device_id=peer.id, definition_id=marker, source="general", values=["cross-connection"]))
        await db.commit()

    key = f"ea:{cid}:{marker}"
    url = f"/api/attributes/{key}/breakdown"
    toggle = f"/api/attributes/ea/{cid}/{marker}/chartability"
    params = {"deviceScope": json.dumps({"connectionId": cid})}
    async with _client(tenant) as client:

        async def read(key, query=params):
            response = await client.get(f"/api/attributes/{key}/breakdown", params=query)
            assert response.status_code == 200, response.text
            return response.json()

        registry = (await client.get("/api/attributes")).json()
        assert not next(item for item in registry if item["key"] == key)["chartable"]
        denied = await client.get(url, params=params)
        assert denied.status_code == 403 and "Value charts are off" in denied.json()["detail"]
        assert (await client.put(toggle, json={"chartable": True})).is_success
        async with _client(tenants["t2"]) as foreign:
            assert (await foreign.get(url)).status_code == 404
        result = await read(key, params | {"limit": 1})
        assert result == {
            "rows": [{"value": "A", "count": 2}, {"value": "Unused", "count": 0}],
            "unparsed": 0,
            "noValue": 1,
            "notReported": 1,
            "total": 4,
            "otherValues": 2,
            "otherDevices": 1,
            "multiValued": True,
            "unique": False,
            "distinctCount": 3,
        }
        other = await read(key, {"deviceScope": json.dumps({"connectionId": tenant["connection_id"]})})
        assert other["notReported"] == other["total"] > 0 and other["distinctCount"] == 0
        assert "cross-connection" not in json.dumps(other)
        half = {
            "deviceScope": json.dumps({"connectionId": cid, "rules": [{"field": "managed", "operator": "is", "value": "false"}]})
        }
        single = await read(key, half)
        assert single["total"] == 2 and not single["multiValued"]
        assert single["rows"][0] == {"value": "A", "count": 1}
        # Distinct JSON values share the same deviceScope text predicate, even with one bucket folded away.
        mixed = await read("field:hardware.modelIdentifier", params | {"limit": 1})
        assert mixed["rows"] == [{"value": "1", "count": 3, "filterValue": None}]
        mixed_scope = {
            "connectionId": cid,
            "rules": [{"field": "attribute", "key": "field:hardware.modelIdentifier", "value": "1"}],
        }
        matched = await client.get("/api/devices", params={"deviceScope": json.dumps(mixed_scope)})
        assert matched.json()["total"] == 4
        boolean = await read("field:general.remoteManagement.managed")
        assert boolean["rows"] == [{"value": False, "count": 2}, {"value": True, "count": 2}]
        assert isinstance(boolean["rows"][0]["value"], bool)
        model = await read("field:hardware.model")
        assert model["rows"] == [{"value": "Mini", "count": 1}]
        assert model["notReported"] == 3 and model["noValue"] == 0
        unknown = {"field": "attribute", "key": "field:hardware.model", "operator": "unknown"}
        query = {"deviceScope": json.dumps({"connectionId": cid, "rules": [unknown]})}
        scoped = await read(unknown["key"], query)
        devices = await client.get("/api/devices", params=query | {"withAttribute": unknown["key"]})
        assert scoped["notReported"] == scoped["total"] == devices.json()["total"] == 3
        slots = await read("field:hardware.openRamSlots")
        assert slots["rows"] == [{"from": 0, "to": 0, "count": 4}] and type(slots["rows"][0]["from"]) is int
        exact_slots = await read("field:hardware.openRamSlots", params | {"exact": "true"})
        assert exact_slots["rows"] == [{"value": 0, "count": 4, "filterValue": "0"}]
        for private_key in ("field:hardware.serialNumber", "field:user_and_location.email"):
            private = await read(private_key)
            assert private["unique"] and private["distinctCount"] == 4 and private["rows"] == []
            assert marker not in json.dumps(private)
            assert await read(private_key, params | {"exact": "true"}) == private
        missing = await client.get("/api/attributes/unknown-key/breakdown")
        assert missing.status_code == 404 and "Unknown attribute 'unknown-key'" in missing.json()["detail"]
        assert (await client.put(toggle, json={"chartable": False})).is_success
        assert (await client.get(url)).status_code == 403
        assert (await client.put(toggle, json={"chartable": True})).is_success
        async with session_for_tenant(tenant["tenant_id"]) as db:
            db.add(Collection(mdm_connection_id=cid, name=marker, kind="webhook", quarantined_extension_attributes=[marker]))
            await db.commit()
        assert (await client.get(url)).status_code == 404
        assert (await client.get(url.removesuffix("/breakdown"))).status_code == 404


async def test_typed_ranges_and_exact_values(tenants):  # noqa: F811
    tenant = tenants["t1"]
    numbers = [["-10", "0", "0", "bad", "also bad"], ["001", "+1"], ["109"], []]
    dates = ["2020-02-29", "2024-03-01T00:15:00+01:00", "2024-02-30", "not a date"]
    times = [["2024-01-01", "2024-01-01T23:30:00Z"], ["2024-03-31T01:00:00+02:00"], ["2024-03-31"], ["2024-00-01", "infinity"]]
    async with session_for_tenant(tenant["tenant_id"]) as db:
        conn = MdmConnection(name=uuid.uuid4().hex, provider="jamf", base_url="https://example.invalid")
        db.add(conn)
        await db.flush()
        cid = conn.id

        async def observe(obs):
            await record_observation(db, connection_id=cid, observation=obs, aperture_digest="ranges", trigger="sweep")

        for definition, declared, options in (
            ("n", "INTEGER", {}),
            ("wide", "INTEGER", {}),
            ("d", "DATE_TIME", {}),
            ("flat", "INTEGER", "POPUP"),
            ("p", "INTEGER", {"type": "POPUP", "popupChoices": ["001", "002"]}),
        ):
            await observe(
                canonicalize_extension_attribute_definition(
                    {
                        "id": definition,
                        "name": definition,
                        "dataType": declared,
                        "inputType": options,
                        **({"popupMenuChoices": ["001", "002"]} if options == "POPUP" else {}),
                    }
                )
            )
        for i, (values, date, stamps) in enumerate(zip(numbers, dates, times, strict=True)):
            subject = str(i)
            mac = Device(
                mdm_connection_id=cid,
                external_id=subject,
                hostname="fixture",
                serial_number=f"range-{i}",
                mdm_provider="jamf",
                managed=i < 2,
            )
            db.add(mac)
            await db.flush()
            for definition, answers in (
                ("n", values),
                ("wide", [str(2**53 - 1 + i)]),
                ("d", stamps),
                ("p", ["001"]),
                ("flat", ["001"]),
            ):
                db.add(DeviceExtensionAttribute(device_id=mac.id, definition_id=definition, values=answers, source="general"))
            await observe(canonicalize_computer({"id": subject, "purchasing": {"warrantyDate": date}}))
        await db.commit()

    async with _client(tenant) as client:

        async def get(key, rules=(), **kwargs):
            scope = json.dumps({"connectionId": cid, "rules": rules})
            response = await client.get(f"/api/attributes/{key}/breakdown", params={"deviceScope": scope, **kwargs})
            assert response.status_code == 200, response.text
            return response.json()

        for definition in ("n", "d", "p", "flat", "wide"):
            path = f"/api/attributes/ea:{cid}:{definition}/breakdown"
            assert (await client.get(path)).status_code == 403
            assert (await client.get(path, params={"exact": "true"})).status_code == 403
            toggle = f"/api/attributes/ea/{cid}/{definition}/chartability"
            assert (await client.put(toggle, json={"chartable": True})).is_success

        wide = await get(f"ea:{cid}:wide")
        assert wide["rows"] == [
            {"from": edge, "to": edge, "count": 1}
            for edge in (9007199254740991, "9007199254740992", "9007199254740993", "9007199254740994")
        ]
        number = f"ea:{cid}:n"
        numeric = await get(number)
        assert numeric["rows"] == [
            {"from": -10, "to": -1, "count": 1},
            {"from": 0, "to": 9, "count": 2},
            {"from": 100, "to": 109, "count": 1},
        ]
        assert numeric["unparsed"] == 1 and numeric["noValue"] == 1 and numeric["multiValued"]
        half = await get(number, [{"field": "managed", "operator": "is", "value": "true"}])
        assert half["total"] == 2 and all(row["from"] == row["to"] for row in half["rows"])
        exact = await get(number, exact="true")
        assert {row["value"] for row in exact["rows"]} == {"-10", "0", "001", "+1", "109", "bad", "also bad"}
        assert exact["unparsed"] == 1
        monthly = await get("field:purchasing.warrantyDate")
        assert monthly["rows"] == [
            {"from": "2020-02-01", "to": "2020-02-29", "count": 1},
            {"from": "2024-02-01", "to": "2024-02-29", "count": 1},
        ]
        assert monthly["unparsed"] == 2 and monthly["notReported"] == 0
        date_literals = await get("field:purchasing.warrantyDate", exact="true")
        assert {row["value"] for row in date_literals["rows"]} == {dates[0], "2024-02-29T23:15:00Z", *dates[2:]}
        assert date_literals["unparsed"] == 2
        daily = await get(f"ea:{cid}:d")
        assert daily["rows"] == [{"from": day, "to": day, "count": 1} for day in ("2024-01-01", "2024-03-30", "2024-03-31")]
        assert daily["unparsed"] == 1
        for definition in ("flat", "p"):
            key = f"ea:{cid}:{definition}"
            popup = await get(key)
            assert popup["rows"] == [{"value": "001", "count": 4}, {"value": "002", "count": 0}]
            assert (await get(key, exact="true"))["rows"] == popup["rows"]
            for bucket in popup["rows"]:
                rule = {"field": "attribute", "key": key, "value": bucket["value"]}
                scope = {"connectionId": cid, "rules": [rule]}
                query = {"deviceScope": json.dumps(scope)}
                listed = await client.get("/api/devices", params=query | {"withAttribute": key})
                exported = await client.get("/api/devices/export.csv", params=query)
                assert listed.status_code == exported.status_code == 200
                assert listed.json()["total"] == bucket["count"]
                items = listed.json()["items"]
                assert all(item["attributeValues"] == [bucket["value"]] for item in items)
                csv_rows = csv.DictReader(StringIO(exported.text))
                assert len(csv_rows.fieldnames) == 14
                assert [row["Serial number"] for row in csv_rows] == [item["serialNumber"] for item in items]
