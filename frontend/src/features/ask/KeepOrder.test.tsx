// @vitest-environment jsdom
/** Keeping an answered question as a standing order (#1169): when it is offered, what a press sends,
 *  each way it is refused, and what the page says of a question that is kept already. */
import { act, cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentRun } from "@/features/ask/api";
import { askEnglish, askGerman } from "@/features/ask/copy";
import { ANSWERED_COUNT } from "@/features/ask/fixtures";
import { KeepOrder } from "@/features/ask/KeepOrder";
import { NOW, ORDER_REFUSALS, ORDERS } from "@/features/ask/orderFixtures";
import { ordersEnglish, ordersGerman } from "@/features/ask/ordersCopy";
import { ADMINISTRATOR, ALL_ON, held, never, noReply, ORGANIZATION, paths, press, serve, settle, show, signIn, switches, type Reply, type Sent } from "@/features/ask/testing";
import { en } from "@/i18n/en";
import type { Locale } from "@/i18n/LocaleContext";

const LIST = "GET /api/agent/orders";
const KEEP = "POST /api/agent/orders";
const WORDS = { en: ordersEnglish, de: ordersGerman };
/** A real answered run that ended a minute ago. Only its times are changed. */
const RUN: AgentRun = { ...ANSWERED_COUNT, askedAt: "2026-12-22T11:58:00Z", endedAt: "2026-12-22T11:59:00Z" };
/** The order the server makes of it. */
const KEPT = { ...ORDERS.FRESH, question: RUN.question, fromRunId: RUN.id };
const at = (iso: string, locale: Locale = "en") => new Date(iso).toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
const text = (element: Element | null = document.body) => (element?.textContent ?? "").replace(/\s+/g, " ").trim();
let sent: Sent[];

async function open({ orders = [] as readonly object[], keep = never as () => Reply | Promise<Reply>, list = undefined as (() => Reply | Promise<Reply>) | undefined, run = RUN, skew = 0, locale = "en" as Locale } = {}) {
  sent = serve({ [LIST]: list ?? (() => ({ status: 200, body: { orders } })), [KEEP]: keep });
  const page = show(<KeepOrder run={run} organizationId={ORGANIZATION} skew={skew} />, { locale, at: `/ask/${run.id}` });
  await settle();
  return page;
}
const buttons = () => screen.queryAllByRole("button").map((button) => button.textContent);
const links = () => screen.queryAllByRole("link").map((link) => link.getAttribute("href"));

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse(NOW));
  signIn();
  switches(ALL_ON);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe.each(["en", "de"] as const)("keeping a question in %s", (locale) => {
  const words = WORDS[locale];

  it("says what an order does, sends the run's id once and nothing else, and says when it is asked again", async () => {
    let answer: (reply: Reply) => void = () => {};
    await open({ locale, keep: () => new Promise<Reply>((resolve) => (answer = resolve)) });
    expect(screen.getByRole("heading", { level: 3, name: words.keepTitle })).toBeTruthy();
    expect(screen.getByText(words.keepIntro)).toBeTruthy();
    press(words.keep);
    await settle();
    expect(held()).toBe(words.keeping);
    press(words.keeping);
    press(words.keeping);
    await settle();
    expect(sent.filter((request) => request.method === "POST")).toEqual([{ method: "POST", path: "/api/agent/orders", organization: ORGANIZATION, body: { runId: RUN.id } }]);
    answer({ status: 201, body: KEPT });
    await settle();
    expect(screen.getByText(words.kept(at(KEPT.nextRunAt, locale))).getAttribute("role")).toBe("status");
    expect(buttons()).toEqual([]);
    expect(screen.queryByText(words.keepIntro)).toBeNull();
    // The keyboard is on what took the button's place.
    expect(held()).toBe(words.seeYours);
    expect(links()).toEqual(["/ask#standing-orders"]);
  });

  it("is not offered for a question that is kept already, or for an answer of one of their orders", async () => {
    for (const order of [KEPT, { ...ORDERS.ANSWERED, lastRunId: RUN.id }]) {
      await open({ locale, orders: [ORDERS.MISSED, order] });
      expect(screen.getByText(words.isKept)).toBeTruthy();
      expect(buttons()).toEqual([]);
      expect(links()).toEqual(["/ask#standing-orders"]);
      cleanup();
    }
  });

  it("gives way to a sentence once the answer is more than 15 minutes old", async () => {
    await open({ locale });
    expect(buttons()).toEqual([words.keep]);
    await act(() => vi.advanceTimersByTimeAsync(14 * 60_000 - 1000));
    expect(buttons()).toEqual([words.keep]);
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(buttons()).toEqual([]);
    expect(screen.getByText(words.refusals.too_old)).toBeTruthy();
    expect(screen.queryByText(words.keepIntro)).toBeNull();
    // The list was read once, when the answer was shown.
    expect(paths(sent)).toEqual([LIST]);
  });

  it("is taken back when the answer grows too old under a refusal, and the refusal's sentence stays", async () => {
    await open({ locale, keep: () => ORDER_REFUSALS.person_limit });
    press(words.keep);
    await settle();
    const said = text(screen.getByRole("alert"));
    expect(buttons()).toEqual([words.keep]);
    await act(() => vi.advanceTimersByTimeAsync(15 * 60_000));
    expect(buttons()).toEqual([]);
    expect(screen.queryByText(words.keepIntro)).toBeNull();
    expect(text(screen.getByRole("alert"))).toBe(said);
  });

  it.each(Object.keys(ORDER_REFUSALS) as (keyof typeof ORDER_REFUSALS)[])("says why it was refused: %s", async (word) => {
    const refusal = ORDER_REFUSALS[word];
    await open({ locale, keep: () => refusal });
    press(words.keep);
    await settle();
    const sentence = locale === "en" ? refusal.body.detail : (ordersGerman.refusals[word] ?? (askGerman.refusals as Record<string, string>)[word]);
    expect(text(screen.getByRole("alert").querySelector("p"))).toBe(sentence);
    expect(screen.queryByText(words.kept(at(KEPT.nextRunAt, locale)))).toBeNull();
  });

  it.each([
    ["no reply", noReply, "noReply"],
    ["an error of the server's own", () => ({ status: 503, body: { detail: "x" } }), "failed"],
    ["a reply that is no order", () => ({ status: 201, body: { id: "x" } }), "noReply"],
  ] as const)("does not say whether it was kept after %s, and the list settles it", async (_name, keep, name) => {
    let orders: object[] = [];
    await open({ locale, keep, list: () => ({ status: 200, body: { orders } }) });
    press(words.keep);
    await settle();
    expect(text(screen.getByRole("alert"))).toContain(words[name]);
    orders = [KEPT];
    press(words.readAgain);
    await settle();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText(words.isKept)).toBeTruthy();
    expect(buttons()).toEqual([]);
    expect(held()).toBe(words.keepTitle);
    expect(paths(sent)).toEqual([LIST, KEEP, LIST]);
  });
});

describe("the offer to keep a question", () => {
  it("is not made while standing orders are off, and is while the switches could not be read", async () => {
    switches(["agent", "ai_features"]);
    const { container } = await open();
    expect(container.textContent).toBe("");
    cleanup();
    switches("failed");
    await open();
    expect(buttons()).toEqual([ordersEnglish.keep]);
  });

  it("is made at once, before the list has answered, and when the list could not be read", async () => {
    await open({ list: never });
    expect(buttons()).toEqual([ordersEnglish.keep]);
    cleanup();
    await open({ list: noReply });
    expect(buttons()).toEqual([ordersEnglish.keep]);
  });

  it("goes by the server's clock", async () => {
    // The answer ended a minute ago by this browser's clock, and sixteen by the server's.
    await open({ skew: 15 * 60_000 });
    expect(buttons()).toEqual([]);
    expect(screen.getByText(ordersEnglish.refusals.too_old)).toBeTruthy();
  });

  it("on an old answer waits for the list, and then says that the question is kept if one of theirs asks it", async () => {
    const old = { ...RUN, askedAt: "2026-12-20T11:58:00Z", endedAt: "2026-12-20T11:59:00Z" };
    const { container } = await open({ run: old, list: never });
    expect(container.textContent).toBe("");
    cleanup();
    await open({ run: old, orders: [{ ...ORDERS.ANSWERED, question: old.question }] });
    expect(screen.getByText(ordersEnglish.isKept)).toBeTruthy();
    expect(screen.queryByText(ordersEnglish.refusals.too_old)).toBeNull();
    cleanup();
    await open({ run: old, orders: [ORDERS.MISSED] });
    expect(screen.getByText(ordersEnglish.refusals.too_old)).toBeTruthy();
    cleanup();
    await open({ run: old, list: noReply });
    expect(screen.getByText(ordersEnglish.refusals.too_old)).toBeTruthy();
    cleanup();
    // A new answer to a question they keep can be kept as an order of its own: the server allows it.
    await open({ orders: [{ ...ORDERS.ANSWERED, question: RUN.question }] });
    expect(buttons()).toEqual([ordersEnglish.keep]);
  });

  it("is made for an answer whose end the server did not say", async () => {
    await open({ run: { ...RUN, endedAt: null } });
    expect(buttons()).toEqual([ordersEnglish.keep]);
  });
});

describe("a refused keep", () => {
  it.each([
    ["too_old", false, false],
    ["already_kept", false, true],
    ["no_run", false, false],
    ["not_answered", false, false],
    ["permissions_lowered", false, false],
    ["person_limit", true, true],
    ["organization_limit", true, true],
    ["ai_off", true, false],
    ["no_read_permissions", true, false],
    ["not_a_session", true, false],
  ] as const)("by %s: the button stays is %s, and the way to the list is shown is %s", async (word, stays, list) => {
    await open({ keep: () => ORDER_REFUSALS[word] });
    press(ordersEnglish.keep);
    await settle();
    expect(buttons()).toEqual(stays ? [ordersEnglish.keep] : []);
    expect(links()).toEqual(list ? ["/ask#standing-orders"] : []);
    expect(held()).toBe(stays ? ordersEnglish.keep : ordersEnglish.keepTitle);
  });

  it("by a switch that went off meanwhile keeps its sentence, and offers nothing more", async () => {
    signIn(ADMINISTRATOR);
    await open({ keep: () => ORDER_REFUSALS.orders_off });
    press(ordersEnglish.keep);
    await settle();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(text(screen.getByRole("alert"))).toContain(ORDER_REFUSALS.orders_off.body.detail);
    expect(buttons()).toEqual([]);
    expect(held()).toBe(ordersEnglish.keepTitle);
    expect(links()).toEqual(["/settings/feature-flags"]);
    // Nothing read the switches again: that would have emptied the page, and the sentence with it.
    expect(paths(sent)).toEqual([LIST, KEEP]);
  });

  it("by a change of organization offers to load the page again", async () => {
    await open({ keep: () => ORDER_REFUSALS.organization_changed });
    press(ordersEnglish.keep);
    await settle();
    expect(within(screen.getByRole("alert")).getByRole("button", { name: en.errors.reload })).toBeTruthy();
  });

  it("can be pressed again, and the last sentence goes with the new press", async () => {
    let keep: () => Reply | Promise<Reply> = () => ORDER_REFUSALS.person_limit;
    await open({ keep: () => keep() });
    press(ordersEnglish.keep);
    await settle();
    keep = () => ({ status: 201, body: KEPT });
    press(ordersEnglish.keep);
    expect(screen.queryByRole("alert")).toBeNull();
    await settle();
    expect(screen.getByText(ordersEnglish.kept(at(KEPT.nextRunAt)))).toBeTruthy();
  });

  it("shows no sentence of its own for a session that has ended", async () => {
    await open({ keep: () => ({ status: 401, body: { detail: "Not signed in" } }) });
    press(ordersEnglish.keep);
    await settle();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(text()).not.toContain(askEnglish.refusedNoReason);
  });
});
