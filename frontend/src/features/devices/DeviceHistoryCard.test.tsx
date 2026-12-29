// @vitest-environment jsdom
/** Device history's previous different value (#617): hover, keyboard focus and a tap open it, the pointer can travel onto
 *  its action, and the action selects that state, on the page holding it, through the card's own selection. API stubbed. */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { DeviceHistoryCard } from "@/features/devices/DeviceHistoryCard";
import type { HistoryDetail, HistoryPage, PreviousRead } from "@/features/devices/history";
import { historyEnglish as copy, historyGerman } from "@/features/devices/historyCopy";

const language = vi.hoisted(() => ({ locale: "en" }));
const reader = vi.hoisted(() => ({ grants: ["system:read"] }));
vi.mock("@/i18n/LocaleContext", async () => {
  const { en } = await import("@/i18n/en");
  const { de } = await import("@/i18n/de");
  return { useLocale: () => ({ t: language.locale === "de" ? de : en, locale: language.locale }) };
});
vi.mock("@/features/auth/store", () => ({ useAuthStore: (pick: (s: object) => unknown) => pick({ user: { id: "a1", tenant: { id: "t1" } } }), useHasPermission: (name: string) => reader.grants.includes(name) }));
const api = vi.hoisted(() => ({ loadHistory: vi.fn(), loadHistoryPoint: vi.fn(), loadPreviousValue: vi.fn() }));
vi.mock("@/features/devices/history", async (original) => ({ ...(await original<typeof import("@/features/devices/history")>()), ...api }));

const at = (id: string, day: number) => ({ id, kind: "inventory" as const, observedAt: `2026-11-${day}T12:00:00Z`, collectedAt: `2026-11-${day}T18:00:00Z` });
const PAGES: Record<number, HistoryPage> = { 1: { items: [at("p:new", 14), at("p:mid", 13)], hasMore: true, page: 1 },
  2: { items: [at("p:old", 10)], hasMore: false, page: 2 } };
const VAULT = { key: "disk_encryption.fileVault2Enabled", label: "FileVault enabled", section: "disk_encryption", field: "fileVault2Enabled", enabled: true, before: null };
const detail = (id: string): HistoryDetail => ({ ...at(id, 1), spanId: "s", choices: [], baseline: false, assessment: null,
  summary: { status: "unavailable", text: null, provider: null, reason: null },
  values: [{ ...VAULT, state: "present", value: id !== "p:old" }, { ...VAULT, key: "security.firewallEnabled", enabled: false, state: "disabled", value: null }] });
const FOUND: PreviousRead = { previous: { ...at("p:old", 10), state: "present", value: false, page: 2 }, searched: 13, complete: true };
const OBSERVED = new Date("2026-11-10T12:00:00Z").toLocaleString("en");
const mouse = { pointerType: "mouse" };

const settle = async () => { for (let i = 0; i < 2; i++) await act(() => new Promise((resolve) => setTimeout(resolve, 0))); };
async function open(answer: PreviousRead | Error, summary?: HistoryDetail["summary"], recordedSections?: string[]) {
  api.loadHistory.mockImplementation(async (_: number, page: number) => PAGES[page]);
  api.loadHistoryPoint.mockImplementation(async (_: number, id: string) => summary ? { ...detail(id), summary, recordedSections } : detail(id));
  api.loadPreviousValue.mockImplementation(async () => { if (answer instanceof Error) throw answer; return answer; });
  render(<MemoryRouter><DeviceHistoryCard deviceId={7} /></MemoryRouter>);
  await settle();
  return screen.getByRole("button", { name: language.locale === "de" ? /^FileVault: Aktiviert\./ : /^FileVault: Enabled\./ });
}
const shown = (value: HTMLElement) => document.getElementById(value.getAttribute("aria-controls") ?? "")?.textContent ?? null;
const action = () => screen.queryByRole("button", { name: copy.previous.select });
// A press as WebKit (Safari, iOS) makes it: it focuses no button, so unless the mousedown is prevented it clears focus first.
const press = async (el: HTMLElement) => { if (fireEvent.mouseDown(el)) act(() => (document.activeElement as HTMLElement).blur()); fireEvent.click(el); await settle(); };
afterEach(cleanup);
afterEach(() => { language.locale = "en"; reader.grants = ["system:read"]; vi.clearAllMocks(); });

describe("device summary attribution and queue state (#1240)", () => {
  it.each(["en", "de"] as const)("distinguishes intake from an old observation without a summary (%s)", async locale => {
    language.locale = locale;
    const words = locale === "de" ? historyGerman : copy;
    await open(FOUND, { status: "pending", provider: null, reason: "awaiting_comparison", text: null });
    expect(screen.getByText(words.summaryReasons.awaiting_comparison, { exact: false })).toBeTruthy();
    expect(screen.queryByText(words.summaries.unavailable, { exact: false })).toBeNull();
    cleanup();
    await open(FOUND);
    expect(screen.getByText(words.summaries.unavailable)).toBeTruthy();
  });

  it.each(["en", "de"] as const)("separates a failed service and a waiting deadline from the changes (%s)", async locale => {
    language.locale = locale;
    const words = locale === "de" ? historyGerman : copy;
    const moved = words.recordedSections(locale === "de" ? "Anwendungen" : "Applications");
    await open(FOUND, { status: "failed", provider: "apple_fm", reason: "http_status", text: null }, ["applications"]);
    expect(screen.getByText(words.summaryReasons.http_status, { exact: false }).textContent).toContain(`Apple FM. ${moved}`);
    cleanup();
    const expiresAt = "2026-11-10T13:00:00Z";
    await open(FOUND, { status: "pending", provider: "automatic", reason: "queued_for_service", expiresAt, text: null }, ["applications"]);
    expect(screen.getByText(words.summaryReasons.queued_for_service, { exact: false }).textContent)
      .toContain(`${new Date(expiresAt).toLocaleString(locale)}. ${moved}`);
  });

  it("keeps the original service and model visible on a reused answer", async () => {
    await open(FOUND, { status: "cached", provider: "apple_fm", model: "system", text: "A change.", reason: null });
    expect(screen.getByText("system").parentElement?.textContent).toContain("Reused summary · Apple FM · system");
  });

  it("has German words for every reason it explains in English", () => {
    expect(Object.keys(historyGerman.summaryReasons).sort()).toEqual(Object.keys(copy.summaryReasons).sort());
  });

  it.each(["en", "de"] as const)("names the paused service and its error on a waiting summary (%s)", async (locale) => {
    language.locale = locale;
    const words = locale === "de" ? historyGerman : copy;
    await open(FOUND, { status: "pending", provider: "openai_compatible", text: null, reason: "waiting_for_paused_service", cause: "http_status" });
    const line = screen.getByText((_, el) => el?.tagName === "P" && !!el.textContent?.includes(words.summaryReasons.waiting_for_paused_service));
    expect(line.textContent).toMatch(/· OpenAI-(compatible|kompatibel): /);
    expect(line.textContent).toContain(words.summaryReasons.http_status);
  });

  it("names the service that failed, and none for work no service took", async () => {
    await open(FOUND, { status: "failed", provider: "openai_compatible", text: null, reason: "http_status" });
    const refused = (_: string, el: Element | null) => el?.tagName === "P" && !!el.textContent?.includes(copy.summaryReasons.http_status);
    expect(screen.getByText(refused).textContent).toContain("· OpenAI-compatible");
    cleanup();
    await open(FOUND, { status: "failed", provider: "automatic", text: null, reason: "http_status" });
    expect(screen.getByText(refused).textContent).not.toContain("·");
  });

  it("does not guess a missing service or model on a legacy answer", async () => {
    await open(FOUND, { status: "completed", provider: null, text: "A change.", reason: null });
    expect(screen.getByText(copy.advisory).textContent).toBe(copy.advisory);
  });

  it.each([
    ["en", "pending", "waiting_for_service"],
    ["de", "pending", "waiting_for_service"],
    ["en", "dropped", "expired"],
    ["de", "dropped", "expired"],
    ["en", "dropped", "expired_waiting_for_service"],
    ["de", "dropped", "expired_waiting_for_service"],
    ["en", "pending", "waiting_for_paused_service"],
    ["de", "pending", "waiting_for_paused_service"],
    ["en", "dropped", "expired_waiting_for_paused_service"],
    ["de", "dropped", "expired_waiting_for_paused_service"],
    ["en", "dropped", "capacity"],
  ] as const)("explains %s %s %s with a link to evidence", async (locale, status, reason) => {
    language.locale = locale;
    const words = locale === "de" ? historyGerman : copy;
    const expiresAt = reason === "capacity" ? null : "2026-11-10T13:00:00Z";
    await open(FOUND, { status, reason, expiresAt, text: null, provider: "automatic", model: "unconfirmed" });
    const line = screen.getByText((_, el) => el?.tagName === "P" && !!el.textContent?.includes(words.summaryReasons[reason]));
    expect(line.querySelector("time")?.dateTime ?? null).toBe(expiresAt);
    if (reason.startsWith("expired_waiting_for")) {
      expect(line.textContent).not.toContain(words.summaryReasons.expired);
      expect(line.textContent).not.toContain(words.summaryReasons.waiting_for_service);
      expect(line.textContent).not.toContain(words.summaries.dropped);
    }
    expect(screen.getByRole("link", { name: words.evidence }).getAttribute("href")).toContain("spanId=s");
    expect(screen.queryByText("unconfirmed")).toBeNull();
  });
});

describe("the way from a missing summary to its settings (#1248)", () => {
  const said = (status: string) => ({ status, text: status === "completed" ? "A change." : null, provider: null, reason: null });
  const link = (words = copy) => screen.queryByRole("link", { name: words.summarySettings });

  it.each(["disabled", "pending", "dropped", "failed"])("a %s summary links to the summaries card, in both languages", async (status) => {
    await open(FOUND, said(status));
    expect(link()?.getAttribute("href")).toBe("/settings/ai#inventory-summaries");
    cleanup();
    language.locale = "de";
    await open(FOUND, said(status));
    expect(link(historyGerman)?.getAttribute("href")).toBe("/settings/ai#inventory-summaries");
  });

  it.each(["completed", "no_updates", "baseline", "incomplete", "processing", "unavailable"])("a %s summary has nothing to set, so no link", async (status) => {
    await open(FOUND, said(status));
    expect(link()).toBeNull();
  });

  it("is not offered on an assessment, which no summary belongs to", async () => {
    await open(FOUND, said("disabled"));
    expect(link()).toBeTruthy();
    cleanup();
    api.loadHistoryPoint.mockImplementation(async (_: number, id: string) => ({ ...detail(id), kind: "assessment", summary: said("disabled") }));
    render(<MemoryRouter><DeviceHistoryCard deviceId={7} /></MemoryRouter>);
    await settle();
    expect([screen.queryByText(copy.whatMoved) !== null, link()]).toEqual([true, null]);
  });

  it("is not offered to an account the page would refuse", async () => {
    reader.grants = [];
    await open(FOUND, said("disabled"));
    expect(screen.getByText(copy.summaries.disabled)).toBeTruthy();
    expect(link()).toBeNull();
  });
});

describe("the previous different value of a Device history value (#617)", () => {
  it("opens on hover, stays open while the pointer travels onto its action, and the action selects that state on its page and focuses its dot", async () => {
    const value = await open(FOUND);
    fireEvent.pointerEnter(value, mouse);
    await settle();
    expect(api.loadPreviousValue).toHaveBeenCalledWith(7, "p:new", "disk_encryption.fileVault2Enabled");
    expect(shown(value)).toBe(`${copy.previous.label}: Disabled${copy.observed}: ${OBSERVED}${copy.previous.select}`); // never the collection clock
    fireEvent.pointerLeave(value, mouse); // leaving the whole box closes it; coming back does not read again
    expect(action()).toBeNull();
    fireEvent.pointerEnter(value, mouse);
    fireEvent.pointerLeave(value, { ...mouse, relatedTarget: action() }); // out of the value, into its own detail
    await press(action()!);
    expect([api.loadPreviousValue.mock.calls.length, api.loadHistory.mock.lastCall, api.loadHistoryPoint.mock.lastCall]).toEqual([1, [7, 2], [7, "p:old"]]);
    expect(["pressed", "label"].map((a) => document.activeElement?.getAttribute(`aria-${a}`))).toEqual(["true", expect.stringContaining(OBSERVED)]);
    expect([screen.getByText(copy.historical), screen.getByRole("button", { name: /^FileVault: Disabled\./ })]).toHaveLength(2);
  });

  it("opens on focus and keeps it inside until Escape, toggles on a tap, says missing evidence is missing, and selects on its page; a state lost before the jump reads it is said to be gone", async () => {
    const value = await open({ previous: { ...at("p:mid", 13), state: "not_recorded", value: null, page: 1 }, searched: 1, complete: true });
    act(() => value.focus());
    await settle();
    expect(shown(value)).toContain(`${copy.previous.label}: ${copy.states.not_recorded}${copy.previous.missing}`);
    act(() => action()!.focus());
    fireEvent.keyDown(document.activeElement!, { key: "Escape" }); // from inside the detail: closed, focus back on the value
    expect([action(), document.activeElement]).toEqual([null, value]);
    // A browser's order for a tap: the touch enters, presses and leaves, then its mouse press and click land.
    const tap = () => { [fireEvent.pointerEnter, fireEvent.pointerDown, fireEvent.pointerLeave].forEach((fire) => fire(value, { pointerType: "touch" })); return press(value); };
    await tap();
    expect(action()).not.toBeNull();
    await tap();
    expect(action()).toBeNull();
    await tap();
    // That state leaves the history before the jump reads it, and the server answers 404: the card says so in its
    // own words and shows the page's newest state, with no failed read and no Retry to press (#1196).
    api.loadHistoryPoint.mockRejectedValueOnce(new ApiError(404, "Recorded observation not found for this device"));
    await press(action()!);
    expect([api.loadHistory.mock.calls.length, api.loadHistoryPoint.mock.calls.slice(-2)]).toEqual([1, [[7, "p:mid"], [7, "p:new"]]]);
    expect([screen.getByRole("status").textContent, screen.queryByRole("alert")]).toEqual([copy.place.observationGone, null]);
  });

  it("offers no action when nothing earlier differs, says how far a cut-off read went, retries a failed read, and keeps a target a page off", async () => {
    for (const [answer, says] of [[{ previous: null, searched: 3, complete: true }, copy.previous.none],
      [{ previous: null, searched: 200, complete: false }, copy.previous.notRead(200)]] as const) {
      fireEvent.pointerEnter(await open(answer), mouse);
      await settle();
      expect([screen.getByText(says).tagName, action()]).toEqual(["P", null]);
      cleanup();
    }
    const value = await open(new Error("offline"));
    expect(screen.queryByRole("button", { name: /^Firewall:/ })).toBeNull(); // disabled in the Change Log: nothing to open
    await press(value); // A click: the value holds focus while Retry is pressed.
    expect(shown(value)).toContain(copy.previous.failed);
    api.loadPreviousValue.mockResolvedValue({ ...FOUND, previous: { ...FOUND.previous!, page: 1 } }); // Counted before a newer state pushed it on,
    await press(screen.getByRole("button", { name: copy.retry }));
    await press(action()!); // so the jump lands a page early: page 1 has no p:old dot, yet the card still selects p:old.
    expect(api.loadHistoryPoint.mock.lastCall).toEqual([7, "p:old"]);
  });
});
