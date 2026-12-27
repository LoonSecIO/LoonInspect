import { Heading } from "@/components/Heading";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { apiRequest, ApiError } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";

interface Access {
  enabled: boolean;
  credentialPresent: boolean;
  state: string;
  updatesUntil: string | null;
  lastAttemptAt: string | null;
  lastRefreshAt: string | null;
  sourceAsOf: string | null;
  selectedCorpus: string | null;
  error: string | null;
}

/** `stale` changes when something outside the panel may have changed what it shows (#1396). On the Data
 *  sharing page that is an exchange sent from the controls above it, which can acquire and select another
 *  corpus: the panel reads its status again, and what is typed in it stays. On a page of its own it read
 *  afresh each time the page was opened, and that was enough.
 *
 *  A read and an operation never cross. A read waits while an operation is out, and is made once it has
 *  settled: asked sooner, it could be answered from before the operation and be taken for the newer of the
 *  two. An operation started while a read is out makes that read's answer an old one, and it is dropped. */
export function IntelligenceAccess({ canWrite, stale }: { canWrite: boolean; stale?: unknown }) {
  const { t, locale } = useLocale();
  const copy = t.intelligence;
  const [access, setAccess] = useState<Access | null>(null);
  const [secret, setSecret] = useState("");
  // Two sentences, kept apart. A read that failed is taken back by the next read that succeeds. An
  // operation that failed stays until the next operation: a read after it says nothing about it.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // The read in force: a read answers only while its number is still this one.
  const asked = useRef(0);
  // An operation is out, and whether a read was wanted while it was. `settled` counts the operations that
  // ended owing one, and is what has the read made then.
  const acting = useRef(false);
  const owed = useRef(false);
  const [settled, setSettled] = useState(0);
  useEffect(() => {
    if (acting.current) {
      owed.current = true;
      return;
    }
    const mine = (asked.current += 1);
    let active = true;
    apiRequest<Access>("/system/intelligence").then((value) => {
      if (!active || mine !== asked.current) return;
      setAccess(value);
      setLoadError(null);
    }).catch(() => { if (active && mine === asked.current) setLoadError(copy.loadFailed); });
    return () => { active = false; };
  }, [copy.loadFailed, stale, settled]);

  async function perform(action: "activate" | "rotate" | "refresh" | "disconnect") {
    // A read still out was asked before this, and its answer is no longer the newest.
    asked.current += 1;
    acting.current = true;
    setBusy(true);
    setActionError(null);
    const activation = secret;
    setSecret("");
    try {
      const answer = await apiRequest<Access>(`/system/intelligence/${action}`, {
        method: "POST", ...(action === "activate" ? { json: { secret: activation } } : {})
      });
      setAccess(answer);
      setLoadError(null);
    } catch (caught) {
      setActionError(caught instanceof ApiError ? caught.detail ?? copy.failed : copy.failed);
    } finally {
      acting.current = false;
      setBusy(false);
      if (owed.current) {
        owed.current = false;
        setSettled((count) => count + 1);
      }
    }
  }
  // A failed read is visible. A disabled preview adds no product control: its page says
  // why in one sentence rather than drawing an empty panel (#622).
  if (!access) return loadError ? <p role="alert">{loadError}</p> : null;
  if (!access.enabled) return <p className="text-sm text-muted-foreground">{copy.notEnabled}</p>;
  const displayTime = (value: string | null) => value ? new Date(value).toLocaleString(locale) : copy.none;
  const state = copy.states[access.state as keyof typeof copy.states] ?? copy.states.unknown;
  return <section className="space-y-3 rounded-md border p-4" aria-label={copy.paidTitle}>
    <Heading level={2} className="font-semibold">{copy.paidTitle}</Heading>
    <p className="text-sm text-muted-foreground">{copy.description}</p>
    <dl className="grid grid-cols-2 gap-2 text-sm">
      <dt>{copy.state}</dt><dd>{state}</dd>
      <dt>{copy.credential}</dt><dd>{access.credentialPresent ? copy.present : copy.none}</dd>
      <dt>{copy.until}</dt><dd>{displayTime(access.updatesUntil)}</dd>
      <dt>{copy.attempt}</dt><dd>{displayTime(access.lastAttemptAt)}</dd>
      <dt>{copy.refresh}</dt><dd>{displayTime(access.lastRefreshAt)}</dd>
      <dt>{copy.source}</dt><dd>{displayTime(access.sourceAsOf)}</dd>
      <dt>{copy.selected}</dt><dd className="break-all">{access.selectedCorpus ?? copy.none}</dd>
    </dl>
    <p className="text-sm text-muted-foreground">{copy.freshness}</p>
    <p className="text-sm text-muted-foreground">{copy.disclosure}</p>
    {(actionError || loadError || access.error) && (
      <p role="alert" className="text-sm text-destructive">{actionError || loadError || access.error}</p>
    )}
    {canWrite && <>
      <label className="block text-sm" htmlFor="intelligence-activation">{copy.activation}</label>
      <input id="intelligence-activation" type="password" autoComplete="off" value={secret}
        onChange={(event) => setSecret(event.target.value)} disabled={busy}
        className="w-full rounded-md border bg-background px-3 py-2" />
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy || !secret} onClick={() => void perform("activate")}>{copy.activate}</Button>
        <Button variant="outline" disabled={busy || !access.credentialPresent}
          onClick={() => void perform("refresh")}>{copy.refreshNow}</Button>
        <Button variant="outline" disabled={busy || !access.credentialPresent}
          onClick={() => void perform("rotate")}>{copy.rotate}</Button>
        <Button variant="outline" disabled={busy || !access.credentialPresent}
          onClick={() => void perform("disconnect")}>{copy.disconnect}</Button>
      </div>
      <p className="text-xs text-muted-foreground">{copy.recovery}</p>
    </>}
  </section>;
}
