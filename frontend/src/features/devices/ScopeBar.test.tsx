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
function visit(params: URLSearchParams) {
  render(<MemoryRouter initialEntries={[`/devices?${params}`]}><LocaleProvider><Page /></LocaleProvider></MemoryRouter>);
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
    render(<MemoryRouter initialEntries={[`/devices?${new URLSearchParams({ deviceScope: raw })}`]}><LocaleProvider><DevicesPage /></LocaleProvider></MemoryRouter>);
    await waitFor(() => expect(listDevices).toHaveBeenCalledWith(expect.objectContaining({ deviceScope })));
    expect(screen.queryByRole("alert")).toBeNull();
  }
);

it.each(["broken", '{"match":null,"rules":[]}'])("holds a malformed Devices link (%s) until cleared", async raw => {
  vi.mocked(listDevices).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 50, corpusAsOf: null });
  render(<MemoryRouter initialEntries={[`/devices?${new URLSearchParams({ deviceScope: raw, site: "North" })}`]}><LocaleProvider><DevicesPage /></LocaleProvider></MemoryRouter>);
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
  expect(listDevices).not.toHaveBeenCalled();
  click("Clear device scope");
  await waitFor(() => expect(listDevices).toHaveBeenCalledWith(expect.objectContaining({ site: "North", deviceScope: undefined })));
});
