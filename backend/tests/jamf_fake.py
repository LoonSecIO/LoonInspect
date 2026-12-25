"""A stand-in Jamf Pro tenant for end-to-end tests: enough of the API surface the
connector touches, answered from the two fixture records, behind httpx.MockTransport.

Two computers, one smart group, two departments, one building, a version, and no
permission to read inventory-collection settings. Records every request path so a test
can assert what was fetched — and, for the device sweep, which `filter=`, `section=`,
and `page-size=` reached Jamf. Pagination is real (slices by page/page-size, totalCount
at request time), so the concurrent pager's waves and its totalCount-floor tail are
exercised against the same arithmetic a tenant performs:

- `seed(n)` grows the fleet with clones so page_size=1 tests have pages to fan out.
- `appear_after_first_page` holds devices that enroll right after page 0 is served —
  the case where totalCount is a floor, not gospel.
- `delete_after_first_page` holds the ids of computers deleted right after page 0 is
  served: every later row moves up, so the first row of page 1 lands on no page.
- `transient` scripts one-shot answers (a 429 with Retry-After, a 502) in front of any
  request whose full URL contains the match string — a path, or one page's "&page=5" —
  consumed in order.
- `async_handler` is the same tenant with the event loop allowed between requests, so
  waves actually overlap and `max_in_flight` can prove how wide the client ran.
"""

from __future__ import annotations

import asyncio
import json
import uuid as uuidlib
from pathlib import Path

import httpx

FIXTURES = Path(__file__).parent / "fixtures" / "jamf"
HOST = "https://e2e.jamfcloud.com"


class FakeJamf:
    """Just enough of a tenant: two computers, one smart group, two departments, one
    building, a version, no permission to read inventory-collection settings."""

    def __init__(self) -> None:
        self.synthetic = json.loads((FIXTURES / "computer_inventory_detail.json").read_text())
        self.real = json.loads((FIXTURES / "computer_inventory_detail_real.json").read_text())
        # Unique ids per run so re-running locally never collides with a previous pass.
        suffix = str(uuidlib.uuid4().int % 10**12)
        self.synthetic["id"] = f"42{suffix}"
        self.real["id"] = f"3{suffix}"
        self._extra: list[dict] = []
        self.appear_after_first_page: list[dict] = []
        self.deleted: set[str] = set()
        self.delete_after_first_page: set[str] = set()
        self.transient: list[tuple[str, int, dict[str, str]]] = []
        self.requests: list[str] = []
        self.filters: list[str | None] = []  # the RSQL `filter=` each inventory page asked for
        self.sections: list[str | None] = []  # the `section=` each inventory page asked for
        self.page_sizes: list[int] = []  # the `page-size=` each inventory page asked for
        # A tenant fills only the sections an inventory page asked for and answers null for
        # the rest — `general` included, which is where `reportDate` lives, so a page from a
        # sweep that did not ask for it carries no device time. Off by default: the
        # suite grew up on pages that answer every section, and a test about what a narrow
        # page lacks turns it on.
        self.pages_carry_only_requested_sections = False
        self.in_flight = 0
        self.max_in_flight = 0
        # Departments and buildings, keyed to the ids the synthetic record carries
        # (departmentId 7, buildingId 2). None stands for an API client without the
        # "Read Departments" / "Read Buildings" privilege — the catalog answers 403.
        self.departments: list[dict] | None = [
            {"id": "7", "name": "Engineering"},
            {"id": "9", "name": "Sales"},
        ]
        self.buildings: list[dict] | None = [{"id": "2", "name": "Bletchley Park"}]
        # The one smart group's criteria, editable so a test can move them between two
        # sweeps (#136): a criteria edit is the cause `_membership_cause` exists to name.
        self.smart_group_criteria: list[dict] = [
            {"name": "Managed", "priority": 0, "andOr": "and", "searchType": "is", "value": "Managed"}
        ]
        # The smart groups the tenant holds (#181), editable so a test can delete one
        # between two passes; group "1" reads its criteria from `smart_group_criteria`
        # above so #136's edit-between-sweeps test keeps its handle.
        self.static_groups: list[dict] | None = []
        self.smart_groups: list[dict] = [{"id": "1", "name": "All Managed Clients", "siteId": "-1"}]
        # The extension-attribute definitions (#178), the three the fixture records
        # report values for, editable so a test can move one between two passes. None
        # stands for an API client without "Read Computer Extension Attributes" — the
        # endpoint answers 403, and the census is skipped rather than read as empty.
        self.extension_attribute_definitions: list[dict] | None = [
            {
                "id": "5",
                "name": "Battery Cycle Count",
                "description": "",
                "dataType": "INTEGER",
                "enabled": True,
                "inventoryDisplayType": "GENERAL",
                "inputType": {"type": "SCRIPT", "script": "#!/bin/sh"},
            },
            {
                "id": "12",
                "name": "Crowdstrike Sensor Version",
                "description": "Falcon sensor version from falconctl",
                "dataType": "STRING",
                "enabled": True,
                "inventoryDisplayType": "GENERAL",
                "inputType": {"type": "SCRIPT", "script": "#!/bin/sh"},
            },
            {
                "id": "27",
                "name": "Departments Served",
                "description": "LDAP multi-value",
                "dataType": "STRING",
                "enabled": True,
                "inventoryDisplayType": "USER_AND_LOCATION",
                "inputType": {"type": "LDAP"},
            },
        ]

    @property
    def computers(self) -> list[dict]:
        return [computer for computer in (self.real, self.synthetic, *self._extra) if computer["id"] not in self.deleted]

    def seed(self, count: int) -> None:
        """Grow the fleet with clones of the synthetic record — distinct ids, serials,
        and UDIDs, so each clone is its own device to the ledger."""
        for index in range(count):
            clone = json.loads(json.dumps(self.synthetic))
            clone["id"] = f"9{index:04d}{uuidlib.uuid4().int % 10**8:08d}"
            clone["udid"] = str(uuidlib.uuid4()).upper()
            clone.setdefault("hardware", {})["serialNumber"] = f"CLONE{uuidlib.uuid4().hex[:8].upper()}"
            self._extra.append(clone)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append(f"{request.method} {path}")
        for index, (match, status, headers) in enumerate(self.transient):
            if match in str(request.url):
                self.transient.pop(index)
                return httpx.Response(status, headers=headers, json={"httpStatus": status})
        if path == "/api/oauth/token":
            # 179, not the 1799 this fake used to claim: a real tenant (Jamf Pro
            # 11.31.1) answers in seconds, and the client's proactive refresh is only
            # honest here if the fake's lifetime is the one it was measured against.
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 179, "token_type": "Bearer"})
        if request.headers.get("Authorization") != "Bearer tok":
            return httpx.Response(401, json={"httpStatus": 401})
        if path == "/api/v1/jamf-pro-version":
            return httpx.Response(200, json={"version": "11.31.1-t1787060595569"})
        if path == "/api/v2/computer-inventory-collection-settings":
            return httpx.Response(403, json={"httpStatus": 403, "errors": []})
        if path == "/api/v4/computers-inventory":
            page = int(request.url.params.get("page", "0"))
            size = int(request.url.params.get("page-size", "100"))
            self.filters.append(request.url.params.get("filter"))
            self.sections.append(request.url.params.get("section"))
            self.page_sizes.append(size)
            fleet = self.computers
            results = fleet[page * size : (page + 1) * size]
            if self.pages_carry_only_requested_sections:
                results = [_as_paged(computer, request.url.params.get("section")) for computer in results]
            if page == 0 and self.appear_after_first_page:
                # The totalCount-floor case: the fleet grows right after page 0 is
                # served, as a device enrolling mid-sweep does. The totalCount already
                # sent named the old fleet; only the serial tail can find the new one.
                self._extra.extend(self.appear_after_first_page)
                self.appear_after_first_page = []
            if page == 0 and self.delete_after_first_page:
                self.deleted |= self.delete_after_first_page
                self.delete_after_first_page = set()
            return httpx.Response(200, json={"totalCount": len(fleet), "results": results})
        if path.startswith("/api/v4/computers-inventory-detail/"):
            wanted = path.rsplit("/", 1)[1]
            for computer in self.computers:
                if computer["id"] == wanted:
                    return httpx.Response(200, json=computer)
            return httpx.Response(404, json={"httpStatus": 404})
        if path in ("/api/v1/departments", "/api/v1/buildings"):
            # The two catalogs a computer record names by id and never by name. Paged
            # like the rest so the pager is exercised, and refusable so a test can take
            # the privilege away.
            catalog = self.departments if path.endswith("departments") else self.buildings
            if catalog is None:
                return httpx.Response(403, json={"httpStatus": 403, "errors": []})
            page = int(request.url.params.get("page", "0"))
            size = int(request.url.params.get("page-size", "100"))
            return httpx.Response(200, json={"totalCount": len(catalog), "results": catalog[page * size : (page + 1) * size]})
        if path in ("/api/v1/computer-extension-attributes", "/api/v3/computer-groups/static-groups"):
            definitions = self.static_groups if path.endswith("static-groups") else self.extension_attribute_definitions
            if definitions is None:
                return httpx.Response(403, json={"httpStatus": 403, "errors": []})
            page = int(request.url.params.get("page", "0"))
            size = int(request.url.params.get("page-size", "100"))
            payload = {"totalCount": len(definitions), "results": definitions[page * size : (page + 1) * size]}
            # Escaped JSON also represents isolated UTF-16 surrogates received from Jamf.
            return httpx.Response(
                200, content=json.dumps(payload, ensure_ascii=True), headers={"Content-Type": "application/json"}
            )
        if path == "/api/v3/computer-groups/smart-groups":
            page = int(request.url.params.get("page", "0"))
            size = int(request.url.params.get("page-size", "100"))
            listed = [{"id": group["id"], "name": group["name"]} for group in self.smart_groups]
            return httpx.Response(200, json={"totalCount": len(listed), "results": listed[page * size : (page + 1) * size]})
        if path.startswith("/api/v3/computer-groups/smart-groups/"):
            wanted = path.rsplit("/", 1)[1]
            for group in self.smart_groups:
                if group["id"] == wanted:
                    criteria = self.smart_group_criteria if wanted == "1" else group.get("criteria", [])
                    return httpx.Response(
                        200, json={"name": group["name"], "siteId": group.get("siteId", "-1"), "criteria": criteria}
                    )
            return httpx.Response(404, json={"httpStatus": 404})
        return httpx.Response(404, json={"httpStatus": 404, "path": path})

    async def async_handler(self, request: httpx.Request) -> httpx.Response:
        """The sync handler behind one real await, so concurrent requests interleave
        on the event loop and `max_in_flight` records how wide the client actually ran."""
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0)
            return self.handler(request)
        finally:
            self.in_flight -= 1


def _as_paged(computer: dict, section_param: str | None) -> dict:
    """One record as an inventory page answers `section=`: `id`, `udid` and the sections
    asked for, and null for every other section of the record."""
    from app.mdm.jamf.contract import SECTIONS

    response_keys = {spec.jamf_section: spec.response_key for spec in SECTIONS.values()}
    asked = {response_keys[name] for name in (section_param or "").split(",") if name in response_keys}
    return {key: value if key in asked or key in ("id", "udid") else None for key, value in computer.items()}
