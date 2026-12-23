// @vitest-environment jsdom
/** Every action on Settings › AI ends in a result beside its control, announced and dated (#1204). API stubbed. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AISettingsPage } from "./AISettingsPage";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
vi.mock("@/features/settings/flagStore", () => ({ useFeatureFlagStore: () => true }));
vi.mock("./AIActivityEntry", () => ({ AIActivityEntry: () => null }));

const SAVED_AT = "2026-12-22T15:04:05Z";
const apple = { provider: "apple_fm", baseUrl: "http://127.0.0.1:1976/v1", model: "system", key: "none" };
const ollama = { provider: "openai_compatible", baseUrl: "http://127.0.0.1:11434/v1", model: "first", key: "optional" };
const kept = { hostReach: "custom", hasKey: false, reasoningEffort: null, updatedAt: SAVED_AT, updatedBy: "sam@example.com" };
const met = { saved: true, native: true, met: true, measurementError: null,
  checks: ["macos", "chip", "window"].map(name => ({ name, state: "pass", code: `${name}_ok`, value: null, source: "this_mac", measuredAt: SAVED_AT })) };
const refusal = { kind: "http_status", status: 500, message: "HTTP 500." };
type Answer = (opts?: { method?: string }) => unknown;

/** The page with the cards in `saved` already saved. `answers` replaces what one path answers. */
async function open(saved: (typeof apple)[], answers: Record<string, Answer> = {}, locale = "en") {
  localStorage.setItem("locale", locale);
  const card = (entry: typeof apple) => ({ ...entry, ...kept });
  const reads: Record<string, unknown> = {
    "/system/data-sharing": { aiInference: true },
    "/system/ai/host": { runtime: "mac_app", hostOs: "macos", appleSilicon: true, evidence: {} },
    "/system/ai/providers": { entries: [apple, ollama].map(e => ({ ...e, models: [e.model], usesHostReach: false })), reasoningEfforts: ["low"] },
    "/system/ai/configs": { configs: saved.map(card) },
    "/system/ai/configs/apple_fm": card(apple), "/system/ai/apple/requirements": met,
    "/inventory-summaries/settings": { enabled: false, provider: "apple_fm", intervalSeconds: 2, preprompt: "" },
    "/explain/settings": { enabled: false, provider: null, sources: [], disclosure: { inventory: [], change_log: [], definitions: [] } }
  };
  vi.mocked(apiRequest).mockImplementation(async (path, opts) => answers[path] ? answers[path](opts) : reads[path]);
  render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
  await screen.findByDisplayValue((saved[0] ?? apple).baseUrl);
}
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const regions = (role: "status" | "alert", words: string) => screen.queryAllByRole(role).filter(region => region.textContent?.startsWith(words));
/** The one region that says `words`, with the time after them. */
async function announced(role: "status" | "alert", words: string) {
  await waitFor(() => expect(regions(role, words)).toHaveLength(1));
  const [region] = regions(role, words);
  expect(within(region).getByText((_, element) => element?.tagName === "TIME").textContent).toMatch(/\d{1,2}:\d\d:\d\d/);
  return region;
}
const throws = (detail: string): Answer => () => { throw new ApiError(500, detail, detail); };

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(new Date("2026-12-23T09:00:01Z")); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.clearAllMocks(); localStorage.removeItem("locale"); });

it.each([["en", en], ["de", de]] as const)("Save on the Apple card is confirmed and announced, and a second Save by its time, in %s", async (locale, words) => {
  await open([apple], {}, locale);
  const before = screen.getAllByRole("status");
  fireEvent.click(button(words.ai.save));
  const region = await announced("status", words.ai.savedNotice);
  expect(screen.queryAllByRole("alert")).toHaveLength(0);
  expect(before).toContain(region); // It was on the page, empty, before there was anything to announce.
  const first = region.textContent;
  await waitFor(() => expect(button(words.ai.save).getAttribute("aria-disabled")).toBeNull());
  vi.setSystemTime(new Date("2026-12-23T09:00:09Z"));
  fireEvent.click(button(words.ai.save));
  await waitFor(() => expect(region.textContent).toMatch(/:09/));
  expect(region.textContent).not.toBe(first);
});

it.each([["en", en], ["de", de]] as const)("a saved card says when it was saved and by whom, in %s", async (locale, words) => {
  await open([apple], {}, locale);
  const card = screen.getByRole("radio", { name: /^Apple Foundation Models/ }).closest("label") as HTMLElement;
  expect(within(card).getByText(words.ai.savedBy(new Date(SAVED_AT).toLocaleString(locale), "sam@example.com"))).toBeTruthy();
  expect(screen.getAllByText(/sam@example\.com/)).toHaveLength(1);
});

describe("the other actions say what they came to", () => {
  it("Send: an answer, a failed reply and a request that never left", async () => {
    const reply = { wire: "openai_chat", destination: "d", model: "m", content: "Hi", reasoning: null, finishReason: "stop", completionTokens: 1, latencyMs: 5, error: null };
    await open([ollama], { "/system/ai/test": () => ({ ...reply, outcome: "answered" }) });
    fireEvent.click(button(en.ai.send));
    await announced("status", en.ai.resultBelow(en.ai.outcome.answered));
    cleanup();
    await open([ollama], { "/system/ai/test": () => ({ ...reply, outcome: "error", content: "", error: refusal }) });
    fireEvent.click(button(en.ai.send));
    await announced("alert", en.ai.resultBelow(en.ai.outcome.error));
    cleanup();
    await open([ollama], { "/system/ai/test": throws("Not sent.") });
    fireEvent.click(button(en.ai.send));
    await announced("alert", "Not sent.");
  });
});

it("a Send's result goes with the card it was sent from, landed or still out", async () => {
  const reply = { wire: "openai_chat", destination: "d", model: "m", content: "Hi", reasoning: null, finishReason: "stop", completionTokens: 1, latencyMs: 5, error: null, outcome: "answered" };
  let land!: () => void;
  const answers: Record<string, Answer> = { "/system/ai/test": () => reply };
  await open([ollama], answers);
  const pick = (name: RegExp) => { fireEvent.click(screen.getByRole("radio", { name })); };
  fireEvent.click(button(en.ai.send));
  await announced("status", en.ai.resultBelow(en.ai.outcome.answered));
  pick(/^Apple Foundation Models/);
  await screen.findByDisplayValue(apple.baseUrl);
  expect([regions("status", en.ai.outcome.answered).length, screen.queryByText("Hi")]).toEqual([0, null]);
  pick(/^OpenAI-compatible/);
  await screen.findByDisplayValue(ollama.baseUrl);
  answers["/system/ai/test"] = () => new Promise(done => { land = () => done(reply); });
  fireEvent.click(button(en.ai.send));
  expect(button(en.ai.sending).getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(button(en.ai.sending)); // A second press sends nothing.
  expect(vi.mocked(apiRequest).mock.calls.filter(([path]) => path === "/system/ai/test")).toHaveLength(2);
  pick(/^Apple Foundation Models/);
  await screen.findByDisplayValue(apple.baseUrl);
  await act(async () => land());
  expect([regions("status", en.ai.outcome.answered).length, screen.queryByText("Hi")]).toEqual([0, null]);
  // A late failure says nothing on the other card either, and does not end the Send that is out there now.
  const fail: (() => void)[] = [];
  answers["/system/ai/test"] = () => new Promise((_, refuse) => { fail.push(() => refuse(new ApiError(500, "Late."))); });
  fireEvent.click(button(en.ai.send));
  pick(/^OpenAI-compatible/);
  await screen.findByDisplayValue(ollama.baseUrl);
  fireEvent.click(button(en.ai.send));
  await act(async () => fail[0]());
  expect([regions("alert", "Late.").length, button(en.ai.sending).getAttribute("aria-disabled")]).toEqual([0, "true"]);
  await act(async () => fail[1]());
  await announced("alert", "Late.");
});

it.each([["en", en], ["de", de]] as const)("Reasoning effort says what the endpoint's default means, in %s", async (locale, words) => {
  await open([ollama], {}, locale);
  expect(screen.getByLabelText(new RegExp(`^${words.ai.reasoningEffort}`)).closest("label")?.textContent).toContain(words.ai.reasoningDefaultHelp);
});

describe("the keyboard keeps its place", () => {
  // jsdom's :focus-visible is its :focus, so every focus here is ringed, as a keyboard's is.
  const press = (name: string) => { act(() => button(name).focus()); fireEvent.click(button(name)); };

  it("on Save while the save is out, and a second press then sends nothing", async () => {
    let finish!: () => void;
    await open([apple], { "/system/ai/configs/apple_fm": () => new Promise(done => { finish = () => done({ ...apple, ...kept }); }) });
    press(en.ai.save);
    const busy = button(en.ai.saving);
    expect([document.activeElement, busy.getAttribute("aria-disabled"), busy.disabled]).toEqual([busy, "true", false]);
    fireEvent.click(busy);
    expect(vi.mocked(apiRequest).mock.calls.filter(([, opts]) => opts?.method === "PUT")).toHaveLength(1);
    await act(async () => finish());
    await waitFor(() => expect(document.activeElement).toBe(button(en.ai.save)));
  });

  it("from Remove to Cancel and back, and to Save once the card is removed", async () => {
    const saved = [ollama];
    await open(saved, { "/system/ai/configs": () => ({ configs: saved.map(e => ({ ...e, ...kept })) }), "/system/ai/configs/openai_compatible": () => { saved.length = 0; } });
    press(en.ai.remove);
    expect(document.activeElement).toBe(button(en.ai.cancel));
    press(en.ai.cancel);
    expect(document.activeElement).toBe(button(en.ai.remove));
    press(en.ai.remove);
    press(en.ai.remove);
    await announced("status", en.ai.removedNotice);
    expect(document.activeElement).toBe(button(en.ai.save));
  });

  it("to Save, not to the next card's Remove, when the page moves to another saved card", async () => {
    const saved = [apple, ollama];
    await open(saved, {
      "/system/ai/host": () => ({ runtime: "container", hostOs: "linux", appleSilicon: false, evidence: {} }), // Offers the Apple card only while it is saved.
      "/system/ai/configs": () => ({ configs: saved.map(e => ({ ...e, ...kept })) }), "/system/ai/configs/apple_fm": () => { saved.shift(); }
    });
    press(en.ai.remove);
    act(() => button(en.ai.remove).focus());
    fireEvent.click(button(en.ai.remove));
    await announced("status", en.ai.removedNotice);
    await screen.findByDisplayValue(ollama.baseUrl);
    expect([document.activeElement, button(en.ai.remove).disabled]).toEqual([button(en.ai.save), false]);
  });

  it("and is not taken back from someone who has moved on while the removal is read back", async () => {
    const saved = [ollama];
    let read!: () => void;
    const answers: Record<string, Answer> = { "/system/ai/configs/openai_compatible": () => {
      saved.length = 0;
      answers["/system/ai/configs"] = () => new Promise(done => { read = () => done({ configs: [] }); });
    } };
    await open(saved, answers);
    press(en.ai.remove);
    act(() => button(en.ai.remove).focus());
    await act(async () => { fireEvent.click(button(en.ai.remove)); });
    const field = screen.getByLabelText(en.ai.baseUrl);
    act(() => field.focus());
    await act(async () => read());
    await announced("status", en.ai.removedNotice);
    expect(document.activeElement).toBe(field);
  });

  it("and is left alone for the mouse in Safari, which puts the focus on the row the button is in", async () => {
    const saved = [ollama];
    await open(saved, { "/system/ai/configs": () => ({ configs: saved.map(e => ({ ...e, ...kept })) }), "/system/ai/configs/openai_compatible": () => { saved.length = 0; } });
    const row = button(en.ai.remove).parentElement as HTMLElement;
    const click = (name: string) => { act(() => row.focus()); fireEvent.click(button(name)); };
    click(en.ai.remove);
    expect(document.activeElement).toBe(row);
    click(en.ai.remove);
    await announced("status", en.ai.removedNotice);
    expect(document.activeElement).toBe(row);
  });
});
