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
 *
 * Since #1396 three of the thirteen addresses are sections of another page. The page that
 * holds AI's three is the product's own (`AIPage`), with a stand-in for each section that
 * prints its section, so a test reads which sections an account was shown.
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
// The settings stand-in has the one part of the real page that AI Activity links to, under the id the real one gives it.
vi.mock("@/features/ai/AISettingsPage", () => ({
  AISettingsPage: () => <><p>page /settings/ai</p><h2 id="ai-endpoint" tabIndex={-1}>part ai-endpoint</h2></>
}));
// A section stand-in says how it was drawn: as one section among others, or as the page alone. Its line carries
// the id an address can name, as the real title does, so the page can put the keyboard on it.
vi.mock("@/features/ai/AIActivityPage", async () => {
  const { Link } = await import("react-router");
  return {
    AIActivityPage: ({ section, setup }: { section?: string; setup?: { state: string; id?: string } }) => <>
      <p id={section} tabIndex={-1} data-setup={setup ? `${setup.state}${setup.id ? ` ${setup.id}` : ""}` : "none"}>{section ? `section ${section}` : "alone activity"}</p>
      {/* The real section's link to the provider setup, where the page says the setup is on it. */}
      {setup?.id && <Link to={{ hash: `#${setup.id}` }}>to the provider setup</Link>}
    </>
  };
});
vi.mock("@/features/mcp/McpSettingsPage", () => ({
  McpSettingsPage: ({ section, embedded }: { section?: string; embedded?: boolean }) => <p id={section} tabIndex={-1}>{embedded ? `section ${section}` : "alone connections"}</p>
}));
vi.mock("@/features/system/DataSharingPage", () => ({ DataSharingPage: () => <p>page /settings/data-sharing</p> }));
vi.mock("@/features/system/IntelligenceAccessPage", () => ({ INTELLIGENCE_ACCESS_SECTION: "intelligence-access", IntelligenceAccessPage: () => <p>section intelligence-access</p> }));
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
/** The three addresses that were pages until #1396, and where each one's section is now. */
const MOVED = {
  "/settings/ai/activity": "/settings/ai#ai-activity",
  "/settings/ai-connections": "/settings/ai#ai-connections",
  "/settings/intelligence-access": "/settings/data-sharing#intelligence-access"
} as const;
/** What `intelligenceStore` hands the list while Intelligence Access has something to show. No entry
 *  follows it since #1396, and these tests hold it at yes to show that. */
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

function open(entries: string[], role: Role | readonly string[], ai = true, at = entries.length - 1) {
  reader.grants = [...(typeof role === "string" ? ROLES[role] : role)];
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
/** What Settings › AI drew, top to bottom: the settings (as their page stand-in), each section, and a
 *  folded page drawn alone because it is the only one this account may see. */
const drawn = () => screen.queryAllByText(/^(page \/settings\/ai$|section |alone )/).map(one => one.textContent);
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
  it("the route table holds the ten Settings addresses the list declares and the three that became sections, and no other", () => {
    const paths: string[] = [];
    const walk = (node: ReactNode) => Children.forEach(node, child => {
      if (!isValidElement<{ path?: string; children?: ReactNode }>(child)) return;
      if (child.props.path) paths.push(child.props.path);
      walk(child.props.children);
    });
    walk(AppRoutes());
    const routed = paths.filter(path => path.startsWith("settings/")).map(path => "/" + path).sort();
    expect(DECLARED).toHaveLength(10);
    expect(routed).toEqual([...DECLARED, ...Object.keys(MOVED)].sort());
    // Six top-level entries, as in 1.8. Grouping happens inside Settings and adds none.
    expect(navigationItems.map(item => item.labelKey)).toEqual(["overview", "ask", "devices", "patchPlans", "posture", "settings"]);
  });

  it.each(["viewer", "analyst", "auditor", "admin"] as const)("opens for the %s role exactly where the list shows the entry", role => {
    for (const ai of [false, true]) {
      const shown = listed(role, ai);
      for (const address of DECLARED) {
        open([address], role, ai);
        // Listed means it opens, so no entry points at a refusal. Not listed means refused, so
        // a bookmark kept from a wider role reads why instead of drawing a page. Settings › AI
        // opens when it draws at least one of its sections, with the switch on or off.
        const opened = address === "/settings/ai" ? drawn().length > 0 : page() === address;
        expect([address, ai, opened]).toEqual([address, ai, shown.includes(address)]);
        expect(!opened && screen.queryByRole("heading", { name: en.auth.noAccessTitle }) === null).toBe(false);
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

describe("the three addresses that became sections (#1396)", () => {
  it.each(Object.entries(MOVED))("%s opens %s", (old, now) => {
    open([old], "admin");
    expect(screen.getByRole("status").textContent).toBe(now);
    expect(page()).toBe(now.split("#")[0]);
  });

  it("carries what followed the `?`, so a saved filter of AI Activity still filters", () => {
    open(["/settings/ai/activity?start=2026-12-01&end=2026-12-07&service=local"], "admin");
    expect(screen.getByRole("status").textContent).toBe("/settings/ai?start=2026-12-01&end=2026-12-07&service=local#ai-activity");
    expect(drawn()).toContain("section ai-activity");
  });

  it("leaves no stop of its own in the history: Back goes to where the person was", () => {
    open(["/settings/accounts", "/settings/ai-connections"], "admin");
    expect(screen.getByRole("status").textContent).toBe("/settings/ai#ai-connections");
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    expect(screen.getByRole("status").textContent).toBe("/settings/accounts");
    fireEvent.click(screen.getByRole("button", { name: "forward" }));
    expect(screen.getByRole("status").textContent).toBe("/settings/ai#ai-connections");
  });

  it("is refused for a viewer by the page it opens, in the words every guard uses", () => {
    for (const old of Object.keys(MOVED)) {
      open([old], "viewer");
      expect(screen.getByRole("heading", { name: en.auth.noAccessTitle })).toBeTruthy();
      expect([page(), drawn()]).toEqual([null, []]);
      cleanup();
    }
  });
});

describe("Settings › AI, three sections under three rules (#1396)", () => {
  it.each([["en", en], ["de", de]] as const)("opens the page and marks its place in the list, in %s", (locale, words) => {
    localStorage.setItem("locale", locale);
    open(["/settings/ai"], "admin");
    expect(drawn()).toEqual(["page /settings/ai", "section ai-activity", "section ai-connections"]);
    expect(screen.getByRole("link", { name: words.nav.ai }).getAttribute("aria-current")).toBe("page");
    expect(currentGroup()).toBe(words.navGroups.ai);
    // The two folded pages have no entry of their own in the list any more: its AI group holds one link.
    expect(within(screen.getByRole("group", { name: words.navGroups.ai })).getAllByRole("link").map(link => link.textContent)).toEqual([words.nav.ai]);
    // They are found from the top of the page instead, before the settings.
    const jumps = within(screen.getByRole("navigation", { name: words.ai.sections })).getAllByRole("link");
    expect(jumps.map(link => [link.textContent, link.getAttribute("href")])).toEqual([
      [words.nav.aiActivity, "/settings/ai#ai-activity"],
      [words.nav.aiConnections, "/settings/ai#ai-connections"]
    ]);
    expect(jumps[0].compareDocumentPosition(screen.getByText("page /settings/ai")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("the way down the page keeps what follows the `?`, is there with the switch off, and is left out where there is one section", () => {
    const hrefs = () => within(screen.getByRole("navigation", { name: en.ai.sections })).getAllByRole("link").map(link => link.getAttribute("href"));
    open(["/settings/ai?start=2026-12-01&service=local"], "admin");
    expect(hrefs()).toEqual(["/settings/ai?start=2026-12-01&service=local#ai-activity", "/settings/ai?start=2026-12-01&service=local#ai-connections"]);
    cleanup();
    open(["/settings/ai"], "admin", false);
    expect(hrefs()).toEqual(["/settings/ai#ai-activity", "/settings/ai#ai-connections"]);
    cleanup();
    // An account that reads the settings has AI Activity under them, and is shown the way to it, and to
    // nothing it may not open.
    open(["/settings/ai?start=2026-12-01"], [P.SYSTEM_READ]);
    expect(hrefs()).toEqual(["/settings/ai?start=2026-12-01#ai-activity"]);
    cleanup();
    // One section alone needs no way down.
    open(["/settings/ai"], [P.TOKEN_CREATE]);
    expect(screen.queryByRole("navigation", { name: en.ai.sections })).toBeNull();
  });

  it("following the way down puts the keyboard on the section it names", () => {
    open(["/settings/ai"], "admin");
    fireEvent.click(within(screen.getByRole("navigation", { name: en.ai.sections })).getByRole("link", { name: en.nav.aiConnections }));
    expect(screen.getByRole("status").textContent).toBe("/settings/ai#ai-connections");
    expect(document.activeElement?.textContent).toBe("section ai-connections");
  });

  it("the link to the provider setup, chosen again where the address already names it, takes the keyboard back to that part of the settings", () => {
    // The settings take a person to their own part when the address comes to name it. Choosing the link a second
    // time changes no address, so it is this page that has to hear it.
    open(["/settings/ai#ai-endpoint"], "admin");
    const part = screen.getByRole("heading", { name: "part ai-endpoint" });
    screen.getByText("section ai-activity").focus();
    expect(document.activeElement).not.toBe(part);
    fireEvent.click(screen.getByRole("link", { name: "to the provider setup" }));
    expect(screen.getByRole("status").textContent).toBe("/settings/ai#ai-endpoint");
    expect(document.activeElement).toBe(part);
  });

  it("AI Activity is told where the provider setup is: on this page, off, or not known, and never off for a switch that was not read", () => {
    open(["/settings/ai"], "admin");
    expect(screen.getByText("section ai-activity").dataset.setup).toBe("here ai-endpoint");
    cleanup();
    open(["/settings/ai"], "admin", false);
    expect(screen.getByText("section ai-activity").dataset.setup).toBe("off");
    for (const read of ["loading", "failed"] as const) {
      act(() => useFeatureFlagStore.setState({ read, enabled: new Set() }));
      expect(screen.getByText("section ai-activity").dataset.setup).toBe("unknown");
    }
  });

  it("each section keeps its own permission, and an account that may see one section finds that one", () => {
    // The settings and the activity need SYSTEM_READ. The connections need TOKEN_CREATE.
    open(["/settings/ai"], [P.SYSTEM_READ]);
    expect(drawn()).toEqual(["page /settings/ai", "section ai-activity"]);
    cleanup();
    // Alone on the page, the connections are drawn as the page they were, and still carry the id an address names.
    open(["/settings/ai"], [P.TOKEN_CREATE]);
    expect(drawn()).toEqual(["alone connections"]);
    expect(screen.getByText("alone connections").id).toBe("ai-connections");
    expect(screen.queryByRole("heading", { name: en.flagGate.areas.ai_features.offTitle })).toBeNull();
    cleanup();
    // Neither: refused. Every other permission together changes nothing.
    open(["/settings/ai"], Object.values(P).filter(one => one !== P.SYSTEM_READ && one !== P.TOKEN_CREATE));
    expect(drawn()).toEqual([]);
    expect(screen.getByRole("heading", { name: en.auth.noAccessTitle })).toBeTruthy();
  });

  it("an account that follows an address to a section it may not see is told so there, under the sections it was shown", () => {
    // The connections' old address, for an account that may read the settings and the activity only.
    open(["/settings/ai-connections"], [P.SYSTEM_READ]);
    expect(screen.getByRole("status").textContent).toBe("/settings/ai#ai-connections");
    expect(drawn()).toEqual(["page /settings/ai", "section ai-activity"]);
    const refused = screen.getByRole("heading", { name: en.nav.aiConnections });
    expect([refused.id, document.activeElement]).toEqual(["ai-connections", refused]);
    expect(screen.getByText(en.ai.sectionNoAccess(en.nav.aiConnections))).toBeTruthy();
    expect(screen.getByText(en.auth.noAccessDescription)).toBeTruthy();
    expect(screen.getByText("section ai-activity").compareDocumentPosition(refused) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    cleanup();
    // The activity's old address, for an account that may open the connections only.
    open(["/settings/ai/activity?start=2026-12-01"], [P.TOKEN_CREATE]);
    expect(screen.getByRole("status").textContent).toBe("/settings/ai?start=2026-12-01#ai-activity");
    expect(drawn()).toEqual(["alone connections"]);
    const other = screen.getByRole("heading", { name: en.nav.aiActivity });
    expect([other.id, document.activeElement]).toEqual(["ai-activity", other]);
    expect(screen.getByText(en.ai.sectionNoAccess(en.nav.aiActivity))).toBeTruthy();
    cleanup();
    // Nothing is said of a section nobody asked for.
    open(["/settings/ai"], [P.SYSTEM_READ]);
    expect(screen.queryByText(en.ai.sectionNoAccess(en.nav.aiConnections))).toBeNull();
    cleanup();
    // And in German.
    localStorage.setItem("locale", "de");
    open(["/settings/ai-connections"], [P.SYSTEM_READ]);
    expect(screen.getByText(de.ai.sectionNoAccess(de.nav.aiConnections))).toBeTruthy();
  });

  it("with the switch off, the settings' place says so and points an administrator at Feature Flags; the history and the connections stay", () => {
    open(["/settings/ai"], "admin", false);
    expect(drawn()).toEqual(["section ai-activity", "section ai-connections"]);
    expect(screen.getByRole("heading", { name: en.flagGate.areas.ai_features.offTitle })).toBeTruthy();
    expect(screen.getByRole("link", { name: en.flagGate.featureFlagsLink }).getAttribute("href")).toBe("/settings/feature-flags");
    // The entry is still listed and still marks the page: AI Activity is read here with inference off.
    expect(screen.getByRole("link", { name: en.nav.ai }).getAttribute("aria-current")).toBe("page");
  });

  it("with the switch off and no right to flip it, names who can and offers no link", () => {
    open(["/settings/ai"], "analyst", false);
    expect(screen.getByRole("heading", { name: en.flagGate.areas.ai_features.offTitle })).toBeTruthy();
    expect(screen.queryByRole("link", { name: en.flagGate.featureFlagsLink })).toBeNull();
    expect(drawn()).toEqual(["section ai-activity", "section ai-connections"]);
  });

  it("the switch decides nothing for an account that holds only the connections' permission", () => {
    for (const ai of [true, false]) {
      open(["/settings/ai"], [P.TOKEN_CREATE], ai);
      expect(drawn()).toEqual(["alone connections"]);
      cleanup();
    }
  });

  it("refuses a viewer on permission whichever way the switch is", () => {
    for (const ai of [true, false]) {
      open(["/settings/ai"], "viewer", ai);
      expect(screen.getByRole("heading", { name: en.auth.noAccessTitle })).toBeTruthy();
      expect(drawn()).toEqual([]);
      cleanup();
    }
  });

  it("draws neither the settings nor a refusal until the switches have been read, and the sections that follow no switch are there", () => {
    open(["/settings/ai"], "admin");
    act(() => useFeatureFlagStore.setState({ read: "loading" }));
    expect(drawn()).toEqual(["section ai-activity", "section ai-connections"]);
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
  fireEvent.click(screen.getByRole("link", { name: en.nav.dataSharing }));
  expect(here()).toEqual(["/settings/data-sharing", "/settings/data-sharing", en.navGroups.sharing]);
  fireEvent.click(screen.getByRole("button", { name: "back" }));
  expect(here()).toEqual(["/settings/accounts", "/settings/accounts", en.navGroups.access]);
  // At each step the list brought the page's own entry into view: the entry, never its
  // section's link, which is also current on Connections.
  expect(broughtIntoView).toEqual([en.nav.ai, en.nav.connections, en.nav.ai, en.nav.accounts, en.nav.dataSharing, en.nav.accounts]);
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
  fireEvent.click(drawer.getByRole("link", { name: words.nav.dataSharing }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("status").textContent).toBe("/settings/data-sharing");
});
