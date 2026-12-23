// The standing orders' seven routes as the Ask page calls them (#1169): keep an answered question,
// list, renew and delete one's own, read an order's findings, and the administrator's list and stop.
//
// A question, a record, a value and what a tool ran with are text from outside, as in a run
// (api.ts). Nothing here reads meaning out of one. Of a response the page sends back an order's id
// alone, checked to be a UUID, and makes one address: `/ask/<run id>`, from an id checked the same way.
//
// What an administrator's row or a withheld finding must not hold is not read, so it is not there to
// draw even when a response wrongly holds it.
import { ApiBodyError, ApiError } from "@/config/api";
import { isObject, isRunId, list, request, single, text, type FactValue } from "@/features/ask/api";

export type OrderState = "active" | "paused" | "stopped";

/** What the author's list and the administrator's both say of an order. Times are in milliseconds. */
interface Shared {
  id: string;
  question: string;
  state: OrderState;
  /** Why it is not active: the server's word and its sentence. */
  stateReason: string | null;
  stateLabel: string | null;
  /** By the server's clock. The page never works this out from its own. */
  expired: boolean;
  expiresAt: number;
  /** The last run's outcome word, or `budget`, which no run wrote and which has no time of its own. */
  lastOutcome: string | null;
  lastOutcomeLabel: string | null;
  lastRunAt: number | null;
}

/** The last outcomes that no run wrote (`orders.OUTCOMES` in backend/app/agent/orders.py). Such a word
 *  is written over the last run's own, whose time stays, so the two never make one sentence. */
const NO_RUN_WROTE: ReadonlySet<string> = new Set(["budget"]);
export const isNoRun = (order: Shared): boolean => order.lastOutcome !== null && NO_RUN_WROTE.has(order.lastOutcome);

export interface Order extends Shared {
  renewedAt: number | null;
  nextRunAt: number;
  fromRunId: string | null;
  lastRunId: string | null;
  lastAnsweredAt: number | null;
}

export interface ListedOrder extends Shared {
  author: string;
}

/** One value stated at a place. `ran` is what its call ran with: the trail's text, never read into an object. */
export interface Stated {
  value: FactValue;
  ran: string | null;
  coverage: [string, FactValue][];
}

const HOWS = ["changed", "now_stated", "no_longer_stated", "ambiguous"] as const;
export type How = (typeof HOWS)[number];
const KINDS = ["changed", "stated_differently", "not_compared"] as const;
export type FindingKind = (typeof KINDS)[number];

export interface Change {
  tool: string;
  record: string;
  field: string;
  how: How;
  before: Stated[];
  after: Stated[];
}

/** A finding read with a permission its author has since lost is its id and its time, and nothing else. */
export type Finding =
  | { id: string; createdAt: number; withheld: true }
  | {
      id: string;
      createdAt: number;
      withheld: false;
      kind: FindingKind;
      runId: string | null;
      changes: Change[];
      provider: string | null;
      model: string | null;
    };

// --- Reading a body ------------------------------------------------------------------------------

/** What makes a body unreadable: the page then says it could not read it, never that there is nothing. */
function unreadable(what: string): never {
  throw new ApiBodyError(200, new TypeError(what));
}

const time = (value: unknown): number | null => {
  const at = typeof value === "string" ? Date.parse(value) : NaN;
  return Number.isNaN(at) ? null : at;
};
const runId = (value: unknown): string | null => (isRunId(value) ? value : null);
const oneOf = <T extends string>(words: readonly T[], value: unknown): T | null => words.find((word) => word === value) ?? null;

/** Every entry of a list, or no list at all: an entry the page cannot read is not left out in silence. */
function every<T>(body: unknown, key: string, one: (entry: Record<string, unknown>) => T): T[] {
  const entries = isObject(body) ? body[key] : null;
  if (!Array.isArray(entries)) return unreadable(`the body has no list of ${key}`);
  return entries.map((entry) => (isObject(entry) ? one(entry) : unreadable(`an entry of ${key} is no object`)));
}

function asShared(entry: Record<string, unknown>): Shared {
  const state = oneOf(["active", "paused", "stopped"] as const, entry.state);
  const expiresAt = time(entry.expiresAt);
  if (!isRunId(entry.id) || typeof entry.question !== "string" || state === null || expiresAt === null || typeof entry.expired !== "boolean") {
    return unreadable("an entry is no standing order");
  }
  return {
    id: entry.id,
    question: entry.question,
    state,
    stateReason: text(entry.stateReason),
    stateLabel: text(entry.stateLabel),
    expired: entry.expired,
    expiresAt,
    lastOutcome: text(entry.lastOutcome),
    lastOutcomeLabel: text(entry.lastOutcomeLabel),
    lastRunAt: time(entry.lastRunAt),
  };
}

function asOrder(entry: Record<string, unknown>): Order {
  const nextRunAt = time(entry.nextRunAt);
  if (nextRunAt === null) return unreadable("a standing order has no next run");
  return {
    ...asShared(entry),
    renewedAt: time(entry.renewedAt),
    nextRunAt,
    fromRunId: runId(entry.fromRunId),
    lastRunId: runId(entry.lastRunId),
    lastAnsweredAt: time(entry.lastAnsweredAt),
  };
}

function asListed(entry: Record<string, unknown>): ListedOrder {
  return { ...asShared(entry), author: text(entry.author) ?? "" };
}

function asStated(side: Record<string, unknown>): Stated {
  const value = single(side.value);
  if (value === null) return unreadable("a finding's value is not one value");
  const coverage = isObject(side.coverage) ? Object.entries(side.coverage) : [];
  return {
    value,
    ran: text(side.ran),
    coverage: coverage.flatMap(([field, held]): [string, FactValue][] => {
      const left = single(held);
      return left === null ? [] : [[field, left]];
    }),
  };
}

function asChange(change: Record<string, unknown>): Change {
  const how = oneOf(HOWS, change.how);
  if (how === null) return unreadable("a change does not say how it differs");
  return {
    tool: text(change.tool) ?? "",
    record: text(change.record) ?? "",
    field: text(change.field) ?? "",
    how,
    before: list(change.before, asStated),
    after: list(change.after, asStated),
  };
}

function asFinding(entry: Record<string, unknown>): Finding {
  const createdAt = time(entry.createdAt);
  if (!isRunId(entry.id) || createdAt === null) return unreadable("an entry is no finding");
  // Withheld for whatever reason it names: nothing else of it is read.
  if (entry.withheld !== null && entry.withheld !== undefined) return { id: entry.id, createdAt, withheld: true };
  const kind = oneOf(KINDS, entry.kind);
  if (kind === null) return unreadable("a finding has no kind");
  return {
    id: entry.id,
    createdAt,
    withheld: false,
    kind,
    runId: runId(entry.runId),
    changes: list(entry.changes, asChange),
    provider: text(entry.provider),
    model: text(entry.model),
  };
}

// --- The requests ----------------------------------------------------------------------------------

/** What was read, and the server's own clock when it answered, if it said. */
export interface Timed<T> {
  held: T;
  serverTime: number | null;
}

export async function readOrders(organizationId: string, signal?: AbortSignal): Promise<Timed<Order[]>> {
  const { body, serverTime } = await request("/agent/orders", organizationId, { signal });
  return { held: every(body, "orders", asOrder), serverTime };
}

/** Keep an answered run by its id. The question, its permissions and its answer are the server's to take from it. */
export async function keepOrder(runId: string, organizationId: string): Promise<Order> {
  const { body } = await request("/agent/orders", organizationId, { method: "POST", json: { runId } });
  return isObject(body) ? asOrder(body) : unreadable("the body is no standing order");
}

export async function renewOrder(orderId: string, organizationId: string): Promise<Order> {
  const { body } = await request(`/agent/orders/${orderId}/renew`, organizationId, { method: "POST" });
  return isObject(body) ? asOrder(body) : unreadable("the body is no standing order");
}

export async function deleteOrder(orderId: string, organizationId: string): Promise<void> {
  await request(`/agent/orders/${orderId}`, organizationId, { method: "DELETE" });
}

export async function readFindings(orderId: string, organizationId: string, signal?: AbortSignal): Promise<Timed<Finding[]>> {
  const { body, serverTime } = await request(`/agent/orders/${orderId}/findings`, organizationId, { signal });
  return { held: every(body, "findings", asFinding), serverTime };
}

export async function readEveryOrder(organizationId: string, signal?: AbortSignal): Promise<ListedOrder[]> {
  const { body } = await request("/agent/orders/all", organizationId, { signal });
  return every(body, "orders", asListed);
}

export async function stopOrder(orderId: string, organizationId: string): Promise<ListedOrder> {
  const { body } = await request(`/agent/orders/${orderId}/stop`, organizationId, { method: "POST" });
  return isObject(body) ? asListed(body) : unreadable("the body is no standing order");
}

// --- Refusals --------------------------------------------------------------------------------------

/** The routes' words for a refusal (`REFUSALS` in backend/app/api/agent_orders.py). */
const FROM_SERVER = [
  "not_a_session",
  "organization_changed",
  "not_an_administrator",
  "no_order_here",
  "orders_off",
  "agent_off",
  "ai_off",
  "no_run",
  "permissions_lowered",
  "not_answered",
  "too_old",
  "already_kept",
  "person_limit",
  "organization_limit",
  "no_order",
  "stopped",
  "no_read_permissions",
] as const;

/** `no_reply`: nothing came back, or nothing that could be read, so a press may have been done.
 *  `failed`: an error of the server's own, which says no more. `other`: a refusal in the server's
 *  sentence alone, with a word the page does not know or none. */
export type OrderRefusalWord = (typeof FROM_SERVER)[number] | "signed_out" | "no_reply" | "failed" | "other";

export interface OrderRefused {
  word: OrderRefusalWord;
  /** The server's own sentence, when it sent one. */
  detail: string | null;
}

/** What a failed request means to the page: no answer; a session that ended; the word the routes
 *  send beside their sentence; then the status. Sentences are never compared. */
export function orderRefusalOf(error: unknown): OrderRefused {
  if (!(error instanceof ApiError)) return { word: "no_reply", detail: null };
  const { status, detail, body } = error;
  if (status === 401) return { word: "signed_out", detail };
  const word = isObject(body) ? oneOf(FROM_SERVER, body.reason) : null;
  return { word: word ?? (status >= 500 ? "failed" : "other"), detail };
}

/** Whether a press may have been done all the same: the page cannot say, and offers to read the list. */
export const isUnclear = (refused: OrderRefused): boolean => refused.word === "no_reply" || refused.word === "failed";
