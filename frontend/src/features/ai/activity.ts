import { apiRequest, ApiError } from "@/config/api";
import type { Locale } from "@/i18n/LocaleContext";
import type { AIActivityCopy } from "./activityCopy";

export interface ActivityMetrics {
  attempts: number; answered: number; failed: number;
  dispatches: number | null; dispatchReports: number;
  usefulResults: number | null; usefulReports: number;
  unusable: number | null; waitingTimeouts: number | null; retries: number | null; fallbacks: number | null;
  inputTokens: number | null; inputReports: number;
  outputTokens: number | null; outputReports: number;
  cachedTokens: number | null; cacheReports: number;
  avgWaitMs: number | null; waitReports: number;
  avgRequestMs: number | null; requestReports: number;
  avgTotalMs: number | null; totalReports: number;
  avgProviderMs: number | null; providerReports: number;
}
export interface ActivityService {
  serviceId: string; serviceLabel: string; serviceKind: string; provider: string;
}
export interface ActivityGroup extends ActivityService, ActivityMetrics {
  feature: string; purpose: string; requested: string; reported: string; outcome: string; legacy: boolean;
}
export interface ActivityReport {
  asOf: string; start: string; end: string; timeZone: "UTC";
  firstMeasured: string | null; detailedSince: string | null; retentionDays: number;
  state: "ready" | "no_calls" | "no_matches" | "usage_disabled" | "unavailable";
  aiEnabled: boolean; usageEnabled: boolean; configuredServices: ActivityService[];
  totals: ActivityMetrics; services: (ActivityService & ActivityMetrics)[];
  purposes: ({ feature: string; label: string } & ActivityMetrics)[];
  trend: ({ day: string } & ActivityMetrics)[]; groups: ActivityGroup[];
  facets: { services: ActivityService[]; purposes: { id: string; label: string }[]; models: string[]; outcomes: { id: string; label: string }[] };
  work: { arrivals: number; completed: number; failed: number; cached: number; skipped: number; expired: number; retries: number; fallbacks: number };
  coverage: { legacyAttempts: number; detailedAttempts: number; recordingDegradedSince: string | null; missing: string[] };
}
export interface LiveActivity {
  asOf: string; windowStart: string; windowSeconds: number; windowComplete: boolean;
  state: string; label: string; message: string; nextCheck: string; rule: string;
  aiEnabled: boolean; usageEnabled: boolean;
  waiting: number; running: number; oldestWaitingSeconds: number | null;
  arrivals: number; usefulCompletions: number; failed: number; expired: number;
  rateLimited: number; timeouts: number; waitingTimeouts: number;
  inventory: { waiting: number; running: number; oldestWaitingSeconds: number | null; enabled: boolean };
  interactive: { waiting: number; running: number; oldestWaitingSeconds: number | null };
  patchInvestigations: { running: number; oldestRunningSeconds: number | null; coverage: "partial" };
  coverage: { detailedSince: string | null; recordingDegradedSince: string | null; missing: string[] };
}

/** AI Activity, a section of Settings › AI since #1396. */
export const activityPath = "/settings/ai#ai-activity";
export const filterKeys = ["service", "provider", "purpose", "model", "outcome"] as const;
export function utcDay(offset = 0, now = new Date()) {
  const date = new Date(now); date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}
export function activityQuery(params: URLSearchParams) {
  const query = new URLSearchParams({ start: params.get("start") ?? utcDay(-29), end: params.get("end") ?? utcDay() });
  for (const key of filterKeys) if (params.get(key)) query.set(key, params.get(key)!);
  return query;
}
export function rangeError(start: string, end: string, copy: AIActivityCopy): string | null {
  const valid = (day: string) => /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0, 10) === day;
  if (!valid(start) || !valid(end)) return copy.errors.invalidDates;
  const days = (Date.parse(end) - Date.parse(start)) / 86400000 + 1;
  if (days < 1 || days > 90) return copy.errors.rangeLength;
  if (end > utcDay()) return copy.errors.futureEnd;
  return null;
}
export function readFailure(error: unknown, live: boolean, copy: AIActivityCopy) {
  if (error instanceof ApiError && error.status === 403) return copy.errors.forbidden;
  if (error instanceof ApiError && error.status === 422) return copy.errors.badFilters;
  return live ? copy.errors.liveUnreadable : copy.errors.historyUnreadable;
}
/** Number, time and coverage wording in the page's language (`locale`), never the browser's. */
export function formats(copy: AIActivityCopy, locale: Locale) {
  const count = (value: number | null) => value === null ? copy.unknown : value.toLocaleString(locale);
  const duration = (ms: number | null) => ms === null ? copy.unknown : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toLocaleString(locale, { maximumFractionDigits: 1 })} s`;
  return {
    count, duration,
    age: (seconds: number | null) => seconds === null ? copy.unknown : duration(seconds * 1000),
    stamp: (value: string | null) => value ? new Date(value).toLocaleString(locale) : copy.notMeasured,
    coverage: (reports: number, attempts: number) => copy.measured(count(reports), count(attempts)),
    /** A part of a whole to one decimal place; a part of nothing is a bare zero. */
    share: (part: number, whole: number) => (whole ? part / whole : 0).toLocaleString(locale,
      { style: "percent", minimumFractionDigits: whole ? 1 : 0, maximumFractionDigits: 1 }),
  };
}

const record = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const number = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value) && value >= 0;
const nullableNumber = (value: unknown) => value === null || number(value);
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(item => typeof item === "string");
const timestamp = (value: unknown) => typeof value === "string" && Number.isFinite(Date.parse(value));
const nullableTimestamp = (value: unknown) => value === null || timestamp(value);
const numericMetrics = ["attempts", "answered", "failed", "dispatchReports", "usefulReports", "inputReports", "outputReports", "cacheReports", "waitReports", "requestReports", "totalReports", "providerReports"];
const optionalMetrics = ["dispatches", "usefulResults", "unusable", "waitingTimeouts", "retries", "fallbacks", "inputTokens", "outputTokens", "cachedTokens", "avgWaitMs", "avgRequestMs", "avgTotalMs", "avgProviderMs"];
const metrics = (value: unknown) => record(value) && numericMetrics.every(key => number(value[key])) && optionalMetrics.every(key => nullableNumber(value[key]));
const service = (value: unknown) => record(value) && ["serviceId", "serviceLabel", "serviceKind", "provider"].every(key => typeof value[key] === "string");
const choices = (value: unknown) => Array.isArray(value) && value.every(item => record(item) && typeof item.id === "string" && typeof item.label === "string");
const listOf = (value: unknown, valid: (value: unknown) => boolean) => Array.isArray(value) && value.every(valid);

/** A proxy returning JSON or an old server is an unreadable reading, never a zero. */
export function isActivityReport(value: unknown): value is ActivityReport {
  if (!record(value) || !record(value.facets) || !record(value.coverage) || !record(value.work)) return false;
  const work = value.work;
  return timestamp(value.asOf) && timestamp(value.start) && timestamp(value.end) && value.timeZone === "UTC"
    && nullableTimestamp(value.firstMeasured) && nullableTimestamp(value.detailedSince) && number(value.retentionDays)
    && ["ready", "no_calls", "no_matches", "usage_disabled", "unavailable"].includes(String(value.state))
    && typeof value.aiEnabled === "boolean" && typeof value.usageEnabled === "boolean" && metrics(value.totals)
    && listOf(value.configuredServices, service) && listOf(value.services, item => service(item) && metrics(item))
    && listOf(value.purposes, item => record(item) && typeof item.feature === "string" && typeof item.label === "string" && metrics(item))
    && listOf(value.trend, item => record(item) && timestamp(item.day) && metrics(item))
    && listOf(value.groups, item => record(item) && service(item) && metrics(item) && typeof item.legacy === "boolean"
      && ["feature", "purpose", "requested", "reported", "outcome"].every(key => typeof item[key] === "string"))
    && listOf(value.facets.services, service) && choices(value.facets.purposes) && choices(value.facets.outcomes) && strings(value.facets.models)
    && ["arrivals", "completed", "failed", "cached", "skipped", "expired", "retries", "fallbacks"].every(key => number(work[key]))
    && number(value.coverage.legacyAttempts) && number(value.coverage.detailedAttempts)
    && nullableTimestamp(value.coverage.recordingDegradedSince) && strings(value.coverage.missing);
}
export function isLiveActivity(value: unknown): value is LiveActivity {
  if (!record(value) || !record(value.coverage) || !record(value.inventory) || !record(value.interactive) || !record(value.patchInvestigations)) return false;
  return timestamp(value.asOf) && timestamp(value.windowStart) && number(value.windowSeconds) && typeof value.windowComplete === "boolean"
    && ["usage_disabled", "disabled", "not_running", "no_provider", "unavailable", "observing", "idle", "keeping_up", "backlog_growing", "waiting_too_long", "rate_limited", "stalled", "failures", "expired"].includes(String(value.state))
    && ["label", "message", "nextCheck", "rule"].every(key => typeof value[key] === "string")
    && typeof value.aiEnabled === "boolean" && typeof value.usageEnabled === "boolean"
    && ["waiting", "running", "arrivals", "usefulCompletions", "failed", "expired", "rateLimited", "timeouts", "waitingTimeouts"].every(key => number(value[key]))
    && nullableNumber(value.oldestWaitingSeconds)
    && [value.inventory, value.interactive].every(item => number(item.waiting) && number(item.running) && nullableNumber(item.oldestWaitingSeconds))
    && typeof value.inventory.enabled === "boolean" && number(value.patchInvestigations.running)
    && nullableNumber(value.patchInvestigations.oldestRunningSeconds) && value.patchInvestigations.coverage === "partial"
    && nullableTimestamp(value.coverage.detailedSince) && nullableTimestamp(value.coverage.recordingDegradedSince) && strings(value.coverage.missing);
}
export async function getActivity(query: string, signal: AbortSignal) {
  const body = await apiRequest<unknown>(`/system/ai/activity?${query}`, { signal });
  if (!isActivityReport(body)) throw new Error("Unreadable AI Activity response");
  return body;
}
export async function getLiveActivity(signal: AbortSignal) {
  const body = await apiRequest<unknown>("/system/ai/activity/live", { signal });
  if (!isLiveActivity(body)) throw new Error("Unreadable AI workload response");
  return body;
}
