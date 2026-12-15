import { useState } from "react";
import { Link } from "react-router";
import { ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useLocale } from "@/i18n/LocaleContext";
import { TrackingRead } from "./TrackingRead";
import { trackingPath, type Coverage, type ObjectKind, type TrackedObject } from "./tracking";

const PAGE_SIZE = 20;

interface ListProps {
  connectionId: number;
  kind: ObjectKind;
  coverage: Coverage;
}

export function TrackedObjects({ connectionId, kind, coverage }: ListProps) {
  const { t: { tracking: w } } = useLocale();
  const path = `${trackingPath(connectionId)}/objects?kind=${kind}`;
  return (
    <TrackingRead<TrackedObject[]> path={path} error={w.objectsError}>
      {objects => objects.length
        ? <ObjectList objects={objects} connectionId={connectionId} kind={kind} />
        : <p role="status">{coverage.state === "complete" && coverage.discovered === 0 ? w.empty : w.incomplete}</p>}
    </TrackingRead>
  );
}

function ObjectList({ connectionId, kind, objects }: Omit<ListProps, "coverage"> & { objects: TrackedObject[] }) {
  const { locale, t: { tracking: w } } = useLocale();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [opened, setOpened] = useState<string | null>(null);
  const matched = objects.filter(row => `${row.name} ${row.id}`.toLowerCase().includes(search.toLowerCase().trim()));
  const start = page * PAGE_SIZE;
  const rows = matched.slice(start, start + PAGE_SIZE);

  function go(index: number) {
    setPage(index);
    setOpened(null);
  }

  return (
    <div className="space-y-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h5 className="mr-auto font-medium">{w.kinds[kind]}</h5>
        <Input data-page-search="" className="h-9 sm:max-w-xs" type="search" aria-label={w.search} placeholder={w.search}
          value={search} onChange={event => { setSearch(event.target.value); go(0); }} />
      </div>
      {!rows.length && <p role="status">{w.noMatches}</p>}
      <ul className="divide-y">
        {rows.map(row => (
          <li key={row.id}>
            <button type="button" aria-expanded={opened === row.id} onClick={() => setOpened(opened === row.id ? null : row.id)}
              className="flex w-full flex-wrap items-center gap-2 py-2 text-left hover:bg-muted/50">
              {opened === row.id ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
              <span className="break-all font-medium">{row.name}</span>{" "}
              <span className="mr-auto break-all text-xs text-muted-foreground">#{row.id}</span>{" "}
              {row.present !== true && <span className="text-xs font-medium">{row.present === false ? w.missing : w.unconfirmed}</span>}
              <span className="text-xs text-muted-foreground">{w.observedAt} · {new Date(row.observedAt).toLocaleString(locale)}</span>
            </button>
            {opened === row.id && <ObjectDetail connectionId={connectionId} kind={kind} row={row} />}
          </li>
        ))}
      </ul>
      {matched.length > PAGE_SIZE && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="mr-auto text-xs text-muted-foreground">{w.results(start + 1, start + rows.length, matched.length)}</span>
          <Button variant="outline" size="sm" disabled={!page} onClick={() => go(page - 1)}>{w.previous}</Button>
          <Button variant="outline" size="sm" disabled={start + PAGE_SIZE >= matched.length} onClick={() => go(page + 1)}>{w.next}</Button>
        </div>
      )}
    </div>
  );
}

/** Format the server's restricted metadata. Arrays of components and steps keep
 * their observed order. Zero observations, false, and a missing field differ. */
function Value({ value }: { value: unknown }) {
  const { t: { tracking: w } } = useLocale();
  if (value == null) return w.unknown;
  if (typeof value === "boolean") return value ? w.yes : w.no;
  if (Array.isArray(value)) {
    if (!value.length) return w.none;
    if (value.every(v => typeof v === "string" || typeof v === "number")) return value.join(", ");
    return <ol className="list-decimal space-y-1 pl-5">{value.map((v, i) => <li key={i}><Value value={v} /></li>)}</ol>;
  }
  if (typeof value === "object") {
    const fields = Object.entries(value).filter(([name]) => name !== "scriptDigest" && name !== "activationDigest");
    return fields.length ? (
      <dl className="space-y-1">
        {fields.map(([key, field]) => (
          <div className="grid items-baseline gap-1 sm:grid-cols-[minmax(0,27%)_minmax(0,1fr)]" key={key}>
            <dt className="break-words text-muted-foreground">{w.fields[key] ?? key}</dt>
            <dd className="[overflow-wrap:anywhere]">
              {key === "kind" && typeof field === "string" ? w.componentKinds[field] ?? field : <Value value={field} />}
            </dd>
          </div>
        ))}
      </dl>
    ) : w.none;
  }
  return String(value);
}

function ObjectDetail({ connectionId, kind, row }: Omit<ListProps, "coverage"> & { row: TrackedObject }) {
  const { t: { tracking: w, attributeDetail: scripts } } = useLocale();
  const [revealed, setRevealed] = useState(false);
  const path = trackingPath(connectionId);
  const id = encodeURIComponent(row.id);
  const changes = new URLSearchParams({ connectionId: String(connectionId), subjectKind: kind, subjectId: row.id });
  return (
    <div className="space-y-3 rounded-md bg-muted/40 p-3 text-xs">
      <Value value={row.fields} />
      {kind === "profile_scope" && <ExplainAssignment path={`${path}/profiles/${id}/explain`} />}
      {kind === "script" && (row.hasSource ? <>
        <Button variant="outline" size="sm" aria-expanded={revealed} onClick={() => setRevealed(!revealed)}>
          {revealed ? scripts.hideScript : scripts.showScript}
        </Button>
        {revealed && (
          <TrackingRead<string> path={`${path}/scripts/${id}`} error={w.sourceError}>
            {script => script === "" ? <p>{scripts.emptyScript}</p> : (
              <div className="space-y-1">
                <p className="text-muted-foreground">{w.sensitive}</p>
                <pre className="max-h-80 overflow-auto rounded-md border bg-background p-3">{script}</pre>
              </div>
            )}
          </TrackingRead>
        )}
      </> : <p>{w.noSource}</p>)}
      <Link className="block w-fit underline underline-offset-4" to={`/devices/changes?${changes}`}>{w.changes}</Link>
    </div>
  );
}

interface Assignment {
  scope: "included" | "excluded" | "outside" | "unknown";
  installed: boolean | null;
  scopeObservedAt: string;
  inventoryObservedAt: string | null;
  targetGroups: string[];
  excludedGroups: string[];
  directTarget: boolean;
  directExclusion: boolean;
  allComputers: boolean;
  limited: boolean;
  complete: boolean;
}

function ExplainAssignment({ path }: { path: string }) {
  const { locale, t: { tracking: w } } = useLocale();
  const [computer, setComputer] = useState("");
  const [requested, setRequested] = useState("");
  return (
    <div className="space-y-2 border-t pt-3">
      <form className="flex flex-wrap items-end gap-2" onSubmit={event => {
        event.preventDefault();
        setRequested(computer);
      }}>
        <label className="grid gap-1">{w.computer}
          <Input className="h-9" required pattern="[1-9][0-9]{0,18}" maxLength={19} inputMode="numeric" value={computer}
            onChange={event => { setComputer(event.target.value); setRequested(""); }} />
        </label>
        <Button type="submit" size="sm" variant="outline" disabled={!computer || computer === requested}>{w.explain}</Button>
      </form>
      {requested && (
        <TrackingRead<Assignment> path={`${path}?computerId=${encodeURIComponent(requested)}`} error={w.explainError}>
          {result => (
            <div className="space-y-2">
              <div className="grid gap-2 sm:grid-cols-2">
                <div className="rounded-md border bg-background p-2">
                  <p>{w.assignment} · <strong>{w.scope[result.scope]}</strong></p>
                  <p className="text-muted-foreground">{new Date(result.scopeObservedAt).toLocaleString(locale)}</p>
                </div>
                <div className="rounded-md border bg-background p-2">
                  <p>{w.inventory} · <strong><Value value={result.installed} /></strong></p>
                  <p className="text-muted-foreground">
                    {result.inventoryObservedAt ? new Date(result.inventoryObservedAt).toLocaleString(locale) : w.unknown}
                  </p>
                </div>
              </div>
              {!result.complete && <p className="font-medium">{w.incompleteEvidence}</p>}
              <dl className="grid gap-1">
                {(["allComputers", "directTarget", "directExclusion", "targetGroups", "excludedGroups", "limited"] as const).map(key => (
                  <div key={key} className="flex flex-wrap gap-x-2">
                    <dt className="text-muted-foreground">{key === "allComputers" ? w.fields.allComputers : w[key]}</dt>
                    <dd><Value value={result[key]} /></dd>
                  </div>
                ))}
              </dl>
            </div>
          )}
        </TrackingRead>
      )}
    </div>
  );
}
