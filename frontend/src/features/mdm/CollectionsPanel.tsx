import { Fragment, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Loader2, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/config/api";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import {
  createCollection,
  deleteCollection,
  listCollections,
  listJamfSections,
  runCollection,
  updateCollection
} from "@/features/mdm/api";
import type {
  Collection,
  CollectionFrequency,
  CollectionInput,
  CollectionKind,
  MdmConnection,
  SectionInfo
} from "@/features/mdm/types";
import { DailyCoverage } from "./DailyCoverage";
import { WebhookSetupPanel } from "@/features/mdm/WebhookSetupPanel";
import { useLocale } from "@/i18n/LocaleContext";

interface CollectionsPanelProps {
  connection: MdmConnection;
  /** The webhook setup panel saves onto the connection (receiving, the secret); the
   *  page's copy of the row has to follow, or its next render reads the old state. */
  onConnectionChanged: (connection: MdmConnection) => void;
}

type FormMode = "closed" | "create" | number;

const inputClasses =
  "w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

const selectorPresets: Record<string, string> = {
  all: "",
  managed: "general.remoteManagement.managed==true",
  unmanaged: "general.remoteManagement.managed==false"
};

function pad(value: number | null): string {
  return String(value ?? 0).padStart(2, "0");
}

function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function CollectionsPanel({ connection, onConnectionChanged }: CollectionsPanelProps) {
  const { t, locale } = useLocale();
  const tc = t.collections;
  const canWrite = useHasPermission(PERMISSIONS.CONNECTION_WRITE);
  const canRun = useHasPermission(PERMISSIONS.DEVICE_SYNC);
  // An Addigy connection has one sweep of a fixed scope (#1228): nothing to add, and only a schedule to edit.
  const scheduleOnly = connection.provider === "addigy";

  const [rows, setRows] = useState<Collection[]>([]);
  const [loading, setLoading] = useState(true);
  const [formMode, setFormMode] = useState<FormMode>("closed");
  // A save on its way: Edit waits for the answer, which is about the form that sent it.
  const [saving, setSaving] = useState(false);
  // The webhook row whose setup panel is open (#406) — under its row, like the run panel.
  const [setupOpenId, setSetupOpenId] = useState<number | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState(false);
  // A second row's action can finish before the first row's toggle.
  const [busy, setBusy] = useState<number[]>([]);
  const [queuedId, setQueuedId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  // The list could not be read (#1337). Not kept in `error`, which the panel's next action
  // clears: only a read that succeeds takes this back, the poll's below included. A flag and
  // not its sentence, so a language switch redraws the words and nothing has to be re-read.
  const [loadFailed, setLoadFailed] = useState(false);
  const rowLocked = (id: number) => saving || loading || loadFailed || busy.includes(id);
  // Run now that joined a run already in flight (#582). Not an error, and not styled as
  // one: nothing went wrong, and nothing was queued behind the run it names.
  // An answer to one click, cleared by the next action the panel takes — the same life
  // `error` has. Deliberately not kept true by polling the job it names: `useRunLog` is
  // the only run poller in the app (#31, #104) and a second one costs more than the
  // staleness, so the sentence points at Recent runs for the live view instead.
  const [notice, setNotice] = useState<string | null>(null);

  // A late poll from before a save must never put the old rows back (#1354).
  const latestRead = useRef(0);
  const reading = useRef(false);
  const load = useCallback(
    (poll = false) => {
      if (poll && reading.current) return Promise.resolve();
      reading.current = true;
      const request = ++latestRead.current;
      return listCollections(connection.id)
        .then((collections) => {
          if (request !== latestRead.current) return;
          setRows(collections);
          setLoadFailed(false);
        })
        .catch(() => {
          if (!poll && request === latestRead.current) setLoadFailed(true);
        })
        .finally(() => {
          if (request !== latestRead.current) return;
          reading.current = false;
          setLoading(false);
        });
    },
    [connection.id]
  );

  const refresh = useCallback(() => {
    setLoading(true);
    return load();
  }, [load]);

  useEffect(() => {
    void load();
  }, [load]);

  // A queued run finishes in the background; its outcome lands on the row's lastRun
  // fields, so keep asking for a while after queueing rather than forever.
  useEffect(() => {
    if (queuedId === null) return;
    let ticks = 0;
    const handle = setInterval(() => {
      ticks += 1;
      void load(true);
      if (ticks >= 20) setQueuedId(null);
    }, 3000);
    return () => clearInterval(handle);
  }, [queuedId, load]);

  async function handleRun(id: number) {
    setBusy(current => [...current, id]);
    setError(null);
    setNotice(null);
    try {
      const triggered = await runCollection(id);
      // A run of this class already holds the connection: this click joined it instead of
      // starting a second pull against the same Jamf server, and queued nothing behind
      // it. Say so, with the job to watch — the row's lastRun fields are not going to
      // change on account of this click.
      if (triggered.started) setQueuedId(id);
      else setNotice(tc.runAlreadyRunning(triggered.jobId));
    } catch (caught) {
      setError(caught instanceof ApiError && caught.detail ? caught.detail : tc.runError);
    } finally {
      setBusy(current => current.filter(item => item !== id));
    }
  }

  async function handleToggle(row: Collection) {
    setBusy(current => [...current, row.id]);
    setError(null);
    setNotice(null);
    try {
      await updateCollection(row.id, { enabled: !row.enabled });
      await refresh();
    } catch (caught) {
      setError(caught instanceof ApiError && caught.detail ? caught.detail : tc.form.error);
    } finally {
      setBusy(current => current.filter(item => item !== row.id));
    }
  }

  async function handleDelete(id: number) {
    setDeleting(true);
    setBusy(current => [...current, id]);
    setError(null);
    setNotice(null);
    try {
      await deleteCollection(id);
      setFormMode((current) => current === id ? "closed" : current);
      setPendingDeleteId(null);
      await refresh();
    } catch (caught) {
      // refresh() reports its own failures, so this catch is the delete call's.
      setError(caught instanceof ApiError && caught.detail ? caught.detail : tc.errorDeleting);
    } finally {
      setDeleting(false);
      setBusy(current => current.filter(item => item !== id));
    }
  }

  function describeWhat(row: Collection): string {
    if (row.kind === "catalog") return tc.catalogWhat;
    const parts: string[] = [];
    parts.push(row.sections.length >= 14 ? tc.allSections : tc.sectionsCount(row.sections.length));
    if ((row.kind === "device_sweep" || row.kind === "recent_activity")) parts.push(row.selector ? `${tc.selectorLabel}: ${row.selector}` : tc.noSelector);
    if (row.quarantinedExtensionAttributes.length > 0)
      parts.push(tc.quarantineCount(row.quarantinedExtensionAttributes.length));
    // A disabled webhook collection does not stop webhooks: with no enabled one, each
    // webhook fetches every section (`webhook_scope` in backend/app/mdm/service.py).
    if (row.kind === "webhook") parts.push(row.enabled ? tc.webhookWhat : tc.webhookOffWhat);
    return parts.join(" · ");
  }

  function describeWhen(row: Collection): string {
    if (!row.frequency) return tc.eventDriven;
    const zone = row.timezone ?? "UTC";
    const time = `${pad(row.atHour)}:${pad(row.atMinute)}`;
    switch (row.frequency) {
      case "quarter_hourly": return tc.frequency.quarter_hourly;
      case "hourly":
        return tc.scheduleHourly(pad(row.atMinute));
      case "daily":
        return tc.scheduleDaily(time, zone);
      case "weekly":
        return tc.scheduleWeekly(tc.weekdays[row.weekday ?? 0] ?? "", time, zone);
      case "every_n_days":
        return tc.scheduleEveryN(row.intervalN ?? 2, time, zone);
      default:
        return row.frequency;
    }
  }

  function describeLastRun(row: Collection): string {
    if (!row.lastRunAt) return tc.never;
    const status =
      row.lastRunStatus === "ok" ? tc.runOk : row.lastRunStatus === "skipped" ? tc.runSkipped : tc.runFailed;
    const summary = row.lastRunSummary ?? {};
    const devices = typeof summary.deviceCount === "number" ? summary.deviceCount : 0;
    const groups = typeof summary.groupCount === "number" ? summary.groupCount : 0;
    const counts = row.lastRunStatus === "ok" ? ` · ${tc.runSummary(devices, groups)}` : "";
    return `${new Date(row.lastRunAt).toLocaleString(locale)} · ${status}${counts}`;
  }

  const editing = typeof formMode === "number" ? rows.find((r) => r.id === formMode) : undefined;

  return (
    <div className="space-y-3 rounded-lg border bg-card p-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold">
            {tc.heading} · {connection.name}
          </h3>
          <p className="text-sm text-muted-foreground">{scheduleOnly ? tc.addigyIntro : tc.intro}</p>
        </div>
        {canWrite && !scheduleOnly && formMode === "closed" && (
          <Button size="sm" onClick={() => setFormMode("create")}>
            {tc.add}
          </Button>
        )}
      </div>

      {error && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}

      {notice && (
        <p role="status" className="rounded-md border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
          {notice}
        </p>
      )}

      {formMode !== "closed" && (
        <CollectionForm
          // A form reads its row once, when it opens, so each row gets a form of its own (#1348).
          key={formMode}
          connectionId={connection.id}
          scheduleOnly={scheduleOnly}
          collection={editing}
          deleting={deleting && pendingDeleteId === formMode}
          onSaving={setSaving}
          onSaved={() => {
            setFormMode("closed");
            refresh();
          }}
          onCancel={() => setFormMode("closed")}
        />
      )}

      {loadFailed && (
        <div className="space-y-2">
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {rows.length > 0 ? tc.errorRefreshing : tc.errorLoading}
          </p>
          <Button variant="outline" size="sm" disabled={loading} onClick={refresh}>{tc.retry}</Button>
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="border-b text-left text-muted-foreground">
            <tr>
              <th className="px-3 py-2 font-medium">{tc.colName}</th>
              <th className="px-3 py-2 font-medium">{tc.colKind}</th>
              <th className="px-3 py-2 font-medium">{tc.colWhat}</th>
              <th className="px-3 py-2 font-medium">{tc.colWhen}</th>
              <th className="px-3 py-2 font-medium">{tc.colLastRun}</th>
              <th className="px-3 py-2 font-medium">{tc.colNextDue}</th>
              <th className="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td className="px-3 py-3 text-muted-foreground" colSpan={7}>
                  {tc.loading}
                </td>
              </tr>
            )}
            {!loading && !loadFailed && rows.length === 0 && (
              <tr>
                <td className="px-3 py-3 text-muted-foreground" colSpan={7}>
                  {tc.empty}
                </td>
              </tr>
            )}
            {rows.map((row) => (
              <Fragment key={row.id}>
                <tr className={row.enabled ? "border-b last:border-0" : "border-b text-muted-foreground last:border-0"}>
                  <td className="px-3 py-2">
                    {row.name}
                    {!row.enabled && <span className="ml-2 text-xs">({tc.disabled})</span>}
                  </td>
                  <td className="px-3 py-2">{tc.kinds[row.kind] ?? row.kind}</td>
                  <td className="px-3 py-2 text-xs">{describeWhat(row)}</td>
                  <td className="px-3 py-2 text-xs">{describeWhen(row)}</td>
                  <td className="px-3 py-2 text-xs">{describeLastRun(row)}
                    {/* What the recent-activity runs between two daily sweeps missed: a Jamf collection's question. */}
                    {!scheduleOnly && row.kind === "device_sweep" && row.frequency === "daily" && typeof row.lastRunSummary?.jobId === "string" &&
                      <DailyCoverage jobId={row.lastRunSummary.jobId}/>}
                  </td>
                  <td className="px-3 py-2 text-xs">
                    {row.nextDueAt ? new Date(row.nextDueAt).toLocaleString(locale) : "—"}
                  </td>
                  <td className="px-3 py-2">
                    {pendingDeleteId === row.id ? (
                      <div className="flex items-center justify-end gap-2">
                        <span className="text-xs text-muted-foreground">{tc.deleteConfirm(row.name)}</span>
                        <Button variant="destructive" size="sm" disabled={deleting || rowLocked(row.id)} onClick={() => handleDelete(row.id)}>
                          {t.settings.confirm}
                        </Button>
                        <Button variant="outline" size="sm" disabled={deleting} onClick={() => setPendingDeleteId(null)}>
                          {t.settings.cancel}
                        </Button>
                      </div>
                    ) : (
                      <div className="flex justify-end gap-2">
                        {canRun && row.kind !== "webhook" && (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busy.includes(row.id) || !row.enabled || !connection.isActive || Boolean(connection.unavailableReason)}
                            onClick={() => handleRun(row.id)}
                          >
                            {queuedId === row.id ? (
                              <Loader2 className="mr-1 h-3 w-3 animate-spin" />
                            ) : (
                              <RefreshCw className="mr-1 h-3 w-3" />
                            )}
                            {queuedId === row.id ? tc.runQueued : tc.runNow}
                          </Button>
                        )}
                        {row.kind === "webhook" && (
                          <Button
                            variant={setupOpenId === row.id ? "secondary" : "outline"}
                            size="sm"
                            onClick={() => setSetupOpenId((current) => (current === row.id ? null : row.id))}
                          >
                            {setupOpenId === row.id ? tc.closeSetUp : tc.setUp}
                          </Button>
                        )}
                        {canWrite && (
                          <>
                            {/* Not offered to switch a webhook collection off: that does not
                                stop webhooks, it widens what each one fetches (#406). The
                                receive switch under Set up is the off switch. A row already
                                off can still be switched back on. */}
                            {(row.kind !== "webhook" || !row.enabled) && (
                              <Button variant="outline" size="sm" disabled={rowLocked(row.id) || formMode === row.id} onClick={() => handleToggle(row)}>
                                {row.enabled ? tc.disable : tc.enable}
                              </Button>
                            )}
                            <Button variant="outline" size="sm" disabled={rowLocked(row.id)} onClick={() => setFormMode(row.id)}>
                              {tc.edit}
                            </Button>
                            <Button variant="destructive" size="sm" disabled={deleting || rowLocked(row.id)} onClick={() => setPendingDeleteId(row.id)}>
                              {tc.delete}
                            </Button>
                          </>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
                {row.kind === "webhook" && setupOpenId === row.id && (
                  <tr className="border-b last:border-0">
                    <td className="px-3 pb-3" colSpan={7}>
                      <WebhookSetupPanel
                        connection={connection}
                        canWrite={canWrite}
                        onConnectionChanged={onConnectionChanged}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

interface CollectionFormProps {
  connectionId: number;
  /** Only the name, the switch and the schedule can be changed. */
  scheduleOnly: boolean;
  collection?: Collection;
  deleting: boolean;
  onSaved: () => void;
  onCancel: () => void;
  /** Told when a save is sent and when it is answered: until then no other form may take this one's place. */
  onSaving: (saving: boolean) => void;
}

function CollectionForm({ connectionId, scheduleOnly, collection: current, deleting, onSaved, onCancel, onSaving }: CollectionFormProps) {
  const { t } = useLocale();
  const tf = t.collections.form;
  const tc = t.collections;

  const [opened] = useState(current);
  const [notFound, setNotFound] = useState(false);
  const collection = current ?? opened;
  const deleted = notFound || Boolean(opened && !current);
  const [sectionRead, setSectionRead] = useState<SectionInfo[] | "loading" | "failed">("loading");
  const sectionsAvailable = Array.isArray(sectionRead) ? sectionRead : [];
  const [name, setName] = useState(collection?.name ?? "");
  const [kind, setKind] = useState<CollectionKind>(collection?.kind ?? "device_sweep");
  const [enabled, setEnabled] = useState(collection?.enabled ?? true);
  const [sections, setSections] = useState<string[]>(collection?.sections ?? []);
  const [selector, setSelector] = useState(collection?.selector ?? "");
  const [pageSize, setPageSize] = useState<string>(collection?.pageSize != null ? String(collection.pageSize) : "");
  const [quarantine, setQuarantine] = useState((collection?.quarantinedExtensionAttributes ?? []).join(", "));
  const [frequency, setFrequency] = useState<CollectionFrequency>(
    collection?.frequency ?? (collection?.kind === "catalog" ? "hourly" : "daily")
  );
  // One saved without an hour runs at midnight. 1 is what a new schedule starts from, and an hourly one has none.
  const [atHour, setAtHour] = useState<number>(collection?.atHour ?? (collection && collection.frequency !== "hourly" ? 0 : 1));
  const [atMinute, setAtMinute] = useState<number>(collection?.atMinute ?? 0);
  const [weekday, setWeekday] = useState<number>(collection?.weekday ?? 0);
  const [intervalN, setIntervalN] = useState<number>(collection?.intervalN ?? 2);
  const [timezone, setTimezone] = useState(collection?.timezone ?? browserTimezone());
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (scheduleOnly) return;
    let cancelled = false;
    listJamfSections()
      .then((available) => {
        if (cancelled) return;
        setSectionRead(available);
        // A new device sweep or webhook starts with everything selected.
        if (!opened) setSections(available.map((s) => s.name));
      })
      .catch(() => {
        if (!cancelled) setSectionRead("failed");
      });
    return () => { cancelled = true; };
  }, [opened, scheduleOnly]);

  const scheduled = kind !== "webhook";
  const usesSections = kind !== "catalog" && !scheduleOnly;
  const saveBlocked = deleted || deleting || submitting || (usesSections && sectionsAvailable.length === 0);
  const usesFilter = (kind === "device_sweep" || kind === "recent_activity") && !scheduleOnly;

  // Extension attributes are reported inside the section an admin displays them under,
  // so asking for them reads the five carriers too. The server closes the set on save
  // (#197); the editor shows the same closure up front, so what is ticked is what is fetched.
  const carriers = sectionsAvailable.filter((s) => s.carriesExtensionAttributes).map((s) => s.name);
  const eaSelected = sections.includes("extension_attributes");
  const effectiveSections = eaSelected ? [...sections, ...carriers.filter((c) => !sections.includes(c))] : sections;

  function toggleSection(sectionName: string) {
    setSections((current) =>
      current.includes(sectionName) ? current.filter((s) => s !== sectionName) : [...current, sectionName]
    );
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (saveBlocked) return;
    setSubmitting(true);
    onSaving(true);
    setError(null);
    const input: CollectionInput = {
      name,
      kind,
      enabled,
      sections: scheduleOnly ? undefined : usesSections ? effectiveSections : [],
      selector: usesFilter && selector.trim() ? selector.trim() : null,
      pageSize: usesFilter && pageSize.trim() ? Number(pageSize) : null,
      quarantinedExtensionAttributes: quarantine
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      frequency: scheduled ? frequency : null,
      intervalN: scheduled && frequency === "every_n_days" ? intervalN : null,
      atHour: scheduled && frequency !== "hourly" ? atHour : null,
      atMinute: scheduled ? atMinute : null,
      weekday: scheduled && frequency === "weekly" ? weekday : null,
      timezone: scheduled ? timezone : null
    };
    try {
      if (collection) await updateCollection(collection.id, input);
      else await createCollection(connectionId, input);
      onSaved();
    } catch (caught) {
      if (collection && caught instanceof ApiError && caught.status === 404) setNotFound(true);
      else setError(caught instanceof ApiError && caught.detail ? caught.detail : tf.error);
    } finally {
      setSubmitting(false);
      onSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4 rounded-md border bg-background p-4">
      <h4 className="font-medium">{collection ? tf.editTitle : tf.createTitle}</h4>
      {deleted && collection && <p role="alert" className="text-sm text-destructive">{tc.collectionDeleted(collection.name)}</p>}

      <div className="grid gap-4 md:grid-cols-2">
        <label className="space-y-1 text-sm">
          <span className="font-medium">{tf.name}</span>
          <input className={inputClasses} value={name} onChange={(e) => setName(e.target.value)} required />
        </label>
        {!scheduleOnly && <label className="space-y-1 text-sm">
          <span className="font-medium">{tf.kind}</span>
          <select
            className={inputClasses}
            value={kind}
            disabled={Boolean(collection)}
            onChange={(e) => {
              const next = e.target.value as CollectionKind;
              setKind(next);
              if (next === "recent_activity") setFrequency("quarter_hourly");
              if (next === "catalog") setFrequency("hourly");
              if (next === "device_sweep" && (frequency === "hourly" || frequency === "quarter_hourly")) setFrequency("daily");
            }}
          >
            {(["device_sweep", "recent_activity", "catalog", "webhook"] as CollectionKind[]).map((value) => (
              <option key={value} value={value}>
                {tc.kinds[value]}
              </option>
            ))}
          </select>
          <span className="block text-xs text-muted-foreground">{tf.kindHelp}</span>
        </label>}
      </div>

      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        {tf.enabled}
      </label>
      {kind === "webhook" && <p className="text-xs text-muted-foreground">{tf.enabledWebhookHelp}</p>}

      {usesSections && (
        <fieldset className="space-y-2 text-sm" disabled={sectionsAvailable.length === 0}>
          <div className="flex items-center justify-between">
            <legend className="font-medium">{tf.sections}</legend>
            <div className="flex gap-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setSections(sectionsAvailable.map((s) => s.name))}>
                {tf.selectAll}
              </Button>
              <Button type="button" variant="outline" size="sm" onClick={() => setSections([])}>
                {tf.selectNone}
              </Button>
            </div>
          </div>
          {sectionRead === "loading" && <p role="status">{t.settings.loading}</p>}
          {sectionRead === "failed" && <p role="alert" className="text-destructive">{tc.sectionsFailed}</p>}
          {Array.isArray(sectionRead) && sectionRead.length === 0 && <p role="status">{tc.noSections}</p>}
          <div className="grid gap-1 sm:grid-cols-2 md:grid-cols-3">
            {sectionsAvailable.map((section) => {
              const forced = eaSelected && section.carriesExtensionAttributes;
              return (
                <label key={section.name} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={effectiveSections.includes(section.name)}
                    disabled={forced}
                    onChange={() => toggleSection(section.name)}
                  />
                  <span>
                    {section.name}
                    <span className="ml-1 text-xs text-muted-foreground">({section.jamfSection})</span>
                    {section.carriesExtensionAttributes && (
                      <span className="ml-1 text-xs text-muted-foreground">· {tf.carriesExtensionAttributes}</span>
                    )}
                  </span>
                </label>
              );
            })}
          </div>
          <p className="text-xs text-muted-foreground">{tf.sectionsHelp}</p>
        </fieldset>
      )}

      {usesFilter && (
        <label className="block space-y-1 text-sm">
          <span className="font-medium">{tf.selector}</span>
          <div className="flex gap-2">
            {Object.entries(selectorPresets).map(([key, value]) => (
              <Button key={key} type="button" variant="outline" size="sm" onClick={() => setSelector(value)}>
                {tf.selectorPresets[key]}
              </Button>
            ))}
          </div>
          <input
            className={inputClasses}
            value={selector}
            onChange={(e) => setSelector(e.target.value)}
            placeholder="general.remoteManagement.managed==true"
          />
          <span className="block text-xs text-muted-foreground">{tf.selectorHelp}</span>
        </label>
      )}

      {usesFilter && (
        <label className="block space-y-1 text-sm">
          <span className="font-medium">{tf.pageSize}</span>
          <input
            className={inputClasses}
            type="number"
            min={100}
            max={1000}
            step={50}
            value={pageSize}
            onChange={(e) => setPageSize(e.target.value)}
            placeholder={tf.pageSizePlaceholder}
          />
          <span className="block text-xs text-muted-foreground">{tf.pageSizeHelp}</span>
        </label>
      )}

      {usesSections && (
        <label className="block space-y-1 text-sm">
          <span className="font-medium">{tf.quarantine}</span>
          <input className={inputClasses} value={quarantine} onChange={(e) => setQuarantine(e.target.value)} placeholder="9, 22" />
          <span className="block text-xs text-muted-foreground">{tf.quarantineHelp}</span>
        </label>
      )}

      {scheduled && (
        <fieldset className="space-y-2 text-sm">
          <legend className="font-medium">{tf.schedule}</legend>
          <div className="grid gap-3 md:grid-cols-4">
            <label className="space-y-1">
              <span>{tf.frequency}</span>
              <select className={inputClasses} value={frequency} onChange={(e) => setFrequency(e.target.value as CollectionFrequency)}>
                {((kind === "recent_activity" ? ["quarter_hourly"] : ["hourly", "daily", "weekly", "every_n_days"]) as CollectionFrequency[]).map((value) => (
                  <option key={value} value={value}>
                    {tc.frequency[value]}
                  </option>
                ))}
              </select>
            </label>
            {frequency !== "quarter_hourly" && frequency !== "hourly" && (
              <label className="space-y-1">
                <span>{tf.time}</span>
                <input
                  type="time"
                  className={inputClasses}
                  value={`${pad(atHour)}:${pad(atMinute)}`}
                  onChange={(e) => {
                    const [h, m] = e.target.value.split(":").map((v) => Number(v));
                    if (!Number.isNaN(h)) setAtHour(h);
                    if (!Number.isNaN(m)) setAtMinute(m);
                  }}
                />
              </label>
            )}
            {frequency === "hourly" && (
              <label className="space-y-1">
                <span>{tf.minute}</span>
                <input
                  type="number"
                  min={0}
                  max={59}
                  className={inputClasses}
                  value={atMinute}
                  onChange={(e) => setAtMinute(Number(e.target.value))}
                />
              </label>
            )}
            {frequency === "weekly" && (
              <label className="space-y-1">
                <span>{tf.weekday}</span>
                <select className={inputClasses} value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>
                  {tc.weekdays.map((label, index) => (
                    <option key={label} value={index}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {frequency === "every_n_days" && (
              <label className="space-y-1">
                <span>{tf.intervalN}</span>
                <input
                  type="number"
                  min={2}
                  className={inputClasses}
                  value={intervalN}
                  onChange={(e) => setIntervalN(Number(e.target.value))}
                />
              </label>
            )}
            <label className="space-y-1">
              <span>{tf.timezone}</span>
              <input className={inputClasses} value={timezone} onChange={(e) => setTimezone(e.target.value)} />
            </label>
          </div>
          <p className="text-xs text-muted-foreground">{tf.timezoneHelp}</p>
        </fieldset>
      )}

      {error && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}

      <div className="flex gap-2">
        <Button type="submit" disabled={saveBlocked}>
          {submitting ? tf.saving : tf.save}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel} disabled={submitting}>
          {tf.cancel}
        </Button>
      </div>
    </form>
  );
}
