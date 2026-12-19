// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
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

it("keeps the Installed Apps pager focused and retries the same search after a failed Next", async () => {
  const search = "?q=GitHub&severity=high&hasKev=true";
  render(<MemoryRouter initialEntries={["/devices/applications" + search]}>
    <LocaleProvider><ApplicationsOverviewPage /><Location /></LocaleProvider>
  </MemoryRouter>);
  await screen.findByText("GitHub Desktop.app");
  const next = screen.getByRole("button", { name: "Next" });
  const previous = screen.getByRole("button", { name: "Previous" });
  expect(previous.getAttribute("aria-disabled")).toBe("true");
  let fail!: (error: Error) => void;
  list.mockImplementationOnce(() => new Promise((_, reject) => { fail = reject; }));
  next.focus();
  fireEvent.click(next);
  await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
  expect(document.activeElement).toBe(next);
  expect(next.getAttribute("aria-disabled")).toBe("true");
  expect(previous.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(next);
  expect(list).toHaveBeenCalledTimes(2);

  fail(new TypeError("offline"));
  expect((await screen.findByRole("alert")).textContent).toContain(inventoryCopy.en.noResponse);
  expect(screen.queryByText("GitHub Desktop.app")).toBeNull();
  expect(screen.queryByText(/^Page \d+/)).toBeNull();
  expect(document.activeElement).toBe(next);
  expect(previous.hasAttribute("aria-disabled")).toBe(false);
  const retry = screen.getByRole("button", { name: "Retry" });
  retry.focus();
  fireEvent.click(retry);
  await screen.findByText("GitHub Desktop.app");
  expect(list.mock.calls[2]).toEqual(list.mock.calls[1]);
  expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2, q: "GitHub", severities: ["high"], hasKev: true }));
  expect(document.activeElement).toBe(previous);
  expect(screen.queryByRole("alert")).toBeNull();
  expect((screen.getByLabelText(inventoryCopy.en.name) as HTMLInputElement).value).toBe("GitHub");

  next.focus();
  fireEvent.click(next);
  await screen.findByText("Page 3");
  expect(document.activeElement).toBe(next);
  expect(next.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(next);
  expect(list).toHaveBeenCalledTimes(4);
});

it("offers a localized Retry before any page count is known", async () => {
  localStorage.setItem("locale", "de");
  list.mockRejectedValueOnce(new ApiError(503, null));
  render(<MemoryRouter initialEntries={["/devices/applications?q=GitHub"]}>
    <LocaleProvider><ApplicationsOverviewPage /></LocaleProvider>
  </MemoryRouter>);
  expect((await screen.findByRole("alert")).textContent).toContain(inventoryCopy.de.refused(503));
  const next = screen.getByRole("button", { name: de.devices.next });
  expect(next.getAttribute("aria-disabled")).toBe("true");
  const retry = screen.getByRole("button", { name: inventoryCopy.de.retry });
  retry.focus();
  fireEvent.click(retry);
  await screen.findByText("Seite 1");
  expect(list.mock.calls[1]).toEqual(list.mock.calls[0]);
  expect(document.activeElement).toBe(next);
  expect(next.hasAttribute("aria-disabled")).toBe(false);
});

it("leaves the keyboard on the plan button when Clear selection goes, and the idle plan button opens nothing (#1195)", async () => {
  function Path() { return <output aria-label="Path">{useLocation().pathname}</output>; }
  render(<MemoryRouter initialEntries={["/devices/applications"]}><LocaleProvider><ApplicationsOverviewPage /><Path /></LocaleProvider></MemoryRouter>);
  fireEvent.click(await screen.findByRole("checkbox", { name: "Select GitHub Desktop.app for a patch plan" }));
  const clear = screen.getByRole("button", { name: "Clear selection" });
  clear.focus();
  fireEvent.click(clear);
  const plan = screen.getByRole("button", { name: "Plan for 0 selected apps" });
  expect(screen.queryByRole("button", { name: "Clear selection" })).toBeNull();
  expect(document.activeElement).toBe(plan);
  // Idle it is dimmed and still focusable, and sits in no form. A pointer press, Enter and Space
  // each reach the page as a click (jsdom sends the keys without it), and none opens a plan.
  expect(plan.getAttribute("aria-disabled")).toBe("true");
  expect(plan).toMatchObject({ disabled: false, type: "button", form: null });
  for (const key of ["", "Enter", " "]) { if (key) { fireEvent.keyDown(plan, { key }); fireEvent.keyUp(plan, { key }); } fireEvent.click(plan); }
  expect(screen.getByLabelText("Path").textContent).toBe("/devices/applications");
});
