import { useSearchParams } from "react-router";
import { defaultScope, readScope, type DeviceScope, type ScopeRule } from "@/features/catalog/deviceScope";

export function scopeFromSearchParams(params: URLSearchParams) {
  const raw = params.get("deviceScope");
  return raw === null ? undefined : readScope(raw);
}

export function searchParamsFromScope(params: URLSearchParams, scope?: DeviceScope) {
  const next = new URLSearchParams(params);
  if (scope) next.set("deviceScope", JSON.stringify(scope));
  else next.delete("deviceScope");
  next.delete("page");
  return next;
}

export function useDeviceScopeBar() {
  const [params, setParams] = useSearchParams();
  const scope = scopeFromSearchParams(params);
  function setScope(next?: DeviceScope) {
    setParams(searchParamsFromScope(params, next));
  }
  // Chart clicks and the editor use the same bounded, validated append operation.
  function withRule(rule: ScopeRule) {
    if (scope === null) return null;
    const current = scope ?? defaultScope;
    return readScope(JSON.stringify({ ...current, rules: [...current.rules, rule] }));
  }
  function addRule(rule: ScopeRule) {
    const next = withRule(rule);
    if (next) setScope(next);
    return !!next;
  }
  return { scope, setScope, addRule, withRule };
}
