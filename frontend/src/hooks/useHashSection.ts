import { useEffect, useRef } from "react";
import { useHref, useLocation } from "react-router";

/** How long a link's section is held in place while the page fills in. */
export const SETTLE_MS = 5000;

/** What a person does of their own that ends the holding. A screen reader's own moves send none of
 *  these, which is what `SETTLE_MS` and the look at where the keyboard is are for. */
const MOVES = ["wheel", "touchstart", "pointerdown", "keydown"] as const;

/** One visit to a section: from the address coming to name it until the address changes. */
interface Visit {
  /** The person has done something of their own since the visit began. */
  moved: boolean;
  /** Where the hook last put the keyboard. */
  placed: Element | null;
  /** Ends the holding that is going on, if one is. */
  release: () => void;
}

/**
 * Take a person to the section of this page that the address's hash names (#1396).
 *
 * The browser looked for the section before the page had drawn it, so the page goes there itself: it
 * puts the keyboard on the section's heading and brings the heading into view. Sections above it fill
 * in as their reads land, so the heading is brought back each time the page's content changes size.
 * `AISettingsPage` does the same for its own parts, but for the first move, which it leaves to the
 * observer.
 *
 * What it keeps to:
 * - **One move for one visit.** A person is taken to a section when the address comes to name it, and
 *   again when they choose a link to the section the address already names. Nothing else moves them.
 * - **Once they have done anything of their own, the page leaves them where they are.** A key, a
 *   wheel, a pointer, or the keyboard's place being somewhere other than where this put it: after any
 *   of those, a part of the page that arrives late (`drawn` changing) moves nothing.
 * - **The holding ends** at their first move, and after SETTLE_MS for a person who moves without one.
 *
 * `ids` are the headings this page owns. `drawn` says the sections are on the page, for a page that
 * draws them only once it knows who is reading: the hook looks again when it changes.
 */
export function useHashSection(ids: readonly string[], drawn: unknown = true) {
  const { hash, pathname } = useLocation();
  // This page's address as a link to it is written, which is what a chosen link is held against.
  const page = useHref(pathname);
  const visit = useRef<Visit>({ moved: false, placed: null, release: () => {} });

  // A new visit with each address, and the person's own moves counted for as long as it lasts.
  useEffect(() => {
    const mine: Visit = { moved: false, placed: null, release: () => {} };
    visit.current = mine;
    const moved = () => {
      mine.moved = true;
      mine.release();
    };
    for (const move of MOVES) window.addEventListener(move, moved, { passive: true });
    return () => {
      mine.release();
      for (const move of MOVES) window.removeEventListener(move, moved);
    };
  }, [hash]);

  // The address names a section, or a part of the page has just been drawn.
  useEffect(() => {
    const mine = visit.current;
    const heading = named(ids, hash);
    if (!heading) return;
    // A late part of the page, and the person has gone on: by a move of their own, or the keyboard is
    // no longer where this put it.
    const held = document.activeElement;
    const wentOn = mine.placed !== null && held !== mine.placed && held !== null && held !== document.body;
    if (mine.moved || wentOn) return;
    go(heading, mine);
  }, [hash, ids, drawn]);

  // The same link again. The address does not change, so nothing above runs: a person who went to the
  // section, moved away and chose its link once more is taken back.
  useEffect(() => {
    const again = (event: MouseEvent) => {
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
      if (!link) return;
      const to = new URL(link.href, window.location.href);
      if (to.origin !== window.location.origin || to.pathname !== new URL(page, window.location.href).pathname || to.hash !== hash) return;
      const heading = named(ids, to.hash);
      if (!heading) return;
      visit.current.moved = false;
      go(heading, visit.current);
    };
    document.addEventListener("click", again);
    return () => document.removeEventListener("click", again);
  }, [ids, page, hash]);
}

/** The heading `hash` names, if it is one of this page's and the page has drawn it. */
function named(ids: readonly string[], hash: string): HTMLElement | null {
  const id = ids.find((one) => hash === `#${one}`);
  return id ? document.getElementById(id) : null;
}

/** Put the keyboard on `heading`, bring it into view, and hold it there while the page fills in. What
 *  ends the holding is left on the visit, for the person's first move to call. */
function go(heading: HTMLElement, mine: Visit): void {
  mine.release();
  heading.focus({ preventScroll: true });
  mine.placed = heading;
  const show = () => heading.scrollIntoView?.({ block: "start" });
  // Once now, whatever follows: an observer's first call waits for the next frame, and a tab in the
  // background draws none, so there the page would open at its top and stay there.
  show();
  if (typeof ResizeObserver === "undefined") {
    mine.release = () => {};
    return;
  }
  const settle = new ResizeObserver(show);
  settle.observe(document.body);
  const timer = window.setTimeout(() => settle.disconnect(), SETTLE_MS);
  mine.release = () => {
    settle.disconnect();
    window.clearTimeout(timer);
  };
}

/** The classes of a heading a hash can name: clear of the pinned header when brought into view, and no
 *  ring when the page itself put the keyboard there. */
export const HASH_HEADING = "scroll-mt-[calc(var(--app-chrome-h,4.25rem)+1.5rem)] outline-none";
