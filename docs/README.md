# The documents

Every file in `docs/`, in four classes. **Reference** is a contract, schema or vocabulary
something else is built against; a **design record** is how a decision was reached and
what it ruled; a **runbook** is for whoever is operating or connecting the thing; a
**plan** is what is not built yet, or never will be. The status column is each document's
own, quoted from its top — when it disagrees with the code, the code is right and the
document is a defect.

New here? Start with [`ARCHITECTURE.md`](ARCHITECTURE.md), which draws the whole path and
ends with a reading order through the rest.

## Reference

| Document | Status | What it holds |
| --- | --- | --- |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | map, 2026-09-18 (#562) | The whole data path in two figures, the scheduler, what a pull costs Jamf, the provider seam, the glossary. |
| [`BRANCHING.md`](BRANCHING.md) | v1, enforcement partial | How work enters `main`: release milestones and labels (§1.1), branch names, commit subjects, and the control register CI enforces. |
| [`addigy-preview.md`](addigy-preview.md) | preview, off by default (#1228) | What an Addigy connection reads, how it stays inside one organization, how its events are named, and what it does not do yet. |
| [`addigy-rehearsal.md`](addigy-rehearsal.md) | synthetic (#1228) | Rehearse four sweeps, Explain, remediation priority and a scoped CSV in ten minutes. |
| [`alerts.md`](alerts.md) | v0, 2026-09-04 (#101) | Latches the product holds open while something is true, and what closes them. |
| [`app-catalog.md`](app-catalog.md) | v0, 2026-08-22 (#67) | The tenant's distinct apps, first and last seen, and what Jamf says about each. |
| [`application-patch-plans.md`](application-patch-plans.md) | 2026-11-22 | Installed-app device scopes, saved Jamf patch plans, background investigation and auditor PDF exports. |
| [`baseline-rules.yml`](baseline-rules.yml) | catalogue v1, 2026-09-16 (#463) | The macOS baseline rule vocabulary the evidence report is printed from. Code reads this file. |
| [`attributes.md`](attributes.md) | #967 | Inventory field and extension attribute registry. |
| [`change-log.md`](change-log.md) | v0, 2026-08-22 (#61) | Which differences between two observations become change rows and events, at what level. |
| [`compliance-evidence.md`](compliance-evidence.md) | built, ruled 2026-09-16 (#219 R5) | The evidence artefact an auditor is handed, and what it may claim. |
| [`controls.yml`](controls.yml) | version 1 | `BRANCHING.md` §6 made machine-readable; the policy workflow runs from it. |
| [`feature-flags.md`](feature-flags.md) | verdicts ruled 2026-09-26 (#652) and 2026-09-27 (#692); the v1.1.0 gate ruled 2026-11-15 (#797) | Every switch the product carries, its kind and default, and the verdict each release gave it. |
| [`fleet-catalog.md`](fleet-catalog.md) | built, behind a flag that ships off, 2026-11-15 (#794) | Fleet's maintained-apps catalog as a second public list of Mac titles and latest versions: what is read from GitHub and kept, the licence it sits under, the daily check and what it can find. |
| [`data-sharing.md`](data-sharing.md) | settled | The community exchange: key scheme, consent model, wire contract, share log. |
| [`diagnosability.md`](diagnosability.md) | ruled, 2026-09-10 (#291) | The design language every new failure path is written in. Read before adding one. |
| [`ingest-scheduling.md`](ingest-scheduling.md) | implemented, 2026-08-22 (#27) | Collections, the minute tick, the claim, the rate floor — what is read and when. |
| [`independent-provider-review.md`](independent-provider-review.md) | required on `main`, 2026-12-28 | Which App publishes the status, which reviewers qualify and how to resolve a pending or failed check. |
| [`jamf-observations.md`](jamf-observations.md) | settled at v0 | What an observation is, how it is identified and hashed, how the ledger stores it. |
| [`jamf-patch-matching.md`](jamf-patch-matching.md) | v0, 2026-08-22 (#65); on the wire since 2026-09-04 (#311) | Which Jamf Patch title an app is, whether it is the latest, and what Jamf has seen. |
| [`network-security.md`](network-security.md) | reference, 2026-12-22 | What is encrypted and where, the TLS modes, reverse proxies, the request size cap, response headers and the Content-Security-Policy. |
| [`patch-policy.md`](patch-policy.md) | built, 2026-11-24 (#614) | Posture › Patch policy: the reference replays and the day-walk, the three sources of release dates (Public, Jamf, Fleet), and the terms each source was found under (R10). |
| [`posture-snapshot.md`](posture-snapshot.md) | implemented, 2026-08-29 (#102) | The nightly tape of fleet posture: 34 keys, their definitions, and the freeze on them. |
| [`runs.md`](runs.md) | implemented, 2026-08-23 (#31) | The run object: mutex, `jobID`, time window, heartbeat, reclaim, log. |
| [`splunk-event-shaping.md`](splunk-event-shaping.md) | built, since 2026-09-03 (#241) | The per-device snapshot and how Splunk expands it into per-section events. |
| [`splunk-wire-vocabulary.md`](splunk-wire-vocabulary.md) | frozen, 2026-09-01 (#188) | Every key that may appear on the wire, and the additive-only rule over them. |
| [`update-check.md`](update-check.md) | reference, 2026-12-22 (#819) | The daily update check, whole: the request, what LoonSec counts and never receives, the switches, and the other requests about new versions. |
| [`vulnerabilities.md`](vulnerabilities.md) | ruled; wire block built | The vulnerability contract: `assessment`, the corpus cut, the epoch, what is never computed here. |

## Design record

| Document | Status | What it records |
| --- | --- | --- |
| [`device-history.md`](device-history.md) | built, 2026-09-20 (#605) | Device timeline, six personal tenant-scoped values, retained assessments and AI summaries. |
| [`inventory-summaries.md`](inventory-summaries.md) | built (#594) | Opt-in compact inventory briefings, evidence, metering and SIEM delivery. |
| [`findings-recovery.md`](findings-recovery.md) | operator guide (#1276) | Recover a refused device filter without widening a report accidentally. |
| [`ai-layer.md`](ai-layer.md) | built 2026-09-05 (#319), plan beyond it | The AI test box as shipped, and the road it sits on. |
| [`ai-card-recovery.md`](ai-card-recovery.md) | operator guide (#1322) | Recover a draft after another administrator changed an AI card. |
| [`ai-threat-model.md`](ai-threat-model.md) | review of 2026-09-05, findings closed in #323 | The fleet as untrusted input: the attack surface, the principles, the tests that hold them. |
| [`auth-design.md`](auth-design.md) | implemented through Phase 6, re-checked 2026-09-16 | Accounts, sessions, audit log, and the seam OIDC drops into. |
| [`data-access-grain.md`](data-access-grain.md) | ruled, 2026-08-30 (#111) | Why row-level scoping is v-never and tenancy is the answer. Prose only. |
| [`spikes/attribute-breakdown-at-40k.md`](spikes/attribute-breakdown-at-40k.md) | finding, 2026-11-28 (#966) | Whether the ledger answers attribute and group counts inside a second at 40,000 Macs: yes for values, no for a group rule once the ledger has history. |
| [`spikes/macos-in-app-update.md`](spikes/macos-in-app-update.md) | finding, 2026-12-01 (#1074) | Whether Sparkle 2 can update the SwiftPM-built Mac app in place with the feed's EdDSA signature as the only authority: yes, with three settings and a pinned feed address; what a release must add, what is Kyle's to decide, and the six pieces. |
| [`spikes/apple-private-cloud-compute.md`](spikes/apple-private-cloud-compute.md) | finding, 2026-12-02 (#1028) | Whether any supported install can offer Apple Private Cloud Compute as a destination for Explain: no documented path, so deferred. The supported door is an entitled App Store app, and `fm serve` exposes availability and nothing else. |
| [`spikes/sidebar-within-window.md`](spikes/sidebar-within-window.md) | finding, 2026-12-02 (#1075) | Whether the desktop sidebar and its version footer can stay within the window while only the links scroll: yes in Chromium and in the Mac app's window, with a measured pinned stack, a sticky window-height sidebar and two scroller properties. The narrow drawer is unchanged. |
| [`spikes/agent-tool-calls.md`](spikes/agent-tool-calls.md) | finding, 2026-12-14, corrected 2026-12-15 (#1138) | Whether local models and Apple's on-device model can answer fleet questions by calling the MCP read tools over several steps: yes with a mid-size local model, no with a small one or Apple's; write the loop here rather than on Pydantic AI; measured P7 caps, what `checked_reply` does to an agent's answer, a gap in the Anthropic adapter since fixed by #1147, and the question set. The Anthropic route was not run. |

## Runbook

| Document | Status | What it is for |
| --- | --- | --- |
| [`ai-activity.md`](ai-activity.md) | implemented in development, 2026-11-23 (#872) | Reading service attribution, inference attempts and useful work, current queue health, coverage and refresh failures. |
| [`install.md`](install.md) | runbook, 2026-12-22 | The long form of the README's Quick start: settings, the Jamf Pro privileges, prebuilt images, an external PostgreSQL, upgrading, reading the build, accounts and roles. |
| [`jamf-webhooks.md`](jamf-webhooks.md) | built, 2026-09-12 (#406) | Pointing Jamf Pro's webhooks at this instance, and what each event costs. |
| [`macos-app.md`](macos-app.md) | built, 1.2.0 (2026-11-18) | LoonInspect as a signed macOS app with Postgres embedded: how it runs, where its data lives, how a release is notarized, how an update is taken, what it leaves out. |
| [`macos-jamf-deployment.md`](macos-jamf-deployment.md) | a description of `main` and its example files, not a validated procedure, 2026-12-21 | Deploying the Mac app with Jamf Pro: which Macs, the profile, the package, the policy and its two scripts, inventory, refusals and removal. Each step says whether it was run against stand-ins, is not walked on a managed Mac, or is not yet available. |
| [`mcp.md`](mcp.md) | implemented in development, default-off, 2026-11-22 | Connect Codex and Claude: organization consent, scoped credentials, local Mac pairing, hosted HTTPS, fleet tools and operating limits. |
| [`releases/v1.2.0.md`](releases/v1.2.0.md) | draft for the v1.2.0 tag | The v1.2.0 release notes: the previous different value in Device history, the re-read of the published requirements, what a draft release now reports, the update from v1.1.0 and the way back, the flag gate as ruled, and the walk. |
| [`releases/v1.1.0.md`](releases/v1.1.0.md) | published as v1.1.0 | The v1.1.0 release notes, which become the GitHub release's body: what is new since v1.0.0, how the container and the Mac app are updated, the flag verdicts, the way back. |
| [`releases/README.md`](releases/README.md) | convention, 2026-11-18 (#811) | How a release's notes file is laid out: the header the draft leaves out, the body it copies, and the `*(filled in at the tag)*` marker the draft run lists and the publication check refuses. |
| [`operations.md`](operations.md) | runbook, revised 2026-09-16 | Backup, restore, upgrade, rollback — every command run before it was written down. |
| [`splunk-setup.md`](splunk-setup.md) | runbook, revised 2026-09-16 | Sending events to Splunk: HEC, tokens, sourcetypes, what a dead letter means. |
| [`splunk-stand-in.md`](splunk-stand-in.md) | developer tool, 2026-12-24 | Trying a Splunk destination with no Splunk: a small program that checks the token, answers as HEC does, keeps what arrives and fails on request. |
| [`troubleshooting.md`](troubleshooting.md) | ruled, 2026-09-10 (#290) | The step-throughs, written with only what a fresh operator has. |
| [`settings-recovery.md`](settings-recovery.md) | operator guide (#1359) | Recover an edit and verify Jamf section and re-emit destination lists. |

## Plan

| Document | Status | What it says |
| --- | --- | --- |
| [`vulnerability-service-v2.md`](vulnerability-service-v2.md) | built default-off (#621, #622); submissions built, off at v2.0.0 (#623, #692); gate #624 not run (#657, #697) | Contribute-or-pay access, retained tenant corpora, explicit submissions, ownership and release gates. |
| [`mobile-devices.md`](mobile-devices.md) | scope ruled, 2026-09-01 | v0 is computers only; what mobile would add, and where the boundary is drawn. |
| [`v-never.md`](v-never.md) | standing | Capabilities this product will not grow, with the reason attached. |

`README.md` — this index — is the only file in `docs/` not listed above.
`backend/tests/test_docs_index.py` fails if a document is added without a line here, or if
a line here points at a file that does not exist.

The [tenant corpus scale record](vulnerability-scale-validation.md) documents the synthetic
#621 measurements, reproduction commands and remaining production-validation limits.
