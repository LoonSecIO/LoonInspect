import type { PlannedApp } from "./patchPlanTypes";

export type NextStep = "pilot" | "identity" | "target" | "compare" | "fix" | "clean" | "coverage";
/** Why an app has no counts: no corpus answered when the plan was built (`off`), none of its
 *  builds was in the corpus (`unknown_app`), or the revision recorded no vulnerability evidence. */
export type Unassessed = "off" | "unknown_app" | "missing";

function nextStep(app: PlannedApp, findings: boolean, complete: boolean): NextStep {
  if (!app.targetVersion) {
    return app.options.some(option => option.status === "identity_review") ? "identity" : "target";
  }
  // Defensive: a proposed target that no catalog match carries is not a confirmed target.
  if (!app.options.some(o => o.status === "catalog_match" && o.targetVersion === app.targetVersion)) return "identity";
  if (!app.versions.length || app.versions.some(v => !["older", "at_target", "newer"].includes(v.relation))) return "compare";
  if (app.versions.some(v => v.relation === "older")) return "pilot";
  // Every build is at or above the target, so updating to the target cannot remove what these builds carry.
  return findings ? "fix" : complete ? "clean" : "coverage";
}

function recommendation(app: PlannedApp) {
  const risk = app.vulnerabilities;
  const counts = risk && ["partial", "covered"].includes(risk.assessment) ? risk.counts : null;
  const incomplete = !counts || risk?.assessment !== "covered";
  const unassessed: Unassessed | null = counts ? null
    : risk?.assessment === "off" || risk?.assessment === "unknown_app" ? risk.assessment : "missing";
  const action = nextStep(app, !!counts?.total, !incomplete);
  const tier = counts?.kev ? 0 : counts?.critical ? 1 : counts?.high ? 2 : counts?.total ? 3 : incomplete ? 4 : 5;
  return { app, action, counts, incomplete, unassessed, tier };
}

/** Rank a copy of this revision. A finding count describes installed builds, never the benefit of a target. */
export function recommendations(apps: PlannedApp[]) {
  return apps.map(recommendation).sort((a, b) =>
    a.tier - b.tier || Number(b.action === "pilot") - Number(a.action === "pilot") ||
    b.app.devices - a.app.devices || a.app.name.localeCompare(b.app.name, "en") || a.app.appHash.localeCompare(b.app.appHash, "en"));
}
