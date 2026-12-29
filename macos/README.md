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
| `scripts/web-build.sh` | Builds the web app the bundle carries, and checks one before `build-app.sh` takes it: made from the same commit, whole, and web files only. `build-app.sh` runs it; the release workflow runs it once, in its first job. |
| `scripts/package-dmg.sh` | Puts the app on `build/LoonInspect-<version>-arm64.dmg` with an Applications link, and signs the image. |
| `scripts/notarize.sh` | Has Apple notarize the app and the image, staples both, and proves them with `spctl`. The release step. |
| `scripts/release-assets.sh` | Puts the files on a draft release and, after publication, checks the release carries them. Once an update key is committed, the signed update feed is one of them. |
| `scripts/make-appcast.sh` | Makes `appcast.xml`, the signed update feed, for one tag from the stapled zip, with the `generate_appcast` and `sign_update` of the pinned Sparkle release. The signing key arrives on standard input and is written nowhere. |
| `scripts/update_feed.py` | Checks a feed with the public key alone: its signature, the archive's, that it describes its release, and that its build number is higher than the release before. The draft and the publication check both use it; it never signs. |
| `update-feed.conf` | Where an installed app asks for updates (`SUFeedURL`) and the public key an update must be signed with (`SUPublicEDKey`, committed for 1.6.0). The release scripts read it through `scripts/update-feed-conf.sh`. |
| `scripts/stamp-update-feed.sh` | Stamps both values of `update-feed.conf` into the bundle's `Info.plist`, or neither while the key is empty, with Sparkle's schedule off and the three settings that leave the signature the only say over what is installed. Another feed and key (`UPDATE_FEED_CONFIG`) only into an ad-hoc build. `build-app.sh` runs it before it builds. |
| `profiles/LoonInspect-UpdateAuthority-MDM.mobileconfig` | A sample configuration profile for an organization that installs LoonInspect's updates with its MDM: `UpdateAuthority` `MDM` in `io.loonsec.looninspect`, which the shell reads in `ManagedSettings.swift` ([#1115](https://github.com/LoonSecIO/LoonInspect/issues/1115); [docs/macos-app.md, Updates managed by an organization](../docs/macos-app.md#updates-managed-by-an-organization)). |
| `scripts/sign-identity.sh` | The identity the scripts sign with: `$SIGN_IDENTITY`, else the one Developer ID Application identity in the keychain, else ad-hoc. |
| `scripts/make-icon.swift` | Renders `LoonInspect.icns` from `frontend/public/brand/loon-mark-reversed.svg` at build time; no binary icon is committed. |
| `shell/` | The Swift shell (SwiftPM, no Xcode project): the window, the menu, and the supervisor that starts and stops Postgres and the backend. `Info.plist` holds the app's version. `Package.swift` and the committed `Package.resolved` pin its one dependency, [Sparkle](https://github.com/sparkle-project/Sparkle) 2.10.1, which **LoonInspect › Check for Updates…** starts in a build that carries the update key ([#1087](https://github.com/LoonSecIO/LoonInspect/issues/1087)). |
| `launcher/loon_backend.py` | The backend's entry in the bundle: `app.serve` plus a watchdog that stops it, and Postgres, if the shell dies. |
| `launcher/loon_mcp.py` | The bundled stdio MCP adapter: attaches a paired client to this app's authenticated local backend. |

## Managed deployment candidate

[Managed Mac deployment](mgmt/README.md) covers the separate PKG build,
`looninspect-mgmt`, the read-only `looninspectctl` and managed removal that preserves
per-user data. Test packages are excluded from published releases.

## Install and use

For an already-built release, open the DMG and drag **LoonInspect** to **Applications**.
The receiving Mac needs Apple silicon and macOS 26 or 27, the two supported releases from 1.7.0
([#1113](https://github.com/LoonSecIO/LoonInspect/issues/1113); before 1.7.0, macOS 13 or
later), and no development tools or separate runtime. On an older macOS, macOS refuses to open
the app and nothing in its data changes
([docs/macos-app.md](../docs/macos-app.md#which-macs-it-runs-on)). The native
**Help › Using LoonInspect on This Mac** explains the local instance, data location, network
connections, the daily update check and its switch, and manual updates. Closing the window leaves the app running; **Quit** stops its
services and sleep pauses them. The UI is local to this Mac, while Jamf, configured destinations
and enabled sharing or AI can make outbound connections. Review the setup sharing choice and
**Settings › Data Sharing** before collecting production inventory.

Copying the installer to another Mac does not copy existing accounts, connections or inventory.
Those live outside the app. Follow [Backup](../docs/macos-app.md#backup) for an existing
instance's database and matching Keychain items. Quit before replacing the app with an update.

### Connect Codex or Claude through MCP

Open LoonInspect and create a connection in **Settings › AI › AI connections**. Give each client its own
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
the credential. The app writes that descriptor only once its server has answered with the
identity it was started with, a new one for every start of the server. It does not launch a
second database or turn on network access. Reconnect the MCP client after quitting and
reopening LoonInspect, and after changing **Check for Updates Daily** or a crash of the server, which
restart it. A timed-out sync has an unknown outcome: inspect its run status before deliberately
retrying. Requests are never retried
automatically. The adapter accepts the bundled server's stateless JSON responses, with a
256 KiB request limit and 512 KiB response limit.

## Window privacy

Closing or minimizing the workspace, sleep, display sleep and user switching cover the
workspace. Switching to another app does not: the window stays visible beside it. On return
the app checks the WebKit session with the local service. A live
session keeps its page. If sign-in is required, the app replaces the old page under cover.
The window also follows the sliding session cookie deadline while open: it reads the deadline every
ten seconds, on waking, when the window comes forward and when the page changes route, as it does
on signing in and out. This is a presentation
guard. The server still controls access and session lifetime. The native cover applies only
to the Mac workspace window. A separate browser and its tabs have their own lifecycle.

## Build and run

Apple silicon; needs Xcode's `swift`, Node 22 (`node`/`npm`, unless `WEB_BUILD` names a web app
`scripts/web-build.sh` already made from this commit), native **uv 0.9.30**, and the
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

`build-app.sh` stamps the update feed's address and key from `update-feed.conf`, and says which.
`UPDATE_FEED_CONFIG=<file>` gives a build another feed and a throwaway key, for walking an update
([docs/macos-app.md](../docs/macos-app.md#updates)); it is refused unless the build is ad-hoc
(`SIGN_IDENTITY=-`), so no signed build carries a feed or key that is not committed.

## Release

A release supports macOS 26 and 27 ([#1113](https://github.com/LoonSecIO/LoonInspect/issues/1113)).
`LSMinimumSystemVersion` in `shell/Info.plist` is the oldest macOS it opens on, `26.0`, and the
platform in `shell/Package.swift` is the same. `build-app.sh` builds the helper for it, refuses a
shell built for another, and refuses a bundle in which any file needs a newer macOS. The update
feed's `sparkle:minimumSystemVersion` must equal it, or the feed check refuses the feed. Sparkle
then never offers an installed app an update its macOS cannot open. The pull request that adds or
drops a supported release changes both values and these lines, the install guide
([docs/macos-app.md](../docs/macos-app.md#which-macs-it-runs-on)) and the Jamf scoping in
[mgmt/README.md](mgmt/README.md). Scope deployment to 26 and 27 by name: a minimum version alone
includes every later macOS.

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

Once an update key is committed ([The update feed's key](#the-update-feeds-key)) a release owes a
fourth file, `appcast.xml`, and that one comes from the workflow. A build by hand sorts below
every workflow build of its version, so a feed made from one is refused as soon as any earlier
release carries a feed.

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
runner with Xcode 26.3 and uv 0.9.30, around a web app its first job builds with Node 22 from the
same commit and hands on as the workflow artifact `web-app`. It is run by hand, from **main**:

- **Without a tag** it builds, signs and notarizes main's head and keeps the DMG, ZIP and
  `SHA256SUMS` as downloadable workflow artifacts. No release is touched.
- **With a tag** (`v1.2.0`, or a candidate such as `v1.2.0-rc.1`) it does the same, then makes
  a **draft release** for that tag at the commit it built, holding the three files and, once an
  update key is committed, the signed update feed as a fourth
  ([The update feed's key](#the-update-feeds-key)). A release's draft takes its notes from
  `docs/releases/<tag>.md`, from the file's first rule down; a candidate's gets one line.
  Nothing is published.

```sh
gh workflow run "macOS release" --ref main -f tag=v1.2.0
```

A pull request that touches the Mac app runs the same workflow with no release credentials. One job
builds the app on `macos-15`, as a release is built, and hands it to another on `macos-26`, since
the app opens on no older macOS. That job runs the shell checks with the release's Xcode, then
opens the app just built, twice and without a window, and stops it
(`macos/tests/open-built-app.sh`, which refuses to run on a Mac that is not a hosted runner). The
window checks have a job of their own there ([below](#native-regression-checks)). No release waits
for either.

The repository admin reads the draft and publishes it. Publishing creates the tag at that
commit and starts [Release](../.github/workflows/release.yml), which tags and copies the
container images. The order is the point: this repository's releases are immutable, so a
published release takes no more files, and one published first can never carry the app
(`v1.1.0-rc.1` was published first, and carries none). When a release is published, this
workflow checks that it holds the three files and that they match their sums, and, once an
update key is committed, that its update feed holds. It cannot add them.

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
failure. Pull requests run isolated script tests and a complete ad-hoc build without these secrets.
That build is kept for three days as the workflow artifact `built-app-for-ci`, for the job that opens
it on macOS 26. It is not for distribution: it does not open as it is, and no release takes it.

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
`python3 macos/tests/test_make_appcast.py` does it for the update feed, with a key made and
thrown away inside each test: the feed checker alone, `make-appcast.sh` against stand-ins for
Sparkle's tools, and, on a Mac where a build has fetched them, against Sparkle's own
`generate_appcast` and `sign_update`, with CryptoKit as a third verifier. Without those tools the
last part is skipped and says so; `LOONINSPECT_REQUIRE_SPARKLE=1` makes that a failure, and
`LOONINSPECT_BUILT_APP=macos/build/LoonInspect.app` also holds that build to its key: it must carry
the committed key and is refused a feed signed with the test's throwaway one. The pull request
check sets both after its ad-hoc build.

### The update feed's key

An installed app takes an update only from a feed signed by one EdDSA (Ed25519) key
([#1074](https://github.com/LoonSecIO/LoonInspect/issues/1074)). The public half is committed, on
the `SUPublicEDKey=` line of [`update-feed.conf`](update-feed.conf). The private half is in two
places and no others: the secret `MACOS_UPDATE_FEED_PRIVATE_KEY` of the GitHub environment
**macos-update-feed**, and the maintainer's own keychain with its offline copy. It is never in a
commit, a log, a workflow artifact or a chat, and no agent session handles it.

**Without a committed public key**, as for every release before 1.6.0, nothing is different. A run with a
tag skips the job *Make and sign the update feed*, the draft holds three files, its notice says
*No update key is committed … so this release owes no update feed and carries none*, and the
publication check asks for no feed. The environment and the secret do not need to exist.

**With a public key committed**, as it is from 1.6.0, a run with a tag makes the feed in that job, between the
notarize job and the draft job:

- The job runs on `macos-15` in the environment `macos-update-feed`, holds that one secret and a
  token that only reads. The notarize job never sees this secret, and this job never sees the
  Developer ID or the notary credentials.
- It takes the notarize job's files, checks them against `SHA256SUMS`, and runs
  `scripts/make-appcast.sh`. The feed is made by Sparkle's own `generate_appcast` and signed by
  its `sign_update`, both from the Sparkle release `shell/Package.resolved` pins, which SwiftPM
  checks against the checksum in Sparkle's tag. Nothing else is downloaded.
- The key reaches the script on standard input and Sparkle's tools on theirs. It is in no
  argument, environment, file or keychain on the runner.
- The archive is the stapled zip, never the disk image. Its address is this release's
  (`…/releases/download/<tag>/LoonInspect-<version>-arm64.zip`), the item links the release's
  page, and a candidate's item is in the Sparkle channel `candidate`, which a build that was not
  told to read it passes over.
- The script signs the zip and the feed itself, whatever the build carries: `generate_appcast`
  signs the archive only for a build that carries `SUPublicEDKey`, and the feed only for one that
  carries `SURequireSignedFeed`. It then checks both signatures twice, with Sparkle's
  `sign_update --verify` and with the committed public key alone, before it hands the feed on.

The draft then holds four files, and a draft without a feed that holds is refused with nothing
uploaded. A release published without one fails the publication check. *Holds* means the same in
both places and needs only the committed public key (`scripts/update_feed.py`): the feed is
signed by that key, it offers this release's version from this release's zip, its signature for
the zip verifies, and its build number is higher than the feed of the release before it, in
version order, or no earlier release carries a feed. Each refusal says what to do next;
troubleshooting §25 has them, under **Maintainer: the update feed**.

The feed's address is `https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml`,
the `SUFeedURL=` line of the same file: GitHub answers it with the `appcast.xml` of the latest
release that is not a prerelease. A release publishes its update by carrying that file, and a
candidate's feed is on the candidate only, read by an app whose environment names it
(`UPDATE_FEED_URL`). `build-app.sh` stamps both lines into every build's `Info.plist`
(`scripts/stamp-update-feed.sh`); while the key line is empty it stamps neither, and the app has
no **Check for Updates…** ([#1087](https://github.com/LoonSecIO/LoonInspect/issues/1087)). So the
merge that commits the public key is also the one from which builds update themselves.

**Setting it up, once.** These are the maintainer's steps, on the maintainer's own Mac, in this
order. The public key is committed last: from that merge every run with a tag needs the
environment and the secret to be there. They were followed for 1.6.0 on 2026-12-12, and stay
here for a replaced key.

1. Make the key, with the pinned Sparkle release's own tool:

   ```sh
   swift package --package-path macos/shell --scratch-path macos/build/swift --only-use-versions-from-resolved-file resolve
   macos/build/swift/artifacts/sparkle/Sparkle/bin/generate_keys --account LoonInspect
   ```

   It makes the key, keeps the private half in the login keychain (the item *Private key for
   signing Sparkle updates*, account `LoonInspect`) and prints the public half. Run again, it
   finds the same key and makes no new one.
2. Create the environment: **Settings › Environments › New environment**, named
   `macos-update-feed`. Add the maintainer as a **required reviewer**, so each signing waits for
   an approval, and restrict its deployment branches and tags to branch `main` and tags `v*`, as
   `macos-release` is.
3. Export the private half and store it as that environment's one secret. `gh` reads the value
   from standard input, so it is in no command line:

   ```sh
   umask 077
   key=$(mktemp -d)/update-feed-key
   macos/build/swift/artifacts/sparkle/Sparkle/bin/generate_keys --account LoonInspect -x "$key"
   gh secret set MACOS_UPDATE_FEED_PRIVATE_KEY --env macos-update-feed --repo LoonSecIO/LoonInspect < "$key"
   ```

   The file holds one line, the base64 of 32 bytes.
4. Put that one line in the offline copy, then remove the file: `rm "$key"`. GitHub never shows
   a secret again, and only this key can sign a feed an installed app accepts: if every copy is
   lost, the way back is a release installed by hand from its disk image, carrying a new key
   ([the spike's finding](../docs/spikes/macos-in-app-update.md)).
5. Commit the public half, in a pull request that changes that one line of
   `macos/update-feed.conf`:

   ```sh
   macos/build/swift/artifacts/sparkle/Sparkle/bin/generate_keys --account LoonInspect -p
   ```

   prints it; it goes after `SUPublicEDKey=`. From the merge, a release owes a feed.
6. Prove it with a candidate: `gh workflow run "macOS release" --ref main -f tag=v<version>-rc.N`,
   approve the feed job when it waits, and read the draft's notice, which names four files and
   says what the feed offers. Publish the candidate; the publication check then says the same.

To try `make-appcast.sh` by hand without the real key, give it a throwaway one and settings of
its own: `UPDATE_FEED_CONFIG` names a file in place of `update-feed.conf`, and
`macos/tests/test_make_appcast.py` shows the whole of it.

## Native regression checks

`bash macos/tests/run-shell-tests.sh` checks saved-port recovery, failed log/input pipes,
watchdog behavior, export replacement and the backend's environment for each state of Check for
Updates Daily and of the app's own environment, using temporary files and mocked signals. It
checks the wait for the server's health against a listener of its own on a free loopback port: a
200 without this start's identity is refused at once with the sentence that names the port, and so is
a redirect, which is not followed; this start's identity from a server that has exited is refused, and
from a running one accepted. What the shell asks its server goes past this Mac's proxy settings and
ends at its limit. It
also holds in-app update (#1087): what `shell.log` says for each state of the bundle's two keys;
the feed the shell answers Sparkle with, with and without `UPDATE_FEED_URL` and with a `SUFeedURL`
planted in the preferences; that every check but a person's is refused; the sheet for each of
Sparkle's failures; `UPDATE_CHECK` and `UPDATE_CHECK_URL` carried across the relaunch once; that
only `SparkleUpdater.swift` imports Sparkle; and (`macos/tests/test_update_feed_stamp.py`) what
`build-app.sh` stamps for each state of `update-feed.conf`, another feed refused for a signed
build. `macos/tests/test_build_number.py` holds the order of the build number across a patch, a
minor, a major, the candidates of one version and a run that is run again.
For the managed install it also runs `macos/tests/test_maintenance_gate.py` (the launch refused
under the maintenance gate), `macos/tests/test_inventory_socket_trust.py` (whom `looninspectctl`
believes), `macos/tests/test_mgmt_guards.py` (the management tool's guards) and
`macos/tests/test_mgmt_pkg_build.py` (what `build-mgmt-pkg.sh` builds and refuses), on disposable
fixtures; nothing is installed.
`macos/tests/test_shell_language_mode.py` compiles the app's own `main.swift`, window and listener
in the language mode `macos/shell/Package.swift` names, Swift 6's since #1165, with the release's
Xcode where the Mac has it. Two things can break there with no compile error, and it holds both: a
delegate method that only nearly matches its protocol is never called (the page's confirmation sheet
would stop showing), and a closure taken for the main actor's ends the process when another thread
runs it (`--headless` would die at SIGTERM before it stopped its services). `build-app.sh` holds the
first in the program it built: `macos/scripts/check-delegate-methods.sh` looks for each method in
`macos/shell/delegate-methods.txt`, which changes with the shell's delegate methods.
`macos/tests/test_external_link.swift` and `macos/tests/test_window_links.py` hold what the window does with an
address a page asks for: a clicked web link goes to the default browser, no other address goes anywhere, and the
app's own `about:blank` load and its exports are as they were. They open nothing.
`macos/tests/test_supervisor_stop.py`, which `test_shell_reliability.py` runs, holds what a quit waits
for when it arrives while the backend restarts, or before the app has taken its instance lock, and
that a backend which ends by itself is one to restart only if it had answered: the real `Supervisor`
in a temporary home, with scripts in place of the backend and `pg_ctl`.
It never starts the real app or reads its Keychain items. These checks also run in macOS CI.
The backend test suite's `tests/test_mcp_bridge.py` checks MCP identity validation, private
runtime files, credential transport, cancellation, response limits and failure handling
against mock HTTP peers, without reading a real Keychain or contacting a fleet.

For window recovery, native navigation/appearance and Find in Page, run `python3 macos/tests/window/run.py --source-dir .` from the repository
on a Mac with a logged-in graphical session. It compiles the actual delegate and views against
fake services, serves a disposable loopback page, uses nonpersistent WebKit storage, and disables
frame autosaving. It checks cancellation, reload, failed service cleanup, late startup
callbacks, that Check for Updates Daily restarts the server once and reloads the page, that a
crashed server is started again until it has crashed too often, and that
the window has emptied its page by the time the server is stopped or restarted, without accessing
an existing installation's data. A fake stands where the Sparkle-backed updater
stands in the app, so the harness never links Sparkle; each launch checks that the updater was
told once, and the app menu has **Check for Updates…** only when the fake says the build can
update itself. It holds that item's state (while the server starts, with the daily check off or
`UPDATE_CHECK` set, after a failure, dimmed while the updater is busy), each failure sheet and
nothing to install as a sheet on the window with no app-modal session, the line and the page's
`window.looninspectLastUpdate` a launch after an update writes, and, last, AppKit's own quit
with a sheet up, which ends the harness's process. Find checks use synthetic content to exercise
next/previous/wrap, case matching, Unicode and inline text, hidden/password exclusion, offscreen
matches, rapid edits, selection and focus, explicit page/AI handoffs without submission, changing
content and routes, and minimum-window layout. The actual frontend tests also hold AI target
availability to the existing flag, consent, and provider gates. This GUI harness is separate from
the headless checks; running it briefly creates test windows. A pull request that touches the Mac app
also runs it on a hosted macOS 26 Mac, with the release's Xcode. On your own Mac the screen has to be
unlocked, because some checks need the keyboard.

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
in its logged-in graphical session. The build targets the build Mac's architecture and the
app's own minimum, `LSMinimumSystemVersion` in `shell/Info.plist` (macOS 26); the guest must run
macOS 26 or later on that architecture. `--build-app` compiles only,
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
unsafe paths/ownership, changed preview identities and shutdown failures. Using or quitting the app
can rewrite, create or remove its preferences, cookies and saved window state, and quitting a first
launch removes the unfinished database: that is not refused (#1334), and a file the preview did not
show is named before it is removed. Only matching,
user-owned bundles at `/Applications/LoonInspect.app` and `~/Applications/LoonInspect.app`
are removed. Custom locations and shared bundles owned by another user are retained.
The removal allowlist covers the local database, unfinished database, logs, audit/cache/cert
runtime directories, run files, preferred port, an update's attempt record, WebKit state/cache, HTTP storage/cookies,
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
update checks disabled. All data was synthetic. The helper then targeted macOS 13, matching the
app (both target macOS 26 from 1.7.0, #1113); this exercise covered macOS 27.2.1 and did not
submit a new notarization request.
