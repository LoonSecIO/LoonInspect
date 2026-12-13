import { useState } from "react";
import { Navigate, NavLink, Outlet, useLocation, useMatch } from "react-router";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { useCorpusStore } from "@/features/vulnerabilities/corpusStore";
import { useLocale } from "@/i18n/LocaleContext";

const policyPath = "/posture/vulnerabilities";
const findingsPath = policyPath + "/findings";

function tabClass({ isActive }: { isActive: boolean }) {
  return "border-b-2 px-1 pb-2 text-sm font-medium " + (isActive
    ? "border-primary text-foreground"
    : "border-transparent text-muted-foreground hover:text-foreground");
}

/** Before the tabs, the policy page defaulted to public dates. Preserve that choice on saved links. */
export function LegacyPolicyLink() {
  const { search, hash } = useLocation();
  const params = new URLSearchParams(search);
  if (!params.has("source")) params.set("source", "public");
  if (!params.has("calendar")) params.set("calendar", "reference");
  return <Navigate replace to={{ pathname: policyPath, search: params.toString(), hash }} />;
}

export function LegacyFindingsLink() {
  const { search, hash } = useLocation();
  return <Navigate replace to={{ pathname: findingsPath, search, hash }} />;
}

export function VulnerabilitiesLayout() {
  const { t, locale } = useLocale();
  const canReadPolicy = useHasPermission(PERMISSIONS.APP_READ);
  const canReadFindings = useHasPermission(PERMISSIONS.VULN_READ);
  const corpus = useCorpusStore(state => state.answering.has("corpus"));
  const listed = useFeatureFlagStore(state => state.enabled.has("vulnerabilities"));
  const policy = useMatch({ path: policyPath, end: true }) !== null;
  const { search, hash } = useLocation();
  const [lastPolicy, setLastPolicy] = useState("");
  const [lastFindings, setLastFindings] = useState("");
  const params = new URLSearchParams(search);
  // Previously the findings filters lived at the parent address. Resolve them before mounting either page.
  const oldFilters = ["vuln", "band", "jamf", "order", "q"].some(key => params.has(key));
  if (policy && (oldFilters || (!canReadPolicy && canReadFindings && !search))) return <LegacyFindingsLink />;

  // Let the route's permission explanation stand alone on an inaccessible bookmark.
  if (policy ? !canReadPolicy : !canReadFindings) return <Outlet />;
  // The corpus or its listing override controls discovery. A direct link still explains missing coverage.
  const showFindings = canReadFindings && (!policy || corpus || listed);
  const current = search + hash;
  return (
    <section className="space-y-5">
      <header>
        <p className="text-sm font-medium text-muted-foreground">{t.nav.posture}</p>
        <h1 className="text-3xl font-bold tracking-tight">{t.nav.vulnerabilities}</h1>
      </header>
      <nav aria-label={t.nav.vulnerabilities} className="flex flex-wrap gap-x-5 gap-y-2 border-b">
        {canReadPolicy && (
          <NavLink end className={tabClass} to={policyPath + (policy ? current : lastPolicy)}
            onClick={() => { if (!policy) setLastFindings(current); }}>
            {t.nav.patchPolicy}
          </NavLink>
        )}
        {showFindings && (
          <NavLink end className={tabClass} to={findingsPath + (policy ? lastFindings : current)}
            onClick={() => { if (policy) setLastPolicy(current); }}>
            {locale === "de" ? "Aktuelle Funde" : "Current findings"}
          </NavLink>
        )}
      </nav>
      <Outlet />
    </section>
  );
}
