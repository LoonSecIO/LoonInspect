import { apiRequest } from "@/config/api";
import { isSavedConfigList } from "@/features/ai/savedState";

export type Provider = "apple_fm" | "openai_compatible" | "anthropic";
export type HostReach = "docker_desktop" | "orbstack" | "colima" | "podman" | "remote_mac" | "custom";
export type KeyRule = "none" | "optional" | "required";
export type Outcome = "answered" | "empty" | "budget_exhausted_thinking" | "refused" | "context_window_exceeded" | "error";

export interface ProviderEntry {
  provider: Provider;
  wire: "openai_chat" | "anthropic_messages";
  baseUrl: string;
  model: string;
  key: KeyRule;
  reasoningEffort: string | null;
  usesHostReach: boolean;
  models: string[];
}

export interface HostReachEntry {
  reach: HostReach;
  hostname: string | null;
  implemented: boolean;
}

export interface ProvidersResponse {
  entries: ProviderEntry[];
  reaches: HostReachEntry[];
  reasoningEfforts: string[];
}

export interface HostDetection {
  runtime: string;
  hostOs: string;
  appleSilicon: boolean;
  alias: string;
  aliasResolves: boolean;
  dockerDesktopOnMacos: boolean;
  evidence: Record<string, string>;
}

export interface TestRequest {
  expectedModel?: string;
  ollamaPolicy?: OllamaPolicy | null;
  provider: Provider;
  hostReach?: HostReach;
  baseUrl: string;
  model: string;
  apiKey?: string;
  prompt: string;
  reasoningEffort?: string | null;
  maxTokens?: number;
}

export interface TestError {
  kind: string;
  message: string;
  status: number | null;
}

export interface TestResponse {
  provider: Provider;
  wire: string;
  destination: string;
  model: string | null;
  outcome: Outcome;
  content: string;
  reasoning: string | null;
  finishReason: string | null;
  completionTokens: number | null;
  latencyMs: number;
  error: TestError | null;
}

export interface ModelsRequest {
  provider: Provider;
  hostReach?: HostReach;
  baseUrl: string;
  apiKey?: string;
}

export interface ModelEntry {
  id: string;
  label: string | null;
}

export interface ModelsResponse {
  provider: Provider;
  wire: string;
  destination: string;
  models: ModelEntry[];
  latencyMs: number;
  error: TestError | null;
}

/** A card's settings as saved on this server — what the Changes Prompt bar dials. The
 *  key never comes back; `hasKey` is the only thing the page learns about it. */
export interface VerifiedWindow { baseUrl: string; model: string; hostReach?: HostReach | null; tokens: number }

export interface SavedConfig {
  verifiedWindow?: VerifiedWindow | null;
  serviceLabel?: string | null;
  serviceKind?: "auto" | "openai" | "ollama" | "compatible" | null;
  serviceId?: string | null;
  ollamaPolicy?: OllamaPolicy | null;
  provider: Provider;
  hostReach: HostReach | null;
  baseUrl: string;
  model: string;
  reasoningEffort: string | null;
  hasKey: boolean;
  updatedAt: string | null;
  updatedBy: string | null;
}

/** What `GET /api/system/ai/configs` promises. `savedConfigsOf` checks a body is this. */
export interface SavedConfigsResponse {
  configs: SavedConfig[];
}

/** `apiKey` omitted or null keeps the stored key; `clearKey` removes it. */
export interface SaveConfigRequest {
  verifiedWindow?: VerifiedWindow | null;
  serviceLabel?: string;
  serviceKind?: "auto" | "openai" | "ollama" | "compatible" | null;
  ollamaPolicy?: OllamaPolicy | null;
  hostReach?: HostReach | null;
  baseUrl: string;
  model: string;
  reasoningEffort?: string | null;
  apiKey?: string | null;
  clearKey?: boolean;
}

/** Ask the endpoint what it serves, through the backend (#322). Nothing of the
 *  fleet leaves; the gate still applies and the share log still gets its row. */
export function listModels(body: ModelsRequest): Promise<ModelsResponse> {
  return apiRequest<ModelsResponse>("/system/ai/models", { method: "POST", json: body });
}

export function getProviders(): Promise<ProvidersResponse> {
  return apiRequest<ProvidersResponse>("/system/ai/providers");
}

export function getHostDetection(): Promise<HostDetection> {
  return apiRequest<HostDetection>("/system/ai/host");
}

/** The one call that dials a model endpoint. Made by the backend, never by the
 *  browser: the key in `body` travels to this product's own API and stops there. */
export function sendTest(body: TestRequest): Promise<TestResponse> {
  return apiRequest<TestResponse>("/system/ai/test", { method: "POST", json: body });
}

/** The saved cards' read, the body as it came: `{ configs }`, in card order, at most one
 *  per provider. Deliberately not unwrapped here: reading `.configs` off a 200 whose body
 *  was JSON null threw a TypeError inside the request's own promise, and the page reported
 *  a server that had answered as one that did not. The page checks the body
 *  (`savedConfigsOf`) before it reads anything off it. */
export function listConfigs(): Promise<unknown> {
  return apiRequest<unknown>("/system/ai/configs");
}

/** Judged like the test box before it is stored; the key is encrypted at rest like a
 *  Jamf credential and is never read back. */
export function saveConfig(provider: Provider, body: SaveConfigRequest): Promise<SavedConfig> {
  return apiRequest<SavedConfig>(`/system/ai/configs/${provider}`, { method: "PUT", json: body });
}

export function deleteConfig(provider: Provider): Promise<void> {
  return apiRequest<void>(`/system/ai/configs/${provider}`, { method: "DELETE" });
}

/** One of the Apple card's three requirements (#1185): the server's verdict as a code, which
 *  `appleRequirementsCopy.ts` words. `value` is the macOS version or chip name judged. */
export const APPLE_CHECK_NAMES = ["macos", "chip", "window"] as const;
export const APPLE_CHECK_STATES = ["pass", "fail", "unverified"] as const;
export const APPLE_CHECK_CODES = [
  "macos_ok", "macos_too_old", "macos_unreadable", "macos_not_stated", "macos_stated_elsewhere", "macos_statement_unreadable",
  "chip_ok", "chip_too_old", "chip_unreadable", "chip_not_stated", "chip_stated_elsewhere", "chip_statement_unreadable",
  "window_ok", "window_not_measured", "window_waits", "window_too_small"
] as const;

export interface AppleCheck {
  name: (typeof APPLE_CHECK_NAMES)[number];
  state: (typeof APPLE_CHECK_STATES)[number];
  code: (typeof APPLE_CHECK_CODES)[number];
  value: string | null;
  source: "this_mac" | "statement" | null;
  measuredAt: string | null;
}

export interface AppleRequirements {
  saved: boolean;
  /** The saved Apple card these checks are of, as the saved cards list it, or null when none is
   *  saved. The server reads the card and judges it in one step, so the page takes this as its
   *  saved Apple card: what it shows of the requirements is then of the card it holds. */
  card: SavedConfig | null;
  met: boolean;
  native: boolean;
  checks: AppleCheck[];
  /** Why the measurement a check just tried could not finish, in the server's words. */
  measurementError: string | null;
  /** From a check only: it counts for nothing, because the saved card was not the one the check
   *  named, or was saved with other settings while its window was measured. The checks are of
   *  the card as it is saved now. */
  cardChanged: boolean;
}

/** A 200 whose body is not the three checks is an answer that could not be read, never a pass:
 *  one check each for macOS, the chip and the window, in that order, each with a code this build
 *  has words for. */
export function isAppleRequirements(value: unknown): value is AppleRequirements {
  const record = (item: unknown): item is Record<string, unknown> => item !== null && typeof item === "object" && !Array.isArray(item);
  const textOrNull = (item: unknown) => item === null || typeof item === "string";
  const among = (list: readonly string[], item: unknown) => typeof item === "string" && list.includes(item);
  if (!record(value) || typeof value.saved !== "boolean" || typeof value.met !== "boolean") return false;
  if (typeof value.native !== "boolean" || !textOrNull(value.measurementError) || !Array.isArray(value.checks)) return false;
  // The card the checks are of: the saved Apple card, exactly when the answer says one is saved.
  if (typeof value.cardChanged !== "boolean" || value.saved !== (value.card !== null)) return false;
  if (value.card !== null && !(record(value.card) && value.card.provider === "apple_fm" && isSavedConfigList([value.card]))) return false;
  const checks: unknown[] = value.checks;
  return (
    checks.length === APPLE_CHECK_NAMES.length &&
    checks.every(
      (check, index) =>
        record(check) &&
        check.name === APPLE_CHECK_NAMES[index] &&
        among(APPLE_CHECK_STATES, check.state) &&
        among(APPLE_CHECK_CODES, check.code) &&
        textOrNull(check.value) &&
        textOrNull(check.source) &&
        textOrNull(check.measuredAt)
    )
  );
}

/** The three checks as the saved Apple card stands. Reads only; nothing is sent to fm serve. */
export function getAppleRequirements(signal?: AbortSignal): Promise<unknown> {
  return apiRequest<unknown>("/system/ai/apple/requirements", { signal });
}

/** Which saved Apple card a check is for: the card as the page holds it. */
export interface AppleCheckRequest {
  card: Pick<SavedConfig, "baseUrl" | "model" | "hostReach" | "updatedAt">;
  /** Measure only while that card has no measurement that counts: what a Save asks for. */
  onlyUnmeasured: boolean;
}

/** Check requirements: the backend reads the version and chip again and, when both pass, measures
 *  the window through fm serve with made-up words and keeps the verdict on the saved card. Three
 *  requests, five when fm serve refuses the largest, so it can take a minute. Only the card the
 *  page names is measured: when the server holds another, or none, it sends fm serve nothing and
 *  says so (`cardChanged`). The answer is the card as it is saved when the check ends, which is
 *  what the next read returns. */
export function checkAppleRequirements(body: AppleCheckRequest): Promise<unknown> {
  return apiRequest<unknown>("/system/ai/apple/requirements/check", { method: "POST", json: body });
}

export interface OllamaPolicy {
  preferences: string[];
  fallback: string | null;
}
export interface Selection {
  model: string | null;
  reason: string;
  loaded: string[];
  installed: string[];
}
export function previewSelection(body: ModelsRequest & { model: string; ollamaPolicy: OllamaPolicy }) {
  return apiRequest<Selection>("/system/ai/ollama/preview", { method: "POST", json: body });
}
