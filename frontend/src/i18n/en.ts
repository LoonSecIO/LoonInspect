import { comparisonLabels, scopeFields, type ScopeField } from "@/features/catalog/deviceScope";
import { historyEnglish } from "@/features/devices/historyCopy";
import { patchPolicyEnglish } from "@/features/patchPolicy/copy";
import { walkEnglish } from "@/features/patchPolicy/walkCopy";
import { mcpEnglish } from "@/features/mcp/copy";
import { askEnglish } from "@/features/ask/copy";
import { aiActivityEnglish } from "@/features/ai/activityCopy";
import { fleetPlanningEnglish } from "@/features/fleetCatalog/planningCopy";
import { fleetDetailEnglish } from "@/features/fleetCatalog/detailCopy";
import type { UpdateReason } from "@/features/system/api";
import type { UpdateHere } from "@/features/system/inAppUpdate";
import type { Unsent } from "@/features/system/updateStatus";
export const en = {
  scopeBar: {
    dayComparison: (op: "within" | "older", n: number) => `${op === "within" ? "within" : "older than"} ${n} ${n === 1 ? "day" : "days"}`,
    title: "Device scope", add: "Add condition", clear: "Clear device scope", apply: "Apply condition", cancel: "Cancel",
    invalid: "The device filter is invalid. Check each condition or clear the filter and try again.",
    departedHelp: "A device scope includes current Macs only. Clear the scope to use Show departed.",
    matchingDevices: (n: number) => `${n.toLocaleString("en")} matching device${n === 1 ? "" : "s"}`,
    matches: (n: number) => `${n.toLocaleString("en")} matching Mac${n === 1 ? "" : "s"}`, all: "AND", any: "OR", managedOnly: "Managed devices only",
    fields: Object.fromEntries(scopeFields) as Record<ScopeField, string>, ops: comparisonLabels,
    connection: (id: number | string) => `connection ${id}`, condition: (id: string, part: string) => `Condition ${id} ${part}`,
    removeCondition: (id: string) => `Remove condition ${id}`, remove: "Remove", field: "field", comparison: "comparison",
    attribute: "attribute", group: "group", value: "value", yes: "Yes", no: "No", days: "Days",
    connectionId: "Connection ID", groupId: "Group ID", eaKey: "EA name or definition ID", selectGroup: "Select observed group",
    anyConnection: "Any connection", selectUnit: "Choose by name", inventoryConnection: "MDM connection",
    unitHelp: "Choose a Jamf connection to distinguish IDs used on more than one server.",
    unitExclusion: "This excludes the ID on the selected server. Known IDs on other servers still match.",
    unitLegacy: "This server cannot match a unit ID to a connection. In Installed Apps, choose a connection for the entire filter.",
    unitUnavailable: "Could not load Jamf connections. Check access to Installed Apps and try again.",
    unitMissing: "This connection is unavailable for Jamf units. Choose another Jamf connection or remove the condition.",
    invalidConnection: "The MDM connection ID in the link is invalid. Clear it to choose a connection.",
    clearConnection: "Clear the connection filter",
    jamfOnly: "Department and building filters require a Jamf connection.",
    dateHelp: "UTC calendar date; the selected day is excluded.", regexHelp: "Case-insensitive regex search. Use ^ and $ for a whole-value match.",
    likeHelp: "Case-insensitive literal substring; % and _ are ordinary characters.",
  },
  deviceHistory: historyEnglish,
  patchPolicy: patchPolicyEnglish,
  patchPolicyWalk: walkEnglish,
  mcp: mcpEnglish,
  ask: askEnglish,
  explain: { action: "Explain this", facts: "What is this?",
    close: "Close", loading: "Reading evidence…", verified: "Verified facts", empty: "No verified facts available.",
    qualityWarning: "In testing, AI explanations had a low success rate. Accuracy depends heavily on the model. Check its interpretation against the verified facts before acting.",
    summary: "Model summary", guess: "A guess", omissions: "What was withheld or not read", budget: "Facts omitted from model input to fit its budget:",
    scopedDefinition: "Changes in this device scope shows Mac rows only. The related definition change is shown here as text.",
    withheld: {
      "The current value is withheld from the model.": "The current value is withheld from the model.",
      "Script exists and was withheld. No model provider is configured.": "The script was withheld because no provider is configured.",
      "Script exists and was withheld. On-device execution is unverified.": "The script was withheld because on-device execution is unverified.",
      "Script exists and was withheld. Script collection is unavailable.": "The script was withheld because script collection is unavailable."
    },
    subject: { change: "Change", attribute_value: "Attribute on device", group_membership: "Group membership on device" },
    sources: { inventory: "Inventory is switched off.", change_log: "Change log is switched off.", definitions: "Definitions are switched off." },
    reason: {
      flag_off: "AI features are off.", consent_off: "AI inference is off in Data Sharing.", setting_off: "Explain is off in AI settings.",
      no_provider: "Explain has no configured provider.", inventory_disabled: "This subject needs the inventory source in Explain settings.",
      change_log_disabled: "This subject needs the change log source in Explain settings.", context_window_unknown: "Explain could not verify the model’s input limit. If you use Ollama, load the selected model and retry. Check the connection in Settings → AI. For a non-Apple model, you can enter its verified context limit there.",
      evidence_changed: "The evidence changed. These are the current facts. Ask again for a new summary.",
      local_read_timeout: "Access and evidence could not be verified in time. Check database load and device scope, then retry.",
      unreachable: "The provider could not answer in time. Check its connection and try again.", unusable_reply: "The model reply could not be used. Try again.",
      budget_exhausted: "The evidence did not fit the model input budget.",
      busy: "Another AI request from this account is still running, and each account gets one at a time. Wait for it to finish (it may be in another tab), then ask again.",
      listener_unverified: "Nothing was sent: LoonInspect could not confirm that the provider’s local address is served by a program in this macOS user account, and another user account on this Mac may hold that port. Start fm serve or your model server in this user account, then retry.",
      apple_unavailable: "Apple's on-device model is not available: one of its three requirements is not met or has not been checked. An administrator can see which one on the Apple Foundation Models card in Settings → AI, or choose another provider for Explain there."
    },
    error: { access: "Current access could not be verified. Check the session and retry.", 499: "The request disconnected. Ask again.",
      0: "Could not read the answer. Check the server connection and retry.", 401: "Sign in again to read this evidence.",
      403: "This account cannot read this evidence.", 404: "The subject is unavailable. Check its identity and device scope.",
      408: "The scope query timed out. Narrow the scope and retry.", 422: "Check the subject and device scope, including regular expressions.",
      503: "Local access or inventory could not be verified. Check database health and retry." }
  },
  aiActivity: aiActivityEnglish,
  fleetPlanning: fleetPlanningEnglish,
  fleetDetail: fleetDetailEnglish,
  intelligence: {
    title: "Intelligence access", description: "A paid or complimentary license lets you download the vulnerability feed with inventory sharing off. Activation leaves your current sharing choice unchanged.",
    pageDescription: "Keep vulnerability data current with a license or community contributions. Downloaded data stays available when updates stop.",
    paidTitle: "Vulnerability feed license",
    notEnabled: "Feed licenses are disabled here. Ask the instance administrator to check INTELLIGENCE_ACCESS, VULN_RELEASE_RETENTION and VULN_TENANT_SELECTION.",
    // Data sharing's link to this page names the routes on here (#706).
    pointer: {
      paid: "Feed licenses have their own section, last on this page:",
      receipts: "Contribution receipts, which a consenting exchange earns, have their own section, last on this page:",
      both: "Feed licenses and contribution receipts have their own section, last on this page:"
    },
    state: "Last reported access", credential: "Stored credential", present: "Present (redacted)", none: "Not available",
    until: "Updates authorized until", attempt: "Last update attempt", refresh: "Last completed feed refresh",
    source: "Selected source as of", selected: "Selected corpus", activation: "One-time activation secret",
    activationHelp: "Paste the one-time secret or the contents of the license JSON file from Support. Only the secret is submitted. Activate within seven days of issue.",
    invalidFile: "This file has no valid activation secret. Paste the original license JSON or the one-time secret from Support.",
    activate: "Activate and refresh", refreshNow: "Refresh now", rotate: "Rotate credential", disconnect: "Stop licensed updates locally",
    freshness: "A recent refresh does not prove the publisher's data is current. Unknown applications are not clean; held assessments remain usable when updates stop.",
    disclosure: "Activation sends only the activation secret and protocol/client version. Refresh sends the license credential (hidden here), protocol/client version and stable channel. No inventory, counts, submission UUID or MDM license is sent. The service sees network connection metadata.",
    recovery: "Stopping locally keeps downloaded intelligence and does not cancel the license. A lost activation or rotation response may require a new activation from support.",
    loadFailed: "Intelligence access could not be loaded. Reload or contact support.", failed: "The access operation failed. Retry or contact support.",
    // #1396: this page sent an exchange after the status above was read, or may have, and the panel does not read again for it.
    sentSince: "Since the status above was read, Send now on this page sent an exchange, or got no readable answer to one, and an exchange can select another corpus. The selected corpus and its source date shown here may be the ones before it. Reload the page to read them again.",
    states: { not_activated: "Not activated", paid: "Paid", trial: "Trial", complimentary: "Complimentary", cancelled: "Cancelled, current term remains",
      grace: "Renewal grace", extended: "Staff extension", expired: "Expired", revoked: "Revoked",
      credential_invalid: "Credential invalid or retired", disconnected: "Licensed updates stopped locally", unknown: "Unknown" },
    // #622: the contribution route beside paid access. Presence, dates and progress; never the receipt itself.
    contribution: {
      title: "Community contribution",
      description: "A consenting daily exchange earns a contribution receipt, good for 30 days after the upload the service accepted. The receipt stays encrypted on this instance and is never shown.",
      receipt: "Contribution receipt", held: "Held (never shown)", notHeld: "Not held", state: "State",
      accepted: "Contribution accepted", lastFetched: "Last fetched with the receipt", nextFetch: "Next fetch with the receipt",
      notYet: "Not yet", noneScheduled: "None scheduled",
      withdrawalRequested: "Withdrawal requested", withdrawalAttempt: "Last withdrawal attempt", withdrawnAt: "Withdrawn on",
      states: { none: "No receipt yet", contributing: "Contributing", idle: "Held, not in use", lapsed: "Past its deadline",
        withdrawal_pending: "Withdrawal waiting for the service", withdrawn: "Withdrawn", ended: "Ended", unknown: "Unknown" },
      explained: {
        none: "The next consenting exchange the service accepts earns one, where the service issues receipts.",
        contributing: "Earned by the newest accepted upload. On a day the exchange does not bring the corpus, the receipt fetches it without another upload.",
        idle: "Still inside its 30 days, but it fetches nothing until the setting named above changes.",
        lapsed: "Its 30 days are over, so it fetches nothing until an accepted exchange earns a new one.",
        withdrawal_pending: "Sharing was switched off, or the submission identity was reset. The receipt is no longer used, and uploads are held until the service acknowledges the withdrawal; it is retried every ten minutes.",
        withdrawn: "The service no longer honours the receipts this instance earned. With sharing on, the next accepted exchange earns a new one.",
        ended: "The service no longer honours the receipt: its 30 days passed, or the service did not recognize it. With sharing on, the next accepted exchange earns a new one.",
        unknown: "The status names a state this page does not know."
      },
      receiptsOff: "Receipts are off in this instance's configuration: they need CONTRIBUTION_RECEIPTS, VULN_TENANT_SELECTION and VULN_RELEASE_RETENTION all set to true. Until then this receipt fetches nothing, but a waiting withdrawal still completes, and switching sharing off still withdraws it.",
      envOverride: "COMMUNITY_SHARING=false is set in the environment, so this receipt fetches nothing until that setting is removed.",
      disclosure: "Fetching or withdrawing with the receipt sends only the receipt and the protocol/client version: no inventory, no submission identity, no paid credential.",
      both: "Paid access and a contribution receipt can both be present, and neither turns the other on or off: activating paid access never changes sharing, switching sharing off withdraws the receipt and leaves paid access in place, and stopping paid updates locally leaves the receipt in place.",
      whichRefreshes: "When both are present, both keep the corpus current, each on its own schedule. Paid access asks once a day with its credential; the day's exchange brings the corpus with its upload, and the receipt asks only after an exchange that did not bring it. Each selects the release it brings, so the selected corpus is whichever arrived last.",
      loadFailed: "The contribution receipt's state could not be read. Reload the page; if it keeps failing, read docker compose logs app."
    }
  },
  submissionCases: {
    // #623: Settings › Data Sharing › Intelligence Access, the organization's cases; the dialog's words are `submissions`.
    // #687: the list's scope is this organization; "this instance" only where the instance itself acts (what it clears, the answer it gave).
    title: "Coverage requests and match reports",
    description: "Cases this organization sent with Request coverage or Report an incorrect match, newest first. Private to this organization: only its administrators see them, and the key each case travels under is never shown.",
    notEnabled: "New cases cannot be sent while the v2 preview (INTELLIGENCE_ACCESS) or the submissions switch (INTELLIGENCE_SUBMISSIONS) is off here. These can still be refreshed and withdrawn.",
    loading: "Loading cases…", empty: "No request or report has been made from this organization.",
    loadFailed: "The cases could not be read, and this instance gave no reason. Reload the page; if it keeps failing, read docker compose logs app.",
    failed: "The request failed, and this instance gave no reason. Try again; if it keeps failing, read docker compose logs app.",
    kinds: { coverage: "Coverage request", correction: "Incorrect match report" },
    states: { pending: "Not yet received", received: "Received", reviewing: "In review", needs_information: "Needs information",
      accepted: "Accepted, not yet covered", published: "Published", declined: "Declined", withdrawn: "Withdrawn", expired: "Expired, deleted by the service" },
    created: (date: string) => `Created ${date}`, release: "In release", coverage: "What it covers:",
    question: "The reviewer asks:", reason: "Declined because:", note: "Note from the reviewer:",
    unconfirmed: (date: string) => `Withdrawn here on ${date}: the text, URL and contact are gone from this instance and it is never sent again, but the service has not confirmed and may still hold them. Withdraw again.`,
    refresh: "Refresh status", refreshIn: (seconds: number) => `Refresh in ${seconds} s`,
    withdraw: "Withdraw", confirm: "Withdraw this case", cancel: "Cancel",
    withdrawConfirm: "The service deletes the text, URL and contact of this case at once, and this instance clears them. It stays listed, as withdrawn."
  },
  system: {
    // #407: a published release this build does not contain — never a merge to main.
    updateAvailable: (tag: string) => `LoonInspect ${tag} is available`,
    updateAvailableUntagged: "A newer release of LoonInspect is available",
    updateWhatChanged: "what changed",
    updateHowTo: "how to update",
    // #820: LoonInspect.app's own steps (docs/macos-app.md › Updates) and its release page, where the disk image is.
    updateAppRelease: "disk image and what changed",
    updateAppSteps: "quit LoonInspect, open the newer disk image, drag LoonInspect onto Applications, then open it",
    // #1088: in the app's own window, the icon beside the version, the notice and Settings › Support › Updates ask the
    // app as LoonInspect › Check for Updates… does, and are named for what they open.
    checkForUpdates: "Check for Updates…",
    updateIcon: (tag: string | null) =>
      `${tag ? `LoonInspect ${tag} is available` : "A newer release of LoonInspect is available"}: Check for Updates…`,
    dismissUpdate: "Dismiss update notice",
    sharing: {
      // Sharing describes uploads; paid intelligence is a separate opt-in surface (#622).
      pageDescription:
        "These controls govern community inventory contributions. A consenting exchange may return vulnerability intelligence. Paid intelligence access, where enabled, is separate, has its own section at the end of this page, and does not require sharing.",
      envLocked:
        "COMMUNITY_SHARING=false is set in the environment — the .env file beside docker-compose.yml. Nothing is shared while it is set, whatever is chosen below. A choice made here is recorded and takes effect once that line is removed and the container restarted (docker compose up -d).",
      readOnlyRole:
        "These settings are read-only for your role. Changing what this instance shares is a consent decision reserved to administrators; you can still see exactly what would be sent and download the share log.",
      tierRecordedWhileOverridden: "Recorded, not active: the environment override above wins until it is removed.",
      tierHeading: "Participation",
      tierReveal: "Share, and reveal common titles (recommended)",
      tierRevealHelp:
        "Daily pseudonymous inventory keys and install counts, and your consent to answer requests for plaintext app names. Those requests are paused: this build answers none, and a saved choice alone never restarts them. Use exclusions to protect internal applications.",
      tierKeys: "Share keys only",
      tierKeysHelp:
        "Daily pseudonymous inventory keys with install counts. Never answers requests for app names — contributes prevalence signal only.",
      tierOff: "Off",
      tierOffHelp:
        "Stops community inventory uploads. Paid access, when enabled, is managed separately, in the last section of this page.",
      disclosureHeading: "What is shared",
      disclosureShared:
        "Shared daily, per tenant: content-hash keys of installed applications with install counts, OS version-and-build tuples, hardware model-and-architecture tuples, the pseudonymous submission ID below, and this container's build version. Counts are summed across devices before anything leaves — never per-device rows.",
      disclosureNever:
        "Never shared: device identifiers, serial numbers, hostnames, user names, file paths, extension attributes, connection or tenant names, accounts, credentials, or audit history. LoonSec does not store source IP addresses on this path.",
      disclosureReveals:
        "The exchange sends no app names. Requests for plaintext names are paused, because the proposed five-contributor threshold is neither a proven privacy safeguard nor proof of independent customers, and this build answers none at any tier.",
      disclosurePseudonym:
        "Submissions are pseudonymous, not anonymous: snapshots from this tenant are linkable to each other through the submission ID (that is how re-submissions replace older ones instead of double-counting). The ID is random, tied to nothing, and resettable below. The keys are unsalted hashes, so an app name someone can guess, such as one named after your company, can be matched back, and the counts are exact, so the OS rows add up to your fleet's size.",
      previewHeading: "Exactly what would be sent",
      previewHelp:
        "Renders the literal next payload from this instance's live data, through the same code path the daily exchange uses.",
      previewButton: "Show the payload",
      // Send now (#408). The result replaces the preview in the same box, and its lead
      // sentence says which one is on screen: the future, or the row that just left.
      sendButton: "Send now",
      sendHelp:
        "Send now runs this organization's exchange immediately, through the same code path as the daily one, and shows the row it wrote to the share log in place of the preview. The daily exchange keeps its own schedule.",
      sending: "Sending…",
      sendingHelp:
        "If the collector does not answer, the exchange retries for about 80 seconds before it records a failure.",
      sendBlockedEnv:
        "Nothing can be sent while COMMUNITY_SHARING=false is set — the notice at the top of this page says where.",
      sendBlockedOff: "Sharing is off, so there is nothing to send. Choose a tier under Participation first.",
      sendRequestFailed:
        "The exchange could not be started. Reload the page and try again; if it keeps failing, docker compose logs app says why.",
      // #1396: no answer, one that could not be read, or a 5xx. The exchange may have run all the same, or still be at work.
      sendOutcomeUnknown:
        "No answer that could be read came back, so whether the exchange was sent is not known, and it may still be running. Download (NDJSON) under Share log lists each attempt with its time, trigger, outcome and error. A row alone does not mean an upload was tried: an attempt whose payload is null stopped before one. An exchange can still be at work after its row appears. Check docker compose logs app for a matching entry, if there is one.",
      // #1396: an exchange is built from what the instance holds, so Send now waits until the page knows what that is.
      sendWaitsExclusions: "Send now waits until the exclusions in the box are saved, so that nothing they cover is sent.",
      sendWaitsStatus: "Send now waits until this page has confirmed what this instance holds.",
      // #1396: a save with no answer can still be carried out, after the page has read the status again.
      sendWaitsUnanswered:
        "This page has no answer to a change made here, so this instance may still carry it out, over what is shown. Send now stays off until the page is reloaded. Wait a few minutes before you reload, then check the tier and the exclusions before you send.",
      exclusionsUnsaved: "These exclusions are not saved, so they do not apply yet. They are saved when you leave the box.",
      exclusionsSave: "Save the exclusions",
      statusUnconfirmed:
        "This page could not read what this instance holds after the last change or exchange. The choices shown here may be out of date, and sharing may be on. Read the status again, or choose a tier to set it.",
      statusReadAgain: "Read again",
      resultSent: (when: string, host: string) =>
        `Sent to ${host} at ${when}. This is the row the exchange wrote to the share log: the payload below is what left, not a preview.`,
      resultFailed: (when: string, host: string) =>
        `Failed at ${when} — ${host} accepted nothing. This is the row the exchange wrote to the share log; the payload below is what it tried to send.`,
      // A withdrawal that still waits holds the upload back (#622): the row has a reason and no payload.
      resultHeld: (when: string) =>
        `Not uploaded: the attempt at ${when} stopped before it tried an upload, for the reason below. It wrote a row to the share log, with no payload.`,
      identityHeading: "Submission identity",
      identityHelp:
        "The random ID that lets LoonSec replace this tenant's previous snapshot instead of counting it twice. Resetting it severs the link to everything sent before.",
      resetUuid: "Reset",
      excludeHeading: "Excluded bundle IDs",
      excludeHelp:
        "Glob patterns, one per line. Matching applications never enter a snapshot at all — filtered before aggregation, ahead of any server-side rule.",
      // What a pattern matches, counted on the same fnmatch the exchange filters with
      // (#483). Zero is an answer: in the preview a typo looks like a working pattern.
      globMatches: (apps: number, devices: number) =>
        apps === 0 ? "matches nothing on this fleet" : `${apps} app${apps === 1 ? "" : "s"} on ${devices} Mac${devices === 1 ? "" : "s"}`,
      caseMiss: (bundleId: string) => `${bundleId} is not matched (case)`,
      moreCaseMisses: (count: number) => `…and ${count} more, also not matched (case)`,
      moreGlobs: (count: number) =>
        count === 1
          ? "1 more pattern in the box is not counted here."
          : `${count} more patterns in the box are not counted here.`,
      rankingStatusFailed: "AI ranking availability could not be checked. Reload the page; the non-AI candidate list still works.",
      rankingButton: "Rank with local AI",
      rankingBusy: "Ranking…",
      rankingEndpoint: "Local endpoint",
      rankingDisclosure: "Sends candidate prefixes, up to three app names and bundle IDs per group, and app/device counts to the selected local endpoint. Up to 12 groups; long labels are truncated. AI estimates only — review every pattern before adding it. Nothing is saved by ranking.",
      rankingLocalRequired: "AI ranking needs a local Apple Foundation Models or OpenAI-compatible endpoint. Save one in Settings › AI; hosted endpoints cannot receive these candidates.",
      rankingFailed: "Ranking could not be completed. Retry or use the candidate list; saved exclusions are unchanged.",
      rankingResult: (model: string, destination: string) => `AI estimates from ${model} · ${destination}. Likely in-house groups first; all candidates remain available.`,
      rankingLabels: { likely_in_house: "AI estimate: likely in-house", uncertain: "AI estimate: uncertain", likely_public: "AI estimate: likely public software" },
      candidatesHeading: "Candidates",
      candidatesHelp:
        "Titles no public source on this container knows: no Jamf Patch title matches any of their builds, and the vulnerability library names none of them. Unknown is not the same as yours — most of a fleet's long tail is public software the catalog never heard of — so read this as a shortlist, not an answer. Nothing is excluded until you add a pattern and it saves.",
      // Empty is a state with more than one cause, and they are not one sentence (#483).
      // With no catalog synced only the library can make a title known, so an empty list
      // there is about missing inventory and not about a fleet nothing knows.
      candidatesNone: (catalog: number, library: number) =>
        catalog === 0
          ? `Nothing to suggest, and little to suggest it from: this container has synced 0 Jamf Patch titles, so only the ${library} vulnerability-library titles it holds can make a title known here. An empty list under those counts means no application inventory has been collected yet, or that the apps collected carry no bundle identifier — sweep a connection, then troubleshooting.md §6 step 4.`
          : `No candidates: every title this fleet carries with a bundle identifier is known to a public source here, checked against ${catalog} Jamf Patch titles and ${library} vulnerability-library titles.`,
      candidatesLoading: "Counting what each pattern matches…",
      // Said, not swallowed: a panel that vanished reads as a build without one (#150).
      candidatesFailed:
        "Match counts and candidates could not be loaded, so nothing is being said here about this fleet — the box above still saves. Check docker compose logs app, then reload the page.",
      candidateRow: (name: string, bundleId: string, devices: number) =>
        `${name} — ${bundleId} — ${devices} Mac${devices === 1 ? "" : "s"} — no public source here knows it`,
      groupSummary: (apps: number, devices: number) =>
        `${apps} unknown title${apps === 1 ? "" : "s"} on ${devices} Mac${devices === 1 ? "" : "s"}`,
      groupCovered: "already covered by a pattern in the box",
      addGlob: (glob: string) => `Add ${glob}`,
      moreGroups: (count: number) =>
        count === 1 ? "1 more prefix is not shown." : `${count} more prefixes are not shown.`,
      lastExchange: "Last exchange",
      neverExchanged: "never — no exchange has been recorded yet",
      outcomeSent: "sent",
      outcomeFailed: "failed",
      skippedEnv: (when: string) =>
        `${when} — skipped. COMMUNITY_SHARING=false is set, so the daily exchange ran and sent nothing. This repeats every day until the override is removed.`,
      revealsShed: "reveals shed — the server refused the full submission and took a reveal-less retry",
      promotionsShed: "promoted applications shed: the server refused the full submission and took a retry without their names",
      promotions: {
        heading: "Promoted applications",
        description:
          "The service learns an application's name only once five organizations have reported it, and that rule is paused. Promoting an application sends its name, bundle ID and versions in plain text with each exchange, beside the hashes already sent, so its vulnerability coverage does not have to wait for other organizations. Only what you promote here is sent by name.",
        whatLeaves:
          "For each promoted application: its name, its bundle ID, and each installed version with its install count. Never a device name, serial, user or path. The preview above shows the exact rows.",
        paused: {
          flag_off:
            "Promoting is switched off under Settings › Feature Flags, so nothing below is being sent by name. You can still withdraw a promotion.",
          env_disabled:
            "COMMUNITY_SHARING=false is set, so no exchange leaves this instance and nothing below is being sent.",
          sharing_off:
            "Sharing is off for this organization, so no exchange is sent and nothing below leaves. Choose a tier under Participation to send them."
        },
        none: "No application is promoted.",
        columnApp: "Application",
        columnBundle: "Bundle ID",
        columnInstalled: "Installed on",
        columnVersions: "Versions",
        columnState: "Next exchange",
        columnPromoted: "Promoted",
        devices: (count: number) => (count === 1 ? "1 Mac" : `${count} Macs`),
        stateSending: "Sent by name",
        statePaused: "Not sent",
        heldExcluded: (pattern: string) => `Held back: it matches the excluded pattern ${pattern}`,
        heldNotInstalled: "Held back: no Mac has it installed now",
        promotedBy: (when: string, who: string | null) => (who ? `${when} by ${who}` : when),
        withdraw: "Withdraw",
        withdrawFailed: "Could not withdraw the promotion. Check your permissions and try again.",
        pickerHeading: "Promote an application",
        pickerHelp:
          "Installed applications with a bundle ID, the ones no public source on this instance knows first. Search to find any other.",
        searchLabel: "Search installed applications",
        searchPlaceholder: "Name or bundle ID",
        search: "Search",
        unknownTag: "No public source knows it",
        knownTag: "Known to a public source",
        excludedTag: (pattern: string) => `Excluded by ${pattern}`,
        promote: "Promote",
        promoteFailed: "Could not promote the application. Check your permissions and try again.",
        noCandidates: "No installed application matches.",
        moreCandidates: (count: number) =>
          count === 1
            ? "1 more application is not shown. Search to find it."
            : `${count} more applications are not shown. Search to find one.`,
        limit: (count: number, limit: number) => `${count} of ${limit} promoted.`,
        readOnly: "Promoting and withdrawing need the system write permission.",
        loadFailed: "Could not load promoted applications."
      },
      logHeading: "Share log",
      logHelp: "Every exchange attempt, with the verbatim payload the run assembled — byte-accurate history of what left this instance. An attempt whose payload is null uploaded nothing: its outcome and error say what stopped it. A row marked revealsShed sent everything in its payload except the reveals. A row with tier ai is an AI call, naming the feature, the model asked for and the fields that left, never their contents; one naming fields but no model was written before the model was recorded. Retained for 90 days.",
      downloadLog: "Download (NDJSON)",
      loadFailed: "Could not load data-sharing settings.",
      saveFailed: "Could not save. Check your permissions and try again."
    }
  },
  common: {
    copyFailed: "The browser could not copy this value. Select the text and copy it manually.",
    // The tenant switcher (#36): hidden with one membership, a select past one.
    actingTenant: "Acting for tenant",
    switchTenantFailed: "Could not switch tenant. This account may no longer hold a membership there.",
    darkMode: "Dark mode",
    lightMode: "Light mode",
    language: "Language",
    sidebar: "Sidebar",
    sidebarExpanded: "Icons + text",
    sidebarCollapsed: "Icons only",
    sidebarHidden: "Hidden",
    // The drawer that stands in for the sidebar below the `md` breakpoint (#141):
    // the button that opens it, the dialog's own name, and the button that closes it.
    menu: "Navigation",
    openMenu: "Open navigation",
    closeMenu: "Close navigation",
    // The scope note repeated in three places an admin forms an expectation (#232):
    // the connection form, the run summary, and the devices count. v0 reads
    // computers only, and this says so rather than leaving a short count to imply it.
    computersOnlyScope: "Computers only — mobile devices are not collected.",
    // Announced to screen readers by every link that leaves the app
    // (components/ui/external-link.tsx), because a new tab opening unannounced is a
    // surprise for anyone who cannot see it happen.
    opensInNewTab: "(opens in a new tab)"
  },
  auth: {
    brandWelcome: "Your fleet has a history.",
    brandDescription: "Pick up where you left off. See what changed on the Macs you manage.",
    versionLabel: "Version",
    loading: "Loading…",
    loginTitle: "Sign in",
    loginDescription: "Sign in to your LoonInspect instance.",
    email: "Email",
    password: "Password",
    signIn: "Sign in",
    signingIn: "Signing in…",
    signOut: "Sign out",
    // A sign-out the server did not confirm (docs/troubleshooting.md §59). The session cookie keeps its own lifetime,
    // so closing the browser is not offered as a way out.
    signOutUnconfirmed:
      "The server did not confirm the sign-out, so this browser may still be signed in, even after you close it. Try signing out again. If that keeps failing, delete this site's cookies in the browser's settings.",
    signOutAgain: "Try signing out again",
    signingOut: "Signing out…",
    invalidCredentials: "Invalid email or password.",
    lockedOut: "Too many failed attempts. Wait a few minutes and try again.",
    genericError: "Something went wrong. Please try again.",
    // The second step (#653). A refused code is answered in the server's own sentence,
    // shown as it came, so no refusal is worded here.
    codeLabel: "Six-digit code",
    codeHelp: "From the LoonInspect entry in your authenticator app.",
    recoveryCodeLabel: "Recovery code",
    recoveryCodeHelp: "One of the codes shown once when you set up the authenticator app. Each works once.",
    useRecoveryCode: "Use a recovery code instead",
    useAuthenticatorCode: "Use the authenticator app instead",
    startOver: "Start over",
    // Passkeys (#955), on the sign-in page and My Account. A refusal the server words is shown as it came; these are
    // the page's own, for what the browser ends before an answer reaches LoonInspect (docs/troubleshooting.md §52).
    passkeys: {
      or: "or",
      signIn: "Sign in with a passkey",
      waiting: "Waiting for your passkey…",
      cancelledSignIn:
        "The passkey request was cancelled or timed out, or this browser holds no passkey for this address. Choose Sign in with a passkey to try again, or use your password.",
      cancelledAdd: "No passkey was made: the request was cancelled or timed out. Choose Add a passkey to try again.",
      alreadyOnDevice:
        "This device or password manager already holds a passkey for this account at this address. Use that one, or add a passkey from another device.",
      refusedHere: (origin: string) =>
        `This browser refused a passkey at ${origin}. Over HTTPS, the usual cause is a certificate this browser does not trust, such as the one TLS_MODE=self-signed makes: open LoonInspect at an address whose certificate it trusts.`,
      unsupported: "This browser has no passkey or security key it can use here. Use your password, or a current browser.",
      browserFailed:
        "The passkey request failed in this browser before LoonInspect saw an answer. Reload the page and try again, or use your password.",
      lockedOut: "Too many failed attempts. Wait a few minutes and try again.",
      unreachable: "LoonInspect's answer did not arrive or could not be read. Reload the page and try again."
    },
    setupTitle: "Set up LoonInspect",
    setupDescription: "Create the first administrator account for this instance.",
    claimToken: "Claim token",
    claimTokenHelp: "Printed to the container logs on startup. Retrieve it with:",
    displayName: "Display name",
    passwordHelp: "At least 12 characters. No other composition rules.",
    createAdmin: "Create administrator",
    creating: "Creating…",
    invalidClaimToken: "That claim token is not valid.",
    // The consent the setup page asks for, pre-ticked: the label, then the line that says what
    // "pseudonymous" costs. Both say what Settings › Data Sharing says (system.sharing.disclosure*);
    // the wizard is not the place to promise more than the page it points to.
    sharingChoice:
      "Contribute pseudonymous app, OS, and hardware prevalence to the community patching and vulnerability feeds: content hashes with install counts summed across devices, never device identifiers or user names. Reviewable any time under Settings \u2192 Data Sharing.",
    sharingChoiceDetail:
      "Pseudonymous, not anonymous: the hashes are unsalted, so an app name someone can guess, such as one named after your company, can be matched back, and the counts are exact, so the OS rows add up to your fleet's size.",
    setupAlreadyDone: "This instance has already been set up. Sign in instead.",
    passwordTooShort: "Password must be at least 12 characters.",
    validationFailed: "Some of those details weren't accepted. Check the form and try again.",
    // The locked-out case (#301). Settings › Support is gated like every other
    // settings route, so someone who cannot sign in cannot reach it — and the login
    // page, which already answers without a session, names the same two channels.
    // No new route and no new unauthenticated surface.
    loginSupportTitle: "Can't sign in?",
    loginSupportBody:
      "An administrator on this instance can reset a password or check an account — that is the fastest path. If the instance itself looks wrong rather than your account, both support channels are open to anyone.",
    loginSupportWarning:
      "Neither one is private: never paste a password, a token or a security finding into either.",
    loginSupportGithub: "Open an issue on GitHub",
    loginSupportSlack: (channel: string) => `Ask in ${channel} on MacAdmins Slack`,
    noAccessTitle: "You don't have access to this page",
    noAccessDescription:
      "Your account's role doesn't include permission for this area. Ask an administrator if you need it."
  },
  // The update check said before it is sent (#819): on the setup page, beside the sharing choice, as a statement and
  // not a choice; and once to an administrator of an instance updated to it, until one dismisses it for everyone.
  updateCheckNotice: {
    setup:
      "This instance asks LoonSec's update service about once a day whether a newer release exists, which counts it as a running instance by release, kind and setup stage, with no identifier and no inventory; Settings › Support › Updates shows exactly what is sent and how to turn it off.",
    label: "The update check now asks LoonSec",
    asks: "About once a day this instance now asks LoonSec's update service whether a newer release exists, sending its release, the kind of install, how far setup has got and the day number of its last answered check, with no instance identifier and no inventory; LoonSec counts running instances from it.",
    updates: "Settings › Support › Updates",
    // After the link, by `kind`: the request shown there, and the switch that turns the check off.
    shows: {
      container:
        " shows that request word for word, and UPDATE_CHECK=false in .env, applied with docker compose up -d, turns the check off (an UPDATE_CHECK_URL naming GitHub keeps the notice of new releases and is not counted).",
      "mac-app": " shows that request word for word, and LoonInspect › Check for Updates Daily turns the check off."
    },
    dismiss: "Dismiss for everyone",
    dismissing: "Dismissing…",
    // A dismissal that did not land, and the notice stays: what failed, why, and what to check.
    refused:
      "Not dismissed: this instance refused it, because this account no longer holds the permission to change system settings. Reload the page to see what it holds now; an administrator who holds it can dismiss this notice.",
    failed: (status: number) =>
      `Not dismissed: this instance answered with an error (HTTP ${status}). Try again; if it fails again, the container log says why (docker compose logs app, or logs/backend.log in LoonInspect.app).`,
    unreachable:
      "Not dismissed: no answer this page could read came back from this instance. Check that LoonInspect is running and that this browser still reaches it, then try again."
  },
  // The flag guard on a route (#402), a sibling of the permission guard above: an area
  // being checked, an area switched off, and an area whose switch could not be read —
  // never reported as "off" (#150). One `areas` entry per route-gating flag, by its key.
  flagGate: {
    checking: "Checking which features are on…",
    unreadableTitle: "This area could not be checked",
    unreadableDescription:
      "The feature flags could not be read, so whether this area is on is unknown — which is not the same as off. Reload the page; if it keeps happening, this instance or its database is not answering, and Settings › Support says where to report that.",
    featureFlagsLink: "Open Settings › Feature Flags",
    areas: {
      ai_features: {
        offTitle: "AI features are off",
        offDescription:
          "AI features are off. An administrator turns them on under Settings › Feature Flags."
      },
      fleet_maintained_apps: {
        offTitle: "The Fleet catalog is off",
        offDescription:
          "The Fleet catalog is off for this organization, so Fleet's repository is not read on its behalf. An administrator turns it on under Settings › Feature Flags."
      },
      // The sentence is the one the agent's routes refuse with while the flag is off.
      agent: {
        offTitle: "Ask is off",
        offDescription: askEnglish.refusals.agent_off
      }
    }
  },
  errors: {
    notFoundTitle: "That page doesn't exist",
    notFoundDescription:
      "LoonInspect serves nothing at this address. It was most likely a typo, or a link from an older build.",
    notFoundPathLabel: "Requested address",
    backToOverview: "Back to Overview",
    crashTitle: "This view failed to render",
    crashDescription:
      "Something in the page threw partway through drawing it. Your session is untouched and no data was changed — reload, or go back to the Overview.",
    crashDetailNote:
      "The technical detail is in the browser console. It is deliberately not shown here: a render error can quote fragments of this instance's data.",
    reload: "Reload the page"
  },
  attributeHistory: {
    changes: (day: string) => "Changes on " + day + " (UTC)",
    scale: (n: number) => "Scale: 0–" + n + " counts",
    title: "Daily attribute history", period: "Period", days: (n: number) => n + " days", table: "Daily counts table",
    day: "UTC day", devices: "Macs present", other: "Other values",
    groupCoverage: (date: string) => "Group inventory coverage begins " + date + " (UTC). Changes lists recorded membership additions and removals.",
    coverage: (date: string) => "Retained change log begins " + date + " (UTC).",
    counts: "End-of-day counts use the current device filter and each Mac’s recorded presence. A Mac with several values can count in several segments.",
    not_chartable: "This attribute has no value history chart. Use the device table for individual values.",
    not_tracked: "Change tracking is off for this attribute. Review its tracking settings.",
    muted: "Tracking is muted. Review its mute setting.",
    too_many_values: "The chart shows the top 12 values by device-days. See Other values for Macs with remaining answers.",
    no_changes_recorded: "No changes were recorded for this selection in the available period. Try a longer period or check change tracking.",
    failed: "History could not be loaded. Check the device filter and reload.",
  },
  attributeDetail: {
    showScript: "Show current script",
    hideScript: "Hide script",
    scriptPermission: "An EA-enabled sweep collects the current script. Accounts that can edit connections can read it.",
    emptyScript: "The current script is empty.",
    scriptFailed: "Could not load the current script. Check connection permissions, EA collection and quarantine.",

    definition: "Definition", description: "Description", reason: "Reason", input: "Input type", choices: "Pop-up choices", enabled: "Enabled", definitionFailed: "Could not load the definition. Reload and check its connection and collection quarantine.",
    inputs: {"SCRIPT": "Script", "POPUP": "Pop-up menu", "TEXT": "Text field", "LDAP": "Directory mapping", "DIRECTORY_SERVICE_ATTRIBUTE_MAPPING": "Directory mapping"} as Record<string, string>,
    reasons: {} as Record<string, string>,
    unique: "Identifier and personal attributes show per-device values only.", empty: "No Macs match this scope.",
    noValue: "No value", notReported: "Not reported", multi: "A Mac with two values is counted under both.",
    other: (n: number) => "Other (" + n + " values)", unparsed: "Unparsed", noExact: "This count has no exact filter in this scope.",
    departed: "This definition has departed. Check its connection.", breakdown: "Value breakdown",
    off: "Value charts are off. Ask an admin to review Allow value charts for this definition and connection.",
    unavailable: "Attribute unavailable. Check its registry key, connection and collection quarantine.",
    failed: "Could not load the breakdown. Check the device scope and reload.", pie: "Show pie chart", bars: "Show bars",
    range: (from: string | number, to: string | number) => String(from) + " – " + to,
  },
  attributes: {
    fieldLabels: {} as Record<string, string>,
    search: "Search by label", origin: "Origin", section: "Section", allOrigins: "All origins", allSections: "All sections",
    label: "Label", type: "Type", tracking: "Tracking", trackedOnly: "Tracked only", tracked: "Tracked", untracked: "Not tracked",
    allowCharts: "Allow value charts", chartLabel: (label: string, key: string) => `Allow value charts for ${label} (${key})`,
    origins: { jamf_group: "Group membership", jamf_inventory: "Inventory", jamf_extension_attribute: "Extension attribute" },
    types: { date_time: "Date and time", string: "Text", boolean: "Boolean", integer: "Integer", date: "Date" } as Record<string, string>,
    unknown: "Unknown", departed: "Departed", empty: "No attributes match these filters.",
    loadError: "Could not load attributes. Reload the page to retry.",
    saveError: (key: string) => `Could not confirm chart permission for ${key}. Reload to check its current setting and availability.`
  },
  groupDetail: {
    ambiguous: "The same ID appeared in both Jamf group catalogs. Check the group types in Jamf and rerun the catalog.",
    empty: "The last complete catalog returned no groups of this kind. This is the retained definition.", unreadable: "The last catalog read was incomplete. Check the collection run.",
    jamf: "Open in Jamf Pro", manual: "Static group membership is assigned by hand.", policy: "This is an Addigy policy. A Mac is a member while Addigy assigns the policy to it.", all: "All Macs in scope",
    denied: "Jamf denied a group catalog read. Check the API role on this connection.",
    policyDenied: "Addigy denied the last read of its policies. Check the permissions of this connection's API token.", help: "Group collection troubleshooting (§15)",
    unavailable: "Group unavailable. Check the connection and group ID.", failed: "Could not load the group. Reload and check the device scope.",
    limit: "This scope cannot include another membership condition. Simplify the scope to view these Macs.",
    join: "And/or", noSite: "No site",
  },
  groupList: {
    list: "Group list",
    search: "Search by name",
    kind: "Kind",
    smart: "Smart",
    static: "Static",
    site: "Site ID",
    all: "All",
    emptyOnly: "Only confirmed empty groups in scope",
    sort: "Sort by",
    name: "Name",
    members: "Members",
    notMembers: "Not in",
    unknown: "Unknown",
    criteria: "Criteria",
    changed: "Last definition change",
    rank: "Cost rank",
    noRows: "No groups match these filters.",
    loadError: "Could not load groups. Check the scope and reload the page.",
    departed: "Departed",
  },
  nav: {
    groups: "Groups",
    attributes: "Attributes",
    patchPlans: "Patch Plans",
    overview: "Overview",
    ask: "Ask",
    devices: "Devices",
    applications: "Applications",
    smartGroupCost: "Group cost",
    // #529. `Posture`, not `Risks`: risk is a judgement this product does not make.
    posture: "Posture",
    osPosture: "macOS versions",
    vulnerabilities: "Vulnerabilities",
    compliance: "Compliance",
    // #614. A reference replay, listed for every app:read holder; the page says what it is not.
    patchPolicy: "Patch policy",
    settings: "Settings",
    connections: "Connections",
    featureFlags: "Feature Flags",
    dataSharing: "Data Sharing",
    intelligenceAccess: "Intelligence Access",
    ai: "AI",
    aiActivity: "AI Activity",
    apiTokens: "API Tokens",
    aiConnections: "AI connections",
    accounts: "Accounts",
    myAccount: "My Account",
    destinations: "Destinations",
    changes: "Changes",
    changeTracking: "Change tracking",
    support: "Support"
  },
  // #1247. Headings over the Settings entries. Text only: they are not links or pages.
  navGroups: {
    data: "Fleet data",
    ai: "AI",
    sharing: "Sharing",
    access: "Access",
    system: "System"
  },
  destinations: {
    title: "Destinations",
    description:
      "Where inventory events get delivered — a SIEM, a warehouse ingestion endpoint, or any HTTPS webhook. Every enabled destination gets a copy of every event it's subscribed to, delivered with automatic retry.",
    add: "Add destination",
    name: "Name",
    type: "Type",
    typeGenericWebhook: "Generic webhook",
    typeSplunkHec: "Splunk HTTP Event Collector",
    typeElastic: "Elasticsearch",
    typeRunReveal: "RunReveal",
    httpInfoLabel: "Why HTTP is discouraged",
    httpInfo: "HTTP sends credentials and events without encryption. Prefer HTTPS. Hosts ending in .internal, localhost, 127.0.0.1, and IPv6 loopback ::1 are permitted by the host policy, but HTTP still needs a transport opt-in. In Docker, loopback points to the app container; use host.docker.internal to reach the Docker host.",
    transport: "Transport security",
    requireHttps: "Require HTTPS",
    allowHttp: "Allow HTTP (lab only)",
    inheritTransport: "Use deployment default (legacy)",
    httpWarning: "HTTP sends credentials and events without encryption. Allow only for a trusted lab destination without TLS.",
    inheritHint: "Uses ALLOW_INSECURE_DESTINATION_URL on each delivering container. Choose an explicit setting for consistent behavior across containers.",
    httpLabel: "HTTP · unencrypted",
    url: "URL",
    urlHintSplunk:
      "The full HEC endpoint including the /services/collector path — port 8088 by default. The secret below is the HEC token, and the index is the one that token writes to.",
    urlHintElastic: "Base URL of the cluster — events are POSTed to {url}/{index}/_bulk via the bulk API.",
    urlHintRunReveal: "The ingest URL of your RunReveal webhook source, shown under Source Details. It is a secret: anyone holding it can send events to your source.",
    elasticIndex: "Index",
    elasticIndexHint:
      "Index or data stream to write to. Leave blank for the default, which Elastic's built-in logs-*-* template accepts without setup.",
    elasticApiKey: "API key",
    elasticApiKeyRotate: "New API key",
    elasticApiKeyHint: "The base64 key Elastic shows once at creation — sent as Authorization: ApiKey.",
    authType: "Authentication",
    authNone: "None",
    authBearer: "Bearer token",
    authHeader: "Custom header",
    authHeaderName: "Header name",
    authSecret: "Secret",
    authSecretRotate: "New secret",
    authSecretPlaceholder: "Leave blank to keep the current secret",
    enabled: "Enabled",
    enabledLabel: "Enabled",
    disabledLabel: "Disabled",
    save: "Save",
    saving: "Saving…",
    cancel: "Cancel",
    edit: "Edit",
    enable: "Enable",
    disable: "Disable",
    delete: "Delete",
    deleteConfirm: "Delete this destination?",
    confirm: "Confirm",
    tableName: "Name",
    tableType: "Type",
    tableUrl: "URL",
    tableStatus: "Status",
    tableLastActivity: "Last activity",
    neverDelivered: "Nothing delivered yet",
    lastFailed: (when: string) => `Failed ${when}`,
    test: "Test",
    testing: "Testing…",
    testDelivered: "Delivered — the destination accepted a test event.",
    testRefused: (detail: string) => `Test delivery refused: ${detail}`,
    testStatus: (code: number) => `HTTP ${code}`,
    testNoStatus: "No HTTP status — the request failed before the destination answered.",
    errorTesting: "Could not run the test. The app could not reach the destination at all.",
    pendingDeliveries: (count: number) => `${count} queued`,
    failedDeliveries: (count: number) => `${count} gave up`,
    // The deadline the redrive is decided against (#469), beside the count it applies to:
    // the oldest dead letter's event is purged one retention window after it was produced,
    // and a redrive cannot reach what the purge took.
    deadLetterExpiry: (when: string) => `oldest expires ${when}`,
    // The redrive (#91): a dead letter is a delivery that spent its ten attempts, and it
    // waits for an operator rather than for the next sweep. Re-sending is at-least-once,
    // and the confirm says so.
    redrive: (count: number) => `Redrive ${count}`,
    redriveConfirm: (count: number, name: string, expires: string | null) => {
      const letters = count === 1 ? "1 dead letter" : `${count} dead letters`;
      const deadline = !expires
        ? ""
        : count === 1
          ? ` It expires ${expires} — after that a redrive cannot reach it.`
          : ` The oldest expires ${expires} — after that a redrive cannot reach them.`;
      return `Redrive ${letters} to ${name}.${deadline} Events the destination already received will arrive again.`;
    },
    redriveQueued: (count: number) => `${count} queued again for delivery`,
    errorRedriving: "Could not queue the redrive.",
    // Queue depth (#468), above the list and only when there is something to say. Held
    // events have no delivery row, so no destination row can count them.
    heldEvents: (count: number, expires: string) =>
      `${count === 1 ? "1 event" : `${count} events`} held — no enabled destination. The oldest expires ${expires}.`,
    deadLetters: (count: number, days: number) =>
      `${count} dead ${count === 1 ? "letter" : "letters"} · oldest expires ${days === 0 ? "today" : `in ${days} ${days === 1 ? "day" : "days"}`}`,
    // And when that read fails, the one thing silence would be mistaken for: missing, not zero.
    queueUnreadable:
      "Could not read the queue depth — the held and dead-letter counts are missing, not zero. Reload, or call GET /api/outbox directly.",
    loading: "Loading destinations…",
    empty: "No destinations configured yet.",
    errorLoading: "Destinations could not be read. Any rows shown may be out of date. Check that LoonInspect is running and try again.",
    retry: "Reload destinations",
    errorCreating: "Could not create the destination.",
    errorUpdating: "Could not update the destination.",
    errorDeleting: "Could not delete the destination."
  },
  accounts: {
    title: "Accounts",
    description: "Operators who can sign in to LoonInspect. Not the same as the people who own devices in Jamf.",
    addAccount: "Add account",
    displayName: "Display name",
    email: "Email",
    initialPassword: "Initial password",
    passwordHint:
      "At least 12 characters. There is no email delivery, so pass this to them yourself — they can change it under My Account.",
    roles: "Roles",
    create: "Create account",
    creating: "Creating…",
    cancel: "Cancel",
    tableName: "Name",
    tableRoles: "Roles",
    tableStatus: "Status",
    tableLastLogin: "Last login",
    active: "Active",
    disabled: "Disabled",
    disable: "Disable",
    enable: "Enable",
    resetPassword: "Reset password",
    newPassword: "New password",
    confirm: "Confirm",
    you: "you",
    breakGlass: "break-glass",
    breakGlassHint: "Keeps local password sign-in even if an identity provider is ever made mandatory (none is configured today). Every login by this account is logged at high severity.",
    cannotDisableSelf: "You cannot disable your own account.",
    cannotResetSelf: "Change your own password under My Account, which asks for the current one.",
    disableHint:
      "Disabling an account immediately revokes its sessions and API tokens. Accounts are never deleted, so past audit records stay attributable.",
    loading: "Loading accounts…",
    errorLoading: "Could not load accounts.",
    errorCreating: "Could not create the account.",
    errorUpdating: "Could not update the account.",
    errorResetting: "Could not reset the password.",
    removeFactor: "Remove second factor", errorRemovingFactor: "Could not remove the second factor.",
    removeFactorConfirm: (email: string) => `Remove the second factor of ${email}? Every session of that account is signed out.`,
    // Every passkey of another account at once (#955), the way its second factor goes.
    removePasskeys: (count: number) => (count === 1 ? "Remove passkey" : `Remove ${count} passkeys`),
    errorRemovingPasskeys: "Could not remove the passkeys.",
    removePasskeysConfirm: (email: string) =>
      `Remove every passkey of ${email}? Every session of that account is signed out, and it signs in with its password.`,
    // A reset removes them too (ruled 2026-12-09): said beside the new password, before Confirm.
    resetRemovesPasskeys: (count: number) =>
      count === 1
        ? "Resetting also removes this account's passkey. Its owner adds it again under My Account."
        : `Resetting also removes this account's ${count} passkeys. Its owner adds them again under My Account.`,
    mfaPolicy: {
      title: "Two-step sign-in policy", loading: "Reading the policy…", failed: "Could not change the policy.",
      description: "Who must sign in with a passkey, or type a six-digit code from an authenticator app after the password. Break-glass accounts are never asked.",
      unreadable: "The policy could not be read, which is not the same as off. Reload the page.",
      names: { off: "Off", admins: "Administrators", everyone: "Everyone" },
      confirm: {
        off: "Turn it off? Nobody is held on My Account any more; accounts that set up two-step sign-in keep signing in with a code.",
        admins: "Require it of administrators? From their next request, every administrator without two-step sign-in, yourself included, can open only My Account until they set it up.",
        everyone: "Require it of everyone? From their next request, every account without two-step sign-in, yours included, can open only My Account until it is set up."
      }
    }
  },
  myAccount: {
    title: "My Account",
    description: "Your profile, password, two-step sign-in and passkeys.",
    name: "Name",
    email: "Email",
    roles: "Roles",
    build: "Build",
    changePassword: "Change password",
    changing: "Changing…",
    currentPassword: "Current password",
    newPassword: "New password",
    confirmPassword: "Confirm new password",
    changed: "Password changed.",
    mismatch: "The new passwords don't match.",
    wrongCurrent: "Your current password is incorrect.",
    errorChanging: "Could not change the password.",
    sessionsHint:
      "Changing your password signs out your other sessions. API tokens keep working — revoke those separately if you need to.",
    // The enrolment gate's own sentence (#653), word for word, as docs/troubleshooting.md §20 step 5 quotes it.
    held: "Your administrator requires two-step sign-in for this account. Sign in again with your existing factor, or set one up here if this is your first.",
    // Two-step sign-in (#653). A refusal shows the server's sentence; `failed` is for an answer that never came.
    twoStep: {
      title: "Two-step sign-in",
      loading: "Checking two-step sign-in…",
      unreadable: "Whether two-step sign-in is on for this account could not be read, which is not the same as off. Reload the page; if it keeps happening, LoonInspect is not answering, and Settings › Support says where to report that.",
      off: "Off. When it is on, signing in asks for a six-digit code from an authenticator app after your password, so a stolen password alone cannot open this account.",
      pending: "Off: set-up was started and not finished. Setting up again shows a new QR code; delete any LoonInspect entry the earlier one left in your authenticator app.",
      onSince: (date: string) => `On since ${date}.`,
      codesLeft: (count: number) => (count === 1 ? "1 recovery code remaining." : `${count} recovery codes remaining.`),
      setUp: "Set up", starting: "Starting…", confirm: "Turn on", confirming: "Checking…", cancel: "Cancel",
      scan: "Scan this QR code with the authenticator app on your phone.",
      qrTitle: "QR code for your authenticator app",
      manual: "Cannot scan it? Type this key into the app instead:",
      codeLabel: "Then type the six-digit code the app shows",
      failed: "LoonInspect's answer did not arrive or could not be read. Reload the page to see whether two-step sign-in is on, then try again.",
      codesTitle: "Two-step sign-in is on. Save your recovery codes now.",
      codesOnce: "Each code signs you in once without your phone. They are shown only this once and never again, so keep them somewhere safe, such as a password manager.",
      copy: "Copy", copied: "Copied", saved: "I have saved these",
      copyRefused: "This browser refused to copy. Select the codes above and copy them yourself.",
      renew: "New recovery codes", renewSubmit: "Replace my codes",
      renewLabel: "Ten new codes replace every earlier one, used or not. Type the six-digit code your authenticator app shows now"
    },
    // Passkeys (#955). A refusal the server words is shown as it came; the browser's own endings are auth.passkeys'.
    passkeys: {
      title: "Passkeys",
      description:
        "A passkey signs you in by itself, with your fingerprint, face or device password, where you would type the password. It works only at the host it was made at. Your password keeps working.",
      loading: "Reading your passkeys…",
      unreadable: "Your passkeys could not be read, which is not the same as having none. Reload the page.",
      none: "No passkeys yet.",
      worksAt: (host: string) => `Works at ${host}`,
      notHere: (host: string) => `Not offered at this address: it works only at ${host}.`,
      added: (date: string) => `Added ${date}`,
      lastUsed: (date: string) => `Last signed in ${date}`,
      neverUsed: "Not used to sign in yet",
      add: "Add a passkey",
      adding: "Waiting for your device…",
      cancel: "Cancel",
      nameLabel: "Name",
      nameHelp: "For you to tell them apart, such as the device or password manager that holds it.",
      passwordLabel: "Current password",
      addedNotice: (name: string) => `${name} is added. Next time, choose it on the sign-in page.`,
      remove: "Remove",
      removeConfirm: (name: string) =>
        `Remove ${name}? Every session it signed in ends, this one included if it did. Your password keeps working.`,
      ipAddress: (origin: string, localhost: string) =>
        `No passkey can be added or used at ${origin}: it is an IP address, and a passkey is bound to a host name. Open LoonInspect at its host name over HTTPS, with a certificate this browser trusts, or at ${localhost} on the machine it runs on.`,
      plainHttp: (origin: string, localhost: string) =>
        `No passkey can be added or used at ${origin}: browsers offer passkeys only over HTTPS, or over plain HTTP at localhost. Serve LoonInspect over HTTPS at this host name, with a certificate this browser trusts, or open ${localhost} on the machine it runs on.`,
      browser:
        "This browser lacks the WebAuthn methods needed here. Update the browser or sign in with your password.",
      heldExisting: "Sign out and sign in with your existing passkey. If you lost it, ask another administrator to reset your passkeys.",
      held: "If you already use an authenticator code, sign out and sign in with it. Otherwise, you can add your first passkey here.",
      failed: "LoonInspect's answer did not arrive or could not be read. Reload the page to see your passkeys, then try again."
    }
  },
  support: {
    title: "Support",
    description:
      "Two places to ask for help with LoonInspect — and one thing that goes to neither of them. Nothing here files a ticket for you: LoonInspect is self-hosted, and a report is something you write and send yourself.",
    macApp: "LoonInspect.app",
    appVersion: "App version",
    appBuild: "App build",
    backendBuild: "Backend build",
    notRecorded: "Not recorded",
    appIdentityUnavailable: "This package did not record its full app identity. Open LoonInspect → About LoonInspect for the app version and build, and include those with the backend build in your report.",
    buildHeading: "Start with the build you're running",
    buildHelp:
      "The build string of this instance. Paste it into whatever you write — it is the first thing anyone reading a report has to ask for, and it is the difference between an answer and a round trip.",
    buildUnavailable:
      "Not read yet. Check that LoonInspect is running, then reopen Support. If it stays blank, include the version from About LoonInspect or your container image tag in the report.",
    copy: "Copy",
    copied: "Copied",
    siteHeading: "Website and Field Notes",
    siteBody:
      "The product site carries the Field Notes: how to run LoonInspect, connect it, and set up what it talks to. Read there first for anything that is a setup question rather than a bug.",
    siteOpen: "Open loonsec.io",
    docsOpen: "Open the Field Notes",
    githubHeading: "GitHub",
    githubBody: (repo: string) =>
      `Bugs, questions and feature requests go to the issue tracker on ${repo}. Search what is already open first — a documented issue often has the workaround attached — then file one if yours isn't there.`,
    githubInclude:
      "A useful report is the build string above, what you expected, what happened instead, and how to get back to it. Leave out device names, serial numbers, hostnames and email addresses. A screenshot of LoonInspect is largely made of those — the Devices table is hostnames and serial numbers, and your own name sits in the top bar — so crop or black them out before you attach one.",
    githubBrowse: "Browse issues",
    githubOpen: "Open an issue",
    slackHeading: "MacAdmins Slack",
    slackBody: (channel: string) =>
      `${channel} is the community channel: how other people have set something up, whether a behaviour is expected, and the questions that are not a bug report yet. It's a conversation, not a queue — nobody is on call.`,
    slackSignupNote: (channel: string) =>
      `MacAdmins Slack is a separate community with its own signup. Already in that workspace? The channel link opens ${channel} directly. If not, join first — the channel link cannot let you in on its own.`,
    slackJoin: "Join MacAdmins Slack",
    slackOpenChannel: (channel: string) => `Open ${channel}`,
    securityHeading: "Found a vulnerability? Report it privately.",
    securityBody:
      "A security finding never goes in a public issue. Report it privately through GitHub's private vulnerability reporting on this repository — Security → Report a vulnerability. That reaches the maintainer directly and keeps the report out of public view while a fix is prepared.",
    securityFallback: (email: string, channel: string) =>
      `If that form is unavailable to you, email ${email} instead. Not ${channel} either: everyone in that workspace can read it.`,
    securityReport: "Report a vulnerability privately",
    securityPolicy: "Read the security policy",
    privacyNote:
      "This page sends nothing anywhere. It reads the build string and the update check's answer from your own instance and draws links out; there is no telemetry on it, and no report leaves this browser unless you write one yourself.",
    // Settings › Support › Updates (#407): every state of the update check, the reason
    // when it could not answer, and the upgrade for a compose install, dump first.
    updates: {
      heading: "Updates",
      help: "About once a day this instance asks LoonSec's update service whether a newer release exists. The request carries the keys shown below, five at most, and nothing else: no instance identifier and no inventory. LoonSec keeps tallies by release, kind and stage, with no record of a single check and no address. UPDATE_CHECK=false asks nothing, and an UPDATE_CHECK_URL naming a GitHub-shaped address keeps the notice and is not counted. Updating happens on the host; nothing here runs anything.",
      loading: "Reading the update check…",
      errorLoading: "Could not read the update check from this instance.",
      thisBuild: "This build",
      latestRelease: "Latest release",
      lastChecked: "Last checked",
      notChecked: "Not checked",
      noneYet: "None named yet",
      available: (tag: string) => `${tag} is available, and this build does not contain it.`,
      availableUntagged: "A newer release is available, and this build does not contain it.",
      current: (tag: string) => `Up to date: this build contains ${tag}.`,
      currentUntagged: "Up to date: this build contains the latest release.",
      unknownNoReason: "The check could not answer, and did not say why.",
      // One sentence per reason: what happened, then the next check.
      reasons: {
        disabled:
          "Checking is off: UPDATE_CHECK=false is set for this container, so nothing is asked and no notice appears. To turn it on, remove that line from the .env file beside docker-compose.yml and run docker compose up -d.",
        dev_build:
          "This build asks nothing. It is a development build, with no build stamp; or it is an image built without GIT_SHA, and UPDATE_CHECK_URL names a GitHub-shaped address, which compares commits where LoonSec's update service needs none. The steps below build with the commit stamped.",
        not_checked:
          "No check of this build has run yet. A new instance's first check, and the first after updating from a release before v1.2.0, is owed at a moment drawn at random within the 24 hours that follow; with UPDATE_CHECK_URL naming a GitHub-shaped provider, an updated or rebuilt build also waits for the next check, less than a day away. Only a container with the scheduler on asks; one started with SCHEDULER_ENABLED=false never does.",
        unreachable:
          "The update check got no answer it could read: its provider could not be reached, or something else answered in its place, such as a proxy or a sign-in page, and it asks again an hour later. When LoonSec's update service answered and only the release it named could not be read, Latest release shows that name and the next daily check asks again. Check that this container can reach api.next.loonsec.io over HTTPS, or the host UPDATE_CHECK_URL names. One cause is an UPDATE_CHECK_URL that cannot be read as an address: Host, below, then names UPDATE_CHECK_URL's unreadable address, as the container's update check on line does at startup.",
        refused:
          "The provider refused the check: LoonSec's update service at its limit, or GitHub, whose unauthenticated requests are limited to 60 an hour per address, shared by every instance behind it. The check tries again an hour later.",
        no_release:
          "No release named yet: LoonSec's update service has read no published release yet, or, from a GitHub-shaped address, none has been published. main is staging, and only a published release is compared against, so there is nothing to be behind. The next daily check asks again.",
        unknown_commit:
          "GitHub does not know this build's commit, so whether it contains the latest release cannot be said. A local or forked build is never compared; build from a release tag to be compared.",
        managed:
          "Checking is off: UPDATE_AUTHORITY=mdm says an organization installs this instance's updates, so nothing is asked and no notice appears, whatever UPDATE_CHECK says. Ask whoever runs this instance for a newer release."
      } satisfies Record<UpdateReason, string>,
      // What the check sends, to whom and when (#819), read from this instance: opening the block asks no one.
      sends: {
        heading: "What the check sends",
        host: "Host",
        unreadableHost: "UPDATE_CHECK_URL's unreadable address",
        shape: {
          loonsec: "In the shape of LoonSec's update service: one POST, carrying the next body below.",
          github: "A GitHub-shaped address: two GETs and no body, as v1.1.0 asks. Not counted."
        },
        nextCheck: "Next check",
        owedNow: "Owed now: the scheduler asks it within a minute. If this stays in the past, no process runs the scheduler, or the container log says update check could not run.",
        lastSent: "The last check sent",
        nextSends: "The next check would send",
        none: {
          not_sent: "Nothing yet: no check has been sent.",
          sent_none: "No body: the last check asked a GitHub-shaped address, which takes none.",
          github: "No body: a GitHub-shaped address takes none.",
          off: "Nothing: the check is off (UPDATE_CHECK=false).",
          managed: "Nothing: an organization installs this instance's updates (UPDATE_AUTHORITY=mdm).",
          dev_build: "Nothing: this build asks nothing.",
          not_drawn: "Not drawn yet: the scheduler draws it at its next look, within a minute. A container started with SCHEDULER_ENABLED=false never asks."
        } satisfies Record<Unsent, string>
      },
      stepsHeading: "Updating a Docker Compose install",
      stepsIntro:
        "On the host, in the directory with docker-compose.yml. The first line is the backup: if the older image cannot start on the upgraded database, this dump is a way back.",
      tagPlaceholder: "Replace <tag> with the release to install, from the list of releases.",
      releasesPage: "Releases",
      rollback:
        "Back to v1.1.0 or any later release, going back one release is an image swap: start the older release on the same volume, with no downgrade. Going back further than the newer release allows, or to v1.0.0, needs the downgrade, run from the newer image first.",
      rollbackLink: "Rollback, step by step",
      selfHostedOnly: "These steps are for an install you run yourself with Docker Compose.",
      // LoonInspect.app, whose `kind` is mac-app (#820): its own steps, docs/macos-app.md › Updates, and its own words
      // wherever the container's above are false for it ("this container", .env, docker compose). The rest hold as they are.
      app: {
        help: "About once a day this instance asks LoonSec's update service whether a newer release exists. The request carries the keys shown below, five at most, and nothing else: no instance identifier and no inventory. LoonSec keeps tallies by release, kind and stage, with no record of a single check and no address. LoonInspect › Check for Updates Daily turns it off, and the app asks only while it is open and this Mac is awake.",
        // #1088: what this page can do about an update, as the shell says it (window.looninspectCanUpdate).
        here: {
          can: "In this window, Check for Updates… below asks the app as LoonInspect › Check for Updates… does, and sends it no version and no address: the app reads its signed update feed, and what that feed offers is what can be installed.",
          cannot: "This version cannot install updates itself: its updater is off, and logs/shell.log says why in its in-app update: off line. Take the newer disk image by hand, with the steps below; a version whose LoonInspect menu has Check for Updates… installs later releases from its own window.",
          browser: "Updates are installed from LoonInspect's own window. Open the app, or follow the steps below."
        } satisfies Record<UpdateHere, string>,
        // The finding's sentence (docs/spikes/macos-in-app-update.md), once the app says its check found nothing newer.
        notOffered: (tag: string | null) =>
          `LoonSec's update service names ${tag ?? "a newer release"}, and the signed feed does not offer it for the Mac app yet, so there is nothing to install from here. The feed decides what this app installs.`,
        lastUpdate: {
          installed: (at: string, asked: string, from: string) => `The update of ${at} installed ${asked} in place of ${from}.`,
          notInstalled: (at: string, from: string, asked: string, now: string) =>
            `The update of ${at} set out to replace ${from} with ${asked}, and this is ${now}: it was not installed. logs/shell.log says why in its in-app update: lines (troubleshooting.md §51).`,
          none: "This launch did not follow an update. LoonInspect tells this page what an update did once, in the launch after it; logs/shell.log keeps every in-app update: line."
        },
        reasons: {
          disabled:
            "Checking is off: LoonInspect › Check for Updates Daily has no check mark, or UPDATE_CHECK is set in the app's environment, so nothing is asked and no notice appears. To turn it on, choose Check for Updates Daily in the LoonInspect menu; while it is dimmed, the environment decides. logs/shell.log says which at every start (troubleshooting.md §25 step 9).",
          dev_build:
            "This build asks nothing: it is a development build, with no build stamp. macos/scripts/build-app.sh stamps every app it builds; the release's disk image, in the steps below, carries one.",
          not_checked:
            "No check of this build has run yet. A new instance's first check, and the first after updating from a release before v1.2.0, is owed at a moment drawn at random within the 24 hours that follow; with UPDATE_CHECK_URL naming a GitHub-shaped provider, an updated or rebuilt build also waits for the next check, less than a day away. The app asks only while it is open and this Mac is awake: a check that came due while it was quit or asleep is asked once it runs again.",
          unreachable:
            "The update check got no answer it could read: its provider could not be reached, or something else answered in its place, such as a proxy or a sign-in page, and it asks again an hour later. When LoonSec's update service answered and only the release it named could not be read, Latest release shows that name and the next daily check asks again. Check that this Mac can reach api.next.loonsec.io over HTTPS, or the host UPDATE_CHECK_URL names. One cause is an UPDATE_CHECK_URL that cannot be read as an address: Host, below, then names UPDATE_CHECK_URL's unreadable address, as the update check on line in logs/backend.log does at startup."
        } satisfies Partial<Record<UpdateReason, string>>,
        sends: {
          owedNow: "Owed now: the scheduler asks it within a minute. If this stays in the past, no process runs the scheduler, or logs/backend.log says update check could not run.",
          none: { not_drawn: "Not drawn yet: the scheduler draws it at its next look, within a minute." } satisfies Partial<Record<Unsent, string>>
        },
        stepsHeading: "Updating LoonInspect.app",
        stepsIntro:
          "By hand, on this Mac, with the newer release's disk image. The backup is a copy of ~/Library/Application Support/LoonInspect/pgdata, made after step 1 while LoonInspect is quit: if the older app cannot start on the updated database, that copy is a way back.",
        steps: [
          "Quit LoonInspect, from the menu or with ⌘Q. Closing the window is not quitting: the local server keeps running, and the app must not be replaced under it.",
          "Open the newer disk image and drag LoonInspect onto Applications, replacing the old app.",
          "Open it. Its first launch runs the newer release's migrations before the window loads."
        ],
        releasePage: "The release's page, with its disk image",
        // What LoonInspect › Check for Updates… sends, and to whom, said before it is sent (#819's rule, #1087).
        inApp:
          "In a version whose LoonInspect menu has Check for Updates…, choosing it reads the app's signed update feed, and installing downloads the update: requests to github.com, which hands the files over from release-assets.githubusercontent.com, each carrying User-Agent: LoonInspect/<version> Sparkle/<version> and Accept-Language, and no identifier of LoonInspect's. Only a person choosing Check for Updates… sends them, from the LoonInspect menu or from this page in the app's own window, with Check for Updates Daily off too; nothing in the app sends them on its own. github.com sets cookies of its own, two of them for a year, and the app sends them back with each later request to github.com; the address it hands over carries GitHub's signed query string. What is installed is what LoonSec's update key verifies, and it goes in when LoonInspect quits.",
        rollback:
          "Stepping back is the same steps with the older disk image. An older app that finds a database a newer one migrated starts when the newer release recorded that the older can read it, and otherwise refuses, naming both releases: then put the newer app back, or restore the copy of pgdata.",
        rollbackLink: "Updates and stepping back, in the app's guide",
        selfHostedOnly: "These steps are for LoonInspect.app on this Mac, and work for every version of it. Replacing the app keeps its data, its keychain items and its settings, which live outside it.",
        // A configuration profile's UpdateAuthority MDM (#1115): who updates the app, and the next step, in place of the
        // check's help, its reason and the steps by hand, which would put a second copy beside the one IT installed.
        managed: {
          help: "Your organization manages LoonInspect's updates on this Mac with a configuration profile. While the profile is installed, this instance asks LoonSec's update service nothing, Check for Updates Daily stays off, and LoonInspect does not check for, download or install updates itself.",
          reason:
            "Your organization installs LoonInspect's updates on this Mac, so nothing is asked and no notice appears. For a newer version, ask your IT team, or look for LoonInspect in your organization's Self Service app.",
          heading: "Updating LoonInspect on a managed Mac",
          steps:
            "Your IT team updates LoonInspect through your organization's device management. Replacing the app by hand, or installing a second copy, works around that, so ask them first. Once the profile is removed, quit LoonInspect and open it again: Check for Updates Daily and Check for Updates… then work as before."
        }
      }
    },
    storage: {
      heading: "Storage",
      help: "What the database holds, table by table: how much each takes, roughly how many rows, and the clock each one is on. The record — devices, apps, the observation ledger, the change log — is kept for ever unless a setting says otherwise; the machinery around it is pruned on a clock.",
      loading: "Reading the table sizes…",
      errorLoading: "Could not read the table sizes from this instance.",
      database: (size: string, when: string) => `This database: ${size}, as of ${when}.`,
      colTable: "Table",
      colRows: "Rows (estimate)",
      colSize: "On disk",
      colKept: "Kept",
      recordHeading: "The record",
      recordHelp: "kept for ever unless you say otherwise",
      machineryHeading: "The machinery",
      machineryHelp: "pruned on a clock",
      forever: "For ever",
      days: (n: number) => `${n} days`,
      bySetting: (setting: string) => `set by ${setting}`,
      boundBy: (setting: string) => `until ${setting} is set`,
      absent: "Not in this database",
      qualifiers: {
        observation_spans: "The evidence every change is derived from; no clock by design (KNOWN_ISSUES §2).",
        observation_sections: "Part of the ledger; no clock by design (KNOWN_ISSUES §2).",
        observation_entries: "Part of the ledger; no clock by design (KNOWN_ISSUES §2).",
        observation_apertures: "Part of the ledger; no clock by design (KNOWN_ISSUES §2).",
        device_changes: "About 500 bytes a row; KNOWN_ISSUES §1 prices a year at your fleet size.",
        event_outbox: "30 days for an event whose delivery dead-lettered.",
        outbox_deliveries: "One row per event per destination; goes with its event.",
        alerts: "Closed alerts only; an open one is never purged.",
        share_log: "Pruned on write.",
        inventory_summary_jobs: "Finished jobs and cached prose.",
        inventory_summary_metrics: "25 hours of counters.",
        submission_cases: "The URL, text and contact are cleared 90 days after a case closes; the row stays.",
        sessions: "A day after they expire or are revoked, hourly."
      } as Record<string, string>,
      note: "Sizes are Postgres's own — heap, indexes and TOAST together — for this database and every tenant in it; rows are the planner's estimate since the last VACUUM or ANALYZE. A purge frees pages for reuse and does not give disk back (KNOWN_ISSUES §1). The audit log is a file on the data volume, not a table, and is not counted here."
    },
    // #614: the state of LoonSec's patch-policy document on this instance. Each state's sentence
    // is the backend's own (`app.core.patch_policy_feed`), word for word, and
    // `backend/tests/test_patch_policy_feed.py` holds the two together; docs/troubleshooting.md
    // §32 walks each one.
    patchPolicyFeed: {
      heading: "LoonSec patch-policy data",
      help: "LoonSec's patch-policy reference document: one file for every app LoonSec references, received with the daily data-sharing exchange this organization already makes, or read from PATCH_POLICY_FEED_FILE on an instance with no network, and held on this instance. It comes only to an organization that shares data, and receiving it adds nothing to what the exchange sends.",
      loading: "Reading the patch-policy data's state…",
      errorLoading: "The patch-policy data's state could not be read from this instance.",
      states: {
        tier_off: "This organization does not share data with LoonSec, so it does not receive LoonSec's patch-policy data. Settings › Data Sharing.",
        never: "LoonSec's patch-policy data has not arrived on this instance yet. It rides the daily data-sharing exchange; Settings › Data Sharing shows the last exchange.",
        neverFile: "LoonSec's patch-policy data has not been read from PATCH_POLICY_FEED_FILE yet. The file is read at startup and again whenever it changes; the container log says what was found.",
        current: (asOf: string) => `Showing LoonSec's patch-policy data dated ${asOf}.`,
        stale: (asOf: string, until: string) => `Showing patch-policy data dated ${asOf}, more than three days old; the walk ends ${until}.`,
        // The two causes when the exchange said when LoonSec's publisher last finished a build: still
        // running (within three days) over NVD data that has not advanced, or stopped.
        staleRunning: (asOf: string, builtAt: string, until: string) =>
          `Showing patch-policy data dated ${asOf}, more than three days old: LoonSec's publisher last ran on ${builtAt}, but its NVD data has not advanced since ${asOf}, and the walk ends ${until}.`,
        staleStopped: (asOf: string, builtAt: string, until: string) =>
          `Showing patch-policy data dated ${asOf}, more than three days old: LoonSec's publisher last ran on ${builtAt}, more than three days ago, and the walk ends ${until}.`,
        not_published: "LoonSec's last exchange carried no patch-policy data. Nothing on this instance is wrong; report it if it lasts a day.",
        algorithm_unknown: (reads: string, published: string) => `This build reads ${reads}; LoonSec's last exchange named only ${published}. If the next exchange names the same, update LoonInspect.`,
        // The same state when every algorithm named is older than this build's (patch_walk/1 is never
        // published, ruled 2026-11-27): no update can reach that data, so the sentence says not to.
        algorithmOlder: (reads: string, published: string) =>
          `This build reads ${reads}; LoonSec's last exchange named only ${published}, which older builds read. Nothing on this instance needs updating; report it if it lasts a day.`,
        downloadFailed: (host: string, reason: string) => `The patch-policy file could not be downloaded from ${host}: ${reason}.`,
        readFailed: (path: string, reason: string) => `The patch-policy file could not be read from ${path}: ${reason}.`,
        invalid: (reason: string) => `LoonSec's patch-policy data failed its check (${reason}), so it was not stored.`
      },
      showingCopy: (asOf: string) => `Showing the copy dated ${asOf}.`,
      stillUsed: (asOf: string) => `The copy dated ${asOf} is still used.`,
      noCopy: "This instance holds no copy yet.",
      anotherAlgorithm: "other algorithms",
      exchangeLink: "the exchange's link",
      held: (docId: string, received: string) => `Document ${docId}…, received ${received}.`,
      attempted: (when: string, where: string) => `Last attempt ${when}, from ${where}.`,
      fromExchange: "the data-sharing exchange",
      fromFile: "PATCH_POLICY_FEED_FILE"
    }
  },
  apiTokens: {
    title: "API Tokens",
    aiConnectionsHint: "For Codex or Claude, create a scoped connection in",
    description:
      "Personal tokens for non-browser clients — scripts, CI, and native clients. A token can never do more than your account can.",
    name: "Name",
    namePlaceholder: "macOS client on my laptop",
    expiry: "Expires in (days)",
    expiryPlaceholder: "Leave blank for no expiry",
    scopes: "Scopes",
    scopesHint:
      "Select none to inherit your account's permissions. Selecting some narrows the token to just those.",
    create: "Create token",
    creating: "Creating…",
    createdTitle: "Token created",
    createdWarning: "Copy it now — this is the only time it will be shown.",
    copy: "Copy",
    copied: "Copied",
    dismiss: "Done",
    tableName: "Name",
    tableScopes: "Scopes",
    tableCreated: "Created",
    tableExpires: "Expires",
    tableLastUsed: "Last used",
    revoke: "Revoke",
    revoking: "Revoking…",
    inheritAll: "Inherits account",
    never: "Never",
    loading: "Loading tokens…",
    empty: "No tokens yet.",
    errorLoading: "Could not load tokens.",
    errorCreating: "Could not create the token.",
    errorRevoking: "Could not revoke the token."
  },
  overview: {
    eyebrow: "LoonInspect",
    title: "Overview",

    // Patch laggards, below the fold (#110). Words for every empty state, never a bare
    // numeral, and "no catalog" kept apart from "nobody behind" — different facts.
    // The hygiene tiles (#109): fixed thresholds, each tile a saved search, and words for
    // every zero — "No unmanaged devices", never a bare numeral.
    hygiene: {
      staleTitle: (days: number) => `No check-in for ${days} days or more`,
      staleCount: (n: number) => `${n} ${n === 1 ? "device" : "devices"}`,
      staleNone: (days: number) => `Every device has checked in within ${days} days`,
      unmanagedTitle: "Unmanaged",
      unmanagedCount: (n: number) => `${n} unmanaged ${n === 1 ? "device" : "devices"}`,
      unmanagedNone: "No unmanaged devices",
      coverageTitle: "Jamf Patch coverage",
      coverageCount: (onLatest: number, total: number, percent: number) =>
        `${onLatest} of ${total} matched installs on latest (${percent}%)`,
      coverageNone: "No install is matched to a Jamf Patch title yet",
      failed: "Could not load"
    },
    // The recent-runs table (#109), fed by the page of runs the hero already fetched.
    recentRuns: {
      title: "Recent runs",
      empty: "No runs yet.",
      webhooksToday: (n: number) => `Webhook sweeps today: ${n}`,
      // A floor, not a count: the rows in hand never reached back past midnight.
      webhooksTodayAtLeast: (n: number, of: number) => `Webhook sweeps today: at least ${n} (of the last ${of} runs)`,
      colTrigger: "Trigger",
      colStatus: "Status",
      colWindow: "Window (UTC)",
      colDevices: "Devices",
      colDuration: "Duration",
      colActor: "Actor",
      triggerSweep: "Sweep",
      triggerManual: "Manual",
      triggerWebhook: "Webhook",
      statusRunning: "Running",
      statusSucceeded: "Finished",
      statusFailed: "Failed",
      statusInterrupted: "Interrupted"
    },
    laggards: {
      title: "Patch laggards",
      help: "Jamf Patch titles with the most devices behind their current version.",
      all: "All titles",
      row: (behind: number, devices: number, onLatest: number, latest: string) =>
        `${behind} behind · ${devices} ${devices === 1 ? "device" : "devices"}, ${onLatest} on latest ${latest}`,
      nobodyBehind: "Every device with a matched title is on its current version.",
      noCatalog: "No Jamf Patch catalog yet — it arrives with the first catalog sync.",
      failed: "Could not load the patch catalog."
    },

    // The setup stepper (#104): the state every new pod opens in, checked off from
    // real endpoint state rather than from anything remembered in the browser.
    setupEyebrow: "Getting started",
    setupTitle: "Get your fleet into Splunk",
    promise: "Your fleet inventory: 40,000 devices in about 10 minutes.",
    stepLabel: (step: number) => `Step ${step}`,
    stepOptional: "Optional",
    stepDone: "Done",
    step1Title: "Connect Jamf Pro",
    step1Body: "Point LoonInspect at your Jamf Pro server and give it read-only API credentials.",
    step1Action: "Add a connection",
    step2Title: "Run your first sync",
    step2Body:
      "The first sweep pulls every device, group and application into this pod. It becomes the baseline every later change is measured against.",
    step2Action: "Start the first sync",
    step3Title: "Send it to Splunk",
    step3Body:
      "Add a Splunk HEC destination and everything LoonInspect records is forwarded as it happens. You can do this later.",
    step3Action: "Add a destination",

    // The hero while a full sync is in flight.
    firstSyncTitle: "First sync in progress",
    syncTitle: "Sync in progress",
    syncFailedTitle: "Sync failed",
    elapsedLabel: "Elapsed",
    devicesLabel: "Devices",
    groupsLabel: "Groups",
    engineLog: "Engine log",
    openConnection: "Open the connection",

    // The settled line the hero leaves behind.
    baselineEstablished: (utc: string) => `Baseline established ${utc}`,
    runPrefix: "run",
    // Grouped in this language's own convention rather than the browser's: a German
    // reader on an en-US browser should still see 40.128, and vice versa.
    baselineCounts: (devices: number, groups: number, duration: string) =>
      `${devices.toLocaleString("en-US")} device${devices === 1 ? "" : "s"}, ` +
      `${groups.toLocaleString("en-US")} group${groups === 1 ? "" : "s"} in ${duration}`,
    seeYourFleet: "See your fleet",

    // Needs attention (#106): the action list, and the dated all-clear line that is the
    // product's attestation when there is nothing on it. Every string here is a
    // template and stays one — no AI prose ever writes the green line (docs/v-never.md).
    attention: {
      title: "Needs attention",
      loading: "Checking…",
      allClear: (clock: string) => `Nothing needs your attention · checked ${clock}`,
      checked: (clock: string) => `checked ${clock}`,
      // Every check denied. Not an all-clear and not an error: two sentences that say
      // what was and was not established, and carry no clock — the green line above is
      // dated because it attests to something, and this attests to nothing.
      //
      // "Not checked" leads, because the thing the reader must not carry away is that
      // their fleet is fine. The second sentence names the permission rather than the
      // role, since that is what an administrator acts on.
      blindTitle: "Not checked.",
      blindBody:
        "Your role cannot see connections, destinations or system status, so none of these checks ran — this is not an all-clear. An administrator can grant the access these checks need.",
      // Verbs. The name of the thing is rendered beside these, never inside them:
      // English word order is not German word order, and a sentence assembled in the
      // composition would arrive here already built.
      kinds: {
        run_failed: "Sync failed",
        destination_failing: "Deliveries are failing",
        // NOT "Never started", which was the first spelling and reads as a claim about
        // the collection's whole life — an admin whose nightly sweep has run for a year
        // and missed tonight's tick goes hunting for a broken schedule. `next_due_at`
        // advances at claim, so what actually happened is that nothing picked this up.
        collection_overdue: "Nothing started it",
        inventory_stale: "Inventory is stale",
        update_available: "A newer release is available",
        // #101. "New app" and not "unapproved app": the product knows the Mac did not
        // have it at the last inventory and knows nothing at all about whether anyone
        // approved it. The app name and the Mac are interpolated beside this.
        new_app: "New app installed"
      },
      // The collapsed overdue row. One dead tick puts every enabled collection past due
      // inside the same hour, and five rows naming five collections name nothing that
      // can be fixed — so above one they become this, which names the scheduler.
      schedulerStalled: (count: number) => `${count} collections came due and nothing started them — check the scheduler`,
      // The collapsed stale row (#106, ruled 2026-09-04), and the same shape as the line
      // above for the same reason: staleness is correlated by construction — one
      // credential, one network path, one scheduler serve every collection — so five rows
      // naming five collections spent the whole five-row cap saying one thing once.
      //
      // It names the *connection*, not the collections, because that is where all three
      // shared causes live and it is the page the row already links to.
      inventoryStalled: (count: number) =>
        `${count} collections have not read the fleet in twice their own schedule — check the connection`,
      // The collapsed failed-run row (#106, ruled 2026-09-04, "collapse run_failed too"),
      // and the third instance of one sentence for one shared cause. It exists because
      // promoting a failed run to `high` put five of these in the band that "Deliveries
      // are failing" lives in, and a currently-dead pipe is always the newest row there —
      // so five names pushed the one row this panel exists for off the list.
      //
      // Names the connection for the same reason the stale line does: one credential, one
      // network path and one scheduler are what five collections share, and it is the page
      // the row already links to. "Failed their last sync" and not "are failing" — the
      // check reads a stored last outcome, not a live state, and the next run may already
      // have fixed it.
      syncsFailing: (count: number) => `${count} collections failed their last sync — check the connection`,
      checkNames: {
        run_failed: "recent runs",
        destination_failing: "destinations",
        collection_overdue: "collection schedules",
        inventory_stale: "inventory freshness",
        update_available: "updates",
        new_app: "new applications"
      },
      couldNotCheck: (what: string) => `Could not check ${what}`,
      // The footer under a capped list: N *beyond* the five on screen.
      //
      // NOT "395 more items need attention", which was the first spelling. That sentence
      // is a promise of an inbox, and there is no alerts page in v0 (#101 ruled one out),
      // so the only route to those 395 is curl. It also cannot be given somewhere to go:
      // `dropped` is a mixed count — rows of any kind the cap hid, plus open latches the
      // bounded page never fetched — so no single destination is the right one. Saying
      // plainly that they exist and are not on screen is the honest version of a number
      // with no link, and building the page would be inventing a surface Kyle cut.
      andMore: (count: number) => `${count} more ${count === 1 ? "item" : "items"}, not shown`,
      // The sidebar badge's label, and deliberately not `andMore`: this count is the
      // whole list, not the remainder of one, and a badge announcing "3 more items"
      // when three is everything is simply wrong.
      badge: (count: number) => `${count} ${count === 1 ? "item needs" : "items need"} attention`
    },

    // The status strip (#105). One line per connection, states facts only, never turns
    // red — a threshold breach is a Needs Attention row (#106), not a colour here.
    // Every relative and plural form is a function rather than a concatenation: German
    // puts the relation in front ("vor 2 Std."), so a component appending a translated
    // suffix to a number would render "2 Std. vor".
    strip: {
      identity: (name: string, host: string) => `${name} (${host})`,
      // Grouped in this language's own convention, matching `baselineCounts` above.
      devices: (n: number) => `${n.toLocaleString("en-US")} device${n === 1 ? "" : "s"}`,
      // Not "0 devices". A connection with no sync state has not measured zero devices;
      // it has not measured anything, and the two are different claims.
      noInventoryYet: "no inventory yet",
      inventoryAsOf: (utc: string, age: string) => `inventory as of ${utc} (${age})`,
      agoNow: "just now",
      agoMinutes: (n: number) => `${n}m ago`,
      agoHours: (n: number) => `${n}h ago`,
      agoDays: (n: number) => `${n}d ago`,
      // The compound stamp, docs/runs.md §8: the id names the last completed FULL sweep,
      // and the "+N" clause is what admits the numbers beside it may be newer.
      fullSweep: "full sweep",
      webhookSweepsSince: (n: number) => `+${n} webhook sweep${n === 1 ? "" : "s"} since`,
      noFullSweepYet: "no full sweep yet",
      copied: "job ID copied",
      nextSweep: (when: string) => `next sweep ${when}`,
      noScheduledSweep: "no scheduled sweep",
      sweepsPaused: "sweeps paused",
      destinationOk: (name: string, utc: string) => `${name} OK ${utc}`,
      destinationLastDelivered: (name: string, utc: string) => `${name} last delivered ${utc}`,
      destinationNothingYet: (name: string) => `${name} nothing delivered yet`,
      // Said rather than left blank. Every fact on this line would be stale, and a line
      // that disappeared would read as "nothing to report".
      loadError: "Connection status could not be loaded."
    },

    // The changes feed (#107). The anchor is per-browser, but the instant it names is
    // absolute and appears verbatim in the header and in every link out, so a shared
    // link or a screenshot reproduces the window the sender saw.
    feed: {
      title: "Since you last looked",
      loading: "Loading changes\u2026",
      loadError: "The change feed could not be loaded.",
      summary: (changes: number, devices: number, since: string, notable: number) =>
        `${changes} ${changes === 1 ? "change" : "changes"} on ${devices} ${devices === 1 ? "device" : "devices"} since ${since} (${notable} notable)`,
      // Two different silences, never collapsed into one. A fleet with a baseline and no
      // second sync yet has nothing to compare against; a fleet that has been syncing and
      // is quiet has been measured and found unchanged.
      emptyAfterBaseline: "Baseline sync complete \u2014 changes appear from the next sync onward.",
      emptyQuiet: "No notable changes in this window.",
      seeAll: "See all changes"
    },

    // The stamp under every tile carrying a number (#117); the age recomputes on its own.
    asOfStamp: (utc: string, age: string) => `as of ${utc} (${age})`,

    // The inventory-read story (#115) — what `/` says to an account without
    // destination:read. Words for every zero, never a bare numeral.
    inventory: {
      intro:
        "Your role reads the fleet rather than the pipeline that carries it. This is what LoonInspect has recorded about your devices and the applications on them.",
      // Not an empty board: nothing here was measured and found to be zero.
      nothing:
        "Your role cannot read devices or applications, so this page has nothing to show — which is not the same as an empty fleet. An administrator can grant the access it needs.",
      fleetTitle: "Devices in inventory",
      fleetCount: (n: number) => `${n.toLocaleString("en-US")} device${n === 1 ? "" : "s"}`,
      fleetNone: "No devices in inventory yet",
      catalogTitle: "App catalog",
      catalogCounts: (entries: number, matched: number, unmatched: number) =>
        `${entries.toLocaleString("en-US")} app${entries === 1 ? "" : "s"} · ` +
        `${matched.toLocaleString("en-US")} matched to a Jamf Patch title, ${unmatched.toLocaleString("en-US")} unmatched`,
      catalogNone: "No applications in the catalog yet",
      topAppsTitle: "Most installed apps",
      topAppsRow: (name: string, devices: number) =>
        `${name} · ${devices.toLocaleString("en-US")} device${devices === 1 ? "" : "s"}`,
      topAppsNone: "No applications recorded yet",
      failed: "Could not load"
    },

    loading: "Loading…",
    loadError: "Could not load your setup state.",
    setupHiddenForRole: "Setup for this pod is managed by an administrator."
  },
  devices: {
    inventoryLinks: { attribute: "Open attribute", single: "Find other Macs with this value", match: "Find other Macs with all these values", base: "Open attribute in the current scope without adding a value filter", group: "Open group" },
    exportCsv: "Export CSV",
    exportCount: (count: number) => `Export CSV (${count} device${count === 1 ? "" : "s"})`,
    preparingCsv: "Preparing CSV…",
    csvStarted: "CSV download started.",
    csvFailed: "Could not download the CSV. Check the connection and retry.",
    eyebrow: "Inventory",
    title: "Devices",
    searchPlaceholder: "Search hostname or serial number...",
    // The Overview's stale tile lands here as a saved search (#109); the bar has no
    // control for it, so it is a chip the reader can remove.
    staleChip: (since: string) => `No check-in since ${since}`,
    clearFilter: "Clear this filter",
    // The application record page's carrier links (#299), named by the catalog lookup.
    carrierChip: (app: string) => `Running ${app}`,
    carrierChipUnnamed: "Running one application",
    // The seven-day tail (#475): the chip so a departed Mac read back is not taken for a present one, the toggle so nobody types a URL.
    tailChip: "Leaving the fleet",
    leftChip: "Left the fleet",
    retiredChip: "Connection retired",
    showDeparted: "Show departed",
    // #535. Apps, never findings summed across them — the column header says which. The
    // unknowns are a second string so they can be muted beside the count and never printed
    // without it: "0" alone beside twelve unassessed apps is the clean bill §4a refuses.
    tableAppsWithFindings: "Apps with findings",
    appsWithFindings: (apps: number, kev: number) => `${apps} (${kev} KEV)`,
    appsOutsideCorpus: (apps: number) => `· ${apps} outside`,
    noAppsRead: "No apps read",
    withFindingsChip: "With findings",
    onKevChip: "On KEV",
    // The device page (#300). Every absence is a sentence about whose clock or whose
    // catalog is silent, never a dash: "Reported with no value" ≠ "no EAs" ≠ "not read".
    detail: {
      back: "All devices",
      // `mdm` is the MDM that reported this Mac, by name (features/mdm/provider.ts).
      computer: (mdm: string, externalId: string) => `${mdm} computer ${externalId}`,
      updateDevice: "Update this device",
      updating: "Updating from Jamf…",
      updateHint: "Read this computer’s latest saved inventory from Jamf.",
      updateSucceeded: "Updated from Jamf. Inventory, history, and changes have been refreshed.",
      updateStale: "Jamf returned older inventory. The newer saved inventory has been kept.",
      updateFailed: "Could not confirm the device update. Reload this page to check, or try again.",
      loading: "Loading device…",
      notFound: "No device has this id.",
      errorLoading: "Could not load this device.",
      clocks: {
        inventory: (mdm: string) => `Inventory reported by ${mdm}`,
        inventoryNone: (mdm: string) => `${mdm} has not reported an inventory for this Mac`,
        checkIn: (mdm: string) => `${mdm} last heard from the Mac`,
        checkInNone: (mdm: string) => `${mdm} has not heard from this Mac`,
        seen: "LoonInspect last read it",
        seenNone: "LoonInspect has not read this Mac yet",
        findings: "Findings first checked",
        findingsNone: "LoonInspect has not checked findings for this Mac yet"
      },
      departure: {
        inTail: (mdm: string, since: string, leaves: string) => `Not returned by ${mdm} since ${since}; leaves the fleet on ${leaves}.`,
        left: (mdm: string, since: string) => `Left the fleet — not returned by ${mdm} since ${since}. Nothing was deleted: this record, its observations and its whole change history are kept, and a sweep that names this Mac again puts it straight back.`,
        retired: (when: string) =>
          `This Mac's connection was retired on ${when}, so it is no longer part of the fleet. This page is what LoonInspect last read, and nothing here is updated.`
      },
      lastRecordedChange: (when: string, level: string) => `Last recorded change: ${when} (${level})`,
      noRecordedChange: "No change has been recorded for this Mac yet",
      recordedNote:
        "Recorded, not changed: the change-tracking policy filters at write time, so something can move on the Mac with no row behind it.",
      placement: {
        heading: "Placement",
        managed: "Managed",
        supervised: "Supervised",
        osVersion: "OS version",
        site: "Site",
        building: "Building",
        department: "Department",
        notSet: (mdm: string) => `Not set in ${mdm}`,
        notRead: "Not read",
        nameNotRead: (id: string) => `${id} (name not read yet)`
      },
      apps: {
        heading: "Applications",
        count: (n: number) => `${n} installed`,
        colName: "Name",
        colVersion: "Version",
        colJamfPatch: "Jamf Patch",
        colLoonInspect: "LoonInspect",
        colBundleId: "Bundle ID",
        orderByPatch: "Order by Jamf's patch state",
        empty: "No applications reported for this Mac",
        noTitle: "No Jamf Patch title matches this app",
        // #535: this Mac in apps, beside the banner. All three numbers or none — the third
        // is what stops the first reading as a clean bill for a Mac nobody could assess.
        vulnRollup: (apps: number, kev: number, unknown: number) =>
          `${apps} app${apps === 1 ? "" : "s"} with findings · ${kev} on KEV · ${unknown} outside the corpus`
      },
      eas: {
        heading: "Extension attributes",
        count: (n: number) => `${n} reported`,
        colDefinition: "Definition",
        noMatches: "No attributes match this filter.",
        filter: "Filter attributes by name, ID, or value…",
        columns: "Columns",
        colValues: "Values",
        colSource: "Source",
        colEnabled: (mdm: string) => `Enabled in ${mdm}`,
        noValue: "Reported with no value",
        noName: "name not read yet",
        enabled: "Enabled",
        disabled: (mdm: string) => `Disabled in ${mdm}`,
        unknownEnabled: "Not read",
        empty: "No extension attributes reported for this Mac"
      },
      changes: {
        heading: "Recent changes",
        caption:
          "Every recorded change, including levels muted on the fleet feed, dated by when LoonInspect collected it. The Mac's own report time is in each row's tooltip and in the Observed column of the Changes page.",
        // #645: the row's date is the collection clock; the report clock stays one hover away.
        colCollected: "Collected",
        observedTitle: (mdm: string, when: string) => `Observed (the Mac's report time in ${mdm}): ${when}`,
        all: "All changes on this Mac",
        loading: "Loading changes…",
        errorLoading: "Could not load the changes for this Mac.",
        empty: "No change has been recorded for this Mac yet.",
        noConnection: "This device has no connection, so its changes cannot be scoped."
      },
      collected: {
        heading: "Collected, not on this page yet",
        body: "These sections ride device.inventory to your SIEM today and have no read endpoint here yet."
      },
      // The observation block (#368): four states, four sentences, never alike.
      observation: {
        heading: "What the ledger holds",
        loading: "Reading the ledger…",
        errorLoading: "Could not read the ledger for this Mac.",
        observedAt: (when: string) => `The current observation, taken ${when}, section by section as the ledger holds it.`,
        neverObserved: "The ledger has never recorded an observation of this Mac; every section below says so.",
        present: "Read",
        entries: (n: number) => `${n} ${n === 1 ? "entry" : "entries"}`,
        empty: "Read, and the Mac reported none",
        notObserved: "In the sweep, not yet observed on this Mac",
        outsideAperture: "Not read by this connection's sweep",
        groupsHeading: "Groups",
        groupsNone: "No group membership is recorded for this Mac.",
        smart: "smart",
        static: "static",
        gone: (since: string) => `gone since ${since}`,
        showAll: (n: number) => `Show all ${n}`,
        showFewer: "Show fewer"
      }
    },
    osVersionPrefix: "OS version",
    osVersionOperators: {
      eq: "is",
      lt: "older than",
      lte: "at or older than",
      gt: "newer than",
      gte: "at or newer than",
      regex: "matches regex"
    },
    osVersionPlaceholder: "e.g. 14.5",
    osVersionRegexPlaceholder: "Regex, e.g. ^14\\.",
    sitePlaceholder: "Site",
    buildingPlaceholder: "Building",
    departmentPlaceholder: "Department",
    managed: "Managed",
    supervised: "Supervised",
    any: "Any",
    yes: "Yes",
    no: "No",
    tableHostname: "Hostname",
    tableSerial: "Serial",
    tableOsVersion: "OS Version",
    tableSite: "Site",
    tableDepartment: "Department",
    tableManaged: "Managed",
    tableSupervised: "Supervised",
    tableLastCheckIn: "Last check-in",
    loading: "Loading...",
    errorLoading: "Failed to load devices.",
    empty: "No devices match these filters.",
    total: (n: number) => `${n} device${n === 1 ? "" : "s"} total`,
    pageOf: (page: number, pages: number) => `Page ${page} of ${pages}`,
    previous: "Previous",
    next: "Next"
  },
  applications: {
    eyebrow: "Devices",
    title: "Applications",
    description: "Applications installed across your fleet, aggregated from synced device inventory.",
    tabPatchPlans: "Patch Plans",
    tabInstalled: "Installed Apps",
    tableName: "Name",
    tableBundleId: "Bundle ID",
    tableDevices: "Devices",
    tableVersions: "Versions",
    // The patch answer at the list's grain (#313): counted over the devices whose build
    // matched a Jamf Patch title, which is why "no title" is its own rendering.
    tablePatch: "Jamf Patch",
    patchNoTitle: "Not in Jamf Patch",
    patchNone: "No patch available",
    patchAvailableFor: (n: number, of: number) => `${n} of ${of} with a patch available`,
    patchCountHint: "Counted over the devices whose build matched a Jamf Patch title.",
    searchPlaceholder: "Filter by name or bundle ID…",
    loading: "Loading applications…",
    errorLoading: "Could not load applications.",
    empty: "No applications detected yet.",
    // Four empty states, resolved from the sync status only on the empty path (#299): an
    // empty table that cannot say why reads as "nothing installed".
    emptyStates: {
      noConnection: "No MDM connection yet. Add one under Settings › Connections and run a sync.",
      noSync: "No sync has finished yet. Applications appear after the first sweep.",
      synced: "The last sync reported no applications on any device.",
      noMatch: "No application matches this search."
    } as Record<string, string>,
    total: (n: number) => `${n} application${n === 1 ? "" : "s"} total`,
    // The application record page (#299), keyed by app_hash.
    record: {
      back: "All applications",
      loading: "Loading application…",
      notFound: "No application has this key.",
      errorLoading: "Could not load this application.",
      copy: "Copy",
      copied: "Copied",
      lookupKey: "Lookup key",
      lookupKeyHint: "md5 of name and bundle ID: the record's address, not an identity Jamf knows.",
      answer: (builds: number, installs: number, patchable: number, lastReported: string) =>
        `${builds} build${builds === 1 ? "" : "s"} · ${installs} install${installs === 1 ? "" : "s"} · ${patchable} with a patch available · last reported ${lastReported}`,
      answerNone: "No device currently reports this app.",
      allCarriers: "every device running it",
      spreadHeading: "Version spread",
      colVersion: "Version",
      colDevices: "Devices",
      colPatch: "Jamf Patch",
      colLatest: "Latest",
      colVuln: "Vulnerabilities",
      colFirstSeen: "First seen",
      colLastSeen: "Last seen",
      colJudged: "Judged",
      colCarriers: "Carriers",
      colTitle: "Jamf title",
      colReleased: "Released",
      carriers: "→ Devices",
      notJudged: "Not judged yet",
      rememberedHeading: "Your catalog remembers this app; no device currently reports it",
      rememberedRow: (version: string, lastSeen: string) => `${version} · last seen ${lastSeen}`,
      unlistedHeading: "Jamf lists these, nobody here runs them",
      unlistedNone: "No Jamf Patch title matches this app, so there is no Jamf list to compare against.",
      unlistedTitleLoading: "Reading Jamf's list…",
      unlistedAllCarried: (titles: number) =>
        `Every version Jamf lists for ${titles === 1 ? "this title" : `these ${titles} titles`} is running somewhere in the fleet.`,
      // The same, said under the line naming the titles that could not be read: about the
      // titles that were, and never "this title" right after a title it is not about.
      unlistedOthersCarried: (titles: number) =>
        `Every version Jamf lists for ${titles === 1 ? "the other title" : `the other ${titles} titles`} is running somewhere in the fleet.`,
      // #1135: a matched title whose own read failed. The titles that were read are still
      // compared; this names each one that was not, then where to look (troubleshooting §6
      // step 8). Never "incomplete" alone — that names no title and no next step.
      titlesUnread: (n: number) =>
        n === 1
          ? "This Jamf title could not be read, so its versions are missing from this comparison:"
          : `${n} Jamf titles could not be read, so their versions are missing from this comparison:`,
      titlesUnreadCheck: (n: number): string =>
        n === 1
          ? "Open the title to read it again. If it fails there too, follow troubleshooting.md §6 step 8."
          : "Open each title to read it again. If that fails there too, follow troubleshooting.md §6 step 8."
    }
  },
  catalog: {
    tabLabel: "Catalog",
    description:
      "Every distinct app and version the fleet has shown, when it was first and last seen on any device, and what Jamf's patch catalog says about it.",
    summaryEntries: "Distinct app versions",
    summaryInstalled: "Installed now",
    summaryMatched: "Known to Jamf",
    summaryUnmatched: "Not in Jamf's catalog",
    searchPlaceholder: "Filter by name, bundle ID, version or Jamf title…",
    filterAll: "All",
    filterMatched: "Known to Jamf",
    filterUnmatched: "Not in Jamf's catalog",
    installedOnly: "Installed now only",
    tableName: "Name",
    tableBundleId: "Bundle ID",
    tableVersion: "Version",
    tableDevices: "Devices",
    tableFirstSeen: "First seen",
    tableLastSeen: "Last seen",
    tableJamfTitle: "Jamf title",
    tableState: "State",
    tableLatest: "Latest",
    tableReleased: "Released",
    stateLatest: "Latest",
    stateBehind: "Behind",
    stateAhead: "Ahead of catalog",
    stateUnknown: "Unknown build",
    behindSince: (since: string, missed: number | null) =>
      missed === null ? `since ${since}` : `since ${since} · ${missed} release${missed === 1 ? "" : "s"} missed`,
    latestVersion: (version: string) => `latest ${version}`,
    // #313: each half of the answer names its title when several matched (the Wireshark
    // case: the sentence is the 4.2 line's, the latest version is the rolling title's).
    sentenceSubjectHint: (title: string) => `The date and the count are the title "${title}"'s.`,
    latestSubjectHint: (title: string) => `The latest version of the title "${title}".`,
    titleNameNotRead: "The patch catalog holds no name for this title; this is the id Jamf gives it.",
    // The assumption, kept visible (2026-08-22) and quiet (#313, ruled 2026-09-13).
    assumed: "assumed",
    assumedHint:
      "This title's requirements test an extension attribute. The catalog judges an app without device facts, so that test was read as passing; the match rests on that assumption.",
    loading: "Loading catalog…",
    errorLoading: "Could not load the catalog.",
    empty: "No apps catalogued yet — the catalog fills as devices are processed.",
    noMatches: "No rows match this filter.",
    filteredTotal: (shown: number, total: number) =>
      shown === total ? `${total} row${total === 1 ? "" : "s"}` : `${shown} of ${total} rows`,
    tableVuln: "Vulnerabilities",
    // #931: the control troubleshooting §5 and `vulnerabilities.notYetJudged` name, so the
    // label is held to those sentences by `CatalogPage.test.tsx`. Shown to patch:catalog-sync.
    refresh: "Refresh",
    refreshing: "Refreshing…",
    refreshHint:
      "Re-judge every app version this organization has against the current Jamf catalog and vulnerability corpus now, instead of at the hourly refresh. The device filter does not narrow it.",
    refreshed: (n: number) => `Re-judged ${n} app version${n === 1 ? "" : "s"} of this organization.`,
    refreshedNone:
      "Nothing to re-judge: this organization has no app versions in its catalog yet. The catalog fills as devices are processed.",
    refreshFailed:
      "The catalog could not be re-judged, and this instance gave no reason, so the list still shows the last pass's answers. Check that LoonInspect is reachable, then read docker compose logs app for the request to /api/catalog/refresh before pressing Refresh again."
  },
  // #536 — the evidence report on screen. NO FRAMEWORK IS NAMED IN THIS BLOCK, not as an example and not
  // in a hint: `compliance.test.ts` greps it for the four words `test_evidence_report_db.py` refuses on
  // the object. Everything else the page prints is the object's own words, never retyped here.
  compliance: {
    title: "Compliance evidence",
    connection: "Connection",
    start: "Window opens",
    asOf: "Dated",
    windowHint:
      "Both dates blank covers the ninety days before this connection's last collection. Neither is clamped to the data: a window reaching past what was observed is answered with not-observed days rather than quietly trimmed.",
    show: "Show report",
    download: "Download",
    asking: "Reading the observation ledger…",
    noConnections:
      "No connection to report on: the connections read back, and this tenant has none. One is added at Settings › Connections, and the report reads the observation ledger a device sweep on it writes.",
    // The list needs connection:read and this page is gated audit:read, so a hand-built role holds one
    // without the other and is refused here. Refused and broken get their own sentence because they have
    // their own next check (docs/troubleshooting.md §17 step 9).
    connectionsDenied:
      "The connections could not be read: this account holds the audit:read that opened this page but not the connection:read the picker's list needs. The Auditor role holds both — check the role at Settings › Accounts.",
    connectionsFailed:
      "The connections could not be read, so this picker is empty for a reason that is not an empty tenant. Try again, and report it with the build from Settings › Support if it holds.",
    failed: "The report could not be read. Try again, and report it with the build from Settings › Support if it holds.",
    headConnection: "Connection",
    headSource: "Read from",
    headWindow: "Window",
    headCatalogue: "Rule catalogue",
    headContract: "Contract version",
    headClock: "Clock",
    headNotVisible: "Not visible from here",
    catalogueAt: (version: number, rules: number) => `version ${version}, ${rules} rule${rules === 1 ? "" : "s"}`,
    readThisFirst: "Read this first",
    sumSaid:
      "Met plus unmet plus not observed is the window, exactly — for one Mac under one rule. Every row below is above that grain, so its last figure is the window times the rows folded into it: once per Mac on a rule's row, and once per Mac per rule on the fleet's. They are Mac-days, not calendar days. Not observed is every stretch this report cannot answer for, and its pieces are named beside it rather than folded in; a rule nothing could be counted for is absent rather than a row of zeros.",
    sumFault: (sum: number, window: number) =>
      `The sum does not close: met plus unmet plus not observed is ${sum} seconds against a window of ${window}. That is a fault in the report rather than the rounding of the days below — this check reads the exact seconds. The figures are still drawn; report them with the connection and the window (troubleshooting.md §17 step 9).`,
    byRule: "By rule",
    byDevice: "By Mac",
    // The printed page's own label for this bucket, verbatim: an auditor holding the file beside the
    // screen reads one row, not two.
    fleet: "Every rule, every Mac",
    colRule: "Rule",
    colMac: "Mac",
    colMet: "Met",
    colUnmet: "Unmet",
    colNotObserved: "Not observed",
    colOfWhich: "of which",
    colTotal: "= the window × rows",
    underOne: "under one reporting interval",
    days: (days: number) => `${days} day${days === 1 ? "" : "s"}`,
    parts: {
      notReported: "not reported",
      noObservation: "no observation",
      departed: "departed"
    }
  },
  // #251 — the corpus's edge, in words. The three state labels are the wire's three
  // values (docs/vulnerabilities.md §4) in English, so a person reading a Splunk event
  // and a person reading this page are looking at the same fact. What must never happen
  // here is the two empty states sounding alike: "No findings" is an answer and "Not
  // assessed" is the absence of one.
  vulnerabilities: {
    corpusHeading: (date: string) => `Vulnerability corpus as of ${date}`,
    corpusHeadingNone: "Vulnerabilities: not assessed",
    corpusBody: (date: string) =>
      `These apps were checked against a corpus generated on ${date}. Anything published since then has not been looked at, and this date only moves when the corpus is refreshed.`,
    corpusBodyNone: "LoonInspect has no vulnerability assessment for this organization. Community vulnerability updates require no license key.",
    edge: (date: string) =>
      `What this corpus does not cover is named rather than hidden: an app it does not know reads outside the corpus, dated ${date} — never as zero vulnerabilities.`,
    edgeNone: "Until vulnerability data is available, exposure is unknown.",
    stateCoveredClean: "No findings",
    stateUnknownApp: "Outside the corpus",
    stateOff: "Not assessed",
    stateOffReason: "no corpus answering here",
    checkedAgainstCorpusOf: (date: string) => `checked against the corpus of ${date}`,
    notInCorpusOf: (date: string) => `not in the corpus of ${date}`,
    findings: (count: number) => `${count} finding${count === 1 ? "" : "s"}`,
    kev: (count: number) => `${count} on CISA KEV`,
    oldestPublished: (days: number) => `oldest published ${days} day${days === 1 ? "" : "s"} ago`,
    moreIds: (count: number) => `+${count} more`,
    idsCapped: "list capped",
    // #482. "closes" and "opens" are the two directions of one difference and both are
    // said: the newer build can carry MORE findings than the older one (Wireshark 4.2.0 is
    // 17, 4.6.0 is 94), so "update to latest" is not a synonym for "clean" and the copy
    // must not let it read as one. `net` is the capped-list rendering and says so, because
    // an exact-looking count off a capped list under-reports.
    updateCloses: (version: string, closes: number, opens: number) =>
      `updating to ${version} closes ${closes}, opens ${opens}`,
    updateNet: (version: string, net: number) =>
      net === 0
        ? `updating to ${version} — no net change`
        : `updating to ${version} — net ${Math.abs(net)} ${net > 0 ? "fewer" : "more"} finding${Math.abs(net) === 1 ? "" : "s"}`,
    // "At least one", not "both": the fallback fires the moment EITHER list is capped,
    // because one capped side is enough to make a set difference under-report.
    updateNetHint:
      "At least one of the two finding lists is capped, so this is the difference of the totals the corpus counted rather than of the lists themselves.",
    // §4g's own words for the target, in the warning colour and carrying the corpus date:
    // the release Jamf calls latest has no row in this corpus, which is not a clean bill.
    updateUnknown: (version: string, date: string) => `updating to ${version}: not in the corpus of ${date}`,
    whySummary: "How to get vulnerability assessments",
    whyNoCorpus: "For community updates, an administrator can review what is shared in Settings › Data Sharing and choose a sharing tier. With sharing off, the default installation cannot assess these apps.",
    whyNoSwitch: "If sharing is already on, check the last exchange in Data Sharing. Assessments appear once this organization has a usable vulnerability corpus. The banner then shows the date of the data used.",
    paidAccess: "This installation also offers paid updates without community sharing. Check activation, refresh status and the selected corpus in",
    whyLink: "Vulnerability assessment access and troubleshooting",
    // #529 — the page. One row is one build, never one CVE: that is the grain the corpus
    // is keyed on and the grain a Mac admin acts on, since you push an app update.
    eyebrow: "Posture",
    pageTitle: "Vulnerabilities",
    pageDescription:
      "Every build the fleet carries that the corpus has findings against, most exposed first: the ones on CISA KEV, then the ones on the most Macs. The answer is per build, not per Mac — every Mac carrying a build carries its findings.",
    searchPlaceholder: "Search by app name, bundle ID or version",
    mostExposed: "Most exposed",
    mostExposedHint: "On CISA KEV first, then the most Macs, then the most findings.",
    seeAll: (total: number) => `See all ${total}`,
    // The moments after an epoch moves (#554): it is answering, nothing here has been
    // judged against it yet, and the exchange that imported it is running that join for
    // every organization before it returns — seconds of truth on the ordinary day, with
    // the hourly refresh as the backstop if that pass failed.
    notYetJudged:
      "A corpus is loaded and this organization's apps are being judged against it — that happens the moment a corpus arrives, and the hourly refresh is the backstop. Still here after an hour? Devices › Applications › Catalog › Refresh runs it now.",
    // Where a read in flight is said: in the table's body, under the search box that asked
    // for it, never by taking that box away (#479).
    loading: "Loading…",
    errorLoading: "Failed to load the vulnerability list.",
    noFindings: "No build the fleet carries has a finding against it in this corpus.",
    noMatches: "No build with findings matches that search.",
    colBuild: "Build",
    colFindings: "Findings",
    colKev: "KEV",
    colMacs: "Macs",
    colOldest: "Oldest published",
    colSeenHere: "Seen here",  // #591: two clocks — what the world has known, what this pod has seen.
    colFix: "Fix",
    bandCritical: "Crit",
    bandHigh: "High",
    bandMedium: "Med",
    bandLow: "Low",
    days: (days: number) => `${days} day${days === 1 ? "" : "s"}`,
    pageOf: (page: number, pages: number) => `Page ${page} of ${pages}`,
    previous: "Previous",
    next: "Next",
    // #538 — the rest of the format. Every number at the foot is a row the nightly capture
    // wrote: nothing is counted per request (§4g) and no key is minted (posture-snapshot §7).
    noRows: "No build in this catalog matches that filter.",
    exploreByApp: "Explore by app",
    popularFilters: "Popular filters",
    filterKev: "On CISA KEV",
    filterCritical: "Critical",
    longestExposed: "Longest exposed",
    longestExposedHint: "The oldest publication date first: how long the fleet has carried the finding, which is an axis a fleet of Macs has and a cloud estate does not. Always the builds with findings: a Popular filter chip narrows the ranked list, never this one.",
    longestExposedNone: "No build with findings here carries a publication date.",
    longestExposedFailed: "The longest-exposed list could not be read, so it is not shown. It is a separate request from the list above, which is why one can answer while the other fails; reload the page.",
    // #532 — the ranked fix path. No total is printed over these rows: each one prints what
    // its own update closes, and a fleet closure figure is a posture key to rule (§4g, §7).
    easilyPatchable: "Easily patchable",
    easilyPatchableHint:
      "Updates that close more findings than they open, the ones reaching the most Macs first. A build whose update would open more than it closes is not listed here at all, because an update that costs more than it buys is not the next thing to push.",
    easilyPatchableNone:
      "No build here has an update that closes more findings than it opens. Either no newer release has been judged against this corpus yet, or the newer releases carry more than the builds in the fleet.",
    easilyPatchableFailed: "The easily-patchable list could not be read, so it is not shown. It is its own request; reload the page.",
    colUpdateTo: "Update to",
    colCloses: "Closes",
    filterPatchable: "Easily patchable",
    filterNoFixPath: "No Jamf fix path",
    // The chip's own empty state, and it is good news: this list is the builds with findings
    // that no Patch title covers, so empty means every one of them has a fix path. It may not
    // fall through to *no build the fleet carries has a finding* — a claim about the fleet,
    // said under a list that narrowed it, which is false the moment a Patch title matched.
    noFixPathNone:
      "Every build with findings here is matched to a Jamf Patch title, so none is left without a fix path. This filter is empty, not the fleet: clear the chip for the builds with findings themselves.",
    // The version is in the row's own *Update to* column, so it is not repeated. Both
    // directions, for `updateCloses`'s reason; `net` carries the hint that says why it is
    // the difference of the totals and not of the lists.
    closesExact: (closes: number, opens: number) => `${closes} · opens ${opens}`,
    closesNet: (net: number) => `net ${net} fewer`,
    byTheNumbers: "By the numbers",
    numbersAsOf: (date: string) => `As of the capture of ${date}`,
    numbersRun: (id: string) => `full sweep ${id}`,
    numAppsAffected: "Builds with findings",
    numAppsKev: "Builds on CISA KEV",
    numAppsUnknown: "Builds outside the corpus",
    numDevicesAffected: "Macs carrying one",
    // #591, off the finding ledger. Findings and not Macs: one Mac carrying one id through two apps is two findings.
    numFindingsOpen: "Findings open",
    numFindingsNew: "Opened in 24h",
    numFindingsResolved: "Closed in 24h",
    numbersAbsence: "A key with no row that night did not apply and is never zero: the four build figures are written only once a corpus has judged this organization, and the three finding figures only once a Mac has been swept since the finding ledger landed — so a dash says the capture had nothing to say, not that the answer was none.",
    numbersFailed: "The nightly capture could not be read, so these numbers are not shown.",
    // #533 — one id, and the builds whose answer names it. Nothing per id: the container holds an
    // ordered list and no band, date or KEV mark against one.
    searchIdHint: "That is a finding id. Press Enter to look it up — the lists below search names, bundle ids and versions, which no id is.",
    // #534 — the AI lever on the search box. Everything the lever shares with the Changes
    // Prompt bar is said in `changes.prompt`'s own words, because the two bars fail the same
    // ways for the same reasons; only what is this page's is here.
    aiLever: "AI",
    // The lever's noun, for the shared sentences that name whatever asked (`prompt.invalid`).
    aiLeverName: "the AI lever",
    aiLabel: "Ask about these builds",
    aiPlaceholder: "Which apps are on CISA KEV?",
    aiHint:
      "Your question goes to the model picked here and sets this page's filters. Nothing about your Macs leaves with it, and every number below is counted here, not by the model.",
    aiForApp: (q: string) => `apps matching “${q}”`,
    aiShowing: (what: string) => `Showing ${what}.`,
    aiWouldShow: (what: string) => `Would show ${what}.`,
    aiTotal: (total: number) => `${total} build${total === 1 ? " matches" : "s match"}.`,
    aiNone: "No build matches.",
    lookupIntro: "Builds on this fleet whose answer names this id — one row per build, not one per Mac.",
    lookupLoading: "Looking this id up…",
    lookupFailed: "Could not look this id up.",
    lookupNvd: "Open this CVE at NVD",
    lookupNvdNotice: "This product uses the NVD API but is not endorsed or certified by the NVD. The link opens in your browser; this container never calls NVD.",
    lookupCapped: (builds: number) =>
      builds === 1 ? "1 build carries more findings than its list names; an id past the cap is counted on that build and not found here."
        : `${builds} builds carry more findings than their lists name; an id past the cap is counted on those builds and not found here.`,
    // #591 — the ledger's two clocks: FIRST is when this pod first saw the id on a Mac (bounded by this organization's
    // own history, never the CVE's publication date), LAST is as of each Mac's last observation, since an open finding
    // is written once. `detectedNone` is the absence.
    detected: (first: string, last: string) => `First detected here ${first} · last detected ${last}.`,
    detectedMacs: (open: number, ever: number) =>
      `${open === 1 ? "1 Mac still carries it" : `${open} Macs still carry it`} of ${ever} that ever did — as of each Mac's last observation, not as of now.`,
    detectedNone: "Not tracked by id here. Nothing has recorded this id on a Mac, so there is no first or last detection to show — which is not the same as no Macs: a Mac not inventoried since this container started keeping findings has nothing recorded yet, and an id past a build's cap is never recorded at all.",
    lookupNothing: "No build's answer names this id here. That is not a statement that your fleet is clear of it: a capped list names fewer ids than its build carries, and a build outside the corpus was never assessed at all."
  },
  submissions: {
    // #623: Request coverage, and the dialog both kinds open. Report an incorrect match appends its keys below.
    notAssessed: "This installed version is not assessed by the current feed.", requestCoverage: "Request coverage", title: { coverage: "Request coverage", correction: "Report an incorrect match" },
    urlLabel: "Public page about this application (optional, https only)", urlHttps: "Use an address that starts with https://, with no spaces or non-ASCII characters.",
    textLabel: "What should the reviewer know? (optional)", counter: (used: number, limit: number) => `${used} of ${limit} characters`, contactLabel: "Contact for questions about this case (optional)",
    guidance: "What you write here leaves this instance. Leave out device names and serial numbers, usernames, file paths, fleet counts and credentials.",
    preview: "Preview", previewFirst: "Preview shows exactly what Send transmits. A change to any field above needs a fresh preview.",
    caseKey: "Send adds one field, case_key: a key this instance mints for this case and keeps. It is never shown.",
    excluded: (bundleId: string, pattern: string) => `${bundleId} matches “${pattern}” on this organization's data-sharing exclusion list.`,
    override: "Send this one case anyway: a one-time override. The exclusion list stays as it is.",
    permission: "I give permission to send this one case only, for internal investigation and improving the intelligence. Publishing a private app's identity needs separate permission. This changes no ongoing consent and earns no updates.",
    send: "Send", close: "Close", state: (word: string) => `Case state: ${word}`, follow: "Follow this case under Settings › Data Sharing › Intelligence Access.",
    failed: "The request failed, and this instance gave no reason. Try again: a repeated Send reaches the same open case, never a second one. If it keeps failing, read docker compose logs app.",
    // Report an incorrect match (#623): one finding of a `covered` build, sent with the release that produced it.
    reportMatch: "Report an incorrect match", findingLabel: "The finding that does not apply to this build",
    // The text rule (#623; Support #17 decision 6, ruled 2026-09-27), checked before Preview: word for word the sentence
    // backend/app/schemas/submissions.py answers, so the dialog says the same whichever side finds the character.
    hiddenCharacter: (field: string, code: string, at: number) =>
      `${field} has ${code} at character ${at}, which a case cannot carry: no format character but the joiners U+200C and U+200D, ` +
      `no unpaired surrogate, no line or paragraph separator, and no control character${field === "text" ? " but newline and tab" : ""}. ` +
      (field === "text" || field === "contact" ? "Delete it, then preview." : "It comes from the inventory, so this build cannot be sent.")
  },
  // #794. Fleet's maintained-apps catalog, read from Fleet's repository on GitHub and listed
  // only while its flag is on. "Macs", not "devices": Fleet's Mac manifests describe Mac apps.
  fleetCatalog: {
    tabLabel: "Fleet catalog",
    eyebrow: "Devices › Applications",
    title: "Fleet catalog",
    titlesHeading: "All Fleet titles",
    description:
      "The Mac apps Fleet maintains, with Fleet's latest version beside what this organization has installed. Read from Fleet's repository on GitHub once a day, with the version history of the titles installed here read slowly in the background.",
    checkNow: "Check now",
    checking: "Checking...",
    checkError: "The check did not finish. Try again.",
    loading: "Loading...",
    errorLoading: "Failed to load Fleet's catalog.",
    searchPlaceholder: "Search name, bundle ID, version...",
    installedOnly: "Only titles installed here",
    installedOnlyHint:
      "Hides Fleet's titles that are on none of the Macs the device filter above selects. A title is matched to an installed app by its exact bundle ID.",
    tableName: "Name",
    tableBundleId: "Bundle ID",
    tableLatestVersion: "Fleet's latest",
    tableDeviceCount: "Macs with app",
    tableScopedCount: "Macs in scope",
    tableScopedCountHint:
      'How many of the Macs the device filter above selects carry this title\'s bundle ID. "Macs with app" counts the whole organization. Titles that share a bundle ID, such as a release and its ESR channel, count the same Macs.',
    scopedUnknown: "Unknown",
    scopedUnknownHint: "Fleet listed this title after the counts for this device filter were read. Reload the page to count it.",
    buildPlan: "Build a patch plan",
    tableDevicesBehind: "Macs behind",
    tableVersionChanged: "Version last moved",
    notMoved: "Not since first read",
    notMovedHint:
      "Fleet's version of this title has not changed since this instance first read it, so there is no earlier version to show.",
    movedFrom: (at: string, previous: string) => `${at}, from ${previous}`,
    // From the version history read from Fleet's commits (#838).
    sinceFirstListed: (at: string) => `${at}, when Fleet first listed it`,
    inCatalogSinceHint:
      "When Fleet's catalog took this version: the date of the first commit in Fleet's repository that carried it. Fleet takes versions from Homebrew, so this is usually hours to a day after the vendor's release, never before it.",
    notDated: "Not dated",
    historyToggleHint: "Show or hide this title's version history",
    historyToggleLabel: (name: string) => `Version history of ${name}`,
    sourceLink: "Fleet source ↗",
    sourceLabel: (name: string) => `Open ${name}'s Fleet source on GitHub (opens in browser)`,
    historyProgress: (read: number, installed: number) =>
      `Version history: ${read} of the ${installed} title${installed === 1 ? "" : "s"} installed here read. The rest are read in the background, one every two minutes or so, most-installed first.`,
    historyFailed: (at: string) => `The last version history read, ${at}, did not finish.`,
    historyErrorLoading: "This title's version history could not be loaded.",
    historyReadError: "The read did not finish. Try again.",
    historyNotRead:
      "Not read yet. The background reads the history of titles installed here, one at a time; Read history reads this one now.",
    historyReadWhole: (readAt: string, since: string) =>
      `Read ${readAt}, back to ${since}, when Fleet first listed this title.`,
    historyReadFrom: (readAt: string, since: string) =>
      `Read ${readAt}, back to ${since}. Fleet's history of this title goes further back than this read reached.`,
    historyDatesNote:
      "Dates are when Fleet's catalog took each version, from Fleet's commits on GitHub; they are not the vendor's release dates. Each links to its commit.",
    historyRead: "Read history",
    historyReadAgain: "Read again",
    historyReading: "Reading...",
    historyNoVersions: "The read found no version it could date.",
    historyVersion: "Version",
    historyInCatalog: "In Fleet's catalog",
    historyReplaced: "Replaced",
    historyReplacedNone: "none",
    historyReadNothing: (readAt: string) => `Read ${readAt}.`,
    historyCommitLabel: (at: string, sha: string) => `${at}: commit ${sha} in Fleet's repository (opens in a new tab)`,
    // The version history's detail layout and its cadence chart (#901), for an app's own page.
    historySearch: "Find a Fleet version",
    historySearchNone: "No dated version matches this search.",
    historyManifest: "Manifest at this commit",
    historyManifestLabel: (version: string) => `Manifest at this commit for ${version}, Fleet's manifest at the commit that dated it`,
    historyCompare: (version: string) => `Compare ${version}`,
    historyTargetColumn: "Fleet target",
    cadenceTitle: "Update cadence",
    cadenceRecent: (weeks: number) => `Dated versions in the last ${weeks} weeks`,
    cadenceMedianGap: "Median gap between dated versions, whole history",
    cadenceDays: (days: string, one: boolean) => `${days} ${one ? "day" : "days"}`,
    cadenceChartLabel: (count: string, weeks: number, through: string) =>
      `Bar chart of dated Fleet versions by week: ${count} in the ${weeks} weeks to ${through} (UTC). The table below lists each version.`,
    cadenceGaps:
      "This history has gaps, so these counts cover only the versions it could date. The read's status under this chart says why.",
    notDatedHint:
      "This title's version history is read, and it could not date the latest version: the read could not see it arrive. Open the title for the reason.",
    // The status line: never asked, answered (changed or not), and no answer. The failure's
    // own sentence comes from the server and is shown under `statusFailed`.
    statusNever:
      "Fleet's catalog has not been read yet. The first check runs within the hour after the flag is turned on.",
    statusRead: (at: string, count: number) =>
      `Checked ${at}: Fleet's catalog had changed and was read. It lists ${count} Mac app${count === 1 ? "" : "s"}.`,
    statusUnchanged: (at: string, count: number, changedAt: string) =>
      `Checked ${at}: nothing had changed since ${changedAt}. Fleet's catalog lists ${count} Mac app${count === 1 ? "" : "s"}.`,
    statusSource: (source: string) => `Source: ${source} on GitHub.`,
    statusFailed: (at: string) => `The last check, ${at}, did not get an answer.`,
    statusFailedHeld: (count: number, changedAt: string) =>
      `The ${count} title${count === 1 ? "" : "s"} held here ${count === 1 ? "is" : "are"} as read ${changedAt}. The next check is within the hour.`,
    statusFailedNothingHeld: "Nothing has been read yet. The next check is within the hour.",
    // Five reasons for an empty table, each in its own words (docs/diagnosability.md rule 1).
    emptyFlagOff: "The Fleet catalog is off for this organization.",
    emptyNeverChecked: "Nothing to list yet: Fleet's catalog has not been read.",
    emptyNeverCheckedCanCheck: "Nothing to list yet: Fleet's catalog has not been read. Check now reads it.",
    emptyNeverRead: "Nothing to list yet: no check has been able to read Fleet's catalog. The reason is above.",
    emptyNoneInstalled: (count: number) =>
      `Fleet lists ${count} Mac app${count === 1 ? "" : "s"}, and none is on a Mac the device filter above selects. Widen the filter, or untick "Only titles installed here" to see the whole catalog.`,
    emptyNoMatchInstalled:
      'No installed title matches this search. Untick "Only titles installed here" to search the whole catalog.',
    emptyNoMatch: "No title matches this search.",
    footer: (shown: number, total: number, installed: number) =>
      `${shown} shown · ${total} in Fleet's catalog · ${installed} installed here`,
    licenceNote:
      "Fleet publishes this catalog under the licence in its repository's ee/ folder, which says production use needs a Fleet subscription. LoonInspect keeps each title's name, bundle ID and versions, with the date and commit of each version, and nothing else from it.",
    licenceLink: "Read the licence"
  },
  jamfPatch: {
    tabLabel: "Jamf Patch",
    eyebrow: "Devices › Applications",
    title: "Jamf Patch",
    description: "Software titles tracked by Jamf's patch catalog, synced hourly.",
    tableName: "Name",
    // #478: where a title's app name came from. Jamf publishes no app name on 513 of its
    // 1,553 titles and #385 takes one from the patch definition's killApps; only that case
    // is marked. A name Jamf published, and a title stored before the rule, say nothing.
    appNameDerived: "name from the patch definition",
    appNameDerivedHint:
      "Jamf publishes no app name for this title, so LoonInspect read one from the killApps list in the title's own patch definitions — the app an update has to close. Where a title names several apps for one bundle ID the first is taken, so this can be a miss, never a wrong match: a name no Mac reports matches nothing.",
    appNameUnnamed: "No app name",
    appNameUnnamedHint:
      "Nothing names an app for this title — neither Jamf's own field nor its patch definitions — so its versions are matched by bundle ID and version alone, never by app name.",
    tablePublisher: "Publisher",
    tableBundleId: "Bundle ID",
    tableCurrentVersion: "Current version",
    tableDeviceCount: "Devices with app",
    tableDevicesOnLatest: "Devices on latest",
    tableLastModified: "Last modified",
    tableSyncedAt: "Last synced",
    syncNow: "Sync now",
    syncing: "Syncing...",
    syncError: "Sync failed. Try again.",
    searchPlaceholder: "Search name, publisher, bundle ID, version...",
    searchModeExact: "Exact",
    searchModeRegex: "Regex",
    searchModeFuzzy: "Fuzzy",
    loading: "Loading...",
    errorLoading: "Failed to load Jamf Patch titles.",
    empty: "No Jamf Patch titles synced yet.",
    noMatches: "No titles match this search.",
    // #403: the list opens on titles with a device. "With devices" is the Devices with
    // app column — devices with an app matched to the title — never "installed".
    onlyWithDevices: "Only titles with devices",
    onlyWithDevicesHint:
      "Hides titles whose Devices with app count is 0. A title reads 0 when no device has an app matched to it; some titles, such as Mozilla Firefox, are never matched at all.",
    emptyNoneWithDevices: (hidden: number) =>
      `No title has a device yet. All ${hidden} are hidden by "Only titles with devices".`,
    emptyMatchesOnlyWithoutDevices: (hidden: number) =>
      hidden === 1
        ? `No title with devices matches this search. 1 title without a device does; untick "Only titles with devices" to see it.`
        : `No title with devices matches this search. ${hidden} titles without a device do; untick "Only titles with devices" to see them.`,
    hiddenWithoutDevices: (hidden: number) => `${hidden} without a device hidden`,
    total: (n: number) => `${n} title${n === 1 ? "" : "s"} total`,
    filteredTotal: (shown: number, total: number) =>
      shown === total ? `${total} title${total === 1 ? "" : "s"} total` : `${shown} of ${total} titles`,
    // The org's stated patching policy (#116): typed text beside the evidence, and the
    // boundary said on the page — it is context for the reader, never a threshold.
    policy: {
      heading: "Stated patching policy",
      loading: "Loading the stated policy…",
      errorLoading: "Could not load the stated policy.",
      none: "No patching policy has been stated for this organization.",
      state: "State the policy",
      edit: "Edit",
      save: "Save",
      cancel: "Cancel",
      saveError: "Could not save the policy.",
      placeholder: "e.g. We require every update to the latest version within two weeks, or the latest the hardware supports if it cannot reach a supported version.",
      statedBy: (by: string, when: string) => `Stated by ${by}, ${when}`,
      unknownAuthor: "an administrator",
      boundary:
        "The statement is for the reader and sets no threshold: nothing is judged against its words. Only a confirmed rule judges, and only in the Out of policy numbers."
    },
    // Published requirements a rule can be started from (#736). An entry is where a rule
    // came from, never a verdict: nothing here may say an organization satisfies a scheme,
    // and `tests/test_patch_policy_presets.py` reads this block to hold that.
    presets: {
      pick: "Start from a published requirement:",
      none: "None: type the limits",
      option: (framework: string, document: string) => `${framework}: ${document}`,
      source: (framework: string, document: string, published: string, section: string) =>
        `${framework}: ${document} (${published}), ${section}.`,
      readSource: "Read the source",
      verifiedOn: (when: string) => `The numbers were read from the publisher's text on ${when}.`,
      changed:
        "The boxes no longer say what this requirement says, so the rule will be confirmed as your own, with no source recorded.",
      drawnFrom: "Drawn from",
      basisIsNotAVerdict:
        "This is where the rule's numbers came from. It is not a statement about the scheme or about whether the organization satisfies it.",
      entries: {
        "cyber-essentials-3.3": {
          requires:
            "What the text requires: updates applied within 14 days of release where they fix vulnerabilities the vendor calls critical or high risk, that score 7 or above on CVSS v3, or whose severity the vendor does not state. It recommends 14 days for every update without requiring it.",
          maps: "How the rule maps it: every update gets 14 days. A rule cannot tell an update of unstated severity from a minor one, so the narrower critical-or-high reading would leave builds unjudged that the text covers.",
          differs:
            "Where they part ways: the text also requires software to be licensed and supported, unsupported software removed, and automatic updates on where possible, and it covers every device and all software in scope. A rule judges Jamf Patch titles on Macs, by the date Jamf's patch catalog lists the newer release.",
          notAVerdict:
            "Starting from this requirement is not a statement about whether the organization satisfies the scheme. It records where the rule's number came from."
        }
      }
    },
    // The rules an organization confirms beside its statement: limits from a closed
    // vocabulary, for the organization and per title. The only thing a build is judged against.
    rules: {
      heading: "Confirmed rules",
      confirm: "Confirm a rule",
      edit: "Edit the rule",
      save: "Confirm",
      saveError: "Could not save the rule.",
      none: "No rule is confirmed, so nothing on this page is judged against the policy.",
      noneButOverrides: "No organization-wide rule is confirmed. Only the titles below are judged.",
      defaultIntro: "A device is out of policy on a title when its installed version is behind and:",
      sentenceDays: (days: number, others: boolean) =>
        `a newer release has been listed by Jamf for more than ${days} day${days === 1 ? "" : "s"}${others ? ", for every other build" : ""}`,
      sentenceSevere: (days: number) =>
        `a newer release has been listed by Jamf for more than ${days} day${days === 1 ? "" : "s"}, where the installed build carries a critical or high finding in the vulnerability corpus`,
      sentenceReleases: (releases: number) =>
        `more than ${releases} newer release${releases === 1 ? " is" : "s are"} listed by Jamf`,
      fieldDaysBefore: "A newer release has been listed for more than",
      fieldDaysAfter: "days",
      fieldSevereBefore: "For builds with a critical or high finding: more than",
      fieldSevereAfter: "days",
      fieldReleasesBefore: "More than",
      fieldReleasesAfter: "newer releases are listed",
      fieldsHint:
        "Leave a box empty for no limit. Any limit exceeded is out of policy. Dates and releases are the ones Jamf's patch catalog lists. Critical and high findings are the vulnerability corpus's answer for the installed build; a build the corpus has not assessed is judged by the ordinary days.",
      problems: {
        days: "Days must be a whole number from 0 to 3650, or empty for no limit.",
        severeDays: "Days for builds with a critical or high finding must be a whole number from 0 to 3650, or empty for no limit.",
        releases: "Releases must be a whole number from 0 to 1000, or empty for no limit.",
        severeLooser:
          "The days for builds with a critical or high finding are more than the ordinary days. That limit replaces the ordinary one for those builds, so it has to be the shorter of the two."
      },
      severityNotAnswering:
        "No vulnerability corpus is answering for this organization, so the limit for critical and high findings is judging nothing. Every build is judged by the ordinary limit until one does.",
      problemEmptyOverride:
        "A title's own rule needs a limit, or exempt. To judge this title by the organization's rule, cancel and choose that instead.",
      overridesIntro: (count: number) =>
        count === 1 ? "1 title has its own rule, which replaces the one above:" : `${count} titles have their own rule, which replaces the one above:`,
      overrideUnlisted: (id: string) => `Title ${id} (no longer in the catalog)`,
      exemptShort: "exempt, not judged",
      limitsShort: (days: number | null, releases: number | null, severeDays: number | null) =>
        [
          severeDays === null ? null : `${severeDays} day${severeDays === 1 ? "" : "s"} with a critical or high finding`,
          days === null ? null : `${days} day${days === 1 ? "" : "s"}`,
          releases === null ? null : `${releases} release${releases === 1 ? "" : "s"} behind`
        ]
          .filter(Boolean)
          .join(" or "),
      confirmedBy: (by: string, when: string) => `Rules last confirmed by ${by}, ${when}`,
      tableOutOfPolicy: "Out of policy",
      exemptCell: "exempt",
      ownRuleMark: "own rule",
      ownRuleHint: "This title has its own rule, which replaces the organization's.",
      // The title page.
      titleHeading: "Patching policy",
      giveOwn: "Give this title its own rule",
      editOwn: "Edit this title's rule",
      useDefault: "Use the organization's rule",
      titleNone: "No rule judges this title: the organization has confirmed none, and the title has none of its own.",
      titleNoneLink: "The organization's rule is confirmed on the Jamf Patch page.",
      titleExempt:
        "This title is exempt. It is not judged, and its devices are not counted as within policy either.",
      titleDefaultIntro: "Judged by the organization's rule. A device is out of policy when its installed version is behind and:",
      titleOwnIntro:
        "This title has its own rule, in place of the organization's. A device is out of policy when its installed version is behind and:",
      titleOwnEditIntro: "This title's own rule replaces the organization's for this title only.",
      exemptLabel: "Exempt: do not judge this title",
      titleSummary: (out: number, devices: number) =>
        out === 0
          ? `No device is out of policy (${devices} with this title).`
          : `${out} of ${devices} device${devices === 1 ? "" : "s"} with this title ${out === 1 ? "is" : "are"} out of policy.`,
      tablePolicy: "Policy",
      verdictWithin: "Within policy",
      verdictNotJudged: "Not judged: Jamf does not list this version",
      verdictOut: "Out of policy",
      verdictOutDays: (since: string, days: number, limit: number, severe: boolean) =>
        `Out of policy since ${since}: a newer release has been listed for ${days} days (limit ${limit}${severe ? ", this build carries a critical or high finding" : ""})`,
      verdictSeverityUnknown: "· the corpus has not assessed this build, so the ordinary limit applies",
      verdictOutReleases: (behind: number, limit: number) =>
        `Out of policy: ${behind} newer release${behind === 1 ? "" : "s"} listed (limit ${limit})`,
      legendWithin: "Within policy",
      legendOut: "Out of policy",
      legendNotJudged: "Not judged",
      chartOut: "out of policy",
      // The AI draft: the saved provider reads the statement and fills the two boxes. Every
      // number is one the statement states, the caveats are these sentences, never the
      // model's, and nothing is saved until Confirm.
      draftButton: "Draft from the statement",
      drafting: "Drafting…",
      draftHint:
        "Sends the stated policy to the AI provider saved in Settings › AI and fills the boxes from its answer. Nothing is saved until you press Confirm.",
      draftFailed: "The draft could not be made. Type the limits yourself.",
      draftEndpointFailed: (why: string) =>
        `The AI provider did not answer, so nothing was drafted (${why}). Settings › AI has its test box. The limits can be typed without it.`,
      draftedBy: (model: string) =>
        `Drafted from the statement by the saved AI provider (model: ${model}). Read the boxes, change what is wrong, then Confirm. Nothing is saved until you do.`,
      draftEmpty: "The draft left every box empty.",
      draftTruncated: "The statement is longer than the draft reads; only its first 2,000 characters were sent.",
      cannot: {
        severity:
          "The statement gives a time the rule has no box for: for exploited, zero-day or emergency updates, or different times for critical and for high findings. That part is not in the draft.",
        hardware:
          "The statement makes an exception for hardware that cannot run the newest version. A rule cannot express it; such Macs will read as out of policy.",
        os: "The statement covers operating system updates. These rules judge Jamf Patch titles only.",
        apps: "The statement treats particular apps differently. Give those titles their own rule on each title's page.",
        process: "The statement includes approval, testing or reporting steps. A rule judges versions, not process.",
        no_number:
          "The statement states no number of days or versions in words the draft reads, so there is no limit to draft. Type the limits you mean."
      }
    },
    detail: {
      back: "← Back to Jamf Patch",
      loading: "Loading...",
      errorLoading: "Failed to load this title.",
      notFound: "Title not found.",
      tableVersion: "Version",
      tableReleaseDate: "Release date",
      empty: "No version history recorded for this title.",
      versionsHeading: "Versions",
      versionsTitle: "Version history",
      versionsShown: (shown: number, total: number) =>
        shown === total ? `${total} version${total === 1 ? "" : "s"}` : `${shown} of ${total} versions`,
      // One box over the chart and the table. "0 devices" is the Devices with version
      // column: devices whose matched app is on that version.
      hideEmpty: "Hide versions with 0 devices",
      hideEmptyHint:
        "Hides versions no device in this organization is on, in the chart and in the table. Ticked when a title is opened if any of its versions has a device.",
      hiddenWithoutDevices: (hidden: number) => `${hidden} with no devices hidden`,
      emptyAllHidden: (total: number) =>
        `No listed version is on a device. ${total === 1 ? "The 1 version Jamf lists is" : `All ${total} versions Jamf lists are`} hidden by "Hide versions with 0 devices".`,
      chartTitle: "Devices by version",
      chartEmpty:
        "No device in this organization has an app matched to this title, so there is nothing to chart.",
      chartCurrent: "current",
      chartUnlisted: "not listed by Jamf",
      chartAriaLabel: (versions: number, devices: number) =>
        `Bar chart of devices by version: ${versions} version${versions === 1 ? "" : "s"}, ${devices} device${devices === 1 ? "" : "s"} with this title. The version history table below lists the same numbers.`,
      chartTooltip: (version: string, devices: number, released: string | null, listed: boolean) =>
        `${version}: ${devices} device${devices === 1 ? "" : "s"}` +
        (released ? ` · released ${released}` : "") +
        (listed ? "" : " · not listed by Jamf"),
      tableDeviceCount: "Devices with version",
      tableVulnerability: "Vulnerability",
      // Under the table, once, rather than once a row.
      vulnerabilityGrain: (date: string) =>
        `Each version is answered as its own build, from the corpus of ${date}, whether or not a device here has it. A version the corpus holds no row for reads as outside it, never as clean.`,
      vulnerabilityOff:
        "No Vulnerability column: nothing is answering for this organization. Either no corpus is loaded in this container, or data sharing is off for this organization.",
      deviceSummary: (devices: number, onLatest: number) =>
        devices === 0
          ? "No devices in this tenant have an app matched to this title."
          : `${devices} device${devices === 1 ? "" : "s"} with this title · ${onLatest} on the current version`,
      unlistedVersions: (n: number) =>
        `${n} device${n === 1 ? "" : "s"} on a version Jamf has not listed (ahead of the catalog, or a build Jamf never recorded).`,
      calendarTitle: "Release cadence",
      calendarDescription: "Each square is a day this title shipped a version — darker means more releases that day.",
      calendarMon: "Mon",
      calendarWed: "Wed",
      calendarFri: "Fri",
      calendarLess: "Less",
      calendarMore: "More",
      calendarNoReleases: (date: string) => `No releases on ${date}`,
      calendarReleases: (n: number, date: string) => `${n} release${n === 1 ? "" : "s"} on ${date}`,
      calendarAriaLabel: (n: number) =>
        `Release calendar showing ${n} release${n === 1 ? "" : "s"} over the trailing 12 months. See the version history table below for the full list.`,
      requirementsTitle: "Requirements",
      requirementsDescription: "The detection criteria Jamf uses to identify this title. Groups are OR'd together; tests within a group are AND'd.",
      requirementsEmpty: "No requirements recorded for this title.",
      requirementsOr: "OR",
      requirementsAnd: "AND",
      testTitle: "Test requirements",
      testDescription: "Enter sample values to see whether they'd match this title's requirements — useful when a bundle ID is shared across multiple titles (e.g. different major versions).",
      testAppName: "App name",
      testBundleId: "Bundle ID",
      testShortVersion: "Short version",
      testBundleVersion: "Bundle version",
      testEaName: "Extension attribute name",
      testEaValue: "Extension attribute value",
      testVerdictMatched: "Matched — these values satisfy at least one requirement group",
      testVerdictNotMatched: "Not matched — these values fail every requirement group",
      testVerdictInconclusive: "Inconclusive — not enough test values to evaluate any group"
    }
  },
  smartGroupCost: {
    eyebrow: "Devices",
    title: "Smart group cost",
    description:
      "Your Jamf smart groups, ranked by how much work their criteria imply each time Jamf recalculates membership.",
    advisoryTitle: "Advisory, not a measurement",
    advisoryBody:
      "This ranking is derived from the criteria your Jamf Pro reports, by what each operator has to do to one device's value \u2014 a pattern engine is more work than a substring scan, which is more work than comparing two values. LoonInspect does not time your Jamf server, and nothing here is a benchmark of it. Read it as \u201clook at these groups first\u201d, never as a number.",
    bandRegex: "Regex",
    bandRegexHelp: "At least one criterion runs a pattern engine over every device's value.",
    bandSubstring: "Substring",
    bandSubstringHelp: "The heaviest criterion scans each device's value for a fragment.",
    bandUnknown: "Unrecognised",
    bandUnknownHelp: "An operator LoonInspect does not know. Shown rather than guessed at.",
    bandDependent: "Group membership",
    bandDependentHelp: "Tests membership of another group, so it costs whatever that group costs.",
    bandExact: "Exact",
    bandExactHelp: "Every criterion compares two values once.",
    bandNone: "No criteria",
    bandNoneHelp: "The definition LoonInspect observed carries no criteria at all.",
    tableRank: "#",
    tableName: "Group",
    tableBand: "Heaviest operator",
    tableCriteria: "Criteria",
    tableDepth: "Nesting",
    tableObserved: "Last observed",
    unnamed: "Unnamed group",
    // Absent from the last clean census (#181): deleted in Jamf, definition kept here.
    departed: (date: string) => `gone since ${date}`,
    unknownOperatorBadge: "unrecognised operator",
    extensionAttributeBadge: "extension attribute",
    criterionOrder: "Order",
    criterionField: "Field tested",
    criterionOperator: "Jamf operator",
    criterionClass: "Class",
    criterionValue: "Value",
    criterionDepth: (depth: number) => `depth ${depth}`,
    noCriteria: "This group's observed definition has no criteria.",
    loading: "Loading smart groups\u2026",
    errorLoading: "Could not load smart groups.",
    empty: "No smart group definitions observed yet. They arrive with the first catalog collection.",
    total: (n: number) => `${n} smart group${n === 1 ? "" : "s"} observed`
  },
  settings: {
    eyebrow: "Settings",
    title: "MDM Connections",
    addConnection: "Add connection",
    tableName: "Name",
    tableProvider: "Provider",
    tableBaseUrl: "Base URL",
    tablePatchMgmt: "Patch mgmt",
    tableStatus: "Status",
    tableLastSync: "Last sync",
    syncNow: "Sync now",
    syncRunning: "Syncing…",
    syncFailed: "Last sync failed",
    syncNever: "Never synced",
    syncDeviceCount: (n: number) => `${n} device${n === 1 ? "" : "s"}`,
    syncError: "Could not start the sync.",
    // #393: the label only. The sentence after it is the server's, names this connection
    // and what to change (its credential or its base URL), and is the failed run's own text.
    credentialProblem: "Needs attention:",
    // Which one organization an Addigy connection reads (#1228), so two rows cannot be confused.
    organization: (id: string) => `Organization ${id}`,
    // The label only, like the one above: the sentence is the server's.
    unavailable: "Not contacted:",
    preview: "Preview",
    // The re-emit (#356): the half of an outage a redrive cannot reach. The help names
    // the volume before the click, because the button's cost is the fleet's inventory.
    reEmit: "Re-emit inventory",
    reEmitTitle: "Re-emit every device's current inventory?",
    reEmitHelp: (mdm: string, devices: number, megabytes: number) =>
      `Sends the current inventory snapshot of every device on this connection regardless of change — ${devices} device${devices === 1 ? "" : "s"}, about ${megabytes} MB, paced by the outbox. For the events an outage lost after the dead letters were purged; a redrive covers the rest. Nothing is read from ${mdm}.`,
    reEmitDestination: "Send to",
    reEmitEveryDestination: "Every enabled destination",
    destinationsFailed: "Sending is paused because the destinations could not be read. Check Settings › Destinations, then cancel and reopen Re-emit inventory.",
    noEnabledDestinations: "No destinations are enabled. Enable the intended destination in Settings › Destinations, then reopen Re-emit inventory.",
    staleConnections: "These rows may be out of date. Check that LoonInspect is running and reload before editing.",
    connectionDeleted: (name: string) => `Connection “${name}” was deleted. Copy any changes you need before you cancel. Check the audit log before adding a replacement.`,
    reEmitConfirm: "Re-emit",
    reEmitError: "Could not start the re-emit.",
    // The evidence report (#473). Where an auditor already is: the connection is what the report is *of*,
    // and this row is the only place that names one. A link since #536 rather than a download — the report
    // is a page now, Posture › Compliance, and Download is on it.
    evidenceReport: "Evidence report",
    runProcessing: "Processing…",
    runJoined: "Already syncing — showing the run in progress.",
    runMoreDetails: "More details",
    runHideDetails: "Hide details",
    runLogEmpty: "Waiting for the first line…",
    runSucceeded: "Finished",
    runFailed: "Failed",
    runInterrupted: "Interrupted",
    runSummary: (devices: number, groups: number) =>
      `${devices} device${devices === 1 ? "" : "s"}, ${groups} group${groups === 1 ? "" : "s"}`,
    runDevicesFailed: (n: number) => `${n} failed`,
    runJobId: "Job ID",
    loading: "Loading...",
    empty: "No connections yet.",
    errorLoading: "Could not load connections.",
    errorDeleting: "Could not delete the connection.",
    active: "Active",
    inactive: "Inactive",
    // Retired: not read again, its credentials removed, its Macs out of the fleet, everything collected kept.
    retired: (when: string) => `Retired ${when}`,
    retire: "Retire",
    retiring: "Retiring…",
    reconnect: "Reconnect",
    errorRetiring: "Could not retire the connection.",
    retireConfirm: (name: string) =>
      `Retire "${name}"? LoonInspect stops reading it and removes its saved credentials. Its Macs leave your current lists and counts. Their history is kept.`,
    // Names the consequence, because the button now has one: the delete takes the
    // fleet with it. "Delete X?" alone read like unlinking an integration.
    deleteConfirm: (name: string, retired: boolean) =>
      `Delete "${name}"? Its devices, their apps and their history go with it.${retired ? "" : " To keep the history, retire it instead."}`,
    deleting: "Deleting...",
    confirm: "Confirm",
    cancel: "Cancel",
    edit: "Edit",
    delete: "Delete"
  },
  collections: {
    heading: "Collections",
    intro: "What to collect from this connection, and when. The connection holds credentials; each collection is one pull with its own scope and schedule.",
    add: "Add collection",
    empty: "No collections yet — the defaults are created when a Jamf Pro connection is saved.",
    loading: "Loading collections…",
    retry: "Reload collections",
    collectionDeleted: (name: string) => `Collection “${name}” was deleted. Copy any changes you need before you cancel. Check the audit log before adding a replacement.`,
    sectionsFailed: "Saving is paused because the Jamf sections could not be read. Check that LoonInspect is running, then copy any changes and reopen this form.",
    noSections: "LoonInspect returned no Jamf sections. A collection of this kind needs at least one section. Check the server version and reopen this form.",
    // A read that failed (#1337), which is never `empty`: the first when there is nothing to
    // show, the second over the rows last read.
    errorLoading:
      "This connection's collections could not be read, which is not the same as having none. Check that LoonInspect is running, then reload this page. If it says this again, follow troubleshooting.md §39, step 6.",
    errorRefreshing:
      "This list was not refreshed, because its collections could not be read again. It still shows what was last read, so a change you just made may not show. Check that LoonInspect is running, then reload this page. If the list cannot be read then either, follow troubleshooting.md §39, step 6.",
    colName: "Name",
    colKind: "Kind",
    colWhat: "What",
    colWhen: "When",
    colLastRun: "Last run",
    colNextDue: "Next due",
    kinds: {
      recent_activity: "Recent Jamf activity",
      device_sweep: "Device sweep",
      catalog: "Group catalog",
      webhook: "Webhook"
    } as Record<string, string>,
    sectionsCount: (n: number) => `${n} section${n === 1 ? "" : "s"}`,
    allSections: "All sections",
    selectorLabel: "Filter",
    noSelector: "All devices",
    // An Addigy connection has one collection, and only its schedule can be changed (#1228).
    addigyIntro: "One sweep reads every Mac in this organization: its facts, installed apps, custom facts, policies and profiles. Choose when it runs.",
    quarantineCount: (n: number) => `${n} EA${n === 1 ? "" : "s"} quarantined`,
    catalogWhat: "Smart and static group definitions, including smart group criteria",
    webhookWhat: "Scope of the fetch a webhook triggers",
    eventDriven: "Event-driven",
    frequency: {
      hourly: "Hourly",
      daily: "Daily",
      weekly: "Weekly",
      quarter_hourly: "Every 15 minutes",
      every_n_days: "Every N days"
    } as Record<string, string>,
    scheduleHourly: (minute: string) => `Hourly at :${minute}`,
    scheduleDaily: (time: string, zone: string) => `Daily at ${time} ${zone}`,
    scheduleWeekly: (day: string, time: string, zone: string) => `Weekly on ${day} at ${time} ${zone}`,
    scheduleEveryN: (n: number, time: string, zone: string) => `Every ${n} days at ${time} ${zone}`,
    weekdays: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    never: "Never",
    runOk: "OK",
    runFailed: "Failed",
    runSkipped: "Skipped",
    runSummary: (devices: number, groups: number) => `${devices} device${devices === 1 ? "" : "s"}, ${groups} group${groups === 1 ? "" : "s"}`,
    disabled: "Disabled",
    enable: "Enable",
    disable: "Disable",
    runNow: "Run now",
    runQueued: "Queued",
    runError: "Could not start the run.",
    // A click that joined a run already in flight, not a refusal: the job id is the one
    // to watch, and nothing was queued behind it (#582).
    runAlreadyRunning: (jobId: string) =>
      `Already running on this connection — job ${jobId}. Nothing was queued behind it; Recent runs on the front page shows that job.`,
    edit: "Edit",
    delete: "Delete",
    deleteConfirm: (name: string) => `Delete collection "${name}"?`,
    // For a delete refused without a sentence of the server's, or never answered: it may have worked.
    errorDeleting:
      "LoonInspect did not confirm the delete and gave no reason, so this collection may still be there. Reload this page, and if it is still listed, delete it again. If that fails too, follow troubleshooting.md §39, step 6.",
    setUp: "Set up",
    closeSetUp: "Close",
    webhookOffWhat: "Off: webhooks still arrive, and fetch every section",
    // The webhook setup panel under the Webhook row (#406). Jamf Pro's own labels are
    // quoted as Jamf spells them and are not translated: they are what the admin looks
    // for on Jamf's form.
    webhookSetup: {
      title: "Webhook setup · Jamf Pro",
      intro:
        "Everything Jamf Pro's webhook form asks for: the address to post to, the header to send, and which events. Jamf Pro calls this address; nothing here calls Jamf to set it up.",
      status: {
        inactive: "This connection is inactive, so every webhook is refused.",
        off: "Receiving is off. Every webhook is refused until it is turned on.",
        noSecret: "Receiving is on, but no secret is set, so every webhook is refused.",
        receiving: "Receiving webhooks."
      } as Record<string, string>,
      turnOn: "Turn on",
      turnOff: "Turn off",
      turnOnMakesSecret: "Turning it on makes a secret too, and shows its header once.",
      lastRun: (when: string, outcome: string) => `Last webhook run: ${when}, ${outcome}.`,
      runOutcomes: { running: "running", succeeded: "succeeded", failed: "failed", interrupted: "interrupted" } as Record<
        string,
        string
      >,
      noRun: "No webhook run in the last 30 days. A refused webhook leaves none: its reason is in the container log.",
      lastRunUnreadable: "The last webhook run could not be read.",
      addressLabel: "1. The address Jamf Pro posts to",
      addressHint:
        "Jamf Pro must reach this address over HTTPS. A Jamf Cloud instance cannot reach a private name or a laptop.",
      originWarning: {
        localhost:
          "This is a localhost address: only this machine can reach it, and Jamf Pro never can. Open LoonInspect by the name Jamf Pro will use, and this address follows.",
        private:
          "This is a private address. Only a Jamf Pro on the same network can reach it; a Jamf Cloud instance cannot.",
        http: "This address is plain http. The header is the whole authentication, and over http anyone on the path can read it. Serve LoonInspect over HTTPS before pointing Jamf Pro at it."
      } as Record<string, string>,
      headerLabel: "2. The header Jamf Pro sends",
      headerHint: "Jamf Pro's Header Authentication takes a JSON object of header names and values. This is that object.",
      headerOnce: "LoonInspect cannot show this again. Copy it now; if you lose it, Rotate.",
      headerDone: "Done",
      secretSet: "A secret is set. LoonInspect cannot show it again; Rotate makes a new one and shows its header once.",
      noSecret: "No secret is set yet, so every webhook is refused.",
      generate: "Generate secret",
      rotate: "Rotate",
      rotateConfirmTitle: "Rotate the webhook secret?",
      rotateConfirm:
        "The current secret stops working the moment you save. Jamf Pro's webhooks are refused until you paste the new header into each of them.",
      rotateNow: "Rotate now",
      ownSecret: "Use a secret of my own",
      ownSecretHide: "Cancel",
      ownSecretLabel: "Your secret",
      ownSecretHint: "Anything Jamf Pro can send in a header. A generated secret is stronger than a typed one.",
      ownSecretSave: "Save secret",
      copy: "Copy",
      copied: "Copied",
      jamfTitle: "3. In Jamf Pro",
      jamfSteps: [
        "Settings › Global › Webhooks › New.",
        "Webhook URL: the address above.",
        "Authentication Type: Header Authentication. Paste the header above, exactly as it is shown.",
        "Content Type: JSON.",
        "Webhook Event: ComputerInventoryCompleted. Save, then add a second webhook, the same except for ComputerAdded."
      ],
      guide: "The Jamf Pro side, step by step",
      readOnly: "Changing any of this needs permission to edit connections.",
      error: "Could not save. Nothing changed."
    },
    form: {
      createTitle: "New collection",
      editTitle: "Edit collection",
      name: "Name",
      kind: "Kind",
      kindHelp: "A device sweep refreshes groups and reads inventory. A catalog reads smart and static groups, extension attribute definitions, departments, and buildings. A webhook collection has no schedule and defines what to fetch when Jamf sends a webhook.",
      enabled: "Enabled",
      enabledWebhookHelp:
        "A webhook collection sets only what each webhook fetches. Turning it off does not stop webhooks: they keep arriving and fetch every section instead. Receiving is switched under Set up on the Webhook row.",
      sections: "Sections",
      sectionsHelp: "Only these sections are requested from Jamf and hashed. Narrowing a collection is recorded as an aperture change, not as the omitted sections disappearing. Extension attributes are reported inside the section an admin displays them under, so asking for them also reads General, Hardware, Operating System, User and Location and Purchasing.",
      carriesExtensionAttributes: "carries extension attributes",
      selectAll: "Select all",
      selectNone: "Select none",
      selector: "Device filter (Jamf RSQL)",
      selectorHelp: "Pushed into Jamf's query, so unselected devices cost no API budget. Leave empty for every device.",
      selectorPresets: {
        all: "All devices",
        managed: "Managed only",
        unmanaged: "Unmanaged only"
      } as Record<string, string>,
      pageSize: "Page size override",
      pageSizePlaceholder: "Inherit from connection",
      pageSizeHelp: "Devices per inventory page for this collection only. Empty inherits the connection's setting; a narrow collection (few sections) can take bigger pages than the connection's full-section worst case.",
      quarantine: "Quarantined extension attributes",
      quarantineHelp: "Definition ids of extension attributes that change on every recon (uptime, battery, free disk). Their values are not hashed, so they cannot churn the ledger.",
      schedule: "Schedule",
      frequency: "Frequency",
      time: "Time",
      minute: "Minute",
      weekday: "Weekday",
      intervalN: "Every N days",
      timezone: "Timezone",
      timezoneHelp: "IANA name, e.g. America/Chicago. The time is kept on this clock across DST.",
      save: "Save",
      saving: "Saving…",
      cancel: "Cancel",
      error: "Could not save the collection."
    }
  },
  changes: {
    historical: {
      subjectKind: "Subject type",
      subjectKinds: { computer: "Computer", computer_group: "Computer group" } as Record<string, string>,
      title: "Device attributes at the observation",
      hint: "These filters use values recorded with each change. Missing historical attributes remain unknown and do not match a filter; current device state is never substituted.",
      connection: "Connection ID",
      model: "Model contains",
      osVersion: "Observed OS version starts with",
      fileVault: "FileVault state",
      site: "Site ID",
      department: "Department ID",
      managed: "Managed by MDM",
      user: "Assigned user contains",
      any: "Any",
      yes: "Yes",
      no: "No",
      field: "Changed field",
      anyField: "Any field",
      changedTo: "Changed to exactly",
      scalarHint: "Choose a section and scalar field. Named entries such as applications use the named-entry search above.",
      start: "Observed from (inclusive)",
      end: "Observed until (exclusive)",
      zone: "Times use your browser timezone:",
      invalidTime: "This time window cannot be applied. Enter valid local times; a time skipped by daylight saving does not exist. Check the displayed timezone.",
      reversed: "This time window cannot be applied: the end must be later than the start. Adjust the observation window.",
      example: "Example: OS changed to 27.2.1",
      exampleHint: "Sets Operating system → OS version → exactly 27.2.1, keeping the time window and historical device filters. Named-entry, level and observation-link filters are cleared.",
      observationHint: "Counts are observed transitions, not installation timestamps or unique people. Repeated transitions count once per device in the device total. A first observation cannot establish a prior change; retained history and tracking policy limit coverage.",
      policyError: "Changed-field choices could not be loaded. Retry loading the change policy; existing filters still apply.",
      retry: "Retry field choices",
      apply: "Apply field, time and device filters",
      resolvedUser: "Assigned user from shared link",
      fieldRequired: "Choose a scalar field in the selected section before entering a target value."
    },
    matching: (changes: number, devices: number) => `${changes} matching changes · ${devices} distinct devices`,
    title: "Changes",
    // No claim here that the page cannot keep. The second sentence used to promise
    // "every row links back to the two observations it was derived from" — there has
    // never been such a link, on this page or any other (#307).
    description:
      "The change log for each device, between observation periods. Every row is one your change-tracking policy decided mattered.",
    search: "Device search",
    searchPlaceholder: "Device name, serial, or MDM id",
    artifact: "Named-entry search",
    artifactPlaceholder: "App name, bundle id, username, group…",
    // What the parameter accepts, and what it refuses. `artifact` matches four
    // expressions and paths is not one of them, deliberately (`api/changes.py`) — so the
    // box says so rather than answering a reasonable guess with an empty feed.
    artifactHint: "App, account, group or profile — not paths, and not the values themselves.",
    filterTo: (name: string) => `Filter to ${name}`,
    clearFilter: "Clear this filter",
    subjectChip: (label: string) => `Changes on ${label}`,
    // The window the Overview's link sets (#107) has no control either, and a filter the page
    // applies is never one the page hides (#443).
    sinceChip: (start: string) => `Observed since ${start}`,
    // The ten filters with no control on this page (#447), each named while it is applied.
    // Values are shown as they matched, because that is what a reader compares to the rows.
    hiddenChips: {
      trigger: (found: string) => `Found by ${found}`,
      span: "One observation",
      version: (value: string) => `Moved to version ${value}`,
      model: (value: string) => `Model matching “${value}”`,
      osVersion: (value: string) => `OS version ${value}`,
      fileVault: (state: string) => `FileVault: ${state}`,
      site: (id: string) => `Jamf site ${id}`,
      department: (id: string) => `Jamf department ${id}`,
      departmentNamed: (name: string) => `Department “${name}”`,
      managed: "Managed by MDM",
      unmanaged: "Not managed by MDM",
      // A person filter reads as a person (#446); `unresolved` is a token nothing matched.
      person: {
        named: (name: string) => `Assigned user ${name}`,
        matching: (value: string) => `Assigned user matching “${value}”`,
        unresolved: "Assigned user this link no longer names"
      }
    },
    // What started the observation a change was found in.
    triggers: { sweep: "a sweep", manual: "a manual run", webhook: "a webhook" } as Record<string, string>,
    // Jamf's own words for disk-encryption state, as the ledger stores them.
    fileVaultStates: {
      BOOT_ENCRYPTED: "the boot volume is encrypted",
      NOT_ENCRYPTED: "not encrypted",
      ENCRYPTED: "encrypted"
    } as Record<string, string>,
    level: "Level",
    anyLevel: "Any level",
    section: "Section",
    anySection: "Any section",
    // The kinds themselves are `changeKinds` below, the words the table's Change column
    // already shows, so a row and the filter that finds it read the same.
    change: "Change",
    anyChange: "Any change",
    // #437: the Change filter's two vocabularies, said where they bite. A list section's
    // entries are Added, Removed or Updated; every other section's values are only ever
    // Changed. The first pair is the line under the filters when choosing a section put
    // Change back to Any change; the second is the empty table's reason for a pair that
    // can never match, which a hand-edited link can still carry.
    changeReset: {
      entry: (section: string) => `Change reset to Any change: ${section} records Added, Removed and Updated.`,
      field: (section: string) => `Change reset to Any change: ${section} records only Changed values.`
    },
    neverMatches: {
      entry: (section: string) => `${section} records Added, Removed and Updated — never Changed.`,
      field: (section: string) => `${section} records only Changed values — never Added, Removed or Updated.`
    },
    apply: "Apply",
    // Beside Apply: every filter back to the unfiltered feed, and the Prompt box emptied.
    clearAll: "Clear",
    clearAllTitle: "Clear every filter and the Prompt box",
    loading: "Loading changes…",
    // Three empty tables, three sentences (#437). `empty` is only for a log with no row in
    // it and no filter set: under a mistyped app name it told the operator the log was
    // empty. `emptyPastEnd` is a page number past the last page, where rows do match.
    empty: "No changes yet — they appear from the second observation of a device onward.",
    emptyFiltered: "No changes match these filters.",
    emptyPastEnd: "No changes on this page — it is past the last page of results.",
    errorLoading: "Could not load changes.",
    colWhen: "Observed",
    colDevice: "Device",
    colWhat: "What",
    colChange: "Change",
    colWhatChanged: "What changed",
    levels: { high: "High", normal: "Normal", low: "Low" } as Record<string, string>,
    recordedAddition: "Recorded addition.",
    recordedRemoval: "Recorded removal.",
    listedBoth: "Both observations listed the Mac in this group.",
    unidentifiedGroup: "The entry has no usable group ID. Which group it refers to is unknown.",
    previousMembershipUnknown: "The Mac was listed as a member. Earlier membership is unverified.",
    currentMembershipUnknown: "The Mac was previously listed as a member. Membership at this observation is unverified.",
    changeKinds: { changed: "Changed", added: "Added", removed: "Removed", updated: "Updated" } as Record<string, string>,
    entryKinds: {
      application: "Application",
      extension_attribute: "Extension attribute",
      group_membership: "Group",
      configuration_profile: "Profile",
      local_user_account: "Local account",
      certificate: "Certificate",
      software_update: "Pending update"
    } as Record<string, string>,
    // The closed section vocabulary the filter offers, all fifteen. The first eight are
    // the scalar sections (the same names `changeTracking.sections` labels for the policy
    // page); the last seven are the list sections, named as sections rather than as the
    // single entries `entryKinds` above labels.
    sections: {
      general: "General",
      hardware: "Hardware",
      operating_system: "Operating system",
      user_and_location: "User and location",
      purchasing: "Purchasing",
      security: "Security",
      disk_encryption: "Disk encryption",
      definition: "Group definition",
      applications: "Applications",
      extension_attributes: "Extension attributes",
      group_memberships: "Group memberships",
      configuration_profiles: "Configuration profiles",
      local_user_accounts: "Local accounts",
      certificates: "Certificates",
      software_updates: "Pending updates"
    } as Record<string, string>,
    systemAppsUpdated: (n: number) => `${n} Apple system app${n === 1 ? "" : "s"} updated with the OS`,
    criteriaMoved: "criteria moved",
    deviceDrifted: "device drifted",
    count: (n: number) => `${n} change${n === 1 ? "" : "s"}`,
    pageOf: (page: number, pages: number) => `Page ${page} of ${pages}`,
    previous: "Previous",
    next: "Next",
    // The Prompt bar: a question in, the filters below moved. Every line here is written
    // by code; the one model-authored string on the page is `unsupported`, shown as text.
    prompt: {
      label: "Prompt",
      placeholder: "Which computers installed Wireshark?",
      // The picker beside the box: each option is "{card} · {model}".
      model: "Model",
      ask: "Ask",
      asking: (provider: string) => `Asking ${provider}…`,
      // The banner leads, from the handoff's showBanner: what state this is, then the
      // server's own sentence for why.
      unavailable: "AI search unavailable — the filters below still work.",
      unparseable: "Could not interpret that — try the filters directly.",
      // A question the filters cannot answer: nothing ran, the filters are as they were.
      // The server's sentence under it says why and what to ask instead. It takes the noun
      // for whatever asked, because the same sentence is said on a page that has no Prompt
      // bar — the AI lever on Posture › Vulnerabilities (#534) — and naming the wrong
      // control is telling the reader to look for something that is not there.
      invalid: (bar: string) => `Invalid question — ${bar} can't answer it, so nothing was run.`,
      barName: "the Prompt bar",
      closeAsAllowed: "Filtered as close as these controls allow.",
      // Only for a request that never reached the server. Something that answered without
      // a reason — a plain-text 500, a proxy's 502 — gets its status and the app's log.
      askFailed: "The question did not reach this server. Check that LoonInspect is running, then reload the page.",
      askNoReason: (status: number) => `The server answered ${status} without a reason. Check docker compose logs app for the error.`,
      askUnreadable: "The server answered, but not in a form this page can read. Check docker compose logs app for the error.",
      // A read that failed, as a clause: "…could not check its settings: <reason>. Check…".
      reasonStatus: (status: number) => `the server answered ${status} without a reason`,
      reasonNoAnswer: "this server did not answer",
      reasonUnreadable: "the server's answer could not be read",
      statusFailed: (bar: string, reason: string) =>
        `${bar.charAt(0).toUpperCase()}${bar.slice(1)} could not check its settings: ${reason}. Check docker compose logs app.`,
      // The operator moved the filters by hand while the question was out; the answer
      // would have overwritten them, so it is not applied.
      staleReply: "The answer came back after the filters changed, so it was not applied. Ask again to apply it.",
      // A correction widened the model's answer (ruled 1C, #436): a name dropped, a
      // section, level or change the page does not have read as any, or a field it does not
      // use that held a value. It would search for more than the model named, so it waits
      // for the operator's Apply.
      proposalLead: (n: number): string =>
        n === 1
          ? "The model's answer needed a correction that widens the search, so it was not applied."
          : "The model's answer needed corrections that widen the search, so it was not applied.",
      proposalNext: "Check the filters it would set, then apply them, or rephrase the question.",
      // closeAsAllowed, for filters not yet applied: the caveat is part of what to check.
      proposalCloseAsAllowed: "These filters would be as close as these controls allow.",
      proposalReadbackNone: "Would show all changes",
      proposalReadbackLead: "Would show changes",
      applyProposal: "Apply these filters",
      readbackNone: "Showing all changes",
      readbackLead: "Showing changes",
      readbackDevice: (q: string) => `for a device matching “${q}”`,
      readbackArtifact: (name: string) => `named “${name}”`,
      readbackSection: (section: string) => `in ${section}`,
      readbackLevel: (level: string) => `at ${level.toLowerCase()} level`,
      readbackChange: (kind: string) => `that were ${kind}`,
      readbackModel: (model: string) => `on Macs whose model matches “${model}”`,
      readbackOsVersion: (version: string) => `on Macs observed on OS ${version}`,
      readbackDepartment: (id: string) => `on Macs in Jamf department ${id}`,
      readbackDepartmentNamed: (name: string) => `on Macs in department “${name}”`,
      readbackManaged: "on Macs managed by MDM",
      readbackUnmanaged: "on Macs not managed by MDM",
      observedTime: (iso: string) => new Date(iso).toLocaleString("en"),
      readbackSince: (start: string) => `observed since ${start}`,
      answerNone: "No changes match.",
      answerHeadline: (computers: number, changes: number) =>
        `${computers} computer${computers === 1 ? "" : "s"}, ${changes} change${changes === 1 ? "" : "s"}.`,
      answerKinds: { added: "added", removed: "removed", updated: "updated", changed: "changed" },
      // When (#443). "Observed" is the Mac's own inventory time, the table's Observed column,
      // so the box states an observation and never an install — and states the inventory
      // before it, which is the other end of the window the change happened in.
      answerWhenOne: (observed: string) => `Observed ${observed}.`,
      answerWhenSpan: (oldest: string, newest: string) => `Observed from ${oldest} to ${newest}.`,
      answerWindowDevice: (previous: string) =>
        `The inventory before it, ${previous}, did not show this change, so it happened between the two.`,
      answerWindowOurs: (from: string, to: string) =>
        `Its inventory time did not move, so this came from the MDM's copy or from what LoonInspect reads: seen here between ${from} and ${to}.`,
      answerDeviceId: (id: string) => `Device ID ${id}`,
      answerMore: (n: number) => `+${n} more`,
      answerOther: (n: number) => `Plus ${n} change${n === 1 ? "" : "s"} on groups or definitions.`,
      answerOtherOnly: (n: number) => `${n} change${n === 1 ? "" : "s"} on groups or definitions, none on computers.`,
      repairs: (n: number) => `Corrections to the model's answer (${n})`
    }
  },
  changeTracking: {
    title: "Change tracking",
    description: "Every field the ledger observes carries a level — high (security posture, privileged accounts, management state, hardware identity), normal (inventory) or low (cosmetic, asset metadata, fleet-wide noise). The level sets the default; flip anything you like. Only your flips are stored, so untouched rows follow future defaults. History is kept regardless — turning something on later can be replayed.",
    loading: "Loading policy…",
    errorLoading: "Could not load the change-tracking policy.",
    errorSaving: "Could not save the policy.",
    saved: "Saved.",
    presetTitle: "Preset",
    presetHelp: "Which levels are on unless you say otherwise.",
    presets: { high: "High only", normal: "High + normal (default)", low: "Everything" } as Record<string, string>,
    systemApps: "Log Apple system apps (/System) individually",
    systemAppsHelp: "Off by default: a macOS update bumps sixty-odd system apps at once, so they collapse into the OS update as a count.",
    showLow: "Show low-level fields",
    entriesTitle: "Lists — applications, accounts, groups, profiles, certificates",
    added: "added",
    removed: "removed",
    fieldsTitle: "Fields",
    sections: {
      general: "General",
      hardware: "Hardware",
      operating_system: "Operating system",
      user_and_location: "User and location",
      purchasing: "Purchasing",
      security: "Security",
      disk_encryption: "Disk encryption",
      definition: "Group definitions"
    } as Record<string, string>,
    levels: { high: "high", normal: "normal", low: "low" } as Record<string, string>,
    mutedGroups: "Muted groups",
    mutedGroupsHelp: "Joining or leaving these groups is not logged — for groups that churn by design.",
    mutedEas: "Muted extension attributes",
    mutedEasHelp: "Value changes of these attributes are not logged. Quarantine (on the collection) goes further and keeps them out of the ledger entirely.",
    noneKnown: "None observed yet.",
    save: "Save",
    saving: "Saving…",
    reset: "Reset to defaults",
    overrideCount: (n: number) => `${n} override${n === 1 ? "" : "s"}`
  },
  ai: {
    explainSettings: {
      readOnly: "You need the system:write permission to edit these settings.",
      title: "Explain this",
      enable: "Enable Explain this",
      provider: "Saved connection",
      choose: "Choose a saved connection",
      missing: "Selected connection is unavailable",
      sources: "Evidence sources",
      inventory: "Inventory",
      change_log: "Change log",
      definitions: "Definitions",
      fields: "Fields eligible to be sent",
      empty: "No model fields are registered for the selected sources.",
      destination: "Destination",
      pinned: "Pinned model",
      loaded: "Prefer a loaded Ollama model",
      preferences: "Model preference order",
      fallback: "Fallback model",
      windowCheck: "Explain checks the selected model’s input limit when you ask.",
      savedWindow: "Saved fallback limit (tokens)",
      connectionHelp: "Configure this connection under Endpoint",
      disclosureHelp: "The selected sources determine which facts Explain can use. For a custom attribute, its reported value stays in Verified facts. A script-backed attribute can share its input type and script status. Its script body stays private.",
      save: "Save Explain settings",
      saved: "Explain settings saved.",
      loadError: "Could not load Explain settings. Reload this page to retry.",
      saveError: "Could not save Explain settings. Check that the selected connection is still saved and retry."
    },
    inventorySummary: {
      readOnly: "You need the system:write permission to edit these settings.",
      automatic: "Automatic",
      privateOnly: "Automatic uses only this machine or your private network.",
      bothEligible: "New summaries can use Apple Foundation Models or the OpenAI-compatible service.",
      oneEligible: (name: string) => `Only ${name} qualifies now. Automatic stays selected. Check the other connection under Endpoint.`,
      noEligible: "No saved service qualifies. Queued summaries can wait up to one hour. Check your private connections under Endpoint.",
      consentMissing: "Inference consent is off. Queued summaries are dropped. Grant consent above for future summaries.",
      aiDisabled: "AI features are off. Queued summaries are dropped. Enable AI features for future summaries.",
      configureEndpoint: "Configure this provider under Endpoint",
      saveEndpointFirst: "Save the provider’s connection before enabling summaries.",
      providerNotOffered: "This provider is unavailable here. Choose another inventory summary provider.",
      checkingConnections: "Waiting for saved connections. Reload Settings › AI if they cannot be read.",
      "title": "Inventory summaries",
      "description": "Only meaningful changes send a separate SIEM briefing: apps and their findings, OS version and build, FileVault, SIP, Gatekeeper, the firewall, and the extension attributes the Change Log records. No changes means “No updates” locally, with no AI call or extra SIEM event. Pending summaries expire after one hour.",
      "disclosure": "The selected saved endpoint receives app names, versions, finding counts, selected posture changes, the names and values of extension attributes that changed, and your preference. Mute a definition in Settings → Change tracking to keep its values off the endpoint. Device identity and CVE lists remain in deterministic evidence. Enable the flag and consent above before enabling summaries.",
      "enable": "Enable inventory summaries",
      "provider": "Inventory summary provider",
      "compatible": "OpenAI-compatible",
      "preference": "Customer emphasis / tone",
      "placeholder": "Emphasize encryption regressions and new critical findings.",
      "preferenceHelp": "/500 characters. Preference affects prose only; it cannot authorize actions or change deterministic evidence.",
      "pause": "Apple FM pause between background calls (seconds)",
      "save": "Save inventory settings",
      "saving": "Saving…",
      "saved": "Inventory summary settings saved.",
      "loadError": "Could not load inventory summary settings.",
      "saveError": "Could not save settings.",
      "metricsTitle": "Inventory AI",
      "providerUnavailable": "Provider unavailable",
      "unavailable": "Summary metrics unavailable. Last values may be stale.",
      "window": "Last 24 hours · one-minute counters · operational measurements, not a capacity benchmark",
      "success": "Successful jobs / attempts",
      "dropped": "Dropped or failed / received",
      "overloads": "Rate-limit responses",
      "latency": "Mean latest-attempt latency",
      "queued": "Queued",
      "cached": "Cache hits",
      "noUpdates": "No updates",
      "attempts": "Attempts",
      "oldest": "Oldest queued",
      "none": "None",
      "asOf": "As of",
      "diagnostics": "Outcomes requiring attention"
    },
    title: "AI",
    // The page began as a test box (#319). It now also holds the settings of the features that use a saved card.
    description:
      "Connect the model services that LoonInspect's AI features use, and set up inventory summaries and Explain this. This server makes every call, never your browser. An API key is stored encrypted and never shown again.",
    onThisPage: "On this page",
    // Settings › AI holds three sections since #1396. These are the page's own words around them.
    sections: "Sections of this page",
    sectionNoAccess: (section: string) => `You don't have access to ${section}.`,
    parts: {
      "inventory-summaries":
        "Device summaries: a short note on what changed on a Mac, shown in its device history and sent to your SIEM. Turn them on and choose the service here.",
      "explain-this": "An explanation of one change or value, when someone asks for it. Choose the connection and which facts it may use.",
      "ai-endpoint":
        "Save a model service here, or use the test box to send it one prompt. Features with no settings on this page, such as the Prompt bars and Ask, use a saved service too. Each test writes a share-log row naming the destination, the model asked for and the one field that left, the prompt."
    },
    on: "On",
    off: "Off",
    flagLabel: "AI features flag",
    flagHelp: "Change it under Feature Flags",
    consentLabel: "AI-inference consent",
    consentOn: "Granted",
    consentOff: "Not granted",
    consentToggleOn: "Grant consent",
    consentToggleOff: "Withdraw consent",
    consentGrantedNotice: "Consent granted.",
    consentWithdrawnNotice: "Consent withdrawn.",
    consentHelp: "Whether any byte may leave this pod for inference. The same consent lane as community data sharing.",
    detectionHeading: "Where LoonInspect runs",
    nativeMac: "LoonInspect is running directly on this Apple silicon Mac.",
    nativeAppleHelp: "Choose the built-in model on this Mac or connect to fm serve.",
    listedModels: "Models from this endpoint",
    chooseListedModel: "Choose a listed model",
    modelsLoadFailed: "Could not read the model list. Check the base URL, enter a key if the endpoint requires one, and try again.",
    noListedModels: "The endpoint returned no models. Check its base URL and available models, or enter a model name.",
    detectionDockerDesktopMac: "Docker Desktop on macOS detected.",
    detectionDockerDesktop: "Docker Desktop detected; the host OS could not be told from inside the container.",
    detectionUnknown: "Runtime not recognised from inside the container. Pick a card yourself.",
    detectionEvidence: "Evidence",
    // #404: the card list follows the reading now, so the panel says when a card is held
    // back and why — a withheld card must not read as a feature this build lost.
    detectionAppleCardOffered: "The Apple Foundation Models card is the one for this setup.",
    appleCardWithheld:
      "The Apple Foundation Models card is not offered here: it needs Docker Desktop on an Apple Silicon Mac with host.docker.internal resolving from inside this container, which the evidence above does not show.",
    // #474: the same card on a server that holds settings saved for it — restored from a
    // Mac, or moved to another runtime. The card is here so Remove is: the Changes Prompt
    // bar dials what is saved wherever this runs, and the only way off used to be a curl.
    appleCardSavedOnly:
      "This card is on screen because this server holds settings saved for it, not because it can work here: fm serve runs on a Mac this container cannot reach, and Remove takes those settings off this server.",
    baseUrlNoLocalDefault:
      "host.docker.internal does not resolve from this container, so the local default cannot work here. Type the address of an endpoint this container can reach.",
    providersHeading: "Endpoint",
    providerLabels: {
      apple_fm: "Apple Foundation Models",
      openai_compatible: "OpenAI-compatible",
      anthropic: "Anthropic"
    },
    providerHelp: {
      apple_fm:
        "Click here if LoonInspect runs under Docker Desktop on this Mac and Apple's own `fm serve` is running (macOS 27.2 or later, M2 or newer; port 1976).",
      openai_compatible:
        "Ollama on this Mac by default. Also OpenAI itself, a gateway, LM Studio or vLLM. Bring your own URL and key.",
      anthropic: "The Messages API. Bring your own key."
    },
    // The same card where there is no Mac host to default to (#404).
    openaiHelpNoLocalDefault:
      "OpenAI itself, a gateway, LM Studio, vLLM, or an Ollama this container can reach. Bring your own URL and key.",
    // The Anthropic card's second line (Kyle, 2026-12-15). Some models answer every request from an
    // organization under zero data retention with 400 (troubleshooting §54). Anthropic's list of them
    // grows, so the line gives examples and both ways out, never the whole list (#1204).
    anthropicCardRetention:
      "Some Claude models, such as Fable 5.2 and Opus 5.6, need Anthropic's 30-day data retention. If your organization is under zero data retention, choose a model without that rule, or turn on 30-day retention for the workspace in the Claude Console.",
    appleGuide: "How to set up Apple's on-device model with Docker Desktop",
    otherRuntimes: "Running under OrbStack, Colima or Podman? Not supported yet. Type the URL instead.",
    baseUrl: "Base URL",
    model: "Model",
    apiKey: "API key",
    apiKeyOptional: "optional",
    apiKeyRequired: "required",
    loadModels: "Load models",
    loadingModels: "Asking…",
    modelsLoaded: (n: number, ms: number) => `${n} model${n === 1 ? "" : "s"} listed by the endpoint in ${ms} ms.`,
    modelsListNote: "A list does not show that a request will be answered. Send a test prompt to check that.",
    modelNotListed: "The endpoint did not list this model. It may still accept it.",
    // #738: the server refuses any other model on the Apple card — on Send, on Save, and
    // wherever a card saved by an older build is dialled.
    appleModelOnly:
      "The Apple card uses only Apple's on-device model, system: Send and Save refuse any other. pcc is Private Cloud Compute, which runs on Apple's servers, not on this Mac. An admin saves the card again with the model system.",
    verifiedContext: "Verified context limit (tokens)",
    requestTimedOut: "The request timed out.",
    requestFailed: "The request failed.",
    needsWrite: "This action requires the system:write permission.",
    needsFlag: "Enable the ai_features flag on the server.",
    needsConsent: "Grant consent for AI requests above.",
    consentUnknown: "Consent could not be confirmed. Reload the page to try again.",
    needsUrl: "Enter a base URL first.",
    needsModel: "Enter a model first.",
    needsPreview: "Run Preview model selection before sending.",
    invalidLimit: "Enter a whole number from 1 to 2147483647 for the verified context limit or leave it blank.",
    verifiedContextHelp: "Enter the active limit you verified for this base URL, host reach and model. The limit applies when the selected model omits its window.",
    reasoningEffort: "Reasoning effort",
    reasoningDefault: "Endpoint default",
    reasoningDefaultHelp: "Endpoint default sends no effort setting, so the model works at its own default level. That level differs by model.",
    prompt: "Prompt",
    promptDefault: "Tell me a joke.",
    send: "Send",
    sending: "Sending…",
    sendBlocked: "Sending needs the flag on, consent granted, system:write, and every field filled.",
    sendFailed: "The request could not be sent.",
    // Beside Send, whatever came back: the panel below holds the reply or the reason.
    resultBelow: (outcome: string) => `${outcome}. Details are below.`,
    resultHeading: "Reply",
    outcome: {
      answered: "Answered",
      empty: "Empty reply",
      budget_exhausted_thinking: "Budget exhausted while thinking",
      refused: "Declined by the provider",
      context_window_exceeded: "Context window exceeded",
      error: "Failed"
    },
    anthropicEffortHelp:
      "On supported Claude models, none and minimal both request low effort. The model can still think. Haiku 4.5 ignores this setting.",
    anthropicBudgetHelp:
      "Claude spent its token budget thinking. Ask a narrower question or set Reasoning effort to low on a supported model, then send again.",
    budgetExhaustedHelp:
      "The model spent its whole token budget thinking and never answered. Set reasoning effort to none, or raise the budget.",
    refusedHelp:
      "Anthropic declined this request, and nothing the model wrote was kept. Security facts about a fleet can set off its safety check. Sending it again to the same model is not the fix; troubleshooting.md §54 names the model to try instead.",
    // Anthropic's model_context_window_exceeded stop: the request and the reply filled the
    // model's context window before it finished (Kyle, 2026-12-15).
    contextWindowHelp:
      "The request and the reply filled the model's context window before it finished, so nothing the model wrote was kept. Ask about less at once, or choose a model with a larger window; troubleshooting.md §54 has the steps.",
    reasoning: "Reasoning (collapsed)",
    destination: "Destination",
    latency: "Latency",
    tokens: "Completion tokens",
    finish: "Finish reason",
    loadFailed: "Could not load the AI page.",
    saveFailed: "Could not update the consent.",
    // Saved cards — what the Changes Prompt bar dials. The key is never read back, so
    // the field says one is there instead of showing it.
    keySaved: "Leave blank to keep the saved key. Tests and model requests use it only at the saved address.",
    unsavedPill: "Unsaved changes",
    testedDraft: "This test used settings that were unsaved when you sent it.",
    savedPill: "Saved",
    savedBy: (when: string, who: string | null) => (who ? `Saved ${when} by ${who}` : `Saved ${when}`),
    save: "Save",
    saving: "Saving…",
    saveBlocked: "Saving needs the flag on, system:write, a base URL and a model.",
    saveBlockedUnread:
      "Save is unavailable: the saved cards could not be read, and saving could replace one of them with the values shown here. Reload this page. If it says this again, follow troubleshooting.md §13, step 7.",
    savedNotice: "Saved on this server.",
    configSaveFailed: "The settings could not be saved.",
    remove: "Remove",
    removing: "Removing…",
    removeConfirm: (provider: string) => `Remove the saved ${provider} settings? A saved key goes with them.`,
    removedNotice: "Removed from this server.",
    configRemoveFailed: "The saved settings could not be removed.",
    // A Remove answered 404: another tab or admin got there first. The page re-reads.
    alreadyRemoved: "These settings were already removed from this server.",
    cancel: "Cancel",
    // The two reads behind the Prompt bar load apart from the page's own, so either
    // failing costs its own line instead of the whole page.
    configsLoadFailed: (reason: string) => `Could not read the saved providers: ${reason}. Check docker compose logs app.`,
    promptStatusLoadFailed: (reason: string) =>
      `Could not read whether the Changes Prompt bar shows: ${reason}. Check docker compose logs app.`,
    promptBarShown: (provider: string, saved: number) =>
      saved > 1
        ? `Changes Prompt bar: shown (uses ${provider} unless a user picks another; ${saved} providers saved)`
        : `Changes Prompt bar: shown (uses ${provider})`,
    promptBarHidden: (reason: string) => `Changes Prompt bar: hidden — ${reason}`,
    promptBarHiddenBare: "Changes Prompt bar: hidden",
    promptBarReasons: {
      flag_off: "the AI features flag is off. Turn it on under Feature Flags.",
      consent_off: "AI-inference consent is not granted. Grant it on this page.",
      no_provider: "no provider is saved. Fill in a card and press Save."
    }
  },
  featureFlags: {
    title: "Feature Flags",
    description: "Force-enable features that are normally gated behind connection capabilities or other business conditions.",
    loading: "Loading...",
    empty: "No feature flags defined yet.",
    errorLoading: "Failed to load feature flags.",
    errorUpdating: "Failed to update that flag. Try again.",
    on: "On",
    off: "Off"
  },
  connectionForm: {
    name: "Name",
    provider: "Provider",
    baseUrl: "Base URL",
    baseUrlPlaceholder: "https://your-org.jamfcloud.com",
    // The Addigy preview (#1228). Permission names and menu names are Addigy's own.
    addigy: {
      scope: "Preview. Reads the Macs of one Addigy organization; add another connection for another organization. iPhones and iPads are not collected.",
      token: "In Addigy, open Account › Integrations and create an API token. Test connection shows which organization the token belongs to and fills in the Organization ID.",
      showPermissions: "Which Addigy permissions does this need?",
      hidePermissions: "Hide permissions",
      permissionsIntro: "The token needs these two permissions, and no permission that creates, edits or deletes. LoonInspect only reads.",
      testProves: "Test connection asks Addigy whose token this is. It does not check the two permissions; the first sweep does, and its log names a missing one.",
      userAgentHint: 'Sent as the product name in the User-Agent header on every request to Addigy (e.g. "LoonSecIO/0.1.0 sync"). Leave blank to use the instance default.',
      organizationFixed: "This connection reads this organization only. To read another, add a new connection."
    },
    credentials: "Credentials",
    pasteJson: "Paste JSON instead",
    enterManually: "Enter fields manually",
    jsonPlaceholder: '{"client_id": "...", "client_secret": "...", ...}',
    jsonParsedHint: "Parsed fields from JSON.",
    loadingFields: "Loading fields for this provider...",
    fieldsLoadFailed:
      "The credential fields could not be read, so credentials cannot be typed or pasted here. Check that LoonInspect is running, then reload this page. If it says this again, follow troubleshooting.md §12, step 5.",
    setLeaveBlank: "(set — leave blank to keep)",
    showPrivileges: "Which Jamf Pro privileges does this need?",
    hidePrivileges: "Hide privileges",
    privilegesIntro:
      "The API Role assigned to this API Client needs these read privileges. All five are reads; none writes anything to Jamf Pro.",
    privilegesExactNames:
      "Type them exactly as spelled — these are Jamf's own strings, and the API Role editor searches on them.",
    testProvesOnlyAuth:
      "Test connection only exchanges these credentials for a token — the one Jamf Pro call that needs no privilege. It does not check the API Role, so a role with nothing ticked still passes and then syncs no devices.",
    // Sign-in reuse (#412). The three labels are Kyle's; each description says what the
    // mode costs Jamf Pro, because that is the whole difference between them.
    signInReuse: {
      label: "Sign-in reuse",
      intro:
        "What this connection keeps of its Jamf Pro sign-in between runs. Jamf Pro's sign-in is short-lived (three minutes on the tenants measured), and every sweep and webhook needs one.",
      modes: {
        no_cache: {
          label: "No cache",
          description: "Every run and every webhook signs in from scratch: one token request to Jamf Pro each."
        },
        cache_and_hold: {
          label: "Cache and hold",
          description:
            "Keeps the sign-in and the open connection while the sign-in is valid, so a webhook that follows another skips signing in. About one token request every two and a half minutes while there is activity; none while the fleet is quiet. The default."
        },
        perpetual: {
          label: "Perpetual cache",
          description:
            "Cache and hold, and renews the sign-in before it expires, so even the first webhook after a quiet spell finds one ready. One token request every two and a half minutes, always: about 580 a day."
        }
      } as Record<string, { label: string; description: string }>
    },
    testConnection: "Test connection",
    testing: "Testing...",
    testRequestFailed: "Test request failed.",
    viewRawResponse: "View the raw response",
    patchManagement: "Patch management",
    patchProviderLabels: { none: "None", jamf: "Jamf", loonsecio: "LoonSecIO" },
    loonsecioComingSoon: "(coming soon)",
    advancedSettings: "Advanced settings",
    hideAdvancedSettings: "Hide advanced settings",
    userAgentOverride: "User-Agent override",
    userAgentPlaceholder: "LoonSecIO (default)",
    userAgentHint:
      'Sent as the product name in the User-Agent header on every request to Jamf Pro (e.g. "LoonSecIO/0.1.0 auth"). Leave blank to use the instance default.',
    sweepPageSize: "Sweep page size",
    sweepPageSizeDefault: "(default)",
    sweepPageSizeHint:
      "Devices requested per inventory page, sized for a full-section sweep. The limiter is sections, not the API: the more sections your collections pull per device, the smaller the pages should be.",
    whatUsedFor: "What this connection is used for",
    capabilityDevices: "Devices",
    capabilityUsers: "Users",
    capabilityJamfPro: "Jamf Pro",
    crud: "(CRUD)",
    readOnly: "(read)",
    webhooksMoved:
      "Jamf Pro webhooks are set up under Set up on this connection's Webhook collection, in Collections below the connections table.",
    reconnectHelp: (when: string) =>
      `This connection was retired on ${when} and its credentials were removed. Enter them to start reading it again. Its Macs return to the fleet. If it received webhooks, set a new webhook secret afterwards.`,
    reconnectNeedsCredentials: (fields: string) => `Enter every credential to reconnect: ${fields}.`,
    baseUrlChangeNeedsSecret: (fields: string) =>
      `Changing the URL means re-entering the ${fields}. The stored credential is only ever sent to the URL it was saved against.`,
    lastSuccessfulAuth: "Last successful authentication:",
    never: "Never",
    credentialsRotated: "Credentials last rotated:",
    secretFingerprint: (fp: string) => `(fingerprint ${fp})`,
    saveChanges: "Save changes",
    addConnectionButton: "Add connection",
    cancel: "Cancel",
    saveError: "Failed to save connection. Check the values and try again.",
    jsonNoMatch: (fields: string) => `Didn't find any of this provider's fields (${fields}) in that JSON.`,
    jsonParseError: "Couldn't parse JSON — check the format."
  }
};

export type Translations = typeof en;
