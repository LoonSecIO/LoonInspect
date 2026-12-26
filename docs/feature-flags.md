# Feature flags: the register

Status: **verdicts ruled 2026-09-26 (#652) and 2026-09-27 (#692), with the #692 row's kill
condition per Kyle's instruction of 2026-09-27; the v1.1.0 gate ruled 2026-11-15 (#797); the
v1.2.0 gate ruled 2026-11-19 (#813); v1.3.0 gate recorded 2026-11-23 (#867); `patch_policy`
promoted and removed between gates, 2026-11-24; the v1.4.0 gate ruled 2026-11-27 (#946);
Kyle ruled to keep all 21 existing defaults for v1.5.0 on 2026-11-30. The v1.5.1 and v1.5.2 patches carry those verdicts forward;
Kyle ruled to keep all 21 for v1.6.0 on 2026-12-10, and for v1.6.1 on 2026-12-12**.
The [v1.7.0 gate](#the-v170-gate) carries those 21 forward for review on 2026-12-16.
The two new update controls were ruled permanent on 2026-12-15 (#1166).
The [v1.7.1 gate](#the-v171-gate) carries forward all 23 controls unchanged.
The [v1.8.0 gate](#the-v180-gate) adds `agent`, kept off, and withholds `agent_standing_orders`.
The [v1.9.0 gate](#the-v190-gate) carries forward all 24 controls unchanged and still withholds `agent_standing_orders`.
The [v1.9.1 gate](#the-v191-gate) carries forward those 24 and adds `ADDIGY_PREVIEW`, kept off.
Every release runs a flag
gate: each switch below gets one of three verdicts, **promote** (the default flips on and
the flag is scheduled for removal), **keep** (with the reason and the release it is expected
to die in), or **delete** (the code path behind it goes with it), recorded here and in the
release notes ([BRANCHING §1.1](BRANCHING.md#11-release-planning-milestones-labels-and-tags),
ruled 2026-09-25). Flags exist to land unfinished work safely, not to ship two products, so
their number is meant to fall across releases. Hazard knobs and deployment switches are
listed so the inventory is complete; their verdict is always keep.

A flag is an environment setting with a boolean default in `backend/app/core/config.py`,
or a registry key under Settings › Feature Flags (`backend/app/core/feature_flags.py`).
Modes with more than two values (`TLS_MODE`, `LOG_FORMAT`) and per-tenant settings stored
in the database (the sharing tier, patching policies, a destination's transport) are
customer controls, not flags.

## The v2.0.0 gate (#652)

The inventory at `f06c4ea`, except the `DATABASE_MODE` row, which reads as #662 left it, and
the `INTELLIGENCE_SUBMISSIONS` row, which #692 added. Kyle ruled every other row on #652 on
2026-09-26 ("accept all"), so each of those verdicts is the one the issue recommended; he
ruled the #692 row on 2026-09-27. A promote verdict has not flipped a default yet: the four
promote pull requests wait for #624's deployed checks, and each switch stays off until its
pull request lands.

| Switch | Kind | Born in | Default | Read in | Verdict for v2.0.0 | Kill release |
| --- | --- | --- | --- | --- | --- | --- |
| `INTELLIGENCE_ACCESS` | v2 preview | #622 | off | `core/intelligence.py`, `core/submissions.py` (previewing and sending only) | **promote** at the tag, once #624's deployed checks are recorded | v2.1 |
| `CONTRIBUTION_RECEIPTS` | v2 preview | #622 | off | `core/participation.py` | **promote** at the tag | v2.1 |
| `INTELLIGENCE_SUBMISSIONS` | opt-in switch | #692 | off | `core/submissions.py` (previewing and sending only), `core/intelligence.py` (reported beside `enabled`, never folded into it) | **keep off** at the tag (Kyle, 2026-09-27): an instance with paid access on sends no coverage request or correction until this is set. Then, per Kyle's instruction of 2026-09-27, **promote** once prod Support has `SubmissionsEnabled` and #624's walk of a submission through to publication has passed, both after v2.0.0 | one release after that promote |
| `VULN_TENANT_SELECTION` | v2 preview, serving path | #621 | off | 21 reads in 12 modules | **promote** at the tag; **delete** the legacy singleton-epoch path in v2.1 | v2.1 |
| `VULN_RELEASE_RETENTION` | v2 preview, storage | #621 | off | `core/intelligence.py`, `core/participation.py`, `core/vuln_library.py` | **promote** with the one above; fold the two into one in v2.1 | v2.1 |
| `COMMUNITY_SHARING` | kill switch | data-sharing.md | on | `core/sharing.py`, `core/participation.py`, `api/system.py` | keep, permanent: the air-gapped operator's hard stop | never |
| `UPDATE_CHECK` | operator switch that also decides whether the instance is counted | #43 | on | `core/update_check.py` (on, the check asks LoonSec's update service, and running instances are counted through it by default, as Kyle ruled on 2026-11-19 in #819; an `UPDATE_CHECK_URL` naming a GitHub-shaped base keeps the notice and is not counted; off, nothing is asked or counted) | keep, permanent: the one outbound call an air-gapped instance can refuse | never |
| `SCHEDULER_ENABLED` | topology switch | operations.md §7 | on | `main.py` | keep, permanent: how a second container is made web-only | never |
| `DEBUG` | developer | baseline | off | `main.py`, `core/database.py` | keep, permanent | never |
| `SECURE_COOKIES` | hazard knob | README | on | `serve.py`, `core/auth.py` | keep, permanent | never |
| `SECURITY_HEADERS` | hazard knob | #186 | on | `core/middleware.py` | keep, permanent | never |
| `ALLOW_INSECURE_MDM_BASE_URL` | hazard knob | #131 | off | `core/egress.py` | keep, permanent | never |
| `ALLOW_INSECURE_DESTINATION_URL` | hazard knob | #603 | off | `core/egress.py` | keep for v2.0.0; a **delete** candidate for v2.1 once every saved destination carries its own choice (#603) | v2.1 candidate |
| `DATABASE_MODE` | mode | #29 | `bundled` | `core/config.py`, `core/database.py` | keep, permanent: `external` is a real mode since #654 (#662, on main as b54b317) | never |
| `jamf_patch` (Settings › Feature Flags) | area override | catalog | off | the registry | keep, with the reason written here: a demo or lab without a Jamf Pro connection can still show the Jamf Patch tab; a v2.1 delete question | v2.1 question |
| `vulnerabilities` (Settings › Feature Flags) | area override | #529 | off | the registry | keep, with the reason written here: a lab ahead of its first corpus can still list Posture › Vulnerabilities; a v2.1 delete question | v2.1 question |
| `ai_features` (Settings › Feature Flags) | master switch | #402 | off | the registry, `core/ai.py` | keep, permanent: the whole AI area is one switch by doctrine | never |
| `patch_policy` (Settings › Feature Flags) | area listing | #614 | off | the registry | not ruled at this gate: added 2026-10-02, after it, with the first slice of #614. It lists Posture › Patch policy, a reference replay that is not the organization's exposure; the address opens either way. Ruled **keep** at the v1.1.0 gate, below | as the v1.1.0 gate says |
| `app_promotion` (Settings › Feature Flags) | area switch | #793 | off | the registry, `core/sharing.py` (the exchange builder), `core/promotions.py` | not ruled at this gate: added 2026-11-15, after it. On, an administrator can promote installed applications under Settings › Data Sharing, and each exchange then carries those titles' names in plain text. Off, nothing can be promoted, nothing promoted leaves, and the exchange body is unchanged. Ruled **keep off** at the v1.1.0 gate, below | as the v1.1.0 gate says |
| `fleet_maintained_apps` (Settings › Feature Flags) | area switch that also decides an outbound call | #794 | off | the registry, `core/fleet_catalog.py` (the daily check asks GitHub only while some organization has it on), `api/fleet_catalog.py` (off answers no titles), `core/fleet_history.py` (the version history is read only for titles installed in an organization that has it on, #838), `api/fleet_migration.py` (off, the report answers `enabled: false` and counts nothing, #895, and the two detail routes, observed upgrades included, answer `409` with the flag's sentence before reading anything, #899, #900), `api/fleet_briefing.py` (off, both briefing routes answer `409` with the flag's sentence and nothing is sent, #910) | not ruled at this gate: added 2026-11-15, after it. Lists Devices › Applications › Fleet catalog and has the instance read Fleet's maintained-apps catalog from GitHub once a day, and, from v1.2.0, the version history of the titles installed here from the same repository, slowly. From v1.4.0 it also gates the migration report's AI briefing, which also needs `ai_features`, inference consent and a saved provider, sends only aggregate counts, and is logged in the share log as `fleet_catalog_briefing`. It ships off because the catalog's files are under Fleet's `ee/` licence, which says production use needs a Fleet subscription ([fleet-catalog.md](fleet-catalog.md)). Ruled **keep off** at the v1.1.0 gate, below | as the v1.1.0 gate says |
| `agent` (Settings › Feature Flags) | area switch | #1169 | off | `app/api/agent.py`: each of the three agent routes, before anything of a run is read; and a run in progress, before each model call. In the web app, the **Ask** entry in the navigation and the page at `/ask` (`frontend/src/features/ask`): on, the entry is listed and the page opens; off, the entry is not listed and the address says *Ask is off* and asks the routes nothing. `app/api/agent_orders.py`: a keep and a renewal of a standing order, which answer 409 with the same sentence while it is off | **keep off** at the v1.8.0 gate, below: added 2026-12-19, after the v1.7.1 gate. It is the switch for the agent's area, where a signed-in person asks a question and a listed local model answers it through the read-only tools as that person. Off, each agent route answers 409 with *The agent is off for this organization…*, no run starts and a stored answer is not read; a run in progress when it is turned off ends before its next model call. It ships off | as the v1.8.0 gate says |
| `agent_standing_orders` (withheld from v1.8.0) | area switch | #1169 | off | `app/api/agent_orders.py`: a keep (`POST /api/agent/orders`) and a renewal (`POST /api/agent/orders/{order_id}/renew`), after the caller's own order is found; both also read `agent`, `ai_features` and the AI-inference consent. `app/core/auth.py` (`order_standing`): whether a standing order's run is granted, each read that run makes and, asked by `app/api/agent.py`, each model call it makes, by the same key (`run_grant.ORDER_SETTING`). `app/agent/worker.py`: each minute's pass reads it, with `agent`, `ai_features` and the AI-inference consent, before it runs an organization's orders. The other five order routes read no switch. In the web app, `frontend/src/features/ask/offered.ts` says whether the build offers standing orders, and a test holds it to the registry: while the key is withheld, the Ask page shows nothing of them and asks for none | **withheld** at the v1.8.0 gate, below: added 2026-12-21, after the v1.7.1 gate. The key is not in the registry, so nothing turns it on, and it reads as off whatever a stored row says. Offered, it is the organization's switch for standing orders, where a signed-in person keeps a question the agent has just answered. Off, a keep and a renewal answer 409 with *Standing orders are off for this organization…* and no order's run is granted. Turning it off deletes nothing: a person still lists, reads and deletes their own orders, an administrator still lists and stops every order, and an order's 30 days keep counting, as do the 30 days after which a stopped or expired order is deleted. While it is on, each kept question is asked again every 24 hours as the person who kept it, within the organization's daily model budget for standing orders; off, none is. It ships off | the gate of the release that offers it |
| `ADDIGY_PREVIEW` | preview | #1228 | off | `app/mdm/addigy/connection.py`: whether an Addigy connection can be added, and whether Addigy is contacted at all | **keep off** at the v1.9.1 gate, below: added 2026-12-24, after the v1.9.0 gate. Off, every Addigy read stops, scheduled ones included, and what was collected stays | when the preview ends |

## The v1.1.0 gate

Status: **ruled** (2026-11-15). v1.1.0 is cut from `main` ahead of v2.0.0, so this is the
first gate run at a tag. The seventeen switches the v2.0.0 gate ruled keep their rulings:
nothing here re-rules them, and the four *promote at the v2.0.0 tag* verdicts stay what they
say, so those switches ship off in v1.1.0. The three registry keys added since were this
gate's to rule. Kyle ruled every row on 2026-11-15 ("accept all"), before the release pull
request (#797) merged, so each verdict is the one that pull request recommended.

| Switch | Born in | Default at v1.1.0 | Verdict for v1.1.0 | Kill release |
| --- | --- | --- | --- | --- |
| `INTELLIGENCE_ACCESS`, `CONTRIBUTION_RECEIPTS`, `VULN_TENANT_SELECTION`, `VULN_RELEASE_RETENTION` | #622, #621 | off | **keep off**: ruled *promote at the v2.0.0 tag* (#652), and v1.1.0 is not that tag | as ruled |
| `INTELLIGENCE_SUBMISSIONS` | #692 | off | **keep off**, as ruled | as ruled |
| The nine permanent switches and `ALLOW_INSECURE_DESTINATION_URL`, `jamf_patch`, `vulnerabilities` | above | as above | **keep**, as ruled | as ruled |
| `patch_policy` (Settings › Feature Flags) | #614 | off | **keep**: it lists a reference page that reads no inventory, and the Patch Policy Lab behind it is unfinished | ruled again when the lab reads real history |
| `app_promotion` (Settings › Feature Flags) | #793 | off | **keep off**: new in this release, and the service's pick-up of a promoted definition is not live | promote or delete once a promoted title has been walked to coverage |
| `fleet_maintained_apps` (Settings › Feature Flags) | #794 | off | **keep off**: new in this release, and the source's licence is the operator's to read before turning it on | ruled at the next gate |

No row was ruled promote or delete, so no default flips and no path is removed before the
tag. The release notes carry the same table
([`releases/v1.1.0.md`](releases/v1.1.0.md)).

## The v1.2.0 gate

Status: **ruled** (2026-11-19, #813). v1.2.0 is cut from `main` ahead of
v2.0.0, three days after v1.1.0. The inventory is the one the v1.1.0 gate listed: fourteen
settings in `backend/app/core/config.py` and six registry keys, with no switch added since.
Kyle ruled every row on 2026-11-19 ("accept all"), before the release pull request (#818)
merged, so each verdict is the one #813 recommended on 2026-11-18.

| Switch | Default at v1.2.0 | Verdict for v1.2.0 | Kill release |
| --- | --- | --- | --- |
| `INTELLIGENCE_ACCESS`, `CONTRIBUTION_RECEIPTS`, `VULN_TENANT_SELECTION`, `VULN_RELEASE_RETENTION` | off | **keep off**: ruled *promote at the v2.0.0 tag* (#652), and v1.2.0 is not that tag | as ruled |
| `INTELLIGENCE_SUBMISSIONS` | off | **keep off**, as ruled | as ruled |
| The nine permanent switches, `jamf_patch` and `vulnerabilities` | as above | **keep**, as ruled | as ruled |
| `ALLOW_INSECURE_DESTINATION_URL` | off | **keep**: ruled a delete candidate for v2.1 once every saved destination carries its own choice. A destination saved since #603 does (*Allow HTTP* in its editor), and one saved before it with no choice recorded still inherits this setting at delivery (`core/egress.py`), so deleting it means giving those rows a choice first. Not this release | v2.1 candidate, as ruled |
| `patch_policy` (Settings › Feature Flags) | off | **keep**: its condition has not been met. The page it lists is still a reference replay that reads no inventory, and the Patch Policy Lab (#614) is unscheduled | ruled again when the lab reads real history |
| `app_promotion` (Settings › Feature Flags) | off | **keep off**: its condition has not been met. Checked on 2026-11-18 with the published v1.1.0 image against LoonSec's development collector: a promoted title's definition is sent and is stored with that exchange's snapshot, and nothing in the service reads it from there, so no promoted title has been walked to coverage | promote or delete once a promoted title has been walked to coverage |
| `fleet_maintained_apps` (Settings › Feature Flags) | off | **keep off**: this is the gate the v1.1.0 ruling deferred it to, and what it waits on has not moved. The catalogue's files are still under Fleet's `ee/` licence, which is the operator's to read, and the area has not changed since v1.1.0 shipped it | a verdict at the v2.0.0 gate: promote, or delete |

No row was ruled promote or delete, so no default flips and no path is removed before the
tag. **The count does not fall at this release**: twenty switches at v1.1.0, twenty at v1.2.0.
The register says the number is meant to fall, and the first removals already ruled are the
v2.1 ones in the v2.0.0 gate above.

**Added after the ruling, and ruled on 2026-11-20.** Two more came in with v1.2.0's own work
on 2026-11-19, after this gate was ruled, a setting and an app preference; neither is among
the twenty above. Kyle ruled both on 2026-11-20 ("keep both"), so each verdict below is the
one recommended on 2026-11-19; the rows above are unchanged. With these two the register
holds twenty-two at v1.2.0: the count rises by two at this release, where the paragraph
above, written at the first ruling, says twenty.

| Switch | Kind | Born in | Default at v1.2.0 | Verdict for v1.2.0 | Kill release |
| --- | --- | --- | --- | --- | --- |
| `INSTANCE_KIND` | identity, a setting in `core/config.py` | #819 | `container` | **keep, permanent**: it says which shell runs the backend and is sent as the update check's `kind`, so it is an identity the shell sets, not something an operator switches. LoonInspect.app's shell sets `mac-app` (#820), and `docker-compose.yml` does not pass it, so a container started from that file is `container`. It turns nothing on or off, so there is nothing to promote or delete | never |
| **Check for Updates Daily** (LoonInspect.app's menu; `CheckForUpdatesDaily` in the app's preferences) | operator switch, owned by the app's user | #820 | on | **keep, permanent**: the app's user has no `.env`, so this is how they set `UPDATE_CHECK` for the backend the app runs. It decides what that switch decides, whether the check asks and so whether the app is counted, and the reason that switch is kept for good holds for it | never |

## The v1.3.0 gate

Recorded 2026-11-23 for the requested release (#867). The inventory remains thirteen
boolean environment settings, `DATABASE_MODE`, six registry keys, `INSTANCE_KIND`,
and the Mac app's update preference: twenty-two registered controls. Keep every existing
default and retirement condition. No preview is promoted and no control is deleted.
Recent-activity polling and Ollama selection are saved operator configuration, not new
feature flags. MCP retains its credential permissions and disclosure controls.

| Switch | v1.3.0 verdict and reason | Retirement |
| --- | --- | --- |
| `INTELLIGENCE_ACCESS`, `CONTRIBUTION_RECEIPTS`, `VULN_TENANT_SELECTION`, `VULN_RELEASE_RETENTION` | **keep off**; v2 promotion remains gated by the previously recorded checks | v2.1, after promotion |
| `INTELLIGENCE_SUBMISSIONS` | **keep off**; submission-through-publication validation is still required before promotion | one release after promotion |
| `COMMUNITY_SHARING`, `UPDATE_CHECK`, `SCHEDULER_ENABLED`, `DEBUG`, `SECURE_COOKIES`, `SECURITY_HEADERS`, `ALLOW_INSECURE_MDM_BASE_URL`, `DATABASE_MODE`, `ai_features` | **keep**; permanent operator, deployment, security or AI master controls | never |
| `ALLOW_INSECURE_DESTINATION_URL` | **keep off**; older destinations can still inherit its choice | v2.1 candidate after migration of inherited choices |
| `jamf_patch`, `vulnerabilities` | **keep off**; lab/demo listing overrides still have a purpose | reconsider at v2.1 |
| `patch_policy` | **keep off**; reference replay remains distinct from real-history policy analysis | reconsider when the lab reads real history |
| `app_promotion` | **keep off**; no new end-to-end coverage evidence changes the previous condition | promote or delete after a title is walked to coverage |
| `fleet_maintained_apps` | **keep off**; operator opt-in to the catalog source and its license remains required | verdict at v2.0.0 |
| `INSTANCE_KIND`, **Check for Updates Daily** | **keep**; shell identity and the Mac user's update preference remain necessary | never |

## Between gates: `patch_policy` promoted and removed (2026-11-24)

Kyle ruled on 2026-11-24 ("Left pane, Posture Patch Policy!") that Posture › Patch policy is
listed in the sidebar for everyone. That sets aside the condition every gate since v1.1.0 wrote
for it, *ruled again when the lab reads real history*: the page is still a reference replay of a
hypothetical Mac and still says so at its top, and listing it does not make it a measure of the
fleet. Because the switch did nothing except list the entry, promoting it and removing it are one
pull request: the sidebar lists the entry for every account holding app:read, the key is gone
from the registry and from Settings › Feature Flags, and a row an organization stored for it is
ignored, as every key outside the registry is. The register holds twenty-one, five of them
registry keys, and the next gate's inventory starts there.

## The v1.4.0 gate

Ruled 2026-11-27 for the requested release (#946): Kyle carried every v1.3.0 verdict forward
("Carry all forward"). The inventory is twenty-one: thirteen boolean environment settings,
`DATABASE_MODE`, five registry keys, `INSTANCE_KIND` and the Mac app's update preference. No
switch was added since v1.3.0, and `patch_policy` left between gates (above).
`PATCH_POLICY_FEED_FILE` (#614), added since v1.3.0, is a path, not a switch: it names the file an
air-gapped instance reads LoonSec's patch-policy data from, so it is configuration, as `TLS_MODE`
is. No default flips and no control is deleted. `fleet_maintained_apps` now also decides Migration
review, the migration detail pages and the migration briefing (the change log, 2026-11-24 and
2026-11-25), so they ship off with it.

| Switch | v1.4.0 verdict and reason | Retirement |
| --- | --- | --- |
| `INTELLIGENCE_ACCESS`, `CONTRIBUTION_RECEIPTS`, `VULN_TENANT_SELECTION`, `VULN_RELEASE_RETENTION` | **keep off**; v2 promotion remains gated by the previously recorded checks | v2.1, after promotion |
| `INTELLIGENCE_SUBMISSIONS` | **keep off**; submission-through-publication validation is still required before promotion | one release after promotion |
| `COMMUNITY_SHARING`, `UPDATE_CHECK`, `SCHEDULER_ENABLED`, `DEBUG`, `SECURE_COOKIES`, `SECURITY_HEADERS`, `ALLOW_INSECURE_MDM_BASE_URL`, `DATABASE_MODE`, `ai_features` | **keep**; permanent operator, deployment, security or AI master controls | never |
| `ALLOW_INSECURE_DESTINATION_URL` | **keep off**; older destinations can still inherit its choice | v2.1 candidate after migration of inherited choices |
| `jamf_patch`, `vulnerabilities` | **keep off**; lab/demo listing overrides still have a purpose | reconsider at v2.1 |
| `app_promotion` | **keep off**; no new end-to-end coverage evidence changes the previous condition | promote or delete after a title is walked to coverage |
| `fleet_maintained_apps` | **keep off**; operator opt-in to the catalog source and its licence remains required, and it now also lists Migration review (#893) | verdict at v2.0.0 |
| `INSTANCE_KIND`, **Check for Updates Daily** | **keep**; shell identity and the Mac user's update preference remain necessary | never |

## The v1.5.0 gate

**Ruled 2026-11-30.** Kyle confirmed in the release conversation that v1.5.0 keeps the
defaults for all 21 controls. The inventory checked against `2723613a` comprises 13 boolean
environment settings, five organization registry keys, `DATABASE_MODE`, `INSTANCE_KIND`
and the Mac update preference. `DEVICE_EXPORT_ROW_CAP` is a numeric limit.
The patch-policy stops and built-in definitions add no switch. The day-walk depends on the data
the instance holds. `PATCH_POLICY_FEED_FILE` specifies a file path.

| Switch | v1.5.0 verdict and reason | Retirement or next decision |
| --- | --- | --- |
| `INTELLIGENCE_ACCESS`, `CONTRIBUTION_RECEIPTS`, `VULN_TENANT_SELECTION`, `VULN_RELEASE_RETENTION` | **Keep off** until the v2 promotion checks are complete. | v2.1 after promotion |
| `INTELLIGENCE_SUBMISSIONS` | **Keep off** until Support enables submissions and the submission-to-publication walk passes. | One release after promotion |
| `COMMUNITY_SHARING`, `UPDATE_CHECK`, `SCHEDULER_ENABLED`, `SECURE_COOKIES`, `SECURITY_HEADERS` | **Keep on** by default. Operators still need the outbound, topology and security controls. | Permanent |
| `DEBUG`, `ALLOW_INSECURE_MDM_BASE_URL`, `ai_features` | **Keep off** by default. These control development diagnostics, an MDM transport exception and organization-wide AI access. | Permanent |
| `DATABASE_MODE`, `INSTANCE_KIND`, **Check for Updates Daily** | **Keep** the bundled database default, container identity (the Mac shell sets `mac-app`) and the Mac user's update preference (on). | Permanent |
| `ALLOW_INSECURE_DESTINATION_URL` | **Keep off**. Older destinations can still inherit the instance setting. | Reconsider in v2.1 after inherited choices migrate |
| `jamf_patch`, `vulnerabilities` | **Keep off**. Labs can opt into listing the areas before their data is ready. | Reconsider in v2.1 |
| `app_promotion` | **Keep off** pending an end-to-end walk from a promoted title to coverage. | Promote or delete after that walk |
| `fleet_maintained_apps` | **Keep off**. Operators opt into the Fleet catalog source and its licensing terms. | Reconsider at v2.0.0 |

## The v1.5.1 gate

The three fixes use existing controls. All 21 keep the defaults, reasons and
retirement decisions recorded in [the v1.5.0 table](#the-v150-gate). The native Mac
provider selection uses runtime detection. The vulnerability guidance uses the existing
paid-preview status and account permissions. Patch Policy uses the current feed and catalog.

## The v1.5.2 gate

No control was added, removed or re-defaulted since v1.5.1. All 21 keep the defaults, reasons
and retirement decisions recorded in [the v1.5.0 table](#the-v150-gate). The Mac app now carries
Sparkle with its updater off; that is not a switch an operator can turn on.

## The v1.6.0 gate

Status: **ruled** (2026-12-10). Kyle ruled every row in the release conversation ("Keep all 21
flags") while the release pull request (#1112) was open. The inventory, checked against
`6936ad68`, is the same 21 as at
v1.5.1: thirteen boolean environment settings (`grep -c ': bool = '
backend/app/core/config.py` reads 13 at both), `DATABASE_MODE`, five registry keys
(`backend/app/core/feature_flags.py` is unchanged since v1.5.1), `INSTANCE_KIND` and the Mac
app's update preference. No control was added, removed or re-defaulted. Two settings added since
v1.5.1 are not switches: `OLLAMA_MEMORY_GROWTH_LIMIT_GIB` (#1082) is a number, and the Mac app's
in-app update (#1074) is on in a build exactly when `macos/update-feed.conf` carries a public key,
which a build decides and an operator does not. All 21 keep the defaults, reasons and retirement
decisions in [the v1.5.0 table](#the-v150-gate). No default flipped.

## The v1.6.1 gate

Status: **ruled** (2026-12-12). Kyle ruled every row in the release conversation ("Keep all 21
flags") while the 1.6.1 fixes were landing. The inventory, checked against `v1.6.0` (`8373a300`)
and the three fixes (#1106, #1107, #1120), is the same 21: thirteen boolean environment settings
(`grep -c ': bool = ' backend/app/core/config.py` reads 13), `DATABASE_MODE`, five registry keys
(`backend/app/core/feature_flags.py` and `config.py` are unchanged since v1.6.0), `INSTANCE_KIND`
and the Mac app's update preference. No control was added, removed or re-defaulted, and none of
the fixes reads a flag. All 21 keep the defaults, reasons and retirement decisions in
[the v1.5.0 table](#the-v150-gate). No default flipped.

## The v1.7.0 gate

The 2026-12-16 inventory has 23 controls. The 13 boolean settings in `core/config.py`,
five registry keys in `core/feature_flags.py`, `DATABASE_MODE`, `INSTANCE_KIND` and
**Check for Updates Daily** retain their v1.6.1 defaults. For review, carry forward all
21 **keep** verdicts, reasons and retirement conditions in [the v1.5.0 table](#the-v150-gate).
No control is promoted or removed.

The [December 15 ruling on #1166](https://github.com/LoonSecIO/LoonInspect/issues/1166#issuecomment-7753737083)
keeps both managed update controls from #1115 permanently.

| Control | Default | v1.7.0 verdict and reason | Retirement |
| --- | --- | --- | --- |
| `UpdateAuthority` in the Mac profile for `io.loonsec.looninspect` | Unset, equivalent to `App` | **Keep**. A profile can force `MDM` so IT handles updates and the app stops checking, downloading and installing them. | Permanent |
| `UPDATE_AUTHORITY` in the backend | `app` | **Keep**. The Mac shell passes `mdm` and `UPDATE_CHECK=false` when the profile gives IT control. The backend skips its check and reports `managed`. | Permanent |

The app also leaves replacement to an administrator when the user cannot replace the
installed copy (#1173). That decision depends on the installation and adds no switch.

## The v1.7.1 gate

The 2026-12-17 comparison with v1.7.0 found no new or removed switches. For review,
**keep** all 23 controls with their existing defaults. This maintenance release
requires no change to how operators enable features or manage updates.

- The 13 boolean settings in `core/config.py`, five keys in `core/feature_flags.py`,
  `DATABASE_MODE`, `INSTANCE_KIND` and **Check for Updates Daily** retain the reasons
  and retirement conditions in [the v1.5.0 table](#the-v150-gate).
- The two permanent controls, `UpdateAuthority` and `UPDATE_AUTHORITY`, retain the
  defaults and reasons in [the v1.7.0 gate](#the-v170-gate).

## The v1.8.0 gate

The 2026-12-22 comparison with v1.7.1 found two new registry keys. This release offers one,
`agent`, and withholds the other, `agent_standing_orders`. The inventory has 24 controls.

- For review, **keep** the 23 controls of [the v1.7.1 gate](#the-v171-gate) with their existing
  defaults, reasons and retirement conditions.
- `agent`, shown as **Ask**: **keep off**. On 2026-12-20 Kyle ruled its key, its shown name and that
  it is off by default. A question reaches a model only after an administrator turns it on. The next
  gate reviews it.
- `agent_standing_orders`: **withheld**. Kyle ruled on 2026-12-22 that v1.8.0 ships without
  standing orders. Its entry is in `WITHHELD_FLAGS` in `core/feature_flags.py`, beside the registry.
  Settings › Feature Flags does not list it, the route that sets a switch answers 404 for it, and
  the code that reads it takes it for off, even where a development build stored it as on. The
  gate of the release that offers it rules it.

## The v1.9.0 gate

The 2026-12-23 comparison with v1.8.0 found no new switch and no changed default: neither
`backend/app/core/config.py` nor `core/feature_flags.py` has changed since that tag. The inventory
stays at 24 controls.

- For review, **keep** the 23 controls carried by [the v1.8.0 gate](#the-v180-gate) with their existing
  defaults, reasons and retirement conditions.
- `agent`, shown as **Ask**: for review, **keep off**. It has been in one release, and an administrator
  still has to choose a model server and one of two models before a question can be answered.
- `agent_standing_orders`: still **withheld**, as in v1.8.0. The gate of the release that offers it
  rules it.
- **Automatic** for device summaries (#1226) is a choice in **Settings › AI › Inventory summaries**, not a
  switch: it is offered once two private services qualify, and nobody is moved to it.

## The v1.9.1 gate

The 2026-12-25 comparison with v1.9.0 found one new switch and no changed default.
`backend/app/core/config.py` gains `ADDIGY_PREVIEW`, and `core/feature_flags.py` has not changed since
that tag. The inventory is 25 controls.

- For review, **keep** the 24 controls carried by [the v1.9.0 gate](#the-v190-gate) with their existing
  defaults, reasons and retirement conditions. `agent`, shown as **Ask**, stays off.
- `ADDIGY_PREVIEW` (#1228): for review, **keep off**. This is the first release that carries it. The
  preview has read one Addigy organization with one Mac ([addigy-preview.md](addigy-preview.md)). It is
  expected to go when the preview ends.
- `agent_standing_orders`: still **withheld**, as in v1.8.0. The gate of the release that offers it
  rules it.

## Explain (#984)

Generating a model answer requires the organization's `ai_features` flag, AI-inference consent,
a saved provider, and the per-tenant Explain setting (#985), which defaults off on new and
upgraded instances. The facts-only panel works with AI off. The per-tenant setting is outside the
release flag inventory, like other stored customer controls.

## How a gate runs

1. Before the release is tagged, list every switch (`grep -n ': bool = ' backend/app/core/config.py`
   and the registry), diff the list against this file, and add a row for each new switch
   with the issue that bore it.
2. Rule each row: promote, keep with a reason and a kill release, or delete.
3. Land the promote and delete verdicts as pull requests before the tag; each flips a default
   or removes a path and the tests that exercised the off state.
4. Copy the verdicts into the release notes, and the date into this file's status line.

## Change log

| Date | Change |
| --- | --- |
| 2026-09-26 | First entry: the sixteen switches at `f06c4ea` with recommended verdicts (#652, #658). |
| 2026-09-26 | The v2.0.0 verdicts as ruled on #652 ("accept all"): every recommendation became its row's verdict, `DATABASE_MODE` became a mode kept for good now that #662 made `external` real, and the two area overrides carry their reasons as v2.1 delete questions. No default flipped: the four promote pull requests wait for #624's deployed checks. |
| 2026-09-27 | `INTELLIGENCE_SUBMISSIONS` added (#692): Request coverage and Report an incorrect match get their own switch, off by default and kept off at the tag, as Kyle ruled ("I would prefer for the primary pod to not have it enabled out of the gate"). |
| 2026-09-27 | `INTELLIGENCE_SUBMISSIONS`'s kill condition, per Kyle's instruction of 2026-09-27: its default flips on once prod Support has `SubmissionsEnabled` and #624's walk of a submission through to publication has passed, and the switch goes one release later. v2.0.0 still ships it off; that walk and LoonVD-Internal #36 come after the tag. |
| 2026-10-02 | `patch_policy` added (#614, first slice): lists the patch-policy reference page under Posture, off by default. Added after the v2.0.0 gate and not ruled; the next gate rules it. |
| 2026-11-15 | `app_promotion` added (#793): the switch for promoted applications, off by default. Added after the v2.0.0 gate and not ruled; the v1.1.0 gate rules it. |
| 2026-11-15 | `fleet_maintained_apps` added (#794): lists Devices › Applications › Fleet catalog and, unlike the other registry keys, decides an outbound call: the daily read of Fleet's maintained-apps catalog from GitHub runs only while some organization has it on. Off by default and not ruled; the v1.1.0 gate rules it. |
| 2026-11-15 | The v1.1.0 gate, as recommendations: v1.1.0 is cut ahead of v2.0.0, the seventeen ruled switches keep their rulings (the four promotes stay for the v2.0.0 tag), and `patch_policy`, `app_promotion` and `fleet_maintained_apps` are recommended keep. Not ruled until the maintainer rules it. |
| 2026-11-15 | The v1.1.0 verdicts as ruled ("accept all", #797): every recommendation became its row's verdict. `patch_policy` is kept, `app_promotion` and `fleet_maintained_apps` are kept off, and the seventeen earlier rulings stand. No default flipped. |
| 2026-11-18 | The v1.2.0 gate, as recommendations (#813): the inventory is unchanged since v1.1.0, every switch is recommended keep or keep off, and `fleet_maintained_apps`, which the v1.1.0 gate deferred to this one, is recommended keep off with a verdict due at the v2.0.0 gate. Not ruled until the maintainer rules it. |
| 2026-11-19 | The v1.2.0 verdicts as ruled ("accept all", #813): every recommendation became its row's verdict. All twenty switches are kept as they are, `fleet_maintained_apps` is kept off with a verdict due at the v2.0.0 gate, and the earlier rulings stand. No default flipped. |
| 2026-11-19 | `UPDATE_CHECK`'s row says what #819 added to it: Kyle ruled that running instances are counted by default through the update check, so the switch that stops the check also keeps the instance out of LoonSec's count. Its verdict is unchanged. |
| 2026-11-19 | `INSTANCE_KIND` (#819) and LoonInspect.app's **Check for Updates Daily** (#820) added after the v1.2.0 ruling, each recommended keep, permanent. Not ruled until the maintainer rules them. |
| 2026-11-20 | `INSTANCE_KIND` and **Check for Updates Daily** as ruled ("keep both"): each recommendation became its verdict, keep, permanent. The register holds twenty-two at v1.2.0. No default flipped. |
| 2026-11-21 | `fleet_maintained_apps` also decides whether each installed title's version history is read from Fleet's commits (#838): the same source, under the same licence question, so no new switch. Its verdict at v1.2.0 (keep off) stands. |
| 2026-11-24 | `patch_policy` promoted and removed on Kyle's ruling ("Left pane, Posture Patch Policy!"): Posture › Patch policy is listed for every account holding app:read, and the key leaves the registry. The register holds twenty-one. |
| 2026-11-24 | `fleet_maintained_apps` also decides the Fleet catalog's migration report, `GET /api/fleet-catalog/migration` (#895): off, it answers `enabled: false` and counts nothing. It is read-only and asks GitHub and Jamf nothing, so no new switch. Its verdict at v1.3.0 (keep off) stands. |
| 2026-11-25 | `fleet_maintained_apps` also decides the migration detail routes, `GET /api/fleet-catalog/migration/apps/{appHash}` and `…/titles/{slug}` (#899), and the observed upgrades they carry from the change log (#900): off, each answers `409` with the flag's sentence before it reads inventory or the change log. Read-only, so no new switch. Its verdict at v1.3.0 (keep off) stands. |
| 2026-11-25 | `fleet_maintained_apps` also gates the migration report's AI briefing, `GET` and `POST /api/fleet-catalog/briefing` (#910): off, both answer `409` with the flag's sentence and nothing is sent. On, the briefing also needs `ai_features`, inference consent and a saved provider, sends only aggregate counts and is logged in the share log as `fleet_catalog_briefing`, so no new switch. Its verdict at v1.3.0 (keep off) stands. |
| 2026-11-27 | The v1.4.0 gate as ruled (#946, "Carry all forward"): every v1.3.0 verdict stands for the twenty-one switches. No switch was added since v1.3.0, and `PATCH_POLICY_FEED_FILE` is a path, not a switch. No default flipped. |
| 2026-11-28 | Explain (#984) is registered behind `ai_features`, AI-inference consent and a setting of its own (#985, default off). The registration adds no switch and changes no default. |
| 2026-11-30 | Kyle confirmed the final v1.5.0 release verdict in the release conversation. Keep the existing defaults for all 21 controls. |
| 2026-12-10 | The v1.6.0 gate as ruled in the release conversation ("Keep all 21 flags", #1112): the inventory is unchanged since v1.5.1, `OLLAMA_MEMORY_GROWTH_LIMIT_GIB` is a number and in-app update is decided by the build, so neither is a switch. All 21 keep their defaults. No default flipped. |
| 2026-12-12 | The v1.6.1 gate as ruled in the release conversation ("Keep all 21 flags"): the inventory is unchanged since v1.6.0, and the three fixes (#1106, #1107, #1120) read no flag. All 21 keep their defaults. No default flipped. |
| 2026-12-15 | #1115 introduced `UpdateAuthority` and `UPDATE_AUTHORITY`. The ruling on #1166 keeps both permanently. |
| 2026-12-16 | The v1.7.0 inventory has 23 controls. The release candidate carries forward all 21 earlier defaults and retirement conditions for review. |
| 2026-12-17 | The v1.7.1 candidate carries all 23 controls forward for review with no change to defaults or retirement conditions. |
| 2026-12-19 | `agent` added (#1169), shown as **Ask**: the switch for the agent's area, per organization and off by default. Nothing reads it yet, because no route starts a run. Its key, its shown name and its default wait for the v1.8.0 gate. The inventory has 24 controls. |
| 2026-12-20 | `agent` is read (#1169): the routes that start, read and stop an agent's run each answer 409 while it is off. Kyle ruled its key, its shown name **Ask** and its default of off on 2026-12-20; the v1.8.0 gate reviews it with the rest. The inventory stays at 24 controls. |
| 2026-12-20 | `agent` also lists the **Ask** page (#1169), where a person asks the question and reads the run. The navigation entry is shown and `/ask` opens only while the switch is on; off, the address says *Ask is off* with the routes' own sentence and sends them no request. No new switch, and no change to its default. The inventory stays at 24 controls. |
| 2026-12-21 | `agent_standing_orders` added (#1169), shown as **Standing orders**: the organization's switch for keeping and renewing a standing order, per organization and off by default. The routes that keep and renew an order read it, with `agent`, `ai_features` and the AI-inference consent; the grant of an order's run already read the same key. Listing, reading, deleting and an administrator's list and stop read no switch. Its key was ruled on 2026-12-20; its shown name and its default wait for the v1.8.0 gate. The inventory has 25 controls. |
| 2026-12-21 | `agent_standing_orders` is also read by the standing orders' worker (#1169), which asks each kept question again every 24 hours while it is on, with `agent`, `ai_features` and the AI-inference consent. Off, the worker passes the organization over and its orders wait; nothing is deleted for it. No new switch, and no change to its default. The inventory stays at 25 controls. |
| 2026-12-22 | The v1.8.0 gate: `agent` is kept off, and `agent_standing_orders` is withheld from the release and leaves the registry, as Kyle ruled. The other 23 controls are carried forward for review with no change to defaults or retirement conditions. The inventory has 24 controls. |
| 2026-12-22 | The Ask page can show standing orders (#1169): keeping an answered question, a person's own orders with their findings, and an administrator's list with a stop. `agent_standing_orders` stays withheld, so the page shows none of it. No new switch, and no change to a default. The inventory stays at 24 controls. |
| 2026-12-23 | The v1.9.0 gate: no switch was added or removed since v1.8.0. All 24 controls are carried forward for review with no change to defaults or retirement conditions, `agent` stays off, and `agent_standing_orders` stays withheld. |
| 2026-12-24 | `ADDIGY_PREVIEW` added (#1228), an environment setting, off by default, read in `app/mdm/addigy/connection.py`: whether an Addigy connection can be added, and whether Addigy is contacted at all ([addigy-preview.md](addigy-preview.md)). Off, every Addigy read stops, scheduled ones included, and what was collected stays. Not ruled: the gate of the release that carries it does, and it is expected to go when the preview ends. The inventory holds 25. |
| 2026-12-25 | The v1.9.1 gate: `ADDIGY_PREVIEW` is the one switch added since v1.9.0, and it is kept off for review. The other 24 controls are carried forward for review with no change to defaults or retirement conditions, `agent` stays off, and `agent_standing_orders` stays withheld. The inventory is 25 controls. |
