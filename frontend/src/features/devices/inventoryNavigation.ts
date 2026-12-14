import type { Location } from "react-router";

const destinations = ["/devices", "/devices/applications", "/devices/groups", "/devices/attributes", "/devices/changes"];

/** Only the shared device filter means the same thing across inventory sections.
 * Keep a malformed value intact so the destination can refuse it. */
export function inventoryHref(path: string, location: Pick<Location, "pathname" | "search">) {
  if (!destinations.includes(path) || !/^\/devices(?:\/|$)/.test(location.pathname)) return path;
  const scope = new URLSearchParams(location.search).get("deviceScope");
  return scope === null ? path : path + "?" + new URLSearchParams({ deviceScope: scope });
}

// A table inside a group or attribute has its own sort, membership and paging.
// Keep the exact parent on the history entry, outside the API and export filters.
export function resultsState({ pathname, search }: Location) {
  return { inventoryResults: { pathname, search } };
}

export function resultsHref(location: Location, fallback: string) {
  const from = location.state?.inventoryResults;
  const path = from?.pathname;
  if (typeof path === "string" && typeof from.search === "string" && !/\/\.{1,2}$/.test(path) && (!from.search || from.search.startsWith("?")) &&
      (destinations.includes(path) || /^\/devices\/(?:\d+|applications\/[\w-]+|groups\/\d+\/[\w.:%-]+|attributes\/[\w.:%-]+)$/.test(path))) {
    return path + from.search;
  }
  return inventoryHref(fallback, location);
}
