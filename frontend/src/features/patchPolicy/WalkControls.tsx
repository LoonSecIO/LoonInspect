import { WALK_SOURCES, WALK_YEARS, sourceTrack, type WalkCalendar, type WalkSource, type WalkYears } from "@/features/patchPolicy/walk";
import { reasonWords, type WalkCopy } from "@/features/patchPolicy/walkCopy";
import type { PatchPolicyApp } from "@/features/support/patchPolicyFeed";

const heading = "text-xs font-medium uppercase tracking-wide text-muted-foreground";
const choice = (on: boolean) =>
  `rounded-md border px-2.5 py-1.5 text-left text-sm ${on ? "border-foreground font-semibold" : "text-muted-foreground hover:text-foreground"}`;

/** Show the feed first and keep the reasons for disabled choices with the controls. */
export function WalkControls({
  app, track, source, years, align, calendar, onTrack, onSource, onYears, onAlign, onCalendar, words
}: {
  app: PatchPolicyApp;
  track: string;
  source: WalkSource;
  years: WalkYears;
  align: boolean;
  calendar?: WalkCalendar;
  onTrack: (track: string) => void;
  onSource: (source: WalkSource) => void;
  onYears: (years: WalkYears) => void;
  onAlign: (align: boolean) => void;
  onCalendar: (calendar: string) => void;
  words: WalkCopy;
}) {
  const known = app.tracks.some(each => each.track === track);
  const label = app.tracks.find(each => each.track === track)?.label ?? track;
  const states = WALK_SOURCES.map(each => ({ source: each, answer: sourceTrack(app, each, track) }));
  const unavailable = states.filter(({ answer }) => !answer?.available);
  return (
    <div className="space-y-2 rounded-lg border bg-card p-3">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        {known && (
          <fieldset className="min-w-0 space-y-1.5">
            <legend className={heading}>{words.sourceHeading}</legend>
            <div className="flex flex-wrap gap-1.5">
              {states.map(({ source: each, answer }) => (
                <button key={each} type="button" aria-pressed={each === source} disabled={!answer?.available}
                  title={answer?.available ? words.sourceHints[each] : words.sourceUnavailable}
                  aria-describedby={answer?.available ? undefined : `patch-policy-source-${each}`}
                  onClick={() => onSource(each)}
                  className={`${choice(each === source)} disabled:cursor-not-allowed disabled:opacity-60`}>
                  {words.sources[each]}{each !== "public" && " Patch"}
                </button>
              ))}
            </div>
          </fieldset>
        )}
        {app.tracks.length > 1 && (
          <fieldset className="min-w-0 space-y-1.5">
            <legend className={heading}>{words.trackHeading}</legend>
            <div className="flex flex-wrap gap-1.5">
              {app.tracks.map(each => (
                <button key={each.track} type="button" aria-pressed={each.track === track} onClick={() => onTrack(each.track)} className={choice(each.track === track)}>
                  {each.label}
                  {each.default && <span className="ml-1.5 text-xs font-normal text-muted-foreground">({words.defaultTrack})</span>}
                </button>
              ))}
            </div>
          </fieldset>
        )}
        {known && (
          <>
            <label className="min-w-0 space-y-1.5">
              <span className={`block ${heading}`}>{words.calendar}</span>
              <select className="block max-w-full rounded-md border bg-background px-2 py-1.5 text-sm"
                value={calendar ?? "reference"} onChange={e => onCalendar(e.target.value)}>
                <option value="published">{words.published}</option>
                <option value="complete">{words.complete}</option>
                <option value="reference">{words.referenceMode}</option>
              </select>
            </label>
            <fieldset className="space-y-1.5">
              <legend className={heading}>{words.windowHeading}</legend>
              <div className="flex gap-1.5">
                {WALK_YEARS.map(each => (
                  <button key={each} type="button" aria-pressed={each === years} onClick={() => onYears(each)} className={choice(each === years)}>
                    {words.years(each)}
                  </button>
                ))}
              </div>
            </fieldset>
            <label className="flex items-center gap-2 py-2 text-xs" title={words.alignHint}>
              <input type="checkbox" checked={align} onChange={event => onAlign(event.target.checked)} />
              {words.alignLabel}
            </label>
          </>
        )}
      </div>
      {known && calendar === "complete" && <p className="text-xs text-muted-foreground">{words.criteria}</p>}
      {known && unavailable.length > 0 && (
        <details className="text-sm text-muted-foreground" open={unavailable.some(each => each.source === source)}>
          <summary className="cursor-pointer">{words.unavailableSources}</summary>
          <ul className="space-y-1.5 pt-1">
            {unavailable.map(({ source: each, answer }) => {
              const context = { app: app.name, track: label, source: words.sourceWords[each], sourceId: each };
              const lead = reasonWords(words, answer?.state ?? "", context, answer?.sentence ?? "");
              return (
                <li key={each} id={`patch-policy-source-${each}`}>
                  <b className="font-medium">{words.sources[each]}:</b> {lead}
                  {answer?.sentence && answer.sentence !== lead && <span className="block text-xs">{words.serverSaid(answer.sentence)}</span>}
                </li>
              );
            })}
          </ul>
        </details>
      )}
    </div>
  );
}
