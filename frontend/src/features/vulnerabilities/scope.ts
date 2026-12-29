import { ApiError } from "@/config/api";

/** A rejected filter is shared by the lists. A failed request still belongs to its own list. */
export type Refusal = { refused: string | null };
export type ReadFailure = "failed" | Refusal;

export function readFailure(error: unknown, scope: string | undefined): ReadFailure {
  if (scope === undefined || !(error instanceof ApiError)) return "failed";
  const message = error.detail?.trim() || null;
  if (error.status === 422) {
    // The API client flattens FastAPI's validation messages. Check the field before blaming
    // the device filter for a long search. A validation list has no operator-facing sentence.
    const detail = (error.body as { detail?: unknown } | null)?.detail;
    if (Array.isArray(detail)) {
      return detail.some(item => Array.isArray(item?.loc) && item.loc.includes("deviceScope"))
        ? { refused: null } : "failed";
    }
    // A saved department or building can outlive its Jamf connection.
    if (message === "Select a Jamf connection in this organization for the department or building.") {
      return { refused: message };
    }
    if (!message || /device filter|inventory attribute|regular expression/i.test(message)) return { refused: message };
  }
  if ((error.status === 408 || error.status === 503) && message && /regex|regular expression/i.test(message)) {
    return { refused: message };
  }
  return "failed";
}

/** The links behind a count must use the same Macs as the count, including its connection. */
export function recordHref(appHash: string, scope?: string) {
  return `/devices/applications/${encodeURIComponent(appHash)}` + (scope ? "?" + new URLSearchParams({ deviceScope: scope }) : "");
}

export function carrierHref(appHash: string, scope?: string, versionHash?: string) {
  const query = new URLSearchParams({ appHash });
  if (versionHash) query.set("versionHash", versionHash);
  if (scope) query.set("deviceScope", scope);
  return "/devices?" + query;
}
