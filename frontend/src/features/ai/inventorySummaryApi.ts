import { apiRequest } from "@/config/api";

export const summaryProviders = ["apple_fm", "openai_compatible"] as const;
export type SummaryProvider = typeof summaryProviders[number];

export interface SummaryOptions {
  enabled: boolean;
  provider: SummaryProvider;
  automatic?: boolean;
  eligibleServices?: SummaryProvider[];
  automaticBlockedBy?: "ai_disabled" | "consent_missing" | null;
  preprompt: string;
  intervalSeconds: number;
}
export interface SummaryMetrics {
  enabled: boolean;
  provider: string;
  counts: Record<string, number>;
  attempts: number;
  overloadJobs: number;
  averageLatencyMs: number | null;
  dropRate: number | null;
  successRate: number | null;
  oldestQueuedAt: string | null;
  asOf: string;
  reasons: { reason: string; count: number; nextCheck: string }[];
}
const path = "/inventory-summaries";
export const loadSummarySettings = () =>
  apiRequest<SummaryOptions>(`${path}/settings`);
export const saveSummarySettings = (value: SummaryOptions) => {
  const json = { ...value };
  delete json.eligibleServices;
  delete json.automaticBlockedBy;
  return apiRequest<SummaryOptions>(`${path}/settings`, {
    method: "PUT",
    json,
  });
};
export const loadSummaryMetrics = () =>
  apiRequest<SummaryMetrics>(`${path}/metrics`);
