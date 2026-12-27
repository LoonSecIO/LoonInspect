# Troubleshooting: the step-throughs

Status: **ruled**, 2026-09-10 ([#290](https://github.com/LoonSecIO/LoonInspect/issues/290)) ·
The language these paths are written in is [`diagnosability.md`](diagnosability.md) ·
Every step below uses only what a fresh operator has: the app, its API,
`docker compose logs`, and the run log. A step that needed source code was not written;
it was filed.

Each path is ordered — *check this; if X, then that* — and ends in a fix or in a **named,
reportable state**. When you reach a reportable state, §8 says what to include.

**What is in here.** The paths run §1–§7 and §10–§59, in the order they were written
rather than in order of likelihood. §0 is what you can read before you start; §8 and §9 are
about the paths rather than about a symptom, and they sit mid-file because that is where
they were written — §9 ends by saying the paths continue at §10.

- **§0** [The four things you can read](#0-the-four-things-you-can-read)
  - [What the page says, and which path answers it](#what-the-page-says-and-which-path-answers-it)
- **§1** ["Test connection is green, and the first run swept zero
  devices"](#1-test-connection-is-green-and-the-first-run-swept-zero-devices)
- **§2** ["A run reports 0 devices"](#2-a-run-reports-0-devices)
- **§3** ["Events are not arriving in Splunk" (or any
  destination)](#3-events-are-not-arriving-in-splunk-or-any-destination)
- **§4** ["It will not start" (or it starts, and every connection is
  unreadable)](#4-it-will-not-start-or-it-starts-and-every-connection-is-unreadable)
- **§5** ["Applications say *not assessed*, or the vulnerability date is
  old"](#5-applications-say-not-assessed-or-the-vulnerability-date-is-old)
- **§6** ["The Jamf Patch table is empty, or it stopped
  refreshing"](#6-the-jamf-patch-table-is-empty-or-it-stopped-refreshing)
- **§7** ["Jamf Pro webhooks are not arriving"](#7-jamf-pro-webhooks-are-not-arriving)
- **§8** [When a path ends in "report"](#8-when-a-path-ends-in-report)
- **§9** [What this document deliberately does not
  contain](#9-what-this-document-deliberately-does-not-contain)
- **§10** ["The update notice never appears, or names a release I do not
  have"](#10-the-update-notice-never-appears-or-names-a-release-i-do-not-have)
- **§11** ["The Prompt bar is missing, or it answers *AI search
  unavailable*"](#11-the-prompt-bar-is-missing-or-it-answers-ai-search-unavailable)
- **§12** ["Every sweep for one connection fails at once, and the run says the stored
  credential has no clientId"](#12-every-sweep-for-one-connection-fails-at-once-and-the-run-says-the-stored-credential-has-no-clientid)
- **§13** ["Settings › AI is missing, or says AI features are
  off"](#13-settings--ai-is-missing-or-says-ai-features-are-off)
- **§14** ["Settings › AI has no Apple Foundation Models
  card"](#14-settings--ai-has-no-apple-foundation-models-card)
- **§15** ["I deleted a smart group and the Changes page says
  nothing"](#15-i-deleted-a-smart-group-and-the-changes-page-says-nothing)
- **§16** ["A Mac I deleted in Jamf is still listed, or a Mac vanished from the
  list"](#16-a-mac-i-deleted-in-jamf-is-still-listed-or-a-mac-vanished-from-the-list)
- **§17** ["The evidence report is empty, or every row says it was not
  reported"](#17-the-evidence-report-is-empty-or-every-row-says-it-was-not-reported)
- **§18** ["Posture is not in my sidebar, or Vulnerabilities lists
  nothing"](#18-posture-is-not-in-my-sidebar-or-vulnerabilities-lists-nothing)

- **§19** [Device-page update from Jamf](#19-device-page-update-from-jamf)

- **§20** ["Sign-in asks for a six-digit code, or refuses the one I
  typed"](#20-sign-in-asks-for-a-six-digit-code-or-refuses-the-one-i-typed)
- **§21** ["Request coverage or Report an incorrect match is refused, or a case never shows a
  status"](#21-request-coverage-or-report-an-incorrect-match-is-refused-or-a-case-never-shows-a-status)
- **§22** ["Patch policy is not in my sidebar, an app cannot be picked, or its file was
  refused"](#22-patch-policy-is-not-in-my-sidebar-an-app-cannot-be-picked-or-its-file-was-refused)
- **§23** ["Out of policy is missing, a title is not judged, or the rule draft fills
  nothing"](#23-out-of-policy-is-missing-a-title-is-not-judged-or-the-rule-draft-fills-nothing)
- **§24** ["The change log keeps growing with `CHANGE_LOG_RETENTION_DAYS` set, or the Changes
  page lost history"](#24-the-change-log-keeps-growing-with-change_log_retention_days-set-or-the-changes-page-lost-history)
- **§25** ["LoonInspect.app will not open, or opens and says it could not
  start"](#25-looninspectapp-will-not-open-or-opens-and-says-it-could-not-start)
- **§26** ["A promoted application is not being sent, or Promote is
  refused"](#26-a-promoted-application-is-not-being-sent-or-promote-is-refused)
- **§27** ["The Fleet catalog tab is missing, empty, or says its last check did not get an
  answer"](#27-the-fleet-catalog-tab-is-missing-empty-or-says-its-last-check-did-not-get-an-answer)

- **§28** ["Support does not show the Mac app version or build"](#28-support-does-not-show-the-mac-app-version-or-build)
- **§29** ["Codex or Claude cannot use LoonInspect"](#29-codex-or-claude-cannot-use-looninspect)
- **§30** [Installed application patch plans](#30-installed-application-patch-plans)
- **§31** [Change filters do not find an OS version or time window](#31-change-filters-do-not-find-an-os-version-or-time-window)
- **§32** ["LoonSec's patch-policy data has not arrived, is old, or was
  refused"](#32-loonsecs-patch-policy-data-has-not-arrived-is-old-or-was-refused)
- **§33** ["A patch-policy walk is refused, or Jamf or Fleet cannot date
  it"](#33-a-patch-policy-walk-is-refused-or-jamf-or-fleet-cannot-date-it)
- **§34** ["A CSV export is refused, empty, or shorter than the list"](#34-a-csv-export-is-refused-empty-or-shorter-than-the-list)
- **§35** ["An attribute or group page shows no chart, no values, or a count that looks wrong"](#35-an-attribute-or-group-page-shows-no-chart-no-values-or-a-count-that-looks-wrong)
- **§36** ["Explain this is not offered, or it shows facts and no answer"](#36-explain-this-is-not-offered-or-it-shows-facts-and-no-answer)
- **§37** ["An account change is refused: *requires a signed-in browser session*, or *cannot reset your own password here*"](#37-an-account-change-is-refused-requires-a-signed-in-browser-session-or-cannot-reset-your-own-password-here)
- **§38** ["The devices list or its CSV export refuses an `ea` filter: *At most 20 extension-attribute filters*"](#38-the-devices-list-or-its-csv-export-refuses-an-ea-filter-at-most-20-extension-attribute-filters)
- **§39** ["A connection's collections say Skipped, and nothing new arrives from its Jamf Pro"](#39-a-connections-collections-say-skipped-and-nothing-new-arrives-from-its-jamf-pro)
- **§40** ["A request is refused with 413: *The request body is larger than the 2 MiB this server accepts*"](#40-a-request-is-refused-with-413-the-request-body-is-larger-than-the-2-mib-this-server-accepts)
- **§41** ["The Devices list refuses *OS version matches regex*: *the OS version regular expression is invalid*, or *exceeded the database time limit*"](#41-the-devices-list-refuses-os-version-matches-regex-the-os-version-regular-expression-is-invalid-or-exceeded-the-database-time-limit)
- **§42** ["A list filter is refused as too long: *String should have at most 255 characters*"](#42-a-list-filter-is-refused-as-too-long-string-should-have-at-most-255-characters)
- **§43** ["A Save is refused with *requires re-entering* a secret or key, and I did not change the URL"](#43-a-save-is-refused-with-requires-re-entering-a-secret-or-key-and-i-did-not-change-the-url)
- **§44** ["Sign-in refuses every code with *Too many failed attempts*, from any network"](#44-sign-in-refuses-every-code-with-too-many-failed-attempts-from-any-network)
- **§45** ["Device history's Customize does not list a value: *Listing 1,000 of N values*"](#45-device-historys-customize-does-not-list-a-value-listing-1000-of-n-values)
- **§46** ["A password change says *Your password was not changed*, or a token or sign-in made during a reset stops working"](#46-a-password-change-says-your-password-was-not-changed-or-a-token-or-sign-in-made-during-a-reset-stops-working)
- **§47** ["LoonInspect.app says another program answered on its port"](#47-looninspectapp-says-another-program-answered-on-its-port)
- **§48** ["An AI request in LoonInspect.app says *Nothing was sent to 127.0.0.1:…*"](#48-an-ai-request-in-looninspectapp-says-nothing-was-sent-to-127001)
- **§49** ["A name or version ends in an ellipsis, or a Mac's sweep says *was not recorded*"](#49-a-name-or-version-ends-in-an-ellipsis-or-a-macs-sweep-says-was-not-recorded)
- **§50** ["Ollama runs out of memory during inventory summaries, or its model keeps
  reloading"](#50-ollama-runs-out-of-memory-during-inventory-summaries-or-its-model-keeps-reloading)
- **§51** ["The Mac app will not update itself, or quit to update and did not come
  back"](#51-the-mac-app-will-not-update-itself-or-quit-to-update-and-did-not-come-back)
- **§52** ["My passkey is not offered, or it is
  refused"](#52-my-passkey-is-not-offered-or-it-is-refused)
- **§53** [Mac installation, inventory or managed removal fails](#53-mac-installation-inventory-or-managed-removal-fails)
- **§54** ["AI features fail on the Anthropic card: HTTP 400, *Declined by the provider*, or *Budget
  exhausted while thinking*"](#54-ai-features-fail-on-the-anthropic-card-http-400-declined-by-the-provider-or-budget-exhausted-while-thinking)
- **§55** [An agent's run stopped: it could no longer read as the person who
  asked](#55-an-agents-run-stopped-it-could-no-longer-read-as-the-person-who-asked)
- **§56** [A question to the agent is refused, or its run ends without an
  answer](#56-a-question-to-the-agent-is-refused-or-its-run-ends-without-an-answer)
- **§57** [A standing order is not kept or renewed, or cannot be read or
  stopped](#57-a-standing-order-is-not-kept-or-renewed-or-cannot-be-read-or-stopped)
- **§58** [An Addigy connection reads nothing, or its installed apps stand
  still](#58-an-addigy-connection-reads-nothing-or-its-installed-apps-stand-still)
- **§59** ["The sign-in page says *The server did not confirm the
  sign-out*"](#59-the-sign-in-page-says-the-server-did-not-confirm-the-sign-out)

**The reportable states**, lettered in the order they were written, so they do not run in
section order and never will — code, tests and the README cite them where they are. When a
ticket names one, this says which path it came off. After **Z** the letters run on the way
spreadsheet columns do — **AA**, **AB**, … **AZ**, **BA** — and never start again at **A**.

| State | Path | What it names |
| --- | --- | --- |
| **A** | §1 | A device sweep failed with an error that is not 401 or 403 |
| **B** | §1 | A sweep succeeded with zero devices while Jamf lists computers |
| **C** | §2 | Webhook runs for inventory events process zero devices |
| **D** | §3 | Deliveries stay pending across several ticks with no failures |
| **E** | §3 | Everything reports healthy and the destination shows nothing |
| **F** | §4 | Startup migration failed |
| **G** | §4 | Something is still unreadable after the key and its key id are ruled out |
| **H** | §5 | A corpus arrived, the tier is not `off`, and the pages do not answer from it |
| **I** | §5 | The published corpus is refused, unreachable, unchanging, or never arrives |
| **J** | §6 | A refresh reporting no error leaves the Jamf Patch table empty |
| **K** | §0 | Occasional `502`s from the proxy in front while the app is healthy |
| **L** | §7 | Jamf Pro's callbacks never produce a request line |
| **M** | §5 | The exchange reads `failed` for a reason on the collector's side |
| **N** | §10 | The update notice names a release this build does contain |
| **O** | §11 | The Prompt bar reads *shown* and stays missing after a reload |
| **P** | §12 | A connection's row says nothing while every one of its runs fails |
| **Q** | §13 | **AI features** reads **On** and Settings › AI still refuses |
| **R** | §14 | *Where LoonInspect runs* names a runtime the machine is not |
| **S** | §15 | A collapse line for an object that still exists in Jamf |
| **T** | §16 | A finished device sweep whose log has no *device census* line |
| **U** | §17 | The baseline rule catalogue will not load, or a sum does not close |
| **V** | §18 | *being judged against it* more than an hour after the corpus date moved |
| **W** | §18 | *Longest exposed* is empty while *Most exposed* lists apps or builds |
| **X** | §20 | No phone, no recovery codes, and no other administrator to remove the second factor |
| **Y** | §21 | A case's key and the fresh one minted in its place both refused as naming another submission |
| **Z** | §22 | A reference replay that shipped with the build is refused after a reload, or none ships |
| **AA** | §32 | LoonSec names no patch-policy document, or only an old one, two days running |
| **AB** | §32 | A patch-policy document is refused by its check two exchanges running, or fails unexpectedly |
| **AC** | §32 | The patch-policy link is refused, or is not a link, two exchanges running, with the clock right |
| **AD** | §33 | A patch-policy walk refused because LoonSec's data does not hold up: its totals disagree, none match, it fails the walk's check, it leaves a held line undated, or a channel it names misses builds |
| **AE** | §33 | A patch-policy walk refused as a defect in LoonInspect: its own totals disagree, a timeline or request it built is refused, or the page cannot read or draw it |
| **AF** | §50 | The log says an Ollama model was unloaded, and Ollama still lists it at the size it had grown to |
| **AG** | §52 | A passkey not offered where My Account offers to add one, or one listed at this host on an active account refused as not accepted |
| **AH** | §54 | Every request on every listed Anthropic model answers 400, on a build with #1145, with no spend limit or billing problem and an organization that keeps data for 30 days |
| **AI** | §55 | An agent run's read is refused for a reason only LoonInspect itself can cause, or after its run's own clock should have stopped it |
| **AJ** | §56 | An agent's run ends *Stopped: an unexpected error in LoonInspect*, or stays running past three minutes after a read of it |
| **AK** | §58 | An Addigy sweep failed with a sentence the path does not list, or Addigy returned devices of an organization the connection does not read |

## 0. The four things you can read

**The app.** Settings › Connections shows every connection with its last sync; **Sync
now** opens a panel under the row with the run's log. Settings › Destinations shows every
destination with what is queued, what gave up, and the last error. Settings › Data
Sharing shows the last community exchange, why it failed if it did, and **Send now**,
which runs one immediately. The Overview's status strip is the first line to read: it
says which of those is unwell.

**The API**, when the page is not enough or you want to paste an answer into a ticket.
Sign in once and keep the cookies; every mutation needs the CSRF header:

```bash
BASE=http://localhost:8001            # your instance
curl -s -c jar -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"…"}' $BASE/api/auth/login
CSRF=$(awk '$6=="loon_csrf"{print $7}' jar)
curl -s -b jar $BASE/api/runs?pageSize=5                       # recent runs, newest first
curl -s -b jar $BASE/api/runs/<jobId>                           # one run: status, error, counts
curl -s -b jar $BASE/api/runs/<jobId>/log                       # its log lines
curl -s -b jar $BASE/api/mdm/connections                        # connections
curl -s -b jar $BASE/api/mdm/connections/<id>/collections       # what each connection collects
curl -s -b jar $BASE/api/destinations                           # destinations with delivery counts
curl -s -b jar $BASE/api/posture                                # last night's posture tape
```

**The container log.** `docker compose logs app --since 30m` (add `db` for the
database). This is where the app speaks before there is a run to write to. A scheduled
pass that could not finish says so here and nowhere else: `outbox tick failed`,
`outbox cleanup failed`, `run cleanup failed` and `agent run cleanup failed` each name what
was not done, when it is tried again, and what to check. The paths below quote it at the default `LOG_LEVEL=INFO`:
with `LOG_LEVEL` set to `WARNING` or above in `.env`, informational lines such as
`scheduler started` are never written, so an empty `grep` for one answers nothing until
the level is back at `INFO`.

**The run log.** One line per milestone: `run started`, `devices processed`,
`group definitions observed`, `run finished`, and warnings such as `throttled by Jamf;
backed off and continued` or `extension attribute definitions not readable; census
skipped`. It is the panel under the connection's row, or `GET /api/runs/{jobId}/log`.

### What the page says, and which path answers it

Most of the time the screen has already named the path. Every sentence below is the page's
own, as `frontend/src/i18n/en.ts` has it, and `backend/tests/test_troubleshooting_index.py`
holds this table to that file — so a reworded page cannot leave the runbook routing by
words nobody sees.

| What the page says | Which path |
| --- | --- |
| *Vulnerability corpus as of …* above the Catalog, with a date | §5 step 5 |
| *Vulnerabilities: not assessed* above the Catalog, with no date | §5 steps 1–2 |
| A row reading *No findings*, *Outside the corpus* or *Not assessed* | §5 |
| *A corpus is loaded and … apps are being judged against it* | §18 step 4 |
| An application record's *Judged* column reading *Not judged yet* | §5 step 3 |
| An evidence row reading *not reported* | §17 |
| Needs Attention saying *Deliveries are failing* | §3 |
| A connection reading *Last sync failed* — 401, 403, or another error | §1 step 2 |
| *Needs attention:* and a sentence under a connection's name | §12 |
| *The credential fields could not be read* on a connection's form | §12 step 5 |
| *Connection retired* beside a Mac, or a sync refused because its connection was retired | §16 step 6 |
| *This connection's collections could not be read*, *This list was not refreshed* or *LoonInspect did not confirm the delete* above a connection's collections | §39 step 6 |
| *AI search unavailable — the filters below still work.* | §11 step 2 |
| *No Jamf Patch titles synced yet.* | §6 |
| An application record saying a Jamf title *could not be read, so … versions are missing from this comparison* | §6 step 8 |
| *… is available, and this build does not contain it.* — the update notice | §10 |
| *The last check, … did not get an answer.* above the Fleet catalog table | §27 step 3 |
| *Version history: … read* not climbing, or a line under it that begins "Paused until" | §27 step 8 |
| *The last version history read, … did not finish.* above the Fleet catalog table | §27 step 9 |
| *No passkey can be added or used at …* under My Account › Passkeys | §52 step 1 |
| *The server did not confirm the sign-out* on the sign-in page | §59 |

### The front page is not the same for every role

`/` tells one of two stories ([#115](https://github.com/LoonSecIO/LoonInspect/issues/115)).
An account holding `destination:read` — analyst, auditor, admin — gets the pipeline:
stepper, running sweep, status strip, Needs Attention. A Viewer holds inventory read only
and gets the inventory board instead: fleet size, the hygiene counts, the catalog, the
most-installed apps. Two people on one pod seeing different tiles is the design.

Every tile on that board carries `as of <UTC> (<age>)` and the age climbs while the page
stays open: an age in hours means the browser stopped getting answers — reload, then §4.
That stamp dates the browser's read, not the pod's inventory: it says *just now* even on a
pod whose Jamf sync died last week. Freshness per connection is an administrator's page.
One tile reading **Could not load** means that source refused while the others answered;
`GET /api/devices?pageSize=1`, `/api/catalog?pageSize=1` and `/api/applications?pageSize=5`
say which, and with what status. A board saying your role cannot read devices or
applications is not an empty fleet: an administrator grants `device:read` and `app:read`.

### A proxy in front answers for itself

With a reverse proxy or load balancer in front, not every error the browser shows is the
app's. The app writes a `request` line in the container log for each request it answers
(a healthy `/api/health` aside); a blank `502` that left no such line never reached it.

1. **Is the app well?** `curl -s $BASE/api/health` is `{"status":"ok"}` and the request
   that failed works when you try it again → step 2. Health failing too is not this
   occasional case; start at §4.
2. **Compare two timeouts.** The app's keep-alive is on the line it writes as it starts:
   `docker compose logs app | grep binding` → `keep_alive_timeout_seconds` (5 unless
   `KEEP_ALIVE_TIMEOUT_SECONDS` is set). The proxy's idle timeout is in its own
   settings: an AWS ALB's is 60 seconds unless changed. The app's must be the larger:
   the proxy reuses a connection to the app for up to its idle timeout, and a request it
   sends down one the app already closed comes back as a `502`. Set
   `KEEP_ALIVE_TIMEOUT_SECONDS` above the proxy's (a 130-second ALB takes 135),
   `docker compose up -d`, and the `binding` line shows the new value.
3. The keep-alive is above the proxy's idle timeout and the `502`s go on → reportable **K**.

**K.** Occasional `502`s from the proxy in front while the app is healthy and its
keep-alive is above the proxy's idle timeout. Report the `binding` line, the proxy's
idle timeout, the times and requests that failed, and the proxy's own count of the `502`s
it generated in that window (an ALB's `HTTPCode_ELB_502_Count`).

## 1. "Test connection is green, and the first run swept zero devices"

The top failure, and by design: **Test connection performs only the OAuth sign-in**, which
needs no privilege, so an API Role with every box unticked passes the test and then
sweeps nothing ([README §3](../README.md)).

1. **Find the run you mean.** `GET /api/runs?connectionId=<id>&pageSize=5`, or the panel
   after Sync now. Look at `lockClass` on the run:
   - `catalog` → this run never reads devices; `0 devices` is expected. Go to §2, step 1.
   - `webhook` → one device per Jamf event; go to §2, step 1.
   - `device_sweep` → continue.
2. **Read `status` and `error` on the run.**
   - `failed`, and the error mentions **401 on /api/oauth/token** → the Client ID or Client
     Secret is wrong or was rotated in Jamf. Settings › Connections › Edit, re-enter the
     secret, Sync now.
   - `failed`, and the error is *Jamf Pro refused to read computer inventory (403): the
     connection's API Role needs Read Computers. In Jamf Pro, open Settings → System → API
     roles and clients, add it to the role, then try again.* → the sign-in worked, and the
     API Role lacks **Read Computers**. Step 3; to try again, Sync now.
   - `failed`, and the error is *Jamf Pro refused to read computer inventory (401), although
     it accepted the sign-in. Check that no proxy in front of Jamf Pro drops the Authorization
     header, and that the connection's API client is still enabled.* → Jamf Pro accepted the
     Client ID and Client Secret, so re-entering them changes nothing. Something in front of
     Jamf Pro, such as a proxy, is most likely dropping the Authorization header. Otherwise the
     API client was disabled or changed while the sweep ran: check it in Jamf Pro, then Sync now.
   - `failed`, and the error begins **reclaimed: no heartbeat** → step 7.
   - `interrupted`, and the error begins **interrupted:** → step 8.
   - `failed` with another error → reportable state **A**.
   - `succeeded` with `deviceCount: 0` → step 3.
3. **The API Role.** In Jamf Pro: Settings → System → API roles and clients → the role
   your client is assigned to. It must hold `Read Computers`; hold the rest of the table
   in [README §3](../README.md) too, each of which the run log names when it is missing.
   Save, then Sync now. Still zero → step 4.
4. **The collection's selector.** `GET /api/mdm/connections/<id>/collections`: the
   `device_sweep` collection's `selector`. A selector is a Jamf filter, and one that matches
   nothing sweeps nothing. Clear it (Settings › Connections › the collection › Edit) and
   Run now. Still zero → step 5.
5. **Jamf itself.** In Jamf Pro, Computers → Search Inventory: are there computers?
   LoonInspect collects computers only ([`mobile-devices.md`](mobile-devices.md)); a tenant
   of iPads sweeps zero Macs, correctly. If Jamf lists computers and the sweep still
   reports none → reportable state **B**.
6. **Whenever a step above says Run now, and the answer is *already running*.** The
   collection list says it in words with a job id, and the answer carries `started: false`
   with that `jobId`. It is not a refusal and not a queue: a run of that kind was already
   in flight on this connection, so the click joined it rather than starting a second pull
   against the same Jamf server, and nothing is waiting behind it. Read the job it names —
   `GET /api/runs/<jobId>`, its lines at `/log`, and **Recent runs** on the front page is
   showing the same one. The zero you are chasing may be that run's, and it began before
   the change you just made; wait for it to finish and Run now again.
   If a manually triggered connection sync or re-emit fails, its run closes as `failed`
   with the original error and releases the lock immediately. Read that error, correct
   the cause, and retry; there is no heartbeat-staleness wait for a handled failure.
   A re-emit whose error counts devices did not stop part-way: step 10, before you retry it.
7. **The panel reports `reclaimed: no heartbeat within 300s — progress was not observed`.**
   Another acquisition released a stale run. An ordinary stop no longer leaves one: it ends
   its runs as interrupted (step 8). What is left is a process that was killed first — a stop
   that outlasted `docker stop`'s timeout, an out-of-memory kill, a crash — or a stalled live
   worker. Work through these checks in order; replace `<jobId>` with that run's id and
   `<container>` with the server container name.

   **On LoonInspect.app** the sentence goes on *LoonInspect stopped without closing the run, or
   this Mac slept while it ran; shell.log and backend.log (LoonInspect › Show Logs in Finder) say which*.
   There is no container: read `logs/backend.log` wherever a check below reads
   `docker logs <container>` (`grep '<jobId>' logs/backend.log`). `shell.log` saying *the
   backend did not stop within 15 s; killing it* after the run's `startedAt` is a backend killed
   before it could close the run, which a stop should not need: report it with both logs
   (reportable state **A**). A `heartbeat refused` line for the run in `backend.log` with no such
   kill is a Mac that slept through the stale window, which the app cannot prevent
   (KNOWN_ISSUES.md §10).

   1. Read the run's lines and locate its opening line:
      ```sh
      curl -s -H "Authorization: Bearer $LOON_API_TOKEN" "$LOON_URL/api/runs/<jobId>/log"
      docker logs <container> 2>&1 | rg '<jobId>' | rg 'run started|heartbeat refused'
      ```
      `heartbeat refused` means the old worker was still alive when reclaim occurred;
      its work was stopped to preserve the replacement run's ownership.
   2. Compare the container start timestamp with the run's `run started` timestamp:
      ```sh
      docker inspect --format '{{.State.StartedAt}}' <container>
      ```
      A later container start explains a worker that disappeared during a restart. An
      earlier start means to investigate a stalled live worker; continue below.
   3. Check progress and database connectivity:
      ```sh
      docker logs <container> 2>&1 | rg '<jobId>' | rg 'Run progress stopped|The run heartbeat could not be saved'
      ```
      `Run progress stopped; heartbeat keeper stopped` means no worker progress for the
      stale window. Inspect the last run line and Jamf connectivity. `The run heartbeat
      could not be saved` means the independent heartbeat write failed; check database
      availability and lock waits. The keeper stops inventing progress for a stuck worker.
   4. Check whether late work was refused:
      ```sh
      docker logs <container> 2>&1 | rg '<jobId>' | rg 'was reclaimed before its observations could be saved'
      curl -s -H "Authorization: Bearer $LOON_API_TOKEN" "$LOON_URL/api/runs/<jobId>/log" | rg 'finish refused: this run was reclaimed; a late result was discarded'
      ```
      `was reclaimed before its observations could be saved` means the inventory write
      was rolled back. `finish refused: this run was reclaimed; a late result was discarded`
      means the final close was refused; the reclaim verdict remains authoritative.
   5. Correct the identified connectivity or worker problem, then Run now. If a scheduled
      collection reports contention, inspect its collection and connection ids:
      ```sh
      docker logs <container> 2>&1 | rg 'The scheduled collection will retry on the next tick' | rg 'collection_id|connection_id'
      ```
      The tick restores only its own claim and retries next minute. Check active runs if
      it repeats. Raising the stale timeout is a temporary workaround; repeated reclaim
      with a live worker is reportable state **A**.
8. **The panel reads *Interrupted*, and under *More details* the run's error is
   `interrupted: LoonInspect quit while this run was waiting on Jamf; it runs again on its schedule`**
   (on the container, *the LoonInspect container stopped while…*; a single computer's update
   or webhook ends *the next sweep reads this computer again*, a re-emit *start it again from
   Settings › Connections*). LoonInspect stopped while the run was in progress — Quit, a
   restart or an update of LoonInspect.app; `docker stop`, a deploy or a restart of the
   container — and the stop ended the run itself ([`runs.md`](runs.md) §2). It is not a
   failure: nothing was paged (no `run.failed`) and no `run.completed` claims the sweep
   finished. What the run had saved before the stop is kept, the lock was released at once,
   and its collection kept its last result and its schedule. The counts on the row stay at
   zero; the log's last `devices processed` line says how far it got.
   1. Nothing to fix. **Sync now** starts a new run straight away; a scheduled collection
      runs again at its next occurrence.
   2. It recurs although nobody stopped LoonInspect: something keeps sending the process
      SIGTERM. A deploy, a `docker stop` or `docker restart` from a script or a cron job, an
      orchestrator replacing the task (ECS and Kubernetes replace one whose health check fails;
      Docker alone never does, KNOWN_ISSUES.md §4). `docker inspect --format '{{.State.StartedAt}}'
      <container>` is the container's last start: one later than the run's `run started` line is
      the stop that ended it. An out-of-memory kill or a crash does not end a run interrupted: it
      is a SIGKILL or an exit, and the run is reclaimed later (step 7). On LoonInspect.app,
      `shell.log` says when the shell stopped or restarted its backend, and why.
9. **The run log says *Jamf answered 2 computers without the applications (APPLICATIONS)
   section this run asked for*** (or without the configuration_profiles, local_user_accounts,
   certificates or software_updates section). One warning per run and section, with how
   many computers and the first one's Jamf ID. Jamf's answer for those computers carried no
   list for a section the run asked for: `null`, or no key at all. LoonInspect reads that as
   *not read*, not as *empty*: each Mac keeps its earlier list (a Mac read for the first time
   has none to keep), nothing is recorded or sent as removed, and the Mac's **What the ledger
   holds** block reads *In the sweep, not yet observed on this Mac* for that section. An
   empty list (`[]`) is still a read, and still removes every entry.

   **Or it says *Jamf answered 2 computers with an extension attribute list missing*.** Jamf
   answers a Mac's extension attributes in six lists: a top-level one, and one inside each of
   general, hardware, operating_system, user_and_location and purchasing, holding the
   attributes whose definition displays them under that section. The line names each list
   that was missing for one or more computers (*the top-level list*, *the list under
   purchasing*). Its `lists` field gives each one's place in Jamf's answer and how many
   computers lacked it: `lists={"extensionAttributes":1,"purchasing.extensionAttributes":1}`.
   A list is missing when it is `null`, has no key, or its section came back with nothing.
   With one list missing, LoonInspect reads none of that Mac's extension attributes from that
   answer, the lists that did arrive included: what it holds for a Mac is one set of
   attributes, and a set short of a list would read as every attribute of that list removed.
   The Mac keeps the values it had, nothing about its extension attributes is recorded or
   sent, and its **What the ledger holds** block reads *In the sweep, not yet observed on this
   Mac* for extension_attributes. An empty list (`[]`) is an answer, and removes the
   attributes that were in it.
   1. In Jamf Pro, Computers → Search Inventory, open the computer with that Jamf ID and look
      at the same section. For extension attributes, look at the attributes shown under each
      section the line names.
   2. On that Mac's page in LoonInspect, **Update this device**. Its run log carries the same
      line if Jamf answers that read without the list too. A read that gets the list (for
      extension attributes, all six) records only what changed since the section was last
      read; nothing that stayed is added again.
   3. Jamf Pro lists entries for the computer, and every read still comes back without them →
      report it (§8) with the run's `jobID` and the line.
10. **After Re-emit inventory the panel reads *Failed*, with *1 failed* beside the counts, and
    under *More details* the run's error is `1 device(s) could not be re-emitted`.** The re-emit
    did not stop at that Mac. It went through every Mac on the connection, and each one it could
    send was queued and is delivered as usual. On the log's *re-emit finished* line, `enqueued`
    counts those and `failed` the ones in the error; `skipped` counts Macs with no recorded
    observation to send, which is not a failure.
    1. The container log names each Mac that failed, and why, on a line of its own (its *device
       skipped* is the run's `failed`, not its `skipped`):
       ```sh
       docker compose logs app | grep 're-emit: device skipped' | grep '<jobId>'
       ```
       On LoonInspect.app, read `logs/backend.log` (LoonInspect › Show Logs in Finder) with the
       same two `grep`s. `device_id` is the number at the end of that Mac's page address,
       `/devices/<device_id>`; `exception` ends with the cause and what to check.
    2. Correct the cause, then send what is missing. For one Mac, **Update this device** on its
       page (§19) reads it from Jamf again and sends its inventory to every enabled destination.
       **Re-emit inventory** sends the whole fleet again.
    3. Every Mac failed, with one cause → that is the database or this build, not the Macs.
       Check what the end of `exception` names, then **Re-emit inventory** again.
    4. The same Mac fails again → report it (§8) with the run's `jobID` and its line.

**A.** A device sweep failed with an error that is not 401 or 403. Report the run's
`jobID`, its `error`, and the panel's lines.
**B.** A device sweep succeeded with zero devices although the role holds `Read
Computers`, the selector is empty, and Jamf lists computers. Report the `jobID` and the
run log.

## 2. "A run reports 0 devices"

One symptom, three unrelated causes, and only one of them is a problem.

1. **Which kind of run?** `GET /api/runs/<jobId>` → `lockClass`; or the collection's
   `kind` in `GET /api/mdm/connections/<id>/collections`.
   - **`catalog`** — a catalog refresh reads smart and static group definitions and
     extension-attribute definitions. It never reads devices. **This is not a bug.** The
     number that matters is on the log line `group definitions observed` (`groupCount`);
     if it is zero, check the run for “group definitions unreadable” or “Group ID appears in both Jamf lists”.
     Without either warning, both lists were read and no definitions were observed.
   - **`webhook`** — one run per Jamf event, and a run for an event LoonInspect does not
     act on processes nothing. `ComputerCheckIn` is deliberately not acted on
     ([`ingest-scheduling.md`](ingest-scheduling.md)): a check-in is not an inventory. If
     the events you send are `ComputerAdded` / `ComputerInventoryCompleted` and runs still
     report zero → reportable state **C**.
   - **`device_sweep`** → step 2. One whose `status` is `failed` and whose error begins
     *reclaimed* → §1 step 7.
2. **The selector** → §1 step 4.
3. **The privileges** → §1 step 3.
4. Still zero → §1 reportable state **B**.
5. **The evidence report refuses with *this connection has no observations*.** Same root, asked
   a different way: `GET /api/evidence/report` reads the observation ledger, which only a
   `device_sweep` writes — a connection that has only ever run `catalog` or unacted webhook runs
   has no ledger to report on. Run a device sweep (Connections → **Run now**), then ask again;
   if the sweep itself reports zero, you are at step 1 above, not here. A window with no
   observations *in it* is answered rather than refused, as not-observed days by device —
   see [`compliance-evidence.md`](compliance-evidence.md) §5.

**C.** Webhook runs for inventory events process zero devices. Report the `jobID`, the
event type Jamf sent (the webhook's own configuration), and the run log.

## 3. "Events are not arriving in Splunk" (or any destination)

Work from the app outward: was anything produced, was it queued, was it delivered, and
did Splunk keep it.

`GET /api/outbox` (`destination:read`) answers the middle of that in one read, in the
three states an event can be in — **held** (produced, considered against no enabled
destination, holding no delivery row at all), **pending** (a delivery still inside the
retry envelope) and **dead-lettered** (a delivery that spent its ten attempts and waits
for a redrive) — plus the two retention windows and the next purge, so each state's
deadline is readable without the source. Ages are `null` when a set is empty, never `0`.
Settings › Destinations reads it for the two sentences above the list and says plainly when
that read fails, so a missing sentence there is never a silent zero.

**The three ways this goes quiet, and the one read that separates them.** None of them
fails and none of them writes a log line. The first two leave no delivery row at all, so no
destination row counts them; the third leaves rows that are counted and never attempted, so
its destination's row reads `N queued` and climbing while nothing moves.

- **No enabled destination.** The event is produced and held, considered against nothing:
  `held.events` with `held.reason: no_enabled_destination` (step 2).
- **The type is not subscribed.** A destination is enabled and its `subscribedEvents` omits
  the type, so fan-out considers the event, writes no delivery and marks it done. It is in
  **none** of the three states — a run that produced events with an empty queue behind it
  is this, not a drain (step 5).
- **The destination was disabled after its events fanned out.** The deliveries exist and
  stay pending with nothing attempting them, so `pending.oldestAgeSeconds` climbs and the
  disabled destination's own row goes on counting them — the delivery counts are not
  filtered by `enabled` — with no line in either log (step 4).

`GET /api/outbox` is the read that tells them apart, and Settings › Destinations says the
same in sentences — including when the read itself fails: *Could not read the queue depth —
the held and dead-letter counts are missing, not zero. Reload, or call GET /api/outbox
directly.*

1. **Was anything produced?** `GET /api/runs?pageSize=5`: a `device_sweep` run with
   `status: succeeded` and `deviceCount` above zero. None → this is §1 or §2, not a
   delivery problem.
2. **Is there an enabled destination?** Settings › Destinations, or
   `GET /api/destinations` → `enabled: true`. A stack with no enabled destination holds
   its events and delivers nothing — the setup stepper calls the destination step
   optional, and holding is the ruled behaviour ([`splunk-setup.md`](splunk-setup.md)).
   `GET /api/outbox` says how many and for how long: `held.events` with
   `held.reason: no_enabled_destination`, and `held.oldestAgeSeconds` against
   `retention.eventRetentionDays` is what is left before the oldest is purged and that
   part of the baseline is gone for good — Settings › Destinations prints it as a
   sentence. Add or enable a destination; fan-out considers at most a thousand events a
   tick, so a large backlog drains over several minutes — `held.events` falling while
   `held.reason` is `null` is that drain, not a second fault.
3. **Test it.** The Test button, or `POST /api/destinations/<id>/test`.

   **The words it answers in, whichever bullet below you land on.** Every sentence here is
   the product's own. A delivery that succeeded is worded two ways, and which one you are
   holding says where it came from: the page says
   *Delivered — the destination accepted a test event.*, the API's `detail` says
   *Delivered. The destination accepted a test event.* A refusal reads
   *Test delivery refused: `<detail>`*, where a destination that gave no detail leaves
   *Delivery failed with no detail from the destination.*; a request that came back with no
   status reads *No HTTP status — the request failed before the destination answered.*; and
   one that never left reads *Could not run the test. The app could not reach the
   destination at all.*

   Then read `statusCode` and the error:
   - connection refused, timeout, name not resolved → the URL, the port, a firewall, or a
     TLS certificate the container does not trust. `https://` with a private CA needs the
     CA in the container ([`splunk-setup.md`](splunk-setup.md) §5). Fix, test again.
   - ***The endpoint timed out: sending this request and reading its answer took longer
     than N seconds*** → the request and its answer did not finish in time: the endpoint
     said nothing, or kept its answer trickling in. Every delivery request gets ten seconds
     end to end, plus one for each megabyte it sends, however steadily the endpoint keeps a
     reply coming, so that one endpoint cannot hold every other destination's deliveries
     behind it. An answer that began with `200` and never finished counts as a failed
     attempt and is retried, like any timeout, so the test can show `statusCode: 200`
     beside these words: the status arrived and the rest did not. Usually a proxy or load
     balancer in front of the receiver holding its answer open, or a receiver too busy to
     answer: check its response time and that proxy, then test again.
   - **plain `http://`, with no status code** → Edit the destination and choose HTTPS,
     or **Allow HTTP (lab only)** under Transport security for a trusted lab SIEM. The
     orange URL field's info button explains that credentials and events are unencrypted.
     **Use deployment default (legacy)** still reads `ALLOW_INSECURE_DESTINATION_URL`
     on each delivering container; an explicit choice avoids differences between workers.
     Test again after saving. Refused attempts can dead-letter; **Redrive** (step 4)
     returns them after the fix.
   - **`url is not a URL this server can parse`** → nothing was sent, because this server
     cannot use it. Look for a character that only resembles a letter, a digit or a hyphen,
     such as a dash pasted from a document; an IP address with a leading zero (`010.0.5.20`);
     two dots in a row; more than 63 characters between two dots; a port above 65535; or a
     line break anywhere in the URL. Edit the destination, type the address again, with its
     secret if it has one, save, and test again.
   - **host is not in `DESTINATION_ALLOWED_HOSTS`** → the deployment administrator must
     add the exact hostname or IP to that JSON array and recreate every delivering
     container. No scheme, port, path, or wildcard belongs in an entry. `*.internal`,
     `localhost`, `127.0.0.1`, and `::1` are built-in exceptions. A list entry permits
     loopback resolution but never a link-local metadata address, nor one of these outside
     link-local: `fd00:ec2::/32` (Amazon), `fd20:ce::254` (Google), `fd00:c1::a9fe:a9fe`
     (Oracle), `fd00:a9fe:a9fe::1` (Akamai, formerly Linode) or `100.100.100.200` (Alibaba). See
     [`splunk-setup.md`](splunk-setup.md) §3 for the configuration example.
   - **`host.docker.internal` fails** → read the reason before changing its name. An HTTP
     refusal needs Allow HTTP; a connection refusal needs the receiver's listening port
     and Docker host reachability checked. A blocked resolved address needs DNS checked.
     `localhost` inside Docker is the app container, not the host SIEM. Link-local
     addresses remain blocked even for internal names.
   - **401 / 403** → the token or auth header is wrong. Edit the destination, re-enter the
     secret, test again.
   - **400 from HEC** → usually the token's index (step 5) or the URL's path
     (`/services/collector/event`, [`splunk-setup.md`](splunk-setup.md) §3).
   - **200** → step 4.
   - **You cannot tell which side is wrong** → point the destination at the stand-in
     ([`splunk-stand-in.md`](splunk-stand-in.md)), from a source checkout on the same computer.
     If the test passes there, LoonInspect and its request are sound, and the cause is in
     Splunk, its token or the network between.
   Upstream response bodies are withheld from delivery errors because they can echo
   credentials or inventory. Use the HTTP status and the stated next check. For an
   Elastic item rejection, check index mappings and write permissions in the receiver's
   service logs; an HTTP 200 can still contain a rejected item. Elastic's answer is the
   only one a delivery reads past its status, raw and asking for no compression:
   *bulk response was not JSON…* is also what an answer compressed anyway reads as, and
   *bulk response was longer than N bytes…* means the answer outgrew twice the request it
   answered (at least 1 MiB), so whether every document was accepted could not be checked
   and the delivery is retried. A cluster's own answer runs well under that, so something
   else is answering at the URL: check that it is the cluster, and any proxy in front of
   it. Every other type reads at most 64 KiB of an answer and goes by its status. A
   connection failure says which, without copying credential-bearing URLs: *Connection
   refused…* (nothing listening at that address and port), *The endpoint's host name did
   not resolve…* (the name or DNS), *TLS certificate verification failed…*
   ([`splunk-setup.md`](splunk-setup.md) §5), or *Connection failed…* for anything else.
4. **Delivery health.** The destination row: `pendingCount`, `failedCount`, `failed24h`,
   `deadLetterOldestExpiresAt`, `lastError`.
   - `failedCount` above zero → those deliveries gave up after ten attempts; `lastError`
     is why. Fix the cause (step 3), then **Redrive** returns them to the queue. Events
     that arrived after the fix flow on their own.
   - **The ladder, stated once.** A failed delivery waits 30 s × 2ⁿ before the next
     attempt, capped at an hour, and gives up after ten: **≈ 4 h 03 m** from the first
     failure to the dead letter. A destination refusing everything therefore shows *queued*
     climbing for four hours before *gave up* moves at all, and a queue older than that with
     nothing dead-lettered is not backing off — nothing is attempting it, which is the
     bullet below.
   - **How long is left, and whether it is failing now.** `deadLetterOldestExpiresAt` is
     the instant the oldest of those dead letters is purged with its event — after it, a
     redrive cannot reach that one and the gap it left in the trail is permanent. Settings ›
     Destinations prints it beside the count, the Redrive confirmation says it again before
     you confirm, and `retention.nextPurgeAt` from `GET /api/outbox` is when the purge that
     enforces it runs; `null` is "nothing is dead-lettered here", never a deadline that has
     passed. `failedCount` is the lifetime count and a redrive zeroes it, so read `failed24h`
     beside it — the same rows inside the trailing 24 hours, the window `outbox.failed_24h`
     counts fleet-wide. A high `failedCount` with `failed24h: 0` is an outage already over,
     and its dead letters are still worth redriving before the deadline.
   - `pendingCount` climbing and nothing delivered → **ask first whether the queue is
     moving at all**, without a shell: read `pending.oldestAgeSeconds` from
     `GET /api/outbox` twice, a minute apart. **Falling** means the queue is draining and
     only its head is old; `pendingCount` can climb at the same time, because new events
     keep arriving, which is why the age is the sharper measure. **Rising by about the
     seconds between the reads** means nothing left it — nothing was attempted. Only then
     is a log worth reading, and two lines say which of the two reasons it is. The first is
     a fault: `docker compose logs app --since 10m | grep "outbox tick failed"` — the tick
     gave up before it dialled, and the line names what to check, usually a destination
     whose URL it refuses or whose stored secret this container cannot read (§4). Fix that,
     and the next tick drains the queue. **Before reporting anything, rule the scheduler
     out**: a container started with `SCHEDULER_ENABLED=false` is web-only — it serves the
     pages and the API and runs no ticks at all, so nothing is ever attempted and neither
     line is ever written. `docker compose logs app | grep "scheduler started"` prints one
     line per process that runs them, at the default `LOG_LEVEL=INFO`; at `WARNING` or
     above that line is never written either way, so an empty grep answers nothing until
     the level is back at `INFO` (§0). At `INFO`, read `scheduler_enabled` on the
     `starting` line instead — a direct value, not an inference from one line's absence
     ([`operations.md` §7](operations.md#7-more-than-one-app-process)). The second reason
     is the next bullet. Still rising with neither line → reportable **D**,
     once step 2's rows are *all* enabled: the age is tenant-wide, and a destination
     disabled after its events fanned out holds them pending until it is enabled again,
     pinning the age with no line in either log.
     `deadLettered.oldestExpiresAt` is the instant the oldest dead letter stops being
     redrivable, and `retention.nextPurgeAt` is when the purge that takes it runs.
   - **More than one app process, and the queue is not draining.** The second reason a
     tick attempts nothing, and usually not a fault at all.
     `docker compose logs app --since 10m | grep "outbox tick skipped"`. That line means
     the process printing it found another one already delivering for that organization
     and did nothing, which is correct: one process delivers at a time and the rest say
     so every tick ([`operations.md` §7](operations.md#7-more-than-one-app-process)). It is
     only a problem when *every* process prints it and the queue is still not moving —
     `pendingCount` climbing and `pending.oldestAgeSeconds` rising with it. Then the process
     holding the lock is wedged rather than working. Restart the stack: the lock goes with
     its connection, and the next tick takes it.
   - **One destination's queue creeps while the others drain.**
     `docker compose logs app --since 10m | grep "delivery pass moved on from a slow destination"`.
     The line names the destination (`destination_name`), the seconds it had of the pass
     (`seconds`) and how many of its due deliveries were left (`deliveries_left`). A
     destination's turn in a pass ends at the first delivery to it that takes the whole
     ten-second request deadline, or once it has had a minute of the pass; the rest of its
     deliveries wait for the next pass unattempted, spending none of their ten attempts,
     and every other destination is still reached in this one. With `lastError` *The
     endpoint timed out…* it is step 3's bullet of the same words. With no `lastError` it is
     succeeding, slowly — more than about 60 ms a delivery — and a backlog to it drains a
     minute's worth of deliveries a pass: check the receiver's response time and the
     network between it and this container.
   - **How long has it been held?** The nightly tape is the only history of the held set:
     `GET /api/posture?keys=outbox.pending,outbox.failed_24h,outbox.oldest_pending_age_s&days=7`
     is one row per key per night it was captured. `outbox.oldest_pending_age_s` **missing
     from a night that carries the other two** is that night's empty queue — absence is
     never zero here — and `total: 0` means no full sweep closed in the window, so the tape
     has nothing to say about those nights (§1, §2) rather than saying the queue was empty.
     `GET /api/posture/registry` is what each key counts.
   - Both zero and the runs in step 1 succeeded → step 5.
5. **Subscriptions.** `subscribedEvents` on the destination: `null` means every event
   type; a list means only those. A list without `device.inventory` gets no snapshots,
   without `device.change` no change events, and a list of none gets nothing at all,
   silently. Set it to what you expect, or clear it.
   - **No departure events, and a smart group really was deleted.** These are their own
     types, `subject.departure` and `subject.returned`, under the sourcetype
     `loon:departure`, and nothing else carries them: a search for `loon:jamf:mac:*` will
     never show one. Migration `bd51c7a9e402` added **both** to every explicit list, so a
     list holding one and not the other was edited by hand — put the other back, because
     departures without returns describe a fleet that only ever shrinks. Then confirm the
     census actually departed something: the catalog run's log line is *departures
     reconciled* with `departed`, `returned` and `eventsEnqueued`. `departed 0` is path 15,
     not a delivery problem; `departed 1, eventsEnqueued 0` is reportable **E**.
6. **The index.** LoonInspect never sends an `index` field. The HEC token must have exactly
   one allowed index and it must be the default ([`splunk-setup.md`](splunk-setup.md)
   §2); a token with no default index does not put the events where you are looking.
   Then search the cheapest event first: `index=<yours> sourcetype=loon:run` finds every
   `run.completed`; `sourcetype=loon:jamf:mac:app` finds the app sub-events.
7. Runs succeed, the test is 200, nothing failed or pending, the subscription includes
   the type, the index is right, and the search is empty → reportable **E**.

**D.** Deliveries stay pending across several ticks with no failures. Report the
destination `id` and **both** `GET /api/outbox` bodies from step 4's two reads — the three
numbers that describe the queue are `held.events`, `pending.deliveries` and
`pending.oldestAgeSeconds`, and the pair is what says nothing is being attempted at all.
**E.** Everything reports healthy and Splunk shows nothing. Report the destination `id`,
the run `jobID`, the token's index settings, and the search you ran.

**Saving is refused with *requires re-entering* a secret or key.** A destination's `authSecret`
and an AI card's API key are only ever sent to the URL they were saved against, so changing that
URL, path and query included, needs the secret typed again in the same save (an AI card may
instead remove its stored key). Nothing was changed by the refused save. The audit file records
it as `destination.updated` or `ai.config.saved` with `outcome: refused` and the origin that was
asked for; if nobody on your side asked for that origin, rotate the credential that made the call.

**A destination URL ends in `/…`.** A URL's path and query can be the credential (a webhook's
ingest ID), so only an account holding `connection:credential-read` (Admin) sees them. Nothing is
lost or rewritten: delivery uses the stored URL. Sending the shortened form back is refused.

## 4. "It will not start" (or it starts, and every connection is unreadable)

If rotation names `sensitive_text.body` or the script endpoint reports “Stored script cannot be
opened”, run a device sweep with extension attributes selected. A successful readable
definition replaces the encrypted body, including when its script has not changed.
Check Read Computer Extension Attributes and collection quarantine if it stays unavailable.
If the run says “extension attribute definitions not readable; census skipped”, also check that
every Jamf list page has the same total and the expected rows have valid IDs. “Duplicate EA
definition IDs” means unambiguous definitions can refresh but the list cannot establish departures.

1. **Which container?** `docker compose ps`.
   - `docker build` (or `docker compose up --build`) refused with `failed to parse platform :
     "" is an invalid OS component of ""` → the Dockerfile's `FROM --platform=$BUILDPLATFORM
     …` line (#715) needs BuildKit, which is Docker's default but is not guaranteed: remove
     `DOCKER_BUILDKIT=0` from the environment if it is set, or install the buildx plugin
     (`docker buildx version` should print one rather than refuse). Retry the build.
   - `docker compose up` refused with `set POSTGRES_PASSWORD in .env` (or
     `POSTGRES_APP_PASSWORD`, or `ENCRYPTION_KEY`) → the `.env` beside
     `docker-compose.yml` lacks one of the three required values. Set it
     (`backend/.env.example` names all three), `docker compose up -d`.
   - `db` not healthy → `docker compose logs db`; a full volume says so only there
     ([`KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) §3).
   - `app` restarting or unhealthy with `db` healthy → step 2.
2. **The app's log.** `docker compose logs app --tail 100`:
   - *The database operation failed* in a run or request log → check database health,
     free storage and whether startup migrations completed for the running build. The
     error retains its type and, when supplied by the database, a five-character
     `SQLSTATE` code. Report those with the run's `jobID` or request ID if it repeats.
     SQL text, bound values and database server detail are withheld from these error
     diagnostics because they can contain inventory or credentials; application stack
     locations remain available. Bound parameters are also hidden in SQL debug logs.
     *Application startup failed* with this diagnosis means initialization stopped;
     fix the database health or migration problem before restarting the app.
     *Application shutdown failed* with this diagnosis means shutdown cleanup failed;
     check database health and the adjacent safe stack locations before restarting.
     Startup and shutdown tracebacks follow the same value-withholding rule.
   - `password authentication failed for user "looninspect_app"` → `POSTGRES_APP_PASSWORD`
     in `.env` is not the one the database was created with; the database keeps the
     first. Put the original back ([`operations.md`](operations.md) §3 shows the role the
     database created, and its password is the one that value held then).
   - waiting for the database, repeatedly → `db` is not answering; step 1.
   - `1 validation error for Settings` (or `2 validation errors`, and so on) → a variable
     in the environment was refused. The next line names it in lower case
     (`keep_alive_timeout_seconds` is `KEEP_ALIVE_TIMEOUT_SECONDS`) and the one after says
     what it accepts and why. Correct it where it is set — for the shipped stack, the
     `.env` beside `docker-compose.yml` — then `docker compose up -d`.
   - *TLS was requested but could not be configured: TLS_MODE=provided but these files are
     missing* → the sentence lists the certificate, the key, or both. Nothing is mounted at
     that path inside the container: compare the `volumes:` entry in `docker-compose.yml`
     with `TLS_CERT_PATH` and `TLS_KEY_PATH`, then `docker compose up -d`.
   - *TLS was requested but could not be configured: TLS_MODE=provided but the certificate …
     and key … could not be loaded* → both files are there, and the TLS library refused the
     pair before the port opened. Its reason is in parentheses after *could not be loaded*:
     - `[SSL] PEM lib` → one of the two is not a PEM file: a `.der`, `.pfx` or `.p12`
       export, an empty file, or the certificate and the key mounted the wrong way round.
     - `key values mismatch` → the key belongs to a different certificate.
     - `[Errno 22] Invalid argument` → the key is protected by a passphrase, and there is no
       setting to supply one. Mount a copy without it: `openssl pkey -in server.key -out
       server-nopass.key` asks for the passphrase and writes that copy.
     - `[Errno 13] Permission denied` → the container's user cannot read one of the files.

     `openssl x509 -in <certificate> -noout -subject -enddate` prints the certificate if it
     reads. Correct the mounted files, then `docker compose up -d`. An earlier build
     stopped on the same files with a Python traceback instead of this sentence.
   - it started, and the log carries *the provided TLS certificate … loads and will be
     served, but its validity dates could not be read* → HTTPS is working. What is off is
     the warning this instance gives as a provided certificate nears its expiry: its
     certificate reader refused a file the TLS library serves. Read the dates yourself
     (`openssl x509 -in <certificate> -noout -enddate`) and put the renewal in a calendar.
     The known cause is a non-ASCII character in an email address or domain component of
     the certificate's subject or issuer (`openssl x509 -in <certificate> -noout -subject
     -issuer` shows both); a certificate reissued without it gets the warning back. An
     earlier build read such a certificate without comment, so this line can first appear
     after an update, with the certificate unchanged.
   - upgrading through `e621c4a8b903` and startup takes longer → this migration builds
     the installed-app tenant/device index before removing the older tenant-only index.
     It blocks writes during the transactional build, even with the vulnerability
     preview off. Schedule a maintenance window and allow space for both indexes during
     replacement. Check `docker compose logs db` for storage errors or lock waits; let
     the build finish rather than repeatedly restarting it. If it fails, keep the logs
     and follow the migration-failure step below; do not remove indexes by hand.
   - an Alembic error → the migration on startup failed. Do not downgrade by hand
     ([`KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) §6); reportable **F**.
   - *This database was upgraded by a newer release … which recorded that only v1.2.0 or later
     can read it; this image is v1.1.0 (build …), so it will not start on it* → the image is
     older than the database, and the release that upgraded it recorded that this one cannot
     read what it left. The sentence names both releases, what the database needs and what is
     running, so there is nothing to look up. Put an image of the named release or a later one
     back (`git checkout` its tag, `docker compose up -d --build`), or restore the dump taken
     before that upgrade beside this image ([`operations.md`](operations.md) §5). Do not edit
     `schema_release` or `alembic_version` to make it start: the stamp is right.
   - `1 validation error for Settings` whose next lines name `DATABASE_URL` and say
     *append ?ssl=require* → `DATABASE_MODE=external` needs the URL to ask for TLS
     (`?ssl=require`, `verify-ca` or `verify-full`). If the lines say *asyncpg spells the
     TLS parameter `ssl`, not `sslmode`* → the URL used libpq's spelling, which asyncpg
     does not read. Fix the URL in `.env`, `docker compose up -d`.
   - `1 validation error for Settings` whose next lines name `SYNC_TIMEZONE` and say *must
     be a canonical tz database name in Area/Location form* → the shipped image has no
     `tzdata-legacy` package, so a legacy alias such as `US/Central` or `CST6CDT` is a real
     tz database name that this image does not load. Both are Central time; its canonical
     name is `America/Chicago`. Set `SYNC_TIMEZONE` in `.env` to the canonical name for
     your zone, then `docker compose up -d`.
   - *ENCRYPTION_KEY_PREVIOUS is set but is not a valid Fernet key* → a rotation
     ([`operations.md`](operations.md) §1) named the old key wrongly. Copy it exactly from
     where it was stored, or unset it if no rotation is under way; `docker compose up -d`.
   - *ENCRYPTION_KEY_PREVIOUS is the same key as ENCRYPTION_KEY* → the new key was never
     generated, or was pasted into both. Generate one, put it in `ENCRYPTION_KEY` with the old
     key in `ENCRYPTION_KEY_PREVIOUS`; `docker compose up -d`.
   - it started, and `docker compose logs app | grep "ENCRYPTION_KEY rotation"` says
     *complete* → remove `ENCRYPTION_KEY_PREVIOUS` from `.env` and `docker compose up -d`.
     *incomplete* → the line names the table and column whose values open under neither key:
     they were written under a third key (a restore from another instance, usually); put that
     key in `ENCRYPTION_KEY_PREVIOUS` and restart, or re-enter those secrets
     ([`KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) §5). *did not run* → the database was not
     reachable at start; every value still opens under either key, and the rewrite runs again
     at the next start — step 1. Where that line ends *a value kept changing while rotation was
     rewriting it* (in its `exception` field), it names a table and column another process
     rewrote five times running: stop any process still on the old key, then `docker compose restart app`.
   - *The database role this instance connected as is a superuser* (or *a role with
     BYPASSRLS*) *, so row-level security would not apply to it* → `DATABASE_URL` names the
     master or `postgres` user, and the app refuses before any migration. Prepare the
     application role with `looninspect-db-init` and put its URL in `.env`
     ([`operations.md`](operations.md) §8).
   - *The database role this instance connected as cannot create tables in schema public*
     → the role exists, but `looninspect-db-init` never ran against this database, or ran
     as a user that could not hand over the schema. Run it as the master user
     ([`operations.md`](operations.md) §8), then `docker compose up -d`.
   - `another process is migrating this database; waiting for it to finish before starting`,
     and it stays there → another app container holds the migration lock. `docker compose
     ps` shows it; let its migration finish (the `e621c4a8b903` note above says how long a
     slow one takes). A process that died released the lock with its connection.
3. **Healthy, signed in, and Settings › Connections says it could not load.**
   `curl $BASE/api/health` is `{"status":"ok"}`, sign-in works, and
   `GET /api/mdm/connections` answers **503** with the sentence *Stored credentials cannot
   be read: the ENCRYPTION_KEY in the environment is not the one this database was written
   under…*, the Connections and Destinations pages show that sentence, and
   `docker compose logs app` carries it once, with no traceback (#374; a build before it
   showed a `500` and a traceback ending in `ENCRYPTION_KEY may have changed`). The key in
   `.env` is not the one this database's credentials were written under — the shape of every restore that brought
   the dump and not the key ([`KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) §5). **This is the
   fix:** put the original key back from your secret store ([`operations.md`](operations.md)
   §1 has the one-liner that verifies a dump-and-key pair), then `docker compose up -d`.
   **Did you just put an *older* image back?** Then read
   [`operations.md`](operations.md) §5 before you touch a secret: credentials written by
   the newer build carry a key id (`k1:`) that an image older than #480 cannot read, and
   it reports that as this same wrong-key sentence on an instance whose key is fine. The
   fix there is to go forward, not to re-enter anything.
   If the original key really is gone, the stored credentials are gone with it: delete each
   connection and destination and create it again with its secret. Account passwords
   survive; they are hashed, not encrypted. Only if the original key is back and the 500
   persists → reportable **G**.
4. **The same 503, but the sentence names a *key id*.** `GET /api/mdm/connections` answers
   **503** with *Stored credentials cannot be read: this value carries key id `k2`, which
   this build does not know…* — not the `ENCRYPTION_KEY` sentence in step 3. **The key is
   not the problem, so do not go looking for it.** Every stored secret says which key
   wrote it (`k1` is the only one this build knows), and this row was written by a newer
   build: the running image is older than the database, the shape of a rollback that
   swapped the image back ([`operations.md`](operations.md) §5). **This is the fix:** roll
   forward to the newer image, or restore the dump taken before the upgrade. Rolled
   forward and the sentence persists → reportable **G**.
5. **An administrator created with `INITIAL_ADMIN_EMAIL` cannot sign in because its
   `.local` or `.test` address is refused with 422.** Upgrade to a build containing
   INSPECT-815, then sign in with the existing address and password. The fix accepts
   stored account identifiers without requiring a public mail domain; it does not
   recreate accounts or reset passwords. Keep the existing volumes and instance key.
   Surrounding spaces and letter case are ignored just as at bootstrap. A 401 still
   means invalid credentials or an inactive account; a 429 means wait for the lockout
   to expire. Internationalized addresses created through the wizard or Accounts keep
   their existing email normalization at sign-in. If both the entered spelling and
   its normalized spelling belong to separate accounts, the entered spelling selects
   its own account; its password, active status and MFA requirements still apply.
   Every spelling of one normalized address shares one lockout counter, even when
   those spellings select separate accounts. Creating a
   new account through the wizard or Settings › Accounts keeps
   its existing mail-address validation; that creation policy is separate from
   authenticating an account already stored by environment bootstrap.
6. Healthy and signed in, and something else is unreadable → reportable **G**.

**F.** Startup migration failed. Report `docker compose logs app --tail 200` and the
build (Settings › Support shows it).
**G.** Report the request that fails, its status, and the matching lines from
`docker compose logs app`.

## 5. "Applications say *not assessed*, or the vulnerability date is old"

The Vulnerabilities column on Devices › Applications › **Catalog**, and the banner above
it, answer this before any command does. There are three states and they mean different
things ([`vulnerabilities.md`](vulnerabilities.md) §4g): **no findings** (green — this
exact build was checked), **outside the corpus** (amber — this build was not checked), and
**not assessed** (grey — nothing is answering for your organization). The banner carries
the date the library was generated; grey has no date, because there is nothing to date.

Community vulnerability updates require no license key. Where the paid preview is enabled,
an administrator can check **Settings › Intelligence Access** for activation and the selected
corpus with sharing off. See [paid intelligence preview](#paid-intelligence-preview-622).

**On a default installation, grey has two causes.** Either this container holds
no vulnerability library at all, or it holds one and your organization's data sharing is
**off** — the library is one artifact for the whole container and consent is per
organization, so a container can hold a library that does not answer for you
([`vulnerabilities.md`](vulnerabilities.md) §8). That is not a multi-tenant curiosity: it
is what a single-organization instance reads the moment sharing is turned off after a
library has arrived. The two checks are *what is this organization's tier* (step 1, a
page) and *is a library installed* (step 2, a banner and then a log line), in that order —
the tier is the cheaper question and the more common answer. A library that has never
arrived at all is the ordinary reading until this container's first exchange completes,
and step 2 ends with what to check when exchanges complete and none arrives.

1. **Grey, on every app — check the tier first.** Data sharing is what earns the library,
   in both directions: it arrives on the daily exchange, and it answers only for an
   organization whose own sharing is on ([`vulnerabilities.md`](vulnerabilities.md) §8).
   Settings › Data Sharing: if the tier is **off**, that is the answer. Turn it on. If a
   library is already installed, the answers come back immediately with no new download;
   if none is, one arrives with the next exchange — the daily one is jittered per tenant,
   so it is not immediate, and an administrator can press **Send now** under *Exactly what
   would be sent* to run it at once. If this instance has more than one tenant, check the
   tier for **the tenant you are looking at** — one tenant with sharing off reads grey
   while another on the same container reads dates and answers. If
   `COMMUNITY_SHARING=false` is set, the page says so and names the file; the override
   wins until it is removed.
2. **The tier is on and it is still grey — is a library installed?** The page answers
   that before any log does: with the tier on, the banner above the Vulnerabilities
   column carries the corpus date when a library is installed and says it has none when
   there is none, and `GET /api/catalog` carries the same fact as `corpusAsOf` beside the
   rows it describes. The log says *why*. Read the lines the loader and startup write:
   `docker compose logs app --since 48h | grep -i "vulnerability library"`. Two of them
   are written at startup and nowhere else, so drop `--since 48h` if the container has
   been up longer than that.
   - `vulnerability library updated: epoch 0002, generated …` → a library *is* loaded, so
     with the tier on in step 1 this page should be answering; grey is then stale browser
     state, so reload. If the page still says nothing is answering, that is reportable
     state **H**.
   - `vulnerability library not updated: the corpus download did not complete …` → this
     container could not reach the published corpus. The line names the host it dialled.
     Check outbound access to that host from the container itself
     (`docker compose exec app curl -sSI https://<host>/`); a proxy, an egress firewall or
     a TLS interception middlebox is the usual cause. Nothing is broken in the meantime —
     the previous library keeps answering and the next exchange tries again.
   - `vulnerability library not updated: … does not match the digest its manifest states`
     or `… is not the one the exchange pointed at` → the download did not survive the trip
     or the published epoch is corrupt. **This is refused on purpose:** nothing was
     imported, the library still answers from the epoch it had, and a wrong answer is
     never preferred to a stale one. If the same line repeats for more than a day, that is
     reportable state **I** — the corrupt epoch is ours to fix, not yours.
   - `vulnerability library not updated: the exchange named a corpus link this container
     refuses …` → the link was not `https`, or named a host this container will not dial
     (loopback, link-local). Reportable state **I**.
   - `vulnerability library not updated: the corpus link points somewhere this container
     refuses: …` (or `redirected somewhere …`), ending `it resolves to 127.0.0.1, which is a
     loopback address` or another such address → this container's DNS gives the store's name
     an address inside the container or its host, so nothing was dialled. See what it is told
     (`docker compose exec app getent hosts <host>`), then check the container's DNS server,
     its hosts file, and any DNS filter that answers a blocked name with `127.0.0.1` or
     `0.0.0.0`. Then use Settings › Data Sharing › **Send now**. If the DNS is right, or the
     line does not say `resolves to`, that is reportable state **I**.
   - `vulnerability library not updated: the corpus link redirected more than 3 times` →
     something kept sending this container on and never to the file, usually a proxy or a
     captive portal that answers in the store's place. Fix that, then **Send now**. With
     nothing of the kind in the way, it is reportable state **I**.
   - `vulnerability library not updated: the exchange named a corpus with no signature`
     (or `… no link to download it from`, `… whose signature is not a sha256 digest`, or
     `… is a str and the format states an object`) → the exchange answered with a corpus
     pointer this container could not use, so nothing was downloaded. Nothing is broken
     here either; it is reportable state **I**, and the line names which half was missing.
   - `… matches the digest its manifest states but is not UTF-8 text` → the published
     object arrived intact and is not the text the format states. Refused for the same
     reason a digest mismatch is: reportable state **I**.
   - `vulnerability library updated: … ; 1 object(s) this container does not read were
     passed over (verdicts.jsonl.gz) …` → **not a fault.** The published corpus grew an
     object this build is too old to read, and the rest of the epoch imported normally.
     The format grows additively by design; upgrading the image is what starts reading it,
     and nothing is wrong until you want what that object carries.
   - `the corpus is published as format 'epoch/2' and this container reads 'epoch/1';
     update the container` → exactly what it says: the published format moved ahead of
     this build. Settings › Support shows the build; upgrade the image.
   - Any other line that starts `vulnerability library not updated: the corpus bundle`,
     `… the corpus download`, `… the corpus manifest` or `… epoch 0002's` → what arrived is
     damaged, is not in the published format, or is larger than a published library should
     be: in bytes once unpacked, in lines, in the ids its rows name, or in a count. The rest
     of the line says which. **This is refused on purpose**, before it can use up the
     container's memory: nothing was imported, and the previous library keeps answering. If
     the line says `is not a readable bundle`, the download may have stopped part way or been
     changed on the way here: look for a proxy or gateway that limits or rewrites downloads,
     then try again with Settings › Data Sharing › **Send now**. For the others there is
     nothing to change on this container. A line that repeats for more than a day is
     reportable state **I**.
   - `vulnerability library could not be stored; this process keeps its previously loaded answer`
     → the database rejected the import transaction. Check `docker compose logs db`,
     database availability and available volume space, then use Settings → Data Sharing →
     **Send now** to retry. The exchange log may say sent: that proves the upload succeeded,
     not that corpus storage did. If testing `VULN_RELEASE_RETENTION=true` (#621), retained
     releases also consume space and do not yet prune. Leave that development setting off
     in production; turning it off stops accumulation but does not reclaim retained rows.
     Do not delete the active library or evidence to make an update appear successful.
   - `the stored vulnerability library could not be read (epoch 0002): …` → this
     container holds an epoch it can no longer read. **It is written once, at startup, and
     never again** — `--since 48h` will not find it on a container that has been up
     longer, so search the whole log
     (`docker compose logs app | grep -i "stored vulnerability library"`) before
     concluding there is no line. It means the stored rows moved after they were imported
     and verified: a database restored from a different build, or a row edited by hand.
     Every app reads *not assessed* until an epoch with a different signature is published
     and imported, which is the next day the published corpus moves; restoring a matching
     backup is the fix if you have one. If a restart writes it again after a day of
     succeeding exchanges, that is reportable state **H**, and include it — it names the
     epoch.
   - `vulnerability library loaded {"epoch_id": "0002", "corpus_as_of": "2026-09-11", …}`
     → the line startup writes when this container read back the epoch it already held.
     Not an exchange and not an import: it names which epoch is answering and how old it
     is, and on a container that downloads nothing it is the only library line there is.
     With the tier on in step 1, this page should be answering.
   - **no line at all** → three different silences, and the banner in this step's first
     sentence tells them apart. A library *is* installed and this is the ordinary day: an
     exchange whose signature has not moved downloads nothing and says nothing at the
     default log level; a restart is the exception, and writes the `loaded` line above.
     Or no library is installed, and then either no exchange has completed since the
     container started — Settings › Data Sharing shows the last exchange and its outcome,
     and `failed` there is an exchange problem rather than a corpus one, with its reason
     printed beneath it (step 6) — or the exchanges are succeeding and naming no corpus
     at all, which is the paragraph below.

   **Succeeding exchanges and no library.** The production service publishes a library
   each day, and an instance on the default address receives it with its daily exchange, so
   this is not the ordinary state there. No log line explains it: an exchange that answers
   without naming a corpus is silent by design. Check two things. First, search the whole
   log for `the stored vulnerability library could not be read`: an epoch this container
   holds and cannot read looks exactly like this, and is reportable state **H**. Second,
   check `SHARING_ENDPOINT`: a collector other than the default may publish no library,
   which is a valid answer and nothing to fix in the container. If neither explains it,
   and Settings › Data Sharing shows rows reading `sent` for more than a day with no
   library line in the log, that is reportable state **I**. Rows reading `failed` are a
   broken exchange instead: step 6.
3. **A date is on the banner, and every app under it says *outside the corpus*.** Not the
   same fault as grey, and usually not a fault at all. The container stores each build's
   answer beside the build and re-judges when a new corpus arrives: the exchange that
   imports a corpus runs that pass for every organization on the box before it returns
   (#554), so on the ordinary day the pass is seconds behind the corpus line in step 2.
   `docker compose logs app | grep "re-judged after import"` shows it — one
   `vulnerability answers re-judged after import` line per organization, carrying `builds`
   and `apps`. In those seconds, and for as long as that line is missing, apps read
   **outside the corpus** rather than keeping yesterday's numbers under today's date. That
   is deliberate: a count from one corpus shown under another's date is a wrong answer that
   looks right, and this one corrects itself. A line reading
   `vulnerability answers NOT re-judged after import` names an organization whose pass
   failed, with the reason after it; that organization clears within the hour (the
   patch-catalog job re-judges every organization hourly), and sooner for a Mac that checks
   in — that Mac. A build one
   Mac's check-in judged does not answer on the others until the hourly pass copies it
   across, which that pass does every run. Two ways to stop waiting:
   - `docker compose logs app --since 2h | grep "vulnerability answers refreshed"` — the
     line the pass writes, carrying `builds` (how many it re-judged) and `apps` (how many
     app rows it copied onto). A line since the corpus line in step 2 means both halves have
     run, and amber on a build is then that build's real answer: the corpus did not assess
     it. `builds=0` with a non-zero `apps` is the normal repair line — a check-in judged the
     builds first and this pass carried the answer to the rest of the fleet. **No line at
     all** is not proof the pass did not run — it writes nothing when nothing moved, which
     is the ordinary hour. Do not wait on it: use *Refresh* below, which runs the same pass
     now, and judge by what the page says afterwards;
   - Devices › Applications › **Catalog** › *Refresh* re-judges this organization now:
     every app version it holds, whatever the device filter above the list says, and
     without asking Jamf or LoonSec for anything. The button is shown only to a role that
     may sync a catalog (`patch:catalog-sync`: Analyst and Administrator). **No button
     there** means this account is a Viewer or an Auditor: ask an Analyst or an
     Administrator to press it, or wait for the hourly pass. What it says when it finishes:
     - *Re-judged N app versions of this organization.* — the pass ran and the list was
       read again, so what the list says now is the answer;
     - *Nothing to re-judge: this organization has no app versions in its catalog yet.* —
       no device has been processed for this organization, so there is nothing for a
       corpus to answer about. § 2 is the path for a sweep that reports nothing;
     - *The catalog could not be re-judged, and this instance gave no reason …* — the press
       did not finish, and the list still shows the last pass's answers. If the page itself
       still loads, `docker compose logs app --since 10m | grep "/api/catalog/refresh"`
       finds the press: a `request failed` line there carries the exception that stopped
       the pass. The same line on a second press is reportable state **H**; include it;
     - *Insufficient permissions* — this account's role changed after it signed in, so the
       page still offered the button. Reload the page; the button goes with the permission.

     Jamf Patch's **Sync now** is a different control: it reads Jamf's patch catalog first
     and then re-judges only the rows that catalog or the corpus moved since they were
     judged, so it does not stand in for this button in step 4.

   If an hour has passed, the log shows the pass running, and the same builds still read
   amber, that is reportable state **H**.
4. **One app, and only that one, says *outside the corpus* after every refresh.** Look for
   `the stored vulnerability answer for v1:… could not be read` in the app's log. That line
   means this container declined to trust a stored answer it could not parse — the row was
   written by a copy out of a corpus the container had already verified, so seeing it means
   the stored row changed underneath the container (a restored backup from a different
   build, a hand-edited row). The app reads **outside the corpus** until the next judge pass
   rewrites it, which the *Refresh* button above does immediately. If it comes back after a
   refresh, that is reportable state **H**, and include the line — it names the build key.

   **No such line, and the app was renamed or is a second copy** ("Google Chrome 2.app", or the
   old name of an app its vendor renamed). A changed name does not lose the answer: the container
   also looks the build up by its bundle ID and version, under the names Jamf lists for them. To
   see why this one still has none, open Devices › Applications › **Jamf Patch**, search for the
   app's bundle ID, and open every title that shows it. On each, find the installed version in the
   version table and read its **Vulnerability** column:
   - **No title lists that exact version**: there is nothing to match it to, and amber is the
     answer. Compare the whole version, not only its first numbers.
   - **One title has an answer and another says the version is not in the corpus, or their answers
     differ**: two products share the bundle ID, and the container does not guess which one this
     Mac has. Amber is deliberate here.
   - **Every title that lists the version gives the same answer**, and the app still reads amber
     after *Refresh*: that is reportable state **H**. Include the app's name, bundle ID and version.
5. **The date on the banner is old.** The container **reports** the corpus generation
   date; it does not judge it. There is no staleness threshold to fail — the published
   format does not set a cadence, so any number this container invented would be a
   guess — and the date is shown precisely so the decision is the operator's. What it
   means: everything green was checked *as of that date*, and a finding published since is
   not in the answer yet. If the date has not moved for several days while the exchange is
   succeeding, step 2's log lines say why; if they say `updated` with an unmoved date, the
   published corpus itself has not moved, which is reportable state **I**.
6. **Settings › Data Sharing says the last exchange *failed*.** If nothing ran on its
   clock at all — no exchange, ever, not even a failed one — check `scheduler_enabled` on
   the `starting` line first (`docker compose logs app | grep starting`):
   `SCHEDULER_ENABLED=false` makes this container web-only (§3), and **Send now** below is
   the only way an exchange runs while it is off. The reason is printed beneath *Last
   exchange*. It names the host the container dialled — `api.next.loonsec.io`
   unless `SHARING_ENDPOINT` is set, in `.env` or a hosted pod's template — and ends with
   how many times the run tried. **Send now**, in the same page's *Exactly what would be
   sent* box, runs an exchange on demand and shows the row it wrote, so each check below
   can be proved fixed in a click instead of a day. To see who answers at that address
   from inside the container — it sends `{}`, nothing of the fleet:

   ```bash
   docker compose exec app python -c 'import sys, urllib.request as u, urllib.error as e
   try: print(u.urlopen(u.Request(sys.argv[1], b"{}", {"Content-Type": "application/json"}), timeout=10).status)
   except e.HTTPError as x: print(x.code, x.read().decode()[:200])' https://api.next.loonsec.io/v1/exchange
   ```

   The collector answers that with `400 {"error": "unsupported contract"}`; any other
   answer is not the collector. The address at the end of the command is the default: an
   instance with `SHARING_ENDPOINT` set probes that value instead, whole — the
   container posts to it exactly as set and adds no path.
   - `The collector at api.loonsec.io answered HTTP 403` → that name is not the collector yet: until LoonSec reclaims
     it, an older account's API answers there. An image built before 2026-09-25, whose
     default was that name, or a `SHARING_ENDPOINT` set to it, reads this on every
     exchange. Set `SHARING_ENDPOINT` to `https://api.next.loonsec.io/v1/exchange` or
     update the image. Nothing is lost: each day's snapshot replaces the last in full, and
     the first exchange at the right address reads `sent`. From `api.next.loonsec.io` the
     same line is reportable state **M**. From any other host, a `403` or `404` means
     there is no collector at that path: check `SHARING_ENDPOINT`.
   - `Could not connect to <host>: …` → the container could not reach the host at all,
     and the text after the colon says how. `The endpoint's host name did not resolve` is
     DNS — `docker compose exec app getent hosts <host>` prints nothing when the container
     cannot resolve it. `Connection refused` is nothing listening at that address.
     `TLS certificate verification failed` is something between this container and the
     collector presenting its own certificate, usually a TLS-inspecting proxy: exempt the
     host from inspection. `Connection failed` is none of those three: check egress to
     that host.
   - `No answer from <host> within 10 seconds.` → an egress firewall dropping the
     connection, or the collector down; the probe above tells them apart. An air-gapped
     instance with sharing on reads this every day, and that is a supported configuration.
   - `<host> answered 200 with a body that is not JSON …`, or `answered HTTP 302`
     (*Something other than the collector answered …*) → a proxy or a captive portal.
     The probe above shows who. An answer that arrives compressed reads as not JSON too:
     the container asks for a plain one and never unpacks it.
   - `<host> answered with more than 8 MiB …` → usually the same, and the probe above shows
     who. The container stops reading there and keeps none of it. If the probe gets the
     collector's own `400`, this is reportable state **M**.
   Response text, redirect targets and raw transport exceptions are withheld from the
   share log, because they can echo what was sent. The probe above prints what answers
   at that address to a body of `{}`, which carries nothing of the fleet.
   - `answered HTTP 400` or `answered HTTP 413` (*The collector refused what this
     container sent. Report the status to support (state M).*) → reportable state **M**:
     the container built something the collector will not take, which is ours to fix.
   - `answered HTTP 429` or `answered HTTP 5…` (*The collector is throttling or
     unavailable …*) → nothing to fix on this side; the next exchange tries again. The
     same line for more than a day is reportable state **M**.

7. **A build says how many findings it has, and the line beside it says *updating to
   …: not in the corpus of …*.** That line is the answer for the release **Jamf calls
   latest for the named title**, not for the build you are looking at, and it means the corpus holds no row
   for that release — nobody assessed it. It is deliberately not rendered as *closes all
   of them*: an update whose target nobody looked at buys an unknown, not a clean bill,
   and a missing row is never upgraded into one. Nothing is broken and there is nothing
   to fix in the container. Two things tell the ordinary reading from a fault:
   - each line names its own title and latest release; the reference title comes first.
     An in-branch title can name a different release. The release is often newer than
     anything the corpus has had time to assess — the corpus is dated on the banner, and
     a release published after that date cannot be in it. Wait for the corpus to move;
   - if the release is *older* than the banner's date and the same line survives a
     *Refresh* (step 3), the corpus skipped that build. That is ours, not yours:
     reportable state **I**, and include the app name, the installed version and the
     release the line names.

   A build with no line at all is not this: the line is printed only beside a **covered**
   build whose target was actually looked up, so a grey or amber build (steps 1–4), a build
   already on the latest release, and a build Jamf lists no title for all show nothing. So
   does **every** build for a while after the upgrade that added this line: the lookup is
   set up when the row is re-matched against the Jamf catalog, which happens on its own the
   next normal catalog refresh or device sweep. A release nobody looked up is never dressed as one the
   corpus has no row for, so the absence is the honest state and not a silent failure. To
   stop waiting, use Devices › Applications › **Catalog** › *Refresh* (step 3) — it
   re-matches every row, and the lines appear on the next page load.

8. **The Devices list's *Apps with findings* column disagrees with the Mac's own page.**
   The two numbers are read off the same rows — the copy of the answer that sits on that
   Mac's own app rows ([`vulnerabilities.md`](vulnerabilities.md) §4f) — and both count
   **apps**, never findings added up across them, so *1 (0 KEV) · 2 outside* in the column
   and *1 app with findings · 0 on KEV · 2 outside the corpus* on the page are the same
   sentence twice. A disagreement is therefore two reads taken at different moments rather
   than two answers, and something moved between them: the hourly pass copied a build's
   answer onto this Mac, or the Mac itself checked in. **Reload whichever page you opened
   first.** If they still disagree, it is step 3's lag seen one surface over — the copies on
   this Mac have not been rewritten yet — and it closes the same two ways: the hourly
   refresh, which Devices › Applications › **Catalog** › *Refresh* runs now, or that Mac's
   next check-in. A disagreement that survives both, on a reloaded page, is reportable
   state **H**; include both numbers and the Mac's serial.

9. **A finding stopped being counted for a Mac that still has the app.** If no finding was ever
   recorded, check **Findings first checked** on the device page first (§ 18 step 12). Each finding is kept as
   a row with the date it was first detected, and every one that stops names its reason and the
   next check: `3 finding(s) on mac-014 now read resolved (corpus_withdrawn): the corpus epoch
   this container has loaded no longer lists them for a build the Mac still carries, which is not
   the same as fixed — check the epoch loaded and that the tier is still on (Devices ›
   Applications › Catalog)`. The others are `build_changed` (check the build on the Mac) and
   `app_removed`. `device_departed` means the Mac’s seven-day departure period ended,
   not that the vulnerability was fixed. In Connections, expand the sweep’s run log:
   its census line reports how many findings closed on Macs that left the fleet and
   explains that last detected remains the Mac’s last observation. A scoped or incomplete
   sweep can finish an already established departure period; it cannot establish a new
   departure. If unexpected, check the Mac’s presence in Jamf and run an unscoped device
   sweep; a returning observation can reopen its findings. A withdrawal is not a fix, and a
   later epoch reopens the row on its first date
   — Jamf's inventory clock, never the CVE's publication. One Mac's rows, by serial:
   ```bash
   docker compose exec -T db psql -U looninspect -d looninspect -c \
     "SELECT carrier_key, finding_id, first_observed_at, resolved_at, resolved_reason FROM device_findings
        WHERE device_id = (SELECT id FROM devices WHERE serial_number = 'C02XXXXXXXXX');"
   ```

**H.** A corpus has arrived on this container, this organization's tier is not `off`, and
the pages still do not answer from it — either they say nothing is answering (grey,
including an epoch the container holds and cannot read), or a *Refresh* leaves builds the
corpus should know reading **outside the corpus** (amber). Report the library
log line, any `vulnerability answers refreshed` or `stored vulnerability answer … could
not be read` lines, the tier shown on Settings › Data Sharing, the build (Settings ›
Support), and `GET /api/catalog` — the response carries `corpusAsOf` beside the rows it
describes, and a `null` there with the tier on is the defect. A `null` with the tier
**off** is step 1, not a defect.
**I.** The published corpus is refused, unreachable, unchanging, or never arrives while
exchanges read `sent`. Report the exact log line if there is one (it names the epoch and
the state), the build, and roughly when it started.
**M.** The exchange reads `failed` for a reason on the collector's side: a `400` or `413`,
a `429` or `5xx` for more than a day, a `403`/`404` from `api.next.loonsec.io`, the
production collector, or more than 8 MiB where step 6's probe gets the collector's own
answer. Report the reason printed under *Last exchange* (the same sentence is the `error`
field of that row in the share-log download), when it started, the probe's answer from
step 6, and the build (Settings › Support).

### Development preview: tenant-selected intelligence (#621)

This applies only when `VULN_TENANT_SELECTION=true`; leave it off in production until
release validation is complete. All workers must use the same setting.

- **“Intelligence update could not be assessed; this organization's previous answers
  remain selected.”** In `docker compose logs app`, inspect the accompanying database
  error. Check database connectivity and free storage, then use **Settings › Data Sharing
  › Send now** to retry. The accepted contribution receipt is already saved. The prior
  selected corpus and its date keep answering; a newer download alone does not select it.
- **Inventory, re-emission or posture capture waits during an update:** the preview
  serializes these writers with corpus assessment for the organization. Let the current
  update finish and check database activity, free storage and the container logs if it
  stalls. Local tests have observed a 144-second first assessment at 1,000 synthetic
  devices, mostly in the installed-app copy statement; see the
  [validation record](vulnerability-scale-validation.md#concurrent-correctness-and-latency-follow-up).
  This is not an expected production duration or a timeout recommendation. Avoid repeated
  manual refreshes while diagnosing a slow pass. Read-only vulnerability pages keep one
  committed answer/date snapshot per request; reloading after a successful update shows
  the new release. A re-emit can cross releases between batches, but each event's date
  must agree with its answers. Report mixed pairs with the build and operation time.
- **No assessment after enabling the preview:** use **Devices › Applications › Catalog
  › Refresh** to assess a migration-granted release. If this organization had no grant,
  use its permitted contribution exchange first. Another organization's download does
  not grant access. Do not enable sharing on behalf of an opted-out organization.
- **A date stays old after sharing is turned off:** expected in this preview. The held
  release still assesses local inventory and displays its original date; no new delivery
  is implied. An older feed, missing coverage or incomplete IDs do not prove remediation.
- **“The selected intelligence is missing. Restore the database backup and contact
  support.”** This organization's selected intelligence names a release the database
  no longer holds. Every request that reads vulnerability answers is refused with this
  sentence (HTTP 503): Devices, a device's page, Devices › Applications, the Catalog and
  its Refresh, Posture › Vulnerabilities, saving a patch plan, and the Fleet migration
  list. Devices › Applications and a device's **Update this device** show the sentence.
  The Devices list, the Catalog and the other pages show their usual could-not-load
  message. `docker compose logs app` carries the sentence on a line of its own once per
  container start, and a Jamf sweep that meets it ends `failed` with the sentence as
  the run's error. Pages that do not read vulnerability answers keep working. Neither
  the application nor the manual cleanup below can remove a selected release, and no
  automatic pruning is enabled in this preview. So the database was changed outside the
  application, almost always by a restore that brought the selection back without the
  release.
  1. Check how the database was last restored. The restore in
     [`operations.md` §3](operations.md#3-restore) loads a complete `pg_dump` with
     `ON_ERROR_STOP=1`, and it cannot produce this state. These can: a data-only
     restore, a restore with triggers disabled, a restore that carried on past an
     error, or a dump that left out the vulnerability-corpus tables.
  2. Restore a complete backup taken before the problem, as `operations.md` §3
     describes, with the same `ENCRYPTION_KEY`. Do not delete the selection, point it
     at another release by hand, or substitute another organization's grant: this
     organization's assessments and their history name that release.
  3. The database was never restored, or the sentence is still there after a complete
     restore: contact support with the build (Settings › Support), when it started, and
     the log line.
- **“The corpus operation has no matching organization context. Retry from the intended
  organization; if it repeats, contact support.”** It is answered the same way (HTTP 503,
  logged once). It means a request's organization and its database session disagreed,
  and nothing an operator configures causes that. Retry once from the intended
  organization. If it repeats, stop the affected operation, keep the logs, and contact
  support with the build and the page or action that showed it.

Assessment-only entries in **Devices › Device history** keep the last inventory observation
time and show a separate assessment time. They do not mean the device checked in again
or a finding was remediated. Expand **Recorded assessment evidence** for the release and
per-build counts/clocks; incomplete ID lists are explicitly marked.

If an intelligence update fails while saving assessment history, check the container log
and database connectivity/free storage, then retry **Send now**. History and answers roll
back together with selection; the previous release keeps answering. An unchanged sweep
should not add another identical assessment. Older observations without provenance remain
unrecorded rather than being reconstructed using today's feed.

A downgrade message saying **“Assessment history exists … downgrade would lose evidence”**
is deliberate. Keep the schema or restore a complete pre-upgrade backup. Do not delete
history to make the downgrade succeed.

### Manual cleanup of unacquired intelligence

Cleanup is optional and never scheduled. It preserves the active library, all acquired
releases (including rollback options), selections and historical evidence. Commercial
expiry or disabling sharing does not make a tenant's releases eligible for cleanup.

1. Choose a past cutoff with an explicit timezone. It means **first loaded locally before
   this time**, not the intelligence source date. Preview from the deployed app image:

   ```bash
   docker compose exec app uv run --frozen --no-sync --no-dev python -m app.core.vuln_pruning --before 2026-09-01T00:00:00Z
   ```

2. Read the examined, protected and eligible counts. **Preview only; nothing deleted**
   means no cleanup was applied. Zero eligible releases can mean every old release is
   active or acquired; it does not indicate a broken command. The preview takes the
   corpus import lock but changes no data. Acquisitions can change eligibility afterward.
3. To remove eligible releases, rerun the command with `--apply`. The command checks
   protection again and commits all deletions together. No database-owner or RLS bypass
   privilege is needed beyond the application's normal database role. Run during a quiet
   period: cleanup waits up to five seconds for database locks and holds the import lock
   until it finishes; total cleanup duration has not been benchmarked.
4. **Corpus cleanup failed:** check database connectivity and the configured role's
   permissions, wait for imports or assessments to finish, and retry the preview. A
   database error rolls back the cleanup transaction. If the connection was lost during
   commit, rerun the preview to establish what remains before retrying `--apply`.
5. For the agreed **30-day acquisition policy**, add `--retire-acquisitions` to the preview,
   inspect its additional acquisition counts, then add `--apply` to perform it. Without
   this extra flag the command continues to remove only orphans. All workers must be on
   the new version before retirement. Example preview:

   ```bash
   docker compose exec app uv run --frozen --no-sync --no-dev python -m app.core.vuln_pruning --before 2026-09-01T00:00:00Z --retire-acquisitions
   ```

   Only acquisitions older than **both 30 days and the supplied cutoff** can be retired.
   Current and immediately previous selected releases remain protected, even after expiry
   or consent withdrawal. The active global library also stays. Acquisitions and orphaned
   bytes are cleaned in one transaction; historical assessments are not deleted.
6. **An old acquisition stays protected:** its tenant may still need the current or previous
   selection. An upgraded selection with no recorded previous digest conservatively keeps
   all acquisitions until a successful transition records the pair; nothing is guessed from
   download order. A first-ever selection uses that same conservative rule. Another tenant
   may also still need the shared bytes after your tenant's acquisition is retired.
7. **A retired release cannot be selected:** complete a new authorized delivery before
   using it again. Shared local storage is not a grant. Historical assessment evidence still
   shows what that release reported, but it cannot reassess new inventory without the corpus.
   If a failed cleanup or lost connection makes the result uncertain, preview again before
   retrying. Logical deletion does not promise an immediate reduction in database file size.

## 6. "The Jamf Patch table is empty, or it stopped refreshing"

The patch catalog is the list of titles every Applications surface is matched against. It
is one list for the whole container — not per connection and not per organization — and
it refreshes hourly on its own. **Devices › Applications › Jamf Patch** shows it, with a
**Sync now** button that performs the same refresh immediately. By default the refresh dials
a public Jamf server without your credentials. If `JAMF_PATCH_BASE_URL` names a private mirror,
check that mirror’s authentication and access requirements as well as connectivity. The first
probe below targets the public default, and its success does not verify a configured mirror; the
second asks the configured address.

1. **Untick *Only titles with devices*, then press Sync now and watch the table's *Synced*
   column.** The box is ticked by default and hides every title whose *Devices with app*
   reads 0, which on a pod before its first device sweep is every title: the table then
   says *No title has a device yet. All … are hidden*, and that is the checkbox, not the
   catalog. Only *No Jamf Patch titles synced yet.* means the catalog itself is empty. If
   the row dates move, the refresh works and the catalog is current; a table that still
   says *No Jamf Patch titles synced yet.* after a refresh that reported no error is
   reportable state **J**. The first press on a freshly started container is the slow one
   — the whole catalog is fetched title by title and takes minutes, not seconds, and
   nothing on the page cancels it. Let it finish.
2. **A line appears under the button: a sentence beginning *The Jamf patch catalog cannot
   be refreshed*, or the bare *Sync failed. Try again.*** These are two states. The sentence
   means the press reached this container and the container could not read the catalog;
   it is the whole reason, and the same line is in the container log, where the hourly
   refresh writes its own copy — one line, no traceback — when it is the one that fails.
   The bare line means the page was given no reason: the press never reached this
   container, or what came back was not this container's answer. The container log tells
   the two apart. Three different things in that log can carry the reason — the sentence
   itself, the hourly job's name (`hourly_jamf_patch_sync`) and the button's own path
   (`/api/jamf-patch/sync`) — and they spell the catalog three ways, so match all three
   rather than the sentence alone:

   ```bash
   docker compose logs app --since 1h | grep -iE 'jamf[ _-]patch'
   ```

   In the shipped stack each log line is one JSON record with its traceback, when there is
   one, inside it, so a matching line carries its own reason rather than pointing at
   something above it. Most of what comes back is `"message": "request"` for
   `/api/jamf-patch/titles` — the page reading the table. These are the lines that answer
   this step. The first four are the sentence, the same under the button and in the log:
   - `The Jamf patch catalog cannot be refreshed: JAMF_PATCH_BASE_URL is set to …` → this
     container was started with that variable holding something that is not an address.
     On the shipped stack it comes from the `.env` beside `docker-compose.yml`; anywhere
     else, from the environment the container is started with. Remove it to use the
     default (`https://jamf-patch.jamfcloud.com/v1`) or correct it, then
     `docker compose up -d`. Nothing was written in the meantime — whatever catalog the
     container already had still answers.
     The value itself is withheld because a private mirror address can contain credentials.
   - `The Jamf patch catalog cannot be refreshed: jamf-patch.jamfcloud.com did not answer
     (ConnectError: …)` — or `ConnectTimeout`, `ReadTimeout`, `ProxyError` in the brackets
     → this container could not reach the patch server: the name did not resolve, or a
     proxy, an egress firewall or TLS interception stood in the way, and the words in the
     brackets are the operating system's own and say which. When `JAMF_PATCH_BASE_URL`
     holds a username, password, query or fragment, the brackets hold the name alone, such
     as `(ConnectError)`, so that no error's words can repeat them; the second probe below
     prints those words in your own shell. Check `JAMF_PATCH_BASE_URL` and
     ask the container itself. The shipped image carries no `curl`, so ask with Python,
     which honours the same `HTTPS_PROXY` the app does:

     ```bash
     docker compose exec app python -c "import urllib.request as u; r = u.urlopen('https://jamf-patch.jamfcloud.com/v1/software', timeout=15); print(r.status, r.read(60))"
     ```

     If `JAMF_PATCH_BASE_URL` names a mirror, ask that address instead. This probe reads it
     from the container's own environment, so nothing in it is typed on your command line,
     and it fetches with the app's own HTTP library:

     ```bash
     docker compose exec app uv run --frozen --no-sync --no-dev python -c "import os, httpx; r = httpx.get(os.environ['JAMF_PATCH_BASE_URL'].rstrip('/') + '/software', timeout=15); print(r.status_code, r.content[:60])"
     ```

     `200 b'[{"…` is the catalog, and the next press will work; anything else is the
     network's answer, in the same words the sentence used when it carried them — fix
     that, not the app. The
     sentence says what it leaves behind, and it is true: nothing was written, the titles
     already synced keep answering, and the hourly refresh keeps trying. (The hourly
     refresh prints the sentence rather than a traceback for the same reason the button
     does; a container started before this change prints `Job "hourly_jamf_patch_sync
     (trigger: cron…)" raised an exception` and a traceback ending in one of those names
     instead, and the probe above is the same.)
   - `The Jamf patch catalog cannot be refreshed: jamf-patch.jamfcloud.com answered 503
     instead of the catalog` (any status) → the host was reached and something there
     refused. Two causes, told apart by where the address opens: an outage at Jamf
     refuses your own browser too, and clears on its own — wait, then press again; a
     status the probe above gets from the container while the same address opens from
     your browser is a proxy answering in Jamf's place, and its allow-list needs the host.
   - `The Jamf patch catalog cannot be refreshed: jamf-patch.jamfcloud.com answered, but
     not with the catalog` → something between this container and the host — a proxy or
     a captive portal — put a page where the catalog should be. The probe prints the first
     bytes of what it got; `<html` or `<!DOCTYPE` names the proxy, and the fix is on it.
   Catalog diagnostics and patch-plan source links omit URL userinfo, query and fragment.
   The deployment still uses its original configured URL for fetching. A link that needs
   authentication or query routing may therefore stop at the mirror's public address;
   check that configuration privately. An unparseable source URL is withheld entirely.
   Older plan snapshots remain stored unchanged, while API/PDF/AI presentation applies
   this rule. The report checksum covers the sanitized displayed body; see
   [patch-plan report integrity](application-patch-plans.md#auditor-pdf-and-api).
   - `"message": "request failed"` with `"path": "/api/jamf-patch/sync"`, or
     `Job "hourly_jamf_patch_sync (trigger: cron…)" raised an exception`, ending in a
     traceback that is not one of the connection names above → a failure of a kind the
     sentences do not cover. That it reaches you as a traceback rather than a sentence is a
     gap on our side, not a second fault on yours: reportable state **J**, with that line.
   - `"message": "request"` with `"path": "/api/jamf-patch/sync"`, `"status_code": 200`
     and a `duration_ms` in the minutes → the refresh **finished here**; whatever gave up
     was between the button and this container. The button sends no timeout of its own and
     the shipped stack has no reverse proxy, so this is something you put in front of it.
     Reload the page — the *Synced* column will have moved.
   - `jamf patch catalog synced` and nothing else → the hourly refresh is completing. If
     the page, with *Only titles with devices* unticked, still says *No Jamf Patch titles
     synced yet.*, that is reportable state **J**.
   - nothing for `/api/jamf-patch/sync` at all — only the page's own `titles` reads, or no
     output whatever → the press never reached this container, and no hourly refresh has
     completed since it started either. The job runs at the top of each hour and not at
     startup, so *No Jamf Patch titles synced yet.* is expected for up to an hour after a
     restart — but a press that leaves no line is not. Check that the app is reachable from the browser's
     own machine (`curl -si $BASE/api/health`) and what sits in between; a press that
     still writes nothing while health answers is reportable state **J**.
3. **The table has rows and one title you expect is missing.** Untick *Only titles with
   devices* and search again: with the box ticked, a title no device has is not listed,
   and a search that finds only such titles says how many the box hid.
   - The title is there once unticked, and reads 0 under *Devices with app* for software
     you know is on your Macs → this is not a refresh problem. About 120 catalog titles
     are never matched to an installed app — device-level (*Apple macOS …*), version-only,
     and the attribute-only titles Jamf publishes no bundle identifier for
     ([`jamf-patch-matching.md`](jamf-patch-matching.md) §3) — so they read 0 on every
     fleet. A title that IS matched against and still reads 0 is step 6.
   - The title is missing with the box unticked → a title whose definition the server
     refused is skipped for that refresh and fetched again at the next one, so a gap that
     closes by itself is working as designed. A title that is published by Jamf and still
     missing from the unticked list a day later is reportable state **J**.

4. **Settings › Data Sharing lists half the fleet as software no public source knows.**
   That list calls a title unknown when no Jamf Patch title matches any of its builds and
   the loaded vulnerability epoch names none of them — so with **0 Jamf Patch titles synced
   only the vulnerability library can make a title known**, and most of a fleet reads
   unknown on a container whose catalog never synced. That is this section, not the list: it
   states both counts (*… checked against N Jamf Patch titles and M vulnerability-library
   titles*) so you are not left guessing which source is absent. Work steps 1 and 2 above
   and the list shrinks to the fleet's real long tail on the next page load. Three
   neighbours of that state, all three legible rather than blank:
   - **Empty, with both counts 0** → nothing has been matched because nothing has been
     collected: a candidate needs an installed app to be a candidate of. Sweep a connection
     (§2), then look again.
   - **Empty, with both counts above 0** → the list is right. Every title your Macs carry
     with a bundle identifier is software a public source on this container already names,
     and the exclude box needs nothing from it.
   - **One line where the panel was: *Match counts and candidates could not be loaded…*** →
     the read behind the panel failed, so no count under the box is a statement about your
     fleet. The box itself is unaffected: patterns you type still save on blur, and the
     exchange still filters on them. `docker compose logs app --since 10m` carries the
     request to `/api/system/data-sharing/exclusion-candidates` and the reason it ended;
     reload the page to ask again.

   **Local AI ranking is absent or fails (#409).** The non-AI list above remains usable.
   Ranking appears for administrators when AI features and AI-inference consent are on
   and a saved Apple FM or OpenAI-compatible endpoint resolves entirely to local/private
   addresses. Save and test that endpoint under Settings › AI, then reload Data Sharing.
   Hosted endpoints, failed DNS, and mixed public/private DNS answers are refused before
   inventory is sent. The selector names the endpoint and model before the request.
   A connection error or malformed classification leaves exclusions unchanged; retry or
   use the existing candidates directly. The share log records `exclusion_ranking`, the
   model asked for and field names before sending; the audit log records
   `ai.exclusion-ranking.sent` with `ranked`, `unparseable`, or `error`. Neither log stores
   candidate labels or model text.
   An **AI estimate** is a suggestion, not proof that an app belongs to your organization.

5. **A title's app name reads *name from the patch definition*, or *No app name*.** Both
   lines are the page saying where the name under the title came from; neither is a fault
   and neither needs anything from you. Jamf publishes no app name on 513 of its 1,553
   titles — every versioned line, *Wireshark 4.2* among them — so LoonInspect reads one
   out of the `killApps` list in the title's own patch definitions and marks that it did.
   Nothing on a marked row is less trustworthy for carrying the marker: where a title
   names several apps for one bundle ID the first is taken, which can miss, and a name no
   Mac reports matches nothing — it can never make some other app's row answer
   ([`app-catalog.md`](app-catalog.md) §2a is the rule, and the marker's hover text is its
   short form). *No app name* means nothing names an app for that title at all; it still
   matches installed apps, by bundle ID and version, and only the name-keyed lookup is
   closed to it. A title showing neither line was stored before the rule existed — the
   next refresh (step 1) reads it once more and it gains one.

6. **A title from [`jamf-patch-matching.md`](jamf-patch-matching.md) §4a reads 0 devices for
   software you know is installed** — *my Python Mac reads absent*. Jamf detects those 182 titles
   with a script on the Mac rather than from the inventory it walks, and LoonInspect matches the
   inventory. Search **Devices › Applications** for the bundle identifier on the title's row:
   - **Listed** — a Mac reports an `.app` with that identifier (Firefox, Skype, PyCharm) and the
     title should match: a 0 after a sweep is state **J**'s last clause, with that identifier.
   - **Not listed** — the software is a command-line install, a framework or a daemon (Python 3,
     the JDKs, Jamf Connect Login), so the inventory has nothing to match and those Macs read
     absent until LoonInspect reads the attribute itself. Working as built.

7. **The table hasn't moved in over an hour, and nothing above explains it.** The hourly
   refresh runs on the scheduler; check `scheduler_enabled` on the `starting` line
   (`docker compose logs app | grep starting`) before reporting anything: a container
   started with `SCHEDULER_ENABLED=false` is web-only (§3) and runs no hourly sync at all,
   though **Sync now** (step 1) still refreshes it — the button calls the same work
   directly rather than through the clock.

8. **An application record says a Jamf title *could not be read, so its versions are
   missing from this comparison*.** The record's last block compares the versions Jamf
   lists for each matched title with the builds the fleet runs, and it reads each title on
   its own. The titles that were read are still compared; the line names every one that was
   not, by name and title ID, and links it. Open that link: the title's page makes the same
   read (`GET /api/jamf-patch/titles/{id}`).
   - The title's page loads → the record's read failed in passing. Reload the record.
   - The title's page fails too → read what the container answered:
     `docker compose logs app --since 30m | grep '"/api/jamf-patch/titles/'`.
     - `"status_code": 404` → the catalog holds no title with that ID, although a build on
       this record is matched to it. Press **Sync now** (step 1) and reload the record; if it
       still names the title, that is reportable state **J**, with the title ID.
     - `"status_code"` of 500 or more, or `"message": "request failed"` with a traceback →
       the app failing the read: reportable state **J**, with that line.
     - `"status_code": 200` → the answer never reached the page; look at what sits between
       ([a proxy in front](#a-proxy-in-front-answers-for-itself)).
     - No line for the title at all → the read never reached this container: it was
       restarting or unreachable. Reload once `curl -si $BASE/api/health` answers.

**J.** A refresh that reports no error leaves the table saying *No Jamf Patch titles
synced yet.*, a title Jamf publishes stays missing from the list with *Only titles with
devices* unticked for more than a day, a press of **Sync now** writes nothing to the
container log while `/api/health` answers, a press answers *Sync failed. Try again.* and
leaves a `request failed` traceback that no sentence in step 2 covers, or — the one where
the sync did happen — a
title LoonInspect matches against still reads 0 devices after a sweep while **Devices ›
Applications** lists its bundle identifier (step 6), or a title an application record
cannot read answers 404 after a refresh or fails with a 500 (step 8). Report what the
*Synced* column shows, the bundle identifier and the title's name if that was the symptom
(the title ID for step 8), the output of `docker compose logs app --since 1h`, and the
build from Settings › Support.

## 7. "Jamf Pro webhooks are not arriving"

A webhook is Jamf Pro calling LoonInspect — `POST /webhooks/jamf/<id>` with the header
from **Set up** on the connection's Webhook collection ([`jamf-webhooks.md`](jamf-webhooks.md)
sets it up). A refused webhook is refused before any run exists, so the container log is
where it speaks: a `request` line for every callback that reached the app and, beside a
refused one, a line saying why. Every refusal answers Jamf Pro with the same `401`, on
purpose — a different answer per cause would tell a stranger which connection ids are
real — so the log is the only place that says which cause it was.

Make one happen first, so there is something to read: `sudo jamf recon` on a test Mac fires
`ComputerInventoryCompleted`. Then:

```bash
docker compose logs app --since 30m | grep -E 'webhooks/jamf|jamf webhook'
```

1. **Nothing at all** — no `"path": "/webhooks/jamf/…"` request line → the callback never
   reached this container. Check, in order:
   - the Jamf webhook's URL is the address **Set up** shows, character for character;
   - a Jamf Cloud instance calls from the internet, so the address must be a public name or
     address — not `localhost`, not a private address, not a laptop (the panel warns when
     it sees one);
   - a firewall or security group in front admits the addresses Jamf Cloud calls out from
     ([Permitting Inbound/Outbound Traffic with Jamf Cloud](https://docs.jamf.com/technical-articles/Permitting_InboundOutbound_Traffic_with_Jamf_Cloud.html));
   - the certificate: whether Jamf Pro accepts one it does not trust was not tested
     ([`jamf-webhooks.md`](jamf-webhooks.md) §1), so try a certificate from a public CA;
   - in Jamf Pro, the webhook is enabled and its event is `ComputerInventoryCompleted` or
     `ComputerAdded`.

   All of those right, and a `sudo jamf recon` still leaves no line → reportable state **L**.
2. **`"status_code": 401`** → refused for its credentials. The line beside it begins
   `rejected jamf webhook:`, says what to check in words, and carries a `reason`:
   - `no_header` — the request carried no `X-API-Key`. Its `presented` field says what it
     carried instead: `none` (the webhook's Authentication Type is *None*, or its header
     object names some other header), or an `authorization-…` scheme LoonInspect could not
     read. In Jamf Pro, set Authentication
     Type to **Header Authentication** and paste the header from Set up exactly as shown:
     `{"X-API-Key":"…"}`.
   - `wrong_secret` — the header arrived and is not this connection's secret. It was
     rotated after Jamf Pro's copy was pasted, or it came from another connection's Set up.
     Paste the current header into each Jamf webhook; if nobody holds it, **Rotate** and
     paste the new one ([`jamf-webhooks.md`](jamf-webhooks.md) §6).
   - `receiving_off` — **Turn on** under Set up.
   - `no_secret_set` — **Generate secret** under Set up, then paste its header into each
     Jamf webhook.
   - `not_a_jamf_connection` — the id at the end of the address is a connection that reads
     another MDM. Only Jamf Pro sends webhooks here: remove the address from the sender.
   - `connection_inactive` — Settings › Connections shows the connection inactive, and an
     inactive connection refuses every webhook.
   - `unknown_connection` — the id at the end of the address is no connection here: copy
     the address from Set up again. The endpoint is public, so a stranger's scanner earns
     this line too; a burst of it from an address that is not Jamf's is not your webhook.

   A `reason` that names a state the connection is not in → reportable state **L**.
3. **`"status_code": 422`**, beside `refused jamf webhook: the body is not a JSON object` →
   the header was right and the body was malformed, too deeply nested, or not a JSON object. In Jamf Pro, set the webhook's
   **Content Type** to **JSON**.
4. **`"status_code": 200`** → the webhook arrived and was accepted.
   - `jamf webhook event does not warrant a fetch; dropped by design`, with an `event` →
     an event LoonInspect does not act on; `ComputerCheckIn` above all (#76). Point the
     webhook at `ComputerInventoryCompleted` or `ComputerAdded`.
   - `jamf webhook carried no computer id; nothing to ingest` → the event named no
     computer with a valid decimal Jamf ID, so there was nothing to read. No run or inventory is written.
   - neither → it made a webhook run. **Set up** shows *Last webhook run* once the panel is
     opened again, and `GET /api/runs?trigger=webhook&pageSize=5` lists it; that run's
     `jobId` leads to its log (§0).
5. **`"status_code": 502`**, beside `jamf webhook accepted, but reading that computer from
   Jamf Pro failed` → the webhook was right; the read that follows it was not. The
   run's error names the operation and the next check:
   - anything on `/api/oauth/token` → the connection's credentials or base URL; **Test
     connection** on the connection checks both;
   - *Jamf Pro refused to read the computer a webhook named (403): the connection's API Role
     needs Read Computers. In Jamf Pro, open Settings → System → API roles and clients, add it
     to the role, then try again.* → the role your client is assigned to lacks `Read Computers`
     ([README §3](../README.md)). To try again, fire the webhook again (`sudo jamf recon` on a
     test Mac, as above) or Sync now;
   - *Jamf Pro refused to read the computer a webhook named (401), although it accepted the
     sign-in. Check that no proxy in front of Jamf Pro drops the Authorization header, and that
     the connection's API client is still enabled.* → Jamf Pro accepted the credentials.
     Something in front of Jamf Pro, such as a proxy, is most likely dropping the header;
     otherwise the API client was disabled or changed while the read ran;
   - `404` on the computer's own inventory → a computer deleted since the event;
   - a timeout or connection error → Jamf Pro unreachable from this container;
   - an invalid token or computer response → check the base URL and any intervening
     proxy, then **Test connection**. Invalid optional version/settings reads record
     an absent aperture value; token failures propagate rather than being retried for
     each optional resource;
   - `configured time limit` → the optional webhook budget expired. Check this run
     before retrying: a commit can complete just before the timeout. Recover with Run
     now or the scheduled sweep if sender redelivery has not been verified.

   The webhook run is recorded as failed with the same error, so
   `GET /api/runs?trigger=webhook&pageSize=5` shows it too.

   A `could not renew the Jamf Pro sign-in` line (only under **Sign-in reuse: Perpetual
   cache**, on the connection's form) says the same thing before any webhook meets it:
   Jamf Pro refused the sign-in, or could not be reached. Nothing waits on the renewal —
   it backs off, doubling up to ten minutes. Reads share a five-second cooldown only for credential/endpoint rejections or invalid token bodies;
   cancelled requests, transport errors and 5xx replies do not delay the next caller. For persistent refusals,
   the fix is the same as for anything on `/api/oauth/token` above: **Test connection**.
6. **`"status_code": 503`**, beside `jamf webhook refused:` and a sentence → the callback was
   right, and this connection cannot ask Jamf Pro anything: what is stored against it is not a
   credential, or no save would accept its Base URL now, so nothing was sent. The sentence says
   which and names the connection; §12 is the walk-through, and the webhook's own failed run
   says the same thing.

   `Run close bookkeeping timed out` means the terminal verdict committed, but a closing
   event or log may be absent. Check database connectivity and the run’s recorded counts.
   `The webhook could not close its run` means release failed; check database connectivity,
   then the next acquisition can reclaim a stale running row. `Inventory was saved; the
   run’s close was interrupted` means the inventory succeeded; check the run’s log.

   `invalid computer inventory` with `unexpected shape` names the malformed section;
   `invalid token response from /api/oauth/token` names a malformed sign-in reply. Check
   the connection base URL and run **Test connection**. `rejected computer id` logs only
   presence, type and length: check the sender’s id format. `invalid group id`
   means group departures were skipped; inspect the indicated group list in Jamf Pro.

   `408` with `Webhook body timed out` means the authenticated body did not arrive within
   five seconds. Check the sender and proxy connection; this request opened no run.

   `Another inventory write overlapped this delivery` is a retryable shared-row conflict.
   Retry shortly; if it recurs, check the connection’s active runs and database logs for
   competing writers. No partial device write is retained.

   A different `503` can mean `Webhook capacity is busy`, a computer write lock could
   not be obtained, or run acquisition stayed busy through its retry. These carry
   `Retry-After: 1`. Admission allows eight reactive events per worker, counted after
   authentication and event filtering; a computer write waits at most five seconds for its
   lock. Check active runs and Jamf response times, then retry. No inventory success is acknowledged for refused work.
   A tick that exhausts run acquisition restores its own claim for retry on the next
   tick. For timeout configuration and delivery recovery, see [`jamf-webhooks.md`](jamf-webhooks.md) §9.

**L.** Callbacks that Jamf Pro sends never produce a request line while the address, the
network and the webhook's event are right; or a refusal's `reason` names a state the
connection is not in. Report the `rejected jamf webhook` or `request` lines (they carry no
secret), the webhook's settings in Jamf Pro — never the header's value — the build from
Settings › Support, and your Jamf Pro version.

## 8. When a path ends in "report"

Include: which path and which step you reached; the run's `jobID` and the panel's lines
(or `GET /api/runs/{jobId}/log`); `docker compose logs app --since 30m`; the build,
from Settings › Support; and, for a delivery problem, the destination's `id`, `lastError`
and counts. An issue with those four things is answerable; one without them starts with a
request for them.

## 9. What this document deliberately does not contain

A step that would need the source code. Where a symptom could not be walked to a fix with
the surfaces above, the missing surface is filed as an issue against the product
([`diagnosability.md`](diagnosability.md) rule 5) rather than written here as a workaround.
The acceptance test for this document is a session with no repository and no source
following it from a broken stack to a working one; what it cannot resolve is either a
missing path or a defect, and both are the point. First run, 2026-09-10: a stack restored
beside the wrong `ENCRYPTION_KEY`, a Haiku session with only this document, the API and
`docker compose logs`, five commands, the fix named in about two minutes. Its one finding
became a filed defect — the failure reached the operator as a raw traceback and a bare
`500`, not as a sentence ([`diagnosability.md`](diagnosability.md) rule 3) — and #374
closed it the same day: a `503` whose `detail` is the sentence, shown on the page.

**The paths continue at §10.** This section and §8 are about the paths rather than
about a symptom, and they sit here because this is where they were written; nine more
paths follow.

## 10. "The update notice never appears, or names a release I do not have"

The notice is the banner at the top of every page, shown to roles that can read system
settings. It means one thing: a published release exists that this build does not contain.
It never appears for a merge to `main`, which is staging, and it never appears while the
check cannot answer. Its answer, and when it has none its reason, are on **Settings ›
Support › Updates**, with the steps to update. The check runs on the scheduler, and no time
of day is this instance's own: its first check is owed at a moment drawn at random within its
first 24 hours, each answer owes the next 20 to 23 hours later at a moment drawn afresh, and a
check that got no answer is asked again an hour later. One that came due while the instance
was off is asked once it runs again. A page only reads the answer it stored, so neither
opening the block nor `docker compose restart app` brings a check forward, and a container
started with `SCHEDULER_ENABLED=false` never asks ([`operations.md`](operations.md) §7).
It asks LoonSec's update service, `api.next.loonsec.io`, unless `UPDATE_CHECK_URL` names another provider
(the container log's `update check on` line at startup names the host), and compares releases by number.
LoonInspect.app has no `.env` and no container: its banner and block print the app's own steps and
sentences, and §25 step 9 names its switch, its log and where their step-through differs. Its
**LoonInspect › Check for Updates…** is not this check: it reads the app's signed update feed from
`github.com` and `release-assets.githubusercontent.com`, only when a person chooses it, and installs
what that feed offers; §51 is its step-through.
The banner's link, and the tag under *Latest release*, open that release's page under
`https://github.com/LoonSecIO/LoonInspect/releases/`, which the instance builds from the tag
whichever provider answered; a link the answer names is never used.

Under the block's sentence, *What the check sends* is read from the instance too: *Host*, the host
asked and its shape (LoonSec's update service's, one `POST` carrying a body; or a GitHub-shaped
address's, two `GET`s and no body); *Next check*, when one is owed; *The last check sent*, that
check's literal body, answered or not, which went wherever `UPDATE_CHECK_URL` pointed then; and *The
next check would send*, the body built now, with no `last` before the first answered check. An empty
slot says why.

1. **Read the Updates block's sentence**, under *This build*, *Latest release* and *Last checked*, then *What the check sends*:
   - *Up to date: this build contains …* → there is nothing to take. A release published
     since *Last checked* appears at the next check.
   - *… is available, and this build does not contain it* → the notice is right; the
     steps are under it, dump first.
   - *Checking is off* → `UPDATE_CHECK=false` is set for this container. Remove the line
     from `.env` beside `docker-compose.yml` and run `docker compose up -d`.
   - *This build asks nothing* → a development build, run from a tree with no build stamp; or an
     image built without `GIT_SHA` while `UPDATE_CHECK_URL` names a GitHub-shaped address, which
     compares commits (LoonSec's update service needs none, and asks such an image like any other).
     Build it with the commit stamped: `GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build`.
   - *No check of this build has run yet* → a fresh install, an update from a release before v1.2.0, or any update or rebuild asking a GitHub-shaped provider, waiting for a
     moment drawn at random less than a day away. Longer: a container must run the scheduler
     (`scheduler_enabled` is `true` on its `starting` line), and its log's
     `update check could not run` says why.
   - *The update check got no answer it could read* → first read the container log for
     `UPDATE_CHECK_URL cannot be asked as an address`. That line names what is wrong with the
     value (a port no host has, a character an address cannot hold), nothing was sent, and the
     correction is the next bullet's. Without that line, from the host, check that the
     container reaches the host its `update check on` line names, here the default:
     `docker compose exec -T app python -c "import urllib.request as u; print(u.urlopen('https://api.next.loonsec.io/v1/update', timeout=5).status)"`
     prints a status, or ends `HTTP Error` with one, when it does; any other error is the
     network's answer, not the app's. Reached, the answer was not one the check reads: a proxy's
     page, a redirect (never followed), or a provider that is not LoonSec's. It asks again in an hour; when only the release it named could not be read, at the next daily check.
   - *Host* reads *UPDATE_CHECK_URL's unreadable address* → `UPDATE_CHECK_URL` in `.env` holds a
     value the check cannot read as an address, and the `update check on` line names it the same
     way. Correct it to a whole address, scheme and host included, or remove the line to ask
     LoonSec's update service, then run `docker compose up -d`.
   - *Owed now* under *Next check*, still there a minute later → no process runs the scheduler
     (`scheduler_enabled` is `true` on a container's `starting` line), or that container's log
     says `update check could not run` and why.
   - `update check unreachable` in the log names the provider-side failure and the
     check retries in an hour. **Redirect or proxy port outside the supported range:**
     correct the provider's redirect target or the port in `HTTPS_PROXY` / `ALL_PROXY`.
     **Proxy transport unavailable:** this build does not include SOCKS support; use
     an HTTP proxy or remove the unsupported proxy setting. **JSON nesting limit:**
     the provider or an intervening proxy returned an excessively nested response;
     correct its response format. **TLS trust store could not be loaded:** the file
     `SSL_CERT_FILE` names is missing, unreadable or not a PEM bundle; correct the
     mount or the path ([`splunk-setup.md`](splunk-setup.md) §5 builds the bundle).
     Addresses, proxy credentials and response text are
     withheld from these diagnostics. Recreate the container after changing its
     environment (`docker compose up -d`); a restart does not re-read `.env`. No route
     to the provider, or an answer that is not JSON (a captive portal's page), logs
     this line only at `LOG_LEVEL=DEBUG`: an offline or air-gapped instance meets it
     every hour, and *The update check got no answer it could read* above is its step-through.
   - `update check could not run: it could not read or save its database state` → check database health
     and connectivity. `update check could not run because of an unexpected internal failure` → report the
     error type, the stack locations logged with it (file, line and function only), and the
     build shown in Settings › Support. These leave the last stored answer in place;
     provider failures above instead store `unreachable` and the next hourly retry.
   - *The provider refused the check* → the container log says which, once per attempt.
     `update check refused (429) by LoonSec's update service` is that service's limit, shared
     by every instance: the check asks again in an hour, and there is nothing to change here.
     `update check refused by the provider` is GitHub's unauthenticated limit, 60 requests an hour per
     address, shared by everything behind this instance's egress address. Several
     instances behind one address use the budget up together; `UPDATE_CHECK=false` on all
     but one is the fix available today.
   - *No release named yet* → LoonSec's update service has read no published release yet, or a
     GitHub-shaped address has none published. The next daily check asks again; nothing to do.
     Still there a day after the Releases page lists one, from LoonSec's service: report it (§8).
   - *GitHub does not know this build's commit* → a local commit, a fork, or a branch that
     was never pushed. Build from a release tag and it is compared again.
2. **The notice names a release you believe you have.** From LoonSec's update service, this build's release
   is lower: build from the release's tag. From a GitHub-shaped `UPDATE_CHECK_URL`: *This build* ends in the commit it
   was built from (`+<sha>`). The notice means GitHub said that commit does not contain the
   release's. From the checkout the image was built from, fetch the tag first, then ask git:

   ```bash
   git fetch --tags
   git merge-base --is-ancestor <tag> <sha>; echo $?
   ```

   `1` → does not contain it: the image came from an older checkout or from a branch; build
   from the tag. `0` → contains it: reportable state **N**. Anything else, with a `fatal:`
   line, is git saying it does not have the tag or the commit — fetch again, or run it in
   the checkout the image was built from.
3. **The banner went away and the release did not.** Dismissing hides it for the browser
   session only. The Needs Attention row on the Overview and the Updates block still say it.
4. **An install that pulls its images** (`docker-compose.pull.yml` in `COMPOSE_FILE`, in the
   `.env` beside `docker-compose.yml`) runs the release that `LOONINSPECT_VERSION` names there,
   whatever is checked out:
   - The notice stayed after the Updates block's steps → their build line has nothing to build
     on this install. Set `LOONINSPECT_VERSION` in `.env` to the release's tag, then
     `docker compose pull && docker compose up -d`.
   - `docker compose pull`, signed in to `ghcr.io`, stops at `not found` (some Docker versions
     say `manifest unknown`) → no image carries that tag. `v1.0.0` and earlier have none; the
     tag is spelled the way the Releases page spells it, `v` included; and a release's images
     arrive a few minutes after it is published. Correct `LOONINSPECT_VERSION` and pull again.
   - It stops at `unauthorized` (some Docker versions say `denied`) → the registry will not
     show this host the image. The two images are private, though the repository is public, so
     a pull needs Docker signed in to `ghcr.io` as a GitHub account the project has given read
     access to them (README step 4). Without a sign-in the registry gives this answer for
     every tag, one that does not exist included, so it says nothing yet about
     `LOONINSPECT_VERSION`. In order:
     - **Sign in on this host**: `docker login ghcr.io -u <your GitHub username>`, and at
       `Password:` a personal access token (classic) that carries `read:packages`, not the
       account's password. `Login Succeeded` is the answer to wait for; then pull again. A
       sign-in that worked before stops when its token expires or is revoked: make a new token
       and sign in again.
     - **Signed in, and still refused** → the account or the token cannot read the package. The
       account reads it only when the project has given it read access: the repository is
       public, so being able to open it on github.com shows nothing about the images. If the
       account has no such access, ask the project for it, or build from source as below. The
       token has to be a classic one with `read:packages`; this registry takes no other kind.
     - **Both hold** → check the names. `docker compose config --images` prints what it
       pulls: `ghcr.io/loonsecio/looninspect`, and with the bundled database
       `ghcr.io/loonsecio/looninspect-db` too (with the external one, the app alone), the tag
       after the colon. With those names and a tag the Releases page lists, the refusal is the
       project's: report it (§8) with the tag and the pull's output.

     Meanwhile, or on a host that cannot sign in, build the same tag from source: take
     `docker-compose.pull.yml` out of the `COMPOSE_FILE` line in `.env` and keep the rest. With
     the external database the line then reads `docker-compose.yml:docker-compose.external.yml`;
     deleting the whole line would start the bundled Postgres in place of your server. With the
     bundled one the line can go. Then
     `GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d --build`; the volumes are the
     same.
   - `required variable LOONINSPECT_VERSION is missing a value` → `.env` has no
     `LOONINSPECT_VERSION` line. Add it, with the tag.
5. **A *Publish images* run timed out**: its page says *The job has exceeded the maximum
   execution time* (for whoever publishes the releases). That commit's images are missing, so
   a release of it has nothing to copy and step 4's pull stops at `not found`. A run that
   works takes under six minutes and the job stops at 45: the build hung.
   - **Re-run jobs** on the run's page. Each repository is checked and rebuilt on its own
     (#716): a run that timed out in *Build and push app image* published neither image, so
     the re-run builds both; a run that timed out later, in *Build and push database sidecar
     image*, already published the app image, so the re-run pushes only the database one.
     Either way the re-run publishes exactly what ECR is still missing; then re-run any
     *Release* run that failed for want of them, as its error says.
   - The re-run times out too → name the step it hung in. In *Build and push app image*, the
     last line of the form `#N [platform stage step/steps] …` whose `#N` never reaches `DONE`
     is that step, and a `qemu: uncaught target signal` line under the same `#N` means the
     emulator crashed there. #714's was
     `#43 [linux/arm64 frontend-build 4/6] RUN npm ci --no-audit --no-fund`. Open an issue
     with that line and the run's link.
   - **The "already published?" check itself is refused** (#694), before either build runs:
     *Check whether each image is already published* (or *Release*'s *Add the version tag to
     looninspect and looninspect-db*) fails with
     `::error::Checking whether <repo>:<sha> is already published failed …` (or, on
     *Release*, `::error::Asking ECR for <repo>:<sha> failed …`). That is not a missing
     image — the line printed just above the sentence is the AWS error the check could not
     get past. Check the push role's `ecr:DescribeImages` (`ecr:BatchGetImage` on *Release*)
     grant on the named repository, that the run's region is where the repositories live,
     and whether ECR is throttling (wait a few minutes and re-run). A genuine miss never
     reaches this sentence: it reads as not-yet-published and the build or the tag proceeds.
6. **A notice at the top of every page says the update check now asks LoonSec, or *Dismiss for
   everyone* leaves it up.** An instance that held an account when it was updated to v1.2.0 tells
   accounts that can change system settings, once, what the check now sends; a fresh install says it
   on the setup page instead and never shows this notice. It waits while the check is off or
   `UPDATE_CHECK_URL` names a GitHub-shaped address, and appears once the check asks LoonSec's update
   service. *Dismiss for everyone* clears it for every administrator, for good.
   - *Not dismissed: this instance refused it…* → this account lost the permission to change system
     settings after the page loaded. Reload: the notice is gone for this account, and an administrator
     who holds the permission dismisses it.
   - *Not dismissed: this instance answered with an error (HTTP …)* → try again; if it fails again,
     `docker compose logs app` (LoonInspect.app: `logs/backend.log`) at that minute says why.
   - *Not dismissed: no answer this page could read came back…* → the browser did not reach the
     instance, or something else answered for it, such as a proxy's page. Check that it runs
     (`docker compose ps`, or LoonInspect.app open) and that this browser reaches its address, then try again.
   - Dismissed, and back → the database went back to before the dismissal: a dump restored, or a
     downgrade below v1.2.0 and the update again. Dismiss it again.
7. **The release link opens GitHub's *Page not found*, or the list of releases instead of one.**
   The link is the tag the notice names, on LoonSecIO/LoonInspect's Releases, and nothing else.
   - The list of releases → the tag under *Latest release* is not of the form `vMAJOR.MINOR.PATCH`,
     so no page is built for it. Only a GitHub-shaped `UPDATE_CHECK_URL` names such a tag: find it
     on that repository's own Releases page.
   - *Page not found*, with a GitHub-shaped `UPDATE_CHECK_URL` naming another repository (a fork, a
     mirror) → its releases are its own. Open that repository's Releases page for the tag.
   - *Page not found* from LoonSec's update service (`UPDATE_CHECK_URL` empty, or ending `/v1/update`)
     → the service named a release the project has not published. Take no disk image or image tag
     from anywhere else for it. Report it privately (Settings › Support › *Report a vulnerability
     privately*) with the Updates block's four lines and the `update check answered` line from
     `docker compose logs app --since 24h` (LoonInspect.app: `logs/backend.log`).

**N.** The Updates block says a release is available while `git merge-base --is-ancestor`
says this build contains it, or, from LoonSec's update service, for a build of that release's
tag; or its sentence names a state this instance is not in.
Report the block's four lines (build, latest release, last checked, the sentence), the
`git merge-base` command and its output, whether `UPDATE_CHECK_URL` is set, and the
`update check` lines from `docker compose logs app --since 24h`.

## 11. "The Prompt bar is missing, or it answers *AI search unavailable*"

The Prompt bar is the box labelled **Prompt** below the deterministic filters on **Devices › Changes**. It
sends the typed question — nothing else — to the card picked in its **Model** list, which names
every card saved on **Settings › AI** and the model it uses. The model answers with filter
settings, and the page moves its filters to them and runs them. Two exceptions: an answer the
page had to correct in a way that searches wider waits for you to apply it, and text the model
judged not a question about changes runs nothing and is called invalid (both step 3).
The lines under the bar are written by the page from the matching rows, never by the model.
**Clear**, beside Apply, empties
every filter, the Prompt box and its answer. The bar appears only while three things are true,
and Settings › AI names the one that is not, in its line *Changes Prompt bar: …*. Every question
writes one row to the disclosure log naming the destination, the model asked for and the one
field that left, `query_text`.

When Explain returns reader facts with `unreachable`, test the selected provider in Settings › AI. For `unusable_reply`,
check AI Activity for the attempt. Explain rejected the reply and kept the facts. For `evidence_changed`, ask again on the current facts. For `local_read_timeout`, check the database and the device scope, then retry. For `budget_exhausted` or `context_window_unknown`, see §13. For `busy`, this account already had an AI request running; wait for it, then ask again (step 2, *Another AI request from this account is still running*). For `listener_unverified` (LoonInspect.app only), nothing was sent because no program of this macOS user account was found listening at the card's loopback address: §48.

1. **The bar is missing.** Read the *Changes Prompt bar* line on Settings › AI:
   - *hidden — the AI features flag is off* → Settings › Feature Flags, turn **AI features** on,
     then reload the Changes page.
   - *hidden — AI-inference consent is not granted* → grant it on Settings › AI.
   - *hidden — no provider is saved* → choose a card, fill it in, **Send** once to prove it
     answers, then **Save**. On the Apple card, *Apple's on-device model takes no reasoning
     effort …* means the request named one — a script, or a page from an older build; `fm serve`
     refuses any effort on its `system` model. Save the card again from Settings › AI, which
     sends none.
     *The Apple card uses only Apple's on-device model, system …*, under **Model** or after
     Send or Save, means the field names another: usually `pcc`, which `fm serve` also lists.
     That is Private Cloud Compute, which sends the prompt to Apple's servers. An admin saves
     the card again in Settings › AI with the model `system`.
   - *shown* → reload the Changes page; it reads this once, when it opens.
   - Where the bar would be, *The Prompt bar could not check its settings: …* → the page asked
     and the server failed to answer; the reason follows the colon, and
     `docker compose logs app --since 10m` has the error.

   A role without Settings asks the API the same question: `curl -s -b jar $BASE/api/changes/prompt`
   answers `available`, and when that is `false`, a `reason` of `flag_off`, `consent_off` or
   `no_provider`.
2. **The answer leads with *AI search unavailable — the filters below still work*.** The sentence
   under the lead says why:
   - *AI features are off …* or *AI-inference consent is off …* → one was switched off after the
     page opened. Step 1.
   - *No AI provider is saved …* or *… is not saved in Settings › AI* → the card was removed after
     the page opened. Save it again and reload.
   - *Nothing was sent to 127.0.0.1:…: no program in the macOS user account running LoonInspect
     is listening there …* → LoonInspect.app only. The app sends to a loopback port only when a
     program of its own user account holds it, because every account on the Mac shares loopback.
     Start `fm serve` or the model server in this user account: §48.
   - *Connection refused*, *Connection failed* or *The endpoint's host name did not resolve* → the app could not
     open a connection to the saved Base URL; *refused* is nothing listening at its port
     (LoonInspect.app says *Nothing was sent …* instead, the bullet above). For
     Apple's model on the same Mac, on the Mac: `curl -s http://127.0.0.1:1976/health` prints
     `fm serve is running` when it is; if not, run `fm serve` in Terminal. From the container:
     `docker compose exec -T app python -c "import urllib.request as u; print(u.urlopen('http://host.docker.internal:1976/health', timeout=5).read())"`.
   - *HTTP 401 / 403* → check the saved key and its permissions. On the Apple card,
     `fm serve` also refuses a request that
     names another host. Keep the Apple card's Base URL on `host.docker.internal`: the app then
     presents `127.0.0.1`, which `fm serve` accepts. Any other address is presented as typed.
     Upstream error text is withheld because it can echo the saved key or prompt. For a
     service you run yourself, its own log has the rest.
   - *HTTP 400, 402 or 429* → the sentence names what to check. On the Anthropic card, §54 has the steps.
   - *The Apple card uses only Apple's on-device model, system …* → the Apple card was saved
     naming another model, usually `pcc` (Private Cloud Compute, on Apple's servers), by a build
     that allowed it. Nothing was sent, and the share log has no row for the question. An admin
     saves the card again in Settings › AI with the model `system`. The Vulnerabilities
     lever, the rule draft (§23) and exclusion ranking on Data Sharing answer the same sentence,
     and an inventory summary records `apple_model_refused`.
   - *no complete reply within 30 s* → something took the connection and did not answer in time.
     The Mac answers one model request at a time for every app on it, so another app using Apple
     Intelligence makes this one wait: ask again. If it never answers, the Base URL reaches
     something that is not `fm serve` (`gateway.docker.internal`, for one, answers this way);
     **Send** on Settings › AI with the same card shows the same sentence.
   - *Another AI request from this account is still running …* → nothing was sent and nothing
     waited: this account already had a question with the model. LoonInspect sends at most two AI
     requests at a time for the whole instance, and one at a time for each account, so that one
     person's questions cannot take both and leave everyone else's waiting until they time out.
     Wait for that answer, then ask again. It may be in another tab, an **Explain this** panel, a
     group proposal, or a script using one of the account's API tokens: they all count as the
     account. The audit log records the refused question as `ai.changes-prompt.sent` with
     `error_kind` `busy`; its row in the disclosure log stays, because that row is written before
     the question asks for its turn, as it is for a timeout. The Vulnerabilities lever, the
     migration briefing, the rule draft (§23), a group proposal, exclusion ranking on Data Sharing
     and **Send** on Settings › AI answer the same sentence, and Explain this answers it as its
     reason (§36). If nothing else seems to be running, a question sent from a tab since closed
     keeps the turn until it is answered or reaches its time limit: 30 seconds for a question,
     2 minutes for a group proposal or anything sent from Settings › AI. Wait that long and ask
     again.
   - *The API key saved on the … card cannot be read* → this server's `ENCRYPTION_KEY` is not the
     one the key was saved under, usually after a restore. The container log carries the same
     line. An admin re-enters the key on that card and saves it, or restores the original key
     ([`operations.md`](operations.md) §1).
   - *Stored credentials cannot be read: this value carries key id …* → **not** the key, and
     nothing on Settings › AI needs re-entering: the row was written by a newer build than the
     one running. Section 4 step 4.
   - *The question held only what the Prompt bar removes before sending …* → the question was
     nothing but model control tokens (`<|im_start|>`, `[INST]`, `</s>` and their kin, usually
     pasted from a chat log) or invisible characters, which are stripped before anything is sent.
     Type the question in words.
   - *The question did not reach this server* → the browser could not reach LoonInspect itself.
     `docker compose ps`, then reload.
   - *The server answered 500 without a reason* (or another status), or *…not in a form this
     page can read* → LoonInspect received the question and failed. `docker compose logs app
     --since 10m` names the error; that is reportable state **O**.
3. **The answer leads with *Could not interpret that — try the filters directly*.** The model
   answered, but not with filter settings. Rephrase around a name, a serial or a section; the
   filters work by hand whatever the model says. If *every* question ends here, the endpoint is
   not honouring the reply limit or is putting its reasoning into the answer: the page refuses a
   reply over 8,000 characters without reading it. **Send** on Settings › AI shows the reply and
   its token count; a local model needs its reasoning turned off (the card's *Reasoning effort*,
   `none`).

   **The answer leads with *The model's answer needed a correction that widens the search, so it
   was not applied*.** Not a failure, and nothing has run: the filters above the Prompt bar are
   still the ones you had. The model did answer with filter settings, but the page had to change
   one of them in a way that would match more than the model named. One of four things happened:
   - a name it gave for **Device search** or **Named-entry search** was dropped: it was not text, was
     longer than 64 characters, or held a character a name here may not;
   - it put a serial number in **Device search** that the question never named — often one from its
     own instructions — which was dropped;
   - it named a section, level or change the page does not have, which was read as *any*;
   - it added a field the page does not use and put a value in it, perhaps the name.

   Run as it stood, an answer that lost its name would list every added app rather than the one
   asked about, so a correction like that waits for you. A dropped **Device search** does not
   wait when the question holds one serial number in capitals, as Jamf writes it: the page
   fills Device search with it, and the answer runs. The
   lines under the lead are those corrections, in the page's words. If the model also said the
   filters cannot express part of the question, its sentence follows *These filters would be as
   close as these controls allow* (step 4). *Would show changes …* is what the filters would be.
   If that is what you meant, press
   **Apply these filters**: they run as if you had set them, and the usual answer follows,
   *Corrections to the model's answer* included. If not, rephrase the question, or set the
   filters by hand. A name may hold letters and digits in any script, spaces, and
   `. _ @ ' ’ ( ) + / - & # ! , :`. One holding anything else is dropped from the answer: a
   quote, a semicolon, a percent sign, an angle bracket, a symbol such as ™, or a character
   that draws nothing (a Hangul filler, a variation selector), which would have read back as a
   plain name and matched no row. Typed into **Named-entry search** by hand, such a name still
   searches. The audit log records such an answer as
   `ai.changes-prompt.sent` with `outcome` `proposed`; an answer that ran says `applied`.

   **The answer leads with *Invalid question — the Prompt bar can't answer it, so nothing was
   run*.** Not a failure, and nothing has run: the filters above the Prompt bar are still the
   ones you had. The model judged the text not a question about changes on your devices: a
   greeting or thanks, a question about the model itself, general knowledge or how to do
   something, arithmetic, a request to write text or code, a question about vulnerabilities,
   compliance, risk or device health, or an order to do something — uninstall an app, turn a
   setting on, lock a Mac, push an update — which the Prompt bar cannot do: it only reads the
   change log. Ask what changed instead: which Macs installed, removed or updated something, or
   what changed on one Mac. If a real question about changes gets this answer, the model
   misjudged it. It does now and then: 5 of 81 real questions in a held-out test, each asking a
   device's current state or a share of the fleet ("how much memory does TESTMAC002 have",
   "what percent of our Macs installed Zoom"). Ask about the
   change instead ("hardware changes on TESTMAC002", "Zoom installs"), name the device or the
   thing, or set the filters by hand. The audit log records the answer as
   `ai.changes-prompt.sent` with `outcome` `invalid` and `reason` `not_about_changes`; the
   question itself is never recorded. On a build before this state existed, such text often ran
   instead: as every change in the log, or as the closest filters to a word it held, with an
   answer box as if the question had been understood.
4. **The answer leads with *Filtered as close as these controls allow*.** Not a failure. The
   question needed something the filters cannot express — an *or*, a *not*, a date range, a
   version or other value, a comparison — and the rows are the closest the filters allow. The
   sentence under the lead is the model's own, shown as text, and the page keeps it only when
   the question contains a word of that kind. On an answer waiting for **Apply these filters**
   (step 3), the same sentence follows *These filters would be as close as these controls allow*.
   Ask the part that was left out as a second question.

   *When* is not one of those, and neither are *the last time*, *the latest*, *the most recent*
   or *the first time*. The table is ordered by observed time, newest first, so the top row is the
   last time and the answer box states the time itself. A date range with two **ends** still is —
   "before September", "between Monday and Friday" — because the feed filters *observed at or
   after* and has no `until`; a **start** is not, since 2026-09-16. Until 2026-09-15 a question with
   "last" in it — "When was the last time someone installed wireshark" — carried *Cannot express
   'when' — filters match names, not timestamps* over an answer whose first row was the answer.

   **A question can set a start, and the chip says which one.** The server reads it out of the
   question's own words — never the model, which is not asked and does not know today's date —
   against its own clock and your browser's time zone, so *today* is your day. It knows *in the
   last 24 hours*, *last 7 days*, *past week*, *3 days ago* and their kin (minutes, hours, days,
   weeks, months of 30 days, years of 365), and *today*, *yesterday*, *since yesterday*, *since
   Monday*…*since Sunday*, *this week* (from Monday), *this month*, *this year*. It reads back as
   *Observed since …*, shows as the chip, which clears it in a press, and the audit row carries
   `window: true`. Anything else sets none — "last night", "before September", a month by name —
   and the answer is over the whole log, as it was. "Yesterday" is read as its **start**, so the
   answer runs to now: that is why the model's *Cannot express a date range* still stands over
   that one and goes over "in the last 24 hours".

   **The time in the answer box.** *Observed 9/14/2026, 11:57:26 AM* is the same value as the
   table's **Observed** column: Jamf's report time for that Mac, which is when its inventory
   first carried the change — not when someone made it. That is why the line after it names the
   inventory before it (*The inventory before it, 9/13/2026, 7:33:16 PM, did not show this change,
   so it happened between the two*): the change happened inside that window, and the window is
   as wide as the Mac's inventory interval. With more than one row matching, the box states both
   ends (*Observed from … to …*), which is where the first time is. Each Mac's line ends with its
   own newest. Two things to know when the time reads oddly: *Its inventory time did not move, so
   this came from Jamf's copy or from what LoonInspect reads* means the two reads carry the same
   report time, so nothing on the Mac dated the change — a Jamf-side edit, or a change in what is
   collected — and our own clock bounds it instead; and an app a Mac already had when tracking
   began has no *Added* row at all, so no time here (`docs/jamf-observations.md` §3). The table, chips
   and answer box use the language you chose in LoonInspect and your browser's time zone.

   **A window from a link shows as a chip, and so does every other filter without a control.**
   The Overview's feed links here with a start; the filter form has no control for it, and none
   for the ten filters added in #447 either. Every one that is on shows under the filters as a
   chip — *Observed since …*, *Found by a webhook*, *One observation*, *Moved to version 153*,
   *Model matching “Air”*, *OS version 26*, *FileVault: not encrypted*, *Jamf site 3*, *Jamf
   department 5*, *Not managed by Jamf*, *Assigned user Dana Okonkwo* — and a press clears it.
   Before this, a link's window narrowed the table with nothing on screen to say so.

   **Filtering by what the table does not show.** The feed can be filtered by the Mac as the
   observation saw it: its model, OS version and build, FileVault state, site, building,
   department, whether Jamf manages and supervises it, when it was enrolled, and the person
   assigned to it. Seven of those are query keys today — `model`, `osVersion`, `fileVault`,
   `site`, `department`, `managed`, `user` — beside three read off the row itself: `trigger`
   (which of a sweep, a manual run or a webhook found the change), `spanId` (every change found
   in one observation of one Mac, which answers "what else moved at the same time"), and
   `version` (the version a change moved *to*, by prefix, so `version=153` finds 153.0.7049.84).
   `q` also matches a Mac's UDID now, beside its name, serial and Jamf id.

   They arrive three ways: a link, the Prompt bar (which reads a Device search value the fleet has no
   device for as a model, an OS version, a department name or "unmanaged", and says so in its
   corrections), and a click on a row's model or on the person assigned to it, which is how the
   rest are discovered.

   **The assigned person travels as a token** (#446). A filter URL is what an operator pastes
   into Slack, so `user=` reads `user=u_7Qa1bZ…` and not `user=Dana Okonkwo`. Typing a name still
   works; when it belongs to exactly one person the page swaps it for that person's token before
   you copy it, and the chip still reads *Assigned user Dana Okonkwo*. A token is **resolvable by
   anyone who can open the feed** — the rows still carry the names, which is where the chip gets
   one — so it is not secrecy from your own admins, it is the name not riding along in a link, a
   history or a chat log. It is **derived from `ENCRYPTION_KEY`** and scoped to one tenant, so it
   means nothing in another deployment. A token is stamped on a row when the change is derived and
   never rewritten, so rotating that key changes only the tokens on rows written after it: a link
   made before the rotation keeps filtering to the right person over the rows from before it and
   misses the rows observed after — never the wrong person. **Splunk
   is unaffected:** `loon:jamf:mac:userAndLocation` still ships `username`, `realname`, `email`
   and `position` under a frozen, additive-only vocabulary, so a saved search grouping by a person
   keeps working; to keep the person out, exclude the field at the destination.

   **A chip reading *Assigned user this link no longer names*** means the link carries a token no
   row matches and the table beneath is empty — the chip also reads this for the moment the page
   is still waiting for its answer. A token is keyed to this deployment's `ENCRYPTION_KEY` and to
   one tenant, so the usual cause is a link made in another deployment or tenant, whose tokens
   mean nothing here. Change rows are kept for ever unless `CHANGE_LOG_RETENTION_DAYS` bounds
   them (README, *What this project prunes*), so a link made here keeps resolving over the rows
   the clock has left, and after a key rotation it keeps resolving over the rows from before the
   rotation. Press × on the chip to drop the filter, then find the person from a row.

   **Asking about a department in the Prompt bar.** "What changed on Macs in Engineering :
   Product?" works when Jamf's catalog holds that department's name. The model tends to read a
   department as the name of a profile and put it in *Named-entry search*, with *Section:
   Configuration profiles* beside it; when no app, profile, group or account has that name and
   exactly one department does, the page reads it as the department instead and clears the
   section the model guessed — unless the question named that section itself ("which apps
   changed in Finance" keeps *Applications*). *Corrections to the model's answer* lists both
   moves, the chip reads *Department “Engineering : Product”*, and the answer runs on Enter.
   Nothing moves when two Jamf connections give the same name to different departments: one
   filter cannot hold both.

   **Department chips that show a number.** *Jamf department 5* instead of the name means
   LoonInspect holds no name for that id. Names come from Jamf's department and building
   catalogs, read every hour with the group refresh and on every sweep. If the API client's role
   lacks **Read Departments** (or **Read Buildings**), those reads are refused, the names cached
   before are cleared rather than left to go stale, and the run log says *department names
   cleared: this Jamf API client cannot read departments; grant its API role Read Departments*.
   Grant the privilege; the next hourly refresh brings every name back. A read that failed for
   any other reason — Jamf down, a timeout — keeps the names from the last good read.

   Two bounds, because a filter that silently drops rows is the failure this page exists to
   avoid. A change derived before 2026-09-15 carries no device details at all, so it matches
   none of the seven — *No changes match these filters* is the honest answer, not "this Mac is
   not a MacBook Air". And a webhook's narrow read stamps only the sections it read, so a row
   can carry a model and no department. `model` and `user` match anywhere in the value,
   `osVersion` and `version` are prefixes, and the rest are exact — a site and a department are
   Jamf's own ids, which is what a Mac carries (a rename is not a change to any Mac), so the
   chip shows the id and the Prompt bar's correction names the department it resolved.
5. **The filters moved somewhere you did not mean, or nothing matches.** The filters are where the
   model put them; change any of them and the page runs again, or **Clear** to start over.
   *The answer came back after the filters changed, so it was not applied* means a filter moved
   while the model was answering; the page keeps the filters you set. Ask again to apply it. *Corrections to the model's answer*
   lists what the page changed or dropped from the model's reply before running it. *No changes
   match* under the bar, and *No changes match these filters* in the table, mean the change log
   holds no row for those filters: the bar matches names the way *Named-entry search* does, and
   a Mac that already had an app when tracking began never shows it as *Added* — it appears only
   when something about it changes. The table says *No changes yet …* only with no filter set,
   when the log itself is empty; *No changes on this page …* means the page number in the address
   is past the last page — moving any filter, or **Clear**, starts again at page 1. The
   **Change** filter has two vocabularies: entries (Applications, profiles, accounts,
   certificates, group memberships, extension attributes, pending updates) are *Added*,
   *Removed* or *Updated*, and every other section's settings are only ever *Changed*. With a
   section chosen, the Change list greys out the kinds that section never records; choosing a
   section that rules out the Change already set puts Change back to *Any change*, and the line
   under the filters says so (*Change reset to Any change: Applications records Added, Removed
   and Updated.*). A pair from the wrong side can still arrive in a link edited by hand. It
   matches nothing, and the empty table's second line names why — *Applications records Added,
   Removed and Updated — never Changed.*, or *Hardware records only Changed values — never
   Added, Removed or Updated.* Pick a Change from that section's side, or *Any change*. The bar
   never sets such a pair.

6. **The AI lever is missing from the search box on Posture › Vulnerabilities**, or it calls a
   question invalid. The lever is the toggle labelled **AI** beside that page's search box
   (#534): the same bar, the same three causes, a different surface. It is drawn only while all
   three of step 1's conditions hold, so read the same *Changes Prompt bar* line on Settings ›
   AI and follow step 1 — the lever and the Prompt bar appear and disappear together. A role
   without Settings asks `curl -s -b jar $BASE/api/vulnerabilities/prompt`, which answers with
   the same `available` and, when that is `false`, the same `reason`. With the lever **off** —
   where it starts, in every browser that has not turned it on — the box is the plain search it
   always was, and a finding id still routes on Enter.

   An answer headed *Invalid question — the AI lever can't answer it, so nothing was run*, over
   *The model judged this not a question about the builds on this page …*, means nothing ran and
   the filters are as they were. The lever sets this page's filters and nothing else, so a
   question about **Macs, departments or sites** is invalid here, and the sentence says where it
   is answered: the device list under **Devices**. This page answers per build, never per Mac.
   Ask which apps carry findings, which are on CISA KEV, which are outside the corpus, or what
   to patch first. The audit log records it as `ai.vulnerabilities-prompt.sent` with `outcome`
   `invalid` and `reason` `not_about_vulnerabilities`; the question itself is never recorded.

   **A script gets 403 *Insufficient permissions* from `POST /api/vulnerabilities/prompt`:** its API
   token lacks `app:read` or `vuln:read`. The answer counts installed builds, the same count this
   page's list shows, so asking needs both. The `curl` above needs only `vuln:read`, so it can say
   `available: true` to a token that is then refused the question. Nothing was sent to the model. The
   audit file has an `authz.denied` entry whose `missing_permissions` names what the token lacks.
   Create a token with both on **Settings › API Tokens**. Every role holds both, so a signed-in
   browser is not refused this way.

**O.** The *Changes Prompt bar* line says *shown* while the bar stays missing after a reload; the
rows under an answer disagree with `GET /api/changes` run with the filters on screen; or a
question about changes is called *Invalid question* however it is worded. Report the line, the
question, the page's URL (it carries the filters), the provider, model and time from the answer's
last line, the *Corrections* list, and `docker compose logs app --since 30m`.


## 12. "Every sweep for one connection fails at once, and the run says the stored credential has no clientId"

One connection's sweeps fail, every one of them, minutes apart, from the first tick after
you noticed. Every other connection is fine. The run's error is a sentence, not a
traceback:

> Re-enter the Jamf API client for "t1 jamf" on Settings › Connections — the stored
> credential has no clientId or clientSecret.

That is the whole diagnosis. What is stored against the connection is not a credential:
the row has a credential column, it decrypts, and what comes out of it is an empty object
or one missing a field. Nothing was asked of Jamf — the sweep refuses before it opens a
connection, so this is not a Jamf outage, a privilege problem or a network problem, and
nothing is retried.

**The same refusal has a second cause, the Base URL,** and a sentence of its own:

> The Base URL saved for "lab jamf" on Settings › Connections cannot be used, so nothing is
> sent to Jamf Pro. baseUrl must use https: the client-credentials POST carries the Jamf
> client secret in its body, and http puts it on the wire in clear. Set
> ALLOW_INSECURE_MDM_BASE_URL=true to accept that for a lab instance.

A run uses a saved Base URL only if a save would accept its scheme, its form and any address
written in it. (What a hostname resolves to is judged only by the save and by **Test connection**:
a run still contacts a name that now leads to an address those two refuse.) So a connection saved
as `http://` while `ALLOW_INSECURE_MDM_BASE_URL` was on stops when the setting is turned off, and
one saved before the address rules existed stops if its URL breaks them; the end of the sentence
says which rule. The credential is fine → step 6.

An Addigy connection (preview) is held to the same rule. Its sentence ends *nothing is sent to
Addigy*, and for `http://` it goes on: *The address must use https: Addigy's API token goes out with every
request, and http puts it on the wire in clear.* Step 6 is the way out there too, with the **API
token** typed again in place of the client secret. The form asks for that token only while the preview
is on: if the row also says *Not contacted: The Addigy preview is off*, turn it on first (§58 step 1).

A retired connection (§16 step 6) is never run, so its row shows neither sentence. If reconnecting one
answers only *Failed to save connection*, its saved address may be the reason: **Test connection** on
the same form names it, and step 6 is the way out.

Read it against the two neighbours it is easy to confuse:

- **Section 4, step 3** is the *key* being wrong: every connection and every destination is
  unreadable at once, the page says *Stored credentials cannot be read…*, and the answer is
  to restore `ENCRYPTION_KEY`. Here the key is right; one connection's payload is not a
  credential.
- **Section 1** is a credential Jamf rejects — a real `clientId` and `clientSecret` that the
  API refuses (`401`, `invalid_client`). Here there is nothing to reject.

**The fix.**

1. **Settings › Connections.** The connection's row carries the same sentence under its
   name, so you do not have to open a run to find which connection it is. A role without
   Settings asks the API the same question:
   `curl -s -b jar $BASE/api/mdm/connections` — each connection carries
   `credentialProblem`, which is `null` on every healthy one.
2. **Edit the connection and fill in Client ID and Client Secret**, then **Save**. Both, not
   one: the sentence names the fields that are missing, and a secret cannot be recovered
   from Jamf — mint a new API client in Jamf Pro (Settings › System › API roles and clients)
   if the original is gone. The form has no fields to fill in → step 5.
3. **Sync now.** The row's sentence disappears on the next page load — it is computed from
   the stored credential on every read, not remembered — and the run should reach `running`.
4. **Or turn the connection off.** A leftover or half-built connection that nobody meant to
   keep is fixed by deleting it, or by turning it off through the API, since the form has no
   switch for that: the command in §39 step 3, with `false`. One whose Macs have moved to another MDM is
   **retired** instead, which keeps their history (§16 step 6). An inactive connection is
   not swept and not ticked: its collections read *Skipped* from their next due time, and
   nothing is asked of Jamf Pro (*"A connection's collections say Skipped…"*, near the end of
   this document). A collection that last failed keeps reading *Failed*
   until it runs again; deleting the connection is what clears that.
5. **The form says *The credential fields could not be read*, and has nowhere to type them.**
   Each time it opens, the form asks this instance which fields the provider takes
   (`GET /api/mdm/providers`), and that read had no answer it could use. Nothing saved has
   changed: the connection keeps the credential it has, and **Save changes** still works for
   everything but the Base URL. A new connection cannot be added until the fields are back;
   **Paste JSON instead** needs them too. Reload the page and open the form again. Still there:
   `docker compose logs app --since 30m | grep '"/api/mdm/providers"'` (in LoonInspect.app, the
   same `grep` on `logs/backend.log`, under **LoonInspect › Show Logs in Finder**).
   - No line from when you opened the form → the read never reached the app: it was restarting
     or unreachable (§4), or [a proxy in front](#a-proxy-in-front-answers-for-itself) answered
     for it.
   - `"status_code": 200` → the answer never reached the page; look at what sits between.
   - `"status_code"` of 500 or more → the app or its database is failing: §4 step 2. If that
     finds nothing, report those lines (§8).
6. **The sentence begins *The Base URL saved for…*** Until the address or the setting changes,
   the form saves nothing else about the connection either, not even a new name: it sends the
   Base URL with every save, and answers *Failed to save connection*.
   - **Move it to `https://`.** Edit the connection, change the **Base URL**, type the **Client
     Secret** again (a stored one is only ever sent to the URL it was saved with), **Test
     connection**, then **Save changes**. This is also the way out of every other ending of the
     sentence, such as a loopback or link-local address, `localhost`, or a query string.
   - **Or accept `http://` for a lab Jamf Pro.** Everyone on the network path can then read the
     client secret. Set `ALLOW_INSECURE_MDM_BASE_URL=true` in the `.env` beside
     `docker-compose.yml`, then `docker compose up -d`: it is read when the app starts. For
     LoonInspect.app the file is `~/Library/Application Support/LoonInspect/.env`, which is not
     there until you make it; then quit and reopen LoonInspect.
   - **Or stop using the connection** → step 4.

**Why your alert only fired once.** A destination subscribed to `run.failed` gets **at most
one of these events per connection per UTC day**, on purpose: before that rule the outbox
carried one identical alarm per tick — 144 a day for a single unattended connection — to
every destination. Every refusal is still recorded on its run, and the run whose alarm was
withheld says so in its own log (*run.failed not emitted: this connection already reported
this failure today*). **Sync now** and **Update this device** count as one more of them, so pressing
either does not send the alert again: read the run it starts. A read that Jamf Pro refuses, such as
one without **Read Computers** (§1 step 2), is held to the same one a day, for sweeps, webhooks and
both buttons together. So the silence after the first alarm is not the problem clearing:
the connection's row is what says whether it is fixed.

**Webhooks refuse in the same words, and each refusal is its own run.** While the
credential or the Base URL is unusable, a connection answers `503` to every callback it would
have acted on — a `ComputerAdded` or `ComputerInventoryCompleted` naming a computer. A
`ComputerCheckIn` is still dropped by name before any of this and still answers `200`, so
a fleet-wide check-in webhook is not what you are looking at.
`docker compose logs app --since 30m | grep 'jamf webhook refused'` carries the same
sentence, and `GET /api/runs?trigger=webhook&pageSize=5` lists the failed runs behind it —
one per callback Jamf Pro sent or retried, which is why the run list can fill faster than
the ten-minute tick would explain. It is the same failure on a second path, not a second
failure: the ration is counted over the connection's failed runs whatever wrote them, so
one `run.failed` a day covers ticks, webhooks and any mix of the two, and the **Save** in
step 2, or step 6, ends both at once.

Under **Sign-in reuse: Perpetual cache** the container log also has the sentence once a minute,
after *perpetual cache could not hold this connection's Jamf Pro sign-in:*, until it is fixed.

**P.** The connection's row says nothing and `credentialProblem` is `null`, while its runs
keep failing with this sentence — or the sentence stays on the row after a successful Save
and a page reload. Report the connection's `id`, the row from
`GET /api/mdm/connections`, the failing run's `jobID` and error, and
`docker compose logs app --since 30m`.


## 13. "Settings › AI is missing, or says AI features are off"

One switch owns the whole AI area: **AI features**, on **Settings › Feature Flags**. On, the
**AI** entry is listed under Settings and the page opens. Off, the entry is gone, the address
refuses in words, and the page's own two reads answer `409`. It takes effect at once in the
session that flipped it; other open sessions see it at their next reload or sign-in.

1. **The AI entry is not under Settings.** Check whether **Data Sharing** is listed there.
   Both need the same permission, so if neither is listed it is the role, not the switch — ask
   an administrator for an account that can read system settings. If Data Sharing is listed and
   AI is not, the switch is off: turn on **AI features** on Settings › Feature Flags, which
   needs an administrator, and the entry appears without a reload.
2. **The address `/settings/ai` says *AI features are off*.** Same switch, same fix — the link
   under the sentence goes straight to Feature Flags for an account that may toggle it.
3. **It says *This area could not be checked*, and *the feature flags could not be read*.**
   That is not the switch being off: the answer is missing. This instance did not answer
   `GET /api/feature-flags`, which needs only a session, so the rest of the app is failing too.
   Reload; then read `docker compose logs app --since 15m` and § 4 above, which is the path for
   an instance that cannot serve its own settings. Nothing here is evidence about the switch.
4. **An administrator turned it on, and your session still hides it.** Each session reads the
   flags once, when it signs in. A toggle made in another browser, another tab or by another
   person reaches yours at the next reload — ⌘R. This is deliberate and not a fault.
5. **`GET /api/system/ai/providers` or `/host` answers `409`.** Each read names itself in the
   body: *AI features are off; ai_provider_table may not run* for the provider table, and
   *AI features are off; ai_host_detection may not run* for the host detection. Two code
   names, one switch — this one — and the page behind both reads is Settings › AI.

**Verifying a model’s context limit.** On Settings › AI, the Explain card shows the saved endpoint and its model selection policy. Follow **Configure this connection under Endpoint** to open the provider settings. A pinned model keeps its name even when another model is loaded.
For a pinned Ollama model, Explain reads the exact model's active `context_length` from the server's `GET /api/ps`. Existing connections using the standard local Ollama address on port 11434 are recognized automatically. For a custom Ollama URL ending in `/v1`, select **Ollama** as the service type and save the connection. The running-model check sends no credentials. If a proxy blocks that route, Explain can still read the configured model listing. If the running list is available but the model is absent, load that model or enter its verified active limit. Other providers can report the input limit in their model metadata.
If a non-Apple server omits it, verify the token limit and save it on Settings › AI for that base URL, host reach and model.
For Apple’s local `system` model, run `sw_vers -productVersion` on the inference Mac. In the deployment’s `.env`, set
`APPLE_FM_HOST_VERSION` and `APPLE_FM_HOST_ENDPOINT` to that release and exact base URL. Set `APPLE_FM_HOST_REACH=custom`
for custom routing and run `docker compose up -d` to apply changes. The native backend checks its own OS for standard loopback FM.
When FM omits its window, 26.x gives 4,096 tokens and 27.3.x gives 8,192. Check the setup again after an OS or endpoint change.

6. **Explain evidence was refused.** `unknown_explain_kind` names a subject this
   version cannot explain. Check that the installed version supports that subject.
   For `budget_exhausted`, check the selected model’s context size. Facts remain
   available to the reader. A count of omitted facts means lower-priority facts
   did not fit. For `undeclared_evidence_field` or `invalid_context_reserve`,
   report the code, subject type and installed version to support.
   In the Explain panel, follow a fact label to inspect its source. A change link selects the recorded row. If the current device scope excludes it, Changes shows no matching rows. The model summary and “A guess” each name the provider and model.
   Explain allows five seconds per local evidence and access check. `local_read_timeout` withholds the unverified facts and model text. After the initial read, model selection, capacity waits and inference share 30 seconds. If rechecking the evidence uses that time before the model is called, Explain returns current facts with `budget_exhausted`. For `evidence_changed`, the facts or allowed sources changed during completion. Ask again on the current facts. With all sources off the result is empty. Closing the request while it waits for a model slot cancels the attempt.
   For `subject_unavailable`, check the Mac and scope, the Jamf connection on the group or attribute key, or the change row in this tenant.
   For `context_window_unknown`, verify the provider’s input limit on Settings › AI. The reader facts are still available.
   If Explain cannot verify current access, check the session and its device-read permission. If it cannot read current inventory,
   check database health and retry. Each authorized read uses the acting tenant's credential, sources, device scope and subject
   visibility in one snapshot. Edits committed afterwards apply at the next check.
   For `inventory_disabled`, enable the inventory source in Explain settings. For
   `attribute_subject_unavailable`, check the Mac is still in current inventory and the
   key appears in Devices › Attributes for its connection. If a definition disappears during the read, check collection quarantine on its connection.
   An Input type of “Unknown” means the stored definition has no recorded input method. Check the definition in Jamf Pro.
   If the Script fact says “On-device execution is unverified”, Explain withheld the script even with a local endpoint.
   For `group_subject_unavailable`, check that the Mac is in the selected device scope and the group key belongs to its Jamf connection.
   “No confirming membership change recorded” means the retained change log cannot date the current membership. Check the Mac’s last inventory and membership coverage in group history.
   A criterion marked “Not collected” has no unambiguous collected field on that connection. Check the criterion name and extension attribute definitions in Jamf Pro.
   For `change_log_disabled`, check the change-log source in Explain settings.
   For `change_unavailable`, check that the row still exists in this tenant and that
   the definitions source is enabled for a definition change.
7. **It says *Could not read the saved providers*, and Save is unavailable.** This instance did not
   answer `GET /api/system/ai/configs` with its saved cards, so the page shows each card's defaults.
   The page has changed nothing. Save waits, because it would write the defaults over a card the page
   has not seen.
   Reload. If the page says it again, read `docker compose logs app --since 15m` for that request
   (in LoonInspect.app: **Show Logs in Finder**). If other pages fail too, follow § 4 above. If the log
   shows the request answered with 200, report it (§ 8) with the build and the time.

**Q.** **AI features** reads **On** on Settings › Feature Flags and Settings › AI still refuses
after a reload, or the entry is listed and the page refuses. Report what the Feature Flags row
shows, what the page says word for word, the output of
`curl -sk -o /dev/null -w '%{http_code}\n' <address>/api/system/ai/providers` run with your
session's cookies, and `docker compose logs app --since 30m`.

Current adapters withhold script text because they cannot verify on-device execution
for the request, and the reason they give is `on_device_execution_unverified`. A local
endpoint alone cannot supply that verification, so no provider, model or endpoint setting
changes it.

For Explain, check `GET /api/explain/status`. For `flag_off`, enable AI features.
For `consent_off`, review AI inference consent under Settings › Data Sharing.
For `setting_off`, enable Explain on the Explain this card in Settings › AI. For
`no_provider`, save a connection in Settings › AI and select it in Explain settings.

If the card cannot load Explain settings, reload Settings › AI. During an upgrade, check that the server has finished updating and reload again. The card opens once the server supplies the field list for every source. If saving fails, check that the selected connection is still saved, then retry. Expand **Fields eligible to be sent** to inspect the fields for the selected sources. Each Explain request filters those fields again for its subject and privacy rules. For a custom EA, the reader can see its reported value under Verified facts. The model can receive its input type and script status. The current providers withhold its script body. An empty field list means no model fields are registered for the selected sources.

## 14. "Settings › AI has no Apple Foundation Models card"

In the **Apple silicon Mac app**, open **Settings › AI › Endpoint** and select **Apple
Foundation Models**. Start `fm serve` on the Mac, use `http://127.0.0.1:1976/v1` with
model `system`, then click **Save** under Endpoint. Return to **Inventory summaries**,
select Apple, enable summaries, and click **Save inventory settings**. The inventory
form uses the saved connection. On v1.5.0, a fresh native installation can show Apple
in the inventory selector while hiding its Endpoint card.

**Check requirements.** The button keeps the keyboard's place while the context window
is measured, and a second press while it measures sends nothing. *Measuring the context
window…* is said beside the button, then *All three requirements are met for the saved
card* or *Not all requirements are met or verified for the saved card*. For the second,
read the reason and the next check on that requirement's line above. Both are about the
card as saved, so save a changed card before checking it.

A measurement that could not finish, and a check that was refused, are each said as an
alert with the reason, every time it happens. The button stays available: fix what the
reason names and choose **Check requirements** again. If it says the check did not
finish and a second press says the same, reload the page. The reason belongs to the press
that got it: leave the card and come back, and the block shows the card as the server
holds it, without that reason. A reason that came while another card was shown has been
said to nobody. It is said when the Apple card is next shown, a moment after the block
appears: the page reads the card again first, so that what it then says is about the
card as it is saved by then.

A **Save** that leaves the card without a measurement starts one when a measurement is
allowed: the flag is on, consent is granted, the account holds `system:write`, and the
macOS and chip requirements are met. The page says so beside **Save** and **Send** as
well, where the Requirements block may be off the screen: *Measuring the context window
for the saved card*, then one of five lines. *The saved card meets all three
requirements above*. *The saved card does not meet all three requirements*: the check
ended and one is not met, and that requirement's line under Requirements says which and
what to do. *The context window could not be measured*: `fm serve` did not answer as a
measurement needs, and the reason is under Requirements. *Check requirements did not
finish*: the request itself failed, or the server refused it, and the reason is under
Requirements. After a request that failed, this page does not know whether the window
was measured: reload it to see. *The check does not count*:
the card was saved again or removed somewhere else, as described further down. **Send**
stays off until all three are met.

**Send** goes to the fields on the card, and the three requirements are of the card as it
is saved. So **Send** also stays off while what this page would send to is not the saved
card: another base URL, another model, or another host reach. The line beside it then
says *The requirements above are for the card as it is saved, and this page would send
to another base URL, model or host reach*. Choose **Save** to make the card on the page
the saved one, or reload the page to go back to the saved card. A slash after the saved
base URL is the same card. Two cases have their own line, because **Save** cannot be
chosen in them. With a model other than `system`, the line says to change the model to
`system`: the Apple card takes no other. With an empty base URL or model, the line for
the fields says that sending needs every field filled.

When the Apple card is chosen again after another card was shown, **Send** waits until
the page has read the card's requirements again, which takes a moment. If that read
fails, the block says *The requirements could not be read*, and **Send** stays off.

A Save that starts no measurement shows no line beside **Save**. The context window's
line under Requirements says why. If it says the window is measured, the card already has
its measurement and nothing is missing. If it says the window is not measured, one of
those four was missing when **Save** was pressed, or was gone by the time the card was
saved: a macOS or chip requirement that is not met has its own line under Requirements,
and the line under **Check requirements** names the flag, the consent and `system:write`.
Put it right, then choose **Check requirements**. If the block says instead that the
requirements could not be read, reload the page.

While the window is being measured, **Save** and **Remove** on the Apple card wait. They
stay where they are, marked as unavailable, and a press does nothing until the measurement
has ended, which can take a minute; the line beside **Save** says so. In the same way,
**Check requirements** cannot be chosen while a Save is in flight. So a result is always
about the card as it stands on this page.

The three lines under Requirements are about the card this page holds as saved, and no
other. Every answer the server gives about the requirements carries the saved card it is
about, and the page takes that card as its saved Apple card. So when the card was saved
or removed somewhere else, in another window or by another administrator, the page shows
that card from the next answer on: its saved time and who saved it on the card, and the
three lines for it. Until the server has answered for the card the page holds, no lines
are shown and **Send** waits.

The fields follow the saved card when it changes that way: the base URL, the model and
the service label each take the saved value, unless something was typed in that field
since the page filled it or saved it. What was typed stays, and the line beside **Send**
says that the page would send to another card than the saved one. When the base URL
follows to another address, the models listed for the old address are taken away:
choose **Load models** again. After a **Save** of the Apple card the fields show the card
as the server saved it, so a base URL typed with a slash after it loses the slash.

A check measures only the card this page holds. If the card was saved again or removed
somewhere else before the check began or while it ran, the block says so as an alert,
and nothing is kept for the card as it is saved now. *The Apple card was saved again
somewhere else after this page read it, so this check does not count for it*: the lines
and the fields now show that card. Look at them, then choose **Check requirements** to
measure it. *The Apple card was removed somewhere else after this page read it*: no card
is saved, and **Check requirements** is unavailable until one is. Choose **Save** to save
the card on the page, or choose another card. The page does not by itself measure a
card that another administrator saved: a Save measures the card it wrote and no other.

*The Remove question was closed, because the saved settings it asked about have changed
since. Nothing was removed by it.* The question that **Remove** asks is about one saved
card. If that card is saved again or removed, here or somewhere else, while the question
is open, the page closes the question, on whichever card it then shows. Read the card as
it is now, and choose **Remove** again if it should still go.

Two lines end with a reload. *Check requirements did not finish. Reload this page and
try again*: the request failed, or another session replaced this one while it was out.
A check that the server refused shows the server's reason instead, such as the consent
being off.
*The requirements could not be read. Reload this page to try again*: the read failed.
Reloading reads everything again. If either line comes back after a reload, see what the
app was doing when it was asked: `docker compose logs app`, or for the Mac app
`backend.log` (LoonInspect › Show Logs in Finder).

A page that has been left sends nothing more for a **Save** that was still waiting on it:
it neither reads the saved cards again nor measures. The same holds once another session
has replaced the one the **Save** was pressed in, in this tab or in another: the browser
then holds another sign-in, and anything more this page sent would go out under it. If
that happens while the Save itself is out, the page says *The card was saved, but the
sign-in in this browser changed while it was being saved. Reload this page before doing
anything else on it*. The card is saved. After the reload, under the right sign-in, if
its window line says it is not measured, choose **Check requirements**.

**OpenAI-compatible model list.** Grant AI-inference consent, then click **Load models**.
Choose a name under **Models from this endpoint**, or type a model ID in **Model**.
If the list is empty, check that the server has installed models and that its base URL
ends in `/v1` for Ollama. In the native Mac app the local Ollama default is
`http://127.0.0.1:11434/v1`. If the server requires authentication, enter its key in
the card for this request. Click **Save** to keep the selected model.

**In a container**, the Apple card is offered under Docker Desktop on Apple silicon
when the host alias resolves, or when an Apple connection is already saved.

1. **Read *Where LoonInspect runs*, and the *Evidence* line under it** — the kernel, the
   CPU implementer, and the alias. They decide whether the card is offered on the reading
   alone; a card this server holds settings for is on the page whatever they say (step 3):
   - *host.docker.internal resolves*, and the verdict names macOS → the card is offered.
     Reload the page if it is still not there.
   - *host.docker.internal does not resolve*, and the verdict names macOS → the Mac is right
     and the name is not. Docker Desktop supplies it, and this project's `docker-compose.yml`
     declares it; a container started some other way, or with its own `--dns`, may have
     neither. Check it from the host — `docker compose exec -T app getent hosts
     host.docker.internal` prints an address when the name works — then bring the stack up
     with `docker compose up -d` beside this repo's `docker-compose.yml` and reload.
   - *Docker Desktop detected; the host OS could not be told …* → Docker Desktop, but no
     Apple implementer: an Intel Mac, or Windows. Apple's model needs an Apple Silicon Mac.
   - *Runtime not recognised from inside the container.* → OrbStack, Colima, Podman, Docker
     Engine on Linux, a cloud runtime such as ECS on Fargate, or the backend run outside a
     container at all. None of them is the one runtime this cut implements.
2. **Use the OpenAI-compatible card instead.** It reaches anything that speaks the OpenAI
   chat wire: Ollama, LM Studio, vLLM, a gateway, OpenAI itself. Where the alias does not
   resolve it starts **empty** rather than on a Mac's Ollama, and the Base URL field says why
   (*the local default cannot work here*). Type an address this container can reach — not
   `localhost`, which inside a container is the container — press **Send** once to prove it
   answers, then **Save**. Anthropic's card needs no local endpoint at all.
3. **The Prompt bar names the card while the evidence says it cannot work.** *Changes Prompt
   bar: shown (uses Apple Foundation Models)* under an evidence line saying
   the alias does not resolve means this server holds settings saved for that card — from a
   Mac, or from a database restored here — and the bar will dial it and fail. That is why the
   card is on this page at all, and the card says so. Select it, press **Remove**: the card
   leaves the page with the settings, and the page moves to one still on it. Save the
   OpenAI-compatible or the Anthropic card there, then reload the Changes page. If Settings ›
   AI will not load at all, turning **ai_features** off (§13) takes the Prompt bar down with
   it, so nothing dials the saved card until the page is back.
4. **You are on that Mac and the panel disagrees.** The detection reads `/proc/version` and
   `/proc/cpuinfo` from inside the container; `curl -s -b jar $BASE/api/system/ai/host`
   answers with the verdict and the evidence it was read from. `runtime` is `docker_desktop`
   only when the kernel carries `linuxkit`, and `hostOs` is `macos` only when the CPU
   implementer is Apple's `0x61`. Neither of those on an Apple Silicon Mac under Docker
   Desktop is reportable state **R**.

**R.** *Where LoonInspect runs* reads a runtime or host OS the machine is not, under
Docker Desktop on an Apple Silicon Mac; or the alias reads *does not resolve* while `docker
compose exec -T app getent hosts host.docker.internal` answers with an address. Report the
*Evidence* line, the body of `GET /api/system/ai/host`, `docker compose exec -T app cat
/proc/version`, your Docker Desktop version, and the build from Settings › Support.


## 15. "I deleted a smart group and the Changes page says nothing"

Deliberate, and the run log says so. Deleting one group removes it from every member at once,
and one change per Mac would bury the sweep under tens of thousands of rows describing the same
click — so they collapse to level **low**, which the default *High + normal* preset does not
record at all, and the sweep writes one line per deleted object instead ([`change-log.md`](change-log.md) §1).

1. **Find the line.** Open the connection's run panel (or `GET /api/runs/{jobId}/log`) for the
   first sweep after the deletion: *smart group "…" is gone; its N per-device removal rows
   collapsed into this line at level low*, then a sentence saying whether those rows were
   recorded. `objectKind`, `objectId`, `rows`, `departedAt` and `rowsRecorded` sit beside it; a
   deleted extension attribute reads the same with `extension attribute`.
2. **Keep the rows next time — only next time.** The rows this deletion would have produced were
   never written and nothing shows them after the fact: the membership is already gone, so no later
   sweep derives its removal again. Settings › Change tracking → **Everything** keeps the *next*
   deletion's rows, at **Level: Low** on Devices › Changes — where the row names the group but not
   why, because the page prints no sentence for this cause. `objectDeparted` reads in `GET /api/changes?minLevel=low`.
3. **No line at all.** First rule out the three gates that drop the removal before the collapse sees
   it — this instance at *High only*, smart-group (or extension-attribute) changes switched off under
   Settings › Change tracking, or that group muted: each writes no rows **and** no line. Otherwise
   nothing departed. The census that finds a deletion runs at the start of the sweep, and a refused or
   collapsed one departs nobody and says so in the same run panel: a warning-level *departures reconciled*
   line with `skipped=empty_census`, `collapsed_census` or `not_readable` — the circuit breaker for an API
   role that lost **Read Smart Computer Groups**. Grant it and re-run. A line whose `objectId` names a group still in Jamf is reportable state **S**.

**S.** A collapse line for an object that still exists in Jamf. Report the line, the
`jobID`, and the build from Settings › Support.

**A group is missing from Devices › Groups.** If the scope bar shows a different Jamf connection from the one that owns the group, choose **Clear device scope** to see groups across connections. This also clears the other device conditions. Clear the name search, kind and site filters, and turn off the empty-groups filter. That filter shows a group only when both its member count and its unknown count are zero within the selected device scope.

If the group is still missing, open the latest catalog or device sweep run log for its connection. Look for “Smart group definitions unreadable” or “Static group definitions unreadable”. Check that the Jamf API role has **Read Smart Computer Groups** or **Read Static Computer Groups** for the missing kind. Check that the v3 group list returns complete pages with distinct group IDs and a consistent total count. For smart groups, check that each detail contains a nonblank name and a criteria array. If the detail supplies an ID, it must match the requested group. A supplied siteId must be a string or null. Rerun the catalog after correcting an incomplete response. A successful read includes groups with zero members.

If a group detail request says “Group unavailable”, check its connection and group ID, then check that the catalog collection observed its definition. Membership counts use the Macs in scope on that connection. A Mac without a membership observation counts as unknown.

**Changes shows a recorded addition or removal with unverified membership.** An addition records that the group appeared in the Mac’s inventory. A removal records that it appeared in the previous inventory. To establish a join or leave, LoonInspect also needs a complete group list from the observation where the group was absent. If both observations list the same group, Changes says so on the retained edit. For an entry without a usable group ID, Changes identifies the group as unknown. Older observations can also lack completeness information. In the group’s Explain panel, **Membership at last inventory** gives the observed state. **Membership since** shows a date and a link when a recorded edit confirms the start of that state.

## 16. "A Mac I deleted in Jamf is still listed, or a Mac vanished from the list"

LoonInspect notices which Macs a sweep stopped returning, then asks Jamf for each of those by its
Jamf ID. Only a **clean census** may judge — a device sweep that succeeded and carried no RSQL
selector — and a Mac enters a **seven-day tail** only when Jamf answers that the computer does not
exist (a 404). It asks because Jamf's inventory is read a page at a time: a computer deleted in Jamf
while a sweep reads moves every later one up a row, and one that is still there can land on no page.
A Mac Jamf returned that the sweep then failed to record still counts as present, so it never departs
through its own failure, and the census judges everyone else. A Mac in the tail is still listed,
still counted, its row chipped *Leaving the fleet* and its page saying *Not returned by Jamf since
⟨date⟩; leaves the fleet on ⟨date⟩*. Seven days later it **leaves the fleet** — out of **Devices**,
out of the device count on the Overview — and nothing is deleted: its row, observations and whole
change history stay, and **Show departed** in the filter bar (`includeDeparted=true`) reads it back chipped
*Left the fleet*. A sweep that names it again puts it straight back — by Jamf computer id, or by
**serial and UDID** on the same connection, which is how a wiped or re-enrolled Mac comes back.

1. **The Mac is still listed and you deleted it in Jamf.** Open the newest device-sweep run
   (**Runs**, or `GET /api/runs/{jobId}/log`) and read its last lines.
   - *device census: N observed, …* → the census ran. `departed 0` with this Mac among the
     `N observed` means Jamf still returned it: it was not deleted, or it lives in a
     different Jamf Pro instance than this connection points at. Check it in Jamf Pro.
   - *device census not taken; this sweep was not a clean one*, `reason=selector` → that
     collection carries an RSQL selector and proves nothing about Macs outside it. **Settings ›
     Connections › Collections**: the sweep with an empty **Selector** takes the census. Run it.
   - *device census: …; N Macs Jamf returned but this sweep failed to record counted as present,
     not departed* → the census ran and judged every other Mac. Those N were returned by Jamf,
     so they are present, and each keeps the inventory recorded before (`devicesFailed`, and a
     *device failed; sweep continues* line each). Fix what those lines name — §49 when it says
     *was not recorded*, otherwise path 1 or 2 — and the Mac records on the next sweep. Builds
     before this one wrote *device census not taken…* with `reason=device_failures` instead and
     departed nobody until a sweep failed no Mac at all.
   - *Jamf's inventory pages did not name N Macs on record, so this sweep asked Jamf for M by Jamf
     ID: …* → the answers, counted. Those *no longer in Jamf* depart on this sweep. Those *still
     there* were read by ID and stay: if yours is one, it was not deleted in this Jamf Pro.
   - *Could not be checked: N Macs that Jamf's inventory pages did not name.* → Jamf gave
     neither the computer nor a 404, so each counts as present. The line names the first one's Jamf
     ID, the reason and what to check. Fix that and run the collection again.
   - *Not asked for: N Macs that Jamf's inventory pages did not name* → each counts as present, and
     the line says why. *Because a sweep asks for at most 500*: many computers left Jamf at once, and
     each sweep departs up to 500 more. Run the collection again to go on now, or let its schedule do
     it. *Because it stopped after 3 reads in a row had no usable answer*: the *Could not be checked*
     line above it says what was wrong. Each sweep asks in a new order, so computers Jamf always fails
     on do not keep the others from being asked for.
   - *device census: …; N Macs on record that Jamf neither returned nor said are gone counted as
     present, not departed* → the total the last two lines left present (`unconfirmed`). With
     neither of those lines on the run, a webhook recorded the Mac while the sweep was closing, and
     the next sweep reads it.
   - *device census refused: only N of M Macs came back, fewer than half the fleet*, or
     *device census refused: the sweep returned no Macs at all* → departing a fleet on a short
     read is refused by design. Usually a lost privilege or a short page: path 1.
   - no census line at all on a finished sweep → reportable state **T**.
2. **A Mac vanished and nobody deleted it.** It left the fleet, which takes seven days of clean
   censuses that never named it. **Show departed** (`includeDeparted=true`) lists it again with
   `departedAt` — the first clean census that did not return it — and its page, observations and
   changes are all still there by id. If Jamf Pro still holds the Mac, ask Jamf for it with path
   2's `curl` against `/api/v4/computers-inventory`; if Jamf returns it, reportable state **T**.
   Builds before this one could depart a Mac that was still in Jamf when another computer was deleted
   while the sweep was reading; the next full sweep put it back. Your SIEM then holds a
   `subject.departure` and, about one sweep later, a `subject.returned` for a Mac nobody deleted.
3. **You re-enrolled the Mac and it is still departing.** A wipe, a rebuild or a re-enrolment mints
   a *new* Jamf computer id and keeps the board, so the return is matched by **serial and UDID
   together** on the same connection, counted as *returned N (M by serial, under a new Jamf id)*.
   The old id is then **retired**: its row serves out the tail it started, chipped *Leaving the
   fleet* until day seven — one Mac under two rows for a week — unless a sweep names that old id
   again, which puts it straight back. If Jamf later hands the **old** id back while the new one is
   the one now gone, the Mac is listed under the old id and the new one serves out its tail — the
   same picture mirrored, and nothing to fix. If yours is not in the count, read the census line's last
   clause. *…; matched by Jamf id, and by serial with UDID* → both keys were there, so compare them
   on its page against Jamf Pro's: one differs, and a **new UDID under the same serial is a
   logic-board repair**, a lineage event rather than a return. *…; matched by Jamf id only: this
   sweep's sections carry no hardware, so no serial to match on* → the collection carries neither
   **hardware** nor **extension attributes** (which force it back in); add either. A serial is
   Apple's and an instance's view of it is not, so a Mac moved to a *different* Jamf Pro departs
   here and enrols as a new Mac.
4. **Your SIEM saw nothing either way.** A Mac ships under the sourcetype `loon:departure`
   ([`splunk-setup.md`](splunk-setup.md) §7), and the census line above counts what it sent:
   `eventsEnqueued` the notices and returns, `macsRemoved` the tails it closed. A departed Mac sends
   `state: departed`, `noticeDay` 1..7, **one per UTC day**: a day with no clean census is never
   backfilled, so `noticeDay` jumps. After seven days one `state: removed` closes the tail, without
   waiting for a clean census. A sweep that names the Mac sends `subject.returned` and no notice under
   that id; a re-enrolment names a new one, so the retired id still closes and `priorJamfProID` joins
   them. Counted here, absent in Splunk, is path 3 — both names must be in `subscribedEvents`; zero is **T**.
5. **An alert closed itself, or the nightly numbers moved, and nobody touched anything.** A
   Mac leaving takes its open latches with it — the sweep is what closes a latch, and a Mac
   that left is never swept again, so one left open would read as *true of the fleet* for ever.
   The run says so on whichever line that sweep wrote — *device census: …*, or *device census not
   taken…* when it was not a clean one: *…N open alert latches closed on Macs that left the fleet;
   nothing was deleted*. **Nothing was** — `GET /api/alerts?open=false` lists the row with
   `closedReason: "device_departed"`, which is what tells it from an ordinary `app_gone` close,
   and the Mac's apps, observations and changes are all still there (closed rows then age out
   at 30 days, like run history). No `closedReason` at all means the row closed before
   2026-09-16, when the reason started being recorded; not a fault. The same day is the answer
   to the numbers: the posture tape counts the fleet without its departed Macs — device counts,
   alert counts, and every app, catalog, patch and vulnerability key that counts what a Mac
   carries ([posture-snapshot.md](posture-snapshot.md), *Departed Macs*) — so a Mac's numbers
   leave on **day seven of its tail**, not the day you deleted it in Jamf, `devices.departed_24h`
   says how many left that night, and captures written before 2026-09-16 counted deleted Macs
   and cannot be corrected. The close rides step 4's terminal: **the same sweep that sends
   `state: removed` closes the latch**, clean census or scoped, so the two surfaces move together
   and a connection swept only by a selector never ships a closed tail to a SIEM while the app
   still lists the alert. An open latch still sitting on a Mac that left *is* a fault: no device
   sweep has run since it crossed day seven (step 1), and if one has, state **T**.
6. **Every Mac of one MDM left at once, and the rows say *Connection retired*.** Somebody pressed **Retire** on that
   connection (Settings › Connections, which lists it as *Retired ⟨date⟩*; the audit log's `connection.retired` says who, and
   how many Macs). That takes its Macs out of every current list and count at once, with no seven-day tail, and closes their open
   alerts and findings as *left the fleet*. Nothing is deleted: **Show departed** lists them, and each page keeps its history.
   No `subject.departure` is sent, because no Mac was found missing.
   - **To bring them back**, press **Reconnect** and enter the connection's credentials. The Macs return at once, and the next
     sweep brings them up to date. A webhook secret has to be set again.
   - *This connection was retired and its credentials were removed* → what a sync, a collection's **Run now** or a change to
     active answers until then.
   - *A sync is running on this connection … then retire the connection* → wait for the run it names, then press **Retire** again.
   - Retiring removes the credentials from LoonInspect only. Delete the API client in Jamf Pro, or the token in Addigy, as well.
   - An Addigy connection keeps its organization ID, and reconnects only with a token of that organization.
   - The nightly posture numbers fall by the retired Macs from the next capture, and `devices.departed_24h` doesn't count them.
7. **You want it gone for good.** Nothing removes a Mac's history today — not this, not
   deleting the connection. Honouring a Jamf deletion as an erasure is a stated, deliberate
   deferral (`future`); [`jamf-observations.md`](jamf-observations.md) §8 says what is held.

**T.** A finished, unselected, failure-free device sweep whose log has no *device census* line;
a Mac Jamf returns on the sweep's own endpoint that still departs or stays departed; a census that
departs a Mac and enqueues nothing for it (`eventsEnqueued: 0` beside `departed: 1`); or an open
alert latch still on a Mac that left the fleet after any device sweep has run since. Report the
run's `jobID` and its log, the census line if there is one, the Mac's Jamf id, the collection's
**Selector** field, and `docker compose logs app --since 30m`.

## 17. "The evidence report is empty, or every row says it was not reported"

The report is a document a person files, so it never leaves a reader to infer why it is thin: every
state below prints its own sentence in a **Read this first** box at the top of the page, above the sum.
Read the box first, then the step here. **Posture › Compliance** is the report on screen — pick the
connection, set the window — and **Download** on that page takes the same answer as one file
(`GET /api/evidence/report.html`, the object at `…/report` inside it). **Settings › Connections** keeps
a link to that page on the connection's row. Both doors need the **Auditor** role's `audit:read`.

1. **The report is refused outright**, on screen or as a download. Three refusals, each carrying its
   sentence in the red line where the report would be:
   - *This connection has no observations…* → the observation ledger is written by a **device sweep**
     and nothing else, so a connection that has only run catalog refreshes or webhook runs has none.
     §2 step 5 has the rest.
   - *The report window is empty: `start` must be earlier than `asOf`.* → on Posture › Compliance,
     **Window opens** is on or after **Dated**. Blank is the endpoint's default, not the epoch: **Dated**
     is then the ledger's last collection and **Window opens** the ninety days the row's link asks for.
   - *The evidence report cannot be rendered: the baseline rule catalogue could not be read…* → the
     report refuses rather than printing part of a catalogue, because a rule that failed to load reads
     exactly like a passing fleet. The sentence names the file it looked for, or the version it is at
     when that is a version this build does not read. Both renderings refuse, the object and the page.
     This is reportable state **U** — nothing about the fleet is wrong.
2. **The report draws, and says *No observation in this window*.** The window closes before this
   connection's first observation, or opens after its last. The connection is not broken and no Mac is
   named because none had been seen yet. Open the connection's run panel for the newest device sweep and
   read its finish time; ask again for a window that reaches it.
3. **It says *Some of this window has no observation behind it*.** Days the report holds no document
   for, counted as *no observation* rather than folded into met or unmet. **Several facts read that way
   and the page cannot tell them apart**, so the box names each and this step separates them. Find the
   Mac and the dates in the **Every interval** table first — the stretch is a row of its own, with its
   own start and end — then:
   - The stretch runs from the window's **opening** to that Mac's first observation → the window opens
     before the Mac was enrolled, or before this connection's ledger does. Expected on any window older
     than the connection, which the default ninety days often is. Nothing to fix.
   - The stretch runs from that Mac's **last** observation to the report's `asOf`, and other Macs kept
     reporting through those dates → that Mac has gone quiet. The sweeps ran; this one did not answer.
     §16 is a Mac that left the fleet; §1 is one the collection's **Selector** never asked about.
     A collection whose sections leave out **general** (an hourly applications-only sweep, say) still
     reads such a Mac every run, but it reads Jamf's stored copy and not the Mac's report time, so it does
     not count as observing the Mac; its run log says *This sweep does not read the general (GENERAL)
     section…*. The start of the stretch should match **Inventory reported by Jamf** on the Mac's device
     page (**Last Inventory Update** in Jamf Pro): if it does, the Mac stopped reporting to Jamf, and that
     is the thing to chase.
   - The same closing dates are missing for **every** Mac → no device sweep has run since. Open the
     connection's run panel for those dates: a scheduled sweep that did not fire is §1 or §12, and one
     that ran and failed has a run row that says why.
   - The window was asked for after it closed (its **Dated** is in the past), and the stretch is the last
     two days or less before it, for a Mac that kept reporting (longer across a stretch an earlier build
     recorded, which reaches back to that stretch's first read) → expected. The ledger keeps a run of
     identical reads as its first and last read, so it cannot say which of the later ones came before
     **Dated**; the report says less rather than more, counts and cites only that run's first read, and
     leaves those days unanswered. Nothing to fix: the same window asked for on its own last day read them.

   Days *between* two of a Mac's reads are never in this figure, however many. They read as the state
   last seen — met or unmet — carried forward, and **Every interval** prints the silence under **Longest
   gap** when it is over two days: a Mac with its firewall on that is away for fifty days and comes back
   with the same record reads met across those fifty days, with a fifty-day gap on the same row. Reads less than two days apart that
   say the same thing are kept together and the time between them is not measured, so a dash or a gap
   under two days means none wider. A stretch an earlier build recorded may still be bridged with no gap
   shown; from this build on, the next silence over two days is on the record.
4. **It says *This report is dated later than the last collection it could read*.** The tail between the
   last collection and `asOf` is counted as not observed rather than as the last known state carried
   forward — a Mac silent for three weeks is not a Mac that passed for three weeks. If a sweep should
   have run since the named time, that is the thing to check, not this page.
5. **It says *The runs behind the oldest part of this window are gone*.** Expected, and the one sentence
   here that reports a success. Runs are purged after `RUN_RETENTION_DAYS` (30) while the observation
   ledger has no purge path at all, so a report covering last March is sound long after the run that
   collected it stopped being listed. Nothing to fix: the evidence is the ledger, not the run row.
6. **Every verdict reads `notReported`.** Two different causes, and the box says which.
   - *…recorded under contract version X while this build's rules are written against v0* → the
     observations were written by a different contract version, and a rule's field is a path into a
     contract, so the rules are left unapplied rather than guessed at. Report the pair as state **U**.
   - No such sentence, and only *some* rows read `notReported` → those are fields the sweep's sections
     never collected, which is a fourth thing, not a failure. Widen the collection's sections (Settings ›
     Connections › Collections) and the next sweep answers them.
7. **The three-way sum reads more days than the window.** Not an error. The identity *met + unmet + not
   observed = the window* holds for **one Mac under one rule**, and every row of that table is above
   that grain, so each figure is the window multiplied by the rows folded into it: a rule's row counts
   the window once per Mac, and the fleet's row once per Mac per rule. A forty-day window over five Macs
   and ten rules is 200 on a rule's row and 2000 on the fleet's. The table's heading says **= the window
   × rows** and the paragraph above it gives both multiples and the window's own length, so the
   arithmetic can be checked on paper. The dates a *day* is counted under are in **Every interval**.
8. **It printed badly.** Print from a browser to A4 portrait with headers and footers off; the page
   carries its own margins and repeats both the refusal line and each table's heading on every sheet.
   Nothing is fetched while it renders, so a machine with no network prints the same page. A digest that
   wraps across two lines is wrapped, never shortened — every character is there.

9. **Posture › Compliance says the sum does not close, or has no connection to offer.** States the
   download cannot reach, every one of them printed on the page rather than left out.
   - *The sum does not close* → a fault, not a reading: the page checks *met + unmet + not observed = the
     window* on the exact seconds before it draws the tables, and prints both figures it got. The days
     round to two places and can land a hundredth either side (step 7); this check never reads them, so a
     mismatch is the object disagreeing with itself. Report it as state **U** with the connection, the
     window and those figures — Download takes the object it was computed from.
   - *The connections could not be read…* → the picker reads `GET /api/mdm/connections`, which needs
     `connection:read` beside the `audit:read` that opened the page. A **refused** read names that
     permission — the **Auditor** role holds both, so check the role at Settings › Accounts; any other
     failure sends you to Support. *No connection to report on* means the read worked and there is none.

**U.** The catalogue refusal, a contract version this build has no rules for, or a sum that does not close.
Report the sentence from the box, the build from Settings › Support, and `docker compose logs app --since 30m`.

## 18. "Posture is not in my sidebar, or Vulnerabilities lists nothing"

**Posture › Vulnerabilities** opens **Current findings** for readers with `vuln:read` when a
vulnerability corpus is available to the organization or an administrator enables the listing
override. Without one, the tab is not listed and the page opens **Patch policy** for readers
with `app:read` (§22 and §33).

1. **Current findings is missing.** Open `/posture/vulnerabilities/findings` directly.
   With no assessment available, expand **How to get vulnerability assessments**. Follow §5
   steps 1 and 2 to check the sharing tier and whether a corpus is installed. Existing
   finding ID links and saved filter links still open the findings workflow.
2. **You want the tab visible before data arrives.** An administrator can enable
   **Posture › Vulnerabilities** in Settings › Feature Flags. This lists the tab.
   The banner remains until an assessment is available.
3. **Someone turned that flag on and your session still hides it.** Each session reads the
   flags and the corpus once, when it signs in. A change made in another browser, another
   tab or by another person reaches yours at the next reload — ⌘R. Deliberate, and not a
   fault; § 13 step 4 says the same of Settings › AI.
4. **The page says *a corpus is loaded and this organization's apps are being judged
   against it*.** Also not a fault, and not a fourth state: an epoch has arrived and this
   organization's builds have not been joined to it yet, so every row would read *outside
   the corpus* and a list of them would read as *no findings*. The words are the page's own
   — *that happens the moment a corpus arrives, and the hourly refresh is the backstop* —
   and since #554 they are true for seconds: the exchange that imports the epoch runs the
   join itself, for every organization, and the log shows `vulnerability answers re-judged
   after import` right after the corpus line (§5 step 3). The hourly catalog refresh closes
   it without any Mac checking in if that pass failed; **Refresh** on Devices › Applications
   › Catalog does it now. Still saying it more than an hour after the corpus date moved,
   with the tier on, is reportable state **V**.
5. **A filter is refused rather than answered.** Filtering by findings, KEV, band or
   *outside the corpus* on an organization nothing answers for is refused: `409` from
   `GET /api/catalog?vuln=findings`, in words that name both causes and point at
   [`vulnerabilities.md`](vulnerabilities.md) §8 — *Nothing is answering for this
   organization, so a vulnerability filter has no rows to be right about*. **On the
   Vulnerabilities page you meet that refusal as the banner, not as that sentence**: the
   page asks for findings on every load, so a refused read leaves the corpus banner and its
   *why* block standing alone — step 1's screen, reached by a different road. The words
   themselves are for whoever reads the API or the access log — and for the Devices list,
   which prints them (step 9). It is refused rather than answered empty on purpose: an
   empty list under *findings* reads as *nothing found*, which is the one thing this product
   must never say about apps nobody looked at. Step 1 is the fix.
6. **The page ends with the lists: there is no *By the numbers* at the foot.** Not a fault.
   Those four figures are rows of the nightly posture capture, which is read under
   **audit:read** — a permission the viewer role does not hold — and the band is planned
   against that permission rather than rendered into a refusal, so the account is shown every
   list and no band. Sign in as a role that holds it (analyst, auditor, administrator) to see
   them. A band that *is* there with a dash for a figure is a different thing, and the sentence
   under it says so: that key wrote no row that night, which is never a zero.
7. ***Longest exposed* is empty, or shows no age, while *Most exposed* lists apps or builds.**
   *Most exposed* is grouped by app unless **By build** is pressed; *Longest exposed* is always a
   list of builds. The band
   says which of three things happened; read its sentence. *The longest-exposed list could not be
   read, so it is not shown.* → it is a **separate request** from the list above, and either can
   fail while the other answers; reload. *No build with findings here carries a publication date.*
   → the band is **always** the builds with findings, whichever *Popular filter* narrows the ranked
   list above (its hint says so), so under *Outside the corpus*, *No findings*, or a search matching
   only such builds it is right to be empty — and the chips ride in the address, so clear them
   rather than reloading. That sentence with **no chip pressed and the search box empty**, or every
   row reading **—** under the age, is ours: every finding the corpus serves carries a publication
   date, so nothing about your fleet is wrong and nothing here will fix it: reportable state **W**.
8. ***Easily patchable* is empty though Jamf Patch lists newer versions.** Three causes, in this
   order, and the first is the usual one. **The newer release has not been judged yet.** The
   release Jamf names moves on the Jamf clock and the corpus answers on its own, so between the
   two a build carries a newer version with no answer about it — and a build with nothing to
   compare is not ranked. **Refresh** on Devices › Applications › Catalog does it now; the hourly
   catalog refresh does it anyway. **The newer release is outside the corpus.** The corpus holds
   no row for it, which the application record prints in the warning colour as *updating to X: not
   in the corpus of …*; a release nobody assessed never counts as closing anything, so the build
   waits here until the corpus covers it. Nothing to repair. **The update opens more than it
   closes.** The newer build carries more findings than the one installed — the fleet's own
   Wireshark did, 17 against 94 — and this section lists what an update would *close*, so such a
   build is left off rather than ranked last. The application record's own line prints both
   directions, and *Most exposed* still lists the build, under **By build** or behind its
   app's row. None of the three is a fault.
9. **The Devices list prints that sentence where its Macs should be.**
   `GET /api/devices?vuln=findings|kev` is the same refusal one grain up (#535), and it is
   reached the other way round — by a link somebody pasted, on an organization nothing
   answers for, rather than by opening a page — so the list prints the words themselves in
   place of its rows. Nothing beneath them counts anything: a refused question has no
   total, so the count and the pager are gone rather than reading *0 devices total*. The
   filter bar offers no *With findings* / *On KEV* chips here, because a corpus has to
   answer before there is anything to select; what it does offer is **the one chip the link
   carried, with an ×**. Click it and the list answers unfiltered, which is what the
   sentence's own last clause tells you to do. Then step 1, for why nothing answers.
10. **You looked up a finding id you know is on a Mac, and the page found nothing.** Type an id in
    the search box and press Enter, or follow one from an app's row, and the page lists the builds
    whose stored answer *names* it. Three things keep an id off those lists, in this order. **The
    list it would be named on is capped.** A build's id list holds ~50, KEV first, while the count
    beside it counts every finding ([`vulnerabilities.md`](vulnerabilities.md) §4e) — so an id past
    the cap is counted on that build and named nowhere, where no lookup can see it. The page says
    how many of your builds are capped above its results; a number there is the likeliest answer.
    **The build's answer came from a corpus that has since moved.** A row judged by an epoch that is
    no longer answering reads *outside the corpus* whatever ids it stores, so it is not searched;
    the hourly catalog refresh rewrites it, and **Refresh** on Devices › Applications › Catalog does
    it now. **The build reads *outside the corpus*.** The corpus holds no row for that exact build,
    so nothing was ever named for it — not a clean bill, and not a missing id. None of the three is
    a fault, and the page never says *not on your fleet* for any of them.
11. ***No Jamf fix path* lists nothing.** Read the sentence, because that chip's empty state is
    the **good** news it exists to look for: *every build with findings here is matched to a Jamf
    Patch title, so none is left without a fix path*. The chip is the builds carrying findings
    that **no** Patch title covers — findings with no managed remediation — so an empty list
    means every one of them has a title to push, which is a fleet in better shape than the chip
    was pressed to find. Nothing to repair, and nothing is hidden: clear the chip and *Most
    exposed* lists those builds again with their counts. Two neighbours worth telling apart. With
    a **search term or a band** beside the chip the sentence is the ordinary *no build in this
    catalog matches that filter* instead, because a claim about every build with findings is not
    one a narrowed set may make. And a build with **no findings** never appears here whatever its
    title status — this is `findings` narrowed by the fix path, not a list of unmatched builds;
    § 6 is where a title that should have matched and did not belongs. **If you are
    reading *no build the fleet carries has a finding against it in this corpus* under this chip,
    that is ours and not your fleet**: the chip shipped on 2026-09-17 saying the unnarrowed
    list's sentence, which is false wherever *Most exposed* above it lists a build, and the
    release that follows corrects it.
12. ***Seen here* is younger than *Oldest published*, or is a dash.** Younger is the design, and
    usually much younger: the two columns are two clocks. **Oldest published** counts from the day
    the world published the finding; **Seen here** from the first time *this container* saw it on
    one of your Macs, so on a fleet you connected last month a build reads *900 days* beside *20
    days* and both are right — the second uses your fleet's history. When findings are
    first checked for an existing Mac, initial records can use reconstructed dates:
    the build's recorded arrival, otherwise the Mac's earliest recorded observation,
    otherwise the date of that check.
    These dates estimate history rather than prove when a finding was first detected;
    later findings use their own observation and existing dates are not rewritten.
    A **dash** is an absence and never a zero, with two checks behind it. **Findings have
    never been checked for a Mac carrying this build.** Open its device page and read
    **Findings first checked**: a sentence saying findings have not been checked confirms
    this state. A timestamp means its first check completed, even if it found no findings;
    it is not the first detected date of a CVE and does not move on subsequent sweeps. It is
    the pod's clock at that check, not the Mac's report time: a marker earlier than the day
    this pod's finding ledger first ran (a pod upgraded across #597 before #646) was copied
    from the report time at the first check and is not rewritten.
    Run a device sweep to record the initial check (§ 2 for a run that reports nothing,
    § 12 for one connection whose sweeps all fail). A recent **LoonInspect last read it**
    timestamp alone does not prove findings were checked.
    **The id is past that build's cap** — a list holds ~50 while the count counts every finding
    (step 10), so an id nobody named is an id nothing can record, which the Lookup page words as
    *Not tracked by id here* and not as *no Macs*. Neither is a fault; a dash beside a findings
    count on a build whose carrying Macs all have a **Findings first checked** timestamp
    is neither, and is ours — report the app and version, its findings count, and the
    Mac's four clocks.

13. **The page says it checked only some of the installed builds, or the lists look short.** The
    line above the search box counts installed builds, not findings: how many the answering
    corpus could check, and how many have no verdict. A build with no verdict is *outside the
    corpus*, which is not a clean result, and it appears in none of the ranked lists. **List
    them** opens those builds; where the action is offered, **Request coverage** on a row asks
    LoonSec to add its title (§21). *The number of builds this corpus covers could not be read*
    means that one read failed while the lists did not: reload the page. **Macs** under *Popular
    filters* opens the device filter from Devices › Applications (`device:read`); once applied,
    the line, every list and each row's **Macs** count are read inside it, and the address
    carries it as `deviceScope`. *By the numbers* is the nightly capture for every Mac and is
    not narrowed. Its finding figures count one per Mac, app and finding at each Mac's last
    inventory, so they do not equal a sum of the rows' build counts.

**V.** The page says *being judged against it* more than an hour after the corpus date
moved, with the tier on and the hourly refresh running. Report the date the banner shows,
what **Refresh** on the Catalog tab did, and `docker compose logs app --since 2h |
grep -iE "vulnerability library|re-judged after import"` — the second pattern is the line
the import writes per organization, or the `NOT re-judged` line naming why it did not.

**W.** *Longest exposed* says *no build with findings here carries a publication date*, or carries
no age at all, while *Most exposed* lists apps or builds with **no chip pressed and the search box
empty**. Report the corpus date, one app name and version from *Most exposed* (press **By build**,
or open an app's row), and what that build's row says under **Oldest published**.

## Inventory AI summaries

**Automatic is missing under Settings → AI → Inventory summaries.** Turn on **AI features**
under Settings → Feature Flags, then grant inference consent under Settings → AI. Under
Endpoint, save two eligible private services and check the Apple requirements. Two cards
that reach the same address and port count once. A hosted endpoint cannot qualify. Reload
Settings after correcting a connection.

**Automatic is selected but only one service qualifies.** Summaries can still use that
service. Check the other saved connection or choose a provider manually. Removing a
card does not change a saved selection. Queued work that no service has received
can wait until its original one-hour deadline. No summary under Automatic falls back to a
hosted service. Changing between Automatic and a provider drops the summaries still queued
under the earlier choice, with the reason `configuration_changed`. The recorded changes stay.

**One service refused a connection.** Check the attempts in **AI Activity**. When the
operating system confirms that the connection was refused before the summary could reach
the service, Automatic immediately tries another eligible private service if one is
free. AI Activity counts both attempts: one under **Service unavailable** for the
stopped service, one under **Useful result** for the other. A service that refuses while
LoonInspect asks Ollama which models are loaded adds no attempt there. Check the saved
address and port under **Settings → AI** and restart the stopped service.

**One service answers with an error (`http_status`, `malformed` or
`ollama_model_unavailable`).** The summary that met the error has failed and does not
move to the other service. Automatic then gives the failing service no new summary for
30 seconds, and doubles that pause after each further error, up to five minutes. Expect
about fifteen such failures in the first hour while the other service takes the rest.
Under **Settings → AI**, test that card's address, key, model and options. For Ollama,
load a compatible model or choose a fallback. Saving a corrected card ends the pause.

**One service's summaries keep failing with `unsupported_number`, `unsupported_no_change` or
`invalid_summary`.** The service works, but LoonInspect rejects what its model writes. After
ten calls in a row with no usable summary, Automatic sends new summaries to the other private
service for a while, if that one does better, and the container log says so. Waiting summaries
then show `waiting_for_service`, although one service is idle. The failed summaries in Device
history name the service. Under **Settings → AI**, choose another model for that card, or
shorten the preference under **Inventory summaries**. The pause ends with the first reply
LoonInspect accepts, or when you save the card.

**A summary still waits or fails.** A timeout or interrupted response can mean the
service already received the request. Any retry stays on that service. After a refused
connection, a summary waits for the other service if that one is only busy, and uses no
further attempt. If both connections are refused, the normal retry delay applies. The
delay is 30 seconds after the first attempt and 60 seconds after the second. An
immediate second attempt counts toward the same three-attempt limit and never extends
the original deadline. After the third failed attempt the summary has failed for good,
with the reason `unreachable` or `timeout`. While both services refuse connections,
expect about one such failure a minute. The other summaries wait and run once a service
returns. The Mac app skips a local listener it cannot verify before assigning new work.
If the final policy check stops a request before sending, AI Activity counts the attempt
under **Attempts** and not under **Dispatched**.

**Automatic is selected but inference consent or AI features are off.** The worker drops
queued summaries when it checks the policy. They do not wait for a service. For future
summaries, turn on **AI features** under Settings → Feature Flags and grant consent
under Settings → AI. A saved Automatic choice does not grant consent.

**Device history shows a wait (`waiting_for_service`).** Open **View recorded changes**
to see the local evidence immediately. The services can be busy with other summaries, or one
can be passed over because its replies kept being rejected (above). Check queue age and the
listed outcomes under **Overview → Inventory AI**. If it keeps growing, check the private services
under Settings → AI. Restore an eligible service before the displayed deadline or select a
provider manually for future summaries. Waiting uses no attempt and never extends the original
deadline. If the deadline passes before a private service was free
(`expired_waiting_for_service`), the evidence stays available.
Check the saved endpoints and confirm that each service is running
before relying on future summaries. For other expirations, check **Overview →
Inventory AI** for overloads and queue age before increasing the workload.

**Device history shows a wait for a paused service (`waiting_for_paused_service`).** One
private service answered with an error, and the pause described above is running. The
waiting summary has not failed, and the wait uses no attempt.

1. **On the device's history card**, read the service and the error after the wait. The
   summaries that failed before it name the same service.
2. **Settings → AI → Endpoint**: open that service's card and correct what the error names.
   **Send** tests the card with only the key typed into the form, so type the key again
   first. A blank key can be refused even when the saved one works. For Ollama, a rejected
   key can also show as `ollama_model_unavailable`, because LoonInspect asks Ollama for its
   models before it sends a summary.
3. **Save the corrected card.** That ends the pause, and the queued summaries go on. Without
   a change, one summary tries the service again each time a pause ends.

To see how often it happens, open **AI Activity**, then **Filter by service, purpose, model
or outcome**, and set **Outcome**, for example to **Authentication refused** for a rejected key. A missing Ollama model adds no
attempt there. A summary whose hour ends during a pause shows
`expired_waiting_for_paused_service` with the service, and the recorded changes stay
available. The container log has a line for each pause with the service and the error.

Inventory delivery does not wait for its summary. For absent or late summaries, provider
selection, one-hour expiry, overload/capacity logs, and Splunk time correlation, follow
[inventory summary troubleshooting](inventory-summaries.md#metrics-and-diagnostics).
`No updates` means a comparable observation changed none of the declared evidence scope;
it never substitutes for an expired job or incomplete observation. The scope is apps and their
findings, OS version and build, FileVault, SIP, Gatekeeper, the firewall, and extension attribute
values (#644). The device-history card names it in the sentence, and adds which ledger sections
the observation did record changes in.

**An extension attribute changed, but the AI says “No updates”.** Three checks, in order. First,
Settings → Change Log: the definition is muted, or the current level does not log extension
attribute updates — the summary follows exactly that policy, and a muted definition is never
evidence. Second, the collection's quarantine (Settings → Connections → the collection): a
quarantined definition never reaches the snapshot. Third, the point before it: the first
observation of a device after the upgrade to #644, or after a definition is created, reads
“AI comparison baseline established” — there was no earlier value to compare — and the change
is briefed from the next observation on. If the card reads “baseline” on every observation,
the section is dropping out of the aperture between reads; the Changes page shows which.

Only meaningful completed/cached changes produce a SIEM summary event. No-update, baseline,
incomplete and drop outcomes are local counters/state. Open Overview’s diagnostic reasons for
the next check; unexpected-error container logs carry safe exception types and stack locations.

## Device history does not show a value or summary

On the device page, check the selected observation and its collection time. “Not observed” means
that field was missing; “Not collected in this observation” means the recorded collection did not
include its section. “Disabled in Change Log” is a display-policy choice: enable that field in
Settings → Change Log or replace the slot. Layouts are personal to the active tenant.

For a saved group field, **Not present** means a complete membership list omitted that group.
**Not observed** can mean Jamf returned only part of the list or supplied conflicting Smart flags
for the same group ID. Check the group on that Mac in Jamf and compare a later complete inventory.
To find Macs whose membership itself is unverified, select **Unknown** for the group and export
the filtered device list if needed. A listed group ID still establishes membership when its Smart flags disagree.

**The newest state is dated today, but its Observed clock is days old.** Not a fault. A dot, the
*Last recorded change* line and the Recent changes table carry the collection clock, when
LoonInspect recorded the state; *Observed* is the Mac's own report time in Jamf. The two part when
Jamf's record changes without the Mac submitting inventory: an extension attribute edited in Jamf,
a field Jamf fills on the server, or an intelligence reassessment (*Assessed*). Read the top band:
if *Inventory reported by Jamf* has not moved for days while *Jamf last heard from the Mac* has,
the Mac checks in but does not submit inventory, which is its Jamf inventory-update policy and
not this pod. The Changes page dates rows by the report time (its *Observed* column); this page
dates them by collection. The same change carries both, and its row's tooltip names the other.

**A value's detail says “The previous value could not be read.”** Its read of earlier states failed:
the sign-in expired, the pod did not answer, or that state left this device's history. Use its Retry,
then reload the page; a card that then says “Device history could not be loaded” is the Retry step below.
“No different value in the 200 recorded states before this one” is that read's bound, not the start of
history: page back with *← Older* and open the detail on an older state to read further back.

**The card says an observation or a page is no longer in this Mac's history.** The address held a
place in Device history (`historyPage`, `historyPoint`) that this Mac's history does not have now.
That happens with a link from an earlier visit, a bookmark, or an address copied from another
Mac's page. It also happens to a state that had no recorded point when the link was made: once a
point is recorded on it, it is listed under that point, and the old place answers *Recorded
observation not found for this device*. Nothing is lost. The card has opened on the newest state.
Use *← Older* and pick the state again by its observed time.

“Not recorded” for historical findings means no assessment evidence was retained at that point.
It does not mean zero findings. New ingestion records it automatically; the optional retained-event
import in [Device history](device-history.md) can recover receipts still held by the pod.

An unavailable AI summary may predate source-correlated history or have lost its source before
upgrade. The card never generates a replacement on read. For pending, dropped or failed summaries,
check Overview → Inventory AI diagnostics, then Settings → AI provider test, master flag, and
inference consent. The deterministic values and recorded-change link remain usable if AI fails.

If loading fails, use Retry; if saving fails, recheck the Change Log policy and sign-in membership,
then reopen Customize. Inspect the API response status and application logs if it persists. Do not
paste inventory bodies, credentials, or generated summaries into a public support issue.

## 19. Device-page update from Jamf

“Update this device” reads the computer already stored in Jamf; it does not ask the Mac
to collect inventory. If the inventory date stays unchanged after success, check that
computer's record through the adjacent Jamf link. A missing button means the account
lacks `device:sync` or the device has no supported Jamf connection.

An update that fails keeps the saved inventory and says why on the page. Once it has
started, the same sentence is the error of its run (`lockClass: device_refresh` in
`GET /api/runs?connectionId=<id>&pageSize=5`), and the container log has it after *Update
this device failed:*, with that run's ID. Where the sentence cannot hold the whole cause, that
line's `cause` names it. Find the sentence:

1. **“Jamf Pro refused to read this computer (403): the connection's API Role needs Read
   Computers.”** Test connection still says Connected, because it only signs in. In Jamf Pro:
   Settings → System → API roles and clients → the role your client is assigned to, add
   `Read Computers`, save, then update again. The rest of what the role needs is §1 step 3.
2. **“Signing in to Jamf Pro failed. Jamf Pro answered 401…”**, or **“Jamf Pro returned an invalid
   token response”.** Nothing was read. Settings › Connections › Edit → **Test connection**. A
   `401` is a wrong or rotated Client ID or Client Secret: re-enter it. A `429` or a 5xx is Jamf Pro
   busy or down: step 5. An invalid response is a base URL that is not a Jamf Pro server.
3. **“Jamf Pro refused to read this computer (401), although it accepted the sign-in.”** Something
   in front of Jamf Pro, such as a proxy, is most likely dropping the Authorization header.
   Otherwise the API client was disabled or changed while the read ran: check it in Jamf Pro.
4. **“LoonInspect could not reach Jamf Pro.”** The name did not resolve, or the connection was
   refused, dropped or failed its TLS check. **Test connection** shows which if it still fails; the
   log line's `cause` names the kind of failure, with the network's own words when it gave any.
   **“LoonInspect could not use the address it was given”** is a base URL or an `HTTPS_PROXY` that
   does not parse.
5. **“Jamf Pro took too long to answer”, “Jamf did not finish the device update within 60
   seconds”, “Jamf Pro could not answer the read of this computer (500)”** (or another 5xx), or
   **“Jamf Pro is limiting this connection's requests (429)”.** Jamf Pro is down, slow or busy. Open
   it in a browser, wait a few minutes, then update again. If a device sweep of this connection is
   running, let it finish first.
6. **“This computer was not found in Jamf.”** Jamf has no computer with that ID. Open the adjacent
   Jamf link: if the computer was deleted there, §16 says when it leaves LoonInspect.
7. **“Jamf returned a different computer”, “Jamf Pro returned invalid inventory for the requested
   computer”, “Jamf Pro returned an invalid computer inventory response”, “… has an unexpected
   shape”**, or **“an unexpected status”.** What answered is not Jamf Pro's own reply for this
   computer, most often a proxy or a sign-in page in front of it. Check the connection's base URL
   and run **Test connection**.
8. **“Another device update is running on this connection”, “Another inventory read is still being
   saved for this Mac”**, or **“A run could not be started for connection N”.** Nothing is wrong.
   Retry when that one finishes.
9. **“Re-enter the Jamf API client for … on Settings › Connections”.** What is stored
   is not a usable credential, so nothing was sent to Jamf → §12. **“The Base URL saved for … cannot
   be used, so nothing is sent to Jamf Pro.”** → §12 step 6. **“Stored credentials cannot be
   read”** is not the connection: this server has the wrong encryption key, or runs an image older
   than its database → §4 steps 3 and 4.
10. **“The Jamf connection is unavailable or inactive”** or **“This device has no supported Jamf
    connection”.** Settings › Connections: turn the connection back on. A device whose connection
    was deleted cannot be updated.
11. **“Jamf computer ID N was not recorded: …”** One value on that computer's record cannot be
    stored → §49 step 3.
12. **“The selected intelligence is missing.”** → §5, *Development preview: tenant-selected
    intelligence*.
13. **The run says “The device update was interrupted. Retry the read.”** The request ended before the
    read did. Update again. A run that says **interrupted:** and names LoonInspect stopping or
    quitting → §1 step 8. On the page, either reads **“Could not confirm the device update.”**, as
    does a lost connection between the browser and LoonInspect: reload the page to see which
    inventory it holds.
14. **“The database operation failed (…)”** or **“LoonInspect could not update this device (…)”.**
    Not Jamf's answer. Check that `GET /api/health` answers, then try once more. If it repeats,
    report it (§8) with the run's ID and the container log's lines that name it.

## Paid intelligence preview (#622)

Settings > Intelligence Access separates paid update access from upload consent. The
sidebar lists it, for accounts that can read system settings, where the instance offers
this preview or [contribution receipts](#contribution-receipts-622), and, for
administrators, while this organization holds a case (a coverage request or match
report) neither withdrawn nor expired, nor closed over 90 days ago
([§21](#21-request-coverage-or-report-an-incorrect-match-is-refused-or-a-case-never-shows-a-status)
step 9); Data sharing links to it where the preview or receipts are on. Otherwise, or
after a failed read (below), the entry hides and the page still opens at
`/settings/intelligence-access`. Activation and rotation are explicit administrator
actions; no MDM connection license is transmitted, and activation never enables
inventory sharing.

- The panel appears only with `INTELLIGENCE_ACCESS=true`,
  `VULN_RELEASE_RETENTION=true` and `VULN_TENANT_SELECTION=true`. All remain off by
  default. *Request coverage* and *Report an incorrect match* need a fourth,
  `INTELLIGENCE_SUBMISSIONS=true`, off by default even where those three are on
  ([§21](#21-request-coverage-or-report-an-incorrect-match-is-refused-or-a-case-never-shows-a-status)
  steps 1 and 9). Enable only for a reviewed pilot after Support's deployed IAM/privacy
  checks; this is not a v1.x rollout instruction. Configure `INTELLIGENCE_ENDPOINT`
  as the trusted HTTPS service origin, without a path, credentials or query. The
  default is `https://api.next.loonsec.io`, the production service on its interim
  name; set the operator-confirmed staging origin for a pilot against staging.
  `https://api.loonsec.io` is not yet that service and answers `403` until the name is
  reclaimed. Endpoint redirects are refused.
- **Activation:** enter the one-time `loon_act_` secret from support. It is sent
  only with protocol/client version, not inventory or submission identity. The
  returned paid credential is encrypted using this instance's `ENCRYPTION_KEY` and
  never returned to the browser. A successful activation immediately attempts a
  refresh. A lost response can consume the activation without saving its result;
  obtain a new activation from support rather than repeatedly reusing it.
- **Rotate credential:** explicitly replaces the saved bearer. A failed replacement
  preserves the prior local credential, but a lost service response may mean it was
  retired remotely; ask support for recovery. No automatic rotation is scheduled.
- **Refresh:** requests only a paid bearer, protocol/client version and stable
  channel, then downloads/verifies the signed corpus. No contribution UUID, fleet
  count or MDM field is sent. Scheduled attempts occur at most once per day per
  tenant while configured; Refresh now retries explicitly. `COMMUNITY_SHARING=false`
  does not disable paid refresh. `INTELLIGENCE_ACCESS=false` stops paid requests.
  Keep tenant selection enabled to continue serving acquired paid intelligence;
  disabling `VULN_TENANT_SELECTION` restores the legacy consent gate and is not
  the paid-pilot network stop switch.
- **Expired/revoked/invalid credential:** new updates stop. A revoke clears the
  "updates authorized until" date, because the service revokes without one. Contact support about
  renewal, extension or replacement; local selection, assessments and historical
  evidence are not deleted. The next refresh observes renewal; do not toggle consent
  to recover paid access. Last reported access is cached service state, not a
  continuously verified entitlement.
- **"No paid-access service answers at … (HTTP 404)" or "… refused the request
  without an intelligence-service answer (HTTP 403)":** `INTELLIGENCE_ENDPOINT`
  names an address that does not serve the paid routes. A path may be included, the
  origin mistyped, or the service there not yet deployed with them. An image from before
  2026-09-25 defaulted to `https://api.loonsec.io`, which answers every path with 403
  until that name is reclaimed. Set the origin support confirmed (origin only, no path),
  recreate the container, then activate or Refresh now. An activation secret refused
  this way was not used.
- **"The intelligence service did not accept this activation secret (HTTP 401)":**
  the secret was mistyped (copy the whole `loon_act_` value), already activated once,
  expired unused, or revoked. Ask support for a new one; nothing was saved locally.
  When the sentence ends "Current paid access is unchanged", this instance was already
  activated: usually a second Activate with a secret the first one spent. The panel's
  state still says what access is in force; Refresh now clears the message.
- **"Paste only the one-time activation secret from support…":** what was entered is
  not the 52-character value that begins `loon_act_`, so nothing was sent and nothing
  was spent. Paste only that value from support's file. Surrounding quotes and spaces
  are removed automatically.
- **"… not serving paid access right now (HTTP 503)":** the service cannot answer
  for paid access. Its preview may be switched off, or its entitlement store or corpus
  may be unavailable. This is not an expiry or revocation. Retry later; contact
  support if it persists. An activation secret refused this way was not used.
- **"… rejected the request as outside its contract (HTTP 400)":** this build and the
  service disagree about the v2 request. Update LoonInspect, then contact support if
  it repeats.
- **"The entitlement changed while the service answered (HTTP 409)":** a staff change
  or a concurrent rotation raced the request. Retry.
- **"The intelligence service answered HTTP 5xx" (any other code) or "Could not reach
  the intelligence service at …":** a gateway failure, timeout, DNS or network
  problem. Check DNS and outbound HTTPS to the named origin, then retry. If the failed
  request was an activation or rotation, the service may have finished it before the
  reply was lost: when a retried activation is then refused with HTTP 401, ask support
  for recovery instead of trying again.
- **"Intelligence service returned an invalid reply":** the answer did not match the
  v2 contract. Retry, and report it to support if it repeats. None of these failures
  means expiry, revocation or zero vulnerabilities.
- Each failure above also writes `paid intelligence request failed` to the container
  log (`docker compose logs app`), with `operation` (`activate`, `rotate` or
  `refresh`), `reason` and the same sentence. Error text never quotes upstream bodies
  or bearer/capability values.
- **"Intelligence access could not be loaded. Reload or contact support.":** the paid
  panel's read of `GET /api/system/intelligence` failed, and this sentence stands in its
  place. The sidebar entry needs the same read, so it hides too once a reload fails, and
  the page stays at `/settings/intelligence-access`. Still there after a reload:
  `docker compose logs app --since 30m | grep '"/api/system/intelligence"'`. No line
  from the reload means the read never reached the app: it was restarting or
  unreachable, or [a proxy in front](#a-proxy-in-front-answers-for-itself) answered for
  it. A `"status_code": 200` means its answer never reached the page, so look at what
  sits between. A `"status_code"` of 500 or more is the app failing the read: report
  those lines (§8).
- **"The paid corpus could not be downloaded, verified or stored":** the container
  log's `vulnerability library` warning just before it names why (§5). Fix that, then
  Refresh now. **"The intelligence update could not be assessed":** check database
  availability and free storage, then Refresh now; the log line `paid intelligence
  update not applied` names the error type. Last completed paid refresh advances only
  after acquisition and assessment/selection succeed. Previous selections survive
  failed imports.
- **Stop paid updates locally:** removes the saved credential and prevents new paid
  requests. It does not cancel the purchase or erase held intelligence. A request
  already in flight can finish. Reactivation requires support's activation secret.

The panel distinguishes last attempt, completed paid refresh, selected corpus and
publisher source timestamp. A recent download is not proof of fresh upstream data;
unknown applications are not clean and stale findings do not become resolved. The
existing vulnerability/coverage views retain their assessed-build denominator.
Never include activation inputs, request headers or signed download URLs in support
bundles. Losing `ENCRYPTION_KEY` also loses access to saved paid credentials; preserve
it with the backup as described in operations.md.

The contribution receipt preview is separate (next section). The paid preview never opts an
exchange into receipts, and contributor migration and deployed privacy verification remain
#622/#10 release gates. Both routes may deliver the same corpus without sharing their
request identities.

## Contribution receipts (#622)

A consenting exchange can earn a **contribution receipt**. For 30 days after the
contribution the service accepted, the receipt lets the service deliver the corpus
without another upload (Support's participation contract). This is a default-off
preview. It needs all of:

- `CONTRIBUTION_RECEIPTS=true`, together with `VULN_TENANT_SELECTION=true` and
  `VULN_RELEASE_RETENTION=true`;
- a `SHARING_ENDPOINT` over HTTPS;
- receipts enabled on the service.

This build earns, stores, redeems and withdraws receipts.

- **What leaves.** The exchange body gains `"participation_receipt": true`, which the
  share log shows. The receipt the service returns is stored encrypted under
  `ENCRYPTION_KEY` on the consent row. It never appears in the share log, a log line, a
  support bundle or the browser. `GET /api/system/data-sharing` reports its presence,
  dates and withdrawal progress under `participation`.
- **Where to read it.** Settings › Intelligence Access shows the receipt in its
  *Community contribution* panel, beside *Paid access*: whether one is held (never the
  receipt), its state in words, when the contribution was accepted, *Updates authorized
  until*, the last and next fetch with the receipt, the withdrawal's progress while it
  waits, and the last error sentence (`participation.error`). The panel needs receipts,
  not the paid preview, and the sidebar lists the page wherever receipts are on
  ([the whole rule](#paid-intelligence-preview-622)). The panel is absent where receipts
  are off, unless a receipt is still held or a withdrawal still waits. Those two do not
  list the page, so where nothing else does, open `/settings/intelligence-access`.
  - ***No receipt yet* after an exchange:** press Send now on Data sharing and read the
    payload of the row it shows (a `sent` row in the share log from after receipts were
    turned on serves too). Without `"participation_receipt": true` this instance did not
    ask: receipts are off here (the panel then says so), or `SHARING_ENDPOINT` is not an
    `https://` address free of a user name and password. With it, the service accepted
    the upload without issuing a receipt; its receipts may be off, so contact support. A
    `contribution receipt ignored` line in the container log means it sent one this build
    could not read (below).
  - ***Held, not in use*:** the receipt is inside its 30 days, and the line above the
    panel's list names what stops it: receipts off in this instance's configuration, or
    `COMMUNITY_SHARING=false`. It fetches nothing until that changes; a withdrawal still
    completes.
  - ***Past its deadline*:** the held receipt's 30 days are over, so it fetches nothing,
    and no accepted exchange has earned a newer one since. Data sharing's *Last exchange*
    says whether uploads are failing; when they are sent, the *No receipt yet* step
    applies.
  - ***Next fetch with the receipt* reads *None scheduled*** after an exchange that
    brought the corpus, and whenever the receipt cannot be used: a withdrawal waiting, its
    deadline passed, receipts or sharing off, or `COMMUNITY_SHARING=false`.
  - ***The contribution receipt's state could not be read. Reload the page; if it keeps
    failing, read docker compose logs app.*** in place of the panel: it reads the same
    status as Settings › Data Sharing, and that read failed without a reason. A refusal
    that gives one, such as *Insufficient permissions*, shows that sentence instead.
    Still there after a reload:
    `docker compose logs app --since 30m | grep '"/api/system/data-sharing"'`. No line
    from the reload means the read never reached the app: it was restarting or
    unreachable, or [a proxy in front](#a-proxy-in-front-answers-for-itself) answered for
    it. A `"status_code": 200` means its answer never reached the page, so look at what
    sits between. A `"status_code"` of 500 or more is the app failing the read: report
    those lines (§8).
- **Turning sharing off, or resetting the submission UUID,** stops uploads at once and
  marks the receipt `withdrawal_pending`. The scheduler sends the withdrawal within one
  tick, then retries every ten minutes until the service acknowledges it. `withdrawn`
  means the service invalidated every receipt this identity earned. `ended` means the
  receipt had already expired or was unknown to the service, so nothing was left to
  withdraw.
- **"Upload held: sharing was switched off earlier…"** appears as a failed share-log row
  with no payload; nothing left the box. Sharing was turned back on before the service
  acknowledged the earlier withdrawal. The withdrawal must land first, or it could cancel
  the receipt the new upload earns. The *Community contribution* panel it names shows the
  reason as its last error sentence (`participation.error`), and so does the container
  log's `contribution withdrawal not acknowledged` line:
  - **HTTP 503:** the service's receipt preview is off or its store is unavailable. Retry
    later.
  - **HTTP 404 or a bare 403:** no receipt service answers at the address that issued
    the receipt. Contact support if that service moved.
  - **"Could not reach":** a DNS or network problem.
  - **HTTP 400:** this build is out of date.

  Send now retries the withdrawal immediately and uploads once it is acknowledged.
- **Fetching without an upload.** A day's upload can fail, its answer can name no corpus,
  or the corpus it named can go unacquired. When that happens, the scheduler redeems the
  receipt within a tick. It sends only the receipt and the contract version: no
  inventory, no submission UUID, no paid credential. The corpus then arrives through the
  exchange's own import and selection path.
  - A failed redemption is retried hourly, and never after the receipt's fixed 30-day
    deadline.
  - It never runs while sharing is off, `COMMUNITY_SHARING=false`, or a withdrawal is
    waiting.
  - The panel shows the last and the next redemption as *Last fetched with the receipt*
    and *Next fetch with the receipt* (`lastRedeemedAt` and `retryAfter` on the status).
  - `contribution receipt could not fetch the corpus` in the container log carries the
    same reasons as the withdrawal (HTTP 503, 404 or a bare 403, "Could not reach", 400)
    and changes nothing held.
- **Paid access beside a receipt.** Both can be present, and neither turns the other on
  or off: activating paid access never changes sharing, switching sharing off withdraws
  the receipt and leaves paid access in place, and *Stop paid updates locally* leaves the
  receipt. Each keeps refreshing on its own schedule: paid access once a day, the receipt
  only after an exchange that did not bring the corpus. Each selects the release it
  brings, so *Selected corpus* under *Paid access* is whichever arrived last. No request
  carries both the paid credential and the receipt.
- **`contribution receipt dropped`:** the service no longer honours the receipt. The
  reason is one of:
  - `unknown` (HTTP 401);
  - `expired`: the 30-day deadline passed;
  - `withdrawn`: another copy of this instance withdrew, for example a restored backup.

  Local consent is unchanged, and the next accepted exchange earns a new receipt. Held
  intelligence stays usable.
- **`contribution receipt ignored` in the container log:** an accepted exchange carried a
  receipt block that does not match the contract. The exchange still counted, and any
  receipt already held stays in use. Report it to support if it repeats.
- The receipt is linkable to this instance's submission UUID, never to a paid account,
  and it is not anonymity. Withdrawal ends receipt eligibility; it does not erase
  snapshots the service already holds. A download link issued before the withdrawal stays
  usable for up to 15 minutes.

## 20. "Sign-in asks for a six-digit code, or refuses the one I typed"

An account that enrolled a second factor (My Account, #653) signs in in two steps: the
password, then a six-digit code from the authenticator app, or one recovery code.
Setting one up and replacing its recovery codes, under *Two-step sign-in* on My Account, are
steps 8–14. Each refusal is quoted as it reads: the server's own sentence, or the page's where
the step says so.

1. **The code.** Six digits from the authenticator entry named *LoonInspect*, changing
   every 30 seconds; one code either side is accepted for a drifting clock, and a code
   that already signed you in is refused, because a code works once. Wait for the next.
2. ***The sign-in challenge has expired or is not valid.*** The second step has five
   minutes from the password step. Start again from the password. Inside the five minutes it
   also means that, after the password step, the account's password was changed or reset, the
   account was disabled, or another administrator removed its second factor (step 7): that ends
   what the old sign-in started. Start again with the current password. The audit log says which,
   and by whom: `account.password.changed`, `account.password.reset`, `account.disabled` or
   `auth.mfa.removed`. The container log has a `sign-in challenge refused` line for a password
   changed or reset, and for any of them that came while the code was being answered.
   ***This sign-in has had 5 wrong codes, the most one challenge takes. Start again from the
   password step.*** is the same answer for a challenge that took five wrong codes, from any mix
   of addresses.
3. **No phone.** A recovery code, shown once when the factor was confirmed, signs you in
   in place of the code; each works once, hyphens and case do not matter, and
   My Account says how many remain; its *New recovery codes*, for a fresh code from the phone,
   replaces all ten. With neither phone nor codes, another
   administrator removes the factor (step 7; a password reset does not), or reportable **X**.
4. ***Too many failed attempts.*** Wrong codes count against the same lockout as wrong
   passwords, for the same address and client. Incorrect current passwords on **Change password**
   and **Add a passkey** count toward the same wait. Wait for it to end and try again. Wrong codes also count
   against the account from every address together: refused from another network too, or a
   `second step locked for an hour` line in the container log, is that lock, and §44 is its path.
5. ***Your administrator requires two-step sign-in for this account.*** Every page opens My
   Account and says so there: the policy (Settings › Accounts) asks this account for a
   factor, and until a code confirms one only My Account's set-up, `/api/auth/me` and
   signing out answer. Set it up; that includes the administrator who turned it on.
   Save the recovery codes and reload the page. In any other password session, sign out and sign in
   again with the confirmed code, a recovery code or a passkey.
6. **The break-glass account is not asked**, by design and under every policy: it is the way
   in when phones are lost. Its sign-in says `the policy exempts it` in the container log.
7. **An administrator removed my second factor** (Accounts › *Remove second factor*, never
   one's own; `auth.mfa.removed` in the audit log names who). Every session ended, and the
   old *LoonInspect* entry and recovery codes are dead: sign in with the password (step 5 if the policy asks).
   A second step that was locked (§44) is not locked for the factor set up next.
8. ***Whether two-step sign-in is on for this account could not be read, which is not the same
   as off. Reload the page; if it keeps happening, LoonInspect is not answering, and
   Settings › Support says where to report that.*** The page's own sentence: the status read had
   no answer it could use, so the section offers neither *Set up* nor *New recovery codes*. Save
   any recovery codes still showing below it (step 12), then reload; the sign-in page instead
   means the session had ended, so sign in and come back. Still there while other pages answer:
   `docker compose logs app --since 30m | grep /api/auth/mfa`. No line from the reload means the
   read never reached the app, and a `"status_code": 200` means its answer never reached the
   page: either way, look at what sits between ([a proxy in front](#a-proxy-in-front-answers-for-itself)).
   A `"status_code"` of 500 or more: report those lines (§8).
9. ***That code was not accepted. Scan the QR code again, check the phone's clock, and type the
   current code.*** *Turn on* refused the code and keeps the QR code up; wrong codes here do not
   count toward step 4's lockout. Check, in order:
   - the code showing now, not one about to change;
   - the clocks: the phone's set to automatic time, and the server's, which
     `docker compose exec -T app date -u` prints in UTC, within half a minute of it. Further
     apart refuses some codes and a minute apart refuses every one, at sign-in too (step 1):
     set the clock of the machine the container runs on;
   - the entry: only the one this QR code made works, and an earlier set-up here left one that
     looks the same. Scan again, use the newest entry, and delete the stale ones. A key typed in
     by hand goes in as time-based, six digits, every 30 seconds;
   - still refused: *Set up* was pressed again in another tab or window, which replaced this QR
     code. *Cancel*, *Set up*, delete the old entry and scan the new QR code.
10. ***A second factor is already enrolled on this account. Remove it before enrolling
    another.*** (*Set up*) or ***There is no enrolment waiting for a code. Start one first.***
    (*Turn on*). The panel closes and the status is read again: set-up was finished after this
    page read it, in another tab or window, or by a *Turn on* whose answer was lost (step 11).
    The section reads *On since …*, and sign-in now asks for the code. Its recovery codes were
    shown once where it finished, or never: without them, *New recovery codes* now (step 3).
    You cannot remove your own factor (Accounts answers *You cannot remove your own second
    factor here. Ask another administrator to remove it.*): for a new phone, another
    administrator removes it (step 7), then *Set up*. If nobody you know set it up,
    `auth.mfa.enrolled` in the audit log has when and from which address: change your password,
    which signs out every other session, then have the factor removed. If the section reads
    *Off* instead, *Set up* again.
11. ***Not authenticated*** or ***LoonInspect's answer did not arrive or could not be read.
    Reload the page to see whether two-step sign-in is on, then try again.***, under any form.
    The first is the server's: this browser's session ended (signed out in another tab, idle
    past the session lifetime, an hour unless changed, or ended by a password change in another
    session or by an administrator). A reload shows the sign-in page; a set-up it cut short
    starts again with a new QR code, so delete the old entry. The second is the page's own: no
    answer came, or one without a sentence. The app was restarting,
    [a proxy in front](#a-proxy-in-front-answers-for-itself) answered for it, or the app failed:
    a `"status_code"` of 500 or more on its `/api/auth/mfa/…` line in
    `docker compose logs app --since 30m`, to report (§8). The request may have landed anyway:
    *On since …* after the reload means a *Turn on* went through unseen, and a
    *Replace my codes* whose answer was lost may have ended the old codes. Either way,
    *New recovery codes* now, with the next code.
12. **The recovery codes** show once, under *Two-step sign-in is on. Save your recovery codes
    now.* *I have saved these*, leaving the page or a reload drops them for good: save them
    before any reload a step here asks for. ***This browser refused to copy. Select the codes
    above and copy them yourself.*** is the page's own: the usual cause is a page served over
    plain HTTP at an address other than `localhost`, where browsers do not let a page copy.
    Select them by hand. Never saved: *New recovery codes* (step 3).
13. ***That code was not accepted: the current six digits from the authenticator app, each good
    once.*** *Replace my codes* refused the code. A recovery code does not work here, and a code
    already used, the one that just signed you in included, is spent: wait for the next. Step
    9's clocks apply. Each wrong code counts toward step 4's lockout, and this form shows its
    ***Too many failed attempts. Try again later.*** as well. ***This account has no second
    factor. Set one up first.***: no factor is on, so there are no codes to replace; reload, and
    the section offers *Set up*.
14. ***Two-factor enrolment requires a signed-in browser session***: an API token asked.
    `POST /api/auth/mfa/enrol`, `/confirm` and `/recovery-codes` (setting up, turning on and
    replacing recovery codes) answer only a signed-in browser, by design: a leaked token must not
    add a factor its owner does not hold. Sign in in a browser and use My Account.

**X.** Phone and recovery codes are gone, and no other administrator, break-glass included, can
remove the factor. Report the account's email (§8); the account keeps its data meanwhile.


## 21. "Request coverage or Report an incorrect match is refused, or a case never shows a status"

A case (#623) leaves under a key this instance keeps encrypted and never shows. The dialog behind *Request
coverage* and *Report an incorrect match*, on Posture › Vulnerabilities, shows each refusal as the server's
sentence. The case list on Settings › Intelligence Access, for administrators, shows each case's state, the
reviewer's note and its last failure as one sentence: `state`, `note` and `lastError` on `GET /api/submissions`,
and `submission case not settled` in `docker compose logs app`. A case reads `pending` (*Not yet received*)
until the service acknowledges it. The audit log has `submission.*` for each act.
The sentence is the last act's: a withdrawal's once `withdrawnAt` is set (step 8), else a send's while
`pending`, else a status read's. Where a step says to repeat the act, repeat that one: Send in the row's dialog,
*Refresh status* or *Withdraw* on the case list. A repeated Send reaches the same `pending` case only when every
field is the same, the optional URL, text and contact included. The dialog opens with those three empty, so a
Send with a different URL, text or contact makes a second case; on the case list, withdraw the one you do not
want. A line that ends *read docker compose logs app* means no sentence came back from this instance
(restarting, unreachable, or [a proxy in front](#a-proxy-in-front-answers-for-itself) answered for it): read
that log, then repeat the act.

1. **Refused before anything was stored.** *"…INTELLIGENCE_ACCESS is off here"*: submissions belong to
   the v2 preview, off by default ([Paid intelligence preview](#paid-intelligence-preview-622)).
   *"…INTELLIGENCE_SUBMISSIONS is off here"*: sending cases has its own switch, off by default even where
   the preview is on. Where this instance should send them, set `INTELLIGENCE_SUBMISSIONS=true` in the
   `.env` beside `docker-compose.yml`, recreate the container (`docker compose up -d`) and reload the page,
   then repeat the act.
   *"…give permission…"*: confirm the preview. *"…data-sharing exclusion list…"*: the one-time override
   sends this case only; the list stays. A 403: only an administrator sends, reads or withdraws a case.
   *"String should have at most 64 characters"* (or 256): the row's version, or its name or its bundle
   identifier, is longer than a case takes.
2. ***"…(HTTP 400). It said: …"***: the quoted sentence names the rule a field broke (a URL naming an IP
   address or a `.local` host; a hidden character is caught here first, step 10). The quote never repeats a
   case key or what was written in the URL, text or contact fields: those read *[case key withheld]* and
   *[withheld]*. Nothing was stored there:
   send a corrected case (the dialog's fields stay locked, so close it and press the row's action again), and
   withdraw this one on the case list. The dialog's own *Use an address that starts with https://…* is
   checked before any request: Preview stays off until the URL reads so.
3. ***"…HTTP 503. It said: "Submissions are not enabled…"***: the service has not opened submissions;
   repeat the act once support says it has. ***"…HTTP 503… Try again after … UTC"***: the day's 100
   new cases, shared by every instance, are spent; repeat the act after that time, under the case's key.
4. ***"…a fresh one (HTTP 409)"***: the key collided, and so did the fresh one minted in its place: **Y**.
5. ***"…HTTP 429"*** or ***"Asked too soon…"***: a case's status is read once a minute at most, and not
   before a time the service gave. Wait the seconds named; *Refresh status* counts its wait down.
6. ***"No submissions service answers at…"*** or ***"No answer came from…"***: check `INTELLIGENCE_ENDPOINT`
   (the HTTPS origin support confirmed), DNS, TLS (no proxy is taken from the environment, so an
   intercepting one fails) and egress to that host. Then repeat the act; a send goes again as the
   identical request.
7. **`received`, then nothing**: review is manual (`reviewing`, `needs_information` with the reviewer's
   `note`, `accepted` but not yet covered, then `declined`, or `published` with `release` and
   `coverage`). **`expired`**: the service deleted the case 90 days after it closed; ask again in a new one.
8. **`withdrawnAt` set while `state` is neither `withdrawn` nor `expired`** (the list's *Withdrawn here on …*):
   no answer has confirmed the withdrawal. The text, URL and contact are gone here and the case is never sent
   again, but the service may still hold them. Withdraw again (the service answers a repeat with 200), or, once
   past `pending`, ask for status: one that reads `withdrawn` or `expired` settles it too. Send is not the fix:
   it makes a new case, and what it carries leaves again.
9. **The *Request coverage* or *Report an incorrect match* action is not on the row.** Both are on
   Posture › Vulnerabilities only: the Catalog tab, a device's page, an application's record and the Lookup
   page show the same words without either. Both are for administrators (`SYSTEM_WRITE`), only while the v2
   preview is on (`INTELLIGENCE_ACCESS`, `VULN_RELEASE_RETENTION` and `VULN_TENANT_SELECTION`:
   [Paid intelligence preview](#paid-intelligence-preview-622))
   together with a fourth switch, `INTELLIGENCE_SUBMISSIONS`, off by default (step 1),
   and only for a build with a version on a platform the service takes: macOS, iOS, iPadOS, tvOS or visionOS.
   *Request coverage* is on a row that page's *Outside the corpus* chip lists (`unknown_app`). *Report an
   incorrect match* is on a row with findings while the heading reads *Vulnerability corpus as of …*: the page's
   answer then names the release behind them (`corpusRelease`), which the report sends. While the preview is
   off the case list stays on Settings › Intelligence Access, to refresh and withdraw, and the sidebar keeps the
   entry for administrators while a case is neither withdrawn nor expired, nor closed (`closedAt`) over 90 days
   ago (`casesToWithdraw` on `GET /api/system/intelligence`), or where contribution receipts are on; with
   neither, the entry hides and the list stays at `/settings/intelligence-access`. The service deletes a case 90
   days after it closes (step 7), so once a case expired or closed that long ago a withdrawal has nothing left to
   delete there, and the nightly cleanup clears what was written on it here (step 11).
   With the preview on and `INTELLIGENCE_SUBMISSIONS` off, the entry and the case list stay, and the list says
   *New cases cannot be sent…*.
10. ***"…has U+200B at character 12, which a case cannot carry…"*** (any code point, any place), under a
    field of the dialog while *Preview* stays off, or as Preview's or Send's refusal: that field holds a
    hidden character, and nothing has left this instance. A case carries no format character but the joiners
    U+200C (inside Persian and other words) and U+200D (inside emoji sequences), no unpaired surrogate, no
    line or paragraph separator, and no control character, though `text` may carry newline and tab; the
    service refuses the same. Such a character usually comes with pasted words: a zero-width space (U+200B),
    a direction mark or override (U+200E, U+202E) or a soft hyphen (U+00AD). In `text` or `contact`, delete
    it: the place counts code points from 1 (a plain emoji is one), and retyping the words around it works too.
    *Preview* comes back once no field names one. In `app_name` or `bundle_id` (*"…It comes from the
    inventory…"*), the character is in the build's name or bundle identifier as the inventory reports it,
    which the dialog cannot change, so no case can name that build. *"…is blank…"*: a request made outside
    the dialog sent a field of only spaces, tabs or line breaks; the dialog leaves such a field out.
11. **A case's URL, text and contact are gone (`null` on `GET /api/submissions`), and the case is still
    listed.** This instance keeps what was written on a case no longer than the service does: 90 days after
    the case closed (`closedAt`, once it reads *Declined* or *Published*), or once it reads *Expired, deleted
    by the service*, the nightly cleanup clears those three here. The app, versions, state, dates, `release`,
    `coverage` and the reviewer's note stay, so the case list, which never shows the three, looks the same.
    `docker compose logs app` has one line a night for each organization, *cleared the URL, text and contact
    of submission cases closed over 90 days ago or expired*, with its `count`. *submission cleanup failed for
    this tenant…* means that night cleared nothing: check `docker compose ps db`; the next night tries again.
    The clock runs from a closing this instance has read, and nothing asks the service on its own, so a case
    that closed while nobody pressed *Refresh status* keeps its words here until someone does: press it on a
    case whose answer is long overdue. One the service has already deleted then reads *Expired…*, and its
    words go the next night.

**Y.** Random keys do not collide twice. Report the case's `id` and its sentence (§8); nothing was stored there.

## 22. "Patch policy is not in my sidebar, an app cannot be picked, or its file was refused"

Open **Posture › Vulnerabilities › Patch policy** at `/posture/vulnerabilities/patch-policy`
with `app:read`. Existing `/posture/patch-policy` bookmarks preserve their release source,
including the former Public default, and a `/posture/vulnerabilities` bookmark that carries
patch-policy parameters opens this tab with them. Each simulation follows one hypothetical Mac.
The slider offers 0, 1, 3, 7, 14, 30 and 60 days, and Never. Day 0 is the release date
on the selected timeline. Day 1 is the following day.
Choose **Reference** on a day-by-day simulation to load a built-in policy definition
such as *Patch on a KEV* (§33 step 13).

The day-by-day comparison uses LoonSec's patch-policy data (§32 and §33). When the data
is unavailable the page offers **reference replays** bundled with the build. Their bars
count CVEs encountered over the entire replay at each delay. These files provide no daily
severity breakdown, complete-data filter, inventory projection or link to plan a policy.

1. **The entry is not in the sidebar.** Look for **Vulnerabilities** under **Posture**,
   then select **Patch policy**. If the tab is missing, check `app:read` in the account's
   permissions. The tab can open even before a vulnerability corpus is available.
2. **The title is in Jamf’s catalog but has no analysis.** Search the app picker. *Available to
   analyze* lists titles with a bundled replay in example mode, or with a dated track in the
   installed LoonSec feed. Choose any bundled example to compare patch delays. Feed-backed titles
   use LoonSec’s product and version evidence with an available date source, which can be this
   instance’s Jamf catalog. Adding coverage that way does not require another bundled replay.
   *Catalog titles without coverage* means exposure is unknown. A search with no matching title
   has its own message. Follow the feed-status link to Settings › Support to check why examples
   are showing. A covered title awaiting dates can be opened to inspect its date sources.
   Firefox and Thunderbird are replayed on their release channel only: an
   ESR title shares its app's bundle ID, so the list shows it under that app's row, and the page
   says *… ESR is not replayed yet*. If no app can be picked and the page says *No reference
   replay ships with this build*, the build carries no replay file at all: that is reportable state
   **Z**, below.
3. **The list has only the apps with a replay, under a sentence about Jamf's patch catalog.** The
   other rows come from the Jamf Patch titles this instance has synced, and the sentence says which
   of two things happened. *…holds no titles on this instance yet…* → no catalog refresh has
   finished. The refresh runs at the top of every hour and needs no Jamf Pro connection: that is
   §6. *…could not be read… a failed read, not an empty catalog* → the list request failed;
   `GET /api/jamf-patch/titles?pageSize=1` says with what status. A `403` is an account without
   `app:read`; anything else is §4. The replay itself does not need the catalog and is drawn
   either way.
4. **Where the replay would be, the page says *The reference replay for … is not shown, because its
   file was refused*.** The page checks the file before drawing any of it and refuses it whole, and
   the next sentence is the reason:
   - *The file did not load, or what loaded is not a replay* → the browser could not fetch the
     file's chunk, usually a page left open across an update of the instance. Reload.
   - *Its kind is …* or *Its schema is …* → the file is another kind of document, or a version of
     the replay this build does not read. *Its schema is 1, the earlier replay format…* is a file
     with no `timeline` block, the part of the file this page reads to name and link where its
     release dates come from; this build reads only replays that have one.
   - *Its schema is 2, the replay that counts the old way…* → the file was written before the
     2026-11-27 ruling that a stop's label is the days it waits. Its N-day row is N − 1 days waited
     (its own `definitions.install` says the install date is the release date + (D − 1) days), so
     drawn under this page's stops every number would sit a day early. The page refuses it whole and
     relabels nothing, because the file is LoonSec's and the page computes nothing in it; this build
     reads schema 3, which counts the days waited. `replays/README.md` beside the files lists the
     replays a build ships and says which, if any, are still on the old count.
   - *Its 7d row does not state the days it waits…* or *Its 7d row states install_delay_days …, but
     its label means … days waited…* → a schema-3 file whose day row does not state, as
     `install_delay_days`, the days its stop's label names. The page reads each row's count from the
     row, never from its label, so a row that waits otherwise, or does not say, is not drawn under
     that label, and neither is the rest of the file.
   - *Its CVE clock is …* → the file places each CVE on a clock other than NVD's publication date
     (its `cve_clock` is not `published`). The page's words state that one clock, so the file is
     refused rather than drawn under words that would misstate it.
   - *It lacks …* → a value the page draws is absent from the file; the sentence names it. A file
     must name its release-date source (`timeline.name`), say what one of its dates means
     (`timeline.clock`) and when that source was fetched (`timeline.fetched_at`), state its CVE
     clock (`cve_clock`, defined in `clocks.published`), and say which release line the Mac is
     held to (`branch_choice.held_at_branch`).
   - *Its own totals disagree (…)* → the file's counts do not add up, in the file's own key names:
     for every policy, `never_seen` plus `exposed` is `counts.cves_replayed`; the excluded counts
     sum to `counts.cves_excluded`; and the per-CVE rows count to the same totals as the headline.

   Reload once. None but the first can be fixed on the instance, because the file is part of the
   build and no setting or data of yours is read: the same sentence after a reload is reportable
   state **Z**, below.
5. **The numbers differ from another copy of the same analysis.** Compare the **Run** line under
   *Evidence*: it is the replay's own identifier, and two pages showing the same run show the same
   numbers. A different run is a different release record, a different window, or a later read of
   NVD's records. *Evidence* prints the first two: the window, and the record's fetch time and
   SHA-256 under *Release dates*. It does not print when NVD's records were read, so two runs whose
   window and release record match differ by that read. Not a fault of the instance.
6. **A date looks a day or two off the vendor's own release notes.** Every release date on this page
   comes from the release record that *Evidence › Release dates* names and links, and the line
   under it says, in the file's words, what one of its dates means: for example the first day a
   build was served, or the date of a release tag. A record of that kind and a release note can
   differ by a day or two. *Definitions and clocks, in the file's own words* at the foot of the
   page states each clock and each counting rule.
7. **A CVE is counted from a day before NVD said which versions it affects.** The page's CVE clock
   is NVD's publication date, and it says so twice: in the box at the top of the replay, and under
   *Evidence › CVE clock*. Each CVE counts from the UTC day NVD published it, even when NVD named
   the affected versions days later, so a Mac can be counted exposed on a day NVD's record could
   not yet have matched the CVE to it. That is the clock the page states, not a fault.
8. **One replay ends earlier than the others** (*This replay ends on …, before the … it was asked
   to reach*). The file cut its own window short rather than count days it could not date, and
   *Evidence › Window* prints its reason in the file's words. Google Chrome's is the usual case:
   its Mac installs a new major version no earlier than the day Google promotes it to stable, so
   its window stops the day before a major whose promotion day had not been read when the file
   was made. A later build carries a later file. Not a fault of the instance.
9. **The newest weeks replay few CVEs, and many are excluded as *NVD has not yet listed which
   versions are affected*.** NVD often publishes a CVE before it lists the versions the CVE
   affects. A CVE in that state cannot be placed, so it is excluded and counted in the *Excluded*
   table, never guessed; excluded is not safe. A later file replays it only if NVD has listed its
   versions by then, and the list of excluded CVEs says what to expect in its *NVD status when the
   file was made* column. *Awaiting Analysis* and *Undergoing Analysis* are records NVD has received
   and not finished. *Deferred* is NVD's mark for a record it does not plan to prioritize for that
   work, so it may stay excluded; in the files this build ships, most of Firefox's and
   Thunderbird's exclusions of this kind are *Deferred*. *Analyzed* is a record NVD finished without
   listing a version of this app. Not a fault of the instance.
10. **A CVE's *Fix* cell lists several fixes, some dated long before the CVE.** NVD can state
    several affected ranges for one CVE, for example one for each Firefox ESR line beside the
    release channel's, and the replay gives each range its own fix: the first release on this
    replay's release timeline at or past the range's end. Each fix is printed with the range it
    closes, in NVD's bounds. The one that matters to this Mac is the range its versions fell in,
    which the file has already judged: the *Outcome* beside it names the release that cleared the
    CVE, where one did. Not a fault of the instance.

11. **The page opens with a sentence about LoonSec's patch-policy data, then draws a reference
    replay.** The page asked this instance for LoonSec's data first (`GET /api/patch-policy/apps`)
    and is drawing the replays in its place. The first sentence says which of two things happened:
    - It is the same sentence Settings › Support › **LoonSec patch-policy data** shows, followed by
      *…Until this instance holds LoonSec's data, this page shows the reference replays that ship
      with this build instead…* → no copy of LoonSec's data answers for this organization: data
      sharing is off (nothing arrives until it is turned on), nothing has arrived yet, or every copy
      was refused. §32 walks that sentence. Once a copy is held, the page walks it on the next load
      (§33).
    - *The state of LoonSec's patch-policy data could not be read from this instance (…)* → the request
      failed, which is not missing data. The bracket gives what answered: `HTTP 403` is an account
      without **app:read**; *no answer* is a container that did not answer, which is §4; any other
      status, with the container up, is reportable state **AE**.
    - Above the replay, *… is a policy definition, which this page walks only over LoonSec's
      patch-policy data, never over the reference replays it shows until that data arrives, so it
      opens on the first stop, 0 days* → the address names a built-in policy definition
      (`?policy=kev-only`, a link saved from a day-walk, say). The replays carry no definition the
      page draws, so the replay opens on its first stop. Not a fault: once this instance holds
      LoonSec's data, the same link opens the definition on the day-walk (§33 step 13). *The address
      names a patch policy this page does not have (…)* is an address naming no stop and no
      definition at all; the replay opens on its first stop the same way.

    Either way the replay underneath is complete and correct on its own terms. Nothing on this page
    mixes the two: a replay is never drawn under the walk's words, or a walk under the replay's.
    Where the replay underneath is one the page refuses (step 4: a schema-2 file on the old count,
    say), the refusal stands in its place under the same first sentence, in words, and no number of
    it is drawn.

**Z.** A reference replay that shipped with the build is refused, and reads the same after a reload,
or the page says no reference replay ships with the build. Report the page's sentence as it is
worded, the app that was picked, and the build from Settings › Support (§8). Nothing of the
organization's is involved, so there is no run or log to attach.

## 23. "Out of policy is missing, a title is not judged, or the rule draft fills nothing"

Devices › Applications › Jamf Patch judges devices against the **confirmed rules** under the
stated patching policy, and against nothing else. The statement is text for a reader and judges
nothing ([`jamf-patch-matching.md`](jamf-patch-matching.md) §8). A rule has three limits: a newer
release listed for more than *N* days; a shorter *N* for a build that carries a critical or high
finding; and more than *N* newer releases listed. Any one exceeded puts a device out of policy on
that title. Reading needs **app:read**; confirming a rule, a title's
own rule, or drafting one needs **system:write**.

1. **There is no *Out of policy* column on the list.** No rule judges any title: *Confirmed rules*
   reads *No rule is confirmed*. Press **Confirm a rule** there. The button is absent for an account
   without `system:write`. `GET /api/settings/patching-policy` answers `rules.default: null` and
   `rules.overrides: []` in this state.
2. **A row reads `—` under *Out of policy*.** One of three things, and the row says which. *Devices
   with app* is `0` → no device has an app matched to the title, so there is nobody to judge (§6
   covers a title that is never matched). Only *titles with their own rule* are listed under
   *Confirmed rules* and this is not one → no organization-wide rule is confirmed, and this title has
   none of its own. A row reading **exempt** is a title somebody exempted: it is not judged, and it
   is not counted as within policy either.
3. **A title's number differs from *Devices with app* minus *Devices on latest*.** It should. Out of
   policy counts only devices whose installed version Jamf lists and that are **behind** by more than
   the rule allows. A device ahead of the catalog (a beta, an auto-updater) is within policy. A
   device on a version Jamf does not list and that is not ahead reads *Not judged: Jamf does not list
   this version* on the title's page, and is in neither count.
4. **A version reads *Out of policy since …* and looks too early or too late.** The date is the
   release date Jamf's patch catalog gives the first version newer than that one, plus the rule's
   days. It is the catalog's clock, not the vendor's release notes and not when a device last
   checked in. The title's *Version history* table has the release dates it was computed from.
5. **A build I know has critical findings was given the longer limit.** The limit for critical
   and high findings applies only to a build the vulnerability corpus has assessed. Two readings:
   - Under *Confirmed rules*, or in the title's *Patching policy* card: *No vulnerability corpus is
     answering for this organization…* → nothing is assessed, so every build is judged by the
     ordinary limit. §5 is the path for a corpus that is not answering.
   - The version's *Policy* cell ends *the corpus has not assessed this build, so the ordinary limit
     applies* → the corpus is answering and holds no row for this build; its *Vulnerability* cell
     reads *Outside the corpus*. That is the corpus's edge, not a fault here.
6. **A title is judged by a rule I did not expect.** The title's page says which under *Patching
   policy*: *Judged by the organization's rule*, or *This title has its own rule, in place of the
   organization's*. A title's own rule replaces the organization's whole rule for that title; it
   does not merge with it. **Use the organization's rule** removes it.
7. **Saving a title's own rule answers *No Jamf Patch title has the id …*.** The catalog no longer
   lists that title. Open the title from the Jamf Patch list rather than from a saved address; if
   the list is empty, that is §6.
8. **There is no *Draft from the statement* button.** It is drawn in the rule editor only when all
   of these hold: the account has `system:write`; a policy is stated; **AI features** is on
   (Settings › Feature Flags); **AI inference** consent is on (Settings › Data Sharing); and a
   provider is saved (Settings › AI). `GET /api/settings/patching-policy/rule/draft` answers
   `reason: flag_off`, `consent_off` or `no_provider` for the first one that is off. §11 and §13 are
   the same three switches. The two boxes work without it.
9. **The draft left a box empty, or both.** Read the lines under the boxes. Each is one of these:
   - *The model proposed N …, which the statement's own words do not state* → the model answered
     with a number that is not in the statement. The draft keeps only numbers the statement states,
     so the box is empty. Type the limit you mean.
   - *…which the statement gives only for critical, high-severity, exploited or emergency updates*
     → the model put a special case's time in the ordinary box. It is not kept there.
   - *The statement gives critical and high findings different times* → a rule has one limit for
     both. Type the one you mean; the shorter is the stricter.
   - *The statement gives N days for … and that box is empty. Type it if it is the limit you mean*
     → the draft found the number and will not choose it for you.
   - *The statement states no number of days or versions in words the draft reads* → the statement
     has no number, or states it in a phrasing or a language the draft does not read. It reads
     English, and numbers written as digits or as the words one to twelve, fourteen, fifteen,
     twenty, thirty, sixty and ninety, before *hours*, *days*, *weeks*, *months*, *quarter* or
     *year*.
10. **The draft answers *The stated policy does not read as being about keeping software up to
   date*.** Either the model judged it so, or the statement has none of the words a patching policy
   uses (update, patch, version, release, software, app). Nothing was drafted and nothing was saved.
   Type the limits yourself, or reword the statement and draft again.
11. **The draft answers *The model's answer was not a rule draft*, or names an endpoint failure.**
    The provider answered something that is not the two limits, or did not answer. Settings › AI
    has the provider's own test box; §11 covers an endpoint that cannot be reached. The audit log
    records each draft as `ai.patch-policy-rules.sent` with its `outcome`.

12. **A rule shows no *Drawn from …* line although it was started from a published requirement.**
    The line is kept only while the rule is that requirement's own, limit for limit. A box changed
    before Confirm, or the rule edited since, makes it the organization's own rule with no source
    recorded; the editor says so before Confirm (*The boxes no longer say what this requirement
    says*). Start again from the requirement and confirm it unchanged. Saving through the API with
    a `basis` the limits do not match answers *…cannot be recorded as drawn from it*.

Nothing a draft returns is saved. A rule exists only after **Confirm**, which the audit log records
as `patching-policy.updated` with the limits.

## 24. "The change log keeps growing with `CHANGE_LOG_RETENTION_DAYS` set, or the Changes page lost history"

The change log has one clock, off by default (#785, [`change-log.md`](change-log.md) §6). Both
complaints are the same check run in opposite directions.

1. **What the running process read.** `docker compose logs app | grep change_log_retention_days`
   prints the `starting` line with the value in force. `0` → the clock is off and nothing is
   deleted, whatever `.env` says now: the app reads it at start, so `docker compose up -d` after
   editing `.env`. A number you did not set → it is set in `.env` beside `docker-compose.yml`, or
   in the pod's task definition; that is where a lost history came from.
2. **Did last night's purge run?** `docker compose logs app | grep "change-log"`:
   - *purged old change-log rows* with `count` and `retention_days` → it ran. Disk not given back
     is expected: the purge keeps the table from growing past the window, and the pages it frees
     are reused by the next day's rows ([`KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) §1 has the
     `VACUUM FULL` that returns them, and its lock).
   - *change-log purge failed for this tenant* → the line names the next check: the database
     container's health and free space (§4, [`KNOWN_ISSUES.md`](../KNOWN_ISSUES.md) §3). Nothing
     was deleted for that tenant that night; the run and alert purges still ran.
   - neither line, and the value is set → either no row was old enough yet (the first night
     deletes only what is older than the window), or no process with the scheduler was up at
     02:50: `docker compose logs app | grep scheduler_enabled` — a web-only process
     (`SCHEDULER_ENABLED=false`, [`operations.md`](operations.md) §7) purges nothing.
3. **Rows that are gone are gone.** The clock did what it was set to. The observation ledger still
   holds the evidence those rows were derived from, but the Changes page does not re-derive, and
   the artifact search reads only the rows that remain. A dump from before the purge is the way
   back ([`operations.md`](operations.md) §3); set the value you meant before restoring it.

4. **The attribute chart starts later than expected.** Compare the requested UTC window with the
   response’s `since` date. History starts at the later of the oldest retained change in this tenant
   and the retention cutoff. A Mac contributes from its first observation until its departure.
   The log cannot date when tracking was enabled or recover edits it never recorded.

## 25. "LoonInspect.app will not open, or opens and says it could not start"

The macOS app ([`macos-app.md`](macos-app.md)) is the container's backend, frontend and
PostgreSQL running as child processes of a small shell, on one Mac. Its database and service logs
are under `~/Library/Application Support/LoonInspect`: the database in `pgdata`, and in `logs` the four
files every sentence below names. **LoonInspect › Show Logs in Finder** opens that folder, and
**LoonInspect › About LoonInspect** shows the version and build number a report needs.
**Help › Using LoonInspect on This Mac** explains the local instance, network connections, the
daily update check and manual updates. The startup screen names its current phase; a failure offers **Show Logs** and
**Quit**. Read the failure before quitting, correct its cause, then reopen the app.

**Maintainer: build or notarization fails.** In Actions, open **macOS release** and the failed
step. The same script messages appear in a local terminal.

If `could not sign` names a bundled executable, read the `codesign` diagnostic immediately
above it. A missing identity or `errSecInternalComponent` can mean the signing keychain is
locked, missing from the keychain search list, or its private key does not permit `codesign`.
The Action unlocks its temporary keychain, adds it to the search list for the job, and restores
the original list during cleanup. A timestamp-service or network error calls for checking
Apple/network availability; changing Apple-ID notarization credentials does not fix code signing.

The same sentence names Sparkle when the failure is there: *could not sign Sparkle's
Sparkle.framework/Versions/B/Autoupdate*, *…/Versions/B/Updater.app* or *Sparkle.framework*.
Sparkle's code arrives signed by the Sparkle project, and the build signs it again as this build
before it seals the bundle: the installer, its progress app, then the framework. Read the
`codesign` line above the sentence as above; the keychain and the timestamp service are the
things to check, and nothing about Sparkle itself. After sealing, *signature does not verify:*
or *no hardened runtime:* with a path under `Contents/Frameworks/Sparkle.framework`, then
*N Mach-O file(s) in the bundle do not verify with the hardened runtime*, means one of Sparkle's
three executables did not take this build's signature. The line names the file, and
`codesign -dvv` on it says how it is signed. *the sealed bundle does not verify*, under
`codesign`'s own *nested code is modified or invalid* and *In subcomponent: …*, means the part
that line names changed after it was signed or was never signed by this build; when it names
`Sparkle.framework`, something wrote into the framework after the three signatures.

- *check-delegate-methods: nothing would call these in this build*: the app compiled, and WebKit,
  AppKit or Sparkle would never call the methods it names, so for example a page's confirmation would
  not show. The compiler said so once, as a warning: *nearly matches*, with the type it wanted in its
  notes. A build with nothing left to compile does not repeat it, so remove `macos/build/swift` and
  build again to read it. Give the method that type. If it has it already, two Swift releases read
  the declaration differently: use the method's `async` form, as the confirmation does. If every
  method is named, `xcrun dyld_info -objc` no longer prints what the script reads: check
  `xcode-select -p` first.
- *swift build left no Sparkle.framework* or *the Sparkle.framework this build found is …, and
  macos/shell/Package.resolved pins …* → SwiftPM's scratch directory is missing Sparkle or holds
  another build's. Remove `macos/build/swift` and build again; the first sentence also asks
  whether `macos/shell/Package.swift` still names the package.
- *the shell has no run path to Contents/Frameworks* → the app would not open, because the shell
  could not find the framework. Restore the `linkerSettings` line in `macos/shell/Package.swift`.
- *Sparkle.framework has no executable at …* or *carries an executable this script does not
  sign* → the pinned Sparkle release is laid out differently from the one `build-app.sh` signs
  by path (2.10.1: `Autoupdate`, `Updater.app`, the library). List
  `macos/build/LoonInspect.app/Contents/Frameworks/Sparkle.framework/Versions/B`, and change the
  paths and the signing order in `build-app.sh` in the pull request that moves the pin.
- *a resolved file is required when automatic dependency resolution is disabled* or *an
  out-of-date resolved file was detected* (SwiftPM's own words, in the **shell** step) →
  `macos/shell/Package.resolved` is missing from the commit or does not match `Package.swift`.
  Run `swift package --package-path macos/shell resolve` and commit both files.
- The **shell** step prints *Downloading binary artifact …/Sparkle-for-Swift-Package-Manager.zip*
  and never goes on → SwiftPM's own download of Sparkle's release zip did not start. Seen twice
  on the build Mac in a sandboxed shell (2026-12-01, 2026-12-05), with no connection open, while
  `curl` reached the same address. Stop the build, fetch the file and let SwiftPM check it:

  ```sh
  url=https://github.com/sparkle-project/Sparkle/releases/download/2.10.1/Sparkle-for-Swift-Package-Manager.zip
  cache=/tmp/looninspect-swiftpm-cache
  mkdir -p "$cache/artifacts"
  curl -fL "$url" -o "$cache/artifacts/$(printf '%s' "$url" | sed 's/[^A-Za-z0-9]/_/g')"
  swift build -c release --package-path macos/shell --scratch-path macos/build/swift --cache-path "$cache"
  ```

  The address is the one the pinned tag's `Package.swift` names. SwiftPM compares the file with
  the checksum written there and refuses one that differs. With the framework then in
  `macos/build/swift`, `build-app.sh` downloads nothing.
- *BUILD_NUMBER is '…', and it must be <run number>.<attempt>* → the build number is formed from
  the version and those two integers (`macos-app.md`, *The build number*). The workflow passes
  them; by hand, leave `BUILD_NUMBER` unset. *has a minor or patch above 99* → the form gives
  each of them two digits; widen it in `macos/scripts/build-number.sh` so that every new number
  still sorts above every published one, before that version is built.
- *macos/shell/Info.plist has no LSMinimumSystemVersion this script can read* → restore the key,
  the oldest macOS the app opens on (`26.0` from 1.7.0,
  [#1113](https://github.com/LoonSecIO/LoonInspect/issues/1113)), with the platform in
  `macos/shell/Package.swift` saying the same.
- *Contents/MacOS/LoonInspect is built for macOS …, and Info.plist's LSMinimumSystemVersion is …*
  (or the same sentence about `LoonInspect-Uninstall`) → the platform in
  `macos/shell/Package.swift` and the minimum in `Info.plist` disagree. macOS would open the app
  on a release its shell was not built for, or refuse one it was. Change the two together; a
  `.macOS(.vNN)` platform needs a tools version that defines it (`.v26` needs 6.2).
- *N file(s) in the bundle need a newer macOS than …* → the lines above it name each file and the
  macOS it needs, which `vtool -arch arm64 -show-build <file>` shows as `minos`. The build took a
  wheel or runtime made for a newer macOS than the app's minimum. pip installs the wheel that best
  fits the build Mac's own macOS, so a project that publishes one for a newer macOS (say
  `macosx_27_0_arm64` beside `macosx_11_0_arm64`) passes on an older Mac and fails on a newer one.
  Build where the release workflow builds, or pin a version whose wheels all fit the minimum.
  Raising the minimum is a support decision (#1113), not a build fix.

- *uv 0.9.30 is required* → install the exact native exporter named in `macos/README.md` and
  put it on `PATH`. Docker is no longer needed to export dependencies.
- *not on main*, *versions differ*, or *tag does not match* → run the workflow from main, and
  give it a tag whose version is the one `Info.plist` and backend `RELEASE` both name (a
  candidate adds `-rc.N`). Fix versions in a pull request; do not move a published tag.
- *is already published*, *already names* (the tag is on another commit), or *was made from*
  (a draft from another commit) → the tag given to the run cannot be used as it stands, and
  nothing was uploaded. A published release takes no more files, because this repository's
  releases are immutable, and a published tag never moves: run **macOS release** again from
  main with the next version (after a candidate, the next `-rc.N`). A stale draft is the one
  case with another way out: delete it under **Releases** and run again. *There are N drafts
  named…* → delete all but the one you mean to keep, or all of them, and run again.
- *was published without LoonInspect-…* (the **macOS release** run a publication starts) → the
  release was published before the Mac app was on it, usually because it was created
  directly instead of from the draft the workflow makes. Nothing can add the files now. The
  container images are not affected. Publish the next version from a draft: run **macOS
  release** from main with that tag, read the draft it makes, and publish that
  (`macos/README.md`, GitHub Actions).
- *was published with … still marked to be filled in at the tag* (the **macOS release** run a
  publication starts) → the release's notes kept lines meant to be filled in before
  publication, and the error lists each one beneath it, by its line in the notes. Unlike its
  files, the body of an immutable release can still be edited: under **Releases**, edit that
  release, fill in each line (a `Release commit:` line takes the commit the tag names), save,
  and re-run the failed job, which reads the notes again.
- *the question went unanswered* → GitHub did not answer the job, which is not the same as
  there being no release or no tag; the line above it is GitHub's own error. Nothing was
  uploaded. Re-run the failed job; if it says so again, check GitHub's status and that the
  **draft** job still has `contents: write`. In the draft run's notice, about `Publish images`,
  the same words are not a failure: the draft is ready and only that question went unanswered.
  Check that the **draft** job has `actions: read`, and before publishing look under
  **Actions › Publish images** for a successful run of the commit.
- *do not match their SHA256SUMS* (the **draft** job) → the built files changed between the
  build job and the draft job, so nothing was uploaded. Run the workflow again.
- *GitHub refused the draft release*, *refused the files*, or *does not hold … whole* → the
  release is still a draft and nothing is published. Run the workflow again with the same
  tag: a second run of the same commit replaces the draft's files. If the refusal names a
  repository rule, the draft job has been asked to create a tag, which it never should: read
  the line above the error and report it (§8).
- *clean checkout* or *modified tree* → commit all intended inputs, including new files, and
  rebuild from that commit. Do not use `ALLOW_DIRTY` to publish a release.
- *Missing MACOS_CERTIFICATE…*, *exactly one Developer ID…*, or *not signed by team…* → check
  the `macos-release` environment secrets. The P12 must include the private key and a Developer
  ID Application certificate for `6CWZ5GA79H`; check its export password and expiration. A
  developer/Apple Development certificate is not a Developer ID distribution certificate.
- *could not authenticate*, *No Keychain password item*, or a failed **Import signing…** step
  → check that `APPLE_NOTARY_AUTH` selects `apple-id` or `api-key`, then check the selected
  credentials: the API key ID and issuer (omit issuer for an individual key), or the Apple ID's
  app-specific password, and Apple team access. For a local profile, run the credential command
  in `macos/README.md` again. A CI run waiting before any steps needs its environment access
  checked: allow main and `v*` tags and satisfy any configured reviewer requirement.
- *Apple answered Invalid/Rejected* → download the `macos-notarization-…` artifact and read
  `notarize-app.log` or `notarize-dmg.log`. Locally those files are under `macos/build`. Apple
  identifies the file and missing signature, runtime option or timestamp; fix and rebuild.
- *submission … is not accepted*, a timeout, or an upload error → retain `notarize-*.json`.
  An ID means Apple received the submission; the script prints an `info` command to check it.
  CI deletes its temporary keychain, so use the ID with your **local** notary profile instead.
  If Apple still reports `In Progress`, wait and check again. If there is no ID, check the
  authentication/network error and retry. Rerunning the script uploads a new submission.
- A **stapler** or **spctl** failure after acceptance → no draft was made and no file uploaded.
  Check the named file, verify its signature with `codesign --verify --strict`, and retry after
  resolving any Apple network error. Do not publish an artifact from a failed verification.
- *do not match the SHA256SUMS published beside them* (at publication) → do not point anyone
  at that release's disk image. Compare the three files with the `LoonInspect-…-arm64`
  artifact of the run that made the draft, which is kept for 14 days; nothing can replace a
  published file, so publish the next version from a fresh draft.

**Maintainer: the update feed.** Once an update key is committed in `macos/update-feed.conf`
(`SUPublicEDKey`), a release owes `appcast.xml`, the signed feed an installed app reads to update
itself (`macos/README.md`, *The update feed's key*). Three jobs of **macOS release** speak about
it, and each sentence says which by how it names the feed: *the update feed just made for …* is
the job **Make and sign the update feed**, *the update feed among the built files for …* is the
draft job, and *the update feed published on …* is the check a publication starts. The first two
end with nothing uploaded and no draft made, so the way out is to correct the cause and run
**macOS release** again from main with the same tag. The third is about a published release,
which takes no more files: the way out is the next version, from a draft the workflow makes.

- The feed job is **skipped**, the draft holds three files and its notice says *No update key is
  committed … so this release owes no update feed and carries none* → expected for every release
  before 1.6.0, which had no key. From 1.6.0 a key is committed, so this notice means the commit
  built has an empty `SUPublicEDKey=` line in `macos/update-feed.conf`: do not publish; compare
  that file with the last release that carried a feed, and restore the line by pull request
  (`macos/README.md`, *The update feed's key*).
- The feed job **waits** and runs no step → its environment, `macos-update-feed`, asks for a
  reviewer. Approve it on the run's page. If it cannot be approved, check that the environment
  allows branch `main`.
- *No update signing key arrived on standard input* → the job got nothing from the secret
  `MACOS_UPDATE_FEED_PRIVATE_KEY`. `gh secret list --env macos-update-feed --repo
  LoonSecIO/LoonInspect` lists the names an environment holds, never the values. The secret is
  not there, is empty, or was stored on the repository or on another environment; or the
  environment did not exist, and GitHub made an empty one for the run, which then shows under
  **Settings › Environments** with no reviewer and no secret. Create the environment as the
  README describes, store the secret, and run again.
- *What arrived on standard input is not a Sparkle signing key* → the secret holds something
  other than the one line `generate_keys -x` writes: two lines, quotes around it, or another
  file. Nothing of it was shown or kept. Export the key again and store that line.
- *The update feed just made for … is not signed by the update key committed* → the secret and
  the committed public key are not two halves of one key; storing the public half as the secret
  does this too. On the Mac that holds the key, `generate_keys --account LoonInspect -p` prints
  the public half. If it is the `SUPublicEDKey=` line, store the private half in the secret
  again; if it is not, correct the line in a pull request.
- *The app in … carries an update key … that is not the public half of the key this feed is
  signed with* → the build took one key from `macos/update-feed.conf` and the secret holds
  another. An installed copy of that build would refuse every update. Settle which is right as
  in the bullet above, before any release of that build is published.
- *The update feed among the built files for … is not signed by the update key committed* or
  *carries no signature* → the feed job checks the same signature before it hands the feed on,
  so the file changed between the two jobs or is not that job's. Run again.
- *An update key is committed … and there is no appcast.xml among the built files* → the draft
  job was handed no feed. Open the feed job in the same run: if it failed, its own error is the
  cause. If only the draft job was run again more than 14 days after the run, the feed's
  artifact has expired: run the whole workflow again.
- *does not describe this release* → the feed is signed and is another release's. The sentence
  says which part: the version it offers, the archive it names, the page it links, or its
  channel (a candidate's item is in the channel `candidate`; a release's is in none). The feed
  is made for the tag given to the run, so check the tag and run again.
- *does not describe this release: it names no oldest macOS for the update*, *it offers the update
  from macOS …* or *it says the update needs macOS …* (`sparkle:minimumSystemVersion`) → the oldest
  macOS the item offers the update to is not the one the release opens on, `LSMinimumSystemVersion`
  in the commit's `macos/shell/Info.plist` ([#1113](https://github.com/LoonSecIO/LoonInspect/issues/1113)).
  With none or a lower one, an installed app on an older macOS would install a build that does not
  open there; with a higher one, Macs the release supports would not be offered it.
  `generate_appcast` copies the item's minimum from the app in the zip, so in the feed job the zip
  was built from another commit's `Info.plist`: check that it is the notarize job's, and run again.
  In the draft job, the feed changed between the jobs: run again.
- *This commit's macos/shell/Info.plist has no LSMinimumSystemVersion…* or *…cannot be read* → the
  check has nothing to compare the item with. Restore the key by pull request, the version the
  platform in `macos/shell/Package.swift` names, and run again.
- *the signature it gives for LoonInspect-…-arm64.zip is missing*, *does not verify against that
  file* or *is for a file of … bytes* → an installed app checks the zip it downloads against
  this signature and would discard the download. In the feed job, read what `generate_appcast`
  and `sign_update` said above the error; in the draft job, the zip or the feed changed between
  the jobs. Run again.
- *offers build …, and the feed of …, the release before it, offers build …, which is not
  lower* → Sparkle never installs a lower build number over a higher one, so Macs on the earlier
  release would not be offered this one. A build made by **macOS release** is always higher than
  the ones before it; a build made by hand has `0` where the run number goes and is not. Build
  the release with the workflow. Candidates of one version also go out in order: `-rc.2` is
  built after `-rc.1`.
- *Could not download appcast.xml from …, the release before …* (*went unanswered*) → GitHub did
  not serve the earlier release's feed, which is not the same as the build number being higher.
  GitHub's own error is on the line above. Run the job again.
- A notice that says *the feed of …, the release before it, could not be read for a build number
  … so the two were not compared* → not a failure. The earlier release carries an `appcast.xml`
  this check cannot read as one release's feed. Compare the two `sparkle:version` values by eye
  before publishing.
- *was published without appcast.xml* → the tagged commit commits an update key and the release
  carries no feed: it was created directly, or from a draft the workflow did not make. Nothing
  can add the file. For a release that is not a prerelease the sentence goes on to say what
  installed apps then see: the feed's address leads to the latest such release, so it answers
  Not Found, and **Check for Updates** fails, until a later release carries a feed. A prerelease
  does not move that address. The disk image still installs by hand.
- *The update feed published on … is not signed by the update key committed*, *carries no
  signature*, *does not describe this release*, or a signature for the zip that does not hold →
  the release does not carry the feed the workflow made: a file was replaced on the draft, or
  the release was made by hand. Installed apps refuse that feed and stay on the version they
  have. Publish the next version from a draft the workflow makes, and publish that draft as it
  is.
- *The update key committed in macos/update-feed.conf (SUPublicEDKey) is not an Ed25519 public
  key* → the line is not what `generate_keys -p` prints: cut short, quoted, or something else.
  Correct it in a pull request. After a publication the same sentence adds that the tagged
  commit cannot change, so that release's check cannot pass and the next version carries the
  correction.
- *The feed address committed in macos/update-feed.conf (SUFeedURL) is …* → the line no longer
  names this repository's `releases/latest/download/appcast.xml`, where a release serves its
  feed. Restore it; serving the feed from somewhere else is a change to `release-assets.sh` in
  the same pull request, not to this line alone.
- *update-feed-conf: there is no …* → `macos/update-feed.conf` is missing from the commit, so
  nothing says whether a release owes a feed. Restore it from main.
- *SwiftPM could not bring Sparkle's tools* or *There is no generate_appcast in …* → the feed job
  takes `generate_appcast` and `sign_update` from the Sparkle release `Package.resolved` pins,
  and from nowhere else. The first is the download: see the bullet above on the download that
  never starts. The second is a Sparkle release that keeps its tools elsewhere: change the path
  in `make-appcast.sh` in the pull request that moves the pin.
- *Sparkle's generate_appcast wrote no feed* → its own lines are above the error. *Skipped* or
  *No usable archives* means it could not read the app in the zip or the app's code signature
  does not verify: unpack the run's zip with `ditto -x -k` and run `codesign --verify --strict
  --deep` on the app.
- *Sparkle's sign_update did not sign …* or *does not accept the signature just made* → the tool
  failed after the key was accepted. Run again; if it says so again, report its lines (§8).
- *There is no LoonInspect-…-arm64.zip in …*, *has no SHA256SUMS that lists …* or *do not match
  their SHA256SUMS* (the feed job) → the notarize job's files did not reach the feed job whole,
  and nothing was signed: a feed signs the zip it is given. Run the workflow again.
- *standard input here is a terminal* → `make-appcast.sh` was run by hand without a key piped
  to it. It reads the key only from a pipe, so that it is never typed where it shows.
- *did not reach an answer* → the check itself failed, which is not the same as the feed
  holding or not holding; Python's lines are above the error. Run again, and report them if it
  repeats (§8).

1. **macOS refuses to open it** — *You can't use this version of the application "LoonInspect"
   with this version of macOS*, *"LoonInspect" can't be opened because Apple cannot check it for
   malicious software*, or *is damaged and can't be opened*.

   The first means this Mac runs a macOS older than the release opens on. From 1.7.0 that is
   macOS 26, and 26 and 27 are the supported releases
   ([#1113](https://github.com/LoonSecIO/LoonInspect/issues/1113); `macos-app.md`, *Which Macs it
   runs on*). Finder shows the app's icon crossed out for the same reason. **Apple menu › About
   This Mac**, or `sw_vers -productVersion` in Terminal, says which macOS this is. The app never
   started, so its data is as the earlier release left it. Update macOS to 26 or 27, or put the
   earlier release back: drag **LoonInspect** from that release's disk image, on its release page,
   onto **Applications**, replacing this one, and open it. Releases before 1.7.0 open on macOS 13
   or later.

   For the other two, ask Gatekeeper what it thinks, in Terminal:

   ```
   spctl --assess --type execute --verbose=2 /Applications/LoonInspect.app
   ```

   - `accepted` … `source=Notarized Developer ID` → the copy is fine; the message was about the
     disk image or a download that did not finish. Eject the image, copy the app again, open it.
   - `rejected` … `source=Unnotarized Developer ID` → a Developer ID build that Apple has not
     notarized: a build that skipped `macos/scripts/notarize.sh`. Not a release; ask for the
     release's disk image, whose image and app both carry a stapled ticket.
   - `rejected` … `source=no usable signature` → an ad-hoc build, which checks a build and its
     signatures and is not an app to run, on the Mac that built it or any other. It quits as it
     opens, and the crash report reads *Library not loaded:
     @rpath/Sparkle.framework/Versions/B/Sparkle … mapping process and mapped file (non-platform)
     have different Team IDs*: under the hardened runtime macOS loads only libraries signed by
     the app's own team, and an ad-hoc signature has no team. Use the release's disk image. A
     maintainer builds one to run with a Developer ID (`macos/README.md`, Build and run).
   - `rejected` … `source=obsolete resource envelope`, or `codesign --verify --strict --deep
     /Applications/LoonInspect.app` names a file → the bundle was modified after it was signed
     (a file edited or added inside it). Copy it from the disk image again.

   Removing the quarantine attribute by hand opens an unnotarized build; it is not the fix for a
   release, and it is not what a release needs.

2. **The window reads "LoonInspect could not start"**, and a sentence under it. The sentence says
   what failed and names the log that says why. `logs/shell.log` holds the order of events,
   one line each, and the sentence is its last `ERROR` line.
   - *Another LoonInspect is already running from …* → there is one, with or without a window.
     Activity Monitor › LoonInspect; quit it, then open this one. The lock is held by the running
     process itself, so nothing stale can hold it after a crash.
   - *The database in … exists, but ENCRYPTION_KEY is missing from the login keychain (service
     LoonInspect)* → the data directory survived something the keychain did not: a new Mac from
     a file copy, a keychain reset, a user account migrated without its login keychain. The three
     items (`ENCRYPTION_KEY`, `postgres-looninspect_app`, `postgres-looninspect`, service
     `LoonInspect`) come back from a keychain backup, and from nowhere else; `macos-app.md` ›
     Backup is why the key is part of one. Without them, the only start is empty: move
     `~/Library/Application Support/LoonInspect` aside and open the app again, and the
     connections, the ledger and the users in that directory are gone with it.
   - *Reading ENCRYPTION_KEY from the login keychain failed (security exited …). Check that the
     login keychain is unlocked.* → Keychain Access: the login keychain is locked, or is not the
     default. Unlock it and open the app again.
   - *First launch could not create the database: initdb exited …* (or *CREATE DATABASE*, or
     *application role*) → `logs/initdb.log` holds the tool's own output under a `==` line. The
     two causes seen: no free disk, and a support directory this user cannot write (a restored
     folder owned by another account). Nothing was kept; fix the cause and open the app, which
     starts the first launch over.
   - *Postgres exited while starting (status …). Its log is …/postgres.log; the last lines:* →
     the lines are the answer. *No space left on device* is KNOWN_ISSUES.md §3 on a laptop;
     *lock file "postmaster.pid" already exists* with a PID that is alive means a Postgres from
     an earlier session the shell could not stop; quit it from Activity Monitor and open the app
     again.
   - *Postgres did not report ready within 60 s* → a disk so slow or so full that recovery after
     a crash did not finish. `postgres.log` says *redo in progress*; wait for it to end, then
     open the app again.
   - *The backend exited while starting (status …, or signal …). Its log is …/backend.log; the last lines:* →
     `backend.log` is the container's JSON log, line for line. The last line whose `level` is
     `ERROR` names the failure as §4 names it for the container; a migration that failed says
     which revision, and §4 step 3 applies as written.
   - *The backend did not answer /api/health with 200 within 180 s* → a first launch runs every
     migration, and later launches run the new ones; 180 s is many times what either takes
     (`macos-app.md` › Measurements). `backend.log` says what it was doing. Report it, with the
     last 50 lines of `backend.log` and all of `shell.log`.
   - *Another program on this Mac answered on 127.0.0.1:N, the port LoonInspect started its server
     on* → something other than the server this start launched answered its health check, and the
     app stopped before loading the workspace. The step-through *LoonInspect.app says another program
     answered on its port*, later in this file, names the program with `lsof` and says what to do.
   - *The database socket would be …, N bytes, and macOS allows 103 for a Unix socket path; the
     folder used instead, …/io.loonsec.looninspect.db, is not a directory owned by this user* → a
     long home directory path sends the socket to a folder in this account's own temporary folder,
     and something else has that name there. Nobody but this account and an administrator can put
     anything there, so you can move it: in Finder, **Go › Go to Folder…** with the path up to
     `/T/`, then move `io.loonsec.looninspect.db` to the Desktop, and open the app again.
   - *…; the folder used instead, …/io.loonsec.looninspect.db, could not be made (…)* → the brackets hold
     macOS's own reason. *No space left on device* is a full startup disk; for any other, log out and in
     again and open the app. If it repeats, report it (§8) with the sentence.
   - *…; macOS named no temporary folder for this account with room for it either* → log out and in
     again, then open the app. If it repeats, report it (§8) with the sentence and what
     `getconf DARWIN_USER_TEMP_DIR` prints in Terminal. A shorter home directory path does without that
     folder.
   - *postgres exited unexpectedly (…)* or *backend exited unexpectedly (…)*, after it was
     running → the named log's last lines, then quit and open the app again, which starts both.
     The app starts a crashed backend again by itself, three times in any ten minutes, and the
     page then loads again. *…had already started it again 3 times in the last 10 minutes, so it
     stays stopped* → it kept crashing. *The local server stopped unexpectedly, and did not come
     back:* → the rest of the sentence is one of this step's. `shell.log` has a line for each
     crash and each restart. *status N* is an exit code, and `backend.log` says why. *signal 9*
     is a kill, by a person or by macOS short of memory; *signal 15* is a request to quit; signal
     4, 5, 6, 8, 10 or 11 is a crash in compiled code, which `backend.log` may say nothing
     about. **Console › Crash Reports** then has a report of that minute whose name begins with
     *python3*. Report it (§8) with that and `shell.log`.
3. **The window stays on the startup screen or is blank.** If startup is still running, check
   its phase and the log it names; first launch includes database preparation and migrations.
   Once the local server is ready, **View › Reload Window** (⌘R) loads its local app address again,
   including when the window currently shows an error page. If that does not help,
   **LoonInspect › Open in Browser**: the same page in Safari means the server is
   up and the window is what failed, which is WebKit's and worth a report with `shell.log` (its
   *window shows* line says what the page reported). The port is in `run/port` under the support
   directory, and `curl http://127.0.0.1:$(cat ~/Library/Application\ Support/LoonInspect/run/port)/api/health`
   answers `{"status":"ok","instanceId":"…"}` when the server is fine; the identity is the one the
   app gave this start of its server, and a new one comes with every start.
4. **Setup asks for a claim token.** The page was opened in a browser rather than in the app's
   window. Setup is meant to happen in the window, which holds this session's token; in a
   browser the token is the *claim token* line of `logs/backend.log`, as it is for the container.
5. **After putting an older app back, it will not start, and `backend.log` names a newer
   database.** The same rule as the image ([`operations.md`](operations.md) §5): an app that finds
   a schema revision it does not carry reads the database's release record. *…so it starts
   without migrating* is not a failure: the record says this release can read the schema, as
   1.0.0 can read what 1.1.0 left. *…so it will not start on it* names two releases, the one the
   database needs and the one this app is (`backend_release` in
   `Contents/Resources/build-manifest.json`): put the later version back, or restore the copy of
   `pgdata` taken before the update ([`macos-app.md`](macos-app.md#backup)).
6. **Reinstalling still asks for the old account, or says the email/password is incorrect.**
   Replacing or deleting the app leaves its local database and account intact. Use the account
   created on this Mac; a different installation's password does not automatically apply here.
   For a deliberate full reset, use the standalone **LoonInspect-Uninstall** helper in the v1.4
   disk image or app's `Contents/Resources`, as described in
   [`macos/README.md`](../macos/README.md#where-it-keeps-things-and-how-to-start-over).
   Run as your normal macOS user, without `sudo`; the default/`--dry-run` lists the scope without
   changing anything. `--uninstall` requires a backup decision and typed user-specific confirmation.
   Follow [clean-uninstall troubleshooting](#macos-clean-uninstall-and-reinstall) for refusals or
   partial completion. Shared app bundles owned by someone else remain: ask the Mac administrator
   to remove those separately if needed. After **Local reset complete**, reinstall and create a
   new local administrator. Eject old disk images and avoid opening another copy during reset.

   A restorable database backup is `pgdata` copied while the app is quit plus the matching
   `ENCRYPTION_KEY`, `postgres-looninspect_app` and `postgres-looninspect` Keychain items.
   Copying a DMG to another Mac installs the software; it does not transfer that instance's data
   or its Keychain. See [`macos-app.md` › Backup](macos-app.md#backup).
7. **An export did not appear where expected.** Downloads from the app's window open a save
   dialog. Choose a writable location and wait for the completion message. Cancelling the dialog
   cancels the download. If the download reports a failure, read the message and retry the export
   after checking the chosen folder and available disk space; a selected filename alone does not
   mean the file finished downloading.
8. **Collection stopped after closing the lid, or Jamf cannot reach a webhook address.** Closing
   only the window leaves LoonInspect running; quitting stops its services and sleep pauses them.
   The native app serves its UI on this Mac's loopback address, which Jamf cannot reach. Use a
   reachable server deployment for incoming webhooks and continuous collection. Outbound Jamf
   reads and configured SIEM delivery still work while the Mac app is running and awake.
9. **The update notice never appears, or Settings › Support › Updates reads *Checking is off*.**
   The app's switch is **LoonInspect › Check for Updates Daily**; a check mark is on. At every
   start `logs/shell.log` says what the backend was told: *update check: the backend is told
   INSTANCE_KIND=mac-app and UPDATE_CHECK=…, from …*. The banner and the block print the app's own
   steps, those of [`macos-app.md` › Updates](macos-app.md#updates), and the app's own sentences,
   which open as the container's do; where their step-through differs from §10's, it is here.
   - No check mark → choose it. The window reads *Restarting LoonInspect* and reloads; the check
     is then owed as §10 says, and asked only while the app is open and the Mac awake.
   - The item is dimmed, or the line says *from the app's environment, over Check for Updates
     Daily* → the app was started with `UPDATE_CHECK` in its environment, which wins over the
     check mark. Quit, and open it from Finder or the Dock; `launchctl getenv UPDATE_CHECK`
     prints a value set for every app, which `launchctl unsetenv UPDATE_CHECK` removes. With
     *(carried across the update it was reopened from)* in the line, the value came from the
     session that asked for an update, for this one launch (§51); the next goes by the check mark.
   - The item is dimmed and unchecked, the line says *from a configuration profile's
     UpdateAuthority, over Check for Updates Daily and the app's environment, with
     UPDATE_AUTHORITY=mdm*, and the block reads *Your organization installs LoonInspect's updates on
     this Mac* → the organization installs this Mac's LoonInspect updates, and nothing is asked:
     §51 step 9.
   - *The local service stopped* and *Check for Updates Daily or a configuration profile's
     UpdateAuthority changed, and the local server did not come back:* → the rest of the sentence
     is one of step 2's. Quit and open the app: it starts with the new choice.
   - `logs/shell.log` reads *in-app update:* → that is the app updating itself, **LoonInspect ›
     Check for Updates…**, which this check neither starts nor needs. §51 step 1 says what each
     launch's line means.
   - *This build asks nothing* → the bundle carries no build stamp, which `macos/scripts/build-app.sh`
     gives every app it builds, so it was put together another way. Install the release's disk image.
   - *Host* reads *UPDATE_CHECK_URL's unreadable address* → the app was started with that
     `UPDATE_CHECK_URL` in its environment. Quit, and open it from Finder or the Dock;
     `launchctl getenv UPDATE_CHECK_URL` prints one set for every app, which
     `launchctl unsetenv UPDATE_CHECK_URL` removes.
   - *… is available, and this build does not contain it* → nothing is wrong. The steps under it
     are the app's: quit, open the newer disk image, drag LoonInspect onto Applications, open it.
     §10's compose steps and its dump are the container's and do not apply here; the app's
     backup is the copy [`macos-app.md` › Backup](macos-app.md#backup) gives.
   - Any other sentence → §10 step 1, with `logs/backend.log` for the container log
     (`grep 'update check' ~/Library/Application\ Support/LoonInspect/logs/backend.log`) and
     `curl -sS -o /dev/null -w '%{http_code}\n' https://api.next.loonsec.io/v1/update` in
     Terminal, which prints a status when this Mac reaches the host. *No check of this build has
     run yet* lasts longer on a Mac seldom open: the first check waits for its moment, then for
     the app to be open.

10. **Find has no match, or its page/AI shortcut is unavailable.** Open **Edit → Find → Find in
    Page…** (⌘F). It reads loaded text only. Check **Match case**, expand the relevant section,
    or use the page's own search and pagination to load other results. A password field or hidden
    content is not searchable. **Page content changed** means the previous answer is stale;
    press Return to search the updated page.
    - **Go to page search** appears only when this page exposes an available search control.
      It focuses the existing control and preserves its query; it does not submit it.
    - **Go to AI search** appears only for a page's existing AI prompt or lever. For missing
      Changes/Vulnerabilities AI controls, follow §11 and Settings → AI's status: the feature
      flag, inference consent, and a saved provider still decide availability. Opening Find
      or typing in it never calls a provider.
    - **That search control is no longer available** means the page changed or disabled it
      before the handoff. Wait for loading to finish and reopen Find. If it persists while
      the control is visible and enabled, report the page and app build; local text finding
      remains available.
    - A dimmed Find menu means the app is starting, restarting, or showing recovery. Wait for
      the page or follow the startup/recovery steps above. After recovery, retry ⌘F.


11. **Back or Forward is dimmed, or the title bar uses the wrong theme.** These buttons use the
    current app window's history; a new window need not have a previous page. Wait for loading
    or recovery to finish, then try **View → Back** (⌘[) or **Forward** (⌘]). A trackpad gesture
    also depends on the macOS trackpad settings. The title bar follows the workspace's Appearance
    choice, even if macOS uses a different theme. Change Appearance in the app; if the page changes
    but the native bar does not, report the app build and the chosen app/macOS themes. **Reload
    Window** keeps the current route and query. Save important work before reloading or quitting;
    a page's explicit confirmation sheet does not guarantee a browser unload warning.

12. **A link in the window does nothing.** A link that leaves LoonInspect opens in this Mac's default
    browser, and only a link to a web address (http or https) that you click does. For any other,
    `logs/shell.log` has a line, once for each kind of address until the app is opened again: *the page
    asked to open an address that begins …:, and it was not opened*.
    - No such line → the link did go to the browser. Look for a new tab, and check **System Settings ›
      Desktop & Dock › Default web browser**.
    - It begins `http:` or `https:` → nobody clicked a link: the page tried to go there by itself, or a
      link was dropped on the window. Open a link you dropped in the browser yourself. If you dropped
      none, treat it as the next case.
    - It begins with anything else → no LoonInspect page has such a link. Do not look for the address
      to open it by hand. Report it privately (**Settings › Support**, *Report a vulnerability
      privately*) with the line, the page you were on and the build.

## 26. "A promoted application is not being sent, or Promote is refused"

A promotion (#793, [`data-sharing.md`](data-sharing.md#promoted-applications)) is an administrator's
choice that one installed application's name, bundle ID and versions leave in plain text with each
exchange. **Promoted applications** on Settings › Data Sharing lists each choice with what the next
exchange does with it (`GET /api/system/data-sharing/promotions`: `paused` for the whole list,
`held` and `excludedBy` per title), a refusal is shown as the server's sentence, and the audit log
has `sharing.promotion.added` and `sharing.promotion.removed` for each act. Nothing here needs a log.

1. **There is no Promoted applications section on Settings › Data Sharing.** The area is off and
   nothing is promoted. An administrator turns on **Promote applications** under Settings › Feature
   Flags, then reloads the page. A role without the system read permission does not see Data
   Sharing at all.
2. **The section says nothing below is being sent.** It names which of three things stops every
   promotion, and each has one fix:
   - *Promoting is switched off under Settings › Feature Flags…* → turn **Promote applications**
     back on. The choices were kept; the flag stops the sending, and Withdraw still works.
   - *COMMUNITY_SHARING=false is set…* → the environment override stops every exchange. Remove
     the line from the `.env` beside `docker-compose.yml` and recreate the container (§5 step 6
     has the same override for the exchange as a whole).
   - *Sharing is off for this organization…* → choose **Share keys only** or the reveal tier
     under Participation. A promotion needs an exchange to ride, and either tier sends one.
3. **One row reads *Held back*.** The rest are leaving; this title is not.
   - *…it matches the excluded pattern …* → the exclude list wins over a promotion. Remove that
     pattern under Excluded bundle IDs to send the title, or withdraw the promotion to agree
     with the pattern.
   - *…no Mac has it installed now* → there is no version to state, so nothing is sent. It
     resumes by itself when a sweep finds the title again. A renamed application is a different
     title (the key hashes the name): promote it under its new name.
4. **Promote was refused.** The sentence under the heading is the server's, and nothing was stored.
   - *…promoting applications is switched off…* → step 1.
   - *…no device in this organization has that application installed now, or it has no bundle
     identifier* → only an installed title with a bundle ID can be promoted. Reload the page and
     choose from the list, which is read from inventory as it is now.
   - *…matches the excluded pattern …* → step 3's first case, before the click instead of after.
   - *…200 applications are promoted already…* → withdraw one first. The limit is per organization.
   - A 403 → promoting and withdrawing need the system write permission, like the tier.
5. **The row reads *Sent by name* and the preview shows no `promotions`.** The preview is the body
   as it was when the button was pressed. Press **Show the payload** again.
   The array lists each promoted title once, with one `versions` row per installed version and
   platform. Still absent, with the row reading *Sent by name* → report it with the listing's JSON
   and the preview (§8); the two are built from the same rows and must agree.
6. ***Last exchange* says *promoted applications shed*.** The collector answered `413`: the request
   with the names was larger than it accepts. The run gave up the names and sent the snapshot,
   which is what the share-log row's `promotionsShed: true` records beside the body it had
   assembled. It repeats each day until the body fits: withdraw promotions you no longer need. A
   fleet whose snapshot alone is refused is §5 step 6, not this.
7. **It is being sent, and Posture › Vulnerabilities still reads *Outside the corpus* for it.** A
   promotion is a contribution, not a request with a status: the title is assessed here when a
   published release covers it, and this instance cannot see the service's side of that. Nothing
   on this instance is wrong. Where a tracked answer is wanted, **Request coverage** on Posture ›
   Vulnerabilities opens a case that has one (§21).

## 27. "The Fleet catalog tab is missing, empty, or says its last check did not get an answer"

**Devices › Applications › Fleet catalog** opens on **Migration review**, the installed apps on the
Macs in the device filter against Fleet's and Jamf's catalogs (step 12). Its other view, **Fleet
titles**, lists the Mac apps Fleet maintains beside what this organization has installed
([`fleet-catalog.md`](fleet-catalog.md), #794); steps 2 to 10 are about it. Fleet's list is one copy
for the whole instance, read from Fleet's public repository on GitHub once a day, and only
while the **Fleet catalog (maintained apps)** flag is on. No credential of yours is involved, so
nothing here is a permissions problem in Jamf.

1. **The tab is not there.** The flag is per organization and ships off. An administrator turns
   on **Fleet catalog (maintained apps)** under Settings › Feature Flags, and the tab is listed
   at once. Its address opened with the flag off reads *The Fleet catalog is off*, which is this
   step. *This area could not be checked* is not: the flags themselves could not be read, so
   reload, and if it stays, §4.
2. **The tab says *Fleet's catalog has not been read yet.*** No check has run since the flag was
   turned on. The scheduled check looks at twenty past each hour. **Check now**, for an Analyst
   or an Admin, reads the catalog at once; the first read fetches every title and takes about
   fifteen seconds. If an hour passes with no press and it still has not been read, see whether
   any process has the scheduler: `docker compose logs app | grep scheduler_enabled`. A web-only
   process (`SCHEDULER_ENABLED=false`, [`operations.md`](operations.md) §7) never checks on its
   own; **Check now** still works there.
3. **The status line says *The last check, …, did not get an answer.*** The sentence under it is
   the whole reason, and the titles read before it are still listed, as of the date the line
   gives. The same sentence is in the container log:
   `docker compose logs app | grep "Fleet catalog check failed"`. A failed check is tried again
   within the hour. By how the sentence opens:
   - *api.github.com refused the request* → GitHub's limit for requests without a sign-in, 60
     an hour for each address, shared by every instance and every other tool behind the same
     address; an update check draws on it only when `UPDATE_CHECK_URL` names GitHub (§10). One refusal needs nothing. Refused every
     hour means many things share this address: leave the flag on only where the tab is used.
   - *raw.githubusercontent.com refused the request* → GitHub slowed file reads from this
     address part-way through. The sentence says how many manifests were read and kept; the
     next check reads the rest.
   - *No answer from …*, or *… answered 502* (or another number) *…, where GitHub answers 200*
     → this container cannot reach GitHub, or something in between answered for it. From
     inside the container:
     `docker compose exec -T app python -c "import urllib.request as u; print(u.urlopen('https://api.github.com', timeout=5).status)"`
     prints `200` when the way out is open. Anything else is DNS, a proxy or an egress
     firewall between the container and `api.github.com` and `raw.githubusercontent.com` on
     port 443. An air-gapped instance stays in this state for as long as the flag is on; turn
     the flag off.
   - *… resolves to …, so this container did not dial it* → the container's DNS or hosts file
     answers one of GitHub's names with a loopback or link-local address. Fix the resolver;
     the product will not dial those addresses under any name.
   - *… with a body that is not JSON*, or *… with a redirect* → something answered in GitHub's
     place: a captive portal, a proxy's sign-in page. The command above shows what the
     container gets.
   - *GitHub answered, but …* → GitHub was reached and what it returned is not the catalog
     this build reads: the folder is gone, it holds no Mac manifest, or GitHub cut its listing
     short. Fleet has changed how it publishes the catalog. Update LoonInspect; on the latest
     release, report it (§8) with the sentence, and turn the flag off to stop the hourly retry.
4. **The check answered and the table is empty.** Read which sentence the table shows.
   - *Fleet lists … Mac apps, and none is on a Mac the device filter above selects* → the
     catalog is there and nothing matched. Widen the device filter above the table, or press
     **Clear filter**, which selects every current Jamf Mac; then untick **Only titles installed
     here** to see the whole catalog.
     A title matches an installed app by its exact bundle ID, on Macs only, so an organization
     with no device sweep yet matches nothing (§1). For one title you know is installed,
     compare its bundle ID under Devices › Applications with the tab's, letter for letter:
     `com.Example.App` is not `com.example.app`.
   - *No installed title matches this search* → the search missed among installed titles;
     untick the box to search the whole catalog.
   - *Nothing to list yet: no check has been able to read Fleet's catalog* → every check so far
     failed; step 3.
5. **A count under *Macs behind* or *Macs in scope* looks wrong.** A Mac is behind when any copy of the app on it
   is older than *Fleet's latest*, compared on the numbers in the version string. So a Mac with
   a second, stale copy is behind; a Mac on a build newer than Fleet lists is not; and *Fleet's
   latest* is what Fleet last recorded, which can trail the vendor by a day or more. Whether a
   finding follows from a version is not this tab's question: it judges nothing but older or
   not.
   - *Macs with app* and *Macs behind* count every Mac the organization has collected. *Macs in
     scope* counts only the current Jamf Macs the device filter above selects, so it is never
     more than *Macs with app*, and it can be lower even with no filter applied: departed and
     non-Jamf Macs count only under *Macs with app*. A release and its ESR channel share a
     bundle ID, so they count the same Macs.
   - *Unknown* under *Macs in scope* → Fleet listed the title after the counts for the filter
     were read. **Check now** reads them again; otherwise, reload the page.
6. **The status line lists *Unread Mac titles*.** Read the full list on **Fleet titles**, or
   in `state.detail` from `GET /api/fleet-catalog`. An unchanged check repeats every name.
   If a check failed, its sentence explains why (step 3). A failure that leaves the titles
   as held keeps the previous list. A check cut short after updating titles also names the
   manifests waiting for the next check.

   A completed check can skip a manifest or an index entry this build cannot read, or a
   title the file listing and the index disagree about. Each skipped title keeps its
   previous copy, or stays unlisted if it is new, until Fleet changes its catalog. If an
   older build left a partial snapshot with an incomplete list, **Check now** or the next
   scheduled check recovers the names when it finishes the listing.

   - *unrecognized Mac manifest path* or *unrecognized Mac index entry* among the names → Fleet
     listed a Mac title in a form this build cannot read. Update LoonInspect. On the latest
     release, report it (§8) with the sentence.
   - *Fleet catalog is unread or incomplete; absence cannot establish lack of coverage.* under a
     saved patch plan's **Open review items at plan creation**, or in its PDF → the plan was
     built while the titles held were unread or partial, so it drew no conclusion from Fleet:
     a Fleet title it found is listed for identity review, and no Fleet version became its
     target. A saved plan keeps the item. Once a check finishes with a complete
     catalog and the list clears, build a new plan (§30). Until then, check the app's
     Fleet title by hand with its **Fleet source** link on this tab; a title the tab does not
     list is not proof that Fleet has none.
   - A plan shows that item while the status line carries no sentence → the instance was
     upgraded to 1.3.0 after its last check, and the upgrade marks a catalog that had been
     read as partial, once. The next scheduled check, within the hour, or **Check now**
     clears it, reading only the manifests the instance lacks. If the line reads
     *Fleet's catalog has not been read yet*, that is step 2; *did not get an answer* is step 3.

   **Migration review** and an app's page say *Fleet’s catalog was read only in part, …* (step 12)
   for any of three reasons, and the report they read does not say which (#942). The status line
   on **Fleet titles** does, for two of them:
   - *The last check, …, did not get an answer.* → a check stopped after reading some titles,
     or failed while the held titles were already partial. Follow the failure's sentence in
     step 3 and read the names under *Unread Mac titles*.
   - *Unread Mac titles* under a check that got an answer → this step, from the top.
   - Neither, under *Checked …* → the upgrade to 1.3.0, the last case above.
7. **Turning it off.** With the flag off for an organization, its tab is gone and the API
   answers it no titles. Once no organization on the instance has the flag on, the instance
   stops asking GitHub. The titles it held stay in the database and are brought up to date by
   the first check after the flag is turned on again. The version history stops being read at
   the same moment (step 8), and what it held stays.
8. **The version history line is not moving, or says *Paused until …*.** The history of each
   title installed here is read from Fleet's commits in the background (#838,
   [`fleet-catalog.md`](fleet-catalog.md#version-history)): one title at a time, about two
   minutes apart, the most-installed first, so *Version history: 12 of the 140 titles installed
   here read* climbs by twenty to thirty an hour at best. It reads only while the flag is on for
   some organization, only titles on a Mac in such an organization, and only after the daily
   check has read the catalog (step 2). The line counts the whole organization, whatever device
   filter is applied above the table.
   - *Paused until …* → GitHub said 20 or fewer of this address's 60 requests an hour were
     left, and the history leaves those to the daily check, **Check now** and every other tool
     behind the address. It carries on by itself at the time given. Paused every hour means
     something else behind this address spends GitHub's allowance: another instance, or a CI
     runner or script on the same network. `docker compose logs app | grep "version history"`
     shows each title it read and what it cost.
   - Not moving and not paused → `docker compose logs app | grep "version history"`. No lines at
     all after the flag was turned on: the process has no scheduler (step 2's
     `SCHEDULER_ENABLED`), and a title's **Read history** still works there. A line *could not
     run* names the database: §4.
9. **The status line says *The last version history read, … did not finish.*** The sentence
   after it is the reason, and it is one of the daily check's (step 3 has each, by how it
   opens). The background pauses for a quarter of an hour and then reads a different title:
   the one that failed waits an hour, so a single manifest GitHub keeps refusing never holds up
   the rest. Nothing is marked read and nothing already held is removed, so once the cause is
   fixed every title is read. The same sentence every quarter of an hour for different titles
   is a cause outside the instance (a proxy, an egress rule); the same title every hour is that
   title, and its sentence names the manifest.
10. **A title's history leaves out a version, or the last column says *Not dated*.** A version
    is listed only where Fleet's commits show it arriving: replacing another version, or the
    title's first change. The title's history says why one is missing: a manifest this build
    could not read at some change (the version after it is left out), or a history longer than
    the read's thousand changes (its oldest version is left out). A version that left and came
    back shows the move this instance saw, not its first arrival. Nothing to do; **Read again**
    cannot see further than the commits do. The dates are when Fleet's catalog
    took each version, hours to a day after Homebrew and the vendor, never before.
11. **An app's or a title's migration detail is refused, or its `impact` is null.**
    `GET /api/fleet-catalog/migration/apps/<appHash>` and `…/titles/<slug>` answer for the Macs
    the device filter (`deviceScope`) selects ([`fleet-catalog.md`](fleet-catalog.md), *Migration
    detail*). By the refusal:
    - *Fleet's catalog is not read while the Fleet catalog flag is off for this organization.*
      (409) → step 1.
    - *No Mac the device filter selects has this app in its inventory* (404) → the filter's
      connection, a contact or inventory window, or another condition leaves out every Mac with
      the app. Widen or clear `deviceScope`; **Devices › Applications › Installed** under the same
      filter lists the app once a selected Mac has it. An app removed from every Mac answers this
      under any filter.
    - *Fleet's catalog, as this instance last read it, holds no Mac title …* (404) → the copy this
      instance holds has no such slug; a title Fleet stopped listing is removed with its history.
      **Check now** reads the catalog again (steps 2 and 3).
    - *Fleet's version history, as this instance holds it, does not list …* (422) → `targetVersion`
      is neither Fleet's latest nor in the title's history. Leave it out for the latest or choose a
      listed version; **Read history** reads it again (step 8; step 10 for a version it leaves out).

    With `impact: null`, `impactUnavailable` names why: `catalog_incomplete`, the snapshot is
    partial or unread (steps 2, 3 and 6); `no_fleet_title`, no Fleet Mac title has the app's bundle
    ID (compare them as step 4 does); `identity_review`, the app has no bundle ID, two Fleet titles
    share it, several Jamf Patch titles match it or a match rests on an extension attribute
    (`jamfTitles` lists the matching titles this instance has synced, so an app naming titles it has
    not synced reads `identity_review` with `jamfTitles` empty; settle the title under
    **Devices › Applications › Jamf Patch**); or
    `unordered_target`, the target holds no number (choose a numeric version from the history; a
    qualified one such as `2.0-beta` is answered, counting each Mac it cannot order as unknown).
12. **Migration review is empty, or a sentence stands above or in place of its list.** It counts the
    Macs the device filter above it selects, every current Jamf Mac when none is applied
    ([`fleet-catalog.md`](fleet-catalog.md#migration-review)); **Fleet titles** reads the same report, so the sentences beside **Retry** show on both views. By the sentence:
    - *No current Jamf Mac is on record for the filter’s Jamf connection, so there is nothing to review. Apps appear here once a device sweep collects a Mac.* → §1.
    - *No Mac matches the device filter. Widen or clear the filter.*, or beside **Retry**
      *The device filter is invalid. Check each condition or clear the filter and try again.*
      → **Clear filter** in the device filter above, then §30.
    - *The Macs in the device filter have no installed apps on record. Installed Apps, with the same filter, shows what their last sweep collected.*
      → **Installed Apps** under the same filter. Apps there and none here is §8.
    - *No installed app matches this search and Show choice. Clear the search or choose All installed apps.* → as it says.
    - *The installed apps for this device filter could not be read. Check connectivity and retry; this does not mean no app needs review.*
      → no answer came: reload the page, and if it stays, §4. *Insufficient permissions* beside
      **Retry** instead → the account lacks `app:read` or `device:read`, which every built-in role holds.
    - *Fleet’s catalog was read only in part, so a title or release channel may be missing. The Fleet catalog’s status line says why when the last check did not get an answer or left titles this build could not read. When it says neither, the upgrade to 1.3.0 marked the catalog for one more read, which the next scheduled check, within the hour, or Check now finishes (troubleshooting.md §27 step 6).*
      → the status line on **Fleet titles**, read as the end of step 6 says. An app's page shows the
      same sentence above **Installed builds**.
    - *Fleet coverage is unknown: Fleet’s catalog has not been read yet. The Fleet catalog’s status line says why.*
      → the status line on **Fleet titles**: steps 2 and 3.
    - *Jamf Patch coverage is unknown: no Jamf Patch titles are synced yet, so no app is counted as outside both catalogs. Open Devices › Applications › Jamf Patch and press Sync now.* → §6.

    *Unknown* beside **Outside both catalogs** is not zero: an app is outside both only once Fleet's
    catalog is read whole and Jamf Patch titles are synced, and the sentence above says which is not.
    In a row, *Coverage unknown* → open the app, whose page says why (step 13); *No exact comparison* → no build behind
    Fleet's latest could be compared finding by finding (the corpus is off, a version is outside it, or a list is capped): §5.
13. **An app's or a title's page shows a sentence where you expected its evidence.** A name on Migration review or
    **Fleet titles** opens its page with the list's query, which reads step 11's detail for the same device filter. By the sentence:
    - *This Fleet catalog record could not be read. Retry, or reload the Fleet catalog list; if the list fails too, the instance is not answering.*
      → reload the list; if it fails too, step 1, then §4. *The Fleet catalog is off for this organization.* is step 1, and any other
      sentence beside **Retry** is the server's own refusal: step 12 for the device filter's, step 11 for the rest.
    - *No Jamf Patch title could match: the Jamf Patch catalog has not been synced. Open Devices › Applications › Jamf Patch and press Sync now.* → §6.
    - *Jamf Patch matching has not finished for every record here. The next device sweep finishes it, or Sync now under Devices › Applications › Jamf Patch.*
      → the next device sweep, or **Sync now**.
    - *No Jamf Patch title this instance has synced matches these installations.* → search **Devices › Applications › Jamf Patch** for the app
      with *Only titles with devices* unticked. No title there means Jamf publishes none for it; a title there that matches none of these Macs is §6 step 6.
    - *Several channels or identities can fit the inventory evidence. Confirm the intended channel before planning an update.*
      → open each title under **Fleet channels** and compare its manifest and history with the installed build.
    - *Fleet coverage is unknown: the inventory reports no bundle identifier for this app, and Fleet titles are matched by bundle identifier.*
      (the header reads *Bundle identifier unavailable*) → the **Application record**, for what the Mac reported.
      *Fleet coverage is unknown: Fleet’s catalog has not been read whole, so a title for this app may be missing.* → steps 2, 3 and 6.
    - *The Fleet catalog has no matching macOS title for this inventory identity.* → compare bundle IDs letter for letter, as in step 4.
    - *No matching installations were observed in the selected scope.* on a title page → widen the scope on the list and open the title again.
    - *This history has gaps, so these counts cover only the versions it could date. The read's status under this chart says why.* → step 10.
    - *No dated version matches this search.* → clear the search; step 10 explains an undated version.
14. **An app's or a title's page gives a verdict, findings or observed upgrades that read wrong.** The header's verdict line and
    **Patching policy** are Migration review's words for the same app, judged against Fleet's latest version; a build's patch-rule
    verdict is the Jamf Patch title page's (§23). How often Fleet updates the title is under **Detection and policy evidence**, what
    the vulnerability corpus holds for each installed build under **Findings on installed builds**, and the upgrades the change log
    recorded at the foot of **Installed builds**. By the sentence:
    - *How often Fleet updates this title is unknown until its release history is read.* → step 8; **Read history** on the same page
      reads it now, for `patch:catalog-sync`.
    - *Vulnerabilities: not assessed* under **Findings on installed builds** → §5 steps 1 and 2; *Outside the corpus* → §5. The counts
      are distinct builds on the Macs in the device filter, so a build on 500 Macs counts once where Installed Apps counts 500.
    - *Each Mac keeps its own copy of a build’s answer, which the hourly refresh brings up to date, so for up to an hour after a corpus release or a sweep these counts can differ from the verdict above.*
      → right after a corpus release or a device sweep, the findings can read *Outside the corpus* or count a build under *Unassessed builds*
      while the verdict line or **Patching policy** already counts a finding, or the reverse. The two read different copies of a
      build's answer, the findings each Mac's and the verdict the build's own; they agree after the hourly refresh, and **Sync now**
      under Devices › Applications › Jamf Patch runs it at once (`patch:catalog-sync`). Still apart after that: §5 step 3.
    - *0 recorded version changes on 0 Macs in the last 90 days.*, under it
      *A 0 here can mean the change log is not recording applications (Settings › Change tracking), and a change log kept under 90 days counts only the days it keeps.*
      → Settings › Change tracking: *High only* records no application changes; *High + normal*, the default, does. A Mac's changes
      count from its second sweep, and only Macs the device filter selects count, so widen or clear the filter.
      `CHANGE_LOG_RETENTION_DAYS` set between 1 and 89 leaves fewer days to count, whatever the sentence's 90 says (§24 step 1 prints the value).
    - *No recorded upgrade on these Macs in this window could be paired with a version Fleet’s history has dated.* → the history on the
      same page says *Not read yet* (step 8), or the versions the Macs moved to are ones it could not date (step 10). Versions that are
      not plain dotted numbers, a short version that disagrees with the version, and a first upgrade recorded before Fleet dated the
      version are left out on purpose ([`fleet-catalog.md`](fleet-catalog.md#observed-upgrades)).
    - *Upgrade timing is measured only for an app matched to one Fleet title.* → the header says why, and step 13 routes it: several
      Fleet channels or Jamf Patch titles fit (open the intended one under **Fleet channels**), Fleet's catalog was not read whole
      (steps 3 and 6), or no Fleet title carries the bundle ID (step 4).
    - No **Build a patch plan for these Macs** → it needs `patch:plan-write` (Admin, Analyst) and a Mac in the device filter with the
      app. The plan opens with the page's device filter (§30).
15. **An app's page cannot compare a target version, or a build's row reads wrong.** **Compare a target version** counts the Macs in the
    device filter with the app (**Matched Macs**) as **Below target**, **At or above target** or **Version unknown** against Fleet's latest
    version, or the one a **Compare** under **Fleet release history** chose (step 11's detail, asked for that version). **Vulnerability and
    policy evidence** gives each older installed build what that version changes and its patch-rule verdict. By the sentence:
    - *Could not compare this target.* over *No reason came back. Retry; if it fails again, the app container’s log shows the request and its error.*
      → `docker compose logs app --since 10m | grep fleet-catalog/migration` lists each request with its `status_code`. A `500`, or a
      `"message": "request failed"` line, carries the error: report it (§8) with those lines. No line at all: the request never reached
      this instance, so look at a proxy, or the network between the browser and the instance.
    - *Could not compare this target.* over *The Fleet catalog is off for this organization.* → step 1. Over any other sentence → that
      sentence is the server's own refusal: step 11.
    - *Device impact is unavailable: Fleet’s catalog is not completely read. It returns after the next complete check.* → steps 2, 3 and 6.
    - *Device impact is unavailable until this app’s identity is reviewed: …*, or in a row *Identity requires review* or *Not judged until
      this build’s identity is reviewed: …* → check each of the four causes step 11 lists. The header's sentence (step 13) singles out
      only a missing bundle identifier, and a row can read *Identity requires review* under a header that names one Fleet title. Fleet
      channels that share a bundle identifier are compared on no page, a channel's own included: inventory cannot tell them apart.
    - *Device impact is unavailable: Fleet’s version … cannot be ordered against installed versions. …* → **Compare** a dotted release under
      **Fleet release history**.
    - *No Fleet title matches this app’s bundle identifier, so there is no target to compare against.* → compare bundle IDs as step 4 does.
    - *No comparable older build in this scope.*, *… cannot be ordered against … left out of this table.* or *Finding IDs are capped. Only
      the change in total can be compared.* → nothing to fix: no build is older than the target, the unordered ones' Macs count under
      **Version unknown**, or a build has more findings than its ID list keeps.
    - A verdict in the Jamf Patch title page's words → §23; the rule line under it (*Title-specific rule* or *Organization default rule*)
      opens that title. A row out of policy by its releases limit shows no due date: the one sent is the days limit's, which can be ahead.
    - *Not judged: no Jamf Patch title matches this build.* → **Devices › Applications › Jamf Patch**, and §6 if that table is empty.
    - *Installed build outside corpus*, *Target build outside corpus*, *Corpus unavailable* or *Vulnerabilities: not assessed* → §5.
16. **An app's page says where to start a pilot, or shows no *Plan a Fleet pilot*.** The line under the header counts the Macs in the
    device filter with the app against Fleet's latest version, whatever target **Compare a target version** shows, as that panel's
    **Below target** and **Version unknown** do for Fleet's latest (step 15). With no such Mac, or no device impact (the panel or the
    evidence says why, step 15), there is no line. By the sentence:
    - *Start the pilot with the … in-scope Macs below …* → the same Macs as **Below target** for Fleet's latest; a count that looks
      wrong is step 15. A Mac counts as updated once Jamf's inventory reports the new build and a device sweep here has read it, so a
      pilot install shows only after that.
    - *No in-scope Mac is known to be below …, but … cannot be ordered against it. …* → open **Installed builds**: the versions meant
      are those with no numeric order. They count under **Version unknown** (step 15), and nothing in this instance can order them.
    - *Every in-scope Mac with this app is at or above …* → nothing to do until Fleet's catalog takes a newer version; step 2 says
      when it reads.
    - No *Plan a Fleet pilot* on an app's page → it shows only under the header's *One Fleet title matches this app’s bundle
      identifier.* or *The Fleet catalog has no matching macOS title for this inventory identity.* Under any other sentence, step 13
      routes it, and step 11 lists the identity causes. A title's own page always shows it.
    - A link under *Plan a Fleet pilot* no longer opens → Fleet or the tool's maintainers moved the page. Report it (§8) with the link.
17. **Migration review shows no *Migration briefing*, or the briefing reads wrong.** The panel sits under the list's table and sends
    nothing until **Generate briefing** is pressed ([`ai-layer.md`](ai-layer.md#fleet-migration-briefing-v140)). *… chose these counts
    to lead with.* means the provider picked; every line under it is the report's own count for the Macs in the device filter. By what
    the panel shows:
    - No panel → it needs AI features, AI-inference consent and a saved provider, the Prompt bar's switches. Settings › AI's line
      *Changes Prompt bar: hidden — …* names the one that is off (§11 step 1), and consent is granted on Settings › AI, not on
      Settings › Data Sharing. `curl -s -b jar "$BASE/api/fleet-catalog/briefing"` answers `available`, and a `reason` when it is false.
    - *The migration briefing could not check its settings: …* or *The migration briefing could not be prepared: …* → the reason
      follows the colon, and `docker compose logs app --since 10m` has the error. A reason, or a sentence in their place, that names
      the Fleet catalog flag, AI features, consent or a provider is the server's refusal, and the fix is that switch (step 1, §11 step 1).
    - *The AI provider did not answer, so the report’s first counts are shown (…). Settings › AI has its test box.* → the text in
      brackets is the provider's own reason, which §11 step 2 routes; **Send** in that test box tries the same card.
    - *… answered, but not with counts this page can use, so the report’s first counts are shown.* → **Generate briefing** again, or
      pick another provider.
    - *Nothing to rank: apart from their count, the Macs in the device filter show none of the six things a briefing weighs, so nothing was sent.*
      → nothing left this instance.

    Each briefing sent writes a share-log row on Settings › Data Sharing: feature `fleet_catalog_briefing`, the codes that left as its
    fields, and the model. The audit log records `ai.fleet-catalog-briefing.sent`, and AI Activity counts the call under *Fleet
    migration briefings*; work there falling behind or stalled is §28's
    [*AI Activity: missing usage or work falling behind*](#ai-activity-missing-usage-or-work-falling-behind).

Still wrong after these: report it (§8) with the status line's sentence, the *Fleet catalog*
and *version history* lines of the container log, and the build.

## 28. "Support does not show the Mac app version or build"

Open **LoonInspect → About LoonInspect** and compare its version and build with
**Settings → Support**. The sidebar shows the app release; Support keeps the app version,
app build, and backend build separate, and Copy includes all three.

- **Not recorded** means this package did not include that app field. Use the value in About
  LoonInspect in the report, together with the backend build. Do not infer a release from the
  backend's date-plus-commit stamp. A newly packaged app includes the fields.
- A blank build block means Support has not read the running service's identity. Check that
  LoonInspect is running and reopen Support. If it stays blank, include the About values and
  that failed read in the report. For a container, include the deployed image tag instead.

### Missing macOS adoption or eligibility evidence

Open Posture → macOS and select the reporting date in UTC. Counts carry the latest retained inventory forward for each Mac. The device history shows when Jamf reported each version and build. A blank interval before the first observation has no inventory evidence. Check that the collection reads Hardware and Operating System.

The release markers and hardware catalog use the [SOFA macOS feed maintained by Mac Admins Open Source](https://sofa.macadmins.io/). The SOFA timestamp identifies the local compatibility catalog used for the selected day. An administrator can refresh the catalog on the macOS page. Check outbound HTTPS to sofafeed.macadmins.io and write access to SOFA_CACHE_DIR if refresh fails. Historical days before the earliest retained catalog have unknown eligibility.

### Recent Jamf activity and daily coverage

In Connections → Collections add a **Recent Jamf activity** collection. Set the same device filter, sections and extension attribute quarantine as the daily crawl for comparable results. Each quarter-hourly poll catches up from the last fully successful window, with a two-minute overlap. The first window covers the preceding 17 minutes. If a poll fails, check its run log for Jamf version privileges, unsupported filters, paging or rate limits. The daily sweep keeps its own schedule.

Open **Daily coverage** beside the daily crawl. A covered miss means the crawl first recorded a changed section with an inventory report time inside a completed, comparable poll window. Jamf can expose that inventory later than its report time. Open the poll or crawl log and the device history to investigate. Pending, failed or partial crawls have incomplete coverage. A baseline, a contact without changed inventory, and an uncovered time interval each have a separate meaning. A section is compared with its last read, as the change log does, so an applications-only webhook between two crawls does not turn the sections it skipped into *Different scope*. A section no read in the last 64 spans held still is.

### AI Activity: missing usage or work falling behind

Open **Overview → AI Activity**, or **Settings → AI Activity**. Its historical range is
UTC, inclusive, and limited to 90 days. **Live workload** always describes the current
15-minute interval; changing the historical range does not change the live interval.
The view requires `system:read`; it remains readable with AI disabled so retained
history and the disabled state are available. Provider setup and inference keep their
existing permission, feature-flag and consent checks.

1. **Check freshness first.** Read the live as-of time. A failed read, or a reading this
   browser received at least 45 seconds ago, is measurement unavailable, not a healthy
   empty queue. Use Refresh, then check the
   app/API connection and `docker compose logs app`. A server warning beginning
   “AI usage could not be saved” means some metadata was lost; its parenthesis says why.
   “the write took longer than 2 seconds” means database load or latency: check the
   database's health and response time. Any other text there is an error type, such as
   `ProgrammingError`: check that startup migrations completed, and if they did, report
   the error type with the line's `stack`. No prompts or response bodies belong in that warning.
   A recovered write preserves the gap marker. Historical periods intersecting the
   known gap remain marked incomplete; the live verdict recovers after a complete
   subsequent 15-minute interval. A process that dies before persisting a failure
   marker cannot report that lost measurement later.
2. **Check whether work can run.** Not running means AI or inference consent is off,
   or nothing is processing inventory work: the container answering has
   `SCHEDULER_ENABLED` off, an inventory summary has waited over two minutes, and no
   inventory attempt has started for five. A web-only container beside one that runs the
   scheduler shows the other verdicts while that one starts attempts. Read
   `scheduler_enabled` on each container's `starting` line,
   `docker compose logs app | grep scheduler_enabled`; one must say `true`. No provider configured
   means an administrator must save and test one in Settings → AI. The panel states
   which condition applies. Read-only operators ask an administrator to change setup.
3. **Read the evidence behind the verdict.** Backlog growing means there is waiting
   work and more logical arrivals than useful completions in the same complete
   15-minute interval. Work waiting too long means the oldest waiting age exceeds
   120 seconds. Check provider tests, worker availability and FM's shared local lane.
   Work appears stalled means active work exceeded its declared deadline; verify the
   worker and provider before retrying. Interactive work stays visibly stalled for a
   120-second grace after its deadline. Restart a stopped worker and keep scheduled
   maintenance enabled: it then expires abandoned interactive work in bounded batches,
   records unfinished attempts as interrupted, and clears their active counts. It does
   not retry inference. Missing dispatch/duration evidence after a crash stays unknown.
   Inventory jobs retain their existing lease/expiry recovery. Reclaiming a lease
   records an unfinished prior attempt as Interrupted before retrying or dropping the
   job; recorded dispatch is preserved, while lost request durations stay unknown.
   The initial partial interval says Collecting a baseline. A queue count alone is not evidence of overload, and no ETA is inferred.
4. **Separate attempts from useful work.** Rate limits mean a 429 refusal; inspect
   provider capacity/reset and inventory retries. Authentication/access refusals call
   for checking the configured credential and provider permissions. Request timeouts
   call for checking provider availability and response time. A waiting timeout means
   no request was handed to the HTTP transport. Unusable replies were rejected by the
   requesting feature. Expired inventory work needs fresh inventory; it is not silently
   counted as completed. An answered attempt is useful only when its feature accepts it.
5. **Read coverage before comparing totals.** A retry adds an attempt to one logical
   job. A cache hit adds useful work but no provider dispatch. A selected fallback is
   marked on its actual attempt; it does not manufacture an extra call. Historical
   attempt totals/trends use the UTC day of finalization. Logical arrivals use arrival
   time; completions, cache hits, skips and failures use their terminal time. A job
   arriving before the range can finish inside it. Work filters include matching attempts, so a job
   may have a successful final outcome after its selected failed attempt.
   Tokens/provider execution time omitted by the provider are unknown, with reporting
   counts shown; a reported zero is a measured zero. Wait, HTTP request and total times
   are separate averages in milliseconds. Old daily records lack those boundaries and
   useful-result/dispatch information; no latency percentile is derived from sums.
6. **Check attribution and unmeasured work.** Current configured services are separate
   from service names saved with historical attempts. An administrator can set a safe
   service name/type on the compatible-provider card. Renaming/changing its endpoint
   creates a new service identity. Unsaved test calls have a separate opaque identity
   labeled “test endpoint,” even when testing the same address as a saved service.
   Existing ambiguous daily rows stay legacy/unknown;
   a model name does not prove OpenAI. Patch investigations show current source-research
   activity separately, with partial coverage before inference. Model discovery/control
   calls, requests refused before inference, unchanged inventory that creates no job,
   and other clients using the provider are outside the inference totals. A process
   running an older version can contribute daily totals without granular live facts.

No calls in a readable selected period differs from no matching filters; reset filters
or choose a range at/after the first measured date. Granular history begins when the new
recorder first saves data. The 90-day retention applies to metadata, including when AI
is off; the existing scheduled maintenance must be running to prune it. See
[AI Activity](ai-activity.md) for field definitions and coverage.

### Ollama model selection

On the OpenAI-compatible card in Settings → AI, enter the Ollama endpoint ending in /v1. Existing cards use their pinned model. Choose **Prefer a loaded compatible Ollama model**, enter the model tags in preference order, then preview. The installed list comes from /api/tags. The running list comes from /api/ps. LoonInspect checks the completion capability with /api/show and chooses the first compatible preference, then tries remaining loaded names in alphabetical order. Preview shows the model and reason before sending a test. Save the card to apply the same choice to interactive features and background summaries.

If no compatible model is loaded, load a chat-capable model or explicitly set a fallback on the card. A selected fallback may cause Ollama to load that model. If discovery is unavailable, a configured fallback can still be requested on the same endpoint. Check the URL, reverse proxy routing for /api/ps and /api/show, credentials and consent. The usage view records the concrete model requested and the model reported in the reply.

## 29. "Codex or Claude cannot use LoonInspect"

Start in **Settings → AI connections**, with the intended organization selected. The
[MCP runbook](mcp.md) has the Mac and hosted setup. Choose the step matching the refusal:

1. **The page is absent, or AI features/MCP access is off.** Viewers cannot create
   connections. An administrator must enable **AI features** in **Settings → Feature
   Flags** and separately choose **Allow AI connections** for this organization. The
   community-sharing and AI-inference switches do not substitute for MCP consent.
2. **The active organization changed, or creating a token is refused.** Reload the page,
   confirm the organization, and choose an expiry from 1–365 days. Grant only capabilities
   your account currently holds. Create one token per assistant; an ordinary unrestricted
   API token does not become an MCP grant by being pasted into this page.
3. **The token expired, was revoked, or is not an MCP grant.** Check **Your AI connection
   tokens** and the owner's account status. Create a replacement with explicit capabilities
   and an expiry. For the Mac app, repeat the displayed pairing command with the same
   profile and paste the replacement at its hidden prompt. For HTTP clients, replace the
   credential in the environment or credential store that launches the client. Reconnect
   that client. Never paste the token into a support report or chat.
4. **The Mac helper says no usable Keychain credential was found.** Confirm that the
   profile in the client configuration exactly matches the pairing command, such as
   `codex`, `claude-code` or `claude-desktop`. Unlock the login Keychain and pair again.
   If the bundle does not contain the adapter, install a build that includes MCP support;
   changing the profile cannot add the missing executable resources.
5. **LoonInspect is not ready, restarted, or its local identity does not match.** Open
   LoonInspect, wait for its workspace, and reconnect the assistant. If the mismatch remains,
   quit and reopen LoonInspect once, then reconnect. Do not replace the generated runtime
   file or pin an old localhost port: the helper checks the current app's identity before
   sending a credential. If it reports that the runtime directory or file is not private,
   inspect ownership and sharing permissions on this user's LoonInspect Application Support
   directory. It must not be shared with other accounts. Follow §25 if the app itself will
   not become ready.
6. **Test connection succeeds here, but the assistant cannot connect.** This test checks
   the token, not the assistant's network or configuration. Check the configured command
   and profile for the local app, or the exact HTTPS endpoint for a server. Confirm that
   an HTTP client's launch environment contains the credential variable it references.
   Claude's cloud connector cannot reach this Mac's localhost or an ordinary private
   network address. Use local stdio for this Mac's app, or a reachable HTTPS server for a
   cloud connector. The bundled Mac helper does not proxy a separate hosted instance.
7. **Remote HTTPS, Host or Origin is refused.** Check the app/proxy TLS configuration and
   whether forwarded scheme headers are trusted only from the intended proxy. Configure
   `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` as JSON arrays naming the actual address,
   including a nondefault port when sent by the client, then recreate the app container.
   Defaults accept loopback. An HTTP 421 indicates a refused Host; an Origin refusal is
   HTTP 403. A proxy sign-in page, redirect or HTML response is not an MCP response: route
   the authenticated `/mcp` request to the app. LoonInspect has no MCP OAuth sign-in flow.
8. **A tool is missing, unavailable, or its arguments are invalid.** Recheck the token's
   selected capabilities and its owner's current role. Discovery hides tools outside
   that grant. A tool whose answer carries findings also needs **Read vulnerability
   findings**: with **Read applications and patch catalog** but not that one, a connection
   is offered no `list_applications`, `get_application` or `search_catalog`. Reconnect after
   changing access. For argument errors, use the tool's
   published schema: integer IDs and page sizes, dates with timezones, and returned app
   hashes or job IDs. Inventory sweep results use `jobID`; polling tools accept `job_id`.
   An MCP-only credential used against a normal REST URL is deliberately refused.
9. **The connection is busy or reached its per-minute limit.** Let current work finish;
   after a rate refusal, wait a minute before another call. Each backend process allows
   eight tools in progress, sixty tool calls per minute per token and at most six refresh
   calls. A patch-catalog refresh through MCP already in progress also blocks a second
   such refresh in that process. Repeated immediate retries do not make progress.
10. **A sync or refresh timed out.** Its outcome may be unknown. For inventory sweeps,
    inspect the connection's runs or use `list_runs`, `get_run` and `get_run_log` before
    another request. A running sweep is reused and returns `started=false`. Patch-catalog
    refresh is synchronous and has no job ID: inspect the Jamf/Fleet catalog status and
    its existing logs (§6 or §27). Its first read can take minutes; allow a 330-second
    client timeout if using it. Neither client cancellation nor timeout proves that an
    already-started write was rolled back. Do not configure automatic retries.
11. **The result is too large, or report pages seem inconsistent.** Reduce the query's
    page size or time window. Some full REST results are built before MCP slices a page,
    so a small page cannot bypass the source-response limit. For a large evidence report,
    narrow the window or use the existing UI's HTML export. Keep the first answer's
    reporting window on subsequent pages; these are live reads, not a frozen export.
    Read the pagination scope: fleet totals cover the full report, while device details
    can describe only the returned interval page. Missing assessment remains unknown,
    not zero findings.
12. **A patch plan, patch delay, attribute, group or device tool refuses in a sentence of its own.**
    For these tools a refusal can mean something narrower than the general sentences say, so
    the tool words it. The route's own sentence never reaches the assistant.
    - *The patch delay comparison is refused for this app, track, source or window.* The
      patch-policy data has not arrived, is old or was refused (§32). Or the data names no
      such app or track, the chosen source cannot date the track, nothing is left of the
      window, or the walk did not pass its check (§33). `list_patch_delay_apps` returns
      `feed.state`, the apps and their tracks, and each source's state word, and
      **Posture → Vulnerabilities → Patch policy** prints the sentence that says which.
    - *The patch-policy data changed while this page was read.* A page of CVE rows was read
      on either side of new data. Request the page again.
    - *This attribute's values are not available to this connection.* For an extension
      attribute, value charts are off for its definition: an administrator checks **Allow
      value charts** for it in **Devices → Attributes** (§35 step 2). For any other
      attribute, follow step 8.
    - *The attribute was not found in this organization.* The key is mistyped, or its
      definition is quarantined or was removed. `list_attributes` returns each key as the
      attribute tools take it.
    - *The group was not found on that connection.* A group ID belongs to its connection:
      `list_groups` returns `mdmConnectionId` and `id` as a pair. For a group that list does
      not have, or a group catalog read that Jamf denied, follow **A group is missing from
      Devices › Groups** in §15: it names the run-log lines and the Jamf API role's
      privileges to check.
    - *The patch plan was not found in this organization.* The ID is not one of this
      organization's saved plans. Check it with `list_patch_plans`, and check the
      organization selected in **Settings → AI connections**.
    - *No current Mac has this hostname or serial number.* `get_device` was given a `name`, and
      no Mac in the fleet today has it as its whole hostname or serial number. Only the case of
      A to Z is ignored, so `café` is not `CAFÉ` and `STRASSE` is not `Straße`. `list_devices`
      with `q` set to part of the name lists the Macs that hold it. A Mac that left the fleet
      is read by its `device_id`, which `list_devices` returns with `include_departed=true`.
    - *More than one current Mac has this hostname or serial number.* Two Macs in the fleet
      share the name. `list_devices` with `q` set to the name lists them: read the one meant by
      its `device_id`. The refusal names neither Mac, because an error is not recorded as a
      disclosure in **Settings → AI connections**.
    - *Too many Macs have this name inside their hostname or serial number to look it up whole.*
      `get_device` reads at most 1,000 Macs whose hostname or serial number holds the name.
      Find the Mac with `list_devices`, narrowed by its other filters, and read it by its
      `device_id`.
    - The assistant lists patch plans and has no `get_patch_plan` tool. Reading a plan also
      needs **Read vulnerability findings**, because a plan carries the finding counts it
      saved. Follow step 8.
    - A plan's `researchStatus` stays `running` long after `researchStartedAt`. The
      investigation stopped, and the tool's read changes nothing. Open the plan in **Patch
      Plans**: that records it as interrupted, and the investigation can be run again there
      (§30).
13. **The operation still cannot complete, or the helper reports an unsupported response.**
    Update the app and helper together and reconnect the client. Read the local backend
    log (**LoonInspect → Show Logs in Finder**) or `docker compose logs app`, using the
    request ID from the failure. If it persists, report it through §8 with the build,
    client name, tool name, time and request ID. Leave out tokens, raw tool results and
    fleet-identifying records. A disclosure entry records categories delivered to the
    client; it cannot identify which downstream model processed them.

## 30. Installed application patch plans

- **No applications match a device filter:** open **Devices → Applications → Installed
  Apps**, check the connection and All/Any condition choice, and remove conditions one
  at a time. Group IDs belong to a specific Jamf connection. Missing EA values, contact
  dates or group observations are unknown; a negative filter does not treat them as a
  confirmed non-match. Collect fresh inventory if the values are missing or stale.
- **An application disappeared while building:** the selected app no longer has devices
  in the applied scope. Refresh the list and select the current application identities.
  Existing saved plans retain the inventory snapshot from when they were built.
- **A row's next action is *Review pilot*:** a catalog source matches the proposed target
  and at least one installed build is below it. Work through the row's **Open review items
  at plan creation** and **Proposed Jamf rollout**, then record the pilot Macs and what
  counts as success under **Pilot scope and success criteria**.
- **A row's next action is *Find target* or *Verify identity*** (in the PDF, the plan
  status *investigation required* or an *identity review* option): expand the row and
  inspect each source, its read date and the **Open review items at plan creation**. A
  public Jamf title or Fleet package does not prove that a deployment policy exists in
  this Jamf instance. Validate the bundle, version and installer before filling in the
  operator review notes. A review item *Fleet catalog is unread or incomplete; absence
  cannot establish lack of coverage.* is §27 step 6.
- **A row's next action is *Compare builds*:** an installed build's version could not be
  ordered against the proposed target. Compare the builds in the expanded row with the
  vendor's release notes before choosing pilot Macs.
- **A row's next action is *Find a fix*:** every installed build is at or above the
  proposed target and the saved findings remain, so updating to that target cannot remove
  them. A catalog can trail the vendor: look for a newer vendor release or a mitigation,
  and record the decision under **Exceptions and follow-up**.
- **A row reads *Not assessed*, *Outside the corpus*, *Not recorded* or *Partial
  coverage*, or its next action is *Review coverage*:** the saved plan has no complete
  assessment for that app, which is not the same as no findings. Expand the row for its
  assessed Macs and unknown builds. *Not assessed*: no vulnerability corpus answered when
  the plan was built; follow §5 step 1, then build a new plan. *Outside the corpus* or
  *Partial coverage*: the corpus did not know some or all installed builds (§5); check the
  vendor's advisories for those builds. *Not recorded*: the revision predates saved
  vulnerability evidence; build a new plan.
- **Installomator is unavailable or no label was found:** check outbound HTTPS to
  `api.github.com` and `raw.githubusercontent.com`, including GitHub rate limits. A missing
  name-derived label can be an alias; search the upstream project and review its script.
  The investigation records a pinned source revision and never executes that script.
- **AI is unavailable or returns an unusable result:** open **Settings → AI**, check the
  enabled provider and loaded model, then send a test prompt. Check **AI features** in
  **Settings → Feature Flags** and inference consent in **Settings → Data Sharing**.
  For Ollama, use its endpoint ending in `/v1`. Retry after fixing the provider. The
  plan retains its source evidence when AI cannot select valid review priorities.
- **Investigation says *AI review priorities were not requested, and nothing from this
  plan was sent to the AI provider*:**
  read the reason under **Investigation** or under **Investigation and AI provenance** in
  the PDF. When started from the page, the separate Installomator check has already asked
  GitHub for a label derived from each application's name. Its findings stay with the plan.
  - If you see *the evidence for this plan's … applications is … bytes*, the full plan will
    not fit. LoonInspect counts one token per byte and reserves room for instructions,
    framing and the requested reply, including thinking on Anthropic. Build a plan with
    fewer applications or select a model with a larger input limit in **Settings → AI**.
  - *LoonInspect could not verify the selected model's input limit* means the model's
    capacity is unknown. Follow §13, *Verifying a model’s context limit*. Load the
    selected Ollama model or confirm the host macOS version for Apple's on-device model.
    For other models, enter the verified context limit in **Settings → AI**.
  - If *another AI request from the account that started this investigation was still running*,
    Ollama's loaded-model check could not use this account's turn. Wait for the
    other request, including one in another tab or a script, then retry.
  - The words *that request had no answer in time* refer to a pinned model's background input-limit
    check. It waits up to 60 seconds for one of two slots and gives each provider request
    five seconds to answer. Wait for other investigations and inventory summaries to
    finish. If neither is running, send a test prompt in **Settings → AI**.
  - If the *selected provider's card in Settings > AI was saved again or removed while
    this investigation was running*, check the selected provider in **Settings → AI**
    before retrying.
  - If *AI features are off*, ask an administrator to check **Settings → Feature Flags**.
    If *AI inference consent is off*, ask an administrator to check **Settings → Data Sharing**.
    The investigation checks both settings again when a slot opens. Retry only if both allow AI.

  In each case the share log has no `application_patch_plan` row for this attempt.
  An `ai_model_listing` or `ollama_model_discovery` entry covers model metadata only.
  AI Activity can count a call stopped before sending as failed work.
- **An Ollama model is missing from the list in Settings → AI.** If the server log says
  *Ollama discovery skipped* entries, check that each model ID is a single plain line of
  at most 200 characters without extra whitespace, hidden characters or model control
  tokens. Load an eligible model or select a valid fallback in **Settings → AI**.
- **The model reached its reply token limit** before returning valid priorities. No
  partial priorities were saved. Try fewer applications if possible or choose another
  model in **Settings → AI**.
- **The provider stopped before returning priorities.** The original plan remains usable.
  If *the provider declined the request*, review the evidence directly or choose another
  approved model. If *the model used its reply budget while thinking*, try a lower
  reasoning effort where supported. If *the model reached its context limit*, select a
  larger window or investigate fewer applications. See §54 for the AI Activity outcomes.
- **Investigation is interrupted, fails or cannot start:** the application permits two
  concurrent investigations per organization and bounds each to five minutes. Wait for
  a running job to finish. After a restart, reload the plan; after six minutes it marks
  the old job interrupted and allows a retry. Check the server log and connectivity to
  the named source or AI service before retrying a failed job.
- **PDF export or review save reports a changed revision:** reload the saved plan and
  review the newer findings or notes before saving or exporting. Unsaved operator notes
  disable export. The PDF represents the displayed saved revision and includes its
  data checksum. It lists apps in report order, without the page's ranks or next
  actions. It documents a proposed plan; approvals and deployment results must
  be recorded separately. Analyst or Admin access is needed to build, investigate and
  update a plan; Viewer and Auditor roles can read and export one.

- **Risk filters show an unavailable-source error.** Check the vulnerability source and
  data-sharing settings. Until a corpus is available, clear severity/KEV filters to browse
  inventory. Unknown or stale builds show a dash, not zero. Partial averages use only
  assessed devices; inspect the coverage denominator and source date beside the table.
- **Selected apps no longer match the application filters.** Inventory or vulnerability
  evidence changed after selection. Refresh the list, reselect the apps, and build again.
- **Apply device filter is disabled.** Complete each value, remove empty inner brackets,
  and keep within 20 conditions, ten groups and four group levels. The JSON importer uses
  the same vocabulary; unsupported fields are rejected without replacing the draft.
- **Smart group style cannot apply existing Managed rules.** Smart group style already
  includes only managed Macs, outside the brackets. Remove each Managed condition,
  including nested ones, or switch to Advanced search. The mode switch keeps your rules
  for review. Supervised is independent and remains available in both modes.
- **Inventory attribute unavailable.** Copy the key from the current tenant’s attribute registry. For an EA, check its connection, definition ID and collection quarantine. Use `withAttribute` to show values or `deviceScope` to filter rows. If the API says “Contains requires a string inventory attribute”, use an exact comparison or unknown. If AI scope proposals refuse a registry condition, edit the filter manually.
- **A saved Devices link says the device filter is invalid.** Choose **Clear device scope** to remove it, then use **Add condition** to rebuild it. Other list filters are kept. Clearing the scope also restores your previous **Show departed** setting.
- **The device list API says the device filter is invalid.** Check the JSON in the `deviceScope`
  query parameter, or remove that parameter and try again. A valid scope selects current Jamf
  Macs. Each flat list filter further narrows those results.
- **The EA regular expression is invalid.** Check unmatched brackets, parentheses and
  escaping; these filters use PostgreSQL regex syntax. Use `like` for a literal substring.
  Try the corrected filter again. A failed expression never counts as a negative match.
- **The regex device filter exceeded the database time limit.** Simplify the expression
  or narrow the Jamf connection and retry. Each database statement is limited to five
  seconds (or the database's stricter configured limit). No partial plan was saved.
- **The EA regular expression would take the database too much memory to prepare**, **starts
  with '\*\*\*' or an option that changes its syntax**, or **The database is still preparing
  other regex filters.** A device filter's EA regex rules are counted and compiled as the
  Devices list's OS version pattern is: §41, steps 4 to 6. No partial plan was saved.
- **Before/After date differs from an expected device count.** Check the UTC boundary:
  both exclude the selected calendar day. Missing dates and future timestamps count as
  unknown. Confirm whether you meant Last contact or Last inventory; these are distinct.
- **AI cannot propose the group.** Open Settings > AI, verify the selected provider/model
  and inference consent, then use **Check again**. The error names an unavailable service,
  unfinished response, invalid JSON, or unavailable group/EA reference. Try a shorter
  request using the observed group or EA name, or build the conditions manually.
- **AI says the request is unsupported.** No filter changed. Criteria such as installed
  software or FileVault are not device-scope fields in this builder. Unsupported portions
  are not silently dropped. A bounded metadata notice means only some group/EA names fit;
  select the Jamf connection and name the intended group, or enter its IDs manually.
- **The proposal did not change the app list.** Review its JSON and matched-device count,
  choose **Load proposal into builder**, then **Apply device filter**. Imported and saved
  filters follow the same draft/apply flow. Editing the scope discards an earlier proposal.

See [Application patch plans](application-patch-plans.md) for the complete workflow.


## 31. Change filters do not find an OS version or time window

1. **An OS version typed into search finds nothing.** Device search finds a device's name,
   serial, ID or UDID; Named-entry search finds applications, groups, accounts and profiles.
   Use **Section: Operating system → Changed field: OS version → Changed to exactly: 27.2.1**,
   or the example button. Set the observation window, then press **Apply field, time and
   device filters**. AI is not required. The old/new values in each row are the evidence.
2. **“Choose a section and field” or an unusable field in a shared URL.** Select a section,
   then a scalar field from its list. A field from Applications, group criteria or another
   section cannot be used as a scalar target. If field choices failed to load, use
   **Retry field choices**; if this continues, report the visible error and app version.
   A section change clears the previous field/target together. Clear also removes every
   applied filter, including filters carried only by a shared link. Browser Back/Forward
   restores the URL's applied filters and discards unapplied drafts, including when Back
   cancels a filter change before its results render.
3. **The time window is refused or selects the wrong day.** Check the timezone printed
   below the inputs. Start is inclusive and end is exclusive; end must be later. A clock
   time skipped at the start of daylight saving is not valid. Use absolute ISO instants
   with `Z` or an offset when editing API/shared links; an offset also disambiguates a
   repeated local hour. The window uses **Observed**, not collection or installation time.
4. **The total differs from the page's row count or the number of users.** Totals cover all
   matching pages. Multiple transitions on one Mac count as multiple changes and one
   device. Equal IDs in different source connections count separately; groups count as
   changes but not devices. Assigned user does not establish unique-person identity.
5. **Adding a historical device filter removes an expected row.** These filters use the
   attributes stamped on that observation, not Devices' current state. Missing stamps
   remain unknown; narrower collection scopes and older observations may lack a field.
   Remove that dimension filter and inspect the recorded change. A first observation is
   a baseline, not evidence of a prior upgrade. Check **Settings → Change tracking** and
   [retention (§24)](#24-the-change-log-keeps-growing-with-change_log_retention_days-set-or-the-changes-page-lost-history)
   if the expected period has no retained change rows. “Changed to” includes downgrades.
6. **A query fails to load.** Its error replaces the result counts, so an unavailable query
   does not read as zero changes. On **Changes** and **Installed Apps**, check the server
   message and your connection. **Retry** loads the same page with your search and filters
   intact. **Previous** and **Next** still work when a page in that direction is known.
   If valid filters still fail, report the visible error, app version and a synthetic example.
   Remove personal values from the shared query before posting it publicly.


## Patch Plans navigation and unsaved review notes

Open **Patch Plans** from the main navigation, or use **Plan application** in Installed
Apps or Catalog. Existing saved `?plan=` links redirect to `/patch-plans?plan=...`.
An account needs both application and device read access to open the page. Creating,
investigating and saving still require patch-plan write access; read-only accounts can
open saved plans and export the saved revision.

If **Browser storage is unavailable** appears, the draft remains in this tab's memory
through navigation, but closing the tab loses it. Save the review notes before closing,
or copy them somewhere appropriate if saving fails. Do not clear browser storage to
resolve a save failure. A draft from an older revision is shown as a conflict: compare
it with the saved report, copy any notes you need, then choose **Discard draft** and edit
the latest revision. Export stays disabled while notes are unsaved, so the PDF cannot
silently omit the visible review. **View current installed apps in this scope** opens
current inventory with the saved report's scope, without changing that report.

Changing organization asks for confirmation before changing the session when this tab
has unsaved review notes. Cancel keeps the current organization. Browser-stored drafts
remain attached to their original organization, account and plan; copy or save any
memory-only notes before confirming, because the switch reloads the page. A failed
switch keeps the current page and its warning before closing or reloading.

If unsaved review notes are gone after signing back in, check whether the account used
**Sign out**: it discards every unsaved review note in the tab without asking, so the next
person on a shared browser cannot read them or meet their prompts. Save review notes before
signing out. A session that expired on its own keeps the draft for the same account.

If **device scope is invalid** appears when building from a planning link, return to
**Choose installed apps**, apply valid device filters and select the apps again. No plan
is created from the invalid scope.


## macOS clean uninstall and reinstall

**Reinstall still asks for the old account:** ordinary app replacement preserves the local
instance. Use the existing account, restore its backup, or choose a deliberate full reset with
**LoonInspect-Uninstall** on the disk image. Reset permanently removes local accounts and
inventory; it is not password recovery. See [Backup](macos-app.md#backup) before proceeding.

1. Run the helper with `--dry-run` in Terminal. Review the exact current-user paths, Keychain
   services and retained files. No services or files change during preview.
2. Save a stopped database copy and its matching three Keychain secrets if recovery matters.
   Move needed backups and exports outside all listed removal directories. The helper never
   creates a backup or exports a secret. Run `--uninstall`, choose the backup acknowledgement,
   and type the user-specific deletion confirmation. Cancel or a mismatched response changes
   nothing. Do not use `sudo`, pipe confirmations or remove refusal checks.
3. **Login Keychain locked/unavailable:** unlock it in Keychain Access and retry. The preflight
   fails before services or data change. An access refusal during deletion can leave a partial
   removal; allow the appropriate item deletion, preview again and retry.
4. **Services did not stop / database live / instance locked:** quit LoonInspect and MCP clients,
   wait for shutdown, then retry. If an orphan remains, restart this Mac or open and quit the
   app cleanly. The helper never force-kills a PID from a database file.
5. **Symbolic link / ownership / changed path / app signature:** inspect the exact reported path.
   Using or quitting LoonInspect can rewrite, create or remove its preferences, cookies and saved
   window state, and quitting its first launch removes the unfinished database: that is not refused,
   and a line beginning *Also removing* names a file the preview did not show. A symbolic link or
   another owner's file in their place is still refused.
   A corrupt or unrecognized app bundle is refused before data/key deletion; verify its origin
   before removing it separately. An ad-hoc but valid development signature is accepted. Move the link
   aside without deleting its destination, or resolve ownership through the responsible Mac
   administrator. Generate a fresh preview. Shared app bundles are retained for their owner;
   do not broaden deletion to another user's directory.
6. **Removal may be partial:** read the last completed path, correct the reported access issue,
   then preview and retry. Missing already-removed items are allowed. Unknown sibling files,
   backups, exports outside the listed directories, other Keychain services and remote Jamf
   data remain. A retained custom app copy may be removed separately after checking its identity.
7. Open the newly installed signed app. It should show first-time setup, where you create a new
   local account. Recreate connections and MCP tokens as needed. If old data reappears, verify
   which macOS user and app installation you opened; do not delete a different user's data.

## 32. "LoonSec's patch-policy data has not arrived, is old, or was refused"

LoonSec's patch-policy data (#614) is one reference document for every app LoonSec references:
NVD-derived affected ranges over each app's version list, a first-detectable day per CVE where
LoonSec knows it, and the public release records each app's dates come from. It arrives the way
the vulnerability corpus does (§5): a signed link riding the daily data-sharing exchange,
downloaded only when the document changed, checked whole, and held on this instance. An
air-gapped instance reads it from a file instead (step 8). It answers only for an organization
whose data sharing is on, as the corpus does: it rides the exchange that organization already
makes, and receiving it adds nothing to what that exchange sends.

Where to read its state: Settings › Support › **LoonSec patch-policy data**, one sentence, for
every account that holds **app:read**; `GET /api/patch-policy/apps`, whose `feed.state` and
`feed.sentence` are the same words, with `feed.outcome`, `feed.host`, `feed.httpStatus` and
`feed.detail` from the last attempt; and the container log, where every line about it begins
`patch-policy data` (`docker compose logs app --since 48h | grep -i "patch-policy data"`). A
copy that is held keeps answering through every failure below: a refused document is never
stored, and nothing is deleted to make room for one.

1. ***This organization does not share data with LoonSec, so it does not receive LoonSec's
   patch-policy data.*** The tier is the gate, whichever way the document arrived. Settings ›
   Data Sharing: choose **keys** or **reveal**. A copy the container already holds answers on the
   next page load; if none is held, one arrives with the next exchange, and an administrator can
   press **Send now** to run it at once. On an instance with more than one tenant, check the
   tenant you are looking at. With `COMMUNITY_SHARING=false` nothing is sent whatever the tier
   says, and the tier can still be chosen: that is how an air-gapped instance using step 8 opens
   the gate.
2. ***LoonSec's patch-policy data has not arrived on this instance yet.*** No exchange has
   answered since this build was installed. Settings › Data Sharing shows the last exchange:
   - none yet → the daily exchange is jittered per organization; **Send now** runs it at once.
   - *failed* → the exchange itself did not get an answer, and §5 step 6 walks why. The document
     rides the same request, so it waits for the same fix.
   - *sent*, and the sentence has not moved after a reload → read the container log for
     `patch-policy data could not be stored`: the database refused the write. Check
     `docker compose logs db` and free volume space, then **Send now**.
     `patch-policy data not read from PATCH_POLICY_FEED_FILE: the database session failed` is
     the same check on an instance that reads the file.

   *…has not been read from PATCH_POLICY_FEED_FILE yet* is the same state on an instance that
   reads the file (step 8): the file is read at startup and again within five minutes of any
   change, so this lasts only until the container has started; if it stays, the container log
   names what was found, and `patch-policy data from PATCH_POLICY_FEED_FILE could not be stored`
   is the database, as in the bullet above.
3. ***LoonSec's last exchange carried no patch-policy data.*** The exchange answered and named
   no document. Nothing on this instance is wrong, and a copy already held keeps answering
   (the sentence then ends *Showing the copy dated …*). If it reads the same after the next
   day's exchange, that is reportable state **AA**, below.
4. ***This build reads patch_walk/2; LoonSec's last exchange named only …*** The exchange named
   the document only for another way of reading it than this build's, so nothing was downloaded.
   This build reads `patch_walk/2`, the walk of the eight patch policy stops (0, 1, 3, 7,
   14, 30 and 60 days, and Never), each labelled by the days it waits (ruled 2026-11-27);
   `patch_walk/1`, the six stops on the old count, is never published, and only an older build
   reads it. A copy already held keeps answering either way (the sentence then ends *Showing the
   copy dated …*); with none, the Patch policy tab draws the reference replays that ship with the
   build, under this sentence (§22 step 11). The sentence goes on in one of two ways:
   - ***…, which older builds read. Nothing on this instance needs updating…*** → the exchange
     named only an older way, so updating changes nothing. Once, it is usually a passing gap at
     LoonSec: while LoonSec publishes two ways at once, an exchange that could not read one of them
     leaves it out for a few minutes, and the next exchange (or **Send now**) names it again. If the
     next day's exchange names the same, LoonSec is not publishing its data for this build:
     reportable state **AA**, below. The container log says the same, beginning
     `patch-policy data not updated: this build reads patch_walk/2 and LoonSec's exchange named only`.
   - ***… If the next exchange names the same, update LoonInspect.*** → the exchange named the
     document only for a newer way of reading it. Once, it is the same passing gap, and nothing
     needs updating. If the next exchange names the same, LoonSec has moved on: it keeps publishing
     the older way for at least 90 days after a move, so the instance has stayed behind longer than
     that. Update LoonInspect (§10); the held copy keeps answering until then.
5. ***The patch-policy file could not be downloaded from …*** The host it names is the object
   store the exchange's link pointed at, **not** the exchange's own host
   (`api.next.loonsec.io`), so an egress rule that lets the exchange through can still stop
   this. The reason after the colon says which:
   - *…did not complete (ConnectError)* or *(ConnectTimeout)*, *(ReadTimeout)* → the container
     could not reach that host. Allow outbound HTTPS to it, then check from the container
     itself: `docker compose exec app curl -sSI https://<host>/` (any HTTP status is a reach).
   - *…did not complete (HTTP 403)* or *(HTTP 404)* → the host answered and refused the link.
     A link lives fifteen minutes and the download starts seconds after the exchange, so a
     clock far from the right time can expire it on arrival; compare `date -u` in the container
     with the real time. If the clock is right and the same refusal follows the next exchange,
     that is reportable state **AC**.
   - *…redirected somewhere this container refuses*, *…redirected more than 3 times* or *the
     exchange named a link this container refuses* → something between the container and the
     internet answered in the store's place (a proxy or a captive portal), or the link named an
     address the container will not dial. Fix the proxy; a refused link with no proxy in the way
     is reportable state **AC**.
   - The same, or *…points somewhere this container refuses*, ending *it resolves to …, which is
     a loopback address* or another such address → this container's DNS gives the store's name an
     address inside the container or its host, so nothing was dialled. §5 step 2 walks the DNS
     check; then **Send now**. If the DNS is right, that is reportable state **AC**.
   - *…passed the …-byte ceiling* → far more came back than the document is; something other
     than the store answered. Same as the line above.
   - *…from the exchange's link: the exchange's patch_policy field is …*, *…entry is not an
     object*, *…entry carries no sha256 signature* or *…entry carries no link* → LoonSec's
     exchange answered with something under `patch_policy` that is not a link, so nothing was
     dialled. Nothing on this instance is wrong; the same sentence after the next exchange is
     reportable state **AC**.
6. ***LoonSec's patch-policy data failed its check (…), so it was not stored.*** The document
   arrived and was refused whole; the copy it would have replaced is still used (the sentence
   says which). The words in brackets are the check that failed:
   - *it is not JSON* or *it is not a gzip file* or *its gzip stream is cut short* → the bytes
     did not survive the trip, usually a proxy that rewrote or truncated them.
   - *its kind is …*, *its schema is …*, *its algorithm is …* → the document is not one this
     build reads. Update LoonInspect (§10). Except an algorithm older than this build's: *its
     algorithm is "patch_walk/1"; this build reads patch_walk/2* is a document only older builds
     read, which LoonSec never publishes (step 4), so updating changes nothing. On an instance that
     reads the file (step 8), put the file LoonSec provides for this build in its place; from the
     exchange, it is reportable state **AB**.
   - *its doc_id … is not what its contents hash to*, *it is not the document the exchange
     named* → the content changed after LoonSec built it, or the link served another
     document.
   - *it lacks …* or *its own counts disagree (…)* → the document does not add up in its own
     key names. That is LoonSec's to fix. An app's `other_channels` (§33 step 4) is held to its
     spelling as well as its shape (*…other_channels[N].versions spelled as an instance reads
     them…*, *…names …, a channel a track of … walks*, *…source as the https URL its versions were
     read from*), because a version spelled otherwise would match nothing a Jamf or Fleet timeline
     names and be counted as unmatched without a word.
   - *its structure could not be checked (…)*, or *an unexpected failure (…) that the container
     log reports* → the check met a shape it has no words for, or failed for a reason that is not
     a refusal. That it reaches you without a sentence is a gap on our side: reportable state
     **AB**, with the log line that begins `patch-policy data` and the error type and stack
     locations logged beneath it.

   The next exchange tries again. The same sentence after the next day's exchange, with no
   proxy in the way, is reportable state **AB**.
7. ***Showing patch-policy data dated …, more than three days old…*** The copy held is more than
   three days old by its own date (`feed.asOf`, the NVD state LoonSec built it from), and that
   date alone decides it. LoonSec's publisher builds the document every night and says when it
   last finished a build, changed or not, and the exchange passes that on (`feed.builtAt`). A
   recent build never makes an old copy current: a publisher that runs every night while
   LoonSec's NVD data stands still makes the same document each night, and that is what this
   state is for. What `feed.builtAt` says is the cause, judged by this instance's clock
   (`feed.publisherRunning`: `true` when that build is under three days old, `false` when it is
   older), and the page names the same cause from it. The sentence goes on with it:
   - ***…: LoonSec's publisher last ran on …, but its NVD data has not advanced since …*** → the
     publisher is running (its last build is under three days old) and LoonSec's NVD data has
     not moved since the copy's date, so each night's build is the copy you hold. Nothing on
     this instance is wrong, and neither the next exchange nor **Send now** changes it. If it
     reads the same after the next day's exchange, that is reportable state **AA**.
   - ***…: LoonSec's publisher last ran on …, more than three days ago, …*** → no build LoonSec
     finished since has reached this instance. Read the last exchange on Settings › Data
     Sharing: *failed* is §5 step 6. *Sent* means LoonSec's publisher has finished no build
     since, which is reportable state **AA** once it has lasted past the next exchange.
   - ***…, more than three days old; the walk ends …*** → LoonSec's last build is not known
     (`feed.builtAt` is null: an exchange from an older LoonSec, or the file of step 8), so the
     sentence names only the copy's date. Read the last exchange the same way. On an instance
     that reads the file (step 8), put a newer file in its place.
8. **An instance with no network: `PATCH_POLICY_FEED_FILE`.** Put the document (the
   `.json.gz` file LoonSec provides) on the data volume and name it in `.env`:
   `docker compose cp patch-policy.json.gz app:/app/data/patch-policy.json.gz`, then
   `PATCH_POLICY_FEED_FILE=/app/data/patch-policy.json.gz` in the `.env` beside
   `docker-compose.yml`, then `docker compose up -d`. The container reads it at startup and
   again within five minutes of any change to it, checks it exactly as it checks a download,
   and from then on the exchange downloads no patch-policy data. The organization's tier still
   has to be on (step 1). If the sentence reads *…could not be read from /app/data/… (Permission
   denied)*, the file is not readable by the container's user:
   `docker compose exec --user root app chmod a+r /app/data/patch-policy.json.gz`. *(No such file
   or directory)* is a path that is not inside the container: the path is the container's, not
   the host's. *…the file is larger than the …-byte ceiling this container accepts* → the path
   names something other than the document, which is a few hundred kilobytes: check that it is
   the `.json.gz` LoonSec provided.

A container log line `patch-policy data not updated: an unexpected failure, not a refusal` (after
an exchange) or `patch-policy data not read from PATCH_POLICY_FEED_FILE: an unexpected failure`
(at startup or a tick) is a defect in this build, not a fault on yours. The container keeps
running, the held copy keeps answering, and the next exchange or change to the file tries again.
Report it as state **AB**, with that line, the error type and stack locations logged with it, and
the build (§8).

**AA.** The exchange answers and LoonSec names no patch-policy document, names it only for a way
of reading it older than this build's (step 4), or names one dated more than three days ago (step
7), on two consecutive days. The sentence's cause is the part that matters:
- *…LoonSec's publisher last ran on …, but its NVD data has not advanced since …* → LoonSec's
  publisher is running and its NVD data has stood still: LoonSec's to fix, and nothing an
  instance can change.
- *…LoonSec's publisher last ran on …, more than three days ago…*, or no `feed.builtAt` at all →
  LoonSec's publisher has finished no build that reached this instance since that day.
- *…, which older builds read. Nothing on this instance needs updating…* → LoonSec is not
  publishing its data for the way this build reads it: LoonSec's to fix.

Report the sentence as worded, `feed.attemptedAt`, `feed.docId`, `feed.asOf`, `feed.builtAt`,
`feed.publisherRunning`, `feed.algorithm` and `feed.detail` from `GET /api/patch-policy/apps`, and
the build from Settings › Support (§8).

**AB.** A downloaded document is refused by its check on two consecutive exchanges, with no
proxy between the container and the store; or the check, or the file read, fails with an
unexpected failure rather than a refusal (step 6, step 8). Report the sentence as worded (the
bracketed check is the part that matters), `feed.host`, any `patch-policy data` log line naming
an unexpected failure with the stack locations beneath it, and the build (§8). Nothing is wrong
with the copy held, which keeps answering.

**AC.** The store refuses the link (`HTTP 403` or `404`), the exchange names a link this
container refuses, or the exchange's `patch_policy` entry is not a link at all (step 5), on two
consecutive exchanges, with the container's clock right and no proxy in the way. Report the sentence as worded, `feed.host` and `feed.httpStatus`, and the build (§8).
The link itself is a credential that expires: do not paste it anywhere, and nothing here stores
or logs it.

## 33. "A patch-policy walk is refused, or Jamf or Fleet cannot date it"

The model follows one hypothetical Mac on a release track for two or three years. Choose
0, 1, 3, 7, 14, 30 or 60 days of delay, or **Never**. Day 0 is the day the selected source
dates the release. The daily comparison enforces the update at the end of the deadline day
in UTC, so the next day is the first full day on the new version. A seven-day delay from
June 1 includes June 8 and shows the new version on June 9.

- **Public**: the release dates LoonSec publishes with its data, from the public release records
  each timeline names (`sources.timelines`): a vendor's own feed (Google's VersionHistory,
  Mozilla's product-details, Wireshark's tags), or Homebrew's cask history where no vendor feed
  is read.
- **Jamf**: this instance's copy of Jamf's public patch catalog, synced hourly with no Jamf Pro
  connection (§6). Every title whose bundle id is the app's is read.
- **Fleet**: this instance's copy of Fleet's history, the day Fleet's catalog first carried each
  version, read while this organization's **Fleet catalog (maintained apps)** flag is on (§27).
  Every Fleet view says it: these are Fleet's dates, not the vendor's, some hours after Homebrew.

Open **Posture › Vulnerabilities › Patch policy**. Choose an app and release track.
Without a saved source, the page prefers Jamf, then Fleet when available for that track.
Public provides a reference timeline. A saved source stays selected even when unavailable.
Choose two or three years and use *Compare sources on the days they all cover* (`align=common`)
to compare the same dates. For bundled examples, see §22.

A source that cannot date the track is drawn disabled, and its sentence is printed
under the toggle in the page's language, with the instance's own English sentence beneath it as
*This instance's words: …*: that second sentence is the one to report. A walk the instance refuses is
printed the same way where the walk would be, and Evidence marks each sentence it prints from the
instance (the timeline's note, each cut of the window, a source left out, the check's detail) the
same way. So does the list of excluded CVEs, for the one detail the walk words itself (a branch
ambiguity, which LoonSec's data never excludes for); every other detail there is LoonSec's own
words, in English in every language, and the German column heading says so (*Detail (Wortlaut von
LoonSec, englisch)*).

**Reference** keeps the original calculation and the built-in definitions (step 13).
It uses the first detectable day where supplied, otherwise publication. The release-date
source is a separate choice. In this view the day graph draws the CVEs open
on each day at the selected stop, with the days CVEs opened and the days an install resolved them
marked in a strip beneath; *The days the count moved, as a table* lists every one of those days.

**Reading the daily comparison.** The chart includes both endpoints. Each bar counts open
CVEs by severity for that UTC day, including the day an update is due. A CVE can count
from its publication day. The optional **Verified record** filter starts each CVE on the later
of publication and the first verified `detectable_at` day with affected configuration,
impact data and a non-rejected status. Check the unverified count beside the filter.
A CVE without that evidence remains outside the filtered series.

Point to a bar or focus the plot and use the arrow keys. **Peak by delay** compares the highest
daily totals over those same visible dates. Select a delay to inspect it. To compare a longer
period, choose **All dates**.

**The graph still shows one Mac.** With `app:read` and `device:read`, turn on **Scale to my
environment**, apply the device filter and choose one installed app if prompted. The projection
multiplies each daily count by the current number of distinct Macs running any version of
the chosen app in Jamf inventory, including when Fleet supplies the release dates. The chart shows projected CVE–device pairs. Each Mac follows the same
modeled history. A missing bundle ID, no matching Macs or an incomplete inventory read
leaves the chart at one Mac. Check the filter and retry the count.
For a Jamf or Fleet delay, see [Review in Patch Plans](application-patch-plans.md#from-a-patch-policy).

In **Reference**, under *Or load a policy definition*, the day-walk lists the built-in policy
definitions ([patch-policy.md › Policy definitions](patch-policy.md#policy-definitions)): *Patch on
a KEV*, *Patch only on a critical* and *30 days, same day on a KEV*. A loaded one is drawn as a stop
is, under its id (`?policy=kev-only`), and is held to LoonSec's published totals as a stop is
(step 7). One the walk cannot run on the data held is drawn disabled with its sentence, and every
stop still walks (steps 7 and 8). Step 13 says what a definition installs and why.

For the daily comparison, request `calendar=published` or `calendar=complete` on the walk
endpoint. Omit `calendar` for the original reference calculation with named definitions.
The API keeps Public as its default release source when `source` is omitted.

`GET /api/patch-policy/apps` (**app:read**) lists, for each app, each source and
each track, `available`, a `state` word and, when it is not available, the sentence that says why;
`GET /api/patch-policy/walk?app=…&track=…&source=public|jamf|fleet&years=2|3` answers the walk,
or a `409` whose `detail` is the sentence, `reason` the word, `source` the timeline it concerns
and `facts` what belongs beside it (the unmatched versions, the versions set aside as a channel
LoonSec's data does not walk, the totals that disagreed). The words
below are those reasons. Nothing a walk reads is written, so no container log line accompanies a
refusal: the sentence is the whole report.

**HTTP 503 while reading the app list or a walk.** Wait five seconds and reload once.
If the page shows bundled examples, those examples do not describe the selected app.
A busy calculation can finish while you wait. If the calculation took too long, try the
two-year window for a single source. If the error repeats, report the app, source,
window and build from Settings › Support. The API's `detail` distinguishes a busy
instance from a calculation that exceeded its time limit. Neither changes the stored feed.

1. **A sentence from §32** (*…does not share data with LoonSec…*, *…has not arrived…*, a refused
   copy with none held). The walk needs the copy §32 is about; follow that path first. The walk's
   own `algorithm_unknown` is the one case of a copy held that this build cannot walk:
   ***This build reads patch_walk/2; the patch-policy data on this instance is …*** This build stores
   only a copy it reads, so the copy held was stored by a build that reads it another way, before
   this one replaced it. Each source on the page shows the same reason as the walk endpoint.
   - ***…, which older builds read, so nothing was walked. Nothing on this instance needs
     updating…*** → the copy is older (`patch_walk/1`, the six stops on the old count). The next
     exchange that brings LoonSec's data for this build replaces it (§32 step 4 if it brings none;
     on an instance that reads the file, §32 step 8: the file LoonSec provides for this build).
   - ***… Update LoonInspect.*** → the copy is newer, stored by a later build before this one was
     put back: update LoonInspect (§10) to walk it.
2. ***No reference yet for …*** (`app_unknown`) or ***… has no … track in LoonSec's patch-policy
   data yet; it has …*** (`track_unknown`). Not a fault and not a count of zero: LoonSec's data
   does not reference that app, or that track of it, yet. The tracks it does have are named.
3. **The Public source.** `no_public_dates`: ***LoonSec holds no public release dates for … yet…***
   LoonSec lists the track's versions without dates. It reads two ways:
   - ***…, so it has none of its own to walk.*** Only this track is undated; another track or
     window of the app matched LoonSec's totals, so Jamf and Fleet can still date this one, and
     their view says it is shown because that other walk matched (step 7). Choose Jamf or Fleet.
   - ***…, so no walk of … can be checked against the totals LoonSec publishes, and no view of it
     is shown from any source, Jamf and Fleet included…*** No track of the app has public dates,
     so nothing of it can be held to LoonSec's totals (step 7), and every source of the app reads
     this sentence, here and in `GET /api/patch-policy/apps`. Nothing on this instance is wrong
     and nothing here changes it; the app is shown once LoonSec publishes dates for it.
4. **The Jamf source.**
   - `never_synced`: ***This instance has not finished a sync of Jamf's public patch catalog
     yet…*** The catalog is empty: §6 (**Sync now** on Devices › Applications › Jamf Patch runs the
     sync at once).
   - `no_title`: ***This instance's copy of Jamf's public patch catalog has no title for …*** No
     title names the app's bundle id (the sentence gives it). Search Devices › Applications ›
     Jamf Patch for the bundle id; a title Jamf does not publish cannot be walked. Choose another
     source.
   - `no_versions`: ***This instance's copy of Jamf's public patch catalog names no … version …***
     The titles found list no versions at all. Sync now (§6); if it reads the same, choose another
     source.
   - `channel_empty`: ***… lists no … release on the … channel …: none of the versions it names is
     this track's alone. It names …*** The titles carry another track or channel of the app and
     nothing only this track lists. The sentence names each kind it found: versions on another
     track's list, numbers this track shares with another list (named), versions LoonSec's data
     does not list, and builds of a channel LoonSec's data does not walk yet. Only Jamf's "Mozilla
     Firefox ESR" title is held for the release track, say, which names the numbers both channels
     share (140.0, 153.0), ESR builds, and ESR builds older than the channel's list. Choose that
     track, or another source.
   - Not a refusal: versions set aside as a channel LoonSec's data does not walk yet. Beside an
     app's tracks, LoonSec's data names channels it does not walk yet (`other_channels`: Firefox
     ESR beside Firefox's release track, Thunderbird ESR beside Thunderbird's). Jamf's "Mozilla
     Firefox ESR" title shares Firefox's bundle id, and Thunderbird's one title lists both
     channels, so the release track's Jamf view names ESR builds; a version on a channel's list
     and on no track's is set aside before the walk, neither walked nor counted as unmatched. The
     walk's `inputs.timeline.other_channel` counts them, `other_channels` lists them per channel
     (its label, the public record LoonSec read the versions from, and the versions),
     `definitions.other_channel` states the rule beside the walk's own `join`,
     `GET /api/patch-policy/apps` gives each track's `otherChannel`, and a `409`'s
     `facts.other_channels` says the same beside the refusal. The instance counts them and leaves
     the words to the page, so the view's `note` stays the source's own: the page says it once per
     channel in the reader's language, under Evidence › Versions joined, and beside a refusal's
     unmatched versions. A version a track lists is that track's even when a channel lists it too:
     ESR 153.0 shares its number with release 153.0 and is walked as the release. LoonSec's data
     lists a channel's versions without Mozilla's `esr` suffix; a source that spells one with it
     (`128.5.1esr`) is matched by its spelling as given, then without the suffix, and a track that
     lists either spelling still takes it first (`153.0esr` is the release's 153.0). Nothing to do:
     the view walks the track's own channel.
   - `too_many_unmatched` (the walk's own refusal): ***N of the M versions the timeline from …
     dates from … to …, the days a device in this view could install them, match no version
     LoonSec's patch-policy data lists…*** A version LoonSec's data does not list is never
     installed, so above 5% of those in reach the walk would mislead and is refused; the versions
     are in `facts.in_reach.unmatched`. The channels LoonSec's data names are set aside before this
     count (the bullet above; `facts.other_channels` lists them), so what is left is a build of a
     channel it names nowhere, or a spelling it does not list. Choose Public. If they are plainly
     releases of the track, that is reportable state **AE**; if they are plainly builds of a
     channel LoonSec's data names under `other_channels` (Firefox ESR, say), that is **AD**.
   - `no_matched_versions` (the walk's): ***None of the N versions in the timeline from … is a
     version LoonSec's patch-policy data lists for …*** The titles read are not this track's.
     Choose another source; if the titles named are plainly the app's own, reportable state **AE**.
5. **The Fleet source.**
   - `flag_off`: ***Fleet's catalog is not read while the Fleet catalog flag is off for this
     organization…*** An administrator turns the flag on (§27 step 1).
   - `catalog_unread`: ***Fleet's catalog has not been read on this instance yet…*** No check has
     stored titles; when the sentence goes on to say the last check did not get an answer, that
     is §27 step 3. Otherwise **Check now** on the Fleet catalog tab reads it (§27 step 2).
   - `not_held`: ***Fleet's catalog, as this instance last read it, holds no Mac title for …***
     The last check read Fleet's whole catalog, and no Mac title carries the app's bundle id:
     Fleet does not maintain the app. Choose another source.
   - `catalog_partial`: ***Fleet's catalog, as this instance holds it, has no Mac title for …, but
     this instance has read that catalog only in part…*** (the page's own words: *Fleet's catalog
     has been read only in part on this instance, and the part read holds no Mac title for …*).
     The titles held are partial or unread
     ([`fleet-catalog.md`](fleet-catalog.md#complete-or-partial)). A title missing from a catalog
     read only in part is not proof that Fleet has none, so the source does not say `not_held`.
     The sentence goes on with the cause, as the Fleet catalog tab's status line has it:
     - *The last check did not get an answer: …* → a check was cut short after it had read or
       changed some titles. The rest is that check's own sentence, walked in §27 step 3; the
       next check that gets an answer reads the rest.
     - *The last check said: …* → the last check skipped titles this build could not read (§27
       step 6). They stay unread until Fleet next changes its catalog, and *unrecognized Mac
       manifest path* or *unrecognized Mac index entry* among them means updating LoonInspect.
     - *The last check left no words for it…* → the 1.3.0 upgrade marked a catalog already read
       as partial, once, and left its status line as it was (§27 step 6, last case). The next
       check, within the hour, or **Check now** clears it.

     Once a check reads the whole catalog the source dates the track or reads `not_held`. Until
     then, choose another source.
   - `history_unread`: ***Fleet's version history for … has not been read on this instance
     yet.*** The background reads the titles installed on this organization's Macs, two minutes
     apart (§27 step 8). An administrator holding **patch:catalog-sync** reads it at once with the
     title's **Read history**; a title no Mac here has is read only that way. Fleet can hold more
     than one title under an app's bundle id (`firefox` and `firefox@esr`). While one is unread,
     a view walks the titles that are read and its `note` names the one left out; when what was
     read cannot date the track at all (the ESR track with only `firefox` read), the sentence goes
     on ***…, and the history read so far (…) dates nothing this track can walk*** and names the
     unread title instead.
   - `history_failed`: ***Fleet's version history for … has not been read on this instance, and the
     last history read did not get an answer…*** §27 step 9; the sentence after the colon is that
     read's own.
   - `no_versions`: ***This instance's Fleet history names no … version …*** The history read
     dated no version of the title. The title's history on the Fleet catalog tab says why a version
     is left out (§27 step 10); if **Read again** reads the same, choose another source.
   - `esr_missing`: ***This instance's Fleet history (…) names no … ESR release…*** Only a track on
     the ESR channel reads this, and only when every Fleet title read for the app names another
     track's or channel's builds and no ESR build of the track's own: `firefox` read alone, say.
     Fleet's catalog does hold Firefox's ESR title, `firefox@esr` ("Mozilla Firefox ESR", under
     Firefox's bundle id): while its history is unread the sentence is `history_unread` instead,
     naming it, and once **Read history** has read it (§27) its builds date the ESR track. If the
     sentence still reads this with `firefox@esr` among the titles it names, none of the versions
     Fleet's history gives that title is on the ESR track's list; choose another source.
   - Versions the release track's view sets aside (`other_channel`): as for Jamf above. Once
     `firefox@esr`'s history is read, Firefox's release-track view names its ESR builds, and they
     are set aside because LoonSec's data names the ESR channel under `other_channels`.
   - `line_not_followed`: ***This instance's Fleet history (…) dates no … release, so the …
     device has no line to hold…*** Fleet's catalog carries only an app's newest line (Wireshark's,
     for one), so a track held on an older line has nothing to install, whichever lines LoonSec's
     data lists on that track: which line a version is on is LoonSec's `line`, read, not compared.
     Choose the newest-line track or another source. Jamf reads the same way when no title held
     here dates a release on the held line. The walk's own `ceiling_line_undated` (***The timeline
     from … dates no … release, so the … device has no line to hold…***) is the same finding where
     no source above caught it first: on Public it means LoonSec's data names a held line it does
     not date, reportable state **AD**.
   - `channel_empty`: as for Jamf above.
   - `too_many_unmatched` and `no_matched_versions` (the walk's own): as for Jamf above, with the
     versions Fleet's history dates (`facts.in_reach.unmatched`). Every Fleet title with the app's
     bundle id is read, and the builds of the channels LoonSec's data names under
     `other_channels` are set aside first (`facts.other_channels`): Fleet's `firefox@esr` shares
     Firefox's bundle id, and once its history is read its ESR builds are set aside for the
     release track, not counted here. What is left is a channel the data names nowhere. Choose
     Public. If the versions named are plainly releases of the track, reportable state **AE**; if
     they are plainly builds of a channel the data names under `other_channels`, **AD**.
   - Not a refusal: a Fleet view's `note` says *Fleet's catalog was read only in part…*, or
     carries *Fleet's version history for …:* and a title's own history sentence. While the
     catalog is partial, no daily check confirms a title's history past the day it was read, so
     the view ends the day before that read (`window.shortened_by`: `timeline_as_of`), and with
     `align=common` every aligned view ends there too; a check that reads the whole catalog
     carries it to that check's day. The note says so only when a complete check would have
     carried the view further. A title's history sentence (§27 step 10) names what its read left
     undated: those versions are not in the view, and a fix one of them carried is dated by the
     next version the history dates (step 12), so that CVE counts open longer than Fleet's
     catalog alone would show. A state concluded from the titles that were read (`esr_missing`,
     `channel_empty`, `no_versions`, `line_not_followed`) ends, while the catalog is partial, with
     ***This instance has read Fleet's catalog only in part, so another Fleet title under this
     bundle id may be among those not read…***: the title that would date the track may be one of
     them. Read the status line as in `catalog_partial` above.
6. **The window.** A window that was shortened is not a refusal: `window.shortened_by` names each
   reason, with its sentence (the first detectable day LoonSec records, the timeline's first
   release, a held line's first release, a channel's start, the data's date, the day the
   timeline was read, a promotion table that is behind, and with `align=common` the days the
   sources share). `window_empty`: ***You asked for N years ending …; nothing is left to walk,
   because the view would start … and end …: …*** Those reasons left no day; a Fleet history that
   began recently is the usual one. Choose a longer window or another source.
   `nothing_to_install`: ***The timeline from … dates no … release the … device could install…***
   Every version it dates is undated, above the held line, or above the promotion table.
7. **The totals do not hold up.** Every view of an app is held to the totals LoonSec published
   with its data: the walk of LoonSec's own dates for a window must match them before any source
   of that app is shown.
   - `parity`: ***The walk of LoonSec's published dates for … over N years does not match the
     totals LoonSec published with the data (…), so no view of … is shown.*** One window of the
     app disagrees, and every source and window of that app is refused with it, so a definition
     that moved on one side can never be read as a finding. `facts` holds the stop, the total and
     both values; `GET /api/patch-policy/apps` gives every source of the app the same state and
     sentence. Nothing on this instance can fix it: reportable state **AD** if it reads the same
     after the next day's exchange.
   - `unchecked`: ***LoonSec has published no totals this build could match for any window of …***
     No window of the app has published totals, or none walked (`facts.windows` gives each
     window's reason). An app with no public dates at all reads as `no_public_dates` instead
     (step 3). Reportable state **AD** if it reads the same after the next day's exchange.
   - Not a refusal: `check.state: unchecked_window` with ***LoonSec has no check for a N-year
     window of …; it is shown because the M-year walk matched.*** The window asked for has no
     published totals, and another window of the app matched them.
   - Which view was checked: LoonSec publishes totals only for its own dates over a whole window,
     so the check is the Public walk of the window asked for, without `align=common`, and every
     source and aligned window of the track is shown under that one check. Evidence › Check on
     that Public view says *Matches the totals LoonSec published for this window*. On a Jamf,
     Fleet or aligned view it says *Not checked itself: …*, and the instance's `check.detail`
     (***The walk of LoonSec's published dates for … over N years matches the totals LoonSec
     published with the data.***) names the walk that was. Not a fault: no published total
     exists for a Jamf, Fleet or aligned view to be held to. On an unchecked window (above), a
     Jamf, Fleet or aligned view's `check.detail` ends ***…, and its own numbers are not
     checked.*** for the same reason.
   - `document_invalid`: ***LoonSec's patch-policy data for … failed this build's check (…)…***
     The data does not hold together for this app in a way the copy's own check (§32 step 6)
     does not test. Reportable state **AD**.
   - A policy definition's totals are held the same way. `facts.stop` can be a definition's id: a
     check that lacks a definition's entry reads ***(kev-only: since is '…' here and None in the
     data)***, as one that lacks a stop's entry does. LoonSec published that copy from a walk
     without the definitions, so no view of the app is shown: a definition is never drawn
     unchecked. Reportable state **AD** if it reads the same after the next day's exchange.
   - Not a refusal of the walk: one definition drawn disabled beside the slider, *Not walked on this
     data*, with the page's sentence under the buttons and the instance's beneath it. Every stop,
     and every other definition, is walked and shown.
     - `kev_unknown`: ***LoonSec's patch-policy data for … cannot say whether a CVE is on CISA's KEV
       list (…), so the policy definition … was not walked; every stop was.*** The bracket names
       the gap. *it names no source of KEV dates, sources.kev* is a copy whose null `kev_date_added`
       says nothing, because only a named KEV source makes a null mean "not listed". *CVE-… has no
       kev_date_added*, or *CVE-…'s kev_date_added … is not a date*, identifies a row. When a
       date is unreadable the CVE table shows *KEV date unreadable*. The refusal names the raw value.
       The definitions that read KEV are refused; *Patch only on a critical* still walks.
     - `severity_unknown`: ***LoonSec's patch-policy data for … cannot say which CVEs are critical
       (…), so the policy definition … was not walked; every stop was.*** The bracket names the row:
       a severity this build does not read, or a `first_scored` that is not an object of days, or a
       first-scored day that is not a date. The definitions that read KEV still walk.

     - `branch_ambiguity` identifies the CVE, the definition, the release it runs, the release
       line and the day the device ran it. Open that CVE on the same app, track and source. Its
       affected range is ambiguous on that line on or after the CVE's clock day. Other policies
       that can be evaluated still show their own results. Report the sentence and the data date
       from Settings › Support if it persists after the next exchange.

     These refusals come from the shared patch-policy data. Reportable
     state **AD** if it reads the same after the next day's exchange.
8. **A defect on our side.** `invariant` (***…was refused because its own totals disagree…***),
   `timeline_invalid` (***The release timeline given to the walk cannot be read…***) and
   `request_invalid` (***A window is 2 or 3 years…*** or ***The stops and policy definitions asked
   for are…***, for a request the page built) are LoonInspect's own and say so. So is
   `definition_invalid`, one definition drawn disabled beside the slider while every stop walks:
   ***The built-in policy definition … cannot be walked (…), so it was not walked; every stop was.***
   The bracket names what the build's own definition gets wrong: a trigger outside the closed set
   (`kev_listed`, `critical`, `critical_or_high`), or a day count the slider does not have.
   Reportable state **AE**.
9. **Two sources give different numbers.** They should: their dates differ, and so do the days
   each covers. Compare them only with `align=common`, which cuts every view to the days all the
   sources that can date the track share (`window.aligned` names them, and any left out with its
   sentence), and read each view's own counts. `input_id` names a walk's inputs and `run_id` its
   result; the same pair is the same numbers.
10. **The page says the walk could not be read, or cannot be drawn.**
    - *The walk could not be read from this instance (…)* → the request failed, which is not a
      refusal: a refusal always prints its own sentence. The bracket gives what answered. *no answer*
      is a container that did not answer (§4); `HTTP 403` is an account without **app:read**;
      `HTTP 422` is a request the page built and the route did not accept, as is any other status with
      the container up: reportable state **AE**.
    - *This instance answered with a walk this page cannot draw (…)* → the answer arrived and is not
      the shape this page reads; the bracket names the part. A page left open across an update of the
      instance does this: reload. If it reads the same after a reload, it is reportable state **AE**.
    - *Nothing is walked over … for this track: the reason is under the toggle above* → the address
      names a source the instance reported it cannot date for this track (a link from another
      organization, say). The sentence under the toggle is that source's step above; choose another.
    - *LoonSec's patch-policy data does not walk … ESR yet; it walks …* → Jamf's catalog has an ESR
      title that shares the app's bundle ID, so the list shows it under the app's row; the walk is of
      the release channel only. Whether the ESR builds a Jamf or Fleet view reads are set aside
      depends on the copy held: one that names the ESR channel under `other_channels` sets them
      aside (step 4); one that does not counts them as unmatched, and the view can be refused as
      `too_many_unmatched` (step 4, step 5 on Fleet; choose Public). `feed.docId` from
      `GET /api/patch-policy/apps` names the copy. Not a fault.
    - *Page P is past the end of this list: it holds N CVEs on M pages…* → the address names a page
      of the CVE list (`page=`) that the walk does not have, because the list is shorter now than
      when the link was saved: each new copy of LoonSec's data can change how many CVEs a window
      lists. The route answers such a page with no rows and `cves_page.page` above
      `cves_page.pages`. **Show page M** opens the last page. Not a fault.
    - Above the slider, a sentence about the address's `policy=`, and the first stop drawn:
      - *The address names a patch policy this page does not have ("…"), so it opens on the first
        stop, 0 days* → the address names neither a stop nor a built-in definition: a mistyped
        link, or one from a build that had a definition this one does not. Pick a stop or a
        definition.
      - *… is not walked on this data (the reason is beside it, under the slider)…* → the address
        names a definition the walk refused on the data held; its sentence beside the slider is
        step 7 or 8.
      - *This instance's walk carries no …, as a build without the policy definitions answers…* →
        the page knows the definition and the instance's answer carries none: a page left open
        across an update or a rollback of the instance. Reload; if it reads the same, it is
        reportable state **AE**.

      Read directly, `GET /api/patch-policy/walk?stop=` takes a stop's id or a definition's; an id it
      does not know is a `422` whose `detail` says *Input should be '0d', '1d', … or '30d-or-kev'*,
      every id the build accepts. The page never sends `stop`.
11. **The never stop's never-seen count, and what it does not show.** A device kept to the never
    stop never leaves the first version the window starts it on (the walk's
    `policies.never.initial_version`), so under that stop's count the page splits it by why, in
    place of the other stops' *… never seen were never in range…*: *A device that never updates
    stays on … Of the N never seen, F were already fixed in …, so the device never ran a version
    they affect. The other O fall outside every range NVD names…* The two kinds read differently:
    - **Already fixed** (`fix_installed_first`; the stop's `never_seen` less
      `never_seen_outside_affected_range`): the version the device keeps carries the CVE's fix on
      its line, so it never ran a version the CVE affects. An old CVE whose clock day falls in the
      window, years after its fix shipped, reads this way. These are a real never seen.
    - **Outside every range NVD names** (`never_seen_outside_affected_range`): no affected range NVD
      gives the CVE holds that version. Either the CVE affects only other versions, or NVD names no
      range for that version's line: NVD's ranges often stop naming a line once it reaches end of
      life, so a device left on an old line reads never seen for CVEs that may well affect it.
      These do not show the device was safe.

    How the count splits depends on the version the never device keeps, so it differs by app,
    track and window, and it moves whenever a new copy of LoonSec's data moves the window: the
    page prints both numbers for the view on screen. That version is the newest release available
    by the window's first day (`definitions.steady_state`): the never stop is a device that stops
    updating that day, not one already behind, so for the window's first 60 days it can run a
    newer release than the 60-day stop, which opens the window on the newest release it would
    already have installed. The 0-day stop opens the window on the release the never stop keeps. Where most were already fixed, the never stop can count fewer never
    seen than the 30-day stop, because the CVEs fixed before the version the device keeps are ones
    it never ran. Read the second kind as "NVD names no range here", not as "this device was never
    exposed"; the stops that install are the comparison that means something. The reference
    replays that ship with the build (§22 step 11) split their never stop the same way, in the
    same words, from the replay file's own `policies.never`. Not a fault.

12. **A CVE's fix is dated by a later version, or by none.** Not a refusal. A timeline often does
    not date the exact build LoonSec's data names as a CVE's fix: Fleet's history holds only the
    builds Fleet's catalog carried, from the day it began. Such a CVE is not left out. As ruled on
    2026-11-25, the walk counts the next dated version at or above the fix on the
    fix's line that the CVE's affected range does not cover (a version the CVE still affects never
    stands in for its fix; one held affected only by rule 5 can), and that version's day is the
    fix's day for every rule, the one that keeps an older-dated build of another release train
    affected included (a build of the fix's own train, or of the train of the version that dated
    it, is spared). Each CVE row says which version dated each fix in `fix_dated_by`: one entry for
    each fix LoonSec's data lists for the CVE on a line the path visits (the line of any version a
    device under any stop or requested definition runs during the window), in the data's order. LoonSec's data can list
    several fixes at one version (the fix itself, then each of NVD's bounds that lands there), and
    each is its own entry, counted on its own:
    - `fix` is the fix LoonSec's data names, and `named` is NVD's own fix version where the version
      LoonSec points at is not that exact one (null otherwise): the next listed version above it,
      or, where that one is still in the CVE's range, the first listed version above the range.
      NVD can name a build the Mac never got: for Chrome's Linux and Windows build 142.0.7444.59,
      LoonSec points at the Mac's 142.0.7444.60 of the same day, and `named` reads 142.0.7444.59;
    - for Chrome, NVD's build can be another platform's that Google numbered above the Mac's build
      of the same release. LoonSec keeps NVD's bound, and the fix counts from the first Mac build
      at or above it, which is a release late where NVD named such a build. As ruled on
      2026-11-25, three releases are corrected, and only for the CVEs that release's own Chrome
      Releases post names as fixed by it: a CVE on the post whose range NVD ends at the release's
      build counts from the Mac's own build read from that post, and `named` keeps NVD's build
      (106.0.5249.61 for NVD's 106.0.5249.62, 135.0.7049.41/.42 for 135.0.7049.52, and
      136.0.7103.48/.49 for 136.0.7103.59). Any other CVE NVD ends at one of those builds keeps
      NVD's range. One does: CVE-2025-3066, which NVD ends at 135.0.7049.52, is not on the
      2025-04-01 post that 135.0.7049.41/.42 shipped with; Google's 2025-04-08 post names it fixed
      in 135.0.7049.84/.85, and NVD's own description says "prior to 135.0.7049.84". Its `fix`
      135.0.7049.84 beside `named` 135.0.7049.52 is the build that fixed it, not a fault. NVD's
      114.0.5735.110 and 144.0.7559.99 keep NVD's bound too: LoonSec has not read which Mac build
      carries those fixes, so they can count a release late. A copy built before the ruling counts
      all three releases from the first Mac build at or above NVD's. That is LoonSec's data, the
      same on every source, not a fault;
    - `dated_as` and `on` are the version whose date the walk used, and that date. Dating a fix is
      not clearing it: a device clears the CVE when it installs a version outside the CVE's
      affected range that rule 5 does not keep affected. A fix the timeline dates itself is its own
      `dated_as`, since LoonSec's data is the authority on its own fixes, and a later version
      standing in for an undated fix is always outside the range. LoonSec's data never points a
      fix inside its own CVE's affected range: an entry whose `fix` the row's `affected_text`
      covers is walked as given, though installing that fix clears nothing, and is reportable
      state **AD**, with the CVE row;
    - `how` is `fix` when the timeline dates the fix itself, `next_dated` when it dates a later
      version outside the range instead, and `undated` when it dates nothing at or above the fix on
      that line outside the range, or LoonSec's data names no fix version there. An `undated` line
      has no fix a device could install, so the CVE stays open on it until the device moves past
      its affected range.

    `counts.fix_dating` totals the entries over the rows the walk lists. A Jamf or Fleet view reads
    `next_dated` far more often than Public. Open the same CVE on the Public view and compare `on`
    with the fix's day there:
    - `on` weeks or months later is the timeline's gap, not a defect: Public shows the vendor's own
      dates, and a fix older than the first version a timeline dates is dated by that version.
    - `on` earlier means the next dated version is a build of a later release train that the vendor
      shipped before the fix, which a line holding several trains allows. It stands in for the fix,
      so rule 5 spares it, where Public, dating the fix itself, keeps that build affected. The two
      views differ there; neither is a defect.

    On Public, `next_dated` appears only where LoonSec lists a version without a date.
    `how: next_dated` or `fix` with no `dated_as`, or a `next_dated` entry whose `dated_as` the
    CVE's affected range covers, is reportable state **AE**.

    On the page, the list of CVEs gives each row's `fix_dated_by` on a line beneath the row, *Fixes
    of CVE-…, as this source dates them:*, one list item per entry (two entries at one version are
    two items: the fix, then NVD's bound that lands there, with `named`): a `fix` entry is the fix
    and the date the source gives it, with nothing more; a `next_dated` entry reads *…: not dated by this source, so counted from …,
    the first version at or above the fix that it dates outside the CVE's affected range, on …*
    (a version the source dates inside the range is passed over, so this can be later than the
    next version the source dates); an `undated` one reads *…: this source dates no version at or
    above it on the … line outside the CVE's affected range, so this CVE is walked by its affected
    ranges there* (*No fix version on the … line in LoonSec's data…* where the data names none). NVD's own
    version follows in brackets where `named` differs. Where the fix is an earlier build of the
    release NVD names (the same major.minor.build, a lower last number: the Mac-build correction
    above, the only place LoonSec's data lists a fix below NVD's version), the brackets say why:
    *(NVD names …, another platform's build of the same release; the vendor's release post gives
    the Mac's build …)*. A `fix` above NVD's build, as CVE-2025-3066's is, keeps the plain
    *(NVD names …)*. Where the version that dated a fix is dated on
    the timeline's first day (`inputs.timeline.first`), the line goes on *Fleet's history begins
    here* (or Jamf's): the fix is older than anything the source holds, and its `on` is where that
    history starts, not a day the fix shipped. Evidence › *Fixes dated* gives `counts.fix_dating`,
    over the lines a device under any stop or requested definition runs in the window.
    A copy of LoonSec's data from before 2026-11-25 still lists `fixed_version_not_in_timeline`
    among the exclusion reasons; the walk counts it 0, and the page's exclusion table says it is no
    longer a reason. Since the same day LoonSec's data no longer excludes a CVE as
    `fixed_version_not_in_catalog` either: it lists a fix the track's version list does not hold
    at the next version at or above it, with `named`. A copy built since counts that reason 0, and
    the table says it is no longer a reason; an older copy can still count some. Not a fault.
13. **A loaded policy definition installs a release no stop does, or a severity counts from a
    CVE's clock day.** Not a refusal. A definition is walked by the rule
    [patch-policy.md › Policy definitions](patch-policy.md#policy-definitions) states:
    - A trigger names the release that fixes a CVE of its kind, dated as step 12 dates a fix. It is
      due `within_days` after the later of two days: the day that release is available, and the day
      the fact was knowable. *Patch on a KEV* installs a fixing release on the day the CVE was added
      to the list when the release was out first, and on the release's own day when the listing came
      first.
    - It installs the fixing release it names, not the newest: a CVE listed after newer releases are
      out installs its fix, and the newer releases wait for their own days. *The N updates this Mac
      makes* says what installed each one: *… for CVE-…, on KEV since …*, *… first rated critical on …*, or,
      under *30 days, same day on a KEV*, *30 days after its date* for a release no trigger named
      sooner.
    - A severity trigger counts from the day LoonSec's data says the CVE first scored critical (or
      high or critical), where the data states it (`first_scored`, read when present). Where it does
      not, the CVE's clock day stands in, with today's severity (ruled 2026-11-28). The sentence under
      the slider gives how many listed CVEs that is (*… the CVE's clock day stands in, with today's
      severity (N of the listed CVEs)*). Each such CVE's severity carries *today's severity; its
      clock day stands in*, and a stated day reads *first critical …*. Where the clock day stands in,
      a CVE that became critical only later is counted as critical from its clock day, before its
      score was known: read that row's outcome with the basis beside it. The walk's
      `cves[].knowable` gives each day and its basis, and `counts.knowable` counts them.
    - The window can open on a release a trigger installed before or on its first day: *The Mac
      started the window on … because of …*. Under *30 days, same day on a KEV*, that is a release the 30-day stop
      has not installed yet. Under *Patch on a KEV* and *Patch only on a critical*, the window opens
      on the release the never stop keeps.

    A definition can install a release that all eight stops skip. The CVE's fix list includes
    fixes on that line. If its affected range is ambiguous there when the definition runs it,
    read the definition's refusal in step 7.

**AD.** A patch-policy walk is refused because LoonSec's data does not hold up — the walk of
LoonSec's own dates disagrees with the totals published with it (`parity`), no window of the app
has totals this build matched (`unchecked`), the data fails the walk's check
(`document_invalid`), it names a held line it does not date (`ceiling_line_undated` on
Public), or a Jamf or Fleet timeline is refused over builds of a channel the data names under
`other_channels` and does not list in full (`too_many_unmatched`, with Firefox ESR builds among
`facts.in_reach.unmatched`, say), or a policy definition is not walked on it (`kev_unknown`,
`severity_unknown`, or `branch_ambiguity`, step 7) — and reads the same after the next day's exchange. Report the
sentence as worded, the app, track, source and window asked for, `feed.docId` and `feed.asOf`
from `GET /api/patch-policy/apps`, and the build from Settings › Support (§8). A walk that was
shown is reportable state **AD** too when a CVE row's `fix_dated_by` names a `fix` the row's own
`affected_text` covers (§33 step 12): report that CVE row with the same.

**AE.** A patch-policy walk is refused as a defect in LoonInspect: its own totals disagree
(`invariant`), the timeline or the request it built is refused (`timeline_invalid`,
`request_invalid`), a built-in policy definition cannot be walked (`definition_invalid`, step 8),
or a Jamf or Fleet timeline is refused over versions that are plainly the
track's own (`too_many_unmatched`, `no_matched_versions`); or, with the container up and the
account holding **app:read**, the page cannot read LoonSec's data's state or a walk (§22 step 11,
step 10), or cannot draw a walk it read, after a reload; or a walk that was shown says it dated a
fix by a version it does not name (`fix_dated_by` with `how: fix` or `next_dated` and no
`dated_as`, step 12), or dated an undated fix by a version the CVE's `affected_text` still covers
(`how: next_dated`, step 12). Report the sentence as worded (or the CVE row), the refusal's
`facts`, the app, track, source and window asked for (the page's address carries all four), and
the build (§8).

### An extension attribute cannot be approved for charts

If Devices › Attributes says it could not confirm chart permission, reload the page and check the checkbox for that connection and definition. If the row has disappeared, check the collection quarantine.

If an integer or date breakdown reports a nonzero `unparsed` count, repeat the request
with `exact=true` and the same `deviceScope` to see the stored answers.

If saving EA chartability returns “Extension attribute unavailable”, check that the
definition appears in the current tenant’s attribute registry for that connection.
Check the collection quarantine and whether a sweep has observed the definition.

If a breakdown says “Value charts are off for this extension attribute”, ask an admin
to review the chart setting for that definition on that connection. For “Unknown
attribute”, copy the current key from `GET /api/attributes` in the same tenant.
A quarantined definition is hidden there too.

## 34. "A CSV export is refused, empty, or shorter than the list"

1. If the export exceeds the row limit, narrow the Devices filter by connection, site, or department and retry. The server's `DEVICE_EXPORT_ROW_CAP` defaults to 100,000 devices.
2. If the file contains only headers, compare the list and export using the same filters, including `deviceScope` and the setting for departed devices.
3. If the download stops early, check the download status and compare the number of data records with the row count in the export audit event. A quoted CSV cell can span several lines. Retry the download if it was interrupted.
4. The filename carries the UTC export time and the latest successful device sweep for a single represented connection. `multiple` means the rows span connections; `none` means a single sweep ID is unavailable. The audit event lists the checkpoint for each represented connection, with null where no completed sweep is recorded. Devices can change after a checkpoint.
5. If the Export CSV button is missing, open Devices and check that the account has `device:read`. If the button has no count and is disabled, wait for the list or resolve its refusal. If the download fails, follow the displayed refusal. For the generic download error, check connectivity and that the response still carries its attachment filename.

## 35. "An attribute or group page shows no chart, no values, or a count that looks wrong"

If the Definition panel says “Could not load the definition”, reload and check its
connection and collection quarantine. Unknown metadata can mean the last Jamf census
did not return that field. Descriptions first populate on a successful census after upgrade.


1. Check the device scope above the chart. An empty scope result has no Macs to count. The table and CSV use the same filter. The extra attribute column appears in the table; the CSV uses its standard columns.
2. For a personal attribute or identifier, read the values in the table. If value charts are off for a custom attribute, ask an admin to check **Allow value charts** for its definition on its connection in Devices › Attributes. For an unavailable key, check the registry and collection quarantine. For a departed definition, check whether it still exists on the named Jamf connection.
3. A Mac with several answers can count in several bars. **Other** counts distinct Macs with omitted values. **No value** means a reported empty extension attribute. **Not reported** includes missing answers and, for built-ins, empty answers. A bucket without an exact device filter shows its count and explanation.
4. For a missing group, follow [the connection, list filters and census checks in §15](#15-i-deleted-a-smart-group-and-the-changes-page-says-nothing).
5. For **Daily attribute history**, compare the selected period with the start of the retained change log. Counts use UTC days and the current device filter. Open **Daily counts table** for the Macs present and each value’s count. A Mac can contribute to several values. If tracking is off or the definition is muted, check **Settings › Change tracking**. With no recorded changes, try a longer period. For an identifier or personal attribute, use the current device table. With more than twelve values, **Other values** counts Macs with at least one omitted answer on that day. Select the day in the chart or table to open Changes for that attribute, UTC day and device scope. A day with counts can have no edits. Group history also uses inventory observations. Changes lists only recorded membership additions and removals for the selected group and Jamf connection. For an unavailable attribute, check the key, connection and collection quarantine.
6. On a group page, the three membership counts and history use the page scope on that group's connection. Select a segment to filter the device table and CSV; **All Macs in scope** restores all three. If the scope cannot include another condition, simplify it before selecting the segment. A denied catalog read keeps the saved definition: check the connection's Jamf API role in [§15](#15-i-deleted-a-smart-group-and-the-changes-page-says-nothing). An incomplete read does not clear an earlier denial. If both catalogs report the same ID, check its group type in Jamf and rerun the catalog. Both kinds show the conflict until a new read. A successful empty read reports an empty catalog; the existing departure safeguards determine which definitions are marked gone.
   - **Unknown after an upgrade.** Earlier inventory stored an empty list and a missing list identically. A group ID recorded for a Mac still counts under **Members**. For any other group, membership stays **Unknown** until a complete list arrives. Earlier days in **Daily attribute history** can still show **Unknown** after the current count changes.
   - An older collector could convert a malformed numeric group ID into text. For a projected ID such as `7.5`, the upgrade checks whether the stored inventory actually listed that text ID. A genuine text ID, including one with a leading zero, keeps its identity. Compare the Mac’s group list with the next complete inventory on its Jamf connection.
   - Open the Mac on the same connection and check **Group memberships** and the inventory time. In the connection's device sweep, include group memberships and run the sweep. A catalog run refreshes group definitions. The device sweep reads the Mac's memberships.
   - If Jamf returns a complete list, an omitted group counts under **Not in**, including when Jamf returns an empty list. If the count stays **Unknown**, check whether the device inventory response includes `groupMemberships` as a list and every entry has a usable `groupId`. A partial list confirms the IDs it contains. Recheck the Mac after Jamf supplies the complete list.
7. On a Mac, the attribute link matches each listed value within the current device scope. If the ledger values differ from the current device answer (including whitespace), the current answer is missing, there are no values, or adding them would exceed a scope limit, the link opens the attribute in the original scope. Check the link title for which scope it uses. A missing connection or definition/group ID leaves the label as text. An ID containing a slash or an encoded slash also stays as text because the page URL cannot identify it reliably.

For missing nested group evidence, check Inventory and Definitions under **Settings › AI**, then check that Jamf returned both the smart and static group catalogs. Confirm the referenced group appears in its catalog. For denied or incomplete reads, check the API role and rerun the catalog. If the census cannot confirm current definitions, check the catalog run’s departure counts and rerun the catalog after the short or empty read. Existing installations establish that evidence on the first complete census after upgrade. Check duplicate group names or conflicting group IDs in Jamf. Explain follows one level and reads four rules at most. See [nested group evidence](ai-layer.md#when-a-smart-group-refers-to-another-computer-group) for lookup limits and §36 for other Explain failures.

## 36. "Explain this is not offered, or it shows facts and no answer"

1. With device read access, right-click an attribute value on a Mac or in a device row on an attribute page, a change row, or a group membership on either the Mac or group page. The question-mark button offers the same action with a keyboard or touch. A link keeps its ordinary browser menu.
2. **What is this?** opens the collected facts when AI is off. For a model answer, an administrator can check the AI feature flag, AI inference consent in **Settings › Data Sharing**, and the provider and **Explain this** switch under **Settings › AI**. See §13 for the settings and §11 for provider connectivity.
3. Read the reason in the panel. Check the selected evidence sources. Attribute and group clicks need inventory, and change clicks need the change log. A model with an unknown context limit needs a verified limit in AI settings. A timeout or unusable reply can still leave verified facts available. *Another AI request from this account is still running* means the account already had a question with the model, in another tab, the Prompt bar or a script using one of its API tokens: each account gets one at a time, so wait for that answer and ask again (§11 step 2). *Nothing was sent: LoonInspect could not confirm that the provider's local address is served by a program in this macOS user account …* (LoonInspect.app only) means the facts were not rendered or sent, because no program of this account was found listening at the card's loopback port: §48. If access or inventory could not be verified, check the session and database before retrying.
4. **What was withheld or not read** lists excluded sources and facts. A script-backed attribute can identify its input type even when its body is withheld. Script text requires verified on-device execution. A local endpoint address alone cannot establish that.
5. When a model does answer, start with **Verified facts**. In the [Explain benchmark](ai-layer.md#explain-held-out-evaluation), models sometimes gave the inventory time as the time of the underlying event. Compare the summary and any guess with the source record before acting.

## 37. "An account change is refused: *requires a signed-in browser session*, or *cannot reset your own password here*"

1. ***Account changes require a signed-in browser session…*** or ***The two-step sign-in policy can
   be changed only from a signed-in browser session…***: the request carried an API token. Creating an
   account, changing its name, roles or status, resetting a password, removing a second factor and
   changing the two-step sign-in policy answer only a signed-in browser, by design: each leaves something
   behind that outlives the token, so a leaked token could keep its reach after it was revoked. The same
   rule already held for minting tokens and changing your own password. Sign in to LoonInspect in a
   browser and make the change on **Settings › Accounts**. A script that provisioned accounts with a token
   stops here; reading accounts (`GET /api/accounts`, `GET /api/settings/mfa-policy`) still works with one.
   `docker compose logs app` has `session-only route refused an API token` with the path, and the audit
   file an `authz.denied` entry with `reason: session_only`.
2. ***You cannot reset your own password here. Use Change password on My Account, which asks for the
   current one.***: an administrator asked for the administrative reset of their own account. Change it
   under **My Account › Change password**. Forgotten, and signed out: another administrator resets it on
   **Settings › Accounts**.

## 38. "The devices list or its CSV export refuses an `ea` filter: *At most 20 extension-attribute filters*"

`GET /api/devices` and `GET /api/devices/export.csv` take `ea=<attribute id or name>` or
`ea=<attribute id or name>:<value>`, repeated, and list the Macs for which every term holds. The
Devices page does not send it; a script or an AI client does.

1. ***At most 20 extension-attribute filters (ea) per request; this one has N. Drop some, or use a
   device scope (deviceScope).***: the request carried more than twenty `ea` terms. Each is checked
   against the Mac's attributes, and the count is capped so one request's work stays in proportion. Ask
   for fewer, or express the selection as a `deviceScope`, whose `any` groups also say *one of these*,
   which repeated `ea` terms cannot.
2. ***An extension-attribute filter (ea) is longer than 1024 characters. Shorten the value.***: one term
   was longer than that. A value of that length is not one Jamf reports for an extension attribute;
   check that the script built the term it meant to.
3. Under the cap, an empty answer means no Mac holds every term at once: the terms are an AND. Ask for
   one term at a time to see which selects nobody.

## 39. "A connection's collections say Skipped, and nothing new arrives from its Jamf Pro"

Settings › Connections lists the connection as **Inactive**, the Last run column of its
collections reads *Skipped* (*Never*, for one that has not run yet), and the Overview's
status strip says *sweeps paused* for it.
Nothing is failing: LoonInspect is not contacting that Jamf Pro at all. An inactive
connection is not swept, its groups are not read, nothing signs in to it, and its webhooks
are refused. Its collections keep their schedules; each one, when it comes due, is marked
skipped with the reason instead of running, and its next due time moves on as usual.

1. **Confirm it is the switch.**
   `curl -s -b jar $BASE/api/mdm/connections/<id>/collections`: a collection that came due
   carries `lastRunStatus: "skipped"`, and its `lastRunSummary.reason` reads *Not run: this
   collection's connection is inactive, so its schedule is paused and Jamf Pro is not
   contacted…*. A `reason` of `within rate floor` is a different skip: the collection ran a
   short while ago, and its next occurrence runs. `docker compose logs app | grep 'connection
   is inactive'` has one line for each occurrence skipped.
2. **Who turned it off.** There is no switch on the page; the API's `isActive` is the only
   one. The audit file's `connection.updated` entry for the connection lists `is_active`
   among the fields changed, with who and when.
3. **Turn it back on**, if collection should resume:
   `curl -s -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -X PATCH -d '{"isActive": true}' $BASE/api/mdm/connections/<id>`.
   Each collection runs at its next due time. **Sync now**, or **Run now** on one collection,
   runs one at once.
4. **What the Overview says meanwhile.** A collection whose last run failed keeps reading
   *Failed*, and the Needs Attention panel keeps naming it: a skip does not replace a
   failure. Two of a device sweep's cadences after its last success, the panel also names it
   as stale, which is true, because nothing new has been read. Both clear when the
   connection is active again and the collection succeeds. A connection nobody means to keep
   is better deleted than left inactive.
5. **A run that closed *failed* with the same sentence.** Sync now or Run now was accepted
   while the connection was active, and the connection was made inactive before the run
   started. The run did nothing and asked Jamf Pro for nothing; the sentence is its whole
   record.
6. **A red line above the collections.** It is about this browser asking LoonInspect, not
   about Jamf Pro: it neither stops a collection nor says that one has stopped.
   - ***This connection's collections could not be read, which is not the same as having none.
     …*** → there is no row to show, and that is not an answer: the connection may have
     collections. Reload the page.
   - ***This list was not refreshed, because its collections could not be read again. …*** →
     the rows are what was read before. With no other red line, the change you just made was
     accepted and only the reading after it failed: reload before you make it again.
   - ***LoonInspect did not confirm the delete and gave no reason, …*** → the delete failed, or
     it worked and its answer was lost. Reload: a collection still listed was not deleted.
   - Any other sentence after **Delete** is LoonInspect's own. *Collection not found* → it is
     already deleted; reload. *Insufficient permissions* → your role does not hold
     `connection:write`; an administrator's does.

   When a reload brings the line back, or the delete fails again, the log says what became of
   the request: `docker compose logs app --since 30m | grep -E '/api/mdm/.*collections'` (in
   LoonInspect.app, the same `grep` on `logs/backend.log`, under **LoonInspect › Show Logs in
   Finder**).
   - No line from when you asked → the request never reached the app: it was restarting or
     unreachable (§4), or [a proxy in front](#a-proxy-in-front-answers-for-itself) answered
     for it.
   - `"status_code"` of 200 or 204 → the app answered, and the answer never reached the page;
     look at what sits between.
   - 403 → the *permission denied* line beside it names the permission your role lacks. 404 →
     the connection or the collection has been deleted; reload.
   - 500 → the *request failed* line carries the error. No `"status":"ok"` from
     `curl -s $BASE/api/health` → the database does not answer, or refuses the app: §4 steps 1
     and 2. Healthy → reportable **G** (§4).

## 40. "A request is refused with 413: *The request body is larger than the 2 MiB this server accepts*"

LoonInspect reads at most 2 MiB of a request body. A larger one is refused before it is read:
on the length it declares, or, sent without one, as soon as it passes 2 MiB. The answer is a
`413` whose `detail` is that sentence, sent with `Connection: close`. The cap is not a setting.
The pages and Jamf Pro's webhooks send kilobytes, and the MCP endpoint holds its clients to
256 KiB on its own ([mcp.md](mcp.md)), so a refusal means something else sent the body.

1. **Did the app answer, or the proxy in front?** The app's `413` is JSON carrying that
   sentence, and it leaves two lines in `docker compose logs app`: `request body refused:
   larger than the 2 MiB this server accepts…` with the `path` and `client_ip`, then the
   `request` line with the same request id and `status_code` 413. A `413` with neither line
   never reached the app: an HTML page (nginx's reads *413 Request Entity Too Large*) is the
   proxy's own body cap, `client_max_body_size` in nginx (§0, *A proxy in front answers for
   itself*). A `413` from `/mcp` whose body is the plain text *Request body too large* is the
   MCP endpoint's 256 KiB cap: the client sent a call larger than any of its tools takes.
2. **What sent it?** `docker compose logs app | grep "request body refused"` names the `path`
   and the `client_ip`.
   - `/webhooks/jamf/<id>`, from Jamf Pro: LoonInspect acts on `ComputerAdded` and
     `ComputerInventoryCompleted`, whose bodies are small, so a body that large belongs to a
     webhook set to some other event. Check the event on that webhook in Jamf Pro against
     [jamf-webhooks.md](jamf-webhooks.md).
   - Any other path, from a script or integration you run: send less in one request.
   - An address you do not recognise: something that can reach the port is sending oversized
     bodies. Each one costs the app at most 2 MiB before it is refused. Cap bodies at the proxy
     in front (README, *Behind a reverse proxy*), or keep the port off networks that should not
     reach it.
3. **A LoonInspect page shows the sentence**, or a Jamf Pro webhook for one of those two events
   draws it: that is a defect in LoonInspect, not a setting to change. Report the `path` from
   the log line and what the page was doing (§8).

## 41. "The Devices list refuses *OS version matches regex*: *the OS version regular expression is invalid*, or *exceeded the database time limit*"

`GET /api/devices` and `GET /api/devices/export.csv` with `osVersionOperator=regex` (the
Devices page's **OS version matches regex**) match the pattern in the database, under the same
time limit the device filter's EA regex conditions use. The Devices page shows either sentence
in place of the table.

1. ***The OS version regular expression is invalid. Check brackets and escapes, or choose 'OS
   version is' for one exact version.***: the database could not read the pattern. It reads
   PostgreSQL's regular-expression syntax, which takes the patterns a version needs (`^15\.`,
   `^14\.[5-7]`, `^(14|15)\.`) as most tools do. Two differences show up in practice: a named
   group (`(?P<name>…)`) is refused, and `\b` is not a word boundary there (`\y` is). Check for
   an unclosed bracket or parenthesis, then try again. An unreadable pattern is refused, never
   answered as an empty list, so an empty list means the pattern was read and no Mac's reported
   OS version matches it.
2. ***The regex device filter exceeded the database time limit. Simplify the expression or select
   a narrower Jamf connection and retry.***: one statement of the request ran past five seconds,
   or the database's own stricter limit. Nested repetition (`(.?){40}`) and back-references
   (`\1`) are the usual cause, and a version pattern needs neither. Filtering by connection,
   site or department as well leaves fewer Macs to test.
3. The match is case-sensitive, and a Mac that reported no OS version never matches. To see what
   the Macs report, list them with no OS version filter and read the OS version column.
4. ***The OS version regular expression would take the database too much memory to prepare. Use
   smaller repeat counts and fewer optional or word-boundary parts in a row, then try again.***
   (422; a device filter's EA regex rule says the same of *the EA regular expression*): the
   pattern was counted before the database saw it, and the automaton PostgreSQL would build for
   it is too large. PostgreSQL compiles a pattern before it matches anything, and the time limit
   does not bound the memory that takes. Three things make the count grow: optional parts in a
   row under a repeat (`(a?){100}`, or `(.?){40}` inside another repeat), word boundaries or
   anchors that can meet with nothing matched between them (`\y\y\y`, `(^|$)` several times
   over), and many back references (`\1`). A version or an attribute value needs none of them:
   `\d{1,3}`, `[0-9a-f]{64}`, `.{0,255}` and a 250-character list of alternatives are all far
   inside the limit ([KNOWN_ISSUES.md](../KNOWN_ISSUES.md) §11 has the count and what was
   measured). Shorten the repeat, or put a required character between the optional parts.
5. ***The OS version regular expression starts with '\*\*\*' or an option that changes its syntax
   ('(?b)', '(?e)', '(?q)' or '(?x)'). Write it in PostgreSQL's default syntax, then try again.***
   (422, and the same for an EA rule): those openings make PostgreSQL read the rest as a literal
   string or in another syntax, which the count in step 4 does not read. `(?i)` and the other
   options are taken. For a literal match choose **OS version is**, or `like` in a device filter.
6. ***The database is still preparing other regex filters. Try again in a few seconds.*** (503):
   patterns are compiled one at a time, and this request waited a second for its turn. Compiling
   an accepted pattern takes milliseconds, so this means a great many regex requests at once;
   one retry usually goes through. If it keeps happening, the access log shows who is sending
   `osVersionOperator=regex` or a `deviceScope` with regex rules.

## 42. "A list filter is refused as too long: *String should have at most 255 characters*"

`GET /api/devices`, `GET /api/devices/export.csv`, `GET /api/changes` and
`GET /api/jamf-patch/titles` answer 422 with a `detail` list whose entry reads `"type":
"string_too_long"`, `"loc": ["query", "<filter>"]`, `"ctx": {"max_length": 255}`. The boxes on
the Devices and Changes pages stop typing at 255 characters, so this is a script, an AI client
or a link edited by hand. Opened as a link, the Devices page says *Failed to load devices.* and
the Changes page says *String should have at most 255 characters*.

1. The second element of `loc` names the filter. Every free-text filter of these lists is bounded
   at 255 characters, the bound the MCP tools' text arguments carry: on the devices list `q`,
   `osVersion`, `site`, `building` and `department`; on the change feed every text filter
   (`q`, `artifact`, `version`, `model`, `osVersion`, `user`, `site`, `department` and the rest);
   on the Jamf Patch titles `q`. A value that long is not a name, serial, version or identifier
   Jamf reports, so check that the script built the value it meant to.
2. The searches test the value against every row, and the work grows with its length; the bound
   keeps one request's cost in proportion to the question, so one caller cannot hold the
   database's connections from everyone else.
3. The longer bounds are unchanged: `changedTo` on the change feed takes 512 characters,
   `deviceScope` 12,000, and each `ea` term 1,024 (§38).

## 43. "A Save is refused with *requires re-entering* a secret or key, and I did not change the URL"

The rule is the one [§3](#3-events-are-not-arriving-in-splunk-or-any-destination) describes for
destinations and AI cards, and connections keep it too: a connection's client secret, a
destination's `authSecret` and an AI card's API key are only ever sent to the URL they were saved
against. Here the URL that moved is the one your Save would have
put back. A Save is judged on the connection, destination or AI card as it stands when the Save is
written, not as it stood when your page loaded, so a Save that another one overtook is judged on
what the other wrote. Nothing your Save carried was written.

1. **Reload the page.** The URL now shown is the one saved, and the secret or key held is the one
   saved with it. Someone saved in between: another administrator, a second tab of yours, or an
   API token.
2. **Find that Save in the audit file.** Your refused Save is a `connection.updated`,
   `destination.updated` or `ai.config.saved` entry with `outcome: refused`. The entry for the same
   connection, destination or card just before it is the Save that went first, and its actor says
   who made it; an API token is named with its owner and the token's name.
3. **The URL now shown is one your team chose:** make your edit again on the reloaded page. There is
   nothing to re-enter unless you also change the URL.
4. **Nobody on your side chose it:** revoke the token, or disable the account, named in step 2. Then
   put the URL back and type the secret or key again in the same Save. Whatever is held for that URL
   is what the other Save typed; the secret or key you had stored was not sent there.

## 44. "Sign-in refuses every code with *Too many failed attempts*, from any network"

The second step counts refused codes against the account as well as the address (§20 step 4):
the tenth within an hour of the one before, from any mix of addresses and sign-in challenges,
locks that account's second step for an hour, the right code and recovery codes included. Wrong
codes sent for new recovery codes (**My Account**, from a signed-in session) count toward the same
ten, and while the lock lasts new recovery codes are refused with the same sentence. The
password step still answers; the code after it is refused again. The sign-in page reads *Too many
failed attempts. Wait a few minutes and try again.* The server's own sentence, which a script
sees, is ***Too many failed attempts for this account. Its second step is locked for an hour,
from every address; if you did not enter those codes, ask an administrator to reset your
password.***

1. **Confirm it is this lock.** `docker compose logs app --since 2h | grep "second step locked"`
   (LoonInspect.app: `logs/backend.log`). The line names the account (`email`), how many answers
   were refused (`refused`), from how many addresses (`addresses`), and when the lock ends
   (`locked_until`). The account's tenant audit file has `auth.mfa.locked` with the same; each
   refused code before it is an `auth.mfa.challenge.failed` in the `system` audit file, with the
   address it came from. No such line: it is the address lockout of §20 step 4. Wait it out.
   The line's `at` says which step used the budget up. `recovery codes` means a **signed-in
   session** sent the wrong codes while asking for new recovery codes: those refusals are
   `auth.mfa.challenge.failed` records in the account's own tenant audit file, under the account,
   each with its address, and step 3 applies whether or not the password is known, since a
   password reset also ends every session.
2. **Did the account's owner send them?** Ask. A phone whose clock drifted refuses every code
   (§20 step 9's clocks): set it right and wait for `locked_until`. A restart does not end the
   lock, since it is kept in the database; another administrator's password reset does (step 3).
3. **If not, someone else holds the account's password.** Another administrator resets it on
   **Settings › Accounts** (*Reset password*), which also ends its sessions and revokes its API
   tokens. Without the new password nobody can start another sign-in, and a challenge already
   handed out is refused. The reset ends the lock too: the owner signs in with the new password
   and the code straight away. An address that sent five or more of the refused codes still waits
   out its own lockout (§20 step 4), which no reset ends. With no other administrator, the
   break-glass account resets it; with neither, the lock runs to `locked_until`, and the owner
   then signs in and changes the password under **My Account › Change password**, which does not
   end a lock. Read this account's `auth.login.succeeded` records for a sign-in nobody
   recognises. An owner who holds a passkey can sign in with it meanwhile: the lock holds codes,
   and a passkey's answer is not one (§52 step 17). A reset removes the account's passkeys as well,
   the owner's included, so one added by whoever held the password stops working; the owner signs
   in with the new password and the code, and adds theirs again (§52 step 18).
4. **`addresses` is 1, and every caller shows as `127.0.0.1` or as the reverse proxy's address.**
   The app sees one address for everyone, so the address lockout is shared too, and one person's
   wrong codes can refuse everyone at that address. A container behind a proxy needs
   `FORWARDED_ALLOW_IPS` set to the proxy's address or subnet (README, *Is everything
   encrypted?*). LoonInspect.app believes no forwarded header, by design: everything that reaches
   it is on this Mac.
5. **The container log said `FORWARDED_ALLOW_IPS trusts every address` at start.** The setting is
   `*` or a `/0` network, so whoever reaches the port, or a proxy that appends to
   `X-Forwarded-For` (an AWS load balancer by default, nginx's `$proxy_add_x_forwarded_for`),
   chooses the address the lockout counts and the audit log records: the addresses in step 1 may
   be made up. Set it to the proxy's address or subnet (a compose network's subnet is in
   `docker network inspect <network>`), then `docker compose up -d`. The account lock holds either
   way; the address lockout and the audit trail's addresses need the setting right.

## 45. "Device history's Customize does not list a value: *Listing 1,000 of N values*"

**Customize** on a Mac's **Device history** lists the values a selected state recorded, with each one's
value then. One state's read lists at most 1,000 of them, so opening the device page stays quick for a
Mac with thousands of applications (four values each: version, short version, bundle version and the
App Store flag). Every inventory field is always listed; applications, extension attributes, groups and
the other sections share the rest, a short section whole.

1. ***Listing 1,000 of N values. Search to find the rest.***: the state records more values than one read
   lists. Type part of the name, bundle ID, path or value into the search box. After a pause the search
   covers every value the state recorded, and matches past the list join it.
2. ***Showing 1,000 of N matching values. Refine the search to narrow them.***: the search itself matched
   more than one read lists. Type more of the name or the bundle ID.
3. ***The values past those listed could not be searched.***: the search request failed; the listed values
   still filter. Change the search to send it again. If it keeps failing, reload the page; if the card then
   says *Device history could not be loaded*, sign in again and check `docker compose logs app` for the
   request to `/api/devices/<id>/history/point`.
4. A value no search finds is one this state did not record, or one the Change Log does not log: a section
   the sweep did not read, an application the Mac did not report, or a field turned off in
   **Settings → Change Log**. An Apple app under `/System` is offered only while that page's *Log Apple
   system apps (/System) individually* is on.

A script or an AI client reads the same list: `GET /api/devices/{id}/history/point?point=…` answers with
`choices` (at most 1,000) and `choicesTotal` (how many there are); add `q=` to search them. The MCP tool
`get_device_history_point` takes the same `q`.

## 46. "A password change says *Your password was not changed*, or a token or sign-in made during a reset stops working"

If the message says **this session ended**, sign in again and retry the change. A sign-out, an
expired session or switching organizations can end the session while the form is saving. The
password stays the same and the audit reason is `session_ended`.

Disabling an account, an administrator's password reset (both on **Settings › Accounts**) and a
password change on **My Account** end every credential the account holds, including the ones being made
at that moment: a sign-in still checking the old password, an API token being created, a switch to
another organization, a two-step sign-in between its steps. Those finish, and are then refused. Each
step below is one of them; outside the minute of a change to the account, none of them happens.

1. ***Your password was not changed: it was changed or reset elsewhere, or the account was disabled,
   while this change was being made…***: My Account's change ran at the same moment as another change to
   the account (an administrator's reset or disable, or a change from another browser), and the other one
   stands: this one wrote nothing. If the page signs you out, sign in with the password the other change
   set, which for a reset means asking the administrator who made it. Not expecting a change: the audit
   file's `account.password.reset`, `account.disabled` or `account.password.changed` entry from that
   minute names who, beside this attempt's own `account.password.changed` failure with
   `reason: contained_in_flight`; the container log has `password change refused: … while this change
   was in flight`.
2. **An API token created around a reset or disable answers 401**, and it is not on the API Tokens page:
   the session that created it had signed in before the account was contained, and the containment ends
   it with the rest. Re-enabling a disabled account does not bring it back. Create a new one once signed
   in again. The container log has `API token refused and revoked: it was created while …` with the
   token's id the first time it is used. If the account's owner did not create it, someone holding one of
   the account's sessions was creating tokens while it was contained; the reset or disable still ended
   them, and the audit file's `token.created` and `auth.login.succeeded` entries before it show which
   session and from where.
3. **Signed out on the first page after signing in**, in the minute the password was changed or reset:
   the sign-in checked the password the change replaced, so the session it made is ended. Sign in again
   with the current password. The container log has `session refused: it was signed in while the
   account's password was being changed or reset`; when its owner did not sign in at that moment, read the
   audit file's `auth.login.succeeded` entries around the change for the address it came from.
4. ***The sign-in challenge has expired or is not valid***, after a password change or reset: a code for
   a password step taken before it (§20 step 2). Start again with the current password.
5. **A browser signed in with a passkey is back at the sign-in page** after a password change, a reset or
   a disable: those end passkey sessions as they end password ones, a passkey sign-in finishing at that
   moment included. A password change or a disable leaves the passkey: sign in with it again, unless the
   account is disabled (§52 step 7). An administrator's reset removes the account's passkeys as well: sign in
   with the new password and add yours again under My Account › *Passkeys* (§52 step 18).

## 47. "LoonInspect.app says another program answered on its port"

The window reads **LoonInspect could not start** (or **The local service stopped**, after **Check for
Updates Daily** changed or the server crashed), and the sentence under it names *Another program on this Mac
answered on 127.0.0.1:N, the port LoonInspect started its server on*. Up to 1.9.1 that port was free for a
second or two at each start, and any program on this Mac, run by any account, could open it first: update the
app. A later one opens the port itself and keeps it until it quits, so something on this Mac answered for a
port it does not hold, such as a filter for loopback traffic: report it (§8). Either way the app
opens the workspace only when `/api/health` answers with the random identity this start gave its own
server, while that server is still running. An answer without it, or a redirect, stops the start before the
window loads the page, before the setup claim token is handed over, and before `run/mcp.json` tells MCP
clients where to connect. The check itself sent that program one `GET /api/health`, with no cookie and no
credential, and a redirect is not followed. The app's other question, about collection runs in progress,
carries this start's token, and is asked only once its own server has answered.

1. **Name the program.** In Terminal, with the port from the sentence:
   `lsof -nP -iTCP:<port> -sTCP:LISTEN`. Its COMMAND, PID and USER columns say what is listening and which
   account runs it. `logs/shell.log` has the matching line, *health: 127.0.0.1:N/api/health answered 200
   with no instanceId* (or *with another instanceId*, or *with a body that is not the backend's JSON*; a
   program that redirects reads *answered 302 with a redirect*), and says whether the server LoonInspect
   started was still running then.
2. **A program you know**: a development server, a tool that remembers its own port, or LoonInspect opened
   by another account on this Mac at the same moment (COMMAND `Python`, USER that account). Quit it or move
   it to another port, or leave it, and reopen LoonInspect: while the port is taken the app picks a free
   one at launch. The window's address then changes, and a password manager's saved sign-in for the old
   address may not fill ([`macos-app.md`](macos-app.md), *What it leaves out*).
3. **Nothing is listed**: the program answered and let go of the port. Quit LoonInspect, move
   `~/Library/Application Support/LoonInspect/preferred-port` aside so the next launch picks a new port,
   and open the app. A start whose own server answers opens as always; every start and every restart is
   checked the same way.
4. **A program you do not recognize, or one another account on this Mac runs** that has no reason to be
   listening there: report it to whoever looks after this Mac, with the `lsof` line and `shell.log`. It was
   waiting on the port this app was about to load its workspace from. When the window read **The local
   service stopped**, it had emptied the page it had open before the server stopped, so the page's own
   requests did not reach that program either. The exception is a `shell.log` line just before, *the
   window's page was not replaced with an empty one within 2 s*: then they may have, and changing the
   password of the account that was signed in ends its sessions (§46). MCP clients meanwhile answer
   *LoonInspect is not ready* (§29 step 5), because no `run/mcp.json` was written for them to follow.

## 48. "An AI request in LoonInspect.app says *Nothing was sent to 127.0.0.1:…*"

LoonInspect.app only. Every user account on a Mac shares its loopback addresses, so the port an
AI card names (1976 for Apple's `fm serve`, 11434 for Ollama) belongs to whichever account's
program bound it first. Before each AI request to a loopback address, the app checks that a
program running in its own macOS user account is listening there, and when none is it sends
nothing: no facts, no question, no saved key. The Prompt bar, **Send** and **Load models** on
Settings › AI, the Vulnerabilities lever, the rule draft, a group proposal and exclusion ranking
on Data Sharing show the sentence. **Explain this** gives it as its reason (§36). An inventory
summary records `listener_unverified`. AI Activity lists the attempt as *Not sent: port not held
by this Mac account*, and `logs/backend.log` has `ai wire: nothing sent to 127.0.0.1:…`. A
question's row in the disclosure log stays, because the Prompt bar and the other routes write it
before they ask, as for a timeout; an Explain click writes none. A container deployment never
says this, because its loopback is its own.

1. ***… no program in the macOS user account running LoonInspect is listening there …*** → start
   the server in this user account: `fm serve` in Terminal (closing that window stops it), or
   Ollama. Then retry; the app checks again after two seconds. To ask the question the app asks,
   run this in Terminal in the same account, with 11434 for Ollama:
   `lsof -nP -a -iTCP:1976 -sTCP:LISTEN -u "$(id -u)"`. It lists the program only when it is
   one of this account's.
2. **The server is running and the sentence stays.** Then it is running in another user account,
   or as root (`sudo fm serve`, a LaunchDaemon): the step 1 command lists nothing while
   `curl -s http://127.0.0.1:1976/health` answers. That answer comes from a program LoonInspect
   will not send to. Quit it in the account that started it (an administrator finds it with
   `sudo lsof -nP -iTCP:1976 -sTCP:LISTEN`), then start your own.
3. ***… could not check which macOS user account is listening there …*** → lsof did not answer
   within five seconds, or failed. Retry. If it repeats, run the step 1 command: the error it
   prints is the reason, and `logs/backend.log` says `lsof did not answer` on the refusal's line.
4. **A Base URL other than 127.0.0.1.** `localhost`, `[::1]` and any name that resolves to
   loopback are checked the same way, and the request goes only to the address the check
   proved. The Mac's network address and its `.local` name are not loopback and are not checked.

## 49. "A name or version ends in an ellipsis, or a Mac's sweep says *was not recorded*"

Every value LoonInspect keeps about a Mac's current state sits in a column of fixed width: 64
characters for an application's version, a serial number, a UDID or a management ID; 255 for an
application's name or bundle ID, a computer name, a site, or the name of a configuration profile,
group or extension attribute; 32 for the macOS build and the processor architecture. A value Jamf
reports that is longer than its column is **shortened to fit and ends in `…`**, an application
version Jamf reports as null is stored empty, and a NUL or a broken Unicode character (an unpaired
surrogate) is dropped — and the Mac records. The observation ledger keeps the whole value, so
**Devices › Changes**, the Mac's history and a `device.inventory` event's application entries carry
it whole; the Devices and Applications pages, and `addedApps` on `device.inventory.changed`, carry
the shortened one.

1. **A value ends in `…`.** Jamf reported it that long. Open the computer in Jamf Pro and read it
   there: an application's version under Inventory › Applications is what that app's own bundle on
   the Mac says. There is nothing to fix in LoonInspect; if the value is not one you expect, the Mac
   is where to look. A
   shortened version cannot match a version the vulnerability library or a Jamf patch title knows.
2. **A device sweep's run log says *device failed; sweep continues*, and its `error` reads *Jamf
   computer ID N (serial S) was not recorded: … it reports is longer than the 64 characters
   LoonInspect stores* (or *… holds a character LoonInspect cannot store*).** The value is one that
   cannot be shortened — an ID (the computer's, a department's or building's, an extension
   attribute's) is never cut, because a cut ID names a different object — or one in a place this
   build does not bound. The sentence names the value as closely as the database said and where on
   the computer's record in Jamf Pro it lives. Nothing from that read of the Mac was saved, so it
   keeps the inventory recorded before until the value changes; every other Mac records, and the
   census still runs and counts that Mac as present (§16). Check the value the sentence names in
   Jamf Pro. If it looks ordinary, report the run's ID and the error code the sentence ends with.
3. **The same sentence after Update this device, or on a webhook run.** It is the same value, read
   for one Mac: the device page shows it where the update failed, and a webhook run carries it as
   its error. Step 2.

## 50. "Ollama runs out of memory during inventory summaries, or its model keeps reloading"

Ollama's MLX runner keeps every prompt it has answered and has no setting to bound that, so
LoonInspect unloads a model that has grown past `OLLAMA_MEMORY_GROWTH_LIMIT_GIB` (4 unless `.env`
says otherwise) and lets it load again. [What the limit does and why](inventory-summaries.md#ollama-memory-limit)
has the measurements. Four log lines carry this path, and all four begin with `Ollama m`.
LoonInspect.app has no `.env`: it always runs at 4 GiB, and its container log is `logs/backend.log`
under `~/Library/Application Support/LoonInspect` (§25).

1. **Is it this?** On the Mac that runs Ollama, run `ollama ps` twice, a minute apart, while
   summaries are being written.
   - RUNNER reads `mlx` and SIZE climbs → this path; go to step 2.
   - SIZE does not move → not this path. The model is as large as it will get, and the Mac is
     short of memory for it: two rows are two models loaded at once, and a single row larger
     than the Mac can spare needs a smaller model in **Settings › AI**. A RUNNER other than
     `mlx` takes its memory once at load and LoonInspect never unloads it.
2. **What the limit did.** `docker compose logs app --since 30m | grep "Ollama m"`
   (LoonInspect.app: `grep "Ollama m" logs/backend.log`):
   - `Ollama model … unloaded by LoonInspect: it had grown … GiB past its starting size of … GiB`
     → the limit is holding. Each line is one unload, and names how long summaries paused for it.
     The starting size is the model's SIZE in `ollama list`, or the least LoonInspect has seen it
     hold just after a summary when that is lower.
     Out of memory all the same means the Mac has less room than the limit plus about 2 GiB,
     which is what five prompts add before the next check: lower
     `OLLAMA_MEMORY_GROWTH_LIMIT_GIB` in `.env` beside `docker-compose.yml`, then
     `docker compose up -d`; in LoonInspect.app, choose a smaller model. If `ollama ps` shows
     the model still at the SIZE it had grown to, and climbing, straight after such a line,
     that is reportable state **AF**.
   - `Ollama model … did not unload: … something else is using this model` → Ollama unloads a
     model only while no request is running on it, and for 75 seconds one always was. Summaries
     had stopped sending, so the requests are something else's: a chat window, an editor
     plugin, a second LoonInspect on the same Ollama, or a long run of Prompt bar and Explain
     questions. Stop it or point it at another model, or raise the limit if that use is
     expected. The line is written once, and again only after a check that held; summaries
     pause up to 75 seconds at every fifth summary until then.
   - `Ollama memory limit not checked: …` → LoonInspect could not ask. The line carries Ollama's
     answer and the address it tried. The limit needs `/api/ps`, `/api/tags` and `/api/generate`
     beside `/v1`; a reverse proxy in front of Ollama often routes only `/v1`. From the machine
     LoonInspect runs on, `curl -s <address>/api/ps` should list the loaded model. Summaries are
     still written; they run without the limit until this is fixed. Written once per reason.
   - `Ollama memory limit check failed unexpectedly` → a defect. Report it with the error type
     and stack locations the line carries (§8).
3. **No line, and SIZE climbs.** In order:
   1. `grep OLLAMA_MEMORY_GROWTH_LIMIT_GIB .env` → `0` turns the limit off. Remove the line or
      set a number of GiB, then `docker compose up -d`.
   2. **Settings › AI**, the OpenAI-compatible card → **Service type** must read **Ollama**.
      **Another compatible service** and **OpenAI** are never checked. **Automatic** is checked
      only at Ollama's standard address, port 11434 with the path `/v1`.
   3. `LOG_LEVEL` in `.env` → at `WARNING` or above the unload line is never written (§0). The
      limit still holds; `ollama ps` shows SIZE drop back each time.
   4. SIZE in `ollama ps` less the model's starting size → under the limit, nothing is due
      yet. The starting size is the model's SIZE in `ollama list`, or the SIZE `ollama ps`
      shows just after the model loads when that is lower. The check runs after every fifth
      summary the model answers, so a short run can end before the first one.
4. **The model keeps reloading, or summaries are slower than before.** Each reload follows an
   `unloaded by LoonInspect` line, so count them. On a Mac with memory to spare, raise
   `OLLAMA_MEMORY_GROWTH_LIMIT_GIB`: the model then holds that much more and reloads less often.
   A line after every fifth summary means the model loads more than the limit above the
   starting size the line names: raise the limit past that difference.
   `0` never unloads, which is the behaviour before the limit existed. LoonInspect.app cannot
   change the limit; a reload there costs a few seconds every dozen or so summaries.
5. **The share log in Settings › Data Sharing lists `ollama_memory_limit`.** One row per check,
   to the Ollama address, with no fields: the check sends the model's name and nothing of the
   fleet.

**AF.** The log says `unloaded by LoonInspect`, and `ollama ps` straight afterwards shows the
model at the size it had grown to and still climbing. LoonInspect writes that line only after
Ollama's own list stops showing the model over the limit, so the two disagree. Report the unload
lines, two `ollama ps` outputs a minute apart, `ollama --version`, the model's tag, and the build
(§8). Until it is answered, restarting Ollama returns the memory, and a model whose RUNNER is not
`mlx` does not grow.

## 51. "The Mac app will not update itself, or quit to update and did not come back"

A LoonInspect.app built with LoonSec's update key has **LoonInspect › Check for Updates…**
([`macos-app.md`](macos-app.md#updates)). Only a person choosing it, from the menu or from the
page in the app's own window (step 8), reads the app's signed
update feed: the address the app carries, on `github.com`, which hands the file over from
`release-assets.githubusercontent.com`. Check for Updates Daily and `UPDATE_CHECK` do not
change that, and nothing else in the app asks it; a configuration profile that manages updates
turns it off (step 9). Sparkle's windows carry an update that
works; a failure, or nothing to install, is a sheet on LoonInspect's window. From **Ready to
Install** on, the update goes in at the next quit, whether or not **Install and Relaunch** is
pressed; a quit while it downloads, or while Sparkle unpacks and checks it, installs nothing
(step 6). Every step, and every sheet word for word, is an `in-app update:` line in
`logs/shell.log` (**LoonInspect › Show Logs in Finder**).

1. **Which build is this?** Each launch's `shell.log` says it once:
   - *in-app update: ready, Sparkle … The feed is …* → this build updates itself from that
     address. *…named by UPDATE_FEED_URL in the app's environment* means it was started with
     another feed, a release candidate's; open it from Finder or the Dock to read its own.
   - *in-app update: off. This build carries no update feed address (SUFeedURL) and no update
     signing key (SUPublicEDKey)* → this version cannot update itself, and its menu has no
     Check for Updates…. Take the newer disk image from the release page once
     ([`macos-app.md`](macos-app.md#updates), *By hand*); releases from one that can update
     itself on come through the menu.
   - *in-app update: off. A configuration profile sets UpdateAuthority to MDM* → the
     organization installs this Mac's LoonInspect updates: step 9.
   - *off* naming one key and not the other, or *Sparkle refused to start with this build's
     settings* → a fault in how that app was built. Install the release's disk image, and
     report the line with **LoonInspect › About LoonInspect**'s version and build (§8).
   - Check for Updates… is dimmed → a check, a download or an install is already under way, and
     Sparkle's window for it is open; or the app is quitting.
2. **Read the `in-app update:` lines of the attempt**:
   `grep 'in-app update' ~/Library/Application\ Support/LoonInspect/logs/shell.log`. A sheet's
   line comes right after *Sparkle stopped while …*, which says the stage it stopped in and what
   Sparkle and the system said, whole. Each sheet names its next check:
   - *LoonInspect could not read its update feed at … (…)* → step 3. Nothing was changed.
   - *The update feed was refused* or *The download was refused* → step 4.
   - *The download of … stopped: …* → the connection dropped while it downloaded. Ask again: the
     download starts over. If it stops again, step 3.
   - *The update was not installed: macOS's permission prompt was cancelled* → step 5.
   - *macOS did not let LoonInspect start its installer (…)* → nothing was changed. An
     administrator installs the release's disk image by hand.
   - *LoonInspect cannot update itself from here*, with Sparkle's sentence about *a read-only or
     a temporary location* → it was opened from the disk image, or from a copy macOS moved
     aside. Copy LoonInspect to the Applications folder, open it from there, and ask again.
   - *No update to install* → nothing is wrong: the signed feed offers nothing newer. When
     **Settings › Support › Updates** names a newer release anyway, that release's feed is not
     published yet; the feed, not that notice, decides what the app installs (step 8 quotes what
     the page then says).
   - *refused a check …; only a person's request, LoonInspect › Check for Updates…, reads the
     feed. Nothing was sent.* → nothing is wrong. Sparkle wanted to ask on its own and was
     turned away.
   - *Cancel was pressed while downloading …; nothing was installed* → nothing is wrong: the
     download was cancelled in Sparkle's window, and no sheet follows. Ask again for the update.
   - *Check for Updates… stopped (Sparkle error N): …* → none of the above. Report the sheet's
     line and the *Sparkle stopped* line above it (§8).
3. **Can this Mac reach the feed?** In Terminal:
   `curl -sIL https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml`.
   The last status line reads `200` once `release-assets.githubusercontent.com` has handed the
   file over. No answer, or a proxy's page → behind an egress allowlist the app needs
   `github.com` and `release-assets.githubusercontent.com` on port 443, and only when a person
   asks. A `404` at the end → the latest release carries no feed (§25, *Maintainer: the update
   feed*, *was published without appcast.xml*); take its disk image by hand. With
   `UPDATE_FEED_URL` set, ask the address it names instead.
4. **A signature sentence is the mechanism working.** The feed, or the download, did not verify
   with the update key the app carries, and nothing was installed: the version in the sheet is
   still the one running. Stop there. Install that release from nowhere else until its release
   page says why. Compare the release's files with its `SHA256SUMS`: in a folder holding the
   downloaded files and `SHA256SUMS`, `shasum -a 256 -c SHA256SUMS`. Then report privately
   (**Settings › Support**, *Report a vulnerability privately*) with the sheet's two lines from
   `shell.log`. A damaged download reads the same, so one more Check for Updates… is fair; a
   second refusal is the report.
5. **macOS asked for an administrator** (*LoonInspect wants permission to update*). It asks when
   this account cannot change the app or the folder it is in: a standard account in
   `/Applications`, or an app copied there by another account.
   `ls -ld /Applications /Applications/LoonInspect.app` shows the owner and who may write. The
   two ways out: an administrator approves the prompt, or LoonInspect moves to the Applications
   folder in your home folder (`~/Applications`), where no approval is needed. A cancelled
   prompt leaves the installed version running, and its sheet says so.
6. **It quit to update and did not come back.** Open it from Applications. If macOS refuses to
   open it, §25 step 1. Once it opens, its `shell.log` says *in-app update: this is …, the
   version the update of … asked for*, or *the update of … set out to replace … with …, and
   this is …*: the update did not go in, and the version named last is the one running. When it
   says the record *does not read as an update's record*, or the session that asked said it
   *could not write update-attempt.json*, it cannot tell: **LoonInspect › About LoonInspect**
   names the version running. When the session that asked said *UPDATE_CHECK* or
   *UPDATE_CHECK_URL from this app's environment is not carried across the relaunch*, the line
   says why: its value is longer than 2048 bytes, or has a character in it that does not print.
   The launch after the update got no such variable from that session, and its *update check:
   the backend is told …* line says what the backend was told then (§25 step 9); quit that
   launch and open the app with the variable in its environment to have it again.
   If the new version opens and its server will not start
   (§25 step 2), choose Check for Updates… for a newer release; the updater starts before the
   server. Otherwise put the previous release back from its disk image, dragged onto
   Applications over the new one: Sparkle keeps no copy, and steps back never. §25 step 5 says
   what an older release can read of a database a newer one migrated. The data is not in the
   app: the database, the keychain items and the preferences stay where they were through an
   update and a step back.
7. **A collection run was in progress.** The quit that installs an update asks first
   ([`macos-app.md`](macos-app.md#updates)): a sheet on LoonInspect's window reads *A collection
   run is in progress on `<connection>`. Updating now stops it. What it has already written is
   kept, and it runs again on its schedule.*, ends with what **After This Run** will do (*installs
   … and reopens* or *quits, and … is installed as it quits*), and offers **Update Now** and
   **After This Run**. `shell.log` has the sheet word for word, then what happened:
   - *Update Now was chosen; the device sweep on … (job …, since …) ends interrupted* → the run
     stopped with the quit. Its row (the panel under the connection after **Sync now**, or
     `GET /api/runs/<jobId>` with the job named in that line) reads `interrupted`: *interrupted:
     LoonInspect quit while this run was waiting on Jamf; it runs again on its schedule* (§1 step
     8). What it had written is kept. It runs again at its collection's next occurrence, or at once
     with **Sync now** in the updated app.
   - *After This Run was chosen; waiting from …* → the app stayed open and asked every 15 seconds.
     *still waiting … another collection run started meanwhile* names a run it then waited for too.
     *the wait that began at … ended at …: no collection run is in progress. Now, as After This Run
     said: …* → the runs ended on their own (their rows read `succeeded` or `failed`), or with a
     crash of the server, which `shell.log` names, and the app did what the sheet promised.
     *…ended at …: LoonInspect was quit* → a quit came first: the update went in at it, and a run still in progress reads `interrupted`, as above. *still
     waiting … no answer (…)* → the backend missed an ask, and the wait went on. *…without an
     answer 3 times in a row (…)* → it missed three, 15 seconds apart; the update went in, as at a
     quit it does not answer. *…the update is no longer waiting to be installed* → Sparkle ended
     the attempt (its sheet, and *Sparkle stopped …*, say why): nothing went in.
   - *LoonInspect was quit while it asked about the collection run in progress* → the app was quit
     with the sheet up: the update went in, and the run reads `interrupted`, as above.
   - *… goes in at this quit without asking whether a collection run is in progress: …* → nothing
     was asked, and the line says why: the quit came from a logout, a restart, a shutdown or a
     signal, or the backend was not running, was restarting, or did not answer within 2 seconds. A run
     in progress reads `interrupted`, as above. *the local server answered …* with a status →
     backend.log says why; a 403 there, or *…is not the list of runs this version of the shell
     reads*, means the app and its backend disagree: report it (§8).
   - *no collection run is in progress, so nothing was asked* → nothing was stopped.
   - No `in-app update:` line at the quit, a run reads `interrupted`, and the next launch says
     *this is …, the version the update of … asked for* → the quit came in the moments before
     **Ready to Install**, while Sparkle prepared the new copy, when nothing had told the app that
     a quit would install it ([`macos-app.md`](macos-app.md#updates)). It is not asked there.
   - The row still reads `running` once the app is back → the backend was killed before it could
     close the run: §1 step 7 (*reclaimed: no heartbeat within 300s*, which on the Mac app names
     shell.log and backend.log).
8. **From the page, in the app's own window** ([`macos-app.md`](macos-app.md#updates), *From the
   page*). The circular arrow beside the version, the update notice's **Check for Updates…** and
   the one in **Settings › Support › Updates** ask the app as the menu item does. At each start
   `shell.log` says what the page was told: *in-app update: the window's page is told it can
   install updates*, or *…it cannot install updates …, because this build's updater is off*, after
   step 1's *off* line.
   - No arrow, and the notice prints the steps by hand → the page was told it cannot (step 1), or
     it is open in a browser, where **Settings › Support › Updates** says *Updates are installed
     from LoonInspect's own window*: use **Window › Show LoonInspect**. The arrow shows only to an
     account that sees **Settings › Support › Updates**, and only while it names a newer release.
   - Pressed, and no window or sheet came → `shell.log`'s *the window's page asked …* line. *It
     does what LoonInspect › Check for Updates… does* → read the lines after it (step 2). *Nothing
     more was asked: …* says why: a check, a download or an install already under way, or
     LoonInspect quitting. No such line → the press did not reach the app: **View › Reload
     Window**, and press it again.
   - **Settings › Support › Updates** says *LoonSec's update service names `<tag>`, and the signed
     feed does not offer it for the Mac app yet, so there is nothing to install from here. The feed
     decides what this app installs.* → nothing is wrong on this Mac. The check found nothing in
     the signed feed newer than this version (its sheet said *No update to install*, and
     `shell.log` *the window's page is told the feed offers nothing newer*): that release's feed is
     not published yet. Step 3's `curl` reads what the feed offers now. Ask again once it is, or
     take the release's disk image by hand.
   - *refused a request to check for updates from a frame inside the window's page …* or *…from a
     page …* → something other than the window's own page asked, and nothing was asked. LoonInspect's
     own page never sends one from there: note what the window showed, and report the line (§8).
9. **Your organization manages updates** ([`macos-app.md`](macos-app.md#updates-managed-by-an-organization)).
   A configuration profile that sets **UpdateAuthority** to `MDM` in `io.loonsec.looninspect`
   hands LoonInspect's updates to the organization. **Check for Updates…** then says *Your
   organization manages updates*, Check for Updates Daily is dimmed and unchecked, and nothing is
   checked for, downloaded or installed from the app. Every launch's `shell.log` has a *managed
   settings:* line saying what the app read:
   - *a configuration profile sets UpdateAuthority (io.loonsec.looninspect) to MDM* → nothing is
     wrong: the organization installs the updates. For a newer version, ask the IT team, or look
     for LoonInspect in the organization's Self Service app. Installing a second copy by hand
     works around the profile.
   - *…to '…', which is not App or MDM, so it is read as MDM* → the profile's value is misspelled,
     and the app takes it as managing updates. IT corrects it in the profile: `App` or `MDM`.
   - *UpdateAuthority (io.loonsec.looninspect) is '…' in this app's preferences, and no
     configuration profile sets it, so it is ignored* → someone ran `defaults write
     io.loonsec.looninspect UpdateAuthority …`, which manages nothing.
     `defaults delete io.loonsec.looninspect UpdateAuthority` removes it. Only a profile manages
     updates.
   - The profile is installed, and the line says *no configuration profile sets UpdateAuthority* →
     the app did not see the profile's value. `sudo profiles show -type configuration` lists the
     profiles installed. `defaults read "/Library/Managed Preferences/io.loonsec.looninspect"` must
     print `UpdateAuthority = MDM;` for a profile scoped to the computer, or the same file under
     `/Library/Managed Preferences/<user>/` for one scoped to the user. When neither does, the
     payload names another domain, or the profile is scoped elsewhere: IT checks it in Jamf Pro.
     When one does, quit LoonInspect and open it again: the next launch reads it.
   - No *managed settings:* line at all → this version is older than 1.7.0, does not read the
     profile, and updates itself as before. IT installs 1.7.0 or later.
   - *a configuration profile sets UpdateAuthority to MDM, so …, downloaded and waiting for the
     quit, was cancelled before it was installed* → nothing is wrong: the profile came after
     Sparkle had downloaded an update, and the update was dropped. The version running stays
     installed.
   - *…and … is installed at the quit all the same: Install and Relaunch was answered before the
     profile arrived* → nothing is wrong: that installation was already under way, and stopping it
     midway could have left the app half replaced. The profile applies from the launch after it.
   - The profile was removed, and **Check for Updates…** says *Updates are no longer managed* →
     the profile was there when LoonInspect opened, so its updater was not started. Quit
     LoonInspect and open it again. Check for Updates Daily applies again at once: *in-app update:
     no configuration profile sets UpdateAuthority to MDM any more* says so.
   - The page still offers an update, or the backend still asks, after a profile was installed →
     the running app was not told of the profile. It reads the profile again at **Check for
     Updates…** and at every quit, so nothing is downloaded or installed meanwhile, and the backend
     keeps the daily check it was started with until then. Quit LoonInspect and open it again to
     apply it everywhere.

### The Mac window says “Workspace hidden” or “Session check failed”

The workspace stays covered while the Mac app checks its session after returning. A valid
session returns to the same page. An expired session requires sign-in again. If the check
fails, confirm the local service is available using **Show Logs in Finder**, then choose
**Reload Window** to reconnect. Reloading replaces the current page and may discard unsaved
form fields. If the service stopped, follow the local startup checks in section 47.

## 52. "My passkey is not offered, or it is refused"

A passkey (#955) signs a person in by itself, in a browser, at the host it was added at: from the email field's
autofill menu, where a password manager offers it beside a saved password, or with **Sign in with a passkey** under
the password form. It is added under *Passkeys* on My Account, for the current password, and the password keeps
working on every account. An account that requires two-step sign-in needs an existing factor to replace a lost
passkey (step 14). The steps below quote the message shown by the server or browser. For server-side refusals,
check the reason in `docker compose logs app --since 30m`.

1. **No *Sign in with a passkey* on the sign-in page.** Sign in with the password and open My Account: *Passkeys*
   says why, in one of three of the page's own sentences.
   - ***No passkey can be added or used at http://10.0.0.5:8001: it is an IP address, and a passkey is bound to a
     host name. …*** A passkey belongs to a host name, and no browser makes one for an IP address. Open LoonInspect
     at a host name: an HTTPS address with a certificate the browser trusts (a proxy in front that terminates TLS,
     or `TLS_MODE=provided` with your certificate), or `http://localhost:8001` in a browser on the machine it runs
     on, as the sentence says. The Mac app's window is at `127.0.0.1`, so it says this too (#956).
   - ***No passkey can be added or used at http://inspect.corp.example:8001: browsers offer passkeys only over
     HTTPS, or over plain HTTP at localhost. …*** Plain HTTP anywhere but `localhost` is not a secure context, and a
     browser offers no passkey to a page that is not. Serve this host name over HTTPS, or use `http://localhost`
     on the machine itself. `TLS_MODE=self-signed` gets you HTTPS that browsers do not trust, which step 9 covers.
   - ***This browser lacks the WebAuthn methods needed here.*** Update the browser or use your password.
     A browser with WebAuthn can offer **Add a passkey** and **Sign in with a passkey** for a USB security key
     even on a computer without a built-in authenticator. Conditional autofill requires separate browser support.
     If the key asks for verification, complete its PIN or biometric prompt.
2. **The button is there, but the autofill menu offers no passkey.** A password manager lists a passkey only at
   the host it was added at, and only when you click into the email field. My Account lists each passkey with
   ***Works at inspect.example.com***, and, when this page is somewhere else (a host renamed, `localhost` where it
   was added at a host name, another port's host), ***Not offered at this address: it works only at …*** Open the
   address it names, or add a passkey here. A browser without the autofill form for passkeys (Safari before 18,
   older Firefox) never lists one there: use **Sign in with a passkey**.
3. ***Passkeys need a host name, and this page was reached at …, which is an IP address.*** or ***Passkeys need
   HTTPS, and this page was reached at … over plain HTTP.*** The server's, under **Sign in with a passkey** or
   **Add a passkey**, or to anything that asks the API: the same two rules as step 1, read from the address the
   request arrived at. The fixes are step 1's. ***This request named no host name LoonInspect can use, so it cannot
   tell which address a passkey would be for. …*** is a client whose `Host` header was missing or was no host name:
   longer than a host name's 253 characters, or with a port past 65535. A browser sends neither: open LoonInspect
   in a browser.
4. ***This browser is at https://inspect.corp.example, and LoonInspect sees the request as
   http://inspect.corp.example. …*** Something in front of LoonInspect changed the address on the way, and a passkey
   is checked against the address the browser is at. Check, in order:
   - the proxy's address is in `FORWARDED_ALLOW_IPS`: `docker compose logs app | grep binding` shows
     `forwarded_allow_ips`, which is `127.0.0.1` unless set. A proxy not named there is not believed when it says
     the page was HTTPS (`X-Forwarded-Proto`), so the scheme reads `http`;
   - the proxy sends `X-Forwarded-Proto` at all (nginx: `proxy_set_header X-Forwarded-Proto $scheme;`);
   - the proxy passes the `Host` header through unchanged: a second address with the container's own name or port,
     `https://looninspect-app:8001` say, is a proxy that rewrote it (nginx: `proxy_set_header Host $host;`).
   `docker compose up -d` after a change to `.env`, then **Sign in with a passkey** again.
5. ***This browser signed the passkey for …, and LoonInspect handed the request out at ….*** The answer was signed at
   another address than the one its challenge was handed out at: the page moved between the two (a second tab at
   another address, a bookmark), or something in front rewrote the address after the challenge. Start again from
   the page at the address you use; behind a proxy, step 4's checks.
6. ***That passkey request was already answered or has expired. Choose Sign in with a passkey to start a new
   one.*** (or ***… Choose Add a passkey to start again.***) Each passkey request is good for one answer within
   five minutes, and a refused answer spends it too. A sign-in page or My Account left open, a second tab, or a
   double click: choose it again. The sign-in page opens a new request in the autofill menu by itself.
7. ***This passkey was not accepted here: it may have been removed from its account, or the account may be
   disabled. Sign in with your password, or ask an administrator.*** One sentence for every reason that would say
   which accounts and passkeys exist, so check them in turn:
   - sign in with the password. Refused as well: the account is disabled or its password is wrong, which Accounts
     shows an administrator;
   - My Account › *Passkeys* lists none at this host: it was removed, by you or by an administrator, or by an
     administrator's password reset (`auth.passkey.removed` in the audit log names who; `reason: password_reset`
     for a reset, step 18), or it was added to an install that has since been set up again. The password manager
     still holds it: delete it there, and **Add a passkey** again;
   - it is listed, at this host, on an active account, and still refused: reportable **AG**.
8. ***Your device did not verify you for this passkey (a fingerprint, a face or the device's own password), and
   LoonInspect asks for that every time. …*** Finish the check the device asks for. A security key with no PIN set
   cannot verify anyone: set a PIN in its maker's tool, or use another passkey.
9. ***This browser refused a passkey at https://…. Over HTTPS, the usual cause is a certificate this browser does
   not trust, …*** The page's own. Browsers offer no passkey to a page whose certificate they do not trust, the one
   `TLS_MODE=self-signed` makes included. Use a certificate the browser trusts (`TLS_MODE=provided`, or a proxy in
   front with one), and open LoonInspect at the host name that certificate names.
10. ***The passkey request was cancelled or timed out, or this browser holds no passkey for this address. …*** The
    page's own: the browser's dialog was closed, it waited past its time, or the browser found no passkey for this
    host (step 2). Choose **Sign in with a passkey** again, or use the password.
11. ***This passkey's signature counter did not advance. …*** The count was equal to or lower than the
    last accepted count. Two simultaneous sign-ins can finish out of order. Close other prompts and try
    again. If this recurs, use the password and contact an administrator. A copied or malfunctioning key
    can cause repeated refusals. The audit event `auth.passkey.refused` with reason `counter_went_backwards`
    identifies the account and passkey. Keys that always report zero can continue signing in.
12. **Add a passkey refused.** Each sentence, and what it means:
    - ***Current password is incorrect***: the password, not the passkey. Wrong ones count toward the sign-in
      lockout: after five, ***Too many failed attempts. Wait a few minutes and try again.*** (the page's own; the
      API answers ***Too many failed attempts. Try again later.***). Wait it out, as §20 step 4 says;
    - ***Give the passkey a name of 1 to 64 characters, such as the device or password manager that holds it.***;
    - ***No passkey was made: the request was cancelled or timed out. …*** (the page's own): choose it again;
    - ***This device or password manager already holds a passkey for this account at this address. …*** (the
      page's own): one is enough per device and host; it is the one My Account already lists here, unless it was
      removed there, in which case delete it in the password manager first;
    - ***This passkey is already added here, so it was not added again.***: the same passkey, sent twice;
    - ***This passkey's ID is 1,024 bytes long, and WebAuthn allows at most 1,023, so it was not added. …***,
      ***This passkey uses a kind of key LoonInspect does not accept. …*** or ***This passkey was made for another
      host than this page's, …***: what the password manager or key made is not a passkey LoonInspect can use.
      Use another, and report the one that made it (§8);
    - ***Adding or removing a passkey requires a signed-in browser session***: an API token asked. A leaked token
      must not add a way in or take the owner's away, so only a signed-in browser adds or removes a passkey, as
      §37 says of every account change. `docker compose logs app` has `session-only route refused an API token`
      with the path, and the audit file an `authz.denied` entry with `reason: session_only`. Listing them
      (`GET /api/auth/passkeys`) still answers a token.
13. ***The browser's answer could not be read as a passkey. …***, ***This browser has no passkey or security key
    it can use here. …*** or ***The passkey request failed in this browser before LoonInspect saw an answer. …***
    The browser, an extension or a password manager sent something that is not a passkey, or failed on its own.
    Try another browser or password manager; if one keeps failing, report it with its name and version (§8).
    ***LoonInspect's answer did not arrive or could not be read. …*** (the page's own) is the app not answering:
    restarting, or [a proxy in front](#a-proxy-in-front-answers-for-itself) answering for it; a `"status_code"`
    of 500 or more on a `/api/auth/…passkey…` line in `docker compose logs app --since 30m` is to report (§8).
14. **Under the two-step policy** (Settings › Accounts, §20 step 5). A passkey sign-in answers it: user
    verification proved the device and the person. A password sign-in of an account that has only a passkey does
    not, and is held on My Account with §20 step 5's sentence. With no enrolled factor, *Passkeys* says
    ***If you already use an authenticator code, sign out and sign in with it. Otherwise, you can add your first passkey here.*** With a passkey already listed, the message is
    ***Sign out and sign in with your existing passkey.*** Open its listed host to sign in.
    ***Confirm this change with a recent sign-in.*** If you already have a passkey or authenticator, this
    check applies to password and sign-in method changes even when two-step enrolment is optional, including
    for break-glass accounts. Sign in with an existing passkey, authenticator code
    or recovery code and complete the change within five minutes. If that time expires while the browser is
    open, sign in again and restart **Add a passkey**. If the only factor is lost, another administrator can
    reset it from **Settings › Accounts** after verifying the account owner's identity.
15. **Removing.** My Account's **Remove** takes one passkey after ***Remove … ? Every session it signed in ends,
    this one included if it did. …***; if it signed in this browser, the sign-in page follows. ***Passkey not
    found*** is one already removed, in another tab. An administrator's Accounts › **Remove passkey** (or *Remove N
    passkeys*) removes every passkey of another account and signs out every session it has; it answers ***You
    cannot remove your own passkeys here. Remove them under My Account › Passkeys.*** for your own, and ***That
    account has no passkeys to remove.*** when there are none left. An administrator's **Reset password** removes
    them as well (step 18). From an API token it answers §37's
    ***Account changes require a signed-in browser session…***: sign in to a browser and use **Settings ›
    Accounts**.
16. ***Your passkeys could not be read, which is not the same as having none. Reload the page.*** The page's own,
    under *Passkeys* on My Account: the list read had no answer it could use, so the section lists no passkey and
    offers no **Remove**. Reload the page; the sign-in page instead means the session had ended, so sign in and come
    back (***Not authenticated*** under **Add a passkey** or **Remove** is that ended session too). Still there while
    other pages answer: `docker compose logs app --since 30m | grep /api/auth/passkeys`. No `GET` line from the
    reload means the read never reached the app, and a `"status_code": 200` means its answer never reached the page:
    either way, look at what sits between ([a proxy in front](#a-proxy-in-front-answers-for-itself)). A
    `"status_code"` of 500 or more: report those lines (§8).
17. ***Too many failed attempts for this account. Its second step is locked for an hour, …*** on the code after
    the password (§44), and the account holds a passkey: sign in with the passkey. The second step's lock and its
    counts are about codes; a passkey sign-in neither waits on them nor clears them, so whoever is sending the
    codes gets no fresh count from the owner signing in. The address lockout (§20 step 4) does not hold a passkey
    sign-in either, but it does hold **Add a passkey**, which starts with the current password. An administrator's
    password reset since the lock began removed the passkeys too (step 18) and ended the lock with them: sign in
    with the new password and the code (§44 step 3).
18. **A passkey session ended by a password change, a reset or a disable** (§46 step 5). Those end every session
    the account has, passkey ones included, and a passkey sign-in finishing at that moment too: the containment
    waits for it, then ends it.
    - **An administrator's password reset also removes every passkey of the account**, in the same step: a passkey
      signs in by itself, so one added by whoever held the password would otherwise outlive the reset. A passkey
      sign-in that arrives while the reset is being written waits for it, then is refused as in step 7. The audit
      file has `auth.passkey.removed` with `removed` (how many), `by_administrator: true` and
      `reason: password_reset`, beside `account.password.reset`; the container log's `password reset by
      administrator` line carries `passkeys_removed`. The owner signs in with the new password, adds theirs again
      under *Passkeys*, and deletes the old one in the password manager, which otherwise keeps offering it.
    - **A disable or a password change leaves the passkeys**: each signs in again afterwards (a disabled
      account's is refused until it is enabled, step 7). When either was because someone else held the password,
      list the account's passkeys (**Settings › Accounts** shows how many; the owner sees each under *Passkeys*
      with *Added …*). If one is not the owner's, reset the password, which removes them all, or remove them with
      **Remove passkey** (*Remove N passkeys* when there are several).

**AG.** A passkey is not offered where *Passkeys* offers **Add a passkey** (step 1), or one listed at this host on
an active account is refused as not accepted (step 7). Report the browser and its version, the address in the
address bar, what My Account › *Passkeys* lists for it (*Works at …*, *Added …*, *Last signed in …*), the
`auth.passkey.refused` line from the audit log with its `reason`, and the build from Settings › Support (§8).

***This passkey answer reached …*** Open the address where the sign-in or registration started and try
again. Both requests must reach the same scheme, host and port. ***The browser sent an unreadable origin. Reopen LoonInspect at its usual address.***
Open the site directly. Use the same spelling throughout, including any final dot in the hostname.
Behind a reverse proxy, check the forwarded scheme and Host.

**If another window just enrolled a factor**, sign in again in this window with the confirmed code,
a recovery code or a passkey. Each session proves its own factor. An administrative factor reset ends
existing sessions. After a downgrade across the passkey migration, sign in with the remaining method
and register the key again on the upgraded instance.

<a id="mac-mgmt"></a>
## 53. Mac installation, inventory or managed removal fails

1. **Check the installation type.** The [managed package](../macos/mgmt/README.md) uses
   `/Library/LoonInspect/bin`. Run `pkgutil --pkg-info io.loonsec.looninspect.managed`.
   A personal copy or an older DMG can have no receipt and no tools. An extension attribute
   then returns `unavailable`. Never point the policy at a tool inside a user's app.
2. **Check the reason for refusal.** For an unsupported system (69), verify Apple silicon and
   macOS 26 or 27. For permission denied (77), verify the managed policy account. For usage
   (64), review the tool's `--help`. For an unknown inventory result, retry after startup and
   check for an older or unresponsive session. For JSON encoding failure (70), retry plain output.
3. **Running or maintenance in progress (75).** Save work and quit in every login session.
   Closing a window leaves services running. Wait for any active installer and retry. If the
   workspace still says it cannot open during maintenance, ask IT to inspect
   `/var/log/install.log` for the package identifier. An interrupted install between scripts can
   leave the maintenance reservation behind. After confirming the install has stopped, restart
   the Mac and verify the receipt and app. If still blocked, report the installer result under §8.
4. **Wrong build, unmanaged path or failed verification (65).** Check the installed app and
   both helper paths against the package receipt. Move a closed personal copy aside with its
   owner's approval. Keep its database and Keychain. Check the expected signing team, package
   signature, notarization and checksum before retrying. Never force a downgrade.
5. **Partial removal or I/O failure (74).** Review the named path and free space. If the
   receipt and managed tool remain, preview again and retry managed removal. If verification
   still fails, record the package build, tool output and installer error for §8. Preserve
   the user's files. The interactive clean reset permanently deletes data and cannot repair a PKG.

## 54. "AI features fail on the Anthropic card: HTTP 400, *Declined by the provider*, or *Budget exhausted while thinking*"

Since #1145 (2026-12-14), a request from the Anthropic card works like this:

- It sends no `temperature`, `top_p` or `top_k`.
- It leaves 12,000 tokens of room for thinking above the feature's own answer budget.
- A refusal is reported as an outcome of its own.

[The AI layer](ai-layer.md#fixed-2026-12-14-1145-what-the-anthropic-wire-sends) shows the request as sent. Four things can still stop an answer. Step 1 tells you which one you have.

1. **Find which one it is.** In Settings › AI, send a test from the Anthropic card. The reply names the outcome: *Declined by the provider*, *Budget exhausted while thinking*, *Context window exceeded*, or *Failed*, with a line in the reply that starts with the status, such as `HTTP 400`. For the features' own calls, AI Activity's outcome filter offers the same words once one is recorded. The app log has one line per call: `ai wire: anthropic_messages POST api.anthropic.com -> <status>`. A refusal adds a warning: `api.anthropic.com declined the request (refusal, category: …)`. A full context window adds one too: `api.anthropic.com stopped at the model's context window (model_context_window_exceeded; input tokens: …)`.
2. **HTTP 400 or 402.** **Load models** may still work: it asks for no answer, so a loaded list rules out none of these. Anthropic's reply says which one it is, and LoonInspect does not keep that text, so check them in this order:
   - **The request** (400), when other requests are answered. It is longer than the model allows: ask about less at once, or choose a model with a larger context window. The causes below refuse every request.
   - **A spend limit** (400). Once usage reaches a limit set for the organization or for the key's workspace, Anthropic answers every request with 400. In the Claude Console, open **Spend limits**, and the workspace's own limits. Raise or remove the limit, or wait until it resets. Nothing in LoonInspect has to have changed for this to start.
   - **Billing** (402). Anthropic reports a problem with billing or payment details. Correct them in the Claude Console, and check that prepaid credits have not run out.
   - **Your Anthropic organization's data retention** (400). Some Claude models need Anthropic's 30-day retention, and answer an organization under zero data retention with `400 invalid_request_error`. On 2026-12-23 these were the Fable 5 and Mythos 5 models and Opus 5.6 (the Mythos models answer 404 instead); [Anthropic's list](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention#model-specific-data-retention-requirements) is the one to trust. Do one of two things: choose a model that is not on it, such as `claude-sonnet-5-6`, and save the card; or turn on 30-day retention for the key's workspace, under **Data retention** in the Claude Console.
   - **The build** (400; Settings › Support). A model released after the build can refuse something the build sends: look for an update. A build without #1145 sends `temperature`. Claude Fable 5.x, Opus 5.5, 5, 4.8 and 4.7, and Sonnet 5 refuse every such request with 400, and Opus 5.6, Sonnet 5.6 and 5.5 and Haiku 5.5 refuse the values it sends (0, and 0.7 from the test box). Update the build.

   If no spend limit is reached, billing is in order, the build has #1145, the organization keeps data for 30 days, and every listed model still answers 400, that is state **AH**.

   **HTTP 429 that waiting does not clear** is a different limit: the monthly spend cap of the organization's usage tier. It stays until the first of the next month, 00:00 UTC, unless Anthropic raises it. The same **Spend limits** page shows it.
3. ***Declined by the provider*.** Anthropic declined the request: either its safety classifiers stopped it, or the model itself refused. Nothing the model wrote was kept, and the feature reports no answer.
   - The warning's category says which classifier fired. Expect `cyber`: vulnerability and patch facts are security material, and Anthropic says benign security work can set it off. `none given` can mean the model itself declined.
   - Do not send the same request to the same model again; that is not the fix. Anthropic's guidance is to send a declined request to another model, and [it names them](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback/reference/fallback-models) (read 2026-12-23):

     | The card's model | Try |
     | --- | --- |
     | `claude-sonnet-5-6` | `claude-sonnet-5` for `cyber`; otherwise `claude-sonnet-5-5` |
     | `claude-sonnet-5-5` | `claude-sonnet-5` |
     | `claude-fable-5-2`, `claude-fable-5-1`, `claude-opus-5-5` | `claude-opus-5` |
     | `claude-opus-5-6` | `claude-opus-5-5` |
     | `claude-opus-5` | `claude-opus-4-8`, typed as the model |
     | `claude-haiku-5-5` | Anthropic names none |

   - Choose that model on the card for the work that is declined, and save. Nothing in LoonInspect switches models for you yet.
4. ***Budget exhausted while thinking*.** The model spent the feature's whole budget, plus the 12,000 tokens of room, on thinking, and wrote no answer.
   - Ask a narrower question. On a supported Claude model, set **Reasoning effort** to `low` and try **Send** again. Save the card to apply the choice to features that use it.
   - `none` and `minimal` also request `low`. Claude may still think. Haiku 4.5 does not take an effort setting. Choose **Endpoint default** to leave the choice to the model.
   - If ordinary questions run out every time, choose `claude-haiku-4-5` on the card. It does not think unless asked; `claude-haiku-5-5` does.
   - A feature that waits 30 seconds, such as an explanation or a Prompt bar question, may time out instead. AI Activity then reads *Request timed out*. The cause and the fix are the same.
5. ***Context window exceeded*.** The request and the model's reply together filled the model's context window, so the model stopped before it finished. Nothing it wrote was kept, and the feature reports no answer. This is not the feature's budget running out; that reads *Budget exhausted while thinking* (step 4).
   - The warning's `input tokens` count is how much of the window the request itself took.
   - `claude-haiku-4-5` has a window of 200,000 tokens, and every other model on the card has 1,000,000. On `claude-haiku-4-5`, choose another model on the card, and save.
   - On a 1,000,000-token model, report it (§8): the build, the card's model, the feature, and the warning line with its time.
   - Sending the same request to the same model again fills the window the same way.

**AH.** On a build with #1145, with no spend limit reached, billing in order and an organization that keeps data for 30 days, every request on every listed model gets 400 from Anthropic. Report these (§8):

- the build, from Settings › Support;
- the card's model;
- the time of one failure, and the `ai wire: anthropic_messages POST api.anthropic.com -> 400` line beside it.

By design, the log keeps no response body, so those lines and the time are what there is to go on.

## 55. An agent's run stopped: it could no longer read as the person who asked

An agent's run reads LoonInspect as the person who asked, and only while that person could read it
themselves from the session they asked in ([the design](auth-design.md#411-an-agent-runs-grant-inspect-1169)).
When that stops being true the run's next read is refused and the run stops with *Stopped: the run
could no longer read as the person who asked*. The **Ask** page shows those words over the run
(§56 step 7); they are the run's own, and the steps below use the container log and the audit
file.

1. **Find the line.** `docker compose logs app` has `agent run's read refused: …` at the time the
   run stopped. The sentence says what happened, and the line carries `reason`, `run_id`,
   `account_id` and `run_ended`. Unless the reason is `not_live`, the line and the `request` line
   with the same request id name the run as their actor (`… via agent run <run id>`), not the
   person. The audit file's `agent.run.started` entry with that run's id as
   `target_id` says who asked, when, and with which permissions. Then go to the step for the
   `reason`. No such line, and the run stopped with other words: this is not that path; the run's
   own stop names its cause.
2. **`session_ended`.** The session the person asked from ended while the run was going. By
   design a run does not outlive it, and being signed in on another machine does not keep it
   going. The audit file around that time says which of these it was:
   - `auth.logout`: they signed out;
   - `auth.tenant.switched`: they switched organization, which is a new session;
   - `auth.mfa.removed`, or `auth.passkey.removed` with `by_administrator: true`: an administrator
     removed their second factor or passkeys on **Settings › Accounts**, which signs them out
     everywhere and holds their standing orders (step 11);
   - `auth.passkey.removed` with `by_administrator: false`: they removed the passkey that signed
     that session in;
   - `account.password.reset` or `account.disabled`: an administrator's reset or disable;
   - none of these: the session reached the end of its lifetime (`SESSION_LIFETIME_SECONDS`).

   They sign in and ask again.
3. **`generation`.** The account's password was changed or reset, or the account was disabled,
   after the run began. A person's own password change on **My Account** keeps their browser signed
   in and still ends every run started before it, by design. The audit file has
   `account.password.changed`, `account.password.reset` or `account.disabled` from that minute.
   They ask again.
4. **`inactive` or `membership`.** `inactive`: the account was disabled; check its status on
   **Settings › Accounts**. `membership`: it no longer holds a membership in the organization the
   run was reading; memberships have no page in this build, so whoever runs the deployment restores
   it. Given back, a new question works; the stopped run does not resume.
5. **`no_permissions`.** The account's roles changed during the run and it now holds none of the
   read permissions the agent's tools need. The audit file has `account.roles.changed`. An
   administrator gives it a role that can read, and the person asks again. A role that lost only
   some of them does not stop a run: the reads it lost are refused one at a time, and each is an
   `authz.denied` entry whose `actor_type` is `agent_run`.
6. **`second_factor_owed`.** The organization began requiring two-step sign-in during the run
   (`settings.mfa_policy.changed`) and this account has not set it up. They set it up on **My
   Account** (§20) and ask again.
7. **`deadline`.** The run's time to read ran out: by its own timer, or because the server's clock
   reached the `expires_at` in the run's `agent.run.started` entry. Compare that entry's time and
   `expires_at` with the time on this line. If the server slept or its clock was set forward
   during the run (a Mac that slept with LoonInspect running on it), that is the cause, and the
   person asks again. If not, a run kept reading past its own clock, which stops it first with
   *Stopped after … seconds*: AI Activity has the run's row, and that is state **AI**.
8. **`not_live`, `not_dispatched`, `second_credential` or `incomplete`.** Each names a request that
   was not a run's read as LoonInspect makes one, and each but `not_live` ends the run it names.
   One `not_live` line right after a run stopped for another reason is that run's last read
   arriving late, and needs nothing. Any other is state **AI**.
9. **A read refused with *An agent run can read only through the routes its tools name.*** The log
   has `agent run's read refused: the route is not one the agent's tools name…` with the method and
   route, and the audit file an `authz.denied` entry with `reason: agent_run_route`. The run goes
   on without that read. A tool in this build asks for a route a run may not use: state **AI**.
10. **A question is refused before any run starts.** The sentence says why:
    - *Only a signed-in session can ask the agent.*: the request carried an API token or an AI
      connection's credential. Ask from a browser signed in to LoonInspect.
    - *This account holds none of the read permissions the agent's tools need.*: an administrator
      gives the account a role that can read, on **Settings › Accounts**.
    - *Your administrator requires two-step sign-in for this account…*: set it up on **My Account**
      (§20), then ask.
11. **A standing order's run: `order_ended`, `setting_off` or `session_ended`.** A standing
    order's run reads with nobody signed in, under the order itself, and its lines carry
    `order_id` beside `run_id`. Its `agent.run.started` and `agent.run.ended` entries are under
    the `system` actor and name the order and its author in their metadata. The standing orders'
    worker starts these runs (§57 step 7). A read refused part-way ends the run, which is not a
    miss; the order's next run is then refused before it starts (step 12). The same is asked
    before each of the run's model calls. A run that stops there has `a standing order's run ended
    before its next model call, and nothing more was sent to its model: …` in place of the line of
    step 1, with the same `reason`, `run_id`, `account_id` and `order_id`, and it ends and is read
    in the same way.
    - `order_ended`: its author deleted the order, an administrator stopped it or disabled its
      author's account, it was paused or it expired, or its author renewed it after a password
      change or reset made since this run began. The order's state and expiry say which. A renewal
      with no such change before it ends no run. A stopped order cannot be renewed: its author
      keeps the question again.
    - `setting_off`: the organization's switch for standing orders is off. This release does
      not offer the switch. In one that does, an administrator
      turns **Standing orders** on under **Settings › Feature Flags** (§57 step 2), and the
      order runs at the worker's next pass.
    - `session_ended`: an administrator removed the author's second factor or passkeys on
      **Settings › Accounts**. That signs the author out everywhere, and it holds every standing
      order the account has, in every organization, whether or not the organization requires
      two-step sign-in. The audit file's `auth.mfa.removed` entry, or `auth.passkey.removed`
      with `by_administrator: true`, says when and who. The author signs in again and renews
      each order. Setting a second factor up again does not lift the hold, and neither does
      waiting. The rest of step 2 does not apply, since an order's run has no session of its
      own: a sign-out, an organization switch and a session's lifetime stop no order.
    - a reason of steps 3 to 6: the same fact, about the order's author. For `generation`, the
      order waits until its author signs in and renews it. A disable on **Settings › Accounts**
      stops the order instead (§57 step 7). For `second_factor_owed`, the organization requires
      two-step sign-in and the sign-in the order was kept or last renewed from does not answer
      that: it used no second factor, or the author has since removed, on **My Account**, the
      passkey it used. The author sets a second factor up (§20), signs in with it and renews the
      order. Where the organization does not require two-step sign-in, the author's own removal of
      a passkey stops no order. An administrator's removal reads `session_ended` (above) under
      either policy; where two-step sign-in is required, a renewal from a sign-in with no second
      factor then reads `second_factor_owed`.
12. **A standing order's run did not start.** `docker compose logs app` has `standing order's run
    not started: …` with `reason`, `order_id`, `run_id` and `account_id`. The reasons are those of
    step 11 and are read the same way. Nothing was read, and no `agent.run.started` entry was
    written. For `order_ended` and `setting_off` the worker writes nothing more: the order's row
    already says why, or it runs once the switch is on again. For every other reason the worker
    pauses the order under that word until its author renews it, and the audit file has one
    `agent.order.paused` entry with the same `reason` and `run_id` (§57 step 7).

**AI.** An agent run's read was refused for a reason only LoonInspect itself can cause. Report
these (§8):

- the build, from Settings › Support;
- the `agent run's read refused` line, with its `reason`, `run_id` and request id;
- the `request` line with the same request id;
- the audit file's `agent.run.started` entry for that run.

## 56. A question to the agent is refused, or its run ends without an answer

A signed-in person asks the agent a question with `POST /api/agent/runs`. The answer is 202 with
the run's `id`, at once; the run works on its own, and `GET /api/agent/runs/{id}` reads it until
its `status` is `ended`. `POST /api/agent/runs/{id}/stop` ends it early. A refusal carries one
sentence in `detail` and that sentence's word in `reason`; an ended run carries a word in
`outcome` and that word's label in `outcomeLabel`. The sentences and labels below are the
product's own, wherever they are shown. The words are for a page to compare, and are given
beside each status here.

1. **The question is refused, and no run starts.** The sentence says why:
   - *The agent is off for this organization…* (409, `agent_off`): the **Ask** switch on **Settings
     › Feature Flags** is off for this organization, which is how it ships. Off, all three routes
     answer this, so a stored answer cannot be read either; turned on again, it can. A run in
     progress when the switch goes off ends before its next model call (step 3).
   - *Your active organization changed. Reload the page before you ask again.* (409,
     `organization_changed`): the request named another organization than the one the session
     now acts for (`X-Expected-Tenant-ID`), or a question named none. A read or a stop that
     names none is answered. It comes before the switch, which would be the other
     organization's. Reload and ask again.
   - *AI features or AI-inference consent is off* (409, `ai_off`): every AI feature needs both. Turn
     on **AI features** on **Settings › Feature Flags** (§13), and grant AI-inference consent on
     **Settings › AI**.
   - *The agent needs a saved OpenAI-compatible card with one of its listed models…* (409,
     `no_card`): no OpenAI-compatible card is saved. The agent runs on that card alone, whichever
     card the other AI features use. An administrator saves one under **Settings › AI**, with one of
     the agent's two models (step 3).
   - *The agent runs only on a model on this machine or a private network…* (409, `card_not_local`):
     the card's address is judged twice when a question is asked. First by its text. Accepted:
     `localhost`; a name ending `.localhost` or `.internal`, such as `host.docker.internal`; and
     an IP address that is loopback or private, such as `127.0.0.1`, `10.1.2.3` or `[::1]`. Any
     other name is refused, whatever it resolves to: a compose service's name
     (`http://ollama:11434/v1`), a name on a private DNS zone, an mDNS `.local` name. Then an
     accepted name is looked up, once, from where LoonInspect runs. Every address it answers
     with must be loopback, in `10.0.0.0/8`, `172.16.0.0/12` or `192.168.0.0/16`, or in
     `fc00::/7`. A name that answers with any other address, that does not resolve, or whose
     lookup takes more than two seconds is refused with this same sentence, and so is a
     link-local address such as `169.254.169.254`, or one of these inside `fc00::/7`, where a
     cloud serves metadata: `fd00:ec2::/32` (Amazon), `fd20:ce::254` (Google),
     `fd00:c1::a9fe:a9fe` (Oracle) or `fd00:a9fe:a9fe::1` (Akamai, formerly Linode).
     The run then dials the one address the name answered
     with, for every model call, with the card's name still sent as `Host`; what the name
     answers later changes nothing for that run. A call to that address uses no proxy named
     in the environment (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`), so a model server that is
     reachable only through one is not reached. Save the card with the model server's IP
     address.
   - *Your last question is still being answered…* (429, `own_run`): one run for a person at a
     time. Wait for it, or stop it. When that run was asked in this organization, the refusal
     names it in `runId`, so a page can show it and stop it.
   - *The agent is answering another question…* (429, `other_run`): one run on a LoonInspect
     process at a time, and no queue. Ask again when that run has ended. Nothing says whose run
     it is, or which. A standing order's run holds the same place (§57 step 7), and its own
     author is told this too.
   - *Only a signed-in session can ask the agent.* (`not_a_session`), *This account holds none
     of the read permissions…* (`no_read_permissions`), or the two-step sign-in sentence
     (`second_factor_owed`), each 403: §55 step 10. A question from someone these refuse is
     answered so before the AI switches, the card and the place are read, so the sentences
     above about those are not shown to them.
   - `422` with *a question is at most 500 characters* or *a question is needed*: counted
     after the question is cut to plain text. The answer does not repeat the question.
2. **Reading or stopping a run is refused.** The switch, the session and the organization
   refuse here as in step 1.
   - *Run not found* (404, `not_found`): the run is not yours, was asked in another organization, or
     is older than 30 days, when the nightly cleanup deletes it. Only the person who asked reads a
     run. An administrator reads who asked, when and how it ended in the audit file (step 5), never
     the question or the answer.
   - *This answer was read with permissions this account no longer holds.* (403,
     `permissions_lowered`): the account lost a read permission the run used. Given back, the run
     reads again until its 30 days.
   - *This run is held by another LoonInspect process…* (409, `held_elsewhere`, on a stop): the
     process that answered is not the one running the run. Ask for the run again in a few seconds;
     if the process that held it is gone, the run reads *Interrupted* within three minutes of the
     question (step 4).
3. **The run ended, and `outcome` is not `answered`.** Read `outcomeLabel`, and `detail` where
   there is one:
   - *Not run: this model is not on the agent's list*, or *Not run: the agent does not use
     Apple's on-device model*: the card's model is not one of the two the agent was measured on,
     which `detail` names for the first. Choose one of them on the card and save.
   - *Answer withheld: it failed the check*: the model wrote an answer and LoonInspect's check of
     it against the tools' results refused it; `refusal` says which check. Nothing the model
     wrote is shown. Ask again, or ask a narrower question.
   - *No answer: the tools could not answer this*: the model found nothing in the tools' results
     to answer with. The `trail` lists what it read.
   - *Stopped at the limit of 8 model calls*, *Stopped at the limit of 16 tool calls*, *Stopped at
     the input token limit*, *Stopped after 120 seconds*: the run's own bounds. Ask about less at
     once.
   - *Stopped: the model did not reply in time*, *The model server failed*, *The model returned
     nothing*, *The model's reply was cut off*: the model server. Check that it is running and
     reachable from LoonInspect at the card's address, and that the model is loaded; a test sent
     from the card on **Settings › AI** uses the same address. *The model server failed* with
     no `detail` can also mean the card's address was refused when the run began: `docker
     compose logs app` has `an agent run could not use its card: …` with the reason and the
     run's id. In the Mac app it can mean that no program of the macOS account running
     LoonInspect listens at the card's port: a run keeps no sentence that names the card's
     address, and the log has it, after `an agent run's ending named its card's address`.
   - *The model declined*: sending the same question to the same model again is not the fix.
     Choose the other listed model on the card.
   - *The model's context window filled*: the question and what the tools returned filled the
     model's window. Ask about less at once, or raise the context length the model server
     gives that model.
   - *Another AI request from this account was running*: wait for it and ask again.
   - *AI features or AI-inference consent is off*: one was switched off after the question was
     accepted. Step 1 has the fix.
   - *Stopped: the run could no longer read as the person who asked*: §55.
   - *Stopped by the person who asked*: a stop from the session that asked. The `trail` and the
     `counts` hold what the run had done by then. A model call the stop cut off is not counted:
     its reply never came. A stop that arrives after the run has finished its work or failed,
     while its ending is being stored, changes nothing: the run reads with the outcome it
     reached.
   - *Stopped: the agent was turned off for this organization*: the **Ask** switch was turned
     off while the run was going. The run reads the switch before each model call and ended
     there, without sending the next one. The `trail` and the `counts` hold what it had done.
     While the switch is off the run cannot be read or stopped; turned on again, it reads so.
   - *Stopped: the model card was changed or removed*: an administrator saved or removed the
     OpenAI-compatible card on **Settings › AI** while the run was going. The run compares the
     card with the one it began with before each model call and ended there, without sending the
     next one. Any save counts, one that changes nothing included. A call already with the model
     server is not recalled. Ask again: the new question uses the card as it is saved now, or is
     refused as in step 1 when none is. The audit file's `ai.config.saved` or `ai.config.removed`
     entry with `openai_compatible` as its `target_id` says who and when.
4. ***Interrupted: LoonInspect stopped before the run ended*.** LoonInspect was restarted,
   updated or shut down while the run was going, and a run does not resume. One the process
   could close itself reads *Interrupted* at once, with the `trail` and the `counts` of what it
   had done. One it could not, because the process was killed, reads as running until three
   minutes after the question; then the next read of it, a stop, or the nightly cleanup marks
   it, and it has neither. Ask again.
5. **Find a run in the audit file.** Each run writes `agent.run.started` and `agent.run.ended`,
   both with the run's id as `target_id` and the person who asked as the actor. The second
   one's `outcome` is the word from step 3 or 4, with `model_calls` and `tool_calls`. It is
   written by whichever write ended the run's record, so a run has one and it says what the
   record says: the run's own process, or, for a run cut off with its process, the read, the
   stop or the nightly cleanup that marked it *Interrupted*. That one names the person by
   account id alone, in `actor_label` too, and both its counts are 0. A standing order's run
   has the `system` actor on both entries instead, with `order_id`, `author_account_id` and
   `author` beside them (§55 step 11). Neither entry holds the question or the answer. AI Activity lists the same run under the same id, as the feature
   `agent`. A run with a start and no end was cut off with its process, or the database did
   not take its last write (`an agent run's ending was not written` in the log): its end is
   written when it is marked *Interrupted*, from three minutes after the question (step 4).
6. ***Stopped: an unexpected error in LoonInspect*.** A fault in LoonInspect itself. `docker
   compose logs app` has `an agent run failed` at that time, with the fault's type, the file
   and line that raised it, and the run's id. The line never holds the fault's own text, which
   can hold a question or what a tool returned. That is state **AJ**.
7. **On the Ask page.** A person asks at **Ask** (`/ask`, listed under Overview while the
   switch is on) and reads the run at `/ask/<run id>`. The page shows each sentence and
   label above as LoonInspect sends it, and in German its own translation. Six sentences are
   the page's own, for what no route words:
   - *No question of yours is kept at this address…*: the 404 of step 2, or an address whose
     last part is not a run's id, which the page does not ask LoonInspect about.
   - *The question was not accepted. It must hold 1 to 500 characters of plain text.*: the
     422 of step 1.
   - *LoonInspect reported an error of its own, and the question was not started…*: a 5xx
     to the question. `docker compose logs app` has the request's line at that time; report
     it with that line (§8).
   - *LoonInspect did not answer, so this page does not know whether the question was
     started…*: no reply to the question within 10 seconds. If it did start, the next
     question is answered *Your last question is still being answered…*, with a link to it.
   - *LoonInspect is not answering. The run goes on without this page, and the page keeps
     asking.* (before the run has been shown once: *…so this question cannot be shown
     yet…*): two reads of the run in a row got no reply or a 5xx. The page reads a run every
     2 seconds, and after a miss waits 2, then 4, then 8 seconds; **Check again** reads at
     once. The run does not depend on the page, and leaving the page stops nothing.
   - *LoonInspect refused this request and gave no reason.*: a refusal whose body holds no
     sentence. None of LoonInspect's is like that, so something in front of it answered
     (§0, *A proxy in front answers for itself*).

   *The 120 seconds are over. Waiting for the run to end…* is the page past the run's clock
   while the run still reads as running. It ends within seconds, or, when its process was
   cut off, within three minutes of the question (step 4). The page keeps one run for this
   browser, the last one asked from it, and lists no others
   ([KNOWN_ISSUES.md](../KNOWN_ISSUES.md) §12). While the switch is off the address says
   *Ask is off* and asks LoonInspect nothing about a run. In a release that offers standing orders
   it still shows a person the ones they keep (§57 step 10).

**AJ.** An agent's run ended *Stopped: an unexpected error in LoonInspect*; or a run reads as
running more than three minutes after its question, after a read of it. Report these (§8):

- the build, from Settings › Support;
- the `an agent run failed` line, or any `an agent run's ending was not written` line, with
  its time;
- the audit file's `agent.run.started` and `agent.run.ended` entries for that run;
- the card's model, and the run's `outcome` and `counts`.

## 57. A standing order is not kept or renewed, or cannot be read or stopped

**This release does not offer standing orders.** **Settings › Feature Flags** does not list
their switch, a keep and a renewal are refused (step 2), and the worker runs none. The rest of
this section is for a release that offers them, and for a copy that kept orders while it ran a
development build.

A standing order is a question the agent has just answered, kept by the person who asked it. Seven
routes hold it, all under `/api/agent/orders`: keep (`POST`, with the answered run's `runId`), the
caller's own list (`GET`), renew (`POST …/{id}/renew`), delete (`DELETE …/{id}`), an order's
findings (`GET …/{id}/findings`), and for an administrator the list of every order (`GET …/all`)
and the stop (`POST …/{id}/stop`). A refusal carries one sentence in `detail` and that sentence's
word in `reason`, as §56's do. The sentences below are the product's own, and the status and the
word are beside each. The Ask page uses all seven in a release that offers standing orders (step 10),
and none in this one. While **Standing orders** is on,
the standing orders' worker asks each active order's question again every 24 hours as the person
who kept it (step 7). What stops an order's run is §55 steps 11 and 12.

1. **Every route refuses, whatever is asked.** The sentence says why:
   - *Not authenticated* (401): nobody is signed in. Sign in.
   - *Only a signed-in session can keep, read or change a standing order.* (403,
     `not_a_session`): the request carried a personal API token or an AI connection's
     credential. A read is refused the same way. Use a browser signed in to LoonInspect.
   - *Your administrator requires two-step sign-in for this account…* (403): set it up on **My
     Account** (§20).
   - *Your active organization changed. Reload the page, then try again.* (409,
     `organization_changed`): the request named another organization than the one the session
     now acts for (`X-Expected-Tenant-ID`). A request that names none is answered. Reload.
   - *Invalid CSRF token* (403), on a keep, a renewal, a delete or a stop: the request did not
     carry the session's `X-CSRF-Token`. Reload the page and try again.
2. **A keep or a renewal says something is off.** Each needs four things on, asked in this
   order, and the sentence names the first that is not:
   - *Standing orders are off. This release does not offer them.* (409, `orders_off`): nothing
     turns them on here. In a release that offers them the sentence is *Standing orders are off
     for this organization…*: the **Standing orders** switch on **Settings › Feature Flags** is
     off here, which is how it ships.
     An administrator turns it on. Off, nothing is deleted: a person still lists their orders,
     reads their findings and deletes them, an administrator still lists and stops every order,
     and each order's 30 days keep counting. Turned on again, every order is as it was, and each
     one that came due meanwhile runs once, at the worker's next passes.
   - *The agent is off for this organization…* (409, `agent_off`): the **Ask** switch on the
     same page (§56 step 1).
   - *AI features or AI-inference consent is off* (409, `ai_off`): turn on **AI features** on
     **Settings › Feature Flags** (§13), and grant AI-inference consent on **Settings › AI**.

   No AI card is asked for: none of these routes calls a model.
3. **A keep is refused.** A keep takes the id of a run and nothing typed. The order's question,
   its read permissions and its first answer are that run's.
   - *No run of yours with that id is kept here…* (404, `no_run`): the id is not a run this
     person asked in this organization. Another person's run, another organization's and an id
     nobody holds answer the same. Ask the question again, then keep it.
   - *Only a question that has just been answered can be kept, and that run did not end with a
     checked answer.* (409, `not_answered`): the run has not ended, or it ended some other way.
     §56 says why a run ends so.
   - *That answer is more than 15 minutes old…* (409, `too_old`): ask it again, then keep it.
   - *This answer was read with permissions this account no longer holds.* (403,
     `permissions_lowered`): a role was taken from the account after the run. An administrator
     gives it back, or the person asks again with what they hold now.
   - *A standing order was already kept from that run.* (409, `already_kept`): it is in the
     person's own list.
   - *You have 3 standing orders here, the most one person can keep…* (409, `person_limit`):
     delete one first. A paused order counts. A stopped or an expired one does not.
   - *This organization has 10 standing orders, the most it can hold…* (409,
     `organization_limit`): one has to be deleted or expire first. An administrator's list
     (step 6) shows whose they are.
   - *Your roles here hold none of the read permissions a standing order's run needs.* (403,
     `no_read_permissions`): an administrator gives the account a role that can read, on
     **Settings › Accounts**.
4. **A renewal is refused.** A renewal gives the order another 30 days and makes a paused order
   active. It also writes again what the order stands for: how its author's session signed in,
   when that session was made, the account's credential generation and the read permissions its
   author holds now.
   - *No standing order of yours has that id.*: step 5.
   - *This standing order was stopped, by an administrator or when its account was disabled, so
     it cannot be renewed…* (409, `stopped`): delete it, then keep the question again.
   - *Your roles here hold none of the read permissions…* (403, `no_read_permissions`): as in
     step 3.
   - *You have 3 standing orders here…* or *This organization has 10 standing orders…* (409): the
     order had expired and its place was taken meanwhile. An expired order (`expired: true`)
     takes no place until it is renewed. Delete one, then renew.
5. **An order is not found.** *No standing order of yours has that id.* (404, `no_order`): a
   renewal, a delete and an order's findings are its author's alone, in the organization the
   order was kept in. Another person's order, another organization's and an id nobody holds
   answer this one sentence, and an administrator is no exception. The person's own list holds
   every order they can reach from the organization they act in now. An order kept while acting
   for another organization is listed there, after a switch to it.
6. **An administrator cannot list or stop.**
   - *Listing or stopping every standing order here needs the permission to change feature
     flags.* (403, `not_an_administrator`): the list of every order and the stop are for whoever
     may change feature flags. An administrator gives that role on **Settings › Accounts**.
   - *No standing order in this organization has that id.* (404, `no_order_here`): the stop
     named an order of another organization, or an id nobody holds.

   The list shows, for each order of the organization, who kept it, its question, its state,
   when it was kept, when it expires and how its last run ended. It never shows an answer, a
   finding or a permission: those go to the author alone. A stop is not undone. The order reads
   *Stopped by an administrator*, and its author can still read it and delete it and cannot
   renew it. A second stop of the same order answers as the first did and changes nothing. A run
   of the order in progress when it is stopped still ends, and nothing of it is written on the
   order, which stays stopped. A stopped order and its findings are deleted 30 days after the stop, and an expired
   one 30 days after it expired unless its author renews it first, on the nightly cleanup.
7. **An order is listed, and nothing comes of it.** The standing orders' worker asks each active
   order's question again 24 hours after the keep, and then 24 hours after each run began. It
   makes one pass a minute and at most one order's run in it, on the pod's one place for the
   agent: while anyone's question holds that place the pass starts nothing, and while an order's
   run holds it whoever asks is told *The agent is answering another question…* (§56 step 1), the
   order's author included. Its author reads and stops that run through `/api/agent/runs/{id}`
   as their own; a stop is not a miss. `docker compose logs app` has `standing orders' worker
   started` at start and `standing orders' worker stopped` at shutdown, and, once each time it
   changes, `standing orders are not run in this organization: …` with its `reason`: a switch of
   step 2, the consent, the AI card (§56 step 1) or the budget. `a standing order's turn failed
   in this organization: <type> at <file>:<line>`, logged once while the same fault repeats,
   means that organization's turn failed and its orders are tried again at each pass; the other
   organizations' orders still run. An unreadable card key or a 503 for the card is the AI card
   (§56 step 1); a database error is the database container (`docker compose ps db`). `standing
   orders' pass could not run: <type> at <file>:<line>` means no organization's turn was tried
   in that pass, most often because the database could not be reached. Neither line holds a
   question or a value. Read the order's row in the person's own list:
   - `lastRunAt` is empty: it has not run yet. Its first run is at `nextRunAt`, at the worker's
     first pass after that with the switches on and the card usable.
   - `lastOutcome` is `budget`, *Not run: this organization's standing orders have used their
     model budget for the last 24 hours. It runs when there is room.*: the organization's
     standing orders started runs in the last 24 hours that read more than 900,000 of their
     1,000,000 input tokens, a run left running or ended by a stopped process counting as
     100,000. It is not a miss, the order stays due, and it runs at the first pass with room. A
     person's own questions are not counted.
   - `lastOutcome` is `interrupted`: LoonInspect stopped during the run. The order runs once
     more at the next start; a second interruption in a row waits the 24 hours. A process that
     was killed writes nothing: its run is settled as interrupted within a few minutes of the
     next start and the order runs again.
   - `expired: true`: its 30 days ran out. Its author renews it (step 4) or deletes it.
   - *Paused: its last runs gave no answer that passed the check. Renew it to try again.*: three
     runs in a row ended without a checked answer. Its author renews it. The model server's own
     stops, a card changed or removed during the run, the switches and a person's stop are not
     counted.
   - *Paused: the password of the account that kept it was changed or reset since it was kept or
     last renewed. Its author renews it from a new sign-in.* (`generation`): the author's password
     was changed or reset. Its author signs in and renews it.
   - *Paused: an administrator removed the second factor or the passkeys of the account that
     kept it, which ended the sign-in it was kept or last renewed from. Its author renews it
     from a new sign-in.* (`session_ended`): an administrator removed the author's second factor
     or passkeys (§55 step 11). Its author signs in again and renews it.
   - *Paused: this organization requires two-step sign-in, and the sign-in it was kept or last
     renewed from does not answer that. Its author sets it up on My Account, signs in with it
     and renews the order.* (`second_factor_owed`): two-step sign-in is required and the sign-in
     the order stands for did not use it (§55 step 11).
   - *Paused: the account that kept it is not active. Its author renews it once the account is
     active again.* (`inactive`): the account's row says it is not active, and no disable on
     **Settings › Accounts** ended the order (a disable there stops it, below). Whoever changed the
     row puts it back, then the author signs in and renews it.
   - *Paused: the account that kept it no longer holds a membership in this organization. Its
     author renews it once it holds one again.* (`membership`): the account lost its membership
     here. Whoever runs this deployment restores it, then the author renews it.
   - *Paused: the account that kept it holds none of the read permissions it was kept with. Its
     author renews it once their roles hold one.* (`no_permissions`): a role was taken from the
     account. An administrator gives one back on **Settings › Accounts**, then the author renews
     it.
   - *Stopped by an administrator*: step 6.
   - *Stopped: the account that kept it was disabled. Enabling the account again does not bring it
     back; its author keeps the question again.*: an administrator disabled the author's account on
     **Settings › Accounts**, which stops every order the account holds, in every organization, in
     the same step. A run in progress then reads nothing more, sends its model nothing more and
     writes nothing on the order. Once the account is enabled again, its author deletes the order
     and keeps the question again. Otherwise it is deleted, with its findings, 30 days after the disable.
   - active and not expired, and its run is refused part-way: §55 step 11.

   Each pause the worker writes has one `agent.order.paused` entry (step 9).
8. **A finding shows an id and a time and nothing else.** Its `withheld` says
   `permissions_lowered`: the finding was read with a permission its author no longer holds, so
   what it found is not given. Given the role back, the same request shows it whole. The route
   gives an order's newest 30 findings.
9. **Who did what.** The audit file has one entry for each keep, renewal, delete and stop:
   `agent.order.created`, `agent.order.renewed`, `agent.order.deleted` and `agent.order.stopped`.
   Each has `agent_order` as its `target_type` and the order's id as its `target_id`. A keep adds
   the run's id, a keep and a renewal add the expiry and the read permissions, and a stop adds
   `reason: administrator` and the author's label. A disable writes one `agent.order.stopped`
   for each order it ended, in that order's own organization, under the `system` actor, with
   `reason: account_disabled` and `author_account_id`; the account's own `account.disabled` is
   in its home. A record in another organization carries the disable's `request_id`, and no
   `ip` or `user_agent`. When an entry cannot be written the disable and its stops stand. The container
   log has `audit write failed`, with `audit_action` `agent.order.stopped`, when the file could not
   be opened, and `--- Logging error ---` with the system's reason when the volume is full. No entry
   holds a question, an answer or a value.
   A refusal writes no entry, and neither does a second stop. The worker writes
   `agent.order.paused` when it pauses an order, under the `system` actor, with the same
   `target_type` and `target_id`: `reason` is `no_checked_answer` or the word its run's grant was
   refused with, beside `author_account_id` and the `run_id` of the run that missed or was not
   started. An order's runs have their own `agent.run.started` and `agent.run.ended` entries,
   under the `system` actor, naming the order (§55 step 11).
10. **On the Ask page.** A release that offers standing orders shows them at **Ask** (`/ask`). This
    one shows nothing of them there. The page shows LoonInspect's sentences above as they are sent,
    and in German its own translation.
    - **Keep** is under a checked answer, as *Ask this every day*, while that answer is less than 15
      minutes old and the **Standing orders** switch is on. It is not under a run that ended another
      way. An answer that an order was kept from, or that an order's last run gave, says *This
      question is one of your standing orders.* instead.
    - *Your standing orders* is under the question box, with each order's state, its findings,
      **Renew for 30 days** and **Delete**. **Renew** is missing from a stopped order, and from every
      order while one of step 2's switches is off. The orders can still be read and deleted then.
      With **Ask** off the menu has no Ask entry: open `/ask` by its address.
    - *Every standing order in this organization* is below that, folded, for whoever may change
      feature flags. It is read when it is opened. **Stop** is there and nowhere else.
    - *Due since … and not asked yet. This organization's standing orders may have used their model
      budget…*: an order more than an hour past its time that LoonInspect gave no reason for. The
      consent and the AI card leave no reason on the order: read the log line of step 7.
    - *LoonInspect did not answer, so this page does not know whether that was done…*: a press got no
      reply. Read the list again before pressing once more. A second keep of the same answer is
      refused (`already_kept`), so it cannot make two orders.
    - The lists are read when the page opens and after a press, and never on a clock. Reload the page
      to see a run that ended since.

## 58. An Addigy connection reads nothing, or its installed apps stand still

The Addigy preview ([`addigy-preview.md`](addigy-preview.md)) is off by default. Start with the connection's
row on **Settings › Connections**, then the run's log: **Sync now**, then **More details**.

1. **Addigy is not in the Provider list, or the row says *Not contacted: The Addigy preview is off on this
   server*.** `ADDIGY_PREVIEW` is not `true` in this server's environment. Set it and restart. Nothing that was
   collected was removed.
2. **Skipped: *Not run: the Addigy preview is off…*** under Collections is the same switch, met by the schedule.
3. **A run failed.** Its error is one of these:
   - *Addigy refused this connection's API token (401)* → the token expired, was deleted or was mistyped.
     Create one in Addigy under **Account › Integrations** and enter it on the connection. The Macs keep what
     they had, with its dates.
   - *This API token belongs to Addigy organization … , not …* → the token is another organization's, and
     nothing was read. Use a token made in the organization the row names, or add a connection for the other.
   - *Addigy refused to let this connection's API token read …(403)* → the sentence names the permission.
   - *Addigy is limiting this connection's requests (429)* → the sweep stopped at once and did not ask again,
     because Addigy can lock a token that keeps asking. Look for another tool that uses the same token. The
     next scheduled run asks again.
   - *LoonInspect could not reach Addigy (…)* → the server's network, its proxy, or the base URL, which is
     `https://api.addigy.com`.
   - *Addigy's answer about … was not usable* → an address that is not Addigy's API, or a change in it. If the
     base URL is right and it repeats, report the sentence and the run's ID.
4. ***Couldn't read installed apps for this organization. Check the token's app inventory permissions.*** The
   Macs were updated and their apps were not. Each Mac keeps its earlier app list, nothing was recorded as
   removed, and the collection's last success stays at the last sweep that read apps. In Addigy, check that the
   token has **View Devices**, then run the sweep again.
5. **The run succeeded and one Mac's apps are old.** The log says which case it is:
   - *Addigy has no app list yet for N Macs* → the list comes through MDM. In Addigy, open the Mac and check
     that it is enrolled in MDM and has checked in.
   - *…is more than 7 days older than the rest of its inventory* → Addigy's agent reports and MDM does not.
     Check that the Mac can reach Apple's push service (`17.0.0.0/8`, port 5223 or 443).
   - *Addigy's app list for N Macs failed or changed while it was read* → the next sweep reads it again.
   A value that stands still beside newer ones is the same rule for a single fact: *N facts failed or did not come on
   N Macs, and each keeps the value it last had*. In Addigy, open the Mac's facts to see which show an error. When every
   custom fact stands still, look for *Addigy's list of custom facts came back empty or far shorter than before*.
6. **A device is missing.** *N devices not recorded: Addigy does not know the model yet* → it has not reported to
   Addigy. A device that is not a Mac is counted as `otherDevices` on the *sweep complete* line and never
   recorded.
7. **A removed Mac is still listed.** A Mac that a sweep's list does not name is asked for by its ID, and is counted as
   gone only when Addigy answers that it has no such device. It then stays listed for seven days, as in
   [§16](#16-a-mac-i-deleted-in-jamf-is-still-listed-or-a-mac-vanished-from-the-list). Until it is counted as gone, the
   run's log says why:
   - *Could not be checked: N Macs that Addigy's list did not name* → Addigy answered neither with the Mac nor that it has
     none. The line names the first one's agent ID, the reason and what to check. The next sweep asks again.
   - *Not asked for: N Macs …, because a sweep asks for at most 500* → many Macs left Addigy at once, and each sweep settles
     up to 500 more. *Because it stopped after 3 answers in a row were no use* → the *Could not be checked* line above it
     says what was wrong. Each sweep asks in a new order, so Macs Addigy always fails on do not keep the others from being
     asked for.
   - *device census refused: …* → Addigy's list came back empty or named under half the Macs on record, so nobody is counted
     as gone and none is asked for. Check in Addigy that the Macs are still there, then use **Sync now**.
8. ***N devices of another organization, and none was recorded*** → Addigy returned rows this connection does not
   read. Report it with the run's ID: LoonInspect asks for one organization only, so this is not expected.

**AK.** A run failed with a sentence this path does not list, or step 8 → report it (§8), with the sentence and the
run's ID.

## 59. "The sign-in page says *The server did not confirm the sign-out*"

**Sign out** ends the session on the server, whose answer removes the session's cookie from the
browser. No such answer came within ten seconds, and LoonInspect could not see either that the session
was over, so it may still be live. Until the server confirms the sign-out, or somebody signs in here,
the address you signed out at does not let this browser back into the app: each page load there asks for
the sign-out again. At another port of the same host LoonInspect still opens signed in (step 6). A
LoonInspect tab that was already open stays signed in until it is reloaded, so close it.

1. **Press *Try signing out again*.** The message goes away: the session is over. It stays: step 2.
2. **Is the app answering?** `curl -s $BASE/api/health` is `{"status":"ok"}` → step 3.
   `{"status":"unavailable","reason":"database"}`: check `docker compose ps db`, then §4. No answer:
   the app is down (§4), or this network does not reach it. The session is kept in the database, so it
   is live again when the app is.
3. **Did the sign-out reach it?** `docker compose logs app --since 30m | grep /api/auth/logout` has one
   line for each that did.
   - No line: something in between answered instead, such as a proxy that asks for a sign-in of its
     own first ([a proxy in front](#a-proxy-in-front-answers-for-itself)).
   - `"status_code": 204`: the session was ended and the answer was lost. Step 1 confirms it.
   - 500 or more: the app failed. Step 1 again, now that step 2 says it is well; still failing: report
     those lines (§8).
4. **You have to leave this browser first.** Delete this site's cookies in the browser's settings:
   nothing in it can use the session after that. Closing the browser is not enough. It keeps the cookie
   for the session's idle limit, an hour unless `SESSION_LIFETIME_SECONDS` says otherwise. With `0`
   there is no limit, and a browser that reopens its last windows can bring the cookie back. The session
   itself ends at that limit, or as soon as you change your password in another browser (**My Account ›
   Change password**) or an administrator resets it (**Settings › Accounts**).
5. **In LoonInspect.app**, **View › Reload Window** asks for the sign-out again. Still not confirmed: the
   local service is not answering, §25. The app keeps the cookie too, it has no settings to delete it in,
   and quitting it does not end the session. To end it on the server, take either way at the end of
   step 4, in the browser that **LoonInspect › Open in Browser** opens.
6. **LoonInspect opened signed in after this message, and nobody had signed in.** The browser remembers
   the sign-out for the address you signed out at, and the cookie works at every port of that host. Either
   LoonInspect was opened at another port (a tunnel's, a second proxy's, or the new one LoonInspect.app
   takes when its last one is busy), or the browser could not remember, most often because its storage for
   this site is full. Sign out there, and take step 4 if the message returns. The first address still asks
   for its sign-out at its next page load, which signs out anyone who has signed in at the other port since.
