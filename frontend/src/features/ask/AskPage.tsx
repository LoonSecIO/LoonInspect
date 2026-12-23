// The Ask page (#1169): one question to the product's read-only agent, and what came of it.
//
// `/ask` is the empty page and `/ask/<run id>` is one question. Both are one route, so the page
// stays mounted from the Ask press to the answer: the start's own reply is the first thing the run's
// view shows, and the keyboard's place is handed from the question to Stop.
//
// What the page keeps to:
// - It never stops a run by leaving, and never asks a question again on its own.
// - The only thing it takes from a response and sends back is a run's id, checked to be a UUID.
// - Everything is keyed by the account and the organization. A change of either starts it empty.
// - The page asks the agent's switch itself. Off, Ask is closed and says so, and what a person keeps
//   (`StandingOrders.tsx`) is still theirs to read and delete under it, as the server allows.
// - A build that does not offer standing orders (`offered.ts`) shows nothing of them anywhere here.
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent, type RefObject } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Button } from "@/components/ui/button";
import { isRunId, QUESTION_MAX, RUN_SECONDS, type AgentRun, type Read, type Refused } from "@/features/ask/api";
import { ownWord } from "@/features/ask/copy";
import { KeepOrder } from "@/features/ask/KeepOrder";
import { STANDING_ORDERS_OFFERED } from "@/features/ask/offered";
import { Refusal, RunView } from "@/features/ask/RunView";
import { StandingOrders } from "@/features/ask/StandingOrders";
import { Untrusted } from "@/features/ask/Untrusted";
import { useAgentRun, useRememberedRun, useStartRun, type AgentRunState } from "@/features/ask/useAgentRun";
import { RequireFlag } from "@/features/auth/RequireFlag";
import { useAuthStore } from "@/features/auth/store";
import { useFlagGate } from "@/features/settings/flagStore";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

/** An address whose last part is no run id: shown as no such question, and never asked of the server. */
const NO_SUCH_RUN: AgentRunState = {
  watch: { phase: "refused", refused: { kind: "not_found", status: 404, detail: null, runId: null } satisfies Refused },
  skew: 0,
  misses: 0,
  stopping: false,
  stopRefused: null,
  stop: () => {},
  checkNow: () => {},
};

/** A question's length as the server counts it: in characters, not in the halves some are stored as. */
const lengthOf = (text: string) => [...text].length;

interface Who {
  accountId: string;
  organizationId: string;
}

// --- The empty page ---------------------------------------------------------------------------------

interface EmptyProps extends Who {
  form: RefObject<HTMLFormElement | null>;
  onStarted: (read: Read) => void;
  /** A question from this browser that is still being answered: the page moves to it. */
  onStillRunning: (read: Read) => void;
}

function Empty({ accountId, organizationId, form, onStarted, onStillRunning }: EmptyProps) {
  const { t } = useLocale();
  const copy = t.ask;
  const [question, setQuestion] = useState("");
  const { starting, refused, start } = useStartRun(organizationId, accountId, onStarted);
  const last = useRememberedRun(organizationId, accountId);
  const aiOff = useFlagGate("ai_features") === "off";
  const id = useId();

  useEffect(() => {
    if (last?.run.status === "running") onStillRunning(last);
  }, [last, onStillRunning]);

  const used = lengthOf(question);
  const tooLong = used > QUESTION_MAX;
  const askable = question.trim() !== "" && !tooLong;

  function ask() {
    if (askable && !starting) start(question);
  }
  function onSubmit(event: FormEvent) {
    event.preventDefault();
    ask();
  }
  // Enter asks and Shift+Enter makes a new line. An Enter that only picks a suggestion while a
  // character is being composed is left to the keyboard.
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    ask();
  }

  const lastRun = last?.run.status === "ended" ? last.run : null;
  const lastWord = lastRun ? (ownWord(copy.outcomeWords, lastRun.outcome) ?? lastRun.outcomeLabel ?? lastRun.outcome) : null;
  const lastId = lastRun && isRunId(lastRun.id) ? lastRun.id : null;

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-muted-foreground">{copy.intro}</p>
      {aiOff && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">{copy.aiOffNotice}</p>
      )}
      <form ref={form} className="max-w-3xl space-y-2" onSubmit={onSubmit} noValidate>
        <label htmlFor={`${id}-question`} className="block text-sm font-medium">
          {copy.questionLabel}
        </label>
        <textarea
          id={`${id}-question`}
          rows={3}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={copy.placeholder}
          aria-describedby={`${id}-count ${id}-kept`}
          aria-invalid={tooLong || undefined}
          className="flex w-full rounded-md border border-input bg-background px-3 py-2 text-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* While a start is out the button stays where the keyboard left it: it is marked as
              unavailable and a second press does nothing, but it is not taken out of the tab order. */}
          <Button type="submit" disabled={!askable} aria-disabled={starting || undefined} className="aria-disabled:cursor-not-allowed aria-disabled:opacity-50">
            {copy.ask}
          </Button>
          <p id={`${id}-count`} className={tooLong ? "text-sm font-medium tabular-nums text-destructive" : "text-sm tabular-nums text-muted-foreground"}>
            {copy.characters(used, QUESTION_MAX)}
          </p>
        </div>
        <p id={`${id}-kept`} className="text-sm text-muted-foreground">
          {copy.kept}
        </p>
      </form>
      {refused && (
        <div className="max-w-3xl">
          <Refusal refused={refused} />
        </div>
      )}
      {lastRun && lastId && (
        <section className="max-w-3xl space-y-1 border-t pt-4 text-sm" aria-labelledby={`${id}-last`}>
          <h2 id={`${id}-last`} className="font-medium text-muted-foreground">
            {copy.lastQuestion}
          </h2>
          <p>
            <Untrusted text={lastRun.question} />
          </p>
          <p className="flex flex-wrap gap-x-3">
            {lastWord && <Untrusted text={lastWord} className="text-muted-foreground" />}
            <Link className="underline" to={`/ask/${lastId}`}>
              {copy.showIt}
            </Link>
          </p>
        </section>
      )}
    </div>
  );
}

// --- One run ------------------------------------------------------------------------------------------

interface WatchingProps extends Who {
  runId: string;
  seed: Read | null;
  focusFrom: RefObject<HTMLElement | null>;
  onEnded: (run: AgentRun) => void;
}

/** Keyed by the run's id where it is drawn, so one of these only ever watches the run it began with. */
function Watching({ runId, accountId, organizationId, seed, focusFrom, onEnded }: WatchingProps) {
  const state = useAgentRun(runId, organizationId, accountId, seed);
  const ended = state.watch.phase === "ended" ? state.watch.run : null;
  useEffect(() => {
    if (ended) onEnded(ended);
  }, [ended, onEnded]);
  return <RunView state={state} focusFrom={focusFrom} keep={STANDING_ORDERS_OFFERED && ended && <KeepOrder run={ended} organizationId={organizationId} skew={state.skew} />} />;
}

// --- The page -----------------------------------------------------------------------------------------

function Ask({ accountId, organizationId, runId }: Who & { runId: string | undefined }) {
  const { t } = useLocale();
  const copy = t.ask;
  const navigate = useNavigate();
  const heading = useRef<HTMLHeadingElement>(null);
  const form = useRef<HTMLFormElement>(null);
  // The run as the page already holds it, so its view does not start empty.
  const [seed, setSeed] = useState<Read | null>(null);
  // What a screen reader is told of one run: the page's own words and a count, never a value. It is
  // kept with the run it is about, so it is not said over the empty page or of another run.
  const [said, setSaid] = useState<{ runId: string; words: string } | null>(null);

  const onStarted = useCallback(
    (read: Read) => {
      if (!isRunId(read.run.id)) return;
      // The question box and its button are about to go. A keyboard's place in them is handed to
      // the heading, which stays, and the run's view moves it on to Stop.
      handFocus(form.current, heading.current);
      setSeed(read);
      setSaid({ runId: read.run.id, words: copy.announceStart(RUN_SECONDS) });
      void navigate(`/ask/${read.run.id}`);
    },
    [copy, navigate]
  );
  const onStillRunning = useCallback(
    (read: Read) => {
      if (!isRunId(read.run.id)) return;
      setSeed(read);
      void navigate(`/ask/${read.run.id}`, { replace: true });
    },
    [navigate]
  );
  const onEnded = useCallback(
    (run: AgentRun) => {
      // The same word as the heading shows: the page's own, else the server's label, else the outcome as sent.
      const word = ownWord(copy.outcomeWords, run.outcome) ?? run.outcomeLabel ?? run.outcome ?? "";
      const count = run.outcome === "answered" && run.answer ? copy.factCount(run.answer.facts.length) : "";
      setSaid({ runId: run.id, words: [word, count].filter(Boolean).join(". ") });
    },
    [copy]
  );

  return (
    <div className="space-y-6">
      <header>
        <h1 ref={heading} tabIndex={-1} className="text-3xl font-bold tracking-tight outline-none">
          {copy.title}
        </h1>
      </header>
      {/* The outcome's label is the server's where the page has no word of its own, so it is drawn as
          any other text from a response is. */}
      <p role="status" className="sr-only">
        {said && runId !== undefined && said.runId.toLowerCase() === runId.toLowerCase() && <Untrusted text={said.words} />}
      </p>
      {runId === undefined ? (
        <>
          <Empty accountId={accountId} organizationId={organizationId} form={form} onStarted={onStarted} onStillRunning={onStillRunning} />
          {STANDING_ORDERS_OFFERED && <StandingOrders organizationId={organizationId} />}
        </>
      ) : isRunId(runId) ? (
        <Watching
          key={runId}
          runId={runId}
          accountId={accountId}
          organizationId={organizationId}
          seed={seed?.run.id === runId ? seed : null}
          focusFrom={heading}
          onEnded={onEnded}
        />
      ) : (
        <RunView state={NO_SUCH_RUN} />
      )}
    </div>
  );
}

export function AskPage() {
  const { runId } = useParams();
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const gate = useFlagGate("agent");
  const who = user?.tenant ? `${user.id}:${user.tenant.id}` : null;
  // A run's address belongs to the account and organization it was opened as. When either changes
  // under an open page, the page starts again empty: the run is not asked for as someone else.
  const [openedAs, setOpenedAs] = useState(who);
  const moved = openedAs !== who;
  if (moved && runId === undefined) setOpenedAs(who);
  useEffect(() => {
    if (moved && runId !== undefined) void navigate("/ask", { replace: true });
  }, [moved, runId, navigate]);

  if (!user?.tenant) return null;
  if (gate !== "on") {
    return (
      <div className="space-y-6">
        <RequireFlag flag="agent" />
        {STANDING_ORDERS_OFFERED && gate !== "loading" && <StandingOrders key={who} organizationId={user.tenant.id} />}
      </div>
    );
  }
  return <Ask key={who} accountId={user.id} organizationId={user.tenant.id} runId={moved ? undefined : runId} />;
}
