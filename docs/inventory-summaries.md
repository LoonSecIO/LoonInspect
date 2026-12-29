# Inventory summaries (#594)

## Contract

Under Settings → AI → Inventory summaries, an administrator can select a saved Apple FM
or OpenAI-compatible service. This manual choice stays fixed, including after an upgrade.
The master switch and inference consent are both required. The 500-character preference
sets tone and emphasis. It grants no tools or action authority. Encrypted secrets stay
server-side. Settings and metrics are available in English and German.

A manual choice, consent, the master switch and the saved card are checked again after a
summary has waited for its turn, before anything is sent. If one of them has changed, the
summary is dropped with its reason. A request already on its way cannot be recalled; its
answer is discarded.

**Automatic** becomes available for summaries when two saved private services qualify.
Cards with the same resolved address and port count once. If only one service still
qualifies, Automatic stays selected and can use that service. If none qualify, jobs that
no service has received wait until one becomes eligible or their original one-hour
deadline passes.
Waiting consumes no attempts. Automatic never sends work to a hosted endpoint or
changes the service used by Ask. Changing between Automatic and a manual choice drops
the summaries still queued under the earlier one; the recorded changes stay.

If the operating system confirms a connection refusal before the summary could
reach a service, Automatic immediately tries another eligible private service
when one is free. Both attempts count toward the same three-attempt limit.
The worker can switch once per pass. If the other service is only busy, the job
waits for it and uses no further attempt. If neither service accepts the connection,
the usual retry delay applies while attempts remain. A timeout, an HTTP response
or an uncertain delivery keeps any retry on the original service. A refusal while
LoonInspect asks Ollama which models are loaded sends no inventory and uses no attempt.

After a confirmed refusal, Automatic skips that private IP address and port for
30 seconds when assigning new jobs. The cooldown applies to one tenant in the
current application process. It covers every card that resolves to that socket
and clears on restart. Skipping a service costs no attempt and leaves the
original deadline unchanged. Once the cooldown ends, the next eligible job can
try the service again. Another refusal starts a fresh 30-second cooldown.

A service that answers with an error gets a pause of its own: after any HTTP error
except a rate limit, an unsupported reply format, or an Ollama card with no compatible
model loaded. The summary that met the error has failed and does not move. New jobs
leave that service alone for 30 seconds, then one of them tries it again. Each further
error doubles the pause, up to five minutes. An answer ends it, and so does an edit to
the card. The pause keeps the rest of the queue for the other service.

A service can also answer quickly with text that fails validation (`unsupported_number`,
`unsupported_no_change` or `invalid_summary`). Any model has the odd reply rejected, so a
few change nothing. When its last ten calls all gave no usable summary, new jobs go to the
other private service for 30 seconds, and the pause grows as above. It holds only while the
other one qualifies, is not paused itself, and had at least half of its own last ten calls
used. In the Mac app a local service must also be running. With one service, or two that
both do poorly, jobs go on as before. One accepted reply ends the pause, and so does an edit
to the card. The comparison is of usable replies, not of speed: with a queue too long to
finish within the hour, passing over a fast service that is right now and then can leave
fewer summaries completed.

If both services refuse, most jobs wait out the cooldowns without using an attempt.
The jobs that try a service again do use attempts, and a job refused three times has
failed for good. That is about one summary a minute for as long as both services are
down. The others run once a service returns, up to their own one-hour deadline.

Code compares committed inventory, never calling a model from ingestion or waiting for SIEM
source delivery. It compares app versions and available vulnerability assessments, OS version/build,
`diskEncryption.fileVault2Enabled`, security SIP/Gatekeeper/firewall, and extension attribute values
(#644). Corpus-only CVE changes and severity-count changes with unchanged CVE IDs trigger work on the
next inventory observation. Missing sections are unknown, never removals. A first partial snapshot
establishes a partial baseline; a later newly observed section extends that baseline without AI unless
an already observed value also changed. A name-only app change is `metadata_changed`, not
`assessment_changed`.

**Extension attributes (#644).** A definition is compared by its `definitionId`, on its `values`
only; the name is a label the admin can change in Jamf and is never a change of the device. The
Change Log policy is the gate, and the only one: a definition muted under Settings → Change tracking, or
one the current level would not log as updated, is not evidence, so no job and no model call. A
quarantined definition (`docs/jamf-observations.md` §7) never reaches the snapshot at all. The
first sight of a definition is that definition's baseline, not a briefing: an admin who creates an
EA reaches every device on its next report, and forty thousand baselines cost nothing. A definition
the device stops reporting is dropped from the state silently — deleted, muted or quarantined, it
is neither a change of the device nor a gap in the observation. **Values reach the provider.**
The names and values of changed definitions are fact lines, bounded and stripped of markup like
app names; they are fleet data and untrusted input under
[`ai-threat-model.md`](ai-threat-model.md) P1. Mute a definition whose values carry a person's
name or address before enabling summaries. On upgrade, the first observation of each device
extends its baseline with the section; value changes are briefed from the second observation on.

**Kyle's review ruling: emit meaningful changes only.** Comparable unchanged observations retain
exactly `No updates` in per-device summary state, with zero AI calls, zero summary job rows and zero
extra SIEM events. Baseline and incomplete observations also remain local. Drops/failures are counted
and logged with reasons and next checks, not emitted as empty briefings. The original inventory
remains the evidence fallback. Only completed/cached meaningful-change briefings emit a summary.

## Evidence and prompt

Code owns all counts and comparisons. The model receives at most 2400 UTF-8 bytes of compact fact
lines plus 800 bytes of preference, not raw inventory, device identity or CVE lists. They
travel as one JSON object, apart from the instructions, with format and control characters and
model control tokens removed. Security, disk encryption and OS lines come before app and
extension attribute lines, so the budget drops the latter first. Omitted lines
are counted. It returns at most 180 tokens of advisory prose. Bounded/plain-text/numeric checks,
and refusals of links, hidden characters and bare "nothing changed" replies,
reject unsupported output; they do **not** prove semantic accuracy. A shortened version such as
`128` when only `128.0.1` occurs in the facts is conservatively refused as `unsupported_number`.
The detailed deterministic evidence remains authoritative for SOAR decisions.

The first iteration consumes the snapshot's aggregate severity counts, not the newly merged
finding ledger's history. It detects changing severities but does not invent which CVE changed
severity or resolved counts per severity. Full per-finding enrichment can follow the ledger work.
An ID absent from a truncated current list is not reported as resolved; unavailable assessment is
not zero. Unique old/new versions of one app identity are paired; ambiguous multiversion installs
remain separate installed/removed records.

## Storage, queue and scheduling

Four tables have FORCE RLS: settings, per-device state, changed-observation jobs, and minute metric
counters. State keeps the latest compact app list (including already-capped CVE lists), source ID,
source time and local summary status/text. It is one row per device, retained for the next comparison.
State size still grows with each device's app count and corpus coverage; it is not a full historical
inventory copy. Measure actual state storage before sizing a large deployment.

The existing outbox receives one nullable `summary_collected_at` receipt marker, independent of
`fanned_out`. That marker and comparison state/outcome commit together; no extra receipt job is
needed for unchanged observations. Unlike a numeric high-water cursor, this cannot miss a lower
source ID whose transaction commits later. A partial index covers eligible inventory intake by tenant,
creation time and ID. Intake reads at most 500 snapshots since enablement, with a seven-day lookback.
Malformed identity/time is counted and marked, so one bad event cannot starve the queue forever.

**Device history before comparison.** While a receipt meets those intake conditions,
its observation says the comparison is pending. A first comparison can produce a
baseline, and a quiet one can produce *No updates*. Neither requires a model call.
An older observation with no retained summary and no matching receipt awaiting
comparison keeps its original wording. Opening history never starts inference.

**Automatic queue.** A job awaiting its first placement can be queued behind other
work. Check queue age on **Overview → Inventory AI**. If a worker found no eligible
private service free for this queue in the last 30 seconds, history also explains
that wait for untried jobs already in the queue. A service might be busy or
unreachable. Test the saved connections under **Settings → AI**. This observation
is local to the worker process and clears on restart. When it covers a job's
deadline, history preserves the reason after the queue row is removed. A job with
no evidence of a service wait keeps the generic expiration message. In every case,
**View recorded changes** opens the underlying evidence.

A tenant may have 1000 pending/leased changed jobs. Capacity drops record a counter and reason,
not another full evidence row. With a manual choice and inference consent on, completed cache entries
can be used at intake even when that queue is full. Terminal changed jobs/cache expire after eight days;
minute counters after 25 hours, including while inference is disabled. At 30,000 devices, six
*unchanged* sweeps a day no longer produce roughly 1.44 million eight-day job receipts. A fleet with
genuinely changing evidence at that frequency can still produce many jobs; this is not a proven
30,000-device capacity claim.

Two workers drain available jobs for up to 30 seconds of scheduling time each (an active request
can finish within its own timeout), with a 1000-job fairness bound. Cache hits are drained in the
same pass; a pending twin of a live lease is skipped so unrelated work proceeds. The loop sleeps
five seconds **after** a tick finishes, and is cancelled/awaited at shutdown. Slow model calls do
not create overlapping APScheduler invocations or maximum-instance warnings.

Apple FM has one in-process lane. Interactive requests take priority over queued background work,
but never interrupt an already active call. Background pauses (1–60 seconds; default 2) do not
occupy the lane. One application process per shared FM endpoint remains the supported configuration;
unrelated programs/containers are outside this meter. OpenAI-compatible uses bounded concurrency.
Native OpenAI Batch is not used because its documented 24-hour completion window cannot promise
the one-hour TTL: https://developers.openai.com/api/reference/resources/batches/methods/create.

TTL remains one hour from **source enqueue**, never extended by retry. `queuedAt` records actual
job creation independently. Calls have at most 60 seconds and no more than remaining TTL. Claims
have a two-minute recovery lease. Rate-limit/timeouts/unreachable failures retry up to three attempts.
Within a tenant, manual cache entries match the selected configuration, prompt version
and complete evidence. With consent off no stored answer is used, although reusing one
calls no AI service: the summary is dropped as `consent_missing`, as it is under Automatic.
Automatic checks the rendered preference and evidence across devices before dispatch.
Only an original Automatic completion from a still-eligible service with a verified model
choice can supply an answer. A cache hit keeps a separate history for each device and
cannot extend the original eight-day lifetime.
A process crash after inference and before commit can repeat the call.

**Destination and model history (#1237).** At dispatch the worker records a digest of the
validated service address, path and address pin on the job. The digest contains no raw URL
or key. A cache hit keeps the original provider, destination and model. Device history keeps
the reported model, falling back to the requested model if the service gave no name.

Upgrading preserves the administrator’s manual choice and existing histories. Older jobs
have no destination evidence, and a card edit cannot supply it later. For Automatic reuse, the
original pin must match a currently approved private destination. An unpinned manual job
cannot satisfy that check. Downgrading the schema removes the added fields.

### Ollama memory limit

Ollama runs some models on its MLX runner: `ollama ps` names it in the RUNNER column, and the
`-mlx` tags use it. That runner keeps every prompt it has answered as reusable history, and bounds
the history only by the memory the Mac has free. Ollama has no setting for it, and a context length
is a sizing hint there, not a cap. A summary run sends one distinct prompt per changed Mac, so the
model grows with every summary. Measured 2026-12-03 on Ollama 0.40.19 with a 27B model: 17 GiB
loaded, 36 GiB after 47 summary-sized prompts, about 0.4 GiB per prompt. One summary run had sent
1,072 prompts in an hour when its runner stopped answering.

So the summary worker holds the model to a limit itself. After every fifth summary an Ollama card
answers, it reads Ollama's list of loaded models. When the model runs on that runner and holds more
than `OLLAMA_MEMORY_GROWTH_LIMIT_GIB` (default `4`) beyond its starting size, both workers stop
sending, Ollama is asked to unload the model, and the workers resume once Ollama no longer lists it.
The model loads again on the next summary. `0` turns the limit off. LoonInspect.app passes no such
setting to its backend, so it always runs at the default.

The starting size is the model's installed size, the SIZE `ollama list` shows, or the least the
worker has seen the model hold just after a summary when that is lower. Some models load well under
their installed size: one measured 2026-12-04 on Ollama 0.40.21 is 33.4 GiB installed and holds 22.8
GiB loaded. Measured from its installed size it reached 38.1 GiB before the limit unloaded it;
measured from what it held it peaked at 28.2 GiB, with six unloads in 192 summaries. The worker
keeps the starting size in memory, per Ollama address and model build, and learns it again after the
backend restarts. Until a first unload it may start from a size the model had already grown to,
never from more than its installed size.

The pause is the working part. Ollama unloads a model only while no request is running on it, and
two workers sending back to back never leave it idle: an unload request alone was accepted three
times in a row while the model grew from 18.7 to 26.3 GiB. With the pause, the same load unloaded
three times in 48 summaries, about 2 seconds each, peaked at 22.7 GiB and failed no summary. The
workers wait at most 75 seconds, which covers a summary already in flight at its 60-second limit; a
model still loaded after that is being used by something else, and the log says so. The model can
pass the limit by what five prompts add, about 2 GiB in that measurement, so leave that much room
above the limit.

The limit applies to an OpenAI-compatible card whose **Service type** is **Ollama**, a card set to
prefer a loaded model, and a card left on **Automatic** at Ollama's standard local address (port
11434, path `/v1`). A model on Ollama's other runner takes its memory once at load and is never
unloaded. Only inventory summaries run the check. While a model loads again, the Prompt bar and
Explain wait for it as they do for any first request.

The check uses Ollama's own routes beside `/v1`: `GET /api/ps`, `GET /api/tags` the first time a
model is seen, and `POST /api/generate` with `keep_alive: 0` to unload. They carry the model's name
and nothing of the fleet. Each check is one AI share-log row, feature `ollama_memory_limit`, with no
fields. A pinned card's API key is not sent to those routes; a card that prefers a loaded model
already sends its key there to list models.

The container log says every unload, and every check that could not hold the limit, with what to
check next. [Troubleshooting §50](troubleshooting.md#50-ollama-runs-out-of-memory-during-inventory-summaries-or-its-model-keeps-reloading)
is the step-through.

## Wire contract

One `device.inventory.summary` event, stamped with registered `loon:inventory:summary`, is sent
only for a meaningful change with a usable summary. Optional keys are absent rather than null,
including recursively within before/after objects. This unmerged feature's vocabulary is proposed
for independent review; once shipped it follows the frozen additive-only contract.

| Key | Type and meaning |
| --- | --- |
| `event` | String, always `device.inventory.summary`. |
| `summaryID` | UUID string identifying this briefing; use for deduplication. |
| `sourceEventID` | Integer source outbox ID. |
| `deviceMeta` | Source metadata under the existing frozen contract. Its `eventID` correlates the source observation, not a unique summary. |
| `occurredAt` | ISO timestamp of source observation; also used for HEC `time`. |
| `sourceEnqueuedAt` | ISO timestamp when the source entered the outbox. |
| `queuedAt` | ISO timestamp when the changed-observation job was created. |
| `generatedAt` | ISO timestamp when this job completed, including cache completion. |
| `expiresAt` | ISO deadline, source enqueue plus one hour. |
| `summaryStatus` | `completed` or `cached`; other outcomes are local. |
| `summaryProvider` | `apple_fm` or `openai_compatible`. |
| `requestedModel` | Optional string naming the model LoonInspect asked to generate the briefing. Cached summaries carry the original request's model when recorded. |
| `reportedModel` | Optional string naming the model the provider reported in its response. Cached summaries carry the original response's model when recorded. |
| `promptVersion` | String identifying the prompt contract (`inventory-2`). |
| `shortSummary` | Validated advisory string, always present on emitted briefings. |
| `advisory` | Boolean, always true. |
| `corpusAsOf` | Array of available corpus timestamp strings; empty if unavailable. |
| `evidenceScope` | Array of strings: `applications`, `os_version_build`, `disk_encryption`, `selected_security_fields`, `extension_attributes` (the last added by #644, additively). |
| `evidence` | Object defined below. |

Every `evidence` key:

| Key | Type and meaning |
| --- | --- |
| `kind` | `changed` on emitted events. Internal comparisons can also be `baseline`, `incomplete`, `unchanged`. |
| `changes` | Array of deterministic change objects, including newly observed sections if accompanied by a real change. |
| `facts` | Compact, bounded string sent to the provider. |
| `omitted` | Integer count of fact lines omitted from that string; full changes remain in `changes`. |
| `missingSections` | Array of section names absent from this observation. |

Each change has `section` (`apps`, `operatingSystem`, `diskEncryption`, `security`, or
`extensionAttributes`). A newly observed section has `reason: newly_observed` and no fabricated
prior values. An app change has
`key` (internal app identity/version correlation string), `reason` (`installed`, `removed`,
`version_changed`, `assessment_changed`, `metadata_changed`), and available `before`/`after` objects.
Installed apps omit `before`; removed apps omit `after`. Each app object has `name` and `version`
strings, `assessment` string using the existing vulnerability assessment vocabulary, optional
`counts` using the existing `{total, severity, kev}` vocabulary, `vulnIDs` string array and
`vulnIDsTruncated` boolean. For two covered assessments, `newlyListedIDs` and `noLongerListedIDs`
are arrays of CVE IDs newly present/absent in the supplied lists; these are not lifecycle assertions.
A truncated current list forces `noLongerListedIDs` empty.

Other section changes have `field`, and available `before`/`after` native scalar values. The fields
are OS `version`/`build`, encryption `fileVault2Enabled`, and security `sipStatus`, `gatekeeperStatus`,
`firewallEnabled`. Absent keys mean unavailable; zero and false remain explicit values.

An `extensionAttributes` change (#644) has `field` (the Jamf `definitionId` as a string), `name`
(the definition's current name, a label), and `before`/`after` string arrays of the values — a
multi-value definition reports every element, an unanswered one an empty array. A definition seen
for the first time has `reason: newly_observed`, `after` and no `before`. The fact line reads
`Extension attribute <name>: <old> -> <new>.`, with `(empty)` for no value.

The private outbox envelope is stripped at delivery. HEC `time` backdates the summary to its source;
Splunk `_indextime` remains arrival time. Searches must allow late arrival. Default subscriptions
receive the new family; explicit subscriptions must add it. Summary and source delivery are independent.

## Metrics and diagnostics

The selected provider's 24-hour Overview window uses minute counters (up to one minute of boundary
rounding). Unchanged/baseline/incomplete/immediate-drop outcomes use counters rather than jobs.
Pending counts and attempt/latency measurements read jobs through the `(tenant_id, provider,
created_at)` index. Success is completed jobs / attempts; drops are dropped-or-failed / received
observations. Cache hits, no-update count, rate-limit responses, oldest queued time and diagnostic
reason counts are separate. No samples is an em dash; a polling error hides stale readings.

The diagnostics disclosure and container logs name the next check. Unexpected failures include
exception type and stack *locations*, never exception messages, payloads, API keys or local variables.
To troubleshoot, start with Settings → AI's provider test, flag and consent; then Overview's oldest
queued time and reason. Original inventory still delivers if a summary fails. Reasons are listed below.

| Reason | What to check |
| --- | --- |
| `expired` | The one-hour deadline elapsed. Check queue age and provider latency on Overview. |
| `capacity` | The summary backlog is full. Check queue age, rate limits and provider capacity. |
| `waiting_for_service` | Not a failure: under Automatic, the job waits until an eligible private service is free, up to its original one-hour deadline. If the wait is long, check queue age on Overview and the saved services in Settings > AI. |
| `waiting_for_paused_service` | Not a failure of this summary: under Automatic, a private service answered with an error and is paused for up to five minutes at a time. The device's history names the service and the error. Test its card in Settings > AI. Saving a corrected card ends the pause. |
| `ollama_model_unavailable` | Ollama has no compatible chat model loaded or installed for this card, or did not answer when asked which it has, for example because of a rejected key. Load a model, check the card's key and address, or choose a fallback in Settings > AI. |
| `disabled` | Inventory summaries or the AI master flag were disabled. Check Settings > AI and Feature Flags. |
| `configuration_changed` | Provider settings or customer instructions changed. New observations use the current settings. |
| `consent_missing` | Inference consent was revoked. Check Settings > AI before requesting another summary. |
| `stale_observation` | This observation predates the last compared snapshot. Check the source inventory timestamps. |
| `invalid_observation` | Inventory identity or occurrence time is missing or invalid. Check the source outbox event and MDM collection. |
| `overload` | The provider returned a rate limit. Check its capacity and the Apple FM pause setting. |
| `timeout` | The provider did not finish within the call deadline. Check endpoint responsiveness and queue age. |
| `unreachable` | The provider could not be reached. Test the saved endpoint in Settings > AI. |
| `http_status` | The provider refused the request. Test its model, key and endpoint in Settings > AI. |
| `malformed` | The provider returned an unsupported response shape. Check OpenAI-compatible API support. |
| `too_large` | The provider response exceeded the size limit. Check the model's response behavior. |
| `listener_unverified` | LoonInspect.app only: nothing was sent, because no program in the macOS user account running LoonInspect was found listening at the provider's loopback address, and another user account on this Mac may hold that port. Start fm serve or the model server in this user account (troubleshooting §48). |
| `unsupported_number` | The reply introduced a numeric token absent from the facts, including a shortened version. Check model choice or customer emphasis; full evidence remains authoritative. |
| `unsupported_no_change` | The reply claimed no changes despite changed evidence. Check model choice and customer emphasis. |
| `invalid_summary` | The reply was empty, too long, multiline or contained markup. Check model choice and output behavior. |
| `endpoint_refused` | Endpoint safety or key validation refused the saved configuration. Re-save and test it in Settings > AI. |
| `apple_model_refused` | The Apple card uses only Apple's on-device model, system. pcc is Private Cloud Compute, which runs on Apple's servers, not on this Mac. An admin saves the Apple Foundation Models card again in Settings › AI with the model system. |
| `apple_requirements_unmet` | Nothing was sent: Apple's on-device model does not meet LoonInspect's three requirements on the Mac that runs it, or they have not been checked. Open Settings > AI and read the Apple Foundation Models card, or choose another provider for inventory summaries. |
| `internal_error` | The summary worker encountered an unexpected error. Check the exception type and stack locations in container logs and report the summary ID. |

posture_snapshot: none

## Device history integration (#605)

The device-history card retains a summary outcome on its exact source-correlated historical point.
When summaries are off, or a summary is waiting, dropped or failed, the card links to
**Settings → AI → Inventory summaries** for an account that can open that page (#1248).
This does not extend queue/cache TTL, generate a model call, or add a wire event. Unchanged sweeps
still produce no extra summary jobs; they also do not create a history point when inventory and
assessment evidence match the last recorded point. See [Device history](device-history.md) for
historical count semantics, retention and the optional upgrade import.

The card's `No updates` sentence names what the comparison covers, and the point carries the
ledger sections the observation moved (`recordedSections`, against the span before it), so an
observation the AI had nothing to say about still says what it recorded (#644). The history
point's quiet-sweep digest deliberately leaves extension attributes out: the span already keys
on that section, and a digest that widened on upgrade would open one new point per device.

### Historical AI usage

Settings → AI → AI usage and processing capacity shows tenant-scoped UTC daily aggregates for 90 days. The first retained measurement marks the available history. Calls cover LoonInspect features, including interactive tests and background summaries. A request records the configured feature, provider, model sent, response-reported model, outcome and elapsed milliseconds. Token totals sum the provider's reported values. Parentheses give reporting calls divided by total calls. Unknown means the endpoint omitted the measurement. Provider time, when reported, is distinct from request elapsed time. These counters store only metadata.

The queue records changed observations received, first attempts, retries, cache hits, completed jobs, failures, drops and expirations on the day of each event. A cache hit completes work without an inference call. Compare received with completed and cached jobs by UTC day. The current backlog includes pending and processing jobs. Compare the age of its oldest job with the maximum age measured at attempts that day. When backlog age grows, inspect the recent attempts, provider latency, throttling and expirations before changing the provider or cadence.

## Validate Automatic for 1.9.0

Use this record for [#1241](https://github.com/LoonSecIO/LoonInspect/issues/1241).
Run the database checks against a disposable PostgreSQL instance with the test
role described in [the test setup](../backend/tests/conftest.py). Keep the
application role subject to tenant isolation. Never point these tests at a live
inventory or copy credentials into this record.

### Reproduce the queue checks

From `backend/`, with the test database URL and encryption key configured, run

```sh
uv run --frozen pytest -q tests/test_automatic_replay.py tests/test_summary_dispatch.py
RUN_DB_TESTS=1 RUN_AUTOMATIC_500=1 uv run --frozen pytest -q \
  tests/test_automatic_replay_db.py tests/test_summary_dispatch_db.py \
  tests/test_summary_refusal_db.py tests/test_summary_reuse_db.py
```

The pure tests check 500 distinct prompts and a person's place in a busy queue.
The database tests use the real collector, worker, work leases and outbox with
two simulated model endpoints. The normal database run uses eight changes and
restarts halfway. Set `RUN_AUTOMATIC_500=1` for the release run. Confirm that
the database tests ran and record the build, cohort size and test output.

| Exercise | Required result |
| --- | --- |
| One endpoint refuses a connection | In the same worker turn, the other free eligible private service answers the same summary. The source keeps its original deadline and gets one receipt. |
| One endpoint keeps refusing connections | With a new job every five seconds, only one job in six tries the unavailable service. The other five go directly to the free service. |
| Both endpoints refuse, then one returns | Each endpoint is tried at most once every 30 seconds. Most jobs wait without an attempt and finish once a service returns, with their original deadlines. A job refused three times fails with `unreachable`, about one a minute. |
| One endpoint answers with an error | The job that met the error fails. New jobs leave that endpoint alone for 30 seconds, and the pause doubles after each further error, up to five minutes. The rest of the queue goes to the other endpoint. An answer or an edited card ends the pause. |
| Only failing endpoints are left | Every summary keeps its original deadline and ends with a reason. Waiting ones use no attempt. Each worker pass looks at one waiting job and stops. |
| One endpoint refuses while the other is busy | The refused job waits for the busy endpoint and uses no further attempt. |
| Invalid reply | The job fails once with its reason. It is not retried or offered to the other service. |
| Connection failure with uncertain delivery | Retries stay on the original service. The other service processes queued changes during the retry delay. |
| Pinned retries wait for a stopped Mac listener | With one or two workers, defer each retry without another attempt. Continue the same pass and run fresh work on the free service. |
| Restart after 250 committed answers | Reopen the tenant session, recreate the transport and resubmit all 500 observations. Intake sees no change on the first 250 Macs, so they require zero further model calls. |
| Replay after completion | The original 500 changes have 500 distinct receipts and exactly one summary event per source in the outbox. Another pass adds no calls or summaries. |
| Cancel after dispatch | A worker can lose an answer before committing it. A repeated call stays on the same service and yields one committed event. |
| No eligible service | Waiting consumes no attempts. Work resumes before the original deadline or expires with a reason. No call reaches a hosted destination. |
| Duplicate evidence | The same 500 changes on 500 other Macs require zero model calls. Within one tenant, identical changes share a computation. Each Mac keeps its own history. Another tenant cannot use that answer. |

The test clock advances through retry and expiry. The Apple pacing delay is
disabled for the stub. These checks do not measure throughput, external SIEM
delivery, model quality or recovery from a machine power loss.

### Sustained connection refusals in a container

The Mac app checks a local listener before assigning a new job. In a container
the first sign of an outage may be a refused connection. Check the saved
endpoint under Settings → AI and confirm that the service is listening.
In AI Activity, check each attempt and the service that completed the summary.
One refused attempt can still result in a completed job.

The full database test queues 120 distinct jobs and starts one every five
simulated seconds. The first service returns `ECONNREFUSED` at time zero and
every 30 seconds through 570 seconds. Those 20 jobs switch to the other private
service in the same worker turn. The other 100 go there directly and use one
attempt each.
Require 120 completions, unchanged deadlines, zero hosted calls and one receipt
per source. The shorter run uses 12 jobs and expects two refusals.

A separate control simulates a connection error with no proof of refusal.
The original service receives attempts at 0, 30 and 90 seconds. The test
starts new work 100 ms after each terminal failure and runs two other jobs
during the retry delays. For this schedule the expected totals are 119 failed
attempts, 39 failed jobs, 80 completions and one job still pending at the
end of the simulated hour. Record failed jobs separately from failed attempts.

### A failing service beside a fixed choice

`test_a_service_that_fails_fast_costs_little_beside_a_fixed_choice` queues 400 summaries for
two workers. The healthy service takes five simulated seconds each. Run it with
`RUN_AUTOMATIC_500=1` and `-s` to print the figures.

| Choice | Other service | Completed | Failed | Simulated time |
| --- | --- | --- | --- | --- |
| Fixed on the healthy service, one call at a time as Apple's takes them | not used | 400 | 0 | 2,000 s |
| Automatic | refuses connections | 400 | 0 | 2,015 s |
| Automatic | answers 404 | 391 | 9 | 1,955 s |
| Automatic | returns text that is rejected | 382 | 18 | 1,910 s |

The nine are the summaries that tried the failing service, one each time a pause ended.
Rejected text costs ten before the first pause.
Automatic gives each service one summary at a time. A fixed OpenAI-compatible choice can get
two at once, so a site left with only that service can finish sooner on a fixed choice.

When every service answers 401, a fixed choice fails the whole queue at once. Automatic
fails one summary per service each time a pause ends: at most 15 an hour for one service and
30 for two. The others use no attempt and keep their deadline. While they wait, Device history
names the paused service and its error on each of them. With the key corrected after half an
hour they complete. Uncorrected, they expire at one hour with
`expired_waiting_for_paused_service` and the service's name.

### Record the hardware comparison before tagging

Use synthetic observations on an isolated test site. Record the commit, host
models, service and model versions, queue depth, concurrency and pacing. Keep
the same hardware, model settings, 500 distinct inputs and outage timing for
each comparison. Begin from equivalent clean snapshots so one run cannot use
the other's answers. Preserve the site's normal pacing.

1. Run a fixed manual selection, then Automatic. Record each run with both
   services healthy. Repeat with the same interruption schedule. Measure from
   source enqueue to the last useful answer. Count unfinished and expired work.
2. With a batch in progress, submit a human question to each service in turn.
   Record when it was queued and when it started. It must get the next free
   slot after the current call, ahead of waiting summaries. Keep active calls
   on their original service.
3. Stop one service, then both. For a confirmed refusal with a free private
   alternative, check that the same job tries it without waiting for the retry
   timer. Check that new jobs skip the refusing socket for 30 seconds in that
   process and wait when both are unavailable. Expect about one `unreachable`
   failure a minute while both are down in a container. If the other service is
   busy when one refuses, the refused job shows a wait. Restore one service before the
   job deadline and confirm that work resumes after its cooldown. Record the
   visible reason and next step, the original deadline and the service and
   model on the result. Verify manual choices did not change.
4. In a separate trial, leave no eligible private service through expiry with
   a hosted card configured. Check service-side request counts and AI Activity.
   Require zero hosted calls, a visible expiry reason and access to local facts.

| Run | Useful answers by 1 h | Missed deadlines | Errors | Time to finish | Human wait | Hosted calls |
| --- | --- | --- | --- | --- | --- | --- |
| Fixed, healthy | 495 | 0 | 5 | 19 min | 0.9 s | 0 |
| Automatic, healthy | 500 | 0 | 0 | 11 min | under 0.1 s | 0 |
| Fixed, outage | 287 | 0 | 213 | 10 min | not asked | 0 |
| Automatic, outage | 493 | 0 | 7 | 16 min | not asked | 0 |
| Automatic, no private service, 150 changes | 0 | 92 | 58 | none | not asked | 0 |

Recorded on 2026-12-24 at `39cb056c`, on an isolated site under Docker Desktop with invented
Macs. The Mac was an Apple M4 Max on macOS 27.3. The services were Apple's `fm serve` (model
`system`) and Ollama 0.40.25 with `qwen3.8:27b-mlx` (`5642e97495e1`), reasoning effort `none`.
The first four runs queued 500 distinct changes each, at normal pacing. The fixed choice was
Ollama, which takes two summaries at once. Automatic gives each service one. In both outage runs
Apple's service stopped at minute 5 and returned at minute 20, and Ollama stopped at minute 10
and returned at minute 15.

- **Healthy.** Automatic used both services: 293 answers from Ollama and 207 from Apple's. One Apple
  call timed out and its summary still completed.
- **Errors.** The fixed outage run lost 210 summaries to `unreachable`, all within two minutes of
  Ollama stopping. Automatic lost four. Every other error in the first four runs was
  `unsupported_number`, from Ollama: five, none, three and three.
- **One service down.** Apple's service was tried once about every 35 seconds, and Ollama wrote the
  rest. Three refused summaries moved to Ollama at once. Five found it busy, waited about 36
  seconds and were then answered there. The last was still waiting when Ollama stopped.
- **Both down.** The rest waited with their original deadline. Work resumed about five seconds
  after Ollama returned. Device history named the wait, what to check and the deadline, in
  English and German. A summary no worker had picked up yet showed the deadline without a reason.
- **People.** Each service was asked one question during the healthy runs, and the fixed run
  was asked again later. No wait was longer than one summary takes.
- **No private service.** With both services stopped for the whole hour and an Anthropic card
  saved, 58 summaries failed with `unreachable`, about one a minute, and 92 expired at their
  deadline. The share log holds 178 rows for that hour, 89 for each private address and none for
  the hosted one. An expired Mac's history said the summary had expired after one hour, gave the
  deadline and linked to its recorded changes. It did not say that no service had been available.

Hold the release if Automatic misses more deadlines than the corresponding
fixed run, a queued summary overtakes a person, or any Automatic call leaves
the private destinations. Keep this comparison separate from the pod and Mac
upgrade and restore records in [#1226](https://github.com/LoonSecIO/LoonInspect/issues/1226).
