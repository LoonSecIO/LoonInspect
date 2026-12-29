import { Fragment, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { focusScope, useUnitOptions, type useDeviceScopeBar } from "./useDeviceScopeBar";
import { inventoryCopy } from "./inventoryCopy";
import { Button } from "@/components/ui/button";
import { ScopeRuleEditor } from "@/features/catalog/ScopeGroupEditor";
import { changeScope, defaultScope, isScopeGroup, isUnitField, newRule, scopeSize, type DeviceScope, type ScopeGroup, type ScopeRule } from "@/features/catalog/deviceScope";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";

/** The URL keys reset drafts on Back and Forward. Keep a labelled keyboard
 * destination outside that key, even when a record reloads or redirects. */
export function ScopeBoundary({ children }: { children: ReactNode }) {
  const { t } = useLocale();
  return <div role="group" tabIndex={-1} aria-label={t.scopeBar.title} data-scope-boundary=""
    className="focus-visible:outline-2 focus-visible:outline-primary">{children}</div>;
}

export function ScopeBar({ filter, total }: { filter: ReturnType<typeof useDeviceScopeBar>; total: number | null }) {
  const { t: { scopeBar: words }, locale } = useLocale();
  const { scope, setScope, withRule } = filter;
  const [draft, setDraft] = useState<ScopeRule | null>(null);
  const bar = useRef<HTMLElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const editing = draft !== null;
  useLayoutEffect(() => {
    const box = bar.current;
    if (box && document.activeElement === box) {
      (editing ? box.querySelector("select") : add.current)?.focus();
    }
  }, [editing]);
  const editingUnit = isUnitField(draft?.field) && draft?.operator !== "unknown";
  const { options, retry, retrying } = useUnitOptions(editingUnit);
  const proposed = draft && withRule(draft);
  const conditions = scopeSize(scope ?? defaultScope).conditions;
  function remove(path: number[]) {
    if (!scope) return;
    let next = changeScope(scope, path, () => null);
    // A nested group cannot be empty. Prune its empty ancestors in the same URL change.
    for (let depth = path.length - 1; depth > 0; depth--) {
      next = changeScope(next, path.slice(0, depth), node => isScopeGroup(node) && !node.rules.length ? null : node);
    }
    setScope(next.rules.length || next.connectionId || next.mode === "smart_group" ? next : undefined);
  }
  return <section ref={bar} tabIndex={-1} aria-label={words.title} className="flex flex-wrap items-center gap-2 text-sm">
    {scope === null ? <span role="alert">{words.invalid}</span> : <>
      {scope && <ScopeConditions scope={scope} remove={remove} />}
      {draft ? <>
        <ScopeRuleEditor node={draft} id={String(conditions + 1)} mode={scope?.mode} words={words} onChange={setDraft}
          options={editingUnit ? options ?? undefined : undefined} connectionId={scope?.connectionId} />
        {editingUnit && options === null && <span role="alert" className="text-destructive">
          {words.unitUnavailable}{" "}
          <Button type="button" variant="outline" size="sm" aria-disabled={retrying || undefined} onClick={retry}>{inventoryCopy[locale].retry}</Button>
        </span>}
        <Button disabled={!proposed} onClick={event => { if (proposed) { focusScope(event.currentTarget); setScope(proposed); setDraft(null); } }}>{words.apply}</Button>
        <Button variant="ghost" onClick={event => { handFocus(event.currentTarget, bar.current); setDraft(null); }}>{words.cancel}</Button>
      </> : <Button ref={add} variant="outline" disabled={conditions >= 20}
        onClick={event => {
          handFocus(event.currentTarget, bar.current);
          setDraft(newRule(scope?.mode === "smart_group" ? "supervised" : "managed"));
        }}>{words.add}</Button>}
      {total !== null && <span role="status">{scope ? words.matches(total) : words.matchingDevices(total)}</span>}
    </>}
    {scope !== undefined && <Button variant="ghost" onClick={event => { focusScope(event.currentTarget); setScope(); }}>{words.clear}</Button>}
  </section>;
}

/** The plan preview reads the exact same filter as the editable device bar. */
export function ScopeConditions({ scope, remove }: { scope: DeviceScope; remove?: (path: number[]) => void }) {
  const words = useLocale().t.scopeBar;
  function chips(group: ScopeGroup, path: number[]): ReactNode {
    return group.rules.map((node, i) => {
      const child = [...path, i];
      let chip: ReactNode;
      if (isScopeGroup(node)) chip = <span>({chips(node, child)})</span>;
      else {
        const value = node.field === "managed" || node.field === "supervised" ? (node.value === "true" ? words.yes : words.no) : node.value;
        const key = node.field === "group" ? words.connection(node.key) : node.key;
        const comparison = node.operator === "within" || node.operator === "older"
          ? words.dayComparison(node.operator, Number(value))
          : [words.ops[node.operator], node.operator !== "unknown" && value].filter(Boolean).join(" ");
        const unit = isUnitField(node.field) && node.operator !== "unknown"
          ? `(${node.unitConnectionId ? words.connection(node.unitConnectionId) : words.anyConnection})` : "";
        const label = [words.fields[node.field], key, comparison, unit].filter(Boolean).join(" ");
        chip = remove ? <button type="button" className="rounded-full border px-2 py-1" aria-label={words.removeCondition(label)} onClick={event => { focusScope(event.currentTarget); remove(child); }}>
          {label} <span aria-hidden="true">×</span></button> : <span>{label}</span>;
      }
      return <Fragment key={i}>{i > 0 && ` ${words[group.match]} `}{chip}</Fragment>;
    });
  }
  return <>
    {scope.connectionId && <span>{words.connection(scope.connectionId)}</span>}
    {scope.mode === "smart_group" && <span>{words.managedOnly}</span>}
    {chips(scope, [])}
  </>;
}
