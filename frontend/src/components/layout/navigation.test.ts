import { describe, expect, it } from "vitest";
import { PERMISSIONS } from "@/features/auth/types";
import { navigationItems, navRuns, visibleNavigation, type NavItem } from "./navigation";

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

  it("an admin sees ten Settings entries in their declared order, whatever the flags and the data say (#1396)", () => {
    const ten = [
      "connections",
      "changeTracking",
      "destinations",
      "ai",
      "dataSharing",
      "accounts",
      "apiTokens",
      "myAccount",
      "featureFlags",
      "support"
    ];
    for (const flags of [NO_FLAGS, AI_ON]) {
      for (const answering of [SILENT, new Set(["corpus", "intelligenceAccess"])]) {
        expect(settingsChildren(visibleNavigation(EVERYTHING, flags, answering))).toEqual(ten);
      }
    }
  });

  it("the AI entry is listed for an account that may see any of its sections, with the switch on or off (#1396)", () => {
    // AI Activity stays readable with inference off, so the entry does not follow the switch.
    for (const flags of [NO_FLAGS, AI_ON]) {
      // The settings and the activity: SYSTEM_READ.
      expect(settingsChildren(visibleNavigation([PERMISSIONS.SYSTEM_READ], flags))).toEqual(["ai", "dataSharing", "myAccount"]);
      // The connections alone: TOKEN_CREATE.
      expect(settingsChildren(visibleNavigation([PERMISSIONS.TOKEN_CREATE], flags))).toEqual(["ai", "apiTokens", "myAccount"]);
      // Neither: nothing of AI is listed, whatever the switch says.
      expect(settingsChildren(visibleNavigation(VIEWER, flags))).toEqual(["myAccount", "support"]);
    }
    // It opens the page and stays lit on an address under it.
    const entry = settings(navigationItems)?.children?.find((child) => child.labelKey === "ai");
    expect(entry).toMatchObject({ to: "/settings/ai", end: false, anyPermission: [PERMISSIONS.SYSTEM_READ, PERMISSIONS.TOKEN_CREATE] });
    expect(entry?.permission).toBeUndefined();
    expect(entry?.flag).toBeUndefined();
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

  describe("the three entries folded into AI and Data Sharing (#1396)", () => {
    it("are listed for nobody: no permission, flag or answering data brings one back", () => {
      const everyFlag: ReadonlySet<string> = new Set(["ai_features", "intelligenceAccess", "agent", "vulnerabilities"]);
      const everyAnswer: ReadonlySet<string> = new Set(["corpus", "intelligenceAccess"]);
      for (const permissions of [VIEWER, AUDITOR, [PERMISSIONS.SYSTEM_READ], [PERMISSIONS.TOKEN_CREATE], EVERYTHING]) {
        const listed = settingsChildren(visibleNavigation(permissions, everyFlag, everyAnswer)) ?? [];
        for (const gone of ["aiActivity", "aiConnections", "intelligenceAccess"]) expect(listed).not.toContain(gone);
      }
      const addresses = settings(navigationItems)?.children?.map((child) => child.to) ?? [];
      for (const gone of ["/settings/ai/activity", "/settings/ai-connections", "/settings/intelligence-access"]) expect(addresses).not.toContain(gone);
    });

    it("Data Sharing, which holds Intelligence Access, still needs SYSTEM_READ and follows no data", () => {
      const OFFERED: ReadonlySet<string> = new Set(["intelligenceAccess"]);
      expect(settingsChildren(visibleNavigation(VIEWER, NO_FLAGS, OFFERED))).not.toContain("dataSharing");
      expect(settingsChildren(visibleNavigation([PERMISSIONS.SYSTEM_READ], NO_FLAGS, SILENT))).toContain("dataSharing");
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

describe("Settings, grouped (#1247)", () => {
  const P = PERMISSIONS;
  /** The analyst and the auditor as `permissions.py` resolves them, reduced to what the tree reads. */
  const ANALYST = [...VIEWER, P.CONNECTION_READ, P.AUDIT_READ, P.TOKEN_CREATE, P.DESTINATION_READ, P.SYSTEM_READ];
  const FULL_AUDITOR = [...ANALYST, P.ACCOUNT_READ];
  const declared = () => settings(navigationItems)?.children ?? [];
  const shape = (runs: ReturnType<typeof navRuns>) => runs.map((run) => [run.group, run.items.map((item) => item.labelKey)]);

  // The destinations, by address: ten entries, each with its gate. 1.8 had thirteen; #1396 made
  // AI Activity and AI connections sections of AI, and Intelligence Access a section of Data
  // Sharing, so AI is now listed for either of its sections' permissions and follows no flag.
  // Grouping may reorder the entries. It never adds, drops, re-addresses or re-gates one.
  /** The six top-level entries of 1.8. Grouping happens inside Settings and adds none. */
  const TOP_LEVEL = ["overview", "ask", "devices", "patchPlans", "posture", "settings"];
  const DESTINATIONS = [
    ["/settings/accounts", P.ACCOUNT_READ, null],
    ["/settings/ai", [P.SYSTEM_READ, P.TOKEN_CREATE], null],
    ["/settings/api-tokens", P.TOKEN_CREATE, null],
    ["/settings/change-tracking", P.CONNECTION_READ, null],
    ["/settings/connections", P.CONNECTION_READ, null],
    ["/settings/data-sharing", P.SYSTEM_READ, null],
    ["/settings/destinations", P.DESTINATION_READ, null],
    ["/settings/feature-flags", P.FEATURE_FLAG_WRITE, null],
    ["/settings/my-account", null, null],
    ["/settings/support", P.DEVICE_READ, null]
  ];

  it("keeps every destination at its address behind its gate, and adds no top-level entry", () => {
    const rows = declared().map((item) => [item.to, item.permission ?? item.anyPermission ?? null, item.flag ?? item.requires ?? null]);
    expect(rows.sort((a, b) => String(a[0]).localeCompare(String(b[0])))).toEqual(DESTINATIONS);
    expect(navigationItems.map((item) => item.labelKey)).toEqual(TOP_LEVEL);
  });

  it("lands every role where it landed before", () => {
    for (const role of [ANALYST, FULL_AUDITOR, EVERYTHING]) {
      expect(settings(visibleNavigation(role, AI_ON))?.to).toBe("/settings/connections");
    }
    expect(settings(visibleNavigation(VIEWER, AI_ON))?.to).toBe("/settings/my-account");
  });

  it("lists an administrator's entries under five headings", () => {
    const all = settings(visibleNavigation(EVERYTHING, AI_ON, new Set(["intelligenceAccess"])))?.children ?? [];
    expect(all).toHaveLength(10);
    expect(shape(navRuns(all))).toEqual([
      ["data", ["connections", "changeTracking", "destinations"]],
      ["ai", ["ai"]],
      ["sharing", ["dataSharing"]],
      ["access", ["accounts", "apiTokens", "myAccount"]],
      ["system", ["featureFlags", "support"]]
    ]);
    // Every entry has a group, and a group's entries are declared together.
    expect(new Set(navRuns(declared()).map((run) => run.group)).size).toBe(navRuns(declared()).length);
    expect(declared().every((item) => item.group)).toBe(true);
  });

  it("drops a heading with its last entry, and stays flat where headings would organise nothing", () => {
    // No Accounts, no Feature Flags, AI off: the AI group keeps its one entry and its heading.
    expect(shape(navRuns(settings(visibleNavigation(ANALYST, NO_FLAGS))?.children ?? []))).toEqual([
      ["data", ["connections", "changeTracking", "destinations"]],
      ["ai", ["ai"]],
      ["sharing", ["dataSharing"]],
      ["access", ["apiTokens", "myAccount"]],
      ["system", ["support"]]
    ]);
    // A viewer: two entries in two groups. One flat run, as in 1.8.
    expect(shape(navRuns(settings(visibleNavigation(VIEWER, NO_FLAGS))?.children ?? []))).toEqual([
      [undefined, ["myAccount", "support"]]
    ]);
    // A section that declares no groups.
    const devices = visibleNavigation(EVERYTHING, NO_FLAGS).find((item) => item.labelKey === "devices");
    expect(navRuns(devices?.children ?? []).map((run) => run.group)).toEqual([undefined]);
  });
});
