// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PERMISSIONS } from "@/features/auth/types";
import { defaultScope, newRule } from "@/features/catalog/deviceScope";
import { listApplications, type Application, type ApplicationListResponse } from "@/features/devices/applicationsApi";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { PolicyScope } from "./PolicyScope";
import { appFixture, openApp } from "./testing/walkFixtures";
import type { WalkSource } from "./walk";

const grants = vi.hoisted(() => new Set<string>());
vi.mock("@/features/auth/store", () => ({
  useHasPermission: (permission: string) => grants.has(permission),
  useAuthStore: () => ({ id: 1, tenant: { id: 1 } })
}));
vi.mock("@/features/devices/applicationsApi", () => ({ listApplications: vi.fn() }));

const installed: Application = { name: "Example App", bundleId: "com.example.app", appHash: "first", deviceCount: 12,
  versionCount: 4, matchedDeviceCount: 0, patchAvailableDeviceCount: 0 };
const response = (...items: Application[]): ApplicationListResponse =>
  ({ items, page: 1, pageSize: 500, total: items.length, corpusAsOf: null, corpusRelease: null });
const list = vi.mocked(listApplications);
const scale = () => fireEvent.click(screen.getByRole("checkbox"));
const result = () => screen.getByTestId("chart").textContent;
const planLink = () => screen.queryByRole("link", { name: "Review in Patch Plans" });
function Address() {
  return <output data-testid="address">{useLocation().search}</output>;
}
function visit({ source = "jamf", stop = "1d", app = openApp(), search = "", calendar }: {
  source?: WalkSource; stop?: string; calendar?: "published" | "complete"; app?: ReturnType<typeof openApp>; search?: string;
} = {}) {
  render(<MemoryRouter initialEntries={["/posture/patch-policy" + search]}><LocaleProvider>
    <Address /><PolicyScope app={app} calendar={calendar} source={source} track="example/4.4" stop={stop}>
      {(count, scaled) => <div data-testid="chart">{scaled ? count : "reference"}</div>}
    </PolicyScope>
  </LocaleProvider></MemoryRouter>);
}
beforeEach(() => {
  grants.clear();
  [PERMISSIONS.DEVICE_READ, PERMISSIONS.APP_READ, PERMISSIONS.PATCH_PLAN_WRITE].forEach(p => grants.add(p));
  list.mockResolvedValue(response(installed));
});
afterEach(() => { cleanup(); vi.resetAllMocks(); localStorage.clear(); });

it("keeps inventory opt-in and can hand off an app without scaling the reference", async () => {
  visit({ source: "fleet" });
  expect(list).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Plan this policy" }));
  await screen.findByText(/12 current Macs/);
  expect(result()).toBe("reference");
  expect(list).toHaveBeenCalledWith({ deviceScope: JSON.stringify(defaultScope), q: installed.bundleId, pageSize: 500 });
  const url = new URL(planLink()!.getAttribute("href")!, "https://example.test");
  expect(url.pathname).toBe("/patch-plans");
  expect(Object.fromEntries(url.searchParams)).toEqual({ appHash: installed.appHash, deviceScope: JSON.stringify(defaultScope),
    policySource: "fleet", policyDelay: "1d", policyCalendar: "published", policyApp: installed.name, policyTrack: "Example 4.4" });
});

it("keeps distinct counts for each exact identity and requires a choice across bundle IDs", async () => {
  const second = { ...installed, bundleId: "com.example.other", name: "Other", appHash: "second", deviceCount: 5 };
  list.mockResolvedValueOnce(response(installed, { ...installed, bundleId: installed.bundleId + ".helper", appHash: "helper" }))
    .mockResolvedValueOnce(response(second));
  visit({ app: { ...openApp(), bundleIds: [installed.bundleId, installed.bundleId.toUpperCase(), second.bundleId] } });
  scale();
  const picker = await screen.findByRole("combobox");
  expect(screen.getAllByRole("option")).toHaveLength(3);
  expect(list).toHaveBeenCalledTimes(2);
  expect(result()).toBe("reference");
  expect(planLink()).toBeNull();
  fireEvent.change(picker, { target: { value: second.appHash } });
  expect(result()).toBe("5");
  expect(planLink()?.getAttribute("href")).toContain("appHash=second");
  scale();
  expect(result()).toBe("reference");
});

it("intersects 7-day contact with an existing OR filter and ignores the old result", async () => {
  const original = { match: "any", rules: [newRule("managed"), newRule("supervised")] };
  let previous!: (data: ApplicationListResponse) => void;
  list.mockReturnValueOnce(new Promise(resolve => { previous = resolve; }));
  const settings = { app: "example", source: "jamf", track: "example/4.4", policy: "1d", calendar: "complete", days: "90", years: "2" };
  visit({ calendar: "complete", search: "?" + new URLSearchParams({ ...settings, deviceScope: JSON.stringify(original), q: "not an app filter" }) });
  scale();
  fireEvent.click(screen.getByRole("button", { name: "Last contact within 7 days" }));
  await screen.findByText(/12 current Macs/);
  await act(async () => previous(response({ ...installed, deviceCount: 92 })));
  expect(result()).toBe("12");
  const scope = list.mock.lastCall![0]!.deviceScope!;
  expect(JSON.parse(scope)).toEqual({ match: "all", rules: [original, { field: "contact", operator: "within", value: "7", key: "" }] });
  const params = new URL(planLink()!.getAttribute("href")!, "https://example.test").searchParams;
  expect(Object.fromEntries(new URLSearchParams(screen.getByTestId("address").textContent!))).toMatchObject(settings);
  expect(params.get("deviceScope")).toBe(scope);
  expect(params.get("policyCalendar")).toBe("complete");
  expect(params.has("q")).toBe(false);
});

it.each(["?deviceScope=", "?deviceScope=broken", "?deviceScope={}&deviceScope={}"])("refuses a malformed scope %s", search => {
  visit({ search });
  scale();
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(list).not.toHaveBeenCalled();
  expect(result()).toBe("reference");
  expect(planLink()).toBeNull();
});

it("distinguishes incomplete counts from empty inventory and never projects either as a scaled result", async () => {
  list.mockResolvedValueOnce({ ...response(installed), total: 501 }).mockResolvedValueOnce(response());
  visit();
  scale();
  await screen.findByRole("alert");
  expect(planLink()).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByText(/No current Macs/);
  expect(result()).toBe("reference");
  expect(planLink()).toBeNull();
});

it.each([PERMISSIONS.DEVICE_READ, PERMISSIONS.APP_READ])("keeps only the reference without %s", permission => {
  grants.delete(permission);
  visit();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(list).not.toHaveBeenCalled();
  expect(result()).toBe("reference");
});

it.each([["public", "7d"], ["jamf", "never"], ["fleet", "kev-only"]] as const)("scales %s %s without a plan", async (source, stop) => {
  visit({ source, stop });
  scale();
  await screen.findByText(/12 current Macs/);
  expect(result()).toBe("12");
  expect(planLink()).toBeNull();
});

it("does not offer an unavailable feed or widen a filter at the rule limit", async () => {
  const scope = JSON.stringify({ rules: Array(20).fill(newRule("supervised")) });
  visit({ app: appFixture(), search: "?" + new URLSearchParams({ deviceScope: scope }) });
  expect(screen.queryByRole("button")).toBeNull();
  scale();
  await screen.findByText(/12 current Macs/);
  const recent = screen.getByRole<HTMLButtonElement>("button", { name: "Last contact within 7 days" });
  expect(recent.disabled).toBe(true);
  fireEvent.click(recent);
  expect(list).toHaveBeenCalledTimes(1);
  expect(list.mock.lastCall![0]!.deviceScope).toBe(scope);
  expect(planLink()).toBeNull();
});

it("localizes the count and hides the draft from read-only operators", async () => {
  grants.delete(PERMISSIONS.PATCH_PLAN_WRITE);
  localStorage.setItem("locale", "de");
  visit();
  expect(screen.queryByRole("button")).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: "Auf meine Umgebung hochrechnen" }));
  await screen.findByText(/12 aktuellen Macs/);
  expect(screen.queryByRole("link")).toBeNull();
});

it("restores the scale choice when a new calendar or page loads", async () => {
  visit({ search: "?calendar=complete&scale=installed", calendar: "complete" });
  await screen.findByText(/12 current Macs/);
  expect(result()).toBe("12");
  scale();
  expect(result()).toBe("reference");
  expect(screen.getByTestId("address").textContent).toBe("?calendar=complete");
});

it("reads all pages before choosing an exact bundle identity", async () => {
  const items = Array.from({ length: 500 }, (_, i) => ({ ...installed, appHash: String(i), bundleId: installed.bundleId + i }));
  list.mockResolvedValueOnce({ ...response(...items), total: 501 }).mockResolvedValueOnce({ ...response(installed), page: 2, total: 501 });
  visit();
  scale();
  await screen.findByText(/12 current Macs in Jamf inventory/);
  expect(result()).toBe("12");
  expect(list.mock.lastCall![0]!.page).toBe(2);
});
