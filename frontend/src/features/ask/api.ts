// The agent's three routes as the Ask page calls them (#1169): start a run, read it, stop it.
//
// Every string in a run but the page's own ids is text from outside: a question a person typed,
// values from tool results, the model's words. Nothing here reads meaning out of one. The page
// shows them through `Untrusted` and builds no address from them.
import { ApiBodyError, ApiError, apiRequest } from "@/config/api";
import { askEnglish } from "@/features/ask/copy";

/** A question's most characters, and a run's clock in seconds: the backend's two constants. */
export const QUESTION_MAX = 500;
export const RUN_SECONDS = 120;
/** One request waits this long, then counts as no reply. */
export const REQUEST_MS = 10_000;

export type FactValue = string | number | boolean;

export interface AgentFact {
  kind: string;
  record: string;
  field: string;
  /** Null when the response held no single value there. */
  value: FactValue | null;
  coverage: Record<string, FactValue>;
  /** The line code wrote. Shown whole for a kind the page does not know, never taken apart. */
  text: string;
  source: string;
  call: number | null;
  tool: string;
}

export interface AgentRefusal {
  reason: string;
  fact: number | null;
  message: string;
}

export interface AgentAnswer {
  facts: AgentFact[];
  likelyCause: { text: string; by: "model" } | null;
  causeWithheld: AgentRefusal | null;
}

export interface AgentTrailEntry {
  /** Null for a call that was asked for and not made. */
  call: number | null;
  modelCall: number | null;
  tool: string;
  arguments: string | null;
  ran: string | null;
  ok: boolean;
  reason: string | null;
  status: number | null;
  blockBytes: number | null;
  omitted: number;
  sameAs: number | null;
}

/** Each is null when the response did not hold a number there. */
export interface AgentCounts {
  modelCalls: number | null;
  toolCalls: number | null;
  inputTokens: number | null;
  outputTokens: number | null;
  seconds: number | null;
}

export interface AgentRun {
  id: string;
  status: "running" | "ended";
  outcome: string | null;
  outcomeLabel: string | null;
  question: string;
  askedAt: string;
  endedAt: string | null;
  provider: string | null;
  model: string | null;
  answer: AgentAnswer | null;
  refusal: AgentRefusal | null;
  detail: string | null;
  trail: AgentTrailEntry[];
  callsLeftOut: number;
  answerTrimmed: boolean;
  counts: AgentCounts | null;
}

/** A run, and the server's own clock when it answered (from the `Date` header), if it said. */
export interface Read {
  run: AgentRun;
  serverTime: number | null;
}

const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A run's id is the one thing of a response the page sends back, and only as a UUID. */
export function isRunId(text: unknown): text is string {
  return typeof text === "string" && RUN_ID.test(text);
}

export const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);

// A response is read key by key, and every key the page draws comes out present and of one type: a
// string or null, a whole number or null, a list. The routes promise only a run's id, status,
// question and time; the rest may be left out, and what a key holds is never taken on trust. So
// nothing downstream meets a missing key, an object where a number belongs, or text where a count does.
export const text = (value: unknown): string | null => (typeof value === "string" ? value : null);
const whole = (value: unknown): number | null => (typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null);
const amount = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null);
export const single = (value: unknown): FactValue | null =>
  typeof value === "string" || typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value)) ? value : null;
/** A list's entries that are objects, each read by `one`. Anything else in the list is not an entry. */
export const list = <T>(value: unknown, one: (entry: Record<string, unknown>) => T): T[] => (Array.isArray(value) ? value.filter(isObject).map(one) : []);

function asRefusal(value: unknown): AgentRefusal | null {
  if (!isObject(value)) return null;
  return { reason: text(value.reason) ?? "", fact: whole(value.fact), message: text(value.message) ?? "" };
}

function asFact(fact: Record<string, unknown>): AgentFact {
  const coverage = isObject(fact.coverage) ? Object.entries(fact.coverage).flatMap(([field, held]) => (single(held) === null ? [] : [[field, single(held)] as const])) : [];
  return {
    kind: text(fact.kind) ?? "",
    record: text(fact.record) ?? "",
    field: text(fact.field) ?? "",
    value: single(fact.value),
    coverage: Object.fromEntries(coverage) as Record<string, FactValue>,
    text: text(fact.text) ?? "",
    source: text(fact.source) ?? "",
    call: whole(fact.call),
    tool: text(fact.tool) ?? "",
  };
}

function asTrailEntry(entry: Record<string, unknown>): AgentTrailEntry {
  return {
    call: whole(entry.call),
    modelCall: whole(entry.modelCall),
    tool: text(entry.tool) ?? "",
    arguments: text(entry.arguments),
    ran: text(entry.ran),
    ok: entry.ok === true,
    reason: text(entry.reason),
    status: whole(entry.status),
    blockBytes: whole(entry.blockBytes),
    omitted: whole(entry.omitted) ?? 0,
    sameAs: whole(entry.sameAs),
  };
}

/** The body as a run. A body that is no run reads as an unreadable one. */
function asRun(body: unknown, status: number): AgentRun {
  if (!isObject(body) || !isRunId(body.id) || typeof body.question !== "string" || typeof body.askedAt !== "string") {
    throw new ApiBodyError(status, new TypeError("the body is not a run"));
  }
  if (body.status !== "running" && body.status !== "ended") {
    throw new ApiBodyError(status, new TypeError("the run has no status"));
  }
  const { answer, counts } = body;
  return {
    id: body.id,
    status: body.status,
    outcome: text(body.outcome),
    outcomeLabel: text(body.outcomeLabel),
    question: body.question,
    askedAt: body.askedAt,
    endedAt: text(body.endedAt),
    provider: text(body.provider),
    model: text(body.model),
    answer: isObject(answer)
      ? {
          facts: list(answer.facts, asFact),
          likelyCause: isObject(answer.likelyCause) && typeof answer.likelyCause.text === "string" ? { text: answer.likelyCause.text, by: "model" } : null,
          causeWithheld: asRefusal(answer.causeWithheld),
        }
      : null,
    refusal: asRefusal(body.refusal),
    detail: text(body.detail),
    trail: list(body.trail, asTrailEntry),
    callsLeftOut: whole(body.callsLeftOut) ?? 0,
    answerTrimmed: body.answerTrimmed === true,
    counts: isObject(counts)
      ? {
          modelCalls: whole(counts.modelCalls),
          toolCalls: whole(counts.toolCalls),
          inputTokens: whole(counts.inputTokens),
          outputTokens: whole(counts.outputTokens),
          seconds: amount(counts.seconds),
        }
      : null,
  };
}

/** One request of the agent's routes: the body as sent, and the server's own clock when it answered.
 *  Every request of this folder goes through here, so each names the organization the page was drawn
 *  for and none is waited for longer than REQUEST_MS. */
export async function request(
  path: string,
  organizationId: string,
  init: { method?: string; json?: unknown; signal?: AbortSignal } = {}
): Promise<{ body: unknown; serverTime: number | null }> {
  let serverTime: number | null = null;
  // One request never waits longer than REQUEST_MS: a poll that hangs would hold every later one.
  const limit = new AbortController();
  const stop = () => limit.abort();
  const timer = setTimeout(stop, REQUEST_MS);
  if (init.signal?.aborted) stop();
  init.signal?.addEventListener("abort", stop, { once: true });
  try {
    const body = await apiRequest<unknown>(path, {
      method: init.method,
      json: init.json,
      signal: limit.signal,
      // The organization this page was drawn for. The start refuses without it; every other route
      // refuses when it is no longer the session's.
      headers: { "X-Expected-Tenant-ID": organizationId },
      onResponseHeaders: (headers) => {
        const said = Date.parse(headers.get("Date") ?? "");
        serverTime = Number.isNaN(said) ? null : said;
      },
    });
    return { body, serverTime };
  } finally {
    clearTimeout(timer);
    init.signal?.removeEventListener("abort", stop);
  }
}

/** `asked` is the id of the run a read or a stop is about. A reply that names another run is not an
 *  answer to it, and reads as an unreadable one. */
async function call(path: string, organizationId: string, init: { method?: string; json?: unknown; signal?: AbortSignal }, asked?: string): Promise<Read> {
  const { body, serverTime } = await request(path, organizationId, init);
  const run = asRun(body, 200);
  if (asked !== undefined && run.id.toLowerCase() !== asked.toLowerCase()) {
    throw new ApiBodyError(200, new TypeError("the reply names another run"));
  }
  return { run, serverTime };
}

export function startRun(question: string, organizationId: string): Promise<Read> {
  return call("/agent/runs", organizationId, { method: "POST", json: { question } });
}

export function readRun(runId: string, organizationId: string, signal?: AbortSignal): Promise<Read> {
  return call(`/agent/runs/${runId}`, organizationId, { signal }, runId);
}

export function stopRun(runId: string, organizationId: string): Promise<Read> {
  return call(`/agent/runs/${runId}/stop`, organizationId, { method: "POST" }, runId);
}

/** The page's name for each thing a route can refuse with. `other` is a refusal it does not know:
 *  the server's sentence is shown as written. */
export type RefusalKind = keyof typeof askEnglish.refusals | "signed_out" | "other";

export interface Refused {
  kind: RefusalKind;
  status: number | null;
  /** The server's own sentence, when it sent one. */
  detail: string | null;
  /** On a person's own "still being answered": the id of that run, when the server names it. */
  runId: string | null;
}

/** The routes' own words for a refusal, for each the page has a sentence of its own. */
const FROM_SERVER: ReadonlySet<string> = new Set<RefusalKind>([
  "not_a_session",
  "organization_changed",
  "agent_off",
  "ai_off",
  "no_card",
  "card_not_local",
  "own_run",
  "other_run",
  "no_read_permissions",
  "not_found",
  "permissions_lowered",
  "held_elsewhere",
]);
// The states a status alone decides, whatever the body says.
const BY_STATUS: Record<number, RefusalKind> = { 401: "signed_out", 404: "not_found", 422: "not_accepted" };

/**
 * What a failed request means to the page. In this order: no answer at all; a status that decides
 * alone; the word the routes send beside their sentence; then the status. Sentences are never
 * compared: a refusal whose word the page does not know is shown with the server's own sentence.
 */
export function refusalOf(error: unknown): Refused {
  if (!(error instanceof ApiError)) return { kind: "no_reply", status: null, detail: null, runId: null };
  const { status, detail, body } = error;
  const reason = isObject(body) && typeof body.reason === "string" && FROM_SERVER.has(body.reason) ? (body.reason as RefusalKind) : null;
  const kind = BY_STATUS[status] ?? reason ?? (status >= 500 ? "failed" : "other");
  // The id of a run goes only with a person's own run that is still going.
  const runId = kind === "own_run" && isObject(body) && isRunId(body.runId) ? body.runId : null;
  return { kind, status, detail, runId };
}
