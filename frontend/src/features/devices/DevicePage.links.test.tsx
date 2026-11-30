// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useParams } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ExplainMenuProvider } from "@/features/explain/ExplainMenu";
import { DevicePage } from "./DevicePage";

vi.mock("@/config/api", async (load) => ({ ...await load<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
afterEach(cleanup);

it("links from a Mac's inventory, observation and Changes using exact source IDs", async () => {
  const opaque = "A %25+?#é";
  const base = { match: "any", rules: [{ field: "managed", value: "true" }, { field: "site", value: "Studio" }] };
  const group = { groupId: "5", name: "Rollout group", smart: true, departedAt: null };
  const attr = { definitionId: "5", name: "Labels", source: "general", enabled: true, values: [" Blue ", "Green"] };
  vi.mocked(apiRequest).mockImplementation(async path => {
    if (path === "/devices/1") return { id: 1, externalId: "23", mdmConnectionId: 7, hostname: "Test Mac", osVersion: "15.4.1", corpusAsOf: null, apps: [],
      extensionAttributes: [attr, { ...attr, definitionId: "9", name: "Typed", values: ["Green", "True", "0"] }, { ...attr, definitionId: "6", name: "Empty", values: [] },
        { ...attr, definitionId: "", name: "No identity" }, { ...attr, definitionId: "8", name: "Long", values: ["x".repeat(256)] }] };
    if (String(path).includes("observation")) return { observed: true, groups: [group, { ...group, groupId: "", name: "Group without ID" }], sections: [
      { name: "extension_attributes", state: "present", entryCount: 9, entries: [
        [9, "Observed labels", [0, true, "Green"]], [5, "Canonical labels", ["Blue", "Green"]], [13, "Only in ledger", ["Green"]], [null, "Missing definition", ["Green"]],
        ["A%2FB", "Encoded slash", ["Green"]], ["A%2fB", "Lowercase slash", ["Green"]],
        ["6", "Observed empty", []], [opaque, "Opaque identity", ["Green"]], ["6", "Unrepresentable", ["Green", {}]],
      ].map(([definitionId, label, values]) => ({ kind: "extension_attribute", label, body: { definitionId, values } })) },
    ] };
    if (String(path).startsWith("/changes?")) return { items: [{ id: 1, mdmConnectionId: 11, subjectKind: "computer", subjectId: "23",
      section: "extension_attributes", entryKind: "extension_attribute", entryLabel: "Changed labels", entryIdentity: { definitionId: 5 },
      change: "added", details: {}, newValue: {}, observedAt: "2026-11-28", collectedAt: "2026-11-28" },
      { id: 2, mdmConnectionId: 7, subjectKind: "computer", subjectId: "23", section: "group_memberships",
        entryKind: "group_membership", entryLabel: "Earlier group", entryIdentity: { groupId: "6" }, change: "removed",
        membershipEditEvidence: "unverified_absence", details: { criteriaChanged: false }, observedAt: "2026-11-28" }] };
    return { sections: [], entries: [] };
  });
  const ask = vi.fn();
  const raw = JSON.stringify(base);
  render(<MemoryRouter initialEntries={["/devices/1?" + new URLSearchParams({ deviceScope: raw })]}>
    <LocaleProvider><Routes><Route path="/devices/:deviceId" element={<ExplainMenuProvider aiAvailable={false} onExplain={ask}><DevicePage /></ExplainMenuProvider>} /><Route path="/devices/attributes/:key" element={<Destination />} /></Routes></LocaleProvider></MemoryRouter>);
  const link = async (name: string) => new URL((await screen.findByRole("link", { name }) as HTMLAnchorElement).href);
  const ea = await link("Labels");
  const choose = (root: Element | null, kind: string, subject: object) => {
    fireEvent.click(root!.querySelector("[data-explain-ask]")!);
    expect(ask.mock.lastCall?.[0]).toMatchObject({ kind, subject });
  };
  choose(screen.getByText("15.4.1").closest("dd"), "attribute_value", { deviceId: 1, key: "field:operating_system.version" });
  choose(screen.getByText("Labels").closest("tr"), "attribute_value", { deviceId: 1, key: "ea:7:5" });
  expect(screen.getByText("No identity").closest("tr")!.querySelector("[data-explain-ask]")).toBeNull();
  expect(screen.getByRole("link", { name: "Labels" }).title).toBe("Find other Macs with all these values");
  expect(screen.getByRole("link", { name: "Empty" }).title).toBe("Open attribute in the current scope without adding a value filter");
  expect(ea.pathname).toBe("/devices/attributes/ea%3A7%3A5");
  expect(JSON.parse(ea.searchParams.get("deviceScope")!)).toMatchObject({ match: "all", rules: [
    base, ...attr.values.map(value => ({ field: "attribute", operator: "is", key: "ea:7:5", value })),
  ] });
  expect((await link("Empty")).searchParams.get("deviceScope")).toBe(raw);
  expect((await link("Long")).searchParams.get("deviceScope")).toBe(raw);
  expect(screen.getByText("No identity").closest("a")).toBeNull();
  expect(screen.getAllByText("Green").length).toBeGreaterThan(0);
  expect((await link("Changed labels")).pathname).toBe("/devices/attributes/ea%3A11%3A5");
  choose(screen.getByText("Changed labels").closest("tr"), "change", { changeId: 1 });
  choose(screen.getByRole("cell", { name: /Recorded removal.*previously listed.*unverified/ }).closest("tr"), "change", { changeId: 2 });
  fireEvent.click(screen.getByText("What the ledger holds"));
  expect((await link("Rollout group")).pathname).toBe("/devices/groups/7/5");
  expect(screen.getByText("Group without ID").closest("a")).toBeNull();
  choose(screen.getByText("Rollout group").closest("li"), "group_membership", { deviceId: 1, key: "group:7:5" });
  expect(fireEvent.contextMenu(screen.getByRole("link", { name: "Rollout group" }))).toBe(true);
  const observed = await link("Observed labels");
  choose(screen.getByText("Observed labels").closest("li"), "attribute_value", { deviceId: 1, key: "ea:7:9" });
  expect(observed.pathname).toBe("/devices/attributes/ea%3A7%3A9");
  for (const name of ["Only in ledger", "Canonical labels", "Observed empty"]) {
    expect((await link(name)).searchParams.get("deviceScope")).toBe(raw);
    expect(screen.getByText(name).closest("li")!.querySelector("[data-explainable], [data-explain-ask]")).toBeNull();
    expect(screen.getByRole("link", { name }).title).toBe("Open attribute in the current scope without adding a value filter");
  }
  expect(JSON.parse(observed.searchParams.get("deviceScope")!).rules.slice(1).map((rule: { value: string }) => rule.value)).toEqual(["0", "True", "Green"]);
  expect((await link("Unrepresentable")).searchParams.get("deviceScope")).toBe(raw);
  for (const name of ["Missing definition", "Encoded slash", "Lowercase slash"]) {
    expect(screen.getByText(name).closest("a")).toBeNull();
  }
  fireEvent.click(screen.getByRole("link", { name: "Opaque identity" }));
  expect(await screen.findByText("ea:7:" + opaque)).toBeTruthy();
});

function Destination() {
  return <output>{useParams().key}</output>;
}
