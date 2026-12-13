import { readScope, type DeviceScope } from "@/features/catalog/deviceScope";
import { patchPlanHref } from "@/features/catalog/patchPlanNavigation";
import { isSliderStop, type DayStop } from "./replay";

// A review note for the operator. Only the selected installed app and the applied
// device filter go to the plan builder, which has no deployment-policy fields.
export type PolicyDraft = { source: "jamf" | "fleet"; stop: DayStop; calendar: "published" | "complete"; name: string; track: string };
export type PolicyReview = PolicyDraft & { scope: DeviceScope };
const fields = ["policySource", "policyDelay", "policyApp", "policyTrack", "policyCalendar"];

export function policyPlanHref(appHash: string, deviceScope: string, draft: PolicyDraft): string {
  const base = patchPlanHref(new URLSearchParams({ deviceScope }), [appHash]);
  const note = new URLSearchParams({
    policySource: draft.source, policyDelay: draft.stop, policyCalendar: draft.calendar, policyApp: draft.name, policyTrack: draft.track
  });
  return `${base}&${note}`;
}

/** Undefined for ordinary plan URLs. A malformed handoff must never fall back
 *  to a build for every Mac when a filter is missing. */
export function readPolicyDraft(params: URLSearchParams): PolicyReview | null | undefined {
  if (!fields.some(key => params.has(key))) return undefined;
  const scope = readScope(params.get("deviceScope") ?? "");
  const source = params.get("policySource"), stop = params.get("policyDelay");
  const calendar = params.get("policyCalendar");
  const name = params.get("policyApp")?.trim(), track = params.get("policyTrack")?.trim();
  if ([...fields, "appHash", "deviceScope"].some(key => params.getAll(key).length !== 1)
    || !params.get("appHash")?.trim() || !scope
    || (source !== "jamf" && source !== "fleet") || !isSliderStop(stop) || stop === "never"
    || (calendar !== "published" && calendar !== "complete")
    || !name || !track || params.has("plan")) return null;
  return { source, stop, name, track, calendar, scope };
}

export function clearSelection(previous: URLSearchParams) {
  const next = new URLSearchParams(previous);
  for (const key of ["appHash", ...fields]) next.delete(key);
  return next;
}
