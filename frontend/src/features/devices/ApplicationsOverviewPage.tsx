import { AppliedScope, InventoryPanel } from "./InventoryPanel";
import { corpusLine, inventoryCopy, pageLoadError } from "./inventoryCopy";
import { resultsState } from "./inventoryNavigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router";
import { Button } from "@/components/ui/button";
import { useHasPermission } from "@/features/auth/store";
import { DeviceScopeBuilder } from "@/features/catalog/DeviceScopeBuilder";
import { applicationFilters, patchPlanHref } from "@/features/catalog/patchPlanNavigation";
import { defaultScope } from "@/features/catalog/patchPlanTypes";
import { InventoryPager } from "./InventoryPager";
import { ApplicationRiskCells } from "./ApplicationRiskCells";
import { Input } from "@/components/ui/input";
import { PATCH_STATE_COLORS } from "@/features/catalog/patchState";
import { listApplications, type Application, type ApplicationListResponse, type ApplicationScope, type RiskSeverity } from "@/features/devices/applicationsApi";
import { listSyncStatus } from "@/features/mdm/api";
import type { MdmSyncStatus } from "@/features/mdm/types";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";
import type { Translations } from "@/i18n/en";

/** Why the table is empty, resolved only on the empty path (#299 §8). */
type EmptyReason = "noConnection" | "noSync" | "synced" | "noMatch";

function emptyReason(q: string, statuses: MdmSyncStatus[]): EmptyReason {
  if (q) return "noMatch";
  if (statuses.length === 0) return "noConnection";
  if (statuses.every((status) => status.lastSyncAt === null)) return "noSync";
  return "synced";
}

/**
 * The applications table, trimmed (#299): a list with a record behind every row. The
 * expansion that lived inside a row is gone with the per-version query that fed it; a
 * row click goes to `/devices/applications/:appHash`, which has an address, so it can be
 * pasted into a ticket and reached for an app the list never fetched.
 *
 * Search lives in the URL (`q`), as the Devices page's does, so a filtered list is a link.
 */
export function ApplicationsOverviewPage() {
  const [params] = useSearchParams();
  const scope = params.get("deviceScope") ?? JSON.stringify(defaultScope);
  if (params.get("plan")) return <Navigate replace to={patchPlanHref(params)} />;
  return (
    <section className="space-y-4">
      <EditDeviceFilter scope={scope} />
      <InstalledApplications key={scope} deviceScope={scope} />
    </section>
  );
}

function EditDeviceFilter({ scope }: { scope: string }) {
  const [params, setParams] = useSearchParams();
  const { locale } = useLocale();
  return <details className="space-y-2">
    <summary className="cursor-pointer text-sm font-medium text-primary">{inventoryCopy[locale].edit}</summary>
    <DeviceScopeBuilder value={scope} onChange={value => {
      const next = new URLSearchParams(params);
      next.set("deviceScope", value);
      next.delete("plan");
      next.delete("page");
      setParams(next);
    }} />
  </details>;
}

function InstalledApplications({ deviceScope }: { deviceScope: string }) {
  const canPlan = useHasPermission("patch:plan-write");
  const [selected, setSelected] = useState<string[]>([]);
  // Nothing to plan, or too much: the plan button ignores a press and stays focusable, as the
  // pager's do, so Clear selection can leave the keyboard on it (#1195).
  const plan = useRef<HTMLButtonElement>(null);
  const planIdle = !selected.length || selected.length > 50;
  const { t, locale } = useLocale();
  const c = inventoryCopy[locale];
  const location = useLocation();
  const canReadDevices = useHasPermission("device:read");
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const record = (hash: string) => ({
    pathname: "/devices/applications/" + encodeURIComponent(hash),
    search: applicationFilters(searchParams).toString()
  });
  const q = searchParams.get("q") ?? "";

  const bands = ["critical", "high", "medium", "low"] as const;
  const severityKey = bands.filter(band => searchParams.getAll("severity").includes(band)).join(",");
  const hasKev = searchParams.get("hasKev") === "true";
  const page = Math.max(1, Math.min(1000000, Math.floor(Number(searchParams.get("page"))) || 1));
  const applicationScope = useMemo<ApplicationScope>(() => ({ q, severities: severityKey ? severityKey.split(",") as RiskSeverity[] : [], hasKev }), [q, severityKey, hasKev]);
  const filterKey = JSON.stringify([deviceScope, q, severityKey, hasKev]);
  const queryKey = `${filterKey}:${page}`;
  const [selectedFilter, setSelectedFilter] = useState(filterKey);
  if (selectedFilter !== filterKey) { setSelectedFilter(filterKey); setSelected([]); }
  const [loaded, setLoaded] = useState<{ queryKey: string; response: ApplicationListResponse; statuses: MdmSyncStatus[] | null } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState(q);
  const [reloadToken, setReloadToken] = useState(0);
  const loadDependencies = [q, deviceScope, t, queryKey, page, applicationScope, hasKev, severityKey, reloadToken, locale] as const;
  const [loadInputs, setLoadInputs] = useState(loadDependencies);
  if (loadDependencies.some((input, index) => input !== loadInputs[index])) {
    setLoadInputs(loadDependencies);
    setLoaded(null);
    setError(null);
  }

  // The box is a draft, applied on a debounce; it follows the URL when the back button
  // moves it. Adjusted during render rather than from an effect.
  const [lastApplied, setLastApplied] = useState(q);
  if (lastApplied !== q) {
    setLastApplied(q);
    setDraft(q);
  }

  useEffect(() => {
    const trimmed = draft.trim();
    if (trimmed === q) return;
    const handle = setTimeout(() => setSearchParams(current => {
      const next = new URLSearchParams(current); if (trimmed) next.set("q", trimmed); else next.delete("q");
      next.delete("page"); return next;
    }, { replace: true }), 250);
    return () => clearTimeout(handle);
  }, [draft, q, setSearchParams]);

  useEffect(() => {
    let cancelled = false;
    listApplications({ q: q || undefined, page, pageSize: 100, deviceScope, severities: applicationScope.severities, hasKev })
      .then(async (response) => {
        if (cancelled) return;
        // The four empty states need the sync status, and only the empty path reads it.
        const statuses = response.items.length === 0 && !q && !severityKey && !hasKev ? await listSyncStatus().catch(() => null) : null;
        if (cancelled) return;
        setLoaded({ queryKey, response, statuses });
        setError(null);
      })
      .catch(e => {
        if (!cancelled) setError(pageLoadError(e, t.applications.errorLoading, locale));
      });
    return () => {
      cancelled = true;
    };
  }, [q, deviceScope, t, queryKey, page, applicationScope, hasKev, severityKey, reloadToken, locale]);

  const current = loaded && loaded.queryKey === queryKey ? loaded : null;
  const loading = current === null && error === null;
  function changeRisk(change: (params: URLSearchParams) => void) {
    setSearchParams(previous => { const next = new URLSearchParams(previous); change(next); next.delete("page"); return next; });
  }

  return (
    <>
      <InventoryPanel title={current ? t.applications.total(current.response.total) : c.appFilters}
        hint={current && corpusLine(t, locale, current.response.corpusAsOf, current.response.corpusRelease)}
        actions={<details className="text-sm"><summary className="cursor-pointer text-primary">{c.definition}</summary>
          <p className="mt-2 max-w-prose">{c.riskHelp}</p></details>}>
        <AppliedScope />
        <div className="flex flex-wrap items-end gap-3">
          <Input aria-label={c.name} maxLength={255} data-page-search="" placeholder={t.applications.searchPlaceholder} value={draft} onChange={event => setDraft(event.target.value)} className="max-w-sm" />
          <fieldset className="flex flex-wrap gap-2"><legend className="mb-1 text-xs text-muted-foreground">{c.severity}</legend>
            {bands.map(band => <label key={band} className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm capitalize">
              <input type="checkbox" checked={applicationScope.severities.includes(band)} onChange={event => { const checked = event.currentTarget.checked; changeRisk(next => {
                const values = next.getAll("severity").filter(value => value !== band); if (checked) values.push(band);
                next.delete("severity"); values.forEach(value => next.append("severity", value));
              }); }} />{c.levels[band]}</label>)}
          </fieldset>
          <label className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm"><input type="checkbox" checked={hasKev} onChange={event => { const checked = event.currentTarget.checked; changeRisk(next => {
            if (checked) next.set("hasKev", "true"); else next.delete("hasKev");
          }); }} />{c.kev}</label>
          <Button variant="ghost" onClick={() => { setDraft(""); changeRisk(next => { next.delete("q"); next.delete("severity"); next.delete("hasKev"); }); }}>{c.clear}</Button>
        </div>
      </InventoryPanel>
      {canPlan && <div className="flex flex-wrap items-center gap-3">
        <Button ref={plan} className="h-auto min-h-10 whitespace-normal aria-disabled:pointer-events-none aria-disabled:opacity-50" aria-disabled={planIdle || undefined}
          onClick={() => { if (!planIdle) navigate(patchPlanHref(searchParams, selected)); }}>{c.selection(selected.length)}</Button>
        {selected.length > 0 && <Button variant="ghost" onClick={event => { handFocus(event.currentTarget, plan.current); setSelected([]); }}>{c.clearSelection}</Button>}
        {selected.length > 50 && <p role="status" className="text-sm">{c.limit}</p>}
      </div>}

      <div className="overflow-x-auto rounded-lg border bg-card" role="region" tabIndex={0} aria-label={t.applications.title}>
        <table className="w-full text-sm" aria-busy={loading || undefined}>
          <thead className="border-b bg-muted/30 text-left text-muted-foreground">
            <tr>
              {canPlan && <th className="px-4 py-2 font-medium">{t.nav.patchPlans}</th>}
              <th className="px-4 py-2 font-medium">{t.applications.tableName}</th>
              <th className="px-4 py-2 font-medium">{t.applications.tableBundleId}</th>
              <th className="px-4 py-2 font-medium">{t.applications.tableVersions}</th>
              <th className="px-4 py-2 font-medium">{t.applications.tablePatch}</th>
              <th className="px-4 py-2 text-right font-medium">{t.applications.tableDevices}</th>
              <th className="px-4 py-2 font-medium">{c.coverage}</th>
              <th className="px-4 py-2 text-right font-medium">{c.findings}</th>
              <th className="px-4 py-2 text-right font-medium">{c.average}</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={canPlan ? 9 : 8}>
                  {t.applications.loading}
                </td>
              </tr>
            )}
            {current && current.response.items.length === 0 && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={canPlan ? 9 : 8}>
                  {severityKey || hasKev || deviceScope !== JSON.stringify(defaultScope) ? c.empty : current.statuses === null && !q
                    ? t.applications.empty
                    : t.applications.emptyStates[emptyReason(q, current.statuses ?? [])]}
                </td>
              </tr>
            )}
            {current?.response.items.map((app) => (
              <tr
                key={app.appHash}
                className="cursor-pointer border-b last:border-0 hover:bg-accent/40"
                onClick={() => navigate(record(app.appHash), { state: resultsState(location) })}
              >
                {canPlan && <td className="px-4 py-2" onClick={e => e.stopPropagation()}><div className="flex items-center gap-2">
                  <input type="checkbox" aria-label={c.select(app.name)} checked={selected.includes(app.appHash)}
                    onChange={e => setSelected(current => e.target.checked ? [...current, app.appHash] : current.filter(hash => hash !== app.appHash))} />
                  <Button variant="outline" size="sm" onClick={() => navigate(patchPlanHref(searchParams, [app.appHash]))}>{c.plan}</Button>
                </div></td>}
                <td className="px-4 py-2 font-medium">
                  <Link to={record(app.appHash)} state={resultsState(location)} className="hover:underline" onClick={(event) => event.stopPropagation()}>
                    {app.name}
                  </Link>
                </td>
                <td className="px-4 py-2 font-mono text-xs text-muted-foreground">{app.bundleId}</td>
                <td className="px-4 py-2 tabular-nums">{app.versionCount}</td>
                <td className="px-4 py-2">
                  <PatchSummary app={app} t={t} />
                </td>
                <td className="px-4 py-2 text-right font-medium tabular-nums">
                  {canReadDevices && app.deviceCount > 0 ? <Link className="text-primary underline" title={c.counted}
                    onClick={event => event.stopPropagation()} state={resultsState(location)}
                    to={"/devices?" + new URLSearchParams({ appHash: app.appHash, deviceScope })}>{app.deviceCount}</Link> : app.deviceCount}
                </td>
                <ApplicationRiskCells app={app} locale={locale} />
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground" aria-live="polite">{current && `${c.page} ${page}`}</p>
        {error && <p role="alert" className="mr-auto text-sm text-destructive">{error}</p>}
        <InventoryPager page={page} loading={loading} layout="buttons"
          totalPages={current ? Math.max(1, Math.ceil(current.response.total / current.response.pageSize)) : 0}
          retry={error ? () => setReloadToken(value => value + 1) : undefined}
          onPageChange={to => {
            const next = new URLSearchParams(searchParams);
            next.set("page", String(to));
            setSearchParams(next, { state: location.state });
          }} />
      </div>
    </>
  );
}

/**
 * The patch answer at the list's grain (#313): how many of the Macs carrying this app have
 * a patch available, over how many matched a Jamf Patch title at all. Three renderings
 * that never look alike — no title (no answer, muted), none behind (green), some behind
 * (red) — because "0 with a patch available" on an app no title matches would be a clean
 * bill nobody issued. The record page has the per-build spread; this is the glance.
 */
function PatchSummary({ app, t }: { app: Application; t: Translations }) {
  const ta = t.applications;
  if (app.matchedDeviceCount === 0) return <span className="text-muted-foreground">{ta.patchNoTitle}</span>;
  const behind = app.patchAvailableDeviceCount > 0;
  return (
    <span className="inline-flex items-center gap-1.5" title={ta.patchCountHint}>
      <span
        className="h-2 w-2 shrink-0 rounded-full"
        style={{ backgroundColor: behind ? PATCH_STATE_COLORS.behind : PATCH_STATE_COLORS.latest }}
      />
      {behind ? ta.patchAvailableFor(app.patchAvailableDeviceCount, app.matchedDeviceCount) : ta.patchNone}
    </span>
  );
}
