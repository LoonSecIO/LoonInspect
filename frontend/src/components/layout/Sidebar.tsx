import { NavTree } from "@/components/layout/NavTree";
import { useNavigation } from "@/components/layout/useNavigation";
import { BuildVersion } from "@/features/system/BuildVersion";
import { useSidebarMode } from "@/hooks/SidebarModeContext";
import { cn } from "@/lib/utils";

/** The navigation at `md` and above. Below that breakpoint this is `display: none` and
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
        // Pinned under the header and as tall as the window beneath it, so the footer stays
        // in view while the page scrolls and only the links scroll when they do not fit (#1075).
        "app-sidebar app-nav-surface sticky top-[var(--app-chrome-h,4.25rem)] hidden h-[calc(100dvh-var(--app-chrome-h,4.25rem))] flex-col self-start border-r md:flex",
        collapsed ? "w-16" : "w-60"
      )}
    >
      {/* The padding lives inside the scroller: a focus ring is drawn outside its link,
          and a scroller with no padding would clip it. */}
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        <NavTree items={items} collapsed={collapsed} />
      </div>

      <div className="shrink-0 px-3 pb-3 pt-1">
        <BuildVersion collapsed={collapsed} />
      </div>
    </aside>
  );
}
