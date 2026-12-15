// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";
import { apiRequest } from "@/config/api";
import { useHasPermission } from "@/features/auth/store";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { CollectionsPanel } from "./CollectionsPanel";
import { ObjectTracking } from "./ObjectTracking";
import type { Coverage, TrackedObject, TrackingSettings } from "./tracking";
import type { MdmConnection } from "./types";

vi.mock("@/config/api", async importOriginal => ({ ...(await importOriginal<typeof import("@/config/api")>()), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: vi.fn() }));

const request = vi.mocked(apiRequest);
const path = "/mdm/connections/8/tracking";
const initial: TrackingSettings = {
  profileScope: false, profileTypes: false, scripts: false, blueprints: false,
  region: null, environmentId: null, clientId: null, hasSecret: false, coverage: {}
};
const platform = {
  region: "eu", environmentId: "11111111-2222-3333-4444-555555555555", clientId: "sample-client",
  blueprints: true, hasSecret: true
};
const complete: Coverage = { state: "complete", checkedAt: "2025-03-01T17:00:00Z", discovered: 1, observed: 1, reason: null };
const sample: TrackedObject = { id: "19", name: "Example object", fields: {}, observedAt: complete.checkedAt, present: true, hasSource: false };

beforeEach(() => { localStorage.setItem("locale", "en"); vi.mocked(useHasPermission).mockReturnValue(true); });
afterEach(() => { cleanup(); vi.resetAllMocks(); });

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const check = (name: string) => screen.getByRole("checkbox", { name }) as HTMLInputElement;
const input = (name: string) => screen.getByLabelText(name) as HTMLInputElement;

async function open(settings = initial) {
  request.mockResolvedValueOnce(settings);
  render(<MemoryRouter><LocaleProvider><ObjectTracking connectionId={8} /></LocaleProvider></MemoryRouter>);
  expect(request).not.toHaveBeenCalled();
  fireEvent.click(button(/Jamf object tracking/));
  await screen.findByText("Last collection");
  expect(request).toHaveBeenCalledWith(path, expect.objectContaining({ cache: "no-store" }));
}

it("offers no object tracking reads or source controls to read-only users", async () => {
  vi.mocked(useHasPermission).mockReturnValue(false);
  request.mockResolvedValue([]);
  render(<LocaleProvider><CollectionsPanel connection={{ id: 8, name: "Test" } as MdmConnection} onConnectionChanged={vi.fn()} /></LocaleProvider>);
  await screen.findByText(/No collections/i);
  expect(screen.queryByText("Jamf object tracking")).toBeNull();
  expect(request.mock.calls.map(([url]) => url)).toEqual(["/mdm/connections/8/collections"]);
});

it("saves independent full-sweep options without asking for Platform access", async () => {
  await open();
  for (const name of ["Profile scope", "Payload types", "Standalone scripts", "Blueprints"]) expect(check(name).checked).toBe(false);
  expect(screen.queryByLabelText("Client secret")).toBeNull();
  fireEvent.click(check("Profile scope"));
  fireEvent.click(check("Standalone scripts"));
  request.mockResolvedValueOnce({ ...initial, profileScope: true, scripts: true });
  fireEvent.click(button("Save tracking settings"));
  await screen.findByRole("status");
  expect(request).toHaveBeenLastCalledWith(path, { method: "PUT", json: {
    profileScope: true, profileTypes: false, scripts: true, blueprints: false,
    region: null, environmentId: null, clientId: null
  } });
  expect(screen.getAllByText("Awaiting full sweep")).toHaveLength(2);
});

it("retains a saved secret on unrelated edits and requires a new one for a changed integration", async () => {
  await open({ ...initial, ...platform });
  expect(input("Client secret").required).toBe(false);
  fireEvent.click(check("Payload types"));
  request.mockResolvedValueOnce({ ...initial, ...platform, profileTypes: true });
  fireEvent.click(button("Save tracking settings"));
  await screen.findByRole("status");
  expect(request.mock.calls.at(-1)?.[1]?.json).not.toHaveProperty("clientSecret");
  fireEvent.change(input("Region"), { target: { value: "us" } });
  expect(input("Client secret").required).toBe(true);
  fireEvent.change(input("Client secret"), { target: { value: "synthetic-value" } });
  request.mockResolvedValueOnce({ ...initial, ...platform, region: "us", profileTypes: true });
  fireEvent.click(button("Save tracking settings"));
  await waitFor(() => expect(input("Client secret").value).toBe(""));
  expect(request.mock.calls.at(-1)?.[1]?.json).toMatchObject({ region: "us", clientSecret: "synthetic-value" });
  fireEvent.click(check("Blueprints"));
  fireEvent.click(check("Remove saved Platform credentials when saving"));
  request.mockResolvedValueOnce(initial);
  fireEvent.click(button("Save tracking settings"));
  await screen.findByRole("status");
  expect(request.mock.calls.at(-1)?.[1]?.json).toMatchObject({
    clearPlatform: true, blueprints: false, region: null, environmentId: null, clientId: null
  });
});

it("offers only the object filter to the Mac app's Go to page search", async () => {
  await open({ ...initial, ...platform, coverage: { blueprint: complete } });
  request.mockResolvedValueOnce([sample]);
  fireEvent.click(button(/Blueprint Complete/));
  const filter = await screen.findByRole("searchbox");
  expect([...document.querySelectorAll("[data-page-search]")]).toEqual([filter]);
  fireEvent.change(filter, { target: { value: "unmatched" } });
  expect(screen.queryByRole("button", { name: /Example object/ })).toBeNull();
  fireEvent.change(filter, { target: { value: "19" } });
  expect(button(/Example object/)).toBeTruthy();
});

it("loads source only on request, discards it when closed, and links the correct object to Changes", async () => {
  await open({ ...initial, scripts: true, coverage: { script: complete } });
  request.mockResolvedValueOnce([{ ...sample, hasSource: true, fields: { parameterLabels: { "4": "Language" }, scriptDigest: "hidden-marker" } }]);
  fireEvent.click(button(/Jamf script/));
  fireEvent.click(await screen.findByRole("button", { name: /Example object/ }));
  expect(request).toHaveBeenCalledTimes(2);
  expect(request).toHaveBeenLastCalledWith(path + "/objects?kind=script", expect.anything());
  expect(screen.getByText("Language")).toBeTruthy();
  expect(screen.queryByText("hidden-marker")).toBeNull();
  expect(screen.getByRole("link", { name: "View changes" }).getAttribute("href"))
    .toBe("/devices/changes?connectionId=8&subjectKind=script&subjectId=19");
  request.mockResolvedValueOnce("echo fixture");
  fireEvent.click(button("Show current script"));
  await screen.findByText("echo fixture");
  expect(request).toHaveBeenLastCalledWith(path + "/scripts/19", expect.objectContaining({ cache: "no-store" }));
  fireEvent.click(button("Hide script"));
  expect(screen.queryByText("echo fixture")).toBeNull();
});

it("distinguishes an installed Mac from a scope exclusion, and clears the answer on ID change", async () => {
  await open({ ...initial, profileScope: true, coverage: { profile_scope: complete } });
  request.mockResolvedValueOnce([{ ...sample, fields: { exclusions: { computerGroups: ["567"] } } }]);
  fireEvent.click(button(/Profile scope/));
  fireEvent.click(await screen.findByRole("button", { name: /Example object/ }));
  fireEvent.change(input("Jamf computer ID"), { target: { value: "23" } });
  request.mockResolvedValueOnce({
    scope: "excluded", installed: true, targetGroups: [], excludedGroups: ["567"], directTarget: false,
    directExclusion: false, limited: false, complete: true, allComputers: true,
    scopeObservedAt: complete.checkedAt, inventoryObservedAt: "2025-02-28T17:00:00Z"
  });
  fireEvent.click(button("Explain assignment"));
  expect(await screen.findByText("Excluded")).toBeTruthy();
  expect(screen.getByText(/Installed in inventory/).textContent).toContain("Yes");
  expect(request).toHaveBeenLastCalledWith(path + "/profiles/19/explain?computerId=23", expect.anything());
  fireEvent.change(input("Jamf computer ID"), { target: { value: "24" } });
  expect(screen.queryByText("Excluded")).toBeNull();
});

it("reports an inaccessible deployment separately from an empty Blueprint list", async () => {
  await open({ ...initial, ...platform, coverage: {
    blueprint: { ...complete, observed: 0, discovered: 0 },
    blueprint_status: { ...complete, state: "inaccessible", discovered: null, observed: 0, reason: "Check the Platform integration." }
  } });
  expect(screen.getByText("Access denied")).toBeTruthy();
  expect(screen.getByText("Check the Platform integration.")).toBeTruthy();
  request.mockResolvedValueOnce([]);
  fireEvent.click(button(/Blueprint deployment/));
  await screen.findByText(/No saved observations/);
  request.mockResolvedValueOnce([]);
  fireEvent.click(button(/Blueprint Complete/));
  await screen.findByText(/returned no objects/);
  expect(screen.queryByText(/No saved observations/)).toBeNull();
});

it("supports a failed read and retry in German", async () => {
  localStorage.setItem("locale", "de");
  request.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(initial);
  render(<LocaleProvider><ObjectTracking connectionId={8} /></LocaleProvider>);
  fireEvent.click(button(/Jamf-Objektverfolgung/));
  expect((await screen.findByRole("alert")).textContent).toContain("Verbindungsrechte");
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.click(button("Erneut versuchen"));
  await screen.findByText("Eigenständige Skripte");
});

it("isolates old observations and revealed source when a different resource is selected", async () => {
  await open({ ...initial, ...platform, scripts: true, coverage: {
    script: complete,
    blueprint: { ...complete, state: "partial", reason: "Check the last report." }
  } });
  request.mockResolvedValueOnce([{ ...sample, hasSource: true }]);
  fireEvent.click(button(/Jamf script/));
  fireEvent.click(await screen.findByRole("button", { name: /Example object/ }));
  request.mockResolvedValueOnce("echo fixture");
  fireEvent.click(button("Show current script"));
  await screen.findByText("echo fixture");
  const id = platform.environmentId + ":example";
  request.mockResolvedValueOnce([{ ...sample, id, present: null, name: "Example Blueprint", fields: {
    steps: [{ conditional: true, components: [{ kind: "legacy_profile", identifier: "com.jamf.ddm-configuration-profile" }] }],
    activationDigest: "hidden-marker"
  } }]);
  fireEvent.click(button(/Blueprint Partial/));
  expect(screen.queryByText("echo fixture")).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: /Example Blueprint/ }));
  expect(screen.getByText("Presence unknown")).toBeTruthy();
  expect(screen.getByText("Legacy profile")).toBeTruthy();
  expect(screen.queryByText("hidden-marker")).toBeNull();
  expect(screen.getByRole("link", { name: "View changes" }).getAttribute("href"))
    .toBe("/devices/changes?connectionId=8&subjectKind=blueprint&subjectId=" + encodeURIComponent(id));
});
