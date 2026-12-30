from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.core.update_check import UpdateReason


class VersionOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    version: str
    kind: Literal["container", "mac-app"] = "container"
    app_version: str | None = None
    app_build: str | None = None


class UpdateStatusOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    enabled: bool
    current_version: str
    # None is "unknown", and `reason` says which. False means "checked, and this build
    # contains the latest published release". The banner treats None as nothing-to-say,
    # never as an error; Settings > Support's Updates block names the reason (#407).
    update_available: bool | None
    # The commit the latest release's tag points at (#407: a release, no longer main's HEAD).
    latest_sha: str | None
    checked_at: datetime | None
    # The latest published release: its tag and its page — "what changed" (#407). The page is built by the
    # instance from the tag (`update_check.release_page`), never taken from the answer; null for a tag that
    # is not vMAJOR.MINOR.PATCH, and the pages then link the list of releases.
    latest_tag: str | None = None
    release_url: str | None = None
    # Why `update_available` is None: `disabled` (UPDATE_CHECK=false), `managed` (UPDATE_AUTHORITY=mdm: a
    # configuration profile hands LoonInspect.app's updates to the organization, #1115), `dev_build` (no
    # comparable commit in the stamp), `unreachable`, `refused` (403/429, usually the shared
    # rate limit), `no_release` (none published yet), `unknown_commit` (GitHub does not know
    # this build's commit), `not_checked` (no check of this build stored yet, #819). Null
    # whenever the check answered.
    reason: UpdateReason | None = None
    # What the check sends and to whom (#819), so that nobody learns it from a traffic capture.
    provider: Literal["loonsec", "github"] = Field(
        description="Which shape the check asks: `loonsec`, LoonSec's update service, sent one POST of five keys "
        "(`UPDATE_CHECK_URL` unset, or ending `/v1/update`); `github`, any other `UPDATE_CHECK_URL`, a GitHub-shaped "
        "base asked as v1.1.0 asks it, with two GETs and no body."
    )
    provider_host: str | None = Field(
        description="The host the check asks, as the `update check on` line at startup names it; null when "
        "`UPDATE_CHECK_URL` names none it can read. Named while the check is off too: `enabled` and `reason` say whether it asks."
    )
    kind: Literal["container", "mac-app"] = Field(
        description="This instance's `kind`, which the `loonsec` shape sends: `container`, or `mac-app` when "
        "LoonInspect.app sets `INSTANCE_KIND`."
    )
    last_body: dict | None = Field(
        description="The body the last check sent, answered or not, its keys in the order sent, and kept once the check "
        "is turned off; null before the first, and on the `github` shape, which sends none."
    )
    next_body: dict | None = Field(
        description="The body the next check would carry, built now: this instance's `stage`, and as `last` the `day` the "
        "last answered check was given, absent before the first. Null when `reason` is `disabled`, `managed` or "
        "`dev_build`, and on the `github` shape."
    )
    next_check_at: datetime | None = Field(
        description="When the next check is owed. One in the past is owed now and is asked at the scheduler's next look, "
        "within a minute; one that stays in the past means no process runs the scheduler (`SCHEDULER_ENABLED`). Null "
        "when `reason` is `disabled`, `managed` or `dev_build`, which ask nothing, or before the scheduler has made its row."
    )
    notice_pending: bool = Field(
        description="An administrator is still to be told, once, that the check now asks LoonSec and is counted: true on "
        "an instance that held an account when it was updated to this release, until one dismisses it with "
        "`POST /api/system/update-status/dismiss-notice`. The instance's, whatever `enabled` and `provider` say."
    )


class SharingTier(StrEnum):
    off = "off"
    keys = "keys"
    reveal = "reveal"


class ParticipationOut(BaseModel):
    """What the Data sharing page may know about the contribution receipt (#622)."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    enabled: bool
    receipt_present: bool
    # none | contributing | withdrawal_pending | withdrawn | ended
    state: str
    accepted_at: str | None = None
    updates_until: str | None = None
    withdrawal_requested_at: str | None = None
    last_withdrawal_attempt_at: str | None = None
    withdrawn_at: str | None = None
    # The redemption half (#641): when the receipt last fetched the corpus without an
    # upload, and when the next attempt is due. Declared here, or the model drops them.
    last_redeemed_at: str | None = None
    retry_after: str | None = None
    error: str | None = None


class DataSharingOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    tier: SharingTier
    submission_uuid: str
    exclude_globs: list[str]
    # COMMUNITY_SHARING=false wins over the stored tier; the UI shows this as the
    # reason the control is locked rather than silently reporting tier "off".
    env_disabled: bool
    # AI-inference consent (INSPECT-0112): whether any byte may leave the pod for
    # inference. Distinct from the ai_features flag, which only turns the area on.
    ai_inference: bool
    last_exchange_at: datetime | None = None
    last_exchange_outcome: str | None = None
    # Whether that last exchange had to shed its reveals to a 413 (INSPECT-0083). The
    # page says so beside the outcome: "sent" alone would report a degraded day as a
    # whole one, and the share log is the only other place the difference shows.
    last_exchange_reveals_shed: bool = False
    # The same for promoted applications (#793): the last exchange dropped its `promotions`
    # array to a 413, so the names an administrator promoted did not leave that day.
    last_exchange_promotions_shed: bool = False
    # Why that last exchange failed, in the sentence the share-log row carries (#408).
    # Before, the page said "(failed)" and the reason lived only in the NDJSON download.
    last_exchange_error: str | None = None
    # Contribution receipts (#622): presence, dates and the withdrawal's progress, never the
    # receipt itself. Absent capability reads as state "none".
    participation: ParticipationOut | None = None


class ShareLogEntryOut(BaseModel):
    """One share-log row, in the NDJSON download's field names — Send now answers with the
    row its exchange wrote, and the download and the answer are the same record."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)

    occurred_at: datetime
    tier: str
    trigger: str | None
    endpoint: str
    outcome: str
    payload: dict | None
    reveals_shed: bool
    promotions_shed: bool = False
    reveal_requests: list | None
    error: str | None


class SendExchangeIn(BaseModel):
    """The tier and exclusions the administrator confirmed on the page."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    tier: SharingTier
    exclude_globs: list[str]


class SendExchangeOut(BaseModel):
    """Send now's answer: the row it wrote, and the settings as they now read, so the
    page's *Last exchange* line and the row cannot disagree."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    exchange: ShareLogEntryOut
    settings: DataSharingOut


class ExclusionCandidateAppOut(BaseModel):
    """One title no public source on this container knows (#483). `reason` is
    `no_public_source` today — the only one there is — and a client that does not know a
    value shows the row untagged rather than hiding it."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    name: str
    bundle_id: str
    device_count: int
    reason: str


class ExclusionCandidateGroupOut(BaseModel):
    """Unknown titles under one reverse-DNS prefix. `suggestion` is null where the prefix
    earns none — a lone unknown title, or a prefix some title a public source DOES know
    already uses — and `excluded` means a glob in the box already removes them all."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    prefix: str
    suggestion: str | None
    excluded: bool
    app_count: int
    device_count: int
    apps: list[ExclusionCandidateAppOut]


class ExclusionGlobCountOut(BaseModel):
    """What one glob matches, counted with the exchange's own `_excluded` at the grain the
    exchange drops: `app_count` is titles, and one bundle ID under two display names is two
    of them. `source` is `typed` (in the box) or `suggested` (proposed here, nothing saved).
    `case_misses` are bundle IDs it would match if either side were lower-cased — the quiet
    ones — listed to a handful, with `more_case_misses` for the rest rather than silence."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    glob: str
    source: str
    app_count: int
    device_count: int
    case_misses: list[str]
    more_case_misses: int


class ExclusionCandidatesOut(BaseModel):
    """`more_groups` is what the screenful left out and `more_globs` what the ceiling did not
    count, so neither a truncated list nor an uncounted pattern can read as the whole answer.
    The two title counts are what "unknown" was decided against: with no catalog synced only
    the library can make a title known, and the page names the missing source rather than
    calling the whole fleet public."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    groups: list[ExclusionCandidateGroupOut]
    more_groups: int
    globs: list[ExclusionGlobCountOut]
    more_globs: int
    catalog_titles: int
    library_titles: int


class DataSharingUpdate(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    tier: SharingTier | None = None
    exclude_globs: list[str] | None = None
    ai_inference: bool | None = None


class StorageTableOut(BaseModel):
    """One table: what it takes on disk, roughly how many rows, and the clock it is on (#786)."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    table: str
    # "record" is the fleet's history, kept for ever unless a setting says otherwise;
    # "machinery" is what the product prunes on its own.
    area: Literal["record", "machinery"]
    # pg_total_relation_size: heap, indexes and TOAST, in bytes. Physical and instance-wide.
    bytes: int
    # The planner's estimate since the last VACUUM or ANALYZE — never a COUNT(*).
    rows_estimate: int
    # False when the table is not in this database (an image older than the table).
    present: bool
    # None is "for ever". With a setting, the number is the value in force right now.
    retention_days: int | None
    setting: str | None


class StorageOut(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    database_bytes: int
    measured_at: datetime
    tables: list[StorageTableOut]
