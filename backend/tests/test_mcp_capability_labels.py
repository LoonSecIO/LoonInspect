"""Settings > AI > AI connections' capability labels, held to the tools' permissions (#1161). Pure; reads a file.

The page names what each capability allows in words written by hand
(`frontend/src/features/mcp/copy.ts`, English and German), and a tool asks for its capabilities in
`app.mcp.tools`. Nothing else joins the two: a tool that moved to another capability would leave
both labels as they were, and a person would grant something other than what they read. No test can
judge the words, so `HELD` keeps each label beside the tools it stands for, and a change to either
fails here until somebody has read them together.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.core.permissions import Permission
from app.mcp.policy import ALLOWED_SCOPES
from app.mcp.tools import TOOLS

COPY_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "features" / "mcp" / "copy.ts"
# Every connection receives this one. The page says so in a sentence of its own and offers no box for it.
CONNECT = Permission.MCP_CONNECT.value

# capability: (English label, German label, every tool that asks for it, alone or with others)
HELD: dict[str, tuple[str, str, set[str]]] = {
    "device:read": (
        "Read devices and inventory changes (also attributes and groups)",
        "Geräte und Inventaränderungen lesen (auch Attribute und Gruppen)",
        {
            "list_devices",
            "list_vulnerable_devices",
            "get_device",
            "get_device_history",
            "get_device_history_point",
            "list_attributes",
            "get_attribute_breakdown",
            "get_attribute_history",
            "list_groups",
            "get_group",
            "list_application_devices",
            "list_patch_plans",
            "get_patch_plan",
            "list_changes",
            "list_alerts",
            "get_evidence_report",
            "refresh_device",
        },
    ),
    "app:read": (
        "Read applications and patch catalog (also patch policy comparisons)",
        "Anwendungen und Patch-Katalog lesen (auch Patch-Richtlinienvergleiche)",
        {
            "get_device",
            "get_device_history_point",
            "list_applications",
            "get_application",
            "list_application_devices",
            "search_catalog",
            "list_patch_plans",
            "get_patch_plan",
            "list_patch_delay_apps",
            "get_patch_delay_comparison",
            "get_vulnerability",
            "list_alerts",
        },
    ),
    "vuln:read": (
        "Read vulnerability findings (also needed to read saved patch plans)",
        "Schwachstellenbefunde lesen (auch zum Lesen gespeicherter Patch-Pläne nötig)",
        {
            "list_vulnerable_devices",
            "get_device",
            "get_device_history_point",
            "list_applications",
            "get_application",
            "search_catalog",
            "get_patch_plan",
            "get_vulnerability_status",
            "get_vulnerability",
        },
    ),
    "connection:read": (
        "Read connection and run status",
        "Verbindungs- und Laufstatus lesen",
        {"list_connections", "list_runs", "get_run", "get_run_log"},
    ),
    "system:read": ("Read system health", "Systemzustand lesen", {"get_instance_status"}),
    "destination:read": ("Read delivery status", "Zustellstatus lesen", {"get_delivery_status"}),
    "audit:read": (
        "Read audit and compliance reports",
        "Audit- und Compliance-Berichte lesen",
        {"get_posture_registry", "get_posture", "get_evidence_report"},
    ),
    "device:sync": (
        "Start device inventory refreshes",
        "Geräteinventar aktualisieren",
        {"refresh_device", "start_inventory_sync"},
    ),
    "patch:catalog-sync": ("Start patch catalog refreshes", "Patch-Katalog aktualisieren", {"refresh_patch_catalog"}),
}


def _labels(constant: str) -> dict[str, str]:
    """`{capability: its label}` from the `scopeLabels` block of one language's dictionary."""
    match = re.search(rf"^export const {constant}\b.*?^  scopeLabels: \{{\n(.*?)^  \}}", COPY_TS.read_text(), re.M | re.S)
    assert match, f"frontend/src/features/mcp/copy.ts no longer declares scopeLabels in {constant}"
    return dict(re.findall(r'"([a-z-]+:[a-z-]+)": "([^"\\]+)"', match.group(1)))


@pytest.mark.parametrize("constant", ["mcpEnglish", "mcpGerman"])
def test_every_capability_a_connection_can_be_granted_has_a_label(constant: str) -> None:
    assert set(_labels(constant)) == ALLOWED_SCOPES - {CONNECT}, "a box with no label, or a label no box shows"


def test_every_capability_a_tool_asks_for_is_one_a_person_can_grant() -> None:
    assert {permission.value for tool in TOOLS.values() for permission in tool.permissions} <= ALLOWED_SCOPES - {CONNECT}


@pytest.mark.parametrize("capability", sorted(ALLOWED_SCOPES - {CONNECT}))
def test_a_capabilitys_labels_are_read_again_when_its_tools_or_its_words_change(capability: str) -> None:
    assert capability in HELD, f"{capability} is new: write its labels in copy.ts, then add them here with its tools"
    english, german, tools = HELD[capability]
    asking = {name for name, tool in TOOLS.items() if capability in {permission.value for permission in tool.permissions}}
    assert asking == tools, (
        f"the tools that ask for {capability} changed: read its labels in copy.ts again, English and German, then set HELD"
    )
    assert (_labels("mcpEnglish")[capability], _labels("mcpGerman")[capability]) == (english, german), (
        f"a label for {capability} changed: check it against the tools listed here, then set HELD"
    )
