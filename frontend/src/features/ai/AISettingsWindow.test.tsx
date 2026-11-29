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
