import { en } from "@/i18n/en";
import { useLocale } from "@/i18n/LocaleContext";
import { Button } from "@/components/ui/button";
import { changeComparison, isDateOperator, isOrgUnit, isScopeGroup, newRule, operators, scopeFields, type ScopeMode, type ScopeField, type ScopeGroup, type ScopeNode, type ScopeOperator, type ScopeRule } from "./deviceScope";
import type { ScopeOptions } from "./patchPlanTypes";
import { scopeEditorCopy } from "./scopeEditorCopy";

export const scopeInput = "min-w-0 max-w-full rounded-md border border-input bg-background px-3 py-2 text-sm";
export function ScopeGroupEditor({ group, path = [], depth = 1, options, connectionId, mode = "advanced_search", size, onChange }: {
  group: ScopeGroup; mode?: ScopeMode; path?: number[]; depth?: number; options?: ScopeOptions; connectionId?: number | null;
  size: { conditions: number; groups: number }; onChange: (path: number[], change: (node: ScopeNode) => ScopeNode | null) => void;
}) {
  const { t, locale } = useLocale();
  const c = scopeEditorCopy[locale];
  const number = path.map(i => i + 1).join(".");
  const label = c.group(number);
  const append = (node: ScopeNode) => onChange(path, current => isScopeGroup(current) ? { ...current, rules: [...current.rules, node] } : current);
  return <fieldset aria-label={label} className={`relative min-w-0 rounded-r-lg border-l-2 border-primary/40 pb-3 pl-3 pr-2 sm:pl-5 ${depth > 1 ? "ml-2 bg-muted/20 pt-2 sm:ml-4" : "pt-1"}`}>
    <legend className="-ml-3 flex max-w-full items-center gap-2 pb-2 sm:-ml-5">
      <select aria-label={c.operator(label)} className="rounded-md border border-primary/40 bg-background px-2 py-1.5 text-xs font-bold tracking-wide text-primary"
        value={group.match} onChange={e => onChange(path, current => ({ ...current, match: e.target.value as "all" | "any" }))}>
        <option value="all">{t.scopeBar.all}</option><option value="any">{t.scopeBar.any}</option>
      </select>
      <span className="text-xs text-muted-foreground">{c.inside[group.match]}</span>
    </legend>
    <div className="space-y-3">
      {group.rules.map((node, i) => {
        const childPath = [...path, i];
        const id = childPath.map(n => n + 1).join(".");
        if (isScopeGroup(node)) return <ScopeGroupEditor key={i} group={node} path={childPath} depth={depth + 1} options={options} connectionId={connectionId} mode={mode} size={size} onChange={onChange} />;
        return <ScopeRuleEditor key={i} id={id} node={node} mode={mode} connectionId={connectionId} options={options} words={t.scopeBar}
          onChange={rule => onChange(childPath, () => rule)} onRemove={() => onChange(childPath, () => null)} />;
      })}
      {!group.rules.length && <p className="text-sm text-muted-foreground">{c.empty[depth === 1 ? mode : "nested"]}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={size.conditions >= 20} onClick={() => append(newRule(mode === "smart_group" ? "supervised" : "managed"))}>{t.scopeBar.add}</Button>
        <Button size="sm" variant="outline" disabled={depth >= 4 || size.groups >= 10 || size.conditions >= 20} onClick={() => append({ match: "any", rules: [newRule(mode === "smart_group" ? "supervised" : "managed")] })}>{c.addGroup}</Button>
        {path.length > 0 && <Button size="sm" variant="ghost" aria-label={c.removeNamed(number)} onClick={() => onChange(path, () => null)}>{c.removeGroup}</Button>}
      </div>
    </div>
  </fieldset>;
}

export function ScopeRuleEditor({ id, node, mode, connectionId, options, words = en.scopeBar, onChange, onRemove }: {
  id: string; node: ScopeRule; mode?: ScopeMode; connectionId?: number | null; options?: ScopeOptions;
  words?: typeof en.scopeBar; onChange: (rule: ScopeRule) => void; onRemove?: () => void;
}) {
  const update = (change: Partial<ScopeRule>) => onChange({ ...node, ...change });
  const units = isOrgUnit(node.field) ? options?.orgUnits?.filter(unit => unit.kind === node.field && (!connectionId || unit.connectionId === connectionId)) : [];
  // One connection leaves nothing to confuse: the filter's own, or the only one there is.
  const anyConnection = isOrgUnit(node.field) && node.operator !== "unknown" && !node.key && !connectionId && options?.connections.length !== 1;
  // A tab can outlive a rollback. The older server ignores the condition's connection, so the row says so.
  const connectionIgnored = isOrgUnit(node.field) && !!node.key && !connectionId && !!options && !options.orgUnits;
  return <div className="flex min-w-0 flex-wrap items-center gap-2 rounded-md border bg-card p-2">
    <select aria-label={words.condition(id, words.field)} className={scopeInput} value={node.field} onChange={e => onChange(newRule(e.target.value as ScopeField))}>
      {node.field === "attribute" && <option value="attribute">{node.key}</option>}
      {scopeFields.filter(([key]) => key !== "attribute" && (mode !== "smart_group" || key !== "managed" || node.field === "managed")).map(([key]) => <option key={key} value={key}>{words.fields[key]}</option>)}
    </select>
    {node.field === "ea" && <input aria-label={words.condition(id, words.attribute)} className={scopeInput} list="patch-scope-attributes" placeholder={words.eaKey} value={node.key} onChange={e => update({ key: e.target.value })} />}
    <select aria-label={words.condition(id, words.comparison)} className={scopeInput} value={node.operator} onChange={e => { const operator = e.target.value as ScopeOperator; update(changeComparison(node, operator)); }}>
      {operators(node.field).map(op => <option key={op} value={op}>{words.ops[op]}</option>)}
    </select>
    {node.operator !== "unknown" && (node.field === "group" ? <>
      {options && <select aria-label={words.condition(id, words.group)} className={scopeInput} value={node.key && node.value ? `${node.key}:${node.value}` : ""}
        onChange={e => { const [key, value] = e.target.value.split(":"); update({ key: key ?? "", value: value ?? "" }); }}>
        <option value="">{words.selectGroup}</option>{options?.groups.filter(g => !connectionId || g.connectionId === connectionId).map(g =>
          <option key={`${g.connectionId}:${g.id}`} value={`${g.connectionId}:${g.id}`}>{g.name} · {words.connection(g.connectionId)} · #{g.id}</option>)}
      </select>}
      <input className={`${scopeInput} w-28`} aria-label={words.condition(id, words.connectionId)} placeholder={words.connectionId} value={node.key} onChange={e => update({ key: e.target.value })} />
      <input className={`${scopeInput} w-24`} aria-label={words.condition(id, words.groupId)} placeholder={words.groupId} value={node.value} onChange={e => update({ value: e.target.value })} />
    </> : isOrgUnit(node.field) ? <>
      {!!units?.length && node.operator !== "contains" && <select aria-label={words.condition(id, words.unitName)} className={scopeInput}
        value={`${node.key || connectionId || ""}:${node.value}`}
        onChange={e => { const [key, ...value] = e.target.value.split(":"); update({ key, value: value.join(":") }); }}>
        <option value=":">{words.selectUnit[node.field]}</option>{units.map(unit =>
          <option key={`${unit.connectionId}:${unit.id}`} value={`${unit.connectionId}:${unit.id}`}>
            {unit.name} · {options?.connections.find(c => c.id === unit.connectionId)?.name ?? words.connection(unit.connectionId)} · #{unit.id}</option>)}
      </select>}
      <input className={`${scopeInput} w-40`} aria-label={words.condition(id, words.connectionId)} placeholder={words.connectionId} value={node.key} onChange={e => update({ key: e.target.value })} />
      <input className={`${scopeInput} w-40`} aria-label={words.condition(id, words.fields[node.field])} placeholder={words.fields[node.field]} value={node.value} maxLength={255} onChange={e => update({ value: e.target.value })} />
    </> : (node.field === "managed" || node.field === "supervised") ? <select aria-label={words.condition(id, words.value)} className={scopeInput} value={node.value} onChange={e => update({ value: e.target.value })}>
      <option value="true">{words.yes}</option><option value="false">{words.no}</option>
    </select> : <input className={`${scopeInput} min-w-24 flex-1 basis-36`} aria-label={words.condition(id, words.value)} type={isDateOperator(node.operator) ? "date" : node.field === "contact" || node.field === "inventory" ? "number" : "text"} min={isDateOperator(node.operator) ? "0001-01-01" : 1} max={isDateOperator(node.operator) ? "9999-12-31" : 3650} placeholder={node.field === "contact" || node.field === "inventory" ? words.days : words.value} value={node.value} maxLength={510} onChange={e => update({ value: Array.from(e.target.value).slice(0, 255).join("") })} />)}
    {onRemove && <Button variant="ghost" size="sm" aria-label={words.removeCondition(id)} onClick={() => onRemove()}>{words.remove}</Button>}
    {anyConnection && <span className="w-full text-xs text-muted-foreground">{words.unitHelp}</span>}
    {connectionIgnored && <span className="w-full text-xs text-muted-foreground">{words.connectionIgnored}</span>}
    {isDateOperator(node.operator) && <span className="w-full text-xs text-muted-foreground">{words.dateHelp}</span>}
    {node.field === "ea" && ["like", "not_like", "matches_regex", "does_not_match_regex"].includes(node.operator) && <span className="w-full text-xs text-muted-foreground">{node.operator.includes("regex") ? words.regexHelp : words.likeHelp}</span>}
  </div>;
}
