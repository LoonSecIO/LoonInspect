"""Jamf's side of a connection (#1243): a run's client, the held sign-in, and Jamf's half of Test connection.

Building the client and holding the sign-in moved here from app.mdm.factory, whose get_mdm_client and
keep_sign_in forward to client_for_run and hold_sign_in. Test connection's half moved here from
app.api.connections.test_connection, which keeps the half any provider shares: the URL refusal, the stored
secret pinned to the stored URL, "Enter a client secret to test.", the audit record, stamping
`last_successful_auth_at` and the response model. app.api.connections imports nothing from app.mdm.jamf; it
calls check_token_exchange through app.mdm.factory.check_connection. Every sentence, detail and audit reason
here is the one the route used to write.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
from pydantic import ValidationError

from app.core.egress import BlockedBaseUrl, validate_mdm_base_url
from app.mdm.credentials import CredentialUnusable, JamfCredentials, decoded_credentials, refusal_sentence
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.sign_in import SIGN_INS, HeldSignIn
from app.models.schema import MdmConnection
from app.schemas.payload import MdmProvider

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


class BaseUrlRefused(CredentialUnusable):
    """The saved base URL is one no save would accept now, so no client is built for it.

    A CredentialUnusable because it is the same kind of failure and every run already knows what to do with one:
    nothing was asked of Jamf, the sentence is the whole diagnosis, and it lasts until a person changes something, so
    it raises one alarm a day (#393) and answers a webhook 503 (#477)."""


def base_url_problem(connection_name: str, base_url: str) -> str | None:
    """Why no run of this connection may use its saved base URL, in one sentence, or None.

    The save's own rule, asked of the row. ALLOW_INSECURE_MDM_BASE_URL belongs to the process and the URL to the row,
    so an http:// connection outlives the opt-in it was saved under, as a destination did until #581.

    Scheme, shape and literal addresses only. What a name resolves to is asked at the save and by Test connection, and
    deliberately not here, unlike a destination's delivery: a lookup on every run would cost one per webhook, wait out
    a silent resolver where a proxy does the resolving, and refuse networks that work (an address translated from
    IPv4, a link-local answer beside a private one). A name that moved to a public address would pass it anyway; over
    https the server's certificate is the control for a moved name. Built this way by default, 2026-12-24: Kyle
    confirms or overrules.
    """
    try:
        validate_mdm_base_url(base_url)
    except BlockedBaseUrl as exc:
        return (
            f'The Base URL saved for "{connection_name}" on Settings › Connections cannot be used, '
            f"so nothing is sent to Jamf Pro. {exc}"
        )
    return None


def client_for_run(connection: MdmConnection) -> JamfClient:
    """A fresh client for one run, borrowing the connection's held sign-in. Behind app.mdm.factory.get_mdm_client."""
    credentials = _credentials(connection)
    build = _builder(connection, credentials)
    return build(SIGN_INS.held_for(connection, credentials, build))


def hold_sign_in(connection: MdmConnection) -> None:
    """Hold the connection's sign-in without a run to serve. Behind app.mdm.factory.keep_sign_in."""
    credentials = _credentials(connection)
    SIGN_INS.held_for(connection, credentials, _builder(connection, credentials))


def _credentials(connection: MdmConnection) -> JamfCredentials:
    """The connection's credential, or a refusal in words.

    This is the construction site #393 was filed against: a connection whose stored
    credentials decrypt to `{}` reached `model_validate` and the sweep recorded pydantic's
    two-paragraph report — a diagnostic that needs source code to read — into `runs.error`,
    on every tick, for as long as the connection stayed active. The validation still
    happens here, at the top of every sweep before a single request leaves; what changed is
    what comes out of it.
    """
    try:
        return JamfCredentials.model_validate(decoded_credentials(connection.credentials_encrypted))
    except ValidationError as exc:
        raise CredentialUnusable(refusal_sentence(MdmProvider(connection.provider), connection.name, exc)) from exc


def _builder(connection: MdmConnection, credentials: JamfCredentials) -> Callable[[HeldSignIn | None], JamfClient]:
    """A client factory over plain values. A held sign-in outlives the database session
    that loaded the row, and its renewal builds clients long after — an ORM attribute read
    then would be a detached-instance error, so nothing here reads the row lazily.

    Every client for a saved row starts here, so this is where the row's base URL is judged. Once is enough for a
    held sign-in's renewals too: the setting is read when the process starts, and a new URL is a new sign-in."""
    if refused := base_url_problem(connection.name, connection.base_url):
        raise BaseUrlRefused(refused)
    base_url = connection.base_url
    user_agent_override = connection.user_agent_override
    client_id = credentials.client_id
    client_secret = credentials.client_secret

    def build(held: HeldSignIn | None = None) -> JamfClient:
        return JamfClient(
            base_url=base_url,
            client_id=client_id,
            client_secret=client_secret,
            user_agent_override=user_agent_override,
            held=held,
        )

    return build
