"""An AI service's refusal is worded for whoever holds the key or the card, not for event forwarding (#1204)."""

import re

import httpx
import pytest

from app.ai.adapters import AdapterError, CompletionRequest, complete, list_models
from app.ai.providers import Wire
from app.ai.status_words import ai_listing_message, ai_status_message
from app.core.outbound_errors import http_failure, status_hint

STATUSES = (302, 400, 401, 402, 403, 404, 405, 408, 413, 422, 429, 500, 529)
# What someone with a key and a settings page cannot do, or would not call it.
NOT_THEIRS = re.compile(
    r"endpoint|service logs|expected format|resource settings|route|ingestion|batch size|configured", re.IGNORECASE
)


@pytest.mark.parametrize("wire", list(Wire))
@pytest.mark.parametrize("words", [ai_status_message, ai_listing_message])
@pytest.mark.parametrize("status", STATUSES)
def test_every_refusal_names_its_status_once_and_a_check_its_reader_can_make(wire, words, status):
    said = words(wire, status)
    assert said.startswith(f"HTTP {status}: ") and said.count(str(status)) == 1
    assert "heck" in said or "Ask about less" in said
    assert not NOT_THEIRS.search(said)
    assert said.endswith("Response body withheld.")


def test_anthropics_400_and_402_name_their_causes_in_order_and_the_section():
    refused = ai_status_message(Wire.anthropic_messages, 400)
    causes = ["spend limit", "30-day data retention", "newer than this build of LoonInspect"]
    assert [refused.index(cause) for cause in causes] == sorted(refused.index(cause) for cause in causes)
    unpaid = ai_status_message(Wire.anthropic_messages, 402)
    assert "credits and payment details in the Claude Console" in unpaid
    assert all("§54" in said for said in (refused, unpaid))
    # An OpenAI-compatible service has none of Anthropic's causes, and is not sent to its section.
    assert not any(re.search("§54|Claude|retention", ai_status_message(Wire.openai_chat, s)) for s in STATUSES)


@pytest.mark.parametrize("wire", list(Wire))
@pytest.mark.parametrize("status", STATUSES)
def test_a_viewer_is_told_what_is_an_administrators_to_check(wire, status):
    """The Prompt bars show these to an account that can open neither Settings nor the service's console."""
    said = ai_status_message(wire, status)
    if any(place in said for place in ("Settings › AI", "Claude Console", "with the service", "status page")):
        assert "administrator can check" in said


def test_a_405_is_the_addresss_fault_a_408_asks_for_another_try_and_a_400_may_be_the_lengths():
    assert "Try again" in ai_status_message(Wire.openai_chat, 408)
    assert "base URL" in ai_status_message(Wire.openai_chat, 405) and "longer" not in ai_status_message(Wire.openai_chat, 405)
    assert all("ask about less at once" in ai_status_message(wire, 400) for wire in Wire)


def test_anthropics_429_says_that_a_monthly_cap_outlasts_a_wait():
    assert "monthly spend cap" in ai_status_message(Wire.anthropic_messages, 429)


def test_a_refused_listing_blames_the_address_and_not_a_request():
    said = ai_listing_message(Wire.anthropic_messages, 400)
    assert "did not list its models" in said and "spend limit" not in said


@pytest.mark.parametrize("status", STATUSES)
def test_event_forwarding_keeps_its_own_words(status):
    assert http_failure(status) == f"HTTP {status}: {status_hint(status)} Response body withheld."
    assert "The endpoint" in http_failure(status)


async def test_a_call_and_a_listing_each_use_their_words_on_anthropics_wire():
    refuse = httpx.MockTransport(
        lambda _: httpx.Response(400, json={"error": {"type": "invalid_request_error", "message": "UPSTREAM"}})
    )
    base, key = "https://api.anthropic.com", "sk-not-shown"
    with pytest.raises(AdapterError) as call:
        await complete(
            Wire.anthropic_messages, CompletionRequest(base_url=base, model="m", prompt="p", api_key=key), transport=refuse
        )
    with pytest.raises(AdapterError) as listing:
        await list_models(Wire.anthropic_messages, base, key, transport=refuse)
    assert call.value.message == ai_status_message(Wire.anthropic_messages, 400)
    assert listing.value.message == ai_listing_message(Wire.anthropic_messages, 400)
    assert not any("UPSTREAM" in error.value.message or key in error.value.message for error in (call, listing))
