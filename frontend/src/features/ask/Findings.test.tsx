// @vitest-environment jsdom
/** An order's findings on the Ask page (#1169): what counts as a change and what does not, what a
 *  finding shows of each value, and what it must not show.
 *
 *  Each finding is from orderFixtures.ts: what the server's own comparison made of two answers. Where
 *  a test changes one, it says what it changed. */
import { act, cleanup, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { askEnglish, askGerman } from "@/features/ask/copy";
import { Findings } from "@/features/ask/Findings";
import { FINDINGS, NOW, ORDER_REFUSALS, ORDERS } from "@/features/ask/orderFixtures";
import { ordersEnglish, ordersGerman } from "@/features/ask/ordersCopy";
import { ALL_ON, expectInert, held, HOSTILE, noReply, ORGANIZATION, paths, press, serve, settle, show, signIn, switches, type Reply, type Sent } from "@/features/ask/testing";
import type { Locale } from "@/i18n/LocaleContext";

const ORDER = ORDERS.ANSWERED;
const ROUTE = `GET /api/agent/orders/${ORDER.id}/findings`;
const WORDS = { en: ordersEnglish, de: ordersGerman };
const at = (iso: string, locale: Locale = "en") => new Date(iso).toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
const text = (element: Element | null = document.body) => (element?.textContent ?? "").replace(/\s+/g, " ").trim();
let sent: Sent[];
const onGone = vi.fn();

async function open(findings: readonly object[] | (() => Reply | Promise<Reply>), locale: Locale = "en") {
  sent = serve({ [ROUTE]: typeof findings === "function" ? findings : () => ({ status: 200, body: { findings } }) });
  const page = show(<Findings orderId={ORDER.id} organizationId={ORGANIZATION} lastRunId={ORDER.lastRunId} onGone={onGone} />, { locale });
  await settle();
  return page;
}
/** Every fold on the page that is a finding's own, by its summary. */
const folds = () => [...document.querySelectorAll<HTMLDetailsElement>("section > details")];
const summary = (fold: Element) => text(fold.querySelector("summary"));
/** One difference as its rows read: each name with its value. */
const rows = (item: Element) =>
  Object.fromEntries([...item.querySelectorAll(":scope > dl > dt")].map((name) => [text(name), text(name.nextElementSibling)]));

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse(NOW));
  onGone.mockReset();
  signIn();
  switches(ALL_ON);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe.each(["en", "de"] as const)("findings in %s", (locale) => {
  const words = WORDS[locale];
  const ask = locale === "de" ? askGerman : askEnglish;

  it("say that they are being read, and then that there are none", async () => {
    let answer: (reply: Reply) => void = () => {};
    await open(() => new Promise<Reply>((resolve) => (answer = resolve)), locale);
    expect(screen.getByRole("heading", { level: 4, name: words.findings })).toBeTruthy();
    expect(screen.getByText(words.readingFindings)).toBeTruthy();
    answer({ status: 200, body: { findings: [] } });
    await settle();
    expect(screen.getByText(words.noFindings)).toBeTruthy();
    expect(screen.queryByText(words.readingFindings)).toBeNull();
    expect(sent).toEqual([{ method: "GET", path: `/api/agent/orders/${ORDER.id}/findings`, organization: ORGANIZATION, body: undefined }]);
  });

  it("open the newest change and count its changed values alone, with what was only put differently folded inside it", async () => {
    await open([FINDINGS.CHANGED, FINDINGS.CHANGED_BEFORE], locale);
    const [newest, older] = folds();
    // It holds four differences, and two of them are a value that changed.
    expect(FINDINGS.CHANGED.changes).toHaveLength(4);
    expect(summary(newest)).toBe(words.changed(at(FINDINGS.CHANGED.createdAt, locale), 2));
    expect(summary(older)).toBe(words.changed(at(FINDINGS.CHANGED_BEFORE.createdAt, locale), 1));
    expect([newest.open, older.open]).toEqual([true, false]);

    const changed = [...newest.querySelectorAll(":scope > div > ul > li")].map(rows);
    expect(changed).toEqual([
      {
        [ask.record]: "syn-eng-07",
        [ask.field]: "vulnApps.withFindings",
        [words.before]: `0${ask.zeroLeavesOut} vulnApps.outsideCorpus 5`,
        [words.after]: "2",
        [words.readWith]: 'get_device{"device_id":"syn-eng-07"}',
      },
      {
        [ask.record]: "list_devices",
        [ask.field]: "total",
        [words.before]: "4",
        [words.after]: "5",
        // Read from another page the second time, so both are shown.
        [words.readWith]: 'list_devices{"page":1,"page_size":50,"os_version":"26.0","os_version_operator":"lt"}{"page":2,"page_size":25,"os_version":"26.0","os_version_operator":"lt"}',
      },
    ]);

    const lesser = newest.querySelector<HTMLDetailsElement>(":scope > div > details");
    expect(lesser?.open).toBe(false);
    expect(summary(lesser as Element)).toBe(words.alsoDifferent(2));
    expect([...(lesser?.querySelectorAll("div > p") ?? [])].map(text)).toEqual([words.nowStated, words.noLongerStated]);
    // Stated one of the two times: one value, and no "before" or "after" beside it.
    expect([...(lesser?.querySelectorAll("li") ?? [])].filter((item) => item.querySelector(":scope > dl")).map(rows)).toEqual([
      { [ask.record]: "syn-eng-07", [ask.field]: "osVersion", [ask.value]: "26.1", [words.readWith]: 'get_device{"device_id":"syn-eng-07"}' },
      { [ask.record]: "syn-eng-07", [ask.field]: "serialNumber", [ask.value]: "SYNENG007", [words.readWith]: 'get_device{"device_id":"syn-eng-07"}' },
    ]);
    expect(within(newest).getByRole("link", { name: words.wholeAnswer }).getAttribute("href")).toBe(`/ask/${FINDINGS.CHANGED.runId}`);
    expect(text(newest)).toContain("qwen3.8:35b");
  });

  it("fold every answer in which no value changed into one line of its own, last, and never call one a change", async () => {
    await open([FINDINGS.DIFFERENTLY, FINDINGS.CHANGED_BEFORE, FINDINGS.AMBIGUOUS], locale);
    const [change, differently] = folds();
    expect(folds()).toHaveLength(2);
    expect(summary(change)).toBe(words.changed(at(FINDINGS.CHANGED_BEFORE.createdAt, locale), 1));
    expect(summary(differently)).toBe(words.statedDifferently(2));
    // Folded, though it holds the newest finding of all.
    expect([change.open, differently.open]).toEqual([true, false]);
    expect(text(differently)).toContain(words.statedDifferentlyNote);
    const days = [...differently.querySelectorAll("section")];
    expect(days.map((one) => text(one.querySelector("h5")))).toEqual([at(FINDINGS.DIFFERENTLY.createdAt, locale), at(FINDINGS.AMBIGUOUS.createdAt, locale)]);
    expect([...days[0].querySelectorAll("div > p")].map(text)).toEqual([words.nowStated, words.noLongerStated]);
    expect([...days[1].querySelectorAll("div > p")].map(text)).toEqual([words.ambiguous]);
    // Two Macs share the name, so every value either answer stated there is shown.
    const [both] = [...days[1].querySelectorAll("li")].filter((item) => item.querySelector(":scope > dl")).map(rows);
    expect(both).toMatchObject({ [ask.record]: "lab", [words.before]: "26.026.1", [words.after]: "26.126.2" });
    expect(days.map((one) => within(one).getByRole("link", { hidden: true }).getAttribute("href"))).toEqual([`/ask/${FINDINGS.DIFFERENTLY.runId}`, `/ask/${FINDINGS.AMBIGUOUS.runId}`]);
    cleanup();
    await open([FINDINGS.DIFFERENTLY], locale);
    expect(summary(folds()[0])).toBe(words.statedDifferently(1));
  });

  it("say when two answers were not compared, and why", async () => {
    await open([FINDINGS.NOT_COMPARED], locale);
    expect(screen.getByText(words.notCompared(at(FINDINGS.NOT_COMPARED.createdAt, locale)))).toBeTruthy();
    expect(screen.getByText(words.notComparedNote)).toBeTruthy();
    expect(screen.getByRole("link", { name: words.wholeAnswer }).getAttribute("href")).toBe(`/ask/${FINDINGS.NOT_COMPARED.runId}`);
    expect(folds()).toEqual([]);
  });

  it("show of one that is withheld its time and one sentence, whatever else the response holds", async () => {
    // The server sends null in every other place. Here each holds another finding's.
    const wrong = { ...FINDINGS.CHANGED, id: FINDINGS.WITHHELD.id, createdAt: FINDINGS.WITHHELD.createdAt, withheld: FINDINGS.WITHHELD.withheld };
    for (const finding of [FINDINGS.WITHHELD, wrong, { ...wrong, withheld: "a_newer_word" }]) {
      await open([finding], locale);
      expect(text()).toBe(`${words.findings}${words.withheld(at(FINDINGS.WITHHELD.createdAt, locale))}${words.withheldNote}`);
      expect(screen.queryAllByRole("link")).toEqual([]);
      cleanup();
    }
  });

  it("say that an answer has gone once it is 30 days old, in place of its link", async () => {
    await open([FINDINGS.OLDER_THAN_ITS_ANSWER], locale);
    expect(text(folds()[0])).toContain(words.answerGone);
    expect(screen.queryAllByRole("link")).toEqual([]);
  });

  it("say that they could not be read, never that there are none", async () => {
    let answer: () => Reply | Promise<Reply> = noReply;
    await open(() => answer(), locale);
    expect(text()).toContain(words.findingsUnread);
    expect(text()).not.toContain(words.noFindings);
    answer = () => ({ status: 200, body: { findings: [FINDINGS.CHANGED_BEFORE] } });
    press(ask.checkAgain);
    await settle();
    expect(folds()).toHaveLength(1);
    expect(held()).toBe(words.findings);
    expect(paths(sent)).toEqual([ROUTE, ROUTE]);
  });
});

describe("findings", () => {
  it("open the newest change even when something newer is no change", async () => {
    await open([FINDINGS.WITHHELD, FINDINGS.NOT_COMPARED, FINDINGS.CHANGED_BEFORE, FINDINGS.OLDER_THAN_ITS_ANSWER]);
    expect(folds().map((fold) => fold.open)).toEqual([true, false]);
  });

  it("link to no answer while Ask is off or could not be read, and still show the values", async () => {
    for (const on of [["agent_standing_orders", "ai_features"], "failed"] as const) {
      switches(on === "failed" ? on : [...on]);
      await open([FINDINGS.CHANGED, FINDINGS.NOT_COMPARED, FINDINGS.DIFFERENTLY]);
      expect(screen.queryAllByRole("link", { hidden: true })).toEqual([]);
      expect(text()).not.toContain(ordersEnglish.answerGone);
      expect(text(folds()[0])).toContain("vulnApps.withFindings");
      cleanup();
    }
  });

  it("lose the link at the moment the answer goes, by the server's clock", async () => {
    // Thirty days old in thirty seconds.
    await open([{ ...FINDINGS.CHANGED, createdAt: "2026-11-22T12:00:30Z" }]);
    expect(screen.getByRole("link")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(31_000));
    expect(screen.queryByRole("link")).toBeNull();
    expect(text()).toContain(ordersEnglish.answerGone);
  });

  it("make a link of a run's id and of nothing else", async () => {
    for (const runId of ["../settings/ai", "https://outside.test", 7, null]) {
      await open([{ ...FINDINGS.CHANGED, runId }]);
      expect(folds()).toHaveLength(1);
      expect(screen.queryAllByRole("link", { hidden: true })).toEqual([]);
      cleanup();
    }
  });

  it("tell the list when the order is gone, and only then", async () => {
    await open(() => ORDER_REFUSALS.no_order);
    expect(onGone).toHaveBeenCalledTimes(1);
    cleanup();
    onGone.mockReset();
    await open(() => ORDER_REFUSALS.not_a_session);
    await open(noReply);
    expect(onGone).not.toHaveBeenCalled();
  });

  it.each([
    ["a body that is no list", { detail: "x" }],
    ["a finding with no id", { findings: [{ ...FINDINGS.CHANGED, id: 7 }] }],
    ["a kind the page does not know", { findings: [{ ...FINDINGS.CHANGED, kind: "newer" }] }],
    ["a difference that does not say how", { findings: [{ ...FINDINGS.CHANGED, changes: [{ ...FINDINGS.CHANGED.changes?.[0], how: "newer" }] }] }],
    ["a value that is no value", { findings: [{ ...FINDINGS.CHANGED, changes: [{ ...FINDINGS.CHANGED.changes?.[0], after: [{ value: { a: 1 }, ran: null, coverage: {} }] }] }] }],
  ])("read %s as unread, never as nothing to show", async (_name, body) => {
    await open(() => ({ status: 200, body }));
    expect(text()).toContain(ordersEnglish.findingsUnread);
    expect(text()).not.toContain(ordersEnglish.noFindings);
    expect(folds()).toEqual([]);
  });

  it("show a value that is false or zero as it is, and no provider or model that was not sent", async () => {
    await open([{ ...FINDINGS.CHANGED_BEFORE, provider: null, model: null }]);
    const [change] = [...document.querySelectorAll("li")].filter((item) => item.querySelector(":scope > dl")).map(rows);
    expect(change).toMatchObject({ [ordersEnglish.before]: "true", [ordersEnglish.after]: "false" });
    expect(text()).not.toMatch(/null|undefined| · /);
  });
});

describe("text from outside in a finding", () => {
  type Any = { [key: string]: unknown };
  const base = FINDINGS.CHANGED;
  /** CHANGED with its one changed value's difference altered, and nothing else in it. */
  const altered = (over: Any, how = "changed") => ({ ...base, kind: how === "changed" ? "changed" : "stated_differently", changes: [{ ...(base.changes?.[2] as Any), how, ...over }] });
  const side = (over: Any) => [{ value: 1, ran: null, coverage: {}, ...over }];

  it.each([
    ["the record", altered({ record: HOSTILE }), 1],
    ["the field", altered({ field: HOSTILE }), 1],
    ["the tool", altered({ tool: HOSTILE }), 1],
    ["a value before", altered({ before: side({ value: HOSTILE }) }), 1],
    ["a value after", altered({ after: side({ value: HOSTILE }) }), 1],
    ["what the call ran with", altered({ before: side({ ran: HOSTILE }) }), 1],
    ["what a zero leaves out, by name", altered({ after: side({ coverage: { [HOSTILE]: 3 } }) }), 1],
    ["what a zero leaves out, by value", altered({ after: side({ coverage: { left: HOSTILE } }) }), 1],
    ["a value stated only this time", altered({ before: [], after: side({ value: HOSTILE }) }, "now_stated"), 1],
    ["a value stated only the time before", altered({ after: [], before: side({ value: HOSTILE }) }, "no_longer_stated"), 1],
    ["values of two records with one name", altered({ before: side({ value: HOSTILE }), after: side({ value: `${HOSTILE}2` }) }, "ambiguous"), 2],
    ["the model", { ...base, model: HOSTILE }, 1],
    ["a provider the page does not know", { ...base, provider: HOSTILE }, 1],
  ])("is text and nothing else: %s", async (_place, finding, places) => {
    const { container } = await open([finding]);
    expectInert(container, places);
  });
});
