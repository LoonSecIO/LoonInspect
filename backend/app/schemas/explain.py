"""The page identifies a subject. Only server-side facts can supply model input."""

import json
import re
from typing import Annotated, Literal

from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field

from app.ai.changes_prompt import plain_text
from app.ai.explain_evidence import Reference, Source
from app.ai.providers import Provider
from app.schemas.patch_plans import DeviceScope
from app.summaries.evidence import checked_reply


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


RowId = Annotated[int, Field(gt=0, le=2147483647)]


class ChangeSubject(ClosedModel):
    changeId: RowId


class AttributeSubject(ClosedModel):
    deviceId: RowId
    key: str = Field(min_length=1, max_length=len("ea:2147483647:") + 255)


class GroupSubject(AttributeSubject):
    key: str = Field(min_length=1, max_length=len("group:2147483647:") + 255)


class ChangeRequest(ClosedModel):
    kind: Literal["change"]
    subject: ChangeSubject


class AttributeRequest(ClosedModel):
    kind: Literal["attribute_value"]
    subject: AttributeSubject
    deviceScope: DeviceScope | None = None


class GroupRequest(ClosedModel):
    kind: Literal["group_membership"]
    subject: GroupSubject
    deviceScope: DeviceScope | None = None


COMMONMARK = MarkdownIt("commonmark")
MARKUP = re.compile(r"^\[[^\]]+\]:|`|\*\*|__|~~|\]\s*[(\[]|[a-z][a-z0-9+.-]*://|www\.|mailto:|^={3,}$", re.I)


def plain_paragraph(text):
    tokens = COMMONMARK.parse(text)
    return len(tokens) == 3 and tokens[0].type == "paragraph_open" and all(t.type == "text" for t in tokens[1].children)


# Keep ISO dates whole so their separators do not create negative numbers. Dotted versions
# and signed decimals/exponents each count as a single literal in the actual model copy.
NUMBER = re.compile(r"\d{4}-\d{2}-\d{2}|[+-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:\.?[eE][+-]?\d+)?")


def numbers(text):
    text = re.sub(r"([+-])\s+", r"\1", text.replace("−", "-").lower())
    # Locate complete numeric literals including Unicode fractions, superscripts and numerals.
    # Compare the original glyphs: a fraction in the answer cannot match a digit in a fact.
    digits = "".join("0" if ch.isnumeric() else ch for ch in text)
    return {text[m.start() : m.end()] for m in NUMBER.finditer(digits)}


class ModelReply(ClosedModel):
    summary: str = Field(min_length=1, max_length=700)
    inference: Annotated[str, Field(min_length=1, max_length=700)] | None

    @classmethod
    def checked(cls, content, rows):
        def unique_fields(pairs):
            fields = dict(pairs)
            if len(fields) != len(pairs):
                raise ValueError("unusable_reply")
            return fields

        reply = cls.model_validate(json.loads(content, object_pairs_hook=unique_fields))
        values = [value for row in rows for value in row.values()]
        grounded = {number for value in values for number in numbers(value)}
        for text in (reply.summary, reply.inference):
            if text is not None:
                if text != plain_text(text) or MARKUP.search(text) or not plain_paragraph(text) or numbers(text) - grounded:
                    raise ValueError("unusable_reply")
                checked_reply(text, " ".join(values))
        return reply


class ReaderFact(BaseModel):
    kind: str
    label: str
    value: str
    reference: Reference | None


StatusReason = Literal["flag_off", "consent_off", "setting_off", "no_provider"]
CompletionFailure = Literal["unreachable", "unusable_reply", "budget_exhausted", "busy", "listener_unverified"]
AnswerReason = (
    Literal[
        "inventory_disabled",
        "change_log_disabled",
        "context_window_unknown",
        "apple_unavailable",
        "evidence_changed",
        "local_read_timeout",
    ]
    | CompletionFailure
)


class ExplainAnswer(BaseModel):
    facts: list[ReaderFact] = Field(default_factory=list)
    summary: str | None = None
    inference: str | None = None
    provider: Provider | None = None
    model: str | None = None
    omittedSources: list[Source] = Field(default_factory=list)
    omittedFacts: int | None = None
    reason: StatusReason | AnswerReason | None = None
