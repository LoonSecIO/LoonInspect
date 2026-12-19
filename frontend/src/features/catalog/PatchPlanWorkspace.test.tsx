// @vitest-environment jsdom
import { LocaleProvider } from "@/i18n/LocaleContext";
import { createRef, useState, type ReactElement } from "react";
import { act, cleanup, fireEvent, render as renderPage, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { PatchPlanWorkspace, type PatchPlanActions } from "./PatchPlanWorkspace";
import { planCopy } from "./planCopy";
import { forgetReviewDraft, forgetSubmittedReviewDraft, readReviewDraft, rememberReviewDraft } from "./patchPlanDraft";
import type { PatchPlan } from "./patchPlanTypes";

vi.mock("@/config/api", async importOriginal => ({ ...await importOriginal<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => access.write, useAuthStore: () => ({ id: "operator", tenant: { id: "tenant" } }) }));
function render(page: ReactElement) { return renderPage(page, { wrapper: LocaleProvider }); }
const access = { write: true };
const request = vi.mocked(apiRequest);
const appHash = "a".repeat(32);
const plan: PatchPlan = {
  id: "saved-plan", title: "Engineering pilot", createdAt: "2026-11-22T18:00:00Z", createdBy: "Operator", revision: 1,
  sha256: "a".repeat(64), researchStatus: "not_started", researchStartedAt: null, research: null,
  snapshot: { organization: "Example", status: "Draft", asOf: "2026-11-22T18:00:00Z", scope: { match: "all", rules: [] },
    scopeDescription: ["Managed Engineering Macs"], scopedDevices: 5, applicationDevices: 2, sources: [], limitations: ["Draft plan"],
    applications: [{ appHash, name: "GitHub Desktop.app", bundleId: "com.github.GitHubClient", devices: 2, status: "draft",
      targetVersion: "3.4.14", versions: [], options: [], gaps: ["Verify Jamf configuration"], steps: ["Verify identity", "Pilot in Jamf"] }] },
};
beforeEach(() => {
  access.write = true;
  sessionStorage.clear();
  request.mockImplementation(async (path, options) => {
    if (path.endsWith("ai-status")) return { available: true, reason: null, providers: [{ provider: "openai_compatible", model: "qwen3.8:27b-mlx" }] };
    if (path === "/application-patch-plans" && !options?.method) return [{ ...plan, applications: plan.snapshot.applications }];
    if (options?.method === "PATCH") return { ...plan, revision: 2, snapshot: { ...plan.snapshot, operatorReview: options.json } };
    return plan;
  });
});
afterEach(() => { cleanup(); localStorage.removeItem("locale"); vi.restoreAllMocks(); forgetReviewDraft("looninspect.patch-review.tenant.operator.saved-plan"); forgetReviewDraft("looninspect.patch-review.tenant.operator.other-plan"); vi.clearAllMocks(); });

describe("Installed Applications patch plans", () => {
  it("shows a next check instead of a link when a source URL was withheld", async () => {
    const original = request.getMockImplementation()!;
    const withheld: PatchPlan = { ...plan, snapshot: { ...plan.snapshot, applications: [{ ...plan.snapshot.applications[0],
      options: [{ source: "Jamf Patch", title: "Synthetic title", reference: "title", status: "catalog_match", targetVersion: "2",
        url: "", observedAt: null, sourceRevision: "synthetic", detail: "Verify source identity." }] }] } };
    request.mockImplementation((path, options) => path === "/application-patch-plans/saved-plan"
      ? Promise.resolve(withheld) : original(path, options));
    render(<MemoryRouter><PatchPlanWorkspace ref={createRef()} scope='{"match":"all","rules":[]}' selected={[]}
      planId="saved-plan" onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
    expect(await screen.findByText("Source URL withheld. Check the configured catalog address.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "View source" })).toBeNull();
  });

  it("builds the selected app with the exact applied device filter", async () => {
    const actions = createRef<PatchPlanActions>();
    const onOpen = vi.fn();
    const scope = JSON.stringify({ match: "all", connectionId: 4, rules: [{ field: "managed", operator: "is", value: "true", key: "" }] });
    render(<MemoryRouter><PatchPlanWorkspace ref={actions} scope={scope} selected={[appHash]} planId={null} onOpen={onOpen} onClear={vi.fn()} /></MemoryRouter>);
    await act(async () => { actions.current?.build([appHash]); });
    expect(request).toHaveBeenCalledWith("/application-patch-plans", expect.objectContaining({ method: "POST", json: {
      scope: JSON.parse(scope), appHashes: [appHash], title: "Application patch plan" } }));
    expect(onOpen).toHaveBeenCalledWith("saved-plan");
  });

  it("explains an invalid device scope from a direct planning link without creating a plan", async () => {
    render(<MemoryRouter><PatchPlanWorkspace scope="invalid-json" selected={[appHash]} planId={null} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "Build plan for 1 selected app" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveProperty("textContent", expect.stringContaining("device scope is invalid"));
    expect(alert.className).toContain("text-destructive");
    expect(request.mock.calls.some(([, options]) => options?.method === "POST")).toBe(false);
  });

  it("blocks export until visible review notes have been saved to a new revision", async () => {
    render(<MemoryRouter><PatchPlanWorkspace ref={createRef()} scope='{"match":"all","rules":[]}' selected={[]}
      planId="saved-plan" onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
    const owner = await screen.findByLabelText("Plan owner");
    const exporter = screen.getByRole("button", { name: "Export plan as PDF" }) as HTMLButtonElement;
    expect(exporter.disabled).toBe(false);
    fireEvent.change(owner, { target: { value: "Endpoint engineering" } });
    expect(exporter.disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Refresh plans and AI" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Save review notes" }));
    await waitFor(() => expect(exporter.disabled).toBe(false));
    expect(request).toHaveBeenCalledWith("/application-patch-plans/saved-plan", expect.objectContaining({ method: "PATCH",
      json: expect.objectContaining({ owner: "Endpoint engineering", revision: 1 }) }));
    expect(screen.getByText(/revision 2/)).toBeTruthy();
  });

  it("uses an explicit AI choice for background investigation", async () => {
    render(<MemoryRouter><PatchPlanWorkspace ref={createRef()} scope='{"match":"all","rules":[]}' selected={[]}
      planId="saved-plan" onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
    fireEvent.click(await screen.findByLabelText("Include AI review priorities"));
    fireEvent.click(await screen.findByRole("button", { name: "Investigate patch methods" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("/application-patch-plans/saved-plan/research", expect.objectContaining({
      method: "POST", json: { installomator: true, provider: "openai_compatible" } })));
  });

  it("keeps export blocked when notes change during a refresh of the same revision", async () => {
    render(<MemoryRouter><PatchPlanWorkspace ref={createRef()} scope='{"match":"all","rules":[]}' selected={[]}
      planId="saved-plan" onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
    const owner = await screen.findByLabelText("Plan owner");
    const original = request.getMockImplementation()!;
    let finish!: (value: PatchPlan) => void;
    const pending = new Promise<PatchPlan>(resolve => { finish = resolve; });
    request.mockImplementation((path, options) => path === "/application-patch-plans/saved-plan" && !options?.method
      ? pending : original(path, options));
    fireEvent.click(screen.getByRole("button", { name: "Refresh plans and AI" }));
    fireEvent.change(owner, { target: { value: "Unsaved owner" } });
    await act(async () => { finish({ ...plan }); });
    expect((screen.getByLabelText("Plan owner") as HTMLTextAreaElement).value).toBe("Unsaved owner");
    expect((screen.getByRole("button", { name: "Export plan as PDF" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("does not replace the selected plan when an earlier plan's save finishes", async () => {
    const original = request.getMockImplementation()!;
    let finish!: (value: PatchPlan) => void;
    const pending = new Promise<PatchPlan>(resolve => { finish = resolve; });
    const other = { ...plan, id: "other-plan", title: "Another pilot" };
    request.mockImplementation((path, options) => options?.method === "PATCH" ? pending
      : path === "/application-patch-plans/other-plan" ? Promise.resolve(other) : original(path, options));
    const actions = createRef<PatchPlanActions>();
    const view = (id: string) => <MemoryRouter><PatchPlanWorkspace ref={actions} scope='{"match":"all","rules":[]}' selected={[]}
      planId={id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>;
    const rendered = render(view("saved-plan"));
    fireEvent.change(await screen.findByLabelText("Plan owner"), { target: { value: "Owner" } });
    fireEvent.click(screen.getByRole("button", { name: "Save review notes" }));
    rendered.rerender(view("other-plan"));
    await screen.findByRole("heading", { name: "Another pilot" });
    await act(async () => { finish({ ...plan, revision: 2 }); });
    expect(screen.getByRole("heading", { name: "Another pilot" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Export plan as PDF" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("restores unsaved notes and keeps export blocked when reopening a plan", async () => {
    const actions = createRef<PatchPlanActions>();
    const view = (id: string | null) => <MemoryRouter><PatchPlanWorkspace ref={actions} scope='{"match":"all","rules":[]}' selected={[]}
      planId={id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>;
    const rendered = render(view("saved-plan"));
    fireEvent.change(await screen.findByLabelText("Plan owner"), { target: { value: "Discarded owner" } });
    rendered.rerender(view(null));
    rendered.rerender(view("saved-plan"));
    await waitFor(() => expect((screen.getByLabelText("Plan owner") as HTMLTextAreaElement).value).toBe("Discarded owner"));
    expect((screen.getByRole("button", { name: "Export plan as PDF" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

it("keeps an unsaved review across navigation when browser storage fails", async () => {
  const view = (id: string | null) => <MemoryRouter><PatchPlanWorkspace scope='{"match":"all","rules":[]}' selected={[]}
    planId={id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>;
  const rendered = render(view("saved-plan"));
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Storage unavailable"); });
  fireEvent.change(await screen.findByLabelText("Plan owner"), { target: { value: "Unsaved tab draft" } });
  expect(screen.getByText(/Browser storage is unavailable/)).toBeTruthy();
  rendered.rerender(view(null));
  const leaving = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(leaving);
  expect(leaving.defaultPrevented).toBe(true);
  rendered.rerender(view("saved-plan"));
  expect((await screen.findByLabelText("Plan owner") as HTMLTextAreaElement).value).toBe("Unsaved tab draft");
  expect((screen.getByRole("button", { name: "Export plan as PDF" }) as HTMLButtonElement).disabled).toBe(true);
});


it("clears the matching persisted draft when a save succeeds after navigation", async () => {
  const original = request.getMockImplementation()!;
  let finish!: (value: PatchPlan) => void;
  const pending = new Promise<PatchPlan>(resolve => { finish = resolve; });
  let saved = false;
  const next = { ...plan, revision: 2, snapshot: { ...plan.snapshot, operatorReview: { owner: "Owner" } } };
  request.mockImplementation((path, options) => options?.method === "PATCH" ? pending
    : path === "/application-patch-plans/saved-plan" && saved ? Promise.resolve(next) : original(path, options));
  const view = (id: string | null) => <MemoryRouter><PatchPlanWorkspace scope='{"match":"all","rules":[]}' selected={[]}
    planId={id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>;
  const rendered = render(view("saved-plan"));
  fireEvent.change(await screen.findByLabelText("Plan owner"), { target: { value: "Owner" } });
  fireEvent.click(screen.getByRole("button", { name: "Save review notes" }));
  rendered.rerender(view(null));
  saved = true;
  await act(async () => { finish(next); });
  rendered.rerender(view("saved-plan"));
  await waitFor(() => expect(screen.getByText("Example · revision 2 · Draft")).toBeTruthy());
  expect(screen.queryByText(/This draft is from revision/)).toBeNull();
  expect((screen.getByRole("button", { name: "Export plan as PDF" }) as HTMLButtonElement).disabled).toBe(false);
});


it("preserves newer draft edits when an earlier save finishes after navigation", async () => {
  const original = request.getMockImplementation()!;
  let finish!: (value: PatchPlan) => void;
  const pending = new Promise<PatchPlan>(resolve => { finish = resolve; });
  request.mockImplementation((path, options) => options?.method === "PATCH" ? pending : original(path, options));
  const view = (id: string | null) => <MemoryRouter><PatchPlanWorkspace scope='{"match":"all","rules":[]}' selected={[]}
    planId={id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>;
  const rendered = render(view("saved-plan"));
  fireEvent.change(await screen.findByLabelText("Plan owner"), { target: { value: "Submitted owner" } });
  fireEvent.click(screen.getByRole("button", { name: "Save review notes" }));
  rendered.rerender(view(null)); rendered.rerender(view("saved-plan"));
  fireEvent.change(await screen.findByLabelText("Plan owner"), { target: { value: "Newer owner" } });
  await act(async () => { finish({ ...plan, revision: 2 }); });
  expect(JSON.parse(sessionStorage.getItem("looninspect.patch-review.tenant.operator.saved-plan")!).values.owner).toBe("Newer owner");
  expect((screen.getByLabelText("Plan owner") as HTMLTextAreaElement).value).toBe("Newer owner");
  expect((screen.getByRole("button", { name: "Export plan as PDF" }) as HTMLButtonElement).disabled).toBe(true);
});


it("does not clear a newer draft revision even when its note values match the completed save", () => {
  const key = "looninspect.patch-review.tenant.operator.saved-plan";
  const values = { owner: "Owner", window: "", pilot: "", recovery: "", exceptions: "", approval: "" };
  rememberReviewDraft(key, { revision: 2, values });
  expect(forgetSubmittedReviewDraft(key, { revision: 1, values })).toBe(true);
  expect(readReviewDraft(key)).toEqual({ revision: 2, values });
});

it("ranks the saved evidence, keeps ambiguous and unassessed apps in view and never starts a write", async () => {
  access.write = false;
  const original = request.getMockImplementation()!;
  const app = plan.snapshot.applications[0];
  const option = { source: "Jamf Patch", title: "Browser", reference: "key", status: "catalog_match",
    targetVersion: "2", url: "", observedAt: null, sourceRevision: "r", detail: "Check the package" };
  const risk = { assessment: "covered" as const, counts: { critical: 1, high: 0, medium: 0, low: 0, kev: 1, total: 1 },
    assessedDeviceCount: 2, devicesWithUnknownBuilds: 0, assessedBuildCount: 1, unknownBuildCount: 0, averagePerAssessedDevice: 0.5 };
  const off = { ...risk, assessment: "off" as const, counts: null, assessedDeviceCount: 0, unknownBuildCount: 1, averagePerAssessedDevice: null };
  const applications = [
    { ...app, appHash: "a", name: "Notes", targetVersion: null, vulnerabilities: off },
    { ...app, appHash: "b", name: "Ambiguous", targetVersion: null, options: [{ ...option, status: "identity_review" }], vulnerabilities: risk },
    { ...app, appHash: "c", name: "Browser", targetVersion: "2", options: [option], vulnerabilities: risk,
      versions: [{ version: "1", shortVersion: null, devices: 2, relation: "older" }] }
  ];
  request.mockImplementation((path, options) => path.endsWith("/saved-plan")
    ? Promise.resolve({ ...plan, snapshot: { ...plan.snapshot, applications } }) : original(path, options));
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Review order" });
  const rows = document.querySelectorAll("li[id^='plan-app'] summary");
  expect(rows).toHaveLength(3);
  expect(rows[0].textContent).toMatch(/Browser.*1 KEV.*Review pilot.*Older build on 2 Macs/);
  expect(rows[1].textContent).toContain("Verify identity");
  expect(rows[2].textContent).toMatch(/Notes.*Findings at plan creationNot assessed.*Find target/);
  expect(rows[2].textContent).not.toContain("0 known");
  // Viewer and Auditor export too, so they read what the PDF leaves out.
  expect(screen.getByRole("button", { name: "Export plan as PDF" })).toBeTruthy();
  expect(screen.getByText("The PDF lists apps in report order, without ranks or next actions.")).toBeTruthy();
  expect(screen.queryByText("Save review notes")).toBeNull();
  expect(screen.queryByText("Investigate patch methods")).toBeNull();
  expect(screen.queryByLabelText("Include AI review priorities")).toBeNull();
  const inventory = screen.getByRole("link", { name: "View current installed apps in this scope" }).getAttribute("href")!;
  expect(new URLSearchParams(inventory.split("?")[1]).get("deviceScope")).toBe(JSON.stringify(plan.snapshot.scope));
  expect(request.mock.calls.every(([,options]) => !options?.method)).toBe(true);
});

it("labels a restored conflict in German and prevents export until it is resolved", async () => {
  localStorage.setItem("locale", "de");
  rememberReviewDraft("looninspect.patch-review.tenant.operator.saved-plan", { revision: 2, values: { owner: "Ops", window: "", pilot: "", recovery: "", exceptions: "", approval: "" } });
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Prüfreihenfolge" });
  expect(screen.getByText("Entwurf aus Revision 2, gespeichert ist Revision 1. Benötigte Notizen kopieren und Entwurf verwerfen.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Notizen speichern" }).getAttribute("aria-disabled")).toBe("true");
  expect(screen.getByRole("button", { name: "Plan als PDF exportieren" })).toHaveProperty("disabled", true);
});

it("sends nothing but reads when a writer arrives from a planning link with selected apps", async () => {
  render(<MemoryRouter><PatchPlanWorkspace scope='{"match":"all","rules":[]}' selected={[appHash, "b".repeat(32)]} planId={null}
    onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  expect(await screen.findByRole("button", { name: "Build plan for 2 selected apps" })).toBeTruthy();
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
  expect(request.mock.calls.length).toBeGreaterThan(0);
  expect(request.mock.calls.filter(([, options]) => options?.method)).toEqual([]);
});

it("announces the investigation outcome in a status region that the poll updates", async () => {
  const original = request.getMockImplementation()!;
  let current: PatchPlan = { ...plan, researchStatus: "running" };
  request.mockImplementation((path, options) => path === "/application-patch-plans/saved-plan" && !options?.method
    ? Promise.resolve(current) : original(path, options));
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  const status = await screen.findByText("Running in the background");
  expect(status.getAttribute("role")).toBe("status");
  current = { ...plan, revision: 2, researchStatus: "completed",
    research: { detail: "Background investigation completed; review its findings before deployment." } };
  fireEvent.click(screen.getByRole("button", { name: "Refresh plans and AI" }));
  await waitFor(() => expect(status.textContent).toBe("Completed · Background investigation completed; review its findings before deployment."));
  expect(screen.getByRole("heading", { name: "Investigation" })).toBeTruthy();
});

// docs/ai-threat-model.md T4 (#1143). The reply's model name is the one endpoint-chosen string this page shows.
it("shows the AI result and the reply's model name as text, never as markup or a link", async () => {
  const original = request.getMockImplementation()!;
  const model = '<img src=x onerror="alert(1)"> [open](https://example.invalid/model) <a href="https://example.invalid/a">a</a>';
  const detail = "AI selected review priorities. <script>alert(1)</script> **bold** https://example.invalid/detail";
  let ai: NonNullable<PatchPlan["research"]>["ai"] = { status: "completed", provider: "openai_compatible", requestedModel: "asked",
    reportedModel: model, detail, priorities: { [appHash]: [2] } };
  request.mockImplementation((path, options) => path === "/application-patch-plans/saved-plan" && !options?.method
    ? Promise.resolve({ ...plan, revision: 3, researchStatus: "completed", research: { detail: "Background investigation completed.", ai } })
    : original(path, options));
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  const line = await screen.findByText(`openai_compatible · ${model} · ${detail}`);
  expect([line.tagName, line.children.length]).toEqual(["P", 0]); // One text node: nothing in it became an element.
  expect(document.querySelector("img, script, b")).toBeNull();
  const links = () => [...document.querySelectorAll("a")].map(a => a.getAttribute("href") ?? "").filter(href => href.includes("example.invalid"));
  expect(links()).toEqual([]);
  // The codes reach the page as the mark on the step they number, in the page's own words.
  expect([...document.querySelectorAll("li[id^='plan-app'] ol > li")].map(li => li.textContent)).toEqual(["Verify identity", "Pilot in JamfAI review priority"]);
  // Without a reported name the page shows the one that was asked for; a refusal shows its sentence and no model.
  ai = { ...ai, reportedModel: undefined };
  fireEvent.click(screen.getByRole("button", { name: "Refresh plans and AI" }));
  expect(await screen.findByText(`openai_compatible · asked · ${detail}`)).toBeTruthy();
  const refused = "AI review priorities were not requested, and nothing from this plan was sent to the AI provider: the evidence for this plan's 50 applications is 71,831 bytes.";
  ai = { status: "unavailable", provider: "openai_compatible", detail: refused };
  fireEvent.click(screen.getByRole("button", { name: "Refresh plans and AI" }));
  expect(await screen.findByText(`openai_compatible · ${refused}`)).toBeTruthy();
  expect(document.body.textContent).not.toContain("AI review priority");
  expect(links()).toEqual([]);
});

it("labels saved evidence as saved, with its source dated and the PDF order stated beside Export", async () => {
  const original = request.getMockImplementation()!;
  const source = { asOf: "2026-11-20T00:00:00Z", release: "2026-11-20.1" };
  request.mockImplementation((path, options) => path === "/application-patch-plans/saved-plan" && !options?.method
    ? Promise.resolve({ ...plan, snapshot: { ...plan.snapshot, vulnerabilitySource: source } }) : original(path, options));
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Review order" });
  expect(screen.getByText(`1 app on 2 of 5 Macs in scope · Inventory snapshot ${new Date(plan.snapshot.asOf).toLocaleString("en")}`)).toBeTruthy();
  expect(screen.getByText("The PDF lists apps in report order, without ranks or next actions.")).toBeTruthy();
  expect(screen.getByText(`Vulnerability source dated ${new Date(source.asOf).toLocaleString("en")} · release 2026-11-20.1`)).toBeTruthy();
  expect(screen.getByText(`Prepared by Operator · ${new Date(plan.createdAt).toLocaleString("en")}`)).toBeTruthy();
  expect(screen.getAllByText("Findings at plan creation").length).toBe(1);
  expect(document.body.textContent).not.toContain("Current findings");
});

it("says when no vulnerability corpus answered for a saved plan", async () => {
  const original = request.getMockImplementation()!;
  request.mockImplementation((path, options) => path === "/application-patch-plans/saved-plan" && !options?.method
    ? Promise.resolve({ ...plan, snapshot: { ...plan.snapshot, vulnerabilitySource: { asOf: null, release: null } } }) : original(path, options));
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  await screen.findByRole("heading", { name: "Review order" });
  expect(screen.getByText("Evidence and limitations").closest("details")!.textContent)
    .toContain("No vulnerability corpus answered when this plan was built.");
});

it("words statuses, the AI reason and the discard question in German", async () => {
  localStorage.setItem("locale", "de");
  const original = request.getMockImplementation()!;
  request.mockImplementation((path, options) => path.endsWith("ai-status")
    ? Promise.resolve({ available: false, reason: "flag_off", providers: [] }) : original(path, options));
  const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  expect((await screen.findByText("Nicht gestartet")).getAttribute("role")).toBe("status");
  expect(await screen.findByText("Die KI-Funktionen sind ausgeschaltet.")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Verantwortlich"), { target: { value: "Ops" } });
  fireEvent.click(screen.getByRole("button", { name: "Entwurf verwerfen" }));
  expect(ask).toHaveBeenCalledWith("Ungespeicherte Notizen verwerfen?");
  expect((screen.getByLabelText("Verantwortlich") as HTMLTextAreaElement).value).toBe("Ops");
});

it.each([["not_started", "Nicht gestartet"], ["running", "Läuft im Hintergrund"], ["completed", "Abgeschlossen"],
  ["failed", "Fehlgeschlagen"], ["interrupted", "Unterbrochen"]])("announces the investigation status %s in German", async (researchStatus, words) => {
  localStorage.setItem("locale", "de");
  const original = request.getMockImplementation()!;
  request.mockImplementation((path, options) => path === "/application-patch-plans/saved-plan" && !options?.method
    ? Promise.resolve({ ...plan, researchStatus }) : original(path, options));
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  expect((await screen.findByText(words)).getAttribute("role")).toBe("status");
});

it.each([["flag_off", "Die KI-Funktionen sind ausgeschaltet."], ["consent_off", "KI-Inferenz ist unter Datenfreigabe ausgeschaltet."],
  ["no_provider", "Es ist kein KI-Anbieter gespeichert."], ["unreachable", "KI-Verfügbarkeit konnte nicht geprüft werden."],
  ["rate_limited", "KI nicht verfügbar · rate limited"]])("says in German why AI is unavailable: %s", async (reason, words) => {
  localStorage.setItem("locale", "de");
  const original = request.getMockImplementation()!;
  // The page words an unanswered status check as unreachable itself; the server names the rest.
  request.mockImplementation((path, options) => !path.endsWith("ai-status") ? original(path, options)
    : reason === "unreachable" ? Promise.reject(new Error("offline")) : Promise.resolve({ available: false, reason, providers: [] }));
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  expect(await screen.findByText(words)).toBeTruthy();
});

it("gives every English plan string a German counterpart", () => {
  const keys = (copy: object, path = ""): string[] => Object.entries(copy).flatMap(([key, value]) =>
    typeof value === "object" ? keys(value, `${path}${key}.`) : [`${path}${key}`]).sort();
  expect(keys(planCopy.de)).toEqual(keys(planCopy.en));
});

it("exports the saved revision it shows", async () => {
  const names: string[] = [];
  // jsdom has no object URLs; these stay for the rest of this file so the export's delayed revoke has one to call.
  Object.assign(URL, { createObjectURL: vi.fn(() => "blob:plan"), revokeObjectURL: vi.fn() });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { names.push(this.download); });
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "Export plan as PDF" }));
  await waitFor(() => expect(names).toEqual(["patch-plan-saved-plan-r1.pdf"]));
  expect(request).toHaveBeenCalledWith("/application-patch-plans/saved-plan/pdf?revision=1", { responseType: "blob" });
});

it("lists recent plans when nothing is open and opens the one chosen", async () => {
  const onOpen = vi.fn();
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={null} onOpen={onOpen} onClear={vi.fn()} /></MemoryRouter>);
  expect(await screen.findByRole("heading", { name: "Recent plans" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Engineering pilot/ }));
  expect(onOpen).toHaveBeenCalledWith("saved-plan");
});

it("leaves the keyboard on the saved-plans select when New plan's Clear selection goes (#1195)", async () => {
  function Page() {
    const [selected, setSelected] = useState([appHash]);
    return <PatchPlanWorkspace scope="{}" selected={selected} planId={null} onOpen={vi.fn()} onClear={() => setSelected([])} />;
  }
  render(<MemoryRouter><Page /></MemoryRouter>);
  const clear = await screen.findByRole("button", { name: "Clear selection" });
  clear.focus();
  fireEvent.click(clear);
  expect(screen.queryByRole("heading", { name: "New plan" })).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole("combobox", { name: "Saved patch plans" }));
});

it("leaves the keyboard on Save when Discard draft goes, on Discard draft when the question is declined, and saves nothing while idle (#1195)", async () => {
  const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
  render(<MemoryRouter><PatchPlanWorkspace scope="{}" selected={[]} planId={plan.id} onOpen={vi.fn()} onClear={vi.fn()} /></MemoryRouter>);
  fireEvent.change(await screen.findByLabelText("Plan owner"), { target: { value: "Ops" } });
  const discard = screen.getByRole("button", { name: "Discard draft" }), save = screen.getByRole("button", { name: "Save review notes" });
  expect(save.hasAttribute("aria-disabled")).toBe(false);
  discard.focus();
  fireEvent.click(discard);
  expect(document.activeElement).toBe(discard);
  ask.mockReturnValue(true);
  fireEvent.click(discard);
  expect(screen.queryByRole("button", { name: "Discard draft" })).toBeNull();
  expect(document.activeElement).toBe(save);
  // With nothing to save it is dimmed and still focusable, and sits in no form. A pointer press,
  // Enter and Space each reach the page as a click (jsdom sends the keys without it): none saves.
  expect(save.getAttribute("aria-disabled")).toBe("true");
  expect(save).toMatchObject({ disabled: false, type: "button", form: null });
  for (const key of ["", "Enter", " "]) { if (key) { fireEvent.keyDown(save, { key }); fireEvent.keyUp(save, { key }); } fireEvent.click(save); }
  expect(request.mock.calls.filter(([, options]) => options?.method === "PATCH")).toEqual([]);
});
