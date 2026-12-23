// @vitest-environment jsdom
/** A person's own standing orders on the Ask page (#1169): every state an order can be in, the two
 *  presses its author has, each way either is refused, and what is shown while a switch is off.
 *
 *  Each response is from orderFixtures.ts, which the server's own code wrote. Where a test changes
 *  one, it says what it changed. */
import { act, cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { askEnglish, askGerman } from "@/features/ask/copy";
import { BY_REASON, FINDINGS, LISTED, NOW, ORDER_REFUSALS, ORDERS } from "@/features/ask/orderFixtures";
import { ordersEnglish, ordersGerman } from "@/features/ask/ordersCopy";
import { StandingOrders } from "@/features/ask/StandingOrders";
import { ADMINISTRATOR, ALL_ON, expectInert, held, HOSTILE, never, noReply, ORGANIZATION, paths, press, READER, serve, settle, show, signIn, switches, type Reply, type Sent } from "@/features/ask/testing";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import type { Locale } from "@/i18n/LocaleContext";

const LIST = "GET /api/agent/orders";
const WORDS = { en: ordersEnglish, de: ordersGerman };
const at = (iso: string | null, locale: Locale = "en") => new Date(iso ?? "").toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
const day = (iso: string, locale: Locale = "en") => new Date(iso).toLocaleDateString(locale, { dateStyle: "medium" });
const text = (element: Element | null = document.body) => (element?.textContent ?? "").replace(/\s+/g, " ");

type Wire = Omit<(typeof ORDERS)[keyof typeof ORDERS], "lastOutcome" | "lastOutcomeLabel"> & { lastOutcome: string | null; lastOutcomeLabel: string | null };
type Routes = Parameters<typeof serve>[0];
let sent: Sent[];

/** The page's own list with `orders` in it. Each order's findings are none, unless a test says otherwise. */
async function open(orders: readonly object[], { locale = "en" as Locale, routes = {} as Routes, clock = undefined as (() => number) | undefined, at: address = "/ask" } = {}) {
  const none: Routes = Object.fromEntries((orders as readonly Wire[]).map((order) => [`GET /api/agent/orders/${order.id}/findings`, () => ({ status: 200, body: { findings: [] } })]));
  sent = serve({ [LIST]: () => ({ status: 200, body: { orders } }), ...none, ...routes }, clock);
  const page = show(<StandingOrders organizationId={ORGANIZATION} />, { locale, at: address });
  await settle();
  return page;
}
const card = (index = 0) => document.querySelectorAll<HTMLElement>("[data-order]")[index];
const answers = (body: unknown, status = 200) => (): Reply => ({ status, body });

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse(NOW));
  signIn(READER);
  switches(ALL_ON);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe.each(["en", "de"] as const)("the list in %s", (locale) => {
  const words = WORDS[locale];
  const outcome = (order: Wire) => (locale === "de" ? askGerman.outcomeWords[order.lastOutcome ?? ""] : order.lastOutcomeLabel);

  it("says that it is being read, and then that there are none", async () => {
    let answer: (reply: Reply) => void = () => {};
    sent = serve({ [LIST]: () => new Promise<Reply>((resolve) => (answer = resolve)) });
    show(<StandingOrders organizationId={ORGANIZATION} />, { locale });
    await settle();
    expect(screen.getByRole("heading", { level: 2, name: words.title })).toBeTruthy();
    expect(screen.getByText(words.reading)).toBeTruthy();
    expect(screen.queryByText(words.none)).toBeNull();
    answer({ status: 200, body: { orders: [] } });
    await settle();
    expect(screen.queryByText(words.reading)).toBeNull();
    expect(screen.getByText(words.none)).toBeTruthy();
    expect(screen.getByText(words.intro)).toBeTruthy();
    expect(paths(sent)).toEqual([LIST]);
  });

  it("shows an order that ran: its state, its next time, how long it lasts, how it was last asked, and a way to that answer", async () => {
    const order = ORDERS.ANSWERED;
    await open([order], { locale });
    expect(within(card()).getByRole("heading", { level: 3, name: order.question })).toBeTruthy();
    expect(text(card())).toContain(`${words.active} ${words.askedAgain(at(order.nextRunAt, locale))} ${words.lastsUntil(day(order.expiresAt, locale))}`);
    expect(text(card())).toContain(`${words.lastAskedEnded(at(order.lastRunAt, locale))} ${outcome(order)}`);
    expect(within(card()).getByRole("link", { name: locale === "de" ? askGerman.showIt : askEnglish.showIt }).getAttribute("href")).toBe(`/ask/${order.lastRunId}`);
    // The last run was the last checked answer, so it is not said twice.
    expect(text(card())).not.toContain(words.lastChecked(at(order.lastAnsweredAt, locale)));
    expect(within(card()).getAllByRole("button").map((button) => button.textContent)).toEqual([words.renew, words.delete]);
    // The list's buttons read alike, so each says which question it is about.
    for (const button of within(card()).getAllByRole("button")) {
      expect(document.getElementById(button.getAttribute("aria-describedby") ?? "")?.textContent).toBe(order.question);
    }
  });

  it("shows an order that has not run yet with the answer it was kept from, and asks for no findings of it", async () => {
    const order = ORDERS.FRESH;
    await open([order], { locale });
    expect(text(card())).toContain(`${words.notAskedAgain} ${words.lastChecked(at(order.lastAnsweredAt, locale))}`);
    expect(within(card()).getByRole("link").getAttribute("href")).toBe(`/ask/${order.fromRunId}`);
    expect(screen.queryByRole("heading", { name: words.findings })).toBeNull();
    expect(paths(sent)).toEqual([LIST]);
  });

  it("names the last checked answer beside a last run that gave none", async () => {
    const order = ORDERS.MISSED;
    await open([order], { locale });
    expect(text(card())).toContain(`${words.lastAskedEnded(at(order.lastRunAt, locale))} ${outcome(order)}`);
    expect(text(card())).toContain(words.lastChecked(at(order.lastAnsweredAt, locale)));
  });

  it("never joins a used-up budget to the day of the last run", async () => {
    const order = ORDERS.NO_ROOM;
    await open([order], { locale });
    const budget = locale === "de" ? ordersGerman.outcomes.budget : (order.lastOutcomeLabel ?? "");
    // The day of the last run ends its own sentence, with nothing of how it ended.
    expect(text(card())).toContain(words.lastAsked(at(order.lastRunAt, locale)));
    expect(text(card())).not.toContain(words.lastAskedEnded(at(order.lastRunAt, locale)));
    // The budget has a line of its own, which holds no time and no other word.
    const [line] = [...card().querySelectorAll("p")].filter((p) => text(p).includes(budget));
    expect(text(line)).toBe(budget);
    expect(text(card())).toContain(`${words.active} ${words.due(at(order.nextRunAt, locale))} ${words.lastsUntil(day(order.expiresAt, locale))}`);
    expect(text(card())).not.toContain(words.oneAtATime);
  });

  it("says an expired order is one by the server's word, whatever this browser's clock says", async () => {
    const order = ORDERS.EXPIRED;
    await open([order], { locale });
    expect(text(card())).toContain(`${words.expired(day(order.expiresAt, locale))} ${words.expiredNext}`);
    expect(text(card())).not.toContain(words.active);
    expect(within(card()).getByRole("button", { name: words.renew }).className).toContain("bg-primary");
    cleanup();
    // The same day, and the server does not call it expired: neither does the page.
    await open([{ ...order, expired: false }], { locale });
    expect(text(card())).toContain(words.active);
    expect(text(card())).not.toContain(words.expired(day(order.expiresAt, locale)));
    cleanup();
    await open([{ ...ORDERS.ANSWERED, expired: true }], { locale });
    expect(text(card())).toContain(words.expired(day(ORDERS.ANSWERED.expiresAt, locale)));
  });

  it.each(Object.keys(BY_REASON) as (keyof typeof BY_REASON)[])("says why an order is not active: %s", async (word) => {
    const order = BY_REASON[word].own;
    await open([order], { locale });
    const why = locale === "de" ? ordersGerman.reasons[word] : order.stateLabel;
    expect(why).toBeTruthy();
    const lines = [...card().querySelectorAll("p")].map((p) => text(p).trim());
    expect(lines).toContain(why);
    expect(text(card())).not.toContain(words.active);
    const buttons = within(card()).getAllByRole("button").map((button) => button.textContent);
    if (order.state === "stopped") {
      expect(lines).toContain(words.stoppedNext);
      expect(buttons).toEqual([words.delete]);
    } else {
      expect(buttons).toEqual([words.renew, words.delete]);
      expect(within(card()).getByRole("button", { name: words.renew }).className).toContain("bg-primary");
      expect(text(card())).toContain(words.lastsUntil(day(order.expiresAt, locale)));
    }
  });

  it("renews with one press, however often it is pressed, and says until when", async () => {
    const order = ORDERS.EXPIRED;
    const route = `POST /api/agent/orders/${order.id}/renew`;
    let answer: (reply: Reply) => void = () => {};
    await open([order], { locale, routes: { [route]: () => new Promise<Reply>((resolve) => (answer = resolve)) } });
    press(words.renew, card());
    await settle();
    expect(held()).toBe(words.renewing);
    press(words.renewing, card());
    press(words.renewing, card());
    await settle();
    expect(paths(sent).filter((path) => path === route)).toHaveLength(1);
    expect(sent.at(-1)).toMatchObject({ body: undefined, organization: ORGANIZATION });
    answer({ status: 200, body: ORDERS.RENEWED });
    await settle();
    expect(within(card()).getByText(words.renewed(day(ORDERS.RENEWED.expiresAt, locale))).getAttribute("role")).toBe("status");
    // The order is drawn as the server answered, and the keyboard has not moved.
    expect(text(card())).toContain(words.active);
    expect(text(card())).not.toContain(words.expiredNext);
    expect(held()).toBe(words.renew);
  });

  it("asks once more before it deletes, sends nothing on Cancel, and says it is done where the list still is", async () => {
    const order = ORDERS.ANSWERED;
    const route = `DELETE /api/agent/orders/${order.id}`;
    await open([order], { locale, routes: { [route]: () => ({ status: 204 }) } });
    const before = sent.length;
    press(words.delete, card());
    const group = within(card()).getByRole("group");
    expect(document.getElementById(group.getAttribute("aria-labelledby") ?? "")?.textContent).toBe(words.deleteQuestion);
    // On Cancel, and not on the button that deletes: a key held down answers nothing.
    expect(held()).toBe(words.cancel);
    expect(within(card()).queryByRole("button", { name: words.renew })).toBeNull();
    press(words.cancel, card());
    await settle();
    expect(held()).toBe(words.delete);
    expect(within(card()).queryByRole("group")).toBeNull();
    expect(sent).toHaveLength(before);
    press(words.delete, card());
    press(words.delete, within(card()).getByRole("group"));
    await settle();
    expect(sent.slice(before)).toEqual([{ method: "DELETE", path: `/api/agent/orders/${order.id}`, organization: ORGANIZATION, body: undefined }]);
    expect(card()).toBeUndefined();
    expect(screen.getByText(words.deleted).getAttribute("role")).toBe("status");
    expect(held()).toBe(words.title);
  });

  it("shows, while standing orders are off, what is off, that they can be read and deleted, and no way to renew", async () => {
    switches(["agent", "ai_features"]);
    await open([ORDERS.ANSWERED, ORDERS.NO_ROOM], { locale });
    expect(screen.getByText(words.refusals.orders_off)).toBeTruthy();
    expect(screen.getByText(words.untilOn)).toBeTruthy();
    expect(text(card())).toContain(`${words.onHold} ${words.lastsUntil(day(ORDERS.ANSWERED.expiresAt, locale))}`);
    expect(text(card())).not.toContain(words.active);
    expect(text(card())).not.toContain(words.askedAgain(at(ORDERS.ANSWERED.nextRunAt, locale)));
    // Nothing is asked again, so nothing waits for room in a budget.
    expect(text(card(1))).not.toContain(locale === "de" ? ordersGerman.outcomes.budget : (ORDERS.NO_ROOM.lastOutcomeLabel ?? "-"));
    for (const index of [0, 1]) expect(within(card(index)).getAllByRole("button").map((button) => button.textContent)).toEqual([words.delete]);
    // Ask itself is on, so the last answer still opens.
    expect(within(card()).getByRole("link").getAttribute("href")).toBe(`/ask/${ORDERS.ANSWERED.lastRunId}`);
  });

  it("while AI features are off, says so in the product's sentence", async () => {
    switches(["agent", "agent_standing_orders"]);
    await open([ORDERS.ANSWERED], { locale });
    expect(screen.getByText((locale === "de" ? de : en).flagGate.areas.ai_features.offDescription)).toBeTruthy();
    expect(screen.getByText(words.untilOn)).toBeTruthy();
    expect(screen.queryByText(words.refusals.orders_off)).toBeNull();
    expect(text(card())).toContain(words.onHold);
  });

  it("while Ask is off, repeats no sentence of the page above and links to no answer", async () => {
    switches(["agent_standing_orders", "ai_features"]);
    await open([ORDERS.ANSWERED, ORDERS.FRESH], { locale });
    expect(screen.getByText(words.untilOn)).toBeTruthy();
    expect(screen.queryByText((locale === "de" ? askGerman : askEnglish).refusals.agent_off)).toBeNull();
    expect(screen.queryAllByRole("link")).toEqual([]);
    expect(within(card()).queryByRole("button", { name: words.renew })).toBeNull();
    expect(within(card()).getByRole("button", { name: words.delete })).toBeTruthy();
  });

  it.each(Object.keys(ORDER_REFUSALS) as (keyof typeof ORDER_REFUSALS)[])("says why a renewal was refused: %s", async (word) => {
    const refusal = ORDER_REFUSALS[word];
    const shared = (askGerman.refusals as Record<string, string>)[word];
    await open([ORDERS.EXPIRED], { locale, routes: { [`POST /api/agent/orders/${ORDERS.EXPIRED.id}/renew`]: () => refusal } });
    press(words.renew, card());
    await settle();
    const sentence = locale === "en" ? refusal.body.detail : (ordersGerman.refusals[word] ?? shared);
    expect(sentence).toBeTruthy();
    expect(screen.getAllByRole("alert").map((alert) => text(alert.querySelector("p")))).toEqual([sentence]);
    expect(text()).not.toContain(words.renewed(day(ORDERS.EXPIRED.expiresAt, locale)));
  });

  it.each([
    ["no reply", noReply, "noReply"],
    ["an error of the server's own", answers({ detail: "Internal Server Error" }, 500), "failed"],
  ] as const)("does not say whether a delete was done after %s, and offers to read the list", async (_name, reply, name) => {
    const order = ORDERS.ANSWERED;
    let kept = [order] as object[];
    await open([order], { locale, routes: { [LIST]: () => ({ status: 200, body: { orders: kept } }), [`DELETE /api/agent/orders/${order.id}`]: reply } });
    press(words.delete, card());
    press(words.delete, within(card()).getByRole("group"));
    await settle();
    expect(text(within(card()).getByRole("alert"))).toContain(words[name]);
    expect(text()).not.toContain(words.deleted);
    kept = [];
    press(words.readAgain, card());
    expect(held()).toBe(order.question);
    await settle();
    expect(paths(sent).filter((path) => path === LIST)).toHaveLength(2);
    // It was done after all: the order is gone, and the keyboard is on the list's heading.
    expect(card()).toBeUndefined();
    expect(held()).toBe(words.title);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("when an order is due", () => {
  const due = { ...ORDERS.ANSWERED, nextRunAt: "2026-12-22T12:30:00Z" };
  const waiting = `${ordersEnglish.due(at(due.nextRunAt))} ${ordersEnglish.oneAtATime}`;

  it("says so at that moment, and an hour later what else it may be waiting for, with no request in between", async () => {
    await open([due]);
    const before = sent.length;
    expect(text(card())).toContain(ordersEnglish.askedAgain(at(due.nextRunAt)));
    await act(() => vi.advanceTimersByTimeAsync(29 * 60_000));
    expect(text(card())).not.toContain(waiting);
    await act(() => vi.advanceTimersByTimeAsync(61_000));
    expect(text(card())).toContain(waiting);
    await act(() => vi.advanceTimersByTimeAsync(59 * 60_000));
    expect(text(card())).toContain(waiting);
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(text(card())).toContain(ordersEnglish.overdue(at(due.nextRunAt)));
    expect(text(card())).not.toContain(ordersEnglish.oneAtATime);
    expect(sent).toHaveLength(before);
  });

  it("goes by the server's clock and not by this browser's", async () => {
    // This browser is an hour behind the server.
    vi.setSystemTime(Date.parse(NOW) - 3_600_000);
    await open([{ ...due, nextRunAt: "2026-12-22T11:45:00Z" }], { clock: () => Date.now() + 3_600_000 });
    expect(text(card())).toContain(ordersEnglish.due(at("2026-12-22T11:45:00Z")));
  });

  it("counts from a renewal that came after the day it was due", async () => {
    await open([ORDERS.RENEWED]);
    vi.setSystemTime(Date.parse(NOW) + 1000);
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(text(card())).toContain(ordersEnglish.due(at(ORDERS.RENEWED.renewedAt)));
    expect(text(card())).not.toContain(at(ORDERS.RENEWED.nextRunAt));
  });

  it("is not said of an order that is paused, stopped or expired", async () => {
    const past = "2026-12-22T09:00:00Z";
    await open([{ ...BY_REASON.generation.own, nextRunAt: past }, { ...BY_REASON.administrator.own, id: ORDERS.MISSED.id, nextRunAt: past }, { ...ORDERS.EXPIRED, nextRunAt: past }]);
    expect(document.querySelectorAll("[data-order]")).toHaveLength(3);
    expect(text()).not.toContain(at(past));
  });

  it("says nothing of a budget on an order that is not waiting for its turn", async () => {
    const budget = { lastOutcome: "budget", lastOutcomeLabel: ORDERS.NO_ROOM.lastOutcomeLabel };
    await open([{ ...BY_REASON.generation.own, ...budget }, { ...BY_REASON.administrator.own, id: ORDERS.MISSED.id, ...budget }, { ...ORDERS.EXPIRED, ...budget }]);
    expect(document.querySelectorAll("[data-order]")).toHaveLength(3);
    expect(text()).not.toContain("budget");
    expect(text(card(2))).toContain(ordersEnglish.lastAsked(at(ORDERS.EXPIRED.lastRunAt)));
  });
});

describe("the list while a switch is off", () => {
  it.each([
    ["standing orders", ["agent", "ai_features"]],
    ["Ask", ["agent_standing_orders", "ai_features"]],
    ["AI features", ["agent", "agent_standing_orders"]],
  ])("is not drawn for a person who keeps none: %s", async (_name, on) => {
    switches(on);
    const { container } = await open([]);
    expect(container.textContent).toBe("");
    expect(paths(sent)).toEqual([LIST]);
  });

  it("is still said to be unread when it could not be read, and not to be empty", async () => {
    switches(["agent"]);
    await open([], { routes: { [LIST]: noReply } });
    expect(text()).toContain(ordersEnglish.unread);
    expect(text()).not.toContain(ordersEnglish.none);
  });

  it("stays after the last order in it was deleted, to say so", async () => {
    switches(["agent"]);
    await open([ORDERS.ANSWERED], { routes: { [`DELETE /api/agent/orders/${ORDERS.ANSWERED.id}`]: () => ({ status: 204 }) } });
    press(ordersEnglish.delete, card());
    press(ordersEnglish.delete, within(card()).getByRole("group"));
    await settle();
    expect(screen.getByText(ordersEnglish.deleted)).toBeTruthy();
    expect(held()).toBe(ordersEnglish.title);
    expect(screen.queryByText(ordersEnglish.untilOn)).toBeNull();
    expect(screen.queryByText(ordersEnglish.none)).toBeNull();
  });

  it("is as if on when the switches could not be read, with no word about a switch", async () => {
    switches("failed");
    await open([ORDERS.ANSWERED]);
    expect(text(card())).toContain(ordersEnglish.active);
    expect(within(card()).getByRole("button", { name: ordersEnglish.renew })).toBeTruthy();
    expect(text()).not.toContain(ordersEnglish.untilOn);
    // Ask is closed while its switch cannot be read, so an answer has nowhere to open.
    expect(screen.queryAllByRole("link")).toEqual([]);
  });
});

describe("a list that could not be read", () => {
  it.each([
    ["no reply", noReply],
    ["an error of the server's own", answers({ detail: "x" }, 500)],
    ["a body that is no list", answers({ detail: "x" })],
    ["a list with an entry that is no order", answers({ orders: [ORDERS.ANSWERED, { id: "x" }] })],
    ["an order in a state the page does not know", answers({ orders: [{ ...ORDERS.ANSWERED, state: "asleep" }] })],
    ["an order whose expiry is not said", answers({ orders: [{ ...ORDERS.ANSWERED, expired: null }] })],
  ])("says so, never that there are none, and reads it again when asked: %s", async (_name, reply) => {
    let answer: () => Reply | Promise<Reply> = reply;
    await open([], { routes: { [LIST]: () => answer(), [`GET /api/agent/orders/${ORDERS.ANSWERED.id}/findings`]: answers({ findings: [] }) } });
    expect(text()).toContain(ordersEnglish.unread);
    expect(text()).not.toContain(ordersEnglish.none);
    expect(card()).toBeUndefined();
    press(askEnglish.checkAgain);
    await settle();
    // Still not: the button is where it was, with the keyboard on it.
    expect(held()).toBe(askEnglish.checkAgain);
    expect(paths(sent)).toEqual([LIST, LIST]);
    answer = answers({ orders: [ORDERS.ANSWERED] });
    press(askEnglish.checkAgain);
    await settle();
    expect(card()).toBeTruthy();
    expect(text()).not.toContain(ordersEnglish.unread);
    expect(held()).toBe(ordersEnglish.title);
  });

  it("is asked for once however often Check again is pressed while a read is out", async () => {
    let answer: () => Reply | Promise<Reply> = noReply;
    await open([], { routes: { [LIST]: () => answer() } });
    answer = never;
    press(askEnglish.checkAgain);
    press(askEnglish.checkAgain);
    press(askEnglish.checkAgain);
    await settle();
    expect(paths(sent)).toEqual([LIST, LIST]);
  });

  it("gives the server's sentence with it when the server gave one, and only Reload when the organization changed", async () => {
    await open([], { routes: { [LIST]: () => ORDER_REFUSALS.not_a_session } });
    expect(text()).toContain(ordersEnglish.unread);
    expect(text(screen.getByRole("alert"))).toBe(ORDER_REFUSALS.not_a_session.body.detail);
    cleanup();
    await open([], { routes: { [LIST]: () => ORDER_REFUSALS.organization_changed } });
    expect(text(screen.getByRole("alert"))).toContain(ORDER_REFUSALS.organization_changed.body.detail);
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual([en.errors.reload]);
  });

  it("draws nothing for a session that has ended: the product's sign-in takes over", async () => {
    const { container } = await open([], { routes: { [LIST]: answers({ detail: "Not signed in" }, 401) } });
    expect(container.textContent).toBe("");
  });
});

describe("a press on an order", () => {
  const renewal = `POST /api/agent/orders/${ORDERS.ANSWERED.id}/renew`;

  it("on one that is gone says so over the list, reads the list again, and leaves the keyboard on its heading", async () => {
    let kept: object[] = [ORDERS.ANSWERED, ORDERS.MISSED];
    await open(kept, { routes: { [LIST]: () => ({ status: 200, body: { orders: kept } }), [renewal]: () => ORDER_REFUSALS.no_order } });
    kept = [ORDERS.MISSED];
    press(ordersEnglish.renew, card());
    await settle();
    expect(text(screen.getByRole("alert"))).toBe(ORDER_REFUSALS.no_order.body.detail);
    expect(document.querySelectorAll("[data-order]")).toHaveLength(1);
    expect(card().dataset.order).toBe(ORDERS.MISSED.id);
    expect(held()).toBe(ordersEnglish.title);
    expect(paths(sent).filter((path) => path === LIST)).toHaveLength(2);
  });

  it("that finds standing orders off keeps the sentence, takes Renew away, and leaves the keyboard on the question", async () => {
    await open([ORDERS.ANSWERED], { routes: { [renewal]: () => ORDER_REFUSALS.orders_off } });
    press(ordersEnglish.renew, card());
    await settle();
    expect(text(within(card()).getByRole("alert"))).toContain(ORDER_REFUSALS.orders_off.body.detail);
    expect(within(card()).queryByRole("button", { name: ordersEnglish.renew })).toBeNull();
    expect(held()).toBe(ORDERS.ANSWERED.question);
    expect(text(card())).toContain(ordersEnglish.onHold);
    // The flags are not read again: a reload would empty the page while it lasts.
    expect(paths(sent).filter((path) => path.includes("feature-flags"))).toEqual([]);
  });

  it("that finds it stopped meanwhile says so, and shows it as stopped", async () => {
    let kept: object[] = [ORDERS.ANSWERED];
    await open(kept, { routes: { [LIST]: () => ({ status: 200, body: { orders: kept } }), [renewal]: () => ORDER_REFUSALS.stopped } });
    kept = [{ ...BY_REASON.administrator.own, id: ORDERS.ANSWERED.id, question: ORDERS.ANSWERED.question }];
    press(ordersEnglish.renew, card());
    await settle();
    expect(text(within(card()).getByRole("alert"))).toBe(ORDER_REFUSALS.stopped.body.detail);
    expect(text(card())).toContain(BY_REASON.administrator.own.stateLabel);
    expect(within(card()).getAllByRole("button").map((button) => button.textContent)).toEqual([ordersEnglish.delete]);
    expect(held()).toBe(ORDERS.ANSWERED.question);
  });

  it("links to the settings that are off only for a person who can open them", async () => {
    for (const [permissions, links] of [
      [READER, []],
      [ADMINISTRATOR, ["/settings/feature-flags", "/settings/data-sharing"]],
    ] as const) {
      signIn([...permissions]);
      await open([ORDERS.ANSWERED], { routes: { [renewal]: () => ORDER_REFUSALS.ai_off } });
      press(ordersEnglish.renew, card());
      await settle();
      expect(within(screen.getByRole("alert")).queryAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(links);
      cleanup();
    }
  });

  it("shows the server's sentence for a refusal whose word the page does not know, marked as English in German", async () => {
    await open([ORDERS.ANSWERED], { locale: "de", routes: { [renewal]: answers({ detail: "A sentence of a newer server.", reason: "a_newer_word" }, 409) } });
    press(ordersGerman.renew, card());
    await settle();
    expect(screen.getByText("A sentence of a newer server.").getAttribute("lang")).toBe("en");
    cleanup();
    await open([ORDERS.ANSWERED], { routes: { [renewal]: answers({}, 418) } });
    press(ordersEnglish.renew, card());
    await settle();
    expect(text(screen.getByRole("alert"))).toBe(askEnglish.refusedNoReason);
  });
});

describe("an answer's link", () => {
  it("goes once the answer is 30 days old by the server's clock", async () => {
    const order = { ...ORDERS.EXPIRED, lastRunAt: "2026-11-22T12:00:30Z" };
    await open([order]);
    expect(within(card()).getByRole("link").getAttribute("href")).toBe(`/ask/${order.lastRunId}`);
    await act(() => vi.advanceTimersByTimeAsync(31_000));
    expect(within(card()).queryByRole("link")).toBeNull();
  });

  it("is made from a run's id and from nothing else", async () => {
    for (const lastRunId of ["../settings/ai", "https://outside.test", "", 7, null, `${ORDERS.ANSWERED.lastRunId}/stop`]) {
      await open([{ ...ORDERS.ANSWERED, lastRunId }]);
      expect(card()).toBeTruthy();
      expect(screen.queryAllByRole("link")).toEqual([]);
      cleanup();
    }
  });
});

describe("text from outside in an order", () => {
  it.each([
    ["the question", { ...ORDERS.ANSWERED, question: HOSTILE }],
    ["why it is paused, in a word the page does not know", { ...BY_REASON.generation.own, stateReason: "newer", stateLabel: HOSTILE }],
    ["how it ended, in a word the page does not know", { ...ORDERS.ANSWERED, lastOutcome: "newer", lastOutcomeLabel: HOSTILE }],
    ["how it ended, with no label", { ...ORDERS.ANSWERED, lastOutcome: HOSTILE, lastOutcomeLabel: null }],
    ["the budget's sentence", { ...ORDERS.NO_ROOM, lastOutcomeLabel: HOSTILE }],
  ])("is text and nothing else: %s", async (_place, order) => {
    const { container } = await open([order]);
    expectInert(container);
  });

  it("is text and nothing else in a refusal", async () => {
    const { container } = await open([ORDERS.ANSWERED], { routes: { [`POST /api/agent/orders/${ORDERS.ANSWERED.id}/renew`]: answers({ detail: HOSTILE }, 409) } });
    press(ordersEnglish.renew, card());
    await settle();
    expectInert(container);
  });

  it("names a state the server gave no sentence for", async () => {
    await open([{ ...BY_REASON.generation.own, stateReason: null, stateLabel: null }, { ...BY_REASON.administrator.own, id: ORDERS.MISSED.id, stateReason: "newer", stateLabel: null }]);
    expect([...card(0).querySelectorAll("p")].map(text)).toContain(ordersEnglish.paused);
    expect([...card(1).querySelectorAll("p")].map(text)).toContain(ordersEnglish.stopped);
  });
});

describe("the two lists together", () => {
  it("puts the keyboard on the list for the address the Keep panel links to, and not otherwise", async () => {
    await open([], { at: "/ask#standing-orders" });
    expect(held()).toBe(ordersEnglish.title);
    cleanup();
    await open([]);
    expect(document.activeElement).toBe(document.body);
  });

  it("has the administrator's list only for a person who may change feature flags", async () => {
    await open([ORDERS.ANSWERED]);
    expect(screen.queryByText(ordersEnglish.everyTitle)).toBeNull();
    cleanup();
    signIn(ADMINISTRATOR);
    await open([ORDERS.ANSWERED]);
    expect(screen.getByText(ordersEnglish.everyTitle)).toBeTruthy();
  });

  it("reads each again after a press in the other, since one order stands in both", async () => {
    signIn(ADMINISTRATOR);
    const every = "GET /api/agent/orders/all";
    const { id } = ORDERS.ANSWERED;
    let own: object[] = [ORDERS.ANSWERED];
    await open(own, {
      routes: {
        [LIST]: () => ({ status: 200, body: { orders: own } }),
        [every]: answers({ orders: [LISTED.ANSWERED] }),
        [`POST /api/agent/orders/${id}/renew`]: answers({ ...ORDERS.ANSWERED, renewedAt: NOW }),
        [`POST /api/agent/orders/${id}/stop`]: () => {
          own = [{ ...BY_REASON.administrator.own, id }];
          return { status: 200, body: { ...BY_REASON.administrator.listed, id } };
        },
        [`GET /api/agent/orders/${id}/findings`]: answers({ findings: [FINDINGS.CHANGED] }),
      },
    });
    act(() => screen.getByText(ordersEnglish.everyTitle).click());
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(paths(sent).filter((path) => path === every)).toHaveLength(1);
    press(ordersEnglish.renew, card(0));
    await settle();
    expect(paths(sent).filter((path) => path === every)).toHaveLength(2);
    press(askEnglish.stop, card(1));
    press(askEnglish.stop, within(card(1)).getByRole("group"));
    await settle();
    expect(paths(sent).filter((path) => path === LIST)).toHaveLength(2);
    expect(text(card(0))).toContain(BY_REASON.administrator.own.stateLabel);
    expect(within(card(0)).queryByRole("button", { name: ordersEnglish.renew })).toBeNull();
  });
});
