import { useEffect, useMemo, useRef, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/config/api";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { DeviceScopeBuilder } from "./DeviceScopeBuilder";
import { patchPlanHref } from "./patchPlanNavigation";
import { defaultScope } from "./patchPlanTypes";
import { LoonLoading } from "@/components/icons/LoonLoading";
import { listCatalog, refreshCatalog } from "@/features/catalog/api";
import { LatestCell, PatchAnswerCell, TitlesCell } from "@/features/catalog/PatchAnswerCell";
import type { CatalogEntry, CatalogJamfFilter } from "@/features/catalog/types";
import { AssessmentCell, CorpusBanner } from "@/features/vulnerabilities/AppAssessment";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

type SortKey =
  | "name"
  | "version"
  | "deviceCount"
  | "firstSeenAt"
  | "lastSeenAt"
  | "patchState"
  | "latestVersion"
  | "vuln";
type SortDir = "asc" | "desc";

const inputClasses =
  "rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";


function sortValue(entry: CatalogEntry, key: SortKey): string | number {
  switch (key) {
    case "name":
      return entry.name.toLowerCase();
    case "version":
      return entry.version;
    case "deviceCount":
      return entry.deviceCount;
    case "firstSeenAt":
      return entry.firstSeenAt;
    case "lastSeenAt":
      return entry.lastSeenAt;
    case "patchState":
      return entry.patchState ?? "";
    case "latestVersion":
      return entry.latestVersion ?? "";
    case "vuln":
      // Ascending puts what is worth looking at first: findings (most, first), then the
      // apps nobody could look up, then the clean bills, then the apps nobody looked at.
      // `counts` is reachable only inside the `covered` narrowing — which is the point of
      // the union: there is no branch here where an unassessed app can contribute a zero.
      if (entry.vuln.assessment === "covered") return entry.vuln.counts.total > 0 ? -entry.vuln.counts.total : 2;
      return entry.vuln.assessment === "unknown_app" ? 1 : 3;
  }
}

function compare(a: string | number, b: string | number): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b));
}

export function CatalogPage() {
  const [params, setParams] = useSearchParams();
  const scope = params.get("deviceScope") ?? JSON.stringify(defaultScope);
  if (params.get("plan")) return <Navigate replace to={patchPlanHref(params)} />;
  return <div className="space-y-4">
    <DeviceScopeBuilder key={`filter:${scope}`} value={scope} onChange={value => {
      const next = new URLSearchParams(params); next.set("deviceScope", value); next.delete("plan"); setParams(next);
    }} />
    <ScopedCatalog key={`catalog:${scope}`} deviceScope={scope} initialSearch={params.get("q") ?? ""} />
  </div>;
}

function ScopedCatalog({ deviceScope, initialSearch }: { deviceScope: string; initialSearch: string }) {
  const [selected, setSelected] = useState<string[]>([]);
  // As on Installed Apps: idle, the plan button ignores a press and keeps the focus (#1195).
  const plan = useRef<HTMLButtonElement>(null);
  const planIdle = !selected.length || selected.length > 50;
  const navigate = useNavigate();
  function openPlan(hashes: string[]) { navigate(patchPlanHref(new URLSearchParams({ deviceScope }), hashes)); }
  const canPlan = useHasPermission("patch:plan-write");
  const { t, locale } = useLocale();
  const formatDate = (value: string | null) => value ? new Date(value).toLocaleDateString(locale) : "—";
  const [entries, setEntries] = useState<CatalogEntry[]>([]);
  const [summary, setSummary] = useState({ entries: 0, installed: 0, matched: 0, unmatched: 0 });
  // The corpus stamp arrives with the rows it describes, so the banner and the column can
  // never be answering from two different corpora (#251).
  const [corpusAsOf, setCorpusAsOf] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState(initialSearch);
  const [jamfFilter, setJamfFilter] = useState<CatalogJamfFilter>("all");
  const installedOnly = true;
  const [sortKey, setSortKey] = useState<SortKey>("deviceCount");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  // *Refresh* (#931): the forced re-judge troubleshooting §5 and the Vulnerabilities page send
  // the operator to. Shown only where the route would answer, as Fleet's *Check now* is.
  // The outcome is kept as data, not as a sentence, so a locale switch re-words it.
  const canRefresh = useHasPermission(PERMISSIONS.PATCH_CATALOG_SYNC);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshed, setRefreshed] = useState<number | null>(null);
  const [refreshFailure, setRefreshFailure] = useState<{ detail: string | null } | null>(null);
  const [reload, setReload] = useState(0);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  function handleRefresh() {
    setRefreshing(true);
    setRefreshed(null);
    setRefreshFailure(null);
    refreshCatalog()
      .then(({ evaluated }) => {
        if (!alive.current) return;
        setRefreshed(evaluated);
        setReload((n) => n + 1);
      })
      // The server's sentence when it sent one; else the page's own, which names what to check.
      .catch((caught: unknown) => {
        if (alive.current) setRefreshFailure({ detail: caught instanceof ApiError ? caught.detail : null });
      })
      .finally(() => {
        if (alive.current) setRefreshing(false);
      });
  }

  useEffect(() => {
    let cancelled = false;
    function load() {
      setLoading(true);
      setError(null);
      listCatalog({ jamf: jamfFilter, installedOnly, deviceScope })
        .then((response) => {
          if (cancelled) return;
          setEntries(response.items);
          if (response.summary) setSummary(response.summary);
          setCorpusAsOf(response.corpusAsOf);
        })
        .catch(() => {
          if (!cancelled) setError(t.catalog.errorLoading);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [jamfFilter, installedOnly, deviceScope, t, reload]);

  const visible = useMemo(() => {
    const term = searchTerm.trim().toLowerCase();
    const filtered = term
      ? entries.filter(
          (entry) =>
            entry.name.toLowerCase().includes(term) ||
            entry.bundleId.toLowerCase().includes(term) ||
            entry.version.toLowerCase().includes(term) ||
            entry.jamfTitles.some((title) => title.name.toLowerCase().includes(term))
        )
      : entries;
    return [...filtered].sort((a, b) => {
      const result = compare(sortValue(a, sortKey), sortValue(b, sortKey));
      return sortDir === "asc" ? result : -result;
    });
  }, [entries, searchTerm, sortKey, sortDir]);

  function handleSort(key: SortKey) {
    if (key === sortKey) setSortDir((dir) => (dir === "asc" ? "desc" : "asc"));
    else {
      setSortKey(key);
      setSortDir(key === "deviceCount" || key === "lastSeenAt" ? "desc" : "asc");
    }
  }

  function header(key: SortKey, label: string) {
    const indicator = key === sortKey ? (sortDir === "asc" ? " ▲" : " ▼") : "";
    return (
      <th className="cursor-pointer select-none px-4 py-2 font-medium hover:text-foreground" onClick={() => handleSort(key)}>
        {label}
        {indicator}
      </th>
    );
  }

  return (
    <section className="space-y-4">
      {(canPlan || canRefresh) && <div className="flex flex-wrap items-center gap-3">
        {canPlan && <>
          <Button ref={plan} className="aria-disabled:pointer-events-none aria-disabled:opacity-50" aria-disabled={planIdle || undefined}
            onClick={() => { if (!planIdle) openPlan(selected); }}>Plan for {selected.length} selected apps</Button>
          {selected.length > 0 && <Button variant="ghost" onClick={event => { handFocus(event.currentTarget, plan.current); setSelected([]); }}>Clear selection</Button>}
          {selected.length > 50 && <p role="status" className="text-sm">Select up to 50 applications per report.</p>}
        </>}
        {canRefresh && (
          <Button variant="outline" className="ml-auto" title={t.catalog.refreshHint} disabled={refreshing} onClick={handleRefresh}>
            {refreshing ? t.catalog.refreshing : t.catalog.refresh}
          </Button>
        )}
      </div>}
      {refreshed !== null && (
        <p role="status" className="text-sm text-muted-foreground">
          {refreshed === 0 ? t.catalog.refreshedNone : t.catalog.refreshed(refreshed)}
        </p>
      )}
      {refreshFailure && <p role="alert" className="text-sm text-destructive">{refreshFailure.detail ?? t.catalog.refreshFailed}</p>}
      <p className="text-sm text-muted-foreground">{t.catalog.description} Selecting an application includes all its installed versions in the applied device scope.</p>

      <CorpusBanner corpusAsOf={corpusAsOf} t={t} locale={locale} />

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          [t.catalog.summaryEntries, summary.entries],
          [t.catalog.summaryInstalled, summary.installed],
          [t.catalog.summaryMatched, summary.matched],
          [t.catalog.summaryUnmatched, summary.unmatched]
        ].map(([label, value]) => (
          <div key={String(label)} className="rounded-lg border bg-card p-3">
            <p className="text-xs text-muted-foreground">{label}</p>
            <p className="text-2xl font-semibold tabular-nums">{value}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <input
          className={`${inputClasses} min-w-[240px] flex-1`}
          placeholder={t.catalog.searchPlaceholder}
          data-page-search=""
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
        />
        <select className={inputClasses} value={jamfFilter} onChange={(e) => setJamfFilter(e.target.value as CatalogJamfFilter)}>
          <option value="all">{t.catalog.filterAll}</option>
          <option value="matched">{t.catalog.filterMatched}</option>
          <option value="unmatched">{t.catalog.filterUnmatched}</option>
        </select>

      </div>

      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/30 text-left text-muted-foreground">
            <tr>
              {canPlan && <th className="px-4 py-2 font-medium">Patch plan</th>}
              {header("name", t.catalog.tableName)}
              <th className="px-4 py-2 font-medium">{t.catalog.tableBundleId}</th>
              {header("version", t.catalog.tableVersion)}
              {header("deviceCount", t.catalog.tableDevices)}
              {header("firstSeenAt", t.catalog.tableFirstSeen)}
              {header("lastSeenAt", t.catalog.tableLastSeen)}
              <th className="px-4 py-2 font-medium">{t.catalog.tableJamfTitle}</th>
              {header("patchState", t.catalog.tableState)}
              {header("latestVersion", t.catalog.tableLatest)}
              <th className="px-4 py-2 font-medium">{t.catalog.tableReleased}</th>
              {header("vuln", t.catalog.tableVuln)}
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={canPlan ? 12 : 11}>
                  <LoonLoading label={t.catalog.loading} />
                </td>
              </tr>
            )}
            {!loading && error && (
              <tr>
                <td className="px-4 py-4 text-destructive" colSpan={canPlan ? 12 : 11}>
                  {error}
                </td>
              </tr>
            )}
            {!loading && !error && visible.length === 0 && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={canPlan ? 12 : 11}>
                  {entries.length === 0 ? t.catalog.empty : t.catalog.noMatches}
                </td>
              </tr>
            )}
            {!loading &&
              !error &&
              visible.map((entry) => (
                <tr key={entry.id} className="border-b last:border-0">
                  {canPlan && <td className="px-4 py-2"><div className="flex items-center gap-2">
                    <input type="checkbox" aria-label={`Select ${entry.name} ${entry.version} for a patch plan`} checked={selected.includes(entry.appHash)}
                      onChange={e => setSelected(current => e.target.checked ? [...new Set([...current, entry.appHash])] : current.filter(hash => hash !== entry.appHash))} />
                    <Button variant="outline" size="sm" onClick={() => openPlan([entry.appHash])}>Plan application</Button>
                  </div></td>}
                  <td className="px-4 py-2 font-medium">{entry.name}</td>
                  <td className="px-4 py-2 font-mono text-xs text-muted-foreground">{entry.bundleId}</td>
                  <td className="px-4 py-2 tabular-nums">
                    {entry.version}
                    {entry.shortVersion && entry.shortVersion !== entry.version ? (
                      <span className="text-muted-foreground"> ({entry.shortVersion})</span>
                    ) : null}
                  </td>
                  <td className={`px-4 py-2 tabular-nums ${entry.deviceCount === 0 ? "text-muted-foreground" : ""}`}>
                    {entry.deviceCount}
                  </td>
                  <td className="px-4 py-2">{formatDate(entry.firstSeenAt)}</td>
                  <td className="px-4 py-2">{formatDate(entry.lastSeenAt)}</td>
                  <td className="px-4 py-2">
                    <TitlesCell answer={entry} t={t} />
                  </td>
                  <td className="px-4 py-2">
                    {/* #68: a date and a count, never a day count — a date does not inflate.
                        #313: each half names its title when several matched. */}
                    <PatchAnswerCell answer={entry} t={t} locale={locale} />
                  </td>
                  <td className="px-4 py-2">
                    <LatestCell answer={entry} t={t} />
                  </td>
                  <td className="px-4 py-2">{formatDate(entry.releasedAt)}</td>
                  <td className="px-4 py-2">
                    <AssessmentCell vuln={entry.vuln} t={t} locale={locale} />
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      <p className="text-sm text-muted-foreground">{t.catalog.filteredTotal(visible.length, entries.length)}</p>
    </section>
  );
}
