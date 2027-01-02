# Community data sharing

**Status: settled.** This document freezes the parts of data sharing that ship inside
customers' containers — the key scheme, the consent model, the wire contract, and the
share log. Everything cloud-side is deliberately out of scope except where the contract
constrains it: the server can be rebuilt at leisure; a shipped container cannot.

The feature in one paragraph: participating instances contribute pseudonymous application,
OS, and hardware prevalence — keyed by unsalted content hashes, summed per tenant, filed
under a random submission UUID rather than a name — and the patching and vulnerability
feeds are built from that corpus. Pseudonymous is not anonymous: an app name someone can
guess, such as one named after the organization, can be matched back to its key, and the
counts are exact, so the OS rows add up to the fleet's size
([what is shared](#what-is-shared-and-what-never-is)). The setup wizard's checkbox and
Settings → Data Sharing say the same.
Sharing and the feeds are two halves of the same exchange: the daily upload *is* the
feed query, one conversation per tenant per day.

> **v2 status (2026-09-27):** [the contribute-or-pay design](vulnerability-service-v2.md)
> separates consent from update entitlement, retains use of acquired intelligence after
> expiry, pauses automatic reveals and adds explicit application submissions. The paid
> client and the contribution receipts are built and default-off (#622, the two sections
> under Cloud notes), tenant-selected releases are built and default-off (#621), the
> explicit submissions are built behind their own switch, which v2.0.0 ships off (#623,
> #692), and this container answers no reveal request (#624). The coupling and five-submitter
> rationale below describe the v1 contract every shipped client still speaks; v2
> supersedes them where those sections say so. [The contributor transition](#the-contributor-transition-v2)
> says what changes for an instance that shares today, and when.
>
> **Promoted applications (2026-11-15):** an administrator can send chosen titles by name,
> past the paused five-submitter rule, behind the `app_promotion` flag, off by default
> (#793). [Promoted applications](#promoted-applications) is the whole of it.

## Why sharing is coupled to the feeds

If contribution carried no account *and* the feeds were server-gated to contributors, the
server would have to know who contributed — the two properties are mutually exclusive.
We keep contribution free of any account (pseudonymous, not anonymous: see the
[anonymity model](#anonymity-model)) and enforce reciprocity client-side instead: sharing
off means the container stops asking for verdicts. A motivated fork can bypass that; the audience that
would bother overlaps almost entirely with the audience that would contribute anyway,
and the honest framing — the feed is literally derived from the shared corpus — is what
makes a pre-checked default defensible in front of security people.

## The key scheme

Every shared fact is identified by a content hash. The same keys serve three consumers:
the container's local rollup (computed once, stored as a column, reused for upload and
feed join), the cloud's dedup/threshold logic, and the feed lookup. A drifting key is
therefore not a counting bug — it is a **false negative in vulnerability matching**.
The canonicalization below is a frozen contract with test vectors asserted in the
backend test harness; it changes only behind a new version prefix.

### Canonicalization (frozen, v1)

```
key = "v1:" + lowercase_hex(sha256(utf8(domain ⟂ field₁ ⟂ field₂ ⟂ …)))
```

- `⟂` is U+001F (unit separator). It cannot appear in any field; strip it if seen.
- Each field is Unicode-normalized to **NFC**, then stripped of leading/trailing
  whitespace. macOS delivers NFD from some paths and NFC from others; without this
  rule the same app forks into two keys depending on which MDM read it.
- A missing/null field participates as the **empty string**. Null and empty are
  deliberately indistinguishable.
- No case folding. Case is significant in bundle identifiers and names.
- `domain` namespaces the hash so an OS tuple can never collide with an app tuple.

| domain | fields, in order |
| --- | --- |
| `app.title` | app_name, bundle_id |
| `app.full` | app_name, bundle_id, version, short_version |
| `app.bundle` | bundle_id, version |
| `os` | platform, os_version, os_build |
| `hw` | model_identifier, cpu_arch |

The app and hardware domains hash **no platform**, and gain none: the corpus tables are
partitioned by platform, so the platform travels *beside* the key as a snapshot-row field
(see the request body below) rather than inside it. Putting it in the hash would mean a `v2:`
prefix, which invalidates every vector below and every count already summed against them.

`app.title` is the disclosure-control and feed-join key (the app's *identity*);
`app.full` is the prevalence key (the exact tuple). The split exists because
vulnerability rules are ranges while keys are points, and because reveal thresholds
on full tuples would starve on fast-moving versions (a five-customer app with five
versions never crosses any per-tuple threshold). The fourth field is `None` on every
Jamf app today, and not because the string does not exist — Jamf Pro 11.31 reports
`cfBundleShortVersionString` and `cfBundleVersion` beside `version`, and both are content
in the observation digest — but because `app.mdm.jamf.client.normalize_computer` pins
`short_version=None` on every app it builds, and the catalog index hashes that same
`None` on the other side of the join. That pin is what makes the two agree. When a source
is read that genuinely carries both strings, **the prevalence key may take the real short
version** and become the two-string tuple the vector table below already shows: counting
the exact tuple is what `app.full` is for. **The corpus key never moves with it.** Jamf's
patch catalog and the NVD speak only the short version, so the key the vulnerability join
is built on stays `(name, bundleId, shortVersion, None)` — the short version in the
version field, nothing in the fourth — for as long as those are its sources, because a
fourth field on the container's side of that join has nothing to meet on the other. The
pin is internal, never wire, and the test in `backend/tests/test_inventory_snapshot.py`
that asserts it is there to fail the day it moves rather than let the two sides diverge
in silence. [`vulnerabilities.md`](vulnerabilities.md) §4f says the same thing from the
join's side, and names the failure if it is ignored: `unknown_app` for every app on every
device, with nothing to say why.
An app's long version string is kept on its row, with the key formed from both strings, for one local
lookup (`vulnerabilities.md` §4f). Neither is sent.
Ruled 2026-09-16 ([#383](https://github.com/LoonSecIO/LoonInspect/issues/383)).

`app.bundle` is the same build as `app.full` **without its name**, and it exists because
both of the others hash one. An administrator who renames an app — a rebranded Self
Service, a white-labelled Electron build — produces `app.title` and `app.full` values no
other organization can produce, so the [k-rule](#what-is-shared-and-what-never-is) never sees a second
submitter and the software is indistinguishable from one shop's internal tool. Every
rename of one bundle collapses onto one `app.bundle` key, so prevalence measures the
software rather than the popularity of its default name. It is a **prevalence** key only:
it names no application to anyone, it is never the subject of a reveal request, and it
carries no `short_version` — that field is the half of the build that renaming does not
touch, and a rename-proof key that splits on it would be starved the same way `app.full`
is. An app with no bundle identifier has **no** `app.bundle` key: the container emits
nothing rather than hashing an empty field, which would land every nameless app at one
version on a single shared digest and count them as one piece of software.
Added 2026-09-16 ([#245](https://github.com/LoonSecIO/LoonInspect/issues/245)), additively.

MD5 from the prior art is replaced by SHA-256: same role (a stored, derivable surrogate
key — computed once at snapshot build, never per lookup), without shipping MD5 in a
security product's public wire format.

### Test vectors (asserted in both codebases)

| input | key |
| --- | --- |
| `app.title` ("Google Chrome", "com.google.Chrome") | `v1:be346ceb600488c11f502c5b8cccd213941d12e783c798ce9ef901a0b88a0830` |
| `app.full` ("Google Chrome", "com.google.Chrome", "6478.127", "126.0.6478.127") | `v1:7ffc73c1311760fa2de0b52b84865940380264906a8f63d4c5fb2075fbde7378` |
| `app.bundle` ("com.google.Chrome", "6478.127") | `v1:d1cced6faaa7eb9549f07208bbff3c58cb00e3453c395c349b57734d460448f1` |
| `app.full` ("Contoso Deploy", "com.contoso.deploy", "1.4", null) | `v1:333332009338fd345dfdc481009910bc729ef2cf965ad33a90df297e2f4d9592` |
| `app.title` ("Café Tool" — NFC *or* NFD input, "io.example.cafetool") | `v1:1db5e02b18524033fd33aa36d27b3f26e70953a13f57de3cb45729e91e7e36bb` |
| `os` ("macos", "14.6.1", "23G93") | `v1:f74565fbdda8b8036799e1e3a67b22ee909acac8840f2a6ae040b3d5a4e18867` |
| `hw` ("Mac15,7", "arm64") | `v1:efaeacc74866d7664560069b9b8f5b63f3cbd30f2d410cad4358ded71d3a2840` |

## What is shared, and what never is

Snapshots are **aggregated before they leave the box**: distinct tuples with counts,
summed per tenant. Never per-device rows.

Shared, per tenant, daily: the key pairs above with raw install counts; OS and hardware
tuples with counts; the platform each of those rows was counted on; the tenant's random
submission UUID; the container build version; the contract version. The platform is the
one addition that is not a hash — it is a fixed vocabulary word (`macos` today), it says
nothing a fleet is not already telling the collector by the OS keys it sends, and the
corpus cannot be partitioned without it. Counts are raw (not bucketed) because the
cloud's whole job is summation across customers, and buckets don't sum. The cost is that
the tenant's fleet size leaves exactly, not approximately: the OS rows count every device
with a known OS version, so they add up to it. Settings → Data Sharing and the setup
wizard's checkbox say so; it is disclosed there rather than obfuscated.

Shared by name, and only for the titles an administrator promoted: that title's name, bundle
ID and version strings, beside the keys and counts above
([Promoted applications](#promoted-applications), off by default).

Never shared, by construction: device identifiers, serials, hostnames, user names,
file paths (macOS paths embed user names), extension attributes, connection names,
tenant names, e-mail addresses, or anything from the accounts, audit, or credential
tables. The ingest endpoint's side of the bargain: source IPs are not persisted.

**v2 supersedes the reveal policy below:** automatic plaintext reveals are paused
until the policy is validated. Five UUIDs prove neither independent organizations
nor safe disclosure; explicit submissions have their own permission
([v2 design §7](vulnerability-service-v2.md#7-deliberate-submission-and-correction)).
Since #624 this container stores and answers no reveal request, at either tier; what an
older build still answers is in [the contributor transition](#the-contributor-transition-v2).
The following remains the historical protocol description.

**Reveals.** Plaintext (app_name, bundle_id, and that title's version tuples) is sent
only when the server explicitly asks for a specific `app.title` key, only if the
tenant's tier permits it, and the server's published rule is to ask only for titles
seen at **k ≥ 5 independent submission UUIDs** and not on its known-catalog or
exclusion lists. Two structural properties do most of the protective work:

1. *The server cannot ask a question it doesn't already know the answer to.* Computing
   a key requires possessing the plaintext; a targeted request can only name apps that
   are already public knowledge. Genuinely private titles are unaddressable.
2. *The threshold is a structural definition of "not company-specific."* An app present
   at five unrelated organizations is not one org's secret; an internal tool sits at
   count 1 forever and its name never crosses the wire.

Honesty note for the disclosure page: k is a promise, not a proof — clients cannot
verify it. And keys of publicly known apps are dictionary-reversible by anyone, which
is the intended product, not a leak; the protection is specifically for unknown titles.

## Anonymity model

Each **tenant** carries its own random submission UUID, generated when sharing is
enabled, resettable by an admin at any time. Per-tenant (not per-instance) UUIDs mean
the server cannot tell which tenants co-reside on one box — an MSP's customer
relationships never cross the wire. The UUID's only job is dedup: snapshots replace
prior snapshots from the same UUID, and global sums are taken over latest snapshots
only, so a daily feed can never double-count (**replace-then-sum**). The UUID is
pseudonymous, not anonymous — submissions from one tenant are linkable to each other —
and the disclosure page says exactly that.

## Consent

For v2, this enum governs **uploads only**, not intelligence access. The receives
column below describes the existing implementation. See
[v2 state and ownership](vulnerability-service-v2.md#3-ownership-and-state). The
*answers reveals* column is the v1 meaning: since #624 no tier answers one, and `reveal`
stays the consent the operator recorded, reported as `tier`, uploading what `keys` uploads.

Three tiers, one enum, tenant-scoped in the schema from day one (V0's single
operational tenant renders it as one switch):

| tier | uploads | answers reveals | receives verdicts/feeds |
| --- | --- | --- | --- |
| `off` *(an install nobody has answered for)* | — | — | — |
| `keys` | keys + counts | never | yes — the [vulnerability corpus](#the-corpus-channel) link, and `verdicts` when they exist |
| `reveal` *(the wizard's pre-checked answer)* | keys + counts | common titles only, per the k-rule | the same |

The "receives" column stopped being a promise on 2026-09-10: the response now carries a
`corpus` pointer at the Jamf-derived vulnerability library, which the container downloads
and joins locally ([`vulnerabilities.md`](vulnerabilities.md), and the section below).
`verdicts` — the per-key community half — stays reserved and unparsed; the two are
**separate channels** on one exchange, and adding the second is additive to the first.

- **An install that was never asked does not share.** Consent is a row somebody's
  answer wrote, not the absence of one: the stored default is `off`, and the tier only
  becomes `reveal` because a wizard submission said so. This is the rule the two
  bullets below are consequences of, and it is deliberately stated first — the earlier
  arrangement inverted it, defaulting an unwritten row to `reveal`, which made the
  wizard bullet's promise false on every non-interactive install.
- **First-run wizard**: the choice is presented pre-checked at `reveal` during setup,
  and submitting the form records the answer either way — the checked box is written
  down, not inferred. Every operator who goes through the wizard affirmatively sees it
  before the first byte leaves; nobody discovers it in a traffic capture. This moment
  does not repeat per customer, which is why the feature ships in V0 at all.
- **Non-interactive bootstrap** (`INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD`, the
  path a pod, a script, or an MSP's fortieth container takes) skips the wizard
  entirely, so nobody is asked and nothing is shared. Sharing starts only when an
  administrator turns it on under Settings → Data Sharing. The startup log says so on
  that path, because an operator who never saw the wizard should not have to read this
  document to find out which way the switch is set.
- **Settings → Data Sharing**: the tier control, the disclosure content (this
  document's "what is shared" section, rendered), last-exchange status with the failed
  row's reason, the submission UUID with a reset button, and a **"Show exactly what
  would be sent now"** button that renders the literal next payload from live data. That
  button is the trust feature; everything else is furniture around it. Beside it,
  **Send now** runs the exchange immediately and shows the row it wrote in the preview's
  place ([below](#send-now)).
- **`COMMUNITY_SHARING=false`** (env) hard-disables regardless of UI state, for fleet
  and air-gapped deployments; the UI shows the override as the reason, names the file
  it lives in, and writes one `skipped_env` row to the share log per day so the page
  can say the override is biting. An administrator can still record a tier while it is
  set — the choice takes effect once the override is removed — and a role without
  `SYSTEM_WRITE` is told why the controls are read-only rather than shown them greyed
  out with no explanation (INSPECT-0302).
- Tier changes are audit-logged. An operator exclude list (glob on bundle_id, e.g.
  `com.acme.*`) filters matching apps out of **both** paths — the snapshot's hashed
  tuples and the reveal path's plaintext names — belt and suspenders ahead of the
  server's own rules. Both, deliberately: until INSPECT-0174 the filter covered only
  snapshots, so an excluded app still had its name revealed once the server asked
  about the title. Anything added here that sends app data must apply `_excluded`.
- **The box says what it matches and what the fleet has** (#483). Under the textarea,
  `GET /api/system/data-sharing/exclusion-candidates` reports, for every pattern typed or
  proposed, how many apps on how many Macs it removes — counted with that same `_excluded`,
  at the grain the exchange drops at, so the page and the wire cannot disagree. An *app*
  there is a title, and one bundle ID under two display names is two of them, because
  `key_title` hashes the name. It also names any bundle ID the pattern would match but for
  case, because `fnmatch` is case-sensitive here and `com.acme.*` quietly misses
  `com.Acme.Deploy`. Beside it, the titles no public source on this container knows (no
  Jamf Patch title matches any of their builds, and the loaded epoch names none of them),
  grouped by reverse-DNS prefix with device counts, and a `com.acme.*` proposed where
  several of them share a prefix no known title uses. No model is involved and nothing
  leaves the box: unknown is a shortlist, never a claim that a title is the organization's,
  since Jamf's ~1,550 titles leave most of any long tail unmatched. Accepting a proposal is
  the audited `PUT` a typed glob takes, and the audit record cannot tell the two apart.

### AI inference (INSPECT-0112)

The same settings row carries a second, independent consent: `ai_inference`
(default **off**), governing whether any byte may leave the pod for AI inference.
It is deliberately not a fourth tier — the tiers describe the community exchange —
and deliberately not a feature flag: the `ai_features` flag turns the AI feature
area on, the consent decides whether anything may leave. Both default off; the gate
every AI feature must call, and the standing doctrine (no model-sourced numbers,
fleet-identifying payloads BYO-key or on-device only, no silent egress), live in
`backend/app/core/ai.py`.

## Promoted applications

Added 2026-11-15 ([#793](https://github.com/LoonSecIO/LoonInspect/issues/793)), additively, behind the `app_promotion` flag (Settings › Feature
Flags, off by default; [the register](feature-flags.md)).

The reveal rule was how the service learned what an application *is*: its name and bundle
ID, once five submission UUIDs had reported the title. That rule is paused, and early in a
corpus's life most titles would not reach five in any case, so the publisher holds hashes it
cannot name for exactly the long-tail software an early contributor runs. A promotion is the
operator's own way past the rule, for the applications they choose and no others.

- **An administrator's act, per title.** `SYSTEM_WRITE`, on Settings → Data Sharing, audited
  as `sharing.promotion.added` and `sharing.promotion.removed` with the title named. Only a
  title this organization has installed, with a bundle identifier, can be promoted. The name
  and bundle ID that leave are read from inventory by the title's key, never taken from the
  request, so nobody can have a string of their own sent under the organization's submission.
  At most 200 titles per organization.
- **What leaves.** While the flag is on and the tier is `keys` or `reveal`, each exchange
  carries a `promotions` array: for each promoted title its `app.title` key, `app_name` and
  `bundle_id`, and its versions, each with the `app.full` key and the install count the
  snapshot already states for it, the version string, and the platform. No device, user or
  path, and no count the snapshot did not already carry. The plain text is the addition.
- **Standing, not one-time.** The stored row is the choice. The versions are read at each
  exchange, so a promoted title's row follows the fleet. Withdrawing the promotion stops the
  name leaving at the next exchange; what the service already received is the service's.
- **Not the reveal protocol resumed.** Nothing here answers a server's request, `reveals`
  stays `[]`, and no tier changes its meaning: `keys` still answers no reveal. A promotion
  works at `keys` because it is the operator's decision about one title, which a tier never
  was.
- **The exclude list wins.** A title whose bundle ID matches an exclusion cannot be promoted,
  and one excluded later is held back, with the pattern named on the page.
- **Off is unchanged.** With the flag off, nothing promoted, or every promoted title held
  back, the request has no `promotions` key and is byte for byte the body a build without the
  area sends. Turning the flag off stops the names at the next exchange and keeps the
  choices, and a promotion can still be withdrawn while it is off.
- **A `413` sheds them first.** The names are given up in the step that gives up reveals, the
  snapshot is never shrunk, and the share-log row says `promotionsShed`
  ([the exchange](#the-exchange-outbound-contract-v1), [the share log](#the-share-log)).
- **The preview and the share log show them**, because the preview is the exchange's own
  builder and the log keeps the body that builder made.

What the service does with a promotion is not this container's to promise. LoonSec's
collector stores the whole request with the snapshot and ignores fields it does not know, so
a promoted definition arrives today. Validating the field, and the pick-up by the
publisher's identification and CVE workflows, are the service's and the publisher's work
([#793](https://github.com/LoonSecIO/LoonInspect/issues/793), "Upstream"). A promotion earns nothing by itself: the title is assessed here when a
published release covers it ([`vulnerabilities.md`](vulnerabilities.md)). When a promoted
title is not leaving, [`troubleshooting.md`](troubleshooting.md) §26 is the step-through.

## The exchange (outbound contract, v1)

One scheduled conversation per tenant per day, plus any an administrator sends with
[Send now](#send-now). The upload is simultaneously the feed query; the
response carries whatever the server currently implements — a V0 collector answering
with empty arrays is a valid peer, and the container treats absent capabilities as
"nothing today," never as an error.

```
POST {SHARING_ENDPOINT}                      default https://api.next.loonsec.io/v1/exchange
Content-Type: application/json
User-Agent: LoonSecIO/<build-version> exchange
```

`SHARING_ENDPOINT` is the whole address, path included: the container posts to it exactly
as set and appends nothing, so a value that stops at the host posts to that host's root,
not to a collector. The default is the production collector. The shipped
`docker-compose.yml` passes it from `.env` (#707); a hosted pod sets it through
its `SharingEndpoint` template parameter, which accepts only
`https://<host>/v1/exchange`. Every share-log row records the address the run used, and a
failed exchange's reason names its host ([`troubleshooting.md`](troubleshooting.md) §5,
step 6).

The product token is `LoonSecIO`, not `LoonInspect`: every outbound call this
container makes — the exchange, Jamf, the patch catalogue, and the update check only when
`UPDATE_CHECK_URL` points it at a GitHub-shaped base — is
built by `app.core.user_agent.build_user_agent` from one setting
(`user_agent_product_name`), and the trailing word is the per-caller comment. A
server matching on the token should match that one, and treat the comment as the
thing that distinguishes an exchange from an update check. The exception is the update check's
default, the one that asks LoonSec's update service: its `User-Agent` is always the literal
`LoonSecIO/<release> update-check`, the release and never the build stamp, and `LoonSecIO`
whatever that setting says (#819).

```jsonc
// request
{
  "contract": "v1",
  "submission": "3f8a…-uuid",            // tenant-scoped, resettable
  "tier": "keys" | "reveal",
  "build": "2026.08.20+d4488cd",         // container build (public builds; coarse)
  "snapshot": {                           // full replacement, idempotent
    // "bundle" is the rename-proof key; ABSENT, never null, when the row has none
    "apps":     [ { "title": "v1:…", "full": "v1:…", "bundle": "v1:…", "count": 412, "platform": "macos" }, … ],
    "os":       [ { "key": "v1:…", "count": 380, "platform": "macos" }, … ],
    "hardware": [ { "key": "v1:…", "count": 380, "platform": "macos" }, … ]
  },
  "reveals": [                            // [] always since #624 (reveals paused); an older
    {                                     //   build at "reveal" answers a PRIOR response's requests
      "title": "v1:…",
      "app_name": "Some Common Tool",
      "bundle_id": "com.vendor.tool",
      "versions": [ { "version": "88", "short_version": "2.4.1", "count": 31 }, … ]
    }
  ],
  "promotions": [                         // ONLY while the app_promotion flag is on and a
    {                                     //   promoted title is being sent (#793); absent
      "title": "v1:…",                    //   otherwise, never [] or null
      "app_name": "Some Long-Tail Tool",
      "bundle_id": "com.vendor.tool",     // each version repeats a snapshot row's full key,
      "versions": [ { "full": "v1:…", "version": "2.4.1", "short_version": null, "count": 31, "platform": "macos" }, … ]
    }
  ],
  "participation_receipt": true           // ONLY with the v2 receipt preview on (#622);
}                                         //   absent otherwise, never false
```

```jsonc
// response — every field optional; container no-ops on anything absent or unknown
{
  "contract": "v1",
  "reveal_requests": [ "v1:…", … ],       // title keys; logged, never answered since #624
  "corpus": {                              // the vulnerability library: where it is,
    "signature": "6054bbb4…",              //   and whether it moved (sha256 of the
    "asof": "2026-09-10T20:00:00Z",        //   epoch's manifest — EQUALITY only)
    "url": "https://…/epoch-0001.tar.gz?…" // a signed link; never stored, never logged
  },
  "verdicts": [ … ],                       // post-V0; schema settles with the feed work
  "revoke": false,                         // true = server-side kill switch: stop
                                           //   sharing until an admin re-consents
  "participation": { "receipt": "loon_rcpt_…", "accepted_at": "…", "updates_until": "…" }
}                                          // only when asked (#622); stored encrypted,
                                           //   never logged — see Contribution receipts
```

### The corpus channel

Added 2026-09-10 ([#248](https://github.com/LoonSecIO/LoonInspect/issues/248)), additively:
a server that omits `corpus` is a valid peer and a container that does not understand it
ignores it, which is the same clause every other field of this response lives under.

- **The signature decides, and equality is its only operation.** The container stores the
  signature of the epoch it holds and downloads nothing while the two match — one exchange
  a day costs one string comparison on an unchanged corpus. It is never ordered and never
  compared for distance: a rollback moves the published epoch *backwards* and must still
  be imported.
- **The link is a capability.** It is fetched over the exchange's own transport, and it is
  never written to the share log, never stored in a column, and never logged — only its
  origin reaches a log line. The URL is refused outright unless it is `https` and names a
  host this container is willing to dial (`app.core.egress`, the same loopback and
  link-local rules a destination URL lives under). Its name is resolved before every hop,
  redirects included, and refused if it leads to one of those addresses.
- **Verified whole, or refused whole.** The bundle's manifest must be the one the
  signature names; every object must match its digest, its byte count and its row count;
  every row must be one the wire model would accept. A refusal imports nothing, leaves the
  previous epoch answering, and says so in a line an operator can read
  ([`troubleshooting.md`](troubleshooting.md) §5).
- **The join follows the import.** A new epoch is followed, in the same exchange and
  before it returns, by the re-judge of every organization on the box (#554): a stored
  answer keeps the stamp of the epoch that judged it and is never served under a newer
  epoch's date, so without this pass every page read *not yet judged* until the hourly
  refresh. It runs one statement per organization, logs one line per organization, and
  never fails the exchange — a failure is a logged sentence and the hourly refresh is the
  backstop ([`vulnerabilities.md`](vulnerabilities.md) §4f).
- **Nothing about a fleet leaves in this half.** The corpus is published complete and the
  join is local, so no app, hash, or count is sent in order to receive it — the request
  body above is the whole of what goes up, unchanged.
- **What it earns, it earns per tenant.** The imported epoch is a global artifact on this
  container, and the consent that pays for it is a per-tenant row, so the answer is gated
  per tenant too: a tenant whose tier is `off` reads `assessment: off` for every app even
  where the container holds an epoch, and the rows stay for the tenants entitled to them
  (ruled 2026-09-11, [`vulnerabilities.md`](vulnerabilities.md) §8). A revoke — the
  server's kill switch — stops both halves in one act: it writes the tier `off`, imports
  nothing that day, and stops that tenant being answered from the epoch it already had.

**The patch-policy document rides the same response** (#614, consent-gated as ruled R21 on
2026-11-24). Beside `corpus`, the response may carry `patch_policy`, a map from the algorithm
that reads the document to a link of the corpus's shape, all three keys or none. This build reads
`patch_walk/2`, the walk of the eight stops whose labels are the days waited and of the built-in
policy definitions beside them (#954), each held to a published check of its own; publication
starts there, and `patch_walk/1` is never published (ruled 2026-11-27):

```jsonc
"patch_policy": { "patch_walk/2": { "signature": "<doc_id>", "asof": "2026-11-23T20:00:00Z", "url": "https://…",
                                    "built_at": "2026-11-24T07:12:03Z" } }
```

`built_at` is additive and optional: when LoonSec's publisher last finished a build, which it
rewrites nightly whether or not the document changed. The copy reads *stale* once its own `as_of`
is more than three days old, whatever `built_at` says: a publisher that keeps running over NVD
data that has not advanced makes no new document, so a fresh `built_at` can sit over old data.
The container keeps `built_at` with the attempt that found the copy and uses it only to say why
a stale copy is old: the publisher running over NVD data that has not advanced, or the publisher
stopped. Without it (an older LoonSec, or the file below) the sentence names only the copy's
date ([`troubleshooting.md`](troubleshooting.md) §32 step 7).

The document is LoonSec's patch-policy reference: one object for every app LoonSec
references, built from NVD records, LoonSec's record of NVD changes, and public release records
(vendors' own feeds, and Homebrew's cask history where no vendor feed is read; the document names
each). It is sent to exactly the tiers that receive the corpus, and the container treats it
the way it treats the corpus: it follows only the entry for the algorithm this build reads,
downloads only when `signature` (the document's own `doc_id`) differs from the copy it holds,
checks it whole (the `doc_id` recomputed from the body, its kind, schema and algorithm, and
every count it states), keeps the last two copies, and answers only tenants whose tier is not
`off`. A refusal keeps the held copy answering and is one state an operator can read on
Settings › Support ([`troubleshooting.md`](troubleshooting.md) §32). An absent `patch_policy`
is a valid answer, recorded as *not published*. An instance with no network reads the same
document from `PATCH_POLICY_FEED_FILE` instead, and then follows no link at all. Receiving it
adds nothing to what the exchange sends: the request body is unchanged.

Semantics the server may rely on:

- **Every snapshot row names its platform.** `platform` is present on every `apps`, `os` and
  `hardware` row, and it is the routing token: the cloud corpus tables are partitioned by
  platform (Kyle, R4), and a content key cannot route a row to a table — not even the `os`
  key, which hashes the platform but is not reversible into a partition name. The vocabulary
  is one value per Apple OS — `macos`, `ios`, `ipados`, `tvos`, `visionos` — and it is the
  **content-key** spelling, not the Splunk sourcetype's `mac`; the two are different frozen
  namespaces (`docs/mobile-devices.md` §2). A value is never reused for a different
  population, and there is deliberately no submission-level platform: one container reads
  more than one platform from a single connection, so a per-submission field would have had
  to be deprecated rather than extended.
  Added in the container release that closed [#231](https://github.com/LoonSecIO/LoonInspect/issues/231),
  additively — a server reading a `v1` submission from an older container sees rows without
  the key and must treat those as **unknown platform**, never as `macos` by default. Rows
  already summed cloud-side cannot be given a platform after the fact, which is the entire
  reason the key ships before the first exchange rather than after.
- **The `os` and `hw` keys carry real fields, and did not always.** The shapes above have
  not moved — `os` has always been (platform, os_version, os_build) and `hw` has always been
  (model_identifier, cpu_arch) — but until the container release that closed
  [#481](https://github.com/LoonSecIO/LoonInspect/issues/481) the `devices` table held none
  of the three, so every `os` key hashed the build as the empty string and `hardware` was
  `[]` from every container shipped. Two consequences the server has to hold:
  an `os` key for the same Mac **changes** across that boundary, once, because a missing
  field and a real one are different hashes by the canonicalization rule above — the same
  argument `platform` shipped before the first exchange for, which is why this one ships
  before the corpus cutover rather than after; and a container that has upgraded but not
  yet re-read a device still sends that device's old build-less key, because the columns
  are populated from inventory reads and nothing is backfilled. A fleet mid-restamp
  therefore submits some `os` rows keyed on a build and some not, and a `hardware` list
  shorter than its device count. Both are the shape an older container produces by having
  no columns at all, which is the point: one case for the server, not two.
- **A `hardware` row is absent, never a key over nothing.** A device with no model
  identifier produces no row — `hw` identifies a machine by its model alone, so hashing the
  empty string would collapse every unidentified Mac onto one digest and count them as one
  machine (the same rule `app.bundle` states above). A null `cpu_arch` beside a real model
  is different: it participates as the empty string like any other missing field, because
  it narrows a model rather than identifying one.
- **An `apps` row's `bundle` is absent, never null.** `bundle` is the `app.bundle` key
  (above) and it is omitted from the row whenever there is not one: an app with no bundle
  identifier has no such identity, and a row written before the container grew the column
  carries none until the first inventory read that covers applications restamps it — the
  container backfills nothing on upgrade, and stamps the rows instead as it re-reads each
  device, so one full sweep does the whole fleet and a fleet mid-restamp submits some rows
  with the key and some without. The same app's counts must not be split between the two,
  which is why the container aggregates the key rather than grouping on it. This is the shape
  an older container already produces by not having the key at all, which is the point:
  one case for the server to handle, not two. `title`, `full`, `count` and `platform` stay
  required.
  Added in the container release that closed [#245](https://github.com/LoonSecIO/LoonInspect/issues/245).
- **Idempotent replacement.** A request fully supersedes the previous snapshot for its
  `submission`. Aggregation is sum-over-latest; UUIDs unseen for N days age out (the
  ingest store's TTL is the natural mechanism).
- **Reveals are paused; an older build answers one an exchange late.** Since #624 a container
  stores no request and answers none: every body carries `"reveals": []`, and a request an
  older build queued is dropped at the next exchange. An older build at `reveal` answers
  in the exchange after the request — ordinarily tomorrow's, sooner if an administrator
  sends one in between. No extra round trip, no server-side session state.
- **Scheduling is jittered.** Each container derives a stable minute-of-day offset from
  its submission UUID; operators choose coarse windows only. Peak converges to average
  by construction. A Send now is the one unjittered request, and it is a person's click,
  not a fleet's schedule.
- **Failure is silent and logged locally.** Timeout/5xx → exponential backoff within
  the run (3 attempts), then wait for tomorrow. No user-visible error, no repeating log
  noise — an air-gapped instance with sharing left on is a supported configuration.
- **An answer is read up to 8 MiB, as sent.** The container asks for an uncompressed one
  (`Accept-Encoding: identity`) and never unpacks another. A longer answer, a compressed one
  or one that is not JSON is a failed attempt like any other; the body of a refusal is not
  read at all.
- `413` → the container **sheds the reveals** and retries; the snapshot itself is never
  shrunk. The retry is the next attempt in the same backoff schedule, not an extra one,
  and it carries `"reveals": []` with the snapshot byte-for-byte unchanged. Reveals are
  shed at most once per run: a `413` against a reveal-less body is an ordinary failure
  from there on, retried until the delays are exhausted and then logged as failed. The
  load-bearing consequence for the server: **it must never `413` a reveal-less
  snapshot** — the container has nothing further to give up, so that is a day lost, not
  a day degraded. Since #624 every body is reveal-less, so every `413` is that lost day,
  with one exception: a body carrying `promotions` (#793) sheds them in the same step. The
  retry drops the `promotions` key and nothing else, at most once per run, and the rule
  above then reads: the server must never `413` a body with neither reveals nor promotions.
- **A `promotions` key is absent, never empty.** It is present only while the
  `app_promotion` flag is on and at least one promoted title is being sent, and a server must
  treat its absence as "nothing promoted", which is what every older container says by not
  having the key. Rows are ordered by title key and versions by platform and `full` key, so
  one day's body is the same bytes however often it is built. `short_version` is null on
  every Jamf app, for the reason [the key scheme](#the-key-scheme) gives.
- Unknown request fields must be ignored by the server; unknown response fields are
  ignored by the container. Contract changes bump the version string.

### Send now

Added 2026-09-12 ([#408](https://github.com/LoonSecIO/LoonInspect/issues/408)) for the
operator who needs to know *now* whether an exchange works — a new pod, a changed
endpoint, a corpus that should have arrived — rather than at the tenant's slot, which can
be a day away. The collector receives the same exchange format for scheduled and manual sends.

- **The same code path.** Send now runs the exchange the scheduler runs: the same
  builder, the same 413 handling, the same share-log row, and the corpus import after it.
  A second builder would break the preview's promise that it cannot drift from the wire.
- **An administrator's act.** `SYSTEM_WRITE`, like the tier and the UUID reset, and
  audit-logged as `sharing.exchange.sent`; seeing what would be sent stays `SYSTEM_READ`.
- **It refuses in words and writes nothing** when nothing can be attempted:
  `COMMUNITY_SHARING=false` (the day's `skipped_env` row stays the only record of the
  override), an `off` tier, or an exchange already running for the tenant.
- **A withdrawal that still waits is not a refusal.** It is tried first. Where the service does
  not acknowledge it, the attempt ends there: it writes a failed row with no payload, no upload
  is tried, and the page says *Not uploaded* with the reason.
- **It waits for the exclusions.** The exchange is built from the stored list, never from
  what the page shows, so the button is off while a change of tier, exclusions or submission
  UUID is still being saved, while the box holds a list that is not stored, and while the
  page could not confirm what is stored. It is off as well after a save of the tier or the
  exclusions that got no answer, where carrying that save out late would change what the page
  has read since: until the two agree, or the page is reloaded. The scheduled exchange does
  not wait for a person: at its slot it uses the list that is stored then.
- **The page confirms its choice.** The local Send now request includes the displayed
  tier and exclusions. The server compares both with the saved settings used to build
  the exchange. A mismatch returns HTTP 409 before any inventory upload. The page
  reads the current settings again. Older clients can still omit the request body.
- **One at a time.** The scheduler and the button share a lock per tenant and neither
  waits on it: the scheduler skips a tenant whose send is in flight, and the button
  answers busy. Both would otherwise post, and both could reach the corpus import, which
  replaces the library wholesale.
- **The schedule does not move.** A sent row counts as an attempt like any other, so one
  sent after the tenant's slot is that day's exchange and one sent before it leaves the
  slot owed. For the server, a second exchange in a day is the idempotent replacement
  above: the same submission overwritten, nothing double-counted.
- **The box shows the past.** After a send, the preview gives way to the row the send
  wrote — outcome, the failed row's reason, `revealsShed`, and the payload that left —
  never the corpus link, which is a capability and is shown nowhere.

## The share log

Every attempt at an exchange writes one tenant-scoped row recording **exactly what left the box**:
timestamp, tier, what started it (`scheduled`, or `manual` for a [Send now](#send-now)),
endpoint, outcome (sent / failed / skipped-by-env), the request payload
the run assembled (verbatim JSON — this is the point; reveals especially), the
`revealsShed` and `promotionsShed` markers below, the response's request list, and on a failure the reason,
as a sentence naming the host and what it answered. Rows older than 90 days are
pruned on write.

A row with no payload is an attempt that stopped before an upload was tried. A failed one is
an upload held back until a receipt withdrawal is acknowledged; a skipped-by-env one is the
override at work. Neither is evidence that inventory was sent, or that anyone tried to.

- Read + download: `AUDIT_READ` (the auditor role exists precisely for "prove to me
  what this thing does").
- Download: NDJSON of the selected range from Settings → Data Sharing.
- **`revealsShed`.** True when the `413` path above ran and the submission the server
  accepted was the reveal-less retry — so the row's `payload` is a *superset* of what
  earned the `200`: everything in it left the box except the `reveals` array, which did
  not. False on every ordinary day, which is what makes a `413` day legible after the
  fact instead of looking like a normal reveal day. The payload is deliberately still
  the assembled body rather than the shed one: an auditor asking "what did this instance
  offer, and what did it actually send?" needs both halves, and one boolean beside the
  full payload carries them where a rewritten payload would silently lose the first.
  A container since #624 sends no reveals, so every row it writes reads false.
- **`promotionsShed`** (#793). The same marker for promoted applications: true when the
  `413` path ran and the accepted submission was the retry without the `promotions` array,
  so the names in the row's `payload` did not leave that day. False on every other row,
  including every row written before the column existed.
- **The response's request list** (`revealRequests` in the download) is what the service
  asked for, recorded whether or not it was answered. Since #624 none is: a list there
  beside a payload whose `reveals` is `[]` is an ask this instance declined.
- The payload column is plain JSONB, not `EncryptedString` — the data has already left;
  the log's value is that it is inspectable, and pretending it is secret would be
  theater.

Permitted off-pod AI inference calls write to the **same log** (one log is the
point): tier `ai`, the destination as the endpoint, and a payload naming the feature,
the model asked for and the field-level disclosure of what left — field names only,
never contents: `{"feature", "fields", "model"}`. The endpoint is an origin, and one
origin can stand for two places: Apple's `fm serve` answers `system` on the Mac and
`pcc` on Private Cloud Compute, Apple's servers, so `model` is what tells the two apart
(#739). It is the model LoonInspect put in the request, never the name a reply gives
back, cut at 200 characters; it makes such a call visible afterwards and does not stop
one. A model listing asks no model and sends nothing of the fleet, so its row reads
`fields: []` with no `model`. A row naming fields with no `model` key was written before
the model was recorded: the model is *not recorded*, which is not an empty one.
These rows are not exchange attempts; the exchange's scheduling and the
"last exchange" status ignore them, and their `trigger` is empty.

The share log and the "show what would be sent" button are the same honesty told two
ways: the button shows the future, the log proves the past.

## V0 / post-V0

**V0 (container):** canonicalization module + key columns + vectors · consent surfaces
(wizard, Settings page, env override, README disclosure row) · the exchange job with
the full v1 parser (verdict/reveal handling shipped but dormant) · share log + download.
**V0 (cloud):** a dumb collector — receive, validate, store snapshots. Nothing else.

**Post-V0, with triggers:** reveal activation (trigger: enough UUIDs that k ≥ 5 has
teeth; plant canary titles *before* this, not before launch) · verdict/feed responses
and the hot-partition file (trigger: first CVE/patch rules keyed to the corpus — the
**corpus channel** above landed ahead of them, 2026-09-10, because a complete published
epoch needs no per-key protocol at all) ·
rate budgets and mirror detection (trigger: feeds carrying licensed value) · the
api.loonsec.io consolidation of the update check (#43's seam; since #819 the check asks
LoonSec's update service, on its interim name `api.next.loonsec.io`) · EU-region ingest
(trigger: a customer asks; per-tenant UUIDs make it clean).

Priority note: this ships in V0 **only alongside** the cross-tenant sweep (#37) — a
security product must not launch default-on telemetry and an IDOR hole in the same
release. Written when an unasked install defaulted to `reveal`; since #201 an install nobody
answered for is `off`, the consent rule above.

## Cloud notes (informative, fluid)

Nothing here binds the container. Current shape: DynamoDB keyed by the hashes
(PK `app.title` key, SK for rules / full-tuple verdicts / `PREV#<uuid>` snapshots with
TTL), Streams → Lambda for the ~50 fast-moving titles' hot file, nightly scan → static
versioned feed artifacts, no managed export, single region, CloudFront in front.
Exact-key lookups mean the corpus is unenumerable (2²⁵⁶ address space) and a scraped
row set is nameless for the long tail; the durable moats are freshness, canaries, and
license terms, not request throttling.

### Paid intelligence preview (v2, #622)

The default-off paid client has its own section, Settings › Data Sharing › Intelligence Access, the last
on this page (#1396). The page draws it, and points down at it from the top, where the preview or
contribution receipts (below) are enabled ([the whole rule](troubleshooting.md#paid-intelligence-preview-622)).
Payment never enables consent. With tenant selection enabled, expiry and
withdrawal of upload consent preserve acquired intelligence and assessment evidence.
The paid wire sends only an activation secret or bearer, protocol/client version
and stable channel. Existing per-MDM license values are never transmitted. See
[troubleshooting](troubleshooting.md#paid-intelligence-preview-622) for the explicit
pilot flags, credential recovery and status meanings.

### Contribution receipts (v2, #622)

A consenting exchange can earn a receipt from Support's participation contract. The
receipt is proof of an accepted contribution that the service can honour for 30 days
without another upload. The preview is default-off. It needs `CONTRIBUTION_RECEIPTS=true`
plus the two v2 corpus flags, an HTTPS `SHARING_ENDPOINT`, and receipts enabled on the
service. With it on:

- The request gains the literal `"participation_receipt": true`, and the share log shows
  it.
- The returned receipt is stored encrypted on the consent row. It never goes into the
  share log, a log line or the browser. The Data sharing status reports only its
  presence and dates, under `participation`.
- Turning sharing off, or resetting the submission UUID, stops uploads immediately and
  withdraws the receipt at the service within a scheduler tick.
- Re-consent waits for that withdrawal to be acknowledged: the next upload is held (a
  failed share-log row with no payload) until it is. A late withdrawal therefore cannot
  cancel the receipt a new contribution earns.

The receipt links to this instance's submission UUID, never to a paid account. It is
not anonymity. Withdrawal ends receipt eligibility; it does not erase snapshots the
service already holds.

The receipt also fetches the corpus when a day's exchange did not bring it: the upload
failed, the answer named no corpus, or the corpus named was not acquired. The scheduler
then redeems it at `/v2/contribution/intelligence`. That request carries the receipt
and `{"contract": "v2", "client_version": …}` and nothing else. It is retried hourly,
never after the receipt's fixed deadline, and never while sharing is off or a
withdrawal waits. The step-through is
[troubleshooting](troubleshooting.md#contribution-receipts-622).

### The contributor transition (v2)

What changes for an instance that shares today, and when. Written for the operator who
reads only this page.

- **Reveals stop with this build.** A container since #624 stores no reveal request and
  answers none, at either tier: every exchange sends `"reveals": []`, and a request an
  older build queued is dropped at the next exchange, whatever its outcome. The `reveal`
  tier stays as you set it, shown under Settings → Data Sharing and reported as `tier`, and
  uploads what `keys` uploads. **The limit, until you upgrade:** an older build (v1.0.0
  included) at `reveal` still answers a reveal request a service sends, in its next
  exchange, with the plaintext app name and bundle ID of each title asked about and its
  versions with install counts, excluded bundle IDs left out. LoonSec's service sends no
  reveal requests, so an older build exchanging with it has none to answer, and each
  share-log row's payload shows `reveals` staying `[]`. To stop it without upgrading, choose
  **Share keys only**: at `keys` an older build answers nothing and drops what it queued.
  Turning sharing off stops it too.
- **Nothing else changes until you turn receipts on.** A consenting instance without
  `CONTRIBUTION_RECEIPTS=true` keeps making the daily exchange it makes today and gets the
  same reply, corpus link included. The service's receipt routes answer only a client that
  asks for a receipt; a legacy exchange is never told about them.
- **The legacy exchange has no retirement date, and no transition window is counting.** The
  30-day transition the design record promises existing contributors
  ([§8](vulnerability-service-v2.md#8-migration-and-release-boundary)) is a notice, not a
  clock (decided 2026-09-27, #624). Until a date is published, an existing contributor
  keeps everything it has: its tier, exclusions and submission UUID, the intelligence and
  evidence it holds, and the daily exchange with its corpus link, receipts or not. When
  LoonSec sets a date, this section names it first, at least 30 days before it takes
  effect. Nothing counts on the instance, so a restart, reinstall or restore has no window
  to renew or lose.
- **When you turn receipts on**, the next consenting exchange asks for a receipt (the
  literal `"participation_receipt": true` in the request, visible in the share log), and an
  accepted upload earns one. A receipt is good for exactly 30 days from that upload's
  acceptance; each later accepted upload earns a fresh one and the instance keeps the
  newest, so a daily exchanger always holds about 30 days. Those 30 days are the
  temporary-failure grace of the design record §5: a week of failed uploads costs nothing.
- **When a day's corpus does not arrive** (the upload failed, the reply named no corpus, or
  the corpus named was not acquired), the scheduler redeems the receipt at
  `/v2/contribution/intelligence` and fetches the corpus without uploading again, hourly,
  never after the receipt's deadline.
- **When you turn sharing off**, uploads stop at once and the receipt is withdrawn at the
  service within a scheduler tick; withdrawal invalidates every receipt this instance earned.
  Held intelligence, assessments and evidence stay usable (tenant selection, #621). Turning
  sharing back on is a new consent: the next accepted upload earns a new receipt, after the
  withdrawal has been acknowledged.
- **What a receipt is not.** Not a paid credential, and never linked to one: the paid route
  (Settings › Data Sharing › Intelligence Access) is separate and needs no sharing, and either route keeps
  update eligibility on its own (`backend/tests/test_v2_release_gate_db.py`). Not anonymity:
  the receipt is linkable to this instance's submission UUID.

## Sensitive fleet text

Fleet text that holds secrets, an extension attribute's script first, has a dedicated,
tenant-isolated store. Bodies are encrypted with the instance key and take part in its
ordinary rotation. The store holds one current body for each owner: a kind of object and
its id on one connection. Deleting the connection clears its bodies, and no observation
holds a script body. An EA-enabled sweep replaces the encrypted current body on a successful read. A type
change or confirmed departure clears it in the same transaction. The Definition panel
requires connection editing permission to reveal the current script.

A script edit is recorded as "script changed" with empty old and new values, so the change
lists, reports, exports and outbound events that read that record receive neither the
script nor its digest. The same restriction applies to sharing and MCP.

Sensitive text inference requires trusted runtime evidence that this request executes
on the device. The current adapters supply no such evidence, so every configured
destination is refused, including Apple Foundation Models and loopback services.
