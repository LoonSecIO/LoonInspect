// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Children, isValidElement, type ReactNode } from "react";
import { MemoryRouter, useLocation, useNavigate } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MobileNav } from "@/components/layout/MobileNav";
import { NavTree } from "@/components/layout/NavTree";
import { navigationItems, visibleNavigation } from "@/components/layout/navigation";
import { NavigationContext } from "@/components/layout/useNavigation";
import { PERMISSIONS } from "@/features/auth/types";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AppRoutes } from "@/routes";

/**
 * The Settings addresses as a saved link meets them (#1248): opened directly, by each
 * role, with the AI switch either way, and walked back and forward. Every page is a
 * stand-in that prints its own address, so a test reads which page a route drew.
 */
const reader = vi.hoisted(() => ({ grants: [] as string[] }));
vi.mock("@/features/auth/store", async original => ({
  ...(await original<typeof import("@/features/auth/store")>()),
  useHasPermission: (permission: string) => reader.grants.includes(permission)
}));
vi.mock("@/features/auth/RequireAuth", async () => ({ RequireAuth: (await import("react-router")).Outlet }));
vi.mock("@/App", async () => ({ App: (await import("react-router")).Outlet }));
vi.mock("@/features/system/BuildVersion", () => ({ BuildVersion: () => null }));
vi.mock("@/features/mdm/ConnectionsPage", () => ({ ConnectionsPage: () => <p>page /settings/connections</p> }));
vi.mock("@/features/changes/ChangeTrackingPage", () => ({ ChangeTrackingPage: () => <p>page /settings/change-tracking</p> }));
vi.mock("@/features/destinations/DestinationsPage", () => ({ DestinationsPage: () => <p>page /settings/destinations</p> }));
vi.mock("@/features/ai/AISettingsPage", () => ({ AISettingsPage: () => <p>page /settings/ai</p> }));
vi.mock("@/features/ai/AIActivityPage", () => ({ AIActivityPage: () => <p>page /settings/ai/activity</p> }));
vi.mock("@/features/mcp/McpSettingsPage", () => ({ McpSettingsPage: () => <p>page /settings/ai-connections</p> }));
vi.mock("@/features/system/DataSharingPage", () => ({ DataSharingPage: () => <p>page /settings/data-sharing</p> }));
vi.mock("@/features/system/IntelligenceAccessPage", () => ({ INTELLIGENCE_ACCESS_SECTION: "intelligence-access" }));
vi.mock("@/features/accounts/AccountsPage", () => ({ AccountsPage: () => <p>page /settings/accounts</p> }));
vi.mock("@/features/tokens/ApiTokensPage", () => ({ ApiTokensPage: () => <p>page /settings/api-tokens</p> }));
vi.mock("@/features/accounts/MyAccountPage", () => ({ MyAccountPage: () => <p>page /settings/my-account</p> }));
vi.mock("@/features/settings/FeatureFlagsPage", () => ({ FeatureFlagsPage: () => <p>page /settings/feature-flags</p> }));
vi.mock("@/features/support/SupportPage", () => ({ SupportPage: () => <p>page /settings/support</p> }));

const P = PERMISSIONS;
/** The four roles as `permissions.py` resolves them. */
const VIEWER = [P.DEVICE_READ, P.APP_READ, P.VULN_READ];
const SHARED = [P.CONNECTION_READ, P.AUDIT_READ, P.TOKEN_CREATE, P.MCP_CONNECT, P.DESTINATION_READ, P.SYSTEM_READ];
const ROLES = {
  viewer: VIEWER,
  analyst: [...VIEWER, ...SHARED, P.PATCH_CATALOG_SYNC, P.PATCH_PLAN_WRITE, P.DEVICE_SYNC],
  auditor: [...VIEWER, ...SHARED, P.ACCOUNT_READ],
  admin: Object.values(P)
} as const;
type Role = keyof typeof ROLES;

const settings = navigationItems.find(item => item.labelKey === "settings");
const DECLARED = (settings?.children ?? []).map(child => child.to);
const ANSWERING = new Set(["intelligenceAccess"]);
const flags = (ai: boolean) => new Set(ai ? ["ai_features"] : []);
const listed = (role: Role, ai: boolean) =>
  (visibleNavigation([...ROLES[role]], flags(ai), ANSWERING).find(item => item.labelKey === "settings")?.children ?? []).map(child => child.to);

function Address() {
  const { pathname, search, hash } = useLocation();
  return <output>{pathname + search + hash}</output>;
}

function History() {
  const navigate = useNavigate();
  return <><button onClick={() => void navigate(-1)}>back</button><button onClick={() => void navigate(1)}>forward</button></>;
}

function open(entries: string[], role: Role, ai = true, at = entries.length - 1) {
  reader.grants = [...ROLES[role]];
  useFeatureFlagStore.setState({ read: "read", enabled: flags(ai) });
  render(
    <MemoryRouter initialEntries={entries} initialIndex={at}>
      <LocaleProvider>
        <NavTree items={visibleNavigation(reader.grants, flags(ai), ANSWERING)} />
        <AppRoutes />
        <Address />
        <History />
      </LocaleProvider>
    </MemoryRouter>
  );
}

/** Which page stand-in is on screen, or `null` where the route refused. */
const page = () => screen.queryByText(/^page \//)?.textContent?.slice("page ".length) ?? null;
/** The headings of the groups in the list, and the one a person is in. */
const currentGroup = () => screen.getAllByRole("group").map(group => group.querySelector("p")).find(p => p?.dataset.current === "true")?.textContent;

/** jsdom lays nothing out, so it has no `scrollIntoView`. This records which link the list brought into view. */
const broughtIntoView: string[] = [];
beforeEach(() => {
  broughtIntoView.length = 0;
  Element.prototype.scrollIntoView = function (this: Element) { broughtIntoView.push(this.textContent ?? ""); };
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useFeatureFlagStore.setState({ read: "loading", enabled: new Set() });
  localStorage.removeItem("locale");
});

describe("a saved Settings link", () => {
  it("opens Intelligence Access under Data Sharing, keeping the query and replacing the old history entry", () => {
    open(["/settings/connections", "/settings/intelligence-access?from=bookmark"], "admin");
    expect(screen.getByRole("status").textContent).toBe("/settings/data-sharing?from=bookmark#intelligence-access");
    expect(page()).toBe("/settings/data-sharing");
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    expect(page()).toBe("/settings/connections");
  });

  it("the old Intelligence Access address still requires SYSTEM_READ", () => {
    open(["/settings/intelligence-access"], "viewer");
    expect(screen.getByRole("status").textContent).toBe("/settings/data-sharing#intelligence-access");
    expect(page()).toBeNull();
  });

  it("the route table holds the Settings list and the Intelligence Access redirect", () => {
    const paths: string[] = [];
    const walk = (node: ReactNode) => Children.forEach(node, child => {
      if (!isValidElement<{ path?: string; children?: ReactNode }>(child)) return;
      if (child.props.path) paths.push(child.props.path);
      walk(child.props.children);
    });
    walk(AppRoutes());
    const routed = paths.filter(path => path.startsWith("settings/")).map(path => "/" + path).sort();
    expect(routed).toEqual([...DECLARED, "/settings/intelligence-access"].sort());
    expect(routed).toHaveLength(13);
    // Six top-level entries, as in 1.8. Grouping happens inside Settings and adds none.
    expect(navigationItems.map(item => item.labelKey)).toEqual(["overview", "ask", "devices", "patchPlans", "posture", "settings"]);
  });

  it.each(["viewer", "analyst", "auditor", "admin"] as const)("opens for the %s role exactly where the list shows the entry", role => {
    for (const ai of [false, true]) {
      const shown = listed(role, ai);
      for (const address of DECLARED) {
        open([address], role, ai);
        // Listed means it opens, so no entry points at a refusal. Not listed means refused, so
        // a bookmark kept from a wider role reads why instead of drawing a page.
        expect([address, ai, page()]).toEqual([address, ai, shown.includes(address) ? address : null]);
        expect(screen.getByRole("status").textContent ?? "").toBe(address);
        cleanup();
      }
    }
  });

  it("says why to a viewer who follows a link kept from a wider role, and leaves the address alone", () => {
    open(["/settings/connections"], "viewer");
    expect(screen.getByRole("heading", { name: en.auth.noAccessTitle })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("/settings/connections");
    expect(screen.getByRole("link", { name: en.nav.settings }).getAttribute("href")).toBe("/settings/my-account");
    expect(screen.queryAllByRole("group")).toHaveLength(0);
  });
});

describe("direct entry into Settings › AI", () => {
  it.each([["en", en], ["de", de]] as const)("opens the page and marks its place in the list, in %s", (locale, words) => {
    localStorage.setItem("locale", locale);
    open(["/settings/ai"], "admin");
    expect(page()).toBe("/settings/ai");
    expect(screen.getByRole("link", { name: words.nav.ai }).getAttribute("aria-current")).toBe("page");
    expect(currentGroup()).toBe(words.navGroups.ai);
    // AI Activity sits one level below the same address and must not read as current too.
    expect(screen.getByRole("link", { name: words.nav.aiActivity }).getAttribute("aria-current")).toBeNull();
  });

  it("with the switch off, says so and points an administrator at Feature Flags; the list drops the entry", () => {
    open(["/settings/ai"], "admin", false);
    expect(page()).toBeNull();
    expect(screen.getByRole("heading", { name: en.flagGate.areas.ai_features.offTitle })).toBeTruthy();
    expect(screen.getByRole("link", { name: en.flagGate.featureFlagsLink }).getAttribute("href")).toBe("/settings/feature-flags");
    expect(screen.queryByRole("link", { name: en.nav.ai })).toBeNull();
    // The rest of the AI group is still there, so the way back to the switch's neighbours is one glance.
    expect(within(screen.getByRole("group", { name: en.navGroups.ai })).getAllByRole("link").map(link => link.textContent))
      .toEqual([en.nav.aiActivity, en.nav.aiConnections]);
  });

  it("with the switch off and no right to flip it, names who can and offers no link", () => {
    open(["/settings/ai"], "analyst", false);
    expect(screen.getByRole("heading", { name: en.flagGate.areas.ai_features.offTitle })).toBeTruthy();
    expect(screen.queryByRole("link", { name: en.flagGate.featureFlagsLink })).toBeNull();
  });

  it("refuses a viewer on permission whichever way the switch is", () => {
    for (const ai of [true, false]) {
      open(["/settings/ai"], "viewer", ai);
      expect(screen.getByRole("heading", { name: en.auth.noAccessTitle })).toBeTruthy();
      cleanup();
    }
  });

  it("draws neither the page nor a refusal until the switches have been read", () => {
    open(["/settings/ai"], "admin");
    act(() => useFeatureFlagStore.setState({ read: "loading" }));
    expect(page()).toBeNull();
    expect(screen.getByText(en.flagGate.checking)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: en.flagGate.areas.ai_features.offTitle })).toBeNull();
  });
});

it("back and forward keep each address, its page and its place in the list", () => {
  open(["/settings/connections", "/settings/ai", "/settings/accounts"], "admin", true, 1);
  const here = () => [screen.getByRole("status").textContent, page(), currentGroup()];
  expect(here()).toEqual(["/settings/ai", "/settings/ai", en.navGroups.ai]);
  fireEvent.click(screen.getByRole("button", { name: "back" }));
  expect(here()).toEqual(["/settings/connections", "/settings/connections", en.navGroups.data]);
  fireEvent.click(screen.getByRole("button", { name: "forward" }));
  fireEvent.click(screen.getByRole("button", { name: "forward" }));
  expect(here()).toEqual(["/settings/accounts", "/settings/accounts", en.navGroups.access]);
  // A link in the list moves on from there like any other step.
  fireEvent.click(screen.getByRole("link", { name: en.nav.aiActivity }));
  expect(here()).toEqual(["/settings/ai/activity", "/settings/ai/activity", en.navGroups.ai]);
  fireEvent.click(screen.getByRole("button", { name: "back" }));
  expect(here()).toEqual(["/settings/accounts", "/settings/accounts", en.navGroups.access]);
  // At each step the list brought the page's own entry into view: the entry, never its
  // section's link, which is also current on Connections.
  expect(broughtIntoView).toEqual([en.nav.ai, en.nav.connections, en.nav.ai, en.nav.accounts, en.nav.aiActivity, en.nav.accounts]);
});

it.each([["en", en], ["de", de]] as const)("the narrow-screen drawer lists the same groups in %s and closes on a choice", (locale, words) => {
  localStorage.setItem("locale", locale);
  vi.stubGlobal("matchMedia", () => ({ addEventListener() {}, removeEventListener() {} }));
  const items = visibleNavigation([...ROLES.admin], flags(true), ANSWERING);
  render(
    <MemoryRouter initialEntries={["/settings/ai"]}>
      <LocaleProvider>
        <NavigationContext.Provider value={items}><MobileNav /></NavigationContext.Provider>
        <Address />
      </LocaleProvider>
    </MemoryRouter>
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: words.common.openMenu }));
  const drawer = within(screen.getByRole("dialog", { name: words.common.menu }));
  expect(drawer.getAllByRole("group").map(group => group.querySelector("p")?.textContent)).toEqual(Object.values(words.navGroups));
  expect(drawer.getByRole("link", { name: words.nav.ai }).getAttribute("aria-current")).toBe("page");
  // The drawer is shorter than its list: it opens on the entry for the page a person is on.
  expect(broughtIntoView).toEqual([words.nav.ai]);
  fireEvent.click(drawer.getByRole("link", { name: words.nav.aiActivity }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("status").textContent).toBe("/settings/ai/activity");
});
