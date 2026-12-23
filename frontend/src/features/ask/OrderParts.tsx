// The parts the orders' lists share (#1169): a refusal, a list that could not be read, why an order
// is not active, how it was last asked, and a press that asks once more.
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { ownWord } from "@/features/ask/copy";
import { isNoRun, isUnclear, type ListedOrder, type Order, type OrderRefused } from "@/features/ask/ordersApi";
import { Untrusted } from "@/features/ask/Untrusted";
import { whenOf } from "@/features/ask/useOrders";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

/** The refusals the orders' routes share with the Ask page's, in the Ask page's own words. */
const SHARED = new Set(["agent_off", "ai_off", "permissions_lowered"]);

/** A button that a press leaves in its place: marked as unavailable while its request is out, and
 *  still in the tab order, so the keyboard's place on it is not lost. */
export const HELD_BACK = "aria-disabled:cursor-not-allowed aria-disabled:opacity-50";

/** What a route refused with: the page's sentence for a word it knows, else the server's as written. */
export function OrderRefusal({ refused, onReadAgain }: { refused: OrderRefused; onReadAgain?: () => void }) {
  const { t, locale } = useLocale();
  const copy = t.ask;
  const canSwitchFlags = useHasPermission(PERMISSIONS.FEATURE_FLAG_WRITE);
  const canOpenSettings = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const { word, detail } = refused;
  if (word === "signed_out") return null;

  const known =
    word === "no_reply"
      ? copy.orders.noReply
      : word === "failed"
        ? copy.orders.failed
        : (ownWord(copy.orders.refusals, word) ?? (SHARED.has(word) ? ownWord(copy.refusals, word) : undefined));
  const off = word === "orders_off" || word === "agent_off" || word === "ai_off";
  return (
    <div role="alert" className="space-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
      <p>{known ?? (detail ? <Untrusted text={detail} lang={locale === "en" ? undefined : "en"} /> : copy.refusedNoReason)}</p>
      {word === "organization_changed" && (
        <Button size="sm" variant="outline" onClick={() => window.location.reload()}>
          {t.errors.reload}
        </Button>
      )}
      {off && canSwitchFlags && (
        <Link className="mr-4 underline" to="/settings/feature-flags">
          {t.flagGate.featureFlagsLink}
        </Link>
      )}
      {word === "ai_off" && canOpenSettings && (
        <Link className="underline" to="/settings/data-sharing">
          {copy.openDataSharing}
        </Link>
      )}
      {isUnclear(refused) && onReadAgain && (
        <Button size="sm" variant="outline" onClick={onReadAgain}>
          {copy.orders.readAgain}
        </Button>
      )}
      {word === "failed" && (
        <Link className="ml-4 underline" to="/settings/support">
          {copy.openSupport}
        </Link>
      )}
    </div>
  );
}

/** A list that could not be read says so, and never reads as an empty one. */
export function Unread({ words, refused, busy, again }: { words: string; refused: OrderRefused; busy: boolean; again: () => void }) {
  const { t } = useLocale();
  if (refused.word === "signed_out") return null;
  // Another organization now: reading this one's list again would be refused the same way.
  if (refused.word === "organization_changed") return <OrderRefusal refused={refused} />;
  return (
    <div className="space-y-2 text-sm">
      <p role="status" className="flex flex-wrap items-center gap-3">
        {words}
        <Button size="sm" variant="outline" aria-disabled={busy || undefined} className={HELD_BACK} onClick={() => !busy && again()}>
          {t.ask.checkAgain}
        </Button>
      </p>
      {!isUnclear(refused) && <OrderRefusal refused={refused} />}
    </div>
  );
}

/** Why an order is paused or stopped: German by the word, else the server's sentence beside it. */
export function WhyNot({ order }: { order: Order | ListedOrder }) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const known = ownWord(copy.reasons, order.stateReason);
  if (known) return <>{known}</>;
  if (order.stateLabel) return <Untrusted text={order.stateLabel} lang={locale === "en" ? undefined : "en"} />;
  return <>{order.state === "stopped" ? copy.stopped : copy.paused}</>;
}

/** The sentence of a last outcome that no run wrote, on a line of its own: it says why the order is
 *  waiting now, and nothing about the day it was last asked. Null for how a run ended. */
export function NotRunNow({ order }: { order: Order | ListedOrder }) {
  const { t, locale } = useLocale();
  if (!isNoRun(order)) return null;
  const known = ownWord(t.ask.orders.outcomes, order.lastOutcome);
  return <p>{known ?? <Untrusted text={order.lastOutcomeLabel ?? order.lastOutcome ?? ""} lang={locale === "en" ? undefined : "en"} />}</p>;
}

/** When an order was last asked, and how that run ended. Never with a word that run did not write. */
export function LastAsked({ order, link }: { order: Order | ListedOrder; link?: ReactNode }) {
  const { t, locale } = useLocale();
  const copy = t.ask;
  if (order.lastRunAt === null) return <span>{copy.orders.notAskedAgain}</span>;
  const when = whenOf(order.lastRunAt, locale);
  const own = ownWord(copy.outcomeWords, order.lastOutcome);
  const ended = own ?? order.lastOutcomeLabel ?? order.lastOutcome;
  return (
    <span>
      {isNoRun(order) || !ended ? (
        copy.orders.lastAsked(when)
      ) : (
        <>
          {copy.orders.lastAskedEnded(when)} {own ?? <Untrusted text={ended} lang={locale === "en" ? undefined : "en"} />}
        </>
      )}
      {link && <> {link}</>}
    </span>
  );
}

interface PressTwiceProps {
  label: string;
  /** What the second press asks, in place of the first button. */
  question: string;
  /** The second button while its request is out. */
  doing: string;
  busy: boolean;
  onYes: () => void;
  /** The id of what the press is about, so a list's buttons do not all read the same. */
  about: string;
  /** Buttons beside the first, which go while the question stands. */
  children?: ReactNode;
}

/** A press that cannot be taken back asks once more, in its own place. The keyboard is put on Cancel
 *  and not on the second button, so a key held down cannot answer for the person. */
export function PressTwice({ label, question, doing, busy, onYes, about, children }: PressTwiceProps) {
  const { t } = useLocale();
  const [asking, setAsking] = useState(false);
  const id = useId();
  const place = useRef<HTMLDivElement>(null);
  const next = useRef<HTMLButtonElement>(null);
  // The button that was pressed is gone now. Where its press handed the keyboard's place to this
  // box, which stays, it comes to rest on what took the button's place.
  useLayoutEffect(() => {
    if (place.current && document.activeElement === place.current) next.current?.focus();
  }, [asking]);
  function turn(to: boolean) {
    handFocus(place.current, place.current);
    setAsking(to);
  }

  return (
    <div
      ref={place}
      tabIndex={-1}
      role={asking ? "group" : undefined}
      aria-labelledby={asking ? id : undefined}
      className="flex flex-wrap items-center gap-3 outline-none"
    >
      {asking ? (
        <>
          <p id={id} className="w-full text-sm">
            {question}
          </p>
          <Button size="sm" variant="destructive" aria-disabled={busy || undefined} aria-describedby={about} className={HELD_BACK} onClick={onYes}>
            {busy ? doing : label}
          </Button>
          <Button ref={next} size="sm" variant="outline" disabled={busy} onClick={() => turn(false)}>
            {t.ask.orders.cancel}
          </Button>
        </>
      ) : (
        <>
          {children}
          <Button ref={next} size="sm" variant="outline" aria-describedby={about} onClick={() => turn(true)}>
            {label}
          </Button>
        </>
      )}
    </div>
  );
}
