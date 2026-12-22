// A person's standing orders on the Ask page (#1169): the questions they keep, how each stands, its
// findings, and the two things its author can do with it. Under them, for whoever may change feature
// flags, the list of every order in the organization.
//
// What it keeps to:
// - The lists are read when the page opens and after a press, never on a clock: an order runs once a day.
// - Nothing here reads a switch before it asks for a list. The server gives a person what they kept
//   whether or not the switches are on, so the page shows it, without Renew, while one is off.
// - Whether an order has expired is the server's word. What is due is told by the server's clock.
import { useCallback, useEffect, useId, useRef, useState, type RefObject } from "react";
import { Link, useLocation } from "react-router";
import { Button } from "@/components/ui/button";
import { EveryOrder } from "@/features/ask/EveryOrder";
import { Findings } from "@/features/ask/Findings";
import { deleteOrder, isNoRun, readOrders, renewOrder, type Order, type OrderRefused } from "@/features/ask/ordersApi";
import { HELD_BACK, LastAsked, NotRunNow, OrderRefusal, PressTwice, Unread, WhyNot } from "@/features/ask/OrderParts";
import { Untrusted } from "@/features/ask/Untrusted";
import { ANSWERS_KEPT, dateOf, OVERDUE, useListing, usePast, usePress, useSwitchedOff, whenOf, type Listing, type Off } from "@/features/ask/useOrders";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useFlagGate } from "@/features/settings/flagStore";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

/** Where the Keep panel's link goes: the list, with the keyboard's place on its heading. */
export const YOURS = "#standing-orders";

// --- One order --------------------------------------------------------------------------------------

/** When an active order is asked next. Due is counted from its renewal where that came later: before
 *  it, an order that had expired or was paused was not waiting for its turn. */
function Next({ order, skew }: { order: Order; skew: number }) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const from = Math.max(order.nextRunAt, order.renewedAt ?? 0);
  const due = usePast(from, skew);
  const overdue = usePast(from + OVERDUE, skew);
  const when = whenOf(from, locale);
  if (!due) return <>{copy.askedAgain(when)}</>;
  // The server said why it waits, on a line of its own.
  if (isNoRun(order)) return <>{copy.due(when)}</>;
  return <>{overdue ? copy.overdue(when) : `${copy.due(when)} ${copy.oneAtATime}`}</>;
}

/** How an order stands: its state, and until when it lasts. */
function Standing({ order, skew, onHold }: { order: Order; skew: number; onHold: boolean }) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const until = dateOf(order.expiresAt, locale);
  if (order.state === "stopped") {
    return (
      <>
        <p>
          <WhyNot order={order} />
        </p>
        <p>{copy.stoppedNext}</p>
      </>
    );
  }
  return (
    <>
      {order.state === "paused" && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2">
          <WhyNot order={order} />
        </p>
      )}
      {order.expired ? (
        <p>
          {copy.expired(until)} {copy.expiredNext}
        </p>
      ) : (
        <p>
          {order.state === "active" && (onHold ? copy.onHold : <>{copy.active} <Next order={order} skew={skew} /></>)} {copy.lastsUntil(until)}
        </p>
      )}
      {order.state === "active" && !order.expired && !onHold && <NotRunNow order={order} />}
    </>
  );
}

/** A link to a run of the order, while it is kept and Ask is there to show it. */
function RunLink({ runId, ranAt, skew }: { runId: string | null; ranAt: number | null; skew: number }) {
  const { t } = useLocale();
  const gone = usePast(ranAt === null ? null : ranAt + ANSWERS_KEPT, skew);
  const canOpen = useFlagGate("agent") === "on";
  if (!canOpen || gone || runId === null || ranAt === null) return null;
  return (
    <Link className="underline" to={`/ask/${runId}`}>
      {t.ask.showIt}
    </Link>
  );
}

interface CardProps {
  order: Order;
  skew: number;
  onHold: boolean;
  organizationId: string;
  onRenewed: (order: Order) => void;
  onDeleted: (orderId: string) => void;
  /** The server no longer knows it: deleted in another tab, or past its time. */
  onGone: (refused: OrderRefused) => void;
  onReadAgain: () => void;
}

function OrderCard({ order, skew, onHold, organizationId, onRenewed, onDeleted, onGone, onReadAgain }: CardProps) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const id = useId();
  const card = useRef<HTMLLIElement>(null);
  const question = useRef<HTMLHeadingElement>(null);
  const [renewedUntil, setRenewedUntil] = useState<number | null>(null);
  const renewing = usePress();
  const deleting = usePress();
  const busy = renewing.busy || deleting.busy;
  const refused = renewing.refused ?? deleting.refused;
  const gone = useCallback(() => onGone({ word: "no_order", detail: null }), [onGone]);

  function takeRefusal(said: OrderRefused): boolean {
    if (said.word === "no_order") {
      onGone(said);
      return true;
    }
    // A switch went off, or an administrator stopped it meanwhile. Renew goes with either, and the
    // keyboard's place moves to the question.
    if (said.word === "orders_off" || said.word === "agent_off" || said.word === "stopped") handFocus(card.current, question.current);
    if (said.word === "stopped") onReadAgain();
    return false;
  }
  function renew() {
    if (busy) return;
    deleting.forget();
    setRenewedUntil(null);
    renewing.send(
      () => renewOrder(order.id, organizationId),
      (renewed) => {
        setRenewedUntil(renewed.expiresAt);
        onRenewed(renewed);
      },
      takeRefusal
    );
  }
  function remove() {
    if (busy) return;
    renewing.forget();
    setRenewedUntil(null);
    deleting.send(() => deleteOrder(order.id, organizationId), () => onDeleted(order.id), takeRefusal);
  }
  function readAgain() {
    handFocus(card.current, question.current);
    renewing.forget();
    deleting.forget();
    onReadAgain();
  }

  // How the last answer the check passed is named beside a last run that has none of its own.
  const checked = order.lastAnsweredAt !== null && (order.lastRunAt === null || order.lastOutcome !== "answered");
  const pressing = order.state === "paused" || order.expired;
  return (
    <li ref={card} data-order={order.id} className="space-y-3 rounded-lg border bg-card p-4">
      <h3 id={id} ref={question} tabIndex={-1} className="font-medium outline-none">
        <Untrusted text={order.question} />
      </h3>
      <div className="space-y-1.5 text-sm">
        <Standing order={order} skew={skew} onHold={onHold} />
        <p className="text-muted-foreground">
          <LastAsked order={order} link={<RunLink runId={order.lastRunId} ranAt={order.lastRunAt} skew={skew} />} />
          {checked && order.lastAnsweredAt !== null && (
            <>
              {" "}
              {copy.lastChecked(whenOf(order.lastAnsweredAt, locale))}
              {/* Only before its first run is the last checked answer known to be the one it was kept from. */}
              {order.lastRunAt === null && (
                <>
                  {" "}
                  <RunLink runId={order.fromRunId} ranAt={order.lastAnsweredAt} skew={skew} />
                </>
              )}
            </>
          )}
        </p>
      </div>
      <PressTwice label={copy.delete} question={copy.deleteQuestion} doing={copy.deleting} busy={deleting.busy} onYes={remove} about={id}>
        {order.state !== "stopped" && !onHold && (
          <Button size="sm" variant={pressing ? "default" : "outline"} aria-disabled={renewing.busy || undefined} aria-describedby={id} className={HELD_BACK} onClick={renew}>
            {renewing.busy ? copy.renewing : copy.renew}
          </Button>
        )}
      </PressTwice>
      <p role="status" className="text-sm empty:m-0">
        {renewedUntil !== null && copy.renewed(dateOf(renewedUntil, locale))}
      </p>
      {refused && <OrderRefusal refused={refused} onReadAgain={readAgain} />}
      {order.lastRunAt !== null && <Findings orderId={order.id} organizationId={organizationId} lastRunId={order.lastRunId} onGone={gone} />}
    </li>
  );
}

// --- The list ---------------------------------------------------------------------------------------

/** What is off, in the product's own sentences, and what that means for the orders under it. What the
 *  page above has already said is not said again. */
function SwitchedOff({ off }: { off: Off[] }) {
  const { t } = useLocale();
  const copy = t.ask;
  const sentence: Record<Off, string | null> = {
    orders_off: copy.orders.refusals.orders_off,
    agent_off: null,
    ai_off: t.flagGate.areas.ai_features.offDescription,
  };
  return (
    <div className="space-y-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
      {off.map((word) => sentence[word] !== null && <p key={word}>{sentence[word]}</p>)}
      <p>{copy.orders.untilOn}</p>
    </div>
  );
}

interface YoursProps {
  organizationId: string;
  listing: Listing<Order[]>;
  heading: RefObject<HTMLHeadingElement | null>;
  list: RefObject<HTMLElement | null>;
  /** An order was renewed or deleted, or found to be gone. */
  onChanged: () => void;
}

function Yours({ organizationId, listing, heading, list, onChanged }: YoursProps) {
  const { t } = useLocale();
  const copy = t.ask.orders;
  const id = useId();
  const { hash } = useLocation();
  const off = useSwitchedOff();
  const { read, busy, again, change } = listing;
  // What the last press came to, once its order is no longer there to say it.
  const [said, setSaid] = useState<string | null>(null);
  const [missing, setMissing] = useState<OrderRefused | null>(null);

  useEffect(() => {
    if (hash === YOURS) heading.current?.focus();
  }, [hash, heading]);

  const onGone = useCallback(
    (refused: OrderRefused) => {
      handFocus(list.current, heading.current);
      setSaid(null);
      setMissing(refused);
      again();
      onChanged();
    },
    [again, heading, list, onChanged]
  );
  const onDeleted = useCallback(
    (orderId: string) => {
      handFocus(list.current, heading.current);
      setMissing(null);
      setSaid(copy.deleted);
      change((orders) => orders.filter((order) => order.id !== orderId));
      onChanged();
    },
    [change, copy, heading, list, onChanged]
  );
  const onRenewed = useCallback(
    (renewed: Order) => {
      setMissing(null);
      setSaid(null);
      change((orders) => orders.map((order) => (order.id === renewed.id ? renewed : order)));
      onChanged();
    },
    [change, onChanged]
  );

  const none = read.phase === "read" && read.held.length === 0;
  // With a switch off there is something to show only for a person who keeps an order. A list that
  // could not be read is still said to be one.
  if (off.length > 0 && !said && !missing && (none || read.phase === "reading")) return null;
  if (read.phase === "refused" && read.refused.word === "signed_out") return null;
  return (
    <section ref={list} className="max-w-3xl space-y-3 border-t pt-6" aria-labelledby={id}>
      <h2 id={id} ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none">
        {copy.title}
      </h2>
      <p className="text-sm text-muted-foreground">{copy.intro}</p>
      {off.length > 0 && !none && <SwitchedOff off={off} />}
      <p role="status" className="text-sm empty:m-0">
        {said}
      </p>
      {missing && <OrderRefusal refused={missing} />}
      {read.phase === "reading" && <p className="text-sm text-muted-foreground">{copy.reading}</p>}
      {read.phase === "refused" && <Unread words={copy.unread} refused={read.refused} busy={busy} again={again} />}
      {none && off.length === 0 && <p className="text-sm">{copy.none}</p>}
      {read.phase === "read" && read.held.length > 0 && (
        <ul className="space-y-3">
          {read.held.map((order) => (
            <OrderCard
              key={order.id}
              order={order}
              skew={read.skew}
              onHold={off.length > 0}
              organizationId={organizationId}
              onRenewed={onRenewed}
              onDeleted={onDeleted}
              onGone={onGone}
              onReadAgain={again}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

/** Both lists. The caller keys it by the account and the organization, so a change of either starts it empty. */
export function StandingOrders({ organizationId }: { organizationId: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const list = useRef<HTMLElement>(null);
  const seesEvery = useHasPermission(PERMISSIONS.FEATURE_FLAG_WRITE);
  // Each list is read again after a press in the other: one order can stand in both.
  const [changes, setChanges] = useState(0);
  const onChanged = useCallback(() => setChanges((held) => held + 1), []);
  const load = useCallback((signal: AbortSignal) => readOrders(organizationId, signal), [organizationId]);
  // A new answer can take away the order, or the button, that the keyboard is on.
  const before = useCallback((orders: Order[]) => {
    const card = document.activeElement?.closest<HTMLElement>("[data-order]");
    if (!card || !orders.some((order) => order.id === card.dataset.order)) handFocus(list.current, heading.current);
  }, []);
  const listing = useListing(load, before);

  return (
    <>
      <Yours organizationId={organizationId} listing={listing} heading={heading} list={list} onChanged={onChanged} />
      {seesEvery && <EveryOrder organizationId={organizationId} changes={changes} onStopped={listing.again} />}
    </>
  );
}
