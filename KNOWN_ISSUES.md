# Known issues

Limits this project knows about and has not fixed. Every number here was measured on
2026-09-01 against a throwaway `docker compose` stack built from `main` at `8af4375`
(schema revision `d5b1e7c4a930`) on Postgres 17.11 — not estimated, and not carried over
from an earlier version of this file. Where a figure is arithmetic on a measured
constant rather than a direct observation, it says so — and where a section was measured
later, on a different stack, it names its own date and sha (§8).

Operating procedures — backup, restore, upgrade, rollback — are in
[docs/operations.md](docs/operations.md). Security reports go through
[SECURITY.md](SECURITY.md), never a public issue.

---

## 1. `device_changes` grows for ever, unless you bound it

**The limit.** What ages out on a clock is the machinery around the record, not the
record: outbox events after 7 days (`event_outbox_retention_days`, or 30 under
`dead_letter_retention_days` for one whose delivery dead-lettered), runs and their log
lines after 30 (`run_retention_days`), the closed alert latches that ride that same
setting, the audit log by daily file rotation keeping `audit_retention_days` files, the
share log of what left the box after 90 days, terminal inventory summary jobs and cached
prose after 8 days (including while summaries are disabled), summary metric counters (25 hours), AI usage aggregates and lifecycle metadata (90 UTC days), the URL, text and
contact written on a coverage request or match report 90 days after its case closes, each question asked of the agent
with its answer and the tool calls behind it 30 days after it started (#1169), a standing order an administrator stopped
or that expired, with its findings, 30 days after the stop or the expiry (#1169), expired or revoked sessions a day after
they die, and the passkey challenges nobody answered once their five minutes are up, as the next is handed out. The change log is not one of them by default: nothing deletes a
`device_changes` row while `CHANGE_LOG_RETENTION_DAYS` is `0`, which it is unless you set
it. Set to a number of days (#785), rows observed longer ago than that are deleted
nightly at 02:50, in batches of 10,000, and the table holds a steady window from then on.

**Measured.** 514 bytes per row, all in — 390 bytes of heap and 124 of index across the
seven indexes on the table — over 200,000 synthetic rows of the commonest shape (an
application whose version moved). A second run of 50,000 rows in a different shape came
out at 480. Call it **500 bytes a row**.

**Where it bites.** Multiply by your own change rate; the row size is the measurement,
the rate is your fleet's. At two logged changes per device per day:

| Fleet | Rows / year | `device_changes` / year |
| --- | --- | --- |
| 1,000 | 730,000 | 0.37 GB |
| 10,000 | 7.3M | 3.7 GB |
| 40,000 | 29.2M | **15 GB** |

(GB = 10⁹ bytes. The rate is the assumption in that table — a fleet on a monthly patch
cadence sits well under it and a fleet mid-migration sits well over it. The change *log*
counts every change your policy keeps, which is a larger number than the wire figure in
the README, since that one counts only what a destination is subscribed to.)

**The setting.** `CHANGE_LOG_RETENTION_DAYS=90` in `.env`, then `docker compose up -d`.
The first night deletes everything older than the window, ten thousand rows a statement,
and each night after that deletes one day's worth. Deleting change rows is safe by design
and not a hack: `device_changes` is *derived* from the observation ledger, and the model
says so in as many words — "deletable without loss — the spans hold the truth and a
re-derivation under a different policy is always possible". What you lose is the Changes
view's history beyond that window, and the artifact search over it; the ledger, the
devices and the app catalog are untouched, and nothing on the wire changes, since every
event left through the outbox when it happened. The default is `0` on purpose: an
investigation fourteen months after the fact needs the rows, and that is the product's
strongest use, so the clock is yours to set and never set for you.

**Reclaiming disk by hand**, once, for a window the nightly purge will keep from then on:

```bash
docker compose exec -T db psql -U looninspect -d looninspect \
  -c "DELETE FROM device_changes WHERE observed_at < now() - interval '90 days';" \
  -c "VACUUM (ANALYZE) device_changes;"
```

Run it as `looninspect`, the bootstrap superuser, exactly as written: `looninspect_app`
is `NOBYPASSRLS`, so the same statement as the app role deletes one tenant's rows and
silently leaves the rest.

Measured, on 50,000 rows half of which were older than 90 days:

```
 rows  | on_disk
-------+---------
 50000 | 24 MB

DELETE 24981
VACUUM
 rows_left | on_disk
-----------+---------
     25019 | 24 MB
```

**Note the second `on_disk`.** Plain `VACUUM` marks the pages reusable, it does not
give them back to the filesystem, so a purge run to free disk frees none — the nightly
purge included: it keeps the table from growing past the window, and the pages it frees
are reused by the next day's rows. `VACUUM FULL device_changes` gives them back, and
takes an `ACCESS EXCLUSIVE` lock on the table for the duration — every read and write
blocks. Schedule it, or size the volume so you never need it.

## 2. The observation ledger grows for ever, and cannot be safely pruned

**The limit.** Same absence of a retention setting, different consequence:
`observation_spans`, `observation_sections` and `observation_entries` are the evidence
every change is derived from, and an old section row stays after nothing points at it.

**Measured**, on `observation_sections` with 40,000 distinct application sets of 100
apps each, drawn from a 5,000-app tenant catalog so the shared digests behave the way a
real fleet's do: **90.6 bytes per app entry**, all in — 6.7 MB of heap, 331 MB of TOAST
and 24 MB of index for 4,000,000 entries. With every digest distinct instead (no app
shared between any two devices — a shape no real fleet has, but the ceiling) the GIN
index on `entry_digests` stops sharing posting lists and the same 4M entries cost
**224 bytes each**, 897 MB.

**Where it bites.** A 40,000-device baseline sweep at ~100 apps a device writes about
**360 MB** of ledger, once. After that a section row is written only when a device's app
*set* changes, and it carries that device's whole list — so one new application on one
Mac costs ~9 KB, not ~90 bytes. At 40,000 devices with 5% of the fleet changing on a
given day that is roughly 18 MB a day, **6.6 GB a year** — arithmetic on the measured
constant, not an observation.

**A silence opens a span.** An unchanged read that comes more than two days after a Mac's
last one opens a new span row, so the evidence report can measure the silence as a gap
([docs/jamf-observations.md](docs/jamf-observations.md) §4). It writes no section rows.
**Measured**, on 22,000 span rows copied from the test suite's fixture Macs (about ten
section digests each): **1.7 KB a row**, all in — 1.3 KB of heap and 0.4 KB of index.
A Mac that goes quiet every weekend, or a fleet that inventories weekly, adds about 52 a
year: roughly 88 KB a Mac, **3.5 GB a year at 40,000 devices**. That is arithmetic on the
measured constant, and the ceiling: a Mac that reports daily adds none.

**Workaround.** Capacity planning, and only that. There is deliberately no purge
command here: unlike the change log, the ledger is the truth the change log is derived
from, and a hand-written `DELETE` that orphans a span's section digests leaves the
diffing engine comparing against evidence that is no longer there. Size the volume,
watch it (§3), and if you need bounded ledger retention, open an issue — the shape of a
safe pruner is a design question, not a `DELETE`.

## 3. A full database volume takes the instance down, and says so only in the database's log

**What the volume holds, before it is full:** Settings › Support › **Storage** (#786) lists
every table in §1 and §2 with its size, its row estimate and the clock it is on, read from
this database — the arithmetic above, measured rather than multiplied.

**The limit.** Nothing in the product watches free space on the database volume.

**Measured.** Filling the volume under a running Postgres 17.11:

```
PANIC:  could not write to file "pg_wal/xlogtemp.89": No space left on device
server closed the connection unexpectedly
```

The server restarts, recovers, and then refuses every connection — while the container
still reports `Up`:

```
$ df -h /var/lib/postgresql/data
tmpfs   96.0M   95.9M   52.0K  100%

$ psql -U looninspect -d looninspect
psql: error: … FATAL:  could not write init file: No space left on device
```

The application does the right thing in front of that — `/api/health` returns 503 and
the container goes `unhealthy` (§4) — but nothing anywhere names *disk* as the cause.
That sentence exists only in `docker compose logs db`.

**Where it bites.** Whenever §1 + §2 + WAL exceed the volume. At the rates above a
40,000-device instance adds about 22 GB a year, so a 100 GB volume lasts under five —
and far less than that if it was sized against the 360 MB baseline sweep.

**Workaround.** Monitor free space on `<project>_looninspect-db` as a first-class alert,
at 80%, from outside the product. Keep a ballast file in the data directory so there is
something to delete when you are already wedged — verified to work:

```
$ rm /var/lib/postgresql/data/BALLAST
tmpfs   96.0M   72.0M   24.0M  75%
$ psql … -tAc "SELECT 'connections work again'"
connections work again
```

**Footprint to size against.** A fresh install after migrations is **48.6 MB** of data
directory (17 MB of it pre-allocated WAL); `pg_database_size('looninspect')` is 10.6 MB
of that. Initdb plus every migration then on `main` completed on a 64 MB filesystem with 13.7 MB to
spare — so 64 MB installs and nothing more.

## 4. Docker never restarts the container for failing its healthcheck

**The limit.** `/api/health` genuinely depends on the database (it opens a pooled
connection and runs `SELECT 1`), the `HEALTHCHECK` calls it every 30s, and three
failures flip the container to `unhealthy`. Nothing acts on that. `restart:
unless-stopped` reacts to the *process* exiting, and a process serving 503s has not
exited.

**Measured**, with the database container stopped:

```
{"status":"unavailable","reason":"database"}   HTTP 503

2026-09-01 10:42:49 exit=0
2026-09-01 10:43:19 exit=1
2026-09-01 10:43:49 exit=1
2026-09-01 10:44:20 exit=1

loonrb-app-1 :: Up 5 minutes (unhealthy)
```

**Where it bites.** Any single-host compose deployment — which is every deployment this
repository ships for. Under ECS or Kubernetes the orchestrator replaces the task and
this does not apply.

**Workaround.** Alert on `GET /api/health` returning 503 from your own monitoring, not
on container status. It needs no credentials and leaks nothing: the body names the
failure class and nothing else, deliberately.

## 5. A wrong `ENCRYPTION_KEY` is not detected until something reads a credential

**The limit.** Startup validates that `ENCRYPTION_KEY` is a well-formed Fernet key. It
does not — and cannot cheaply — check that it is *this database's* key.

**Measured**, restoring a database beside a valid but different key:

```
loonrb2-app-1 :: Up 6 seconds (healthy)
{"status":"ok"}  <- HTTP 200
login HTTP 200
GET /api/mdm/connections -> HTTP 503
  {"detail": "Stored credentials cannot be read: the ENCRYPTION_KEY in the environment
   is not the one this database was written under. Restore the original key
   (docs/operations.md §1), or re-enter each connection's and destination's secret
   (KNOWN_ISSUES.md §5)."}
log: the same sentence, once per process, no traceback
```

Healthy, signed in, and every MDM connection and destination permanently unreadable —
because account passwords are Argon2id hashes, which survive a lost key, while
credentials are Fernet ciphertext, which does not. Until 2026-09-10 (#374) this reached
the operator as a bare `500` and a traceback per request; it is a sentence now — the
Connections and Destinations pages show it — but it is still not detected until
something reads a credential, which is the limit this entry records.

**That sentence has a second cause since #480, and the key is fine in it.** Stored values
now begin with the key id that wrote them (`k1:`), and an image older than that change
cannot read one — it reports it as this same wrong-key sentence. So a rollback past #480
produces the whole failure above on an instance whose `ENCRYPTION_KEY` was never wrong.
Measured, with the older image against a database this build wrote, in
[docs/operations.md §5](docs/operations.md); the fix there is to go forward, and
re-entering secrets is the one thing not to do.

**Where it bites.** Every restore, at every fleet size. It is the single most likely way
to lose a LoonInspect instance: back up the database, not the key.

**Workaround.** Back up `.env` with the dump, in your secret store rather than beside
it, and verify the pair with the one-liner in
[docs/operations.md §1](docs/operations.md). The key can be rotated without re-entering
anything (#144, [docs/operations.md §1](docs/operations.md)): the old key goes in
`ENCRYPTION_KEY_PREVIOUS` beside the new one, startup rewrites every stored value, and one
log line says when the old key can go.

## 6. The downgrade path is manual, order-dependent, and undocumented in the product

**The limit.** Every migration carries a real `downgrade()`, and nothing ever calls one:
`init_db()` only runs `upgrade head`. A rollback therefore has to be issued by hand
**while the newer image is still running**, because the older image does not contain the
scripts that undo the newer revisions. Swap the image back first — the obvious order —
and it crash-loops: Alembic finds a `version_num` no script in the image knows and
refuses to plan.

**Measured:**

```
loonrb2-app-1 :: Restarting (3) 4 seconds ago
Can't locate revision identified by 'aaaa0000ffff'
```

That phrase is 11,431 characters into a single-line JSON log entry, which is the actual
difficulty — the failure is loud and completely undiagnosable at a glance.

**Where it bites.** Any rollback attempted by reverting the checkout without first
reverting the data.

**Workaround.** Take the dump *before* the upgrade; roll back by running
`alembic downgrade` from the newer image and *then* swapping it, or by restoring the
dump. Full procedure — including the grep that finds the phrase in that log line, and
why `UPDATE alembic_version` is the wrong answer — in
[docs/operations.md §5](docs/operations.md).

**What retires it.** `v1.1.0`. Its migrations record the oldest release that can read the schema
they leave, CI keeps that stamp truthful ([docs/BRANCHING.md §1.1](docs/BRANCHING.md)), and an
image that finds a revision it does not carry reads it: at or above the stamp, the image starts
without migrating; below it, the image refuses with a sentence naming both releases
([docs/troubleshooting.md](docs/troubleshooting.md) §4). So from `v1.1.0` on, one step back is an
image swap with no downgrade. What remains here is a step back to the `v1.0.0` image, which predates
the stamp and crash-loops as above.

*An interrupted upgrade is **not** in this list, and was tested rather than assumed:
Alembic runs the whole upgrade in one transaction and Postgres has transactional DDL, so
killing a migration mid-flight leaves zero tables and no `alembic_version`, and the
container's own restart completes it. Transcript in docs/operations.md §4.*

---

## 7. The Overview's patch-laggards tile scans the whole title list on every view

**The limit.** The tile (#110) ranks the top five Jamf Patch titles by devices behind. It
does so from one `GET /api/jamf-patch/titles?pageSize=5000` call, and each title's device
counts on that endpoint are read-time joins through `app_catalog_title_matches` and
`installed_apps` — the cache-don't-calculate rule, broken on purpose in one scoped place.
Founder-ruled as a blessed exception, on three conditions the tile keeps: it is below the
fold, it is lazy (nothing is requested until it scrolls into view, so first paint owes it
nothing), and its expiry is named here.

**Where it bites.** Not at launch scale: a tenant with tens of matched titles and hundreds
of devices answers in well under a second. It is wrong at the 40,000-device design target,
where the joins behind the counts grow with the fleet and every Overview visit that scrolls
would run them.

**The replacement.** A stored per-title rollup — devices matched, on latest, behind — written
once per sweep and read by the endpoint, replacing the scan. It is what the tile is designed
to read when any tenant approaches the design target; the rows it would need already exist
per app on `installed_apps`, so it is a materialisation, not a redesign.

## 8. A census's departure emission is one transaction, however many Macs departed

**The limit.** The Mac emission pass writes one `event_outbox` row per departing Mac, and
every one of them lands in the census's single transaction — #179's rule that an event and
the departure row it describes commit together or neither does. Nothing caps the rows per
transaction: `_open_macs` takes every open tail the connection has, with no `LIMIT`, so a
Jamf Pro purge or a connection re-pointed at a smaller instance sizes the pass at the fleet.

**Measured**, 2026-09-17, and not on the stack at the top of this file: one
`emit_mac_removals` over 40,000 Macs whose seven-day tails had all run out, inside one
transaction, against `loon-test-db` — a throwaway `postgres:17-alpine`, PostgreSQL 17.11 on
Apple silicon. The rig is
`backend/tests/test_departure_db.py::test_one_emission_pass_over_forty_thousand_macs_is_measured`,
gated on `RUN_SCALE_TESTS=1`, so these are re-runnable rather than quoted. Both columns were
taken on #524's branch off `main` at `7dd800b`: the left one with the rig in and the emitters
still writing a row at a time (`acf4b99`), the right one after the change (`7a9561b`).

| what one pass costs at 40,000 | per row | in bulk |
| --- | --- | --- |
| duration, inside one transaction | **~12 s** (11.6–12.9, six runs) | **~4 s** (3.6–4.3, seven runs) |
| `INSERT INTO event_outbox` statements | 40,000 — one per Mac | **40** — one per 1,000-Mac batch |
| rows written | 40,000 | 40,000 |
| `payload` bytes, summed `pg_column_size` | 20.3 MB (508 a row) | 20.3 MB (508 a row) |
| `pg_locks` rows held at the peak | 32 | 32 |

The durations are a shared laptop's and the ratio is the durable part of them: both columns
threw the odd run at three to nine times their own median (36.9 s per row, 28.3 s in bulk)
while other containers worked, and the statement counts never moved a digit.

**This is fine, and four seconds is the number it is fine to.** The bytes were never the
question and the locks are not either: 30 of those 32 are relation locks — the four tables
the pass touches (`event_outbox`, `subject_departures`, `devices`, and `tenants` for the
tenant foreign key), their indexes, and the outbox's id sequence — and the other two are the
transaction id and the virtual xid. Row locks live on the tuples, not in `pg_locks`, so
40,000 rows hold exactly what one row holds, and nothing waits on this pass unless it wants
DDL on those tables. What cost was round trips — one per Mac, now one per 1,000-Mac batch
(#524, ruled 2026-09-17).

**Where it bites.** Nowhere a census can reach on its own: the breaker refuses to depart
anybody when a clean census names fewer than half the present population, so one day's
departures are under half the fleet, and 40,000 of them means a tenant of 80,000 Macs —
twice the design target. At the design target a day's pass is under 20,000 and costs about
half the table. The case that carries more than one day is a week of skipped or refused
censuses followed by a clean one, which closes every cohort whose tail ran out meanwhile.

## 9. Tenant corpus updates retain growing evidence and need production validation (#621)

The default-off v2 preview now supports tenant-selected intelligence, historical evidence,
rollback pairs and manual cleanup. Current and previous selected releases stay protected;
additional acquisitions may be retired after 30 days. There is no automatic cleanup, and
turning the feature off does not delete data. Production activation remains pending.

The [synthetic scale record](docs/vulnerability-scale-validation.md) measures reassessment,
rollback and cleanup at 100–10,000 devices with 100 apps each and a 10,000-build corpus.
At 10,000 devices (one million installs), measured selections/rollback took 49–58 seconds
and three transitions retained about 500 MB of assessment JSON alone. These are local
samples, not production capacity guarantees.
A later 1,000-device run took 144 seconds on first selection, 141 seconds of which were
in the installed-app bulk copy; subsequent transitions took about five seconds. A later
run with explicit planner-statistics refresh took four seconds, but cache/table state
also changed, so the cause is not isolated. A later execution-plan investigation found
repeated tenant-index bitmap scans. Replacing the tenant-only installed-app index with
`(tenant_id, device_id)` reduced fresh 1,000-device selections from 24.9/39.0 seconds to
5.3/6.0 seconds in local samples. The exact 144-second case remains unproven. The index
migration blocks writes during its build and needs an upgrade maintenance window and
space for both indexes during replacement; it runs even when the preview is off.
A fresh million-install diagnostic run with the replacement still took 65–83 seconds
per transition. Other planner estimates remain poor; this is not a general latency fix.
Concurrent ingest, HTTP readers, re-emission and posture capture now have deterministic
correctness regressions; concurrent latency, larger corpus diversity, long ID arrays,
WAL and backup duration remain unmeasured at scale. Assessment holds a tenant lock
until its transaction commits, so a long update can delay another writer for that tenant.

Corpus cleanup preserves historical assertions: the 30-day policy does **not** bound
history storage. A new selected release records provenance even when its answers did not
change. Size evidence separately from retained corpus bytes, including indexes and backups;
do not infer fleet data expiry from payment expiry or corpus retention.

## 10. The macOS app runs only while it is open, and ships no `pg_dump`

**The limit.** `LoonInspect.app` ([docs/macos-app.md](docs/macos-app.md)) is the container's
backend, frontend and PostgreSQL as child processes of a window. Quit it and the scheduler,
the nightly sweep, the daily update check, webhook ingestion and SIEM delivery stop with it; close the lid and they
pause until the Mac wakes (the shell asks macOS not to nap it, and sleep still wins). Nothing
catches up a missed sweep except the next scheduled one. The container has none of this,
because nothing closes it. In the app the update check asks only on the days it is open, and
nothing wakes it to check: an app seldom opened learns of a release late. Taking a release is by
hand in a build without LoonSec's update key, which is 1.5.1 and every build before it:
the notice and Settings › Support › Updates print the app's steps and link the release's disk
image. A build that carries the key installs a release when a person chooses LoonInspect › Check
for Updates…, and never on its own ([docs/macos-app.md](docs/macos-app.md#updates)).

**Backups.** The bundle carries `initdb`, `pg_ctl` and `postgres`, and no `pg_dump`, `psql`
or `pg_isready` (the upstream build ships none), so [docs/operations.md](docs/operations.md)
§2 cannot be run against it, nor can the dump the container's update steps begin with. The
backup that exists, and the one the app's update steps name, is a copy of
`~/Library/Application Support/LoonInspect/pgdata` taken **while the app is quit**, together
with the `ENCRYPTION_KEY` item from the login keychain, without which the credentials in that
copy are unreadable (§5 applies to the app exactly as to the container). `pgdata` is marked
excluded from Time Machine by the app itself, because a Time Machine copy of a running cluster
is not a consistent database; the rest of the support directory (the logs, the audit log under
`data/`) is backed up as usual.

**Logs.** `shell.log`, `backend.log`, `postgres.log` and `initdb.log` are rotated once, at
launch, when one passes 20 MB (`<name>.1` replaces the one before). A session that runs for
weeks without a relaunch grows them without bound, as the container grows its stdout without
Docker's log driver.

**Where it bites.** One operator, one Mac, a Jamf Pro instance looked at from a laptop. It is
not a server: a fleet whose events must reach a SIEM every night runs the container.

**Workaround.** Leave it open on a Mac that does not sleep, or run the container. Quit before
a backup and copy `pgdata` by hand.

**What retires it.** A login-item or LaunchAgent mode (`SMAppService`), which reopens what
**Quit** means; `pg_dump` in the bundle, from EnterpriseDB's client binaries, with a Back Up
command in the app menu; log rotation while running. None is built.

## 11. A regex filter's pattern is refused by a count, and the count is a model

**The limit.** The devices list's *OS version matches regex* and a device filter's EA regex
rules hand the caller's pattern to Postgres, which compiles it before it matches anything. The
five-second statement limit does not bound the memory a compile takes: `((.?){40}){40}` took
145 MB in one backend inside the limit, sixteen requests at once took a 768 MiB Postgres down
repeatedly, and each connection keeps up to 32 compiled patterns. So `app/core/regex_cost.py`
counts a pattern from its text and refuses one over 8,192 before Postgres sees it
([docs/troubleshooting.md](docs/troubleshooting.md) §41, step 4). Measured 2026-12-09 on
Postgres 17.12 capped at 768 MiB, on `main` at `935e4c9` with the count added: 329 patterns
from 166 hostile shapes, each grown to the largest the count accepts and compiled on a fresh
connection, with and without case folding. The costliest took 2.6 MB and 7.1 ms to compile and
left 292 kB in its connection; the slowest to match took 0.11 ms a row. Sixteen requests in
flight for 45 s, each with a different pattern at the limit, were all answered (some 9,000 of
them) and raised the database's memory by about 165 MiB over the same flood with every pattern
refused.

**What the count does not do.**

- It is a model of Postgres's compiler, not the compiler. It refuses some patterns that would
  have been harmless (`(\ya?){8}` compiles in 0.4 MB), and a pattern it misjudges the other way
  is not ruled out: each one found was found by measuring. So patterns also compile one at a
  time in each app process. With the count switched off, sixteen requests in flight with
  `((.?){40}){40}` raised the database's memory by about 180 MiB with nothing killed, and
  `/api/health` answered throughout, the slowest in under a second. A second app container
  against the same database compiles alongside the first.
- A connection keeps what it compiled. At 292 kB each that is 9 MB for a connection's 32
  patterns and 140 MB for the pool's 15 connections (arithmetic); the 165 MiB above is that
  flood measured. A search of some 2,000 more accepted patterns, generated at random and then
  bred from the costliest, found none that kept more than 320 kB (`([\w\W]{255})+`, which
  counts 1,024). Thirty-two of the costliest it found kept 8.3 MB in one connection, and
  on 15 connections at once raised the database's memory by about 150 MiB with nothing killed.
- It bounds memory, not matching time. An EA regex rule is matched for every row, in every
  statement that reads the filter, each under the five-second limit. A device export filtered
  by an EA regex reads the filter twice, and a limit reached in the second pass ends the
  download early where the list answers 408. At 0.11 ms a row that is a fleet of some 45,000
  Macs and the slowest accepted pattern (arithmetic). The OS version pattern is matched once a
  request, over the distinct versions reported, and has no such second pass.

**What retires it.** A memory limit on regex compilation in Postgres, which has none short of
its fixed 160 MB allowance; or matching EA values once a request, as the OS version is.

## 12. The Ask page keeps no list of past questions

**The limit.** A question asked of the agent (#1169) and its answer are stored for 30 days,
and only the person who asked can read them. The **Ask** page shows one run at a time: the
one whose address is open (`/ask/<run id>`), and, on the empty page, the last question asked
from this browser. For that it keeps one thing in the browser's local storage, the id of
that run, under the account and the organization it was asked in. No page and no API route
lists a person's runs.

**Where it bites.** Someone who asked from another browser, who cleared this browser's site
data, or who asked a second question without keeping the first one's address cannot open the
earlier answer again, though it stays stored until its 30 days are up. An administrator reads
in the audit file that a question was asked, when, and how it ended (`agent.run.started`,
`agent.run.ended`), never the question or the answer.

**What retires it.** A route that lists the caller's own runs, and a list on the page that
reads it.

## Checked, and not an issue

Recorded because "we looked" is worth more on an inspection day than silence, and
because each of these was believed to be a defect at some point in this repository's
history.

- **A large inventory update keeps its alert and finding rows.** The database tests
  verify that the latch writer records 4,200 new app identities for a previously ingested
  Mac and the finding writer records 5,000 carrier/finding pairs. Both writers use pages
  of 1,000 rows within the device transaction.
- **The application does not report healthy while its database is unreachable.** It did
  once; `/api/health` now opens a real pooled connection with a 3-second bound and
  returns 503 with `{"status":"unavailable","reason":"database"}`. Verified by stopping
  the database container. What is still true is §4 — nothing restarts it.
- **Ownership and row-level security survive a `pg_dump`/`psql` round trip.** After a
  restore into a fresh volume, all 34 tables are owned by `looninspect_app`, 30 carry
  RLS both enabled and `FORCE`d, and 30 policies are present — the same counts as
  before the dump.
- **`pg_dump` does not leak credentials.** MDM credentials, webhook secrets, license
  keys and destination auth secrets appear in a dump as Fernet tokens. Verified by
  planting known strings through the API and grepping the dump for them: zero matches,
  and pinned against future columns by `backend/tests/test_backup_secrecy_db.py`.
- **`POSTGRES_APP_PASSWORD` is not part of a `pg_dump` restore.** A dump carries no role
  passwords and a fresh volume re-runs `initdb` from the current `.env`, so a restore
  into a stack with a *different* app password works. Verified. `ENCRYPTION_KEY` is the
  one whose loss is unrecoverable (§5).
