import { NavTree } from "@/components/layout/NavTree";
import { useNavigation } from "@/components/layout/useNavigation";
import { BuildVersion } from "@/features/system/BuildVersion";
import { useSidebarMode } from "@/hooks/SidebarModeContext";
import { cn } from "@/lib/utils";

/** The navigation at `md` and above, pinned under the header and as tall as the window
 *  beneath it, so the footer stays in view while the page scrolls (INSPECT-1080). Below that breakpoint this is `display: none` and
 *  the drawer in the navbar (MobileNav.tsx) draws the same tree (#141); the tree itself
 *  and the rules for who sees what live in `navigation.ts`. */
export function Sidebar() {
  const { sidebarMode } = useSidebarMode();
  const items = useNavigation();

  if (sidebarMode === "hidden") return null;

  const collapsed = sidebarMode === "collapsed";

  return (
    <aside
      className={cn(
        "app-sidebar app-nav-surface sticky top-[var(--app-chrome-h,4.25rem)] hidden h-[calc(100dvh-var(--app-chrome-h,4.25rem))] flex-col self-start border-r md:flex",
        collapsed ? "w-16" : "w-60"
      )}
    >
      {/* Only the links scroll. The padding is inside the scroller, and matched by its
          scroll padding, so a focus ring is never clipped; `overscroll-contain` keeps the
          page where it was when the links reach their end. */}
      <div className="min-h-0 flex-1 scroll-py-3 overflow-y-auto overscroll-contain p-3">
        <NavTree items={items} collapsed={collapsed} />
      </div>

      <div className="shrink-0 px-3 pb-3 pt-1">
        <BuildVersion collapsed={collapsed} />
      </div>
    </aside>
  );
}
