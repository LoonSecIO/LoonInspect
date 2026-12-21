// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { listCatalog } from "@/features/catalog/api";
import { listApplications } from "@/features/devices/applicationsApi";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { findingsCopy } from "./findingsCopy";
import type { VulnPromptFilters } from "./prompt";
import { VulnerabilitiesPage } from "./VulnerabilitiesPage";

/** An answer applied from the AI lever was counted in builds (`GET /api/catalog`), so the list it
 *  opens is the build list, whatever the grouping was. The lever has its own tests; here it is the
 *  one move it makes on the page. */

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/catalog/api", () => ({ listCatalog: vi.fn() }));
vi.mock("@/features/devices/applicationsApi", () => ({ listApplications: vi.fn() }));
vi.mock("@/features/vulnerabilities/SearchBox", () => ({
  SearchBox: ({ onApply }: { onApply: (filters: VulnPromptFilters) => void }) => (
    <button type="button" onClick={() => onApply({ q: null, vuln: "kev", band: null, order: "exposure" })}>answer</button>)
}));
afterEach(() => { cleanup(); useAuthStore.setState({ user: null }); vi.resetAllMocks(); });

const short = findingsCopy.en;
const copy = en.vulnerabilities;
const PAGE = "/posture/vulnerabilities/findings";
function Address() { return <output data-testid="address">{useLocation().search}</output>; }
const address = () => new URLSearchParams(screen.getByTestId("address").textContent ?? "");
const asked = () => vi.mocked(listApplications).mock.calls.map(([query]) => query ?? {});

it("opens the build list for an applied answer, and By app is still one press away", async () => {
  useAuthStore.setState({ user: { id: "u", displayName: "A", email: "a@example.test", permissions: [], roles: [],
    tenant: null, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false } });
  vi.mocked(listCatalog).mockImplementation(async (query = {}) => ({ items: [], total: 0, page: 1, pageSize: query.pageSize ?? 10,
    corpusAsOf: "2026-12-01", corpusRelease: null, vulnJudged: true, summary: { entries: 301, installed: 301, matched: 0, unmatched: 301 } }));
  vi.mocked(listApplications).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 10, corpusAsOf: "2026-12-01", corpusRelease: null });
  vi.mocked(apiRequest).mockResolvedValue({ items: [] });
  render(<LocaleProvider><MemoryRouter initialEntries={[PAGE]}><Routes>
    <Route path={PAGE} element={<><VulnerabilitiesPage /><Address /></>} />
  </Routes></MemoryRouter></LocaleProvider>);

  expect(await screen.findByText(short.appsNone)).toBeTruthy();
  vi.mocked(listApplications).mockClear();
  fireEvent.click(screen.getByRole("button", { name: "answer" }));
  await waitFor(() => expect(address().get("vuln")).toBe("kev"));
  expect(address().get("group")).toBe("build");
  expect(await screen.findByText(copy.mostExposedHint)).toBeTruthy();
  expect(screen.queryByText(short.appsHint)).toBeNull();
  expect(screen.getByRole("button", { name: short.groupBuild, pressed: true })).toBeTruthy();
  expect(asked()).toEqual([]);

  fireEvent.click(screen.getByRole("button", { name: short.groupApp }));
  expect(await screen.findByText(short.appsNoRows)).toBeTruthy();
  expect(asked()).toEqual([{ q: undefined, deviceScope: undefined, severities: [], hasKev: true, hasFindings: false, order: "exposure", page: 1, pageSize: 10 }]);
});
