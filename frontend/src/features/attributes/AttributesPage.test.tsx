// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AttributesPage } from "./AttributesPage";
import { inventoryCopy } from "../devices/inventoryCopy";

vi.mock("@/features/auth/store", () => ({ useHasPermission: vi.fn() }));
const builtIn = { key: "field:hardware.serialNumber", label: "Serial number", origin: "jamf_inventory", section: "hardware",
  dataType: "string", level: "high", tracked: true, departed: false, chartable: false };
const custom = { key: "ea:7:42", label: "Rollout", origin: "jamf_extension_attribute", section: "extension_attributes",
  dataType: "integer", level: "normal", tracked: false, departed: false, chartable: false };
function Location() {
  const { search } = useLocation();
  const navigate = useNavigate();
  return <><output>{search}</output><button onClick={() => navigate(-1)}>Back</button></>;
}
function open(query = "", admin = false, locale = "en", rows = [builtIn, custom, { ...custom, key: "ea:8:42", departed: true, chartable: true }]) {
  vi.mocked(useHasPermission).mockImplementation(permission => admin || permission === PERMISSIONS.DEVICE_READ);
  localStorage.setItem("locale", locale);
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(rows));
  vi.stubGlobal("fetch", fetch);
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices/attributes" + query]}>
    <Location /><AttributesPage />
  </MemoryRouter></LocaleProvider>);
  return fetch;
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

it("lists registry metadata and restores the combined bookmark filters on Back", async () => {
  const fetch = open("?q=serial&origin=jamf_inventory&section=hardware&tracked=1&deviceScope=keep");
  const row = (await screen.findByText("Serial number")).closest("tr")!;
  for (const text of ["Jamf inventory", "Hardware", "Text", "High · Tracked"]) expect(within(row).getByText(text)).toBeTruthy();
  expect(screen.queryByText("Rollout")).toBeNull();
  expect(screen.getByRole("link", { name: "Serial number" }).getAttribute("href")).toContain("deviceScope=keep");
  expect(screen.queryByLabelText(/Allow value charts/)).toBeNull();
  fireEvent.change(screen.getByLabelText("Origin"), { target: { value: "jamf_extension_attribute" } });
  expect(screen.getByText("No attributes match these filters.")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain("deviceScope=keep");
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(await screen.findByText("Serial number")).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("Section"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("Origin"), { target: { value: "" } });
  expect(screen.queryByText("Rollout")).toBeNull();
  fireEvent.click(screen.getByLabelText("Tracked only"));
  expect(screen.getAllByText("Rollout")).toHaveLength(2);
  expect(screen.getByText("Departed")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toBe("?deviceScope=keep");
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toMatch(/\/api\/attributes$/);
});

it("filters independently by section and origin from the address bar and controls", async () => {
  open("?section=extension_attributes", false, "en", [builtIn, custom, { ...custom, key: "group:7:42", origin: "jamf_group", section: "group_memberships" }]);
  expect(await screen.findAllByText("Rollout")).toHaveLength(1);
  expect(screen.queryByText("Serial number")).toBeNull();
  fireEvent.change(screen.getByLabelText("Section"), { target: { value: "" } });
  expect(screen.getByText("Serial number")).toBeTruthy();
  expect(within(screen.getByText("group:7:42").closest("tr")!).getByText("Jamf group membership")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Origin"), { target: { value: "jamf_inventory" } });
  expect(screen.queryByText("Rollout")).toBeNull();
  expect(screen.getByRole("status").textContent).toBe("?origin=jamf_inventory");
});

it.each(["extension_attributes", "__proto__"])("shows the bookmarked section %s when there are no rows for it", async key => {
  open("?section=" + key, false, "en", [builtIn]);
  await screen.findByText("No attributes match these filters.");
  const section = screen.getByRole<HTMLSelectElement>("combobox", { name: "Section" });
  expect(section.value).toBe(key);
  fireEvent.change(section, { target: { value: "" } });
  expect(screen.getByText("Serial number")).toBeTruthy();
});

it("retries a revocation after an incomplete acknowledgement", async () => {
  const fetch = open("", true);
  const chart = await screen.findByRole<HTMLInputElement>("checkbox", { name: "Allow value charts for Rollout (ea:8:42)" });
  fetch.mockResolvedValueOnce(Response.json({}));
  fireEvent.click(chart);
  await screen.findByRole("alert");
  expect(chart.checked).toBe(true);
  fetch.mockResolvedValueOnce(Response.json({ chartable: false }));
  fireEvent.click(chart);
  await waitFor(() => expect(chart.checked).toBe(false));
  expect(fetch.mock.calls.slice(1).map(call => call[1].body)).toEqual(['{"chartable":false}', '{"chartable":false}']);
});

it("applies a confirmed chart opt-in only to its EA and keeps the prior state on a failed save", async () => {
  const fetch = open("", true);
  const first = await screen.findByRole<HTMLInputElement>("checkbox", { name: "Allow value charts for Rollout (ea:7:42)" });
  const other = screen.getByRole<HTMLInputElement>("checkbox", { name: "Allow value charts for Rollout (ea:8:42)" });
  expect(first.checked).toBe(false);
  expect(other.checked).toBe(true);
  expect(screen.getByRole("link", { name: "Change tracking" }).getAttribute("href")).toBe("/settings/change-tracking");
  fetch.mockResolvedValueOnce(Response.json({ chartable: true }));
  fireEvent.click(first);
  await waitFor(() => expect(first.checked).toBe(true));
  expect(fetch.mock.calls[1][0]).toMatch(/\/attributes\/ea\/7\/42\/chartability$/);
  expect(fetch.mock.calls[1][1]).toMatchObject({ method: "PUT", body: '{"chartable":true}' });
  fetch.mockResolvedValueOnce(Response.json({ detail: "Unavailable" }, { status: 404 }));
  fireEvent.click(other);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(other.checked).toBe(true);
  expect(fetch.mock.calls[2][0]).toMatch(/\/attributes\/ea\/8\/42\/chartability$/);
  expect(fetch.mock.calls[2][1].body).toBe('{"chartable":false}');
});

it("searches translated inventory labels and preserves the source label of custom EAs", async () => {
  open("?q=serien", false, "de");
  expect(await screen.findByText("Seriennummer")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Attribute" })).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "rollout" } });
  expect(screen.getAllByText("Rollout")).toHaveLength(2);
});

it.each([["en", "3 definitions"], ["de", "3 Definitionen"]])("titles the directory panel by its count alone in %s", async (locale, title) => {
  open("", false, locale);
  expect(await screen.findByText(title)).toBeTruthy();
  expect(inventoryCopy[locale as "en" | "de"].definitions(3)).toBe(title);
  expect(screen.queryByText(/ · 3$/)).toBeNull();
});
