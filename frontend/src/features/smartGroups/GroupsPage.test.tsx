// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { GroupsPage, GroupList } from "./GroupsPage";
import { SmartGroupCostPage } from "./SmartGroupCostPage";
import { inventoryCopy } from "../devices/inventoryCopy";

const w = en.groupList;
const alpha = { mdmConnectionId: 7, id: "41", name: "Alpha", smartGroup: true, siteId: "4",
  members: 1, notMembers: 1, unknown: 1, criteriaCount: 1, lastDefinitionChange: "2026-07-10T10:10:00Z", costRank: 1, departedAt: null };
const beta = { ...alpha, id: "42", name: "Beta", smartGroup: false, siteId: "7", members: 0, unknown: 0,
  notMembers: 3, criteriaCount: 0, costRank: null, lastDefinitionChange: null };
const scope = JSON.stringify({ match: "all", rules: [], connectionId: 7 });
function History() {
  const { search } = useLocation();
  const navigate = useNavigate();
  return <><output data-testid="url">{search}</output><button onClick={() => navigate(-1)}>Back</button></>;
}
function open(query = "", scoped: typeof alpha = { ...alpha, members: 0, unknown: 1 }) {
  const fetch = vi.fn(async (input: string) => {
    const url = new URL(input, location.origin);
    if (url.pathname === "/api/smart-groups/cost") return Response.json({ items: [], total: 0, ranking: "", advisory: "" });
    if (url.pathname !== "/api/groups") throw new Error(url.pathname);
    return Response.json({ items: [beta, url.searchParams.has("deviceScope") ? scoped : alpha], total: 2 });
  });
  vi.stubGlobal("fetch", fetch);
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/groups?" + query]}>
    <History /><Routes><Route path="devices/groups" element={<GroupsPage />}>
      <Route index element={<GroupList />} /><Route path=":connectionId/:groupId" element={<div>Record</div>} /><Route path="cost" element={<SmartGroupCostPage />} />
    </Route></Routes></MemoryRouter></LocaleProvider>);
  return fetch;
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("reads the scoped census and restores list filters after the cost tab", async () => {
  const query = new URLSearchParams({ deviceScope: scope, kind: "static", site: "7", q: "bet", empty: "1", sort: "rank" });
  const fetch = open(query.toString());
  const row = (await screen.findByRole("rowheader", { name: "Beta" })).closest("tr")!;
  expect(within(row).getAllByRole("cell").map(c => c.textContent)).toEqual([w.static, "7", "0", "3", "0", "0", "—", "—"]);
  expect(screen.queryByText("Alpha")).toBeNull();
  expect(fetch.mock.calls[0][0]).toBe("/api/groups?" + new URLSearchParams({ deviceScope: scope }));
  fireEvent.click(screen.getByRole("link", { name: en.nav.smartGroupCost }));
  await screen.findByRole("heading", { name: en.smartGroupCost.title });
  expect(fetch.mock.calls.some(([path]) => path === "/api/smart-groups/cost")).toBe(true);
  fireEvent.click(screen.getByRole("link", { name: w.list }));
  await screen.findByText("Beta");
  expect(screen.getByTestId("url").textContent).toBe("?" + query);
});

it("keeps unknown membership distinct from empty and updates controls in browser history", async () => {
  open(new URLSearchParams({ deviceScope: scope }).toString());
  await screen.findByText("Alpha");
  expect(screen.getAllByRole("rowheader").map(h => h.textContent)).toEqual(["Alpha", "Beta"]);
  fireEvent.change(screen.getByLabelText(w.sort), { target: { value: "rank" } });
  expect(screen.getAllByRole("rowheader").map(h => h.textContent)).toEqual(["Alpha", "Beta"]);
  fireEvent.click(screen.getByLabelText(w.emptyOnly));
  expect(screen.queryByText("Alpha")).toBeNull();
  fireEvent.click(screen.getByText("Back"));
  await screen.findByText("Alpha");
  for (const [label, value, key] of [[w.kind, "smart", "kind"], [w.site, "4", "site"], [w.search, "alp", "q"], [w.sort, "members", "sort"]]) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
    expect(new URLSearchParams(screen.getByTestId("url").textContent ?? "").get(key)).toBe(value);
  }
  expect(screen.queryByText("Beta")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: en.scopeBar.clear }));
  const row = (await screen.findByRole("rowheader", { name: "Alpha" })).closest("tr")!;
  expect(within(row).getAllByRole("cell")[2].textContent).toBe("1");
});

it("replaces the filter bar when the filter is cleared", async () => {
  open(new URLSearchParams({ deviceScope: scope }).toString());
  await screen.findByText("Alpha");
  expect(screen.getAllByRole("region", { name: en.scopeBar.title })).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: en.scopeBar.clear }));
  await screen.findByText("Alpha");
  // The bar that showed the old filter goes with its button; it used to stay above the new one (#1163).
  expect(screen.getAllByRole("region", { name: en.scopeBar.title })).toHaveLength(1);
  expect(screen.queryByRole("button", { name: en.scopeBar.clear })).toBeNull();
});

it.each([["no filter", ""], ["a filter", new URLSearchParams({ deviceScope: scope }).toString()]])(
  "gives the bar and the census a key each, with %s", async (_name, query) => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    open(query);
    await screen.findByText("Alpha");
    const said = errors.mock.calls.map(([message]) => String(message));
    errors.mockRestore();
    expect(said.filter(message => message.includes("same key"))).toEqual([]);
  });

it("withholds the list for an invalid bookmarked scope", () => {
  const fetch = open("deviceScope=invalid");
  expect(screen.getByRole("alert").textContent).toBe(en.scopeBar.invalid);
  expect(fetch).not.toHaveBeenCalled();
});

it("opens the counted membership on its connection and restores a sorted search", async () => {
  const query = new URLSearchParams({ deviceScope: scope, q: "Alp", sort: "rank" });
  open(query.toString());
  const row = (await screen.findByRole("rowheader", { name: "Alpha" })).closest("tr")!;
  const links = within(row).getAllByRole("link");
  expect(links.map(link => link.getAttribute("href"))).toEqual([
    "/devices/groups/7/41?" + new URLSearchParams({ deviceScope: scope }),
    "/devices/groups/7/41?" + new URLSearchParams({ deviceScope: scope, membership: "not_in" }),
    "/devices/groups/7/41?" + new URLSearchParams({ deviceScope: scope, membership: "unknown" })
  ]);
  fireEvent.click(links[2]);
  await screen.findByText("Record");
  fireEvent.click(screen.getByRole("link", { name: w.list }));
  await screen.findByText("Alpha");
  expect(screen.getByTestId("url").textContent).toBe("?" + query);
});

it("titles the census panel by its count, not by the heading above it again", async () => {
  open();
  expect(await screen.findByText(inventoryCopy.en.groups(2))).toBeTruthy();
  expect(screen.queryByText(/^Groups · /)).toBeNull();
});

it("opens counted members on their own membership and leaves a zero unlinked", async () => {
  open(new URLSearchParams({ deviceScope: scope }).toString(), { ...alpha, members: 2, notMembers: 0, unknown: 0 });
  const row = (await screen.findByRole("rowheader", { name: "Alpha" })).closest("tr")!;
  expect(within(row).getAllByRole("link").map(link => link.getAttribute("href"))).toEqual([
    "/devices/groups/7/41?" + new URLSearchParams({ deviceScope: scope }),
    "/devices/groups/7/41?" + new URLSearchParams({ deviceScope: scope, membership: "in" })
  ]);
  // The count is in the link's name as well as its text, outside parentheses, so a speech
  // command for the number it shows finds it (WCAG 2.5.3, axe label-content-name-mismatch).
  expect(within(row).getByRole("link", { name: `Alpha · ${w.members}: 2` }).textContent).toBe("2");
  const empty = screen.getByRole("rowheader", { name: "Beta" }).closest("tr")!;
  expect(within(empty).getAllByRole("cell")[2].textContent).toBe("0");
  expect(within(empty).queryByRole("link", { name: /Members/ })).toBeNull();
});
