"""The #1076 lab as a stand-in Jamf Pro tenant: two Macs, three `LI Lab` extension
attributes, two static and three smart groups, and three policies the connector never reads.

Spike harness (`docs/spikes/explain-ea-to-policy-scope.md`). Everything here is synthetic.
The lab is served through `tests.jamf_fake.FakeJamf`, so a replay goes through the same
sweep a tenant does and leaves the ledger, the device rows and both projections in the
shape a real pass leaves them.

Two things this tenant does that a real one does for itself, and that the live pass on an
NFR instance has to confirm rather than this file:

- `lists()` decides smart-group membership. It reads `is` as exact string equality,
  `less than` as an integer comparison, an empty answer as no match, and
  `member of` / `not member of` one group at a time. Those are this harness's assumptions
  about Jamf, written down so the live pass can check each one.
- `policies` is the lab's policy scope, kept only so a replay can assert that no request
  ever asks for it. No route in `handler` serves a policy.
"""

from __future__ import annotations

import copy
import json

import httpx

from tests.jamf_fake import FIXTURES, FakeJamf

RING, CHROME, SPACE = "LI Lab - OS Update Ring", "LI Lab - Chrome Version", "LI Lab - Data Free GiB"
TEST_MACS, EXCEPTIONS = "LI Lab - Test Macs", "LI Lab - Exceptions"
PILOT_MACS, CHROME_CHECK, SPACE_CHECK = "LI Lab - Pilot Macs", "LI Lab - Chrome Check", "LI Lab - Space Check"
NESTED_PILOT = "LI Lab - Nested Pilot"
MISSING = "Missing at standard path"

# Object ids as one instance might assign them. A second connection reuses them on purpose (R8).
RING_ID, CHROME_ID, SPACE_ID = "201", "202", "203"
TEST_MACS_ID, EXCEPTIONS_ID = "301", "302"
PILOT_MACS_ID, CHROME_CHECK_ID, SPACE_CHECK_ID, NESTED_PILOT_ID = "311", "312", "313", "314"
MAC_A, MAC_B = "101", "102"

# The request bodies from the issue, as `GET /api/v1/computer-extension-attributes` returns them.
DEFINITIONS = [
    {
        "id": RING_ID,
        "name": RING,
        "description": "Assignment to a test OS rollout wave. The assignment alone does not schedule an OS update.",
        "dataType": "STRING",
        "enabled": True,
        "inventoryDisplayType": "EXTENSION_ATTRIBUTES",
        "inputType": "POPUP",
        "popupMenuChoices": ["Pilot", "Broad", "Hold"],
    },
    {
        "id": CHROME_ID,
        "name": CHROME,
        "description": (
            "Chrome release version at the standard app path. Reports Missing at standard path or Unknown "
            "when the release version cannot be read."
        ),
        "dataType": "STRING",
        "enabled": True,
        "inventoryDisplayType": "EXTENSION_ATTRIBUTES",
        "inputType": "SCRIPT",
        "scriptContents": (
            "#!/bin/sh\n# Inventory only. A missing bundle at this path is distinct from an unreadable version.\n"
            "app='/Applications/Google Chrome.app'\nif [ ! -d \"$app\" ]; then\n    value='Missing at standard path'\nelse\n"
            '    version=$(/usr/bin/plutil -extract CFBundleShortVersionString raw -o - "$app/Contents/Info.plist" '
            "2>/dev/null)\n    case \"$version\" in\n        ''|*[!0-9.]*) value='Unknown' ;;\n        *) value=$version ;;\n"
            "    esac\nfi\nprintf '<result>%s</result>\\n' \"$value\"\n"
        ),
    },
    {
        "id": SPACE_ID,
        "name": SPACE,
        "description": "Whole GiB available on the Data volume at the last inventory. An empty result means no measurement.",
        "dataType": "INTEGER",
        "enabled": True,
        "inventoryDisplayType": "EXTENSION_ATTRIBUTES",
        "inputType": "SCRIPT",
        "scriptContents": (
            "#!/bin/sh\n# Report whole binary GiB available on the APFS Data volume at inventory time.\n"
            "# Leave the integer empty if the OS did not provide a usable measurement.\n"
            "blocks=$(LC_ALL=C /bin/df -Pk /System/Volumes/Data 2>/dev/null |\n"
            "    /usr/bin/awk 'NR == 2 && $4 ~ /^[0-9]+$/ { print $4 }')\ncase \"$blocks\" in\n"
            "    ''|*[!0-9]*) printf '<result></result>\\n' ;;\n"
            "    *) printf '<result>%d</result>\\n' \"$((blocks / 1048576))\" ;;\nesac\n"
        ),
    },
]


def criterion(name: str, operator: str, value: str, *, priority: int = 0, joined: str = "and") -> dict:
    return {
        "name": name,
        "priority": priority,
        "andOr": joined,
        "searchType": operator,
        "value": value,
        "openingParen": False,
        "closingParen": False,
    }


def lab_criteria(name: str, operator: str, value: str) -> list[dict]:
    """The issue's shape: member of Test Macs AND one extension attribute clause."""
    return [criterion("Computer Group", "member of", TEST_MACS), criterion(name, operator, value, priority=1)]


class LabJamf(FakeJamf):
    """The lab on one Jamf Pro instance. Edit `values`, `static_members` or a group's
    criteria between sweeps to arrange a case; `lists()` recomputes what Jamf would list."""

    def __init__(self, *, tag: str = "a") -> None:
        super().__init__()
        self.tag = tag
        self.report = 0
        self.departments, self.buildings = [], []
        self.extension_attribute_definitions = copy.deepcopy(DEFINITIONS)
        self.static_groups = [
            {"id": TEST_MACS_ID, "name": TEST_MACS, "siteId": "-1"},
            {"id": EXCEPTIONS_ID, "name": EXCEPTIONS, "siteId": "-1"},
        ]
        self.static_members: dict[str, set[str]] = {TEST_MACS_ID: {MAC_A, MAC_B}, EXCEPTIONS_ID: set()}
        # False stands for an API role without Read Static Computer Groups: the list answers 403
        # while the groups, and every Mac's membership of them, are still there.
        self.static_readable = True
        self.smart_groups = [
            {"id": PILOT_MACS_ID, "name": PILOT_MACS, "siteId": "-1", "criteria": lab_criteria(RING, "is", "Pilot")},
            {"id": CHROME_CHECK_ID, "name": CHROME_CHECK, "siteId": "-1", "criteria": lab_criteria(CHROME, "is", MISSING)},
            {"id": SPACE_CHECK_ID, "name": SPACE_CHECK, "siteId": "-1", "criteria": lab_criteria(SPACE, "less than", "20")},
        ]
        # What each Mac answers: None is "the definition is not in this Mac's inventory",
        # [] is "asked and answered nothing", the distinction ruling 10 on #960 keeps.
        self.values: dict[str, dict[str, list[str] | None]] = {
            MAC_A: {RING_ID: ["Pilot"], CHROME_ID: ["142.0.7444.60"], SPACE_ID: ["64"]},
            MAC_B: {RING_ID: ["Broad"], CHROME_ID: [MISSING], SPACE_ID: ["12"]},
        }
        # Lab state the connector has no read for in 1.5.1. Kept so a replay can prove that.
        self.policies = [
            {"name": "LI Lab - Pilot Notice", "targets": [PILOT_MACS_ID], "exclusions": [EXCEPTIONS_ID]},
            {"name": "LI Lab - Browser Review", "targets": [CHROME_CHECK_ID], "exclusions": [EXCEPTIONS_ID]},
            {"name": "LI Lab - Space Review", "targets": [SPACE_CHECK_ID], "exclusions": [EXCEPTIONS_ID]},
        ]
        template = json.loads((FIXTURES / "computer_inventory_detail.json").read_text())
        self.macs = {mac: self._mac(template, mac) for mac in (MAC_A, MAC_B)}

    def _mac(self, template: dict, mac: str) -> dict:
        """One synthetic Mac. Section-level extension attributes are dropped so the lab's
        three definitions are the only ones this fleet reports."""
        record = copy.deepcopy(template)
        letter = "a" if mac == MAC_A else "b"
        record["id"] = mac
        record["udid"] = f"00000000-0000-4000-8000-{self.tag.encode().hex():0>4}0000{mac:0>4}".upper()
        record["general"]["name"] = f"li-lab-mac-{letter}"
        record["general"]["managementId"] = f"00000000-0000-4000-8000-{self.tag.encode().hex():0>4}1111{mac:0>4}"
        record["hardware"]["serialNumber"] = f"LILAB{self.tag.upper()}{letter.upper()}0001"
        for section in record.values():
            if isinstance(section, dict):
                section.pop("extensionAttributes", None)
        return record

    # --- the tenant's own evaluation ------------------------------------------------

    def group(self, group_id: str) -> dict:
        return next(g for g in [*self.smart_groups, *self.static_groups] if g["id"] == group_id)

    def lists(self, group_id: str, mac: str, _seen: frozenset[str] = frozenset()) -> bool:
        """Whether this tenant reports `mac` in the group. See the module docstring."""
        if group_id in self.static_members:
            return mac in self.static_members[group_id]
        if group_id in _seen:
            return False
        # First definition wins a shared name: the criteria were written against the original.
        definitions: dict[str, dict] = {}
        for definition in self.extension_attribute_definitions:
            definitions.setdefault(definition["name"], definition)
        groups = {g["name"]: g["id"] for g in [*self.smart_groups, *self.static_groups]}
        result = None
        for clause in sorted(self.group(group_id).get("criteria", []), key=lambda c: c["priority"]):
            name, operator, wanted = clause["name"], clause["searchType"], clause["value"]
            if name == "Computer Group":
                member = wanted in groups and self.lists(groups[wanted], mac, _seen | {group_id})
                matched = member if operator == "member of" else not member
            else:
                answers = self.values[mac].get(definitions[name]["id"]) or []
                answer = answers[0] if answers else ""
                if operator == "is":
                    matched = answer == wanted
                elif operator == "less than":
                    matched = answer.isdecimal() and int(answer) < int(wanted)
                else:
                    raise ValueError(f"the lab tenant does not evaluate {operator!r}")
            result = matched if result is None else (result or matched) if clause["andOr"] == "or" else (result and matched)
        return bool(result)

    def memberships(self, mac: str) -> list[dict]:
        rows = []
        for group in [*self.static_groups, *self.smart_groups]:
            if self.lists(group["id"], mac):
                smart = group["id"] not in self.static_members
                rows.append({"groupId": group["id"], "groupName": group["name"], "groupDescription": "", "smartGroup": smart})
        return rows

    # --- what the connector reads ---------------------------------------------------

    def submit_inventory(self) -> None:
        """Every lab Mac submits inventory: a later reportDate, so the next sweep is new evidence."""
        self.report += 1

    @property
    def computers(self) -> list[dict]:
        definitions = {d["id"]: d for d in self.extension_attribute_definitions}
        fleet = []
        for mac, record in self.macs.items():
            record = copy.deepcopy(record)
            record["general"]["reportDate"] = f"2026-12-01T{9 + self.report // 60:02d}:{self.report % 60:02d}:00.000Z"
            record["extensionAttributes"] = [
                {
                    "definitionId": definition_id,
                    "name": definitions[definition_id]["name"],
                    "description": definitions[definition_id]["description"],
                    "enabled": True,
                    "multiValue": False,
                    "values": values,
                    "dataType": definitions[definition_id]["dataType"],
                    "options": definitions[definition_id].get("popupMenuChoices", []),
                    "inputType": definitions[definition_id]["inputType"],
                }
                for definition_id, values in self.values[mac].items()
                if values is not None and definition_id in definitions
            ]
            record["groupMemberships"] = self.memberships(mac)
            fleet.append(record)
        return fleet

    def handler(self, request: httpx.Request) -> httpx.Response:
        if "polic" in request.url.path.casefold():
            # Fail loudly: the finding rests on 1.5.1 never asking for policy scope.
            raise AssertionError(f"the connector asked for policy data: {request.url.path}")
        denied = request.url.path == "/api/v3/computer-groups/static-groups" and not self.static_readable
        if denied and request.headers.get("Authorization") == "Bearer tok":
            self.requests.append(f"{request.method} {request.url.path}")
            return httpx.Response(403, json={"httpStatus": 403, "errors": []})
        return super().handler(request)
