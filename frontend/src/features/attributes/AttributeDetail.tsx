import { InventoryPanel } from "../devices/InventoryPanel";
import { resultsLink } from "../devices/inventoryNavigation";
import { inventoryCopy } from "../devices/inventoryCopy";
import { attributeText } from "./attributeText";
import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { ApiError, apiRequest } from "@/config/api";
import { defaultScope, scopeJson, type ScopeRule } from "@/features/catalog/deviceScope";
import { DeviceTable } from "@/features/devices/DevicesPage";
import { DeviceExport } from "@/features/devices/DeviceExport";
import { deviceFilterParams } from "@/features/devices/api";
import { ScopeBar } from "@/features/devices/ScopeBar";
import { useDeviceScopeBar } from "@/features/devices/useDeviceScopeBar";
import { useLocale } from "@/i18n/LocaleContext";
import { AttributeHistory } from "./AttributeHistory";
import { coverageColors, valueColor } from "./attributeColors";
import { DefinitionPanel } from "./DefinitionPanel";
import type { Attribute } from "./AttributesPage";

type Scalar = string | number | boolean;
type Row = { value: Scalar; filterValue?: string | null; count: number } | { from: string | number; to: string | number; count: number };
interface Breakdown {
  rows: Row[]; noValue: number; notReported: number; otherValues: number; otherDevices: number;
  total: number; distinctCount: number; unique: boolean; multiValued: boolean; unparsed?: number;
}
type Filter = ReturnType<typeof useDeviceScopeBar>;

function Chart({ data, attribute, filter }: { data: Breakdown; attribute: string; filter: Filter }) {
  const w = useLocale().t.attributeDetail;
  const [pie, setPie] = useState(false);
  if (!data.total) return <p>{w.empty}</p>;
  if (data.unique) return <p>{w.unique}</p>;
  const exact = (value: string, operator: ScopeRule["operator"] = "is"): ScopeRule =>
    ({ field: "attribute", key: attribute, operator, value });
  const buckets = data.rows.map(row => {
    if (!("value" in row)) return { label: w.range(row.from, row.to), count: row.count, special: false, rule: null };
    const token = row.filterValue === undefined ? String(row.value) : row.filterValue;
    return { label: row.filterValue ?? String(row.value), count: row.count, special: false, rule: token === null ? null : exact(token) };
  });
  const colors = buckets.map((_, i) => valueColor(i));
  for (const [label, count, rule, color] of [
    [w.other(data.otherValues), data.otherDevices, null, coverageColors.other], [w.unparsed, data.unparsed ?? 0, null, coverageColors.unparsed],
    [w.noValue, data.noValue, null, coverageColors.noValue], [w.notReported, data.notReported, attribute.startsWith("field:") ? exact("", "unknown") : null, coverageColors.notReported],
  ] as const) {
    if (!count) continue;
    colors.push(color);
    buckets.push({ label, count, rule, special: true });
  }
  const canPie = !data.multiValued && data.distinctCount <= 6 && buckets.length <= 6 && buckets.reduce((n, b) => n + b.count, 0) === data.total;
  const chartPie = pie && canPie;
  let end = 0;
  const stops = chartPie && buckets.map(({ count }, i) => {
    const start = end;
    end += count / data.total * 100;
    return colors[i] + " " + start + "% " + end + "%";
  }).join(", ");
  return <section className="space-y-2" aria-label={w.breakdown}>
    {data.multiValued && <p>{w.multi}</p>}
    {canPie && <button className="underline" onClick={() => setPie(!pie)}>{chartPie ? w.bars : w.pie}</button>}
    {stops && <div aria-hidden="true" className="size-36 rounded-full" style={{ background: "conic-gradient(" + stops + ")" }} />}
    <ul className="space-y-2">{buckets.map(({ label, count, rule, special }, i) => {
      const next = rule && filter.withRule(rule, true);
      const content = <>
        {chartPie && <span className="mr-2 inline-block size-3" style={{ background: colors[i] }} />}
        <span>{label} ({count}){!next && " · " + w.noExact}</span>
        {!chartPie && <span aria-hidden="true" className="block h-2 rounded" style={{ background: colors[i], width: count / data.total * 100 + "%" }} />}
      </>;
      return <li key={i} className={special ? "border-t pt-2" : ""}>
        {next ? <button type="button" className="block w-full text-left underline" onClick={() => filter.setScope(next)}>
          {content}
        </button> : content}
      </li>;
    })}</ul>
  </section>;
}

export function AttributeDetail() {
  const { t, locale } = useLocale();
  const location = useLocation();
  const { key = "" } = useParams();
  const [params] = useSearchParams();
  const filter = useDeviceScopeBar();
  const raw = params.get("deviceScope");
  if (raw === null) {
    const next = new URLSearchParams(params);
    next.set("deviceScope", scopeJson(defaultScope));
    return <Navigate replace to={{ search: next.toString() }} />;
  }
  // "Back to results" only when there are results to go back to; from a bookmark, the link
  // names the directory it opens, and not the panel's own title again.
  const back = resultsLink(location, "/devices/attributes");
  return <div className="space-y-4">
    <InventoryPanel title={t.nav.attributes}
      actions={<Link className="underline" to={back.to} state={back.state}>
        {back.restores ? inventoryCopy[locale].results : inventoryCopy[locale].allAttributes}</Link>}>
      <ScopeBar key={raw} filter={filter} total={null} />
    </InventoryPanel>
    {filter.scope !== null && <Selection key={JSON.stringify([key, raw])} attribute={key} raw={raw} filter={filter} />}
  </div>;
}

function Selection({ attribute, raw, filter }: { attribute: string; raw: string; filter: Filter }) {
  const { t } = useLocale();
  const location = useLocation();
  const w = t.attributeDetail;
  const [params, setParams] = useSearchParams();
  const [entry, setEntry] = useState<Attribute>();
  const [data, setData] = useState<Breakdown>();
  const [error, setError] = useState<"unavailable" | "off" | "failed">();
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    const query = new URLSearchParams({ deviceScope: raw });
    async function load() {
      const registry = await apiRequest<Attribute[]>("/attributes?" + query, options);
      const row = registry.find(item => item.key === attribute);
      if (controller.signal.aborted) return;
      if (!row) { setError("unavailable"); return; }
      setEntry(row);
      if (attribute.startsWith("ea:") && row.chartable !== true) { setError("off"); return; }
      const result = await apiRequest<Breakdown>("/attributes/" + encodeURIComponent(attribute) + "/breakdown?" + query, options);
      if (!controller.signal.aborted) setData(result);
    }
    load().catch(reason => {
      if (!controller.signal.aborted) setError(reason instanceof ApiError && reason.status === 404 ? "unavailable" :
        reason instanceof ApiError && reason.status === 403 && reason.detail?.startsWith("Value charts are off") ? "off" : "failed");
    });
    return () => controller.abort();
  }, [attribute, raw]);
  const title = attributeText(t.attributes.fieldLabels, attribute, entry?.label ?? attribute);
  const mdmConnectionId = entry?.origin === "jamf_group" ? Number(attribute.split(":")[1]) : undefined;
  const query = { deviceScope: raw, withAttribute: attribute, mdmConnectionId, page: Number(params.get("page") ?? 1) };
  return <section className="space-y-4">
    <h1 className="text-3xl font-bold [overflow-wrap:anywhere]">{title}</h1>
    {data && <p className="text-sm font-medium">{t.scopeBar.matchingDevices(data.total)}</p>}
    {entry && (attribute.startsWith("field:") || attribute.startsWith("ea:")) && <DefinitionPanel attribute={attribute} raw={raw} />}
    {entry?.departed && <p>{w.departed}</p>}
    {error ? <p role="alert">{w[error]}</p> : data ? <Chart data={data} attribute={attribute} filter={filter} /> : <p>{t.auth.loading}</p>}
    {data && <AttributeHistory attribute={attribute} scope={raw} currentValues={data.rows.flatMap(row => "value" in row ? [row.value] : [])} />}
    {(data || error === "off") && <DeviceTable query={query} onPageChange={page => {
      const next = new URLSearchParams(params); next.set("page", String(page)); setParams(next, { state: location.state });
    }} extraColumn={{ header: title, cell: device => device.attributeValues?.length ? device.attributeValues.map(String).join(", ") :
      device.attributeValues && attribute.startsWith("ea:") ? w.noValue : w.notReported }}
      actions={({ total }, filters) => <DeviceExport query={deviceFilterParams(filters).toString()} total={total} />} />}
  </section>;
}
