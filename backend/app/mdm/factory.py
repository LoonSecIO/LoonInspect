from __future__ import annotations

from dataclasses import dataclass, field

from app.core.egress import BlockedBaseUrl
from app.mdm.addigy import connection as addigy_connection
from app.mdm.addigy.client import REQUIRED_PERMISSIONS as ADDIGY_PERMISSIONS
from app.mdm.jamf import computer as jamf_computer
from app.mdm.jamf import connection as jamf_connection
from app.mdm.jamf import errors as jamf_errors
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.privileges import privilege_names
from app.mdm.jamf.sign_in import SIGN_INS
from app.models.schema import MdmConnection
from app.schemas.payload import MdmProvider

# Not used here: app.api.connections imports both from this module and keeps its old names for them (#1243).
DETAIL_MAX_CHARS = jamf_connection.DETAIL_MAX_CHARS
upstream_detail = jamf_connection.upstream_detail

# A saved base URL no save would accept now: a run refuses it, and the Connections page says so in the same words.
BaseUrlRefused = jamf_connection.BaseUrlRefused

# One computer, for a webhook or Update this device (#1245): each is app.mdm.jamf.computer's own, under its own name.
warrants_a_read = jamf_computer.warrants_a_read
event_to_read = jamf_computer.event_to_read
sections_to_read = jamf_computer.sections_to_read
read_computer = jamf_computer.read_computer
interpret_computer = jamf_computer.interpret_computer
log_unanswered_sections = jamf_computer.log_unanswered_sections
refresh_failure = jamf_computer.refresh_failure
webhook_failure = jamf_computer.webhook_failure
network_cause = jamf_errors.network_cause
sweep_error = jamf_errors.sweep_error  # and what a failed device sweep records


def address_refusal(provider: MdmProvider, base_url: str, refused: BlockedBaseUrl) -> str:
    """What Test connection says of an address the save's rule refuses, in the words of the MDM it is for."""
    return addigy_connection.address_refusal(base_url, refused) if provider is MdmProvider.addigy else str(refused)


def base_url_problem(provider: MdmProvider, connection_name: str, base_url: str) -> str | None:
    """Why no run of this connection may use its saved base URL, in its own MDM's words, or None."""
    if provider is MdmProvider.addigy:
        return addigy_connection.base_url_problem(connection_name, base_url)
    return jamf_connection.base_url_problem(connection_name, base_url)


def get_mdm_client(connection: MdmConnection) -> JamfClient:
    """The connection's client, for one run. Jamf only (#79): every caller asks it Jamf's
    questions. An Addigy sweep builds its own (app.mdm.addigy.sweep), and a caller that brings
    another MDM's connection here is refused before its token is sent in Jamf's sign-in.

    Always a fresh client — its throttle counters are the run's own — borrowing the
    connection's held sign-in under a cache mode (#412, app.mdm.jamf.sign_in)."""
    if connection.provider != MdmProvider.jamf.value:
        raise ValueError(f"connection {connection.id} is not a Jamf Pro connection")
    return jamf_connection.client_for_run(connection)


def keep_sign_in(connection: MdmConnection) -> None:
    """Hold the connection's sign-in without a run to serve — and under Perpetual cache,
    start renewing it. The sign-in tick's half of #412: a connection switched to Perpetual
    cache has a token ready before its first webhook, not after it."""
    jamf_connection.hold_sign_in(connection)


async def forget_sign_in(tenant_id: str, connection_id: int) -> None:
    """Retire the connection's held sign-in now: what it signs in with changed, or the row is gone (#412)."""
    await SIGN_INS.forget(tenant_id, connection_id)


@dataclass(frozen=True)
class ConnectionCheck:
    """Test connection's answer, whichever MDM gave it."""

    success: bool
    message: str
    detail: str | None = None
    organization_id: str | None = None  # Addigy's own answer to whose token this is
    audit_fields: dict[str, object] = field(default_factory=dict)


async def check_connection(
    provider: MdmProvider, base_url: str, credentials: dict[str, str], user_agent_override: str | None
) -> ConnectionCheck:
    """Test connection's provider half: one request that proves the credential, and the words for what came back.
    The route keeps the half every provider shares."""
    if provider is MdmProvider.addigy:
        asked = await addigy_connection.check_token(
            base_url=base_url,
            organization_id=credentials.get("organization_id"),
            api_token=credentials["api_token"],
            user_agent_override=user_agent_override,
        )
        audit_fields = {"reason": asked.reason} if asked.reason else {}
        return ConnectionCheck(asked.success, asked.message, organization_id=asked.organization_id, audit_fields=audit_fields)
    answer = await jamf_connection.check_token_exchange(
        base_url, credentials.get("client_id", ""), credentials["client_secret"], user_agent_override
    )
    return ConnectionCheck(answer.success, answer.message, answer.detail, audit_fields=answer.audit_fields)


def required_privileges(provider: MdmProvider) -> list[str]:
    """What the credential needs on the other side, in that MDM's own names (app.mdm.jamf.privileges, app.mdm.addigy.client)."""
    return list(ADDIGY_PERMISSIONS) if provider is MdmProvider.addigy else privilege_names()


def unavailable_reason(provider: str) -> str | None:
    """Why this server does not contact this MDM, or None when it does. Only a preview is ever unavailable."""
    if provider == MdmProvider.addigy.value and not addigy_connection.preview_is_on():
        return addigy_connection.PREVIEW_OFF
    return None
