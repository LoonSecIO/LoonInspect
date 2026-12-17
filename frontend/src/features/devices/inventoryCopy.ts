import { ApiBodyError, ApiError } from "@/config/api";
import type { Translations } from "@/i18n/en";
import type { Locale } from "@/i18n/LocaleContext";
import { formatCorpusDate } from "@/features/vulnerabilities/types";

export const inventoryCopy = {
  en: {
    retry: "Retry",
    noResponse: "No response from the server. Check the connection and retry.",
    unreadable: "The server response could not be read. Retry this page.",
    refused: (status: number) => `The server returned HTTP ${status}. Check the filters and retry.`,
    filters: "More filters", inventory: "Last inventory", missing: "Not reported", results: "Back to results", allAttributes: "All attributes",
    corpusCheck: "Check the sharing tier and the last exchange in Settings › Data Sharing.", release: "release", record: "Device sections", history: "History",
    read: "Last read", newest: "Latest observation on this page", edit: "Edit device filter", appFilters: "Application filters",
    attributeNote: "The directory lists definitions. The device filter applies when you open one.",
    groupNote: "Membership counts use the device filter. Unknown membership stays separate.",
    changeNote: "History includes matching past devices. Dates show when changes were observed.",
    patchCoverage: (builds: number, installs: number, assessed: number, patchable: number, date: string) =>
      `${builds} ${builds === 1 ? "build" : "builds"} · ${installs} ${installs === 1 ? "install" : "installs"} · ${assessed ? `${patchable} of ${assessed} checked builds have a patch` : "Patch availability unknown"} · last reported ${date}`,
    recordScope: "Device counts follow the filter. First and last seen dates come from the full catalog.",
    noBuild: "No builds of this application are installed on matching Macs.",
    unlisted: "Jamf versions outside this selection",
    historyFilters: "Filter by field, time or device", details: "How to read the counts",
    whole: "This view covers the full inventory. Return to the filtered list to see matching Macs.",
    counted: "View matching Macs",
    findings: "Known findings", average: "Avg / assessed device", coverage: "Vulnerability coverage",
    definition: "How counts work", select: (name: string) => `Select ${name} for a patch plan`,
    riskHelp: "Severity matches any checked band. KEV further narrows the result. Findings count once per assessed device and build. A CVE in several builds counts in each. An average excludes unknown builds.",
    name: "Application name or bundle ID", severity: "Has severity", kev: "Has KEV", clear: "Clear app filters",
    plan: "Plan application", clearSelection: "Clear selection", limit: "Select up to 50 applications per report.",
    selection: (n: number) => `Plan for ${n} selected ${n === 1 ? "app" : "apps"}`, empty: "No applications match this combination of device and application filters.",
    levels: { high: "high", critical: "critical", low: "low", medium: "medium" },
    scoped: "Only the device filter follows you between sections.",
    partial: "partial coverage", assessed: "devices assessed", clean: "No known findings", unknown: "Unknown", off: "Not assessed",
    perDevice: "Known findings divided by distinct assessed devices. Unassessed builds contribute no zeroes.",
    oneDevice: "Show changes for this Mac", page: "Page", noGroupFilter: "Cost ranking covers all groups.",
    definitions: (n: number) => `${n.toLocaleString("en")} ${n === 1 ? "definition" : "definitions"}`,
    groups: (n: number) => `${n.toLocaleString("en")} ${n === 1 ? "group" : "groups"}`
  },
  de: {
    retry: "Erneut versuchen",
    noResponse: "Keine Antwort vom Server. Prüfen Sie die Verbindung und versuchen Sie es erneut.",
    unreadable: "Die Serverantwort konnte nicht gelesen werden. Laden Sie diese Seite erneut.",
    refused: (status: number) => `Der Server meldet HTTP ${status}. Prüfen Sie die Filter und versuchen Sie es erneut.`,
    filters: "Weitere Filter", inventory: "Letzte Inventur", missing: "Nicht gemeldet", results: "Zurück zu den Ergebnissen", allAttributes: "Alle Attribute",
    corpusCheck: "Prüfen Sie unter Einstellungen › Datenfreigabe die Freigabestufe und den letzten Austausch.", release: "Release", record: "Gerätebereiche", history: "Verlauf",
    read: "Zuletzt gelesen", newest: "Letzte Beobachtung auf dieser Seite", edit: "Gerätefilter bearbeiten", appFilters: "Anwendungsfilter",
    attributeNote: "Das Verzeichnis zeigt Definitionen. Der Gerätefilter gilt beim Öffnen eines Attributs.",
    groupNote: "Die Mitgliederzahlen berücksichtigen den Gerätefilter. Unbekannte Mitgliedschaften bleiben getrennt.",
    changeNote: "Der Verlauf umfasst auch frühere Geräte, die zum Filter passen. Das Datum zeigt, wann die Änderung beobachtet wurde.",
    patchCoverage: (builds: number, installs: number, assessed: number, patchable: number, date: string) =>
      `${builds} ${builds === 1 ? "Build" : "Builds"} · ${installs} ${installs === 1 ? "Installation" : "Installationen"} · ${assessed ? `Patch für ${patchable} von ${assessed} geprüften Builds verfügbar` : "Patch-Verfügbarkeit unbekannt"} · zuletzt gemeldet ${date}`,
    recordScope: "Die Geräteanzahl ist gefiltert. Die Werte „Zuerst gesehen“ und „Zuletzt gesehen“ stammen aus dem gesamten Katalog.",
    noBuild: "Auf den passenden Macs ist keine Version dieser Anwendung installiert.",
    unlisted: "Jamf-Versionen außerhalb dieser Auswahl",
    historyFilters: "Nach Feld, Zeitraum oder Gerät filtern", details: "Hinweise zur Zählung",
    whole: "Diese Ansicht zeigt den gesamten Bestand. Die passenden Macs finden Sie in der gefilterten Liste.",
    counted: "Passende Macs anzeigen",
    findings: "Bekannte Funde", average: "Ø je geprüftem Gerät", coverage: "Schwachstellenabdeckung",
    definition: "So wird gezählt", select: (name: string) => `${name} für einen Patch-Plan auswählen`,
    riskHelp: "Jede gewählte Stufe zählt. KEV schränkt weiter ein. Funde zählen einmal je geprüftem Gerät und Build. Eine CVE in mehreren Builds zählt für jeden Build. Unbekannte Builds bleiben beim Durchschnitt außen vor.",
    name: "App-Name oder Bundle-ID", severity: "Schweregrad", kev: "Mit KEV", clear: "App-Filter löschen",
    plan: "App einplanen", clearSelection: "Auswahl aufheben", limit: "Höchstens 50 Apps je Bericht auswählen.",
    selection: (n: number) => `Plan für ${n} ausgewählte ${n === 1 ? "App" : "Apps"}`, empty: "Keine Apps entsprechen diesen Geräte- und Anwendungsfiltern.",
    levels: { high: "hoch", critical: "kritisch", low: "niedrig", medium: "mittel" },
    scoped: "Nur der Gerätefilter gilt auch in anderen Bereichen.",
    partial: "Teilweise abgedeckt", assessed: "Geräte geprüft", clean: "Keine bekannten Funde", unknown: "Unbekannt", off: "Nicht geprüft",
    perDevice: "Bekannte Funde geteilt durch geprüfte Geräte. Ungeprüfte Builds tragen keine Nullwerte bei.",
    oneDevice: "Änderungen für diesen Mac anzeigen", page: "Seite", noGroupFilter: "Die Rangfolge der Gruppenkosten umfasst alle Gruppen.",
    definitions: (n: number) => `${n.toLocaleString("de")} ${n === 1 ? "Definition" : "Definitionen"}`,
    groups: (n: number) => `${n.toLocaleString("de")} ${n === 1 ? "Gruppe" : "Gruppen"}`
  }
};

/**
 * The vulnerability line the inventory pages share, in the words the Catalog's banner uses and
 * troubleshooting §5 routes by: the corpus date, or *not assessed* followed by where to look —
 * one name for the state, never a second one the runbook cannot place. The date is written the
 * way the rest of the page is, in the app's language, and the release digest says what it is:
 * bare, it is 64 hex characters nobody can place.
 */
export function corpusLine(t: Translations, locale: Locale, corpusAsOf: string | null, release?: string | null): string {
  const c = inventoryCopy[locale];
  if (!corpusAsOf) return `${t.vulnerabilities.corpusHeadingNone}. ${c.corpusCheck}`;
  const dated = t.vulnerabilities.corpusHeading(formatCorpusDate(corpusAsOf.slice(0, 10), locale));
  return release ? `${dated} · ${c.release} ${release}` : dated;
}

export function pageLoadError(failure: unknown, title: string, locale: Locale): string {
  const copy = inventoryCopy[locale];
  if (failure instanceof ApiError) return failure.detail || `${title} ${copy.refused(failure.status)}`;
  return `${title} ${failure instanceof ApiBodyError ? copy.unreadable : copy.noResponse}`;
}
