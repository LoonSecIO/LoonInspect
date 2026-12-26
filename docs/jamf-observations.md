# Jamf observations: the ledger beneath the connector

**Status: settled at v0.** This document freezes the parts of Jamf ingestion that are
hard to change once customers have history in them: what an observation *is*, how it is
identified, how it is hashed, and how it is stored. Everything derived from it — change
events, summaries, SIEM shapes, flap detection, lineage across re-enrollment — is
deliberately out of scope and stays soft.

Code: `backend/app/mdm/jamf/contract.py` (normalization, pure), `backend/app/observations/ledger.py`
(storage), migration `4a8c1f2e7b93`. Vectors: `backend/tests/test_jamf_observation_contract.py`.
Issue: #58.

---

## 1. Why this is a stone

LoonInspect's value is diffing stored observations of a device over time. That makes the
normalized shape of an observation the one thing in the codebase that cannot be
refactored casually: a later reshape does not merely break consumers, it manufactures
phantom diffs at the migration boundary — every device "changes" the day the shape
does — and corrupts the change stream that is the product.

So the shape is a **versioned contract** (`v0`), the version is stamped on every record,
and the contract changes only behind a new version string, never in place. The literal
SHA-256 digests in the tests are the contract's signature; a change that breaks a vector
is wrong by definition.

Four things are the stone. Everything else in this document explains them.

| Stone | Where |
| --- | --- |
| Head schema — one row per span of identical observations | `observation_spans` |
| Normalization contract — per-section allowlists; the digest defines what a change is | `contract.py` |
| Group-side capture — smart-group definitions with criteria as their own subject | `canonicalize_smart_group` |
| SHA-256 content addressing — head → sections → entries, entries deduplicated fleet-wide | `observation_sections`, `observation_entries` |

---

## 2. The model

```
head        digest over { subject, aperture, {section: digest} }      one per span
  section   digest over a canonical document (general, hardware, …)   or
            digest over the sorted list of entry digests (applications, …)
    entry   digest over one canonical item (an app, a cert, a group membership)
```

### 2.1 The recipe

Every digest is

```
"v0:" + sha256( "loon.jamf.observation" ␟ "v0" ␟ <kind> ␟ <canonical JSON> )
```

where `␟` is U+001F, `<kind>` is `section:<name>`, `entry:<kind>`, `head`, or
`aperture`, and canonical JSON is `json.dumps(value, sort_keys=True,
separators=(",", ":"), ensure_ascii=False)`. The domain string and the kind are inside
the hash, so an entry digest can never equal a section digest for the same bytes and
neither can collide with `app.core.content_keys`, which hashes under its own domain.

Worked vectors, computed from the recipe alone and asserted against the implementation:

| Kind | Canonical body | Digest |
| --- | --- | --- |
| `entry:application` | `{"bundleId":"com.tinyspeck.slackmacgap","macAppStore":true,"name":"Slack.app","path":"/Applications/Slack.app","version":"4.39.95"}` | `v0:3a9edfeecdef9d7bc6c5f66afcd5b477c324b617a11b4096946e2a85afdb26d5` |
| `entry:extension_attribute` | `{"definitionId":"27","values":["Engineering","Research"]}` | `v0:d2ce67a4398db7f555dbe4d96e48eda412fc1aa9d51c74e1ded5cee9afbd4328` |
| `entry:group_membership` | `{"groupId":"17","smartGroup":true}` | `v0:96594ee6aa8bc4da4a3f1b61d7af4c14eef03fcb287fab4a5b0e760ce279da6d` |
| `section:software_updates` | `["v0:8fca1f74a190fdd9918981bad7b4e5b27ad11e2880aef6e3c758ed73d74f3cda"]` | `v0:44de6270b38e6fe820cd6da26c0ffaa23e2a93068864809ff54b3e7e38154642` |

### 2.2 Three rules decide what reaches a digest

1. **Allowlist, not denylist.** Each section names the fields that are hashed (§5). A
   field Jamf adds in a later release is ignored until a contract version chooses to
   include it, so a Jamf upgrade can never change every device's digest overnight.
   Telemetry — contact times, IPs, battery, disk free, sizes, "update available",
   certificate status — is simply not listed.
2. **Names of Jamf objects are labels, not content.** A smart group, an extension
   attribute, a configuration profile, a site, or a PreStage can be renamed by an admin
   without anything changing on any device. Their ids are hashed; their names ride
   alongside as labels (`observation_entries.label`, or the group's own definition
   observation). The exception is content that *is* a name — an application's name, a
   certificate's common name, a local account's username.
   An extension attribute definition also stores its description beside the span label,
   capped at 1,024 characters. Editing or clearing the description updates it on the existing span.
   Departments and buildings are the sharpest case, because the inventory record gives
   nothing else: `userAndLocation` carries `departmentId` and `buildingId` and no names
   at all. The ids are what is hashed *and* what `devices.department_id` /
   `devices.building_id` store; the names are cached separately in `jamf_org_units`
   (§11) and resolved for display and filtering. A rename therefore costs one row
   update and no device diffs.
   A label is stored in a 255-character column, so a longer name is cut to 254 characters
   and ends in `…` (`contract.fit`); the cut is the label's alone, and wherever the name is
   also content (a computer's `general.name`, a group's definition) it is hashed whole.
3. **Absence is absence.** `null`, `""`, `[]`, `{}` and a missing key are one thing and
   are dropped. Strings are NFC-normalized and stripped, and lose U+0000 and any unpaired
   UTF-16 surrogate — the two no column holds. Every string that carried either one
   failed to store (or, for a surrogate, to hash at all), so dropping them moved no digest
   that exists, which is why it is not a contract-version event. Timestamps that survive the
   allowlist are reduced to UTC whole seconds (`YYYY-MM-DDTHH:MM:SSZ`); date-only
   strings pass through. Lists that carry no order — EA values, FileVault users, the
   entries of a section — are sorted. Identical entries collapse to one. `false` and `0`
   are values, not absence.

---

## 3. Identity

**The subject is (connection, kind, id).** For computers, the id is Jamf's computer id —
the same value as `devices.external_id` on the same connection, which is how the UI
joins to the ledger. For smart groups, the group id.

The head also carries `udid`, `serial_number`, and `management_id`, each in a 64-character
column: a longer value is cut to fit and ends in `…`, so a cut one never matches a lineage
key, which is the safe way to miss. None of them is the subject key in v0; all of them are recorded so that **lineage** — the same Mac
re-enrolled under a new Jamf id, seen by two collectors, or repaired — can be derived
later without a reshape. What would be irrecoverable is not recording them; the chaining
rule is soft as long as the raw keys are kept.

**Lineage is three keys, taken together: the Jamf Pro instance it came from, the UDID,
and the serial number.** Neither hardware key alone is enough, and they fail in
different directions:

- The **serial** is the device's warranty identity. When Apple replaces a logic board
  rather than the whole Mac, the original serial is flashed onto the new board, so the
  serial survives a repair.
- The **UDID** is derived from the logic board and immutable for that board, so it
  *changes* with a board replacement. That is the one common case today where the two
  keys disagree, and it is rare and becoming rarer.

So within one collector: **same serial, new UDID = the same device with a new board** —
a lineage event (`board replaced`), not a new device. Same UDID with a different serial
should not happen and is an anomaly worth surfacing rather than silently merging. Across
collectors (a Jamf-to-Jamf migration, or Jamf beside another MDM), the pair (UDID,
serial) is what says two subjects are one Mac; the collector key is what keeps their
observations apart, since each collector's aperture differs (§6).

`observation_spans` is indexed on `(tenant_id, serial_number)` and `(tenant_id, udid)`
for exactly these walks. The lineage layer itself — which spans belong to one physical
device, and which boundary events that implies — is derived and lives above the ledger.

**Two triples, two jobs.** Lineage answers "is this the same Mac over its life". The
everyday *correlation* key — what the author dedups on in Splunk, and what the SIEM
`device_meta` block should carry verbatim because it is both sufficient and readable —
is **(serial number, Jamf Pro URL, Jamf device id)**: one record, in one instance, with
a human-legible handle. Every head has it: `serial_number`, the connection's URL, and
`subject_id`. The UDID rides alongside for the lineage walk; it is not needed to dedup.

One legacy artifact the correlation key exposes and lineage must not misread: a device
can *join* a Jamf Pro more than once, leaving several computer records for one physical
Mac in one instance. Those are distinct subjects in the ledger (different Jamf ids), and
the lineage layer classifies **same serial, same UDID, different Jamf ids within one
collector** as a duplicate-record artifact — not a board replacement (the UDID did not
change) and not a new device.

---

## 4. Time and spans

Two clocks, never conflated:

| Column | Meaning | Source |
| --- | --- | --- |
| `observed_at` | the device's own inventory time | Jamf `general.reportDate`; for a computer read without it, the report time already on record, or our clock when a section it read has changed since that report; our clock for subjects without one (groups) |
| `collected_at` | when we read it | our clock |

A span is a run of consecutive observations with the same head digest and group membership coverage,
no two of them more than two days apart in device time (`ledger.SPAN_GAP_LIMIT`). The ledger checks
device time first and records one of five outcomes.

| Outcome | Condition | Effect |
| --- | --- | --- |
| `new` | no current span for the subject | span opened, all content written |
| `changed` | head digest or membership coverage differs | old span closed, new one opened with `previous_id`; only sections whose digest changed have content written |
| `unchanged` | same head and coverage, newer `observed_at` | `observation_count`, `last_observed_at`, `last_collected_at` advance — or, for a computer more than two days after the span's last device time, the span is closed and a new one opens on the same head with `previous_id`; no content, no change log |
| `repeat` | same head and coverage, same `observed_at` — or a computer read with no device time | nothing written — Jamf served the same submission twice (a sweep after a webhook), or the read cannot say the Mac reported again |
| `stale` | device time older than the current span's | ignored entirely |

`stale` is the monotonic write guard from `docs/ingest-scheduling.md` §4.4: a sweep
that read a device at 01:10 cannot overwrite the webhook that wrote it at 01:30 when the
sweep reaches that row at 01:40. It gates the current-state tables too — `ingest_computer`
consults the ledger first and skips `process_sync` on stale input.

**A read without device time.** An inventory page carries only the sections its sweep
asked for (§5), and `reportDate` lives in `general`, so a collection whose sections leave
General out — an hourly applications-only sweep beside the daily full one, a supported
choice in the section picker — reads no device time at all. Such a read is filed under the
latest device time the Mac's current span already holds, carried forward: Jamf's copy is at
least that new, so the read is never `stale`, it never advances `last_observed_at`, and on
an unchanged head it is a `repeat`. The run log of such a sweep says so in one line
after *aperture captured*, so a run of `repeat` outcomes is not mistaken for a quiet fleet.
It can still open a span. For a new scope whose sections read as the current span has
them, that span starts at the carried time with `report_at` null: the report on record
said this much. When a section it read has changed, that report did not say it, so the
span is filed on our clock instead, at the instant it was read: one instant in both clocks
with no report time behind them, a first sighting's mark (below). It stays that instant —
the same read again is a `repeat` — and the next read with General opens a span at the
Mac's report time. Filed under the carried time, a Mac that reported with its firewall
off, went silent for a month and reported with it on, read first by such a sweep, was
recorded as on from the first report: the evidence report printed the silent month as met,
and a window that had closed inside it gained the state afterwards. Until the read with
General arrives, the interval query holds the span to the Mac's last device time, so the
new state prints at that instant with no duration and no day is credited to it.
With no device time on record yet, the instant we first read the Mac is the only clock
there is; that span's two clocks are one instant with no report time behind them
(`ledger.clock_is_ours`), and a span on our clock refuses no report however old. Earlier
builds filed every such read under the instant it was collected, which moved
`last_observed_at` to *now* on each narrow run:
the next full sweep counted every Mac that had not reported since as `stale`, the device
row kept its old OS, security and user data while the runs succeeded, and the evidence
report printed a Mac that had stopped reporting as observed through the latest narrow run.
Spans written that way carry the same mark, so the first full sweep after the upgrade takes
the report, and the interval query (`app.baseline.intervals`) holds every island to the
subject's last device time, so those spans no longer extend one. The guard never compares
device time with our clock. The change log is a separate clock: a change found by a read
without device time is stamped with its collection time, as `observedAt` on the wire says
(`docs/change-log.md`).

**A silence is a hole between spans.** A span keeps its first and last observation and a
count, nothing between, so an identical report after fifty days would otherwise stretch one
span across the fifty and the evidence report would print them as witnessed. Past two days
an unchanged computer read opens a new span instead — the same head and digests, `previous_id`
pointing back, every caller still told `unchanged` — and the interval query measures the
silence as the gap between the two (`app.baseline.intervals`, `longestGap` in
[`compliance-evidence.md`](compliance-evidence.md)). Two days because Jamf inventory normally
reports daily and a daily report drifts; a one-day limit would split a healthy Mac most days.
A gap under the limit stays inside a span and is not measured. Spans an earlier build wrote
may still bridge a longer silence; nothing rewrites them. Groups and definitions are not
split: they have no device time; nor is a span on our clock. The interval query holds those
spans to their first read when a window closes inside one, since only that read is provably
before it (`app.baseline.intervals`).

Storage is therefore proportional to **change rate, not sweep count**: an unchanged
device costs one `UPDATE` per sweep (or nothing, on `repeat`), plus one span row each time
it reports again after a silence over two days — so a fleet that inventories weekly pays a
span per report. "Sustained for k observations" — the debouncer that should gate anything
destructive — is `observation_count`, a column, counted within one span.

---

## 5. The v0 sections

The default device sweep requests exactly these fourteen. A *collection* (#27 — Settings →
Connections → Collections) may narrow the set per pull; the narrowing is recorded in the
aperture (§6), so it reads as a scope change, not as every omitted section disappearing.

### Scalar sections (one canonical document each)

| Section | Hashed | Deliberately not hashed |
| --- | --- | --- |
| `general` | name, platform, barcode1/2, assetTag, remoteManagement.managed, supervised, mdmCapable.capable, lastEnrolledDate, mdmProfileExpiration, initialEntryDate, distributionPoint, enrollmentMethod.{id, objectType}, site.id, itunesStoreAccountActive, enrolledViaAutomatedDeviceEnrollment, userApprovedMdm, declarativeDeviceManagementEnabled, managementId, jamfBinaryVersion | reportDate, lastContactTime / lastContact / lastCheckIn, all IPs, lastCloudBackupDate, lastLoggedInUsername* and timestamps, mdmCapable.capableUsers / userManagementInfo, site.name and enrollmentMethod.objectName (labels), nested extensionAttributes (merged, §7) |
| `hardware` | make, model, modelIdentifier, serialNumber, processor*, busSpeedMhz, cacheSizeKilobytes, networkAdapterType, macAddress, altNetworkAdapterType, altMacAddress, totalRamMegabytes, openRamSlots, smcVersion, opticalDrive, bootRom, bleCapable, supportsIosAppInstalls, appleSilicon, provisioningUdid | batteryCapacityPercent, batteryHealth, nicSpeed |
| `operating_system` | name, version, build, supplementalBuildVersion, rapidSecurityResponse, activeDirectoryStatus, fileVault2Status, softwareUpdateDeviceId | — |
| `user_and_location` | username, realname, email, position, phone, departmentId, buildingId, room | — |
| `purchasing` | purchased, leased, poNumber, vendor, appleCareId, purchasePrice, purchasingAccount, purchasingContact, poDate, warrantyDate, leaseDate, lifeExpectancy | — |
| `security` | sipStatus, gatekeeperStatus, xprotectVersion, autoLoginDisabled, remoteDesktopEnabled, activationLockEnabled, recoveryLockEnabled, firewallEnabled, secureBootLevel, externalBootLevel, bootstrapTokenAllowed, bootstrapTokenEscrowedStatus, attestationStatus | lastAttestationAttempt, lastSuccessfulAttestation |
| `disk_encryption` | bootPartitionEncryptionDetails.{partitionName, partitionFileVault2State}, individualRecoveryKeyValidityStatus, institutionalRecoveryKeyPresent, diskEncryptionConfigurationName, fileVault2Enabled, fileVault2EnabledUserNames (sorted), fileVault2EligibilityMessage | partitionFileVault2Percent |

### List sections (one entry per item; the section digest covers the sorted entry digests)

| Section | Entry kind | Hashed | Label | Not hashed |
| --- | --- | --- | --- | --- |
| `applications` | `application` | name, path, version, cfBundleShortVersionString, cfBundleVersion, bundleId, macAppStore | — | sizeMegabytes, updateAvailable, externalVersionId |
| `extension_attributes` | `extension_attribute` | definitionId, values (sorted) | name | description, dataType, inputType, options, enabled, multiValue |
| `group_memberships` | `group_membership` | groupId, smartGroup | groupName | groupDescription |
| `configuration_profiles` | `configuration_profile` | id, profileIdentifier, uuid, removable, username | displayName | lastInstalled |
| `local_user_accounts` | `local_user_account` | uid, userGuid, username, fullName, admin, homeDirectory, fileVault2Enabled, userAccountType, password* policy, *AzureActiveDirectoryId | — | homeDirectorySizeMb |
| `certificates` | `certificate` | commonName, identity, expirationDate, username, subjectName, serialNumber, sha1Fingerprint, issuedDate | — | lifecycleStatus, certificateStatus (Jamf derives both from the dates and the clock) |
| `software_updates` | `software_update` | name, version, packageName | — | — |

Two things the real record (§11) decided: `cfBundleVersion` / `cfBundleShortVersionString`
are hashed because Jamf Pro 11.31 reports them and a build bump under the same marketing
version is a real change — older servers omit them, and absence is absence, so nothing
shifts until the server upgrades, which is itself an aperture change. And Jamf's own
profiles arrive with `id` and `uuid` null, so the `profileIdentifier` is what identifies
them; that is why it is hashed alongside.

### Not in v0

`storage`, `printers`, `services`, `attachments`, `plugins`, `package_receipts`, `fonts`,
`licensed_software`, `ibeacons`, `content_caching`. Each is either pure telemetry
(`storage` free space, `content_caching`), high volume with low security value
(`services` — 429 rows on one Mac mini, `fonts`), or Jamf-derived rather than observed.
Requesting one is a `ValueError` under v0; adding one is a new contract version.

---

## 6. The aperture

An app list is a function of (device, collector, collector configuration). SimpleMDM
reports roughly a fifth more applications than Jamf for the same Mac because Jamf
inventories over configured paths rather than reading the MDM application list. So
every head carries an **aperture digest** over everything about *how* the observation
was taken that could change what it contains without the device changing:

```json
{
  "contract": "v0",
  "collector": {"provider": "jamf", "host": "acme.jamfcloud.com", "version": "11.31.1-t…"},
  "sections": ["applications", "certificates", "…"],
  "inventoryCollection": {
    "available": true,
    "preferences": {"includeAccounts": true, "includeFonts": false, "…": "…"},
    "applicationPaths": ["/Applications"], "fontPaths": [], "pluginPaths": []
  },
  "quarantinedExtensionAttributes": ["9"]
}
```

`inventoryCollection` is Jamf's own `/v2/computer-inventory-collection-settings`. When
the API client lacks the privilege to read it, that is recorded as `{"available": false}`
rather than by omission, so it can never be confused with settings that were read and
happened to be empty.

An aperture change opens a new span for every subject with **no changed sections** —
one explicit event, rather than fleet-wide phantom churn in whichever sections the
change touched. It is sampled once per run (two reads), never per device; the webhook
path inherits the latest aperture recorded on its connection.

---

## 7. Extension attributes

An EA-enabled device sweep reads script contents from the Jamf definition list. Its
definition stores an internal edit marker. The encrypted current body is replaced on
each successful read, including an explicitly empty string. An unreadable or missing
script leaves the preceding observation intact. The first readable script is a baseline.

Jamf reports EAs in **six** places — a top-level array and one nested inside each of the
five sections an admin can choose as an EA's "inventory display": `general`, `hardware`,
`operatingSystem`, `userAndLocation`, `purchasing`. One helper,
`hoist_extension_attributes` (`contract.py`), gathers all six for both readers — the
contract's `canonicalize_computer` and the current-state `normalize_computer` — and it is
discovery-driven: it walks the record for every key carrying an `extensionAttributes`
array rather than checking a list of five, so a display section Jamf adds later is found
and named rather than dropped. It also strips every array out of the copy the sections
are read from, so no section object ever carries a partial EA list beside the real one.
(#197: the merge had been written once, in the contract, and not at all in the
normalizer, so every EA displayed on a section tab reached the ledger and never the
product or the wire — two truths about one device, the EDR sensor version among the
dropped.)

The contract merges the six into one section keyed by `definitionId`, reading nested
arrays only from *requested* sections, so a detail record (every section) hashes
identically to a sweep page (the requested ones). An array under a key the contract has
no section for is stripped and reported, never merged: a sweep cannot request a section
the contract cannot name, so admitting it would break exactly that agreement. Adding the
section to `SECTIONS` and `EXTENSION_ATTRIBUTE_CARRIERS` is the fix, and the warning
`normalize_computer` logs — once per process per source — is what says it is needed.

**`source`: the deliberate tension.** The contract discards which array an EA came from,
so moving an EA between display sections changes nothing here — asserted by moving one
from `hardware` to the top level. The current-state view and the wire *keep* it, as
`source` on each item (`extensionAttributes` for the top-level array, else the section's
response key), because an analyst wants to know where the admin put it. Both are correct
and they are not to be reconciled: the digest ignores `source` for stability; the wire
carries it for legibility. Corollary: a move changes the wire event with no ledger
change, so `source` is excluded from anything that derives a change.

**The wire object** is Jamf's EA object verbatim plus that one minted key
(`NormalizedExtensionAttribute`, `app/schemas/payload.py`): keyed on `definitionId` with
`name` as the label, so a rename in Jamf changes a label and never the key a dashboard
groups by; `values` whole, so a multi-value EA reports every element as the ledger has
always hashed it. `enabled` rides verbatim rather than filtering: a definition the admin
disabled still holds a value on the device, hiding it would be the silent drop this
section exists to end, and the flag lets a consumer tell a live value from a frozen one.
The same identity keys the current-state rows (`device_extension_attributes`, migration
`d7e3b9c5a1f4`), which carry every value and the source too.

**The aperture consequence.** Nested EAs arrive *inside* their display section, so a
collection that dropped Purchasing to save bytes was silently dropping every EA displayed
under it — the section picker was a hidden EA picker. Ruled: a collection that asks for
`extension_attributes` reads the five carriers too (`with_extension_attribute_carriers`),
applied at save, at the top of every sweep and on the webhook path, so a row saved before
the rule behaves like one saved after it, the editor shows the set actually fetched, and
the aperture records it. Forced rather than warned about: the five are the cheapest
sections in the contract, and naming the EAs about to be lost would have needed the
EA-definition fetch, which did not exist when this was ruled (it does since #178:
`fetch_computer_extension_attributes`, §8 — the closure stays, because it is cheaper than
a warning). The same
dependency reaches #189: an EA pinned into `deviceMeta` can only be as present as its
display section is readable, and the closure is what keeps that true.

An EA defined on the server but unanswered by the device is still an entry —
`{"definitionId": "2"}` — so a first value later is a change, not an appearance. The view
keeps it too, as an item with an empty `values`.

**A list Jamf did not answer** (#1320). The section is read only when every list it is
gathered from came back as a list: the top-level one, and the one inside each display
section the read asked for. `null`, no key, any other value, or a display section that is
itself not an object, and the list was not answered; `[]` is an answer. One list short, the
whole section was not read for that Mac (`unanswered_sections`, the test #1265 set for the
other list sections): the observation carries no `extension_attributes` section, the view
carries `None`, the Mac's rows stand, the snapshot has no `ea` wrapper, and the run log names
the list. Whole, not list by list, because of what records it. A span holds one digest for
the section and the contract does not keep which list an entry came from (`source`, above),
so the entries that did arrive, recorded as the section, would read as every other attribute
removed; and the wire has two things to say about a section, its whole list or no wrapper,
and nothing for a list that is only part of one. The cost is that a change in a list that
did arrive waits for the next read that gets all of them, where it is compared with the
last read that held the section and recorded once. Before this, a missing list was passed
over without a word and its attributes were recorded as removed.

**Quarantine.** EAs that report uptime, battery, or free disk change on every recon and
would open a new span per device per sweep. The quarantine is applied inside the hoist,
so a quarantined definition id is absent from the ledger, the current-state rows and the
wire alike — `canonicalize_computer(…, quarantined_extension_attributes=ids)` and
`normalize_computer` take the same argument — and the list is part of the aperture so the
omission is explicit. The knob is per collection (#27), since a quarantine is a property
of how a connection is read. Because the aperture names it, the change log can tell a
quarantine from a removal: an EA a read left out is compared, once a later read admits it,
with the last read that admitted it — never as one read removing it and the next adding it
back ([`change-log.md`](change-log.md) §3).

---

## 8. Smart groups

Group *membership* is device-side: an entry per group in `group_memberships`, hashed on
`{groupId, smartGroup}` with the name as a label — so a rename is not a membership change
on every member. Group *definitions* are their own subject (`computer_group`), observed
once per run from `/v3/computer-groups/smart-groups/{id}`, with a single `definition`
section over `{name, siteId, criteria}` — criteria ordered by priority, conjunction
lower-cased, parentheses preserved. A rename or a criteria edit is one explicit span on
that subject.

That is the two-cause disambiguation: when a device's membership changes between
observations t₁ and t₂, a derived layer checks whether the group's definition span changed
in (t₁, t₂] — *criteria moved* — or not — *device drifted*. Jamf keeps only the current
definition; the ledger keeps both histories.

The group census is available with `device:read` at `GET /api/groups`. Its optional
`deviceScope` filter selects the Macs counted on each group's own connection. The list
includes static, empty, departed and muted groups. A reported group ID counts as a member.
An omitted ID counts under `notMembers` only when Jamf returned a list with a usable ID on every
entry. An explicit empty list establishes absence for all groups on that connection. An unrequested,
missing, null or malformed list leaves unreported IDs under `unknown`.
Membership coverage is stored on each computer span, outside the v0 content digest. Spans from
before this distinction have unknown coverage. A fresh device sweep can establish absence even
when the digest is identical. An addition needs evidence of prior absence and a removal needs
evidence of subsequent absence. See [the group count runbook](troubleshooting.md#35-an-attribute-or-group-page-shows-no-chart-no-values-or-a-count-that-looks-wrong).
`lastDefinitionChange` is null until a definition changes between observations.
Smart groups carry their position in the tenant's full recalculation-cost ranking.

**Extension-attribute definitions are subjects on the same footing** (#178, from the #135
ruling): an EA is how an org injects its own grouping values into smart groups, and it is
deleted on the same cadence and for the same reasons, so a departure needs a census to be
absent from. `extension_attribute_definition`, observed once per catalog pass from
`/v1/computer-extension-attributes`, with a single `definition` section over what decides
what a value *means* — `dataType`, `enabled`, `inventoryDisplayType`, the input type and its
popup choices. The definition id is the subject id — the identity the device-side entries
(§7) hash on — and the name is a label, so a rename moves nothing. Script edits are also recorded as value-free changes. What a SIEM
receives when a definition moves or departs is a separate ruling (#179), and the census is
what that emission reads. A tenant whose client cannot read the endpoint yields *no* census
rather than an empty one, because an empty census would say every definition departed at
once; the run log records the skip.

**Departure** (#181, from the same ruling): a group or a definition whose current span the
census did not name is gone. It is derived state, not an observation — absence opens and
closes no span (rider 4) — written to `subject_departures` as a timestamped row that names
the census run that found it, closed with `returned_at` when a census names the subject
again, and re-derivable from the spans and the run history. The circuit breaker is
mandatory: an empty census departs nobody, and a census naming fewer than half of a
population of ten or more departs nobody either (`app.observations.departure`); both are
logged at warning on the run, because "every group departed at once" must be unreachable
from a lost privilege or a short page. Returns are honoured on a collapsed census — a
subject the census *did* name is present. What a SIEM receives about a departure is #179's.
An open row is also read by the change derivation (#182): a membership or EA value removed
because its *object* is gone says `objectDeparted` and collapses to level `low` under one
run-log line per object, rather than telling every member it drifted
([`change-log.md`](change-log.md) §1).

**What a SIEM receives** (#179, ruled 2026-09-16): `subject.departure`, one event type for
every departing subject kind with the kind on `subjectKind`, and `subject.returned` for a
subject that comes back — two names under one sourcetype, `loon:departure`. The body names
the object (`subjectLabel`), when it was last seen, and `deviceCount`: **LoonInspect's own
last count of the Macs carrying it**, read out of the ledger, because Jamf cannot be asked
about an object it no longer has. The event is enqueued in the transaction that writes the
departure row, so a census that departed a group and failed to commit has told nobody it
did. The shape is `docs/splunk-wire-vocabulary.md` §2.

**A Mac is its own category** (#183, from the same ruling), with stricter evidence and a stricter
consequence than a group's. The census closes a **device sweep**, and only a *clean* one: it
succeeded, and it carried no RSQL `selector` — a scoped sweep says nothing about the Macs it never
asked for. It names every computer the sweep returned across every page, **including the reads
skipped as stale**: the monotonic guard is about what a record says, not whether the Mac is there,
so a stale-skipped read stamps `last_seen_at` and counts as presence (rider 3) — **and the Macs
whose ingest failed**, whose ids the sweep collects before ingesting them, so a Mac cannot depart
through its own failure and the census still judges everyone else. (It used to refuse the whole
census when any device failed; one Mac that failed every sweep then stopped every departure on its
connection.) **A Mac the pages did not name is asked for by its Jamf ID before it may depart** (#1345):
the pages are read by position, so a computer deleted from a page already read moves the rest up a
row, and one that is still there lands on no page. Jamf's 404 is the only answer that departs a Mac.
One Jamf returns is ingested like any other; one whose read fails, or that was not asked for, counts as
present, and the run says how many. One sweep asks for at most 500, and stops after three reads in a
row with no usable answer, so a mass deletion departs over several sweeps rather than costing a read
per computer in one. It asks in a new order each time, so a few computers Jamf always fails on cannot
hold back the rest. When the breaker would refuse the listing, the sweep asks for nobody. A census
logs *device census: N observed, D departed, R returned (M by serial, under a new Jamf id), T in their
seven-day tail, L left the fleet; matched by …*, plus *N Macs Jamf returned but this sweep failed to
record counted as present* when any did, and *N Macs on record that Jamf neither returned nor said are
gone counted as present* when there were any; a scoped sweep says *device census not taken…*; one the
breaker refused says *device census refused: …*, never a healthy sentence at a louder level.

The consequence is the **seven-day tail**: an open row *is* the tail, and seven days after
`departed_at` — the first clean census that did not name the Mac — it has **left the fleet**, out of
`GET /api/devices` (`includeDeparted=true` reads one back) and out of the device count on
`/api/mdm/status` and the Overview. No column, no timer, one place (`left_the_fleet`). The tail is on
the page it is about (#475): the device page says *Not returned by Jamf since ⟨date⟩; leaves the fleet
on ⟨date⟩* — displayed, never recomputed as a decision — the Devices row carries a chip, and **Show
departed** in the filter bar is the visible control over `includeDeparted`. **Held**: the
device row, its spans, its sections and its whole change history; erasure is deferred to #180 (`future`),
and this stamp is what that pass selects on. **Moved by ruling** (#135, 2026-09-16, R1 a): the `devices.*` posture keys — and every key that counts a
Mac or its installed apps — exclude a Mac that has left the fleet; PR #462 reserves `devices.departed_24h`
and the predicate lands with #476, so captures before it still count a deleted Mac. The daily "device is gone"
emission and any "device returned" event are #179's shape, and are not built.

**A return matches on the id, or on serial and UDID together** (#475, Kyle's R3). A census naming the
departed Mac's computer id closes its row; so does one naming **both** hardware keys this connection
holds for it, because a wipe, a rebuild or a re-enrolment mints a *new* id and keeps the board — the
duplicate-record shape of §3. Same serial under a **new UDID is a board replacement**: a lineage event,
not a return, and it matches nothing. Never across instances, a serial being Apple's and an instance's
view of it not. The close re-keys the row to the id the Mac came back under and records `matched_by`
(`jamfProID` / `serialNumber`) and `prior_jamf_pro_id`, the id it departed under — #179's `matchedBy`
and `priorJamfProID` — which is also what **retires** that old id: out of the census population, or it
departs again next census and closes again the pass after, forever, while its row serves out the tail
it departed with and the Mac is listed under its new id. A census naming a retired id again takes the
retirement back: Jamf handing a Mac over outranks what a serial match decided about it. **A row is
one departure, keyed by the id it departed under**, so two rows may name the same current
`subject_id` (#496, R11 b): hand the *old* id back while the id it came back under is itself gone,
and that second row closes by serial onto the old id too — one row closed plain, one retired under
the id that is now the absent one, each answering for exactly one absence because every reader keys
by `prior_jamf_pro_id or subject_id`. A sweep with neither `hardware` nor `extension_attributes` in
its sections has no serial to census with: the match is id-only, and the run's line says so.

### Managed → Unmanaged: the retirement workflow (reserved, not built)

**Nothing in this subsection is built** (#184, from the same #135 ruling, §3). It is the
flag planted where the workflow will go, so a later session builds it from a written
decision instead of re-deriving one — and so nobody mistakes it for departure, which is the
paragraph above and a different thing entirely.

**Why it is worth building**, quoted from #184 rather than paraphrased, because it is the
argument for the whole feature:

> Jamf bills for **managed** devices. Unmanaged devices cost nothing, so orgs leave them
> in place — not out of neglect, but because Jamf is acting as the **system of record that
> the device existed**. LoonInspect invalidates that need. Once the container holds the
> record, the org can delete unmanaged legacy devices from Jamf and let Jamf Pro accurately
> represent the **current** system state, instead of being bogged down by non-managed
> legacy machines nobody dares remove.

**Two states, orthogonal.** Present/departed and managed/unmanaged are separate axes, and
every Mac holds one value on each:

| Axis | Where it lives today | What moves it |
| --- | --- | --- |
| present / departed | `subject_departures` — objects today (#181); the Mac case is #183 | a clean census that does not name the subject |
| managed / unmanaged | `devices.managed`, and `remoteManagement.managed` in the current span's `general` section | an admin in Jamf, or an MDM profile that stopped working |

Both halves of the second axis exist already: the flip is a `high` field with its default
on ([`change-log.md`](change-log.md) §4, `general.remoteManagement.managed`), and the
standing count is a posture key, `devices.unmanaged`
([`posture-snapshot.md`](posture-snapshot.md)). **An unmanaged Mac is still returned by the
census, so it is present, not departed** — it is precisely the machine the quoted paragraph
says nobody dares remove. Departure is unchanged by any of this.

**Where the state would live: a derived predicate, and no new table until it is built.**
"Retirement candidate" is a question asked at read time over rows that already exist. Per
device, on one connection, it reads:

- `devices.managed = false` — the cheap gate, denormalized on every sync. The ledger's own
  answer is the current span's `general` section (`observation_spans.is_current`, then
  `section_digests->>'general'` joined to `observation_sections.digest` for the `body`);
  that is the evidence to show, and the tiebreaker if the two ever disagree.
- **Days since the flip**: the most recent `device_changes` row for the subject with
  `section = 'general'`, `field = 'remoteManagement.managed'` and a false `new_value` —
  `observed_at` is the clock to count from. Where there is no such row, because the Mac was
  already unmanaged when LoonInspect first saw it or the flip predates the change log, the
  floor is `observation_spans.first_observed_at` on the oldest unmanaged span, and the
  sentence below has to say *at least* that many days.
- **Present**, the gate that keeps the two axes apart: no open `subject_departures` row
  (`returned_at IS NULL`) for this subject.
- Quiet, if the threshold wants quietness as well as elapsed time: `devices.last_check_in`
  and `devices.last_inventory_at`, the columns the staleness posture keys already read.

No new table, no new column, no new posture key and no new alert kind until someone builds
this. The threshold itself — how many days is long enough — is unruled and Kyle's to set.

**What it would emit.** A **proposed, not minted** event name:
`device.retirement.candidate`. It exists in this sentence and nowhere else. It is not in
`KNOWN_EVENT_TYPES` (`backend/app/core/outbox.py`), it is not in the registry or the
sourcetype tree of [`splunk-wire-vocabulary.md`](splunk-wire-vocabulary.md), and nothing
produces or subscribes to it. Whoever builds the workflow mints a name then, through that
document's own process, and is free to choose a different one. What the name is for is the
sentence an operator finally gets to read:

> Retire this in Jamf — we have the record.

**Two things a future builder must not do.**

1. **Do not infer erasure intent from the flip.** Unmanaging a Mac is not a request to
   forget it. Erasure — what LoonInspect drops when Jamf drops a device — is #180's, ruled
   in principle and deferred; a retirement candidate keeps its row, its spans and its
   change history, and the operator who then deletes it in Jamf is relying on exactly that.
2. **Do not count unmanaged as departed.** Folding one axis into the other would pull
   present Macs out of the device population, the posture keys and the surfaces, and would
   tell an operator that a Mac vanished from Jamf when what happened is that it stopped
   being billed for.

---

## 9. Storage

| Table | Row | Mutability |
| --- | --- | --- |
| `observation_spans` | one span per run of matching subject content and membership coverage | `last_*`, `observation_count`, `label`, `is_current` |
| `observation_sections` | one per (tenant, section digest): scalar body, or the sorted entry-digest array | immutable |
| `observation_entries` | one per (tenant, entry digest): canonical body | `label` only |
| `observation_apertures` | one per (tenant, aperture digest) | `last_seen_at` only |

All four are tenant-scoped under RLS like the rest of the schema. Content rows are never
deleted in v0; a compaction job later must keep anything a span still names.

Indexes worth knowing: a partial unique index makes "at most one current span per
subject" a database fact (the insert is the claim); `observation_spans.section_digests`
is GIN-indexed (`jsonb_path_ops`) and `observation_sections.entry_digests` is GIN-indexed,
so **Discover** — "which devices carry entry X right now" — is two index hops:

```sql
select s.subject_id, s.label
from observation_sections c
join observation_spans s
  on s.section_digests @> jsonb_build_object('applications', c.digest)
where c.entry_digests ? 'v0:06f5843400adb08c…'   -- Slack 4.50.143 (450000143)
  and s.is_current;
```

Cost model for the design target (40k Macs): an unchanged device is one
`SELECT` and at most one `UPDATE` per sweep; a changed device additionally writes one
section row and only the entries that are new to the tenant. Entries — the bulk of the
bytes — are shared across the fleet.

---

## 10. Versioning rules

- Nothing that alters a digest changes under `v0`: not an allowlist, not the canonical
  form, not the recipe. Bug fixes that would change digests are a new version too.
- A new version (`v1`) is a new `CONTRACT_VERSION`, a new aperture (the version is in
  it), and therefore a new span for every subject on the first `v1` run — one explicit
  boundary, and `v0` rows are never rewritten. Both versions coexist in the tables;
  consumers compare digests within a version only.
- Labels, `observation_count`, `last_*` columns, and anything in §12 may change freely.
- A new **subject kind** is additive, not a version event: the kind is hashed into every
  digest (§2.1), so a new kind is only ever new digests and moves none that exist. The
  group subject was added this way, and the extension-attribute definition (#178) after it.

---

## 11. Ingest paths

Sweep, manual run, and webhook all go through `ingest_computer` — the ledger first (the
guard), then `process_sync` for `devices` / `installed_apps` and the outbox event,
committing together per device.

The webhook path **fetches** — for the events that warrant it. Jamf's computer
webhooks carry an identity — `jssID`, `udid`, serial, a few general fields — and no
inventory; normalizing the payload directly diffed an empty application list against
the stored one and reported every app removed on every webhook. For `ComputerAdded`
and `ComputerInventoryCompleted` (the events that signal inventory novelty),
`ingest_webhook` reads `jssID` and fetches `/v4/computers-inventory-detail/{id}`,
which is exactly #27's inversion: the event path, being one device already known to
have changed, fetches *more* than the sweep. Every other event — `ComputerCheckIn`
above all — is parsed, named in the log, and dropped before a run row or an API call
exists: a check-in is a heartbeat every ~15 minutes times every active device, and
reacting to one would spend a run and three API reads per heartbeat on a record whose
`reportDate` has not moved (#76). That load stays outside this container.

Two catalog reads ride along with every sweep, and with the catalog class on its own:
`/v1/departments` and `/v1/buildings`, cached per connection in `jamf_org_units`
(`app.mdm.org_units`). They exist because a computer record names both by id and never
by name, so without them `departmentId: "7"` is an integer nobody can act on. Tens of
rows and two requests, read *before* the device loop so a device swept today is never
displayed as a bare number — and an upsert, so a catalog that comes back empty because
a privilege was revoked leaves the last known names standing. Nothing here is an
observation: no span, no digest, no change row.

Jamf privileges the API client needs: Read Computers (inventory), Read Smart Computer
Groups and Read Static Computer Groups (definitions; if either read is unavailable, the other kind is still observed and group departures are skipped), Read Computer Extension
Attributes (definitions; absent → the census is skipped and logged — skipped, never read
as empty), Read Computer Inventory Collection Settings (aperture; absent →
`available: false`), Read Departments and Read Buildings (names; absent → the ids are
still stored and still filterable, but they resolve to no name, and any name cached before the
privilege went is cleared rather than left standing — a warning on the run and in the container
log names the privilege, #450). `/v1/jamf-pro-version` needs authentication and no
privilege at all, so a missing version is never a privilege problem.

This list is no longer only here: it is a registry in `app.mdm.jamf.privileges`, a table
in the README's setup path, and a hint in the connection form, because an operator
building an API Role was never going to find it 370 lines into a contract document.
`tests/test_jamf_privileges.py` reads the endpoint literals out of `client.py` and
refuses drift between all four.

Verified against a real record: `tests/fixtures/jamf/computer_inventory_detail_real.json`
is a Jamf Pro 11.31.1 inventory of an M4 Mac mini on a macOS 27 beta, scrubbed of
identity. It is where `cfBundleVersion` and `lastContact` / `lastCheckIn` surfaced —
and where `departmentId` / `buildingId` were confirmed as the only spelling the
inventory API uses, after the current-state normalizer spent its life reading the
classic API's `department` / `building` and writing NULL.

---

## 11a. Reading one device's observation (#368)

`GET /api/devices/{id}/observation` answers what the ledger currently holds for one Mac,
by wire section, in registry order, with **the four-state absence vocabulary explicit**:

| `state` | Meaning |
| --- | --- |
| `present` | the current span digests the section and it holds something — the scalar `body`, or the list `entries` |
| `empty` | the current span digests the section and the Mac reported nothing; read-and-empty still digests (#93) |
| `not_observed` | the connection's device sweep reads the section now, but this Mac's current observation does not carry it — no span yet, or a span taken under an older aperture |
| `outside_aperture` | the sweep never reads it: no digest, and the endpoint says why rather than returning null |

`state` is always present, so an absent body beside it is a statement, never an
omission — the refusal `vuln.assessment` makes for the corpus, applied a layer down.
For group memberships, `empty` requires an explicitly empty list. With incomplete or legacy coverage,
valid entries yield `present`. Zero valid entries in a digested section yield `not_observed`.
Groups ride beside the sections off the `group_memberships` entries, named from each
group's own current span where one exists and marked `departedAt` rather than dropped
when the group has departed (#181). The read is the two-hop one the smart-group cost page
already proves and RLS-tests — spans to sections to entries, with no tenant predicate
written by hand — and it is its own endpoint rather than a bigger device payload, so the
device page's first paint stays two cheap reads and this one loads lazily below them.

## 12. Decisions deferred, and one to raise

- **Identity / lineage** (§3): decided — the triple (collector, UDID, serial), with the
  board-replacement rule. Recorded and indexed in v0; chaining is a derived layer.
- **Certificates** are in v0 with status fields excluded; a derived "expiring" signal
  comes from `expirationDate` and the clock at query time, not from the ledger.
- **Quarantine knob** → #27. **Run id on the head** → #31 (`last_trigger` carries the
  vocabulary now). **Retention / compaction** → later; nothing is deleted in v0.
- **Label staleness**: an entry's label refreshes when a section that contains it is
  next written. A rename alone does not write anything — by design — so labels lag
  until the next real change. Group names have their own subject and do not lag.
- **Raised for the author — the `version` vocabulary.** `NormalizedApp.version` and
  `content_keys.app_full_key` treat `version` as the build (the frozen v1 vector hashes
  Chrome as `version="6478.127", short_version="126.0.6478.127"`), while the Jamf
  normalizer has always put Jamf's `version` — the *marketing* version — in that slot
  with `short_version=None`. Jamf 11.31 now reports `cfBundleVersion` too, so the
  mapping *could* become version=`cfBundleVersion`, short_version=`cfBundleShortVersionString`.
  That would be correct and would also change every Jamf-sourced `version_hash` and
  `key_full` on upgrade (one round of phantom inventory deltas, and a prevalence split
  in the community keys). This document does not change it; the observation contract
  is unaffected either way because it hashes all three fields as they arrive.

---

## 13. Related

`docs/ingest-scheduling.md` (§4.4 guard, §6 catalog freshness), `docs/jamf-patch-matching.md` (the
Jamf Patch answer per app), `docs/app-catalog.md` (the tenant's distinct apps, first/last seen,
where that answer lives), `docs/splunk-event-shaping.md`
(the per-device observation id it asks for is `observation_spans.id`), #27 (sections and
quarantine per ingest profile), #31 (run id, trigger vocabulary), #58 (this work).
