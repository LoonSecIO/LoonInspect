import { AppliedScope, InventoryPanel } from "../devices/InventoryPanel";
import { inventoryCopy } from "../devices/inventoryCopy";
import { resultsState } from "../devices/inventoryNavigation";
import { attributeText } from "./attributeText";
import { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { Input } from "@/components/ui/input";
import { apiRequest } from "@/config/api";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useLocale } from "@/i18n/LocaleContext";

type Origin = "jamf_inventory" | "jamf_extension_attribute" | "jamf_group";
export interface Attribute {
  key: string;
  label: string;
  origin: Origin;
  section: string;
  dataType: string | null;
  level: string;
  tracked: boolean;
  departed: boolean;
  chartable: boolean;
}

const selectStyle = "block h-10 rounded-md border border-input bg-background px-3";
const cell = "px-4 py-2";

export function AttributesPage() {
  const { t, locale } = useLocale();
  const location = useLocation();
  const words = t.attributes;
  const canConfigure = useHasPermission(PERMISSIONS.SYSTEM_WRITE);
  const canReadPolicy = useHasPermission(PERMISSIONS.CONNECTION_READ);
  const [params, setParams] = useSearchParams();
  const [entries, setEntries] = useState<Attribute[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    apiRequest<Attribute[]>("/attributes").then(rows => {
      if (active) setEntries(rows);
    }).catch(() => { if (active) setLoadFailed(true); });
    return () => { active = false; };
  }, []);

  const search = params.get("q") ?? "";
  const origin = params.get("origin") ?? "";
  const section = params.get("section") ?? "";
  const trackedOnly = params.get("tracked") === "1";
  function filter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: key === "q" });
  }
  const sections = new Set(entries?.map(row => row.section));
  if (section) sections.add(section);
  const sectionLabel = (key: string) => attributeText(t.changes.sections, key);
  const label = (row: Attribute) => attributeText(words.fieldLabels, row.key, row.label);
  const rows = entries?.filter(row => label(row).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()) &&
    (!origin || row.origin === origin) && (!section || row.section === section) && (!trackedOnly || row.tracked));

  async function toggle(row: Attribute) {
    const [, connection, definition] = /^ea:(\d+):(.+)$/.exec(row.key) ?? [];
    if (!connection || !definition) return;
    setSaving(row.key);
    setSaveError(null);
    try {
      const saved = await apiRequest<{ chartable: boolean }>(
        `/attributes/ea/${connection}/${encodeURIComponent(definition)}/chartability`,
        { method: "PUT", json: { chartable: !row.chartable } }
      );
      if (typeof saved?.chartable !== "boolean") {
        setSaveError(row.key);
        return;
      }
      setEntries(previous => previous?.map(item => item.key === row.key ? { ...item, chartable: saved.chartable } : item) ?? null);
    } catch {
      setSaveError(row.key);
    } finally {
      setSaving(null);
    }
  }

  return <section className="space-y-4">
    <h1 className="text-3xl font-bold tracking-tight">{t.nav.attributes}</h1>
    <InventoryPanel title={!loadFailed && rows ? `${t.nav.attributes} · ${rows.length.toLocaleString(locale)}` : t.nav.attributes}>
      <AppliedScope note={inventoryCopy[locale].attributeNote} />
      <div className="flex flex-wrap items-end gap-4 text-sm">
        <label>{words.search}<Input type="search" value={search} onChange={e => filter("q", e.target.value)} /></label>
        <label>{words.origin}<select className={selectStyle} value={origin} onChange={e => filter("origin", e.target.value)}>
          <option value="">{words.allOrigins}</option>
          {origin && !Object.hasOwn(words.origins, origin) && <option value={origin}>{origin}</option>}
          {Object.entries(words.origins).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
        </select></label>
        <label>{words.section}<select className={selectStyle} value={section} onChange={e => filter("section", e.target.value)}>
          <option value="">{words.allSections}</option>
          {[...sections].map(key => <option key={key} value={key}>{sectionLabel(key)}</option>)}
        </select></label>
        <label className="flex items-center gap-2 py-2"><input type="checkbox" checked={trackedOnly}
          onChange={e => filter("tracked", e.target.checked ? "1" : "")} />{words.trackedOnly}</label>
      </div>
    </InventoryPanel>
    {saveError && <p role="alert">{words.saveError(saveError)}</p>}
    {loadFailed ? <p role="alert">{words.loadError}</p> : !rows ? <p>{t.auth.loading}</p> : !rows.length ? <p>{words.empty}</p> :
      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full text-left text-sm">
          <thead className="border-b bg-muted/30"><tr>
            {[words.label, words.origin, words.section, words.type].map(text => <th key={text} className={cell}>{text}</th>)}
            <th className={cell}>{words.tracking}{canReadPolicy && <Link className="block font-normal underline"
              to="/settings/change-tracking">{t.nav.changeTracking}</Link>}</th>
            {canConfigure && <th className={cell}>{words.allowCharts}</th>}
          </tr></thead>
          <tbody className="divide-y">{rows.map(row => <tr key={row.key}>
            <th scope="row" className={cell}><Link className="underline" state={resultsState(location)} to={{ pathname: "/devices/attributes/" + encodeURIComponent(row.key),
                search: new URLSearchParams({ deviceScope: params.get("deviceScope") ?? "{}" }).toString() }}>{label(row)}</Link>
              {row.origin !== "jamf_inventory" && <small className="block font-normal text-muted-foreground">{row.key}</small>}
              {row.departed && <small className="block">{words.departed}</small>}
            </th>
            <td className={cell}>{attributeText(words.origins, row.origin)}</td>
            <td className={cell}>{sectionLabel(row.section)}</td>
            <td className={cell}>{row.dataType ? attributeText(words.types, row.dataType.toLowerCase(), row.dataType) : words.unknown}</td>
            <td className={cell}>{attributeText(t.changes.levels, row.level)} · {row.tracked ? words.tracked : words.untracked}</td>
            {canConfigure && <td className={cell}>{row.origin === "jamf_extension_attribute" &&
              <input type="checkbox" aria-label={words.chartLabel(row.label, row.key)} checked={row.chartable}
                disabled={saving !== null} onChange={() => void toggle(row)} />}</td>}
          </tr>)}</tbody>
        </table>
      </div>}
  </section>;
}
