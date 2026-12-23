"""Jamf's half of Test connection: build the client, exchange a token, and say what came back (#1243).

Moved out of the route (app.api.connections.test_connection), which keeps the half any provider shares:
the URL refusal, the stored secret pinned to the stored URL, "Enter a client secret to test.", the audit
record, stamping `last_successful_auth_at` and the response model. The route reaches this module only
through app.mdm.factory. Every sentence, detail and audit reason here is the one the route used to write.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import httpx

from app.mdm.jamf.client import JamfClient

# How much of an upstream answer may come back to the caller. Small on purpose: 500
# characters is more than every Jamf OAuth error body ("invalid_client" and friends are
# under 100) and far less than a page worth harvesting.
DETAIL_MAX_CHARS = 500


def upstream_detail(response: httpx.Response) -> str:
    """What of a rejection may be shown to whoever asked for it.

    Diagnosability is the point of this endpoint — the difference between "401" and
    "401, invalid_client" is the difference between a fixable credential and a ticket —
    but base_url is caller-supplied, so whatever this returns is a read of a server the
    caller chose. app.core.egress decides *where* the request may go; this bounds how
    much of the answer comes back: a JSON body truncated to DETAIL_MAX_CHARS, and for
    anything else the status, the content type and the size only.

    Rejected: echoing nothing but the status line. It is the airtight answer and it
    makes the one endpoint whose job is diagnosis useless at it. Rejected too: echoing
    any content type up to the cap — an HTML error page from something that is not Jamf
    is exactly the read this must not hand over, and its first 500 characters are the
    part with the server banner in them.
    """
    content_type = response.headers.get("content-type", "")
    status_line = f"HTTP {response.status_code}"
    if "json" not in content_type.split(";")[0].lower():
        return (
            f"{status_line}\nThe response was {content_type or 'of no declared type'}, "
            f"{len(response.content)} bytes. Jamf answers this endpoint with JSON, so the "
            "body is not shown — whatever is at this URL, it is not a Jamf Pro API."
        )
    body = response.text
    if len(body) > DETAIL_MAX_CHARS:
        body = f"{body[:DETAIL_MAX_CHARS]}\n[truncated at {DETAIL_MAX_CHARS} characters]"
    return f"{status_line}\n{body}"


@dataclass(frozen=True)
class TokenCheck:
    """One token exchange's answer for the caller and, when it failed, what the audit record adds."""

    success: bool
    message: str
    detail: str | None = None
    audit_fields: dict[str, object] = field(default_factory=dict)


async def check_token_exchange(base_url: str, client_id: str, client_secret: str, user_agent_override: str | None) -> TokenCheck:
    """Exchange the client credentials for a token at `base_url`. Nothing past the token is read, so an
    API role without Read Computers still answers Connected (fixtures/jamf_baseline, #1242)."""
    jamf_client = JamfClient(
        base_url=base_url,
        client_id=client_id,
        client_secret=client_secret,
        user_agent_override=user_agent_override,
    )

    try:
        token_info = await jamf_client.test_connection()
    except httpx.HTTPStatusError as exc:
        return TokenCheck(
            success=False,
            message=f"Jamf rejected the request ({exc.response.status_code}).",
            detail=upstream_detail(exc.response),
            audit_fields={"reason": "rejected", "status_code": exc.response.status_code},
        )
    except httpx.RequestError as exc:
        return TokenCheck(
            success=False,
            message=f"Could not reach {base_url}.",
            detail=str(exc)[:DETAIL_MAX_CHARS],
            audit_fields={"reason": "unreachable"},
        )
    except ValueError:
        # A 200 whose body is not a JSON object — i.e. something that is not Jamf's
        # token endpoint. Before this it left the route as an unhandled JSONDecodeError
        # (or an AttributeError on a JSON array), which is a 500 the operator cannot
        # act on. Nothing of the body is echoed: on the success path there is no error
        # to diagnose, only a URL that is not what the admin thinks it is.
        return TokenCheck(
            success=False,
            message=f"{base_url} answered, but not with a Jamf token response.",
            audit_fields={"reason": "not_a_token_response"},
        )

    return TokenCheck(
        success=True,
        message="Connected — received a short-lived access token.",
        detail=json.dumps(token_info, indent=2),
    )
