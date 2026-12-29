import { handFocus } from "@/lib/handFocus";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { apiRequest, ApiError } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { useLocale } from "@/i18n/LocaleContext";
import { changeScope, defaultScope, hasManagedRule, readScope, scopeSize, type DeviceScope } from "./deviceScope";
import type { ScopeOptions } from "./patchPlanTypes";
import { ScopeGroupEditor, scopeInput as input } from "./ScopeGroupEditor";
import { scopeEditorCopy, type ScopeEditorCopy } from "./scopeEditorCopy";
import { ScopeProposal } from "./ScopeProposal";

interface BuilderProps {
  value: string;
  onChange: (value: string) => void;
  /** A parent may already be announcing this same server refusal for the active filter. */
  reported?: ReadonlySet<string>;
  retry?: number;
}

/** Only the draft resets with the URL. Keep its keyboard destination and
 * the surrounding disclosure mounted across Apply, Clear and history. */
export function DeviceScopeBuilder(props: BuilderProps) {
  const { t } = useLocale();
  return <section tabIndex={-1} data-device-builder="" aria-label={t.scopeBar.title}
    className="space-y-4 rounded-lg border bg-card p-4 focus-visible:outline-2 focus-visible:outline-primary">
    <ScopeDraft key={props.value} {...props} />
  </section>;
}

function keepPlace(button: HTMLButtonElement) {
  handFocus(button, button.closest<HTMLElement>("[data-device-builder]"));
}

function ScopeDraft({ value, onChange, reported, retry = 0 }: BuilderProps) {
  const user = useAuthStore(s => s.user);
  const { t, locale } = useLocale();
  const c = scopeEditorCopy[locale];
  const storageKey = `looninspect.device-scopes.${user?.tenant?.id}.${user?.id}`;
  const [draft, setDraft] = useState<DeviceScope>(() => readScope(value) ?? defaultScope);
  const [options, setOptions] = useState<ScopeOptions>();
  // A message is held by its name, so a language switch says it again; a refusal's detail is the server's text.
  const [error, setError] = useState<keyof ScopeEditorCopy["errors"] | { detail: string } | "">("");
  const [notice, setNotice] = useState<keyof ScopeEditorCopy["notices"] | "">("");
  const [optionsInput, setOptionsInput] = useState({ value, retry });
  if (optionsInput.value !== value || optionsInput.retry !== retry) {
    setOptionsInput({ value, retry });
    setOptions(undefined);
    setError("");
  }
  const [name, setName] = useState("");
  const [jsonDraft, setJsonDraft] = useState("");
  const [saved, setSaved] = useState<{ name: string; scope: DeviceScope }[]>(() => {
    try {
      const items = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
      return Array.isArray(items) ? items.flatMap(item => {
        const scope = readScope(JSON.stringify(item?.scope));
        return typeof item?.name === "string" && scope ? [{ name: item.name, scope }] : [];
      }).slice(0, 20) : [];
    } catch { return []; }
  });
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<ScopeOptions>(`/application-patch-plans/scope-options?deviceScope=${encodeURIComponent(value)}`, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setOptions(data); })
      .catch(e => { if (!controller.signal.aborted) setError(e instanceof ApiError && e.detail ? { detail: e.detail } : "read"); });
    return () => controller.abort();
  }, [value, retry]);
  const valid = readScope(JSON.stringify(draft));
  const dirty = JSON.stringify(valid) !== JSON.stringify(readScope(value));
  const size = scopeSize(draft);
  function save() {
    const title = name.trim();
    if (!title) { setError("unnamed"); return; }
    if (!valid) { setError("unfinished"); return; }
    const next = [...saved.filter(s => s.name !== title), { name: title, scope: valid }].slice(-20);
    try { localStorage.setItem(storageKey, JSON.stringify(next)); setSaved(next); setName(""); setError(""); setNotice("saved"); }
    catch { setError("storage"); }
  }
  function loadJson() {
    const parsed = readScope(jsonDraft);
    if (!parsed) { setError("json"); return; }
    setDraft(parsed); setError(""); setNotice("json");
  }
  return <>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="font-semibold">{t.scopeBar.title}</h2><p className="text-sm text-muted-foreground">
        {options ? c.matching(options.devices) : c.choose}
      </p></div>
      <label className="grid gap-1 text-xs text-muted-foreground">{c.connection} <select className={input} aria-label={c.connection} value={draft.connectionId ?? ""}
        onChange={e => setDraft({ ...draft, connectionId: e.target.value ? Number(e.target.value) : null })}>
        <option value="">{c.allConnections}</option>{options?.connections.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select></label>
    </div>
    <div className="space-y-2">
      <div role="group" aria-label={c.mode} className="inline-flex flex-wrap gap-1 rounded-lg border p-1">
        {(["advanced_search", "smart_group"] as const).map(mode =>
          <Button key={mode} size="sm" variant={(draft.mode ?? "advanced_search") === mode ? "default" : "ghost"} aria-pressed={(draft.mode ?? "advanced_search") === mode}
            onClick={() => { setDraft({ ...draft, mode }); setNotice(""); }}>{c.modes[mode]}</Button>)}
      </div>
      <p className="text-xs text-muted-foreground">{c.modeNote[draft.mode ?? "advanced_search"]}</p>
      {draft.mode === "smart_group" && hasManagedRule(draft) && <p role="alert" className="text-sm text-amber-700 dark:text-amber-300">{c.managedInSmart}</p>}
    </div>
    <ScopeGroupEditor mode={draft.mode} group={draft} connectionId={draft.connectionId} options={options} size={size}
      onChange={(path, change) => { setDraft(current => changeScope(current, path, change)); setNotice(""); }} />
    <datalist id="patch-scope-attributes">{options?.attributes.map(a => <option key={`${a.id}:${a.name}`} value={a.name}>{a.id}</option>)}</datalist>
    <div className="flex flex-wrap items-center gap-2 border-t pt-3">
      <Button disabled={!valid} onClick={event => { if (valid) { keepPlace(event.currentTarget); onChange(JSON.stringify(valid)); } }}>{c.apply}</Button>
      <Button variant="ghost" onClick={event => { keepPlace(event.currentTarget); setDraft(defaultScope); onChange(JSON.stringify(defaultScope)); }}>{c.clear}</Button>
      <span className="text-xs text-muted-foreground">{c.size(size.conditions, size.groups, dirty)}</span>
    </div>
    {!valid && <p role="status" className="text-sm text-amber-700 dark:text-amber-300">{c.incomplete}</p>}
    <ScopeProposal key={JSON.stringify(draft)} scope={draft} onLoad={(scope, button) => { keepPlace(button); setDraft(scope); setError(""); setNotice("proposal"); }} />
    <details className="rounded-lg border p-3"><summary className="cursor-pointer text-sm font-medium">{c.json}</summary>
      <div className="mt-3 space-y-3">
        <div className="flex flex-wrap gap-2">
          <input className={input} aria-label={c.name} placeholder={c.namePlaceholder} value={name} maxLength={80} onChange={e => setName(e.target.value)} />
          <Button variant="outline" disabled={!valid} onClick={save}>{c.save}</Button>
          {saved.length > 0 && <select className={input} aria-label={c.saved} value="" onChange={e => { const item = saved[Number(e.target.value)]; if (item) { setDraft(item.scope); setNotice("loaded"); } }}>
            <option value="">{c.savedHere}</option>{saved.map((s, i) => <option key={s.name} value={i}>{s.name}</option>)}
          </select>}
        </div>
        <textarea aria-label={c.currentJson} className={`${input} max-h-72 w-full font-mono text-xs`} rows={8} readOnly value={JSON.stringify(draft, null, 2)} />
        <Button size="sm" variant="outline" onClick={() => { (navigator.clipboard ? navigator.clipboard.writeText(JSON.stringify(draft, null, 2)) : Promise.reject()).then(() => setNotice("copied")).catch(() => setError("clipboard")); }}>{c.copyJson}</Button>
        <label className="grid gap-1 text-sm">{c.importJson}<textarea aria-label={c.importJson} className={`${input} w-full font-mono text-xs`} rows={3} maxLength={12000} value={jsonDraft} onChange={e => setJsonDraft(e.target.value)} /></label>
        <Button size="sm" variant="outline" disabled={!jsonDraft.trim()} onClick={loadJson}>{c.loadJson}</Button>
      </div>
    </details>
    <p className="text-xs text-muted-foreground">{c.brackets}</p>
    {notice && <p role="status" className="text-sm">{c.notices[notice]}</p>}
    {error && (typeof error === "string" || !reported?.has(error.detail)) && <p role="alert" className="text-sm text-destructive">{typeof error === "string" ? c.errors[error] : error.detail}</p>}
  </>;
}
