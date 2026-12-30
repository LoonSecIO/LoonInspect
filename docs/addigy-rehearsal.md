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

Use **Next** in the offline replay. Open by saying that this is a simulated run of the opt-in preview.
The times below are presentation time. The replay condenses four sweeps over five hours.

| Time | Replay page | Say and verify |
| --- | --- | --- |
| 0:00–1:00 | 1 · Connection | “Whose Macs are these?” The token identifies North Pier Studio. Only the first sweep confirms the reads work. The Studio Macs policy has three managed Macs. |
| 1:00–2:00 | 2 · Baseline | “Can we repeat that inventory?” Point to Edit-Pro, Lobby-Mini and Studio-Air. The second sweep sees the same three device IDs and records no changes. |
| 2:00–3:30 | 3 · Studio-Air | “The OS advanced while Harbor Capture went backwards.” Show macOS 27.2 → 27.2.1, Capture 4.8.0 → 4.7.0 and findings 1 → 2. The simulated observation was December 25 at 01:00 UTC. |
| 3:30–5:00 | 4 · Explain | “The model saw two OS versions and a related app change.” The reply is scripted. The hostname, serial, agent ID and app name stayed out of this request. Nothing proves the OS update caused the rollback. |
| 5:00–6:30 | 5 · Affected Macs | “Who else has this build?” Check Harbor Capture.app 4.7.0 and the fictional finding. Only Studio-Air and Edit-Pro are in scope. The Jamf Mac has the same build. |
| 6:30–8:00 | 6 · Priority | “Dock Notes affects three installs, but Harbor Capture’s two carry the simulated known-exploitation flag.” One finding on two Macs counts twice. Prioritize Capture. |
| 8:00–10:00 | 7 · Export and follow-up | “Give the help desk the two-Mac list for Capture 4.7.0.” Open the original CSV. Verify both names, the Addigy connection and blank Jamf IDs. After a simulated external update the fourth sweep leaves only Edit-Pro on 4.7.0. Assign that follow-up. |

## Check the same seven steps in the product

The test does not populate a running installation. For a separate, authorized check, use an active
[saved Addigy preview connection](addigy-preview.md#1-turn-it-on-and-off) and an administrator account
with connection editing, sync, device, application and vulnerability access. Check that OS and application
changes are tracked, **Current findings** is available and a corpus has assessed the builds. For a model
answer, use an approved provider with AI features, inference consent and Explain enabled. Allow time for
each sweep to finish. Substitute the test site's own connection, apps, changes, dates and expected Macs
for the examples below. Use the offline replay for any evidence the site lacks.

1. **Connect.** In **Settings › Connections**, choose **Edit** on the saved Addigy row, then
   **Test connection**. Compare the organization ID with Addigy. Choose **Cancel** to leave the
   credentials unchanged, then **Sync now** on that row. Check policy membership in **Devices › Groups**.
2. **Baseline.** Go to **Devices › Applications › Installed Apps**. Open **Edit device filter**,
   select **Addigy preview test (synthetic)** under **Connection** and press **Apply device filter**.
   Note the number shown as **connection N** under **Device scope**. This is a local identifier,
   separate from Addigy's organization ID. Click the **Devices** count next to **Dock Notes.app**,
   an app on all three Macs. Clear the **Running Dock Notes.app** chip to see the whole connection.
   Confirm **connection N** and the three names. Keep this list open. In another tab, repeat
   **Sync now** with unchanged inventory, then refresh the list. Check **Recent changes** on
   the Macs for unexpected entries.
3. **Detect.** After a known inventory change and another **Sync now**, refresh the filtered list
   and open **Studio-Air**. In **History**, compare **Observed** times, OS versions and open findings.
   Find the app version change in **Recent changes**. Its **Collected** time is when LoonInspect
   recorded it. Hover over that time for the Mac's report time.
4. **Explain.** On the OS version row in **Recent changes**, use the **Explain this** question
   mark beside the time. Compare **Model summary** with **Verified facts**. If the control says
   **What is this?** or the model returns no summary, show facts alone.
5. **Identify.** In **Posture › Vulnerabilities › Current findings**, open **All Macs** (or
   **Device filter applied**), select the same **Connection** and press **Apply device filter**.
   Choose **By build** and **On CISA KEV**. Read the 4.7.0 count without following its link.
   Leave this tab open. In another tab, repeat step 2 through **Apply device filter** on
   **Installed Apps**.
   Open the **Harbor Capture.app** name and choose **→ Devices** on its **4.7.0** row.
   Verify **connection N**, **Running Harbor Capture.app 4.7.0**, Studio-Air and Edit-Pro.
   This route carries both the connection and the selected build to Devices.
6. **Prioritize.** Return to the findings tab. Press **On CISA KEV** again to clear it, keeping
   **Device filter applied**. Switch to **By app**. Compare the two exposed Capture installs
   with Dock Notes' three and confirm the order.
7. **Export.** Return to the **→ Devices** list from step 5, or repeat its **Installed Apps** route.
   Before pressing **Export CSV (2 devices)**, verify the same connection number, 4.7.0 chip and
   exactly the two expected names. Stop on any mismatch. Check the downloaded **Hostname**,
   **Connection** and **Jamf ID** columns. After an approved external update and the next
   **Sync now**, reload the same filtered list to identify who still needs the update.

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
