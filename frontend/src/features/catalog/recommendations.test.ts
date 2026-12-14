import { expect, it } from "vitest";
import { recommendations } from "./recommendations";
import type { PlannedApp } from "./patchPlanTypes";

const version = { version: "3", devices: 6, shortVersion: null, relation: "older" };
const app: PlannedApp = {
  name: "Editor", appHash: "abc", bundleId: "org.example", status: "draft", devices: 6, targetVersion: "4",
  options: [{ source: "Jamf Patch", status: "catalog_match", title: "Editor", reference: "app", targetVersion: "4",
    url: "", observedAt: null, sourceRevision: "r", detail: "" }], versions: [version], gaps: [], steps: []
};

it("never recommends a downgrade, assumes version order or borrows a different target", () => {
  const variants = ["older", "at_target", "newer", "unknown"].map(relation => ({ ...app, versions: [{ ...version, relation }] }));
  const actions = [...variants, { ...app, targetVersion: "5" }, { ...app, versions: [] }]
    .map(candidate => recommendations([candidate])[0].action);
  expect(actions).toEqual(["pilot", "current", "current", "compare", "identity", "compare"]);
});

it("keeps incomplete coverage ahead of a complete zero without treating missing data as a count", () => {
  const risk = { assessment: "covered" as const, counts: { critical: 0, high: 0, medium: 0, low: 0, kev: 0, total: 0 },
    assessedDeviceCount: 6, devicesWithUnknownBuilds: 0, assessedBuildCount: 1, unknownBuildCount: 0, averagePerAssessedDevice: 0 };
  const rows = recommendations([
    { ...app, vulnerabilities: risk },
    { ...app, vulnerabilities: { ...risk, assessment: "partial", unknownBuildCount: 2 } },
    { ...app, vulnerabilities: { ...risk, assessment: "unknown_app", counts: null } },
    { ...app, vulnerabilities: { ...risk, assessment: "partial", counts: { ...risk.counts, total: 1, high: 1 } } }
  ]);
  expect(rows.map(r => [r.tier, r.counts?.total, r.incomplete])).toEqual([
    [2, 1, true], [4, 0, true], [4, undefined, true], [5, 0, false]
  ]);
});
