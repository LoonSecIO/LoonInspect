"""Every table LoonInspect has, as SQLAlchemy models on one declarative Base.

The declarative half of the database and nothing else: columns, constraints, indexes and
relationships, no queries and no rules about when a row may change. What this file says is not
what a database has — `backend/migrations/versions` is the DDL of record, and `migrations/env.py`
imports this module only so autogenerate has a `Base.metadata` to compare against. The engine,
the session, the tenant binding and the row-level security those rest on are app.core.database;
the shapes the API and the wire speak are app.schemas, deliberately separate models rather than
these ones serialized.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.crypto import EncryptedString
from app.core.database import Base
from app.core.tenancy import TENANT_GUC
from app.core.uuid7 import uuid7


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid.uuid4())


def tenant_id_column(**kwargs) -> Mapped[uuid.UUID]:
    """The owning tenant, on every table that holds customer data.

    Never written by application code, and deliberately given no Python-side default:
    the column default reads the per-transaction `looninspect.tenant_id` GUC that
    app.core.database binds from the request or job context, and each table's RLS
    policy re-checks the result on write. A tenant the database stamps from the
    session it was bound to cannot be forgotten at a call site, cannot be overridden
    by a request body, and does not need threading through a service signature — which
    is what makes "injected via context object, never inferred" hold all the way down
    to storage rather than only at the API edge.
    """
    return mapped_column(
        Uuid,
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        server_default=text(f"current_setting('{TENANT_GUC}')::uuid"),
        **kwargs,
    )


class Tenant(Base):
    """An isolation boundary. Two exist from install time — a management-only root and
    one operational child — and everything else in this file belongs to one of them.

    Outside its own tenancy: this is the table that says which tenants exist, so
    scoping it to the tenant asking would make it unreadable. Nothing here is customer
    data; the rows are created at bootstrap and read to resolve a name.
    """

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))

    # root | operational. Kept as data rather than inferred from the id so a second
    # operational tenant is a row insert, not a code change.
    kind: Mapped[str] = mapped_column(String(16), default="operational", index=True)

    # off | admins | everyone (#653): who must enrol a second factor. The policy endpoint
    # and its enforcement follow; `off` is the only value written today.
    mfa_required: Mapped[str] = mapped_column(String(16), default="off", server_default="off")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class MdmConnection(Base):
    __tablename__ = "mdm_connections"
    # Per-tenant rather than global: two tenants both calling their connection
    # "Production" is the normal case, not a conflict.
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_mdm_connection_tenant_name"),
        CheckConstraint(
            "token_cache_mode IN ('no_cache', 'cache_and_hold', 'perpetual')",
            name="ck_mdm_connections_token_cache_mode",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    base_url: Mapped[str] = mapped_column(String(512))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # When an operator retired it: not read again, its credentials removed, and its Macs out of the fleet with their
    # history kept (`app.observations.departure.gone_for_good`). Always inactive too. New credentials clear it.
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Provider-specific auth (Jamf's client_id/client_secret, SimpleMDM's api_key, etc.) —
    # shape is defined per-provider in app.mdm.credentials, stored as one JSON blob so
    # adding a new provider's auth fields never requires a schema migration.
    credentials_encrypted: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)
    webhook_secret_encrypted: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)

    patch_management_provider: Mapped[str] = mapped_column(String(16), default="none")
    loonsecio_license_key_encrypted: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)
    loonsecio_data_sharing_enabled: Mapped[bool] = mapped_column(Boolean, default=False)

    user_agent_override: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Per-kind outcome from the Jamf group catalog; old connections have no evidence yet.
    group_catalog_status: Mapped[dict[str, str] | None] = mapped_column(JSONB, nullable=True)

    # Devices per computers-inventory page, defined as the page size *at full
    # sections* — the worst case this connection's collections can ask for, since
    # sections are per collection (#27). Null means the default
    # (app.mdm.jamf.client.DEFAULT_SWEEP_PAGE_SIZE); the limiter is sections, not the
    # API, so an admin fetching many sections turns this down and a narrow collection
    # may override upward (#73).
    sweep_page_size: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # What this connection keeps of its Jamf Pro sign-in between runs (#412): no_cache,
    # cache_and_hold (the default — the token and a pooled connection, reused while the
    # token is live) or perpetual (the same, renewed before it expires). The three and
    # what each costs Jamf live in app.mdm.jamf.sign_in.
    token_cache_mode: Mapped[str] = mapped_column(String(16), default="cache_and_hold", server_default="cache_and_hold")

    # What LoonInspect uses this connection for. Devices/Users are CRUD (LoonInspect
    # creates/updates/deletes its own records from the synced data); callback Webhooks
    # and Jamf Pro (patch reporting) are read-only. Devices defaults on since that's the
    # common case; everything else is opt-in.
    capability_devices: Mapped[bool] = mapped_column(Boolean, default=True)
    capability_users: Mapped[bool] = mapped_column(Boolean, default=False)
    capability_webhooks: Mapped[bool] = mapped_column(Boolean, default=False)
    capability_jamf_pro: Mapped[bool] = mapped_column(Boolean, default=False)

    last_successful_auth_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    credentials_rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # app.mdm.credentials.credential_fingerprint: twelve hex characters of SHA-256 over
    # the secret, never the secret's own characters (#316). Null until a secret is saved
    # under this scheme — the migration cleared the plaintext prefixes it replaced.
    credentials_fingerprint: Mapped[str | None] = mapped_column(String(12), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    # passive_deletes, so deleting a connection never quietly nullifies
    # `devices.mdm_connection_id`. The ORM's default is to load the collection and set
    # the key to NULL, which left the whole fleet alive and attached to nothing: still
    # listed by /api/devices, but outside every `devices.*` posture key, since those
    # count device rows joined to a live connection (#185). The route deletes the fleet
    # explicitly (app.api.connections.delete_connection); with the nullify gone, a
    # device row this misses raises the foreign key instead of being orphaned, which is
    # a loud failure rather than a silent, permanent one.
    devices: Mapped[list[Device]] = relationship(back_populates="connection", passive_deletes=True)


class Device(Base):
    __tablename__ = "devices"
    # Jamf Pro numbers computers and mobile devices in separate sequences that both start
    # at 1, so the external id names a device only together with its platform (#233).
    __table_args__ = (
        UniqueConstraint("mdm_connection_id", "platform", "external_id", name="uq_device_connection_platform_external_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int | None] = mapped_column(ForeignKey("mdm_connections.id"), index=True)
    mdm_provider: Mapped[str] = mapped_column(String(32), index=True)
    external_id: Mapped[str] = mapped_column(String(255), index=True)
    # The content-key OS spelling — `macos`, `ios`, `ipados`, `tvos`, `visionos`
    # (docs/mobile-devices.md §2) — never the sourcetype segment's `mac`. Stamped by the
    # client that read the device (`JamfClient` declares `macos`), defaulted here only so
    # a row constructed without one, in a test, is the Mac it always was. Migration
    # b3c9e7d1a5f2.
    platform: Mapped[str] = mapped_column(String(16), default="macos", server_default="macos")
    serial_number: Mapped[str] = mapped_column(String(64))
    hostname: Mapped[str] = mapped_column(String(255))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    last_check_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_inventory_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    managed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    supervised: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # What the v1 `os` and `hw` content keys hash beside the version (#481,
    # docs/data-sharing.md): the exact build, the model identifier and the processor
    # architecture. Written per section, like every other scalar on this row — the build
    # under `operating_system`, the other two under `hardware` — so a narrowly scoped read
    # never blanks a column it did not look at (#98). Nullable and un-backfilled: a device
    # stamps them on its next inventory read, because they are facts about the Mac and not
    # about anything this database already holds. Migration c6e1b9d3a742.
    os_build: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_identifier: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cpu_arch: Mapped[str | None] = mapped_column(String(32), nullable=True)
    site: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Jamf hands the device the department and the building as opaque ids and keeps the
    # names in two catalogs of its own, so the ids are what a device carries. Storing
    # them rather than names is also the rule the ledger follows (docs/jamf-observations.md
    # §2.2): a rename is not a change to any Mac. `jamf_org_units` turns them into names
    # at read time.
    building_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    department_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The finding ledger's "this Mac has been reconciled at least once" (#590), stamped once and never
    # rewritten, because a Mac reconciled and found clean has no rows to say so (e1c7a4d9b520). The
    # pod's own clock at that first check (#646), not the observation's: the finding rows carry the
    # Mac's inventory time, this column carries when the pod looked.
    findings_reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    connection: Mapped[MdmConnection | None] = relationship(back_populates="devices")
    # Both in the order they were first reported. Postgres gives no order unless asked, and what it gives
    # moves with an update or with fresh table statistics, so one Mac could read differently twice in a row.
    apps: Mapped[list[InstalledApp]] = relationship(
        back_populates="device", cascade="all, delete-orphan", order_by="InstalledApp.id"
    )
    extension_attributes: Mapped[list[DeviceExtensionAttribute]] = relationship(
        back_populates="device", cascade="all, delete-orphan", order_by="DeviceExtensionAttribute.id"
    )


class DeviceExtensionAttribute(Base):
    """An extension attribute as the device last reported it — current state, brought up
    to date by diff on every read that covers the EA section (process_sync, #142): a row
    is written only when its definition's value, name, source or enabled flag moved.

    Keyed by Jamf's definition id with the name as a label (#197), so a rename in Jamf
    replaces the label and never the row's identity — the same identity the observation
    contract hashes and the change log pairs on. `values` is the whole list: one row per
    definition, never one per value, so an EA the device has not answered is still a
    row (an empty list) rather than an absence. `source` is the inventory-display
    section the value was found under, carried for the API and the wire and never for
    identity. The column name `values` is SQL-reserved; SQLAlchemy quotes it, and in
    psql it is `"values"`. Migration d7e3b9c5a1f4.
    """

    __tablename__ = "device_extension_attributes"
    __table_args__ = (
        UniqueConstraint("device_id", "definition_id", name="uq_device_extension_attribute_definition"),
        # Containment (`@>`) for the `ea=<id or name>:<value>` filter: a multi-value EA
        # matches on any of its elements, which a scalar column could not express.
        Index("ix_device_extension_attributes_values", "values", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    definition_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    values: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    source: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    device: Mapped[Device] = relationship(back_populates="extension_attributes")


class InstalledApp(Base):
    __tablename__ = "installed_apps"

    __table_args__ = (
        # Match tenant RLS and device lookups together. Separate indexes can rebuild
        # the whole tenant bitmap per device when planner row estimates are low (#621).
        Index("ix_installed_apps_tenant_device", "tenant_id", "device_id"),
        # `GET /api/devices?vuln=` asks which Macs carry a finding (#535) — a semi-join over
        # the largest table in the schema. The key is the gate `vuln_answer.served` applies,
        # `ix_app_catalog_vuln_served`'s sibling one grain down, with `device_id` leading
        # because that is what the semi-join returns and what the page's rollup groups by.
        # The counts stay out of the predicate for #529's measured reason, re-measured here:
        # `((vuln_counts->>'total')::int)` is evaluated on every write, so a stored answer
        # that will not parse stops being writable at all. The reader guards the cast
        # instead (`vuln_answer.counted`); the migration carries the whole argument.
        Index(
            "ix_installed_apps_vuln_served",
            "device_id",
            "vuln_signature",
            postgresql_where=text("vuln_assessment = 'covered'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column()
    # device_id is the primary access path to this table — `process_sync` reads one
    # device's apps twice per device — and it is the largest table in the schema at
    # ~100 rows per device. Without the index that read is a parallel seq scan over
    # every row in the tenant.
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    bundle_id: Mapped[str] = mapped_column(String(255), index=True)
    version: Mapped[str] = mapped_column(String(64))
    short_version: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # md5(name:bundle_id) — the application, independent of version. Indexed because
    # it's the grouping key behind the Applications page's per-app device counts.
    app_hash: Mapped[str] = mapped_column(String(32), index=True)

    # md5(name:bundle_id:version[:short_version]) — a specific build. Internal only:
    # inventory deltas are computed on it (a version change is a change). Its former
    # wire role belongs to key_full below.
    version_hash: Mapped[str] = mapped_column(String(32), index=True)

    # v1 canonical content keys (app.core.content_keys) — the wire vocabulary for
    # community data sharing and feed lookups (docs/data-sharing.md). Materialized
    # because they are recomputed never and joined on daily: "v1:" + 64 hex chars.
    key_title: Mapped[str] = mapped_column(String(67), index=True)
    key_full: Mapped[str] = mapped_column(String(67), index=True)
    # The build without its name (#245) — the corpus's rename-proof prevalence key.
    # Nullable where the other two are not, for two reasons that both stay true: an app
    # with no bundle identifier has no bundle identity to hash (`app_bundle_key` answers
    # None rather than minting the one digest every nameless app would share), and the
    # column was added with no backfill, so a row written before that migration carries
    # NULL until an ingest restamps it — `process_sync` stamps the rows it keeps as well
    # as the rows it inserts, which is the whole reason the migration can skip the
    # backfill. Indexed per the issue's "Done when" and like its two siblings; be plain
    # about what that buys today, which is nothing: no query in this container filters or
    # joins on the column — the exchange aggregate reads it with `max()` inside a group
    # keyed on `key_full` — so the index is carried for the corpus-side joins the key is
    # being minted ahead of, at the price of one more index on the largest table here.
    key_bundle: Mapped[str | None] = mapped_column(String(67), index=True, nullable=True)

    is_compliant: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    patch_available: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    patch_available_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_patch_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The Jamf Patch answer for this build, derived at device process from the catalog
    # (app.mdm.patch.matching): the titles it belongs to, the rolling title's state and latest
    # version, and whether Jamf has listed this version. One row per (build, title) in
    # app_catalog_title_matches carries the detail; is_compliant / patch_available /
    # patch_available_since above are the same answer folded into the older columns.
    # patch_available_since is Jamf's date of the earliest listed version newer than the
    # installed one (#68's clock, ruled 2026-09-02) and is unbounded on purpose: a surface leads
    # with that date and releases_missed, never with a day count.
    # none_as_null: "no titles" is SQL NULL, not a JSON null, so `IS NULL` means what it says.
    jamf_title_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    patch_state: Mapped[str | None] = mapped_column(String(16), nullable=True)  # latest | behind | ahead | unknown
    this_version_seen: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    latest_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    releases_missed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # WHICH matched title the scalar columns above are about (#311). The summary folds three
    # ways — `is_compliant` / `this_version_seen` / `ea_assumed` are `any()` over every match,
    # `patch_state` / `latest_version` / `latest_released_at` are the reference title's, and
    # `patch_available_since` / `releases_missed` are the sentence title's — and on a
    # multi-title app the last two groups are routinely different titles (Wireshark 4.2.0:
    # 4.6.8 from the rolling title, 14 missed from the 4.2 line). Neither id is derivable from
    # this row, which is why they are stored rather than computed at read.
    reference_title_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sentence_title_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # TRUE when any matched title needed an extension attribute this device does not carry, which
    # the matcher resolves TRUE as Jamf's scoping device (2026-08-22) and records per title as
    # `basis = ea_assumed`. Folded here so the wire can say it (#311): before that the assumption
    # was visible only in app_catalog_title_matches, and a reader of a Splunk event could not tell
    # a fully-evaluated match from an assumed one — the outcome `basis` exists to prevent.
    ea_assumed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # The vulnerability answer for this build, copied from `app_catalog` by the same
    # `copy_answer` that copies the Jamf Patch answer (#381). A copy, never a derivation:
    # the join runs once per DISTINCT build at judge time, and a device page rendering 250
    # apps reads columns rather than asking a corpus 250 questions.
    # `vuln_assessment` is `covered` or NULL, and NULL is `unknown_app` — the epoch this
    # answer came from held no row for this build, which §4f says is never a clean bill.
    # The four aggregate columns are present exactly when it is `covered`, in the shape
    # `vuln_library_rows` publishes them.
    vuln_assessment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    vuln_counts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_oldest_published: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_ids_truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # The same answer for the build this one would BECOME (#482), copied with the rest.
    # `vuln_target_version` is the judge's own record of which version it answered about,
    # so NULL there is *not yet judged for a target* and never *the target is clean*; a
    # NULL assessment beside a version is ruling R-D one row out — `unknown_app`.
    vuln_target_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vuln_target_assessment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    vuln_target_counts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_target_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_target_ids_truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # WHICH epoch answered. Compared for equality against the epoch this process has
    # loaded, and never ordered: an answer from an epoch that is no longer the one
    # answering reads `unknown_app` until the next judge pass rewrites it, because
    # `corpusAsOf` names the loaded epoch and a count from a different one under that
    # stamp is the silent staleness §4 exists to prevent.
    vuln_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)

    device: Mapped[Device] = relationship(back_populates="apps")


class MdmSyncState(Base):
    __tablename__ = "mdm_sync_state"

    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id"), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="idle")
    device_count: Mapped[int] = mapped_column(Integer, default=0)


class JamfOrgUnit(Base):
    """One Jamf department or building — its id, and the name it currently has.

    Jamf Pro's inventory says a Mac is in department 7; the name lives in
    `/v1/departments`, which no device record ever quotes. This is that lookup, one row
    per object per connection, refreshed by two small catalog reads that ride along with
    every sweep and every catalog refresh. Read once per request and joined in Python
    rather than per device row — the same cache-don't-calculate discipline as
    `app_catalog`, on a table of tens of rows.

    Nothing here is an observation: a name is a label, and renaming a department changes
    nothing about any Mac (docs/jamf-observations.md §2.2). The table can be dropped and
    rebuilt from Jamf without touching a single span, and it holds no history — the
    device row and the ledger hold the id, which is what actually moved when a Mac
    changed departments.

    Deleted with its connection: a name lookup for credentials that no longer exist
    resolves nothing.
    """

    __tablename__ = "jamf_org_units"
    __table_args__ = (
        UniqueConstraint("mdm_connection_id", "kind", "external_id", name="uq_jamf_org_unit"),
        Index("ix_jamf_org_units_name", "tenant_id", "kind", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # department | building
    external_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JamfPatchTitle(Base):
    """A cached title from Jamf's public patch definition catalog (jamf-patch.jamfcloud.com),
    refreshed hourly. Global — not tied to any one MdmConnection since the catalog itself
    carries no tenant credentials or scoping."""

    __tablename__ = "jamf_patch_titles"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    app_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Where `app_name` came from (#385): `jamf` is Jamf's own top-level `appName`; `kill_apps` is
    # the name its patches gave for the title's bundle ID, which is how the 513 titles Jamf leaves
    # unnamed ("Wireshark 4.2") get the name a Mac reports; `unnamed` is a decision too — nothing
    # names an app for this title, so its rows carry no content keys. NULL is a row written before
    # the rule existed, and is what makes the sync read it once more (`_needs_refresh`).
    app_name_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # How Jamf detects this title on a Mac (#386): `inventory` — a recon test on the bundle ID or
    # the application title — or `extension_attribute`, where every test is an EA and the EA is
    # the detection rather than a scoping device. NULL is the third answer and not an absence: a
    # device-level ("Apple macOS …") or version-only title detects no application at all. The
    # published copy of `requirements.detection_for(requirements)`, written by the sync from the
    # same definition and re-derived rather than read by the matcher; a column so an operator can
    # filter on it (docs/jamf-patch-matching.md §4a) without unpacking JSONB per row.
    detection: Mapped[str | None] = mapped_column(String(24), nullable=True)
    bundle_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    current_version: Mapped[str] = mapped_column(String(64))
    last_modified: Mapped[str] = mapped_column(String(64))
    # JSONB, not JSON. `requirements` carries the Jamf Patch matching criteria and
    # matching against it is a query — bundle_id above only narrows the candidates.
    # JSON would store the raw text and force every row to be parsed per predicate;
    # JSONB is parsed once on write and is the only one of the two that can be
    # indexed. `patches` follows it because nothing here depends on key order or
    # whitespace being preserved, which is the sole reason to prefer JSON.
    patches: Mapped[list] = mapped_column(JSONB, default=list)
    requirements: Mapped[list] = mapped_column(JSONB, default=list)
    # The extension-attribute definitions the title ships, key + displayName only (the script
    # is not kept): a requirement names the key, Jamf Pro creates the attribute under the display
    # name. Null marks a row fetched before the column existed; the next sync re-fetches it.
    extension_attributes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AppCatalogEntry(Base):
    """The tenant app catalog: one row per distinct (name, bundle ID, version[, short version])
    the fleet has shown — keyed by the same `version_hash` every installed app carries — with
    when it was first and last seen on any device, and Jamf's answer for it (which titles, is it
    the latest, has Jamf seen this version, when was it released). Rows are written at device
    process and judged against the patch catalog at first sight and after every catalog sync
    (`evaluated_signature` says which catalog). Devices reach their answer through
    `installed_apps.version_hash`; the columns of the same name on `installed_apps` are copies.
    """

    __tablename__ = "app_catalog"
    __table_args__ = (
        # Beside the hash, not inside it: a universal app has the same name, bundle id and
        # version on a Mac and an iPad, and the two are judged differently — Jamf Patch is
        # macOS-only (#236).
        UniqueConstraint("tenant_id", "platform", "version_hash", name="uq_app_catalog_platform_version"),
        Index("ix_app_catalog_app", "tenant_id", "app_hash"),
        Index("ix_app_catalog_last_seen", "tenant_id", "last_seen_at"),
        # `GET /api/catalog?vuln=` (#529): keyed on the gate `vuln_answer.served` applies and
        # deliberately not on the counts, for the reason migration a7c21e9f4b83 gives.
        Index("ix_app_catalog_vuln_served", "tenant_id", "vuln_signature", postgresql_where=text("vuln_assessment = 'covered'")),
        # `GET /api/vulnerabilities/{vulnID}` asks `vuln_ids @> '["CVE-…"]'` (#533). Containment is
        # all this index serves, hence `jsonb_path_ops`. Migration b8d4f1a6c2e7.
        Index("ix_app_catalog_vuln_ids", "vuln_ids", postgresql_using="gin", postgresql_ops={"vuln_ids": "jsonb_path_ops"}),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    name: Mapped[str] = mapped_column(String(255))
    bundle_id: Mapped[str] = mapped_column(String(255))
    version: Mapped[str] = mapped_column(String(64))
    short_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    app_hash: Mapped[str] = mapped_column(String(32))
    version_hash: Mapped[str] = mapped_column(String(32))
    # The platform of the devices that showed this row — `devices.platform`'s spelling —
    # and what the row is judged as (#236). Migration c7d2f9a4b6e1.
    platform: Mapped[str] = mapped_column(String(16), default="macos", server_default="macos")
    key_title: Mapped[str] = mapped_column(String(67))
    key_full: Mapped[str] = mapped_column(String(67), index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    jamf_title_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    patch_state: Mapped[str | None] = mapped_column(String(16), nullable=True)  # latest | behind | ahead | unknown
    is_latest: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    patch_available: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    patch_available_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    this_version_seen: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    latest_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Listed versions newer than the installed one on the title that supplies
    # patch_available_since — the two halves of one sentence (#68); null unless a patch is
    # available.
    releases_missed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The fold of `basis` across the row's matches (#311); see InstalledApp.ea_assumed.
    ea_assumed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Which title the scalar columns are about (#311); see InstalledApp.reference_title_id.
    reference_title_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sentence_title_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Jamf's release date of the installed version itself.
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evaluated_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # --- the vulnerability answer, judged here and copied onto installed_apps (#381) ---
    #
    # The local join, stored: one pass over DISTINCT builds joins `key_full` to the loaded
    # epoch's `vuln_library_rows`, and every device carrying the build reads the copy. A
    # row in the library is the ONLY thing that means "assessed", so a build with no row
    # leaves `vuln_assessment` NULL and reads `unknown_app` — never `covered` with zeroes
    # (docs/vulnerabilities.md §4a, §4f).
    #
    # `vuln_signature` is the second half of "what was this row judged against":
    # `evaluated_signature` names the Jamf catalog, this names the corpus epoch, and the
    # row is re-judged when EITHER moves. It is a companion column rather than a longer
    # `evaluated_signature` because it has to travel with the answer onto `installed_apps`,
    # where there is no `evaluated_signature` to carry it.
    vuln_assessment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    vuln_counts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_oldest_published: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_ids_truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    vuln_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vuln_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # --- and the same answer for the build this one would become (#482) ---
    #
    # `vuln_target_key` is `app_full_key(name, bundle_id, latest_version, None)`: this
    # build's own identity with the patch answer's version in the version slot, so it needs
    # no catalog key and #385's unnamed titles never reach it. Joined against the same
    # primary key, in the same statement, as a second outer join.
    #
    # **Two clocks again,** and this pair is where they are visible. The key moves on the
    # JAMF clock (`_apply_summary`), the answer on the CORPUS clock (`judge_vuln`), so a row
    # can hold a `latest_version` the corpus clock has never been asked about — every row
    # does, between this column's migration and the next catalog sync. `vuln_target_version`
    # is therefore NOT a copy of `latest_version`: it is the judge's record of which release
    # it looked up, written only where the key it joined on exists, and that is the only
    # honest way to tell a row no lookup has happened for (NULL — nothing renders) from one
    # whose target the epoch holds no row for (a version with a NULL assessment, ruling R-D
    # one row out: `unknown_app`). The key is NOT copied onto `installed_apps`; a key is a
    # judge input, not an answer.
    vuln_target_key: Mapped[str | None] = mapped_column(String(67), nullable=True)
    vuln_target_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vuln_target_assessment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    vuln_target_counts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_target_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_target_ids_truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class AppCatalogTitleMatch(Base):
    """One catalog row matched to one Jamf Patch title, with the version answers — replaced
    wholesale each time the row is judged. `basis` is `requirements` (every criterion evaluated
    and met) or `ea_assumed` (an extension attribute was resolved TRUE — Jamf's scoping device,
    not a fact about the app). `state` is latest | behind | ahead | unknown.
    """

    __tablename__ = "app_catalog_title_matches"
    __table_args__ = (
        UniqueConstraint("app_catalog_id", "title_id", name="uq_app_catalog_title_match"),
        Index("ix_app_catalog_title_matches_title", "tenant_id", "title_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    app_catalog_id: Mapped[int] = mapped_column(ForeignKey("app_catalog.id", ondelete="CASCADE"), index=True)
    title_id: Mapped[str] = mapped_column(ForeignKey("jamf_patch_titles.id", ondelete="CASCADE"))
    basis: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    version_known: Mapped[bool] = mapped_column(Boolean)
    on_latest: Mapped[bool] = mapped_column(Boolean)
    installed_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    installed_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latest_version: Mapped[str] = mapped_column(String(64))
    latest_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_newer_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Listed versions newer than the installed one; 0 on latest and ahead (#68). Computed at
    # judge time per (build, title), never per device — the posture tape and the laggard
    # surfaces read it here.
    releases_missed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # Each named title's target, judged with the parent build (#526).
    vuln_target_key: Mapped[str | None] = mapped_column(String(67), nullable=True)
    vuln_target_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vuln_target_assessment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    vuln_target_counts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_target_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    vuln_target_ids_truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class AppCatalogVersion(Base):
    """Jamf's side of the catalog as a local lookup: one row per title x bundle ID x listed
    version, with the hashes LoonInspect stamps on installed apps precomputed where Jamf names
    the app (`appName`). Global, like `jamf_patch_titles`; rebuilt after each catalog sync.
    """

    __tablename__ = "app_catalog_versions"
    __table_args__ = (Index("ix_app_catalog_versions_bundle_version", "bundle_id", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title_id: Mapped[str] = mapped_column(ForeignKey("jamf_patch_titles.id", ondelete="CASCADE"), index=True)
    title_name: Mapped[str] = mapped_column(String(255))
    publisher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    app_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bundle_id: Mapped[str] = mapped_column(String(255))
    version: Mapped[str] = mapped_column(String(64))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=False)
    app_hash: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    version_hash: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    key_title: Mapped[str | None] = mapped_column(String(67), nullable=True)
    key_full: Mapped[str | None] = mapped_column(String(67), nullable=True, index=True)


class VulnLibraryEpoch(Base):
    """Which corpus epoch this container holds — one row, or none (#248).

    Global, like `jamf_patch_titles` and `app_catalog_versions`: the corpus is published
    to every consenting container, carries no customer data, and is joined to the fleet
    only by a content key the fleet already computes. Outside row-level security for the
    same reason those two are.

    The row is written **last** when an epoch is imported, and the whole import is one
    transaction, so this row and the rows below can never describe different epochs. It is
    what `corpusAsOf` is read from, and what tells the next exchange whether the published
    signature has moved.
    """

    __tablename__ = "vuln_library_epoch"
    __table_args__ = (CheckConstraint("id = 1", name="ck_vuln_library_epoch_single_row"),)

    # One row, enforced by the database rather than by convention (a `id = 1` check): two
    # epochs loaded at once is the state where "which one answered?" has no answer.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    epoch_id: Mapped[str] = mapped_column(String(32))
    # sha256 of the epoch's manifest.json. Compared for equality and nothing else — a
    # rollback moves the pointer to a LOWER epoch id and must still be imported.
    signature: Mapped[str] = mapped_column(String(64))
    # The epoch's own claim date, whose date part is the wire's `corpusAsOf`.
    asof: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    title_count: Mapped[int] = mapped_column(Integer, default=0)


class PatchPolicyDoc(Base):
    """A copy of LoonSec's patch-policy reference document this container holds (#614).

    Global, like `vuln_library_epoch`: one document for every app LoonSec references, the same
    for every consenting container, with no customer data in it, so it sits outside row-level
    security. Which organization may read it is the tier gate in `app.core.patch_policy_feed`,
    as it is for the corpus.

    The last two copies are kept — the current one and the one before it — so a document that
    turns out wrong can be compared with its predecessor; `current` marks the one that answers,
    and a partial unique index holds that there is at most one. A copy is written only after
    every check in `app.core.patch_policy_feed.read_document` passed.
    """

    __tablename__ = "patch_policy_docs"
    __table_args__ = (Index("uq_patch_policy_docs_current", "current", unique=True, postgresql_where=text("current")),)

    # sha256 of the document's canonical body without `doc_id`, which the document also states.
    # Equality is the only operation, as for the corpus signature: the exchange names it as the
    # link's `signature`, and an unmoved one downloads nothing.
    doc_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    schema: Mapped[int] = mapped_column(Integer)
    algorithm: Mapped[str] = mapped_column(String(64))
    # The document's own `as_of`: the NVD state hour it describes.
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # sha256 of the bytes as they arrived (the gzip file the link served, or the file read).
    sha256: Mapped[str] = mapped_column(String(64))
    # The document, gzip-compressed JSON, exactly as it arrived when it arrived compressed.
    body_gz: Mapped[bytes] = mapped_column(LargeBinary)
    current: Mapped[bool] = mapped_column(Boolean, default=False)


class PatchPolicyFeedState(Base):
    """What the last attempt to receive LoonSec's patch-policy document found: one row (#614).

    Written on every exchange that answered and on every read of `PATCH_POLICY_FEED_FILE` that
    found a change, whatever it found, so the feed's state on the page is the last attempt's and
    never a guess. An exchange that failed outright writes nothing here: the share log already
    says so, and the page's sentence for an instance that never received a document points there.
    """

    __tablename__ = "patch_policy_feed_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_patch_policy_feed_state_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # `exchange` or `file`: where the attempt looked.
    source: Mapped[str] = mapped_column(String(16))
    # `app.core.patch_policy_feed`'s word for what it found: stored, unchanged, not_published,
    # algorithm_unknown, download_failed or invalid.
    outcome: Mapped[str] = mapped_column(String(32))
    # The link's host (an object store, not the exchange's host), or the file's path.
    host: Mapped[str | None] = mapped_column(Text, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The reason, in the operator's words, when the outcome is not stored or unchanged.
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When LoonSec's publisher last finished a build, as the exchange's entry said (`built_at`):
    # written with `stored` and `unchanged`, NULL when the entry did not say or the attempt failed.
    # The page's `stale` is judged from the copy's `as_of` alone; this only names its cause.
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FleetMaintainedApp(Base):
    """One Mac title from Fleet's maintained-apps catalogue (#794), read from its repository.

    Global, like `jamf_patch_titles`: a public catalogue with no customer data in it, joined to
    a fleet only by a bundle identifier the fleet already reports, so it sits outside row-level
    security. Only what a manifest says about the title is kept: its name, its bundle
    identifier and its current version. The installer address, the scripts and the queries a
    manifest also carries are never stored (docs/fleet-catalog.md).
    """

    __tablename__ = "fleet_maintained_apps"

    # The directory a title's manifest lives in (`1password` for `1password/darwin.json`).
    slug: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    # Fleet's `unique_identifier`, which for a Mac title is the bundle identifier. Indexed: it
    # is the join to `installed_apps.bundle_id`.
    bundle_id: Mapped[str] = mapped_column(String(255), index=True)
    latest_version: Mapped[str] = mapped_column(String(64))
    # The version before the last move this container saw, and when it saw the move. Both NULL
    # until the version moves under this container's eyes: the first reading is not a move.
    previous_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # The manifest's git blob sha, compared for equality with the tree's: the same sha is the
    # same file, which is how a check reads only the manifests that changed.
    manifest_sha: Mapped[str] = mapped_column(String(40))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # The version history read from Fleet's commits (#838, `app.core.fleet_history`): when
    # this container last read it (NULL: never), the oldest and newest change the reads reached, whether
    # they reached the title's first change, and a sentence when the last read left something
    # undated or could not be read. The versions themselves are `fleet_app_versions`.
    history_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    history_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The newest change the reads reached and its date: where a re-read after a move starts.
    history_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    history_last_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    history_complete: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    history_detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class FleetAppVersion(Base):
    """One version of a Fleet title, and when Fleet's catalog first carried it (#838).

    Read from Fleet's repository: `seen_at` is the date GitHub records for the first commit
    whose manifest carried the version, and `commit_sha` is that commit. A version is dated
    only where the commits show its arrival: replacing another version, or the title's first
    change in Fleet's history (docs/fleet-catalog.md). These are Fleet's dates, not a vendor's.
    Global like the titles, and removed with its title.
    """

    __tablename__ = "fleet_app_versions"

    slug: Mapped[str] = mapped_column(ForeignKey("fleet_maintained_apps.slug", ondelete="CASCADE"), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    commit_sha: Mapped[str] = mapped_column(String(40))
    # The version the manifest carried at the change before: the one this replaced. NULL at
    # the title's first change, and where the manifest had been missing.
    previous_version: Mapped[str | None] = mapped_column(String(64), nullable=True)


class FleetCatalogState(Base):
    """What the last check of Fleet's catalogue found: one row, or none before the first (#794).

    `tree_sha` identifies the listing most recently reconciled, including listings with skipped
    titles. A check that partially updates held titles clears the SHA so the next check reconciles
    the mixed rows. `snapshot_status` describes the held rows independently of the latest attempt.
    """

    __tablename__ = "fleet_catalog_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_fleet_catalog_state_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    tree_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    snapshot_status: Mapped[str] = mapped_column(String(16), default="unread", server_default="unread")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the titles held here last changed, which is not when GitHub was last asked.
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # `app.core.fleet_catalog`'s outcome word for the last check, and its sentence.
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    app_count: Mapped[int] = mapped_column(Integer, default=0)
    # The last version history read (#838): when, `app.core.fleet_history`'s outcome word
    # (`waiting` when it is leaving GitHub's allowance alone until the hour resets), and its
    # sentence.
    history_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    history_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    history_detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class UpdateCheckState(Base):
    """The update check's next moment and last answer: one row (#819; its migration, e819a4c2f6b3, names each column)."""

    __tablename__ = "update_check_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_update_check_state_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    next_check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checked_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    update_available: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    latest_tag: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_sent: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    notice_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class VulnLibraryRow(Base):
    """One assessed build of the loaded epoch, keyed by the content key both sides hash.

    `key_full` is `app.full(name, bundleId, shortVersion, None)` — the same key
    `installed_apps` and `app_catalog` carry (docs/vulnerabilities.md §4f), which is what
    makes the join a local lookup rather than a question for a server.

    **A row is the only thing that means "assessed".** A build with no active findings is
    a row with an empty `ids` and zero counts; a build nobody assessed has no row at all.
    The aggregates are stored as the epoch computed them — `counts` uncapped, `ids` capped
    — because recounting a capped list under-reports (docs/vulnerabilities.md §4a, §4e).
    """

    __tablename__ = "vuln_library_rows"

    key_full: Mapped[str] = mapped_column(String(67), primary_key=True)
    # The capped, priority-ordered id list, exactly as published: the row does not carry
    # the per-id evidence the order was computed from, so it cannot be re-derived here.
    ids: Mapped[list] = mapped_column(JSONB, default=list)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    # {"total", "kev", "critical", "high", "medium", "low"} — JSONB rather than six
    # columns so #381 can copy the answer onto a catalog row in one `UPDATE … FROM`, and
    # so a band added additively is not a migration on a table with a row per build.
    counts: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The same key set minus `kev`, holding absolute publication timestamps or null. Never
    # an age: `daysOldestPublished` is derived at the event's own clock (§4d).
    oldest_published: Mapped[dict] = mapped_column(JSONB, default=dict)


class VulnLibraryTitle(Base):
    """The loaded epoch's **coverage metadata**: one row per Jamf title it compiled.

    Stored by #248 and read by [#381](https://github.com/LoonSecIO/LoonInspect/issues/381)
    for coverage statistics — how much of a tenant's catalog an epoch actually looked at.
    **Never a verdict input** (ruling R-D, 2026-09-11): a verdict comes from a row in
    `vuln_library_rows` and from nothing else, so a build with no row reads `unknown_app`
    whatever this table says about its title.

    Keyed on Jamf's own `title_id`, which is what the published object is unique on.
    `key_title` — the container's `app.title` key over `(appName, bundleId)` — is an
    **index and not a key**: sixteen Wireshark titles in Jamf's catalog share one, so
    keying on it would have collapsed fifteen of them and left one arbitrary stamp
    answering for all sixteen.

    The stamp is kept as the string Jamf wrote, compared for equality in either direction,
    never ordered and never given a tolerance.
    """

    __tablename__ = "vuln_library_titles"

    title_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    key_title: Mapped[str] = mapped_column(String(67), index=True)
    catalog_last_modified: Mapped[str] = mapped_column(String(64))
    versions_compiled: Mapped[int] = mapped_column(Integer, default=0)


class VulnCorpusRelease(Base):
    """Retained normalized corpus, keyed by manifest digest (#621), not a tenant grant.

    Like the active library, these global reference tables contain no tenant inventory.
    They retain the client-readable projection, not original manifest/bundle bytes or
    unknown future objects. Acquisition/selection is a separate follow-up to #621.
    """

    __tablename__ = "vuln_corpus_releases"

    signature: Mapped[str] = mapped_column(String(64), primary_key=True)
    epoch_id: Mapped[str] = mapped_column(String(32))
    asof: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    manifest: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer)
    title_count: Mapped[int] = mapped_column(Integer)


class VulnCorpusReleaseRow(Base):
    """An assessed build in one retained release; absence remains unknown, never clean."""

    __tablename__ = "vuln_corpus_release_rows"

    signature: Mapped[str] = mapped_column(ForeignKey("vuln_corpus_releases.signature", ondelete="RESTRICT"), primary_key=True)
    key_full: Mapped[str] = mapped_column(String(67), primary_key=True)
    ids: Mapped[list] = mapped_column(JSONB)
    truncated: Mapped[bool] = mapped_column(Boolean)
    counts: Mapped[dict] = mapped_column(JSONB)
    oldest_published: Mapped[dict] = mapped_column(JSONB)


class VulnCorpusReleaseTitle(Base):
    """Retained title coverage keyed by release and title ID; repeated title hashes survive."""

    __tablename__ = "vuln_corpus_release_titles"

    signature: Mapped[str] = mapped_column(ForeignKey("vuln_corpus_releases.signature", ondelete="RESTRICT"), primary_key=True)
    title_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    key_title: Mapped[str] = mapped_column(String(67))
    catalog_last_modified: Mapped[str] = mapped_column(String(64))
    versions_compiled: Mapped[int] = mapped_column(Integer)


class VulnCorpusAcquisition(Base):
    """A tenant's acquired release, independent of ongoing upload consent (#621)."""

    __tablename__ = "vuln_corpus_acquisitions"
    __table_args__ = (
        CheckConstraint("basis IN ('legacy_consent', 'delivery')", name="ck_vuln_acquisition_basis"),
        Index("ix_vuln_acquisitions_signature", "signature"),
    )

    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    signature: Mapped[str] = mapped_column(ForeignKey("vuln_corpus_releases.signature", ondelete="RESTRICT"), primary_key=True)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    basis: Mapped[str] = mapped_column(String(20))


class VulnCorpusSelection(Base):
    """One selected release per tenant; its composite FK requires that tenant's acquisition."""

    __tablename__ = "vuln_corpus_selections"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "signature"],
            ["vuln_corpus_acquisitions.tenant_id", "vuln_corpus_acquisitions.signature"],
            ondelete="RESTRICT",
            name="fk_vuln_selection_acquisition",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "previous_signature"],
            ["vuln_corpus_acquisitions.tenant_id", "vuln_corpus_acquisitions.signature"],
            ondelete="RESTRICT",
            name="fk_vuln_previous_acquisition",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    signature: Mapped[str] = mapped_column(String(64))
    previous_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)
    selected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class DataSharingSettings(Base):
    """One row per tenant: the community data-sharing consent state
    (docs/data-sharing.md). Created lazily on first access; an absent row means an
    install nobody has answered for yet.
    """

    __tablename__ = "data_sharing_settings"

    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)

    # Paid delivery is independent of tier. Never read connection license fields.
    intelligence_credential: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)
    intelligence_status: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")

    # Contribution receipt (#622; Support's participation contract): the newest accepted
    # contribution's bearer, encrypted like the paid credential and never logged, shown
    # or written to the share log. Status says whether it is in use or waiting to be
    # withdrawn, and which service issued it. app.core.participation owns both.
    participation_receipt: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)
    participation_status: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")

    # off | keys | reveal — app.schemas.system.SharingTier is the source of truth.
    #
    # Default "off", and it used to be "reveal". The wizard's pre-checked box is still
    # "reveal" — it just writes that answer down now (app.api.auth.setup) instead of
    # relying on this default to mean it. The old arrangement made *silence* mean the
    # most permissive tier, and there are two ways to be silent: bootstrap through
    # INITIAL_ADMIN_EMAIL/PASSWORD, which returns before the claim token is minted so
    # the wizard never renders, and a container nobody has signed into at all, whose
    # scheduler still materializes this row on its first exchange tick. Both are
    # installs that were never asked, and both shared. docs/data-sharing.md rests the
    # whole case for a pre-checked default on "every operator affirmatively sees it
    # before the first byte leaves"; the only way that sentence is true is if consent
    # is a thing someone wrote, not a thing we assumed.
    #
    # Rejected: writing an explicit "off" row in bootstrap.py's INITIAL_ADMIN_* branch
    # and leaving this default alone. Narrower, but it fixes one caller rather than the
    # rule, and leaves the next non-interactive path — a management API, a seeding
    # script, #30's per-tenant provisioning — to rediscover the same hole.
    tier: Mapped[str] = mapped_column(String(16), default="off")

    # The pseudonymous dedup identity on the wire. Per tenant, not per instance, so
    # the server cannot tell which tenants co-reside on one box; resettable because
    # the disclosure page promises it is.
    submission_uuid: Mapped[uuid.UUID] = mapped_column(Uuid, default=uuid.uuid4)

    # Operator's own filter, ahead of any server-side rule: bundle_id globs whose
    # tuples never enter a snapshot at all (e.g. "com.acme.*").
    exclude_globs: Mapped[list] = mapped_column(JSONB, default=list)

    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Title keys the server asked to have revealed, carried to the NEXT exchange —
    # the reveal-lag the contract specifies. Reveals are paused (#624): nothing fills it
    # now, and each exchange empties what an older build queued at the reveal tier.
    pending_reveal_keys: Mapped[list] = mapped_column(JSONB, default=list)

    # AI-inference consent (INSPECT-0112), deliberately on this row and not a feature
    # flag: the flag turns the AI feature area on, this governs whether any byte may
    # leave the pod for inference — one consent surface, one log. Default off, like
    # everything behind the AI gate (app.core.ai).
    ai_inference: Mapped[bool] = mapped_column(Boolean, default=False)


class PatchingPolicy(Base):
    """One row per tenant: the org's stated patching policy, as typed text (#116). Read
    beside the patch evidence on the Jamf Patch page; created on first write, so an
    unstated policy is an absent row rather than an empty one. The statement is never a
    threshold; `rules` is, once someone confirms one."""

    __tablename__ = "patching_policies"

    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    statement: Mapped[str] = mapped_column(Text, default="", server_default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The confirmed rules (`app.mdm.patch.policy.Rules`): `{"default": rule | null,
    # "overrides": {title_id: rule}, "updated_at", "updated_by"}`. NULL until one is
    # confirmed, and the only thing on this row a build is judged against. Its own who and
    # when, inside the document, because the pair above is the statement's.
    rules: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)


class AIProviderConfig(Base):
    """One saved AI endpoint per provider per tenant: what Save on a Settings > AI card
    wrote, so a feature (the Changes Prompt bar first) can call the endpoint without the
    admin's browser in the loop. The key is encrypted at rest like a Jamf client secret
    and write-only on the wire — the API says whether one is stored, never what it is.
    Saving sends nothing anywhere; the URL is judged again at every call
    (app.api.ai.judged_endpoint), because what a name resolves to can change."""

    __tablename__ = "ai_provider_configs"
    __table_args__ = (UniqueConstraint("tenant_id", "provider", name="uq_ai_provider_configs_tenant_provider"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column()
    # app.ai.providers.Provider: apple_fm | openai_compatible | anthropic
    verified_window: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ollama_policy: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    service_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, server_default=text("gen_random_uuid()"))
    service_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    service_kind: Mapped[str | None] = mapped_column(String(24), nullable=True)
    provider: Mapped[str] = mapped_column(String(32))
    # app.ai.providers.HostReach; NULL is the card's default reach.
    host_reach: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Stored as judged: validate_inference_base_url caps it at the width of share_log.endpoint.
    base_url: Mapped[str] = mapped_column(String(255))
    model: Mapped[str] = mapped_column(String(200))
    reasoning_effort: Mapped[str | None] = mapped_column(String(16), nullable=True)
    api_key_encrypted: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ShareLog(Base):
    """One row per exchange attempt: exactly what left the box, verbatim
    (docs/data-sharing.md). Plain JSONB and not EncryptedString on purpose — the
    payload has already left; the log's whole value is that it is inspectable, and
    pretending it is secret would be theater. Pruned past 90 days on write."""

    __tablename__ = "share_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    tier: Mapped[str] = mapped_column(String(16))
    # What started an exchange: scheduled | manual (#408, Send now). Without it an auditor
    # reads two rows on one day beside a document that says one conversation per tenant
    # per day. NULL on the AI rows that share this log — they are not exchanges — and every
    # exchange row from before the column existed says `scheduled`, which it was.
    trigger: Mapped[str | None] = mapped_column(String(16), nullable=True)
    endpoint: Mapped[str] = mapped_column(String(255))
    # sent | failed | skipped_env
    outcome: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The 413 path sheds the reveals and retries, so on those days `payload` is a
    # superset of the body that earned the 200: everything above left the box except
    # the reveals array. Without this marker the row is indistinguishable from an
    # ordinary reveal day, which makes "exactly what left the box" a claim the log
    # cannot support. False on every other row, including failures.
    reveals_shed: Mapped[bool] = mapped_column(Boolean, default=False)
    # The same marker for promoted applications (#793): a 413 sheds them with the reveals, so a
    # true here means `payload`'s `promotions` array did not leave either.
    promotions_shed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    reveal_requests: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AppPromotion(Base):
    """One application an administrator chose to send by name (#793, docs/data-sharing.md,
    "Promoted applications"). The row is the choice, not the payload: it holds the `app.title`
    key and the name and bundle ID that hash to it, and each exchange reads the title's versions
    and counts from `installed_apps` as they are that day. Withdrawing is deleting the row."""

    __tablename__ = "app_promotions"
    __table_args__ = (UniqueConstraint("tenant_id", "key_title", name="uq_app_promotions_tenant_title"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    key_title: Mapped[str] = mapped_column(String(67))
    app_name: Mapped[str] = mapped_column(String(255))
    bundle_id: Mapped[str] = mapped_column(String(255))
    promoted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # The administrator's address as it read that day, like `patching_policies.updated_by`:
    # a label for the page, while the audit trail holds the account.
    promoted_by: Mapped[str | None] = mapped_column(String(255), nullable=True)


class SubmissionCase(Base):
    """One coverage request or match correction (#623): app.core.submissions sends, reads and
    withdraws it, and clears what was written on the service's 90-day clock; migration e623b1c4d7a9
    says what each column holds. `case_key` is encrypted like the contribution receipt and never
    logged, shown or written to the share log."""

    __tablename__ = "submission_cases"
    __table_args__ = (CheckConstraint("kind IN ('coverage', 'correction')", name="ck_submission_cases_kind"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    submitted_by_account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16))
    app_name: Mapped[str] = mapped_column(String(256))
    bundle_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    platform: Mapped[str] = mapped_column(String(16))
    versions: Mapped[list] = mapped_column(JSONB)
    public_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact: Mapped[str | None] = mapped_column(String(256), nullable=True)
    finding: Mapped[str | None] = mapped_column(String(32), nullable=True)
    finding_release: Mapped[str | None] = mapped_column(String(64), nullable=True)
    case_key: Mapped[str] = mapped_column(EncryptedString())
    state: Mapped[str] = mapped_column(String(24), default="pending")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    release: Mapped[str | None] = mapped_column(String(64), nullable=True)
    coverage: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    excluded_override: Mapped[bool] = mapped_column(Boolean, default=False)
    permission_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FeatureFlag(Base):
    """Admin overrides for features that are otherwise gated behind normal business
    conditions (e.g. a connection's capability flags). A flag being on here forces
    the feature visible regardless of that underlying condition."""

    __tablename__ = "feature_flags"

    # Part of the primary key rather than a plain column: a flag is a per-tenant
    # override, so the same key has to be able to hold a different value in each.
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class Account(Base):
    """A LoonInspect operator — someone who signs into this application.

    Deliberately separate from the MDM-synced people a device carries: those are
    device owners pulled from Jamf, these are the humans administering LoonInspect.
    Conflating the two would mean an MDM sync could create login accounts. Nothing
    persists the former today — `userAndLocation` reaches the change feed and the
    wire, and the page that once claimed to list them is gone (#95) — so the
    separation is a rule waiting for its other half, not a description of two tables.

    Carries no credential columns. Authentication material lives in AuthIdentity so
    that an account can hold a password *and* an SSO identity at once — which is
    exactly what a break-glass account needs once SSO enforcement is on.
    """

    __tablename__ = "accounts"
    # Identity is scoped to the tenant, not global to the deployment. #30 leaves this
    # open; per-tenant is the answer that does not create a cross-tenant oracle — a
    # global unique index rejects a signup with an email already used in *another*
    # tenant, and that rejection is itself a disclosure no RLS policy can take back.
    # The cost is that one human administering two tenants holds two accounts, which
    # is the correct shape anyway while roles are granted per tenant.
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_account_tenant_email"),
        # One person is one account, in one home tenant, with memberships elsewhere
        # (`AccountTenant`, #36) — never one account per tenant sharing an address.
        UniqueConstraint("email", name="uq_account_email"),
        UniqueConstraint("tenant_id", "username", name="uq_account_tenant_username"),
        UniqueConstraint("tenant_id", "external_source", "external_id", name="uq_account_external_identity"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)

    # SCIM's required unique login identifier. Usually the email, but an IdP can map it
    # to samAccountName or a UPN, so it can't be assumed equal. Unused until SCIM lands;
    # carried now because backfilling it after duplicate accounts appear is far worse.
    username: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    # Keeps local password login even under SSO enforcement. Every authentication by
    # one of these is logged at WARNING so the exemption can't be used quietly.
    is_break_glass: Mapped[bool] = mapped_column(Boolean, default=False)

    # Non-human principals — the future SCIM bearer token's owner, CI, the macOS app.
    # Never authenticate interactively and are never IdP-managed, so an IdP can't
    # deprovision the credential it uses to talk to us.
    is_service_account: Mapped[bool] = mapped_column(Boolean, default=False)

    # Set when an external system owns this record's lifecycle, plus that system's own
    # identifier for the user (SCIM `externalId`) — which is not the OIDC `sub`.
    external_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Not authentication material: a counter that disable, an administrator's password reset
    # and a password change move on, before anything else they write. Every session and API
    # token carries the generation it was minted under, and authentication refuses one that
    # does not carry this one — so a credential committed after the containment, by a sign-in
    # or a mint that authenticated before it, is ended with the rest (app.core.auth).
    credential_generation: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), default=0)
    # Written by two routes only, an administrator's removal of this account's second factor
    # (`DELETE /api/accounts/{id}/mfa`) and of its passkeys (`DELETE /api/accounts/{id}/passkeys`):
    # each ended every session the account had, and this is the latest moment any of those was
    # made. Null until one of them runs. It is not a record of every act that ends sessions: a
    # sign-out, a disable, a password reset or change, and a person's own removal of a passkey
    # do not write it. A standing order kept or last renewed from a session made at or before
    # it is held until its author renews it from a new sign-in (`app.core.auth.order_standing`).
    sessions_ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    identities: Mapped[list[AuthIdentity]] = relationship(back_populates="account", cascade="all, delete-orphan", lazy="selectin")
    roles: Mapped[list[AccountRole]] = relationship(back_populates="account", cascade="all, delete-orphan", lazy="selectin")


class AuthIdentity(Base):
    """One way an account can authenticate.

    Three providers: `local` (the password), `totp` (#653) and `webauthn`, a passkey (#955),
    several to an account. An OIDC row joins the same account later with no change to
    Account itself — keyed on (provider, subject) rather than email, because IdPs rewrite
    emails and matching on one is an account-takeover path.
    """

    __tablename__ = "auth_identities"
    __table_args__ = (
        UniqueConstraint("tenant_id", "provider", "subject", name="uq_auth_identity_provider_subject"),
        # The most WebAuthn allows (#955, trap 3). A longer id is refused with a sentence before it gets here.
        CheckConstraint(
            "credential_id IS NULL OR octet_length(credential_id) <= 1023", name="ck_auth_identities_credential_id_length"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)

    provider: Mapped[str] = mapped_column(String(64), default="local")
    subject: Mapped[str] = mapped_column(String(255))

    # argon2id. Null for non-password providers, which is the whole reason this lives
    # here rather than as a column on Account.
    secret_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    # TOTP identities (#653): the secret encrypted, never hashed (the server computes the
    # same code the phone does); recovery codes as argon2id hashes, one removed per use;
    # when a code confirmed the enrolment; the last accepted step, which makes a code single-use.
    secret_encrypted: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)
    recovery_codes: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_otp_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # Passkeys (#955, app.core.passkeys). `subject` is the SHA-256 of the credential id, because
    # an id may run to 1,023 bytes and `subject` holds 255 characters; the id itself is here,
    # whole. Then the COSE public key; the signature counter, which a synced passkey leaves at
    # zero for good; the transports the browser reported; the backup flags (may sync, has
    # synced); the host it was made at, the one host it works at; and the name its owner gave it.
    credential_id: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    public_key: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    sign_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    transports: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    backup_eligible: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    backed_up: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    rp_id: Mapped[str | None] = mapped_column(String(253), nullable=True)
    name: Mapped[str | None] = mapped_column(String(64), nullable=True)

    account: Mapped[Account] = relationship(back_populates="identities")


class AccountRole(Base):
    """A role grant, carrying where it came from.

    `source` is what lets a future IdP group sync reconcile only the rows it owns,
    instead of clobbering a manually granted role — including the break-glass admin's.
    Enforcement arrives with RBAC; this phase only records the grant.
    """

    __tablename__ = "account_roles"

    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    source: Mapped[str] = mapped_column(String(16), primary_key=True, default="manual")

    granted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    account: Mapped[Account] = relationship(back_populates="roles")


class UserSession(Base):
    """A browser session. Named UserSession to stay clearly distinct from a SQLAlchemy
    session in a codebase where `session` already means the database.

    Opaque and server-side rather than a JWT: revocation has to be immediate (account
    disabled, password changed, admin action), and a JWT denylist is this table with
    extra steps.
    """

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Which tenant this session acts for. #30 resolves it at authentication from the
    # account; until then it is the deployment's single operational tenant, and it is
    # already stored here so that change is a write at login rather than a migration.
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    # sha256 of the cookie value. The raw token is never stored, so a database leak
    # doesn't hand over live sessions. Unique across the deployment rather than per
    # tenant: a collision between two tenants' tokens is a collision, not a namespace.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    identity_id: Mapped[str | None] = mapped_column(ForeignKey("auth_identities.id"), nullable=True)
    auth_method: Mapped[str] = mapped_column(String(32), default="password")
    factor_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    csrf_token: Mapped[str] = mapped_column(String(64))

    # Reserved for OIDC backchannel logout: the IdP reports its own session id, and
    # ending it has to end ours.
    idp_session_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # Null means the session never idles out — the operator chose an unlimited lifetime.
    # Revocation still applies; only the passive timer is gone.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The account's credential generation this session was minted under: read before the
    # password was checked, or taken from the session a switch replaced. Live only while it
    # is still the account's (`Account.credential_generation`). A row written without one
    # takes 0, which every account a containment has moved refuses: it fails closed.
    credential_generation: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), default=0)


class SessionTenant(Base):
    """Which tenant a browser session acts for — the one lookup that may cross tenants
    (#35), and deliberately the only thing it can answer.

    Outside row-level security on purpose: resolving a session means reading `sessions`,
    which is tenant-scoped, so a tenant has to be known before the row can be found. This
    holds a credential's hash and its tenant and nothing else; the session row itself
    stays behind its policy. Written beside the session in the same transaction
    (`app.core.auth.create_session`), removed with it by the cascade.
    """

    __tablename__ = "session_tenants"

    token_hash: Mapped[str] = mapped_column(String(64), ForeignKey("sessions.token_hash", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    # The tenant the session's own row and its account live in when the session acts
    # for another one (#36); NULL means the acting tenant is home, which is every
    # ordinary login. Authentication rebinds to this to read the row, then to
    # `tenant_id` to serve the request.
    home_tenant_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AccountTenant(Base):
    """Which tenants an account may act for besides its home, and with which roles
    (#36, ruled 2026-09-10). Outside row-level security on purpose, like the credential
    indexes: this is the lookup that answers before an acting tenant is known, and it
    holds ids and role names — no PII, no secrets. The home tenant's membership is the
    account row itself (`Account.tenant_id`, `Account.roles`); a row here for the home
    tenant is neither needed nor read."""

    __tablename__ = "account_tenants"

    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True)
    roles: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ApiTokenTenant(Base):
    """`SessionTenant`'s twin for personal API tokens (#35): the secret's hash and the
    tenant the token acts for, outside row-level security, cascading from the token."""

    __tablename__ = "api_token_tenants"

    token_hash: Mapped[str] = mapped_column(String(64), ForeignKey("api_tokens.token_hash", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    # Tokens issued in another organization remain beside their owner's account,
    # so disabling that account revokes every credential. NULL preserves old rows.
    home_tenant_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ApiToken(Base):
    """A personal access token — the non-browser authentication path, for the macOS
    client, CI, and scripts.

    May belong to a service account rather than a person, which is how an automation
    credential avoids dying when its creator leaves.
    """

    __tablename__ = "api_tokens"

    # Doubles as the lookup key embedded in the token string, so verifying a request
    # is a primary-key hit rather than a scan over every token's hash.
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))

    # sha256 of the secret half. Fast on purpose, unlike a password: the secret is 256
    # bits of CSPRNG output with nothing to brute-force, and it's verified on every
    # single request — argon2 here would be a self-inflicted denial of service.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    # Empty means "inherit whatever the owner currently has". A non-empty list narrows
    # that set — it can never widen it, since the two are intersected at auth time.
    scopes: Mapped[list] = mapped_column(JSONB, default=list)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The generation of the session that minted it (`UserSession.credential_generation`). A
    # password change carries the account's live tokens to the next one; disable and an
    # administrator's reset do not, so a token minted while either ran stops with the rest.
    credential_generation: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), default=0)


class Destination(Base):
    """Where processed events get delivered — a SIEM, a customer-run webhook receiver,
    or an ingestion endpoint in front of a warehouse like Snowflake. Deliberately one
    flexible type rather than a menu of named vendor integrations: from here it is
    always an HTTPS POST — enforced since #131 by app.core.egress at the write and at
    delivery, with plain http an explicit opt-in for a lab SIEM — and vendor differences
    live almost entirely in the auth header, which `auth_type` covers. Splunk gets its
    own `type` because HEC has a
    fixed envelope shape, and Elastic because the bulk API has a fixed body shape
    (NDJSON) and its own failure mode — not because their transport is different.
    "runreveal" is a preset over the generic-webhook delivery path: same bare-JSON
    POST, bearer auth, existing so the UI can prefill their ingest URL shape instead
    of making the admin reverse-engineer it.
    """

    __tablename__ = "destinations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    name: Mapped[str] = mapped_column(String(255))
    # "generic_webhook" | "splunk_hec" | "elastic" | "runreveal"
    type: Mapped[str] = mapped_column(String(32), default="generic_webhook")
    url: Mapped[str] = mapped_column(String(1024))
    # Null preserves the deployment default; an explicit choice wins on every worker.
    allow_insecure_http: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # none | bearer | header | splunk_hec | elastic_api_key. "header" covers anything
    # behind an API gateway or a vendor's own REST ingestion (e.g. Snowpipe) that
    # expects its own named header rather than a standard Authorization convention.
    auth_type: Mapped[str] = mapped_column(String(16), default="none")
    auth_header_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    auth_secret_encrypted: Mapped[str | None] = mapped_column(EncryptedString(), nullable=True)

    # Elastic only: the index (or data stream) the bulk POST targets. Null means the
    # data-stream-friendly default in app/core/outbox.py — a name, not a URL segment
    # the admin has to remember to append.
    elastic_index: Mapped[str | None] = mapped_column(String(255), nullable=True)

    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    # Event types this destination receives. Null/empty means all — the default, and
    # what makes the legacy SIEM_WEBHOOK_URL migration behave identically to today
    # (that env var currently receives every event, unfiltered).
    subscribed_events: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class EventOutbox(Base):
    """One row per event produced anywhere in the app — inventory deltas today, group
    membership changes and enrichment results later. Written in the same transaction
    as the state change that produced it, so 'we updated the database' and 'we queued
    the event' can never drift apart from a partial failure mid-request.

    Destination-agnostic by design. Producers (process_sync, and later group sync and
    the inbound webhook handler) only record that something happened; they don't need
    to know which destinations exist or care if that set changes later. Fan-out to
    specific destinations happens in the delivery worker, on its own schedule — which
    is what lets a slow or down destination be handled without ever blocking whatever
    produced the event.
    """

    summary_collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, server_default=text("NULL")
    )

    __tablename__ = "event_outbox"
    __table_args__ = (
        # The fan-out pass takes the oldest un-fanned rows, and a queue is exactly the
        # shape the planner's uniformity assumption gets wrong: un-fanned rows are
        # always the newest, so they sit at the *end* of id order, and `ORDER BY id
        # LIMIT` over the full primary key walks the whole settled retention window
        # before it reaches one. Rejected the obvious (fanned_out, id) composite: this
        # index holds only the live backlog, so it is tens of KB during a drain and
        # empty the rest of the time, where the composite would carry every row the
        # retention window keeps in order to describe the handful that still matter.
        Index("ix_event_outbox_unfanned", "id", postgresql_where=text("fanned_out IS false")),
        Index(
            "ix_summary_intake",
            "tenant_id",
            "created_at",
            "id",
            postgresql_where=text("event_type = 'device.inventory' AND summary_collected_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    # Ties a delivery back to the request or job that produced it, for tracing through
    # the application log.
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Set once this event has been considered against the enabled destinations — which
    # is not the same as "a delivery row exists": a destination subscribed to other
    # event types is a considered-and-declined answer, and marks the event too. When no
    # destination is enabled at all there is nothing to consider, so the event stays
    # false and waits for one to be added (see fan_out_pending). Lets the worker find
    # only new events instead of re-scanning ones it has already fanned out.
    fanned_out: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # A re-emit scoped to one destination (#356): when set, fan-out creates a delivery
    # for this destination alone, so a re-send for the destination that was down does
    # not re-send to the ones that were not. A plain integer, no foreign key, on
    # purpose: if the destination is gone by the time fan-out runs, the event is
    # considered against nothing and marked fanned out with no delivery — the correct
    # outcome — where SET NULL would have quietly widened it to every destination.
    only_destination_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class OutboxDelivery(Base):
    """Delivery state of one event to one destination.

    Split from EventOutbox because one event fanning out to three destinations needs
    three independent retry histories — a dead destination must never block or get
    conflated with a healthy one's delivery.
    """

    __tablename__ = "outbox_deliveries"
    __table_args__ = (UniqueConstraint("outbox_event_id", "destination_id", name="uq_outbox_delivery_event_destination"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    outbox_event_id: Mapped[int] = mapped_column(ForeignKey("event_outbox.id"), index=True)
    destination_id: Mapped[int] = mapped_column(ForeignKey("destinations.id"), index=True)

    # pending | delivered | failed (failed = exhausted retries, dead-lettered)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    last_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class LoginAttempt(Base):
    """Failed-login counter backing the lockout in the login route.

    In the database rather than in process memory so it survives a restart — otherwise
    `docker compose restart` is a lockout bypass.
    """

    __tablename__ = "login_attempts"
    __table_args__ = (UniqueConstraint("tenant_id", "identifier", "ip", name="uq_login_attempt_identifier_ip"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    identifier: Mapped[str] = mapped_column(String(320), index=True)  # lowercased email
    ip: Mapped[str] = mapped_column(String(64))

    failure_count: Mapped[int] = mapped_column(Integer, default=0)
    last_failure_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PasskeyChallenge(Base):
    """A passkey challenge, until the one answer it accepts spends it (#955, trap 4).

    A synced passkey reports a signature counter of zero for good, so the counter cannot stop
    a replayed answer the way `last_otp_step` stops a reused code: the challenge itself is
    accepted once. A row rather than a signed token or a set in process memory, because the
    first answer deletes it in one statement, and that holds across workers, restarts and every
    container on the database. Keyed by the challenge's SHA-256, which the browser's answer
    carries back in its client data, so an answer names its own row. Five minutes to live;
    issuing the next challenge of the same purpose deletes the ones nobody answered
    (app.core.passkeys).
    """

    __tablename__ = "passkey_challenges"

    challenge_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    # sign-in | register
    purpose: Mapped[str] = mapped_column(String(16))
    # A registration's asker: the account and the session it asked from. Empty on a sign-in, which names nobody.
    account_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The host (relying-party id) and the origin the page was reached at when the challenge was handed out.
    rp_id: Mapped[str] = mapped_column(String(253))
    origin: Mapped[str] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


# --- The observation ledger ---------------------------------------------------------
#
# What the Jamf connector writes beneath `devices` / `installed_apps`: a versioned,
# content-addressed record of what each subject looked like each time it was observed.
# Shape and rules are in docs/jamf-observations.md; the normalization that produces the
# digests is app.mdm.jamf.contract. Four tables, top to bottom:
#
#   observation_spans      one row per run of identical observations of one subject
#   observation_sections   one row per distinct section content (by digest)
#   observation_entries    one row per distinct entry (by digest), shared fleet-wide
#   observation_apertures  one row per distinct "how we looked" (by digest)
#
# Content rows are immutable and never deleted in v0 — a span references them by digest,
# and the digest is the contract, so a compaction job later must keep anything a span
# still names. Everything is tenant-scoped and under RLS like the rest of the schema.


class SubjectDeparture(Base):
    """An object absent from a clean census is gone (#181): derived state on the object,
    timestamped, re-derivable from the census history, and never an observation — absence
    opens and closes no span (#135 rider 4), so the ledger stays clean and this row is where
    the derivation lands. One open row per subject (`uq_subject_departures_open`); a return
    closes it with `returned_at`, and a second departure is a second row. Migration
    d9e4b7c2a8f3.
    """

    __tablename__ = "subject_departures"
    __table_args__ = (
        Index("ix_subject_departures_subject", "tenant_id", "mdm_connection_id", "subject_kind", "subject_id"),
        Index(
            "uq_subject_departures_open",
            "tenant_id",
            "mdm_connection_id",
            "subject_kind",
            "subject_id",
            unique=True,
            postgresql_where=text("returned_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"))
    subject_kind: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(255))
    departed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # How the return was recognised and what the Mac used to be called (#475), spelled as #179's
    # `matchedBy` / `priorJamfProID`: a serial-and-UDID match re-keys `subject_id` to the id the Mac
    # came back under, and `prior_jamf_pro_id` holds the id it departed under — which is also what
    # **retires** that old id, nothing else saying it is dead in Jamf, and a census naming it again
    # clears. `uq_subject_departures_open` still holds one row per gone id: a retired id is out of the
    # census population, so it opens no second row. Migration b7e3f1a9c4d2.
    matched_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
    prior_jamf_pro_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # What the Mac tail has already SAID on the wire (#495, #179 4.5) — emission marks, not fleet state,
    # which stays `left_the_fleet`. `notice_day` is the last `departed` notice out (0 before the first,
    # never past seven), so the tail runs one per UTC day; `removed_notified_at` fires the terminal once.
    notice_day: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), default=0)
    removed_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    census_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class DeviceGroupMembership(Base):
    """Current observed IDs. The current computer span records whether this set is complete."""

    __tablename__ = "device_group_memberships"

    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    group_ids: Mapped[list[str]] = mapped_column(ARRAY(Text))


class ObservationSpan(Base):
    """A run of consecutive observations of one subject with identical content.

    A new row is written when the head digest or group membership coverage changes.
    An observation that matches the current span
    bumps its `last_observed_at` and `observation_count` instead. That makes storage
    proportional to change rate rather than sweep count, and makes "sustained for k
    observations" a column rather than a query.

    The subject is (connection, kind, id): for computers the Jamf computer id, which is
    also `devices.external_id` on the same connection — the join the UI uses — and for
    smart groups the group id. udid / serial / management id are carried because lineage
    is the triple (collector, UDID, serial): a logic-board repair keeps the serial and
    changes the UDID, so neither hardware key alone identifies a Mac over its life.

    Time is kept twice on purpose. `observed_at` is the device's own inventory time
    (Jamf's reportDate) and is what the monotonic guard compares, so a sweep reading a
    stale copy after a webhook wrote a fresh one cannot roll the record back.
    `collected_at` is our clock. Groups carry no device time, so both are ours.
    """

    __tablename__ = "observation_spans"
    __table_args__ = (
        Index(
            "ix_observation_spans_subject",
            "tenant_id",
            "mdm_connection_id",
            "subject_kind",
            "subject_id",
        ),
        # The "current" pointer, enforced: at most one open span per subject. Acquisition
        # is the insert, so two writers racing on one subject cannot both win.
        Index(
            "uq_observation_spans_current_subject",
            "mdm_connection_id",
            "subject_kind",
            "subject_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        # Lineage walks (docs/jamf-observations.md §3): the same Mac across re-enrollment,
        # collectors, or a logic-board repair is found by serial and by UDID.
        Index("ix_observation_spans_serial", "tenant_id", "serial_number", postgresql_where=text("serial_number IS NOT NULL")),
        Index("ix_observation_spans_udid", "tenant_id", "udid", postgresql_where=text("udid IS NOT NULL")),
        # `jsonb_path_ops`: containment (`section_digests @> '{"applications": "v0:…"}'`) is the
        # one operator it serves. Migration 4a8c1f2e7b93.
        Index(
            "ix_observation_spans_section_digests",
            "section_digests",
            postgresql_using="gin",
            postgresql_ops={"section_digests": "jsonb_path_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), index=True)
    subject_kind: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)

    udid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    serial_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    management_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    contract_version: Mapped[str] = mapped_column(String(8))
    aperture_digest: Mapped[str] = mapped_column(String(67))
    head_digest: Mapped[str] = mapped_column(String(67), index=True)
    group_memberships_complete: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # {section name: section digest}. GIN-indexed so "every subject whose applications
    # section is X" is an index lookup — the second hop of the inverted index.
    section_digests: Mapped[dict] = mapped_column(JSONB)

    first_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    report_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observation_count: Mapped[int] = mapped_column(Integer, default=1)
    last_trigger: Mapped[str] = mapped_column(String(16))

    previous_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("observation_spans.id", ondelete="SET NULL"), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)


class SensitiveText(Base):
    """One current body per owner: a kind of subject and its id on one connection. Only
    app.core.sensitive_text hands the plaintext to a caller. EncryptedString registers body for key
    rotation, which opens a value only to write it again under the current key."""

    __tablename__ = "sensitive_text"

    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), primary_key=True)
    subject_kind: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    body: Mapped[str] = mapped_column(EncryptedString())


class ObservationSection(Base):
    """The content behind one section digest. Scalar sections store the canonical
    document; list sections store the sorted array of entry digests, which is exactly
    what was hashed, so the digest can be re-verified from the row alone."""

    __tablename__ = "observation_sections"
    __table_args__ = (
        UniqueConstraint("tenant_id", "digest", name="uq_observation_section_digest"),
        # The default operator class, not `jsonb_path_ops`: Discover asks `entry_digests ? 'v0:…'`,
        # which `jsonb_path_ops` cannot serve. Migration 4a8c1f2e7b93.
        Index("ix_observation_sections_entry_digests", "entry_digests", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    digest: Mapped[str] = mapped_column(String(67), index=True)
    section: Mapped[str] = mapped_column(String(32))
    body: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # GIN-indexed: "every section content that contains entry X" is the first hop of
    # Discover, from one entry digest to the spans that carry it.
    entry_digests: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    entry_count: Mapped[int] = mapped_column(Integer, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ObservationEntry(Base):
    """One content-addressed item — an application, a certificate, a group membership —
    stored once per tenant however many devices carry it. `label` is the one mutable
    column: a display name the contract deliberately keeps out of the hash (a group or
    EA can be renamed without the device changing), refreshed when a newer one is seen."""

    __tablename__ = "observation_entries"
    __table_args__ = (UniqueConstraint("tenant_id", "digest", name="uq_observation_entry_digest"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    digest: Mapped[str] = mapped_column(String(67), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    body: Mapped[dict] = mapped_column(JSONB)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ObservationAperture(Base):
    """How an observation was taken: collector identity and version, the sections
    requested, Jamf's inventory-collection settings, the EA quarantine. Part of every
    head digest, so a change here opens a new span explicitly rather than surfacing as
    per-section noise across the fleet."""

    __tablename__ = "observation_apertures"
    __table_args__ = (UniqueConstraint("tenant_id", "digest", name="uq_observation_aperture_digest"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), index=True)
    digest: Mapped[str] = mapped_column(String(67), index=True)
    contract_version: Mapped[str] = mapped_column(String(8))
    document: Mapped[dict] = mapped_column(JSONB)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Collection(Base):
    """What to collect from a connection, and when — docs/ingest-scheduling.md §3, #27.

    A connection carries credentials and capabilities and nothing else; every pull is
    described by a collection that references it: the Splunk modular-input shape (one
    account, N inputs). Three kinds:

      device_sweep  computers-inventory with `sections` and an optional RSQL `selector`
                    pushed into Jamf's query; always begins with a catalog refresh, so a
                    membership change is judged against this sweep's group definitions
                    (#136) and the catalog is at most one sweep older than the
                    memberships that reference it
      catalog       smart-group definitions (with criteria) on their own cadence, so a
                    criteria edit is timestamped finer than the device sweep
      webhook       event-driven: no schedule; its sections and quarantine govern the
                    fetch-by-jssID the webhook endpoint performs

    The schedule is time-of-day + IANA zone + coarse frequency, interpreted by
    app.core.scheduling; `next_due_at` is materialised so the minute tick's due query is
    an index scan rather than timezone arithmetic across every row. The claim is an
    atomic conditional UPDATE of that column, which is what keeps two processes from
    running the same collection twice.
    """

    __tablename__ = "collections"
    __table_args__ = (
        UniqueConstraint("mdm_connection_id", "name", name="uq_collection_connection_name"),
        Index("ix_collections_due", "enabled", "next_due_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    # What. Section names are the contract's (app.mdm.jamf.contract.SECTIONS); the
    # aperture records them, so narrowing a collection is an explicit boundary.
    sections: Mapped[list] = mapped_column(JSONB, default=list)
    selector: Mapped[str | None] = mapped_column(Text, nullable=True)
    quarantined_extension_attributes: Mapped[list] = mapped_column(JSONB, default=list)
    # Devices per inventory page for this collection only; null inherits the
    # connection's sweep_page_size. Exists because that setting is the full-section
    # worst case, and a narrow collection may take bigger pages (#73).
    page_size: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # When. Null frequency means event-driven (webhook).
    frequency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    interval_n: Mapped[int | None] = mapped_column(Integer, nullable=True)
    at_hour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    at_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Outcome of the last run, per collection — MdmSyncState is per connection and
    # cannot say which collection failed.
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_run_summary: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The last time this collection *succeeded*, as distinct from the last time it was
    # attempted (#106). `last_run_at` is written on every outcome, so one failure erases
    # the only record of when the data was last actually current — and "is this
    # inventory stale?" is a question about the last success, not the last try.
    #
    # Stored rather than derived from the run table on demand: `every_n_days` has a
    # validated floor of 2 and no ceiling, so a legal collection can carry a 40-day
    # staleness threshold while runs are purged at 30 days (app.core.runs.purge_runs).
    # A query window would lose the evidence and then cry stale forever; a latest-field
    # survives retention.
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


# --- The run --------------------------------------------------------------------------


class Run(Base):
    """One pull, as an object — #31, docs/ingest-scheduling.md §4.

    Four contract clauses are the same piece of work: the row **is** the mutex, its id
    **is** the jobID stamped on every event, its window **is** the `_time` anchor for
    scheduled runs, and it is the foreign key the run log is scoped by. Before this, a
    run was a function call with a status string beside it on `mdm_sync_state`, which
    could express none of the four.

    The mutex is the partial unique index below, and acquisition is the INSERT. Two
    requests racing for the same connection both insert; one commits and runs, the other
    takes an integrity error — atomic, unlike the SELECT-then-UPDATE it replaces, where
    both readers saw 'idle' and both started a sweep. The key is
    (tenant_id, mdm_connection_id, lock_class) rather than #31's original (tenant_id):
    the resource being protected is the Jamf server, which is the connection, and a
    fifteen-minute catalog refresh has no reason to wait behind a forty-minute device
    sweep of the same one (§4.1).

    `heartbeat_at` is what keeps the mutex from being a deadlock. A process that dies
    holding a run leaves the row `running` forever, and nothing on that connection can
    sync again — strictly worse than the duplicate load the race caused, because silence
    pages nobody. A run whose heartbeat has gone stale is reclaimed by the next
    acquirer, which is why the blanket "mark every syncing row failed at startup" sweep
    could be deleted: that one was correct for a single process recovering from a crash
    and actively wrong during a rolling restart, where the starting instance failed a
    run another instance was still performing.
    """

    __tablename__ = "runs"
    __table_args__ = (
        # The mutex. Partial, so only live runs contend and history accumulates freely.
        #
        # Webhooks are excluded in the predicate rather than in code. They must ACK fast,
        # a busy tenant fires many, and serializing them behind a forty-minute sweep
        # makes the real-time path useless — so a webhook gets a run (it needs the jobID
        # and the log) but never the lock. Their ordering against a sweep is solved by
        # the ledger's monotonic guard instead, which is independently correct
        # (docs/ingest-scheduling.md §4.4).
        Index(
            "uq_run_active_lock",
            "tenant_id",
            "mdm_connection_id",
            "lock_class",
            unique=True,
            postgresql_where=text("status = 'running' AND lock_class <> 'webhook'"),
        ),
        Index("ix_runs_recent", "tenant_id", "started_at"),
        Index("ix_runs_connection", "tenant_id", "mdm_connection_id", "started_at"),
        # Reclaim scans this: live runs only, oldest heartbeat first.
        Index("ix_runs_heartbeat", "heartbeat_at", postgresql_where=text("status = 'running'")),
    )

    # The jobID. A UUID rather than a sequence because it is emitted on every event and
    # read back as a filter — a customer's Splunk search should not be able to guess a
    # neighbouring run's id, and it is minted before the row is written.
    #
    # `uuid7`, not `uuid.uuid4` (#225): jobID is a correlation key on the wire, and a
    # fan-out sourcetype's `eventstats max(jobID) by serialNumber` needs an id that sorts
    # by creation time, which random hex never did. Still effectively unguessable — see
    # `app.core.uuid7.uuid7`'s docstring for the bit budget. `app.core.runs.acquire` is
    # the one place a `Run` is ever constructed and mints this id explicitly; this
    # default is the same generator kept in sync, not a second call site to drift from it.
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), index=True)
    # Which collection this run served, when it served one. Null for the generic
    # (non-Jamf) provider path, which has no collections.
    collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("collections.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # What started this: sweep | manual | webhook. The same vocabulary the ledger stamps
    # on every span as `last_trigger`, deliberately — one word for one concept across the
    # ledger, the run, and the wire. The contract calls the scheduled case "scheduled";
    # this product has always called it "sweep" and the spans already say so.
    trigger: Mapped[str] = mapped_column(String(16), index=True)
    # What kind of comparison this is: baseline | delta. Baseline is the first successful
    # run for this connection and lock class — there is nothing to compare against yet.
    #
    # The contract named these two fields `runtype` and `run_type`, which differ by one
    # underscore and mean unrelated things; a Splunk analyst reading
    # `runtype=manual run_type=delta` cannot tell which is which, against the contract's
    # own "readable English, no abbreviations" rule two lines below. Renamed here while
    # renaming is still free — customer SPL written against the emitted names makes this
    # effectively permanent.
    comparison: Mapped[str] = mapped_column(String(16))
    # The mutex dimension: device_sweep | catalog. Derived from the collection's kind.
    lock_class: Mapped[str] = mapped_column(String(16))

    status: Mapped[str] = mapped_column(String(16), index=True)  # running | succeeded | failed | interrupted

    # The `_time` anchor. A scheduled run back-dates its events to the occurrence it
    # serves — the time it was *due*, not the time the tick got to it — so a sweep that
    # started four minutes late does not shift every event it produces. Manual and
    # webhook runs anchor on their own start; a webhook's events carry device time
    # regardless, which is what makes "webhooks always land after the run stamp"
    # expressible at all (app.core.runs.event_time).
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    device_count: Mapped[int] = mapped_column(Integer, default=0)
    group_count: Mapped[int] = mapped_column(Integer, default=0)
    # Failure accounting (#92). `device_count` is the devices this run attempted;
    # processed + failed = attempted. A run may finish `succeeded` with failures on the
    # row — isolated device failures inside the tolerance — which is exactly what the
    # UI's "39,998 processed, 2 failed" and the run.completed event surface.
    devices_processed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    devices_failed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    coverage_scope: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    observations: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Who asked. Null for the scheduled tick, which has no requesting account.
    actor_label: Mapped[str | None] = mapped_column(String(255), nullable=True)


class RunLogLine(Base):
    """One engine line, scoped by tenant and run — the contract's "run log queryable in
    Postgres, scoped by tenant and jobID".

    Deliberately not per device: a 40,000-device sweep writes milestones and a progress
    line every few hundred devices, not 40,000 rows. What the run-now panel polls, and
    what someone opens a month later to answer "did this run, and what happened".
    """

    __tablename__ = "run_log"
    __table_args__ = (Index("ix_run_log_run", "run_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    level: Mapped[str] = mapped_column(String(8))  # info | warning | error
    message: Mapped[str] = mapped_column(String(512))
    fields: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


# --- The change log -------------------------------------------------------------------


class ChangePolicy(Base):
    """One row per tenant: what an admin changed about the default change-log policy
    (app.changes.policy). Stored sparse — only the overrides — so a field the admin never
    touched follows future defaults and an explicit choice persists."""

    __tablename__ = "change_policies"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_change_policy_tenant"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    version: Mapped[str] = mapped_column(String(8))
    overrides: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    updated_by_account_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class DeviceChange(Base):
    """One logged change: a field that moved or an entry that was added, removed, or
    updated between two spans of one subject, after the policy said it matters.

    Derived from the ledger and deletable without loss — the spans hold the truth and a
    re-derivation under a different policy is always possible. Carries the correlation
    key the author dedups on in Splunk (serial, Jamf URL via the connection, Jamf id)
    plus the UDID, and both span ids so any change can be walked back to the evidence.
    """

    __tablename__ = "device_changes"
    __table_args__ = (
        Index("ix_device_changes_recent", "tenant_id", "observed_at"),
        Index("ix_device_changes_subject", "tenant_id", "mdm_connection_id", "subject_kind", "subject_id", "observed_at"),
        Index("ix_device_changes_section", "tenant_id", "section", "observed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    mdm_connection_id: Mapped[int] = mapped_column(ForeignKey("mdm_connections.id", ondelete="CASCADE"), index=True)
    subject_kind: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(255))
    subject_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    serial_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    udid: Mapped[str | None] = mapped_column(String(64), nullable=True)

    span_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("observation_spans.id", ondelete="SET NULL"), nullable=True)
    previous_span_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("observation_spans.id", ondelete="SET NULL"), nullable=True
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    trigger: Mapped[str] = mapped_column(String(16))

    section: Mapped[str] = mapped_column(String(32))
    field: Mapped[str | None] = mapped_column(String(128), nullable=True)
    entry_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entry_identity: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    entry_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    change: Mapped[str] = mapped_column(String(16))  # changed | added | removed | updated
    old_value: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    level: Mapped[str] = mapped_column(String(8), index=True)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The Mac's own dimensions as this observation saw them — model, OS, org, management,
    # assigned user — stamped here at derive time the way the Splunk wire writes `deviceMeta`
    # onto every sub-event (#189, docs/runs.md §4). Stamped rather than joined from `devices`
    # so a filter reads the value the Mac carried *then*: a Mac that moved department last
    # week would otherwise re-label every change it ever made (#447, ruling H1). Sixteen keys,
    # capped at eighteen (app.changes.derive.DEVICE_META_KEYS); nulls are dropped, not stored,
    # as on the wire. Null on every row written before the stamp existed, and on subjects that
    # are not devices; `app.api.changes` says what that means for a filter.
    device_meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    policy_version: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


# --- Alerts ---------------------------------------------------------------------------


class Alert(Base):
    """One latch LoonInspect holds open on an object because something is true of the
    fleet right now — today only `new_app`, the NEW-app latch (#101, docs/alerts.md).

    **Derived, not owned** (Kyle, 2026-09-04). A row is opened by `process_sync` when the
    app is present on this device and absent from the device's previous inventory, and
    closed by the same code path when the app is gone. There is no dismiss, no
    `acknowledged_at`, no audit action and no human state anywhere in this table: #101
    rules out a dedicated alerts page in v0, so a manual acknowledge would have nowhere
    to be clicked and the open set would accumulate forever. `closed_at IS NULL` therefore
    reads as "true of the fleet right now", which is exactly what the posture key
    `alerts.open` is defined to count.

    `app_name` and `bundle_id` are denormalised on purpose, against the usual rule. The
    `installed_apps` row is deleted the instant the latch closes — that deletion is the
    close — so a closed row that joined for its label would have nothing to join to, and
    `alerts.opened_24h` would be a count of rows nobody can read. The *second* close (#476)
    deletes nothing, so `closed_reason` is what tells the two apart.

    Both run ids are `SET NULL` for the reason `PostureSnapshot.full_sweep_run_id` is:
    runs are purged after 30 days (`app.core.runs.purge_runs`) and an alert must outlive
    the sweep that noticed it. Closed rows are purged on their own clock
    (`app.alerts.service.purge_closed_alerts`) rather than deleted at close, because
    deleting at close would silently redefine `alerts.opened_24h` from "alerts opened in
    the trailing 24h" to "…that are still open". Migration a1c8f4b62d70.
    """

    __tablename__ = "alerts"
    __table_args__ = (
        # The only thing standing between one device and two identical open latches.
        # Webhook runs deliberately never take the sweep lock (docs/runs.md), so two
        # ingests of one device can be in flight at once; the opens go through
        # ON CONFLICT DO NOTHING against this index, never through `db.add()`, which
        # would bypass it silently. Partial on `closed_at IS NULL` so a re-install after
        # a close is a new row rather than a constraint violation.
        Index(
            "uq_alerts_open",
            "tenant_id",
            "kind",
            "device_id",
            "app_hash",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        # The read: the open list in time order, without touching closed rows.
        Index("ix_alerts_open", "tenant_id", "opened_at", postgresql_where=text("closed_at IS NULL")),
        # `alerts.opened_24h` counts rows that have since closed, so it cannot ride the
        # partial index above. Named for the window it serves, because `ix_alerts_open`
        # and `ix_alerts_opened` beside each other is a trap in an EXPLAIN.
        Index("ix_alerts_opened_window", "tenant_id", "opened_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    # `kind` and `app_hash` carry no index of their own, deliberately. Both are inside
    # `uq_alerts_open` as `(tenant_id, kind, device_id, app_hash)`, whose leading columns
    # serve the kind filter and whose whole width serves the close; a second copy of each
    # would be pure write cost on the path that has to move 40k devices in ten minutes,
    # and `kind` has one distinct value today besides. `device_id` keeps its index: the
    # CASCADE from `devices` and the closed-row history read both need it, and neither can
    # use a partial index.
    #
    # The closed vocabulary lives in `app.alerts.service.KINDS`, documented in
    # docs/alerts.md. Stored as a string rather than a Postgres enum so a later kind is a
    # tuple entry and a doc row, never a migration on a type.
    kind: Mapped[str] = mapped_column(String(32))
    # `high | normal | low` — `app.changes.policy.LEVELS`, reused rather than a minted
    # `severity` (#229). The product already has one word for how much a thing matters.
    level: Mapped[str] = mapped_column(String(8))
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    # The app *identity* (md5(name:bundle_id)), never `version_hash`: a version bump is
    # not a new app, and keying this on the build would make every update an alert.
    app_hash: Mapped[str] = mapped_column(String(32))
    app_name: Mapped[str] = mapped_column(String(255))
    bundle_id: Mapped[str] = mapped_column(String(255))

    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    closed_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    # WHICH of the two closes this was (#476) — `app.alerts.service.CLOSE_REASONS`. The app
    # went, or the Mac left the fleet; nothing else distinguishes them afterwards, since the
    # second close deletes nothing. NULL on rows closed before 2026-09-16 — "no reason was
    # recorded", deliberately not back-filled into a claim nobody made. Migration c3f8a1d7e964.
    closed_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


# --- The finding ledger ---------------------------------------------------------------


class DeviceFinding(Base):
    """One finding on one Mac as an interval: when this pod first detected it, and when it stopped
    (#590, ruled in #589; §6). Written only by `app.core.findings`, argued in `c5a2e9b71f34`. The
    carrier is the **title**, never the build, and an **open row means "still detected as of that
    Mac's last observation"**, so `last_observed_at` is NULL until the close."""

    __tablename__ = "device_findings"
    __table_args__ = (
        # The grain — NOT partial on `resolved_at IS NULL` the way `uq_alerts_open` is: a finding
        # that comes back is the SAME one, so the reopen keeps the row and its clock.
        UniqueConstraint("device_id", "carrier_key", "finding_id", name="uq_device_finding"),
        # "Which Macs carry CVE-X, and which still do" (#591), `resolved_at` last so open is a prefix.
        Index("ix_device_findings_finding", "tenant_id", "finding_id", "resolved_at"),
        Index(
            "ix_device_findings_open_build",
            "tenant_id",
            "build_key_full",
            postgresql_where=text("resolved_at IS NULL"),
            postgresql_include=["first_observed_at"],
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    carrier_key: Mapped[str] = mapped_column(String(67))
    finding_id: Mapped[str] = mapped_column(String(32))
    build_key_full: Mapped[str] = mapped_column(String(67))

    first_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    capped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    first_seen_basis: Mapped[str] = mapped_column(String(16))


# --- The posture snapshot -------------------------------------------------------------


class PostureSnapshot(Base):
    """One fleet-level number, captured as the last act of a closed full sweep — the
    tape #102 starts at launch, because history not recorded can never be backfilled.

    One row per metric per capture, never a wide row and never a JSON blob: the key
    vocabulary grows by INSERT, and every key's history reads as one indexed scan.
    Definitions are frozen per key in docs/posture-snapshot.md — a definition change
    mints a new key rather than quietly bending an old one's history.

    `full_sweep_run_id` is the run whose close stamped this capture, success and
    failure alike (a failed night's DB state is real, and the failed run id is what
    makes staleness visible). SET NULL on delete because runs are purged after 30 days
    while these rows are the durable history that outlives them.

    `value` is NUMERIC and always present: an absent row means the metric did not
    apply that night (e.g. `outbox.oldest_pending_age_s` with an empty queue), never
    that it was zero — zero is written as 0.

    `platform` names the population the number counted (#230). Eighteen of the active
    keys mean something different once a sweep observes more than Macs, and a key
    cannot be redefined after the fact, so the population is recorded in the row
    rather than inferred from the era it was written in. `app.core.posture` stamps it;
    the vocabulary and the reserved `all` roll-up are in docs/posture-snapshot.md.
    """

    __tablename__ = "posture_snapshot"
    __table_args__ = (
        # One row per key per capture per population. Its backing index carries the
        # series read shape as well — one key's history for one tenant for one
        # population, in time order — so there is no separate index beside it.
        UniqueConstraint("tenant_id", "metric_key", "platform", "captured_at", name="uq_posture_snapshot_capture"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    metric_key: Mapped[str] = mapped_column(Text)
    platform: Mapped[str] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    full_sweep_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), nullable=True, index=True
    )


class ExplainSettings(Base):
    __tablename__ = "explain_settings"
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    provider: Mapped[str | None] = mapped_column(String(32))
    sources: Mapped[list[str]] = mapped_column(JSONB)


class InventorySummarySettings(Base):
    """Inventory's explicit provider choice, independent of interactive AI (#594)."""

    __tablename__ = "inventory_summary_settings"
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    provider: Mapped[str] = mapped_column(String(32), default="apple_fm")
    automatic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    preprompt: Mapped[str] = mapped_column(String(500), default="")
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    interval_seconds: Mapped[int] = mapped_column(Integer, default=2)


class InventorySummaryState(Base):
    """Last compared allowed facts per source device; no vulnerability lifecycle claim."""

    __tablename__ = "inventory_summary_states"
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    device_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    facts: Mapped[dict] = mapped_column(JSONB)
    source_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_id: Mapped[int] = mapped_column(Integer)
    summary_status: Mapped[str] = mapped_column(String(24), default="baseline")
    short_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class AIUsageDaily(Base):
    """Tenant-scoped daily inference attempts or logical queue events."""

    __tablename__ = "ai_usage_daily"
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    feature: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    requested: Mapped[str] = mapped_column(String(200), primary_key=True)
    reported: Mapped[str] = mapped_column(String(200), primary_key=True)
    outcome: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    events: Mapped[int] = mapped_column(BigInteger, server_default="0")
    request_ms: Mapped[int] = mapped_column(BigInteger, server_default="0")
    input_tokens: Mapped[int] = mapped_column(BigInteger, server_default="0")
    input_reports: Mapped[int] = mapped_column(BigInteger, server_default="0")
    output_tokens: Mapped[int] = mapped_column(BigInteger, server_default="0")
    output_reports: Mapped[int] = mapped_column(BigInteger, server_default="0")
    cached_tokens: Mapped[int] = mapped_column(BigInteger, server_default="0")
    cache_reports: Mapped[int] = mapped_column(BigInteger, server_default="0")
    provider_ms: Mapped[int] = mapped_column(BigInteger, server_default="0")
    provider_reports: Mapped[int] = mapped_column(BigInteger, server_default="0")
    queue_wait_ms: Mapped[int] = mapped_column(BigInteger, server_default="0")
    max_queue_wait_ms: Mapped[int] = mapped_column(BigInteger, server_default="0")


class AIUsageWork(Base):
    """Logical AI work facts, including waiting and work that made no inference call."""

    __tablename__ = "ai_usage_work"
    __table_args__ = (
        Index("ix_ai_work_window", "tenant_id", "arrived_at"),
        Index("ix_ai_work_finished", "tenant_id", "finished_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    feature: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    service_id: Mapped[str] = mapped_column(String(64))
    service_label: Mapped[str] = mapped_column(String(80))
    service_kind: Mapped[str] = mapped_column(String(24))
    requested: Mapped[str] = mapped_column(String(200), server_default="")
    arrived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(32), server_default="waiting")
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AIUsageAttempt(Base):
    """Inference lifecycle facts produced by the existing usage recorder, without payloads."""

    __tablename__ = "ai_usage_attempts"
    __table_args__ = (
        Index("ix_ai_attempt_window", "tenant_id", "started_at"),
        Index("ix_ai_attempt_finished", "tenant_id", "finished_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    work_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    feature: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    service_id: Mapped[str] = mapped_column(String(64))
    service_label: Mapped[str] = mapped_column(String(80))
    service_kind: Mapped[str] = mapped_column(String(24))
    requested: Mapped[str] = mapped_column(String(200), server_default="")
    reported: Mapped[str] = mapped_column(String(200), server_default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str] = mapped_column(String(64), server_default="waiting")
    legacy_outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    work_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    attempt_number: Mapped[int] = mapped_column(Integer, server_default="1")
    fallback: Mapped[bool] = mapped_column(Boolean, server_default="false")
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wait_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    request_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    provider_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class AIUsageCoverage(Base):
    """Durable measurement boundary and recovered telemetry-write failure indication."""

    __tablename__ = "ai_usage_coverage"
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    first_measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    degraded_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_gap_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InventorySummaryMetric(Base):
    """Minute counters replace per-snapshot receipts for no-op inventory (#594)."""

    __tablename__ = "inventory_summary_metrics"
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    bucket_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), primary_key=True)
    reason: Mapped[str] = mapped_column(String(64), primary_key=True, default="none")
    count: Mapped[int] = mapped_column(Integer, default=0)


class InventorySummaryJob(Base):
    """A source-correlated summary with fixed expiry and an independent delivery event."""

    __tablename__ = "inventory_summary_jobs"
    __table_args__ = (
        Index("ix_summary_pending", "tenant_id", "status", "created_at"),
        Index("ix_summary_cache", "tenant_id", "cache_key", "status"),
        Index("ix_summary_metrics_window", "tenant_id", "provider", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    source_id: Mapped[int] = mapped_column(Integer, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reported_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    provider: Mapped[str] = mapped_column(String(32))
    automatic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    destination_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    config_key: Mapped[str] = mapped_column(String(64))
    cache_key: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[dict] = mapped_column(JSONB)
    correlation: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overloads: Mapped[int] = mapped_column(Integer, default=0)


class DeviceHistoryPoint(Base):
    """A recorded inventory state and its contemporaneous assessment, retained with the ledger (#605)."""

    __tablename__ = "device_history_points"
    __table_args__ = (Index("ix_device_history_order", "tenant_id", "device_id", "collected_at", "id"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    span_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("observation_spans.id", ondelete="CASCADE"), index=True)
    # NULL is an assessment of held inventory, not a fabricated new source event.
    source_id: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    assessment: Mapped[dict] = mapped_column(JSONB)
    summary_status: Mapped[str] = mapped_column(String(24), default="unavailable")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    summary_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    summary_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)


class DeviceHistoryPreference(Base):
    """Up to twenty slots belonging to an account in its acting tenant, never to its email address."""

    __tablename__ = "device_history_preferences"
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    slots: Mapped[list] = mapped_column(JSONB)


class ApplicationPatchPlan(Base):
    """Tenant-owned evidence snapshot and its bounded background investigation."""

    __tablename__ = "application_patch_plans"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column(index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(160))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    research_status: Mapped[str] = mapped_column(String(24), default="not_started")
    research_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    research: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class AgentRun(Base):
    """One question asked of the agent, by one person in one organization (#1169).

    Written when the run starts and once more when it ends (`app.agent.runs`); `outcome` is NULL while
    it runs. `answer` is the checked answer and `trail` the tool calls the model asked for: no tool
    result is stored and none of the model's turns. Row-level security knows the tenant and not the
    person, so `app.agent.runs.read` is the one read, and it filters on `account_id`.

    A standing order's run (`app.agent.worker`) is a row of its author's, and `order_id` names the
    order; a question a person asked has none. The organization's daily budget for standing orders
    sums the rows that have one (`app.agent.runs.order_tokens`).
    """

    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_tenant_account_started", "tenant_id", "account_id", "started_at"),
        Index("ix_agent_runs_tenant_order_started", "tenant_id", "started_at", postgresql_where=text("order_id IS NOT NULL")),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # the run's one id, which the caller makes
    tenant_id: Mapped[uuid.UUID] = tenant_id_column()
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    question: Mapped[str] = mapped_column(String(500))
    provider: Mapped[str] = mapped_column(String(32), default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    permissions: Mapped[list] = mapped_column(JSONB)  # what the run could read with
    answer: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    trail: Mapped[list] = mapped_column(JSONB, default=list)
    model_calls: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    seconds: Mapped[float] = mapped_column(Float, default=0.0)
    answer_trimmed: Mapped[bool] = mapped_column(Boolean, default=False)
    calls_left_out: Mapped[int] = mapped_column(Integer, default=0)
    # The standing order this run was started for; no foreign key, the order can go first.
    order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


class AgentOrder(Base):
    """A standing order: one question the agent asks again every 24 hours for the person who kept it (#1169).

    Kept from a run of that person's that had just ended `answered`, never from typed text
    (`app.agent.orders`). The row is what stands in for a sign-in when nobody is signed in: the
    account, its home organization, and how that session had signed in, when that session was
    made, the credential generation and the read permissions as they stood at the keep or the
    last renewal. `last_answer` is the checked facts of the last run that ended `answered`, which
    the next one is compared with.
    `last_answer_permissions` is what that run read with, which can be less than `permissions`; a
    read of the answer refuses a person who no longer holds all of it.

    Row-level security knows the tenant and not the person. Every read and write that is a
    person's own filters on `account_id`.
    """

    __tablename__ = "agent_orders"
    __table_args__ = (
        Index("ix_agent_orders_tenant_account", "tenant_id", "account_id"),
        Index("ix_agent_orders_tenant_state_next_run", "tenant_id", "state", "next_run_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column()
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    # Where the account's own row is: a member of this organization can have another as home.
    home_tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenants.id", ondelete="RESTRICT"))
    author_label: Mapped[str] = mapped_column(String(320))  # the email as it was, as an audit actor's label is kept
    question: Mapped[str] = mapped_column(String(500))
    from_run_id: Mapped[uuid.UUID] = mapped_column(Uuid)  # the run it was kept from; no foreign key, the run's row goes first
    # How the session that kept or last renewed it had signed in, as `UserSession.auth_method` holds it:
    # what the second-factor rule asks of a sign-in, kept because an order's run has no session to ask.
    auth_method: Mapped[str] = mapped_column(String(32))
    # When that session was made, as `UserSession.created_at` holds it: what an administrator's
    # removal of the author's second factor or passkeys is compared with (`Account.sessions_ended_at`),
    # kept because the session's own row goes a day after it ends.
    session_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    credential_generation: Mapped[int] = mapped_column(Integer)
    permissions: Mapped[list] = mapped_column(JSONB)  # the most a run of this order may read with
    state: Mapped[str] = mapped_column(String(16), default="active")
    state_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # When an administrator stopped it: a stopped order goes 30 days after this (`app.agent.orders.purge`).
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    renewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ask_again: Mapped[bool] = mapped_column(Boolean, default=False)  # the one run owed after an interruption
    last_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    misses: Mapped[int] = mapped_column(Integer, default=0)
    last_answer: Mapped[list] = mapped_column(JSONB)
    last_answer_permissions: Mapped[list] = mapped_column(JSONB)  # what the run that gave `last_answer` read with
    last_answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentFinding(Base):
    """What differed between two checked answers to one standing order (#1169).

    `changes` is written by code from the two answers' facts: where each fact is, its value before
    and its value after, and how each was read. No words of the model's are stored. `provider`,
    `model` and `tools` say what produced the later answer. A row goes with its order, and an order
    keeps its latest 30. `run_id` has no foreign key: a run's row goes after 30 days and a finding
    can outlive it.

    Its author alone reads it. Row-level security holds the tenant and not the person, so the one
    read of this table filters on `account_id`. `permissions` is every permission either of its two
    answers was read with, so that read can refuse an author who has since lost one.
    """

    __tablename__ = "agent_findings"
    __table_args__ = (Index("ix_agent_findings_tenant_order_created", "tenant_id", "order_id", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = tenant_id_column()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_orders.id", ondelete="CASCADE"))
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    changes: Mapped[list] = mapped_column(JSONB)
    permissions: Mapped[list] = mapped_column(JSONB)  # every permission either of its two answers was read with
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(200))
    tools: Mapped[list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class SchemaRelease(Base):
    """The oldest release whose image can read this schema: one row, written only by migrations (#672).

    Global, like `vuln_library_epoch`. `init_db` reads it with plain SQL before migrating, including
    in images older than the migration that wrote it, so the names never change (docs/operations.md §5).
    """

    __tablename__ = "schema_release"
    __table_args__ = (CheckConstraint("id = 1", name="ck_schema_release_single_row"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    min_readable_release: Mapped[str] = mapped_column(String(32))
