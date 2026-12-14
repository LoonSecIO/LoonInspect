import type { ReactNode } from "react";
import { resultsState } from "./inventoryNavigation";
import { Link, useLocation, useSearchParams } from "react-router";
import { defaultScope, readScope, scopeJson } from "@/features/catalog/deviceScope";
import { intersectRules } from "./useDeviceScopeBar";
import { useLocale } from "@/i18n/LocaleContext";
import type { InventoryTarget } from "@/features/changes/render";

export function InventoryLink({ target, values, children }: { target: InventoryTarget | null; values?: string[]; children: ReactNode }) {
  const [params] = useSearchParams();
  const location = useLocation();
  const words = useLocale().t.devices.inventoryLinks;
  if (!target || !Number.isInteger(target.connection) || target.connection === null || target.connection < 1 || target.connection > 2147483647) return children;
  const id = typeof target.id === "number" && Number.isSafeInteger(target.id) ? String(target.id) : target.id;
  if (typeof id !== "string" || !id.trim() || /[/\p{Surrogate}]|%2f/iu.test(id) || id === "." || id === "..") return children;
  const raw = params.get("deviceScope") ?? scopeJson(defaultScope);
  const scope = readScope(raw);
  if (!scope) return children;
  const group = target.kind === "group";
  const key = target.kind === "ea" ? `ea:${target.connection}:${id}` : id;
  const path = group ? `/devices/groups/${target.connection}/${encodeURIComponent(id)}` : "/devices/attributes/" + encodeURIComponent(key);
  const rules = [...new Set(values)].map(value => ({ field: "attribute", operator: "is", key, value } as const));
  const exact = rules.length ? intersectRules(scope, rules) : null;
  const query = new URLSearchParams({ deviceScope: exact ? scopeJson(exact) : raw });
  const title = group ? words.group : !values ? words.attribute : !exact ? words.base : rules.length === 1 ? words.single : words.match;
  return <Link state={resultsState(location)} className="underline" title={title} to={path + "?" + query}>{children}</Link>;
}
