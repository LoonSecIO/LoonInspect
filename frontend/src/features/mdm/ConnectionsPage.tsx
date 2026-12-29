import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { CollectionsPanel } from "@/features/mdm/CollectionsPanel";
import { ConnectionForm } from "@/features/mdm/ConnectionForm";
import { RunLogPanel } from "@/features/mdm/RunLogPanel";
import { FileText, RefreshCw } from "lucide-react";
import { ApiError } from "@/config/api";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { listDestinations } from "@/features/destinations/api";
import type { Destination } from "@/features/destinations/types";
import { deleteConnection, listConnections, listSyncStatus, reEmitConnection, retireConnection, syncConnection } from "@/features/mdm/api";
import { mdmName } from "@/features/mdm/provider";
import type { MdmConnection, MdmSyncStatus } from "@/features/mdm/types";
import { useLocale } from "@/i18n/LocaleContext";

type FormMode = "closed" | "create" | number;

export function ConnectionsPage() {
  const { t, locale } = useLocale();
  // Auditors reach this page with CONNECTION_READ but can't write. The API refuses
  // regardless; hiding the controls keeps them from discovering that via a 403.
  const canWrite = useHasPermission(PERMISSIONS.CONNECTION_WRITE);
  const canSync = useHasPermission(PERMISSIONS.DEVICE_SYNC);
  // The re-emit re-sends tenant data to a destination, so it is gated like the redrive.
  const canReEmit = useHasPermission(PERMISSIONS.DESTINATION_WRITE);
  // The evidence report is served under AUDIT_READ, so the link matches the endpoint — and the page it
  // points at — rather than offering a reader a click they would be refused (#301).
  const canAudit = useHasPermission(PERMISSIONS.AUDIT_READ);
  const [connections, setConnections] = useState<MdmConnection[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [formMode, setFormMode] = useState<FormMode>("closed");
  // A save on its way: Edit waits for the answer, which is about the form that sent it.
  const [saving, setSaving] = useState(false);
  // The row being asked about, and whether the question is to retire it or to delete it.
  const [pending, setPending] = useState<{ id: number; act: "retire" | "delete" } | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [syncStatuses, setSyncStatuses] = useState<Record<number, MdmSyncStatus>>({});
  const [syncingId, setSyncingId] = useState<number | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);
  // The run each connection's row is currently showing. Set by clicking Sync now, and
  // kept after the run ends so the outcome stays readable instead of vanishing.
  const [runs, setRuns] = useState<Record<number, { jobId: string; joined: boolean }>>({});
  // The re-emit asks first (#356): it re-sends the whole fleet's inventory, and the
  // panel says how much before the click that does it. Destinations are read when the
  // panel opens, never before.
  const [pendingReEmitId, setPendingReEmitId] = useState<number | null>(null);
  const destinationRead = useRef(0);
  const [reEmitDestinations, setReEmitDestinations] = useState<Destination[] | "loading" | "failed">("loading");
  const [reEmitDestinationId, setReEmitDestinationId] = useState<number | "">("");
  const [reEmitting, setReEmitting] = useState(false);
  const [reEmitError, setReEmitError] = useState<string | null>(null);

  // A locale change and a save can each start a read. Only the newest can reopen Edit (#1354).
  const [revision, setRevision] = useState(0);
  const [asked, setAsked] = useState({ revision, t });
  if (asked.revision !== revision || asked.t !== t) {
    setAsked({ revision, t });
    setLoading(true);
    setLoadError(null);
  }

  function refresh() {
    setRevision((current) => current + 1);
  }

  useEffect(() => {
    let cancelled = false;
    Promise.all([listConnections(), listSyncStatus()])
      .then(([rows, statuses]) => {
        if (cancelled) return;
        setConnections(rows);
        setSyncStatuses(Object.fromEntries(statuses.map((s) => [s.mdmConnectionId, s])));
      })
      .catch((caught: unknown) => {
        if (cancelled) return;
        // A 503 can explain why the stored credentials cannot be read (#374).
        setLoadError(caught instanceof ApiError && caught.status === 503 && caught.detail ? caught.detail : t.settings.errorLoading);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [revision, t]);

  // A manual sync runs in the background, so the only way to see it finish is to keep
  // asking. Polling stops as soon as nothing is in flight rather than running forever.
  const anySyncing = Object.values(syncStatuses).some((s) => s.status === "syncing");
  useEffect(() => {
    if (!anySyncing) return;
    const handle = setInterval(() => {
      listSyncStatus()
        .then((statuses) =>
          setSyncStatuses(Object.fromEntries(statuses.map((s) => [s.mdmConnectionId, s])))
        )
        .catch(() => undefined);
    }, 3000);
    return () => clearInterval(handle);
  }, [anySyncing]);

  async function handleSync(id: number) {
    setSyncingId(id);
    setSyncError(null);
    try {
      // Always a jobID, whether this started the run or joined one already in flight —
      // the panel points at the run either way, which is what makes a second click
      // during a cron sweep informative rather than an error.
      const triggered = await syncConnection(id);
      setRuns((held) => ({ ...held, [id]: { jobId: triggered.jobId, joined: !triggered.started } }));
      const statuses = await listSyncStatus();
      setSyncStatuses(Object.fromEntries(statuses.map((s) => [s.mdmConnectionId, s])));
    } catch (caught) {
      setSyncError(
        caught instanceof ApiError && caught.detail ? caught.detail : t.settings.syncError
      );
    } finally {
      setSyncingId(null);
    }
  }

  function openReEmit(id: number) {
    const request = ++destinationRead.current;
    setPendingReEmitId(id);
    setReEmitDestinations("loading");
    setReEmitDestinationId("");
    setReEmitError(null);
    listDestinations()
      .then((rows) => {
        if (request === destinationRead.current) setReEmitDestinations(rows.filter((row) => row.enabled));
      })
      .catch(() => {
        if (request === destinationRead.current) setReEmitDestinations("failed");
      });
  }

  const canSend = Array.isArray(reEmitDestinations) && reEmitDestinations.length > 0 && !reEmitting;

  async function handleReEmit(id: number) {
    if (!canSend) return;
    setReEmitting(true);
    setReEmitError(null);
    try {
      const triggered = await reEmitConnection(id, reEmitDestinationId === "" ? undefined : reEmitDestinationId);
      setRuns((held) => ({ ...held, [id]: { jobId: triggered.jobId, joined: !triggered.started } }));
      setPendingReEmitId(null);
    } catch (caught) {
      setReEmitError(caught instanceof ApiError && caught.detail ? caught.detail : t.settings.reEmitError);
    } finally {
      setReEmitting(false);
    }
  }

  async function handlePending({ id, act }: { id: number; act: "retire" | "delete" }) {
    setDeleting(true);
    setDeleteError(null);
    try {
      await (act === "retire" ? retireConnection(id) : deleteConnection(id));
      setFormMode((current) => current === id ? "closed" : current);
      setPending(null);
      refresh();
    } catch (caught) {
      // refresh() reports its own failures, so this catch is the call's own.
      const own = act === "retire" ? t.settings.errorRetiring : t.settings.errorDeleting;
      setDeleteError(caught instanceof ApiError && caught.detail ? caught.detail : own);
    } finally {
      setDeleting(false);
    }
  }

  const editingConnection =
    typeof formMode === "number" ? connections.find((c) => c.id === formMode) : undefined;

  return (
    <section className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm font-medium text-muted-foreground">{t.settings.eyebrow}</p>
          <h1 className="text-3xl font-bold tracking-tight">{t.settings.title}</h1>
        </div>
        {canWrite && formMode === "closed" && (
          <Button onClick={() => setFormMode("create")}>{t.settings.addConnection}</Button>
        )}
      </div>

      {syncError && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {syncError}
        </p>
      )}

      {deleteError && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {deleteError}
        </p>
      )}

      {formMode !== "closed" && (
        <ConnectionForm
          // A form reads its row once, when it opens, so each row gets a form of its own (#1348).
          key={formMode}
          connection={editingConnection}
          deleting={deleting && pending?.id === formMode}
          onSaving={setSaving}
          onSaved={() => {
            setFormMode("closed");
            refresh();
          }}
          onCancel={() => setFormMode("closed")}
        />
      )}

      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/30 text-left text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">{t.settings.tableName}</th>
              <th className="px-4 py-2 font-medium">{t.settings.tableProvider}</th>
              <th className="px-4 py-2 font-medium">{t.settings.tableBaseUrl}</th>
              <th className="px-4 py-2 font-medium">{t.settings.tablePatchMgmt}</th>
              <th className="px-4 py-2 font-medium">{t.settings.tableStatus}</th>
              <th className="px-4 py-2 font-medium">{t.settings.tableLastSync}</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={7}>
                  {t.settings.loading}
                </td>
              </tr>
            )}
            {!loading && loadError && (
              <tr>
                <td role="alert" className="px-4 py-4 text-destructive" colSpan={7}>
                  {loadError}
                  {connections.length > 0 && <> {t.settings.staleConnections}</>}
                </td>
              </tr>
            )}
            {!loading && !loadError && connections.length === 0 && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={7}>
                  {t.settings.empty}
                </td>
              </tr>
            )}
            {connections.map((connection) => (
              <tr key={connection.id} className="border-b last:border-0">
                <td className="px-4 py-2">
                  {connection.name}
                  {/* The sweep's refusal, on the row that can fix it (#393). The sentence is
                      the server's — it names this connection and what to change — so only
                      the label around it is translated. */}
                  {connection.credentialProblem && (
                    <p className="mt-1 max-w-md text-xs text-destructive">
                      <span className="font-medium">{t.settings.credentialProblem}</span>{" "}
                      {connection.credentialProblem}
                    </p>
                  )}
                  {/* The preview's own switch, off on this server (#1228): the row says why nothing runs. */}
                  {connection.unavailableReason && (
                    <p className="mt-1 max-w-md text-xs text-muted-foreground">
                      <span className="font-medium">{t.settings.unavailable}</span> {connection.unavailableReason}
                    </p>
                  )}
                </td>
                <td className="px-4 py-2">
                  {mdmName(connection.provider)}
                  {connection.provider === "addigy" && (
                    <span className="ml-2 rounded border px-1.5 py-0.5 text-xs text-muted-foreground">{t.settings.preview}</span>
                  )}
                </td>
                <td className="px-4 py-2">
                  {connection.baseUrl}
                  {connection.organizationId && (
                    <p className="mt-1 break-all font-mono text-xs text-muted-foreground">{t.settings.organization(connection.organizationId)}</p>
                  )}
                </td>
                <td className="px-4 py-2">{connection.patchManagementProvider}</td>
                <td className="px-4 py-2">
                  {connection.retiredAt
                    ? t.settings.retired(new Date(connection.retiredAt).toLocaleDateString(locale))
                    : connection.isActive ? t.settings.active : t.settings.inactive}
                </td>
                <td className="px-4 py-2 text-xs">
                  {(() => {
                    const state = syncStatuses[connection.id];
                    if (!state) return <span className="text-muted-foreground">{t.settings.syncNever}</span>;
                    if (state.status === "syncing")
                      return <span className="text-primary">{t.settings.syncRunning}</span>;
                    if (state.status === "failed")
                      return <span className="text-destructive">{t.settings.syncFailed}</span>;
                    return (
                      <span className="text-muted-foreground">
                        {state.lastSyncAt ? new Date(state.lastSyncAt).toLocaleString(locale) : t.settings.syncNever}
                        {` · ${t.settings.syncDeviceCount(state.deviceCount)}`}
                      </span>
                    );
                  })()}
                </td>
                <td className="px-4 py-2">
                  {pending?.id === connection.id ? (
                    // The question sits over its answers and is narrower than a phone, so a table scrolled to its
                    // buttons still shows every word of what they do.
                    <div className="ml-auto flex w-72 flex-wrap justify-end gap-2">
                      <span className="w-full whitespace-normal text-right text-xs text-muted-foreground">
                        {pending.act === "retire"
                          ? t.settings.retireConfirm(connection.name)
                          : t.settings.deleteConfirm(connection.name, Boolean(connection.retiredAt))}
                      </span>
                      <Button
                        variant={pending.act === "retire" ? "default" : "destructive"}
                        size="sm"
                        disabled={deleting || saving}
                        onClick={() => handlePending(pending)}
                      >
                        {pending.act === "retire"
                          ? deleting ? t.settings.retiring : t.settings.retire
                          : deleting ? t.settings.deleting : t.settings.confirm}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={deleting}
                        onClick={() => setPending(null)}
                      >
                        {t.settings.cancel}
                      </Button>
                    </div>
                  ) : (
                    <div className="flex justify-end gap-2">
                      {canSync && !connection.retiredAt && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={
                            syncingId === connection.id ||
                            syncStatuses[connection.id]?.status === "syncing" ||
                            !connection.isActive ||
                            Boolean(connection.unavailableReason)
                          }
                          onClick={() => handleSync(connection.id)}
                        >
                          <RefreshCw
                            className={
                              syncStatuses[connection.id]?.status === "syncing"
                                ? "mr-1 h-3 w-3 animate-spin"
                                : "mr-1 h-3 w-3"
                            }
                          />
                          {t.settings.syncNow}
                        </Button>
                      )}
                      {canReEmit && !connection.retiredAt && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={pendingReEmitId === connection.id || reEmitting}
                          onClick={() => openReEmit(connection.id)}
                        >
                          {t.settings.reEmit}
                        </Button>
                      )}
                      {/* A link, not a download (#536): the report is a page now, Download is on it, and the
                          link carries this row's connection so the page opens on the one that was clicked. The
                          report's rules describe Jamf's own reporting, so only a Jamf row has one. */}
                      {canAudit && connection.provider === "jamf" && (
                        <Link to={`/posture/compliance?connectionID=${connection.id}`} className="inline-flex h-9 items-center rounded-md border border-input bg-background px-3 text-sm font-medium hover:bg-accent hover:text-accent-foreground">
                          <FileText className="mr-1 h-3 w-3" />{t.settings.evidenceReport}
                        </Link>
                      )}
                      {canWrite && (
                        <>
                          <Button variant="outline" size="sm" disabled={saving || loading || Boolean(loadError)} onClick={() => setFormMode(connection.id)}>
                            {connection.retiredAt ? t.settings.reconnect : t.settings.edit}
                          </Button>
                          {!connection.retiredAt && (
                            <Button variant="outline" size="sm" disabled={deleting || loading || Boolean(loadError)} onClick={() => setPending({ id: connection.id, act: "retire" })}>
                              {t.settings.retire}
                            </Button>
                          )}
                          <Button variant="destructive" size="sm" disabled={deleting || loading || Boolean(loadError)} onClick={() => setPending({ id: connection.id, act: "delete" })}>
                            {t.settings.delete}
                          </Button>
                        </>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            ))}
            {/* The re-emit's confirm (#356), under its row like the run panel: what it
                will send, to where, and how much, before the click that sends it. */}
            {connections.flatMap((connection) => {
              if (pendingReEmitId !== connection.id) return [];
              const devices = syncStatuses[connection.id]?.deviceCount ?? 0;
              const megabytes = Math.round((devices * 30) / 1024);
              return [
                <tr key={`re-emit-${connection.id}`} className="border-b last:border-0">
                  <td className="px-4 pb-3" colSpan={7}>
                    <div className="space-y-2 rounded-lg border bg-muted/20 p-3 text-sm">
                      <p className="font-medium">{t.settings.reEmitTitle}</p>
                      <p className="text-muted-foreground">{t.settings.reEmitHelp(mdmName(connection.provider), devices, megabytes)}</p>
                      {reEmitDestinations === "loading" ? <p role="status">{t.settings.loading}</p>
                        : reEmitDestinations === "failed" ? <p role="alert" className="text-destructive">{t.settings.destinationsFailed}</p>
                        : reEmitDestinations.length === 0 ? <p role="status">{t.settings.noEnabledDestinations}</p>
                        : (
                          <label className="flex flex-wrap items-center gap-2">
                            <span>{t.settings.reEmitDestination}</span>
                            <select
                              className="rounded-md border border-input bg-background px-2 py-1 text-sm"
                              disabled={reEmitting}
                              value={reEmitDestinationId}
                              onChange={(event) => setReEmitDestinationId(event.target.value === "" ? "" : Number(event.target.value))}
                            >
                              <option value="">{t.settings.reEmitEveryDestination}</option>
                              {reEmitDestinations.map((destination) => (
                                <option key={destination.id} value={destination.id}>{destination.name}</option>
                              ))}
                            </select>
                          </label>
                        )}
                      {reEmitError && <p className="text-destructive">{reEmitError}</p>}
                      <div className="flex gap-2">
                        <Button size="sm" disabled={!canSend} onClick={() => handleReEmit(connection.id)}>
                          {t.settings.reEmitConfirm}
                        </Button>
                        <Button variant="outline" size="sm" disabled={reEmitting} onClick={() => setPendingReEmitId(null)}>
                          {t.settings.cancel}
                        </Button>
                      </div>
                    </div>
                  </td>
                </tr>,
              ];
            })}
            {/* The run-now panel sits under its connection's row rather than inside a
                cell: the log is wide, and a nested scroll region inside a table cell
                collapses the column widths for every other row. */}
            {connections.flatMap((connection) => {
              const active = runs[connection.id];
              if (!active) return [];
              return [
                <tr key={`run-${connection.id}`} className="border-b last:border-0">
                  <td className="px-4 pb-3" colSpan={7}>
                    <RunLogPanel
                      jobId={active.jobId}
                      joined={active.joined}
                      onFinished={() => {
                        listSyncStatus()
                          .then((statuses) =>
                            setSyncStatuses(Object.fromEntries(statuses.map((s) => [s.mdmConnectionId, s])))
                          )
                          .catch(() => undefined);
                      }}
                    />
                  </td>
                </tr>,
              ];
            })}
          </tbody>
        </table>
      </div>

      {/* What each connection collects, and when (#27). The connection holds
          credentials; the pulls live here. */}
      {connections
        .filter((connection) => !connection.retiredAt)
        .map((connection) => (
          <CollectionsPanel
            key={connection.id}
            connection={connection}
            onConnectionChanged={(updated) =>
              setConnections((current) => current.map((row) => (row.id === updated.id ? updated : row)))
            }
          />
        ))}
    </section>
  );
}
