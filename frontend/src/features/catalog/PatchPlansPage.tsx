import { useMemo } from "react";
import { useLocale } from "@/i18n/LocaleContext";
import { planCopy } from "./planCopy";
import { Link, useSearchParams } from "react-router";
import { PolicyPlanPreview } from "@/features/patchPolicy/PolicyPlanPreview";
import { clearSelection, readPolicyDraft } from "@/features/patchPolicy/policyDraft";
import { PatchPlanWorkspace } from "./PatchPlanWorkspace";
import { defaultScope } from "./patchPlanTypes";
import { applicationFilters, applicationScopeFromParams, installedAppsPath } from "./patchPlanNavigation";

export function PatchPlansPage() {
  const { locale } = useLocale();
  const c = planCopy[locale];
  const [params, setParams] = useSearchParams();
  const draft = readPolicyDraft(params);
  const scope = params.get("deviceScope") ?? JSON.stringify(defaultScope);
  const applicationScope = useMemo(() => applicationScopeFromParams(params), [params]);
  if (draft === null) return <PolicyPlanPreview draft={null} />;
  const selected = [...new Set(params.getAll("appHash"))];
  return <section className="space-y-4">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1>{c.page}</h1>
      <Link className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground" to={`${installedAppsPath}?${applicationFilters(params)}`}>{c.choose}</Link>
    </header>
    {!draft && !selected.length && !params.get("plan") && <p className="text-sm text-muted-foreground">{c.intro}</p>}
    {draft && <PolicyPlanPreview draft={draft} />}
    <PatchPlanWorkspace scope={scope} applicationScope={applicationScope} selected={selected} planId={params.get("plan")}
      onClear={() => setParams(clearSelection, { replace: true })}
      onOpen={id => setParams(previous => { const next = clearSelection(previous);
        if (id) next.set("plan", id); else next.delete("plan"); return next; })} />
  </section>;
}
