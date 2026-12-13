import { useLocale } from "@/i18n/LocaleContext";
import { stopDays } from "./replay";
import { ScopeConditions } from "@/features/devices/ScopeBar";
import type { PolicyReview } from "./policyDraft";

const copy = {
  en: {
    invalid: "This policy link is incomplete. Return to the policy and check the app and device filter.",
    title: "Proposed patch policy",
    enforcement: "Enforcement delay",
    population: "Current Macs with this app",
    published: "The model uses the publication date for each CVE.",
    complete: "The model uses only dates when the source confirms the affected configuration, CVSS score and non-rejected status.",
    timing: (source: string, due: string) => `Count the release date in ${source} as day 0. For a June 1 release, enforce by the end of ${due}.`,
    jamf: "In Jamf, confirm the patch title and target version. Review the patch policy scope and set the installation deadline in the deployment time zone.",
    fleet: "In Fleet, confirm the software title, package version and target hosts. Review the rollout schedule and deadline in the deployment time zone.",
    review: "Verify these suggested settings before deployment. Building a plan saves the selected app and inventory scope only. No policy is applied."
  },
  de: {
    invalid: "Dieser Richtlinienlink ist unvollständig. Prüfen Sie die App und den Gerätefilter in der Richtlinienansicht.",
    title: "Vorgeschlagene Patch-Richtlinie",
    enforcement: "Wartezeit bis zur Durchsetzung",
    population: "Aktuelle Macs mit dieser App",
    published: "Das Modell verwendet das Veröffentlichungsdatum jeder CVE.",
    complete: "Das Modell verwendet nur Daten, an denen die Quelle die betroffene Konfiguration, den CVSS-Wert und den Status „nicht abgelehnt“ bestätigt.",
    timing: (source: string, due: string) => `Der Veröffentlichungstag in ${source} zählt als Tag 0. Bei einer Veröffentlichung am 1. Juni endet die Frist am ${due} zum Tagesende.`,
    jamf: "Prüfen Sie in Jamf den Patch-Titel, die Zielversion und den Geltungsbereich der Richtlinie. Legen Sie die Installationsfrist in der Zeitzone der Bereitstellung fest.",
    fleet: "Prüfen Sie in Fleet den Softwaretitel, die Paketversion und die Zielgeräte. Kontrollieren Sie den Zeitplan und die Frist in der Zeitzone der Bereitstellung.",
    review: "Prüfen Sie die Vorschläge vor der Bereitstellung. Der Plan speichert nur die ausgewählte App und den Gerätefilter. Es wird keine Richtlinie angewendet."
  }
};

export function PolicyPlanPreview({ draft }: { draft: PolicyReview | null }) {
  const { locale, t } = useLocale();
  const words = copy[locale];
  if (!draft) return <p role="alert" className="text-sm text-destructive">{words.invalid}</p>;
  const source = t.patchPolicyWalk.sources[draft.source];
  const due = new Intl.DateTimeFormat(locale, { day: "numeric", month: "long", timeZone: "UTC" })
    .format(Date.UTC(2026, 5, 1 + stopDays(draft.stop)));
  return <section className="space-y-1 rounded-lg border bg-card p-4 text-sm">
    <h2 className="font-semibold">{words.title} · {draft.name}</h2>
    <p>{draft.track} · {source} · {words.enforcement} · {t.patchPolicy.stops[draft.stop]}</p>
    <div className="flex flex-wrap items-baseline gap-x-2 text-muted-foreground [overflow-wrap:anywhere]">
      <strong className="font-medium text-foreground">{words.population}</strong>
      <ScopeConditions scope={draft.scope} />
    </div>
    <p>{words[draft.calendar]}</p>
    <p>{words.timing(source, due)}</p>
    <p>{words[draft.source]}</p>
    <p className="text-xs text-muted-foreground">{words.review}</p>
  </section>;
}
