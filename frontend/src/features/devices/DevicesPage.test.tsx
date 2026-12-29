// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { downloadAttachment } from "@/config/download";
import { useHasPermission } from "@/features/auth/store";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { DevicesPage } from "./DevicesPage";
import { inventoryCopy } from "./inventoryCopy";

vi.mock("@/config/api", async (load) => ({ ...await load<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/config/download", () => ({ downloadAttachment: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: vi.fn() }));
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

it("retries the connection list in place without broadening the current department filter", async () => {
  let reads = 0;
  let finish!: () => void;
  vi.mocked(apiRequest).mockImplementation(async path => {
    if (!path.includes("scope-options")) return { items: [], total: 5, corpusAsOf: null };
    if (++reads === 1) throw new Error("offline");
    await new Promise<void>(resolve => { finish = resolve; });
    return { connections: [{ id: 8, name: "Berlin", provider: "jamf" }], orgUnits: [] };
  });
  render(<MemoryRouter initialEntries={["/devices?department=7&mdmConnectionId=8"]}>
    <LocaleProvider><DevicesPage /><Query /></LocaleProvider>
  </MemoryRouter>);
  const picker = screen.getByLabelText(en.scopeBar.inventoryConnection) as HTMLSelectElement;
  expect((await screen.findByRole("alert")).textContent).toContain(en.scopeBar.unitUnavailable);
  expect(picker.value).toBe("8");
  const retry = screen.getByRole("button", { name: c.retry });
  fireEvent.click(retry);
  expect(retry.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(retry);
  expect(reads).toBe(2);
  await act(async () => finish());
  expect(picker.selectedOptions[0].text).toBe("Berlin · Jamf · #8");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(query().toString()).toBe("department=7&mdmConnectionId=8");
});

it("carries direct unit filters and the chosen Jamf connection through edits, paging and CSV", async () => {
  const servers = [
    { id: 3, name: "London", provider: "jamf" },
    { id: 8, name: "Berlin", provider: "jamf" },
    { id: 11, name: "Preview", provider: "addigy" }
  ];
  const lists: URLSearchParams[] = [];
  vi.mocked(useHasPermission).mockReturnValue(true);
  vi.mocked(apiRequest).mockImplementation(async path => {
    if (path.includes("scope-options")) return { connections: servers, orgUnits: [] };
    lists.push(new URL(path, "https://example.test").searchParams);
    return { items: [], total: 66, corpusAsOf: null };
  });
  render(<MemoryRouter initialEntries={["/devices?department=7&mdmConnectionId=3"]}>
    <LocaleProvider><DevicesPage /><Query /></LocaleProvider>
  </MemoryRouter>);
  const picker = screen.getByLabelText(en.scopeBar.inventoryConnection) as HTMLSelectElement;
  await screen.findByRole("button", { name: en.devices.exportCount(66) });
  expect(Object.fromEntries(lists[0])).toMatchObject({ department: "7", mdmConnectionId: "3" });
  expect(picker.selectedOptions[0].text).toBe("London · Jamf · #3");
  const addigy = screen.getByText("Preview · Addigy · #11") as HTMLOptionElement;
  expect(addigy.disabled).toBe(true);
  fireEvent.change(picker, { target: { value: "8" } });
  await waitFor(() => expect(query().get("mdmConnectionId")).toBe("8"));
  fireEvent.change(screen.getByPlaceholderText(en.devices.buildingPlaceholder), { target: { value: "19" } });
  await waitFor(() => expect(query().get("building")).toBe("19"));
  const expected = { department: "7", building: "19", mdmConnectionId: "8" };
  await screen.findByRole("button", { name: en.devices.exportCount(66) });
  fireEvent.click(await screen.findByRole("button", { name: "Next" }));
  await waitFor(() => expect(Object.fromEntries(lists.at(-1)!)).toMatchObject({ ...expected, page: "2" }));
  fireEvent.click(await screen.findByRole("button", { name: en.devices.exportCount(66) }));
  const attachment = new URL(vi.mocked(downloadAttachment).mock.calls[0][0], "https://example.test");
  expect(attachment.pathname).toBe("/devices/export.csv");
  expect(Object.fromEntries(attachment.searchParams)).toEqual(expected);
  fireEvent.change(screen.getByPlaceholderText(en.devices.departmentPlaceholder), { target: { value: "" } });
  await waitFor(() => expect(query().has("department")).toBe(false));
  fireEvent.change(screen.getByPlaceholderText(en.devices.buildingPlaceholder), { target: { value: "" } });
  await waitFor(() => expect(addigy.disabled).toBe(false));
  fireEvent.change(picker, { target: { value: "11" } });
  await waitFor(() => expect(query().get("mdmConnectionId")).toBe("11"));
  expect((screen.getByPlaceholderText(en.devices.departmentPlaceholder) as HTMLInputElement).disabled).toBe(true);
});

it.each(["-1", "99.2", "2147483648", "1&mdmConnectionId=2"])("refuses an invalid connection instead of broadening the list (%s)", async id => {
  open(`?mdmConnectionId=${id}&department=7&page=2`);
  expect(screen.getByRole("alert").textContent).toBe(en.scopeBar.invalidConnection);
  expect(apiRequest).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: en.scopeBar.clearConnection }));
  await waitFor(() => expect(query().toString()).toBe("department=7"));
});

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

it.each([
  ["a failed load", new ApiError(500, "Internal Server Error", null)],
  ["a refusal", new ApiError(422, "The device filter names no field.", { detail: "The device filter names no field." })]
])("holds the count's place in one status while loading and after %s, never the heading again", async (_, failure) => {
  let fail: (reason: unknown) => void = () => {};
  vi.mocked(apiRequest).mockImplementation(() => new Promise((_resolve, reject) => { fail = reject; }));
  render(<MemoryRouter initialEntries={["/devices"]}><LocaleProvider><DevicesPage /></LocaleProvider></MemoryRouter>);
  // "Devices" is the heading's word, said once (#1072); the panel under it speaks for the count.
  const status = screen.getByText(en.devices.loading, { selector: "[role=status]" });
  expect(screen.getAllByText(en.devices.title)).toHaveLength(1);
  // The list is asked after the table's debounce.
  await waitFor(() => expect(apiRequest).toHaveBeenCalled());
  fail(failure);
  await waitFor(() => expect(status.textContent).toBe("—"));
  expect(status.isConnected).toBe(true);
  expect(screen.getAllByText(en.devices.title)).toHaveLength(1);
});

it("puts the count in the same status once the list answers", async () => {
  open("");
  const status = screen.getByText(en.devices.loading, { selector: "[role=status]" });
  await waitFor(() => expect(status.textContent).toBe(en.scopeBar.matchingDevices(0)));
});

it("keeps Back to results through the filter bar and both chips", async () => {
  const results = { pathname: "/devices/applications", search: "?q=Editor" };
  const lastCheckInBefore = "2026-01-01T00:00:00Z";
  open("?" + new URLSearchParams({ appHash: "a", lastCheckInBefore }), { inventoryResults: results });
  expect(screen.getByText(en.devices.staleChip(new Date(lastCheckInBefore).toLocaleString("en")))).toBeTruthy();
  const back = () => screen.queryByRole("link", { name: c.results })?.getAttribute("href");
  expect(back()).toBe("/devices/applications?q=Editor");
  fireEvent.change(screen.getByLabelText(en.devices.searchPlaceholder), { target: { value: "Mac" } });
  await waitFor(() => expect(query().get("q")).toBe("Mac"));
  expect(back()).toBe("/devices/applications?q=Editor");
  const dateChip = screen.getByRole("button", { name: /^No check-in since/ });
  dateChip.focus();
  fireEvent.click(dateChip);
  expect(document.activeElement).toBe(screen.getByLabelText(en.devices.searchPlaceholder));
  await waitFor(() => expect(query().has("lastCheckInBefore")).toBe(false));
  expect(back()).toBe("/devices/applications?q=Editor");
  const carrierChip = screen.getByRole("button", { name: new RegExp("^" + en.devices.carrierChipUnnamed) });
  carrierChip.focus();
  fireEvent.click(carrierChip);
  expect(document.activeElement).toBe(screen.getByLabelText(en.devices.searchPlaceholder));
  await waitFor(() => expect(query().has("appHash")).toBe(false));
  expect(back()).toBe("/devices/applications?q=Editor");
});

it("says not assessed, and where to look, rather than a second name for it", async () => {
  open("");
  expect(await screen.findByText(`${en.vulnerabilities.corpusHeadingNone}. ${c.corpusCheck}`)).toBeTruthy();
});

it("dates the check-in chip in German and heads the inventory column Letzte Inventur", async () => {
  localStorage.setItem("locale", "de");
  try {
    const since = "2026-12-10T15:00:00Z";
    open("?lastCheckInBefore=" + since);
    expect(screen.getByText("Kein Check-in seit " + new Date(since).toLocaleString("de"))).toBeTruthy();
    expect(await screen.findByRole("columnheader", { name: "Letzte Inventur" })).toBeTruthy();
  } finally {
    localStorage.removeItem("locale");
  }
});

it("rings a focused filter select with an outline, which WebKit paints where it drops the ring's shadow (#1163)", () => {
  open("");
  const selects = [...screen.getByText(c.filters, { exact: false }).closest("details")!.querySelectorAll("select")];
  expect(selects).toHaveLength(4);
  for (const select of selects) {
    expect(select.className).toContain("focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring");
    expect(select.className).not.toMatch(/outline-none|ring-/);
  }
});
