"""What the agent's routes take and return (#1169): one question in, and a run as its row holds it."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from app.ai.changes_prompt import MAX_QUESTION_CHARS, plain_text

# The body's bound, before the cleaner. What a run is asked is shorter still (MAX_QUESTION_CHARS).
QUESTION_MAX_LENGTH = 2000


class AgentQuestion(BaseModel):
    """One question. It is cleaned as every typed question is, and one that is empty afterwards or
    longer than a run takes is refused: a question is never cut to fit."""

    model_config = ConfigDict(extra="forbid", strict=True)

    question: str = Field(max_length=QUESTION_MAX_LENGTH)

    @field_validator("question")
    @classmethod
    def _cleaned(cls, value: str) -> str:
        cleaned = plain_text(value)
        if not cleaned:
            raise ValueError("a question is needed")
        if len(cleaned) > MAX_QUESTION_CHARS:
            raise ValueError(f"a question is at most {MAX_QUESTION_CHARS} characters")
        return cleaned


class _Out(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class _Whole(_Out):
    """A shape every key of which is sent each time, null where there is nothing. The API
    description says so: each key is required, and a page need not ask whether one is there."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class AgentFactOut(_Whole):
    """One fact of an answer. `text` is the line code wrote from the tool's result; `value` is the
    record's own value, apart from it, so a page can show it as a quoted value."""

    kind: str
    record: str
    field: str
    value: str | int | float | bool
    coverage: dict[str, str | int | float | bool] = Field(default_factory=dict)
    text: str
    source: str
    call: int
    tool: str


class AgentLikelyCauseOut(_Whole):
    text: str
    by: Literal["model"] = "model"


class AgentRefusalOut(_Whole):
    reason: str
    fact: int | None = None
    message: str


class AgentAnswerOut(_Whole):
    facts: list[AgentFactOut] = Field(default_factory=list)
    likely_cause: AgentLikelyCauseOut | None = None
    cause_withheld: AgentRefusalOut | None = None


class AgentTrailOut(_Whole):
    """One tool call the model asked for. `arguments` and `ran` are the model's own words."""

    call: int | None = None
    model_call: int
    tool: str
    arguments: str | None = None
    ran: str | None = None
    ok: bool
    reason: str | None = None
    status: int | None = None
    block_bytes: int = 0
    omitted: int = 0
    same_as: int | None = None


class AgentCountsOut(_Whole):
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


# The word beside each refusal's sentence. A page compares these; nobody reads them.
RefusalReason = Literal[
    "not_a_session",
    "organization_changed",
    "agent_off",
    "ai_off",
    "no_card",
    "card_not_local",
    "own_run",
    "other_run",
    "second_factor_owed",
    "no_read_permissions",
    "not_found",
    "permissions_lowered",
    "held_elsewhere",
]


class AgentRequestRefusedOut(_Out):
    """A start, a read or a stop that is refused. `detail` is the sentence a person reads and
    `reason` its word, so a page tells its state without comparing sentences. `run_id` is there
    only beside `own_run`: the caller's own run that is still going, in the organization they ask in.
    It is the one key of these routes that is left out when there is nothing to say."""

    detail: str
    reason: RefusalReason
    run_id: UUID | None = None


class AgentRunOut(_Whole):
    """A run as its row holds it. While it is running: the id, the question and when it was asked,
    and nothing else. Ended: the outcome word with the label code wrote for it, and whatever that
    ending left."""

    id: UUID
    status: Literal["running", "ended"]
    outcome: str | None = None
    outcome_label: str | None = None
    question: str
    asked_at: datetime
    ended_at: datetime | None = None
    provider: str | None = None
    model: str | None = None
    answer: AgentAnswerOut | None = None
    refusal: AgentRefusalOut | None = None
    detail: str | None = None
    trail: list[AgentTrailOut] = Field(default_factory=list)
    calls_left_out: int = 0
    answer_trimmed: bool = False
    counts: AgentCountsOut | None = None
