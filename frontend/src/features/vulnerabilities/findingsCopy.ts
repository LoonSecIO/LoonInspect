export const findingsCopy = {
  en: {
    clean: "Builds with no findings",
    cutoff: "Later publications are excluded.",
    pending: "Checking installed apps. If this takes over an hour, use Refresh in Devices › Applications › Catalog.",
    oldest: "Sorted by publication date. “Seen here” counts from the first local detection.",
    oldestList: "Oldest publication first. Popular filters apply only to the main list.",
    patchable: "Updates that close more findings than they open.",
    easilyPatchableNone: "No assessed update shows a net reduction in findings.",
    noFixPathNone: "All builds with findings match a Jamf Patch title.",
    current: "Current findings",
    observed: (open: number, ever: number) => `Still present on ${open} of ${ever} previously affected Macs at each Mac’s last inventory.`,
    noHistory: "No recorded detection history for this ID",
    capped: (count: number) => `${count} ${count === 1 ? "build has" : "builds have"} a capped ID list. Some matches may be missing.`,
    empty: "No assessed build lists this ID. Capped lists and unassessed builds can leave gaps.",
    coverage: (checked: string, installed: string, scoped: boolean) =>
      `Checked ${checked} of ${installed} installed builds against this corpus${scoped ? ", on the Macs in the device filter" : ""}.`,
    coverageOutside: (count: number, shown: string) =>
      `The other ${shown} ${count === 1 ? "has" : "have"} no verdict: the corpus does not cover ${count === 1 ? "it" : "them"}, which is not a clean result.`,
    coverageShow: "List them",
    coverageFailed: "The number of builds this corpus covers could not be read. Reload the page to try again.",
    macs: "Macs",
    macsAll: "All Macs",
    macsFiltered: "Device filter applied",
    macsClear: "Clear device filter",
    numbersUnits: "The build figures count installed builds. The finding figures count one per Mac, app and finding at each Mac’s last inventory, so they will not match a sum of the rows above.",
    numbersUnscoped: "These figures cover every Mac. The device filter above does not narrow them."
  },
  de: {
    clean: "Builds ohne Funde",
    cutoff: "Spätere Veröffentlichungen sind ausgeschlossen.",
    pending: "Installierte Apps werden geprüft. Falls dies über eine Stunde dauert, wählen Sie Geräte › Anwendungen › Katalog › Aktualisieren.",
    oldest: "Nach Veröffentlichungsdatum sortiert. „Hier gesehen seit“ zählt ab der ersten lokalen Erfassung.",
    oldestList: "Älteste Veröffentlichung zuerst. „Häufige Filter“ gelten nur für die Hauptliste.",
    patchable: "Updates, die mehr Funde schließen als öffnen.",
    easilyPatchableNone: "Kein geprüftes Update verringert die Gesamtzahl der Funde.",
    noFixPathNone: "Alle Builds mit Funden passen zu einem Jamf-Patch-Titel.",
    current: "Aktuelle Funde",
    observed: (open: number, ever: number) => `Bei der jeweils letzten Inventur noch auf ${open} von ${ever} bisher betroffenen Macs vorhanden.`,
    noHistory: "Kein Erfassungsverlauf für diese ID",
    capped: (count: number) => `${count} ${count === 1 ? "Build hat eine gekürzte ID-Liste" : "Builds haben gekürzte ID-Listen"}. Treffer können fehlen.`,
    empty: "Kein geprüfter Build listet diese ID. Gekürzte Listen und ungeprüfte Builds können zu Lücken führen.",
    coverage: (checked: string, installed: string, scoped: boolean) =>
      `${checked} von ${installed} installierten Builds wurden mit diesem Korpus geprüft${scoped ? " (Macs im Gerätefilter)" : ""}.`,
    coverageOutside: (count: number, shown: string) => count === 1
      ? "Für den übrigen Build gibt es kein Ergebnis: Der Korpus deckt ihn nicht ab. Das heißt nicht „ohne Funde“."
      : `Für die übrigen ${shown} gibt es kein Ergebnis: Der Korpus deckt sie nicht ab. Das heißt nicht „ohne Funde“.`,
    coverageShow: "Anzeigen",
    coverageFailed: "Die Zahl der vom Korpus abgedeckten Builds konnte nicht gelesen werden. Laden Sie die Seite neu.",
    macs: "Macs",
    macsAll: "Alle Macs",
    macsFiltered: "Gerätefilter aktiv",
    macsClear: "Gerätefilter entfernen",
    numbersUnits: "Die Build-Zahlen zählen installierte Builds. Die Fund-Zahlen zählen je Mac, App und Fund zum Zeitpunkt der letzten Inventur des jeweiligen Macs und entsprechen daher nicht der Summe der Zeilen oben.",
    numbersUnscoped: "Diese Zahlen gelten für alle Macs. Der Gerätefilter oben schränkt sie nicht ein."
  }
};
