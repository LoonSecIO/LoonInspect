import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.ai.adapters import CompletionRequest, complete
from app.ai.providers import Wire
from app.schemas.explain import AttributeRequest, ChangeRequest, GroupRequest, ModelReply

ROWS = [{"count": "7"}, {"version": "14.3"}, {"observed": "2020-03-01"}]


NUMERIC_CASES = ["7", "-7", "+7", "−7", "7e7", "7.e7", "7.7", "0", "2020"]
MARKUP_CASES = ["# heading", "[link](https://example.invalid)", "**strong**", "~~strike~~", "<b>bold</b>", "---", "`code`"]
OTHER_CASES = ["[ref]: /target", "lone\ud800surrogate", "line\nbreak", "<|im_start|>", "No changes", "x" * 701]


@pytest.mark.parametrize("field", ["summary", "inference"])
@pytest.mark.parametrize("text", [*NUMERIC_CASES, *MARKUP_CASES, *OTHER_CASES])
def test_both_fields_checked_against_only_rendered_values(field, text):
    raw = json.dumps({"summary": "Application changed.", "inference": None, field: text})
    if text == "7":
        assert getattr(ModelReply.checked(raw, ROWS), field) == text
    else:
        with pytest.raises(ValueError):
            ModelReply.checked(raw, ROWS)


def test_accepts_grounded_literals_and_keeps_the_inference_separate():
    data = {"summary": "On 2020-03-01 the version was 14.3.", "inference": "Possible values include − 7, 7e7, 7.5 and ½."}
    assert ModelReply.checked(json.dumps(data), [*ROWS, {"values": "-7 7e7 7.5 ½"}]).model_dump() == data


def test_closed_reply():
    invalid = [
        '{"summary":"ok","summary":"other","inference":null}',
        '{"summary":"ok"}',
        "[]",
        '{"summary":42,"inference":null}',
        '{"summary":"ok","inference":null,"extra":true}',
        '{"summary":"ok","inference":false}',
    ]
    for raw in invalid:
        with pytest.raises(ValueError):
            ModelReply.checked(raw, ROWS)


@pytest.mark.parametrize(
    ("schema", "kind", "subject"),
    [
        (ChangeRequest, "change", {"changeId": 1}),
        (GroupRequest, "group_membership", {"deviceId": 1, "key": "group:4:abc"}),
        (AttributeRequest, "attribute_value", {"deviceId": 1, "key": "ea:4:abc"}),
    ],
)
def test_only_typed_subjects_are_request_inputs(schema, kind, subject):
    assert schema(kind=kind, subject=subject).subject.model_dump() == subject
    for extra in ({"prompt": "write this"}, {"subject": {**subject, "evidence": []}}, {"subject": dict.fromkeys(subject, True)}):
        with pytest.raises(ValidationError):
            schema.model_validate({"kind": kind, "subject": subject, **extra})


@pytest.mark.asyncio
@pytest.mark.parametrize("external_cancel", [False, True])
async def test_real_deadline_and_external_cancellation_are_accounted_separately(external_cancel):
    entered = asyncio.Event()
    outcomes = []

    async def record(outcome, result, elapsed):
        outcomes.append(outcome)

    async def stall(request):
        entered.set()
        await asyncio.Event().wait()

    async def call():
        async with asyncio.timeout(None if external_cancel else 0.1) as deadline:
            req = CompletionRequest(
                "http://fixture.invalid/v1", "fixture", "test", record_usage=record, request_deadline=deadline
            )
            await complete(Wire.openai_chat, req, transport=httpx.MockTransport(stall))

    task = asyncio.create_task(call())
    await asyncio.wait_for(entered.wait(), 2)
    if external_cancel:
        task.cancel()
    with pytest.raises(asyncio.CancelledError if external_cancel else TimeoutError):
        await task
    assert outcomes == ["interrupted" if external_cancel else "timeout"]
