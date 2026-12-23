"""Safe failure reasons and next checks for inventory summary operators (#594)."""

import traceback
from pathlib import Path

from app.api.ai import APPLE_FM_SYSTEM_ONLY

REASONS = {
    "waiting_for_service": (
        "Waiting until an eligible private service is free. If the wait is long, check queue age on Overview "
        "and the saved services in Settings > AI. Automatic retries until the original one-hour deadline."
    ),
    "waiting_for_paused_service": (
        "Waiting for a private service while one is paused after an error, for up to five minutes at a time. Overview lists "
        "the error and AI Activity names the service. Test its card in Settings > AI. Saving a corrected card ends the pause."
    ),
    "ollama_model_unavailable": "Load a compatible chat model in Ollama or choose a fallback in Settings > AI.",
    "expired": "The one-hour deadline elapsed. Check queue age and provider latency on Overview.",
    "capacity": "The summary backlog is full. Check queue age, rate limits and provider capacity.",
    "disabled": "Inventory summaries or the AI master flag were disabled. Check Settings > AI and Feature Flags.",
    "configuration_changed": "Provider settings or customer instructions changed. New observations use the current settings.",
    "consent_missing": "Inference consent was revoked. Check Settings > AI before requesting another summary.",
    "stale_observation": "This observation predates the last compared snapshot. Check the source inventory timestamps.",
    "invalid_observation": (
        "Inventory identity or occurrence time is missing or invalid. Check the source outbox event and MDM collection."
    ),
    "overload": "The provider returned a rate limit. Check its capacity and the Apple FM pause setting.",
    "timeout": "The provider did not finish within the call deadline. Check endpoint responsiveness and queue age.",
    "unreachable": "The provider could not be reached. Test the saved endpoint in Settings > AI.",
    "http_status": "The provider refused the request. Test its model, key and endpoint in Settings > AI.",
    "malformed": "The provider returned an unsupported response shape. Check OpenAI-compatible API support.",
    "too_large": "The provider response exceeded the size limit. Check the model's response behavior.",
    "listener_unverified": (
        "Nothing was sent: no program in the macOS user account running LoonInspect was found listening at the "
        "provider's loopback address, and another user account on this Mac may hold that port. Start fm serve "
        "or the model server in this user account."
    ),
    "unsupported_number": (
        "The reply introduced a numeric token absent from the facts, including a shortened "
        "version. Check model choice or customer emphasis; full evidence remains authoritative."
    ),
    "unsupported_no_change": "The reply claimed no changes despite changed evidence. Check model choice and customer emphasis.",
    "invalid_summary": (
        "The reply was empty, too long, multiline, or contained markup, a link or hidden characters. "
        "Check model choice and output behavior."
    ),
    "endpoint_refused": (
        "Endpoint safety or key validation refused the saved configuration. Re-save and test it in Settings > AI."
    ),
    "apple_model_refused": APPLE_FM_SYSTEM_ONLY,
    "apple_requirements_unmet": (
        "Nothing was sent: Apple's on-device model does not meet LoonInspect's three requirements on the Mac "
        "that runs it, or they have not been checked. Open Settings > AI and read the Apple Foundation Models "
        "card, or choose another provider for inventory summaries."
    ),
    "internal_error": (
        "The summary worker encountered an unexpected error. Check the exception type and "
        "stack locations in container logs and report the summary ID."
    ),
}


def safe_exception(exc):
    # Never format the exception message or locals: either can contain a key or payload.
    return {
        "error_type": type(exc).__name__,
        "stack": [
            f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in traceback.extract_tb(exc.__traceback__)
        ],
    }
