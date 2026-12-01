// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, RouterProvider, useSearchParams } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { ExplainButton } from "./ExplainMenu";
import { ExplainPanelProvider } from "./ExplainPanel";
import { useExplainable } from "./useExplainable";

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
const auth = vi.hoisted(() => ({ admin: false }));
vi.mock("@/features/auth/store", () => ({ useAuthStore: () => 7, useHasPermission: (p: string) => p === "device:read" || auth.admin }));
const scope = '{"connectionId":7,"rules":[]}';
const base = { facts: [{ kind: "scalar", label: "Verified row", value: "Current observation", reference: { target: "change", key: "47" } }],
  summary: null, inference: null, provider: "apple_fm", model: "system", omittedSources: [], omittedFacts: null, reason: null };
function Controls({ tableScope }: { tableScope?: string }) {
  const [, navigate] = useSearchParams();
  return <><input aria-label="draft" /><button onClick={() => navigate({ page: "2" })}>Next page</button>
    <ExplainButton target={{ kind: "group_membership", subject: { deviceId: 3, key: "group:7:A:B" }, deviceScope: tableScope }} />
    <ExplainButton target={{ kind: "change", subject: { changeId: 47 } }} /></>;
}
function show(reply: () => Promise<unknown>, rawScope: string | null = scope, tableScope?: string) {
  vi.mocked(apiRequest).mockImplementation(path => path === "/explain/status" ? Promise.resolve({ available: false }) : reply());
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  render(<MemoryRouter initialEntries={["/devices?" + new URLSearchParams(rawScope === null ? {} : { deviceScope: rawScope })]}>
    <LocaleProvider><ExplainPanelProvider><Controls tableScope={tableScope} /></ExplainPanelProvider></LocaleProvider></MemoryRouter>);
  return screen.getAllByRole("button", { name: /What is this|Was ist das/ });
}
afterEach(() => { cleanup(); vi.clearAllMocks(); localStorage.clear(); auth.admin = false; });
it("dismisses the menu on Back even when the same value stays mounted", async () => {
  const target = { kind: "change", subject: { changeId: 47 } };
  function Row() {
    return <span {...useExplainable(target)}>Selected change<ExplainButton target={target} /></span>;
  }
  vi.mocked(apiRequest).mockResolvedValue({ available: false });
  const router = createMemoryRouter([{ path: "/devices", element:
    <LocaleProvider><ExplainPanelProvider><Row /></ExplainPanelProvider></LocaleProvider> }],
  { initialEntries: ["/devices?days=30", "/devices?days=90"], initialIndex: 1 });
  render(<RouterProvider router={router} />);
  const row = screen.getByText("Selected change");
  const opener = screen.getByRole("button");
  opener.focus();
  fireEvent.keyDown(opener, { key: "ContextMenu" });
  expect(document.activeElement).toBe(screen.getByRole("menuitem"));
  await act(() => router.navigate(-1));
  expect(screen.getByText("Selected change")).toBe(row);
  expect(document.activeElement).toBe(opener);
  expect(screen.queryByRole("menuitem")).toBeNull();
  expect(vi.mocked(apiRequest).mock.calls.every(([path]) => path === "/explain/status")).toBe(true);
});
it.each(Object.entries(en.explain.reason))("shows current reader facts with %s", async (reason, words) => {
  const [ask] = show(async () => ({ ...base, reason, facts: reason === "local_read_timeout" ? [] : base.facts }));
  fireEvent.click(ask);
  expect(await screen.findByText(words)).toBeTruthy();
  expect(!!screen.queryByText("Current observation")).toBe(reason !== "local_read_timeout");
  expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
  expect(screen.queryByRole("note")).toBeNull();
});
it.each(Object.entries(en.explain.error))("clears old answers on HTTP/network error %s", async (code, words) => {
  let ok = true;
  const buttons = show(async () => { if (ok) return base; throw code === "access" ? new ApiError(503, "Explain could not verify current access. Check the session and retry.") : new ApiError(Number(code), null); });
  fireEvent.click(buttons[0]); await screen.findByText("Current observation");
  ok = false; fireEvent.click(buttons[1]);
  expect((await screen.findByRole("alert")).textContent).toBe(words);
  expect(screen.queryByText("Current observation")).toBeNull();
});
it("keeps model prose inert, orders the evidence and links exact scoped identities", async () => {
  const [ask] = show(async () => ({ ...base, summary: "<a href='/bad'>summary</a>", inference: "Likely",
    facts: [...base.facts, { kind: "privacy", label: "Private", value: "Withheld", reference: { target: "group", key: "group:7:A:B" } }],
    omittedSources: ["definitions"], omittedFacts: 2 }));
  fireEvent.click(ask);
  expect((await screen.findByText("<a href='/bad'>summary</a>")).children.length).toBe(0);
  expect(screen.getAllByRole("heading").map(h => h.textContent)).toEqual(["Group membership on device 3 group:7:A:B", "Verified facts", "Model summary · Apple Foundation Models / system", "A guess · Apple Foundation Models / system", en.explain.omissions]);
  expect(screen.getByText(en.explain.sources.definitions)).toBeTruthy();
  const warning = screen.getByRole("note");
  expect(warning.textContent).toBe(en.explain.qualityWarning);
  expect(screen.getByText("Current observation").compareDocumentPosition(warning) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(warning.compareDocumentPosition(screen.getByText("<a href='/bad'>summary</a>")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("link", { name: "Private" }).getAttribute("href")).toContain("/devices/groups/7/A%3AB?");
  const url = new URL((screen.getByRole("link", { name: "Verified row" }) as HTMLAnchorElement).href);
  expect([...url.searchParams]).toEqual([["deviceScope", scope], ["changeId", "47"]]);
  expect(vi.mocked(apiRequest).mock.lastCall?.[1]?.json).toMatchObject({ deviceScope: JSON.parse(scope) });
});
it("cancels replaced and dismissed clicks, returns focus and preserves the page on search navigation", async () => {
  let resolve!: (value: unknown) => void;
  auth.admin = true;
  const [first, second] = show(() => new Promise(done => { resolve = done; }));
  fireEvent.change(screen.getByLabelText("draft"), { target: { value: "keep me" } });
  fireEvent.click(first);
  expect(screen.getByRole("status").textContent).toBe(en.explain.loading);
  const stale = resolve, signal = vi.mocked(apiRequest).mock.lastCall?.[1]?.signal;
  fireEvent.click(second);
  expect(signal?.aborted).toBe(true);
  expect(vi.mocked(apiRequest).mock.lastCall?.[1]?.json).toEqual({ kind: "change", subject: { changeId: 47 } });
  await act(() => resolve({ ...base, reason: "flag_off" }));
  await act(() => stale({ ...base, summary: "Superseded answer" }));
  expect(screen.queryByText("Superseded answer")).toBeNull();
  expect(screen.getByRole("link", { name: "Settings" }).getAttribute("href")).toBe("/settings/feature-flags");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(document.activeElement).toBe(second);
  fireEvent.click(first);
  const pending = vi.mocked(apiRequest).mock.lastCall?.[1]?.signal;
  fireEvent.click(screen.getByText("Next page"));
  expect(pending?.aborted).toBe(true);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect((screen.getByLabelText("draft") as HTMLInputElement).value).toBe("keep me");
});

it("localizes disclosure and model provenance in German while keeping fleet and model text literal", async () => {
  localStorage.setItem("locale", "de");
  const facts = Object.keys(de.explain.withheld).map((value, i) => ({ kind: i ? "script_status" : "privacy", label: "Disclosure", value, reference: null }));
  const [ask] = show(async () => ({ ...base, facts: [...facts, ...base.facts], summary: "Application changed.", inference: "Possibly related." }));
  fireEvent.click(ask);
  expect(await screen.findByText("Modellzusammenfassung · Apple Foundation Models / system")).toBeTruthy();
  expect(screen.getByRole("note").textContent).toBe(de.explain.qualityWarning);
  for (const value of Object.values(de.explain.withheld)) expect(screen.getAllByText(value)).toHaveLength(2);
  for (const literal of ["Current observation", "Application changed.", "Possibly related."]) expect(screen.getByText(literal)).toBeTruthy();
});

it("keeps the selected membership bucket on the request and evidence links", async () => {
  const bucket = JSON.stringify({ connectionId: 7, rules: [{ field: "attribute", key: "group:7:A:B", operator: "is", value: "member" }] });
  const [ask] = show(async () => base, scope, bucket);
  fireEvent.click(ask);
  const link = await screen.findByRole("link", { name: "Verified row" });
  expect(new URL((link as HTMLAnchorElement).href).searchParams.get("deviceScope")).toBe(bucket);
  expect(vi.mocked(apiRequest).mock.lastCall?.[1]?.json).toMatchObject({ deviceScope: JSON.parse(bucket) });
});
it.each([["invalid", undefined], ["invalid", scope], [scope, "invalid"]])("rejects invalid page or table scope %s / %s", async (pageScope, tableScope) => {
  const read = vi.fn(async () => base);
  const [ask] = show(read, pageScope, tableScope);
  fireEvent.click(ask);
  expect((await screen.findByRole("alert")).textContent).toBe(en.explain.error[422]);
  expect(read).not.toHaveBeenCalled();
});
it("explains an empty read when every source is off", async () => {
  const [ask] = show(async () => ({ ...base, facts: [], omittedSources: ["inventory", "change_log", "definitions"] }));
  fireEvent.click(ask);
  expect(await screen.findByText(en.explain.empty)).toBeTruthy();
  for (const word of Object.values(en.explain.sources)) expect(screen.getByText(word)).toBeTruthy();
  expect(screen.queryByText(en.explain.summary)).toBeNull();
});

it.each([scope, null])("keeps the Mac link exact and only offers a reachable definition row for scope %s", async raw => {
  const definition = { target: "change", key: "49" };
  const [ask] = show(async () => ({ ...base, facts: [...base.facts,
    { kind: "definition_change", label: "Related change", value: "Extension attribute script changed", reference: definition },
    { kind: "operation", label: "Operation", value: "changed", reference: definition }] }), raw);
  fireEvent.click(ask);
  await screen.findByText("Extension attribute script changed");
  const links = screen.getAllByRole("link").map(a => new URL((a as HTMLAnchorElement).href).searchParams);
  expect(links.map(p => p.get("changeId"))).toEqual(raw ? ["47"] : ["47", "49", "49"]);
  expect(links.every(p => p.get("deviceScope") === raw)).toBe(true);
  expect(!!screen.queryByText(en.explain.scopedDefinition)).toBe(raw !== null);
});

it("leads with the reader's sentences and their sources, and keeps every other fact behind a closed disclosure", async () => {
  const attribute = { target: "attribute", key: "ea:7:201" }, group = { target: "group", key: "group:7:311" };
  const [ask] = show(async () => ({ ...base, reason: "flag_off", facts: [
    { kind: "lead", label: "Ring", value: "This Mac's Ring is Pilot.", reference: attribute },
    { kind: "lead", label: "Pilot Macs", value: "Jamf lists it in Pilot Macs.", reference: group },
    { kind: "lead", label: "Policy scope: not collected", value: "Policy scope is not collected.", reference: null },
    { kind: "description", label: "Description", value: "A rollout wave.", reference: attribute },
    { kind: "os", label: "OS version", value: "14.6.1", reference: null }] }));
  fireEvent.click(ask);
  const lead = await screen.findByRole("region", { name: en.explain.lead });
  expect(lead.querySelector("p")?.textContent).toBe("This Mac's Ring is Pilot. Jamf lists it in Pilot Macs. Policy scope is not collected.");
  expect([...lead.querySelectorAll("li")].map(item => item.textContent)).toEqual(["Ring: A rollout wave.", "Pilot Macs", "Policy scope: not collected"]);
  expect([...lead.querySelectorAll("a")].map(link => link.getAttribute("href")?.split("?")[0])).toEqual(["/devices/attributes/ea%3A7%3A201", "/devices/groups/7/311"]);
  const evidence = screen.getByText(en.explain.evidence + " (2)").closest("details")!;
  expect(evidence.open).toBe(false);
  expect(evidence.textContent).toContain("OS version");
  expect(screen.queryByRole("heading", { name: en.explain.verified })).toBeNull();
  expect(screen.getByText(en.explain.reason.flag_off)).toBeTruthy();
});
