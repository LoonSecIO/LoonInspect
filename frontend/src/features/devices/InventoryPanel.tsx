import type { ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useLocale } from "@/i18n/LocaleContext";
import { ScopeConditions } from "./ScopeBar";
import { scopeFromSearchParams, scopeIsShown } from "./useDeviceScopeBar";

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

/** The device filter a page applies, read-only. `onClear` adds the one control a page with no
 *  scope bar of its own needs: taking the filter off. */
export function AppliedScope({ note, onClear }: { note?: string; onClear?: (button: HTMLButtonElement) => void }) {
  const [params] = useSearchParams();
  const { t } = useLocale();
  const scope = scopeFromSearchParams(params);
  if (!scopeIsShown(params)) return null;
  const clear = onClear && <button type="button" className="rounded px-1 text-muted-foreground hover:text-foreground"
    aria-label={t.scopeBar.clear} title={t.scopeBar.clear} onClick={event => onClear(event.currentTarget)}>×</button>;
  if (!scope) return <p className="text-destructive">{t.scopeBar.invalid} {clear}</p>;
  return <div className="flex flex-wrap items-center gap-2 text-sm [overflow-wrap:anywhere]">
    <span className="font-medium">{t.scopeBar.title}</span>
    <ScopeConditions scope={scope} />
    {clear}
    {note && <span className="text-muted-foreground">{note}</span>}
  </div>;
}
