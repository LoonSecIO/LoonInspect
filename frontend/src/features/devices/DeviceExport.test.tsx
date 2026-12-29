// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { DevicesPage } from "./DevicesPage";

vi.mock("@/features/auth/store", () => ({ useHasPermission: vi.fn() }));
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it.each([
  [0, "Export CSV (0 devices)", "CSV exportieren (0 Geräte)"],
  [1, "Export CSV (1 device)", "CSV exportieren (1 Gerät)"],
  [2, "Export CSV (2 devices)", "CSV exportieren (2 Geräte)"]
] as const)("labels a CSV containing %i devices in both languages", (count, english, german) => {
  expect(en.devices.exportCount(count)).toBe(english);
  expect(de.devices.exportCount(count)).toBe(german);
});

function open(canRead = true, extra = "") {
  vi.mocked(useHasPermission).mockImplementation(permission => canRead && permission === PERMISSIONS.DEVICE_READ);
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ items: [], total: 64, corpusAsOf: null }));
  vi.stubGlobal("fetch", fetch);
  render(<LocaleProvider><MemoryRouter initialEntries={["/devices?site=Campus&managed=false&page=2" + extra]}>
    <DevicesPage />
  </MemoryRouter></LocaleProvider>);
  return fetch;
}

it("previews the full filtered count and downloads the named attachment without pagination", async () => {
  const scope = JSON.stringify({ match: "all", rules: [], connectionId: 7 });
  const fetch = open(true, "&" + new URLSearchParams({ deviceScope: scope, withAttribute: "ea:7:19", includeDeparted: "true" }));
  expect((screen.getByRole("button", { name: en.devices.exportCsv }) as HTMLButtonElement).disabled).toBe(true);
  const ready = await screen.findByRole("button", { name: en.devices.exportCount(64) });
  let finish!: (response: Response) => void;
  fetch.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve; }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = vi.fn(() => "blob:devices");
    static revokeObjectURL = vi.fn();
  });
  fireEvent.click(ready);
  expect((screen.getByRole("button", { name: en.devices.preparingCsv }) as HTMLButtonElement).disabled).toBe(true);
  const list = new URL(fetch.mock.calls[0][0], location.origin);
  const exported = new URL(fetch.mock.calls[1][0], location.origin);
  expect(exported.pathname).toBe("/api/devices/export.csv");
  expect(list.searchParams.get("page")).toBe("2");
  expect(list.searchParams.get("withAttribute")).toBe("ea:7:19");
  list.searchParams.delete("withAttribute");
  list.searchParams.delete("page");
  list.searchParams.delete("pageSize");
  expect(exported.search).toBe(list.search);
  expect(Object.fromEntries(exported.searchParams)).toEqual({ deviceScope: scope, managed: "false", site: "Campus" });
  finish(new Response("Hostname\r\n", { headers: { "Content-Disposition": 'attachment; filename="devices_checkpoint.csv"' } }));
  await screen.findByText(en.devices.csvStarted);
  expect(click.mock.contexts[0]).toHaveProperty("download", "devices_checkpoint.csv");
  await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:devices"));
  fetch.mockResolvedValueOnce(Response.json({ items: [], total: 80, corpusAsOf: null }));
  fireEvent.click(screen.getByRole("button", { name: en.scopeBar.clear }));
  const restored = await screen.findByRole("button", { name: en.devices.exportCount(80) });
  expect((screen.getByLabelText(en.devices.showDeparted) as HTMLInputElement).checked).toBe(true);
  fetch.mockResolvedValueOnce(Response.json({ detail: "Test refusal" }, { status: 413 }));
  fireEvent.click(restored);
  await screen.findByRole("alert");
  const restoredExport = new URL(fetch.mock.calls[3][0], location.origin);
  expect(Object.fromEntries(restoredExport.searchParams)).toEqual({ includeDeparted: "true", managed: "false", site: "Campus" });
});

it("shows the API refusal and offers a retry", async () => {
  const fetch = open();
  const button = await screen.findByRole("button", { name: en.devices.exportCount(64) });
  fetch.mockResolvedValueOnce(Response.json({ detail: "Narrow the device filter and retry." }, { status: 413 }));
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toBe("Narrow the device filter and retry.");
  expect((button as HTMLButtonElement).disabled).toBe(false);
});

it("hides export without device read", async () => {
  open(false);
  await screen.findByText(en.devices.total(64));
  expect(screen.queryByRole("button", { name: /Export CSV/ })).toBeNull();
});
