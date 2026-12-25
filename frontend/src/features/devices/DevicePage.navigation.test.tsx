// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { BrowserRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { AttributeDetail } from "@/features/attributes/AttributeDetail";
import { useAuthStore } from "@/features/auth/store";
import { PERMISSIONS, type AuthUser } from "@/features/auth/types";
import { ChangesPage } from "@/features/changes/ChangesPage";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ApplicationRecordPage } from "./ApplicationRecordPage";
import { DevicePage } from "./DevicePage";
import { leavesTheFleetAt } from "./departure";
import type { DeviceObservation } from "./types";
import { DevicesPage } from "./DevicesPage";
import { inventoryCopy } from "./inventoryCopy";

vi.mock("@/config/api", async (load) => ({ ...await load<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
const signedOut = useAuthStore.getState();
afterEach(() => { cleanup(); localStorage.removeItem("locale"); vi.resetAllMocks(); window.history.replaceState(null, "", "/"); useAuthStore.setState(signedOut, true); });

const c = inventoryCopy.en;
const mac = { id: 1, externalId: "23", platform: "macos", mdmProvider: "jamf", mdmConnectionId: 7, hostname: "Synthetic Mac",
  serialNumber: "SYNTHETIC1", osVersion: "15.4.1", site: null, managed: true, supervised: true, building: null, department: null,
  buildingId: null, departmentId: null, lastSeenAt: null, lastInventoryAt: null, lastCheckIn: null, departedAt: null };

const editor = { id: 5, name: "Editor.app", bundleId: "com.example.editor", version: "3.1", shortVersion: null, appHash: "editor",
  versionHash: "build", isCompliant: null, patchAvailable: null, patchAvailableSince: null, lastPatchCheckAt: null, jamfTitleIds: null,
  patchState: null, thisVersionSeen: null, latestVersion: null, latestReleasedAt: null, releasesMissed: null, jamfTitles: [],
  eaAssumed: null, referenceTitleId: null, sentenceTitleId: null, daysSincePatchAvailable: null, vuln: { assessment: "off" }, vulnUpdate: null };
const assetTag = { definitionId: "5", name: "Asset tag", values: ["A1"], source: "jamf", enabled: true };

function serve(record: { apps?: unknown[]; extensionAttributes?: unknown[]; departedAt?: string; connectionRetiredAt?: string } = {}, observation: Partial<DeviceObservation> = {}) {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    if (path.startsWith("/devices?")) return { items: [mac], total: 120, corpusAsOf: null };
    if (path === "/devices/1") return { ...mac, corpusAsOf: null, apps: [], extensionAttributes: [], ...record };
    if (path === "/devices/1/observation") return { observed: false, observedAt: null, groups: [], sections: [], ...observation };
    if (path.startsWith("/devices/1/history?")) return { items: [], hasMore: false, page: 1 };
    if (path.startsWith("/changes?")) return { items: [], total: 0, devicesTotal: 0, page: 1, pageSize: 25, userFilter: null };
    if (path === "/changes/prompt") return { available: false, reason: "flag_off", providers: [] };
    if (path.startsWith("/application-patch-plans/scope-options")) return { devices: 1, connections: [], groups: [], attributes: [] };
    if (path.startsWith("/catalog?")) return { items: [{ id: 1, name: editor.name, bundleId: editor.bundleId, appHash: "editor", versionHash: "build",
      version: "3.1", firstSeenAt: null, lastSeenAt: null, jamfTitleIds: [], jamfTitles: [], patchState: null, deviceCount: 1,
      vuln: { assessment: "off" }, vulnUpdate: null }], corpusAsOf: null };
    if (path.startsWith("/attributes?")) return [{ key: "ea:7:5", label: assetTag.name, departed: false, chartable: true, origin: "jamf_extension_attribute" }];
    if (path.includes("/breakdown?")) return { rows: [{ value: "A1", count: 1 }], total: 1, noValue: 0, notReported: 0, otherDevices: 0,
      otherValues: 0, distinctCount: 1, multiValued: false, unique: false };
    if (/^\/attributes\/[^/]+\/history\?/.test(path)) return { since: null, reason: "no_changes_recorded", values: [], days: [] };
    if (path.startsWith("/attributes/")) return { label: assetTag.name, reason: null, description: null, dataType: "STRING", inputType: "TEXT",
      popupChoices: null, enabled: true, inventoryDisplayType: null };
    return { sections: [], entries: [] };
  });
}

function app() {
  return render(<LocaleProvider><BrowserRouter><Routes>
    <Route path="/devices" element={<DevicesPage />} />
    <Route path="/devices/:deviceId" element={<DevicePage />} />
    <Route path="/devices/changes" element={<ChangesPage />} />
    <Route path="/devices/applications/:appHash" element={<ApplicationRecordPage />} />
    <Route path="/devices/attributes/:key" element={<AttributeDetail />} />
  </Routes></BrowserRouter></LocaleProvider>);
}

it.each([["en", en], ["de", de]] as const)("dates a Mac’s departure and ledger in %s", async (locale, t) => {
  localStorage.setItem("locale", locale);
  const { departure, observation } = t.devices.detail;
  const since = new Date();
  const departedAt = since.toISOString(), date = since.toLocaleDateString(locale);
  serve({ departedAt }, { observed: true, observedAt: departedAt, groups: [{ groupId: "7", name: null, smart: true, departedAt }] });
  window.history.replaceState(null, "", "/devices/1");
  app();
  expect(await screen.findByText(departure.inTail("Jamf", date, leavesTheFleetAt(departedAt).toLocaleDateString(locale)))).toBeTruthy();
  fireEvent.click(screen.getByText(observation.heading, { selector: "summary" }));
  expect(await screen.findByText(observation.observedAt(since.toLocaleString(locale)))).toBeTruthy();
  expect(screen.getByText(observation.gone(date))).toBeTruthy();
});

it("goes list → Mac → each device section → Back to results, and lands on the page it left", async () => {
  serve();
  const list = "/devices?" + new URLSearchParams({ deviceScope: JSON.stringify({ match: "all", connectionId: 7, rules: [] }), q: "Synthetic", page: "2" });
  window.history.replaceState(null, "", list);
  app();
  fireEvent.click(await screen.findByRole("link", { name: mac.hostname }));
  await screen.findByRole("heading", { name: mac.hostname });
  expect(screen.getByRole("link", { name: c.results }).getAttribute("href")).toBe(list);

  // A section link moves to its section, not through a history entry of its own: a
  // fragment navigation would carry no router state, and the link back would lose the page.
  const entries = window.history.length;
  for (const link of within(screen.getByRole("navigation", { name: c.record })).getAllByRole("link")) {
    fireEvent.click(link);
    await act(() => new Promise(resolve => setTimeout(resolve, 0)));
    expect(document.activeElement?.id).toBe(link.getAttribute("href")!.slice(1));
    expect(screen.getByRole("link", { name: c.results }).getAttribute("href")).toBe(list);
  }
  expect(window.history.length).toBe(entries);
  // The ledger link names the block it opens, and opens it.
  expect((document.getElementById("device-ledger")!.firstElementChild as HTMLDetailsElement).open).toBe(true);
  expect(screen.getByRole("link", { name: `${en.devices.detail.observation.groupsHeading} · ${en.devices.detail.observation.heading}` })).toBeTruthy();

  fireEvent.click(screen.getByRole("link", { name: c.results }));
  await screen.findByRole("link", { name: mac.hostname });
  expect(window.location.pathname + window.location.search).toBe(list);
  const asked = () => vi.mocked(apiRequest).mock.calls.map(([path]) => String(path)).filter(path => path.startsWith("/devices?"));
  await waitFor(() => expect(asked()).toHaveLength(2));
  expect(asked()[1]).toBe(asked()[0]);
  expect(Object.fromEntries(new URLSearchParams(asked()[1].split("?")[1]))).toMatchObject({ q: "Synthetic", page: "2" });
});

it.each([
  ["All changes on this Mac", en.devices.detail.changes.all, "/devices/changes"],
  ["an app's record", editor.name, "/devices/applications/editor"],
  ["an attribute", assetTag.name, "/devices/attributes/ea%3A7%3A5"]
])("goes list → Mac → %s → Back to results → Back to results, and lands on the list it left", async (_, name, path) => {
  const reader: AuthUser = { id: "reader", email: "reader@example.test", displayName: "Reader", roles: ["viewer"],
    permissions: [PERMISSIONS.DEVICE_READ, PERMISSIONS.APP_READ], tenant: { id: "org-a", name: "A", slug: "a" }, tenants: [],
    isBreakGlass: false, mfaEnrolmentRequired: false };
  useAuthStore.setState({ status: "authenticated", user: reader });
  serve({ apps: [editor], extensionAttributes: [assetTag] });
  const list = "/devices?" + new URLSearchParams({ deviceScope: JSON.stringify({ match: "all", connectionId: 7, rules: [] }), q: "Synthetic", page: "2" });
  window.history.replaceState(null, "", list);
  app();
  fireEvent.click(await screen.findByRole("link", { name: mac.hostname }));
  await screen.findByRole("heading", { name: mac.hostname });
  const record = window.location.pathname + window.location.search;
  fireEvent.click(screen.getByRole("link", { name }));
  await waitFor(() => expect(window.location.pathname).toBe(path));
  const back = await screen.findByRole("link", { name: c.results });
  expect(back.getAttribute("href")).toBe(record);
  fireEvent.click(back);
  await screen.findByRole("heading", { name: mac.hostname });
  // The Mac came back with the way back it had: to the list, its filter, search and page,
  // not to the first page of every Mac (#1135).
  const again = screen.getByRole("link", { name: c.results });
  expect(again.getAttribute("href")).toBe(list);
  fireEvent.click(again);
  await screen.findByRole("link", { name: mac.hostname });
  expect(window.location.pathname + window.location.search).toBe(list);
});

it("leaves a modified click on a section link to the browser", async () => {
  serve();
  window.history.replaceState(null, "", "/devices/1");
  app();
  await screen.findByRole("heading", { name: mac.hostname });
  const link = within(screen.getByRole("navigation", { name: c.record })).getAllByRole("link")[0];
  // Read after the page's own handler, then stopped, so jsdom opens no other document.
  const prevented: boolean[] = [];
  const record = (event: MouseEvent) => { prevented.push(event.defaultPrevented); event.preventDefault(); };
  document.addEventListener("click", record);
  try {
    fireEvent.click(link, { metaKey: true });
    expect(document.activeElement?.id).not.toBe("device-apps");
    fireEvent.click(link);
    expect(document.activeElement?.id).toBe("device-apps");
  } finally {
    document.removeEventListener("click", record);
  }
  expect(prevented).toEqual([false, true]);
});

it("words the section cards for a Mac nothing assesses and no connection scopes", async () => {
  const editor = { id: 5, name: "Editor.app", bundleId: "com.example.editor", version: "3.1", shortVersion: null, appHash: "editor",
    versionHash: "build", isCompliant: null, patchAvailable: null, patchAvailableSince: null, lastPatchCheckAt: null, jamfTitleIds: null,
    patchState: null, thisVersionSeen: null, latestVersion: null, latestReleasedAt: null, releasesMissed: null, jamfTitles: [],
    eaAssumed: null, referenceTitleId: null, sentenceTitleId: null, daysSincePatchAvailable: null, vuln: { assessment: "off" }, vulnUpdate: null };
  vi.mocked(apiRequest).mockImplementation(async (path: string) => path === "/devices/1"
    ? { ...mac, mdmConnectionId: null, corpusAsOf: null, apps: [editor], extensionAttributes: [] }
    : { sections: [], entries: [] });
  window.history.replaceState(null, "", "/devices/1");
  app();
  const cards = within(await screen.findByRole("navigation", { name: c.record }));
  // The not-assessed state by the name the banner and the runbook use, with where to look.
  expect(cards.getByText(`${en.vulnerabilities.corpusHeadingNone}. ${c.corpusCheck}`)).toBeTruthy();
  expect(cards.getByText(en.devices.detail.changes.noConnection)).toBeTruthy();
  expect(cards.queryByText(en.devices.detail.changes.loading)).toBeNull();
});

// A Mac's page keeps the operator's place in its address (#1196, #1163), tested here on the app's own router, whose
// entries are the window's history: Device history's page and observation, and the installed apps' order.
function signIn() {
  const user: AuthUser = { id: "reader", email: "reader@example.test", displayName: "Reader", roles: ["viewer"],
    permissions: [PERMISSIONS.DEVICE_READ, PERMISSIONS.APP_READ, PERMISSIONS.DEVICE_SYNC],
    tenant: { id: "org-a", name: "A", slug: "a" }, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false };
  useAuthStore.setState({ status: "authenticated", user });
}
/** Fourteen recorded states, newest first: two timeline pages, answered by the page asked for. */
function serveHistory(record: Parameters<typeof serve>[0] = {}) {
  serve(record);
  const rest = vi.mocked(apiRequest).getMockImplementation()!;
  const state = (n: number) => ({ id: `p${n}`, kind: "inventory", observedAt: `2026-11-${n + 10}T12:00:00Z`, collectedAt: `2026-11-${n + 10}T18:00:00Z` });
  const states = Array.from({ length: 14 }, (_, i) => state(14 - i));
  vi.mocked(apiRequest).mockImplementation(async (path: string, options?: Parameters<typeof apiRequest>[1]) => {
    const query = new URLSearchParams(path.split("?")[1]);
    if (path.startsWith("/devices/1/history?")) {
      const page = Number(query.get("page"));
      return { items: states.slice((page - 1) * 12, page * 12), hasMore: states.length > page * 12, page };
    }
    if (path.startsWith("/devices/1/history/point?")) return { ...states.find((s) => s.id === query.get("point")), spanId: "span", values: [],
      choices: [], baseline: false, assessment: null, summary: { status: "unavailable", text: null, provider: null, reason: null } };
    if (path === "/devices/1/refresh") return { jobId: "job", outcome: "updated" };
    return rest(path, options);
  });
  return (n: number) => `${en.deviceHistory.observed}: ${new Date(state(n).observedAt).toLocaleString("en")} ·`;
}
const pressedDots = () => screen.getAllByRole("button", { pressed: true }).map((dot) => dot.getAttribute("aria-label"));
const asked = (start: string) => vi.mocked(apiRequest).mock.calls.map(([path]) => String(path)).filter((path) => path.startsWith(start));

it("keeps the apps' order in the address: a press pushes one entry that keeps the entry's state, and Back and Forward follow it", async () => {
  signIn();
  serve({ apps: [{ ...editor, patchState: "latest" }, { ...editor, id: 6, name: "Writer.app", appHash: "writer", patchState: "behind" }] });
  const results = { inventoryResults: { pathname: "/devices", search: "?q=Synthetic" } };
  window.history.replaceState({ usr: results, key: "arrived", idx: 0 }, "", "/devices/1?appsOrder=name");
  app();
  const box = () => screen.getByRole("checkbox", { name: en.devices.detail.apps.orderByPatch }) as HTMLInputElement;
  const order = () => screen.getAllByRole("link", { name: /\.app$/ }).map((link) => link.textContent);
  await screen.findByRole("link", { name: editor.name });
  expect([box().checked, order()]).toEqual([false, ["Editor.app", "Writer.app"]]); // Only `patch` is the patch-state order.
  const entries = window.history.length;
  fireEvent.click(box());
  await waitFor(() => expect(box().checked).toBe(true));
  expect([window.location.search, order(), window.history.state.usr, window.history.length - entries])
    .toEqual(["?appsOrder=patch", ["Writer.app", "Editor.app"], results, 1]);
  const traverse = (by: -1 | 1) => act(async () => {
    const popped = new Promise((resolve) => window.addEventListener("popstate", resolve, { once: true }));
    window.history.go(by);
    await popped;
  });
  await traverse(-1);
  expect([window.location.search, box().checked, order(), window.history.state.usr]).toEqual(["?appsOrder=name", false, ["Editor.app", "Writer.app"], results]);
  await traverse(1);
  expect([window.location.search, box().checked, order()]).toEqual(["?appsOrder=patch", true, ["Writer.app", "Editor.app"]]);
  fireEvent.click(box()); // Unticked, the address says nothing of the order: by name is the page as it opens.
  await waitFor(() => expect(box().checked).toBe(false));
  expect([window.location.search, window.history.state.usr]).toEqual(["", results]);
});

it("keeps Device history's place through Update this device", async () => {
  signIn();
  const label = serveHistory();
  window.history.replaceState(null, "", "/devices/1?historyPage=2&historyPoint=p1");
  app();
  await waitFor(() => expect(pressedDots()).toEqual([expect.stringContaining(label(1))]));
  const entries = window.history.length;
  fireEvent.click(screen.getByRole("button", { name: en.devices.detail.updateDevice }));
  // The card is a fresh one after the update, and reads the same place again from the address.
  await waitFor(() => expect(asked("/devices/1/history?")).toEqual(["/devices/1/history?page=2", "/devices/1/history?page=2"]));
  await waitFor(() => expect(pressedDots()).toEqual([expect.stringContaining(label(1))]));
  expect([window.location.search, window.history.length - entries, screen.getByText(en.deviceHistory.historical).tagName])
    .toEqual(["?historyPage=2&historyPoint=p1", 0, "SPAN"]);
});

it("takes a press again after a Back that lands before the router has rendered the press", async () => {
  signIn();
  serveHistory({ apps: [editor] });
  window.history.replaceState(null, "", "/devices/1");
  app();
  const older = () => screen.getByRole("button", { name: en.deviceHistory.older });
  const box = () => screen.getByRole("checkbox", { name: en.devices.detail.apps.orderByPatch }) as HTMLInputElement;
  await screen.findByRole("link", { name: en.deviceHistory.evidence });
  // The router takes the push and the pop together and arrives on the entry it is already showing, so nothing
  // below it renders again. The Back itself frees the control: waiting for a new entry, it would stay deaf.
  const pressThenBack = (control: HTMLElement) => act(async () => {
    const popped = new Promise((resolve) => window.addEventListener("popstate", resolve, { once: true }));
    fireEvent.click(control);
    window.history.back();
    await popped;
  });
  await pressThenBack(older());
  expect(window.location.search).toBe("");
  fireEvent.click(older());
  await waitFor(() => expect(window.location.search).toBe("?historyPage=2"));
  await pressThenBack(box());
  expect(window.location.search).toBe("?historyPage=2");
  fireEvent.click(box());
  await waitFor(() => expect(window.location.search).toBe("?historyPage=2&appsOrder=patch"));
});

it("names the MDM that reported the Mac, and leaves a Jamf Mac's words as they were (#1228)", async () => {
  const words = en.devices.detail;
  for (const [mdmProvider, own, other] of [["addigy", "Addigy", "Jamf"], ["jamf", "Jamf", "Addigy"]]) {
    serve({ mdmProvider, extensionAttributes: [assetTag] } as never);
    window.history.replaceState(null, "", "/devices/1");
    useAuthStore.setState({ user: { permissions: Object.values(PERMISSIONS) } as AuthUser });
    render(<LocaleProvider><BrowserRouter><Routes><Route path="/devices/:deviceId" element={<DevicePage />} /></Routes></BrowserRouter></LocaleProvider>);
    expect(await screen.findByText(`Inventory reported by ${own}`)).toBeTruthy();
    expect(screen.getByText(new RegExp(`${own} computer 23`))).toBeTruthy();
    // Whose words these are, one by one: "Jamf Patch" stays on both, because that catalog is Jamf's whoever reported the app.
    for (const said of [words.clocks.inventory(other), words.clocks.checkIn(other), words.clocks.inventoryNone(other), words.clocks.checkInNone(other)])
      expect(screen.queryAllByText(said)).toEqual([]);
    expect(screen.getAllByText(words.eas.colEnabled(own)).length).toBeGreaterThan(0);
    // Only Jamf can be asked for one Mac, and only from Jamf are the site, building and department read.
    expect(screen.queryByRole("button", { name: words.updateDevice }) !== null).toBe(mdmProvider === "jamf");
    expect(screen.queryAllByText("Not set in Jamf").length).toBe(mdmProvider === "jamf" ? 3 : 0);
    cleanup();
  }
});

it.each([["en", en], ["de", de]] as const)("says a retired connection's Mac is a record and no longer updated, in %s", async (locale, t) => {
  localStorage.setItem("locale", locale);
  const connectionRetiredAt = "2026-12-24T12:00:00Z", departedAt = "2026-12-23T12:00:00Z";
  useAuthStore.setState({ user: { permissions: [PERMISSIONS.DEVICE_SYNC] } as unknown as AuthUser });
  serve({ connectionRetiredAt, departedAt });
  window.history.replaceState(null, "", "/devices/1");
  app();
  const { departure } = t.devices.detail;
  const day = (at: string) => new Date(at).toLocaleDateString(locale);
  expect(await screen.findByText(departure.retired(day(connectionRetiredAt)))).toBeTruthy();
  expect(screen.queryByRole("button", { name: t.devices.detail.updateDevice })).toBeNull();
  expect(screen.queryByText(departure.inTail("Jamf", day(departedAt), leavesTheFleetAt(departedAt).toLocaleDateString(locale)))).toBeNull();
});
