import type { ReactNode } from "react";
import { Link } from "react-router";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useIntelligenceStore } from "@/features/system/intelligenceStore";
import { ExternalLink } from "@/components/ui/external-link";
import type { Translations } from "@/i18n/en";
import type { Locale } from "@/i18n/LocaleContext";
import { Subject } from "@/features/catalog/PatchAnswerCell";
import type { PatchAnswer } from "@/features/catalog/patchAnswer";
import { describeUpdate, type UpdateLine } from "@/features/vulnerabilities/appUpdate";
import { findingPath } from "@/features/vulnerabilities/findingId";
import { assertExhaustive, formatCorpusDate, type AppTitleUpdate, type AppUpdate, type AppVulnerability } from "@/features/vulnerabilities/types";

// Fixed status colours, never themed, per the dataviz palette the catalog's patch-state
// column already uses: good / warning / critical / neutral. `unknown_app` is the warning
// colour rather than the good one on purpose — "we did not look at this" is a gap in the
// answer, and a gap coloured green is the picture #251 exists to prevent.
const GOOD = "#0ca30c";
const WARNING = "#fab219";
const CRITICAL = "#d03b3b";

function Dot({ color }: { color: string }) {
  return <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: color }} />;
}

function Label({ color, children }: { color: string | null; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      {color ? <Dot color={color} /> : null}
      {children}
    </span>
  );
}

/**
 * What an update would do to these findings, beside them (#482) — in the same cell as the
 * count it is about, each line naming the title that names its release. `describeUpdate`
 * uses the stored per-title list, with the singular answer as a rollout fallback (#526).
 *
 * Three renderings and no fourth. **Exact** is a difference of the two id lists and says
 * both directions, because the newer build can carry more — the lab found Wireshark 4.2.0
 * at 17 findings and 4.6.0 at 94, so "closes 17" alone is the half that sells an upgrade.
 * **Net** is what a capped list on EITHER side gets: the difference of the uncapped
 * totals, labelled so nobody reads it as exact, with the hint saying why. A target the
 * corpus holds no row for reads in §4g's own words — outside the corpus, warning colour,
 * carrying the date — never in green, never a zero, never "closes all 17". Nothing beside
 * a row may upgrade a missing one (R-D), and that is as true of the target as of the
 * build; a target nobody looked up is not a missing row, and prints nothing at all.
 */
function UpdateLines({ lines, corpusDate, t }: { lines: UpdateLine[]; corpusDate: string; t: Translations }) {
  const copy = t.vulnerabilities;
  return (
    <>
      {lines.map((line) => (
        <span key={`${line.subject?.id ?? "reference"}:${line.version}`} className="block text-xs">
          {line.unknown ? (
            <Label color={WARNING}>
              <span className="text-muted-foreground">{copy.updateUnknown(line.version, corpusDate)}</span>
            </Label>
          ) : line.closes !== null && line.opens !== null ? (
            <span className="text-muted-foreground">{copy.updateCloses(line.version, line.closes, line.opens)}</span>
          ) : line.net !== null ? (
            <span className="text-muted-foreground" title={copy.updateNetHint}>
              {copy.updateNet(line.version, line.net)}
            </span>
          ) : null}
          <Subject title={line.subject} hint={t.catalog.latestSubjectHint} t={t} />
        </span>
      ))}
    </>
  );
}

/** How many finding ids to name before collapsing the rest into a count. */
const IDS_SHOWN = 3;

/**
 * One app's vulnerability state, for a table cell (#251).
 *
 * Three states, three renderings, and the compiler is what keeps them three: the switch is
 * exhaustive over the discriminated union, and `counts` exists on the `covered` branch
 * alone — so "0 findings" cannot be printed for an app nobody assessed even by accident.
 * That is `docs/vulnerabilities.md` §4a made structural instead of remembered.
 *
 * A clean bill and an unassessed app differ in colour, in wording and in whether they
 * carry a date: `covered` with nothing found says we looked, and when; `off` says nobody
 * looked, and shows no date at all rather than borrowing today's.
 */
export function AssessmentCell({
  vuln,
  t,
  locale,
  row,
  separateColumns = false
}: {
  vuln: AppVulnerability;
  /** In Current findings, KEV and publication age each have their own column. */
  separateColumns?: boolean;
  t: Translations;
  locale: Locale;
  /** The row this cell is about, when the surface wants the update line too (#482). Legal
   *  only where each row is one build at `key_full` grain — the device page's apps and the
   *  application record's builds. The catalog passes nothing and paints nothing new. */
  row?: (PatchAnswer & { vulnUpdate: AppUpdate | null; vulnUpdates?: AppTitleUpdate[] }) | null;
}) {
  const copy = t.vulnerabilities;
  const updates = row ? describeUpdate(vuln, row.vulnUpdate, row, row.vulnUpdates) : [];

  switch (vuln.assessment) {
    case "off":
      // No answer, and no date to pretend with. The cell does not say which of the two
      // causes it is — a corpus nobody loaded, or one this organization's sharing does
      // not earn — because it cannot tell from the block, and the banner above says both.
      return (
        <div className="space-y-0.5">
          <Label color={null}>
            <span className="text-muted-foreground">{copy.stateOff}</span>
          </Label>
          <span className="block text-xs text-muted-foreground">{copy.stateOffReason}</span>
        </div>
      );

    case "unknown_app":
      // Outside the corpus, dated — and deliberately not a zero.
      return (
        <div className="space-y-0.5">
          <Label color={WARNING}>{copy.stateUnknownApp}</Label>
          <span className="block text-xs text-muted-foreground">
            {copy.notInCorpusOf(formatCorpusDate(vuln.corpusAsOf, locale))}
          </span>
        </div>
      );

    case "covered": {
      const { counts, daysOldestPublished, vulnIDs, vulnIDsTruncated } = vuln;
      const corpusDate = formatCorpusDate(vuln.corpusAsOf, locale);
      const checked = copy.checkedAgainstCorpusOf(corpusDate);

      if (counts.total === 0) {
        // A clean bill — honest precisely because `covered` says we looked, and dated so
        // a reader can see how old the looking is.
        return (
          <div className="space-y-0.5">
            <Label color={GOOD}>{copy.stateCoveredClean}</Label>
            {/* A clean build is exactly where "opens 94" earns its place: updating can
                ADD findings, and nothing else on the page would say so. */}
            <UpdateLines lines={updates} corpusDate={corpusDate} t={t} />
            <span className="block text-xs text-muted-foreground">{checked}</span>
          </div>
        );
      }

      const named = vulnIDs.slice(0, IDS_SHOWN);
      const rest = vulnIDs.length - named.length;
      return (
        <div className="space-y-0.5">
          <Label color={CRITICAL}>
            {copy.findings(counts.total)}
            {!separateColumns && counts.kev > 0 ? <span className="text-xs font-medium">· {copy.kev(counts.kev)}</span> : null}
          </Label>
          {separateColumns || daysOldestPublished.total === null ? null : (
            <span className="block text-xs text-muted-foreground">
              {copy.oldestPublished(daysOldestPublished.total)}
            </span>
          )}
          <span className="block font-mono text-xs text-muted-foreground">
            {/* Every named id is a lookup (#533); the ids past `IDS_SHOWN` stay a count with no links. */}
            {named.map((id, index) => <span key={id}>{index > 0 ? ", " : ""}<Link className="hover:underline" to={findingPath(id)}>{id}</Link></span>)}
            {rest > 0 ? ` ${copy.moreIds(rest)}` : ""}
            {/* The cap bit: the count above is every finding, the list below is not. */}
            {vulnIDsTruncated ? ` · ${copy.idsCapped}` : ""}
          </span>
          <UpdateLines lines={updates} corpusDate={corpusDate} t={t} />
          <span className="block text-xs text-muted-foreground">{checked}</span>
        </div>
      );
    }

    default:
      return assertExhaustive(vuln);
  }
}

/**
 * The corpus's edge, in words, above the rows it governs (#251).
 *
 * The stamp and the rows come from one response, so this banner can never date a column
 * the server answered from a different corpus. `corpusAsOf === null` is not an error state
 * and must not read as one: it is the honest state of every container shipping today, and
 * the copy says what is not known rather than leaving a green-looking table to imply a
 * clean fleet.
 *
 * A missing date does not identify which access path or delivery step is responsible.
 * The intelligence store holds the server's preview status for readers with SYSTEM_READ.
 */
export function CorpusBanner({ corpusAsOf, t, locale, cutoff }: { corpusAsOf: string | null; t: Translations; locale: Locale; cutoff?: string }) {
  const copy = t.vulnerabilities;
  const canReadSettings = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const paidPreview = useIntelligenceStore(state => state.enabled);
  const dated = corpusAsOf === null ? null : formatCorpusDate(corpusAsOf, locale);

  // Keep the date and its limit visible on dense findings lists. A missing
  // assessment always gets the full banner and its permission-aware guidance.
  if (dated && cutoff) {
    return (
      <details className="space-y-1 rounded-lg border bg-card px-3 py-2 text-sm text-muted-foreground">
        <summary className="cursor-pointer">
          <span className="font-medium text-foreground">{copy.corpusHeading(dated)}</span> · {cutoff}
        </summary>
        <p>{copy.corpusBody(dated)}</p>
        <p>{copy.edge(dated)}</p>
      </details>
    );
  }

  return (
    <div className="rounded-lg border bg-card p-3">
      <p className="text-sm font-medium">{dated === null ? copy.corpusHeadingNone : copy.corpusHeading(dated)}</p>
      <p className="mt-1 text-sm text-muted-foreground">{dated === null ? copy.corpusBodyNone : copy.corpusBody(dated)}</p>
      {/* The differentiator, said plainly: what the product does not know, dated. */}
      <p className="mt-1 text-sm text-muted-foreground">{dated === null ? copy.edgeNone : copy.edge(dated)}</p>
      {dated === null && (
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer font-medium">{copy.whySummary}</summary>
          <div className="mt-2 space-y-2 text-muted-foreground">
            <p>{copy.whyNoCorpus}</p>
            {canReadSettings && <Link className="underline" to="/settings/data-sharing">{t.nav.dataSharing}</Link>}
            <p>{copy.whyNoSwitch}</p>
            {paidPreview && canReadSettings && <p>{copy.paidAccess}{" "}
              <Link className="underline" to="/settings/data-sharing#intelligence-access">{t.nav.intelligenceAccess}</Link>
            </p>}
            <p>
              <ExternalLink href={VULNERABILITIES_ACCESS_GUIDE}>{copy.whyLink}</ExternalLink>
            </p>
          </div>
        </details>
      )}
    </div>
  );
}

const VULNERABILITIES_ACCESS_GUIDE = "https://github.com/LoonSecIO/LoonInspect/blob/main/docs/vulnerabilities.md#assessment-access-in-15x";
