// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { listCatalog, type CatalogQuery } from "@/features/catalog/api";
import type { CatalogEntry } from "@/features/catalog/types";
import { listApplications, type Application } from "@/features/devices/applicationsApi";
import { inventoryCopy } from "@/features/devices/inventoryCopy";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { findingsCopy } from "./findingsCopy";
import { VulnerabilitiesPage } from "./VulnerabilitiesPage";

/** Current findings grouped by app: what the page asks `GET /api/applications`, what one row says,
 *  the builds behind a row, and which lists stay lists of builds. */

const { SCOPE } = vi.hoisted(() => ({ SCOPE: JSON.stringify({ match: "all", rules: [{ field: "site", operator: "is", value: "HQ", key: "" }] }) }));

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/catalog/api", () => ({ listCatalog: vi.fn() }));
vi.mock("@/features/devices/applicationsApi", () => ({ listApplications: vi.fn() }));
vi.mock("@/features/catalog/DeviceScopeBuilder", () => ({ DeviceScopeBuilder: () => <div data-testid="builder" /> }));
afterEach(() => { cleanup(); useAuthStore.setState({ user: null }); vi.resetAllMocks(); localStorage.removeItem("locale"); });

const short = findingsCopy.en;
const copy = en.vulnerabilities;
const shared = inventoryCopy.en;
const PAGE = "/posture/vulnerabilities/findings";
/** What *With findings* asks: any finding, in exposure order. */
const ANY = { severities: [], hasKev: false, hasFindings: true, order: "exposure" };
const SAFARI = "5afa".repeat(8);
const CHROME = "c40e".repeat(8);

const APPS: Application[] = [
  { appHash: SAFARI, name: "Safari", bundleId: "com.apple.Safari", deviceCount: 40, versionCount: 3, matchedDeviceCount: 0, patchAvailableDeviceCount: 0,
    vulnerabilities: { assessment: "covered", counts: { total: 1200, kev: 4, critical: 10, high: 200, medium: 900, low: 90 }, assessedDeviceCount: 40,
      devicesWithUnknownBuilds: 0, assessedBuildCount: 44, unknownBuildCount: 0, averagePerAssessedDevice: 30 } },
  { appHash: CHROME, name: "Google Chrome", bundleId: "com.google.Chrome", deviceCount: 25, versionCount: 1, matchedDeviceCount: 0, patchAvailableDeviceCount: 0,
    vulnerabilities: { assessment: "partial", counts: { total: 64, kev: 0, critical: 0, high: 64, medium: 0, low: 0 }, assessedDeviceCount: 16,
      devicesWithUnknownBuilds: 9, assessedBuildCount: 16, unknownBuildCount: 9, averagePerAssessedDevice: 4 } }
];

function build(id: number, version: string, total: number): CatalogEntry {
  return { id, name: "Safari", bundleId: "com.apple.Safari", version, shortVersion: null, appHash: SAFARI, versionHash: `v${id}`, platform: "macos",
    keyTitle: "", keyFull: `k${id}`, firstSeenAt: "2026-09-01T00:00:00Z", lastSeenAt: "2026-12-01T00:00:00Z", deviceCount: 20, jamfTitleIds: null, jamfTitles: [],
    patchState: null, isLatest: null, patchAvailable: null, patchAvailableSince: null, releasesMissed: null, thisVersionSeen: null, latestVersion: null,
    latestReleasedAt: null, eaAssumed: null, referenceTitleId: null, sentenceTitleId: null, releasedAt: null, evaluatedAt: null, evaluatedSignature: null,
    vuln: { assessment: "covered", corpusAsOf: "2026-12-01", counts: { total, kev: 0, severity: { critical: 0, high: total, medium: 0, low: 0 } },
      daysOldestPublished: { total: 90, severity: { critical: null, high: 90, medium: null, low: null } }, vulnIDs: [], vulnIDsTruncated: false },
    vulnUpdate: null, seenHereDays: null };
}
const BUILDS = [build(1, "17.6", 30), build(2, "18.2", 0)];

/** `matching` is how many builds the same filter lists under By build, `aged` how many *Longest exposed* has. */
function lists(matching = 0, aged = 0) {
  return (query: CatalogQuery = {}) => ({ items: query.appHash ? BUILDS : [],
    total: query.appHash ? BUILDS.length : query.vuln === "unknown_app" ? 271 : query.order === "age" ? aged : query.order === "payoff" ? 0 : matching,
    page: 1, pageSize: query.pageSize ?? 10, corpusAsOf: "2026-12-01", corpusRelease: null, vulnJudged: true,
    summary: query.appHash ? null : { entries: 301, installed: 301, matched: 0, unmatched: 301 } });
}
const apps = (items: Application[] = APPS, total = items.length) => ({ items, total, page: 1, pageSize: 10, corpusAsOf: "2026-12-01", corpusRelease: null });
function Address() { return <output data-testid="address">{useLocation().search}</output>; }
const address = () => new URLSearchParams(screen.getByTestId("address").textContent ?? "");
const asked = () => vi.mocked(listApplications).mock.calls.map(([query]) => query ?? {});
const catalog = () => vi.mocked(listCatalog).mock.calls.map(([query]) => query ?? {});

function open(permissions: string[] = [], at = PAGE, answer: ReturnType<typeof apps> | Error = apps(), matching = 0, aged = 0) {
  useAuthStore.setState({ user: { id: "u", displayName: "A", email: "a@example.test", permissions, roles: [],
    tenant: null, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false } });
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => lists(matching, aged)(query) as never);
  vi.mocked(listApplications).mockImplementation(async () => { if (answer instanceof Error) throw answer; return answer; });
  vi.mocked(apiRequest).mockImplementation(async path => (String(path).startsWith("/posture") ? { items: [] } : { available: false, providers: [], reason: null }));
  render(<LocaleProvider><MemoryRouter initialEntries={[at]}><Routes>
    <Route path={PAGE} element={<><VulnerabilitiesPage /><Address /></>} />
    <Route path="*" element={null} />
  </Routes></MemoryRouter></LocaleProvider>);
}

it("opens grouped by app: one row per app, with its builds, Macs, findings and average", async () => {
  open();
  const safari = await screen.findByRole("link", { name: "Safari" });
  expect(safari.getAttribute("href")).toBe(`/devices/applications/${SAFARI}`);
  // *With findings* is one exact question to the route, and every by-app read asks for its exposure order.
  expect(asked()).toEqual([{ q: undefined, deviceScope: undefined, ...ANY, page: 1, pageSize: 10 }]);
  const row = safari.closest("tr")!;
  expect(row.textContent).toContain("com.apple.Safari");
  expect(row.textContent).toContain(short.builds(3));
  expect(row.textContent).toContain("1,200");
  expect(row.textContent).toContain("30.0");
  expect(row.textContent).toContain("KEV 4");
  expect(row.textContent).toContain(`40/40 ${shared.assessed}`);
  // One build reads *1 build*, and partial coverage says so beside the count it qualifies.
  const chrome = screen.getByRole("link", { name: "Google Chrome" }).closest("tr")!;
  expect(chrome.textContent).toContain(short.builds(1));
  expect(chrome.textContent).toContain(`16/25 ${shared.assessed} · ${shared.partial}`);

  expect(screen.getByRole("heading", { name: copy.mostExposed })).toBeTruthy();
  expect(screen.getByText(short.appsHint)).toBeTruthy();
  // The build list's own hint and its seventh column belong to By build.
  expect(screen.queryByText(copy.mostExposedHint)).toBeNull();
  expect(screen.getAllByRole("columnheader").map(cell => cell.textContent)).toEqual(expect.arrayContaining([short.colApp, short.colBuilds, shared.findings, shared.average]));
  expect(screen.queryByRole("columnheader", { name: copy.colFix })).toBeNull();
  expect(screen.getByRole("button", { name: short.groupApp, pressed: true })).toBeTruthy();
  expect(screen.getByRole("button", { name: short.groupBuild, pressed: false })).toBeTruthy();
  // The two ranked lists of builds stay under it.
  expect(screen.getByRole("heading", { name: copy.easilyPatchable })).toBeTruthy();
  expect(screen.getByRole("heading", { name: copy.longestExposed })).toBeTruthy();
  // Without device:read the Macs figure is a figure and not a way into Devices.
  expect(screen.queryByRole("link", { name: "40" })).toBeNull();
});

it("opens a row to that app's installed builds, reads them once, and closes it", async () => {
  open();
  await screen.findByRole("link", { name: "Safari" });
  expect(catalog().some(query => query.appHash !== undefined)).toBe(false);
  const toggle = screen.getByRole("button", { name: `${short.builds(3)} Safari`, expanded: false });
  fireEvent.click(toggle);
  // The build list's own row: name and version, and the columns By build draws.
  expect(await screen.findByRole("link", { name: "Safari 17.6" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Safari 18.2" })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: copy.colFix })).toBeTruthy();
  expect(catalog().filter(query => query.appHash !== undefined)).toEqual([{ appHash: SAFARI, deviceScope: undefined }]);
  expect(screen.getByRole("button", { name: `${short.builds(3)} Safari`, expanded: true })).toBeTruthy();
  // The other app's row stays shut.
  expect(screen.getByRole("button", { name: `${short.builds(1)} Google Chrome`, expanded: false })).toBeTruthy();

  fireEvent.click(toggle);
  expect(screen.queryByRole("link", { name: "Safari 17.6" })).toBeNull();
  expect(screen.queryByRole("columnheader", { name: copy.colFix })).toBeNull();
});

it("says so when an app's builds cannot be read", async () => {
  open();
  await screen.findByRole("link", { name: "Safari" });
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => { if (query.appHash) throw new Error("no answer"); return lists()(query) as never; });
  fireEvent.click(screen.getByRole("button", { name: `${short.builds(3)} Safari` }));
  expect(await screen.findByText(short.buildsFailed)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Google Chrome" })).toBeTruthy();
});

it("switches to By build in the address, keeps the grouping through a filter chip, and switches back", async () => {
  open();
  await screen.findByRole("link", { name: "Safari" });
  fireEvent.click(screen.getByRole("button", { name: short.groupBuild }));
  expect(address().get("group")).toBe("build");
  expect(await screen.findByText(copy.mostExposedHint)).toBeTruthy();
  expect(screen.queryByRole("link", { name: "Safari" })).toBeNull();
  expect(screen.queryByText(short.appsHint)).toBeNull();
  expect(screen.getByRole("columnheader", { name: copy.colFix })).toBeTruthy();
  expect(screen.getByRole("button", { name: short.groupBuild, pressed: true })).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: copy.filterCritical }));
  await waitFor(() => expect(address().get("band")).toBe("critical"));
  expect(address().get("group")).toBe("build");

  vi.mocked(listApplications).mockClear();
  fireEvent.click(screen.getByRole("button", { name: short.groupApp }));
  expect(address().has("group")).toBe(false);
  expect(address().get("band")).toBe("critical");
  await screen.findByRole("link", { name: "Safari" });
  // One band is an exact question, so the list under it carries no caveat.
  expect(asked()).toEqual([{ q: undefined, deviceScope: undefined, severities: ["critical"], hasKev: false, hasFindings: false, order: "exposure", page: 1, pageSize: 10 }]);
});

it("opens each grouping on its own first ten", async () => {
  open([], `${PAGE}?group=build`, apps(), 26);
  fireEvent.click(await screen.findByRole("button", { name: copy.seeAll(26) }));
  expect(await screen.findByText(copy.pageOf(1, 1))).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: short.groupApp }));
  await screen.findByRole("link", { name: "Safari" });
  expect(screen.queryByText(copy.pageOf(1, 1))).toBeNull();
  // Back on the build list, it is the ten it opens with and not the page left behind.
  fireEvent.click(screen.getByRole("button", { name: short.groupBuild }));
  expect(await screen.findByRole("button", { name: copy.seeAll(26) })).toBeTruthy();
  expect(screen.queryByText(copy.pageOf(1, 1))).toBeNull();
});

it("opens a link that asks for By build on the build list, and reads no apps for it", async () => {
  open([], `${PAGE}?group=build`);
  expect(await screen.findByText(copy.mostExposedHint)).toBeTruthy();
  expect(screen.getByRole("button", { name: short.groupBuild, pressed: true })).toBeTruthy();
  expect(asked()).toEqual([]);
});

it("asks for KEV alone under On CISA KEV", async () => {
  open([], `${PAGE}?vuln=kev`);
  await screen.findByRole("link", { name: "Safari" });
  expect(asked()).toEqual([{ q: undefined, deviceScope: undefined, severities: [], hasKev: true, hasFindings: false, order: "exposure", page: 1, pageSize: 10 }]);
});

it.each([["vuln=clean", short.clean], ["vuln=unknown_app", copy.numAppsUnknown], ["vuln=patchable&order=payoff", copy.easilyPatchable],
  ["jamf=unmatched", copy.mostExposed]])("keeps %s a list of builds, with no switch", async (query, heading) => {
  open([], `${PAGE}?${query}`);
  expect(await screen.findByRole("heading", { name: heading })).toBeTruthy();
  expect(screen.queryByRole("heading", { name: short.group })).toBeNull();
  expect(screen.queryByRole("button", { name: short.groupApp })).toBeNull();
  expect(screen.queryByText(short.appsHint)).toBeNull();
  expect(asked()).toEqual([]);
});

it("leaves Longest exposed a list of builds when its See all is pressed from By app", async () => {
  open([], PAGE, apps(), 0, 37);
  await screen.findByRole("link", { name: "Safari" });
  fireEvent.click(await screen.findByRole("button", { name: copy.seeAll(37) }));
  // The aged list is the page's one list now: builds, paged, and nothing to switch.
  expect(await screen.findByText(short.oldest)).toBeTruthy();
  expect(screen.getByText(copy.pageOf(1, 1))).toBeTruthy();
  expect(screen.queryByRole("heading", { name: short.group })).toBeNull();
  expect(screen.queryByText(short.appsHint)).toBeNull();
  expect(screen.queryByRole("link", { name: "Safari" })).toBeNull();
  await waitFor(() => expect(catalog().some(query => query.order === "age" && query.pageSize === 50)).toBe(true));
});

it("reads the apps, the Macs behind one and its builds inside the device filter", async () => {
  open(["device:read"], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`);
  await screen.findByRole("link", { name: "Safari" });
  expect(asked()).toEqual([{ q: undefined, deviceScope: SCOPE, ...ANY, page: 1, pageSize: 10 }]);
  const macs = new URL(screen.getByRole("link", { name: "40" }).getAttribute("href")!, "http://pod.test");
  expect(macs.pathname).toBe("/devices");
  expect(Object.fromEntries(macs.searchParams)).toEqual({ appHash: SAFARI, deviceScope: SCOPE });
  fireEvent.click(screen.getByRole("button", { name: `${short.builds(3)} Safari` }));
  await screen.findByRole("link", { name: "Safari 17.6" });
  expect(catalog().filter(query => query.appHash !== undefined)).toEqual([{ appHash: SAFARI, deviceScope: SCOPE }]);
  for (const name of ["Safari", "Safari 17.6"]) {
    const link = new URL(screen.getByRole("link", { name }).getAttribute("href")!, "http://pod.test");
    expect(link.pathname).toBe(`/devices/applications/${SAFARI}`);
    expect(link.searchParams.get("deviceScope")).toBe(SCOPE);
  }
  const buildLink = new URL(screen.getAllByRole("link", { name: "20" })[0].getAttribute("href")!, "http://pod.test");
  expect(Object.fromEntries(buildLink.searchParams)).toEqual({ appHash: SAFARI, versionHash: "v1", deviceScope: SCOPE });
  // Switching the grouping keeps whose Macs are being read.
  fireEvent.click(screen.getByRole("button", { name: short.groupBuild }));
  expect(address().get("deviceScope")).toBe(SCOPE);
  expect(address().get("group")).toBe("build");
});

it("links the Macs figure to Devices by app when no device filter is applied", async () => {
  open(["device:read"]);
  await screen.findByRole("link", { name: "Safari" });
  expect(screen.getByRole("link", { name: "40" }).getAttribute("href")).toBe(`/devices?appHash=${SAFARI}`);
});

it("searches the apps with the box's text, and an empty answer speaks for the search", async () => {
  open();
  await screen.findByRole("link", { name: "Safari" });
  vi.mocked(listApplications).mockImplementation(async () => apps([]));
  fireEvent.change(screen.getByRole("textbox", { name: copy.searchPlaceholder }), { target: { value: "zoom" } });
  expect(await screen.findByText(short.appsNoMatch)).toBeTruthy();
  expect(asked().at(-1)).toEqual({ q: "zoom", deviceScope: undefined, ...ANY, page: 1, pageSize: 10 });
  // A version matches builds and no app, so the sentence sends the reader to the list that has them.
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => lists(2)(query) as never);
  fireEvent.change(screen.getByRole("textbox", { name: copy.searchPlaceholder }), { target: { value: "17.6" } });
  expect(await screen.findByText(short.appsByBuild(2, "2"))).toBeTruthy();
  expect(screen.queryByText(short.appsNoMatch)).toBeNull();
});

it("speaks for the fleet only where By build lists nothing either", async () => {
  open([], PAGE, apps([]), 0);
  expect(await screen.findByText(short.appsNone)).toBeTruthy();
  cleanup();
  // Builds with findings and no app listed: saying no app has a finding would be false.
  open([], PAGE, apps([]), 26);
  expect(await screen.findByText(short.appsByBuild(26, "26"))).toBeTruthy();
  expect(screen.queryByText(short.appsNone)).toBeNull();
  cleanup();
  open([], `${PAGE}?vuln=kev`, apps([]), 0);
  expect(await screen.findByText(short.appsNoRows)).toBeTruthy();
});

it("says the list of apps could not be read, and still draws the lists of builds under it", async () => {
  open([], PAGE, new Error("no answer"));
  expect(await screen.findByText(short.appsFailed)).toBeTruthy();
  expect(screen.getByRole("heading", { name: copy.longestExposed })).toBeTruthy();
});

it("pages every app on request, and comes back to the first ten", async () => {
  open([], PAGE, apps(APPS, 137));
  await screen.findByRole("link", { name: "Safari" });
  expect(screen.queryByText(copy.pageOf(1, 3))).toBeNull();
  vi.mocked(listApplications).mockClear();
  fireEvent.click(screen.getByRole("button", { name: copy.seeAll(137) }));
  expect(await screen.findByText(copy.pageOf(1, 3))).toBeTruthy();
  await waitFor(() => expect(asked().at(-1)).toMatchObject({ page: 1, pageSize: 50 }));
  fireEvent.click(screen.getByRole("button", { name: copy.next }));
  expect(await screen.findByText(copy.pageOf(2, 3))).toBeTruthy();
  await waitFor(() => expect(asked().at(-1)).toMatchObject({ page: 2, pageSize: 50 }));
  await screen.findByRole("link", { name: "Safari" });
  // A moved filter starts at its own first page, with the row that was open shut.
  fireEvent.click(screen.getByRole("button", { name: `${short.builds(3)} Safari` }));
  await screen.findByRole("link", { name: "Safari 17.6" });
  fireEvent.change(screen.getByRole("textbox", { name: copy.searchPlaceholder }), { target: { value: "saf" } });
  await waitFor(() => expect(asked().at(-1)).toMatchObject({ q: "saf", page: 1, pageSize: 50 }));
  expect(await screen.findByText(copy.pageOf(1, 3))).toBeTruthy();
  await screen.findByRole("link", { name: "Safari" });
  expect(screen.queryByRole("link", { name: "Safari 17.6" })).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: short.appsFewer }));
  await waitFor(() => expect(asked().at(-1)).toMatchObject({ page: 1, pageSize: 10 }));
  expect(screen.queryByText(copy.pageOf(1, 3))).toBeNull();
  expect(await screen.findByRole("button", { name: copy.seeAll(137) })).toBeTruthy();
});

it("says so in German", async () => {
  localStorage.setItem("locale", "de");
  open();
  await screen.findByRole("link", { name: "Safari" });
  const german = findingsCopy.de;
  expect(screen.getByRole("heading", { name: german.group })).toBeTruthy();
  expect(screen.getByRole("button", { name: german.groupApp, pressed: true })).toBeTruthy();
  expect(screen.getByRole("button", { name: german.groupBuild, pressed: false })).toBeTruthy();
  expect(screen.getByText(german.appsHint)).toBeTruthy();
  expect(screen.getByRole("button", { name: `${german.builds(3)} Safari` })).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: german.colBuilds })).toBeTruthy();
});

it("preserves the provider on By build, Easily patchable and Longest exposed links", async () => {
  const scope = JSON.stringify({ match: "all", rules: [], connectionId: 17 });
  open(["device:read"], `${PAGE}?group=build&deviceScope=${encodeURIComponent(scope)}`);
  vi.mocked(listCatalog).mockImplementation(async (q = {}) => ({ ...lists()(q), items: [BUILDS[0]], total: 1 }));
  const apps = await screen.findAllByRole("link", { name: "Safari 17.6" });
  expect(apps).toHaveLength(3);
  for (const app of apps) expect(new URL(app.getAttribute("href")!, "http://pod.test").searchParams.get("deviceScope")).toBe(scope);
  const carriers = screen.getAllByRole("link", { name: "20" });
  expect(carriers).toHaveLength(2);
  for (const link of carriers) {
    const target = new URL(link.getAttribute("href")!, "http://pod.test");
    expect(Object.fromEntries(target.searchParams)).toEqual({ appHash: SAFARI, versionHash: "v1", deviceScope: scope });
  }
});

it("ignores an old scoped build request after opening the same app on a different population", async () => {
  open(["device:read"], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`);
  const button = { name: `${short.builds(3)} Safari` };
  const toggle = await screen.findByRole("button", button);
  function heldRead() {
    type Answer = Awaited<ReturnType<typeof listCatalog>>;
    let resolve!: (value: Answer) => void;
    const promise = new Promise<Answer>(done => { resolve = done; });
    return { promise, resolve };
  }
  const first = heldRead();
  const second = heldRead();
  vi.mocked(listCatalog).mockImplementation(async (query = {}) =>
    query.appHash ? (query.deviceScope ? first.promise : second.promise) : lists()(query));
  fireEvent.click(toggle);
  fireEvent.click(screen.getByRole("button", { name: short.macsClear }));
  fireEvent.click(await screen.findByRole("button", button));
  await act(async () => first.resolve(lists()({ appHash: SAFARI })));
  expect(screen.queryByRole("link", { name: "Safari 17.6" })).toBeNull();
  await act(async () => second.resolve({ ...lists()({ appHash: SAFARI }), items: [BUILDS[1]] }));
  expect(screen.getByRole("link", { name: "Safari 18.2" })).toBeTruthy();
});

it("keeps a build row's timeout advice visible alongside a different list refusal", async () => {
  const busy = "The database is still preparing other regex filters. Try again in a few seconds.";
  const timeout = "The regex device filter exceeded the database time limit. Simplify the expression.";
  open(["device:read"], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`);
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => {
    if (query.order === "payoff") throw new ApiError(503, busy);
    if (query.appHash) throw new ApiError(408, timeout);
    return lists()(query);
  });
  fireEvent.click(await screen.findByRole("button", { name: `${short.builds(3)} Safari` }));
  expect((await screen.findByText(timeout)).closest("td")).toBeTruthy();
  expect(screen.getByText(busy)).toBeTruthy();
  expect(screen.getAllByRole("alert")).toHaveLength(2);
});

it("shows an expanded build's own 503 when the coverage count got the same answer", async () => {
  const busy = "The database is still preparing other regex filters. Try again in a few seconds.";
  open(["device:read"], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`);
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => {
    if (query.appHash || (query.vuln === "unknown_app" && query.pageSize === 1)) throw new ApiError(503, busy);
    return lists()(query);
  });
  await screen.findByText(short.coverageUnavailable);
  fireEvent.click(await screen.findByRole("button", { name: `${short.builds(3)} Safari` }));
  const alert = await screen.findByRole("alert");
  expect(alert.closest("td")).toBeTruthy();
  expect(alert.textContent).toBe(busy);
});
