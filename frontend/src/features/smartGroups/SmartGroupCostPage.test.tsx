// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { SmartGroupCostPage } from "./SmartGroupCostPage";

const lastObservedAt = "2026-10-12T12:00:00Z", departedAt = "2026-11-19T12:00:00Z";
vi.mock("./api", () => ({ listSmartGroupCost: async () => ({
  items: [{ id: "1", criteria: [], band: "none", lastObservedAt, departedAt }]
}) }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("shows the last observation and departure in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><SmartGroupCostPage /></LocaleProvider>);
  expect(await screen.findByText(new Date(lastObservedAt).toLocaleDateString(locale))).toBeTruthy();
  expect(screen.getByText(new Date(departedAt).toLocaleDateString(locale), { exact: false })).toBeTruthy();
});
