// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { useHasPermission } from "@/features/auth/store";
import { ApplicationRecordPage } from "./ApplicationRecordPage";

vi.mock("@/features/auth/store", () => ({ useHasPermission: vi.fn() }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); localStorage.removeItem("locale"); });

const deviceScope = JSON.stringify({ connectionId: 7, rules: [] });
const build = {
  id: 1, name: "Editor.app", bundleId: "com.example.editor", appHash: "editor", versionHash: "build", version: "3.1",
  firstSeenAt: null, lastSeenAt: null, jamfTitleIds: [], jamfTitles: [], patchState: null, deviceCount: 2,
  vuln: { assessment: "off" }, vulnUpdate: null
};

function open(response: Response, mayRead = true) {
  vi.mocked(useHasPermission).mockReturnValue(mayRead);
  const fetch = vi.fn<(url: string) => Promise<Response>>().mockResolvedValue(response);
  vi.stubGlobal("fetch", fetch);
  const query = new URLSearchParams({ deviceScope, q: "Editor" });
  render(<MemoryRouter initialEntries={["/devices/applications/editor?" + query]}>
    <LocaleProvider><Routes><Route path="/devices/applications/:appHash" element={<ApplicationRecordPage />} /></Routes></LocaleProvider>
  </MemoryRouter>);
  return fetch;
}

it("uses the counted device filter on both the catalog read and the two carrier links", async () => {
  const fetch = open(Response.json({ items: [build], corpusAsOf: null }));
  await screen.findByRole("heading", { name: build.name });
  expect(screen.getByText(/Patch availability unknown/)).toBeTruthy();
  const request = new URL(fetch.mock.calls[0][0], location.origin);
  expect(request.searchParams.get("deviceScope")).toBe(deviceScope);
  expect(request.searchParams.get("appHash")).toBe(build.appHash);
  expect(request.searchParams.has("q")).toBe(false);
  for (const [name, hash] of [[en.applications.record.allCarriers, null], [en.applications.record.carriers, "build"]] as const) {
    const url = new URL((screen.getByRole("link", { name }) as HTMLAnchorElement).href);
    expect(url.pathname).toBe("/devices");
    expect(url.searchParams.get("deviceScope")).toBe(deviceScope);
    expect(url.searchParams.get("appHash")).toBe(build.appHash);
    expect(url.searchParams.get("versionHash")).toBe(hash);
  }
});

it("does not offer device links without the device read permission", async () => {
  open(Response.json({ items: [build], corpusAsOf: null }), false);
  await screen.findByRole("heading", { name: build.name });
  expect(screen.queryByRole("link", { name: en.applications.record.allCarriers })).toBeNull();
  expect(screen.queryByRole("link", { name: en.applications.record.carriers })).toBeNull();
});

it("distinguishes a scoped empty answer from a failed read", async () => {
  open(Response.json({ items: [], corpusAsOf: null }));
  expect(await screen.findByText(/No builds.*matching Macs/)).toBeTruthy();
  cleanup();
  open(Response.json({}, { status: 500 }));
  expect(await screen.findByText(en.applications.record.errorLoading)).toBeTruthy();
  expect(screen.queryByText(/No builds.*matching Macs/)).toBeNull();
});

function serve(answer: (url: URL) => Response, search = new URLSearchParams({ deviceScope })) {
  vi.mocked(useHasPermission).mockReturnValue(true);
  const fetch = vi.fn(async (input: string) => answer(new URL(input, location.origin)));
  vi.stubGlobal("fetch", fetch);
  render(<MemoryRouter initialEntries={["/devices/applications/editor?" + search]}>
    <LocaleProvider><Routes><Route path="/devices/applications/:appHash" element={<ApplicationRecordPage />} /></Routes></LocaleProvider>
  </MemoryRouter>);
  return fetch;
}
const title = (id: string, name: string, versions: string[]) => ({
  id, name, publisher: null, appName: null, appNameSource: null, bundleId: null, currentVersion: versions[0],
  lastModified: "2026-12-01T00:00:00Z", syncedAt: "2026-12-01T00:00:00Z", deviceCount: 0, devicesOnLatest: 0, devicesBehind: 0,
  patches: versions.map(version => ({ version, releaseDate: "2026-12-01" })), requirements: [],
  versionDeviceCounts: {}, versionVulns: {}, corpusAsOf: null, policy: null
});

it("compares the Jamf titles it read and names, with the next check, each one it could not", async () => {
  const matched = { ...build, jamfTitleIds: ["41", "42"], jamfTitles: [{ id: "41", name: "Editor" }, { id: "42", name: "Editor Beta" }] };
  serve(url => url.pathname.endsWith("/catalog") ? Response.json({ items: [matched], corpusAsOf: null })
    : url.pathname.endsWith("/jamf-patch/titles/41") ? Response.json(title("41", "Editor", ["3.2", "3.1"]))
    : Response.json({ detail: "Synthetic failure" }, { status: 500 }));
  const words = en.applications.record;
  expect(await screen.findByText(words.titlesUnread(1), { exact: false })).toBeTruthy();
  const scoped = "?" + new URLSearchParams({ deviceScope });
  expect(screen.getByRole("link", { name: "Editor Beta (42)" }).getAttribute("href")).toBe("/devices/applications/jamf-patch/42" + scoped);
  expect(screen.getByText("Open the title to read it again. If it fails there too, follow troubleshooting.md §6 step 8.")).toBeTruthy();
  // The title that was read is still compared: Jamf lists 3.2, and no matching Mac runs it.
  expect(screen.getByRole("cell", { name: "3.2" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Editor" }).getAttribute("href")).toBe("/devices/applications/jamf-patch/41" + scoped);
});

it.each([
  ["en", "Every version Jamf lists for the other title is running somewhere in the fleet.", en.applications.record.unlistedAllCarried(1),
    "Open the title to read it again. If it fails there too, follow troubleshooting.md §6 step 8."],
  ["de", "Jede Version, die Jamf für den anderen Titel listet, läuft irgendwo in der Flotte.", de.applications.record.unlistedAllCarried(1),
    "Öffnen Sie den Titel, um ihn erneut zu lesen. Schlägt das auch dort fehl, folgen Sie troubleshooting.md §6 Schritt 8."],
])("says the title it read is all carried without calling it this title under one it could not read (%s)", async (locale, said, misread, check) => {
  localStorage.setItem("locale", locale);
  const matched = { ...build, jamfTitleIds: ["41", "42"], jamfTitles: [{ id: "41", name: "Editor" }, { id: "42", name: "Editor Beta" }] };
  serve(url => url.pathname.endsWith("/catalog") ? Response.json({ items: [matched], corpusAsOf: null })
    : url.pathname.endsWith("/jamf-patch/titles/41") ? Response.json(title("41", "Editor", ["3.1"]))
    : Response.json({ detail: "Synthetic failure" }, { status: 500 }));
  expect(await screen.findByRole("link", { name: "Editor Beta (42)" })).toBeTruthy();
  expect(screen.getByText(said)).toBeTruthy();
  expect(screen.queryByText(misread)).toBeNull();
  expect(screen.getByText(check)).toBeTruthy();
});

it.each([
  ["en", "Every version Jamf lists for this title is running somewhere in the fleet."],
  ["de", "Jede Version, die Jamf für diesen Titel listet, läuft irgendwo in der Flotte."],
])("says this title when it read the only one and every version it lists is carried (%s)", async (locale, said) => {
  localStorage.setItem("locale", locale);
  const matched = { ...build, jamfTitleIds: ["41"], jamfTitles: [{ id: "41", name: "Editor" }] };
  serve(url => url.pathname.endsWith("/catalog") ? Response.json({ items: [matched], corpusAsOf: null })
    : url.pathname.endsWith("/jamf-patch/titles/41") ? Response.json(title("41", "Editor", ["3.1"]))
    : Response.json({ detail: "Not found" }, { status: 404 }));
  expect(await screen.findByText(said)).toBeTruthy();
  // Nothing went unread, so there is no other title to speak of.
  expect(screen.queryByText(/other title|anderen Titel/)).toBeNull();
  expect(screen.queryByText(/could not be read|nicht gelesen werden/)).toBeNull();
});

it.each([
  ["en", "2 Jamf titles could not be read", "Open each title to read it again. If that fails there too, follow troubleshooting.md §6 step 8."],
  ["de", "2 Jamf-Titel konnten nicht gelesen werden",
    "Öffnen Sie jeden Titel, um ihn erneut zu lesen. Schlägt das auch dort fehl, folgen Sie troubleshooting.md §6 Schritt 8."],
])("asks for each title to be opened when several could not be read (%s)", async (locale, unread, check) => {
  localStorage.setItem("locale", locale);
  const matched = { ...build, jamfTitleIds: ["41", "42"], jamfTitles: [{ id: "41", name: "Editor" }, { id: "42", name: "Editor Beta" }] };
  serve(url => url.pathname.endsWith("/catalog") ? Response.json({ items: [matched], corpusAsOf: null })
    : Response.json({ detail: "Synthetic failure" }, { status: 500 }));
  expect(await screen.findByRole("link", { name: "Editor Beta (42)" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Editor (41)" })).toBeTruthy();
  expect(screen.getByText(unread, { exact: false })).toBeTruthy();
  expect(screen.getByText(check)).toBeTruthy();
});

it("names an unread title by its ID when the catalog has no name for it, and claims nothing about the rest", async () => {
  serve(url => url.pathname.endsWith("/catalog") ? Response.json({ items: [{ ...build, jamfTitleIds: ["42"], jamfTitles: [] }], corpusAsOf: null })
    : Response.json({ detail: "Patch title not found" }, { status: 404 }));
  expect(await screen.findByRole("link", { name: "42" })).toBeTruthy();
  expect(screen.getByText(en.applications.record.titlesUnread(1), { exact: false })).toBeTruthy();
  expect(screen.queryByText(/Every version Jamf lists/)).toBeNull();
});

it.each([
  [[null], /Patch availability unknown/],
  [[true, false, null], /1 of 2 checked builds have a patch/],
  [[true, false], /1 with a patch available/]
])("counts only the builds Jamf checked: %j", async (answers, sentence) => {
  const rows = answers.map((patchAvailable, index) => ({ ...build, id: index + 1, version: `3.${index}`, versionHash: `b${index}`, patchAvailable }));
  serve(() => Response.json({ items: rows, corpusAsOf: null }));
  expect(await screen.findByText(sentence)).toBeTruthy();
});

it("refuses an empty device filter before reading anything", () => {
  const fetch = serve(() => Response.json({ items: [build], corpusAsOf: null }), new URLSearchParams({ deviceScope: "" }));
  expect(screen.getByRole("alert").textContent).toBe(en.scopeBar.invalid);
  expect(fetch).not.toHaveBeenCalled();
});
