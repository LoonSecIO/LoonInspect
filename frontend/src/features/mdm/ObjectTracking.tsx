import { useId, useState, type FormEvent } from "react";
import { ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";
import { TrackingRead } from "./TrackingRead";
import { TrackedObjects } from "./TrackedObjects";
import {
  enabled, objectKinds, optionValues, saveTracking, trackingPath,
  type ObjectKind, type TrackingSettings
} from "./tracking";

export function ObjectTracking({ connectionId }: { connectionId: number }) {
  const { t: { tracking: w } } = useLocale();
  const [open, setOpen] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const panelId = useId();
  return (
    <section className="rounded-md border text-sm">
      <button type="button" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}
        className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 rounded-md p-3 text-left hover:bg-muted/50">
        {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
        <span className="font-semibold">{w.title}</span>{" "}
        <span className="text-xs text-muted-foreground">{w.subtitle}</span>
      </button>
      <div id={panelId} hidden={!open} className="border-t p-4">
        {open && (
          <TrackingRead<TrackingSettings> key={refresh} path={trackingPath(connectionId)} error={w.loadError}>
            {initial => <TrackingPanel initial={initial} connectionId={connectionId} refresh={() => setRefresh(refresh + 1)} />}
          </TrackingRead>
        )}
      </div>
    </section>
  );
}

interface TrackingPanelProps {
  initial: TrackingSettings;
  connectionId: number;
  refresh: () => void;
}

function TrackingPanel({ initial, connectionId, refresh }: TrackingPanelProps) {
  const { t: { tracking: w } } = useLocale();
  const [settings, setSettings] = useState(initial);
  const [draft, setDraft] = useState(() => optionValues(initial));
  const [secret, setSecret] = useState("");
  const [clear, setClear] = useState(false);
  const [status, setStatus] = useState<"idle" | "saving" | "saved" | "error" | "conflict">("idle");
  const busy = status === "saving";
  const dirty = clear || !!secret || (Object.keys(draft) as (keyof typeof draft)[]).some(key => draft[key] !== settings[key]);
  const needsSecret = !settings.hasSecret || draft.clientId !== settings.clientId ||
    draft.environmentId !== settings.environmentId || draft.region !== settings.region;

  function reset(saved: TrackingSettings) {
    setDraft(optionValues(saved));
    setSecret("");
    setClear(false);
    setStatus("idle");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!dirty || busy) return;
    setStatus("saving");
    try {
      const saved = await saveTracking(connectionId, draft, secret, clear);
      setSettings(saved);
      reset(saved);
      setStatus("saved");
    } catch (error) {
      setStatus(error instanceof ApiError && error.status === 409 ? "conflict" : "error");
    }
  }

  return (
    <div className="space-y-4">
      <p className="text-muted-foreground">{w.schedule}</p>
      <form onSubmit={submit} onChange={() => setStatus("idle")} className="space-y-3">
        <fieldset disabled={busy} className="grid min-w-0 gap-3 lg:grid-cols-2">
          <div className="space-y-3 rounded-md border p-3">
            <h4 className="font-semibold">Jamf Pro</h4>
            {(["profileScope", "profileTypes", "scripts"] as const).map(key => (
              <label key={key} className="flex items-start gap-2">
                <input type="checkbox" className="mt-1" checked={draft[key]} aria-label={w[key]}
                  onChange={e => setDraft({ ...draft, [key]: e.target.checked })} />
                <span>
                  <span className="font-medium">{w[key]}</span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">{w[`${key}Help`]}</span>
                </span>
              </label>
            ))}
          </div>
          <div className="min-w-0 space-y-3 rounded-md border p-3">
            <h4 className="font-semibold">Jamf Platform</h4>
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-1" checked={draft.blueprints} disabled={clear} aria-label={w.blueprints}
                onChange={e => {
                  const blueprints = e.target.checked;
                  setDraft(blueprints ? { ...draft, blueprints } : {
                    ...draft, blueprints, region: settings.region, environmentId: settings.environmentId, clientId: settings.clientId
                  });
                  setSecret("");
                }} />
              <span>
                <span className="font-medium">{w.blueprints}</span>
                <span className="mt-0.5 block text-xs text-muted-foreground">{w.platformHelp}</span>
              </span>
            </label>
            {draft.blueprints && (
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="grid gap-1">{w.region}
                  <select required className="h-10 rounded-md border border-input bg-background px-2" value={draft.region ?? ""}
                    onChange={e => setDraft({ ...draft, region: e.target.value || null })}>
                    <option value="">{w.chooseRegion}</option>
                    {["us", "eu", "apac"].map(region => <option key={region} value={region}>{region.toUpperCase()}</option>)}
                  </select>
                </label>
                <label className="grid min-w-0 gap-1 sm:col-span-2">{w.environment}
                  <Input required value={draft.environmentId ?? ""} autoComplete="off" spellCheck={false} title={w.uuidHint}
                    pattern="[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
                    onChange={e => setDraft({ ...draft, environmentId: e.target.value })} />
                </label>
                <label className="grid min-w-0 gap-1">{w.client}
                  <Input required maxLength={255} pattern="[!-~]+" value={draft.clientId ?? ""} autoComplete="off" spellCheck={false}
                    onChange={e => setDraft({ ...draft, clientId: e.target.value })} />
                </label>
                <label className="grid min-w-0 gap-1 sm:col-span-2">{w.secret}
                  <Input required={needsSecret} maxLength={4096} autoComplete="new-password" type="password" value={secret}
                    onChange={e => setSecret(e.target.value)} />
                </label>
                <p className="text-xs text-muted-foreground sm:col-span-3">{needsSecret ? w.replaceSecret : w.retained}</p>
              </div>
            )}
            {!draft.blueprints && settings.hasSecret && (
              <>
                <p className="text-xs text-muted-foreground">{w.retainedSettings}</p>
                <label className="flex items-center gap-2 text-xs">
                  <input type="checkbox" checked={clear} onChange={e => setClear(e.target.checked)} />
                  {w.remove}
                </label>
              </>
            )}
          </div>
        </fieldset>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={!dirty || busy}>{busy ? w.saving : w.save}</Button>
          {dirty && <Button size="sm" variant="outline" disabled={busy} onClick={() => reset(settings)}>{w.reset}</Button>}
          {status === "saved" && <p role="status" className="text-xs text-muted-foreground">{w.saved}</p>}
          {(status === "error" || status === "conflict") && (
            <p role="alert" className="text-destructive">{status === "conflict" ? w.conflict : w.saveError}</p>
          )}
        </div>
      </form>
      <CoveragePanel key={JSON.stringify(optionValues(settings))} connectionId={connectionId} settings={settings} refresh={refresh} locked={dirty || busy} />
    </div>
  );
}

function CoveragePanel({ connectionId, settings, refresh, locked }: {
  connectionId: number; settings: TrackingSettings; refresh: () => void; locked: boolean;
}) {
  const { locale, t: { tracking: w } } = useLocale();
  const [selected, select] = useState<ObjectKind | null>(null);
  const kinds = objectKinds.filter(kind => enabled(kind, settings) || settings.coverage[kind]);
  const coverage = selected && settings.coverage[selected];

  return (
    <section className="space-y-2 border-t pt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-semibold">{w.coverage}</h4>
        <Button size="sm" variant="outline" disabled={locked} onClick={refresh}>
          <RefreshCw className="mr-1 size-3" />{w.refresh}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">{kinds.length ? w.coverageHelp : w.noTracking}</p>
      <div className="divide-y">
        {kinds.map(kind => {
          const result = settings.coverage[kind];
          return (
            <button key={kind} type="button" className="grid w-full items-baseline gap-1 p-2 text-left enabled:hover:bg-muted/50 aria-pressed:bg-muted sm:grid-cols-4"
              aria-pressed={selected === kind} disabled={!result} onClick={() => select(selected === kind ? null : kind)}>
              <span className="flex items-center gap-1 font-medium">
                {result && (selected === kind ? <ChevronDown size={14} /> : <ChevronRight size={14} />)}
                {w.kinds[kind]}{!enabled(kind, settings) && ` · ${w.disabled}`}
              </span>{" "}
              {!result ? <span className="text-xs text-muted-foreground sm:col-span-3">{w.pending}</span> : <>
                <span className={result.state === "complete" ? "text-xs" : "text-xs font-medium text-destructive"}>
                  {w.status[result.state] ?? w.unknown}
                </span>{" "}
                <span className="text-xs">{w.counts(result.observed, result.discovered)}</span>{" "}
                <span className="text-xs text-muted-foreground">{new Date(result.checkedAt).toLocaleString(locale)}</span>{" "}
                {result.reason && <span className="break-words text-xs text-muted-foreground sm:col-span-4">{result.reason}</span>}
              </>}
            </button>
          );
        })}
      </div>
      {selected && coverage && (
        <TrackedObjects key={`${selected}-${coverage.checkedAt}`} connectionId={connectionId} kind={selected} coverage={coverage} />
      )}
    </section>
  );
}
