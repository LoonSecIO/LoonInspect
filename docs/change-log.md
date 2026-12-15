# The change log: which changes an admin hears about

**Status: v0 (2026-08-22, #61).** The observation ledger (`docs/jamf-observations.md`)
records every contract field on every observation. This document fixes the layer above
it: which *changes* between two observations become change-log rows and `device.change`
events, at what level, and how an admin overrides or selects. Code:
`backend/app/changes/policy.py` (defaults as data), `backend/app/changes/diff.py` (the
engine), `backend/app/changes/derive.py` (derivation at the write), API under
`/api/changes`, UI at Devices → Changes and Settings → Change tracking.

The policy is **derived and soft** in the sense the ledger doc uses: nothing here
changes what is stored. A field an admin turns on later can be replayed from the spans.
That is what makes opinionated defaults safe.

---

## 1. Reasoning from the record

The defaults were reasoned from a real Jamf Pro 11.31.1 inventory of an M4 Mac mini
(`backend/tests/fixtures/jamf/computer_inventory_detail_real.json`), section by section.
The shape of the record decided five things:

1. **Apple system apps collapse into the OS update.** 64 of the record's 83 applications
   live under `/System/Applications` and bump versions with every macOS update. Logged
   individually, one update is sixty events per device. By default their version bumps
   are counted onto the OS version change (`details.systemAppsUpdated`); an admin who
   wants them individually flips one switch.
2. **Security posture is low-volume and high-signal.** `security.*`,
   `diskEncryption.*`, OS version/build, directory binding, FileVault, and management
   state (managed, supervised, UAMDM, DDM, ADE, enrollment method, management id) change
   rarely and always matter. They are `high`.
3. **Asset and procurement metadata is admin-driven, not device state.** Purchasing,
   asset tag, barcodes, distribution point, position/phone/room. They are `low` — off
   by default, one click away.
4. **Some real fields change fleet-wide for reasons unrelated to the device.** XProtect
   version (weekly, from Apple), Jamf binary version (every Jamf release), boot ROM (every
   OS update), the alternate MAC (docks), pending software updates (appear when Apple
   releases). `low`; most are better served by a fleet-level finding than by per-device
   events.
5. **A deleted object's per-device rows collapse under it** (#182, the same shape as 1).
   Deleting one smart group removes it from every member at once — 40,000 removal rows on a
   40,000-device fleet, every one of them one admin click's echo rather than a change on that
   Mac. They are graded `low`, so the default preset does not record them at all: no
   `changes.notable_24h`, no fan-out, and **one run-log line per departed object** instead,
   naming it and what it cost. A deleted extension-attribute definition goes the same way;
   *Everything* records both from the next sweep on, at level `low`.

Entries (the list sections) follow the same logic with identities: an application is
(name, bundleId, path) so a version bump is one `updated`, not a removal and an
addition; a local account is (uid, username) so an admin flag flip is an `updated`
naming the field; a group membership is the group id (its name is a label); a profile is
its identifier; a certificate is its fingerprint; an extension attribute is its
definition id.

---

## 2. The level decides the default

| Level | Meaning | Default |
| --- | --- | --- |
| `high` | Security posture, privileged accounts, management state, hardware identity, smart-group criteria | on |
| `normal` | Inventory: applications, profiles, groups, EAs, user assignment, OS details | on |
| `low` | Cosmetic, asset metadata, fleet-wide noise | off |

The **preset** is a minimum level: *High only*, *High + normal* (default), *Everything*.
Every field and entry kind can then be flipped individually. Overrides are stored
**sparse** — a diff from the defaults, per tenant (`change_policies.overrides`) — so a
row the admin never touched follows future defaults when the policy version moves, and
an explicit choice persists. The UI shows the level, the reason, whether the row is at
its default, and lets an admin reset to defaults.

Two more knobs: **muted smart groups** (joining/leaving is not logged — for groups that
churn by design, like "out of check-in compliance") and **muted extension attributes**
(value changes not logged; the collection-level quarantine goes further and keeps them
out of the ledger entirely).

---

## 3. What the engine does

For each span boundary the ledger reports (`changed`), the derivation loads, for each
section that moved, the contents of the **last earlier read of that section** by digest,
and diffs:

- scalar sections leaf by leaf on the canonical documents (dotted paths; lists such as
  FileVault users or group criteria are compared whole), producing `changed` rows with
  `old`/`new`. An EA or standalone script edit records a high-level “script changed” row without values.
- list sections as entry sets, then pairs removed/added entries by the kind's identity so
  a change within an entry is one `updated` naming `changedFields`;

then applies the policy and writes one `device_changes` row and one `device.change`
outbox event per kept change, in the same transaction as the device's state tables.

**The last read, not the last span.** The last read of a section is usually the previous
span. It is not when a narrower read came between: a Webhook collection set to
applications only, or a sweep collection of two sections, opens a span that holds only what
it read ([`jamf-webhooks.md`](jamf-webhooks.md) §8). The next full sweep then compares
security, local accounts, the OS and the rest with the read before the narrow one, so SIP
turned off between two full sweeps is logged whether or not a webhook landed between them,
and the row's `previousSpanID` names the read the old value came from. The walk back is one
statement per Mac, only for a Mac whose previous span lacks a section, and it looks at most
64 spans further back: a section last read before that, or never, is a first read — a
baseline, with no rows, exactly as a Mac's first span is.

**A quarantine difference is a narrower read.** When two reads quarantine different
extension attributes — the Webhook collection leaves one out and the sweep does not, or the
reverse — an EA a read leaves out counts as unread by that read, the same rule one grain
finer. It is not logged as removed when the webhook skips it, nor as added when the sweep
reads it again: the sweep compares it with the last read that admitted it, found by the same
walk. A change made while a recon webhook between every pair of sweeps hides the EA is
logged once, as updated, by the sweep after it, and its `previousSpanID` names the sweep
the old value came from. An EA no read within that reach admitted is a first read.

Two judgements need more than one section and live in the derivation rather than the
engine: the system-app collapse above, and **three-cause membership** — a group joined or
left carries `criteriaChanged`: whether the group's own definition span moved since this
device was last observed (criteria moved) or not (device drifted). Jamf cannot say; the
ledger keeps both histories. The third cause is the group itself: with an open `subject_departures`
row ([`jamf-observations.md`](jamf-observations.md) §8) it was deleted, and the row says
`objectDeparted: true`, `departedAt` and `criteriaChanged: null` — the question refused rather than
answered wrongly. Asked first, because a deleted group's definition span is never closed and the
two-cause question would report *device drifted* on every member of a group that no longer exists.
A deleted extension-attribute definition's rows carry the two keys and no `criteriaChanged`.

**The fleet-level event is not minted here.** What a SIEM receives when an *object* is gone — one
event about a group, with no device in it — is #179's and does not exist yet; nothing invents a name
for it and `KNOWN_EVENT_TYPES` is untouched. It will hang off the departure the census already writes
(`app.observations.departure.reconcile_census`, which holds the object and the instant), not off
these per-device rows: they are its detail.

Every `device_changes` **row** carries the correlation triple (serial, Jamf URL, Jamf id),
the UDID, both span ids, the device's own `observed_at`, the trigger, and the policy
version. The legacy `device.inventory.changed` event is unchanged.

**On the wire** the event carries `deviceMeta` — #189's block, the same names and values
the inventory event from the same pull carries, including the `eventID` that names that
pull — and a Splunk HEC delivery stamps it with the entity's own sourcetype,
`loon:jamf:mac:<entity>:change`. Both landed in
[#223](https://github.com/LoonSecIO/LoonInspect/issues/223) on the family ruled in
[#243](https://github.com/LoonSecIO/LoonInspect/issues/243); the block's shape is
[`runs.md`](runs.md) §4 and the strings are
[`splunk-wire-vocabulary.md`](splunk-wire-vocabulary.md) §2.

### 3a. The body a consumer receives

The event is **not** the row. Where the row repeats the device on every column,
[#308](https://github.com/LoonSecIO/LoonInspect/issues/308) (ruled 2026-09-04) cut the
event down to the change itself plus one identity block — the last such cut available,
since body keys freeze at the public flip. Nineteen keys:

| Key | What it is |
| --- | --- |
| `event` | `device.change` — the family's single subscribable type, whatever the sourcetype |
| `jobID` | The run. Hoisted to the root on every family (#220), so one bare `jobID=$id$` joins them all |
| `deviceMeta` | #189's block, whole — and **the only place this event names the device** |
| `subjectKind` | `computer` \| `computer_group` \| `extension_attribute_definition` |
| `subjectLabel` | The subject's own name. Equal to `deviceMeta.hostName` for a computer; for a smart group it is the only name the event carries |
| `udid` | The Mac's UDID. Absent on a group |
| `observedAt` | When the device was observed — see the note below |
| `collectedAt` | When LoonInspect collected it |
| `section` | The contract section (`applications`, `definition`, …) |
| `field` | The dotted path that moved, on a **scalar** section. Absent on a list section, so `field=*` selects field-level changes |
| `entryKind` | `application`, `certificate`, `group_membership`, … Absent on a scalar section |
| `entryIdentity` | The entry's identity fields, whatever the kind — so one search reads `entryIdentity.name` without a per-kind table |
| `entryLabel` | The kind's own label field where it declares one. Absent for applications, local user accounts, certificates and software updates |
| `change` | `added` \| `removed` \| `updated` \| `changed` |
| `old` / `new` | The entry or value on each side. `old` is absent on `added`, `new` on `removed`. Both are absent on a script or activation condition edit |
| `level` | `high` \| `normal` \| `low` — the policy's grade, what a saved search alerts on |
| `details` | Per-change extras: `changedFields`, `criteriaChanged`, `collapsedSystemApps`, `objectDeparted` / `departedAt` |
| `spanID` / `previousSpanID` | Both ledger spans, so any change walks back to its evidence: the read that saw it, and the last earlier read of that section (§3), where the old value came from |
| `policyVersion` | The change policy that judged it — **not** `deviceMeta.schemaVersion`, which versions the wire |

Three rules a consumer can rely on:

- **Nulls are dropped, not sent** — one rule for the whole event, the same one
  `deviceMeta` follows. A key's absence means this event had nothing to put there.
- **The device is named once.** `serialNumber`, `jamfProID`, `hostName`, `trigger` and
  `connectionID` are read from `deviceMeta` on **both** device families, so a predicate
  written once works on both. They were root keys on this family alone until #308, which
  made a bare `serialNumber=` match changes and silently return no inventory at all.
- **`field` is null on an entry change, and the moved fields are in
  `details.changedFields`.** A section change names one field (`field: "fileVault2Enabled"`,
  `details` absent); an entry change names the entry and lists what moved inside it
  (`field` absent, `details.changedFields: ["version", "cfBundleVersion", …]`). So the
  obvious `field=version` returns **zero rows for every app version bump** — the highest
  volume change there is — with no error, and `field=*` misses the whole entry family. The
  working predicate is `details.changedFields{}=version`, or
  `field=version OR details.changedFields{}=version` to span both. Same trap as the bare
  `serialNumber=` above, which is why it is written down rather than left to be discovered:
  SPL fails silently on a field that is null, and a plausible subset is worse than an error.

- **The Jamf Pro instance is the envelope's `source`** (`acme.jamfcloud.com` — scheme
  dropped, non-default port kept), never a body key; `deviceMeta.connectionID` scopes it.
  The connection's friendly name is `connectionName` on `run.completed` / `run.failed`
  ([`runs.md`](runs.md) §7), a `jobID` join away.

One trap worth naming: **`observedAt` and `deviceMeta.lastReportDate` are not the same
key.** Both are the device's own report date when GENERAL was read. When it was not,
`lastReportDate` is dropped and `observedAt` falls back to collection time — so they
agree on the happy path and mean different things off it. Use `lastReportDate` for
freshness and `observedAt` for when the change is claimed to have happened.

---

## 4. The defaults

### Fields

| Section | Field | Level | Default | Why |
| --- | --- | --- | --- | --- |
| `general` | `name` — Computer name | normal | on | A rename is worth a line; it is not a security signal. |
| `general` | `platform` — Platform | low | off | Never changes on a real device. |
| `general` | `barcode1` — Barcode 1 | low | off | Asset metadata edited in Jamf, not device state. |
| `general` | `barcode2` — Barcode 2 | low | off | Asset metadata edited in Jamf, not device state. |
| `general` | `assetTag` — Asset tag | low | off | Asset metadata edited in Jamf, not device state. |
| `general` | `remoteManagement.managed` — Managed | high | on | A device leaving management is the first thing to know. |
| `general` | `supervised` — Supervised | high | on | Supervision governs which MDM commands are possible. |
| `general` | `mdmCapable.capable` — MDM capable | high | on | Losing MDM capability means losing control. |
| `general` | `lastEnrolledDate` — Last enrolled | high | on | A new enrollment date is a re-enrollment event. |
| `general` | `mdmProfileExpiration` — MDM profile expiration | low | off | Moves on renewal; informational. |
| `general` | `initialEntryDate` — Initial entry | low | off | Set once; a change would be a duplicate record. |
| `general` | `distributionPoint` — Distribution point | low | off | Jamf infrastructure assignment, not device state. |
| `general` | `enrollmentMethod.id` — Enrollment method | high | on | How the device was enrolled changes only on re-enrollment. |
| `general` | `enrollmentMethod.objectType` — Enrollment method type | high | on | PreStage vs user-initiated is a posture fact. |
| `general` | `site.id` — Site | normal | on | Moving sites changes who administers the device. |
| `general` | `itunesStoreAccountActive` — App Store account active | low | off | User sign-in state; privacy-adjacent, low value. |
| `general` | `enrolledViaAutomatedDeviceEnrollment` — Automated Device Enrollment | high | on | ADE status is the strongest enrollment guarantee. |
| `general` | `userApprovedMdm` — User-approved MDM | high | on | Without UAMDM, kernel and system extensions cannot be managed. |
| `general` | `declarativeDeviceManagementEnabled` — Declarative management | high | on | DDM on/off changes how configuration is enforced. |
| `general` | `managementId` — Management id | high | on | A new management id is a new enrollment. |
| `general` | `jamfBinaryVersion` — Jamf binary version | low | off | Changes fleet-wide on every Jamf release; better as a fleet finding. |
| `hardware` | `make` — Make | high | on | Hardware identity; a change means a different machine. |
| `hardware` | `model` — Model | high | on | Hardware identity. |
| `hardware` | `modelIdentifier` — Model identifier | high | on | Hardware identity. |
| `hardware` | `serialNumber` — Serial number | high | on | Lineage key; a change under one Jamf id is an anomaly or a re-flash. |
| `hardware` | `processorSpeedMhz` — Processor speed | normal | on | Hardware identity detail; rare. |
| `hardware` | `processorCount` — Processor count | normal | on | Hardware identity detail; rare. |
| `hardware` | `coreCount` — Core count | normal | on | Hardware identity detail; rare. |
| `hardware` | `processorType` — Processor | normal | on | Hardware identity detail; rare. |
| `hardware` | `processorArchitecture` — Architecture | normal | on | Hardware identity detail; rare. |
| `hardware` | `busSpeedMhz` — Bus speed | low | off | Reported as 0 on Apple silicon; noise. |
| `hardware` | `cacheSizeKilobytes` — Cache size | low | off | Reported as 0 on Apple silicon; noise. |
| `hardware` | `networkAdapterType` — Primary network adapter | normal | on | Which interface is primary. |
| `hardware` | `macAddress` — MAC address | high | on | Primary hardware MAC; a change is a board or identity event. |
| `hardware` | `altNetworkAdapterType` — Alternate adapter | low | off | Docks and adapters come and go. |
| `hardware` | `altMacAddress` — Alternate MAC | low | off | Docks and adapters come and go. |
| `hardware` | `totalRamMegabytes` — RAM | normal | on | A hardware change; rare and worth knowing. |
| `hardware` | `openRamSlots` — Open RAM slots | low | off | Static. |
| `hardware` | `smcVersion` — SMC version | low | off | Firmware detail that moves with OS updates. |
| `hardware` | `bootRom` — Boot ROM | low | off | Moves with every OS update; the OS version already says so. |
| `hardware` | `opticalDrive` — Optical drive | low | off | Static. |
| `hardware` | `bleCapable` — Bluetooth LE capable | low | off | Static. |
| `hardware` | `supportsIosAppInstalls` — Supports iOS apps | low | off | Static. |
| `hardware` | `appleSilicon` — Apple silicon | low | off | Static. |
| `hardware` | `provisioningUdid` — Provisioning UDID | high | on | Lineage key; board-derived and immutable for the board. |
| `operating_system` | `name` — OS name | normal | on | macOS; a change would be notable. |
| `operating_system` | `version` — OS version | high | on | Patch state. The single most-asked change. |
| `operating_system` | `build` — OS build | high | on | Distinguishes builds within a version, including betas. |
| `operating_system` | `supplementalBuildVersion` — Supplemental build | high | on | Rapid/supplemental patch state. |
| `operating_system` | `rapidSecurityResponse` — Rapid Security Response | high | on | Security patch state. |
| `operating_system` | `activeDirectoryStatus` — Directory binding | high | on | Bound or unbound changes who can sign in. |
| `operating_system` | `fileVault2Status` — FileVault status | high | on | Disk encryption posture. |
| `operating_system` | `softwareUpdateDeviceId` — Software update device id | low | off | Static model code. |
| `user_and_location` | `username` — Assigned user | normal | on | Reassignment is an operational event. |
| `user_and_location` | `realname` — Assigned user name | normal | on | Reassignment is an operational event. |
| `user_and_location` | `email` — Assigned email | normal | on | Reassignment is an operational event. |
| `user_and_location` | `position` — Position | low | off | HR detail; churns with directory syncs. |
| `user_and_location` | `phone` — Phone | low | off | HR detail; churns with directory syncs. |
| `user_and_location` | `departmentId` — Department | normal | on | Organisational move. |
| `user_and_location` | `buildingId` — Building | normal | on | Location move. |
| `user_and_location` | `room` — Room | low | off | Location detail. |
| `purchasing` | `purchased` — Purchased | low | off | Procurement metadata. |
| `purchasing` | `leased` — Leased | low | off | Procurement metadata. |
| `purchasing` | `poNumber` — PO number | low | off | Procurement metadata. |
| `purchasing` | `vendor` — Vendor | low | off | Procurement metadata. |
| `purchasing` | `appleCareId` — AppleCare id | low | off | Procurement metadata. |
| `purchasing` | `purchasePrice` — Purchase price | low | off | Procurement metadata. |
| `purchasing` | `purchasingAccount` — Purchasing account | low | off | Procurement metadata. |
| `purchasing` | `purchasingContact` — Purchasing contact | low | off | Procurement metadata. |
| `purchasing` | `poDate` — PO date | low | off | Procurement metadata. |
| `purchasing` | `warrantyDate` — Warranty date | low | off | Procurement metadata. |
| `purchasing` | `leaseDate` — Lease date | low | off | Procurement metadata. |
| `purchasing` | `lifeExpectancy` — Life expectancy | low | off | Procurement metadata. |
| `security` | `sipStatus` — System Integrity Protection | high | on | Core OS protection. |
| `security` | `gatekeeperStatus` — Gatekeeper | high | on | What may launch. |
| `security` | `xprotectVersion` — XProtect version | low | off | Updates fleet-wide weekly; an out-of-date finding is the useful signal. |
| `security` | `autoLoginDisabled` — Auto-login disabled | high | on | Auto-login bypasses authentication at boot. |
| `security` | `remoteDesktopEnabled` — Remote Desktop | high | on | Remote access surface. |
| `security` | `activationLockEnabled` — Activation Lock | high | on | Theft protection. |
| `security` | `recoveryLockEnabled` — Recovery Lock | high | on | Recovery-mode protection. |
| `security` | `firewallEnabled` — Firewall | high | on | Network exposure. |
| `security` | `secureBootLevel` — Secure boot | high | on | Boot chain integrity. |
| `security` | `externalBootLevel` — External boot | high | on | Whether external media can boot the Mac. |
| `security` | `bootstrapTokenAllowed` — Bootstrap token allowed | high | on | Secure-token escrow. |
| `security` | `bootstrapTokenEscrowedStatus` — Bootstrap token escrowed | high | on | Secure-token escrow. |
| `security` | `attestationStatus` — Attestation | high | on | A failed attestation is a tamper signal. |
| `disk_encryption` | `bootPartitionEncryptionDetails.partitionName` — Boot partition | normal | on | Which volume is the boot partition. |
| `disk_encryption` | `bootPartitionEncryptionDetails.partitionFileVault2State` — Boot partition encryption | high | on | Encryption state of the boot volume. |
| `disk_encryption` | `individualRecoveryKeyValidityStatus` — Recovery key validity | high | on | Whether the escrowed key still works. |
| `disk_encryption` | `institutionalRecoveryKeyPresent` — Institutional recovery key | high | on | Escrow posture. |
| `disk_encryption` | `diskEncryptionConfigurationName` — Disk encryption configuration | normal | on | Which policy applies. |
| `disk_encryption` | `fileVault2Enabled` — FileVault enabled | high | on | Disk encryption posture. |
| `disk_encryption` | `fileVault2EnabledUserNames` — FileVault-enabled users | high | on | Who can unlock the disk. |
| `disk_encryption` | `fileVault2EligibilityMessage` — FileVault eligibility | low | off | Informational. |
| `definition` | `name` — Group name | normal | on | A rename, on the group rather than on every member. |
| `definition` | `siteId` — Group site | normal | on | Scope of the group. |
| `definition` | `criteria` — Group criteria | high | on | Criteria moving re-scopes every policy the group drives. |

One row above carries more than its level. **`general.remoteManagement.managed`** is also
the seam of a workflow that is reserved and deliberately not built: a Mac that has been
unmanaged long enough is one an org could delete from Jamf, because LoonInspect holds the
record that it existed. The two states it must not be confused with, the tables a later
builder would read, and the sentence it would eventually say are written down in
[`jamf-observations.md`](jamf-observations.md) §8, *Managed → Unmanaged: the retirement
workflow (reserved, not built)* (#184). Nothing in this document changes for it — the row
stays a `high` field change, on by default.

### Entries

| Entry kind | Identity | Added / removed | Within-entry fields | Why |
| --- | --- | --- | --- | --- |
| `application` — Applications | name, bundleId, path | normal (on) | version (normal), cfBundleShortVersionString (normal), cfBundleVersion (normal), macAppStore (low) | Installs, removals and version changes are the inventory's core; Apple system apps collapse into the OS update unless logged individually. |
| `extension_attribute` — Extension attributes | definitionId | normal (on) | values (normal) | Admins wrote these for exactly the facts they care about; the quarantine already removes the churny ones. |
| `group_membership` — Smart group memberships | groupId | normal (on) | smartGroup (low) | Joining and leaving drives policy scoping; each event says whether the criteria moved, the device drifted, or the group itself was deleted. |
| `configuration_profile` — Configuration profiles | profileIdentifier | high (on) | uuid (high), id (low), removable (normal), username (low) | A removed profile is configuration drift; a new one is new configuration. |
| `local_user_account` — Local accounts | uid, username | high (on) | admin (high), fileVault2Enabled (high), passwordMinLength (high), passwordMaxAge (high), passwordMinComplexCharacters (high), passwordHistoryDepth (high), passwordRequireAlphanumeric (high), userAccountType (normal), computerAzureActiveDirectoryId (normal), userAzureActiveDirectoryId (normal), azureActiveDirectoryId (normal), fullName (low), homeDirectory (low), userGuid (low) | New or removed accounts, and admin or FileVault flips, are privilege changes. |
| `certificate` — Certificates | sha1Fingerprint | normal (on) | identity (low), username (low) | New identities and CAs on a device matter; expiry is a query-time finding, not a change. |
| `software_update` — Pending software updates | name | low (off) | version (low), packageName (low) | Appears fleet-wide when Apple releases; the OS version change says when it landed. |


---

## 5. Versioning

- Changing a default level, adding a field, or changing an identity is a new
  `CHANGE_POLICY_VERSION`; overrides stay keyed by `section.field` / `kind.field` and
  carry over.
- A *derivation* collapse is not one of those: no §4 rule changes level, default or identity —
  the derivation regrades rows it folds into another event (system apps into the OS update; a
  deleted object's per-device rows, #182), and `v0` still describes what judged them.
- A contract field the policy does not name yet is treated as `normal`, so a new
  contract version cannot silently drop changes.
- Rows record the policy version they were derived under.

## 6. Retention

Rows are kept for ever by default. `CHANGE_LOG_RETENTION_DAYS` (#785), `0` unless set,
bounds `device_changes` to that many days by `observed_at`: the nightly cleanup at 02:50
deletes older rows per tenant, ten thousand a statement, and logs `purged old change-log
rows` with the count, or `change-log purge failed for this tenant` with the next check.
Nothing else moves — the observation ledger the rows are derived from has no clock
([KNOWN_ISSUES.md §2](../KNOWN_ISSUES.md)), and every event already left through the
outbox when it happened. What goes is the Changes page's history beyond the window, and
the artifact search over it, which is why the default keeps every row: a month-14
investigation is the reason the rows exist. [KNOWN_ISSUES.md §1](../KNOWN_ISSUES.md)
prices the alternative, and [troubleshooting.md §24](troubleshooting.md) is the
step-through when the clock is on and the table still grows.


## 7. Finding historical changes

Devices → Changes separates **Device search** (name, serial, Jamf ID or UDID),
**Named-entry search** (an app, account, group or profile name), and **Section →
Changed field → Changed to exactly**. Field choices come from the change policy's
catalog. Whole-list fields such as group criteria do not accept a scalar target;
use their section to inspect the recorded differences. Disabled policy fields remain
searchable because older retained observations may have recorded them.

To find Macs that changed to OS version **27.2.1**, select **Operating system**, then
**OS version**, enter `27.2.1`, set **Observed from** and **Observed until**, and apply.
The example button sets those field controls and **Changed**, retains the time window
and device filters, and clears incompatible named-entry, level and observation-link
filters. It counts changed-to transitions, including downgrades. It does not claim the
installation time or a number of unique people. The existing macOS adoption view remains
the place to compare current installed versions.

The inputs show the browser's IANA timezone and convert edited local times into absolute
UTC instants in the URL. Start is included; end is excluded. An unchanged shared bound
preserves its original instant, including the later occurrence of a repeated daylight-saving
hour. A skipped local time and an end at or before the start are refused. For an ambiguous
local time, the browser chooses its first occurrence; a shared ISO bound with an explicit
offset can specify either occurrence. Observation time is the inventory report time,
which can precede the time LoonInspect collected it.

**Device attributes at the observation** filters model, observed OS version, FileVault,
site, department, management state and assigned user from the change's historical stamp.
Connection ID narrows the source instance. Model/user are contains matches, observed OS
is a prefix, and site/department/FileVault/management are exact. These controls never join
current device state. Missing stamps remain unknown and do not match a dimension filter.
A typed assigned user resolving to one identity is replaced by its tenant-scoped token in
the shared URL, as before. The device count still counts devices, not people.

The two totals cover the entire filtered result, independent of the displayed page:
matching change rows and distinct computer identities `(connection ID, subject ID)`.
Repeated events on one device count once; identical Jamf IDs in separate connections count
separately; smart-group changes do not inflate the device total. A first observation,
a section first collected later, a tracking-policy exclusion or expired retained history
cannot supply a missing prior change. Review the row's old/new evidence before drawing
conclusions about an actual update rollout.

All applied controls travel in the URL, including pagination. Back/Forward restores them;
Clear removes them and draft inputs. Applying an AI query replaces all filters, explicitly
clearing the scalar field, exact target and end bound that AI does not produce. Moving a
filter hides the prior AI count/readback. Core controls work with AI disabled.

The feed API adds `field`, `changedTo` and `until`, and returns `devicesTotal` beside
`total`. `GET /api/changes/policy` marks compatible fields with `scalar: true`.
`changedTo` compares the selected field's scalar `newValue.value` exactly and case-sensitively;
`27.2.1` does not match `27.2.10`, another field, or an application-entry version.
JSON null and compound values are not scalar target matches. The existing `version`
parameter remains an application-entry new-version prefix. Both time bounds require a
timezone offset or `Z`. Invalid section/field/target combinations and invalid ranges
return 422 with a next check. See [the troubleshooting path](troubleshooting.md#31-change-filters-do-not-find-an-os-version-or-time-window).
