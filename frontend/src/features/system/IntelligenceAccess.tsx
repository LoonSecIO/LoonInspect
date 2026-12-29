import { Heading } from "@/components/Heading";
import { useEffect, useState } from "react";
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

/**
 * The paid-access panel. `sends` is how many exchanges the page it sits on has sent since that page was
 * opened: none on a page that sends none.
 *
 * The status is read once, when the panel is drawn, and after that it changes only with an answer to one
 * of the panel's own operations that holds a status. The server answers a refresh the publisher refused
 * that way too: with the status, the refusal's sentence in it, and a new state where the refusal means
 * one. A request that fails or is refused outright brings no status and leaves the one shown. Nothing
 * else reads: not the language, and not an exchange sent from the page
 * (ruled 2026-12-27, #1396). An exchange that was sent can select another corpus, so from then on the
 * panel says, under its list, that the corpus it shows may be the one before. `sends` counts an exchange
 * whose answer never came as well, since it may have been sent. The panel stops saying so with a status
 * that was asked for after that exchange.
 */
export function IntelligenceAccess({ canWrite, sends = 0 }: { canWrite: boolean; sends?: number }) {
  const { t, locale } = useLocale();
  const copy = t.intelligence;
  const [access, setAccess] = useState<Access | null>(null);
  const [secret, setSecret] = useState("");
  // What went wrong is kept as a fact and worded when it is drawn, so it reads in the language the
  // page is in now: the one read failed, or an operation did, with the server's sentence if it sent one.
  const [loadFailed, setLoadFailed] = useState(false);
  const [failure, setFailure] = useState<{ detail: string | null } | "invalidFile" | null>(null);
  const [busy, setBusy] = useState(false);
  // How many exchanges the page had sent when the status shown was asked for.
  const [askedAfter, setAskedAfter] = useState(sends);
  useEffect(() => {
    let active = true;
    apiRequest<Access>("/system/intelligence").then((value) => {
      if (active) setAccess(value);
    }).catch(() => { if (active) setLoadFailed(true); });
    return () => { active = false; };
  }, []);

  async function perform(action: "activate" | "rotate" | "refresh" | "disconnect") {
    let activation = secret.trim();
    if (action === "activate" && activation.startsWith("{")) {
      // Only the one-time secret leaves this form. The issuer's references stay in the file.
      try {
        const handoff = JSON.parse(activation);
        if (typeof handoff.activation_secret !== "string" || !/^loon_act_[A-Za-z0-9_-]{43}$/.test(handoff.activation_secret)) {
          throw new Error();
        }
        activation = handoff.activation_secret;
      } catch {
        setSecret("");
        setFailure("invalidFile");
        return;
      }
    }
    setBusy(true);
    setFailure(null);
    setSecret("");
    const asked = sends;
    try {
      setAccess(await apiRequest<Access>(`/system/intelligence/${action}`, {
        method: "POST", ...(action === "activate" ? { json: { secret: activation } } : {})
      }));
      setAskedAfter(asked);
    } catch (caught) {
      setFailure({ detail: caught instanceof ApiError ? caught.detail ?? null : null });
    } finally {
      setBusy(false);
    }
  }
  // A failed read is visible. A disabled preview adds no product control: its page says
  // why in one sentence rather than drawing an empty panel (#622).
  if (!access) return loadFailed ? <p role="alert">{copy.loadFailed}</p> : null;
  if (!access.enabled) return <p className="text-sm text-muted-foreground">{copy.notEnabled}</p>;
  const error = failure === "invalidFile" ? copy.invalidFile : failure ? failure.detail ?? copy.failed : null;
  const displayTime = (value: string | null) => value ? new Date(value).toLocaleString(locale) : copy.none;
  const state = copy.states[access.state as keyof typeof copy.states] ?? copy.states.unknown;
  return <section className="space-y-3 rounded-md border p-4" aria-label={copy.paidTitle}>
    <Heading level={2} className="font-semibold">{copy.paidTitle}</Heading>
    <p className="text-sm text-muted-foreground">{copy.description}</p>
    <dl className="grid gap-2 text-sm sm:grid-cols-2 [&_dd]:min-w-0 [&_dd]:break-words [&_dt]:text-muted-foreground">
      <dt>{copy.state}</dt><dd>{state}</dd>
      <dt>{copy.credential}</dt><dd>{access.credentialPresent ? copy.present : copy.none}</dd>
      <dt>{copy.until}</dt><dd>{displayTime(access.updatesUntil)}</dd>
      <dt>{copy.attempt}</dt><dd>{displayTime(access.lastAttemptAt)}</dd>
      <dt>{copy.refresh}</dt><dd>{displayTime(access.lastRefreshAt)}</dd>
      <dt>{copy.source}</dt><dd>{displayTime(access.sourceAsOf)}</dd>
      <dt>{copy.selected}</dt><dd className="break-all">{access.selectedCorpus ?? copy.none}</dd>
    </dl>
    {sends > askedAfter && <p className="text-sm text-amber-700 dark:text-amber-500">{copy.sentSince}</p>}
    <p className="text-sm text-muted-foreground">{copy.freshness}</p>
    <p className="text-sm text-muted-foreground">{copy.disclosure}</p>
    {(error || access.error) && <p role="alert" className="text-sm text-destructive">{error || access.error}</p>}
    {canWrite && <>
      <label className="block text-sm" htmlFor="intelligence-activation">{copy.activation}</label>
      <input id="intelligence-activation" type="password" autoComplete="off" aria-describedby="activation-help" value={secret}
        onChange={(event) => setSecret(event.target.value)} disabled={busy}
        className="w-full rounded-md border bg-background px-3 py-2" />
      <p id="activation-help" className="text-xs text-muted-foreground">{copy.activationHelp}</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy || !secret.trim()} onClick={() => void perform("activate")}>{copy.activate}</Button>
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
