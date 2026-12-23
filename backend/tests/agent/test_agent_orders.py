"""Standing orders without a database (#1169): the ruled limits and times, the words a row can hold,
the refusals, what a run may read with, what a kept fact says of its call, what the administrator's
list can carry, and which modules name the table."""

from __future__ import annotations

import ast
import copy
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app.agent import orders, runs
from app.core.permissions import Permission
from app.core.run_grant import RUN_PERMISSIONS
from app.models.schema import AgentOrder, AgentRun, UserSession

_APP = Path(__file__).resolve().parents[2] / "app"


def test_the_limits_and_the_times_are_the_ruled_ones() -> None:
    """Three for a person, ten for an organization, every 24 hours, for 30 days, kept inside 15 minutes."""
    assert (orders.PER_PERSON, orders.PER_ORGANIZATION) == (3, 10)
    assert orders.PER_PERSON < orders.PER_ORGANIZATION
    assert (timedelta(hours=24), timedelta(days=30), timedelta(minutes=15)) == (orders.INTERVAL, orders.LIFE, orders.KEPT_WITHIN)
    # A run's row outlives the minutes in which it can be kept, so a keep never finds its run purged.
    assert timedelta(days=runs.RETENTION_DAYS) > orders.KEPT_WITHIN


def test_every_word_a_row_can_hold_fits_its_column_and_has_a_sentence() -> None:
    columns = AgentOrder.__table__.c
    assert orders.STATES == ("active", "paused", "stopped")
    assert max(map(len, orders.STATES)) <= columns.state.type.length
    assert max(map(len, orders.REASONS)) <= columns.state_reason.type.length
    for word, (state, sentence) in orders.REASONS.items():
        assert state in (orders.PAUSED, orders.STOPPED), f"{word} goes with no state an order waits in"
        assert sentence.strip()
    # The last outcome is a run's own word, in a column as wide as the run's.
    assert columns.last_outcome.type.length == AgentRun.__table__.c.outcome.type.length
    assert orders.ANSWERED in runs.LABELS
    assert columns.question.type.length == AgentRun.__table__.c.question.type.length
    # How a session signed in is a session's own word, in a column as wide as the session's, and never guessed.
    assert columns.auth_method.type.length == UserSession.__table__.c.auth_method.type.length
    assert columns.auth_method.default is None and columns.auth_method.server_default is None


def test_a_disable_ends_an_order_under_a_word_of_its_own_and_no_pause_names_a_disable() -> None:
    """Ruled 2026-12-22: a disabled account's orders end. The word stops the order and says why; a
    password change still pauses one, and neither sentence about the generation names a disable."""
    from app.core.auth import _ORDER_REFUSALS

    state, sentence = orders.REASONS[orders.ACCOUNT_DISABLED]
    assert (orders.ACCOUNT_DISABLED, state) == ("account_disabled", orders.STOPPED)
    assert "disabled" in sentence and "does not bring it back" in sentence
    assert orders.ACCOUNT_DISABLED not in orders.WAITING
    for said in (orders.WAITING["generation"], _ORDER_REFUSALS["generation"]):
        assert "password" in said and "disable" not in said, said
    # The refusal of a renewal names both ways an order is stopped.
    assert "administrator" in orders.REFUSALS["stopped"] and "disabled" in orders.REFUSALS["stopped"]


def test_a_refusal_holds_its_word_and_its_sentence() -> None:
    assert all(sentence.strip().endswith(".") for sentence in orders.REFUSALS.values())
    refused = orders.OrderRefused("person_limit")
    assert (refused.reason, refused.detail, str(refused)) == ("person_limit", orders.REFUSALS["person_limit"], refused.detail)
    assert str(orders.PER_PERSON) in refused.detail
    assert str(orders.PER_ORGANIZATION) in orders.REFUSALS["organization_limit"]
    assert "15 minutes" in orders.REFUSALS["too_old"]
    with pytest.raises(KeyError):
        orders.OrderRefused("no_such_word")


def test_an_order_reads_with_the_run_s_permissions_and_nothing_wider() -> None:
    """The cut at a keep and at a renewal: only what the grant lets any run read with, and never empty."""
    reads = {permission.value for permission in RUN_PERMISSIONS}
    assert orders._reads([*reads, Permission.FEATURE_FLAG_WRITE.value, "no:such"]) == sorted(reads)
    assert orders._reads(["device:read", "device:read"]) == ["device:read"]
    for nothing in ([], [Permission.FEATURE_FLAG_WRITE.value]):
        with pytest.raises(orders.OrderRefused) as refused:
            orders._reads(nothing)
        assert refused.value.reason == "no_read_permissions"


def test_the_administrator_s_list_has_no_field_for_an_answer() -> None:
    """Ruled: an administrator sees who kept an order, its question, its state and its last outcome,
    and never a finding or an answer. `every` reads the columns this names and no others."""
    listed = set(orders.Listed.__dataclass_fields__)
    assert listed == {
        "id", "author_label", "question", "state", "state_reason", "created_at", "expires_at", "last_outcome", "last_run_at",
    }  # fmt: skip
    assert listed <= set(AgentOrder.__table__.c.keys())
    assert listed.isdisjoint({"last_answer", "permissions", "credential_generation", "account_id", "home_tenant_id"})


def test_a_kept_fact_is_given_its_own_call_s_text_from_the_trail() -> None:
    """A run returns its facts with no arguments and keeps what each call ran with on its trail, as
    text. An order's answer is those facts, each with that text for its own call and nothing read
    out of it."""
    trail = [
        {"call": 1, "tool": "get_device", "arguments": '{"id":"syn-eng-07"}', "ran": '{"id":"syn-eng-07","page_size":50}'},
        {"call": None, "tool": "read_everything", "arguments": "{}", "ran": None},  # refused, so it has no number
        {"call": 2, "tool": "list_devices", "arguments": '{"os_version":"26.0"}', "ran": '{"os_version":"26.0","page_size":25}'},
    ]
    facts = [
        {"call": 2, "tool": "list_devices", "record": "list_devices (call 2)", "field": "total", "value": 4, "arguments": {}},
        {"call": 1, "tool": "get_device", "record": "syn-eng-07", "field": "serialNumber", "value": "SYNENG007", "arguments": {}},
        {"call": 7, "tool": "get_device", "record": "syn-eng-08", "field": "serialNumber", "value": "SYNENG008", "arguments": {}},
    ]
    given = copy.deepcopy(facts)

    kept = orders.kept_facts({"facts": facts}, trail)

    # What the tool ran with, after the bridge's page bound, and not what the model wrote; none for a call not listed.
    assert [fact["ran"] for fact in kept] == ['{"os_version":"26.0","page_size":25}', '{"id":"syn-eng-07","page_size":50}', None]
    assert [{name: value for name, value in fact.items() if name != "ran"} for fact in kept] == given  # nothing else is touched
    assert facts == given  # and the run's own facts are left as they were
    assert (
        orders.kept_facts(None, trail)
        == orders.kept_facts({"refusal": {}}, trail)
        == orders.kept_facts({"facts": []}, None)
        == []
    )


def test_one_function_makes_an_order_s_answer_at_the_keep_and_at_each_recorded_run() -> None:
    """The two answers that are compared have to be made the same way, so neither side reads a
    run's facts itself: both take them from `kept_facts`, which alone names an answer's `facts`."""
    for module, function in (("orders.py", "keep"), ("findings.py", "_record")):
        tree = ast.parse((_APP / "agent" / module).read_text())
        [made] = [node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef) and node.name == function]
        calls = {getattr(node.func, "id", None) for node in ast.walk(made) if isinstance(node, ast.Call)}
        words = {node.value for node in ast.walk(made) if isinstance(node, ast.Constant)}
        assert "kept_facts" in calls and "facts" not in words, f"{module}: {function} reads a run's facts itself"


def test_the_order_table_is_named_only_in_the_modules_listed_here() -> None:
    """Row-level security knows the organization and not the person. The person is held by these
    modules' queries, so another module that reads the table has to be put on this list first."""
    names = re.compile(r"\bAgentOrder\b|[\"' ]agent_orders[\"' ]")
    naming = {p.relative_to(_APP).as_posix() for p in _APP.rglob("*.py") if names.search(p.read_text())}
    assert naming == {"models/schema.py", "agent/orders.py", "agent/findings.py", "core/auth.py"}, (
        f"the order table is named in: {naming}"
    )
