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
    empty: "No assessed build lists this ID. Capped lists and unassessed builds can leave gaps."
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
    empty: "Kein geprüfter Build listet diese ID. Gekürzte Listen und ungeprüfte Builds können zu Lücken führen."
  }
};
