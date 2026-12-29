import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useNavigationType, useSearchParams } from "react-router";
import { Heading } from "@/components/Heading";
import { Button } from "@/components/ui/button";
import { useStickyOpen } from "@/hooks/useStickyOpen";
import { HASH_HEADING, IN_PLACE } from "@/hooks/useHashSection";
import { useLocale } from "@/i18n/LocaleContext";
import { handFocus } from "@/lib/handFocus";
import { ActivitySummary } from "./ActivitySummary";
import { LiveActivityPanel } from "./LiveActivityPanel";
import { activityQuery, filterKeys, getActivity, rangeError, readFailure, utcDay, type ActivityReport } from "./activity";

function Filter({ label, value, options, onChange }: {
  label: string; value: string; options: { id: string; label: string }[]; onChange: (value: string) => void;
}) {
  const h = useLocale().t.aiActivity.history;
  return <label className="grid gap-1 text-sm"><span>{label}</span><select className="min-w-0 rounded-md border bg-background px-2 py-2"
    value={value} onChange={event => onChange(event.target.value)}>
    <option value="">{h.all}</option>{value && !options.some(option => option.id === value) && <option value={value}>{h.outside(value)}</option>}
    {options.map(option => <option value={option.id} key={option.id}>{option.label}</option>)}
  </select></label>;
}

/** Where the provider setup is, for a section that links to it and words an empty history by it: on the same
 *  page under this id; not drawn because AI features are off; or not drawn because the switch has not been
 *  read (still loading, or unreadable), which is not the same as off. */
export type ProviderSetup = { state: "here"; id: string } | { state: "off" } | { state: "unknown" };

/** AI Activity. With `section` it is a section of Settings › AI (#1396): its title is drawn as a section's
 *  and carries that id, which an address can name. `setup` says where the provider setup is there.
 *
 *  Three things hold for it as a section that a page of its own got for free:
 *  - a filter makes the address name the section, so a filtered report that is bookmarked opens at it,
 *    and the page does not take the keyboard to the heading for it. A filter control above the report
 *    stays on the page and keeps the keyboard. A drilldown inside the report (a service, a purpose, a
 *    day) is a button the new read takes away with the old report, here as on the page of its own:
 *    where the keyboard goes then is as it was before #1396;
 *  - coming to the section reads the history again, since the settings above it can have changed what
 *    it holds without this page being opened afresh;
 *  - with the settings not drawn, the empty history does not send a reader to a setup that is not there. */
export function AIActivityPage({ section, setup }: { section?: string; setup?: ProviderSetup } = {}) {
  const c = useLocale().t.aiActivity, h = c.history;
  const [params] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  // One visit to the section: a move that comes to an address naming it, which reads the history again.
  // A filter edit is not one. It is made within the visit it found and carries that visit with it, so
  // what it reads is decided by its search alone, as on the page of its own: an edit that leaves the
  // search as it was, such as a drilldown that is already selected, reads nothing and redraws nothing.
  // What an edit carried counts for the move that made its entry. Coming back or forward to that entry,
  // or reloading it, is a visit of its own, named by the entry: the settings can have changed since.
  const carried = useNavigationType() === "POP" ? undefined : (location.state as { visit?: unknown } | null)?.visit;
  const visit = !section || location.hash !== `#${section}` ? "" : typeof carried === "string" ? carried : location.key;
  const query = activityQuery(params);
  const queryString = query.toString();
  // Every change of a filter goes through here. As a page of its own the search changes and nothing else
  // does. As a section the address also comes to name the section, whatever it named before, and the move
  // is marked as made in place: the page takes nobody to the heading for it.
  //
  // The address is always written in full, as the report will be read: a date that was cleared is the
  // date the report falls back to, and dates a person chose go into an address that held none, so a
  // bookmark of it opens the same days on another day. An edit that leaves the report as it is, such
  // as a drilldown that is already selected, takes the place of the entry it was made on where that
  // entry is already this section's, so going back never lands on a copy of the entry just left. Made
  // from an entry that names another section or none, it adds one like any other edit, and going back
  // returns to that entry.
  const setParams = (next: URLSearchParams) => {
    const search = activityQuery(next).toString();
    const here = !section || location.hash === `#${section}`;
    void navigate({ search, hash: section ? `#${section}` : location.hash },
      { replace: here && search === queryString, ...(section ? { state: { ...IN_PLACE, visit } } : {}) });
  };
  const start = query.get("start")!, end = query.get("end")!;
  const invalid = rangeError(start, end, c);
  const [refresh, setRefresh] = useState(0);
  const key = `${queryString}:${refresh}:${visit}`;
  const [reading, setReading] = useState<{ key: string; data?: ActivityReport; error?: { reason: unknown } }>({ key });
  if (reading.key !== key) setReading({ key });
  useEffect(() => {
    if (invalid) return;
    const controller = new AbortController();
    getActivity(queryString, controller.signal).then(data => {
      if (!controller.signal.aborted) setReading({ key, data });
    }).catch(error => {
      if (!controller.signal.aborted) setReading({ key, error: { reason: error } });
    });
    return () => controller.abort();
  }, [queryString, key, invalid]);
  function select(name: string, value: string) {
    const next = new URLSearchParams(query);
    if (name === "day") { next.set("start", value); next.set("end", value); }
    else if (value) next.set(name, value); else next.delete(name);
    setParams(next);
  }
  function period(days: number) {
    const next = new URLSearchParams(query); next.set("start", utcDay(1 - days)); next.set("end", utcDay()); setParams(next);
  }
  const report = reading.key === key ? reading.data : undefined;
  // A filter opens its disclosure and only the operator closes it, as on Devices and Changes:
  // opened by the count alone, it shut around the select that cleared the last filter. Clear
  // filters goes with the filters, and leaves the keyboard on the summary (#1195).
  const filtered = filterKeys.some(name => query.has(name));
  const filters = useStickyOpen(filtered), protocol = useStickyOpen(!!query.get("provider"));
  const filtersSummary = useRef<HTMLElement>(null);
  return <div className="space-y-6">
    <header className="flex flex-wrap items-start justify-between gap-3"><div>
      {section ? <Heading level={1} id={section} tabIndex={-1} className={`text-2xl font-bold tracking-tight ${HASH_HEADING}`}>{c.title}</Heading>
        : <Heading level={1} className="text-3xl font-bold tracking-tight">{c.title}</Heading>}
      <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{c.intro}</p></div>
      {!section ? <Link to="/settings/ai" className="text-sm font-medium underline underline-offset-4">{c.providerSetup}</Link>
        : setup?.state === "here" && <Link to={{ search: location.search, hash: `#${setup.id}` }} className="text-sm font-medium underline underline-offset-4">{c.providerSetup}</Link>}</header>
    <LiveActivityPanel />
    <section aria-labelledby="ai-history-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3"><div><Heading level={2} id="ai-history-title" className="text-lg font-semibold">{h.title}</Heading>
        <p className="text-sm text-muted-foreground">{h.intro}</p></div>
        <Button variant="outline" size="sm" disabled={!!invalid} onClick={() => setRefresh(value => value + 1)}>{h.refresh}</Button></div>
      <div className="space-y-3 rounded-lg border bg-card p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex gap-1" role="group" aria-label={h.period}>{[7, 30, 90].map(days => <Button size="sm" key={days}
            variant={start === utcDay(1 - days) && end === utcDay() ? "default" : "outline"} onClick={() => period(days)}>{h.days(days)}</Button>)}</div>
          <label className="grid gap-1 text-sm">{h.from}<input className="rounded-md border bg-background px-2 py-1.5" type="date" value={start} max={end}
            onChange={event => select("start", event.target.value)} /></label>
          <label className="grid gap-1 text-sm">{h.through}<input className="rounded-md border bg-background px-2 py-1.5" type="date" value={end} min={start} max={utcDay()}
            onChange={event => select("end", event.target.value)} /></label>
          {filtered && <Button size="sm" variant="ghost" onClick={event => {
            handFocus(event.currentTarget, filtersSummary.current);
            const next = new URLSearchParams(query); filterKeys.forEach(name => next.delete(name)); setParams(next);
          }}>{h.clearFilters}</Button>}
        </div>
        <details open={filters.open} onToggle={filters.onToggle}><summary ref={filtersSummary} className="cursor-pointer text-sm font-medium">{h.filters}</summary>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Filter label={h.service} value={query.get("service") ?? ""} options={(report?.facets.services ?? []).map(service => ({ id: service.serviceId, label: service.serviceLabel }))} onChange={value => select("service", value)} />
          <Filter label={h.purpose} value={query.get("purpose") ?? ""} options={report?.facets.purposes ?? []} onChange={value => select("purpose", value)} />
          <Filter label={h.model} value={query.get("model") ?? ""} options={(report?.facets.models ?? []).map(model => ({ id: model, label: model }))} onChange={value => select("model", value)} />
          <Filter label={h.outcome} value={query.get("outcome") ?? ""} options={report?.facets.outcomes ?? []} onChange={value => select("outcome", value)} />
        </div>
        <details open={protocol.open} onToggle={protocol.onToggle} className="text-sm"><summary className="cursor-pointer text-muted-foreground">{h.protocolFilter}</summary>
          <div className="mt-2 max-w-sm"><Filter label={h.protocol} value={query.get("provider") ?? ""} options={[
            { id: "apple_fm", label: h.protocols.apple_fm }, { id: "openai_compatible", label: h.protocols.openai_compatible }, { id: "anthropic", label: h.protocols.anthropic },
          ]} onChange={value => select("provider", value)} /></div><p className="mt-2 text-xs text-muted-foreground">{h.protocolHelp}</p>
        </details>
        </details>
      </div>
      {invalid ? <p role="alert" className="text-sm text-destructive">{invalid}</p>
        : reading.key === key && reading.error ? <p role="alert" className="text-sm text-destructive">{readFailure(reading.error.reason, false, c)}</p>
        : report ? <ActivitySummary report={report} select={select} setup={section ? setup?.state ?? "unknown" : "here"} /> : <p role="status" className="text-sm text-muted-foreground">{h.reading}</p>}
    </section>
  </div>;
}
