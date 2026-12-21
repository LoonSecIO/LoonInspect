# Automatic device summaries · 1.9.0 validation

Use this record for [#1241](https://github.com/LoonSecIO/LoonInspect/issues/1241).
Run the database checks against a disposable PostgreSQL instance with the test
role described in [the test setup](../backend/tests/conftest.py). Keep the
application role subject to tenant isolation. Never point these tests at a live
inventory or copy credentials into this record.

## Reproduce the queue checks

From `backend/`, with the test database URL and encryption key configured, run

```sh
uv run --frozen pytest -q tests/test_automatic_replay.py
RUN_DB_TESTS=1 RUN_AUTOMATIC_500=1 uv run --frozen pytest -q \
  tests/test_automatic_replay_db.py tests/test_summary_dispatch_db.py tests/test_summary_reuse_db.py
```

The pure tests check 500 distinct prompts and a person's place in a busy queue.
The database tests use the real collector, worker, work leases and outbox with
two simulated model endpoints. The normal database run uses eight changes and
restarts halfway. Set `RUN_AUTOMATIC_500=1` for the release run. Confirm that
the database tests ran and record the build, cohort size and test output.

| Exercise | Required result |
| --- | --- |
| One endpoint refuses a connection | The other eligible private service processes queued changes during the retry interval. The failed job keeps its original route. |
| Restart after 250 committed answers | Reopen the tenant session, recreate the transport and resubmit all 500 observations. The first 250 answers require zero further model calls. |
| Replay after completion | The original 500 changes have 500 distinct receipts and exactly one summary event per source in the outbox. Another pass adds no calls or summaries. |
| Cancel after dispatch | A worker can lose an answer before committing it. A repeated call stays on the same service and yields one committed event. |
| No eligible service | Waiting consumes no attempts. Work resumes before the original deadline or expires with a reason. No call reaches a hosted destination. |
| Duplicate evidence | Within one tenant, identical changes can share a computation. Each Mac keeps its own history. Another tenant cannot use that answer. |

The test clock advances through retry and expiry. The Apple pacing delay is
disabled for the stub. These checks do not measure throughput, external SIEM
delivery, model quality or recovery from a machine power loss.

## Record the hardware comparison before tagging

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
3. Stop one service, then both. Restore one before expiry. Record the visible
   reason and next step, the original deadline and the service and model on
   the result. Verify manual choices did not change.
4. In a separate trial, leave no eligible private service through expiry with
   a hosted card configured. Check service-side request counts and AI Activity.
   Require zero hosted calls, a visible expiry reason and access to local facts.

| Run | Useful answers by 1 h | Missed deadlines | Errors | Time to finish | Human wait | Hosted calls |
| --- | --- | --- | --- | --- | --- | --- |
| Fixed, healthy | | | | | | |
| Automatic, healthy | | | | | | |
| Fixed, outage | | | | | | |
| Automatic, outage | | | | | | |

Hold the release if Automatic misses more deadlines than the corresponding
fixed run, a queued summary overtakes a person, or any Automatic call leaves
the private destinations. Keep this comparison separate from the pod and Mac
upgrade and restore records in [#1226](https://github.com/LoonSecIO/LoonInspect/issues/1226).
