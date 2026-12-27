// @vitest-environment jsdom
/** Where a signed-out person is sent back to after signing in (#1396): the whole address they asked for. A
 *  section of a Settings page is opened by the address's `#` alone, so the return has to carry it. */
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoginPage } from "@/features/auth/LoginPage";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { useAuthStore } from "@/features/auth/store";
import type { AuthUser } from "@/features/auth/types";

vi.mock("@/i18n/LocaleContext", async () => {
  const { en } = await import("@/i18n/en");
  return { useLocale: () => ({ t: en, locale: "en" }) };
});

const USER = { id: "a1", email: "ada@example.com", displayName: "Ada", roles: ["admin"], permissions: [], isBreakGlass: false, tenant: null, tenants: [], mfaEnrolmentRequired: false } satisfies AuthUser;
/** The addresses #1396 made: a section of AI with AI Activity's filters, and the section of Data Sharing
 *  that is drawn for some readers only because the address names it. */
const SECTIONS = [
  "/settings/ai?start=2026-12-01&end=2026-12-07&purpose=changes#ai-activity",
  "/settings/ai#ai-connections",
  "/settings/data-sharing#intelligence-access"
];

function Address() {
  const { pathname, search, hash } = useLocation();
  return <output aria-label="Address">{pathname + search + hash}</output>;
}
function AskedFor() {
  const { state } = useLocation();
  return <output aria-label="Asked for">{(state as { from?: string } | null)?.from ?? "nothing"}</output>;
}

afterEach(() => {
  cleanup();
  useAuthStore.setState({ status: "unknown", user: null });
});

describe("signing in on the way to a section", () => {
  it.each([...SECTIONS, "/devices?managed=true", "/"])("the sign-in page is handed %s whole", (asked) => {
    useAuthStore.setState({ status: "unauthenticated", user: null });
    render(
      <MemoryRouter initialEntries={[asked]}>
        <Routes>
          <Route path="/login" element={<AskedFor />} />
          <Route element={<RequireAuth />}>
            <Route path="*" element={<p>the page</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );
    expect(screen.queryByText("the page")).toBeNull();
    expect(screen.getByRole("status", { name: "Asked for" }).textContent).toBe(asked);
  });

  it.each(SECTIONS)("and the sign-in page returns a signed-in person to %s whole", (asked) => {
    useAuthStore.setState({ status: "authenticated", user: USER });
    render(
      <MemoryRouter initialEntries={[{ pathname: "/login", state: { from: asked } }]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="*" element={<Address />} />
        </Routes>
      </MemoryRouter>
    );
    expect(screen.getByRole("status", { name: "Address" }).textContent).toBe(asked);
  });
});
