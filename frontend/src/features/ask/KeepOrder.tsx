// Under an answer (#1169): keep its question as a standing order.
//
// A press sends the run's id and nothing else. The question, the permissions it was read with and the
// first answer are the server's to take from that run.
import { useCallback, useId, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import type { AgentRun } from "@/features/ask/api";
import { keepOrder, readOrders, type Order, type OrderRefusalWord } from "@/features/ask/ordersApi";
import { HELD_BACK, OrderRefusal } from "@/features/ask/OrderParts";
import { YOURS } from "@/features/ask/StandingOrders";
import { KEPT_WITHIN, ORDERS_FLAG, useListing, usePast, usePress, whenOf } from "@/features/ask/useOrders";
import { useFlagGate } from "@/features/settings/flagStore";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

/** The refusals a second press on this answer would get again, whatever changes meanwhile. */
const FOR_GOOD: ReadonlySet<OrderRefusalWord> = new Set<OrderRefusalWord>([
  "too_old",
  "already_kept",
  "no_run",
  "not_answered",
  "permissions_lowered",
]);
/** The refusals that the list of one's orders has more to say about. */
const SEE_LIST: ReadonlySet<OrderRefusalWord> = new Set<OrderRefusalWord>(["already_kept", "person_limit", "organization_limit"]);

interface KeepOrderProps {
  /** A run that ended with a checked answer. */
  run: AgentRun;
  organizationId: string;
  /** The server's clock minus this browser's, in milliseconds. */
  skew: number;
}

export function KeepOrder({ run, organizationId, skew }: KeepOrderProps) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const id = useId();
  const off = useFlagGate(ORDERS_FLAG) === "off";
  const box = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const yours = useRef<HTMLAnchorElement>(null);
  const [kept, setKept] = useState<Order | null>(null);
  const { busy, refused, send, forget } = usePress();
  const load = useCallback((signal: AbortSignal) => readOrders(organizationId, signal), [organizationId]);
  const { read, again } = useListing(load);
  const ended = Date.parse(run.endedAt ?? "");
  const tooOld = usePast(Number.isNaN(ended) ? null : ended + KEPT_WITHIN, skew);

  // The button is gone once the question is kept. Where the press handed the keyboard's place to the
  // heading, which stays, it comes to rest on the link that took the button's place.
  useLayoutEffect(() => {
    if (kept && heading.current && document.activeElement === heading.current) yours.current?.focus();
  }, [kept]);

  function keep() {
    send(
      () => keepOrder(run.id, organizationId),
      (order) => {
        handFocus(box.current, heading.current);
        setKept(order);
      },
      ({ word }) => {
        if (FOR_GOOD.has(word) || word === "orders_off" || word === "agent_off") handFocus(box.current, heading.current);
        return false;
      }
    );
  }
  function readAgain() {
    handFocus(box.current, heading.current);
    forget();
    again();
  }

  const orders = read.phase === "read" ? read.held : [];
  // Kept from this very run, or this run is one that an order of theirs made.
  const isKept = orders.some((order) => order.fromRunId === run.id || order.lastRunId === run.id);
  // An older run of an order names no order. Too old to be kept itself, it is still that question.
  const sameQuestion = orders.some((order) => order.question === run.question);

  // Off, the page offers nothing. A press that found it off keeps the sentence it was answered with.
  if (off && !refused && !kept) return null;
  // Too old to keep: what to say of it depends on the list.
  if (tooOld && !kept && !refused && read.phase === "reading") return null;

  const seeYours = (
    <Link ref={yours} className="inline-block underline" to={`/ask${YOURS}`}>
      {copy.seeYours}
    </Link>
  );
  let body;
  if (kept) {
    body = seeYours;
  } else if (isKept || (tooOld && sameQuestion)) {
    body = (
      <>
        <p>{copy.isKept}</p>
        {seeYours}
      </>
    );
  } else if (tooOld && !refused) {
    body = <p>{copy.refusals.too_old}</p>;
  } else {
    const offered = !off && !tooOld && !(refused && FOR_GOOD.has(refused.word));
    body = (
      <>
        {offered && (
          <>
            <p className="text-muted-foreground">{copy.keepIntro}</p>
            <Button aria-disabled={busy || undefined} className={HELD_BACK} onClick={keep}>
              {busy ? copy.keeping : copy.keep}
            </Button>
          </>
        )}
        {refused && <OrderRefusal refused={refused} onReadAgain={readAgain} />}
        {refused && SEE_LIST.has(refused.word) && seeYours}
      </>
    );
  }
  return (
    <section ref={box} className="space-y-3 rounded-lg border bg-card p-4 text-sm" aria-labelledby={id}>
      <h3 id={id} ref={heading} tabIndex={-1} className="font-semibold outline-none">
        {copy.keepTitle}
      </h3>
      <p role="status" className="empty:m-0">
        {kept && copy.kept(whenOf(kept.nextRunAt, locale))}
      </p>
      {body}
    </section>
  );
}
