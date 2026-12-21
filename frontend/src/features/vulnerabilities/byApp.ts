import type { RiskSeverity } from "@/features/devices/applicationsApi";

/**
 * The decisions behind Current findings' grouping, as functions, so the node lane holds them
 * without rendering anything (`pageBands.ts` says why that matters here).
 *
 * The main list is grouped by app unless the address says `group=build`. One app is one row, read
 * from `GET /api/applications`, which is the read Devices › Applications draws: the two pages count
 * an app the same way, a finding once per Mac and build. That route narrows by any finding, by
 * severity band and by KEV and by nothing else, so a list filter either has an exact meaning there
 * or is a list of builds, and `appQuery` is the one place that says which.
 */

export type Grouping = "app" | "build";

/** The grouping the address asks for. Anything but `build` is by app, so a link written before the
 *  switch existed opens the list the page now opens with. */
export const groupingOf = (params: URLSearchParams): Grouping => (params.get("group") === "build" ? "build" : "app");

/** What `GET /api/applications` is asked under one list filter. */
export interface AppQuery {
  severities: RiskSeverity[];
  hasKev: boolean;
  /** An app with at least one finding, in a severity band or in none. */
  hasFindings: boolean;
}

const BANDS: readonly RiskSeverity[] = ["critical", "high", "medium", "low"];

/** The by-app read for a list filter, or `null` where the filter is about builds and has no
 *  meaning one grain up: outside the corpus, no findings, easily patchable and no Jamf fix path
 *  are each a statement about one build.
 *
 *  *With findings* asks for any finding and not for every band: a finding the corpus carries with
 *  no severity is in no band, and an app whose findings all lack one belongs on this list as much
 *  as its builds belong on the build list. A band, or KEV, is already a finding, so it is asked
 *  alone. */
export function appQuery(vuln: string, band: string | null, jamf: string | null): AppQuery | null {
  if (jamf !== null) return null;
  const one = BANDS.find((value) => value === band);
  const severities = one ? [one] : [];
  if (vuln === "findings") return { severities, hasKev: false, hasFindings: one === undefined };
  if (vuln === "kev") return { severities, hasKev: true, hasFindings: false };
  return null;
}

export type AppsEmpty = "appsNoMatch" | "appsByBuild" | "appsNoRows" | "appsNone";

/** Which sentence an empty by-app list says, chosen from the whole narrowing as `emptySays` is.
 *  `builds` is how many builds the same filter and search list under By build, or `null` while that
 *  read is out. Where it lists some and this list has none, *no app has a finding* and *nothing
 *  matches that search* would both be false, so the sentence points at the list that has them. That
 *  is asked first because it is what a search for a version meets: the build list searches
 *  versions and the by-app read matches name and bundle ID only. */
export function appsEmptySays(searched: boolean, narrowed: boolean, builds: number | null): AppsEmpty {
  if (builds !== null && builds > 0) return "appsByBuild";
  if (searched) return "appsNoMatch";
  return narrowed ? "appsNoRows" : "appsNone";
}
