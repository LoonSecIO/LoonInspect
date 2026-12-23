"""The standing orders' routes without a database (#1169): which routes there are and what each
asks of its caller, every refusal's word, status and sentence, the switch's key, what a keep takes,
and what an order, an administrator's row and a finding hold on the wire.
`tests/agent/test_agent_order_routes_db.py` asks through the real application.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import json
import re
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import ValidationError

from app import main
from app.agent import findings, orders, run, worker
from app.agent import runs as agent_runs
from app.api import agent as run_routes
from app.api import agent_orders as routes
from app.core import feature_flags, run_grant
from app.core.audit import AuditAction
from app.core.auth import authenticate
from app.core.permissions import Permission
from app.models.schema import AgentOrder
from app.schemas import agent_orders as shapes
from tests.agent.test_agent_findings import (
    _MEASURED,
    _MEASURED_AGAIN,
    CUT,
    OLD_MACS,
    SERIAL,
    _days,
    _fact,
    _kept_facts,
    _total,
    _unplaced,
)

MARK = "ZQ-ORDER-MARKER"
SEVEN = [
    ("DELETE", "/api/agent/orders/{order_id}"),
    ("GET", "/api/agent/orders"),
    ("GET", "/api/agent/orders/all"),
    ("GET", "/api/agent/orders/{order_id}/findings"),
    ("POST", "/api/agent/orders"),
    ("POST", "/api/agent/orders/{order_id}/renew"),
    ("POST", "/api/agent/orders/{order_id}/stop"),
]
ADMINISTRATORS = {("GET", "/api/agent/orders/all"), ("POST", "/api/agent/orders/{order_id}/stop")}


def _routes() -> list:
    """Each of the orders' routes as the application serves it, with the dependencies it runs."""
    return [context for context in iter_route_contexts(main.app.routes) if context.path.startswith("/api/agent/orders")]


def _route(method: str, path: str) -> APIRoute:
    [found] = [context.original_route for context in _routes() if context.path == path and method in context.methods]
    return found


def _asked(context) -> list:
    return [dependency.call for dependency in context.dependant.dependencies]


# --- What each route asks of its caller ----------------------------------------------------------


def test_there_are_seven_routes_and_each_signs_in_then_asks_for_a_session_then_the_organization() -> None:
    assert sorted((method, context.path) for context in _routes() for method in context.methods) == SEVEN
    for context in _routes():
        asked = _asked(context)
        assert asked[:2] == [authenticate, routes._session_only], f"{context.path}: sign-in, then a session"
        assert asked[2:4] == [routes._same_organization, routes._not_stored], (
            f"{context.path} refuses a page of another organization next, and its answer is not stored"
        )
        # No switch is the router's: a person reads and deletes, and an administrator lists and stops, whatever one says.
        assert run_routes._switched_on not in asked
    assert routes._session.__qualname__.startswith("require_session."), "the session check is the product's own"

    # A keep and a renewal read the switches, and no other route does.
    reads_them = {context.original_route.endpoint.__name__ for context in _routes() if "await _on(db)" in _source(context)}
    assert reads_them == {"keep_order", "renew_order"}
    # On a renewal the caller's own order is found first, so an id that is not theirs never depends on a switch.
    renewal = inspect.getsource(routes.renew_order)
    assert 0 < renewal.index("await _own(db, order_id, principal)") < renewal.index("await _on(db)")


def _source(context) -> str:
    return inspect.getsource(context.original_route.endpoint)


def test_a_runs_own_grant_reaches_none_of_the_orders_routes() -> None:
    assert not [listed for listed in run_grant.RUN_ROUTES if listed[1].startswith("/api/agent")]
    served = [(method, context.original_route) for context in _routes() for method in context.methods]
    assert len(served) == 7 and all(isinstance(route, APIRoute) for _, route in served)
    assert not any(run_grant.route_allowed(method, route) for method, route in served)


def test_only_the_administrators_two_routes_ask_for_the_permission_and_both_do(monkeypatch) -> None:
    asking = {
        (method, context.path) for context in _routes() for method in context.methods if routes._administrator in _asked(context)
    }
    assert asking == ADMINISTRATORS
    for context in _routes():
        if routes._administrator in (asked := _asked(context)):
            assert asked.index(routes._administrator) > asked.index(routes._same_organization) > asked.index(routes._session_only)
    # The permission is the one that changes feature flags, asked by the product's own check.
    assert routes._may_change_flags.__qualname__.startswith("require.")
    assert inspect.getclosurevars(routes._may_change_flags).nonlocals["permissions"] == (Permission.FEATURE_FLAG_WRITE,)

    def refuses(status: int):
        def check(_request):
            raise HTTPException(status_code=status, detail="the check's own")

        return check

    monkeypatch.setattr(routes, "_may_change_flags", refuses(403))
    with pytest.raises(routes.Refused) as refused:
        routes._administrator(None)
    assert (refused.value.status_code, refused.value.detail, refused.value.reason) == (
        403,
        routes.NOT_AN_ADMINISTRATOR,
        "not_an_administrator",
    )
    monkeypatch.setattr(routes, "_may_change_flags", refuses(401))
    with pytest.raises(HTTPException) as signed_out:
        routes._administrator(None)
    assert not isinstance(signed_out.value, routes.Refused) and signed_out.value.status_code == 401
    monkeypatch.setattr(routes, "_may_change_flags", lambda _request: "the principal")
    assert routes._administrator(None) == "the principal"


# --- Refusals ------------------------------------------------------------------------------------

# The first five sentences are this file's routes' own, as the proposal's answer accepted them on
# 2026-12-21. The next two are the run's, and the rest are `app.agent.orders`'s.
REFUSALS = {
    "not_a_session": (403, "Only a signed-in session can keep, read or change a standing order."),
    "organization_changed": (409, "Your active organization changed. Reload the page, then try again."),
    "not_an_administrator": (
        403,
        "Listing or stopping every standing order here needs the permission to change feature flags.",
    ),
    "no_order_here": (404, "No standing order in this organization has that id."),
    # While the switch is withheld (`WITHHELD_FLAGS`) nobody is sent to Settings for it.
    "orders_off": (409, "Standing orders are off. This release does not offer them."),
    "agent_off": (409, "The agent is off for this organization. An administrator turns it on under Settings › Feature Flags."),
    "ai_off": (409, run.OUTCOMES["ai_off"][0]),
    "no_run": (404, orders.REFUSALS["no_run"]),
    "permissions_lowered": (403, orders.REFUSALS["permissions_lowered"]),
    "not_answered": (409, orders.REFUSALS["not_answered"]),
    "too_old": (409, orders.REFUSALS["too_old"]),
    "already_kept": (409, orders.REFUSALS["already_kept"]),
    "person_limit": (409, orders.REFUSALS["person_limit"]),
    "organization_limit": (409, orders.REFUSALS["organization_limit"]),
    "no_order": (404, "No standing order of yours has that id."),
    "stopped": (409, orders.REFUSALS["stopped"]),
    "no_read_permissions": (403, orders.REFUSALS["no_read_permissions"]),
}


def test_every_refusal_has_a_word_a_status_and_one_sentence_and_every_word_of_the_module_is_mapped() -> None:
    assert routes.REFUSALS == REFUSALS
    assert get_args(shapes.OrderRefusalReason) == tuple(REFUSALS), "the page's types list the words the routes answer with"
    # A word the module refuses with has a status chosen for it here, not the fallback.
    assert set(routes.MODULE_STATUS) == set(orders.REFUSALS)
    assert set(orders.REFUSALS) < set(REFUSALS)
    # The two a run is refused with are the run's own sentences, and its route's.
    assert (REFUSALS["agent_off"][1], REFUSALS["ai_off"][1]) == (run_routes.FLAG_OFF, run_routes.AI_OFF)
    for word, (status, sentence) in REFUSALS.items():
        refused = routes.Refused(word)
        assert isinstance(refused, HTTPException) and (refused.status_code, refused.detail, refused.reason) == (
            status,
            sentence,
            word,
        )
    assert all(re.fullmatch(r"[a-z]+(_[a-z]+)*", word) for word in REFUSALS)
    assert len({sentence for _, sentence in REFUSALS.values()}) == len(REFUSALS), "two words share a sentence"


@pytest.mark.asyncio
async def test_a_refusals_body_is_the_sentence_and_its_word_and_is_not_stored() -> None:
    assert main.app.exception_handlers.get(routes.Refused) is routes.refusal_response
    # Its own class: the run's handler, which can name a run that is still going, never answers for it.
    assert not issubclass(routes.Refused, run_routes.Refused) and not issubclass(run_routes.Refused, routes.Refused)
    for word, (status, sentence) in REFUSALS.items():
        answered = await routes.refusal_response(None, routes.Refused(word))
        assert (answered.status_code, json.loads(answered.body)) == (status, {"detail": sentence, "reason": word})
        assert answered.headers.get("cache-control") == "no-store"


def test_a_token_is_refused_with_the_orders_sentence(monkeypatch) -> None:
    def refuses(status: int):
        def check(_request):
            raise HTTPException(status_code=status, detail="the check's own")

        return check

    monkeypatch.setattr(routes, "_session", refuses(403))
    with pytest.raises(routes.Refused) as refused:
        routes._session_only(None)
    assert (refused.value.status_code, refused.value.detail, refused.value.reason) == (
        403,
        "Only a signed-in session can keep, read or change a standing order.",
        "not_a_session",
    )
    monkeypatch.setattr(routes, "_session", refuses(401))
    with pytest.raises(HTTPException) as signed_out:
        routes._session_only(None)
    assert not isinstance(signed_out.value, routes.Refused) and signed_out.value.status_code == 401
    monkeypatch.setattr(routes, "_session", lambda _request: "the principal")
    assert routes._session_only(None) == "the principal"


def test_a_page_that_names_another_organization_is_refused_and_one_that_names_none_is_not() -> None:
    # The organization the session acts in, which is not always its home.
    here = uuid.uuid4()
    principal = SimpleNamespace(tenant_id=here, home_tenant_id=uuid.uuid4(), acting_tenant_id=here)
    assert routes._same_organization(expected=here, principal=principal) is None
    assert routes._same_organization(expected=None, principal=principal) is None
    for another in (uuid.uuid4(), principal.home_tenant_id):
        with pytest.raises(routes.Refused) as refused:
            routes._same_organization(expected=another, principal=principal)
        assert (refused.value.status_code, refused.value.reason) == (409, "organization_changed")


# --- The switch ----------------------------------------------------------------------------------

# What the registry and the flags document say the switch does, now that the worker asks again.
SAYS_IT_RUNS = "While it is on, each kept question is asked again every 24 hours as the person who kept it"


@pytest.mark.asyncio
async def test_this_build_withholds_the_switch_and_offered_it_is_the_row_the_grant_reads(monkeypatch) -> None:
    key = feature_flags.AGENT_STANDING_ORDERS_FLAG
    assert key == "agent_standing_orders" == run_grant.ORDER_SETTING, "the switch on the page is the row the grant reads"
    entry = feature_flags.WITHHELD_FLAGS[key]
    assert entry["label"] == "Standing orders"
    # The worker asks a kept question again while the switch is on, and the sentence says so.
    assert SAYS_IT_RUNS in entry["description"] and "nothing asks a kept question again" not in entry["description"]

    class Asked:
        async def scalar(self, statement):
            self.statement = statement
            return self.row

    db = Asked()
    db.row = True  # as an earlier build may have left it
    assert key not in feature_flags.FEATURE_FLAG_REGISTRY, "this build offers the switch"
    assert await routes.switched_on(db) is False, "a stored row turned on what this build does not offer"

    monkeypatch.setitem(feature_flags.FEATURE_FLAG_REGISTRY, key, entry)
    for row, on in ((True, True), (False, False), (None, False)):  # no row is off
        db.row = row
        assert await routes.switched_on(db) is on
    assert db.statement.compile().params == {"key_1": key} and "feature_flags.enabled" in str(db.statement)


# --- What a keep takes ---------------------------------------------------------------------------


MADE = datetime(2026, 12, 1, 8, 30, tzinfo=UTC)  # when the session of these tests was made: long before any press


def _principal(**session: Any) -> SimpleNamespace:
    home, acting = uuid.uuid4(), uuid.uuid4()
    return SimpleNamespace(
        account=SimpleNamespace(
            id="account-1",
            email="kept@example.com",
            tenant_id=home,
            credential_generation=99,
            created_at=MADE - timedelta(days=90),
        ),
        home_tenant_id=home,
        tenant_id=acting,
        auth_method="session",
        # A session's row holds three more moments, and an author takes none of them.
        session=SimpleNamespace(
            auth_method="totp",
            credential_generation=7,
            created_at=MADE,
            last_seen_at=MADE + timedelta(hours=1),
            expires_at=MADE + timedelta(hours=12),
            factor_verified_at=MADE + timedelta(seconds=30),
            **session,
        ),
        permissions=frozenset({Permission.DEVICE_READ, Permission.FEATURE_FLAG_WRITE}),
    )


def test_the_author_is_the_session_as_it_stands_and_nothing_a_request_carries() -> None:
    principal = _principal()
    author = routes._author(principal)
    assert author == orders.Author(
        account_id="account-1",
        home_tenant_id=principal.home_tenant_id,  # where the account's row is, not where the session acts
        label="kept@example.com",
        auth_method="totp",  # the session row's: a principal's says only "session"
        session_created_at=MADE,  # the session row's: when it was made, not when this ran
        credential_generation=7,  # the session's
        permissions=frozenset({"device:read", "feature-flag:write"}),
    )
    assert all(type(held) is str for held in author.permissions)
    # One function builds an author, from the principal alone, and both presses use it.
    assert list(inspect.signature(routes._author).parameters) == ["principal"]
    assert inspect.getsource(routes).count("orders.Author(") == 1
    for press in (routes.keep_order, routes.renew_order):
        assert "_author(principal)" in inspect.getsource(press)
        assert set(inspect.signature(press).parameters) <= {"body", "order_id", "principal", "db"}


def test_the_keeps_body_is_a_run_id_and_a_typed_question_is_refused() -> None:
    run_id = uuid.uuid4()
    assert shapes.AgentOrderKeep.model_validate({"runId": str(run_id)}).run_id == run_id
    assert set(shapes.AgentOrderKeep.model_fields) == {"run_id"}
    refused = (
        {},
        {"runId": None},
        {"runId": "not an id"},
        {"run_id": str(run_id)},
        {"question": "How many Macs are under 26.0?"},
        {"runId": str(run_id), "question": "How many Macs are under 26.0?"},
        {"runId": str(run_id), "permissions": ["device:read"]},
        {"runId": str(run_id), "accountId": "another"},
    )
    for body in refused:
        with pytest.raises(ValidationError):
            shapes.AgentOrderKeep.model_validate(body)
    assert _route("POST", "/api/agent/orders").body_field.field_info.annotation is shapes.AgentOrderKeep


# --- What an order holds on the wire -------------------------------------------------------------

ORDER_KEYS = {
    "id",
    "question",
    "state",
    "stateReason",
    "stateLabel",
    "expired",
    "createdAt",
    "renewedAt",
    "expiresAt",
    "nextRunAt",
    "fromRunId",
    "lastRunId",
    "lastRunAt",
    "lastOutcome",
    "lastOutcomeLabel",
    "lastAnsweredAt",
    "misses",
}


SIGNED_IN = datetime(2019, 3, 4, 5, 6, 7, tzinfo=UTC)  # when the row's session was made: a moment no other column holds


def _row(**values: Any) -> AgentOrder:
    """An order's row with every column set, and a mark in each that an author's answer leaves out."""
    now = datetime.now(UTC)
    held = {
        "id": uuid.uuid4(),
        "tenant_id": uuid.uuid4(),
        "account_id": f"{MARK}-account",
        "home_tenant_id": uuid.uuid4(),
        "author_label": f"{MARK}@example.com",
        "question": "Which Mac has serial SYNENG007?",
        "from_run_id": uuid.uuid4(),
        "auth_method": f"{MARK}-method",
        "session_created_at": SIGNED_IN,
        "credential_generation": 987654321,
        "permissions": [f"{MARK}:read"],
        "state": orders.ACTIVE,
        "state_reason": None,
        "created_at": now - timedelta(days=2),
        "renewed_at": now - timedelta(days=1),
        "expires_at": now + timedelta(days=29),
        "next_run_at": now + timedelta(hours=3),
        "claimed_until": now + timedelta(minutes=3),
        "stopped_at": None,
        "ask_again": True,
        "last_run_id": uuid.uuid4(),
        "last_outcome": "answered",
        "last_run_at": now - timedelta(hours=21),
        "misses": 2,
        "last_answer": [{"record": "syn-eng-07", "field": "serialNumber", "value": f"{MARK}-value", "ran": f"{MARK}-ran"}],
        "last_answer_permissions": [f"{MARK}:read"],
        "last_answered_at": now - timedelta(hours=21),
    }
    assert set(held) == {column.name for column in AgentOrder.__table__.columns}, "the order's row has another column"
    return AgentOrder(**{**held, **values})


def test_an_orders_shape_has_no_answer_no_permission_and_no_credential() -> None:
    description = shapes.AgentOrderOut.model_json_schema(mode="serialization", by_alias=True)
    assert set(description["properties"]) == ORDER_KEYS == set(description["required"]), "every key is sent each time"

    row = _row()
    shown = routes._shown(row).model_dump(mode="json", by_alias=True)
    assert set(shown) == ORDER_KEYS
    assert MARK not in json.dumps(shown) and "987654321" not in json.dumps(shown)
    assert "2019-03-04" not in json.dumps(shown), "when the author's session was made is not sent"
    assert (shown["id"], shown["question"], shown["fromRunId"], shown["lastRunId"]) == (
        str(row.id),
        row.question,
        str(row.from_run_id),
        str(row.last_run_id),
    )
    assert (shown["state"], shown["stateReason"], shown["stateLabel"], shown["misses"]) == ("active", None, None, 2)
    assert (shown["lastOutcome"], shown["lastOutcomeLabel"]) == ("answered", agent_runs.LABELS["answered"])
    moments = ("created_at", "renewed_at", "expires_at", "next_run_at", "last_run_at", "last_answered_at")
    for name, key in zip(
        moments, ("createdAt", "renewedAt", "expiresAt", "nextRunAt", "lastRunAt", "lastAnsweredAt"), strict=True
    ):
        assert datetime.fromisoformat(shown[key]) == getattr(row, name), key

    # Each word has the sentence code wrote for it, and an order with neither word has neither sentence.
    for reason, (state, sentence) in orders.REASONS.items():
        said = routes._shown(_row(state=state, state_reason=reason))
        assert (said.state, said.state_reason, said.state_label) == (state, reason, sentence)
    for outcome, label in agent_runs.LABELS.items():
        assert routes._shown(_row(last_outcome=outcome)).last_outcome_label == label
    # A word no run wrote: the budget had no room, so the order was not run.
    assert set(orders.OUTCOMES).isdisjoint(agent_runs.LABELS)
    for outcome, label in orders.OUTCOMES.items():
        assert routes._shown(_row(last_outcome=outcome)).last_outcome_label == label
    new = routes._shown(_row(last_outcome=None, last_run_id=None, last_run_at=None, renewed_at=None))
    assert (new.last_outcome, new.last_outcome_label, new.last_run_id, new.last_run_at, new.renewed_at) == (None,) * 5
    # Expired by the server's clock, from the moment the limits stop counting it (`orders._room`).
    now = datetime.now(UTC)
    assert routes._shown(_row(expires_at=now - timedelta(seconds=1))).expired is True
    assert routes._shown(_row(expires_at=now + timedelta(minutes=1))).expired is False


LISTED_KEYS = {
    "id",
    "author",
    "question",
    "state",
    "stateReason",
    "stateLabel",
    "expired",
    "createdAt",
    "expiresAt",
    "lastOutcome",
    "lastOutcomeLabel",
    "lastRunAt",
}


def test_the_administrators_shape_is_the_listed_columns_and_no_more() -> None:
    columns = set(orders.Listed.__dataclass_fields__)
    assert columns == {
        "id",
        "author_label",
        "question",
        "state",
        "state_reason",
        "created_at",
        "expires_at",
        "last_outcome",
        "last_run_at",
    }
    # Those columns, the author's label under its name, and three that code says of them.
    computed = {"state_label", "expired", "last_outcome_label"}
    assert set(shapes.AgentOrderListedOut.model_fields) == (columns - {"author_label"}) | {"author"} | computed
    description = shapes.AgentOrderListedOut.model_json_schema(mode="serialization", by_alias=True)
    assert set(description["properties"]) == LISTED_KEYS == set(description["required"])
    never = {"runId", "fromRunId", "lastRunId", "permissions", "accountId", "findings", "answer", "lastAnswer", "misses"}
    assert not LISTED_KEYS & never

    now = datetime.now(UTC)
    row = orders.Listed(
        id=uuid.uuid4(),
        author_label="kept@example.com",
        question="Which Mac has serial SYNENG007?",
        state=orders.STOPPED,
        state_reason=orders.BY_ADMINISTRATOR,
        created_at=now - timedelta(days=31),
        expires_at=now - timedelta(days=1),
        last_outcome="time_cap",
        last_run_at=now - timedelta(days=2),
    )
    assert routes._listed(row).model_dump(by_alias=True) == {
        "id": row.id,
        "author": "kept@example.com",
        "question": row.question,
        "state": "stopped",
        "stateReason": "administrator",
        "stateLabel": "Stopped by an administrator",
        "expired": True,
        "createdAt": row.created_at,
        "expiresAt": row.expires_at,
        "lastOutcome": "time_cap",
        "lastOutcomeLabel": agent_runs.LABELS["time_cap"],
        "lastRunAt": row.last_run_at,
    }
    # Both of the administrator's routes answer with that shape, and neither with the author's.
    assert _route("GET", "/api/agent/orders/all").response_model is shapes.AgentOrdersListedOut
    assert shapes.AgentOrdersListedOut.model_fields["orders"].annotation == list[shapes.AgentOrderListedOut]
    assert _route("POST", "/api/agent/orders/{order_id}/stop").response_model is shapes.AgentOrderListedOut
    assert list(inspect.signature(routes._listed).parameters) == ["row"]
    for method, path in ADMINISTRATORS:
        source = inspect.getsource(_route(method, path).endpoint)
        assert "_shown(" not in source and "orders.mine" not in source and "findings." not in source


# --- What a finding holds on the wire ------------------------------------------------------------


def _shapes_under(model: type) -> set[type]:
    """A shape and every shape its fields hold."""
    found = {model}
    for field in model.model_fields.values():
        for inner in re.findall(r"app\.schemas\.agent_orders\.(\w+)", str(field.annotation)):
            found |= _shapes_under(getattr(shapes, inner))
    return found


def test_a_sides_ran_is_text_on_the_wire_and_never_an_object() -> None:
    described = shapes.AgentFindingSideOut.model_json_schema(mode="serialization", by_alias=True)["properties"]["ran"]
    assert described["anyOf"] == [{"type": "string"}, {"type": "null"}]
    for an_object in ({"os_version": "26.0"}, ["26.0"], 26):
        with pytest.raises(ValidationError):
            shapes.AgentFindingSideOut(value=4, ran=an_object)

    # Through the route's own function, the stored text leaves as it is: whole, escaped, cut or missing.
    escaped = run._kept({"name": "café", "os_version": "26.0"})
    assert "\\u00e9" in escaped
    for ran in (escaped, CUT, "…", "[1]", '"26.0"', "not JSON", None):
        _, [change] = findings.compare([_unplaced(4, ran)], [_unplaced(5, ran)])
        [before], [after] = (
            routes._sides(change["before"], change["before_read"]),
            routes._sides(change["after"], change["after_read"]),
        )
        assert (before.value, after.value) == (4, 5)
        assert before.ran == after.ran == ran and type(before.ran) in (str, type(None))
        assert json.loads(before.model_dump_json(by_alias=True))["ran"] == ran

    # Nothing a finding sends is called arguments, and no key of it is an object but a side's coverage.
    under = _shapes_under(shapes.AgentFindingsOut)
    assert under == {
        shapes.AgentFindingsOut,
        shapes.AgentFindingOut,
        shapes.AgentFindingChangeOut,
        shapes.AgentFindingSideOut,
    }
    keys = {name for shape in under for name in shape.model_fields}
    assert "arguments" not in keys and "asked" not in keys
    objects = {
        (shape.__name__, name) for shape in under for name, field in shape.model_fields.items() if "dict" in str(field.annotation)
    }
    assert objects == {("AgentFindingSideOut", "coverage")}


def _shown(kind: str, changes: list[dict]) -> findings.Shown:
    return findings.Shown(
        id=uuid.uuid4(),
        created_at=datetime.now(UTC),
        run_id=uuid.uuid4(),
        kind=kind,
        changes=changes,
        provider="openai_compatible",
        model=run.AGENT_MODELS[0],
        tools=["get_device", "list_devices"],
    )


FIRST, SECOND = (_fact("macbook-pro", "osVersion", version, tool="list_devices") for version in ("15.1", "14.2"))
FINANCE = {**OLD_MACS, "department": "Finance"}
NEXT_SERIAL = {**SERIAL, "value": "SYNENG008"}
# Two answers' facts, the kind of finding they make, and how each change differs, by its field.
HOW = {
    "a value that differs at one place": ([SERIAL], [NEXT_SERIAL], "changed", {"serialNumber": ["changed"]}),
    "a flag that became a count": ([{**FIRST, "value": True}], [{**FIRST, "value": 1}], "changed", {"osVersion": ["changed"]}),
    "a fact that appears": ([SERIAL], [SERIAL, FIRST], "stated_differently", {"osVersion": ["now_stated"]}),
    "a fact that drops out": ([SERIAL, FIRST], [SERIAL], "stated_differently", {"osVersion": ["no_longer_stated"]}),
    "two records share the name and one differs": (
        [FIRST, SECOND],
        [FIRST, {**SECOND, "value": "14.3"}],
        "stated_differently",
        {"osVersion": ["ambiguous"]},
    ),
    "two records share the name and one is left": ([FIRST, SECOND], [FIRST], "stated_differently", {"osVersion": ["ambiguous"]}),
    "one record becomes two under one name": ([FIRST], [FIRST, SECOND], "stated_differently", {"osVersion": ["ambiguous"]}),
    "arguments that were cut": ([_unplaced(4, CUT)], [_unplaced(5, CUT)], "stated_differently", {"total": ["ambiguous"]}),
    "a call the trail does not list": (
        [_unplaced(4, None)],
        [_unplaced(5, None)],
        "stated_differently",
        {"total": ["ambiguous"]},
    ),
    "arguments that are no object": (
        [_unplaced(4, "[1]")],
        [_unplaced(5, "[1]")],
        "stated_differently",
        {"total": ["ambiguous"]},
    ),
    "a change beside a place that is not whole": (
        [SERIAL, _unplaced(4, CUT)],
        [NEXT_SERIAL, _unplaced(5, CUT)],
        "changed",
        {"serialNumber": ["changed"], "total": ["ambiguous"]},
    ),
    "an argument the model adds is another list": (
        [_total(4, **OLD_MACS)],
        [_total(1, **FINANCE)],
        "stated_differently",
        {"total": ["no_longer_stated", "now_stated"]},
    ),
    "a list's count that differs": ([_total(4, **OLD_MACS)], [_total(5, call=2, **OLD_MACS)], "changed", {"total": ["changed"]}),
}


@pytest.mark.parametrize("case", HOW)
def test_each_change_says_how_it_differs_and_a_finding_is_changed_exactly_when_one_of_its_changes_is(case: str) -> None:
    before, after, kind, hows = HOW[case]
    found, changes = findings.compare(before, after)
    assert found == kind
    told: dict[str, list[str]] = {}
    for change in changes:
        told.setdefault(change["field"], []).append(findings.told(change))
    assert {field: sorted(said) for field, said in told.items()} == hows
    assert (found == findings.CHANGED) is any(findings.told(change) == findings.CHANGED for change in changes)

    # On the wire each change carries that word, and the finding's kind and its rows agree.
    sent = routes._finding(_shown(found, changes))
    assert [change.how for change in sent.changes] == [findings.told(change) for change in changes]
    assert (sent.kind == "changed") is any(change.how == "changed" for change in sent.changes)
    for stored, change in zip(changes, sent.changes, strict=True):
        # How many values each side holds is how many were stated there, and the word follows from it.
        stated = [
            0 if stored[side] is None else len(stored[side]) if isinstance(stored[side], list) else 1
            for side in ("before", "after")
        ]
        assert [len(change.before), len(change.after)] == stated
        assert (change.how == "now_stated", change.how == "no_longer_stated") == (stated[0] == 0, stated[1] == 0)
        if change.how == "changed":
            was, now = change.before[0].value, change.after[0].value
            assert stated == [1, 1] and (type(was), was) != (type(now), now)  # True is not 1


def test_the_words_a_change_and_a_finding_can_say_are_the_modules_own() -> None:
    assert findings.HOWS == ("changed", "now_stated", "no_longer_stated", "ambiguous")
    assert get_args(shapes.AgentFindingChangeOut.model_fields["how"].annotation) == findings.HOWS
    kinds, _ = get_args(shapes.AgentFindingOut.model_fields["kind"].annotation)
    assert get_args(kinds) == findings.KINDS
    withheld, _ = get_args(shapes.AgentFindingOut.model_fields["withheld"].annotation)
    assert get_args(withheld) == (findings.LOWERED,)
    # A finding compared with nothing has no changes and is told as it is.
    nothing = routes._finding(_shown(findings.NOT_COMPARED, []))
    assert (nothing.kind, nothing.changes, nothing.withheld) == ("not_compared", [], None)


@pytest.mark.parametrize(("measured", "compared"), [(_MEASURED, 72), (_MEASURED_AGAIN, 90)], ids=["baseline", "again"])
def test_the_measured_runs_replayed_never_tell_a_change_as_changed(measured: Path, compared: int) -> None:
    """The measured questions were each asked three times of each model against the same fixture
    data, so no value changed. Replayed as an order would compare them, no change of any finding
    says `changed`, and each says one of the other three."""
    count, said = 0, Counter()
    for model in ("27b", "35b"):
        for passes in _days(model, measured).values():
            for day, next_day in ((1, 2), (2, 3)):
                if passes[day]["outcome"] == passes[next_day]["outcome"] == orders.ANSWERED:
                    count += 1
                    found = findings.compare(_kept_facts(passes[day]), _kept_facts(passes[next_day]))
                    if found is None:
                        continue
                    assert found[0] == findings.STATED_DIFFERENTLY
                    sent = routes._finding(_shown(*found))
                    said.update(change.how for change in sent.changes)
    assert count == compared
    assert sum(said.values()) > 0 and set(said) <= {"now_stated", "no_longer_stated", "ambiguous"}, said


def test_a_side_not_stated_is_empty_and_two_records_at_one_place_are_two_entries() -> None:
    read = {"ran": '{"os_version":"26.0"}', "coverage": {"omitted": 2}}
    assert routes._sides(None, None) == []
    [one] = routes._sides("15.1", read)
    assert one.model_dump() == {"value": "15.1", "ran": '{"os_version":"26.0"}', "coverage": {"omitted": 2}}
    two = routes._sides(["15.1", "14.2"], [read, {"ran": None, "coverage": {}}])
    assert [(side.value, side.ran, side.coverage) for side in two] == [
        ("15.1", '{"os_version":"26.0"}', {"omitted": 2}),
        ("14.2", None, {}),
    ]
    # A value keeps its type: True is not 1, and a number is not its text.
    values = [True, 1, 4.5, "4", False, 0]
    kept = [side.value for side in routes._sides(values, [read] * len(values))]
    assert kept == values and [type(value) for value in kept] == [bool, int, float, str, bool, int]
    # A stored change whose values and reads are not one for one is a fault, never a guess at which is which.
    with pytest.raises(ValueError):
        routes._sides(["15.1", "14.2"], [read])

    # As `compare` stores them: a place stated one time has that side empty, and a shared name has each value.
    _, [appeared] = findings.compare([SERIAL], [SERIAL, FIRST])
    assert routes._sides(appeared["before"], appeared["before_read"]) == []
    assert [side.value for side in routes._sides(appeared["after"], appeared["after_read"])] == ["15.1"]
    _, [shared] = findings.compare([FIRST, SECOND], [FIRST])
    assert [side.value for side in routes._sides(shared["before"], shared["before_read"])] == ["15.1", "14.2"]


def test_a_withheld_finding_is_its_id_its_time_and_the_word() -> None:
    withheld = findings.Shown(id=uuid.uuid4(), created_at=datetime.now(UTC), withheld=findings.LOWERED)
    sent = routes._finding(withheld)
    assert sent.model_dump(by_alias=True) == {
        "id": withheld.id,
        "createdAt": withheld.created_at,
        "withheld": "permissions_lowered",
        "kind": None,
        "runId": None,
        "changes": None,
        "provider": None,
        "model": None,
        "tools": None,
    }
    # Were one handed over with more beside the word, none of it would leave.
    _, changes = findings.compare([SERIAL], [{**SERIAL, "value": MARK}])
    more = dataclasses.replace(
        withheld, run_id=uuid.uuid4(), kind="changed", changes=changes, provider=MARK, model=MARK, tools=[MARK]
    )
    assert routes._finding(more) == sent and MARK not in routes._finding(more).model_dump_json()
    # One given whole says everything `findings.read` gave of it.
    whole = _shown("changed", changes)
    given = routes._finding(whole)
    assert (given.id, given.created_at, given.run_id, given.withheld) == (whole.id, whole.created_at, whole.run_id, None)
    assert (given.provider, given.model, given.tools) == (whole.provider, whole.model, whole.tools)
    assert [side.value for side in given.changes[0].after] == [MARK]


# --- What the module reads ----------------------------------------------------------------------


def test_the_routes_name_neither_table() -> None:
    """A row is a person's own by the account, which row-level security does not know. The modules
    that hold that are `app.agent.orders`, `app.agent.findings` and `app.agent.runs`; the routes
    go through them and read no row themselves but the organization's switch."""
    source = Path(inspect.getfile(routes)).read_text()
    assert not re.search(r"\bAgent(Order|Finding|Run)\b|[\"' ]agent_(orders|findings|runs)[\"' ]", source)
    assert re.findall(r"^from app\.models\.schema import (.+)$", source, re.M) == ["FeatureFlag"]
    assert source.count("select(") == 1 and "select(FeatureFlag.enabled)" in source
    written = re.findall(r"(?<!router\.)\b(?:sa_)?(?:delete|update|insert)\(|\.execute\(|\btext\(|\.commit\(|\.add\(", source)
    assert written == [], f"the routes write a row themselves: {written}"
    shapes_source = Path(inspect.getfile(shapes)).read_text()
    assert "app.models" not in shapes_source and "sqlalchemy" not in shapes_source


def test_the_audit_names_are_the_ruled_ones_and_a_refusal_writes_none() -> None:
    ruled = ("agent.order.created", "agent.order.renewed", "agent.order.stopped", "agent.order.deleted", "agent.order.paused")
    named = (
        *("AGENT_ORDER_CREATED", "AGENT_ORDER_RENEWED"),
        *("AGENT_ORDER_STOPPED", "AGENT_ORDER_DELETED"),
        "AGENT_ORDER_PAUSED",
    )
    assert tuple(getattr(AuditAction, name) for name in named) == ruled
    assert {str(action) for action in AuditAction if action.startswith("agent.order.")} == set(ruled)
    # The worker's pause is written in one place, by the worker, and holds ids and words only.
    paused = [
        node
        for node in ast.walk(ast.parse(inspect.getsource(worker)))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "audit"
    ]
    assert [ast.unparse(call.args[0]) for call in paused] == ["AuditAction.AGENT_ORDER_PAUSED"]
    assert "AGENT_ORDER_PAUSED" not in inspect.getsource(routes)
    assert {keyword.arg for keyword in paused[0].keywords} == {
        "target_type",
        "target_id",
        "reason",
        "author_account_id",
        "run_id",
    }
    assert not any(word in ast.unparse(paused[0]) for word in ("question", "answer"))
    # Each is written by one route, after the module's write returned, and nothing a record names is the question.
    source = inspect.getsource(routes)
    for name, endpoint in (
        ("AGENT_ORDER_CREATED", routes.keep_order),
        ("AGENT_ORDER_RENEWED", routes.renew_order),
        ("AGENT_ORDER_STOPPED", routes.stop_order),
        ("AGENT_ORDER_DELETED", routes.delete_order),
    ):
        assert source.count(f"AuditAction.{name}") == 1 and f"AuditAction.{name}" in inspect.getsource(endpoint)
    calls = [
        node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "audit"
    ]
    assert len(calls) == 4
    assert {keyword.arg for call in calls for keyword in call.keywords} == {
        *("target_type", "target_id"),  # all a delete's record holds
        *("run_id", "expires_at", "permissions"),  # a keep and a renewal: ids, a time and permission names
        *("reason", "author"),  # a stop: the reason word and the author's email
    }
    assert not any("question" in ast.unparse(call) or "answer" in ast.unparse(call) for call in calls)


def test_the_two_documents_name_the_switch_each_audit_action_and_each_key_a_record_carries() -> None:
    docs = Path(__file__).resolve().parents[3] / "docs"
    [row] = [
        line for line in (docs / "feature-flags.md").read_text().splitlines() if line.startswith("| `agent_standing_orders` ")
    ]
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[1:4] == ["area switch", "#1169", "off"] and "`app/api/agent_orders.py`" in cells[4]
    # The row says what the registry says: while the switch is on, a kept question is asked again.
    assert SAYS_IT_RUNS in re.sub(r"\s+", " ", cells[5])

    vocabulary = re.sub(r"\s+", " ", (docs / "splunk-wire-vocabulary.md").read_text())
    section = vocabulary.split("### Standing order audit actions (#1169)", 1)[1]
    written = [
        node
        for module in (routes, worker)
        for node in ast.walk(ast.parse(inspect.getsource(module)))
        if getattr(getattr(node, "func", None), "id", "") == "audit"
    ]
    actions = {str(getattr(AuditAction, call.args[0].attr)) for call in written}
    assert actions == {str(action) for action in AuditAction if action.startswith("agent.order.")}
    for named in (*actions, routes.TARGET, *(keyword.arg for call in written for keyword in call.keywords)):
        assert f"`{named}`" in section, f"docs/splunk-wire-vocabulary.md does not name {named}"


def test_every_refusal_and_every_state_of_an_order_has_its_step_in_the_step_through() -> None:
    """The step-through quotes each refusal by its first sentence with its status and its word, as
    the runs' step-through quotes its own, and each sentence an order's state shows. The numbers it
    gives are the code's, and the design says of the switch what the registry holds."""
    docs = Path(__file__).resolve().parents[3] / "docs"
    runbook = (docs / "troubleshooting.md").read_text()
    assert "\n## 57. A standing order " in runbook, "the step-through has no path for standing orders"
    path = re.sub(r"\s+", " ", runbook.split("\n## 57. ", 1)[1])
    for word, (status, sentence) in routes.REFUSALS.items():
        first = sentence.split(". ")[0].rstrip(".")
        assert f"*{first}" in path, f"the step-through does not quote {sentence!r}"
        assert f"({status}, `{word}`)" in path, f"the step-through does not give {word!r} its status and its word"
    for _, label in orders.REASONS.values():
        assert f"*{label}*" in path, f"the step-through has no step for an order that reads {label!r}"
    for action in AuditAction:
        assert not action.startswith("agent.order.") or f"`{action}`" in path, f"the step-through does not name {action}"
    assert f"`reason: {orders.BY_ADMINISTRATOR}`" in path and f"`{routes.TARGET}`" in path

    assert f"another {orders.LIFE.days} days" in path and f"newest {findings.KEPT} findings" in path
    assert findings.MISSES_TO_PAUSE == 3 and "three runs in a row" in path
    # While the switch is withheld the path says so before its first step, and no longer once it is offered.
    key = feature_flags.AGENT_STANDING_ORDERS_FLAG
    withheld = key in feature_flags.WITHHELD_FLAGS
    assert ("**This release does not offer standing orders.**" in path.split(" 1. ", 1)[0]) is withheld
    switch = (feature_flags.FEATURE_FLAG_REGISTRY | feature_flags.WITHHELD_FLAGS)[key]["label"]
    assert f"the **{switch}** switch on **Settings › Feature Flags**" in path
    # The step an order's refused run sends its reader to says where the same switch is.
    refused_run = re.sub(r"\s+", " ", runbook.split("\n## 55. ", 1)[1].split("\n## 56. ", 1)[0])
    assert f"turns **{switch}** on under **Settings › Feature Flags** (§57 step 2)" in refused_run

    design = re.sub(r"\s+", " ", (docs / "auth-design.md").read_text())
    said = design.split("*The switch.* The feature flag `agent_standing_orders`, read by its key.", 1)[1].split(
        "**Not here.**", 1
    )[0]
    assert ("This release does not offer it" in said) is withheld
    assert "is off until an administrator turns it on under **Settings › Feature Flags**" in said
    assert "The routes that keep and renew an order read the same key." in said
