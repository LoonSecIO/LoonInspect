import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { apiRequest } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";
import type { Provider } from "./api";
import { PROVIDER_ORDER, type SavedByProvider } from "./savedState";

const path = "/explain/settings";
const sources = ["inventory", "change_log", "definitions"] as const;
type Source = typeof sources[number];
type Options = { enabled: boolean; provider: Provider | null; sources: Source[] };
type Settings = Options & { disclosure: Record<Source, string[]> };

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isOptions(value: unknown): value is Options {
  if (!isRecord(value)) return false;
  return typeof value.enabled === "boolean" &&
    (value.provider === null || PROVIDER_ORDER.some(provider => provider === value.provider)) &&
    Array.isArray(value.sources) &&
    value.sources.every(selected => sources.some(source => source === selected));
}

function isSettings(value: unknown): value is Settings {
  if (!isOptions(value) || !("disclosure" in value)) return false;
  const disclosure = value.disclosure;
  if (!isRecord(disclosure)) return false;
  return sources.every(source => {
    const names = disclosure[source];
    return Array.isArray(names) && names.every(name => typeof name === "string");
  });
}

export function ExplainSettingsCard({ saved, canWrite }: { saved: SavedByProvider; canWrite: boolean }) {
  const { t } = useLocale();
  const copy = t.ai.explainSettings;
  const [value, setValue] = useState<Settings | null>(null);
  const [notice, setNotice] = useState<"saved" | "loadError" | "saveError" | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<unknown>(path, { signal: controller.signal }).then(
      (settings) => {
        if (controller.signal.aborted) return;
        if (isSettings(settings)) setValue(settings);
        else setNotice("loadError");
      },
      () => { if (!controller.signal.aborted) setNotice("loadError"); }
    );
    return () => controller.abort();
  }, []);

  function edit(next: Settings) {
    setValue(next);
    setNotice(null);
  }

  async function save() {
    if (!value) return;
    const { enabled, provider, sources } = value;
    setSaving(true);
    setNotice(null);
    try {
      const options = await apiRequest<unknown>(path, { method: "PUT", json: { enabled, provider, sources } });
      if (!isOptions(options)) {
        setNotice("saveError");
        return;
      }
      setValue({ ...value, ...options });
      setNotice("saved");
    } catch {
      setNotice("saveError");
    } finally {
      setSaving(false);
    }
  }

  const connection = value?.provider ? saved[value.provider] : undefined;
  const fields = value ? [...new Set(value.sources.flatMap((source) => value.disclosure[source]))].sort() : [];
  return (
    <section className="space-y-3 rounded-lg border bg-card p-5">
      <h2 className="text-lg font-semibold">{copy.title}</h2>
      {value && (
        <fieldset disabled={!canWrite || saving} className="space-y-3">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={value.enabled} onChange={(e) => edit({ ...value, enabled: e.target.checked })} />
            {copy.enable}
          </label>
          <label className="block">{copy.provider}
            <select className="ml-3 rounded border bg-background p-2" value={value.provider ?? ""}
              onChange={(e) => edit({ ...value, provider: (e.target.value || null) as Provider | null })}>
              <option value="">{copy.choose}</option>
              {value.provider && !connection && <option value={value.provider} disabled>{copy.missing}</option>}
              {Object.values(saved).map((config) => <option key={config.provider} value={config.provider}>
                {config.serviceLabel || t.ai.providerLabels[config.provider]} · {config.model}
              </option>)}
            </select>
          </label>
          <fieldset className="space-y-1"><legend>{copy.sources}</legend>
            {sources.map((source) => <label key={source} className="flex items-center gap-2">
              <input type="checkbox" checked={value.sources.includes(source)} onChange={(e) => edit({
                ...value, sources: e.target.checked ? [...value.sources, source] : value.sources.filter((s) => s !== source)
              })} />{copy[source]}
            </label>)}
          </fieldset>
          <div className="text-sm">
            <p>{copy.destination}: {connection ? `${connection.baseUrl} · ${connection.model}` : copy.choose}</p>
            <p>{copy.fields}</p>
            {fields.length ? <ul className="list-inside list-disc">{fields.map((field) => <li key={field}>{field}</li>)}</ul> : <p>{copy.empty}</p>}
          </div>
          <Button type="button" disabled={(value.enabled || !!value.provider) && !connection} onClick={() => void save()}>{copy.save}</Button>
        </fieldset>
      )}
      {notice && <p role="status" className="text-sm">{copy[notice]}</p>}
    </section>
  );
}
