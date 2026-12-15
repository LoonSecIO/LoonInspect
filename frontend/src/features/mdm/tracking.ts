import { apiRequest } from "@/config/api";

export const objectKinds = ["profile_scope", "profile_types", "script", "blueprint", "blueprint_status"] as const;
export type ObjectKind = typeof objectKinds[number];

export interface TrackingOptions {
  profileScope: boolean;
  profileTypes: boolean;
  scripts: boolean;
  blueprints: boolean;
  region: string | null;
  environmentId: string | null;
  clientId: string | null;
}

export interface Coverage {
  state: "complete" | "partial" | "inaccessible" | "unsupported" | "unavailable" | "failed";
  discovered: number | null;
  observed: number;
  reason: string | null;
  checkedAt: string;
}

export interface TrackingSettings extends TrackingOptions {
  hasSecret: boolean;
  coverage: Partial<Record<ObjectKind, Coverage>>;
}

export interface TrackedObject {
  id: string;
  name: string;
  fields: Record<string, unknown>;
  observedAt: string;
  hasSource: boolean;
  present: boolean | null;
}

export function optionValues(settings: TrackingSettings): TrackingOptions {
  const { profileScope, profileTypes, scripts, blueprints, region, environmentId, clientId } = settings;
  return { profileScope, profileTypes, scripts, blueprints, region, environmentId, clientId };
}

export function enabled(kind: ObjectKind, settings: TrackingOptions) {
  switch (kind) {
    case "profile_scope": return settings.profileScope;
    case "profile_types": return settings.profileTypes;
    case "script": return settings.scripts;
    case "blueprint":
    case "blueprint_status": return settings.blueprints;
  }
}

export function trackingPath(connectionId: number) {
  return `/mdm/connections/${connectionId}/tracking`;
}

export function saveTracking(
  connectionId: number,
  options: TrackingOptions,
  clientSecret: string,
  clearPlatform: boolean
) {
  return apiRequest<TrackingSettings>(trackingPath(connectionId), {
    method: "PUT",
    json: {
      ...options,
      ...(clearPlatform
        ? { blueprints: false, region: null, environmentId: null, clientId: null, clearPlatform: true }
        : { environmentId: options.environmentId?.trim() || null, clientId: options.clientId?.trim() || null }),
      ...(options.blueprints && !clearPlatform && clientSecret ? { clientSecret } : {})
    }
  });
}
