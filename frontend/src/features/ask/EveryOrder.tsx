// Every standing order in the organization, for whoever may change feature flags (#1169): who kept
// each, its question, its state and how it last ended, and a stop. Its answers and its findings are
// its author's alone: the server sends none here and the page reads none (`ordersApi.ts`).
//
// It is folded, and the server is asked only once it is opened, and again each time it is.
import { useCallback, useId, useRef, useState } from "react";
import { readEveryOrder, stopOrder, type ListedOrder, type OrderRefused } from "@/features/ask/ordersApi";
import { LastAsked, NotRunNow, OrderRefusal, PressTwice, Unread, WhyNot } from "@/features/ask/OrderParts";
import { Untrusted } from "@/features/ask/Untrusted";
import { dateOf, useListing, usePress, useSwitchedOff } from "@/features/ask/useOrders";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

interface RowProps {
  order: ListedOrder;
  onHold: boolean;
  organizationId: string;
  onStopped: (order: ListedOrder) => void;
  onGone: (refused: OrderRefused) => void;
  onReadAgain: () => void;
}

function Row({ order, onHold, organizationId, onStopped, onGone, onReadAgain }: RowProps) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const id = useId();
  const row = useRef<HTMLLIElement>(null);
  const question = useRef<HTMLParagraphElement>(null);
  const [stopped, setStopped] = useState(false);
  const press = usePress();
  const until = dateOf(order.expiresAt, locale);
  const live = order.state === "active" && !order.expired;

  function stop() {
    press.send(
      () => stopOrder(order.id, organizationId),
      (answer) => {
        // The buttons go now. The keyboard's place stays on the order they were about.
        handFocus(row.current, question.current);
        setStopped(true);
        onStopped(answer);
      },
      (refused) => {
        if (refused.word !== "no_order_here") return false;
        onGone(refused);
        return true;
      }
    );
  }
  function readAgain() {
    handFocus(row.current, question.current);
    press.forget();
    onReadAgain();
  }

  return (
    <li ref={row} data-order={order.id} className="space-y-2 rounded-md border bg-card p-3 text-sm">
      <p id={id} ref={question} tabIndex={-1} className="font-medium outline-none">
        <Untrusted text={order.question} />
      </p>
      <p className="text-muted-foreground">
        {copy.keptBy} <Untrusted text={order.author} />
      </p>
      <div className="space-y-1">
        {order.state !== "active" && (
          <p>
            <WhyNot order={order} />
          </p>
        )}
        {order.state !== "stopped" && (
          <p>
            {live && (onHold ? copy.onHold : copy.active)} {order.expired ? copy.expired(until) : copy.lastsUntil(until)}
          </p>
        )}
        {live && !onHold && <NotRunNow order={order} />}
        <p className="text-muted-foreground">
          <LastAsked order={order} />
        </p>
      </div>
      {order.state !== "stopped" && (
        <PressTwice label={t.ask.stop} question={copy.stopQuestion} doing={t.ask.stopping} busy={press.busy} onYes={stop} about={id} />
      )}
      <p role="status" className="sr-only">
        {stopped && copy.stopDone}
      </p>
      {press.refused && <OrderRefusal refused={press.refused} onReadAgain={readAgain} />}
    </li>
  );
}

interface EveryOrderProps {
  organizationId: string;
  /** Counts the changes made in the person's own list, so this one is read again after each. */
  changes: number;
  onStopped: () => void;
}

function Every({ organizationId, changes, onStopped }: EveryOrderProps) {
  const copy = useLocale().t.ask.orders;
  const box = useRef<HTMLDivElement>(null);
  const top = useRef<HTMLParagraphElement>(null);
  const onHold = useSwitchedOff().length > 0;
  const [missing, setMissing] = useState<OrderRefused | null>(null);
  const load = useCallback(
    async (signal: AbortSignal) => ({ held: await readEveryOrder(organizationId, signal), serverTime: null }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- a change in the other list is a reason to read again
    [organizationId, changes]
  );
  const { read, busy, again, change } = useListing(load, (orders) => {
    const row = document.activeElement?.closest<HTMLElement>("[data-order]");
    if (!row || !orders.some((order) => order.id === row.dataset.order)) handFocus(box.current, top.current);
  });
  const stopped = useCallback(
    (answer: ListedOrder) => {
      setMissing(null);
      change((orders) => orders.map((order) => (order.id === answer.id ? answer : order)));
      onStopped();
    },
    [change, onStopped]
  );
  const gone = useCallback(
    (refused: OrderRefused) => {
      handFocus(box.current, top.current);
      setMissing(refused);
      again();
    },
    [again]
  );

  return (
    <div ref={box} className="space-y-3 border-t px-4 py-3">
      <p ref={top} tabIndex={-1} className="text-sm text-muted-foreground outline-none">
        {copy.everyIntro}
      </p>
      {missing && <OrderRefusal refused={missing} />}
      {read.phase === "reading" && <p className="text-sm text-muted-foreground">{copy.everyReading}</p>}
      {read.phase === "refused" && <Unread words={copy.everyUnread} refused={read.refused} busy={busy} again={again} />}
      {read.phase === "read" && read.held.length === 0 && <p className="text-sm">{copy.everyNone}</p>}
      {read.phase === "read" && read.held.length > 0 && (
        <ul className="space-y-2">
          {read.held.map((order) => (
            <Row key={order.id} order={order} onHold={onHold} organizationId={organizationId} onStopped={stopped} onGone={gone} onReadAgain={again} />
          ))}
        </ul>
      )}
    </div>
  );
}

/** Drawn only for a person who holds the permission, which its caller asks. */
export function EveryOrder(props: EveryOrderProps) {
  const copy = useLocale().t.ask.orders;
  const [open, setOpen] = useState(false);
  return (
    <details className="max-w-3xl rounded-lg border" onToggle={(event) => event.target === event.currentTarget && setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium">{copy.everyTitle}</summary>
      {open && <Every {...props} />}
    </details>
  );
}
