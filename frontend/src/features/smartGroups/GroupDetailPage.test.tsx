// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { ExplainMenuProvider } from "@/features/explain/ExplainMenu";
import { GroupDetailPage } from "./GroupDetailPage";

const ask = vi.fn();
const words = en.groupDetail, list = en.groupList;
const base = JSON.stringify({ match: "any", rules: [{ field: "managed", value: "true" }, { field: "site", value: "A" }] });
const data = { name: "Lab", mdmProvider: "jamf", kind: "smart", siteId: "3", mdmConnectionId: 7, id: "4", attributeKey: "group:7:4",
  jamfUrl: "https://example.invalid/smartComputerGroups.html?id=4", catalogStatus: "observed", departedAt: null,
  criteria: [{ name: "Answer", searchType: "is", value: "Yes", openingParen: true, closingParen: true }],
  criterionAttributes: { Answer: "ea:7:8" }, members: 1, notMembers: 1, unknown: 1 };
function open(detail: Response, reason: string | null = null) {
  const urls: URL[] = [];
  vi.stubGlobal("fetch", async (input: string) => {
    const url = new URL(input, location.origin);
    urls.push(url);
    if (url.pathname === "/api/groups/7/4") return detail.clone();
    if (url.pathname.endsWith("/history")) return Response.json({ days: [], since: null, values: [], reason });
    if (url.pathname.endsWith(".csv")) return Response.json({ detail: "Export probe" }, { status: 413 });
    if (url.pathname === "/api/devices") return Response.json({ total: 1, items: [{ id: 19, mdmConnectionId: 7, hostname: "Group Mac" }], corpusAsOf: null });
    return Response.json({ total: 1, items: [], corpusAsOf: null });
  });
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/groups/7/4?" + new URLSearchParams({ deviceScope: base })]}>
    <Routes><Route path="/devices/groups/:connectionId/:groupId" element={<ExplainMenuProvider aiAvailable onExplain={ask}><GroupDetailPage /></ExplainMenuProvider>} /></Routes>
  </MemoryRouter></LocaleProvider>);
  return urls;
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("intersects each segment with the bookmarked population for the shared table and export", async () => {
  const urls = open(Response.json(data));
  expect((await screen.findByRole("link", { name: "Answer" })).getAttribute("href")).toBe("/devices/attributes/ea%3A7%3A8?" + new URLSearchParams({ deviceScope: base }));
  expect(screen.getByRole("link", { name: words.jamf }).getAttribute("href")).toBe(data.jamfUrl);
  for (const [name, value] of [[list.members,"in"],[list.notMembers,"not_in"],[list.unknown,"unknown"]]) {
    const [bar, legend] = screen.getAllByRole("button", { name: name + " (1)" });
    fireEvent.click(value === "not_in" ? legend : bar);
    await waitFor(() => expect(JSON.parse(urls.filter(u => u.pathname === "/api/devices").at(-1)!.searchParams.get("deviceScope")!).rules.at(-1).value).toBe(value));
    const row = (await screen.findByText("Group Mac")).closest("tr")!;
    fireEvent.click(row.querySelector("[data-explain-ask]")!);
    expect(ask.mock.lastCall?.[0]).toEqual({ kind: "group_membership", subject: { deviceId: 19, key: data.attributeKey },
      deviceScope: urls.filter(u => u.pathname === "/api/devices").at(-1)!.searchParams.get("deviceScope") });
    fireEvent.click(await screen.findByRole("button", { name: en.devices.exportCount(1) }));
    await screen.findByText("Export probe");
    const query = urls.filter(u => u.pathname.endsWith(".csv")).at(-1)!.searchParams;
    expect(query.get("mdmConnectionId")).toBe("7");
    expect(JSON.parse(query.get("deviceScope")!)).toMatchObject({ match: "all", rules: [JSON.parse(base), { key: data.attributeKey, value }] });
  }
  expect(urls.filter(u => u.pathname.endsWith("/history")).map(u => u.searchParams.get("deviceScope"))).toEqual([base]);
});
it.each(["denied","empty","unreadable"] as const)("reports %s separately from departure, manual assignment and muted history", async status => {
  open(Response.json({ ...data, kind: "static", catalogStatus: status, departedAt: "2026-11-29T00:00:00Z" }), "muted");
  expect(await screen.findByText(words.manual)).toBeTruthy();
  expect(screen.getByText(words[status], { exact: false })).toBeTruthy();
  expect(screen.getByText(/gone since/)).toBeTruthy();
  expect(screen.getByRole("link", { name: words.help }).getAttribute("href")).toContain("#15-");
  expect((await screen.findByRole("link", { name: en.nav.changeTracking })).getAttribute("href")).toBe("/settings/change-tracking");
});
it.each([["Group unavailable.", words.unavailable], ["Group unavailable. Jamf denied a group catalog read.", words.denied]])(
  "explains an unavailable detail from the API (%s)", async (detail, expected) => {
    const urls = open(Response.json({ detail }, {status: 404}));
    expect((await screen.findByRole("alert")).textContent).toContain(expected);
    expect(urls).toHaveLength(1);
  });

it("leaves the keyboard on the chosen segment when All Macs in scope goes (#1195)", async () => {
  open(Response.json(data));
  const legend = (await screen.findAllByRole("button", { name: list.notMembers + " (1)" }))[1];
  fireEvent.click(legend);
  const all = await screen.findByRole("button", { name: words.all });
  all.focus();
  fireEvent.click(all);
  expect(screen.queryByRole("button", { name: words.all })).toBeNull();
  expect(document.activeElement).toBe(legend);
  expect(legend.getAttribute("aria-pressed")).toBe("false");
});

it("calls an Addigy group the policy it is, with no way into Jamf (#1228)", async () => {
  open(Response.json({ ...data, mdmProvider: "addigy", kind: "static", jamfUrl: null, criteria: [], catalogStatus: "denied" }));
  expect(await screen.findByText(words.policy)).toBeTruthy();
  expect(screen.getByText(words.policyDenied, { exact: false })).toBeTruthy();
  expect(screen.queryByRole("link", { name: words.jamf })).toBeNull();
});
