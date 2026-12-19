// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { DataSharingPage } from "./DataSharingPage";

// Nothing is sent: the read and the send are stubbed, and the send answers with the row a real one would write.
const skippedAt = "2026-10-12T16:30:00Z", occurredAt = "2026-10-13T09:15:00Z";
const settings = { tier: "keys", submissionUuid: "u", excludeGlobs: [], envDisabled: false, lastExchangeAt: skippedAt,
  lastExchangeOutcome: "skipped_env", lastExchangeRevealsShed: false, lastExchangeError: null, aiInference: false };
vi.mock("./api", async original => ({ ...await original<object>(), getDataSharing: async () => settings,
  getExclusionCandidates: () => new Promise(() => undefined), getExclusionRankingStatus: () => new Promise(() => undefined),
  sendExchangeNow: async () => ({ settings: { ...settings, lastExchangeAt: occurredAt, lastExchangeOutcome: "sent" },
    exchange: { occurredAt, outcome: "sent", endpoint: "https://api.example/exchange", revealsShed: false, error: null } }) }));
vi.mock("./PromotedApps", () => ({ PromotedApps: () => null }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each([["en", en], ["de", de]] as const)("dates a skipped exchange, a sent one and the last exchange in %s", async (locale, t) => {
  localStorage.setItem("locale", locale);
  const words = t.system.sharing, when = (iso: string) => new Date(iso).toLocaleString(locale);
  render(<MemoryRouter><LocaleProvider><DataSharingPage /></LocaleProvider></MemoryRouter>);
  expect(await screen.findByText(words.skippedEnv(when(skippedAt)), { exact: false })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: words.sendButton }));
  expect(await screen.findByText(words.resultSent(when(occurredAt), "api.example"))).toBeTruthy();
  expect(screen.getByText(`${when(occurredAt)} (${words.outcomeSent})`, { exact: false })).toBeTruthy();
});
