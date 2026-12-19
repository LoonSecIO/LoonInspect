// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { DestinationsPage } from "./DestinationsPage";

// Read at noon UTC with a 30-day retention, so the held events expire on 11 November in every zone.
const NOW = "2026-10-12T12:00:00Z", heldExpire = "2026-11-11T12:00:00Z", lastSuccessAt = "2026-10-12T09:30:00Z", oldestExpiresAt = "2026-11-19T12:00:00Z";
vi.mock("./api", () => ({
  listDestinations: async () => [{ id: 1, name: "Splunk", type: "splunk_hec", url: "https://splunk.example", enabled: false, lastSuccessAt,
    lastFailureAt: null, lastError: null, pendingCount: 0, failedCount: 2, deadLetterOldestExpiresAt: oldestExpiresAt }],
  getOutbox: async () => ({ held: { events: 4, oldestAgeSeconds: 0, reason: "no_enabled_destination" }, pending: { deliveries: 0, oldestAgeSeconds: null },
    deadLettered: { deliveries: 0, oldestExpiresAt: null }, retention: { eventRetentionDays: 30, deadLetterRetentionDays: 30, nextPurgeAt: NOW } })
}));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => false }));
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"], now: new Date(NOW) }); });
afterEach(() => { cleanup(); vi.useRealTimers(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("dates the last delivery, the dead-letter deadline and the held events' expiry in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><DestinationsPage /></LocaleProvider>);
  expect(await screen.findByText(new Date(lastSuccessAt).toLocaleString(locale))).toBeTruthy();
  for (const day of [oldestExpiresAt, heldExpire])
    expect(await screen.findByText(new Date(day).toLocaleDateString(locale), { exact: false })).toBeTruthy();
});
