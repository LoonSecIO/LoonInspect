"""The standing orders' worker without a database (#1169): its clocks and budget, the pod's one
place, what each refused grant does, the order the organizations are taken in, and who may record
an order's run. The worker against Postgres is tests/agent/test_agent_worker_db.py."""

from __future__ import annotations

import ast
import inspect
import logging
import uuid
from pathlib import Path

import pytest

from app import main
from app.agent import orders, run, runs, worker
from app.api import agent as asking
from app.core import auth, run_grant
from app.models.schema import AgentOrder, AgentRun

_APP = Path(__file__).resolve().parents[2] / "app"


@pytest.fixture(autouse=True)
def _fresh():
    worker.reset_for_tests()
    held = dict(runs._held)
    yield
    runs._held.clear()
    runs._held.update(held)
    worker.reset_for_tests()


# --- The clocks and the budget --------------------------------------------------------------------


def test_a_claim_outlasts_the_run_its_ending_and_the_worker_s_writes() -> None:
    """Long enough that a live run's order is never claimed twice, and short enough that a killed
    process's order runs again within minutes. Its row is settled before the claim runs out."""
    assert worker.claim_seconds() == run_grant.lifetime_seconds() + 2 * asking.ENDING_SECONDS + worker.CLAIM_SLACK_SECONDS
    assert worker.claim_seconds() == 210.0, "the hold the design names"
    assert worker.claim_seconds() > runs.longest_run_seconds() + 2 * asking.ENDING_SECONDS


def test_the_budget_is_the_ruled_million_and_a_run_starts_only_with_a_whole_run_left() -> None:
    assert worker.DAILY_TOKENS == 1_000_000
    assert worker.RESERVE == run.MAX_INPUT_TOKENS == 100_000
    # The one call that claims passes what may already be spent: the budget less a whole run.
    calls = [
        node
        for node in ast.walk(ast.parse(inspect.getsource(worker)))
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "orders.claim"
    ]
    assert [ast.unparse(keyword.value) for call in calls for keyword in call.keywords if keyword.arg == "spend_up_to"] == [
        "DAILY_TOKENS - RESERVE"
    ]


def test_the_worker_waits_a_minute_and_its_stop_covers_a_run_s_stop_and_its_two_writes() -> None:
    assert worker.PASS_GAP.total_seconds() == 60
    assert worker.STOP_SECONDS == runs.STOP_WAIT_SECONDS + 2 * asking.ENDING_SECONDS


# --- The pod's one place --------------------------------------------------------------------------


def test_an_order_s_run_takes_the_pod_s_one_place_and_never_as_its_author_s_own() -> None:
    assert not inspect.iscoroutinefunction(runs.take_for_order), "a take that awaited could let two pass the count"
    here, there, order = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    first = uuid.uuid4()
    place = runs.take_for_order(first, order, "author", here)
    assert runs.held(first) is place and place.order_id == order and place.account_id == "author"

    # Whoever asks is told another question is being answered: the author too, and never with the run's id.
    for account, tenant in (("author", here), ("author", there), ("other", here), ("other", there)):
        with pytest.raises(runs.Busy) as busy:
            runs.take(uuid.uuid4(), account, tenant)
        assert (busy.value.own, busy.value.run_id) == (False, None)
    with pytest.raises(runs.Busy) as busy:
        runs.take_for_order(uuid.uuid4(), uuid.uuid4(), "other", there)
    assert busy.value.own is False
    assert list(runs._held) == [first]


def test_a_person_s_run_keeps_every_order_s_run_from_starting() -> None:
    here = uuid.uuid4()
    first = uuid.uuid4()
    runs.take(first, "asker", here)
    for account in ("asker", "other"):
        with pytest.raises(runs.Busy) as busy:
            runs.take_for_order(uuid.uuid4(), uuid.uuid4(), account, here)
        assert busy.value.own is False and busy.value.run_id is None
    assert list(runs._held) == [first]


def test_an_order_s_place_is_refused_to_a_person_as_other_run() -> None:
    """The word the route turns `Busy(own=False)` into, and its sentence."""
    assert asking.REFUSALS["other_run"] == (429, asking.OTHER_RUN)
    source = inspect.getsource(asking.start_run)
    assert 'Refused("own_run", busy.run_id) if busy.own else Refused("other_run")' in source


# --- What a refused grant does ----------------------------------------------------------------------


def _returned_words(function) -> set[str]:
    """The words a refusal function hands back: the last element of each tuple it returns."""
    words = set()
    for node in ast.walk(ast.parse(inspect.getsource(function))):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            last = node.value.elts[-1]
            if isinstance(last, ast.Constant) and isinstance(last.value, str):
                words.add(last.value)
    return words


def test_every_word_an_order_s_grant_is_refused_with_is_mapped() -> None:
    refused = set(auth._ORDER_REFUSALS)
    # Every word order_standing and the account check return has its sentence, so the list is whole.
    returned = _returned_words(auth.order_standing) | _returned_words(auth._standing)
    assert returned and returned <= refused, returned - refused
    assert set(worker.ON_REFUSAL) == refused, "a refusal of an order's grant that the worker does not map"
    assert worker.ON_REFUSAL["order_ended"] == worker.LET_GO and worker.ON_REFUSAL["setting_off"] == worker.STAY_DUE
    waiting = {word for word, action in worker.ON_REFUSAL.items() if action == worker.WAIT}
    assert waiting == set(orders.WAITING) == refused - {"order_ended", "setting_off"}
    # Each waiting word pauses, has a sentence a page shows, and fits the column.
    width = AgentOrder.__table__.c.state_reason.type.length
    for word in waiting:
        state, sentence = orders.REASONS[word]
        assert state == orders.PAUSED and sentence.startswith("Paused: ") and len(word) <= width
    # A stop is the administrator's word and a renewal cannot undo it: no refusal stops an order.
    assert all(state == orders.PAUSED for word, (state, _) in orders.REASONS.items() if word in waiting)


def test_the_budget_word_has_a_sentence_and_fits_beside_the_run_words() -> None:
    assert orders.BUDGET not in runs.LABELS and orders.OUTCOMES[orders.BUDGET].strip()
    assert len(orders.BUDGET) <= AgentOrder.__table__.c.last_outcome.type.length


# --- The organizations, in turn ---------------------------------------------------------------------


def test_the_organizations_are_taken_in_turn_from_the_one_after_the_last_run() -> None:
    tenants = sorted((uuid.uuid4() for _ in range(4)), key=str)
    assert worker._in_turn(list(reversed(tenants))) == tenants
    worker._last = tenants[1]
    assert worker._in_turn(tenants) == [tenants[2], tenants[3], tenants[0], tenants[1]]
    worker._last = tenants[3]
    assert worker._in_turn(tenants) == tenants
    worker._last = uuid.uuid4()  # an organization that is gone
    assert worker._in_turn(tenants) == tenants


def test_a_skip_is_logged_when_its_reason_changes_and_not_every_minute(caplog) -> None:
    tenant = uuid.uuid4()
    caplog.set_level(logging.INFO, logger=worker.logger.name)
    for reason in (worker.ORDERS_OFF, worker.ORDERS_OFF, "agent_off", "agent_off", None, None, orders.BUDGET, orders.BUDGET):
        worker._note(tenant, reason)
    said = [record.getMessage() for record in caplog.records]
    assert said == [
        f"standing orders are not run in this organization: {worker.SKIPPED['agent_off']}",
        "standing orders are run in this organization",
        f"standing orders are not run in this organization: {worker.SKIPPED[orders.BUDGET]}",
    ], "an organization with standing orders off from the start says nothing"
    # Every reason a pass can give has a sentence: the switches, the card's two and the budget.
    assert {"no_card", "card_not_local", orders.BUDGET, worker.ORDERS_OFF} <= set(worker.SKIPPED)
    assert worker.SKIPPED["no_card"] == asking.NO_CARD and worker.SKIPPED["card_not_local"] == asking.NOT_LOCAL


# --- Who records an order's run, and where the worker stops -----------------------------------------


def _calls(path: Path, name: str) -> list[str]:
    tree = ast.parse(path.read_text())
    return [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Call) and ast.unparse(node.func).endswith(name)]


def test_only_the_worker_records_an_order_s_run_and_starts_one() -> None:
    """`findings.record` writes on the order whatever run of its author it is handed, so only the
    code that started the run may hand it one. The worker never names the two tables itself."""
    recording = {
        path.relative_to(_APP).as_posix()
        for path in _APP.rglob("*.py")
        if path.name != "findings.py" and _calls(path, "findings.record")
    }
    assert recording == {"agent/worker.py"}
    [call] = _calls(_APP / "agent" / "worker.py", "findings.record")
    assert call == "findings.record(db, due.id, place.run_id)"
    starting = {path.relative_to(_APP).as_posix() for path in _APP.rglob("*.py") if _calls(path, "take_for_order")}
    assert starting == {"agent/worker.py"}
    text = (_APP / "agent" / "worker.py").read_text()
    for table in (AgentOrder, AgentRun):
        assert table.__name__ not in text and f" {table.__tablename__} " not in text


def test_the_lifespan_stops_the_worker_before_the_agent_s_runs_and_starts_it_only_with_the_scheduler() -> None:
    source = inspect.getsource(main._application_lifespan)
    stopped, runs_stopped = source.find("order_worker.stop(order_task)"), source.find("agent_runs.stop_all()")
    assert -1 < stopped < runs_stopped, "the lifespan stops the worker, and before the agent's runs"
    # Beside the two loops already there: in the scheduler's block, before the application serves.
    lines = source.splitlines()
    starts = [line for line in lines if "order_worker.run_worker(app)" in line]
    beside = [line for line in lines if "inventory_summary_worker()" in line]
    assert (len(starts), len(beside)) == (1, 1), (starts, beside)
    [order], [summary] = starts, beside
    indent = len(order) - len(order.lstrip())
    assert indent == len(summary) - len(summary.lstrip())
    started = source.index(order)
    gate = source.rindex("if settings.scheduler_enabled", 0, started)
    assert source.index("yield") > started
    assert all(len(line) - len(line.lstrip()) >= indent for line in source[gate:started].splitlines()[1:] if line.strip())


def test_the_nightly_cleanup_deletes_stopped_and_expired_orders_as_a_step_of_its_own() -> None:
    source = inspect.getsource(main.run_cleanup)
    assert "await _purge_agent_orders(tenant_id)" in source
    step = inspect.getsource(main._purge_agent_orders)
    assert "agent_orders.purge(db)" in step and "except Exception" in step
    assert orders.KEPT_AFTER.days == 30
