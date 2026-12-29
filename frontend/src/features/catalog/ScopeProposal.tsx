import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { apiRequest, ApiError } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";
import { readScope, type DeviceScope } from "./deviceScope";
import { planCopy, word } from "./planCopy";
import { scopeEditorCopy } from "./scopeEditorCopy";
import { scopeInput } from "./ScopeGroupEditor";

type AIStatus = { available: boolean; reason: string | null; providers: { provider: string; model: string }[] };
type Proposal = { outcome: "proposed" | "unsupported" | "unusable"; scope: DeviceScope | null; detail: string;
  matchedDevices?: number; warnings: string[]; provider: string; model: string; reportedModel?: string };

export function ScopeProposal({ scope, onLoad }: { scope: DeviceScope; onLoad: (scope: DeviceScope, button: HTMLButtonElement) => void }) {
  const { locale } = useLocale();
  const c = scopeEditorCopy[locale].propose;
  const plan = planCopy[locale];
  const [status, setStatus] = useState<AIStatus>();
  const [question, setQuestion] = useState("");
  const [provider, setProvider] = useState("");
  const [proposal, setProposal] = useState<Proposal>();
  const [busy, setBusy] = useState(false);
  // Held as a name or as the server's own detail, so a language switch says the page's sentence again.
  const [error, setError] = useState<"unread" | { detail: string } | "">("");
  const [reload, setReload] = useState(0);
  const [statusInput, setStatusInput] = useState(reload);
  if (statusInput !== reload) { setStatusInput(reload); setStatus(undefined); }
  const request = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<AIStatus>("/application-patch-plans/ai-status", { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setStatus(value); })
      .catch(() => { if (!controller.signal.aborted) setStatus({ available: false, reason: "unreachable", providers: [] }); });
    return () => controller.abort();
  }, [reload]);
  useEffect(() => () => request.current?.abort(), []);
  async function propose() {
    if (request.current || !question.trim()) return;
    const controller = new AbortController(); request.current = controller;
    setBusy(true); setError(""); setProposal(undefined);
    try {
      const result = await apiRequest<Proposal>("/application-patch-plans/propose-scope", {
        method: "POST", signal: controller.signal, json: { question, scope, provider: provider || status?.providers[0]?.provider || null },
      });
      if (controller.signal.aborted) return;
      if (result.scope && !readScope(JSON.stringify(result.scope))) throw new Error("invalid");
      setProposal(result);
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof ApiError && e.detail ? { detail: e.detail } : "unread");
    } finally { request.current = null; if (!controller.signal.aborted) setBusy(false); }
  }
  return <details className="rounded-lg border bg-muted/15 p-3">
    <summary className="cursor-pointer text-sm font-semibold">{c.summary}</summary>
    <div className="mt-3 space-y-3">
      <p className="text-sm text-muted-foreground">{c.help}</p>
      {status?.available ? <>
        <textarea aria-label={c.describe} className={`${scopeInput} w-full`} rows={3} value={question} maxLength={2000}
          placeholder={c.example}
          onChange={e => setQuestion(e.target.value)} />
        <div className="flex flex-wrap items-center gap-2">
          <select className={scopeInput} aria-label={c.provider} value={provider || status.providers[0]?.provider || ""} onChange={e => setProvider(e.target.value)}>
            {status.providers.map(p => <option key={p.provider} value={p.provider}>{p.provider} · {p.model}</option>)}
          </select>
          <Button disabled={busy || !question.trim() || !readScope(JSON.stringify(scope))} onClick={() => void propose()}>{busy ? c.busy : c.go}</Button>
        </div>
        <p className="text-xs text-muted-foreground">{c.sends}</p>
      </> : <p className="text-sm">{!status ? c.checking : status.reason && Object.hasOwn(plan.aiReason, status.reason) ? word(plan.aiReason, status.reason) : `${plan.unavailable}. ${c.checkSettings}`}
        {" "}<Link className="underline" to="/settings/ai">{c.settings}</Link>{" "}<Button size="sm" variant="ghost" onClick={() => setReload(n => n + 1)}>{c.again}</Button>
      </p>}
      {busy && <p role="status" className="text-sm">{c.wait}</p>}
      {error && <p role="alert" className="text-sm text-destructive">{typeof error === "string" ? c[error] : error.detail}</p>}
      {proposal && <div className="space-y-2 rounded-md border bg-background p-3" aria-label={c.result}>
        <p className="text-sm">{proposal.detail}</p>
        {proposal.warnings.map((warning, i) => <p key={i} className="text-sm text-amber-700 dark:text-amber-300">{warning}</p>)}
        {proposal.scope && <>
          {proposal.matchedDevices !== undefined && <p className="text-sm font-medium">{c.matched(proposal.matchedDevices)}</p>}
          <details><summary className="cursor-pointer text-sm">{c.json}</summary><pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-all rounded bg-muted p-3 text-xs">{JSON.stringify(proposal.scope, null, 2)}</pre></details>
          <Button variant="outline" onClick={event => { onLoad(proposal.scope!, event.currentTarget); setProposal(undefined); }}>{c.load}</Button>
        </>}
        <p className="text-xs text-muted-foreground">{proposal.provider} · {proposal.reportedModel || proposal.model} · {c.review}</p>
      </div>}
    </div>
  </details>;
}
