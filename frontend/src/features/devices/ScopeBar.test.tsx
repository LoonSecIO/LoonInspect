// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useSearchParams } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { defaultScope, newRule } from "@/features/catalog/deviceScope";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ScopeBar } from "./ScopeBar";
import { scopeFromSearchParams, searchParamsFromScope, useDeviceScopeBar } from "./useDeviceScopeBar";
import { DevicesPage } from "./DevicesPage";
import { listDevices } from "./api";

vi.mock("./api", () => ({ listDevices: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });
const site = { ...newRule("site"), value: "North & West" };
function Page() {
  const filter = useDeviceScopeBar();
  const [params] = useSearchParams();
  return <><ScopeBar key={params.get("deviceScope")} filter={filter} total={12} />
    <button onClick={() => filter.addRule(site)}>Chart</button><output>{params.toString()}</output></>;
}
function visit(params: URLSearchParams, page = <Page />) {
  render(<MemoryRouter initialEntries={[`/devices?${params}`]}><LocaleProvider>{page}</LocaleProvider></MemoryRouter>);
}
function url() { return new URLSearchParams(document.querySelector("output")!.textContent!); }
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

it("round trips the shared JSON, displays nested rules and prunes an emptied bracket", () => {
  const scope = { ...defaultScope, connectionId: 9, rules: [newRule(), { match: "any" as const, rules: [site] }] };
  const params = searchParamsFromScope(new URLSearchParams("q=mac&page=3"), scope);
  expect(scopeFromSearchParams(params)).toEqual(scope);
  expect(params.has("page")).toBe(false);
  visit(params);
  expect(screen.getByText("12 matching Macs")).toBeTruthy();
  click("Remove condition Site is North & West");
  expect(scopeFromSearchParams(url())).toEqual({ ...scope, rules: [newRule()] });
  click("Clear device scope");
  expect(url().toString()).toBe("q=mac");
});

it("applies editor and external rules through the same URL parameter", () => {
  visit(new URLSearchParams("page=4"));
  click("Add condition");
  fireEvent.change(screen.getByLabelText("Condition 1 field"), { target: { value: "supervised" } });
  click("Apply condition");
  click("Chart");
  expect(scopeFromSearchParams(url())).toEqual({ ...defaultScope, rules: [newRule("supervised"), site] });
  expect(url().has("page")).toBe(false);
});

it.each(["{", "", '{"match":"all","rules":[{}]}'])("keeps an invalid link closed until cleared (%s)", raw => {
  visit(new URLSearchParams({ deviceScope: raw, site: "North" }));
  expect(screen.getByRole("alert").textContent).toBe("The device filter is invalid. Check each condition or clear the filter and try again.");
  expect(screen.queryByText("12 matching Macs")).toBeNull();
  click("Chart");
  expect(url().get("deviceScope")).toBe(raw);
  click("Clear device scope");
  expect(url().toString()).toBe("site=North");
});

it.each([["{}", defaultScope], ['{"connectionId":7}', { ...defaultScope, connectionId: 7 }]] as const)(
  "loads the API scope from a Devices link with omitted rules (%s)", async (raw, deviceScope) => {
    vi.mocked(listDevices).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 50, corpusAsOf: null });
    visit(new URLSearchParams({ deviceScope: raw }), <DevicesPage />);
    await waitFor(() => expect(listDevices).toHaveBeenCalledWith(expect.objectContaining({ deviceScope })));
    expect(screen.queryByRole("alert")).toBeNull();
  }
);

it.each(["broken", '{"match":null,"rules":[]}'])("holds a malformed Devices link (%s) until cleared", async raw => {
  vi.mocked(listDevices).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 50, corpusAsOf: null });
  visit(new URLSearchParams({ deviceScope: raw, site: "North" }), <DevicesPage />);
  expect(screen.getByRole("alert").textContent).toBe("The device filter is invalid. Check each condition or clear the filter and try again.");
  expect(screen.queryByRole("table")).toBeNull();
  expect(listDevices).not.toHaveBeenCalled();
  click("Clear device scope");
  await waitFor(() => expect(listDevices).toHaveBeenCalledWith(expect.objectContaining({ site: "North", deviceScope: undefined })));
});

it("loads a Unicode scope, suspends Show departed, then restores the preference and count on Clear", async () => {
  const rules = [
    { ...newRule("site"), value: "🌲".repeat(255) },
    { ...newRule("contact"), value: "١٤" },
    { ...newRule("group"), key: "٧", value: "12" },
  ];
  const result = { items: [], total: 1, page: 1, pageSize: 50, corpusAsOf: null };
  vi.mocked(listDevices).mockResolvedValueOnce(result).mockResolvedValueOnce({ ...result, total: 0 });
  visit(new URLSearchParams({ deviceScope: JSON.stringify({ connectionId: "7", rules }), includeDeparted: "true" }), <DevicesPage />);
  await screen.findByText("1 matching Mac");
  expect(screen.getByRole("button", { name: "Remove condition Jamf group connection ٧ is 12" })).toBeTruthy();
  expect(listDevices).toHaveBeenCalledWith(expect.objectContaining({ deviceScope: { ...defaultScope, connectionId: 7, rules }, includeDeparted: undefined }));
  const departed = screen.getByRole<HTMLInputElement>("checkbox", { name: "Show departed" });
  expect(departed.disabled).toBe(true);
  expect(departed.checked).toBe(false);
  expect(document.getElementById(departed.getAttribute("aria-describedby")!)?.textContent).toBe("A device scope includes current Macs only. Clear the scope to use Show departed.");
  click("Clear device scope");
  await screen.findByText("0 matching devices");
  expect(departed.disabled).toBe(false);
  expect(departed.checked).toBe(true);
  expect(listDevices).toHaveBeenLastCalledWith(expect.objectContaining({ deviceScope: undefined, includeDeparted: true }));
});
