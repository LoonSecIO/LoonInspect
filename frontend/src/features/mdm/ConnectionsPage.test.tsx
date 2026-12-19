// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ConnectionsPage } from "./ConnectionsPage";

const lastSyncAt = "2026-10-12T16:30:00Z";
vi.mock("@/features/mdm/api", () => ({
  listConnections: async () => [{ id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example", isActive: true }],
  listSyncStatus: async () => [{ mdmConnectionId: 1, status: "idle", lastSyncAt, deviceCount: 3 }]
}));
vi.mock("@/features/mdm/CollectionsPanel", () => ({ CollectionsPanel: () => null }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => false }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("dates a connection's last sync in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<MemoryRouter><LocaleProvider><ConnectionsPage /></LocaleProvider></MemoryRouter>);
  expect(await screen.findByText(new Date(lastSyncAt).toLocaleString(locale), { exact: false })).toBeTruthy();
});
