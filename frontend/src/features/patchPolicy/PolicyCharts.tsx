import { memo, type KeyboardEvent, type PointerEvent } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useLocale } from "@/i18n/LocaleContext";
import { useKeptState } from "./useKeptState";
import { isSliderStop, SLIDER_STOPS } from "./replay";
import { dayAfter, yTicks } from "./walk";

const bands = ["critical", "high", "medium", "low", "unknown"] as const;
type Band = (typeof bands)[number];
type Counts = Record<Band, number[]>;
type Props = {
  series: Record<string, Counts>;
  stop: string;
  onStop: (stop: string) => void;
  multiplier: number;
  scaled: boolean;
  since: string;
};

const colors: Record<Band, string> = {
  critical: "fill-[#ad3541] dark:fill-[#ff8585]",
  high: "fill-[#d7662b] dark:fill-[#ed8950]",
  medium: "fill-[#d4a01b] dark:fill-[#f0c857]",
  low: "fill-[#3579ab] dark:fill-[#61b2da]",
  unknown: "fill-[#75818c] dark:fill-[#adb9c5]"
};

const words = {
  en: {
    daily: "Open by severity", peak: "Peak by delay", peakHint: "Highest daily total in view",
    one: "Open CVEs · 1 Mac", many: (n: string) => `Projected CVE–device pairs · ${n} ${n === "1" ? "Mac" : "Macs"} with this app`,
    show: (days: string) => `Show ${days}`, highest: "peak", earlier: "Earlier dates", later: "Later dates", all: "All dates", open: "open",
    keys: "Use arrow keys to inspect each day. Home and End move to the first and last visible dates.",
    unavailable: "Daily counts are unavailable for this selection."
  },
  de: {
    daily: "Offen nach Schweregrad", peak: "Spitze je Wartezeit", peakHint: "Höchster Tageswert im angezeigten Zeitraum",
    one: "Offene CVEs · 1 Mac", many: (n: string) => `Hochgerechnete CVE-Geräte-Paare · ${n} ${n === "1" ? "Mac" : "Macs"} mit dieser App`,
    show: (days: string) => `${days} anzeigen`, highest: "Maximum", earlier: "Früherer Zeitraum", later: "Späterer Zeitraum", all: "Gesamt", open: "offen",
    keys: "Mit den Pfeiltasten tageweise navigieren. Pos1 und Ende springen zum ersten und letzten sichtbaren Tag.",
    unavailable: "Für diese Auswahl liegen keine Tageswerte vor."
  }
};

function complete(counts: Counts | undefined, days: number): counts is Counts {
  return !!counts && days > 0 && bands.every(band =>
    counts[band]?.length === days && counts[band].every(value => Number.isSafeInteger(value) && value >= 0));
}

function total(counts: Counts, day: number) {
  return bands.reduce((sum, band) => sum + counts[band][day], 0);
}

function peak(counts: Counts, start: number, end: number) {
  let max = 0;
  for (let day = start; day < end; day++) max = Math.max(max, total(counts, day));
  return max;
}

const control = "rounded-md px-2 py-1 text-xs font-medium hover:bg-muted disabled:opacity-40 aria-pressed:bg-primary aria-pressed:text-primary-foreground";

/** Both views use the same half-open interval of report days. A delay switch preserves
 *  the selected dates. Missing series never compete with measured zeros. */
export function PolicyCharts({ series, stop, onStop, multiplier, scaled, since }: Props) {
  const { t, locale } = useLocale();
  const text = words[locale];
  const num = new Intl.NumberFormat(locale).format;
  const selected = series[stop];
  const days = selected?.critical?.length ?? 0;
  const factor = scaled ? multiplier : 1;
  // Kept across the walk's reloads (useKeptState.ts), as is the day inspected in each span.
  const [span, setSpan] = useKeptState("chart.span", 90);
  const [page, setPage] = useKeptState("chart.page", 0);
  if (!complete(selected, days) || !Number.isSafeInteger(factor) || factor < 1) {
    return <p className="text-sm text-muted-foreground">{text.unavailable}</p>;
  }

  const width = span === 0 ? days : Math.min(span, days);
  const current = Math.min(page, Math.ceil(days / width) - 1);
  const end = days - current * width;
  const start = Math.max(0, end - width);
  const peaks = SLIDER_STOPS.flatMap(id => {
    const counts = series[id];
    return complete(counts, days) ? [{ id, value: peak(counts, start, end) * factor }] : [];
  });
  const maxPeak = Math.max(1, ...peaks.map(row => row.value));
  const unit = scaled ? text.many(num(factor)) : text.one;
  const name = isSliderStop(stop) ? t.patchPolicy.stops[stop] : stop;

  return (
    <section className="@container rounded-lg border bg-card" aria-label={unit}>
      <header className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <p className="text-sm font-medium">{unit}</p>
        {days > 30 && (
          <div className="flex flex-wrap items-center gap-1">
            {[30, 90, 0].filter(n => n < days).map(n => (
              <button type="button" key={n} className={control} aria-label={n ? text.show(t.vulnerabilities.days(n)) : text.all} aria-pressed={n === 0 ? width === days : width === n}
                onClick={() => { setSpan(n); setPage(0); }}>
                {n ? t.vulnerabilities.days(n) : text.all}
              </button>
            ))}
            <button type="button" className={control} aria-label={text.earlier} disabled={start === 0}
              onClick={() => setPage(current + 1)}><ChevronLeft size={16} aria-hidden /></button>
            <button type="button" className={control} aria-label={text.later} disabled={end === days}
              onClick={() => setPage(current - 1)}><ChevronRight size={16} aria-hidden /></button>
          </div>
        )}
      </header>
      <div className="grid @3xl:grid-cols-[minmax(0,1fr)_15rem]">
        <div className="min-w-0 p-4">
          <h3 className="font-semibold">{text.daily} · {name}</h3>
          <DailyBars key={`${since}:${start}:${end}`} counts={selected} since={since} start={start} end={end} factor={factor} />
        </div>
        <div className="border-t p-4 @3xl:border-t-0 @3xl:border-l">
          <h3 className="font-semibold">{text.peak}</h3>
          <p className="mb-2 text-xs text-muted-foreground">{text.peakHint}</p>
          <div className="grid grid-cols-[auto_minmax(0,1fr)_auto] gap-x-2">
            {peaks.map(({ id, value }) => (
              <button key={id} type="button" aria-pressed={id === stop} onClick={() => onStop(id)}
                aria-label={`${t.patchPolicy.stops[id]}, ${text.highest} ${num(value)} ${text.open}`}
                className="col-span-3 grid grid-cols-subgrid items-center rounded-md px-2 py-2 text-left text-xs tabular-nums hover:bg-muted aria-pressed:bg-primary/10 aria-pressed:font-semibold">
                <span>{t.patchPolicy.stops[id]}</span>
                <span aria-hidden className="h-2 rounded-sm bg-muted">
                  <span className={`block h-full rounded-sm ${id === stop ? "bg-primary" : "bg-muted-foreground/65"}`} style={{ width: `${100 * value / maxPeak}%` }} />
                </span>
                <span className="min-w-[4ch] text-right">{num(value)}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

/** The legend doubles as a persistent readout, including zero counts and unscored CVEs.
 *  One keyboard target covers all days, including days too narrow for a pointer. */
function DailyBars({ counts, since, start, end, factor }: {
  counts: Counts; since: string; start: number; end: number; factor: number;
}) {
  const { t, locale } = useLocale();
  const text = words[locale];
  const num = new Intl.NumberFormat(locale).format;
  const [day, setDay] = useKeptState(`chart.day.${since}.${start}.${end}`, end - 1);
  const days = end - start;
  const date = dayAfter(since, day);
  const sum = num(total(counts, day) * factor);
  const labels = { ...t.patchPolicy.severity, unknown: t.patchPolicy.unscored } as Record<Band, string>;
  const detail = bands.map(band => `${labels[band]} ${num(counts[band][day] * factor)}`).join(", ");
  const ticks = yTicks(peak(counts, start, end) * factor);
  const top = ticks[ticks.length - 1];
  const select = (next: number) => setDay(Math.max(start, Math.min(end - 1, next)));
  function point(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width > 0) select(start + Math.floor((event.clientX - box.left) / box.width * days));
  }
  function move(event: KeyboardEvent<HTMLDivElement>) {
    const positions: Record<string, number> = {
      ArrowLeft: day - 1, ArrowDown: day - 1, ArrowRight: day + 1, ArrowUp: day + 1,
      PageUp: day + 7, PageDown: day - 7, Home: start, End: end - 1
    };
    if (!Object.hasOwn(positions, event.key)) return;
    event.preventDefault();
    select(positions[event.key]);
  }

  return (
    <div className="text-xs tabular-nums">
      <p className="mt-1 text-muted-foreground">{date} · <strong className="text-foreground">{sum} {text.open}</strong></p>
      <ul className="my-3 flex flex-wrap gap-x-4 gap-y-1.5">
        {bands.map(band => (
          <li key={band} className="inline-flex items-center gap-1.5">
            <svg aria-hidden width="10" height="10"><rect width="10" height="10" rx="2" className={colors[band]} /></svg>
            <span className="text-muted-foreground">{labels[band]}</span>
            <b>{num(counts[band][day] * factor)}</b>
          </li>
        ))}
      </ul>
      <div className="mt-5 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
        <div aria-hidden className="relative text-muted-foreground">
          <span className="invisible">{num(top)}</span>
          {ticks.map(tick => <span key={tick} className="absolute right-0 translate-y-1/2" style={{ bottom: `${100 * tick / top}%` }}>{num(tick)}</span>)}
        </div>
        <div role="slider" tabIndex={0} aria-label={text.daily} aria-description={text.keys}
          aria-valuemin={1} aria-valuemax={days} aria-valuenow={day - start + 1}
          aria-valuetext={`${date}, ${sum} ${text.open}, ${detail}`}
          className="relative h-48 cursor-crosshair touch-pan-y"
          onPointerMove={point} onPointerDown={point} onKeyDown={move}>
          <svg aria-hidden className="h-full w-full overflow-visible" viewBox={`0 0 ${days} ${top}`} preserveAspectRatio="none">
            {ticks.map(tick => <line key={tick} x1={0} x2={days} y1={top - tick} y2={top - tick}
              className="stroke-border" vectorEffect="non-scaling-stroke" />)}
            <Stacks counts={counts} start={start} end={end} factor={factor} top={top} />
          </svg>
          <span aria-hidden className="absolute inset-y-0 w-px -translate-x-1/2 bg-foreground/70"
            style={{ left: `${100 * (day - start + 0.5) / days}%` }} />
        </div>
        <div className="col-start-2 mt-2 flex flex-wrap justify-between gap-1 text-muted-foreground">
          <span>{dayAfter(since, start)}</span>
          {days > 1 && <span>{dayAfter(since, end - 1)}</span>}
        </div>
      </div>
    </div>
  );
}

/** One rectangle per nonempty band per day, batched into five SVG paths even for three years. */
const Stacks = memo(function Stacks({ counts, start, end, factor, top }: {
  counts: Counts; start: number; end: number; factor: number; top: number;
}) {
  const width = end - start > 150 ? 1 : 0.84;
  const paths = { critical: "", high: "", medium: "", low: "", unknown: "" };
  for (let day = start; day < end; day++) {
    let bottom = top;
    for (const band of bands) {
      const height = counts[band][day] * factor;
      if (height === 0) continue;
      bottom -= height;
      paths[band] += `M${day - start + (1 - width) / 2} ${bottom}h${width}v${height}h-${width}Z`;
    }
  }
  return bands.map(band => <path key={band} className={colors[band]} d={paths[band]} />);
});
