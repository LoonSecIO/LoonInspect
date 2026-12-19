import { useState } from "react";
import type { PickerApp } from "@/features/patchPolicy/apps";
import type { PatchPolicyCopy } from "@/features/patchPolicy/copy";

/** The list is what can be analyzed. Search covers every title, and only a search lists the
 *  catalog titles that have no coverage: a default list of them reads as the product's gaps. */
export function AppPicker({
  apps, selected, onSelect, copy, feed
}: {
  apps: PickerApp[];
  selected: string | null;
  onSelect: (id: string) => void;
  copy: PatchPolicyCopy;
  feed?: { has: string; none: string; withoutDates: ReadonlySet<string> };
}) {
  const [term, setTerm] = useState("");
  const wanted = term.trim().toLowerCase();
  const matchesName = (name: string) => name.toLowerCase().includes(wanted);
  const matches = (app: PickerApp) => matchesName(app.name) || app.catalogNames.some(matchesName);
  const available = apps.filter(app => app.replayId !== null && !feed?.withoutDates.has(app.replayId));
  const catalog = apps.filter(app => app.replayId === null && matches(app));
  const groups = [
    { title: copy.availableTitles, rows: available.filter(matches), label: feed?.has ?? copy.appHasReplay },
    { title: copy.missingDates, rows: apps.filter(app => app.replayId !== null && feed?.withoutDates.has(app.replayId) && matches(app)), label: copy.inspectDates },
    { title: copy.catalogOnly, rows: wanted ? catalog : [], label: feed?.none ?? copy.appNoReplay }
  ];

  return (
    <div className="space-y-2">
      <p className="text-sm font-medium">{feed ? copy.feedCoverage(available.length) : copy.exampleCoverage(available.length)}</p>
      <label htmlFor="patch-policy-app" className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{copy.appHeading}</label>
      <input id="patch-policy-app" type="search"
        className="block w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        placeholder={copy.appSearch} value={term} onChange={event => setTerm(event.target.value)} />
      {groups.filter(group => group.rows.length > 0).map(group => (
        <div key={group.title}>
          <h2 className="mb-1 text-sm font-semibold">{group.title}</h2>
          <ul aria-label={group.title} className="max-h-44 divide-y overflow-y-auto rounded-lg border bg-card text-sm">
            {group.rows.map(({ key, replayId, name, catalogNames }) => (
              <li key={key}>
                {replayId !== null ? (
                  <button type="button" aria-pressed={replayId === selected} onClick={() => onSelect(replayId)}
                    className={`flex w-full flex-wrap items-baseline justify-between gap-x-2 px-3 py-2 text-left hover:bg-muted ${replayId === selected ? "bg-muted font-semibold" : ""}`}>
                    <span>{name}</span><span className="text-xs font-normal text-muted-foreground">{group.label}</span>
                  </button>
                ) : (
                  <div aria-disabled="true" className="flex flex-wrap items-baseline justify-between gap-x-2 px-3 py-2 text-muted-foreground">
                    <span>{name}</span><span className="text-xs">{group.label}</span>
                  </div>
                )}
                {wanted && !matchesName(name) && <span className="block px-3 pb-2 text-xs text-muted-foreground">
                  {copy.matchingTitle(catalogNames.filter(matchesName).join(", "))}
                </span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {wanted && catalog.length > 0 && <p className="text-xs text-muted-foreground">{copy.unknownExposure}</p>}
      {!wanted && catalog.length > 0 && <p className="text-xs text-muted-foreground">{copy.appsSearchHint}</p>}
      {wanted && groups.every(group => group.rows.length === 0) && <p role="status" className="text-sm">{copy.appNoMatches}</p>}
    </div>
  );
}
