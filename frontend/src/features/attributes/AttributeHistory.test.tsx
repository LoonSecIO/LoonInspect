// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { AttributeDetail } from "./AttributeDetail";

const w = en.attributeHistory, key = "ea:7:19";
const scope = JSON.stringify({ connectionId: 7, rules: [{ field: "site", value: "North" }] });
const day = { day: "2026-11-01", total: 3, counts: [2, 1], other: 1, noValue: 0, notReported: 1 };
const history = { since: "2026-09-15", reason: null, values: ["Beta", "Pilot"], days: [day] };
function Address() { return <output data-testid="address">{useLocation().search}</output>; }
function open(answer: (url: URL) => Response | Promise<Response>, chartable = true) {
  const requests: URL[] = [];
  vi.stubGlobal("fetch", async (path: string) => {
    const url = new URL(path, location.origin);
    requests.push(url);
    if (url.pathname === "/api/attributes") return Response.json([{ key, label: "Rollout", chartable }]);
    if (url.pathname.endsWith("/breakdown")) return Response.json({ total: 3, distinctCount: 2, rows: [
      { value: "Pilot", count: 2 }, { value: "Beta", count: 1 },
    ], otherValues: 0, noValue: 0, notReported: 0, otherDevices: 0 });
    if (url.pathname === "/api/devices") return Response.json({ total: 0, items: [], corpusAsOf: null });
    return answer(url);
  });
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/attributes/" + key + "?" + new URLSearchParams({ deviceScope: scope })]}>
    <Address /><Routes><Route path="/devices/attributes/:key" element={<AttributeDetail />} /></Routes>
  </MemoryRouter></LocaleProvider>);
  return requests;
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("renders scoped UTC day counts, coverage and colors using current values even in a different order", async () => {
  const requests = open(() => Response.json(history));
  await screen.findByText(w.coverage(history.since));
  const region = screen.getByRole("region", { name: w.title });
  const beta = within(region).getByText("Beta", { selector: "li" }).querySelector("span")!;
  const current = screen.getByRole("button", { name: "Beta (1)" }).querySelector('[aria-hidden]') as HTMLElement;
  expect(beta.style.background).toBe(current.style.background);
  fireEvent.click(within(region).getByText(w.table, { selector: "summary" }));
  const table = within(region).getByRole("table", { name: w.table });
  expect(within(table).getAllByRole("columnheader").map(cell => cell.textContent)).toEqual([
    w.day, w.devices, "Beta", "Pilot", w.other, en.attributeDetail.noValue, en.attributeDetail.notReported,
  ]);
  expect(within(table).getAllByRole("cell").map(cell => cell.textContent)).toEqual(["3", "2", "1", "1", "0", "1"]);
  expect(within(table).getByRole("rowheader", { name: day.day })).toBeTruthy();
  const bar = within(region).getByRole("link", { name: w.changes(day.day) });
  const date = within(table).getByRole("link", { name: day.day });
  expect(date.getAttribute("href")).toBe(bar.getAttribute("href"));
  const target = new URL(bar.getAttribute("href")!, location.origin);
  expect(target.pathname).toBe("/devices/changes");
  expect(Object.fromEntries(target.searchParams)).toEqual({ attributeKey: key, deviceScope: scope,
    since: "2026-11-01T00:00:00Z", until: "2026-11-02T00:00:00.000Z" });
  const route = requests.find(url => url.pathname.endsWith("/history"))!;
  expect(decodeURIComponent(route.pathname)).toBe("/api/attributes/" + key + "/history");
  expect(Object.fromEntries(route.searchParams)).toEqual({ deviceScope: scope, days: "30" });
});

it("switches all three periods without broadening the URL scope or accepting a stale answer", async () => {
  let finish!: (value: Response) => void;
  const requests = open(url => url.searchParams.get("days") === "90" ? new Promise(resolve => { finish = resolve; }) : Response.json(history));
  await screen.findByText(w.coverage(history.since));
  const select = screen.getByLabelText(w.period);
  fireEvent.change(select, { target: { value: "90" } });
  await waitFor(() => expect(finish).toBeDefined());
  expect(screen.queryByText(w.coverage(history.since))).toBeNull();
  fireEvent.change(select, { target: { value: "365" } });
  await screen.findByText(w.coverage(history.since));
  finish(Response.json({ ...history, since: "2000-01-01" }));
  await screen.findByText(en.devices.empty);
  expect(screen.queryByText(w.coverage("2000-01-01"))).toBeNull();
  expect(requests.filter(url => url.pathname.endsWith("/history")).map(url => url.searchParams.get("days"))).toEqual(["30","90","365"]);
  const address = new URLSearchParams(screen.getByTestId("address").textContent!);
  expect(Object.fromEntries(address)).toEqual({ deviceScope: scope, historyDays: "365" });
});
it.each(["not_chartable", "not_tracked", "muted", "too_many_values", "no_changes_recorded"] as const)(
  "explains %s and keeps any available daily rows", async reason => {
    const days = reason === "too_many_values" || reason === "no_changes_recorded" ? [day] : [];
    open(() => Response.json({ ...history, reason, days }));
    expect(await screen.findByText(w[reason])).toBeTruthy();
    const settings = screen.queryByRole("link", { name: en.nav.changeTracking });
    if (reason === "not_tracked" || reason === "muted") expect(settings?.getAttribute("href")).toBe("/settings/change-tracking");
    else expect(settings).toBeNull();
    expect(!!screen.queryByText(w.table, { selector: "summary" })).toBe(!!days.length);
  });
it("suppresses the history request when a definition is opted out", async () => {
  const requests = open(() => Response.json(history), false);
  await screen.findByText(en.attributeDetail.off);
  await screen.findByText(en.devices.empty);
  expect(requests.some(url => url.pathname.endsWith("/history"))).toBe(false);
});
it.each([[403, "Value charts are off for this extension attribute.", en.attributeDetail.off],
  [404, "Unknown attribute", en.attributeDetail.unavailable], [500, "error", w.failed]] as const)(
  "handles a history refusal (%i) after a successful breakdown", async (status, detail, message) => {
    open(() => Response.json({ detail }, { status }));
    expect((await screen.findByRole("alert")).textContent).toBe(message);
    expect(screen.queryByText(w.table, { selector: "summary" })).toBeNull();
  });
