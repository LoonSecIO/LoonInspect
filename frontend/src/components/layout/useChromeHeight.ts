import { useLayoutEffect, type RefObject } from "react";

/** Publishes the height of the pinned chrome (header plus any notices under it) as
 *  `--app-chrome-h`, which the sidebar reads to size itself to the window beneath that
 *  chrome (#1075). Measured, not hard-coded, because the header wraps to a second row in
 *  a narrow window and a notice adds a strip: either changes the height without the
 *  window changing size, so a `calc()` of fixed numbers would be wrong exactly then. */
export function useChromeHeight(ref: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;

    const publish = () =>
      document.documentElement.style.setProperty("--app-chrome-h", `${element.offsetHeight}px`);
    publish();

    // jsdom has no ResizeObserver; the CSS fallback in the sidebar covers it.
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(publish);
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
}
