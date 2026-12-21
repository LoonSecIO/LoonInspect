import { useEffect, useId, useRef } from "react";
import { inventoryHref } from "@/features/devices/inventoryNavigation";
import { matchPath, NavLink, useLocation } from "react-router";
import { navRuns, type NavItem } from "@/components/layout/navigation";
import { useAttentionStore } from "@/features/overview/attentionStore";
import { useLocale } from "@/i18n/LocaleContext";
import { cn } from "@/lib/utils";

const linkClasses =
  "app-nav-link flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors";

interface NavTreeProps {
  items: NavItem[];
  /** Icons only, with the label in the title — the sidebar's 64px rail. */
  collapsed?: boolean;
  /** Called after any link is chosen. The drawer closes itself on it; the sidebar has
   *  nothing to do. */
  onNavigate?: () => void;
}

/** The tree as links. One rendering for both surfaces (#141), so the sidebar and the
 *  drawer cannot drift apart in what they list or how they mark the current page. */
export function NavTree({ items, collapsed = false, onNavigate }: NavTreeProps) {
  const location = useLocation();
  const { t } = useLocale();
  // The sidebar and the drawer can both be in the document, so a heading's id is per tree.
  const treeId = useId();
  // The list is longer than a phone's drawer and than a short window's sidebar, so the
  // page a person is on can sit below the fold of the list that names it (#1248). Bring
  // it into view when the tree is drawn and when the page changes. `nearest` moves
  // nothing when the link is already visible, and the links scroll, never the page.
  const tree = useRef<HTMLElement>(null);
  useEffect(() => {
    const reveal = () => {
      const current = tree.current?.querySelectorAll<HTMLElement>('[aria-current="page"]');
      current?.[current.length - 1]?.scrollIntoView?.({ block: "nearest" });
    };
    reveal();
    // Both the list and the box it scrolls in change after the tree is drawn: an entry
    // behind a switch arrives with the switches, and the build line under the box arrives
    // late and takes its height from the bottom, where Settings is. A person scrolling the
    // list changes neither, so the list stays where they put it.
    const list = tree.current;
    if (!list || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(reveal);
    watch.observe(list);
    if (list.parentElement) watch.observe(list.parentElement);
    return () => watch.disconnect();
  }, [location.pathname, collapsed]);
  // The Needs Attention count (#106), read from the store the panel on "/" fills rather
  // than counted here. That is the ruling: the composition has exactly one
  // implementation and this badge is its only off-page rendering — a nav that ran
  // the five checks itself would be a second implementation of the list, and four more
  // requests on every page in the product. The cost is that the badge is blank until
  // "/" has been visited once in this session.
  //
  // `total`, never `rows.length`. `rows` is post-`slice(0, MAX_ROWS)` and excludes the
  // degraded entries, so counting it would make the badge under-deliver on the one job
  // the ruling gives it twice over: nine problems would render "5", and a pod where all
  // five checks error — the case where nobody knows anything — would render no badge at
  // all.
  const attentionCount = useAttentionStore((state) => state.total);

  return (
    <nav ref={tree} className="space-y-1">
      {items.map((item) => {
        const Icon = item.icon;
        const badge = item.labelKey === "overview" && attentionCount > 0 ? attentionCount : null;

        return (
          <div className="app-nav-group" key={item.labelKey}>
            <NavLink
              to={inventoryHref(item.to, location)}
              end={item.end}
              title={collapsed ? t.nav[item.labelKey] : undefined}
              aria-label={collapsed
                ? `${t.nav[item.labelKey]}${badge !== null ? `, ${t.overview.attention.badge(badge)}` : ""}`
                : undefined}
              onClick={onNavigate}
              className={cn(linkClasses, collapsed && "justify-center px-2")}
            >
              <Icon className="h-4 w-4 shrink-0" />
              {!collapsed && t.nav[item.labelKey]}
              {badge !== null && (
                // Labelled, not a bare number: a screen reader reading "Overview 3"
                // has been told a count without being told of what. Its own string,
                // not the footer's `andMore` — that one means "N *more* than the five
                // shown", and reusing it made the badge announce "3 more items need
                // attention" when three is the whole list.
                <span
                  aria-label={t.overview.attention.badge(badge)}
                  className={cn(
                    "flex h-5 min-w-5 items-center justify-center rounded-full bg-destructive px-1.5 text-xs font-semibold text-destructive-foreground",
                    !collapsed && "ml-auto"
                  )}
                >
                  {badge}
                </span>
              )}
            </NavLink>
            {!collapsed && item.children && (
              <div className="app-nav-children space-y-1">
                {navRuns(item.children).map((run) => {
                  const links = run.items.map((child) => {
                    const ChildIcon = child.icon;

                    return (
                      <NavLink
                        key={child.labelKey}
                        to={inventoryHref(child.to, location)}
                        end={child.end}
                        onClick={onNavigate}
                        className={linkClasses}
                      >
                        <ChildIcon className="h-4 w-4 shrink-0" />
                        {t.nav[child.labelKey]}
                      </NavLink>
                    );
                  });
                  if (!run.group) return links;

                  // A heading is text, not a control: the links keep their order and the
                  // keyboard meets nothing new. The group a person is in reads at full
                  // strength, so the place is apparent before the eye finds the link.
                  const headingId = `${treeId}-${run.group}`;
                  const current = run.items.some((child) =>
                    matchPath({ path: child.to, end: child.end }, location.pathname));
                  return (
                    <div key={run.group} role="group" aria-labelledby={headingId} className="space-y-1 pt-2 first:pt-0">
                      <p
                        id={headingId}
                        data-current={current}
                        className={cn("px-3 text-[11px] font-semibold", !current && "opacity-70")}
                      >
                        {t.navGroups[run.group]}
                      </p>
                      {links}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );
}
