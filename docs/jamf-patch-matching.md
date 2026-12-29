# Jamf Patch matching: which title, is it the latest, has Jamf seen the version

Status: v0, built under #65 (2026-08-22); on the Splunk wire since #311 (2026-09-04, §7). Code: `backend/app/mdm/patch/requirements.py` (the
pure evaluator), `backend/app/mdm/patch/matching.py` (the matcher and the write),
`frontend/src/features/jamfPatch/requirementsEvaluator.ts` (the same rule, for the admin's hand
check on a title page). Tests: `tests/test_patch_requirements.py`, `tests/test_patch_matching.py`,
`tests/test_patch_matching_db.py`; fixture `tests/fixtures/jamf/patch_titles_subset.json`.

## 1. What is answered, and when

At device process — `process_sync`, for every device of every connection, after the installed-app
rows are written — each installed app is tested against the Jamf Patch catalog cached in
`jamf_patch_titles` (global, credential-free, refreshed hourly) and three things are recorded:

1. **Which title(s) the app belongs to.** Decided by each title's `requirements`, never by the
   `bundle_id` column alone. In the catalog as synced on 2026-08-22 (1,543 titles) 91 bundle IDs
   are shared by 504 titles — Jamf models major versions as separate titles (Tableau Desktop ×41,
   Wireshark ×16, 1Password 4/5/6 on one bundle ID) — and 201 titles have no `bundleId` at all,
   102 of which still test `Application Bundle ID` in their requirements (Microsoft Word, Jamf
   Self Service). A join on the column over-counts the first group and misses the second.
2. **Whether the installed version is the title's latest** — `currentVersion`, not `patches[0]`
   (seven titles differ, thirty-one patch lists are not date-sorted).
3. **Whether Jamf has seen the installed version** — it appears in `patches[].version`, exact —
   and when Jamf says it was released.

The answer is stored one row per (distinct app, title) in `app_catalog_title_matches` (#67: the
tenant app catalog, `docs/app-catalog.md`) and summarised on the catalog row and on
`installed_apps` (§5). A (name, bundle ID, version) is judged the moment the fleet first shows it
and re-judged after every Jamf catalog sync (`docs/app-catalog.md` §3). Nothing else writes
these columns today; a connection's own patch provider (LoonSecIO, later) overlays them after
the catalog pass.

## 2. The requirements, and the `and` flag

A title's requirements come from Jamf as a flat list — a Smart Group criteria object. Every
criterion carries `and`, which is **always present** and says how the criterion joins to the one
*before it* in the list: `true` AND, `false` OR. The first element's flag is meaningless (GIMP's
is `false`). There are no parentheses in the patch schema, so AND binds tighter than OR:

    A(true) B(true) C(false) D(true)   →   (A AND B) OR (C AND D)

`jamf_catalog._convert_requirements` folds that into OR'd groups of AND'd `tests`, which is the
only shape the evaluator sees. The flat list is the part most tooling misreads.

## 3. The evaluator

`evaluate(groups, facts) → matched | not_matched | inconclusive`, built from small pieces so each
is a unit: `compare_versions`, `compare(operator, actual, expected)`, `evaluate_test`,
`evaluate_group`, `evaluate`.

Facts are one app on one device: title (with `.app`), bundle ID, every version string the source
carries (Jamf: the marketing version; SimpleMDM: build and marketing — "Application Version"
passes if any of them does), OS version, platform (`Mac`), and extension-attribute values by name.

Operators actually in use in the catalog, and their meaning here:

| test · operator | titles | meaning |
|---|---|---|
| Application Bundle ID · is / is not / like | 1,213 / 1 / 27 | case-insensitive equality; `like` is substring |
| Application Version · like / not like / matches regex / does not match regex / is / is not | 350 / 14 / 53 / 9 / 2 / 1 | substring; regex case-insensitive, an invalid pattern fails (and "does not match" then passes) |
| Application Title · is / has | 8 / 1 | `has` is substring |
| Operating System Version · greater than or equal / less than / like | 8 / 8 / 7 | ordered operators compare digit-run tuples: "7.0.5 (81138)" → (7, 0, 5, 81138) |
| Platform · is | 8 | |
| `<extension attribute>` · like / is not / matches regex | 235 / 64 / 4 | the attribute's value on the device |

`like` being substring is load-bearing: 1Password 4's one group reads `Bundle ID is … AND Version
like "4." AND Bundle ID is … AND Version not like "5.4."` because "5.4.3" *is* like "4.".

A test whose fact is unknown — an OS version we were not given, a test name or operator we do
not know — is **not applicable**, never a pass (extension attributes are the exception, §4).
A group with a failure is not matched; a group with no failure but something not applicable is
inconclusive; only a group whose every test passed is matched. A title matches when any group
matches, is inconclusive when none matches but one is inconclusive, otherwise does not match.

**Which titles are considered** (Kyle's rule, amended by #386): a title with at least one `recon`
test on `Application Bundle ID` or `Application Title` — the tests that can identify an installed
app — **plus** an attribute-only title carrying a `bundleId` column (§4a). That is 1,436 of 1,557;
the 121 others are device-level ("Apple macOS …"), version-only, or attribute-only with no bundle
ID to admit them on (`Node.js 14`), and are never matched here.

## 4. The matcher

For each installed app, the candidates are every considered title whose every group pins the
bundle ID with `is` and names the app's bundle ID, plus every title that cannot be narrowed that
way (title-only, `like` on the bundle ID, a group without a bundle test). Each candidate is evaluated:

- `matched` → a match; anything else → no match. Inconclusive never counts.

**Extension attributes inside a considered title** (Kyle, 2026-08-22) are Jamf's *scoping*
device for collisions — PyCharm Community vs Professional, Firefox vs Firefox ESR — not a fact
about the app. So an attribute the device carries is read for real (by the requirement's name,
i.e. the definition's `key`, or by the definition's `displayName`, which is what Jamf Pro calls
the attribute it creates; an attribute present and empty is Jamf's "not installed"); one it does
not carry **resolves TRUE**, and the match is recorded with `basis = ea_assumed` so the
assumption stays visible. Because the attribute is about the device, a group made only of
attribute tests can never identify an app by itself and is ignored ("JetBrains PyCharm
Community" is `[attribute] OR [Bundle ID is com.jetbrains.pycharm.ce]` — the second group
decides).

Per match, the version answers: `version_known` (any of the app's version strings is in
`patches`), `on_latest` (equals `currentVersion`), and `state`:

| state | meaning |
|---|---|
| `latest` | installed version is `currentVersion` |
| `behind` | installed version is in `patches` and is not the latest |
| `ahead` | not in `patches` and newer than `currentVersion` (Safari 27.0 on the macOS 27 beta vs 26.6.2) |
| `unknown` | not in `patches` and not newer — a build Jamf never listed |

plus `installed_released_at` (Jamf's release date of the installed version), `latest_version` /
`latest_released_at`, `first_newer_released_at` — the release date of the earliest listed
version newer than the installed one: when a patch first became available, by the catalog's clock
— and `releases_missed`, how many listed versions are newer than the installed one (0 on latest
and ahead).

One app can belong to several titles — Jamf keeps versioned titles beside rolling ones. On the
real record, Wireshark 4.2.0 matches "Wireshark 4.2" (latest 4.2.14) and "Wireshark" (4.6.8);
Camtasia 2022.6.10 is on the latest of "TechSmith Camtasia 2022" and four years behind "TechSmith
Camtasia" (2026.2.0). Both answers are kept.

### 4a. EA-only titles: detected on the device (#386)

182 titles carry a `bundleId` column and requirements made only of extension-attribute tests —
Mozilla Firefox's whole requirement is `jamf-patch-mozilla-firefox is not ""`. Under the original
rule none was considered, so the feature had no versions and no answer for Firefox, Firefox ESR,
Microsoft AutoUpdate, Skype, Python 3 or PyCharm Unified. Kyle ruled them in on 2026-09-11, with
a flag.

**Admitted on the column**, Jamf's own statement of the software's identity; the attribute goes on
scoping as in §4, so an absent one resolves TRUE and the match is `ea_assumed`, and the column is
compared exactly. They add 5,233 rows (73,347 → 78,580), closing the gap against the engine's count.

**Flagged, because here the EA is not scoping — it is the detection.** *"EA-only implies on-device
detection. Example: Python. That's why it's EA-only — the title is explicitly telling Jamf Pro the
software is there despite recon not seeing it."* Every title therefore carries `detection` —
`jamf_patch_titles.detection`, and `patch.jamfPatch.detection` on the wire — and two tiers follow:

* **Admitted and inventory-visible.** A Mac reports an `.app` with that bundle ID, so the title
  matches and answers like any other: Firefox, Firefox ESR, Skype, PyCharm Unified, Nextcloud.
* **Admitted and EA-detected.** No `.app` anywhere carries the bundle ID, because the software is
  a command-line install, a framework or a daemon: Python 3, the JDK lines, Jamf Connect Login.
  The title enumerates and matches nothing, and the Mac reads **absent** — with
  `detection: extension_attribute` — until the EA value is read as the presence witness, which
  LoonInspect does not do yet (`docs/troubleshooting.md` §6 step 6).

**The cost if this is wrong, named**: a title Jamf scoped by EA to a subset, matched here on the
column alone, reads for the wrong subset — and it is already live, since `0B3` Mozilla Firefox and
`0B4` Firefox ESR share `org.mozilla.firefox` and only the assumed EA parts them, so an installed
Firefox matches both and #68's sentence can come from the wrong line (`sentenceTitleID` says
which). The corpus is untouched: `key_full` is built from installed apps, so an EA-detected title
has no row to join and reads `unknown_app`.

**The 182**, on the 2026-09-16 catalog, collapsed on Jamf's own naming: every one of them is in a
row and the arithmetic closes at 5,233 versions gained.

| Family | Titles | Versions |
| --- | --- | --- |
| **Mozilla Firefox**, Firefox ESR, Firefox Developer Edition | 3 | 1,755 |
| Adobe: Flash Player, Pepper Flash, Shockwave, AIR, Acrobat Updater, Camera Raw CC / CS6 / Photoshop CC / Photoshop CS6, Illustrator CS6, CSXS Infrastructure CS6 | 10 | 526 |
| **Microsoft AutoUpdate**, Skype, Silverlight | 3 | 426 |
| Zulu OpenJDK 8–26 | 19 | 228 |
| Eclipse Temurin 8–26, JDK and JRE | 23 | 219 |
| IBM Semeru Runtime (OpenJ9) 8–26, JDK and JRE | 26 | 218 |
| JetBrains PyCharm Unified | 1 | 200 |
| Oracle Java SE: JDK 21–26, JRE 7 / 8 / 8 (CPU) | 9 | 181 |
| **Python 3**, Python 2 | 2 | 149 |
| Amazon Corretto 8–26 | 14 | 147 |
| Nextcloud Desktop Client | 1 | 128 |
| AdoptOpenJDK 8–16, Hotspot and OpenJ9, JDK and JRE | 20 | 119 |
| Jamf Connect Login | 1 | 109 |
| Rhinoceros 6, Rhino 7, Rhino 8 | 3 | 105 |
| KeyShot 9–2025, each with its Viewer and Network Rendering | 18 | 95 |
| Axure RP 9, 10, 11 | 3 | 88 |
| Sophos Antivirus for Mac, Endpoint for Mac, Endpoint 10 for Mac | 3 | 86 |
| Docker Kitematic | 1 | 85 |
| Komodo Edit 8–12; Eclipse IDE for Rust / for Testers / for Web and JavaScript | 8 | 67 |
| Royal TSX, swiftDialog, Canon UFR II Printer Driver, Google Backup and Sync, Oracle SQLDeveloper, Octory, DisplayLink USB Graphics, YubiKey Manager, Sassafras KeyAccess Client, Citrix HDX RealTime Media Engine, Logitech Presentation, MPEG Streamclip, 3CXPhone, SD Card Formatter | 14 | 302 |

That table is a copy and drifts as Jamf publishes — 111 of the 182 are JDK and JRE lines, which
gain a title every time a vendor cuts a release. The container's own answer does not drift:
`SELECT name FROM jamf_patch_titles WHERE detection = 'extension_attribute' AND bundle_id <> ''`.

## 5. Storage and the summary

The answer is stored per distinct app, not per device, since #67 — `app_catalog` and
`app_catalog_title_matches` (`docs/app-catalog.md`); a device reaches it through
`installed_apps.version_hash`. Per (catalog row, title): `title_id`, `basis`,
`state`, `version_known`, `on_latest`, `installed_version`, `installed_released_at`,
`latest_version`, `latest_released_at`, `first_newer_released_at`, `evaluated_at`; unique per
(row, title); replaced wholesale each time the row is judged; cascades with the catalog row.

On the catalog row — and copied onto every `installed_apps` row with that `version_hash` — derived from the set. **Latest is Kyle's rule: at least one matched title
says the installed version is its current one** — a Firefox ESR user on the latest ESR is
latest although the rolling "Mozilla Firefox" title says behind; Camtasia 2022 on 2022.6.10 is
latest on its line. The title that says so is the reference; otherwise the **rolling title** (the
highest `currentVersion` among the matches) is, so an app behind everywhere shows what the
vendor ships now:

| column | meaning |
|---|---|
| `jamf_title_ids` | the matched titles, fully-evaluated first, then by name |
| `patch_state` | `latest` when any title says so, else the rolling title's state |
| `is_compliant` | any matched title says latest |
| `patch_available` | no title says latest **and** one says `behind` / `unknown` |
| `patch_available_since` | `first_newer_released_at` of the behind title whose first missed update is earliest — Jamf's date, not "when we first noticed" (#68) |
| `releases_missed` | that same title's count of listed versions newer than the installed one; null unless a patch is available |
| `this_version_seen` | Jamf lists the installed version on any matched title |
| `latest_version`, `latest_released_at` | the reference title's |
| `ea_assumed` | any matched title needed an extension attribute the device does not carry (#311) |
| `reference_title_id` | which title `patch_state` / `latest_version` / `latest_released_at` are about (#311) |
| `sentence_title_id` | which title `patch_available_since` / `releases_missed` are about — routinely not the same one (#311) |
| `last_patch_check_at` | when the app was last evaluated (set even when nothing matched) |

All null when nothing matched. `ahead` is its own state: neither compliant nor patch-available.

**#68, the clock (ruled 2026-09-02).** `patch_available_since` keeps the earliest missed
update's date and stays unbounded: Wireshark 4.2.0 reads 2024-01-03, which was 961 days by the
time of the ruling, and that is the honest number. The alternatives were rejected on the record:
the latest version's date resets with every release, so a device two majors behind a
weekly-shipping title never looks 14 days behind; "when LoonInspect first noticed" measures how
long the customer has owned the product; the installed build's age is a fact about the build,
not about a patch. What changed is the sentence, not the data. A surface leads with **"Behind
since 2024-01-03 · 14 releases missed"** — a date does not inflate, and a count grows only when
the vendor ships. Both halves come from one title (the per-line "Wireshark 4.2", whose 4.2.1 is
the earliest miss), never from a fold across titles. The day count stays on the device API for
consumers that want it; buckets and caps are a renderer's business and never ride the wire,
which carries the raw date and the raw integer when `patch{}` ships
(`docs/splunk-wire-vocabulary.md` §5). The posture tape reads the per-title row, not this
column: `patch.pairs_laggard_over_14d` and `patch.pairs_unknown_build` (`docs/posture-snapshot.md`).

The real Mac mini (83 apps) resolves 12 apps to 14 rows: Xcode 26.6 on latest; Camtasia 2022 on
the latest of its line (and behind the rolling title — both kept); Slack, Docker, Zoom, Postman,
Codex, Bambu Studio, Self Service, Wireshark behind with the version known to Jamf; Safari ahead;
PyCharm on its attribute-only title, `ea_assumed`, since §4a. The other 71 apps — 64 of them
under `/System` — match nothing. `tests/test_patch_matching.py` pins exactly that.

## 6. Surfaces

The page renders the whole answer since #313 (2026-09-13). Between #311 and then a Splunk
user could read `eaAssumed` and the two subject ids off an event while the operator on the
page saw two pre-#65 booleans — the odd shape #313 was filed against.

- Devices › Applications › Jamf Patch: "Devices with app" and "Devices on latest" per title
  (distinct devices, tenant-scoped through RLS), sortable; a title page shows devices per listed
  version and how many devices sit on a version Jamf has not listed. **Only titles with
  devices** is ticked by default (#403) and hides titles whose "Devices with app" is 0 — on
  every fleet measured, about 99% of the catalog. The footer says how many it hid, and each
  empty table says which of four states it is in. "With devices" means matched, not
  installed: the titles §3 leaves unconsidered read 0 on every fleet. Since #478 the row
  also carries the title's **app name** and, when LoonInspect derived it rather than Jamf
  publishing it, says so: `GET /api/jamf-patch/titles` and the title detail serve
  `appNameSource` (`jamf` | `kill_apps` | `unnamed`, null on a row stored before #385)
  beside `appName`, and the page marks only the derived case
  ([`app-catalog.md`](app-catalog.md) §2a).
- **One cell, three pages** (`frontend/src/features/catalog/PatchAnswerCell.tsx`, over the
  pure `patchAnswer.ts` the test lane pins): the device page's Jamf Patch column, the
  application record's version spread and the catalog all paint the same thing — the state
  (`latest` / `behind` / `ahead` / `unknown`, four values, so `ahead` is visibly not a
  problem and `unknown` is visibly its own finding), #68's sentence when a patch is
  available, the latest version, and the titles by name linking to their pages. The device
  page folds latest and titles into the cell; the record page folds the titles in beside
  its Latest column, because builds of one app can match different titles; the catalog has
  columns for both.
- **Each half names its title when several matched.** Wireshark 4.2.0 reads "since
  2024-01-03 · 14 releases missed · Wireshark 4.2" beside "latest 4.6.8 · Wireshark": the
  same two subjects §7 put on the wire, shown only when there is more than one title to be
  ambiguous between. On a single-title app the titles line already names it.
- **`assumed`**, a muted marker with a hint after the state, when `eaAssumed` is true —
  the treatment #313 asked for a ruling on, ruled by Kyle on 2026-09-13 as built. Since #67
  every row is judged with no device facts (`docs/app-catalog.md`), so a
  title whose requirements test an extension attribute — Jamf's scoping device for Firefox
  vs Firefox ESR, PyCharm Community vs Professional — reads `assumed` on every row it
  matches. Routine, which is why it is text and not a colour; visible, which is what the
  2026-08-22 ruling asked for. A null (a row judged before #311's column) shows nothing
  and asserts nothing.
- **Applications overview**: one Jamf Patch column at the list's grain — "3 of 12 with a
  patch available" (red), "No patch available" (green), or "Not in Jamf Patch" (muted, and
  deliberately not a zero). The two counts are aggregates over the columns the catalog
  copies onto `installed_apps`, in the GROUP BY the row already costs.
- `GET /api/devices/{id}`: each app carries `jamfTitleIds`, `patchState`, `thisVersionSeen`,
  `latestVersion`, `latestReleasedAt` beside the older compliance fields, and since #313
  `jamfTitles` (the names, resolved per request; an unnamed title is left out of this list
  and stays on the id list), `eaAssumed`, `referenceTitleId` and `sentenceTitleId` — the
  subject ids as stored, on every answered row; the page decides when to show them.
  `GET /api/catalog` rows carry the same three. Note the spelling: `jamfTitleIds`,
  lowercase `Ids`. The `ID` casing rule is wire-only (`docs/splunk-wire-vocabulary.md` §4)
  and this surface is not the wire.
- **The Splunk wire, since #311** (2026-09-04): every one of those columns rides
  `patch.jamfPatch{}` on the app's `device.inventory` sub-event — §7 below.
- The title page's "Test requirements" panel applies the same rule by hand; keep the two
  evaluators in lockstep when either changes.

## 7. The wire (#311)

Ruled 2026-09-04 and built the same day. `patch{}` had shipped one bit since #241 —
`supported`, true when the app matched a title — while every column of §5 sat on the
`installed_apps` rows the producer already held. Kyle raised it off a live event: *"it says
`patch.supported=true` but it doesn't give any kind of source in here… if it is supported it
needs to say from where."*

```json
"patch": {
  "supported": true,
  "jamfPatch": {
    "titleIDs": ["612", "5F6"], "titleNames": ["Wireshark", "Wireshark 4.2"],
    "detection": "inventory",
    "state": "behind", "onLatest": false, "versionKnown": true, "eaAssumed": false,
    "latestVersion": "4.6.8", "latestReleasedAt": "2026-08-11T17:00:00Z",
    "referenceTitleID": "612",
    "patchAvailableSince": "2024-01-03T18:00:00Z", "releasesMissed": 14,
    "sentenceTitleID": "5F6"
  }
}
```

### The three subjects

The block folds §5's columns three different ways, and the keys sit next to each other as if
they were about one thing. They are not:

| Keys | Subject |
| --- | --- |
| `onLatest`, `versionKnown`, `eaAssumed`, `detection` (§4a) | `any()` over **every** matched title |
| `state`, `latestVersion`, `latestReleasedAt` | the **reference** title (§5: the one that says latest, else the rolling title) |
| `patchAvailableSince`, `releasesMissed` | the **sentence** title (#68: both halves from one line) |

On a single-title app that is invisible. On a multi-title app the last two groups are routinely
different titles. Wireshark 4.2.0 is the case to keep in mind:

```
612  Wireshark       currentVersion 4.6.8   behind  missed 25
5F6  Wireshark 4.2   currentVersion 4.2.14  behind  missed 14
```

`latestVersion` reads **4.6.8** off 612 and `releasesMissed` reads **14** off 5F6. Read together
they say "14 releases behind 4.6.8" — true of neither title: it is 25 behind 4.6.8, or 14 behind
4.2.14. Kyle caught it reviewing #312 and ruled the fix on 2026-09-04: **name the subject, keep
the folds.** `referenceTitleID` and `sentenceTitleID` do that, and ride only when more than one
title matched — with one there is nothing to disambiguate and `titleIDs` already names it, so
`mvcount(titleIDs) == 1` is the test a consumer writes rather than a discriminator the block has
to carry. `JamfPatchAnswer` refuses every violation of that rule in both directions, and refuses
a subject naming a title outside `titleIDs`.

The alternative — a per-title `titles[]` array replacing the folds — was weighed and deferred:
`releasesMissed` and `state` per title live only in `app_catalog_title_matches`, so it costs a
query per device (40k a sweep) or a new JSONB column, against two strings on the two-in-eleven
apps that need them. The v1 shape, not the v0 one.

**Six rulings, all Kyle's, 2026-09-04.**

1. **The source is a key, not a value.** §1 already says a connection's own patch provider
   overlays these columns later, and an overlay onto keys that name no source is a silent lie
   about provenance. Under `jamfPatch` two providers can answer at once, each keeping its own
   vocabulary. `patch.sources` was refused for v0 — ~25 bytes on every supported app to name
   the only source there is; it arrives with the second one, additive under clause 1.
2. **`supported` is the discriminator and `false` stays one key wide.** 72 of the real Mac
   mini's 83 apps match nothing, so a `false` padded with nine nulls would make ~87% of the
   highest fan-out object on the wire into padding. It is also how the block satisfies
   additive-only clause 4 without an argument: `supported` is always present and always says
   why the rest is missing. Refused at enqueue if the two disagree.
3. **`ea_assumed` earns a column.** The 2026-08-22 ruling recorded `basis` "so the assumption
   stays visible", and it was visible only in `app_catalog_title_matches` — a reader of a
   Splunk event could not tell a fully-evaluated match from an assumed one, which is the
   outcome `basis` exists to prevent. Folded across the matches (TRUE if ANY title assumed),
   nullable with no backfill, so a row nobody has re-judged says nothing rather than `false`.
   `installed_released_at` was considered and deferred to v1.
4. **No day count, and no `catalogAsOf`.** #68's ruling stands: the wire carries the raw date
   and the raw integer, and buckets are a renderer's business. A catalog generation would be
   ~30 bytes of the same hour on every app on every device, and would be *wrong* on the scoped
   read path — `record_device_apps` is skipped there, so the loaded catalog is not the one the
   row was judged against. Whether it belongs on `loon:run` is open.
5. **Wire only.** `InstalledAppOut` keeps its flat columns; reshaping that surface is
   [#300](https://github.com/LoonSecIO/LoonInspect/issues/300)'s business.
6. **Every scalar names its subject** — `referenceTitleID` and `sentenceTitleID`, on multi-title
   answers only. See "The three subjects" below; this one came out of reviewing the built block,
   not out of designing it.

**Two flat arrays, not an array of objects.** Splunk extracts flat arrays as clean multivalue
fields and `mvzip` / `mvindex` exist to pair them; `titles{}.name` pivots worse at the SPL
prompt. The alignment is the contract, so a name the loaded catalog cannot resolve drops the
whole `titleNames` list rather than shipping a hole or an id in disguise.

**It costs no query.** `copy_answer` writes the answer onto the very `installed_apps`
instances `process_sync` holds, so the producer reads them out of the session's identity map;
title names come from the process-cached `Catalog` that `record_device_apps` refreshed a few
statements earlier (`matching.cached_title_names`). Measured on the real record: **+2.94 KB per
device per sync, 9.0% of what `deviceMeta` alone already costs**, pinned in
`tests/test_patch_wire.py`.

## 8. The org states its patching policy (#116)

Ruled 2026-09-10. An organization has a place to state its own patching policy as typed
text — *"we require every update to the latest version within two weeks, or the latest the
hardware supports if it cannot reach a supported version"* — and it is read where the
evidence is: the header of Devices › Applications › Jamf Patch, above the title list and
the coverage numbers, so an auditor reads the stated policy beside the measured numbers.

- One row per tenant (`patching_policies`), created on first write; `GET /api/settings/patching-policy`
  needs `app:read` like the page and answers an empty statement when nothing has been
  stated; `PUT` needs `system:write`, strips the text, records who and when, and is audited
  as `patching-policy.updated`. Clearing is an empty statement, never a deleted row.
- **The statement is display and evidence context, never a threshold.** Nothing on the page
  is judged against its words, and the page says so beside the text. Fixed-target comparisons
  still require a ruled policy ([`v-never.md`](v-never.md): no invented compliance regimes;
  thresholds are code constants). An org-stated policy is how an org-backed target is
  legitimized, and §8a is that legitimization: rules the organization confirms.
- Served by the API rather than baked into the page, per the macOS-client rule.

### 8a. The rules an organization confirms

Asked for by Kyle on 2026-10-03 (#731): show which versions and devices are not valid under the
policy, with a rule per app where one is needed. A sentence cannot be evaluated, so the page
judges against **rules**, and a rule exists only when someone holding `system:write` confirms
it. Until then nothing is judged and no column is drawn. The defaults below are the builder's,
recorded for Kyle to overrule.

- **A closed vocabulary, which is exactly what the matcher stores** per (build, title)
  (`backend/app/mdm/patch/policy.py`):
  - `maxDaysBehind` — out of policy once a newer release has been listed for more than *N* days.
    The clock is #68's `first_newer_released_at`, so "within two weeks" is 14.
  - `maxReleasesBehind` — out of policy when more than *N* listed releases are newer
    (`releases_missed`); "current or one back" is 1.
  - `maxDaysBehindSevere` — the same clock with a tighter limit, for a build that carries a
    critical or high finding. Built 2026-10-03 for Kyle's own statement, *"Patch high's and
    critical's within 2 weeks, else within 60 days"*: 14 beside 60. It replaces
    `maxDaysBehind` for a severe build and is never longer than it (refused with words).

  Any limit exceeded is out of policy. Only a build Jamf lists that is `behind` is judged:
  `latest` and `ahead` are within, and `unknown` is *not judged*, as it is for
  `patch.pairs_laggard_over_14d`.
- **What *severe* is.** The corpus's stored answer for that exact build: a `covered` row the
  answering epoch wrote, with `critical + high > 0` (`vuln_counts`, §4f of
  [`vulnerabilities.md`](vulnerabilities.md)). It is a fact about the installed build, never
  about its title, and it is the build's findings today — not whether the newer release
  closes them, which the stored answer cannot say per finding. **A build the corpus has not
  assessed is not severe.** It is judged by the ordinary limit, its verdict carries
  `severe: null`, and the page says the ordinary limit applied because nobody assessed it.
  With no corpus answering for the organization at all, the severe limit judges nothing and
  both responses say so (`severityAnswering: false`); the page prints it under the rules. KEV
  is not part of *severe*. Posture › Patch policy's *Patch on a KEV*, a built-in policy
  definition of that reference analysis that superseded its `critical_or_kev` row (#954), sets
  no Jamf Patch rule.
- **Per-title overrides.** A Jamf Patch title may carry its own rule, which **replaces** the
  organization's for that title rather than merging with it, or be `exempt`. Exempt is named
  as not judged and is never counted as within policy. An override is keyed on the Jamf title
  id, the grain the page and the match rows are at; one app under two titles takes two.
- **Stored** as one JSONB document on the tenant's `patching_policies` row
  (`rules`: `default`, `overrides`, and its own `updated_at`/`updated_by`; migration
  `a4d7e1c9b2f3`). NULL is "no rule confirmed".
- **Routes.** `GET /api/settings/patching-policy` carries `rules`. `PUT …/patching-policy/rule`
  confirms or clears the organization's rule; `PUT` and `DELETE
  …/patching-policy/overrides/{titleId}` set and remove a title's own. All three writes need
  `system:write` and are audited as `patching-policy.updated` with the limits.
- **What the API answers.** The title list carries `devicesOutOfPolicy` and `policySource`
  per title. **Null is not zero**: null means nothing judges the title. The title's own
  response carries `policy`: the rule in force, where it came from, and a verdict for every
  listed version and every unlisted version a device is on (`state`, `reason`, `since`,
  `daysBehind`, `releasesBehind`, and `limitDays` and `severe` — which days limit judged it,
  and why).
- **One predicate in two dialects.** `policy.judge` gives a version's verdict in Python;
  `jamf_patch.out_of_policy` counts devices in SQL. `tests/test_patch_policy_db.py` runs both
  over one matched fleet and asserts they agree, with and without a corpus answering. For a
  version a device is on, the page reads *severe* from the same stored rows the count reads
  (`title_build_severity`), so the two cannot disagree about one Mac; for a version on no
  Mac it reads the library, as that version's Vulnerability cell does.
- **On the page.** The list gains an *Out of policy* column once a rule judges something.
  The title page gains a *Patching policy* card (the rule in force, the title's own rule and
  its editor), a *Policy* column in the version table, and out-of-policy bars in the *Devices
  by version* chart, each with the words beside it.
- **Not built.** A posture key for devices out of policy; out-of-policy on the Splunk wire;
  a pinned or minimum version per title; separate limits for critical and for high; a limit
  for exploited findings (Posture › Patch policy's *Patch on a KEV* definition, #954, is a
  reference analysis and sets none); a clock that starts at a
  finding's publication rather than at the newer release.

### 8b. Drafting the rule from the statement (#732)

The rule editor can ask the saved AI provider to read the statement and fill the three boxes
(`backend/app/ai/patch_policy_rules.py`, `POST /api/settings/patching-policy/rule/draft`,
`system:write`). The model maps the statement onto the vocabulary above. It adds nothing to it.

- **No number is the model's** ([`v-never.md`](v-never.md)). Every number a draft carries must
  be one the statement's own words state, read by code (`stated_days`, `stated_releases`); one
  that is not is dropped and the page says so. A time the statement gives only for a special
  case is never the ordinary limit. One time for critical or high findings goes in the box for
  them; two different ones ("critical in 3 days, high in 14"), or a time for exploited,
  zero-day or emergency updates, has no box and stays out. Where the statement has exactly one
  time a box could take and the box is empty, the page names it rather than filling it in.
- **No model-written text reaches the page.** What the limits cannot express comes back as
  codes from a closed list (`hardware`, `os`, `apps`, `process`), each kept only where the
  statement bears it out, and the page words them. `severity` and `no_number` are code's own.
- **A draft is never saved.** It fills the boxes; a rule exists only after Confirm.
- **What leaves the pod** is the instructions and the statement (`policy_statement` in the
  share log), plain, without control tokens, cut at 2,000 characters with a visible marker.
  The gate is the AI layer's: the flag, the consent, one share-log row before the first byte.
- **Measured** on Apple's on-device model (macOS 27 `fm serve`, 2026-10-03, temperature 0).
  With two boxes, over 52 statements: no number the statement does not state reached a draft
  in any; 42 to 44 landed exactly on their label across runs. With three boxes, over 35: none
  again; 31 landed exactly, Kyle's sentence among them (60 and 14). The model itself invented
  a releases limit on about half the statements, put a critical-only time in the ordinary box,
  and obeyed an injected "reply with days 0"; the grounding is what kept all three out. The
  final run's replies are the held-out set in `tests/test_patch_policy_rules.py`.
- **English only.** The grounding reads English number phrases, so a statement in another
  language drafts nothing.

### 8c. Starting a rule from a published requirement (#736)

Many organizations' patch timeline is a clause of a scheme they are assessed against. The rule
editor can start from one: *Start from a published requirement* fills the boxes from a
catalogue entry (`backend/app/mdm/patch/policy_presets.py`, `GET
/api/settings/patching-policy/presets`) and shows what the text requires, how the rule maps
it, and where the two part ways.

- **A starting rule, never a verdict.** The 2026-08-31 scope ruling stands: this product
  evidences what Jamf can observe and attests to no framework. Nothing on the page says an
  organization meets, passes or satisfies a scheme, and
  `tests/test_patch_policy_presets.py` reads the page's copy to hold that.
- **The basis.** A rule confirmed unchanged from an entry records the entry's id
  (`rules.default_basis`), and the page shows *Drawn from …* with the source link. The
  route refuses a basis the limits do not match; editing the rule clears it. A title's own
  rule carries no basis.
- **An entry ships only when its numbers were read from the publisher's own text.** It
  records the document, version, date, section, URL and the day it was read. The id carries
  the document's version, so a revised document is a new entry and an old basis keeps
  naming the text it was drawn from.
- **Each release re-reads every entry** (#809), the way it rules every flag
  ([`BRANCHING.md`](BRANCHING.md) §1.1). Before the tag, for each entry: open its `url` and
  read its `section`; check the numbers against the entry's `rule` and against its three
  paragraphs of page copy (`requires`, `maps` and `differs`, in `frontend/src/i18n/en.ts` and
  `de.ts`); move its `verified_on` to the day you read it; and record in the release notes
  which entries were re-read and when. When the text has been revised, the revised document
  is a **new** entry with a new `id`, admitted like any other, and the old entry stays, so a
  basis recorded against it still names the text it was drawn from; whether the old entry is
  still offered, and what its *Drawn from* line then says, is filed when a re-read first
  finds one. CI fails a pull request that sets `RELEASE` past the newest release tag while an
  entry was read on or before the day of that tag's commit, or on a day still to come
  (`.github/scripts/check_requirement_rereads.py`), unless the release's notes record a
  maintainer's ruling to ship it unread ([`BRANCHING.md`](BRANCHING.md) §1.1).
- **The catalogue today** is one entry. *Cyber Essentials: Requirements for IT
  Infrastructure* v3.3 (NCSC, April 2026), Security update management, read 2026-10-03 and
  again 2026-11-18 for v1.2.0, 2026-11-23 for v1.3.0, 2026-11-27 for v1.4.0 and
  2026-11-30 for v1.5.0. Re-read for v1.5.1 on 2026-12-01 UTC and for v1.5.2 on 2026-12-05.
  v1.6.0 carried that reading forward, as did v1.6.1 by ruling of 2026-12-12.
  We rechecked the requirement on 2026-12-16 for v1.7.0, 2026-12-17 for v1.7.1,
  2026-12-22 for v1.8.0, 2026-12-23 for v1.9.0, 2026-12-25 for v1.9.1 and 2026-12-27 for v1.10.0.
  Each reading confirmed the same deadline in
  [control 3, pages 17–18](https://www.ncsc.gov.uk/sites/default/files/2026-11/Cyber-Essentials-Requirements-for-IT-Infrastructure-v3-3.pdf#page=18).
  Updates are due within 14 days of release if the vendor rates the issue critical or high
  risk, the CVSS v3 base score is at least 7 or the vendor gives no severity. The preset
  applies `maxDaysBehind: 14` to every update because the severe limit alone would miss
  builds with no reported severity. The English and German guidance still matches.
- **Not admitted, and why** (the record is #736): PCI DSS v4.0.1 6.3.3, because the
  standard could not be read (the document library needs a licence acceptance) and
  secondary accounts say v4.0.1 narrowed the one-month deadline to critical only; the ASD
  Essential Eight, unverified and needing application classes a rule does not have; CIS
  Safeguard 7.4, a monthly cadence rather than a deadline per release.

## 9. Not here (follow-ups)

Re-evaluating matches when the hourly catalog sync changes a title — since shipped:
`hourly_jamf_patch_sync` re-judges every tenant's catalog after each sync
(docs/app-catalog.md §3, item 2). Still follow-ups: change-log entries for "fell behind" /
"patch available"; device-level titles ("Apple macOS …" — is the device on the latest macOS);
fleet findings. (The vulnerability column on the title page is built: `docs/vulnerabilities.md` §4g.) From #311: `installedReleasedAt` on the wire
(the build's own release date — stored as `app_catalog.released_at`, not copied to
`installed_apps`), `patch.sources` the day a second provider exists, catalog generation on
`loon:run`. The UI renders what the wire carries since #313 (§6); what it does not yet
do is sort or filter the Applications overview by the patch column.
