"""Every name the shared ingest modules may still take from app.mdm.jamf (#1227). app.mdm.service orders a sweep, accounts
for its failures and writes the ledger; what a read asks Jamf, and what the answer means, are app.mdm.jamf's. A later piece
of #1227 shortens a list. A name that has to be added is Jamf's own detail coming back: move the code instead."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).parents[1] / "app"
SUBJECTS = "SUBJECT_COMPUTER SUBJECT_COMPUTER_GROUP SUBJECT_EXTENSION_ATTRIBUTE_DEFINITION"
ALLOWED = {
    "mdm/service.py": {
        "census": "_log_definition_census _observe_extension_attribute_definitions _observe_groups",
        "client": "DEFAULT_SWEEP_PAGE_SIZE JamfClient normalize_computer",
        "contract": "Observation V0_SECTIONS canonicalize_computer with_extension_attribute_carriers",
        "errors": "refused_value_error",
        "inventory": "ReturnedComputers _log_org_units _refresh_org_units capture_aperture inventory_question log_unanswered",
    },
    "mdm/census.py": {"contract": SUBJECTS},
    "mdm/device_refresh.py": {},  # one computer goes through app.mdm.factory (#1245), as the webhook route does
    "api/webhooks.py": {},
}


@pytest.mark.parametrize("path", ALLOWED)
def test_a_shared_module_takes_only_these_names_from_jamf(path: str) -> None:
    taken: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse((APP / path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):  # import app.mdm.jamf.client, under any name, takes the whole module
            taken.update({name.name: {"*"} for name in node.names if f"{name.name}.".startswith("app.mdm.jamf.")})
        elif isinstance(node, ast.ImportFrom) and f"{node.module}.".startswith("app.mdm.jamf."):
            taken.setdefault(node.module.removeprefix("app.mdm.jamf."), set()).update(name.name for name in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module == "app.mdm" and "jamf" in {name.name for name in node.names}:
            taken["app.mdm.jamf"] = {"*"}
    assert taken == {module: set(names.split()) for module, names in ALLOWED[path].items()}


def test_a_sweep_hands_a_jamf_record_on_whole() -> None:
    """Which key holds an ID, a serial number or a missing list is Jamf's to know, so the sweep only passes the record."""
    tree = ast.parse((APP / "mdm/service.py").read_text(encoding="utf-8"))
    (sweep,) = [node for node in tree.body if getattr(node, "name", None) == "_stream_jamf_fleet"]
    (loop,) = [node for node in ast.walk(sweep) if isinstance(node, ast.AsyncFor)]
    passed = [arg for call in ast.walk(loop) if isinstance(call, ast.Call) for arg in call.args if isinstance(arg, ast.Name)]
    used = [node for node in ast.walk(loop) if isinstance(node, ast.Name) and node.id == loop.target.id and node != loop.target]
    assert used and all(node in passed for node in used)
