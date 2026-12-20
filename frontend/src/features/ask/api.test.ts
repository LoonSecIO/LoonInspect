import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiBodyError, ApiError } from "@/config/api";
import { isRunId, readRun, refusalOf, REQUEST_MS, startRun, stopRun } from "@/features/ask/api";
import * as fixtures from "@/features/ask/fixtures";
import { ANSWERED_IN_ROUTE_TEST, ENDED_BY_WORD, OWN_RUN_GOING, REFUSALS, RUNNING } from "@/features/ask/fixtures";

const ORGANIZATION = "0d9f6c1e-1111-4222-8333-444455556666";

function refused(status: number, body: unknown): ApiError {
  const detail = typeof (body as { detail?: unknown })?.detail === "string" ? (body as { detail: string }).detail : null;
  return new ApiError(status, detail, body);
}

describe("isRunId", () => {
  it("takes a UUID and nothing else", () => {
    expect(isRunId(RUNNING.id)).toBe(true);
    expect(isRunId(RUNNING.id.toUpperCase())).toBe(true);
    for (const other of ["", "7", "../devices", `${RUNNING.id}/stop`, ` ${RUNNING.id}`, `${RUNNING.id}?x=1`, null, undefined, 7]) {
      expect(isRunId(other), String(other)).toBe(false);
    }
  });
});

describe("refusalOf", () => {
  it("names each of the routes' refusals by the word sent beside its sentence", () => {
    const words = Object.keys(REFUSALS) as (keyof typeof REFUSALS)[];
    expect(words).toHaveLength(13);
    for (const word of words) {
      const { status, body } = REFUSALS[word];
      // Held for two-step set-up: the shell sends such an account to My Account before it gets
      // here, so the page keeps no sentence of its own and would show the server's.
      const kind = word === "second_factor_owed" ? "other" : word;
      expect(refusalOf(refused(status, body)), word).toEqual({ kind, status, detail: body.detail, runId: null });
    }
  });

  it("goes by the word and never by the sentence", () => {
    expect(refusalOf(refused(409, { detail: "The wording changed.", reason: "no_card" })).kind).toBe("no_card");
    // The routes' sentence with no word, or with a word the page does not know, is shown as written.
    expect(refusalOf(refused(409, { detail: REFUSALS.card_not_local.body.detail })).kind).toBe("other");
    expect(refusalOf(refused(409, { ...REFUSALS.card_not_local.body, reason: "something_new" })).kind).toBe("other");
    expect(refusalOf(refused(409, { ...REFUSALS.card_not_local.body, reason: 7 })).kind).toBe("other");
    // The page's own names for what no route words are not taken from a body.
    for (const own of ["failed", "no_reply", "not_accepted", "signed_out", "other"]) {
      expect(refusalOf(refused(409, { detail: "x", reason: own })).kind, own).toBe("other");
    }
  });

  it("reads the id of a person's own running run from their 429, and only a UUID", () => {
    const { status, body } = OWN_RUN_GOING;
    expect(refusalOf(refused(status, body))).toEqual({ kind: "own_run", status: 429, detail: body.detail, runId: RUNNING.id });
    expect(refusalOf(refused(429, { ...body, runId: "../../settings" })).runId).toBeNull();
    expect(refusalOf(refused(429, { ...body, runId: 7 })).runId).toBeNull();
    // Beside any other refusal an id is not read: someone else's run is never named.
    expect(refusalOf(refused(429, { ...REFUSALS.other_run.body, runId: RUNNING.id })).runId).toBeNull();
    expect(refusalOf(refused(409, { ...REFUSALS.held_elsewhere.body, runId: RUNNING.id })).runId).toBeNull();
  });

  it("lets a status decide alone where it does, and shows a sentence it does not know as written", () => {
    expect(refusalOf(refused(401, { detail: "Not authenticated" })).kind).toBe("signed_out");
    expect(refusalOf(refused(404, { detail: "Not Found" })).kind).toBe("not_found");
    expect(refusalOf(refused(404, { ...REFUSALS.agent_off.body })).kind).toBe("not_found");
    expect(refusalOf(refused(422, { detail: [{ msg: "a question is at most 500 characters" }] })).kind).toBe("not_accepted");
    expect(refusalOf(refused(500, { detail: "Internal Server Error" })).kind).toBe("failed");
    expect(refusalOf(refused(502, null)).kind).toBe("failed");
    expect(refusalOf(refused(403, { detail: "A sentence nobody ruled." }))).toEqual({
      kind: "other",
      status: 403,
      detail: "A sentence nobody ruled.",
      runId: null,
    });
  });

  it("reads no answer, a dropped request and an unreadable body as no reply", () => {
    for (const fault of [new TypeError("Failed to fetch"), new DOMException("aborted", "AbortError"), new ApiBodyError(200, null)]) {
      expect(refusalOf(fault)).toEqual({ kind: "no_reply", status: null, detail: null, runId: null });
    }
  });
});

describe("the three calls", () => {
  const sent: { url: string; init: RequestInit }[] = [];
  let answer: (url: string, init: RequestInit) => Promise<Response>;

  beforeEach(() => {
    sent.length = 0;
    vi.stubGlobal("document", { cookie: "loon_csrf=token-1" });
    vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
      sent.push({ url, init });
      return answer(url, init);
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
    Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } }));

  it("send the question once, with the organization the page was drawn for", async () => {
    answer = () => json(RUNNING, 202, { Date: "Sun, 20 Dec 2026 05:00:07 GMT" });
    const read = await startRun("How many Macs?", ORGANIZATION);
    expect(read).toEqual({ run: RUNNING, serverTime: Date.parse("2026-12-20T05:00:07Z") });
    expect(sent).toHaveLength(1);
    expect(sent[0].url).toBe("/api/agent/runs");
    expect(sent[0].init.method).toBe("POST");
    expect(sent[0].init.body).toBe(JSON.stringify({ question: "How many Macs?" }));
    expect(sent[0].init.headers).toMatchObject({ "X-Expected-Tenant-ID": ORGANIZATION, "X-CSRF-Token": "token-1" });
  });

  it("read and stop a run by its id, each with the organization", async () => {
    const ended = { ...ANSWERED_IN_ROUTE_TEST, id: RUNNING.id };
    answer = () => json(ended);
    expect((await readRun(RUNNING.id, ORGANIZATION)).run).toEqual(ended);
    expect((await stopRun(RUNNING.id, ORGANIZATION)).serverTime).toBeNull();
    expect(sent.map(({ url, init }) => [init.method, url])).toEqual([
      ["GET", `/api/agent/runs/${RUNNING.id}`],
      ["POST", `/api/agent/runs/${RUNNING.id}/stop`],
    ]);
    for (const { init } of sent) expect(init.headers).toMatchObject({ "X-Expected-Tenant-ID": ORGANIZATION });
  });

  it("fill in the lists a body leaves out, and refuse a body that is no run", async () => {
    answer = () => json({ id: RUNNING.id, status: "ended", question: "q", askedAt: RUNNING.askedAt, answer: { facts: [{ kind: "value" }] } });
    const { run } = await readRun(RUNNING.id, ORGANIZATION);
    expect(run.trail).toEqual([]);
    expect(run.counts).toBeNull();
    expect(run.refusal).toBeNull();
    expect(run.answer).toMatchObject({ facts: [{ kind: "value", coverage: {} }], likelyCause: null, causeWithheld: null });

    for (const body of [null, [], { status: "ended" }, { ...RUNNING, id: "not-an-id" }, { ...RUNNING, status: "paused" }]) {
      answer = () => json(body);
      await expect(readRun(RUNNING.id, ORGANIZATION)).rejects.toBeInstanceOf(ApiBodyError);
    }
  });

  it("take a reply only for the run that was asked about", async () => {
    // The answered run's own id is not the one asked for: not an answer to this read or this stop.
    answer = () => json(ANSWERED_IN_ROUTE_TEST);
    await expect(readRun(RUNNING.id, ORGANIZATION)).rejects.toBeInstanceOf(ApiBodyError);
    await expect(stopRun(RUNNING.id, ORGANIZATION)).rejects.toBeInstanceOf(ApiBodyError);
    expect(refusalOf(await readRun(RUNNING.id, ORGANIZATION).catch((fault: unknown) => fault)).kind).toBe("no_reply");
    // An id reads the same in either case, and a start asks about no run yet.
    expect((await readRun(ANSWERED_IN_ROUTE_TEST.id.toUpperCase(), ORGANIZATION)).run.id).toBe(ANSWERED_IN_ROUTE_TEST.id);
    expect((await startRun("How many Macs?", ORGANIZATION)).run.id).toBe(ANSWERED_IN_ROUTE_TEST.id);
  });

  it("hand on every kept response as it is", async () => {
    const kept = [...Object.values(fixtures).filter((value): value is typeof RUNNING => isRunId((value as { id?: unknown }).id)), ...Object.values(ENDED_BY_WORD)];
    expect(kept.length).toBeGreaterThan(30);
    for (const run of kept) {
      answer = () => json(run);
      expect((await readRun(run.id, ORGANIZATION)).run, run.id).toEqual(run);
    }
  });

  it("give every key the page draws its type, whatever the body holds there", async () => {
    // The routes promise four keys. This is the least an ended run can be.
    const least = { id: RUNNING.id, status: "ended", question: "q", askedAt: RUNNING.askedAt, outcome: "stopped" };
    answer = () => json(least);
    expect((await readRun(RUNNING.id, ORGANIZATION)).run).toEqual({
      ...least, outcomeLabel: null, endedAt: null, provider: null, model: null, answer: null, refusal: null, detail: null,
      trail: [], callsLeftOut: 0, answerTrimmed: false, counts: null,
    });

    // Every key holding something of the wrong kind: text where a number belongs, an object where text does.
    const hidden = "\u202Etext";
    answer = () =>
      json({
        ...least,
        outcome: 7, outcomeLabel: ["x"], endedAt: 1, provider: { name: "x" }, model: 3, detail: { msg: "x" },
        refusal: { reason: 5, fact: "2", message: null },
        answer: {
          facts: ["a fact", null, { kind: 1, record: ["x"], field: null, value: { a: 1 }, coverage: { kept: 2, dropped: [1], also: "x" }, text: 9, source: {}, call: {}, tool: 4 }, { call: 1.5 }, { call: -1 }],
          likelyCause: { text: 12 },
          causeWithheld: "cause_has_number",
        },
        trail: ["a call", { tool: "get_device" }, { call: {}, modelCall: "1", tool: 9, arguments: 1, ran: {}, ok: "yes", reason: 5, status: "403", blockBytes: hidden, omitted: hidden, sameAs: "1" }],
        callsLeftOut: hidden,
        answerTrimmed: "true",
        counts: { modelCalls: 2, inputTokens: hidden, outputTokens: -5, seconds: "41" },
      });
    const { run } = await readRun(RUNNING.id, ORGANIZATION);
    const unmade = { call: null, modelCall: null, tool: "", arguments: null, ran: null, ok: false, reason: null, status: null, blockBytes: null, omitted: 0, sameAs: null };
    const empty = { kind: "", record: "", field: "", value: null, coverage: {}, text: "", source: "", call: null, tool: "" };
    expect(run).toEqual({
      id: RUNNING.id, status: "ended", question: "q", askedAt: RUNNING.askedAt,
      outcome: null, outcomeLabel: null, endedAt: null, provider: null, model: null, detail: null,
      refusal: { reason: "", fact: null, message: "" },
      answer: { facts: [{ ...empty, coverage: { kept: 2, also: "x" } }, empty, empty], likelyCause: null, causeWithheld: null },
      trail: [{ ...unmade, tool: "get_device" }, unmade],
      callsLeftOut: 0,
      answerTrimmed: false,
      counts: { modelCalls: 2, toolCalls: null, inputTokens: null, outputTokens: null, seconds: null },
    });
  });

  it("give up on a request that is still out after ten seconds, and on one its caller dropped", async () => {
    vi.useFakeTimers();
    answer = (_url, init) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      });
    const slow = readRun(RUNNING.id, ORGANIZATION).catch((fault: unknown) => fault);
    await vi.advanceTimersByTimeAsync(REQUEST_MS - 1);
    expect(sent[0].init.signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect(refusalOf(await slow).kind).toBe("no_reply");

    const leaving = new AbortController();
    const dropped = readRun(RUNNING.id, ORGANIZATION, leaving.signal).catch((fault: unknown) => fault);
    leaving.abort();
    expect((await dropped) as Error).toMatchObject({ name: "AbortError" });
  });
});
