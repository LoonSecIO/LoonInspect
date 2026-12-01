"""Local replay of the #1076 answer key: sweep the lab, arrange each case, click Explain this.

    cd backend
    DATABASE_URL=postgresql+asyncpg://looninspect_app:looninspect_app@127.0.0.1:55476/looninspect_lab \
    ENCRYPTION_KEY="$(openssl rand -base64 32 | tr '+/' '-_')" \
    uv run --frozen python ../docs/spikes/explain-ea-to-policy-scope/replay.py OUT_DIR [--model TAG ...]

The database must be empty and disposable: the run migrates it, writes two Jamf connections
and leaves them there. The lab tenant is `tests.explain_lab.LabJamf`, answered over an
httpx mock transport, so every row comes from the product's own sweep and no Jamf Pro
instance is contacted. Each click is the HTTP route the panel calls, signed in as an account
this run creates with a password it never prints or stores.

Writes, per case, `<case>.answer.json` (the route's reply) and `cases.json` (the arrangement,
what the lab tenant itself lists, and the reply's facts). Each `--model` repeats R1 through
that model, served by Ollama on this Mac's loopback and loaded beforehand, and adds
`R1-model-<tag>.answer.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))

from tests import explain_lab as lab

OLLAMA = "http://127.0.0.1:11434/v1"


async def main(out: Path, models: list[str]) -> None:
    from sqlalchemy import select

    from app.core.bootstrap import bootstrap_tenants, create_account
    from app.core.database import init_db, session_for_tenant, unscoped_session
    from app.core.runs import TRIGGER_SWEEP
    from app.core.tenancy import OPERATIONAL_TENANT_ID
    from app.main import app
    from app.mdm.collections import run_enabled_collections
    from app.mdm.jamf.client import JamfClient
    from app.models.schema import Device, MdmConnection

    await init_db()
    async with unscoped_session() as registry:
        await bootstrap_tenants(registry)

    tenants = {"https://li-lab-a.invalid": lab.LabJamf(tag="a"), "https://li-lab-b.invalid": lab.LabJamf(tag="b")}

    @asynccontextmanager
    async def lab_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(tenants[self._base_url.rstrip("/")].handler)) as client:
            yield client

    JamfClient.http = lab_http
    jamf, twin = tenants.values()
    cases: list[dict] = []

    async with session_for_tenant(OPERATIONAL_TENANT_ID) as db:
        email, password = f"lab-{secrets.token_hex(4)}@example.invalid", secrets.token_urlsafe(24)
        await create_account(db, email=email, display_name="lab replay", password=password, roles=("admin",))
        connections = []
        for url in tenants:
            row = MdmConnection(
                name=f"LI Lab {url[15]}",
                provider="jamf",
                base_url=url,
                credentials_encrypted=json.dumps({"clientId": "lab", "clientSecret": "lab"}),
            )
            db.add(row)
            connections.append(row)
        await db.commit()
        conn, peer = connections

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://lab.example.invalid") as panel:
            signed_in = await panel.post("/api/auth/login", json={"email": email, "password": password})
            assert signed_in.status_code == 200, signed_in.text
            panel.headers["X-CSRF-Token"] = panel.cookies.get("loon_csrf", "")

            async def sweep(tenant=jamf, connection=conn) -> dict:
                result = await run_enabled_collections(db, connection, trigger=TRIGGER_SWEEP)
                assert result.ok, result
                await db.commit()
                return {key: value for key, value in result.observations.items() if not key.startswith("throttle")}

            async def device_id(mac: str, connection=conn) -> int:
                query = select(Device.id).where(Device.mdm_connection_id == connection.id, Device.external_id == mac)
                return (await db.execute(query)).scalar_one()

            async def click(
                case, arranged, mac, subject, *, connection=conn, key_connection=None, scope=None, tenant=jamf, group=False
            ):
                """One right-click on a Mac's extension attribute value (or, with `group`, on one
                of its group memberships), as the device page sends it."""
                target = {
                    "kind": "group_membership" if group else "attribute_value",
                    "subject": {
                        "deviceId": await device_id(mac, connection),
                        "key": f"{'group' if group else 'ea'}:{(key_connection or connection).id}:{subject}",
                    },
                    "deviceScope": scope or {"match": "all", "rules": []},
                }
                reply = await panel.post("/api/explain", json=target)
                answer = reply.json() if reply.status_code == 200 else None
                if answer is not None:
                    (out / f"{case}.answer.json").write_text(json.dumps(answer, indent=1, ensure_ascii=False) + "\n")
                listed = {
                    group["name"]: tenant.lists(group["id"], mac) for group in [*tenant.static_groups, *tenant.smart_groups]
                }
                cases.append(
                    {
                        "case": case,
                        "arranged": arranged,
                        "click": {"connection": connection.name, "mac": tenant.macs[mac]["general"]["name"], "target": target},
                        "labTenantLists": listed,
                        "labTenantValues": tenant.values[mac],
                        "status": reply.status_code,
                        "reason": answer and answer["reason"],
                        "summary": answer and answer["summary"],
                        "inference": answer and answer["inference"],
                        "model": answer and answer["model"],
                        "facts": answer and [[fact["kind"], fact["label"], fact["value"]] for fact in answer["facts"]],
                    }
                )
                return answer

            a, b = lab.MAC_A, lab.MAC_B
            first = await sweep()
            await sweep(twin, peer)

            # R1, facts only: the AI flag, consent and the Explain setting are all at their defaults (off).
            await click(
                "R1", "The lab as built. A is Pilot, in Test Macs, not in Exceptions. No policy event triggered.", a, lab.RING_ID
            )
            await click(
                "R1-from-group",
                "The same sweep, clicked from the other side: A's membership of Pilot Macs.",
                a,
                lab.PILOT_MACS_ID,
                group=True,
            )
            if models:
                # Models on this Mac's loopback, reached through the product's own provider path.
                from app.api.feature_flags import update_feature_flag
                from app.api.system import update_data_sharing
                from app.core.feature_flags import AI_FEATURES_FLAG
                from app.schemas.feature_flags import FeatureFlagUpdate
                from app.schemas.system import DataSharingUpdate

                await update_feature_flag(AI_FEATURES_FLAG, FeatureFlagUpdate(enabled=True), db)
                await update_data_sharing(DataSharingUpdate(ai_inference=True), db)
            for model in models:
                # Reasoning off, as the #995 benchmark ran these models: left unset, both spend the
                # whole reply budget thinking and the click ends as `budget_exhausted`.
                card = {"model": model, "baseUrl": OLLAMA, "reasoningEffort": "none"}
                saved = await panel.put("/api/system/ai/configs/openai_compatible", json=card)
                assert saved.status_code == 200, (saved.status_code, saved.text)
                options = {
                    "enabled": True,
                    "provider": "openai_compatible",
                    "sources": ["inventory", "change_log", "definitions"],
                }
                assert (await panel.put("/api/explain/settings", json=options)).status_code == 200
                name = "R1-model-" + "".join(ch if ch.isalnum() else "-" for ch in model)
                await click(name, f"The same sweep and the same click as R1, answered with {model} on this Mac.", a, lab.RING_ID)
            if models:
                # Back to the defaults, so every later click is facts only for the reason R1 was.
                await update_feature_flag(AI_FEATURES_FLAG, FeatureFlagUpdate(enabled=False), db)
                await update_data_sharing(DataSharingUpdate(ai_inference=False), db)
                assert (await panel.put("/api/explain/settings", json=options | {"enabled": False})).status_code == 200

            await click("R2-b", "Same sweep. B is Broad.", b, lab.RING_ID)

            jamf.values[a][lab.RING_ID] = ["Broad"]
            jamf.submit_inventory()
            await sweep()
            await click("R2-a-moved", "A moved to Broad, inventory submitted, swept again.", a, lab.RING_ID)

            jamf.values[a][lab.RING_ID] = ["Pilot"]
            jamf.static_members[lab.EXCEPTIONS_ID].add(a)
            jamf.submit_inventory()
            await sweep()
            await click(
                "R3", "A back to Pilot and added to Exceptions. Pilot Notice excludes Exceptions in the lab.", a, lab.RING_ID
            )

            jamf.static_members[lab.TEST_MACS_ID].discard(a)
            jamf.submit_inventory()
            await sweep()
            await click("R4", "A still Pilot, removed from Test Macs. The AND clause fails.", a, lab.RING_ID)
            jamf.static_members[lab.TEST_MACS_ID].add(a)
            jamf.static_members[lab.EXCEPTIONS_ID].discard(a)
            jamf.submit_inventory()
            await sweep()

            await click("R5-version", "A reports a Chrome version.", a, lab.CHROME_ID)
            await click("R5-missing", "B reports Missing at standard path.", b, lab.CHROME_ID)
            jamf.values[b][lab.CHROME_ID] = ["Unknown"]
            jamf.submit_inventory()
            await sweep()
            await click("R5-unknown", "B reports Unknown: the bundle exists and its version could not be read.", b, lab.CHROME_ID)
            jamf.values[b][lab.CHROME_ID] = [lab.MISSING]

            space = jamf.group(lab.SPACE_CHECK_ID)
            jamf.submit_inventory()
            await sweep()
            await click("R6-below", "B reports 12 against less than 20.", b, lab.SPACE_ID)
            for case, threshold in (("R6-equal", "12"), ("R6-one-higher", "13")):
                space["criteria"] = lab.lab_criteria(lab.SPACE, "less than", threshold)
                # No inventory submission: the same snapshot, a criteria edit only.
                observed = await sweep()
                await click(
                    case, f"Threshold set to {threshold}, same inventory snapshot. Sweep saw {observed}.", b, lab.SPACE_ID
                )
            space["criteria"] = lab.lab_criteria(lab.SPACE, "less than", "20")
            jamf.values[b][lab.SPACE_ID] = []
            jamf.submit_inventory()
            await sweep()
            await click("R6-empty", "Threshold restored to 20. B answers with an empty measurement.", b, lab.SPACE_ID)
            jamf.values[b][lab.SPACE_ID] = ["12"]
            jamf.submit_inventory()
            await sweep()

            # R8: partial and ambiguous evidence.
            jamf.static_readable = False
            jamf.submit_inventory()
            await sweep()
            await click("R8-static-denied", "The API role loses Read Static Computer Groups (403), then a sweep.", a, lab.RING_ID)
            jamf.static_readable = True
            jamf.submit_inventory()
            await sweep()

            whole = jamf.memberships
            jamf.memberships = lambda mac: [*whole(mac), {"groupName": "row without an id", "smartGroup": True}]
            jamf.submit_inventory()
            await sweep()
            await click("R8-membership-partial", "Jamf returns one membership row without a group id.", b, lab.RING_ID)
            jamf.memberships = whole
            jamf.submit_inventory()
            await sweep()

            # The second connection reuses every name and numeric id with other relationships:
            # its Pilot Macs selects Hold, and its Mac 101 is on Hold.
            twin.values[a][lab.RING_ID] = ["Hold"]
            twin.group(lab.PILOT_MACS_ID)["criteria"] = lab.lab_criteria(lab.RING, "is", "Hold")
            twin.submit_inventory()
            await sweep(twin, peer)
            await click(
                "R8-twin-own", "Clicked on the second connection's Mac 101 (Hold).", a, lab.RING_ID, connection=peer, tenant=twin
            )
            await click(
                "R8-twin-crossed-key", "First connection's Mac, second connection's key.", a, lab.RING_ID, key_connection=peer
            )
            await click(
                "R8-twin-crossed-scope",
                "First connection's Mac under a device scope bound to the second connection.",
                a,
                lab.RING_ID,
                scope={"connectionId": peer.id, "match": "all", "rules": []},
            )
            await click("R8-twin-first", "First connection's Mac again, after the second connection changed.", a, lab.RING_ID)

            decoy = {**lab.DEFINITIONS[0], "id": "204", "name": "LI Lab - Decoy Ring"}
            jamf.extension_attribute_definitions.append(decoy)
            jamf.values[a]["204"] = ["Pilot"]
            jamf.smart_groups.append(
                {
                    "id": "315",
                    "name": "LI Lab - Decoy Literal",
                    "siteId": "-1",
                    "criteria": lab.lab_criteria(decoy["name"], "is", "Pilot"),
                }
            )
            jamf.static_groups.append({"id": "303", "name": "LI Lab - Unrelated", "siteId": "-1"})
            jamf.static_members["303"] = {a}
            jamf.submit_inventory()
            await sweep()
            await click(
                "R8-decoys",
                "A is also in a group that tests another attribute for the literal Pilot, and in an unrelated static group.",
                a,
                lab.RING_ID,
            )

            jamf.extension_attribute_definitions.append({**lab.DEFINITIONS[0], "id": "205"})
            jamf.submit_inventory()
            await sweep()
            await click("R8-duplicate-name", "A second definition takes the name LI Lab - OS Update Ring.", a, lab.RING_ID)
            jamf.extension_attribute_definitions = [
                d for d in jamf.extension_attribute_definitions if d["id"] not in ("204", "205")
            ]
            del jamf.values[a]["204"], jamf.static_members["303"]
            jamf.smart_groups = [g for g in jamf.smart_groups if g["id"] != "315"]
            jamf.static_groups = [g for g in jamf.static_groups if g["id"] != "303"]

            # R9: an indirect step, then its removal.
            jamf.smart_groups.append(
                {
                    "id": lab.NESTED_PILOT_ID,
                    "name": lab.NESTED_PILOT,
                    "siteId": "-1",
                    "criteria": [lab.criterion("Computer Group", "member of", lab.PILOT_MACS)],
                }
            )
            jamf.submit_inventory()
            await sweep()
            await click(
                "R9-nested", "Nested Pilot requires membership of Pilot Macs; Pilot Notice targets it in the lab.", a, lab.RING_ID
            )
            jamf.smart_groups = [g for g in jamf.smart_groups if g["id"] != lab.NESTED_PILOT_ID]
            jamf.submit_inventory()
            await sweep()
            await click("R9-removed", "Nested Pilot deleted and the policy target removed.", a, lab.RING_ID)

    paths = sorted({request.split("?")[0] for tenant in tenants.values() for request in tenant.requests})
    record = {
        "firstSweep": first,
        "jamfRequestPaths": paths,
        "labPoliciesNeverRequested": [policy["name"] for policy in jamf.policies],
        "cases": cases,
    }
    (out / "cases.json").write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(cases)} clicks recorded in {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--model", action="append", default=[])
    arguments = parser.parse_args()
    arguments.out.mkdir(parents=True, exist_ok=True)
    asyncio.run(main(arguments.out, arguments.model))
