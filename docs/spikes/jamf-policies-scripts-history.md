---
question: What do a live Jamf Pro tenant's policies, scripts, computer history, MDM commands and declarative-management status actually return, and which privilege gates each read?
owner: kylepazandak
opened: 2026-12-01
review-date: 2026-12-08
---

# Jamf policies, scripts, computer history and MDM commands: what a tenant returns

Opened on 2026-12-01 for [#996](https://github.com/LoonSecIO/LoonInspect/issues/996), with one read added for #1068
(which Jamf read returns a configuration profile's scope without its raw payload).

Everything known about these reads today was taken from Jamf's reference pages and never from a tenant. This file
becomes the finding once Kyle has run the capture script against a tenant.

## Entries

### 2026-12-01: the capture script is written and has not run

`backend/scripts/capture_jamf_policies_history.py` is committed on this branch with its tests
(`backend/tests/test_policies_history_capture.py`, mock tenant only). It has never contacted a tenant. Kyle runs it.

**Environment (names only).** `JAMF_URL`, `JAMF_CLIENT_ID`, `JAMF_CLIENT_SECRET` are required, the same three the mobile
capture reads. `JAMF_COMPUTER_ID` (else the first Mac listed) and `JAMF_POLICY_ID` (else the first policy listed) are
optional. Credentials are read from the environment and nowhere else; nothing written or printed carries the host,
the tenant, a token or an identifier learned from the Mac's own record.

**Command**, from the repository root:

```bash
read -rs JAMF_CLIENT_SECRET && export JAMF_CLIENT_SECRET JAMF_URL JAMF_CLIENT_ID && uv run backend/scripts/capture_jamf_policies_history.py
```

After the token call every request is a GET. Each read prints one line with its status and the privilege Jamf's reference
names for it. A 401, 403 or 404 is reported and the run continues, so re-running after removing one privilege from the
API role shows what that privilege gates: the ledger marks a read `(needed)` when it answers only after its privilege was
ticked and `(gated)` when it stops answering once unticked (#996 point 7). Read every written file before committing
any of it; the fixtures directory is public.

**Privileges to add to the API role for the trip**, as Jamf's developer reference names them (the Classic ones come from
its "Classic API minimum required privileges and endpoint mapping" page; no Classic reference page states one itself):

| Privilege | Reads it is named for |
| --- | --- |
| Read Computers | computer list and detail, `/JSSResource/computerhistory/...`, `/api/v1/ddm/{clientManagementId}/status-items` (the reference lists Read Mobile Devices there too) |
| Read Policies | `/JSSResource/policies`, `/JSSResource/policies/id/{id}` |
| Read Scripts | `/api/v1/scripts`, `/api/v1/scripts/{id}`, `/api/v1/scripts/{id}/history` |
| View MDM command information in Jamf Pro API | `/api/v2/mdm/commands` |
| Read macOS Configuration Profiles | `/JSSResource/osxconfigurationprofiles` and its `Scope` subset (#1068) |

**What each fixture will answer** (all under `backend/tests/fixtures/jamf/`, named `<read>_real.json`):

| Fixture | Answers |
| --- | --- |
| `classic_computer_history` and one `classic_computer_history_<subset>` per subset (General, ComputerUsageLogs, Audits, PolicyLogs, CasperRemoteLogs, ScreenSharingLogs, CasperImagingLogs, Commands, UserLocation, MacAppStoreApplications) | which subset names carry policy logs and which carry commands; the run prints both, read off the keys |
| `classic_policies`, `classic_policy` | where scope (targets, limitations, exclusions), triggers, frequency, scripts with parameters and packages sit in a policy record |
| `scripts_list`, `script_detail`, `script_history` | whether the list carries `scriptContents` or only the detail does (the run prints both answers), and the history's fields |
| `mdm_commands` | a command's fields, for one Mac, filtered by `clientManagementId` |
| `ddm_status_items` | the declarative-management status items for that Mac |
| `classic_profiles`, `classic_profile_scope` | #1068: the list, and one computer profile's scope through its `Scope` subset only |
| `policies_history_reads.txt` | per read: status, privilege named, size in bytes, list sizes (all measured before redaction), merged across runs |
| `policies_history_shapes.txt` | per read that answered: every key and its type, measured before redaction |

**Redaction fails closed.** Keys and structure are kept; every string value is replaced unless its key is on the vendor
vocabulary in the script (`_VOCABULARY`), a date under a date-named key, or a numeric id. Script bodies, parameters, log
output, payloads and a policy's run-command are replaced whatever the key is called. Tenant-chosen names become stable
pseudonyms (`Policy 1`, `Script 2`); identifiers are minted by the mobile capture's rules and swept under any key. The run
ends by listing every key whose value was replaced only because nothing allowed it: if one of those is Jamf's word and not
the tenant's, add it to `_VOCABULARY` and re-run.

**Profile payload types (#1068).** The reference names no read that returns a computer configuration profile's scope or
payload type identifiers without the raw payload. The Classic record and its General subset carry `general.payloads`, so
the script refuses to request either (a closed guard, tested): it requests only the list and the `Scope` subset, and
reports the payload types as unavailable without the raw payload, with nothing requested for them.

**What the reference could not settle, and the run has to:**

- Whether `general.managementId` in computer inventory is the `clientManagementId` the commands and DDM reads take. The
  reference never says so; the script assumes it, and a 404 or empty answer on both is the evidence it is wrong.
- Whether the `Scope` subset of a profile returns scope only. The subset page defines no response; the script's own
  fixtures are the answer, and a payload under it is replaced before writing (the run's `redacted:` line counts it).
- What `/api/v1/scripts/{id}/history` takes: the reference calls its path parameter "id of script history record". The
  script passes the script id, per the issue; a 404 means the parameter is something else.
- What the deprecated Classic `/computers/id/{id}/subset/ConfigurationProfiles` returns: the reference does not say, and
  it was not requested because no path was to be guessed.
- Which subsets the reference lists but never maps to a response section: `PolicyLogs` and `Commands` are matched by name.

**What this script cannot capture.** The `ComputerPolicyFinished` webhook: its payload and how many arrive per Mac per day
on a real fleet (#996 point 6). That needs a webhook registered on the tenant and left running to receive and count
deliveries; it is a separate trip and still owed. Also not captured: anything on a fleet bigger than the tenant Kyle runs
this against, so the per-day volume is an unknown, not a zero.
