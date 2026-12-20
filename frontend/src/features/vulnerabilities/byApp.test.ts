import { describe, expect, it } from "vitest";
import { appQuery, appsEmptySays, groupingOf } from "./byApp";

const ALL = ["critical", "high", "medium", "low"];

describe("the grouping the address asks for", () => {
  it("is by app unless the address says by build", () => {
    expect(groupingOf(new URLSearchParams())).toBe("app");
    expect(groupingOf(new URLSearchParams("vuln=kev"))).toBe("app");
    expect(groupingOf(new URLSearchParams("group=build"))).toBe("build");
    // Any other word is not a second way to ask for builds.
    expect(groupingOf(new URLSearchParams("group=version"))).toBe("app");
    expect(groupingOf(new URLSearchParams("group=app"))).toBe("app");
  });
});

describe("what the by-app read is asked", () => {
  it("asks for every band under With findings, and for the one band the address names", () => {
    expect(appQuery("findings", null, null)).toEqual({ severities: ALL, hasKev: false });
    expect(appQuery("findings", "critical", null)).toEqual({ severities: ["critical"], hasKev: false });
    expect(appQuery("findings", "low", null)).toEqual({ severities: ["low"], hasKev: false });
  });

  it("asks for KEV alone under On CISA KEV, and narrows it by a band beside it", () => {
    expect(appQuery("kev", null, null)).toEqual({ severities: [], hasKev: true });
    expect(appQuery("kev", "high", null)).toEqual({ severities: ["high"], hasKev: true });
  });

  it("has no by-app read for a filter that is about builds", () => {
    for (const vuln of ["unknown_app", "clean", "patchable", "all", ""]) expect(appQuery(vuln, null, null)).toBeNull();
    // No Jamf fix path is a statement about one build's titles, whatever it stands beside.
    expect(appQuery("findings", null, "unmatched")).toBeNull();
    expect(appQuery("kev", "critical", "unmatched")).toBeNull();
  });

  it("drops a band the route does not know rather than sending it", () => {
    expect(appQuery("findings", "severe", null)).toEqual({ severities: ALL, hasKev: false });
  });

  it("hands back its own list each time, so a caller cannot change the next answer", () => {
    appQuery("findings", null, null)!.severities.pop();
    expect(appQuery("findings", null, null)!.severities).toEqual(ALL);
  });
});

describe("what an empty by-app list says", () => {
  it("points at By build wherever that list has builds this one does not show, a search included", () => {
    expect(appsEmptySays(false, false, 3)).toBe("appsByBuild");
    expect(appsEmptySays(false, true, 1)).toBe("appsByBuild");
    // A version finds builds and no app: the by-app read matches name and bundle ID only.
    expect(appsEmptySays(true, false, 12)).toBe("appsByBuild");
  });

  it("answers for the search where no build matches it either", () => {
    expect(appsEmptySays(true, false, 0)).toBe("appsNoMatch");
    expect(appsEmptySays(true, true, 0)).toBe("appsNoMatch");
    expect(appsEmptySays(true, false, null)).toBe("appsNoMatch");
  });

  it("speaks for the fleet only when nothing narrows it and no build is listed either", () => {
    expect(appsEmptySays(false, false, 0)).toBe("appsNone");
    expect(appsEmptySays(false, true, 0)).toBe("appsNoRows");
  });

  it("does not claim builds exist while that read is still out", () => {
    expect(appsEmptySays(false, false, null)).toBe("appsNone");
    expect(appsEmptySays(false, true, null)).toBe("appsNoRows");
  });
});
