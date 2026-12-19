// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { IntelligenceAccess } from "./IntelligenceAccess";

const updatesUntil = "2027-01-10T16:30:00Z", lastAttemptAt = "2026-11-19T08:05:00Z";
vi.mock("@/config/api", async original => ({ ...await original<object>(), apiRequest: async () => ({ enabled: true, credentialPresent: true,
  state: "active", updatesUntil, lastAttemptAt, lastRefreshAt: null, sourceAsOf: null, selectedCorpus: null, error: null }) }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("dates the paid-access times in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><IntelligenceAccess canWrite={false} /></LocaleProvider>);
  for (const at of [updatesUntil, lastAttemptAt]) expect(await screen.findByText(new Date(at).toLocaleString(locale))).toBeTruthy();
});
