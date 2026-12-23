// What the orders' components share (#1169): which switches are off, a list read from the server, a
// press that sends one request, and moments told by the server's clock.
import { useCallback, useEffect, useRef, useState } from "react";
import { orderRefusalOf, type OrderRefused, type Timed } from "@/features/ask/ordersApi";
import { useFeatureFlagStore, useFlagGate } from "@/features/settings/flagStore";
import type { Locale } from "@/i18n/LocaleContext";

/** The switch of standing orders, as the server's registry names it. */
export const ORDERS_FLAG = "agent_standing_orders";

const MINUTE = 60 * 1000;
/** An answer older than this can no longer be kept (`orders.KEPT_WITHIN`). */
export const KEPT_WITHIN = 15 * MINUTE;
/** A run and its answer go this long after it was asked (`runs.RETENTION_DAYS`). */
export const ANSWERS_KEPT = 30 * 24 * 60 * MINUTE;
/** An order still due after this long is waiting for more than its turn. */
export const OVERDUE = 60 * MINUTE;

/** The switches a kept question needs, in the order the server asks them, by the refusal each has. */
export type Off = "orders_off" | "agent_off" | "ai_off";

/** Which of them this session read as off. A switch that could not be read is not one of them: the
 *  server decides then, on the press. */
export function useSwitchedOff(): Off[] {
  const orders = useFlagGate(ORDERS_FLAG);
  const agent = useFlagGate("agent");
  const ai = useFlagGate("ai_features");
  const off: Off[] = [];
  if (orders === "off") off.push("orders_off");
  if (agent === "off") off.push("agent_off");
  if (ai === "off") off.push("ai_off");
  return off;
}

/** The server said a switch is off that this session had read as on. That one answer is written down;
 *  the flags are not read again, since a reload empties the page while it lasts. `ai_off` can also
 *  mean the consent, which is no flag, so it changes nothing here. */
export function noteSwitchedOff({ word }: OrderRefused): void {
  const key = word === "orders_off" ? ORDERS_FLAG : word === "agent_off" ? "agent" : null;
  if (key) useFeatureFlagStore.getState().apply({ key, label: "", description: "", enabled: false });
}

export type ListRead<T> =
  | { phase: "reading" }
  /** `skew` is the server's clock minus this browser's, in milliseconds. */
  | { phase: "read"; held: T; skew: number }
  | { phase: "refused"; refused: OrderRefused };

export interface Listing<T> {
  read: ListRead<T>;
  /** A read is out. What was held stays shown until it answers. */
  busy: boolean;
  /** Read it again now. A read that is out is dropped for this one. */
  again: () => void;
  /** Change what is held, after a press the server answered. */
  change: (to: (held: T) => T) => void;
}

/** A list, read when its component is first drawn and again on `again`. It is never read on a clock.
 *  `load` is stable for as long as it reads the same list. `before` is given the answer to an `again`
 *  right before it is drawn, while what it replaces is still there, and may move the keyboard's place. */
export function useListing<T>(load: (signal: AbortSignal) => Promise<Timed<T>>, before?: (held: T) => void): Listing<T> {
  const [read, setRead] = useState<ListRead<T>>({ phase: "reading" });
  const [round, setRound] = useState(0);
  const [busy, setBusy] = useState(true);
  const leave = useRef(before);
  useEffect(() => {
    leave.current = before;
  }, [before]);

  useEffect(() => {
    const leaving = new AbortController();
    load(leaving.signal).then(
      ({ held, serverTime }) => {
        if (leaving.signal.aborted) return;
        if (round > 0) leave.current?.(held);
        setBusy(false);
        setRead({ phase: "read", held, skew: serverTime === null ? 0 : serverTime - Date.now() });
      },
      (error: unknown) => {
        if (leaving.signal.aborted) return;
        setBusy(false);
        setRead({ phase: "refused", refused: orderRefusalOf(error) });
      }
    );
    return () => leaving.abort();
  }, [load, round]);

  const again = useCallback(() => {
    setBusy(true);
    setRound((held) => held + 1);
  }, []);
  const change = useCallback((to: (held: T) => T) => setRead((now) => (now.phase === "read" ? { ...now, held: to(now.held) } : now)), []);
  return { read, busy, again, change };
}

export interface Press {
  /** The request is out. A second press sends nothing. */
  busy: boolean;
  refused: OrderRefused | null;
  /** Send one request. `done` runs only while the component is still there. */
  send: <T>(request: () => Promise<T>, done: (answer: T) => void, onRefused?: (refused: OrderRefused) => boolean) => void;
  forget: () => void;
}

/** One press, one request. `onRefused` sees a refusal first, and returns true when it has taken it elsewhere. */
export function usePress(): Press {
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<OrderRefused | null>(null);
  const out = useRef(false);
  const live = useRef(false);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const send = useCallback<Press["send"]>((request, done, onRefused) => {
    if (out.current) return;
    out.current = true;
    setBusy(true);
    setRefused(null);
    request()
      .then(
        (answer) => {
          if (live.current) done(answer);
        },
        (error: unknown) => {
          const said = orderRefusalOf(error);
          if (live.current && !onRefused?.(said)) setRefused(said);
          noteSwitchedOff(said);
        }
      )
      .finally(() => {
        out.current = false;
        if (live.current) setBusy(false);
      });
  }, []);
  const forget = useCallback(() => setRefused(null), []);
  return { busy, refused, send, forget };
}

/** Whether the server's clock has passed `at`. Drawn again once, at that moment: nothing ticks. */
export function usePast(at: number | null, skew: number): boolean {
  const [now, setNow] = useState(() => Date.now());
  const past = at !== null && now + skew > at;
  useEffect(() => {
    if (at === null || past) return;
    // `now` may be from a while ago, so the wait is counted from the clock. A timer holds at most
    // 2^31 ms, which is longer than any moment asked for here is away.
    const timer = window.setTimeout(() => setNow(Date.now()), Math.min(Math.max(0, at - skew - Date.now()) + 1, 2 ** 31 - 1));
    return () => window.clearTimeout(timer);
  }, [at, skew, past]);
  return past;
}

/** A time and a day as this page writes them everywhere, in the reader's language. */
export const whenOf = (at: number, locale: Locale) => new Date(at).toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
export const dateOf = (at: number, locale: Locale) => new Date(at).toLocaleDateString(locale, { dateStyle: "medium" });
