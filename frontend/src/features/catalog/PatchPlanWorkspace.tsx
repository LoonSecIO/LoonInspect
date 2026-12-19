import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { useLocale } from "@/i18n/LocaleContext";
import { PatchRecommendations } from "./PatchRecommendations";
import { planCopy, word } from "./planCopy";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { apiRequest, ApiError } from "@/config/api";
import { handFocus } from "@/lib/handFocus";
import { useAuthStore, useHasPermission } from "@/features/auth/store";
import { readScope, type PatchPlan, type PlanSummary } from "./patchPlanTypes";
import { readReviewDraft, REVIEW_DRAFT_PREFIX } from "./patchPlanDraft";
import { planInventoryHref } from "./patchPlanNavigation";
import { PatchPlanReview } from "./PatchPlanReview";
import type { ApplicationScope } from "@/features/devices/applicationsApi";

const base = "/application-patch-plans";
const input = "rounded-md border border-input bg-background px-3 py-2 text-sm";
type AIStatus = { available: boolean; reason: string | null; providers: { provider: string; model: string }[] };
export type PatchPlanActions = { build: (hashes: string[]) => void };
function failure(e: unknown, fallback: string) { return e instanceof ApiError && e.detail ? e.detail : fallback; }

export function PatchPlanWorkspace({ ref, scope, applicationScope, selected, planId, onOpen, onClear }: {
  ref?: Ref<PatchPlanActions>; scope: string; selected: string[]; planId: string | null;
  onOpen: (id: string) => void; onClear: () => void;
  applicationScope?: ApplicationScope;
}) {
  const { locale } = useLocale();
  const c = planCopy[locale];
  const stamp = (value?: string | null) => value ? new Date(value).toLocaleString(locale) : c.none;
  const user = useAuthStore(state => state.user);
  const canWrite = useHasPermission("patch:plan-write");
  const [plan, setPlan] = useState<PatchPlan>();
  const [plans, setPlans] = useState<PlanSummary[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [ai, setAI] = useState<AIStatus>();
  const [provider, setProvider] = useState("");
  const [useAI, setUseAI] = useState(false);
  const [title, setTitle] = useState(c.defaultTitle);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [reviewState, setReviewState] = useState({ key: "", dirty: false });
  const alive = useRef(true);
  const running = useRef(false);
  const panel = useRef<HTMLElement>(null);
  const saved = useRef<HTMLSelectElement>(null);
  const shown = plan?.id === planId ? plan : undefined;
  const reviewKey = shown ? `${shown.id}:${shown.revision}` : "";
  const draftKey = `${REVIEW_DRAFT_PREFIX}${user?.tenant?.id}.${user?.id}.${planId}`;
  const reviewDirty = reviewState.key === reviewKey && reviewState.dirty;
  if (reviewState.key !== reviewKey) setReviewState({ key: reviewKey, dirty: !!shown && canWrite && !!readReviewDraft(draftKey) });
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<PlanSummary[]>(base, { signal: controller.signal }).then(data => { if (!controller.signal.aborted) setPlans(data); })
      .catch(e => { if (!controller.signal.aborted) setError(failure(e, c.savedError)); });
    apiRequest<AIStatus>(`${base}/ai-status`, { signal: controller.signal }).then(data => { if (!controller.signal.aborted) setAI(data); })
      .catch(() => { if (!controller.signal.aborted) setAI({ available: false, reason: "unreachable", providers: [] }); });
    return () => controller.abort();
  }, [refresh, c]);
  useEffect(() => {
    if (!planId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const poll = () => {
      apiRequest<PatchPlan>(`${base}/${planId}`, { signal: controller.signal }).then(data => {
        if (controller.signal.aborted) return;
        setPlan(data);
        if (data.researchStatus === "running") timer = setTimeout(poll, 2500);
      }).catch(e => { if (!controller.signal.aborted) setError(failure(e, c.readError)); });
    };
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [planId, refresh, c]);
  const build = useCallback(async (hashes: string[]) => {
    const deviceScope = readScope(scope);
    if (!hashes.length || running.current) return;
    if (!deviceScope) {
      setError(c.invalid);
      return;
    }
    if (hashes.length > 50) { setError(c.tooMany); return; }
    running.current = true;
    setBusy(c.building); setError("");
    try {
      const data = await apiRequest<PatchPlan>(base, { method: "POST", json: { scope: deviceScope, appHashes: hashes, title,
        ...(applicationScope ? { applicationScope } : {}) } });
      if (!alive.current) return;
      setPlan(data); onOpen(data.id); setRefresh(n => n + 1);
      panel.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) { if (alive.current) setError(failure(e, c.buildError)); }
    finally { running.current = false; if (alive.current) setBusy(""); }
  }, [scope, applicationScope, title, onOpen, c]);
  useImperativeHandle(ref, () => ({ build: hashes => { void build(hashes); } }), [build]);
  async function investigate() {
    if (!shown || running.current) return;
    running.current = true; setBusy(c.starting); setError("");
    try {
      const data = await apiRequest<PatchPlan>(`${base}/${shown.id}/research`, { method: "POST",
        json: { installomator: true, provider: useAI ? provider || ai?.providers[0]?.provider : null } });
      if (alive.current) { setPlan(data); setRefresh(n => n + 1); }
    } catch (e) { if (alive.current) setError(failure(e, c.startError)); }
    finally { running.current = false; if (alive.current) setBusy(""); }
  }
  async function download() {
    if (!shown || running.current) return;
    running.current = true; setBusy(c.exporting); setError("");
    try {
      const blob = await apiRequest<Blob>(`${base}/${shown.id}/pdf?revision=${shown.revision}`, { responseType: "blob" });
      if (!alive.current) return;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = `patch-plan-${shown.id}-r${shown.revision}.pdf`;
      document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { if (alive.current) setError(failure(e, c.pdfError)); }
    finally { running.current = false; if (alive.current) setBusy(""); }
  }
  return <section ref={panel} className="scroll-mt-[var(--app-chrome-h,4.25rem)] space-y-4 [overflow-wrap:anywhere]" aria-label={c.page}>
    <div className="flex flex-wrap items-center gap-2">
      <select ref={saved} aria-label={c.saved} className={`${input} min-w-0 max-w-full sm:max-w-sm`} value={planId ?? ""} onChange={e => onOpen(e.target.value)}>
        <option value="">{c.open}</option>
        {shown && !plans.some(p => p.id === shown.id) && <option value={shown.id}>{shown.title}</option>}
        {plans.map(p => <option key={p.id} value={p.id}>{p.title} · {stamp(p.createdAt)}</option>)}
      </select>
      <Button variant="ghost" disabled={reviewDirty} onClick={() => { setError(""); setRefresh(n => n + 1); }}>{c.refresh}</Button>
      {shown && <Button className="sm:ml-auto" variant="outline" onClick={() => void download()}
        disabled={!!busy || reviewDirty || shown.researchStatus === "running"}>{c.export}</Button>}
      {shown && <p className="basis-full text-xs text-muted-foreground sm:text-right">{c.pdfOrder}</p>}
    </div>
    {canWrite && selected.length > 0 && <section className="space-y-3 rounded-lg border bg-card p-4">
      <h2>{c.newPlan}</h2>
      <div className="flex flex-wrap items-center gap-2">
        <input aria-label={c.planTitle} className={`${input} min-w-0 flex-auto`} value={title} maxLength={160} onChange={e => setTitle(e.target.value)} />
        <Button className="h-auto min-h-10 whitespace-normal" disabled={!!busy || !title.trim()} onClick={() => void build(selected)}>{c.build(selected.length)}</Button>
        {/* The whole section goes with the selection; the saved-plans select above it stays (#1195). */}
        <Button variant="ghost" onClick={event => { handFocus(event.currentTarget, saved.current); onClear(); }}>{c.clear}</Button>
      </div>
    </section>}
    {busy && <p role="status">{busy}</p>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {!planId && !selected.length && plans.length > 0 && <section className="space-y-2">
      <h2 className="text-lg">{c.recent}</h2>
      <ul className="divide-y rounded-lg border bg-card">{plans.slice(0, 5).map(p => <li key={p.id}>
        <button className="flex w-full flex-wrap items-center justify-between gap-2 p-4 text-left hover:bg-muted" onClick={() => onOpen(p.id)}>
          <span><strong className="block text-primary">{p.title}</strong>
            <span className="text-sm text-muted-foreground">{p.applications.slice(0,3).map(a => a.name).join(", ")}{p.applications.length > 3 && ` +${p.applications.length - 3}`}</span>
          </span>
          <span className="text-sm">{stamp(p.createdAt)}</span>
        </button>
      </li>)}</ul>
    </section>}
    {planId && !shown && !error && <p role="status">{c.loading}</p>}
    {shown && <div className="space-y-5">
      <header className="space-y-2 border-l-4 border-primary pl-4">
        <p className="text-sm text-muted-foreground">{shown.snapshot.organization} · {c.revision} {shown.revision} · {shown.snapshot.status}</p>
        <h2 className="text-2xl">{shown.title}</h2>
        <p className="text-sm">{c.appsOn(shown.snapshot.applications.length, shown.snapshot.applicationDevices, shown.snapshot.scopedDevices)} · {c.asOf} {stamp(shown.snapshot.asOf)}</p>
        <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
          <details className="min-w-0">
            <summary className="cursor-pointer font-medium">{c.scope}</summary>
            <ul className="my-2 list-disc pl-5">{shown.snapshot.scopeDescription.map((s,i) => <li key={i} className="whitespace-pre-wrap">{s}</li>)}</ul>
            {shown.snapshot.applicationScopeDescription && <p>{c.apps} · {shown.snapshot.applicationScopeDescription.join(" · ")}</p>}
            {shown.snapshot.sources.map(s => <p key={s.connectionId} className="mt-2">{s.mdm} · {s.name} · {c.macs(s.devices)} · {c.inventoryDates} {stamp(s.oldestInventoryAt)} – {stamp(s.newestInventoryAt)} · {c.datesMissing} {s.unknownInventoryDates}</p>)}
          </details>
          <Link className="text-primary underline" to={planInventoryHref(shown)}>{c.inventory}</Link>
        </div>
      </header>
      <PatchRecommendations key={shown.id} plan={shown} />
      <PatchPlanReview key={reviewKey} plan={shown} canWrite={canWrite} draftKey={draftKey}
        onDirty={dirty => setReviewState({ key: reviewKey, dirty })} onSaved={setPlan} />
      <section className="space-y-3 rounded-lg border p-4 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2>{c.researchLabel}</h2>
          {canWrite && <Button className="h-auto min-h-10 whitespace-normal" variant="outline" disabled={!!busy || reviewDirty || shown.researchStatus === "running"}
            onClick={() => void investigate()}>{c.research}</Button>}
        </div>
        <p role="status">{[word(c.researchStatus, shown.researchStatus), shown.research?.detail].filter(Boolean).join(" · ")}</p>
        {canWrite && <>
          <p className="text-muted-foreground">{c.aiHelp}</p>
          <div className="flex flex-wrap items-center gap-3">
            {ai?.available ? <><label className="flex items-center gap-2"><input type="checkbox" checked={useAI} onChange={e => setUseAI(e.target.checked)} />{c.ai}</label>
              <select aria-label={c.provider} className={`${input} max-w-full`} value={provider || ai.providers[0]?.provider || ""} onChange={e => setProvider(e.target.value)}>
                {ai.providers.map(p => <option key={p.provider} value={p.provider}>{p.provider} · {p.model}</option>)}
              </select></> : <span>{!ai ? c.checking : ai.reason && Object.hasOwn(c.aiReason, ai.reason) ? word(c.aiReason, ai.reason)
                : [c.unavailable, ai.reason?.replaceAll("_", " ")].filter(Boolean).join(" · ")}</span>}
            <Link to="/settings/ai" className="underline">{c.settings}</Link>
          </div>
        </>}
        {shown.research?.ai && <p>{[shown.research.ai.provider, shown.research.ai.reportedModel || shown.research.ai.requestedModel, shown.research.ai.detail]
          .filter(Boolean).join(" · ")}</p>}
      </section>
      <details className="text-sm text-muted-foreground">
        <summary className="cursor-pointer">{c.limits}</summary>
        <p>{c.preparedBy(shown.createdBy, stamp(shown.createdAt))}</p>
        {shown.snapshot.vulnerabilitySource && <p>{shown.snapshot.vulnerabilitySource.asOf
          ? c.vulnSource(stamp(shown.snapshot.vulnerabilitySource.asOf), shown.snapshot.vulnerabilitySource.release ?? c.unknown)
          : c.assessmentReason.off}</p>}
        <ul className="list-disc p-4">{shown.snapshot.limitations.map(l => <li key={l}>{l}</li>)}</ul>
        <p className="break-all font-mono text-xs">SHA-256 · {shown.sha256}</p>
      </details>
    </div>}
  </section>;
}
