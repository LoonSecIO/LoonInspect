// @vitest-environment jsdom
/** Starting, watching and stopping a run, with the three calls stubbed and a fake clock. What is
 *  under test is timing and browser events (the two-second read, one request out at a time, a
 *  hidden tab, leaving), so this file opts into a DOM on its first line. */
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { ApiError } from "@/config/api";
import type { AgentRun, Read } from "@/features/ask/api";
import { ANSWERED_COUNT, ENDED_BY_WORD, REFUSALS, RUNNING } from "@/features/ask/fixtures";
import { forgetRun, rememberedRun, rememberRun } from "@/features/ask/lastRun";
import { useAgentRun, useRememberedRun, useSecondsSince, useStartRun } from "@/features/ask/useAgentRun";
import { useFeatureFlagStore } from "@/features/settings/flagStore";

const calls = vi.hoisted(() => ({ startRun: vi.fn(), readRun: vi.fn(), stopRun: vi.fn() }));
vi.mock("@/features/ask/api", async (original) => ({ ...(await original<typeof import("@/features/ask/api")>()), ...calls }));

const ORGANIZATION = "0d9f6c1e-1111-4222-8333-444455556666";
const ACCOUNT = "account-1";
const ID = RUNNING.id;
const ENDED: AgentRun = { ...ANSWERED_COUNT, id: ID };
const STOPPED: AgentRun = { ...ENDED_BY_WORD.stopped, id: ID };

const read = (run: AgentRun, serverTime: number | null = null): Read => ({ run, serverTime });
const refusal = ({ status, body }: { status: number; body: { detail: string } }) => new ApiError(status, body.detail, body);
const NO_REPLY = new TypeError("Failed to fetch");
const BAD_GATEWAY = new ApiError(502, null, null);

/** What the stubbed read answers, in order. "silent" answers only when its request is dropped. */
type Answer = Read | Error | "silent" | Promise<Read>;
const answers: Answer[] = [];
const signals: (AbortSignal | undefined)[] = [];
let hidden = false;

const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const tab = (state: "hidden" | "visible") =>
  act(async () => {
    hidden = state === "hidden";
    document.dispatchEvent(new Event("visibilitychange"));
    await vi.advanceTimersByTimeAsync(0);
  });
const watching = (seed: Read | null = null) => renderHook(() => useAgentRun(ID, ORGANIZATION, ACCOUNT, seed));

let complaints: MockInstance<typeof console.error>;
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"] });
  vi.setSystemTime(new Date("2026-12-20T05:00:00Z"));
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  complaints = vi.spyOn(console, "error");
  hidden = false;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
  window.localStorage.clear();
  calls.readRun.mockImplementation((_id: string, _organization: string, signal?: AbortSignal) => {
    signals.push(signal);
    const next = answers.shift();
    if (next === undefined) return Promise.reject(new Error("the test queued no answer for this read"));
    if (next === "silent") {
      return new Promise((_answer, fail) => signal?.addEventListener("abort", () => fail(new DOMException("dropped", "AbortError"))));
    }
    return next instanceof Error ? Promise.reject(next) : Promise.resolve(next);
  });
});
afterEach(() => {
  cleanup();
  const said = complaints.mock.calls.map(([first]) => String(first));
  Reflect.deleteProperty(document, "hidden");
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  for (const call of Object.values(calls)) call.mockReset();
  answers.length = 0;
  signals.length = 0;
  // A state update outside act is a console error, and means the test saw less than it claims.
  expect(said).toEqual([]);
});

describe("watching a run (useAgentRun)", () => {
  it("reads the run at once, then every two seconds, and stops when it has ended", async () => {
    answers.push(read(RUNNING), read(RUNNING), read(ENDED));
    const { result } = watching();
    expect(result.current.watch).toEqual({ phase: "reading" });
    await advance(0);
    expect(result.current.watch).toEqual({ phase: "running", run: RUNNING });
    expect(calls.readRun).toHaveBeenCalledTimes(1);
    expect(calls.readRun.mock.calls[0].slice(0, 2)).toEqual([ID, ORGANIZATION]);

    await advance(1999);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(calls.readRun).toHaveBeenCalledTimes(2);
    await advance(2000);
    expect(result.current.watch).toEqual({ phase: "ended", run: ENDED });

    await advance(60_000);
    expect(calls.readRun).toHaveBeenCalledTimes(3);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("shows the run the start answered with at once, and reads it first after two seconds", async () => {
    answers.push(read(ENDED));
    const { result } = watching(read(RUNNING, Date.parse("2026-12-20T05:00:30Z")));
    expect(result.current.watch).toEqual({ phase: "running", run: RUNNING });
    expect(result.current.skew).toBe(30_000);
    await advance(1999);
    expect(calls.readRun).not.toHaveBeenCalled();
    await advance(1);
    expect(result.current.watch.phase).toBe("ended");
  });

  it("follows the server's clock from each read that names one, and keeps it through a read that names none", async () => {
    answers.push(read(RUNNING, Date.parse("2026-12-20T05:00:45Z")), read(RUNNING), read(RUNNING, Date.parse("2026-12-20T04:59:54Z")));
    const { result } = watching();
    expect(result.current.skew).toBe(0);
    await advance(0);
    expect(result.current.skew).toBe(45_000);
    await advance(2000);
    expect(result.current.skew).toBe(45_000);
    // Two seconds on again, the server reads ten seconds behind this browser.
    await advance(2000);
    expect(result.current.skew).toBe(-10_000);
  });

  it("keeps one read out at a time, however long the server takes", async () => {
    let answer: (value: Read) => void = () => {};
    answers.push(new Promise<Read>((resolve) => (answer = resolve)), read(ENDED));
    const { result } = watching();
    await advance(9000);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
    await act(async () => answer(read(RUNNING)));
    expect(result.current.watch.phase).toBe("running");
    await advance(1999);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(calls.readRun).toHaveBeenCalledTimes(2);
  });

  it("does not ask while the tab is hidden, and asks at once when it is shown again", async () => {
    answers.push(read(RUNNING), read(RUNNING), read(ENDED));
    watching();
    await advance(0);
    await tab("hidden");
    await advance(30_000);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
    await tab("visible");
    expect(calls.readRun).toHaveBeenCalledTimes(2);
    await tab("hidden");
    await tab("visible");
    expect(calls.readRun).toHaveBeenCalledTimes(3);
  });

  it("stops asking when the page is left, drops the read that is out, and never stops the run", async () => {
    answers.push(read(RUNNING), "silent");
    const { result, unmount } = watching();
    await advance(2000);
    expect(calls.readRun).toHaveBeenCalledTimes(2);
    expect(signals[1]?.aborted).toBe(false);
    const { checkNow } = result.current;
    unmount();
    expect(signals[1]?.aborted).toBe(true);
    await advance(60_000);
    // A press that was already on its way when the page was left asks nothing either.
    await act(async () => checkNow());
    expect(calls.readRun).toHaveBeenCalledTimes(2);
    expect(calls.stopRun).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("asks nothing more when a read is answered after the page was left", async () => {
    let answer: (value: Read) => void = () => {};
    answers.push(new Promise<Read>((resolve) => (answer = resolve)));
    const { unmount } = watching();
    await advance(0);
    unmount();
    await act(async () => answer(read(RUNNING)));
    await advance(60_000);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("keeps asking through no reply and a 5xx, at 2, 4, then 8 seconds, and one good answer clears it", async () => {
    answers.push(read(RUNNING), NO_REPLY, BAD_GATEWAY, NO_REPLY, NO_REPLY, read(RUNNING), read(RUNNING));
    const { result } = watching();
    await advance(0);
    const after = async (ms: number, asked: number, misses: number) => {
      await advance(ms - 1);
      expect(calls.readRun, `not before ${ms} ms`).toHaveBeenCalledTimes(asked - 1);
      await advance(1);
      expect(calls.readRun).toHaveBeenCalledTimes(asked);
      expect(result.current.misses).toBe(misses);
    };
    await after(2000, 2, 1);
    await after(2000, 3, 2);
    await after(4000, 4, 3);
    await after(8000, 5, 4);
    await after(8000, 6, 0);
    // The run was running all along: a miss never replaced what the page last read.
    expect(result.current.watch).toEqual({ phase: "running", run: RUNNING });
    await after(2000, 7, 0);
  });

  it("asks at once when told to check, and not while a read is out", async () => {
    answers.push(read(RUNNING), NO_REPLY, "silent");
    const { result } = watching();
    await advance(2000);
    expect(calls.readRun).toHaveBeenCalledTimes(2);
    await act(async () => result.current.checkNow());
    expect(calls.readRun).toHaveBeenCalledTimes(3);
    await act(async () => result.current.checkNow());
    expect(calls.readRun).toHaveBeenCalledTimes(3);
  });

  it.each([
    ["the session ended", new ApiError(401, "Not authenticated", { detail: "Not authenticated" }), "signed_out"],
    ["the organization changed", refusal(REFUSALS.organization_changed), "organization_changed"],
    ["the account lost a permission the answer was read with", refusal(REFUSALS.permissions_lowered), "permissions_lowered"],
    ["there is no such run", refusal(REFUSALS.not_found), "not_found"],
    ["the switch was turned off", refusal(REFUSALS.agent_off), "agent_off"],
  ])("stops asking for good when %s", async (_why, fault, kind) => {
    answers.push(read(RUNNING), fault);
    const { result } = watching();
    await advance(2000);
    expect(result.current.watch).toMatchObject({ phase: "refused", refused: { kind } });
    await advance(60_000);
    expect(calls.readRun).toHaveBeenCalledTimes(2);
    expect(vi.getTimerCount()).toBe(0);
    await tab("hidden");
    await tab("visible");
    expect(calls.readRun).toHaveBeenCalledTimes(2);
  });

  it("forgets a remembered id the server no longer knows, and only that id", async () => {
    rememberRun(ACCOUNT, ORGANIZATION, ID);
    answers.push(refusal(REFUSALS.not_found));
    watching();
    await advance(0);
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBeNull();

    rememberRun(ACCOUNT, ORGANIZATION, ANSWERED_COUNT.id);
    forgetRun(ACCOUNT, ORGANIZATION, ID);
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBe(ANSWERED_COUNT.id);
  });
});

describe("stopping a run", () => {
  it("sends one stop however often it is pressed, and reads no more once the run has ended", async () => {
    let answer: (value: Read) => void = () => {};
    calls.stopRun.mockReturnValue(new Promise<Read>((resolve) => (answer = resolve)));
    answers.push(read(RUNNING), read(RUNNING));
    const { result } = watching();
    await advance(0);
    await act(async () => {
      result.current.stop();
      result.current.stop();
    });
    expect(calls.stopRun).toHaveBeenCalledTimes(1);
    expect(calls.stopRun).toHaveBeenCalledWith(ID, ORGANIZATION);
    expect(result.current.stopping).toBe(true);

    await act(async () => answer(read(STOPPED)));
    expect(result.current.watch).toEqual({ phase: "ended", run: STOPPED });
    expect(result.current.stopping).toBe(false);
    await advance(60_000);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
  });

  it("stays ended when a read sent before the stop lands after it", async () => {
    let late: (value: Read) => void = () => {};
    answers.push(read(RUNNING), new Promise<Read>((resolve) => (late = resolve)));
    calls.stopRun.mockResolvedValue(read(STOPPED));
    const { result } = watching();
    await advance(2000);
    await act(async () => result.current.stop());
    expect(result.current.watch.phase).toBe("ended");
    await act(async () => late(read(RUNNING)));
    expect(result.current.watch).toEqual({ phase: "ended", run: STOPPED });
  });

  it.each(["permissions_lowered", "not_found", "organization_changed", "agent_off"] as const)(
    "a stop refused with %s ends the watch, and a read sent before it that lands after it changes nothing",
    async (word) => {
      let late: (value: Read) => void = () => {};
      answers.push(read(RUNNING), new Promise<Read>((resolve) => (late = resolve)));
      calls.stopRun.mockRejectedValue(refusal(REFUSALS[word]));
      const { result } = watching();
      await advance(2000);
      expect(calls.readRun).toHaveBeenCalledTimes(2);
      await act(async () => result.current.stop());
      expect(result.current.watch).toMatchObject({ phase: "refused", refused: { kind: word } });

      // The older read lands, saying the run is still going. The refusal stays, with no Stop to press.
      await act(async () => late(read(RUNNING)));
      expect(result.current.watch).toMatchObject({ phase: "refused", refused: { kind: word } });
      expect(result.current.stopping).toBe(false);
      await advance(60_000);
      expect(calls.readRun).toHaveBeenCalledTimes(2);
    }
  );

  it("shows a 422 to a read or a stop as a refusal with no sentence of the page's, never as a question that was not accepted", async () => {
    answers.push(new ApiError(422, null, { detail: [{ msg: "not a UUID" }] }));
    const { result } = watching();
    await advance(0);
    expect(result.current.watch).toEqual({ phase: "refused", refused: { kind: "other", status: 422, detail: null, runId: null } });
    cleanup();

    calls.stopRun.mockRejectedValue(new ApiError(422, "The header is not an id.", { detail: "The header is not an id." }));
    answers.push(read(RUNNING), read(RUNNING));
    const second = watching();
    await advance(0);
    await act(async () => second.result.current.stop());
    // A refusal the page has no word for leaves the run on screen, with the server's sentence under Stop.
    expect(second.result.current.watch.phase).toBe("running");
    expect(second.result.current.stopRefused).toEqual({ kind: "other", status: 422, detail: "The header is not an id.", runId: null });
  });

  it("shows what the stop was refused with when another process holds the run, and goes on reading", async () => {
    calls.stopRun.mockRejectedValue(refusal(REFUSALS.held_elsewhere));
    answers.push(read(RUNNING), read(RUNNING), read(ENDED_BY_WORD.interrupted));
    const { result } = watching();
    await advance(0);
    await act(async () => result.current.stop());
    expect(result.current.stopRefused).toMatchObject({ kind: "held_elsewhere", detail: REFUSALS.held_elsewhere.body.detail });
    expect(result.current.stopping).toBe(false);
    expect(result.current.watch.phase).toBe("running");
    await advance(4000);
    expect(result.current.watch).toMatchObject({ phase: "ended", run: { outcome: "interrupted" } });
  });

  it("stops reading, with nothing of its own to show, when the stop finds the session has ended", async () => {
    calls.stopRun.mockRejectedValue(new ApiError(401, "Not authenticated", { detail: "Not authenticated" }));
    answers.push(read(RUNNING));
    const { result } = watching();
    await advance(0);
    await act(async () => result.current.stop());
    expect(result.current.stopRefused).toBeNull();
    expect(result.current.watch).toMatchObject({ phase: "refused", refused: { kind: "signed_out" } });
    await advance(60_000);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
  });

  it("goes on reading when the stop got no reply, and stops reading when the run is not this person's", async () => {
    calls.stopRun.mockRejectedValueOnce(NO_REPLY).mockRejectedValueOnce(refusal(REFUSALS.not_found));
    answers.push(read(RUNNING), read(RUNNING));
    const { result } = watching();
    await advance(0);
    await act(async () => result.current.stop());
    expect(result.current.stopRefused).toMatchObject({ kind: "no_reply" });
    await advance(2000);
    expect(calls.readRun).toHaveBeenCalledTimes(2);

    await act(async () => result.current.stop());
    expect(result.current.watch).toMatchObject({ phase: "refused", refused: { kind: "not_found" } });
    await advance(60_000);
    expect(calls.readRun).toHaveBeenCalledTimes(2);
  });
});

describe("the seconds a run has taken (useSecondsSince)", () => {
  it("counts from the server's time for the start, by the server's clock", async () => {
    // This browser's clock is 40 seconds behind the server's.
    const { result, rerender } = renderHook(({ skew, ticking }) => useSecondsSince("2026-12-20T05:00:30Z", skew, ticking), {
      initialProps: { skew: 40_000, ticking: true },
    });
    expect(result.current).toBe(10);
    await advance(3000);
    expect(result.current).toBe(13);
    rerender({ skew: 40_000, ticking: false });
    await advance(5000);
    expect(result.current).toBe(13);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("never reads below zero, and reads zero for a time it cannot parse", () => {
    expect(renderHook(() => useSecondsSince("2026-12-20T05:00:30Z", 0, false)).result.current).toBe(0);
    expect(renderHook(() => useSecondsSince("not a time", 0, false)).result.current).toBe(0);
  });
});

describe("starting a run (useStartRun)", () => {
  const starting = (onStarted = vi.fn()) => ({ onStarted, ...renderHook(() => useStartRun(ORGANIZATION, ACCOUNT, onStarted)) });

  it("sends one question for two presses, remembers the run's id and hands the run on", async () => {
    let answer: (value: Read) => void = () => {};
    calls.startRun.mockReturnValue(new Promise<Read>((resolve) => (answer = resolve)));
    const { result, onStarted } = starting();
    await act(async () => {
      result.current.start("How many Macs?");
      result.current.start("How many Macs?");
    });
    expect(calls.startRun).toHaveBeenCalledTimes(1);
    expect(calls.startRun).toHaveBeenCalledWith("How many Macs?", ORGANIZATION);
    expect(result.current.starting).toBe(true);
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBeNull();

    await act(async () => answer(read(RUNNING)));
    expect(onStarted).toHaveBeenCalledExactlyOnceWith(read(RUNNING));
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBe(ID);
    expect(result.current).toMatchObject({ starting: false, refused: null });
  });

  it("remembers a run that started after the page was left, and moves nowhere", async () => {
    let answer: (value: Read) => void = () => {};
    calls.startRun.mockReturnValue(new Promise<Read>((resolve) => (answer = resolve)));
    const { result, onStarted, unmount } = starting();
    await act(async () => result.current.start("How many Macs?"));
    unmount();
    await act(async () => answer(read(RUNNING)));
    expect(onStarted).not.toHaveBeenCalled();
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBe(ID);
  });

  it("keeps what the start was refused with, and clears it on the next press", async () => {
    calls.startRun.mockRejectedValueOnce(refusal(REFUSALS.other_run)).mockResolvedValueOnce(read(RUNNING));
    const { result, onStarted } = starting();
    await act(async () => result.current.start("How many Macs?"));
    expect(result.current.refused).toMatchObject({ kind: "other_run", status: 429 });
    expect(onStarted).not.toHaveBeenCalled();
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBeNull();
    await act(async () => result.current.start("How many Macs?"));
    expect(result.current.refused).toBeNull();
    expect(onStarted).toHaveBeenCalledTimes(1);
  });

  it("reads the flags again when the server says the switch is off", async () => {
    const load = vi.spyOn(useFeatureFlagStore.getState(), "load").mockResolvedValue();
    calls.startRun.mockRejectedValueOnce(refusal(REFUSALS.agent_off)).mockRejectedValueOnce(refusal(REFUSALS.no_card));
    const { result } = starting();
    await act(async () => result.current.start("How many Macs?"));
    expect(result.current.refused).toMatchObject({ kind: "agent_off" });
    expect(load).toHaveBeenCalledTimes(1);
    await act(async () => result.current.start("How many Macs?"));
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("shows nothing of its own when the session has ended: the product's sign-in takes over", async () => {
    calls.startRun.mockRejectedValue(new ApiError(401, "Not authenticated", { detail: "Not authenticated" }));
    const { result } = starting();
    await act(async () => result.current.start("How many Macs?"));
    expect(result.current).toMatchObject({ starting: false, refused: null });
  });
});

describe("the last question from this browser (useRememberedRun)", () => {
  const remembered = () => renderHook(() => useRememberedRun(ORGANIZATION, ACCOUNT));

  it("remembers only a run id", () => {
    rememberRun(ACCOUNT, ORGANIZATION, "../../settings");
    expect(window.localStorage.length).toBe(0);
    rememberRun(ACCOUNT, ORGANIZATION, ID);
    expect(window.localStorage.getItem(`ask.lastRun:${ACCOUNT}:${ORGANIZATION}`)).toBe(ID);
  });

  it("asks nothing when nothing is remembered, or when what is stored is no run id", async () => {
    window.localStorage.setItem(`ask.lastRun:${ACCOUNT}:${ORGANIZATION}`, "../../settings");
    const { result } = remembered();
    await advance(0);
    expect(result.current).toBeNull();
    expect(calls.readRun).not.toHaveBeenCalled();
  });

  it("reads the remembered run once, for this account and organization only", async () => {
    rememberRun(ACCOUNT, ORGANIZATION, ID);
    rememberRun("account-2", ORGANIZATION, ANSWERED_COUNT.id);
    answers.push(read(ENDED));
    const { result } = remembered();
    expect(result.current).toBeNull();
    await advance(0);
    expect(result.current).toEqual(read(ENDED));
    await advance(60_000);
    expect(calls.readRun).toHaveBeenCalledTimes(1);
    expect(calls.readRun.mock.calls[0].slice(0, 2)).toEqual([ID, ORGANIZATION]);
  });

  it("forgets an id the server no longer knows, and keeps one it could not ask about", async () => {
    rememberRun(ACCOUNT, ORGANIZATION, ID);
    answers.push(NO_REPLY);
    const first = remembered();
    await advance(0);
    expect(first.result.current).toBeNull();
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBe(ID);
    first.unmount();

    answers.push(refusal(REFUSALS.not_found));
    remembered();
    await advance(0);
    expect(rememberedRun(ACCOUNT, ORGANIZATION)).toBeNull();
  });
});
