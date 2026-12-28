// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { en } from "@/i18n/en";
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
const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const press = (name: string | RegExp) => {
  act(() => button(name).focus());
  fireEvent.click(button(name));
};

function page(locale: string, { existing = true, apple = false, providersReady }: {
  existing?: boolean;
  apple?: boolean;
  providersReady?: Promise<void>;
} = {}) {
  localStorage.setItem("locale", locale);
  const entry = {
    provider: "openai_compatible", baseUrl: "http://127.0.0.1:11434/v1", model: "first",
    key: "optional", usesHostReach: false, models: ["first"], reasoningEfforts: []
  };
  const appleEntry = {
    ...entry, provider: "apple_fm", baseUrl: "http://127.0.0.1:1976/v1", model: "system", models: ["system"], key: "none"
  };
  const card = { ...(apple ? appleEntry : entry), hostReach: "custom", hasKey: false, reasoningEffort: null, updatedAt: original, updatedBy: "first admin" };
  const later = { ...card, model: apple ? "system" : "newer", updatedAt: newer, updatedBy: "second admin" };
  const server = {
    configs: existing ? [card] : [],
    beforeRead: vi.fn<() => Promise<void>>(),
    saveElsewhere() { this.configs = [later]; }
  };
  const writes: unknown[] = [];
  vi.mocked(apiRequest).mockImplementation(async (url, options) => {
    if (url === "/system/data-sharing") return { aiInference: !options?.method };
    if (url === "/system/ai/host") return { runtime: "container", aliasResolves: true, dockerDesktopOnMacos: false, evidence: {} };
    if (url === "/system/ai/providers") {
      await providersReady;
      return { entries: [appleEntry, entry], reaches: [], reasoningEfforts: [] };
    }
    if (url === "/system/ai/configs") {
      await server.beforeRead();
      return { configs: server.configs };
    }
    if (url === `/system/ai/configs/${card.provider}`) {
      writes.push(options?.method === "DELETE" ? options.headers : options?.json);
      if (options?.method === "DELETE" && !server.configs.length) throw new ApiError(404, "Already removed");
      if (writes.length === 1 && existing) {
        server.saveElsewhere();
        throw new ApiError(409, null, { detail: { code: "card_changed", updatedAt: newer, updatedBy: later.updatedBy } });
      }
      server.saveElsewhere();
      return later;
    }
    return null;
  });
  render(<MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>);
  return { server, writes };
}

describe("the revision of the AI card that filled the editor", () => {
  it.each(["en", "de"])("keeps the draft until the operator chooses to reload (%s)", async locale => {
    const { writes } = page(locale);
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
    const { writes } = page("en");
    fireEvent.change(await screen.findByDisplayValue("first"), { target: { value: "mine" } });
    for (let i = 0; i < 2; i++) fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(await screen.findByText(/second admin/)).toBeTruthy();
    expect(writes).toEqual([{ "X-Expected-Updated-At": original }]);
    expect(screen.getByDisplayValue("mine")).toBeTruthy();
  });

  it("explicitly asks for a first save only if no card exists", async () => {
    const { writes } = page("en", { existing: false });
    await screen.findByDisplayValue("first");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ expectedUpdatedAt: null }));
  });

  it("announces a card already removed and keeps the draft for a first save", async () => {
    const { server, writes } = page("en");
    fireEvent.change(await screen.findByDisplayValue("first"), { target: { value: "mine" } });
    server.configs = [];
    press("Remove");
    press("Remove");
    expect((await screen.findByText(en.ai.alreadyRemoved)).closest('[role="status"]')).toBeTruthy();
    expect(screen.queryByText(en.ai.savedPill)).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
    expect(screen.getByDisplayValue("mine")).toBeTruthy();
    press("Save");
    await waitFor(() => expect(writes[1]).toMatchObject({ model: "mine", expectedUpdatedAt: null }));
  });

  it("keeps a Remove conflict and the reload button when the opening read finally lands", async () => {
    let finish!: () => void;
    const providersReady = new Promise<void>(resolve => { finish = resolve; });
    page("en", { apple: true, providersReady });
    await screen.findByRole("button", { name: "Remove" });
    press("Remove");
    press("Remove");
    await screen.findByText(/second admin/);
    await act(async () => finish());
    expect(await screen.findByDisplayValue("system")).toBeTruthy();
    expect(screen.getByText(/second admin/).closest('[role="alert"]')).toBeTruthy();
    expect(button(/Reload card/).disabled).toBe(false);
  });

  it("leaves the Apple card's conflict behind when that card leaves the row", async () => {
    const { server } = page("en", { apple: true });
    await screen.findByDisplayValue("system");
    press("Save");
    await screen.findByText(/second admin/);
    server.configs = [];
    press(en.ai.consentToggleOff);
    await screen.findByDisplayValue("first");
    expect(screen.queryByText(/second admin/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Reload card/ })).toBeNull();
  });

  it("returns focus to Remove when the saved card appeared after editing started", async () => {
    const { server, writes } = page("en", { existing: false });
    await screen.findByDisplayValue("first");
    server.saveElsewhere();
    press(en.ai.consentToggleOff);
    await screen.findByRole("button", { name: "Remove" });
    press("Remove");
    press("Remove");
    expect(document.activeElement).toBe(button("Remove"));
    expect(button(/Reload card/)).toBeTruthy();
    expect(writes).toEqual([]);
  });

  it("keeps focus on Reload through a failed read and ignores a second press", async () => {
    const { server } = page("en");
    await screen.findByDisplayValue("first");
    press("Save");
    await screen.findByText(/second admin/);
    let refuse!: () => void;
    server.beforeRead.mockImplementationOnce(() => new Promise<void>((_, reject) => { refuse = () => reject(new Error("offline")); }));
    const reload = button(/Reload card/);
    press(/Reload card/);
    expect([document.activeElement, reload.disabled, reload.getAttribute("aria-disabled")]).toEqual([reload, false, "true"]);
    fireEvent.click(reload);
    expect(server.beforeRead).toHaveBeenCalledTimes(2);
    await act(async () => refuse());
    expect(document.activeElement).toBe(button(/Reload card/));
    expect(reload.getAttribute("aria-disabled")).toBeNull();
    press(/Reload card/);
    await screen.findByDisplayValue("newer");
  });
});
