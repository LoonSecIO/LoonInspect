import { handFocus } from "@/lib/handFocus";
import { useEffect, useState } from "react";
import { useLocation, useSearchParams } from "react-router";
import { apiRequest } from "@/config/api";
import { defaultScope, readScope, scopeJson, type DeviceScope, type ScopeRule } from "@/features/catalog/deviceScope";
import type { ScopeOptions } from "@/features/catalog/patchPlanTypes";

/** The full builder already gets these options. On compact pages read them only
 *  when an operator opens the relevant filters. An old response has no orgUnits. */
export function useUnitOptions(enabled: boolean) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ attempt: number; options: ScopeOptions | null }>();
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    function finish(options: ScopeOptions | null) {
      if (!controller.signal.aborted) setResult({ attempt, options });
    }
    apiRequest<ScopeOptions>("/application-patch-plans/scope-options", { signal: controller.signal })
      .then(data => finish(Array.isArray(data?.connections) ? data : null))
      .catch(() => finish(null));
    return () => controller.abort();
  }, [enabled, attempt]);
  // Keep the retry button mounted and focusable until the new read succeeds.
  const retrying = result?.options === null && result.attempt !== attempt;
  function retry() {
    if (enabled && !retrying) setAttempt(attempt + 1);
  }
  return { options: result?.options, retrying, retry };
}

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

export function focusScope(button: HTMLElement) {
  handFocus(button, button.closest<HTMLElement>("[data-scope-boundary]"));
}
