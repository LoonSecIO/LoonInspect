// @vitest-environment jsdom
/** Settings › Data Sharing with the real Intelligence Access section under it (#1396). `DataSharingPage.test.tsx`
 *  stands each of the section's panels in with its name; here they are the real ones, over one stubbed
 *  request function, so what the page hands them and when is shown by what a reader sees in them. */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiBodyError, ApiError } from "@/config/api";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider, useLocale } from "@/i18n/LocaleContext";
import { DataSharingPage, useUnansweredChanges } from "./DataSharingPage";
import { useIntelligenceStore } from "./intelligenceStore";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/config/api", async original => ({ ...await original<object>(), apiRequest: request }));
vi.mock("./PromotedApps", () => ({ PromotedApps: () => null }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));

const NOW = Date.parse("2026-10-13T09:00:00Z");
const at = (hours: number) => new Date(NOW + hours * 3_600_000).toISOString();
const receipt = { enabled: true, receiptPresent: false, state: "none", acceptedAt: null, updatesUntil: null, withdrawalRequestedAt: null,
  lastWithdrawalAttemptAt: null, withdrawnAt: null, lastRedeemedAt: null, retryAfter: null, error: null };
const held = { ...receipt, receiptPresent: true, state: "contributing", acceptedAt: at(-1), updatesUntil: at(1) };
const sharing = (over: Record<string, unknown> = {}) => ({ tier: "keys", submissionUuid: "u", excludeGlobs: [], envDisabled: false,
  lastExchangeAt: null, lastExchangeOutcome: null, lastExchangeRevealsShed: false, lastExchangeError: null, aiInference: false,
  participation: receipt, ...over });
const paid = (selectedCorpus: string, sourceAsOf: string) => ({ enabled: true, credentialPresent: true, state: "paid", updatesUntil: null,
  lastAttemptAt: null, lastRefreshAt: null, sourceAsOf, selectedCorpus, error: null });
const exchanged = (settings: object) => ({ settings,
  exchange: { occurredAt: at(0), outcome: "sent", endpoint: "https://api.example/exchange", revealsShed: false, error: null } });

/** What the stubbed server answers at once, by method and path; anything else waits for `release`. */
let answers: Record<string, (path: string) => unknown>;
let waiting: Array<{ key: string; json: unknown; answer: (value: unknown) => void; fail: (reason: unknown) => void }>;
const keyOf = (path: string, options?: { method?: string }) => `${options?.method ?? "GET"} ${path.split("?")[0]}`;
const asked = (key: string) => request.mock.calls.filter(call => keyOf(call[0], call[1]) === key).length;
/** Answer every request for `key` that still waits. */
const release = (key: string, value: unknown) => act(async () => {
  const due = waiting.filter(each => each.key === key);
  waiting = waiting.filter(each => each.key !== key);
  expect(due.length).toBeGreaterThan(0);
  for (const each of due) each.answer(value);
  await Promise.resolve();
});
/** Settle one request for `key` that still waits: the `nth` of them, in the order they were made. */
const settle = (key: string, nth: number, how: { answer: unknown } | { fail: unknown }) => act(async () => {
  const due = waiting.filter(each => each.key === key)[nth];
  expect(due).toBeTruthy();
  waiting = waiting.filter(each => each !== due);
  if ("answer" in how) due.answer(how.answer); else due.fail(how.fail);
  for (let turn = 0; turn < 5; turn += 1) await Promise.resolve();
});
const NEVER = ["GET /system/data-sharing/exclusion-candidates", "GET /system/data-sharing/exclusion-ranking"];

const OFFERED = new Set(["intelligenceAccess"]);
function Language() {
  const { setLocale } = useLocale();
  return <button onClick={() => setLocale("de")}>to German</button>;
}
const shown = () => render(<MemoryRouter initialEntries={["/settings/data-sharing"]}><LocaleProvider><Language /><DataSharingPage /></LocaleProvider></MemoryRouter>);
const loaded = () => screen.findByRole("heading", { name: en.system.sharing.logHeading });
const secret = () => screen.getByLabelText(en.intelligence.activation) as HTMLInputElement;
/** The value beside one label in a panel's list. */
const row = (label: string) => screen.getByText(label, { selector: "dt" }).nextElementSibling?.textContent;
const send = () => fireEvent.click(screen.getByRole("button", { name: en.system.sharing.sendButton }));

beforeEach(() => {
  waiting = [];
  answers = { "GET /submissions": () => ({ enabled: true, cases: [] }) };
  request.mockReset();
  request.mockImplementation((path: string, options?: { method?: string; json?: unknown }) => {
    const key = keyOf(path, options);
    // An answer that throws is a request that fails with what was thrown.
    if (key in answers) { try { return Promise.resolve(answers[key](path)); } catch (failure) { return Promise.reject(failure); } }
    return new Promise((resolve, reject) => { if (!NEVER.includes(key)) waiting.push({ key, json: options?.json, answer: resolve, fail: reject }); });
  });
  vi.setSystemTime(NOW);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  localStorage.removeItem("locale");
  useIntelligenceStore.getState().forget();
  useUnansweredChanges.setState({ changes: [], visit: null });
});

describe("the real Intelligence Access section under the sharing controls (#1396)", () => {
  it("is one section before and after the sharing status comes: what is typed in it, and the keyboard, stay where they were", async () => {
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: true, receipts: true, answering: OFFERED });
    shown();
    // The page's own read is still out, and the section under it is already in use.
    const field = await screen.findByLabelText(en.intelligence.activation) as HTMLInputElement;
    expect(screen.getByRole("status").textContent).toBe(en.auth.loading);
    fireEvent.change(field, { target: { value: "half-typed" } });
    field.focus();
    const before = { paid: asked("GET /system/intelligence"), cases: asked("GET /submissions") };

    await release("GET /system/data-sharing", sharing());
    await loaded();
    // The same field, not a new one in its place, so nothing it held was lost.
    expect(secret()).toBe(field);
    expect(field.value).toBe("half-typed");
    expect(document.activeElement).toBe(field);
    // Its panels did not start over: none of them read again when the cards above arrived.
    expect({ paid: asked("GET /system/intelligence"), cases: asked("GET /submissions") }).toEqual(before);
    expect(before).toEqual({ paid: 1, cases: 1 });
  });

  it("Send now does not make the paid panel read again: the panel says beside its corpus that it may be the one before", async () => {
    // Ruled on 2026-12-27 (#1396): a corpus the exchange selected is in the panel after a reload.
    answers["GET /system/data-sharing"] = () => sharing();
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: true, receipts: false, answering: OFFERED });
    shown();
    await loaded();
    await screen.findByText("release-1");
    fireEvent.change(secret(), { target: { value: "half-typed" } });
    send();
    await release("POST /system/data-sharing/send", exchanged(sharing({ lastExchangeAt: at(0), lastExchangeOutcome: "sent" })));
    await act(async () => { await Promise.resolve(); });
    expect(asked("GET /system/intelligence")).toBe(1);
    expect(row(en.intelligence.selected)).toBe("release-1");
    expect(screen.getByText(en.intelligence.sentSince)).toBeTruthy();
    expect(secret().value).toBe("half-typed");
  });

  it("only an exchange that left counts for that, and the panel's next status of its own ends it", async () => {
    answers["GET /system/data-sharing"] = () => sharing();
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: true, receipts: false, answering: OFFERED });
    shown();
    await loaded();
    await screen.findByText("release-1");
    // An exchange that failed sent nothing, so it selected nothing either.
    send();
    await release("POST /system/data-sharing/send", { settings: sharing({ lastExchangeAt: at(0), lastExchangeOutcome: "failed" }),
      exchange: { ...exchanged(sharing()).exchange, outcome: "failed", error: "The service answered 503." } });
    expect(screen.queryByText(en.intelligence.sentSince)).toBeNull();
    // One that was sent can have.
    send();
    await release("POST /system/data-sharing/send", exchanged(sharing({ lastExchangeAt: at(0), lastExchangeOutcome: "sent" })));
    expect(screen.getByText(en.intelligence.sentSince)).toBeTruthy();
    // The panel's own Refresh now answers with a status, which is newer than the exchange.
    answers["POST /system/intelligence/refresh"] = () => paid("release-2", at(0));
    fireEvent.click(within(screen.getByRole("region", { name: en.intelligence.paidTitle })).getByRole("button", { name: en.intelligence.refreshNow }));
    await act(async () => { await Promise.resolve(); });
    expect(row(en.intelligence.selected)).toBe("release-2");
    expect(screen.queryByText(en.intelligence.sentSince)).toBeNull();
    expect(asked("GET /system/intelligence")).toBe(1);
  });

  it.each([
    ["never came", () => new TypeError("Failed to fetch")],
    ["was cut short", () => new ApiBodyError(200, new SyntaxError("Unexpected end of JSON input"))],
    ["was the app's own error", () => new ApiError(502, null)]
  ])("a Send now whose answer %s may have been sent: the page says it does not know, and the paid panel says its corpus may be the one before", async (_name, failure) => {
    answers["GET /system/data-sharing"] = () => sharing();
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    answers["POST /system/data-sharing/send"] = () => { throw failure(); };
    useIntelligenceStore.setState({ enabled: true, receipts: false, answering: OFFERED });
    shown();
    await loaded();
    await screen.findByText("release-1");
    send();
    expect(await screen.findByText(en.system.sharing.sendOutcomeUnknown)).toBeTruthy();
    expect(screen.queryByText(en.system.sharing.sendRequestFailed)).toBeNull();
    expect(screen.getByText(en.intelligence.sentSince)).toBeTruthy();
    expect(asked("GET /system/intelligence")).toBe(1);
  });

  it("what a Send now left unknown is said in the language the page is in", async () => {
    answers["GET /system/data-sharing"] = () => sharing();
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    answers["POST /system/data-sharing/send"] = () => { throw new TypeError("Failed to fetch"); };
    useIntelligenceStore.setState({ enabled: true, receipts: false, answering: OFFERED });
    shown();
    await loaded();
    send();
    expect(await screen.findByText(en.system.sharing.sendOutcomeUnknown)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "to German" }));
    expect(screen.getByText(de.system.sharing.sendOutcomeUnknown)).toBeTruthy();
    expect(screen.queryByText(en.system.sharing.sendOutcomeUnknown)).toBeNull();
    expect(screen.getByText(de.intelligence.sentSince)).toBeTruthy();
  });

  it("only one of Show the payload and Send now is out at a time, so a payload that lands late cannot clear what a send said", async () => {
    answers["GET /system/data-sharing"] = () => sharing();
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: true, receipts: false, answering: OFFERED });
    shown();
    await loaded();
    const sendButton = () => screen.getByRole("button", { name: en.system.sharing.sendButton }) as HTMLButtonElement;
    expect(sendButton().disabled).toBe(false);
    // The payload is still out: Send now waits for it.
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.previewButton }));
    expect(sendButton().disabled).toBe(true);
    await release("GET /system/data-sharing/preview", { tier: "keys" });
    expect(sendButton().disabled).toBe(false);
    // A send is out: the payload waits for it.
    send();
    expect((screen.getByRole("button", { name: en.system.sharing.previewButton }) as HTMLButtonElement).disabled).toBe(true);
    await release("POST /system/data-sharing/send", exchanged(sharing({ lastExchangeAt: at(0), lastExchangeOutcome: "sent" })));
    expect((screen.getByRole("button", { name: en.system.sharing.previewButton }) as HTMLButtonElement).disabled).toBe(false);
  });

  it.each([
    ["with its own sentence (409)", () => new ApiError(409, "An exchange is already running."), "An exchange is already running."],
    ["without one (403)", () => new ApiError(403, null), en.system.sharing.sendRequestFailed]
  ])("a Send now the app refused %s was not started: the page says so, and the paid panel says nothing more", async (_name, failure, sentence) => {
    answers["GET /system/data-sharing"] = () => sharing();
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    answers["POST /system/data-sharing/send"] = () => { throw failure(); };
    useIntelligenceStore.setState({ enabled: true, receipts: false, answering: OFFERED });
    shown();
    await loaded();
    await screen.findByText("release-1");
    send();
    expect(await screen.findByText(sentence)).toBeTruthy();
    expect(screen.queryByText(en.system.sharing.sendOutcomeUnknown)).toBeNull();
    expect(screen.queryByText(en.intelligence.sentSince)).toBeNull();
  });

  it("the real receipt panel follows the status the page holds, each judged when the page took it, and asks nothing more itself", async () => {
    const words = en.intelligence.contribution;
    answers["GET /system/data-sharing"] = () => sharing();
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: false, receipts: true, answering: OFFERED });
    shown();
    await loaded();
    const panel = screen.getByRole("region", { name: words.title });
    expect(row(words.state)).toContain(words.states.none);
    // One read by the page, and one by the panel while the page had no status to hand it.
    const reads = asked("GET /system/data-sharing");
    expect(reads).toBe(2);

    // An exchange the service accepted earns a receipt: the page's new status says so, and so does the panel.
    send();
    await release("POST /system/data-sharing/send", exchanged(sharing({ participation: held })));
    expect(row(words.state)).toContain(words.states.contributing);

    // Two hours on the receipt's deadline has passed. The next status the page takes stores the same
    // receipt, and it is judged at that moment, not at the one the panel was first drawn.
    vi.setSystemTime(NOW + 2 * 3_600_000);
    send();
    await release("POST /system/data-sharing/send", exchanged(sharing({ participation: { ...held } })));
    expect(row(words.state)).toContain(words.states.lapsed);
    expect(row(words.state)).not.toContain(words.states.contributing);

    // Turning sharing off above asks the service to withdraw the receipt.
    fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${en.system.sharing.tierOff}`) }));
    await release("PUT /system/data-sharing", sharing({ tier: "off", participation: { ...held, state: "withdrawal_pending", withdrawalRequestedAt: at(2) } }));
    expect(row(words.state)).toContain(words.states.withdrawal_pending);
    expect(screen.getByRole("region", { name: words.title })).toBe(panel);
    expect(asked("GET /system/data-sharing")).toBe(reads);
  });
});

describe("two changes to the sharing status that were out together (#1396)", () => {
  const words = en.intelligence.contribution;
  const pending = { ...held, state: "withdrawal_pending", withdrawalRequestedAt: at(0) };
  const SAVE = "PUT /system/data-sharing", READ = "GET /system/data-sharing";
  const off = () => screen.getByRole("radio", { name: new RegExp(`^${en.system.sharing.tierOff}`) }) as HTMLInputElement;
  const state = () => row(words.state);
  /** The page with a held receipt, then the gesture that makes two saves at once: the exclusions box
   *  is left, which saves it, for the Off tier, which saves on the click. */
  async function leaveTheBoxForOff() {
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: true, receipts: true, answering: OFFERED });
    shown();
    await release(READ, sharing({ participation: held }));
    await loaded();
    expect(state()).toContain(words.states.contributing);
    const box = screen.getByPlaceholderText("com.acme.*");
    fireEvent.change(box, { target: { value: "com.acme.*" } });
    fireEvent.blur(box);
    fireEvent.click(off());
    expect(waiting.filter(each => each.key === SAVE).length).toBe(2);
    return asked(READ);
  }
  const asSaved = (over: Record<string, unknown> = {}) => sharing({ tier: "off", excludeGlobs: ["com.acme.*"], participation: pending, ...over });
  /** What the exclusion save answers when the server handled it before sharing was switched off. */
  const beforeOff = () => sharing({ tier: "keys", excludeGlobs: ["com.acme.*"], participation: held });

  it("an exclusion save that answers after sharing was switched off does not put the held receipt back: neither answer is shown, and the page reads again", async () => {
    const reads = await leaveTheBoxForOff();
    // The later save answers first. Its answer is not shown yet, and nothing is read while one is still out.
    await settle(SAVE, 1, { answer: asSaved() });
    expect(off().checked).toBe(false);
    expect(state()).toContain(words.states.contributing);
    expect(asked(READ)).toBe(reads);
    // The earlier save answers last, with the status as it was before the switch. It is not shown either.
    await settle(SAVE, 0, { answer: beforeOff() });
    expect(asked(READ)).toBe(reads + 1);
    await release(READ, asSaved());
    expect(state()).toContain(words.states.withdrawal_pending);
    expect(state()).not.toContain(words.states.contributing);
    expect(off().checked).toBe(true);
    // The paid panel was not asked again for any of it.
    expect(asked("GET /system/intelligence")).toBe(1);

    // A change made alone afterwards is its own answer again, with no read after it.
    fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${en.system.sharing.tierKeys}`) }));
    await release(SAVE, sharing({ tier: "keys", excludeGlobs: ["com.acme.*"], participation: pending }));
    expect(off().checked).toBe(false);
    expect(asked(READ)).toBe(reads + 1);
  });

  it("the same holds when the answers come back in the order the saves were made", async () => {
    const reads = await leaveTheBoxForOff();
    await settle(SAVE, 0, { answer: beforeOff() });
    expect(asked(READ)).toBe(reads);
    await settle(SAVE, 0, { answer: asSaved() });
    expect(asked(READ)).toBe(reads + 1);
    expect(state()).toContain(words.states.contributing);
    await release(READ, asSaved());
    expect(state()).toContain(words.states.withdrawal_pending);
    expect(off().checked).toBe(true);
  });

  it("one of the two failing changes nothing about that: the page says the save failed and still reads what the server holds", async () => {
    const reads = await leaveTheBoxForOff();
    await settle(SAVE, 1, { answer: asSaved({ excludeGlobs: [] }) });
    await settle(SAVE, 0, { fail: new ApiError(500, null) });
    expect(screen.getByText(en.system.sharing.saveFailed)).toBeTruthy();
    expect(asked(READ)).toBe(reads + 1);
    await release(READ, asSaved({ excludeGlobs: [] }));
    expect(state()).toContain(words.states.withdrawal_pending);
    expect(off().checked).toBe(true);
  });

  it("where that read fails the page says the status is not confirmed, marks no tier as chosen, and reads again when asked", async () => {
    const reads = await leaveTheBoxForOff();
    await settle(SAVE, 1, { answer: asSaved() });
    await settle(SAVE, 0, { answer: beforeOff() });
    expect(asked(READ)).toBe(reads + 1);
    await settle(READ, 0, { fail: new TypeError("Failed to fetch") });
    expect(screen.getByText(en.system.sharing.statusUnconfirmed)).toBeTruthy();
    // Neither answer is shown, and the status from before them is not presented as the one in force.
    expect(screen.getAllByRole("radio").map(radio => (radio as HTMLInputElement).checked)).toEqual([false, false, false]);
    expect(asked("GET /system/intelligence")).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.statusReadAgain }));
    expect(asked(READ)).toBe(reads + 2);
    await release(READ, asSaved());
    expect(screen.queryByText(en.system.sharing.statusUnconfirmed)).toBeNull();
    expect(off().checked).toBe(true);
    expect(state()).toContain(words.states.withdrawal_pending);
  });

  it("the identity reset pressed as the box is left is one of two as well: the withdrawal it asks for is not undone by the save's late answer", async () => {
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: true, receipts: true, answering: OFFERED });
    shown();
    await release(READ, sharing({ participation: held }));
    await loaded();
    const reads = asked(READ);
    const box = screen.getByPlaceholderText("com.acme.*");
    fireEvent.change(box, { target: { value: "com.acme.*" } });
    fireEvent.blur(box);
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.resetUuid }));
    const RESET = waiting.map(each => each.key).find(key => key.startsWith("POST /system/data-sharing/"))!;
    expect(RESET).toBeTruthy();
    await settle(RESET, 0, { answer: sharing({ submissionUuid: "new", excludeGlobs: ["com.acme.*"], participation: pending }) });
    expect(state()).toContain(words.states.contributing);
    await settle(SAVE, 0, { answer: sharing({ excludeGlobs: ["com.acme.*"], participation: held }) });
    expect(asked(READ)).toBe(reads + 1);
    await release(READ, sharing({ submissionUuid: "new", excludeGlobs: ["com.acme.*"], participation: pending }));
    expect(state()).toContain(words.states.withdrawal_pending);
    expect(state()).not.toContain(words.states.contributing);
  });

  it("a change that goes out while the page is reading again makes for one more read after both", async () => {
    const reads = await leaveTheBoxForOff();
    await settle(SAVE, 1, { answer: asSaved() });
    await settle(SAVE, 0, { answer: beforeOff() });
    expect(asked(READ)).toBe(reads + 1);
    // Another tier is chosen while that read is out.
    const reveal = () => screen.getByRole("radio", { name: name => name.startsWith(en.system.sharing.tierReveal) }) as HTMLInputElement;
    fireEvent.click(reveal());
    await settle(READ, 0, { answer: asSaved() });
    // The read's answer is from before the new change, so it is not shown, and nothing is read until the change is back.
    expect(off().checked).toBe(false);
    expect(asked(READ)).toBe(reads + 1);
    const chosen = sharing({ tier: "reveal", excludeGlobs: ["com.acme.*"], participation: pending });
    await settle(SAVE, 0, { answer: chosen });
    expect(reveal().checked).toBe(false);
    expect(asked(READ)).toBe(reads + 2);
    await release(READ, chosen);
    expect(reveal().checked).toBe(true);
    expect(state()).toContain(words.states.withdrawal_pending);
  });
});

describe("an exchange is built from what the instance holds, so Send now waits until the page knows it (#1396)", () => {
  const SAVE = "PUT /system/data-sharing", SEND = "POST /system/data-sharing/send", READ = "GET /system/data-sharing";
  /** A stand-in for the instance: what it holds changes only when it handles a request, and an exchange
   *  is built from what it holds at that moment, whatever a page shows. */
  let instance: { tier: string; excludeGlobs: string[] };
  /** The exclusions in force for each exchange the instance built. */
  let builtWith: string[][];
  /** What the instance's Macs carry, and what a stand-in collector received of it in each exchange. */
  const FLEET = ["com.acme.deploy", "internal.payroll", "one.tool", "two.tool", "org.public.editor"];
  let received: string[][];
  /** Saves the page has given up on and the instance has not carried out yet, oldest first. */
  let late: unknown[];
  const covers = (glob: string, id: string) => glob.endsWith("*") ? id.startsWith(glob.slice(0, -1)) : glob === id;
  const status = () => sharing({ tier: instance.tier, excludeGlobs: [...instance.excludeGlobs] });
  /** The instance handles the `nth` request for `key` that waits. `lost`: it handles it, and the answer
   *  never arrives. `cut` and `timed out`: the page's request ends without an answer, or with a proxy's
   *  504, and the instance has not handled it yet: `land` is when it does. `refused`: it refuses before
   *  changing anything. */
  const handle = (key: string, nth = 0, how: "answered" | "lost" | "cut" | "timed out" | "refused" = "answered") => {
    const due = waiting.filter(each => each.key === key)[nth];
    expect(due).toBeTruthy();
    if (how === "cut" || how === "timed out") {
      expect(key).toBe(SAVE);
      late.push(due.json);
      return settle(key, nth, { fail: how === "cut" ? new TypeError("Failed to fetch") : new ApiError(504, null) });
    }
    if (how !== "refused") {
      if (key === SAVE) Object.assign(instance, due.json);
      if (key === SEND) {
        builtWith.push([...instance.excludeGlobs]);
        received.push(FLEET.filter(id => !instance.excludeGlobs.some(glob => covers(glob, id))));
      }
    }
    if (how === "lost") return settle(key, nth, { fail: new TypeError("Failed to fetch") });
    if (how === "refused") return settle(key, nth, { fail: new ApiError(403, null) });
    return settle(key, nth, { answer: key === SEND ? { ...exchanged(status()), exchange: { ...exchanged(status()).exchange, payload: { excluded: [...instance.excludeGlobs] } } } : status() });
  };
  /** The oldest save the page gave up on is carried out now. */
  const land = () => { expect(late.length).toBeGreaterThan(0); Object.assign(instance, late.shift()); };
  const box = () => screen.getByPlaceholderText("com.acme.*") as HTMLTextAreaElement;
  const sendButton = () => screen.getByRole("button", { name: en.system.sharing.sendButton }) as HTMLButtonElement;
  const tier = (label: string) => screen.getByRole("radio", { name: name => name.startsWith(label) }) as HTMLInputElement;
  /** Type a list into the box and leave it, which saves it. */
  const leaveBoxWith = (text: string) => { fireEvent.change(box(), { target: { value: text } }); fireEvent.blur(box()); };
  async function opened(holding: { tier: string; excludeGlobs: string[] }) {
    instance = holding;
    builtWith = [];
    received = [];
    late = [];
    answers["GET /system/intelligence"] = () => paid("release-1", at(-48));
    useIntelligenceStore.setState({ enabled: true, receipts: false, answering: OFFERED });
    shown();
    // Every read that waits: the page's, and the receipt panel's own while the page has none to hand it.
    await release(READ, status());
    await loaded();
  }

  it("passes the confirmed tier and exclusion list to Send now and rereads after a refusal", async () => {
    await opened({ tier: "keys", excludeGlobs: ["private.*"] });
    send();
    expect(waiting.find((item) => item.key === SEND)?.json).toEqual({ tier: "keys", excludeGlobs: ["private.*"] });
    const detail = "Check the saved tier and exclusions.";
    await settle(SEND, 0, { fail: new ApiError(409, detail) });
    expect(screen.getByText(detail)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    instance.excludeGlobs = ["other.*"];
    await handle(READ);
    expect(box().value).toBe("other.*");
    expect(received).toEqual([]);
  });

  it("is not asked for while the exclusions it was pressed over are being saved, and what it then sends is built with them", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("com.acme.*");
    // The save is out. Send now cannot be pressed, and pressing it anyway asks for nothing.
    expect(sendButton().disabled).toBe(true);
    send();
    expect(asked(SEND)).toBe(0);
    await handle(SAVE);
    expect(sendButton().disabled).toBe(false);
    send();
    await handle(SEND);
    expect(builtWith).toEqual([["com.acme.*"]]);
  });

  it("is not asked for after that save was refused: nothing is built without the exclusion, and it goes once the list is saved", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("com.acme.*");
    await handle(SAVE, 0, "refused");
    expect(screen.getByText(en.system.sharing.saveFailed)).toBeTruthy();
    // A change that failed is read after: the instance holds no exclusion, and the box holds one.
    await handle(READ);
    expect(box().value).toBe("com.acme.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(screen.getByText(en.system.sharing.sendWaitsExclusions)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    send();
    expect(asked(SEND)).toBe(0);
    expect(builtWith).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.exclusionsSave }));
    await handle(SAVE);
    expect(screen.queryByText(en.system.sharing.exclusionsUnsaved)).toBeNull();
    send();
    await handle(SEND);
    expect(builtWith).toEqual([["com.acme.*"]]);
  });

  it("goes after a save whose answer was lost, once the page has read that the instance does hold the list", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("com.acme.*");
    await handle(SAVE, 0, "lost");
    expect(screen.getByText(en.system.sharing.saveFailed)).toBeTruthy();
    // Until the read is back the page does not know, and Send now waits.
    expect(sendButton().disabled).toBe(true);
    expect(screen.getByText(en.system.sharing.sendWaitsStatus)).toBeTruthy();
    await handle(READ);
    expect(screen.queryByText(en.system.sharing.exclusionsUnsaved)).toBeNull();
    expect(sendButton().disabled).toBe(false);
    send();
    await handle(SEND);
    expect(builtWith).toEqual([["com.acme.*"]]);
  });

  it("two saves of the box handled in the other order leave the older list in force: the box keeps what was typed, says it is not saved, and Send now waits for it", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("one.*");
    leaveBoxWith("one.*\ntwo.*");
    expect(waiting.filter(each => each.key === SAVE).length).toBe(2);
    // The instance handles the later save first and the earlier one last.
    await handle(SAVE, 1);
    await handle(SAVE, 0);
    expect(instance.excludeGlobs).toEqual(["one.*"]);
    await handle(READ);
    expect(box().value).toBe("one.*\ntwo.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    send();
    expect(asked(SEND)).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.exclusionsSave }));
    await handle(SAVE);
    send();
    await handle(SEND);
    expect(builtWith).toEqual([["one.*", "two.*"]]);
  });

  it("a list of the same length is not taken for the one in the box", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("one.*");
    leaveBoxWith("two.*");
    await handle(SAVE, 1);
    await handle(SAVE, 0);
    await handle(READ);
    expect(instance.excludeGlobs).toEqual(["one.*"]);
    expect(box().value).toBe("two.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
  });

  it("nor is a stored list that begins with the box's: an exclusion taken out of the box is in force until that is saved", async () => {
    await opened({ tier: "keys", excludeGlobs: ["one.*", "two.*"] });
    leaveBoxWith("one.*");
    await handle(SAVE, 0, "refused");
    await handle(READ);
    expect(instance.excludeGlobs).toEqual(["one.*", "two.*"]);
    expect(box().value).toBe("one.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
  });

  it("waits for a change of tier as it does for the exclusions", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    fireEvent.click(tier(en.system.sharing.tierReveal));
    send();
    expect(asked(SEND)).toBe(0);
    expect(screen.getByText(en.system.sharing.sendWaitsStatus)).toBeTruthy();
    await handle(SAVE);
    expect(screen.queryByText(en.system.sharing.sendWaitsStatus)).toBeNull();
    send();
    expect(asked(SEND)).toBe(1);
  });

  it("a box nobody has edited follows the list the instance holds, and its counts with it; one being edited keeps the edit", async () => {
    await opened({ tier: "keys", excludeGlobs: ["one.*"] });
    const counted = () => String(request.mock.calls.filter(call => String(call[0]).startsWith("/system/data-sharing/exclusion-candidates")).at(-1)?.[0]);
    expect(counted()).toContain("one.*");
    // The list was changed from somewhere else. The answer to a change made here brings it.
    instance.excludeGlobs = ["other.*"];
    fireEvent.click(tier(en.system.sharing.tierReveal));
    await handle(SAVE);
    expect(box().value).toBe("other.*");
    expect(counted()).toContain("other.*");
    expect(screen.queryByText(en.system.sharing.exclusionsUnsaved)).toBeNull();
    expect(sendButton().disabled).toBe(false);
    // With an edit in the box, the same leaves the edit and says it is not the list in force.
    fireEvent.change(box(), { target: { value: "mine.*" } });
    instance.excludeGlobs = ["third.*"];
    fireEvent.click(tier(en.system.sharing.tierKeys));
    await handle(SAVE);
    expect(box().value).toBe("mine.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
  });

  it("the keyboard keeps its place: no button to land on as the box is left, and the two that go when pressed hand it to what stays", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    act(() => box().focus());
    fireEvent.change(box(), { target: { value: "com.acme.*" } });
    // Said while typing, with no button: the box saves as it is left.
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(screen.queryByRole("button", { name: en.system.sharing.exclusionsSave })).toBeNull();
    act(() => box().blur());
    expect(screen.queryByRole("button", { name: en.system.sharing.exclusionsSave })).toBeNull();
    await handle(SAVE, 0, "refused");
    await handle(READ);
    // The save failed, so there is a button now. Pressing it takes it away, and the keyboard goes to the box.
    const save = screen.getByRole("button", { name: en.system.sharing.exclusionsSave });
    act(() => save.focus());
    fireEvent.click(save);
    expect(document.activeElement).toBe(box());
    // The person leaves the box again, which saves it once more. Both are lost, and so is the read after them.
    act(() => box().blur());
    expect(waiting.filter(each => each.key === SAVE).length).toBe(2);
    await handle(SAVE, 0, "lost");
    await handle(SAVE, 0, "lost");
    await handle(READ, 0, "lost");
    act(() => screen.getByRole("button", { name: en.system.sharing.statusReadAgain }).focus());
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.statusReadAgain }));
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: en.system.sharing.tierHeading }));
    await handle(READ);
    expect(screen.queryByText(en.system.sharing.statusUnconfirmed)).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: en.system.sharing.tierHeading }));
  });

  it("with sharing switched on as the box is left and the read after both saves failing, Off is not shown as chosen, the warning stays, and Off can be chosen", async () => {
    await opened({ tier: "off", excludeGlobs: [] });
    leaveBoxWith("com.acme.*");
    fireEvent.click(tier(en.system.sharing.tierKeys));
    await handle(SAVE);
    await handle(SAVE);
    expect(instance).toEqual({ tier: "keys", excludeGlobs: ["com.acme.*"] });
    await handle(READ, 0, "lost");
    // Uploads are on at the instance. The page does not know, so it shows no tier as the one in force.
    expect(screen.getByText(en.system.sharing.statusUnconfirmed)).toBeTruthy();
    expect(tier(en.system.sharing.tierOff).checked).toBe(false);
    expect(tier(en.system.sharing.tierKeys).checked).toBe(false);
    // Nor does it give "sharing is off" as the reason Send now cannot go, or say the box is unsaved: it does not know either.
    expect(screen.queryByText(en.system.sharing.sendBlockedOff)).toBeNull();
    expect(screen.queryByText(en.system.sharing.exclusionsUnsaved)).toBeNull();
    expect(screen.getByText(en.system.sharing.sendWaitsStatus)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    // Showing the payload is another request, and takes nothing away from the warning.
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.previewButton }));
    await release("GET /system/data-sharing/preview", { tier: "keys" });
    expect(screen.getByText(en.system.sharing.statusUnconfirmed)).toBeTruthy();
    // Off is a choice to make, though the status before all this said Off: it is saved, and its answer is the status.
    fireEvent.click(tier(en.system.sharing.tierOff));
    await handle(SAVE);
    expect(instance.tier).toBe("off");
    expect(tier(en.system.sharing.tierOff).checked).toBe(true);
    expect(screen.queryByText(en.system.sharing.statusUnconfirmed)).toBeNull();
    expect(builtWith).toEqual([]);
  });

  it("holds Send now while the status is not confirmed, until Read again reads it", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("com.acme.*");
    fireEvent.click(tier(en.system.sharing.tierReveal));
    await handle(SAVE);
    await handle(SAVE);
    await handle(READ, 0, "lost");
    expect(screen.getByText(en.system.sharing.statusUnconfirmed)).toBeTruthy();
    expect(screen.getByText(en.system.sharing.sendWaitsStatus)).toBeTruthy();
    send();
    expect(asked(SEND)).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.statusReadAgain }));
    await handle(READ);
    expect(screen.queryByText(en.system.sharing.statusUnconfirmed)).toBeNull();
    expect(tier(en.system.sharing.tierReveal).checked).toBe(true);
    send();
    await handle(SEND);
    expect(builtWith).toEqual([["com.acme.*"]]);
  });

  it("a save that failed and the read after it that failed are both said, each in the language the page is in", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("com.acme.*");
    fireEvent.click(tier(en.system.sharing.tierOff));
    await handle(SAVE, 1);
    await handle(SAVE, 0, "refused");
    expect(screen.getByText(en.system.sharing.saveFailed)).toBeTruthy();
    // The language changes while the read is still out.
    fireEvent.click(screen.getByRole("button", { name: "to German" }));
    await handle(READ, 0, "lost");
    expect(screen.getByText(de.system.sharing.saveFailed)).toBeTruthy();
    expect(screen.getByText(de.system.sharing.statusUnconfirmed)).toBeTruthy();
    expect(screen.queryByText(en.system.sharing.saveFailed)).toBeNull();
    expect(screen.queryByText(en.system.sharing.statusUnconfirmed)).toBeNull();
  });

  /** Let the counts be answered: each pattern asked about, and a suggestion for two prefixes. */
  const countable = () => {
    answers["GET /system/data-sharing/exclusion-candidates"] = path => {
      const globs = new URL(path, "http://x").searchParams.getAll("glob").filter(Boolean);
      return { catalogTitles: 1, libraryTitles: 1, moreGlobs: 0, moreGroups: 0,
        globs: globs.map(glob => ({ glob, source: "typed", appCount: 1, deviceCount: 1, caseMisses: [], moreCaseMisses: 0 })),
        groups: ["one", "two"].map(prefix => ({ prefix, suggestion: `${prefix}.*`, excluded: globs.includes(`${prefix}.*`), appCount: 1, deviceCount: 1, apps: [] })) };
    };
  };
  /** The patterns the page shows a count for. */
  const counted = () => screen.queryAllByText(en.system.sharing.globMatches(1, 1), { exact: false, selector: "p" })
    .map(line => line.querySelector("code")?.textContent);
  const suggestion = (glob: string) => screen.queryByRole("button", { name: en.system.sharing.addGlob(glob) });
  const accept = (glob: string) => act(async () => { fireEvent.click(suggestion(glob)!); await Promise.resolve(); });

  it("two suggestions whose saves answer in the other order leave the counts for the list both made, which is the one confirmed", async () => {
    countable();
    await opened({ tier: "keys", excludeGlobs: [] });
    // Both are pressed before the first count is back, as two quick presses are.
    const first = suggestion("one.*")!, second = suggestion("two.*")!;
    fireEvent.click(first);
    fireEvent.click(second);
    await act(async () => { await Promise.resolve(); });
    expect(box().value).toBe("one.*\ntwo.*");
    // The instance handled them in order; the later answer comes back first and the earlier one last.
    Object.assign(instance, { excludeGlobs: ["one.*", "two.*"] });
    await settle(SAVE, 1, { answer: status() });
    await settle(SAVE, 0, { answer: sharing({ excludeGlobs: ["one.*"] }) });
    await handle(READ);
    expect(box().value).toBe("one.*\ntwo.*");
    expect(counted()).toEqual(["one.*", "two.*"]);
    expect(suggestion("one.*")).toBeNull();
    expect(suggestion("two.*")).toBeNull();
    expect(screen.queryByText(en.system.sharing.exclusionsUnsaved)).toBeNull();
    send();
    await handle(SEND);
    expect(received).toEqual([["com.acme.deploy", "internal.payroll", "org.public.editor"]]);
  });

  it("the same two handled in the other order: the list in force is the first one's, the box and its counts keep both, and nothing is sent until both are saved", async () => {
    countable();
    await opened({ tier: "keys", excludeGlobs: [] });
    await accept("one.*");
    await accept("two.*");
    await handle(SAVE, 1);
    await handle(SAVE, 0);
    await handle(READ);
    expect(instance.excludeGlobs).toEqual(["one.*"]);
    expect(box().value).toBe("one.*\ntwo.*");
    expect(counted()).toEqual(["one.*", "two.*"]);
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    send();
    expect(asked(SEND)).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.exclusionsSave }));
    await handle(SAVE);
    send();
    await handle(SEND);
    expect(received).toEqual([["com.acme.deploy", "internal.payroll", "org.public.editor"]]);
  });

  it("a status that holds the very list in the box still brings its counts, where those on the page are for another list", async () => {
    countable();
    await opened({ tier: "keys", excludeGlobs: ["one.*"] });
    expect(counted()).toEqual(["one.*"]);
    // The person is still in the box, so nothing has counted what they typed. Another administrator saved the same list.
    act(() => box().focus());
    fireEvent.change(box(), { target: { value: "one.*\ntwo.*" } });
    instance.excludeGlobs = ["one.*", "two.*"];
    fireEvent.click(tier(en.system.sharing.tierReveal));
    await handle(SAVE);
    expect(box().value).toBe("one.*\ntwo.*");
    expect(counted()).toEqual(["one.*", "two.*"]);
  });

  it("a count that typing cut off is asked for again once a status holds that list", async () => {
    countable();
    await opened({ tier: "keys", excludeGlobs: ["one.*"] });
    const answering = answers["GET /system/data-sharing/exclusion-candidates"];
    // The box is left with two, and their count does not come back before the person is typing again.
    delete answers["GET /system/data-sharing/exclusion-candidates"];
    leaveBoxWith("one.*\ntwo.*");
    act(() => box().focus());
    fireEvent.change(box(), { target: { value: "one.*\ntwo.*\nthr" } });
    fireEvent.change(box(), { target: { value: "one.*\ntwo.*" } });
    expect(counted()).toEqual(["one.*"]);
    answers["GET /system/data-sharing/exclusion-candidates"] = answering;
    await handle(SAVE);
    expect(counted()).toEqual(["one.*", "two.*"]);
  });

  it("an exclusion put back while its removal is being saved stays in the box, and Send now waits until it is saved again", async () => {
    await opened({ tier: "keys", excludeGlobs: ["internal.*"] });
    leaveBoxWith("");
    // The removal is still out, and the person thinks better of it. The page's status still holds the exclusion.
    act(() => box().focus());
    fireEvent.change(box(), { target: { value: "internal.*" } });
    await handle(SAVE);
    expect(instance.excludeGlobs).toEqual([]);
    expect(box().value).toBe("internal.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    send();
    expect(asked(SEND)).toBe(0);
    // Leaving the box saves it.
    act(() => box().blur());
    await handle(SAVE);
    expect(box().value).toBe("internal.*");
    send();
    await handle(SEND);
    expect(received).toEqual([["com.acme.deploy", "one.tool", "two.tool", "org.public.editor"]]);
  });

  it("the same where the removal and the restored list are both saved and handled in the other order", async () => {
    await opened({ tier: "keys", excludeGlobs: ["internal.*"] });
    leaveBoxWith("");
    leaveBoxWith("internal.*");
    await handle(SAVE, 1);
    await handle(SAVE, 0);
    await handle(READ);
    expect(instance.excludeGlobs).toEqual([]);
    expect(box().value).toBe("internal.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    send();
    expect(asked(SEND)).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.exclusionsSave }));
    await handle(SAVE);
    send();
    await handle(SEND);
    expect(received[0]).not.toContain("internal.payroll");
  });

  it.each(["cut", "timed out"] as const)("a save that was %s can be carried out after the page has read a newer list: Send now stays off, and nothing leaves without the newer exclusion", async how => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("one.*");
    leaveBoxWith("one.*\ntwo.*");
    await handle(SAVE, 0, how);
    await handle(SAVE);
    await handle(READ);
    // What the page shows, what it read and what the instance holds agree, and the older save is still to come.
    expect(instance.excludeGlobs).toEqual(["one.*", "two.*"]);
    expect(box().value).toBe("one.*\ntwo.*");
    expect(screen.queryByText(en.system.sharing.exclusionsUnsaved)).toBeNull();
    expect(screen.getByText(en.system.sharing.sendWaitsUnanswered)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    land();
    expect(instance.excludeGlobs).toEqual(["one.*"]);
    send();
    expect(asked(SEND)).toBe(0);
    expect(received).toEqual([]);
    // The next status the page takes shows it. The box keeps the newer list and says it is not the one in force.
    fireEvent.click(tier(en.system.sharing.tierReveal));
    await handle(SAVE);
    expect(box().value).toBe("one.*\ntwo.*");
    expect(screen.getByText(en.system.sharing.exclusionsUnsaved)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
  });

  it("it stays off across a visit to another page, and a reload, which reads what has become of the save, ends it", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("one.*");
    leaveBoxWith("one.*\ntwo.*");
    await handle(SAVE, 0, "cut");
    await handle(SAVE);
    await handle(READ);
    cleanup();
    shown();
    await release(READ, status());
    await loaded();
    expect(screen.getByText(en.system.sharing.sendWaitsUnanswered)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    land();
    // A reload empties what the tab remembers. The page then shows the list in force, and an exchange is built with it.
    cleanup();
    useUnansweredChanges.setState({ changes: [], visit: null });
    shown();
    await release(READ, status());
    await loaded();
    expect(box().value).toBe("one.*");
    send();
    await handle(SEND);
    expect(received).toEqual([["com.acme.deploy", "internal.payroll", "two.tool", "org.public.editor"]]);
  });

  it("a save still out when the page is left holds Send now on the next visit, also once its answer has gone to the page that was left", async () => {
    await opened({ tier: "keys", excludeGlobs: ["internal.*"] });
    leaveBoxWith("");
    cleanup();
    shown();
    // This visit reads before the instance has handled the removal.
    await release(READ, status());
    await loaded();
    expect(box().value).toBe("internal.*");
    expect(sendButton().disabled).toBe(true);
    await handle(SAVE);
    expect(instance.excludeGlobs).toEqual([]);
    expect(screen.getByText(en.system.sharing.sendWaitsUnanswered)).toBeTruthy();
    send();
    expect(asked(SEND)).toBe(0);
    expect(received).toEqual([]);
  });

  it("one that was answered before the page was opened again, or refused, holds nothing later", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    leaveBoxWith("one.*");
    cleanup();
    await handle(SAVE);
    shown();
    await release(READ, status());
    await loaded();
    expect(box().value).toBe("one.*");
    leaveBoxWith("two.*");
    await handle(SAVE, 0, "refused");
    await handle(READ);
    leaveBoxWith("one.*\ntwo.*");
    await handle(SAVE);
    expect(sendButton().disabled).toBe(false);
    send();
    await handle(SEND);
    expect(received).toEqual([["com.acme.deploy", "internal.payroll", "org.public.editor"]]);
  });

  it("a change of tier with no answer holds it the same way, and choosing that tier again, which makes the two agree, ends it", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    fireEvent.click(tier(en.system.sharing.tierReveal));
    await handle(SAVE, 0, "timed out");
    await handle(READ);
    expect(tier(en.system.sharing.tierKeys).checked).toBe(true);
    expect(screen.getByText(en.system.sharing.sendWaitsUnanswered)).toBeTruthy();
    expect(sendButton().disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "to German" }));
    expect(screen.getByText(de.system.sharing.sendWaitsUnanswered)).toBeTruthy();
    fireEvent.click(tier(de.system.sharing.tierReveal));
    await handle(SAVE);
    expect(screen.queryByText(de.system.sharing.sendWaitsUnanswered)).toBeNull();
    expect((screen.getByRole("button", { name: de.system.sharing.sendButton }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("an attempt held back by a withdrawal that still waits is not shown as an upload that was tried, in either language", async () => {
    await opened({ tier: "keys", excludeGlobs: [] });
    const row = (over: object) => ({ settings: status(), exchange: { ...exchanged(status()).exchange, trigger: "manual", outcome: "failed", ...over } });
    const when = (language: string) => new Date(at(0)).toLocaleString(language);
    const failed = (words: typeof en | typeof de, language: string) => words.system.sharing.resultFailed(when(language), "api.example");
    send();
    await settle(SEND, 0, { answer: row({ payload: null, error: "Upload held: the withdrawal has not been acknowledged." }) });
    expect(screen.getByText(en.system.sharing.resultHeld(when("en")))).toBeTruthy();
    expect(screen.getByText("Upload held: the withdrawal has not been acknowledged.")).toBeTruthy();
    expect(screen.queryByText(failed(en, "en"))).toBeNull();
    // No payload, so no box that reads "null".
    expect(document.querySelector("pre")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "to German" }));
    expect(screen.getByText(de.system.sharing.resultHeld(when("de")))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "to German" }));
    // An upload that was tried and failed has the payload it tried.
    fireEvent.click(screen.getByRole("button", { name: de.system.sharing.sendButton }));
    await settle(SEND, 0, { answer: row({ payload: { contract: "v1" }, error: "No answer from api.example within 10 seconds." }) });
    expect(screen.getByText(failed(de, "de"))).toBeTruthy();
    expect(screen.queryByText(de.system.sharing.resultHeld(when("de")))).toBeNull();
    expect(document.querySelector("pre")?.textContent).toContain("contract");
  });
});
