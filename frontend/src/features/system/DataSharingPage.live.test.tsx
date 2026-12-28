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
import { DataSharingPage } from "./DataSharingPage";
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
let answers: Record<string, () => unknown>;
let waiting: Array<{ key: string; answer: (value: unknown) => void }>;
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
  request.mockImplementation((path: string, options?: { method?: string }) => {
    const key = keyOf(path, options);
    // An answer that throws is a request that fails with what was thrown.
    if (key in answers) { try { return Promise.resolve(answers[key]()); } catch (failure) { return Promise.reject(failure); } }
    return new Promise(resolve => { if (!NEVER.includes(key)) waiting.push({ key, answer: resolve }); });
  });
  vi.setSystemTime(NOW);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  localStorage.removeItem("locale");
  useIntelligenceStore.getState().forget();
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
