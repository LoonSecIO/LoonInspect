// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AISettingsPage } from "./AISettingsPage";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useAuthStore: () => 7, useHasPermission: () => true }));
vi.mock("@/features/settings/flagStore", () => ({ useFeatureFlagStore: () => true }));
vi.mock("./AIActivityEntry", () => ({ AIActivityEntry: () => null }));
vi.mock("./ExplainSettingsCard", () => ({ ExplainSettingsCard: () => null }));
vi.mock("./InventorySummaries", () => ({ InventorySummarySettings: () => null }));
afterEach(() => { cleanup(); vi.clearAllMocks(); localStorage.removeItem("locale"); });

const original = "2026-12-19T06:00:00.123456Z";
const newer = "2026-12-19T07:00:00.123456Z";
const path = "/system/ai/configs/openai_compatible";

function page(locale: string, existing = true) {
  localStorage.setItem("locale", locale);
  const entry = {
    provider: "openai_compatible", baseUrl: "http://127.0.0.1:11434/v1", model: "first",
    key: "optional", usesHostReach: false, models: ["first"], reasoningEfforts: []
  };
  const card = { ...entry, hostReach: "custom", hasKey: false, reasoningEffort: null, updatedAt: original, updatedBy: "first admin" };
  const later = { ...card, model: "newer", updatedAt: newer, updatedBy: "second admin" };
  let configs = existing ? [card] : [];
  const writes: unknown[] = [];
  vi.mocked(apiRequest).mockImplementation(async (url, options) => {
    if (url === "/system/data-sharing") return { aiInference: true };
    if (url === "/system/ai/host") return { runtime: "container", aliasResolves: true, dockerDesktopOnMacos: false, evidence: {} };
    if (url === "/system/ai/providers") return { entries: [entry], reaches: [], reasoningEfforts: [] };
    if (url === "/system/ai/configs") return { configs };
    if (url.startsWith(path)) {
      writes.push(options?.method === "DELETE" ? options.headers : options?.json);
      if (writes.length === 1 && existing) {
        configs = [later];
        throw new ApiError(409, null, { detail: { code: "card_changed", updatedAt: newer, updatedBy: later.updatedBy } });
      }
      configs = [later];
      return later;
    }
    return null;
  });
  render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
  return writes;
}

describe("the revision of the AI card that filled the editor", () => {
  it.each(["en", "de"])("keeps the draft until the operator chooses to reload (%s)", async locale => {
    const writes = page(locale);
    const input = await screen.findByDisplayValue("first");
    fireEvent.change(input, { target: { value: "mine" } });
    const save = () => fireEvent.click(screen.getByRole("button", { name: locale === "de" ? "Speichern" : "Save" }));
    save();
    const warning = await screen.findByText(/second admin/);
    expect(warning.closest('[role="alert"]')).toBeTruthy();
    expect(warning.textContent).toContain(new Date(newer).toLocaleString(locale));
    expect(writes[0]).toMatchObject({ model: "mine", expectedUpdatedAt: original });
    expect(screen.getByDisplayValue("mine")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: locale === "de" ? /Karte neu laden/ : /Reload card/ }));
    expect(await screen.findByDisplayValue("newer")).toBeTruthy();
    save();
    await waitFor(() => expect(writes[1]).toMatchObject({ expectedUpdatedAt: newer }));
  });

  it("guards Remove with the same precision and preserves a refused draft", async () => {
    const writes = page("en");
    fireEvent.change(await screen.findByDisplayValue("first"), { target: { value: "mine" } });
    for (let i = 0; i < 2; i++) fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(await screen.findByText(/second admin/)).toBeTruthy();
    expect(writes).toEqual([{ "X-Expected-Updated-At": original }]);
    expect(screen.getByDisplayValue("mine")).toBeTruthy();
  });

  it("explicitly asks for a first save only if no card exists", async () => {
    const writes = page("en", false);
    await screen.findByDisplayValue("first");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ expectedUpdatedAt: null }));
  });
});
