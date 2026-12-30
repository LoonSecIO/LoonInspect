import { apiRequest } from "@/config/api";

/** Why the check could not answer (#407, #819) — one of eight, never a blank. The one list that
 *  enumerates them, so a reason added here is one every test that walks them meets. `managed` (#1115): a
 *  configuration profile's UpdateAuthority MDM, which LoonInspect.app's shell passes as UPDATE_AUTHORITY=mdm. */
export const UPDATE_REASONS = [
  "disabled", "managed", "dev_build", "not_checked", "unreachable", "refused", "no_release", "unknown_commit"
] as const;
export type UpdateReason = (typeof UPDATE_REASONS)[number];

/** A body the update check sends LoonSec's update service (#819), its keys in the order sent. */
export type UpdateCheckBody = Record<string, unknown>;

export interface UpdateStatusResponse {
  enabled: boolean;
  currentVersion: string;
  /** null is "unknown", and `reason` says which: the banner renders nothing, and the
   *  Updates block on Settings › Support names it. false is "checked, and this build
   *  contains the latest published release". */
  updateAvailable: boolean | null;
  /** The commit the latest release's tag points at — a release, no longer main (#407). */
  latestSha: string | null;
  checkedAt: string | null;
  latestTag: string | null;
  /** The release's page on GitHub: "what changed", and LoonInspect.app's disk image. Built by the instance
   *  from `latestTag` (the project's releases, `tag/<latestTag>`), never a link the update answer named; null
   *  for a tag that is not vMAJOR.MINOR.PATCH, and the pages then link `SUPPORT_LINKS.releases`. */
  releaseUrl: string | null;
  reason: UpdateReason | null;
  /** The shape the check asks (#819): `loonsec`, one POST of five keys (UPDATE_CHECK_URL unset, or
   *  ending `/v1/update`); `github`, any other UPDATE_CHECK_URL, two GETs and no body, as v1.1.0 asks. */
  provider: "loonsec" | "github";
  /** The host it asks, as the `update check on` line names it, while off too; null: none can be read. */
  providerHost: string | null;
  /** The `kind` the `loonsec` shape sends: `mac-app` from LoonInspect.app, else `container`. */
  kind: "container" | "mac-app";
  /** The body the last check sent, answered or not, kept once the check is off; null before the first,
   *  and on the `github` shape. It may have gone to another host than `providerHost` names now. */
  lastBody: UpdateCheckBody | null;
  /** The body the next check would carry, built now: no `last` before the first answered check. null
   *  while the check is off, on a development build, and on the `github` shape. */
  nextBody: UpdateCheckBody | null;
  /** When the next check is owed; one in the past is asked at the scheduler's next look. null while
   *  nothing is asked (`disabled`, `managed`, `dev_build`), or before the scheduler has made its row. */
  nextCheckAt: string | null;
  /** An administrator is still to be told, once, that the check now asks LoonSec and is counted. */
  noticePending: boolean;
}

export function getUpdateStatus(): Promise<UpdateStatusResponse> {
  return apiRequest<UpdateStatusResponse>("/system/update-status");
}

/** Clears that once-only notice for every administrator (SYSTEM_WRITE, audited), and answers
 *  with the status as it then reads. A second call changes nothing. */
export function dismissUpdateNotice(): Promise<UpdateStatusResponse> {
  return apiRequest<UpdateStatusResponse>("/system/update-status/dismiss-notice", { method: "POST" });
}

export interface VersionResponse {
  version: string;
  /** Optional while talking to an older backend during an upgrade. */
  kind?: "container" | "mac-app";
  appVersion?: string | null;
  appBuild?: string | null;
}

/** The running build. Needs a session but no permission — /auth/status withholds it
 *  from anonymous callers, so this is where a signed-in surface reads it. */
export function getVersion(): Promise<VersionResponse> {
  return apiRequest<VersionResponse>("/system/version");
}

export interface StorageTable {
  table: string;
  /** "record" is the fleet's history, kept for ever unless a setting says otherwise;
   *  "machinery" is what the product prunes on its own. */
  area: "record" | "machinery";
  /** pg_total_relation_size: heap, indexes and TOAST, in bytes; this database, every tenant. */
  bytes: number;
  /** The planner's estimate since the last VACUUM or ANALYZE — never a COUNT(*). */
  rowsEstimate: number;
  /** false when the table is not in this database. */
  present: boolean;
  /** null is "for ever"; with a setting, the value in force right now. */
  retentionDays: number | null;
  setting: string | null;
}

export interface StorageResponse {
  databaseBytes: number;
  measuredAt: string;
  tables: StorageTable[];
}

/** Settings › Support › Storage (#786). SYSTEM_READ, like the update status. */
export function getStorage(): Promise<StorageResponse> {
  return apiRequest<StorageResponse>("/system/storage");
}

export type SharingTier = "off" | "keys" | "reveal";

export interface DataSharingSettings {
  tier: SharingTier;
  submissionUuid: string;
  excludeGlobs: string[];
  /** COMMUNITY_SHARING=false wins over the stored tier; shown as the lock reason. */
  envDisabled: boolean;
  lastExchangeAt: string | null;
  lastExchangeOutcome: string | null;
  /** The last exchange answered a 413 by dropping its reveals — a degraded "sent". */
  lastExchangeRevealsShed: boolean;
  /** The same for promoted applications (#793): the names did not leave that day. */
  lastExchangePromotionsShed?: boolean;
  /** Why the last exchange failed, as the share-log row says it (#408). */
  lastExchangeError: string | null;
  /** AI-inference consent (#112): whether any byte may leave the pod for inference. */
  aiInference: boolean;
  /** The contribution receipt (#622): presence, dates and progress, never the receipt. */
  participation?: Participation | null;
}

/** `participation` on the Data sharing status, as `ParticipationOut` (backend/app/schemas/system.py) names it. */
export interface Participation {
  /** CONTRIBUTION_RECEIPTS, VULN_TENANT_SELECTION and VULN_RELEASE_RETENTION, all on. */
  enabled: boolean;
  receiptPresent: boolean;
  /** none | contributing | withdrawal_pending | withdrawn | ended */
  state: string;
  acceptedAt: string | null;
  updatesUntil: string | null;
  withdrawalRequestedAt: string | null;
  lastWithdrawalAttemptAt: string | null;
  withdrawnAt: string | null;
  /** When the receipt alone last fetched the corpus, and when the next such fetch is due (#641). */
  lastRedeemedAt: string | null;
  retryAfter: string | null;
  error: string | null;
}

/** One share-log row, in the NDJSON download's field names (#408). */
export interface ShareLogEntry {
  occurredAt: string;
  tier: string;
  /** scheduled | manual on an exchange row; null on an AI row, which is not one. */
  trigger: string | null;
  endpoint: string;
  /** sent | failed | skipped_env */
  outcome: string;
  payload: unknown;
  revealsShed: boolean;
  /** True when a 413 made the run drop its `promotions` array (#793). */
  promotionsShed?: boolean;
  revealRequests: unknown[] | null;
  error: string | null;
}

export interface SendExchangeResponse {
  /** The row the exchange wrote: what left, not a preview. */
  exchange: ShareLogEntry;
  /** The settings as they read after it, so Last exchange agrees with the row. */
  settings: DataSharingSettings;
}

export function getDataSharing(): Promise<DataSharingSettings> {
  return apiRequest<DataSharingSettings>("/system/data-sharing");
}

export function updateDataSharing(update: {
  tier?: SharingTier;
  excludeGlobs?: string[];
  aiInference?: boolean;
}): Promise<DataSharingSettings> {
  return apiRequest<DataSharingSettings>("/system/data-sharing", {
    method: "PUT",
    json: update
  });
}

export function resetSubmissionUuid(): Promise<DataSharingSettings> {
  return apiRequest<DataSharingSettings>("/system/data-sharing/reset-uuid", {
    method: "POST"
  });
}

/** The literal next exchange request, built server-side from live data. */
export function previewExchange(): Promise<unknown> {
  return apiRequest<unknown>("/system/data-sharing/preview");
}

/** Send now (#408): runs the exchange immediately. A failed exchange is still a 200 —
 *  the row says why; a 409 is a refusal before anything was attempted. */
export function sendExchangeNow(tier: SharingTier, excludeGlobs: string[]): Promise<SendExchangeResponse> {
  return apiRequest<SendExchangeResponse>("/system/data-sharing/send", {
    method: "POST",
    json: { tier, excludeGlobs }
  });
}

/** One promoted application (#793), as `PromotionOut` (backend/app/schemas/promotions.py) names it. */
export interface Promotion {
  id: string;
  keyTitle: string;
  appName: string;
  bundleId: string;
  promotedAt: string;
  promotedBy: string | null;
  deviceCount: number;
  versionCount: number;
  /** Why it is held back although promoted; null when the next exchange carries it. */
  held: "excluded" | "not_installed" | null;
  /** The exclusion pattern holding it back, when `held` is "excluded". */
  excludedBy: string | null;
}

/** An installed title that could be promoted. `known`: a public source here already knows it. */
export interface PromotionCandidate {
  keyTitle: string;
  appName: string;
  bundleId: string;
  deviceCount: number;
  known: boolean;
  excludedBy: string | null;
}

export type PromotionsPaused = "flag_off" | "env_disabled" | "sharing_off";

export interface Promotions {
  /** The `app_promotion` flag. */
  enabled: boolean;
  /** Why nothing promoted is leaving at all; null when the next exchange carries them. */
  paused: PromotionsPaused | null;
  limit: number;
  items: Promotion[];
  candidates: PromotionCandidate[];
  moreCandidates: number;
}

/** Promoted applications and what could be promoted; `q` searches the candidates (#793). */
export function listPromotions(q?: string): Promise<Promotions> {
  const query = q && q.trim() ? `?q=${encodeURIComponent(q.trim())}` : "";
  return apiRequest<Promotions>(`/system/data-sharing/promotions${query}`);
}

/** Promote one installed title by its key. A 409's detail is the refusal, as a sentence. */
export function promoteApplication(keyTitle: string): Promise<Promotion> {
  return apiRequest<Promotion>("/system/data-sharing/promotions", { method: "POST", json: { keyTitle } });
}

export function withdrawPromotion(id: string): Promise<void> {
  return apiRequest<void>(`/system/data-sharing/promotions/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** One title no public source on this container knows (#483). `reason` is
 *  `no_public_source` today; an unrecognized value renders untagged, never hidden. */
export interface ExclusionCandidateApp {
  name: string;
  bundleId: string;
  deviceCount: number;
  reason: string;
}

/** Unknown titles under one reverse-DNS prefix. `suggestion` is null where the prefix earns
 *  no glob; `excluded` means a pattern already in the box removes all of them. */
export interface ExclusionCandidateGroup {
  prefix: string;
  suggestion: string | null;
  excluded: boolean;
  appCount: number;
  deviceCount: number;
  apps: ExclusionCandidateApp[];
}

export interface ExclusionGlobCount {
  glob: string;
  /** typed (it is in the box) | suggested (proposed by the page, nothing saved). */
  source: "typed" | "suggested";
  appCount: number;
  deviceCount: number;
  /** Bundle IDs the glob would match but for case — the container's fnmatch is not. */
  caseMisses: string[];
  /** How many more of those the cap left out; 0 when the list above is all of them. */
  moreCaseMisses: number;
}

export interface ExclusionCandidates {
  groups: ExclusionCandidateGroup[];
  moreGroups: number;
  globs: ExclusionGlobCount[];
  /** Patterns in the box past the ceiling, which nothing above counted. */
  moreGlobs: number;
  /** What "unknown" was decided against: both 0 means nothing here can be known yet. */
  catalogTitles: number;
  libraryTitles: number;
}

/** Candidates and glob counts for the box as it stands (#483) — a read, never a write. An
 *  empty draft still sends one empty `glob`, so a cleared box is counted as cleared rather
 *  than falling back to the stored list. */
export function getExclusionCandidates(globs: string[]): Promise<ExclusionCandidates> {
  const query = (globs.length ? globs : [""]).map((g) => `glob=${encodeURIComponent(g)}`).join("&");
  return apiRequest<ExclusionCandidates>(`/system/data-sharing/exclusion-candidates?${query}`);
}

export type ExclusionClassification = "likely_in_house" | "uncertain" | "likely_public";
export type RankingProvider = "apple_fm" | "openai_compatible";
export interface ExclusionRankingStatus {
  available: boolean;
  reason: "flag_off" | "consent_off" | "local_endpoint_required" | null;
  providers: { provider: RankingProvider; model: string; destination: string }[];
}
export interface ExclusionRanking {
  candidates: ExclusionCandidates;
  assessments: { prefix: string; classification: ExclusionClassification }[];
  destination: string;
  model: string;
}
export function getExclusionRankingStatus(): Promise<ExclusionRankingStatus> {
  return apiRequest<ExclusionRankingStatus>("/system/data-sharing/exclusion-ranking");
}
export function rankExclusionCandidates(provider: RankingProvider, globs: string[]): Promise<ExclusionRanking> {
  return apiRequest<ExclusionRanking>("/system/data-sharing/exclusion-ranking", {
    method: "POST", json: { provider, globs }
  });
}
