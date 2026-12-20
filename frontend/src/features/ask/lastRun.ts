// The one thing the Ask page keeps in the browser (#1169): the id of the last question asked from
// it. Never the question, the answer or anything else of a run: those are read from the server
// each time, which gives them only to the person who asked.
//
// The key names the account and the organization, so a second account on this browser, or the
// same person acting for another organization, starts with nothing remembered.
import { isRunId } from "@/features/ask/api";

const key = (accountId: string, organizationId: string) => `ask.lastRun:${accountId}:${organizationId}`;

/** The remembered id, or null. Storage that cannot be read, and anything that is no run id, is nothing. */
export function rememberedRun(accountId: string, organizationId: string): string | null {
  try {
    const held = window.localStorage.getItem(key(accountId, organizationId));
    return isRunId(held) ? held : null;
  } catch {
    return null;
  }
}

/** Storage that cannot be written remembers nothing; the run's address is still the way back. */
export function rememberRun(accountId: string, organizationId: string, runId: string): void {
  if (!isRunId(runId)) return;
  try {
    window.localStorage.setItem(key(accountId, organizationId), runId);
  } catch {
    // Private windows and full storage: the page works without it.
  }
}

/** Forget `runId`, and only it: a newer question asked in another tab stays remembered. */
export function forgetRun(accountId: string, organizationId: string, runId: string): void {
  try {
    if (window.localStorage.getItem(key(accountId, organizationId)) === runId) {
      window.localStorage.removeItem(key(accountId, organizationId));
    }
  } catch {
    // Nothing to forget.
  }
}
