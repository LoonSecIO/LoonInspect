import { useEffect, useState } from "react";
import { Link } from "react-router";
import { apiRequest } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { useLocale } from "@/i18n/LocaleContext";

type Mac = {
  id: number;
  name: string;
  version: string | null;
  build: string | null;
  model: string | null;
  observed: string;
  latest: string | null;
  patch: string;
  eligibility: string;
};
type Report = {
  asOf: string | null;
  targets: string[];
  target: string;
  devices: Mac[];
  total: number;
  eligibilityCounts: Record<string, number>;
  releases: { version: string; released: string }[];
  series: {
    day: string;
    freshEvidence: boolean;
    counts: Record<string, number>;
  }[];
};
type Transition = {
  version: string | null;
  build: string | null;
  previousObserved: string | null;
  observed: string;
};

function useReport<T>(url: string, scope = url) {
  const [state, set] = useState<{ url: string; scope: string; data?: T; error?: string }>();
  useEffect(() => {
    let active = true;
    apiRequest<T>(url)
      .then((data) => {
        if (active) set({ url, scope, data });
      })
      .catch((e) => {
        if (active) set({ url, scope, error: String(e) });
      });
    return () => {
      active = false;
    };
  }, [url, scope]);
  // A filter changes the device list only. Keep the chart mounted so the legend
  // keeps its scroll position and focus while the new page is requested.
  if (state?.scope !== scope || (state.url !== url && !state.data)) return undefined;
  return { ...state, pending: state.url !== url };
}

export function OsTransitions({ deviceId }: { deviceId: number }) {
  const { locale } = useLocale();
  const report = useReport<Transition[]>("/os-posture/device/" + deviceId);
  return (
    <section className="rounded-lg border bg-card p-4">
      <h3 className="font-semibold">
        {locale === "de"
          ? "Beobachtete macOS-Wechsel"
          : "Observed macOS transitions"}
      </h3>
      {report?.error ||
        (report?.data ? (
          report.data.length ? (
            <ul>
              {report.data.map((r, i) => (
                <li key={i}>
                  {r.version || "?"} ({r.build || "?"}) ·{" "}
                  {r.previousObserved
                    ? new Date(r.previousObserved).toLocaleString(locale) +
                      " → "
                    : locale === "de"
                      ? "Erste Beobachtung · "
                      : "First observation · "}
                  {new Date(r.observed).toLocaleString(locale)}
                </li>
              ))}
            </ul>
          ) : (
            "—"
          )
        ) : (
          "…"
        ))}
    </section>
  );
}

function familyOf(version: string) {
  const parts = version.split(".");
  return parts[0] === "10" ? parts.slice(0, 2).join(".") : parts[0];
}

function groupedCounts(counts: Record<string, number>) {
  const grouped = new Map<string, number>();
  for (const [version, count] of Object.entries(counts)) {
    const family = familyOf(version);
    grouped.set(family, (grouped.get(family) ?? 0) + count);
  }
  return Object.fromEntries(grouped);
}

export function OsPosturePage() {
  const { locale, t } = useLocale(),
    de = locale === "de";
  const [day, setDay] = useState(new Date().toISOString().slice(0, 10)),
    [target, setTarget] = useState(""),
    [version, setVersion] = useState("");
  const [byFamily, setByFamily] = useState(false);
  const [eligible, setEligible] = useState(""),
    [page, setPage] = useState(0),
    [revision, setRevision] = useState(0),
    [refreshError, setRefreshError] = useState("");
  const canRefresh = useAuthStore((s) =>
    s.user?.permissions.includes("patch:catalog-sync"),
  );
  const params = new URLSearchParams({
    day,
    page: String(page),
    revision: String(revision),
  });
  if (target) params.set("target", target);
  if (version) params.set(byFamily ? "family" : "version", version);
  if (eligible) params.set("eligibility", eligible);
  const report = useReport<Report>("/os-posture?" + params, JSON.stringify([day, target, revision])),
    data = report?.data;
  const states: Record<string, string> = {
    compatible: de ? "Kompatibel" : "Compatible",
    incompatible: de ? "Inkompatibel" : "Incompatible",
    unknown: de ? "Unbekannt" : "Unknown",
    current: de ? "Aktuell" : "Current",
    available: de ? "Update verfügbar" : "Patch available",
  };
  const series = data?.series.map(row => byFamily ? { ...row, counts: groupedCounts(row.counts) } : row) ?? [];
  const versions = Array.from(new Set(series.flatMap(row => Object.keys(row.counts))))
    .sort((a, b) => b.localeCompare(a, "en", { numeric: true }));
  const peak = Math.max(1, ...series.map(row => Object.values(row.counts).reduce((a, b) => a + b, 0)));
  const color = (v: string) => `hsl(${(versions.indexOf(v) * 137) % 360} 48% 46%)`;
  const label = (v: string) => v === "unknown" ? states.unknown : byFamily ? `macOS ${v}` : v;
  function chooseVersion(value: string) {
    setVersion(value);
    setPage(0);
  }
  return (
    <main className="min-w-0 max-w-full space-y-4 [overflow-wrap:anywhere]">
      <h1 className="text-2xl font-semibold">{t.nav.osPosture}</h1>
      <p>
        {de
          ? "Macs mit aufbewahrten Inventarbeobachtungen bis zum gewählten UTC-Tag, einschließlich ausgeschiedener Geräte."
          : "Macs with retained inventory through the selected UTC day, including departed devices."}
      </p>
      <label className="flex flex-wrap items-center gap-2 text-sm font-medium">
        {de ? "Stichtag" : "As of"}{" "}
        <input
          className="min-w-0 max-w-full rounded-md border bg-background px-3 py-2"
          type="date"
          value={day}
          max={new Date().toISOString().slice(0, 10)}
          onChange={(e) => {
            if (e.target.value) {
              setDay(e.target.value);
              setVersion("");
              setPage(0);
            }
          }}
        />
      </label>
      {report?.error && <p role="alert">{report.error}</p>}
      {data ? (
        <>
          <section className="min-w-0 space-y-3 rounded-lg border bg-card p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">
                {de ? "Versionsverlauf · 30 Tage" : "Version adoption · 30 days"}
              </h2>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={byFamily} onChange={e => {
                  setByFamily(e.target.checked);
                  chooseVersion(e.target.checked && version ? familyOf(version) : "");
                }} />
                {de ? "Nach macOS-Familie gruppieren" : "Group by macOS family"}
              </label>
            </div>
            {/* Keyboard users have the same day and version choices in the date field and
                legend. Avoid a tab stop for every version on each of the 30 days. */}
            <div className="flex h-32 items-end gap-px sm:gap-1">
              {series.map(r => (
                <div key={r.day} className="flex h-full min-w-0 flex-1 flex-col-reverse" title={r.day}
                  style={{
                    borderTop: r.freshEvidence ? undefined : "2px dashed currentColor",
                    borderBottom: data.releases.some(release => release.released === r.day)
                      ? "3px solid currentColor" : undefined,
                  }}>
                  {versions.map(v => r.counts[v] > 0 && (
                    <button key={v} type="button"
                      title={r.day + " · " + label(v) + " · " + r.counts[v]}
                      aria-label={r.day + " · " + label(v) + " · " + r.counts[v]}
                      tabIndex={-1}
                      className="w-full cursor-pointer hover:brightness-110"
                      onClick={() => {
                        setDay(r.day);
                        chooseVersion(v);
                        setEligible("");
                      }}
                      style={{ height: (100 * r.counts[v]) / peak + "%", backgroundColor: color(v),
                        opacity: version && version !== v ? 0.25 : 1 }}
                    />
                  ))}
                </div>
              ))}
            </div>
            <div className="flex flex-wrap justify-between gap-2 text-xs tabular-nums text-muted-foreground">
              <span>{series[0]?.day}</span><span>{day}</span>
            </div>
            <div className="flex max-h-[10.5rem] flex-wrap gap-2 overflow-y-auto p-1" role="group"
              aria-label={de ? "Versionsfilter" : "Filter by version"}>
              {["", ...versions].map(v => (
                <button type="button" key={v} aria-pressed={version === v}
                  onClick={() => chooseVersion(version === v ? "" : v)}
                  className="flex min-w-0 max-w-full items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm tabular-nums hover:bg-muted aria-pressed:border-primary aria-pressed:bg-muted aria-pressed:font-semibold">
                  {v && <span aria-hidden className="size-3 shrink-0 rounded-sm" style={{ backgroundColor: color(v) }} />}
                  <span className="min-w-0">{v ? label(v) : de ? "Alle" : "All"}</span>
                </button>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">
              {de ? "Gestrichelt oben bedeutet fehlende Beobachtung, unterstrichen bedeutet macOS-Veröffentlichung."
                : "A dashed top marks a day without a retained observation. An underline marks a macOS release."}
            </p>
          </section>
          <p>
            SOFA · {data.asOf || states.unknown}{" "}
            {canRefresh && (
              <button
                className="underline"
                onClick={() => {
                  setRefreshError("");
                  apiRequest("/os-posture/refresh", { method: "POST" })
                    .then(() => setRevision((r) => r + 1))
                    .catch((e) => setRefreshError(String(e)));
                }}
              >
                {de ? "Aktualisieren" : "Refresh"}
              </button>
            )}{" "}
            {refreshError}
          </p>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {data.releases
              .filter(
                (r) => r.released >= (series[0]?.day ?? day) && r.released <= day,
              )
              .map((r) => (
                <span className="mr-3" key={r.version + r.released}>
                  macOS {r.version} · {r.released}
                </span>
              ))}
          </div>
          <div className="grid gap-3 sm:grid-cols-3 [&_label]:min-w-0 [&_select]:block [&_select]:w-full [&_select]:rounded-md [&_select]:border [&_select]:bg-background [&_select]:p-2">
            <label>
              {de ? "Zielversion" : "Target macOS"}{" "}
              <select
                value={data.target}
                onChange={(e) => {
                  setTarget(e.target.value);
                  setPage(0);
                }}
              >
                {data.targets.map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <label>
              {byFamily ? de ? "macOS-Familie" : "macOS family" : "Version"}{" "}
              <select
                value={version}
                onChange={(e) => {
                  setVersion(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">{de ? "Alle" : "All"}</option>
                {versions.map((v) => (
                  <option key={v} value={v}>{label(v)}</option>
                ))}
              </select>
            </label>
            <label>
              {de ? "Hardware" : "Hardware eligibility"}{" "}
              <select
                value={eligible}
                onChange={(e) => {
                  setEligible(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">{de ? "Alle" : "All"}</option>
                {Object.entries(data.eligibilityCounts).map(([s, n]) => (
                  <option key={s} value={s}>
                    {states[s]} ({n})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p role="status" className="text-sm font-medium tabular-nums">
            {report.pending ? (de ? "Macs werden geladen…" : "Loading Macs…") : `${data.total} ${data.total === 1 ? "Mac" : "Macs"}`}
          </p>
          <div aria-busy={report.pending} className="max-w-full overflow-x-auto aria-busy:opacity-50">
            <table className="w-full min-w-[44rem] text-left text-sm [&_td]:py-2 [&_tr]:border-b">
              <thead>
                <tr>
                  {[
                    "Mac",
                    "macOS",
                    "Build",
                    de ? "Modell" : "Model",
                    de ? "Beobachtet" : "Last observation",
                    de ? "Aktuelle Zweigversion" : "Latest on branch",
                    "Hardware",
                  ].map((x) => (
                    <th key={x}>{x}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.devices.map((d) => (
                  <tr key={d.id}>
                    <td>
                      <Link className="underline" to={"/devices/" + d.id}>
                        {d.name}
                      </Link>
                    </td>
                    <td>{d.version || "—"}</td>
                    <td>{d.build || "—"}</td>
                    <td>{d.model || "—"}</td>
                    <td>{new Date(d.observed).toLocaleDateString(locale)}</td>
                    <td>
                      {d.latest} · {states[d.patch]}
                    </td>
                    <td>{states[d.eligibility]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.total > 100 && (
            <nav aria-label={de ? "Geräteseiten" : "Device pages"}
              className="flex items-center justify-end gap-3 text-sm tabular-nums [&_button]:rounded-md [&_button]:border [&_button]:px-3 [&_button]:py-2 [&_button:disabled]:opacity-50">
              <button disabled={report.pending || page === 0} onClick={() => setPage(page - 1)}>
                {de ? "Zurück" : "Previous"}
              </button>
              {page + 1} / {Math.ceil(data.total / 100)}
              <button disabled={report.pending || (page + 1) * 100 >= data.total} onClick={() => setPage(page + 1)}>
                {de ? "Weiter" : "Next"}
              </button>
            </nav>
          )}
        </>
      ) : (
        !report?.error && "…"
      )}
    </main>
  );
}
