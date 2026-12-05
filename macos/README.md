# macos/: LoonInspect as a macOS app

`LoonInspect.app` runs the same backend, frontend and PostgreSQL 17 the container runs, as child
processes of a small Swift shell, on one Apple-silicon Mac. What it is, where its data lives, how
a release is cut, how an update is taken and what it leaves out are in [docs/macos-app.md](../docs/macos-app.md); when
it will not open or start, [docs/troubleshooting.md](../docs/troubleshooting.md) §25.

| Path | What it is |
| --- | --- |
| `scripts/fetch-runtime.sh` | Downloads CPython 3.12 (python-build-standalone) and PostgreSQL 17 (zonky, Maven Central), pinned by version and sha256, into `build/downloads`. |
| `scripts/build-app.sh` | Builds `build/LoonInspect.app` from this checkout and signs every Mach-O file in it with the hardened runtime: frontend, backend, locked wheels, Postgres, the icon, the shell, and Sparkle 2 in `Contents/Frameworks`. Then `package-dmg.sh`. |
| `scripts/build-number.sh` | Forms the build number, `CFBundleVersion`, from the app's version and the workflow's run: `10600.72.1`. It increases with every published build, which is what Sparkle orders releases by. |
| `scripts/package-dmg.sh` | Puts the app on `build/LoonInspect-<version>-arm64.dmg` with an Applications link, and signs the image. |
| `scripts/notarize.sh` | Has Apple notarize the app and the image, staples both, and proves them with `spctl`. The release step. |
| `scripts/sign-identity.sh` | The identity the scripts sign with: `$SIGN_IDENTITY`, else the one Developer ID Application identity in the keychain, else ad-hoc. |
| `scripts/make-icon.swift` | Renders `LoonInspect.icns` from `frontend/public/brand/loon-mark-reversed.svg` at build time; no binary icon is committed. |
| `shell/` | The Swift shell (SwiftPM, no Xcode project): the window, the menu, and the supervisor that starts and stops Postgres and the backend. `Info.plist` holds the app's version. `Package.swift` and the committed `Package.resolved` pin its one dependency, [Sparkle](https://github.com/sparkle-project/Sparkle) 2.10.1, which is embedded and not started ([#1074](https://github.com/LoonSecIO/LoonInspect/issues/1074)). |
| `launcher/loon_backend.py` | The backend's entry in the bundle: `app.serve` plus a watchdog that stops it, and Postgres, if the shell dies. |
| `launcher/loon_mcp.py` | The bundled stdio MCP adapter: attaches a paired client to this app's authenticated local backend. |

## Install and use

For an already-built release, open the DMG and drag **LoonInspect** to **Applications**.
The receiving Apple-silicon Mac needs no development tools or separate runtime. The native
**Help › Using LoonInspect on This Mac** explains the local instance, data location, network
connections, the daily update check and its switch, and manual updates. Closing the window leaves the app running; **Quit** stops its
services and sleep pauses them. The UI is local to this Mac, while Jamf, configured destinations
and enabled sharing or AI can make outbound connections. Review the setup sharing choice and
**Settings › Data Sharing** before collecting production inventory.

Copying the installer to another Mac does not copy existing accounts, connections or inventory.
Those live outside the app. Follow [Backup](../docs/macos-app.md#backup) for an existing
instance's database and matching Keychain items. Quit before replacing the app with an update.

### Connect Codex or Claude through MCP

Open LoonInspect and create a connection in **Settings › AI connections**. Give each client its own
explicitly scoped, expiring token. Pair the token from Terminal; paste it at the hidden
prompt, never into the command itself:

```sh
/Applications/LoonInspect.app/Contents/MacOS/LoonInspect --mcp-pair --profile codex
```

The command stores that credential in this Mac's login Keychain. Client configuration uses
the executable above with arguments `--mcp --profile codex`; it contains no token. Use
separate profiles such as `claude-code` and `claude-desktop` for the other clients. If the app
is installed elsewhere, use its actual bundle path. Repeating pairing replaces the saved
credential for that profile; revoke the previous connection in LoonInspect Settings.

The adapter requires the app to be running. Closing its window keeps MCP available; quitting
or sleeping the Mac interrupts requests. It discovers the current loopback port through the
private `run/mcp.json` descriptor and checks the server's instance identity before sending
the credential. It does not launch a second database or turn on network access. Reconnect
the MCP client after quitting and reopening LoonInspect. A timed-out sync has an unknown
outcome: inspect its run status before deliberately retrying. Requests are never retried
automatically. The adapter accepts the bundled server's stateless JSON responses, with a
256 KiB request limit and 512 KiB response limit.

## Build and run

Apple silicon; needs Xcode's `swift`, Node 22 (`node`/`npm`), native **uv 0.9.30**, and the
network for pinned downloads and signature timestamps. The pinned downloads are the two runtimes
and Sparkle's release zip, which SwiftPM fetches from the Sparkle project's GitHub release and
checks against the checksum in the pinned tag's own manifest. Install the exact uv version with
a dedicated environment: `python3 -m venv /tmp/looninspect-build-tools` and
`/tmp/looninspect-build-tools/bin/pip install uv==0.9.30`, then add its `bin` to `PATH`.
The exporter runs offline with `--frozen`; wheel installation verifies the lockfile hashes.

```sh
macos/scripts/build-app.sh
open --env UPDATE_CHECK=false macos/build/LoonInspect.app
UPDATE_CHECK=false macos/build/LoonInspect.app/Contents/MacOS/LoonInspect --headless   # everything but the window
```

A build from this tree asks LoonSec's update service once a day, as a release does, and is
counted. A test starts it counted nowhere, as above. An `UPDATE_CHECK_URL` in the app's
environment, naming a stand-in of your own whose path ends `/v1/update`, is passed as it is and
moves only where the check asks. **Check for Updates Daily** still decides whether it does: off,
the stand-in receives nothing. An `UPDATE_CHECK` there is passed too and wins over the item,
which is then dimmed. `shell.log` says what the backend was told and from where. `open` passes
the terminal's environment only through `--env`.

The build signs with the one "Developer ID Application" identity in the login keychain, or
ad-hoc when there is none (`SIGN_IDENTITY=-` forces that). Either way every Mach-O file,
Sparkle's three executables included, carries the hardened runtime, so a development build fails
where a release build would. **An ad-hoc build checks the build and its signatures and does not
run**, on the Mac that built it or any other: under the hardened runtime a process loads only
its own team's libraries, an ad-hoc signature has no team, and the app quits as it opens
([docs/macos-app.md](../docs/macos-app.md#version-signature-release), *The signature*). The two
commands above that open the app need a build signed with a Developer ID.

## Release

1. The version is `CFBundleShortVersionString` in `shell/Info.plist`; the pull request that
   prepares a release moves it. `CFBundleVersion`, the build number, is formed at build time by
   `scripts/build-number.sh`: `<major × 10000 + minor × 100 + patch>.<run number>.<attempt>`,
   with `BUILD_NUMBER` giving the workflow's `<run number>.<attempt>`. A build by hand, with no
   `BUILD_NUMBER`, gets `0` and the UTC minute there (`10600.0.202612051831`) and so sorts below
   every workflow build of its version: a release that is to be updated by a later one comes
   from the workflow ([how it is formed, and why](../docs/macos-app.md#version-signature-release)).
2. Build from the release commit, with the Developer ID in the keychain: `macos/scripts/build-app.sh`.
   `Contents/Resources/build-manifest.json` records the commit, whether the tree was clean, and
   what was signed as what.
3. Notarize, once per release, with a notarytool profile stored once per Mac:

   ```sh
   xcrun notarytool store-credentials LoonInspect --apple-id <Apple ID> --team-id 6CWZ5GA79H
   NOTARY_PROFILE=LoonInspect macos/scripts/notarize.sh
   ```

   The command prompts securely for an Apple app-specific password. For an App Store Connect
   API key instead, use `--key /absolute/path/AuthKey.p8 --key-id <key id>` and, for a team key
   only, `--issuer <issuer UUID>`. Do not put passwords or private keys into a commit or chat.

   The script submits the app, staples it, rebuilds and signs the disk image from the stapled
   app, submits and staples that, and ends with `spctl` reading `accepted` for both. It refuses a
   bundle built from a modified tree.
4. Put `build/LoonInspect-<version>-arm64.dmg`, the `.zip` beside it and `build/SHA256SUMS` on
   the GitHub release **while it is a draft**, then publish it. This repository's releases are
   immutable: once one is published GitHub refuses every further file (*Cannot upload assets to
   an immutable release*), so a disk image built after publication cannot ship on that version.
   Nothing under `build/` is committed.

The workflow below does all four steps and makes the draft; these are the steps by hand.

**Before publishing, the draft run says what is still owed.** A release's notes are
`docs/releases/<tag>.md` below its first rule ([the convention](../docs/releases/README.md)),
and a line only a person can fill at the tag carries the marker `*(filled in at the tag)*`. On
the line `Release commit: *(filled in at the tag)*` the workflow writes the commit it built
instead. The draft run's notice, repeated in the run's summary, then lists every line of the
draft's notes still marked, with how many, and says whether a `Publish images` run for the
commit succeeded. When none has, the commit has no images yet: while it is still `main`'s head,
run `gh workflow run "Publish images" --ref main` and publish once that succeeds. A release
published with a marked line fails the publication check, which names the lines; a published
release's notes can still be edited, so fill them in and re-run the check (troubleshooting §25).

## GitHub Actions

[macOS release](../.github/workflows/macos-release.yml) builds on an Apple-silicon `macos-15`
runner with Xcode 26.3, Node 22 and uv 0.9.30. It is run by hand, from **main**:

- **Without a tag** it builds, signs and notarizes main's head and keeps the DMG, ZIP and
  `SHA256SUMS` as downloadable workflow artifacts. No release is touched.
- **With a tag** (`v1.2.0`, or a candidate such as `v1.2.0-rc.1`) it does the same, then makes
  a **draft release** for that tag at the commit it built, holding the three files. A
  release's draft takes its notes from `docs/releases/<tag>.md`, from the file's first rule
  down; a candidate's gets one line. Nothing is published.

```sh
gh workflow run "macOS release" --ref main -f tag=v1.2.0
```

The repository admin reads the draft and publishes it. Publishing creates the tag at that
commit and starts [Release](../.github/workflows/release.yml), which tags and copies the
container images. The order is the point: this repository's releases are immutable, so a
published release takes no more files, and one published first can never carry the app
(`v1.1.0-rc.1` was published first, and carries none). When a release is published, this
workflow checks that it holds the three files and that they match their sums. It cannot add
them.

The tag must match both the app version and backend `RELEASE` (excluding a prerelease
suffix). A tag that already names another commit, a published release, and a draft made from
another commit are each refused, with nothing uploaded; a second run for the same commit
refills its own draft and leaves the draft's title and notes alone. The workflow never creates
a tag: keep the existing admin-only `v*` tag ruleset.

Create the **macos-release** GitHub environment. Restrict its deployment branches/tags to
branch `main` and tags `v*`, and store these environment secrets:

| Secret | Value |
| --- | --- |
| `MACOS_CERTIFICATE_BASE64` | Base64 of a password-protected `.p12` containing the Developer ID Application certificate **and its private key**, team `6CWZ5GA79H`. |
| `MACOS_CERTIFICATE_PASSWORD` | The P12 export password. |
| `APPLE_API_KEY` | Contents of an App Store Connect API private `.p8` key. |
| `APPLE_API_KEY_ID` | That API key's ID. |
| `APPLE_API_ISSUER_ID` | Issuer UUID for a **team** API key; omit for an individual API key. |

The default authentication method is **Apple ID**: set `APPLE_ID` and
`APPLE_APP_SPECIFIC_PASSWORD`, and set environment variable `APPLE_NOTARY_AUTH=apple-id`.
For the API-key alternative, set the three API-key secrets above and
`APPLE_NOTARY_AUTH=api-key`. The selected method is explicit, so an inherited secret cannot
silently select another account. The signing
certificate and the notary credentials are separate: a signing certificate alone cannot
submit to Apple. Use GitHub's secret form or `gh secret set --repo LoonSecIO/LoonInspect
--env macos-release NAME` with stdin; never commit these values.

The job imports the certificate and validated notary credentials into a temporary keychain,
selects the one signing identity for the expected team, and requires a clean checkout and a
Developer ID build. `SIGN_KEYCHAIN` and `NOTARY_KEYCHAIN` select that keychain without changing
the runner's default keychain. It temporarily adds it to the user keychain search list for
code signing, restores the original list, and removes the keychain and credential files on success or
failure. Pull requests run isolated script tests and a complete ad-hoc build without these secrets;
that unsigned-for-distribution build is never uploaded.

Only after both artifacts pass notarization, stapling and Gatekeeper assessment are they
uploaded. A separate job with `contents: write` puts them on the draft release; the
signing job has `contents: read`, and no job publishes. Apple submission responses and rejection logs are saved as a
separate diagnostic artifact even on failure. Artifacts expire after 14 days; release assets
remain with the release. See troubleshooting §25, **Maintainer: build or notarization fails**.

The local script saves a submission ID before its bounded wait (`NOTARY_TIMEOUT`, default
`1h` per submission). A timeout does not cancel Apple's work. Check that submission before
starting another run; rerunning the script submits again. `ALLOW_DIRTY=1` is a local test
escape hatch, never set by the workflow. Run the isolated script tests with
`python3 macos/tests/test_notarize.py`; they require macOS `plutil` but no credentials/network.
`python3 macos/tests/test_release_assets.py` does the same for the draft and the publication
check, against a fake `gh`; it needs `jq`, which macOS and the runners ship.

## Native regression checks

`bash macos/tests/run-shell-tests.sh` checks saved-port recovery, failed log/input pipes,
watchdog behavior, export replacement and the backend's environment for each state of Check for
Updates Daily and of the app's own environment, using temporary files and mocked signals. It
also holds what `shell.log` says about in-app update for each state of the bundle's two keys,
that only `SparkleUpdater.swift` imports Sparkle and that it starts no updater, and
(`macos/tests/test_build_number.py`) the order of the build number across a patch, a minor, a
major, the candidates of one version and a run that is run again.
It never starts the real app or reads its Keychain items. These checks also run in macOS CI.
The backend test suite's `tests/test_mcp_bridge.py` checks MCP identity validation, private
runtime files, credential transport, cancellation, response limits and failure handling
against mock HTTP peers, without reading a real Keychain or contacting a fleet.

For window recovery, native navigation/appearance and Find in Page, run `python3 macos/tests/window/run.py --source-dir .` from the repository
on a Mac with a logged-in graphical session. It compiles the actual delegate and views against
fake services, serves a disposable loopback page, uses nonpersistent WebKit storage, and disables
frame autosaving. It checks cancellation, reload, failed service cleanup, late startup
callbacks, and that Check for Updates Daily restarts the server once and reloads the page,
without accessing an existing installation's data. A fake stands where the Sparkle-backed updater
stands in the app, so the harness never links Sparkle; each launch checks that the updater was
told once and that the app menu has no item for it. Find checks use synthetic content to exercise
next/previous/wrap, case matching, Unicode and inline text, hidden/password exclusion, offscreen
matches, rapid edits, selection and focus, explicit page/AI handoffs without submission, changing
content and routes, and minimum-window layout. The actual frontend tests also hold AI target
availability to the existing flag, consent, and provider gates. This GUI harness is separate from
the headless checks; running it briefly creates test windows.

Navigation checks exercise real WebKit same-document history, toolbar buttons, menu keyboard
shortcuts, query/hash restoration, replacement entries, preserved unsaved input, route-only
Find updates, reload/restart, local page confirmations and light/dark appearance. They verify
that window controls and toolbar bounds remain usable at the minimum size and that recovery
disables navigation. The harness checks the native gesture setting; a physical trackpad swipe
still needs a manual check on a Mac with that input device.

To compile without opening test windows, add `--compile-only`. To validate in a Mac VM
without installing Xcode tools there, retain the harness bundle on the build Mac:

```sh
python3 macos/tests/window/run.py --source-dir . --build-app /tmp/WindowRegression.app
```

Copy that bundle, `macos/tests/window/run.py`, `find-fixture.html`, and
`navigation-fixture.html` to the guest; keep the script and fixtures together. Then run
`python3 run.py --prebuilt-app /path/to/WindowRegression.app --report /tmp/window-report.json`
in its logged-in graphical session. The build targets the build Mac's architecture with a
macOS 13 minimum; the guest must support that architecture. `--build-app` compiles only,
and `--prebuilt-app` needs Python but does not invoke Xcode. The bundle records SHA-256 hashes
of the production sources, harness sources, and executable in
`Contents/Resources/validation-build.json`; the runner checks the executable hash before
launch and includes those hashes and the served fixture hashes in the report.

## Where it keeps things, and how to start over

Ordinary app replacement or deletion preserves the local account, inventory and Keychain
secrets. Reinstalling reopens the same instance; it does not reset a forgotten password. Accounts are
local to each installation; a password created on another Mac does not automatically apply.

A v1.4 disk image includes the standalone **LoonInspect-Uninstall** helper and its instructions.
The same signed helper is in `LoonInspect.app/Contents/Resources` (also in the release ZIP).
Run it in Terminal with no arguments or `--dry-run` to preview the current user's exact paths.
Nothing is changed by a preview. Use `--uninstall` only for a deliberate permanent reset:
it requires an interactive terminal, a backup decision and a typed user-specific confirmation.
Never use `sudo`; it has no alternate-user, custom-path or unattended confirmation option.

The helper stops verified copies of the app belonging to this user, waits for their services,
and takes the same instance lock before removing data. It refuses live orphan databases,
unsafe paths/ownership, changed preview identities and shutdown failures. Only matching,
user-owned bundles at `/Applications/LoonInspect.app` and `~/Applications/LoonInspect.app`
are removed. Custom locations and shared bundles owned by another user are retained.
The removal allowlist covers the local database, unfinished database, logs, audit/cache/cert
runtime directories, run files, preferred port, WebKit state/cache, HTTP storage/cookies,
saved window state and preferences (including this bundle’s ByHost files). Unknown sibling files, including backups, remain. Login Keychain deletion names
only the app's three database/encryption accounts under service `LoonInspect` and all profiles
under `io.loonsec.LoonInspect.mcp`; other services and other keychains are retained.

Before confirming, preserve a consistent, stopped `pgdata` copy **and the matching three
Keychain items**, and move backups/exports outside every previewed removal directory. The
helper does not make a backup or print secrets. Exports outside those paths, other macOS users
and remote Jamf data are untouched. After reset, install/open the signed app and complete
first-time setup with a new local account; MCP clients need new tokens and pairing.
See [Backup](../docs/macos-app.md#backup) and
[uninstall troubleshooting](../docs/troubleshooting.md#macos-clean-uninstall-and-reinstall).

### Isolated validation

`bash macos/tests/run-shell-tests.sh` compiles the standalone helper and exercises removal,
refusal, symlink, identity-change, lock and backup boundaries with temporary fixtures and fake
native service/Keychain actions. It runs the helper's real code-signature check against ad-hoc
signed fixture bundles: a bundle signed under another identifier is refused. It does not invoke a
host uninstall. Before release, validate in a disposable macOS VM: first setup; ordinary replacement retaining the account; preview and
cancel leaving state unchanged; confirmed removal; reinstall returning to first setup; missing
paths; locked Keychain; app shutdown; unrelated Keychain item, backup/export and other-user
sentinels retained. Do not use a real host installation for these destructive checks.

Validated on 2026-11-23 in a newly provisioned UTM macOS 27.2.1 VM with the published
v1.3.0 app and an ad-hoc helper build: ordinary replacement retained the account; dry-run,
cancellation and a locked Keychain preserved state; confirmed removal stopped the running
native app and removed its database/encryption keys plus both CLI-created and native-app
MCP credentials. Stopped backups, exports, an unrelated Keychain item, another user's owned
files and a shared app bundle survived. A rerun tolerated missing paths. Reinstall returned
to first-time setup and created fresh keys. The app was left reinstalled and healthy with
update checks disabled. All data was synthetic. The helper targets macOS 13, matching the
app; this exercise covered macOS 27.2.1 and did not submit a new notarization request.
