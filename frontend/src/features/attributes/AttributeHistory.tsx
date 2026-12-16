import { resultsState } from "../devices/inventoryNavigation";
import { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { ApiError, apiRequest } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";
import { coverageColors, valueColor, type AttributeValue } from "./attributeColors";

type Reason = "not_chartable" | "not_tracked" | "muted" | "too_many_values" | "no_changes_recorded";
interface Day {
  day: string; counts: number[]; total: number; other: number; noValue: number; notReported: number;
}
interface History {
  since: string | null; reason: Reason | null; values: AttributeValue[]; days: Day[];
}

function changesUrl(attributeKey: string, deviceScope: string, day: string) {
  const since = day + "T00:00:00Z";
  const until = new Date(Date.parse(since) + 86400000).toISOString();
  return "/devices/changes?" + new URLSearchParams({ attributeKey, deviceScope, since, until });
}

function DailyCounts({ history, currentValues, dayUrl, group }: {
  history: History; currentValues: AttributeValue[]; group: boolean; dayUrl: (day: string) => string;
}) {
  const { t } = useLocale();
  const w = t.attributeHistory;
  const location = useLocation();
  // A day's changes remember this page, so Changes offers "Back to results" to it (#1135).
  const from = resultsState(location);
  const colors = new Map(currentValues.map((value, i) => [value, valueColor(i)]));
  for (const value of history.values) if (!colors.has(value)) colors.set(value, valueColor(colors.size));
  const labels = group ? new Map<AttributeValue, string>([["in", t.groupList.members], ["not_in", t.groupList.notMembers], ["unknown", t.groupList.unknown]]) : undefined;
  const columns = history.values.map(value => ({ label: labels?.get(value) ?? String(value), color: colors.get(value)! }));
  columns.push({ label: w.other, color: coverageColors.other }, { label: t.attributeDetail.noValue, color: coverageColors.noValue },
    { label: t.attributeDetail.notReported, color: coverageColors.notReported });
  const rows = history.days.map(day => ({ ...day, segments: [...day.counts, day.other, day.noValue, day.notReported] }));
  const max = Math.max(1, ...rows.map(row => row.segments.reduce((sum, n) => sum + n, 0)));
  return <>
    <p>{w.counts}</p>
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">{columns.map(({ label, color }, i) =>
      <li key={i}><span aria-hidden="true" className="mr-1 inline-block size-3" style={{ background: color }} />{label}</li>)}</ul>
    <div className="overflow-x-auto">
      <span className="text-xs">{w.scale(max)}</span>
      <div className="flex h-32 items-end gap-px border-b" style={{ minWidth: rows.length * 4 }}>
        {rows.map(row => <Link key={row.day} to={dayUrl(row.day)} state={from} className="flex h-full flex-1 flex-col-reverse focus-visible:outline"
          aria-label={w.changes(row.day)} title={w.changes(row.day)}>
          {row.segments.map((n, i) => n > 0 && <div key={i} style={{ height: n / max * 100 + "%", background: columns[i].color }}
            title={row.day + " · " + columns[i].label + " (" + n + ")"} />)}
        </Link>)}
      </div>
      <div className="flex justify-between text-xs"><span>{rows[0].day}</span><span>{rows.at(-1)?.day}</span></div>
    </div>
    <details><summary>{w.table}</summary><div className="max-h-96 overflow-auto">
      <table className="text-left text-sm"><caption className="sr-only">{w.table}</caption><thead><tr>
        <th scope="col">{w.day}</th><th scope="col">{w.devices}</th>
        {columns.map((column, i) => <th scope="col" key={i} className="px-2">{column.label}</th>)}
      </tr></thead><tbody>{rows.map(row => <tr key={row.day}><th scope="row"><Link className="underline" to={dayUrl(row.day)} state={from}>{row.day}</Link></th><td>{row.total}</td>
        {row.segments.map((n, i) => <td key={i} className="px-2">{n}</td>)}</tr>)}</tbody></table>
    </div></details>
  </>;
}

export function AttributeHistory({ attribute, scope, currentValues }: { attribute: string; scope: string; currentValues: AttributeValue[] }) {
  const { t } = useLocale();
  const w = t.attributeHistory;
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const range = params.get("historyDays");
  const days = range === "90" || range === "365" ? range : "30";
  const url = "/attributes/" + encodeURIComponent(attribute) + "/history?" + new URLSearchParams({ deviceScope: scope, days });
  const [result, setResult] = useState<{ url: string; data?: History; error?: string }>();
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<History>(url, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setResult({ url, data });
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ url, error: error instanceof ApiError && error.status === 403 && error.detail?.startsWith("Value charts are off") ? t.attributeDetail.off :
        error instanceof ApiError && error.status === 404 ? t.attributeDetail.unavailable : w.failed });
    });
    return () => controller.abort();
  }, [url, t, w]);
  const state = result?.url === url ? result : undefined;
  const data = state?.data;
  const tracking = data?.reason === "not_tracked" || data?.reason === "muted";
  return <section aria-label={w.title} className="space-y-2 rounded-lg border p-4">
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-xl font-semibold">{w.title}</h2>
      <label>{w.period} <select value={days} onChange={e => {
        const next = new URLSearchParams(params); next.set("historyDays", e.target.value); setParams(next, { state: location.state });
      }}>{[30, 90, 365].map(n => <option key={n} value={n}>{w.days(n)}</option>)}</select></label>
    </div>
    {state?.error ? <p role="alert">{state.error}</p> : !data ? <p>{t.auth.loading}</p> : <>
      {data.since && <p>{(attribute.startsWith("group:") ? w.groupCoverage : w.coverage)(data.since)}</p>}
      {data.reason && <p>{w[data.reason]} {tracking && <Link className="underline" to="/settings/change-tracking">{t.nav.changeTracking}</Link>}</p>}
      {data.days.length > 0 && <DailyCounts group={attribute.startsWith("group:")} history={data} currentValues={currentValues} dayUrl={day => changesUrl(attribute, scope, day)} />}
    </>}
  </section>;
}
