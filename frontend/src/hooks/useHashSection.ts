import { useEffect } from "react";
import { useLocation } from "react-router";

/** How long a link's section is held in place while the page fills in. */
export const SETTLE_MS = 5000;

/**
 * Take a person to the section of this page that the address's hash names (#1396).
 *
 * The browser looked for the section before the page had drawn it, so the page goes there itself: it
 * puts the keyboard on the section's heading and brings the heading into view. Sections above it fill
 * in as their reads land, so the heading is brought back each time the page's content changes size.
 * That ends when the person does anything of their own, and after SETTLE_MS for one who moves without
 * a key, a wheel or a pointer, as a screen reader can. `AISettingsPage` does the same for its own parts,
 * but for the first move, which it leaves to the observer.
 *
 * `ids` are the headings this page owns. `drawn` says the sections are on the page, for a page that
 * draws them only once it knows who is reading: the hook looks again when it changes.
 */
export function useHashSection(ids: readonly string[], drawn: unknown = true) {
  const { hash } = useLocation();
  useEffect(() => {
    const id = ids.find((one) => hash === `#${one}`);
    const heading = id && document.getElementById(id);
    if (!heading) return;
    heading.focus({ preventScroll: true });
    const show = () => heading.scrollIntoView?.({ block: "start" });
    // Once now, whatever follows: an observer's first call waits for the next frame, and a tab in the
    // background draws none, so there the page would open at its top and stay there.
    show();
    if (typeof ResizeObserver === "undefined") return;
    const settle = new ResizeObserver(show);
    settle.observe(document.body);
    const stop = () => settle.disconnect();
    const timer = window.setTimeout(stop, SETTLE_MS);
    const moves = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
    for (const move of moves) window.addEventListener(move, stop, { once: true, passive: true });
    return () => {
      stop();
      window.clearTimeout(timer);
      for (const move of moves) window.removeEventListener(move, stop);
    };
  }, [hash, ids, drawn]);
}

/** The classes of a heading a hash can name: clear of the pinned header when brought into view, and no
 *  ring when the page itself put the keyboard there. */
export const HASH_HEADING = "scroll-mt-[calc(var(--app-chrome-h,4.25rem)+1.5rem)] outline-none";
