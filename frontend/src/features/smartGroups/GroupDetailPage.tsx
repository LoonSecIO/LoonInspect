import { InventoryPanel } from "../devices/InventoryPanel";
import { resultsState } from "../devices/inventoryNavigation";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { ApiError, apiRequest } from "@/config/api";
import { valueColor } from "@/features/attributes/attributeColors";
import { AttributeHistory } from "@/features/attributes/AttributeHistory";
import { defaultScope, scopeJson } from "@/features/catalog/deviceScope";
import { deviceFilterParams } from "@/features/devices/api";
import { DeviceExport } from "@/features/devices/DeviceExport";
import { DeviceTable } from "@/features/devices/DevicesPage";
import { ScopeBar, ScopeBoundary } from "@/features/devices/ScopeBar";
import { useDeviceScopeBar } from "@/features/devices/useDeviceScopeBar";
import { handFocus } from "@/lib/handFocus";
import { useLocale } from "@/i18n/LocaleContext";

const states = ["in", "not_in", "unknown"] as const;
const help = "https://github.com/LoonSecIO/LoonInspect/blob/main/docs/troubleshooting.md#15-i-deleted-a-smart-group-and-the-changes-page-says-nothing";
interface Criterion { name?: string; andOr?: string; searchType?: string; value?: string; openingParen?: boolean; closingParen?: boolean }
interface Detail {
  name: string | null; mdmConnectionId: number; id: string; kind: "smart" | "static"; siteId: string | null;
  mdmProvider: string; jamfUrl: string | null; catalogStatus: "ambiguous" | "denied" | "empty" | "unreadable" | "observed" | null; departedAt: string | null; criteria: Criterion[];
  criterionAttributes: Record<string, string>; attributeKey: string; members: number; notMembers: number; unknown: number;
}

export function GroupDetailPage() {
  return <ScopeBoundary><ScopedRecord /></ScopeBoundary>;
}

function ScopedRecord() {
  const { connectionId = "", groupId = "" } = useParams();
  const [params] = useSearchParams();
  const raw = params.get("deviceScope");
  const filter = useDeviceScopeBar();
  if (raw === null) {
    const next = new URLSearchParams(params); next.set("deviceScope", scopeJson(defaultScope));
    return <Navigate replace to={{ search: next.toString() }} />;
  }
  if (filter.scope === null) return <ScopeBar filter={filter} total={null} />;
  const path = "/groups/" + encodeURIComponent(connectionId) + "/" + encodeURIComponent(groupId);
  return <GroupRecord key={JSON.stringify([path, raw])} path={path} raw={raw} filter={filter} />;
}

function GroupRecord({ path, raw, filter }: { path: string; raw: string; filter: ReturnType<typeof useDeviceScopeBar> }) {
  const location = useLocation();
  const { t, locale } = useLocale();
  const w = t.groupDetail, list = t.groupList, cost = t.smartGroupCost;
  const [params, setParams] = useSearchParams();
  const [data, setData] = useState<Detail>();
  const [error, setError] = useState<"denied" | "unavailable" | "failed">();
  const toggles = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<Detail>(path + "?" + new URLSearchParams({ deviceScope: raw }), { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(e => { if (!controller.signal.aborted) setError(e instanceof ApiError && e.status === 404 ?
        e.detail?.includes("Jamf denied") ? "denied" : "unavailable" : "failed"); });
    return () => controller.abort();
  }, [path, raw]);
  const guide = <a className="underline" href={help}>{w.help}</a>;
  if (error) return <><p role="alert">{w[error]} {guide}</p><ScopeBar filter={filter} total={null} /></>;
  if (!data) return <p>{t.auth.loading}</p>;
  const policy = data.mdmProvider === "addigy"; // An Addigy group is always a policy.
  const counts = [data.members, data.notMembers, data.unknown], labels = [list.members, list.notMembers, list.unknown];
  const selected = states.find(value => value === params.get("membership"));
  const tableScope = selected ? filter.withRule({ field: "attribute", key: data.attributeKey, operator: "is", value: selected }, true) : raw;
  function change(key: string, value?: string) {
    const next = new URLSearchParams(params); next.delete("page");
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { state: location.state });
  }
  const query = { deviceScope: tableScope ?? raw, mdmConnectionId: data.mdmConnectionId, page: Number(params.get("page") ?? 1) };
  return <section className="space-y-4">
    <h2 className="text-2xl font-bold">{data.name ?? data.id}</h2>
    <p>{list[data.kind]} · {list.site}: {data.siteId === "-1" ? w.noSite : data.siteId ?? t.attributes.unknown}
      {data.jamfUrl && <> · <a className="underline" href={data.jamfUrl}>{w.jamf}</a></>}</p>
    {data.catalogStatus && data.catalogStatus !== "observed" && <p role="status">{policy && data.catalogStatus === "denied" ? w.policyDenied : w[data.catalogStatus]} {guide}</p>}
    {data.departedAt && <p>{cost.departed(new Date(data.departedAt).toLocaleString(locale))}</p>}
    {data.kind === "static" ? <p>{policy ? w.policy : w.manual}</p> : !data.criteria.length ? <p>{cost.noCriteria}</p> :
      <div className="overflow-x-auto"><table className="text-left"><caption>{list.criteria}</caption><thead><tr>
        {[w.join, cost.criterionField, cost.criterionOperator, cost.criterionValue].map(label => <th key={label}>{label}</th>)}
      </tr></thead><tbody>{data.criteria.map((c, i) => {
        const key = c.name && Object.hasOwn(data.criterionAttributes, c.name) && data.criterionAttributes[c.name];
        return <tr key={i}><td>{c.andOr}</td><td>{c.openingParen && "("}{key ?
          <Link className="underline" state={resultsState(location)} to={"/devices/attributes/" + encodeURIComponent(key) + "?" + new URLSearchParams({ deviceScope: raw })}>{c.name}</Link> : c.name}</td>
          <td>{c.searchType}</td><td>{c.value}{c.closingParen && ")"}</td></tr>;
      })}</tbody></table></div>}
    <InventoryPanel title={t.scopeBar.matchingDevices(counts.reduce((a, b) => a + b, 0))}>
      <ScopeBar filter={filter} total={null} />
      <div className="space-y-1" role="group" aria-label={list.members}>
        <div className="flex overflow-hidden rounded">{states.map((state, i) => counts[i] > 0 &&
          <button key={state} type="button" className="h-5 min-w-0 basis-0" style={{ flexGrow: counts[i], background: valueColor(i) }}
            aria-label={labels[i] + " (" + counts[i] + ")"} aria-pressed={selected === state} onClick={() => change("membership", state)} />)}</div>
        <div ref={toggles} className="flex flex-wrap gap-2">{states.map((state, i) =>
          <button key={state} type="button" aria-pressed={selected === state} className="rounded border px-2 py-1 aria-pressed:underline"
            onClick={() => change("membership", state)}><span aria-hidden="true" className="mr-1 inline-block size-3" style={{ background: valueColor(i) }} />
            {labels[i]} ({counts[i]})</button>)}</div>
      </div>
      {/* The reset goes with the choice it undoes, so its focus goes back to that choice (#1195). */}
      {selected && <button className="underline" onClick={event => { handFocus(event.currentTarget, toggles.current?.querySelector<HTMLElement>("[aria-pressed=true]")); change("membership"); }}>{w.all}</button>}
    </InventoryPanel>
    {tableScope === null ? <p role="alert">{w.limit}</p> : <DeviceTable groupKey={data.attributeKey} query={query} onPageChange={page => change("page", String(page))}
      actions={({ total }, filters) => <DeviceExport query={deviceFilterParams(filters).toString()} total={total} />} />}
    <AttributeHistory attribute={data.attributeKey} scope={raw} currentValues={[...states]} />
  </section>;
}
