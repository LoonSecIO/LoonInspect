import { ScopeBar } from "./ScopeBar";
import { useDeviceScopeBar } from "./useDeviceScopeBar";
import { AppliedScope } from "./InventoryPanel";
import { inventoryCopy } from "./inventoryCopy";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useSearchParams } from "react-router";
import { listConnections } from "@/features/mdm/api";
import { listFeatureFlags } from "@/features/settings/api";
import { useFlagGate } from "@/features/settings/flagStore";
import { cn } from "@/lib/utils";
import { useLocale } from "@/i18n/LocaleContext";

import { applicationFilters, fleetCatalogHref, patchPlanHref } from "@/features/catalog/patchPlanNavigation";

const tabClasses = "border-b-2 px-1 pb-2 text-sm font-medium transition-colors";
const tabStateClasses = (isActive: boolean) =>
  isActive
    ? "border-primary text-foreground"
    : "border-transparent text-muted-foreground hover:text-foreground";

export function ApplicationsPage() {
  const { t, locale } = useLocale();
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  const filter = useDeviceScopeBar();
  const raw = params.get("deviceScope");
  const scopeQuery = raw === null ? "" : new URLSearchParams({ deviceScope: raw }).toString();
  const [hasJamfProCapability, setHasJamfProCapability] = useState(false);
  const [jamfPatchFlagEnabled, setJamfPatchFlagEnabled] = useState(false);

  // A connection's Jamf Pro capability normally gates the tab, but the
  // jamf_patch feature flag (Settings > Feature Flags) can force it visible
  // regardless — e.g. to preview the feed before wiring up a real connection.
  const jamfPatchEnabled = hasJamfProCapability || jamfPatchFlagEnabled;

  // Fleet's maintained-apps catalog (#794) has no connection behind it: the flag is the
  // whole condition, read from the session's flag store so a toggle on Settings › Feature
  // Flags lists or removes the tab at once. Loading and unreadable both leave it unlisted;
  // the route's own guard says which, for someone who followed a link.
  const fleetCatalogEnabled = useFlagGate("fleet_maintained_apps") === "on";

  useEffect(() => {
    let cancelled = false;

    listConnections()
      .then((connections) => {
        if (cancelled) return;
        setHasJamfProCapability(connections.some((c) => c.isActive && c.capabilityJamfPro));
      })
      .catch(() => {
        if (!cancelled) setHasJamfProCapability(false);
      });

    listFeatureFlags()
      .then((flags) => {
        if (cancelled) return;
        setJamfPatchFlagEnabled(flags.some((flag) => flag.key === "jamf_patch" && flag.enabled));
      })
      .catch(() => {
        if (!cancelled) setJamfPatchFlagEnabled(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <section className="space-y-6 focus-visible:outline-2 focus-visible:outline-primary" tabIndex={-1} data-scope-boundary="" aria-label={t.applications.title}>
      <div>
        <p className="text-sm font-medium text-muted-foreground">{t.applications.eyebrow}</p>
        <h1 className="text-3xl font-bold tracking-tight">{t.applications.title}</h1>
      </div>

      <div className="flex flex-wrap gap-4 border-b">
        <NavLink to={`/devices/applications?${applicationFilters(params)}`} end className={({ isActive }) => cn(tabClasses, tabStateClasses(isActive))}>
          {t.applications.tabInstalled}
        </NavLink>
        <NavLink to={patchPlanHref(params)} className={({ isActive }) => cn(tabClasses, tabStateClasses(isActive))}>
          {t.applications.tabPatchPlans}
        </NavLink>
        <NavLink to={{ pathname: "/devices/applications/catalog", search: scopeQuery }} className={({ isActive }) => cn(tabClasses, tabStateClasses(isActive))}>
          {t.catalog.tabLabel}
        </NavLink>
        {jamfPatchEnabled && (
          <NavLink
            to={{ pathname: "/devices/applications/jamf-patch", search: scopeQuery }}
            className={({ isActive }) => cn(tabClasses, tabStateClasses(isActive))}
          >
            {t.jamfPatch.tabLabel}
          </NavLink>
        )}
        {fleetCatalogEnabled && (
          <NavLink
            to={fleetCatalogHref(params)}
            className={({ isActive }) => cn(tabClasses, tabStateClasses(isActive))}
          >
            {t.fleetCatalog.tabLabel}
          </NavLink>
        )}
      </div>

      {/* A device filter no tab can read is refused in the tab's place, under the section's own
          heading and tabs, so the page still says where it is (#1072). The sidebar keeps a
          malformed filter on purpose, and this is where it lands. */}
      {filter.scope === null ? <ScopeBar filter={filter} total={null} /> : <>
        {/* Not on the Catalog, whose own filter editor already shows the device filter (#1072). */}
        {pathname !== "/devices/applications" && pathname !== "/devices/applications/catalog" &&
          !pathname.startsWith("/devices/applications/fleet-catalog") &&
          <AppliedScope note={pathname.startsWith("/devices/applications/jamf-patch") ? inventoryCopy[locale].whole :
            inventoryCopy[locale].recordScope} />}
        <Outlet />
      </>}
    </section>
  );
}
