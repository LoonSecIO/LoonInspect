"""The next check for an AI service's refusal, by HTTP status (#1204).

Event forwarding has its own sentences for the same statuses (``app.core.outbound_errors``), written for
someone who runs the receiving server. These are read on Settings > AI by whoever holds the key or the
card, and beside a Prompt bar by a viewer, who can open neither that page nor the service's console. So a
sentence starts with what any reader can do, where there is something, and says what is an administrator's.

A status is all there is to go on. The body stays withheld because it can repeat the key or the prompt,
so where one status has several causes the sentence lists them. Anthropic's are from its error reference,
https://platform.claude.com/docs/en/api/errors, and its pages on rate limits, context windows and data
retention, as read on 2026-12-23. None was seen in a live reply.
"""

from __future__ import annotations

from app.ai.providers import Wire
from app.core.outbound_errors import http_failure

_ADDRESS = "An administrator can check the base URL under Settings › AI."
_LONG = "It may be longer than the model allows: ask about less at once. If every request is refused, an administrator can check "
_BY_STATUS = {
    400: f"The service refused the request. {_LONG}the card's model and settings under Settings › AI.",
    401: (
        "The service did not accept the API key, or needs one. An administrator can check the key under Settings › AI: "
        "that it is this service's, and has not expired or been revoked."
    ),
    402: "The service reports a billing or payment problem. An administrator can check the account's billing with the service.",
    # `fm serve` takes no key, and answers 403 to a request that names another host.
    403: (
        "The service refused access. An administrator can check the key's permissions with the service, "
        "and the base URL under Settings › AI."
    ),
    404: (
        "The service has no such model or address. An administrator can check the model name and the base URL "
        "under Settings › AI."
    ),
    405: f"The service does not take requests at this address. {_ADDRESS}",
    413: "The request is larger than the service accepts. Ask about less at once.",
    429: (
        "The service is limiting requests. Wait and try again. If it goes on, an administrator can check the account's "
        "rate and spend limits with the service."
    ),
}
_REDIRECT = f"The service redirected the request, and redirects are not followed. {_ADDRESS}"
_SERVER = (
    "The service could not complete the request. Try again. If it goes on, an administrator can check the service's own "
    "log or status page."
)

_SECTION = "Troubleshooting §54 has the steps."
_ANTHROPIC = {
    # The first cause is the one a customer can meet without having changed anything here.
    400: (
        f"The service refused the request. {_LONG}three things. One: a spend limit set for the organization or workspace "
        "in the Claude Console. Two: a model that needs 30-day data retention, if the organization is under zero data "
        f"retention. Three: a model newer than this build of LoonInspect (Settings › Support). {_SECTION}"
    ),
    402: (
        "The service reports a billing or payment problem. An administrator can check credits and payment details in the "
        f"Claude Console. {_SECTION}"
    ),
    # The monthly cap shares this status with an ordinary rate limit, and waiting does not clear it.
    429: (
        "The service is limiting requests. Wait and try again. If it goes on, an administrator can check Spend limits in the "
        "Claude Console: a monthly spend cap answers the same way, and stays until the month ends or the cap is raised."
    ),
}


def ai_status_message(wire: Wire, status: int) -> str:
    """What failed, why and what to check. The status is in it once, so whoever shows it adds none."""
    hint = _ANTHROPIC.get(status) if wire is Wire.anthropic_messages else None
    if hint is None:
        # 408 and 409 are the service's own trouble too: trying again is the answer.
        other = _REDIRECT if 300 <= status < 400 else _SERVER if status >= 500 or status in (408, 409) else _BY_STATUS[400]
        hint = _BY_STATUS.get(status, other)
    return http_failure(status, hint)


# Listing models asks for no answer, so the causes of a refused request are not its causes.
_LISTING = "The service did not list its models. Check the base URL. You can also type a model name instead."


def ai_listing_message(wire: Wire, status: int) -> str:
    """The same for a model listing, whose 400 and 404 say nothing about a model or a request."""
    return http_failure(status, _LISTING) if status in (400, 404, 405, 422) else ai_status_message(wire, status)
