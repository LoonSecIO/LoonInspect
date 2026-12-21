// Starting a run, watching it and stopping it (#1169).
//
// A question starts a run and the server answers at once; the run works on without any request
// held open. So the page asks for the run again and again until it reads as ended. What is
// deliberate about that asking:
//
// - **One request is out at a time.** The next is set only when the last has answered, so a slow
//   server is never asked twice for one run.
// - **Leaving stops the asking and never the run.** Nothing here calls stop on its own: the run
//   ends by itself, and its answer is kept for the person who asked.
// - **A hidden tab does not ask.** Coming back asks at once.
// - **No reply, or an error of the server's own, is not the run's end.** The page keeps asking,
//   more slowly, and says so after the second miss in a row. It does not give up: the server itself
//   ends a run that is too old.
// - **Any other refusal stops the asking for good.** The session ended, the organization changed,
//   the run is no longer this person's to read, or there is no such run. None is retried.
import { useCallback, useEffect, useRef, useState } from "react";
import { readRun, refusalOf, startRun, stopRun, type AgentRun, type Read, type Refused } from "@/features/ask/api";
import { forgetRun, rememberedRun, rememberRun } from "@/features/ask/lastRun";
import { useFeatureFlagStore } from "@/features/settings/flagStore";

/** Between two reads of a running run. */
export const POLL_MS = 2000;
/** The slowest the page asks while the server is not answering. */
export const SLOWEST_POLL_MS = 8000;
/** Misses in a row before the page says that LoonInspect is not answering. */
export const MISSES_SHOWN = 2;

/** After `misses` in a row: 2, 2, 4, then 8 seconds and no slower. */
const waitAfter = (misses: number) => Math.min(POLL_MS * 2 ** Math.max(0, misses - 1), SLOWEST_POLL_MS);

/** A miss is no reply at all or a 5xx: the run may well be going on. */
const missed = (refused: Refused) => refused.kind === "no_reply" || refused.kind === "failed";

/** What a read or a stop was refused with. The page's sentence for a 422 is about a question that was
 *  not accepted, which is true only of a start: here that refusal is one the page has no sentence for,
 *  and the server's own is shown. */
const refusalOfRun = (error: unknown): Refused => {
  const refused = refusalOf(error);
  return refused.kind === "not_accepted" ? { ...refused, kind: "other" } : refused;
};

export type Watch =
  | { phase: "reading" }
  | { phase: "running"; run: AgentRun }
  | { phase: "ended"; run: AgentRun }
  | { phase: "refused"; refused: Refused };

const phaseOf = (run: AgentRun): Watch => ({ phase: run.status === "ended" ? "ended" : "running", run });

export interface AgentRunState {
  watch: Watch;
  /** The server's clock minus this browser's, in milliseconds, as last heard. */
  skew: number;
  /** Reads in a row that got no reply or a 5xx. */
  misses: number;
  stopping: boolean;
  /** What a stop was refused with while the run is still being watched. */
  stopRefused: Refused | null;
  stop: () => void;
  /** Ask now, without waiting for the next read. */
  checkNow: () => void;
}

/**
 * One run, watched until it has ended. The caller keys its component by the run's id, so a hook
 * instance only ever watches the run it began with. `seed` is the run as the page already holds it
 * (the start's own answer), so the first paint is not an empty one.
 */
export function useAgentRun(runId: string, organizationId: string, accountId: string, seed: Read | null): AgentRunState {
  const [watch, setWatch] = useState<Watch>(() => (seed ? phaseOf(seed.run) : { phase: "reading" }));
  const [skew, setSkew] = useState(() => (seed && seed.serverTime !== null ? seed.serverTime - Date.now() : 0));
  const [misses, setMisses] = useState(0);
  const [stopping, setStopping] = useState(false);
  const [stopRefused, setStopRefused] = useState<Refused | null>(null);
  const first = useRef(seed);
  const stopOut = useRef(false);
  const loop = useRef({ now: () => {}, finish: () => {} });

  // An ended run stays ended, and a refusal stays a refusal: a read that was sent before a stop and
  // lands after it changes nothing.
  const accept = useCallback((read: Read) => {
    if (read.serverTime !== null) setSkew(read.serverTime - Date.now());
    setWatch((held) => (held.phase === "ended" || held.phase === "refused" ? held : phaseOf(read.run)));
  }, []);

  const refuse = useCallback(
    (refused: Refused) => {
      if (refused.kind === "not_found") forgetRun(accountId, organizationId, runId);
      setWatch((held) => (held.phase === "ended" ? held : { phase: "refused", refused }));
    },
    [accountId, organizationId, runId]
  );

  useEffect(() => {
    let cancelled = false;
    let done = first.current?.run.status === "ended";
    let out: AbortController | null = null;
    let timer: number | undefined;
    let inARow = 0;

    const poll = async () => {
      timer = undefined;
      if (done || out || document.hidden) return;
      out = new AbortController();
      try {
        const read = await readRun(runId, organizationId, out.signal);
        out = null;
        if (cancelled) return;
        inARow = 0;
        setMisses(0);
        accept(read);
        if (read.run.status === "ended") {
          done = true;
          return;
        }
      } catch (error) {
        out = null;
        if (cancelled) return;
        const refused = refusalOfRun(error);
        if (!missed(refused)) {
          done = true;
          refuse(refused);
          return;
        }
        inARow += 1;
        setMisses(inARow);
      }
      if (!done) timer = window.setTimeout(poll, waitAfter(inARow));
    };
    // `poll` itself refuses to start while a read is out or after the run has ended. Once the page is left
    // nothing calls it: the timer is cleared, the listener is gone and `loop` holds nothing.
    const now = () => {
      window.clearTimeout(timer);
      void poll();
    };
    const onVisibility = () => {
      if (!document.hidden) now();
    };
    loop.current = {
      now,
      finish: () => {
        done = true;
        window.clearTimeout(timer);
      },
    };
    document.addEventListener("visibilitychange", onVisibility);
    // A run the start just answered was read a moment ago; any other is read at once.
    if (first.current?.run.status === "running") timer = window.setTimeout(poll, POLL_MS);
    else void poll();

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      out?.abort();
      document.removeEventListener("visibilitychange", onVisibility);
      loop.current = { now: () => {}, finish: () => {} };
    };
  }, [runId, organizationId, accept, refuse]);

  const stop = useCallback(() => {
    if (stopOut.current) return;
    stopOut.current = true;
    setStopping(true);
    setStopRefused(null);
    stopRun(runId, organizationId).then(
      (read) => {
        accept(read);
        // Ended: nothing more to ask. Still running: the button waits for a read that says ended.
        if (read.run.status === "ended") loop.current.finish();
      },
      (error: unknown) => {
        stopOut.current = false;
        setStopping(false);
        const refused = refusalOfRun(error);
        // Held by another process, or no answer to the stop: the run is still this page's to watch.
        if (refused.kind === "held_elsewhere" || refused.kind === "other" || missed(refused)) {
          setStopRefused(refused);
          return;
        }
        loop.current.finish();
        refuse(refused);
      }
    );
  }, [runId, organizationId, accept, refuse]);

  const checkNow = useCallback(() => loop.current.now(), []);

  return { watch, skew, misses, stopping: stopping && watch.phase === "running", stopRefused, stop, checkNow };
}

/**
 * Whole seconds since the run was asked, by the server's clock: this browser's time moved by
 * `skew`, so a browser whose clock is off does not show the wrong number. Ticks once a second
 * while `ticking`.
 */
export function useSecondsSince(askedAt: string, skew: number, ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [ticking]);
  const asked = Date.parse(askedAt);
  return Number.isNaN(asked) ? 0 : Math.max(0, Math.floor((now + skew - asked) / 1000));
}

export interface StartState {
  starting: boolean;
  /** What the start was refused with. The question stays where it was typed. */
  refused: Refused | null;
  start: (question: string) => void;
}

/**
 * Start a run: one request for one press. The id is remembered as soon as the server gives it,
 * whether or not the page is still there to move to the run.
 */
export function useStartRun(organizationId: string, accountId: string, onStarted: (read: Read) => void): StartState {
  const [starting, setStarting] = useState(false);
  const [refused, setRefused] = useState<Refused | null>(null);
  const out = useRef(false);
  const live = useRef(false);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const start = useCallback(
    (question: string) => {
      if (out.current) return;
      out.current = true;
      setStarting(true);
      setRefused(null);
      startRun(question, organizationId)
        .then(
          (read) => {
            rememberRun(accountId, organizationId, read.run.id);
            if (live.current) onStarted(read);
          },
          (error: unknown) => {
            const said = refusalOf(error);
            // The switch was turned off since this session read it: read it again, so the
            // navigation entry and the route's guard follow.
            if (said.kind === "agent_off") void useFeatureFlagStore.getState().load();
            if (said.kind !== "signed_out") setRefused(said);
          }
        )
        .finally(() => {
          out.current = false;
          setStarting(false);
        });
    },
    [organizationId, accountId, onStarted]
  );

  return { starting, refused, start };
}

/**
 * The last question asked from this browser, read once. Null while it is being read, when
 * nothing is remembered, and when it could not be read. A remembered id the server no longer
 * knows is forgotten.
 */
export function useRememberedRun(organizationId: string, accountId: string): Read | null {
  const [read, setRead] = useState<Read | null>(null);
  useEffect(() => {
    const runId = rememberedRun(accountId, organizationId);
    if (!runId) return;
    const leaving = new AbortController();
    readRun(runId, organizationId, leaving.signal).then(
      (answer) => {
        if (!leaving.signal.aborted) setRead(answer);
      },
      (error: unknown) => {
        if (!leaving.signal.aborted && refusalOf(error).kind === "not_found") forgetRun(accountId, organizationId, runId);
      }
    );
    return () => leaving.abort();
  }, [organizationId, accountId]);
  return read;
}
