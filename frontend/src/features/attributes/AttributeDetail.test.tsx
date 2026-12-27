// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { NavTree } from "@/components/layout/NavTree";
import { navigationItems } from "@/components/layout/navigation";
import { ExplainMenuProvider } from "@/features/explain/ExplainMenu";
import { AttributeDetail } from "./AttributeDetail";

const ask = vi.fn();
const group = "group:7:19";
const key = "ea:7:19", builtin = "field:hardware.model", w = en.attributeDetail;
const usual = { rows: [{ value: "Pilot", count: 1 }], total: 1, noValue: 0, notReported: 0, otherDevices: 0,
  otherValues: 0, distinctCount: 1, multiValued: false, unique: false };
function Location() {
  const { search } = useLocation();
  return <><output data-testid="url">{search}</output><Link to={"/devices/attributes/" + builtin + search}>Switch</Link></>;
}
function open(answer: (url: URL) => Response | Promise<Response>, attribute = key, query = "", chartable = true, facts = {}, history?: (url: URL) => Response | Promise<Response>) {
  const fetch = vi.fn(async (path: string) => {
    const url = new URL(path, location.origin);
    if (url.pathname === "/api/attributes") return Response.json(Array.from(new Set([key, builtin, "group:7:19", attribute])).map(id => ({ key: id, label: id, departed: id !== builtin,
      chartable, origin: id.startsWith("group:") ? "jamf_group" : id === key ? "jamf_extension_attribute" : "jamf_inventory" })));
    if (url.pathname.endsWith("/history")) return history?.(url) ?? Response.json({ since: null, reason: "no_changes_recorded", values: [], days: [] });
    if (decodeURIComponent(url.pathname) === "/api/attributes/" + key) return Response.json({label: "Fixture",
      description: "<img src=x onerror=alert(1)>", dataType: "STRING", inputType: "pOpUp", popupChoices: ["A", "B"], enabled: false, ...facts});
    if (decodeURIComponent(url.pathname) === "/api/attributes/" + builtin) return Response.json({label: "Model", reason: "Hardware identity."});
    if (url.pathname === "/api/devices") return Response.json({ total: 1, corpusAsOf: null,
      items: [{ id: 4, mdmConnectionId: 7, hostname: "Test Mac", attributeValues: ["Pilot", "Beta"] },
        { id: 8, mdmConnectionId: 8, hostname: "Other connection", attributeValues: null }] });
    return answer(url);
  });
  vi.stubGlobal("fetch", fetch);
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/attributes/" + attribute + query]}>
    <Location /><Routes><Route path="/devices/attributes/:key" element={<ExplainMenuProvider aiAvailable onExplain={ask}><AttributeDetail /></ExplainMenuProvider>} /></Routes>
  </MemoryRouter></LocaleProvider>);
  return () => fetch.mock.calls.map(([path]) => new URL(path, location.origin));
}
afterEach(() => { cleanup(); localStorage.removeItem("locale"); vi.unstubAllGlobals(); });

it.each([key, "group:7:19"])("intersects the full bookmarked scope and sends the same population to the chart, table and CSV", async selected => {
  const rules = ["site", "department"].map(field => ({ field, operator: "is", value: "A", key: "" }));
  const original = { match: "any", connectionId: 7, rules };
  const calls = open(url => url.pathname.endsWith(".csv") ? Response.json({ detail: "Export test" }, { status: 413 }) :
    Response.json(usual), selected, "?" + new URLSearchParams({ deviceScope: JSON.stringify(original), page: "2" }));
  const value = await screen.findByText("Pilot, Beta");
  fireEvent.click(value.closest("td")!.querySelector("[data-explain-ask]")!);
  expect(ask.mock.lastCall?.[0]).toEqual({ kind: selected === key ? "attribute_value" : "group_membership",
    subject: { deviceId: 4, key: selected }, deviceScope: JSON.stringify(original) });
  expect(screen.getByText("Other connection").closest("tr")!.querySelector("[data-explain-ask]")).toBeNull();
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
it.each([builtin, "field:user_and_location.departmentId", "field:user_and_location.buildingId"])(
  "drills into unreported %s across all servers", async attribute => {
  open(() => Response.json({ ...usual, rows: [], notReported: 1 }), attribute);
  fireEvent.click(await screen.findByRole("button", { name: w.notReported + " (1)" }));
  const raw = new URLSearchParams(screen.getByTestId("url").textContent!).get("deviceScope")!;
  expect(JSON.parse(raw).connectionId).toBeUndefined();
  expect(JSON.parse(raw).rules[0]).toMatchObject({ field: "attribute", key: attribute, operator: "unknown" });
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
  expect(calls().some(url => url.pathname.endsWith("/history"))).toBe(false);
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

const hw = en.attributeHistory;
const scope = JSON.stringify({ connectionId: 7, rules: [{ field: "site", value: "North" }] });
const day = { day: "2026-11-01", total: 3, counts: [2, 1], other: 1, noValue: 0, notReported: 1 };
const history = { since: "2026-09-15", reason: null, values: ["Beta", "Pilot"], days: [day] };
function openHistory(answer: (url: URL) => Response | Promise<Response>, attribute = key) {
  return open(() => Response.json({ ...usual, total: 3, distinctCount: 2, rows: [
    { value: "Pilot", count: 2 }, { value: "Beta", count: 1 },
  ] }), attribute, "?" + new URLSearchParams({ deviceScope: scope }), true, {}, answer);
}

it.each([key, "group:7:19"])("renders scoped UTC days and opens the exact Changes bookmark for %s", async attribute => {
  const requests = openHistory(() => Response.json(history), attribute);
  await screen.findByText((attribute.startsWith("group:") ? hw.groupCoverage : hw.coverage)(history.since));
  const region = screen.getByRole("region", { name: hw.title });
  const beta = within(region).getByText("Beta", { selector: "li" }).querySelector("span")!;
  const current = screen.getByRole("button", { name: "Beta (1)" }).querySelector('[aria-hidden]') as HTMLElement;
  expect(beta.style.background).toBe(current.style.background);
  fireEvent.click(within(region).getByText(hw.table, { selector: "summary" }));
  const table = within(region).getByRole("table", { name: hw.table });
  expect(within(table).getAllByRole("columnheader").map(cell => cell.textContent)).toEqual([
    hw.day, hw.devices, "Beta", "Pilot", hw.other, en.attributeDetail.noValue, en.attributeDetail.notReported,
  ]);
  expect(within(table).getAllByRole("cell").map(cell => cell.textContent)).toEqual(["3", "2", "1", "1", "0", "1"]);
  expect(within(table).getByRole("rowheader", { name: day.day })).toBeTruthy();
  const bar = within(region).getByRole("link", { name: hw.changes(day.day) });
  const date = within(table).getByRole("link", { name: day.day });
  expect(date.getAttribute("href")).toBe(bar.getAttribute("href"));
  const target = new URL(bar.getAttribute("href")!, location.origin);
  expect(target.pathname).toBe("/devices/changes");
  expect(Object.fromEntries(target.searchParams)).toEqual({ attributeKey: attribute, deviceScope: scope,
    since: "2026-11-01T00:00:00Z", until: "2026-11-02T00:00:00.000Z" });
  const route = requests().find(url => url.pathname.endsWith("/history"))!;
  expect(decodeURIComponent(route.pathname)).toBe("/api/attributes/" + attribute + "/history");
  expect(Object.fromEntries(route.searchParams)).toEqual({ deviceScope: scope, days: "30" });
  fireEvent.click(bar.firstElementChild!);
  expect(screen.getByTestId("url").textContent).toBe(target.search);
});

it("switches all three periods without broadening the URL scope or accepting a stale answer", async () => {
  let finish!: (value: Response) => void;
  const requests = openHistory(url => url.searchParams.get("days") === "90" ? new Promise(resolve => { finish = resolve; }) : Response.json(history));
  await screen.findByText(hw.coverage(history.since));
  const select = screen.getByLabelText(hw.period);
  fireEvent.change(select, { target: { value: "90" } });
  await waitFor(() => expect(finish).toBeDefined());
  expect(screen.queryByText(hw.coverage(history.since))).toBeNull();
  fireEvent.change(select, { target: { value: "365" } });
  await screen.findByText(hw.coverage(history.since));
  finish(Response.json({ ...history, since: "2000-01-01" }));
  await screen.findByText("Pilot, Beta");
  expect(screen.queryByText(hw.coverage("2000-01-01"))).toBeNull();
  expect(requests().filter(url => url.pathname.endsWith("/history")).map(url => url.searchParams.get("days"))).toEqual(["30","90","365"]);
  const address = new URLSearchParams(screen.getByTestId("url").textContent!);
  expect(Object.fromEntries(address)).toEqual({ deviceScope: scope, historyDays: "365" });
});
it.each(["not_chartable", "not_tracked", "muted", "too_many_values", "no_changes_recorded"] as const)(
  "explains %s and keeps any available daily rows", async reason => {
    const days = reason === "too_many_values" || reason === "no_changes_recorded" ? [day] : [];
    openHistory(() => Response.json({ ...history, reason, days }));
    expect(await screen.findByText(hw[reason])).toBeTruthy();
    const settings = screen.queryByRole("link", { name: en.nav.changeTracking });
    if (reason === "not_tracked" || reason === "muted") expect(settings?.getAttribute("href")).toBe("/settings/change-tracking");
    else expect(settings).toBeNull();
    expect(!!screen.queryByText(hw.table, { selector: "summary" })).toBe(!!days.length);
  });
it.each([[403, "Value charts are off for this extension attribute.", en.attributeDetail.off],
  [404, "Unknown attribute", en.attributeDetail.unavailable], [500, "error", hw.failed]] as const)(
  "handles a history refusal (%i) after a successful breakdown", async (status, detail, message) => {
    openHistory(() => Response.json({ detail }, { status }));
    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(screen.queryByText(hw.table, { selector: "summary" })).toBeNull();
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

it("keeps the keyboard's place across a bucket press: on the selection while the answer loads, then on that bucket (#1163)", async () => {
  open(() => Response.json(usual));
  const bucket = await screen.findByRole("button", { name: "Pilot (1)" });
  fireEvent.click(bucket); // Pressed without taking the focus, as Safari presses with the mouse: nothing moves.
  expect(document.activeElement).toBe(document.body);
  const pressed = await screen.findByRole("button", { name: "Pilot (1)" });
  pressed.focus();
  fireEvent.click(pressed);
  const box = document.activeElement as HTMLElement;
  expect([pressed.isConnected, box.getAttribute("tabindex"), box.contains(screen.getByRole("heading", { level: 1 }))]).toEqual([false, "-1", true]);
  const again = await screen.findByRole("button", { name: "Pilot (1)" });
  await waitFor(() => expect(document.activeElement).toBe(again));
  expect(box.hasAttribute("tabindex")).toBe(false); // Focusable only while it held the focus: a pointer press inside lands as before.
});

it("keeps the keyboard's place when a bucket is pressed as its chart lands, before the chart's effects have run (#1163)", async () => {
  open(() => Response.json(usual));
  fireEvent.click(await screen.findByRole("button", { name: "Pilot (1)" })); // A pointer press: nothing is parked.
  // React commits the new chart and yields to the browser before it runs the effects; input can land
  // in between. An observer's callback runs there: after the commit's task, before the next one.
  const seen = await new Promise<unknown[]>(resolve => {
    const landed = new MutationObserver(() => {
      const pressed = screen.queryByRole("button", { name: "Pilot (1)" });
      if (!pressed) return;
      landed.disconnect();
      pressed.focus();
      fireEvent.click(pressed);
      const box = document.activeElement as HTMLElement;
      resolve([pressed.isConnected, box.getAttribute("tabindex"), box.contains(screen.getByRole("heading", { level: 1 }))]);
    });
    landed.observe(document.body, { childList: true, subtree: true });
  });
  expect(seen).toEqual([false, "-1", true]);
  const again = await screen.findByRole("button", { name: "Pilot (1)" });
  await waitFor(() => expect(document.activeElement).toBe(again));
});

const berlin = { id: 23, name: "Berlin", provider: "jamf" };
const london = { id: 8, name: "London", provider: "jamf" };
const preview = { id: 10, name: "Preview", provider: "addigy" };
const units = { ...usual, rows: [{ value: "7", count: 1 }], notReported: 1, total: 2 };
const currentScope = () => JSON.parse(new URLSearchParams(screen.getByTestId("url").textContent!).get("deviceScope")!);

it.each(["departmentId", "buildingId"])("uses the only Jamf server for a %s bucket without asking", async field => {
  const unit = "field:user_and_location." + field;
  const rules = ["North", "South"].map(value => ({ field: "site", key: "", operator: "is", value }));
  const original = { match: "any", rules };
  open(url => Response.json(url.pathname.endsWith("/scope-options") ? { connections: [preview, berlin] } : units),
    unit, "?" + new URLSearchParams({ deviceScope: JSON.stringify(original) }));
  const bucket = await screen.findByRole("button", { name: "7 (1)" });
  expect(screen.queryByText(/combine IDs/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Use connection" })).toBeNull();
  expect(currentScope()).toEqual(original);
  fireEvent.click(bucket);
  expect(currentScope()).toEqual({ connectionId: 23, match: "all", rules: [
    original, { field: "attribute", key: unit, operator: "is", value: "7" }
  ] });
});

it.each(["departmentId", "buildingId"])("requires a named Jamf connection to narrow the %s chart to an ID", async field => {
  const unit = "field:user_and_location." + field;
  const requests = open(url => Response.json(url.pathname.endsWith("/scope-options") ? { connections: [berlin, london, preview] } : units), unit);
  const input = await screen.findByRole("combobox", { name: "Jamf connection" });
  expect(within(input).getByText("Berlin · #23")).toBeTruthy();
  expect(within(input).getByText("London · #8")).toBeTruthy();
  expect(within(input).queryByText(/Preview/)).toBeNull();
  expect(screen.getByText(/counts combine IDs across/)).toBeTruthy();
  await screen.findByText(/7 \(1\)/);
  expect(screen.queryByRole("button", { name: /7 \(1\)/ })).toBeNull();
  fireEvent.change(input, { target: { value: "999" } });
  expect((screen.getByRole("button", { name: "Use connection" }) as HTMLButtonElement).disabled).toBe(true);
  expect(currentScope().connectionId).toBeUndefined();
  fireEvent.change(input, { target: { value: "23" } });
  fireEvent.click(screen.getByRole("button", { name: "Use connection" }));
  fireEvent.click(await screen.findByRole("button", { name: /7 \(1\)/ }));
  await waitFor(() => {
    const url = requests().filter(url => url.pathname === "/api/devices").at(-1);
    const current = JSON.parse(url!.searchParams.get("deviceScope")!);
    expect(current.connectionId).toBe(23);
    expect(current.rules).toEqual([expect.objectContaining({ field: "attribute", key: unit, value: "7" })]);
  });
});

it("explains the combined counts in German when multiple Jamf servers share IDs", async () => {
  localStorage.setItem("locale", "de");
  open(url => Response.json(url.pathname.endsWith("/scope-options") ? { connections: [berlin, london] } : units),
    "field:user_and_location.departmentId");
  await screen.findByRole("combobox", { name: "Jamf-Verbindung" });
  expect(screen.getByText(/fasst gleiche IDs mehrerer Jamf-Server zusammen/)).toBeTruthy();
});

it.each([
  ["an older server", [{ id: 23, name: "Berlin" }]],
  ["only Addigy", [preview]],
  ["a single Jamf server", [berlin]],
  ["two Jamf servers", [berlin, london]]
] as const)("leaves Not reported unqualified on %s", async (_, connections) => {
  const unit = "field:user_and_location.buildingId";
  open(url => Response.json(url.pathname.endsWith("/scope-options") ? { connections } : units), unit);
  if (!connections.some(c => "provider" in c && c.provider === "jamf")) {
    await screen.findByRole("alert");
    expect(screen.queryByRole("button", { name: "7 (1)" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Jamf connection" })).toBeNull();
  } else if (connections.length === 1) await screen.findByRole("button", { name: "7 (1)" });
  else await screen.findByRole("combobox", { name: "Jamf connection" });
  fireEvent.click(await screen.findByRole("button", { name: w.notReported + " (1)" }));
  expect(currentScope().connectionId).toBeUndefined();
  expect(currentScope().rules).toEqual([{ field: "attribute", key: unit, operator: "unknown", value: "" }]);
});

it("retries a failed connection read without changing the chart's filter", async () => {
  let attempts = 0;
  open(url => {
    if (!url.pathname.endsWith("/scope-options")) return Response.json(units);
    return ++attempts === 1 ? Response.json({}, { status: 500 }) : Response.json({ connections: [london] });
  }, "field:user_and_location.departmentId");
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(en.scopeBar.unitUnavailable);
  expect(screen.queryByRole("button", { name: "7 (1)" })).toBeNull();
  fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
  const bucket = await screen.findByRole("button", { name: "7 (1)" });
  expect(currentScope().connectionId).toBeUndefined();
  fireEvent.click(bucket);
  expect(currentScope().connectionId).toBe(8);
});
