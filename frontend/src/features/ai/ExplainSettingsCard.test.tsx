// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ExplainSettingsCard } from "./ExplainSettingsCard";
import type { SavedConfig } from "./api";

vi.mock("@/config/api", () => ({ apiRequest: vi.fn(), setUnauthorizedHandler: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); localStorage.removeItem("locale"); });
const config: SavedConfig = {
  provider: "anthropic", baseUrl: "https://model.example", model: "test-model", hasKey: true,
  hostReach: null, reasoningEffort: null, updatedAt: null, updatedBy: null
};
const settings = {
  enabled: false, provider: null, sources: ["inventory"],
  disclosure: { inventory: ["os_build"], change_log: ["changed_field"], definitions: [] }
};

it("opens off, discloses fields and destination as selections change, and saves the choices", async () => {
  vi.mocked(apiRequest).mockResolvedValueOnce(settings).mockResolvedValueOnce({
    enabled: true, provider: "anthropic", sources: ["change_log"]
  });
  const openConnection = vi.fn();
  render(<LocaleProvider><ExplainSettingsCard saved={{ anthropic: config }} canWrite openConnection={openConnection} /></LocaleProvider>);
  const toggle = await screen.findByRole("checkbox", { name: "Enable Explain this" });
  expect((toggle as HTMLInputElement).checked).toBe(false);
  expect(screen.getByText("os_build")).toBeDefined();
  expect(screen.queryByText("changed_field")).toBeNull();
  fireEvent.click(toggle);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "anthropic" } });
  expect(screen.getByText("Destination: https://model.example")).toBeDefined();
  expect(screen.getByText("Pinned model: test-model")).toBeDefined();
  fireEvent.click(screen.getByRole("link", { name: "Configure this connection under Endpoint" }));
  expect(openConnection).toHaveBeenCalledWith("anthropic");
  fireEvent.click(screen.getByLabelText("Inventory"));
  expect(screen.queryByText("os_build")).toBeNull();
  expect(screen.getByText("No model fields are registered for the selected sources.")).toBeDefined();
  fireEvent.click(screen.getByLabelText("Change log"));
  expect(screen.getByText("changed_field")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Save Explain settings" }));
  await waitFor(() => expect(screen.getByRole("status").textContent).toMatch(/^Explain settings saved\. \d+:\d\d:\d\d/));
  expect(apiRequest).toHaveBeenLastCalledWith("/explain/settings", {
    method: "PUT", json: { enabled: true, provider: "anthropic", sources: ["change_log"] }
  });
});

it("keeps disclosure visible to read-only administrators", async () => {
  vi.mocked(apiRequest).mockResolvedValue(settings);
  render(<LocaleProvider><ExplainSettingsCard saved={{}} canWrite={false} openConnection={vi.fn()} /></LocaleProvider>);
  const field = await screen.findByText("os_build");
  expect(screen.getByText(/system:write permission/)).toBeTruthy();
  expect(field.closest("details")?.open).toBe(false);
  fireEvent.click(screen.getByText("Fields eligible to be sent (1)"));
  expect(field.closest("details")?.open).toBe(true);
  expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByLabelText("Inventory") as HTMLInputElement).closest("fieldset")?.parentElement?.closest("fieldset")?.disabled).toBe(true);
});

it("shows the saved Ollama selection policy instead of presenting a pinned model as the destination", async () => {
  vi.mocked(apiRequest).mockResolvedValue({ ...settings, provider: "openai_compatible" });
  const ollama: SavedConfig = { ...config, provider: "openai_compatible", model: "unused-pin",
    ollamaPolicy: { preferences: ["preferred"], fallback: "backup" } };
  render(<LocaleProvider><ExplainSettingsCard saved={{ openai_compatible: ollama }} canWrite openConnection={vi.fn()} /></LocaleProvider>);
  expect(await screen.findByText("Prefer a loaded Ollama model")).toBeDefined();
  expect(screen.getByText("Model preference order: preferred")).toBeDefined();
  expect(screen.getByText("Fallback model: backup")).toBeDefined();
  expect(screen.queryByText(/unused-pin/)).toBeNull();
});

it.each([
  { enabled: false, provider: null, sources: ["inventory"] },
  { ...settings, disclosure: { inventory: ["os_build"] } },
  { ...settings, disclosure: { ...settings.disclosure, inventory: [42] } }
])("keeps the editor closed when the server cannot supply a complete disclosure", async (response) => {
  vi.mocked(apiRequest).mockResolvedValue(response);
  render(<LocaleProvider><ExplainSettingsCard saved={{}} canWrite openConnection={vi.fn()} /></LocaleProvider>);
  expect((await screen.findByRole("alert")).textContent).toBe("Could not load Explain settings. Reload this page to retry.");
  expect(screen.queryByRole("button")).toBeNull();
});

it("explains the disabled Explain card in German", async () => {
  localStorage.setItem("locale", "de");
  vi.mocked(apiRequest).mockResolvedValue(settings);
  render(<LocaleProvider><ExplainSettingsCard saved={{}} canWrite={false} openConnection={vi.fn()} /></LocaleProvider>);
  await screen.findByText(/Zum Bearbeiten benötigen Sie die Berechtigung system:write/);
  expect(document.querySelector("fieldset:disabled")).toBeTruthy();
});
