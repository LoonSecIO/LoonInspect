// @vitest-environment jsdom
import { ExplainMenuProvider } from "@/features/explain/ExplainMenu";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter, MemoryRouter, useLocation, useNavigate } from "react-router";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ChangeTrackingPage } from "./ChangeTrackingPage";
import { ChangesPage } from "./ChangesPage";
import { inventoryCopy } from "../devices/inventoryCopy";
import { askPrompt, getChangePolicy, getPromptStatus, listChanges } from "./api";
import { localTime } from "./filters";
import type { ChangeFilters, ChangePolicy, DeviceChange, PromptResult } from "./types";

vi.mock("./api", () => ({ getChangePolicy: vi.fn(), getPromptStatus: vi.fn(), listChanges: vi.fn(), askPrompt: vi.fn() }));
const policy: ChangePolicy = { version: "v0", minimumLevel: "normal", systemAppsIndividually: false, mutedGroups: [], mutedExtensionAttributes: [],
  sections: [{ section: "operating_system", fields: [{ key: "operating_system.version", field: "version", scalar: true,
    label: "OS version", level: "high", why: "Patch state", default: true, enabled: true, overridden: false }] }],
  entries: [], knownGroups: [], knownExtensionAttributes: [], updatedAt: null };
const row: DeviceChange = { id: 870, mdmConnectionId: 7, subjectKind: "computer", subjectId: "42", subjectLabel: "Synthetic Mac",
  serialNumber: "SYNTHETIC870", udid: null, spanId: null, previousSpanId: null, observedAt: "2026-11-23T12:00:00Z",
  collectedAt: "2026-11-24T12:00:00Z", trigger: "sweep", section: "operating_system", field: "version", entryKind: null,
  entryIdentity: null, entryLabel: null, change: "changed", oldValue: { value: "27.2" }, newValue: { value: "27.2.1" },
  level: "high", details: null, deviceMeta: null, policyVersion: "v0" };
function Navigation() {
  const location = useLocation(), navigate = useNavigate();
  return <><output data-testid="query">{location.search}</output><button onClick={() => navigate(-1)}>Back</button><button onClick={() => navigate(1)}>Forward</button></>;
}
function open(search = "", state: unknown = null) {
  return render(<LocaleProvider><MemoryRouter initialEntries={[{ pathname: "/devices/changes", search, state }]}><Navigation /><ChangesPage /></MemoryRouter></LocaleProvider>);
}
beforeEach(() => {
  localStorage.setItem("locale", "en");
  vi.mocked(getChangePolicy).mockResolvedValue(policy);
  vi.mocked(getPromptStatus).mockResolvedValue({ available: false, reason: "flag_off", providers: [] });
  vi.mocked(listChanges).mockImplementation(async (filters: ChangeFilters) => ({ items: filters.changedTo ? [row] : [], total: filters.changedTo ? 51 : 0,
    devicesTotal: filters.changedTo ? 3 : 0, page: filters.page ?? 1, pageSize: 50, userFilter: null }));
});
afterEach(() => { cleanup(); window.history.replaceState(null, "", "/"); vi.resetAllMocks(); });

describe("Changes deterministic filters", () => {
  it.each(["en", "de"])("formats both time filters in %s", async locale => {
    localStorage.setItem("locale", locale);
    const words = (locale === "de" ? de : en).changes;
    const since = row.observedAt, until = row.collectedAt;
    open("?" + new URLSearchParams({ since, until }));
    expect(await screen.findByText(words.sinceChip(new Date(since).toLocaleString(locale)))).toBeTruthy();
    expect(screen.getByText(words.historical.end + ": " + new Date(until).toLocaleString(locale))).toBeTruthy();
  });

  it("answers exact OS changed-to with AI disabled, local bounds, evidence, counts and browser history", async () => {
    open("?artifact=Synthetic+App&level=low&spanId=synthetic-link");
    await screen.findByRole("option", { name: "Operating system" });
    fireEvent.change(screen.getByLabelText("Observed from (inclusive)"), { target: { value: "2026-11-20T09:00" } });
    fireEvent.change(screen.getByLabelText("Observed until (exclusive)"), { target: { value: "2026-11-24T17:00" } });
    fireEvent.change(screen.getByLabelText("Department ID"), { target: { value: "870" } });
    fireEvent.click(screen.getByRole("button", { name: "Example: OS changed to 27.2.1" }));
    await screen.findByText("51 matching changes · 3 distinct devices");
    expect(screen.queryByLabelText("Prompt")).toBeNull();
    expect(screen.getByText("Synthetic Mac")).toBeTruthy();
    expect(screen.getByText("Subject type: Computer")).toBeTruthy();
    expect(screen.getByText("27.2")).toBeTruthy();
    expect(screen.getByText("27.2.1")).toBeTruthy();
    const applied = vi.mocked(listChanges).mock.calls.at(-1)![0];
    expect(applied).toMatchObject({ section: "operating_system", field: "version", changedTo: "27.2.1", subjectKind: "computer", department: "870",
      artifact: undefined, level: undefined, spanId: undefined, since: new Date("2026-11-20T09:00").toISOString(), until: new Date("2026-11-24T17:00").toISOString() });
    expect(screen.getByText(/Times use your browser timezone:/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ ...applied, page: 2 }));
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    await waitFor(() => expect(screen.getByTestId("query").textContent).toBe(""));
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect((screen.getByLabelText("Changed to exactly") as HTMLInputElement).value).toBe("27.2.1"));
    expect((screen.getByLabelText("Observed until (exclusive)") as HTMLInputElement).value).toBe(localTime(applied.until).replace(/:00\.000$/, ""));
    fireEvent.click(screen.getByRole("button", { name: "Forward" }));
    await waitFor(() => expect(screen.getByTestId("query").textContent).toBe(""));
  });
  it.each(["ea:7:19", "group:7:19"])("preserves the %s day until the OS example replaces the attribute", async attributeKey => {
    const bookmark = { attributeKey, deviceScope: '{"connectionId":7,"rules":[{"field":"site","value":"North"}]}',
      since: "2026-11-23T00:00:00Z", until: "2026-11-24T00:00:00Z" };
    vi.mocked(listChanges).mockResolvedValue({ items: [row], total: 51, devicesTotal: 3, page: 1, pageSize: 50, userFilter: null });
    open("?" + new URLSearchParams(bookmark));
    fireEvent.change(screen.getByLabelText("Department ID"), { target: { value: "870" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ ...bookmark, department: "870" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ ...bookmark, page: 2 }));
    expect(Object.fromEntries(new URLSearchParams(screen.getByTestId("query").textContent!))).toMatchObject(bookmark);
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ ...bookmark, page: 1 }));
    fireEvent.click(screen.getByRole("button", { name: "Example: OS changed to 27.2.1" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ ...bookmark, attributeKey: undefined, section: "operating_system", field: "version", changedTo: "27.2.1" }));
    expect(new URLSearchParams(screen.getByTestId("query").textContent!).has("attributeKey")).toBe(false);
  });
  it("restores drafts when browser Back cancels a filter render before it commits", async () => {
    const initial = "/devices/changes?section=operating_system&field=version&changedTo=27.2.1&q=Original";
    window.history.replaceState(null, "", initial);
    let holdIntermediate = true;
    let release = () => {};
    const pending = new Promise<void>(resolve => { release = resolve; });
    function PendingNavigation({ children }: { children: ReactNode }) {
      // Hold the intermediate navigation to reproduce Back arriving before React commits it.
      const location = useLocation();
      if (holdIntermediate && new URLSearchParams(location.search).get("changedTo") === "27.2.10") throw pending;
      return children;
    }
    render(<LocaleProvider><BrowserRouter><Suspense fallback={<p>Pending navigation</p>}>
      <PendingNavigation><ChangesPage /></PendingNavigation>
    </Suspense></BrowserRouter></LocaleProvider>);
    await screen.findByText("51 matching changes · 3 distinct devices");
    fireEvent.change(screen.getByLabelText("Changed to exactly"), { target: { value: "27.2.10" } });
    fireEvent.change(screen.getByLabelText("Device search"), { target: { value: "Unapplied device" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
    await waitFor(() => expect(new URLSearchParams(window.location.search).get("changedTo")).toBe("27.2.10"));
    expect(vi.mocked(listChanges).mock.calls.every(([filters]) => filters.changedTo === "27.2.1")).toBe(true);
    window.history.back();
    await waitFor(() => expect(window.location.pathname + window.location.search).toBe(initial));
    await waitFor(() => expect((screen.getByLabelText("Changed to exactly") as HTMLInputElement).value).toBe("27.2.1"));
    expect((screen.getByLabelText("Device search") as HTMLInputElement).value).toBe("Original");
    expect(screen.getByText("51 matching changes · 3 distinct devices")).toBeTruthy();
    expect(listChanges).toHaveBeenCalledTimes(1);
    holdIntermediate = false;
    release();
    window.history.forward();
    await waitFor(() => expect((screen.getByLabelText("Changed to exactly") as HTMLInputElement).value).toBe("27.2.10"));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ changedTo: "27.2.10", q: "Original" }));
  });
  it("preserves an empty exact target from a shared link when applying device filters", async () => {
    open("?section=operating_system&field=version&changedTo=");
    await screen.findByRole("option", { name: "OS version" });
    fireEvent.change(screen.getByLabelText("Connection ID"), { target: { value: "7" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ connectionId: 7, changedTo: "" }));
  });
  it("shows and clears a subject-type filter even without a subject ID", async () => {
    open("?subjectKind=computer");
    fireEvent.click(await screen.findByText("Subject type: Computer"));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].subjectKind).toBeUndefined());
  });
  it("offers catalog fields, applies historical dimensions, and clears field/target when the section changes", async () => {
    open("?section=operating_system");
    await screen.findByRole("option", { name: "OS version" });
    fireEvent.change(screen.getByLabelText("Changed field"), { target: { value: "version" } });
    fireEvent.change(screen.getByLabelText("Changed to exactly"), { target: { value: "27.2.1" } });
    fireEvent.change(screen.getByLabelText("Connection ID"), { target: { value: "7" } });
    fireEvent.change(screen.getByLabelText("Managed by MDM"), { target: { value: "false" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
    await screen.findByText("51 matching changes · 3 distinct devices");
    expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ changedTo: "27.2.1", connectionId: 7, managed: "false" });
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "applications" } });
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ section: "applications", field: undefined, changedTo: undefined, managed: "false" }));
  });
  it("keeps unapplied window and device drafts when Section, Level or another chip moves the URL", async () => {
    open("?trigger=sweep"); await screen.findByText("Found by a sweep");
    const value = (label: string) => (screen.getByLabelText(label) as HTMLInputElement).value;
    fireEvent.change(screen.getByLabelText("Observed from (inclusive)"), { target: { value: "2026-11-20T09:00" } });
    fireEvent.change(screen.getByLabelText("Observed until (exclusive)"), { target: { value: "2026-11-24T17:00" } });
    fireEvent.change(screen.getByLabelText("Department ID"), { target: { value: "870" } });
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "operating_system" } });
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].section).toBe("operating_system"));
    fireEvent.change(screen.getByLabelText("Level"), { target: { value: "high" } });
    const chip = screen.getByText("Found by a sweep").closest("button")!;
    chip.focus();
    fireEvent.click(chip);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ level: "high", trigger: undefined }));
    expect([value("Observed from (inclusive)"), value("Observed until (exclusive)"), value("Department ID")])
      .toEqual(["2026-11-20T09:00", "2026-11-24T17:00", "870"]);
    expect((screen.getByRole("button", { name: "Clear" }) as HTMLButtonElement).disabled).toBe(false);
    fireEvent.change(screen.getByLabelText("Changed field"), { target: { value: "version" } });
    fireEvent.change(screen.getByLabelText("Changed to exactly"), { target: { value: "27.2.1" } });
    // A field belongs to its section: a new section takes the unapplied field and target with it.
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "applications" } });
    await waitFor(() => expect(value("Changed field")).toBe(""));
    expect(value("Changed to exactly")).toBe("");
    expect(value("Department ID")).toBe("870");
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "operating_system" } });
    await screen.findByRole("option", { name: "OS version" });
    fireEvent.change(screen.getByLabelText("Changed field"), { target: { value: "version" } });
    fireEvent.change(screen.getByLabelText("Changed to exactly"), { target: { value: "27.2.1" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
    await screen.findByText("51 matching changes · 3 distinct devices");
    expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ section: "operating_system", field: "version", changedTo: "27.2.1",
      level: "high", department: "870", since: new Date("2026-11-20T09:00").toISOString(), until: new Date("2026-11-24T17:00").toISOString() });
  });
  it("refuses a reversed window before fetching and makes unapplied drafts clearable", async () => {
    open(); await waitFor(() => expect(listChanges).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Observed from (inclusive)"), { target: { value: "2026-11-24T12:00" } });
    fireEvent.change(screen.getByLabelText("Observed until (exclusive)"), { target: { value: "2026-11-23T12:00" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", expect.stringContaining("end must be later"));
    expect(listChanges).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect((screen.getByLabelText("Observed from (inclusive)") as HTMLInputElement).value).toBe("");
  });
  it("keeps Changes paging from the keyboard when Previous fails, including Retry and both ends", async () => {
    open("?q=Synthetic&changedTo=27.2.1");
    await screen.findByText("Page 1 of 2");
    const next = screen.getByRole("button", { name: "Next" });
    const previous = screen.getByRole("button", { name: "Previous" });
    next.focus();
    fireEvent.click(next);
    await screen.findByText("Page 2 of 2");
    expect(document.activeElement).toBe(next);
    expect(next.getAttribute("aria-disabled")).toBe("true");
    let fail!: (error: Error) => void;
    vi.mocked(listChanges).mockImplementationOnce(() => new Promise((_, reject) => { fail = reject; }));
    previous.focus();
    fireEvent.click(previous);
    await waitFor(() => expect(listChanges).toHaveBeenCalledTimes(3));
    expect(document.activeElement).toBe(previous);
    expect(previous.getAttribute("aria-disabled")).toBe("true");
    expect(next.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(previous);
    expect(listChanges).toHaveBeenCalledTimes(3);

    fail(new ApiError(503, "Synthetic query unavailable."));
    await screen.findByText("Synthetic query unavailable.");
    expect(screen.queryByText("Synthetic Mac")).toBeNull();
    expect(screen.queryByText(/matching changes/)).toBeNull();
    expect(document.activeElement).toBe(previous);
    expect(next.hasAttribute("aria-disabled")).toBe(false);
    const retry = screen.getByRole("button", { name: "Retry" });
    retry.focus();
    fireEvent.click(retry);
    await screen.findByText("Page 1 of 2");
    expect(vi.mocked(listChanges).mock.calls[3]).toEqual(vi.mocked(listChanges).mock.calls[2]);
    expect(listChanges).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, q: "Synthetic", changedTo: "27.2.1" }));
    expect((screen.getByLabelText("Device search") as HTMLInputElement).value).toBe("Synthetic");
    expect(screen.queryByText("Synthetic query unavailable.")).toBeNull();
    expect(document.activeElement).toBe(next);
    fireEvent.click(previous);
    expect(listChanges).toHaveBeenCalledTimes(4);
  });
  it("retries a first-page failure without guessing a page count", async () => {
    vi.mocked(listChanges).mockRejectedValueOnce(new TypeError("offline"));
    open("?q=Synthetic&changedTo=27.2.1");
    expect((await screen.findByRole("alert")).textContent).toContain(inventoryCopy.en.noResponse);
    const next = screen.getByRole("button", { name: "Next" });
    expect(next.getAttribute("aria-disabled")).toBe("true");
    const retry = screen.getByRole("button", { name: "Retry" });
    retry.focus();
    fireEvent.click(retry);
    await screen.findByText("Page 1 of 2");
    expect(vi.mocked(listChanges).mock.calls[1]).toEqual(vi.mocked(listChanges).mock.calls[0]);
    expect(document.activeElement).toBe(next);
    expect(next.hasAttribute("aria-disabled")).toBe(false);
  });
  it("shows an actionable API validation error without stale result rows or counts", async () => {
    vi.mocked(listChanges).mockRejectedValue(new ApiError(422, "Choose a section and field before filtering by Changed to."));
    open("?changedTo=27.2.1");
    await screen.findByText("Choose a section and field before filtering by Changed to.");
    expect(screen.queryByText(/matching changes/)).toBeNull();
    expect(screen.queryByText("Synthetic Mac")).toBeNull();
  });
  it("keeps u_ usernames and token-shaped text literal while editing the assigned-user draft", async () => {
    open(); await waitFor(() => expect(listChanges).toHaveBeenCalledTimes(1));
    const input = screen.getByLabelText("Assigned user contains") as HTMLInputElement;
    for (const character of "u_admin") {
      const value = input.value + character;
      fireEvent.change(input, { target: { value } });
      expect(input.value).toBe(value);
    }
    fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].user).toBe("u_admin"));
    expect(screen.getByText("Assigned user matching “u_admin”")).toBeTruthy();
    const appliedInput = screen.getByLabelText("Assigned user contains") as HTMLInputElement;
    const literal = "u_1234567890123456";
    fireEvent.change(appliedInput, { target: { value: literal } });
    expect(appliedInput.value).toBe(literal);
  });
  it("does not reuse another token's resolved name while the next query waits or fails", async () => {
    const previous = "u_0000000000000000", current = "u_1111111111111111";
    let rejectPending: (reason: Error) => void = () => {};
    const pending = new Promise<never>((_, reject) => { rejectPending = reject; });
    vi.mocked(listChanges).mockImplementation(async filters => filters.user === previous
      ? { items: [], total: 0, devicesTotal: 0, page: 1, pageSize: 50, userFilter: { token: previous, display: "Previous Person" } }
      : pending);
    render(<LocaleProvider><MemoryRouter initialEntries={[
      `/devices/changes?user=${current}`, `/devices/changes?user=${previous}`
    ]} initialIndex={1}><Navigation /><ChangesPage /></MemoryRouter></LocaleProvider>);
    await waitFor(() => expect((screen.getByLabelText("Assigned user contains") as HTMLInputElement).value).toBe("Previous Person"));
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].user).toBe(current));
    expect((screen.getByLabelText("Assigned user contains") as HTMLInputElement).value).toBe("Assigned user from shared link");
    rejectPending(new ApiError(503, "Synthetic query unavailable."));
    await screen.findByText("Synthetic query unavailable.");
    expect((screen.getByLabelText("Assigned user contains") as HTMLInputElement).value).toBe("Assigned user from shared link");
  });
  it("offers retry when the policy read fails", async () => {
    vi.mocked(getChangePolicy).mockRejectedValueOnce(new Error("offline"));
    open("?section=operating_system");
    fireEvent.click(await screen.findByRole("button", { name: "Retry field choices" }));
    await screen.findByRole("option", { name: "OS version" });
    expect(screen.queryByRole("button", { name: "Retry field choices" })).toBeNull();
  });
});

it.each([
  ["en", "Muted groups", "Group definitions"],
  ["de", "Stummgeschaltete Gruppen", "Gruppendefinitionen"]
])("labels mixed group settings in %s", async (locale, heading, definitions) => {
  localStorage.setItem("locale", locale);
  vi.mocked(getChangePolicy).mockResolvedValue({
    ...policy, sections: [{ section: "definition", fields: [{ ...policy.sections[0].fields[0], key: "definition.siteId", field: "siteId", label: "Group site" }] }],
    mutedGroups: ["978"], knownGroups: [{ id: "978", name: "Static rollout" }]
  });
  render(<LocaleProvider><ChangeTrackingPage /></LocaleProvider>);
  expect(await screen.findByRole("heading", { name: heading })).toBeTruthy();
  expect(screen.getByRole("heading", { name: definitions })).toBeTruthy();
  expect(screen.getByRole("checkbox", { name: /Static rollout/, checked: true })).toBeTruthy();
});

it("links What by the row's connection and identity, retaining the scope and artifact filter", async () => {
  const entry = { ...row, field: null, section: "extension_attributes", entryKind: "extension_attribute", entryLabel: "Rollout", entryIdentity: { definitionId: 5 } };
  const group = { ...entry, id: 871, mdmConnectionId: 8, section: "group_memberships", entryKind: "group_membership", entryLabel: "Group", entryIdentity: { groupId: "5" } };
  vi.mocked(listChanges).mockResolvedValue({ items: [entry, group, { ...entry, id: 872, entryIdentity: null, entryLabel: "Missing" }], total: 3, devicesTotal: 1, page: 1, pageSize: 50 });
  const scope = '{"rules":[{"field":"managed","value":"true"}]}';
  const query = "?" + new URLSearchParams({ deviceScope: scope });
  open(query);
  expect((await screen.findByRole("link", { name: "Rollout" })).getAttribute("href")).toBe("/devices/attributes/ea%3A7%3A5" + query);
  expect(screen.getByRole("link", { name: "Group" }).getAttribute("href")).toBe("/devices/groups/8/5" + query);
  expect(screen.getByText("Missing").closest("a")).toBeNull();
  fireEvent.click(screen.getByTitle(en.changes.filterTo("Rollout")));
  await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)?.[0].artifact).toBe("Rollout"));
});

it("qualifies retained membership edits and suppresses their unverified cause", async () => {
  const group = { ...row, field: null, section: "group_memberships", entryKind: "group_membership",
    entryIdentity: { groupId: "7" }, details: { criteriaChanged: false } };
  const items: DeviceChange[] = [
    { ...group, change: "added", membershipEditEvidence: "unverified_absence" },
    { ...group, id: 871, change: "removed", membershipEditEvidence: "unverified_absence" },
    { ...group, id: 872, change: "removed", membershipEditEvidence: "listed_both" },
    { ...group, id: 873, change: "added", entryIdentity: { groupId: null }, membershipEditEvidence: "unidentified" }
  ];
  vi.mocked(listChanges).mockResolvedValue({ items, total: items.length, devicesTotal: 1, page: 1, pageSize: 50 });
  open();
  expect(await screen.findByRole("cell", { name: en.changes.recordedAddition + " " + en.changes.previousMembershipUnknown })).toBeTruthy();
  expect(screen.getByRole("cell", { name: en.changes.recordedRemoval + " " + en.changes.currentMembershipUnknown })).toBeTruthy();
  expect(screen.getByRole("cell", { name: en.changes.recordedRemoval + " " + en.changes.listedBoth })).toBeTruthy();
  expect(screen.getByRole("cell", { name: en.changes.recordedAddition + " " + en.changes.unidentifiedGroup })).toBeTruthy();
  expect(screen.queryByText(en.changes.deviceDrifted)).toBeNull();
});

it("opens a Change from the keyboard using the recorded row ID", async () => {
  const ask = vi.fn();
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/changes?changedTo=27.2.1"]}>
    <ExplainMenuProvider aiAvailable={false} onExplain={ask}><ChangesPage /></ExplainMenuProvider></MemoryRouter></LocaleProvider>);
  const marked = (await screen.findByText("Synthetic Mac")).closest("tr")!;
  const opener = marked.querySelector("button[data-explain-ask]")!;
  fireEvent.keyDown(opener, { key: "F10", shiftKey: true });
  fireEvent.click(screen.getByRole("menuitem"));
  expect(ask).toHaveBeenCalledWith({ kind: "change", subject: { changeId: 870 } }, opener);
});

it("narrows a scoped change to its external subject on the same connection and restores the page", async () => {
  const deviceScope = JSON.stringify({ match: "all", connectionId: 7, rules: [] });
  const query = new URLSearchParams({ deviceScope, changedTo: "27.2.1", page: "2" });
  open("?" + query);
  fireEvent.click(await screen.findByRole("button", { name: "Synthetic Mac" }));
  const selected = { connectionId: 7, subjectKind: "computer", subjectId: "42", deviceScope, changedTo: "27.2.1", page: 1 };
  const request = () => vi.mocked(listChanges).mock.calls.at(-1)![0];
  await waitFor(() => expect(request()).toMatchObject(selected));
  fireEvent.click(screen.getByText("Back"));
  await waitFor(() => expect(request()).toMatchObject({ deviceScope, page: 2, subjectId: undefined }));
  fireEvent.click(screen.getByText("Forward"));
  await waitFor(() => expect(request()).toMatchObject(selected));
});

it("keeps the way back to the opened results through a name rewrite, a section, an example, a prompt answer and Clear", async () => {
  vi.mocked(getPromptStatus).mockResolvedValue({ available: true, reason: null, providers: [{ provider: "apple_fm", model: "system" }] });
  vi.mocked(askPrompt).mockResolvedValue({ outcome: "applied", unsupported: null, repairs: [], widening: [], summary: null,
    filters: { q: null, artifact: null, level: null, section: "applications", change: "added", model: null, osVersion: null,
      department: null, managed: null, departmentName: null, since: null },
    provider: "apple_fm", model: "system", destination: "http://host.docker.internal:1976", latencyMs: 412, error: null });
  vi.mocked(listChanges).mockImplementation(async (filters: ChangeFilters) => ({ items: [], total: 0, devicesTotal: 0, page: 1, pageSize: 50,
    userFilter: filters.user ? { token: "u_1111111111111111", display: "Synthetic Person" } : null }));
  const results = { pathname: "/devices", search: "?q=Mac&page=2" };
  render(<LocaleProvider><MemoryRouter initialEntries={[{ pathname: "/devices/changes", search: "?user=Synthetic", state: { inventoryResults: results } }]}>
    <Navigation /><ChangesPage /></MemoryRouter></LocaleProvider>);
  const back = () => screen.queryByRole("link", { name: inventoryCopy.en.results })?.getAttribute("href");
  // The typed name resolves to one person, and the address bar takes the token in its place.
  await waitFor(() => expect(screen.getByTestId("query").textContent).toBe("?user=u_1111111111111111"));
  expect(back()).toBe("/devices?q=Mac&page=2");
  fireEvent.change(screen.getByLabelText("Section"), { target: { value: "applications" } });
  await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].section).toBe("applications"));
  expect(back()).toBe("/devices?q=Mac&page=2");
  fireEvent.click(screen.getByRole("button", { name: "Example: OS changed to 27.2.1" }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].changedTo).toBe("27.2.1"));
  expect(back()).toBe("/devices?q=Mac&page=2");
  // An answer from the prompt bar moves the filters the way a hand-set one does.
  fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "List new application installs" } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0]).toMatchObject({ section: "applications", change: "added" }));
  expect(back()).toBe("/devices?q=Mac&page=2");
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  await waitFor(() => expect(screen.getByTestId("query").textContent).toBe(""));
  expect(back()).toBe("/devices?q=Mac&page=2");
});

it.each([
  ["keeps a Connection filter the operator set before choosing a subject", "?connectionId=7&changedTo=27.2.1", 7],
  ["takes away a connection the subject brought", "?changedTo=27.2.1", undefined]
])("%s", async (_name, search, kept) => {
  // Opened from a Mac's page, so both moves have to keep "Back to results" with them.
  open(search, { inventoryResults: { pathname: "/devices", search: "?q=Mac&page=2" } });
  const back = () => screen.queryByRole("link", { name: inventoryCopy.en.results })?.getAttribute("href");
  const request = () => vi.mocked(listChanges).mock.calls.at(-1)![0];
  fireEvent.click(await screen.findByRole("button", { name: "Synthetic Mac" }));
  await waitFor(() => expect(request()).toMatchObject({ connectionId: 7, subjectKind: "computer", subjectId: "42" }));
  expect(back()).toBe("/devices?q=Mac&page=2");
  fireEvent.click(await screen.findByRole("button", { name: new RegExp("^" + en.changes.subjectChip("Synthetic Mac")) }));
  await waitFor(() => expect(request().subjectId).toBeUndefined());
  expect(request()).toMatchObject({ connectionId: kept, subjectKind: undefined, changedTo: "27.2.1" });
  expect(back()).toBe("/devices?q=Mac&page=2");
});

it("keeps the history filters open while their last applied value is cleared", async () => {
  open("?department=870");
  const details = screen.getByText(inventoryCopy.en.historyFilters).closest("details")!;
  expect(details.open).toBe(true);
  fireEvent.change(screen.getByLabelText("Department ID"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply field, time and device filters" }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].department).toBeUndefined());
  expect(details.open).toBe(true);
});

it("shows the device filter once, and its × takes it off", async () => {
  const deviceScope = JSON.stringify({ match: "all", rules: [{ field: "managed", value: "true" }] });
  open("?" + new URLSearchParams({ deviceScope, changedTo: "27.2.1" }));
  await screen.findByText("51 matching changes · 3 distinct devices");
  expect(screen.getAllByText(en.scopeBar.title)).toHaveLength(1);
  const clearScope = screen.getByRole("button", { name: en.scopeBar.clear });
  clearScope.focus();
  fireEvent.click(clearScope);
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Apply" }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.calls.at(-1)![0].deviceScope).toBeUndefined());
  expect(screen.queryByText(en.scopeBar.title)).toBeNull();
  expect(vi.mocked(listChanges).mock.calls.at(-1)![0].changedTo).toBe("27.2.1");
});

const finance = {
  q: null, artifact: null, level: null, section: null, change: null, model: null, osVersion: null,
  department: "5", connectionId: 7, managed: null, departmentName: "Finance", since: null
};
function departmentQuestion(outcome: "applied" | "proposed" = "applied") {
  vi.mocked(getChangePolicy).mockResolvedValue({ ...policy, knownDepartments: [
    { connectionId: 7, id: "5", name: "Finance" }, { connectionId: 8, id: "5", name: "Sales" }
  ] });
  vi.mocked(getPromptStatus).mockResolvedValue({ available: true, reason: null, providers: [{ provider: "apple_fm", model: "system" }] });
  vi.mocked(askPrompt).mockResolvedValue(departmentReply(finance, outcome));
}
async function askFinance(words = en.changes.prompt) {
  fireEvent.change(await screen.findByLabelText(words.label), { target: { value: "which apps changed in Finance" } });
  fireEvent.click(screen.getByRole("button", { name: words.ask }));
}
it.each(["en", "de"] as const)("applies the department pair and labels it on the right server in %s", async locale => {
  localStorage.setItem("locale", locale);
  const tc = (locale === "de" ? de : en).changes;
  departmentQuestion();
  open();
  await askFinance(tc.prompt);
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 7, department: "5" }));
  expect(screen.getByTestId("query").textContent).toContain("connectionId=7");
  expect(screen.getByTestId("query").textContent).toContain("department=5");
  expect(screen.getByText(tc.hiddenChips.departmentNamed("Finance"))).toBeTruthy();
  expect(screen.getByText(tc.prompt.readbackDepartmentNamed("Finance") + ", " + tc.historical.connection + " 7", { exact: false })).toBeTruthy();
  expect(screen.queryByText(/Sales/)).toBeNull();
  fireEvent.change(screen.getByLabelText(tc.historical.connection), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: tc.historical.apply }));
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 7, department: "5" });
});

it("leaves an existing connection intact when the department belongs elsewhere", async () => {
  departmentQuestion();
  open("?connectionId=8&department=5");
  expect(await screen.findByText(en.changes.hiddenChips.departmentNamed("Sales"))).toBeTruthy();
  await askFinance();
  await screen.findByText(/department conflicts/);
  expect(screen.getByTestId("query").textContent).toBe("?connectionId=8&department=5");
  expect(listChanges).toHaveBeenCalledTimes(1);
});

it.each([
  { outcome: "applied", scope: { rules: [{ field: "managed", value: "true" }] } },
  { outcome: "proposed", scope: { connectionId: 7, mode: "smart_group", rules: [{ field: "site", value: "West" }] } }
] as const)("replaces other current-device conditions with the $outcome department answer", async ({ outcome, scope }) => {
  departmentQuestion(outcome);
  const deviceScope = JSON.stringify(scope);
  open("?" + new URLSearchParams({ deviceScope }));
  await askFinance();
  if (outcome === "proposed") fireEvent.click(await screen.findByRole("button", { name: en.changes.prompt.applyProposal }));
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Finance"));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 7, department: "5", deviceScope: undefined }));
  expect(screen.getByTestId("query").textContent).not.toContain("deviceScope");
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: undefined, department: undefined, deviceScope }));
});

it("leaves the whole device filter intact when its selected connection conflicts", async () => {
  departmentQuestion();
  const deviceScope = JSON.stringify({ connectionId: 8, rules: [{ field: "managed", value: "true" }] });
  const search = "?" + new URLSearchParams({ deviceScope });
  open(search);
  await askFinance();
  await screen.findByText(/department conflicts/);
  expect(screen.getByTestId("query").textContent).toBe(search);
  expect(listChanges).toHaveBeenCalledTimes(1);
});

it("checks the connection again when applying a pending department proposal", async () => {
  departmentQuestion("proposed");
  open();
  await askFinance();
  const apply = await screen.findByRole("button", { name: en.changes.prompt.applyProposal });
  fireEvent.change(screen.getByLabelText(en.changes.historical.connection), { target: { value: "8" } });
  fireEvent.click(screen.getByRole("button", { name: en.changes.historical.apply }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0].connectionId).toBe(8));
  fireEvent.click(apply);
  await screen.findByText(/department conflicts/);
  expect(screen.getByTestId("query").textContent).toBe("?connectionId=8");
});

it("keeps the paired department when removing a subject from a copied URL", async () => {
  departmentQuestion();
  open("?changedTo=27.2.1&department=5&connectionId=7&subjectKind=computer&subjectId=42");
  fireEvent.click(await screen.findByRole("button", { name: new RegExp("^" + en.changes.subjectChip("Synthetic Mac")) }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ subjectId: undefined, department: "5", connectionId: 7 }));
});

it.each(["?department=5", "?department=5&connectionId=9"])("never borrows a catalog name for %s", async search => {
  vi.mocked(getChangePolicy).mockResolvedValue({ ...policy, knownDepartments: [
    { connectionId: 7, id: "5", name: "Finance" }, { id: "5", name: "Finance" }
  ] });
  open(search);
  await screen.findByRole("option", { name: "Operating system" });
  expect(screen.getByText(en.changes.hiddenChips.department("5"))).toBeTruthy();
  expect(screen.queryByText(/Finance/)).toBeNull();
});

const sales = { ...finance, connectionId: 8, departmentName: "Sales" };
function departmentReply(filters = finance, outcome: PromptResult["outcome"] = "applied"): PromptResult {
  return { outcome, unsupported: null, repairs: [], widening: [], summary: null,
    filters, provider: "apple_fm", model: "system", destination: "local", latencyMs: 412, error: null };
}
async function askSales(outcome: "applied" | "proposed" = "applied") {
  vi.mocked(askPrompt).mockResolvedValueOnce(departmentReply(sales, outcome));
  fireEvent.change(await screen.findByLabelText("Prompt"), { target: { value: "which apps changed in Sales" } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
}

it.each(["applied", "proposed"] as const)("replaces a previous department answer on another connection (%s)", async outcome => {
  departmentQuestion();
  open();
  await askFinance();
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Finance"));
  await askSales(outcome);
  if (outcome === "proposed") fireEvent.click(await screen.findByRole("button", { name: en.changes.prompt.applyProposal }));
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Sales"));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 8, department: "5" }));
  expect(screen.queryByText(/department conflicts/)).toBeNull();
});

it("replaces a connection supplied only by a Mac when asking about another department", async () => {
  departmentQuestion();
  open("?changedTo=27.2.1");
  fireEvent.click(await screen.findByRole("button", { name: "Synthetic Mac" }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 7, subjectId: "42" }));
  await askSales();
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Sales"));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 8, department: "5", subjectId: undefined }));
});

it("checks the selection when applying a proposal after an in-flight connection change", async () => {
  departmentQuestion();
  let finish!: () => void;
  vi.mocked(askPrompt).mockReturnValueOnce(new Promise(resolve => {
    finish = () => resolve(departmentReply(finance, "proposed"));
  }));
  open("?connectionId=8");
  await askFinance();
  fireEvent.change(screen.getByLabelText(en.changes.historical.connection), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: en.changes.historical.apply }));
  await waitFor(() => expect(screen.getByTestId("query").textContent).toBe(""));
  await act(async () => finish());
  fireEvent.click(await screen.findByRole("button", { name: en.changes.prompt.applyProposal }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 7, department: "5" }));
  expect(askPrompt).toHaveBeenCalledTimes(1);
});

it.each([true, false])("restores the right department scope after removing a Mac (department added on Mac: %s)", async addedOnMac => {
  departmentQuestion();
  open("?section=operating_system&field=version&changedTo=27.2.1" + (addedOnMac ? "" : "&department=5"));
  fireEvent.click(await screen.findByRole("button", { name: "Synthetic Mac" }));
  const latest = () => vi.mocked(listChanges).mock.lastCall?.[0];
  await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, subjectId: "42" }));
  if (addedOnMac) {
    fireEvent.change(screen.getByLabelText(en.changes.historical.department), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: en.changes.historical.apply }));
    await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, department: "5" }));
  }
  fireEvent.click(await screen.findByRole("button", { name: new RegExp("^" + en.changes.subjectChip("Synthetic Mac")) }));
  await waitFor(() => expect(latest()?.subjectId).toBeUndefined());
  expect(latest()).toMatchObject({ connectionId: addedOnMac ? 7 : undefined, department: "5" });
});

it.each([
  { edit: "only OS version", department: "5", connectionId: undefined },
  { edit: "a different department", department: "6", connectionId: 7 }
])("restores the right scope after editing $edit on a Mac and removing it", async ({ department, connectionId }) => {
  departmentQuestion();
  open("?section=operating_system&field=version&changedTo=27.2.1&department=5");
  fireEvent.click(await screen.findByRole("button", { name: "Synthetic Mac" }));
  const latest = () => vi.mocked(listChanges).mock.lastCall?.[0];
  await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, subjectId: "42" }));
  const words = en.changes.historical;
  fireEvent.change(screen.getByLabelText(words.osVersion), { target: { value: "27.2" } });
  if (department !== "5") fireEvent.change(screen.getByLabelText(words.department), { target: { value: department } });
  fireEvent.click(screen.getByRole("button", { name: words.apply }));
  await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, department, osVersion: "27.2" }));
  fireEvent.click(await screen.findByRole("button", { name: new RegExp("^" + en.changes.subjectChip("Synthetic Mac")) }));
  await waitFor(() => expect(latest()?.subjectId).toBeUndefined());
  expect(latest()).toMatchObject({ connectionId, department, osVersion: "27.2" });
});

it.each(["OS version", "example"])("allows another department answer after applying only the %s", async edit => {
  departmentQuestion();
  open();
  await askFinance();
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Finance"));
  const words = en.changes.historical;
  if (edit === "OS version") fireEvent.change(screen.getByLabelText(words.osVersion), { target: { value: "27.2" } });
  fireEvent.click(screen.getByRole("button", { name: edit === "OS version" ? words.apply : words.example }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject(
    edit === "OS version" ? { osVersion: "27.2" } : { changedTo: "27.2.1" }));
  await askSales();
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Sales"));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 8, department: "5" }));
});

it("protects a changed department until Back restores the prompt's original connection", async () => {
  departmentQuestion();
  open();
  await askFinance();
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Finance"));
  const words = en.changes.historical;
  fireEvent.change(screen.getByLabelText(words.department), { target: { value: "6" } });
  fireEvent.click(screen.getByRole("button", { name: words.apply }));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 7, department: "6" }));
  await askSales();
  await screen.findByText(/department conflicts/);
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Finance"));
  await askSales();
  await screen.findByText(en.changes.hiddenChips.departmentNamed("Sales"));
  await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0]).toMatchObject({ connectionId: 8, department: "5" }));
});

it.each(["prompt", "subject"])("keeps an operator's connection protected after a matching %s", async move => {
  departmentQuestion();
  open("?connectionId=7&changedTo=27.2.1");
  if (move === "prompt") {
    await askFinance();
    await screen.findByText(en.changes.hiddenChips.departmentNamed("Finance"));
  } else {
    fireEvent.click(await screen.findByRole("button", { name: "Synthetic Mac" }));
    await waitFor(() => expect(vi.mocked(listChanges).mock.lastCall?.[0].subjectId).toBe("42"));
  }
  const before = screen.getByTestId("query").textContent;
  await askSales();
  await screen.findByText(/department conflicts/);
  expect(screen.getByTestId("query").textContent).toBe(before);
});

it.each(["chip", "form", "chosen", "Mac first", "department first"] as const)(
  "drops only a connection introduced by the department answer (%s)", async path => {
    departmentQuestion();
    const latest = () => vi.mocked(listChanges).mock.lastCall?.[0];
    const mac = () => screen.findByRole("button", { name: new RegExp("^" + en.changes.subjectChip("Synthetic Mac")) });
    open(path === "chosen" ? "?connectionId=7" : "");
    await askFinance();
    await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, department: "5" }));
    if (path === "Mac first" || path === "department first") {
      fireEvent.click(screen.getByRole("button", { name: en.changes.historical.example }));
      fireEvent.click(await screen.findByRole("button", { name: "Synthetic Mac" }));
      await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, department: "5", subjectId: "42" }));
      if (path === "Mac first") {
        fireEvent.click(await mac());
        await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, department: "5", subjectId: undefined }));
      }
    }
    if (path === "form") {
      fireEvent.change(screen.getByLabelText(en.changes.historical.department), { target: { value: "" } });
      fireEvent.click(screen.getByRole("button", { name: en.changes.historical.apply }));
    } else {
      fireEvent.click(screen.getByText(en.changes.hiddenChips.departmentNamed("Finance")));
    }
    if (path === "department first") {
      await waitFor(() => expect(latest()).toMatchObject({ connectionId: 7, department: undefined, subjectId: "42" }));
      fireEvent.click(await mac());
    }
    await waitFor(() => expect(latest()).toMatchObject({
      connectionId: path === "chosen" ? 7 : undefined, department: undefined, subjectId: undefined
    }));
  }
);
