# LoonInspect as a macOS app

Status: **built, 1.2.0**, 2026-11-18 (packaged as 1.0.0 on 2026-11-10) · Apple silicon, macOS 26
and 27 from 1.7.0 ([which Macs](#which-macs-it-runs-on)) · the files are under
[`macos/`](../macos/README.md) · when it will not open or start,
[`troubleshooting.md`](troubleshooting.md) §25 · its limits, [KNOWN_ISSUES.md](../KNOWN_ISSUES.md)
§10 · built and checked on one Mac (macOS 27.3, Xcode 27.2, Swift 6.4): the update from 1.1.0
under [Validation (1.2.0)](#validation-120), the one from 1.0.0 under
[Validation (1.1.0)](#validation-110), the packaging under [Validation (1.0.0)](#validation-100).

It began as the packaging spike of 2026-10-06 (`spike/macos-app`, pull request #750), whose
question was whether LoonInspect could ship as a macOS application instead of a container. The
answer was yes, as a packaging job rather than a port, and this is that job finished: the same
shell, re-read and re-derived on a branch cut from `main` as [BRANCHING.md](BRANCHING.md) §3.1
asks, with the release names, a Developer ID signature and the hardened runtime on every file,
an icon, a disk image, the notarization step, and the words for when it fails.

## What it is

One app, one Mac. `LoonInspect.app` runs the backend, the frontend and PostgreSQL 17 the
container runs, unchanged, as child processes of a small Swift shell, with Postgres beside the
backend on a Unix socket instead of in a sidecar container. SQLite was never on the table:
row-level security, advisory locks and `SKIP LOCKED` need Postgres. The frontend's one
difference: in the app's window the first-run setup page asks for no claim token, because the
shell hands it this session's ([The first administrator](#the-first-administrator)).

It is for an operator who wants to look at a Jamf Pro instance from a laptop without a Docker
host. It runs while it is open and the Mac is awake, and not otherwise; a fleet whose events must
reach a SIEM every night runs the container (KNOWN_ISSUES.md §10).

### Which Macs it runs on

From 1.7.0 the app supports Apple silicon Macs on **macOS 26 or 27**, and each release is tested
on those two ([#1113](https://github.com/LoonSecIO/LoonInspect/issues/1113)). Releases before 1.7.0
open on macOS 13 or later. This decision covers the Mac that runs the app. The container, and the
macOS versions LoonInspect inventories and reports on, are unchanged.

- **An older macOS.** From 1.7.0 the app does not open on macOS 25 or older. macOS says *You
  can't use this version of the application "LoonInspect" with this version of macOS* and starts
  nothing, so the data stays as the earlier release left it. That Mac keeps its earlier release,
  which opens the same data. In 1.6.0 and 1.6.1, **Check for Updates…** says the newest version
  *needs a newer macOS than this Mac has* ([Updates](#updates)). To go back to the earlier release,
  follow [`troubleshooting.md`](troubleshooting.md) §25, step 1.
- **A newer macOS.** The app does not refuse one, because `LSMinimumSystemVersion` sets only the
  oldest. macOS 28 and later are unsupported until a release names them. Scope a deployment to 26
  and 27 by name: a minimum version alone includes every later release.
  [`macos-jamf-deployment.md`](macos-jamf-deployment.md#which-macs) has a Jamf Pro group that names
  them.

### Using the app on this Mac

Open the release's disk image, drag **LoonInspect** to **Applications**, then launch it there.
Python, PostgreSQL and the web interface are bundled; the receiving Mac needs no Docker,
Homebrew, Xcode or separate database. The account created at setup belongs to this installation.

**Help › Using LoonInspect on This Mac** explains the local instance, network connections,
data location, updates and transfer. The startup screen names the phase in progress. A failure
offers **Show Logs** and **Quit**; after correcting the cause, quit and reopen the app. A server
that crashes while the app is open is started again by itself (*A crash*, below).

Closing the window leaves collection running. **Window › Show LoonInspect** brings it back;
**Quit LoonInspect** stops collection and delivery, and sleep pauses them. The interface is
reachable only from this Mac. Jamf cannot send webhooks to its loopback address; use a reachable
server deployment for incoming webhooks and continuous operation.

Local storage does not mean no outbound traffic. LoonInspect contacts Jamf and the destinations
you configure; community sharing and configured AI have their own controls, the Fleet catalog,
while its flag is on, reads Fleet's repository on GitHub once a day, the update check asks
LoonSec once a day whether a newer release exists, and **Check for Updates…**, when a person
chooses it, reads the app's update feed on GitHub ([Updates](#updates)). Setup preselects
the community-sharing choice. Review it there and under **Settings › Data Sharing** before
collecting production inventory. Connection secrets are encrypted in the database with a key
in login Keychain; the database itself is not encrypted by LoonInspect.

An AI card for this Mac — Apple's `fm serve` on 127.0.0.1:1976, Ollama on 127.0.0.1:11434 — names
a loopback port, and every user account on the Mac shares loopback: the port is whichever
account's program holds it. Before each AI request to a loopback address, the app checks that a
program of its own macOS user account is listening there, and sends nothing otherwise
([troubleshooting §48](troubleshooting.md#48-an-ai-request-in-looninspectapp-says-nothing-was-sent-to-127001)).
Start `fm serve` or the model server in the same user account as LoonInspect.

From 1.8.0 the Apple card needs macOS 27.2 or later, an Apple M2 or newer M-series chip, and a
measured context window of at least 8,192 tokens on the Mac that runs `fm serve`. Where one is
missing the card says which, sends nothing, and the other cards stay available. The app reads
the macOS version and the chip from this Mac, so there is nothing to set: save the card under
**Settings › AI** and choose **Check requirements**, which measures the window with made-up
requests that carry nothing from your fleet. After a macOS update that changes the minor
version, such as 27.2 to 27.3, choose it again; a patch update such as 27.3 to 27.3.1 keeps the
measurement. Only a card whose base URL names another machine needs more: the app cannot read
that Mac, so state its version and chip in `~/Library/Application Support/LoonInspect/.env`
(`APPLE_FM_HOST_ENDPOINT`, `APPLE_FM_HOST_VERSION`, `APPLE_FM_HOST_CHIP`), then quit and reopen
LoonInspect. The card says which command prints each.

Copying the DMG to another Mac installs the software, not the existing instance's accounts,
connections or inventory. Those stay in Application Support and Keychain. Moving an existing
instance requires the matching database and secrets described under [Backup](#backup).

| Path in the bundle | Holds |
| --- | --- |
| `Contents/MacOS/LoonInspect` | The shell: the window, the menu, the supervisor (`macos/shell/`). |
| `Contents/Frameworks/Sparkle.framework` | [Sparkle](https://github.com/sparkle-project/Sparkle) 2, the update framework [#1074](https://github.com/LoonSecIO/LoonInspect/issues/1074) builds on, at the release `macos/shell/Package.resolved` pins and without its two XPC services, which are for sandboxed apps. Signed as the rest of the bundle is, and started only in a build that carries the update key ([Updates](#updates)). |
| `Contents/Resources/backend` | Laid out as the image's `/app`: `app/` with the SPA in `app/static` and `build_info.json` stamped as the Dockerfile stamps it, `migrations/`, `alembic.ini`, `docs/baseline-rules.yml`. |
| `Contents/Resources/python` | CPython 3.12 from python-build-standalone and the runtime packages `uv.lock` names, installed as macOS arm64 wheels against the lockfile's hashes, bytecode compiled at build time. |
| `Contents/Resources/postgres` | PostgreSQL 17 from zonky's embedded-postgres-binaries (EnterpriseDB's build): `initdb`, `pg_ctl`, `postgres`, and no `psql` or `pg_dump`. |
| `Contents/Resources/launcher` | `loon_backend.py`: `app.serve` plus the watchdog. |
| `Contents/Resources/build-manifest.json` | The app version and build number, the commit and whether the tree was clean, the backend's `RELEASE`, the pinned runtimes, the Sparkle release and the commit it was pinned at, the identity it was signed as. |
| `Contents/Resources/LoonInspect.icns` | The icon, rendered at build time from `frontend/public/brand/loon-mark-reversed.svg` on a `lake` tile. |

## How it runs

```
LoonInspect                       Contents/MacOS, the Swift shell
├── postgres -D …/pgdata          Contents/Resources/postgres/bin, Unix socket only, no TCP
└── python3 loon_backend.py       Contents/Resources/python/bin, app.serve on 127.0.0.1:<port>
```

The app's own files are all in `~/Library/Application Support/LoonInspect`, mode 0700.

| Path | Holds |
| --- | --- |
| `pgdata/` | The database cluster. Marked excluded from Time Machine by the app itself ([Backup](#backup)). |
| `run/` | The socket (`.s.PGSQL.5432`), `port` (the chosen port, written for anyone who wants to reach the UI), and `shell.lock` (one instance at a time). |
| `logs/` | `shell.log`, `postgres.log`, `backend.log` (the container's JSON stdout, line for line) and `initdb.log`. Each is moved to `<name>.1` at a launch that finds it over 20 MB. |
| `data/` | The backend's `./data`: it runs with the support directory as its working directory, so the audit log lands here as it lands on the container's volume. |
| `preferred-port` | Last launch's port, which the next launch reuses if it is free, so the UI's origin and its per-origin browser storage survive a relaunch. |
| `update-attempt.json` | The update a person answered **Install Update** for, until the next launch reads it and says whether it is that version ([Updates](#updates)). |

The window adds the paths macOS and WebKit name after the bundle identifier for any app with a
web view: `~/Library/WebKit/io.loonsec.looninspect` (the page's site data),
`~/Library/Caches/io.loonsec.looninspect` (WebKit's HTTP cache, and Sparkle's downloads),
`~/Library/Preferences/io.loonsec.looninspect.plist` (the window's frame, Check for Updates Daily and Sparkle's own keys), and the per-user
temporary and cache entries under `/var/folders` that WebKit's own processes make.

**The socket path.** `sockaddr_un.sun_path` is 104 bytes on macOS, terminator included, and
`/Users/<name>/Library/Application Support/LoonInspect/run/.s.PGSQL.5432` leaves 38 bytes for the
account name. A longer home directory path gets the socket in `io.loonsec.looninspect.db`, a 0700
folder in the temporary folder macOS keeps for this account alone (`getconf DARWIN_USER_TEMP_DIR`
prints it, under `/var/folders`); the shell checks that it is a folder and this user's before using
it, and `shell.log` says when it did. The lock, the port file and the logs stay in the support
directory either way. `LoonInspect-Uninstall` lists and removes that folder. Through 1.9.0 the socket
went in `/tmp/io.loonsec.looninspect.<uid>`: nothing uses that folder now, and macOS clears it.

**The secrets** are three generic passwords in the login keychain under the service
`LoonInspect`: `ENCRYPTION_KEY` (a Fernet key), `postgres-looninspect_app` and
`postgres-looninspect`. All three are generated on the first launch, and none is written to a
file: `initdb` reads the superuser's password from its stdin, a pipe, and the role's password
reaches single-user Postgres the same way. A later launch that finds the database but not the key
refuses to start and says why, rather than mint a new key that would leave every stored credential
unreadable (KNOWN_ISSUES.md §5). The items are made through `/usr/bin/security`, so they trust
`security` and any process of this user can read them without a prompt; why that is still so in
1.1.0 is under [What it leaves out](#what-it-leaves-out).

**First launch.** `initdb -U looninspect --pwfile=/dev/stdin --auth=scram-sha-256
--encoding=UTF8 --locale=C --locale-provider=builtin --builtin-locale=C.UTF-8`: the container's
superuser, a password on the pipe, the socket asking for a password inside a 0700 directory
(the container trusts every socket connection), and code-point ordering with Unicode case mapping
without macOS's libc locale tables, which is what the container's `en_US.utf8` under musl gives
too. The cluster is built as `pgdata.initdb` and renamed only when complete. Then what the image's
first boot does: `CREATE DATABASE looninspect`, and the two statements of
`ops/postgres/initdb/10-app-role.sh` (`CREATE ROLE looninspect_app … NOSUPERUSER NOCREATEDB
NOCREATEROLE NOBYPASSRLS`, `ALTER SCHEMA public OWNER TO looninspect_app`), in single-user mode
because the build has no `psql`, with `exit_on_error=on` (single-user mode otherwise exits 0 after
an error) and `log_min_error_statement=panic` (a failing `CREATE ROLE` would otherwise be logged
with its password). A quit during any of this stops the running tool, and the shell removes
`pgdata.initdb`; a launch after a crash removes it before starting over.

**Every launch.** The shell rotates any log over 20 MB, takes the instance lock, marks `pgdata`
excluded from Time Machine, stops a Postgres an earlier session left running (a `postmaster.pid`
naming a live process whose command line is this data directory), starts
`postgres -D pgdata -c listen_addresses= -c unix_socket_directories=<socket dir> -c port=5432`
(5432 names the socket file only; this Mac's other Postgres on `*:5432` never collided with it),
waits for `postmaster.pid` to read `ready`, picks the port, starts the backend with the
environment below, polls `/api/health` behind a waiting page until it answers 200 with the
`instanceId` this start gave the backend while that backend still runs (or an error page that
names the log if it never does), and only then writes `run/mcp.json` and loads
`http://127.0.0.1:<port>/`. The shell opens the port itself, hands the socket to the backend and keeps
it until it quits, so no other program can take it, not even between two backends; and a 200 without
this start's identity, or a redirect, stops the start at once with a sentence that names the port
([`troubleshooting.md`](troubleshooting.md), *LoonInspect.app says another program answered on its
port*), so the window does not load from that program, and neither the setup claim token nor
`run/mcp.json` points at it. Web links (http and https) that leave the instance open in the default
browser when they are clicked. The app opens no other kind of address a page asks for, and none a page
goes to by itself; `shell.log` says so, once for each kind ([`troubleshooting.md`](troubleshooting.md)
§25 step 12). Downloads ask where to save the file and report
completion or failure; cancelling the save dialog cancels that download.

| Setting | Container | App | Why |
| --- | --- | --- | --- |
| `HOST`, `PORT` | `0.0.0.0:8001` | `127.0.0.1:<free port>` | Nothing off the Mac can reach it. |
| `TLS_MODE` | `off` by default | `off` | Loopback only. |
| `DATABASE_URL` | `…@db:5432/looninspect` | `postgresql+asyncpg://looninspect_app:<pw>@/looninspect?host=<socket dir>` | asyncpg takes a `host` that starts with `/` as a socket directory. The space in "Application Support" stays literal: a `%20` would break Alembic's ConfigParser. |
| `DATABASE_MODE` | `bundled` | `bundled` | The same promise: the role was made right at first boot. |
| `ENCRYPTION_KEY` | `.env` | login keychain | Never in a file. |
| `SECURE_COOKIES` | `true` | `false` | Plain HTTP on 127.0.0.1 only, so no cookie crosses a network; WebKit's handling of Secure cookies over `http://127.0.0.1` is not one to lean on. |
| `UPDATE_CHECK` | `true` | **Check for Updates Daily**: `true` until it is turned off; `false` while a configuration profile manages updates | The app's user has no `.env`; the menu item is the switch ([Updates](#updates)). |
| `INSTANCE_KIND` | `container` | `mac-app` | The update check's `kind`, which says the request comes from the app. |
| `UPDATE_AUTHORITY` | `app` | `mdm` while a configuration profile sets **UpdateAuthority** to `MDM`; otherwise not set, which is `app` | The organization installs the app's updates ([Updates managed by an organization](#updates-managed-by-an-organization)): the check asks nothing, whatever `UPDATE_CHECK` says, and its status says `managed`. Only the profile sets it: one in the app's own environment is not passed. |
| `LOONINSPECT_INSTANCE_ID` | unset | a fresh random value for every start of the backend, the first and each restart | `/api/health` echoes it; the shell and the MCP helper trust a port only when its answer carries the current one. In the environment and not an argument: on macOS 27.3 another account's `ps -E` shows a process's arguments and not its environment. |
| `LOONINSPECT_SHELL_TOKEN` | unset | 32 random bytes for every start of the backend, in hex, the first and each restart | The shell's proof when it asks which collection runs are in progress before an update is installed ([Updates](#updates)). Never echoed, logged or written to a file; the backend compares it in constant time. |
| Everything else | compose's defaults, which equal `config.py`'s | `config.py`'s defaults | pydantic-settings reads a `.env` from the working directory, which here is the support directory. |

### The first administrator

The backend mints and logs a claim token while no account exists, as in the container, and
`INITIAL_ADMIN_*` is not used. The shell reads this session's token from `backend.log` and hands
it to its own window and nothing else: a `WKUserScript`, run at document start in the main frame
only, defines a read-only `window.looninspectSetupClaimToken` when the page's origin is
`http://127.0.0.1:<port>`. The setup page sends that token and draws no claim field and no
`docker compose logs` help; the display name field takes the focus. No URL, file, pasteboard or
shell log line carries the token. In a browser opened with **Open in Browser** the page is the
container's, token field included, and the token is in `logs/backend.log`.

The claim exchange is a container-era control. It is held by the shell for now, by Kyle's ruling
of 2026-10-06, and is to be gutted before a public release: a loopback-only backend mode without
a claim, or the shell creating the first account itself. That is a backend change, and it is not
in 1.1.0 ([What it leaves out](#what-it-leaves-out)).

**Quit.** From the menu, with ⌘Q, through AppleScript, at logout, or on SIGTERM, SIGINT or
SIGHUP: the window's page is replaced with an empty one, then the backend stops (SIGTERM,
uvicorn's graceful shutdown, SIGKILL after 15 s), then `pg_ctl stop -m fast`, and only then does
the app exit. A quit while the backend restarts waits the same way for the one being replaced.
On SIGTERM the backend first ends any collection run in progress, a sweep waiting
on Jamf included, as *interrupted* ([`runs.md`](runs.md) §2): what the run had written is kept,
its log's last line reads *interrupted: LoonInspect quit while this run was waiting on Jamf; it
runs again on its schedule*, and Sync now after the next launch starts a run at once. A quit
asks nothing first, except one that installs an update while a collection run is in progress
([Updates](#updates), *An update asks first while a collection run is in progress*). Before
[#1089](https://github.com/LoonSecIO/LoonInspect/issues/1089) such a sweep held the backend
until the SIGKILL. The page goes first on a restart and after a failure too: it keeps running behind the
status view, its own timers ask the server for data with its sign-in, and once the shell lets go
of the port, last of all, any program on this Mac can bind it. If the shell itself is killed, the
backend's watchdog notices within a second and takes both steps from inside the backend,
signalling only the postmaster this shell started and only while `postmaster.pid` still names it.
A second copy of the app refuses to start, says that one is already running, and leaves the
running one alone.

**A crash.** Docker starts the container again when its server ends by itself, and the shell does
the same for the backend, once it had answered. The window reads *Restarting LoonInspect* and
empties its page, the backend starts again on the same port while PostgreSQL keeps running, and
the page the window had loads again, signed in as before; what was typed in it and not saved is
lost. With the window closed or minimized, or the display asleep, the page waits until somebody is
back, because loading it lengthens the session. The new backend has a new identity, checked as at launch, so a connected MCP client asks to
be reconnected. A collection run in progress keeps what it had written, and its row reads
`running` until the next run to start in the organization, five minutes later or more, closes it
as failed ([`runs.md`](runs.md) §2). Three restarts are allowed in any ten minutes. After one more crash, or
when the new backend ends or does not answer, the window reads *The local service stopped* and
why, as it does at once when PostgreSQL ends. `--headless` has no window and does not restart: it
stops PostgreSQL and exits 1. [`troubleshooting.md`](troubleshooting.md) §25 step 2 has the lines.

## Version, signature, release

**The version.** `CFBundleShortVersionString` in `macos/shell/Info.plist` is the app's release,
`1.2.0`, and the pull request that prepares a release moves it, as the one that prepares an image
release moves `RELEASE` in `backend/app/core/version.py`. They serve different purposes but the
release workflow requires them to agree (`1.2.0` in the app, `v1.2.0` in the backend): the app's
version names the bundle a Mac runs; the backend compares its release with the database's
`schema_release` (BRANCHING.md §1.1). `build-manifest.json` records both. The page's build
readout and the update check read `build_info.json` (`YYYY.MM.DD+<sha>`), written as the
Dockerfile writes it.

**The build number** is `CFBundleVersion`, formed by `macos/scripts/build-number.sh` and stamped
by `build-app.sh`:

```
<major × 10000 + minor × 100 + patch>.<run number>.<attempt>      1.6.0, run 72, first attempt: 10600.72.1
```

Sparkle orders releases by this number, not by the version a person reads, and its installer
refuses to put a lower one over a higher one
([#1074](https://github.com/LoonSecIO/LoonInspect/issues/1074)). So it has to increase with
every published build, and the form makes it: a later version has a higher first integer, a
later run of the `macOS release` workflow a higher second, and a run that is run again a higher
third. The version decides first, so a patch to an older line built after a newer one
(`10502.900.1` after `10600.72.1`) stays below it. The workflow passes `BUILD_NUMBER` as
`<run number>.<attempt>`, and the script accepts nothing else there. A build made off the
workflow has `0` where the run number goes, then the UTC minute (`10600.0.202612051831`): run
numbers start at 1, so it sorts below every workflow build of its version, and no published
build can be stranded behind one made by hand. Three things to know:

- The minor and the patch have two digits each. A version past 99 in either is refused with a
  sentence rather than stamped with a number that sorts wrongly.
- The run number is the workflow's own count. A workflow file under another name counts from 1
  again, so rename or replace `macos-release.yml` only between versions, where the first integer
  carries the order.
- Through 1.5.1 the number was `<run number>.<attempt>` alone (`71.1`), or off the workflow the
  UTC minute (`20261127.1255`). No build that old has an updater to compare numbers with, and
  every number of the new form sorts above the first of those.

About LoonInspect, the Help guide, **Settings › Support** (*App build*), `build_info.json`
(`app_build`) and `build-manifest.json` (`build`) all carry this one number, which nothing else
forms. `macos/tests/test_build_number.py` holds the order across a patch, a minor, a major, the
candidates of one version and a run that is run again.

The app's 1.0.0 and the container's v1.0.0 share a name and not a commit. The container's is the
tag of 2026-09-20. The app was first packaged from `main` on 2026-11-10, 110 commits later, with
`RELEASE` still reading `v1.0.0`, so the 1.0.0 app carries everything `main` had by then,
including the schema's release record ([Updates](#updates) is where that matters). From 1.1.0 on
the app and the container are built from one tagged commit.

**The signature.** Every Mach-O file in the bundle, the shell, `python3.12`, every extension
module and dylib the wheels carry, every Postgres binary and library, and Sparkle's three
executables, is signed with the one "Developer ID Application" identity in the keychain, the
hardened runtime (`--options runtime`) and a secure timestamp, inside out; the bundle is sealed
last, and the build fails if any file does not verify with the runtime flag. Sparkle's code
arrives signed ad-hoc by the Sparkle project and is signed again as this build, in the order
Sparkle's documentation gives: `Sparkle.framework/Versions/B/Autoupdate` (the installer),
`Versions/B/Updater.app` (its progress window), then the framework, whose library is
`Versions/B/Sparkle`. No entitlement is needed, and none is carried over from Sparkle's own
signatures: each process loads only libraries signed by the same team. The `.pyc` files are
compiled at build time with `unchecked-hash`, so nothing writes into the sealed bundle at run
time.

Without a Developer ID in the keychain the build signs ad-hoc with the same flags, so a
development build fails where a release build would. **An ad-hoc build checks the build and its
signatures; it is not an app to run.** Under the hardened runtime a process loads only libraries
signed by its own team, and an ad-hoc signature has no team, so macOS refuses the shell its
`Sparkle.framework` and the app quits as it opens (`troubleshooting.md` §25 step 1 has the
sentence). That holds on the Mac that built it too: measured there on 2026-12-05 under macOS
27.3, where the same refusal met the bundled Python's extension modules and Postgres's own
libraries, which this build signs as 1.5.1's did. Running a build takes a Developer ID identity;
the pull request's hosted build is ad-hoc because it only has to prove the build and its
signatures. A CI job signs a copy again without the hardened runtime and opens it, twice, on
macOS 26 (`macos/tests/open-built-app.sh`).

**Sparkle.** The shell's one package dependency is Sparkle 2, from
`https://github.com/sparkle-project/Sparkle`, at the exact release `macos/shell/Package.swift`
names (2.10.1), with `macos/shell/Package.resolved` committed beside it. Sparkle's package is a
binary target: the tag's own manifest names a zip on the project's release and that zip's
checksum, SwiftPM refuses a file that does not match, and `Package.resolved` pins the tag's
commit. `build-app.sh` builds with `--only-use-versions-from-resolved-file`, so a missing or
out-of-date `Package.resolved` stops the build instead of being resolved again. It then copies
the framework into `Contents/Frameworks` with `ditto`, which keeps the symlinks a framework is
made of, removes the two XPC services, and stops with a sentence if the shell has no run path to
`Contents/Frameworks`, if one of Sparkle's three executables is not where it signs them, or if
the framework's version is not the pinned one. To move the pin, change the version in
`Package.swift`, run `swift package --package-path macos/shell resolve`, and commit both files.
The shell starts it only in a build that carries the update key, from
`macos/shell/Sources/LoonInspect/SparkleUpdater.swift`, the one file that imports it
([Updates](#updates)).

**Notarization** is the release step. It runs in the `macOS release` GitHub Action or locally
on a Mac with the signing identity. This command prompts for an app-specific password:

```sh
xcrun notarytool store-credentials LoonInspect --apple-id <Apple ID> --team-id 6CWZ5GA79H
NOTARY_PROFILE=LoonInspect macos/scripts/notarize.sh
```

`notarize.sh` refuses an ad-hoc build and a bundle built from a modified tree, submits the app as
a zip, staples the ticket to it, rebuilds and signs the disk image from the stapled app, submits
and staples that, and ends with `spctl` reading `accepted` for both. Until it has run, Gatekeeper
answers `rejected (Unnotarized Developer ID)` for the app on any Mac that did not build it, and
`troubleshooting.md` §25 step 1 reads that back to the operator.

**A release.** Build from the release commit, notarize, and put
`macos/build/LoonInspect-<version>-arm64.dmg` on the GitHub release while it is still a draft:
this repository's releases are immutable, so a published one takes no more files. The disk
image holds the app and an Applications link; a user drags one onto the other and opens it.
The GitHub Action does this when it is run from main with the release's tag: it builds,
notarizes and makes the draft release holding the files, and publishing that draft is the
release. A run without a tag saves workflow artifacts. CI requires the app version and backend
`RELEASE` to agree and validates main ancestry before importing signing credentials, and at
publication it checks that the release carries the files. Environment setup and the full flow
are in
[`macos/README.md`](../macos/README.md#github-actions).

### Window navigation and appearance

The native title bar follows the workspace's **Appearance** choice, including when it differs
from macOS. The normal close, minimize and full-screen buttons remain available. The compact
**Back** and **Forward** buttons use this window's page history, including applied searches and
filters. The same actions are in **View**, with **⌘[** and **⌘]** shortcuts. WebKit's native
back/forward gestures are enabled while the workspace is available; macOS trackpad or mouse
settings control which gesture is available.

A dimmed direction means there is no available local history entry, or the page is loading,
starting or recovering. Navigation does not invent a parent page. **Reload Window** reloads the
current workspace route and query, including a route reached through in-page navigation.
Back and Forward keep same-document state, including unsaved Patch Plans notes. They do not
save a plan. An explicit page confirmation, such as **Discard draft**, opens a native sheet;
**Cancel** is the default action. This is separate from browser unload prompts: save important
work before quitting or reloading the app.

### Finding text and searching records

**Edit → Find → Find in Page…** (⌘F) opens a native find bar. Type literal text; **Return** or
**⌘G** moves to the next match, **Shift-Return** or **⇧⌘G** moves back, and the search wraps at
both ends. **Match case** makes matching case-sensitive. **⌘E** uses selected page text.
**Escape** or **Done** closes the bar and returns focus to the page. Queries stay in memory
for this app session; page finding sends nothing to the backend or an AI provider.

Find searches the **loaded page text**, including content below the visible area. It does not
fetch another result page, expand a collapsed section, or search hidden/password fields.
**No matches on this page** does not mean there are no matching inventory records. Use
**Go to page search**, when offered, to focus the page's existing search controls. The handoff
preserves their text and filters and does not submit them.

**Go to AI search** appears only where the page already offers an available AI search:
the Changes Prompt bar or the Vulnerabilities AI lever, with its existing flag, consent,
and saved-provider gates satisfied. It focuses that prompt or explicitly selects the page's
AI mode. It does not copy the Find query, send page content, or submit a question. Review and
submit the question using the page's own controls. AI availability never changes what ⌘F does.

A route change rechecks the retained Find query. If loaded content changes after a result,
the bar says **Page content changed**; press Return to find in the updated content. Find is
unavailable while the native startup/recovery screen is showing.

### Updates

**The check.** About once a day the app asks LoonSec's update service, as the container does
(`troubleshooting.md` §10), whether a newer release exists: one `POST` to
`https://api.next.loonsec.io/v1/update` of five keys, the contract word (`v1`), the release, the
kind (`mac-app`, from the `INSTANCE_KIND` the shell sets), how far setup has got (`unclaimed`,
`claimed`, `connected` or `collecting`) and the day number LoonSec gave its last answered check,
once there is one. No instance identifier, no inventory. The banner and **Settings › Support › Updates** say when a
newer release exists, and from the app (`kind` `mac-app`) they print its own steps, the three
below, with a link to the release's page, where the disk image is: never a compose command (in
the app's own window, where its updater started, they offer **Check for Updates…** too: *From the
page*, below). The
block's sentences are the app's where the container's would be false: *Checking is off* names
the menu item below, the backup is the copy of `pgdata` in [Backup](#backup), and the step back is
the one below. It asks only while the app is open and the Mac awake, so on the days the app is used;
nothing wakes it to check, and a check owed meanwhile is asked once the app runs again.

**The switch** is **LoonInspect › Check for Updates Daily**, on until it is turned off, which
sets `UPDATE_CHECK`. The choice is kept in the app's preferences (`CheckForUpdatesDaily` in
`io.loonsec.looninspect`), outside the bundle, so an update keeps it. Off, the backend asks
nothing. A change while the app runs restarts the backend at once on the same port: the window
reads *Restarting LoonInspect*, empties its page before the backend stops, then reloads that page,
and a collection run in progress ends as *interrupted*, as at Quit, its log naming the quit the
backend cannot tell from this restart. The restarted backend has a new instance identity, checked as at launch, so a connected
MCP client answers *LoonInspect restarted. Reconnect this MCP client* until it is reconnected.
`defaults write io.loonsec.looninspect CheckForUpdatesDaily -bool false` is the same
switch, applied the same way by a running window and at start by `--headless`. An
`UPDATE_CHECK_URL` in the app's own environment is passed as it is and names only where the
check asks: the menu item still decides whether it asks. An `UPDATE_CHECK` there is passed too
and wins; the item is then dimmed and shows the stored choice, the one a launch without it uses.
With `UPDATE_CHECK=false`, or a URL naming a stand-in of your own, a test starts the app counted
nowhere ([`macos/README.md`](../macos/README.md#build-and-run)). `shell.log` says at every start
what the backend was told and from where (*update check: the backend is told …*). A configuration
profile that manages updates wins over both: the item is then dimmed and unchecked, and the backend
is told `UPDATE_CHECK=false` ([Updates managed by an organization](#updates-managed-by-an-organization)).

Neither the switch nor `UPDATE_CHECK` touches **Check for Updates…**, below: off means the app
asks nothing on its own, and a click is a person asking (ruled on
[#1074](https://github.com/LoonSecIO/LoonInspect/issues/1074), 2026-12-05).

**Check for Updates…** A build that carries LoonSec's update key has **LoonInspect › Check for
Updates…**, under **About LoonInspect**. Choosing it reads the app's update feed with
[Sparkle](https://github.com/sparkle-project/Sparkle) 2:
`https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml`, which GitHub
answers with the feed of the latest release that is not a prerelease, handed over from
`release-assets.githubusercontent.com`. The feed, and the archive when a person takes the update,
are requests to those two hosts, each carrying `User-Agent: LoonInspect/<version> Sparkle/<version>`,
`Accept`, `Accept-Encoding` and `Accept-Language` from this Mac's address, and no identifier of
LoonInspect's. Only a person's click sends them. GitHub adds its own: `github.com` answers with
cookies (`_gh_sess`, and `_octo` and `logged_in`, which last a year) that the app keeps
(`~/Library/HTTPStorages/io.loonsec.looninspect.binarycookies`, which the uninstaller removes) and
sends back with each later request to `github.com`, the next check's included, and the
`release-assets.githubusercontent.com` address it hands over carries GitHub's signed query
string. Sparkle's own schedule is off in the bundle's `Info.plist`, reset in the preferences at
every start and refused by the shell, so an idle app sends GitHub nothing and the check above
stays the app's one automatic request about updates. The item works with Check for Updates
Daily off and with `UPDATE_CHECK=false`, while the server starts and after it has failed: the
updater starts before the services, so a release whose server will not start can still be
replaced. Every step is an `in-app update:` line in `shell.log`, and each launch's first one
says *ready* and the feed's address, or *off* and why.

**What decides what is installed.** The feed's address and the public half of LoonSec's EdDSA
update key are stamped into the bundle's `Info.plist` from `macos/update-feed.conf`
(`macos/scripts/stamp-update-feed.sh`) and sealed by its signature, together with
`SURequireSignedFeed` (the feed itself must be signed), `SUVerifyUpdateBeforeExtraction` (the
archive is verified before it is unpacked) and `SUSignedFeedFailureExpirationInterval` 0 (a feed
that fails its signature is never taken in a reduced form, however long it has failed). The feed
is the shell's own answer to Sparkle, never a `SUFeedURL` in the app's preferences, which the
shell removes unread. So, in a copy that updates itself, whoever serves the feed can refuse to
answer, and cannot offer anything the key did not sign. A copy that only an administrator can
replace, like one whose updates a profile manages, reads no feed and installs nothing itself:
what is installed there is what its administrator installs
([A copy only an administrator can replace](#a-copy-only-an-administrator-can-replace)).
While the committed key is empty, as it was before 1.6.0, a build
carries neither line, has no menu item, and says so: *in-app update: off. This build carries no
update feed address (SUFeedURL) and no update signing key (SUPublicEDKey)…*. A release candidate
is read only when `UPDATE_FEED_URL` in the app's own environment names its feed, as
`UPDATE_CHECK_URL` names where the check asks, and only then are items in the channel `candidate`
accepted; the key decides either way. Another feed and key go into a build only when it is signed
ad-hoc (`UPDATE_FEED_CONFIG`, for a walk with a throwaway key); `build-app.sh` refuses them for any
other identity, and every build says which values it stamped.

**A Mac on a macOS the newest release does not open on** ([#1113](https://github.com/LoonSecIO/LoonInspect/issues/1113)).
The feed's item names the oldest macOS its update opens on, `sparkle:minimumSystemVersion`.
Sparkle's `generate_appcast` copies it from the bundle's `LSMinimumSystemVersion`. The release
check (`macos/scripts/update_feed.py`) refuses a feed whose item names none, or a different one
from the committed `Info.plist`. Sparkle passes over an item whose minimum is above the Mac's
macOS. So from 1.7.0, an app on macOS 25 or older is offered nothing, and **Check for Updates…**
answers with LoonInspect's own sheet: *The newest version LoonInspect's signed update feed
offers, 1.7.0 (…), needs a newer macOS than this Mac has, so there is nothing to install here.
1.6.1 (…) stays installed.* 1.6.0 and 1.6.1 carry that sentence. The daily check sends no macOS
version, so on such a Mac the banner and **Settings › Support › Updates** still name the newer
release, and their **Check for Updates…** leads to the same sheet. A disk image installed by hand
then does not open ([Which Macs it runs on](#which-macs-it-runs-on)).

**Taking an update, in the app.** Sparkle's standard windows carry the path that works: the
update found (**Install Update**, **Skip This Version**), the download and its check, then
**Ready to Install** with **Install and Relaunch**. From **Ready to Install** on, the update goes in
when LoonInspect quits: at once with **Install and Relaunch**, or at the next quit, and
LoonInspect's window says so. The stop is the quit's: Sparkle's installer sends an ordinary quit
and waits, the window empties its page, the backend stops, then PostgreSQL, and only then is the
bundle replaced. When **Install Update** is answered, the attempt is written beside the data
(`update-attempt.json`), and a failure or **Cancel** while it downloads removes it again, with
nothing installed; the next launch reads it once and says in `shell.log` *in-app update:
this is <version>, the version the update of <time> asked for*, or *…set out to replace <from>
with <to>, and this is <now>*, and hands the same to the window's page: a read-only, frozen
`window.looninspectLastUpdate`, `{at, from, fromBuild, asked, askedBuild, now, nowBuild, installed}`
(the time, the three versions and their build numbers, and whether this is the build asked for),
defined at document start on the app's own origin, in that launch's session only, which
**Settings › Support › Updates** shows (*From the page*, below). An `UPDATE_CHECK` or `UPDATE_CHECK_URL` the app was started with is carried across
that one relaunch, which Launch Services makes without the `open --env` it was started with. A
failure, or nothing to install, is a sheet on LoonInspect's window and never Sparkle's app-modal
alert, which would hold a quit until it was answered; each says what failed and what to check
([`troubleshooting.md`](troubleshooting.md) §51).

**From the page, in the app's own window** ([#1088](https://github.com/LoonSecIO/LoonInspect/issues/1088)).
At each start of the backend the shell tells the window's page what it can do, as it hands the
setup claim token: a read-only `window.looninspectCanUpdate`, defined at document start, in the
main frame, on the app's own origin only. `true` where the updater started; `false` where it did
not, as in every build while the committed key is empty; and `shell.log` says which (*in-app
update: the window's page is told it can install updates…*, or *…it cannot…, because this build's
updater is off…*). A browser opened with **Open in Browser** gets no value, and an older app never
shows this page: its window shows the page its own bundle carries. Where it is `true` and the
backend's update status says a newer release exists, a circular-arrow button sits beside the
version at the foot of the navigation, in the collapsed sidebar and a narrow window's drawer too,
named and titled *LoonInspect `<tag>` is available: Check for Updates…*. The update notice's
steps become **Check for Updates…**, and **Settings › Support › Updates** has the same button. All
three post one message to the shell, `window.webkit.messageHandlers.looninspectUpdate`, in the
page's own world, carrying nothing: no version, no address. The shell reads who sent it as WebKit
reports the frame, this window's main frame on the app's own origin, never what it carries, and
then calls what **LoonInspect › Check for Updates…** calls: the same windows, the same sheets and
the same question about a run in progress follow, and what installs is what the signed feed
offers. A message from a frame inside the page, or from a page on another origin, is refused with
an *in-app update: refused a request to check for updates from …* line. Where the value is `false`
or absent, the page keeps the three steps of *By hand*, below, with a sentence saying why: *This
version cannot install updates itself…*, or *Updates are installed from LoonInspect's own window.
Open the app, or follow the steps below.*

The block also shows the app's version and build, the release the service names with a link to its
page, and what the last update did, from `window.looninspectLastUpdate`: *The update of `<time>`
installed `<version>` in place of `<version>`*, or *…set out to replace … with …, and this is …: it
was not installed*, or, in any launch that did not follow one, *This launch did not follow an
update*. The shell is the only one that reads the feed, so the page learns what it offered from
the shell: when a person's check, from the menu or the page, finds nothing in the feed newer than
this build, the shell dispatches an event on the page, and another when a check begins. With the
service naming a newer release, the block then says *LoonSec's update service names `<tag>`, and
the signed feed does not offer it for the Mac app yet, so there is nothing to install from here.
The feed decides what this app installs.* The page polls nothing, sends no address, and can make
the shell fetch nothing; it knows this until the next check begins or the page is loaded again.

**An update asks first while a collection run is in progress.** The moment is the quit that
installs it, since Sparkle replaces the bundle only once the app has exited, and the exit waits on
the app's answer to the quit: **Install and Relaunch** sends the app a quit event, and otherwise the
update goes in at the next quit. The quit asks from **Ready to Install** on, the first moment the app
is told that a quit installs the update. Before it a quit asks nothing: while Sparkle still unpacks
and checks the download, it installs nothing, since Sparkle's installer exits when the app goes
away that early, and the next launch says so (*…set out to replace…*). In the moments after those
checks and before Ready to Install, while Sparkle prepares the new copy (which can include macOS's
Gatekeeper scan of it), a quit installs it unasked, with no `in-app update:` line at the quit.
Asking at **Install Update** would be too early (a run can start before the quit), and Sparkle's
postpone hook is not called for the next quit. So the quit asks the backend which collection runs
it is performing. None: nothing is shown and the update goes in.
One: a sheet on the window says *A collection run is in progress on `<connection>`. Updating now
stops it. What it has already written is kept, and it runs again on its schedule.* More than one:
*N collection runs are in progress on A and B…*, the plural of the same sentence, with up to three
names and then how many more. A run whose connection's name cannot be read is described without one.
Every run has a connection, a catalog refresh included. The sheet offers **Update Now** and **After
This Run**, and its last sentence says what After This Run then does: *installs `<version>` and
reopens* after Install and Relaunch, *quits, and `<version>` is installed as it quits* after a
person's Quit.

- **Update Now** quits at once. The run ends *interrupted* as at any quit ([`runs.md`](runs.md) §2),
  and it runs again at its schedule's next occurrence, or with **Sync now** after the update.
- **After This Run** keeps the app as it was and asks again every 15 seconds, for as long as runs
  are in progress, with no limit of its own: a limit would install over the run the person chose to
  keep. A run that starts while it waits is waited for too, and named in `shell.log`. When none is
  in progress the app does what the sheet said. A quit while it waits goes ahead at once: the update
  goes in at it, and the run ends interrupted. An ask the backend misses is said in `shell.log` and
  the wait goes on; three in a row end it as a quit the backend does not answer: the update goes in.
- **A quit while the sheet is up** still quits, and installs. The sheet is LoonInspect's, never an
  app-modal alert.
- **Not asked**: a quit by SIGTERM, SIGINT or SIGHUP, or for a logout, a restart or a shutdown,
  which cannot wait for an answer; and a quit while the backend is not running, restarting, or does
  not answer within 2 seconds (the updater starts before the backend, so a release whose server will
  not start can still be replaced). Each goes ahead, and `shell.log` says it did not ask, and why.

Every step is an `in-app update:` line in `shell.log`: the sheet word for word, with the
connection's name; the answer chosen; and when a wait began, when it ended and how.

**What the shell may be told without a session.** The shell has no user session, and a connection's
name is the organization's data, where a count would not be. Decided in the pull request for
[#1089](https://github.com/LoonSecIO/LoonInspect/issues/1089): **nothing, without a proof only the
shell can present.** At each start of the backend the shell makes a secret (32 bytes from the
system's random source) and hands it over in the environment, as it hands `ENCRYPTION_KEY`. It sends
it back in one header, and the backend compares it in constant time. The header goes to 127.0.0.1
alone: not through this Mac's proxy, whatever its settings or PAC file say, not after a redirect, and
not before the backend of this start has answered `/api/health` with its identity. With it,
`GET /api/shell/runs-in-progress` answers each collection run's id, connection name, kind and start.
Without it, the answer is 403 and a fixed sentence, not even a count. On a container the route
answers 404. A count needing no proof was weighed: the sheet could then not say the ruled sentence,
which names the connection, and even a count would tell any program on the Mac when runs happen, for
no caller that needs it. What each caller can learn:

- A program of another account on this Mac reaches the port but not the backend's environment, as
  `LOONINSPECT_INSTANCE_ID`'s row above records: 403, nothing. One that takes the port before the
  backend does is not sent the secret.
- A page in a browser, of any origin and from a name rebound to 127.0.0.1 too, has no token to
  send: 403, nothing. Across origins it cannot even read that, unless `CORS_ORIGINS` names it.
- A signed-in page is refused too, since the route is the shell's: it reads runs from `/api/runs`
  with its own permissions.
- A program of this account can read the backend's environment, and with it `ENCRYPTION_KEY` and the
  database itself; the token tells it nothing it could not read already.

With the same proof the shell may also hold new collection runs
([#1116](https://github.com/LoonSecIO/LoonInspect/issues/1116)). For 30 seconds after
`POST /api/shell/hold-new-runs`, no run starts on a schedule or by hand and no standing order runs;
only a webhook's still does. The answer names what still runs, once nothing more can start. It is for
the shell to renew every few seconds while an organization's update waits for LoonInspect to quit;
`DELETE` ends it. What falls due meanwhile stays due. A hold nobody renews ends by itself, so an
installer that never comes back cannot stop the schedule. Without the token: 403, and nothing is
held. No released build asks for it yet.

The setup claim token's way in was not reused: the backend writes it to its log for the shell to
read, and this secret is never logged. Its check was reused: `hmac.compare_digest`, as the claim's.
`LOONINSPECT_INSTANCE_ID` was not reused either: `/api/health` tells it to anyone.

**By hand**, with the newer disk image from the release page: for a version with no **Check for
Updates…** (1.5.x and earlier, and any build made while the key is empty), for the first install,
and for a Mac whose update failed. The banner's link is that page for the release it names, on
`github.com/LoonSecIO/LoonInspect/releases`, built by the app from the release's tag; the update
answer never chooses it.

1. **Quit LoonInspect**, from the menu or with ⌘Q. Closing the window is not quitting: the
   backend and Postgres keep running, and the app must not be replaced under them.
2. **Open the newer disk image and drag LoonInspect onto Applications**, replacing the old app.
3. **Open it.** The launch runs the newer release's migrations, as the container's first start
   does, before the window loads.

What an update keeps: everything outside the bundle. The data directory, the three keychain
items, `preferred-port` and the preferences are the ones the older app made, so accounts, connections with their
credentials, settings, inventory, the port and Check for Updates Daily all carry over, and a browser session opened with
**Open in Browser** stays signed in because the origin did not move. What it replaces: the
bundle, and so the backend, the frontend, the runtimes and the shell. Sparkle adds its own keys to
the same preferences (`SUEnableAutomaticChecks`, kept off, `SUHasLaunchedBefore`,
`SUSendProfileInfo`, `SULastCheckTime`, and `SUSkippedVersion` once a version is skipped) and
keeps downloads under `~/Library/Caches/io.loonsec.looninspect/org.sparkle-project.Sparkle`; the
uninstall helper removes both, and `update-attempt.json`, with the rest.

**Stepping back** is always by hand, since Sparkle refuses every downgrade: the same three steps
with the older disk image. It obeys the image's
rule (`operations.md` §5): a build that finds a schema revision it does not carry reads the
database's release record, starts without migrating when its own `RELEASE` is at or above the
record, and refuses with a sentence naming both when it is below. 1.2.0's first migration records that
v1.1.0 reads its schema, so 1.1.0 starts on a database 1.2.0 migrated and `backend.log` says *…which recorded
that v1.1.0 or later can read it; this image is v1.1.0 (build …), so it starts without
migrating*. The tables and columns 1.2.0 added stay, unread, and going forward again migrates nothing. 1.0.0
is below the record and refuses (*…so it will not start on it*); `troubleshooting.md` §25 step 5
is the refusal's step-through. An older app has no menu item and starts its backend with the
check off whatever the item said; the choice stays in the preferences, unread, for 1.2.0.

A Postgres major (17 to 18) would need `pg_upgrade` or a dump and restore, the same question the
container's database volume has. The backup before any of this is [Backup](#backup): a copy of
`pgdata` taken while the app is quit.

### Updates managed by an organization

An organization that installs LoonInspect's updates itself, with Jamf Pro or another MDM, says so
with a configuration profile ([#1115](https://github.com/LoonSecIO/LoonInspect/issues/1115)): the
preference **UpdateAuthority** set to `MDM` in the domain `io.loonsec.looninspect`. LoonInspect
reads it from 1.7.0; an earlier version on the same Mac ignores it and updates itself as before.
While a profile sets it:

- **The updater is never started.** The feed is not read, nothing is downloaded or installed, and
  Sparkle's windows do not open. **LoonInspect › Check for Updates…** stays in the menu, and
  answers with a sheet, *Your organization manages updates*, that names the version installed and
  the next step: ask the IT team, or look for LoonInspect in the organization's Self Service app.
  It links no release page and no disk image: a copy installed by hand is what the profile is there
  to prevent.
- **The daily check asks nothing.** The backend is told `UPDATE_AUTHORITY=mdm` and
  `UPDATE_CHECK=false`, over Check for Updates Daily and over the app's own environment, so nothing
  is sent to LoonSec's update service and nothing is counted. **Check for Updates Daily** is dimmed
  and unchecked. The person's own choice stays in the preferences, unread, for when the profile
  goes: the profile never writes it.
- **The page says who updates the app.** The window's page is told `looninspectCanUpdate` `false`,
  the update status reads `managed`, and **Settings › Support › Updates** says *Your organization
  installs LoonInspect's updates on this Mac*, beside the version installed, with the next step and
  none of the steps by hand. No banner, arrow or notice offers an update, in the window or in a
  browser.

Only a profile's value counts. macOS marks a value a profile sets as forced, and the shell reads
the domain in one place (`ManagedSettings.swift`, whose list of managed keys a later one joins);
a value written with `defaults write` is ignored, and `shell.log` says so. A value other than
`App` or `MDM`, ignoring case and spaces at either end, is read as `MDM`, and `shell.log` names it to
correct. `App`, or no profile, leaves updates to the app.

**When a change takes effect.** The profile is read at launch, before the updater would start and
before the backend is started. While the app runs it is read again whenever the app is about to act
on an update: when a person chooses **Check for Updates…**, from the menu or from the page, and at
every quit. It is read again too when macOS tells the running app that its preferences changed.
Whether macOS tells a running app of a profile installed or removed with Jamf was not checked. So a
person's check, a download and an install always follow a fresh reading. The daily check follows
the backend's start: until the running app reads a profile that arrived, its backend keeps the
check it was started with. Quitting LoonInspect and opening it again applies a profile everywhere.
Once the app reads a change:

- **A profile arrives while the app runs.** `shell.log` says so, the backend restarts told it (the
  window reads *Restarting LoonInspect*), and the menu and the page follow.
- **An update waiting at Ready to Install.** One Sparkle had downloaded, whose **Install and
  Relaunch** nobody had pressed, is cancelled before any quit installs it, at the latest at that
  quit. Sparkle's Skip does this, and it does not skip the version later. `shell.log` says
  *…was cancelled before it was installed*, and nothing is installed.
- **An installation under way.** One whose **Install and Relaunch** was already pressed goes ahead
  as the app quits: an installer stopped midway could leave the app half replaced. `shell.log` says
  *…is installed at the quit all the same*, and the profile applies from the launch after it.
- **The profile is removed.** Check for Updates Daily applies again, as stored, and the backend
  restarts told it. **Check for Updates…** reads the feed again at once if the profile
  arrived after this launch. If it was there at launch, the updater was never started, and the
  item says *Updates are no longer managed* until LoonInspect is quit and opened again.

**With Jamf Pro.** [`macos/profiles/LoonInspect-UpdateAuthority-MDM.mobileconfig`](../macos/profiles/LoonInspect-UpdateAuthority-MDM.mobileconfig)
is a sample profile: one payload of type `io.loonsec.looninspect` with `UpdateAuthority` `MDM`.
`macos/tests/test_shell_reliability.py` checks its shape, and that the shell's reader reads it as
managing updates. Upload it in **Computers › Configuration Profiles**, or make one there with
**Application & Custom Settings › Upload**, the preference domain `io.loonsec.looninspect` and this
property list:

```xml
<dict>
  <key>UpdateAuthority</key>
  <string>MDM</string>
</dict>
```

Before uploading the sample, put your organization's name in `PayloadOrganization` and give both
`PayloadUUID`s new values (`uuidgen`). Scope it to the computers on which IT installs LoonInspect.
[`macos-jamf-deployment.md`](macos-jamf-deployment.md) puts the profile beside the package, the
policy and inventory, and says which of those steps have been run.

**Checking a Mac.**

1. `sudo profiles show -type configuration` lists the profile, *LoonInspect: updates managed by your
   organization* for the sample.
2. `defaults read "/Library/Managed Preferences/io.loonsec.looninspect"` prints
   `UpdateAuthority = MDM;` for a profile scoped to the computer. A user-scoped one is under
   `/Library/Managed Preferences/<user>/`.
3. Open LoonInspect. `logs/shell.log` (**LoonInspect › Show Logs in Finder**) says *managed
   settings: a configuration profile sets UpdateAuthority (io.loonsec.looninspect) to MDM*, then
   *in-app update: off. A configuration profile sets UpdateAuthority to MDM…*, and *update check:
   the backend is told INSTANCE_KIND=mac-app and UPDATE_CHECK=false, from a configuration profile's
   UpdateAuthority, over Check for Updates Daily and the app's environment, with
   UPDATE_AUTHORITY=mdm*. `logs/backend.log` has no *update check on* line.
4. **LoonInspect › Check for Updates…** shows *Your organization manages updates*, Check for Updates
   Daily is dimmed and unchecked, and **Settings › Support › Updates** says *Your organization
   installs LoonInspect's updates on this Mac*.

When one of these reads otherwise, [`troubleshooting.md`](troubleshooting.md) §51 step 9.

### A copy only an administrator can replace

From 1.7.0, LoonInspect updates itself only where the account running it could replace the app,
since an in-app update replaces it. A copy that only an administrator can replace is updated by
that administrator, with the release's disk image or through the organization's device management,
whether or not a profile sets **UpdateAuthority**. That is a copy that:

- belongs to another account, such as `root` for an app that device management installed, or the
  account that copied it to `/Applications`;
- the account running LoonInspect cannot change, or that sits in a folder it cannot change;
- the package for managed Macs installed: its receipt, `io.loonsec.looninspect.managed`, is in
  `/var/db/receipts`.

For such a copy the updater is never started, as under a profile:

- **Check for Updates…** stays in the menu and answers with *An administrator updates
  LoonInspect*: why, the version installed, and the next step.
- **Check for Updates Daily** stays as it was set, unlike under a profile: the backend's daily
  question installs nothing.
- **Settings › Support › Updates** says this version cannot install updates itself, points to the
  *in-app update: off* line, and gives the steps by hand. For such a copy those steps take an
  administrator's name and password.

`shell.log` names the reason at each launch, for example *managed settings: LoonInspect at
/Applications/LoonInspect.app belongs to root (0), not to the account running it, so an
administrator installs its updates…*. `ls -ld /Applications/LoonInspect.app /Applications` shows
the owner and mode it read.

The copy is read again, as the profile is: at each **Check for Updates…**, before Sparkle
downloads an update, at Ready to Install, and at every quit. A copy that changes hands while the
app runs is treated as a profile that arrives or goes. A copy run from the release's disk image is
not one of these: Sparkle refuses to update it, and its sentence on the sheet says to move
LoonInspect to Applications first.

## Backup

The bundle ships no `pg_dump`, so `operations.md` §2 cannot be run against the app
(KNOWN_ISSUES.md §10). The backup that exists:

1. Quit the app. A copy of `pgdata` taken while Postgres runs is not a consistent database, which
   is why the app marks `pgdata` excluded from Time Machine (`tmutil isexcluded` reads
   `[Excluded]`).
2. Copy `~/Library/Application Support/LoonInspect/pgdata`.
3. Preserve the matching login Keychain items under service `LoonInspect`: `ENCRYPTION_KEY`,
   `postgres-looninspect_app`, and `postgres-looninspect`. Without `ENCRYPTION_KEY`, the stored
   connection credentials are unreadable (`operations.md`, "ENCRYPTION_KEY is not optional").
   The database passwords must also match the copied cluster. Keep these secrets in protected
   backup storage; an installer or a copy of `pgdata` does not contain them.

A restore puts the directory back with the app quit and all three matching Keychain items
available to the receiving macOS user. A restore into the original user account may retain those
items; copying files to another Mac does not transfer them. Do not replace a missing encryption
key with a new one: that cannot decrypt the original credentials. There is no built-in migration
assistant. Keep the original database and Keychain backup until the restored instance has been
verified. This procedure backs up the database; preserve `data/` and `logs/` separately if their
audit and diagnostic history is needed.

## Clean uninstall and reinstall

Replacing or deleting the app preserves its local account, inventory and Keychain secrets.
A reinstall normally returns to the previous sign-in screen. For a deliberate full reset,
use the standalone **LoonInspect-Uninstall** helper supplied on the disk image, or the copy in
`LoonInspect.app/Contents/Resources` from the ZIP. Run with `--dry-run` first, then
`--uninstall` from Terminal and review both confirmations. Never run it with `sudo`.

This permanently removes the previewed local runtime data and this user's app credentials in
login Keychain, after stopping verified app services and taking the instance lock. It is not
password recovery. Back up the stopped database and matching Keychain items as described above
before confirming if anything must be recoverable; the helper creates no backup. Keep backups
and exported evidence outside every previewed removal directory. Unknown sibling files,
other users, remote Jamf, custom app locations and app bundles owned by another user remain.
Other keychains and macOS-managed temporary WebKit caches are outside the helper's scope.
After removal, install/open the signed app and complete first-time setup with a new account.
See [the exact helper boundaries](../macos/README.md#where-it-keeps-things-and-how-to-start-over)
and [failure recovery](troubleshooting.md#macos-clean-uninstall-and-reinstall).

## What it leaves out

- **It runs only while it is open**, and a sleeping Mac pauses it (KNOWN_ISSUES.md §10). A
  login-item or LaunchAgent mode (`SMAppService`) is the likely answer, and it reopens what
  **Quit** means.
- **The setup claim exchange** stays, shell-held, by Kyle's ruling of 2026-10-06; gutting it is a
  backend change and a ruling, owed before a public release.
- **Signing in with a password manager.** If you have verified that your browser's manager fills
  the login at this instance's current address, use **Open in Browser** (⌘B) for routine sign-in.
  Otherwise, type your password in the app. The shortcut opens `http://127.0.0.1:<port>/` in your
  default browser. In a Safari 27.2 test, the saved login worked on the original port and
  failed to sign in after the port changed. If this happens, enter the password manually. Password fill
  and save in the signed app remain open questions.
  [Measurement details](#saved-passwords-and-passkeys-in-the-window).
- **No `pg_dump`.** EnterpriseDB's client binaries (zonky's own upstream) with a Back Up command
  in the app menu would give `operations.md` §2 to the app.
- **The keychain items trust `/usr/bin/security`**, so any process of the same user reads them
  without a prompt, the reach of a 0600 file without the copy on disk. An item that trusted only
  the app's Developer ID signature would prompt every other reader, but the same secrets sit in
  the backend's environment, which the same user can read with `ps -E`, as they sit in the
  container's; the move to `SecItem` is worth making once the backend takes them another way (a
  password-less URL and a passfile, a key read from a descriptor).
- **Intel.** The Postgres build is universal and python-build-standalone publishes x86_64; the
  wheels would need x86_64 builds, two bundles or a merged tree. Worth doing only if asked for.
- **Logs rotate at launch only.**
- **Size.** 11 MB is `fastapi[standard]`'s command line (fastapi-cli, typer, rich-toolkit and
  friends), which the running server never imports; 29 MB is ICU data EnterpriseDB's Postgres
  links and the builtin locale never uses. Dropping either is a dependency or a build of our own.
- **Export validation.** Downloads have a save dialog and completion/error feedback. The
  historical 1.0.0 validation below did not exercise the evidence report and data-sharing export
  end to end. JavaScript `alert` and `confirm` are not implemented; the frontend uses neither.

## Measurements

From the build of `edf7caa` on 2026-11-10 (a modified tree: this document's branch before its
commit), on one Mac: Apple silicon, macOS 27.3, Xcode 27.2, Swift 6.4, node 26.8.1, with the
Developer ID signature and the hardened runtime on every file. Each first launch started with no
support directory and no keychain items.

| What | Number |
| --- | --- |
| Bundle | 217 MB, 7,707 files; 137 Mach-O files signed; the disk image 75 MB (`UDZO`, zlib 9) |
| Build | 187 s end to end with the downloads, npm and wheel caches warm: 163 s to the signed bundle (the wheels 66 s, the signatures with their timestamps 78 s), 24 s for the disk image. The first build, with a cold wheel cache, took 157 s to the bundle. The spike's ad-hoc builds took 43 s; the timestamps are most of the difference. |
| First launch, headless, to `/api/health` 200 | 2.55 s, initdb and all migrations included |
| First launch, `open` to health 200, window on `/setup` | 1.14 s (the database already made by the headless run before it); the page reported 2.1 s later |
| Later launches to health 200 | 0.71 to 0.84 s headless; 0.97 s from `open` |
| Quit to no process left | 0.45 and 0.50 s through AppleScript; 0.37 to 0.47 s on SIGTERM headless |
| Shell SIGKILLed | Backend and Postgres both gone 0.45 s later, through the watchdog; Postgres logged a fast shutdown and *database system is shut down* |
| Memory at rest, sign-in page shown | Shell 99 MB RSS (WebKit's own processes not counted), backend 184 MB, the postmaster 23 MB |
| Support directory after setup | 50 MB |

### Saved passwords and passkeys in the window

On 2026-11-27, a MacBook Pro (Mac16,6) running macOS 27.3 reported that it was configured for
passkeys. LoonInspect 1.4.0 build 65.1 (`v1.4.0-rc.1`, commit `5823a7a7`) was Developer ID
signed with the hardened runtime and no entitlements. Its window was already signed in.
Accessibility inspection showed **Edit › AutoFill** in its menu bar. That was the only observation
made in the signed app that day. [Measurement record in #956](https://github.com/LoonSecIO/LoonInspect/issues/956#issuecomment-7230251805).

The field tests used an ad-hoc signed stand-in with the hardened runtime, no entitlements, one
`WKWebView` and the shell's Edit menu. It loaded the running release candidate's
`http://127.0.0.1:<port>/login` in a non-persistent data store. The signed app uses the default
store. The stand-in was active and its window was key when it received the field events.

| Surface in the stand-in | Observation |
| --- | --- |
| Email (`autocomplete="username"`) and password (`current-password`) fields on focus | The probe observed no new window when either field received focus. Inline fill with a known saved login remains unverified because the contents of Apple Passwords were unknown. |
| Email field context menu | Cut, Copy, Paste, Spelling and Grammar, Substitutions, Font, Speech, Paragraph Direction. AutoFill was absent. |
| Password field context menu | Cut, Copy, Paste. AutoFill was absent. |
| **Edit › AutoFill** with a web field focused | **Passwords…**, **Contact…** and **Credit Card…** were disabled. Only `NSApplication` answered the Passwords command. |
| **Edit › AutoFill › Passwords…** with a native field focused | The item was enabled for both `NSTextField` and `NSSecureTextField`. The field editor answered the command. The picker stayed closed. |
| Setup fixture with `username` and `new-password` fields | The probe saw no new window or sheet on focus or after the fixture redrew the form on submit. Strong-password suggestions inline and saving after real setup remain unverified. |

On the stand-in's sign-in page and on headless fixture pages at both `127.0.0.1` and `localhost`,
`isSecureContext` was `true` and `PublicKeyCredential` was present.
`isUserVerifyingPlatformAuthenticatorAvailable()` and `isConditionalMediationAvailable()` both
returned `false` in all three cases. These were capability queries. Registration and sign-in
with a passkey were untested.

On 2026-11-30, the same Developer ID build showed no strong-password suggestion during first
administrator setup in a disposable macOS 27.2.1 guest (26B131). Setup completed. In Safari
27.2 (22625.2.8.11.9), Apple Passwords offered to save the login at `http://127.0.0.1:49152`.
After sign-out, selecting the saved entry signed the user back in without retyping. The same
installation reopened at `http://127.0.0.1:54381`. Sign-in with the existing saved entry
failed there. [Signed app and Safari observations in #956](https://github.com/LoonSecIO/LoonInspect/issues/956#issuecomment-7278649747).

**Still to verify for #956**

- In the Developer ID app, observe the signed-out fields with a known saved login, the offer to
  save after real setup, and the four WebAuthn results in that window.
- In the native fields, check whether choosing **Passwords…** fills a login and whether a newly
  entered password is offered for saving without an associated domain.

[#956](https://github.com/LoonSecIO/LoonInspect/issues/956) remains open for those measurements,
the choice of how the app should handle sign-in, and any resulting implementation issue.

## Validation (1.2.0)

The update from 1.1.0, walked on the Mac above on 2026-11-20 UTC, headless (#821). Both apps were
built by `macos/scripts/build-app.sh` and signed with the Developer ID: 1.1.0 from the `v1.1.0`
tag (`21521d89`, build `20261119.0328`, `backend_release: v1.1.0`), 1.2.0 from `main` at
`1048293a` (build `20261120.0339`, `backend_release: v1.2.0`). Each was copied over the one in
an Applications folder of the walk's own. It replaces the walk of 2026-11-18 (#812), whose
candidate had neither the migration nor the update check.

Every launch had `UPDATE_CHECK_URL` in the app's environment, naming a stand-in on `127.0.0.1`
that records each request and answers in the shape #819 gives. No development service answers
the update check yet, and nothing was sent to the production one. The Mac's lid was closed and
it slept in stretches; a figure a sleep fell across is not quoted.

- **A 1.1.0 instance, from nothing.** Set up through the API with the session's claim token: an
  administrator, the `jamf_patch` flag on, an exclusion pattern, a destination with a stored
  secret, and a patching rule confirmed from the Cyber Essentials entry. Its update status read
  `disabled`, as 1.1.0's shell makes it, and the stand-in saw nothing from it. Quit:
  nothing left running in 0.46 s. (Its first launch is not timed here; the same app was healthy
  1.9 s after launch in a dry run earlier the same day.)
- **The update.** The 1.2.0 app over the 1.1.0 app, same data directory and keychain items.
  Healthy 1.2 s after launch on the same port. `backend.log` shows the one migration 1.2.0 adds:
  `f794a1c3d5e7 -> e819a4c2f6b3` (the update check's row). `shell.log` said *update check: the
  backend is told INSTANCE_KIND=mac-app and UPDATE_CHECK=true, from Check for Updates Daily;
  UPDATE_CHECK_URL is passed from the app's environment*. The session cookie minted under 1.1.0
  still answered `/api/auth/me`. Of 50 answers read under each, 45 were the same; the other five
  were two clocks, the catalogue entry's link and read date in the catalogue and under the
  confirmed rule, and the update status, which now has something to say. The stored secret was
  read and used (the destination test reached name resolution, which is past the decrypt). The
  three keychain items were the same values (compared by digest).
- **The check.** Before any check the status read `kind: mac-app`, the once-only notice
  pending, and a next body of `{"contract":"v1","release":"v1.2.0","kind":"mac-app",
  "stage":"claimed"}`: an account, and no MDM connection. With `update_check_state.next_check_at`
  moved back in the app's own database, nothing arrived within 100 seconds the first time; made
  due again, the stand-in received exactly that body. (On a fresh launch of the same build a
  due check arrived after a minute both times it was tried, below.) The notice was then
  dismissed through its route.
- **The choice, across a relaunch.** `defaults write io.loonsec.looninspect
  CheckForUpdatesDaily -bool false`, which is what the menu item writes, then quit and open:
  `shell.log` said *UPDATE_CHECK=false, from Check for Updates Daily*, and the status read
  `disabled`, with the body the last check sent still shown and no next body.
  The same build, launched again from nothing with its waits counted in time the Mac was awake:
  a due check arrived after a minute (`"stage":"unclaimed"`); with the choice off, across a
  relaunch, a check was due for 201 seconds and the stand-in received nothing; with the choice
  on again, across another relaunch, the next due check arrived after a minute and carried
  `"last":20777`, the day the first had been given.
- **The step back.** The 1.1.0 app over the 1.2.0 app: healthy 1.0 s after launch, with
  *…its schema is at revision e819a4c2f6b3, which this image does not carry… so it starts
  without migrating* and `database ready, at a newer release's schema, nothing migrated`. The
  session was still signed in, and every answer read as it had before the update, the two
  clocks aside. This is the path the walk of 2026-11-18 could not reach.
- Afterwards the support directory, the three keychain items and the preference were removed;
  this walk had made them all.

**Not run:** the window and a click on the menu item (the preference was written directly),
notarization of 1.2.0 and a launch from a quarantined download (the release workflow does the
last two at publication), the check against LoonSec's own update service, the update on an
instance with inventory (the container's walk is in [the release notes](releases/v1.2.0.md)),
and a second Mac.

## Validation (1.1.0)

The update from 1.0.0, walked on the Mac above on 2026-11-15, headless unless said. Both apps
were built by `macos/scripts/build-app.sh` from clean trees and signed with the Developer ID:
1.0.0 from `main` at `a2d75cb` (the commit the notarized 1.0.0 workflow artifact of 2026-11-13
was built from), 1.1.0 from the release-prep branch at `e2300e4` (build `20261115.1442`,
`backend_release: v1.1.0`, 89 s end to end). Each was installed the way a user installs it: its
disk image mounted, and the app copied over the one in an Applications folder.

- **A 1.0.0 instance, from nothing.** First launch healthy in 2.66 s. Set up through the API with
  the session's claim token: an administrator, the `jamf_patch` flag on, an exclusion pattern,
  and a destination with a stored secret. Quit: nothing left running in 0.29 s.
- **The update.** The 1.1.0 app over the 1.0.0 app, same data directory and keychain items.
  Healthy in 1.67 s on the same port (`50722`). `backend.log` shows the two migrations 1.1.0
  adds to what 1.0.0 already had: `a4d7e1c9b2f3 -> c793a1f5d2e8` (promoted applications) and
  `c793a1f5d2e8 -> f794a1c3d5e7` (the Fleet catalog). The session cookie minted under 1.0.0 still
  answered `/api/auth/me`. Accounts, the destination, the flags, the sharing settings and the
  setup status read as they did under 1.0.0, and the two new flags listed, off. The stored secret
  was read and used (the destination test reached DNS resolution, which is past the decrypt).
  The three keychain items were the same values (compared by digest).
- **The step back.** The 1.0.0 app over the 1.1.0 app: healthy in 1.67 s, with the *starts
  without migrating* warning quoted under [Updates](#updates) and `database ready, at a newer
  release's schema, nothing migrated`. Every value read as it had before the update.
- **Forward again.** The 1.1.0 app: healthy in 1.67 s, no migration run.
- **Windowed.** `open` on the 1.1.0 app: healthy in 1.2 s, and the shell logged the window on
  `/login` with a password field. `osascript -e 'quit app "LoonInspect"'`: everything gone in
  0.48 s.
- An earlier pass the same day, with a 1.1.0 that differed from 1.0.0 only in its two version
  numbers, gave the same results with no migration to run.
- Afterwards the support directory, the three keychain items and the window's WebKit and cache
  entries were removed; this session had made them all.

**Not run:** notarization of 1.1.0 and a launch from a quarantined download (the release
workflow does both at publication, and a `v1.1.0-rc.1` prerelease is the way to see them before
the release); the update on an instance with real inventory (the container's walk of the same
migrations is in [the release notes](releases/v1.1.0.md)); a second Mac.

## Validation (1.0.0)

On the Mac above, on 2026-11-10, against the working tree that became this branch's commit; the
`spike/macos-app` checks of 2026-10-06 (a first launch cut short three ways, the role's
privileges over the socket, the window's form driven by script) were not repeated, since the code
they covered is the spike's, re-read and unchanged except as this document says.

**Build and signature**
- `macos/scripts/build-app.sh` from a clean `macos/build` (downloads cached), twice: the second run,
  after the fix below, exit 0 in 187 s, end to end through the disk image; 217 MB, 7,707 files. Every Mach-O file under `Contents/Resources` (137) and the bundle verify with
  `codesign --verify --strict`, and each reads `flags=0x10000(runtime)` under `Authority=Developer
  ID Application`. `codesign --verify --strict --deep` of the bundle: *valid on disk, satisfies its
  Designated Requirement*. `Info.plist`: `io.loonsec.looninspect`, `1.0.0`, build `20261110.1927`,
  `CFBundleIconFile` `LoonInspect`. The manifest records the commit, `tree: modified`, and
  `backend_release: v1.0.0`.
- `spctl --assess --type execute`: *rejected, source=Unnotarized Developer ID*, the verdict this
  document and troubleshooting §25 say to expect before `notarize.sh` has run.
- `package-dmg.sh`: a 75 MB image that `hdiutil verify` accepts, signed with the same identity
  and timestamp; mounted, it holds `LoonInspect.app` (verifies, `1.0.0`) and the `Applications`
  link. `spctl --assess --type open`: *rejected, Unnotarized Developer ID*, likewise.
- The first run of the build stopped at its own check with every file reported as lacking the
  runtime: `grep -q` under `pipefail` fails the pipeline when codesign dies of SIGPIPE. Fixed to
  read the whole output; the check then passed on the same bundle, 137 files, 0 failures.
- `shellcheck` (`koalaman/shellcheck:stable`) on the five scripts: clean. `ruff check` and
  `ruff format --check` (0.17.3, the lockfile's) on `macos/launcher`: clean. `swift build -c
  release`: no warnings. The icon renders at all ten sizes; `iconutil` wrote a 173 KB `.icns`.
- Frontend, on the host: `npm run typecheck` exit 0; `npm run lint` 0 errors and the 4 warnings
  `main` has; `vitest run` 56 files, 677 tests passed (`SetupPage.test.tsx` holds 3).
  `test_docs_index.py`'s five functions, called with the host's Python: pass.

**Launches**, headless unless said, from no support directory and no keychain items:
- First launch: health 200 in 2.55 s. `/api/auth/status` read `setupRequired: true` with the
  build stamp `2026.11.10+edf7caa`. `ps`: `postgres` and `python3` from the bundle, children of
  the shell. `lsof`: Postgres with no TCP socket; Python listening on `127.0.0.1` only.
  `tmutil isexcluded pgdata`: `[Excluded]`, the attribute on the directory. The socket in `run/`.
  The three keychain items under `LoonInspect` were made, and `grep -rlaF` found none of their
  values in any file under the support directory.
- SIGTERM: the shell exited 0 in 0.47 s; no process from the bundle left; no `postmaster.pid`.
- Second launch: health in 0.83 s, the same port. A second `--headless` meanwhile exited 1 with
  *Another LoonInspect is already running*, and the first stayed healthy.
- SIGKILL of the shell: the watchdog stopped the backend and Postgres within 0.45 s;
  `postgres.log` ends with a checkpoint and *database system is shut down*. The launch after it was
  healthy in 0.84 s.
- Windowed, unclaimed (`open`): health in 1.14 s; `shell.log` says the token was handed to the
  window, which reported `{"path":"/setup","passwordField":true,"claimField":false,"tokenHanded":true}`;
  a capture of the window shows the setup page with no claim field, the caret in the display
  name field, and the build stamp. `osascript -e 'quit app "LoonInspect"'`: everything gone in 0.50 s.
- Setup through the API with the token from this session's `backend.log`: `POST /api/auth/setup`
  201 (an address under a reserved domain was refused 422 first, as the validator should); `POST
  /api/auth/login` 200; `/api/auth/me` the administrator with role `admin`; `/api/system/version` 200.
- Relaunch: health in 0.72 s, `setupRequired: false`, the earlier session cookie still answered
  200 on `/api/auth/me`.
- Windowed, claimed: *no usable setup claim token in this session's backend log; none handed to
  the window*; the window reported `/login` with a password field and `tokenHanded: false`; a
  capture shows the sign-in page. Quit: gone in 0.45 s.
- Rotation: with `postgres.log` replaced by a 21 MB file, the next launch logged *rotated
  postgres.log (21 MB) to postgres.log.1*, `postgres.log.1` is that file, and the new
  `postgres.log` holds this session's lines.
- Afterwards the support directory, the three keychain items and the window's WebKit, cache
  and preferences entries were removed; this session had made them all.

**Not run:** notarization and stapling (`notarize.sh` needs the maintainer's notarytool profile,
which this Mac does not hold; the script is written to the documented commands and read, not
exercised); a second Mac, Intel, or a copy opened from the disk image under quarantine; the
socket fallback, then under `/tmp` (a changed `HOME` does not move Application Support, so the long
path could not be produced; the code is reviewed, not exercised); a file download from the
window; the first-launch-cut-short cases the spike ran; anything longer than a few minutes of
running; the backend suite (nothing under `backend/` changed).

## Identifying the app in a support report

The sidebar and My Account show the Mac app release. Settings → Support lists **App version**,
**App build**, and **Backend build** separately; Copy includes all three. App version and build
are the values in LoonInspect → About LoonInspect. The backend's date-plus-commit stamp remains
available for update checks and diagnostics. This information is available after sign-in.

An older package can report **Not recorded** for its app fields. Read those values in About
LoonInspect and include them with the backend build; a date-plus-commit stamp is not an app release.
