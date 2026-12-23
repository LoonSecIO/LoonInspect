// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AISettingsPage } from "./AISettingsPage";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
vi.mock("@/features/settings/flagStore", () => ({ useFeatureFlagStore: () => true }));
vi.mock("./AIActivityEntry", () => ({ AIActivityEntry: () => null }));
vi.mock("./ExplainSettingsCard", () => ({ ExplainSettingsCard: () => null }));
afterEach(() => { cleanup(); vi.clearAllMocks(); localStorage.removeItem("locale"); });

const apple = { provider: "apple_fm", baseUrl: "http://127.0.0.1:1976/v1", model: "system", key: "none" };
const compatible = { provider: "openai_compatible", baseUrl: "http://127.0.0.1:11434/v1", model: "initial", key: "optional" };
const anthropic = { provider: "anthropic", baseUrl: "https://api.anthropic.com", model: "claude-fable-5-2", key: "required" };
const summary = { enabled: false, provider: "apple_fm", intervalSeconds: 2, preprompt: "" };

const modelList = (ids: string[]) => ({ models: ids.map(id => ({ id })), latencyMs: 10, error: null });
function setup(list = async () => modelList(["other-model"]), entries = [apple, compatible], address = "/settings/ai") {
  const configs: unknown[] = [];
  const reads: Record<string, unknown> = {
    "/system/data-sharing": { aiInference: true },
    "/system/ai/host": { runtime: "mac_app", hostOs: "macos", appleSilicon: true, evidence: {} },
    "/system/ai/providers": { entries: entries.map(e => ({ ...e, models: [e.model], usesHostReach: false })), reasoningEfforts: [] },
    "/system/ai/configs": { configs }, "/inventory-summaries/settings": summary
  };
  vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
    if (path === "/system/ai/configs/apple_fm" && opts?.method === "PUT") {
      const card = { ...apple, hostReach: "custom", hasKey: false, reasoningEffort: null };
      configs.push(card);
      return card;
    }
    if (path === "/inventory-summaries/settings" && opts?.method === "PUT") return opts.json;
    if (path === "/system/ai/models") return list();
    return reads[path];
  });
  render(<MemoryRouter initialEntries={[address]}><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
}

it("takes an unsaved Apple inventory provider through endpoint setup and then enables summaries", async () => {
  setup();
  await screen.findByDisplayValue(apple.baseUrl);
  fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
  fireEvent.click(screen.getByLabelText("Enable inventory summaries"));
  const save = screen.getByRole("button", { name: "Save inventory settings" }) as HTMLButtonElement;
  expect(save.disabled).toBe(true);
  fireEvent.click(screen.getByRole("link", { name: /configure.*endpoint/i }));
  await screen.findByDisplayValue(apple.baseUrl);
  fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
  await waitFor(() => expect(save.disabled).toBe(false));
  fireEvent.click(save);
  expect(await screen.findByText("Inventory summary settings saved.")).toBeTruthy();
  expect(apiRequest).toHaveBeenCalledWith("/inventory-summaries/settings", { method: "PUT", json: { ...summary, enabled: true } });
});

it("lets the operator pick a returned model alongside the editable model field", async () => {
  setup();
  await screen.findByDisplayValue(apple.baseUrl);
  fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
  fireEvent.click(screen.getByRole("button", { name: "Load models" }));
  const choices = await screen.findByRole("combobox", { name: "Models from this endpoint" });
  expect((screen.getByLabelText("Model", { exact: true }) as HTMLInputElement).value).toBe("initial");
  fireEvent.change(choices, { target: { value: "other-model" } });
  expect((screen.getByLabelText("Model", { exact: true }) as HTMLInputElement).value).toBe("other-model");
  fireEvent.change(screen.getByDisplayValue(compatible.baseUrl), { target: { value: "https://different.example/v1" } });
  expect(screen.queryByRole("combobox", { name: "Models from this endpoint" })).toBeNull();
});

it("keeps an empty listing editable and discards a late reply from the previous endpoint", async () => {
  let resolve!: (reply: ReturnType<typeof modelList>) => void;
  const pending = new Promise<ReturnType<typeof modelList>>(done => { resolve = done; });
  const list = vi.fn().mockReturnValueOnce(pending).mockResolvedValueOnce(modelList([]));
  setup(list);
  await screen.findByDisplayValue(apple.baseUrl);
  fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
  fireEvent.click(screen.getByRole("button", { name: "Load models" }));
  fireEvent.change(screen.getByDisplayValue(compatible.baseUrl), { target: { value: "https://second.example/v1" } });
  fireEvent.click(screen.getByRole("button", { name: "Load models" }));
  await screen.findByText(/The endpoint returned no models/);
  await act(async () => { resolve(modelList(["previous-model"])); await pending; });
  expect(screen.queryByText("previous-model")).toBeNull();
  fireEvent.change(screen.getByLabelText("Model", { exact: true }), { target: { value: "manual-id" } });
  expect(screen.getByDisplayValue("manual-id")).toBeTruthy();
});

it("says on the Anthropic card, and on no other, that Fable 5.1 and 5.2 need 30-day retention", async () => {
  const card = (name: RegExp) => screen.getByRole("radio", { name }).closest("label") as HTMLElement;
  const readCards = async (note: RegExp) => {
    await screen.findByDisplayValue(apple.baseUrl);
    expect(within(card(/^Anthropic/)).getByText(note)).toBeTruthy();
    expect(within(card(/^OpenAI-/)).queryByText(note)).toBeNull();
    expect(within(card(/^Apple Foundation Models/)).queryByText(note)).toBeNull();
  };
  setup(undefined, [apple, compatible, anthropic]);
  await readCards(/^Claude Fable 5\.1 and 5\.2 need Anthropic's 30-day data retention\./);
  cleanup();
  localStorage.setItem("locale", "de");
  setup(undefined, [apple, compatible, anthropic]);
  await readCards(/^Claude Fable 5\.1 und 5\.2 setzen die 30-tägige Datenaufbewahrung von Anthropic voraus\./);
});

it("says in the test box what a full context window means, in English and German", async () => {
  // Anthropic's model_context_window_exceeded stop, as the server reports it: nothing kept.
  const fullWindow = {
    provider: "anthropic", wire: "anthropic_messages", destination: "https://api.anthropic.com", model: "claude-fable-5-2",
    outcome: "context_window_exceeded", content: "", reasoning: null, finishReason: "model_context_window_exceeded",
    completionTokens: 900, latencyMs: 40, error: null
  };
  const send = async (button: string, label: string, help: RegExp) => {
    const reads = vi.mocked(apiRequest).getMockImplementation()!;
    vi.mocked(apiRequest).mockImplementation(async (path, opts) =>
      path === "/system/ai/test" && opts?.method === "POST" ? fullWindow : reads(path, opts));
    await screen.findByDisplayValue(apple.baseUrl);
    fireEvent.click(screen.getByRole("radio", { name: /^Anthropic/ }));
    await screen.findByDisplayValue(anthropic.baseUrl);
    fireEvent.click(screen.getByRole("button", { name: button }));
    expect(await screen.findByText(label)).toBeTruthy();
    expect(screen.getByText(help)).toBeTruthy();
  };
  setup(undefined, [apple, compatible, anthropic]);
  await send("Send", "Context window exceeded", /^The request and the reply filled the model's context window before it finished/);
  cleanup();
  localStorage.setItem("locale", "de");
  setup(undefined, [apple, compatible, anthropic]);
  await send("Senden", "Kontextfenster überschritten", /^Anfrage und Antwort haben das Kontextfenster des Modells gefüllt/);
});

it.each([["en", en], ["de", de]] as const)("names its parts at the top, and a link that names one opens on it, in %s (#1248)", async (locale, words) => {
  localStorage.setItem("locale", locale);
  setup(undefined, undefined, "/settings/ai#inventory-summaries");
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: words.ai.inventorySummary.title }));
  await screen.findByDisplayValue(apple.baseUrl);
  const links = within(screen.getByRole("navigation", { name: words.ai.onThisPage })).getAllByRole("link");
  expect(links.map(link => link.textContent)).toEqual([words.ai.inventorySummary.title, words.ai.explainSettings.title, words.ai.providersHeading]);
  // Each link's part is on the page, except the Explain card, which these tests stand in for.
  expect(links.map(link => document.getElementById(link.getAttribute("href")!.slice(1))?.textContent))
    .toEqual([words.ai.inventorySummary.title, undefined, words.ai.providersHeading]);
});

it.each([["en", /Device summaries set to Automatic are the exception/], ["de", /Gerätezusammenfassungen mit der Auswahl „Automatisch“/]] as const)(
  "names the Automatic exception beside the Apple requirements only where that choice is offered, in %s (#1248)", async (locale, exception) => {
    localStorage.setItem("locale", locale);
    for (const eligibleServices of [["apple_fm"], ["apple_fm", "openai_compatible"]]) {
      setup();
      const reads = vi.mocked(apiRequest).getMockImplementation()!;
      vi.mocked(apiRequest).mockImplementation(async (path, opts) =>
        path === "/inventory-summaries/settings" ? { ...summary, automatic: false, eligibleServices, automaticBlockedBy: null } : reads(path, opts));
      await screen.findByDisplayValue(apple.baseUrl);
      const offered = eligibleServices.length > 1;
      await waitFor(() => expect(screen.queryAllByRole("option", { name: locale === "de" ? "Automatisch" : "Automatic" }).length > 0).toBe(offered));
      await waitFor(() => expect(screen.queryByText(exception) !== null).toBe(offered));
      cleanup();
    }
  });
