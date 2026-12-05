import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { Menu, X } from "lucide-react";
import { NavTree } from "@/components/layout/NavTree";
import { useNavigation } from "@/components/layout/useNavigation";
import { BuildVersion } from "@/features/system/BuildVersion";
import { useModal } from "@/hooks/useModal";
import { useLocale } from "@/i18n/LocaleContext";

/** Tailwind's `md`, the breakpoint the sidebar returns at (`md:flex` in Sidebar.tsx).
 *  Mirrored here so the drawer closes itself when the viewport crosses it — a phone
 *  rotated, a window widened — rather than lingering open, with the page's scroll
 *  locked, behind a sidebar that has just come back. */
const SIDEBAR_RETURNS = "(min-width: 48rem)";

const buttonClasses =
  "flex h-9 w-9 items-center justify-center rounded-md border border-input bg-background text-foreground hover:bg-accent";

/**
 * The navigation below `md` (#141): a menu button in the navbar and the same tree the
 * sidebar draws, in a drawer. Reachability only — the pages themselves have had no
 * pass for a narrow viewport, and that is a separate issue by design.
 *
 * Hand-rolled like the sidebar-mode popover rather than a dependency: a backdrop that
 * closes it, Escape that closes it, focus moved to the close button on open and back to
 * the menu button on close, and the page's scroll held while it is up. It is portalled
 * to `<body>` because the navbar's `backdrop-blur` makes the header the containing block
 * for anything `fixed` inside it, which would pin the drawer to a 56px strip. All but
 * the backdrop is `useModal`, which the submission dialog shares since #686.
 */
export function MobileNav() {
  const { t } = useLocale();
  const items = useNavigation();
  const openButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const drawer = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useModal(drawer, openButton, closeButton);

  useEffect(() => {
    if (!open) return;
    const sidebarReturns = window.matchMedia(SIDEBAR_RETURNS);
    const onViewportChange = (event: MediaQueryListEvent) => {
      if (event.matches) setOpen(false);
    };
    sidebarReturns.addEventListener("change", onViewportChange);
    return () => sidebarReturns.removeEventListener("change", onViewportChange);
  }, [open, setOpen]);

  const close = () => setOpen(false);

  return (
    <>
      <button
        ref={openButton}
        type="button"
        aria-label={t.common.openMenu}
        aria-expanded={open}
        aria-controls="mobile-navigation"
        onClick={() => setOpen(true)}
        className={`${buttonClasses} md:hidden`}
      >
        <Menu className="h-4 w-4" />
      </button>

      {open &&
        createPortal(
          <div className="fixed inset-0 z-50 md:hidden">
            <div className="absolute inset-0 bg-black/50" aria-hidden="true" onClick={close} />
            <div
              ref={drawer}
              id="mobile-navigation"
              role="dialog"
              aria-modal="true"
              aria-label={t.common.menu}
              className="app-nav-surface absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col border-r shadow-lg"
            >
              <div className="flex shrink-0 items-center justify-between px-4 pt-4">
                <span className="font-semibold">{t.common.menu}</span>
                <button
                  ref={closeButton}
                  type="button"
                  aria-label={t.common.closeMenu}
                  onClick={close}
                  className={buttonClasses}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              {/* As in the sidebar: only the links scroll, and the build stays in view. */}
              <div className="min-h-0 flex-1 scroll-py-3 overflow-y-auto overscroll-contain px-4 py-3">
                <NavTree items={items} onNavigate={close} />
              </div>
              <div className="shrink-0 px-4 pb-4 pt-1">
                <BuildVersion />
              </div>
            </div>
          </div>,
          document.body
        )}
    </>
  );
}
