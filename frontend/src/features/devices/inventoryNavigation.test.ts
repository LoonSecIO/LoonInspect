import { expect, it } from "vitest";
import type { Location } from "react-router";
import { inventoryHref, resultsHref, resultsState } from "./inventoryNavigation";

const scope = JSON.stringify({ connectionId: 7, rules: [{ field: "site", value: "A + B" }] });
const search = "?" + new URLSearchParams({ deviceScope: scope, page: "3", q: "Example", sort: "rank" });
const location: Location = { pathname: "/devices/groups", search, hash: "", state: null, key: "fixture" };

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
  expect(resultsHref(detail, "/devices")).toBe("/devices/groups" + search);
  for (const state of [null, { inventoryResults: { pathname: "//outside", search } }]) {
    expect(resultsHref({ ...detail, state }, "/devices")).toBe("/devices?" + new URLSearchParams({ deviceScope: scope }));
  }
});
