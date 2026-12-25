from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field
from pydantic.alias_generators import to_camel

from app.schemas.catalog import CatalogTitleRef, VulnTitleUpdateOut, VulnUpdateOut
from app.schemas.payload import MdmProvider, VulnEnrichment


class VersionOperator(StrEnum):
    eq = "eq"
    lt = "lt"
    lte = "lte"
    gt = "gt"
    gte = "gte"
    regex = "regex"


class ExtensionAttributeFilter(BaseModel):
    """One `ea=` query term: `<definition id or name>:<value>`, or the key alone."""

    key: str
    value: str | None = None


class ExtensionAttributeOut(BaseModel):
    """An extension attribute as the device last reported it — keyed by Jamf's definition
    id with the name as its label (#197), so a rename in Jamf changes the label and never
    the identity; `values` is the whole list; `source` is the inventory-display section
    the value was found under; `enabled` is the definition's flag, carried rather than
    filtered on."""

    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    definition_id: str
    name: str | None
    values: list[str]
    source: str
    enabled: bool | None


class InstalledAppOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    id: int
    name: str
    bundle_id: str
    version: str
    short_version: str | None
    app_hash: str
    version_hash: str
    is_compliant: bool | None
    patch_available: bool | None
    patch_available_since: datetime | None
    last_patch_check_at: datetime | None
    # Jamf Patch matching (app.mdm.patch.matching): the titles this build belongs to, the
    # rolling title's state and latest version, and whether Jamf has listed this version.
    jamf_title_ids: list[str] | None = None
    patch_state: str | None = None
    this_version_seen: bool | None = None
    latest_version: str | None = None
    latest_released_at: datetime | None = None
    # #68: the two halves of the sentence a surface leads with — "behind since <date> · <n>
    # releases missed" — are patch_available_since and this count. The day count below stays
    # for consumers that want it; it is derived from an unbounded date and is never the headline.
    releases_missed: int | None = None
    # #313: what the wire has carried since #311 and the page could not show. `jamf_titles`
    # is the matched titles BY NAME, resolved per request from the global catalog and
    # index-aligned with `jamf_title_ids` except where a name cannot be resolved — that
    # title is left out rather than shipped as its id in disguise, so a page always knows
    # which it has. `ea_assumed` is the fold of `basis` across the matches: TRUE when any
    # title needed an extension attribute this Mac does not carry, null on a row judged
    # before the column existed (never defaulted to false). The two subject ids say WHICH
    # title `patch_state` / `latest_version` and `patch_available_since` / `releases_missed`
    # are about — on Wireshark 4.2.0 they are different titles, and "14 releases behind
    # 4.6.8" is the reading the columns invite and do not support. REST carries them as
    # stored, on every answered row; the wire's "only when several matched" is a byte rule
    # for the wire, and the page applies the same rule at render time.
    jamf_titles: list[CatalogTitleRef] = []
    ea_assumed: bool | None = None
    reference_title_id: str | None = None
    sentence_title_id: str | None = None
    # #251: LoonInspect's own answer about this app, in the wire's own words. The default
    # is `off` — no corpus loaded, nobody looked — which is what every app reads until
    # #248 ships one, and it is deliberately NOT an absent field: a surface that cannot
    # tell "we looked and found nothing" from "we never looked" has re-created the exact
    # failure `assessment` was minted to prevent (docs/vulnerabilities.md §4a). The block
    # is the wire's `VulnEnrichment` rather than a REST copy of it, so the three states
    # are spelled the same in a Splunk event and on the page.
    vuln: VulnEnrichment = Field(default_factory=VulnEnrichment)
    # #482: what updating this build to the release `latest_version` names would do to the
    # findings in `vuln`. `null` whenever there is nothing to say — the block is not
    # `covered`, no target has been judged for this row, or this build already IS the
    # target — and never a zero. REST only: nothing new goes on the wire (§6).
    vuln_update: VulnUpdateOut | None = None
    vuln_updates: list[VulnTitleUpdateOut] = []

    @computed_field
    @property
    def days_since_patch_available(self) -> int | None:
        if self.patch_available_since is None:
            return None
        return (datetime.now(UTC) - self.patch_available_since).days


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    id: int
    mdm_provider: MdmProvider
    mdm_connection_id: int | None
    external_id: str
    # Which Jamf ID space `external_id` names the device in (#233): `macos` for every
    # row today, one of the mobile values the day a mobile sweep exists.
    platform: str
    serial_number: str
    hostname: str
    last_seen_at: datetime | None
    last_check_in: datetime | None
    last_inventory_at: datetime | None
    managed: bool | None
    supervised: bool | None
    os_version: str | None
    site: str | None
    # Both halves of the same fact. The id is what Jamf put on the device and what the
    # row stores; the name is resolved per request from the connection's catalog
    # (app.mdm.org_units) and is null while that catalog has not been read since the id
    # first appeared — never the id in disguise, so a caller can always tell "no name
    # yet" from a department genuinely called "7".
    building_id: str | None
    department_id: str | None
    building: str | None = None
    department: str | None = None
    # The first clean census that did not name this Mac (#183). Null means Jamf returned it;
    # non-null starts the seven-day tail, after which it leaves the fleet and this list.
    departed_at: datetime | None = None
    # When this Mac's connection was retired, which takes it out of the fleet from that instant. Null for a live one.
    connection_retired_at: datetime | None = None


class DeviceDetailOut(DeviceOut):
    findings_reconciled_at: datetime | None = None
    jamf_url: str | None = None
    apps: list[InstalledAppOut] = []
    extension_attributes: list[ExtensionAttributeOut] = []
    # #251: the corpus generation every `vuln` block below came from, so a header can
    # never disagree with the rows under it — both are read off one corpus object in one
    # request. `null` means no corpus is loaded, which is why every app reads `off`; a
    # surface says that in words and dates it with nothing, rather than showing a date it
    # does not have (docs/vulnerabilities.md §4a). It rides the device rather than a
    # separate call on purpose: a stamp fetched apart from the rows it describes can be
    # from a different moment than they are.
    corpus_as_of: date | None = None


class DeviceVulnAppsOut(BaseModel):
    """One Mac's apps counted three ways (#535) — **apps, never findings summed across
    them**: a Mac carrying two vulnerable builds is 2, and each build's own `counts.total`
    stays in its own cell on the Mac's page. The three travel together and there is no shape
    in which they do not: `with_findings` alone is what a Mac whose apps are all outside the
    corpus would read as a clean bill, and `outside_corpus` beside it is what stops that
    (§4a). `on_kev` is a subset of the first, counted the same way."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    with_findings: int
    on_kev: int
    outside_corpus: int


class DeviceListItemOut(DeviceOut):
    """A device as the LIST ships it.

    `vuln_apps` is here rather than on `DeviceOut` so the detail response cannot carry it as
    a null: the Mac's own page computes the same three numbers from the app rows it already
    holds (§4g), and a null there would be a third thing for a reader to interpret. On the
    list it is null in exactly two cases, both rendered as words and never as numbers:
    nothing is answering for this organization, or this Mac has no apps recorded at all.
    """

    attribute_values: list[str | int | bool | float] | None = None
    vuln_apps: DeviceVulnAppsOut | None = None


class DeviceListResponse(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    items: list[DeviceListItemOut]
    total: int
    page: int
    page_size: int
    # The corpus generation the counts above came from, on the response that carries them —
    # the same rule `DeviceDetailOut` and `CatalogListResponse` follow, so a column can never
    # be dated by a corpus the server answered from a different one. `null` is *nothing is
    # answering*, and the list renders no column at all rather than a zero per row (#535).
    corpus_as_of: date | None = None


# --- the observation read (#368) -----------------------------------------------------------

SectionState = Literal["present", "empty", "not_observed", "outside_aperture"]


class ObservedEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    kind: str
    label: str | None
    body: dict


class SectionObservationOut(BaseModel):
    """One wire section as the ledger holds it for this Mac. `state` is always present
    and always says which of the four absences or presences this is — an absent body
    beside it is a statement, never an omission (docs/vulnerabilities.md §4a, applied a
    layer down)."""

    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    name: str
    wrapper: str
    state: SectionState
    body: dict | None = None
    entries: list[ObservedEntryOut] = []
    entry_count: int = 0


class GroupMembershipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    group_id: str
    name: str | None
    smart: bool | None
    # Marked rather than dropped when the group has departed (#181).
    departed_at: datetime | None


class DeviceObservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)

    device_id: int
    subject_id: str
    # False when the ledger has never recorded this Mac; every section then reads
    # `not_observed` or `outside_aperture`, never empty.
    observed: bool
    observed_at: datetime | None
    collected_at: datetime | None
    aperture_digest: str | None
    sections: list[SectionObservationOut]
    groups: list[GroupMembershipOut]
