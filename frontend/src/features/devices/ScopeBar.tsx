import { Fragment, useState, type ReactNode } from "react";
import type { useDeviceScopeBar } from "./useDeviceScopeBar";
import { Button } from "@/components/ui/button";
import { ScopeRuleEditor } from "@/features/catalog/ScopeGroupEditor";
import { changeScope, defaultScope, isOrgUnit, isScopeGroup, newRule, scopeSize, type DeviceScope, type ScopeGroup, type ScopeRule } from "@/features/catalog/deviceScope";
import { useLocale } from "@/i18n/LocaleContext";

export function ScopeBar({ filter, total }: { filter: ReturnType<typeof useDeviceScopeBar>; total: number | null }) {
  const words = useLocale().t.scopeBar;
  const { scope, setScope, withRule } = filter;
  const [draft, setDraft] = useState<ScopeRule | null>(null);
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
  return <section aria-label={words.title} className="flex flex-wrap items-center gap-2 text-sm">
    {scope === null ? <span role="alert">{words.invalid}</span> : <>
      {scope && <ScopeConditions scope={scope} remove={remove} />}
      {draft ? <>
        <ScopeRuleEditor node={draft} id={String(conditions + 1)} mode={scope?.mode} connectionId={scope?.connectionId} words={words} onChange={setDraft} />
        <Button disabled={!proposed} onClick={() => { if (proposed) { setScope(proposed); setDraft(null); } }}>{words.apply}</Button>
        <Button variant="ghost" onClick={() => setDraft(null)}>{words.cancel}</Button>
      </> : <Button variant="outline" disabled={conditions >= 20}
        onClick={() => setDraft(newRule(scope?.mode === "smart_group" ? "supervised" : "managed"))}>{words.add}</Button>}
      {total !== null && <span role="status">{scope ? words.matches(total) : words.matchingDevices(total)}</span>}
    </>}
    {scope !== undefined && <Button variant="ghost" onClick={() => setScope()}>{words.clear}</Button>}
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
        const unit = isOrgUnit(node.field) && node.operator !== "unknown";
        const key = node.field === "group" ? words.connection(node.key) : unit ? "" : node.key;
        // Its number means nothing without its connection, so the chip says which one, or that there is none.
        const server = !unit || (!node.key && scope.connectionId) ? "" : `(${node.key ? words.connection(node.key) : words.anyConnection})`;
        const comparison = node.operator === "within" || node.operator === "older"
          ? words.dayComparison(node.operator, Number(value))
          : [words.ops[node.operator], node.operator !== "unknown" && value].filter(Boolean).join(" ");
        const label = [words.fields[node.field], key, comparison, server].filter(Boolean).join(" ");
        chip = remove ? <button type="button" className="rounded-full border px-2 py-1" aria-label={words.removeCondition(label)} onClick={() => remove(child)}>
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
