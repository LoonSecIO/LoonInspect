// Mirrors the backend's MdmProvider enum. Addigy is a preview (#1228): the server lists it among the
// providers only while ADDIGY_PREVIEW is on, and a saved connection keeps the value while it is off.
export type MdmProviderType = "jamf" | "addigy";
// "loonsecio" still arrives from the server on rows that stored it before the value
// was closed off; it can be displayed but no longer selected (see ConnectionForm).
export type PatchManagementProvider = "none" | "jamf" | "loonsecio";

/** What a connection keeps of its Jamf Pro sign-in between runs (#412). The three, and
 *  what each costs Jamf, are in backend/app/mdm/jamf/sign_in.py and signInReuse.ts. */
export type TokenCacheMode = "no_cache" | "cache_and_hold" | "perpetual";

export interface ProviderCredentialField {
  key: string;
  label: string;
  secret: boolean;
}

export interface ProviderInfo {
  provider: MdmProviderType;
  credentialFields: ProviderCredentialField[];
  /** Jamf's own privilege names, served from app.mdm.jamf.privileges. Rendered
   *  verbatim and never translated — they are what gets typed into Jamf's API Role
   *  editor, which searches on the English strings. */
  requiredPrivileges: string[];
}

export interface MdmConnection {
  id: number;
  name: string;
  provider: MdmProviderType;
  baseUrl: string;
  /** The one Addigy organization this connection reads; null on a Jamf connection. */
  organizationId: string | null;
  /** Why this server does not contact the connection's MDM at all: the server's own sentence, null when it does. */
  unavailableReason: string | null;
  isActive: boolean;
  /** When it was retired: its MDM is not read, its credentials are gone, and its Macs are out of the fleet with their history
   *  kept. Null for any other connection. Entering credentials reconnects it. */
  retiredAt: string | null;
  patchManagementProvider: PatchManagementProvider;
  loonsecioDataSharingEnabled: boolean;
  credentialFieldsSet: string[];
  hasWebhookSecret: boolean;
  hasLoonsecioLicenseKey: boolean;
  userAgentOverride: string | null;
  sweepPageSize: number | null;
  tokenCacheMode: TokenCacheMode;
  capabilityDevices: boolean;
  capabilityUsers: boolean;
  capabilityWebhooks: boolean;
  capabilityJamfPro: boolean;
  lastSuccessfulAuthAt: string | null;
  credentialsRotatedAt: string | null;
  /** A truncated hash of the stored secret — twelve hex characters, nothing of the value
   *  itself — so a rotation is visible without a credential-tier permission. Null until a
   *  secret is saved under that scheme. */
  credentialsFingerprint: string | null;
  /** The one sentence to act on when no run can use what is saved: the stored credential is
   *  not a credential, or no save would accept the base URL now. The same words a sweep of
   *  this connection writes into its run's error. Null on every healthy connection. Computed
   *  by the server on every read, so it disappears as soon as either is fixed. */
  credentialProblem: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface MdmConnectionInput {
  name: string;
  provider: MdmProviderType;
  baseUrl: string;
  isActive?: boolean;
  credentials?: Record<string, string>;
  webhookSecret?: string;
  patchManagementProvider?: PatchManagementProvider;
  userAgentOverride?: string | null;
  sweepPageSize?: number | null;
  tokenCacheMode?: TokenCacheMode;
  capabilityDevices?: boolean;
  capabilityUsers?: boolean;
  capabilityWebhooks?: boolean;
  capabilityJamfPro?: boolean;
}

export interface MdmConnectionTestInput {
  connectionId?: number;
  provider: MdmProviderType;
  baseUrl: string;
  /** Jamf's; the request asks for it whatever the provider, so another's sends it empty. */
  clientId: string;
  clientSecret?: string;
  /** Any other provider's fields, keyed as `credentialFields` names them. */
  credentials?: Record<string, string>;
  userAgentOverride?: string | null;
}

export interface MdmConnectionTestResult {
  success: boolean;
  message: string;
  detail?: string;
  /** Which Addigy organization the tested token belongs to, by Addigy's own answer. */
  organizationId?: string | null;
}

export type SyncStatusValue = "idle" | "syncing" | "failed";

export interface MdmSyncStatus {
  mdmConnectionId: number;
  provider: MdmProviderType;
  lastSyncAt: string | null;
  status: SyncStatusValue;
  deviceCount: number;
}

export interface MdmSyncTriggerResult {
  connectionId: number;
  /** The run to poll: getRun / getRunLog. */
  jobId: string;
  status: SyncStatusValue;
  /** False when this click joined a sweep that was already running rather than starting
   *  one. Contention is a 202 with the in-flight run's jobID, not a 409 — someone
   *  clicking during a cron sweep wants to see the fleet syncing, and the running
   *  sweep's log answers that better than an error. */
  started: boolean;
}

// --- Runs (#31): the object a pull happens inside ------------------------------------

/** `interrupted`: its own process stopped while it ran (a quit, a restart, `docker stop`), not a failure. */
export type RunStatus = "running" | "succeeded" | "failed" | "interrupted";

export interface Run {
  /** The jobID, stamped on every event this run produced. */
  id: string;
  mdmConnectionId: number;
  collectionId: number | null;
  trigger: "sweep" | "manual" | "webhook";
  comparison: "baseline" | "delta";
  lockClass: "device_sweep" | "catalog" | "webhook" | "re_emit" | "device_refresh";
  status: RunStatus;
  windowStart: string;
  windowEnd: string | null;
  startedAt: string;
  finishedAt: string | null;
  heartbeatAt: string;
  deviceCount: number;
  groupCount: number;
  /** Failure accounting (#92): processed + failed = deviceCount (attempted). A run
   *  can be `succeeded` with devicesFailed > 0 — isolated device failures inside the
   *  sweep's tolerance. */
  devicesProcessed: number;
  devicesFailed: number;
  observations: Record<string, number> | null;
  error: string | null;
  actorLabel: string | null;
}

/** `/api/runs` in the list envelope every paged endpoint shares (#137). */
export interface RunListResponse {
  items: Run[];
  total: number;
  page: number;
  pageSize: number;
}

/** What the status strip's run segment is built from, one row per connection (#105) —
 *  mirrors the backend's `RunSummaryOut`.
 *
 *  This is served rather than filtered client-side because a webhook mints a run row per
 *  Jamf event and `/api/runs` caps at 200: on a busy pod the last full sweep is already
 *  off the end of any page the browser could ask for. See `docs/runs.md` §8. */
export interface RunSummary {
  mdmConnectionId: number;
  /** The last COMPLETED FULL sweep — what a rendered run id claims to name. */
  lastFullSweep: Run | null;
  /** Succeeded webhook sweeps since that one finished. The strip prints this only when
   *  it is non-zero: it is a correction to the stamp, and a correction of nothing is not
   *  a fact worth printing. */
  webhookSweepsSince: number;
  /** Newest run of any lock class — what #106's failed-run row reads. */
  latestRun: Run | null;
}

export interface RunLogLine {
  id: number;
  ts: string;
  level: string;
  message: string;
  fields: Record<string, unknown> | null;
}

export interface RunLogResponse {
  run: Run;
  lines: RunLogLine[];
  /** The run has ended, and every page of it says so. The poller stops once a page with
   *  this set brings no new lines (a page stops at 500), never on an empty page alone —
   *  a sweep mid-fleet can produce no new lines for a minute and still be running. */
  complete: boolean;
}

// --- Collections (#27): what to collect from a connection, and when -----------------

export type CollectionKind = "recent_activity" | "device_sweep" | "catalog" | "webhook";
export type CollectionFrequency = "quarter_hourly" | "hourly" | "daily" | "weekly" | "every_n_days";

export interface Collection {
  id: number;
  mdmConnectionId: number;
  name: string;
  kind: CollectionKind;
  enabled: boolean;
  sections: string[];
  selector: string | null;
  pageSize: number | null;
  quarantinedExtensionAttributes: string[];
  frequency: CollectionFrequency | null;
  intervalN: number | null;
  atHour: number | null;
  atMinute: number | null;
  weekday: number | null;
  timezone: string | null;
  nextDueAt: string | null;
  /** The last *attempt*, whatever came of it — set to the run's start on success and
   *  on failure alike. Not the field to ask "is this data current?" with. */
  lastRunAt: string | null;
  lastRunStatus: string | null;
  lastRunSummary: Record<string, unknown> | null;
  /** The last time this collection succeeded. Survives a failure that moves
   *  `lastRunAt`, which is the whole reason it is a separate column (#106). */
  lastSuccessAt: string | null;
  /** How long without a success before this collection's data is stale — twice its own
   *  cadence, computed by the backend so the ruling lives in one language. Null means
   *  the collection makes no staleness claim: an event-driven webhook has no cadence to
   *  double, and is waiting rather than late. */
  staleAfterSeconds: number | null;
  createdAt: string;
  updatedAt: string;
}

/**
 * What `GET /mdm/collections` answers with — a projection of the row above, not the row
 * (#106).
 *
 * The tenant-wide list is the front page's sixty-second poll, so it carries only the
 * fields something on that page reads. `selector` in particular is deliberately absent:
 * it is the operator's RSQL, it routinely names a person, and nothing on `/` renders it.
 *
 * Declared standalone rather than as `Pick<Collection, …>`, which was the obvious
 * spelling and the wrong one: `Pick` says "the same field, fewer of them", and would let
 * a field added to `Collection` look available here when the server does not send it.
 * This type is the wire contract of one endpoint and has to be able to disagree with the
 * fat one.
 */
export interface CollectionSummary {
  id: number;
  mdmConnectionId: number;
  name: string;
  kind: CollectionKind;
  enabled: boolean;
  nextDueAt: string | null;
  /** The last *attempt*, whatever came of it. Not the field to ask "is this data
   *  current?" with — `lastSuccessAt` is. */
  lastRunAt: string | null;
  /** `ok` | `failed` | `skipped`, or null before the first attempt. Written only by a
   *  collection run, so the webhook path — which mints a Run row per Jamf event — never
   *  touches it. That is what makes it a sound source for the failed-run row on a pod
   *  doing 125 webhook runs an hour. */
  lastRunStatus: string | null;
  lastSuccessAt: string | null;
  /** Twice the collection's own cadence, in seconds, computed by the backend so the
   *  ruling lives in one language. Null means the collection makes no staleness claim —
   *  an event-driven webhook has no cadence to double, and is waiting rather than late. */
  staleAfterSeconds: number | null;
  /** The floor a never-succeeded collection's age is measured from. */
  createdAt: string;
}

export interface CollectionInput {
  name: string;
  kind: CollectionKind;
  enabled?: boolean;
  sections?: string[];
  selector?: string | null;
  pageSize?: number | null;
  quarantinedExtensionAttributes?: string[];
  frequency?: CollectionFrequency | null;
  intervalN?: number | null;
  atHour?: number | null;
  atMinute?: number | null;
  weekday?: number | null;
  timezone?: string | null;
}

export interface SectionInfo {
  name: string;
  jamfSection: string;
  kind: "scalar" | "list";
  entryKind: string | null;
  // One of the five inventory-display sections extension attributes nest under; it is
  // read whenever `extension_attributes` is (#197).
  carriesExtensionAttributes: boolean;
}

export interface CollectionRunResult {
  collectionId: number;
  status: string;
  /** The run this answer names: the one it started, or the one already in flight. */
  jobId: string;
  /** False when a run of this class already held the connection and this click joined it
   *  rather than starting one. Nothing was queued behind that run (#582). */
  started: boolean;
}
