"""Environment settings and validation shared by the API, scheduler and packaged Mac backend.

Deployment defaults live here; docker-compose.yml passes them and app/serve.py consumes
the listener settings. Tenant consent and permissions remain in their database-backed
services, rather than becoming environment overrides.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

_MAX_SESSION_LIFETIME_SECONDS = 14 * 24 * 60 * 60

# What DATABASE_URL may ask asyncpg for in external mode: `prefer`, `allow` and `disable`
# all let a connection fall back to plain text, which is the one thing that mode forbids.
_TLS_MODES = frozenset({"require", "verify-ca", "verify-full"})


class Settings(BaseSettings):
    # Validation can fail at import, before the application's log formatters are installed.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True)

    device_export_row_cap: int = Field(default=100_000, ge=1)
    # GiB an Ollama model on its MLX runner may grow past its starting size (its installed
    # size, or the least it has held when that is lower) before the inventory-summary worker
    # unloads it; 0 never unloads. Ollama has no setting of its own for this
    # (docs/inventory-summaries.md, "Ollama memory limit").
    ollama_memory_growth_limit_gib: float = Field(default=4, ge=0, le=1024)
    # What the operator states about the Mac that runs `fm serve`, for a container that cannot read
    # it: the endpoint the statement is about, how it is reached, that Mac's macOS version
    # (`sw_vers -productVersion`) and its chip (`sysctl -n machdep.cpu.brand_string`). The Mac app
    # reads its own Mac and ignores these (app.core.apple_requirements, #1185).
    apple_fm_host_endpoint: str = ""
    apple_fm_host_reach: Literal["custom", "docker_desktop"] = "docker_desktop"
    apple_fm_host_version: str = ""
    apple_fm_host_chip: str = ""
    app_name: str = "LoonInspect"
    debug: bool = False

    # Postgres only. The default targets a locally-run database on the conventional
    # port so `alembic` and a bare `uvicorn` work without env plumbing; docker compose
    # supplies the real one. There is no embedded file database to fall back to any
    # more — row-level security, the run mutex, and a queryable run log are all things
    # SQLite cannot express, which is why it was retired rather than kept as an option.
    database_url: str = "postgresql+asyncpg://looninspect_app@localhost:5432/looninspect"

    # bundled   the Postgres service shipped alongside the app in docker-compose.yml.
    # external  a PostgreSQL the operator runs (#654; docs/operations.md §8). Explicit
    #           rather than inferred from DATABASE_URL, because the two make different
    #           promises: external asks for TLS on the URL (`?ssl=require` or stricter; a
    #           database reached over a network is not the compose network) and checks the
    #           role it connected as before a migration runs (app.core.database.init_db).
    #           The bundle's sidecar made both true at first boot, so bundled checks
    #           nothing new. Named the same way since #29, when only bundled shipped.
    database_mode: Literal["bundled", "external"] = "bundled"

    cors_origins: list[str] = ["http://localhost:5173"]

    # MCP defaults to loopback. Hosted deployments explicitly name their public Host
    # headers, including a port when non-standard; browser Origins are separate.
    mcp_allowed_hosts: list[str] = ["127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*", "[::1]", "[::1]:*"]
    mcp_allowed_origins: list[str] = [
        "http://127.0.0.1",
        "http://127.0.0.1:*",
        "http://localhost",
        "http://localhost:*",
        "http://[::1]",
        "http://[::1]:*",
    ]

    encryption_key: str | None = None
    # The key the database was written under before a rotation (#144), and nothing else. Set
    # beside a new ENCRYPTION_KEY, every stored value opens under either and startup rewrites
    # the ones still under this key (app.core.rekey); unset once the log says none remain.
    # Compose passes it empty when unset, and empty means unset (docs/operations.md §1).
    encryption_key_previous: str | None = None

    # Legacy, single-destination path. Read once at first boot to auto-create an
    # equivalent Destination row if none exist yet (see bootstrap.migrate_legacy_siem_
    # webhook) — the `destinations` table is the source of truth for everything after
    # that, including this one. Kept as a setting rather than removed so that
    # migration path keeps working for anyone upgrading with it already set.
    siem_webhook_url: str | None = None

    event_outbox_retention_days: int = 7
    # How long a dead-lettered delivery keeps its event after the ordinary window above
    # (#91). A delivery that spent its ten attempts is evidence of a gap in the trail,
    # and it is what a redrive re-sends; purged with its event at seven days, the gap was
    # permanent and invisible. Thirty days is the audit and run-log precedent.
    dead_letter_retention_days: int = 30

    # The ceiling on one Splunk HEC request body, in bytes. A `device.inventory` snapshot
    # is expanded at delivery into one HEC event per section item (app.core.hec_fanout)
    # and sent as ONE request of N concatenated events — ~90 KB for a Mac with 83 apps.
    # A device whose expansion exceeds this ceiling is sent as consecutive requests of at
    # most this many bytes, whole events only, in order (app.core.outbox); the delivery
    # succeeds only when every request does.
    #
    # The number is set against the tightest ceiling Splunk documents, with headroom:
    # Splunk Cloud Platform's service description states HEC is enabled "with a 1 MB size
    # limit on the maximum content length", and 1,000,000 bytes was Splunk Enterprise's
    # own `[http_input] max_content_length` default before it was raised to 838,860,800
    # (the value shipped in a 10.4 `limits.conf`). A request over the ceiling is refused
    # whole with HTTP 413 and would be retried ten times and dead-lettered — so the
    # default sits 10% under that 1,000,000, and the upper bound below is Enterprise's
    # shipped default. An operator on Enterprise with a large fleet of large devices may
    # raise it; nothing else about delivery changes.
    splunk_hec_max_request_bytes: int = 900_000

    # The same ceiling for the record fan-out (#306), on `runreveal`, `generic_webhook`
    # and `elastic`. A separate knob rather than a reuse of the Splunk one: an operator
    # tuning a RunReveal ingest limit should not have to set a setting named for a
    # product they do not run, and the two receivers' limits are genuinely unrelated —
    # HEC's is Splunk's `max_content_length`, a webhook's is whatever the receiver or the
    # proxy in front of it enforces. Same default, because 900 KB is a conservative body
    # size anywhere, and the same whole-records-only splitting either side of it.
    record_fanout_max_request_bytes: int = 900_000

    # How long a run may go without a heartbeat before the next minute tick or acquirer reclaims
    # it as dead. The floor is a device that takes longer than this to process: the sweep beats
    # every 15s between devices, so five minutes is twenty missed beats, not a slow one.
    # Too low steals the lock from a healthy run; too high is how long a connection stays
    # unsyncable after a hard kill.
    run_stale_after_seconds: int = 300

    # Disabled until the operator has a recovery path for a refused delivery. Jamf's
    # sender retry behavior is not assumed; scheduled sweeps may be that recovery.
    webhook_timeout_seconds: float = Field(default=0, ge=0, le=300)

    # Follows audit (30) rather than the outbox (7): the run log is what someone opens to
    # answer "did this run last month", and it is one row per run plus engine lines, not
    # a row per event per destination. See app.core.runs.purge_runs.
    run_retention_days: int = 30

    # The change log's clock (#785), and the one clock that is off unless an operator turns it
    # on: 0 keeps every `device_changes` row for ever, which is what every install has done since
    # the table existed and what a month-14 investigation needs. A value bounds the table to that
    # many days by `observed_at`, purged nightly beside the run log (app.changes.retention). The
    # ledger the change log is derived from has no clock (KNOWN_ISSUES.md §2).
    change_log_retention_days: int = 0

    # How many device failures one sweep may absorb before the whole run is failed:
    # the larger of the absolute floor and this percentage of the devices attempted so
    # far (app.mdm.service.sweep_failures_allowed, #92). The floor keeps a small fleet
    # from failing over a handful of bad devices — 1% of 200 devices is 2 — and the
    # percentage keeps 25 from reading as an outage threshold on 40,000. Settings
    # rather than constants on least-regret grounds: if either default turns out wrong
    # for a fleet, the operator corrects it with one env var instead of waiting for a
    # release.
    sweep_failure_max_absolute: int = 25
    sweep_failure_max_percent: float = 1.0

    user_agent_product_name: str = "LoonSecIO"

    # Default-off v2 paid client; tenant selection and retention must also be enabled.
    intelligence_access: bool = False
    # The v2 service ORIGIN the paid client dials (the client appends /v2/<path>): production
    # on its interim estate name, ruled 2026-09-25 (#622) — api.loonsec.io answers 403 from an
    # older account until that name is reclaimed. The collector below has its own ruling.
    intelligence_endpoint: str = "https://api.next.loonsec.io"
    # Default-off v2 contribution receipts (#622): a consenting exchange asks for a receipt
    # and withdraws it when consent ends. Needs the same two corpus flags as paid access.
    contribution_receipts: bool = False
    # Default-off coverage requests and match corrections (#692): previewing and sending a case
    # need it as well as paid access, and it stays off at v2.0.0 where paid access is on (ruled
    # 2026-09-27). A case's list, status and withdrawal never read it.
    intelligence_submissions: bool = False

    # Where the daily exchange posts. The default is the production collector on its interim
    # estate name (ruled 2026-09-25 with the origin above; the 2026-09-18 ruling had kept the
    # reclaimed-later name here). Tests and hosted pods point it elsewhere; a pod on the old
    # default reads `403 Missing Authentication Token` from an older account, not a collector.
    sharing_endpoint: str = "https://api.next.loonsec.io/v1/exchange"

    # Where the Jamf patch catalog is pulled from (app.mdm.patch.jamf_catalog). The
    # default is Jamf's public patch server, unchanged from the module constant this
    # replaced (#382). A setting rather than a constant for the same reason
    # sharing_endpoint is one: the address of something this container dials is
    # configuration, and the catalog may one day arrive by the vulnerability epoch's
    # reserved `catalog` section instead of being pulled at all (LoonVD-Internal's
    # sharedAssets/contract/epoch.md, the published format docs/vulnerabilities.md
    # points at). docker-compose.yml passes it like every other setting (#707), but a
    # second source will be chosen by which CatalogSource is in use, not by editing
    # this URL. A value that is not an address is refused with a sentence that names
    # this variable, not a traceback (app/mdm/patch/jamf_catalog.py,
    # docs/troubleshooting.md section 6).
    jamf_patch_base_url: str = "https://jamf-patch.jamfcloud.com/v1"

    # Hard kill switch for community data sharing (docs/data-sharing.md), for fleet
    # and air-gapped deployments: false wins over any tier stored in the database,
    # and the UI shows the override as the reason the control is locked.
    community_sharing: bool = True

    # #621's storage foundation only. Keep accumulation off until tenant selection and
    # safe pruning ship; enabling this retains each imported projection without expiry.
    # This neither changes consent nor grants access to a retained release.
    vuln_release_retention: bool = False
    # Dormant v2 serving path; enable only for development until #621 is complete.
    vuln_tenant_selection: bool = False

    # LoonSec's patch-policy reference document (#614), read from a file instead of from the
    # daily exchange: the air-gapped path. Empty (the default) is the exchange's link. A path
    # here is read at startup and again whenever the file changes, and the exchange then
    # downloads no patch-policy data at all. The same checks apply either way, and so does the
    # per-organization tier gate (app.core.patch_policy_feed; docs/troubleshooting.md §32).
    patch_policy_feed_file: str = ""

    # Daily check of this build against the latest published release, so the UI can say
    # when one is available (#407). UPDATE_CHECK=false turns the outbound call off
    # entirely (see issue #43), and Settings > Support then says so.
    update_check: bool = True
    # Where that check asks (#819). Empty is LoonSec's update service, `https://api.next.loonsec.io/v1/update`,
    # sent one POST of five keys (app.core.update_check), as is any value ending `/v1/update`. Any other is the
    # base of a GitHub-shaped repository API (GitHub's own, which keeps the notice and is not counted, is
    # `https://api.github.com/repos/LoonSecIO/LoonInspect`), asked as v1.1.0 asks it, with no body: the check
    # asks `<base>/releases/latest` for `tag_name`, then
    # `<base>/compare/<tag>...<build sha>` for `status` and `base_commit.sha`. Whichever is asked, the release
    # link the notice gives is LoonSecIO/LoonInspect's page for the tag, built by the instance: never a link
    # the answer names (`html_url`, LoonSec's `latest.url`).
    update_check_url: str = ""
    # Sent as that check's `kind`: `mac-app` once LoonInspect.app's shell sets it (#820), else `container`. An identity,
    # which app.serve also reads: `mac-app` has nothing in front of it, so it believes no X-Forwarded-For.
    instance_kind: Literal["container", "mac-app"] = "container"
    # Who installs this instance's updates (#1115): `mdm` once LoonInspect.app's shell reads a configuration profile
    # that sets UpdateAuthority to MDM in io.loonsec.looninspect, and passes it here with UPDATE_CHECK=false; else `app`.
    # With `mdm` the check asks nothing, whatever UPDATE_CHECK says, and its status names the organization (`managed`).
    update_authority: Literal["app", "mdm"] = "app"

    # Every timed loop in `app.main`, on or off for this process. False is how a second
    # container is made web-only: it still serves the UI, the API and the work a request
    # starts, and stops doing anything on a clock. Leaving it true on more than one is
    # safe for the outbox — #467's per-tenant advisory lock refuses the second — and
    # docs/operations.md §7 is which loops that covers and which it does not.
    scheduler_enabled: bool = True
    # When a new Jamf connection's default sweep runs (app.mdm.collections), and the zone
    # of the scheduler's own nightly jobs. Checked here since #707 put them in .env's reach:
    # a zone the scheduler cannot load stopped the app at import with a traceback naming no
    # variable, and an hour or minute out of range surfaced as a 500 on adding a connection.
    sync_hour: int = 1
    sync_minute: int = 0
    sync_timezone: str = "America/Chicago"

    log_level: str = "INFO"
    # "auto" resolves to console locally and JSON in a container — see
    # resolved_log_format. Set explicitly to override either way.
    log_format: Literal["auto", "json", "console"] = "auto"

    # Sliding idle timeout: refreshed on each authenticated request, so this is time
    # since last activity rather than time since login. The browser's cookies slide
    # with it — activity re-issues both auth cookies with a fresh Max-Age (see
    # app.core.auth._authenticate_session), so the browser keeps presenting the
    # session for as long as the server would accept it. 0 disables idle expiry
    # entirely; any other value must be between 60s and 14 days.
    session_lifetime_seconds: int = 3600

    # Optional non-interactive bootstrap for automated deployments. When both are set,
    # the first-run claim flow is skipped and this admin is created at startup.
    initial_admin_email: str | None = None
    initial_admin_password: str | None = None

    # A template, not a literal path: the tenant is inserted as a directory above the
    # filename, so this becomes ./data/audit/<tenant-id>/audit.jsonl, with a `system`
    # directory for records belonging to no tenant. See app.core.audit.audit_path_for.
    #
    # Relative on purpose. The container's WORKDIR is /app and the data volume mounts
    # at /app/data, so this resolves onto the volume with no env var needed — which
    # matters, because audit written anywhere else is destroyed on the next
    # `docker compose up --build`.
    audit_log_path: str = "./data/audit/audit.jsonl"
    sofa_cache_dir: str = "./data/sofa"
    audit_retention_days: int = 30

    host: str = "0.0.0.0"
    port: int = 8001

    # off          plain HTTP (default — unchanged behaviour)
    # self-signed  generate a certificate on first boot and persist it
    # provided     serve from a mounted certificate and key
    tls_mode: Literal["off", "self-signed", "provided"] = "off"
    tls_cert_path: str = "./data/certs/server.crt"
    tls_key_path: str = "./data/certs/server.key"
    tls_hostname: str = "localhost"

    # Which peer addresses may set X-Forwarded-For/-Proto. Defaults to uvicorn's own
    # default of localhost only: trusting an arbitrary peer's forwarded headers lets
    # anyone who can reach the port forge the client IP recorded in the audit log, and
    # pick the row the sign-in lockout counts on. Behind a reverse proxy, set this to the
    # proxy's address or subnet; "*" (or a /0 network) is accepted with a warning at start
    # (app.serve). LoonInspect.app (INSTANCE_KIND=mac-app) believes no forwarded header at all.
    forwarded_allow_ips: str = "127.0.0.1"

    # How long an idle connection is held open for the client's next request, in seconds
    # (uvicorn's `timeout_keep_alive`; the default is uvicorn's own). Behind a reverse
    # proxy or load balancer, set it above the proxy's idle timeout (#399): the proxy
    # holds its connections to the app open that long and reuses them, and a request it
    # sends down one the app has already closed never arrives — the client gets a blank
    # 502 from a healthy app, with no line in the app's log. An AWS ALB idles 60 s by
    # default; pods-ingress runs 130 s (#401), so a pod sets 135.
    keep_alive_timeout_seconds: int = 5

    # The Addigy preview (#1228): whether an Addigy connection can be added, and whether Addigy is contacted at all. Off
    # stops every Addigy read, scheduled ones included, and leaves what was collected (docs/addigy-preview.md).
    addigy_preview: bool = False

    # Lets an MDM connection's base_url be plain http. Off by default: the Jamf
    # client-credentials POST carries the client secret in its body, so http hands it
    # to anyone on the path. On rather than absent because a lab Jamf Pro on an
    # operator's own network is a real thing to point this at — but it has to be a
    # decision someone made, not a URL that happened to save (#131). See
    # app.core.egress.
    allow_insecure_mdm_base_url: bool = False

    # Legacy destination transport default. A saved per-destination choice takes
    # precedence. Host permissions are separate; HTTP still exposes credentials.
    allow_insecure_destination_url: bool = False
    # JSON array of exact hosts/IPs. Empty preserves the existing host policy.
    destination_allowed_hosts: list[str] = []

    @field_validator("destination_allowed_hosts")
    @classmethod
    def _validate_destination_hosts(cls, values: list[str]) -> list[str]:
        result = []
        for value in values:
            host = value.strip().lower().rstrip(".")
            try:
                host = str(ipaddress.ip_address(host))
            except ValueError:
                if (
                    not host
                    or len(host) > 253
                    or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split("."))
                ):
                    raise ValueError(
                        "DESTINATION_ALLOWED_HOSTS requires exact hostnames or IPs, without URLs, ports or wildcards"
                    ) from None
            result.append(host)
        return result

    # Marks the session cookie Secure. On by default because the alternative fails
    # silently in the dangerous direction. Browsers refuse Secure cookies over plain
    # HTTP everywhere except localhost, so turn this off *only* for a deliberate
    # plain-HTTP deployment — see the startup warning in app.serve.
    secure_cookies: bool = True

    # The one knob (#186, ruling 3 on #133): off suppresses all five headers
    # SecurityHeadersMiddleware stamps, HSTS included, or it is not one knob. On by
    # default — none of X-Content-Type-Options, X-Frame-Options, Referrer-Policy or
    # Permissions-Policy can break a same-origin SPA with zero embeds, and CSP (the one
    # header here that could) is deliberately not in this cut (see #187).
    security_headers: bool = True

    # Content-Security-Policy (#187): a value, not a second knob. Empty — the default,
    # and what docker-compose passes when the variable is unset — emits the app's own
    # two policies (SecurityHeadersMiddleware). `off` emits no CSP and keeps the other
    # headers, for the operator whose deployment it broke. Anything else is emitted
    # verbatim on every response: it *replaces* the policy rather than extending it,
    # which is the escape hatch for the one fact the backend cannot know — a frontend
    # rebuilt with VITE_API_BASE_URL pointing off-origin needs a wider connect-src.
    content_security_policy: str = ""

    # The HSTS relay's argument, not a second knob (#186, ruling 4 on #133): the app
    # cannot know whether this hostname will still terminate valid HTTPS in six months,
    # only the operator can, so unlike the other four headers this one is never on by
    # default. 0 means never emit — the repo's existing sentinel idiom, see
    # session_lifetime_seconds above. Any positive value is copied verbatim into
    # `Strict-Transport-Security: max-age=<n>`; includeSubDomains and preload are never
    # emitted and are not configurable — no code path here can produce either.
    hsts_max_age: int = 0

    @field_validator("hsts_max_age")
    @classmethod
    def _validate_hsts_max_age(cls, value: int) -> int:
        if value < 0:
            raise ValueError("hsts_max_age must be >= 0 (0 disables HSTS entirely)")
        return value

    @field_validator("database_url")
    @classmethod
    def _require_asyncpg(cls, value: str) -> str:
        if value.startswith("postgresql+asyncpg://"):
            return value
        raise ValueError("database_url must be a postgresql+asyncpg:// URL. SQLite is no longer supported (see #29).")

    @model_validator(mode="after")
    def _external_asks_for_tls(self) -> Settings:
        if self.database_mode != "external":
            return self
        query = parse_qs(urlsplit(self.database_url).query)
        if "sslmode" in query:
            raise ValueError(
                "DATABASE_URL: asyncpg spells the TLS parameter `ssl`, not `sslmode` — use "
                "?ssl=require (or verify-ca / verify-full, with a root certificate)"
            )
        if (query.get("ssl") or [""])[0] not in _TLS_MODES:
            raise ValueError(
                "DATABASE_MODE=external requires DATABASE_URL to ask for TLS: append ?ssl=require "
                "(or verify-ca / verify-full, with a root certificate) to the URL. A database you run "
                "is reached over a network the bundle never crosses, and a plain connection hands the "
                "application role's password to anyone on the path."
            )
        return self

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in _LOG_LEVELS:
            raise ValueError(f"log_level must be one of {sorted(_LOG_LEVELS)}, got {value!r}")
        return normalized

    @field_validator("audit_retention_days")
    @classmethod
    def _validate_audit_retention(cls, value: int) -> int:
        if 1 <= value <= 3650:
            return value
        raise ValueError("audit_retention_days must be between 1 and 3650")

    @field_validator("event_outbox_retention_days")
    @classmethod
    def _validate_outbox_retention(cls, value: int) -> int:
        if 1 <= value <= 3650:
            return value
        raise ValueError("event_outbox_retention_days must be between 1 and 3650")

    @field_validator("dead_letter_retention_days")
    @classmethod
    def _validate_dead_letter_retention(cls, value: int) -> int:
        if 1 <= value <= 3650:
            return value
        raise ValueError("dead_letter_retention_days must be between 1 and 3650")

    @field_validator("run_retention_days")
    @classmethod
    def _validate_run_retention(cls, value: int) -> int:
        if 1 <= value <= 3650:
            return value
        raise ValueError("run_retention_days must be between 1 and 3650")

    @field_validator("change_log_retention_days")
    @classmethod
    def _validate_change_log_retention(cls, value: int) -> int:
        if value == 0 or 1 <= value <= 3650:
            return value
        raise ValueError("change_log_retention_days must be 0 (keep the change log for ever) or between 1 and 3650")

    @field_validator("splunk_hec_max_request_bytes")
    @classmethod
    def _validate_splunk_hec_max_request_bytes(cls, value: int) -> int:
        # The floor is one sub-event with room to spare (a sub-event is ~1 KB); the ceiling
        # is Splunk Enterprise's shipped `max_content_length`. A single event larger than
        # the ceiling is still sent, alone — the setting bounds requests, not events.
        if 4_096 <= value <= 838_860_800:
            return value
        raise ValueError("splunk_hec_max_request_bytes must be between 4096 and 838860800")

    @field_validator("record_fanout_max_request_bytes")
    @classmethod
    def _validate_record_fanout_max_request_bytes(cls, value: int) -> int:
        # Same bounds and the same reasoning as the HEC ceiling above: the floor is one
        # record with room to spare, and a single record larger than the ceiling is still
        # sent, alone — the setting bounds requests, not records.
        if 4_096 <= value <= 838_860_800:
            return value
        raise ValueError("record_fanout_max_request_bytes must be between 4096 and 838860800")

    @field_validator("run_stale_after_seconds")
    @classmethod
    def _validate_run_stale_after(cls, value: int) -> int:
        if 60 <= value <= 86400:
            return value
        raise ValueError("run_stale_after_seconds must be between 60 and 86400")

    @field_validator("sweep_failure_max_absolute")
    @classmethod
    def _validate_sweep_failure_max_absolute(cls, value: int) -> int:
        # 0 is legal and means "no absolute allowance — the percentage alone decides".
        if 0 <= value <= 1_000_000:
            return value
        raise ValueError("sweep_failure_max_absolute must be between 0 and 1000000")

    @field_validator("sweep_failure_max_percent")
    @classmethod
    def _validate_sweep_failure_max_percent(cls, value: float) -> float:
        if 0.0 <= value <= 100.0:
            return value
        raise ValueError("sweep_failure_max_percent must be between 0.0 and 100.0")

    @field_validator("session_lifetime_seconds")
    @classmethod
    def _validate_session_lifetime(cls, value: int) -> int:
        if value == 0 or 60 <= value <= _MAX_SESSION_LIFETIME_SECONDS:
            return value
        raise ValueError(
            f"session_lifetime_seconds must be 0 (never idle out) or between 60 and {_MAX_SESSION_LIFETIME_SECONDS} (14 days)"
        )

    @field_validator("keep_alive_timeout_seconds")
    @classmethod
    def _validate_keep_alive_timeout(cls, value: int) -> int:
        if 1 <= value <= 600:
            return value
        raise ValueError(
            "KEEP_ALIVE_TIMEOUT_SECONDS must be between 1 and 600 seconds. Behind a reverse proxy "
            "or load balancer, set it above the proxy's idle timeout — a proxy's idle timeout "
            "must be shorter than the app's keep-alive, or the proxy reuses a connection the "
            "app already closed and answers 502."
        )

    @field_validator("sync_hour", "sync_minute")
    @classmethod
    def _validate_sync_time(cls, value: int, info: ValidationInfo) -> int:
        top = 23 if info.field_name == "sync_hour" else 59
        if 0 <= value <= top:
            return value
        raise ValueError(f"{str(info.field_name).upper()} must be between 0 and {top}")

    @field_validator("sync_timezone")
    @classmethod
    def _validate_sync_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(
                f"SYNC_TIMEZONE must be a canonical tz database name in Area/Location form, "
                f"such as America/Chicago or UTC; {value!r} did not resolve. The shipped image "
                f"has no tzdata-legacy package, so a legacy alias such as US/Central or "
                f"CST6CDT is a real tz database name that is not loaded here — use the "
                f"canonical Area/Location form"
            ) from None
        return value

    @property
    def resolved_log_format(self) -> str:
        if self.log_format != "auto":
            return self.log_format
        return "console" if self.debug else "json"


settings = Settings()
