// An order's findings on the Ask page (#1169): what differed between two checked answers to one question.
//
// A changed value and an answer that was only put differently are two things, and they never share a
// place (ruled 2026-12-20). A finding that holds a change stands in the list by its day and is counted
// by its changed values alone. One that holds none is folded into one line under the list, which says
// that no value changed.
//
// Every string of a finding is drawn by `Untrusted`. The only link is to the whole answer, built from
// a run's id that was checked to be one.
import { useCallback, useId, useRef } from "react";
import { Link } from "react-router";
import { ownWord } from "@/features/ask/copy";
import { orderRefusalOf, readFindings, type Change, type Finding, type How, type Stated } from "@/features/ask/ordersApi";
import { Unread } from "@/features/ask/OrderParts";
import { Untrusted } from "@/features/ask/Untrusted";
import { ANSWERS_KEPT, useListing, usePast, whenOf } from "@/features/ask/useOrders";
import { useFlagGate } from "@/features/settings/flagStore";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

type Whole = Extract<Finding, { withheld: false }>;

/** The way to a whole answer: its link while it is kept, and a sentence once it is not. Nothing while
 *  Ask is off or cannot be read, since the server or the page refuses it then. */
function WholeAnswer({ finding, skew }: { finding: Whole; skew: number }) {
  const copy = useLocale().t.ask.orders;
  const gone = usePast(finding.createdAt + ANSWERS_KEPT, skew);
  const canOpen = useFlagGate("agent") === "on";
  if (gone) return <p className="text-muted-foreground">{copy.answerGone}</p>;
  if (!canOpen || finding.runId === null) return null;
  return (
    <Link className="inline-block underline" to={`/ask/${finding.runId}`}>
      {copy.wholeAnswer}
    </Link>
  );
}

/** The model that wrote the later answer. */
function ReadBy({ finding }: { finding: Whole }) {
  const { t } = useLocale();
  const provider = ownWord(t.ai.providerLabels, finding.provider);
  if (finding.provider === null && finding.model === null) return null;
  return (
    <p className="text-xs text-muted-foreground">
      {provider ?? (finding.provider !== null && <Untrusted text={finding.provider} />)}
      {finding.provider !== null && finding.model !== null && " · "}
      {finding.model !== null && <Untrusted text={finding.model} mono />}
    </p>
  );
}

/** What one answer stated at a place: a value, or several where two records share the place's name. */
function Side({ stated }: { stated: Stated[] }) {
  const { t } = useLocale();
  return (
    <ul className="space-y-1">
      {stated.map((side, index) => (
        <li key={index}>
          <Untrusted text={String(side.value)} boxed mono />
          {side.coverage.length > 0 && (
            <div className="mt-1 text-xs">
              <span className="text-muted-foreground">{t.ask.zeroLeavesOut}</span>{" "}
              {side.coverage.map(([field, value]) => (
                <span key={field} className="mr-2">
                  <Untrusted text={field} mono /> <Untrusted text={String(value)} boxed mono />
                </span>
              ))}
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

/** One place where the answers differ. A place stated one of the two times has one value and no
 *  "before" or "after": the sentence over its group says which time. */
function Difference({ change }: { change: Change }) {
  const { t } = useLocale();
  const copy = t.ask;
  const both = change.how === "changed" || change.how === "ambiguous";
  const ran = [...new Set([...change.before, ...change.after].map((side) => side.ran).filter((text) => text !== null))];
  return (
    <li className="rounded-md border bg-card p-3 text-sm">
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-1.5">
        <dt className="text-muted-foreground">{copy.record}</dt>
        <dd className="font-medium">
          <Untrusted text={change.record} />
        </dd>
        <dt className="text-muted-foreground">{copy.field}</dt>
        <dd>
          <Untrusted text={change.field} mono />
        </dd>
        {both ? (
          <>
            <dt className="text-muted-foreground">{copy.orders.before}</dt>
            <dd>
              <Side stated={change.before} />
            </dd>
            <dt className="text-muted-foreground">{copy.orders.after}</dt>
            <dd>
              <Side stated={change.after} />
            </dd>
          </>
        ) : (
          <>
            <dt className="text-muted-foreground">{copy.value}</dt>
            <dd>
              <Side stated={change.how === "now_stated" ? change.after : change.before} />
            </dd>
          </>
        )}
        <dt className="text-muted-foreground">{copy.orders.readWith}</dt>
        <dd className="text-xs">
          <Untrusted text={change.tool} mono />
          {ran.map((text) => (
            <span key={text} className="ml-2">
              <Untrusted text={text} mono />
            </span>
          ))}
        </dd>
      </dl>
    </li>
  );
}

/** The differences that are not a change of a value, each kind under its own sentence. */
function Lesser({ changes }: { changes: Change[] }) {
  const copy = useLocale().t.ask.orders;
  const groups: [How, string][] = [
    ["now_stated", copy.nowStated],
    ["no_longer_stated", copy.noLongerStated],
    ["ambiguous", copy.ambiguous],
  ];
  return groups.map(([how, words]) => {
    const here = changes.filter((change) => change.how === how);
    if (here.length === 0) return null;
    return (
      <div key={how} className="space-y-1.5">
        <p className="text-muted-foreground">{words}</p>
        <ul className="space-y-2">
          {here.map((change, index) => (
            <Difference key={index} change={change} />
          ))}
        </ul>
      </div>
    );
  });
}

function Changed({ finding, skew, open }: { finding: Whole; skew: number; open: boolean }) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const changed = finding.changes.filter((change) => change.how === "changed");
  const lesser = finding.changes.filter((change) => change.how !== "changed");
  return (
    <details open={open} className="rounded-md border">
      <summary className="cursor-pointer px-3 py-2 font-medium">{copy.changed(whenOf(finding.createdAt, locale), changed.length)}</summary>
      <div className="space-y-2 border-t p-3">
        <ul className="space-y-2">
          {changed.map((change, index) => (
            <Difference key={index} change={change} />
          ))}
        </ul>
        {lesser.length > 0 && (
          <details>
            <summary className="cursor-pointer text-muted-foreground">{copy.alsoDifferent(lesser.length)}</summary>
            <div className="mt-2 space-y-3">
              <Lesser changes={lesser} />
            </div>
          </details>
        )}
        <ReadBy finding={finding} />
        <WholeAnswer finding={finding} skew={skew} />
      </div>
    </details>
  );
}

/** Every finding in which no value changed, folded into one line. */
function StatedDifferently({ findings, skew }: { findings: Whole[]; skew: number }) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  if (findings.length === 0) return null;
  return (
    <details className="rounded-md border border-dashed">
      <summary className="cursor-pointer px-3 py-2 text-muted-foreground">{copy.statedDifferently(findings.length)}</summary>
      <div className="space-y-3 border-t border-dashed p-3">
        <p className="text-muted-foreground">{copy.statedDifferentlyNote}</p>
        {findings.map((finding) => (
          <section key={finding.id} className="space-y-2">
            <h5 className="font-medium">{whenOf(finding.createdAt, locale)}</h5>
            <Lesser changes={finding.changes} />
            <ReadBy finding={finding} />
            <WholeAnswer finding={finding} skew={skew} />
          </section>
        ))}
      </div>
    </details>
  );
}

interface FindingsProps {
  orderId: string;
  organizationId: string;
  /** The order's last run. A new one may have left a finding, so the list is read again. */
  lastRunId: string | null;
  onGone: () => void;
}

export function Findings({ orderId, organizationId, lastRunId, onGone }: FindingsProps) {
  const { t, locale } = useLocale();
  const copy = t.ask.orders;
  const id = useId();
  const box = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const load = useCallback(
    async (signal: AbortSignal) => {
      try {
        return await readFindings(orderId, organizationId, signal);
      } catch (error) {
        // Deleted somewhere else since the list was read: the list is told, and drops the order.
        if (!signal.aborted && orderRefusalOf(error).word === "no_order") onGone();
        throw error;
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- a new last run is a reason to read again
    [orderId, organizationId, lastRunId, onGone]
  );
  const { read, busy, again } = useListing(load, () => handFocus(box.current, heading.current));

  const listed = read.phase === "read" ? read.held : [];
  const skew = read.phase === "read" ? read.skew : 0;
  const differently = listed.filter((finding): finding is Whole => !finding.withheld && finding.kind === "stated_differently");
  const rest = listed.filter((finding) => finding.withheld || finding.kind !== "stated_differently");
  const newest = rest.find((finding) => !finding.withheld && finding.kind === "changed");
  return (
    <section ref={box} className="space-y-2 border-t pt-3 text-sm" aria-labelledby={id}>
      <h4 id={id} ref={heading} tabIndex={-1} className="font-medium outline-none">
        {copy.findings}
      </h4>
      {read.phase === "reading" && <p className="text-muted-foreground">{copy.readingFindings}</p>}
      {read.phase === "refused" && <Unread words={copy.findingsUnread} refused={read.refused} busy={busy} again={again} />}
      {read.phase === "read" && listed.length === 0 && <p className="text-muted-foreground">{copy.noFindings}</p>}
      {rest.map((finding) => {
        const when = whenOf(finding.createdAt, locale);
        if (finding.withheld) {
          return (
            <div key={finding.id} className="rounded-md border px-3 py-2">
              <p className="font-medium">{copy.withheld(when)}</p>
              <p className="text-muted-foreground">{copy.withheldNote}</p>
            </div>
          );
        }
        if (finding.kind === "not_compared") {
          return (
            <div key={finding.id} className="space-y-1 rounded-md border px-3 py-2">
              <p className="font-medium">{copy.notCompared(when)}</p>
              <p className="text-muted-foreground">{copy.notComparedNote}</p>
              <WholeAnswer finding={finding} skew={skew} />
            </div>
          );
        }
        return <Changed key={finding.id} finding={finding} skew={skew} open={finding === newest} />;
      })}
      <StatedDifferently findings={differently} skew={skew} />
    </section>
  );
}
