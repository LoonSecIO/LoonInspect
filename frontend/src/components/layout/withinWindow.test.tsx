// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LayoutDashboard } from "lucide-react";
import { MobileNav } from "./MobileNav";
import { Sidebar } from "./Sidebar";
import { useChromeHeight } from "./useChromeHeight";

// INSPECT-1080. jsdom lays nothing out, so these hold the structure and the measurement;
// whether the footer is in view is checked by hand in a browser and in the Mac app.
vi.mock("@/hooks/SidebarModeContext", () => ({ useSidebarMode: () => ({ sidebarMode: "expanded" }) }));
vi.mock("@/components/layout/useNavigation", () => ({
  useNavigation: () => [{ labelKey: "overview", to: "/", icon: LayoutDashboard }]
}));
vi.mock("@/features/system/BuildVersion", () => ({ BuildVersion: () => <p>build 1.0</p> }));
vi.mock("@/i18n/LocaleContext", () => ({
  useLocale: () => ({
    t: { nav: { overview: "Overview" }, common: { openMenu: "Open menu", closeMenu: "Close menu", menu: "Menu" } }
  })
}));

const published = () => document.documentElement.style.getPropertyValue("--app-chrome-h");

let height = 72;
function Stack() {
  return <div ref={useChromeHeight()}>stack</div>;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.documentElement.style.removeProperty("--app-chrome-h");
  height = 72;
});

const measureAs = () =>
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(() => height);

it("publishes the pinned stack's height, follows it, and stops observing when it goes", () => {
  measureAs();
  let changed = () => {};
  const disconnect = vi.fn();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        changed = callback;
      }
      observe() {}
      disconnect = disconnect;
    }
  );

  const view = render(<Stack />);
  expect(published()).toBe("72px");
  height = 113;
  changed();
  expect(published()).toBe("113px");

  view.unmount();
  expect(disconnect).toHaveBeenCalled();
});

it("still publishes the first measurement where there is no ResizeObserver", () => {
  measureAs();
  vi.stubGlobal("ResizeObserver", undefined);
  render(<Stack />);
  expect(published()).toBe("72px");
});

const scrollerOf = (link: HTMLElement) => link.closest(".overflow-y-auto");

it("keeps the sidebar's footer outside the region that scrolls", () => {
  render(<Sidebar />, { wrapper: MemoryRouter });
  const scroller = scrollerOf(screen.getByRole("link", { name: "Overview" }));
  expect(scroller).not.toBeNull();
  expect(scroller!.contains(screen.getByText("build 1.0"))).toBe(false);
});

it("keeps the drawer's footer outside the region that scrolls", () => {
  vi.stubGlobal("matchMedia", () => ({ addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("scrollTo", () => {});
  render(<MobileNav />, { wrapper: MemoryRouter });
  fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
  const scroller = scrollerOf(screen.getByRole("link", { name: "Overview" }));
  expect(scroller).not.toBeNull();
  expect(scroller!.contains(screen.getByText("build 1.0"))).toBe(false);
});
