# Installing and running LoonInspect

Status: **runbook**, 2026-12-22 · the long form of the [README](../README.md)'s Quick start, step for step, and what
comes after it: upgrading, reading which build you run, and accounts. Encryption, proxies and response headers are in
[`network-security.md`](network-security.md); what the daily update check sends is in [`update-check.md`](update-check.md);
backup, restore and rollback are in [`operations.md`](operations.md).

LoonInspect is deployed as two containers: the application — one image carrying both the
React frontend and the FastAPI backend — and a Postgres alongside it. `docker compose up
--build` builds natively for your machine, Apple Silicon included. The images CI builds are
multi-arch (`linux/amd64` + `linux/arm64`), and from v1.1.0 each release publishes them as
`ghcr.io/loonsecio/looninspect` and `ghcr.io/loonsecio/looninspect-db` under its tag, so step 4
can pull a release instead of building it. The two images are private, though this repository
is public: a pull needs Docker signed in to `ghcr.io` as a GitHub account the project has given
read access to them, and building from source needs no sign-in.
Both are in the bundle; nothing external is required, and the database port is never
published to the host.

## 1. Clone the repository

```bash
git clone https://github.com/LoonSecIO/LoonInspect.git
cd LoonInspect
```

`main` is where work lands between releases. To run the newest release instead, check out its tag:

```bash
git checkout "$(git tag --list 'v*' --sort=-v:refname | grep -v -- -rc | head -1)"
```

## 2. Configure environment variables

```bash
cp backend/.env.example .env
```

Generate an `ENCRYPTION_KEY` and add it to `.env` (used to encrypt MDM connection secrets at rest — required, the app won't start without it; it can be rotated later, [operations.md §1](operations.md)):

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

A host with no Python `cryptography` (one that only pulls the images has no reason to carry it)
makes the same kind of key with `openssl rand -base64 32 | tr '+/' '-_'`.

Then set the two database passwords, which are also required. Hex rather than base64:
these end up inside a connection URL, where a `@` or `/` truncates the string instead of
failing.

```bash
printf 'POSTGRES_PASSWORD=%s\nPOSTGRES_APP_PASSWORD=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" >> .env
```

Two of them because the application deliberately does not connect as a superuser: a
superuser bypasses row-level security silently, which would leave every tenant isolation
policy attached and enforcing nothing. `POSTGRES_PASSWORD` creates the database;
`POSTGRES_APP_PASSWORD` belongs to `looninspect_app`, which the app actually uses. Both
are read once, when the database volume is first created.

A SIEM webhook URL is optional for a first run. Jamf Pro connections aren't configured via `.env` — add them from the app itself once it's running, at `/api/mdm/connections` or the Settings page.

Everything else is optional and already at its default: `docker-compose.yml`
lists every setting the app reads under the app service's `environment:`, each under a
comment naming the page that explains it, and ends that block with the few it does not
pass and why. To change one, add `NAME=value` to `.env` and run `docker compose up -d`.

## 3. Create the Jamf Pro API Role and client

Do this in Jamf Pro before adding the connection, at **Settings → System → API roles and
clients**. Create an **API Role** holding the privileges below, then an **API Client**
assigned to that role; the client's Client ID and Client Secret are the two values
LoonInspect asks for. Everything LoonInspect does to Jamf Pro is a read — no privilege
below writes anything, and none is a CRUD privilege.

| Jamf Pro privilege | What it buys | Without it |
| --- | --- | --- |
| `Read Computers` | Computer inventory, and the per-device fetch a webhook triggers | **Nothing works.** Every sweep and every webhook fetch fails |
| `Read Smart Computer Groups` | Smart-group definitions and their criteria | Devices still sync. Smart definitions are unavailable and the run log records skipped group departures. |
| `Read Static Computer Groups` | Static-group names and sites, including empty groups | Devices still sync. Check the run log for skipped group departures. |
| `Read Computer Extension Attributes` | Extension-attribute definitions — the census a deleted attribute is absent from | Devices still sync and their attribute values are still read; the definitions are not observed, and the run log says so |
| `Read Computer Inventory Collection Settings` | What Jamf was configured to collect — the "aperture" recorded beside every reading | Readings are kept with `available: false`, so a later collection change can't be told apart from a real device change |
| `Read Departments` | Department names | `departmentId` is stored and filterable, but shows as a bare number |
| `Read Buildings` | Building names | `buildingId` is stored and filterable, but shows as a bare number |

Type the names exactly as spelled above — they are Jamf's own strings, and the API Role
editor searches on them.

> **The "Test connection" button does not check any of this.** It performs the OAuth
> client-credentials exchange and nothing else, because that is the only call to Jamf
> Pro that needs no privilege. An API Role with every box unticked passes the test and
> then sweeps zero devices. If a connection tests green and the first run comes back
> empty, the role is where to look.

**Jamf Pro version.** This is verified against **Jamf Pro 11.31.1**. The client calls
the newest generation of each endpoint family — `v4` computer inventory, `v3` smart
groups, `v2` inventory collection settings — and Jamf's API reference does not state
which release first served them, so we don't publish a minimum: 11.31.1 is the version
we can stand behind, not the earliest that works. Two consequences worth knowing on an
older server: the inventory reads have no fallback to an older endpoint version, so a
Jamf Pro that doesn't serve `v4` fails outright rather than degrading; and
`cfBundleVersion` arrived in Jamf Pro 11.31, so before that a build-only bump under an
unchanged marketing version is not visible to anyone, including Jamf.

## 4. Build and run

```bash
GIT_SHA=$(git rev-parse --short HEAD) docker compose up --build
```

This builds the frontend, bundles it into the FastAPI image, and starts the app at <http://localhost:8001>. API docs are at <http://localhost:8001/docs>.

**Or pull a release instead of building it** (v1.1.0 and later). `docker-compose.pull.yml`
names the two published images in place of both builds. The images are private, though this
repository is public: being able to open the repository does not let an account pull them. Sign
Docker in to `ghcr.io` first, once per host, as a GitHub account the project has given read
access to the two images; without one, build from source as above, which needs no sign-in:

```bash
docker login ghcr.io -u <your GitHub username>
```

At `Password:` paste a personal access token (classic) that carries `read:packages`, made
under GitHub › Settings › Developer settings; the registry takes no other kind of token, and
not the account's password. `Login Succeeded` is the answer to wait for. Then check out the
release's tag, so the compose files are the ones that go with its images, and name the tag in
`.env` with the file list that makes every later `docker compose` command read the override
too:

```bash
git fetch --tags && git checkout v1.9.0
printf '\nCOMPOSE_FILE=docker-compose.yml:docker-compose.pull.yml\nLOONINSPECT_VERSION=v1.9.0\n' >> .env
docker compose pull
docker compose up -d
```

No `latest` is published: the release `.env` names is the one that runs until you change it.
The override needs Docker Compose 2.24 or newer (`docker compose version`). On Windows, `;`
separates the files. With the external database below, `COMPOSE_FILE` is
`docker-compose.yml:docker-compose.external.yml:docker-compose.pull.yml`, and that section's
commands go without their `-f` flags: a `-f` replaces the list, so its `up -d --build` would
build from source. A pull that stops at `unauthorized`, `denied` or `not found` is
[troubleshooting.md](troubleshooting.md) §10 step 4.

> **Note:** the container logs and `docker ps` will show the address as `0.0.0.0:8001` — that's the server listening on all interfaces, not a URL you can open. Use `http://localhost:8001` (or `127.0.0.1:8001`) in your browser instead; some browsers will refuse to navigate to `0.0.0.0` directly.

The static assets that ship inside the image have a deliberate caching policy: a
content-hashed file under `/assets/` (Vite's fingerprinted JS, CSS and imported assets)
is served `Cache-Control: public, max-age=31536000, immutable` and gzip-compressed when
your browser accepts it, since the filename changes on every rebuild. The page shell
(`index.html`) and anything else — favicons included — is served `no-cache` instead, so
a returning browser always revalidates and a new build is picked up immediately; a
matching `ETag`/`If-None-Match` earns a real `304` rather than re-sending the body. A
request for a bundle that no longer exists under `/assets/` gets a `404`, not the SPA
shell as a misleading `200`.

### Running against a PostgreSQL you run

The bundled database is one shape, not the only one (#654). Set `DATABASE_MODE=external`
and point `DATABASE_URL` at your server, asking for TLS: `?ssl=require`, or `verify-ca` /
`verify-full` with a root certificate. A URL that could fall back to plain text is refused at
startup, in a sentence that names the parameter. Prepare the application role once with the
program the hosted pods run, as your server's master user, then start the app without the
bundled service:

```bash
docker compose -f docker-compose.yml -f docker-compose.external.yml run --rm --no-deps \
  -e PGHOST=db.example.internal -e PGDATABASE=looninspect -e PGUSER=master -e PGPASSWORD='…' \
  -e APP_USER=looninspect_app -e APP_PASSWORD='…' db looninspect-db-init
docker compose -f docker-compose.yml -f docker-compose.external.yml up -d --build
```

Before it migrates, the app checks the role it connected as: not a superuser, no
`BYPASSRLS`, able to create in schema `public`. Anything else is refused in a sentence,
because a superuser bypasses row-level security silently and every tenant policy would be
decoration ([troubleshooting.md](troubleshooting.md) §4). Two app containers
starting together against one database take turns on the migration. `docker-compose.yml`
still asks `.env` for `POSTGRES_PASSWORD`; in external mode it is unused and may be anything.
The override needs Docker Compose 2.24 or newer. PostgreSQL 17 is what the bundle ships and
what this was run against.
[operations.md](operations.md) §8 has backup, restore, upgrade and rollback for
this shape.

## 5. Point it at Splunk

Destination URLs default to HTTPS in the UI. A trusted lab SIEM without TLS can use
**Allow HTTP (lab only)** per destination, with a warning that credentials and events
travel unencrypted. Existing configurations can inherit `ALLOW_INSECURE_DESTINATION_URL`.
`*.internal`, `localhost`, `127.0.0.1`, and `::1` are permitted hosts; a deployment can
restrict other hosts with `DESTINATION_ALLOWED_HOSTS`. Link-local metadata addresses
remain blocked. See [`splunk-setup.md`](splunk-setup.md) for the policy and setup.

The onboarding stepper's third step is "Send it to Splunk", and there is more to it than
a URL: HEC ships disabled, the "Secret" field means the HEC token, the index comes from
the token rather than from anything LoonInspect sends, and Splunk's stock self-signed
certificate is refused by default. **[splunk-setup.md](splunk-setup.md)** walks
through all of it, including a `props.conf` stanza to hand your Splunk team and what to
do about that certificate without turning verification off.

## 6. Point Jamf Pro's webhooks at it (optional)

The sweep reads every Mac on its schedule; a webhook reads one Mac the moment Jamf Pro
says it changed. There are two halves. In LoonInspect, **Set up** on the connection's
**Webhook** collection (Settings › Connections) turns receiving on and gives you the
address to post to and a header, `{"X-API-Key":"…"}`, shown once. In Jamf Pro, two
webhooks — `ComputerInventoryCompleted` and `ComputerAdded` — post JSON to that address
with that header as their Header Authentication. Jamf Pro has to be able to reach
LoonInspect over HTTPS, which a laptop is not. **[jamf-webhooks.md](jamf-webhooks.md)**
walks through both halves, the timeouts, rotating the secret, and how to see it work.

## 7. Back it up before you need to

**[troubleshooting.md](troubleshooting.md)** is where to start when something is not working. Each path begins with
what you see on the screen and ends in a fix or a named state to report.

**[operations.md](operations.md)** is the operator runbook: what to back up
(the database *and* `ENCRYPTION_KEY` — a dump without the key restores an instance whose
every MDM connection is permanently unreadable), the `pg_dump` and `psql` commands to do
it, what a restore does to in-flight outbox rows and the run mutex, how upgrades and
rollbacks actually behave, and how to read an older image that will not start. Every
command in it was run against a throwaway stack and the real output is printed beside it.

**[KNOWN_ISSUES.md](../KNOWN_ISSUES.md)** is the measured limits list — what grows without
bound, at what rate, at what fleet size it bites, and the workaround for each. Read it
before sizing the database volume.

## Upgrading an existing install

Migrations run unattended at startup, so `docker compose up -d --build` on a newer
release's tag (`git fetch --tags && git checkout <tag>`) *is* the upgrade. Take a dump
first, and read [operations.md §4–5](operations.md) before rolling one back: from
`v1.1.0` on, one step back is an image swap, but going back to the `v1.0.0` image, or further
than the newer release allows, needs the downgrade run from the newer image first.
Settings › Support › **Updates** prints the steps with the latest release's tag filled in.
From `v1.2.0` the update check asks LoonSec's update service, which counts the instance;
[`update-check.md`](update-check.md) says what it sends and how to keep the notice without being
counted, so that it can be decided before the update.

An install that pulls (`docker-compose.pull.yml` in `COMPOSE_FILE`) takes the same dump and
checkout, then changes `LOONINSPECT_VERSION` in `.env` to the new tag and runs
`docker compose pull && docker compose up -d`. That pull needs the host's `ghcr.io` sign-in
from step 4, which lapses when its token expires. The Updates block's build line changes nothing
there: with the override in force there is nothing to build, so the old version keeps running.

The container now runs as a non-root user (`looninspect`, uid 10001) rather than
as root. A data volume created by an earlier version is owned by root, and the
new container cannot write to it — it will exit at startup with
`PermissionError: [Errno 13] Permission denied: 'data/audit'`.

Fix it once, with the stack stopped:

```bash
docker run --rm -v looninspect_looninspect-data:/data alpine chown -R 10001:10001 /data
```

Substitute your own volume name if it differs; `docker volume ls` will show it.
Volumes created from this version onward inherit the right ownership and need
nothing.

For day-to-day development with hot-reloading instead, see [backend/README.md](../backend/README.md) and run the frontend separately with `npm run dev` inside `frontend/` (proxies `/api` to the backend on port 8001).

## Which build am I running?

Builds are named `YYYY.MM.DD+<sha>` — the date answers "how old is this?", the sha
answers "exactly what code?". A local build following the command above gets the short
sha; images built by CI, a pulled release's among them, carry the full 40-character one.
Three ways to read it, in the order you'll reach for them:

**In the app.** The sidebar footer carries it on every page — but the sidebar is hidden
below 768px and can be switched off, so **Settings → My Account** shows the same value
and is always reachable. Either way, any signed-in account can see it.

**Over the API.** Any session or API token can ask — no permission required, so even a
narrowly scoped token works:

```bash
curl -s -H "Authorization: Bearer $LOONINSPECT_TOKEN" https://your-host/api/system/version
```

**From the host, without signing in.** The image carries the same answer, so a locked
-out operator — or one whose container won't start — can still find out:

```bash
docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}} built {{.Created}}' looninspect-app-1
```

The sign-in page deliberately shows nothing. A build identifier is a precise statement
about which published fixes an instance has *not* taken, so it is for people who
already have an account here, not for anyone who can reach the port. The one exception
is a fresh instance that nobody has claimed yet: the first-run setup page shows the
build, because at that moment it is already offering the next caller an admin account
and has nothing left to protect.

This withholds the version *string*. It does not make the build unknowable to someone
determined, and two accepted exposures are worth stating plainly rather than leaving
for a reader to discover (issues #130 and #170):

- **Static assets carry a `Last-Modified` of the image build time**, so the date half
  is one anonymous request away. Accepted deliberately (#170): `FileResponse` stamps
  it from the file's mtime, and the caching policy above (#172) leans on revalidation
  rather than on that header — the shell is `no-cache` and hashed assets `immutable`
  whatever the mtime says. Freezing the mtime to a constant would be the naive fix, and
  it is worse than the leak: browsers fall back to heuristic caching and serve a stale
  app shell for years. If you revisit this, remove the header; never fake it.
- **The shipped SPA bundle names the frontend commit.** The Vite build is
  bit-reproducible, so `/assets/index-<hash>.js` in the page source is a lookup key
  into public history for anyone willing to rebuild it once. Inherent to serving a
  client bundle built from a public repo.

So the accurate claim is that the build is no longer *stated*, not that it is secret.
What the version rule still buys is real: naming it required no rebuild table, and
the bundle hash only moves when the frontend does — most changes here are backend-only,
which is where the API's own security fixes live.

## Accounts and roles

The first administrator is created either through the first-run wizard (a claim token
is printed to `docker compose logs` on first boot) or non-interactively:

```bash
INITIAL_ADMIN_EMAIL=you@corp.com INITIAL_ADMIN_PASSWORD=a-long-passphrase docker compose up -d
```

After that, **Settings → Accounts** manages everyone else. Four roles:

| Role | Sees | Can change |
| --- | --- | --- |
| **Viewer** | Devices and applications, including each build's vulnerability answer | Nothing |
| **Analyst** | The above, plus connection and destination config, runs, and audit history | Can trigger a device sweep and a patch-catalog sync; can mint API tokens for their own account |
| **Auditor** | The above, plus accounts and roles | Nothing in the product — read-only by design; can mint API tokens for their own account |
| **Admin** | Everything, including credential values | Everything |

Auditor is a strict subset of Admin with no write permission and no access to secret
values, which is what makes it safe to hand to someone outside the team for a review.

Accounts are never deleted, only disabled — past audit records stay attributable to a
real account. Disabling revokes that account's sessions and API tokens immediately
rather than waiting for them to expire. There is no email delivery, so new accounts get
an initial password set by an administrator, and an administrator can reset a forgotten
one from the same page.

**Passkeys.** Anyone can add a passkey under **Settings → My Account**, for their current
password, and sign in with it alone: from the email field's autofill menu, where the
password manager offers it beside the saved password, or with **Sign in with a passkey**.
User verification is asked for every time, so a passkey sign-in satisfies the two-step
policy. A passkey works only at the host it was added at, over HTTPS or at `localhost`:
an instance reached at an IP address, or over plain HTTP at any other name, offers none,
and My Account says why. The password keeps working on every account, and an
administrator removes another account's passkeys from **Accounts**, which signs out
every session it has. Resetting an account's password removes its passkeys too, so one
added by whoever held the password stops working; the owner adds theirs again
([auth-design.md](auth-design.md) §4.10,
[troubleshooting.md](troubleshooting.md) §52).
