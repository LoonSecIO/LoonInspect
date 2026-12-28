"""Addigy's side of a connection (#1228): whether the preview is on, a run's client, and Addigy's half of Test connection."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import ValidationError

from app.core.config import settings
from app.core.egress import BlockedBaseUrl, validate_mdm_base_url
from app.mdm.addigy.client import AddigyClient
from app.mdm.addigy.errors import AddigyError, AddigyUnreachable, AddigyWrongOrganization
from app.mdm.credentials import AddigyCredentials, CredentialUnusable, decoded_credentials, refusal_sentence
from app.mdm.transport import MdmAddressRefused
from app.models.schema import MdmConnection
from app.schemas.payload import MdmProvider

# Said wherever the preview would have to be on and is not: a new connection, a test, and a run of an old one.
PREVIEW_OFF = (
    "The Addigy preview is off on this server, so Addigy is not contacted. What was already collected stays. To turn it on, "
    "set ADDIGY_PREVIEW=true in the server's environment and restart it."
)

HTTP_REFUSED = (
    "The address must use https: Addigy's API token goes out with every request, and http puts it on the wire in clear. Set "
    "ALLOW_INSECURE_MDM_BASE_URL=true to accept that for a lab."
)

UNUSABLE_AS_TYPED = (
    "LoonInspect did not contact Addigy: the Organization ID or the API token holds a character neither can have. Copy each "
    "again from Addigy, as one unbroken line."
)


def preview_is_on() -> bool:
    return settings.addigy_preview


def credentials_of(connection: MdmConnection) -> AddigyCredentials:
    try:
        return AddigyCredentials.model_validate(decoded_credentials(connection.credentials_encrypted))
    except ValidationError as exc:
        raise CredentialUnusable(refusal_sentence(MdmProvider.addigy, connection.name, exc)) from exc


def address_refusal(base_url: str, refused: BlockedBaseUrl) -> str:
    """Why the address rule refused this one, in words that are true of Addigy. The rule words `http://` for Jamf's sign-in, and
    Addigy's token goes out with every request, not one. With the lab setting on, `http://` was not the reason."""
    over_http = base_url.strip().lower().startswith("http:") and not settings.allow_insecure_mdm_base_url
    return HTTP_REFUSED if over_http else str(refused)


def base_url_problem(connection_name: str, base_url: str) -> str | None:
    """Judge the saved URL as for Jamf. Both clients check DNS when connecting (app.mdm.transport)."""
    try:
        validate_mdm_base_url(base_url)
    except BlockedBaseUrl as exc:
        return (
            f'The Base URL saved for "{connection_name}" on Settings › Connections cannot be used, '
            f"so nothing is sent to Addigy. {address_refusal(base_url, exc)}"
        )
    return None


def client_for_run(connection: MdmConnection) -> AddigyClient:
    credentials = credentials_of(connection)
    if refused := base_url_problem(connection.name, connection.base_url):
        raise CredentialUnusable(refused)
    return AddigyClient(
        base_url=connection.base_url,
        organization_id=credentials.organization_id,
        api_token=credentials.api_token,
        user_agent_override=connection.user_agent_override,
    )


@dataclass(frozen=True)
class OrganizationCheck:
    success: bool
    message: str
    # The organization Addigy says the token belongs to, for the form to show and to fill in.
    organization_id: str | None = None
    reason: str | None = None


async def check_token(
    *, base_url: str, organization_id: str | None, api_token: str, user_agent_override: str | None
) -> OrganizationCheck:
    """Ask Addigy whose token this is. One request; no Mac is read, so the token's other permissions are not proved."""
    try:
        # The rules a saved credential is held to, so a pasted line break is trimmed or refused here and never sent.
        typed = AddigyCredentials.model_validate({"organization_id": organization_id or "not-typed", "api_token": api_token})
    except ValidationError:
        return OrganizationCheck(success=False, message=UNUSABLE_AS_TYPED, reason="unusable")
    organization_id = typed.organization_id if organization_id else None
    client = AddigyClient(
        base_url=base_url,
        organization_id=organization_id or "",
        api_token=typed.api_token,
        user_agent_override=user_agent_override,
    )
    try:
        async with client.http() as http:
            identity = await client.identify(http)
    except MdmAddressRefused as exc:
        return OrganizationCheck(success=False, message=str(exc), reason="blocked_base_url")
    except AddigyError as exc:
        reason = "unreachable" if isinstance(exc, AddigyUnreachable) else "rejected"
        return OrganizationCheck(success=False, message=str(exc), reason=reason)
    actual = identity.organization_id
    if organization_id and organization_id.casefold() != actual.casefold():
        wrong = AddigyWrongOrganization(chosen=organization_id, actual=actual)
        return OrganizationCheck(success=False, message=str(wrong), organization_id=actual, reason="wrong_organization")
    named = f' with the token "{identity.token_name}"' if identity.token_name else ""
    return OrganizationCheck(success=True, message=f"Connected to Addigy organization {actual}{named}.", organization_id=actual)
