import type { ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useLocale } from "@/i18n/LocaleContext";
import { ScopeConditions } from "./ScopeBar";
import { scopeFromSearchParams } from "./useDeviceScopeBar";

export function InventoryPanel({ title, hint, actions, children }: {
  title: ReactNode; hint?: ReactNode; actions?: ReactNode; children?: ReactNode;
}) {
  return <div className="min-w-0 divide-y rounded-lg border bg-card text-sm [overflow-wrap:anywhere]">
    <div className="flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="min-w-0">
        <p className="font-semibold tabular-nums">{title}</p>
        {hint && <div className="mt-1 text-xs text-muted-foreground">{hint}</div>}
      </div>
      {actions}
    </div>
    {children && <div className="space-y-3 p-4 [&_button]:min-h-8 [&_button]:h-auto [&_button]:whitespace-normal [&_fieldset]:min-w-0 [&_input]:max-w-full [&_label]:min-w-0 [&_select]:max-w-full">{children}</div>}
  </div>;
}

export function AppliedScope({ note }: { note?: string }) {
  const [params] = useSearchParams();
  const { t } = useLocale();
  const scope = scopeFromSearchParams(params);
  if (scope === undefined) return null;
  if (scope === null) return <p className="text-destructive">{t.scopeBar.invalid}</p>;
  if (!scope.rules.length && !scope.connectionId && scope.mode !== "smart_group") return null;
  return <div className="flex flex-wrap items-center gap-2 text-sm [overflow-wrap:anywhere]">
    <span className="font-medium">{t.scopeBar.title}</span>
    <ScopeConditions scope={scope} />
    {note && <span className="text-muted-foreground">{note}</span>}
  </div>;
}
