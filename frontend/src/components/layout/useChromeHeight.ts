import { useCallback, useRef } from "react";

/** A callback ref for the pinned stack (header and the notices under it), publishing its
 *  height as `--app-chrome-h` for the sidebar to size itself against (INSPECT-1080).
 *
 *  Measured rather than written as a number: a notice appearing, or the header wrapping
 *  to a second row, changes the height with no change to the window. A callback ref
 *  rather than an effect on a ref object, so the observer follows whichever element is
 *  mounted and a remount cannot leave it watching a detached one. */
export function useChromeHeight() {
  const observer = useRef<ResizeObserver | null>(null);

  return useCallback((element: HTMLElement | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!element) return;

    const publish = () =>
      document.documentElement.style.setProperty("--app-chrome-h", `${element.offsetHeight}px`);
    publish();

    // Without it the first measurement stands; jsdom is one environment that has none.
    if (typeof ResizeObserver === "undefined") return;
    observer.current = new ResizeObserver(publish);
    observer.current.observe(element);
  }, []);
}
