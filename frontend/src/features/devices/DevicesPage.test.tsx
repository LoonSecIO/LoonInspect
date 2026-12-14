// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { DevicesPage } from "./DevicesPage";
import { inventoryCopy } from "./inventoryCopy";

vi.mock("@/config/api", async (load) => ({ ...await load<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

const c = inventoryCopy.en;
function Query() { return <output data-testid="query">{useLocation().search}</output>; }
function open(search: string, state: unknown = null) {
  vi.mocked(apiRequest).mockImplementation(async (path: string) =>
    path.startsWith("/catalog/lookup") ? [] : { items: [], total: 0, corpusAsOf: null });
  render(<MemoryRouter initialEntries={[{ pathname: "/devices", search, state }]}>
    <LocaleProvider><DevicesPage /><Query /></LocaleProvider>
  </MemoryRouter>);
}
const query = () => new URLSearchParams(screen.getByTestId("query").textContent!);

it("keeps Back to results through the filter bar and both chips", async () => {
  const results = { pathname: "/devices/applications", search: "?q=Editor" };
  open("?" + new URLSearchParams({ appHash: "a", lastCheckInBefore: "2026-01-01T00:00:00Z" }), { inventoryResults: results });
  const back = () => screen.queryByRole("link", { name: c.results })?.getAttribute("href");
  expect(back()).toBe("/devices/applications?q=Editor");
  fireEvent.change(screen.getByLabelText(en.devices.searchPlaceholder), { target: { value: "Mac" } });
  await waitFor(() => expect(query().get("q")).toBe("Mac"));
  expect(back()).toBe("/devices/applications?q=Editor");
  fireEvent.click(screen.getByRole("button", { name: /^No check-in since/ }));
  await waitFor(() => expect(query().has("lastCheckInBefore")).toBe(false));
  expect(back()).toBe("/devices/applications?q=Editor");
  fireEvent.click(screen.getByRole("button", { name: new RegExp("^" + en.devices.carrierChipUnnamed) }));
  await waitFor(() => expect(query().has("appHash")).toBe(false));
  expect(back()).toBe("/devices/applications?q=Editor");
});
