// One run as the Ask page shows it (#1169): being answered, each way it can end, and each way
// reading it can be refused.
//
// What code wrote and what the model wrote never share a place. A fact is laid out from its parts
// (record, field, value), which the response gives apart from its written line; the line is never
// taken apart, and is shown whole when its parts do not add up to it. The likely cause sits in a
// dashed box under its own label. Every string of a run is drawn by `Untrusted`, and the only
// links are the page's own.
import { useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { RUN_SECONDS, type AgentFact, type AgentRun, type AgentTrailEntry, type FactValue, type Refused } from "@/features/ask/api";
import { ownWord } from "@/features/ask/copy";
import { Untrusted } from "@/features/ask/Untrusted";
import { MISSES_SHOWN, useSecondsSince, type AgentRunState } from "@/features/ask/useAgentRun";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useLocale } from "@/i18n/LocaleContext";

/** The outcomes that are one of the run's fixed limits. Each keeps its own word; they share one line of advice. */
const CAPS = new Set(["model_call_cap", "tool_call_cap", "token_cap", "time_cap", "call_timeout"]);

/** A record's value as code writes it into a fact's line: a boolean in lower case, anything else as it is. */
const valueText = (value: FactValue) => String(value);

/** A fact's line as the answer check writes it from the fact's parts: one fixed shape for each kind
 *  (`_write` in backend/app/agent/answer.py). Null for a kind the page does not know. */
function lineOf(fact: AgentFact): string | null {
  if (fact.value === null) return null;
  const shown = valueText(fact.value);
  const held = Object.entries(fact.coverage)
    .map(([field, value]) => `${field} is ${valueText(value)}`)
    .join("; ");
  switch (fact.kind) {
    case "value":
      return `${fact.record}: ${fact.field} is ${shown}${held ? ` (${held})` : ""}`;
    case "count":
      return `${fact.record}: ${fact.field} ${shown}${held ? ` (${held})` : ""}`;
    case "none":
      return fact.value === 0 ? `${fact.record}: none (${fact.field} is 0${held ? `; ${held}` : ""})` : null;
    case "reason":
      return `${fact.record}: ${fact.field}: ${shown}`;
    default:
      return null;
  }
}

/** A fact's parts are shown only when they make up its written line exactly. Otherwise the page shows
 *  the line, whole: it never shows a value that differs from what code wrote, or one from another
 *  place in the line. */
function addsUp(fact: AgentFact): boolean {
  return lineOf(fact) === fact.text;
}

/** The tools whose records are changes. In the answer check's table of where each tool's result holds
 *  records (`_SITES` in backend/app/agent/answer.py) `list_changes` is the only one with change rows. */
const CHANGE_TOOLS: ReadonlySet<string> = new Set(["list_changes"]);

/** The number of the change a fact is about: `change <digits> on` at the start of its record's name,
 *  and only for a fact from a tool whose records are changes. There code writes those words before
 *  any text from outside. Any other record's name is text from outside from its first character (a
 *  Mac's is its hostname as it is), so it names no change whatever it says. Digits only. */
function changeId(fact: AgentFact): string | null {
  if (!CHANGE_TOOLS.has(fact.tool)) return null;
  return /^change ([1-9]\d{0,17}) on /.exec(fact.record)?.[1] ?? null;
}

/** What the server said in its own words, in a page of another language, is marked as English. */
function useServerLanguage(): string | undefined {
  return useLocale().locale === "en" ? undefined : "en";
}

// --- Refusals -----------------------------------------------------------------------------------

/**
 * What a route refused with, at the start, on a read or on a stop. The page's own sentence where it
 * knows the refusal, and the server's sentence as written where it does not. Each link goes to a
 * fixed place in the product, and only for a person who can open it.
 */
export function Refusal({ refused, alert = true }: { refused: Refused; alert?: boolean }) {
  const { t } = useLocale();
  const copy = t.ask;
  const serverLanguage = useServerLanguage();
  const canSwitchFlags = useHasPermission(PERMISSIONS.FEATURE_FLAG_WRITE);
  const canOpenSettings = useHasPermission(PERMISSIONS.SYSTEM_READ);
  if (refused.kind === "signed_out") return null;

  const known = refused.kind !== "other" ? copy.refusals[refused.kind] : null;
  // A person's own run that is still going, when the server named it. Its id was checked to be one.
  const running = refused.kind === "own_run" ? refused.runId : null;
  return (
    <div role={alert ? "alert" : "status"} className="space-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
      <p>{known ?? (refused.detail ? <Untrusted text={refused.detail} lang={serverLanguage} /> : copy.refusedNoReason)}</p>
      {refused.kind === "organization_changed" && (
        <Button size="sm" variant="outline" onClick={() => window.location.reload()}>
          {t.errors.reload}
        </Button>
      )}
      {running && (
        <Link className="underline" to={`/ask/${running}`}>
          {copy.showIt}
        </Link>
      )}
      {(refused.kind === "agent_off" || refused.kind === "ai_off") && canSwitchFlags && (
        <Link className="mr-4 underline" to="/settings/feature-flags">
          {t.flagGate.featureFlagsLink}
        </Link>
      )}
      {refused.kind === "ai_off" && canOpenSettings && (
        <Link className="underline" to="/settings/data-sharing">
          {copy.openDataSharing}
        </Link>
      )}
      {(refused.kind === "no_card" || refused.kind === "card_not_local") && canOpenSettings && (
        <Link className="underline" to="/settings/ai">
          {copy.openAi}
        </Link>
      )}
      {refused.kind === "failed" && (
        <Link className="underline" to="/settings/support">
          {copy.openSupport}
        </Link>
      )}
    </div>
  );
}

// --- A run being answered ------------------------------------------------------------------------

// The run's clock as a bar in the product's own colours. A browser draws a resized <progress> in
// colours of its own and does not take accent-color there, so each part is named.
const BAR =
  "h-2 w-64 max-w-full appearance-none overflow-hidden rounded-full bg-input " +
  "[&::-webkit-progress-bar]:bg-input [&::-webkit-progress-value]:bg-primary [&::-moz-progress-bar]:bg-primary";

function Asking({ run, state, focusFrom }: { run: AgentRun; state: AgentRunState; focusFrom?: RefObject<HTMLElement | null> }) {
  const { t } = useLocale();
  const copy = t.ask;
  const seconds = useSecondsSince(run.askedAt, state.skew, true);
  const stop = useRef<HTMLButtonElement>(null);
  // Pressing Ask took the Ask button away. Where that press handed the keyboard's place on to the
  // page's heading, it comes to rest here, on the control that took the button's place.
  useLayoutEffect(() => {
    if (focusFrom?.current && document.activeElement === focusFrom.current) stop.current?.focus();
  }, [focusFrom]);
  const over = seconds > RUN_SECONDS;
  const refused = state.stopRefused;

  return (
    <section className="space-y-3 rounded-lg border bg-card p-4" aria-labelledby="ask-answering">
      <h2 id="ask-answering" className="text-lg font-semibold">
        {copy.answering}
      </h2>
      <div className="flex flex-wrap items-center gap-3">
        <progress className={BAR} max={RUN_SECONDS} value={Math.min(seconds, RUN_SECONDS)} aria-label={copy.clock(Math.min(seconds, RUN_SECONDS), RUN_SECONDS)} />
        <p className="text-sm tabular-nums text-muted-foreground">{over ? copy.overtime(RUN_SECONDS) : copy.clock(seconds, RUN_SECONDS)}</p>
      </div>
      <Button ref={stop} variant="outline" disabled={state.stopping} onClick={state.stop}>
        {state.stopping ? copy.stopping : copy.stop}
      </Button>
      <p className="text-sm text-muted-foreground">{copy.leave}</p>
      {refused && (refused.kind === "no_reply" || refused.kind === "failed" ? (
        <p role="alert" className="text-sm">{copy.notAnswering}</p>
      ) : (
        <Refusal refused={refused} />
      ))}
      {state.misses >= MISSES_SHOWN && <NotAnswering words={copy.notAnswering} onCheck={state.checkNow} />}
    </section>
  );
}

/** Two reads in a row went unanswered. The page goes on asking by itself; the button asks now. */
function NotAnswering({ words, onCheck }: { words: string; onCheck: () => void }) {
  const { t } = useLocale();
  return (
    <p role="status" className="flex flex-wrap items-center gap-3 text-sm">
      {words}
      <Button size="sm" variant="outline" onClick={onCheck}>
        {t.ask.checkAgain}
      </Button>
    </p>
  );
}

// --- An answer's parts ---------------------------------------------------------------------------

function Fact({ fact, onShowCall }: { fact: AgentFact; onShowCall: (call: number) => void }) {
  const { t } = useLocale();
  const copy = t.ask;
  if (!addsUp(fact)) {
    return (
      <li className="rounded-md border bg-card p-3 text-sm">
        <Untrusted text={fact.text} boxed mono />
      </li>
    );
  }
  const change = changeId(fact);
  // On a change, the cited field is its value before or after. Which field of the Mac changed is in
  // the record's name, which the page does not take apart; the Changes page names it in words.
  const side = change === null ? null : /^newValue(\.|$)/.test(fact.field) ? copy.newValue : /^oldValue(\.|$)/.test(fact.field) ? copy.oldValue : null;
  // A zero the check wrote as "none" is a count, and reads "Count: None".
  const label = { value: copy.value, count: copy.count, none: copy.count, reason: copy.reason }[fact.kind as "value" | "count" | "none" | "reason"];
  const coverage = Object.entries(fact.coverage);
  const { call, value } = fact;

  return (
    <li className="space-y-2 rounded-md border bg-card p-3 text-sm">
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-1.5">
        <dt className="text-muted-foreground">{copy.record}</dt>
        <dd className="font-medium">
          <Untrusted text={fact.record} />
        </dd>
        <dt className="text-muted-foreground">{copy.field}</dt>
        <dd>
          <Untrusted text={fact.field} mono />
          {side && <span className="ml-2 text-muted-foreground">({side})</span>}
        </dd>
        <dt className="text-muted-foreground">{label}</dt>
        <dd>{fact.kind === "none" || value === null ? copy.none : <Untrusted text={valueText(value)} boxed mono />}</dd>
        {coverage.length > 0 && (
          <>
            <dt className="text-muted-foreground">{copy.zeroLeavesOut}</dt>
            <dd>
              <ul className="space-y-1">
                {coverage.map(([field, value]) => (
                  <li key={field}>
                    <Untrusted text={field} mono /> <Untrusted text={valueText(value)} boxed mono />
                  </li>
                ))}
              </ul>
            </dd>
          </>
        )}
      </dl>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        {call !== null && (
          <button type="button" className="text-xs text-muted-foreground underline" onClick={() => onShowCall(call)}>
            {copy.fromCall(call)} (<Untrusted text={fact.tool} mono />)
          </button>
        )}
        {change && (
          <Link className="text-xs underline" to={`/devices/changes?changeId=${change}`}>
            {copy.openChange(change)}
          </Link>
        )}
      </div>
    </li>
  );
}

function TrailRow({ entry, shownCall }: { entry: AgentTrailEntry; shownCall: number | null }) {
  const { t } = useLocale();
  const copy = t.ask;
  const made = entry.call !== null;
  const with_ = entry.ran ?? entry.arguments;
  return (
    <tr
      id={made ? `ask-call-${entry.call}` : undefined}
      tabIndex={made ? -1 : undefined}
      className={`border-t align-top ${made && entry.call === shownCall ? "bg-primary/10" : ""}`}
    >
      <td className="px-2 py-1.5 tabular-nums">{made ? entry.call : "–"}</td>
      <td className="px-2 py-1.5">
        <Untrusted text={entry.tool} mono />
      </td>
      <td className="px-2 py-1.5">
        {with_ !== null && <Untrusted text={with_} mono />}
        {entry.arguments !== null && entry.ran !== null && entry.arguments !== entry.ran && (
          <p className="mt-1 text-muted-foreground">
            {copy.asWritten}: <Untrusted text={entry.arguments} mono />
          </p>
        )}
      </td>
      <td className="px-2 py-1.5">
        {!made ? (
          <p>{copy.notMade}</p>
        ) : entry.ok ? (
          <p>{entry.sameAs !== null ? copy.sameAs(entry.sameAs) : copy.returned}</p>
        ) : (
          <p>{entry.status === null && !entry.reason ? copy.noResult : copy.refused(entry.status)}</p>
        )}
        {(!made || !entry.ok) && entry.reason && <Untrusted text={entry.reason} mono className="text-muted-foreground" />}
        {entry.omitted > 0 && <p className="text-muted-foreground">{copy.omitted(entry.omitted)}</p>}
      </td>
    </tr>
  );
}

/** Whether a model call of the run was counted. A run that ended before a model was asked, or was
 *  stopped during its first model call, has zeros where its calls would be and no trail, and a zero
 *  there is not a measurement: the page shows no trail for it instead of "0 tool calls". */
function leftWork(run: AgentRun): boolean {
  return (run.counts?.modelCalls ?? 0) > 0;
}

/** How the run got there, folded shut: one row for each tool call the model asked for. */
function Trail({ run, shownCall, details }: { run: AgentRun; shownCall: number | null; details: RefObject<HTMLDetailsElement | null> }) {
  const { t } = useLocale();
  const copy = t.ask;
  if (!leftWork(run)) return null;
  const counts = run.counts;
  return (
    <details ref={details} className="rounded-lg border bg-card text-sm">
      <summary className="cursor-pointer px-4 py-3 font-medium">
        {(run.outcome === "answered" ? copy.trailSummary : copy.trailSummaryNoAnswer)(
          counts?.toolCalls ?? run.trail.filter((entry) => entry.call !== null).length,
          counts?.modelCalls ?? 0,
        )}
      </summary>
      <div className="space-y-2 border-t px-4 py-3">
        {run.trail.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[36rem] text-left text-xs">
              <thead className="text-muted-foreground">
                <tr>
                  <th scope="col" className="px-2 py-1 font-medium">{copy.call}</th>
                  <th scope="col" className="px-2 py-1 font-medium">{copy.tool}</th>
                  <th scope="col" className="px-2 py-1 font-medium">{copy.ranWith}</th>
                  <th scope="col" className="px-2 py-1 font-medium">{copy.result}</th>
                </tr>
              </thead>
              <tbody>
                {run.trail.map((entry, index) => (
                  <TrailRow key={index} entry={entry} shownCall={shownCall} />
                ))}
              </tbody>
            </table>
          </div>
        )}
        {run.callsLeftOut > 0 && <p>{copy.moreNotMade(run.callsLeftOut)}</p>}
        {run.answerTrimmed && <p>{copy.trimmed}</p>}
        {counts && counts.inputTokens !== null && counts.outputTokens !== null && (
          <p className="text-muted-foreground">{copy.tokens(counts.inputTokens, counts.outputTokens)}</p>
        )}
      </div>
    </details>
  );
}

// --- A run that has ended ------------------------------------------------------------------------

function Ended({ run, stopHadFocus, keep }: { run: AgentRun; stopHadFocus: boolean; keep: ReactNode }) {
  const { t, locale } = useLocale();
  const copy = t.ask;
  const serverLanguage = useServerLanguage();
  const canSwitchFlags = useHasPermission(PERMISSIONS.FEATURE_FLAG_WRITE);
  const canOpenSettings = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const heading = useRef<HTMLHeadingElement>(null);
  const details = useRef<HTMLDetailsElement>(null);
  const [shownCall, setShownCall] = useState<number | null>(null);
  // The answer arrived where the Stop button was. A person whose place was still on it, or nowhere,
  // is put on the outcome; one who has moved on is left where they are.
  useLayoutEffect(() => {
    const held = document.activeElement;
    if (stopHadFocus || held === null || held === document.body) heading.current?.focus({ preventScroll: true });
  }, [stopHadFocus]);

  const outcome = run.outcome ?? "";
  const own = ownWord(copy.outcomeWords, outcome);
  const label = own ?? run.outcomeLabel ?? outcome;
  const answer = outcome === "answered" ? run.answer : null;
  const asked = new Date(run.askedAt);
  const provider = ownWord(t.ai.providerLabels, run.provider) ?? null;
  // How long the run took, shown whenever at least one second was measured. A run stopped during its
  // first model call counts no call and keeps its seconds; one that never reached a model has a zero
  // there, and "0 s" would read as a measurement.
  const measured = run.counts?.seconds ?? null;
  const seconds = measured !== null && Math.round(measured) >= 1 ? measured : null;
  // A cause the check withheld is never drawn, whatever else the response holds beside it.
  const withheld = answer?.causeWithheld ?? null;
  const cause = withheld ? null : (answer?.likelyCause ?? null);

  function showCall(call: number) {
    if (details.current) details.current.open = true;
    setShownCall(call);
    document.getElementById(`ask-call-${call}`)?.focus();
  }

  return (
    <div className="space-y-4">
      <section className="space-y-2 rounded-lg border bg-card p-4" aria-labelledby="ask-outcome">
        <h2 id="ask-outcome" ref={heading} tabIndex={-1} className="text-lg font-semibold outline-none" data-outcome={outcome}>
          {own ? label : <Untrusted text={label} lang={serverLanguage} />}
        </h2>
        <p className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
          {!Number.isNaN(asked.getTime()) && <span>{copy.asked(asked.toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" }))}</span>}
          {run.provider !== null && <span>· {provider ?? <Untrusted text={run.provider} />}</span>}
          {run.model !== null && (
            <span>
              · <Untrusted text={run.model} mono />
            </span>
          )}
          {seconds !== null && <span>· {copy.took(Math.round(seconds))}</span>}
        </p>

        {outcome === "answer_refused" && (
          <div className="space-y-1 text-sm">
            <p>{copy.refusedByCheck}</p>
            {run.refusal && typeof run.refusal.fact === "number" && <p>{copy.stoppedAtFact(run.refusal.fact)}</p>}
            {run.refusal && (
              <p>
                {copy.why}: <Untrusted text={run.refusal.message} lang={serverLanguage} />
              </p>
            )}
          </div>
        )}
        {outcome === "no_answer" && <p className="text-sm">{copy.noAnswer}</p>}
        {CAPS.has(outcome) && <p className="text-sm">{copy.cap}</p>}
        {outcome === "busy" && <p className="text-sm">{t.explain.reason.busy}</p>}
        {outcome === "internal_error" && (
          <p className="text-sm">
            {copy.internalError}{" "}
            <Link className="underline" to="/settings/support">
              {copy.openSupport}
            </Link>
          </p>
        )}
        {outcome === "ai_off" && (canSwitchFlags || canOpenSettings) && (
          <p className="flex flex-wrap gap-x-4 text-sm">
            {canSwitchFlags && (
              <Link className="underline" to="/settings/feature-flags">
                {t.flagGate.featureFlagsLink}
              </Link>
            )}
            {canOpenSettings && (
              <Link className="underline" to="/settings/data-sharing">
                {copy.openDataSharing}
              </Link>
            )}
          </p>
        )}
        {/* The switch went off under the run. The sentence is the one a refusal for the switch shows,
            in the page's language. No link: the run reads again only once the switch is back on. */}
        {outcome === "agent_off" && <p className="text-sm">{copy.refusals.agent_off}</p>}
        {/* The server's own sentence for this ending, where it left one. Busy and the switch have the
            product's own above. */}
        {run.detail && outcome !== "busy" && outcome !== "agent_off" && (
          <p className="text-sm">
            <Untrusted text={run.detail} lang={serverLanguage} />
          </p>
        )}
      </section>

      {answer && (
        <section className="space-y-2" aria-labelledby="ask-facts">
          <h3 id="ask-facts" className="font-semibold">
            {copy.facts}
          </h3>
          <p className="text-xs text-muted-foreground">{copy.factsNote}</p>
          <ul className="space-y-2">
            {answer.facts.map((fact, index) => (
              <Fact key={index} fact={fact} onShowCall={showCall} />
            ))}
          </ul>
        </section>
      )}
      {cause && (
        <section className="space-y-1 rounded-lg border border-dashed p-4 text-sm" aria-labelledby="ask-cause">
          <h3 id="ask-cause" className="font-semibold">
            {copy.likelyCause}
          </h3>
          <p className="text-xs text-muted-foreground">
            {copy.causeNote}
            {run.model !== null && (
              <>
                {" "}
                {provider ? `${provider} · ` : ""}
                <Untrusted text={run.model} mono />
              </>
            )}
          </p>
          <p>
            <Untrusted text={cause.text} />
          </p>
        </section>
      )}
      {/* The page's sentence says the cause held a number, so it stands only for that reason. For any
          other the check's own sentence is shown, or its word where it sent no sentence. */}
      {withheld && (withheld.reason === "cause_has_number" || withheld.message || withheld.reason) && (
        <section className="rounded-lg border border-dashed p-4 text-sm" aria-labelledby="ask-cause">
          <h3 id="ask-cause" className="font-semibold">
            {copy.likelyCause}
          </h3>
          <p className="text-muted-foreground">
            {withheld.reason === "cause_has_number" ? (
              copy.causeWithheld
            ) : withheld.message ? (
              <Untrusted text={withheld.message} lang={serverLanguage} />
            ) : (
              <Untrusted text={withheld.reason} mono />
            )}
          </p>
        </section>
      )}

      {answer && keep}

      <Trail run={run} shownCall={shownCall} details={details} />

      <Link className="inline-block text-sm underline" to="/ask">
        {copy.askAnother}
      </Link>
    </div>
  );
}

// --- The run --------------------------------------------------------------------------------------

export interface RunViewProps {
  state: AgentRunState;
  /** The element the Ask press handed the keyboard's place to, if it did. */
  focusFrom?: RefObject<HTMLElement | null>;
  /** What the page offers under a checked answer, and under no other ending. */
  keep?: ReactNode;
}

export function RunView({ state, focusFrom, keep }: RunViewProps) {
  const { t } = useLocale();
  const copy = t.ask;
  const { watch } = state;
  // Whether the keyboard's place was on Stop (or beside it) when the run ended. The button is gone
  // by then, so it is noted while it is there.
  const [onStop, setOnStop] = useState(false);

  if (watch.phase === "reading") {
    return (
      <div className="space-y-3">
        <p role="status" className="text-sm text-muted-foreground">
          {copy.reading}
        </p>
        {state.misses >= MISSES_SHOWN && <NotAnswering words={copy.notAnsweringYet} onCheck={state.checkNow} />}
      </div>
    );
  }
  if (watch.phase === "refused") {
    return (
      <div className="space-y-3">
        <Refusal refused={watch.refused} />
        {watch.refused.kind !== "organization_changed" && (
          <Link className="inline-block text-sm underline" to="/ask">
            {copy.askAnother}
          </Link>
        )}
      </div>
    );
  }
  const { run } = watch;
  return (
    <div className="space-y-4">
      <section className="space-y-1" aria-labelledby="ask-question">
        <h2 id="ask-question" className="text-sm font-medium text-muted-foreground">
          {copy.questionLabel}
        </h2>
        <p className="text-base">
          <Untrusted text={run.question} />
        </p>
      </section>
      {watch.phase === "running" ? (
        <div onFocus={() => setOnStop(true)} onBlur={() => setOnStop(false)}>
          <Asking run={run} state={state} focusFrom={focusFrom} />
        </div>
      ) : (
        <Ended run={run} stopHadFocus={onStop} keep={keep} />
      )}
    </div>
  );
}
