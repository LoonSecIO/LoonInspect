# Which two Macs need attention first?

A ten-minute walkthrough for Mac administrators. **Synthetic, read-only preview.** The team at
North Pier Studio sees an older app return alongside an OS update. Can they find the other affected Mac,
decide what to fix first and give the help desk the right list?

## Prepare once, replay offline

1. From a checkout with Python 3.12 and `uv`, use **only a disposable test database**. The fixtures
   replace test settings, inventory and library rows. Follow the [PostgreSQL recipe](../backend/tests/conftest.py)
   at the top of that file, using the restricted application role. Set its step 3 environment variables
   in the test shell, keeping `ENCRYPTION_KEY` stable for reruns. No real MDM or AI credentials are needed.
2. In `backend/`, run the test below. Require **1 passed**. A skip means the database test did not run.
   Open the printed `replay.html` path locally. Copy it and `affected.csv` together out of pytest's temporary
   directory before presenting. **Next** advances, **Restart** repeats, and printing makes a handout.

```sh
uv run --frozen pytest -qs tests/test_addigy_sweep_db.py::test_addigy_rehearsal
```

The [scenario](../backend/tests/fixtures/addigy/rehearsal.json) extends sanitized Addigy replies with
three invented Macs. A fourth Mac on Jamf carries the same exposed build. Test transports supply Addigy,
a fictional vulnerability library and a scripted model response. The real API handles sign-in, testing a
saved connection, four sweeps, history, Explain evidence selection, matching, ranking, filtering and export.
The seven screens summarize those responses for offline use. They are a test artifact. **Only the CSV**
is a product export. All findings and Known Exploited Vulnerabilities (KEV) flags here are invented. The fixture enables the preview in its own process and leaves deployment defaults alone.

## Presenter script and readiness checks

Start by saying that this is a simulated run of the opt-in preview. Use the numbered replay pages in order.
The control names below also identify where to check each result in a separate authorized test deployment.

| Time | Show | Say and verify |
| --- | --- | --- |
| 0:00–1:00 | 1 · Settings › Connections › Test connection, then Sync now | “First we check whose Macs these are.” Confirm the organization ID. The Studio Macs policy contains three managed Macs. A successful token check alone only identifies the organization. |
| 1:00–2:00 | 2 · Devices, filtered to Addigy preview test (synthetic) | “Inventory gives us a starting point.” Point to Edit-Pro, Lobby-Mini and Studio-Air. The next sweep sees the same three IDs and records no changes. |
| 2:00–3:30 | 3 · Changes and Studio-Air’s History | “The OS advanced while Harbor Capture went backwards.” Show macOS 27.2 → 27.2.1, Capture 4.8.0 → 4.7.0 and findings 1 → 2. The timestamp tells us when Addigy observed the state. |
| 3:30–5:00 | 4 · Explain this on the OS change | “The model saw two OS versions and a related application change.” Explain that the reply is scripted. The hostname, serial, agent ID and app name stayed out of this request. Nothing proves the OS update caused the rollback. |
| 5:00–6:30 | 5 · Vulnerabilities › Current findings › By build | “Who else has this build?” Keep the Addigy filter, choose KEV and follow the 4.7.0 device count. Check the connection on Devices. Reapply the Addigy filter if the link dropped it. Expect only Studio-Air and Edit-Pro. |
| 6:30–8:00 | 6 · By app, all findings | “Dock Notes affects three installs, but Harbor Capture’s two carry the simulated known-exploitation flag.” Clear the KEV restriction, keep the device filter, and show the order. One finding on two Macs counts twice. Prioritize Capture. |
| 8:00–10:00 | 7 · Devices › Export CSV | “Give the help desk the two-Mac list for Capture 4.7.0.” On Devices, recheck the Addigy connection and the selected 4.7.0 build before exporting. Stop if more than two Macs appear. Open the CSV and verify both rows, connection and blank Jamf IDs. After a simulated update outside LoonInspect, the next sweep leaves only Edit-Pro on 4.7.0. Assign that follow-up. |

**Share safely.** The CSV is an inventory list with per-Mac counts. Include the selected app, build,
connection and observation time in the accompanying ticket. Real exports contain serial numbers and
UDIDs. Use an authorized audience. Evidence reports and patch-plan PDFs depend on Jamf and cannot
substitute for this Addigy export. LoonInspect does not apply the update.

## Before calling the preview live-validated

Record the commit, date, test organization aliases and evidence for each check. Keep real identifiers,
tokens and script output out of the public repository. Leave live checks open until witnessed.

- [ ] **Connect.** In a container test deployment, opt in via [the preview guide](addigy-preview.md).
  Verify minimum read permissions with only View Devices and View Custom Facts. Compare organization
  IDs and scope with the console, including a second organization and parent token before multi-org use.
- [ ] **Baseline.** Compare pages, agent IDs, serials, policy membership, custom facts, profile identifiers,
  apps and audit times with Addigy. Check that a later identical sweep creates no duplicate histories.
- [ ] **Changes.** Verify an independently observed app change and an omitted section. Check a denied
  app read retains earlier apps and the last successful collection time. Use the synthetic suite below
  for 401, 403 and 429 responses, foreign rows and paging churn. Do not induce real throttling.
- [ ] **Explain.** With consent and an approved provider, compare the real answer and its disclosed facts
  with the selected device and observation window. If unavailable, show the recorded facts alone.
- [ ] **Findings.** Check the loaded corpus date, coverage, build and affected Macs against the Addigy
  inventory. A build outside the corpus has no verdict. Stop if switching views widens the scope.
- [ ] **Prioritize.** Confirm the order, the proposed update and its evidence with the administrator.
  Verify the next sweep reflects any independently completed remediation.
- [ ] **Export.** Open the actual downloaded CSV and compare the device list, counts and identifiers.
  Check a Jamf control beside it and verify Jamf still exports its ID.
- [ ] **Boundaries.** Follow [§§5–7](addigy-preview.md#5-beside-the-jamf-connector) to compare profile,
  event and refresh coverage. For an existing command only, link action ID, device, timestamps, output
  and exit status in Addigy. Missing output stays unknown. Never execute a command for history.
  Disable with `ADDIGY_PREVIEW=false` and restart. Confirm reads stop and retained data remains.

For simulated failures and connector regressions, use the same disposable database and environment.

```sh
uv run --frozen pytest -q tests/test_addigy.py tests/test_addigy_sweep_db.py
```
