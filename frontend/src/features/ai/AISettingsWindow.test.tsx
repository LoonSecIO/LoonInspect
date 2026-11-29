// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AISettingsPage } from "./AISettingsPage";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
vi.mock("@/features/settings/flagStore", () => ({ useFeatureFlagStore: () => true }));
vi.mock("./AIActivityEntry", () => ({ AIActivityEntry: () => null }));
vi.mock("./ExplainSettingsCard", () => ({ ExplainSettingsCard: () => null }));
vi.mock("./InventorySummaries", () => ({ InventorySummarySettings: () => null }));

it("saves the verified limit for the displayed pair and clears it when either identity changes", async () => {
  const pair = { baseUrl: "https://model.example/v1", model: "fixture" };
  const card = { ...pair, provider: "openai_compatible", hostReach: null, hasKey: false, reasoningEffort: null,
    verifiedWindow: { ...pair, tokens: 4096 } };
  const entry = { ...card, models: [], key: "optional", usesHostReach: false };
  const reads: Record<string, unknown> = {
    "/system/data-sharing": { aiInference: true }, "/system/ai/host": { evidence: {} },
    "/system/ai/providers": { entries: [entry], reaches: [], reasoningEfforts: [] },
    "/system/ai/configs": { configs: [card] }
  };
  vi.mocked(apiRequest).mockImplementation(async (path, opts) => opts?.method === "PUT" ? card : reads[path]);
  render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
  const limit = await screen.findByDisplayValue("4096") as HTMLInputElement;
  fireEvent.change(screen.getByDisplayValue(pair.model), { target: { value: "second" } });
  expect(limit.value).toBe("");
  fireEvent.change(limit, { target: { value: "8192" } });
  fireEvent.change(screen.getByDisplayValue(pair.baseUrl), { target: { value: "https://second.example/v1" } });
  expect(limit.value).toBe("");
  fireEvent.change(limit, { target: { value: "8192" } });
  fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
  await waitFor(() => expect(apiRequest).toHaveBeenCalledWith("/system/ai/configs/openai_compatible", {
    method: "PUT", json: expect.objectContaining({ verifiedWindow: { baseUrl: "https://second.example/v1", model: "second", tokens: 8192 } })
  }));
});
