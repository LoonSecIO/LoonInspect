// @vitest-environment jsdom
/** Exercise Send now and delayed saves against a simulated server and collector (#1396). */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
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
