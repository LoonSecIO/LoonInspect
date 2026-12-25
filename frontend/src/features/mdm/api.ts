import { apiRequest } from "@/config/api";
import type {
  Collection,
  CollectionInput,
  CollectionRunResult,
  CollectionSummary,
  MdmConnection,
  MdmConnectionInput,
  MdmConnectionTestInput,
  MdmConnectionTestResult,
  MdmSyncStatus,
  MdmSyncTriggerResult,
  ProviderInfo,
  Run,
  RunListResponse,
  RunLogResponse,
  RunSummary,
  SectionInfo
} from "@/features/mdm/types";

export function listConnections(): Promise<MdmConnection[]> {
  return apiRequest<MdmConnection[]>("/mdm/connections");
}

export function getProviders(): Promise<ProviderInfo[]> {
  return apiRequest<ProviderInfo[]>("/mdm/providers");
}

export function createConnection(input: MdmConnectionInput): Promise<MdmConnection> {
  return apiRequest<MdmConnection>("/mdm/connections", { method: "POST", json: input });
}

export function updateConnection(
  id: number,
  input: Partial<MdmConnectionInput>
): Promise<MdmConnection> {
  return apiRequest<MdmConnection>(`/mdm/connections/${id}`, { method: "PATCH", json: input });
}

export function deleteConnection(id: number): Promise<void> {
  return apiRequest<void>(`/mdm/connections/${id}`, { method: "DELETE" });
}

/** Stop using a connection and keep everything it collected. */
export function retireConnection(id: number): Promise<MdmConnection> {
  return apiRequest<MdmConnection>(`/mdm/connections/${id}/retire`, { method: "POST" });
}

export function testConnection(input: MdmConnectionTestInput): Promise<MdmConnectionTestResult> {
  return apiRequest<MdmConnectionTestResult>("/mdm/connections/test", { method: "POST", json: input });
}

export function listSyncStatus(): Promise<MdmSyncStatus[]> {
  return apiRequest<MdmSyncStatus[]>("/mdm/status");
}

/** Returns as soon as the pull is queued, not when it finishes. The result carries the
 *  jobID to poll with getRunLog — and `started: false` when it joined a run that was
 *  already in flight. */
/** The re-emit (#356): every device's current snapshot, regardless of delta, optionally
 *  for one destination — the one that was down. 202 with the run's jobID, or the run
 *  already in flight (`started: false`). Gated on destination:write. */
export function reEmitConnection(id: number, destinationId?: number): Promise<MdmSyncTriggerResult> {
  return apiRequest<MdmSyncTriggerResult>(`/mdm/connections/${id}/re-emit`, {
    method: "POST",
    json: destinationId === undefined ? {} : { destinationId }
  });
}

export function syncConnection(id: number): Promise<MdmSyncTriggerResult> {
  return apiRequest<MdmSyncTriggerResult>(`/mdm/connections/${id}/sync`, { method: "POST" });
}

// --- Runs (#31) ----------------------------------------------------------------------

/** The first page of recent runs, newest first. The endpoint answers in the shared list
 *  envelope (#137); this returns its `items`, because every caller wants the rows and
 *  none of them pages. `pageSize` is capped at 200 server-side. `trigger` narrows to one
 *  kind of start — the webhook setup panel's "last webhook run" asks for one webhook run. */
export function listRuns(connectionId?: number, pageSize = 25, trigger?: Run["trigger"]): Promise<Run[]> {
  const query = new URLSearchParams({ pageSize: String(pageSize) });
  if (connectionId !== undefined) query.set("connectionId", String(connectionId));
  if (trigger !== undefined) query.set("trigger", trigger);
  return apiRequest<RunListResponse>(`/runs?${query.toString()}`).then((response) => response.items);
}

/** The status strip's run facts, one row per connection (#105): which run the stamp
 *  names, how many webhook sweeps have landed since it, and what ran most recently.
 *
 *  Not derivable from `listRuns` — see `RunSummary` and `docs/runs.md` §8. */
export function listRunSummaries(connectionId?: number): Promise<RunSummary[]> {
  const query = new URLSearchParams();
  if (connectionId !== undefined) query.set("connectionId", String(connectionId));
  const suffix = query.toString();
  return apiRequest<RunSummary[]>(`/runs/summary${suffix ? `?${suffix}` : ""}`);
}

/** Engine lines for one run, incrementally. `after` is the last line id already held,
 *  so a poll transfers only what appeared since rather than the whole log each tick. */
export function getRunLog(jobId: string, after = 0, signal?: AbortSignal): Promise<RunLogResponse> {
  return apiRequest<RunLogResponse>(`/runs/${jobId}/log?after=${after}`, { signal });
}

// --- Collections (#27) ---------------------------------------------------------------

export function listCollections(connectionId: number): Promise<Collection[]> {
  return apiRequest<Collection[]>(`/mdm/connections/${connectionId}/collections`);
}

/** Every collection in the tenant, across connections (#106). For callers asking a
 *  question about the pod rather than about one connection — the alternative was a
 *  request per connection on every poll of the front page.
 *
 *  Answers with `CollectionSummary`, not `Collection`: this is a sixty-second poll on
 *  the most-open page in the product, and the configuration half of the row — the
 *  operator's `selector` RSQL above all — is read by nothing here. */
export function listAllCollections(): Promise<CollectionSummary[]> {
  return apiRequest<CollectionSummary[]>("/mdm/collections");
}

export function createCollection(connectionId: number, input: CollectionInput): Promise<Collection> {
  return apiRequest<Collection>(`/mdm/connections/${connectionId}/collections`, { method: "POST", json: input });
}

export function updateCollection(id: number, input: Partial<CollectionInput>): Promise<Collection> {
  return apiRequest<Collection>(`/mdm/collections/${id}`, { method: "PATCH", json: input });
}

export function deleteCollection(id: number): Promise<void> {
  return apiRequest<void>(`/mdm/collections/${id}`, { method: "DELETE" });
}

/** 202 either way: `started: true` with the run it just took, or `started: false` with the
 *  run already holding this connection, which nothing is queued behind (#582). The
 *  collection's lastRun* fields carry the outcome. */
export function runCollection(id: number): Promise<CollectionRunResult> {
  return apiRequest<CollectionRunResult>(`/mdm/collections/${id}/run`, { method: "POST" });
}

export function listJamfSections(): Promise<SectionInfo[]> {
  return apiRequest<SectionInfo[]>("/mdm/providers/jamf/sections");
}
