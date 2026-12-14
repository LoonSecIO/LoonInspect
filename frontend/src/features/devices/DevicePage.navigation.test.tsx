// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { BrowserRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { DevicePage } from "./DevicePage";
import { DevicesPage } from "./DevicesPage";
import { inventoryCopy } from "./inventoryCopy";

vi.mock("@/config/api", async (load) => ({ ...await load<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); window.history.replaceState(null, "", "/"); });

const c = inventoryCopy.en;
const mac = { id: 1, externalId: "23", platform: "macos", mdmProvider: "jamf", mdmConnectionId: 7, hostname: "Synthetic Mac",
  serialNumber: "SYNTHETIC1", osVersion: "15.4.1", site: null, managed: true, supervised: true, building: null, department: null,
  buildingId: null, departmentId: null, lastSeenAt: null, lastInventoryAt: null, lastCheckIn: null, departedAt: null };

function serve() {
  vi.mocked(apiRequest).mockImplementation(async (path: string) => {
    if (path.startsWith("/devices?")) return { items: [mac], total: 120, corpusAsOf: null };
    if (path === "/devices/1") return { ...mac, corpusAsOf: null, apps: [], extensionAttributes: [] };
    if (path === "/devices/1/observation") return { observed: false, observedAt: null, groups: [], sections: [] };
    if (path.startsWith("/changes?")) return { items: [], total: 0, devicesTotal: 0, page: 1, pageSize: 25 };
    if (path.startsWith("/application-patch-plans/scope-options")) return { devices: 1, connections: [], groups: [], attributes: [] };
    return { sections: [], entries: [] };
  });
}

function app() {
  return render(<LocaleProvider><BrowserRouter><Routes>
    <Route path="/devices" element={<DevicesPage />} />
    <Route path="/devices/:deviceId" element={<DevicePage />} />
  </Routes></BrowserRouter></LocaleProvider>);
}

it("goes list → Mac → each device section → Back to results, and lands on the page it left", async () => {
  serve();
  const list = "/devices?" + new URLSearchParams({ deviceScope: JSON.stringify({ match: "all", connectionId: 7, rules: [] }), q: "Synthetic", page: "2" });
  window.history.replaceState(null, "", list);
  app();
  fireEvent.click(await screen.findByRole("link", { name: mac.hostname }));
  await screen.findByRole("heading", { name: mac.hostname });
  expect(screen.getByRole("link", { name: c.results }).getAttribute("href")).toBe(list);

  // A section link moves to its section, not through a history entry of its own: a
  // fragment navigation would carry no router state, and the link back would lose the page.
  const entries = window.history.length;
  for (const link of within(screen.getByRole("navigation", { name: c.record })).getAllByRole("link")) {
    fireEvent.click(link);
    await act(() => new Promise(resolve => setTimeout(resolve, 0)));
    expect(document.activeElement?.id).toBe(link.getAttribute("href")!.slice(1));
    expect(screen.getByRole("link", { name: c.results }).getAttribute("href")).toBe(list);
  }
  expect(window.history.length).toBe(entries);
  // The ledger link names the block it opens, and opens it.
  expect((document.getElementById("device-ledger")!.firstElementChild as HTMLDetailsElement).open).toBe(true);
  expect(screen.getByRole("link", { name: `${en.devices.detail.observation.groupsHeading} · ${en.devices.detail.observation.heading}` })).toBeTruthy();

  fireEvent.click(screen.getByRole("link", { name: c.results }));
  await screen.findByRole("link", { name: mac.hostname });
  expect(window.location.pathname + window.location.search).toBe(list);
  const asked = () => vi.mocked(apiRequest).mock.calls.map(([path]) => String(path)).filter(path => path.startsWith("/devices?"));
  await waitFor(() => expect(asked()).toHaveLength(2));
  expect(asked()[1]).toBe(asked()[0]);
  expect(Object.fromEntries(new URLSearchParams(asked()[1].split("?")[1]))).toMatchObject({ q: "Synthetic", page: "2" });
});

it("leaves a modified click on a section link to the browser", async () => {
  serve();
  window.history.replaceState(null, "", "/devices/1");
  app();
  await screen.findByRole("heading", { name: mac.hostname });
  const link = within(screen.getByRole("navigation", { name: c.record })).getAllByRole("link")[0];
  // Read after the page's own handler, then stopped, so jsdom opens no other document.
  const prevented: boolean[] = [];
  const record = (event: MouseEvent) => { prevented.push(event.defaultPrevented); event.preventDefault(); };
  document.addEventListener("click", record);
  try {
    fireEvent.click(link, { metaKey: true });
    expect(document.activeElement?.id).not.toBe("device-apps");
    fireEvent.click(link);
    expect(document.activeElement?.id).toBe("device-apps");
  } finally {
    document.removeEventListener("click", record);
  }
  expect(prevented).toEqual([false, true]);
});

it("words the section cards for a Mac nothing assesses and no connection scopes", async () => {
  const editor = { id: 5, name: "Editor.app", bundleId: "com.example.editor", version: "3.1", shortVersion: null, appHash: "editor",
    versionHash: "build", isCompliant: null, patchAvailable: null, patchAvailableSince: null, lastPatchCheckAt: null, jamfTitleIds: null,
    patchState: null, thisVersionSeen: null, latestVersion: null, latestReleasedAt: null, releasesMissed: null, jamfTitles: [],
    eaAssumed: null, referenceTitleId: null, sentenceTitleId: null, daysSincePatchAvailable: null, vuln: { assessment: "off" }, vulnUpdate: null };
  vi.mocked(apiRequest).mockImplementation(async (path: string) => path === "/devices/1"
    ? { ...mac, mdmConnectionId: null, corpusAsOf: null, apps: [editor], extensionAttributes: [] }
    : { sections: [], entries: [] });
  window.history.replaceState(null, "", "/devices/1");
  app();
  const cards = within(await screen.findByRole("navigation", { name: c.record }));
  // The not-assessed state by the name the banner and the runbook use, with where to look.
  expect(cards.getByText(`${en.vulnerabilities.corpusHeadingNone}. ${c.corpusCheck}`)).toBeTruthy();
  expect(cards.getByText(en.devices.detail.changes.noConnection)).toBeTruthy();
  expect(cards.queryByText(en.devices.detail.changes.loading)).toBeNull();
});
