import { useMemo } from "react";
import { Link, useSearchParams } from "react-router";
import { PolicyPlanPreview } from "@/features/patchPolicy/PolicyPlanPreview";
import { clearSelection, readPolicyDraft } from "@/features/patchPolicy/policyDraft";
import { PatchPlanWorkspace } from "./PatchPlanWorkspace";
import { defaultScope } from "./patchPlanTypes";
import { applicationFilters, applicationScopeFromParams, installedAppsPath } from "./patchPlanNavigation";

export function PatchPlansPage() {
  const [params, setParams] = useSearchParams();
  const draft = readPolicyDraft(params);
  const scope = params.get("deviceScope") ?? JSON.stringify(defaultScope);
  const applicationScope = useMemo(() => applicationScopeFromParams(params), [params]);
  if (draft === null) return <PolicyPlanPreview draft={null} />;
  const selected = [...new Set(params.getAll("appHash"))];
  return <section className="space-y-4">
    <header><h1 className="text-2xl font-semibold">Patch Plans</h1>
      <p className="mt-1 text-sm text-muted-foreground">Plan, investigate and review application updates for a saved inventory scope.</p></header>
    <p className="text-sm text-muted-foreground">Open a saved plan or select applications from your scoped inventory.
      {" "}<Link className="underline" to={`${installedAppsPath}?${applicationFilters(params)}`}>Choose installed apps</Link>
    </p>
    {draft && <PolicyPlanPreview draft={draft} />}
    <PatchPlanWorkspace scope={scope} applicationScope={applicationScope} selected={selected} planId={params.get("plan")}
      onClear={() => setParams(clearSelection, { replace: true })}
      onOpen={id => setParams(previous => { const next = clearSelection(previous);
        if (id) next.set("plan", id); else next.delete("plan"); return next; })} />
  </section>;
}
