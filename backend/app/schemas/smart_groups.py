from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.schemas.payload import MdmProvider


class _Base(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class SmartGroupCriterionOut(_Base):
    """One criterion as Jamf reported it, plus the class its operator falls into.

    `operator` is Jamf's `searchType` verbatim and `operatorClass` is ours; both are
    sent so the page can show what Jamf said next to what we made of it, and so a
    reader can disagree with the classification without having to trust it.
    """

    name: str
    priority: int
    conjunction: str
    operator: str
    operator_class: str
    value: str
    opening_paren: bool
    closing_paren: bool
    depth: int
    extension_attribute: bool


class SmartGroupCostOut(_Base):
    id: str  # the Jamf smart group id
    name: str | None
    mdm_connection_id: int
    band: str
    class_counts: dict[str, int]
    criteria_count: int
    dependent_count: int
    max_depth: int
    criteria: list[SmartGroupCriterionOut]
    # When the ledger first saw this definition and last confirmed it — the group's own
    # cadence, which is finer than the device sweep's (docs/ingest-scheduling.md §3).
    first_observed_at: datetime
    last_observed_at: datetime
    # Set when the group was absent from the last clean census (#181): its definition is
    # still the ledger's current span — absence opens no span — but it is gone from Jamf.
    departed_at: datetime | None = None


class SmartGroupCostResponse(_Base):
    items: list[SmartGroupCostOut]
    total: int
    # The heuristic that produced the order. Stamped so a consumer holding yesterday's
    # answer can tell "the group changed" from "LoonInspect changed its mind".
    ranking: str
    # Repeated in the payload and not only in the docs, because an API consumer that
    # never opens the page is exactly who would otherwise quote this as a measurement.
    advisory: str


class GroupOut(_Base):
    mdm_connection_id: int
    id: str
    name: str | None
    smart_group: bool
    site_id: str | None
    members: int
    not_members: int
    unknown: int
    criteria_count: int
    last_definition_change: datetime | None
    departed_at: datetime | None
    cost_rank: int | None


class GroupList(_Base):
    items: list[GroupOut]
    total: int


class GroupCriterion(_Base):
    name: str | None = None
    priority: int | None = None
    and_or: str | None = None
    search_type: str | None = None
    value: str | None = None
    opening_paren: bool | None = None
    closing_paren: bool | None = None


class GroupDetail(_Base):
    mdm_provider: MdmProvider  # whose group it is: Addigy's are policies
    jamf_url: str | None
    catalog_status: Literal["ambiguous", "denied", "empty", "unreadable", "observed"] | None
    criterion_attributes: dict[str, str]
    mdm_connection_id: int
    id: str
    name: str | None
    kind: Literal["smart", "static"]
    site_id: str | None
    criteria: list[GroupCriterion]
    membership_basis: Literal["last_inventory", "manual_assignment"]
    definition_changes: list[datetime]
    departed_at: datetime | None
    attribute_key: str
    members: int
    not_members: int
    unknown: int
