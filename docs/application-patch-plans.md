# Installed application patch plans

**Patch Plans** is a top-level navigation entry at `/patch-plans`. Open a saved report
directly, or start in Devices > Applications > Installed Apps: select up to 50 applications
and choose **Plan for selected apps**, or **Plan application** on one row. The device
scope and application search, severity bands and KEV filter travel with that selection.
Catalog also offers a contextual planning action; neither inventory page loads the full
planning workspace. Installed Fleet catalog titles link to Installed Apps for planning.

Saved plans use `/patch-plans?plan=<id>`. Existing `?plan=` links from Installed Apps
and Catalog redirect to the same report. Refresh and Back/Forward preserve the selected
plan. **View current installed apps in this scope** returns to live inventory using the
report's saved device and application scope; it does not change the saved evidence.

Unsaved operator notes are scoped to organization, account and plan in this browser tab.
They survive navigation and are restored when the plan is reopened. **Sign out** discards
them without asking, so the next person to sign in on this tab cannot read them; save the
notes first. An expired session keeps them for the same account. A draft from an older
revision is marked as a conflict and cannot overwrite newer saved notes; copy the notes
you need, then discard the draft. Browser storage failures retain an in-memory draft and
show a warning to save before closing the tab; closing/reloading asks before losing notes.
Fleet's feature flag controls Fleet evidence only; planning works while Fleet is off.

## Choosing what to review first

Open a saved plan and start with **Review order**. Select an app or press Enter on its row
to compare installed builds, alternate targets, dated catalog sources, open review items
and the proposed rollout. A plan with one app opens its row. **Why this order?** explains
the ordering even when AI is off.

The list puts known KEV findings first, then critical, high and other known findings.
Incomplete assessments precede fully assessed apps with no known findings. Within each
group, a matched target with comparable versions and at least one older build comes
first, followed by more Macs with the app and then name. **Findings at plan creation**
are the saved inventory's counts, added up per assessed Mac and build: one CVE on 80 Macs
counts 80. A Mac can have several builds, so a plan with multiple older builds lists
their individual counts without adding them together. The snapshot cannot say how
many findings the proposed version would close. Verify the identity and deployment
path before a pilot. AI can highlight rollout steps but cannot change the order.

An app without counts says why: **Not assessed** (no vulnerability corpus answered when
the plan was built), **Outside the corpus** (no installed build was in it) or **Not
recorded** (the revision has no vulnerability evidence). The expanded row gives the reason
and any assessed-Mac and unknown-build counts. Each row names a next action: **Review
pilot**, **Verify identity**, **Find target**, **Compare builds**, **Find a fix** (every
build is at or above the target and findings remain), **Review coverage** (at or above the
target, assessment incomplete) or **No update needed** (at or above the target, fully
assessed, no known findings). [Troubleshooting](troubleshooting.md) §30 says what to check
when a row needs review.

The list is a view of the saved revision. The PDF keeps the original report order, without
ranks or next actions, and the page says so beside **Export plan as PDF**.

## From a patch policy

In **Posture › Vulnerabilities › Patch policy**, choose a Jamf or Fleet timeline and a delay
from 0 to 60 days. Select **Plan this policy**, or use the scope already open under **Scale to
my environment**. Apply the device filter and choose one installed app if several match.
**Review in Patch Plans** requires `app:read`, `device:read` and `patch:plan-write`. Public
dates, bundled examples, **Reference** and **Never** have no deployment proposal.

The preview shows the app, applied device conditions, release track, source, delay and CVE date rule. Count the release
day as day 0. A seven-day delay from June 1 ends on June 8 UTC. June 9 is the first full
day on the new version in the model. Check the title, target version, scope and deployment
time zone in your management service.

Opening the link creates nothing. Building a plan uses the selected app and applied device
filter. The suggested policy stays in the preview. LoonInspect does not set a deadline in
Jamf or Fleet. If the link is incomplete, return to **Patch policy**, check the app and filter,
and open **Review in Patch Plans** again.

## Device scope

The shared server predicate selects current Jamf macOS inventory before counting apps,
versions, devices or patch availability. It excludes departed computers and distinguishes
unknown timestamps, EAs and group memberships from negative matches. Up to 20 conditions
combine with **AND** or **OR**, inside the connection selection. Brackets can nest
up to four group levels (including the root), with at most ten groups total. Each
indented bracket has a vertical line and its own AND/OR selector:

- Managed and Supervised independently, each Yes/No or unknown.
- Last contact or inventory within/older than 1–3650 days, before/after a calendar date, or unknown/future dates.
- Observed smart/static group membership, keyed by connection ID and Jamf group ID.
- EA name/definition ID with is, is not, like, not like, matches regex, does not match regex, or unknown.
- Site, department/building IDs and macOS version.

**Advanced search** includes managed and unmanaged Macs unless a Managed rule narrows it.
**Smart group style** (`mode: "smart_group"`) implicitly requires Managed = Yes outside
all AND/OR brackets; Managed conditions are unavailable in this mode. Switching modes
keeps existing rules for review and blocks Apply until Managed conditions are removed.
Supervised is independent in both modes. Old JSON defaults to `advanced_search`.
This is a local inventory scope, not creation or export of a Jamf group.

Before/After uses `YYYY-MM-DD` and UTC calendar boundaries, excluding the selected day:
before 2024-02-29 means earlier than midnight starting that day; after means midnight
starting 2024-03-01 or later. Missing and future timestamps are unknown and excluded
from these comparisons. Day windows remain relative to the query time.

EA comparison labels follow [Jamf's criteria operators](https://learn.jamf.com/r/en-US/jamf-pro-documentation-11.16.0/Criteria_Operators).
`like` / `not_like` use a case-insensitive literal substring (% and _ are ordinary characters).
`matches_regex` / `does_not_match_regex` use case-insensitive PostgreSQL regular-expression
search; add ^ and $ for whole-value matching. Advanced regex syntax can differ from
Jamf's engine. Existing `is` / `is_not` retain exact, case-sensitive matching.
A positive comparison matches any EA value; a negative comparison requires an observed,
nonempty values list with no matching element. Missing/empty EAs match only unknown.
Invalid regex is rejected before querying inventory, even when there are no devices.
So is a pattern PostgreSQL would need too much memory to compile, by a count of the pattern
taken before the database sees it ([troubleshooting](troubleshooting.md) §41, step 4).
Regex-scoped database statements have a five-second limit (or a stricter configured
limit); a timeout returns an explicit error, never a partial plan or empty-success result.

`deviceScope` holds the validated JSON in the URL. Named filters are browser-local and
partitioned by organization and account. Saved filters and imported JSON load into the
draft; **Apply device filter** commits the draft to the URL. Empty inner groups and
invalid conditions block applying. **Save or inspect scope JSON** exposes the exact
recursive JSON for copying or importing. A shared URL applies the recipient's current
organization and permissions. A missing group-membership section cannot establish that
a device is outside a group. Definition lists are suggestions; IDs can be entered directly.

## Application risk scope

Application scope combines name/bundle search with any selected severity (low, medium,
high, critical), then ANDs **Has KEV** if checked. Risk filters run before pagination,
inside the applied device scope. They require an available vulnerability corpus; an
unavailable source produces an explicit error rather than a misleading empty list.

**Known findings** sums the stored uncapped vulnerability counts once per device/build.
Duplicate installation paths do not multiply a build's findings. This is exposure count,
not unique CVEs across builds: a CVE can affect multiple installed builds. **Avg / assessed
device** divides that total by distinct devices with at least one assessed build. Unknown,
stale and malformed assessments do not contribute zeroes; partial coverage shows the
assessed-device denominator. A covered zero is distinct from unknown. Severity and KEV
counts use that same population. The page records the corpus date and release identifier.

The list API accepts repeated `severity=high&severity=critical`, `hasKev=true`, and the
existing `q`, `deviceScope`, `page` and `pageSize`. Old flat device JSON remains valid.
A nested example is `{ "match": "all", "rules": [{ "field": "managed", "value": "true" },
{ "match": "any", "rules": [{ "field": "contact", "operator": "within", "value": "14" },
{ "field": "ea", "key": "Update Ring", "value": "Pilot" }] }] }`.

## AI group proposals

**Propose a group with AI** sends the operator's request, draft scope and bounded observed
connection/group/EA names and IDs through the existing saved-provider, consent, disclosure
and usage-accounting gates. It adds no inventory device names, serial numbers or stored credentials.
Each metadata category is limited to 100 entries and 3,500 serialized characters;
matching names are preferred and truncation is disclosed. Group and EA references must
be present in this supplied context. The selected connection and search mode cannot be changed by the model. Observed EA references are
limited to that connection, so an ID from another Jamf instance cannot be borrowed.

The model returns validated recursive JSON. Unsupported criteria, invented references,
malformed output and partial answers cannot produce an applied filter. A proposal shows
a database-derived matched-device count. **Load proposal into builder** loads a draft;
**Apply device filter** is still a separate operator action. Scope edits discard an
outstanding proposal so a reply cannot overwrite a newer draft. Proposals take up to two
minutes; leaving the builder discards the result. They do not create a Jamf smart group
or save a patch plan. Named drafts remain browser-local.

## Plans and evidence

`application_patch_plans` stores the report under forced PostgreSQL tenant isolation.
Creation reads one database snapshot. App identities, installed version counts, selected
scope, distinct affected Macs, source connections and inventory-date ranges are preserved
even when live inventory changes. The saved `applicationScope`, vulnerability counts,
coverage, corpus date/release and nested device brackets appear in the plan and PDF.
If a selected app no longer matches the application filters, creation refuses the stale
selection and asks for a refresh; it does not silently omit the app. Proposed targets are recommendations for review.

Jamf matches use the installed builds' recorded match IDs; conditional EA matches,
multiple titles and matches missing from some builds require identity review. Public
Jamf title presence does not establish a configured package or deployment policy.
Fleet bundle matches retain manifest blob revisions and read dates. A disabled or
incomplete Fleet cache is not evidence that a product lacks coverage.

Source links omit URL usernames/passwords, query strings and fragments. A configured
Jamf mirror may need those components to fetch its catalog; they stay in transport
configuration and never belong in report provenance or the AI's catalog options.
Unparseable source URLs are withheld. The source's title, reference, revision and read
date remain available; ask the deployment administrator to check the configured
catalog address if a displayed link cannot open an authenticated mirror.

Each application has a proposed Jamf rollout covering identity, target verification,
package/policy association, pilot, recovery, phased rollout and fresh-inventory checks.
Operators can record ownership, maintenance window, pilot criteria, recovery, exceptions
and approval references. These notes increment the revision and retain the recorder and
timestamp; optimistic revision checks prevent overwriting another review.

## Background investigation and AI

Investigation reads a pinned Installomator Git commit and a bounded label definition
derived from the application name. It records the URL, commit, exact-source SHA-256,
check time and static signing-team value if present. Scripts are never executed.
A matching label name is a **candidate**, requiring bundle/signing/architecture review.
A 404 at the derived label does not rule out an alias or other Installomator support.

Optional AI uses the saved provider, endpoint validation, inference-consent gate,
disclosure log, loaded-model resolver and usage accounting already used by LoonInspect.
It receives app identities, versions, catalog options, counts and rollout steps, and selects priorities
from the report's seven documented steps. Unrecognized apps, duplicate/out-of-range
steps and malformed output are refused; generated text cannot invent verified coverage.
Requested/reported models, prompt hash and completion time accompany the result. The
reported model name is the provider's own, so it is stored as one plain line of at most
200 characters.

App names, bundle identifiers and versions are chosen on a Mac, and catalog titles by a
public catalog. The model's copy of each value is cleaned before it leaves: control and
hidden characters, model control tokens and angle brackets are removed, and a value longer
than 256 characters is cut and ends in an ellipsis. The saved plan, the page and the PDF
keep the values as inventory held them.

Before the plan is sent to a model, LoonInspect checks that it fits the selected model's
input limit. It counts one token for each byte of its instructions and the plan's evidence,
and keeps 2,312 tokens for the reply and the provider's framing. A plan that does not fit
is neither sent to the model nor shortened, because a reply must name every application:
the Investigation
section then says how large the evidence is and how much room the model's limit leaves.
The count is an upper bound, so it refuses some plans a tokenizer would fit. An application
with one installed build and one catalog option is about 1.4 KB. Apple's on-device model
has 4,096 tokens on macOS 26, which leaves room for no such application, and 8,192 on
macOS 27.3, which takes about three. A model with 32,768 tokens takes about twenty, and
one with 131,072 all fifty. A model whose input limit cannot be verified is sent none of
the plan either. For a pinned model LoonInspect asks the provider for that limit first. That
request counts as an AI request from the account that started the investigation: while the
account has another one running, the investigation waits up to 60 seconds for it. It does
not wait for a provider that is slow to answer. The request that starts the investigation
releases its database connection before background work begins.

After each wait for the account's other request, and again when a model slot opens,
LoonInspect checks the selected provider's card. Saving or removing that card stops the
AI step. Check the current settings and retry to use a replacement model or endpoint.
Changes to another provider's card leave the selected provider in place. LoonInspect
also checks **AI features** and **AI inference** consent when the slot opens.
If either is off, the result names the setting an administrator needs to check.
AI Activity counts a stopped attempt as failed work. The share log records an
`application_patch_plan` row only after these checks pass and before sending the plan.
Asking for a model's limit has its own row that lists no fields. Each refusal speaks for
the AI provider only. An Installomator check runs first and asks GitHub for a label
derived from each application's name.
[Troubleshooting §30](troubleshooting.md#30-installed-application-patch-plans) has each
refusal.

At most two investigations per organization run concurrently. They have a five-minute
deadline and survive page navigation. They are process-bound: after restart, a job still
marked running is reported interrupted after six minutes and can be retried. This is a
bounded application investigation, not the full loonSupport service or a deployment agent.

## Auditor PDF and API

**Export plan as PDF** renders the saved revision shown on the page. Unsaved review notes
and running investigation disable the button. The server refuses a stale requested
revision with 409. The report identifies its organization, preparer, scope, application
coverage, evidence dates, source URLs/revisions, review notes, gaps, AI provenance, and
SHA-256 of the canonical displayed report data. It states that a plan is not completion evidence.
The checksum is an identifier, not a signature. PDFs use no-store responses.

The same URL redaction applies when reading or exporting older saved plans and when
sending their catalog options to AI. Stored snapshots and revision numbers are not
rewritten. A historical report's displayed checksum changes if sensitive URL components
are removed: the checksum describes exactly the sanitized API body (excluding the
`sha256` field), and the PDF shows that same checksum. Repeated reads are stable. Old
exports and the underlying stored snapshots are not cleaned by this presentation rule.

All routes are under `/api/application-patch-plans` and require `app:read` and `device:read`.
Creation, review updates and investigation additionally require `patch:plan-write`, granted
to Admin and Analyst. Viewer and Auditor may read and export saved plans.

| Method / path | Result |
| --- | --- |
| GET `/scope-options?deviceScope=…` | Observed filter choices and scoped device count |
| POST `/propose-scope` | Propose validated scope JSON from `question`, current `scope`, and optional saved `provider` |
| GET `/ai-status` | Saved provider availability without credentials |
| GET `/` | Most recent 100 saved plans |
| POST `/` | Save a plan for `appHashes` and validated `scope` / `applicationScope` |
| GET `/{id}` | Saved report data and checksum |
| PATCH `/{id}` | Version-checked operator review notes |
| POST `/{id}/research` | Start bounded background investigation |
| GET `/{id}/pdf?revision=N` | PDF of exactly revision N, or 409 |

The installed list, the catalog and the device list accept the same `deviceScope`; old callers omitting it
retain their existing behavior. Plan create/review/export/investigation actions are audited.

Measurement: `posture_snapshot: none`. Counts belong to each saved report's exact scope;
this change does not add a fleet-wide nightly posture metric.
