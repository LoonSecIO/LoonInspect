import { Fragment, useState } from "react";
import { severityLabel, type PatchPolicyCopy } from "@/features/patchPolicy/copy";
import { KeepDates } from "@/features/patchPolicy/KeepDates";
import { isDefinitionId } from "@/features/patchPolicy/definitions";
import { PolicySlider } from "@/features/patchPolicy/PolicySlider";
import {
  SLIDER_STOPS,
  SUPERSEDED_POLICY,
  affectedBounds,
  heldFixes,
  replayedRows,
  windowCut,
  type LedgerOutcome,
  type NamedFix,
  type PatchPolicyReplay,
  type SliderStop
} from "@/features/patchPolicy/replay";

/**
 * One reference replay, drawn (#614, first slice): the policy slider, the headline, the per-CVE table,
 * the exclusions and the evidence line. Presentational on purpose, so it can be lifted to another site:
 * it is handed a replay that was already read and checked, its words, and the selected stop, and it
 * loads nothing, routes nowhere and reads no dictionary. Every number is a field of the file.
 */
export interface ReplayViewProps {
  replay: PatchPolicyReplay;
  appName: string;
  stop: SliderStop;
  onStop: (stop: SliderStop) => void;
  copy: PatchPolicyCopy;
}

type Shown = "all" | "never_seen" | "exposed";

const summary = "cursor-pointer py-1 text-sm font-medium hover:text-primary";
const heading = "text-xs font-medium uppercase tracking-wide text-muted-foreground";
const cell = "px-3 py-2";
// Every stop side by side: tighter, as on the walk view, so the German headings fit whole.
const tight = "px-2 py-2";
// Headings wrap at their spaces (and a hyphen of their own), never inside a word ("Re-lease-Datum").
const head = "text-xs font-medium hyphens-manual";
// The list of CVEs, as on the walk view: tighter cells, and the CVE id, the publication day and the
// severity shrink to their widest word or date, so the outcome and the fixes take the room.
const ledger = "px-1.5 py-2";
const fit = "w-[1%]";
/** To the minute, with its clock spelled out. */
const when = (value: string) => `${value.slice(0, 16).replace("T", " ")} UTC`;
/** A link only for an https address: the file ships with the build, and still names no other scheme here. */
const linkable = (url: string | undefined): url is string => typeof url === "string" && url.startsWith("https://");

/** One CVE's outcome as a sentence. A value this build does not know is printed as the file spells it. */
function outcomeWords(outcome: LedgerOutcome | undefined, copy: PatchPolicyCopy): string {
  if (!outcome) return "—";
  if (outcome.outcome === "never_seen") {
    if (outcome.why === "fix_installed_first") return copy.outcome.fixFirst;
    return outcome.why === "outside_affected_range" ? copy.outcome.outsideRange : copy.outcome.neverSeen;
  }
  if (outcome.outcome !== "exposed") return outcome.outcome;
  if (typeof outcome.exposure_days !== "number") return copy.outcome.exposed;
  if (outcome.cleared_by && outcome.cleared_on) return copy.outcome.cleared(outcome.exposure_days, outcome.cleared_by, outcome.cleared_on);
  return outcome.open_at_window_end ? copy.outcome.open(outcome.exposure_days) : copy.outcome.exposed;
}

/** One fix as the Fix column prints it. Beside others on the same line it carries NVD's statement it
 *  closes, so a reader can tell the fix for the ESR range from the one for the release channel. */
function fixWords(fix: NamedFix, copy: PatchPolicyCopy, withRange: boolean): string {
  const said = copy.fix(fix.fixed_version, fix.release_date);
  const range = withRange ? affectedBounds(fix) : null;
  return range ? `${said}, ${copy.affected(range)}` : said;
}

/** Keep publication dates as calendar days, independent of browser time zone. */
function published(value: unknown) {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
}

/** The eight bars line up with the eight buttons above. The file supplies one total per policy. */
function ReplayComparison({ replay, stop, copy }: Pick<ReplayViewProps, "replay" | "stop" | "copy">) {
  const total = replay.counts.cves_replayed;
  return (
    <figure className="mt-2">
      <div className="grid grid-cols-8 border-b text-center text-xs tabular-nums">
        {SLIDER_STOPS.map(each => {
          const count = replay.policies[each].exposed;
          const selected = stop === each;
          return (
            <div key={each} aria-current={selected || undefined}
              className={selected ? "font-bold text-primary" : "text-muted-foreground"}>
              <span className="sr-only">{copy.stops[each]} · </span>{copy.num(count)}
              <div aria-hidden="true" className="mt-1 flex h-14 items-end justify-center">
                <div className={`w-2/3 max-w-12 rounded-t-sm ${selected ? "bg-primary" : "bg-muted-foreground/50"}`}
                  style={{ height: `${total ? 100 * count / total : 0}%` }} />
              </div>
            </div>
          );
        })}
      </div>
      <figcaption className="pt-1 text-center text-xs text-muted-foreground">{copy.replayChart}</figcaption>
    </figure>
  );
}

export function ReplayView({ replay, appName, stop, onStop, copy }: ReplayViewProps) {
  const [shown, setShown] = useState<Shown>("all");
  const policy = replay.policies[stop];
  const { cves_in_window: inWindow, cves_replayed: replayed, cves_excluded: excluded } = replay.counts;
  // `null` is an app replayed as one release line: no line to name, and no other line to choose.
  const line = replay.branch_choice.held_at_branch;
  const changed = line === null ? undefined : replay.branch_choice.cves_where_the_choice_changes_the_answer?.by_policy?.[stop];
  const { timeline } = replay;
  const cut = windowCut(replay);
  const waits = replay.early_stable_choice?.device === "skip";
  // Once the file has cut its window at the promotion table, the major the table lacks is past the
  // window's end, so it limits nothing shown: the shortened sentence and Evidence › Window give that cause.
  const cutAtPromotionTable = (Array.isArray(replay.window.shortened_by) ? replay.window.shortened_by : []).some(
    (each: unknown) => typeof each === "object" && each !== null && (each as { reason?: unknown }).reason === "promotion_table"
  );
  const behind = replay.early_stable_choice?.promotion_table_behind_timeline === true && !cutAtPromotionTable;
  // The ledger carries the excluded rows' status and can also supply a missing publication date.
  const ledgerById = new Map(replay.ledger.map(row => [row.cve_id, row]));
  const rows = replayedRows(replay).filter((row) => shown === "all" || row.outcomes?.[stop]?.outcome === shown);
  const filters: [Shown, string, number][] = [
    ["all", copy.filterAll, replayed],
    ["never_seen", copy.filterNeverSeen, policy.never_seen],
    ["exposed", copy.filterExposed, policy.exposed]
  ];
  const tiles: [string, number, string][] = [
    [copy.exposed, policy.exposed, copy.exposedHint],
    [copy.exposureDays, policy.exposure_days, copy.exposureDaysHint],
    [copy.updateEvents, policy.update_events, copy.updateEventsHint],
    [copy.openAtEnd, policy.open_at_window_end, copy.openAtEndHint]
  ];
  const superseded = replay.definitions[SUPERSEDED_POLICY];

  return (
    <div className="min-w-0 space-y-3">
      <div className="space-y-1 text-sm">
        <div className="flex flex-wrap items-baseline justify-between gap-1">
          <strong>{appName} {line}</strong>
          <span className="tabular-nums"><KeepDates text={`${replay.window.since} → ${replay.window.until}`} /></span>
        </div>
        <p>{copy.referenceTitle}</p>
        <p className="text-xs text-muted-foreground">{timeline.name} · {copy.cveClock}</p>
        {timeline.edition === "release" && <p>{copy.replayReleaseOnly}</p>}
        {cut && <p>{copy.replayWindowCut}{cut.requested && <> · <KeepDates text={copy.asked(cut.requested)} /></>}</p>}
        {waits && stop !== "never" && <p>{copy.replayPromotion}</p>}
        {waits && behind && <p>{copy.promotionTableBehind}</p>}
        <details className="space-y-1 text-muted-foreground">
          <summary className={summary}>{copy.replayDetails}</summary>
          <p><KeepDates text={copy.reference(appName, line, replay.window.since, replay.window.until)} /></p>
          <p>{copy.sources(timeline.name)}</p>
          {timeline.edition === "release" && <p>{copy.releaseChannelOnly(appName)}</p>}
          {cut && <p><KeepDates text={copy.shortened(replay.window.until, cut.requested)} /></p>}
          {waits && stop !== "never" && <p>{copy.waitsForPromotion}</p>}
        </details>
      </div>

      <PolicySlider stop={stop} onStop={onStop} copy={copy}
        control={<ReplayComparison replay={replay} stop={stop} copy={copy} />} />

      <div className="@container space-y-2 rounded-lg border bg-card p-4">
        <p className="flex flex-wrap items-baseline gap-x-2 font-semibold" aria-live="polite">
          <span className="text-3xl tabular-nums">{copy.num(policy.never_seen)}</span>
          <span className="text-muted-foreground tabular-nums">{copy.of} {copy.num(replayed)}</span>
          <span>{copy.neverSeenLabel}</span>
        </p>
        <p className="text-sm text-muted-foreground">{copy.replayCoverage(replayed, inWindow, excluded)}</p>
        {stop === "never" && policy.never_seen_outside_affected_range > 0 && <p className="text-sm">{copy.replayRangeWarning}</p>}
        <div className="grid grid-cols-2 gap-3 border-t pt-3 @xl:grid-cols-4">
          {tiles.map(([label, value, hint]) => (
            <details key={label} className="min-w-0 text-xs text-muted-foreground">
              <summary className="cursor-pointer">
                <span className="inline-block min-h-8 max-w-[calc(100%_-_1rem)] align-top">{label}</span>
                <span className="block break-words text-xl font-semibold text-foreground tabular-nums">{copy.num(value)}</span>
              </summary>
              {hint}
            </details>
          ))}
        </div>
        <details className="space-y-1 border-t pt-1 text-sm text-muted-foreground">
          <summary className={summary}>{copy.replayMetrics}</summary>
          <p>{copy.neverSeenSaid}</p>
          <p>{stop === "never"
            ? copy.neverStays(policy.initial_version, policy.never_seen, policy.never_seen_outside_affected_range)
            : copy.outside(policy.never_seen_outside_affected_range, policy.never_seen, copy.stops[stop])}</p>
          <p>{copy.denominators(replayed, inWindow, excluded)}</p>
          <p>{copy.versions(policy.initial_version, policy.final_version)}</p>
          {changed !== undefined && <p>{copy.branchChoice(changed)}</p>}
        </details>
      </div>

      {policy.installs.length > 0 && (
        <details>
          <summary className={summary}>{copy.installs(policy.installs.length)}</summary>
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(12rem,1fr))] gap-x-3 pt-1 font-mono text-xs">
            {policy.installs.map((install) => (
              <li key={`${install.version} ${install.date}`}>
                {install.version} · <span className="whitespace-nowrap">{install.date}</span>
              </li>
            ))}
          </ul>
        </details>
      )}

      <details>
        <summary className={summary}>{copy.compareHeading}</summary>
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full min-w-[38rem] text-sm">
            <thead className="border-b bg-muted/30 text-left text-muted-foreground">
              <tr>
                {[copy.colPolicy, copy.colNeverSeen, copy.colOutside, copy.exposed, copy.exposureDays, copy.updateEvents, copy.openAtEnd].map((label) => (
                  <th key={label} className={`${tight} ${head}`}>{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {SLIDER_STOPS.map((each) => {
                const totals = replay.policies[each];
                return (
                  <tr key={each} aria-current={each === stop || undefined} className={`border-b last:border-0 ${each === stop ? "bg-muted font-medium" : ""}`}>
                    <td className={`${tight} whitespace-nowrap`}>
                      <button type="button" className="underline-offset-2 hover:underline" onClick={() => onStop(each)}>{copy.stops[each]}</button>
                    </td>
                    {[totals.never_seen, totals.never_seen_outside_affected_range, totals.exposed, totals.exposure_days, totals.update_events, totals.open_at_window_end].map(
                      (value, index) => <td key={index} className={`${tight} tabular-nums`}>{copy.num(value)}</td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </details>

      <details className="space-y-2">
        <summary className={summary}>{copy.ledgerHeading} ({copy.num(replayed)})</summary>
        <div className="flex flex-wrap gap-1">
          {filters.map(([key, label, count]) => (
            <button
              key={key}
              type="button"
              aria-pressed={key === shown}
              onClick={() => setShown(key)}
              className={`rounded-md border px-2 py-1 text-xs ${key === shown ? "border-foreground font-semibold" : "text-muted-foreground hover:text-foreground"}`}
            >
              {label} ({copy.num(count)})
            </button>
          ))}
        </div>
        {/* A floor on the width: a phone scrolls the table inside its box and no cell folds to a letter a line.
            Words wrap at their spaces, never inside a word ("(inclu-ding)"), and a date stays whole. */}
        <div className="max-h-[32rem] overflow-auto rounded-lg border bg-card">
          <table className="w-full min-w-[38rem] text-sm">
            <thead className="sticky top-0 border-b bg-card text-left text-muted-foreground">
              <tr>
                {/* Both lists put publication beside the ID so the date stays in view on a phone. */}
                {[copy.colCve, copy.colPublished, copy.colOutcome(copy.stops[stop]), copy.colSeverity, copy.colFix(line)].map((label, index) => (
                  <th key={label} className={`${ledger} ${head} ${index === 0 || index === 1 || index === 3 ? fit : ""}`}>{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const fixes = heldFixes(row, line);
                return (
                  <tr key={row.cve_id} className="border-b align-top last:border-0">
                    <td className={`${ledger} whitespace-nowrap font-mono text-xs`}>{row.cve_id}</td>
                    <td className={`${ledger} whitespace-nowrap tabular-nums`}>{published(row.published) ?? copy.dateUnavailable}</td>
                    <td className={ledger}><KeepDates text={outcomeWords(row.outcomes?.[stop], copy)} /></td>
                    <td className={ledger}>{severityLabel(row.severity, copy)}</td>
                    <td className={`${ledger} tabular-nums`}>
                      {fixes.length === 0 ? (
                        <span className="text-muted-foreground">{copy.noFixOnLine}</span>
                      ) : (
                        // Every fix on the line, never the first: which of NVD's ranges this Mac's
                        // versions fell in is the file's judgement, and the outcome beside it gives it.
                        fixes.map((fix, index) => <span key={index} className="block"><KeepDates text={fixWords(fix, copy, fixes.length > 1)} /></span>)
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </details>

      <details className="space-y-2">
        <summary className={summary}>{copy.exclusionsHeading(excluded)}</summary>
        <p className="text-sm text-muted-foreground">{copy.exclusionsSaid}</p>
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b bg-muted/30 text-left text-muted-foreground">
              <tr>
                <th className={`${cell} ${head}`}>{copy.colReason}</th>
                <th className={`${cell} ${head}`}>{copy.colCount}</th>
              </tr>
            </thead>
            <tbody>
              {/* Every reason the file counts, zeros included: a zero here is an answer, that the
                  replay looked for that reason and excluded nothing for it. */}
              {Object.entries(replay.exclusions.by_reason)
                .sort(([, a], [, b]) => b - a)
                .map(([reason, count]) => (
                  <tr key={reason} className={`border-b last:border-0 ${count === 0 ? "text-muted-foreground" : ""}`}>
                    <td className={cell}>{copy.reasons[reason] ?? reason}</td>
                    <td className={`${cell} tabular-nums`}>{copy.num(count)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        {replay.exclusions.cves.length > 0 && (
          <div className="max-h-[32rem] overflow-auto rounded-lg border bg-card">
            {/* Words wrap at their spaces: hyphenated, the reasons squeezed to syllables beside the detail. */}
            <table className="w-full min-w-[36rem] text-sm">
              <caption className="sr-only">{copy.excludedList(excluded)}</caption>
              <thead className="sticky top-0 border-b bg-card text-left text-muted-foreground">
                <tr>
                  {/* The CVE id, the day and NVD's status shrink to fit; the reason and the detail take the room. */}
                  {[copy.colCve, copy.colPublished, copy.colReason, copy.colStatus, copy.colDetail].map((label, index) => (
                    <th key={label} className={`${cell} ${head} ${index === 2 || index === 4 ? "" : fit}`}>{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {replay.exclusions.cves.map(row => {
                  const source = ledgerById.get(row.cve_id);
                  const day = published(row.published) ?? published(source?.published);
                  return (
                    <tr key={row.cve_id} className="border-b align-top last:border-0">
                      <td className={`${cell} whitespace-nowrap font-mono text-xs`}>{row.cve_id}</td>
                      <td className={`${cell} whitespace-nowrap tabular-nums`}>{day ?? copy.dateUnavailable}</td>
                      <td className={cell}>{row.reason ? (copy.reasons[row.reason] ?? row.reason) : "—"}</td>
                      <td className={`${cell} whitespace-nowrap`}>{typeof source?.status === "string" && source.status ? source.status : "—"}</td>
                      <td className={`${cell} text-muted-foreground [overflow-wrap:anywhere]`}>{row.detail ? <KeepDates text={row.detail} /> : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </details>

      <details className="text-sm">
        <summary className={summary}>{copy.definitionsHeading}</summary>
        <div className="space-y-3 pt-2">
          {([[copy.definitions, replay.definitions], [copy.clocks, replay.clocks]] as const).map(([label, entries]) => (
            <div key={label} className="space-y-1">
              <h3 className={heading}>{label}</h3>
              <dl className="space-y-1">
                {Object.entries(entries)
                  // Neither the superseded row's definition, shown apart below, nor one of a row keyed by a
                  // built-in definition's id: the page quotes none of those rows (ruled 2026-11-28).
                  .filter(([key]) => key !== SUPERSEDED_POLICY && !isDefinitionId(key))
                  .map(([key, text]) => (
                    <Fragment key={key}>
                      <dt className="font-mono text-xs text-muted-foreground">{key}</dt>
                      {/* A long address (a timeline's URL) breaks rather than push the page sideways at 1024 px. */}
                      <dd className="break-words"><KeepDates text={String(text)} /></dd>
                    </Fragment>
                  ))}
              </dl>
            </div>
          ))}
          {/* Apart from the slider and from every table, and without a number: superseded by the built-in
              policy definitions, 2026-11-28, which LoonSec's next files replace it with. */}
          {superseded && (
            <div className="space-y-1 rounded-lg border border-dashed p-3">
              <h3 className={heading}>{copy.supersededHeading}</h3>
              <p className="text-muted-foreground"><KeepDates text={copy.supersededSaid} /></p>
              <p><KeepDates text={superseded} /></p>
            </div>
          )}
        </div>
      </details>

      <details className="space-y-2 text-sm">
        <summary className={summary}>{copy.evidenceHeading}</summary>
        <dl className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-[max-content_1fr]">
          <dt className="text-muted-foreground">{copy.evidenceWindow}</dt>
          <dd className="space-y-0.5">
            <span className="block tabular-nums">
              <KeepDates text={`${replay.window.since} → ${replay.window.until}` + (cut?.requested ? ` · ${copy.asked(cut.requested)}` : "")} />
            </span>
            {/* The file's own reasons, as it words them: the page names the cut and computes none of it. */}
            {cut?.reasons.map((reason) => <span key={reason} className="block text-muted-foreground"><KeepDates text={reason} /></span>)}
          </dd>
          <dt className="text-muted-foreground">{copy.evidenceTimeline}</dt>
          <dd className="space-y-0.5">
            <span className="block">
              {linkable(timeline.url) ? (
                <a href={timeline.url} target="_blank" rel="noreferrer noopener" className="underline underline-offset-2">{timeline.name}</a>
              ) : (
                timeline.name
              )}
              {" · "}
              <KeepDates text={copy.fetched(when(timeline.fetched_at))} />
            </span>
            {timeline.url && !linkable(timeline.url) && <span className="block break-all font-mono text-xs text-muted-foreground">{timeline.url}</span>}
            {timeline.sha256 && <span className="block break-all font-mono text-xs text-muted-foreground">{timeline.sha256}</span>}
            <span className="block text-muted-foreground">{timeline.clock}</span>
          </dd>
          <dt className="text-muted-foreground">{copy.evidenceClock}</dt>
          <dd className="space-y-0.5">
            <span className="block">{copy.cveClock}</span>
            <span className="block text-muted-foreground">{replay.clocks.published}</span>
          </dd>
          <dt className="text-muted-foreground">{copy.evidenceRun}</dt>
          <dd className="break-all font-mono text-xs">{replay.run_id}</dd>
        </dl>
        <p className="text-muted-foreground">{copy.releaseDatesSaid}</p>
      </details>
    </div>
  );
}
