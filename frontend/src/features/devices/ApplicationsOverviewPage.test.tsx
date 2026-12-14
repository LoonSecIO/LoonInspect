// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ApplicationsOverviewPage } from "./ApplicationsOverviewPage";
import { listApplications } from "./applicationsApi";
import { inventoryCopy } from "./inventoryCopy";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
vi.mock("./applicationsApi", () => ({ listApplications: vi.fn() }));
vi.mock("@/features/mdm/api", () => ({ listSyncStatus: vi.fn(async () => []) }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
vi.mock("@/features/catalog/DeviceScopeBuilder", () => ({ DeviceScopeBuilder: () => null }));
vi.mock("@/features/catalog/PatchPlanWorkspace", () => ({ PatchPlanWorkspace: () => null }));
const list = vi.mocked(listApplications);
function Location() { return <output aria-label="Location">{useLocation().search}</output>; }
beforeEach(() => list.mockResolvedValue({ items: [{ appHash: "a", name: "GitHub Desktop.app", bundleId: "com.github.GitHubClient", deviceCount: 10, versionCount: 2, matchedDeviceCount: 0, patchAvailableDeviceCount: 0 }], total: 201, page: 1, pageSize: 100, corpusAsOf: "2026-11-23", corpusRelease: "epoch" }));
afterEach(() => { cleanup(); vi.clearAllMocks(); localStorage.removeItem("locale"); });
it("composes severity/KEV with name and nested device scope, resets pagination, and preserves URL state", async () => {
  const scope = JSON.stringify({ match: "all", rules: [{ match: "any", rules: [{ field: "managed", value: "true" }] }] });
  render(<MemoryRouter initialEntries={[`/devices/applications?${new URLSearchParams({ deviceScope: scope, q: "GitHub", page: "2" })}`]}><LocaleProvider><ApplicationsOverviewPage /><Location /></LocaleProvider></MemoryRouter>);
  await screen.findByText("GitHub Desktop.app");
  expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ q: "GitHub", page: 2, deviceScope: scope }));
  fireEvent.click(screen.getByLabelText("high"));
  await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, severities: ["high"], deviceScope: scope, q: "GitHub" })));
  fireEvent.click(screen.getByLabelText("critical"));
  fireEvent.click(screen.getByLabelText("Has KEV"));
  await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ severities: ["critical", "high"], hasKev: true })));
  expect(new URLSearchParams(screen.getByLabelText("Location").textContent!).get("deviceScope")).toBe(scope);
  await screen.findByText("GitHub Desktop.app");
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2, hasKev: true })));
  fireEvent.click(screen.getByRole("button", { name: "Clear app filters" }));
  await waitFor(() => expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, q: undefined, severities: [], hasKev: false, deviceScope: scope })));
});

it("opens the exact app population and hands the scoped app selection to Patch Plans", async () => {
  const deviceScope = JSON.stringify({ match: "all", connectionId: 7, rules: [] });
  const query = new URLSearchParams({ deviceScope, q: "GitHub", severity: "high", hasKev: "true", page: "2" });
  render(<MemoryRouter initialEntries={["/devices/applications?" + query]}>
    <LocaleProvider><ApplicationsOverviewPage /><Location /></LocaleProvider>
  </MemoryRouter>);
  const count = await screen.findByRole("link", { name: "10" });
  expect(count.getAttribute("href")).toBe("/devices?" + new URLSearchParams({ appHash: "a", deviceScope }));
  const detail = screen.getByRole("link", { name: "GitHub Desktop.app" });
  expect(new URL((detail as HTMLAnchorElement).href).searchParams.get("deviceScope")).toBe(deviceScope);
  fireEvent.click(screen.getByRole("checkbox", { name: "Select GitHub Desktop.app for a patch plan" }));
  fireEvent.click(screen.getByRole("button", { name: "Plan for 1 selected app" }));
  const plan = new URLSearchParams(screen.getByLabelText("Location").textContent!);
  expect(Object.fromEntries(plan)).toEqual({ deviceScope, q: "GitHub", severity: "high", hasKev: "true", appHash: "a" });
});

it("dates the corpus in the banner's words, and names not assessed with where to look", async () => {
  render(<MemoryRouter initialEntries={["/devices/applications"]}><LocaleProvider><ApplicationsOverviewPage /></LocaleProvider></MemoryRouter>);
  expect(await screen.findByText(`${en.vulnerabilities.corpusHeading("11/23/2026")} · release epoch`)).toBeTruthy();
  cleanup();
  // In German the date is written the German way, whatever the browser's own language, and
  // the release digest keeps its label.
  localStorage.setItem("locale", "de");
  render(<MemoryRouter initialEntries={["/devices/applications"]}><LocaleProvider><ApplicationsOverviewPage /></LocaleProvider></MemoryRouter>);
  expect(await screen.findByText(`${de.vulnerabilities.corpusHeading("23.11.2026")} · Release epoch`)).toBeTruthy();
  cleanup();
  localStorage.removeItem("locale");
  list.mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 100, corpusAsOf: null, corpusRelease: null });
  render(<MemoryRouter initialEntries={["/devices/applications"]}><LocaleProvider><ApplicationsOverviewPage /></LocaleProvider></MemoryRouter>);
  expect(await screen.findByText(`${en.vulnerabilities.corpusHeadingNone}. ${inventoryCopy.en.corpusCheck}`)).toBeTruthy();
});

it("says in its help that a CVE in several builds counts in each", () => {
  render(<MemoryRouter initialEntries={["/devices/applications"]}><LocaleProvider><ApplicationsOverviewPage /></LocaleProvider></MemoryRouter>);
  expect(screen.getByText(inventoryCopy.en.riskHelp).textContent).toContain("A CVE in several builds counts in each.");
  expect(inventoryCopy.de.riskHelp).toContain("Eine CVE in mehreren Builds zählt für jeden Build.");
});
