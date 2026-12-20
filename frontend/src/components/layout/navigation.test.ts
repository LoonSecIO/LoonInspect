import { describe, expect, it } from "vitest";
import { PERMISSIONS } from "@/features/auth/types";
import { navigationItems, visibleNavigation, type NavItem } from "./navigation";

const NO_FLAGS: ReadonlySet<string> = new Set();
const AI_ON: ReadonlySet<string> = new Set(["ai_features"]);
const VULN_ON: ReadonlySet<string> = new Set(["vulnerabilities"]);
/** What `corpusStore` hands the tree: a date, from a read that landed (#529). */
const ANSWERING: ReadonlySet<string> = new Set(["corpus"]);
const SILENT: ReadonlySet<string> = new Set();
const EVERYTHING = Object.values(PERMISSIONS);

/** The roles as `permissions.py` resolves them, reduced to what the tree reads. */
const VIEWER = [PERMISSIONS.DEVICE_READ, PERMISSIONS.APP_READ, PERMISSIONS.VULN_READ];
/** The Auditor, reduced the same way: the inventory floor plus the report's own `audit:read`. */
const AUDITOR = [...VIEWER, PERMISSIONS.AUDIT_READ];

const paths = (items: NavItem[]) => items.map((item) => item.to);
const posture = (items: NavItem[]) => items.find((item) => item.labelKey === "posture");
const settings = (items: NavItem[]) => items.find((item) => item.labelKey === "settings");
const settingsChildren = (items: NavItem[]) => settings(items)?.children?.map((child) => child.labelKey);

describe("visibleNavigation", () => {
  it("a viewer sees every fleet page and only the ungated Settings entries", () => {
    const items = visibleNavigation(VIEWER, NO_FLAGS);

    expect(paths(items)).toEqual(["/", "/devices", "/patch-plans", "/posture/macos", "/settings/my-account"]);
    expect(items[1].children?.map((child) => child.to)).toEqual([
      "/devices/applications",
      "/devices/attributes",
      "/devices/groups",
      "/devices/changes"
    ]);
    // Support is gated on DEVICE_READ precisely so a viewer keeps it (#301).
    expect(settingsChildren(items)).toEqual(["myAccount", "support"]);
  });

  it("Settings is re-pointed at its first visible child when Connections is hidden", () => {
    // The parent's declared target is Connections, which a viewer cannot open; a link
    // there would be a nav item pointing at a refusal.
    expect(settings(visibleNavigation(VIEWER, NO_FLAGS))?.to).toBe("/settings/my-account");
    // An admin keeps the declared target.
    expect(settings(visibleNavigation(EVERYTHING, NO_FLAGS))?.to).toBe("/settings/connections");
  });

  it("no grants at all — and the pre-bootstrap undefined — still reach My Account", () => {
    for (const permissions of [[], undefined]) {
      const items = visibleNavigation(permissions, NO_FLAGS);
      expect(paths(items)).toEqual(["/", "/devices", "/settings/my-account"]);
      expect(paths(items[1].children ?? [])).not.toContain("/devices/attributes");
      expect(settingsChildren(items)).toEqual(["myAccount"]);
    }
  });

  it("an admin sees the Settings entries in their declared order", () => {
    expect(settingsChildren(visibleNavigation(EVERYTHING, NO_FLAGS))).toEqual([
      "connections",
      "changeTracking",
      "featureFlags",
      "apiTokens",
      "aiConnections",
      "dataSharing",
      "aiActivity",
      "destinations",
      "accounts",
      "myAccount",
      "support"
    ]);
  });

  it("the AI entry needs the flag and the permission, and lands beside Data Sharing", () => {
    // The flag alone: the permission gate still holds.
    expect(settingsChildren(visibleNavigation(VIEWER, AI_ON))).toEqual(["myAccount", "support"]);
    // The permission alone: no top-level /ai exists until the switch is on (#319).
    expect(settingsChildren(visibleNavigation([PERMISSIONS.SYSTEM_READ], NO_FLAGS))).toEqual([
      "dataSharing",
      "aiActivity",
      "myAccount"
    ]);
    // Both.
    expect(settingsChildren(visibleNavigation([PERMISSIONS.SYSTEM_READ], AI_ON))).toEqual([
      "dataSharing",
      "aiActivity",
      "ai",
      "myAccount"
    ]);
  });

  it("AI connection setup remains reachable while AI is off, only for accounts that can mint tokens", () => {
    expect(settingsChildren(visibleNavigation([PERMISSIONS.TOKEN_CREATE], NO_FLAGS))).toEqual([
      "apiTokens", "aiConnections", "myAccount"
    ]);
    expect(settingsChildren(visibleNavigation(VIEWER, AI_ON))).not.toContain("aiConnections");
  });

  describe("Posture › Vulnerabilities", () => {
    it.each([
      ["neither", NO_FLAGS, SILENT, false],
      ["the corpus alone", NO_FLAGS, ANSWERING, true],
      ["the flag alone", VULN_ON, SILENT, true],
      ["both", VULN_ON, ANSWERING, true]
    ])("lists the shared destination once with %s", (_name, flags, answering, findings) => {
      const section = posture(visibleNavigation(VIEWER, flags, answering));
      expect(section?.to).toBe(findings ? "/posture/vulnerabilities" : "/posture/macos");
      expect(section?.children?.map(child => child.labelKey)).toEqual(
        findings ? ["vulnerabilities", "osPosture"] : ["osPosture", "vulnerabilities"]
      );
      const findingsOnly = posture(visibleNavigation([PERMISSIONS.VULN_READ], flags, answering));
      expect(findingsOnly?.to).toBe(findings ? "/posture/vulnerabilities" : undefined);
    });

    it("lists the policy for an app reader even without corpus status or any other grants", () => {
      for (const flags of [NO_FLAGS, VULN_ON]) {
        expect(posture(visibleNavigation([PERMISSIONS.APP_READ], flags))?.to).toBe("/posture/vulnerabilities");
        expect(posture(visibleNavigation([PERMISSIONS.DEVICE_READ], flags, ANSWERING))?.children?.map(child => child.labelKey))
          .toEqual(["osPosture"]);
      }
    });

    it("keeps Compliance first for auditors until findings can be listed", () => {
      const section = posture(visibleNavigation(AUDITOR, NO_FLAGS, SILENT));
      expect(section?.children?.map(child => child.labelKey)).toEqual(["compliance", "osPosture", "vulnerabilities"]);
      expect(section?.to).toBe("/posture/compliance");
      expect(posture(visibleNavigation(EVERYTHING, NO_FLAGS, ANSWERING))?.children?.map(child => child.labelKey))
        .toEqual(["vulnerabilities", "compliance", "osPosture"]);
    });

    it("the retired patch_policy flag changes no account's tree", () => {
      for (const permissions of [[], [PERMISSIONS.DEVICE_READ], VIEWER, AUDITOR, EVERYTHING]) {
        expect(visibleNavigation(permissions, new Set(["patch_policy"]), SILENT)).toEqual(visibleNavigation(permissions, NO_FLAGS, SILENT));
      }
    });

    it("sits between Patch Plans and Settings", () => {
      expect(visibleNavigation(EVERYTHING, NO_FLAGS, ANSWERING).map(item => item.labelKey)).toEqual([
        "overview", "devices", "patchPlans", "posture", "settings"
      ]);
    });
  });

  describe("Settings › Intelligence Access (#622, #706)", () => {
    /** What `intelligenceStore` hands the tree when the page has something for this reader: the paid preview,
     *  contribution receipts, or a case to withdraw (its own tests pin which answers those are). */
    const OFFERED: ReadonlySet<string> = new Set(["intelligenceAccess"]);

    it("is listed only where the store says the page answers, right after Data Sharing", () => {
      expect(settingsChildren(visibleNavigation(EVERYTHING, NO_FLAGS))).not.toContain("intelligenceAccess");
      const children = settingsChildren(visibleNavigation(EVERYTHING, NO_FLAGS, OFFERED)) ?? [];
      expect(children[children.indexOf("dataSharing") + 1]).toBe("intelligenceAccess");
    });

    it("still needs SYSTEM_READ, and no feature flag can list it", () => {
      expect(settingsChildren(visibleNavigation(VIEWER, NO_FLAGS, OFFERED))).not.toContain("intelligenceAccess");
      const flagged: ReadonlySet<string> = new Set(["intelligenceAccess"]);
      expect(settingsChildren(visibleNavigation(EVERYTHING, flagged, SILENT))).not.toContain("intelligenceAccess");
    });
  });

  describe("Ask (#1169)", () => {
    const AGENT_ON: ReadonlySet<string> = new Set(["agent"]);
    const top = (items: NavItem[]) => items.map((item) => item.labelKey);

    it("is listed directly under Overview for every role while the agent flag is on", () => {
      for (const permissions of [VIEWER, AUDITOR, EVERYTHING]) {
        const items = visibleNavigation(permissions, AGENT_ON);
        expect(top(items).slice(0, 3)).toEqual(["overview", "ask", "devices"]);
        expect(items[1]).toMatchObject({ to: "/ask", end: false, flag: "agent", permission: PERMISSIONS.DEVICE_READ });
        expect(items[1].children).toBeUndefined();
      }
    });

    it("is hidden while the flag is off, and when the flags could not be read", () => {
      // A flag read that failed hands the tree the empty set (`flagStore`), as a flag that is off
      // does: the entry is hidden either way, and the route's guard is what tells the two apart.
      for (const permissions of [VIEWER, EVERYTHING]) {
        expect(top(visibleNavigation(permissions, NO_FLAGS))).not.toContain("ask");
      }
    });

    it("follows its own flag alone: no other flag and no answering data lists it", () => {
      expect(top(visibleNavigation(EVERYTHING, AI_ON, ANSWERING))).not.toContain("ask");
      expect(top(visibleNavigation(EVERYTHING, new Set(["ai_features", "vulnerabilities", "fleet_maintained_apps"]), ANSWERING))).not.toContain("ask");
      // And its flag lists nothing but it.
      const without = (items: NavItem[]) => JSON.stringify(items.filter((item) => item.labelKey !== "ask"));
      expect(without(visibleNavigation(EVERYTHING, AGENT_ON))).toBe(without(visibleNavigation(EVERYTHING, NO_FLAGS)));
    });

    it("is hidden from an account without device:read, whatever else it holds", () => {
      const noDeviceRead = EVERYTHING.filter((permission) => permission !== PERMISSIONS.DEVICE_READ);
      for (const permissions of [[], undefined, [PERMISSIONS.SYSTEM_READ], noDeviceRead]) {
        expect(top(visibleNavigation(permissions, AGENT_ON))).not.toContain("ask");
      }
    });
  });

  it("an unknown grant is ignored rather than trusted", () => {
    const items = visibleNavigation(["connection:read ", "CONNECTION:READ", "everything"], NO_FLAGS);
    expect(settingsChildren(items)).toEqual(["myAccount"]);
  });

  it("returns fresh arrays and leaves the declared tree untouched", () => {
    const before = JSON.stringify(navigationItems.map((item) => [item.to, item.children?.length]));
    const items = visibleNavigation(VIEWER, NO_FLAGS);

    expect(settings(items)).not.toBe(settings(navigationItems));
    expect(JSON.stringify(navigationItems.map((item) => [item.to, item.children?.length]))).toBe(before);
    expect(settings(navigationItems)?.to).toBe("/settings/connections");
  });
});

it("lists Patch Plans directly for inventory readers, including read-only roles, and requires both grants", () => {
  for (const permissions of [VIEWER, AUDITOR, EVERYTHING]) {
    expect(visibleNavigation(permissions, NO_FLAGS).find(item => item.labelKey === "patchPlans")?.to).toBe("/patch-plans");
  }
  for (const permissions of [[], [PERMISSIONS.APP_READ], [PERMISSIONS.DEVICE_READ]]) {
    expect(visibleNavigation(permissions, NO_FLAGS).find(item => item.labelKey === "patchPlans")).toBeUndefined();
  }
});
