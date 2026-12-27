// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useSearchParams } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { defaultScope, newRule } from "@/features/catalog/deviceScope";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ScopeBar } from "./ScopeBar";
import { scopeFromSearchParams, searchParamsFromScope, useDeviceScopeBar } from "./useDeviceScopeBar";
import { DevicesPage } from "./DevicesPage";
import { apiRequest } from "@/config/api";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
const request = () => new URL(vi.mocked(apiRequest).mock.lastCall![0], "https://example.test").searchParams;
afterEach(() => { cleanup(); vi.resetAllMocks(); });
const site = { ...newRule("site"), value: "North & West" };
function Page() {
  const filter = useDeviceScopeBar();
  const [params] = useSearchParams();
  return <><ScopeBar key={params.get("deviceScope")} filter={filter} total={12} />
    <button onClick={() => filter.addRule(newRule("supervised"))}>Chart</button><output>{params.toString()}</output></>;
}
function visit(params: URLSearchParams, page = <Page />) {
  render(<MemoryRouter initialEntries={[`/devices?${params}`]}><LocaleProvider>{page}</LocaleProvider></MemoryRouter>);
}
function url() { return new URLSearchParams(document.querySelector("output")!.textContent!); }
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

it("retries unreadable unit options without losing a typed building ID", async () => {
  vi.mocked(apiRequest)
    .mockResolvedValueOnce({})
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ connections: [{ id: 8, name: "Berlin", provider: "jamf" }], orgUnits: [] });
  visit(new URLSearchParams());
  click("Add condition");
  fireEvent.change(screen.getByLabelText("Condition 1 field"), { target: { value: "building" } });
  await screen.findByRole("alert");
  fireEvent.change(screen.getByLabelText("Condition 1 value"), { target: { value: "19" } });
  click("Retry");
  await waitFor(() => expect(screen.getByRole("button", { name: "Retry" }).getAttribute("aria-disabled")).toBeNull());
  click("Retry");
  fireEvent.change(await screen.findByLabelText("Condition 1 Connection ID"), { target: { value: "8" } });
  expect(screen.queryByRole("alert")).toBeNull();
  click("Apply condition");
  expect(scopeFromSearchParams(url())?.rules).toEqual([{ ...newRule("building"), value: "19", unitConnectionId: 8 }]);
  expect(apiRequest).toHaveBeenCalledTimes(3);
});

it("distinguishes qualified and unqualified unit chips, including after adding an exclusion", async () => {
  vi.mocked(apiRequest).mockResolvedValue({ connections: [{ id: 8, name: "Berlin", provider: "jamf" }], orgUnits: [] });
  const department = { ...newRule("department"), value: "7" };
  visit(searchParamsFromScope(new URLSearchParams("mdmConnectionId=5"), { ...defaultScope, rules: [department] }));
  expect(screen.getByRole("button", { name: "Remove condition Department ID is 7 (Any connection)" })).toBeTruthy();
  click("Add condition");
  fireEvent.change(screen.getByLabelText("Condition 2 field"), { target: { value: "department" } });
  fireEvent.change(await screen.findByLabelText("Condition 2 Connection ID"), { target: { value: "8" } });
  fireEvent.change(screen.getByLabelText("Condition 2 comparison"), { target: { value: "is_not" } });
  fireEvent.change(screen.getByLabelText("Condition 2 value"), { target: { value: "7" } });
  click("Apply condition");
  expect(scopeFromSearchParams(url())?.rules).toEqual([department, { ...department, operator: "is_not", unitConnectionId: 8 }]);
  click("Remove condition Department ID is 7 (Any connection)");
  expect(url().get("mdmConnectionId")).toBe("5");
  click("Remove condition Department ID is not 7 (connection 8)");
  expect(url().toString()).toBe("mdmConnectionId=5");
});

it("round trips nested chips, clears them and applies editor and chart rules", () => {
  const scope = { match: "any" as const, connectionId: 9, rules: [newRule(), { match: "any" as const, rules: [site] }] };
  const params = searchParamsFromScope(new URLSearchParams("q=mac&page=3"), scope);
  expect(params.has("page")).toBe(false);
  visit(params);
  expect(screen.getByText("12 matching Macs")).toBeTruthy();
  const alternatives = { match: scope.match, rules: scope.rules };
  click("Chart");
  expect(scopeFromSearchParams(url())).toEqual({ ...defaultScope, connectionId: 9, rules: [alternatives, newRule("supervised")] });
  click("Remove condition Site is North & West");
  expect(scopeFromSearchParams(url())?.rules).toEqual([{ ...alternatives, rules: [newRule()] }, newRule("supervised")]);
  click("Clear device scope");
  expect(url().toString()).toBe("q=mac");
  click("Add condition");
  fireEvent.change(screen.getByLabelText("Condition 1 field"), { target: { value: "supervised" } });
  click("Apply condition");
  expect(scopeFromSearchParams(url())).toEqual({ ...defaultScope, rules: [newRule("supervised")] });
});

it.each(["{", "", '{"match":null,"rules":[]}'])("holds a malformed Devices link (%s) until cleared", async raw => {
  vi.mocked(apiRequest).mockResolvedValue({ items: [], total: 0 });
  visit(new URLSearchParams({ deviceScope: raw, site: "North" }), <DevicesPage />);
  expect(screen.getByRole("alert").textContent).toBe("The device filter is invalid. Check each condition or clear the filter and try again.");
  expect(apiRequest).not.toHaveBeenCalled();
  click("Clear device scope");
  await screen.findByText("0 matching devices");
  expect(request().get("site")).toBe("North");
  expect(request().has("deviceScope")).toBe(false);
});

it("pages a near-limit Unicode link unchanged, then restores Show departed and the unscoped count", async () => {
  const rule = { field: "ea", key: "k".repeat(127), value: "\\".repeat(255) };
  const rules = [...Array(17).fill(rule), { ...newRule("site"), value: "🌲".repeat(255) },
    { ...newRule("contact"), value: "١٤" }, { ...newRule("group"), key: "٧", value: "12" }];
  const raw = JSON.stringify({ connectionId: true, rules });
  vi.mocked(apiRequest).mockResolvedValue({ items: [], total: 51 });
  visit(new URLSearchParams({ deviceScope: raw, includeDeparted: "true" }), <DevicesPage />);
  await screen.findByText("51 matching Macs");
  expect(screen.getByText("connection 1")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Remove condition Group connection ٧ is 12" })).toBeTruthy();
  expect(request().get("deviceScope")).toBe(raw);
  click("Next");
  await waitFor(() => expect(request().get("page")).toBe("2"));
  expect(request().get("deviceScope")).toBe(raw);
  expect(request().has("includeDeparted")).toBe(false);
  const departed = screen.getByRole<HTMLInputElement>("checkbox", { name: "Show departed" });
  expect(departed.disabled).toBe(true);
  expect(departed.checked).toBe(false);
  expect(document.getElementById(departed.getAttribute("aria-describedby")!)?.textContent).toBe("A device scope includes current Macs only. Clear the scope to use Show departed.");
  click("Remove condition Group connection ٧ is 12");
  await waitFor(() => expect(JSON.parse(request().get("deviceScope")!).rules).toHaveLength(19));
  expect(Array.from(request().get("deviceScope")!).length).toBeLessThanOrEqual(12000);
  vi.mocked(apiRequest).mockResolvedValue({ items: [], total: 0 });
  click("Clear device scope");
  await screen.findByText("0 matching devices");
  expect(departed.disabled).toBe(false);
  expect(departed.checked).toBe(true);
  expect(request().get("includeDeparted")).toBe("true");
  expect(request().has("deviceScope")).toBe(false);
});

it("names a registry chip from its URL key, comparison and value", () => {
  const rule = { field: "attribute", key: "ea:7:19", operator: "is_not", value: "Pilot" };
  visit(new URLSearchParams({ deviceScope: JSON.stringify({ rules: [rule] }) }));
  click("Remove condition Attribute ea:7:19 is not Pilot");
  expect(scopeFromSearchParams(url())?.rules ?? []).toEqual([]);
});
