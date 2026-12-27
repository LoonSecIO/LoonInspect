import { useEffect, useState } from "react";
import { readFailure, type ReadFailure } from "./scope";
import { listCatalog } from "@/features/catalog/api";
import { readScope } from "@/features/catalog/deviceScope";

/** The two reads behind `FindingsScope.tsx`: which device filter the address asks for, and how much
 *  of what is installed inside it the corpus could check. */

/** The device filter to send, or `undefined` when the address holds none. An empty scope is no
 *  filter. One that does not parse is still sent, so the server refuses it and the page says the
 *  read failed: dropping it would list every Mac under a link that asked for some of them. */
export function appliedScope(params: URLSearchParams): string | undefined {
  const raw = params.get("deviceScope");
  if (!raw) return undefined;
  const scope = readScope(raw);
  const empty = scope !== null && scope.rules.length === 0 && scope.connectionId == null && scope.mode !== "smart_group";
  return empty ? undefined : raw;
}

export interface CoverageRead {
  /** Installed builds, under the device filter in hand. */
  installed: number;
  /** Those the answering corpus has no verdict for. */
  outside: number;
}

/** Both figures from ONE response, so they are counted over the same join and cannot disagree: the
 *  list of builds outside the corpus carries its own total, and the summary beside it counts every
 *  installed build. One read per device filter and none per search, because the line speaks for the
 *  whole filter. `null` while it is out or where the response has no summary; `"failed"` in words. */
export function useCoverage(scope: string | undefined, enabled: boolean): CoverageRead | ReadFailure | null {
  const [read, setRead] = useState<{ scope: string | undefined; value: CoverageRead | ReadFailure | null } | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    listCatalog({ vuln: "unknown_app", pageSize: 1, deviceScope: scope })
      .then((response) => {
        if (cancelled) return;
        setRead({ scope, value: response.summary ? { installed: response.summary.installed, outside: response.total } : null });
      })
      .catch(error => { if (!cancelled) setRead({ scope, value: readFailure(error, scope) }); });
    return () => { cancelled = true; };
  }, [scope, enabled]);
  // A figure read under another filter is not this filter's figure.
  return enabled && read !== null && read.scope === scope ? read.value : null;
}
