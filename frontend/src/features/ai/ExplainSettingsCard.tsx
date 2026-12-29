import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { apiRequest } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";
import { ActionResult } from "./ActionResult";
import { BUSY, came, failed, type Result } from "./pressResult";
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

export function ExplainSettingsCard({ saved, canWrite, openConnection }: {
  /** Null until the saved cards have been read: a connection cannot be called missing before that. */
  saved: SavedByProvider | null; canWrite: boolean; openConnection: (provider: Provider) => void;
}) {
  const { t } = useLocale();
  const copy = t.ai.explainSettings;
  const [value, setValue] = useState<Settings | null>(null);
  const [unread, setUnread] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<unknown>(path, { signal: controller.signal }).then(
      (settings) => {
        if (controller.signal.aborted) return;
        if (isSettings(settings)) setValue(settings);
        else setUnread(true);
      },
      () => { if (!controller.signal.aborted) setUnread(true); }
    );
    return () => controller.abort();
  }, []);

  function edit(next: Settings) {
    setValue(next);
    setResult(null);
  }

  async function save() {
    if (!value || saving) return;
    const { enabled, provider, sources } = value;
    setSaving(true);
    setResult(null);
    try {
      const options = await apiRequest<unknown>(path, { method: "PUT", json: { enabled, provider, sources } });
      if (!isOptions(options)) {
        setResult(failed(copy.saveError));
        return;
      }
      setValue({ ...value, ...options });
      setResult(came(copy.saved));
    } catch {
      setResult(failed(copy.saveError));
    } finally {
      setSaving(false);
    }
  }

  const connection = value?.provider ? saved?.[value.provider] : undefined;
  const fields = value ? [...new Set(value.sources.flatMap((source) => value.disclosure[source]))].sort() : [];
  return (
    <section className="space-y-3 rounded-lg border bg-card p-5">
      <h2 id="explain-this" tabIndex={-1} className="scroll-mt-[calc(var(--app-chrome-h,4.25rem)+1.5rem)] outline-none text-lg font-semibold">{copy.title}</h2>
      {value && (<>
        {!canWrite && <p className="text-sm text-muted-foreground">{copy.readOnly}</p>}
        <fieldset disabled={!canWrite || saving} className="space-y-3">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={value.enabled} onChange={(e) => edit({ ...value, enabled: e.target.checked })} />
            {copy.enable}
          </label>
          <label className="block">{copy.provider}
            <select className="ml-3 rounded border bg-background p-2" value={value.provider ?? ""}
              onChange={(e) => edit({ ...value, provider: (e.target.value || null) as Provider | null })}>
              <option value="">{copy.choose}</option>
              {value.provider && !connection && <option value={value.provider} disabled>{saved ? copy.missing : t.ai.providerLabels[value.provider]}</option>}
              {Object.values(saved ?? {}).map((config) => <option key={config.provider} value={config.provider}>
                {config.serviceLabel || t.ai.providerLabels[config.provider]} · {config.ollamaPolicy ? copy.loaded : config.model}
              </option>)}
            </select>
          </label>
          {!saved && <p className="text-sm text-muted-foreground">{t.ai.inventorySummary.checkingConnections}</p>}
          {connection && <div className="space-y-1 text-sm">
            <p className="break-all">{copy.destination}: {connection.baseUrl}</p>
            <p>{connection.ollamaPolicy ? copy.loaded : `${copy.pinned}: ${connection.model}`}</p>
            {!!connection.ollamaPolicy?.preferences.length && <p>{copy.preferences}: {connection.ollamaPolicy.preferences.join(", ")}</p>}
            {connection.ollamaPolicy?.fallback && <p>{copy.fallback}: {connection.ollamaPolicy.fallback}</p>}
            <p>{copy.windowCheck}</p>
            {!connection.ollamaPolicy && connection.verifiedWindow && <p>{copy.savedWindow}: {connection.verifiedWindow.tokens}</p>}
            <a className="underline" href="#ai-endpoint" onClick={() => openConnection(connection.provider)}>{copy.connectionHelp}</a>
          </div>}
          <fieldset className="space-y-1"><legend>{copy.sources}</legend>
            {sources.map((source) => <label key={source} className="flex items-center gap-2">
              <input type="checkbox" checked={value.sources.includes(source)} onChange={(e) => edit({
                ...value, sources: e.target.checked ? [...value.sources, source] : value.sources.filter((s) => s !== source)
              })} />{copy[source]}
            </label>)}
          </fieldset>
          <div className="text-sm">
            <p className="text-muted-foreground">{copy.disclosureHelp}</p>
            {fields.length ? <details className="mt-2">
              <summary className="cursor-pointer">{copy.fields} ({fields.length})</summary>
              <ul className="mt-1 list-inside list-disc">{fields.map((field) => <li key={field}><code>{field}</code></li>)}</ul>
            </details> : <p>{copy.empty}</p>}
          </div>
        </fieldset>
        <Button type="button" className={BUSY} aria-disabled={saving || undefined}
          disabled={!canWrite || ((value.enabled || !!value.provider) && !connection)} onClick={() => void save()}>{saving ? t.ai.saving : copy.save}</Button>
        <ActionResult result={result} />
      </>)}
      {unread && <p role="alert" className="text-sm">{copy.loadError}</p>}
    </section>
  );
}
