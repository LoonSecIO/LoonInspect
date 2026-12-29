import { AppliedScope, InventoryPanel } from "../devices/InventoryPanel";
import { inventoryCopy } from "../devices/inventoryCopy";
import { inventoryHref, resultsLink, resultsState } from "../devices/inventoryNavigation";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useSearchParams } from "react-router";
import { ApiError, apiRequest } from "@/config/api";
import { ScopeBar, ScopeBoundary } from "@/features/devices/ScopeBar";
import { useDeviceScopeBar } from "@/features/devices/useDeviceScopeBar";
import { defaultScope, scopeJson } from "@/features/catalog/deviceScope";
import { useLocale } from "@/i18n/LocaleContext";

interface Group {
  mdmConnectionId: number; id: string; name: string | null; smartGroup: boolean; siteId: string | null;
  members: number; notMembers: number; unknown: number; criteriaCount: number;
  lastDefinitionChange: string | null; costRank: number | null; departedAt: string | null;
}

export function GroupsPage() {
  const { t, locale } = useLocale();
  const location = useLocation();
  const { search, pathname } = location;
  const isCost = pathname === "/devices/groups/cost";
  const detail = !isCost && pathname !== "/devices/groups";
  const back = resultsLink(location, "/devices/groups");
  // Opened from the census, the list tab is the way back, and takes the census's own state.
  const fromList = back.restores && /^\/devices\/groups(?:\?|$)/.test(back.to);
  const list = !detail ? { to: "/devices/groups" + search, state: undefined } : fromList ? back :
    { to: inventoryHref("/devices/groups", location), state: undefined };
  const tab = ({ isActive }: { isActive: boolean }) => "border-b-2 px-1 pb-2 text-sm font-medium " +
    (isActive ? "border-primary text-foreground" : "border-transparent text-muted-foreground");
  return <section className="space-y-4">
    <h1 className="text-3xl font-bold">{t.nav.groups}</h1>
    <nav aria-label={t.nav.groups} className="flex gap-4 border-b">
      <NavLink end to={list.to} state={list.state} className={tab}>{t.groupList.list}</NavLink>
      <NavLink to={"/devices/groups/cost" + search} className={tab}>{t.nav.smartGroupCost}</NavLink>
    </nav>
    {detail && !fromList && back.restores &&
      <Link className="text-sm underline" to={back.to} state={back.state}>{inventoryCopy[locale].results}</Link>}
    {isCost && <AppliedScope note={inventoryCopy[locale].noGroupFilter} />}
    <Outlet />
  </section>;
}

export function GroupList() {
  const filter = useDeviceScopeBar();
  const [params] = useSearchParams();
  const scope = params.get("deviceScope");
  // Two keys, not one: siblings that share a key leave the old bar on the page when the filter changes.
  return <>
    <ScopeBoundary><ScopeBar key={`bar:${scope}`} filter={filter} total={null} /></ScopeBoundary>
    {filter.scope !== null && <Census key={`census:${scope}`} scope={scope} />}
  </>;
}

function Census({ scope }: { scope: string | null }) {
  const { t, locale } = useLocale();
  const w = t.groupList;
  const location = useLocation();
  function groupHref(row: Group, membership?: string) {
    const query = new URLSearchParams({ deviceScope: scope ?? scopeJson(defaultScope) });
    if (membership) query.set("membership", membership);
    return row.mdmConnectionId + "/" + encodeURIComponent(row.id) + "?" + query;
  }
  const [params, setParams] = useSearchParams();
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const query = scope === null ? "" : "?" + new URLSearchParams({ deviceScope: scope });
    apiRequest<{ items: Group[] }>("/groups" + query, { signal: controller.signal }).then(answer => {
      if (!controller.signal.aborted) setGroups(answer.items);
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason instanceof ApiError && reason.detail ? reason.detail : "");
    });
    return () => controller.abort();
  }, [scope]);

  const search = params.get("q") ?? "";
  const kind = params.get("kind") ?? "";
  const site = params.get("site") ?? "";
  const empty = params.get("empty") === "1";
  const sort = params.get("sort") ?? "name";
  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: key === "q" });
  }
  const sites = [...new Set(groups?.flatMap(row => row.siteId === null ? [] : [row.siteId]))].sort();
  const rows = groups?.filter(row =>
    (!site || row.siteId === site) && (!kind || kind === (row.smartGroup ? "smart" : "static")) &&
    (!empty || (row.members === 0 && row.unknown === 0)) &&
    (row.name ?? row.id).toLocaleLowerCase(locale).includes(search.trim().toLocaleLowerCase(locale))
  ).sort((a, b) => {
    if (sort === "members") return b.members - a.members;
    if (sort === "rank") return (a.costRank ?? Infinity) - (b.costRank ?? Infinity);
    if (sort === "changed") return (b.lastDefinitionChange ?? "").localeCompare(a.lastDefinitionChange ?? "");
    return (a.name ?? a.id).localeCompare(b.name ?? b.id, locale);
  });
  const control = "block rounded border bg-background px-3 py-2";
  return <>
    <InventoryPanel title={error === null && rows ? inventoryCopy[locale].groups(rows.length) : "—"}
      hint={inventoryCopy[locale].groupNote}>
      <div className="flex flex-wrap items-end gap-4 text-sm">
        <label>{w.search}<input className={control} type="search" value={search} onChange={e => update("q", e.target.value)} /></label>
        <label>{w.kind}<select className={control} value={kind} onChange={e => update("kind", e.target.value)}>
          <option value="">{w.all}</option><option value="smart">{w.smart}</option><option value="static">{w.static}</option>
        </select></label>
        <label>{w.site}<select className={control} value={site} onChange={e => update("site", e.target.value)}>
          <option value="">{w.all}</option>{sites.map(id => <option key={id}>{id}</option>)}
        </select></label>
        <label>{w.sort}<select className={control} value={sort} onChange={e => update("sort", e.target.value)}>
          {(["name", "members", "rank", "changed"] as const).map(key => <option key={key} value={key}>{w[key]}</option>)}
        </select></label>
        <label><input type="checkbox" checked={empty} onChange={e => update("empty", e.target.checked ? "1" : "")} /> {w.emptyOnly}</label>
      </div>
    </InventoryPanel>
    {error !== null ? <p role="alert">{error || w.loadError}</p> : !rows ? <p>{t.auth.loading}</p> :
      !rows.length ? <p>{w.noRows}</p> : <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr>{[w.name, w.kind, w.site, w.members, w.notMembers, w.unknown, w.criteria, w.changed, w.rank].map(text =>
          <th key={text} className="px-3 py-2">{text}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={JSON.stringify([row.mdmConnectionId, row.id])} className="border-t">
          <th scope="row" className="px-3 py-2"><Link className="underline" state={resultsState(location)} to={groupHref(row)}>{row.name ?? row.id}</Link>{row.departedAt && <small className="block">{w.departed}</small>}</th>
          <td className="px-3 py-2">{row.smartGroup ? w.smart : w.static}</td>
          <td className="px-3 py-2">{row.siteId ?? "—"}</td>
          {([["in", w.members, row.members], ["not_in", w.notMembers, row.notMembers], ["unknown", w.unknown, row.unknown]] as const)
            .map(([state, label, count]) => <td key={state} className="px-3 py-2 tabular-nums">
              {count ? <Link className="underline" state={resultsState(location)} to={groupHref(row, state)}
                aria-label={`${row.name ?? row.id} · ${label}: ${count}`}>{count}</Link> : count}
            </td>)}
          {[row.criteriaCount,
            row.lastDefinitionChange && new Date(row.lastDefinitionChange).toLocaleString(locale), row.costRank].map((v, i) =>
            <td key={i} className="px-3 py-2">{v ?? "—"}</td>)}
        </tr>)}</tbody>
      </table></div>}
  </>;
}
