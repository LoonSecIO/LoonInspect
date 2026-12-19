import { useEffect, useRef, useState } from "react";
import { useLocale } from "@/i18n/LocaleContext";
import { planCopy } from "./planCopy";
import { Button } from "@/components/ui/button";
import { apiRequest, ApiError } from "@/config/api";
import { handFocus } from "@/lib/handFocus";
import { readReviewDraft, rememberReviewDraft, forgetReviewDraft, forgetSubmittedReviewDraft, watchReviewDraft } from "./patchPlanDraft";
import type { PatchPlan } from "./patchPlanTypes";

const fields = [
  ["owner", 255], ["window", 500], ["pilot", 2000],
  ["recovery", 2000], ["exceptions", 4000], ["approval", 1000],
] as const;

export function PatchPlanReview({ plan, canWrite, draftKey, onDirty, onSaved }: {
  plan: PatchPlan; canWrite: boolean; draftKey: string; onDirty: (value: boolean) => void; onSaved: (plan: PatchPlan) => void;
}) {
  const { locale } = useLocale();
  const c = planCopy[locale];
  const savedValues = () => Object.fromEntries(fields.map(([key]) => [key, plan.snapshot.operatorReview?.[key] ?? ""]));
  const [restored] = useState(() => canWrite ? readReviewDraft(draftKey) : null);
  const [values, setValues] = useState<Record<string, string>>(() => restored?.values ?? savedValues());
  const [draftRevision, setDraftRevision] = useState(restored?.revision ?? plan.revision);
  const [storageError, setStorageError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dirty, setDirty] = useState(!!restored);
  const conflicted = dirty && draftRevision !== plan.revision;
  // With nothing to save, Save ignores a press and stays focusable, as the pager's buttons
  // do: Discard draft goes with the draft, and leaves the keyboard on Save (#1195).
  const saveButton = useRef<HTMLButtonElement>(null);
  const saveIdle = !dirty || conflicted || busy || plan.researchStatus === "running";
  useEffect(() => { if (restored) watchReviewDraft(draftKey); }, [draftKey, restored]);
  function remember(next: Record<string, string>) {
    setValues(next); setDirty(true); onDirty(true);
    setStorageError(!rememberReviewDraft(draftKey, { revision: draftRevision, values: next }));
  }
  function discard() {
    setStorageError(!forgetReviewDraft(draftKey));
    setValues(savedValues()); setDraftRevision(plan.revision); setDirty(false); onDirty(false);
  }
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  async function save() {
    setBusy(true); setError("");
    const submitted = { revision: draftRevision, values: { ...values } };
    try {
      const result = await apiRequest<PatchPlan>(`/application-patch-plans/${plan.id}`, { method: "PATCH", json: { ...values, revision: plan.revision } });
      const cleared = forgetSubmittedReviewDraft(draftKey, submitted);
      if (!alive.current) return;
      setStorageError(!cleared);
      setDirty(false); onDirty(false); onSaved(result);
    } catch (e) { if (alive.current) setError(e instanceof ApiError && e.detail ? e.detail : c.saveError); }
    finally { if (alive.current) setBusy(false); }
  }
  return <details className="rounded-md border p-4" open={!!restored || undefined}><summary className="cursor-pointer font-medium">{c.review}</summary>
    <p className="my-3 text-sm text-muted-foreground">{c.reviewHelp}</p>
    <div className="grid gap-3 md:grid-cols-2">{fields.map(([key, limit]) => <label key={key} className="grid gap-1 text-sm">{c[key]}
      <textarea className="rounded-md border bg-background p-2" rows={key === "owner" || key === "window" ? 2 : 3} maxLength={limit}
        value={values[key]} disabled={!canWrite || busy || plan.researchStatus === "running"} placeholder={c.none}
        onChange={e => remember({ ...values, [key]: e.target.value })} />
    </label>)}</div>
    {canWrite && <Button ref={saveButton} className="mt-3 aria-disabled:pointer-events-none aria-disabled:opacity-50" aria-disabled={saveIdle || undefined}
      onClick={() => { if (!saveIdle) void save(); }}>{busy ? c.saving : c.save}</Button>}
    {dirty && <p className="mt-2 text-sm" role="status">{c.dirty} {storageError ? c.storageError : c.storage}</p>}
    {conflicted && <p role="alert" className="mt-2 text-sm text-destructive">{c.conflict(draftRevision, plan.revision)}</p>}
    {dirty && <Button className="mt-3 ml-2" variant="ghost" disabled={busy} onClick={event => { if (window.confirm(c.confirm)) { handFocus(event.currentTarget, saveButton.current); discard(); } }}>{c.discard}</Button>}
    {plan.snapshot.operatorReview?.recordedAt && <p className="mt-2 text-sm text-muted-foreground">{c.last} {plan.snapshot.operatorReview.recordedBy} · {new Date(plan.snapshot.operatorReview.recordedAt).toLocaleString(locale)}</p>}
    {error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}
  </details>;
}
