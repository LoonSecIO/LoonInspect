import { InventoryPanel } from "../devices/InventoryPanel";
import { resultsLink } from "../devices/inventoryNavigation";
import { inventoryCopy } from "../devices/inventoryCopy";
import { attributeText } from "./attributeText";
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { ApiError, apiRequest } from "@/config/api";
import { defaultScope, isConnectionId, readScope, scopeJson, type ScopeRule } from "@/features/catalog/deviceScope";
import type { ScopeOptions } from "@/features/catalog/patchPlanTypes";
import { DeviceTable } from "@/features/devices/DevicesPage";
import { DeviceExport } from "@/features/devices/DeviceExport";
import { deviceFilterParams } from "@/features/devices/api";
import { ScopeBar, ScopeBoundary } from "@/features/devices/ScopeBar";
import { intersectRules, useDeviceScopeBar, useUnitOptions } from "@/features/devices/useDeviceScopeBar";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";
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
/** The keyboard's place across a bucket press (#1163). The press narrows the device filter and
 *  the whole selection is read again, so the pressed bucket goes. `box` is around the selection
 *  and stays: it holds the focus until the new chart gives it back to the bucket of that `label`. */
type Narrowing = RefObject<{ box: HTMLDivElement | null; label: string | null }>;

/** The box can take the focus only for as long as it holds it, so a pointer press inside it
 *  lands where it always did. */
function park(from: Element, narrowing: Narrowing, label: string) {
  const { box } = narrowing.current;
  if (!box) return;
  box.tabIndex = -1;
  handFocus(from, box, { preventScroll: true });
  if (box !== document.activeElement) { box.removeAttribute("tabindex"); return; }
  narrowing.current.label = label;
  const release = () => {
    if (!document.hasFocus()) return; // The window lost the focus, not the box: it keeps its place.
    box.removeAttribute("tabindex");
    box.removeEventListener("blur", release);
  };
  box.addEventListener("blur", release);
}

// These inventory attributes contain Jamf IDs, which can repeat on another server.
// An attribute condition itself has no connection, so keep it inside a single server's scope.
function needsConnection(attribute: string, filter: Filter) {
  return (attribute === "field:user_and_location.departmentId" || attribute === "field:user_and_location.buildingId")
    && filter.scope !== null && !filter.scope?.connectionId;
}

function UnitConnection({ filter, servers, read }: {
  filter: Filter; servers?: ScopeOptions["connections"]; read: ReturnType<typeof useUnitOptions>;
}) {
  const { t, locale } = useLocale();
  const de = locale === "de";
  const [id, setId] = useState("");
  if (read.options === undefined) return <p role="status">{t.auth.loading}</p>;
  if (read.options === null) return <p role="alert" className="text-sm text-destructive">
    {t.scopeBar.unitUnavailable}{" "}
    <button type="button" className="underline aria-disabled:opacity-50" aria-disabled={read.retrying || undefined}
      onClick={read.retry}>{inventoryCopy[locale].retry}</button>
  </p>;
  if (!servers) return <p role="alert">{de
    ? "Der Server gibt die Jamf-Verbindungen nicht an. Prüfen Sie die LoonInspect-Version, bevor Sie nach einer ID filtern."
    : "The server did not identify the Jamf connections. Check the LoonInspect version before filtering by ID."}</p>;
  if (!servers.length) return <p role="alert">{de
    ? "Keine Jamf-Verbindung verfügbar. Prüfen Sie die Verbindungen in den Einstellungen."
    : "No Jamf connection is available. Check Connections in Settings."}</p>;
  if (servers.length === 1) return null;
  const server = servers.find(source => String(source.id) === id);
  const next = server && readScope(scopeJson({ ...(filter.scope ?? defaultScope), connectionId: server.id }));
  return <form className="space-y-2 text-sm" onSubmit={event => { event.preventDefault(); if (next) filter.setScope(next); }}>
    <p>{de
      ? "Diese Zählung fasst gleiche IDs mehrerer Jamf-Server zusammen. Wählen Sie eine Verbindung, bevor Sie nach einer bestimmten ID filtern."
      : "These counts combine IDs across servers. Choose one Jamf connection before filtering by a specific ID."}</p>
    <label>{de ? "Jamf-Verbindung" : "Jamf connection"}{" "}
      <select className="max-w-full rounded border bg-background p-2" value={id} onChange={event => setId(event.target.value)}>
        <option value="">{de ? "Verbindung auswählen" : "Choose a connection"}</option>
        {servers.map(source => <option key={source.id} value={source.id}>{source.name} · #{source.id}</option>)}
      </select>
    </label>
    <button type="submit" className="ml-2 underline disabled:opacity-50" disabled={!next}>
      {de ? "Verbindung verwenden" : "Use connection"}
    </button>
  </form>;
}

function Chart({ data, attribute, filter, narrowingRef }: { data: Breakdown; attribute: string; filter: Filter; narrowingRef: Narrowing }) {
  const w = useLocale().t.attributeDetail;
  const [pie, setPie] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  const chooseServer = needsConnection(attribute, filter) && data.total > 0 && !data.unique
    && data.rows.some(row => "value" in row && row.filterValue !== null);
  const read = useUnitOptions(chooseServer);
  // Older responses omit the provider. Never guess that a lone connection is Jamf.
  const sources = read.options?.connections;
  const servers = sources?.every(c => isConnectionId(c?.id) && typeof c.name === "string" && typeof c.provider === "string" && c.provider)
    ? sources.filter(c => c.provider === "jamf") : undefined;
  // A layout effect, so it runs in the commit that puts this chart on screen. A plain effect
  // runs after React has yielded to the browser, and a press on this chart's own bucket can
  // land in between: the effect then took that press for one in the chart it replaced, handed
  // the focus back to the pressed bucket as it went, and left the keyboard on <body>.
  useLayoutEffect(() => {
    // This chart replaced the one a bucket was pressed in. If the box still holds the focus
    // and the answer has that bucket, the bucket takes it back; otherwise it stays on the box.
    const { box, label } = narrowingRef.current;
    narrowingRef.current.label = null;
    if (label === null || box !== document.activeElement) return;
    handFocus(box, [...list.current?.querySelectorAll("button") ?? []].find(bucket => bucket.dataset.bucket === label));
  }, [narrowingRef]);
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
    {chooseServer && <UnitConnection filter={filter} servers={servers} read={read} />}
    {data.multiValued && <p>{w.multi}</p>}
    {canPie && <button className="underline" onClick={() => setPie(!pie)}>{chartPie ? w.bars : w.pie}</button>}
    {stops && <div aria-hidden="true" className="size-36 rounded-full" style={{ background: "conic-gradient(" + stops + ")" }} />}
    <ul ref={list} className="space-y-2">{buckets.map(({ label, count, rule, special }, i) => {
      // Add the sole Jamf connection only on an ID click. The unreported bucket
      // carries no ID and remains usable while the connection read is pending.
      const next = rule && (chooseServer && rule.operator !== "unknown"
        ? servers?.length === 1 && intersectRules({ ...(filter.scope ?? defaultScope), connectionId: servers[0].id }, [rule])
        : filter.withRule(rule, true));
      const content = <>
        {chartPie && <span className="mr-2 inline-block size-3" style={{ background: colors[i] }} />}
        <span>{label} ({count}){!next && " · " + w.noExact}</span>
        {!chartPie && <span aria-hidden="true" className="block h-2 rounded" style={{ background: colors[i], width: count / data.total * 100 + "%" }} />}
      </>;
      return <li key={i} className={special ? "border-t pt-2" : ""}>
        {next ? <button type="button" data-bucket={label} className="block w-full text-left underline" onClick={event => {
          park(event.currentTarget, narrowingRef, label);
          filter.setScope(next);
        }}>
          {content}
        </button> : content}
      </li>;
    })}</ul>
  </section>;
}

export function AttributeDetail() {
  return <ScopeBoundary><ScopedRecord /></ScopeBoundary>;
}

function ScopedRecord() {
  const { t, locale } = useLocale();
  const location = useLocation();
  const { key = "" } = useParams();
  const [params] = useSearchParams();
  const filter = useDeviceScopeBar();
  const narrowing = useRef<Narrowing["current"]>({ box: null, label: null });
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
    {filter.scope !== null && <div ref={box => { narrowing.current.box = box; }}>
      <Selection key={JSON.stringify([key, raw])} attribute={key} raw={raw} filter={filter} narrowingRef={narrowing} />
    </div>}
  </div>;
}

function Selection({ attribute, raw, filter, narrowingRef }: { attribute: string; raw: string; filter: Filter; narrowingRef: Narrowing }) {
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
    {error ? <p role="alert">{w[error]}</p> : data ? <Chart data={data} attribute={attribute} filter={filter} narrowingRef={narrowingRef} /> : <p>{t.auth.loading}</p>}
    {data && <AttributeHistory attribute={attribute} scope={raw} currentValues={data.rows.flatMap(row => "value" in row ? [row.value] : [])} />}
    {(data || error === "off") && <DeviceTable query={query} onPageChange={page => {
      const next = new URLSearchParams(params); next.set("page", String(page)); setParams(next, { state: location.state });
    }} extraColumn={{ header: title, cell: device => device.attributeValues?.length ? device.attributeValues.map(String).join(", ") :
      device.attributeValues && attribute.startsWith("ea:") ? w.noValue : w.notReported }}
      actions={({ total }, filters) => <DeviceExport query={deviceFilterParams(filters).toString()} total={total} />} />}
  </section>;
}
