---
question: Can Sparkle 2 update the SwiftPM-built LoonInspect.app in place, stopping the backend and PostgreSQL cleanly first, with the appcast's EdDSA signature as the only authority over what code is installed?
owner: kylepazandak
opened: 2026-12-01
review-date: 2026-12-08
---

# The Mac app installing its own updates

A spike for [#1074](https://github.com/LoonSecIO/LoonInspect/issues/1074). The branch is
`spike/macos-in-app-update`; its code is a prototype and is never merged
([BRANCHING.md](../BRANCHING.md) §3.1). The finding is the dated entry below.

## 2026-12-01: the finding

**Yes, with three settings and one piece of shell code that Sparkle's defaults do not give.**
Outcome under §3.1: *implementation*. Six pieces, each one issue and one pull request, are drafted at
the end; none is filed.

A SwiftPM-built `LoonInspect.app` carrying Sparkle 2.10.1 replaced itself with a newer build from
inside the app, in `/Applications` and in `~/Applications`, in a disposable macOS 27.2.1 guest. The
backend and PostgreSQL were stopped by the app's ordinary quit before the bundle was touched, the
new build was healthy on the same port 1.9 seconds after the click, and the account, the stored
secrets, the keychain items, the preferences and every table's row count were the same afterwards.
A tampered archive, an unsigned feed, a feed signed by another key, a cut download and an older
release offered as new were each refused with the installed app still running.

What it did not prove, because the spike was not allowed the Developer ID or notarization: anything
that depends on a real signature. Those checks are named under [Not proven](#not-proven) and belong
to the release candidates.

### Recommendation

Use Sparkle 2, pinned to an exact release, behind a small protocol in the shell.

- It is the mechanism Mac users already know, it is maintained (2.10.1 is of 2026-10-25), and its
  installer does the three things that are hard to get right: verify before unpacking, wait for the
  app to be gone, and replace the bundle, asking for an administrator when the folder needs one.
- It needed no change to how the app quits. Sparkle asks the app to quit with an ordinary quit
  event and waits, with no time limit, for the process to exit. `applicationShouldTerminate`
  already stops the backend, then PostgreSQL, before the process exits.
- Its trust model can be made exactly the one #1074 asks for, but not by default. Ship these four
  together or the answer to the question is no:

  | Setting | Where | Why |
  | --- | --- | --- |
  | `SURequireSignedFeed` = YES | Info.plist | The feed itself must carry the EdDSA signature. Without it, whoever serves the feed chooses which signed release is offered and writes the words in the window. |
  | `SUVerifyUpdateBeforeExtraction` = YES | Info.plist | The archive is verified before it is unpacked (walked: the installer logged *EdDSA signature is correct for update*, then the unpack). By its source, Sparkle refuses to start without it once the feed must be signed. |
  | `SUSignedFeedFailureExpirationInterval` = 0 | Info.plist | By default, after 20 days of a feed failing its signature Sparkle accepts the unsigned feed in a reduced form, and it keeps the date the failures began in the app's preferences, where any process of the same user can write it. Walked: with that date set back, the build that requires a signed feed offered an unsigned feed's item and downloaded it. With the interval at zero and the same date, it stopped at the feed. |
  | The feed address answered by the shell's delegate | `feedURLString(for:)` | Sparkle reads `SUFeedURL` from the app's preferences before its Info.plist. Walked: `defaults write io.loonsec.looninspect SUFeedURL …` moved the request. The delegate is asked first, so the shell answers with the sealed bundle's value. |

  And publish the **zip** as the feed's archive, never the disk image. With verification before
  extraction on, Sparkle falls back to Apple code signing when the EdDSA check fails, for an archive
  that is itself signed by the same Developer ID team. A zip cannot carry a signature, so for a zip
  the EdDSA signature is the only way in. The disk image is signed by the team, so a feed pointing
  at it would make the Developer ID a second authority. (Read in Sparkle's source,
  `SUUpdateValidator.m` and `AppInstaller.m`; not exercised, since it needs a team.)

- Sparkle never asks on its own. Its schedule is turned off in three places (Info.plist, the
  preferences at every start, and a delegate that refuses any check a person did not ask for), so
  the backend's daily check stays the app's one automatic request about updates.

The one thing to decide against: a Homebrew cask (the other candidate `macos-app.md` names) moves
the authority to a tap and a formula LoonSec does not sign, and does nothing for a user who
dragged the app from the disk image.

### What was walked

- **Builds.** `macos/scripts/build-app.sh` on this Mac (macOS 27.3, Xcode 27.2, Swift 6.4.2,
  node 26.8.1, uv 0.9.30), signed ad-hoc: 65 to 92 seconds end to end, a 262 MB bundle, a 95 MB
  zip. Version A is 1.5.1 build `1000.1`. The other versions are A with its two version numbers
  moved and the bundle sealed again (`macos/scripts/spike-restamp.sh`): B is 1.5.2 `1001.1`, an
  older one is 1.5.0 `999.1`, one exits at launch, one has no backend entry. The backend is the
  same in all of them, so no migration ran.
- **Key and feed.** A throwaway Ed25519 key made in the scratchpad with CryptoKit and never put in
  a keychain or the repository. Feeds written by Sparkle's own `generate_appcast` with
  `--ed-key-file`, served from `127.0.0.1:8765` inside the guest by a small server that logs
  every request with its headers.
- **Guest.** A clone of the reusable validation VM, `LoonInspect-1074-update-spike-20261201`
  (UUID `7B0230A7-D497-4F6A-90C8-E1FE01AF5133`), macOS 27.2.1 on Apple silicon under UTM 5.0.9,
  one administrator account, left stopped. Its inherited instance was at a development schema
  1.5.1 does not carry, so the walk moved it aside and made a fresh 1.5.1 instance: an
  administrator set up through the API with the session's claim token, a destination with a
  stored secret, a Jamf connection with stored credentials. The clone is left with the spike's
  1.5.1 in `~/Applications`, nothing in `/Applications`, and everything else under `~/spike`.
- **No update check left the guest.** Every start was told `UPDATE_CHECK=false` (the shell's log
  says so at each of them), the preference was off, and the backend's status read `disabled`
  with no check time throughout.
- **Nobody clicked.** The guest is reached over SSH. The prototype reads Sparkle's own windows
  from inside the app (titles, texts, buttons) into `shell.log` and presses the buttons a test
  names. What "the user sees" below is quoted from those lines. A dialog owned by another process
  (the macOS permission prompt, Sparkle's small progress window) could be detected and not read.

The scripts are on the spike branch under `macos/spike-in-app-update/`.

### How Sparkle embeds in the SwiftPM-built bundle, and what is signed

- **The dependency.** `.package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.1")`
  and a committed `Package.resolved` (revision `ab7d7129`). Sparkle's package is a binary target:
  the tag's `Package.swift` names a zip on the project's release and its checksum, and SwiftPM
  refuses a file that does not match. The zip is 10 MB.
- **The framework.** `swift build` leaves `Sparkle.framework` beside the executable. The bundle
  needs it in `Contents/Frameworks`, copied with `ditto` so its symlinks survive, and the shell
  needs a run path there: SwiftPM gives an executable `@loader_path` only, so `Package.swift`
  adds `@executable_path/../Frameworks` (an `unsafeFlags` linker setting, allowed in a root
  package). It adds 2.5 MB.
- **What is left out.** The framework carries two XPC services for sandboxed apps. The app is not
  sandboxed, Sparkle does their work in process, and the walk ran without them.
- **What must be signed.** As delivered, Sparkle's code is signed ad-hoc with the hardened
  runtime and is universal. `build-app.sh` signs only what is under `Contents/Resources` today,
  so it gains three signatures before the bundle is sealed, inside out:
  `Sparkle.framework/Versions/B/Autoupdate`, `…/Versions/B/Updater.app`, then `Sparkle.framework`.
  Its check that every Mach-O file verifies with the runtime flag gains Sparkle's three
  executables. `notarize.sh` and `package-dmg.sh` need no change: they already take the whole
  bundle. A Developer ID build should need no entitlement, since everything is then one team's;
  piece 1 is where that is shown.
- **The window harness.** `macos/tests/window/run.py` compiles `AppDelegate.swift` with `swiftc`
  and no package. The prototype keeps Sparkle out of that file behind a protocol
  (`InAppUpdating`), and the harness would get a fake.
- **Two things the build work turned up.**
  - *An ad-hoc build cannot be walked in a VM as built.* `macos-app.md` says an ad-hoc build runs
    only on the Mac that built it. The reason showed in the guest: `mapping process and mapped
    file (non-platform) have different Team IDs`. Under the hardened runtime a process loads only
    its own team's libraries, and an ad-hoc signature has no team. The spike's builds carry one
    entitlement that turns that check off (`SPIKE_PORTABLE_ADHOC=1`, refused for any identity
    but ad-hoc). So the guest ran the hardened runtime with library validation off, which a
    release never does.
  - *SwiftPM's own download hung in this session's sandboxed shell*, with no connection open,
    while `git` and `curl` worked. Putting the same file, fetched by `curl` and matching the
    tag's checksum, into a build-local SwiftPM cache let it resolve. This may be the sandbox and
    nothing else; the hosted runner is the place to find out.
- **The build number now matters.** Sparkle orders releases by `CFBundleVersion`, not by the
  version a person reads, and its installer refuses a downgrade by the same number. The workflow
  stamps `<run number>.<attempt>` (`65.1`) and a local build stamps the UTC minute
  (`20261127.1255`), which is larger than any run number will ever be. One published build made
  locally would never be updated by a workflow build. Piece 1 makes the number increase by
  construction, for example `<major×10000 + minor×100 + patch>.<run number>.<attempt>`:
  `10600.72.1`.

### The shutdown path

The guarantee is the quit the app already has, and it needs no new code.

1. The user presses **Install and Relaunch**. Sparkle's installer (`Autoupdate`, already running,
   having verified and unpacked the archive) asks its helper to send the app a quit event.
2. `applicationShouldTerminate` answers *later*, stops the backend (SIGTERM, 15 seconds, then
   SIGKILL), then PostgreSQL (`pg_ctl stop -m fast`), then lets the process exit.
3. The installer has been watching the process and has no time limit. Only when it is gone does
   it replace the bundle and open the new one.

Measured in `/Applications`, from the press: the backend and PostgreSQL stopped in 0.43 s
(`postgres.log`: *database system is shut down*, and the new build's Postgres found *database
system was shut down*, no recovery), the new build wrote its first log line at 0.65 s and was
healthy at 1.93 s, on the same port. Before the press, verifying and unpacking the 95 MB archive
took 8 seconds, during which the app ran normally.

The delegate hook that runs before the installer is told to go on is
**`updater(_:shouldPostponeRelaunchForUpdate:untilInvokingBlock:)`**. The prototype can stop the
services there instead (`LOON_SPIKE_STOP_BEFORE_INSTALL=1`): stopped in 0.30 s, installer told,
healthy 1.84 s after the press, in `~/Applications`. Use that hook for what the quit cannot do,
which is to ask a question first. Do not build the guarantee on it, for a reason the walk found:

**After Install Update, the update goes in at the next quit whatever happens next.** With the
window reading *Ready to Install* and nobody pressing **Install and Relaunch**, an ordinary quit
installed 1.5.2, and the next launch was 1.5.2. The postpone hook is not called on that path.
The quit is, every time, which is why the quit is the guarantee.

**When a collection run is in progress** the update behaves as Quit does, and Quit turned out
worse than `macos-app.md` says. With a device sweep waiting on a Jamf stand-in that holds its
requests:

- The backend did not answer SIGTERM. The shell logged *the backend did not stop within 15 s;
  killing it*, PostgreSQL then stopped cleanly, and the new build was healthy 16.7 s after the
  press.
- Under the new build the run still read `running`. **Sync now** answered `started: false` with
  the dead run's job, which the page shows as joining a sweep in progress. It did so at once and
  again two minutes later; `runs.md` gives a silent run five minutes.
- Seven minutes after it began, the next **Sync now** started a run and closed the old one as
  *failed*: *reclaimed: no heartbeat within 300s — progress was not observed. Check the container
  log and database connectivity before retrying the run.* That is true of a crashed container. It
  is not what happened to a Mac whose user pressed a button.

None of this is new with Sparkle. An update makes it something the product does to the user, so
piece 5 gives it words and, better, an end.

### Where it is installed, and the permission prompt

| Where | What happened |
| --- | --- |
| `/Applications`, the bundle owned by the (administrator) user, as dragging it from the disk image leaves it | Installed with no prompt. |
| `~/Applications`, the bundle owned by the user | Installed with no prompt. |
| A folder the user cannot write to (the bundle's own folder set read-only, which is what a standard account sees in `/Applications`, and what a bundle owned by root or another account amounts to) | After the download, macOS's own prompt came up: `authd` logged the right `io.loonsec.looninspect.sparkle2-auth` being registered, and SecurityAgent started. Sparkle's source gives its sentence: *LoonInspect wants permission to update.*, asking for an administrator. The app kept running and healthy for the 70 seconds the prompt was left unanswered, with 1.5.1 still installed. |
| The same, the prompt ended without an answer (its process killed) | *Update Error! An error occurred while launching the installer. Please try again later.* 1.5.1 still installed and running. |
| The mounted disk image | *LoonInspect can't be updated because it was opened from a read-only or a temporary location. Use Finder to copy LoonInspect to the Applications folder, relaunch it from there, and try again.* |

Not walked: an administrator's name and password typed into the prompt, and the prompt's
**Cancel** button. Neither can be done over SSH, and an agent does not type passwords. Sparkle's
source says a cancelled prompt ends the update with no error window
(`SUInstallationCanceledError`), which the delegate can see and put into words. Both are a
two-minute check for a person at the guest's screen, and piece 6 lists them.

### What goes wrong, and what the user sees

Every row ended with the installed version unchanged and running unless it says otherwise.

| Case | What Sparkle showed | What was touched |
| --- | --- | --- |
| The archive changed after signing (one byte, same length), the feed validly signed | *Update Error! The update is improperly signed and could not be validated. Please try again later or contact the app developer.* 0.3 s after the download. Under it: *(Ed)DSA signature validation before unarchiving failed*. | Nothing. Rejected before it was unpacked. |
| The feed's signature removed | *Update Error! The update feed is improperly signed and could not be validated. …* Under it: *The app has an EdDSA public key, but there is no EdDSA signature in the appcast, so the appcast will be rejected.* | Nothing. Only the feed was fetched. |
| The feed and archive signed by another key | The same feed sentence. | Nothing. Only the feed was fetched. |
| An honest signed feed whose newest item is older | *You're up to date! LoonInspect 1.5.0 is currently the newest version available. (You are currently running version 1.5.1.)* | Nothing. |
| An unsigned feed calling the genuinely signed 1.5.0 archive "9.9.9", offered to a build that does **not** require a signed feed | The window offered 9.9.9, the archive verified and unpacked, then *Update Error! An error occurred while running the updater. Please try again later.* By its source, Sparkle's installer compares the unpacked bundle's own build number and refuses a downgrade (*updates that downgrade version of the application are not allowed*). | Nothing installed. A build that requires a signed feed stopped at the feed. |
| The download cut after 30 of 95 MB | *Update Error! An error occurred while downloading the update. Please try again later.* Under it: *The network connection was lost.* | Nothing. Asked again 20 s later in the same running app, the download started over and the update installed. |
| The feed answers 404, or nothing answers | *Update Error! An error occurred in retrieving update information. Please try again later.* The same words for both, and nothing under them tells them apart. | Nothing. |
| A validly signed update whose app exits at launch | **Nothing.** The old app quit cleanly and was replaced, the new one was opened and died, and no window, alert or notification followed. Opening it again did the same. | The bundle is the new, broken version. Sparkle keeps no copy of the old one. The data was untouched: the previous app put back by hand opened healthy with the same account and secrets. |
| A release whose backend will not start (the shell logged *backend exited unexpectedly (status 2)* and showed its failure screen) | Asked through the menu's path 8 s after launch, it updated to 1.5.2 normally and was healthy. | The updater does not need the backend, so a release with a broken server can be replaced from inside the app. |
| **Skip This Version** | The window closed. `SUSkippedVersion` was written to the preferences. | Nothing. |

Two things about Sparkle's standard windows that the pieces have to deal with:

- **Its error and "up to date" alerts are modal, and a modal alert holds the whole app.** With
  one up, the app did not act on a quit signal: still running 15 seconds later (and, the first
  time, a minute later), backend and PostgreSQL with it. Read from that: a person's Quit and a
  logout wait the same way until the alert is answered.
- **Its sentences say what failed and never what to check.** *Please try again later or contact
  the app developer* is not a next step ([diagnosability.md](../diagnosability.md) rule 3).

Both are solved the same way, in piece 3: keep Sparkle's windows for the path that works, and
show failures as the app's own sheet with the app's own sentence. `SPUUserDriver` is a public
protocol and the standard driver a public class, so a driver that forwards everything but
`showUpdaterError` and `showUpdateNotFoundWithError` is a small file. That part is design, not
walked.

### What survives

Compared before and after the update in `/Applications`:

- **What a signed-in session reads.** The session cookie made under 1.5.1 still answered under
  1.5.2. The account, the destination and the connection read the same, and the destination's
  test reached name resolution, which is past decrypting its stored secret. The one answer that
  differed was `/api/system/version` (`1.5.1`/`1000.1` to `1.5.2`/`1001.1`).
- **The database.** Every table's row count and the migration head, read with the app quit:
  identical.
- **The three keychain items.** The same values, compared by digest.
- **The port.** `49173` before and after, from `preferred-port`.
- **The preferences.** `CheckForUpdatesDaily` and the window frame kept. Sparkle adds its own keys
  to the same domain: `SUEnableAutomaticChecks`, `SUHasLaunchedBefore`, `SUSendProfileInfo`,
  `SULastCheckTime`, and `SUSkippedVersion` once a version is skipped. It keeps downloads under
  `~/Library/Caches/io.loonsec.looninspect/org.sparkle-project.Sparkle`. Both places are already
  on the uninstall helper's list.
- **The app's environment does not.** Sparkle's helper reopens the app through Launch Services,
  which knows nothing of `open --env`. A build started with `open --env UPDATE_CHECK=false` was
  told *UPDATE_CHECK=false, from the app's environment*; the build that replaced it was told
  *UPDATE_CHECK=false, from Check for Updates Daily*. Here the preference was off. Had it been on,
  as it is by default, the relaunched build would have asked LoonSec's production service, and
  the recipe `macos/README.md` gives for starting the app counted nowhere would have been counted.
  The walk put the variable in the login session (`launchctl setenv`) as well. Piece 3 carries
  the override across the relaunch.

### Who decides what is installed

- **The update service does not.** The page's message to the shell carried a made-up version and
  an address (`{version: 'v9.9.9', url: 'https://example.invalid/evil.zip'}`). The shell logged
  *the page asked; what it sent is not read*, read its own feed, and installed 1.5.2 from it. The
  message means "a person asked" and nothing else. The backend's update status lights the icon;
  it names no code.
- **The feed's host does not, given the four settings.** It can refuse to answer. It cannot offer
  anything the key did not sign, relabel an old release, or word the window.
- **The app's preferences do not**, once the delegate pins the feed. A planted `SUFeedURL` was
  ignored with the pin and obeyed without it. A planted `SUEnableAutomaticChecks` was overwritten
  at start; with that overwrite left out on purpose, Sparkle wanted a background check at launch
  and the delegate refused it, and the feed server saw nothing.
- **What the feed's host does see.** Three requests: the feed, the release notes, the archive.
  Each carries `User-Agent: LoonInspect/1.5.1 Sparkle/2.10.1`, `Accept`, `Accept-Encoding` and
  `Accept-Language`, no query string, no cookie, and the Mac's address. Left idle for two minutes
  with a newer version in the feed, the app sent nothing. This is a request the README, the Help
  guide and **Settings › Support › Updates** do not describe yet, to a host that is not LoonSec's,
  and #819's rule is that it is said before it is sent.
- **A feed that redirects works.** Two redirects and a change of host, the shape of GitHub's
  `releases/latest/download/…`, were followed, and the signed feed verified.

### Check for Updates Daily stays the only automatic request

Nothing in the backend's check changes: the preference and `UPDATE_CHECK` decide whether it asks,
as now. Sparkle adds no automatic request of its own (above). What is new is a request a person
makes: **Check for Updates…**, and the page's update notice. With the daily check off, the icon
never lights, because nothing has asked. Whether the menu item still works then is in the
decisions below; the recommendation is yes, since off means "ask nothing on your own" and a click
is a person asking.

### What the release workflow must add

1. **A feed per release, made from the stapled zip.** `notarize.sh` already leaves
   `LoonInspect-<version>-arm64.zip`, zipped from the stapled app, and that is the archive.
   A new `macos/scripts/make-appcast.sh` runs Sparkle's `generate_appcast` (from the artifact
   SwiftPM already fetched and checked, so no second download) with
   `--download-url-prefix https://github.com/LoonSecIO/LoonInspect/releases/download/<tag>/`,
   `--link` to the release page, and the key on standard input or from a keychain. Because the
   bundle says the feed must be signed, the tool signs the feed and its release notes. Walked
   with a key file; the tool never needed a keychain.
2. **The feed on the draft.** This repository's releases are immutable, so `appcast.xml` joins the
   disk image, the zip and `SHA256SUMS` on the draft, and `release-assets.sh draft` uploads four
   files. The archive's address is known before publication because it is built from the tag.
3. **The publication check reads the feed.** `release-assets.sh check` gains: the release
   carries `appcast.xml`; its signature and the archive's verify against the public key in the
   tagged `Info.plist` (Ed25519 verification needs only the public key, so the Ubuntu job can do
   it); its archive address is this release's zip; its build number is higher than the previous
   release's. A release published without a feed gets the sentence it gets today for a release
   published without the app.
4. **The disk image stays**, for the first install, for the one step from 1.5.1, for a Mac whose
   update failed, and for stepping back, which Sparkle will never do.
5. **A build number that only goes up** (above).
6. **Where the signing happens** follows the first decision below. If the key is a repository
   secret, a separate macOS job holds it and nothing else, after the notarize job and before the
   draft job. If it is Kyle's, the workflow stops at a draft with three files and
   `macos/scripts/sign-feed.sh <tag>` on his Mac downloads the zip, checks it against
   `SHA256SUMS` and `spctl`, writes and signs the feed, and adds it to the draft.

### The decisions that are Kyle's

1. **Who holds the EdDSA private key.** With the settings above it is the only thing that can
   put code on an installed Mac through this path, and the public half is baked into every build
   from the first updater-capable one.
   - *In Kyle's keychain, with an offline copy; he signs each draft's feed.* A full compromise of
     the repository, its Actions and its Developer ID secret still cannot update an installed
     app. Costs a minute per release and per candidate on his Mac, and an agent can never do it.
     **Recommended**: publishing is already his act, and this makes the act mean something.
   - *A secret in its own GitHub environment, used by one job.* Releases stay one dispatch.
     Whoever can run a workflow in that environment can sign.
   - Either way: if the key is lost, the fix is a release taken by hand from the disk image,
     carrying a new key. Rotation without that needs the old key.
2. **The feed's address**, also baked into every build.
   - *`https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml`.* No new
     infrastructure; the feed is an immutable file on the release; candidates are skipped because
     *latest* skips prereleases; publishing the release is publishing the update. A bad release is
     withdrawn by publishing a better one. The repository's name is then in every build.
     **Recommended for 1.6.0.**
   - *A LoonSec name* (`updates.loonsec.io/…`) that serves the feed or redirects to GitHub's. The
     name survives a move and the feed can be held back by hand; it is one more thing to run, and
     one more deploy that is not an agent's.
3. **Whether prereleases get a feed.** Recommended: no standing one. A candidate carries its own
   signed feed on its own prerelease, in a Sparkle channel a stable build ignores, and an app
   reads it only when its environment names it (`UPDATE_FEED_URL`, as `UPDATE_CHECK_URL` names
   where the check asks). The signature still decides; the variable only says where to look.
4. **Sparkle's windows or LoonInspect's own.** #1074 says *Update and Relaunch*. Sparkle's
   standard flow is **Install Update**, a progress window, then **Install and Relaunch**, with
   **Skip This Version** beside it, in the languages Sparkle ships. Recommended for 1.6.0: its
   windows for the path that works, the app's own sheets for failures (piece 3), and the page's
   button named for what it opens. A fully custom flow is a later piece if the two presses
   matter.
5. **What an update does when a collection run is in progress.** Recommended: say so and let the
   person choose (piece 5). The alternatives are to wait for the run without asking, or to stop
   it without saying, which is today's Quit.
6. **Whether Check for Updates… works with Check for Updates Daily off.** Recommended: yes.

### The two builds the issue asks for, and 1.6.0's candidates

#1074's "done when" starts *from a signed, updater-capable build* and installs *a newer signed
and notarized build*. No such pair exists until the pieces land, so:

- **1.6.0 needs at least two candidates built by the workflow after pieces 1 to 3**, and the
  first cannot be built until the key and the feed's address are decided, because both are sealed
  into it. Earlier releases had one candidate.
- **Both must be published as prereleases** for the walk. A draft's files are not downloadable
  without a token, so a guest cannot fetch a draft's zip. *Latest* skips prereleases, and no
  shipped build has an updater, so nobody else is offered them.
- **The walk is `rc.N` to `rc.N+1`**, in a disposable guest: `rc.N` from its disk image as a
  downloaded, quarantined file, then updated from inside the app with its environment naming
  `rc.N+1`'s feed (decision 3). That is the first run of everything in [Not proven](#not-proven).
- **Then `rc.N+1` to 1.6.0 itself, the hour it is published**, with nothing in the environment.
  That is the first time the stable address offers anything, and the only test of it before a
  user depends on it at 1.6.1.
- A candidate and its release share a version (`1.6.0`); only the build number differs. Sparkle's
  window will read *LoonInspect 1.6.0 is now available—you have 1.6.0*. The candidate's feed can
  carry the tag as its display version if that matters.
- Users on 1.5.1 and earlier take the disk image once. Nothing can be done for them from here: a
  build with no updater cannot be given one.

### Staying compatible with #655

#655 is the v2.0.0 update lifecycle and rules in-app updating out for the container. Nothing here
touches the container, the update provider or `release.yml`. The Mac feed is one more file on the
draft `macOS release` already makes, so #655's release workflow, its notes collected from
migrations, and its publication order are unaffected. Where they meet:

- **Notes travel with the release.** The feed links the release page, so what #655 writes there
  is what the update window leads to.
- **A release that needs a window, or cannot be taken from the one before.** Sparkle has
  `sparkle:minimumUpdateVersion` (since 2.9) and informational items that link instead of
  installing. A 2.0.0 that must be reached from 1.6 or later, or a Postgres major, can say so in
  the feed without a new mechanism.
- **One step back.** #655's rule is that the previous release reads the newer schema. For the
  app that stays the previous disk image by hand: Sparkle refuses every downgrade. The
  troubleshooting step for a failed update leans on #655's rule holding.

### The sentences each new failure path needs

[diagnosability.md](../diagnosability.md): what failed, why, what to check, in the operator's
words, and the step-through in the same pull request. Sparkle's sentence is beside each because
it is what a user gets if the piece does nothing. Every one also lands as an `in-app update:`
line in `shell.log`, which already names every step the prototype took.

| Path | Sparkle says | LoonInspect should say |
| --- | --- | --- |
| This build has no updater (1.5.1 and before, or built without a feed) | nothing; there is no menu item | *This version cannot install updates itself. Take the disk image from the release page once; later releases update from here.* The page keeps the three steps it prints today. |
| The page is open in a browser, not the app's window | nothing | *Updates are installed from LoonInspect's own window. Open the app, or follow the steps below.* |
| The feed did not answer, or answered 404 | *An error occurred in retrieving update information.* | *LoonInspect could not read its update feed at `<host>` (`<what the system said>`). Nothing was changed. Check this Mac's connection and that `<hosts>` are allowed, then choose Check for Updates… again, or take the disk image from the release page.* |
| The update service names a release the feed does not offer | *You're up to date!* | *LoonSec's update service names `<tag>`, and the signed feed does not offer it for the Mac app yet, so there is nothing to install from here. The feed decides what this app installs.* |
| The feed's signature fails | *The update feed is improperly signed…* | *The update feed did not carry LoonSec's signature, so LoonInspect did not read it. Nothing was downloaded. Do not install this release from anywhere else until the release page says why; report it (SECURITY.md).* |
| The archive's signature fails | *The update is improperly signed…* | *The download did not match LoonSec's signature and was thrown away before it was unpacked. `<version>` is still installed and running. A damaged download and a changed one look the same from here: ask again, and if it repeats, report it.* |
| The download stopped | *An error occurred while downloading the update.* | *The download of `<version>` stopped: `<what the system said>`. Nothing was changed. Ask again; it starts over.* |
| The permission prompt was cancelled | nothing | *The update was not installed: macOS's permission prompt was cancelled. An administrator has to approve it because `<this account cannot change that folder / the app belongs to another account>`. Ask again, or move LoonInspect to the Applications folder in your home folder, where no approval is needed.* |
| The installer could not start | *An error occurred while launching the installer.* | *macOS did not let LoonInspect start its installer (`<what the system said>`). Nothing was changed. An administrator can install the disk image by hand.* |
| Opened from the disk image | *…opened from a read-only or a temporary location…* | Sparkle's sentence is already right. Keep it. |
| A run is in progress | nothing | *A collection run is in progress on `<connection>`. Updating now stops it. What it has already written is kept, and it runs again on its schedule.* **Update Now** / **After This Run** |
| Install Update was pressed and the window closed | *Ready to Install* | *`<version>` is downloaded and will be installed when LoonInspect quits.* |
| The new version did not come back | nothing at all | The app is not running to say anything, so this one is a troubleshooting title: *"LoonInspect quit to update and did not come back"*. The first build that does start says what it knows: *The update of `<time>` set out to replace `<from>` with `<to>`, and this is `<now>`.* |
| The new version opens and its server will not start | the existing *LoonInspect could not start* | Add: *…or choose LoonInspect › Check for Updates… for a newer release.* |

**The troubleshooting section**, a new §37, *"The Mac app will not update itself, or quit to
update and did not come back"*:

1. Which build is this? `shell.log` says *in-app update: ready* with the feed's address, or
   *off* with why.
2. Read the `in-app update:` lines for the attempt. Each failure names its next check.
3. Can this Mac reach the feed? `curl -sIL <feed address>`, and the two hosts an allowlist needs.
4. A signature sentence is the mechanism working. Stop, compare the release's files with
   `SHA256SUMS`, and report it.
5. The permission prompt: who owns the app and its folder (`ls -ld`), and the two ways out.
6. It quit and did not come back: open it from Applications; if it will not open, §25 step 1;
   then the previous release's disk image, with §25 step 5 for what a step back may read. The
   data is not in the app.
7. A run was in progress: what its row says now, and when it runs again.

### The split

In order. Pieces 1 and 2 can go side by side once decisions 1 and 2 are made; 4 needs #1075's
footer; 6 closes #1074.

| # | Piece | Needs |
| --- | --- | --- |
| 1 | Build the app with Sparkle embedded and signed, updater off | nothing |
| 2 | The release makes, carries and checks a signed feed | decisions 1, 2, 3 |
| 3 | Check for Updates… installs an update from the menu | 1; the key and address from 2 |
| 4 | The update icon and action in the page | 3, #1075 |
| 5 | A run interrupted by a quit or an update ends as interrupted, and an update asks first | 3 |
| 6 | The candidate walk, the guide and the release notes | 1 to 5, two candidates |

#### Piece 1: build the Mac app with Sparkle 2 embedded and signed, with the updater off

> **The problem.** #1074 needs Sparkle in the bundle. The shell has no package dependency today,
> `build-app.sh` signs only `Contents/Resources`, and nobody has shown Apple notarizing a bundle
> that carries Sparkle's helpers. The spike of 2026-12-01 (`docs/spikes/macos-in-app-update.md`)
> embedded it ad-hoc; this is that work re-derived on a branch from `main`, ending in a notarized
> build that behaves exactly as 1.5.1 does.
>
> **The shape you have in mind.** `macos/shell/Package.swift` depends on
> `sparkle-project/Sparkle` at an exact release, with `Package.resolved` committed. The shell
> holds the updater behind a protocol so `macos/tests/window` keeps compiling `AppDelegate.swift`
> without the framework. `build-app.sh` copies `Sparkle.framework` into `Contents/Frameworks`,
> removes its two XPC services, signs `Autoupdate`, `Updater.app` and the framework before
> sealing the bundle, and extends its verification to them. With no feed address and public key
> configured the updater does not start, the menu has no new item, and `shell.log` says
> *in-app update: off* and why. `CFBundleVersion` becomes a number that increases with every
> published build by construction, and `macos-app.md` says how it is formed.
>
> **Done when.**
> - The pull request's ad-hoc build passes on the hosted runner, and
>   `codesign --verify --strict --deep` and the runtime check cover Sparkle's three executables.
> - A `macOS release` run without a tag (Kyle's dispatch) is accepted by Apple, and the stapled
>   app opens in a guest from a quarantined download and behaves as 1.5.1 does.
> - `macos/tests/window` and `run-shell-tests.sh` pass, and a test holds the build number's order
>   across a patch, a minor and a rerun.
> - `macos-app.md` (the bundle table, *Version, signature, release*) and `macos/README.md` name
>   the dependency, what is signed and the new build number. Troubleshooting §25's maintainer
>   path names the sentence a failed Sparkle signature gets.
>
> posture_snapshot: none

#### Piece 2: the Mac release makes, carries and checks a signed update feed

> **The problem.** An updater-capable build needs a feed signed by LoonSec's EdDSA key at an
> address sealed into the build. Releases here are immutable, so the feed has to be on the draft
> before publication, and nothing makes, uploads or checks one. Decisions 1 to 3 of the spike are
> ruled in a comment on this issue before it is built.
>
> **The shape you have in mind.** `macos/scripts/make-appcast.sh` writes `appcast.xml` for one
> tag from the stapled zip with Sparkle's `generate_appcast` (the copy SwiftPM fetched), the
> archive's address built from the tag, the release page as its link, and a channel for a
> candidate. The key arrives as the ruling says: a job of its own holding one secret, or
> `macos/scripts/sign-feed.sh <tag>` on the maintainer's Mac against the draft.
> `release-assets.sh draft` carries four files. `release-assets.sh check` verifies the published
> feed and archive against the public key in the tagged `Info.plist`, the archive's address, and
> that the build number is higher than the previous release's. The public key and the feed's
> address are committed where `build-app.sh` reads them, and a build without both still has its
> updater off.
>
> **Done when.**
> - `test_release_assets.py` covers a draft with and without the feed, a feed signed by another
>   key, a feed naming another release's archive, and a build number that did not increase. Each
>   refusal says what to do next.
> - A candidate drafted by the workflow carries a feed that `sign_update --verify` accepts, and
>   the publication check passes on it and fails, with its sentence, on a release published
>   without one.
> - `macos/README.md` (*Release*, *GitHub Actions*) says who signs, with what, where the key
>   lives and how it is backed up. `docs/releases/README.md` says what the draft owes.
>   Troubleshooting §25 has the maintainer's paths: no key, wrong key, feed missing at
>   publication.
> - The private key is in no commit, log or artifact.
>
> posture_snapshot: none

#### Piece 3: Check for Updates… installs an update from the menu

> **The problem.** With pieces 1 and 2 the app can be built with a feed and a key and still
> cannot use them. This is the native half of #1074: the path from a person asking to the new
> version running, with every failure in the app's own words.
>
> **The shape you have in mind.** **LoonInspect › Check for Updates…** asks the feed, and only a
> person's request ever does: Sparkle's schedule is off in Info.plist, reset at every start and
> refused in the delegate. Info.plist carries `SURequireSignedFeed`,
> `SUVerifyUpdateBeforeExtraction` and `SUSignedFeedFailureExpirationInterval` 0, and the
> delegate answers the feed's address from the bundle, or from `UPDATE_FEED_URL` in the app's own
> environment if the ruling allows it. Sparkle's windows carry the path that works. Failures and
> "nothing to install" are the app's own sheets with the sentences in the spike's table, so no
> modal alert holds the app. The stop is the quit's. The attempt is written beside the data when
> the person answers Install, and the next launch says in `shell.log`, and to the page, that it
> is the version asked for or that it is not. An `UPDATE_CHECK` or `UPDATE_CHECK_URL` from the
> app's environment is carried across the relaunch. The updater starts before the services, so a
> release whose server will not start can still be replaced.
>
> **Done when.**
> - On the build Mac and in a guest, with ad-hoc builds and a throwaway key: an update in
>   `/Applications` and in `~/Applications`; a changed archive, an unsigned feed, a cut download
>   and an unanswered feed each leave the installed version running and show their sentence; a
>   planted `SUFeedURL` and a planted `SUEnableAutomaticChecks` change nothing; an idle app sends
>   the feed's host nothing.
> - The window harness holds, with a fake updater: the menu item's state, the failure sheets, a
>   quit while one is up, and the line a launch after an update writes.
> - `macos-app.md` *Updates* is rewritten (the check, the switch, taking an update, what it
>   keeps, stepping back by disk image) and *What it leaves out* loses its line. The Help guide's
>   words change. The README and **Settings › Support** say what the feed request sends and to
>   whom. `docs/troubleshooting.md` gains §37. `KNOWN_ISSUES.md` §10 is re-read.
> - The pull request's Validation names each failure path it exercised and what it did not.
>
> posture_snapshot: none

#### Piece 4: the update icon and action in the page

> **The problem.** #1074's first "done when": the update shows beside the app's version at the
> bottom of the navigation panel and in **Settings › Support › Updates**, and acting on it
> installs. Today the page prints three manual steps for the Mac app.
>
> **The shape you have in mind.** When the backend's update status says a newer release exists
> and the page is in an updater-capable app's own window, a circular-arrow button sits beside the
> version in the footer #1075 fixes, with a tooltip and accessible name that include the version.
> It, the banner and the Updates block share one action. The action posts one message to the
> shell (`window.webkit.messageHandlers.looninspectUpdate`) that says a person asked and carries
> nothing the shell reads; the shell opens the same flow as the menu item. The shell tells the
> page whether it can update, and the page keeps today's three steps when it cannot: an older
> app, a build without a feed, or a browser opened with Open in Browser. The Updates block shows
> the installed and available versions, links the release notes, and says what the last attempt
> did. Strings in `en.ts` and `de.ts`.
>
> **Done when.**
> - Component tests hold the icon's four states (current, newer, cannot update here, not the
>   app's window), its name and tooltip, keyboard activation, and that the message carries no
>   address or version.
> - In a guest: the icon appears with a stand-in update service naming a newer release, the
>   action opens the confirmation, and after the update the icon is gone and stays gone.
> - A release the service names and the feed does not offer shows its sentence.
>
> posture_snapshot: none

#### Piece 5: a run interrupted by a quit or an update ends as interrupted, and an update asks first

> **The problem.** Quitting the Mac app while a sweep waits on Jamf does not stop the backend: the
> shell waits 15 seconds and kills it. The run's row then reads `running` for five minutes,
> **Sync now** reports joining a sweep that is not happening, and the row is finally closed with
> a sentence about a container log (spike of 2026-12-01). An in-app update is a quit the product
> starts, so it inherits all of it.
>
> **The shape you have in mind.** On shutdown the backend cancels the runs it owns and finishes
> each as interrupted, with a sentence in the run log (*interrupted: LoonInspect quit while this
> run was waiting on Jamf; it runs again on its schedule*), inside the shell's 15 seconds. The
> same applies to the container's SIGTERM. A reclaim on the Mac app no longer names a container.
> Before an update is installed, the shell asks the backend whether a run is in progress and, if
> one is, the confirmation says so and offers **Update Now** or **After This Run**.
>
> **Done when.**
> - A database test starts a run, stops the application and reads the row: finished, interrupted,
>   with its sentence, and the next acquisition starts at once.
> - In a guest, against a Jamf stand-in that holds its requests: Quit returns in under two
>   seconds, the row is closed, and **Sync now** on the next launch starts a run.
> - The update confirmation shows the run and both choices behave. `docs/runs.md` §2,
>   `macos-app.md` (*Quit*, *Updates*) and troubleshooting §37 step 7 say the same thing.
>
> posture_snapshot: none

#### Piece 6: the candidate walk, the guide and the release notes

> **The problem.** #1074 is done when a signed, notarized build has updated itself to a newer
> signed, notarized build in a disposable VM. The spike could not sign, so everything that
> depends on a real signature is still unproven, and the release notes have to tell 1.5.1 users
> they take the disk image once.
>
> **The shape you have in mind.** Two candidates of 1.6.0 from the workflow, both published as
> prereleases. In a clone of the validation VM: `rc.N` from its downloaded disk image, updated to
> `rc.N+1` from inside the app, then to 1.6.0 from the stable address on the day it is published.
> A person at the guest's screen does what an agent cannot: types an administrator's password at
> the permission prompt, and cancels it.
>
> **Done when.**
> - The walk is in `macos-app.md` as *Validation (1.6.0)*: the running version, the window, the
>   backend's health, accounts, inventory, keychain-backed connections, preferences and the port,
>   before and after; `/Applications` and `~/Applications`; the prompt granted and cancelled; a
>   changed download, a cut download and a relaunch that fails, each with what the user saw; and
>   what was not run.
> - Gatekeeper's verdict on the updated app (`spctl`, the stapled ticket), and whether macOS
>   asked for App Management, are recorded.
> - `docs/releases/v1.6.0.md` says users on 1.5.1 and earlier take the disk image once, what the
>   app now asks GitHub and when, and how to step back.
> - #1074's five "done when" lines are each answered in the pull request.
>
> posture_snapshot: none

### Not proven

- **Anything with a real signature.** Developer ID signing and notarization of the bundle with
  Sparkle in it; Gatekeeper's verdict on an app installed by Sparkle; whether macOS asks for App
  Management when the helper replaces a notarized app of the same team; the Developer ID fallback
  on a signed disk image. Pieces 1 and 6.
- **The hardened runtime with library validation on**, in the guest. The guest's builds had it
  off, as said above.
- **The permission prompt answered by a person**, granted or cancelled, and a standard account.
- **An update across a migration.** B's backend was A's. The schema path is the one the manual
  update already takes, walked for 1.1.0 and 1.2.0.
- **The page's button.** The bridge was exercised by a script posting the message from the
  page's own world; no frontend was changed.
- **The failure sheets, and carrying the environment across the relaunch**: designed here, not
  built.
- **GitHub as the feed's host**: the redirect shape was walked against a stand-in, and
  `releases/latest/download/SHA256SUMS` was read to confirm the shape; no feed has been served
  from a release.
- **Intel, macOS 13 to 26, a second Mac, a slow or metered network, a full disk** (an update
  needs about 360 MB free for a moment), and Sparkle's small progress window, which belongs to
  another process and could not be read.
