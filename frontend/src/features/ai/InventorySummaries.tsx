import { useEffect, useState } from "react";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useLocale } from "@/i18n/LocaleContext";
import type { Translations } from "@/i18n/en";
import {
  summaryProviders,
  loadSummarySettings,
  saveSummarySettings,
  loadSummaryMetrics,
} from "./inventorySummaryApi";
import { ActionResult } from "./ActionResult";
import { BUSY, came, failed as failure, type Result } from "./pressResult";
import type { Provider } from "./api";
import type { SavedByProvider } from "./savedState";
import type { SummaryProvider, SummaryOptions, SummaryMetrics } from "./inventorySummaryApi";

type Copy = Translations["ai"]["inventorySummary"];

interface Connections {
  saved: SavedByProvider | null;
  offered: readonly Provider[];
  openConnection: (provider: SummaryProvider) => void;
  /** Whether the Apple card meets its requirements: a check can pass long after the card was saved. */
  appleMet?: boolean;
}

/** Automatic is on offer once two services qualify, and stays on offer while it is the saved or the picked choice. */
const offersAutomatic = (value: SummaryOptions, savedAutomatic: boolean, saved: SavedByProvider | null) =>
  value.automatic || savedAutomatic || (saved !== null && (value.eligibleServices ?? []).length >= 2);

export function InventorySummaryFields({
  value,
  setValue,
  canWrite,
  busy,
  save,
  copy,
  saved,
  offered,
  openConnection,
  savedAutomatic = false,
}: Connections & {
  value: SummaryOptions;
  setValue: (value: SummaryOptions) => void;
  canWrite: boolean;
  busy: boolean;
  save: () => void;
  copy: Copy;
  /** The choice as the server holds it. It accepts that one back however many services qualify. */
  savedAutomatic?: boolean;
}) {
  const eligible = value.eligibleServices ?? [];
  const offerAutomatic = offersAutomatic(value, savedAutomatic, saved);
  const available = value.automatic || Boolean(saved?.[value.provider]);
  const canConfigure = offered.includes(value.provider);
  return (<>
    {!canWrite && <p className="text-sm text-muted-foreground">{copy.readOnly}</p>}
    <fieldset disabled={!canWrite || busy} className="space-y-3">
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={value.enabled}
          onChange={(e) => setValue({ ...value, enabled: e.target.checked })}
        />
        {copy.enable}
      </label>
      <label className="block">
        {copy.provider}
        <select
          className="ml-3 rounded border bg-background p-2"
          value={value.automatic ? "automatic" : value.provider}
          onChange={(e) => {
            if (e.target.value === "automatic") {
              setValue({ ...value, automatic: true });
              return;
            }
            const provider = summaryProviders.find(candidate => candidate === e.target.value);
            if (provider) setValue({ ...value, provider, automatic: false });
          }}
        >
          {offerAutomatic && <option value="automatic">{copy.automatic}</option>}
          {summaryProviders.filter(p => p === value.provider || offered.includes(p)).map(p => (
            <option key={p} value={p} disabled={!offered.includes(p)}>
              {p === "apple_fm" ? "Apple Foundation Models" : copy.compatible}
            </option>
          ))}
        </select>
      </label>
      {value.automatic && (
        <p role="status" className="text-sm text-muted-foreground">
          {copy.privateOnly}{" "}
          {value.automaticBlockedBy === "ai_disabled" ? copy.aiDisabled :
            value.automaticBlockedBy === "consent_missing" ? copy.consentMissing :
            saved === null || !value.eligibleServices ? copy.checkingConnections :
            eligible.length === 0 ? copy.noEligible :
            eligible.length === 1 ? copy.oneEligible(eligible[0] === "apple_fm" ? "Apple Foundation Models" : copy.compatible) :
            copy.bothEligible}
        </p>
      )}
      {!available && <p className="text-sm text-muted-foreground">
        {saved === null ? copy.checkingConnections : canConfigure ? <>
          {copy.saveEndpointFirst}{" "}
          <a className="underline" href="#ai-endpoint" onClick={() => openConnection(value.provider)}>{copy.configureEndpoint}</a>
        </> : copy.providerNotOffered}
      </p>}
      <label className="block">
        {copy.preference}
        <textarea
          className="mt-1 block w-full rounded border bg-background p-2"
          maxLength={500}
          rows={3}
          value={value.preprompt}
          onChange={(e) => setValue({ ...value, preprompt: e.target.value })}
          placeholder={copy.placeholder}
        />
      </label>
      <p className="text-xs text-muted-foreground">
        {value.preprompt.length}
        {copy.preferenceHelp}
      </p>
      <label className="block">
        {copy.pause}
        <input
          className="ml-3 w-20 rounded border bg-background p-2"
          type="number"
          min={1}
          max={60}
          value={value.intervalSeconds}
          onChange={(e) =>
            setValue({ ...value, intervalSeconds: Number(e.target.value) })
          }
        />
      </label>
    </fieldset>
    {/* Outside the fields, which hold still while the save is out: the pressed button keeps the keyboard's place. */}
    <button
      type="button"
      className={`rounded bg-primary px-4 py-2 text-primary-foreground ${BUSY}`}
      disabled={!canWrite || (value.enabled && !available)}
      aria-disabled={busy || undefined}
      onClick={() => { if (!busy) save(); }}
    >
      {busy ? copy.saving : copy.save}
    </button>
  </>);
}

export function InventorySummarySettings({ onAutomatic, ...connections }: Connections & {
  /** Told whether this card offers Automatic, so the rest of the page names that choice only where it is one (#1248).
   *  Settings that could not be read may hold it, so that counts as offered. */
  onAutomatic?: (offered: boolean) => void;
}) {
  const { t } = useLocale();
  const copy = t.ai.inventorySummary;
  const canWrite = useHasPermission(PERMISSIONS.SYSTEM_WRITE);
  const [value, setValue] = useState<SummaryOptions | null>(null);
  const [savedAutomatic, setSavedAutomatic] = useState(false);
  const [unread, setUnread] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let alive = true;
    loadSummarySettings()
      .then((v) => {
        if (!alive) return;
        // A card or consent change updates eligibility without losing unsubmitted edits.
        setValue(current => current ? {
          ...current, eligibleServices: v.eligibleServices, automaticBlockedBy: v.automaticBlockedBy,
        } : v);
        setSavedAutomatic(Boolean(v.automatic));
        setUnread(false);
      })
      .catch(() => {
        if (alive) {
          setValue(current => current && { ...current, eligibleServices: undefined, automaticBlockedBy: undefined });
          setUnread(true);
        }
      });
    return () => {
      alive = false;
    };
  }, [connections.saved, connections.appleMet]);
  const automatic = value === null ? unread : offersAutomatic(value, savedAutomatic, connections.saved);
  useEffect(() => onAutomatic?.(automatic), [onAutomatic, automatic]);
  const save = () => {
    if (!value) return;
    setBusy(true);
    setResult(null);
    saveSummarySettings(value)
      .then((v) => {
        setValue(v);
        setSavedAutomatic(Boolean(v.automatic));
        setResult(came(copy.saved));
      })
      .catch((e: unknown) => {
        setResult(failure(e instanceof Error ? `${copy.saveError} ${e.message}` : copy.saveError));
      })
      .finally(() => setBusy(false));
  };
  return (
    <section className="space-y-3 rounded-lg border bg-card p-5">
      <h2 id="inventory-summaries" tabIndex={-1} className="scroll-mt-[calc(var(--app-chrome-h,4.25rem)+1.5rem)] outline-none text-lg font-semibold">{copy.title}</h2>
      <p className="text-sm text-muted-foreground">{copy.description}</p>
      <p className="text-sm text-muted-foreground">{copy.disclosure}</p>
      {value && (
        <InventorySummaryFields
          value={value}
          setValue={v => { setValue(v); setResult(null); }}
          {...connections}
          savedAutomatic={savedAutomatic}
          canWrite={canWrite}
          busy={busy}
          save={save}
          copy={copy}
        />
      )}
      <ActionResult result={result} />
      {unread && <p role="alert" className="text-sm">{copy.loadError}</p>}
    </section>
  );
}

export function InventorySummaryMetricsView({
  value,
  failed,
  copy,
  locale,
}: {
  value: SummaryMetrics | null;
  failed: boolean;
  copy: Copy;
  locale: string;
}) {
  const percent = (n: number | null | undefined) =>
    n == null
      ? "—"
      : new Intl.NumberFormat(locale, {
          style: "percent",
          maximumFractionDigits: 1,
        }).format(n);
  const stamp = (date: string | null | undefined) =>
    date ? new Date(date).toLocaleString(locale) : copy.none;
  return (
    <section className="space-y-2 rounded-lg border bg-card p-5">
      <h2 className="text-lg font-semibold">
        {copy.metricsTitle} ·{" "}
        {value?.provider === "automatic"
          ? copy.automatic
          : value?.provider === "apple_fm"
          ? "Apple FM"
          : value?.provider === "openai_compatible"
            ? copy.compatible
            : copy.providerUnavailable}
      </h2>
      {failed ? (
        <p role="status">{copy.unavailable}</p>
      ) : (
        <>
          <p className="text-sm text-muted-foreground">{copy.window}</p>
          <div className="grid gap-3 text-sm sm:grid-cols-4">
            <p>
              {copy.success}
              <strong className="block">{percent(value?.successRate)}</strong>
            </p>
            <p>
              {copy.dropped}
              <strong className="block">{percent(value?.dropRate)}</strong>
            </p>
            <p>
              {copy.overloads}
              <strong className="block">{value?.overloadJobs ?? 0}</strong>
            </p>
            <p>
              {copy.latency}
              <strong className="block">
                {value?.averageLatencyMs == null
                  ? "—"
                  : `${value.averageLatencyMs} ms`}
              </strong>
            </p>
          </div>
          <p className="text-sm">
            {copy.queued}:{" "}
            {(value?.counts.pending ?? 0) + (value?.counts.processing ?? 0)} ·{" "}
            {copy.cached}: {value?.counts.cached ?? 0} · {copy.noUpdates}:{" "}
            {value?.counts.no_updates ?? 0} · {copy.attempts}:{" "}
            {value?.attempts ?? 0}
          </p>
          <p className="text-xs text-muted-foreground">
            {copy.oldest}: {stamp(value?.oldestQueuedAt)} · {copy.asOf}:{" "}
            {stamp(value?.asOf)}
          </p>
          {!!value?.reasons.length && (
            <details>
              <summary>{copy.diagnostics}</summary>
              <ul className="space-y-2 text-sm">
                {value.reasons.map((r) => (
                  <li key={r.reason}>
                    {r.reason}: {r.count} — {r.nextCheck}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

export function InventorySummaryMetrics() {
  const { t, locale } = useLocale();
  const allowed = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const [value, setValue] = useState<SummaryMetrics | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!allowed) return;
    let alive = true;
    const load = () => {
      loadSummaryMetrics()
        .then((v) => {
          if (alive) {
            setValue(v);
            setFailed(false);
          }
        })
        .catch(() => {
          if (alive) setFailed(true);
        });
    };
    load();
    const timer = window.setInterval(load, 15000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [allowed]);
  if (!allowed || (!failed && !value?.enabled)) return null;
  return (
    <InventorySummaryMetricsView
      value={value}
      failed={failed}
      copy={t.ai.inventorySummary}
      locale={locale}
    />
  );
}
