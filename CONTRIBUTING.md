# Contributing

LoonInspect is released and continues to evolve. Contributions are welcome,
with two things worth knowing up front.

## Open an issue first

Scope is deliberately narrow (Jamf-only at launch; the README's *What it does not do*
section is a list of decisions, not gaps). An issue conversation before a pull request saves everyone from building
something the project has already ruled out — or already designed differently. Small
fixes (typos, broken links, obvious bugs) can go straight to a PR.

Security findings go through [SECURITY.md](SECURITY.md), never a public issue.

`INSPECT-NNNN` in code comments, commit subjects and issue titles is issue #NNNN in
this tracker; the convention is in [docs/BRANCHING.md](docs/BRANCHING.md) §2.

An issue that names a condition under which it should be **closed rather than built** — a
"where this issue is weak" paragraph, a "close instead if…" line, the form's close-instead
checkbox — is a ruling for the maintainer before it is a build, whatever label it carries.
Agent sessions route such issues to a ruling first (the 2026-09-16 case: #245 was built and
then had to be judged after the fact).

## Planning releases

Use GitHub milestones for intended releases and `future` for planned but unscheduled
work. The former `v5` label was renamed to `future`; it never meant a fifth release.
Read [the release planning policy](docs/BRANCHING.md#11-release-planning-milestones-labels-and-tags)
before assigning work or cutting a tag. A milestone does not change the requirement
that every merge keep `main` releasable.

## What CI expects

Every PR must pass the same gates `main` enforces:

- **Backend** — `uv run ruff check .`, `uv run ruff format --check .` and `uv run pytest`
  (Python 3.12, `uv sync --frozen`). Database-backed tests need a real Postgres and opt in via
  `RUN_DB_TESTS=1`; the three-step local recipe (a throwaway Postgres, CI's role, the
  environment variables) is in the docstring of `backend/tests/conftest.py`, and
  `.github/workflows/ci.yml` is what it mirrors — the app must not connect as a
  superuser or the row-level-security tests prove nothing. The suite is re-runnable
  against one database: a second full run over the rows the first left behind reports
  the same counts, so a failure that appears only on the second run is a defect in the
  suite rather than a reason to recreate the database (#514). The OpenAPI document is pinned
  whole in `backend/tests/snapshots/openapi.json`, so a change to a route or a model, their
  docstrings included, fails `tests/test_openapi_snapshot.py` until the snapshot moves with it:
  regenerate it from `backend/` with `UPDATE_SNAPSHOTS=1 uv run --frozen pytest tests/test_openapi_snapshot.py`
  and read its diff, which is the change a client of the API will see.
- **Frontend** — `npx tsc -b --noEmit`, `npx eslint .`, `npm test` (vitest, node
  environment, over the pure modules; a test of effects opts into jsdom on its first line, as
  `useRunLog.test.tsx` does), `npm run build` (Node 22, `npm ci`).
  `react-hooks/set-state-in-effect` is an error, and it follows a call in an effect body
  into a function declared in the component body: every `setState` that call can reach is
  reported at the call site, including ones that run after an `await`, so making the
  loader `async` does not satisfy the rule. Load data as a promise chain the effect
  starts, with every `setState` in a `.then` / `.catch` / `.finally` callback — the shape
  in `frontend/src/features/tokens/ApiTokensPage.tsx` (#15). A read that can re-run — moved
  filters, a reload token, a language switch, since the locale dictionary carries the error
  sentence — turns `loading` back on and clears its error line **during the render that
  moved the inputs**, React's "adjusting state when a prop changes", never from the effect:
  from an effect the reset lands a render late and the previous answer paints one frame
  looking settled. That guard compares the effect's **whole** dependency array, term for
  term. A guard on a subset is a re-fetch that resets nothing, so a load that failed and
  then succeeded paints its rows under the failure line it had already earned (#479).
- **Image** — the multi-stage Docker build must complete. The runtime image copies only
  the backend application, migrations and package metadata; tests, fixtures and developer
  caches stay out of its build context. To run tests using the image's `uv`, bind-mount the
  checkout and use a separate environment as described in `backend/tests/conftest.py`.
  The tests run from that checkout, so they do not need to be packaged in the image.
  The job ends by running the browser smoke tests on the images it built
  (`python3 tests/browser/run.py --ci-images`; [tests/browser/README.md](tests/browser/README.md)), and a failing
  test fails the job. `backend/tests/test_browser_smoke_pins.py` holds their two Playwright
  pins, the npm package and the runner's base image, to one release.

Lockfiles are part of the contract: `uv.lock` and `package-lock.json` must match
their manifests (`--frozen` / `npm ci` enforce this).

## Measurement

History not recorded can never be backfilled. Every feature issue that creates or
reshapes a data area, and every pull request, answers one line:

```
posture_snapshot: <keys | none>
```

— naming the nightly posture keys ([docs/posture-snapshot.md](docs/posture-snapshot.md))
the change adds, activates, or retires. `none` is a first-class answer: it means the
question was asked and the change moves no fleet-level number worth a nightly row. A
missing line means the question was never asked.

## Pull requests

A pull request body follows
[.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md): Description, Scope,
Validation, Risk, Measurement, Checklist. GitHub fills the template into the web form
only — `gh pr create --body` bypasses it, so start from the file and pass it with
`--body-file`. Two sections are required, not optional, and the `PR body` check
([.github/workflows/pr-body.yml](.github/workflows/pr-body.yml)) fails a pull request
without them: **Validation**, with the commands actually run, where, and what was *not*
run; and **Measurement**, the line above. The checklist holds only what CI cannot see.
Three of its lines are rules of this project rather than of the template:

- A change to a measured limit updates [KNOWN_ISSUES.md](KNOWN_ISSUES.md). Every number
  there was measured, and a stale one is worse than none.
- A change to any event shape updates
  [docs/splunk-wire-vocabulary.md](docs/splunk-wire-vocabulary.md), additively only —
  §5 of that document is the clause.
- The body says whether the change was AI-assisted, and its last box is ticked by the
  human who has read the full diff — before merge, not necessarily before opening, since
  most pull requests here are opened by an agent session. That is nothing to hide; an
  unread diff is.

One more rule of this project, for changes that add a way for something to go wrong: the
failure path ships with its words and its step-through in the same pull request —
[docs/diagnosability.md](docs/diagnosability.md) is the language, and
[docs/troubleshooting.md](docs/troubleshooting.md) is where the path lands. A diagnostic
that would need the reader to open source code is a defect to file, not a line to write.

And one for the prose inside the code: a comment block or docstring longer than ten lines
opens with a line saying what the thing is — which job it belongs to, which path runs it,
which caller it serves — and the reasoning follows. This is placement, not pruning. The
history in those blocks has earned its lines; what costs a reader is a lede that never
arrives, so a grep for the fleet sweep's concurrency limit reads sixteen lines about the
patch catalog's first sync before learning it landed in the wrong job (#561, the rule's
first application). That first line is also what will tell a reader which vertical they
are in once a second one sits beside Jamf. Not retroactive: it applies to a block the
moment that block is next edited.

## Pull requests from a fork

A pull request from a fork is read like any other, with one addition: the `Outside review`
check. It names the files a maintainer reads line by line whoever wrote them. Those are the
workflows and checks, the instructions agents read, the Mac app's build and signing, images
and deployment, dependencies and their lockfiles, the frontend's build and test
configuration, database migrations, scripts, and the server (everything under
`backend/app/`). The list itself is PR-11's `paths` in
[docs/controls.yml](docs/controls.yml), and [docs/BRANCHING.md](docs/BRANCHING.md) §7 says
how it is read and where it stops.

A pull request that touches none of it passes the check without a word. One that does
shows a failed `Outside review` naming the files. That is a list of where to look, not a
finding against the change, and there is nothing for you to fix. It turns green once the
maintainer has read those files, approved that commit, and run the check again; the
approval alone does not start it. A later push needs a new approval, so it helps to say in
the description why the change needs the file, and to keep such a change in a pull request
of its own when it can stand alone.

## License

Apache-2.0. By contributing you agree your contributions are licensed under the same
terms.
