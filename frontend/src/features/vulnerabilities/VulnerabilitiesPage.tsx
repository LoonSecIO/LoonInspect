import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { LoonLoading } from "@/components/icons/LoonLoading";
import { ApiError, apiRequest } from "@/config/api";
import { useAuthStore, useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { listCatalog } from "@/features/catalog/api";
import { LatestCell, PatchAnswerCell, Subject } from "@/features/catalog/PatchAnswerCell";
import type { CatalogBand, CatalogEntry, CatalogListResponse, CatalogVulnFilter } from "@/features/catalog/types";
import { AssessmentCell, CorpusBanner } from "@/features/vulnerabilities/AppAssessment";
import { closesCell, describeUpdate } from "@/features/vulnerabilities/appUpdate";
import { leverParams, type VulnPromptFilters } from "@/features/vulnerabilities/prompt";
import { SearchBox } from "@/features/vulnerabilities/SearchBox";
import type { AppChip, NumbersRead, PostureRow } from "@/features/vulnerabilities/pageBands";
import { NUMBER_KEYS, VULN_KEYS, agedList, emptySays, exploreByApp, listQuery, payoffList, planNumbers, readNumbers } from "@/features/vulnerabilities/pageBands";
import { findingsCopy } from "./findingsCopy";
import { carrierHref, readFailure, recordHref, type ReadFailure, type Refusal } from "./scope";
import { appQuery, groupingOf, type Grouping } from "./byApp";
import { appliedScope, useCoverage } from "./coverage";
import { AppsWithFindings } from "./FindingsByApp";
import { Coverage, DeviceFilter } from "./FindingsScope";
import { pageView, type Load } from "@/features/vulnerabilities/pageView";
import { ReportMatch, RequestCoverage } from "@/features/submissions/SubmissionDialog";
import { useIntelligenceStore } from "@/features/system/intelligenceStore";
import { useLocale, type Locale } from "@/i18n/LocaleContext";
import type { Translations } from "@/i18n/en";

/**
 * Posture › Vulnerabilities — the fleet ranking the Catalog tab cannot show (#529), in the
 * format Kyle drew from Wiz's Vulnerability Database (#538) — three reads, each with words.
 *
 * The Catalog sorts its vulnerability column client-side over the page in hand; this list is
 * filtered and ordered by the server over every build the tenant has. One row is one BUILD
 * and never one CVE: that is the grain the container holds and the grain a Mac admin acts
 * on, since you push an app update.
 *
 * Three states before a row is drawn, in this order: nothing answers (the `409` — the banner
 * and its *why* block alone, because an empty table under a filter reads as *nothing found*,
 * §4a); loaded but nothing judged against it yet (`vulnJudged` false — one sentence, no
 * list); judged — which is `pageView`, beside this file. Then three ranked bands: most exposed,
 * easily patchable (#532 — what an update would close, times the Macs it reaches) and longest
 * exposed. The search box and its **AI** lever are `SearchBox.tsx` (#533, #534): with the lever
 * on the box holds a question, and the `q` below comes from the answer it applied rather than
 * from what is typed. Nothing sums a band and nothing sums findings across builds (§4g).
 *
 * Above the lists, one sentence says how many installed builds the corpus checked and how many
 * have no verdict, and a device filter narrows every list to some Macs (`FindingsScope.tsx`). Both
 * count builds, from totals one response already carries.
 *
 * The first list is grouped by app unless the address says `group=build`: one row per app, with its
 * builds behind the row (`FindingsByApp.tsx`). That holds wherever the filter means something one
 * grain up, which `byApp.ts` decides; every other list here is a list of builds, as above.
 */

const TOP = 10;
const PAGE = 50;
/** One request per pause, not one per keystroke: the search is a server read. */
const TYPING_MS = 300;

/** *Popular filters*: each chip is one whole URL state, so a filtered list is a link somebody can
 *  send. `band` narrows inside `findings`, never beside it. */
const POPULAR = [{ vuln: "kev", band: null, jamf: null, label: "filterKev" }, { vuln: "findings", band: "critical", jamf: null, label: "filterCritical" },
  { vuln: "unknown_app", band: null, jamf: null, label: "stateUnknownApp" }, { vuln: "clean", band: null, jamf: null, label: "stateCoveredClean" },
  // #532: the ranked section as a chip, and its opposite. The fix path is the column a Mac
  // fleet has, so its ABSENCE is the fact worth a chip of its own — findings with no managed
  // remediation, which is the Catalog's own `jamf=unmatched` narrowing `findings`.
  { vuln: "patchable", band: null, jamf: null, label: "filterPatchable" },
  { vuln: "findings", band: null, jamf: "unmatched", label: "filterNoFixPath" }] as const;

const FILTERS: CatalogVulnFilter[] = ["findings", "kev", "unknown_app", "clean", "patchable"];
const BANDS: CatalogBand[] = ["critical", "high", "medium", "low"];
/** Stable across renders, so the permission selector does not re-run on every store write. */
const NO_PERMISSIONS: string[] = [];

const chip = (on: boolean) =>
  `rounded-full border px-3 py-1 text-sm ${on ? "border-foreground bg-foreground text-background" : "hover:bg-muted"}`;
/** A filter move keeps the device filter and the grouping: a chip or an answer replaces the list
 *  filters, and neither whose Macs are being read nor how the list is grouped is one of them. */
function inScope(next: URLSearchParams, scope: string | undefined, group: Grouping): URLSearchParams {
  if (scope !== undefined) next.set("deviceScope", scope);
  if (group === "build") next.set("group", "build");
  return next;
}
const exposedDays = (entry: CatalogEntry, t: Translations) =>
  entry.vuln.assessment === "covered" && entry.vuln.daysOldestPublished.total !== null ? t.vulnerabilities.days(entry.vuln.daysOldestPublished.total) : "—";
/** *Seen here* (#591) — the other clock: days since this pod's oldest OPEN ledger row on the build, counted on the
 *  server; a dash where there is none, which is not 0 and is § 18's own step. NOT narrowed to `covered` as `exposedDays`
 *  is — the server answers from the ledger, not from the block on the row. */
const seenHere = (entry: CatalogEntry, t: Translations) =>
  entry.seenHereDays == null ? "—" : t.vulnerabilities.days(entry.seenHereDays);

/** The four bands as small counts, reachable only inside the `covered` narrowing — there is
 *  no branch here in which an unassessed build contributes a zero (§4a). */
function Bands({ entry, t }: { entry: CatalogEntry; t: Translations }) {
  if (entry.vuln.assessment !== "covered" || entry.vuln.counts.total === 0) return null;
  const { severity } = entry.vuln.counts;
  const copy = t.vulnerabilities;
  const named: [string, number][] = [
    [copy.bandCritical, severity.critical],
    [copy.bandHigh, severity.high],
    [copy.bandMedium, severity.medium],
    [copy.bandLow, severity.low]
  ];
  const shown = named.filter(([, count]) => count > 0).map(([label, count]) => `${label} ${count}`);
  return <span className="block text-xs text-muted-foreground">{shown.join(" · ")}</span>;
}

/** A row's submission actions (#623): SYSTEM_WRITE, the v2 preview with INTELLIGENCE_SUBMISSIONS (#692) as `enabled`,
 *  and the release its list's answers were judged under. */
type Acts = { scope?: string; canWrite: boolean; enabled: boolean; release: string | null };

/** One row of *Most exposed* and *Longest exposed*: the count, the Macs, the age and the fix path.
 *  Lifted out of the table body unchanged so the ranked list can put its own row in the same
 *  `<tbody>` — both are six columns, and which one is drawn is `payoffList`'s single decision. */
function ExposedRow({ entry, t, locale, canWrite, enabled, release, scope }: { entry: CatalogEntry; t: Translations; locale: Locale } & Acts) {
  return (
    <tr className="border-b align-top last:border-0">
      <td className="px-4 py-2">
        <Link to={recordHref(entry.appHash, scope)} className="font-medium hover:underline">{entry.name} {entry.version}</Link>
        <span className="block font-mono text-xs text-muted-foreground">{entry.bundleId}</span></td>
      <td className="px-4 py-2">
        {/* The ONE rendering of the three states here, handed the row so #482's update line
            prints beside the count it is about. */}
        <AssessmentCell vuln={entry.vuln} row={entry} t={t} locale={locale} separateColumns />
        <Bands entry={entry} t={t} />
        <RequestCoverage entry={entry} canWrite={canWrite} enabled={enabled} t={t} />
        <ReportMatch entry={entry} canWrite={canWrite} enabled={enabled} release={release} t={t} /></td>
      <td className="px-4 py-2 tabular-nums">{entry.vuln.assessment === "covered" && entry.vuln.counts.kev > 0 ? entry.vuln.counts.kev : "—"}</td>
      <td className="px-4 py-2 tabular-nums">
        <Link to={carrierHref(entry.appHash, scope, entry.versionHash)} className="hover:underline">{entry.deviceCount}</Link></td>
      <td className="px-4 py-2 tabular-nums">{exposedDays(entry, t)}</td>
      <td className="px-4 py-2 tabular-nums">{seenHere(entry, t)}</td>
      <td className="px-4 py-2">
        <LatestCell answer={entry} t={t} />
        <PatchAnswerCell answer={entry} t={t} locale={locale} /></td>
    </tr>
  );
}

/** One ranked row of *Easily patchable* (#532): what it carries, what it would become, and
 *  what that closes. The update line is the REFERENCE title's target and only it — the
 *  in-branch second line is #482's open cut, and `appUpdate.ts` says whose ruling it waits on.
 *
 *  Nothing here sums anything (§4g): the section prints each row's own difference, and the
 *  fleet's closure figure is a posture key to rule rather than an aggregate to compute. */
function PatchableRow({ entry, t, canWrite, enabled, release, scope }: { entry: CatalogEntry; t: Translations } & Acts) {
  const [line] = describeUpdate(entry.vuln, entry.vulnUpdate, entry);
  const closes = closesCell(line, t.vulnerabilities);
  return (
    <tr className="border-b align-top last:border-0">
      <td className="px-4 py-2">
        <Link to={recordHref(entry.appHash, scope)} className="font-medium hover:underline">{entry.name} {entry.version}</Link>
        <span className="block font-mono text-xs text-muted-foreground">{entry.bundleId}</span></td>
      {/* Reachable inside the `covered` narrowing alone: the filter serves no other state, and
          the type still refuses to let one print a count (§4a). */}
      <td className="px-4 py-2 tabular-nums">{entry.vuln.assessment === "covered" ? entry.vuln.counts.total : "—"}
        <ReportMatch entry={entry} canWrite={canWrite} enabled={enabled} release={release} t={t} /></td>
      <td className="px-4 py-2 tabular-nums">
        <Link to={carrierHref(entry.appHash, scope, entry.versionHash)} className="hover:underline">{entry.deviceCount}</Link></td>
      <td className="px-4 py-2">{line ? line.version : "—"}
        <Subject title={line?.subject ?? null} hint={t.catalog.latestSubjectHint} t={t} /></td>
      <td className="px-4 py-2 tabular-nums" title={closes?.hint ?? undefined}>{closes ? closes.text : "—"}</td>
      <td className="px-4 py-2 tabular-nums">{exposedDays(entry, t)}</td>
      <td className="px-4 py-2 tabular-nums">{seenHere(entry, t)}</td>
    </tr>
  );
}

/** One list's rows (`ranked`: *Easily patchable*'s) with their submission actions' two gates, SYSTEM_WRITE as the
 *  routes require and the v2 preview (#623) with its own submissions switch (#692), and the release THIS list's
 *  answers were judged under: a list can hand on no `corpusRelease` but its own. Exported so the node lane renders
 *  the gates with the rows (#686). */
export function ListRows({ list, ranked, t, locale, scope }: { scope?: string; list: CatalogListResponse; ranked: boolean; t: Translations; locale: Locale }) {
  const canWrite = useHasPermission(PERMISSIONS.SYSTEM_WRITE);
  const enabled = useIntelligenceStore((state) => state.enabled && state.submissions);
  const acts: Acts = { scope, canWrite, enabled, release: list.corpusRelease ?? null };
  return list.items.map((entry) =>
    ranked ? <PatchableRow key={entry.id} entry={entry} t={t} {...acts} /> : <ExposedRow key={entry.id} entry={entry} t={t} locale={locale} {...acts} />);
}

/** *Most exposed*'s seven columns by build, which an app's builds are drawn under too. */
const exposedColumns = (copy: Translations["vulnerabilities"]) =>
  [copy.colBuild, copy.colFindings, copy.colKev, copy.colMacs, copy.colOldest, copy.colSeenHere, copy.colFix];

/** One app's installed builds, under its row in the by-app list: the build list's own columns and
 *  rows, so a build reads the same wherever it is drawn. */
function AppBuilds({ list, t, locale, scope }: { scope?: string; list: CatalogListResponse; t: Translations; locale: Locale }) {
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-muted-foreground">
        <tr>{exposedColumns(t.vulnerabilities).map((label) => <th key={label} className="px-4 py-2 font-medium">{label}</th>)}</tr>
      </thead>
      <tbody><ListRows scope={scope} list={list} ranked={false} t={t} locale={locale} /></tbody>
    </table>
  );
}

export function VulnerabilitiesPage() {
  const { t, locale } = useLocale();
  const short = findingsCopy[locale];
  const copy = t.vulnerabilities;
  // A plain text box over the catalog's own `q` (name, bundle id, version). An id-shaped
  // query is routed to the by-id page by #533 and the AI lever is #534 — said here rather
  // than drawn as a control with nothing behind it.
  const [term, setTerm] = useState("");
  // What the box IS, and what the lever applied. With the lever on the typed text is a
  // question, so it must never reach the lists as a search: `search` is the one `q` they read.
  const [asks, setAsks] = useState(false);
  const [askedFor, setAskedFor] = useState("");
  const search = listQuery(asks, term, askedFor);
  // What *See all* pressed. Whether the build list IS expanded is `expanded`, below.
  const [wide, setWide] = useState(false);
  const [order, setOrder] = useState<"exposure" | "age">("exposure");
  const [page, setPage] = useState(1);
  const [answer, setAnswer] = useState<CatalogListResponse | null>(null);
  const [load, setLoad] = useState<Load>("loading");
  const panel = useRef<HTMLElement>(null);
  const [refused, setRefused] = useState<Refusal | null>(null);
  const [oldest, setOldest] = useState<CatalogListResponse | null>(null);
  const [oldestFailed, setOldestFailed] = useState<ReadFailure | null>(null);
  const [patchable, setPatchable] = useState<CatalogListResponse | null>(null);
  const [patchableFailed, setPatchableFailed] = useState<ReadFailure | null>(null);
  const [chips, setChips] = useState<AppChip[]>([]);
  const [params, setParams] = useSearchParams();
  const vuln = FILTERS.find((value) => value === params.get("vuln")) ?? "findings";
  const band = BANDS.find((value) => value === params.get("band")) ?? null;
  const byAge = agedList(wide, order, vuln, band);
  // #532's two chips, in the URL beside the other two so a ranked or unmatched list is a link
  // somebody can send. The chip writes `order=payoff` and the filter carries its own ranking, so
  // an address that lost the order on the way is still this list and not *Most exposed* twice.
  const jamf = params.get("jamf") === "unmatched" ? "unmatched" : null;
  // The device filter, in the address as Devices › Applications spells it. Every list below and the
  // coverage line are read inside it; the nightly figures at the foot are not, and say so.
  const scope = appliedScope(params);
  const [retry, setRetry] = useState(0);
  const canScope = useHasPermission(PERMISSIONS.DEVICE_READ);
  const byPayoff = payoffList(vuln);
  // How the first list is grouped. By app holds only where the filter has a meaning one grain up
  // and the list is not *Longest exposed*, which is a list of builds. Derived and never stored, as
  // `byAge` is, so the address alone decides which list this is.
  const group = groupingOf(params);
  const perApp = appQuery(vuln, band, jamf);
  const canGroup = perApp !== null && !byAge;
  const byApp = canGroup && group === "app";
  // The by-app list pages itself, so the build list behind it is never the expanded one.
  const expanded = wide && !byApp;
  const permissions = useAuthStore((state) => state.user?.permissions ?? NO_PERMISSIONS);
  const plansNumbers = useMemo(() => planNumbers(permissions), [permissions]);
  const [numbers, setNumbers] = useState<NumbersRead | null>(null);
  const [numbersFailed, setNumbersFailed] = useState(false);

  // A moved input re-reads, and the page has to read as asking rather than leave the last
  // term's rows standing as this one's. Adjusted during the render that moved it, keyed on
  // the effect's whole dependency array — the frontend rule in CONTRIBUTING.md, and the
  // reason it is there (#479). From inside the effect's timer it would land a debounce late,
  // so the previous answer would paint as settled under the new term for all 300ms.
  const [asked, setAsked] = useState({ term: search, vuln, band, byAge, byPayoff, jamf, scope, expanded, page, retry });
  if (asked.term !== search || asked.vuln !== vuln || asked.band !== band || asked.byAge !== byAge || asked.byPayoff !== byPayoff || asked.jamf !== jamf || asked.scope !== scope || asked.expanded !== expanded || asked.page !== page || asked.retry !== retry) {
    setAsked({ term: search, vuln, band, byAge, byPayoff, jamf, scope, expanded, page, retry });
    setLoad("loading");
    setRefused(null);
    // The two bands below re-read with it, so their rows and their error lines go too.
    setOldest(null); setOldestFailed(null);
    setPatchable(null); setPatchableFailed(null);
  }

  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      // `search` is already the `q` a request may run with — `listQuery` drops an id, which was
      // never a filter — so this is the blank-to-absent step and nothing else.
      const q = search.trim() || undefined;
      listCatalog({ vuln, band: band ?? undefined, jamf: jamf ?? undefined, order: byPayoff ? "payoff" : byAge ? "age" : "exposure", q, deviceScope: scope, page: expanded ? page : 1, pageSize: expanded ? PAGE : TOP })
        .then((response) => {
          if (cancelled) return;
          setAnswer(response);
          setLoad("ready");
          // From the rows in hand, and only while nothing is typed, so pressing one chip does not
          // dissolve the row it came from (§4g: no tenant-wide aggregate).
          if (!q) setChips(exploreByApp(response.items));
        })
        .catch((error: unknown) => {
          // The 409 is a STATE, never an error message: nothing is answering for this
          // organization, which the banner below says in words and names both causes for.
          if (cancelled) return;
          const failure = readFailure(error, scope);
          setRefused(failure === "failed" ? null : failure);
          setLoad(error instanceof ApiError && error.status === 409 ? "silent" : "failed");
        });
      // Always `findings`: a build with no finding has no publication date to be oldest of.
      if (expanded) return;
      listCatalog({ vuln: "findings", order: "age", q, deviceScope: scope, pageSize: TOP })
        .then((response) => { if (!cancelled) { setOldest(response); setOldestFailed(null); } })
        // Its own request, so its own failure — in words, because a blank box is three answers.
        .catch(error => { if (!cancelled) { setOldest(null); setOldestFailed(readFailure(error, scope)); } });
      // And the ranked fix path (#532), always under its own order: the filter and the order
      // are one answer, since *easily patchable* in exposure order is a list nobody asked for.
      listCatalog({ vuln: "patchable", order: "payoff", q, deviceScope: scope, pageSize: TOP })
        .then((response) => { if (!cancelled) { setPatchable(response); setPatchableFailed(null); } })
        .catch(error => { if (!cancelled) { setPatchable(null); setPatchableFailed(readFailure(error, scope)); } });
    }, TYPING_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [search, vuln, band, byAge, byPayoff, jamf, scope, expanded, page, retry]);

  useEffect(() => {
    if (!plansNumbers) return;
    let cancelled = false;
    apiRequest<{ items: PostureRow[] }>(`/posture?keys=${NUMBER_KEYS.join(",")}`)
      .then((tape) => !cancelled && setNumbers(readNumbers(tape.items)))
      .catch(() => !cancelled && setNumbersFailed(true));
    return () => { cancelled = true; };
  }, [plansNumbers]);

  const shown = pageView(load, answer, scope !== undefined);
  const coverage = useCoverage(scope, shown.controls, retry);
  // An identical refusal shared by the lists is announced once. Coverage is read
  // independently of search, so its own refusal belongs on the coverage line.
  const refusals = new Set([refused, patchableFailed, oldestFailed].flatMap(
    failure => failure && failure !== "failed" ? [failure.refused ?? short.refused] : [],
  ));
  const coverageMessage = coverage && coverage !== "failed" && "refused" in coverage
    ? coverage.refused ?? short.refused : null;
  // The coverage line describes only that count. It cannot stand in for a
  // refused app list or a failed build expansion, even with the same reason.
  const editorReported = coverageMessage ? new Set([...refusals, coverageMessage]) : refusals;
  const emptyKey = emptySays(vuln, band, jamf, search);
  const emptyMessage = emptyKey === "easilyPatchableNone" || emptyKey === "noFixPathNone" ? short[emptyKey] : copy[emptyKey];
  const rows = shown.rows && answer !== null ? answer.items : [];
  const total = answer?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE));
  // One line for what is happening, written once and placed where the reader is looking: in
  // the table's body while the table is up, on its own while there is no table yet.
  const status = load === "loading" ? copy.loading : load === "failed" && !refused ? copy.errorLoading : null;
  const statusClass = load === "failed" ? "text-destructive" : "text-muted-foreground";
  const oldestTotal = oldest?.total ?? 0;
  // The band's three answers told apart — its own read failed, it has not come back, it came back
  // with nothing — because one blank box standing for all three is three different things.
  const oldestSays = load === "loading" ? copy.loading : oldestFailed === "failed" ? copy.longestExposedFailed : oldestFailed ? null : oldest === null ? copy.loading : oldestTotal === 0 ? copy.longestExposedNone : null;
  const patchableTotal = patchable?.total ?? 0;
  // The same three answers told apart for the ranked band, and the empty one is a statement:
  // nothing here has an update that closes more than it opens (§18 says what to check).
  const patchableSays = load === "loading" ? copy.loading : patchableFailed === "failed" ? copy.easilyPatchableFailed : patchableFailed ? null : patchable === null ? copy.loading : patchableTotal === 0 ? short.easilyPatchableNone : null;
  // Parallel to `NUMBER_KEYS`, a fixed tuple in the order the foot prints.
  const labels = [copy.numAppsAffected, copy.numAppsKev, copy.numAppsUnknown, copy.numDevicesAffected, copy.numFindingsOpen, copy.numFindingsNew, copy.numFindingsResolved];

  // The lever's own two moves, stable across renders because `SearchBox` announces its mode
  // from an effect. An answer is one whole URL state, as a Popular filter chip is: it replaces
  // the filters rather than merging into them, and the ranked bands close so the one list the
  // answer counted is the one on screen.
  const onMode = useCallback((next: boolean) => { setAsks(next); setAskedFor(""); setPage(1); }, []);
  const onApply = useCallback((filters: VulnPromptFilters) => {
    setAskedFor(filters.q ?? "");
    // By build, whatever the grouping was: the answer's count is `GET /api/catalog`'s, in builds,
    // and the list under it has to be the one that was counted.
    setParams(inScope(leverParams(filters), scope, "build"));
    // `age` is this page's expanded list of builds with findings and nothing else
    // (`agedList`) — where its own *See all* sends it; set anywhere else it is ignored.
    const aged = filters.order === "age";
    setOrder(aged ? "age" : "exposure");
    setWide(aged);
    setPage(1);
  }, [setParams, scope]);

  function filterTo(next: CatalogVulnFilter | null, nextBand: CatalogBand | null, nextJamf: string | null = null) {
    // One chip is one whole URL state: pressing another replaces it rather than adding to it.
    // `patchable` carries its order, because the ranking is the half that makes it an answer.
    setParams(inScope(new URLSearchParams([...(next ? [["vuln", next]] : []), ...(nextBand ? [["band", nextBand]] : []),
      ...(nextJamf ? [["jamf", nextJamf]] : []), ...(next === "patchable" ? [["order", "payoff"]] : [])]), scope, group)); setPage(1);
  }

  function groupTo(next: Grouping) {
    const moved = new URLSearchParams(params);
    moved.delete("group");
    // Each grouping opens on its own first ten: an expanded build list is not what *By app* asked for.
    setParams(inScope(moved, undefined, next)); setWide(false); setOrder("exposure"); setPage(1);
  }

  function scopeTo(next: string | undefined) {
    // Applying the same JSON retries even a transient refusal, without clearing
    // the connection, moving the page or pushing a duplicate history entry.
    if (next !== undefined && next === scope) {
      if (!shown.controls) panel.current?.focus();
      setRetry(previous => previous + 1);
      return;
    }
    if (next === undefined && (!shown.controls || !canScope)) panel.current?.focus();
    const moved = new URLSearchParams(params);
    moved.delete("deviceScope");
    setParams(inScope(moved, next, "app")); setPage(1);
  }

  return (
    <section ref={panel} tabIndex={-1} aria-label={short.current} className="space-y-3">

      {/* One date governs the page; `silent` has none to give, and until a read comes back
          there is none to claim either — a banner drawn on `null` says *nothing is answering
          for this organization*, which is not what a request in flight knows. */}
      {shown.banner && <CorpusBanner cutoff={short.cutoff} corpusAsOf={load === "silent" ? null : (answer?.corpusAsOf ?? null)} t={t} locale={locale} />}

      {shown.notJudged && <p role="status" className="text-sm text-muted-foreground">{short.pending}</p>}
      {/* Before `shown.controls`, this is always the page's first read, never a refetch —
          pageView.ts's `controls` only turns on once an answer has arrived. So this is the
          one spot on this page that draws the beating loon (#720); the table body's own
          `status` row below is a refetch under a changed filter, and the search box stays
          mounted through it on purpose (pageView.ts). */}
      {!shown.controls && status !== null && (
        <p className={`text-sm ${statusClass}`}>{load === "loading" ? <LoonLoading label={status} /> : status}</p>
      )}

      {[...refusals].map(reason => <p key={reason} role="alert" className="text-sm text-destructive">{reason}</p>)}
      {shown.offerClear && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="text-sm underline underline-offset-4" onClick={() => scopeTo(scope)}>{short.refreshFiltered}</button>
          <button type="button" className="text-sm underline underline-offset-4" onClick={() => scopeTo(undefined)}>{short.macsClear}</button>
        </div>
      )}

      {shown.controls && (
        <>
          {/* Before the first row: a short list is a short problem only if the corpus saw the rest. */}
          {coverageMessage && !refusals.has(coverageMessage) && (
            <p role="status" className="text-sm text-muted-foreground">{short.coverageUnavailable} <span>{coverageMessage}</span></p>
          )}
          <Coverage read={coverage && coverage !== "failed" && "refused" in coverage ? null : coverage} scoped={scope !== undefined} viewing={vuln === "unknown_app"} onShow={() => filterTo("unknown_app", null)} locale={locale} />

          <SearchBox term={term} onTerm={(next) => { setTerm(next); setPage(1); }} onMode={onMode} onApply={onApply}
            shown={{ vuln, band, jamf, order: byPayoff ? "payoff" : byAge ? "age" : "exposure" }} />

          {/* Heading and chips stand or fall together: no bordered empty row where a band was.
              Hidden while the box holds a question: a chip sets the search, and the search is
              then the answer's, so pressing one would light a chip and filter nothing. */}
          {chips.length > 0 && !asks && (
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-medium text-muted-foreground">{copy.exploreByApp}</h2>
              {chips.map(({ name }) => (
                <button key={name} type="button" aria-pressed={term === name} className={chip(term === name)}
                  onClick={() => { setTerm(term === name ? "" : name); setPage(1); }}>{name}</button>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-medium text-muted-foreground">{copy.popularFilters}</h2>
            {POPULAR.map((filter) => {
              // All three dimensions, so *findings* and *findings with no fix path* are two
              // chips and pressing one never lights the other.
              const on = filter.vuln === vuln && filter.band === band && filter.jamf === jamf;
              return <button key={filter.label} type="button" aria-pressed={on} className={chip(on)} onClick={() => filterTo(on ? null : filter.vuln, on ? null : filter.band, on ? null : filter.jamf)}>{copy[filter.label]}</button>;
            })}
          </div>

          <DeviceFilter reported={editorReported} retry={retry} value={scope} canEdit={canScope} onChange={scopeTo} locale={locale} />

          {/* Offered where both groupings exist. A list of builds by definition has no switch. */}
          {canGroup && (
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-medium text-muted-foreground">{short.group}</h2>
              {(["app", "build"] as const).map((value) => (
                <button key={value} type="button" aria-pressed={group === value} className={chip(group === value)} onClick={() => groupTo(value)}>
                  {value === "app" ? short.groupApp : short.groupBuild}</button>
              ))}
            </div>
          )}

          {byApp && perApp !== null && (
            <AppsWithFindings reported={refusals} retry={retry} query={perApp} search={search} scope={scope} heading={copy.mostExposed} canReadDevices={canScope}
              buildTotal={shown.rows ? total : null} narrowed={vuln !== "findings" || band !== null}
              builds={(list) => <AppBuilds scope={scope} list={list} t={t} locale={locale} />} t={t} locale={locale} />
          )}

          {!byApp && (<>

          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 pt-2">
            <h2 className="text-lg font-medium">{byPayoff ? copy.easilyPatchable : byAge ? copy.longestExposed
              : vuln === "clean" ? short.clean : vuln === "unknown_app" ? copy.numAppsUnknown : copy.mostExposed}</h2>
            {vuln !== "clean" && vuln !== "unknown_app" && (
              <p className="text-sm text-muted-foreground">{byPayoff ? short.patchable : byAge ? short.oldest : copy.mostExposedHint}</p>
            )}
            {/* Offered off a settled count only: mid-read the total belongs to the term
                before this one, and a button is no place to print it. */}
            {!expanded && shown.rows && total > rows.length && (
              <button type="button" className="ml-auto text-sm underline underline-offset-4" onClick={() => setWide(true)}>
                {copy.seeAll(total)}
              </button>
            )}
          </div>

          <div className="overflow-x-auto rounded-lg border bg-card">
            <table className="w-full text-sm">
              <thead className="border-b bg-muted/30 text-left text-muted-foreground">
                <tr>
                  {/* The ranked list keeps the two columns that make it an answer — what to
                      update to, and what that closes — expanded exactly as in its section. Seven
                      either way since #591, so the sentences below still span the table. */}
                  {(byPayoff
                    ? [copy.colBuild, copy.colFindings, copy.colMacs, copy.colUpdateTo, copy.colCloses, copy.colOldest, copy.colSeenHere]
                    : exposedColumns(copy)
                  ).map((label) => (
                    <th key={label} className="px-4 py-2 font-medium">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {status !== null && (
                  <tr>
                    <td className={`px-4 py-4 ${statusClass}`} colSpan={7}>
                      {status}
                    </td>
                  </tr>
                )}
                {shown.rows && rows.length === 0 && (
                  <tr>
                    <td className="px-4 py-4 text-muted-foreground" colSpan={7}>
                      {/* Every narrowing in the address decides this sentence, not `vuln` and
                          `band` alone: the list that speaks for the fleet is the unnarrowed one.
                          `search` and never `term` — `listQuery` says why, and `AppliedSearch`
                          is why the box's own string no longer typechecks here. */}
                      {emptyMessage}
                    </td>
                  </tr>
                )}
                {shown.rows && answer !== null && <ListRows scope={scope} list={answer} ranked={byPayoff} t={t} locale={locale} />}
              </tbody>
            </table>
          </div>

          {expanded && (
            <div className="flex items-center gap-3 text-sm">
              <button
                type="button"
                className="rounded-md border px-3 py-1 disabled:opacity-50"
                disabled={page <= 1}
                onClick={() => setPage((current) => current - 1)}
              >
                {copy.previous}
              </button>
              <span className="text-muted-foreground">{copy.pageOf(page, pages)}</span>
              <button
                type="button"
                className="rounded-md border px-3 py-1 disabled:opacity-50"
                disabled={page >= pages}
                onClick={() => setPage((current) => current + 1)}
              >
                {copy.next}
              </button>
            </div>
          )}
          </>)}

          {!expanded && (
            <>
              {/* Hidden while the chip above IS this list: the same ten rows under one heading twice
                  reads as a fault. */}
              {!byPayoff && (<>
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 pt-2">
                <h2 className="text-lg font-medium">{copy.easilyPatchable}</h2>
                <p className="text-sm text-muted-foreground">{short.patchable}</p>
                {patchableSays === null && patchableTotal > TOP && <button type="button" className="ml-auto text-sm underline underline-offset-4" onClick={() => { filterTo("patchable", null); setWide(true); }}>{copy.seeAll(patchableTotal)}</button>}</div>
              <div className="overflow-x-auto rounded-lg border bg-card">
                <table className="w-full text-sm">
                  <thead className="border-b bg-muted/30 text-left text-muted-foreground"><tr>
                    {[copy.colBuild, copy.colFindings, copy.colMacs, copy.colUpdateTo, copy.colCloses, copy.colOldest, copy.colSeenHere].map((label) => (
                      <th key={label} className="px-4 py-2 font-medium">{label}</th>))}
                  </tr></thead>
                  <tbody>
                    {patchableSays !== null && <tr><td className="px-4 py-4 text-muted-foreground" colSpan={7}>{patchableSays}</td></tr>}
                    {patchableSays === null && patchable !== null && <ListRows scope={scope} list={patchable} ranked t={t} locale={locale} />}
                  </tbody>
                </table>
              </div></>)}

              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 pt-2">
                <h2 className="text-lg font-medium">{copy.longestExposed}</h2>
                <p className="text-sm text-muted-foreground">{short.oldestList}</p>
                {oldestSays === null && oldestTotal > TOP && <button type="button" className="ml-auto text-sm underline underline-offset-4" onClick={() => { filterTo(null, null); setOrder("age"); setWide(true); }}>{copy.seeAll(oldestTotal)}</button>}</div>
              <ul className="divide-y rounded-lg border bg-card text-sm">
                {oldestSays !== null && <li className="px-4 py-4 text-muted-foreground">{oldestSays}</li>}
                {(oldestSays === null ? (oldest?.items ?? []) : []).map((entry) => (
                  <li key={entry.id} className="flex items-baseline justify-between gap-4 px-4 py-2">
                    <Link to={recordHref(entry.appHash, scope)} className="font-medium hover:underline">{entry.name} {entry.version}</Link>
                    <span className="shrink-0 tabular-nums text-muted-foreground">{exposedDays(entry, t)}</span></li>))}
              </ul>
            </>
          )}

          {/* Planned against the permission its own source demands: a viewer sees no tile, not a 403.
              Its own read, so its own word for being in flight — a heading over nothing is not one. */}
          {plansNumbers && (
            <section className="space-y-3 rounded-lg border bg-card p-4">
              <h2 className="text-lg font-medium">{copy.byTheNumbers}</h2>
              {numbersFailed && <p className="text-sm text-muted-foreground">{copy.numbersFailed}</p>}
              {numbers === null && !numbersFailed && <p className="text-sm text-muted-foreground"><LoonLoading label={copy.loading} /></p>}
              {numbers?.capturedAt && <p className="text-sm text-muted-foreground">{copy.numbersAsOf(new Date(numbers.capturedAt).toLocaleDateString(locale))}{numbers.runId ? ` · ${copy.numbersRun(numbers.runId)}` : ""}</p>}
              {/* Four columns, seven keys: the ledger's three are absent for their own reason, so they open a row. */}
              {numbers && (
                <dl className="grid gap-4 sm:grid-cols-4">
                  {NUMBER_KEYS.map((key, index) => (
                    <div key={key} className={index === VULN_KEYS.length ? "sm:col-start-1" : undefined}>
                      <dt className="text-xs text-muted-foreground">{labels[index]}</dt>
                      {/* A key with no row prints a dash, never a zero (§4a, §7). */}
                      <dd className="text-2xl font-semibold tabular-nums">{numbers.present.find((row) => row.key === key)?.value.toLocaleString(locale) ?? "—"}</dd>
                    </div>))}
                </dl>)}
              {numbers?.absent.length ? <p className="text-sm text-muted-foreground">{copy.numbersAbsence}</p> : null}
              {/* Two units share this tile and neither is the rows' own, so the tile says which is which. */}
              {numbers && <p className="text-sm text-muted-foreground">{short.numbersUnits}{scope !== undefined ? ` ${short.numbersUnscoped}` : ""}</p>}
            </section>
          )}
        </>
      )}
    </section>
  );
}
