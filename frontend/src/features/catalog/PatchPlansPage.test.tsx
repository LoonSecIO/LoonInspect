// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { policyPlanHref } from "@/features/patchPolicy/policyDraft";
import { PatchPlansPage } from "./PatchPlansPage";
import { ApplicationsOverviewPage } from "@/features/devices/ApplicationsOverviewPage";
import { CatalogPage } from "./CatalogPage";

vi.mock("./PatchPlanWorkspace", () => ({ PatchPlanWorkspace: (props: { planId: string | null; selected: string[]; onOpen: (id: string) => void }) =>
  <div><output aria-label="Selected plan">{props.planId}</output><output aria-label="Selected apps">{props.selected.join(",")}</output>
    <button onClick={() => props.onOpen("second")}>Open second plan</button></div> }));
function History() {
  const nav = useNavigate(); const location = useLocation();
  return <><output aria-label="Location">{location.pathname}{location.search}</output><button onClick={() => nav(-1)}>Back</button><button onClick={() => nav(1)}>Forward</button></>;
}
function page(url: string) {
  return render(<MemoryRouter initialEntries={[url]}><Routes>
    <Route path="/patch-plans" element={<LocaleProvider><PatchPlansPage /></LocaleProvider>} />
    <Route path="/devices/applications" element={<ApplicationsOverviewPage />} />
    <Route path="/devices/applications/catalog" element={<CatalogPage />} />
  </Routes><History /></MemoryRouter>);
}
afterEach(cleanup);
it.each(["/devices/applications", "/devices/applications/catalog"])("preserves legacy saved-plan links from %s", async path => {
  page(`${path}?plan=first&severity=high&severity=critical&hasKev=true`);
  expect(await screen.findByRole("heading", { name: "Patch Plans" })).toBeTruthy();
  expect(screen.getByLabelText("Selected plan").textContent).toBe("first");
  const url = new URL(screen.getByLabelText("Location").textContent!, "https://example.invalid");
  expect(url.pathname).toBe("/patch-plans"); expect(url.searchParams.getAll("severity")).toEqual(["high", "critical"]);
});
it("keeps saved-plan selection in browser history and on a fresh page load", async () => {
  const view = page("/patch-plans?plan=first&appHash=a&appHash=a");
  expect(screen.getByLabelText("Selected apps").textContent).toBe("a");
  fireEvent.click(screen.getByRole("button", { name: "Open second plan" }));
  expect(screen.getByLabelText("Selected plan").textContent).toBe("second");
  expect(screen.getByLabelText("Selected apps").textContent).toBe("");
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByLabelText("Selected plan").textContent).toBe("first");
  fireEvent.click(screen.getByRole("button", { name: "Forward" }));
  expect(screen.getByLabelText("Selected plan").textContent).toBe("second");
  const url = screen.getByLabelText("Location").textContent!;
  view.unmount(); page(url);
  expect(screen.getByLabelText("Selected plan").textContent).toBe("second");
});

it("shows the proposed Jamf timing only while the policy app is selected", () => {
  page(policyPlanHref("app", '{"rules":[]}', { source: "jamf", stop: "1d", calendar: "complete", name: "Example & Co", track: "Stable" }));
  expect(screen.getByRole("heading", { name: "Proposed patch policy · Example & Co" })).toBeTruthy();
  expect(screen.getByText("Stable · Jamf · Enforcement delay · 1 day")).toBeTruthy();
  expect(screen.getByText(/end of June 2\./)).toBeTruthy();
  expect(screen.getByText(/affected configuration, CVSS score and non-rejected status/)).toBeTruthy();
  expect(screen.getByLabelText("Selected apps").textContent).toBe("app");
  expect(screen.getByLabelText("Selected plan").textContent).toBe("");
  fireEvent.click(screen.getByRole("button", { name: "Open second plan" }));
  expect(screen.getByLabelText("Location").textContent).not.toContain("policy");
  expect(screen.queryByText(/Proposed patch policy/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByText(/end of June 2\./)).toBeTruthy();
});

it("does not allow an incomplete policy link to default to all devices", () => {
  page("/patch-plans?appHash=app&policyApp=Example&policyTrack=Stable&policySource=jamf&policyDelay=7d&policyCalendar=published");
  expect(screen.getByRole("alert").textContent).toContain("incomplete");
  expect(screen.queryByLabelText("Selected apps")).toBeNull();
});

it("uses the German Fleet review copy for same-day enforcement", () => {
  localStorage.setItem("locale", "de");
  try {
    page(policyPlanHref("app", "{}", { source: "fleet", stop: "0d", calendar: "published", name: "Example", track: "Stable" }));
    expect(screen.getByText("Stable · Fleet · Wartezeit bis zur Durchsetzung · 0 Tage")).toBeTruthy();
    expect(screen.getByText(/am 1. Juni zum Tagesende/)).toBeTruthy();
    expect(screen.getByText(/Veröffentlichungsdatum jeder CVE/)).toBeTruthy();
    expect(screen.getByText(/Prüfen Sie in Fleet/)).toBeTruthy();
  } finally { localStorage.removeItem("locale"); }
});

it("shows the applied scope as read-only conditions before the user builds", () => {
  const scope = { connectionId: 3, rules: [
    { match: "any", rules: [{ field: "site", operator: "is", value: "HQ" }, { field: "managed", value: "true" }] },
    { field: "contact", operator: "within", value: "7" }
  ] };
  page(policyPlanHref("app", JSON.stringify(scope), { source: "jamf", stop: "1d", calendar: "published", name: "Example", track: "Stable" }));
  const summary = screen.getByText("Current Macs with this app").parentElement!;
  expect(summary.textContent).toContain("connection 3");
  expect(summary.textContent).toContain("(Site is HQ OR Managed is Yes) AND Last contact within 7 days");
  expect(summary.querySelector("button")).toBeNull();
});
