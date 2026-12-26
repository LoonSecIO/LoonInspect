# LoonInspect Auth & Logging Design

Status: **implemented through Phase 6** (§8) — originally a proposal · Target: v1 local accounts + RBAC + audit log, built so OIDC/Okta drops in without a rewrite. One §3.1 mitigation is outside that scope and is **designed, not built** — `local_login_policy` appears in this document and nowhere in the code (audited in #303, re-checked 2026-09-16).

---

## 1. Problem

> **Status note (2026-08-29).** This section is the problem as it stood before Phase 1 landed, kept as written because it is why everything below exists. Every route now sits behind §4.4's default-deny, and the app has since moved from `:8000` to `:8001`. "Today" here means the day this was drafted.

Today every route is unauthenticated. `main.py` mounts six routers with no guard, which means anyone who can reach `:8000` can read and rewrite MDM connection credentials (`/api/mdm/connections`), flip feature flags, and read the full device inventory. For a tool whose whole job is holding Jamf API secrets, that's the highest-severity open item in the repo.

Three things need to be true when we're done:

1. Nothing is reachable without an authenticated principal, **by default** — not "by remembering to add a decorator."
2. Adding Okta/OIDC later changes *configuration and one new identity row type*, not the account model, the session model, or the role model.
3. Every security-relevant action is attributable to a specific principal, durably, in a form that survives an email change.

---

## 2. Non-negotiable design constraints

| Constraint | Consequence |
| --- | --- |
| OIDC is coming fast | No credential fields on the account row; identity is a separate table |
| Break-glass must always work | Local password login survives "SSO required" mode, by design, loudly audited |
| Native macOS client planned | Bearer-token path must exist alongside cookies from day one |
| Self-hosted / air-gapped installs | Must boot and be usable with zero external dependencies |
| Webhooks are called by Jamf, not a browser | `/webhooks/*` can never sit behind a session cookie; it carries its own per-connection credential (§4.7) |
| Scheduler jobs have no user | The actor model needs a first-class `system` principal |

---

## 3. Data model

### 3.1 The regret analysis

These are the specific choices that make OIDC painful if you get them wrong. Each row is a decision we're making *now* to avoid a migration later.

| Naive choice | What breaks when Okta arrives | What we do instead |
| --- | --- | --- |
| `account.password_hash` column | OIDC users have no password; column is either NOT NULL (broken) or nullable-with-`if None` checks everywhere. Can't represent an account with *both* a password and an Okta identity — which is exactly what break-glass is. | `auth_identity` table, one row per (account, method). An account may hold several. |
| Email as the join key | IdPs change emails (name changes, domain migrations). Sessions and audit events pointing at an email lose their history. Matching an OIDC login to a local account *by email* is account takeover if the IdP doesn't verify emails. | Immutable `account.id` (UUID). OIDC identity keyed on `(issuer, subject)`, never email. Email is a mutable attribute. |
| `account.role` column | SCIM/OIDC group sync overwrites manually granted roles, and you can't tell an IdP-derived grant from a human one — so the sync silently demotes your break-glass admin. | `account_role` rows carrying `source` (`manual` \| `oidc_group` \| `scim`). A sync only touches rows of its own source. |
| Session row that assumes password login | No way to record *how* someone authenticated, which blocks per-method audit, step-up MFA, and IdP backchannel logout. | Session references `identity_id` + `auth_method`, with a nullable `idp_session_id` reserved for backchannel logout. |
| Hard-deleting accounts | SCIM deprovision is `active: false`, not DELETE. Deleting also strands the `actor_id` on every historical audit event, so past actions become unattributable. | `status` enum; accounts are never hard-deleted. |
| Global "disable local login" boolean | Turning on SSO enforcement bricks your break-glass account. | `local_login_policy` = `enabled` \| `break_glass_only` \| `disabled`, with `is_break_glass` accounts exempt from the last two. **Designed, not built (#303)** — alone among the rows in this table it is still only a design, so `is_break_glass` ships with no enforcement mode to be exempt from. |
| `if account.role == "admin"` in endpoints | Every new role means editing every endpoint. | Endpoints depend on **permissions**; roles are named bundles of permissions. New role = data, not code. |
| SCIM bearer token owned by a person | That admin is eventually deprovisioned *by Okta*, which kills the token Okta was using to tell us about deprovisioning. Provisioning stops silently and can't be fixed through the broken path. | `is_service_account` flag; the SCIM token belongs to a non-human principal. §3.5 |
| Reusing the OIDC `sub` as SCIM's `externalId` | They're distinct values, and a SCIM identity can exist before the user has ever logged in — so `auth_identities.subject` may be empty when SCIM first needs to correlate. | Dedicated `account.external_id`, unique per `external_source`. §3.5 |
| Assuming SCIM `userName` == email | Okta can map `userName` to `samAccountName`/UPN. On a mismatch every sync creates duplicate accounts. | Nullable unique `account.username`. §3.5 |

### 3.2 Tables

Written in the repo's existing `Mapped`/`mapped_column` idiom, to land in `app/models/schema.py`.

```python
class Account(Base):
    """A LoonInspect operator. Distinct from the MDM-synced end users on the Users
    page — those are people who own devices, these are people who log in here."""
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # uuid4
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|disabled|invited

    # SCIM's required unique login identifier. Usually the email, but Okta can map it
    # to samAccountName or similar — so it can't be assumed equal to email. See §3.5.
    username: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)

    # Break-glass accounts keep local password login even under SSO enforcement,
    # and every authentication by one is logged at WARNING and audited. (§3.3: the
    # SIEM half of that is designed, not built.)
    is_break_glass: Mapped[bool] = mapped_column(Boolean, default=False)

    # Non-human principals (the SCIM bearer token's owner, CI, the macOS app's
    # service identity). Never authenticate interactively, never IdP-managed. §3.5.
    is_service_account: Mapped[bool] = mapped_column(Boolean, default=False)

    # Set when an external system (SCIM) owns this record's lifecycle, plus that
    # system's own identifier for the user (SCIM `externalId`) — which is NOT
    # necessarily the OIDC `sub`. See §3.5.
    external_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # __table_args__ = (UniqueConstraint("external_source", "external_id"),)

    created_at / updated_at / last_login_at

    # Moved on by disable, an admin reset and a password change; every session and
    # token carries the one it was minted under (Phase 5 notes, 2026-12-09).
    credential_generation: Mapped[int] = mapped_column(Integer, default=0)
    # Written by an administrator's removal of this account's second factor or of its
    # passkeys, and by nothing else: the latest moment a session they ended was made.
    # A standing order kept or renewed from one of those is held (§4.11, 2026-12-21).
    sessions_ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthIdentity(Base):
    """One way an account can authenticate. Password today; 'oidc' rows join the
    same account later without touching the account row."""
    __tablename__ = "auth_identities"
    __table_args__ = (UniqueConstraint("provider", "subject"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)

    provider: Mapped[str] = mapped_column(String(64))   # "local" | "oidc:okta" | ...
    subject: Mapped[str] = mapped_column(String(255))   # local: account_id; oidc: the `sub` claim

    secret_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)  # argon2id, local only
    password_changed_at / last_used_at


class AccountRole(Base):
    __tablename__ = "account_roles"
    __table_args__ = (UniqueConstraint("account_id", "role", "source"),)

    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), primary_key=True, default="manual")
    granted_by: Mapped[str | None]
    granted_at: Mapped[datetime]


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # sha256
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    identity_id: Mapped[str | None] = mapped_column(ForeignKey("auth_identities.id"))
    auth_method: Mapped[str] = mapped_column(String(32))  # password | oidc

    idp_session_id: Mapped[str | None]   # reserved: OIDC backchannel logout
    ip / user_agent
    created_at / last_seen_at / expires_at / revoked_at
    credential_generation   # the account's when minted; live only while still the account's


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # May point at a service account rather than a person — that's how the SCIM
    # bearer token avoids dying with its creator. See §3.5.
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # sha256
    scopes: Mapped[list] = mapped_column(JSON, default=list)  # [] = inherit account's permissions
    expires_at / last_used_at / revoked_at
    credential_generation   # the minting session's; same rule as a session's


# Audit events are NOT a table — they're an append-only JSONL file on the data
# volume with a 30-day TTL. See §6.4.
```

### 3.3 Why `is_break_glass` earns a column

The failure mode we're designing against: org turns on "require SSO," the IdP then has an outage or a misconfiguration, and nobody can log in to the tool that manages their fleet's security posture. Reserving one flagged local account that is *permanently* exempt from SSO enforcement is the standard answer (Okta and AWS both push this pattern for their own admin surfaces).

The cost of the exemption is that it must be impossible to use quietly: every break-glass authentication writes an audit event at high severity **and** streams to the SIEM immediately, so the use shows up in the customer's alerting rather than only in our UI. **The second half of that is designed, not built (#303)** — the audit event and its WARNING log line ship (`api/auth.py` raises the "login succeeded" line to WARNING and records `break_glass` on `LOGIN_SUCCEEDED`), but no `audit.*` event type is in the outbox's `KNOWN_EVENT_TYPES`, so a break-glass login reaches the audit file and the container's stdout and goes no further. §6.6 states the same gap generally; until it closes, the alerting this paragraph asks for is a rule on that WARNING line wherever the operator collects stdout.

### 3.4 OIDC account linking — decided: auto-link on verified email

When `alice@corp.com` first signs in through Okta and a local account with that email already exists, we link them automatically **only if the IdP asserts `email_verified: true`**. Resolution order:

1. Match `auth_identities` on `(issuer, subject)` → done, this is a returning user.
2. No match → look up `accounts` by the `email` claim.
   - Found **and** `email_verified` is true → create an `AuthIdentity` row joining the existing account. Audit as `auth.identity.linked`.
   - Found and `email_verified` is false or absent → **reject the login** and surface it to an admin. Do not link, do not silently create a duplicate.
   - Not found → JIT-provision a new account with the **Viewer** role, audited as `account.provisioned.jit`. Least privilege on auto-provisioning: anyone the IdP vouches for gets in, but an admin decides who becomes an Analyst or Auditor.

The `email_verified` gate is the whole point. Without it, anyone who can set an unverified email attribute in the IdP — or in *any* IdP we're configured to trust — inherits an existing LoonInspect account along with its roles. That's a direct path to the break-glass admin. The claim is cheap to check and turns a takeover into a failed login.

Two consequences to keep in mind when this ships: linking must be an audit event, since it's a privilege-transfer moment; and because §3.1 keys identities on `(issuer, subject)` rather than email, a later email change on either side doesn't unlink or re-link anything.

### 3.5 SCIM forward-compatibility

OIDC and SCIM look similar and are not. OIDC is *authentication* — user-initiated, login-time, JIT. SCIM is *provisioning* — Okta-initiated, out-of-band, full CRUD lifecycle that happens whether or not the person ever logs in. Four things follow from that, and they're all cheap now.

**1. The SCIM bearer token must belong to a service account, not a person.**

Okta authenticates to our SCIM endpoint with a bearer token. The obvious implementation — an admin creates a personal API token and pastes it into Okta — sets up a circular failure: that admin eventually leaves, Okta deprovisions them, deprovisioning disables their account, disabling their account kills their tokens, and **the now-dead token was the thing Okta used to tell us about the deprovisioning**. Provisioning stops silently, and it can't be repaired through the system that broke.

The fix is one boolean: `is_service_account`. Service accounts have no interactive login, are never IdP-managed, and can't be deprovisioned by the thing that authenticates through them. Retrofitting this means reassigning a live token's owner during an outage you can't see — exactly when you least want a migration.

Give that token a narrow `scopes` value rather than the Admin role, too. A leaked SCIM credential should be able to manage accounts and nothing else — not read Jamf connection credentials.

**2. `externalId` is not the OIDC `sub`.**

SCIM clients send `externalId` on create and expect it back on every response; it's how Okta correlates its user to ours across PATCH, PUT, and DELETE. In Okta it's *often* the same value as the OIDC `sub`, but that's a coincidence of one IdP, not a guarantee — and the SCIM identity may exist before any OIDC login has happened, so `auth_identities.subject` may be empty when SCIM first needs to correlate.

Hence `account.external_id` as its own column, unique per `external_source`, indexed. Without it, SCIM PATCH-by-externalId degrades to a table scan or an email match — and email matching is the same takeover vector §3.4 exists to close.

**3. SCIM `userName` is required and unique, and isn't necessarily the email.**

`userName` is SCIM's mandatory unique login identifier, and `filter=userName eq "..."` is a query Okta will actually send. Most deployments map it to email; some map it to `samAccountName` or a UPN that differs. If we assume `userName == email` and a customer's mapping disagrees, every sync creates duplicate accounts — data corruption that's tedious to unwind, worse than the migration would have been.

A nullable unique `username` column now costs nothing. What actually needs deciding before SCIM ships is the *mapping*, not the schema.

**4. Deactivation has to cascade, immediately.**

Okta deprovision arrives as `PATCH {"active": false}` (some configs send DELETE — map both to deactivate, never hard-delete, per §3.1). The response must be synchronous and complete: set `status='disabled'`, **revoke all sessions**, and **revoke all API tokens**. A deprovisioned employee holding a valid session cookie or a personal API token is precisely the scenario SCIM was bought to prevent, and "we mark them disabled and they expire within the hour" is not an answer anyone accepts. Session revocation is a `DELETE` against §3.2's session table — trivial, but only if it's designed as part of deactivation rather than remembered later.

The same holds for standing orders: today Settings › Accounts stops them in the disable's own transaction, by calling `end_for_account` (`agent/orders.py`, §4.11), so a disable from anywhere else has to call it too.

**Also: SCIM-owned fields become read-only in our UI.** `external_source` already marks these accounts. Without the rule, an admin edits a display name locally, the next sync silently reverts it, and the UI looks broken rather than authoritative.

**Safely additive later — don't build now:**

- **Groups** (`/scim/v2/Groups` push). Needs its own tables plus a nullable `granted_via_group_id` on `account_role`. Low regret because §3.1 already models grants as rows with a `source`, so group-derived roles slot in beside manual ones instead of fighting them. Many Okta deployments only use attribute mapping and never push groups at all.
- **Multi-valued emails.** SCIM models emails as an array with a `primary` flag. Storing the primary and ignoring the rest is fine, and widening later is additive.
- **`meta.version` / ETags.** Optional in the spec; skip until something asks.

---

## 4. Authentication mechanics

### 4.1 Browser: opaque server-side session cookie

Not JWT. The reasoning:

- **Revocation.** A JWT can't be revoked without a denylist — and a denylist is a session table with extra steps.
- **Backchannel logout.** When OIDC lands, the IdP tells us "this session is over." That requires server-side session state to act on.
- **Cost is near zero here.** The database is already in the request path (SQLite when this was written; Postgres since #29), sessions are single-digit-per-user, and there's no multi-service token-verification story to optimize for.
- No signing-key rotation ceremony to get wrong.

Cookie: `HttpOnly`, `SameSite=Lax`, `Secure` per `settings.secure_cookies` (its own setting, default on — it was originally derived from `not settings.debug`, the conflation Phase 6's notes call out and fix), `Path=/`. Value is 32 bytes of `secrets.token_urlsafe`; only its SHA-256 is stored.

**Lifetime is operator-configurable, in seconds:**

```python
# core/config.py
# 0 = never idle-expire. Otherwise 60s .. 14d.
session_lifetime_seconds: int = 3600

@field_validator("session_lifetime_seconds")
def _check_session_lifetime(cls, v: int) -> int:
    if v == 0 or 60 <= v <= 1_209_600:
        return v
    raise ValueError("session_lifetime_seconds must be 0 (unlimited) or between 60 and 1209600 (14d)")
```

This is a **sliding idle timeout**, not an absolute one — `last_seen_at` refreshes on each authenticated request, and the session expires only after that much inactivity. At a 1-hour default an absolute timer would log people out mid-investigation every hour, which is the kind of thing that gets a security tool worked around rather than used.

The cookie slides in lockstep: whenever activity advances `expires_at` (at most once a minute, on the same touch that refreshes `last_seen_at`), the response re-issues **both** the session and CSRF cookies with a full `Max-Age` — a slide only the database knows about would end with the browser silently dropping a cookie the server still accepts, turning the sliding window back into an absolute one.

`0` means unlimited: `expires_at` is stored as `NULL` and idle expiry never fires. `0` rather than an empty env var, because an unset variable has to fall back to the 1-hour default — "empty means unlimited" would turn a typo into a permanent session.

The 14-day ceiling applies to timed sessions only, enforced at startup, so a misconfigured deployment fails with a clear pydantic error instead of silently minting month-long sessions.

**Unlimited is never *unrevocable*.** Sessions still die on logout, admin revocation, account disable, and password change — that last one matters most, since it's the lever someone actually pulls after a laptop goes missing. What unlimited removes is only the passive timer, so the honest trade is: a stolen unlocked device stays authenticated until someone notices and acts. Reasonable for a single-operator homelab, and the wrong default for a fleet-security tool — which is why the default stays 3600 and the chosen value is logged at startup so it's visible in `docker compose logs`.

Same-origin makes this clean — `main.py` already serves the SPA and API from one port, and `config/api.ts` already sends `credentials: "include"`, so no CORS credential dance in production.

**Dev mode already works — verified.** `frontend/vite.config.ts` proxies `/api` → `127.0.0.1:8001` (it targeted `:8000` when this was verified; the app moved ports in #78 and the proxy moved with it — nothing else about the shape changed), and `config/env.ts` defaults `apiBaseUrl` to the relative `/api`. So the browser sees same-origin in dev exactly as it does in the container, and `SameSite=Lax` behaves identically in both. No `SameSite=None`, no HTTPS-in-dev requirement, no separate cookie config for the hot-reload workflow — which is the usual tax on cookie auth and we happen not to owe it. (`Secure` follows `settings.secure_cookies` — Phase 6 — though browsers treat `localhost` as trustworthy anyway.)

### 4.2 CSRF

Cookie auth means CSRF is now in scope. `SameSite=Lax` blocks the classic cross-site form POST, but we're a security tool and shouldn't lean on one control:

- Double-submit token: a non-`HttpOnly` `csrf_token` cookie, echoed by the SPA in an `X-CSRF-Token` header, compared in constant time.
- Enforced **only on cookie-authenticated mutations**. Bearer-token requests are immune by construction and are exempt, which keeps the macOS client and CI simple.

### 4.3 Machine clients: personal API tokens

Format: `loon_pat_<token_id>_<secret>`. Lookup by the embedded id, then constant-time compare against the stored hash.

Hashing differs from passwords **on purpose**: token secrets are 32 bytes of CSPRNG output, so SHA-256 is correct and argon2 would be actively wrong — running a deliberately-slow KDF on every API request is a self-inflicted DoS. Passwords are low-entropy and get argon2id. Worth a comment in the code, since the inconsistency looks like a bug.

Tokens are shown exactly once at creation, inherit the creator's permissions (optionally narrowed by `scopes`), and support expiry + revocation. When the creator is disabled, their tokens stop working — checked at auth time, not by cascade.

Show-once is the *weakest* posture any credential in this build gets, not the strictest. §4.7 once claimed an exemption from it for the webhook secret, on the grounds that admins need to re-read that one; #203 ruled the other way, and #406 settled it at show-once too — but shown from the browser that generated it, never from a response, so the server still returns the webhook secret zero times. Nothing here is exempt in the other direction.

Two rules added during implementation, neither in the original sketch:

**Scopes are intersected with the owner's live permissions on every request, never stored as a grant.** A token minted while its owner was an Admin loses that reach the moment the account is demoted, without anyone having to remember to re-issue it. Verified: the same token returned 200 on `/api/mdm/connections`, then 403 after the owner became a Viewer, then 200 again on restore.

**Minting a token requires an interactive session — a token cannot create another token.** Without this, a leaked token issues a replacement, and revoking the original stops containing the compromise. It's a three-line check that turns token revocation back into an actual containment action.

**Account management requires an interactive session too (2026-12-09).** The same containment argument covers anything a token could leave behind that outlives it: an account created with a password the caller chose, a role granted, a password reset, a second factor removed, the two-step policy turned off. A token narrowed to `account:write` could otherwise create an Admin — every permission, not the one it was given — and that Admin survives the token's revocation. So every write under `/api/accounts` and `PUT /api/settings/mfa-policy` answer a signed-in browser session only (`require_session` in `core/auth.py`, 403 naming the rule); reads stay open to tokens. Passkeys (§4.10) follow it: an administrator's removal of another account's passkeys is a write under `/api/accounts`, and a person's own **Add a passkey** and **Remove** on My Account are `require_session` routes too, since a passkey a token added would be a way in that outlives it; the list of one's own stays readable by a token. Scripted provisioning was the alternative weighed — a role ceiling refusing a grant above the token's own scopes — and set aside: it keeps the reset and factor-removal lockouts, and the provisioning this design plans is SCIM (§3.5), which arrives on its own endpoint with a service-account token and creates IdP-managed accounts with no password to choose.

### 4.4 Default-deny enforcement

This is the load-bearing piece. Rather than adding `Depends(require_auth)` to each route — where the failure mode is a forgotten decorator on a route added six months from now — authentication is a **global dependency** on the app, with a small explicit allowlist:

```python
PUBLIC_PATHS = ("/api/health", "/api/auth/login", "/api/auth/setup", "/webhooks/", <static>)
```

A new router is protected the moment it's mounted. Making a route public is then a visible, reviewable diff against the allowlist.

The default holds outside `/api/` too. The only open routes there are the webhook receivers and the one marked `public_page`, the SPA shell and its static files; any other route is denied, and `tests/test_auth.py` lists the routes that may live outside `/api/`. The gate judges the same path the router matched, so serving under a root path changes nothing about what it protects.

"Public" here means *exempt from session auth*, not unauthenticated. `/webhooks/` is on the list because it authenticates with its own per-connection header credential (§4.7), implemented in #14.

**A body is read before the gate runs.** FastAPI reads and parses a route's body before it solves the route's dependencies, `authenticate` among them, so default-deny decides who may *use* a route, not whose body the process reads: a body that is not JSON is refused `422` before the caller is asked who they are, and a JSON one is parsed in full before the `401`. What bounds that is the request-body ceiling, `RequestBodyLimitMiddleware` in `app.core.middleware`, innermost and directly ahead of routing: a body over 2 MiB is answered `413` on its declared length without being read, and one sent without a length is cut off as soon as it passes 2 MiB. It is a constant, not a setting, because nothing the app is sent comes near it; a proxy in front should cap bodies too (README, *Behind a reverse proxy*).

### 4.5 Bootstrap (first run)

The container starts with zero accounts, which is the moment of maximum exposure: whoever reaches it first becomes admin.

Recommended: `/api/auth/setup` is live **only while `account_count == 0`**, and requires a claim token generated on first boot and printed to the container logs — the pattern Jupyter and Portainer use. Someone who can't read your `docker compose logs` can't claim the instance.

Plus `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` env vars for automated deployments, which skip the wizard entirely. Skipping it means nobody was asked the wizard's questions, so anything the wizard consents to stays off on that path — today that is community data sharing (`docs/data-sharing.md`), and anything added to the wizard later inherits the same rule.

### 4.6 Brute-force protection

DB-backed failed-attempt counter with exponential backoff, keyed on `(email, ip)`. DB rather than in-process because it survives restarts, and because each lockout is an audit event anyway. Failures return an identical response and timing regardless of whether the account exists.

**The second step counts per account as well (2026-12-09).** The `(email, ip)` counter is the whole control for the password step, and the second step shares it, but on its own it bounded only what one address does. A caller holding the password, with many addresses (or one whose `X-Forwarded-For` is believed, below), was never counted at all, and a fresh challenge costs only another password step: with three codes in a million right at any moment, the second factor fell to a few hundred thousand guesses spread over enough addresses. So `/api/auth/login/mfa` keeps two more counts, in the same `login_attempts` table on the account's identifier, under `ip` markers that contain a comma and so can never be a client address:

- **Per account, from every address together:** the tenth refused answer within an hour of the one before locks the account's second step for an hour, for everyone, the right code included. The lock writes `auth.mfa.locked` to the account's **tenant** trail (the refused codes before it are in the system trail, where unauthenticated failures go) and a WARNING, `second step locked for an hour: …`, that names the next check: if the owner did not send them, the password is known, and another administrator resets it, which ends the lock too (below). Answers are counted in one statement *before* the code is checked, so answers sent together cannot all be checked against one stale count. The password step is not locked: whoever holds the password can still mint a challenge, and the lock holds that challenge's answers too.
- **Per challenge:** five answers, then *Start again from the password step*. A challenge is its account and expiry, signed (`core/mfa.py`), so two minted in one second are one challenge. Its row is a digest of the token and is dropped five minutes after its last answer.

**New recovery codes share them (2026-12-12).** `POST /api/auth/mfa/recovery-codes` asks a signed-in session for a fresh code, and its wrong codes are counted as the sign-in step's are: on the address's row and on the account's, from every address together, so one session sending its guesses from many addresses meets the same ten, and a locked second step refuses new codes too, with the same sentence. The rows are the sign-in step's own, kept in the tenant every sign-in is resolved in, whichever tenant the session has switched to, so there is one budget per account and not one per tenant. A right code clears them, as a sign-in does: it proves the same factor. The lock's WARNING carries `at`: `sign-in`, or `recovery codes` when a signed-in session used the budget up, whose holder another administrator's password reset also ends.

A sign-in through the second step clears all three counts. A passkey sign-in (§4.10) neither waits on nor clears any of them: it is not a code, and clearing them would hand whoever is running up the account's count a fresh budget each time its owner signs in with a passkey. The password step alone clears none for an enrolled account: the code is the half still unproven, so a password step between wrong codes must not wipe the address's count. Not built: a per-account count on the **password** step. Anyone who knows an address could then lock its owner out without the password, so it waits for a ruling; the same per-address counter is all that password guessing meets today.

**What ends the lock before its hour is up (2026-12-09).** The refusal a locked second step gives names its remedy, *ask an administrator to reset your password*, so the reset ends the lock: once it has committed it drops the account's count, the lock that count set and its challenges' rows. Every answer counted there followed a password step the old password passed, and the reset ends that password and every challenge it earned (the credential generation, Phase 5 notes), so the count bounds nothing a caller can still send; kept, it would refuse the owner's new password and right code until the hour was up. Removing the factor (Accounts › *Remove second factor*) drops the same rows: the answers were to a factor that is gone, the password alone signs in until another is set up, and a lock kept would meet the next factor's right code. Both are acts of another administrator's signed-in session, never an API token and never one's own account (§4.3, Phase 5 notes), so holding the account's password is not enough to ask for either. Two things deliberately do not end it. The owner's own password change takes a session and the current password, and whoever holds both would get ten more answers with each change. Disabling an account leaves its password and factor as they were for when it is enabled again. The per-address counts stay in every case, because they are the password step's lockout as well. The rows go in a transaction of their own, after the one that ends the credentials: a sign-in finishing its second step holds them while it waits for the account row, and a reset still holding that row would deadlock with it. An answer already past its challenge's generation check when the reset commits is still counted, against the fresh count, and refused when its code is checked (below); a session whose code was spent just before the reset ends on first use like any other minted under the old generation. With no other administrator the lock runs its hour.

**A code is spent before anything else is done with it (2026-12-24).** A code from the phone and a recovery code each answer one request, whichever of the two routes takes it: `/api/auth/login/mfa` or `POST /api/auth/mfa/recovery-codes`. Each counts the answer, locks the account's row, rereads the account and its factor under that lock, checks the code against what it read there, and commits what was spent before it does anything more. So of two copies of a code sent together the second is an ordinary refused answer, counted as one, and two recovery codes sent together are both struck off. An answer that waited on a reset, a disable or the factor's removal is sent back to the password step, and a session one of those ended gets no new codes (401). Both routes take the account's row before the factor's, as *Remove second factor* does; taking them the other way round in one would deadlock it with the others. The sign-in's lock ends with that commit, before the counts are cleared and the session is written, so the reset's order above stands. Between the two commits, a process that dies has spent a code and written no session, as with a passkey's challenge (§4.10), and a factor that is removed takes the sign-in with it: it is refused, and the container log says `sign-in challenge refused` and why.

**A locked pair is recorded once per lock (2026-12-15).** While a pair is locked, each further password sign-in from it is refused with 429 before its password is read. The first of these writes `auth.login.blocked` and its WARNING, `login blocked by lockout`. The rest are counted rather than written until the lock ends. Then one `auth.login.blocked.repeated` record says how many there were (`repeated`) and when the first and last came (`first_repeat_at`, `last_repeat_at`). After the lock ends, one more wrong password locks the pair again, for longer, and that lock starts with a record of its own. The second step's locked answers (`/api/auth/login/mfa`) are still recorded one by one, since each needs a challenge from a right password. How a run is held, and what it can lose, is in §6.4.

**Whose address is counted.** The per-address counter, every session row and every audit record use the client address uvicorn reports, which `FORWARDED_ALLOW_IPS` decides (Phase 6 notes, §8). LoonInspect.app (`INSTANCE_KIND=mac-app`) believes no forwarded header at all: nothing sits in front of it, so any local process could otherwise name its own address. A container behind a proxy sets the proxy's address or subnet; `*` (or a `/0` network) is accepted with a startup warning, because uvicorn then takes the leftmost entry, which a proxy that appends to the header passes on as the caller wrote it.

### 4.6a Password policy

NIST SP 800-63B alignment, which is mostly about *removing* rules:

- **argon2id** with the library defaults; minimum 12 characters.
- **No composition rules** (no forced symbol/digit/case mixing) and **no forced expiry**. Both push users toward predictable mutations, and 800-63B explicitly advises against them.
- **Cap input at 128 characters before hashing.** Uncapped input to a memory-hard KDF is a cheap DoS — an unauthenticated endpoint that will happily argon2 a 10 MB request body is a gift. Easy to miss because it looks like a validation nicety rather than a control.
- Breach-list checking is skipped: it needs a bundled corpus or an outbound API call, and air-gapped installs are a target deployment.

### 4.7 Webhook authenticity — implemented (#14), write-only by ruling (#203)

`/webhooks/jamf/{connection_id}` authenticates with a per-connection shared secret as of #14. It previously accepted any POST from anyone who could guess an integer.

> **Rewritten 2026-09-01 on the ruling in #203.** What stood here described a credential LoonInspect *generated*, kept *re-readable* behind a gated audited reveal, and rotated across *two live values* with a grace window. None of the three ever shipped, and the section had been asserting them since before #14 landed. The ruling was to keep the shipped posture rather than build up to the prose: a reveal endpoint is a new read path to a stored secret, and #200 and #202 had just spent two changes establishing that stored credentials have none. Rejected alternatives, in the order they cost: generate + reveal + `previous_secret` grace window (a migration, an endpoint and a UI); generate + reveal, single value; generate + show once, never re-readable. All three were rejected for the same reason — each one reintroduces a value-bearing response for a credential that currently has none. The section below is what the code does, not what it should do.

> **Amended 2026-09-12 on the ruling in #406.** Kyle ruled that the setup panel generates the secret and shows it once, and that losing it is answered by an easy **Rotate** rather than by a reveal. It generates in the *browser*: the value is made there and travels only browser → server, in the PATCH that saves it, so the #203 invariant is untouched — no response carries the value, and "generate + show once" above was rejected for exactly the value-bearing response this design does not have. Rotation stays single-value.

**Storage and presentation.** The value lives in `MdmConnection.webhook_secret_encrypted`, Fernet-encrypted at rest by the `EncryptedString` column type. Jamf Pro's Header Authentication takes a JSON object of header names to values, so what the admin pastes there is the object **Set up** on the connection's Webhook collection shows — `{"X-API-Key": "<secret>"}` — and Jamf presents it back as the `X-API-Key` header. `Authorization: Basic` (username ignored, password compared) and `Authorization: Bearer` are accepted as fallbacks for senders configured that way; all three land at the same comparison. The secret deliberately never travels in the URL path, which would put the entire authentication into proxy access logs and `Referer` headers. [`jamf-webhooks.md`](jamf-webhooks.md) is the operator's half.

**The browser generates the value; the server never returns it.** Set up's *Generate secret*, *Rotate*, and *Turn on* (when no secret is set yet) make 32 bytes with `crypto.getRandomValues` and send them in the PATCH that saves them (`frontend/src/features/mdm/webhookSetup.ts`). The strength of this credential is no longer whoever typed it by default. It still can be: *Use a secret of my own* accepts a typed value, and `webhook_secret` is still an unconstrained string on the way in, with no minimum length and no complexity check — a deployment where someone typed `jamf123` still has a webhook endpoint an attacker can guess into. The panel says a generated secret is stronger; nothing enforces it.

**The secret is write-only, and there is no path that returns it.** No API response carries it. `GET /api/mdm/connections` reports `has_webhook_secret: bool` and nothing more. The setup panel (`WebhookSetupPanel.tsx`) shows the header object once, built from the browser's own copy of the value it just sent, only after the save succeeds, and drops it when the panel closes; it is never put in storage or a URL. The connection form no longer shows or sends the field at all. This is the show-once rule §4.3 applies to API tokens, with one difference that keeps the posture whole: a token comes back in its creation response, whereas this value never leaves the server in any response — what is shown is what the browser made.

The operational cost is real and belongs here rather than in a footnote: **an admin who loses the value cannot recover it.** Their route back is **Rotate**, which makes a new secret and shows its header once; every callback between that and the new header reaching Jamf Pro is rejected. That gap is the accepted price of keeping the no-read-path posture whole. Whether it is the right price is a judgement about a 1.5-admin shop that will notice the outage as "webhooks stopped", so the failure needs to stay findable: each rejection logs at WARNING with the connection id and a `reason` naming which refusal it was and what to check ([`troubleshooting.md`](troubleshooting.md) §7), and setting the field is audited as `connection.updated` with `webhook_secret` in its `changed` list — the field name, never the value.

**Rotation is single-value: the new secret retires the old one immediately.** There is one column and no `previous_secret`, so there is no changeover window at all. The moment the write commits, callbacks carrying the old value get the same 401 as an attacker, and they keep getting it until someone updates the Jamf Pro side by hand. The right order is therefore: Rotate in LoonInspect, then update Jamf Pro — Rotate says so before the click — and treat the seconds in between as expected downtime for that connection. A grace window would need a migration, which this section once argued was cheaper before real deployments exist; that argument is now spent, and this build's answer is one column. `test_rotation_takes_effect_and_retires_the_old_value` pins it as intended behavior rather than an accident.

**This authenticates the caller, not the payload.** Unlike an HMAC signature over the body, a static header value gives no body integrity and no replay protection. That is an acceptable trade for Jamf compatibility — Jamf Pro does not sign its webhooks, so there is nothing to verify cryptographically — but it means TLS is load-bearing rather than defense-in-depth: the value is replayable verbatim by anyone who intercepts one callback.

**Comparison is constant-time and fails closed, and every rejection answers identically.** `hmac.compare_digest` via `tokens_equal`. A missing connection, an inactive one, one without the webhook capability, one with no secret set, and a plain wrong secret all return the same 401 — a request with no secret to compare against is compared against a module-level dummy instead, so the branch costs the same. Without that, response timing turns the small sequential integer in the path into a connection-enumeration oracle. Fail-closed on an unset secret is the deliberate half: an operator who enables the capability and has not yet set a value gets an endpoint that rejects everything, never one that accepts everything. The *log* says which rejection it was (#406): `rejection_reason` runs only after the comparison has already said no, from what the handler already holds, so nothing it decides reaches the caller or the response time. The body is read only after the secret matches, too, so an unauthenticated request's body is never parsed and a malformed one earns the same 401 as the rest; an authenticated body that is not JSON — a Jamf webhook left on XML — is a 422 that says so.

---

### 4.8 Which tenant a credential acts for (INSPECT-0035)

Resolving a session means reading `sessions`, which is tenant-scoped like every other
table, so every request is bound to `IDENTITY_RESOLUTION_TENANT_ID` before
authentication runs. With one operational tenant that scope and the acting tenant are
the same value; with two they are not, and #35 named the fix: resolve identity outside
tenant scope, through one lookup that takes a token hash and returns a tenant id and
nothing else.

The lookup exists, built without a row-level-security bypass. Two tables outside the
policy set, `session_tenants` and `api_token_tenants`, hold a credential's hash and the
tenant it acts for. They are written beside the session or token in the same
transaction, cascade away with it, and are read *first*: `resolve_session` and the
bearer path ask the index for the tenant, rebind the request to it, and only then read
the tenant-scoped row. A session minted in a second tenant therefore resolves exactly as
one in the first does, and a cookie nobody issued resolves to nothing — the same 401 as
a revoked one. #303, auditing what a future IdP integration would cost from here, named
resolving identity before a tenant is known the only genuinely expensive piece of it, and
#35 built the half of it that is about a *credential*: `session_tenants` /
`api_token_tenants` (`backend/app/core/tenancy.py`) take a session or token hash and
return a tenant, exercised against a second operational tenant in
`backend/tests/test_identity_resolution_db.py`. The half an OIDC callback needs is **not**
built — finding an account by `(issuer, subject)` with no tenant bound yet is a read of
`accounts`, which is still under `IDENTITY_RESOLUTION_TENANT_ID` exactly as
`api/auth.py`'s `select(Account).where(Account.email == email)` is. That is #303's own
item 1, and it is the pre-authentication surface this section returns to below.

Why not the `SECURITY DEFINER` function the issue specified: it needs a `BYPASSRLS` owner
role that Alembic cannot create, because the application role is `NOSUPERUSER
NOBYPASSRLS` by design and the only privileged step in this deployment is the first-boot
init script every existing install has already run. The index gives the same
one-lookup surface with no bypass at all: a hash of a 256-bit token unlocks nothing, the
row it points to stays behind its own policy, and the application role — which already
reads `tenants` whole — reads these whole too.

What is still pinned to the operational tenant is the pre-authentication surface that
is inherently about one tenant: login and setup read `accounts` and the lockout counter
there. Which tenant a login is *for*, once an Nth tenant exists, belongs to the tenant
management surface (#30) and the switcher (#36).

### 4.9 Acting for another tenant: membership and the switch (INSPECT-0036)

Ruled 2026-09-10. **Membership.** An account lives in one home tenant — its row, its
password, its home roles — and may act for others through `account_tenants`
(`account_id`, `tenant_id`, `roles`), a table outside row-level security for the same
reason the credential indexes are (§4.8): it has to answer "which tenants may this
account act for" before an acting tenant is known, and it holds ids and role names only.
`accounts.email` is unique across the deployment (#30's open question, answered): one
person is one account with memberships, never one account per tenant sharing an address.

**The switch reissues.** `POST /api/auth/switch-tenant {tenantId}` checks the membership,
revokes the session that made the request, mints a new one whose row lives at home and
whose index row (`session_tenants.tenant_id`, plus the new `home_tenant_id`) names the
target, and sets the new cookies. The credential is what names the acting tenant (§4.8),
so a switch is a new credential, never a mutation of the current one; the old cookie is
`401` from that moment. The new session carries the old one's credential generation, reread
under the account row's lock that the switch holds until it commits (`lock_active_session`,
§4.10): a disable or reset that starts while the switch runs waits for it and then ends the new
session, and one that committed first leaves the switch refused (Phase 5 notes).
Authentication reads the index for both halves, rebinds to home
to read the session and the account, takes the roles from the membership — re-read on
every request, so a membership removed after the switch ends the session on its next
request, failing closed rather than falling back to the home roles — and rebinds to the
acting tenant to serve the request. A token acts for the tenant it was issued under for
its whole life; only a session switches.

**Audit.** The switch lands in two trails, the tenant left and the tenant entered, as
`auth.tenant.switched` with `from_tenant`, `to_tenant` and the roles taken.

**UI.** `GET /api/auth/me` and the login answer carry `tenant` (acting) and `tenants`
(every membership, `current` marked). The Navbar's switcher renders only past one
membership, so a single-tenant pod — every pod today — shows nothing. Granting a
membership has no surface yet: that belongs to the tenant management work (#30), and the
switch is exercised in the database lane with a second tenant seeded there.

### 4.10 Passkeys (INSPECT-0955)

A passkey signs a person in, in a browser, beside the password; nothing is taken away. The four defaults the
issue put up for overruling are built as written: a passkey alone signs in, with user verification required on
every ceremony, and satisfies `mfa_required`; its relying-party id is the host in the address bar when it was
added, recorded on its row, with no setting; any authenticator is accepted and attestation is not checked; adding
one asks for the current password, as changing the password does. The code is `app/core/passkeys.py` (the
checks, the challenge, the sentences) and `app/api/passkeys.py` (the routes); the library is §9's.

**Storage.** One more `auth_identities` row, provider `webauthn`, several to an account. A credential id may be
1,023 bytes and `subject` holds 255 characters, so `subject` is the SHA-256 of the id, which keeps
`uq_auth_identity_provider_subject` meaning what it meant, and the id itself sits whole in `credential_id`, a
`bytea` with a check constraint at 1,023; a longer one is refused with a sentence before it reaches the database.
Beside it: the COSE public key, the signature counter, the transports the browser reported, the two backup flags,
the host (`rp_id`) and the name its owner gave it. A `local` or `totp` row leaves them all null.

Passkey storage follows main’s credential generation `1556c8342bee` (§4.3's containment; v1.5.1 floor).
Run `alembic upgrade head` for both main and archived passkey installations. The migration
planner uses the recorded passkey revision to apply missing steps and converge at
`f958d63e1b21`, joining main at whatever `c955b7a2d4e2` revises (`migrations/env.py`), so an
archived installation runs main's later migrations on the way. The upgrade preserves complete keys and recorded session proof times.
Group coverage on historical observations stays unknown until a fresh read.

Rolling back across the passkey schema retires the keys and their sessions before dropping key material.
The forward repair at `e9581b8d902b` also removes incomplete keys left by earlier downgrades.
It revokes their sessions and requires a fresh sign-in for password sessions that added a key on an
affected account, since those sessions record the password identity. Password and TOTP
identities remain available. After upgrading, the operator can register a new passkey.

**The challenge is a row, accepted once.** A synced passkey reports a signature counter of zero for good, so the
counter cannot be the replay defence `last_otp_step` is for a code, and the TOTP challenge token is stateless.
Each challenge handed out is a `passkey_challenges` row keyed by the challenge's SHA-256, which the browser's
answer carries back in its client data; the answer deletes the row in one `DELETE … RETURNING` and commits that
before anything is checked, so a replay, a second tab, a refused answer or two copies racing on two connections
all find nothing. That holds across uvicorn workers, restarts and every container on the database, which process
memory would not (this app runs one worker today, and a pod's container restarts). Five minutes to live; issuing
the next challenge of the same purpose deletes the ones nobody answered (`retention-clock: passkey-challenges`).
Tenant-scoped under row-level security like everything else: a sign-in's challenge lands in the tenant an
unauthenticated request is bound to, exactly as the lockout counter does (§4.8), and a registration's at home.

**The address** (the issue's traps 1 and 2). A relying-party id cannot be an IP address, and a browser offers
WebAuthn only to a secure context, which over plain HTTP is a loopback host alone. So the challenge routes refuse,
with a sentence naming the address and what to open instead, a request reached at an IP address or over plain HTTP
anywhere but `localhost`; the page applies the same rule from its own address and shows no control there, and My
Account says why. The address is the request's scheme as uvicorn leaves it (`FORWARDED_ALLOW_IPS` decides whether
a proxy's `X-Forwarded-Proto` is believed) and its `Host` header. The browser's own `Origin` header is compared
with it first: behind a proxy that terminated HTTPS without saying so, or rewrote the host, the two differ, and the
refusal names both. The challenge row records the origin it was handed out at, and the finish request checks its own
receiving address against that origin. A trailing DNS dot is part of the browser origin. The signed origin and fido2 origin check must also agree.

**Sign-in** is two public routes, the only additions to `_PUBLIC_EXACT`: `POST /api/auth/login/passkey/options`
takes nothing, names nobody and answers every caller alike apart from the challenge (no allow-list, so it says
nothing about which accounts exist or hold a passkey); `POST /api/auth/login/passkey` verifies the answer and
mints the session in the same step, `auth_method` `passkey`. An unknown passkey, a removed one, a disabled or
service account, a user handle that is not the account's and a signature that does not verify all get one
sentence. The password lockout (§4.6) neither counts a refused passkey nor holds one back: it exists to slow the
guessing of a low-entropy secret, a signature over a fresh challenge is not a guess, and a person who mistyped the
password five times is the one most likely to reach for the passkey. The second step's per-account and
per-challenge budgets (§4.6) do not hold one either, and a passkey sign-in clears none of the counts. The current-password check that starts
**Add a passkey** does count, and waits on it, as a wrong code on *New recovery codes* does.

Sign-in holds the account row lock while verifying and updating a key's signature counter and minting
the session. Enrolment and administrative factor resets use the same lock. A reset sees keys saved
before it acquired the lock, and a later enrolment checks the session's revocation under that lock.
Zero-counter synced keys continue to rely on the single-use challenge.

**The credential generation** (§4.3's containment, 2026-12-09). A passkey sign-in mints its session under the
account's `credential_generation`, read while it holds the account row's lock, and authentication refuses a session
whose generation the account has left, as for every other. Disabling the account, an administrator's password
reset and a password change move the generation and revoke the account's sessions, so they end passkey sessions
as they end password ones; one being written at that moment holds the lock, and the containment waits for it and
then ends it. An administrator's password reset also removes every passkey of the account (ruled 2026-12-09), in
the same transaction and under the same lock: a passkey signs in by itself, so one added by whoever held the
password would outlive a reset that left it, and a sign-in arriving meanwhile waits and then finds no passkey.
`auth.passkey.removed` records the count with `reason: password_reset`, and the owner adds theirs again. Disabling
the account and a password change leave the passkeys (a disabled account's is refused until it is enabled); after
either one for a break-in, the account's passkeys are checked, and a reset or the removal below takes them away.
The factor-change and tenant-switch lock
(`lock_active_session`) refuses a session the account's generation has left, and the switch carries the generation
it reread there. Adding and removing a passkey are `require_session` writes (§4.3).

**The policy** (`mfa_required`, §9): a session a passkey signed in satisfies it, and so does a password session
that adds a passkey, whose ceremony proved the device and the person just then (`auth_method`
`password+passkey`, as a confirmed code marks a session). A password sign-in of an account that merely holds a
passkey does not: the policy is about how a session signed in, and the literal alternative would let `everyone`
be met by adding a passkey and never using it. The TOTP check likewise reads the session method.
Only the session confirming enrolment or signing in with a code or recovery code gains that verification. A held session reaches the passkey list and **Add a passkey**
(`_ENROLMENT_EXACT`). A person with no enrolled factor can set up their first one there. Once an
account has a passkey or confirmed authenticator, changing its password or factors requires
a sign-in with an existing passkey, authenticator code or recovery code within the last five minutes.
The server checks before issuing registration options and again when saving. The session records the
verification time at sign-in. Tenant switching locks the home account and source session in that order,
checks that the session is active and unexpired, and carries its verification time into the new session.
The locks are held until rotation commits. Only a new sign-in with an existing factor renews the five-minute window. The check applies even when
enrolment is optional, including for break-glass accounts. Incorrect current passwords on My Account
count against the same account and client address as sign-in.
A person who lost their only factor needs another administrator to reset it.

**Removal.** On My Account a person removes one passkey, and every session it signed in ends, this one included
if it did: a passkey removed for a lost device takes that device's sessions with it. An administrator removes
every passkey of another account at once from Accounts, the way its second factor goes (§9): an audit record with
both people, and every session of the account revoked, with its standing orders held until their author renews
them (§4.11); a password reset removes them too (above). After an
administrator resets the last factor, the
owner can sign in with their password and enrol a new first factor. Audit: `auth.passkey.added`, `auth.passkey.removed` and
`auth.passkey.refused` (with the refusal's reason), beside `auth.login.succeeded` with `auth_method: passkey`. A
sign-in refusal that names no account is written once a minute per reason. The first is written with its WARNING,
`passkey sign-in refused`. The same refusal again in that minute is counted into one `auth.passkey.refused.repeated`
record (§6.4). A refusal that names an account, `counter_went_backwards`, is written every time.

**Left out**, as #955 ruled: a session list and "sign out everywhere", attestation and allow-lists of
authenticator models, removing the password, API tokens and MCP credentials (which mint no session), OIDC, SAML,
SCIM and `local_login_policy` (#303), and the Mac app's window (#956), which is at `127.0.0.1` besides.

### 4.11 An agent run's grant (INSPECT-1169)

An agent's run answers one question by calling read-only tools, and each call is a request to this
API made inside the process, as the person who asked. The run holds no session and no token. It
reads under a **grant**: an object in this process, with no row and no secret. There is nothing to
take from the database or a backup, nothing a client can send that is one, and a restart ends every
run. A standing order's run is granted a second way, with nobody signed in; that is its own part
below, and the rest of this section is a person's question unless it says otherwise.

**Making one.** For a person's question `acting_for(principal, run_id)` in `core/run_grant.py` is
the only way, and it refuses:

- anything but a signed-in session: a personal API token, an MCP connection's token and a run's own
  principal start no run. A run ends with the session that asked (below), and none of them has one;
- a session that owes a second factor the organization's policy asks for;
- a person who holds none of the seven read permissions the tools name. The grant holds the ones of
  those seven the person holds when the run begins, and never any other permission.

It writes `agent.run.started` to the audit trail and only then registers the grant, so the record
comes before the first read. That record is best effort, as every audit record is, and the run
reads all the same when it fails. The container log says so in one of two ways. A file that cannot
be opened, on a read-only volume, is logged as `audit write failed`. A write that fails on a file
already open, on a full volume, is reported by Python's logging as `--- Logging error ---` with the
system's reason, and has no `audit write failed` line. When the block ends, the grant is removed, whatever ended it. One grant serves one
answer.

**What it holds.** The run's id; the account's id and its email as it then stood; the account's
home tenant and the tenant the session acted for; the id of the session that asked; the credential
generation that session held at that moment, which is the account's; the permissions; a deadline on
the monotonic clock; and the same moment on the wall clock, cut to the whole second, which is the
`expires_at` the start record names. It is frozen, and nothing in it is trusted to still be true:
every read rereads the account and the session.

**How long.** The run's clock, one tool call and 30 seconds of slack. Both constants are read from
`agent/run.py` each time a grant is made: `RUN_SECONDS`, and `TOOL_TIMEOUT_SECONDS` as the run takes
it from the tool bridge and gives it to each call. So the lifetime follows either when it changes.
The run's own clock stops a run first; the deadline is what holds if it does not.

A read is refused past either clock. The monotonic clock does not move while the host sleeps, so
alone it would let a run on a host that slept read long after the expiry the audit trail names.
The wall clock can be set, so alone it could be moved back. A clock set forward ends a run early.

**Carrying it.** `Dispatcher.read` in `mcp/dispatch.py` makes the request: a `GET` with no body, or
nothing is sent. The scope is built new. It carries the grant as an object under the key
`looninspect.run_grant`, beside the marker the MCP dispatch already sets on its own requests. Of the
asking request's scope it keeps the HTTP version, the scheme, and the server's and the client's
addresses, and of its headers the request id and the user agent. It carries no `Authorization` and
no `Cookie` header.

**Judging it.** A request whose scope has that key is judged by `_authenticate_run` in
`core/auth.py` and by nothing else: before the public allowlist of §4.4, and never by the bearer or
the session path. In order:

| # | Refused when | Answer | Ends the run |
| --- | --- | --- | --- |
| 1 | the object is not the one `acting_for` registered: a copy, one built elsewhere, or one whose run is over | 401 | - |
| 2 | the dispatch marker is absent | 401 | yes |
| 3 | the request also carries an `Authorization` or `Cookie` header | 401 | yes |
| 4 | the deadline or the wall-clock expiry has passed | 401 | yes |
| 5 | the grant holds no permission, or names neither a session nor a standing order, or both | 401 | yes |
| 6 | the method is not `GET`, or the route the router matched is not one the tools name | 403, and an `authz.denied` record under the run's actor | no |
| 7 | the session that asked is gone, revoked, expired, or another account's | 401 | yes |
| 8 | the account is not active, or its credential generation is not the one the grant recorded, or the session's is not the account's | 401 | yes |
| 9 | the account holds no membership in the tenant the run reads | 401 | yes |
| 10 | the roles held now, cut to the grant's permissions, leave nothing | 401 | yes |
| 11 | the tenant's policy now asks that session for a second factor it lacks | 401 | yes |

Steps 1 to 6 read memory only. Steps 7 to 11 read the database at the account's home, as a
session's own request does (§4.9), and the request is then bound to the tenant the run reads. The
account's standing in steps 8 and 9 is asked by the function that asks it of a token
(`_standing`). A `401` here says nothing to the caller; the container log says which step and what
to check (`agent run's read refused: …`, with `reason`, `run_id` and `account_id`), and
[`troubleshooting.md`](troubleshooting.md) §55 walks each reason.

**A run ends with the session that asked.** Signing out, switching tenant (§4.9), expiry, an
administrator removing the account's second factor or passkeys, and the person removing the passkey
that signed that session in each end the session, and the run's next read is refused. Another
session of the same person does not keep it going.

**Why the grant records the generation.** A disable and an administrator's reset end the session,
so step 7 catches them. A person's own password change carries their session forward to the new
generation (Phase 5 notes), so the session is still good and step 7 passes: step 8 compares the
generation the run began under, and the run ends.

**Every 401 is final.** Steps 2 to 5 and 7 to 11 remove the grant. A membership or a role given
back a moment later does not bring the run back, and a request that carries a live grant in a way
no run's read does (steps 2 and 3) ends the run it names. Step 6 does not: one
read is refused, as a missing permission refuses one, and the run goes on. A role taken away
mid-run takes its reads at the next call (the permissions are the grant's cut again to what the
person holds now), and a role gained mid-run adds nothing.

**The routes.** A run may read the 20 routes its 22 tools ask for, written out in
`core/run_grant.py`, and no other. The check reads the route the router matched
(`scope["route"]`), never the text of the path: `/api/devices/export.csv` fits the text of
`/api/devices/{device_id}` and is another route. A route a new tool needs is added to the list by
a person, and `tests/test_run_grant.py` fails until the list and the tools agree.

**Nothing is written.** A run's reads are not its person's activity. The session is not touched or
slid, no cookie is set, and no row is revoked.

**The principal and the actor.** The principal of a run's read names no session and no token
(`auth_method` is `agent_run`), so every check that asks for either refuses it: `require_session`,
the lock a password or factor change takes, token minting and the MCP endpoint. Its actor is the
run's own, set as soon as the grant is found live (after step 1) and nowhere else: `actor_type`
`agent_run`, the run's id, and a label built from the account's email and the run's id (§6.3). So
the log lines of a read refused at any later step name the run, not the person whose request
started it. No session and no token is given that type, whatever its owner names it.

**The names and the sentences (ruled 2026-12-19, #1169).** Kyle ruled them as built:

- the audit action for a run's start is `agent.run.started`;
- the actor type for a run's reads is `agent_run`, labelled `<email> via agent run <run id>`;
- a read off the route list answers 403 with *An agent run can read only through the routes its
  tools name.*;
- `acting_for` refuses anything but a signed-in session with *Only a signed-in session can ask the
  agent.*;
- and it refuses a person with none of the seven permissions with *This account holds none of the
  read permissions the agent's tools need.*

**The routes that ask (2026-12-20).** `POST /api/agent/runs` starts a run, `GET
/api/agent/runs/{run_id}` reads it and `POST /api/agent/runs/{run_id}/stop` ends it
(`api/agent.py`). Each is `require_session`, with the sentence above, so a token, an MCP
connection and a run's own read are refused before the organization's `agent` switch is read;
and none is on the list a grant reads through, so a run cannot start a run. There is no
permission of its own: the refusals of `acting_for` are the gate, and they answer 403 before a
row is written.

Each refusal carries its sentence in `detail` and a word for a page in `reason` (`REFUSALS` in
`api/agent.py`). A request that names another organization than the session's
(`X-Expected-Tenant-ID`) is refused on all three before the switch is read, and a start that
names none is refused too. A person whose own run is still going is told which it is, when it
runs in the organization they ask in; nobody is told anything of another person's run but that
the agent is busy.

The start makes the run's id and enters `acting_for` in the request that asked, from that
request's own principal, and answers 202. The run then works in a task the process holds, and
the grant's block is closed by that task's ending and not by the request: an answer, a stop the
run names, the person's stop, the switch turned off, the application stopping, or a fault. It is closed in the task's
done callback, so a task cancelled before its first line ends its grant too, and a start that
fails after the grant is made closes it in the request. Leaving the page ends nothing; the
session ending does, at the run's next read, as above. Each ending writes `agent.run.ended`
to the audit trail, with the run's id, the person who asked as its actor and the ending's word
as its outcome ([the vocabulary](splunk-wire-vocabulary.md#agent-run-audit-action-and-actor-1169)).
The entry is written by whichever write ended the run's row, with the word and the counts that
write stored: the task's own, or, for a row left by a process that is gone, the settle's. A task
whose write ended nothing writes no entry, so a run has one end entry and it agrees with its row.
A run reads as running until the process that holds it has closed its grant, so one that reads
as ended is over. A second factor owed and a person with no read permission are refused before
the organization's AI switches, its card and the pod's one place are read.
The task is bounded by the grant's own deadline, past which nothing could be read.

A run's reads are given a cut of the asking request, not the request: where it came from, its
user agent and its request id. The session's cookie and the request's principal are not in it,
and the dispatcher keeps of a scope only what it names. A process holds one run at a time.

**Who reads a run.** The person who asked, in the organization they asked in: the row is read by
its id and that account's id under the organization's row-level security, and another person's
run, another organization's and an id nobody holds answer the same 404. An administrator has no
route to another person's question or answer; the audit trail says who asked, when and how it
ended. A stored answer was read with the permissions its person then held, which the row keeps,
and it is refused to that person, with 403, while they hold fewer.

**A standing order's grant (ruled 2026-12-20, #1169).** A standing order asks one kept question
again on a schedule, with nobody signed in. Its run reads under the same kind of grant, made a
second way: the saved order stands where the asking session stands for a person's run. The order
is a row in `agent_orders` (`agent/orders.py`). Nothing of a grant is stored in it or anywhere
else.

*Making one.* `acting_for_order(order_id, run_id)` in `core/run_grant.py`. It takes the order's id
and the run's and nothing else: there is no parameter a person, an account, a role or a
permission fits, and `acting_for` cannot name an order. It refuses any caller that is not a
scheduled job acting for one organization, which is the system actor `tenant_job` sets and no
request holds. It reads the order in that organization only, so a job reaches no other
organization's orders. The grant is made from the row: the author's account and its home, the
credential generation the order holds, and the order's permissions cut to the seven. The checks
below are then asked once before anything is registered, so no grant is made that its first read
would refuse. A refusal raises `OrderNotGranted` with the check's word, logs `standing order's
run not started: …`, registers nothing and writes no audit record. The standing orders' worker
(`app/agent/worker.py`) is its one caller, and `tests/test_run_grant_order.py` fails if any other
module names the entry.

*What it holds.* What a person's grant holds, with the order's id where the session's id is and
no session. Its permissions are the order's, cut to what the author holds when the run begins. A
grant names a session or an order, never both and never neither; step 5 refuses one that does
not.

*Judging it.* Steps 1 to 6 are the same. In place of steps 7 to 11, `order_standing` in
`core/auth.py` rereads at every read, and before each of the run's model calls (`_order_ended` in
`api/agent.py`), in this order:

| # | Refused when | `reason` |
| --- | --- | --- |
| 7 | the order is not in the organization the run reads, is not this account's, is not `active`, has expired, or holds another credential generation than the grant recorded | `order_ended` |
| 7 | the organization's switch for standing orders is off or has no row | `setting_off` |
| 8 | the author's account is not active, or its credential generation is not the one the order holds | `inactive`, `generation` |
| 9 | the account holds no membership in the organization the order reads | `membership` |
| 9a | an administrator has removed the author's second factor or passkeys, and the order has not been renewed since from a session made after that removal | `session_ended` |
| 10 | the roles held now, cut to the order's permissions, leave nothing | `no_permissions` |
| 11 | the organization's policy asks for a second factor that the sign-in the order was kept or last renewed from does not answer | `second_factor_owed` |

Each answers 401 and ends the run, as for a person's. Before a model call there is no request to
answer: the call is not sent, and the run ends the same. The order and the switch are read in the
order's organization and the account at its home, which can be another organization, so they are
two statements. No gap between them matters: a credential generation only rises.

*What ends it.* The author's delete, an administrator's stop, a pause, the order's expiry, and
the switch turned off. A disable stops every order the account holds, in every organization, in
the disable's own transaction (`end_for_account` in `agent/orders.py`, ruled 2026-12-22), under
`account_disabled`. Enabling the account again brings none back: a stopped order is never renewed,
and a run in flight reads nothing more and sends its model nothing more. A keep in flight comes
wholly before the disable, which then stops its order, or wholly after, and is refused: it holds
the author's account row, taken after the organization's lock, until it commits. A password change by the author and an
administrator's reset: each moves the account's credential generation past the one the order
holds, so no run starts until the author signs in and renews the order, which writes the
generation, the sign-in method, when that session was made and the read permissions again. A run
made before that change does not come through the renewal:
its grant holds the generation the order held when the run began, the order now holds a later
one, and the run's next read is refused with `order_ended`. A renewal with no such change before
it ends no run in flight, and that run keeps the read permissions it began with.

*Roles.* A role taken from the author takes its reads from a run in flight at the next call, and
from every later run. A role gained after the order was kept adds nothing until a renewal: the
order's permissions are the most any run of it reads with.

*The second factor.* Step 11 is the session's rule asked of the order: `mfa.enrolment_required`,
with the sign-in method the order's row holds (`auth_method`, written at the keep and at each
renewal) and read from the row at each call. So an order kept from a password-only session is
refused where the policy asks for a second factor, as that session would be held to enrolment,
and one kept from a session that proved a code or a passkey is not. A person's own removal of a
passkey under My Account ends the sessions that passkey signed in and holds no order: an order
kept from one of those sessions runs on where no policy asks for a second factor, and is refused
here where one does, because its sign-in no longer has the passkey that answered. An
administrator's removal is the next paragraph's.

*An administrator's removal of a second factor or of passkeys (ruled 2026-12-21).* `DELETE
/api/accounts/{id}/mfa` and `DELETE /api/accounts/{id}/passkeys` end every session the account
has. An order is not a session, and it stands in for one of the sign-ins that removal ended, so
the same act holds every order of the account, in every organization and whatever the policy,
until its author renews it from a new sign-in.

Both routes revoke the sessions as they did, and then call `mark_sign_ins_ended` in
`core/auth.py`, under the account row's lock and in the removal's own transaction. It writes
`accounts.sessions_ended_at`: the latest of the removal's own time, the newest `created_at` among
the account's sessions, and the mark as it stood. So the mark is at or after the making of every
session the removal ended, whatever a clock did in between, and it never moves back. It moves no
credential generation and touches no API token: a token reads after the removal as it did before.
Nothing else writes the mark: not a sign-out, a disable, a password reset or change, nor a
person's own removal of a passkey.

An order's row holds `session_created_at`: when the session it was kept or last renewed from was
made, as that session's row held it. `keep` and `renew` in `agent/orders.py` write it from the
author they are handed, and never the time of the press. Step 9a refuses an order whose time is
at or before the account's mark. Its word is `session_ended`, the word a person's run gets when
the same removal ends its session, with a sentence of the order's own that names the removal
and the two audit actions that say when and who (`auth.mfa.removed`, `auth.passkey.removed`).
The mark is on the account and read at its home, so an order in another organization is held by
it too. It is asked after the account's own standing, so a disabled account, a password change
and a lost membership each say their own word, and before steps 10 and 11, so where the policy
would also refuse, the word is the one that names the removal.

Only a renewal, or a new keep, from a session made after the mark lifts the hold. Setting a
factor up again does not, time does not, and the mark is never cleared. A renewal pressed from a
session the removal ended, by a request the sign-in passed a moment before the removal and that
writes a moment after it, writes that session's own time and leaves the order held. A second
removal holds an order renewed since the first.

What this leaves as it was:

- **A run in flight when its author renews.** A run that reads between the removal and a renewal
  is ended at that read. A run made before the removal that makes no read until its author has
  renewed the order reads on for what is left of its lifetime (*How long*, above: 180 seconds
  today): the removal moves no generation, so nothing tells that run from one made after the
  renewal.
- **A person's own run.** It is judged by its session's row (step 7), which the removal revoked.
  The mark is not read for it, so a new sign-in asks and reads at once.
- **A clock set back.** Where the mark is later than the clock now reads, a sign-in made before
  the clock reaches the mark carries an earlier time, and an order renewed from it stays held
  until a renewal from a session made after the mark. The rule errs toward holding.
- **Orders kept before the column existed** hold the later of their keep and their last renewal:
  their session was made no later than that, so a removal after the upgrade holds them.

*The start record.* `agent.run.started`, written before the grant is registered, in the
organization the order reads. Nobody asked, so its actor is the system's and not the author. Its
metadata names the order (`order_id`) and the author (`author_account_id`, `author`) beside the
permissions, the expiry and the lifetime. The run's reads are under the run's own actor,
labelled with the author's email, as a person's are.

*Nothing is written.* An order's run writes its start record and nothing else: not the order's
row, not the account and not a session. A refused order is not marked by the grant. Pausing it
and saying why is the worker's, and it pauses only the order its claim read: a renewal committed
after the refusal stands, and the order runs at the next pass.

*The switch.* The feature flag `agent_standing_orders`, read by its key. This release does not
offer it: the key is in `WITHHELD_FLAGS` and not in the feature-flag registry, so no page and no
route turns it on, and the worker, a keep and a renewal take it for off whatever a stored row
says. Offered, it is off until an administrator turns it on under **Settings › Feature Flags**;
while it is off, every order's run is refused with `setting_off`. The routes that keep and renew
an order read the same key. A person's own question does not read it.

**Not here.** The page that shows a run is separate work. A grant lives in the memory of the
process that runs its run, and the run's reads are made inside that process, so nothing here is
shared between workers and nothing outlives a restart: a run cut off with its process reads as
interrupted once its grant's lifetime has passed.

## 5. Authorization

### 5.1 Permissions, not role strings

```python
class Permission(StrEnum):
    DEVICE_READ, APP_READ, VULN_READ
    CONNECTION_READ, CONNECTION_WRITE, CONNECTION_CREDENTIAL_READ
    FEATURE_FLAG_WRITE
    ACCOUNT_READ, ACCOUNT_WRITE
    AUDIT_READ
    TOKEN_CREATE
```

Endpoints declare `Depends(require(Permission.CONNECTION_WRITE))`. Roles are bundles:

| Permission | Viewer | Analyst | Auditor | Admin |
| --- | :-: | :-: | :-: | :-: |
| Device / app / vuln read | ✅ | ✅ | ✅ | ✅ |
| Connection read (config + health) | — | ✅ | ✅ | ✅ |
| Connection write | — | — | — | ✅ |
| **Connection credential read** | — | — | — | ✅ |
| Patch catalog sync | — | ✅ | — | ✅ |
| Patch plan create / review / investigate | — | ✅ | — | ✅ |
| Feature flag write | — | — | — | ✅ |
| Account read | — | — | ✅ | ✅ |
| Account write | — | — | — | ✅ |
| Audit read | — | ✅ | ✅ | ✅ |
| Token create (own) | — | ✅ | ✅ | ✅ |

`PATCH_CATALOG_SYNC` was added during implementation and isn't in the original list: `POST /api/jamf-patch/sync` triggers an outbound refresh of Jamf's public catalog. Harmless in content, but it hits a third party, so it shouldn't be something a read-only role can fire in a loop. Auditor is denied it precisely because read-only has to mean read-only — that asymmetry with Analyst is deliberate. `POST /api/fleet-catalog/refresh`, the check of Fleet's maintained-apps catalog on GitHub (#794), is the same kind of act and takes the same permission.

**Auditor** is the read-only admin: full visibility into configuration, accounts, roles, and audit history, with no write permission anywhere. It's a strict subset of Admin, which makes it safe to hand to someone outside the team during a review.

The `CONNECTION_READ` / `CONNECTION_CREDENTIAL_READ` split is what makes Auditor work, and it lands on a specific line:

- `CONNECTION_READ` covers configuration and credential **metadata** — `last_successful_auth_at`, `credentials_rotated_at`, `credentials_fingerprint`. These already exist on `MdmConnection` and are exactly what an auditor needs to answer "are these credentials being rotated?"
- `CONNECTION_CREDENTIAL_READ` covers **using a stored secret without being shown it**. Today that is exactly one route: `POST /connections/test`, which falls back to the stored credential when the payload omits one. The name is now wider than the thing — it was drafted expecting the webhook re-reveal §4.7 used to describe, and #203 ruled that reveal out, so nothing in the build reveals a secret value to anybody. The permission is kept under its original name rather than renamed: the line it draws — "may exercise a credential you may not read" — is the one that matters, and a rename would churn `permissions.py`, the frontend `PERMISSIONS` map, and every role fixture to say the same thing.

A destination URL's path and query can themselves be the credential, so the same permission draws that line too: without it `GET /destinations` answers with the origin followed by `/…`, and the audit file records the origin only.

So an Auditor can verify rotation hygiene without ever being handed a secret, which is the whole point of the role. Admin-only remains the correct home for the second permission.

The split bounds who may *see* a secret; on its own it does not bound where one may be *sent*, and #132 found that gap twice. A stored secret travels wherever the connection's `base_url` points, so both halves of the fix are invariants on that pairing rather than new permissions: `POST /connections/test` refuses the stored secret against any URL but the stored one (#200), and `PATCH /connections/{id}` refuses to move `base_url` unless the request re-supplies every stored secret field (#132). Guarding the row rather than each endpoint is deliberate — the nightly sweep reads `base_url` under no principal at all, so no permission check on a route could have covered it.

The same rule covers the other two stored secrets a caller can retarget. `PATCH /destinations/{id}` refuses to move `url` unless the request re-supplies `authSecret` (a destination moved to `authType: none` drops the stored one instead), and `PUT /system/ai/configs/{provider}` refuses to move `baseUrl` while keeping a stored key. The comparison is the whole URL, not its origin, because a shared host can route one path to one customer and the next to another. Both refusals are audited with the origin that was asked for. Each of the three is judged on the row as it is written, not as the request first read it: `PATCH /connections/{id}` and `PATCH /destinations/{id}` lock the row from the read to the commit, so two edits sent together are judged one after the other, and the AI save's single upsert carries the rule in its own `WHERE`, because a card that does not exist yet has no row to lock. Judged on an unlocked read, two requests that each passed alone could together leave a stored secret at a URL it was never entered for: one keeping the URL and writing back what it read, the other moving it with a typed secret.

Those two pin the secret to a URL; #131 bounds which URLs may be stored in the first place, because "wherever `base_url` points" was previously any address the container could reach — cloud instance metadata included. `app/core/egress.py` holds the rule and the reasoning: https only (plain http is an explicit `ALLOW_INSECURE_MDM_BASE_URL` opt-in, since the client-credentials POST carries the secret in its body), no credentials or query in the URL, and loopback, link-local, unspecified, multicast and reserved addresses, and `fd00:ec2::/32`, where Amazon serves metadata over IPv6, and the single addresses outside link-local where Google, Oracle, Akamai and Alibaba do, refused by literal and, best-effort, by what a hostname resolves to. Other private ranges stay allowed on purpose — on-premises Jamf Pro lives there, and a rule that refuses `https://jamf.corp.internal` breaks a legitimate install to prevent an attack that install's own admin has no need to mount. The scheme, the shape and a literal address are judged again whenever a run builds its client, a webhook's and a held sign-in's included (`app/mdm/jamf/connection.py`), because the opt-in belongs to the process and the URL to the row: turned off, it stops every connection saved as `http://` under it. What a hostname resolves to is judged only by the save and by Test connection, where a destination's delivery asks each time. That difference is deliberate, as of 2026-12-24: a lookup on every run would cost one per webhook, wait on a silent resolver where a proxy does the resolving, and refuse networks that work, and over https the server's certificate is what vouches for a name that has moved. `POST /connections/test` additionally bounds what comes *back*: a JSON error body up to 500 characters, and for anything else the status and content type only, so the endpoint stays diagnosable without being a read of whatever the caller pointed it at.

### 5.2 Forward-compat with IdP group mapping

Because grants live in `account_role` with a `source`, the later OIDC work is purely additive: a group→role mapping table, and a sync that reconciles only `source='oidc_group'` rows. Manual grants — including the break-glass admin's — are untouched by definition.

### 5.3 The access grain: kinds, never rows

Permissions name **kinds** of things (`device:read`, `destination:read`), never **which rows** a caller may see. Row-level, identity-bound scoping — site- or department-scoped operators, a `scope_filter` on `Account`, a permission member like `device:read:own-site`, or any implicit `WHERE` added from the session — does not exist and never will. Ruled 2026-08-30 (#111); the reasoning, the sanctioned path for multi-scope customers, and the labelling obligation that comes with it are in [docs/data-access-grain.md](data-access-grain.md).

The rule this section has to hold, because everything printed, stamped and recorded downstream depends on it: two callers with the same permissions, in the same tenant, on the same pod, passing the same parameters, get identical answers. The only row-scoping mechanism in the system is the tenant, and it lives in Postgres RLS (`app/core/tenancy.py`), above the request rather than inside it.

---

## 6. Logging

When this was written the entire logging story was `print(f"[siem] {payload}")` in `mdm/service.py`. Audit couldn't be layered onto that, so the logging foundation landed **first**.

### 6.1 Three streams, deliberately not merged

| | Application log | Audit log | SIEM stream |
| --- | --- | --- | --- |
| Where | stdout (JSON) | JSONL file on the data volume | customer's SIEM (exists) |
| Lifetime | ephemeral, container-scoped | 30 days, rotated daily | customer-controlled |
| Audience | whoever runs the container | compliance, incident response, log shippers | detection engineering |
| Content | everything, incl. debug | security-relevant actions only | inventory deltas |

The mistake to avoid is making the audit log a log *level*. Application logs get sampled and dropped under pressure; audit records are evidence and have to survive independently of how noisy the app is that day.

### 6.2 The unifying thread: `request_id`

Middleware assigns a UUID per request, stored in a `contextvar` so it reaches every log call without threading a parameter through call stacks. It lands on both the application log line and the audit event — so an analyst pivots from an audit record → `request_id` → the full application-log trace for that request, which is the difference between "someone changed the Jamf credentials" and knowing exactly what the request did.

`contextvars` also carries the resolved actor, which is what lets `audit()` be a one-liner at call sites instead of plumbing the principal into every service function.

### 6.3 `actor_label` is denormalized on purpose

Each event carries `actor_id` (stable, for correlation) *and* `actor_label` — the email as it was at the moment of the action. When someone's email changes, or an IdP rewrites it during a domain migration, the historical record still reads correctly.

This matters more in a file than it would in a table: there's no join to resolve `actor_id` back to a human-readable name, and by the time anyone reads a 3-week-old line the account may have been renamed or disabled. Every event has to be self-describing on its own line.

An agent run's reads (§4.11) have an actor of their own: `actor_type` is `agent_run`, `actor_id` is the run's id, and `actor_label` is the person's email as it stood when the run began, then `via agent run` and the run's id. The run's `agent.run.started` record is the person's own, and ties the two together by the run's id in `target_id`.

### 6.4 The audit file

Append-only JSONL — one self-contained JSON object per line — written to the **data volume**:

```
/app/data/audit/audit.jsonl          # current day
/app/data/audit/audit.jsonl.2026-08-02   # rotated, kept 30 days
```

> ⚠️ **The path must be under `/app/data`.** That's what `docker-compose.yml` persists for the app container (`looninspect-data:/app/data` — shared with the SQLite DB when this was written; since the Postgres move the database has its own volume and this one carries the audit log and TLS material). Audit written to `/app/logs` or the image filesystem is destroyed by the next `docker compose up --build` — which, given how often this app gets rebuilt during development, means the retention policy silently becomes "until the next rebuild."

**Rotation and TTL** come free from the stdlib:

```python
TimedRotatingFileHandler(
    path, when="midnight", utc=True,
    backupCount=settings.audit_retention_days,  # 30
)
```

`backupCount` *is* the TTL — the handler deletes the oldest file on each rotation, so 30 daily files is a rolling 30-day window with no cron, no cleanup job, and nothing to forget.

**Why a file rather than a table:**

- Every log shipper tails JSONL natively — Vector, Fluent Bit, Filebeat, Splunk UF. Mounting the volume is the entire integration, which is what makes "lots of other things can pick them up" true.
- Retention is a handler argument instead of a pruning job that has to be written, scheduled, and audited itself.
- Audit stays out of the DB backup/restore path, so restoring a database snapshot can't roll the audit trail backwards — a genuinely bad property for evidence.

**Details that are cheap now and painful to retrofit:**

- File mode `0600`, directory `0700`. The volume may be mounted by a sidecar shipper later.
- Flush on every write. Buffered audit that dies with the process is worse than useless, because it looks like the action never happened.
- If the write raises (disk full, permissions), log loudly to stderr and let the request proceed. The stricter posture — fail the request rather than act unlogged — is defensible for a security tool, but it turns a full disk into a total outage. Worth revisiting deliberately, not by default.
- **Single writer only.** The Dockerfile runs `fastapi run` with one worker today, which is what makes `TimedRotatingFileHandler` safe. Adding `--workers N` would have each process rotate independently and clobber the others. If workers ever get added, switch to `WatchedFileHandler` + external rotation.
- **A run of the same sign-in refusal is one record and a count (2026-12-15).** Two refusals can be sent again at once, as often as the sender likes, and each would otherwise be a line of its own:
  - a passkey sign-in refused before any account is known (§4.10);
  - a password sign-in from a locked pair (§4.6).

  `audit_repeated` (`core/audit.py`) writes the first of a run like any record and counts the same refusal again until the run ends: after a minute, or for a locked pair when the lock ends. It then writes one `<action>.repeated` record with these fields:
  - `repeated`;
  - `first_repeat_at` and `last_repeat_at`;
  - the last refusal's metadata, user agent and request id;
  - `several_addresses`, true when the repeats came from more than one address, in which case `ip` is null.

  The count is kept in this process, and the single writer above means there is only one. It is written by the first audit write after its run ends, or when the process exits. This is the one exception to flushing on every write: a process killed without exiting loses the count, never the run's first record. At most 1,000 runs are held at once. A refusal past that joins one run per action, whose closing record has `several_keys: true` and names none of the refusals' metadata.

**Known limitations — accepted for now, document them for users:**

The audit file is a local buffer and troubleshooting aid. It is explicitly **not** a compliance system of record, for four reasons:

1. **It's container-local.** `docker compose down -v`, a pruned volume, or a lost host takes the trail with it.
2. **It's not tamper-evident.** Anything that can mount the volume can rewrite or delete lines. No hash chain, no WORM storage, no signature.
3. **Retention is capped at 30 days** by design — shorter than most audit-retention obligations.
4. **It's single-node**, with no aggregation across deployments.

Users who need durable, tamper-resistant, or long-retention audit should forward events to a SIEM, which is the tool built for exactly those properties. **That integration does not carry audit events yet** — the outbox/destinations pipeline has since shipped for inventory and run events, but no `audit.*` event type rides it. Worth stating plainly in user-facing docs rather than letting people assume a file on a container volume satisfies an audit requirement; that assumption is only discovered to be wrong during an incident.

Example line:

```json
{"occurred_at":"2026-08-03T14:22:07Z","action":"connection.credentials.updated","outcome":"success",
 "actor_type":"account","actor_id":"9f2c...","actor_label":"kyle@corp.com","target_type":"mdm_connection",
 "target_id":"3","request_id":"7b1e...","ip":"10.0.0.4","metadata":{"changed":["client_secret"]}}
```

Config added to `core/config.py`:

```python
audit_log_path: str = "./data/audit/audit.jsonl"  # /app/data in the container
audit_retention_days: int = Field(default=30, ge=1, le=3650)
log_level: str = "INFO"
log_format: str = "json"   # "console" when debug
```

### 6.5 Redaction

A central `redact()` applied to all audit metadata and log payloads, with a denylist keyed off the existing `CREDENTIAL_SCHEMAS` field names, so `client_secret` / `api_key` / `license_key` can't reach a log line or an audit event. Given this app's entire value proposition is encrypting those at rest, spilling them into a plaintext file on disk would be a genuine incident — and unlike a DB column, a file is trivially readable by anything that mounts the volume.

Credential *changes* are audited as `changed_fields: ["client_secret"]` — field names only, never values.

> **Correction to the original plan — and the upstream half, fixed.** This section previously said to record "the existing 3-char fingerprint" alongside the changed fields. That was wrong: until #316, `MdmConnection.credentials_fingerprint` was literally `secret[:3]` — the first three characters of the plaintext secret, not a hash of it — and writing that into a long-lived plaintext file on a shared volume would have defeated the point of the audit log's redaction. It was never recorded; `changed_fields` already answers "did the secret rotate?", which is all the fingerprint was there for.
>
> The larger issue was upstream and predated this work: that same value was returned by `GET /api/mdm/connections`, so **every role with `CONNECTION_READ` — Analyst and Auditor included — could read the first three characters of every Jamf client secret.** #316 replaced it with the first twelve hex characters of `SHA-256(secret)` (`app.mdm.credentials.credential_fingerprint`): the same "has this changed?" answer with nothing of the value in it. Fingerprints stored before the change were cleared by the migration rather than re-derived — the plaintext lives only in `credentials_encrypted`, and a migration that decrypts is one that fails at boot whenever the key is absent or rotated — and are re-stamped the next time a secret is saved; `credentials_rotated_at` keeps its answer throughout. The audit log still does not record it: `changed_fields` is the answer, and a second copy of secret-derived material buys nothing.

### 6.6 Reading and forwarding — out of scope for now

The file is the interface. The outbound event bus and the fetch API are yours to build, so this design deliberately stops at "events land on disk, correctly shaped."

One note for whenever that API arrives: reading JSONL means scanning files. At this app's event volume that's fine for a long time, and premature indexing would be exactly the complexity we're avoiding. The signal that it has stopped being fine is wanting to filter by actor or target across the full 30-day window in a UI — that's when a queryable index earns its keep, and the file remains the source of truth underneath it.

**SIEM forwarding of audit events is the documented answer to §6.4's limitations, and it remains unbuilt.** Existing `stream_event()` in `mdm/service.py` stays as-is for `device.inventory.changed` and is not extended to audit events in this phase. *(Since superseded: the event outbox in `app/core/outbox.py` replaced `stream_event()` and now delivers inventory and run events to real destinations — audit events are still not among its event types.)* What Phase 3 should ship is the seam, not the implementation: audit events already carry a stable JSON shape, so the eventual forwarder is a consumer of the same payload the file receives — no re-modelling, no second event schema to keep in sync.

Until it exists, the supported aggregation path is tailing the JSONL off the mounted volume with any shipper (Vector, Fluent Bit, Filebeat, Splunk UF). That's worth putting in the user docs, since it's a real answer available today and costs us nothing to support.

---

## 7. Frontend

The existing `features/auth/index.ts` stub already has the right shape (`AuthStatus`, `AuthUser` with a string `id`) — it just has no implementation.

- **`AuthProvider`** (zustand, already a dependency) bootstraps via `GET /api/auth/me` on mount. `status: "unknown"` gates the first paint so a refresh doesn't flash the login screen at an authenticated user.
- **Route guard** wraps the `<App />` element in `routes.tsx`, preserving the attempted path for post-login redirect.
- **`apiRequest`** ([config/api.ts](../frontend/src/config/api.ts)) gains: `X-CSRF-Token` injection on mutations, `401` → clear state and bounce to login, `403` → a distinguishable permission error rather than the current generic `API request failed: ${status}` throw.
- **Permission-aware nav** hides Settings/Connections for non-admins. Presentational only — the server is the authority, and every endpoint enforces independently.
- New pages: Login, first-run Setup, Account settings (password, API tokens), Admin → Accounts. No audit UI — the audit file has no read API yet by design (§6.6).

---

## 8. Delivery phases

| Phase | Scope | Why here |
| --- | --- | --- |
| **0** ✅ | Structured logging, `request_id` middleware, contextvars, `redact()` | Audit depends on it; nothing else can be attributed without it |
| **1** ✅ | Accounts, identities, sessions, default-deny, CSRF, login UI, first-run claim | Closes the open-door problem — the actual point of the exercise |
| **1a** ✅ | Carry the unused SCIM columns (`username`, `external_id`, `is_service_account`) in the Phase 1 migration | Free now; a migration + data reconciliation later. §3.5 |
| **2** ✅ | Permissions, roles, per-endpoint enforcement, nav gating | Needs Phase 1's principal to enforce against |
| **3** ✅ | Audit events → JSONL file, 30d rotation, redaction | Needs both a principal and the logging foundation |
| **4** ✅ | API tokens + management UI | Unblocks the macOS client |
| **5** ✅ | Account management: create/disable, role assignment, password reset and self-change | RBAC was unusable without it — four roles and no way to grant any of them |
| **6** ✅ | TLS modes (`off` / `self-signed` / `provided`), proxy-header trust | Phase 1 made HTTPS load-bearing; see below |
| **Later** | OIDC/Okta, SCIM (TOTP shipped in v2.0.0, and passkeys since #955: §4.10 and §9) | Additive by construction if §3.1 holds |
| **Deferred** ✅ | Webhook header auth (§4.7) | Was deferred out of the phase train; since shipped as #14 |

### Phase 5 notes — account management

The deactivation cascade designed in §3.5 is now actually wired: disabling an account
sets `status='disabled'` *and* revokes every session and API token synchronously.
Verified that a disabled operator's live session and bearer token both stop working
immediately, and that re-enabling does not resurrect them — they were revoked, not
merely refused.

**Containment ends what is in flight too (2026-12-09).** The revocation is one
`UPDATE … WHERE revoked_at IS NULL` per table, and under READ COMMITTED that sees only
rows committed before it ran. A sign-in that had already accepted the old password, or a
token mint or tenant switch that had already authenticated, wrote its row after the
UPDATE and kept working, through a reset and through a disable and re-enable. So the
account carries a `credential_generation`, and every session and token the generation it was
minted under: a sign-in reads it with the account, before the password hash; the
second-step challenge carries it, signed; a token or a switched session takes the minting
session's. Disable, an admin reset and a password change move it as their first write,
and authentication refuses — and revokes — a credential whose generation is not the
account's, reading the two in one statement. The generation was chosen over serialising
each minting path on a row lock because the refusal then lives in the two places every
request already passes (`account_for_session`, the bearer check), not in every path that
mints, including ones not written yet.

The same first write orders the two password flows against each other. A self change moves
the generation only from the one its session authenticated at; an admin reset or a disable
that committed while the change was checking the old password has already moved it, so the
change is refused (`409`, *Your password was not changed…*) instead of writing over the
reset. A change that gets there first holds the account row, and the reset waits and writes
its password last.

**Guards**, in priority order. Self-demotion is checked *before* the last-admin rule,
because an admin removing their own admin role in a two-admin system passes the
last-admin check and still locks themselves out of the page they'd need to undo it:

- An admin cannot disable their own account.
- An admin cannot remove their own admin role.
- The last active admin cannot be demoted or disabled by any path.

**Password flows are deliberately asymmetric:**

| | Self change | Admin reset |
| --- | --- | --- |
| Requires current password | ✅ | — (it's the recovery path) |
| Your own session | kept | revoked |
| Other sessions | revoked | revoked |
| API tokens | **survive** | revoked |
| Sessions and tokens still being minted as it commits | ended | ended |
| A locked second step and its count of refused codes (§4.6) | kept | cleared |

Tokens surviving a self-change is the debatable one, and it's intentional: a routine
password rotation shouldn't silently break the macOS client and every CI job. An
administrative reset is a compromise-recovery action, so it severs everything. The UI
states which is which rather than leaving it as a surprise. A self change carries the
caller's session and the live tokens to the new credential generation in the transaction
that moves it; anything still being minted when it commits stays on the old one and ends.

Password changes require a session — a bearer token cannot change its owner's password,
or a leaked token could lock the actual owner out of their own account.
The administrative reset refuses the caller's own account (409): it asks for no current
password, so a session that was taken over could otherwise set one its owner does not know.
Your own password changes under My Account. Both resets, and every other account write,
need a session (§4.3).

### Phase 6 notes — TLS

Three modes, selected by `TLS_MODE`. Self-signed certificates are generated with the
`cryptography` dependency that was already present, persisted to the data volume (a new
fingerprint on every restart would train operators to click through certificate
warnings), and written with the key at `0600`.

**Why self-signed is worth supporting at all:** buyers ask whether everything is
encrypted and get stuck on the load-balancer-to-container hop, even when the ALB
already terminated public TLS and the remaining hop is inside a VPC. Serving TLS at the
application process answers that without an argument. Confirmed during verification
that browsers reject the certificate with `ERR_CERT_AUTHORITY_INVALID` — that is
inherent to self-signed and exactly why `provided` exists.

**Two bugs from earlier phases fixed here:**

- `secure_cookies` was derived from `debug`, conflating two unrelated things. It is now
  its own setting, defaulting to on, with a startup warning that names the exact
  failure mode — serving plain HTTP off-localhost drops the session cookie and sign-in
  fails silently.
- Audit events recorded the reverse proxy's address as the client IP. `proxy_headers`
  is now on with `FORWARDED_ALLOW_IPS` deciding whose `X-Forwarded-For` is believed,
  defaulting to localhost only so the header can't be forged by anything that reaches
  the port. Two later amendments (2026-12-09, §4.6): the Mac app, where every caller *is*
  localhost and none is a proxy, turns forwarded headers off; and `*` starts with a
  warning naming the fix, the proxy's address or subnet, which the compose file now
  advises in place of the wildcard it used to offer.

**Bonus:** replacing `fastapi run` with `app/serve.py` (which calls
`configure_logging()` before `uvicorn.run(..., log_config=None)`) eliminated the
non-JSON startup lines documented in §11. Every line the process emits is now
structured, including uvicorn's own.

MFA was explicitly out of scope for v1. The model above doesn't block it: TOTP secrets become another `auth_identity` row (encrypted with the existing `EncryptedString`), and `session.auth_method` already carries what's needed for step-up.

---

## 9. New dependencies

| Package | Purpose | Note |
| --- | --- | --- |
| `argon2-cffi` | Password hashing | Direct, not via `passlib` — passlib is effectively unmaintained |
| `pyotp` | TOTP (#653) | The secret is an `auth_identities` row, provider `totp`, encrypted with `EncryptedString`; recovery codes are argon2id hashes on the same row |
| `fido2` | Passkeys (#955): the WebAuthn checks on a registration and a sign-in | Yubico's python-fido2, 2.3. Its one dependency is `cryptography`, already here; §4.10 is what the app puts around it |
| *(none for OIDC yet)* | | `authlib` when Phase "Later" starts |

**Why `fido2` and not `webauthn` (py_webauthn), the other maintained library (#955).** Three reasons, in the
order they weighed. It adds nothing to the dependency tree: py_webauthn 3.x brings `pyOpenSSL`, `cbor2`,
`pyasn1` and `pyasn1-modules` with it. With no attestation verifier passed it verifies no attestation at all,
which is the ruled default (any authenticator, attestation not checked), where py_webauthn checks whatever
attestation statement a browser forwards and can refuse a working authenticator over it. And it takes an origin
check as a function, so the comparison stays the app's exact one (§4.10) rather than its own rule, which accepts
any HTTPS origin under the relying-party id. Its cost is a ceiling: it pins `cryptography` below 54, so a
`cryptography` bump past that waits for a `fido2` release that lifts it, and Dependabot's bump of either says so.

**No frontend helper.** The browser's own JSON methods (`PublicKeyCredential.parseCreationOptionsFromJSON()`,
`parseRequestOptionsFromJSON()` and `toJSON()`) are in Chrome and Edge 129, Firefox 119 and Safari 18.4, every
engine current since March 2025, so the page sends the server's options and the browser's answer as JSON with no
base64url code of its own. The bundle still loads in older browsers (Vite's default build target reaches
Safari 16); there the methods are absent, the sign-in page shows no passkey control, My Account says the browser
is too old for one, and the password works as it always did. A helper library would buy those browsers a passkey
at the price of a dependency on the sign-in page; that trade can be made later, additively, if anyone asks.

TOTP's delivery phase is v2.0.0 (#653): the identity and the second sign-in step, enrolment and recovery codes,
then the `mfa_required` policy (`off` | `admins` | `everyone`, default `off`, break-glass exempt) with its gate,
administrative removal and regeneration. The sign-in, My Account and Accounts pages are its frontend half.

Everything else — session tokens, CSRF, HMAC, API tokens — is stdlib `secrets` / `hmac` / `hashlib`.

---

## 10. Open questions

None blocking. Everything below is decided.

### Resolved

- **Read-only admin** → yes, as the **Auditor** role: a strict subset of Admin with no write permissions and no access to secret values. See §5.1.
- **Session lifetime** → `session_lifetime_seconds`, sliding idle timeout, default 3600. `0` = unlimited; any other value is 60s–14d. See §4.1.
- **Audit retention** → 30 days, as daily-rotated JSONL on the data volume; `backupCount` enforces the TTL. Container-local storage is an accepted limitation, documented, with SIEM forwarding (stubbed) as the answer for durable retention. See §6.4.
- **Audit read API / outbound bus** → out of scope; the file is the interface. See §6.6.
- **OIDC account linking** → auto-link, gated on `email_verified`. See §3.4.
- **SCIM readiness** → three unused columns carried in the Phase 1 migration (`username`, `external_id`, `is_service_account`), plus deactivation cascading to sessions and tokens. Groups deferred as safely additive. See §3.5.
- **Webhook authentication** → per-connection static header credential (`X-API-Key`), pasted into Jamf Pro as the header object Set up shows. Was deferred; since shipped as #14. **Write-only, single-value rotation** — ruled on #203 after this line and §4.7 were found describing a generate-and-reveal design that never shipped — and **generated in the browser, shown once, with Rotate as the recovery** since #406. See §4.7.
- **Testing** → was deferred to a later iteration; the suite has since landed — a pure-logic lane plus a `RUN_DB_TESTS`-gated Postgres lane, both in CI. See §11.

---

## 11. Implementation notes worth not rediscovering

**Hiding a page is not the same as hiding its controls.** Phase 2's first pass gated the Settings *nav* and the *route*, and the Auditor still landed on a fully-populated Connections page with a live "Add connection" button. The API refused the write, so nothing was exposed — but a read-only role discovering its limits through a 403 is a UI bug, and the permissions payload exists specifically to prevent it. Any page reachable by more than one role needs its write controls gated separately from the route.

**The frontend `PERMISSIONS` map is hand-synced with `app/core/permissions.py`.** A typo there fails *open* in the UI — the control renders, the API still refuses, and the user gets a 403 instead of a hidden button. Not a security hole, but it makes the mistake invisible until someone hits it. Worth generating from the backend enum if this list grows.

**FastAPI's built-in docs bypass global dependencies.** `/docs`, `/redoc`, and `/openapi.json` are mounted as plain Starlette routes, not `APIRoute`s — so `FastAPI(dependencies=[...])` never runs for them, and the default-deny layer silently did not cover the one surface that enumerates the entire API. Fixed by disabling the built-ins (`docs_url=None`, etc.) and re-registering them as real routes in `main.py`. Worth re-checking whenever anything else gets mounted outside the router.

**SQLite gives back naive datetimes**, even from `DateTime(timezone=True)` — there's no timezone type to round-trip through. Comparing one against `datetime.now(timezone.utc)` raises `TypeError`, which took out session expiry, the sliding-window refresh, and the lockout check all at once. `app.core.auth.as_utc()` re-attaches UTC on read; every comparison against a stored timestamp has to go through it. This will come back in Phase 4 with token expiry. *(Historical since the Postgres move in #29 — asyncpg round-trips tzinfo — but `as_utc()` remains and comparisons still route through it.)*

**Objects built in Python have no loaded relationships.** `account.roles` on a freshly constructed `Account` triggers a lazy load, which under asyncio raises `MissingGreenlet` rather than quietly issuing a query. `lazy="selectin"` only helps when the object came from a query — after `create_account()` the relationship needs an explicit `await db.refresh(account, ["roles"])`.

**Two things hijack logging config, and both were found the hard way in Phase 0.**

*Alembic.* `migrations/env.py` calls `fileConfig(config.config_file_name)`, which applies `alembic.ini`'s `[loggers]` section **globally** — replacing the app's handlers with a console formatter and dropping the root level to WARNING. Because migrations run in-process at startup, every log line after the first migration silently changed format and level. Fixed by guarding the call behind `config.attributes.get("configure_logger", True)` and setting that flag to `False` in `core/database.py`. The alembic CLI is unaffected, since nothing sets the flag there.

*fastapi-cli.* `fastapi run` imports the app module to resolve the import string **before** uvicorn applies its own `dictConfig`. So a `configure_logging()` call at module import gets overwritten, and uvicorn's loggers come back with their own handlers and `propagate=False`. Fixed by calling `configure_logging()` a second time at the top of `lifespan()`, once uvicorn has finished. The function is idempotent by design for exactly this reason.

The general lesson for later phases: anything that calls `logging.config.fileConfig` or `dictConfig` after startup will silently take over the audit handler too. Worth checking whenever a library is added.

**Four log lines will never be JSON**, and that's accepted: `uv`'s build output, fastapi-cli's startup banner, and the two `INFO:     Started server process` / `Waiting for application startup` lines uvicorn emits between its own logging setup and lifespan. All are pre-application output containing no app data. Eliminating them would mean replacing `fastapi run` with a direct `uvicorn` invocation plus `--log-config`, which costs more than it's worth.

**Existing deployments get locked out on upgrade — intentionally.** Anyone already running LoonInspect has zero accounts, so their first request after upgrading lands on the setup flow. That's the correct behavior, but it means this upgrade isn't a no-op: the claim token in `docker compose logs` becomes required reading. Needs a README line before release, or it reads as a broken build.

**Create the audit directory at startup.** `/app/data/audit/` isn't in the image, and the volume mounts empty on first run. `mkdir(parents=True, exist_ok=True)` in `lifespan()` *before* the log handler attaches — otherwise first boot dies on a missing path, and it presents as a Docker problem rather than an application one.

**Expired sessions need reaping.** They accumulate indefinitely otherwise. APScheduler is already wired up in `main.py`; this is one more daily job beside the existing sweeps.

**New frontend pages need i18n entries.** Every existing page goes through `useLocale()` with `en.ts` and `de.ts`. Login, Setup, and Account settings need both, or they'll be the only untranslated screens in the app.

**CORS becomes near-vestigial — leave it, but watch it.** Prod is same-origin and dev goes through the Vite proxy, so `cors_origins` does no load-bearing work in either. The thing to prevent is a future `allow_origins=["*"]`: combined with the existing `allow_credentials=True`, that turns into a session-theft primitive.

**Testing is deferred** to a later iteration, ahead of public release. What that leaves uncovered in the meantime is worth naming: the default-deny allowlist (§4.4) is the one piece with no compile-time safety net — a new router is protected automatically, but nothing catches a mistaken *addition* to `PUBLIC_PATHS`. When tests do land, the highest-value one by a wide margin is a parametrized sweep over `app.routes` asserting every route either requires a principal or is explicitly allowlisted. It's roughly fifteen lines and it permanently closes the "someone shipped an unprotected endpoint" class of bug. *(Status, 2026-08-29: the suite has since landed — pure-logic and `RUN_DB_TESTS` Postgres lanes, both in CI — but this specific route sweep has not been written. The recommendation stands.)*
