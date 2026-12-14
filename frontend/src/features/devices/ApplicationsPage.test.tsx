// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ApplicationsPage } from "./ApplicationsPage";
import { inventoryCopy } from "./inventoryCopy";

vi.mock("@/features/mdm/api", () => ({ listConnections: vi.fn(async () => [{ isActive: true, capabilityJamfPro: true }]) }));
vi.mock("@/features/settings/api", () => ({ listFeatureFlags: vi.fn(async () => []) }));
vi.mock("@/features/settings/flagStore", () => ({ useFlagGate: () => "off" }));
afterEach(cleanup);

const deviceScope = JSON.stringify({ match: "all", rules: [{ field: "managed", value: "true" }] });
function open(path: string) {
  render(<MemoryRouter initialEntries={[path]}><LocaleProvider><Routes>
    <Route path="/devices/applications" element={<ApplicationsPage />}>
      <Route index element={<p>installed page</p>} />
      <Route path="catalog" element={<p>catalog page</p>} />
      <Route path="jamf-patch" element={<p>jamf patch page</p>} />
      <Route path=":appHash" element={<p>record page</p>} />
    </Route>
  </Routes></LocaleProvider></MemoryRouter>);
}

it("carries exactly the device filter to the Catalog and Jamf Patch tabs", async () => {
  open("/devices/applications?" + new URLSearchParams({ deviceScope, q: "Editor", severity: "high", page: "2" }));
  const scoped = "?" + new URLSearchParams({ deviceScope });
  expect(screen.getByRole("link", { name: en.catalog.tabLabel }).getAttribute("href")).toBe("/devices/applications/catalog" + scoped);
  expect((await screen.findByRole("link", { name: en.jamfPatch.tabLabel })).getAttribute("href")).toBe("/devices/applications/jamf-patch" + scoped);
});

it.each(["invalid", ""])("refuses an unreadable device filter (%j) before any tab or page", raw => {
  open("/devices/applications/catalog?" + new URLSearchParams({ deviceScope: raw }));
  expect(screen.getByRole("alert").textContent).toBe(en.scopeBar.invalid);
  expect(screen.queryByText("catalog page")).toBeNull();
  expect(screen.queryByRole("link", { name: en.catalog.tabLabel })).toBeNull();
});

it.each([
  ["/devices/applications/catalog", null],
  ["/devices/applications/jamf-patch", inventoryCopy.en.whole],
  ["/devices/applications/editor", inventoryCopy.en.recordScope]
])("shows the applied device filter at most once on %s", async (path, note) => {
  open(path + "?" + new URLSearchParams({ deviceScope }));
  await screen.findByRole("link", { name: en.jamfPatch.tabLabel });
  // The Catalog's own filter editor shows the filter; a second, read-only copy would repeat it.
  expect(screen.queryAllByText(en.scopeBar.title)).toHaveLength(note === null ? 0 : 1);
  if (note) expect(screen.getByText(note)).toBeTruthy();
});
