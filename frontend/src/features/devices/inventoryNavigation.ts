import type { Location } from "react-router";

const destinations = ["/devices", "/devices/applications", "/devices/groups", "/devices/attributes", "/devices/changes"];
const records = /^\/devices\/(?:\d+|applications\/[\w-]+|groups\/\d+\/[\w.:%-]+|attributes\/[\w.:%-]+)$/;

/** Only the shared device filter means the same thing across inventory sections.
 * Keep a malformed value intact so the destination can refuse it. */
export function inventoryHref(path: string, location: Pick<Location, "pathname" | "search">) {
  if (!destinations.includes(path) || !/^\/devices(?:\/|$)/.test(location.pathname)) return path;
  const scope = new URLSearchParams(location.search).get("deviceScope");
  return scope === null ? path : path + "?" + new URLSearchParams({ deviceScope: scope });
}

/** A results page as a history entry remembers it: its address, and the router state its own
 *  entry had, which holds that page's own way back in turn. */
export interface Results { pathname: string; search: string; state?: Record<string, unknown> }

/** How many results pages back one entry remembers. A walk of links (a list, a Mac, its app,
 *  that app's Macs, a Mac again …) would otherwise grow the entry at every step; past this, the
 *  oldest page is forgotten, and the page it was behind reads as one opened directly. */
export const TRAIL = 6;

/** The remembered page in the shape written here, cut `depth` pages back. Anything else is none. */
function remembered(value: unknown, depth = TRAIL): Results | undefined {
  if (depth < 1 || typeof value !== "object" || value === null) return undefined;
  const { pathname, search, state } = value as Record<string, unknown>;
  if (typeof pathname !== "string" || typeof search !== "string") return undefined;
  if (typeof state !== "object" || state === null) return { pathname, search };
  const { inventoryResults, ...rest } = state as Record<string, unknown>;
  const parent = remembered(inventoryResults, depth - 1);
  const kept = parent ? { ...rest, inventoryResults: parent } : rest;
  return Object.keys(kept).length ? { pathname, search, state: kept } : { pathname, search };
}

// A table inside a group or attribute has its own sort, membership and paging.
// Keep the exact parent on the history entry, outside the API and export filters, together
// with the state the parent's own entry had: "Back to results" restores both (#1135).
export function resultsState({ pathname, search, state }: Location): { inventoryResults: Results } {
  return { inventoryResults: remembered({ pathname, search, state }) ?? { pathname, search } };
}

/**
 * Where "Back to results" goes, and with what. The results page this entry was opened from,
 * with the state that page's entry had, so the page offers its own "Back to results" again:
 * a link back that carried no state left it with none, one step back (#1135). Without a
 * remembered page this section can place (a bookmark, a pasted link), the section's own page
 * under the same device filter, and `restores` is false so the link can say which it is.
 */
export function resultsLink(location: Location, fallback: string): { restores: boolean; to: string; state?: Record<string, unknown> } {
  const from = remembered(location.state?.inventoryResults);
  if (from && !/\/\.{1,2}$/.test(from.pathname) && (!from.search || from.search.startsWith("?")) &&
      (destinations.includes(from.pathname) || records.test(from.pathname))) {
    return { restores: true, to: from.pathname + from.search, state: from.state };
  }
  return { restores: false, to: inventoryHref(fallback, location) };
}
