# LoonInspect Branching Strategy

**Status:** v1, enforcement partial (2026-09-18) · **Owner:** @kylepazandak · **Applies to:** `LoonSecIO/LoonInspect`

This document defines how work enters `main`. It is written to be read by three
audiences: contributors deciding how to start a piece of work, reviewers deciding
whether a pull request is admissible, and the automation that will eventually
enforce both. Every rule is therefore stated as a numbered **control** with an
explicit validation method, so it can be lifted into a PR check without
reinterpretation.

Controls marked `proposed` are agreed policy but not yet mechanically enforced. Some
are enforced today: the `Policy` job (`.github/scripts/check_policy.py`, reading
`docs/controls.yml`) checks the branch and title grammar, the PR body check fails a
body without its Validation section or its `posture_snapshot` line, and the merge
gate is the ruleset. Which control is which is recorded in
[Enforcement roadmap](#enforcement-roadmap); read that section as the current state,
not this paragraph.

---

## 1. The model

**Trunk-based development with short-lived branches.** `main` is the single
long-lived branch and is always releasable. There is no `develop`, no
`release/*`, and no long-running integration branch.

The organising rule, from which most controls follow:

> **One unit of work = one branch = one pull request = one squashed commit on `main`.**

A branch exists to carry exactly one pull request to `main` and is deleted when
that pull request merges. If follow-on work is needed, it gets a new branch.

**Why this shape.** LoonInspect has one deploy target, a small number of
concurrent contributors, and a high proportion of agent-assisted changes.
Agent sessions are cheap to start in parallel but are poor at reasoning about
which parts of a long-lived branch have already shipped. Branches that outlive a
single pull request are the primary source of that ambiguity, so the strategy
optimises for making each branch's state unambiguous and short-lived rather than
for elaborate integration topology.

### 1.1 Release planning: milestones, labels, and tags

GitHub milestones name intended releases, such as `v2.0.0`. Assign each scoped
implementation issue to its intended milestone; larger workstreams can have a tracking
issue linking their smaller implementation issues. A milestone is a scope target, not
a release date, a branch, or permission to implement an unresolved design. Close it
when its required work is complete or explicitly deferred and the release is published.

Labels describe the kind or planning status of work. **`future` means “Planned,
unscheduled. Don't build yet; preserve the path to implementation.”** It names an
intention, not a delivery commitment. Consider the documented constraints when editing
related code, without adding speculative abstractions. The label was renamed from `v5`
on 2026-09-20; old issue comments using `v5` mean this same deferred status, never a
version-five release. When work is explicitly selected for implementation, remove
`future`, record its bounded scope, and assign the release milestone. For a broad design
record such as #303, create a scoped implementation issue rather than treating every
idea in the record as committed work.

Legacy `v0`, `post-v0`, and `v1` labels describe earlier planning phases; they do not
assign a release. Use milestones for that. Historical document and schema version
numbers likewise do not identify product releases.

**Tags identify shipped code.** A release is cut from a draft, because this repository's
releases are immutable: once published, a release takes no more files. With the tested
commit at `main`'s head, run `macOS release` from `main` with the version
(`gh workflow run "macOS release" --ref main -f tag=vMAJOR.MINOR.PATCH`). It builds and
notarizes the Mac app from that commit and makes a draft release for the tag, holding the
disk image ([`macos/README.md`](../macos/README.md#github-actions)). Then publish the
draft, with validation and known limitations; publishing creates the
`vMAJOR.MINOR.PATCH` tag at that commit. Publishing it copies the images `main` built for
that commit to `ghcr.io/loonsecio/looninspect` and `looninspect-db` under the tag, never as
`latest` (`.github/workflows/release.yml`, #655), and a prerelease's the same way. `main`
builds images only for a commit that changes what an image is made from (`Dockerfile`,
`backend/`, `frontend/`, `ops/postgres/`), so when the release commit changed none of those,
run `Publish images` from `main` before publishing; it does nothing for a commit whose
images exist. The draft run ends by saying what the draft still owes: each line of its notes
still marked `*(filled in at the tag)*` (it writes the commit on the `Release commit:` line
itself), and whether a `Publish images` run for that commit has succeeded.
Do not create a future release tag for planning or move a published tag.
Only the repository admin role can create, move or delete a `v*` tag (the `release-tags`
ruleset, §8.1), because the role that pushes images trusts a workflow run on one (#672).
`v1.0.0` is the first stable release. Runtime date-plus-SHA build stamps identify the
image and its source; they are not release assignments. The current update checker
compares the build's release by number (or, asking a GitHub-shaped provider, its commit's ancestry)
against the latest published stable release (#819), not against the
build date or every merge to `main`.

Milestones do not change the trunk-based model. Work for v2 enters `main` through
small, independently releasable changes; unfinished behavior must remain inaccessible
and inactive, and migrations must still be safe for every release containing them.
A feature flag does not make a breaking schema change safe. There is no standing v2
branch or maintenance branch. If a release needs a different branching approach,
record a maintainer ruling under §9 first.

**Migrations expand in one release and contract in the next** (#655). A migration may add
to the schema but not drop or rename a table or column the previous release reads: take it
out of the models in release N and drop it in N+1. CI holds every migration added since the
newest `vMAJOR.MINOR.PATCH` tag to that tag's models (`.github/scripts/check_migration_contract.py`);
type, nullability and default changes are for review. **The schema also records which releases
can read it** (#672): one of the migrations since that tag declares `MIN_READABLE_RELEASE = "<the
tag>"`, which its `upgrade()` writes to `schema_release` and its `downgrade()` puts back
(`3b88d4b09c50`'s docstring has the statement), and CI refuses a stamp below the tag. A migration
that has to drop or rename what the tag reads declares a later release, with a `# release-note:`
saying that the step back is a restore; CI refuses the later release without one. An image knows its own release from `RELEASE` in
`backend/app/core/version.py`: the pull request that prepares a release sets it, and `release.yml`
tags no image whose tag disagrees. An image that finds a revision it does not carry starts
without migrating when its `RELEASE` is at or above the stamp, and refuses with a sentence naming
both when it is below, so from v1.1.0 on one step back is an image swap with no
`alembic downgrade` ([`operations.md`](operations.md) §5). A migration that needs a maintenance
window or free disk says so in a `# release-note:` line, and `.github/workflows/release.yml` puts
those in a published release's upgrade notes.

Bug fixes can ship as `v1.0.x` without waiting for the v2 milestone. Compatible user-facing
features use a minor release such as `v1.1.0`; milestone membership does not determine
whether a change is a patch. Review the whole candidate commit, including already-merged
work, before tagging it: a milestone is not a filter that removes other changes from
`main`. Keep changes safe to ship incrementally instead of merging incomplete work
and assuming a later patch release can omit it.

**Every release runs a feature-flag gate** (ruled 2026-09-25). A flag is a switch that
turns a feature area or a preview on or off: an environment setting with a boolean
default in `backend/app/core/config.py`, or a registry key under Settings › Feature
Flags. Before a release is tagged, every flag gets one of three verdicts, recorded in
the release notes and in `docs/feature-flags.md`: **promote** (the default flips on and
the flag is scheduled for removal), **keep** (with the reason it stays and the release
it is expected to die in), or **delete** (the code path behind it goes with it). Flags
exist to land unfinished work safely, not to ship two products, so their number is
meant to fall across releases. A hazard knob such as `SECURE_COOKIES` and a deployment
switch such as `SCHEDULER_ENABLED` are configuration, not flags: the gate lists them so
the inventory is complete, and their verdict is always keep. The first gate ruled was the
v2.0.0 one, #652; the first run at a tag is v1.1.0's, which carries those verdicts forward.

**Every release re-reads the published requirements** (#809), the way it rules every flag.
A patching rule can start from an entry of the catalogue in
`backend/app/mdm/patch/policy_presets.py`, whose numbers were read from the publisher's own
text on the day its `verified_on` records. Before a release is tagged, every entry is read
again as [`jamf-patch-matching.md`](jamf-patch-matching.md) §8c sets out, its `verified_on`
moves to that day, and the release notes say which entries were re-read and when. CI holds
it in the backend job (`.github/scripts/check_requirement_rereads.py`, with the migration
contract's tag lookup): a pull request that sets `RELEASE` past the newest
`vMAJOR.MINOR.PATCH` tag fails while an entry was read on or before the day of that tag's
commit, or on a day still to come, and any other pull request passes. A maintainer may rule
that a release ships without the re-read: the ruling is a paragraph of the release's notes
beginning **Requirement re-read skipped by ruling**, saying which reading the release ships, and
CI then passes those entries with a warning each (a day still to come stays refused). v1.6.1
was the first, ruled 2026-12-12.

The [v2.0.0 milestone](https://github.com/LoonSecIO/LoonInspect/milestone/1) tracks
contribute-or-pay vulnerability access, bounded MFA, supported external PostgreSQL,
and the update lifecycle. Scrubber #617 and #618 are independent v1.x work, not v2
release requirements. The GitHub milestone's assigned issues are the live scope;
its description alone does not assign or complete any work.

## 2. Branch naming

All branch names are lowercase and match:

```
^(inspect-[0-9]{4}|fix|chore|docs|spike)/[a-z0-9]+(-[a-z0-9]+)*$
```

| Prefix | Use for | Example |
| --- | --- | --- |
| `inspect-NNNN/` | Tracked work, where NNNN is a GitHub issue number | `inspect-0012/device-table-pagination` |
| `fix/` | Untracked defect repair | `fix/jamf-patch-sort-crash` |
| `chore/` | Dependencies, tooling, config, CI | `chore/bump-fastapi` |
| `docs/` | Documentation only | `docs/branching-strategy` |
| `spike/` | Time-boxed exploration, never merged | `spike/okta-scim-feasibility` |

Lowercase is mandatory, not cosmetic: it makes the name a case-insensitively
safe key on the macOS and Linux filesystems both used here, and it removes the
class of near-miss typos that case-mixed names invite. The slug is
kebab-case, describes the outcome rather than the activity, and is short enough
to read in a branch picker.

Claude Code sessions also mint `claude/*` branches outside this pattern; they
are accepted as agent working branches and carry the same expectation as every
other branch — deleted once their pull request merges.

**Ticket numbers come from GitHub Issues and are never assigned by hand.** The
`NNNN` in an `inspect-NNNN/` branch is the issue's number, zero-padded to four
digits. Padding is what makes branches sort correctly in a listing; it is not
decoration, and an unpadded number fails BR-01.

Hand-assigned numbers are the specific failure this replaces. Picking the next
number by eye is how `INSPECT-0005` came to carry four pull requests — minting a
number by inspection is harder than reusing one you can already see. It is worse
still for agent sessions, which cannot observe what a parallel session has
claimed and will confidently choose a number already in use. `gh issue create`
returns a number atomically and settles the question.

Two consequences worth expecting. GitHub draws issues and pull requests from a
single counter, so issue numbers skip wherever a pull request took one; gaps are
harmless, since the property required is uniqueness, not contiguity. And numbers
below the counter's value at adoption do not correspond to issues at all — see
§10.

`spike/` branches are exempt from the pull request controls in §6.3 because their
code is never merged. They are time-boxed and terminate through the conversion
workflow in §3.1, which is where their actual output — a written finding —
reaches `main`.

## 3. Branch lifecycle

1. **Cut** from the current `origin/main`. Never from another feature branch.
2. **Work**, committing freely — intermediate commit quality is not policed,
   because the merge squashes them.
3. **Open a pull request** against `main`. Draft is fine and encouraged early.
4. **Merge** by squash, once required checks pass and the branch is current.
5. **Delete** the branch on both the remote and every local clone and worktree.

A branch that has reached step 4 is terminal. It is never checked out again,
never reopened, and never carries a second pull request. This is control BR-05
and it is the single most important rule in this document: reusing a merged
branch is what makes "what is actually on `main`?" unanswerable without reading
the full commit graph.

**Size and duration.** A branch should reach step 4 within about two working
days and change fewer than ~400 lines excluding generated files. These are
advisory thresholds, not hard limits — they exist to prompt the question "should
this be two branches?" rather than to block work. Exceeding them is a signal to
split, not a violation to appeal.

### 3.1 Spike lifecycle and conversion

A spike's deliverable is a written finding, not a diff. The time-box exists to
force that finding out of the branch and into `main` while it is still fresh; it
is not a mechanism for cleaning up stale branches. A spike that is still
genuinely under investigation is renewed, not killed. What it may not do is
drift silently — the failure this guards against is not an old branch, it is a
spike that answered its question weeks ago and whose answer was deleted along
with the checkout.

**Open.** The first commit on a `spike/` branch creates
`docs/spikes/<slug>.md`, where `<slug>` matches the branch's slug, containing at
minimum:

```markdown
---
question: Can we drive SCIM provisioning through Okta's API?
owner: kylepazandak
opened: 2026-08-18
review-date: 2026-08-28
---
```

This file is the export vehicle. It starts as a stub and becomes the findings
document.

**Renew.** At the review date the spike is renewed or terminated. Renewal is
unlimited and requires no approval, but it is never silent: append a dated entry
recording what has been learned so far and set a new `review-date`. A long
investigation stays legitimate; an abandoned one becomes visible.

**Terminate.** Three outcomes, one exit path. In every case the findings
document merges to `main` through a `docs/` branch and the spike branch is then
deleted.

| Outcome | Meaning | Successor |
| --- | --- | --- |
| Abandoned | The answer was no, or the approach is not viable | None |
| Implementation | The answer was yes and the work is worth doing | An `inspect-NNNN/` branch |
| Documentation | The finding itself is the deliverable — an ADR, a comparison | None |

An abandoned spike is still written up. A negative result is the outcome most
worth recording, because an unrecorded one gets re-investigated from scratch.

**A spike branch is never renamed or retargeted into an `inspect-NNNN/`
branch.** This is the load-bearing rule of the workflow. A spike moves quickly
precisely because nothing held it to the quality bar the other branch types
promise; retargeting it merges code that never paid that cost, under a label
asserting it did. Conversion transfers the knowledge, not the commits — the
implementation branch is cut fresh from `origin/main` and treats the spike as
reference material to read and deliberately re-derive.

### 3.2 Security findings as an input to branching

Continuous dynamic testing is designed to run against a dev instance that tracks
`main`, not against branches or pull requests — no such instance exists yet (SF-01,
§6.7), so today the circuit below is run by hand. The scanner is therefore downstream of
everything else in this document: it observes what has already merged, and its
findings return as new branches. It gates nothing, and no pull request waits on
it.

This is the direction of flow:

```
main ──▶ dev instance ──▶ continuous DAST ──▶ finding
 ▲                                              │
 └──────── fix/ or inspect-NNNN/ branch ◀───────┘
```

**Why squash and linear history pay off here.** Because every merge to `main` is
a single commit (MG-01) on a linear history (MG-02), and the dev instance tracks
`main`, each finding is attributable to exactly one commit by bisection. On a
branchy history with merge commits, a finding that appears between two scans
implicates every commit in the merged range. This is the concrete reason for
those two controls, not a stylistic preference.

**Traceability.** A finding is closed by a full circuit, and each hop must be
recoverable from the one before it:

```
finding ID → branch → squashed commit on main → redeploy → rescan → closed
```

The branch remediating a finding names the finding ID in its pull request
description, and the finding is not closed on merge — it is closed when a rescan
of the redeployed dev instance no longer reports it. Merging is a claim; the
rescan is the evidence.

**The dev instance is a live target.** It is continuously attacked by the
scanner and is exposed to whatever the scanner reaches. It therefore holds no
production data, no live MDM tenant credentials, and no real `ENCRYPTION_KEY` —
only seeded fixtures and disposable secrets. LoonInspect stores encrypted MDM
connection credentials, so an instance carrying real ones would turn the
security testing practice into the largest exposure in the system.

## 4. Working with agent sessions

Concurrent Claude Code sessions must not share a working copy. Each session gets
a dedicated git worktree on its own branch:

```bash
git worktree add ../LoonInspect-0006 -b inspect-0006/device-pagination origin/main
```

Worktrees share one `.git` directory but have independent checkouts, so two
sessions can build, run, and edit simultaneously without colliding.

Three things do **not** come along with a worktree, because they are gitignored,
and each session needs its own:

- `.env` — copy from the primary checkout and adjust; give it `UPDATE_CHECK=false`, as no session's stack is an install (#821).
- **A distinct compose project name and database volume.** The database is a
  container now, not a file, so two worktrees running `docker compose up` from
  the same project name attach to the same volume — producing migration and
  fixture interference that is very hard to attribute. Set `COMPOSE_PROJECT_NAME`
  in the worktree's `.env` (it namespaces the volumes as well as the containers).
- **A distinct backend port.** The default 8001 is baked into
  `.claude/launch.json` and the permission allowlist; a second session on 8001
  fails at bind, usually silently from the agent's perspective.

Remove the worktree when the branch merges:

```bash
git worktree remove ../LoonInspect-0006
```

## 5. Merge mechanics

- **Squash merge only.** Merge commits and rebase-merge are disabled at the
  repository level. One issue produces one commit on `main`.
- **The squash commit subject is the pull request title**, so the title carries
  the issue reference and is written as a real commit subject
  (`INSPECT-0012: paginate the device table`), not as a chat message.
- **Linear history.** `main` never contains a merge commit.
- **Up to date before merge.** The branch must include current `main` before it
  can merge, so required checks are evaluated against the tree that will exist
  after the merge rather than a stale one.

---

## 6. Control register

Each control has a stable identifier, a normative statement, an enforcement
point, and a severity. Identifiers are permanent: a retired control keeps its
ID and is marked `retired` rather than being reused or renumbered.

**Enforcement points**

| Value | Meaning |
| --- | --- |
| `ruleset` | GitHub branch ruleset on `main` |
| `repo-setting` | Repository configuration |
| `ci` | Automated check on `pull_request` |
| `review` | Human judgement; not automatable |
| `scheduled` | Recurring job over `origin`, independent of any pull request |

**Severity** — `block` prevents merge · `warn` annotates the PR · `manual`
records a reviewer decision.

**Status** — `proposed` is agreed but not yet implemented · `active` is
mechanically enforced today · `blocked` is agreed and implemented, but prevented
from taking effect by something outside the repository · `retired` keeps its ID
and is never reused.

### 6.1 Branch controls

| ID | Control | Enforcement | Severity | Status |
| --- | --- | --- | --- | --- |
| BR-01 | Branch name matches the canonical pattern in §2 | `ci` | block | active — the `Policy` check (§7); `dependabot/` branches exempt, ruled 2026-09-10 |
| BR-02 | Pull request base is `main` | `ci` | block | active — the `Policy` check |
| BR-03 | Branch is merged within 5 calendar days of its first commit | `ci` | warn | active — the `Policy` check annotates |
| BR-04 | Head branch is deleted automatically on merge | `repo-setting` | block | active |
| BR-05 | A branch name that has previously merged is never reused | `ci` | block | active — the `Policy` check |
| BR-06 | `main` accepts no direct pushes; all changes arrive by pull request | `ruleset` | block | active |
| BR-07 | `main` cannot be force-pushed or deleted | `ruleset` | block | active |
| BR-08 | An `inspect-NNNN/` branch's number is an open GitHub issue, zero-padded to four digits | `ci` | block | proposed |

### 6.2 Commit and content controls

| ID | Control | Enforcement | Severity | Status |
| --- | --- | --- | --- | --- |
| CM-01 | Pull request title matches the squash-subject format in §5 | `ci` | block | active — the `Policy` check; `dependabot/` branches exempt, ruled 2026-09-10 |
| CM-02 | No branch contains consecutive commits with identical subjects | `ci` | warn | active — the `Policy` check annotates |
| CM-03 | No secret material or local state is committed (`.env`, `*.db`, keys, tokens) | `ci` | block | active — content: detection (TruffleHog) and prevention (push protection, since 2026-09-05), see §8.3; paths: the `Policy` check |
| CM-04 | Diff excludes editor and OS artefacts (`.idea/`, `.vscode/`, `.DS_Store`) | `ci` | block | active — the `Policy` check |
| CM-05 | `README.md` makes no claim the codebase does not back | `ci` | block | active — see §7 |

### 6.3 Pull request controls

| ID | Control | Enforcement | Severity | Status |
| --- | --- | --- | --- | --- |
| PR-01 | Changed lines, excluding lockfiles and generated output, are under 400 | `ci` | warn | active — the `Policy` check annotates; `package-lock.json`, `*.lock` and `backend/migrations/versions/*` excluded |
| PR-02 | Body follows `.github/PULL_REQUEST_TEMPLATE.md`: a filled-in Validation section and the `posture_snapshot:` line are checked; Scope and Risk are read in review | `ci` | block | active — the `PR body` check runs on every pull request; it gates once the ruleset is re-applied with its context (§8.1) |
| PR-03 | Agent-assisted pull requests carry the `agent-authored` label | `ci` | block | proposed |
| PR-04 | Frontend typechecks and lints clean | `ci` | block | active |
| PR-05 | Backend test suite passes | `ci` | block | active |
| PR-06 | Schema changes ship with an Alembic migration | `ci` | warn | proposed |
| PR-07 | Every required status check passes before merge is available | `ruleset` | block | active |
| PR-08 | Agent-authored changes are read in full by a human before merge | `review` | manual | proposed |
| PR-09 | An `inspect-NNNN/` pull request body closes its issue with `Closes #NNNN` | `ci` | block | proposed |
| PR-10 | No migration since the last release drops or renames a table or column that release reads | `ci` | block | active — the backend job's `Migration contract` step (§1.1, #671) |
| PR-11 | A pull request from a fork that changes a listed path is approved at its head commit by the repository owner | `ci` | block | active — the `Outside review` check reports on every pull request; it gates once its context joins the ruleset (§8.1) |

PR-08 has no automated form and is deliberately listed anyway. Recording it as a
control means its absence is a known gap rather than an oversight, and it
becomes enforceable as a required approval once a second maintainer exists.
Since 2026-09-07 the pull request template's last checkbox is where the read is
recorded: an agent session leaves it unticked, and the human who reads the diff
ticks it before merge.

PR-11 is a review aid for outside contributions, and it is where that read is recorded
for a pull request from a fork. Such a pull request may change anything. What PR-11 adds
is that the files a maintainer reads line by line whoever wrote them are named on the
pull request, and the owner's approval is held against the exact commit that was read.
The list is the control's `paths` in [`controls.yml`](controls.yml), by group; §7 says
how it is read.

### 6.4 Merge controls

| ID | Control | Enforcement | Severity | Status |
| --- | --- | --- | --- | --- |
| MG-01 | Squash is the only permitted merge method | `repo-setting` | block | active |
| MG-02 | `main` maintains linear history | `ruleset` | block | active |
| MG-03 | Branch is up to date with `main` before merge | `ruleset` | block | active |

### 6.5 Agent isolation controls

| ID | Control | Enforcement | Severity | Status |
| --- | --- | --- | --- | --- |
| AG-01 | Concurrent agent sessions use separate worktrees on separate branches | `review` | manual | proposed |
| AG-02 | Each worktree has its own `.env`, compose project name, and backend port | `review` | manual | proposed |
| AG-03 | No agent session commits directly to `main` | `ruleset` | block | active |

---

### 6.6 Spike controls

| ID | Control | Enforcement | Severity | Status |
| --- | --- | --- | --- | --- |
| SP-01 | A `spike/` branch's first commit creates `docs/spikes/<slug>.md` with question, owner, and review date | `ci` | block | proposed |
| SP-02 | A `spike/` branch past its review date is renewed or terminated | `scheduled` | warn | proposed |
| SP-03 | A spike terminates only after its findings document merges to `main` | `review` | manual | proposed |
| SP-04 | No branch of any other type is cut from a `spike/` branch | `ci` | block | proposed |
| SP-05 | Renewal is recorded in the findings document with a date and what was learned | `review` | manual | proposed |

SP-04 is the mechanical half of the no-retargeting rule in §3.1; SP-03 and SP-05
are its judgement-dependent half and are listed as `manual` rather than omitted.

---

### 6.7 Security feedback controls

| ID | Control | Enforcement | Severity | Status |
| --- | --- | --- | --- | --- |
| SF-01 | A merge to `main` deploys to the dev instance with no manual step | `ci` | block | proposed |
| SF-02 | A branch remediating a finding closes the issue that records it | `ci` | block | proposed |
| SF-03 | Reported findings are filed as `security`-labelled issues and triaged within 5 days | `scheduled` | warn | proposed |
| SF-04 | A finding is closed only after a rescan of the redeployed dev instance | `review` | manual | proposed |
| SF-05 | The dev instance holds no production data, live MDM credentials, or real encryption key | `review` | manual | proposed |
| SF-06 | Security-domain changes carry the `security` label regardless of branch prefix | `ci` | warn | proposed |

SF-06 is why security work has no branch prefix of its own. A finding fix is
genuinely a `fix/`, and a hardening change is genuinely a `chore/`; the domain is
a label so it composes across all branch types and stays queryable.

SF-05 is `manual` because it is a property of the environment rather than the
repository, and nothing in a pull request can observe it. It is the highest
consequence control in this document.

**SF-01 is blocked on infrastructure.** As of 2026-08-18 there is no deploy
target. The choice between AWS and a self-hosted QNAP is open and expected
around October 2026. Until one exists the circuit in §3.2 is run by hand —
redeploy, rescan, close — which is slower but not weaker. SF-01 automates the
redeploy step; it is not a precondition for the loop, and the rest of §6.7
should not wait on it.

The deployment target is a decision with real trade-offs and no code output,
which makes it a `spike/` by §3.1 rather than an issue. The material difference
is exposure, not cost: an AWS target can be isolated in its own VPC, whereas a
QNAP sits on a network with other hosts on it, and SF-05 becomes materially
harder to satisfy when the continuously-attacked instance shares a LAN with
unrelated data. That trade-off is the question the spike should answer.

---

## 7. Validation specifications

Concrete checks for the automatable controls, expressed against the GitHub
Actions `pull_request` context. These are the definitions to implement; they are
kept separate from the register above so the register stays readable.

**The policy workflow reads these from the register, not from this prose.** Since
2026-09-10 (#19) the machine-readable register is [`controls.yml`](controls.yml) — every
control's id, severity, enforcement point and status, and for the nine the `Policy` job
runs (BR-01, BR-02, BR-03, BR-05, CM-01, CM-02, CM-03's path half, CM-04, PR-01) the
pattern, limit or path list it runs from. `.github/scripts/check_policy.py` is the hands:
it carries no definition of its own, and its self-test fails when a `policy-workflow`
control in the manifest has no implementation or an implementation has no entry — so the
workflow and the document cannot drift, which is what §8 asked for. `block` controls fail
the job; `warn` controls annotate. One exemption, ruled 2026-09-10: `dependabot/` branches
skip BR-01 and CM-01 — the bot names its branches and titles, and nothing else is ours to
waive. The `Policy` context is in `main.json` and gates once `apply-repo-config.sh` is next
run (§8.1).

**BR-01** — branch name

```bash
grep -Eq '^(inspect-[0-9]{4}|fix|chore|docs|spike)/[a-z0-9]+(-[a-z0-9]+)*$' <<<"$HEAD_REF"
```

**BR-02** — base branch

```
github.event.pull_request.base.ref == 'main'
```

**BR-03** — branch age

```bash
first=$(git log --reverse --format=%ct "origin/main..$HEAD_REF" | head -1)
(( ( $(date +%s) - first ) / 86400 <= 5 ))
```

**BR-04** — auto-delete enabled

```bash
gh api repos/LoonSecIO/LoonInspect --jq '.delete_branch_on_merge == true'
```

**BR-05** — no reuse of a merged branch name

```bash
test "$(gh pr list --state merged --search "head:$HEAD_REF" --json number --jq 'length')" -eq 0
```

**CM-01** — squash subject format

```bash
grep -Eq '^(INSPECT-[0-9]{4}|fix|chore|docs): .{10,60}$' <<<"$PR_TITLE"
```

**CM-02** — no consecutive duplicate subjects

```bash
test -z "$(git log --format=%s "origin/main..$HEAD_REF" | uniq -d)"
```

**CM-03 / CM-04** — forbidden paths in the diff

```bash
git diff --name-only origin/main... \
  | grep -Eq '(^|/)\.env$|\.db$|(^|/)\.idea/|(^|/)\.vscode/|\.DS_Store$' && exit 1
```

CM-03 additionally requires a secret scanner over the diff content; path
exclusion alone does not satisfy it. GitHub's push protection covers part of
this and should be enabled as the first increment.

**PR-01** — diff size

```
github.event.pull_request.additions + .deletions, minus paths matching
package-lock.json, *.lock, migrations/versions/*
```

**PR-02** — body carries a filled-in Validation section and the measurement line

```bash
gh pr view "$PR" --json body --jq .body | .github/scripts/check-pr-body.sh
```

The `PR body` job in `.github/workflows/pr-body.yml` runs the same script on the body
from the `pull_request` event — on `edited` as well as `opened` and `synchronize`, so an
author can fix a description without pushing. It reads nothing else: Scope and Risk stay
with the reviewer, and the key list stays with `tests/test_posture_registry.py`.

**BR-08** — branch number is a real open issue

```bash
n=$(sed -E 's|^inspect-0*([0-9]+)/.*|\1|' <<<"$HEAD_REF")
test "$(gh issue view "$n" --json state --jq .state)" = OPEN
```

**PR-09** — pull request closes its issue

```bash
n=$(sed -E 's|^inspect-0*([0-9]+)/.*|\1|' <<<"$HEAD_REF")
gh pr view "$PR" --json body --jq .body | grep -Eq "(Closes|Fixes|Resolves) #$n\b"
```

**PR-03** — agent label

```bash
gh pr view "$PR" --json labels --jq '.labels[].name' | grep -qx 'agent-authored'
```

**PR-04 / PR-05** — build and test

```bash
cd frontend && npx tsc --noEmit && npx eslint .
cd backend  && uv run --frozen pytest
```

**PR-06** — migration accompanies schema change

```bash
# if any file under backend/app/models changed, require a new file under
# backend/migrations/versions in the same diff
```

**PR-10** — no migration contracts what the last release reads

```bash
.github/scripts/check_migration_contract.py   # the backend job's `Migration contract` step; needs the release tags
```

**PR-11** — a pull request from a fork that changes a listed path

```bash
GITHUB_EVENT_PATH=… GH_TOKEN=… .github/scripts/check_outside_review.py
```

The `Outside review` job in `.github/workflows/outside-review.yml` runs it once for every
pull request into `main`, on `pull_request_target`. On that trigger the job runs `main`'s
copy of the workflow, the script and the list. So the list a pull request is held to is
the one already agreed, and a change to the list takes effect when it merges. The
trigger's price is one rule: nothing from the pull request is checked out or run. The job
checks out `main`, reads the pull request through GitHub's API with a token that cannot
write, and names no secret. `backend/tests/test_outside_review.py` holds the workflow file
to that, and allows the trigger to no other workflow.

Running `main`'s copy also means no pull request can mend this check for itself. A pull
request from this repository therefore passes before the register is opened, so a register
the script cannot read holds back outside pull requests only. If the check ever fails for
pull requests from this repository, the way out is the ruleset: take its context out,
merge the repair, put the context back.

A review aid for outside contributions: a list of where to look, not a judgement of the
change. The script reads one pull request and answers in one of five ways.

| The pull request | The check |
| --- | --- |
| Its head branch is in this repository | passes, and reads nothing else |
| From a fork, changing no listed path | passes |
| From a fork, changing a listed path | fails and names the files, until an account in the register's `approvers` has approved the head commit and the check has run again |
| From a fork, and its files or reviews could not be read | fails, and says what could not be read |
| No longer the pull request the run was started for | fails, and says what moved |

The control is `block`, and the script has no advisory mode: a register entry with any
other severity is one it refuses to read.

- **Outside** means the head branch lives in another repository. It is where the branch
  is, not who pushed last: a maintainer's push to a contributor's branch leaves the pull
  request outside. Dependabot's branches are in this repository and are not read.
- **The owner's own fork** is outside too, and GitHub lets nobody approve their own pull
  request. So a listed change opened from a fork by the only account in `approvers` cannot
  pass; the check says so in place of asking for an approval, and names the route: open
  it from a branch in this repository.
- **The list** is the control's `paths` in `controls.yml`: `patterns` (regular expressions
  over the path), `files` (exact paths) and `absent` (patterns for files this repository
  does not have, where one arriving is the event, such as an `.npmrc`, or the file a tool
  reads in place of a listed one, such as `npm-shrinkwrap.json`). A path is read against
  the groups in the register's order, and the first that lists it names it. The first
  group is any name with a control character in it, so no other line is ever read against
  a name with a line break. A deleted file counts by its path. A moved or copied file is
  read under both names and shown with the group of each, the path it came from first.
  `backend/tests/test_outside_review.py` holds every line to the tree, so a rename that
  would leave a line listing nothing fails the pull request that makes it.
- **Where the list stops.** A whole folder is listed where the folder is the boundary:
  `.github/`, `.githooks/`, `macos/`, `ops/`, `backend/migrations/`, any `scripts/`
  folder, and the server, `backend/app/`. The server is listed by folder because which of
  its modules decide who may call, hold a credential or open a connection outward is not
  something a list of names keeps up with; a folder added beside a module is listed with
  it, and Python imports such a folder in the module's place. The backend's tests are not
  listed as a folder. Three kinds of test file are: `conftest.py`, a test that reads
  `.github` (the suite fails when one is added and not listed), and a test whose path says
  it is of sign-in, permissions, secrets or outbound connections. Agent files are listed
  for five agents by name (Claude Code, Codex, Gemini, Antigravity, Cursor), and another
  agent's files are not listed until a line names them. The frontend's source and the
  documents under `docs/` are not listed as folders; a file in them is listed when another
  line names it, as `docs/controls.yml` is.
- **The approval** is an approving review by an account the register names, by login and
  by account id. GitHub records the commit a review was given on, and the check compares
  that commit with the head, so an approval never carries over to a later push. An
  approval GitHub gives no commit for stands for none.
- **The check runs again by hand.** The result is of the moment the check ran. The
  trigger that runs `main`'s copy, `pull_request_target`, has no event for a review being
  given, changed or dismissed, so nothing starts this check then. After approving, the
  maintainer runs it again, and its message gives the command. The same holds the other way: an approval withdrawn on the
  same commit, by dismissing it or by asking for changes, leaves a passed check passed
  until it is run again, and then it fails. The passing run says so in a notice. This is
  to be weighed before the context joins the ruleset (§8.1): until then nothing waits on
  the result, and after it a withdrawn approval needs the re-run to count.
- **What could not be read** fails the check, and that covers more than a refused request:
  a changed file listed without a name, twice, or with a kind of change GitHub does not
  use; a renamed or copied file without the name it had; a list shorter than GitHub's
  count, or a count that changed during the read; a review in a state the script does not
  know, or by an account that matches the register by login or by id but not both; and a
  review that gives or takes back an approval with no account behind it, since nothing
  says whose it was. A review that cannot be read never leaves an earlier approval
  standing.
- **A run is for one pull request as it stood.** The event that started the run names the
  head commit, the base branch and the base commit. GitHub is asked for all three before
  the files are read and after the reviews are, and a run whose pull request has since
  been pushed to, pointed at another branch, or held against another commit of its base
  fails and says which. A push starts a run of its own, and so does the change that moves
  the base commit. A pull request pointed away from `main` is no longer read by this
  check, and pointing it back starts a run.
- **The list as JSON.** `.github/outside-review-policy.json` is the same entry written
  out for a tool that reads JSON and not YAML: the maintainers' own review tooling, which
  has no YAML parser. The check never reads it, and the register decides every verdict. It holds
  every group in the register's order with its three kinds of line, the approvers, and
  `counts`. `check_outside_review.py --policy` writes it and nothing else does;
  `--self-test` and the tests hold it to the register word for word, so a pull request
  that changes one without the other fails the backend job. Its `digest` is the SHA-256
  of every other field, and a reader checks `schema`, `control` and `source` for the
  values it expects, counts again and hashes again. That tells a cut or hand-altered copy
  from a whole one. It is not a signature: whoever can write the file can write its
  digest.
- **What it is not.** It does not read the diff, and a listed path is not a finding. It
  marks where a small change runs with the repository's keys, runs on every install, or
  decides what a later reader is shown. Everything else is still read in review.

**SP-01** — findings document exists for the branch

```bash
test -f "docs/spikes/${HEAD_REF#spike/}.md"
```

**SP-02** — scheduled sweep of open spikes

```bash
today=$(date +%F)
for b in $(git branch -r --list 'origin/spike/*' --format='%(refname:short)'); do
  doc="docs/spikes/${b#origin/spike/}.md"
  review=$(git show "$b:$doc" 2>/dev/null | sed -n 's/^review-date: //p')
  [[ -z "$review" || "$review" < "$today" ]] && echo "overdue or unreadable: $b"
done
```

**SP-04** — no branch descends from a spike

```bash
for s in $(git branch -r --list 'origin/spike/*' --format='%(refname:short)'); do
  git merge-base --is-ancestor "$s" HEAD && exit 1
done
```

**CM-05** — the README's claims are backed by the codebase

```bash
.github/scripts/check-readme-claims.sh
```

An explicit table of claim markers and the grep that proves each one, rather than
a sweep over prose: a check that reports false positives gets deleted, and one
that reports nothing is worse than none. It runs as the `README claims` job in
`ci.yml` and its context is in `.github/rulesets/main.json`, so it gates merges
on the same schedule as every other required check (§8.1). The rationale, and
what the check deliberately does not cover, are in the script's own header.

## 8. Enforcement roadmap

Sequencing matters less than starting, but this order front-loads the controls
that prevent damage over those that enforce tidiness:

1. **Repository settings and rulesets** — BR-04, BR-06, BR-07, MG-01, MG-02,
   MG-03, AG-03, plus secret push protection. These are configuration changes
   with no code to write and they close the irreversible failure modes.
   *Partially done — see [Repository configuration](#81-repository-configuration).*
2. **A build-and-test workflow** — PR-04, PR-05, wired as required checks to
   activate PR-07. *PR-04 and PR-05 done; see #11 for what the suite covers.*
3. **A policy workflow** — BR-01, BR-02, BR-05, CM-01, CM-03, CM-04 as blocking;
   BR-03, CM-02, PR-01 as annotations. *Done 2026-09-10 (#19): the `Policy` job in
   `.github/workflows/policy.yml`, reading [`controls.yml`](controls.yml); see §7.*
4. **Spike enforcement** — SP-01 and SP-04 join the policy workflow; SP-02 needs
   a scheduled workflow, the first control here with no pull request to hang on.
5. **Security feedback loop** — SF-02 and SF-06 in the policy workflow; the
   §3.2 circuit runs manually until a deploy target exists. SF-01 lands with that
   target, expected around October 2026. SF-05 is an environment review and must
   be confirmed before the dev instance is first exposed, ahead of everything
   else in this list.
6. **The judgement-dependent remainder** — PR-03, PR-06, SP-03, SP-05, SF-04, and
   eventually PR-08 once a second maintainer can approve. *PR-02 landed ahead of its
   turn on 2026-09-07: the pull request template and the `PR body` check (§7).*

A machine-readable manifest of this register (control ID, severity, enforcement
point, check definition) is [`controls.yml`](controls.yml), added with step 3, so the
workflow and this document cannot drift: the workflow reads it, and its self-test refuses
a control named without an implementation or the reverse.

### 8.1 Repository configuration

The configuration in step 1 is version-controlled rather than clicked in, so it
is reviewable and reproducible:

- `.github/rulesets/main.json` — the ruleset definition for `main`.
- `.github/rulesets/release-tags.json` — the ruleset for `v*` tags (§1.1).
- `.github/scripts/apply-repo-config.sh` — applies both, plus the plain repository
  settings, idempotently. `--dry-run` shows what would change.

**Unblocked at the flip, 2026-09-05.** While the repository was private on the free
plan the rulesets and branch-protection APIs returned `403`, and secret scanning and
push protection were gated the same way; the definition and the script were written
against that constraint and carried the affected controls as `blocked`. The repository
went public on 2026-09-05 and `apply-repo-config.sh` was re-run the same day: the `main`
ruleset was accepted and is `active` (five required checks, strict), secret scanning and
push protection are enabled, and private vulnerability reporting — SECURITY.md's
disclosure channel — is on. BR-06, BR-07, MG-02, MG-03, PR-07 and AG-03 moved from
`blocked` to `active`; CM-03 is active for prevention as well as detection.

Two settings the script applies that §6 does not name: fork pull-request workflow runs
need a maintainer's approval for every outside contributor, because a fork's run
executes the fork's code on this repository's runners; and GitHub's non-provider secret
patterns are requested alongside provider scanning (the API accepted the request on
flip day and read the setting back as disabled — unresolved, and TruffleHog covers
that class in the meantime).

The `release-tags` ruleset is a third (#672). The ECR push role in
`ops/aws/images.template.yml` trusts a workflow run on any `v*` tag, and a release runs its
tagged commit's `release.yml`, so only the repository admin role creates, moves or deletes
a `v*` tag; the file names `refs/tags/v*/**/*` beside `refs/tags/v*` because a ruleset's
`*` stops at a slash and IAM's does not. It takes effect when the script is next run, and
that run comes before the template is deployed with the `v*` subjects
(`ops/aws/README.md` §1), so nobody else can push a `v*` tag by the time the role trusts one.

The `PR body` context (PR-02) joined `main.json` on 2026-09-07, and the `Policy` context
(step 3) on 2026-09-10. Like every change to the required contexts each takes effect when
`apply-repo-config.sh` is next run; until then the check reports on every pull request and
gates none.

The `Outside review` context (PR-11, 2026-12-26) is deliberately not in `main.json` yet.
Any other check here can be repaired by the pull request that breaks it. This one runs
`main`'s copy (§7), so a context the ruleset waited on and the check never reported would
hold every pull request, the repair included. Its context joins `main.json` once the
check has been seen on a pull request from a fork. Two things are to be confirmed there
beyond a result, since neither can be seen before the workflow is on `main`: that a run
started by a push agrees with GitHub on the base commit, and that the re-run after an
approval turns the check green (§7).

What is enforced today: everything in steps 1 to 3, the policy workflow gating on the
next re-run. What remains `proposed` is step 4 onward.

### 8.2 The pre-launch release schedule (historical)

The schedule below records the original publication plan; it is not a recurring release
calendar. v1.0.0 was published on 2026-09-20. Post-launch planning follows §1.1.

Four phases, of which only the last has a fixed date:

| Phase | Ends | What it is |
| --- | --- | --- |
| Feature work | ~2026-09-07 | Ordinary development |
| Cleanup | ~2026-09-15 | No new features; the work in the pre-publication checklist |
| Quiet public | before 2026-09-17 | Repository made public, deliberately unannounced |
| Announcement | **2026-09-17** | Fixed date |

**The announcement date is fixed and the flip date is not**, so schedule
pressure lands on cleanup. When cleanup runs long the correct response is to
shorten the quiet window, never to skip an item in it — the checklist exists
because those items cannot be done after publication.

**The quiet window is a control, not a gap.** It is the only period in which the
repository is public but not yet attracting attention, so a mistake found then
is cheap. Everything that needs the repository to be public — re-running
`apply-repo-config.sh`, enabling native secret scanning and push protection,
confirming the ruleset was actually accepted — belongs in that window, not after
the announcement. Do not shorten it to nothing.

**Publishing is a history event, not a state change.** It exposes every ref the
remote holds — all branches, and `refs/pull/*` for every pull request ever
opened, including those whose branches were deleted. A credential committed once
and removed in the next commit is still published. This is the failure mode that
cannot be fixed after the fact: rotation is the only remedy, and it has to
happen before the flip rather than after.

CM-03's scanner (§8.3) is what makes this checkable. **Baseline, 2026-08-30:** a
mirror clone scanned **without `--only-verified`** across **all 73 refs (69 of them
`refs/pull/*`), 172 commits, 3,063 chunks** found **0 verified and 2 unverified
secrets**. Both unverified hits are the same PyPI sha256 in `backend/uv.lock:1259`,
matched by the SentryToken detector because both shapes are 64 hex characters — a
false positive, not a finding. `.env` has never been committed on any ref.

Two corrections to how this was previously measured, either of which would have let
a real credential through:

- The prior baseline said "0 verified secrets across all 20 refs" (2026-08-18). The
  remote advertises 73. Twenty was the branch-and-tag count, not the published
  surface — and the refs that were missing are precisely the `refs/pull/*` ones the
  paragraph above warns about. One of the two hits above sits on a commit that is
  **not** an ancestor of `main`, which is what proves this sweep reached them.
- Run it **without `--only-verified`**. Verification asks a provider whether a
  credential is live, and a Fernet `ENCRYPTION_KEY`, a Postgres password, a Splunk
  HEC token and a Jamf client secret have no provider to ask. They can never verify,
  so they can never appear in a verified-only count however plainly they are
  committed. That flag is right for the blocking PR gate and wrong for this audit.

Re-establish the baseline during cleanup rather than inheriting it from this
document, and **record the ref count and date with it** — a bare "0 secrets" cannot
be told apart from "0 secrets in the 27% we looked at" a month later.

**Pre-flip re-run, 2026-09-05** (the command below, unchanged, TruffleHog `3.97.0`
image, without `--only-verified`): **151 refs** (5 `refs/heads`, 146 `refs/pull/*`),
**359 commits**, 5,982 chunks — **0 verified, 9 unverified**. The nine are the
`backend/uv.lock:1259` sha256 digest twice (the false positive named above) and seven
`URI` hits on `user:password@host` placeholders in `backend/tests/test_base_url_egress.py`,
`backend/tests/test_wire.py` and an earlier revision of `docs/splunk-event-shaping.md` —
each a test of credential stripping, not a credential. `.env` has never been committed on
any ref. Three of the nine sit on commits reachable only from `refs/pull/*`, which is what
proves the sweep covered them. This is the baseline the flip was made against.

```bash
git clone --mirror https://github.com/LoonSecIO/LoonInspect.git audit.git
# trufflehog needs a work tree, so present the mirror as one
mkdir audit && mv audit.git audit/.git && git -C audit config core.bare false
git -C audit reset --mixed
docker run --rm -v "$PWD/audit":/repo ghcr.io/trufflesecurity/trufflehog:3.97.0 \
  git file:///repo
```

Note that this is deliberately run without `--only-verified`: an expired or
already-rotated credential still tells you a practice existed, and a detector
that cannot reach its provider reports unverified rather than nothing.

### 8.3 Secret scanning

CM-03 requires a scanner over diff *content*; the path exclusions in the policy
workflow do not satisfy it on their own. GitHub's own scanning is blocked with
the rest of §8.1, so `.github/workflows/secret-scan.yml` runs TruffleHog on
every pull request, on pushes to `main`, and weekly over full history. The job's
check context (`TruffleHog`) is listed in `.github/rulesets/main.json`'s
required status checks, so when the ruleset activates at the flip a verified
finding blocks the merge rather than merely reporting one; until then it fails
visibly but gates nothing, like every required check.

**It detects; it does not prevent.** By the time the job fails, the secret is in
remote history and must be rotated. `.githooks/pre-commit` is the preventive
half and is the closer analogue to the push protection that is blocked — it is
opt-in per clone, and per worktree, which matters given §4:

```bash
git config core.hooksPath .githooks
```

CM-03 was recorded as `active` for detection with prevention `blocked` until the
flip; since 2026-09-05 both halves are active.

The blocking jobs use `--only-verified`, which reports a candidate only once it
proves live against its provider. This is not noise-aversion for its own sake:
the first full scan flagged a `sha256` package hash in `backend/uv.lock` as a
Sentry token, and a blocking check that fails on every lockfile change is one
people learn to bypass. The cost is that verification sends candidate secrets to
third-party APIs, which is a deliberate trade rather than an oversight.

Since the flip (2026-09-05) GitHub's native scanning and push protection run
alongside this rather than instead of it: push protection closes the prevention gap,
and TruffleHog's verification covers detectors GitHub's partner program does not.

## 9. Exceptions

An exception is requested in the pull request description under an
`## Exception` heading naming the control ID and the reason, and is granted by
the repository owner. Controls at `block` severity that must be bypassed are
overridden through the ruleset bypass list, which produces an audit entry.
Advisory (`warn`) controls need no formal exception — acknowledging the
annotation in review is sufficient.

## 10. Known deviations at time of writing

Recorded so the first enforcement pass does not mistake existing history for
compliance:

- `INSPECT-0005-AUTHLAYER` carried four pull requests (#6–#9), violating BR-05.
- Historical branch names violate §2 casing: `inspect-001-rework-side-bar`,
  `Inpsect-0003-FilterSortJamfPatchTable`, `INSPECT-0004-RemoveFleet`.
- Merged branches were not deleted; `INSPECT-0005-AUTHLAYER` remains on `origin`.
- Merges to date are merge commits, not squashes, violating MG-01 and MG-02.
  Existing history is grandfathered; these controls apply from adoption forward.
- `INSPECT-0001` through `INSPECT-0005` were assigned by hand before GitHub
  Issues became the source of truth and correspond to no issue. They are
  historical labels only. Real numbering begins at whatever value the repository
  counter holds when the first issue is filed, which is above the pull request
  numbers already consumed (#1–#9).

Appended 2026-08-29, from the doc-truth sweep (#128) — recorded, not remediated:

- `claude/*` session branches do not match §2's pattern; they are now the
  dominant head-ref form for merged pull requests, which is what prompted the
  acknowledgment sentence in §2.
- `claude/container-aws-readiness-5863c3` carried two pull requests (#84 and
  #85), violating BR-05.
- Merged branches survive on `origin` against BR-04 and §3 step 5:
  `inspect-0061-change-log` (#62), `claude/festive-roentgen-d48f0b` (#121),
  `claude/jamf-pro-sdk-python-273d02` (#75).
- `inspect-0061-change-log` additionally violates §2's pattern — a hyphen where
  the `inspect-NNNN/` prefix requires a slash.

Appended 2026-09-05, immediately before the flip to public:

- The four merged branches surviving on `origin` against BR-04 — `claude/issue-130-d1d249`
  (#169), `claude/jamf-pro-sdk-python-273d02` (#75), `claude/patch-source-metadata-e5e93a`
  (#312), `inspect-0061-change-log` (#62) — are to be deleted by the maintainer; the flip
  session's tooling refused the branch delete. Their commits stay reachable through
  `refs/pull/*`, which publication exposes either way. `INSPECT-0005-AUTHLAYER` and
  `claude/festive-roentgen-d48f0b`, named above as surviving, were already gone.

## Change log

| Version | Date | Change |
| --- | --- | --- |
| v1 | 2026-08-18 | Initial draft |
| v1.1 | 2026-08-18 | Added spike lifecycle and conversion workflow (§3.1), SP-01–SP-05, `scheduled` enforcement point |
| v1.2 | 2026-08-18 | Added security feedback loop (§3.2) and SF-01–SF-06 |
| v1.3 | 2026-08-18 | Recorded SF-01 as blocked on an undecided deploy target |
| v1.4 | 2026-08-18 | GitHub Issues as ticket source of truth; added BR-08, PR-09 |
| v1.5 | 2026-08-18 | Added `active`/`blocked` status values; recorded rulesets as blocked on the GitHub plan (§8.1); marked BR-04, MG-01, PR-04 active |
| v1.6 | 2026-08-18 | Added §8.2 (release schedule and history exposure) and §8.3 (secret scanning); CM-03 active for detection; public flip recorded as the unblock date for §8.1 |
| v1.7 | 2026-08-29 | TruffleHog's check context added to the ruleset's required status checks (§8.3), so CM-03's detection gates merges once §8.1 unblocks |
| v1.8 | 2026-08-29 | Acknowledged `claude/*` agent session branches in §2; appended current deviations to §10 |
| v1.9 | 2026-08-31 | Added CM-05 (§6.2, §7): the README's claims are checked against the codebase by the `README claims` job, whose context is in the ruleset's required status checks |
| v1.10 | 2026-09-05 | Pre-flip secret-audit baseline recorded in §8.2 (151 refs, 0 verified); §3.2 says the DAST instance does not exist yet; §10 notes the surviving merged branches deleted under BR-04 |
| v1.11 | 2026-09-05 | Flip to public: BR-06, BR-07, MG-02, MG-03, PR-07, AG-03 `active`; CM-03 fully active; §8.1 and §8.3 in the past tense; §10 corrected — the branch deletes are still owed |
| v1.12 | 2026-09-07 | PR-02 `block` and `active`: the pull request template and the `PR body` check (§6.3, §7); its context added to `main.json`, gating on the next `apply-repo-config.sh` run (§8.1); the template's last checkbox records PR-08's read |
| v1.13 | 2026-09-10 | Step 3 done (#19): BR-01, BR-02, BR-05, CM-01, CM-04 and CM-03's path half `block` and `active`, BR-03, CM-02, PR-01 `warn` and `active`, all in the `Policy` check reading the new `controls.yml` register (§7, §8); `dependabot/` exempt from BR-01 and CM-01 by ruling; the `Policy` context added to `main.json` |

| v1.14 | 2026-09-20 | Release planning in §1.1: milestones, immutable release tags, `future` replacing `v5`, and independent v1.x releases; §8.2 marked historical. |
| v1.15 | 2026-09-25 | §1.1: every release runs a feature-flag gate, with a promote, keep or delete verdict per switch recorded in `docs/feature-flags.md` and the release notes (#652). |
| v1.16 | 2026-09-26 | §1.1: migrations expand in one release and contract in the next, checked in CI against the last release's models; a published release tags its images and gets its upgrade notes (#655). |
| v1.17 | 2026-09-27 | §1.1, §8.1: `v*` tags are the repository admin role's to create, move or delete, by the `release-tags` ruleset `apply-repo-config.sh` applies before the images template trusts them (#672). |
| v1.18 | 2026-09-27 | PR-10 (§6.3, §7) and its `controls.yml` entry: the migration contract check of §1.1 (#671), `block` and `active` in the backend job. |
| v1.19 | 2026-09-27 | §1.1: the schema records the oldest release that can read it, CI keeps that stamp truthful, and `RELEASE` is set before a tag, so from v2.0.0 on one step back is an image swap (#672). |
| v1.20 | 2026-09-27 | §1.1: publishing a release also copies its commit's two images to `ghcr.io/loonsecio` under the tag, never as `latest` (#655). |
| v1.21 | 2026-11-15 | §1.1: v1.1.0 is cut from `main` before v2.0.0, so it is the first release whose image reads the schema's release record and the first with published images: "from v2.0.0 on" reads "from v1.1.0 on", and the flag gate runs at v1.1.0 on the verdicts #652 ruled. |
| v1.22 | 2026-11-16 | §1.1: a release is cut from a draft. The repository's releases are immutable, so the Mac app's files go onto a draft that `macOS release` makes from `main`, and publishing the draft creates the tag; and a release commit that changed nothing an image is built from needs `Publish images` run from `main` first. Both found by `v1.1.0-rc.1`. |
| v1.23 | 2026-12-12 | §1.1: a release may ship without the requirement re-read (#809) by a maintainer's ruling that its notes record; CI passes the entries it ships unread with a warning each. First used by v1.6.1. |
| v1.24 | 2026-12-26 | PR-11 (§6.3, §7) and its `controls.yml` entry: a review aid for pull requests from a fork. The listed paths such a pull request changes are named on it, and the owner approves the commit that was read. `active` in the `Outside review` check, which runs `main`'s copy on `pull_request_target`; its context joins `main.json` once it has been seen on a pull request from a fork (§8.1). |
