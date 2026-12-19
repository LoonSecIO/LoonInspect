// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { CollectionsPanel } from "./CollectionsPanel";
import type { MdmConnection } from "./types";

vi.mock("@/config/api", () => ({ apiRequest: vi.fn(), setUnauthorizedHandler: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
afterEach(cleanup);
const lastRunAt = "2026-10-12T16:30:00Z", nextDueAt = "2026-10-13T16:30:00Z";

it.each([
  ["en", "Add collection", /smart and static group definitions/i, /a catalog reads smart and static groups/i],
  ["de", "Sammlung hinzufügen", /Definitionen smarter und statischer Gruppen/i, /ein Katalog liest smarte und statische Gruppen/i]
] as const)("describes and dates the catalog row and form in %s", async (locale, add, summary, help) => {
  localStorage.setItem("locale", locale);
  vi.mocked(apiRequest).mockResolvedValueOnce([{ id: 1, name: "Catalog", kind: "catalog", enabled: true, lastRunAt, lastRunStatus: "failed", nextDueAt }])
    .mockResolvedValue([]);
  const connection = { id: 1, name: "Jamf", isActive: true } as MdmConnection;
  render(<LocaleProvider><CollectionsPanel connection={connection} onConnectionChanged={vi.fn()} /></LocaleProvider>);
  expect(await screen.findByRole("cell", { name: summary })).toBeTruthy();
  expect(screen.getByText(new Date(lastRunAt).toLocaleString(locale), { exact: false })).toBeTruthy();
  expect(screen.getByText(new Date(nextDueAt).toLocaleString(locale))).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: add }));
  expect(screen.getByText(help)).toBeTruthy();
});
