# The evidence artefact

Status: **built** · Ruled on [#219](https://github.com/LoonSecIO/LoonInspect/issues/219) (R5, 2026-09-16)
5.1–5.6 · Built by [#472](https://github.com/LoonSecIO/LoonInspect/issues/472) (the object) and
[#473](https://github.com/LoonSecIO/LoonInspect/issues/473) (the page)

The contract for the object `GET /api/evidence/report` returns, here for the reason
[`vulnerabilities.md`](vulnerabilities.md) is: the artefact is **archived the day it is first printed**, and next
year's auditor compares against that copy — a key renamed later is a document nobody can compare. Keys are camelCase
with the token `ID` uppercased ([`runs.md`](runs.md); `udid` stays `udid`), additive-only thereafter, on the terms
[`splunk-wire-vocabulary.md`](splunk-wire-vocabulary.md) sets. It is a record of technical state read from one MDM
over one window: not an attestation, and it names no framework (§2).

[`baseline-rules.yml`](baseline-rules.yml) says what a rule reads (#463); `app.baseline.evaluator` turns a stored
section document into a verdict (#464); `app.baseline.intervals` lays those verdicts over the observation ledger as
closed labelled intervals (#465); `app.baseline.report` composes the three and computes nothing an auditor could not
re-derive from the ledger.

## 1. The object: `header` · `rules` · `devices` · `rows` · `totals`

**`rules`** is the catalogue as evaluated: `ruleID`, `title`, `section`, `field`, `predicate` (`operator`, `operand`
— so an archive carries LI-0010's OS floor, the one operand that drifts), and `mscp` (`ruleID`, `branch`, `match`)
on the three rules that cite one.

**`devices`** is `deviceID` — the Jamf computer id, `devices.external_id` on the same connection — with `name` and
the lineage triple `udid`, `serialNumber`, `managementID`. All three: a logic-board repair keeps the serial and
changes the UDID, so neither alone is a Mac over its life. It is named **once here** and cited by `deviceID` from
every row: a Mac with ten rules over eight intervals is eighty rows, and the triple repeated on each of them is the
same four strings printed eighty times in a document that gets archived.

**`rows`** is one row per (device, rule, interval): `ruleID`, `deviceID`, `state`, `from`, `to`, `seconds`, `days`,
`duration`, `longestGap`, and on an observed stretch `observations`, `collectedFrom`, `collectedTo`, `witnessed`,
plus `sectionDigest` and `contractVersion` where the span carried a digest for the section. A departed stretch adds
`departedAt`. **`witnessed`** is the artefact's whole value over a spreadsheet — `field`, `value`, and the
`statement` the catalogue's sentence renders, not "FileVault: met" but "met — `…partitionFileVault2State` =
`ENCRYPTED`". It is on **every** observed row, digest or none: a span whose aperture never read the section is
`notReported`, and that row says *Jamf's record for this stretch carried no `…`* rather than leaving the cell blank.
**`sectionDigest`** lets a row say *this content hashes to this value under contract v0*, stronger than a printed
number and free, the hash being on disk.

**`longestGap`** is the widest part of a row's stretch with no read behind it, absent at zero. On an observed row it
is where the state was carried forward rather than seen again — a hole between two spans of one stretch, or the
carry-forward to the next state's first read; on a row with no observation it is the whole row. It is measured inside
the window: on a row that opens with the window, a silence that ended before the opening is not counted, and one the
window opens inside counts from the opening. A span keeps its
first and last read and a count, nothing between, so the ledger opens a new span when an unchanged read comes more
than **two days** (`ledger.SPAN_GAP_LIMIT`) after the last one: a Mac silent for fifty days that comes back with the
same record is carried forward across the fifty days, as the design is, and `longestGap` says so. A gap shorter than
two days stays inside a span and is not measured, so a `longestGap` under two days, or none, means no gap wider than
two days — for stretches this build recorded on a Mac's report time; a span an earlier build wrote, or one on
collection time (a Mac read only without General), may bridge a longer one.
**`observations`** and **`collectedTo`** count and cite only reads at or before `asOf`. A span whose reads run on
past `asOf` cannot say which of them came before it, so it says less rather than more: it counts its first read
alone and cites that read's collection, leaving the rest to the not-observed tail. Its state is held to `asOf` less
two days at the latest when the two-day split bounds it — a Mac's span on report time from its first read, its last
read before `asOf` no earlier than that — and to its first read otherwise: a span on collection time, and any
subject without a report time, may have bridged any silence, so its first read is the only one provably before
`asOf`. A window read again after it closed therefore prints no more than it did on the day
(`app.baseline.intervals`). The window's opening does not cut the count: on a row that opens with the window,
`observations` still counts every read of the stretch and `collectedFrom` still cites the first of them, made before
the window. A span keeps a count and not each read, so how many of its reads fell inside a window that opens within it
is not on record, and the count is the stretch's rather than an estimate of the window's.

**`readThisFirst`** is the ordered list of sentences this report has to say about itself — the **Read this first**
boxes of §6, stepped through in [`troubleshooting.md`](troubleshooting.md) §17. Added by
[#536](https://github.com/LoonSecIO/LoonInspect/issues/536), **additive in the strict sense**: nothing moved for it,
and last year's archive has it absent rather than changed. One source, `app.baseline.page.notices`, and every
rendering prints that key — the bundle inside the download included, so an archive carries its own caveats.

## 2. The header, and the four words that must not appear on it

Five things, in this order (R5 5.3): **`method`** (`statement`, `connection`, `source`, `catalogue` at its version,
`window` with `start` and `asOf`); **`notVisible`** — what cannot be seen from here, named: policy controls, process
controls, personnel controls; **`refusal`**, the one line; **`contractVersions`**, read off the digests the rows
rest on; **`clock`**, device time as the interval clock with collection time beside it (R5 5.4). The claim holds
because no interval runs past a Mac's last device time: a sweep that does not read General reads no report time,
so reading the Mac again says nothing about whether it reported, and a Mac that stopped reporting to Jamf is not
observed after its last report however often it was read since (`app.baseline.intervals`). A Mac only ever
read without General has no device time at all; its intervals run on collection time, the only clock there is.

**No framework is named anywhere on the artefact** — not as an example, not as a "shaped like", not in a footnote.
`backend/tests/test_evidence_report_db.py` greps the whole serialized object for CMMC, 800-171, SOC 2 and Cyber
Essentials. `notVisible` is the item a later session trims for space: it does not get trimmed, because a page of
technical evidence with no framework claim on it is read as a framework claim unless it says otherwise in its own
header. The catalogue's `mscp` citations stay on the rows as provenance for three rules and never rise to here; its
`difference` and `origin` prose stays in the catalogue, out of reach of a document someone keeps.

## 3. Five states, two of them absences

`met` · `unmet` · `notReported` · `noObservation` · `departed`. `notReported` is a field the aperture did not
collect in a document we **do** hold; `noObservation` is a day we hold no document for; `departed` is such a day
with a `subject_departures` row behind it — the same days, a better word. The two absences never merge, and neither
is ever folded into `met` or `unmet`: a Mac nobody asked about, printed as a Mac that failed, is a fabricated
finding on a document someone keeps.

## 4. The three-way sum

> **met + unmet + not observed = the window**

`totals` prints it as `fleet`, `byRule` and `byDevice`, and it closes exactly. `notObserved` is therefore every day
the report cannot answer for, and `notObservedParts` names its pieces (`notReported`, `noObservation`, `departed`)
so §3 survives the sum. Above the (device, rule) grain, `window` is the report window times the rows folded into
that bucket. Quiet devices are **never excluded**: a Mac silent for three weeks appears by name with three weeks of
`noObservation`. The headline gets uglier deliberately — an auditor who finds the third number themselves stops
trusting the first two.

**Absent, never zero.** A rule nothing could be counted for has no `byRule` entry at all, not an entry of zeros —
[`posture-snapshot.md`](posture-snapshot.md)'s no-zero-priming rule, so a careless sum cannot hand a fleet nobody
assessed a clean bill. The three columns themselves always print: an identity a reader cannot check is not one.

**The clock is one second wide, and the boundaries take the floor.** Device time arrives whole — Jamf's
`reportDate`, parsed with the fraction dropped — but the two instants the report supplies itself, the window's edges
and a `departed_at`, are `datetime.now(UTC)` and carry microseconds. The artefact floors every instant it prints and
measures between the floored ones, so `window` is `floor(asOf) - floor(start)` and the buckets telescope to it
exactly: adjacent intervals share a boundary, and a shared boundary floored moves both sides together. Flooring each
*duration* instead is the version that does not add up — the default window puts a fraction in `met` or `unmet` and
its complement in the tail, and two truncations lose the second between them. Every composite figure in `totals` is
therefore the sum of the printed figures under it, `notObserved` of its `notObservedParts` included: the identity
holds on the `seconds` the artefact prints, not only on the floats behind them.

**Duration is exact in `seconds`**, which the identity is asserted on; `days` is the reading figure derived from it,
**absent** where it would round to zero, and `duration` then reads **"under one reporting interval"** rather than
`0 days` (R5 5.4). A zero meaning "we saw it once" wearing the costume of a zero meaning "it never happened" is the
defect [`diagnosability.md`](diagnosability.md) §1 forbids, and here it would be archived.

**A `days` column need not add up, and that is rounding rather than a missing day.** Every figure above holds in
`seconds`, which is exact; `days` is each of those seconds rounded to two places on its own, so three of them can land
a hundredth either side of the fourth — `11.57 + 11.57 + 66.85` against a window of `90`, and the arithmetic runs over
as readily as short. The page (§6) prints `days` and not `seconds`, so it is the one surface where the artefact can be
added up and not come out. Building the composite `days` from the printed parts instead would close that column and
open a worse hole — `window` reading `89.99` days beside a `seconds` of exactly ninety — so which figure gives way is
#219's to rule, not a session's to pick.

## 5. The endpoint, and what is not here

`GET /api/evidence/report?connectionID=&start=&asOf=` under **`AUDIT_READ`**, the permission and the argument
[`/api/system/share-log`](../backend/app/api/system.py) already made. `asOf` defaults to the ledger's heartbeat —
`max(observation_spans.last_collected_at)`, never `runs`, which purge at 30 days while the ledger has no retention
at all (R5 5.5) — and `start` to a quarter before it. Neither is clamped to the data: a window reaching past what
was observed answers with not-observed days. A connection with no observations is refused (409) rather than answered
with an empty document; [`troubleshooting.md`](troubleshooting.md) §2 step 5 has the words.

## 6. The page, on screen and as a file

**`/posture/compliance`** is where an auditor is sent ([#536](https://github.com/LoonSecIO/LoonInspect/issues/536)):
the second child of Posture, gated `audit:read` in the sidebar and the route alike — the endpoint's own permission,
whole-page, per [`data-access-grain.md`](data-access-grain.md). It picks a connection the account may read, takes
`start` and `asOf` at §5's defaults, and **renders the object**: header, `readThisFirst` from the key, the three-way
sum, `byRule` and `byDevice`. It computes nothing the object does not carry; its one arithmetic is a check —
`met + unmet + notObserved` against `window` on the exact seconds, **printed as a fault when it does not close**.
**Download** is on this page, and Settings › Connections keeps a link here rather than a second download. No
framework is named on it: a vitest greps the page's dictionary for the four words §2 refuses on the object.

`GET /api/evidence/report.html`, same permission and parameters, is the object as one **self-contained** HTML
document: no CDN, no font, no stylesheet, because it will be opened a year from now on a machine that cannot reach
us. The object travels **inside** it — `<script type="application/json" id="evidence-bundle">`, one selector then
`JSON.parse` — rather than beside it, where the two could be separated; `<` is written `\u003c` there, so a Mac
named `</script>` cannot end the block ([`ai-threat-model.md`](ai-threat-model.md): the fleet is untrusted input).
The response is an attachment named `evidence-<connectionID>-<start>-to-<asOf>.html`, following
[`/api/system/share-log`](../backend/app/api/system.py) in shape as well as in permission.

Print CSS is A4 portrait, table headings repeating, rows unbroken, and the **refusal on every sheet**. **No
server-side PDF and no stub for one**: a rendering service is a font problem and a permanent maintenance surface
bought on a guess, and whether a printed page is an acceptable artefact is a question the first assessor settles.
The page also says what it cannot answer rather than printing a thin table and letting a reader infer — five
sentences in `app.baseline.page`, stepped through in [`troubleshooting.md`](troubleshooting.md) §17. A connection
with no ledger at all has no sixth: the endpoint refuses it at 409 with its own words, so a page for it is never
rendered. **`notObserved` is where several facts wear one label**, and the sentence about it names each the page
cannot tell apart — the head before a Mac's first observation, and the tail after its last (a Mac gone quiet, no
sweep since, or up to the last two days of a window read after it closed) — because naming the alarming one alone
sends every reader to a run history with no missing run in it ([`diagnosability.md`](diagnosability.md) §2 rule 1).
It also says what is *not* there: the days between two of a Mac's reads carry the state forward, met or unmet, with
the silence in `longestGap` when it is over two days, so a sentence promising them as no observation would send an
auditor looking for absences the page printed as met. **Every interval** prints `observations` and `longestGap`
beside each row's stretch, under a paragraph that says where measuring stops (§1). §4's grain is on the page too:
the sum's heading reads **= the window × rows** and the prose above it gives the window's own length and both
multiples, so the reader who finds the third number can also check it.

No posture keys: the report's own wait for #183's follow-up, as #219 ruled.
