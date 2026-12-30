// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { listCatalog } from "@/features/catalog/api";
import { listApplications } from "@/features/devices/applicationsApi";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { findingsCopy } from "./findingsCopy";
import { VulnerabilitiesPage } from "./VulnerabilitiesPage";
import { VulnerabilityLookupPage } from "./VulnerabilityLookupPage";

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/catalog/api", () => ({ listCatalog: vi.fn() }));
vi.mock("@/features/devices/applicationsApi", () => ({ listApplications: vi.fn() }));
afterEach(() => { cleanup(); useAuthStore.setState({ user: null }); vi.resetAllMocks(); localStorage.removeItem("locale"); });

it.each(["en", "de"] as const)("keeps the date, filters, ID lookup and coverage limits accessible in %s", async locale => {
  localStorage.setItem("locale", locale);
  const copy = (locale === "de" ? de : en).vulnerabilities;
  const short = findingsCopy[locale];
  const corpusAsOf = "2026-12-01";
  const date = locale === "de" ? "1.12.2026" : "12/1/2026";
  const capturedAt = "2026-12-03T15:00:00Z";
  useAuthStore.setState({ user: { id: "u", displayName: "A", email: "a@example.test", permissions: ["audit:read"], roles: [],
    tenant: null, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false } });
  vi.mocked(listCatalog).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 10, corpusAsOf,
    corpusRelease: null, vulnJudged: true, summary: null });
  vi.mocked(listApplications).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 10, corpusAsOf, corpusRelease: null });
  vi.mocked(apiRequest).mockResolvedValueOnce({ items: [{ key: "vuln.apps_affected", value: 12345, capturedAt, fullSweepRunId: null }] })
    .mockResolvedValueOnce({ available: false, providers: [], reason: null })
    .mockResolvedValueOnce({ corpusAsOf, builds: [], detected: null, truncatedBuilds: 2 });
  render(<LocaleProvider><MemoryRouter initialEntries={["/posture/vulnerabilities/findings?vuln=kev"]}>
    <Routes>
      <Route path="/posture/vulnerabilities/findings" element={<VulnerabilitiesPage />} />
      <Route path="/posture/vulnerabilities/:vulnID" element={<VulnerabilityLookupPage />} />
    </Routes>
  </MemoryRouter></LocaleProvider>);

  const box = await screen.findByRole<HTMLInputElement>("textbox", { name: copy.searchPlaceholder });
  expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
  expect(screen.getByText(copy.numbersAsOf(new Date(capturedAt).toLocaleDateString(locale)))).toBeTruthy();
  expect(screen.getByText((12345).toLocaleString(locale))).toBeTruthy();
  const summary = screen.getByText(copy.corpusHeading(date)).closest("summary")!;
  expect(summary.textContent).toContain(short.cutoff);
  const details = screen.getByText(copy.edge(date)).closest("details")!;
  expect(details.open).toBe(false);
  fireEvent.click(summary);
  expect(details.open).toBe(true);
  expect(screen.getByRole("button", { name: copy.filterKev, pressed: true })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: copy.filterCritical }));
  expect(screen.getByRole("button", { name: copy.filterCritical, pressed: true })).toBeTruthy();
  expect(screen.getByRole("textbox")).toBe(box);

  const id = "CVE-2099-1234";
  fireEvent.change(box, { target: { value: id } });
  fireEvent.submit(box.form!);
  expect(await screen.findByText(short.capped(2))).toBeTruthy();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(id);
  expect(screen.getByRole("link", { name: short.current }).getAttribute("href")).toBe("/posture/vulnerabilities/findings");
  expect(screen.getByText(copy.lookupNvdNotice)).toBeTruthy();
  expect(screen.getByText(short.noHistory).closest("summary")).toBeTruthy();
  expect(screen.getByText(short.empty)).toBeTruthy();
});

it("announces a shared refusal only once even when the device filter editor is open", async () => {
  const reason = "The device filter is invalid. Check each condition or clear the filter and try again.";
  useAuthStore.setState({ user: { id: "u", displayName: "A", email: "a@example.test", permissions: ["device:read"], roles: [],
    tenant: null, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false } });
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => {
    if (query.deviceScope) throw new ApiError(422, reason);
    return { items: [], total: 0, page: 1, pageSize: 10, corpusAsOf: "2026-12-01", corpusRelease: null, vulnJudged: true, summary: null };
  });
  vi.mocked(listApplications).mockImplementation(async query => {
    if (query?.deviceScope) throw new ApiError(422, reason);
    return { items: [], total: 0, page: 1, pageSize: 10, corpusAsOf: "2026-12-01", corpusRelease: null };
  });
  vi.mocked(apiRequest).mockImplementation(async path => {
    if (!path.includes("scope-options")) return { available: false, providers: [], reason: null };
    if (path.includes("managed")) throw new ApiError(422, reason);
    return { devices: 42, connections: [], groups: [], attributes: [] };
  });
  render(<LocaleProvider><MemoryRouter><VulnerabilitiesPage /></MemoryRouter></LocaleProvider>);
  fireEvent.click(await screen.findByRole("button", { name: findingsCopy.en.macsAll }));
  await screen.findByText(/42 current Macs/);
  fireEvent.click(screen.getByRole("button", { name: "Add condition" }));
  fireEvent.click(screen.getByRole("button", { name: "Apply device filter" }));
  await screen.findByText(reason);
  await screen.findByRole("button", { name: findingsCopy.en.macsFiltered, expanded: true });
  await waitFor(() => expect(vi.mocked(listApplications).mock.lastCall?.[0]?.deviceScope).toContain("managed"));
  expect(screen.getAllByText(reason)).toHaveLength(1);
  expect(screen.getByRole("alert").textContent).toBe(reason);
});
