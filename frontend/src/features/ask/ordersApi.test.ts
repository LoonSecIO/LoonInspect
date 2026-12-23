/** The standing orders' client (#1169): what each of the seven routes is sent, what a body that is not
 *  the one asked for reads as, and what each way of being refused means. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiBodyError, ApiError } from "@/config/api";
import { REQUEST_MS } from "@/features/ask/api";
import { FINDINGS, LISTED, ORDER_REFUSALS, ORDERS } from "@/features/ask/orderFixtures";
import { deleteOrder, isUnclear, keepOrder, orderRefusalOf, readEveryOrder, readFindings, readOrders, renewOrder, stopOrder } from "@/features/ask/ordersApi";
import { ORGANIZATION, serve } from "@/features/ask/testing";

vi.stubGlobal("document", { cookie: "" });
const { id } = ORDERS.ANSWERED;
const answering = (route: string, body: unknown, status = 200) => serve({ [route]: () => ({ status, body }) }, () => Date.parse("2026-12-22T12:00:00Z"));

afterEach(() => {
  vi.useRealTimers();
});

describe("each request", () => {
  it.each([
    ["GET /api/agent/orders", () => readOrders(ORGANIZATION), { orders: [ORDERS.ANSWERED] }, undefined],
    ["POST /api/agent/orders", () => keepOrder("a-run", ORGANIZATION), ORDERS.ANSWERED, { runId: "a-run" }],
    [`POST /api/agent/orders/${id}/renew`, () => renewOrder(id, ORGANIZATION), ORDERS.ANSWERED, undefined],
    [`DELETE /api/agent/orders/${id}`, () => deleteOrder(id, ORGANIZATION), {}, undefined],
    [`GET /api/agent/orders/${id}/findings`, () => readFindings(id, ORGANIZATION), { findings: [FINDINGS.CHANGED] }, undefined],
    ["GET /api/agent/orders/all", () => readEveryOrder(ORGANIZATION), { orders: [LISTED.ANSWERED] }, undefined],
    [`POST /api/agent/orders/${id}/stop`, () => stopOrder(id, ORGANIZATION), LISTED.ANSWERED, undefined],
  ] as const)("goes to its route once, for the organization the page shows, with no more than it needs: %s", async (route, send, body, sends) => {
    const sent = answering(route, body);
    await send();
    const [method, path] = route.split(" ");
    expect(sent).toEqual([{ method, path, organization: ORGANIZATION, body: sends }]);
  });

  it("is given up as no reply when the server does not answer in time", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", (_url: string, init: RequestInit) => new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new DOMException("x", "AbortError")))));
    const refused = renewOrder(id, ORGANIZATION).catch(orderRefusalOf);
    await vi.advanceTimersByTimeAsync(REQUEST_MS);
    expect(await refused).toEqual({ word: "no_reply", detail: null });
  });
});

describe("a body", () => {
  it("gives the server's clock beside what it holds", async () => {
    answering("GET /api/agent/orders", { orders: [] });
    expect(await readOrders(ORGANIZATION)).toEqual({ held: [], serverTime: Date.parse("2026-12-22T12:00:00Z") });
  });

  it("of an administrator's row or a withheld finding gives only the keys the page may draw", async () => {
    answering("GET /api/agent/orders/all", { orders: [{ ...LISTED.ANSWERED, answer: "x", changes: [], permissions: ["device:read"], lastRunId: ORDERS.ANSWERED.lastRunId }] });
    const [row] = await readEveryOrder(ORGANIZATION);
    expect(Object.keys(row).sort()).toEqual(["author", "expired", "expiresAt", "id", "lastOutcome", "lastOutcomeLabel", "lastRunAt", "question", "state", "stateLabel", "stateReason"]);
    answering(`GET /api/agent/orders/${id}/findings`, { findings: [{ ...FINDINGS.CHANGED, withheld: "permissions_lowered" }] });
    const { held } = await readFindings(id, ORGANIZATION);
    expect(held).toEqual([{ id: FINDINGS.CHANGED.id, createdAt: Date.parse(FINDINGS.CHANGED.createdAt), withheld: true }]);
  });

  it.each([
    ["no id", { ...ORDERS.ANSWERED, id: "7" }],
    ["no question", { ...ORDERS.ANSWERED, question: null }],
    ["an unknown state", { ...ORDERS.ANSWERED, state: "asleep" }],
    ["no expiry", { ...ORDERS.ANSWERED, expiresAt: "soon" }],
    ["no word on whether it expired", { ...ORDERS.ANSWERED, expired: "no" }],
    ["no next run", { ...ORDERS.ANSWERED, nextRunAt: null }],
    ["a list in place of an order", [ORDERS.ANSWERED]],
  ])("that is an order with %s is unreadable", async (_name, body) => {
    answering("POST /api/agent/orders", body, 201);
    await expect(keepOrder("a-run", ORGANIZATION)).rejects.toBeInstanceOf(ApiBodyError);
  });
});

describe("a refusal", () => {
  it.each(Object.entries(ORDER_REFUSALS))("is known by its word: %s", (word, { status, body }) => {
    const refused = orderRefusalOf(new ApiError(status, body.detail, body));
    expect(refused).toEqual({ word, detail: body.detail });
    expect(isUnclear(refused)).toBe(false);
  });

  it.each([
    ["no answer at all", new TypeError("Failed to fetch"), "no_reply", true],
    ["an answer that could not be read", new ApiBodyError(200, new TypeError("x")), "no_reply", true],
    ["an error of the server's own", new ApiError(502, null), "failed", true],
    ["an error of the server's own that names a word", new ApiError(503, "x", { reason: "orders_off" }), "orders_off", false],
    ["a session that ended, whatever word it holds", new ApiError(401, "x", { reason: "orders_off" }), "signed_out", false],
    ["a word the page does not know", new ApiError(409, "x", { reason: "newer" }), "other", false],
    ["a word every object has", new ApiError(409, "x", { reason: "constructor" }), "other", false],
    ["one of the page's own words, which no server sends", new ApiError(409, "x", { reason: "no_reply" }), "other", false],
    ["no body", new ApiError(404, null), "other", false],
  ])("is read from %s", (_name, error, word, unclear) => {
    const refused = orderRefusalOf(error);
    expect(refused.word).toBe(word);
    expect(isUnclear(refused)).toBe(unclear);
  });
});
