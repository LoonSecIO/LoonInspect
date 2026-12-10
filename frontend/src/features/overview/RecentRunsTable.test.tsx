/** The recent-runs table (#109) and a run its own process stopped (#1089): the run reads in its own word, never as a
 *  failure, and its device count, which it never recorded, is not printed as a measured zero. Node lane: rendered to
 *  markup. */

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { Run } from "@/features/mdm/types";
import { RecentRunsTable } from "@/features/overview/RecentRunsTable";
import { en } from "@/i18n/en";

vi.mock("@/i18n/LocaleContext", async () => {
  const { en: t } = await import("@/i18n/en");
  return { useLocale: () => ({ t, locale: "en" }) };
});

const STOPPED: Run = {
  id: "0b9e7c41-2d5a-4f36-8e1b-7a3c6d2f9e05", mdmConnectionId: 1, collectionId: null, trigger: "manual", comparison: "delta",
  lockClass: "device_sweep", status: "interrupted", windowStart: "2026-12-09T09:00:00Z", windowEnd: "2026-12-09T09:04:00Z",
  startedAt: "2026-12-09T09:00:00Z", finishedAt: "2026-12-09T09:04:00Z", heartbeatAt: "2026-12-09T09:04:00Z", deviceCount: 0,
  groupCount: 0, devicesProcessed: 0, devicesFailed: 0, observations: null,
  error: "interrupted: LoonInspect quit while this run was waiting on Jamf; it runs again on its schedule",
  actorLabel: "admin@example.com"
};

describe("RecentRunsTable, a run its process stopped", () => {
  it("names it Interrupted, not Failed, and prints no device count", () => {
    const markup = renderToStaticMarkup(<RecentRunsTable runs={[STOPPED]} />);
    const cells = [...markup.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(([, cell]) => cell);
    expect(cells).toContain(en.overview.recentRuns.statusInterrupted);
    expect(markup).not.toContain(en.overview.recentRuns.statusFailed);
    expect(cells).toContain("—");
    expect(cells).not.toContain("0");
  });
});
