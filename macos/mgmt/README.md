# Managed Mac deployment

Development candidate for [#1126](https://github.com/LoonSecIO/LoonInspect/issues/1126).
Keep it out of production policies. The standard release workflow still publishes the DMG and ZIP.
The managed package requires Apple silicon on macOS 26 or 27. Personal installations keep their
existing update and reset paths.

## Build and inspect

Build the signed app with [build-app.sh](../README.md#build-and-run). Run
`macos/scripts/build-mgmt-pkg.sh --test` to create a local `*-TEST-UNSIGNED.pkg` and its
SHA-256 file under `macos/build/`. The app and both executables are signed. The test installer
itself is unsigned. The build expands the PKG and checks receipt information, permissions,
installer scripts, team and code identities without installing anything.

The separate `--release` path requires the stapled app from the same clean commit,
`EXPECTED_TEAM_ID`, `INSTALLER_IDENTITY` (matching Developer ID Installer),
`NOTARY_PROFILE` and the matching Developer ID Application identity. It signs, submits,
staples and assesses the package. Confirm the organization identity (#1114) and complete
the installation checks below before adding it to the release workflow (#1117).

## Installation and update

The PKG installs the same signed application at `/Applications/LoonInspect.app`. It also installs
`looninspectctl` and `looninspect-mgmt` in `/Library/LoonInspect/bin`, owned by root. The
receipt is `io.loonsec.looninspect.managed` with the app's numeric CFBundleVersion. The
installer never launches the workspace. Users open it normally after deployment.

For a Jamf test policy or Self Service installation, scope to the two supported macOS releases.
[The Jamf deployment page](../../docs/macos-jamf-deployment.md#which-macs) has a group that names
them, an example policy, and what has been run where.

1. Check for an existing personal installation. Ask its owner to save, quit and move the
   personal bundle aside. Keep the user's Library and login Keychain intact.
2. Cache the verified organization PKG through MDM. Verify its signature, ticket and checksum.
   For an upgrade, run the installed `looninspect-mgmt prepare-update` under the management
   account. On exit 75, ask users to quit and retry on the next check-in. No command forces a quit.
3. Use the MDM package install action. The PKG independently reserves maintenance, checks the
   installed build and looks for running processes across sessions. New launches of this build
   wait for maintenance to finish by refusing to start. The postinstall check verifies the
   identities and signatures of the app and both tools. It checks the app's build against
   the package build before releasing the reservation, and that nobody opened the app past a
   reservation taken for one left behind (exit 75: install again).
4. After Installer completes, run `looninspect-mgmt verify` and compare `looninspectctl build`
   with the expected receipt version. Reopen as a standard user and check existing connections,
   history and collection. See [troubleshooting §53](../../docs/troubleshooting.md#mac-mgmt).

A preparation check is a snapshot. Only the installer performs the final check. The current
candidate requires users to quit manually. The coordinated save/defer prompt, positive
shutdown acknowledgement and multi-session validation remain in #1116.

An installation that ends between the package's scripts leaves its reservation, and may leave the
new files under the earlier receipt, which macOS writes last. For 30 minutes with the Mac awake the
reservation holds as if the installation were still running. After that the next `prepare-update`, installation or
removal releases it once nothing of LoonInspect runs, and the app opens past it if its own signature
is whole. Installing the same package again repairs the receipt, if the app is whole. A restart also
releases the reservation. This has run on fixtures only: an installation interrupted on a real Mac is still owed
([below](#validation-still-required)).

To keep updates with IT, deploy
[LoonInspect-UpdateAuthority-MDM.mobileconfig](../profiles/LoonInspect-UpdateAuthority-MDM.mobileconfig)
(new `PayloadUUID`s and your organization's name) to the Macs whose updates IT manages.
Keep the profile in scope when a Mac leaves the
[install group](../../docs/macos-jamf-deployment.md#deferral-and-retry) after an update.
[Updates managed by an organization](../../docs/macos-app.md#updates-managed-by-an-organization)
has the checks. The app has read the profile since 1.7.0 (#1149): it starts no updater, and its
menu and Settings page say that the organization installs updates. The PKG's receipt alone already
stops the app updating itself. The profile also turns off the daily update check and covers a
personal copy of 1.7.0 or later on the same Mac. Deploying the profile with Jamf and removing it
are still to be walked ([Validation still required](#validation-still-required)).

## Command contract

| looninspect-mgmt | Successful result |
| --- | --- |
| `status`, `verify` | Check receipt, app identity and build, ownership and helper signatures. Print `installed <build>`, or `absent` with exit 3 when absent. |
| `preflight`, `prepare-update` | Print `ready` after checks. Neither command reserves, downloads or installs anything. `prepare-update` releases a reservation left more than 30 minutes ago, and says so on standard error. |
| `uninstall --dry-run` | List managed payload and receipt removal without making changes. |
| `uninstall` | Remove verified managed payload and receipt. Print `removed` or `absent`. |

Only status, verify and help are available to ordinary users. Success exits 0. Invalid arguments
exit 64, inconsistent installation 65, unsupported system 69, I/O failure 74, deferral 75 and
insufficient access 77. Installer may wrap a script failure in its own exit code. See its log.
An absent helper after successful removal is expected. Check the receipt and payload paths
before marking removal complete. No resident service is installed.

Before removal or rollback, [exclude the Mac from install policies](../../docs/macos-jamf-deployment.md#going-back-removal-and-reinstalling)
so the next inventory update cannot put it back in scope for the build you removed.
Take it out of any removal policy before installing again.

Managed uninstall leaves personal copies, local accounts, database files, Keychain items,
preferences, logs and exports in place. It removes the managed directories only if empty.

Managed uninstall removes the app through the folder it verified. It opens
`/Applications/LoonInspect.app` once and removes each entry relative to the folder that holds it,
so a link inside the app is removed as a link and what the link names stays. If that path names
anything other than the verified folder when removal starts, nothing is removed and the tool exits 65.
If the folder moves while its files are being removed, the tool stops with exit 74 and removes
nothing outside the app. The emptied folder stays wherever it was moved.
Reinstall to reopen the same instance. The separate interactive
`LoonInspect-Uninstall` permanently resets one user's data. Never run that helper through MDM.

## Inventory

Use [jamf-ea.sh](jamf-ea.sh) as a template for each query once the managed package is verified.
It returns `unavailable` if the tool is absent, cannot run or exits with an error.
There is no fallback to a personal bundle.
[jamf-policy-prepare.sh](jamf-policy-prepare.sh) and [jamf-policy-verify.sh](jamf-policy-verify.sh)
are a policy's two scripts, before and after the PKG.
[The Jamf deployment page](../../docs/macos-jamf-deployment.md#inventory) has each attribute's name,
data type and values, and the policy.

- `version` and `build` read the installed app even when closed. `--version` identifies the CLI.
- `running`, `device-sweep` and `catalog-refresh` give booleans. A closed window can still be running.
- `busy` gives `idle` (0), `busy` (1), `stopped` (2) or `unknown` (3). A session that cannot
  answer within the two-second collection query budget can make the result unknown.
  Collection activity alone cannot authorize replacement.
- Use one optional `--ea` or `--json` before or after the query. Jamf XML exits 0 for a valid
  answer. JSON keeps plain exit codes and uses null for missing readings except `busy`.
  Invalid syntax exits 64, JSON encoding failure 70 and access denied 77 outside EA mode.

## Validation still required

On both supported releases exercise a clean install with no login, a standard-user upgrade,
deferred retries with another session active, interrupted replacement, verified receipt and
build, removal and reinstall with synthetic data. Verify both the deployed profile and profile
removal. Use `UPDATE_CHECK=false` for disposable test sessions.
