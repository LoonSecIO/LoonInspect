from __future__ import annotations

from app.mdm.jamf import computer as jamf_computer
from app.mdm.jamf import connection as jamf_connection
from app.mdm.jamf import errors as jamf_errors
from app.mdm.jamf.client import JamfClient
from app.mdm.jamf.privileges import privilege_names
from app.mdm.jamf.sign_in import SIGN_INS
from app.models.schema import MdmConnection

# Not used here: app.api.connections imports both from this module and keeps its old names for them (#1243).
DETAIL_MAX_CHARS = jamf_connection.DETAIL_MAX_CHARS
upstream_detail = jamf_connection.upstream_detail

# A saved base URL no save would accept now: a run refuses it, and the Connections page says so in the same words.
BaseUrlRefused = jamf_connection.BaseUrlRefused
base_url_problem = jamf_connection.base_url_problem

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


def get_mdm_client(connection: MdmConnection) -> JamfClient:
    """The connection's client, for one run. Jamf only (#79): the `provider` column and
    the credential-schema registry remain the seam a second provider plugs into; until one
    exists, pretending to dispatch here only hid that every caller was Jamf-shaped.

    Always a fresh client — its throttle counters are the run's own — borrowing the
    connection's held sign-in under a cache mode (#412, app.mdm.jamf.sign_in)."""
    return jamf_connection.client_for_run(connection)


def keep_sign_in(connection: MdmConnection) -> None:
    """Hold the connection's sign-in without a run to serve — and under Perpetual cache,
    start renewing it. The sign-in tick's half of #412: a connection switched to Perpetual
    cache has a token ready before its first webhook, not after it."""
    jamf_connection.hold_sign_in(connection)


async def forget_sign_in(tenant_id: str, connection_id: int) -> None:
    """Retire the connection's held sign-in now: what it signs in with changed, or the row is gone (#412)."""
    await SIGN_INS.forget(tenant_id, connection_id)


async def check_connection(
    base_url: str, client_id: str, client_secret: str, user_agent_override: str | None
) -> jamf_connection.TokenCheck:
    """Test connection's provider half: one token exchange and the words for what came back
    (app.mdm.jamf.connection). The route keeps the half every provider shares."""
    return await jamf_connection.check_token_exchange(base_url, client_id, client_secret, user_agent_override)


def required_privileges() -> list[str]:
    """The API role privileges a connection's client credentials need in Jamf Pro (app.mdm.jamf.privileges)."""
    return privilege_names()
