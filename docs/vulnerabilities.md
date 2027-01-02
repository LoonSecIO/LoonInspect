# The vulnerability contract

Status: **ruled; the wire block is built and the corpus now arrives by the exchange** ·
Ruled on [#113](https://github.com/LoonSecIO/LoonInspect/issues/113): the corpus cut and
`assessment` on 2026-09-01, the four naming and lifecycle items on 2026-09-02; the
delivery of the corpus re-ruled 2026-09-10 (§2) · Wire keys obey the frozen vocabulary in
[`docs/splunk-wire-vocabulary.md`](splunk-wire-vocabulary.md)

> **v2 design and default-off development preview (2026-09-20):**
> [The contribute-or-pay design](vulnerability-service-v2.md) supersedes the access
> and tier rulings in §8: equal core intelligence through contribution or payment,
> independent consent, and continued use of acquired intelligence after expiry.
> It also replaces the singleton epoch with tenant-selected releases. Existing
> implementation descriptions below describe the default path. The `VULN_TENANT_SELECTION`
> preview implements retained selections and evidence; its concurrency behavior and
> remaining activation gate are recorded in [the validation record](vulnerability-scale-validation.md).

**Posture › Vulnerabilities** opens [Patch policy](patch-policy.md) for readers with
`app:read`. Use it to compare update schedules for a reference Mac. **Current findings**
(`vuln:read`) shows the installed builds assessed against the organization's corpus.
The two tabs use separate data. A policy projection cannot establish which CVEs are open
on a particular Mac. For a missing tab or a corpus awaiting assessment, see
[troubleshooting.md](troubleshooting.md) §18.

This document exists because the vulnerability design lived in a session record and two
issue comments, and a contract that lives only in a session record is one that gets
re-argued by whoever builds it. Everything below is a decision with an argument.

**What is built, as of 2026-09-10** ([#249](https://github.com/LoonSecIO/LoonInspect/issues/249),
[#251](https://github.com/LoonSecIO/LoonInspect/issues/251),
[#248](https://github.com/LoonSecIO/LoonInspect/issues/248)): the summary block of §4 in
full — every key, the presence rules, the cap, the clock and the sentinel — plus the
lookup seam it reads (`VulnCorpus` in `app/core/vuln.py`), **the UI half** (the same block
on the REST responses that carry installed apps, and the three states rendered distinctly
with `corpusAsOf` beside them, §4g), and **the library behind the seam**: #248 loads a
published corpus epoch from the data-sharing exchange into a global table pair and answers
from stored rows (`app/core/vuln_library.py`).

A container with no epoch imported is still exactly what it was: `loaded_corpus()` answers
`NO_CORPUS`, every app on every device reads `assessment: off`, and the snapshot is
byte-identical to the one #241 and #242 shipped — asserted, not claimed
(`backend/tests/test_vuln_block.py`). So does a **tenant** whose data-sharing tier is
`off`, even where the pod holds an epoch: that is #281's Option A, read at the grain a
multi-tenant pod actually has (§8, ruled 2026-09-11).

The per-build join at judge time — the stored answer on `app_catalog` and
`installed_apps` ([#381](https://github.com/LoonSecIO/LoonInspect/issues/381)) — is built
as of 2026-09-11 (§4f), and so are the four posture keys that count it
([#250](https://github.com/LoonSecIO/LoonInspect/issues/250), §7). §10 tracks the rest.

The block it rules is `vuln{}` — LoonInspect's own answer about an app Jamf reported,
riding that app's sub-event beside `patch{}`. It is the highest fan-out object the
product emits: one block per app, per device, per sync. Every name here is paid for at
that multiple, and under additive-only every name here is permanent.

---

## 1. The legal condition, stated rather than assumed

#113 was raised with a condition attached: an in-flight repository holds an API gateway
and a dataset exposing the start of this data, and an open question about data sourcing
makes using it conditional. The ruling states the condition instead of designing around
a dataset that may not be available.

> **The condition.** The NVD-derived dataset and its gateway may be read by a shipped
> LoonInspect artifact only once the data-sourcing question is resolved in writing.
> Until then no shipped artifact reads it, and nothing in this contract assumes it
> exists, when it arrives, or in what form.

> **Resolved 2026-09-11.** The corpus a shipped container reads is derived only from
> public sources: NVD's CVE and CPE data and CISA's Known Exploited Vulnerabilities
> catalog — both works of the United States government — and the identifiers in Jamf's
> public patch catalog, which enter the corpus only as SHA-256 content keys (`key_title`,
> `key_full`, `app/core/content_keys.py`); no Jamf name, version, or release date is
> redistributed in the corpus. The legacy NVD dataset and its gateway named above are not used.
> Delivery is a LoonSec-hosted signed link handed to consenting instances on the daily
> data-sharing exchange. NVD's API terms ask that products display the notice *"This
> product uses the NVD API but is not endorsed or certified by the NVD."*; it is shown
> wherever NVD-derived data is shown, and the README carries it.

**Nothing in this document depends on that answer**, because the corpus this contract
describes has never been the dataset the condition names. Resolved above: it now arrives
by the daily data-sharing exchange, compiled from public sources and delivered to
consenting instances (§2, §8). If the legacy dataset's own sourcing question later
resolves in its favour, it would enter as a *bigger corpus* — an additive change to the
data, never a change to the wire. If it resolves against, nothing written here has to be
unsaid, because nothing written here claims a detection.

What the condition does gate is scale, not shape. That is the whole reason these
namings were worth taking inside the freeze window: **the vocabulary is the part that
freezes, and it freezes independently of the data.**

## 2. What v0 is

Ruled 2026-09-01, against AI-over-inventory for the last v0 feature slot. CVE won on one
argument: **CVE has a clock and AI does not.** The four `vuln.*` posture keys (§7) —
reserved when this was ruled, active since 2026-09-11 — start a tape that cannot be
backfilled; an AI summary is worth the same whenever it ships, and is *better* after CVE,
since the version-diff narration's payload is the CVE delta.

| | v0 | Not v0 |
| --- | --- | --- |
| Corpus | **Arrives by the exchange** — a Jamf-derived epoch compiled by LoonSec from public sources (§1), published complete once a day as a signed link (ruled 2026-09-10; #248 loads it) | The nightly NVD→corpus scan itself |
| Join | Local hash-join, in the container | Any call to a vulnerability gateway |
| Refresh | Daily, when the published signature moves; stamped in `corpusAsOf` | — |
| Half | Container↔cloud: the exchange response's `corpus` pointer, and the `verdicts` slot beside it — still reserved, still unparsed, and a **separate channel** from the corpus (`backend/app/core/sharing.py`) | The compiler, which lives outside this repo, touches no container and breaks no contract |

**Amended 2026-09-10.** The v0 cut named a static set of ~100 titles, hand-refreshed in
the image. The corpus went back to v1 on 2026-09-03 with the container half already built
and inert, and it returns in the shape ruled on 2026-09-10: **complete, once a day, as its
own consent-gated channel on the data-sharing exchange, downloaded only when its signature
moves, joined locally.** Two things that ruling changes and nothing else: the corpus is no
longer hand-refreshed, so `corpusAsOf` moves on its own; and the container reads a
published format rather than one this repository defines
(LoonVD-Internal's `sharedAssets/contract/epoch.md`, `epoch/1`). Wireshark is still in it —
it is the standing fixture, and it is the one row of the committed test epoch that is real.

The split is contract versus internal. The container half ships in v0 because it cannot
be added to containers already in the field; the scan half lands after the flip because
it can.

**Built, as of 2026-09-11.** Every row of the v0 column above is on `main`, and nothing
ruled above has been re-argued to get there. The loader behind the seam and its
per-tenant fail-closed gate ([#384](https://github.com/LoonSecIO/LoonInspect/pull/384)),
the local join that judges a build once and copies the answer onto its devices
([#389](https://github.com/LoonSecIO/LoonInspect/pull/389)), the four `vuln.*` posture
keys ([#390](https://github.com/LoonSecIO/LoonInspect/pull/390)), the one source seam the
patch catalog is read through ([#388](https://github.com/LoonSecIO/LoonInspect/pull/388)),
and §1's resolution with the NVD notice it carries
([#387](https://github.com/LoonSecIO/LoonInspect/pull/387)). §10 holds the per-issue
record, file by file. The scan half has run: outside this repository, the compiler
produced its first epoch on 2026-09-11, and its Wireshark 4.2.0 row carries the same 17
ids the committed fixture epoch was derived by hand to hold — which is what the fixture
was for.

**Delivered in production.** Each day's corpus is published to the production service, and an
instance that shares data loads it through its daily exchange. Read on 2026-12-22: an instance
on the default service address held the epoch of 2026-12-21, 32,326 rows across 661 titles. An
instance with sharing off, or one whose first exchange has not run, reads `assessment: off` for
every app, the same block, byte for byte, that a container with no epoch has always emitted (§4a).

**Wireshark must be in it.** It is the standing vulnerability fixture and also a Jamf
Patch title, which makes it the one app that exercises `patch{}` and `vuln{}` in the same
event. Which titles the compiler covers beyond it is the compiler's business — install
prevalence in the Jamf catalog, not name recognition — and the container's job is to say
honestly where the coverage ends, which is what `unknown_app` and `corpusAsOf` are for.

## 3. Which sourcetype an enriched app carries

`loon:jamf:mac:app`. The summary is an **inline enrichment** — it rides the app's own
sub-event, the way `patch{}` and `alert{}` do
([`wire_vocabulary.py`](../backend/app/core/wire_vocabulary.py) `ENRICHMENTS`), so an app
does not become a different kind of event by being assessed.

`loon:jamf:mac:app:vuln` is minted and reserved for the **lifecycle records** of §6 —
one event per finding transition, not one per app. This is what §1 of the vocabulary doc
means by *"the trailing compound survives"*: `*:vuln` finds every lifecycle record
across every subject and every vendor, and it does not accidentally collect the whole
app inventory along with them. #249 built the summary and stamped nothing: the string
stays minted with no writer
([`splunk-wire-vocabulary.md`](splunk-wire-vocabulary.md) §7), the fan-out's registry
drift test is untouched, and a populated `vuln{}` rides `loon:jamf:mac:app` exactly as an
empty one did.

Stated because the alternative reading is available and wrong: if the summary took the
compound sourcetype, then an app carrying both `patch{}` and `vuln{}` would need
`loon:jamf:mac:app:patch:vuln`, and a customer's `props.conf` would grow a stanza per
combination of enrichments. Sourcetypes are permanent; combinatorial sourcetypes are
permanently wrong.

## 4. The summary block

**Every number in the block is scoped to this app on this device.** Never the fleet,
never the app across the fleet. An analyst reading `vuln.counts.total` is reading one
install.

| Key | Type | Meaning |
| --- | --- | --- |
| `assessment` | `covered` \| `unknown_app` \| `off` | Whether this app was assessed at all. Always present. |
| `corpusAsOf` | date | The corpus generation this answer came from. Present when `assessment` is `covered` or `unknown_app`. |
| `counts.total` | int | Active findings against this installed version. |
| `counts.kev` | int | Of those, findings on CISA's KEV list. Not a severity band. |
| `counts.severity.critical` \| `.high` \| `.medium` \| `.low` | int | Findings by the corpus's severity band. |
| `daysOldestPublished.total` | int | Days since the publication date of the oldest active finding. `-1` = none. |
| `daysOldestPublished.severity.critical` \| `.high` \| `.medium` \| `.low` | int | The same, per band. `-1` = none. |
| `vulnIDs` | list of strings | The finding ids, capped, priority KEV → severity → recency. |
| `vulnIDsTruncated` | bool | Whether the cap bit. |

**Bands do not have to sum to `total`.** A finding the corpus carries with no severity
score is counted in `counts.total` and in no band. Said out loud because the obvious
`stats sum()` over the four bands is a number that silently under-reports otherwise.

**A clean bill is `assessment: covered` with `counts.total: 0`**, an empty `vulnIDs`,
and `-1` in every `daysOldestPublished`. That is honest precisely because `covered` says
we looked.

**What each answer costs.** Measured 2026-09-03 on the real fixture (one Mac mini, 83
apps), as compact JSON, per app: **20 bytes** to say `off`, **54** to say `unknown_app`
with a date, **1,067** to say `covered` at the full fifty-id cap. As a Splunk request of
107 sub-events that is 84,135 bytes today, 86,957 if every app were `unknown_app`, and
171,036 — 2.03× — if every app were `covered` at the cap. All three are far inside the
900,000-byte request setting, and the third is the number #248 turns on; the arithmetic
lives in `backend/tests/test_vuln_block.py` so nobody discovers it in the field. The 20
bytes are also the answer to *why say `off` at all*: `vuln.assessment=off` extracts to a
Splunk field and `{}` does not.

### 4a. `assessment`, and why absence is legible here

Ruled 2026-09-01: a small corpus is only honest if its edge is countable. An app LoonVD
does not know reads `unknown_app`, dated — **never zero vulnerabilities**. An unlicensed
or unconsented pod reads `off` and leaks nothing.

The encoding follows from that ruling rather than restating it: **under `unknown_app`
and `off`, the counts, the days and the id list are absent, not zero.** Shipping
`counts.total: 0` beside `assessment: unknown_app` hands a careless
`stats sum(vuln.counts.total)` a clean bill for a fleet nobody assessed — the exact
failure the `assessment` vocabulary exists to prevent, one layer down from where it was
prevented.

This is the one place the block's absences do not mean what additive-only clause 4 says
absences mean (*"the event predates the key"*), and the reconciliation is mechanical:
**`assessment` is always present and always says why.** An absence next to a
discriminator that explains it is not the ambiguous absence clause 4 protects against.
The product already runs this doctrine one layer down — the posture tape's *"absent
means 'did not apply', never zero"* ([`posture-snapshot.md`](posture-snapshot.md)) — and
`patch.supported` is the same instinct in bool form: always present, so a search can
`NOT` it.

Under `off` the whole block is `{"assessment": "off"}` — what
[#241](https://github.com/LoonSecIO/LoonInspect/issues/241) stamped on every `app` item of
the `device.inventory` snapshot at enqueue and
[#242](https://github.com/LoonSecIO/LoonInspect/issues/242) copies through to the app
sub-event. Since [#249](https://github.com/LoonSecIO/LoonInspect/issues/249) it is no
longer a constant but the answer the seam gives when no corpus is loaded
(`app/core/vuln.py`, `NO_CORPUS`), which is still every app on every device until #248
lands. **The three states' presence rules are refused rather than documented**:
`VulnEnrichment` (`app/schemas/payload.py`) is typed to the closed set of assessments and
validates, in both directions, that `corpusAsOf` rides `covered` and `unknown_app` and
that the counts, the days and the id list ride `covered` alone — so a producer cannot
ship `counts.total: 0` beside `unknown_app` even by accident.

### 4b. Values are not camelCase, and `unknown_app` is not a typo

The casing law is scoped to **keys** ([`splunk-wire-vocabulary.md`](splunk-wire-vocabulary.md) §4).
Wire *values* were never camelCase — `event` carries `device.inventory`, `level` carries
`high`. `unknown_app` is the founder's word, on the record on #113 and again in #241's
ruling table, and it stays exactly as spelled. Pinned here so a later conformance sweep
does not "fix" a ruled value into `unknownApp` and break every saved search that names
it.

### 4c. `-1` means never

Ruled 2026-08-25 and unchanged: `daysOldestPublished` keys are **always present and
always int** when the block is populated, with `-1` for "no finding in this band". Fixed
schema, so a non-Splunk consumer — the macOS client, a warehouse — never casts `None`;
the Splunk idiom is `>= 0 AND`, and it goes into every shipped example and dashboard.
The decisive argument is additive-only clause 4: absence is already reserved to mean
*the event predates this key*, so it cannot also mean *never*. A vocabulary that needs
to say "never" says so with a sentinel.

The invariant, in both directions:

```
daysOldestPublished.severity.X >= 0   ⟺   counts.severity.X > 0
daysOldestPublished.total       >= 0   ⟺   counts.total       > 0
```

The sentinel is minted in the HEC-shaping seam. The canonical layer keeps `None`, and
other destination dialects may render it natively — SQL `NULL`, for instance.

Built that way (#249): the stored outbox payload and every non-Splunk destination carry
`null`, and `app.core.vuln.mint_hec_sentinels` — called from `app/core/hec_fanout.py` and
from nowhere else, so no second dialect of `-1` can grow — rewrites them on the way into
the sub-event. The invariant above is asserted at enqueue by the model, not left to the
producer.

### 4d. `daysOldestPublished`: the clock, and why the key says which clock

**Basis: days since the finding's publication date.** Ruled 2026-09-01, and it is #68's
ruling in a second domain, deliberately: the world's clock measures exposure, our clock
measures how long the customer has owned LoonInspect. Under a hand-refreshed corpus a
knew-about-it basis is actively perverse — first-detected collapses onto the
corpus-refresh date for the whole backlog, so every fleet would look *better* the slower
we refresh. The number would measure our cadence, not their exposure.

The other reason it wins is recoverability. Because the wire is a snapshot stream, a
finding's first appearance in the customer's own index **is** first-detected-in-tenant,
computable in SPL from data they already hold, with zero server state. Publication
cannot be reconstructed from anything the customer has; it has to be shipped. Ship the
one that cannot be recovered.

**The basis is in the key name**, ruled 2026-09-02. A bare `daysOldest` would repeat,
permanently and in a frozen contract, exactly the `days_since` ambiguity that
[`splunk-event-shaping.md`](splunk-event-shaping.md) records as asked and never
answered. "Oldest" names the aggregation; "published" names the clock; a frozen key
needs both. It also leaves `daysOldestDetected` free as an additive sibling if
remediation-SLA scoring is ever wanted — additive-only working as designed rather than
as an excuse.

**This places one requirement on the corpus format:** a detection record must carry a
publication date. The format is still provisional, so this ruling is asking for the
field before the format sets, which is cheap now and a migration later. #249 turned the
requirement into a type: `app.core.vuln.VulnFinding` has no constructor without
`published`.

**Which "today" the days are counted from** — assumed 2026-09-03, pending ratification,
per [PR #279's verify pass](https://github.com/LoonSecIO/LoonInspect/pull/279#pullrequestreview-5107281104):
**on the wire**, the snapshot's own `occurredAt`, never the wall clock. The builder is
pure and clock-free, and a delivery is retried against the stored row up to ten times —
so a day boundary crossed between attempts must not change the bytes. **The zero floor is
the same pending assumption:** a publication date later than the event (a snapshot
replayed out of the retention window against a corpus refreshed since) reads `0`, never a
negative, because a negative would collide with the sentinel.

**There are two clocks, and that is the design** — assumed 2026-09-03 by #251, pending
ratification, per [PR #283's verify pass](https://github.com/LoonSecIO/LoonInspect/pull/283#pullrequestreview-5107525423).
The clause above is scoped to the wire because a Splunk event is a **historical record**:
it says what was true when that snapshot was taken, and it must say the same thing on
every one of its ten retries. A page is not a record. It answers *how old is this finding
now*, for a person looking now, so the read path (`app/core/vuln_read.py`) counts from
today's UTC date.

The consequence, said out loud rather than discovered: **the same app on the same day can
read a different `daysOldestPublished` in Splunk than on the page.** The difference is
*not* the sync gap. It is the age of the newest snapshot for that device — bounded by the
check-in cadence for a healthy device, and **unbounded once a device stops checking in**,
because the event's clock stops with it while the page's does not. A device dark for a
year shows a year's difference, and that is the honest pair: the event is still a true
record of a year ago, and the page is still the true age today.

Making the page reuse the snapshot's clock was the alternative and it loses on the same
argument §4d already makes about corpus refresh: it would date the page to the last sync,
so a fleet would appear to age more slowly the worse its check-ins are — the number would
measure our collection, not their exposure. Making the event use the wall clock loses on
retry-stability, which is what the clause above exists for.

**No sentinel arithmetic changes.** Both clocks floor at zero and both leave `None` for
*never*; only the basis differs.

**The reserved sibling now exists — on the page, not on the wire** (#591, over #590's ledger).
*Seen here* sits beside *Oldest published* in **Current findings** and reads days since the oldest
**open** `device_findings` row on that build; the Lookup page reads the same store per id, as first and
last detected. `published` is the world's clock, `seen here` **this pod's first observation of the
finding on a Mac**, bounded by the tenant's own history — which is the point: a tenant thirty days old
reads 900 in one column and at most 30 in the other. It stays off the wire because `daysOldestDetected`
is a frozen-vocabulary amendment under #188's procedure, and because an event is a record of a moment
while this is a store's state. **Absent is not zero here either:** a build with no ledger row prints a
dash (`troubleshooting.md` § 18 step 12).

### 4e. `vulnIDs`, and the name that was rejected

Ruled 2026-09-02. `cve_l` was named when the list held CVEs; under the ruled namespaces
(§5) it holds mixed prefixes from day one, so the name would ship as a lie at v1. The
`_l` multivalue-hint suffix is add-on-era convention that appears nowhere else in this
product's vocabulary, and snake_case lost to #188 regardless.

`vuln.vulnIDs` stutters, and that is the cost of the ruling rather than an oversight.
The bare leaf `vuln.IDs` reads better in nested SPL and survives nothing else: Splunk
admins flatten, alias, and paste fields into lookups, and an `IDs` that has left its
block identifies nothing. Five characters buy immunity to every one of those. `cveIDs`
was rejected on accuracy — the v0 corpus is public-sources and yields mostly real CVE
ids, which makes the name comfortable exactly until the first `LoonVD-` id ships inside
it, at which point it is permanent and wrong.

**The cap is not a wire key.** ~50 ids, priority KEV → severity → recency, and the
number stays a server-side knob that can move any time — which is only true because
`vulnIDsTruncated` exists to say when it bit. The list is load-bearing for
summary-tier customers: with no fan-out, *"is CVE-X on my fleet"* is answered from this
list alone.

Built as `VULN_IDS_CAP = 50` in `app/core/vuln.py`, with the ordering done there rather
than asked of the corpus — the cap and the priority that protects it are one decision.
**The cap never touches the counts**: `counts.total` is every active finding, so a
truncated list under-names findings and never under-reports them. Two orderings the
contract leaves open are labelled as assumptions in the code: *recency* is read as
most-recently-published first, and a finding the corpus carries with no severity score
sorts after `low` — counted in `total`, never dropped.

**And the list is searchable in the product** (#533). `GET /api/vulnerabilities/{vulnID}` and
Posture › Vulnerabilities › Current findings answer *is CVE-X on my fleet* from these same lists — the tenant's
served rows a Mac carries whose `vulnIDs` contains the id, one row per build — so the question
the summary tier answers in Splunk is answerable in-app too. **The cap is what bounds that
answer**: an id past a row's cap is counted in `counts.total` and named nowhere, where no lookup
can find it. So the response carries `truncatedBuilds`, how many of those rows were cut, and the
page prints it beside every answer including an empty one — which is what keeps *nothing found*
from reading as *not on your fleet*, and what keeps moving the cap free.

### 4f. The corpus interface: what `findings()` answers

`VulnCorpus.findings(key_title=…, key_full=…)` (`app/core/vuln.py`) is three-valued, and
the value **is** the `assessment` vocabulary of §4a — #248 must read it exactly this way:

* **`None`** — the corpus does not know `key_title` at all, OR it has not itself
  positively assessed *this exact `key_full`*. `unknown_app`.
* **`()`** — the corpus knows `key_title` **and has positively assessed this exact
  `key_full`**, with no active findings against it. `covered`, a clean bill, because
  `covered` says we looked at this build specifically.
* **a non-empty sequence** — `covered`, with the findings this module derives into
  counts, days and `vulnIDs`.

**`()` means positively assessed; every other case means `None`.** This is the hash-join
trap named on [PR #279's verify pass](https://github.com/LoonSecIO/LoonInspect/pull/279#pullrequestreview-5107281104):
for a corpus keyed on `(title, build)` hashes, a known title with no stored hash for
*this exact build* is the common case — most builds of a well-known app were never
individually scanned — and answering `()` there is a `covered` clean bill for a build
nobody assessed, §4a's failure one layer down. `vuln_block` cannot tell an unassessed
build from a positively clean one; both arrive as `()`. So `findings()` must not default
to `()` (a `dict.get(key_full, ())` reads exactly like a positive clean bill) — it must
answer `None` unless it can name the assessment that produced the empty result.

**The published corpus expresses that with a row, not with an absence** (#248): an
assessed-and-clean build ships as a *row* carrying an empty id list and zero counts, and a
build nobody assessed has no row at all. So the loaded library answers `None` for a
missing row, always — and `()` never arises from a lookup that missed.

**And nothing beside a row may upgrade a missing one** — ruling R-D, 2026-09-11, which
withdrew a branch this document previously expected #381 to build. The published format
carried an assessed-titles object whose stamp, compared against the pod's own Jamf catalog,
would have turned a rowless build of a compiled title into a positive clean bill. Two
measurements from the Jamf enumeration killed it, and either is sufficient: Jamf publishes
one patch title per *version line*, so one `key_title` is shared by **sixteen** of the
catalog's seventeen Wireshark titles and there is no single stamp to compare against; and
the container's own `app_catalog_versions` (72,879 rows) and the compiler's enumeration of
the same catalog (78,109) are not the same set, so a pod can hold a build the compiler
never saw — and under the withdrawn rule that build would have read **clean**, silently.
The titles object is now coverage metadata, keyed on Jamf's `title_id` with `key_title` as
a non-unique index (`vuln_library_titles`), and the read path does not consult it at all.

> **The second measurement's arithmetic is historical since 2026-09-16.** [#386](https://github.com/LoonSecIO/LoonInspect/issues/386)
> admitted the 182 EA-only titles the container was dropping, and those titles are what that
> difference was made of, so the two enumerations of one catalog now agree. **R-D stands on
> either half** — the first measurement is sufficient by itself, and the container still holds
> builds no enumeration saw: an app Jamf publishes no title for at all, and every release cut
> since the corpus was compiled.

**A fourth answer, added 2026-09-10 and additive to the three above: an `AssessedBuild`**
— one stored row's precomputed aggregates. The `VulnCorpus` protocol's member set does not
widen (still `as_of` and `findings`, so every corpus written against the two-member
interface is unchanged); only the return type does. It exists because the corpus ships a
**capped** id list beside **uncapped** counts: `counts.total` and the oldest publication
date in a band whose id the cap dropped are not recoverable from the list, so recounting
the list would under-report — §4a's failure wearing a plausible number. `vuln_block`
reports what the corpus counted, and keeps exactly two things for itself, because both
depend on something a stored row cannot know: the day arithmetic (the event's own clock,
§4d — a row carries absolute dates and never an age) and the cap (`VULN_IDS_CAP`, this
container's knob, §4e — a longer published list is trimmed here and says so).

**The join key, on both sides.** The corpus key is `app.full(name, bundleId,
shortVersion, None)` — the fourth slot is `None`, and the short version goes in the
*version* slot, because Jamf's patch catalog and NVD both speak the short version and
neither speaks a bundle version. The container pins that: `normalize_computer` sets
`short_version=None` on every app it builds from Jamf's inventory
([`backend/app/mdm/jamf/client.py:813`](../backend/app/mdm/jamf/client.py#L813)), the
catalog index hashes the same tuple
([`backend/app/catalog/index.py:75`](../backend/app/catalog/index.py#L75)), and
[`backend/app/mdm/snapshot.py:233`](../backend/app/mdm/snapshot.py#L233) already warns
that the two sides diverge silently if that pin ever moves. **A source that carries a
bundle version never hashes it into this key**. It may go into the prevalence key, and it
forms a second question of its own (*A Mac's exact build*, below), because a corpus keyed on a field its own sources cannot see would answer
`unknown_app` for every app on every device and nothing would say why. That is the whole
failure mode of a drifting key: it is not a counting bug, it is a silent false negative in
vulnerability matching (`docs/data-sharing.md`, "The key scheme"), and it is why
`backend/tests/test_vuln_library.py` asserts the fixture epoch's keys against this
repository's own `content_keys` rather than trusting them.

**A build carried under another name is the same build.** Ruled 2026-12-25. The key hashes the
app's name, so a copy named "Wireshark 2.app" asked about a key nobody publishes and read
`unknown_app` for a build the corpus holds, and so did every Mac still carrying an app's old
name after Jamf renamed its title. The name was never part of the corpus's claim: an epoch is
compiled per bundle ID, and every name Jamf lists for a bundle ID and version gets the row that
bundle ID and version earned. So where a build's own key has no row, the join looks for one
under the names `app_catalog_versions` lists for its exact bundle ID and exact version
(`app/core/vuln_names.py`). Four limits keep that a lookup and not a guess:

- **A build's own row always answers first.**
- **Every listed name must have a row, and the rows must agree.** One bundle ID can carry two
  products. A listed name with no row, or two rows that differ, leaves the build `unknown_app`.
- **Mac builds read by their short version only.** That is what Jamf's catalog lists. A row for
  another platform, or one carrying both version strings, is asked under its own key and no other.
- **An exact version, never a near one.** A version Jamf does not list stays `unknown_app`.

R-D stands: a row is still the only thing that means "assessed". The app's own keys do not change,
on the row or on the wire. The same lookup answers for the release an update would install, below,
and for a [Fleet target version](fleet-catalog.md#migration-detail). Because Jamf's list of names
can now move an answer while the epoch stands still, an installed row's copy is compared on the
whole answer, not on its epoch.

**A Mac's exact build is asked about first, then its short version.** A Mac app has two version
strings. The short one (`CFBundleShortVersionString`, 4.77) is the one Jamf's catalog and most of
NVD use, and the key above is formed from it. The long one (`CFBundleVersion`, 4.77.24121924) names
the build. When a fix landed between two builds of one short version, no single answer is true of
4.77, so an epoch has no row for it. It can still have a row for each build, keyed
`app.full(name, bundleId, longVersion, shortVersion)`: the same v1 tuple, with both version fields filled.

So `installed_apps` keeps the long string (`bundle_version`) and that key (`key_exact`), and a row
in the epoch under it is the answer for that Mac. With no such row the short version's answer
stands, as before, and with neither the build is `unknown_app`. Five limits:

- **Only where the record gives both strings, and `version` is the short one.** Jamf Pro 11.31 and
  Addigy do. An older Jamf server does not, and its Macs are asked about by the short version alone.
- **Two copies of an app on one Mac with one short version and different long strings are asked about
  by the short version.** They are one row, and either build's answer would be a claim about the other.
- **The app's other keys do not move**: not `version_hash`, `key_title`, `key_full` or what data
  sharing sends ([#383](https://github.com/LoonSecIO/LoonInspect/issues/383)). A Mac that is rebuilt
  under an unchanged short version keeps its row and gets a new answer on it.
- **The exact key has no list of other names**, so a renamed copy falls through to its short version
  and the rule above.
- **The answer is the Mac's, not the version's.** It shows on the device page, in the events and in
  the Devices list's findings filter. Catalog, Vulnerabilities and the posture counts hold one answer
  per short version, so there the same version still reads outside the corpus
  ([`troubleshooting.md`](troubleshooting.md) §5).

**Where the answer lives, and when it is judged** (#381, built 2026-09-11). The join runs
**once per distinct build** and the answer is a column, not a lookup: `app_catalog` carries
`vuln_assessment` and the four aggregates, and every `installed_apps` row carrying that
build carries a copy — written by the same `copy_answer` that already copies the Jamf Patch
answer. The judge-time statement is one `UPDATE … FROM` per epoch per tenant, outer-joining
the tenant's catalog rows to `vuln_library_rows` on `key_full`, so a fleet of forty thousand
Macs costs a pass over its few thousand *builds* and a device page with 250 apps issues no
per-app lookup at all. `assessment: off` is the one state that is never stored: it is the
gate's answer at read time (§8), so a tier flipped either way changes what is *served*
without rewriting anything, and a tenant whose tier is `off` carries no corpus-derived
column at all.

**Two clocks, two signatures.** `evaluated_signature` names the Jamf catalog a row was
judged against and `vuln_signature` names the corpus epoch; a row is re-judged when either
moves, and the expensive pass — the one whose cost grows with the tenant — re-runs only its
own half: a new epoch does not re-run title matching. (A catalog sync re-writes the join's
six columns for the rows it re-matched, whatever their epoch. That is one statement over
rows already in hand, and it is deliberate: a scope handed to the judge is re-judged
unconditionally, which is what makes *Refresh* the repair for a stored answer that will not
parse.) An answer whose `vuln_signature` is not the epoch now answering is **not served
under that epoch's `corpusAsOf`**: it reads `unknown_app` until the next pass rewrites it,
because counts from one epoch under another's date is precisely the silent staleness the
stamp exists to prevent.

**And the next pass is the import itself** (#554, 2026-09-18). The exchange that installs
a new epoch runs the epoch half of the refresh — `judge_vuln(None)` and the copy, one
statement each — for every operational organization on the box before it returns, so the
window in which every row reads `unknown_app` is the seconds the join takes rather than
the hour to the next refresh. Until that landed, every corpus arrival blanked the
Vulnerabilities page until the hourly job: the answers were stored, stamped with the
previous epoch, and nothing served them. The hourly refresh stays as the backstop, and a
re-judge that fails for one organization is one logged line naming the repair
(`vulnerability answers NOT re-judged after import`), never a failed exchange.

**The copy reaches every device, not just the one that judged.** The build is judged once;
the copy onto `installed_apps` is what a page and an event actually read, and it has two
writers. A device's own sync copies onto its rows — including a build another Mac's sweep
judged, which this device's pass did not move. The hourly refresh copies for the whole
tenant **every pass, whether or not it re-judged anything**, because the Mac that needs
repairing is precisely the one that has not synced since the build it carries was judged,
and by then the catalog row names the current epoch and no per-device pass will write.
Restricted to rows whose copy differs, so a quiet tenant pays one no-op statement an hour.
Those two are the bounds: the window closes at the hourly refresh, or at the next sync of
the device in question — not of *any* device carrying the build, which is the bound that
would have left every other Mac stale forever. `docs/troubleshooting.md` §5 walks it.

**And the answer for the build this one would become** (#482, built 2026-09-16; half 1 of
#428). The same join, one release along: `app_catalog.vuln_target_key` is
`app.full(name, bundleId, latest_version, None)` — the installed build's own identity with
the Jamf Patch answer's version in the version slot — outer-joined against the same primary
key by the same `UPDATE … FROM`, so the two answers on a row can never come from two
epochs. The key moves on the Jamf clock beside `latest_version` and the answer on the
corpus clock, and `vuln_target_version` records which release was answered about — written
only where the key it joins on exists, so a lookup that never happened stores nothing. That
is what tells *not judged for a target yet* (no version, nothing rendered) from *judged, and
the epoch holds no row for it* (a version with no assessment). That distinction is
load-bearing rather than tidy: from this column's migration until the tenant's next catalog
sync every row has a NULL key beside a real `latest_version`, and a corpus epoch that moves
in that window re-judges exactly those rows.
Every rule above applies unchanged one row out: a target with no row is `unknown_app`, in
§4g's words and never *closes all of them* (R-D); an installed build that is not `covered`
gains nothing; and the difference is **exact** — a set difference of the two id lists —
only when NEITHER row is truncated, otherwise it is the difference of the uncapped
`counts.total` and is labelled `net`, because recounting a capped list under-reports. It is
served as `vulnUpdate` beside `vuln`, never inside the block and **never on the wire** (§6).

**Each matched title has its own target** (#526). A build matching both Wireshark and
Wireshark 4.2 stores a target key and the five answer columns on each
`app_catalog_title_matches` row. Matching sets those keys on the Jamf clock. The judge
updates them in a data-modifying CTE in the same statement as the parent build, so their
answers share its corpus epoch. The same no-key/no-version guard applies during rollout;
the versioned matching signature populates keys on the next normal catalog refresh or
device sweep, without a startup fleet rewrite.

Device detail apps and application-record builds expose `vulnUpdates`: one named line per
title whose target was looked up, reference title first. Each line carries `titleId`,
`titleName`, and the same update-effect fields as `vulnUpdate`. Reads batch these stored
answers and gate them on the current corpus and a covered source build. A missing target
is unknown, and capped IDs yield a net difference, independently for each title. The
legacy singular `vulnUpdate` remains the reference-target answer used by ranking and
existing clients. Neither field changes emitted events or posture keys.

**And the difference is also the sort** (#532, built 2026-09-17; half 2 of #428).
`GET /api/catalog?vuln=patchable` serves the rows whose own answer is `covered` with
findings, whose target is `covered` under the **same** `vuln_signature` — one row, one
statement, one epoch, so the pair is never read across two — and whose **net**,
`counts.total` less the target's, is greater than zero; `order=payoff` ranks them by net ×
the Macs carrying the build, then net, then name. Net is the ranking key because it is the
one number that is exact where both lists are exact and conservative where either is capped,
which a recount of a capped list is not. **A build whose update opens more than it closes —
the lab's own 4.2.0 at 17 findings to 4.6.8 at 94 — is excluded, not ranked last**: *easily
patchable* is a claim about every row on the list, and a low rank still reads as *and then
do this one*. A target the epoch holds no row for and a target nobody looked up are out for
the same reason. §4g holds over the result unchanged: each row prints its own difference and
nothing sums them, because a fleet closure figure is a posture key to rule (§7) and not a
per-request aggregate.

### 4g. The same three words in front of a person

Built 2026-09-03 (#251). `assessment` was ruled visible **on the wire and in the UI**, and
the UI half is where the rule is easiest to break silently: a page that renders
`0 vulnerabilities` for an app nobody assessed breaks §4a in the surface a buyer looks at,
where no saved search exists to catch it.

So the block a person's browser receives **is** the block above — `VulnEnrichment` itself
on the REST response, not a REST-shaped copy of it. One model, one vocabulary: a person
reading a Splunk event and a person reading the page use the same three words for the same
three facts, and there is no second place for the vocabulary to drift.

**Two dialect differences, both ruled above, and no others.** First, no `-1` on the read
path (§4c): the sentinel belongs to the HEC-shaping seam, so a REST client gets the
canonical `null`. Second, **the clock** (§4d): the wire counts days from the snapshot's
`occurredAt` because an event is a historical record, and the page counts from today
because a page is not. The same app can therefore read a different `daysOldestPublished`
in each, by the age of that device's newest snapshot — unbounded once a device stops
checking in. Every other key is the same value in both.

| Surface | What it gained |
| --- | --- |
| `GET /api/devices/{id}` | `apps[].vuln` — the block per installed app; `corpusAsOf` on the device |
| `GET /api/devices` | `items[].vulnApps` (#535) — this Mac's apps counted three ways (with findings, on KEV, outside the corpus), in ONE grouped read bounded by the page's ids; `corpusAsOf` on the list response. **Apps, never findings summed across them**, and absent on every row where nothing answers |
| `GET /api/devices?vuln=` | The stored answer as a `WHERE` one grain up (#535): `findings` \| `kev`, an `EXISTS` over that Mac's own copies. *Served* by the same rule the cell obeys, so a Mac drops out of the filter exactly as its app drops out of *covered* — and #529's `409` naming both causes where nothing answers, never an empty page |
| `GET /api/catalog` | `items[].vuln` — the block per distinct build; `corpusAsOf` on the list response |
| `GET\|POST /api/catalog/lookup` | **Nothing.** See below |
| `GET /api/catalog?vuln=&band=&order=` | The stored answer as a `WHERE` (#529): `findings` \| `kev` \| `unknown_app` \| `clean`, a band, and the two orders. *Served*, never merely stored — a row judged by an epoch that has moved is `unknown_app` here exactly as it is in a cell — and a filter on an organization nothing answers for is a `409` naming both causes, never an empty list |
| `GET /api/catalog` | `vulnJudged` (#529): has ANY row of this tenant been judged by the epoch answering now. One `EXISTS`, never a count |
| `GET /api/catalog` | `corpusRelease` (#623): the signature (64 hex) of the epoch answering now, the only one a served `covered` answer on the page can carry, so the release behind every finding there. Report an incorrect match sends it as `finding_release`. `null` wherever `corpusAsOf` is; REST only, never on the wire |
| `GET /api/vulnerabilities/status` | `corpusAsOf` alone (#529), under `vuln:read` — what the sidebar reads before any page is open |
| `GET /api/fleet-catalog/migration` | `installedEvidence` (#896), each app's builds counted by the answer each already stores, and `appAssessments` (#898), each `exact` app's builds against Fleet's current version. The installed end is the build's stored answer as served. The target end is the second reader that asks the library, beside Jamf Patch › *title* below, and only for a version no selected Mac carries. Both ends come from the one release the response read, and an answer that is not served is unknown in `installedEvidence` and `unknown_source` in `appAssessments`, never clean. Counts and codes, never finding IDs |
| `GET /api/fleet-catalog/migration/apps/{appHash}`, `…/titles/{slug}` | The same two fields for one app or one Fleet title (#899), and on the title route `assessments`, the slug's one assessment across every `exact` app with its bundle ID, against `targetVersion`: Fleet's latest or any version the title's history holds, read from the same release by the same rules. Per-build rows, whose finding IDs go only to a caller with `vuln:read`; every caller gets the counts |
| **Devices** (the device list, #535) | An **Apps with findings** column — *n (k KEV) · m outside* — over `vulnApps` above, and the two URL-carried chips, *With findings* and *On KEV*, that are the filter above. No corpus, no column and no chips |
| Devices › Applications › **Catalog** | A **Vulnerabilities** column, and the corpus banner above it |
| Devices › *hostname* (the device page, #300) | A **LoonInspect** column per installed app, and the same banner above it; #526 prints an update line per named title inside that column, #535 the rollup line beside the banner — this Mac in apps, the same three numbers the list's column prints, over the rows the page already holds |
| Devices › Applications › *appHash* (the application record, #299) | A **Vulnerabilities** column per carried build — legal there because each row is one build at `key_full` grain — and the banner; #526's per-title update lines likewise |
| Devices › Applications › Jamf Patch › *title* | A **Vulnerability** column in the version table (#730, 2026-10-03), one cell per listed version, each that build's own answer in the same three words. #298 deleted a stub here because a title's version row carried no `key_full`; since #385 a title has the app name a Mac reports, and `app_catalog_versions` holds the key for every listed version, so `app/core/vuln_versions.py` asks the library per version — one of the two readers that ask the library and not the tenant's catalog, because most of a title's versions are on no Mac; the other is `GET /api/fleet-catalog/migration`'s target version, above. A version with no row reads *outside the corpus*, dated (R-D). With nothing answering there is no column at all, and one sentence under the table says so, which keeps #298's ruling: no column of *not assessed* |
| **Posture › Vulnerabilities › Current findings** (#529, #538) | The fleet ranking, most exposed first, grouped by app: one row per app with that app's installed builds behind the row, or one row per build under `group=build`. The corpus banner is above it, with a plain search over `q`, and a build is drawn by the same `AssessmentCell` wherever it appears — one rendering of the three states, handed the row so #482's update line prints. Its own two states before any row: nothing answering (the banner and its *why* block alone) and `vulnJudged` false (one sentence, no list). Eleven bands (#538, #532): the banner · **coverage**, one sentence counting installed builds checked and builds with no verdict, both from one `vuln=unknown_app` response (its `total` and its `summary.installed`), so builds and never findings summed · the search box · **Explore by app**, chips grouped client-side from the rows in hand · **Popular filters**, `vuln`, `band` and `jamf` carried in the address · **Macs**, the Catalog tab's device scope builder behind `device:read`, carried as `deviceScope` and sent with every list read · **Group**, *By app* or *By build*, carried as `group=build` and offered only where the filter means something one grain up (with findings, on KEV, a band); the other filters and *Longest exposed* are lists of builds, and an answer applied from the AI lever opens the build list because it was counted in builds · **Most exposed**, by app from `GET /api/applications` in the cells Devices › Applications draws (a finding once per Mac and build, counted by the server and never added up on the page), with a row's builds read from `GET /api/catalog?appHash=` when it is opened. *With findings* asks that route for `hasFindings=true`, an app with at least one finding on an assessed build whether or not the finding has a severity band, and a band or KEV is asked alone; every by-app read asks `order=exposure`, on KEV first, then the most findings, then the most Macs, which the hint says. Findings come before Macs there, the reverse of the build list, because an app's Macs figure counts every Mac carrying it, a clean build included. An empty list beside a build list that is not empty, which is what a search for a version meets, points at it instead of speaking for the fleet · **Easily patchable** (`vuln=patchable`, which carries its own `order=payoff`) · **Longest exposed** (`order=age`) · **By the numbers**, the tape's four `vuln.*` rows, planned against `audit:read`, never narrowed by the device scope and labelled so |

**An empty list names the narrowing that emptied it (2026-09-17).** §4a's rule one row out:
where a count of nought would be a lie about apps nobody assessed, a *no rows* sentence is a lie
about the set it silently widens. So the sentence under an empty table is chosen from the **whole**
address — every filter, the band, and the search — and **only the unnarrowed list may speak for the
fleet**. The defect that fixed the rule in place: #532 added `jamf` as a third narrowing dimension
and did not teach the sentence about it, so *No Jamf fix path* on a tenant whose builds all carry a
Patch title printed *no build the fleet carries has a finding against it in this corpus* — directly
beneath *Most exposed* listing those builds, and false in exactly the fleets the chip was pressed to
praise. A narrowing's own sentence is a claim about that narrowing's whole set, so it is withdrawn
the moment anything narrows it further. `frontend/src/features/vulnerabilities/pageBands.ts`
(`emptySays`) is the one place that decides it, in the node lane rather than in a rendered page, and
`docs/troubleshooting.md` §18 steps 7, 8 and 10 carry the operator's half.

**Where `off` goes (#298).** A terminal sentence is a dead end, and the obvious link — *turn on
data sharing* — was a lie when it was ruled: `loaded_corpus()` took no argument and answered
`NO_CORPUS` in every v0 build, the daily exchange received nothing, and no code read a licence
key for vulnerability data. So the banner carries the one link, and it explains rather than
promises: an in-product *why this container says nothing*, in the present tense, dated with
nothing, with §8 below linked by section. The per-row cell stays a terminal sentence; two
thousand identical links in cells would be noise.

**That premise moved on 2026-09-10, and the strings moved with it on 2026-09-11.** With
#248, consent *is* what earns a corpus — the epoch rides the exchange, and a tenant at
tier `off` is exactly the one that reads `off` (§8). #298's *ruling* is untouched: still no
fourth state, still nothing rendered on `off` beyond the banner, still one link and not two
thousand. What changed is that the sentences had become false, and the pull request that
falsified them is the one that fixed them.

**`off` now has two causes, and every string has to be true under both.** The gate is an
epoch **and** a tier (§8), so `corpusAsOf === null` means *no epoch is loaded here* **or**
*an epoch is loaded and this organization's sharing is off* — the second reachable on a
single-organization pod the moment sharing is turned off after an import, which is what
`backend/tests/test_vuln_library_db.py` pins. Nothing on the response separates them, by
design: the `off` block is byte-identical either way (§4a). So the strings argue from
*nothing is answering for you* rather than from *this container holds none*, and the two
causes are named — in one sentence on the banner, and separately in the *why* block, which
is where detail belongs. This is still not a fourth state: the same three values, the same
one link, one more clause in the sentence that explains them.

Seven keys, in each of two locales:

| String | Was | Is |
| --- | --- | --- |
| `system.sharing.pageDescription` | *"None ships yet, and nothing flows back to this instance in this build."* | The corpus is named as the one thing that does come back, by where it is read (so it is visibly not the "feeds" of the previous sentence), and only for an **organization** that shares |
| `whyNoSwitch` (`vulnerabilities.*`, and every key below) | *"Turning on data sharing does not change that in this build: the daily exchange contributes inventory and receives no verdicts and no feeds back."* | Data sharing is what earns the corpus; an **organization** with sharing off reads *not assessed* even where the container holds a corpus. The default community route requires no licence key. See the current access guidance below |
| `whyNoCorpus` | *"No vulnerability corpus ships with LoonInspect in this build …"*, then *"none is loaded in this container"* | Names the two conditions and says one of them is missing — no epoch loaded, or sharing off for this organization |
| `whyWhenItShips` | *"When a corpus ships …"* | *"Once a corpus is loaded and this organization's data sharing is on …"* — both conditions, because a corpus that has shipped is no longer the whole of what is missing |
| `corpusBodyNone` | *"No vulnerability corpus is loaded in this container …"* | *"Nothing here has been checked against a vulnerability corpus: either this container holds none, or data sharing is off for this organization …"* |
| `edgeNone` | *"… with no corpus loaded …"* | *"… with no corpus answering here …"* |
| `stateOffReason` (the cell's sub-label) | *"no corpus loaded"* | *"no corpus answering here"* — the one surface with no room for two causes, so it states the consequence both share and leaves the causes to the banner |

The banner still explains rather than promises, and it still carries no date: `off` has
none to carry.

**Why the lookup answers no assessment.** It is keyed by hash and accepts `appHash` as
well as `versionHash` / `keyFull`; under `appHash` the row it returns is deliberately a
**stand-in** — the newest version the tenant has seen — not the caller's build. `vuln` is
scoped to `key_full`, so a stand-in's answer is another build's answer, and a newer
build's clean bill returned under a title's key is §4a's failure one grain out. Rather
than shipping it and asking the caller to notice the row's `keyFull`, the grain is refused
in the type: `CatalogLookupOut.tenant` is the plain `CatalogEntryOut`, which has **no
`vuln` field at all**, while the list's rows use `CatalogEntryAssessedOut`, which does.
There is no `corpusAsOf` on the lookup either — it returns a bare list, and a stamp with
nothing to stamp is noise.

**Why the catalog tab and not a Vulnerabilities page** — and what changed on 2026-09-17
(#529). The corpus is keyed on `key_full`, one answer per distinct build, which is exactly
one row of the app catalog, so the column is an attribute of a row a person is already
reading rather than a second place to go. That stands, and the column has not moved. What
was wrong was the *condition*: this paragraph said the page returns with the per-finding
lifecycle records of §6, and a page turned out to be earned by something cheaper — a
**fleet ranking**. The catalog sorts its vulnerability column client-side over the page in
hand, so *show me the builds with findings* on a tenant of a few thousand builds was paging
through all of them, and `GET /api/catalog` had no filter on the stored answer at all. A
server-side filter and order is something the tab cannot be, not a heading and a link, so
the "nav destination that does nothing" [#95](https://github.com/LoonSecIO/LoonInspect/issues/95)
ruled against is still ruled against and this is not one.

What did **not** change: the grain is still the build and never the CVE (the container
holds an ordered id list and nothing per id, so nothing there prints a per-id attribute);
the three states are rendered once, by `AssessmentCell`, on the page as on the tab; no
fleet-wide count is taken per request (below); and the per-finding lifecycle records are
still post-v0.

**The three renderings, and why they cannot collapse.** `covered` with nothing found is
green, says *no findings*, and carries the date it was checked against. `unknown_app` is
amber, says *outside the corpus*, and carries the date the corpus was generated —
deliberately not green, because "we did not look at this" is a gap in the answer and a gap
coloured green is the picture this issue exists to prevent. `off` is grey, says *not
assessed · no corpus loaded*, and carries **no date at all** rather than borrowing today's.

That is held by the compiler rather than by care: the REST block's three shapes differ by
key set (§4a's absences), the frontend types them as a union discriminated on `assessment`,
and `counts` exists on the `covered` member alone — so `vuln.counts.total` does not compile
until a value has been narrowed to `covered`. There is no expression in which an
unassessed app yields a zero.
`frontend/src/features/vulnerabilities/noCollapse.ts` asserts exactly that, in `tsc`
rather than in the frontend's vitest lane (#285) — a guarantee about the shape of a type
belongs to the type checker: type-level assertions on the shape of the `off` member that
fail the build the day `counts` becomes readable from it (the file itself explains why
`@ts-expect-error` was rejected).

**The stamp rides the rows.** `corpusAsOf` is returned on the response that carries the
apps it describes, never from a separate call, so a header can never date a column the
server answered from a different corpus. `null` means no corpus is loaded; the page says
that in a sentence and dates it with nothing.

**What is deliberately not counted.** No fleet-wide "*n* covered / *m* unknown" tile. The
per-request lookup is bounded by the rows in one response — one device's apps, one page of
distinct builds, or one page of devices (#535) — and counting the three states across the
whole tenant is a scan per request. Those counts are #250's, taken once a night off the
stored join (§7), not once a request.

## 5. Three id namespaces, one shape

| Prefix | Minted by | Status |
| --- | --- | --- |
| `CVE-YYYY-NNNN…` | MITRE | Used as-is |
| `LoonVD-YYYY-NNNNNN` | LoonInspect | Ruled 2026-08-25 |
| `LOCAL-YYYY-NNNNNN` | The customer | **Reserved 2026-09-02; nothing is built behind it** |

`LoonVD-` is deliberately CVE-shaped and prefix-distinguishable — the pattern AWS and
Wiz use for findings reported ahead of a MITRE assignment. One shape across all three
means one field extraction and one validator; the prefix alone routes.

**`LOCAL-` is a reservation, not a feature.** Customers will eventually want to record
findings of their own, and the prefix must not be `LoonVD-` — that is the authorship
boundary. `LOCAL-` names the *scope* rather than the author, which is what makes it
self-describing in a shared index: one Splunk index can hold events from several pods,
and `LOCAL-2026-000042` read anywhere still says *this id resolves to nothing outside
the fleet that minted it*. A tenant-name prefix would say who minted it and not that it
is unresolvable elsewhere, while baking a customer-identifying string into an id — the
same hazard that made #81 rule a fleet must never be asked to name a bundle key.

The reservation is the cheap thing. Without it, the first customer who wants local
findings invents a convention, or mints `LoonVD-` ids in a lookup, and it is a fait
accompli before anyone notices. **Rule the namespace; build nothing behind it.**

**Rider:** `LOCAL-` ids never leave the pod. Not in the data-sharing payload, not in
community keys. They are tenant-local by definition and customer-identifying by content.

Enforced by #249 where a finding is constructed: `app.core.vuln.VulnFinding` refuses a
`LOCAL-` id outright. For a static corpus that is load time, so a bad record fails the
corpus loudly rather than failing every device sync on a per-lookup raise — **which is a
requirement on #248: build the findings when the corpus is loaded, not per lookup.**

## 6. Supersede: the id swaps, nothing resolves

A `LoonVD-` finding gets a real CVE assigned. Ruled 2026-09-02, in three parts:

1. **The `LoonVD-` id is never retired and never resolved.** `resolved` means *this
   build is no longer affected*. A CVE assignment means *the same finding acquired a
   second name*. Emitting `resolved` for a rename writes a false negative into the
   customer's own history — the exact failure the tombstone rule exists to prevent.
2. **The summary carries one id per finding: the canonical one.** Canonical is the CVE
   once assigned, the `LoonVD-` id until then. The count does not move, no finding
   opens, no finding closes; the id swaps.
3. **The transition is an event in the fan-out, never in the summary.** One lifecycle
   record, `status: active`, `reason: superseded`, carrying `supersedes:
   LoonVD-2026-000123` on the record that now bears the CVE id. Aliasing is one-way and
   permanent: a superseded `LoonVD-` id is never reused and never re-minted.

**The consequence, said out loud rather than discovered:** a saved search pinned to
`vulnIDs="LoonVD-2026-000123"` stops matching the day the CVE lands. That is real, and
the mitigation is the `supersedes` record plus a published alias mapping — a
Splunk-native lookup, shippable in a TA without touching the wire.

Carrying both ids forever was the serious alternative, and it is the only option under
which no saved search ever silently stops matching. It loses on the double count: the
summary's job is answering *"is CVE-X on my fleet"* **and** *"how many findings do I
have"*, and one finding wearing two ids makes the second question permanently wrong for
every consumer who runs the obvious `stats dc()`. Search stability for a transitional id
is worth less than count correctness for every id, and the instability is bounded and
one-directional — `LoonVD-` ids become CVEs, never the reverse.

### The lifecycle records — named, not built

Post-v0, Licence tier behind a switch (§8), sourcetype `loon:jamf:mac:app:vuln`. One event
per finding transition, scanner-shaped: `status: new | active | resolved` with a `reason`,
per-finding scalars (`cveID`, `kevListed`, `epssScore`, the severity band, the publication
date), and `supersedes` where §6 applies. **Resolution must be an emitted tombstone** —
absence is not searchable. Rare against a static corpus, which is why v0 ships the summary
alone; named here because the summary's ruling above depends on where the transition
lives.

**Ruled 2026-09-16 ([#429](https://github.com/LoonSecIO/LoonInspect/issues/429)), the two
questions this paragraph left open.**

1. **A finding is keyed on (device, app build, CVE).** Scanner-shaped, which is what
   `stats dc(cveID) by host` expects of anything landing in a vulnerability sourcetype,
   and what makes *"which Macs still carry this one"* answerable from the fan-out alone.
   The fleet-shaped alternative — (tenant, build, CVE) — is smaller by the device count,
   and was rejected for what that discount buys: a second, later telling of the fleet view
   the summary block already carries on every app event, at the cost of the one view the
   summary cannot give. Per device is also the grain a tombstone needs in order to mean
   anything — *this Mac is clear* is a fact an operator can act on, *the fleet is clear*
   is a statistic.
2. **Events are emitted on change only** — `new`, `resolved` (the tombstone), and an
   attribute change on a finding already open, such as a KEV listing arriving. There is
   **no per-sweep re-assertion of `active`**: the summary riding every app event already
   *is* the standing assertion that a finding is open, so re-asserting each one nightly
   would multiply a fleet's open findings by its sweep frequency to tell a search nothing
   it could not already read. `active` therefore only ever appears with a `reason` — §6's
   `superseded` is the first of them, the attribute change the second.

Both are the defaults the issue proposed, ruled as written. Neither is buildable yet: one
event per finding needs uncapped ids and per-CVE attributes, and an epoch row today is ids
≤ 50 plus aggregates, by design (§4f). That is an upstream ask — to LoonInspect_Support,
and to LoonVD behind it — and not a LoonInspect change.

**Built: the store, ahead of the events** ([#590](https://github.com/LoonSecIO/LoonInspect/issues/590),
2026-09-19, on [#589](https://github.com/LoonSecIO/LoonInspect/issues/589)'s rulings).
`device_findings` holds one row per (tenant, device, carrier title, finding id), opened when a
Mac's stored answer first carries the id and closed with the reason it stopped —
`build_changed`, `app_removed`, `corpus_withdrawn`, `device_departed` — so *since when* and
*last detected* have a home. The carrier is the **title**, so a bump still carrying the id
keeps the row and its clock;
a row opened from a truncated list is `capped` and never closes by absence from one;
`corpus_withdrawn` reads *no longer in the corpus*, never *fixed*, the tombstone rule above. The
read path, the page and three `vuln.*` posture keys are
[#591](https://github.com/LoonSecIO/LoonInspect/issues/591).

**The first-check marker (#599).** The device page shows **Findings first checked** from
`GET /api/devices/{id}`'s `findingsReconciledAt`. Null is worded explicitly as not checked.
The timestamp is the pod's own clock at that first check (#646), stamped once even for a clean
check with no finding rows; it is neither a CVE's first-detected date nor the Mac's report time.
This distinguishes unchecked history from a recorded clean result. A pod that upgraded across
#597 before #646 stamped its existing markers from the Mac's report time at the first check, so
they can read earlier than the day the ledger first ran there; they are not rewritten.

**Initial backfill (#608).** On an existing Mac's first finding reconcile, a build's
latest arrival in the change log supplies its first-observed clock. Without an arrival,
the fallback is the earliest recorded device observation across all its spans; with
neither history, the opening reconcile supplies the clock. These reconstructed rows
remain marked `first_seen_basis = backfill`. The fallback adds at most one observation
query per initial backfill and none when all build arrivals are known. The device's
one-time reconcile marker prevents later findings from being backdated, even if the
first reconcile found no findings. Existing finding clocks are not rewritten.

**Finding-store departure closure (#607).** A Mac’s open findings close with
`device_departed` when its established seven-day departure tail expires, alongside its
alert latches. Both census paths do this, including scoped or incomplete sweeps that
cannot establish new departures. `resolved_at` records the closure; `last_observed_at`
retains `devices.last_seen_at` (including an unknown timestamp), never the departure
clock. Departure does not mean fixed. Closed rows remain available for investigation,
and a returning observation can reopen the same finding on its original first clock.
The existing `vuln.findings_open` and `vuln.findings_resolved_24h` keys reflect the close;
no finding lifecycle event is added to the wire.

`fixed_in` stays **off the wire** (ruled 2026-08-25). Fix-version data lives in the Jamf
Patch and `app_catalog` tables, in-app only: correctable there, and it avoids a
`patch{}`-versus-corpus contradiction landing in a customer's SIEM. `patch{}`'s latest
version stays the wire's coarse "a fix path exists" proxy. Promotable later, additively,
if it is ever demanded.

## 7. The posture tape

Four keys, **active since 2026-09-11** (#250) on the answers §4f's join stores
([`posture-snapshot.md`](posture-snapshot.md), `app.core.posture.VULN_KEYS`):
`vuln.apps_affected`, `vuln.apps_kev_affected`, `vuln.apps_unknown`,
`vuln.devices_affected`. They count stored columns — the recorder reads the database and
derives no verdict of its own.

**The activation rule, ruled here because it is a correctness bug waiting to happen:**
while a tenant has never run the corpus join — every app reading `assessment: off` —
those four keys write **no rows, not zeros**. The guardrail already says why: a key that
records before its feature's table exists writes a run of zeros that lies about when
measurement began. A naive recorder would manufacture a clean bill of health for a fleet
that was never assessed, which is §4a's failure one more layer down. The keys start
writing the night the join first judges that tenant, and their tape starts *then*.

Built as two database facts and no process state: the container holds an epoch, and at
least one of the tenant's catalog rows carries a stored answer — **ever judged**, never
*judged against tonight's epoch*. A tier flipped to `off` therefore stops the tape rather
than flatlining it at zero, because the judge pass clears the stored answers (§8) and the
gate closes behind them.

**The gate asks "ever", corrected 2026-09-11 before a row was ever written.** An equality
gate spells "this tenant's answers are one epoch behind" exactly the way it spells "nothing
here was ever assessed", and the first is reachable with nothing broken: a new epoch lands,
the next sweep fails before it touches a device, the hourly re-judge has not run yet. A
tenant that is merely behind therefore writes its night, and writes what the wire said that
night — every build `unknown_app` under an epoch that is no longer answering (§4f), so
`vuln.apps_unknown` carries the whole installed population and the other three are zeros.
Absence stays one sentence, which is the only way absence can be a ruling.

That is what the reservation bought, and the only thing it bought: the four **names**, this
rule, and the time to argue about both. The **grain** was not reserved — #102's gloss said
"apps" and the keys count installed builds — so it was set at activation on 2026-09-11,
which a reserved key with no rows behind it is allowed exactly once
([`posture-snapshot.md`](posture-snapshot.md), *Vulnerabilities*). From that date the
standing rule holds: a definition change mints a new key and retires the old.

### Assessment access in 1.5.x

Community vulnerability updates require no license key. An administrator can review the
contribution and choose a tier under **Settings › Data Sharing**. With the default settings,
sharing off leaves the organization’s apps unassessed. With sharing on, check the last
exchange. Once usable intelligence is available, the assessment banner shows its date.
An individual build outside that corpus still has unknown exposure.

Installations that enable the separate paid preview can receive updates with sharing off.
**Settings › Data Sharing › Intelligence Access** shows activation, refresh status and the selected corpus.
See [missing or old assessments](troubleshooting.md#5-applications-say-not-assessed-or-the-vulnerability-date-is-old)
or the [paid preview troubleshooting steps](troubleshooting.md#paid-intelligence-preview-622).

## 8. Tiers

**Historical ruling, superseded for v2:** the table and consent gate below explain
the current implementation, not the next commercial contract.
[The v2 decision record](vulnerability-service-v2.md#2-current-implementation-and-superseded-decisions)
replaces paid-exclusive core intelligence and tier-off disabling of held assessments.
Local assessed-build coverage requires no inventory upload. Full lifecycle fan-out
remains future work, not a v2 paid benefit promised by this table.

Ruled 2026-08-25, against Fleet Device Management's precedent of giving the summary away
free. **LoonInspect does not copy that** — too much value is packed into the summary
block, and this product's "free" is the data-sharing tier.

| Tier | `assessment` | What it gets |
| --- | --- | --- |
| Nothing | `off` | The shipper. No enrichment, no leak. |
| Data sharing | `covered` / `unknown_app` | The summary block. Paid for in hashes. |
| Licence | `covered` / `unknown_app` | The summary plus the lifecycle fan-out and the premium scalars. |

There is no zero-cost enrichment tier. Which scalar keys — EPSS, CVSS, KEV — sit at
which tier stays a server-side knob, additive-safe and tunable at any time. The
fleet-coverage statistic (*"% of observed apps identified"*) is gated on licence **and**
data-sharing consent, structurally as well as commercially: identification requires
sending hashes.

**Ruled 2026-09-16 ([#429](https://github.com/LoonSecIO/LoonInspect/issues/429)): the
Licence row's fan-out ships behind a switch that is off by default, and that row stands.**
Nothing reads a licence yet, and the two honest ways around that each cost something
permanent. Building the licence check first makes a wire feature wait on a billing
decision it does not depend on. Shipping the fan-out at the data-sharing tier instead
moves this table — and a tier table is the one place where a line moved down is close to
irreversible, because what a tier has already been given cannot quietly be taken back.
So: the writer is gated on a setting that is **off by default**, which a lab, a demo or a
design partner turns on deliberately, and which a paying tenant will have turned on for
them. When a licence check exists, that switch *becomes* it — the same gate asking a
different question, with no wire change, no new key, and no row moving here. Until then a
tenant nobody has switched on is byte-identical to a tenant on the data-sharing tier: the
summary block, and no `loon:jamf:mac:app:vuln` events at all.

Off by default is the same default-deny the rest of this document runs on (§4a, §7): a
path that forgets to ask costs a tenant its fan-out, never the reverse, and silence on
this sourcetype keeps meaning *nobody turned it on* rather than *nothing was found*.

**How the gate is built (#281, Option A; #248).** Inside `loaded_corpus()`, which is where
Option A put it. Two conditions, and both must hold: an epoch is loaded, **and** the acting
tenant's data-sharing tier is not `off`. The first is the shape — the corpus link rides the
daily exchange, a pod at tier `off` never exchanges, so it is never handed a link and never
imports an epoch. The second is the correction of 2026-09-11 below.

**Ruled 2026-09-11: the tenant is the unit that earns the summary, and the rows are
kept.** The library is one *global* artifact — three non-tenant tables and one process
cache, for the same reason `jamf_patch_titles` is global — and the tier is a *per tenant*
column. On a pod with one tenant those two facts coincide and the shape alone gates
everything; on a pod with two they do not, and the shape alone would let one consenting
tenant's import answer `covered` for a tenant that never exchanged, never consented and
was never handed a link. Option A's own words are *"a pod that has not earned the
summary"*. So:

* `loaded_corpus()` answers `NO_CORPUS` while the acting tenant's tier is `off`, or while
  that tenant has no settings row at all, or outside any tenant context — an install
  nobody has answered for has not consented, and outside a tenant there is nobody to have
  consented. Every app then reads `assessment: off`, byte-identical to a container with no
  epoch.
* **The rows are kept.** Tier-off does not purge: one tenant's switch must not delete a
  global artifact every other tenant on the pod is entitled to. Turning sharing back on
  answers again immediately, with no download — and a tenant that stays off sees an epoch
  age in the database and nothing else.
* The tier is read **once per unit of work** — one sweep run, one webhook, one re-emit, one
  API response, one exchange — and cached per tenant
  (`app.core.vuln_library.read_tenant_tier`, `earned_corpus`). Never per device and never
  per app: that is the same "cache, don't calculate" rule the rest of the read path is
  built on, and a 40,000-device run must not pay 40,000 queries for one row that cannot
  change mid-run. The cache is fail-closed — a tenant nothing has read the tier for reads
  `off` — so a path that forgets costs a tenant its summary and never the reverse.

*The alternative, stated so the ruling is legible as a choice:* **the held epoch keeps
answering.** Read "pod" in Option A literally — the container earned the epoch when it was
consenting, the epoch is already on disk, `corpusAsOf` makes it decay visibly, and turning
sharing off stops the contribution rather than the answer. That is what the code did
before this ruling, by accident rather than by argument. It was rejected because the
answer is a *tier benefit* and not a possession: the summary is what data sharing buys
(the table above), and a tenant that has stopped paying in hashes should stop being paid
in verdicts. It is a one-word ruling to reverse.

## 9. What this ruling amends

The additive-only clause 4 in [`wire_vocabulary.py`](../backend/app/core/wire_vocabulary.py)
cited `days_oldest` as its sentinel example — a snake_case name minted before #188 froze
camelCase and #113 named the clock. The clause is unchanged in substance; the key it
cites is now `daysOldestPublished`. Amended under the vocabulary's own procedure: the
ruling issue edits the module, regenerates the doc, and leaves a pointer on #188.

## 10. Ruled here, built elsewhere

Four sessions, in this order. The first blocks the other three; the other three do not
block each other.

| Consequence | Issue | State |
| --- | --- | --- |
| The corpus behind the seam: the library loader — the exchange's `corpus` pointer, the verified epoch, the global row/title tables, `corpusAsOf`, and `loaded_corpus()` answering from stored rows | [#248](https://github.com/LoonSecIO/LoonInspect/issues/248) | **Built 2026-09-10.** `app/core/vuln_library.py`, the three `vuln_library_*` tables (migration `d1f8b6a34e07`), the `AssessedBuild` widening in `app/core/vuln.py`; pinned in `backend/tests/test_vuln_library.py` and `…_db.py` against the committed fixture epoch |
| The per-build join at judge time, stored on `app_catalog` and copied onto `installed_apps` | [#381](https://github.com/LoonSecIO/LoonInspect/issues/381) | **Built 2026-09-11.** §4f. `app/catalog/service.py` (`judge_vuln`, `copy_vuln_answers`), the read seam in `app/core/vuln_answer.py`, the seven columns on both tables (migration `b3e7c1d5f9a2`); pinned in `backend/tests/test_vuln_answer_db.py`. The assessed-titles stamp branch it was also going to carry is **withdrawn** (ruling R-D, 2026-09-11): a verdict comes from a row and from nothing else, so a rowless build reads `unknown_app` permanently rather than provisionally |
| `vuln{}` populated on the app sub-event; `assessment` stops being a constant `off`. Also needs the fan-out ([#242](https://github.com/LoonSecIO/LoonInspect/issues/242)) | [#249](https://github.com/LoonSecIO/LoonInspect/issues/249) | **Built 2026-09-03.** `app/core/vuln.py`, `VulnEnrichment` in `app/schemas/payload.py`, the sentinel in `app/core/hec_fanout.py`, pinned in `backend/tests/test_vuln_block.py` |
| The four `vuln.*` posture keys go ACTIVE, under §7's no-zero rule | [#250](https://github.com/LoonSecIO/LoonInspect/issues/250) | **Built 2026-09-11.** §7. Four bounded queries over the stored answers in `app/core/posture.py` (`_vuln_values`, `VULN_KEYS`), `RESERVED_KEYS` now empty; the no-rows rule pinned in `backend/tests/test_posture_db.py` and against the fixture epoch in `backend/tests/test_vuln_answer_db.py` |
| The corpus's edge made visible in the UI — `assessment`, `corpusAsOf`, three empty states | [#251](https://github.com/LoonSecIO/LoonInspect/issues/251) | **Built 2026-09-03.** §4g. `app/core/vuln_read.py` over the same seam, `vuln` + `corpusAsOf` on the device and catalog responses, the Catalog tab's column and banner; pinned in `backend/tests/test_vuln_read.py` and `frontend/src/features/vulnerabilities/noCollapse.ts` |
| The lifecycle fan-out under `loon:jamf:mac:app:vuln`, and `LOCAL-` ids behind their reservation | [#429](https://github.com/LoonSecIO/LoonInspect/issues/429), post-v0 (§5, §6) | Events named, not built; the string stays minted with no writer. **Ruled 2026-09-16: per device, on change only, behind a switch off by default.** **The store under them IS built** (#590, 2026-09-19, §6): `device_findings` and its transition diff in `app/core/findings.py`, migration `c5a2e9b71f34`. The events still wait on uncapped ids and per-id attributes from the corpus (LoonInspect_Support / LoonVD) |

### Paid client preview (#622)

The separate default-off paid client acquires and selects releases through the
#621 tenant path. It never derives authorization from upload consent or per-MDM
license fields. Expired paid access stops new delivery, not local assessment of a
release already acquired by that tenant. Settings › Data Sharing › Intelligence Access (a page of its own
from #642 until #1396, and since then that page's last section) carries activation, refresh, credential rotation
and local disconnect when the pilot flags are enabled. The [operator steps](troubleshooting.md#paid-intelligence-preview-622)
explain source freshness versus refresh success and the remaining receipt/privacy
release gates. Default v1.x consent gating is unchanged outside these flags.
