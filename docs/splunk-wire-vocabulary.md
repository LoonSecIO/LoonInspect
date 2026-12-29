# The v0 Splunk wire vocabulary

Status: **frozen** · Ruled in [#188](https://github.com/LoonSecIO/LoonInspect/issues/188),
2026-08-31 and 2026-09-01 · Timestamp semantics clarified prospectively on
2026-10-07 (see **Timestamp clarification** below) · Amended, additively, in
[#229](https://github.com/LoonSecIO/LoonInspect/issues/229),
[#220](https://github.com/LoonSecIO/LoonInspect/issues/220) and
[#113](https://github.com/LoonSecIO/LoonInspect/issues/113), 2026-09-02,
[#243](https://github.com/LoonSecIO/LoonInspect/issues/243), 2026-09-03 and
[#311](https://github.com/LoonSecIO/LoonInspect/issues/311), 2026-09-04 and
[#306](https://github.com/LoonSecIO/LoonInspect/issues/306), 2026-09-09 and
[#356](https://github.com/LoonSecIO/LoonInspect/issues/356), 2026-09-10 and
[#182](https://github.com/LoonSecIO/LoonInspect/issues/182) and
[#179](https://github.com/LoonSecIO/LoonInspect/issues/179), 2026-09-16 · Stamped on the
wire by [#223](https://github.com/LoonSecIO/LoonInspect/issues/223) (the `:change`
family), [#242](https://github.com/LoonSecIO/LoonInspect/issues/242) (the section tree
and `loon:run`) and [#277](https://github.com/LoonSecIO/LoonInspect/issues/277) (the
delta family), 2026-09-03 · Registry generated from
[`app/core/wire_vocabulary.py`](../backend/app/core/wire_vocabulary.py)

The vocabulary had been ruled three times, differently — the draft, #81 on 2026-08-24,
and the schema review on 2026-08-31 — with no single artifact holding the answer.
Whoever implemented next picked at random. This document is the answer.

It matters more than its size suggests. A `props.conf [<sourcetype>]` stanza accepts no
wildcards, so every string minted here is a hand-written stanza in a customer's Splunk
forever. SPL field names are case-sensitive, and a wrong one returns **zero rows with no
error** — the same argument `core/runs.py` already makes in writing for the
`runtype` / `run_type` rename.

**This document changes no code by itself.** The registry table below is generated from
`SECTIONS` in `app/mdm/jamf/contract.py` — the read aperture — so a section cannot be
collected without a name to travel under, and a name cannot outlive its section.
`tests/test_wire_vocabulary.py` fails on drift in either direction.

Companion documents: the casing law and the `deviceMeta` block are in
[`docs/runs.md`](runs.md) (#189); the envelope — `time` / `host` / `source` — is
[`app/core/wire.py`](../backend/app/core/wire.py); the `vuln` enrichment's own keys and
their lifecycle are [`docs/vulnerabilities.md`](vulnerabilities.md) (#113); what an
operator does with all of it is [`docs/splunk-setup.md`](splunk-setup.md).

---

## Timestamp clarification — 2026-10-07

Prospective catch-up policy: one scheduled sweep serves the most recent due occurrence
at claim time, instead of the oldest missed occurrence. Its event timestamps use that
window; no historical records are rewritten. `deviceMeta.shortDate` remains the UTC day
of the run window on every trigger. A delayed webhook retains its device `reportDate`
for event time, which can precede that day. No fields, sourcetypes or payload shapes are
added or renamed. See [`runs.md`](runs.md) §3 for timezone and DST behavior.

## 1. The sourcetype tree

```
loon:<vendor>:<platform>:<entity>[:<enrichment>]
```

**The producer token leads.** A sourcetype describes *format*, not provenance, and this
is LoonInspect's shape — fan-out grain, meta block, enrichment slots, envelope — not
Jamf's. Leading with `loon` makes `loon:*` the one token that finds everything this
product wrote in an index it shares with EDR, DHCP and identity logs.

**The vendor segment is insurance.** Addigy, Fleet and SimpleMDM produce records that
genuinely differ in shape; `loon:*:mac:app` covers them all in one dashboard on the day
they exist. Addigy's exists since #1228, as a preview: `loon:addigy:mac:app`. `pro` is dropped — Jamf School, if it ever happens, is `loon:jamfschool:*`.

**No vendor segment means LoonInspect's own assertions.** `loon:run` carries
`run.completed` and `run.failed`: statements about a run, not about a fleet. This is also
the standing answer to open question 4 of [`splunk-event-shaping.md`](splunk-event-shaping.md)
— LoonInspect's augmentations are **namespaced, not flattened** into Jamf's native fields.

**The leaf equals the body's wrapper key**, so `sourcetype=loon:jamf:mac:app` implies
`app.*` and there is one vocabulary rather than two.

**The trailing compound survives.** `loon:jamf:mac:app:vuln` keeps `*:vuln` working as a
search across every subject and every vendor.

## 2. The registry

Generated from `SECTIONS`. One row per collected section, in the order the contract
declares them.

| Contract section | Jamf response key | Wrapper key | Sourcetype |
| --- | --- | --- | --- |
| `general` | `general` | `general` | `loon:jamf:mac:general` |
| `hardware` | `hardware` | `hardware` | `loon:jamf:mac:hardware` |
| `operating_system` | `operatingSystem` | `operatingSystem` | `loon:jamf:mac:operatingSystem` |
| `user_and_location` | `userAndLocation` | `userAndLocation` | `loon:jamf:mac:userAndLocation` |
| `purchasing` | `purchasing` | `purchasing` | `loon:jamf:mac:purchasing` |
| `security` | `security` | `security` | `loon:jamf:mac:security` |
| `disk_encryption` | `diskEncryption` | `diskEncryption` | `loon:jamf:mac:diskEncryption` |
| `applications` | `applications` | `app` | `loon:jamf:mac:app` |
| `extension_attributes` | `extensionAttributes` | `ea` | `loon:jamf:mac:ea` |
| `group_memberships` | `groupMemberships` | `group` | `loon:jamf:mac:group` |
| `configuration_profiles` | `configurationProfiles` | `profile` | `loon:jamf:mac:profile` |
| `local_user_accounts` | `localUserAccounts` | `localUserAccount` | `loon:jamf:mac:localUserAccount` |
| `certificates` | `certificates` | `cert` | `loon:jamf:mac:cert` |
| `software_updates` | `softwareUpdates` | `update` | `loon:jamf:mac:update` |

**Stamped since [#242](https://github.com/LoonSecIO/LoonInspect/issues/242), 2026-09-03.**
Each string above is the `sourcetype` of the sub-events the fan-out expands one
`device.inventory` snapshot into — one HEC event per section item, `app/core/hec_fanout.py`,
read off `registry_rows()` and spelled nowhere else — on Splunk HEC deliveries only. A
scalar section is one sub-event; a list section is one per item; the sub-event body is the
item plus the three keys of §6. What one looks like, and what a delivery carries, is
[`runs.md`](runs.md) §4; the operator's stanzas are [`splunk-setup.md`](splunk-setup.md) §6.

Enrichments — LoonInspect's own answers about a Jamf object, carried on that object's
sub-event rather than as sub-events of their own:

| Carrier | Enrichment | Sourcetype |
| --- | --- | --- |
| `app` | `patch` | `loon:jamf:mac:app:patch` |
| `app` | `vuln` | `loon:jamf:mac:app:vuln` |
| `app` | `alert` | `loon:jamf:mac:app:alert` |

On the wire, `alert` is LoonInspect's own latch on an object — a fact it asserts about an
app, the NEW-app latch first ([#101](https://github.com/LoonSecIO/LoonInspect/issues/101))
— never the customer's Splunk saved-search alert. A LoonInspect `alert` is what a saved
search fires *on*; everywhere else this product's documentation says *alert*, it means the
customer's. Nothing writes the block in v0 (§6).

Changes are their own sourcetypes, not inline keys (#81 ruling 6): an inline key describes
what IS, a sourcetype describes what HAPPENED. One string per entity a `device.change` can
name, generated the same way — fourteen sections and two definition subjects:

| Subject | Wrapper key | Sourcetype |
| --- | --- | --- |
| `general` | `general` | `loon:jamf:mac:general:change` |
| `hardware` | `hardware` | `loon:jamf:mac:hardware:change` |
| `operating_system` | `operatingSystem` | `loon:jamf:mac:operatingSystem:change` |
| `user_and_location` | `userAndLocation` | `loon:jamf:mac:userAndLocation:change` |
| `purchasing` | `purchasing` | `loon:jamf:mac:purchasing:change` |
| `security` | `security` | `loon:jamf:mac:security:change` |
| `disk_encryption` | `diskEncryption` | `loon:jamf:mac:diskEncryption:change` |
| `applications` | `app` | `loon:jamf:mac:app:change` |
| `extension_attributes` | `ea` | `loon:jamf:mac:ea:change` |
| `group_memberships` | `group` | `loon:jamf:mac:group:change` |
| `configuration_profiles` | `profile` | `loon:jamf:mac:profile:change` |
| `local_user_accounts` | `localUserAccount` | `loon:jamf:mac:localUserAccount:change` |
| `certificates` | `cert` | `loon:jamf:mac:cert:change` |
| `software_updates` | `update` | `loon:jamf:mac:update:change` |
| `computer_group` | `computerGroup` | `loon:jamf:mac:computerGroup:change` |
| `extension_attribute_definition` | `extensionAttributeDefinition` | `loon:jamf:mac:extensionAttributeDefinition:change` |

A script edit emits `device.change` with field `script`. Its old and new values, text and digest are absent.

**`:change` is a family marker, not a wrapper-key promise.** The leaf rule in §1 is scoped
to section and enrichment leaves. `device.change` already ships `change` as a scalar verb
— `changed` / `added` / `removed` / `updated` — and that is the key an analyst's
`change=removed` search wants; giving the family a `change{}` wrapper would have meant
renaming a shipped key, which clause 2 forbids. What the leaf carries instead is the
trailing-compound property: `*:change` pulls every change across every subject and every
vendor, exactly as `*:vuln` does.

**`computerGroup` names a subject, not a section.** A smart group's definition is its own
ledger subject with no entry in `SECTIONS`, so its segment is the camelCase of that subject
kind. `group` is already the device's `group_memberships` section, and a group has to stay
distinguishable from the definition of a group (§3). The bare `loon:jamf:mac:computerGroup`
is implied by the tree and deliberately not minted — nothing writes it.

Ruled 2026-09-03 on [#243](https://github.com/LoonSecIO/LoonInspect/issues/243) and
stamped the same day by [#223](https://github.com/LoonSecIO/LoonInspect/issues/223) — the
first sourcetypes the product ever sent, because a change is already one event per
changed thing. `wire_vocabulary.change_sourcetype()` decides the string and
`app/core/outbox.py` sends it, on Splunk HEC deliveries only; a subject with no wrapper is
delivered unstamped rather than failing, and every other destination type gets the
canonical event. The operator's side of it — which stanzas this implies — is
[`splunk-setup.md`](splunk-setup.md) §6.

And LoonInspect's own assertions: `loon:run`, carrying `run.completed` and `run.failed`
since [#242](https://github.com/LoonSecIO/LoonInspect/issues/242) — the same change as the
section tree, because the "shape about to change" reason that held the tree back never
applied to a run event. `ASSERTION_EVENT_TYPES` names the two, and `app/core/runs.py`
reads its event-type constants from there so the string and the producer cannot drift.

**Thirty-four strings are stamped, and every one comes from this module** (#222's
acceptance, closed by #242): the fourteen section strings on the fan-out, `loon:run` on
the run family, the sixteen `:change` strings on the change family,
`loon:inventory:changed` on the delta family
([#277](https://github.com/LoonSecIO/LoonInspect/issues/277), 2026-09-03, stamped the day
before the flip), and `loon:departure` on the departure family described next
([#179](https://github.com/LoonSecIO/LoonInspect/issues/179), 2026-09-16). The summary family adds `loon:inventory:summary` (#594). The departure count moved
by one and not by two because that family's **two event types share the one string** — the
number to count is stanzas, not types, and [`splunk-setup.md`](splunk-setup.md) §6 counts
the stanzas. Still under the HEC input's own default: only the test event, which is
meant to be identifiable rather than routed. The three enrichment strings are minted with
no writer (§7).

**The departure family — `loon:departure`, two event types, one string**
([#179](https://github.com/LoonSecIO/LoonInspect/issues/179), ruled 2026-09-16, carrying
[#135](https://github.com/LoonSecIO/LoonInspect/issues/135)'s R3). A departure is not a
wrapper around a Jamf object — it is derived from an *absence* — so it takes the no-vendor
assertion form the way `loon:run` does, and there is no `loon:jamf:mac:*` spelling of it.

| Event type | Sourcetype | Subject kinds on `subjectKind` |
| --- | --- | --- |
| `subject.departure` | `loon:departure` | `computer`, `computer_group`, `extension_attribute_definition` |
| `subject.returned` | `loon:departure` | the same three |

**One `props.conf` stanza carries both types.** `event=` separates them at search time,
which is what `event=` is for; two sourcetypes for one shape would be two stanzas to keep in
step and a `loon:departure*` wildcard to remember. Two *event types* rather than one type
with a `returned` state, because a subscriber that wants only returns subscribes to returns,
and a search for departures is not a search that has to exclude the returns hiding inside it.

The body is `subjectKind`, `subjectLabel`, `state`, `noticeDay`, `departedAt`, `occurredAt`,
`lastSeenAt`, `deviceCount`, `event`, `jobID`, `deviceMeta`; a return carries `departedAt` —
the departure it closes, so pairing is exact under repetition — plus `absentForDays`,
`matchedBy` and `priorJamfProID`. **`deviceCount` is LoonInspect's last count of the Macs
carrying that subject, not Jamf's**, which cannot be asked once the subject is gone: a
receiver reading `412` must not read it as a number Jamf agreed with. On an object the
envelope's `host` is **absent** — the subject is not a Mac, the same ruling that keeps `host`
off a `computer_group` change — and `source` is the Jamf instance, so one search still
collects every family a single Jamf Pro produced. `deviceMeta` degrades by subject kind
exactly as it does on `device.change`, and a departure carries **no `eventID`**: it names a
*pull* of that subject, and a departure has none.

**A Mac is the one subject with a tail** ([#495](https://github.com/LoonSecIO/LoonInspect/issues/495),
2026-09-16). `subjectKind: computer` emits `state: departed`, `noticeDay` 1..7, **one per UTC day** — driven
by the device census, never a timer: a day without a clean one sends nothing, is never backfilled, and
`noticeDay` jumps. A **guaranteed** terminal `state: removed` closes the tail on the wall clock **Devices**
drops it on, clean census or not, never for a Mac the emitting census named. `deviceCount` is absent, `host`
**is** the hostname, and `deviceMeta` is the **whole block the `Device` row last knew**, degrading to the
object block when that row is gone. A Mac's `subject.returned` is the family's one asymmetry:
`deviceMeta.eventID`, a real pull, and after a re-enrolment `matchedBy: serialNumber` with `priorJamfProID`.

## 3. Why some wrapper keys are short and some are not

**Short where the fan-out is high; long where the section is one-per-device.** The block
is written onto every sub-event a device produces, so a section that expands into a
hundred rows pays for its name a hundred times, and one that appears once does not.

**Ambiguity overrides brevity.** `user` / `account` was rejected because
`userAndLocation` and `localUserAccounts` become indistinguishable — the same failure the
contract's *"field names readable English, no abbreviations"* rule exists to prevent.
This is the reason the table is published rather than left derivable: nothing tells a
reader, or an agent writing SPL, that `applications` shortens to `app` while
`operatingSystem` does not.

`patch`, `vuln` and `alert` are short by the same rule. They ride the highest fan-out
object the product emits — one per app, per device — and none collides with anything.

> **Correction, 2026-09-01.** #81 ruling 5, the vulnerability-summary wire design, and
> the #113 CVE scope all carried `vulnerabilities{}`, and by extension `patching{}`.
> Those records are superseded by this table. The brevity rule applies cleanly where
> nothing is ambiguous, and the competing spellings were precedent rather than argument.

> **Correction, 2026-09-02.** #81 ruling 5 parked `alerts{}`, and #101, #106 and the
> posture tape's `alerts.open` / `alerts.opened_24h` carry the plural. On the wire the key
> is `alert` — singular, like every other wrapper, ruled in
> [#229](https://github.com/LoonSecIO/LoonInspect/issues/229). The posture keys are a
> different vocabulary and keep their spelling: this document governs the wire only (§4),
> as `macos` in the data-sharing payload already sits beside `mac` in the sourcetype. The
> field that grades an alert is `level`, reusing the change log's closed
> `high | normal | low`, never `severity`.

## 4. Casing

> Wire keys are camelCase. The token `ID` is uppercase wherever it appears; every other
> initialism follows camelCase.

Narrow deliberately, ruled 2026-09-01. A general "all initialisms are uppercase" rule
contradicts the wrapper keys `ea` and `cert` above, and would mint `CVEID`, `OSVersion`
and `MDMProvider`. Under the narrow clause the vocabulary gets `cveID`, `kevListed`,
`epssScore`, `osVersion`.

A vendor's native key keeps the vendor's spelling — Jamf writes `bundleId`, so the wire
does too. The rule governs LoonInspect-minted keys.

**Scope: the wire only.** `connectionId` in the REST API and `last_run_summary` in the
database are unaffected. The case-sensitivity argument applies to what a customer types
into a search bar, not to this product's own HTTP contract, and renaming the query
parameter would churn the frontend and break bookmarked URLs for no consumer's benefit.

The id vocabulary, ruled in #189 and applied: `eventID`, `jobID`, `connectionID`,
`jamfProID`. An Addigy Mac's own ID is `addigyAgentID` (ruled 2026-12-24, #1228), the
thirteenth and last key `deviceMeta` has room for: an event carries it or `jamfProID`, never
both, and an event about an Addigy policy carries neither. `collectionID` was in this list because the block shipped it, not because
#189 ruled it in — the ruling refused it, and it was removed from `deviceMeta` along with
`comparison`. Its casing stands if a run-family key ever carries the collection; nothing
emits one today. See [`runs.md`](runs.md) §4.

**One minted key on a vendor object.** The extension-attribute item is Jamf's object
verbatim — `definitionId`, `name`, `values`, `dataType`, `inputType`, `multiValue`,
`options`, `description`, `enabled`, each under Jamf's spelling — plus `source`, the one
key LoonInspect mints inside a Jamf object anywhere on the wire: the response key the
array was found under (`extensionAttributes`, or the display section `general`,
`hardware`, `operatingSystem`, `userAndLocation`, `purchasing`). Ruled on
[#197](https://github.com/LoonSecIO/LoonInspect/issues/197); the contract discards it and
the wire keeps it, on purpose — [`jamf-observations.md`](jamf-observations.md) §7. It is
unrelated to the envelope's `source` (the Jamf instance): the item's key lands as
`ea.source` under Splunk's JSON extraction, and the envelope field is never in the body.

## 5. Additive-only

Without this in writing there is no licence to add `patch{}` or `vuln{}` later at all —
a key added to a shipped contract is a breaking change by default. These clauses are the
licence. Clause one is verbatim from #188's acceptance list; the set is asserted against
`ADDITIVE_ONLY_CLAUSES` in `app/core/wire_vocabulary.py`.

1. **New keys may appear; consumers must ignore unknown keys.**
2. A key's name, type and meaning never change once shipped. A different meaning is a
   different key.
3. A key that ships is never removed. A key that stops being computed ships its
   null-equivalent, or is absent under the null-dropping rule that already governs
   `deviceMeta`.
4. Absence of a key means the event predates it, never that its value is "none". A
   vocabulary needing to say *never* says so with a sentinel — which is why
   `daysOldestPublished` uses `-1`.
5. A sourcetype string, once minted, is permanent. New shapes get new sourcetypes;
   existing ones are not repurposed.
6. `schemaVersion` rides the `deviceMeta` block and **never** the sourcetype. A version
   in the sourcetype breaks every dashboard on every bump, so it never gets bumped, so it
   is a lie.

`loon:departure` is the thirty-second string, minted 2026-09-16 under clause 5 and
therefore permanent; `subject.departure` and `subject.returned` are new names under
clause 1 and take nothing away from any family that already shipped.

`patch.jamfPatch.detection` is a new key under clause 1, ruled 2026-09-11 on
[#386](https://github.com/LoonSecIO/LoonInspect/issues/386): `inventory` or
`extension_attribute`, which of the two witnesses an app's Jamf Patch answer rests on
([`jamf-patch-matching.md`](jamf-patch-matching.md) §4a). Every key that shipped before it
means exactly what it meant.

> **Correction, 2026-09-02.** Clause 4 cited its sentinel example as `days_oldest`, a
> snake_case name minted before this document froze camelCase and before
> [#113](https://github.com/LoonSecIO/LoonInspect/issues/113) named the clock in the key.
> The clause is unchanged in substance; the key it cites is `daysOldestPublished`, and
> the vulnerability contract it belongs to is [`docs/vulnerabilities.md`](vulnerabilities.md).

`schemaVersion` is deliberately distinct from `CONTRACT_VERSION`
(`app/mdm/jamf/contract.py`), which governs observation digests and never appears on a
delivered event. It ships today as `WIRE_SCHEMA_VERSION` in `app/schemas/payload.py`.

## 6. The keys every sub-event carries

Three, whatever sourcetype the sub-event lands under. Ruled on
[#220](https://github.com/LoonSecIO/LoonInspect/issues/220), 2026-09-02, and named here
rather than in the builder because the fan-out ([#242](https://github.com/LoonSecIO/LoonInspect/issues/242))
was not written yet and the first sub-event ever emitted had to be right. The fan-out is
built (2026-09-03, `app/core/hec_fanout.py`) and reads this tuple; it spells none of the
three by hand.

| Key | What it carries | Ruled |
| --- | --- | --- |
| `event` | The snapshot's own type, verbatim | #220 |
| `jobID` | The run, at the sub-event root | #220 |
| `deviceMeta` | The identity of the pull, whole | #189 |

**`event` is the snapshot's type, not the sub-event's.** Nothing mints
`device.inventory.app`. `sourcetype` is what says an event is an app rather than a
certificate — §1's leaf rule already guarantees that — and `event` is what keeps
`event=device.*` selecting the whole fan-out from one predicate, the same
single-discriminator argument that moved the run families off `event_type`
([`runs.md`](runs.md) §4). It also leaves a sub-event legible on a destination that carries
no sourcetype at all.

**`jobID` sits at the sub-event root and inside `deviceMeta`.** The duplicate is the
ruling: the root copy makes the bare `jobID=$id$` join work across every family and every
sub-event, and the nested copy stays because a customer's SPL may already name it and an
unknown field returns zero rows with no error. [`runs.md`](runs.md) §4 carries the full
argument.

**`deviceMeta` is why the cap is thirteen.** Every key in it is written once per app, per
extension attribute, per certificate and per profile. A fourth key proposed for this list
is a #189 decision about a cost measured in fields × events × devices × syncs, not a
naming one.

The event the fan-out expands is the per-device snapshot, `device.inventory`
([#241](https://github.com/LoonSecIO/LoonInspect/issues/241)): it carries all three at its
root, once, and each of its list items is already the sub-event body minus these three —
`{"app": {…}, "patch": {…}, "vuln": {…}}` — so the split is iteration, not reshaping
([`runs.md`](runs.md) §4). That is what `app/core/hec_fanout.py` does: the sub-event body
is the item, then `event` and `jobID`, then `deviceMeta` (§6a) — under `sourcetype(wrapper)`, with the envelope hints beside it. The snapshot's fourth
head key, `occurredAt`, does **not** ride the sub-event: these three are the complete list,
and the same instant travels beside every sub-event as the envelope's `time`. Under
additive-only clause 3 omitting it is the reversible direction.

### 6b. The two keys a record carries and a HEC sub-event does not (#306)

Amended additively, 2026-09-09. The snapshot fans out on **every** destination type now,
not only `splunk_hec` ([`runs.md`](runs.md) §4), and the three types that are not Splunk
have no envelope to keep transport in. Two facts HEC puts beside the body therefore ride
*in* the body on that wire, and only there:

| Key | Why it cannot stay in the envelope |
| --- | --- |
| `sourcetype` | It is the only thing that tells the 107 records of one device apart — `event` is `device.inventory` on all of them, by the rule above. Same name as the envelope field, so §1's tree is one vocabulary across both wires rather than two. |
| `occurredAt` | The paragraph above omits it *because* "the same instant travels beside every sub-event as the envelope's `time`". On a record destination it does not travel: the outbox pops the envelope for every type. The premise is false there, so the conclusion does not hold. |

This is clause 1, not an exception to clause 2: two keys **appear** on a wire, nothing is
renamed, nothing changes meaning, and `occurredAt` is the snapshot head's key copied
verbatim rather than a new spelling of one. Clause 5 is untouched — no string is minted or
repurposed, the same `sourcetype(wrapper)` values ride a different slot.

`time`, `host` and `source` do **not** follow them into the body. `host` is already
`deviceMeta.hostName` (#189's ruled duplicate), and `source` is the Jamf instance, which
the operator who created the destination already knows — carrying either would spend the
most-multiplied bytes on the wire to say something the record already says.

The single-event families keep no `sourcetype` outside Splunk. Each is self-describing at
the grain it ships — a `device.change` carries `subjectKind` and `section`, a run event's
`event` is its own discriminator — so none of them has the problem this solves.

### 6c. `comparison: "re-emit"` on `run.completed` (#356)

Amended additively, 2026-09-10. `run.completed` has carried `comparison` since #92 with two
values, `baseline` and `delta` ([`runs.md`](runs.md) §4). A third rides now: **`re-emit`**,
the run that emits every device's current snapshot regardless of delta, for the half of an
outage the redrive (#91) cannot reach. Clause 1, not clause 2: no key appears, none is
renamed, and the two existing values keep their meaning. Ruled its own word rather than
`baseline` on 2026-09-10 because a search that counts baselines is counting first sweeps,
and a re-emit is not one.

What a consumer sees: the re-emitted `device.inventory` events carry the re-emit run's own
`jobID` and a fresh `deviceMeta.eventID`, and `deviceMeta.trigger` is `manual`. They are
**not** duplicates of the events that were lost — they are a newer observation of the same
devices — so the dedup story is the redrive's ([`splunk-setup.md`](splunk-setup.md) §7):
latest `eventID` per device wins, and a lost event's absence is filled rather than doubled.

### 6d. `objectDeparted` and `departedAt` inside `device.change`'s `details` (#182)

Amended additively, 2026-09-16. `details` is the change family's per-change extras bag and has carried
`changedFields`, `criteriaChanged` and `collapsedSystemApps` since #223. Two keys join it on the rows a
*deleted object* produces — a `group_membership` or `extension_attribute` removed because the group or
the definition itself is gone (`subject_departures`, #181): **`objectDeparted`**, always `true` where
present, and **`departedAt`**, the ISO instant the census found it absent. Absent means what absence
always means here: the object is still there, and `criteriaChanged` answers the removal alone. On a
membership row the two arrive with `criteriaChanged` explicitly `null`. Clause 1, not clause 2.

Those rows are graded `level: low`, which the default preset does not record at all, so no destination
receives them unless the tenant sets *Everything* — then they fan out like any other row and a search reads
`details.objectDeparted=true`. The object's own departure event is #179's: not minted, `KNOWN_EVENT_TYPES` untouched.

### 6a. The order those keys appear in

Added [#286](https://github.com/LoonSecIO/LoonInspect/issues/286), 2026-09-04. **Every
delivered event, in every family, on every destination type, is laid out the same way:**

1. The family's own keys — the section object, the delta's `addedApps`, the run's counts —
   in their existing relative order.
2. `event`, then `jobID`.
3. `deviceMeta` last, wherever the family carries it.

**The content leads, and the head trails, because they are read differently.** `event` and
`jobID` are *search* keys: within one result set they are the same two values repeated on
every row, so leading with them spends the most valuable screen space in Splunk on the
least informative bytes on the event. They are reached for in SPL — `jobID=$id$`,
`event=device.*` — where position is irrelevant, because a field's worth to a search does
not depend on where it sits in the document. `deviceMeta` trails for that reason twice
over: it is the largest block on the event (§6's thirteen keys, written once per app, per
EA, per certificate and per profile) and it is identical across every sub-event of one
device. What varies, and what the reader opened the event for, is first.

This is the shape the Jamf Pro Add-on for Splunk (v2) shipped, where each event was a
hand-written dict literal with the section object at the top. That technique cannot survive
this product's storage: `event_outbox.payload` is `jsonb`, Postgres normalises object keys
by length then bytewise, and whatever a producer wrote is gone before delivery reads the
row — the delta family was shipping `deviceMeta` wedged between `addedApps` and
`occurredAt` because that is where key *length* put it. So the order is imposed at delivery
instead, by `wire_vocabulary.ordered_event_keys`, which every family routes through
including the fan-out. One rule, one implementation: the fan-out and the single-event
families cannot drift into two layouts that agree until they don't.

**This is a reading rule, not a wire rule, and the distinction is the point.** JSON objects
are unordered by specification, so no consumer may depend on this and none can — it changes
no name, no type, no value and no sourcetype. It therefore sits *outside* the additive-only
clauses of §5 rather than needing one of them, and it is why the order could be imposed
after the vocabulary froze.

A key added later under clause 1 joins the content, ahead of the head, with no edit to the
rule. The alternative considered and refused was a per-family table of key orders, which
every future amendment would have to update and which would be wrong the first time someone
forgot.

Pinned in `tests/test_hec_fanout.py` by assertions over `list(body)` — deliberately not
`set(body)`, which every older assertion in that file uses and which is order-blind, which
is why the missing order went unnoticed until events were read in Splunk.

## 7. What is ruled here but not yet built

The vocabulary is frozen; what follows from it and is not yet implemented has its own
issue rather than living on as a footnote.

| Consequence | Issue |
| --- | --- |
| The three enrichment strings — `loon:jamf:mac:app:patch`, `:vuln`, `:alert` — are minted with no writer, because an enrichment rides inline on the app sub-event under its own key (§2). `:vuln` is reserved for the lifecycle records of [`vulnerabilities.md`](vulnerabilities.md) §6; `:patch` and `:alert` name shapes nothing produces. `patch{}` and `vuln{}` themselves ship on every app sub-event since #241/#242, and both have since been populated **without stamping anything** — [#249](https://github.com/LoonSecIO/LoonInspect/issues/249) for `vuln{}` (2026-09-03) and [#311](https://github.com/LoonSecIO/LoonInspect/issues/311) for `patch.jamfPatch{}` (2026-09-04): each is an inline enrichment on `loon:jamf:mac:app`, because taking the compound for either would force `loon:jamf:mac:app:patch:vuln` on an app carrying both blocks, and a `props.conf` stanza takes no wildcards. The earlier 33 stamped strings included #594 adding `loon:inventory:summary` after #179 minted `loon:departure` on 2026-09-16, and neither enrichment moved the registry | post-v0 (`vulnerabilities.md` §10) |
| `alert` is still minted with no writer. #101 shipped the alerts table and the Needs Attention rows (2026-09-04) with **nothing on the wire** — but it wrote the block's shape down rather than leaving it to be invented under deadline: always present, `{"open": false}` or `{"open": true, "kinds": ["new_app"]}`, graded by the change log's `level`. The shape and the closed kind vocabulary are [`alerts.md`](alerts.md) §8 and §2; emitting them later is additive under clause 1, and clause 2 will freeze them the day they first ship | [#101](https://github.com/LoonSecIO/LoonInspect/issues/101) |


## Inventory summaries (#594, additive amendment pending review)

| Event family | Stamped sourcetype | Registry constant |
| --- | --- | --- |
| `device.inventory.summary` | `loon:inventory:summary` | `INVENTORY_SUMMARY_SOURCETYPE` |

Issue #852 adds two optional strings to the summary event. `requestedModel` names the
model LoonInspect sent to the provider. `reportedModel` names the model returned in the
response. A cached briefing retains the available model names from its original inference.

The thirty-third stamped string is minted in `app/core/wire_vocabulary.py`; the producer
reads `INVENTORY_SUMMARY_EVENT_TYPE` from the same module. It is LoonInspect's derived
briefing rather than a Jamf wrapper. It never changes an existing inventory event.

Kyle ruled on review: **emit meaningful changes only**. Only `completed` and `cached`
briefings of changed evidence emit this family. `No updates`, baseline, incomplete,
dropped and failed outcomes remain local state/counters/logs, not SIEM receipt events.
Optional values are absent, recursively, never JSON null. New vocabulary is proposed
in this unmerged PR; the additive-only rule applies once it ships.

The complete field/type/absence contract, including every nested `evidence` key, is
[Inventory summary wire contract](inventory-summaries.md#wire-contract). #644 (2026-09-25)
added `extension_attributes` to `evidenceScope` and the `extensionAttributes` change section
additively; a consumer that keyed on the four earlier scope strings sees them unchanged. CVE identifiers
use the frozen `vulnIDs` spelling and the truncation flag `vulnIDsTruncated`.
HEC `time` equals the source observation time; `queuedAt` is actual job creation time,
`sourceEnqueuedAt` is the source outbox enqueue time, and `generatedAt` is completion.

### Targeted device refresh runs (#605)

Added 2026-09-20: `run.completed` now carries `lockClass`, the same string used by
the runs API (`device_sweep`, `webhook`, `re_emit`, or `device_refresh`). Existing
fields retain their names, types, and meaning. `device_refresh` is one computer read
from Jamf by “Update this device”, with `trigger=manual`; it is not a fleet census.
Full-sweep monitoring must filter `lockClass=device_sweep` on new events, rather
than treating every manual completion as a fleet scan. Older events lacking this
field retain their prior meaning. The targeted read uses the usual inventory,
change, summary, and run-failure families; no device-event shape changes.

### MCP connection audit actions

The audit vocabulary adds `mcp.access.changed` for organization consent changes and
`mcp.tool.called` for tool attempts. The existing audit envelope is unchanged. Tool
events identify the connection through the API-token actor and the tool through
`target_type: "mcp_tool"` and `target_id`; arguments, credentials and returned fleet
values are omitted. Outcomes include `succeeded`, `refused`, `failed`, `timed_out`,
`cancelled`, `timed_out_outcome_unknown` and `cancelled_outcome_unknown`. An unknown
outcome means a dispatched write may still finish; it must not be counted as a
prevented action. MCP disclosure categories are recorded separately in the `ai`
share-log tier before a successful result is returned to the client.

### Paid-access administrator audit actions (#622)

The audit vocabulary adds `intelligence.activated`,
`intelligence.credential.rotated` and `intelligence.disconnected`, each with
`target_type: intelligence`. These record successful local administrator changes
without activation secrets, bearer credentials or capability URLs. No inventory
envelope, assessment vocabulary or posture key is redefined.

### Installed application patch-plan audit actions

The audit vocabulary adds four actions with `target_type: patch_plan` and a UUID
`target_id`. `patch-plan.created` carries `applications` (integer), `revision`
(integer) and `sha256` (string). `patch-plan.review.updated` and
`patch-plan.exported` carry `revision` and `sha256`. `patch-plan.investigation.started`
carries `provider` (the requested provider string, or null when AI was not requested).
These events record local planning, review and export, not patch deployment or
remediation. Operator notes, inventory rows and prompts are not copied into the audit
event. Existing event families, envelopes and posture keys retain their meanings.

### Device-scope AI proposal audit action

`device-scope.proposal` records `outcome` (`proposed`, `unsupported`, `unusable`, `error`)
and `provider`. Completed attempts carry requested `model`; `proposed` adds the
inventory-derived integer `matched_devices`, `unusable` adds integer `latency_ms`, and
`error` adds `error_kind`. This action has no saved-scope target. It contains no prompt,
model response, device identifiers or generated filter. The AI disclosure log records
feature `device_scope_proposal` with fields `query_text`, `current_device_scope`,
`connection_names`, `group_names_and_ids`, `extension_attribute_names_and_ids`.

### Repeated sign-in refusal audit actions

The audit vocabulary adds `auth.passkey.refused.repeated` and `auth.login.blocked.repeated`. Each closes a run of
the same refusal. The run's first refusal is still an `auth.passkey.refused` or `auth.login.blocked` event, with its
shape unchanged.

- **Passkey sign-in.** A refusal that names no account runs for a minute per `reason`.
- **Locked password sign-in.** A sign-in refused while its `(identifier, address)` pair is locked runs until the
  lock ends.

The closing event carries the last refusal's metadata plus these keys:

- `repeated` (integer): how many refusals came after the first;
- `first_repeat_at` and `last_repeat_at` (ISO 8601 UTC strings);
- `several_addresses` (boolean): when it is true, `ip` is null;
- `several_keys` (boolean): when it is true, the event carries no target and none of the refusals' metadata.

These refusals are no longer one event each when they repeat. A count of them is the number of first events plus the
sum of `repeated`, and an alert on events per minute counts runs rather than attempts. A passkey refusal that names
an account (`counter_went_backwards`), and every other action, keeps one event per occurrence. Existing event
families, envelopes and posture keys keep their meanings.

### Password changes on My Account

A password change refused during the sign-in wait emits `account.password.changed` with
`outcome` set to `failure` and `metadata.reason` set to `locked`. An incorrect current password
keeps the existing `current_password_incorrect` reason. A request that needs a fresh sign-in
with an existing factor records `recent_factor_required`. A session that ends during the
change records `session_ended`. A concurrent password change, reset or disable keeps the
existing `contained_in_flight` reason.

### Agent run audit action and actor (#1169)

> **v1.10.0 (#1393).** The standing order variants below describe development builds.
> Only signed-in sessions can start new runs. The action names and meanings stay reserved.

Both names below were ruled on 2026-12-19: the action `agent.run.started`, and the actor type
`agent_run` with its label `<email> via agent run <run UUID>`.

The audit vocabulary adds `agent.run.started`, written when an agent's run begins and before it
reads anything. Its actor is the account that asked. `target_type` is `agent_run` and `target_id`
is the run's UUID. Its metadata is `permissions` (the sorted read permissions the run holds),
`expires_at` (an ISO 8601 UTC string to the whole second, at or after which the run reads nothing)
and `lifetime_seconds` (a number). It carries no question, no
answer and no session identifier.

A standing order's run (ruled 2026-12-20) writes the same action with nobody signed in. Its actor
is then the `system` actor of the order's organization and not an account, so `actor_id` is null.
Its metadata adds `order_id` (the order's UUID), `author_account_id` and `author` (the id and the
email of the account that kept the order). The standing orders' worker starts these runs.

It adds `agent.run.ended` (ruled 2026-12-20), written once when that run is over, however it ended.
Its actor is the account that asked, as on the start record, and never the run's own actor.
`target_type` is `agent_run` and `target_id` is the run's UUID. `outcome` is the word the run
ended with, not `success` or `failure`: `answered`; one of the run's own stops, such as
`time_cap`, `no_answer` or `model_error`; `stopped`, when the person who asked stopped it;
`agent_off`, when the organization's switch was turned off while it ran; `card_changed`, when the
OpenAI-compatible card was saved again or removed while it ran; `interrupted`, when the
application stopped first; or `internal_error`. Its metadata is `model_calls` and
`tool_calls`, two counts. The record is written by whichever write ended the run's stored row,
with the word and the counts that write stored, so a run has one end record and it says what the
row says; a run stopped part-way carries the calls it had made. A run whose process was killed,
or whose last write the database did not take, has a start record and no end record until its
row is marked `interrupted`: by the person's next read or stop of it, or by the nightly
cleanup, from three minutes after the question. That record's `actor_id` and `actor_label` are
both the account's id, and both its counts are 0. It carries no question, no answer and no
session identifier.

A standing order's run (2026-12-21) writes its end record as it writes its start: under the
`system` actor of the order's organization, with `order_id`, `author_account_id` and `author`
beside the two counts. `author` is the account's email, or its id when the row was marked
`interrupted` by a process that never knew the email. `stopped` then means the order's author
stopped it. Before this, an end record had only ever been an account's.

It also adds one `actor_type`, `agent_run`, for the reads a run makes: `actor_id` is the run's UUID
and `actor_label` is `<email> via agent run <run UUID>`. Today that actor appears on
`authz.denied`, which a run's refused read writes as any caller's does; a read refused because its
route is not one a run may use has `metadata.reason` set to `agent_run_route`. A consumer that
groups by `actor_type` sees a new value beside `account`, `api_token`, `system` and `anonymous`.
Audit events ride no destination yet, so no sourcetype changes. Existing event families, envelopes
and posture keys keep their meanings.

### Standing order audit actions (#1169)

> **Retired in v1.10.0 (#1393).** LoonInspect no longer emits the five actions below.
> Their names and fields remain here for readers of older audit records.

The audit vocabulary adds five actions for a standing order, a question the agent has answered
that a person keeps. Four are written by a person's request, and the fifth by the worker that asks
the question again. Each is written once, after its write has committed: `agent.order.created`
when a person keeps an answered run as an order, `agent.order.renewed` when its author gives it
another 30 days, `agent.order.stopped` when an administrator stops it, and `agent.order.deleted`
when its author deletes it and its findings with it. The actor is the account that pressed, except
in the second form of `agent.order.stopped`, below.
`target_type` is `agent_order` and `target_id` is the order's UUID.

`agent.order.created` carries `run_id` (the UUID of the run the order was kept from), `expires_at`
(an ISO 8601 UTC string) and `permissions` (the sorted read permissions the order holds).
`agent.order.renewed` carries `expires_at` and `permissions` as they stand after the renewal.
`agent.order.stopped` carries `reason`, which is `administrator`, and `author`, the email of the
account that kept the order as it stood at the keep or the last renewal. `agent.order.deleted`
carries nothing beside its target.

`agent.order.stopped` has a second form, written when an administrator disables the account that
kept the order: one entry for each order that ends, in the trail of the order's own organization.
Its actor is the `system` actor of that organization, so `actor_id` is null. `reason` is
`account_disabled`, and `author_account_id` takes the place of `author`. In an organization other
than the one the administrator acted in it carries no `ip` and no `user_agent`. Its `request_id`
is the one on the `account.disabled` entry.

`agent.order.paused` (ruled 2026-12-20) is written by the standing orders' worker when it pauses
an order, once, after the pause has committed. Its actor is the `system` actor of the order's
organization, so `actor_id` is null. `target_type` is `agent_order` and `target_id` is the order's
UUID. It carries `reason`, `author_account_id` and `run_id`. `reason` is `no_checked_answer` when
the order's third run in a row ended without a checked answer, and `run_id` is that run's UUID.
Otherwise `reason` is the word the order's run was refused with before it started (`generation`,
`session_ended`, `second_factor_owed`, `inactive`, `membership` or `no_permissions`), and `run_id`
is the UUID that run would have had: it never started, and the container log's `standing order's
run not started` line names the same one. `author_account_id` is the id of the account that kept
the order. An order that is paused already writes none.

None of them carries the question, an answer or a value. A keep, a renewal, a stop or a delete
that is refused writes none, and a stop of an order that is stopped already writes none. Audit events ride
no destination yet, so no sourcetype changes.

### AI settings audit additions for 1.11.0

On `ai.config.saved`, the optional boolean `allow_ask` is present and true when the
administrator approves the HTTPS router for Ask. Omission conveys no router approval.
The built-in Apple Foundation Models connection uses `apple-fm://system` as its
destination in place of an HTTP origin. The audit envelope and sourcetypes stay the same.
