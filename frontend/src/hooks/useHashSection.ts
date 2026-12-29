import { useEffect, useRef, useState } from "react";
import { useHref, useLocation, useNavigationType } from "react-router";

/** How long a link's section is held in place while the page fills in. */
export const SETTLE_MS = 5000;

/** What a person does of their own that ends the holding. A screen reader's own moves send none of
 *  these, which is what `SETTLE_MS` and the look at where the keyboard is are for. */
const MOVES = ["wheel", "touchstart", "pointerdown", "keydown"] as const;

/** What a page hands the router as `state` with a move that changes the address under a person who is
 *  working in a section: a filter that edits the query, say. The address may come to name the section
 *  with that move, so that it can be bookmarked, and the person is left exactly where they are. */
export const IN_PLACE = { inPlace: true } as const;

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
 * - **One move for one visit.** A person is taken to a section when the address comes to name it, when
 *   they go back or forward to an entry whose address names it, and again when they choose a link to
 *   the section the address already names. Nothing else moves them: not a link opened in another tab
 *   or window, and not a move the page marks `IN_PLACE`. That mark is for the one move: going back or
 *   forward to the entry it made, or reloading it, is a visit, whatever `#` the entry before it had.
 * - **Once they have done anything of their own, the page leaves them where they are.** A key, a
 *   wheel, a pointer, or the keyboard's place being somewhere other than where this put it: after any
 *   of those, a part of the page that arrives late (`drawn` changing) moves nothing.
 * - **The holding ends** at their first move, and after SETTLE_MS for a person who moves without one.
 *
 * `ids` are the headings this page owns. `drawn` says the sections are on the page, for a page that
 * draws them only once it knows who is reading: the hook looks again when it changes. `again` are
 * headings another part of the page takes a person to when the address comes to name them, and which
 * this hook only goes back to when their link is chosen once more: one owner for the first move, and
 * no link on the page that works once and then stops.
 */
export function useHashSection(ids: readonly string[], drawn: unknown = true, again: readonly string[] = NONE) {
  const { hash, pathname, state, key } = useLocation();
  // The mark stays on the history entry it was made with. It counts for the move that made it, a push
  // or a replace, and not for coming back to that entry or loading it afresh, which the router calls
  // POP: a person who returns to a filtered section is taken to it like anyone else.
  const arrived = useNavigationType();
  const inPlace = arrived !== "POP" && (state as { inPlace?: unknown } | null)?.inPlace === true;
  // How many times a person has come back or forward to an entry of this page. Two filtered reports of
  // one section are two entries with one `#`, and going from one to the other is a visit to the second.
  // Counted as the entry changes, so a push or a replace that follows does not look like another one:
  // for those the `#` alone says whether the address came to name a section.
  const [entry, setEntry] = useState({ key, returns: 0 });
  if (entry.key !== key) setEntry({ key, returns: entry.returns + (arrived === "POP" ? 1 : 0) });
  const came = entry.returns;
  // This page's address as a link to it is written, which is what a chosen link is held against.
  const page = useHref(pathname);
  const visit = useRef<Visit>({ moved: false, placed: null, release: () => {} });
  // Whether the move that made this address was made in place. Kept for the effect below it, which
  // runs when the address's `#` changes and not each time a move is or is not in place.
  const madeInPlace = useRef(false);
  useEffect(() => {
    madeInPlace.current = inPlace;
  }, [inPlace]);

  // A new visit with each address and with each entry come back to, and the person's own moves counted
  // for as long as it lasts. An address the page made in place under a person at work starts as one
  // they have already moved in: they stay where they are, for this move and for whatever part of the
  // page arrives after it.
  useEffect(() => {
    const mine: Visit = { moved: madeInPlace.current, placed: null, release: () => {} };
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
  }, [hash, came]);

  // The address names a section, or a part of the page has just been drawn.
  useEffect(() => {
    const mine = visit.current;
    const heading = named(ids, hash);
    if (!heading) return;
    // A late part of the page, and the person has gone on: by a move of their own, or the keyboard is
    // no longer where this put it.
    if (mine.moved || wentOn(mine)) return;
    go(heading, mine);
  }, [hash, came, ids, drawn]);

  // The same link again. The address does not change, so nothing above runs: a person who went to the
  // section, moved away and chose its link once more is taken back.
  useEffect(() => {
    const chosen = (event: MouseEvent) => {
      // Only a plain press that opens the link here. With a modifier, another button or a target of
      // its own, the link opens somewhere else, and this page stays as it is.
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
      if (!link || (link.target !== "" && link.target !== "_self") || link.hasAttribute("download")) return;
      const to = new URL(link.href, window.location.href);
      if (to.origin !== window.location.origin || to.pathname !== new URL(page, window.location.href).pathname || to.hash !== hash) return;
      const heading = named([...ids, ...again], to.hash);
      if (!heading) return;
      visit.current.moved = false;
      go(heading, visit.current);
    };
    document.addEventListener("click", chosen);
    return () => document.removeEventListener("click", chosen);
  }, [ids, again, page, hash]);
}

const NONE: readonly string[] = [];

/** The keyboard is no longer where the hook put it, and not back at the page's start: the person has
 *  gone on, whether or not a key or a pointer said so. */
function wentOn(mine: Visit): boolean {
  const held = document.activeElement;
  return mine.placed !== null && held !== mine.placed && held !== null && held !== document.body;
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
  // Each time the page changes size, for as long as the person is still on the heading. Once the
  // keyboard is somewhere else the holding is over: bringing the heading back would take what they
  // are on out of view.
  const settle = new ResizeObserver(() => {
    if (wentOn(mine)) mine.release();
    else show();
  });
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
