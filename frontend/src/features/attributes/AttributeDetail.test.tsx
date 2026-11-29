// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { NavTree } from "@/components/layout/NavTree";
import { navigationItems } from "@/components/layout/navigation";
import { AttributeDetail } from "./AttributeDetail";

const group = "group:7:19";
const key = "ea:7:19", builtin = "field:hardware.model", w = en.attributeDetail;
const usual = { rows: [{ value: "Pilot", count: 1 }], total: 1, noValue: 0, notReported: 0, otherDevices: 0,
  otherValues: 0, distinctCount: 1, multiValued: false, unique: false };
function Location() {
  const { search } = useLocation();
  return <><output data-testid="url">{search}</output><Link to={"/devices/attributes/" + builtin + search}>Switch</Link></>;
}
function open(answer: (url: URL) => Response | Promise<Response>, attribute = key, query = "", chartable = true, facts = {}) {
  const fetch = vi.fn(async (path: string) => {
    const url = new URL(path, location.origin);
    if (url.pathname === "/api/attributes") return Response.json([key, builtin, "group:7:19"].map(id => ({ key: id, label: id, departed: id !== builtin,
      chartable, origin: id.startsWith("group:") ? "jamf_group" : id === key ? "jamf_extension_attribute" : "jamf_inventory" })));
    if (decodeURIComponent(url.pathname) === "/api/attributes/" + key) return Response.json({label: "Fixture",
      description: "<img src=x onerror=alert(1)>", dataType: "STRING", inputType: "pOpUp", popupChoices: ["A", "B"], enabled: false, ...facts});
    if (decodeURIComponent(url.pathname) === "/api/attributes/" + builtin) return Response.json({label: "Model", reason: "Hardware identity."});
    if (url.pathname === "/api/devices") return Response.json({ total: 1, corpusAsOf: null,
      items: [{ id: 4, hostname: "Test Mac", attributeValues: ["Pilot", "Beta"] }] });
    return answer(url);
  });
  vi.stubGlobal("fetch", fetch);
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/attributes/" + attribute + query]}>
    <Location /><Routes><Route path="/devices/attributes/:key" element={<AttributeDetail />} /></Routes>
  </MemoryRouter></LocaleProvider>);
  return () => fetch.mock.calls.map(([path]) => new URL(path, location.origin));
}
afterEach(() => { cleanup(); localStorage.removeItem("locale"); vi.unstubAllGlobals(); });

it.each([key, "group:7:19"])("intersects the full bookmarked scope and sends the same population to the chart, table and CSV", async selected => {
  const rules = ["site", "department"].map(field => ({ field, operator: "is", value: "A", key: "" }));
  const original = { match: "any", connectionId: 7, rules };
  const calls = open(url => url.pathname.endsWith(".csv") ? Response.json({ detail: "Export test" }, { status: 413 }) :
    Response.json(usual), selected, "?" + new URLSearchParams({ deviceScope: JSON.stringify(original), page: "2" }));
  await screen.findByText("Pilot, Beta");
  expect(screen.getByText(w.departed)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: w.pie }));
  expect(screen.getByRole("button", { name: w.bars })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Pilot (1)" }));
  const params = new URLSearchParams(screen.getByTestId("url").textContent!);
  const scope = params.get("deviceScope")!;
  expect(JSON.parse(scope)).toMatchObject({ match: "all", connectionId: 7, rules: [{ match: "any", rules },
    { field: "attribute", key: selected, operator: "is", value: "Pilot" }] });
  expect(params.has("page")).toBe(false);
  fireEvent.click(await screen.findByRole("button", { name: en.devices.exportCount(1) }));
  await screen.findByText("Export test");
  for (const suffix of ["/attributes", "/breakdown", "/devices", "/export.csv"]) {
    const last = calls().filter(url => url.pathname.endsWith(suffix)).at(-1)!;
    expect(last.searchParams.get("mdmConnectionId")).toBe(selected.startsWith("group:") && ["/devices", "/export.csv"].includes(suffix) ? "7" : null);
    expect(last.searchParams.get("deviceScope")).toBe(scope);
    expect(last.searchParams.get("withAttribute")).toBe(suffix === "/devices" ? selected : null);
  }
});

it("names overlapping, folded, missing and non-exact buckets without offering a misleading filter", async () => {
  const long = "x".repeat(256);
  open(() => Response.json({ ...usual, multiValued: true, otherValues: 3, otherDevices: 2, noValue: 1, notReported: 1,
    total: 5, unparsed: 1, rows: [{ value: long, count: 2 }, { from: 3, to: 8, count: 1 }, { value: 1, filterValue: null, count: 1 }] }));
  await screen.findByText(w.multi);
  for (const label of [long, w.unparsed, "1 (1)", w.range(3, 8), w.noValue, w.notReported, w.other(3)]) {
    expect(screen.getByText(text => text.startsWith(label) && text.endsWith(w.noExact))).toBeTruthy();
  }
  expect(screen.queryByRole("button", { name: w.pie })).toBeNull();
});
it("drills into unreported built-in values with the unknown predicate", async () => {
  open(() => Response.json({ ...usual, rows: [], notReported: 1 }), builtin);
  fireEvent.click(await screen.findByRole("button", { name: w.notReported + " (1)" }));
  const raw = new URLSearchParams(screen.getByTestId("url").textContent!).get("deviceScope")!;
  expect(JSON.parse(raw).rules[0]).toMatchObject({ field: "attribute", key: builtin, operator: "unknown" });
});
it.each([
  [() => Response.json({ ...usual, unique: true }), w.unique, true],
  [() => Response.json({ ...usual, total: 0, rows: [] }), w.empty, true],
  [() => Response.json({ detail: "Value charts are off for this extension attribute." }, { status: 403 }), w.off, true],
  [() => Response.json({ detail: "Unknown attribute" }, { status: 404 }), w.unavailable, false],
] as const)("handles the breakdown result %#", async (answer, message, table) => {
  const calls = open(answer);
  await screen.findByText(message);
  expect(!!screen.queryByRole("table")).toBe(table);
  expect(screen.queryByRole("button", { name: w.pie })).toBeNull();
  expect(calls().every(url => url.searchParams.has("deviceScope"))).toBe(true);
});
it("ignores a late response for the previously selected key", async () => {
  let finish!: (answer: Response) => void;
  const calls = open(url => decodeURIComponent(url.pathname).includes(key) ? new Promise(resolve => { finish = resolve; }) :
    Response.json({ ...usual, rows: [{ value: "Current", count: 1 }] }));
  await waitFor(() => expect(calls().some(url => url.pathname.endsWith("/breakdown"))).toBe(true));
  fireEvent.click(screen.getByText("Switch"));
  await screen.findByRole("button", { name: "Current (1)" });
  finish(Response.json(usual));
  await screen.findByText("Pilot, Beta");
  expect(screen.queryByRole("button", { name: "Pilot (1)" })).toBeNull();
});

it("keeps an opted-out definition table-only even if a server would return value buckets", async () => {
  const calls = open(() => Response.json(usual), key, "", false);
  await screen.findByText(w.off);
  await screen.findByText("Pilot, Beta");
  expect(calls().some(url => url.pathname.endsWith("/breakdown"))).toBe(false);
});
it("refuses an invalid URL scope before any data request", () => {
  const calls = open(() => Response.json(usual), key, "?deviceScope=invalid");
  expect(screen.getByRole("alert").textContent).toBe(en.scopeBar.invalid);
  expect(calls()).toHaveLength(0);
});
it("uses the database spelling for numeric predicates and never offers a seven-value pie", async () => {
  const rows = Array.from({ length: 7 }, (_, value) => ({ value, count: 1, filterValue: value.toFixed(1) }));
  open(() => Response.json({ ...usual, rows, total: 7 }), builtin);
  const bar = await screen.findByRole("button", { name: "1.0 (1)" });
  expect(screen.queryByRole("button", { name: w.pie })).toBeNull();
  fireEvent.click(bar);
  const raw = new URLSearchParams(screen.getByTestId("url").textContent!).get("deviceScope")!;
  expect(JSON.parse(raw).rules[0].value).toBe("1.0");
});

it("keeps Attributes active in the Devices navigation on a detail URL", () => {
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/attributes/" + key]}>
    <NavTree items={navigationItems} />
  </MemoryRouter></LocaleProvider>);
  expect(screen.getByRole("link", { name: en.nav.attributes }).getAttribute("aria-current")).toBe("page");
  expect(screen.getByRole("link", { name: en.nav.groups }).hasAttribute("aria-current")).toBe(false);
});

it("preserves adjacent wide integer bounds from the authenticated breakdown response", async () => {
  const rows = [
    {from: 9007199254740991, to: 9007199254740991, count: 1},
    {from: "9007199254740992", to: "9007199254740992", count: 1},
    {from: "9007199254740993", to: "9007199254740993", count: 1},
    {from: "9007199254740994", to: "9007199254740994", count: 1}
  ];
  open(() => Response.json({ ...usual, total: 4, distinctCount: 4, rows }));
  for (const row of rows) {
    const label = w.range(row.from, row.to) + " (1)";
    expect(await screen.findByText(label + " · " + w.noExact)).toBeTruthy();
    expect(screen.queryByRole("button", { name: label })).toBeNull();
  }
});

it("drills into an exact bucket when the colored bar is clicked", async () => {
  open(() => Response.json(usual));
  const button = await screen.findByRole("button", { name: "Pilot (1)" });
  const bar = button.closest("li")!.querySelector('[aria-hidden="true"]')!;
  fireEvent.click(bar);
  const scope = new URLSearchParams(screen.getByTestId("url").textContent!).get("deviceScope")!;
  expect(JSON.parse(scope).rules).toContainEqual({ field: "attribute", key, operator: "is", value: "Pilot" });
  expect(button.contains(bar)).toBe(true);
});

it("renders definition metadata as text with charts off", async () => {
  open(() => Response.json(usual), key, "", false);
  const text = await screen.findByText("<img src=x onerror=alert(1)>");
  expect(text.querySelector("img")).toBeNull();
  expect(screen.getByText("A, B")).toBeTruthy();
  expect(screen.getByText(en.scopeBar.no)).toBeTruthy();
});
it("shows the built-in field label and rule reason", async () => {
  open(() => Response.json(usual), builtin);
  expect(await screen.findByText("Hardware identity.")).toBeTruthy();
  expect(screen.getByText("Model")).toBeTruthy();
});

it("loads a group breakdown without requesting an attribute definition", async () => {
  const calls = open(url => url.pathname.endsWith("/breakdown") ? Response.json(usual) :
    Response.json({detail: "Unknown definition"}, {status: 404}), group);
  await screen.findByRole("region", {name: w.breakdown});
  expect(calls().some(url => decodeURIComponent(url.pathname) === "/api/attributes/" + group)).toBe(false);
  expect(screen.queryByRole("region", {name: w.definition})).toBeNull();
  expect(screen.queryByText(w.definitionFailed)).toBeNull();
});

it.each([
  ["en", "ldap", "DATE_TIME", "Directory mapping", "Date and time"],
  ["de", "LDAP", "date_time", "Verzeichniszuordnung", "Datum und Uhrzeit"],
  ["en", "__proto__", "constructor", "__proto__", "constructor"],
  ["de", "constructor", "__proto__", "constructor", "__proto__"],
])("renders Jamf metadata as usable text in %s (%s, %s)", async (locale, inputType, dataType, input, type) => {
  localStorage.setItem("locale", locale);
  open(() => Response.json(usual), key, "", true, {inputType, dataType, inventoryDisplayType: "toString"});
  expect(await screen.findByText(input)).toBeTruthy();
  expect(screen.getByText(type)).toBeTruthy();
  expect(screen.getByText("toString")).toBeTruthy();
  fireEvent.click(await screen.findByRole("button", {name: /Pilot \(1\)/}));
  expect(JSON.parse(new URLSearchParams(screen.getByTestId("url").textContent!).get("deviceScope")!).rules[0].value).toBe("Pilot");
});

it("reveals script text only on request and forgets it when permission is revoked", async () => {
  const { useAuthStore } = await import("@/features/auth/store");
  const { act } = await import("@testing-library/react");
  const user = {id: "a", email: "", displayName: "", roles: [], permissions: ["connection:write"],
    isBreakGlass: false, tenant: null, tenants: [], mfaEnrolmentRequired: false};
  const calls = open(url => Response.json(url.pathname.endsWith("/script") ? "<img onerror=fixture>" : usual), key, "", false, {inputType: "SCRIPT"});
  await screen.findByText(w.scriptPermission);
  act(() => useAuthStore.setState({user}));
  const button = await screen.findByRole("button", {name: w.showScript});
  expect(calls().some(url => url.pathname.endsWith("/script"))).toBe(false);
  fireEvent.click(button);
  expect((await screen.findByText("<img onerror=fixture>")).tagName).toBe("PRE");
  act(() => useAuthStore.setState({user: null}));
  await screen.findByText(w.scriptPermission);
  expect(screen.queryByText("<img onerror=fixture>")).toBeNull();
});
