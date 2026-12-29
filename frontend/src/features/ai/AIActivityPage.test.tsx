// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HeadingsDown } from "@/components/Heading";
import { useHashSection } from "@/hooks/useHashSection";
import { apiRequest, ApiError } from "@/config/api";
import { AIActivityPage, type ProviderSetup } from "./AIActivityPage";
import { AIActivityEntry } from "./AIActivityEntry";
import { LiveActivityPanel } from "./LiveActivityPanel";
import { ActivitySummary } from "./ActivitySummary";
import { activityQuery, isActivityReport, isLiveActivity, rangeError, utcDay, type ActivityMetrics, type ActivityReport, type LiveActivity } from "./activity";
import { aiActivityEnglish, aiActivityGerman } from "./activityCopy";

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
const permission = vi.hoisted(() => vi.fn(() => true));
vi.mock("@/features/auth/store", () => ({ useHasPermission: permission }));
const locale = vi.hoisted(() => ({ current: "en" as "en" | "de" }));
vi.mock("@/i18n/LocaleContext", async () => {
  const [{ en }, { de }] = await Promise.all([import("@/i18n/en"), import("@/i18n/de")]);
  return { useLocale: () => ({ locale: locale.current, t: locale.current === "de" ? de : en }) };
});
const request = vi.mocked(apiRequest);
const metrics: ActivityMetrics = {
  attempts: 1, answered: 1, failed: 0, dispatches: 1, dispatchReports: 1, usefulResults: 1, usefulReports: 1,
  unusable: 0, waitingTimeouts: 0, retries: 0, fallbacks: 0, inputTokens: null, inputReports: 0,
  outputTokens: null, outputReports: 0, cachedTokens: null, cacheReports: 0,
  avgWaitMs: 500, waitReports: 1, avgRequestMs: 1500, requestReports: 1, avgTotalMs: 2000, totalReports: 1, avgProviderMs: null, providerReports: 0,
};
function report(): ActivityReport {
  const services = [
    { serviceId: "fm-original", serviceLabel: "Apple Foundation Models", serviceKind: "apple_fm", provider: "apple_fm" },
    { serviceId: "openai-original", serviceLabel: "OpenAI production", serviceKind: "openai", provider: "openai_compatible" },
    { serviceId: "ollama-original", serviceLabel: "Local Ollama", serviceKind: "ollama", provider: "openai_compatible" },
  ];
  const totals = { ...metrics, attempts: 3, answered: 3, dispatches: 3, dispatchReports: 3, usefulResults: 3, usefulReports: 3, waitReports: 3, requestReports: 3, totalReports: 3 };
  return {
    asOf: new Date().toISOString(), start: utcDay(), end: utcDay(), timeZone: "UTC", firstMeasured: utcDay(), detailedSince: new Date().toISOString(), retentionDays: 90,
    state: "ready", aiEnabled: true, usageEnabled: true, configuredServices: [{ ...services[1], serviceLabel: "Renamed current service" }],
    totals, services: services.map(service => ({ ...service, ...metrics })), purposes: [{ feature: "changes", label: "Change Detection questions", ...totals }],
    trend: [{ day: utcDay(), ...totals }], groups: services.map(service => ({ ...service, ...metrics, feature: "changes", purpose: "Change Detection questions", requested: "requested-model", reported: "reported-model", outcome: "completed", legacy: false })),
    facets: { services, purposes: [{ id: "changes", label: "Change Detection questions" }], models: ["requested-model", "reported-model"], outcomes: [{ id: "completed", label: "Useful result" }] },
    work: { arrivals: 2, completed: 1, failed: 1, cached: 1, skipped: 0, expired: 0, retries: 1, fallbacks: 1 },
    coverage: { legacyAttempts: 0, detailedAttempts: 3, recordingDegradedSince: null, missing: [] },
  };
}
function live(overrides: Partial<LiveActivity> = {}): LiveActivity {
  return {
    asOf: new Date().toISOString(), windowStart: new Date(Date.now() - 900_000).toISOString(), windowSeconds: 900, windowComplete: true,
    state: "keeping_up", label: "Keeping up", message: "Measured completions match arrivals.", nextCheck: "", rule: "Arrivals do not exceed useful completions and no work is overdue.",
    aiEnabled: true, usageEnabled: true, waiting: 0, running: 1, oldestWaitingSeconds: null, arrivals: 2, usefulCompletions: 2, failed: 0, expired: 0, rateLimited: 0, timeouts: 0, waitingTimeouts: 0,
    inventory: { waiting: 0, running: 0, oldestWaitingSeconds: null, enabled: true }, interactive: { waiting: 0, running: 1, oldestWaitingSeconds: null },
    patchInvestigations: { running: 0, oldestRunningSeconds: null, coverage: "partial" }, coverage: { detailedSince: new Date().toISOString(), recordingDegradedSince: null, missing: [] }, ...overrides,
  };
}
function HistoryControls() {
  const location = useLocation(), navigate = useNavigate();
  return <><output aria-label="Current query">{location.search}</output><button onClick={() => navigate(-1)}>Go back</button><button onClick={() => navigate(1)}>Go forward</button></>;
}
function page(query = "") { return render(<MemoryRouter initialEntries={[`/settings/ai/activity${query}`]}><HistoryControls /><AIActivityPage /></MemoryRouter>); }
beforeEach(() => {
  permission.mockReturnValue(true);
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  request.mockImplementation(async path => path === "/system/ai/activity/live" ? live() : report());
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); vi.clearAllMocks(); locale.current = "en"; });

describe("AI Activity", () => {
  it("has a permission-gated entry and no provider call just to discover it", () => {
    const view = render(<MemoryRouter><AIActivityEntry /></MemoryRouter>);
    expect(screen.getByRole("link", { name: /AI Activity/ }).getAttribute("href")).toBe("/settings/ai#ai-activity");
    expect(request).not.toHaveBeenCalled();
    permission.mockReturnValue(false); view.rerender(<MemoryRouter><AIActivityEntry /></MemoryRouter>);
    expect(screen.queryByRole("link")).toBeNull();
  });
  it("shows actual service attribution, unknown coverage, and separate current work", async () => {
    page(); await screen.findByText("Which services handled the calls?");
    for (const name of ["Apple Foundation Models", "OpenAI production", "Local Ollama"]) expect(screen.getByRole("button", { name })).toBeTruthy();
    expect(screen.queryByText("Renamed current service")).toBeNull();
    expect(screen.getAllByText("Unknown").length).toBeGreaterThan(1);
    expect(screen.getAllByText("0/1 attempts measured").length).toBeGreaterThan(1);
    expect(screen.getByText("Keeping up")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Provider setup" }).getAttribute("href")).toBe("/settings/ai");
    expect(request.mock.calls.every(([, options]) => !options?.method || options.method === "GET")).toBe(true);
  });
  it("composes URL filters, chart drilldown and back/forward without filtering the live read", async () => {
    page("?purpose=changes&model=requested-model&outcome=completed");
    fireEvent.click(await screen.findByRole("button", { name: "Local Ollama" }));
    await waitFor(() => expect(screen.getByLabelText("Current query").textContent).toContain("service=ollama-original"));
    expect(screen.getByLabelText("Current query").textContent).toContain("purpose=changes");
    await screen.findByText("Which services handled the calls?");
    fireEvent.click(screen.getByRole("button", { name: `${utcDay()}: 3 attempts` }));
    await waitFor(() => expect(screen.getByLabelText("From (UTC)").getAttribute("value")).toBe(utcDay()));
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));
    await waitFor(() => expect(screen.getByLabelText("From (UTC)").getAttribute("value")).toBe(utcDay(-29)));
    fireEvent.click(screen.getByRole("button", { name: "Go forward" }));
    await waitFor(() => expect(screen.getByLabelText("From (UTC)").getAttribute("value")).toBe(utcDay()));
    expect(request.mock.calls.filter(([path]) => path.startsWith("/system/ai/activity/live"))).toHaveLength(1);
    expect(request.mock.calls.some(([path]) => path.includes("service=ollama-original") && path.includes("purpose=changes") && path.includes("model=requested-model") && path.includes("outcome=completed"))).toBe(true);
  });
  it("clears settled history during a filter read and never paints old totals as the new answer", async () => {
    page(); await screen.findByText("Which services handled the calls?");
    let finish!: (value: ActivityReport) => void;
    request.mockImplementation(path => path === "/system/ai/activity/live" ? Promise.resolve(live()) : new Promise(resolve => { finish = resolve; }));
    fireEvent.change(screen.getByLabelText("Service"), { target: { value: "fm-original" } });
    expect(screen.queryByText("Which services handled the calls?")).toBeNull();
    expect(screen.getByText("Reading AI history…")).toBeTruthy();
    await act(async () => finish({ ...report(), state: "no_matches", services: [], groups: [], purposes: [] }));
    expect(screen.getByText(/No attempts match these filters/)).toBeTruthy();
  });
  it("retains disabled history and distinguishes no calls, no matches and unreadable history", async () => {
    request.mockImplementation(async path => path === "/system/ai/activity/live" ? live({ state: "disabled", label: "Not running" }) : { ...report(), aiEnabled: false, state: "no_calls" });
    page(); expect(await screen.findByText(/AI inference is disabled/)).toBeTruthy();
    expect(screen.getByText(/No inference attempts were recorded/)).toBeTruthy();
    request.mockRejectedValue(new ApiError(403, "forbidden")); fireEvent.click(screen.getByRole("button", { name: "Refresh history" }));
    expect(await screen.findByText(/Ask an administrator for system read access/)).toBeTruthy();
    expect(screen.queryByText("Inference attempts")).toBeNull();
  });
  it("rejects malformed history and invalid date ranges without pretending there were no calls", async () => {
    request.mockImplementation(async path => path === "/system/ai/activity/live" ? live() : null);
    page("?start=2026-01-01&end=2026-01-01");
    expect(await screen.findByText(/AI history could not be read/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Through (UTC)"), { target: { value: "2026-05-01" } });
    expect(screen.getByText(/inclusive range of 1–90 days/)).toBeTruthy();
    expect(screen.queryByText(/No inference attempts were recorded/)).toBeNull();
  });
  it("reads the page, its controls and its failures in the reader's language", async () => {
    locale.current = "de";
    request.mockImplementation(async path => { if (path === "/system/ai/activity/live") throw new Error("offline"); return report(); });
    page();
    expect(await screen.findByText("Welche Dienste haben die Aufrufe bearbeitet?")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("KI-Aktivität");
    expect(screen.getByRole("heading", { name: "Verlauf der Nutzung" })).toBeTruthy();
    expect(screen.getByLabelText("Von (UTC)")).toBeTruthy();
    expect(await screen.findByText(/Die aktuelle Auslastung konnte nicht gelesen werden/)).toBeTruthy();
    expect(screen.getByText("Messung nicht verfügbar")).toBeTruthy();
    expect(screen.queryByText("Historical usage")).toBeNull(); expect(screen.queryByText("Live workload")).toBeNull();
    fireEvent.change(screen.getByLabelText("Bis (UTC)"), { target: { value: "2020-01-01" } });
    expect(screen.getByText(/Das Ende muss am oder nach dem Start liegen/)).toBeTruthy();
  });
  it.each([["en", "33.3%", "1.5 s", "12,345"], ["de", "33,3\u00a0%", "1,5 s", "12.345"]] as const)("writes shares, durations, counts and times in %s", (language, share, seconds, tokens) => {
    locale.current = language;
    const base = report(), r = { ...base, asOf: "2026-10-12T16:30:00Z", totals: { ...base.totals, inputTokens: 12345, inputReports: 3 } };
    const text = render(<ActivitySummary report={r} select={vi.fn()} />).container.textContent;
    for (const value of [share, seconds, tokens, new Date(r.asOf).toLocaleString(language)]) expect(text).toContain(value);
  });
});

describe("live workload freshness", () => {
  it("removes a healthy verdict on a failed refresh and recovers only on a successful read", async () => {
    render(<LiveActivityPanel />); await screen.findByText("Keeping up");
    request.mockRejectedValue(new Error("offline")); fireEvent.click(screen.getByRole("button", { name: "Refresh live workload" }));
    await screen.findByText("Measurement unavailable");
    expect(screen.queryByText("Keeping up")).toBeNull(); expect(screen.queryByText("Waiting")).toBeNull();
    expect(screen.getByText(/Last successful reading/)).toBeTruthy();
    request.mockResolvedValue(live({ state: "backlog_growing", label: "Backlog growing", waiting: 4, arrivals: 5, usefulCompletions: 2 }));
    fireEvent.click(screen.getByRole("button", { name: "Refresh live workload" }));
    expect(await screen.findByText("Backlog growing")).toBeTruthy();
  });
  it("expires a stalled read, pauses polling while hidden, and refreshes on return", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-11-23T12:00:00Z"));
    const visibility = vi.spyOn(document, "visibilityState", "get"); visibility.mockReturnValue("visible");
    render(<LiveActivityPanel />); await act(async () => { await Promise.resolve(); });
    expect(screen.getByText("Keeping up")).toBeTruthy();
    request.mockImplementation(() => new Promise(() => {}));
    await act(async () => { await vi.advanceTimersByTimeAsync(46_000); });
    expect(screen.getByText("Measurement unavailable")).toBeTruthy(); expect(screen.queryByText("Keeping up")).toBeNull();
    visibility.mockReturnValue("hidden"); fireEvent(document, new Event("visibilitychange"));
    const calls = request.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    expect(request).toHaveBeenCalledTimes(calls);
    request.mockResolvedValue(live({ state: "idle", label: "Idle" })); visibility.mockReturnValue("visible");
    await act(async () => { fireEvent(document, new Event("visibilitychange")); await Promise.resolve(); });
    expect(screen.getByText("Idle")).toBeTruthy();
  });
  it("measures a reading's age on the browser's clock, so a server clock behind it is not staleness", async () => {
    vi.useFakeTimers(); vi.setSystemTime(new Date("2026-11-23T12:00:00Z"));
    request.mockImplementation(async () => live({ asOf: new Date(Date.now() - 60_000).toISOString() }));
    render(<LiveActivityPanel />); await act(async () => { await Promise.resolve(); });
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000); });
    expect(screen.getByText("Keeping up")).toBeTruthy(); expect(screen.getByText("Waiting")).toBeTruthy();
    expect(screen.queryByText("Measurement unavailable")).toBeNull();
  });
  it("rejects a successful HTTP read with an unreadable measurement body", async () => {
    request.mockResolvedValue({ state: "keeping_up" }); render(<LiveActivityPanel />);
    expect(await screen.findByText("Measurement unavailable")).toBeTruthy(); expect(screen.queryByText("Keeping up")).toBeNull();
  });
});

it("validates real report shapes, leap dates and preserved safe filters", () => {
  expect(isActivityReport(report())).toBe(true); expect(isLiveActivity(live())).toBe(true);
  expect(isLiveActivity({ ...live(), waiting: -1 })).toBe(false);
  expect(isActivityReport({ ...report(), totals: { ...metrics, attempts: "3" } })).toBe(false);
  expect(rangeError("2026-02-30", "2026-03-01", aiActivityEnglish)).toMatch(/valid/);
  expect(rangeError("2026-02-30", "2026-03-01", aiActivityGerman)).toMatch(/gültiges/);
  expect(rangeError("2024-02-29", "2024-02-29", aiActivityEnglish)).toBeNull();
  expect(activityQuery(new URLSearchParams("?provider=openai_compatible&model=example&password=ignored")).has("password")).toBe(false);
});


describe("historical logical-work measurement coverage", () => {
  it.each([null, "2026-11-23T10:00:00Z"])("does not turn a period before granular measurement into zero work (%s)", since => {
    const data = { ...report(), start: "2026-10-01", end: "2026-10-03", detailedSince: since,
      coverage: { ...report().coverage, legacyAttempts: 3, detailedAttempts: 0 } };
    render(<ActivitySummary report={data} select={vi.fn()} />);
    expect(screen.getByText(/Logical work was not measured in this period/)).toBeTruthy();
    expect(screen.queryByText(/Measured logical work:/)).toBeNull();
  });
  it("labels the measured part of a period without claiming legacy work was counted", () => {
    const data = { ...report(), start: "2026-11-22", end: "2026-11-23", detailedSince: "2026-11-23T10:00:00Z",
      coverage: { ...report().coverage, legacyAttempts: 1, detailedAttempts: 2 } };
    render(<ActivitySummary report={data} select={vi.fn()} />);
    expect(screen.getByText(/Measured logical work:/)).toBeTruthy();
    expect(screen.getByText(/Work counts cover only recorded lifecycle events/)).toBeTruthy();
    expect(screen.getByText(/Arrivals use arrival time; terminal outcomes use completion time/)).toBeTruthy();
  });
});

describe("AI Activity as a section of Settings › AI (#1396)", () => {
  const levels = () => screen.getAllByRole("heading").map(heading => [heading.tagName, heading.textContent]);
  function Address() {
    const location = useLocation(), navigate = useNavigate();
    return <><output aria-label="Address">{location.pathname + location.search + location.hash}</output>
      <button onClick={() => navigate({ search: location.search, hash: "#ai-activity" })}>Come to the section</button>
      <button onClick={() => navigate(-1)}>Back</button><button onClick={() => navigate(1)}>Forward</button></>;
  }
  const HERE: ProviderSetup = { state: "here", id: "ai-endpoint" };
  /** The section as Settings › AI draws it, with that page's own way of taking a person to a section. */
  function OnThePage({ setup }: { setup: ProviderSetup }) {
    useHashSection(SECTION_IDS);
    return <HeadingsDown><AIActivityPage section="ai-activity" setup={setup} /></HeadingsDown>;
  }
  const SECTION_IDS = ["ai-activity"] as const;
  const section = (at: string, setup: ProviderSetup = HERE) =>
    render(<MemoryRouter initialEntries={[at]}><Address /><OnThePage setup={setup} /></MemoryRouter>);
  const address = () => screen.getByRole("status", { name: "Address" }).textContent;
  const historyReads = () => request.mock.calls.filter(call => String(call[0]).split("?")[0] === "/system/ai/activity").length;

  it("as a page of its own: its title is the page's heading and it links to the settings", async () => {
    page();
    await screen.findByText(aiActivityEnglish.live.title);
    expect(screen.getByRole("heading", { level: 1, name: aiActivityEnglish.title }).id).toBe("");
    expect(screen.getByRole("link", { name: aiActivityEnglish.providerSetup }).getAttribute("href")).toBe("/settings/ai");
    expect(levels().slice(0, 3)).toEqual([["H1", aiActivityEnglish.title], ["H2", aiActivityEnglish.live.title], ["H2", aiActivityEnglish.history.title]]);
  });

  it("as a section: every heading is one level down, and the title carries the id an address names", async () => {
    section("/settings/ai");
    await screen.findByText(aiActivityEnglish.live.title);
    const title = screen.getByRole("heading", { level: 2, name: aiActivityEnglish.title });
    expect([title.id, title.getAttribute("tabindex")]).toEqual(["ai-activity", "-1"]);
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
    expect(levels().slice(0, 3)).toEqual([["H2", aiActivityEnglish.title], ["H3", aiActivityEnglish.live.title], ["H3", aiActivityEnglish.history.title]]);
    // The report's own parts follow one level further down.
    await waitFor(() => expect(screen.getAllByRole("heading", { level: 4 }).length).toBeGreaterThan(0));
    // The section reads as the page did: the same two requests.
    expect(request.mock.calls.map(call => String(call[0]).split("?")[0]).sort()).toEqual(["/system/ai/activity", "/system/ai/activity/live"]);
  });

  it.each([
    ["the section", "/settings/ai?start=2026-12-01&end=2026-12-07#ai-activity"],
    ["nothing, as when a person opened the page and scrolled down", "/settings/ai?start=2026-12-01&end=2026-12-07"],
    ["another section", "/settings/ai?start=2026-12-01&end=2026-12-07#ai-connections"]
  ])("a filter makes the address name the section, so a filtered report that is bookmarked opens at it: from an address that names %s", async (_name, at) => {
    section(at);
    await waitFor(() => expect(screen.getByLabelText(aiActivityEnglish.history.purpose)).toBeTruthy());
    fireEvent.change(screen.getByLabelText(aiActivityEnglish.history.purpose), { target: { value: "changes" } });
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes#ai-activity");
    fireEvent.click(screen.getByRole("button", { name: aiActivityEnglish.history.days(7) }));
    expect(address()).toMatch(/^\/settings\/ai\?start=[\d-]+&end=[\d-]+&purpose=changes#ai-activity$/);
  });

  it("and does not take the keyboard to the heading for it: a filter control above the report keeps it", async () => {
    Element.prototype.scrollIntoView = vi.fn();
    section("/settings/ai?start=2026-12-01&end=2026-12-07");
    await waitFor(() => expect(screen.getByLabelText(aiActivityEnglish.history.purpose)).toBeTruthy());
    const filter = screen.getByLabelText(aiActivityEnglish.history.purpose);
    filter.focus();
    fireEvent.change(filter, { target: { value: "changes" } });
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes#ai-activity");
    expect(document.activeElement).toBe(screen.getByLabelText(aiActivityEnglish.history.purpose));
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
    // Nor when the report for the new filter lands and the page changes under them.
    await waitFor(() => expect(historyReads()).toBeGreaterThan(1));
    expect(document.activeElement).toBe(screen.getByLabelText(aiActivityEnglish.history.purpose));
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
  });

  it.each([
    ["service", "en", aiActivityEnglish, "Local Ollama"],
    ["purpose", "de", aiActivityGerman, /Change Detection questions/],
    ["day", "en", aiActivityEnglish, /^\d{4}-\d{2}-\d{2}: 3 attempts$/],
  ] as const)("hands keyboard focus to the filters before replacing the report for a %s in %s", async (_kind, language, words, name) => {
    locale.current = language;
    section("/settings/ai#ai-activity");
    const button = await screen.findByRole("button", { name });
    const filters = screen.getByText(words.history.filters);

    button.focus();
    fireEvent.click(button);
    expect(screen.getByText(words.history.reading)).toBeTruthy();
    expect(button.isConnected).toBe(false);
    expect(document.activeElement).toBe(filters);
    await screen.findByRole("button", { name });
    expect(document.activeElement).toBe(filters);
  });

  it("leaves the keyboard where the reader moved it while waiting for an empty report", async () => {
    section("/settings/ai");
    const button = await screen.findByRole("button", { name: /Change Detection questions/ });
    let finish!: (value: ActivityReport) => void;
    request.mockImplementation(path => path === "/system/ai/activity/live" ? Promise.resolve(live()) : new Promise(resolve => { finish = resolve; }));
    button.focus();
    fireEvent.click(button);
    expect(document.activeElement).toBe(screen.getByText(aiActivityEnglish.history.filters));
    const service = screen.getByLabelText(aiActivityEnglish.history.service);
    service.focus();
    await act(async () => finish({ ...report(), state: "no_matches", services: [], groups: [], purposes: [] }));
    expect(screen.getByText(aiActivityEnglish.summary.noMatches)).toBeTruthy();
    expect(document.activeElement).toBe(service);
  });

  it("as a page of its own, a filter leaves the address's `#` as it was", async () => {
    render(<MemoryRouter initialEntries={["/settings/ai/activity?start=2026-12-01&end=2026-12-07#somewhere"]}><Address /><AIActivityPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getByLabelText(aiActivityEnglish.history.purpose)).toBeTruthy());
    fireEvent.change(screen.getByLabelText(aiActivityEnglish.history.purpose), { target: { value: "changes" } });
    expect(address()).toBe("/settings/ai/activity?start=2026-12-01&end=2026-12-07&purpose=changes#somewhere");
  });

  it("coming to the section reads the history again, and keeps the filters", async () => {
    section("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes");
    await waitFor(() => expect(historyReads()).toBe(1));
    // The settings above it can have changed what the history holds. Following a link to the section asks again.
    fireEvent.click(screen.getByRole("button", { name: "Come to the section" }));
    await waitFor(() => expect(historyReads()).toBe(2));
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes#ai-activity");
    // The same link once more, with the address unchanged, asks once more.
    fireEvent.click(screen.getByRole("button", { name: "Come to the section" }));
    await waitFor(() => expect(historyReads()).toBe(3));
    expect(String(request.mock.calls.filter(call => String(call[0]).startsWith("/system/ai/activity?")).at(-1)?.[0])).toContain("purpose=changes");
  });

  it.each([
    ["a service that is already the filter", () => "/settings/ai?start=2026-12-01&end=2026-12-07&service=fm-original#ai-activity", () => "Apple Foundation Models"],
    ["the day of a report that is already that one day", () => `/settings/ai?start=${utcDay()}&end=${utcDay()}#ai-activity`,
      () => within(screen.getByRole("group", { name: aiActivityEnglish.summary.trendGroup })).getByRole("button").getAttribute("aria-label")!]
  ])("pressing %s reads nothing again and leaves the button under the keyboard, as on the page of its own", async (_name, at, name) => {
    section(at());
    await waitFor(() => expect(historyReads()).toBe(1));
    const button = await waitFor(() => screen.getByRole("button", { name: name() }));
    button.focus();
    fireEvent.click(button);
    await act(async () => { await Promise.resolve(); });
    // The report was not taken away and read again, so the button is the same one and still has the keyboard.
    expect(historyReads()).toBe(1);
    expect(screen.getByRole("button", { name: name() })).toBe(button);
    expect(document.activeElement).toBe(button);
    expect(address()).toBe(at());
    // A second press is no different.
    fireEvent.click(button);
    await act(async () => { await Promise.resolve(); });
    expect(historyReads()).toBe(1);
    expect(document.activeElement).toBe(button);
  });

  it("an edit that changes nothing, where the address already names the section, makes no history entry: Back goes to where the reader was before", async () => {
    const at = "/settings/ai?start=2026-12-01&end=2026-12-07&service=fm-original#ai-activity";
    render(<MemoryRouter initialEntries={["/settings/connections", at]} initialIndex={1}><Address /><OnThePage setup={HERE} /></MemoryRouter>);
    await waitFor(() => expect(historyReads()).toBe(1));
    const button = await screen.findByRole("button", { name: "Apple Foundation Models" });
    fireEvent.click(button);
    fireEvent.click(button);
    await act(async () => { await Promise.resolve(); });
    expect(address()).toBe(at);
    // No copy of this entry was made to come back to.
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(address()).toBe("/settings/connections");
  });

  it("choosing the period that is already shown, where the address holds no dates, writes them into the address in place: no new entry, no new read, and a bookmark that opens the same days on another day", async () => {
    render(<MemoryRouter initialEntries={["/settings/connections", "/settings/ai#ai-activity"]} initialIndex={1}><Address /><OnThePage setup={HERE} /></MemoryRouter>);
    await waitFor(() => expect(historyReads()).toBe(1));
    const bookmark = `/settings/ai?start=${utcDay(-29)}&end=${utcDay()}#ai-activity`;
    const button = screen.getByRole("button", { name: aiActivityEnglish.history.days(30) });
    button.focus();
    fireEvent.click(button);
    await act(async () => { await Promise.resolve(); });
    // The dates the person chose are in the address now. Nothing was read again and the keyboard has not moved.
    expect(address()).toBe(bookmark);
    expect(historyReads()).toBe(1);
    expect(document.activeElement).toBe(button);
    // The address says all of it, so a second press moves nothing.
    fireEvent.click(button);
    await act(async () => { await Promise.resolve(); });
    expect(address()).toBe(bookmark);
    // And no entry was added by either press.
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(address()).toBe("/settings/connections");

    // The bookmark, opened three days later, asks for the days it names and not for the last thirty.
    cleanup();
    vi.setSystemTime(new Date(Date.now() + 3 * 86_400_000));
    section(bookmark);
    await waitFor(() => expect(historyReads()).toBeGreaterThan(1));
    const asked = String(request.mock.calls.filter(call => String(call[0]).startsWith("/system/ai/activity?")).at(-1)?.[0]);
    expect(asked).toContain(bookmark.slice(bookmark.indexOf("?") + 1, bookmark.indexOf("#")));
  });

  it.each([["From", () => aiActivityEnglish.history.from], ["Through", () => aiActivityEnglish.history.through]])(
    "clearing the %s date the report falls back to anyway leaves the address whole and adds no entry", async (_name, label) => {
      const at = `/settings/ai?start=${utcDay(-29)}&end=${utcDay()}#ai-activity`;
      render(<MemoryRouter initialEntries={["/settings/connections", at]} initialIndex={1}><Address /><OnThePage setup={HERE} /></MemoryRouter>);
      await waitFor(() => expect(historyReads()).toBe(1));
      fireEvent.change(screen.getByLabelText(label()), { target: { value: "" } });
      await act(async () => { await Promise.resolve(); });
      // The report is the one it was, so nothing was read, and the address still names both of its days.
      expect(address()).toBe(at);
      expect(historyReads()).toBe(1);
      fireEvent.click(screen.getByRole("button", { name: "Back" }));
      expect(address()).toBe("/settings/connections");
    });

  it("an edit that changes nothing, made where the address names another section, adds an entry: Back returns to that section", async () => {
    const setup = "/settings/ai?start=2026-12-01&end=2026-12-07&service=fm-original#ai-endpoint";
    section(setup);
    await waitFor(() => expect(historyReads()).toBe(1));
    fireEvent.click(await screen.findByRole("button", { name: "Apple Foundation Models" }));
    await act(async () => { await Promise.resolve(); });
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&service=fm-original#ai-activity");
    expect(historyReads()).toBe(1);
    // The entry that named the provider setup is still there to go back to.
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(address()).toBe(setup);
  });

  it("an edit that changes nothing reads nothing either where the address did not yet name the section, and a real edit still reads", async () => {
    section("/settings/ai?start=2026-12-01&end=2026-12-07&service=fm-original");
    await waitFor(() => expect(historyReads()).toBe(1));
    fireEvent.click(await screen.findByRole("button", { name: "Apple Foundation Models" }));
    await act(async () => { await Promise.resolve(); });
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&service=fm-original#ai-activity");
    expect(historyReads()).toBe(1);
    // Another service is a new search, and that is read.
    fireEvent.click(screen.getByRole("button", { name: "Local Ollama" }));
    await waitFor(() => expect(historyReads()).toBe(2));
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&service=ollama-original#ai-activity");
  });

  it("leaving a bookmarked activity report keeps the report until returning to the section", async () => {
    const report = "/settings/ai?start=2026-12-01&end=2026-12-07#ai-activity";
    section(report);
    const result = await screen.findByRole("button", { name: "Apple Foundation Models" });
    expect(historyReads()).toBe(1);
    fireEvent.click(screen.getByRole("link", { name: aiActivityEnglish.providerSetup }));
    await act(async () => { await Promise.resolve(); });
    expect(address()).toBe(report.replace("#ai-activity", "#ai-endpoint"));
    expect(historyReads()).toBe(1);
    expect(screen.getByRole("button", { name: "Apple Foundation Models" })).toBe(result);
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(historyReads()).toBe(2));
    expect(address()).toBe(report);
  });

  it("a filter edited where the address named no section, then the provider setup, then back: coming back reads the history again", async () => {
    section("/settings/ai?start=2026-12-01&end=2026-12-07");
    await waitFor(() => expect(historyReads()).toBe(1));
    fireEvent.change(screen.getByLabelText(aiActivityEnglish.history.purpose), { target: { value: "changes" } });
    await waitFor(() => expect(historyReads()).toBe(2));
    // On to the provider setup, which keeps the filters. The section is not what the address names now.
    fireEvent.click(screen.getByRole("link", { name: aiActivityEnglish.providerSetup }));
    await act(async () => { await Promise.resolve(); });
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes#ai-endpoint");
    expect(historyReads()).toBe(2);
    // Back to the filtered section. The settings can have changed since, so it is a visit and reads again.
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(historyReads()).toBe(3));
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes#ai-activity");
  });

  it("back and forward between two filtered reports of the section are visits: each takes the keyboard to its heading and reads again", async () => {
    Element.prototype.scrollIntoView = vi.fn();
    section("/settings/ai?start=2026-12-01&end=2026-12-07");
    await waitFor(() => expect(screen.getByLabelText(aiActivityEnglish.history.purpose)).toBeTruthy());
    const title = () => screen.getByRole("heading", { level: 2, name: aiActivityEnglish.title });
    const filter = () => screen.getByLabelText(aiActivityEnglish.history.purpose);
    // Two edits in a row: two entries, each ending in the section's hash, and the keyboard stays on the control.
    const outcome = () => screen.getByLabelText(aiActivityEnglish.history.outcome);
    filter().focus();
    fireEvent.change(filter(), { target: { value: "changes" } });
    await waitFor(() => expect(historyReads()).toBe(2));
    outcome().focus();
    fireEvent.change(outcome(), { target: { value: "completed" } });
    await waitFor(() => expect(historyReads()).toBe(3));
    expect(document.activeElement).toBe(outcome());
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(historyReads()).toBe(4));
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes#ai-activity");
    expect(document.activeElement).toBe(title());
    filter().focus();
    fireEvent.click(screen.getByRole("button", { name: "Forward" }));
    await waitFor(() => expect(historyReads()).toBe(5));
    expect(address()).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes&outcome=completed#ai-activity");
    expect(document.activeElement).toBe(title());
  });

  it("links to the provider setup on the same page, where the settings are drawn, and keeps the filters", async () => {
    section("/settings/ai?start=2026-12-01&end=2026-12-07#ai-activity");
    await screen.findByText(aiActivityEnglish.live.title);
    expect(screen.getByRole("link", { name: aiActivityEnglish.providerSetup }).getAttribute("href")).toBe("/settings/ai?start=2026-12-01&end=2026-12-07#ai-endpoint");
  });

  it.each([["en", aiActivityEnglish], ["de", aiActivityGerman]] as const)(
    "an empty history is worded by where the provider setup is: here, off, or not known, in %s", async (language, words) => {
      locale.current = language;
      const empty = { ...report(), state: "no_calls" as const, configuredServices: [] };
      request.mockImplementation(async path => path === "/system/ai/activity/live" ? live() : empty);
      // AI features are off: no link, and the sentence names the switch.
      section("/settings/ai", { state: "off" });
      expect(await screen.findByText(`${words.summary.noCalls} ${words.summary.noCallsSetupOff}`)).toBeTruthy();
      expect(screen.queryByRole("link", { name: words.providerSetup })).toBeNull();
      cleanup();
      // The switch was not read: no link, and the sentence does not say it is off or tell anyone to turn it on.
      section("/settings/ai", { state: "unknown" });
      expect(await screen.findByText(`${words.summary.noCalls} ${words.summary.noCallsSetupUnknown}`)).toBeTruthy();
      expect(screen.queryByRole("link", { name: words.providerSetup })).toBeNull();
      expect(screen.queryByText(words.summary.noCallsSetupOff, { exact: false })).toBeNull();
      cleanup();
      // The settings are drawn: the same empty history names the link that is there.
      section("/settings/ai");
      expect(await screen.findByText(`${words.summary.noCalls} ${words.summary.noCallsUnconfigured}`)).toBeTruthy();
      expect(screen.getByRole("link", { name: words.providerSetup })).toBeTruthy();
    });

  it("the AI Activity card keeps the filters where it is followed on the page that holds the section, and opens it afresh from anywhere else", () => {
    const card = (at: string) => {
      const view = render(<MemoryRouter initialEntries={[at]}><AIActivityEntry /></MemoryRouter>);
      const href = screen.getByRole("link", { name: /AI Activity/ }).getAttribute("href");
      view.unmount();
      return href;
    };
    expect(card("/settings/ai?start=2026-12-01&purpose=changes")).toBe("/settings/ai?start=2026-12-01&purpose=changes#ai-activity");
    expect(card("/settings/ai")).toBe("/settings/ai#ai-activity");
    // The same page as the router matches it, with a slash after it.
    expect(card("/settings/ai/?start=2026-12-01")).toMatch(/^\/settings\/ai\/?\?start=2026-12-01#ai-activity$/);
    expect(card("/?filter=1")).toBe("/settings/ai#ai-activity");
    expect(card("/settings/ai-other?start=2026-12-01")).toBe("/settings/ai#ai-activity");
  });
});
