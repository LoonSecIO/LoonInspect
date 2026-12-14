import type { PlannedApp } from "./patchPlanTypes";

export type NextStep = "pilot" | "identity" | "target" | "compare" | "current";

function nextStep(app: PlannedApp): NextStep {
  if (!app.targetVersion) {
    return app.options.some(option => option.status === "identity_review") ? "identity" : "target";
  }
  // An alternate catalog can require identity review even when the primary match is unambiguous.
  if (!app.options.some(o => o.status === "catalog_match" && o.targetVersion === app.targetVersion)) return "identity";
  if (!app.versions.length || app.versions.some(v => !["older", "at_target", "newer"].includes(v.relation))) return "compare";
  return app.versions.some(v => v.relation === "older") ? "pilot" : "current";
}

function recommendation(app: PlannedApp) {
  const action = nextStep(app);
  const risk = app.vulnerabilities;
  const counts = risk && ["partial", "covered"].includes(risk.assessment) ? risk.counts : null;
  const incomplete = !counts || risk?.assessment !== "covered";
  const tier = counts?.kev ? 0 : counts?.critical ? 1 : counts?.high ? 2 : counts?.total ? 3 : incomplete ? 4 : 5;
  return { app, action, counts, incomplete, tier };
}

/** Rank a copy of this revision. A finding count describes installed builds, never the benefit of a target. */
export function recommendations(apps: PlannedApp[]) {
  return apps.map(recommendation).sort((a, b) =>
    a.tier - b.tier || Number(b.action === "pilot") - Number(a.action === "pilot") ||
    b.app.devices - a.app.devices || a.app.name.localeCompare(b.app.name, "en") || a.app.appHash.localeCompare(b.app.appHash, "en"));
}
