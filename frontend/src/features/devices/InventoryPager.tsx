import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { Button } from "@/components/ui/button";
import { useLocale } from "@/i18n/LocaleContext";
import { inventoryCopy } from "./inventoryCopy";

// What moves the page under the operator's own hand while the next page loads (#1135): the
// wheel, a touch drag, a pointer press (a scrollbar dragged) and the keys that scroll.
const OPERATOR_MOVES = ["wheel", "touchmove", "pointerdown", "keydown"] as const;
const SCROLL_KEYS = new Set(["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", " "]);

/** Whether this input can have moved the page. A key counts only if it scrolls and is not
 *  pressed in a field, where it moves the caret, nor (Space) on a button, which it presses. */
function movesPage(event: Event): boolean {
  if (!(event instanceof KeyboardEvent)) return true;
  if (!SCROLL_KEYS.has(event.key)) return false;
  const field = "input, textarea, select, [contenteditable]";
  return !(event.target instanceof Element && event.target.closest(event.key === " " ? field + ", button, summary, [role=button]" : field));
}

/** Whether the browser rings this element's focus: it does after the keyboard, and the
 *  operator follows the ring; it does not after a mouse press, where they follow the pointer.
 *  An engine that cannot read `:focus-visible` throws, and is answered as `:focus` would be. */
function ringed(element: Element): boolean {
  try {
    return element.matches(":focus-visible");
  } catch {
    return true;
  }
}

interface InventoryPagerProps {
  page: number;
  totalPages: number;
  loading: boolean;
  onPageChange: (page: number) => void;
  retry?: () => void;
  /** Installed Apps labels the page separately, to the left of its full-size buttons. */
  layout?: "inline" | "buttons";
}

export function InventoryPager({ page, totalPages, loading, onPageChange, retry, layout = "inline" }: InventoryPagerProps) {
  const { t, locale } = useLocale();
  // Keep a known route back even if Previous failed on the way to page one.
  // Never show an old count, or borrow one from a different search.
  const params = new URLSearchParams(useLocation().search);
  params.delete("page");
  params.sort();
  const search = params.toString();
  const [known, setKnown] = useState({ search, pages: 0 });
  const pages = loading || retry ? (known.search === search ? known.pages : 0) : totalPages;
  if (known.search !== search || known.pages !== pages) setKnown({ search, pages });

  // A page button with nowhere to go yet (`idle`) ignores a press and stays focusable; see
  // the buttons below. Once the answer is in, the one still holding the focus is brought back
  // into view: the new page can be longer than the last (off the short last page), and rows
  // grow again when their Explain marks return, so the button can land below the fold even
  // though the rows stayed in place while it loaded. Only when the page moved it, though:
  // the focus is ringed (a keyboard press, whose ring the operator follows) and the operator
  // has not moved the page since the press. After a mouse press, or a scroll away, the view
  // stays where they put it. The moves are heard for as long as the table is mounted, and a
  // press forgets the ones before it: heard only while the page loaded, a move made before
  // the press rendered was missed, and the view still jumped back.
  const pager = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    const notice = (event: Event) => { if (movesPage(event)) moved.current = true; };
    for (const type of OPERATOR_MOVES) window.addEventListener(type, notice, { capture: true, passive: true });
    return () => { for (const type of OPERATOR_MOVES) window.removeEventListener(type, notice, { capture: true }); };
  }, []);
  useLayoutEffect(() => {
    const focused = document.activeElement;
    if (!loading && !moved.current && focused instanceof HTMLElement && pager.current?.contains(focused) && ringed(focused)) {
      focused.scrollIntoView?.({ block: "nearest" });
    }
  }, [loading]);
  // A press idles the pager at once, until the pager renders again. `idle` says so only a
  // render later, and a Chromium double-click lands both presses before the router renders
  // the first: each pushed its own history entry. Back frees it too: pressed before the page
  // came, it can leave nothing to render. The router takes the push and the pop together,
  // arrives where it already is (a page it reached by loading, Back or Forward), and renders
  // nothing below it, so a pager waiting for a render ignored every press after.
  const pressed = useRef(false);
  useLayoutEffect(() => { pressed.current = false; });
  useEffect(() => {
    const free = () => { pressed.current = false; };
    window.addEventListener("popstate", free);
    return () => window.removeEventListener("popstate", free);
  }, []);
  const previous = useRef<HTMLButtonElement>(null);
  const next = useRef<HTMLButtonElement>(null);
  const size = layout === "inline" ? "sm" : "default";
  const pageButton = (label: string, to: number, idle: boolean) => (
    <Button ref={to < page ? previous : next} variant="outline" size={size} className="scroll-m-2 aria-disabled:pointer-events-none aria-disabled:opacity-50"
      aria-disabled={idle || undefined} onClick={() => {
        if (idle || pressed.current) return;
        pressed.current = true;
        moved.current = false;
        onPageChange(to);
      }}>
      {label}
    </Button>
  );

  return (
    <div ref={pager} className="flex flex-wrap gap-2">
      {pageButton(t.devices.previous, page - 1, loading || page <= 1)}
      {layout === "inline" && (
        <span className="self-center" aria-live="polite">{!loading && !retry && t.devices.pageOf(page, pages)}</span>
      )}
      {pageButton(t.devices.next, page + 1, loading || page >= pages)}
      {retry && <Button variant="outline" size={size} onClick={event => {
        // Retry disappears as loading starts. Leave its keyboard focus on a permanent control.
        if (event.currentTarget === document.activeElement) (page > 1 ? previous : next).current?.focus();
        moved.current = false;
        retry();
      }}>{inventoryCopy[locale].retry}</Button>}
    </div>
  );
}
