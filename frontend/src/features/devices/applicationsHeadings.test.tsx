// @vitest-environment jsdom
/** One `h1` on a page (#1163): each page inside the layout its route draws it in, in both languages. The layout names the
 *  section, so the page's own heading comes a level under it. The API reads are stubbed by address. */
import { cleanup, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { FleetCatalogHome } from "@/features/fleetCatalog/FleetCatalogHome";
import { JamfPatchDetailPage } from "@/features/jamfPatch/JamfPatchDetailPage";
import { JamfPatchPage } from "@/features/jamfPatch/JamfPatchPage";
import type { JamfPatchTitleDetail } from "@/features/jamfPatch/types";
import { GroupsPage } from "@/features/smartGroups/GroupsPage";
import { SmartGroupCostPage } from "@/features/smartGroups/SmartGroupCostPage";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { ApplicationsPage } from "./ApplicationsPage";

const locale = vi.hoisted(() => ({ current: "en" as "en" | "de" }));
vi.mock("@/i18n/LocaleContext", async () => ({ useLocale: () => ({ locale: locale.current, t: locale.current === "de" ? de : en }) }));
vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useAuthStore: () => ({ id: "operator", tenant: { id: "org" } }), useHasPermission: () => false }));
vi.mock("@/features/settings/flagStore", () => ({ useFlagGate: () => "off" }));

const title: JamfPatchTitleDetail = { id: "0AB", name: "Example App", publisher: "Example", appName: "Example App.app", appNameSource: "jamf",
  bundleId: "com.example.app", currentVersion: "2.0", lastModified: "2026-10-11T12:00:00Z", syncedAt: "2026-11-25T12:00:00Z", deviceCount: 3,
  devicesOnLatest: 1, devicesBehind: 2, devicesOutOfPolicy: null, policySource: null, patches: [{ version: "2.0", releaseDate: "2026-10-11T12:00:00Z" }],
  requirements: [], extensionAttributes: null, versionDeviceCounts: { "2.0": 1 }, versionVulns: {}, corpusAsOf: null, policy: null };
const unanswered: string[] = [];
const answers: [path: string, answer: unknown][] = [
  ["/jamf-patch/titles?", { items: [title], total: 1, severityAnswering: null }],
  ["/jamf-patch/titles/0AB", title],
  ["/settings/patching-policy", { statement: "Patch", updatedBy: null, updatedAt: null, rules: { default: null, overrides: [], updatedBy: null, updatedAt: null } }],
  ["/smart-groups/cost", { items: [], total: 0, ranking: "", advisory: "" }],
  ["/fleet-catalog/migration", { enabled: true, asOf: "2026-11-20T00:00:00Z", fleetCatalogReady: true, fleetCatalogReadiness: "complete", jamfCatalogReady: true,
    scope: { eligibleMacs: 0, selectedMacs: 0, unknownContactMacs: 0, unknownInventoryMacs: 0 }, installedEvidence: {}, appAssessments: {}, fleetDeviceCounts: {}, items: [] }],
  ["/application-patch-plans/scope-options", { devices: 0, connections: [], groups: [], attributes: [] }],
  ["/mdm/connections", []],
  ["/feature-flags", []],
  // No AI answers: the filter's sentence box and the briefing say nothing.
  ["/application-patch-plans/ai-status", { available: false, providers: [] }],
  ["/fleet-catalog/briefing", { available: false, reason: "flag_off", providers: [] }]
];

beforeEach(() => {
  vi.mocked(apiRequest).mockImplementation(async path => {
    const answer = answers.find(([start]) => path.startsWith(start));
    if (answer) return answer[1];
    unanswered.push(path);
    throw new Error(`no stub answers ${path}`);
  });
});
afterEach(() => { cleanup(); unanswered.length = 0; });

type Words = typeof en;
const pages: { name: string; address: string; layout: ReactElement; at: string; under: string; page: ReactElement; section: (t: Words) => string; own: (t: Words) => string }[] = [
  { name: "the Jamf Patch tab", address: "jamf-patch", layout: <ApplicationsPage />, at: "/devices/applications", under: "jamf-patch",
    page: <JamfPatchPage />, section: t => t.applications.title, own: t => t.jamfPatch.title },
  { name: "a Jamf Patch title", address: "jamf-patch/0AB", layout: <ApplicationsPage />, at: "/devices/applications", under: "jamf-patch/:titleId",
    page: <JamfPatchDetailPage />, section: t => t.applications.title, own: () => title.name },
  { name: "the Fleet catalog tab", address: "fleet-catalog", layout: <ApplicationsPage />, at: "/devices/applications", under: "fleet-catalog",
    page: <FleetCatalogHome />, section: t => t.applications.title, own: t => t.fleetCatalog.title },
  { name: "the group cost tab", address: "cost", layout: <GroupsPage />, at: "/devices/groups", under: "cost",
    page: <SmartGroupCostPage />, section: t => t.nav.groups, own: t => t.smartGroupCost.title }
];

it.each(pages.flatMap(page => (["en", "de"] as const).map(language => [page.name, language, page] as const)))(
  "draws one h1 on %s in %s, the section's, with the page's own heading under it", async (_name, language, { address, layout, at, under, page, section, own }) => {
    locale.current = language;
    const t = language === "de" ? de as Words : en;
    render(<MemoryRouter initialEntries={[`${at}/${address}`]}><Routes>
      <Route path={at} element={layout}><Route path={under} element={page} /></Route>
    </Routes></MemoryRouter>);
    await screen.findByRole("heading", { name: own(t) });
    const headings = screen.getAllByRole("heading").map(heading => ({ level: Number(heading.tagName[1]), text: heading.textContent }));
    expect(headings.filter(heading => heading.level === 1)).toEqual([{ level: 1, text: section(t) }]);
    expect(headings[1]).toEqual({ level: 2, text: own(t) });
    // From one heading to the next, never more than one level down.
    expect(headings.filter((heading, i) => i > 0 && heading.level > headings[i - 1].level + 1)).toEqual([]);
    expect(unanswered).toEqual([]);
  });
