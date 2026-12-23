// @vitest-environment jsdom
/** Customize on a Mac whose state lists only part of its choices: the card says how much it lists, a search reaches
 *  the rest through the backend, and a value found that way is chosen and saved under its own label. API stubbed. */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DeviceHistoryCard } from "@/features/devices/DeviceHistoryCard";
import type { HistoryChoice, HistoryDetail } from "@/features/devices/history";
import { historyEnglish as copy } from "@/features/devices/historyCopy";

vi.mock("@/i18n/LocaleContext", async () => {
  const { en: t } = await import("@/i18n/en");
  return { useLocale: () => ({ t, locale: "en" }) };
});
vi.mock("@/features/auth/store", () => ({ useAuthStore: (pick: (s: object) => unknown) => pick({ user: { id: "a1", tenant: { id: "t1" } } }), useHasPermission: () => false }));
const api = vi.hoisted(() => ({ loadHistory: vi.fn(), loadHistoryPoint: vi.fn(), searchHistoryChoices: vi.fn(), saveHistorySlots: vi.fn() }));
vi.mock("@/features/devices/history", async (original) => ({ ...(await original<typeof import("@/features/devices/history")>()), ...api }));

const POINT = { id: "p:new", kind: "inventory" as const, observedAt: "2026-11-14T12:00:00Z", collectedAt: "2026-11-14T18:00:00Z" };
const VAULT = { key: "disk_encryption.fileVault2Enabled", label: "FileVault enabled", section: "disk_encryption", field: "fileVault2Enabled", enabled: true };
const app = (name: string, version: string): HistoryChoice => ({
  key: `entry:${name}`, label: `${name} · Version`, name, section: "applications", field: "version", kind: "application", enabled: true,
  identity: { name, bundleId: `org.example.${name}`, path: `/Applications/${name}` }, sample: { state: "present", value: version },
});
const detail = (choices: HistoryChoice[], choicesTotal: number): HistoryDetail => ({
  ...POINT, spanId: "s", baseline: true, assessment: null, choices, choicesTotal,
  summary: { status: "unavailable", text: null, provider: null, reason: null },
  values: [{ ...VAULT, state: "present", value: true, before: null }],
});

const settle = async (ms = 0) => { for (let i = 0; i < 2; i++) await act(() => new Promise((resolve) => setTimeout(resolve, ms))); };
async function customize(point: HistoryDetail) {
  api.loadHistory.mockResolvedValue({ items: [POINT], hasMore: false, page: 1 });
  api.loadHistoryPoint.mockResolvedValue(point);
  api.saveHistorySlots.mockResolvedValue({});
  render(<MemoryRouter><DeviceHistoryCard deviceId={7} /></MemoryRouter>);
  await settle();
  fireEvent.click(screen.getByRole("button", { name: copy.customize }));
}
const type = async (text: string) => { fireEvent.change(screen.getByPlaceholderText(copy.search), { target: { value: text } }); await settle(); };
afterEach(cleanup);
afterEach(() => vi.clearAllMocks());

describe("Customize on a state that lists only part of its choices", () => {
  it("says how much it lists, searches every choice through the backend, and saves a value found there under its label", async () => {
    await customize(detail([app("Listed.app", "1.0")], 5000));
    expect(screen.getByText(copy.partial(1, 5000))).toBeTruthy();
    expect(copy.partial(1, 5000)).toContain("5,000");
    api.searchHistoryChoices.mockResolvedValue({ ...detail([app("Far.app", "2.0")], 1) });
    await type("far");
    expect([screen.getByText(copy.searching), screen.queryByText(copy.noMatches)]).toEqual([expect.anything(), null]);
    await settle(300); // The card waits for typing to pause before it asks.
    expect(api.searchHistoryChoices.mock.calls).toEqual([[7, "p:new", "far"]]);
    fireEvent.click(screen.getByRole("button", { name: /Far\.app · Version/ }));
    expect(screen.getAllByText(/Far\.app · Version/).length).toBeGreaterThan(0); // Its label in the layout, not its key.
    expect(screen.queryByText("entry:Far.app")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: copy.save }));
    await settle();
    expect(api.saveHistorySlots).toHaveBeenCalledWith(7, "p:new", [VAULT.key, "entry:Far.app"]);
  });

  it("says when its own search stopped short or failed", async () => {
    await customize(detail([app("Listed.app", "1.0")], 5000));
    api.searchHistoryChoices.mockResolvedValue(detail([app("Far.app", "2.0")], 4000));
    await type("app");
    await settle(300);
    expect(screen.getByText(copy.searchPartial(1, 4000))).toBeTruthy();
    api.searchHistoryChoices.mockRejectedValue(new Error("offline"));
    await type("apps");
    await settle(300);
    expect(screen.getByRole("alert").textContent).toBe(copy.searchFailed);
  });

  it("filters a complete list on its own and never asks the backend", async () => {
    await customize(detail([app("Listed.app", "1.0"), app("Other.app", "3.0")], 2));
    expect(screen.queryByText(copy.partial(2, 2))).toBeNull();
    await type("other");
    await settle(300);
    expect(api.searchHistoryChoices).not.toHaveBeenCalled();
    expect([screen.getByRole("button", { name: /Other\.app · Version/ }), screen.queryByRole("button", { name: /Listed\.app/ })]).toEqual([expect.anything(), null]);
  });
});
