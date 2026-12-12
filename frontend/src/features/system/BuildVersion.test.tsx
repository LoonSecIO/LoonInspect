// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MobileNav } from "@/components/layout/MobileNav";
import { Sidebar } from "@/components/layout/Sidebar";
import type { UpdateStatusResponse, VersionResponse } from "@/features/system/api";
import { BuildVersion } from "@/features/system/BuildVersion";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";

const page = vi.hoisted(() => ({ t: null as unknown, canSeeUpdates: true, sidebarMode: "expanded" }));
vi.mock("@/i18n/LocaleContext", () => ({ useLocale: () => ({ t: page.t }) }));
const api = vi.hoisted(() => ({ getVersion: vi.fn(), getUpdateStatus: vi.fn() }));
vi.mock("@/features/system/api", () => api);
vi.mock("@/features/auth/store", async (actual) => ({ ...(await actual<object>()), useHasPermission: () => page.canSeeUpdates }));
vi.mock("@/hooks/SidebarModeContext", () => ({ useSidebarMode: () => ({ sidebarMode: page.sidebarMode }) }));
vi.mock("@/components/layout/useNavigation", async () => {
  const { LayoutDashboard } = await import("lucide-react");
  return { useNavigation: () => [{ labelKey: "overview", to: "/", icon: LayoutDashboard }] };
});

/** The window as LoonInspect.app's shell leaves it (#1088): `can` undefined is a browser's, which gets no value. */
function shellSays(can: boolean | undefined) {
  const postMessage = vi.fn();
  if (can !== undefined) Object.defineProperty(window, "looninspectCanUpdate", { value: can, configurable: true });
  Object.defineProperty(window, "webkit", { value: { messageHandlers: { looninspectUpdate: { postMessage } } }, configurable: true });
  return postMessage;
}

beforeEach(() => Object.assign(page, { t: en, canSeeUpdates: true, sidebarMode: "expanded" }));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  for (const name of ["looninspectCanUpdate", "webkit"]) Reflect.deleteProperty(window, name);
});

it("shows the Mac release after login and retains app/build diagnostics when collapsed", async () => {
  api.getVersion.mockResolvedValue({ version: "2026.11.21+1234567", kind: "mac-app", appVersion: "1.2.0", appBuild: "42" });
  let view: ReturnType<typeof render>;
  await act(async () => { view = render(<BuildVersion />); });
  expect(screen.getByText("LoonInspect.app 1.2.0").title).toContain("App build: 42");
  view!.rerender(<BuildVersion collapsed />);
  expect(screen.getByTitle(/App version: 1.2.0/).textContent).toContain("Backend build: 2026.11.21+1234567");
});

it("does not show guessed metadata after a failed read", async () => {
  api.getVersion.mockRejectedValue(new Error("offline"));
  await act(async () => { render(<BuildVersion />); });
  expect(document.body.textContent).toBe("");
});

// The update icon beside the version (#1088): in the app's own window where its updater started, while the update
// status says a newer release exists. The API is stubbed; nothing is fetched.
const MAC: VersionResponse = { version: "2026.12.10+0123abc", kind: "mac-app", appVersion: "1.6.0", appBuild: "10600.72.1" };
const NEWER = { updateAvailable: true, latestTag: "v1.6.1", releaseUrl: null, reason: null, kind: "mac-app" } as UpdateStatusResponse;

async function footer(can: boolean | undefined, over: Partial<UpdateStatusResponse> = {}, ui: ReactElement = <BuildVersion />,
                      version: VersionResponse = MAC) {
  const postMessage = shellSays(can);
  api.getVersion.mockResolvedValue(version);
  api.getUpdateStatus.mockResolvedValue({ ...NEWER, ...over });
  await act(async () => { render(ui, { wrapper: MemoryRouter }); });
  return postMessage;
}
const icon = () => screen.queryByRole("button", { name: /Check for Updates…|Nach Updates suchen …/ });

describe("the update icon beside the version", () => {
  it("with a newer release, in a window that can update: a button named, and titled, with the release", async () => {
    const postMessage = await footer(true);
    const named = "LoonInspect v1.6.1 is available: Check for Updates…";

    expect(icon()?.getAttribute("aria-label")).toBe(named);
    expect(icon()?.title).toBe(named);
    expect(screen.getByText("LoonInspect.app 1.6.0").parentElement?.contains(icon())).toBe(true); // beside the version
    fireEvent.click(icon()!);
    expect(postMessage.mock.calls).toEqual([[null]]); // one message, carrying nothing
  });

  it("is a button in the tab order, so Tab reaches it and Return or Space press it as a browser presses any button", async () => {
    await footer(true);
    const button = icon()!;

    expect([button.tagName, button.getAttribute("type"), button.tabIndex, button.hasAttribute("disabled")]).toEqual(["BUTTON", "button", 0, false]);
    act(() => button.focus());
    expect(document.activeElement).toBe(button);
  });

  it("names a newer release with no tag without inventing one", async () => {
    await footer(true, { latestTag: null });
    expect(icon()?.getAttribute("aria-label")).toBe("A newer release of LoonInspect is available: Check for Updates…");
  });

  it.each([
    ["the installed version is current", true, { updateAvailable: false }],
    ["the check cannot say", true, { updateAvailable: null, reason: "disabled" }],
    ["this build cannot update itself", false, {}],
    ["this is not the app's window", undefined, {}]
  ] as const)("is not there when %s", async (_, can, over) => {
    await footer(can, over);
    expect(icon()).toBeNull();
    expect(screen.getByText("LoonInspect.app 1.6.0")).toBeTruthy();
  });

  it("asks nothing about updates outside a window that can update, for a container, or for a reader without SYSTEM_READ", async () => {
    await footer(false);
    cleanup();
    await footer(undefined);
    cleanup();
    await footer(true, {}, <BuildVersion />, { version: "2026.12.10+0123abc", kind: "container" });
    cleanup();
    page.canSeeUpdates = false;
    await footer(true);

    expect(api.getUpdateStatus).not.toHaveBeenCalled();
    expect(icon()).toBeNull();
  });

  it("keeps its place in the collapsed sidebar, beside the version's icon and outside the links that scroll", async () => {
    page.sidebarMode = "collapsed";
    const postMessage = await footer(true, {}, <Sidebar />);

    expect(screen.getByTitle(/App version: 1.6.0/).parentElement?.contains(icon())).toBe(true);
    expect(icon()!.closest(".overflow-y-auto")).toBeNull();
    fireEvent.click(icon()!);
    expect(postMessage.mock.calls).toEqual([[null]]);
  });

  it("keeps its place in the drawer", async () => {
    vi.stubGlobal("matchMedia", () => ({ addEventListener() {}, removeEventListener() {} }));
    vi.stubGlobal("scrollTo", () => {});
    await footer(true, {}, <MobileNav />);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: en.common.openMenu })); });

    expect(screen.getByRole("dialog").contains(icon())).toBe(true);
  });

  it("is named in German on a German page", async () => {
    page.t = de;
    await footer(true);
    expect(icon()?.getAttribute("aria-label")).toBe("LoonInspect v1.6.1 ist verfügbar: Nach Updates suchen …");
  });
});
