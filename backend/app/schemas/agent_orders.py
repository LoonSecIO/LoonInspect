"""What the standing orders' routes take and return (#1169): a run's id in, and an order, an
administrator's row or a finding out. Every key of an answer is sent each time, null where there
is nothing, as a run's are."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class AgentOrderKeep(BaseModel):
    """What a keep sends: the id of an answered run of the caller's own, and no other key. A
    question is never typed here: an order takes its question from that run."""

    model_config = ConfigDict(extra="forbid", alias_generator=to_camel)

    run_id: UUID


class _Out(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class _Whole(_Out):
    """A shape every key of which is sent each time. The API description says so: each key is
    required, and a page need not ask whether one is there."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


State = Literal["active", "paused", "stopped"]


class AgentOrderOut(_Whole):
    """An order as its author reads it. It has no key for an answer, a fact, a permission, the
    credential generation or how its author signed in: the last answer is read through the run's
    own route by `last_run_id`, which keeps its own rule for permissions since lost."""

    id: UUID
    question: str
    state: State
    state_reason: str | None = None  # why it is not active, as a word
    state_label: str | None = None  # that word's sentence, as code wrote it
    expired: bool  # `expires_at` has passed, by the server's clock
    created_at: datetime
    renewed_at: datetime | None = None
    expires_at: datetime
    next_run_at: datetime
    from_run_id: UUID
    last_run_id: UUID | None = None
    last_run_at: datetime | None = None
    last_outcome: str | None = None
    last_outcome_label: str | None = None
    last_answered_at: datetime | None = None
    misses: int


class AgentOrdersOut(_Whole):
    """A person's own orders in the organization they act in, the newest first."""

    orders: list[AgentOrderOut]


class AgentOrderListedOut(_Whole):
    """One order as an administrator reads it: who kept it, its question, its state and its last
    outcome word. It has no key for a finding, a fact, a value, a run, a permission or an account's id."""

    id: UUID
    author: str  # the author's email as it stood at the keep or the last renewal
    question: str
    state: State
    state_reason: str | None = None
    state_label: str | None = None
    expired: bool
    created_at: datetime
    expires_at: datetime
    last_outcome: str | None = None
    last_outcome_label: str | None = None
    last_run_at: datetime | None = None


class AgentOrdersListedOut(_Whole):
    """Every order of the organization, the newest first."""

    orders: list[AgentOrderListedOut]


class AgentFindingSideOut(_Whole):
    """A value stated at a place in one of a finding's two answers. `ran` is what its call ran with
    as the run's trail holds it: text, shown as a trail is, and never read into an object."""

    value: str | int | float | bool
    ran: str | None = None
    coverage: dict[str, str | int | float | bool] = Field(default_factory=dict)  # what a zero left out


class AgentFindingChangeOut(_Whole):
    """One place where the two answers differ, and `how`. `before` and `after` each hold an entry
    for every value stated at the place that time: none when it was not stated, and more than one
    when two records share the place's name."""

    tool: str
    record: str
    field: str
    how: Literal["changed", "now_stated", "no_longer_stated", "ambiguous"]
    before: list[AgentFindingSideOut]
    after: list[AgentFindingSideOut]


class AgentFindingOut(_Whole):
    """A finding as its author reads it. With `withheld`, the finding was read with a permission
    its author no longer holds: `id` and `created_at` are given and every other key is null."""

    id: UUID
    created_at: datetime
    withheld: Literal["permissions_lowered"] | None = None
    kind: Literal["changed", "stated_differently", "not_compared"] | None = None
    run_id: UUID | None = None
    changes: list[AgentFindingChangeOut] | None = None
    provider: str | None = None
    model: str | None = None
    tools: list[str] | None = None


class AgentFindingsOut(_Whole):
    """An order's findings for its author, the newest first."""

    findings: list[AgentFindingOut]


# The word beside each refusal's sentence. A page compares these; nobody reads them.
OrderRefusalReason = Literal[
    "not_a_session",
    "organization_changed",
    "not_an_administrator",
    "no_order_here",
    "orders_off",
    "agent_off",
    "ai_off",
    "no_run",
    "permissions_lowered",
    "not_answered",
    "too_old",
    "already_kept",
    "person_limit",
    "organization_limit",
    "no_order",
    "stopped",
    "no_read_permissions",
]


class AgentOrderRefusedOut(_Whole):
    """A keep, a read or a change of a standing order that is refused. `detail` is the sentence a
    person reads and `reason` its word, so a page tells its state without comparing sentences."""

    detail: str
    reason: OrderRefusalReason
