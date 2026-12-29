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
const refusal = { kind: "http_status", status: 500, message: "HTTP 500: The service could not complete the request." };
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

describe("each other action says what it came to", () => {
  it("the consent switch, both ways and when it fails", async () => {
    let granted = true;
    await open([apple], { "/system/data-sharing": opts => ({ aiInference: opts?.method ? (granted = !granted) : granted }) });
    fireEvent.click(button(en.ai.consentToggleOff));
    await announced("status", en.ai.consentWithdrawnNotice);
    fireEvent.click(button(en.ai.consentToggleOn));
    await announced("status", en.ai.consentGrantedNotice);
    expect(regions("status", en.ai.consentWithdrawnNotice)).toHaveLength(0);
    cleanup();
    await open([apple], { "/system/data-sharing": opts => { if (opts?.method) throw new Error("down"); return { aiInference: true }; } });
    fireEvent.click(button(en.ai.consentToggleOff));
    await announced("alert", en.ai.saveFailed);
  });

  it("Load models: the count, that a list is not an answer, and a refusal", async () => {
    await open([ollama], { "/system/ai/models": () => ({ models: [{ id: "first" }], latencyMs: 7, error: null }) });
    fireEvent.click(button(en.ai.loadModels));
    fireEvent.click(button(en.ai.loadingModels)); // A second press sends nothing.
    await announced("status", en.ai.modelsLoaded(1, 7));
    expect(vi.mocked(apiRequest).mock.calls.filter(([path]) => path === "/system/ai/models")).toHaveLength(1);
    expect(screen.getByText(en.ai.modelsListNote)).toBeTruthy();
    cleanup();
    await open([ollama], { "/system/ai/models": () => ({ models: [], latencyMs: 7, error: refusal }) });
    fireEvent.click(button(en.ai.loadModels));
    expect((await announced("alert", refusal.message)).textContent?.match(/500/g)).toHaveLength(1);
    expect(screen.queryByText(en.ai.modelsListNote)).toBeNull();
  });

  it("Send: an answer, a failed reply and a request that never left", async () => {
    const reply = { wire: "openai_chat", destination: "d", model: "m", content: "Hi", reasoning: null, finishReason: "stop", completionTokens: 1, latencyMs: 5, error: null };
    await open([ollama], { "/system/ai/test": () => ({ ...reply, outcome: "answered" }) });
    fireEvent.click(button(en.ai.send));
    await announced("status", en.ai.resultBelow(en.ai.outcome.answered));
    cleanup();
    await open([ollama], { "/system/ai/test": () => ({ ...reply, outcome: "error", content: "", error: refusal }) });
    fireEvent.click(button(en.ai.send));
    await announced("alert", en.ai.resultBelow(en.ai.outcome.error));
    // The reply panel says it once too: no kind and no second status before the service's sentence.
    expect(screen.getByText(refusal.message).textContent).toBe(refusal.message);
    cleanup();
    await open([ollama], { "/system/ai/test": throws("Not sent.") });
    fireEvent.click(button(en.ai.send));
    await announced("alert", "Not sent.");
  });

  it("the Ollama preview: the model it chose, and its own failure beside it, not beside Send", async () => {
    const choice = { model: "first", reason: "loaded", loaded: ["first"], installed: ["first"] };
    const answers: Record<string, Answer> = { "/system/ai/ollama/preview": () => choice };
    await open([ollama], answers);
    const ask = () => { fireEvent.click(button("Preview model selection")); };
    fireEvent.change(screen.getByDisplayValue("Pinned model"), { target: { value: "loaded" } });
    ask();
    await announced("status", "first · Compatible model in memory.");
    expect(button(en.ai.send).disabled).toBe(false);
    answers["/system/ai/ollama/preview"] = () => ({ ...choice, model: null, reason: "no_compatible_loaded", loaded: [] });
    ask();
    await announced("status", "No compatible loaded model.");
    answers["/system/ai/ollama/preview"] = () => ({ ...choice, model: null, reason: "discovery_failed", loaded: [], installed: [] });
    ask();
    await announced("alert", "Discovery failed, no fallback selected. Check that Ollama is running at the base URL.");
    answers["/system/ai/ollama/preview"] = throws("Ollama did not answer.");
    ask();
    const alert = await announced("alert", "Ollama did not answer.");
    expect(button("Preview model selection").compareDocumentPosition(alert) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(alert.compareDocumentPosition(screen.getByLabelText(en.ai.model, { exact: true })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(button(en.ai.send).disabled).toBe(true);
  });

  it("the Ollama preview: an answer for settings that were edited meanwhile, the key included, is dropped and the button is ready again", async () => {
    const land: (() => void)[] = [];
    const out = () => vi.mocked(apiRequest).mock.calls.filter(([path]) => path === "/system/ai/ollama/preview").length;
    await open([ollama], { "/system/ai/configs/openai_compatible": () => ({ ...ollama, ...kept }), "/system/ai/ollama/preview": () => new Promise(done => { land.push(() => done({ model: "first", reason: "loaded", loaded: ["first"], installed: [] })); }) });
    fireEvent.change(screen.getByDisplayValue("Pinned model"), { target: { value: "loaded" } });
    fireEvent.click(button("Preview model selection"));
    fireEvent.click(button(en.ai.loadingModels)); // A second press sends nothing.
    expect(out()).toBe(1);
    fireEvent.change(screen.getByLabelText(/^API key/), { target: { value: "another" } });
    expect(button("Preview model selection").getAttribute("aria-disabled")).toBeNull();
    await act(async () => land[0]());
    expect([regions("status", "first").length, button(en.ai.send).disabled]).toEqual([0, true]);
    fireEvent.click(button("Preview model selection"));
    fireEvent.change(screen.getByLabelText(/^Preference order/), { target: { value: "first" } });
    fireEvent.click(button("Preview model selection"));
    await act(async () => land[2]());
    await act(async () => land[1]()); // The older answer, last. It does not take the newer one away.
    await announced("status", "first · Compatible model in memory.");
    expect(button(en.ai.send).disabled).toBe(false);
    // Save empties the key's field, so the next Send would go without the key the preview was asked with.
    fireEvent.click(button(en.ai.save));
    await announced("status", en.ai.savedNotice);
    expect(button(en.ai.send).disabled).toBe(true);
  });

  it("the inventory summaries and Explain cards", async () => {
    const put = (value: unknown): Answer => opts => { if (opts?.method) throw new Error("Refused."); return value; };
    await open([apple]);
    for (const [name, busy] of [[en.ai.explainSettings.save, en.ai.saving], [en.ai.inventorySummary.save, en.ai.inventorySummary.saving]]) {
      fireEvent.click(button(name));
      fireEvent.click(button(busy)); // A second press sends nothing.
      await waitFor(() => expect(button(name)).toBeTruthy());
    }
    await announced("status", en.ai.inventorySummary.saved);
    await announced("status", en.ai.explainSettings.saved);
    expect(vi.mocked(apiRequest).mock.calls.filter(([, opts]) => opts?.method === "PUT")).toHaveLength(2);
    cleanup();
    await open([apple], {
      "/inventory-summaries/settings": put({ enabled: false, provider: "apple_fm", intervalSeconds: 2, preprompt: "" }),
      "/explain/settings": put({ enabled: false, provider: null, sources: [], disclosure: { inventory: [], change_log: [], definitions: [] } })
    });
    fireEvent.click(button(en.ai.explainSettings.save));
    await announced("alert", en.ai.explainSettings.saveError);
    fireEvent.click(button(en.ai.inventorySummary.save));
    await announced("alert", `${en.ai.inventorySummary.saveError} Refused.`);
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

it("a second press on the consent switch sends nothing while the first is out", async () => {
  let land!: () => void;
  await open([apple], { "/system/data-sharing": opts => opts?.method ? new Promise(done => { land = () => done({ aiInference: false }); }) : { aiInference: true } });
  fireEvent.click(button(en.ai.consentToggleOff));
  fireEvent.click(button(en.ai.consentToggleOff));
  await act(async () => land());
  await announced("status", en.ai.consentWithdrawnNotice);
  expect(vi.mocked(apiRequest).mock.calls.filter(([path, opts]) => path === "/system/data-sharing" && opts?.method)).toHaveLength(1);
});

it.each([["en", en], ["de", de]] as const)("Reasoning effort says what the endpoint's default means, in %s", async (locale, words) => {
  await open([ollama], {}, locale);
  expect(screen.getByLabelText(new RegExp(`^${words.ai.reasoningEffort}`)).closest("label")?.textContent).toContain(words.ai.reasoningDefaultHelp);
});

describe("while the saved cards could not be read", () => {
  it("a card that could not be saved anyway keeps its own reason", async () => {
    await open([], { "/system/ai/configs": throws("The database did not answer.") });
    fireEvent.change(screen.getByLabelText(en.ai.model, { exact: true }), { target: { value: "" } });
    expect([screen.queryByText(en.ai.saveBlocked) !== null, screen.queryByText(en.ai.saveBlockedUnread)]).toEqual([true, null]);
  });

  it.each([["en", en], ["de", de]] as const)("a press on Save sends nothing, and the page says why, in %s", async (locale, words) => {
    // The server holds this card with another model. The page cannot read it and shows the default.
    for (const [failure, provider] of [[throws("The database did not answer."), null], [() => null, "openai_compatible"]] as [Answer, string | null][]) {
      const explain = { enabled: false, provider, sources: [], disclosure: { inventory: [], change_log: [], definitions: [] } };
      await open([], { "/system/ai/configs": failure, "/explain/settings": () => explain }, locale);
      fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${words.ai.providerLabels.openai_compatible}`) }));
      await screen.findByDisplayValue(ollama.model);
      expect(button(words.ai.save).disabled).toBe(true);
      fireEvent.click(button(words.ai.save));
      expect(button(words.ai.explainSettings.save).disabled).toBe(provider !== null); // It can still be turned off.
      expect(vi.mocked(apiRequest).mock.calls.filter(([, opts]) => opts?.method === "PUT")).toEqual([]);
      expect(screen.getByText(words.ai.saveBlockedUnread)).toBeTruthy();
      expect([screen.queryByText(words.ai.saveBlocked), screen.queryByText(words.ai.explainSettings.missing), screen.queryByRole("button", { name: words.ai.remove })]).toEqual([null, null, null]);
      cleanup();
    }
  });

  it("a later read brings in what is saved, and Save then writes that and not the defaults", async () => {
    const answers: Record<string, Answer> = { "/system/ai/configs": throws("The database did not answer."), "/system/ai/configs/openai_compatible": () => ({ ...ollama, ...kept, model: "saved-model" }) };
    await open([], answers);
    fireEvent.click(screen.getByRole("radio", { name: /^OpenAI-compatible/ }));
    await screen.findByDisplayValue(ollama.model);
    answers["/system/ai/configs"] = () => ({ configs: [{ ...ollama, ...kept, model: "saved-model" }] });
    answers["/changes/prompt"] = () => new Promise(() => {}); // The read beside it never lands: Save is ready with the saved values, or not at all.
    fireEvent.click(button(en.ai.consentToggleOff)); // Any change that reads the cards again.
    await screen.findByDisplayValue("saved-model");
    expect(screen.queryByText(en.ai.saveBlockedUnread)).toBeNull();
    fireEvent.click(button(en.ai.save));
    await announced("status", en.ai.savedNotice);
    expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/openai_compatible", { method: "PUT", json: expect.objectContaining({ model: "saved-model" }) });
  });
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

it("uses the saved key only at the saved URL and binds router consent to the model", async () => {
  const router = { ...ollama, baseUrl: "https://router.example.com/v1" };
  const saved = { ...router, ...kept, hasKey: true };
  await open([router], {
    "/system/ai/configs": () => ({ configs: [saved] }),
    "/system/ai/test": () => ({ outcome: "answered", content: "OK", latencyMs: 5 }),
    "/system/ai/configs/openai_compatible": () => ({ ...saved, allowAsk: true })
  });
  const test = await screen.findByRole("button", { name: "Test with saved key" });
  fireEvent.click(test);
  await screen.findByText("OK");
  const sent = vi.mocked(apiRequest).mock.calls.find(([path]) => path === "/system/ai/test")?.[1]?.json;
  expect(sent).toMatchObject({ savedKeyUpdatedAt: SAVED_AT, baseUrl: router.baseUrl });
  expect(sent).not.toHaveProperty("apiKey");
  const approval = screen.getByRole("checkbox", { name: "Allow Ask to use this HTTPS router" }) as HTMLInputElement;
  expect(approval.checked).toBe(false);
  fireEvent.click(approval);
  expect(screen.getByText("Unsaved changes")).toBeTruthy();
  fireEvent.click(button("Save"));
  await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/openai_compatible",
    expect.objectContaining({ json: expect.objectContaining({ allowAsk: true }) })));
  fireEvent.change(screen.getByDisplayValue(router.model), { target: { value: "another" } });
  expect(approval.checked).toBe(false);
  fireEvent.change(screen.getByDisplayValue(router.baseUrl), { target: { value: "https://another.example.com" } });
  expect(screen.queryByRole("button", { name: "Test with saved key" })).toBeNull();
  expect(approval.disabled).toBe(true);
});

it("keeps saved fm serve addresses until an administrator switches to the built-in model", async () => {
  await open([apple]);
  fireEvent.click(screen.getByRole("radio", { name: "Built-in" }));
  expect(screen.queryByDisplayValue(apple.baseUrl)).toBeNull();
  expect(screen.getByText(/Save this connection to check/)).toBeTruthy();
  fireEvent.click(screen.getByRole("radio", { name: "fm serve" }));
  expect(screen.getByDisplayValue(apple.baseUrl)).toBeTruthy();
  fireEvent.click(screen.getByRole("radio", { name: "Built-in" }));
  fireEvent.click(button("Save"));
  await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/apple_fm",
    expect.objectContaining({ json: expect.objectContaining({ baseUrl: "apple-fm://system", model: "system" }) })));
});

it("lets a container replace a restored Mac-only connection with fm serve", async () => {
  const restored = { ...apple, baseUrl: "apple-fm://system" };
  await open([restored], {
    "/system/ai/host": () => ({ runtime: "docker_desktop", dockerDesktopOnMacos: true, aliasResolves: true, evidence: {} })
  });
  expect(screen.queryByRole("radio", { name: "Built-in" })).toBeNull();
  expect(screen.getByText(/The built-in model requires the Mac app/)).toBeTruthy();
  const baseUrl = "http://host.docker.internal:1976/v1";
  fireEvent.change(screen.getByDisplayValue(restored.baseUrl), { target: { value: baseUrl } });
  fireEvent.click(button("Save"));
  await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/apple_fm",
    expect.objectContaining({ json: expect.objectContaining({ baseUrl, model: "system" }) })));
});

it("keeps the saved key and lets an admin withdraw Ask approval after saving a trailing slash", async () => {
  const router = { ...ollama, baseUrl: "https://router.example.com/v1" };
  let saved = { ...router, ...kept, allowAsk: false };
  await open([router], {
    "/system/ai/configs": () => ({ configs: [saved] }),
    "/system/ai/configs/openai_compatible": () => {
      saved = { ...saved, allowAsk: true, hasKey: true, updatedAt: "2026-12-28T12:00:00Z" };
      return saved;
    },
    "/system/ai/test": () => ({ outcome: "answered", content: "Part", finishReason: "length", latencyMs: 5 }),
    "/system/ai/models": () => ({ models: [], latencyMs: 5 })
  });
  fireEvent.change(screen.getByDisplayValue(router.baseUrl), { target: { value: router.baseUrl + "/" } });
  fireEvent.change(document.querySelector('input[type="password"]')!, { target: { value: "new-key" } });
  const approval = screen.getByRole("checkbox", { name: "Allow Ask to use this HTTPS router" }) as HTMLInputElement;
  fireEvent.click(approval);
  fireEvent.click(button("Save"));
  const test = await screen.findByRole("button", { name: "Test with saved key" });
  await waitFor(() => expect(approval.disabled).toBe(false));
  expect(approval.checked).toBe(true);
  fireEvent.click(test);
  await screen.findByText("Reply limit reached");
  fireEvent.click(button("Load models"));
  for (const path of ["/system/ai/test", "/system/ai/models"]) {
    expect(apiRequest).toHaveBeenCalledWith(path, expect.objectContaining({
      json: expect.objectContaining({ savedKeyUpdatedAt: saved.updatedAt })
    }));
  }
  fireEvent.click(approval);
  expect(approval.checked).toBe(false);
  expect(screen.getByText("Unsaved changes")).toBeTruthy();
});
