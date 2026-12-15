import { InventoryPanel } from "./InventoryPanel";
import { corpusLine, inventoryCopy } from "./inventoryCopy";
import { resultsLink, resultsState } from "./inventoryNavigation";
import { ExplainRow, ExplainValue } from "@/features/explain/ExplainMark";
import { deviceTarget } from "@/features/explain/useExplainable";
import { defaultScope, scopeJson } from "@/features/catalog/deviceScope";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { ApiError } from "@/config/api";
import { Button } from "@/components/ui/button";
import { LoonLoading } from "@/components/icons/LoonLoading";
import { ScopeBar } from "./ScopeBar";
import { useDeviceScopeBar } from "./useDeviceScopeBar";
import { FilterBar } from "@/features/devices/FilterBar";
import { lookupCatalog } from "@/features/catalog/api";
import { DeviceExport } from "./DeviceExport";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { deviceFilterParams, listDevices } from "@/features/devices/api";
import { departureState, includeDepartedFrom } from "@/features/devices/departure";
import type { Device, DeviceFilters, VersionOperator } from "@/features/devices/types";
import { useLocale } from "@/i18n/LocaleContext";

/** `?vuln=` narrowed rather than cast (#535): the two values the endpoint accepts, and
 *  nothing else. A cast seats a third value in a typed field, where the chip that clears it
 *  would have to print one of the two labels over a value that is neither — and sends it to
 *  a `422` this page has no words for. Something nobody can select and nobody can name is
 *  not a filter, so the list answers unfiltered, which is what the unpressed chips say. */
function vulnFilterFrom(params: URLSearchParams): DeviceFilters["vuln"] {
  const value = params.get("vuln");
  return value === "findings" || value === "kev" ? value : undefined;
}

function filtersFromSearchParams(params: URLSearchParams): DeviceFilters {
  const managed = params.get("managed");
  const supervised = params.get("supervised");

  return {
    withAttribute: params.get("withAttribute") ?? undefined,
    deviceScope: params.get("deviceScope") ?? undefined,
    q: params.get("q") ?? undefined,
    osVersion: params.get("osVersion") ?? undefined,
    osVersionOperator: (params.get("osVersionOperator") as VersionOperator | null) ?? undefined,
    site: params.get("site") ?? undefined,
    building: params.get("building") ?? undefined,
    department: params.get("department") ?? undefined,
    managed: managed === null ? undefined : managed === "true",
    supervised: supervised === null ? undefined : supervised === "true",
    lastCheckInBefore: params.get("lastCheckInBefore") ?? undefined,
    lastCheckInAfter: params.get("lastCheckInAfter") ?? undefined,
    appHash: params.get("appHash") ?? undefined,
    versionHash: params.get("versionHash") ?? undefined,
    includeDeparted: includeDepartedFrom(params),
    vuln: vulnFilterFrom(params),
    page: params.get("page") ? Number(params.get("page")) : 1
  };
}

function searchParamsFromFilters(filters: DeviceFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.withAttribute !== undefined) params.set("withAttribute", filters.withAttribute);
  if (filters.deviceScope) params.set("deviceScope", scopeJson(filters.deviceScope));
  if (filters.q) params.set("q", filters.q);
  if (filters.osVersion) {
    params.set("osVersion", filters.osVersion);
    params.set("osVersionOperator", filters.osVersionOperator ?? "eq");
  }
  if (filters.site) params.set("site", filters.site);
  if (filters.building) params.set("building", filters.building);
  if (filters.department) params.set("department", filters.department);
  if (filters.managed !== undefined) params.set("managed", String(filters.managed));
  if (filters.supervised !== undefined) params.set("supervised", String(filters.supervised));
  // Carried through paging too, or page 2 of a saved search would silently be the fleet.
  if (filters.lastCheckInBefore) params.set("lastCheckInBefore", filters.lastCheckInBefore);
  if (filters.lastCheckInAfter) params.set("lastCheckInAfter", filters.lastCheckInAfter);
  // The application record page's carrier links (#299). Omitted here, page 2 of "who
  // runs this build" would silently be the whole fleet — #107's shape again.
  if (filters.appHash) params.set("appHash", filters.appHash);
  if (filters.versionHash) params.set("versionHash", filters.versionHash);
  if (filters.includeDeparted) params.set("includeDeparted", "true"); // shared links carry it (#475)
  if (filters.vuln) params.set("vuln", filters.vuln); // the two chips are the URL (#535)
  if (filters.page && filters.page !== 1) params.set("page", String(filters.page));
  return params;
}

export function DevicesPage() {
  const { t, locale } = useLocale();
  const c = inventoryCopy[locale];
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const filter = useDeviceScopeBar();
  const filters = useMemo(() => filtersFromSearchParams(searchParams), [searchParams]);

  const canExport = useHasPermission(PERMISSIONS.DEVICE_READ);
  const back = resultsLink(location, "/devices/applications");

  function renderActions({ corpusAsOf, total, loading }: DeviceTableAnswer, tableQuery: DeviceFilters) {
    const exportQuery = deviceFilterParams(tableQuery).toString();
    // The count, or what stands in its place, in one live region that stays mounted as the
    // answer changes (as on Changes). Never the page heading again (#1072): a load, a failed
    // load and a refusal each said "Devices" under the "Devices" above it.
    return <InventoryPanel title={<span role="status">{loading ? t.devices.loading : total === null ? "—" :
      filter.scope ? t.scopeBar.matches(total) : t.scopeBar.matchingDevices(total)}</span>}
      hint={<>{total !== null && <p>{corpusLine(t, locale, corpusAsOf)}</p>}<p>{c.scoped}</p></>}
      actions={<div className="flex flex-wrap items-center gap-3">
        {back.restores && <Link className="underline" to={back.to} state={back.state}>{c.results}</Link>}
        {canExport && <DeviceExport key={exportQuery} query={exportQuery} total={total} />}
      </div>}>
      <ScopeBar key={searchParams.get("deviceScope")} filter={filter} total={null} />
      <FilterBar
        filters={filters}
        corpusAsOf={corpusAsOf}
        onChange={(next) => setSearchParams(searchParamsFromFilters(next), { replace: true, state: location.state })}
      />
      {/* A saved search the filter bar has no control for (#109's stale tile) shows as a
          removable chip, so a filter the page applies is never one the page hides. */}
      {filters.lastCheckInBefore && (
        <button
          type="button"
          className="inline-flex items-center gap-2 rounded-full border bg-muted px-3 py-1 text-xs"
          onClick={() =>
            setSearchParams(searchParamsFromFilters({ ...filters, lastCheckInBefore: undefined, page: 1 }), {
              replace: true, state: location.state
            })
          }
        >
          {t.devices.staleChip(new Date(filters.lastCheckInBefore).toLocaleString())}
          <span aria-hidden="true">×</span>
          <span className="sr-only">{t.devices.clearFilter}</span>
        </button>
      )}
      {filters.appHash && (
        <CarrierChip
          appHash={filters.appHash}
          versionHash={filters.versionHash}
          onClear={() =>
            setSearchParams(searchParamsFromFilters({ ...filters, appHash: undefined, versionHash: undefined, page: 1 }), {
              replace: true, state: location.state
            })
          }
        />
      )}
    </InventoryPanel>;
  }

  return (
    <section className="space-y-6">
      <div>
        <p className="text-sm font-medium text-muted-foreground">{t.devices.eyebrow}</p>
        <h1 className="text-3xl font-bold tracking-tight">{t.devices.title}</h1>
      </div>

      {filter.scope === null ? <ScopeBar filter={filter} total={null} /> : <DeviceTable
        query={filter.scope ? { ...filters, includeDeparted: undefined } : filters}
        actions={renderActions}
        onPageChange={(page) => setSearchParams(searchParamsFromFilters({ ...filters, page }), { state: location.state })}
      />}
    </section>
  );
}

/** What the table knows about the answer on screen, for the slot above it. */
export interface DeviceTableAnswer {
  corpusAsOf: string | null;
  /** The Macs matching this query. Null while it is being asked or was refused: the last
   *  question's count is not this one's, and a slot that printed it would say it was. */
  total: number | null;
  /** Whether the question is still being asked, which is the null `total` a slot can say
   *  "Loading" for; the other null is a failed load or a refusal. */
  loading: boolean;
}

interface DeviceTableProps {
  /** Compared by value, so a caller may build it as it renders. */
  query: DeviceFilters;
  onPageChange: (page: number) => void;
  groupKey?: string;
  extraColumn?: { header: ReactNode; cell: (device: Device) => ReactNode };
  /** Rendered above the table. The table returns sibling blocks and leaves the space
   *  between them to the caller's container (`space-y-6` on the Devices page). */
  actions?: (answer: DeviceTableAnswer, tableQuery: DeviceFilters) => ReactNode;
}

// Refusals that arrive with a sentence written for the person reading the page: a device
// scope the API cannot read (422, #961), a regex in one or in *OS version matches regex*
// that is invalid (422) or ran out of time (408), and a `vuln` filter nothing can answer
// (409, #535).
const REFUSALS = new Set([408, 409, 422]);

/** The API's own sentence for a refusal, and only that. A validation 422 (`?page=0`) arrives
 *  with a list for its detail, which `ApiError` joins into text that names no parameter; the
 *  page's own line says more than that does. */
function refusalSentence(caught: unknown): string | null {
  if (!(caught instanceof ApiError) || !REFUSALS.has(caught.status)) return null;
  const detail = (caught.body as { detail?: unknown } | null)?.detail;
  return typeof detail === "string" && detail ? detail : null;
}

// What moves the page under the operator's own hand while the next page loads (#1135): the
// wheel, a touch drag, a pointer press (a scrollbar dragged) and the keys that scroll.
const OPERATOR_MOVES = ["wheel", "touchmove", "pointerdown", "keydown"] as const;
const SCROLL_KEYS = new Set(["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", " "]);

/** Whether this input can have moved the page. A key counts only if it scrolls and is not
 *  pressed in a field, where it moves the caret, nor (Space) on a button, which it presses. */
function movesPage(event: Event): boolean {
  if (!(event instanceof KeyboardEvent)) return true;
  if (!SCROLL_KEYS.has(event.key)) return false;
  const field = "input, textarea, select, [contenteditable]";
  return !(event.target instanceof Element && event.target.closest(event.key === " " ? field + ", button, summary, [role=button]" : field));
}

/** Whether the browser rings this element's focus: it does after the keyboard, and the
 *  operator follows the ring; it does not after a mouse press, where they follow the pointer.
 *  An engine that cannot read `:focus-visible` throws, and is answered as `:focus` would be. */
function ringed(element: Element): boolean {
  try {
    return element.matches(":focus-visible");
  } catch {
    return true;
  }
}

export function DeviceTable({ query, onPageChange, extraColumn, groupKey, actions }: DeviceTableProps) {
  const { t, locale } = useLocale();
  const c = inventoryCopy[locale];
  const location = useLocation();
  // A page builds `query` as it renders, or memoises it on something that moves for other
  // reasons (the whole URL, as the Devices page does). Compared by identity, each such
  // render was a new question: "Loading" again and one more request, and a parent that
  // re-rendered faster than the debounce below never loaded at all. The serialised query
  // is the question, so only a different one asks again. The object kept is the caller's
  // own and not a copy read back from that string, where a `page` of NaN (a hand-edited
  // `?page=abc`) would come back as no page at all and quietly show page 1.
  const question = JSON.stringify(query);
  const [held, setHeld] = useState({ question, filters: query });
  if (held.question !== question) setHeld({ question, filters: query });
  const filters = held.question === question ? held.filters : query;
  const [devices, setDevices] = useState<Device[]>([]);
  const [total, setTotal] = useState(0);
  // The stamp the counts came from (#535). Null is "nothing is answering", which is why
  // there is no vulnerability column and no chips rather than a column full of zeros.
  const [corpusAsOf, setCorpusAsOf] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const pageSize = filters.pageSize ?? 50;

  // A new set of filters is a new question, and the table has to say it is asking rather
  // than leave the last answer standing as though it were this one. Adjusted here, during
  // the render that moved the filters (React's own "adjusting state when a prop changes",
  // the move the Changes page's filter boxes already make), rather than from the effect
  // below: from an effect it lands a render late, so the old rows paint one frame looking
  // settled. Keyed on everything the effect re-runs for — the locale beside the filters —
  // because a guard on less than that is a re-fetch that clears nothing: switch language
  // after a failed load and the new rows arrive under the old failure's line (#150 in
  // reverse, success reading as failure).
  const [asked, setAsked] = useState({ filters, t });
  if (asked.filters !== filters || asked.t !== t) {
    setAsked({ filters, t });
    setLoading(true);
    setError(null);
  }

  useEffect(() => {
    let cancelled = false;

    // Debounced so typing in the filter doesn't fire a query per keystroke.
    const handle = setTimeout(() => {
      listDevices(filters)
        .then((response) => {
          if (cancelled) return;
          setDevices(response.items);
          setTotal(response.total);
          setCorpusAsOf(response.corpusAsOf);
        })
        .catch((caught: unknown) => {
          if (cancelled) return;
          // A `vuln` filter on a tenant nothing answers for is refused rather than answered
          // with an empty page (#535), and the refusal names both of its causes. Printing
          // "Could not load devices" over it would throw those words away — a pasted link
          // is exactly how someone arrives here.
          setError(refusalSentence(caught) ?? t.devices.errorLoading);
          // The rows answered an earlier question; the next load must not bring them back.
          setDevices([]);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 250);

    return () => {
      cancelled = true;
      clearTimeout(handle);
    };
  }, [filters, t]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const page = filters.page ?? 1;
  // Eight, one more where a corpus answers and one more for a caller's column: the empty
  // and error rows span the table, and a hard-coded 8 beside a conditional column is how
  // one of them stops spanning it.
  const markTarget = (device: Device, key?: string) => !loading && key ? deviceTarget(device, key, scopeJson(filters.deviceScope ?? defaultScope)) : null;
  const columns = 8 + Number(corpusAsOf !== null) + Number(extraColumn !== undefined);
  // A page button with nowhere to go yet (`idle`) ignores a press and stays focusable; see
  // the pager below. Once the answer is in, the one still holding the focus is brought back
  // into view: the new page can be longer than the last (off the short last page), and rows
  // grow again when their Explain marks return, so the button can land below the fold even
  // though the rows stayed in place while it loaded. Only when the page moved it, though:
  // the focus is ringed (a keyboard press, whose ring the operator follows) and the operator
  // has not moved the page since the press. After a mouse press, or a scroll away, the view
  // stays where they put it. The moves are heard for as long as the table is mounted, and a
  // press forgets the ones before it: heard only while the page loaded, a move made before
  // the press rendered was missed, and the view still jumped back.
  const pager = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    const notice = (event: Event) => { if (movesPage(event)) moved.current = true; };
    for (const type of OPERATOR_MOVES) window.addEventListener(type, notice, { capture: true, passive: true });
    return () => { for (const type of OPERATOR_MOVES) window.removeEventListener(type, notice, { capture: true }); };
  }, []);
  useLayoutEffect(() => {
    const focused = document.activeElement;
    if (!loading && !moved.current && focused instanceof HTMLElement && pager.current?.contains(focused) && ringed(focused)) {
      focused.scrollIntoView?.({ block: "nearest" });
    }
  }, [loading]);
  // A press idles the pager at once, until the table renders again. `idle` says so only a
  // render later, and a Chromium double-click lands both presses before the router renders
  // the first: each pushed its own history entry. Back frees it too: pressed before the page
  // came, it can leave nothing to render. The router takes the push and the pop together,
  // arrives where it already is (a page it reached by loading, Back or Forward), and renders
  // nothing below it, so a pager waiting for a render ignored every press after.
  const pressed = useRef(false);
  useLayoutEffect(() => { pressed.current = false; });
  useEffect(() => {
    const free = () => { pressed.current = false; };
    window.addEventListener("popstate", free);
    return () => window.removeEventListener("popstate", free);
  }, []);
  const pageButton = (label: string, to: number, idle: boolean) => (
    <Button variant="outline" size="sm" className="aria-disabled:pointer-events-none aria-disabled:opacity-50"
      aria-disabled={idle || undefined} onClick={() => {
        if (idle || pressed.current) return;
        pressed.current = true;
        moved.current = false;
        onPageChange(to);
      }}>
      {label}
    </Button>
  );

  return (
    <>
      {actions?.({ corpusAsOf, total: loading || error ? null : total, loading }, filters)}

      <div className="overflow-x-auto rounded-lg border bg-card" tabIndex={0} role="region" aria-label={t.devices.title}>
        <table className="w-full text-sm" aria-busy={loading || undefined}>
          <thead className="border-b bg-muted/30 text-left text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">{t.devices.tableHostname}</th>
              <th className="px-4 py-2 font-medium">{c.inventory}</th>
              {/* No corpus, no column (#535): there is nothing to put in it, and a `0` per
                  row would be a clean bill nobody looked for. */}
              {corpusAsOf !== null && <th className="px-4 py-2 font-medium">{t.devices.tableAppsWithFindings}</th>}
              <th className="px-4 py-2 font-medium">{t.devices.tableOsVersion}</th>
              <th className="px-4 py-2 font-medium">{t.devices.tableSite}</th>
              <th className="px-4 py-2 font-medium">{t.devices.tableDepartment}</th>
              <th className="px-4 py-2 font-medium">{t.devices.tableManaged}</th>
              <th className="px-4 py-2 font-medium">{t.devices.tableSupervised}</th>
              <th className="px-4 py-2 font-medium">{t.devices.tableLastCheckIn}</th>
              {extraColumn && <th className="px-4 py-2 font-medium">{extraColumn.header}</th>}
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={columns}>
                  <LoonLoading label={t.devices.loading} />
                </td>
              </tr>
            )}
            {!loading && error && (
              <tr>
                <td className="px-4 py-4 text-destructive" colSpan={columns}>
                  {error}
                </td>
              </tr>
            )}
            {!loading && !error && devices.length === 0 && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={columns}>
                  {t.devices.empty}
                </td>
              </tr>
            )}
            {/* Not under a refusal (#535). A `vuln` filter nothing can answer is a 409, and
                the last page's Macs left standing beneath that sentence would read as the
                answer to the question the server just declined to answer.

                While the next question is asked they stay, dimmed under the loading row in a
                table marked busy, so the page keeps its height (#1135): emptied, it shrank to
                one row, the scroll position clamped, and the pager button just pressed ended
                up off-screen. */}
            {!error && devices.map((device) => (
              <ExplainRow key={device.id} className={"border-b last:border-0" + (loading ? " opacity-50" : "")} target={markTarget(device, groupKey)}>{ask => <>
                <td className="px-4 py-2">
                  <Link state={resultsState(location)} to={`/devices/${device.id}` + (filters.deviceScope ? "?" + new URLSearchParams({ deviceScope: scopeJson(filters.deviceScope) }) : "")} className="font-medium hover:underline">
                    {device.hostname}
                  </Link>
                  {ask}
                  {device.departedAt && (
                    <span className="ml-2 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs text-muted-foreground">
                      {departureState(device.departedAt, new Date()) === "left" ? t.devices.leftChip : t.devices.tailChip}
                    </span>
                  )}
                  <span className="block font-mono text-xs text-muted-foreground">{device.serialNumber}</span>
                </td>
                <td className="px-4 py-2 tabular-nums">
                  {device.lastInventoryAt ? <time dateTime={device.lastInventoryAt}>{new Date(device.lastInventoryAt).toLocaleString(locale)}</time>
                    : <span className="font-medium text-[var(--loon-warning)]">{c.missing}</span>}
                  <span className="block text-xs text-muted-foreground">{c.read} · {device.lastSeenAt ? new Date(device.lastSeenAt).toLocaleString(locale) : c.missing}</span>
                </td>
                {corpusAsOf !== null && (
                  <td className="px-4 py-2 whitespace-nowrap">
                    {device.vulnApps ? (
                      <>
                        {/* The unknowns are printed beside the count, always: a Mac whose
                            apps are all outside the corpus reads "0 · 12 outside", which is
                            not a clean bill and does not look like one (§4a). */}
                        <span className={device.vulnApps.onKev ? "font-semibold text-destructive" : "tabular-nums"}>
                          {t.devices.appsWithFindings(device.vulnApps.withFindings, device.vulnApps.onKev)}
                        </span>{" "}
                        <span className="text-xs text-muted-foreground">
                          {t.devices.appsOutsideCorpus(device.vulnApps.outsideCorpus)}
                        </span>
                      </>
                    ) : (
                      <span className="text-xs text-muted-foreground">{t.devices.noAppsRead}</span>
                    )}
                  </td>
                )}
                <td className="px-4 py-2">{device.osVersion ?? "—"}</td>
                <td className="px-4 py-2">{device.site ?? "—"}</td>
                <td className="px-4 py-2">{device.department ?? "—"}</td>
                <td className="px-4 py-2">
                  {device.managed === null ? "—" : device.managed ? t.devices.yes : t.devices.no}
                </td>
                <td className="px-4 py-2">
                  {device.supervised === null ? "—" : device.supervised ? t.devices.yes : t.devices.no}
                </td>
                <td className="px-4 py-2">
                  {device.lastCheckIn ? new Date(device.lastCheckIn).toLocaleString(locale) : c.missing}
                </td>
                {extraColumn && <td className="px-4 py-2"><ExplainValue target={markTarget(device, filters.withAttribute)}>{extraColumn.cell(device)}</ExplainValue></td>}
              </>}</ExplainRow>
            ))}
          </tbody>
        </table>
      </div>

      {/* Not under a refusal either (#535), for the reason the rows are not. `total` is
          `0` until a response sets it, so a refused `vuln=kev` would print "0 devices
          total" one line under the sentence refusing to answer that question — §4a's
          reading printed as a number, on the screen built to prevent it — and after a load
          that worked it would print the previous question's total instead, which is worse
          for being plausible. The pager goes with it: `totalPages` counts the same absent
          answer, and there are no rows to page through.

          While a page loads, and on the first and the last page, the buttons stay mounted
          and focusable, so the one just pressed keeps the keyboard focus (#1135): unmounted,
          focus fell back to the top of the document on every press, and a button that goes
          `disabled` loses it all the same, which is what paging onto either end did. They
          are `aria-disabled` instead and ignore a press. The count and the page number wait
          for the answer, which they would otherwise print from the last one. */}
      {!error && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
          {/* The count says which population it counts (#232): v0's devices are
              computers, full stop, so the total is named next to what it is a total
              of rather than left for someone to notice a Mac-sized number against an
              iPad-sized fleet. */}
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
            {!loading && <>
              <span>{t.devices.total(total)}</span>
              <span className="text-xs">{t.common.computersOnlyScope}</span>
            </>}
          </div>
          <div ref={pager} className="flex flex-wrap gap-2">
            {pageButton(t.devices.previous, page - 1, loading || page <= 1)}
            <span className="self-center">{!loading && t.devices.pageOf(page, totalPages)}</span>
            {pageButton(t.devices.next, page + 1, loading || page >= totalPages)}
          </div>
        </div>
      )}
    </>
  );
}

/**
 * "Running {app}" — the application record page's carrier link, echoed as a removable chip
 * (#299). The hash in the URL is the record's address, not a name a person can read, so the
 * chip asks the catalog lookup for the name behind it: by build when `versionHash` is set,
 * else the app's newest version seen. Until it answers, or if it cannot, the chip still
 * says a filter is on.
 */
function CarrierChip({ appHash, versionHash, onClear }: { appHash: string; versionHash?: string; onClear: () => void }) {
  const { t } = useLocale();
  const key = `${appHash}:${versionHash ?? ""}`;
  const [named, setNamed] = useState<{ key: string; label: string | null } | null>(null);

  useEffect(() => {
    let cancelled = false;
    lookupCatalog({ appHash, versionHash })
      .then((answers) => {
        if (cancelled) return;
        const tenant = answers[0]?.tenant ?? null;
        setNamed({ key, label: tenant ? (versionHash ? `${tenant.name} ${tenant.version}` : tenant.name) : null });
      })
      .catch(() => {
        if (!cancelled) setNamed({ key, label: null });
      });
    return () => {
      cancelled = true;
    };
  }, [appHash, versionHash, key]);

  const label = named && named.key === key ? named.label : null;
  return (
    <button type="button" className="inline-flex items-center gap-2 rounded-full border bg-muted px-3 py-1 text-xs" onClick={onClear}>
      {label ? t.devices.carrierChip(label) : t.devices.carrierChipUnnamed}
      <span aria-hidden="true">×</span>
      <span className="sr-only">{t.devices.clearFilter}</span>
    </button>
  );
}
