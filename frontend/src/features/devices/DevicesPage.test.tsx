// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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

it("keeps More filters open while the operator clears the last value in it", async () => {
  open("?site=North");
  const details = screen.getByText(c.filters, { exact: false }).closest("details")!;
  expect(details.open).toBe(true);
  fireEvent.change(screen.getByPlaceholderText(en.devices.sitePlaceholder), { target: { value: "" } });
  await waitFor(() => expect(query().has("site")).toBe(false));
  expect(details.open).toBe(true);
  // Closed by hand, it stays closed; a value arriving from elsewhere opens it again.
  fireEvent.click(screen.getByText(c.filters, { exact: false }));
  await act(() => new Promise(resolve => setTimeout(resolve, 0)));
  expect(details.open).toBe(false);
  fireEvent.change(screen.getByLabelText(en.devices.searchPlaceholder), { target: { value: "Mac" } });
  await waitFor(() => expect(query().get("q")).toBe("Mac"));
  expect(details.open).toBe(false);
  fireEvent.change(screen.getByPlaceholderText(en.devices.departmentPlaceholder), { target: { value: "Studio" } });
  await waitFor(() => expect(query().get("department")).toBe("Studio"));
  expect(details.open).toBe(true);
});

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

it("says not assessed, and where to look, rather than a second name for it", async () => {
  open("");
  expect(await screen.findByText(`${en.vulnerabilities.corpusHeadingNone}. ${c.corpusCheck}`)).toBeTruthy();
});

it("heads the inventory column Letzte Inventur in German", async () => {
  localStorage.setItem("locale", "de");
  try {
    open("");
    expect(await screen.findByRole("columnheader", { name: "Letzte Inventur" })).toBeTruthy();
  } finally {
    localStorage.removeItem("locale");
  }
});
