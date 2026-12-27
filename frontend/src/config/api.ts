import { env } from "@/config/env";

/** Carries the HTTP status so callers can tell 401 from 403 from 429 — the previous
 *  generic throw made every failure look the same to the UI. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string | null;
  /** The error body as it was read, or null when it was not JSON. Most callers want `detail`
   *  alone; a route that answers a refusal with more beside it (the patch-policy walk's `reason`
   *  and `facts`, #614) is read from here. */
  readonly body: unknown;

  constructor(status: number, detail: string | null, body: unknown = null) {
    super(detail ?? `API request failed: ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.body = body;
  }
}

/**
 * The server answered — `status` is what it answered — but its body could not be read: cut
 * off mid-stream, or not JSON. A body cut off mid-stream rejects with a TypeError, the
 * class fetch also uses for a request that never got an answer, so a caller that told
 * those apart reported a server that did answer as one that did not. This class is the
 * answered-but-unreadable case under its own name.
 *
 * Deliberately neither an ApiError nor a TypeError. The Prompt bar's reads are the only
 * callers that test for TypeError (`failureReason`, `askFailureText` in
 * features/changes/prompt.ts), and they read this as unreadable; every other caller tests
 * for ApiError alone or for nothing, so to them it reads exactly as the TypeError or
 * SyntaxError it replaces did.
 */
export class ApiBodyError extends Error {
  readonly status: number;

  constructor(status: number, cause: unknown) {
    super(`API response ${status} could not be read`, { cause });
    this.name = "ApiBodyError";
    this.status = status;
  }
}

type ApiRequestOptions = RequestInit & {
  json?: unknown;
  onResponseHeaders?: (headers: Headers) => void;
  responseType?: "json" | "blob";
};

// An abort is the caller's own doing, whenever it lands; it reaches the caller as it came.
const isAbort = (error: unknown): boolean =>
  typeof error === "object" && error !== null && (error as { name?: unknown }).name === "AbortError";

const CSRF_COOKIE = "loon_csrf";
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

let onUnauthorized: (() => void) | null = null;

/** Registered by the auth store so a 401 anywhere in the app drops the session state,
 *  without this module having to import the store and create a cycle. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

function readCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

/** A mark of the session the browser holds right now, for work that must not go on under another
 *  one: the server issues the CSRF token with a session and keeps it for that session's life, and
 *  every tab of the browser reads the same cookie. Null when signed out. It is compared, never sent. */
export function sessionMark(): string | null {
  return readCookie(CSRF_COOKIE);
}

export async function apiRequest<TResponse>(
  path: string,
  options: ApiRequestOptions = {}
): Promise<TResponse> {
  const { json, headers, onResponseHeaders, responseType = "json", method = "GET", ...requestOptions } = options;

  const requestHeaders: Record<string, string> = {
    "Content-Type": "application/json",
    ...(headers as Record<string, string> | undefined)
  };

  // The server only enforces CSRF on cookie-authenticated mutations. Sending the
  // header on every unsafe method is simpler than tracking which routes are public,
  // and harmless where it isn't checked.
  if (!SAFE_METHODS.has(method.toUpperCase())) {
    const csrfToken = readCookie(CSRF_COOKIE);
    if (csrfToken) requestHeaders["X-CSRF-Token"] = csrfToken;
  }

  const response = await fetch(`${env.apiBaseUrl}${path}`, {
    ...requestOptions,
    method,
    headers: requestHeaders,
    body: json === undefined ? requestOptions.body : JSON.stringify(json),
    credentials: "include"
  });

  if (!response.ok) {
    let detail: string | null = null;
    let read: unknown = null;
    try {
      const body = await response.json();
      read = body;
      if (body && typeof body.detail === "string") {
        detail = body.detail;
      } else if (Array.isArray(body?.detail)) {
        // FastAPI reports request validation failures as a list of
        // {loc, msg, type} objects rather than a string. Without this branch every
        // 422 arrives with a null detail, leaving callers nothing to show but a
        // guess at which field was actually rejected.
        const messages = body.detail
          .map((item: unknown) =>
            item && typeof (item as { msg?: unknown }).msg === "string"
              ? (item as { msg: string }).msg
              : null
          )
          .filter((msg: string | null): msg is string => msg !== null);
        if (messages.length > 0) detail = messages.join(" ");
      }
    } catch {
      // Non-JSON error body; the status alone is enough to act on.
    }

    // A rejected login is a 401 too, but it means "those credentials are wrong", not
    // "your session ended" — routing it through the global handler would be wrong.
    if (response.status === 401 && onUnauthorized && !path.startsWith("/auth/")) {
      onUnauthorized();
    }

    throw new ApiError(response.status, detail, read);
  }

  onResponseHeaders?.(response.headers);
  if (response.status === 204) {
    return undefined as TResponse;
  }

  try {
    if (responseType === "blob") return await response.blob() as TResponse;
    return (await response.json()) as TResponse;
  } catch (error) {
    if (isAbort(error)) throw error;
    throw new ApiBodyError(response.status, error);
  }
}
