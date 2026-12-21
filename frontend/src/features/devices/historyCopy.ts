export const historyEnglish = {
  heading: "Device history",
  eyebrow: "Recorded over time",
  latest: "Latest",
  historical: "Historical",
  latestInventory: "Latest inventory",
  customize: "Customize",
  cancel: "Cancel",
  save: "Save layout",
  saving: "Saving…",
  add: "Add value",
  remove: "Remove",
  addOrReplace: "Add or replace a value",
  replace: "Replace:",
  atLimit: "20 values selected. Choose a value to replace, or remove one.",
  search: "Search tracked values…",
  noMatches: "No matching values available to add.",
  partial: (listed: number, total: number) =>
    `Listing ${listed.toLocaleString("en")} of ${total.toLocaleString("en")} values. Search to find the rest.`,
  searching: "Searching every value…",
  searchPartial: (listed: number, total: number) =>
    `Showing ${listed.toLocaleString("en")} of ${total.toLocaleString("en")} matching values. Refine the search to narrow them.`,
  searchFailed:
    "The values past those listed could not be searched. Search again; if it fails again, reload the page.",
  attributeName: "Name",
  attributeValue: "Value",
  attributeId: "ID",
  observed: "Observed",
  collected: "Collected",
  evaluated: "Assessed",
  assessmentOnly: "Intelligence reassessment of previously observed inventory; this is not a new device observation or proof of remediation.",
  assessmentEvidence: "Recorded assessment evidence",
  release: "Intelligence release",
  incompleteIds: "ID list incomplete",
  findingCount: (count: number) => `${count} findings`,
  unknownBuild: "Outside the corpus",
  newer: "Newer →",
  older: "← Older",
  recordedStates: "Recorded states",
  timeline: "Select a recorded observation",
  loading: "Reading device history…",
  empty: "No observations have been recorded for this device yet.",
  error: "Device history could not be loaded.",
  retry: "Retry",
  previous: {
    hint: "Show the last different earlier value",
    failed: "The previous value could not be read. Retry; if it fails again, reload the page.",
    label: "Previously",
    missing: "Missing evidence at that observation, not a recorded value.",
    none: "No earlier different value in retained history.",
    notRead: (count: number) => `No different value in the ${count} recorded states before this one; older states were not read.`,
    select: "Select this observation",
  },
  saveError:
    "Layout could not be saved. Check the Change Log policy and try again.",
  personal: "Your layout · shared across devices in this tenant.",
  policy:
    "Choose up to 20 values. Inventory values follow the enabled Change Log fields; Last check-in is recorded observation context. Application and finding counts require application additions and removals to be tracked.",
  yes: "Enabled",
  no: "Disabled",
  whatMoved: "What moved",
  baseline:
    "First recorded state. Baseline established; there is no earlier observation to compare.",
  noSelectedChanges:
    "No comparable changes in the selected values. The recorded change log may contain other changes.",
  advisory: "AI summary · advisory",
  recordedSections: (sections: string) =>
    `This observation recorded changes in: ${sections}.`,
  evidence: "View recorded changes for this observation →",
  // The card's place, restored from the Mac's address (#1196).
  place: {
    observationGone: "That observation is no longer in this Mac's history. Showing the newest state instead.",
    pageGone: "This Mac's history no longer reaches that page. Showing the newest state instead.",
    offPage: (observed: string) =>
      `The selected observation, from ${observed}, is not on this page of the timeline. Newer states recorded since can move it to an older page.`,
  },
  noAssessment:
    "Historical vulnerability assessment was not recorded for this observation.",
  coverage: (covered: number, outside: number, corpus: string) =>
    `${covered} assessed app builds · ${outside} without assessment · corpus ${corpus}. Findings count app-build/CVE pairs; the same CVE on different builds counts separately.`,
  defaults: {
    "observation.lastCheckIn": "Last check-in",
    "operating_system.version": "Operating system",
    "applications.count": "Applications",
    "findings.total": "Open vulnerability findings",
    "findings.critical": "Critical findings",
    "disk_encryption.fileVault2Enabled": "FileVault",
    "security.firewallEnabled": "Firewall",
  } as Record<string, string>,
  states: {
    disabled: "Disabled in Change Log",
    not_observed: "Not observed",
    outside_aperture: "Not collected in this observation",
    empty: "Not present",
    not_recorded: "Not recorded",
  } as Record<string, string>,
  summaries: {
    baseline: "AI comparison baseline established.",
    no_updates:
      "No updates in what the AI compares: apps and their findings, OS version and build, FileVault, SIP, Gatekeeper, the firewall, and extension attributes the Change Log records.",
    incomplete: "AI comparison is incomplete; some sections were not observed.",
    pending: "AI summary pending.",
    processing: "AI summary is being generated.",
    disabled: "AI inventory summaries are disabled.",
    dropped:
      "No AI summary was produced for this observation. Check Inventory AI diagnostics on Overview.",
    failed: "AI summary failed. Check Inventory AI diagnostics on Overview.",
    unavailable: "No retained AI summary is linked to this observation.",
  } as Record<string, string>,
};

export const historyGerman: typeof historyEnglish = {
  heading: "Geräteverlauf",
  eyebrow: "Im Zeitverlauf erfasst",
  latest: "Neuester Stand",
  historical: "Historisch",
  latestInventory: "Aktuelles Inventar",
  customize: "Anpassen",
  cancel: "Abbrechen",
  save: "Ansicht speichern",
  saving: "Wird gespeichert…",
  add: "Wert hinzufügen",
  remove: "Entfernen",
  addOrReplace: "Wert hinzufügen oder ersetzen",
  replace: "Ersetzen:",
  atLimit:
    "20 Werte ausgewählt. Einen Wert zum Ersetzen auswählen oder entfernen.",
  search: "Erfasste Werte suchen…",
  noMatches: "Keine passenden Werte zum Hinzufügen verfügbar.",
  partial: (listed, total) =>
    `${listed.toLocaleString("de")} von ${total.toLocaleString("de")} Werten aufgeführt. Suchen, um die übrigen zu finden.`,
  searching: "Alle Werte werden durchsucht…",
  searchPartial: (listed, total) =>
    `${listed.toLocaleString("de")} von ${total.toLocaleString("de")} passenden Werten angezeigt. Suche verfeinern, um sie einzugrenzen.`,
  searchFailed:
    "Die übrigen Werte konnten nicht durchsucht werden. Erneut suchen; schlägt es wieder fehl, die Seite neu laden.",
  attributeName: "Name",
  attributeValue: "Wert",
  attributeId: "ID",
  observed: "Beobachtet",
  collected: "Abgerufen",
  evaluated: "Bewertet",
  assessmentOnly: "Neue Bewertung bereits beobachteter Inventardaten; keine neue Gerätebeobachtung und kein Nachweis einer Behebung.",
  assessmentEvidence: "Gespeicherte Bewertungsnachweise",
  release: "Intelligence-Version",
  incompleteIds: "ID-Liste unvollständig",
  findingCount: (count: number) => `${count} Befunde`,
  unknownBuild: "Außerhalb des Korpus",
  newer: "Neuer →",
  older: "← Älter",
  recordedStates: "Erfasste Zustände",
  timeline: "Eine erfasste Beobachtung auswählen",
  loading: "Geräteverlauf wird geladen…",
  empty: "Für dieses Gerät wurden noch keine Beobachtungen erfasst.",
  error: "Der Geräteverlauf konnte nicht geladen werden.",
  retry: "Erneut versuchen",
  previous: {
    hint: "Letzten abweichenden früheren Wert anzeigen",
    failed: "Der vorherige Wert konnte nicht gelesen werden. Erneut versuchen; schlägt es wieder fehl, die Seite neu laden.",
    label: "Zuvor",
    missing: "An dieser Beobachtung fehlen Daten; das ist kein erfasster Wert.",
    none: "Kein früherer abweichender Wert im gespeicherten Verlauf.",
    notRead: (count) => `Kein abweichender Wert in den ${count} erfassten Zuständen davor; ältere Zustände wurden nicht gelesen.`,
    select: "Diese Beobachtung auswählen",
  },
  saveError:
    "Ansicht konnte nicht gespeichert werden. Änderungsprotokoll-Einstellungen prüfen und erneut versuchen.",
  personal: "Ihre Ansicht · für alle Geräte dieses Mandanten.",
  policy:
    "Bis zu 20 Werte auswählen. Inventarwerte folgen den aktivierten Änderungsprotokoll-Feldern; der letzte Check-in gehört zum erfassten Beobachtungskontext. App- und Schwachstellenzahlen erfordern die Erfassung hinzugefügter und entfernter Apps.",
  yes: "Aktiviert",
  no: "Deaktiviert",
  whatMoved: "Was sich geändert hat",
  baseline:
    "Erster erfasster Zustand. Ausgangsbasis gespeichert; es gibt keine frühere Beobachtung zum Vergleich.",
  noSelectedChanges:
    "Keine vergleichbaren Änderungen der gewählten Werte. Das Änderungsprotokoll kann weitere Änderungen enthalten.",
  advisory: "KI-Zusammenfassung · unverbindlich",
  recordedSections: (sections) =>
    `Diese Beobachtung hat Änderungen erfasst in: ${sections}.`,
  evidence: "Erfasste Änderungen dieser Beobachtung anzeigen →",
  place: {
    observationGone: "Diese Beobachtung ist nicht mehr im Verlauf dieses Macs. Angezeigt wird stattdessen der neueste Stand.",
    pageGone: "Der Verlauf dieses Macs reicht nicht mehr bis zu dieser Seite. Angezeigt wird stattdessen der neueste Stand.",
    offPage: (observed: string) =>
      `Die ausgewählte Beobachtung vom ${observed} steht nicht auf dieser Seite der Zeitleiste. Seither erfasste neuere Stände können sie auf eine ältere Seite verschieben.`,
  },
  noAssessment:
    "Für diese Beobachtung wurde keine historische Schwachstellenbewertung erfasst.",
  coverage: (covered, outside, corpus) =>
    `${covered} bewertete App-Builds · ${outside} ohne Bewertung · Korpus ${corpus}. Gezählt werden App-Build/CVE-Paare; dieselbe CVE auf verschiedenen Builds zählt mehrfach.`,
  defaults: {
    "observation.lastCheckIn": "Letzter Check-in",
    "operating_system.version": "Betriebssystem",
    "applications.count": "Anwendungen",
    "findings.total": "Offene Schwachstellen",
    "findings.critical": "Kritische Schwachstellen",
    "disk_encryption.fileVault2Enabled": "FileVault",
    "security.firewallEnabled": "Firewall",
  },
  states: {
    disabled: "Im Änderungsprotokoll deaktiviert",
    not_observed: "Nicht beobachtet",
    outside_aperture: "In dieser Beobachtung nicht erfasst",
    empty: "Nicht vorhanden",
    not_recorded: "Nicht aufgezeichnet",
  },
  summaries: {
    baseline: "Ausgangsbasis für den KI-Vergleich erstellt.",
    no_updates:
      "Keine Aktualisierungen in dem, was die KI vergleicht: Apps und ihre Befunde, Betriebssystemversion und Build, FileVault, SIP, Gatekeeper, Firewall und die Erweiterungsattribute, die das Änderungsprotokoll erfasst.",
    incomplete:
      "KI-Vergleich unvollständig; einige Abschnitte wurden nicht beobachtet.",
    pending: "KI-Zusammenfassung ausstehend.",
    processing: "KI-Zusammenfassung wird erstellt.",
    disabled: "KI-Inventarzusammenfassungen sind deaktiviert.",
    dropped:
      "Für diese Beobachtung wurde keine KI-Zusammenfassung erstellt. Diagnose unter Inventar-KI auf der Übersicht prüfen.",
    failed:
      "KI-Zusammenfassung fehlgeschlagen. Diagnose unter Inventar-KI auf der Übersicht prüfen.",
    unavailable:
      "Keine gespeicherte KI-Zusammenfassung ist mit dieser Beobachtung verknüpft.",
  },
};
