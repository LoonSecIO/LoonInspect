// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { visibleNavigation } from "@/components/layout/navigation";
import { apiRequest } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { useIntelligenceStore } from "@/features/system/intelligenceStore";
import { useCorpusStore } from "@/features/vulnerabilities/corpusStore";
import { en } from "@/i18n/en";
import { AppProviders } from "@/providers/AppProviders";
import { AppRoutes } from "@/routes";

/**
 * Two people using one browser tab in turn, with no page load between them: what the sidebar read
 * for the first is gone when the second is drawn theirs. The real routes, sign-in page, layout,
 * stores and API client over a stand-in `fetch`. Replaced: the two pages they land on, and the
 * layout's version line and two update notices, which make requests of their own.
 *
 * The second person here often makes fewer of the sidebar's three reads than the first, which is
 * why their own answers cannot be what clears the first person's.
 */
vi.mock("@/features/overview/OverviewPage", () => ({ OverviewPage: () => <p>overview</p> }));
vi.mock("@/features/accounts/MyAccountPage", () => ({ MyAccountPage: () => <p>my account</p> }));
vi.mock("@/features/system/BuildVersion", () => ({ BuildVersion: () => null }));
vi.mock("@/features/system/UpdateBanner", () => ({ UpdateBanner: () => null }));
vi.mock("@/features/system/UpdateCheckNotice", () => ({ UpdateCheckNotice: () => null }));

const P = PERMISSIONS;
const VIEWER: string[] = [P.DEVICE_READ, P.APP_READ, P.VULN_READ];
const ANALYST: string[] = [...VIEWER, P.CONNECTION_READ, P.AUDIT_READ, P.TOKEN_CREATE, P.DESTINATION_READ, P.SYSTEM_READ];
const ADMIN: string[] = Object.values(P);
/** Everyone who signs in here, by the start of their address. `held` is one the two-step policy
 *  holds until they enrol (#653): the server refuses their every read. */
const PEOPLE: Record<string, { permissions: string[]; held?: boolean }> = {
  admin: { permissions: ADMIN },
  analyst: { permissions: ANALYST },
  viewer: { permissions: VIEWER },
  "held-admin": { permissions: ADMIN, held: true },
  "held-analyst": { permissions: ANALYST, held: true },
  "held-viewer": { permissions: VIEWER, held: true }
};
const isHeld = (id: string) => holdBegan || PEOPLE[id].held === true;
const organization = { id: "org", slug: "org", name: "Synthetic" };
const account = (id: string) => ({
  id, email: `${id}@example.com`, displayName: id, roles: [], permissions: PEOPLE[id].permissions, isBreakGlass: false,
  tenant: organization, tenants: [{ ...organization, roles: [], current: true }], mfaEnrolmentRequired: isHeld(id)
});

const READS = ["/feature-flags", "/vulnerabilities/status", "/system/intelligence"];
const FLAGS = ["agent", "ai_features"];
/** Who the session cookie names, whether the policy has come to hold them since they signed in,
 *  every GET since the last person left, and what the sidebar's reads wait for before they answer. */
let session: string | null;
let holdBegan: boolean;
let asked: string[];
let gate: Promise<void> | undefined;
const reads = () => READS.filter((path) => asked.includes(path));

const answer = (status: number, body: unknown) => new Response(body === null ? null : JSON.stringify(body), { status });
/** One organization's server: Ask and Settings › AI on, a corpus answering, and one case that only
 *  an administrator is told can be withdrawn. */
async function server(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const path = String(input).replace(/^\/api/, "");
  if ((init?.method ?? "GET") === "GET") asked.push(path);
  if (path === "/auth/status") return answer(200, { setupRequired: false, authenticated: session !== null, version: null });
  if (path === "/auth/login") {
    session = String(JSON.parse(String(init?.body)).email).split("@")[0];
    return answer(200, account(session));
  }
  if (path === "/auth/logout") { session = null; return answer(204, null); }
  const who = session;
  if (who === null) return answer(401, { detail: "Not authenticated" });
  if (path === "/auth/me") return answer(200, account(who));
  if (isHeld(who)) return answer(403, { detail: "Set up two-step sign-in" });
  if (READS.includes(path)) await gate;
  if (path === "/feature-flags") return answer(200, FLAGS.map((key) => ({ key, label: key, description: key, enabled: true })));
  if (path === "/vulnerabilities/status") return answer(200, { corpusAsOf: "2026-09-17" });
  if (path === "/system/intelligence" && PEOPLE[who].permissions.includes(P.SYSTEM_READ)) {
    return answer(200, { enabled: false, submissions: false, receipts: false, casesToWithdraw: who === "admin" });
  }
  return answer(path === "/system/intelligence" ? 403 : 404, { detail: "Refused" });
}

function Address() {
  return <output data-testid="address">{useLocation().pathname}</output>;
}
const address = () => screen.getByTestId("address").textContent;
const drawn = () => [...document.querySelectorAll("aside.app-sidebar a")].map((link) => link.textContent);
/** The sidebar one person is drawn for these answers, by the tree's own rules. */
const listed = (id: string, flags: string[], answering: string[]) =>
  visibleNavigation(PEOPLE[id].permissions, new Set(flags), new Set(answering))
    .flatMap((item) => [item, ...(item.children ?? [])]).map((item) => en.nav[item.labelKey]);

async function signIn(id: string) {
  fireEvent.change(await screen.findByLabelText(en.auth.email), { target: { value: `${id}@example.com` } });
  fireEvent.change(screen.getByLabelText(en.auth.password), { target: { value: "synthetic" } });
  fireEvent.click(screen.getByRole("button", { name: en.auth.signIn }));
  await screen.findByRole("button", { name: en.auth.signOut });
}
async function signOut() {
  fireEvent.click(screen.getByRole("button", { name: en.auth.signOut }));
  await waitFor(() => expect(address()).toBe("/login"));
}
async function sessionEnds() {
  session = null;
  await act(() => apiRequest("/devices").catch(() => undefined));
  await waitFor(() => expect(address()).toBe("/login"));
}
const openTheTab = (at = "/") => render(<MemoryRouter initialEntries={[at]}><AppProviders><AppRoutes /><Address /></AppProviders></MemoryRouter>);
async function administratorOpensTheTab(at?: string) {
  openTheTab(at);
  await signIn("admin");
  await waitFor(() => expect(drawn()).toEqual(listed("admin", FLAGS, ["corpus", "intelligenceAccess"])));
}

beforeEach(() => {
  session = null;
  holdBegan = false;
  asked = [];
  gate = undefined;
  localStorage.setItem("theme", "light");
  vi.stubGlobal("fetch", vi.fn(server));
  useAuthStore.setState({ status: "unknown", user: null });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  useAuthStore.setState({ status: "unknown", user: null });
  useFeatureFlagStore.setState({ read: "loading", enabled: new Set() });
  useCorpusStore.setState({ read: "loading", corpusAsOf: null, answering: new Set() });
  useIntelligenceStore.setState({ enabled: false, submissions: false, receipts: false, answering: new Set() });
});

describe.each([["Sign out", signOut], ["a session that ended with a 401", sessionEnds]] as const)("after %s", (_, leave) => {
  it.each(["held-admin", "held-analyst", "held-viewer"])("%s makes none of the reads and is drawn no gated entry", async (id) => {
    await administratorOpensTheTab();
    await leave();
    asked = [];
    await signIn(id);
    await waitFor(() => expect(address()).toBe("/settings/my-account"));
    expect(reads()).toEqual([]);
    expect(drawn()).toEqual(listed(id, [], []));
  });

  it("a viewer, who never asks about intelligence access, holds no answer about it", async () => {
    await administratorOpensTheTab();
    await leave();
    asked = [];
    await signIn("viewer");
    await waitFor(() => expect(drawn()).toEqual(listed("viewer", FLAGS, ["corpus"])));
    expect(reads()).toEqual(["/feature-flags", "/vulnerabilities/status"]);
    expect(useIntelligenceStore.getState()).toMatchObject({ enabled: false, receipts: false, answering: new Set() });
  });

  it("the same person signing back in is drawn everything again", async () => {
    await administratorOpensTheTab();
    await leave();
    asked = [];
    await signIn("admin");
    await waitFor(() => expect(drawn()).toEqual(listed("admin", FLAGS, ["corpus", "intelligenceAccess"])));
    expect(reads()).toEqual(READS);
  });
});

it("the last person's answers that arrive after they left are drawn for nobody", async () => {
  let release!: () => void;
  gate = new Promise((resolve) => { release = resolve; });
  openTheTab();
  await signIn("admin");
  // The sign-out button can render before the sidebar starts its reads. Keep their replies held.
  await waitFor(() => expect(reads()).toEqual(READS));
  await signOut();
  await signIn("held-admin");
  await waitFor(() => expect(address()).toBe("/settings/my-account"));
  await act(async () => {
    release();
    await new Promise((resolve) => setTimeout(resolve));
  });
  expect(drawn()).toEqual(listed("held-admin", [], []));
});

it("another account answering under the mounted layout reads for itself", async () => {
  await administratorOpensTheTab();
  asked = [];
  session = "analyst";
  await act(() => useAuthStore.getState().refreshUser());
  await waitFor(() => expect(drawn()).toEqual(listed("analyst", FLAGS, ["corpus"])));
  expect(reads()).toEqual(READS);

  // The same account asked about again is not a change of account, and reads nothing twice.
  asked = [];
  await act(() => useAuthStore.getState().refreshUser());
  expect(reads()).toEqual([]);
  expect(drawn()).toEqual(listed("analyst", FLAGS, ["corpus"]));
});

it("a hold that starts on My Account takes the gated entries away, and they return when it ends", async () => {
  // Already on the page a held account is sent to, so no redirect mounts the layout again.
  await administratorOpensTheTab("/settings/my-account");
  asked = [];
  holdBegan = true;
  await act(() => useAuthStore.getState().refreshUser());
  expect(drawn()).toEqual(listed("admin", [], []));
  expect(reads()).toEqual([]);

  holdBegan = false;
  await act(() => useAuthStore.getState().refreshUser());
  await waitFor(() => expect(drawn()).toEqual(listed("admin", FLAGS, ["corpus", "intelligenceAccess"])));
  expect(reads()).toEqual(READS);
});
