import { useSearchParams } from "react-router";
import { defaultScope, readScope, scopeJson, type DeviceScope, type ScopeRule } from "@/features/catalog/deviceScope";

export function scopeFromSearchParams(params: URLSearchParams) {
  const raw = params.get("deviceScope");
  return raw === null ? undefined : readScope(raw);
}

export function searchParamsFromScope(params: URLSearchParams, scope?: DeviceScope) {
  const next = new URLSearchParams(params);
  if (scope) next.set("deviceScope", scopeJson(scope));
  else next.delete("deviceScope");
  next.delete("page");
  return next;
}

export function useDeviceScopeBar() {
  const [params, setParams] = useSearchParams();
  const scope = scopeFromSearchParams(params);
  const setScope = (next?: DeviceScope) => setParams(searchParamsFromScope(params, next));
  function withRule(rule: ScopeRule, intersect = false) {
    if (scope === null) return null;
    const current = scope ?? defaultScope;
    const { match, rules } = current;
    const previous = intersect && match === "any" && rules.length > 1 ? [{ match, rules }] : rules;
    return readScope(scopeJson({ ...current, match: intersect ? "all" : match, rules: [...previous, rule] }));
  }
  function addRule(rule: ScopeRule) {
    const next = withRule(rule, true);
    if (next) setScope(next);
    return !!next;
  }
  return { scope, setScope, addRule, withRule };
}
