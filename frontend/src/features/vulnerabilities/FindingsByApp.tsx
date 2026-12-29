import { Fragment, useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { listCatalog } from "@/features/catalog/api";
import type { CatalogListResponse } from "@/features/catalog/types";
import { ApplicationRiskCells } from "@/features/devices/ApplicationRiskCells";
import { listApplications, type Application, type ApplicationListResponse, type RiskSeverity } from "@/features/devices/applicationsApi";
import { inventoryCopy } from "@/features/devices/inventoryCopy";
import type { Translations } from "@/i18n/en";
import type { Locale } from "@/i18n/LocaleContext";
import { appsEmptySays, type AppQuery } from "./byApp";
import { findingsCopy } from "./findingsCopy";
import { carrierHref, readFailure, recordHref, type ReadFailure } from "./scope";

/**
 * Current findings grouped by app: one row per app, and that app's builds behind the row.
 *
 * A build list reads one app as several unrelated rows, one per installed version, and the reader
 * has to add them up. Here the app is the row. Its numbers are `GET /api/applications`'s, the read
 * Devices › Applications draws, in the same cells: the Macs carrying any build of it, its findings by
 * band and on KEV, and the average per assessed Mac. A finding counts once per Mac and build, which
 * the hint says, and nothing on this page adds findings up itself (`docs/vulnerabilities.md` §4g).
 *
 * A row opens to the app's installed builds, read by `appHash` when it is opened and not before.
 * `builds` draws them, so the build list's own columns and row actions are the page's and not a
 * second copy here.
 *
 * The list asks for the route's exposure order, which the hint spells out: on KEV first, then the
 * most findings, then the most Macs.
 */

const TOP = 10;
const PAGE = 50;
/** One request per pause, not one per keystroke, as the build lists ask. */
const TYPING_MS = 300;

type Builds = CatalogListResponse | { loading: true } | ReadFailure;

const without = (rows: Record<string, Builds>, key: string) => Object.fromEntries(Object.entries(rows).filter(([name]) => name !== key));

export function AppsWithFindings({ query, search, scope, reported, retry, buildTotal, narrowed, heading, canReadDevices, builds, t, locale }: {
  query: AppQuery;
  /** The `q` the page's lists run with (`listQuery`), never the text in the box. */
  search: string;
  scope: string | undefined;
  reported: ReadonlySet<string>;
  retry: number;
  /** How many builds the same filter lists under By build, or `null` while that read is out. */
  buildTotal: number | null;
  /** A band or KEV narrows the list, so an empty one cannot speak for the fleet. */
  narrowed: boolean;
  heading: string;
  /** `device:read`, which the Devices page behind the Macs figure requires. */
  canReadDevices: boolean;
  builds: (list: CatalogListResponse) => ReactNode;
  t: Translations;
  locale: Locale;
}) {
  const short = findingsCopy[locale];
  const shared = inventoryCopy[locale];
  const copy = t.vulnerabilities;
  const [expanded, setExpanded] = useState(false);
  const [page, setPage] = useState(1);
  const [read, setRead] = useState<{ key: string; value: ApplicationListResponse | ReadFailure } | null>(null);
  const [open, setOpen] = useState<Record<string, Builds>>({});
  const bands = query.severities.join(",");
  const hasKev = query.hasKev;
  const hasFindings = query.hasFindings;
  // A moved filter starts at its first page with every row closed. Adjusted during the render that
  // moved it and not from an effect, so the last filter's rows never paint as this one's (#479).
  const filter = JSON.stringify([bands, hasKev, hasFindings, search, scope ?? null]);
  const [seen, setSeen] = useState({ filter, retry });
  if (seen.filter !== filter || seen.retry !== retry) {
    if (seen.filter !== filter) setPage(1);
    setSeen({ filter, retry });
    setOpen({});
  }
  const at = expanded ? page : 1;
  const key = `${filter}:${expanded}:${at}:${retry}`;

  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      listApplications({ q: search.trim() || undefined, deviceScope: scope, severities: bands ? (bands.split(",") as RiskSeverity[]) : [],
        hasKev, hasFindings, order: "exposure", page: at, pageSize: expanded ? PAGE : TOP })
        .then((value) => { if (!cancelled) setRead({ key, value }); })
        .catch(error => { if (!cancelled) setRead({ key, value: readFailure(error, scope) }); });
    }, TYPING_MS);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [key, search, scope, bands, hasKev, hasFindings, at, expanded]);

  // An answer read under another filter or page is not this one's.
  const current = read !== null && read.key === key ? read.value : null;
  const result = current !== "failed" ? current : null;
  const list = result && "items" in result ? result : null;
  const refusal = result && "refused" in result ? result.refused ?? short.refused : null;
  const total = list?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE));
  const empty = appsEmptySays(search.trim() !== "", narrowed, buildTotal);

  function toggle(app: Application) {
    if (open[app.appHash] !== undefined) { setOpen((rows) => without(rows, app.appHash)); return; }
    // The same app can reopen on another connection before this read returns. Only the
    // particular opening that asked for these builds may take the answer.
    const loading = { loading: true } as const;
    setOpen((rows) => ({ ...rows, [app.appHash]: loading }));
    const settle = (value: Builds) => setOpen((rows) => (rows[app.appHash] === loading ? { ...rows, [app.appHash]: value } : rows));
    listCatalog({ appHash: app.appHash, deviceScope: scope }).then(settle).catch(error => settle(readFailure(error, scope)));
  }

  return (
    <>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 pt-2">
        <h2 className="text-lg font-medium">{heading}</h2>
        <p className="text-sm text-muted-foreground">{short.appsHint}</p>
        {/* Offered off a settled count only, as the build list's is. */}
        {!expanded && list !== null && total > list.items.length && (
          <button type="button" className="ml-auto text-sm underline underline-offset-4" onClick={() => setExpanded(true)}>{copy.seeAll(total)}</button>
        )}
        {expanded && (
          <button type="button" className="ml-auto text-sm underline underline-offset-4" onClick={() => { setExpanded(false); setPage(1); }}>{short.appsFewer}</button>
        )}
      </div>

      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/30 text-left text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">{short.colApp}</th>
              <th className="px-4 py-2 font-medium">{short.colBuilds}</th>
              <th className="px-4 py-2 font-medium">{copy.colMacs}</th>
              <th className="px-4 py-2 font-medium">{shared.coverage}</th>
              <th className="px-4 py-2 text-right font-medium">{shared.findings}</th>
              <th className="px-4 py-2 text-right font-medium">{shared.average}</th>
            </tr>
          </thead>
          <tbody>
            {current === null && <tr><td className="px-4 py-4 text-muted-foreground" colSpan={6}>{copy.loading}</td></tr>}
            {refusal && !reported.has(refusal) && <tr><td role="alert" className="px-4 py-4 text-destructive" colSpan={6}>{refusal}</td></tr>}
            {current === "failed" && <tr><td className="px-4 py-4 text-destructive" colSpan={6}>{short.appsFailed}</td></tr>}
            {list !== null && list.items.length === 0 && (
              <tr><td className="px-4 py-4 text-muted-foreground" colSpan={6}>
                {empty === "appsByBuild" ? short.appsByBuild(buildTotal ?? 0, (buildTotal ?? 0).toLocaleString(locale)) : short[empty]}
              </td></tr>
            )}
            {list?.items.map((app) => {
              const state = open[app.appHash];
              return (
                <Fragment key={app.appHash}>
                  <tr className="border-b align-top last:border-0">
                    <td className="px-4 py-3">
                      <Link to={recordHref(app.appHash, scope)} className="font-medium hover:underline">{app.name}</Link>
                      <span className="block font-mono text-xs text-muted-foreground">{app.bundleId}</span></td>
                    <td className="px-4 py-3">
                      {/* The app's name is in the button's name, unseen: a column of buttons all reading *3 builds*
                          tells a screen reader nothing about which app each one opens. */}
                      <button type="button" aria-expanded={state !== undefined} className="underline underline-offset-4" onClick={() => toggle(app)}>
                        {short.builds(app.versionCount)}{" "}<span className="sr-only">{app.name}</span></button></td>
                    <td className="px-4 py-3 tabular-nums">
                      {canReadDevices && app.deviceCount > 0
                        ? <Link className="hover:underline" to={carrierHref(app.appHash, scope)}>{app.deviceCount.toLocaleString(locale)}</Link>
                        : app.deviceCount.toLocaleString(locale)}</td>
                    <ApplicationRiskCells app={app} locale={locale} />
                  </tr>
                  {state !== undefined && (
                    <tr className="border-b last:border-0">
                      <td className="bg-muted/20 px-4 py-3" colSpan={6}>
                        {state === "failed" ? <span className="text-destructive">{short.buildsFailed}</span>
                          : "loading" in state ? <span className="text-muted-foreground">{copy.loading}</span>
                          : "refused" in state ? !reported.has(state.refused ?? short.refused) && <span role="alert" className="text-destructive">{state.refused ?? short.refused}</span>
                          : builds(state)}
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>

      {expanded && (
        <div className="flex items-center gap-3 text-sm">
          <button type="button" className="rounded-md border px-3 py-1 disabled:opacity-50" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>{copy.previous}</button>
          <span className="text-muted-foreground">{copy.pageOf(page, pages)}</span>
          <button type="button" className="rounded-md border px-3 py-1 disabled:opacity-50" disabled={page >= pages} onClick={() => setPage((value) => value + 1)}>{copy.next}</button>
        </div>
      )}
    </>
  );
}
