import {
  AppWindow,
  Database,
  FileCheck,
  Flag,
  FlaskConical,
  Layers3,
  History,
  Home,
  KeyRound,
  LifeBuoy,
  ListChecks,
  MessageCircleQuestionMark,
  Plug,
  Send,
  Settings,
  Share2,
  ShieldAlert,
  ShieldCheck,
  ShieldHalf,
  SlidersHorizontal,
  UserCircle,
  UserCog,
  type LucideIcon
} from "lucide-react";
import { PERMISSIONS, type PermissionName } from "@/features/auth/types";
import type { Translations } from "@/i18n/en";

/**
 * The navigation tree — what the product lists, and the rules for what one account sees.
 *
 * Pure on purpose, and separate from the components that draw it: two surfaces render
 * this tree (the sidebar at `md` and above, the drawer below it — #141), and the rules
 * here are the ones a screenshot cannot check. A hidden entry that should be visible is
 * a missing feature to the person it hides from, and a visible entry pointing at a page
 * the reader is then refused is #301's bug. `navigation.test.ts` pins them in the
 * frontend test lane ([#285](https://github.com/LoonSecIO/LoonInspect/issues/285)).
 */

export type NavKey = keyof Translations["nav"];
export type NavGroupKey = keyof Translations["navGroups"];

const EMPTY: ReadonlySet<string> = new Set();

export interface NavItem {
  labelKey: NavKey;
  icon: LucideIcon;
  to: string;
  end: boolean;
  /** Omitted where every role can see the page. */
  permission?: PermissionName;
  /** Every permission required by a compound read surface. */
  permissions?: readonly PermissionName[];
  /** Listed for an account that holds at least one of these: a page whose sections each keep a
   *  permission of their own, and which draws the sections this account may see (#1396). */
  anyPermission?: readonly PermissionName[];
  /** Listed only while this feature flag is on (Settings › AI, #319). Where `requires` is
   *  declared too the flag is that requirement's OVERRIDE and not a second condition —
   *  see `visibleNavigation`. */
  flag?: string;
  /** Listed only while the session found this data answering (#529). A per-item data gate,
   *  never a section's: a section follows its children, and Compliance below — #536's evidence
   *  report, read from this tenant's own ledger — is not governed by the corpus. */
  requires?: "corpus" | "intelligenceAccess";
  /** The heading this entry is listed under (#1247). Entries that share a group are declared
   *  next to each other. A group changes no address, permission, flag or page. */
  group?: NavGroupKey;
  children?: NavItem[];
}

/** A section's children as a surface draws them: one run per heading, or one run with none. */
export interface NavRun {
  group?: NavGroupKey;
  items: NavItem[];
}

const vulnerabilities: NavItem = {
  labelKey: "vulnerabilities",
  icon: ShieldAlert,
  to: "/posture/vulnerabilities",
  end: false
};

export const navigationItems: NavItem[] = [
  { labelKey: "overview", icon: Home, to: "/", end: true },
  // Ask (#1169): one question to the read-only agent. Listed only while the `agent` flag is on.
  // Asking has no permission of its own; the entry carries the one every role holds, as Support's
  // does, so an account with no role is not pointed at a page that refuses it.
  { labelKey: "ask", icon: MessageCircleQuestionMark, to: "/ask", end: false, flag: "agent", permission: PERMISSIONS.DEVICE_READ },
  {
    labelKey: "devices",
    icon: Database,
    to: "/devices",
    end: false,
    children: [
      { labelKey: "applications", icon: AppWindow, to: "/devices/applications", end: false },
      { labelKey: "attributes", icon: SlidersHorizontal, to: "/devices/attributes", end: false, permission: PERMISSIONS.DEVICE_READ },
      { labelKey: "groups", icon: Layers3, to: "/devices/groups", end: false, permission: PERMISSIONS.DEVICE_READ },
      { labelKey: "changes", icon: History, to: "/devices/changes", end: false }
    ]
  },
  { labelKey: "patchPlans", icon: ListChecks, to: "/patch-plans", end: false,
    permissions: [PERMISSIONS.APP_READ, PERMISSIONS.DEVICE_READ] },
  // Top-level, between Devices and Settings, and pointing at its own first child the way
  // Settings points at Connections (#529). `Posture`, not `Risks`: risk is a judgement this
  // product does not make — absent-not-zero counts, no ratios stored — and a section called
  // Risks is where the first "risk score per Mac" request comes from.
  {
    labelKey: "posture",
    icon: ShieldHalf,
    to: vulnerabilities.to,
    end: false,
    children: [
      { ...vulnerabilities, permission: PERMISSIONS.VULN_READ, requires: "corpus", flag: "vulnerabilities" },
      // No `requires` and no flag (#536): the report reads this tenant's own observation ledger, so there is
      // no corpus to wait on. `audit:read` is the endpoint's own permission and the route's gate (#301).
      {
        labelKey: "compliance",
        icon: FileCheck,
        to: "/posture/compliance",
        end: false,
        permission: PERMISSIONS.AUDIT_READ
      },
      { labelKey: "osPosture", icon: ShieldHalf, to: "/posture/macos", end: true, permission: PERMISSIONS.DEVICE_READ },
    ]
  },
  {
    labelKey: "settings",
    icon: Settings,
    to: "/settings/connections",
    end: false,
    // Grouped (#1247) so thirteen entries read as five short lists. Connections stays first:
    // it is the section's own target. My Account stays ahead of Support, so an account that
    // sees only those two still lands on My Account.
    children: [
      {
        labelKey: "connections",
        icon: Plug,
        to: "/settings/connections",
        end: false,
        permission: PERMISSIONS.CONNECTION_READ,
        group: "data"
      },
      {
        labelKey: "changeTracking",
        icon: ListChecks,
        to: "/settings/change-tracking",
        end: false,
        permission: PERMISSIONS.CONNECTION_READ,
        group: "data"
      },
      {
        labelKey: "destinations",
        icon: Send,
        to: "/settings/destinations",
        end: false,
        permission: PERMISSIONS.DESTINATION_READ,
        group: "data"
      },
      // One entry for three sections (#1396): the AI settings, AI Activity and AI connections.
      // Each section keeps its own rule on the page: the settings need SYSTEM_READ and the
      // `ai_features` switch, the activity needs SYSTEM_READ alone and stays readable with
      // inference off, and the connections need TOKEN_CREATE. So the entry is listed for an
      // account that holds either permission, whatever the switch says: with it off the page
      // still holds the history, and says that AI is off where its settings would be.
      {
        labelKey: "ai",
        icon: FlaskConical,
        to: "/settings/ai",
        end: false,
        anyPermission: [PERMISSIONS.SYSTEM_READ, PERMISSIONS.TOKEN_CREATE],
        group: "ai"
      },
      {
        labelKey: "dataSharing",
        icon: Share2,
        to: "/settings/data-sharing",
        end: false,
        permission: PERMISSIONS.SYSTEM_READ,
        group: "sharing"
      },
      // Listed while the page has something for this reader (#622, #706): the paid preview
      // or contribution receipts, whose switches are deployment configuration and never a
      // customer toggle, or a case an administrator can still withdraw. The entry follows
      // that verdict as read by `intelligenceStore`, and a failed read hides it.
      {
        labelKey: "intelligenceAccess",
        icon: ShieldCheck,
        to: "/settings/intelligence-access",
        end: false,
        permission: PERMISSIONS.SYSTEM_READ,
        requires: "intelligenceAccess",
        group: "sharing"
      },
      {
        labelKey: "accounts",
        icon: UserCog,
        to: "/settings/accounts",
        end: false,
        permission: PERMISSIONS.ACCOUNT_READ,
        group: "access"
      },
      {
        labelKey: "apiTokens",
        icon: KeyRound,
        to: "/settings/api-tokens",
        end: false,
        permission: PERMISSIONS.TOKEN_CREATE,
        group: "access"
      },
      // Ungated: everyone has a profile and a password to change.
      { labelKey: "myAccount", icon: UserCircle, to: "/settings/my-account", end: false, group: "access" },
      {
        labelKey: "featureFlags",
        icon: Flag,
        to: "/settings/feature-flags",
        end: false,
        permission: PERMISSIONS.FEATURE_FLAG_WRITE,
        group: "system"
      },
      // Last, so it is where a person scans when nothing else worked. The permission
      // matches the route's own gate in routes.tsx — DEVICE_READ, the floor every
      // role holds — so this entry cannot become a nav item pointing at a page the
      // reader is then refused (#301).
      {
        labelKey: "support",
        icon: LifeBuoy,
        to: "/settings/support",
        end: false,
        permission: PERMISSIONS.DEVICE_READ,
        group: "system"
      }
    ]
  }
];

/**
 * The tree one account may see: entries gated on a permission the account lacks or a
 * flag that is off are dropped, a section whose every child is hidden goes with them,
 * and a section whose own target was one of the hidden children is re-pointed at the
 * first child left standing.
 *
 * `answering` is the third input (#529): the data requirements this session found
 * satisfied. It defaults to the empty set, so a read that has not landed — or one that
 * FAILED — hides the entries that need it, exactly as a failed flag read does, and is
 * never reported anywhere as the data being "off".
 *
 * `permissions` arrives from the server as plain strings and is read as such; the
 * constants in `PERMISSIONS` are what narrow it, so an unknown grant is ignored rather
 * than a type error. `undefined` is the pre-bootstrap state and sees the same tree as an
 * account with no grants at all. Returns fresh arrays and never mutates the declared
 * tree — the re-pointing above would otherwise persist across accounts in one session.
 */
export function visibleNavigation(
  permissions: Iterable<string> | undefined,
  enabledFlags: ReadonlySet<string>,
  answering: ReadonlySet<string> = EMPTY
): NavItem[] {
  const granted = new Set(permissions ?? []);
  const allowed = (item: NavItem) => {
    if (item.permission && !granted.has(item.permission)) return false;
    if (item.permissions?.some(permission => !granted.has(permission))) return false;
    if (item.anyPermission && !item.anyPermission.some(permission => granted.has(permission))) return false;
    const flagOn = item.flag !== undefined && enabledFlags.has(item.flag);
    // A `requires` entry is listed when the data answers **or** the flag overrides it. The
    // flag is not a second condition: an entry that followed both would be hidden for
    // everyone whose corpus answers and whose flag is off, which is every customer.
    if (item.requires) return flagOn || answering.has(item.requires);
    return item.flag === undefined || flagOn;
  };

  return navigationItems.filter(allowed).flatMap((item) => {
    if (!item.children) return [item];

    const children = item.children.filter(allowed);
    // The parent's own target may itself be one of the hidden children (Settings
    // points at Connections). Re-point it rather than linking somewhere this
    // account will just be refused.
    const ownTargetHidden = item.children.some((child) => child.to === item.to && !allowed(child));

    // With no findings tab, keep the old Posture landing page (Compliance or macOS).
    // The reference policy remains available at its previous position under the shared label.
    if (item.labelKey === "posture" && ownTargetHidden && granted.has(PERMISSIONS.APP_READ)) {
      children.push({ ...vulnerabilities, permission: PERMISSIONS.APP_READ });
    }
    if (children.length === 0) return [];
    return [{ ...item, children, to: ownTargetHidden ? children[0].to : item.to }];
  });
}

/**
 * A section's children as the runs a surface draws (#1247): neighbours that share a group
 * form one run under that group's heading.
 *
 * Headings appear only when some group holds two or more of the entries this account can
 * see. A viewer's two Settings entries fall in two groups, and two headings over two links
 * organise nothing, so that list stays flat, as it was before grouping. A section that
 * declares no groups is always one flat run.
 */
export function navRuns(children: NavItem[]): NavRun[] {
  const runs: NavRun[] = [];
  for (const child of children) {
    const last = runs[runs.length - 1];
    if (last && last.group === child.group) last.items.push(child);
    else runs.push({ group: child.group, items: [child] });
  }
  return runs.some((run) => run.group && run.items.length > 1) ? runs : [{ items: children }];
}
