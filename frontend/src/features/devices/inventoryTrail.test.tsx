// @vitest-environment jsdom
// "Back to results" across the inventory (#1135): the links into records and lists tested here
// remember the page they left, with that page's own way back; the rewrites of a page's own
// address tested here keep it; and each page says where its link goes. One synthetic API
// answers every page here.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { AttributeDetail } from "@/features/attributes/AttributeDetail";
import { AttributesPage } from "@/features/attributes/AttributesPage";
import { ChangesPage } from "@/features/changes/ChangesPage";
import { useAuthStore } from "@/features/auth/store";
import { PERMISSIONS, type AuthUser } from "@/features/auth/types";
import { GroupDetailPage } from "@/features/smartGroups/GroupDetailPage";
import { GroupList, GroupsPage } from "@/features/smartGroups/GroupsPage";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ApplicationRecordPage } from "./ApplicationRecordPage";
import { ApplicationsOverviewPage } from "./ApplicationsOverviewPage";
import { DevicePage } from "./DevicePage";
import { DevicesPage } from "./DevicesPage";
import { inventoryCopy } from "./inventoryCopy";

vi.mock("@/config/api", async (load) => ({ ...await load<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/catalog/DeviceScopeBuilder", () => ({ DeviceScopeBuilder: () => null }));
vi.mock("@/features/catalog/PatchPlanWorkspace", () => ({ PatchPlanWorkspace: () => null }));
const signedOut = useAuthStore.getState();
afterEach(() => { cleanup(); vi.mocked(apiRequest).mockReset(); useAuthStore.setState(signedOut, true); });

const c = inventoryCopy.en;
const scope = JSON.stringify({ match: "all", connectionId: 7, rules: [] });
const scoped = (extra: Record<string, string> = {}) => "?" + new URLSearchParams({ deviceScope: scope, ...extra });
const mac = { id: 1, externalId: "23", platform: "macos", mdmProvider: "jamf", mdmConnectionId: 7, hostname: "Synthetic Mac",
  serialNumber: "SYNTHETIC1", osVersion: "15.4.1", site: null, managed: true, supervised: true, building: null, department: null,
  buildingId: null, departmentId: null, lastSeenAt: null, lastInventoryAt: null, lastCheckIn: null, departedAt: null };
const editor = { id: 5, name: "Editor.app", bundleId: "com.example.editor", version: "3.1", shortVersion: null, appHash: "editor",
  versionHash: "build", isCompliant: null, patchAvailable: null, patchAvailableSince: null, lastPatchCheckAt: null, jamfTitleIds: null,
  patchState: null, thisVersionSeen: null, latestVersion: null, latestReleasedAt: null, releasesMissed: null, jamfTitles: [],
  eaAssumed: null, referenceTitleId: null, sentenceTitleId: null, daysSincePatchAvailable: null, vuln: { assessment: "off" }, vulnUpdate: null };
const assetTag = { definitionId: "5", name: "Asset tag", values: ["A1"], source: "jamf", enabled: true };
const build = { id: 1, name: "Editor.app", bundleId: "com.example.editor", appHash: "editor", versionHash: "build", version: "3.1",
  firstSeenAt: null, lastSeenAt: null, jamfTitleIds: [], jamfTitles: [], patchState: null, deviceCount: 2, vuln: { assessment: "off" }, vulnUpdate: null };
const alpha = { mdmConnectionId: 7, id: "41", name: "Alpha", smartGroup: true, siteId: null, members: 2, notMembers: 1, unknown: 0,
  criteriaCount: 1, lastDefinitionChange: null, costRank: null, departedAt: null };

// A page's own answers, by path; each is handed the request's query, for the ones that page.
type Answers = Record<string, (query: URLSearchParams) => Promise<unknown>>;
function serve(answers: Answers = {}) {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    const [pathname, query] = path.split("?");
    if (Object.hasOwn(answers, pathname)) return answers[pathname](new URLSearchParams(query));
    if (pathname === "/devices") return { items: [mac], total: 120, corpusAsOf: null };
    if (pathname === "/devices/1") return { ...mac, corpusAsOf: null, apps: [editor], extensionAttributes: [assetTag] };
    if (pathname === "/devices/1/observation") return { observed: false, observedAt: null, groups: [], sections: [] };
    if (pathname === "/devices/1/history") return { items: [], hasMore: false, page: 1 };
    if (pathname === "/changes") return { items: [], total: 0, devicesTotal: 0, page: 1, pageSize: 50, userFilter: null };
    if (pathname === "/changes/prompt") return { available: false, reason: "flag_off", providers: [] };
    if (pathname === "/applications") return { items: [{ appHash: "editor", name: "Editor.app", bundleId: "com.example.editor", deviceCount: 10,
      versionCount: 2, matchedDeviceCount: 0, patchAvailableDeviceCount: 0 }], total: 1, page: 1, pageSize: 100, corpusAsOf: null, corpusRelease: null };
    if (pathname === "/catalog") return { items: [build], corpusAsOf: null };
    if (pathname === "/catalog/lookup" || pathname === "/mdm/status") return [];
    if (pathname === "/groups") return { items: [alpha] };
    if (pathname === "/groups/7/41") return { name: "Alpha", mdmConnectionId: 7, id: "41", kind: "smart", siteId: null, jamfUrl: null,
      catalogStatus: null, departedAt: null, criteria: [{ name: assetTag.name, searchType: "is", value: "A1" }],
      criterionAttributes: { [assetTag.name]: "ea:7:5" }, attributeKey: "group:7:41", members: 2, notMembers: 1, unknown: 0 };
    if (pathname === "/attributes") return [{ key: "ea:7:5", label: "Asset tag", origin: "jamf_extension_attribute", section: "extension_attributes",
      dataType: "string", level: "normal", tracked: true, departed: false, chartable: true }];
    if (pathname.endsWith("/breakdown")) return { rows: [{ value: "A1", count: 1 }], total: 1, noValue: 0, notReported: 0, otherDevices: 0,
      otherValues: 0, distinctCount: 1, multiValued: false, unique: false };
    if (pathname.endsWith("/history")) return { since: null, reason: "no_changes_recorded", values: [], days: [] };
    if (pathname.startsWith("/attributes/")) return { label: "Asset tag", reason: null, description: null, dataType: "STRING", inputType: "TEXT",
      popupChoices: null, enabled: true, inventoryDisplayType: null };
    return { sections: [], entries: [] };
  });
}
function signIn(permissions: string[] = [PERMISSIONS.DEVICE_READ, PERMISSIONS.APP_READ]) {
  const user: AuthUser = { id: "reader", email: "reader@example.test", displayName: "Reader", roles: ["viewer"], permissions,
    tenant: { id: "org-a", name: "A", slug: "a" }, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false };
  useAuthStore.setState({ status: "authenticated", user });
}
function Where() {
  const { pathname, search, state } = useLocation();
  return <output data-testid="where">{JSON.stringify({ pathname, search, state })}</output>;
}
const where = () => JSON.parse(screen.getByTestId("where").textContent!) as { pathname: string; search: string; state: unknown };
// The browser's Back button: one entry back in the history.
function BrowserBack() {
  const navigate = useNavigate();
  return <button type="button" onClick={() => navigate(-1)}>Browser Back</button>;
}
function open(pathname: string, search: string, state: unknown, routes: ReactNode, answers: Answers = {}) {
  serve(answers);
  return render(<LocaleProvider><MemoryRouter initialEntries={[{ pathname, search, state }]}>
    <Routes>{routes}</Routes><Where /><BrowserBack />
  </MemoryRouter></LocaleProvider>);
}

const routes = {
  mac: <Route path="/devices/:deviceId" element={<DevicePage />} />,
  list: <Route path="/devices" element={<DevicesPage />} />,
  installed: <Route path="/devices/applications" element={<ApplicationsOverviewPage />} />,
  record: <Route path="/devices/applications/:appHash" element={<ApplicationRecordPage />} />,
  census: <Route path="/devices/groups" element={<GroupList />} />,
  group: <Route path="/devices/groups" element={<GroupsPage />}>
    <Route index element={<GroupList />} />
    <Route path="cost" element={<p>cost page</p>} />
    <Route path=":connectionId/:groupId" element={<GroupDetailPage />} />
  </Route>,
  directory: <Route path="/devices/attributes" element={<AttributesPage />} />,
  attribute: <Route path="/devices/attributes/:key" element={<AttributeDetail />} />,
  changes: <Route path="/devices/changes" element={<ChangesPage />} />
};
// The page each link sits on was itself opened from results: its own entry carries that way back.
const earlier = { inventoryResults: { pathname: "/devices", search: "?q=Earlier&page=3" } };
const fromChanges = { inventoryResults: { pathname: "/devices/changes", search: "?subjectId=23" } };
// A Mac with one recorded observation, and an attribute or group with one recorded day.
const observed = { id: "p1", kind: "inventory", observedAt: "2026-12-10T12:00:00Z", collectedAt: "2026-12-10T18:00:00Z" };
const recorded = {
  "/devices/1/history": async () => ({ items: [observed], hasMore: false, page: 1 }),
  "/devices/1/history/point": async () => ({ ...observed, spanId: "span-1", values: [], choices: [], baseline: false, assessment: null,
    summary: { status: "unavailable", text: null, provider: null, reason: null } })
};
// A Mac with fourteen recorded states, newest first: two timeline pages, answered by the page asked for (#1196).
// Its one value changes at the newest state, so the value before it is the state before it, on the same page.
const state = (n: number) => ({ id: `p${n}`, kind: "inventory", observedAt: `2026-11-${n + 10}T12:00:00Z`, collectedAt: `2026-11-${n + 10}T18:00:00Z` });
const states = Array.from({ length: 14 }, (_, i) => state(14 - i));
const vault = { key: "disk_encryption.fileVault2Enabled", label: "FileVault enabled", section: "disk_encryption", field: "fileVault2Enabled", enabled: true, before: null };
const paged: Answers = {
  "/devices/1/history": async (query) => {
    const page = Number(query.get("page"));
    return { items: states.slice((page - 1) * 12, page * 12), hasMore: states.length > page * 12, page };
  },
  "/devices/1/history/point": async (query) => ({ ...states.find((s) => s.id === query.get("point")), spanId: `span-${query.get("point")}`,
    values: [{ ...vault, state: "present", value: query.get("point") === "p14" }], choices: [], baseline: false, assessment: null,
    summary: { status: "unavailable", text: null, provider: null, reason: null } }),
  "/devices/1/history/previous": async () => ({ previous: { ...state(13), state: "present", value: false, page: 1 }, searched: 1, complete: true })
};
/** A state's dot on the timeline, by the time the Mac reported it. */
function dot(n: number) {
  const label = `${en.deviceHistory.observed}: ${new Date(state(n).observedAt).toLocaleString("en")} ·`;
  const found = screen.getAllByRole("button").find((button) => button.getAttribute("aria-label")?.startsWith(label));
  if (!found) throw new Error(`state ${n} has no dot on this page of the timeline`);
  return found;
}
const pressedDots = () => screen.getAllByRole("button", { pressed: true }).map((d) => d.getAttribute("aria-label"));
const evidence = () => screen.findByRole("link", { name: en.deviceHistory.evidence });
/** The card on its second page with the older of that page's two states picked, as the operator left it. */
async function onTheOlderState() {
  expect([pressedDots(), screen.getByText(en.deviceHistory.historical).tagName]).toEqual([[dot(1).getAttribute("aria-label")], "SPAN"]);
  expect([dot(2).getAttribute("aria-pressed"), screen.getByRole("button", { name: en.deviceHistory.older }).getAttribute("aria-disabled")]).toEqual(["false", "true"]);
}
const day = "2026-12-10";
const recordedDay = (key: string, value: string) => ({ [`/attributes/${encodeURIComponent(key)}/history`]: async () =>
  ({ since: "2026-12-01T00:00:00Z", reason: null, values: [value], days: [{ day, counts: [1], total: 1, other: 0, noValue: 0, notReported: 0 }] }) });
const dayChanges = (attributeKey: string) => "/devices/changes?" +
  new URLSearchParams({ attributeKey, deviceScope: scope, since: day + "T00:00:00Z", until: "2026-12-11T00:00:00.000Z" });

it.each([
  { name: "a Devices row", path: "/devices", search: scoped({ q: "Mac", page: "2" }), page: routes.list, lands: "/devices/:deviceId",
    link: () => screen.findByRole("link", { name: mac.hostname }), to: "/devices/1" + scoped() },
  { name: "a Mac's app", path: "/devices/1", search: scoped(), page: routes.mac, lands: "/devices/applications/:appHash",
    link: () => screen.findByRole("link", { name: editor.name }), to: "/devices/applications/editor" + scoped() },
  { name: "a Mac's attribute", path: "/devices/1", search: scoped(), page: routes.mac, lands: "/devices/attributes/:key",
    link: () => screen.findByRole("link", { name: assetTag.name }), to: null },
  { name: "a Mac's change history", path: "/devices/1", search: scoped(), page: routes.mac, lands: "/devices/changes",
    link: () => screen.findByRole("link", { name: en.devices.detail.changes.all }),
    to: "/devices/changes" + scoped({ connectionId: "7", subjectKind: "computer", subjectId: "23" }) },
  { name: "an installed app's device count", path: "/devices/applications", search: scoped({ q: "Editor", page: "2" }), page: routes.installed,
    lands: "/devices", link: () => screen.findByRole("link", { name: "10" }), to: "/devices?" + new URLSearchParams({ appHash: "editor", deviceScope: scope }) },
  { name: "an app record's carriers", path: "/devices/applications/editor", search: scoped({ q: "Editor" }), page: routes.record, lands: "/devices",
    link: () => screen.findByRole("link", { name: en.applications.record.allCarriers }), to: null },
  { name: "a build's carriers on an app record", path: "/devices/applications/editor", search: scoped({ q: "Editor" }), page: routes.record, lands: "/devices",
    link: () => screen.findByRole("link", { name: en.applications.record.carriers }),
    to: "/devices?" + new URLSearchParams({ appHash: "editor", versionHash: "build", deviceScope: scope }) },
  { name: "an installed app's name", path: "/devices/applications", search: scoped({ q: "Editor", page: "2" }), page: routes.installed,
    lands: "/devices/applications/:appHash", link: () => screen.findByRole("link", { name: editor.name }), to: "/devices/applications/editor" + scoped({ q: "Editor" }) },
  // The row itself opens the record too: a press on a cell that holds no link.
  { name: "an installed app's row", path: "/devices/applications", search: scoped({ q: "Editor", page: "2" }), page: routes.installed,
    lands: "/devices/applications/:appHash", link: () => screen.findByText(editor.bundleId), to: "/devices/applications/editor" + scoped({ q: "Editor" }) },
  { name: "an attribute in the directory", path: "/devices/attributes", search: scoped({ q: "Asset" }), page: routes.directory,
    lands: "/devices/attributes/:key", link: () => screen.findByRole("link", { name: assetTag.name }), to: "/devices/attributes/ea%3A7%3A5" + scoped() },
  { name: "a census group", path: "/devices/groups", search: scoped({ q: "Alp", sort: "members" }), page: routes.census,
    lands: "/devices/groups/:connectionId/:groupId", link: () => screen.findByRole("link", { name: alpha.name }), to: "/devices/groups/7/41" + scoped() },
  { name: "a census count", path: "/devices/groups", search: scoped({ q: "Alp", sort: "members" }), page: routes.census,
    lands: "/devices/groups/:connectionId/:groupId", link: () => screen.findByRole("link", { name: `${alpha.name} · ${en.groupList.members}: 2` }),
    to: "/devices/groups/7/41" + scoped({ membership: "in" }) },
  { name: "a group's criterion", path: "/devices/groups/7/41", search: scoped(), page: routes.group, lands: "/devices/attributes/:key",
    link: () => screen.findByRole("link", { name: assetTag.name }), to: "/devices/attributes/ea%3A7%3A5" + scoped() },
  // The evidence link's whole address: the observation, under the device filter the Mac's page was opened with (#1163).
  { name: "a Mac's recorded observation", path: "/devices/1", search: scoped(), page: routes.mac, lands: "/devices/changes",
    link: evidence, to: "/devices/changes?" + new URLSearchParams({ deviceScope: scope, spanId: "span-1" }), answers: recorded },
  // The operator pages back in Device history and picks an older state first: the link remembers that place, and
  // Back brings the card to it, not to the first page and the newest state (#1196).
  { name: "a Mac's older observation, picked on its second page", path: "/devices/1", search: scoped(), page: routes.mac, lands: "/devices/changes",
    link: evidence, to: "/devices/changes?" + new URLSearchParams({ deviceScope: scope, spanId: "span-p1" }), answers: paged,
    prepare: async () => {
      fireEvent.click(await screen.findByRole("button", { name: en.deviceHistory.older }));
      await waitFor(() => dot(2));
      fireEvent.click(dot(1));
      await waitFor(onTheOlderState);
    }, left: scoped({ historyPage: "2", historyPoint: "p1" }), restored: onTheOlderState },
  { name: "a day in an attribute's history", path: "/devices/attributes/ea%3A7%3A5", search: scoped(), page: routes.attribute, lands: "/devices/changes",
    link: () => screen.findByRole("link", { name: en.attributeHistory.changes(day) }), to: dayChanges("ea:7:5"), answers: recordedDay("ea:7:5", "A1") },
  // The same day as a row of the counts table, here on a group.
  { name: "a day in a group's history table", path: "/devices/groups/7/41", search: scoped(), page: routes.group, lands: "/devices/changes",
    link: () => screen.findByRole("link", { name: day }), to: dayChanges("group:7:41"), answers: recordedDay("group:7:41", "in") }
])("$name remembers the page it left, with that page's own way back", async ({ path, search, page, lands, link, to, answers, prepare, left = search, restored }) => {
  signIn();
  open(path, search, earlier, <>{page}<Route path={lands} element={<p>landed</p>} /></>, answers);
  if (prepare) await prepare();
  expect(where().search).toBe(left);
  fireEvent.click(await link());
  await screen.findByText("landed");
  const landed = where();
  if (to) expect(landed.pathname + landed.search).toBe(to);
  expect(landed.state).toEqual({ inventoryResults: { pathname: path, search: left, state: earlier } });
  // The link added an entry and did not replace the page: the browser's Back returns to it as it was.
  fireEvent.click(screen.getByRole("button", { name: "Browser Back" }));
  await waitFor(() => expect(where().pathname + where().search).toBe(path + left));
  expect(where().state).toEqual(earlier);
  if (restored) await waitFor(restored);
});

const period = () => screen.getByRole("combobox", { name: new RegExp("^" + en.attributeHistory.period) });
const ninetyDays = (query: URLSearchParams) => query.get("historyDays") === "90";
it.each([
  { name: "the Devices pager", path: "/devices", search: scoped({ q: "Mac" }), page: routes.list,
    press: () => screen.getByRole("button", { name: en.devices.next }), wrote: (query: URLSearchParams) => query.get("page") === "2" },
  { name: "the device filter bar", path: "/devices", search: scoped({ q: "Mac" }), page: routes.list,
    press: () => screen.getByRole("button", { name: en.scopeBar.clear }), wrote: (query: URLSearchParams) => !query.has("deviceScope") },
  { name: "an attribute's pager", path: "/devices/attributes/ea%3A7%3A5", search: scoped(), page: routes.attribute,
    press: () => screen.getByRole("button", { name: en.devices.next }), wrote: (query: URLSearchParams) => query.get("page") === "2" },
  { name: "a group's membership", path: "/devices/groups/7/41", search: scoped(), page: routes.group,
    press: () => screen.getAllByRole("button", { name: `${en.groupList.members} (2)` })[0], wrote: (query: URLSearchParams) => query.get("membership") === "in" },
  // The history period is a select: a choice, not a press.
  { name: "an attribute's history period", path: "/devices/attributes/ea%3A7%3A5", search: scoped(), page: routes.attribute,
    press: period, choose: "90", wrote: ninetyDays },
  { name: "a group's history period", path: "/devices/groups/7/41", search: scoped(), page: routes.group, press: period, choose: "90", wrote: ninetyDays },
  // Opened from the census, a group's way back is its list tab, to the census as it was left.
  { name: "a census group's history period", path: "/devices/groups/7/41", search: scoped(), page: routes.group,
    press: period, choose: "90", wrote: ninetyDays, from: { inventoryResults: { pathname: "/devices/groups", search: scoped({ q: "Alp" }), state: earlier } },
    back: [en.groupList.list, "/devices/groups" + scoped({ q: "Alp" })] },
  // A Mac's page keeps the operator's place in its own address (#1196, #1163). Its name is the heading there, not a
  // link, so each row waits for what it presses. Older, a previous value's jump and the apps' order are entries of
  // their own; a timeline dot replaces the entry, so stepping through states leaves one way Back.
  { name: "a Mac's Device history: ← Older", path: "/devices/1", search: scoped(), page: routes.mac, answers: paged, ready: evidence, pushes: true,
    press: () => screen.getByRole("button", { name: en.deviceHistory.older }),
    wrote: (query: URLSearchParams) => query.get("historyPage") === "2" && !query.has("historyPoint") },
  { name: "a Mac's Device history: a timeline dot", path: "/devices/1", search: scoped(), page: routes.mac, answers: paged, ready: evidence,
    press: () => dot(5), wrote: (query: URLSearchParams) => query.get("historyPoint") === "p5" && !query.has("historyPage") },
  { name: "a Mac's Device history: Select this observation", path: "/devices/1", search: scoped(), page: routes.mac, answers: paged, pushes: true,
    ready: async () => {
      fireEvent.pointerEnter(await screen.findByRole("button", { name: /^FileVault: / }), { pointerType: "mouse" });
      return screen.findByRole("button", { name: en.deviceHistory.previous.select });
    },
    press: () => screen.getByRole("button", { name: en.deviceHistory.previous.select }),
    wrote: (query: URLSearchParams) => query.get("historyPoint") === "p13" && !query.has("historyPage") },
  { name: "a Mac's installed apps: Order by Jamf's patch state", path: "/devices/1", search: scoped(), page: routes.mac, pushes: true,
    ready: () => screen.findByRole("heading", { name: mac.hostname }),
    press: () => screen.getByRole("checkbox", { name: en.devices.detail.apps.orderByPatch }),
    wrote: (query: URLSearchParams) => query.get("appsOrder") === "patch" }
])("$name rewrites the address and keeps the way back", async ({ path, search, page, press, choose, wrote, from = fromChanges,
  back: [label, href] = [c.results, "/devices/changes?subjectId=23"], answers, pushes,
  ready = () => screen.findByRole("link", { name: mac.hostname }) }) => {
  signIn();
  open(path, search, from, page, answers);
  // The page's rows are in, so the pager takes the press.
  await ready();
  expect(screen.getByRole("link", { name: label }).getAttribute("href")).toBe(href);
  if (choose) fireEvent.change(press(), { target: { value: choose } }); else fireEvent.click(press());
  await waitFor(() => expect(wrote(new URLSearchParams(where().search))).toBe(true));
  expect(where().state).toEqual(from);
  expect(screen.getByRole("link", { name: label }).getAttribute("href")).toBe(href);
  // A period chosen is an entry of its own: the browser's Back returns to the page as it was before the choice.
  if (!choose && !pushes) return;
  fireEvent.click(screen.getByRole("button", { name: "Browser Back" }));
  await waitFor(() => expect(where().pathname + where().search).toBe(path + search));
  expect(where().state).toEqual(from);
});

const unread = (path: string): Record<string, () => Promise<unknown>> => ({ [path]: () => Promise.reject(new ApiError(500, "Internal Server Error")) });
it.each([
  { name: "the Devices list", path: "/devices", search: scoped(), page: routes.list, parent: ["/devices/applications", "?q=Editor"], lands: "/devices/applications" },
  { name: "a Mac", path: "/devices/1", search: scoped(), page: routes.mac, parent: ["/devices/applications/editor", scoped()], lands: "/devices/applications/:appHash" },
  { name: "a Mac it could not read", path: "/devices/1", search: scoped(), page: routes.mac, parent: ["/devices/applications/editor", scoped()],
    lands: "/devices/applications/:appHash", answers: unread("/devices/1") },
  { name: "a Mac opened from an attribute", path: "/devices/1", search: scoped(), page: routes.mac, parent: ["/devices/attributes/ea%3A7%3A5", scoped()],
    lands: "/devices/attributes/:key" },
  { name: "Changes", path: "/devices/changes", search: scoped(), page: routes.changes, parent: ["/devices/1", scoped()], lands: "/devices/:deviceId" },
  { name: "an app record", path: "/devices/applications/editor", search: scoped(), page: routes.record, parent: ["/devices/1", scoped()], lands: "/devices/:deviceId" },
  { name: "an app record it could not read", path: "/devices/applications/editor", search: scoped(), page: routes.record, parent: ["/devices/1", scoped()],
    lands: "/devices/:deviceId", answers: unread("/catalog") },
  { name: "an attribute", path: "/devices/attributes/ea%3A7%3A5", search: scoped(), page: routes.attribute, parent: ["/devices/1", scoped()], lands: "/devices/:deviceId" },
  { name: "a group", path: "/devices/groups/7/41", search: scoped(), page: routes.group, parent: ["/devices/changes", "?subjectId=23"], lands: "/devices/changes" },
  { name: "a group from the census", path: "/devices/groups/7/41", search: scoped(), page: routes.group, parent: ["/devices/groups", scoped({ q: "Alp" })],
    lands: null, link: en.groupList.list }
])("goes back from $name with the state the results had, their own way back in it", async ({ path, search, page, parent: [pathname, query], lands, answers, link }) => {
  signIn();
  open(path, search, { inventoryResults: { pathname, search: query, state: earlier } }, <>{page}{lands && <Route path={lands} element={<p>landed</p>} />}</>, answers);
  fireEvent.click(await screen.findByRole("link", { name: link ?? c.results }));
  await waitFor(() => expect(where().pathname + where().search).toBe(pathname + query));
  expect(where().state).toEqual(earlier);
});

it("says Back to results only when there are results, and otherwise names the page it opens", async () => {
  signIn();
  // An attribute opened from a bookmark: the directory, by its name, under the same filter.
  const bookmark = open("/devices/attributes/ea%3A7%3A5", scoped(), null, routes.attribute);
  expect((await screen.findByRole("link", { name: c.allAttributes })).getAttribute("href")).toBe("/devices/attributes" + scoped());
  expect(screen.queryByRole("link", { name: c.results })).toBeNull();
  bookmark.unmount();
  // Opened from results, the same link goes back to them, and takes their state along.
  open("/devices/attributes/ea%3A7%3A5", scoped(), { inventoryResults: { pathname: "/devices/1", search: scoped(), state: earlier } }, <>
    {routes.attribute}{routes.mac}
  </>);
  fireEvent.click(await screen.findByRole("link", { name: c.results }));
  await screen.findByRole("heading", { name: mac.hostname });
  expect(where().state).toEqual(earlier);
  expect(screen.getByRole("link", { name: c.results }).getAttribute("href")).toBe("/devices?q=Earlier&page=3");
});

it("comes back to a Mac's page on the Device history place and the apps' order it was left with (#1196)", async () => {
  signIn();
  const left = scoped({ appsOrder: "patch", historyPage: "2", historyPoint: "p1" });
  open("/devices/changes", scoped({ spanId: "span-p1" }), { inventoryResults: { pathname: "/devices/1", search: left, state: earlier } }, <>
    {routes.changes}{routes.mac}
  </>, paged);
  fireEvent.click(await screen.findByRole("link", { name: c.results }));
  await screen.findByRole("heading", { name: mac.hostname });
  expect([where().pathname + where().search, where().state]).toEqual(["/devices/1" + left, earlier]);
  await evidence();
  await onTheOlderState();
  expect((screen.getByRole("checkbox", { name: en.devices.detail.apps.orderByPatch }) as HTMLInputElement).checked).toBe(true);
});

it.each([
  { name: "the Devices list", path: "/devices", page: routes.list, ready: () => screen.findByRole("link", { name: mac.hostname }), link: null },
  { name: "Changes", path: "/devices/changes", page: routes.changes, ready: () => screen.findByRole("heading", { level: 1 }), link: null },
  { name: "a group", path: "/devices/groups/7/41", page: routes.group, ready: () => screen.findByRole("heading", { name: alpha.name }),
    link: [en.groupList.list, "/devices/groups" + scoped()] },
  { name: "a Mac", path: "/devices/1", page: routes.mac, ready: () => screen.findByRole("heading", { name: mac.hostname }),
    link: [en.devices.title, "/devices" + scoped()] },
  // Addressed as Installed Apps writes a record: the app filters stay behind, only the device filter crosses.
  { name: "an app record", path: "/devices/applications/editor", search: scoped({ q: "Editor" }), page: routes.record,
    ready: () => screen.findByRole("heading", { name: editor.name }), link: [en.applications.record.back, "/devices/applications" + scoped()] }
])("opened from a bookmark, $name offers no Back to results; a link of its own names the page it opens", async ({ path, search, page, ready, link }) => {
  signIn();
  open(path, search ?? scoped(), null, page);
  await ready();
  expect(screen.queryByRole("link", { name: c.results })).toBeNull();
  if (link) expect(screen.getByRole("link", { name: link[0] }).getAttribute("href")).toBe(link[1]);
});

it("names the way back from a Mac it could not read by where it goes", async () => {
  signIn();
  const missing = { "/devices/1": () => Promise.reject(new ApiError(404, "Not found")) };
  const fromResults = open("/devices/1", scoped(), earlier, routes.mac, missing);
  expect((await screen.findByRole("link", { name: c.results })).getAttribute("href")).toBe("/devices?q=Earlier&page=3");
  fromResults.unmount();
  open("/devices/1", scoped(), null, routes.mac, missing);
  expect((await screen.findByRole("link", { name: en.devices.detail.back })).getAttribute("href")).toBe("/devices" + scoped());
});

it("names the way back from an app record it could not read, opened from a bookmark, by where it goes", async () => {
  signIn();
  // Opened from results instead, it goes back to them: the row "an app record it could not read" above.
  open("/devices/applications/editor", scoped({ q: "Editor" }), null, routes.record, unread("/catalog"));
  await screen.findByText(en.applications.record.errorLoading);
  expect(screen.getByRole("link", { name: en.applications.record.back }).getAttribute("href")).toBe("/devices/applications" + scoped());
  expect(screen.queryByRole("link", { name: c.results })).toBeNull();
});

it("puts a group's way back beside its tabs, or in the list tab when the census opened it", async () => {
  signIn();
  const changes = open("/devices/groups/7/41", scoped(), fromChanges, routes.group);
  await screen.findByRole("heading", { name: alpha.name });
  expect(screen.getByRole("link", { name: c.results }).getAttribute("href")).toBe("/devices/changes?subjectId=23");
  expect(screen.getByRole("link", { name: en.groupList.list }).getAttribute("href")).toBe("/devices/groups" + scoped());
  changes.unmount();
  const census = { inventoryResults: { pathname: "/devices/groups", search: scoped({ q: "Alp" }), state: earlier } };
  open("/devices/groups/7/41", scoped(), census, routes.group);
  await screen.findByRole("heading", { name: alpha.name });
  expect(screen.queryByRole("link", { name: c.results })).toBeNull();
  fireEvent.click(screen.getByRole("link", { name: en.groupList.list }));
  await waitFor(() => expect(where().search).toBe(scoped({ q: "Alp" })));
  expect(where().state).toEqual(earlier);
});

it.each([
  { name: "a Mac", path: "/devices/1", page: routes.mac, ready: () => screen.findByRole("heading", { name: mac.hostname }), note: null },
  { name: "Group cost", path: "/devices/groups/cost", page: routes.group, ready: () => screen.findByText("cost page"), note: c.noGroupFilter }
])("shows the device filter on $name, and says what it does not filter", async ({ path, page, ready, note }) => {
  signIn();
  open(path, scoped(), null, page);
  await ready();
  expect(screen.getAllByText(en.scopeBar.title)).toHaveLength(1);
  if (note) expect(screen.getByText(note)).toBeTruthy();
});

it.each([
  { name: "a Mac's apps without app:read", path: "/devices/1", search: scoped(), page: routes.mac,
    permissions: [PERMISSIONS.DEVICE_READ], text: editor.name, ready: () => screen.findByRole("heading", { name: mac.hostname }) },
  { name: "an app's device count without device:read", path: "/devices/applications", search: scoped(), page: routes.installed,
    permissions: [PERMISSIONS.APP_READ], text: "10", ready: () => screen.findByRole("link", { name: editor.name }) }
])("prints $name as text, not a link the reader cannot follow", async ({ path, search, page, permissions, text, ready }) => {
  signIn(permissions);
  open(path, search, null, page);
  await ready();
  expect(screen.getByText(text).closest("a")).toBeNull();
});

it("opens an installed app's record with the app filters, not the page number", async () => {
  signIn();
  const search = scoped({ q: "Editor", severity: "high", hasKev: "true", page: "2" });
  open("/devices/applications", search, null, routes.installed);
  const record = await screen.findByRole("link", { name: editor.name });
  expect(record.getAttribute("href")).toBe("/devices/applications/editor" + scoped({ q: "Editor", severity: "high", hasKev: "true" }));
});
