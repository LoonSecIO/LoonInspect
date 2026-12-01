import { useEffect, useLayoutEffect, useRef, useState, type PropsWithChildren } from "react";
import { Link, useLocation } from "react-router";
import { ApiError, apiRequest } from "@/config/api";
import { useAuthStore, useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { defaultScope, readScope, scopeJson } from "@/features/catalog/deviceScope";
import { providerLabel } from "@/features/changes/prompt";
import { holdModal } from "@/hooks/useModal";
import { useLocale } from "@/i18n/LocaleContext";
import { ExplainMenuProvider } from "./ExplainMenu";
import type { ExplainTarget } from "./useExplainable";

type Reference = { target: "change" | "attribute" | "group"; key: string };
type Fact = { kind: string; label: string; value: string; reference: Reference | null };
type Words = ReturnType<typeof useLocale>["t"]["explain"];
type Answer = { facts: Fact[]; summary: string | null; inference: string | null; provider: string | null; model: string | null;
  omittedSources: ("inventory" | "change_log" | "definitions")[]; omittedFacts: number | null; reason: keyof Words["reason"] | null };
type Click = { target: ExplainTarget; opener: HTMLElement; scope: string | null; controller: AbortController; answer?: Answer; error?: keyof Words["error"] };

function destination(ref: Reference | null, scope: string | null) {
  if (!ref || (scope !== null && !readScope(scope))) return null;
  const query = new URLSearchParams();
  if (scope !== null || ref.target !== "change") query.set("deviceScope", scope ?? scopeJson(defaultScope));
  if (ref.target === "change" && /^[1-9]\d*$/.test(ref.key)) {
    query.set("changeId", ref.key);
    return "/devices/changes?" + query;
  }
  if (/[/\p{Surrogate}]|%2f/iu.test(ref.key)) return null;
  if (ref.target === "attribute" && ref.key !== "." && ref.key !== "..") return "/devices/attributes/" + encodeURIComponent(ref.key) + "?" + query;
  const group = /^group:([1-9]\d*):([\s\S]+)$/.exec(ref.key);
  return ref.target === "group" && group && ![".", ".."].includes(group[2])
    ? "/devices/groups/" + group[1] + "/" + encodeURIComponent(group[2]) + "?" + query : null;
}

export function ExplainPanelProvider({ children }: PropsWithChildren) {
  const location = useLocation();
  const account = useAuthStore(state => JSON.stringify([state.user?.id, state.user?.tenant?.id]));
  const readable = useHasPermission(PERMISSIONS.DEVICE_READ);
  const [available, setAvailable] = useState(false);
  const [click, setClick] = useState<Click | null>(null);
  const active = useRef<AbortController | null>(null);
  const context = JSON.stringify([account, readable, location.key]);
  const [previous, setPrevious] = useState(context);
  if (previous !== context) {
    setPrevious(context);
    setClick(null);
    setAvailable(false);
  }
  function close() {
    active.current?.abort();
    active.current = null;
    setClick(null);
  }
  useLayoutEffect(() => () => active.current?.abort(), [context]);
  useEffect(() => {
    const controller = new AbortController();
    if (readable) void apiRequest<{ available: boolean }>("/explain/status", { signal: controller.signal })
      .then(status => { if (!controller.signal.aborted) setAvailable(status.available); }).catch(() => {});
    return () => controller.abort();
  }, [account, readable, location.key]);
  async function ask(target: ExplainTarget, opener: HTMLElement) {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    const pageScope = new URLSearchParams(location.search).get("deviceScope");
    const scope = target.deviceScope ?? pageScope;
    const next = { target, opener, controller, scope };
    setClick(next);
    try {
      if (!readable) throw new ApiError(403, null);
      if (!["change", "attribute_value", "group_membership"].includes(target.kind) ||
          (pageScope !== null && !readScope(pageScope)) || (target.deviceScope !== undefined && !readScope(target.deviceScope))) {
        throw new ApiError(422, null);
      }
      const json = target.kind === "change" ? target : { ...target, deviceScope: scope === null ? defaultScope : JSON.parse(scope) };
      const answer = await apiRequest<Answer>("/explain", { method: "POST", json, signal: controller.signal });
      if (!controller.signal.aborted) setClick({ ...next, answer });
    } catch (error) {
      const status = error instanceof ApiError ? error.status : 0;
      const code = ([401, 403, 404, 408, 422, 499, 503] as const).find(code => code === status) ?? 0;
      if (!controller.signal.aborted) setClick({ ...next, error: code === 503 && error instanceof ApiError &&
        error.detail === "Explain could not verify current access. Check the session and retry." ? "access" : code });
    }
  }
  return <ExplainMenuProvider aiAvailable={available} onExplain={ask} contextKey={context}>{children}
    {click && <Panel click={click} close={close} />}
  </ExplainMenuProvider>;
}

function Panel({ click, close }: { click: Click; close: () => void }) {
  const { t } = useLocale();
  const w = t.explain;
  const { answer, target, opener, controller } = click;
  const dialog = useRef<HTMLElement>(null);
  const closer = useRef(close);
  useLayoutEffect(() => { closer.current = close; });
  useLayoutEffect(() => holdModal(document, { container: dialog, trigger: { current: opener }, onClose: () => closer.current() }), [opener, controller]);
  const write = useHasPermission(PERMISSIONS.SYSTEM_WRITE);
  const read = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const flags = useHasPermission(PERMISSIONS.FEATURE_FLAG_WRITE);
  const reason = answer?.reason;
  const settings = reason === "flag_off" && flags ? "/settings/feature-flags" : read && write &&
    (reason === "consent_off" ? "/settings/data-sharing" : ["no_provider", "setting_off", "inventory_disabled", "change_log_disabled", "context_window_unknown"].includes(reason ?? "") && "/settings/ai");
  const provenance = answer && [providerLabel(answer.provider ?? "", t.ai.providerLabels), answer.model].filter(Boolean).join(" / ");
  const omitted = answer?.facts.filter(f => f.kind === "script_status" || f.kind === "privacy") ?? [];
  function factText(fact: Fact) {
    if ((fact.kind === "privacy" || fact.kind === "script_status") && Object.hasOwn(w.withheld, fact.value))
      return w.withheld[fact.value as keyof typeof w.withheld];
    return fact.value;
  }
  const definitions = new Set(answer?.facts.filter(f => f.kind === "definition_change" && f.reference?.target === "change").map(f => f.reference!.key));
  const kind = target.kind as keyof typeof w.subject;
  // Spike #1076: a reader's lead sentences are the first view, each named source follows them,
  // and every other fact waits behind a closed disclosure. An answer without a lead is unchanged.
  const lead = answer?.facts.filter(f => f.kind === "lead") ?? [];
  const evidence = answer?.facts.filter(f => f.kind !== "lead") ?? [];
  const description = evidence.find(f => f.kind === "description")?.value;
  const facts = <dl>{evidence.map((fact, i) => {
    const scopedDefinition = click.scope !== null && fact.reference?.target === "change" && definitions.has(fact.reference.key);
    const to = scopedDefinition ? null : destination(fact.reference, click.scope);
    return <div key={i} className="mb-2"><dt className="font-medium">{to ? <Link className="underline" to={to}>{fact.label}</Link> : fact.label}</dt><dd>{factText(fact)}</dd></div>;
  })}</dl>;
  return <div className="fixed inset-0 z-50 flex justify-end bg-black/40">
    <aside ref={dialog} role="dialog" aria-modal="true" aria-labelledby="explain-title"
      className="h-full w-full max-w-lg space-y-4 overflow-y-auto border-l bg-background p-5 text-foreground shadow-lg [overflow-wrap:anywhere]">
      <header className="flex items-start justify-between gap-3"><h2 id="explain-title" className="text-lg font-semibold">{w.subject[kind]} {target.subject.changeId ?? target.subject.deviceId} {target.subject.key}</h2>
        <button onClick={close}>{w.close}</button></header>
      {click.error !== undefined ? <p role="alert">{w.error[click.error]}</p> : !answer ? <p role="status">{w.loading}</p> : <>
        {lead.length > 0 ? <>
          <section aria-labelledby="explain-lead" className="space-y-2">
            <h3 id="explain-lead" className="font-semibold">{w.lead}</h3>
            <p>{lead.map(fact => fact.value).join(" ")}</p>
            <ul className="text-sm">{lead.filter((fact, i) => lead.findIndex(f => f.label === fact.label) === i).map((fact, i) => {
              const to = destination(fact.reference, click.scope);
              return <li key={i}>{to ? <Link className="underline" to={to}>{fact.label}</Link> : fact.label}
                {fact.reference?.target === "attribute" && description ? ": " + description : ""}</li>;
            })}</ul>
          </section>
          <details><summary className="cursor-pointer font-semibold">{w.evidence} ({evidence.length})</summary>{facts}</details>
        </> : <>
          <h3 className="font-semibold">{w.verified}</h3>
          {answer.facts.length === 0 && <p>{w.empty}</p>}
          {facts}
        </>}
        {click.scope !== null && definitions.size > 0 && <p>{w.scopedDefinition}</p>}
        {(answer.summary || answer.inference) && <p role="note" className="rounded border border-amber-500/60 p-3 text-sm">{w.qualityWarning}</p>}
        {answer.summary && <section className="rounded border p-3"><h3>{w.summary} · {provenance}</h3><p>{answer.summary}</p></section>}
        {answer.inference && <section className="rounded border border-dashed p-3"><h3>{w.guess} · {provenance}</h3><p>{answer.inference}</p></section>}
        {reason && <p>{w.reason[reason]} {settings && <Link className="underline" to={settings}>{t.nav.settings}</Link>}</p>}
        {(omitted.length > 0 || answer.omittedSources.length > 0 || !!answer.omittedFacts) && <section><h3>{w.omissions}</h3><ul>
          {answer.omittedSources.map(source => <li key={source}>{w.sources[source]}</li>)}
          {omitted.map((fact, i) => <li key={i}>{factText(fact)}</li>)}
          {!!answer.omittedFacts && <li>{w.budget} {answer.omittedFacts}</li>}
        </ul></section>}
      </>}
    </aside></div>;
}
