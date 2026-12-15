import { expect, it } from "vitest";
import { recommendations } from "./recommendations";
import type { PlannedApp } from "./patchPlanTypes";
import type { ApplicationRisk } from "@/features/devices/applicationsApi";

const version = { version: "3", devices: 6, shortVersion: null, relation: "older" };
const app: PlannedApp = {
  name: "Editor", appHash: "abc", bundleId: "org.example", status: "draft", devices: 6, targetVersion: "4",
  options: [{ source: "Jamf Patch", status: "catalog_match", title: "Editor", reference: "app", targetVersion: "4",
    url: "", observedAt: null, sourceRevision: "r", detail: "" }], versions: [version], gaps: [], steps: []
};
const zero = { critical: 0, high: 0, medium: 0, low: 0, kev: 0, total: 0 };
function risk(counts: Partial<typeof zero> | null, assessment: ApplicationRisk["assessment"] = "covered"): ApplicationRisk {
  return { assessment, counts: counts && { ...zero, ...counts }, assessedDeviceCount: 6, devicesWithUnknownBuilds: 0,
    assessedBuildCount: 1, unknownBuildCount: assessment === "covered" ? 0 : 1, averagePerAssessedDevice: null };
}

it("never recommends a downgrade, assumes version order or borrows a different target", () => {
  const variants = ["older", "at_target", "newer", "unknown"].map(relation => ({ ...app, versions: [{ ...version, relation }] }));
  const actions = [...variants, { ...app, targetVersion: "5" }, { ...app, versions: [] }]
    .map(candidate => recommendations([candidate])[0].action);
  expect(actions).toEqual(["pilot", "coverage", "coverage", "compare", "identity", "compare"]);
});

it("keeps incomplete coverage ahead of a complete zero without treating missing data as a count", () => {
  const covered = risk({});
  const rows = recommendations([
    { ...app, vulnerabilities: covered },
    { ...app, vulnerabilities: { ...covered, assessment: "partial", unknownBuildCount: 2 } },
    { ...app, vulnerabilities: { ...covered, assessment: "unknown_app", counts: null } },
    { ...app, vulnerabilities: { ...covered, assessment: "partial", counts: { ...zero, total: 1, high: 1 } } }
  ]);
  expect(rows.map(r => [r.tier, r.counts?.total, r.incomplete])).toEqual([
    [2, 1, true], [4, 0, true], [4, undefined, true], [5, 0, false]
  ]);
});

it("ranks KEV, then critical, high and other findings, then incomplete, pilots, more Macs and name", () => {
  const ranked = (name: string, devices: number, vulnerabilities?: ApplicationRisk, change: Partial<PlannedApp> = {}) =>
    ({ ...app, name, appHash: name, devices, vulnerabilities, ...change });
  const atTarget = { versions: [{ ...version, relation: "at_target" }] };
  const rows = recommendations([
    ranked("Zero", 90, risk({})),
    ranked("Unknown", 4, risk(null, "unknown_app")),
    ranked("NoTarget", 80, risk(null, "off"), { targetVersion: null, options: [] }),
    ranked("Partial0", 5, risk({}, "partial")),
    ranked("Medium", 2, risk({ medium: 4, total: 4 })),
    ranked("FewMacs", 3, risk({ high: 1, total: 1 })),
    ranked("High", 10, risk({ high: 1, total: 1 })),
    ranked("Alpha", 10, risk({ high: 1, total: 1 })),
    ranked("Covered", 70, risk({ high: 2, total: 2 }), atTarget),
    ranked("Crit", 1, risk({ critical: 2, total: 2 })),
    ranked("Kev", 1, risk({ kev: 1, total: 1 })),
  ]);
  expect(rows.map(r => r.app.name)).toEqual(
    ["Kev", "Crit", "Alpha", "High", "FewMacs", "Covered", "Medium", "Partial0", "Unknown", "NoTarget", "Zero"]);
  expect(rows.map(r => r.tier)).toEqual([0, 1, 2, 2, 2, 2, 3, 4, 4, 4, 5]);
});

it("names why an app has no counts instead of reading it as a zero", () => {
  const rows = [risk(null, "off"), risk(null, "unknown_app"), undefined, risk({}, "partial"), risk({})]
    .map(vulnerabilities => recommendations([{ ...app, vulnerabilities }])[0]);
  expect(rows.map(r => [r.unassessed, r.counts?.total])).toEqual([
    ["off", undefined], ["unknown_app", undefined], ["missing", undefined], [null, 0], [null, 0]]);
});

it("tells a target that still has findings apart from a clean or incomplete one", () => {
  const atTarget = (vulnerabilities?: ApplicationRisk) =>
    recommendations([{ ...app, vulnerabilities, versions: [{ ...version, relation: "at_target" }, { ...version, relation: "newer" }] }])[0].action;
  expect([risk({ kev: 10, total: 30 }), risk({ high: 1, total: 1 }, "partial"), risk({}), risk({}, "partial"),
    risk(null, "off"), risk(null, "unknown_app"), undefined].map(atTarget))
    .toEqual(["fix", "fix", "clean", "coverage", "coverage", "coverage", "coverage"]);
});
