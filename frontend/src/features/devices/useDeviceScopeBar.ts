import { useLocation, useSearchParams } from "react-router";
import { defaultScope, readScope, scopeJson, type DeviceScope, type ScopeRule } from "@/features/catalog/deviceScope";

export function scopeFromSearchParams(params: URLSearchParams) {
  const raw = params.get("deviceScope");
  return raw === null ? undefined : readScope(raw);
}

/** Whether `AppliedScope` has anything to show for these params: a filter that narrows, or
 *  one that cannot be read. A page that also lists its filters as chips asks this, so the
 *  device filter is shown once (#1072). */
export function scopeIsShown(params: URLSearchParams) {
  const scope = scopeFromSearchParams(params);
  return scope === null || (scope !== undefined && (scope.rules.length > 0 || !!scope.connectionId || scope.mode === "smart_group"));
}

export function searchParamsFromScope(params: URLSearchParams, scope?: DeviceScope) {
  const next = new URLSearchParams(params);
  if (scope) next.set("deviceScope", scopeJson(scope));
  else next.delete("deviceScope");
  next.delete("page");
  return next;
}

export function intersectRules(scope: DeviceScope, added: ScopeRule[]) {
  const { match, rules } = scope;
  const previous = match === "any" && rules.length > 1 ? [{ match, rules }] : rules;
  return readScope(scopeJson({ ...scope, match: "all", rules: [...previous, ...added] }));
}

export function useDeviceScopeBar() {
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const scope = scopeFromSearchParams(params);
  const setScope = (next?: DeviceScope) => setParams(searchParamsFromScope(params, next), { state: location.state });
  function withRule(rule: ScopeRule, intersect = false) {
    if (scope === null) return null;
    const current = scope ?? defaultScope;
    return intersect ? intersectRules(current, [rule]) : readScope(scopeJson({ ...current, rules: [...current.rules, rule] }));
  }
  function addRule(rule: ScopeRule) {
    const next = withRule(rule, true);
    if (next) setScope(next);
    return !!next;
  }
  return { scope, setScope, addRule, withRule };
}
