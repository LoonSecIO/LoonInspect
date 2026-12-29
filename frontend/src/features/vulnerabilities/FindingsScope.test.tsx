// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { listCatalog, type CatalogQuery } from "@/features/catalog/api";
import { listApplications } from "@/features/devices/applicationsApi";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { de } from "@/i18n/de";
import { readFailure } from "./scope";
import { appliedScope } from "./coverage";
import { findingsCopy } from "./findingsCopy";
import { VulnerabilitiesPage } from "./VulnerabilitiesPage";

const { SCOPE, EMPTY } = vi.hoisted(() => ({
  SCOPE: JSON.stringify({ match: "all", rules: [{ field: "site", operator: "is", value: "HQ", key: "" }] }),
  EMPTY: JSON.stringify({ match: "all", rules: [] })
}));

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/catalog/api", () => ({ listCatalog: vi.fn() }));
// The by-app list has its own tests (`FindingsByApp.test.tsx`); here it reads no app.
vi.mock("@/features/devices/applicationsApi", () => ({ listApplications: vi.fn() }));
// The builder is the Catalog tab's and has its own tests; here it is the two moves it can make.
vi.mock("@/features/catalog/DeviceScopeBuilder", () => ({
  DeviceScopeBuilder: ({ value, onChange }: { value: string; onChange: (next: string) => void }) => (
    <div data-testid="builder" data-value={value}>
      <button type="button" onClick={() => onChange(SCOPE)}>apply</button>
      <button type="button" onClick={() => onChange(EMPTY)}>empty</button>
    </div>)
}));
afterEach(() => { cleanup(); useAuthStore.setState({ user: null }); vi.resetAllMocks(); localStorage.removeItem("locale"); });

const short = findingsCopy.en;
const copy = en.vulnerabilities;
const PAGE = "/posture/vulnerabilities/findings";
/** 301 installed builds and 271 with no verdict; inside the device filter, 12 and 4. */
function answer(query: CatalogQuery = {}) {
  const scoped = query.deviceScope !== undefined;
  return { items: [], total: query.vuln === "unknown_app" ? (scoped ? 4 : 271) : 0, page: 1, pageSize: query.pageSize ?? 10,
    corpusAsOf: "2026-12-01", corpusRelease: null, vulnJudged: true,
    summary: { entries: 301, installed: scoped ? 12 : 301, matched: 0, unmatched: 301 } };
}
function Address() { return <output data-testid="address">{useLocation().search}</output>; }
const address = () => new URLSearchParams(screen.getByTestId("address").textContent ?? "");
const asked = () => vi.mocked(listCatalog).mock.calls.map(([query]) => query ?? {});

function open(permissions: string[], at = PAGE, lists: (query: CatalogQuery) => unknown = answer) {
  useAuthStore.setState({ user: { id: "u", displayName: "A", email: "a@example.test", permissions, roles: [],
    tenant: null, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false } });
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => lists(query) as ReturnType<typeof answer>);
  vi.mocked(listApplications).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 10, corpusAsOf: "2026-12-01", corpusRelease: null });
  vi.mocked(apiRequest).mockImplementation(async path => (String(path).startsWith("/posture")
    ? { items: [{ key: "vuln.findings_open", value: 134, capturedAt: "2026-12-03T15:00:00Z", fullSweepRunId: null }] }
    : { available: false, providers: [], reason: null }));
  render(<LocaleProvider><MemoryRouter initialEntries={[at]}><Routes>
    <Route path={PAGE} element={<><VulnerabilitiesPage /><Address /></>} />
  </Routes></MemoryRouter></LocaleProvider>);
}

it("sends a device filter that narrows, and no empty one", () => {
  const read = (value?: string) => appliedScope(new URLSearchParams(value === undefined ? {} : { deviceScope: value }));
  expect(read()).toBeUndefined();
  expect(read(EMPTY)).toBeUndefined();
  expect(read(SCOPE)).toBe(SCOPE);
  // Smart group style includes managed Macs with no rule written, and one connection is a narrowing.
  const smart = JSON.stringify({ match: "all", rules: [], mode: "smart_group" });
  expect(read(smart)).toBe(smart);
  const connection = JSON.stringify({ match: "all", rules: [], connectionId: 3 });
  expect(read(connection)).toBe(connection);
  // Unreadable text is sent for the server to refuse. Dropping it would list every Mac.
  expect(read("{not json")).toBe("{not json");
});

it("says how many installed builds the corpus checked before any list, and lists the rest on request", async () => {
  open([]);
  const line = await screen.findByText(short.coverage("30", "301", false));
  expect(screen.getByText(short.coverageOutside(271, "271"), { exact: false })).toBeTruthy();
  const box = screen.getByRole("textbox", { name: copy.searchPlaceholder });
  expect(line.compareDocumentPosition(box) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  // One read gives both figures, and it is not repeated for a search or a chip.
  expect(asked().filter(query => query.vuln === "unknown_app" && query.pageSize === 1)).toHaveLength(1);

  fireEvent.click(screen.getByRole("button", { name: short.coverageShow }));
  await waitFor(() => expect(address().get("vuln")).toBe("unknown_app"));
  expect(screen.getByRole("button", { name: copy.stateUnknownApp, pressed: true })).toBeTruthy();
  expect(screen.queryByRole("button", { name: short.coverageShow })).toBeNull();
  expect(asked().filter(query => query.vuln === "unknown_app" && query.pageSize === 1)).toHaveLength(1);
});

it("says so in German", async () => {
  localStorage.setItem("locale", "de");
  open([]);
  expect(await screen.findByText(findingsCopy.de.coverage("30", "301", false))).toBeTruthy();
  expect(screen.getByText(findingsCopy.de.coverageOutside(271, "271"), { exact: false })).toBeTruthy();
});

it("says the count could not be read and still draws the lists", async () => {
  open([], PAGE, query => {
    if (query.vuln === "unknown_app" && query.pageSize === 1) throw new Error("no answer");
    return answer(query);
  });
  expect(await screen.findByText(short.coverageFailed)).toBeTruthy();
  expect(await screen.findByText(short.appsNone)).toBeTruthy();
  expect(screen.getByRole("heading", { name: copy.longestExposed })).toBeTruthy();
});

it("reads every list inside the device filter, keeps it through a filter chip, and clears it", async () => {
  open(["device:read", "audit:read"]);
  await screen.findByText(short.coverage("30", "301", false));
  expect(screen.queryByTestId("builder")).toBeNull();
  const toggle = screen.getByRole("button", { name: short.macsAll, expanded: false });
  fireEvent.click(toggle);
  // An empty scope from the builder is no filter, and writes nothing to the address.
  fireEvent.click(screen.getByRole("button", { name: "empty" }));
  expect(address().has("deviceScope")).toBe(false);

  vi.mocked(listCatalog).mockClear();
  fireEvent.click(screen.getByRole("button", { name: "apply" }));
  expect(await screen.findByText(short.coverage("8", "12", true))).toBeTruthy();
  expect(address().get("deviceScope")).toBe(SCOPE);
  await waitFor(() => expect(asked().map(query => `${query.vuln}/${query.order ?? ""}`).sort())
    .toEqual(["findings/age", "findings/exposure", "patchable/payoff", "unknown_app/"]));
  expect(asked().every(query => query.deviceScope === SCOPE)).toBe(true);
  expect(screen.getByRole("button", { name: short.macsFiltered, expanded: true })).toBeTruthy();
  // The nightly figures are the whole fleet's, and say so beside a filter that is not.
  expect(await screen.findByText(`${short.numbersUnits} ${short.numbersUnscoped}`)).toBeTruthy();

  vi.mocked(listCatalog).mockClear();
  fireEvent.click(screen.getByRole("button", { name: copy.filterCritical }));
  await waitFor(() => expect(asked().some(query => query.band === "critical")).toBe(true));
  expect(asked().every(query => query.deviceScope === SCOPE)).toBe(true);
  expect(address().get("deviceScope")).toBe(SCOPE);
  expect(address().get("band")).toBe("critical");

  fireEvent.click(screen.getByRole("button", { name: short.macsClear }));
  expect(await screen.findByText(short.coverage("30", "301", false))).toBeTruthy();
  expect(address().has("deviceScope")).toBe(false);
  expect(address().get("band")).toBe("critical");
  expect(screen.getByText(short.numbersUnits)).toBeTruthy();
});

it("offers no builder without device:read, and still shows and clears a filter that arrived in the address", async () => {
  open([]);
  await screen.findByText(short.coverage("30", "301", false));
  expect(screen.queryByRole("heading", { name: short.macs })).toBeNull();
  cleanup();

  open([], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`);
  expect(await screen.findByText(short.coverage("8", "12", true))).toBeTruthy();
  expect(screen.getByText(short.macsFiltered)).toBeTruthy();
  expect(screen.queryByRole("button", { name: short.macsFiltered })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: short.macsClear }));
  expect(await screen.findByText(short.coverage("30", "301", false))).toBeTruthy();
  expect(screen.queryByRole("heading", { name: short.macs })).toBeNull();
});

const invalid = "The device filter is invalid. Check each condition or clear the filter and try again.";
const unavailableJamf = "Select a Jamf connection in this organization for the department or building.";
const refused = (query: CatalogQuery) => {
  if (query.deviceScope !== undefined) throw new ApiError(422, invalid);
  return answer(query);
};

it.each(["en", "de"] as const)("recovers from a refused bookmark without losing the other filters (%s)", async locale => {
  localStorage.setItem("locale", locale);
  const words = findingsCopy[locale];
  open(["device:read"], `${PAGE}?vuln=kev&group=build&deviceScope=%7B%22match`, refused);
  expect((await screen.findByRole("alert")).textContent).toBe(invalid);
  expect(screen.getAllByText(invalid)).toHaveLength(1);
  expect(asked().every(query => query.deviceScope === '{"match')).toBe(true);
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: words.macsClear }));
  expect(document.activeElement).toBe(screen.getByRole("region", { name: words.current }));
  expect(Object.fromEntries(address())).toEqual({ vuln: "kev", group: "build" });
  expect(await screen.findByText(words.coverage("30", "301", false))).toBeTruthy();
  expect(screen.queryByText(invalid)).toBeNull();
});

it.each(["en", "de"] as const)("shows one refusal for five reads and keeps the search and focus on recovery (%s)", async locale => {
  localStorage.setItem("locale", locale);
  const words = findingsCopy[locale];
  const labels = (locale === "de" ? de : en).vulnerabilities;
  open(["device:read"], `${PAGE}?vuln=kev`, refused);
  const box = await screen.findByRole("textbox", { name: labels.searchPlaceholder });
  vi.mocked(listApplications).mockImplementation(async (query) => {
    if (query?.deviceScope) throw new ApiError(422, invalid);
    return { items: [], total: 0, page: 1, pageSize: 10, corpusAsOf: "2026-12-01", corpusRelease: null };
  });
  fireEvent.click(screen.getByRole("button", { name: words.macsAll }));
  fireEvent.click(screen.getByRole("button", { name: "apply" }));
  await waitFor(() => expect(asked().filter(q => q.deviceScope === SCOPE)).toHaveLength(4));
  await waitFor(() => expect(vi.mocked(listApplications).mock.lastCall?.[0]?.deviceScope).toBe(SCOPE));
  expect(screen.getAllByText(invalid)).toHaveLength(1);
  expect(document.body.textContent).not.toMatch(/reload|seite neu/i);
  expect(screen.getByRole("textbox", { name: labels.searchPlaceholder })).toBe(box);
  fireEvent.click(screen.getByRole("button", { name: words.macsClear }));
  expect(document.activeElement).toBe(screen.getByRole("button", { name: words.macsAll }));
  expect(Object.fromEntries(address())).toEqual({ vuln: "kev" });
  expect(await screen.findByText(words.appsNoRows)).toBeTruthy();
  expect(screen.queryByText(invalid)).toBeNull();
});

it("treats only the scoped Jamf unit refusal as a filter error", () => {
  const error = new ApiError(422, unavailableJamf);
  expect(readFailure(error, SCOPE)).toEqual({ refused: unavailableJamf });
  expect(readFailure(error, undefined)).toBe("failed");
  expect(readFailure(new ApiError(422, "The Jamf connection name is too long."), SCOPE)).toBe("failed");
});

it.each(["department", "building"])("keeps a bookmarked %s filter until the reader clears its unavailable Jamf connection", async field => {
  const scope = JSON.stringify({ match: "all", rules: [{ field, operator: "is", value: "7", unitConnectionId: 42 }] });
  open(["device:read"], `${PAGE}?vuln=kev&deviceScope=${encodeURIComponent(scope)}`, query => {
    if (query.deviceScope) throw new ApiError(422, unavailableJamf);
    return answer(query);
  });
  expect((await screen.findByRole("alert")).textContent).toBe(unavailableJamf);
  expect(asked().every(query => query.deviceScope === scope)).toBe(true);
  expect(address().get("deviceScope")).toBe(scope);
  fireEvent.click(screen.getByRole("button", { name: short.macsClear }));
  expect(await screen.findByText(short.coverage("30", "301", false))).toBeTruthy();
  expect(Object.fromEntries(address())).toEqual({ vuln: "kev" });
  expect(screen.queryByText(unavailableJamf)).toBeNull();
});

it("names a refused deviceScope field even where the server sends no sentence", async () => {
  const validation = (field: string) => new ApiError(422, "String should have at most 12000 characters", { detail: [{ loc: ["query", field] }] });
  expect(readFailure(validation("q"), SCOPE)).toBe("failed");
  expect(readFailure(new ApiError(422, null), SCOPE)).toEqual({ refused: null });
  expect(readFailure(new ApiError(422, invalid), undefined)).toBe("failed");
  expect(readFailure(new ApiError(503, "Maintenance"), SCOPE)).toBe("failed");
  open(["device:read"], `${PAGE}?deviceScope=${"a".repeat(12001)}`, () => { throw validation("deviceScope"); });
  expect((await screen.findByRole("alert")).textContent).toBe(short.refused);
  expect(screen.getByRole("button", { name: short.macsClear })).toBeTruthy();
});

it.each([
  [422, unavailableJamf],
  [408, "The regex device filter exceeded the database time limit. Simplify the expression or select a narrower Jamf connection and retry."],
  [503, "The database is still preparing other regex filters. Try again in a few seconds."],
] as const)("shows a %s refused only on By app without hiding another band's error", async (status, reason) => {
  open(["device:read"], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`, query => {
    if (query.order === "age") throw new Error("unrelated");
    return answer(query);
  });
  vi.mocked(listApplications).mockRejectedValue(new ApiError(status, reason));
  expect((await screen.findByRole("alert")).textContent).toBe(reason);
  expect(screen.getByText(copy.longestExposedFailed)).toBeTruthy();
  expect(screen.queryByText(short.appsFailed)).toBeNull();
});

const preparing = "The database is still preparing other regex filters. Try again in a few seconds.";
const timeout = "The regex device filter exceeded the database time limit. Simplify the expression.";

it.each(["en", "de"] as const)("retries a 503 before the first result without widening the bookmark (%s)", async locale => {
  localStorage.setItem("locale", locale);
  const words = findingsCopy[locale];
  let busy = true;
  open([], `${PAGE}?vuln=kev&group=build&deviceScope=${encodeURIComponent(SCOPE)}`, query => {
    if (busy) throw new ApiError(503, preparing);
    return answer(query);
  });
  expect((await screen.findByRole("alert")).textContent).toBe(preparing);
  expect(screen.queryByRole("textbox")).toBeNull();
  busy = false;
  fireEvent.click(screen.getByRole("button", { name: words.refreshFiltered }));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole("region", { name: words.current }));
  expect(await screen.findByText(words.coverage("8", "12", true))).toBeTruthy();
  expect(Object.fromEntries(address())).toEqual({ vuln: "kev", group: "build", deviceScope: SCOPE });
  expect(asked().every(query => query.deviceScope === SCOPE)).toBe(true);
});

it("reapplies unchanged JSON to retry all five reads and preserve the search and filter", async () => {
  let busy = true;
  open(["device:read"], PAGE, query => {
    if (query.deviceScope && busy) throw new ApiError(503, preparing);
    return answer(query);
  });
  const search = await screen.findByRole("textbox", { name: copy.searchPlaceholder });
  fireEvent.change(search, { target: { value: "editor" } });
  fireEvent.click(screen.getByRole("button", { name: short.macsAll }));
  vi.mocked(listApplications).mockRejectedValueOnce(new ApiError(503, preparing));
  fireEvent.click(screen.getByRole("button", { name: "apply" }));
  await waitFor(() => expect(vi.mocked(listApplications).mock.lastCall?.[0]?.deviceScope).toBe(SCOPE));
  await waitFor(() => expect(asked().filter(query => query.deviceScope)).toHaveLength(4));
  expect(screen.getAllByText(preparing)).toHaveLength(1);
  busy = false;
  vi.mocked(listCatalog).mockClear();
  vi.mocked(listApplications).mockClear();
  fireEvent.click(screen.getByRole("button", { name: "apply" }));
  expect(screen.queryByText(preparing)).toBeNull();
  expect(await screen.findByText(short.coverage("8", "12", true))).toBeTruthy();
  expect(await screen.findByText(short.appsNoMatch)).toBeTruthy();
  await waitFor(() => expect(asked()).toHaveLength(4));
  expect(asked().every(query => query.deviceScope === SCOPE)).toBe(true);
  expect(vi.mocked(listApplications).mock.lastCall?.[0]).toMatchObject({ deviceScope: SCOPE, q: "editor" });
  expect(address().get("deviceScope")).toBe(SCOPE);
  expect(screen.getByRole("textbox", { name: copy.searchPlaceholder })).toBe(search);
});

it("keeps a coverage-only 503 on the count while lists succeed, then refreshes it in scope", async () => {
  let busy = true;
  open([], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`, query => {
    if (busy && query.vuln === "unknown_app" && query.pageSize === 1) throw new ApiError(503, preparing);
    return answer(query);
  });
  await screen.findByText(short.appsNone);
  expect(screen.getByText(preparing).closest('[role="status"]')?.textContent).toContain(short.coverageUnavailable);
  expect(screen.queryByRole("alert")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: copy.filterCritical }));
  await screen.findByText(short.appsNoRows);
  expect(screen.queryByRole("alert")).toBeNull();
  busy = false;
  fireEvent.click(screen.getByRole("button", { name: short.refreshFiltered }));
  expect(await screen.findByText(short.coverage("8", "12", true))).toBeTruthy();
  expect(screen.queryByText(preparing)).toBeNull();
  expect(address().get("band")).toBe("critical");
  expect(asked().every(query => query.deviceScope === SCOPE)).toBe(true);
});

it("keeps By app's own 408 advice visible alongside another list's 503", async () => {
  open([], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`, query => {
    if (query.order === "age") throw new ApiError(503, preparing);
    return answer(query);
  });
  vi.mocked(listApplications).mockRejectedValueOnce(new ApiError(408, timeout));
  expect((await screen.findByText(timeout)).closest("td")?.getAttribute("role")).toBe("alert");
  expect(screen.getByText(preparing).getAttribute("role")).toBe("alert");
  fireEvent.click(screen.getByRole("button", { name: short.refreshFiltered }));
  expect(await screen.findByText(short.appsNone)).toBeTruthy();
  expect(screen.queryByText(timeout)).toBeNull();
  expect(screen.getByText(preparing)).toBeTruthy();
});

it("shows By app's refusal in its own row even when coverage has the same 503", async () => {
  open(["device:read"], `${PAGE}?deviceScope=${encodeURIComponent(SCOPE)}`, query => {
    if (query.vuln === "unknown_app" && query.pageSize === 1) throw new ApiError(503, preparing);
    return answer(query);
  });
  vi.mocked(listApplications).mockRejectedValue(new ApiError(503, preparing));
  await screen.findByText(short.coverageUnavailable);
  const refusedRow = async () => {
    const alert = await screen.findByRole("alert");
    expect(alert.closest("td")).toBeTruthy();
    expect(alert.textContent).toBe(preparing);
    expect(screen.queryByText(short.appsNone)).toBeNull();
  };
  await refusedRow();
  fireEvent.click(screen.getByRole("button", { name: copy.filterCritical }));
  await refusedRow();
  expect(asked().filter(query => query.vuln === "unknown_app" && query.pageSize === 1)).toHaveLength(1);
});
