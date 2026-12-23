// @vitest-environment jsdom
/** Device history keeps its place in the Mac's address (#1196): the timeline page and the picked observation are read
 *  from it on every render and written by a press alone, so Back, Forward, "Back to results" and a reload bring the
 *  card back where the operator left it. The API is stubbed below `history.ts`, so the requests answered are the
 *  card's own. The stub holds one Mac's history, newest first, and pages it as the server does: twelve states to a
 *  page by offset, a 404 for a state it does not hold, and a previous value's page counted from the newer states. */

import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useLayoutEffect } from "react";
import { MemoryRouter, useLocation, useNavigate, type Location, type NavigateFunction } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { DeviceHistoryCard } from "@/features/devices/DeviceHistoryCard";
import { historyEnglish, historyGerman } from "@/features/devices/historyCopy";

const language = vi.hoisted(() => ({ locale: "en" as "en" | "de" }));
vi.mock("@/i18n/LocaleContext", async () => {
  const [{ en }, { de }] = await Promise.all([import("@/i18n/en"), import("@/i18n/de")]);
  return { useLocale: () => ({ t: language.locale === "de" ? de : en, locale: language.locale }) };
});
vi.mock("@/features/auth/store", () => ({ useAuthStore: (pick: (s: object) => unknown) => pick({ user: { id: "a1", tenant: { id: "t1" } } }), useHasPermission: () => false }));
vi.mock("@/config/api", async (load) => ({ ...(await load<typeof import("@/config/api")>()), apiRequest: vi.fn() }));

const SIZE = 12;
const NOT_FOUND = "Recorded observation not found for this device";
const id = (n: number) => `p:${String(n).padStart(2, "0")}`;
const number = (point: string) => Number(point.slice(2));
const stamp = (point: string, hour: number) => new Date(Date.UTC(2026, 9, number(point), hour)).toISOString();
const at = (point: string) => ({ id: point, kind: "inventory" as const, observedAt: stamp(point, 12), collectedAt: stamp(point, 18) });
const VAULT = { key: "disk_encryption.fileVault2Enabled", label: "FileVault enabled", section: "disk_encryption", field: "fileVault2Enabled", enabled: true, before: null };
const vault = (point: string) => ({ state: "present", value: number(point) % 2 === 0 }); // Each state differs from the one before it.

let states: string[]; // This Mac's recorded states, newest first: p:30 … p:01, three pages.
let refuse: Error | null; // The next read of a state fails with this, once.
let hold: Promise<void> | null; // The next read of a timeline page waits for this.
let reads: number; // Timeline pages read since the card opened. No test here needs 20: more is a card reading in a loop.

async function serve(path: string) {
  const url = new URL(path, "http://stub");
  const point = url.searchParams.get("point") ?? "";
  if (url.pathname === "/devices/7/history") {
    if (++reads > 20) throw new Error("the card read the timeline more than 20 times");
    if (hold) await hold;
    const page = Number(url.searchParams.get("page"));
    const from = (page - 1) * SIZE;
    return { items: states.slice(from, from + SIZE).map(at), hasMore: states.length > from + SIZE, page };
  }
  if (url.pathname === "/devices/7/history/point") {
    const failure = refuse;
    refuse = null;
    if (failure) throw failure;
    if (!states.includes(point)) throw new ApiError(404, NOT_FOUND);
    return { ...at(point), spanId: `span-${number(point)}`, choices: [], baseline: false, assessment: null,
      summary: { status: "unavailable", text: null, provider: null, reason: null }, values: [{ ...VAULT, ...vault(point) }] };
  }
  if (url.pathname === "/devices/7/history/previous") {
    const newer = states.indexOf(point) + 1; // The state before this one, and every state newer than it.
    const previous = states[newer];
    return { previous: previous ? { ...at(previous), ...vault(previous), page: Math.floor(newer / SIZE) + 1 } : null, searched: 1, complete: true };
  }
  if (url.pathname === "/devices/7/history/preferences") return {};
  throw new Error(`no answer for ${path}`);
}

let location: Location;
let navigate: NavigateFunction;
let entries: string[]; // Every history entry the card was shown on, by key: a write adds one.
function Probe() {
  const here = useLocation();
  const go = useNavigate();
  useLayoutEffect(() => {
    location = here;
    navigate = go;
    if (entries.at(-1) !== here.key) entries.push(here.key);
  });
  return null;
}

const RESULTS = { inventoryResults: { pathname: "/devices", search: "?q=mac" } }; // What "Back to results" reads.
const settle = async () => { for (let i = 0; i < 3; i++) await act(() => new Promise((resolve) => setTimeout(resolve, 0))); };
/** The Mac's page as the entry after a Devices list, so one Back too many is seen to leave it. */
async function open(search = "", state: unknown = null) {
  entries = [];
  reads = 0;
  render(<MemoryRouter initialEntries={["/devices", { pathname: "/devices/7", search, state }]} initialIndex={1}><Probe /><DeviceHistoryCard deviceId={7} /></MemoryRouter>);
  await settle();
}
const copy = () => (language.locale === "de" ? historyGerman : historyEnglish);
const when = (point: string) => new Date(stamp(point, 12)).toLocaleString(language.locale);
const dots = () => within(screen.getByRole("list", { name: copy().timeline })).getAllByRole("button");
const dot = (point: string) => dots().find((d) => d.getAttribute("aria-label")?.startsWith(`${copy().observed}: ${when(point)} ·`))!;
const named = (d: HTMLElement) => [...states, id(31), id(32)].find((point) => d.getAttribute("aria-label")?.startsWith(`${copy().observed}: ${when(point)} ·`));
/** What the card shows: the timeline page as its newest and oldest dots, the pressed dots, and the badge. */
const card = () => {
  const line = dots(); // Oldest on the left.
  return {
    page: [named(line.at(-1)!), named(line[0])],
    pressed: line.filter((d) => d.getAttribute("aria-pressed") === "true").map(named),
    badge: screen.queryByText(copy().latest) ? "latest" : screen.queryByText(copy().historical) ? "historical" : null,
  };
};
const older = () => screen.getByRole("button", { name: copy().older });
const newer = () => screen.getByRole("button", { name: copy().newer });
const notice = () => screen.queryAllByRole("status").map((line) => line.textContent);
const asked = (route: string) => vi.mocked(apiRequest).mock.calls.map(([path]) => String(path)).filter((path) => path.startsWith(`/devices/7/${route}?`));
const press = async (control: HTMLElement) => { fireEvent.click(control); await settle(); };
const back = async (by = -1) => { act(() => { void navigate(by); }); await settle(); };

beforeEach(() => {
  language.locale = "en";
  states = Array.from({ length: 30 }, (_, i) => id(30 - i));
  refuse = null;
  hold = null;
  vi.mocked(apiRequest).mockImplementation(serve as typeof apiRequest);
});
afterEach(cleanup);
afterEach(() => vi.clearAllMocks());

describe("Device history's place in the Mac's address (#1196)", () => {
  it("opens on the address's page and observation and writes nothing while it loads", async () => {
    await open("?deviceScope=x&historyPage=2&historyPoint=p:10", RESULTS);
    expect(card()).toEqual({ page: ["p:18", "p:07"], pressed: ["p:10"], badge: "historical" });
    expect([asked("history"), asked("history/point")]).toEqual([["/devices/7/history?page=2"], ["/devices/7/history/point?point=p%3A10"]]);
    expect([entries.length, location.search, location.state, notice()]).toEqual([1, "?deviceScope=x&historyPage=2&historyPoint=p:10", RESULTS, []]);
    cleanup();
    await open(); // With no place in the address: the first page, its newest state, and still nothing written.
    expect([card(), entries.length, location.search]).toEqual([{ page: ["p:30", "p:19"], pressed: ["p:30"], badge: "latest" }, 1, ""]);
  });

  it("← Older and Newer → write the page in one pushed entry that keeps the entry's state, and Back returns to the page and observation left", async () => {
    await open("?deviceScope=x&historyPoint=p:25", RESULTS);
    await press(older()); // p:25 is on the page it leaves, so the pager picks none: the next page's newest state.
    expect([location.search, location.state, card()]).toEqual(["?deviceScope=x&historyPage=2", RESULTS, { page: ["p:18", "p:07"], pressed: ["p:18"], badge: "historical" }]);
    await press(older());
    expect([location.search, card().page, older().getAttribute("aria-disabled")]).toEqual(["?deviceScope=x&historyPage=3", ["p:06", "p:01"], "true"]);
    await press(older()); // Nowhere older to go: the press is ignored.
    await press(newer());
    expect([location.search, location.state, entries.length]).toEqual(["?deviceScope=x&historyPage=2", RESULTS, 4]);
    await back();
    expect([location.search, card().page]).toEqual(["?deviceScope=x&historyPage=3", ["p:06", "p:01"]]);
    await back(-2); // Three presses pushed three entries: three steps back is the entry the operator arrived on,
    expect([location.search, location.state, card()]).toEqual(["?deviceScope=x&historyPoint=p:25", RESULTS, { page: ["p:30", "p:19"], pressed: ["p:25"], badge: "historical" }]);
    const shown = entries.length;
    await press(newer()); // Nowhere newer to go: the press is ignored, and the picked observation stays.
    expect([newer().getAttribute("aria-disabled"), location.search, entries.length]).toEqual(["true", "?deviceScope=x&historyPoint=p:25", shown]);
    await back(); // and one more leaves the Mac's page.
    expect(location.pathname).toBe("/devices");
  });

  it("a timeline dot writes the observation beside the page by replacing the entry; the pressed dot writes nothing and reads its state again", async () => {
    await open("?historyPage=2", RESULTS);
    await press(dot("p:10"));
    expect([location.search, location.state, card()]).toEqual(["?historyPage=2&historyPoint=p%3A10", RESULTS, { page: ["p:18", "p:07"], pressed: ["p:10"], badge: "historical" }]);
    expect(asked("history/point")).toEqual(["/devices/7/history/point?point=p%3A18", "/devices/7/history/point?point=p%3A10"]); // One read: the state pressed.
    await press(dot("p:12"));
    expect([location.search, location.state, entries.length]).toEqual(["?historyPage=2&historyPoint=p%3A12", RESULTS, 3]);
    await press(screen.getByRole("button", { name: copy().customize }));
    expect(screen.getByText(copy().personal)).toBeTruthy();
    await press(dot("p:12")); // It closes Customize, as every press on the timeline does.
    expect([entries.length, asked("history/point").slice(-2), screen.queryByText(copy().personal)])
      .toEqual([3, ["/devices/7/history/point?point=p%3A12", "/devices/7/history/point?point=p%3A12"], null]);
    await back(); // Stepping through states left one way Back: off the Mac's page.
    expect(location.pathname).toBe("/devices");
  });

  it("Select this observation writes its page and observation in one pushed entry and focuses its dot; coming back to that entry moves no focus", async () => {
    await open("?historyPoint=p:19", RESULTS); // The last state of page 1: the value before it is on page 2.
    fireEvent.pointerEnter(screen.getByRole("button", { name: /^FileVault: / }), { pointerType: "mouse" });
    await settle();
    await press(screen.getByRole("button", { name: copy().previous.select }));
    expect([location.search, location.state, entries.length, card()]).toEqual(["?historyPage=2&historyPoint=p%3A18", RESULTS, 2, { page: ["p:18", "p:07"], pressed: ["p:18"], badge: "historical" }]);
    expect(document.activeElement).toBe(dot("p:18"));
    await back();
    expect([location.search, card().pressed, document.activeElement]).toEqual(["?historyPoint=p:19", ["p:19"], document.body]);
    await back(1); // Forward: the same page and observation, restored from the address, and the keyboard left alone.
    expect([location.search, card().pressed, document.activeElement]).toEqual(["?historyPage=2&historyPoint=p%3A18", ["p:18"], document.body]);
  });

  it("focuses a jump's dot only while it is the one selected: a target that left its page takes no focus when its dot shows unselected", async () => {
    await open("?historyPoint=p:19");
    fireEvent.pointerEnter(screen.getByRole("button", { name: /^FileVault: / }), { pointerType: "mouse" });
    await settle(); // The value before is p:18, read as the first state of page 2.
    states = states.filter((point) => point !== "p:25"); // A newer state leaves the history: p:18 is now the last of page 1.
    await press(screen.getByRole("button", { name: copy().previous.select }));
    expect([location.search, card(), notice()]).toEqual(["?historyPage=2&historyPoint=p%3A18", { page: ["p:17", "p:06"], pressed: [], badge: "historical" }, [copy().place.offPage(when("p:18"))]]);
    await back(); // Its dot is on the page Back returns to, where another state is the one selected.
    expect([location.search, card().page, card().pressed, document.activeElement]).toEqual(["?historyPoint=p:19", ["p:30", "p:18"], ["p:19"], document.body]);
  });

  it("one press is one entry after the card's own render too: Select this observation pressed twice writes once", async () => {
    await open("?historyPoint=p:19");
    fireEvent.pointerEnter(screen.getByRole("button", { name: /^FileVault: / }), { pointerType: "mouse" });
    await settle();
    const select = screen.getByRole("button", { name: copy().previous.select });
    // As a browser delivers a double-click, outside act: the card's own state renders right after the first
    // click and the router's write a moment later, so the second click lands on a card that has rendered again.
    const react = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
    react.IS_REACT_ACT_ENVIRONMENT = false;
    select.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    for (let i = 0; i < 5; i++) await Promise.resolve();
    select.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    react.IS_REACT_ACT_ENVIRONMENT = true;
    await settle();
    expect([location.search, card().pressed]).toEqual(["?historyPage=2&historyPoint=p%3A18", ["p:18"]]);
    await back(); // One entry: one step back is the observation left.
    expect(location.search).toBe("?historyPoint=p:19");
  });

  it("one press is one entry: a second press before the first has rendered is ignored", async () => {
    await open();
    act(() => { fireEvent.click(older()); fireEvent.click(older()); }); // A double-click lands both before the router renders.
    await settle();
    expect([location.search, entries.length]).toEqual(["?historyPage=2", 2]);
    await back();
    expect([location.pathname, location.search]).toEqual(["/devices/7", ""]);
  });

  it("keeps the keyboard on ← Older and Newer → while the next page loads, and at the end of the history", async () => {
    await open();
    const control = older();
    control.focus();
    let arrive = () => {};
    hold = new Promise((resolve) => { arrive = resolve; });
    await press(control);
    expect([notice(), control.isConnected, document.activeElement === control, control.getAttribute("aria-disabled")]).toEqual([[copy().loading], true, true, "true"]);
    await press(control); // No page to turn from yet: ignored.
    arrive();
    hold = null;
    await settle();
    expect([location.search, card().page, document.activeElement === control, control.getAttribute("aria-disabled")]).toEqual(["?historyPage=2", ["p:18", "p:07"], true, null]);
    await press(control); // The last page: the control stays where the keyboard is, and says it has nowhere to go.
    expect([card().page, document.activeElement === older(), older().getAttribute("aria-disabled")]).toEqual([["p:06", "p:01"], true, "true"]);
  });

  it("Back closes Customize opened on another observation, and coming forward to that observation does not open it again", async () => {
    await open();
    await press(older());
    await press(screen.getByRole("button", { name: copy().customize }));
    expect(screen.getByText(copy().personal)).toBeTruthy();
    await back();
    expect([card().pressed, screen.queryByText(copy().personal)]).toEqual([["p:30"], null]);
    await back(1);
    expect([card().pressed, screen.queryByText(copy().personal)]).toEqual([["p:18"], null]);
  });

  it("Customize opens and closes by its own controls: its button, Add value, Cancel and Save layout", async () => {
    await open("?historyPoint=p:25");
    const editor = () => screen.queryByText(copy().personal) !== null;
    await press(screen.getByRole("button", { name: copy().customize }));
    expect(editor()).toBe(true);
    await press(screen.getAllByRole("button", { name: copy().cancel })[0]); // Its own button, which reads Cancel while it is open.
    expect(editor()).toBe(false);
    await press(screen.getByRole("button", { name: copy().add }));
    expect(editor()).toBe(true);
    await press(screen.getAllByRole("button", { name: copy().cancel })[1]); // The editor's Cancel.
    expect(editor()).toBe(false);
    await press(screen.getByRole("button", { name: copy().customize }));
    await press(screen.getByRole("button", { name: copy().save }));
    const saves = vi.mocked(apiRequest).mock.calls.filter(([path]) => path === "/devices/7/history/preferences").map(([, options]) => options);
    expect([editor(), saves, card().pressed]).toEqual([false, [{ method: "PUT", json: { point: "p:25", slots: [VAULT.key] } }], ["p:25"]]);
  });

  it("shows no Latest or Historical badge until the timeline page has said which the state is", async () => {
    let arrive = () => {};
    hold = new Promise((resolve) => { arrive = resolve; });
    await open("?historyPoint=p:30"); // The state is read while the page that would call it Latest is still on its way.
    expect([asked("history/point"), screen.queryByText(copy().latest), screen.queryByText(copy().historical)]).toEqual([["/devices/7/history/point?point=p%3A30"], null, null]);
    arrive();
    hold = null;
    await settle();
    expect(card()).toEqual({ page: ["p:30", "p:19"], pressed: ["p:30"], badge: "latest" });
  });

  it("keeps an observation that newer states moved off its page, says so, presses no dot, and the pager keeps it until its dot shows", async () => {
    await open("?historyPage=2&historyPoint=p:07");
    expect([card(), notice()]).toEqual([{ page: ["p:18", "p:07"], pressed: ["p:07"], badge: "historical" }, []]);
    cleanup();
    states.unshift(id(31)); // A newer state is recorded while the operator is away: every older one moves down by one.
    await open("?historyPage=2&historyPoint=p:07");
    expect([card(), notice()]).toEqual([{ page: ["p:19", "p:08"], pressed: [], badge: "historical" }, [copy().place.offPage(when("p:07"))]]);
    expect(screen.getByText(when("p:07"), { selector: "time" })).toBeTruthy(); // Its values are the ones shown,
    expect([entries.length, location.search]).toEqual([1, "?historyPage=2&historyPoint=p:07"]); // and nothing is written.
    await press(older());
    expect([location.search, card(), notice()]).toEqual(["?historyPage=3&historyPoint=p%3A07", { page: ["p:07", "p:01"], pressed: ["p:07"], badge: "historical" }, []]);
    await press(newer()); // Its dot is on the page this press leaves, so the pager picks none again.
    expect([location.search, card().pressed]).toEqual(["?historyPage=2", ["p:19"]]);
    cleanup();
    await open("?historyPage=2&historyPoint=p:07"); // Pressed before this page has arrived, the pager cannot know, and keeps it.
    let arrive = () => {};
    hold = new Promise((resolve) => { arrive = resolve; });
    await press(older());
    await press(newer());
    arrive();
    hold = null;
    await settle();
    expect([location.search, card().page, notice()]).toEqual(["?historyPage=2&historyPoint=p%3A07", ["p:19", "p:08"], [copy().place.offPage(when("p:07"))]]);
  });

  it("says the observation is gone on a 404 and opens on the newest state; another failure offers Retry for the same observation", async () => {
    states = states.filter((point) => point !== "p:10");
    await open("?historyPage=2&historyPoint=p:10");
    expect([notice(), card(), screen.queryByRole("alert")]).toEqual([[copy().place.observationGone], { page: ["p:30", "p:19"], pressed: ["p:30"], badge: "latest" }, null]);
    expect([entries.length, location.search]).toEqual([1, "?historyPage=2&historyPoint=p:10"]); // Said, not written.
    await press(dot("p:25")); // The next press writes from what is shown: the lost place is not carried on.
    expect([location.search, notice(), card().pressed]).toEqual(["?historyPoint=p%3A25", [], ["p:25"]]);
    cleanup();
    refuse = new ApiError(500, null); // The server failing is not the observation leaving: nothing is dropped.
    await open("?historyPoint=p:25");
    expect([screen.getByRole("alert").textContent, notice()]).toEqual([`${copy().error} ${copy().retry}`, []]);
    await press(screen.getByRole("button", { name: copy().retry }));
    expect([card().pressed, asked("history/point").at(-1), location.search]).toEqual([["p:25"], "/devices/7/history/point?point=p%3A25", "?historyPoint=p:25"]);
    cleanup();
    refuse = new ApiError(404, NOT_FOUND); // A 404 for a state the address did not ask for is a failed read, as before.
    await open();
    expect([screen.getByRole("alert").textContent, notice()]).toEqual([`${copy().error} ${copy().retry}`, []]);
  });

  it("says the page is gone when a page above 1 is empty, never the empty-history sentence, and still offers the pager", async () => {
    await open("?historyPage=9");
    expect([notice(), card(), screen.queryByText(copy().empty)]).toEqual([[copy().place.pageGone], { page: ["p:30", "p:19"], pressed: ["p:30"], badge: "latest" }, null]);
    expect([entries.length, location.search, older().getAttribute("aria-disabled")]).toEqual([1, "?historyPage=9", null]);
    await press(older());
    expect([location.search, notice(), card().page]).toEqual(["?historyPage=2", [], ["p:18", "p:07"]]);
    cleanup();
    await open("?historyPage=9&historyPoint=p:10"); // An observation that is still there stays the one selected.
    expect([card(), notice()]).toEqual([{ page: ["p:30", "p:19"], pressed: [], badge: "historical" }, [copy().place.offPage(when("p:10"))]]);
    cleanup();
    states = []; // A Mac with no history has no page to be gone from.
    await open("?historyPage=9");
    expect([screen.getByText(copy().empty).tagName, notice()]).toEqual(["P", []]);
  });

  it.each(["0", "-1", "1.5", "2abc", "1e3", " 2", "02", "1234567", ""])("reads historyPage=%j as absent", async (raw) => {
    await open(`?${new URLSearchParams({ historyPage: raw })}`);
    expect([asked("history"), card(), notice()]).toEqual([["/devices/7/history?page=1"], { page: ["p:30", "p:19"], pressed: ["p:30"], badge: "latest" }, []]);
  });

  it.each(["p".repeat(41), "p 10", "p:10/..", "p:10?x", ""])("reads historyPoint=%j as absent", async (raw) => {
    await open(`?${new URLSearchParams({ historyPoint: raw })}`);
    expect([asked("history/point"), card().pressed, notice()]).toEqual([["/devices/7/history/point?point=p%3A30"], ["p:30"], []]);
  });

  it("the evidence link carries the device filter when the address has one, and only the observation when it has none", async () => {
    const scope = JSON.stringify({ match: "all", connectionId: 7, rules: [] });
    await open(`?${new URLSearchParams({ deviceScope: scope, historyPoint: "p:25" })}`);
    expect(screen.getByRole("link", { name: copy().evidence }).getAttribute("href")).toBe(`/devices/changes?${new URLSearchParams({ deviceScope: scope, spanId: "span-25" })}`);
    cleanup();
    await open("?historyPoint=p:25");
    expect(screen.getByRole("link", { name: copy().evidence }).getAttribute("href")).toBe("/devices/changes?spanId=span-25");
  });

  it("says each notice in English and German", async () => {
    await open("?historyPage=9");
    expect(notice()).toEqual(["This Mac's history no longer reaches that page. Showing the newest state instead."]);
    cleanup();
    await open("?historyPoint=p:99");
    expect(notice()).toEqual(["That observation is no longer in this Mac's history. Showing the newest state instead."]);
    cleanup();
    await open("?historyPage=3&historyPoint=p:10");
    expect(notice()).toEqual([`The selected observation, from ${when("p:10")}, is not on this page of the timeline. Newer states recorded since can move it to an older page.`]);
    cleanup();
    language.locale = "de";
    await open("?historyPage=9");
    expect(notice()).toEqual(["Der Verlauf dieses Macs reicht nicht mehr bis zu dieser Seite. Angezeigt wird stattdessen der neueste Stand."]);
    cleanup();
    await open("?historyPoint=p:99");
    expect(notice()).toEqual(["Diese Beobachtung ist nicht mehr im Verlauf dieses Macs. Angezeigt wird stattdessen der neueste Stand."]);
    cleanup();
    await open("?historyPage=3&historyPoint=p:10");
    expect(notice()).toEqual([`Die ausgewählte Beobachtung vom ${when("p:10")} steht nicht auf dieser Seite der Zeitleiste. Seither erfasste neuere Stände können sie auf eine ältere Seite verschieben.`]);
  });
});
