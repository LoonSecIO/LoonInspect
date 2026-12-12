import { useSyncExternalStore } from "react";

/**
 * LoonInspect.app's own window and its updater (#1088). At document start, in the main frame and on this instance's
 * origin only, the shell defines a read-only `window.looninspectCanUpdate`: true where this build's updater started,
 * false where it did not (a build without an update feed or key, whose shell.log says `in-app update: off` and why).
 * A browser, opened with Open in Browser, gets none. An older app never shows this page: its window shows the page its
 * own bundle carries, so no value means a browser.
 */
export type UpdateHere = "can" | "cannot" | "browser";

/** What the shell defines on the page's window, and the one message handler WebKit then gives the page. */
interface ShellWindow {
  looninspectCanUpdate?: unknown;
  looninspectLastUpdate?: unknown;
  webkit?: { messageHandlers?: { looninspectUpdate?: { postMessage(body: null): unknown } } };
}
const shell = () => globalThis as typeof globalThis & ShellWindow;

export function updateHere(): UpdateHere {
  const said = shell().looninspectCanUpdate;
  return said === true ? "can" : said === false ? "cannot" : "browser";
}

/**
 * The one action the update icon, the update notice and Settings › Support › Updates share: one message, meaning a
 * person asked. It carries nothing, no version and no address. The shell reads who sent it (this window's main frame,
 * this instance's origin, as WebKit reports them), never what, and does what LoonInspect › Check for Updates… does;
 * what installs is what the signed feed offers. Outside a window that can update, it does nothing.
 */
export function askToUpdate(): void {
  if (updateHere() === "can") shell().webkit?.messageHandlers?.looninspectUpdate?.postMessage(null);
}

/** What the last update did, as the shell hands it in the one launch after it (`InAppUpdate.pageScript`). */
export interface LastUpdate {
  at: string;
  from: string;
  fromBuild: string;
  asked: string;
  askedBuild: string;
  now: string;
  nowBuild: string;
  installed: boolean;
}

export function lastUpdate(): LastUpdate | null {
  const said = shell().looninspectLastUpdate as Record<string, unknown> | null | undefined;
  if (typeof said !== "object" || said === null) return null;
  const named = ["at", "from", "fromBuild", "asked", "askedBuild", "now", "nowBuild"].every((key) => typeof said[key] === "string");
  return named && typeof said.installed === "boolean" ? (said as unknown as LastUpdate) : null;
}

/**
 * What a person's check found, as the shell tells this page: it dispatches `looninspectupdatenotoffered` on the window
 * when a check found nothing in the signed feed newer than this build, and `looninspectupdateasked` when a check
 * begins, from the menu or from here. The shell is the one that asks the feed; the page polls nothing, sends no
 * address, and can make the shell fetch nothing. Known until the next check begins or the page is loaded again.
 */
export const NOT_OFFERED_EVENT = "looninspectupdatenotoffered";
export const ASKED_EVENT = "looninspectupdateasked";

let notOffered = false;
const listeners = new Set<() => void>();
const told = (value: boolean) => {
  notOffered = value;
  listeners.forEach((listener) => listener());
};
if (typeof window !== "undefined") {
  window.addEventListener(NOT_OFFERED_EVENT, () => told(true));
  window.addEventListener(ASKED_EVENT, () => told(false));
}

export function useFeedOffersNothingNewer(): boolean {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => notOffered
  );
}
