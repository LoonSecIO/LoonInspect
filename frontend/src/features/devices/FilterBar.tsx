import { handFocus } from "@/lib/handFocus";
import { startTransition, useOptimistic, useRef, useState } from "react";
import { useUnitOptions } from "./useDeviceScopeBar";
import { Button } from "@/components/ui/button";
import { inventoryCopy } from "./inventoryCopy";
import { useStickyOpen } from "@/hooks/useStickyOpen";
import type { DeviceFilters, VersionOperator } from "@/features/devices/types";
import { useLocale } from "@/i18n/LocaleContext";

interface FilterBarProps {
  searchRef?: React.RefObject<HTMLInputElement | null>;
  filters: DeviceFilters;
  /** The corpus answering for this organization, or null (#535). The two toggles are offered
   *  only where there is something to select: under `off` the filter is refused, and a control
   *  that can only produce a refusal is worse than no control. What is offered there instead
   *  is the × on a filter a pasted link already carried — taking one off is always answerable. */
  corpusAsOf: string | null;
  onChange: (filters: DeviceFilters) => void;
}

/** The two chips, and the one URL key they share. Mutually exclusive by construction: KEV
 *  narrows *with findings* rather than being a second axis, so they are one value and not
 *  two booleans that could ask for something the endpoint does not mean. */
const VULN_CHIPS = ["findings", "kev"] as const;

const inputClasses =
  "rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
/** The selects draw the same ring as an outline: WebKit paints no box-shadow on a select, so
 *  with the outline cancelled and the ring a shadow, a focused select showed nothing (#1163). */
const selectClasses =
  "rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring";

/** The list's bound on each text filter (`FILTER_TEXT_MAX`, `app/api/devices.py`). Typing stops
 *  there, rather than sending a value the list refuses with a line that names no box. */
const FILTER_TEXT_MAX = 255;

function triState(value: boolean | undefined): string {
  if (value === undefined) return "any";
  return value ? "true" : "false";
}

function fromTriState(value: string): boolean | undefined {
  if (value === "any") return undefined;
  return value === "true";
}

export function FilterBar({ filters, corpusAsOf, onChange, searchRef }: FilterBarProps) {
  const localSearch = useRef<HTMLInputElement>(null);
  const search = searchRef ?? localSearch;
  const { t, locale } = useLocale();
  const more = [filters.osVersion, filters.site, filters.mdmConnectionId, filters.building, filters.department, filters.managed, filters.supervised].filter(v => v !== undefined).length;
  const disclosure = useStickyOpen(more > 0);
  const [choosingConnection, setChoosingConnection] = useState(false);
  const hasUnit = !!(filters.building || filters.department);
  const { options, retry, retrying } = useUnitOptions(choosingConnection || hasUnit || !!filters.mdmConnectionId);
  const connections = options?.connections ?? [];
  const selected = connections.find(c => c.id === filters.mdmConnectionId);
  const otherProvider = !!selected?.provider && selected.provider !== "jamf";

  // The router applies URL changes in a transition. Echo each edit immediately so
  // React cannot restore the previous URL's value between two fast keystrokes.
  // The URL remains authoritative once the navigation settles, including on Back.
  const [draft, setDraft] = useOptimistic(filters);
  function update(patch: Partial<DeviceFilters>) {
    const next = { ...draft, ...patch, page: 1 };
    if ("q" in patch || "site" in patch || "department" in patch || "building" in patch) {
      startTransition(() => {
        setDraft(next);
        onChange(next);
      });
    } else {
      onChange(next);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-3">
        <input
          className={`${inputClasses} min-w-[200px] flex-1`}
          aria-label={t.devices.searchPlaceholder}
          placeholder={t.devices.searchPlaceholder}
          ref={search} data-page-search=""
          maxLength={FILTER_TEXT_MAX}
          value={draft.q ?? ""}
          onChange={(e) => update({ q: e.target.value || undefined })}
        />
        {/* The one control over `?includeDeparted=true` (#475): off by default, and visible. */}
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          <input
            type="checkbox"
            checked={!filters.deviceScope && !!filters.includeDeparted}
            disabled={!!filters.deviceScope}
            aria-describedby={filters.deviceScope ? "departed-scope-help" : undefined}
            onChange={(e) => update({ includeDeparted: e.target.checked || undefined })}
          />
          {t.devices.showDeparted}
        </label>
        {filters.deviceScope && <span id="departed-scope-help" className="text-sm text-muted-foreground">{t.scopeBar.departedHelp}</span>}
      </div>

      <details open={disclosure.open} onToggle={disclosure.onToggle}>
        <summary className="cursor-pointer font-medium text-primary" onClick={() => setChoosingConnection(true)}>{inventoryCopy[locale].filters}{more > 0 && ` (${more})`}</summary>
        <div className="mt-3 flex flex-wrap gap-3">
          {/* The operator and its value stay a pair, but the pair wraps too: on a phone
              the two together are wider than the screen, and an unwrappable row is the
              one thing left that can push the page past the viewport (#349). */}
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <select
              className={selectClasses}
              value={filters.osVersionOperator ?? "eq"}
              onChange={(e) => update({ osVersionOperator: e.target.value as VersionOperator })}
            >
              {(Object.keys(t.devices.osVersionOperators) as VersionOperator[]).map((operator) => (
                <option key={operator} value={operator}>
                  {t.devices.osVersionPrefix} {t.devices.osVersionOperators[operator]}
                </option>
              ))}
            </select>
            <input
              className={inputClasses}
              placeholder={filters.osVersionOperator === "regex" ? t.devices.osVersionRegexPlaceholder : t.devices.osVersionPlaceholder}
              maxLength={FILTER_TEXT_MAX}
              value={filters.osVersion ?? ""}
              onChange={(e) => update({ osVersion: e.target.value || undefined })}
            />
          </div>
          <input
            className={inputClasses}
            placeholder={t.devices.sitePlaceholder}
            maxLength={FILTER_TEXT_MAX}
            value={draft.site ?? ""}
            onChange={(e) => update({ site: e.target.value || undefined })}
          />
          <label className="flex min-w-0 max-w-full flex-wrap items-center gap-2 text-sm text-muted-foreground">
            {t.scopeBar.inventoryConnection}
            <select
              className={`${selectClasses} min-w-0 max-w-full`}
              onFocus={() => setChoosingConnection(true)}
              onPointerEnter={() => setChoosingConnection(true)}
              value={filters.mdmConnectionId ?? ""}
              onChange={event => update({ mdmConnectionId: event.target.value ? Number(event.target.value) : undefined })}
            >
              <option value="">{t.scopeBar.anyConnection}</option>
              {filters.mdmConnectionId && !selected && <option value={filters.mdmConnectionId}>
                {t.scopeBar.connection(filters.mdmConnectionId)}
              </option>}
              {connections.map(c => <option key={c.id} value={c.id} disabled={hasUnit && !!c.provider && c.provider !== "jamf"}>
                {c.name} · {c.provider === "jamf" ? "Jamf · " : c.provider === "addigy" ? "Addigy · " : ""}#{c.id}
              </option>)}
            </select>
          </label>
          {options === null && <span role="alert" className="text-sm text-destructive">
            {t.scopeBar.unitUnavailable}{" "}
            <Button type="button" variant="outline" size="sm" aria-disabled={retrying || undefined} onClick={retry}>{inventoryCopy[locale].retry}</Button>
          </span>}
          <input
            className={inputClasses}
            aria-label={t.devices.buildingPlaceholder}
            placeholder={t.devices.buildingPlaceholder}
            disabled={otherProvider && !filters.building}
            maxLength={FILTER_TEXT_MAX}
            value={draft.building ?? ""}
            onChange={(e) => update({ building: e.target.value || undefined })}
          />
          <input
            className={inputClasses}
            aria-label={t.devices.departmentPlaceholder}
            placeholder={t.devices.departmentPlaceholder}
            disabled={otherProvider && !filters.department}
            maxLength={FILTER_TEXT_MAX}
            value={draft.department ?? ""}
            onChange={(e) => update({ department: e.target.value || undefined })}
          />
          {otherProvider && <span className="text-sm text-muted-foreground">{t.scopeBar.jamfOnly}</span>}
          {hasUnit && !filters.mdmConnectionId && <span className="text-sm text-muted-foreground">{t.scopeBar.unitHelp}</span>}

          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            {t.devices.managed}
            <select
              className={selectClasses}
              value={triState(filters.managed)}
              onChange={(e) => update({ managed: fromTriState(e.target.value) })}
            >
              <option value="any">{t.devices.any}</option>
              <option value="true">{t.devices.yes}</option>
              <option value="false">{t.devices.no}</option>
            </select>
          </label>

          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            {t.devices.supervised}
            <select
              className={selectClasses}
              value={triState(filters.supervised)}
              onChange={(e) => update({ supervised: fromTriState(e.target.value) })}
            >
              <option value="any">{t.devices.any}</option>
              <option value="true">{t.devices.yes}</option>
              <option value="false">{t.devices.no}</option>
            </select>
          </label>
        </div>
      </details>

      {/* URL-carried like every control above, so a shared link asks the same question and
          page 2 of it is still that question. Clicking the chip that is on clears it.

          Where nothing answers there is nothing to select — but a pasted link still carries
          the filter, and that is the one state the endpoint refuses (#535). So this branch
          rather than none: not the two toggles, which could produce nothing but the same
          refusal, but the one that is on, with an × that takes it off. Its sentence ends
          "and this list answers unfiltered", and this is the control that follows it.

          One conditional, not two gates in two files: a filter the page applies is never
          one the page hides (#109), and that stays true by construction here. */}
      {corpusAsOf !== null ? (
        <div className="flex flex-wrap gap-2">
          {VULN_CHIPS.map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={filters.vuln === value}
              className={`rounded-full border px-3 py-1 text-xs ${
                filters.vuln === value ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"
              }`}
              onClick={() => update({ vuln: filters.vuln === value ? undefined : value })}
            >
              {value === "kev" ? t.devices.onKevChip : t.devices.withFindingsChip}
            </button>
          ))}
        </div>
      ) : (
        filters.vuln && (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="inline-flex items-center gap-2 rounded-full border bg-muted px-3 py-1 text-xs"
              onClick={event => { handFocus(event.currentTarget, search.current); update({ vuln: undefined }); }}
            >
              {filters.vuln === "kev" ? t.devices.onKevChip : t.devices.withFindingsChip}
              <span aria-hidden="true">×</span>
              <span className="sr-only">{t.devices.clearFilter}</span>
            </button>
          </div>
        )
      )}
    </div>
  );
}
