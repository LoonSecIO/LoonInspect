# The Addigy preview

Status: **preview, off by default** (#1228) · Read-only · macOS only · Verified against one Mac in one
test organization on 2026-12-24, so nothing here claims parity with Jamf

An Addigy connection reads the Macs of one Addigy organization into the same inventory, change log and
events as a Jamf Mac. This page says how to turn it on, what is read, what is not, and what is still open.

[Rehearse an investigation in ten minutes](addigy-rehearsal.md) using synthetic inventory, a simulated AI reply
and a real filtered CSV export. The replay works without an Addigy account.

## 1. Turn it on, and off

1. Set `ADDIGY_PREVIEW=true` in the server's environment and restart it.
2. In Addigy, open **Account › Integrations** and create an API token with **View Devices** and
   **View Custom Facts**, and no permission that creates, edits or deletes. The policy list needs no
   permission of its own: Addigy names none for it, and answered it for a token without one.
3. On **Settings › Connections**, add a connection, choose **Addigy**, and paste the token. **Test
   connection** shows which organization the token belongs to and fills in the Organization ID.
4. Save, then **Sync now**. A daily sweep is created with the connection; its schedule is under
   Collections.

Three ways to stop, from the lightest:

| To stop | Do | What is kept |
| --- | --- | --- |
| One connection | Set it inactive (`PATCH /api/mdm/connections/<id>` with `{"isActive": false}`) | Everything collected |
| Every Addigy read on this server | `ADDIGY_PREVIEW=false` and restart | Everything collected; the connection says why it is not contacted, and can still be deleted |
| One connection, for good | **Delete** on its row | Nothing: its Macs, apps and history go with it |

Deleting the token in Addigy also ends access at once.

## 2. One connection is one organization

- The token's own organization is asked for before anything else in every sweep. When it is not the one the
  connection names, the sweep stops and nothing is read.
- Child organizations are never asked for: Addigy adds them only when a request carries `multitenancy`, and
  LoonInspect sends no query parameter at all.
- Every device, policy and app row names its organization. A row that names another is not recorded, and the
  run's log says how many there were.
- An existing connection cannot be pointed at another organization or another MDM. Add a connection for each.

Separation has been tested with stand-in replies, not with a second real organization, so a parent account
whose token can see child organizations is **not verified**. That check comes before any support for reading
several organizations through one connection.

## 3. What is read

At most ten requests a second, one at a time, against Addigy's published limit of 1,000 in ten seconds. A
sweep makes three requests, one for every fifty devices, one for every hundred apps on each Mac, and one for each
Mac on record that the list did not name.

| Read | Addigy's route | Becomes |
| --- | --- | --- |
| Whose token this is | `GET /configuration/whoami` | the organization check |
| The facts that exist | `GET /o/{org}/facts` | custom facts as extension attributes; a fact's script is dropped |
| Policies | `POST /oa/policies/query` | groups, with members assigned by hand |
| Macs and their facts | `POST /o/{org}/devices/` | general, hardware, operating system, security, disk encryption, configuration profiles, policy membership |
| Apps, for each Mac | `POST /oa/installed-apps/mdm/query` | installed apps |

- **Identity.** A Mac is its Addigy agent ID, with its serial number and UDID as the pair that recognises it
  after a re-enrolment.
- **Time.** The inventory time is Addigy's audit time for the Mac. The app list has a clock of its own, which
  the run's log mentions when it is more than seven days behind.
- **A fact is a value only when Addigy says so.** One that answers `n/a` has no value. One that failed on the Mac, or did
  not come, keeps the value on record, and the run's log says how many did: a failed check of FileVault is not a change of
  FileVault. The same holds for a custom fact, and for all of them when the list of custom facts comes back empty.
- **A missing Mac is asked for before it is counted as gone.** Addigy pages by position, so a device deleted during a sweep
  can push another off every page. Each Mac on record that the list did not name is asked for by its agent ID first, at
  most 500 a sweep, and only Addigy's answer that it has no such device counts. One it could not answer for stays. Each sweep
  asks in a new order, so a few that always fail cannot hold back the rest. When the list is empty or names under half the
  Macs on record, nobody is asked for and nobody is counted as gone.
- **An app list that did not come is not an empty one.** Refused, failed, changed while it was read, or not
  reported yet: each Mac keeps the list it had, and nothing is recorded as removed.
- **App names** get the `.app` their bundle has on disk. Addigy says "Wireshark" where the Mac, Jamf and the
  vulnerability data say "Wireshark.app", and a build is looked up by that name.
- Devices whose model is not a Mac's are counted on the run and not recorded.

## 4. Events

An Addigy Mac's events go out like a Jamf Mac's, with two differences, ruled on 2026-12-24:

- the sourcetype's vendor is `addigy`: `loon:addigy:mac:app`, `loon:addigy:mac:app:change`;
- the device's ID is `deviceMeta.addigyAgentID`, and `deviceMeta.jamfProID` is absent.

A Jamf Mac's events are unchanged. A policy is not an agent, so an event about a policy carries its name in
`subjectLabel` and no ID. `subject.returned` for an Addigy Mac says `matchedBy: addigyAgentID`, or
`serialNumber` with no prior ID.

## 5. Beside the Jamf connector

| Task | Jamf | Addigy preview |
| --- | --- | --- |
| Full device sweep, on a schedule and on demand | yes | yes |
| Installed apps with bundle IDs | yes, with paths | yes, from MDM only, without paths |
| Patch state and vulnerability findings | yes | yes, by the same name, bundle ID and version |
| Changes, history, departures | yes | yes |
| Extension attributes | yes | custom facts; built-in facts are not offered as attributes |
| Groups | smart and static | policies, as static groups; a policy's parent is not read |
| Configuration profiles | name, UUID and identifier | identifier only |
| Security and disk encryption | yes | yes, less XProtect version, automatic login and bootstrap token escrow |
| Certificates, local accounts, available updates | yes | not read |
| User and location | yes | not read. Addigy has identity facts (email, job title, department, office) that an identity provider fills in; none was seen with a value |
| Site, purchasing | yes | Addigy has no fact for them |
| Update one Mac on demand | yes | no. Addigy can filter its device list to one agent ID, so it can be built |
| Webhooks | yes | no. Addigy documents no event for a Mac's inventory changing |
| Sweep device filter, chosen sections, attribute quarantine, recent-activity runs | yes | no |
| Patch plans, smart-group scopes | yes | no. Their steps are carried out in Jamf Pro |
| Filtered device CSV | yes | yes. The connection and UDID identify the source and Mac. Jamf ID is blank. |
| Evidence report | yes | no. See below |

**The evidence report** covers Jamf connections only. Its rules and its method describe how Jamf reports each
setting. Addigy's FileVault fact, for example, says FileVault is on for the Mac, where rule LI-0001 asks for
the boot volume's own state, and an auditor's document should not treat the two as one claim.

## 6. Tracing a script that ran

Verified once, by hand, on 2026-12-24, with a script run from Addigy's console and a token with **View System
Events** and **View Scripts**. LoonInspect does not read any of this yet, and never runs a command to find
something out.

1. `POST /system-events/search` logs the script's creation with its full text, the run being queued (action
   ID, device, time), the run finishing (action ID, status, standard error), and any later edit with the new
   text. Events appear one to three minutes late.
2. `GET /o/{org}/devices/{agent}/commands/{action}/output` answers the exit status, standard output and
   standard error for that action ID.
3. The text in force when the run was queued is the last created or updated event before it, so the version
   that ran can be shown, and an edit made afterwards does not change the stored output.

The log records when a run was requested and when it finished, not when it started. A missing output is
unknown, never a success. How long Addigy keeps these events, and how a script run by a policy appears, are
not known.

## 7. Open

- A second organization, and a token of a parent organization, have not been tried.
- The token used also had **View Scripts** and **View System Events**, for §6. The two permissions in §1 are
  what Addigy's documentation asks for these reads; a token with only those two has not been tried.
- An ID key for an Addigy policy on the wire (§4) is not ruled.
- Which built-in facts should be offered as attributes, if any, is not ruled. Neither is whether the identity facts
  become a Mac's user and department.
- Addigy names a few of Apple's own apps by their display name ("Find My") where the bundle on disk is
  `FindMy.app`, so those are not matched by name.
- An app list arrives through MDM. A Mac that Apple's push service cannot reach reports facts and an old app
  list; the run's log says so after seven days.
- The Mac app has no setting for `ADDIGY_PREVIEW`, so the preview is for the container.

When something is wrong, start at [troubleshooting §58](troubleshooting.md#58-an-addigy-connection-reads-nothing-or-its-installed-apps-stand-still).
