import { useEffect, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { Button } from "@/components/ui/button";
import { useAuthStore, useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { defaultScope, type ScopeRule } from "@/features/catalog/deviceScope";
import { listApplications, type Application } from "@/features/devices/applicationsApi";
import { ScopeBar, ScopeBoundary } from "@/features/devices/ScopeBar";
import { focusScope, useDeviceScopeBar } from "@/features/devices/useDeviceScopeBar";
import type { PatchPolicyApp } from "@/features/support/patchPolicyFeed";
import { useLocale } from "@/i18n/LocaleContext";
import { useKeptState } from "./useKeptState";
import { policyPlanHref } from "./policyDraft";
import { isSliderStop } from "./replay";
import { sourceTrack, type WalkSource } from "./walk";

const copy = {
  en: {
    scale: "Scale to my environment",
    plan: "Plan this policy",
    close: "Close planning",
    recent: "Last contact within 7 days",
    loading: "Counting current Macs with this app…",
    unavailable: "The installed app count is unavailable. Try again or change the device filter.",
    retry: "Try again",
    noBundle: "No bundle ID is available to look up this app in inventory.",
    none: "No current Macs in this scope have the app installed.",
    choose: "Choose one installed app",
    count: (name: string, count: number) => `${name} on ${count.toLocaleString("en")} current ${count === 1 ? "Mac" : "Macs"} in Jamf inventory · all versions`,
    estimate: "Projection only. Each Mac follows the same modeled update history. Inventory supplies the current count only.",
    reference: "The chart still shows one reference Mac.",
    review: "Review in Patch Plans"
  },
  de: {
    scale: "Auf meine Umgebung hochrechnen",
    plan: "Diese Richtlinie planen",
    close: "Planung schließen",
    recent: "Letzter Kontakt innerhalb von 7 Tagen",
    loading: "Aktuelle Macs mit dieser App werden gezählt…",
    unavailable: "Die Anzahl der Macs mit dieser App ist nicht verfügbar. Versuchen Sie es erneut oder ändern Sie den Gerätefilter.",
    retry: "Erneut versuchen",
    noBundle: "Ohne Bundle-ID kann diese App im Inventar nicht gesucht werden.",
    none: "Auf keinem aktuellen Mac in dieser Auswahl ist die App installiert.",
    choose: "Eine installierte App auswählen",
    count: (name: string, count: number) => `${name} auf ${count.toLocaleString("de")} ${count === 1 ? "aktuellem Mac" : "aktuellen Macs"} im Jamf-Inventar · alle Versionen`,
    estimate: "Hochrechnung für denselben modellierten Updateverlauf auf allen Macs. Das Inventar liefert nur die aktuelle Anzahl.",
    reference: "Das Diagramm zeigt weiterhin einen Referenz-Mac.",
    review: "In Patch-Plänen prüfen"
  }
};

const recent: ScopeRule = { field: "contact", operator: "within", value: "7", key: "" };

// q is a substring search. Only keep exact bundle IDs, and never infer a
// single identity from a partial page. Each appHash already counts distinct
// current Macs across versions. Two identities can share Macs.
async function installedApps(bundles: string[], deviceScope: string, cancelled: () => boolean) {
  const choices = new Map<string, Application>();
  for (const q of bundles) {
    const seen = new Set<string>();
    let total: number | undefined;
    for (let page = 1; ; page++) {
      if (cancelled()) return [];
      const result = await listApplications({ q, deviceScope, pageSize: 500, ...(page > 1 ? { page } : {}) });
      total ??= result.total;
      if (!Number.isSafeInteger(total) || total < 0 || result.total !== total || result.page !== page
        || result.items.length !== Math.min(500, total - seen.size)) throw new Error("Incomplete app list");
      for (const item of result.items) {
        if (seen.has(item.appHash)) throw new Error("App list changed while paging");
        seen.add(item.appHash);
        if (item.bundleId.toLowerCase() !== q) continue;
        if (!item.appHash.trim() || !item.name.trim() || !Number.isSafeInteger(item.deviceCount) || item.deviceCount < 0) {
          throw new Error("Invalid installed application");
        }
        if (item.deviceCount > 0) choices.set(item.appHash, item);
      }
      if (seen.size === total) break;
    }
  }
  return [...choices.values()];
}

type Props = {
  app: PatchPolicyApp;
  source: WalkSource;
  track: string;
  stop: string;
  calendar?: "published" | "complete";
  children: (multiplier: number, scaled: boolean) => ReactNode;
};

export function PolicyScope({ app, source, track, stop, calendar = "published", children }: Props) {
  const canReadApps = useHasPermission(PERMISSIONS.APP_READ);
  const canReadDevices = useHasPermission(PERMISSIONS.DEVICE_READ);
  const canWrite = useHasPermission(PERMISSIONS.PATCH_PLAN_WRITE);
  const user = useAuthStore(state => state.user);
  const words = copy[useLocale().locale];
  const [params, setParams] = useSearchParams();
  const filter = useDeviceScopeBar();
  const scale = params.get("scale") === "installed";
  function setScale(enabled: boolean) {
    const next = new URLSearchParams(params);
    if (enabled) next.set("scale", "installed");
    else next.delete("scale");
    setParams(next, { replace: true });
  }
  // Kept above the walk: a new date rule, window or CVE page redraws the walk, never this panel's
  // choices. A count already read for the same app and filter is not asked for again.
  const [planning, setPlanning] = useKeptState("scope.planning", false);
  const [attempt, setAttempt] = useKeptState("scope.attempt", 0);
  const [read, setRead] = useKeptState<{ key: string; apps: Application[] | null; selected?: string } | undefined>("scope.read", undefined);

  const trackName = app.tracks.find(each => each.track === track)?.label;
  const proposal = canWrite && source !== "public" && isSliderStop(stop) && stop !== "never"
    && trackName && sourceTrack(app, source, track)?.available
    ? { source, stop, track: trackName, calendar } as const : null;
  const open = canReadApps && canReadDevices && (scale || (planning && !!proposal));
  // An explicit empty ruleset asks the API for current Macs only. Preserve the
  // exact spelling of a valid URL filter, including near-limit nested scopes.
  const invalid = filter.scope === null || params.getAll("deviceScope").length > 1;
  const scope = params.get("deviceScope") ?? JSON.stringify(defaultScope);
  const bundles = JSON.stringify([...new Set(app.bundleIds.map(id => id.trim().toLowerCase()).filter(Boolean))]);
  const key = open && !invalid && bundles !== "[]"
    ? JSON.stringify([user?.tenant?.id, user?.id, app.app, bundles, scope, attempt]) : null;
  // A read for another key is never drawn (`apps` below), and is replaced when this key's read lands.
  const held = read?.key === key;

  useEffect(() => {
    if (!key || held) return;
    let cancelled = false;
    installedApps(JSON.parse(bundles), scope, () => cancelled)
      .then(apps => { if (!cancelled) setRead({ key, apps }); })
      .catch(() => { if (!cancelled) setRead({ key, apps: null }); });
    return () => { cancelled = true; };
  }, [key, held, bundles, scope, setRead]);

  if (!canReadApps || !canReadDevices) return children(1, false);
  const apps = held ? read?.apps : undefined;
  const selected = apps?.length === 1 ? apps[0] : apps?.find(item => item.appHash === read?.selected);
  const scaled = scale && !!selected;
  const hasRecent = filter.scope?.match === "all" && filter.scope.rules.some(rule =>
    "field" in rule && rule.field === recent.field && rule.operator === recent.operator && rule.value === recent.value);
  return <>
    <section className="space-y-3 rounded-lg border bg-card p-3 text-sm" aria-label={words.scale}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="inline-flex items-center gap-2 font-medium">
          <input type="checkbox" checked={scale} onChange={event => setScale(event.target.checked)} />{words.scale}
        </label>
        {proposal && !scale && <Button type="button" variant="outline" size="sm" aria-expanded={planning}
          onClick={() => setPlanning(!planning)}>{planning ? words.close : words.plan}</Button>}
      </div>
      {open && <>
        <ScopeBoundary><div className="flex flex-wrap items-center gap-2">
          <ScopeBar key={scope} filter={invalid ? { ...filter, scope: null } : filter} total={null} />
          {!invalid && !hasRecent && <Button type="button" variant="outline" size="sm" disabled={!filter.withRule(recent, true)}
            onClick={event => { focusScope(event.currentTarget); filter.addRule(recent); }}>{words.recent}</Button>}
        </div></ScopeBoundary>
        {!invalid && <div className="flex flex-wrap items-center justify-between gap-2">
          {bundles === "[]" ? <p role="status">{words.noBundle}</p>
            : apps === undefined ? <p role="status">{words.loading}</p>
            : apps === null ? <><p role="alert">{words.unavailable}</p>
              <Button type="button" variant="outline" size="sm" onClick={() => setAttempt(attempt + 1)}>{words.retry}</Button></>
            : !apps.length ? <p role="status">{words.none}</p>
            : apps.length > 1 && <select className="max-w-full rounded-md border bg-background p-2" aria-label={words.choose}
              value={selected?.appHash ?? ""} onChange={event => { if (read) setRead({ ...read, selected: event.target.value }); }}>
              <option value="">{words.choose}</option>
              {apps.map(item => <option key={item.appHash} value={item.appHash}>{item.name} · {item.bundleId} · {item.deviceCount}</option>)}
            </select>}
          {selected && <p role="status" className="font-medium">{words.count(selected.name, selected.deviceCount)}</p>}
          {selected && proposal && <Link className="font-medium underline underline-offset-4"
            to={policyPlanHref(selected.appHash, scope, { ...proposal, name: selected.name })}>{words.review}</Link>}
        </div>}
        <p className="text-xs text-muted-foreground">{scaled ? words.estimate : words.reference}</p>
      </>}
    </section>
    {children(scaled ? selected.deviceCount : 1, scaled)}
  </>;
}
