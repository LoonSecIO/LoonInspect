// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { useHasPermission } from "@/features/auth/store";
import { ApplicationRecordPage } from "./ApplicationRecordPage";

vi.mock("@/features/auth/store", () => ({ useHasPermission: vi.fn() }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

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
