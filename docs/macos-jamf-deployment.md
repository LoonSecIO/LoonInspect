# Deploying LoonInspect to Macs with Jamf Pro

Status: **a description of `main` and its example files, not a validated procedure**, 2026-12-21 ·
the package it deploys is not yet available · nothing on this page was run on a Mac that Jamf Pro
manages ([what has been run](#what-has-been-run-and-where)) · the tools are under
[`macos/mgmt/`](../macos/mgmt/README.md) · when a step refuses,
[`troubleshooting.md`](troubleshooting.md#mac-mgmt) §53

This page is for the Mac administrator who installs LoonInspect on an organization's Macs with
Jamf Pro and keeps it updated there. It follows one Mac from scoping to removal: which Macs, the
profile, the package, the policy, what to read back into inventory, and what to do when a step
refuses. The tools' own reference is [`macos/mgmt/README.md`](../macos/mgmt/README.md). What the
app does once an organization manages its updates is in
[`macos-app.md`](macos-app.md#updates-managed-by-an-organization).

## What has been run, and where

Read this before the steps. Each step carries one of three marks.

| Mark | Meaning |
| --- | --- |
| **Ran** | Run for this page on one Mac (macOS 27.3, Swift 6.4) against stand-ins: the two tools compiled from `main` with a private folder in place of `/Applications`, `/Library`, the package receipts and the list of processes, as `macos/tests/test_mgmt.py` and `macos/tests/test_inventory_cli.py` compile them. It shows what a tool answers. Nothing was installed, so it does not show the step on a managed Mac. |
| **Not walked** | In the code on `main`, and not run on a Mac with the package installed. |
| **Not yet available** | Not built, or not published. |

What that leaves, for the whole page:

- **No package was installed, and none was built.** The package is not yet available as a release,
  and the command that builds a test package was not run here. Every step that needs an installed
  package is **Not walked** at best.
- **Nothing was tried in Jamf Pro.** A sentence about what Jamf Pro does names the page of
  *Jamf Pro Documentation* 11.35.0 it was read from, and links Jamf's current copy of that page.
  Where those pages are silent, the sentence says *not tried in Jamf Pro*. Jamf's labels move
  between versions, so check them against your own Jamf Pro.
- **The sample profile was not installed on any Mac for this page.**
- **No version is named as tested**, of LoonInspect, of macOS or of Jamf Pro, because none has been
  through this procedure. [`macos/mgmt/README.md`](../macos/mgmt/README.md) calls the package a
  development candidate and says to keep it out of production policies. The same goes for this page.

| Step | Where it stands |
| --- | --- |
| [Scoping](#which-macs) to Apple silicon on macOS 26 or 27 | The expression: **Ran** over a list of version strings. The group: *not tried in Jamf Pro*. |
| [The profile](#the-profile) that keeps updates with IT | **Not walked.** |
| [The package](#the-package) | **Not yet available.** |
| Staging the package on the Mac | Jamf Pro's own function: *not tried in Jamf Pro*. |
| [The preparation check](#the-preparation-check) | What the tool answers: **Ran**. As `root` on a managed Mac: **Not walked**. |
| Asking people to save and quit | **Not yet available.** People quit by hand. |
| [The package's own check](#the-packages-own-check), and the install | What the check answers: **Ran**. Through Installer: **Not walked**. |
| [Verification](#verification) | What the tools answer: **Ran**. On a managed Mac: **Not walked**. |
| [Inventory](#inventory) | What the tool answers: **Ran**. Collected by Jamf Pro: *not tried in Jamf Pro*. |
| [Removal](#going-back-removal-and-reinstalling) | What the tool answers: **Ran**. On a managed Mac: **Not walked**. |

## Two kinds of installation

LoonInspect reaches a Mac in one of two ways, and the app treats them differently.

- **A personal copy.** A person opens the release's disk image and drags LoonInspect to
  Applications. The copy belongs to that person's account and updates itself
  ([Updates](macos-app.md#updates)).
- **A managed copy.** The package for managed Macs installs the same signed app at
  `/Applications/LoonInspect.app`, owned by `root`, and leaves a receipt,
  `io.loonsec.looninspect.managed`. The app starts no updater for a copy with that receipt, or for
  one its account cannot replace, whether or not a profile is installed
  ([A copy only an administrator can replace](macos-app.md#a-copy-only-an-administrator-can-replace)).
  `macos/tests/test_app_copy.swift` checks that rule against stand-in files. On a Mac the package
  installed on: **Not walked.**

Each person's data is theirs and lives outside the app in both cases. The package installs no
data, and removing the managed copy leaves every person's data in place.

**A Mac that already has a personal copy.** The package does not take a personal copy over. With an
app at `/Applications/LoonInspect.app` and no receipt, its check refuses with exit 65: *Unmanaged
copy at /Applications/LoonInspect.app. Quit and move it aside before installing. User data can stay
in place.* (**Ran.**) So first ask the copy's owner to save, quit and move the app aside, and leave
their Library and login Keychain as they are
([`macos/mgmt/README.md`](../macos/mgmt/README.md#installation-and-update), step 1). Do not change
the ownership of a personal copy to make it pass. Opening the managed copy afterwards as that
person, and finding their connections and history as before, is the same README's step 4 and is
**Not walked.**

## Which Macs

From 1.7.0 the app supports Apple silicon Macs on macOS 26 or 27
([`macos-app.md`](macos-app.md#which-macs-it-runs-on)). The managed tools are stricter than the
app. The app sets only an oldest macOS. The check that a policy and the package both make with
`looninspect-mgmt` refuses every release other than 26 and 27 with exit 69: *Unsupported macOS
release. Scope this package to Apple silicon Macs on macOS 26 or 27.* (**Ran**, against a stand-in
that reports another release.) Both tools are built for Apple
silicon and macOS 26.0 or later (`-target arm64-apple-macosx26.0` in
`macos/scripts/build-mgmt-pkg.sh`). What Installer reports on an Intel Mac, or on an older macOS
where the tools may not start at all, was not tried.

Use the group below to identify supported Macs. A minimum version alone would include macOS 28
and later releases, which the package refuses. Within this group, select the Macs IT intends to
manage. Keep that selection independent of the installed build.

**A Smart Computer Group** (*not tried in Jamf Pro*):

| | Criteria | Operator | Value |
| --- | --- | --- | --- |
| | Operating System Version | matches regex | `^2[67]\..*$` |
| and | Architecture Type | is | `arm64` |

Where each part comes from:

- **Operating System Version** and **Architecture Type** are criteria that Jamf lists under its
  [Operating System][jamf-os] and [Hardware][jamf-hardware] categories.
- **matches regex** and **is** are on Jamf's [Criteria Operators][jamf-operators] page. That page
  also says Jamf Pro shows only the operators that apply to the criterion chosen. Whether it offers
  *matches regex* for Operating System Version was *not tried in Jamf Pro*. The page's own example,
  for computer names that begin `LAB-`, is built the way the expression here is.
- **`arm64`** is what Jamf Pro 11.31.1 returned as `processorArchitecture` for an Apple silicon
  Mac, in the inventory this repository keeps as a test fixture
  (`backend/tests/fixtures/jamf/computer_inventory_detail_real.json`). The same inventory writes
  that Mac's macOS version as `27.0`. Whether the two criteria compare against those same strings
  was *not tried in Jamf Pro*.
- **The expression.** Jamf's pages do not say which regular-expression rules Jamf Pro applies, or
  whether an expression has to match the whole value or any part of it
  ([Using Regex with Smart Groups and Advanced Searches][jamf-regex] says only where to choose the
  operator). `^2[67]\..*$` uses nothing beyond an anchor at each end, a set, an escaped dot and
  `.*`, and it selects the same strings read either way. It was run over the list below as a match
  on any part of the value (`grep -E`, Python, Perl) and as a match on the whole value (`grep -Ex`,
  Python), with one result (**Ran**):

| Version string | Result |
| --- | --- |
| `26.0`, `26.1`, `26.3.1`, `26.10`, `27.0`, `27.3`, `27.3.1` | selected |
| `25.7.2`, `28.0` | left out |
| `2.6`, `2.7.1`, `2.67`, `126.1`, `127.1`, `226.0`, `260.1`, `15.26.1`, `13.27` | left out |
| `26`, `27` (no dot) | left out |

The `^` keeps out `126.1` and `15.26.1`, which contain `26.`, and the dot after the two digits
keeps out `260.1`. If your Jamf Pro does not offer *matches regex* here, build the group from
operators it does offer, and check its membership against this list before scoping anything to it.

A Mac that upgrades to macOS 28 leaves the group and keeps the app it has. Upgrading a Mac from
macOS 26 to 27 with LoonInspect installed is **Not walked.**

## The profile

To keep updates with IT, deploy
[`macos/profiles/LoonInspect-UpdateAuthority-MDM.mobileconfig`](../macos/profiles/LoonInspect-UpdateAuthority-MDM.mobileconfig)
to the [Macs IT manages](#which-macs), with your organization's name in `PayloadOrganization`
and a new value from `uuidgen` in each `PayloadUUID`. Keep the profile in scope after a successful
install. Only the [install policy](#deferral-and-retry) needs a group that changes with the build.
[`macos-app.md`](macos-app.md#updates-managed-by-an-organization) has what the app does while the
profile is installed, how to upload it in Jamf Pro, and four checks to make on a Mac.

The package's receipt already stops a managed copy updating itself. The profile adds three things:

- The app's daily check asks LoonSec's update service nothing.
- **Check for Updates…** and **Settings › Support › Updates** say that the organization installs
  updates, and name no download.
- A personal copy of 1.7.0 or later on the same Mac stops updating itself too. A receipt cannot do
  that, and an earlier version ignores the profile.

`macos/tests/test_shell_reliability.py` checks the sample's shape and that the app's reader takes it
as managing updates. Installing it with Jamf Pro, and what an open app does when Jamf Pro installs
or removes it, are **Not walked.**

## The package

**Not yet available.** LoonInspect's releases carry a disk image and a ZIP, and no package. Where a
signed package will come from, and whose signature it will carry, are open
([#1117](https://github.com/LoonSecIO/LoonInspect/issues/1117),
[#1114](https://github.com/LoonSecIO/LoonInspect/issues/1114)).

What `main` builds, read from `macos/scripts/build-mgmt-pkg.sh` (**Not walked**: its test,
`macos/tests/test_mgmt_pkg_build.py`, runs it with stand-in tools, and no package was built here):

| | |
| --- | --- |
| File | `LoonInspect-<build>-arm64.pkg`, with `LoonInspect-<build>-arm64.pkg.sha256` beside it |
| Receipt | `io.loonsec.looninspect.managed`, whose version is the build |
| Installs | `/Applications/LoonInspect.app`, the same signed app as the disk image's |
| | `/Library/LoonInspect/bin/looninspect-mgmt`, which checks and removes the installation |
| | `/Library/LoonInspect/bin/looninspectctl`, which answers inventory's questions |
| Owner | `root`, for all three |
| Leaves alone | Every person's data. It opens nothing and installs no service that stays running. |

`<build>` is the app's build number, three numbers with dots. This page's examples use
`10701.140.1`. It is what `looninspectctl build` prints and what the receipt records. The release
number, such as `1.7.1`, is what `looninspectctl version` prints.

**Checking a package file** before uploading it to Jamf Pro. The first three are the checks the
build script makes on a release package, and the fourth reads the checksum file it writes. There is
no LoonInspect package to run them on: **Not walked.**

```sh
pkgutil --check-signature LoonInspect-10701.140.1-arm64.pkg
xcrun stapler validate LoonInspect-10701.140.1-arm64.pkg
spctl --assess --type install --verbose=2 LoonInspect-10701.140.1-arm64.pkg
shasum -a 256 -c LoonInspect-10701.140.1-arm64.pkg.sha256
```

**A test package, for a lab only.** `macos/scripts/build-mgmt-pkg.sh --test` builds
`LoonInspect-<build>-arm64-TEST-UNSIGNED.pkg` from an app signed with a Developer ID Application
identity, and refuses an ad-hoc build of the app. The app and both tools inside are signed. The
installer itself is not, so the first three checks above refuse it. An unsigned package made for
this page, with nothing of LoonInspect's in it, got *Status: no signature* from the first, an error
from the second and *rejected* from the third, and its checksum passed. The build command itself
was not run for this page. Keep a test package off every Mac that holds real data.

## The policy

One policy installs LoonInspect or updates it (*not tried in Jamf Pro*):

| Payload | Setting |
| --- | --- |
| General | A trigger and an execution frequency ([Deferral and retry](#deferral-and-retry)) |
| Scripts | [`macos/mgmt/jamf-policy-prepare.sh`](../macos/mgmt/jamf-policy-prepare.sh), set to run before the policy's other tasks |
| Packages | The package, with **Install Cached** after a policy that caches it, or with **Install** |
| Scripts | [`macos/mgmt/jamf-policy-verify.sh`](../macos/mgmt/jamf-policy-verify.sh), priority **After**, parameter 4 the build the policy installs |
| Maintenance | Update Inventory |
| Scope | A separate [install group](#deferral-and-retry) for this build, with [exclusions for removal and rollback](#going-back-removal-and-reinstalling) |

Jamf's [Policy Payload Reference][jamf-payloads] lists these payloads. Its Scripts payload sets when
a script runs in relation to the policy's other tasks and takes values for the script's parameters.
[Scripts][jamf-scripts] gives **After** as the priority for a script that must follow another task.
The label for the opposite setting is not on the pages read. Scripts added to one policy run in the
alphanumeric order of their names ([Running Scripts Using a Policy][jamf-run-scripts]), and these
two names sort in the order they are meant to run. Jamf's pages do not say which account runs a
policy's script: *not tried in Jamf Pro*. `looninspect-mgmt` needs `root` for everything but
`status` and `verify`.

`macos/tests/test_jamf_policy_examples.py` runs both scripts in `/bin/sh` and in `/bin/dash`
against the stand-ins, and holds the tables below to what those runs print.

### Staging

[Package Deployment][jamf-packages] gives a package in a policy one of four actions. **Cache**
downloads the package to the Mac without installing it, and **Install Cached** installs a package
cached earlier. So a first policy with **Cache** stages the file ahead of time, and the policy above
uses **Install Cached**. With **Install**, the one policy downloads and installs. Where Jamf Pro
keeps a cached package, and what it does with one whose installation was refused, are not on the
pages read: *not tried in Jamf Pro*.

### The preparation check

`jamf-policy-prepare.sh` runs the installed tool's `prepare-update` and gives the policy's log the
tool's own words and exit status (**Ran**):

| The Mac | The script prints | Exit |
| --- | --- | --- |
| Management tool missing or not executable | `No LoonInspect management tool at /Library/LoonInspect/bin/looninspect-mgmt: nothing to prepare.` | 0 |
| Ready | `ready` | 0 |
| LoonInspect is open in some login session | `looninspect-mgmt: LoonInspect or a bundled service is running. Save work and quit in every session, then retry.` | 75 |
| Another installation or removal is under way | `looninspect-mgmt: Maintenance already in progress. Retry after the installer finishes.` | 75 |
| Neither macOS 26 nor 27 | `looninspect-mgmt: Unsupported macOS release. Scope this package to Apple silicon Macs on macOS 26 or 27.` | 69 |

Run by an account other than `root`, the tool answers exit 77: *This action requires IT deployment
privileges. Run through the managed policy.* (**Ran**, the tool alone.)

What this check is not:

- **It asks nobody to quit.** `prepare-update` and `preflight` are one check. It reserves nothing,
  downloads nothing and quits nothing. Asking people to save and quit is **Not yet available**
  ([#1116](https://github.com/LoonSecIO/LoonInspect/issues/1116)), so people quit by hand. Closing
  the window is not quitting.
- **It knows nothing of the package.** The tool already on the Mac answers. It cannot say that the
  package about to be installed is an older build.
- **It is a snapshot.** A person can open LoonInspect a second later.

For all three reasons the package makes the check again itself, and only that check decides.

Jamf's pages do not say whether a policy goes on to its package after a script exits other than 0,
or how it records such a run: *not tried in Jamf Pro*. The example does not depend on the answer.
If the policy stops, check its log for the reason. If it continues, the package checks again
before replacing anything. A condition such as an open app may have changed in the meantime.

### The package's own check

What the check answers: **Ran**. Through Installer: **Not walked.**

1. The package's preinstall script reserves maintenance by making the folder
   `/private/var/run/io.loonsec.looninspect.maintenance`. If the folder is already there it exits
   75: *Cannot reserve maintenance. Check for another installer or an interrupted install before
   retrying.* One [left behind](#when-a-step-refuses) more than 30 minutes ago is released first.
2. It makes the preparation check, and one more that only the package can make. It refuses to go
   over a newer build with exit 65: *The installed build is newer. Select a newer LoonInspect PKG.*
   On any refusal it releases the reservation and nothing is replaced.
3. While the reservation stands, LoonInspect refuses to open and says *LoonInspect cannot open
   during maintenance*. It opens past one left behind for 30 minutes.
4. The postinstall script checks ownership, permissions, code signatures, identifiers and signing
   team for the app and both tools. It compares only the app's `CFBundleVersion` with the package
   build, then releases the reservation. If the reservation was by then 30 minutes old and LoonInspect
   is open, it exits 75 with the files in place: *LoonInspect was opened while they were being
   replaced.* Install the same package again.

Installer may report a script's refusal under an exit code of its own. §53, step 3, has an
administrator look in `/var/log/install.log` for the package's identifier.

### Deferral and retry

Exit 75 means *not now*: someone has LoonInspect open, or another installation holds the
reservation. Nothing of LoonInspect's schedules the next try. That is the policy's execution
frequency, and [Execution Frequency for Policies][jamf-frequency] describes these:

- **Once every day** runs the policy when the Mac has submitted no policy log to Jamf Pro in the
  past 24 hours.
- **Ongoing** runs it each time the trigger takes place. Jamf warns that with a recurring check-in
  trigger that is every check-in, which can slow the server and the Mac.
- **Once per computer** runs it once. With *Automatically re-run policy on failure* it can retry up
  to ten times after a failure. A Mac with a log entry for the policy does not run it again until
  that log is flushed.

For this example, create a separate Smart Computer Group for the install policy (*not tried in
Jamf Pro*). Include only [managed Macs](#which-macs) selected for this rollout whose
[**LoonInspect build**](#inventory) *is not* the target build. A Mac that defers stays in the
group. The trigger and frequency still determine when the policy can run again. We did not
test which refusals Jamf Pro counts as failures.

After a successful install, refresh inventory. Check that the Mac leaves the install group and
keeps the [update profile](#the-profile). A different build can also be newer than the target.
Check unexpected values before retrying. For a planned downgrade or uninstall,
[exclude the Mac first](#going-back-removal-and-reinstalling).

### Verification

`jamf-policy-verify.sh` runs after the package. Parameter 4 is the build the policy installs.
[Scripts][jamf-scripts] describes labelled parameters and shows the first as `$4`. What Jamf Pro
passes as `$1` to `$3` is not on the pages read, and the script reads none of them. It exits 0 only
when parameter 4 matches both the receipt version reported by `looninspect-mgmt verify` and the
app's `CFBundleVersion` read by `looninspectctl build`. The management tool also checks the
installed files and compares the receipt with the app's build and its own compiled-in build
(**Ran**).

| The Mac | The script prints | Exit |
| --- | --- | --- |
| All three agree | `verified 10701.140.1` | 0 |
| Parameter 4 is empty or missing | `Not verified: set parameter 4 to the build this policy installs.` | 64 |
| A tool is missing or cannot be run | `Not verified: /Library/LoonInspect/bin/looninspectctl is not installed.` | 1 |
| The app's build is not the receipt's | `Not verified: looninspect-mgmt verify exited 65: looninspect-mgmt: App build differs from the package. Check the receipt and any pending self-update before retrying.` | 65 |
| The app cannot be read | `Not verified: looninspectctl build answered 'unknown' and exited 3.` | 3 |
| The earlier build is still there | `Not verified: this policy installs build 10800.1.1, looninspect-mgmt verify answered 'installed 10701.140.1' and looninspectctl build answered '10701.140.1'.` | 1 |

Parameter 4 is what tells the last row from the first. After a refused installation the earlier
build is whole and consistent, and would pass any check that did not know which build was meant.

On a managed Mac, two more readings stand beside the script and are **Not walked**:
`pkgutil --pkg-info io.loonsec.looninspect.managed` shows the receipt and its version, and
[`macos/mgmt/README.md`](../macos/mgmt/README.md#installation-and-update), step 4, has a person
open the app as a standard user and look at their connections, history and collection.

### Reading a run

The policy's log lists each computer that ran it, with the time, a status and the actions logged,
and Jamf Pro cuts a log's output off at 25 KB
([Viewing and Flushing Logs for a Policy][jamf-logs]). Each script prints one line, and
the preparation check a second one when it releases a reservation. The
Maintenance payload's inventory update ([Policy Payload Reference][jamf-payloads]) has the Mac's
attributes read again once the policy has run.

## Inventory

`looninspectctl` answers six questions and changes nothing. Each is one extension attribute: a copy
of [`macos/mgmt/jamf-ea.sh`](../macos/mgmt/jamf-ea.sh) with its `query=` line changed.

Jamf Pro runs an attribute's script each time the Mac submits inventory and stores the text between
`<result>` and `</result>`. A script that prints no such tag stores a blank value
([Extension Attribute Input Types][jamf-ea-input]). An attribute's data type is string, integer or
date, and an attribute can be a criterion in a smart group
([Computer Extension Attributes][jamf-ea]).

| Attribute (a suggested name) | `query=` | Data type | Values |
| --- | --- | --- | --- |
| LoonInspect version | `version` | String | The release number, such as `1.7.1`, or `unknown` |
| LoonInspect build | `build` | String | The build, such as `10701.140.1`, or `unknown` |
| LoonInspect running | `running` | String | `true`, `false`, `unknown` |
| LoonInspect collection | `busy` | String | `idle`, `busy`, `stopped`, `unknown` |
| LoonInspect device sweep | `device-sweep` | String | `true`, `false`, `unknown` |
| LoonInspect catalog refresh | `catalog-refresh` | String | `true`, `false`, `unknown` |

Every attribute can also read `unavailable`. The template returns it if
`/Library/LoonInspect/bin/looninspectctl` is missing, cannot run or exits with an error.
This is expected on a Mac with only a personal copy. The value alone cannot confirm removal.
What the tool and the template answer: **Ran.**
Collected by Jamf Pro, and which account runs an attribute's script: *not tried in Jamf Pro*.

Three rules:

1. **Inventory runs `looninspectctl` and nothing else of LoonInspect's.** Never point an attribute
   at a tool inside a person's app, and never have one read a person's LoonInspect data.
2. **A stored value authorizes nothing.** It is as old as the Mac's last inventory, and `idle` or
   `false` can be untrue a second later. Collection activity alone cannot authorize replacing the
   app. Only the package's own check, when it installs, decides.
3. **`unknown` is an answer.** The app did not answer inside the tool's two-second budget, or the
   installed app could not be read. With `--ea` the tool exits 0 for every answer, `unknown`
   included.

**Whether a Mac's copy is managed: not built.** There is no attribute for it, for three reasons.
Inventory runs only `looninspectctl`, which has no such query. A script that worked the answer out
would repeat, in shell, the rule the app itself reads, and the two could drift apart. And nothing
here was run on a Mac that has the package or the profile. An administrator can read two files by
hand, changing nothing, as [`macos-app.md`](macos-app.md#updates-managed-by-an-organization) does
under *Checking a Mac*:

- `/var/db/receipts/io.loonsec.looninspect.managed.plist` is the package's receipt.
  `pkgutil --pkg-info io.loonsec.looninspect.managed` reads it.
- `/Library/Managed Preferences/io.loonsec.looninspect.plist` holds what a profile scoped to the
  computer sets. `defaults read "/Library/Managed Preferences/io.loonsec.looninspect"` prints
  `UpdateAuthority = MDM;`.

The files say what is installed. What an open app decided is in its `shell.log`. Both readings are
**Not walked.**

## When a step refuses

Each tool prints one sentence and an exit status.
[`troubleshooting.md`](troubleshooting.md#mac-mgmt) §53 has the step-through for each.

| Exit | What it means | §53 |
| --- | --- | --- |
| 3 | `looninspect-mgmt status` or `verify`: `absent`, no managed copy. `looninspectctl`: `unknown`. | steps 1 and 2 |
| 64 | A command was written wrong, or the verify script's parameter 4 is not set. | step 2 |
| 65 | The installation is not what its receipt says, a personal copy is in the way, or the package is older than what is installed. | step 4 |
| 69 | Not macOS 26 or 27. Correct the scope. | step 2 |
| 74 | A file could not be read or removed, or the reservation did not clear. | step 5 |
| 75 | Not now: LoonInspect is open, or another installation is under way. | step 3 |
| 77 | Not run as `root`. | step 2 |

**A reservation left behind.** An installation interrupted between the package's two scripts leaves
the reservation folder. For 30 minutes, counted while the Mac is awake, LoonInspect refuses to open
and `prepare-update` answers 75:
*Maintenance already in progress. Retry after the installer finishes.* From then on the policy's
next run clears it by itself: `prepare-update`, or the package's own check, releases the
reservation once LoonInspect is closed in every session, with this line in the log:

`looninspect-mgmt: Released the maintenance reservation of an installation that did not finish. Check /var/log/install.log for that one.`

People can open LoonInspect again after the same 30 minutes, if the interruption left the app whole.
macOS writes the receipt last, so such a Mac can have the new app under the earlier receipt. `verify`
then answers 65, and installing the same package again repairs it if the app is whole (§53, step 4,
if it is not). **LoonInspect build** already
reads the new build there, so the Mac leaves the install group unrepaired: find it by its failed
policy run, not by the group. What the tools do: **Ran**, on fixtures. An installation interrupted
on a real Mac: **Not walked.**

## Going back, removal and reinstalling

**Before removal or rollback**, add the Mac to **Scope › Exclusions** on every policy that
could reinstall the build ([Adding Exclusions][jamf-exclusions], *not tried in Jamf Pro*).
Include **Install Cached** and any [Maintenance payload][jamf-payloads] that installs all
cached packages. Save the changes and confirm the exclusions before uninstalling.

Keep the exclusions until you intend to deploy that build again. At the next inventory, both
`unavailable` after removal and an older build after rollback match the install group's *is not*
rule. The Mac can rejoin the group while remaining excluded from the policy.

**Going back a version.** First check [database compatibility](macos-app.md#updates) under
*Stepping back*. Removal leaves the database in place. An app older than the release the
database records refuses to start ([`troubleshooting.md`](troubleshooting.md) §25, step 5).
The package refuses to install over a newer build. Remove the managed copy, take the Mac out
of any removal policy, then install the older package. [Verify](#verification) against the
older build and refresh inventory. Confirm the Mac remains excluded from the newer build's
policy. **Not walked** for a managed copy.

**Removal.** `looninspect-mgmt uninstall --dry-run` lists what would be removed and changes
nothing. `looninspect-mgmt uninstall` removes the app, both tools and the receipt, and prints
`removed`. Both need `root`, and both refuse with exit 75 while LoonInspect is open. Every person's
accounts, database, Keychain items, preferences, logs and exports stay. (**Ran** against the
stand-ins. On a managed Mac: **Not walked.**)

- In Jamf Pro, removal is a policy whose script runs `/Library/LoonInspect/bin/looninspect-mgmt
  uninstall`. This page has no example script for it. The package action **Uninstall** is not the
  way: [Package Deployment][jamf-packages] says it works only for packages indexed with Jamf Admin,
  which Jamf removed in Jamf Pro 11.7.
- After removal, confirm the receipt, the app and both tools are gone. Refresh inventory and
  check that the attributes read `unavailable` and the Mac remains excluded from install policies.
  Review the profile separately if IT will no longer manage updates on this Mac.
- Never run **LoonInspect-Uninstall** through Jamf Pro. It is the interactive reset that
  permanently deletes one person's data
  ([Clean uninstall and reinstall](macos-app.md#clean-uninstall-and-reinstall)).

**Reinstalling.** Take the Mac out of any removal policy first. Restore install scope only for
the intended build. Install it, [verify the build](#verification) and refresh inventory.
Each person's data stays in place. **Not walked.**

## Not yet available, and not validated

- A signed package to download, and the identity it is signed with
  ([#1117](https://github.com/LoonSecIO/LoonInspect/issues/1117),
  [#1114](https://github.com/LoonSecIO/LoonInspect/issues/1114)).
- Asking people to save and quit, the app's confirmation that it has shut down, and installation
  with several people logged in
  ([#1116](https://github.com/LoonSecIO/LoonInspect/issues/1116)).
- An attribute, or a `looninspectctl` query, for whether a Mac's copy is managed
  ([#1168](https://github.com/LoonSecIO/LoonInspect/issues/1168)).
- The walk on both macOS releases that
  [`macos/mgmt/README.md`](../macos/mgmt/README.md#validation-still-required) lists: a clean
  install with no login, a standard-user upgrade, deferred retries with another session active, an
  interrupted replacement, a verified receipt and build, removal and reinstall, the profile
  deployed and removed.
- Self Service, the tested versions of LoonInspect, macOS and Jamf Pro, and a receipt from a real
  installation ([#1129](https://github.com/LoonSecIO/LoonInspect/issues/1129)).
- Everything on this page marked *not tried in Jamf Pro*.

[jamf-ea]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Computer_Extension_Attributes
[jamf-ea-input]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Extension_Attribute_Input_Types_macOS
[jamf-exclusions]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Adding_Exclusions
[jamf-frequency]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Execution_Frequency_for_Policies
[jamf-hardware]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Hardware_Category_macOS
[jamf-logs]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Viewing_and_Flushing_Logs_for_a_Policy
[jamf-operators]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-11.35.0/Criteria-Operators
[jamf-os]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Operating_System_Category
[jamf-packages]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Package_Deployment
[jamf-payloads]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Policy_Payload_Reference
[jamf-regex]: https://learn.jamf.com/r/en-US/technical-articles/Using_Regex_with_Smart_Groups_and_Advanced_Searches
[jamf-run-scripts]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Running_Scripts_Using_a_Policy
[jamf-scripts]: https://learn.jamf.com/r/en-US/jamf-pro-documentation-current/Scripts
