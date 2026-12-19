import { useState } from "react";
import { Navigate, NavLink, Outlet, useLocation, useMatch } from "react-router";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { useCorpusStore } from "@/features/vulnerabilities/corpusStore";
import { useLocale } from "@/i18n/LocaleContext";

const basePath = "/posture/vulnerabilities";
const policyPath = basePath + "/patch-policy";
const findingsPath = basePath + "/findings";
/** The findings filters lived at the bare address before the page had tabs. */
const FINDINGS_FILTERS = ["vuln", "band", "jamf", "order", "q"];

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

/**
 * The bare address chooses a tab and draws nothing itself.
 *
 * A reader who opens Vulnerabilities wants this organization's findings, so that tab is the
 * landing wherever it is offered: the account may read findings, and a corpus is answering or the
 * listing override is on. Otherwise the policy comparison opens, which needs no corpus.
 *
 * The bare address was the findings list first and the policy tab after that, so a saved link
 * says which it meant by its parameters: a findings filter goes to findings, anything else to
 * the policy tab.
 */
export function VulnerabilitiesLanding() {
  const canReadPolicy = useHasPermission(PERMISSIONS.APP_READ);
  const canReadFindings = useHasPermission(PERMISSIONS.VULN_READ);
  const corpus = useCorpusStore(state => state.answering.has("corpus"));
  const corpusRead = useCorpusStore(state => state.read);
  const listed = useFeatureFlagStore(state => state.enabled.has("vulnerabilities"));
  const flagRead = useFeatureFlagStore(state => state.read);
  const { search, hash } = useLocation();
  const open = (pathname: string) => <Navigate replace to={{ pathname, search, hash }} />;

  const params = new URLSearchParams(search);
  if (FINDINGS_FILTERS.some(key => params.has(key))) return open(findingsPath);
  if (search) return open(policyPath);
  // One tab at most is this reader's. With neither, the policy route explains the refusal.
  if (!canReadFindings) return open(policyPath);
  if (!canReadPolicy || corpus || listed) return open(findingsPath);
  // Neither read has said yes. Wait for one still in flight before settling on the policy tab.
  if (corpusRead === "loading" || flagRead === "loading") return null;
  return open(policyPath);
}

export function VulnerabilitiesLayout() {
  const { t, locale } = useLocale();
  const canReadPolicy = useHasPermission(PERMISSIONS.APP_READ);
  const canReadFindings = useHasPermission(PERMISSIONS.VULN_READ);
  const corpus = useCorpusStore(state => state.answering.has("corpus"));
  const listed = useFeatureFlagStore(state => state.enabled.has("vulnerabilities"));
  const onPolicy = useMatch({ path: policyPath, end: true }) !== null;
  const onFindings = useMatch({ path: findingsPath, end: true }) !== null;
  const { search, hash } = useLocation();
  const [lastPolicy, setLastPolicy] = useState("");
  const [lastFindings, setLastFindings] = useState("");

  // The bare address only redirects, and a refused bookmark's explanation stands alone.
  if (!onPolicy && !onFindings) return <Outlet />;
  if (onPolicy ? !canReadPolicy : !canReadFindings) return <Outlet />;
  // The corpus or its listing override controls discovery. A direct link still explains missing coverage.
  const showFindings = canReadFindings && (onFindings || corpus || listed);
  const current = search + hash;
  return (
    <section className="space-y-5">
      <header>
        <p className="text-sm font-medium text-muted-foreground">{t.nav.posture}</p>
        <h1 className="text-3xl font-bold tracking-tight">{t.nav.vulnerabilities}</h1>
      </header>
      <nav aria-label={t.nav.vulnerabilities} className="flex flex-wrap gap-x-5 gap-y-2 border-b">
        {showFindings && (
          <NavLink end className={tabClass} to={findingsPath + (onFindings ? current : lastFindings)}
            onClick={() => { if (onPolicy) setLastPolicy(current); }}>
            {locale === "de" ? "Aktuelle Funde" : "Current findings"}
          </NavLink>
        )}
        {canReadPolicy && (
          <NavLink end className={tabClass} to={policyPath + (onPolicy ? current : lastPolicy)}
            onClick={() => { if (onFindings) setLastFindings(current); }}>
            {t.nav.patchPolicy}
          </NavLink>
        )}
      </nav>
      <Outlet />
    </section>
  );
}
