// @vitest-environment jsdom
import { LocaleProvider } from "@/i18n/LocaleContext";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { ApplicationRisk } from "@/features/devices/applicationsApi";
import { PatchRecommendations } from "./PatchRecommendations";
import type { PatchPlan, PlannedApp } from "./patchPlanTypes";

afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

const zero = { critical: 0, high: 0, medium: 0, low: 0, kev: 0, total: 0 };
function risk(assessment: ApplicationRisk["assessment"], counts: Partial<typeof zero> | null, assessed: number, unknownBuilds: number): ApplicationRisk {
  return { assessment, counts: counts && { ...zero, ...counts }, assessedDeviceCount: assessed, devicesWithUnknownBuilds: unknownBuilds,
    assessedBuildCount: 1, unknownBuildCount: unknownBuilds, averagePerAssessedDevice: counts ? (counts.total ?? 0) / Math.max(assessed, 1) : null };
}
const jamf = { source: "Jamf Patch", title: "Title", reference: "jamf", status: "catalog_match", targetVersion: "2", url: "",
  observedAt: null, sourceRevision: "r1", detail: "Jamf detail." };
function app(name: string, change: Partial<PlannedApp> = {}): PlannedApp {
  return { appHash: name.toLowerCase(), name, bundleId: `com.example.${name.toLowerCase()}`, devices: 2, status: "draft",
    targetVersion: "2", versions: [{ version: "1", shortVersion: null, devices: 2, relation: "older" }], options: [jamf],
    gaps: ["Configured Jamf deployment requires operator review."], steps: ["Verify identity", "Pilot", "Recover"], ...change };
}
function plan(applications: PlannedApp[], research: PatchPlan["research"] = null): PatchPlan {
  return { id: "p", title: "Plan", createdAt: "2026-11-22T18:00:00Z", createdBy: "Operator", revision: 1, sha256: "a".repeat(64),
    researchStatus: "not_started", researchStartedAt: null, research,
    snapshot: { organization: "Example", status: "Draft", asOf: "2026-11-22T18:00:00Z", scope: { match: "all", rules: [] },
      scopeDescription: [], scopedDevices: 50, applicationDevices: 40, sources: [], limitations: [], applications } };
}
function show(applications: PlannedApp[], research: PatchPlan["research"] = null) {
  render(<PatchRecommendations plan={plan(applications, research)} />, { wrapper: LocaleProvider });
}
function row(name: string) {
  const item = screen.getByText(name, { selector: "strong" }).closest("li")!;
  return { item, summary: item.querySelector("summary")!.textContent, detail: item.querySelector("details > div")!.textContent };
}

it("names why an app has no counts and keeps its coverage, never reading missing evidence as zero", () => {
  show([
    app("Notes", { vulnerabilities: risk("off", null, 0, 1) }),
    app("Maps", { devices: 3, vulnerabilities: risk("unknown_app", null, 0, 2) }),
    app("Legacy"),
    app("Partial", { devices: 4, vulnerabilities: risk("partial", {}, 2, 1) }),
  ]);
  expect(row("Notes").summary).toMatch(/Findings at plan creationNot assessed/);
  expect(row("Notes").detail).toContain("No vulnerability corpus answered when this plan was built. 0/2 Macs assessed · 1 unknown build");
  expect(row("Maps").summary).toMatch(/Findings at plan creationOutside the corpus/);
  expect(row("Maps").detail).toContain("No installed build was in the corpus. 0/3 Macs assessed · 2 unknown builds");
  expect(row("Legacy").summary).toMatch(/Findings at plan creationNot recorded/);
  expect(row("Legacy").detail).toContain("This plan revision has no vulnerability evidence.");
  expect(row("Legacy").detail).not.toMatch(/Macs? assessed|unknown builds?/);
  expect(row("Partial").summary).toMatch(/Findings at plan creation0 known findingsPartial coverage/);
  expect(row("Partial").detail).toContain("2/4 Macs assessed · 1 unknown build · Average per assessed Mac 0");
  for (const name of ["Notes", "Maps", "Legacy"]) expect(row(name).item.textContent).not.toMatch(/\b0 known|Average per assessed/);
  expect(document.body.textContent).not.toContain("Current findings");
});

it("names the same states in German", () => {
  localStorage.setItem("locale", "de");
  show([
    app("Notes", { vulnerabilities: risk("off", null, 0, 1) }),
    app("Maps", { vulnerabilities: risk("unknown_app", null, 0, 1) }),
    app("Legacy"),
    app("Partial", { vulnerabilities: risk("partial", {}, 1, 1) }),
  ]);
  expect(row("Notes").summary).toMatch(/Funde bei PlanerstellungNicht geprüft/);
  expect(row("Notes").detail).toContain("Bei Planerstellung antwortete kein Schwachstellen-Korpus. 0/2 Macs bewertet · 1 unbekannter Build");
  expect(row("Maps").summary).toMatch(/Funde bei PlanerstellungAußerhalb des Korpus/);
  expect(row("Legacy").summary).toMatch(/Funde bei PlanerstellungNicht erfasst/);
  expect(row("Legacy").detail).not.toMatch(/Macs? bewertet|unbekannte[rs]? Build/);
  expect(row("Partial").summary).toMatch(/0 bekannte FundeTeilweise bewertet/);
  expect(row("Partial").detail).toContain("1/2 Macs bewertet · 1 unbekannter Build · Durchschnitt je bewerteten Mac 0");
  expect(screen.getByText(/^Die Zahlen gelten je bewerteten Mac und Build, nicht je CVE: /)).toBeTruthy();
  expect(document.body.textContent).toContain("Offene Prüfpunkte bei Planerstellung");
  expect(document.body.textContent).toContain("Vorgeschlagener Rollout über Jamf");
});

it("explains the order and the counting basis in view, and names the Macs an update reaches", () => {
  show([
    app("Browser", { devices: 40, vulnerabilities: risk("covered", { kev: 1, critical: 1, total: 1 }, 40, 0),
      versions: [{ version: "1", shortVersion: null, devices: 3, relation: "older" }, { version: "2", shortVersion: null, devices: 37, relation: "at_target" }] }),
    app("Editor", { devices: 9, vulnerabilities: risk("covered", { high: 2, total: 2 }, 9, 0),
      versions: [{ version: "1", shortVersion: null, devices: 4, relation: "older" }, { version: "1.5", shortVersion: null, devices: 5, relation: "older" }] }),
  ]);
  expect(screen.getByText("Why this order?").closest("details")!.textContent).toContain(
    "KEV comes first, then critical, high and other known findings. Incomplete assessments come before confirmed zeroes.");
  const basis = screen.getByText(/not unique CVEs: one CVE on 80 Macs counts 80/);
  expect(basis.textContent).toContain("The saved plan cannot confirm how many findings an update will resolve.");
  expect(basis.closest("details")).toBeNull();
  expect(row("Browser").summary).toMatch(/^1Browser.*1 known finding · 1 KEV · 1 critical.*Review pilotOlder build on 3 Macs$/);
  expect(row("Editor").summary).toMatch(/^2Editor.*2 known findings · 2 high.*Review pilot2 builds below target$/);
});

it("tells a target that still has findings apart from a clean or incomplete one", () => {
  const atTarget = { versions: [{ version: "2", shortVersion: null, devices: 2, relation: "at_target" }] };
  show([
    app("Pinned", { ...atTarget, vulnerabilities: risk("covered", { kev: 10, critical: 10, total: 30 }, 2, 0) }),
    app("Clean", { ...atTarget, vulnerabilities: risk("covered", {}, 2, 0) }),
    app("Unread", { ...atTarget, vulnerabilities: risk("unknown_app", null, 0, 1) }),
  ]);
  const badge = (name: string) => row(name).item.querySelector("summary span.inline-block")!;
  expect(row("Pinned").summary).toMatch(/Find a fixBuilds at or above target still have findings\.$/);
  expect([badge("Pinned").textContent, badge("Pinned").className.includes("bg-muted")]).toEqual(["Find a fix", false]);
  expect(row("Clean").summary).toMatch(/No update neededAt or above target\.$/);
  expect([badge("Clean").textContent, badge("Clean").className.includes("bg-muted")]).toEqual(["No update needed", true]);
  expect(row("Unread").summary).toMatch(/Review coverageAt or above target; assessment incomplete\.$/);
  expect([badge("Unread").textContent, badge("Unread").className.includes("bg-muted")]).toEqual(["Review coverage", false]);
});

it("labels each build, source and investigation in the expanded evidence", () => {
  const read = "2026-12-01T12:00:00Z";
  const fleet = { ...jamf, source: "Fleet", title: "Fleet title", reference: "fleet", status: "identity_review", detail: "Two Fleet titles." };
  show([
    app("Viewer", { devices: 5, options: [{ ...jamf, observedAt: read, sourceRevision: "2026-11-30T12:00:00Z", url: "https://jamf.example/title" }, fleet],
      versions: [{ version: "1", shortVersion: null, devices: 3, relation: "older" }, { version: "3", shortVersion: null, devices: 2, relation: "newer" }] }),
    app("Orphan", { targetVersion: null, options: [] }),
  ], { detail: "Background investigation completed; review its findings before deployment.", applications: [
    { appHash: "viewer", status: "needs_review", detail: "A similarly named Installomator label exists.", checkedAt: read,
      url: "https://raw.githubusercontent.com/Installomator/Installomator/abc123/fragments/labels/viewer.sh", revision: "abc123", signingTeam: "ABCDE12345" },
    { appHash: "orphan", status: "not_found", detail: "No label at the derived name.", checkedAt: read, revision: "abc123",
      url: "https://raw.githubusercontent.com/Installomator/Installomator/abc123/fragments/labels/orphan.sh" },
  ], ai: { status: "completed", provider: "openai_compatible", detail: "AI selected review priorities.", priorities: { viewer: [2], orphan: [3] } } });
  const links = (name: string) => [...row(name).item.querySelectorAll("a")].map(a => `${a.textContent} → ${a.getAttribute("href")}`);
  const viewer = row("Viewer");
  const builds = [...viewer.item.querySelectorAll("details > div ul.divide-y > li")].map(li => li.textContent);
  expect(builds).toEqual(["1 · 3 MacsBelow target", "3 · 2 MacsAbove target"]);
  const options = [...viewer.item.querySelectorAll("article")].map(a => a.textContent);
  expect(options[0]).toContain(`Catalog match · Jamf detail.View sourceRead ${new Date(read).toLocaleString("en")} · revision 2026-11-30T12:00:00Z`);
  expect(options[1]).toContain("Verify identity · Two Fleet titles.");
  expect(options[1]).toContain("Read date unknown · revision r1");
  expect(options[2]).toContain("Installomator · Needs review");
  expect(options[2]).toContain(`Checked ${new Date(read).toLocaleString("en")} · signing team ABCDE12345 · commit abc123`);
  expect(links("Viewer")).toEqual(["View source → https://jamf.example/title",
    "View Installomator label → https://raw.githubusercontent.com/Installomator/Installomator/abc123/fragments/labels/viewer.sh"]);
  // A 404 keeps the derived path as evidence of what was checked; it is not a label.
  expect(links("Orphan")).toEqual(["View checked path → https://raw.githubusercontent.com/Installomator/Installomator/abc123/fragments/labels/orphan.sh"]);
  const steps = (name: string) => [...row(name).item.querySelectorAll("details > div ol > li")].map(li => li.textContent);
  expect(steps("Viewer")).toEqual(["Verify identity", "PilotAI review priority", "Recover"]);
  expect(steps("Orphan")).toEqual(["Verify identity", "Pilot", "RecoverAI review priority"]);
  const orphan = row("Orphan");
  expect(orphan.summary).toMatch(/Find targetNo confirmed target\.$/);
  expect(orphan.detail).toContain("No catalog source. Investigate patch methods or check the vendor's installer.");
  expect(orphan.detail).not.toContain("No confirmed target.");
  expect(orphan.detail).toContain("Installomator · No label found");
  expect(orphan.detail).toContain("Open review items at plan creation");
});

// docs/ai-threat-model.md T4 (#1143). The server stores only step numbers; the page is held to them too.
it("marks a step by its number alone, in the page's own words, whatever the stored priorities hold", () => {
  const stored = { viewer: [3, "<img src=x onerror=alert(1)>", "[2](https://example.invalid/step)", 9], other: [1] } as unknown as Record<string, number[]>;
  show([app("Viewer"), app("Editor")], { detail: "", ai: { status: "completed", provider: "openai_compatible", detail: "", priorities: stored } });
  const steps = (name: string) => [...row(name).item.querySelectorAll("details > div ol > li")];
  expect(steps("Viewer").map(li => li.textContent)).toEqual(["Verify identity", "Pilot", "RecoverAI review priority"]);
  expect(steps("Editor").map(li => li.textContent)).toEqual(["Verify identity", "Pilot", "Recover"]);
  const mark = steps("Viewer")[2].querySelector("span")!;
  expect([mark.textContent, mark.children.length]).toEqual(["AI review priority", 0]);
  expect(document.querySelector("img")).toBeNull();
  expect([...document.querySelectorAll("a")].map(a => a.getAttribute("href") ?? "").filter(href => href.includes("example.invalid"))).toEqual([]);
  cleanup();
  localStorage.setItem("locale", "de");
  show([app("Viewer")], { detail: "", ai: { status: "completed", provider: "openai_compatible", detail: "", priorities: { viewer: [1] } } });
  expect(steps("Viewer").map(li => li.textContent)).toEqual(["Verify identityKI-Prüfpriorität", "Pilot", "Recover"]);
});

it("words each Installomator result in German and names its link by whether a label exists", () => {
  localStorage.setItem("locale", "de");
  const cases = [["Alpha", "candidate", "Label-Kandidat", "Installomator-Label öffnen"],
    ["Bravo", "needs_review", "Prüfung nötig", "Installomator-Label öffnen"],
    ["Charlie", "not_found", "Kein Label gefunden", "Geprüften Pfad öffnen"],
    ["Delta", "unavailable", "Nicht verfügbar", "Geprüften Pfad öffnen"]];
  show(cases.map(([name]) => app(name)), { detail: "", applications: cases.map(([name, status]) => ({ appHash: name.toLowerCase(), status,
    detail: "Detail.", checkedAt: "2026-12-01T12:00:00Z", revision: "abc123", url: `https://example.test/abc123/${name}.sh` })) });
  for (const [name, , status, link] of cases) {
    const articles = row(name).item.querySelectorAll("article");
    const research = articles[articles.length - 1];
    expect([research.querySelector("strong")!.textContent, research.querySelector("a")!.textContent]).toEqual([`Installomator · ${status}`, link]);
  }
});

it("opens the evidence of a single-app plan and keeps a longer list collapsed", () => {
  show([app("Only")]);
  expect((row("Only").item.querySelector("details") as HTMLDetailsElement).open).toBe(true);
  cleanup();
  show([app("First"), app("Second")]);
  expect([...document.querySelectorAll("li[id^='plan-app'] > details")].map(d => (d as HTMLDetailsElement).open)).toEqual([false, false]);
});
