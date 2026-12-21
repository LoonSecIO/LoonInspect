import { useEffect, useLayoutEffect, useRef } from "react";
import { useLocation, useSearchParams } from "react-router";

/** The operator's place on a Mac's page, held in its address so Back, Forward, "Back to results", a reload
 *  and a pasted link bring it back: Device history's timeline page and picked observation (#1196), and the
 *  installed apps' order (#1163). A bare `page` or `sort` would read as a list's; the history Period's
 *  `historyDays` is the naming precedent. A value that cannot be read is absent. */
export const HISTORY_PAGE = "historyPage";
export const HISTORY_POINT = "historyPoint";
export const APPS_ORDER = "appsOrder";

/** A whole number from 1 up, in digits alone; it goes into the request as written. Anything else is page 1. */
export const readHistoryPage = (raw: string | null) => (raw !== null && /^[1-9]\d{0,5}$/.test(raw) ? Number(raw) : 1);
/** The API's own `point` id, which it takes at up to 40 characters. Anything else is no observation picked. */
export const readHistoryPoint = (raw: string | null) => (raw !== null && /^[\w:-]{1,40}$/.test(raw) ? raw : null);

/**
 * The page's address, and one write to it for one press. The write keeps every other parameter and the
 * entry's own state, which holds "Back to results"; a press that would leave the address as it is writes
 * nothing. Only an operator's press may call it: never a mount, never a read arriving.
 *
 * A press writes once until the address it wrote has rendered. The router renders a write a moment later,
 * and a second press landing before that (a double-click) would write again from the same address: a second
 * entry for one move. A render of the caller's own state in between does not count, only the entry's. Back
 * frees it too: pressed before the write rendered, it brings the router back to where it already was, the
 * entry is the same one, and a control waiting for a new entry would ignore every press after.
 */
export function usePlace() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const pressed = useRef(false);
  useLayoutEffect(() => {
    pressed.current = false;
  }, [location.key]);
  useEffect(() => {
    const free = () => {
      pressed.current = false;
    };
    window.addEventListener("popstate", free);
    return () => window.removeEventListener("popstate", free);
  }, []);
  const write = (change: (next: URLSearchParams) => void, replace = false) => {
    if (pressed.current) return;
    const next = new URLSearchParams(params);
    change(next);
    if (next.toString() === params.toString()) return;
    pressed.current = true;
    setParams(next, { replace, state: location.state });
  };
  return [params, write] as const;
}
