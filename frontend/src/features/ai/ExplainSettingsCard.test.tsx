// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ExplainSettingsCard } from "./ExplainSettingsCard";
import type { SavedConfig } from "./api";

vi.mock("@/config/api", () => ({ apiRequest: vi.fn(), setUnauthorizedHandler: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });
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
  render(<LocaleProvider><ExplainSettingsCard saved={{ anthropic: config }} canWrite /></LocaleProvider>);
  const toggle = await screen.findByRole("checkbox", { name: "Enable Explain this" });
  expect((toggle as HTMLInputElement).checked).toBe(false);
  expect(screen.getByText("os_build")).toBeDefined();
  expect(screen.queryByText("changed_field")).toBeNull();
  fireEvent.click(toggle);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "anthropic" } });
  expect(screen.getByText(/https:\/\/model.example · test-model/)).toBeDefined();
  fireEvent.click(screen.getByLabelText("Inventory"));
  expect(screen.queryByText("os_build")).toBeNull();
  expect(screen.getByText("No model fields are registered for the selected sources.")).toBeDefined();
  fireEvent.click(screen.getByLabelText("Change log"));
  expect(screen.getByText("changed_field")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Save Explain settings" }));
  await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Explain settings saved."));
  expect(apiRequest).toHaveBeenLastCalledWith("/explain/settings", {
    method: "PUT", json: { enabled: true, provider: "anthropic", sources: ["change_log"] }
  });
});

it("keeps disclosure visible to read-only administrators", async () => {
  vi.mocked(apiRequest).mockResolvedValue(settings);
  render(<LocaleProvider><ExplainSettingsCard saved={{}} canWrite={false} /></LocaleProvider>);
  expect(await screen.findByText("os_build")).toBeDefined();
  expect(screen.getByRole("button").closest("fieldset")?.disabled).toBe(true);
});

it.each([
  { enabled: false, provider: null, sources: ["inventory"] },
  { ...settings, disclosure: { inventory: ["os_build"] } },
  { ...settings, disclosure: { ...settings.disclosure, inventory: [42] } }
])("keeps the editor closed when the server cannot supply a complete disclosure", async (response) => {
  vi.mocked(apiRequest).mockResolvedValue(response);
  render(<LocaleProvider><ExplainSettingsCard saved={{}} canWrite /></LocaleProvider>);
  expect((await screen.findByRole("status")).textContent).toBe("Could not load Explain settings. Reload this page to retry.");
  expect(screen.queryByRole("button")).toBeNull();
});
