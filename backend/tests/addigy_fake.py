"""A stand-in Addigy organization: the five reads the connector makes, answered from one real Mac's sanitized replies.

The fixtures are a macOS 27.2.1 virtual machine enrolled in a test organization, read on 2026-12-24 with every identifier,
name and address replaced. Every request is recorded, and `answers` scripts a status in front of a path to act out an
expired token, a missing permission, a throttle or a gateway's failure.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import httpx

FIXTURES = Path(__file__).parent / "fixtures" / "addigy"
HOST = "https://addigy.example.com"
TOKEN = "test-token-not-a-real-one-000000"
ORGANIZATION = "0f0f0f0f-1111-4222-8333-444444444444"
OTHER_ORGANIZATION = "0f0f0f0f-9999-4222-8333-444444444444"


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class FakeAddigy:
    def __init__(self) -> None:
        self.whoami = fixture("whoami")
        self.facts: list[dict] = fixture("facts")
        self.policies: list[dict] = fixture("policies")
        self.devices: list[dict] = [fixture("device")]
        self.apps: dict[str, list[dict]] = {self.devices[0]["agentid"]: fixture("apps")}
        self.token = TOKEN
        self.answers: list[tuple[str, int, bool]] = []  # (part of a path, status, answer it every time)
        self.requests: list[str] = []
        self.bodies: list[dict] = []
        self.between_pages: list = []  # called in turn after each page of Macs or apps is answered

    def add_mac(self, number: int, **facts) -> dict:
        """Another Mac like the first, with its own identity and app rows."""
        mac = copy.deepcopy(self.devices[0])
        mac["agentid"] = f"aaaaaaaa-{number:04d}-4000-8000-000000000001"
        own = {"udid": f"BBBBBBBB-{number:04d}-4000-8000-000000000001", "serial_number": f"TESTSERIAL{number}"}
        for name, value in (own | {"device_name": f"Test Mac {number}"} | facts).items():
            mac["facts"][name] = {"value": value, "type": "string", "error_msg": ""}
        self.devices.append(mac)
        first = self.apps[self.devices[0]["agentid"]]
        self.apps[mac["agentid"]] = [row | {"agent_id": mac["agentid"]} for row in copy.deepcopy(first)]
        return mac

    def set_fact(self, name: str, value, *, error: str = "", mac: int = 0) -> None:
        self.devices[mac]["facts"][name] = {"value": value, "type": "", "error_msg": error}

    def add_custom_fact(self, identifier: str, name: str, value, *, return_type: str = "string") -> None:
        self.facts.append(
            {
                "identifier": identifier,
                "name": name,
                "provider": "custom-fact",
                "return_type": return_type,
                "notes": "",
                "os_architectures": {"darwin_amd64": {"script": "echo a-secret-in-a-script"}},
            }
        )
        for number in range(len(self.devices)):
            self.set_fact(identifier, value, mac=number)

    def asked(self, part: str) -> int:
        return sum(part in request for request in self.requests)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append(f"{request.method} {path}")
        body = json.loads(request.content) if request.content else {}
        self.bodies.append(body)
        if request.url.query:
            return httpx.Response(400, json={"code": 400, "message": "no query parameter belongs on these reads"})
        for index, (part, status, always) in enumerate(self.answers):
            if part in path:
                if not always:
                    self.answers.pop(index)
                return httpx.Response(status, json={"code": status, "message": "a detail that must not be repeated"})
        if request.headers.get("x-api-key") != self.token:
            return httpx.Response(401, json={"code": 401, "message": "unauthorized"})
        organization = self.whoami["organization_id"]
        if path == "/api/v2/configuration/whoami":
            return httpx.Response(200, json=self.whoami)
        if path == f"/api/v2/o/{organization}/facts":
            return httpx.Response(200, json=self.facts)
        if path == "/api/v2/oa/policies/query":
            return httpx.Response(200, json=self.policies)
        if path == f"/api/v2/o/{organization}/devices/":
            wanted = set(body["desired_fact_identifiers"])
            rows = sorted(self.devices, key=lambda row: row["agentid"])
            for asked in body.get("query", {}).get("filters", []):
                assert (asked["audit_field"], asked["operation"]) == ("agentid", "=")
                rows = [row for row in rows if row["agentid"] == asked["value"]]
            start = (body["page"] - 1) * body["per_page"]
            page = [
                row | {"facts": {name: fact for name, fact in row["facts"].items() if name in wanted}}
                for row in rows[start : start + body["per_page"]]
            ]
            answer = self._page(page, len(rows))
            self._next_page()
            return httpx.Response(200, json=answer)
        if path == "/api/v2/oa/installed-apps/mdm/query":
            (agent,) = body["agent_ids"]
            rows = sorted(self.apps.get(agent, []), key=lambda row: row["identifier"])
            answer = self._page(rows[body["skip"] : body["skip"] + body["limit"]], len(rows))
            self._next_page()
            return httpx.Response(200, json=answer)
        # What Addigy does with the devices route when the slash is missing, which the connector must never follow.
        return httpx.Response(307, headers={"Location": f"{path}/"})

    def _next_page(self) -> None:
        if self.between_pages:
            self.between_pages.pop(0)()

    @staticmethod
    def _page(rows: list[dict], total: int) -> dict:
        """Addigy's own envelope, which names a total only when there is one: with nothing to list it is left out."""
        return {"items": rows, "metadata": {"per_page": 100} | ({"total": total, "result_count": len(rows)} if total else {})}
