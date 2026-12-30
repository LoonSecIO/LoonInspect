// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AISettingsPage } from "./AISettingsPage";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
vi.mock("@/features/settings/flagStore", () => ({ useFeatureFlagStore: () => true }));
vi.mock("./AIActivityEntry", () => ({ AIActivityEntry: () => null }));
vi.mock("./ExplainSettingsCard", () => ({ ExplainSettingsCard: () => null }));
vi.mock("./InventorySummaries", () => ({ InventorySummarySettings: () => null }));

afterEach(cleanup);

it.each(["docker_desktop", "custom"])("checks the saved %s reach before reusing a verified limit", async (hostReach) => {
  const pair = { baseUrl: "http://host.docker.internal:11434/v1", model: "fixture" };
  const card = { ...pair, provider: "openai_compatible", hostReach, hasKey: false, reasoningEffort: null,
    verifiedWindow: { ...pair, hostReach, tokens: 4096 } };
  const entry = { ...card, models: [], key: "optional", usesHostReach: true };
  const reads: Record<string, unknown> = {
    "/system/data-sharing": { aiInference: true }, "/system/ai/host": { evidence: {} },
    "/system/ai/providers": { entries: [entry], reaches: [], reasoningEfforts: [] },
    "/system/ai/configs": { configs: [card] }
  };
  vi.mocked(apiRequest).mockImplementation(async (path, opts) => opts?.method === "PUT" ? card : reads[path]);
  render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
  await screen.findByDisplayValue(pair.model);
  const limit = screen.getByRole("spinbutton") as HTMLInputElement;
  if (hostReach === "custom") {
    expect(limit.value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/openai_compatible", {
      method: "PUT", json: expect.objectContaining({ ...pair, hostReach: "docker_desktop", verifiedWindow: null })
    }));
    return;
  }
  expect(limit.value).toBe("4096");
  fireEvent.change(screen.getByDisplayValue(pair.model), { target: { value: "second" } });
  expect(limit.value).toBe("");
  fireEvent.change(limit, { target: { value: "8192" } });
  fireEvent.change(screen.getByDisplayValue(pair.baseUrl), { target: { value: "https://second.example/v1" } });
  expect(limit.value).toBe("");
  fireEvent.change(limit, { target: { value: "8192" } });
  fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
  await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/openai_compatible", {
    method: "PUT", json: expect.objectContaining({ verifiedWindow: { baseUrl: "https://second.example/v1", model: "second", hostReach, tokens: 8192 } })
  }));
});

it("explains the lowest Claude effort and offers a usable next step after a thinking stop", async () => {
  const card = { provider: "anthropic", model: "claude-fable-5-2", baseUrl: "https://api.anthropic.com",
    hostReach: "custom", hasKey: true, reasoningEffort: "minimal" };
  const entry = { ...card, wire: "anthropic_messages", models: [card.model], key: "required", usesHostReach: false };
  const reads: Record<string, unknown> = {
    "/system/data-sharing": { aiInference: true }, "/system/ai/host": { evidence: {} },
    "/system/ai/providers": { entries: [entry], reaches: [], reasoningEfforts: ["minimal", "low"] },
    "/system/ai/configs": { configs: [card] },
    "/system/ai/test": { ...card, wire: entry.wire, outcome: "budget_exhausted_thinking", latencyMs: 10 }
  };
  vi.mocked(apiRequest).mockImplementation(async (path) => reads[path]);
  render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
  await screen.findByText(/none and minimal both request low/);
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await screen.findByText(/Ask a narrower question/);
  expect(screen.queryByText(/Set reasoning effort to none/)).toBeNull();
  expect(apiRequest).toHaveBeenCalledWith("/system/ai/test", {
    method: "POST", json: expect.objectContaining({ provider: "anthropic", reasoningEffort: "minimal" })
  });
});

it.each([[[], "claude-sonnet-5-6"], [["claude-fable-5-2"], "claude-fable-5-2"]])(
  "opens the Anthropic card on the default model only while nothing is saved (saved: %s), and can save Fable 5.2 (#1204)", async (saved, opensOn) => {
    const card = { provider: "anthropic", baseUrl: "https://api.anthropic.com", hostReach: "custom", hasKey: true, reasoningEffort: null };
    const entry = { ...card, model: "claude-sonnet-5-6", wire: "anthropic_messages", models: ["claude-fable-5-2", "claude-sonnet-5-6"], key: "required", usesHostReach: false };
    const reads: Record<string, unknown> = {
      "/system/data-sharing": { aiInference: true }, "/system/ai/host": { evidence: {} },
      "/system/ai/providers": { entries: [entry], reaches: [], reasoningEfforts: ["low"] },
      "/system/ai/configs": { configs: saved.map(model => ({ ...card, model })) }
    };
    vi.mocked(apiRequest).mockImplementation(async (path) => reads[path]);
    render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
    fireEvent.click(await screen.findByRole("radio", { name: /^Anthropic/ }));
    await screen.findByDisplayValue(card.baseUrl);
    const model = screen.getByLabelText("Model", { exact: true }) as HTMLInputElement;
    expect(model.value).toBe(opensOn);
    // "Endpoint default": no effort is named, so the model works at its own.
    expect((screen.getByLabelText(/^Reasoning effort/) as HTMLSelectElement).value).toBe("");
    fireEvent.change(model, { target: { value: "claude-fable-5-2" } });
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/anthropic", {
      method: "PUT", json: expect.objectContaining({ model: "claude-fable-5-2", reasoningEffort: null })
    }));
  });

async function openCompatible(locale = "en", errorKind?: string, message = "Network error") {
  localStorage.setItem("locale", locale);
  const card = { provider: "openai_compatible", baseUrl: "http://localhost:11434/v1", model: "stored-model",
    hostReach: "custom", hasKey: true, reasoningEffort: null, updatedAt: "2026-12-20T00:00:00Z", updatedBy: "Operator" };
  const entry = { ...card, key: "optional", models: [], usesHostReach: true };
  const reads: Record<string, unknown> = {
    "/system/data-sharing": { aiInference: true }, "/system/ai/host": { evidence: {} },
    "/system/ai/providers": { entries: [entry], reaches: [], reasoningEfforts: [] },
    "/system/ai/configs": { configs: [card] },
    "/system/ai/test": { ...card, wire: "openai_chat", latencyMs: 10, outcome: errorKind ? "error" : "answered",
      content: errorKind ? "" : "Test reply", error: errorKind ? { status: null, kind: errorKind, message } : null }
  };
  vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
    if (opts?.method === "PUT") {
      const saved = { ...card, model: "draft-model" };
      reads["/system/ai/configs"] = { configs: [saved] };
      return saved;
    }
    return reads[path];
  });
  render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
  return screen.findByDisplayValue(card.model);
}

afterEach(() => localStorage.removeItem("locale"));

const tls = "TLS certificate verification failed. Check the endpoint certificate, hostname and trust chain.";
const noSlot = "no AI request slot became available in time";
it.each([
  ["en", "timeout", noSlot, "The request timed out."],
  ["de", "timeout", noSlot, "Die Zeit für die Anfrage ist abgelaufen."],
  ["en", "unreachable", tls, "The request failed."],
  ["de", "unreachable", tls, "Die Anfrage ist fehlgeschlagen."],
  ["en", "timeout", "no complete reply within 30 s", "The request timed out."]
] as const)("explains %s %s failures without losing the diagnosis (%s)", async (locale, kind, detail, message) => {
  await openCompatible(locale, kind, detail);
  fireEvent.click(screen.getByRole("button", { name: locale === "de" ? "Mit gespeichertem Schlüssel testen" : "Test with saved key" }));
  const line = await screen.findByText(text => text.startsWith(message));
  expect(line.textContent?.toLowerCase()).toContain(detail.toLowerCase());
  expect(screen.queryByText(/^(timeout|unreachable):/)).toBeNull();
});

it.each(["label", "kind", "limit"])("keeps the unsaved %s badge without claiming Send used that edit", async field => {
  await openCompatible();
  if (field === "label") fireEvent.change(screen.getByPlaceholderText("Automatic label"), { target: { value: "Office" } });
  if (field === "kind") fireEvent.change(screen.getByRole("option", { name: "Ollama" }).closest("select")!, { target: { value: "ollama" } });
  if (field === "limit") fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "4096" } });
  expect(screen.getByText("Unsaved changes")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Test with saved key" }));
  await screen.findByText("Test reply");
  expect(screen.queryByText(/unsaved when you sent/)).toBeNull();
  expect(screen.getByText("Unsaved changes")).toBeTruthy();
});

it.each(["en", "de"])("links blocked actions to the missing input in %s", async locale => {
  const model = await openCompatible(locale);
  const de = locale === "de";
  const preview = de ? "Auswahl prüfen" : "Preview model selection";
  function reason(name: string) {
    const button = screen.getByRole("button", { name }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    return document.getElementById(button.getAttribute("aria-describedby")!)?.textContent;
  }
  fireEvent.change(screen.getByDisplayValue(de ? "Festes Modell" : "Pinned model"), { target: { value: "loaded" } });
  expect(reason(de ? "Senden" : "Send")).toContain(preview);
  fireEvent.change(model, { target: { value: "  " } });
  expect(reason(preview)).toContain(de ? "ein Modell" : "Enter a model");
  fireEvent.change(screen.getByDisplayValue("http://localhost:11434/v1"), { target: { value: "" } });
  expect(reason(de ? "Modelle laden" : "Load models")).toContain(de ? "Basis-URL" : "base URL");
  expect(reason(preview)).toContain(de ? "Basis-URL" : "base URL");
  for (const value of ["0", "-1", "1.5", "2147483648"]) {
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value } });
    expect(reason(de ? "Speichern" : "Save")).toContain(de ? "ganze Zahl" : "whole number");
  }
});

it.each([
  ["en", "Saved", "Unsaved changes", "Test with saved key", "Save", /unsaved when you sent/],
  ["de", "Gespeichert", "Ungespeicherte Änderungen", "Mit gespeichertem Schlüssel testen", "Speichern", /Beim Senden dieses Tests/]
] as const)("separates the saved row from what was tested in %s", async (locale, saved, draft, send, save, warning) => {
  const model = await openCompatible(locale);
  const change = (value: string) => fireEvent.change(model, { target: { value } });
  expect(screen.getByText(saved)).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "test prompt" } });
  expect(screen.queryByText(draft)).toBeNull();
  change("draft-model");
  expect(screen.getByText(draft)).toBeTruthy();
  expect(screen.queryByText(/Operator/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: send }));
  change("stored-model");
  await screen.findByText("Test reply");
  expect(screen.getByText(warning)).toBeTruthy();
  expect(screen.getByText(saved)).toBeTruthy();
  expect(screen.queryByText(draft)).toBeNull();
  change("draft-model");
  fireEvent.click(screen.getByRole("button", { name: save }));
  await screen.findByText(saved);
  expect(screen.queryByText(draft)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: send }));
  await screen.findByText("Test reply");
  expect(screen.queryByText(warning)).toBeNull();
});

it("treats an entered key, a verified limit and loaded model preferences as edits", async () => {
  await openCompatible();
  for (const [control, value] of [
    [document.querySelector('input[type="password"]')!, "fixture"],
    [screen.getByRole("spinbutton"), "8192"],
    [screen.getByDisplayValue("Pinned model"), "loaded"]
  ] as const) {
    fireEvent.change(control, { target: { value } });
    expect(screen.getByText("Unsaved changes")).toBeTruthy();
    fireEvent.change(control, { target: { value: value === "loaded" ? "pinned" : "" } });
    expect(screen.queryByText("Unsaved changes")).toBeNull();
  }
});
