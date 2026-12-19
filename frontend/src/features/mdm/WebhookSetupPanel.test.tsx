// @vitest-environment jsdom
/** The webhook panel's last-run line for a webhook run its process stopped (#1089): the run's own word in both
 *  languages, never the raw status, which German readers got before `interrupted` was in `runOutcomes`. */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { listRuns } from "@/features/mdm/api";
import type { MdmConnection, Run } from "@/features/mdm/types";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { WebhookSetupPanel } from "./WebhookSetupPanel";

vi.mock("@/features/mdm/api", () => ({ listRuns: vi.fn(), updateConnection: vi.fn() }));
afterEach(cleanup);

const STOPPED = {
  id: "0193f1c2-7a10-7000-8000-00000000b001",
  mdmConnectionId: 1,
  collectionId: null,
  trigger: "webhook",
  comparison: "delta",
  lockClass: "webhook",
  status: "interrupted",
  startedAt: "2026-12-09T09:00:00Z",
  error: "interrupted: LoonInspect quit while this run was waiting on Jamf; the next sweep reads this computer again"
} as Run;

it.each([
  ["en", (when: string) => `Last webhook run: ${when}, interrupted.`],
  ["de", (when: string) => `Letzter Webhook-Lauf: ${when}, unterbrochen.`]
] as const)("names an interrupted webhook run in its own word and its own date style, in %s", async (locale, line) => {
  localStorage.setItem("locale", locale);
  vi.mocked(listRuns).mockResolvedValue([STOPPED]);
  const connection = { id: 1, name: "Jamf", isActive: true, capabilityWebhooks: true, hasWebhookSecret: true } as MdmConnection;
  render(
    <LocaleProvider>
      <WebhookSetupPanel connection={connection} canWrite={false} onConnectionChanged={vi.fn()} />
    </LocaleProvider>
  );
  expect(await screen.findByText(line(new Date(STOPPED.startedAt).toLocaleString(locale)))).toBeTruthy();
});
