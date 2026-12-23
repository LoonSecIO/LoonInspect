"""The agent's run records without a database (#1169): the words a row can hold, the time after
which a running row was left behind, the flag, and that one module reads the table."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from app.agent import bridge, run, runs
from app.core import run_grant
from app.core.feature_flags import AGENT_FLAG, FEATURE_FLAG_REGISTRY
from app.models.schema import AgentRun

_APP = Path(__file__).resolve().parents[2] / "app"


def test_every_word_a_row_can_hold_has_a_label_and_fits_the_column() -> None:
    added = {runs.STOPPED, runs.INTERRUPTED}
    assert added.isdisjoint(run.OUTCOMES) and run.INTERNAL_ERROR not in run.OUTCOMES
    assert set(runs.LABELS) == set(run.OUTCOMES) | {run.INTERNAL_ERROR} | added
    assert all(label.strip() for label in runs.LABELS.values())
    width = AgentRun.__table__.c.outcome.type.length
    assert max(map(len, runs.LABELS)) <= width, f"an outcome word is longer than the column's {width} characters"


def test_a_row_is_called_left_behind_only_after_a_run_could_not_still_be_going(monkeypatch) -> None:
    """A run stops at its clock, and a tool call it began before that may still take its own time.
    The wait is its grant's lifetime, read when asked, so it moves with the run's clock."""
    assert runs.longest_run_seconds() == run_grant.lifetime_seconds() > run.RUN_SECONDS + bridge.TOOL_TIMEOUT_SECONDS
    monkeypatch.setattr(run, "RUN_SECONDS", run.RUN_SECONDS + 60)
    assert runs.longest_run_seconds() == run_grant.lifetime_seconds() > run.RUN_SECONDS + bridge.TOOL_TIMEOUT_SECONDS


def test_the_flag_is_a_registry_key_with_a_name_and_a_sentence() -> None:
    entry = FEATURE_FLAG_REGISTRY[AGENT_FLAG]
    assert AGENT_FLAG == "agent" and entry["label"] == "Ask" and entry["description"].strip()


def test_one_module_reads_the_table_and_its_one_read_takes_the_account() -> None:
    """Row-level security knows the organization and not the person, so the person is held here.
    The one other read is the budget's sum, which hands out a number over standing orders' rows."""
    names = re.compile(r"\bAgentRun\b|[\"' ]agent_runs[\"' ]")
    naming = {p.relative_to(_APP).as_posix() for p in _APP.rglob("*.py") if names.search(p.read_text())}
    assert naming == {"models/schema.py", "agent/runs.py"}, f"the run table is named outside its model and its store: {naming}"

    tree = ast.parse((_APP / "agent" / "runs.py").read_text())
    selects = [
        (function.name, ast.unparse(call))
        for function in ast.walk(tree)
        if isinstance(function, ast.AsyncFunctionDef | ast.FunctionDef)
        for call in ast.walk(function)
        if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "where" and "select(" in ast.unparse(call)
    ]
    assert [name for name, _ in selects] == ["read", "order_tokens"], f"another read of the run table: {selects}"
    assert "AgentRun.account_id == account_id" in selects[0][1]
    # The sum reads order rows only, and selects one aggregate: no column of a row leaves it.
    summed = selects[1][1]
    assert summed.startswith("select(func.coalesce(func.sum(") and "AgentRun.order_id.is_not(None)" in summed, summed
