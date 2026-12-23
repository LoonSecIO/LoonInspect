// @vitest-environment jsdom
/** The administrator's list of standing orders (#1169): when it asks the server, what it shows of
 *  each order and what it must never show, and the stop. */
import { act, cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { askEnglish, askGerman } from "@/features/ask/copy";
import { EveryOrder } from "@/features/ask/EveryOrder";
import { BY_REASON, FINDINGS, LISTED, NOW, ORDER_REFUSALS, ORDERS } from "@/features/ask/orderFixtures";
import { ordersEnglish, ordersGerman } from "@/features/ask/ordersCopy";
import { ADMINISTRATOR, ALL_ON, expectInert, held, HOSTILE, noReply, ORGANIZATION, paths, press, serve, settle, show, signIn, switches, type Reply, type Sent } from "@/features/ask/testing";
import type { Locale } from "@/i18n/LocaleContext";

const EVERY = "GET /api/agent/orders/all";
const STOP = `POST /api/agent/orders/${LISTED.ANSWERED.id}/stop`;
const STOPPED = { ...BY_REASON.administrator.listed, id: LISTED.ANSWERED.id, question: LISTED.ANSWERED.question };
const WORDS = { en: ordersEnglish, de: ordersGerman };
const at = (iso: string | null, locale: Locale = "en") => new Date(iso ?? "").toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
const day = (iso: string, locale: Locale = "en") => new Date(iso).toLocaleDateString(locale, { dateStyle: "medium" });
const text = (element: Element | null = document.body) => (element?.textContent ?? "").replace(/\s+/g, " ").trim();
const row = (index = 0) => document.querySelectorAll<HTMLElement>("[data-order]")[index];
const onStopped = vi.fn();
let sent: Sent[];

async function fold(locale: Locale = "en") {
  act(() => screen.getByText(WORDS[locale].everyTitle).click());
  // The browser says a moment later that the fold has opened or closed.
  await act(() => vi.advanceTimersByTimeAsync(1));
}
async function open(orders: readonly object[] | (() => Reply | Promise<Reply>), { locale = "en" as Locale, stop = undefined as (() => Reply | Promise<Reply>) | undefined } = {}) {
  sent = serve({ [EVERY]: typeof orders === "function" ? orders : () => ({ status: 200, body: { orders } }), ...(stop && { [STOP]: stop }) });
  const page = show(<EveryOrder organizationId={ORGANIZATION} changes={0} onStopped={onStopped} />, { locale });
  await fold(locale);
  return page;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse(NOW));
  onStopped.mockReset();
  signIn(ADMINISTRATOR);
  switches(ALL_ON);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe.each(["en", "de"] as const)("every order in %s", (locale) => {
  const words = WORDS[locale];
  const ask = locale === "de" ? askGerman : askEnglish;

  it("asks the server for nothing until it is opened, and again each time it is", async () => {
    sent = serve({ [EVERY]: () => ({ status: 200, body: { orders: [] } }) });
    show(<EveryOrder organizationId={ORGANIZATION} changes={0} onStopped={onStopped} />, { locale });
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(screen.getByText(words.everyTitle).tagName).toBe("SUMMARY");
    expect(sent).toEqual([]);
    await fold(locale);
    expect(sent).toEqual([{ method: "GET", path: "/api/agent/orders/all", organization: ORGANIZATION, body: undefined }]);
    expect(screen.getByText(words.everyIntro)).toBeTruthy();
    expect(screen.getByText(words.everyNone)).toBeTruthy();
    await fold(locale);
    expect(screen.queryByText(words.everyNone)).toBeNull();
    expect(sent).toHaveLength(1);
    await fold(locale);
    expect(paths(sent)).toEqual([EVERY, EVERY]);
  });

  it("says that it is being read, and that it could not be read, and never that there are none", async () => {
    let answer: (reply: Reply) => void = () => {};
    await open(() => new Promise<Reply>((resolve) => (answer = resolve)), { locale });
    expect(screen.getByText(words.everyReading)).toBeTruthy();
    answer({ status: 500, body: { detail: "x" } });
    await settle();
    expect(text()).toContain(words.everyUnread);
    expect(text()).not.toContain(words.everyNone);
    press(ask.checkAgain);
    answer({ status: 200, body: { orders: [LISTED.ANSWERED] } });
    await settle();
    answer({ status: 200, body: { orders: [LISTED.ANSWERED] } });
    await settle();
    expect(row()).toBeTruthy();
    expect(held()).toBe(words.everyIntro);
  });

  it("shows who kept each order, its question, its state and how it last ended", async () => {
    await open([LISTED.ANSWERED, LISTED.FRESH, LISTED.EXPIRED], { locale });
    const ended = locale === "de" ? askGerman.outcomeWords.answered : LISTED.ANSWERED.lastOutcomeLabel;
    expect([...row().querySelectorAll("p")].map((p) => text(p)).filter(Boolean)).toEqual([
      LISTED.ANSWERED.question,
      `${words.keptBy} author@example.test`,
      `${words.active} ${words.lastsUntil(day(LISTED.ANSWERED.expiresAt, locale))}`,
      `${words.lastAskedEnded(at(LISTED.ANSWERED.lastRunAt, locale))} ${ended}`,
    ]);
    expect(text(row(1))).toContain(words.notAskedAgain);
    expect(text(row(2))).toContain(words.expired(day(LISTED.EXPIRED.expiresAt, locale)));
    // What its author can do about it is not said to an administrator.
    expect(text(row(2))).not.toContain(words.expiredNext);
    expect(text(row(2))).not.toContain(words.active);
    expect(screen.queryAllByRole("link")).toEqual([]);
  });

  it("never joins a used-up budget to the day of the last run", async () => {
    await open([LISTED.NO_ROOM], { locale });
    const budget = locale === "de" ? ordersGerman.outcomes.budget : (LISTED.NO_ROOM.lastOutcomeLabel ?? "");
    const lines = [...row().querySelectorAll("p")].map((p) => text(p));
    expect(lines).toContain(budget);
    expect(lines).toContain(words.lastAsked(at(LISTED.NO_ROOM.lastRunAt, locale)));
    expect(text(row())).not.toContain(words.lastAskedEnded(at(LISTED.NO_ROOM.lastRunAt, locale)));
  });

  it.each(Object.keys(BY_REASON) as (keyof typeof BY_REASON)[])("says why an order is not active, and offers Stop only for one that is not stopped: %s", async (word) => {
    const order = BY_REASON[word].listed;
    await open([order], { locale });
    expect([...row().querySelectorAll("p")].map((p) => text(p))).toContain(locale === "de" ? ordersGerman.reasons[word] : order.stateLabel);
    expect(within(row()).queryAllByRole("button").map((button) => button.textContent)).toEqual(order.state === "stopped" ? [] : [ask.stop]);
  });

  it("asks once more before it stops one, sends nothing on Cancel, and then shows it as stopped", async () => {
    await open([LISTED.ANSWERED], { locale, stop: () => ({ status: 200, body: STOPPED }) });
    press(ask.stop, row());
    const group = within(row()).getByRole("group");
    expect(document.getElementById(group.getAttribute("aria-labelledby") ?? "")?.textContent).toBe(words.stopQuestion);
    expect(held()).toBe(words.cancel);
    press(words.cancel, row());
    await settle();
    expect(held()).toBe(ask.stop);
    expect(paths(sent)).toEqual([EVERY]);
    press(ask.stop, row());
    press(ask.stop, within(row()).getByRole("group"));
    press(ask.stopping, within(row()).getByRole("group"));
    await settle();
    expect(sent.slice(1)).toEqual([{ method: "POST", path: `/api/agent/orders/${LISTED.ANSWERED.id}/stop`, organization: ORGANIZATION, body: undefined }]);
    expect(text(row())).toContain(locale === "de" ? ordersGerman.reasons.administrator : STOPPED.stateLabel);
    expect(within(row()).queryAllByRole("button")).toEqual([]);
    expect(within(row()).getByText(words.stopDone).getAttribute("role")).toBe("status");
    expect(held()).toBe(LISTED.ANSWERED.question);
    expect(onStopped).toHaveBeenCalledTimes(1);
  });

  it.each(Object.keys(ORDER_REFUSALS) as (keyof typeof ORDER_REFUSALS)[])("says why a stop was refused: %s", async (word) => {
    const refusal = ORDER_REFUSALS[word];
    await open([LISTED.ANSWERED], { locale, stop: () => refusal });
    press(ask.stop, row());
    press(ask.stop, within(row()).getByRole("group"));
    await settle();
    const sentence = locale === "en" ? refusal.body.detail : (ordersGerman.refusals[word] ?? (askGerman.refusals as Record<string, string>)[word]);
    expect(screen.getAllByRole("alert").map((alert) => text(alert.querySelector("p")))).toEqual([sentence]);
    expect(onStopped).not.toHaveBeenCalled();
  });
});

describe("every order", () => {
  it("shows nothing of an answer or a finding, even when the response wrongly holds one", async () => {
    const wrong = { ...LISTED.ANSWERED, changes: FINDINGS.CHANGED.changes, findings: [FINDINGS.CHANGED], answer: { facts: [{ text: "SECRET" }] }, lastRunId: ORDERS.ANSWERED.lastRunId, fromRunId: ORDERS.ANSWERED.fromRunId };
    await open([LISTED.ANSWERED]);
    const right = document.body.innerHTML.replace(/_r_\w+_/g, "");
    cleanup();
    await open([wrong]);
    expect(document.body.innerHTML.replace(/_r_\w+_/g, "")).toBe(right);
    expect(paths(sent)).toEqual([EVERY]);
  });

  it("says an order is on hold while a switch is off, and can still stop it", async () => {
    switches(["agent", "ai_features"]);
    await open([LISTED.ANSWERED, LISTED.NO_ROOM]);
    expect(text(row())).toContain(`${ordersEnglish.onHold} ${ordersEnglish.lastsUntil(day(LISTED.ANSWERED.expiresAt))}`);
    expect(text(row())).not.toContain(ordersEnglish.active);
    expect(text(row(1))).not.toContain(LISTED.NO_ROOM.lastOutcomeLabel ?? "-");
    expect(within(row()).getByRole("button", { name: askEnglish.stop })).toBeTruthy();
  });

  it("on a stop of one that is gone says so over the list, and reads the list again", async () => {
    let orders: object[] = [LISTED.ANSWERED, LISTED.MISSED];
    await open(() => ({ status: 200, body: { orders } }), { stop: () => ORDER_REFUSALS.no_order_here });
    orders = [LISTED.MISSED];
    press(askEnglish.stop, row());
    press(askEnglish.stop, within(row()).getByRole("group"));
    await settle();
    expect(text(screen.getByRole("alert"))).toBe(ORDER_REFUSALS.no_order_here.body.detail);
    expect(document.querySelectorAll("[data-order]")).toHaveLength(1);
    expect(held()).toBe(ordersEnglish.everyIntro);
    expect(paths(sent)).toEqual([EVERY, STOP, EVERY]);
  });

  it("does not say whether a stop was done when nothing came back, and reads the list when asked", async () => {
    let orders: object[] = [LISTED.ANSWERED];
    await open(() => ({ status: 200, body: { orders } }), { stop: noReply });
    press(askEnglish.stop, row());
    press(askEnglish.stop, within(row()).getByRole("group"));
    await settle();
    expect(text(within(row()).getByRole("alert"))).toContain(ordersEnglish.noReply);
    expect(within(row()).queryByText(ordersEnglish.stopDone)).toBeNull();
    orders = [STOPPED];
    press(ordersEnglish.readAgain, row());
    await settle();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(text(row())).toContain(STOPPED.stateLabel);
    expect(held()).toBe(LISTED.ANSWERED.question);
  });

  it.each([
    ["the question", { ...LISTED.ANSWERED, question: HOSTILE }],
    ["who kept it", { ...LISTED.ANSWERED, author: HOSTILE }],
    ["why it is paused, in a word the page does not know", { ...BY_REASON.generation.listed, stateReason: "newer", stateLabel: HOSTILE }],
    ["how it ended, in a word the page does not know", { ...LISTED.ANSWERED, lastOutcome: "newer", lastOutcomeLabel: HOSTILE }],
    ["the budget's sentence", { ...LISTED.NO_ROOM, lastOutcomeLabel: HOSTILE }],
  ])("draws text from outside as text and nothing else: %s", async (_place, order) => {
    const { container } = await open([order]);
    expectInert(container);
  });
});
