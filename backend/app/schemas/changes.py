from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class _Base(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DeviceChangeOut(_Base):
    id: int
    mdm_connection_id: int
    subject_kind: str
    subject_id: str
    subject_label: str | None
    serial_number: str | None
    udid: str | None
    span_id: str | None
    previous_span_id: str | None
    observed_at: datetime
    collected_at: datetime
    trigger: str
    section: str
    field: str | None
    entry_kind: str | None
    entry_identity: dict | None
    entry_label: str | None
    change: str
    membership_edit_evidence: Literal["unverified_absence", "listed_both", "unidentified"] | None = Field(
        default=None, description="Qualification of a recorded group addition or removal based on retained evidence."
    )
    old_value: dict | None
    new_value: dict | None
    level: str
    details: dict | None
    # The Mac as the observation that found this change saw it (#447): model, OS, org,
    # management, assigned user. Sent because the page filters by a value it can see on a row —
    # a click on the device sets the filter — never because a column shows it.
    device_meta: dict | None
    policy_version: str


class UserFilterOut(_Base):
    """What a `user=` filter resolved to (#446): the `u_…` it should travel as — the one given,
    or the one person typed text matched — and the name for its chip, from a matched row's own
    stamp. Null where nothing resolved it (a token minted in another deployment or tenant)."""

    token: str | None
    display: str | None


class DeviceChangeListResponse(_Base):
    items: list[DeviceChangeOut]
    total: int
    devices_total: int
    page: int
    page_size: int
    # Null unless a `user` filter is applied — not the same as the pair of nulls inside it.
    user_filter: UserFilterOut | None = None


class ChangePolicyUpdate(_Base):
    """The whole override document, replaced on PUT. Sparse by construction: only what
    the admin chose is present."""

    minimum_level: str = "normal"
    fields: dict[str, bool] = Field(default_factory=dict)
    entries: dict[str, bool] = Field(default_factory=dict)
    system_apps_individually: bool = False
    muted_groups: list[str] = Field(default_factory=list)
    muted_extension_attributes: list[str] = Field(default_factory=list)


class KnownGroup(_Base):
    id: str
    name: str | None


class KnownExtensionAttribute(_Base):
    definition_id: str
    name: str | None


class KnownDepartment(_Base):
    """A department id and the name Jamf's catalog gives it. One row per distinct pair: two
    connections that both have a department 5 with different names send both, and the page
    labels an id only when its name is unambiguous."""

    id: str
    name: str


# The policy document `EffectivePolicy.describe()` hands the API, typed (#137). These
# mirror that method field for field — `tests/test_api_contract.py` round-trips the
# described document through `ChangePolicyOut` so the two cannot drift silently — and
# they are what the OpenAPI document shows a client where it used to show `{}`.


class PolicyFieldOut(_Base):
    key: str
    scalar: bool
    field: str
    label: str
    level: str
    why: str
    default: bool
    enabled: bool
    overridden: bool


class PolicySectionOut(_Base):
    section: str
    fields: list[PolicyFieldOut]


class PolicyEntryFieldOut(_Base):
    name: str
    label: str
    level: str
    why: str
    enabled: bool
    overridden: bool


class PolicyEntryOut(_Base):
    kind: str
    section: str
    label: str
    level: str
    why: str
    identity: list[str]
    added: bool
    removed: bool
    overridden: bool
    fields: list[PolicyEntryFieldOut]


class ChangePolicyOut(_Base):
    """Defaults with their reasons, the tenant's overrides, and the effective result —
    plus the catalog the mute lists pick from and when the overrides last changed."""

    version: str
    minimum_level: str
    system_apps_individually: bool
    muted_groups: list[str]
    muted_extension_attributes: list[str]
    sections: list[PolicySectionOut]
    entries: list[PolicyEntryOut]
    known_groups: list[KnownGroup]
    known_extension_attributes: list[KnownExtensionAttribute]
    known_departments: list[KnownDepartment] = []
    updated_at: datetime | None
