import { expect, it } from "vitest";
import type { Location } from "react-router";
import { inventoryHref, resultsLink, resultsState, TRAIL } from "./inventoryNavigation";

const scope = JSON.stringify({ connectionId: 7, rules: [{ field: "site", value: "A + B" }] });
const search = "?" + new URLSearchParams({ deviceScope: scope, page: "3", q: "Example", sort: "rank" });
const location: Location = { pathname: "/devices/groups", search, hash: "", state: null, key: "fixture" };

/** Follows a "Back to results" the way its link does: to its address, with its state. */
function follow(here: Location, fallback = "/devices"): [Location, ReturnType<typeof resultsLink>] {
  const back = resultsLink(here, fallback);
  const [pathname, query = ""] = back.to.split("?");
  return [{ ...here, pathname, search: query && "?" + query, state: back.state ?? null }, back];
}

it("carries only the device filter across inventory sections, including a refused filter", () => {
  for (const path of ["/devices", "/devices/applications", "/devices/groups", "/devices/attributes", "/devices/changes"]) {
    expect(inventoryHref(path, location)).toBe(path + "?" + new URLSearchParams({ deviceScope: scope }));
    expect(inventoryHref(path, { ...location, search: "?deviceScope=invalid" })).toBe(path + "?deviceScope=invalid");
  }
  expect(inventoryHref("/settings", location)).toBe("/settings");
  expect(inventoryHref("/devices", { ...location, pathname: "/settings" })).toBe("/devices");
});

it("restores the original results without copying page or sort to a bookmarked fallback", () => {
  const detail = { ...location, pathname: "/devices/7", state: resultsState(location) };
  expect(resultsLink(detail, "/devices")).toEqual({ restores: true, to: "/devices/groups" + search, state: undefined });
  for (const state of [null, { inventoryResults: { pathname: "//outside", search } }]) {
    expect(resultsLink({ ...detail, state }, "/devices")).toEqual({ restores: false, to: "/devices?" + new URLSearchParams({ deviceScope: scope }) });
  }
});

it("hands each page it returns to the way back that page had, all the way to where the walk began", () => {
  // A filtered list on its third page, a Mac, the Mac's changes, a group, one of its criteria.
  const list: Location = { ...location, pathname: "/devices", search: "?" + new URLSearchParams({ deviceScope: scope, q: "Mac", page: "3" }) };
  const pages = [list];
  for (const [pathname, query] of [["/devices/7", "?a=1"], ["/devices/changes", "?b=2"], ["/devices/groups/7/41", "?c=3"], ["/devices/attributes/ea%3A7%3A5", "?d=4"]]) {
    pages.push({ ...pages.at(-1)!, pathname, search: query, state: resultsState(pages.at(-1)!) });
  }
  let here = pages.at(-1)!;
  for (const page of pages.slice(0, -1).reverse()) {
    const [next, back] = follow(here);
    expect(back.restores).toBe(true);
    expect(back.to).toBe(page.pathname + page.search);
    // The page comes back with the state it was left with, its own "Back to results" in it.
    expect(next.state).toEqual(page.state);
    here = next;
  }
  // The list was opened directly: its link is the section's own page, and says so.
  expect(resultsLink(here, "/devices/applications")).toEqual({ restores: false, to: "/devices/applications?" + new URLSearchParams({ deviceScope: scope }) });
});

it("keeps the rest of a page's state, drops what it cannot place, and forgets pages past the trail", () => {
  // Changes remembers whether the Connection filter was the operator's; it comes back with the page.
  const changes: Location = { ...location, pathname: "/devices/changes", search: "?subjectId=23",
    state: { connectionWasSet: true, inventoryResults: { pathname: "/devices", search: "?q=Mac" } } };
  const group = { ...location, pathname: "/devices/groups/7/41", state: resultsState(changes) };
  expect(resultsLink(group, "/devices").state).toEqual(changes.state);
  // A trail entry of another shape is no trail; the rest of that page's state still stands.
  const odd = { ...changes, state: { connectionWasSet: true, inventoryResults: "/devices" } };
  expect(resultsLink({ ...group, state: resultsState(odd) }, "/devices").state).toEqual({ connectionWasSet: true });
  // A walk longer than the trail: Back to results reaches the last TRAIL pages, no further.
  let here: Location = { ...location, pathname: "/devices", search: "?page=1" };
  for (let id = 1; id <= TRAIL + 3; id++) here = { ...here, pathname: "/devices/" + id, search: "", state: resultsState(here) };
  let steps = 0;
  for (let [next, back] = follow(here); back.restores; [next, back] = follow(here)) {
    here = next;
    steps += 1;
  }
  // From /devices/9: 8, 7, 6, 5, 4, 3, and /devices/3 reads as a page opened directly.
  // Six as a number, not TRAIL: docs/device-history.md tells readers Back to results goes back up to six pages.
  expect(steps).toBe(6);
  expect(here.pathname).toBe("/devices/3");
});
