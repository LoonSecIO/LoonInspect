from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from app.core.egress import validate_mdm_base_url
from app.schemas.payload import MdmProvider

# What a connection keeps of its Jamf Pro sign-in between runs (#412). The three, and what
# each costs Jamf, are in app.mdm.jamf.sign_in; the database holds the column to the same
# three with a check constraint.
TokenCacheMode = Literal["no_cache", "cache_and_hold", "perpetual"]

# The destination this server will send a Jamf credential to, checked wherever it is
# *set* rather than in the routes: the invariant belongs to the row, because the sweep
# and the scheduler read `base_url` without asking a route (#131, app.core.egress).
# MdmConnectionOut deliberately keeps a bare `str` — validating on the way out would
# make a row saved before this rule unreadable instead of editable.
BaseUrl = Annotated[str, AfterValidator(validate_mdm_base_url)]


class PatchManagementProvider(StrEnum):
    none = "none"
    jamf = "jamf"
    loonsecio = "loonsecio"


def validate_patch_provider_available(provider: PatchManagementProvider) -> None:
    """The seam is named so the choice stays explicit in the schema; the value is
    refused until api.loonsec.io exists to serve it — the database_mode="external"
    pattern. Enforced when the field is *set*, not against stored rows, so an old row
    holding the value stays editable until someone touches this field."""
    if provider == PatchManagementProvider.loonsecio:
        raise ValueError("LoonSecIO patch management is not yet available; leave patch_management_provider at 'none' or 'jamf'")


def validate_jamf_specific_fields(
    mdm_provider: MdmProvider,
    patch_management_provider: PatchManagementProvider,
    capability_jamf_pro: bool,
    capability_webhooks: bool = False,
) -> None:
    if mdm_provider == MdmProvider.jamf:
        return
    if patch_management_provider == PatchManagementProvider.jamf:
        raise ValueError("Jamf patch management requires the connection's provider to be Jamf")
    if capability_jamf_pro:
        raise ValueError("The Jamf Pro capability requires the connection's provider to be Jamf")
    if capability_webhooks:
        raise ValueError("Receiving webhooks requires the connection's provider to be Jamf")


class MdmConnectionCreate(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    name: str
    provider: MdmProvider
    base_url: BaseUrl
    is_active: bool = True
    credentials: dict[str, str] = {}
    webhook_secret: str | None = None
    patch_management_provider: PatchManagementProvider = PatchManagementProvider.none
    loonsecio_license_key: str | None = None
    loonsecio_data_sharing_enabled: bool = False
    user_agent_override: str | None = None
    # Devices per inventory page at full sections; null is the default (400). Bounds
    # match the slider — the API cap is 2000, but a full-section page that size is an
    # enormous body for no latency win.
    sweep_page_size: int | None = Field(default=None, ge=100, le=1000)
    token_cache_mode: TokenCacheMode = "cache_and_hold"
    capability_devices: bool = True
    capability_users: bool = False
    capability_webhooks: bool = False
    capability_jamf_pro: bool = False

    @model_validator(mode="after")
    def _check_patch_management(self) -> MdmConnectionCreate:
        validate_patch_provider_available(self.patch_management_provider)
        validate_jamf_specific_fields(
            self.provider, self.patch_management_provider, self.capability_jamf_pro, self.capability_webhooks
        )
        return self


class MdmConnectionUpdate(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    name: str | None = None
    provider: MdmProvider | None = None
    base_url: BaseUrl | None = None
    is_active: bool | None = None
    # The asymmetry, stated rather than left to be discovered (#137): credentials can be
    # rotated field by field and never cleared — they are the connection's identity to
    # its MDM, and an active connection without them is a row with no purpose; retire the
    # connection to remove them. The two optional secrets below clear on an explicit null.
    # `str | None` per field so a null reaches the route's refusal and is answered in
    # words, rather than as a bare "Input should be a valid string" from validation.
    credentials: dict[str, str | None] | None = Field(
        default=None,
        description=(
            "Merged field by field: a field sent replaces the stored value, a field absent is "
            "kept. Cannot be cleared — an explicit null, or an empty value for any field, is "
            "refused with 422; retire the connection to remove its credentials. On a retired "
            "connection, a full set of credentials reconnects it."
        ),
    )
    webhook_secret: str | None = Field(
        default=None, description="Optional. Absent leaves it as it is; an explicit null clears it."
    )
    patch_management_provider: PatchManagementProvider | None = None
    loonsecio_license_key: str | None = Field(
        default=None, description="Optional. Absent leaves it as it is; an explicit null clears it."
    )
    loonsecio_data_sharing_enabled: bool | None = None
    user_agent_override: str | None = None
    sweep_page_size: int | None = Field(default=None, ge=100, le=1000)
    token_cache_mode: TokenCacheMode | None = None
    capability_devices: bool | None = None
    capability_users: bool | None = None
    capability_webhooks: bool | None = None
    capability_jamf_pro: bool | None = None


class MdmConnectionTestRequest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    connection_id: int | None = None
    provider: MdmProvider
    # Bare `str`, unlike the two schemas above, and checked in the route instead: this
    # endpoint's whole job is to answer *why* a destination did not work, and a 422 out
    # of request validation reaches the form as the generic "could not test" — the one
    # place the reason is worth carrying is the one place it would be thrown away.
    base_url: str
    # Jamf's two, as this request has always spelled them; empty for any other provider.
    client_id: str
    client_secret: str | None = None
    # Any other provider's, keyed as `credentials` is on a create: the fields the connection form was told to draw.
    credentials: dict[str, str] = {}
    user_agent_override: str | None = None


class MdmReEmitRequest(BaseModel):
    """`POST /{id}/re-emit` (#356): optionally one destination — the one that was down —
    so the re-send does not land on the destinations that were not."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    destination_id: int | None = None


class MdmSyncTriggerResult(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    connection_id: int
    # The run to poll: GET /api/runs/{jobId} and /api/runs/{jobId}/log.
    job_id: uuid.UUID
    status: str
    # False when this request joined a run that was already in flight rather than
    # starting one. The UI needs the distinction to say "already syncing" instead of
    # implying the click caused the sweep it is now watching.
    started: bool = True


class MdmConnectionTestResult(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    success: bool
    message: str
    detail: str | None = None
    # Which Addigy organization the token belongs to, by Addigy's own answer, so the form can show it before it is saved.
    organization_id: str | None = None


class MdmConnectionOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: int
    name: str
    provider: MdmProvider
    base_url: str
    # The one organization an Addigy connection reads (#1228). Not a secret: Addigy prints it in the console's addresses.
    organization_id: str | None = None
    # Why this server does not contact the connection's MDM at all, whatever `is_active` says. Null for every Jamf one.
    unavailable_reason: str | None = None
    is_active: bool
    # When it was retired: not read again, its credentials removed, its Macs out of the fleet with their history kept.
    retired_at: datetime | None = None
    patch_management_provider: PatchManagementProvider
    loonsecio_data_sharing_enabled: bool
    credential_fields_set: list[str]
    has_webhook_secret: bool
    has_loonsecio_license_key: bool
    user_agent_override: str | None
    sweep_page_size: int | None
    token_cache_mode: TokenCacheMode
    capability_devices: bool
    capability_users: bool
    capability_webhooks: bool
    capability_jamf_pro: bool
    last_successful_auth_at: datetime | None
    credentials_rotated_at: datetime | None
    # Rotation metadata for CONNECTION_READ: a truncated hash of the stored secret, so a
    # reader can tell that it changed without learning anything about it (#316).
    credentials_fingerprint: str | None
    # Reportable state, not a stored column (#393): the one sentence to act on when no run
    # can use what is saved. Either the stored credential is not a credential — "Re-enter
    # the Jamf API client for … — the stored credential has no clientId." — or no save would
    # accept the base URL now, such as http:// with ALLOW_INSECURE_MDM_BASE_URL off. Null on
    # every healthy connection. Computed on every read, so it clears the moment it is fixed.
    credential_problem: str | None = None
    created_at: datetime
    updated_at: datetime


class ProviderCredentialField(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    key: str
    label: str
    secret: bool


class ProviderInfo(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: MdmProvider
    credential_fields: list[ProviderCredentialField]
    # Names only, never prose: these are Jamf's own strings, typed into Jamf's API Role
    # editor, so they must not be translated — while the sentences around them in the
    # form must be. Anything explanatory rides in the frontend's locale files instead.
    required_privileges: list[str]
