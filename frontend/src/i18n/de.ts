import { historyGerman } from "@/features/devices/historyCopy";
import { patchPolicyGerman } from "@/features/patchPolicy/copy";
import { walkGerman } from "@/features/patchPolicy/walkCopy";
import { mcpGerman } from "@/features/mcp/copy";
import { askGerman } from "@/features/ask/copy";
import { aiActivityGerman } from "@/features/ai/activityCopy";
import { fleetPlanningGerman } from "@/features/fleetCatalog/planningCopy";
import { fleetDetailGerman } from "@/features/fleetCatalog/detailCopy";
import type { Translations } from "@/i18n/en";

export const de: Translations = {
  scopeBar: {
    dayComparison: (op: "within" | "older", n: number) => op === "within" ? `innerhalb von ${n} ${n === 1 ? "Tag" : "Tagen"}` : `älter als ${n} ${n === 1 ? "Tag" : "Tage"}`,
    title: "Gerätefilter", add: "Bedingung hinzufügen", clear: "Gerätefilter löschen", apply: "Bedingung anwenden", cancel: "Abbrechen",
    invalid: "Der Gerätefilter ist ungültig. Prüfen Sie jede Bedingung oder löschen Sie den Filter und versuchen Sie es erneut.",
    departedHelp: "Ein Gerätefilter umfasst nur aktuelle Macs. Löschen Sie den Gerätefilter, um „Ausgeschiedene anzeigen“ zu verwenden.",
    matchingDevices: (n: number) => `${n.toLocaleString("de")} ${n === 1 ? "passendes Gerät" : "passende Geräte"}`,
    matches: (n: number) => `${n.toLocaleString("de")} ${n === 1 ? "passender Mac" : "passende Macs"}`, all: "UND", any: "ODER", managedOnly: "Nur verwaltete Geräte",
    fields: { attribute: "Attribut", managed: "Verwaltet", supervised: "Betreut", group: "Gruppe", contact: "Letzter Kontakt", inventory: "Letzte Inventur",
      ea: "Erweiterungsattribut", site: "Standort", department: "Abteilungs-ID", building: "Gebäude-ID", os_version: "macOS-Version" },
    ops: { is: "ist", is_not: "ist nicht", contains: "enthält", like: "entspricht", not_like: "entspricht nicht", matches_regex: "passt zum regulären Ausdruck",
      does_not_match_regex: "passt nicht zum regulären Ausdruck", before: "vor Datum", after: "nach Datum", within: "innerhalb von Tagen", older: "älter als Tage", unknown: "ist unbekannt" },
    connection: (id: number | string) => `Verbindung ${id}`, condition: (id: string, part: string) => `Bedingung ${id} – ${part}`,
    removeCondition: (id: string) => `Bedingung ${id} entfernen`, remove: "Entfernen", field: "Feld", comparison: "Vergleich",
    attribute: "Attribut", group: "Gruppe", value: "Wert", yes: "Ja", no: "Nein", days: "Tage",
    connectionId: "Verbindungs-ID", groupId: "Gruppen-ID", eaKey: "Attributname oder Definitions-ID", selectGroup: "Beobachtete Gruppe auswählen",
    anyConnection: "Alle Verbindungen", selectUnit: "Nach Namen auswählen", inventoryConnection: "MDM-Verbindung",
    unitHelp: "Wählen Sie eine Jamf-Verbindung, um gleichlautende IDs auf verschiedenen Servern zu unterscheiden.",
    unitExclusion: "Die ID wird auf dem gewählten Server ausgeschlossen. Bekannte IDs auf anderen Servern bleiben im Ergebnis.",
    unitLegacy: "Dieser Server kann die ID keiner Verbindung zuordnen. Wählen Sie unter „Installierte Apps“ eine Verbindung für den gesamten Filter.",
    unitUnavailable: "Jamf-Verbindungen konnten nicht geladen werden. Prüfen Sie den Zugriff auf installierte Apps und versuchen Sie es erneut.",
    unitMissing: "Diese Verbindung ist für Jamf-Abteilungen und -Gebäude nicht verfügbar. Wählen Sie eine andere Jamf-Verbindung oder entfernen Sie die Bedingung.",
    invalidConnection: "Die ID der MDM-Verbindung im Link ist ungültig. Löschen Sie sie und wählen Sie eine Verbindung aus.",
    clearConnection: "Verbindungsfilter entfernen",
    jamfOnly: "Filter für Abteilung und Gebäude erfordern eine Jamf-Verbindung.",
    dateHelp: "UTC-Kalenderdatum. Der gewählte Tag ist ausgeschlossen.", regexHelp: "Groß- und Kleinschreibung wird ignoriert. Mit ^ und $ prüfen Sie den ganzen Wert.",
    likeHelp: "Teilzeichenfolge ohne Beachtung der Groß- und Kleinschreibung. % und _ sind gewöhnliche Zeichen.",
  },
  deviceHistory: historyGerman,
  patchPolicy: patchPolicyGerman,
  patchPolicyWalk: walkGerman,
  mcp: mcpGerman,
  ask: askGerman,
  explain: { action: "Dies erklären", facts: "Was ist das?",
    close: "Schließen", loading: "Belege werden gelesen…", verified: "Verifizierte Fakten", empty: "Keine verifizierten Fakten verfügbar.",
    qualityWarning: "In Tests waren KI-Erklärungen oft fehlerhaft. Die Zuverlässigkeit hängt stark vom Modell ab. Prüfen Sie die Erklärung anhand der verifizierten Fakten, bevor Sie handeln.",
    summary: "Modellzusammenfassung", guess: "Eine Vermutung", omissions: "Zurückgehaltene oder nicht gelesene Daten", budget: "Aus Platzgründen in der Modelleingabe ausgelassene Fakten:",
    scopedDefinition: "Änderungen in dieser Geräteauswahl zeigt nur Mac-Einträge. Die zugehörige Definitionsänderung wird hier als Text angezeigt.",
    withheld: {
      "The current value is withheld from the model.": "Der aktuelle Wert wird dem Modell nicht übermittelt.",
      "Script exists and was withheld. No model provider is configured.": "Das Skript wurde zurückgehalten, weil kein Anbieter eingerichtet ist.",
      "Script exists and was withheld. On-device execution is unverified.": "Das Skript wurde zurückgehalten, weil die Ausführung auf dem Gerät nicht bestätigt ist.",
      "Script exists and was withheld. Script collection is unavailable.": "Das Skript wurde zurückgehalten, weil die Skripterfassung nicht verfügbar ist."
    },
    subject: { change: "Änderung", attribute_value: "Attribut auf Gerät", group_membership: "Gruppenmitgliedschaft auf Gerät" },
    sources: { inventory: "Die Inventarquelle ist ausgeschaltet.", change_log: "Das Änderungsprotokoll ist ausgeschaltet.", definitions: "Definitionen sind ausgeschaltet." },
    reason: {
      flag_off: "Die KI-Funktionen sind ausgeschaltet.", consent_off: "KI-Inferenz ist unter Datenfreigabe ausgeschaltet.", setting_off: "Erklärungen sind in den KI-Einstellungen ausgeschaltet.",
      no_provider: "Für Erklärungen ist kein Anbieter eingerichtet.", inventory_disabled: "Dieses Objekt benötigt die Inventarquelle in den Erklärungseinstellungen.",
      change_log_disabled: "Dieses Objekt benötigt das Änderungsprotokoll in den Erklärungseinstellungen.", context_window_unknown: "Die Eingabegrenze des Modells konnte nicht bestätigt werden. Lade bei Ollama das ausgewählte Modell und versuche es erneut. Prüfe die Verbindung unter Einstellungen → KI. Für Modelle anderer Anbieter als Apple kannst du dort das bestätigte Kontextlimit eintragen.",
      evidence_changed: "Die Belege haben sich geändert. Dies sind die aktuellen Fakten. Fordern Sie eine neue Zusammenfassung an.",
      local_read_timeout: "Zugriff und Belege konnten nicht rechtzeitig geprüft werden. Prüfen Sie Datenbanklast und Geräteauswahl und versuchen Sie es erneut.",
      unreachable: "Der Anbieter konnte nicht rechtzeitig antworten. Prüfen Sie die Verbindung.", unusable_reply: "Die Modellantwort war unbrauchbar. Versuchen Sie es erneut.",
      budget_exhausted: "Die Belege überschreiten die Eingabegrenze des Modells.",
      busy: "Eine andere KI-Anfrage dieses Kontos läuft noch, und jedes Konto stellt jeweils nur eine. Warten Sie, bis sie fertig ist (vielleicht in einem anderen Tab), und fragen Sie dann erneut.",
      listener_unverified: "Nichts wurde gesendet: LoonInspect konnte nicht bestätigen, dass die lokale Adresse des Anbieters von einem Programm dieses macOS-Benutzerkontos bedient wird, und ein anderes Benutzerkonto auf diesem Mac könnte den Port belegen. Starten Sie fm serve oder Ihren Modellserver in diesem Benutzerkonto und versuchen Sie es erneut.",
      apple_unavailable: "Apples On-Device-Modell ist nicht verfügbar: Eine seiner drei Voraussetzungen ist nicht erfüllt oder wurde noch nicht geprüft. Welche, zeigt die Karte Apple Foundation Models unter Einstellungen → KI. Dort lässt sich für Erklärungen auch ein anderer Anbieter wählen."
    },
    error: { access: "Der aktuelle Zugriff konnte nicht bestätigt werden. Prüfen Sie die Sitzung und versuchen Sie es erneut.", 499: "Die Verbindung wurde unterbrochen. Stellen Sie die Anfrage erneut.",
      0: "Antwort nicht lesbar. Prüfen Sie die Serververbindung.", 401: "Melden Sie sich erneut an, um die Belege zu lesen.",
      403: "Dieses Konto darf diese Belege nicht lesen.", 404: "Objekt nicht verfügbar. Prüfen Sie Identität und Geräteauswahl.",
      408: "Zeitüberschreitung bei der Geräteauswahl. Grenzen Sie die Auswahl ein.", 422: "Prüfen Sie Objekt und Geräteauswahl einschließlich regulärer Ausdrücke.",
      503: "Lokaler Zugriff oder Inventar konnte nicht geprüft werden. Prüfen Sie die Datenbank und versuchen Sie es erneut." }
  },
  aiActivity: aiActivityGerman,
  fleetPlanning: fleetPlanningGerman,
  fleetDetail: fleetDetailGerman,
  intelligence: {
    title: "Zugang zu Sicherheitsinformationen", description: "Mit einer bezahlten oder kostenfreien Lizenz erhalten Sie den Schwachstellen-Feed auch ohne Inventarfreigabe. Die Aktivierung ändert Ihre Freigabeentscheidung nicht.",
    pageDescription: "Halten Sie Schwachstellendaten mit einer Lizenz oder Community-Beiträgen aktuell. Gespeicherte Daten bleiben nach Updateende nutzbar.",
    paidTitle: "Lizenz für den Schwachstellen-Feed",
    notEnabled: "Feed-Lizenzen sind hier deaktiviert. Die Administration kann INTELLIGENCE_ACCESS, VULN_RELEASE_RETENTION und VULN_TENANT_SELECTION prüfen.",
    pointer: {
      paid: "Feed-Lizenzen haben einen eigenen Abschnitt, den letzten auf dieser Seite:",
      receipts: "Beitragsquittungen, die ein zustimmender Austausch erwirbt, haben einen eigenen Abschnitt, den letzten auf dieser Seite:",
      both: "Feed-Lizenzen und Beitragsquittungen haben einen eigenen Abschnitt, den letzten auf dieser Seite:"
    },
    state: "Zuletzt gemeldeter Zugang", credential: "Gespeicherter Zugangsschlüssel", present: "Vorhanden (ausgeblendet)", none: "Nicht verfügbar",
    until: "Updates autorisiert bis", attempt: "Letzter Updateversuch", refresh: "Letzte abgeschlossene Feed-Aktualisierung",
    source: "Stand der ausgewählten Quelle", selected: "Ausgewählter Korpus", activation: "Einmaliger Aktivierungsschlüssel",
    activationHelp: "Fügen Sie den einmaligen Schlüssel oder den Inhalt der JSON-Lizenzdatei vom Support ein. Nur der Schlüssel wird übermittelt. Innerhalb von sieben Tagen aktivieren.",
    invalidFile: "Diese Datei enthält keinen gültigen Aktivierungsschlüssel. Fügen Sie die ursprüngliche JSON-Datei oder den einmaligen Schlüssel vom Support ein.",
    activate: "Aktivieren und aktualisieren", refreshNow: "Jetzt aktualisieren", rotate: "Zugangsschlüssel erneuern", disconnect: "Lizenzierte Updates lokal stoppen",
    freshness: "Eine aktuelle Übertragung belegt nicht die Aktualität der Quelldaten. Unbekannte Anwendungen sind nicht sicher; gespeicherte Bewertungen bleiben nach Updateende nutzbar.",
    disclosure: "Die Aktivierung sendet nur den Aktivierungsschlüssel und die Protokoll-/Clientversion. Updates senden den Lizenzschlüssel (hier ausgeblendet), Versionen und den stabilen Kanal. Kein Inventar, keine Anzahlen, Freigabe-UUID oder MDM-Lizenz wird gesendet. Der Dienst sieht Netzwerk-Verbindungsmetadaten.",
    recovery: "Lokales Stoppen behält heruntergeladene Informationen und kündigt die Lizenz nicht. Bei verlorener Aktivierungs- oder Erneuerungsantwort kann eine neue Aktivierung durch den Support nötig sein.",
    loadFailed: "Der Zugang konnte nicht geladen werden. Neu laden oder Support kontaktieren.", failed: "Der Vorgang ist fehlgeschlagen. Erneut versuchen oder Support kontaktieren.",
    sentSince: "Seit der Stand oben gelesen wurde, hat „Jetzt senden“ auf dieser Seite einen Austausch gesendet oder auf einen keine lesbare Antwort erhalten, und ein Austausch kann einen anderen Korpus auswählen. Der hier gezeigte ausgewählte Korpus und der Stand seiner Quelle können noch die vorherigen sein. Laden Sie die Seite neu, um sie erneut zu lesen.",
    states: { not_activated: "Nicht aktiviert", paid: "Bezahlt", trial: "Testzeitraum", complimentary: "Kostenfrei", cancelled: "Gekündigt, Laufzeit besteht",
      grace: "Verlängerungsfrist", extended: "Manuelle Verlängerung", expired: "Abgelaufen", revoked: "Widerrufen",
      credential_invalid: "Zugangsschlüssel ungültig oder ersetzt", disconnected: "Lizenzierte Updates lokal gestoppt", unknown: "Unbekannt" },
    contribution: {
      title: "Community-Beitrag",
      description: "Ein zustimmender täglicher Austausch erwirbt eine Beitragsquittung, gültig für 30 Tage nach dem Upload, den der Dienst angenommen hat. Die Quittung bleibt verschlüsselt auf dieser Instanz und wird nie angezeigt.",
      receipt: "Beitragsquittung", held: "Vorhanden (nie angezeigt)", notHeld: "Nicht vorhanden", state: "Status",
      accepted: "Beitrag angenommen", lastFetched: "Zuletzt mit der Quittung abgerufen", nextFetch: "Nächster Abruf mit der Quittung",
      notYet: "Noch nicht", noneScheduled: "Keiner geplant",
      withdrawalRequested: "Zurückziehen angefordert", withdrawalAttempt: "Letzter Versuch zum Zurückziehen", withdrawnAt: "Zurückgezogen am",
      states: { none: "Noch keine Quittung", contributing: "Beitrag aktiv", idle: "Vorhanden, nicht in Gebrauch", lapsed: "Frist abgelaufen",
        withdrawal_pending: "Zurückziehen wartet auf den Dienst", withdrawn: "Zurückgezogen", ended: "Beendet", unknown: "Unbekannt" },
      explained: {
        none: "Der nächste zustimmende Austausch, den der Dienst annimmt, erwirbt eine, sofern der Dienst Quittungen ausstellt.",
        contributing: "Vom neuesten angenommenen Upload erworben. An einem Tag, an dem der Austausch den Korpus nicht bringt, holt die Quittung ihn ohne erneuten Upload.",
        idle: "Noch innerhalb ihrer 30 Tage, doch sie holt nichts, bis sich die oben genannte Einstellung ändert.",
        lapsed: "Ihre 30 Tage sind vorbei, daher holt sie nichts, bis ein angenommener Austausch eine neue erwirbt.",
        withdrawal_pending: "Die Freigabe wurde ausgeschaltet oder die Übermittlungsidentität zurückgesetzt. Die Quittung wird nicht mehr verwendet, und Uploads werden zurückgehalten, bis der Dienst das Zurückziehen bestätigt; es wird alle zehn Minuten wiederholt.",
        withdrawn: "Der Dienst erkennt die Quittungen, die diese Instanz erworben hat, nicht mehr an. Bei eingeschalteter Freigabe erwirbt der nächste angenommene Austausch eine neue.",
        ended: "Der Dienst erkennt die Quittung nicht mehr an: Ihre 30 Tage sind vorbei, oder der Dienst kannte sie nicht. Bei eingeschalteter Freigabe erwirbt der nächste angenommene Austausch eine neue.",
        unknown: "Der Status nennt einen Zustand, den diese Seite nicht kennt."
      },
      receiptsOff: "Quittungen sind in der Konfiguration dieser Instanz aus: Sie brauchen CONTRIBUTION_RECEIPTS, VULN_TENANT_SELECTION und VULN_RELEASE_RETENTION, alle auf true. Bis dahin holt diese Quittung nichts; ein wartendes Zurückziehen wird trotzdem abgeschlossen, und das Ausschalten der Freigabe zieht sie weiterhin zurück.",
      envOverride: "COMMUNITY_SHARING=false ist in der Umgebung gesetzt, daher holt diese Quittung nichts, bis die Einstellung entfernt ist.",
      disclosure: "Abruf und Zurückziehen mit der Quittung senden nur die Quittung und die Protokoll-/Clientversion: kein Inventar, keine Übermittlungsidentität, keinen bezahlten Zugangsschlüssel.",
      both: "Bezahlter Zugang und eine Beitragsquittung können gleichzeitig bestehen, und keiner schaltet den anderen ein oder aus: Die Aktivierung des bezahlten Zugangs ändert die Freigabe nie, das Ausschalten der Freigabe zieht die Quittung zurück und lässt den bezahlten Zugang bestehen, und das lokale Stoppen bezahlter Updates lässt die Quittung bestehen.",
      whichRefreshes: "Bestehen beide, halten beide den Korpus aktuell, jeder nach eigenem Zeitplan. Der bezahlte Zugang fragt einmal täglich mit seinem Zugangsschlüssel; der tägliche Austausch bringt den Korpus mit seinem Upload, und die Quittung fragt nur nach einem Austausch, der ihn nicht gebracht hat. Jeder wählt das Release aus, das er bringt, daher ist das zuletzt eingetroffene ausgewählt.",
      loadFailed: "Der Zustand der Beitragsquittung konnte nicht gelesen werden. Laden Sie die Seite neu; schlägt es weiter fehl, lesen Sie docker compose logs app."
    }
  },
  submissionCases: {
    title: "Abdeckungsanfragen und Zuordnungsmeldungen",
    description: "Fälle, die diese Organisation mit „Abdeckung anfragen“ oder „Falsche Zuordnung melden“ gesendet hat, neueste zuerst. Nur für diese Organisation: Nur ihre Administratoren sehen sie, und der Schlüssel, unter dem ein Fall reist, wird nie angezeigt.",
    notEnabled: "Neue Fälle können nicht gesendet werden, solange die v2-Vorschau (INTELLIGENCE_ACCESS) oder der Schalter für Einreichungen (INTELLIGENCE_SUBMISSIONS) hier ausgeschaltet ist. Diese Fälle lassen sich weiter abfragen und zurückziehen.",
    loading: "Fälle werden geladen…", empty: "Von dieser Organisation wurde noch keine Anfrage und keine Meldung gestellt.",
    loadFailed: "Die Fälle konnten nicht gelesen werden, und diese Instanz nannte keinen Grund. Laden Sie die Seite neu; schlägt es weiter fehl, lesen Sie docker compose logs app.",
    failed: "Die Anfrage ist fehlgeschlagen, und diese Instanz nannte keinen Grund. Versuchen Sie es erneut; schlägt es weiter fehl, lesen Sie docker compose logs app.",
    kinds: { coverage: "Abdeckungsanfrage", correction: "Meldung einer falschen Zuordnung" },
    states: { pending: "Noch nicht empfangen", received: "Empfangen", reviewing: "In Prüfung", needs_information: "Rückfrage offen",
      accepted: "Angenommen, noch nicht abgedeckt", published: "Veröffentlicht", declined: "Abgelehnt", withdrawn: "Zurückgezogen", expired: "Abgelaufen, vom Dienst gelöscht" },
    created: (date: string) => `Erstellt am ${date}`, release: "Im Release", coverage: "Was es abdeckt:",
    question: "Die prüfende Person fragt:", reason: "Abgelehnt, weil:", note: "Hinweis der prüfenden Person:",
    unconfirmed: (date: string) => `Hier zurückgezogen am ${date}: Text, URL und Kontakt sind aus dieser Instanz entfernt, und der Fall wird nie wieder gesendet, doch der Dienst hat das nicht bestätigt und hält sie womöglich noch. Ziehen Sie ihn erneut zurück.`,
    refresh: "Status abfragen", refreshIn: (seconds: number) => `Abfrage in ${seconds} s`,
    withdraw: "Zurückziehen", confirm: "Diesen Fall zurückziehen", cancel: "Abbrechen",
    withdrawConfirm: "Der Dienst löscht Text, URL und Kontakt dieses Falls sofort, und diese Instanz entfernt sie ebenfalls. Er bleibt als zurückgezogen aufgeführt."
  },
  system: {
    updateAvailable: (tag: string) => `LoonInspect ${tag} ist verfügbar`,
    updateAvailableUntagged: "Ein neueres Release von LoonInspect ist verfügbar",
    updateWhatChanged: "was sich geändert hat",
    updateHowTo: "so aktualisieren Sie",
    updateAppRelease: "Disk-Image und Änderungen",
    updateAppSteps: "LoonInspect beenden, das neuere Disk-Image öffnen, LoonInspect auf Applications ziehen und dann öffnen",
    checkForUpdates: "Nach Updates suchen …",
    updateIcon: (tag: string | null) =>
      `${tag ? `LoonInspect ${tag} ist verfügbar` : "Ein neueres Release von LoonInspect ist verfügbar"}: Nach Updates suchen …`,
    dismissUpdate: "Update-Hinweis ausblenden",
    sharing: {
      pageDescription:
        "Diese Einstellungen steuern Beiträge aus dem Community-Inventar. Ein freigegebener Austausch kann Sicherheitsinformationen liefern. Bezahlter Zugang ist, sofern aktiviert, unabhängig, hat einen eigenen Abschnitt am Ende dieser Seite und erfordert keine Inventarfreigabe.",
      envLocked:
        "COMMUNITY_SHARING=false ist in der Umgebung gesetzt — in der Datei .env neben docker-compose.yml. Solange es gesetzt ist, wird nichts geteilt, unabhängig von der Auswahl unten. Eine hier getroffene Wahl wird gespeichert und greift, sobald die Zeile entfernt und der Container neu gestartet wurde (docker compose up -d).",
      readOnlyRole:
        "Diese Einstellungen sind für Ihre Rolle schreibgeschützt. Was diese Instanz teilt, ist eine Einwilligungsentscheidung, die Administratoren vorbehalten ist; Sie können weiterhin genau sehen, was gesendet würde, und das Freigabeprotokoll herunterladen.",
      tierRecordedWhileOverridden: "Gespeichert, nicht aktiv: die Umgebungsvorgabe oben hat Vorrang, bis sie entfernt wird.",
      tierHeading: "Teilnahme",
      tierReveal: "Teilen und verbreitete Titel offenlegen (empfohlen)",
      tierRevealHelp:
        "Täglich pseudonyme Inventarschlüssel und Installationszahlen, dazu Ihre Einwilligung, Anfragen nach App-Namen im Klartext zu beantworten. Diese Anfragen sind pausiert: Dieser Build beantwortet keine, und eine gespeicherte Auswahl allein nimmt sie nie wieder auf. Schützen Sie interne Anwendungen durch Ausschlüsse.",
      tierKeys: "Nur Schlüssel teilen",
      tierKeysHelp:
        "Täglich pseudonyme Inventarschlüssel mit Installationszahlen. Anfragen nach App-Namen werden nie beantwortet — es wird ausschließlich Verbreitungssignal beigetragen.",
      tierOff: "Aus",
      tierOffHelp:
        "Stoppt Community-Inventarübertragungen. Bezahlter Zugang wird, sofern aktiviert, separat verwaltet, im letzten Abschnitt dieser Seite.",
      disclosureHeading: "Was geteilt wird",
      disclosureShared:
        "Täglich pro Tenant geteilt: Content-Hash-Schlüssel installierter Anwendungen mit Installationszahlen, Tupel aus OS-Version und Build, Tupel aus Hardware-Modell und Architektur, die pseudonyme Übermittlungs-ID unten und die Build-Version dieses Containers. Zahlen werden vor dem Versand über Geräte summiert — nie einzelne Gerätezeilen.",
      disclosureNever:
        "Nie geteilt: Gerätekennungen, Seriennummern, Hostnamen, Benutzernamen, Dateipfade, Extension Attributes, Verbindungs- oder Tenant-Namen, Konten, Zugangsdaten oder Audit-Historie. LoonSec speichert auf diesem Pfad keine Quell-IP-Adressen.",
      disclosureReveals:
        "Der Austausch sendet keine App-Namen. Anfragen nach Namen im Klartext sind pausiert, weil die vorgeschlagene Schwelle von fünf Beitragenden weder ein nachgewiesener Datenschutz noch ein Beleg unabhängiger Kunden ist, und dieser Build beantwortet auf keiner Stufe eine davon.",
      disclosurePseudonym:
        "Übermittlungen sind pseudonym, nicht anonym: Snapshots dieses Tenants sind über die Übermittlungs-ID miteinander verknüpfbar (so ersetzen erneute Übermittlungen ältere, statt doppelt gezählt zu werden). Die ID ist zufällig, an nichts gebunden und unten zurücksetzbar. Die Schlüssel sind ungesalzene Hashes, daher lässt sich ein App-Name, den jemand erraten kann (etwa der einer nach Ihrem Unternehmen benannten App), wieder zuordnen, und die Zahlen sind exakt, daher ergeben die OS-Zeilen zusammen die Größe Ihrer Flotte.",
      previewHeading: "Genau das, was gesendet würde",
      previewHelp:
        "Zeigt die wörtliche nächste Übertragung aus den Live-Daten dieser Instanz — über denselben Codepfad wie der tägliche Austausch.",
      previewButton: "Payload anzeigen",
      sendButton: "Jetzt senden",
      sendHelp:
        "„Jetzt senden“ führt den Austausch dieser Organisation sofort aus — über denselben Codepfad wie der tägliche — und zeigt statt der Vorschau die Zeile, die er ins Freigabeprotokoll geschrieben hat. Der tägliche Austausch behält seinen eigenen Zeitplan.",
      sending: "Wird gesendet…",
      sendingHelp:
        "Antwortet der Collector nicht, wiederholt der Austausch etwa 80 Sekunden lang, bevor er einen Fehlschlag verbucht.",
      sendBlockedEnv:
        "Solange COMMUNITY_SHARING=false gesetzt ist, kann nichts gesendet werden — der Hinweis oben auf dieser Seite nennt die Stelle.",
      sendBlockedOff: "Die Freigabe ist aus, daher gibt es nichts zu senden. Wählen Sie zuerst unter „Teilnahme“ eine Stufe.",
      sendRequestFailed:
        "Der Austausch konnte nicht gestartet werden. Laden Sie die Seite neu und versuchen Sie es erneut; schlägt es weiter fehl, nennt docker compose logs app den Grund.",
      sendOutcomeUnknown:
        "Es kam keine lesbare Antwort zurück, daher ist nicht bekannt, ob der Austausch gesendet wurde, und er läuft möglicherweise noch. „Herunterladen (NDJSON)“ unter „Freigabeprotokoll“ listet jeden Versuch mit Zeit, Auslöser (trigger), Ergebnis (outcome) und Fehler (error) auf. Eine Zeile allein bedeutet nicht, dass ein Upload versucht wurde: Ein Versuch, dessen payload null ist, endete vorher. Ein Austausch kann noch arbeiten, nachdem seine Zeile erschienen ist. Prüfen Sie docker compose logs app auf einen passenden Eintrag, falls es einen gibt.",
      sendWaitsExclusions: "„Jetzt senden“ wartet, bis die Ausschlüsse im Feld gespeichert sind, damit nichts gesendet wird, was sie abdecken.",
      sendWaitsStatus: "„Jetzt senden“ wartet, bis diese Seite bestätigt hat, was diese Instanz gespeichert hat.",
      sendWaitsUnanswered:
        "Diese Seite hat auf eine hier vorgenommene Änderung keine Antwort, daher kann diese Instanz sie noch ausführen und das hier Gezeigte überschreiben. „Jetzt senden“ bleibt aus, bis die Seite neu geladen wird. Warten Sie vor dem Neuladen einige Minuten, und prüfen Sie dann Stufe und Ausschlüsse, bevor Sie senden.",
      exclusionsUnsaved: "Diese Ausschlüsse sind nicht gespeichert und gelten daher noch nicht. Sie werden gespeichert, wenn Sie das Feld verlassen.",
      exclusionsSave: "Ausschlüsse speichern",
      statusUnconfirmed:
        "Diese Seite konnte nach der letzten Änderung oder dem letzten Austausch nicht lesen, was diese Instanz gespeichert hat. Die hier gezeigte Auswahl kann veraltet sein, und die Freigabe kann eingeschaltet sein. Lesen Sie den Stand erneut, oder wählen Sie eine Stufe, um ihn festzulegen.",
      statusReadAgain: "Erneut lesen",
      resultSent: (when: string, host: string) =>
        `Um ${when} an ${host} gesendet. Das ist die Zeile, die der Austausch ins Freigabeprotokoll geschrieben hat: Die Payload unten hat diese Instanz verlassen — keine Vorschau.`,
      resultFailed: (when: string, host: string) =>
        `Um ${when} fehlgeschlagen — ${host} hat nichts angenommen. Das ist die Zeile, die der Austausch ins Freigabeprotokoll geschrieben hat; die Payload unten ist das, was er zu senden versuchte.`,
      resultHeld: (when: string) =>
        `Nicht hochgeladen: Der Versuch um ${when} endete, bevor er einen Upload versuchte; der Grund steht unten. Er hat eine Zeile ohne Payload ins Freigabeprotokoll geschrieben.`,
      identityHeading: "Übermittlungsidentität",
      identityHelp:
        "Die Zufalls-ID, mit der LoonSec den vorherigen Snapshot dieses Tenants ersetzt, statt ihn doppelt zu zählen. Ein Zurücksetzen trennt die Verbindung zu allem zuvor Gesendeten.",
      resetUuid: "Zurücksetzen",
      excludeHeading: "Ausgeschlossene Bundle-IDs",
      excludeHelp:
        "Glob-Muster, eines pro Zeile. Passende Anwendungen gelangen nie in einen Snapshot — gefiltert vor der Aggregation, vor jeder serverseitigen Regel.",
      globMatches: (apps: number, devices: number) =>
        apps === 0 ? "trifft auf nichts in dieser Flotte zu" : `${apps} App${apps === 1 ? "" : "s"} auf ${devices} Mac${devices === 1 ? "" : "s"}`,
      caseMiss: (bundleId: string) => `${bundleId} wird nicht erfasst (Groß-/Kleinschreibung)`,
      moreCaseMisses: (count: number) => `… und ${count} weitere, ebenfalls nicht erfasst (Groß-/Kleinschreibung)`,
      moreGlobs: (count: number) =>
        count === 1
          ? "1 weiteres Muster im Feld wird hier nicht gezählt."
          : `${count} weitere Muster im Feld werden hier nicht gezählt.`,
      rankingStatusFailed: "Die Verfügbarkeit der KI-Sortierung konnte nicht geprüft werden. Seite neu laden; die Kandidatenliste ohne KI funktioniert weiterhin.",
      rankingButton: "Mit lokaler KI sortieren",
      rankingBusy: "Wird eingeordnet…",
      rankingEndpoint: "Lokaler Endpunkt",
      rankingDisclosure: "Sendet Kandidatenpräfixe, bis zu drei App-Namen und Bundle-IDs je Gruppe sowie App-/Geräteanzahlen an den ausgewählten lokalen Endpunkt. Maximal 12 Gruppen; lange Bezeichnungen werden gekürzt. Nur KI-Einschätzungen — jedes Muster vor dem Hinzufügen prüfen. Die Sortierung speichert nichts.",
      rankingLocalRequired: "Die KI-Sortierung benötigt einen lokalen Apple-Foundation-Models- oder OpenAI-kompatiblen Endpunkt. Unter Einstellungen › KI speichern; gehostete Endpunkte dürfen diese Kandidaten nicht erhalten.",
      rankingFailed: "Die Sortierung ist fehlgeschlagen. Erneut versuchen oder die Kandidatenliste verwenden; gespeicherte Ausschlüsse bleiben unverändert.",
      rankingResult: (model: string, destination: string) => `KI-Einschätzungen von ${model} · ${destination}. Vermutlich interne Gruppen zuerst; alle Kandidaten bleiben verfügbar.`,
      rankingLabels: { likely_in_house: "KI-Einschätzung: vermutlich intern", uncertain: "KI-Einschätzung: unklar", likely_public: "KI-Einschätzung: vermutlich öffentliche Software" },
      candidatesHeading: "Kandidaten",
      candidatesHelp:
        "Titel, die keine öffentliche Quelle auf diesem Container kennt: kein Jamf-Patch-Titel passt auf einen ihrer Builds, und die Schwachstellen-Bibliothek nennt keinen von ihnen. Unbekannt heißt nicht Ihre — der lange Schwanz einer Flotte ist meist öffentliche Software, von der der Katalog nie gehört hat. Lesen Sie dies als Vorauswahl, nicht als Antwort. Nichts wird ausgeschlossen, bevor Sie ein Muster hinzufügen und es gespeichert ist.",
      candidatesNone: (catalog: number, library: number) =>
        catalog === 0
          ? `Nichts vorzuschlagen, und wenig, woraus sich etwas vorschlagen ließe: dieser Container hat 0 Jamf-Patch-Titel synchronisiert, sodass hier nur die ${library} Titel der Schwachstellen-Bibliothek einen Titel bekannt machen können. Eine leere Liste bei diesen Zahlen heißt, dass noch kein Anwendungsinventar erhoben wurde oder dass die erfassten Anwendungen keine Bundle-ID tragen — erfassen Sie eine Verbindung, siehe troubleshooting.md §6 Schritt 4.`
          : `Keine Kandidaten: jeder Titel dieser Flotte mit einer Bundle-ID ist hier einer öffentlichen Quelle bekannt, geprüft gegen ${catalog} Jamf-Patch-Titel und ${library} Titel der Schwachstellen-Bibliothek.`,
      candidatesLoading: "Es wird gezählt, was jedes Muster trifft …",
      candidatesFailed:
        "Trefferzahlen und Kandidaten konnten nicht geladen werden; hier wird also nichts über diese Flotte ausgesagt — das Feld oben speichert weiterhin. Prüfen Sie docker compose logs app und laden Sie die Seite neu.",
      candidateRow: (name: string, bundleId: string, devices: number) =>
        `${name} — ${bundleId} — ${devices} Mac${devices === 1 ? "" : "s"} — keine öffentliche Quelle hier kennt sie`,
      groupSummary: (apps: number, devices: number) =>
        `${apps} unbekannte${apps === 1 ? "r" : ""} Titel auf ${devices} Mac${devices === 1 ? "" : "s"}`,
      groupCovered: "bereits durch ein Muster im Feld abgedeckt",
      addGlob: (glob: string) => `${glob} hinzufügen`,
      moreGroups: (count: number) =>
        count === 1 ? "1 weiteres Präfix wird nicht angezeigt." : `${count} weitere Präfixe werden nicht angezeigt.`,
      lastExchange: "Letzter Austausch",
      neverExchanged: "nie — bisher wurde kein Austausch aufgezeichnet",
      outcomeSent: "gesendet",
      outcomeFailed: "fehlgeschlagen",
      skippedEnv: (when: string) =>
        `${when} — übersprungen. COMMUNITY_SHARING=false ist gesetzt, daher lief der tägliche Austausch und sendete nichts. Das wiederholt sich täglich, bis die Vorgabe entfernt wird.`,
      revealsShed: "Reveals verworfen — der Server lehnte die vollständige Übermittlung ab und nahm einen Wiederholungsversuch ohne Reveals an",
      promotionsShed: "Hochgestufte Anwendungen verworfen: Der Server lehnte die vollständige Übermittlung ab und nahm einen Wiederholungsversuch ohne deren Namen an",
      promotions: {
        heading: "Hochgestufte Anwendungen",
        description:
          "Der Dienst erfährt den Namen einer Anwendung erst, wenn fünf Organisationen sie gemeldet haben, und diese Regel ist pausiert. Das Hochstufen einer Anwendung sendet ihren Namen, ihre Bundle-ID und ihre Versionen im Klartext mit jedem Austausch, neben den bereits gesendeten Hashes, damit ihre Schwachstellenabdeckung nicht auf andere Organisationen warten muss. Nur was Sie hier hochstufen, wird mit Namen gesendet.",
        whatLeaves:
          "Für jede hochgestufte Anwendung: ihr Name, ihre Bundle-ID und jede installierte Version mit ihrer Installationsanzahl. Niemals ein Gerätename, eine Seriennummer, ein Benutzer oder ein Pfad. Die Vorschau oben zeigt die genauen Zeilen.",
        paused: {
          flag_off:
            "Das Hochstufen ist unter Einstellungen › Feature-Flags ausgeschaltet, daher wird nichts von unten mit Namen gesendet. Eine Hochstufung kann weiterhin zurückgezogen werden.",
          env_disabled:
            "COMMUNITY_SHARING=false ist gesetzt, daher verlässt kein Austausch diese Instanz und nichts von unten wird gesendet.",
          sharing_off:
            "Die Freigabe ist für diese Organisation aus, daher wird kein Austausch gesendet und nichts von unten verlässt die Instanz. Wählen Sie unter Teilnahme eine Stufe, um sie zu senden."
        },
        none: "Keine Anwendung ist hochgestuft.",
        columnApp: "Anwendung",
        columnBundle: "Bundle-ID",
        columnInstalled: "Installiert auf",
        columnVersions: "Versionen",
        columnState: "Nächster Austausch",
        columnPromoted: "Hochgestuft",
        devices: (count: number) => (count === 1 ? "1 Mac" : `${count} Macs`),
        stateSending: "Mit Namen gesendet",
        statePaused: "Nicht gesendet",
        heldExcluded: (pattern: string) => `Zurückgehalten: entspricht dem ausgeschlossenen Muster ${pattern}`,
        heldNotInstalled: "Zurückgehalten: derzeit auf keinem Mac installiert",
        promotedBy: (when: string, who: string | null) => (who ? `${when} von ${who}` : when),
        withdraw: "Zurückziehen",
        withdrawFailed: "Die Hochstufung konnte nicht zurückgezogen werden. Prüfen Sie Ihre Berechtigungen und versuchen Sie es erneut.",
        pickerHeading: "Eine Anwendung hochstufen",
        pickerHelp:
          "Installierte Anwendungen mit Bundle-ID, zuerst die, die keine öffentliche Quelle auf dieser Instanz kennt. Mit der Suche finden Sie jede andere.",
        searchLabel: "Installierte Anwendungen durchsuchen",
        searchPlaceholder: "Name oder Bundle-ID",
        search: "Suchen",
        unknownTag: "Keiner öffentlichen Quelle bekannt",
        knownTag: "Einer öffentlichen Quelle bekannt",
        excludedTag: (pattern: string) => `Ausgeschlossen durch ${pattern}`,
        promote: "Hochstufen",
        promoteFailed: "Die Anwendung konnte nicht hochgestuft werden. Prüfen Sie Ihre Berechtigungen und versuchen Sie es erneut.",
        noCandidates: "Keine installierte Anwendung passt.",
        moreCandidates: (count: number) =>
          count === 1
            ? "1 weitere Anwendung wird nicht angezeigt. Mit der Suche finden Sie sie."
            : `${count} weitere Anwendungen werden nicht angezeigt. Mit der Suche finden Sie eine.`,
        limit: (count: number, limit: number) => `${count} von ${limit} hochgestuft.`,
        readOnly: "Hochstufen und Zurückziehen erfordern die Berechtigung zum Schreiben von Systemeinstellungen.",
        loadFailed: "Hochgestufte Anwendungen konnten nicht geladen werden."
      },
      logHeading: "Freigabeprotokoll",
      logHelp: "Jeder Austauschversuch mit der wörtlichen Payload, die der Lauf zusammengestellt hat — byte-genaue Historie dessen, was diese Instanz verlassen hat. Ein Versuch, dessen payload null ist, hat nichts hochgeladen: outcome und error sagen, was ihn aufgehalten hat. Eine mit revealsShed markierte Zeile hat alles aus ihrer Payload gesendet außer den Reveals. Eine Zeile mit tier ai ist ein KI-Aufruf und nennt die Funktion, das angefragte Modell und die Felder, die die Instanz verlassen haben, nie deren Inhalt; nennt sie Felder, aber kein Modell, wurde sie geschrieben, bevor das Modell erfasst wurde. 90 Tage aufbewahrt.",
      downloadLog: "Herunterladen (NDJSON)",
      loadFailed: "Datenfreigabe-Einstellungen konnten nicht geladen werden.",
      saveFailed: "Speichern fehlgeschlagen. Berechtigungen prüfen und erneut versuchen."
    }
  },
  common: {
    copyFailed: "Der Browser konnte diesen Wert nicht kopieren. Markieren und kopieren Sie den Text von Hand.",
    actingTenant: "Handelt für Mandant",
    switchTenantFailed: "Mandant konnte nicht gewechselt werden. Dieses Konto hat dort womöglich keine Mitgliedschaft mehr.",
    darkMode: "Dunkelmodus",
    lightMode: "Hellmodus",
    language: "Sprache",
    sidebar: "Seitenleiste",
    sidebarExpanded: "Symbole + Text",
    sidebarCollapsed: "Nur Symbole",
    sidebarHidden: "Ausgeblendet",
    menu: "Navigation",
    openMenu: "Navigation öffnen",
    closeMenu: "Navigation schließen",
    computersOnlyScope: "Nur Computer — mobile Geräte werden nicht erfasst.",
    opensInNewTab: "(wird in einem neuen Tab geöffnet)"
  },
  auth: {
    brandWelcome: "Ihre Flotte hat eine Geschichte.",
    brandDescription: "Machen Sie dort weiter, wo Sie aufgehört haben. Sehen Sie, was sich auf Ihren verwalteten Macs geändert hat.",
    versionLabel: "Version",
    loading: "Wird geladen…",
    loginTitle: "Anmelden",
    loginDescription: "Melden Sie sich bei Ihrer LoonInspect-Instanz an.",
    email: "E-Mail",
    password: "Passwort",
    signIn: "Anmelden",
    signingIn: "Anmeldung läuft…",
    signOut: "Abmelden",
    signOutUnconfirmed:
      "Der Server hat die Abmeldung nicht bestätigt. Dieser Browser ist daher möglicherweise noch angemeldet, auch nachdem Sie ihn geschlossen haben. Melden Sie sich erneut ab. Schlägt das weiter fehl, löschen Sie in den Einstellungen des Browsers die Cookies dieser Website.",
    signOutAgain: "Erneut abmelden",
    signingOut: "Abmeldung läuft…",
    invalidCredentials: "E-Mail oder Passwort ist ungültig.",
    lockedOut: "Zu viele Fehlversuche. Warten Sie einige Minuten und versuchen Sie es erneut.",
    genericError: "Etwas ist schiefgelaufen. Bitte versuchen Sie es erneut.",
    codeLabel: "Sechsstelliger Code",
    codeHelp: "Aus dem Eintrag „LoonInspect“ in Ihrer Authenticator-App.",
    recoveryCodeLabel: "Wiederherstellungscode",
    recoveryCodeHelp:
      "Einer der Codes, die bei der Einrichtung der Authenticator-App einmalig angezeigt wurden. Jeder funktioniert nur einmal.",
    useRecoveryCode: "Stattdessen einen Wiederherstellungscode verwenden",
    useAuthenticatorCode: "Stattdessen die Authenticator-App verwenden",
    startOver: "Von vorn beginnen",
    passkeys: {
      or: "oder",
      signIn: "Mit einem Passkey anmelden",
      waiting: "Warten auf Ihren Passkey…",
      cancelledSignIn:
        "Die Passkey-Anfrage wurde abgebrochen oder ist abgelaufen, oder dieser Browser hat keinen Passkey für diese Adresse. Wählen Sie „Mit einem Passkey anmelden“, um es erneut zu versuchen, oder verwenden Sie Ihr Passwort.",
      cancelledAdd: "Es wurde kein Passkey erstellt: Die Anfrage wurde abgebrochen oder ist abgelaufen. Wählen Sie „Passkey hinzufügen“, um es erneut zu versuchen.",
      alreadyOnDevice:
        "Dieses Gerät oder dieser Passwortmanager hat für dieses Konto an dieser Adresse bereits einen Passkey. Verwenden Sie diesen, oder fügen Sie einen Passkey von einem anderen Gerät hinzu.",
      refusedHere: (origin: string) =>
        `Dieser Browser hat einen Passkey unter ${origin} abgelehnt. Bei HTTPS ist die übliche Ursache ein Zertifikat, dem dieser Browser nicht vertraut, etwa das von TLS_MODE=self-signed erzeugte: Öffnen Sie LoonInspect unter einer Adresse, deren Zertifikat er vertraut.`,
      unsupported: "Dieser Browser hat hier keinen Passkey und keinen Sicherheitsschlüssel, den er verwenden kann. Verwenden Sie Ihr Passwort oder einen aktuellen Browser.",
      browserFailed:
        "Die Passkey-Anfrage ist in diesem Browser fehlgeschlagen, bevor LoonInspect eine Antwort erhielt. Laden Sie die Seite neu und versuchen Sie es erneut, oder verwenden Sie Ihr Passwort.",
      lockedOut: "Zu viele Fehlversuche. Warten Sie einige Minuten und versuchen Sie es erneut.",
      unreachable: "Die Antwort von LoonInspect kam nicht an oder war nicht lesbar. Laden Sie die Seite neu und versuchen Sie es erneut."
    },
    setupTitle: "LoonInspect einrichten",
    setupDescription: "Erstellen Sie das erste Administratorkonto für diese Instanz.",
    claimToken: "Freischaltcode",
    claimTokenHelp: "Wird beim Start in die Container-Logs geschrieben. Abrufen mit:",
    displayName: "Anzeigename",
    passwordHelp: "Mindestens 12 Zeichen. Keine weiteren Zusammensetzungsregeln.",
    createAdmin: "Administrator erstellen",
    creating: "Wird erstellt…",
    invalidClaimToken: "Dieser Freischaltcode ist ungültig.",
    sharingChoice:
      "Pseudonyme App-, OS- und Hardware-Verbreitung zu den Community-Patch- und Schwachstellen-Feeds beitragen: Content-Hashes mit Installationszahlen, über Geräte summiert, nie Gerätekennungen oder Benutzernamen. Jederzeit einsehbar unter Einstellungen \u2192 Datenfreigabe.",
    sharingChoiceDetail:
      "Pseudonym, nicht anonym: Die Hashes sind ungesalzen, daher lässt sich ein App-Name, den jemand erraten kann (etwa der einer nach Ihrem Unternehmen benannten App), wieder zuordnen, und die Zahlen sind exakt, daher ergeben die OS-Zeilen zusammen die Größe Ihrer Flotte.",
    setupAlreadyDone: "Diese Instanz wurde bereits eingerichtet. Bitte melden Sie sich an.",
    passwordTooShort: "Das Passwort muss mindestens 12 Zeichen lang sein.",
    validationFailed:
      "Einige dieser Angaben wurden nicht akzeptiert. Bitte prüfen Sie das Formular und versuchen Sie es erneut.",
    loginSupportTitle: "Sie können sich nicht anmelden?",
    loginSupportBody:
      "Eine Administratorin oder ein Administrator dieser Instanz kann ein Passwort zurücksetzen oder ein Konto prüfen — das ist der schnellste Weg. Wirkt die Instanz selbst fehlerhaft und nicht nur Ihr Konto, stehen beide Support-Kanäle allen offen.",
    loginSupportWarning:
      "Keiner von beiden ist vertraulich: Fügen Sie dort niemals ein Passwort, ein Token oder einen Sicherheitsfund ein.",
    loginSupportGithub: "Issue auf GitHub anlegen",
    loginSupportSlack: (channel: string) => `In ${channel} auf MacAdmins Slack fragen`,
    noAccessTitle: "Sie haben keinen Zugriff auf diese Seite",
    noAccessDescription:
      "Die Rolle Ihres Kontos umfasst keine Berechtigung für diesen Bereich. Wenden Sie sich an eine Administratorin oder einen Administrator, falls Sie ihn benötigen."
  },
  updateCheckNotice: {
    setup:
      "Diese Instanz fragt etwa einmal am Tag den Update-Dienst von LoonSec, ob es ein neueres Release gibt, und wird dadurch als laufende Instanz gezählt, nach Release, Art und Einrichtungsstand, ohne Kennung und ohne Inventar; unter Einstellungen › Support › Updates steht genau, was gesendet wird und wie man es abschaltet.",
    label: "Die Update-Prüfung fragt jetzt LoonSec",
    asks: "Etwa einmal am Tag fragt diese Instanz jetzt den Update-Dienst von LoonSec, ob es ein neueres Release gibt, und sendet dabei ihr Release, die Art der Installation, wie weit die Einrichtung ist, und die Tagesnummer ihrer letzten beantworteten Prüfung, ohne Kennung der Instanz und ohne Inventar; LoonSec zählt daraus die laufenden Instanzen.",
    updates: "Einstellungen › Support › Updates",
    shows: {
      container:
        " zeigt diese Anfrage im Wortlaut, und UPDATE_CHECK=false in .env, mit docker compose up -d übernommen, schaltet die Prüfung ab (eine UPDATE_CHECK_URL, die GitHub nennt, behält den Hinweis auf neue Releases und wird nicht gezählt).",
      "mac-app": " zeigt diese Anfrage im Wortlaut, und LoonInspect › Check for Updates Daily schaltet die Prüfung ab."
    },
    dismiss: "Für alle ausblenden",
    dismissing: "Wird ausgeblendet…",
    refused:
      "Nicht ausgeblendet: Diese Instanz hat es abgelehnt, weil dieses Konto die Berechtigung, Systemeinstellungen zu ändern, nicht mehr hat. Laden Sie die Seite neu, um zu sehen, was es jetzt hat; eine Administratorin oder ein Administrator mit dieser Berechtigung kann den Hinweis ausblenden.",
    failed: (status: number) =>
      `Nicht ausgeblendet: Diese Instanz hat mit einem Fehler geantwortet (HTTP ${status}). Versuchen Sie es erneut; schlägt es wieder fehl, steht der Grund im Container-Log (docker compose logs app, in LoonInspect.app logs/backend.log).`,
    unreachable:
      "Nicht ausgeblendet: Von dieser Instanz kam keine Antwort, die diese Seite lesen konnte. Prüfen Sie, ob LoonInspect läuft und dieser Browser es noch erreicht, und versuchen Sie es dann erneut."
  },
  flagGate: {
    checking: "Es wird geprüft, welche Funktionen aktiv sind…",
    unreadableTitle: "Dieser Bereich konnte nicht geprüft werden",
    unreadableDescription:
      "Die Feature-Flags konnten nicht gelesen werden; ob dieser Bereich aktiv ist, ist daher unbekannt — und unbekannt ist nicht dasselbe wie aus. Laden Sie die Seite neu; tritt es weiterhin auf, antwortet diese Instanz oder ihre Datenbank nicht, und unter Einstellungen › Support steht, wo Sie das melden.",
    featureFlagsLink: "Einstellungen › Feature-Flags öffnen",
    areas: {
      ai_features: {
        offTitle: "KI-Funktionen sind aus",
        offDescription:
          "KI-Funktionen sind aus. Eine Administratorin oder ein Administrator schaltet sie unter Einstellungen › Feature-Flags ein."
      },
      fleet_maintained_apps: {
        offTitle: "Der Fleet-Katalog ist aus",
        offDescription:
          "Der Fleet-Katalog ist für diese Organisation aus; Fleets Repository wird in ihrem Namen nicht gelesen. Eine Administratorin oder ein Administrator schaltet ihn unter Einstellungen › Feature-Flags ein."
      },
      agent: {
        offTitle: "Fragen ist aus",
        offDescription: askGerman.refusals.agent_off
      }
    }
  },
  errors: {
    notFoundTitle: "Diese Seite gibt es nicht",
    notFoundDescription:
      "Unter dieser Adresse liefert LoonInspect nichts aus. Vermutlich ein Tippfehler oder ein Link aus einem älteren Build.",
    notFoundPathLabel: "Angeforderte Adresse",
    backToOverview: "Zurück zur Übersicht",
    crashTitle: "Diese Ansicht konnte nicht dargestellt werden",
    crashDescription:
      "Beim Aufbau der Seite ist ein Fehler aufgetreten. Ihre Sitzung ist davon unberührt und es wurden keine Daten geändert — laden Sie die Seite neu oder kehren Sie zur Übersicht zurück.",
    crashDetailNote:
      "Die technischen Details stehen in der Browser-Konsole. Sie werden hier bewusst nicht angezeigt: Ein Render-Fehler kann Fragmente der Daten dieser Instanz enthalten.",
    reload: "Seite neu laden"
  },
  attributeHistory: {
    changes: (day: string) => "Änderungen am " + day + " (UTC)",
    scale: (n: number) => "Skala: 0–" + n + " Zählungen",
    title: "Täglicher Attributverlauf", period: "Zeitraum", days: (n: number) => n + " Tage", table: "Tabelle der Tageswerte",
    day: "UTC-Tag", devices: "Anwesende Macs", other: "Weitere Werte",
    groupCoverage: (date: string) => "Gruppeninventar ab " + date + " (UTC). Änderungen zeigt erfasste Ein- und Austritte.",
    coverage: (date: string) => "Das aufbewahrte Änderungsprotokoll beginnt am " + date + " (UTC).",
    counts: "Die Tagesendwerte berücksichtigen den aktuellen Gerätefilter und die erfasste Anwesenheit jedes Macs. Ein Mac mit mehreren Werten kann in mehreren Segmenten zählen.",
    not_chartable: "Für dieses Attribut gibt es kein Verlaufsdiagramm. Einzelwerte stehen in der Gerätetabelle.",
    not_tracked: "Die Änderungsverfolgung ist für dieses Attribut deaktiviert. Prüfen Sie die Einstellungen zur Änderungsverfolgung.",
    muted: "Die Verfolgung ist stummgeschaltet. Prüfen Sie die Stummschaltung.",
    too_many_values: "Das Diagramm zeigt die zwölf häufigsten Werte nach Gerätetagen. Macs mit übrigen Antworten stehen unter Weitere Werte.",
    no_changes_recorded: "Für diese Auswahl wurden im verfügbaren Zeitraum keine Änderungen erfasst. Wählen Sie einen längeren Zeitraum oder prüfen Sie die Änderungsverfolgung.",
    failed: "Der Verlauf konnte nicht geladen werden. Prüfen Sie den Gerätefilter und laden Sie die Seite neu.",
  },
  attributeDetail: {
    showScript: "Aktuelles Skript anzeigen",
    hideScript: "Skript ausblenden",
    scriptPermission: "Ein Lauf mit Erweiterungsattributen erfasst das aktuelle Skript. Konten mit Bearbeitungsrechten für Verbindungen können es lesen.",
    emptyScript: "Das aktuelle Skript ist leer.",
    scriptFailed: "Das aktuelle Skript konnte nicht geladen werden. Prüfen Sie Verbindungsrechte, EA-Erfassung und Quarantäne.",

    definition: "Definition", description: "Beschreibung", reason: "Begründung", input: "Eingabetyp", choices: "Menüoptionen", enabled: "Aktiviert", definitionFailed: "Definition konnte nicht geladen werden. Laden Sie die Seite neu und prüfen Sie Verbindung und Sammlungsquarantäne.",
    inputs: {"SCRIPT": "Skript", "POPUP": "Einblendmenü", "TEXT": "Textfeld", "LDAP": "Verzeichniszuordnung", "DIRECTORY_SERVICE_ATTRIBUTE_MAPPING": "Verzeichniszuordnung"} as Record<string, string>,
    reasons: {
      "A rename is worth a line; it is not a security signal.": "Eine Umbenennung ist dokumentierenswert, hat aber keine Sicherheitsbedeutung.",
      "Never changes on a real device.": "Bleibt auf einem physischen Gerät unverändert.",
      "Asset metadata edited in Jamf, not device state.": "In Jamf gepflegte Inventardaten.",
      "A device leaving management is the first thing to know.": "Das Ende der Geräteverwaltung erfordert sofortige Aufmerksamkeit.",
      "Supervision governs which MDM commands are possible.": "Die Betreuung bestimmt, welche MDM-Befehle verfügbar sind.",
      "Losing MDM capability means losing control.": "Ohne MDM-Fähigkeit lässt sich das Gerät nicht mehr steuern.",
      "A new enrollment date is a re-enrollment event.": "Ein neues Registrierungsdatum zeigt eine erneute Registrierung an.",
      "Moves on renewal; informational.": "Ändert sich bei der Verlängerung und dient zur Information.",
      "Set once; a change would be a duplicate record.": "Wird einmal gesetzt. Eine Änderung deutet auf einen doppelten Datensatz hin.",
      "Jamf infrastructure assignment, not device state.": "Zuweisung zur Jamf-Infrastruktur.",
      "How the device was enrolled changes only on re-enrollment.": "Die Registrierungsmethode ändert sich nur bei erneuter Registrierung.",
      "PreStage vs user-initiated is a posture fact.": "PreStage und benutzerinitiierte Registrierung unterscheiden sich in ihren Sicherheitsmerkmalen.",
      "Moving sites changes who administers the device.": "Ein Standortwechsel ändert die Zuständigkeit für das Gerät.",
      "User sign-in state; privacy-adjacent, low value.": "Der Anmeldestatus betrifft die Privatsphäre und hat wenig Aussagekraft.",
      "ADE status is the strongest enrollment guarantee.": "ADE bietet die stärkste Gewähr für eine verwaltete Registrierung.",
      "Without UAMDM, kernel and system extensions cannot be managed.": "Ohne benutzergenehmigtes MDM lassen sich Kernel- und Systemerweiterungen nicht verwalten.",
      "DDM on/off changes how configuration is enforced.": "DDM bestimmt, wie die Konfiguration durchgesetzt wird.",
      "A new management id is a new enrollment.": "Eine neue Verwaltungs-ID steht für eine neue Registrierung.",
      "Changes fleet-wide on every Jamf release; better as a fleet finding.": "Ändert sich bei jedem Jamf-Release flottenweit und lässt sich auf Flottenebene besser beurteilen.",
      "Hardware identity; a change means a different machine.": "Identifiziert die Hardware. Eine Änderung weist auf ein anderes Gerät hin.",
      "Hardware identity.": "Identifiziert die Hardware.",
      "Lineage key; a change under one Jamf id is an anomaly or a re-flash.": "Identifiziert das Gerät über die Zeit. Eine Änderung unter derselben Jamf-ID ist ungewöhnlich oder folgt einer Neuprogrammierung.",
      "Hardware identity detail; rare.": "Hardwaremerkmal, das sich selten ändert.",
      "Reported as 0 on Apple silicon; noise.": "Apple Silicon meldet hier üblicherweise null.",
      "Which interface is primary.": "Zeigt die primäre Netzwerkschnittstelle.",
      "Primary hardware MAC; a change is a board or identity event.": "Eine geänderte primäre MAC-Adresse weist auf einen Platinen- oder Identitätswechsel hin.",
      "Docks and adapters come and go.": "Dockingstationen und Adapter werden angeschlossen und entfernt.",
      "A hardware change; rare and worth knowing.": "Eine seltene, relevante Hardwareänderung.",
      "Static.": "Bleibt unverändert.",
      "Firmware detail that moves with OS updates.": "Firmwaremerkmal, das sich mit Betriebssystemupdates ändert.",
      "Moves with every OS update; the OS version already says so.": "Ändert sich mit jedem Betriebssystemupdate und ist bereits an der Betriebssystemversion erkennbar.",
      "Lineage key; board-derived and immutable for the board.": "Von der Hauptplatine abgeleitete, für deren Lebensdauer feste Kennung.",
      "macOS; a change would be notable.": "Auf diesen Geräten läuft macOS. Ein Wechsel wäre bemerkenswert.",
      "Patch state. The single most-asked change.": "Zeigt den Patchstand und gehört zu den am häufigsten erfragten Änderungen.",
      "Distinguishes builds within a version, including betas.": "Unterscheidet Builds derselben Version einschließlich Betaversionen.",
      "Rapid/supplemental patch state.": "Stand schneller oder ergänzender Sicherheitsupdates.",
      "Security patch state.": "Stand der Sicherheitsupdates.",
      "Bound or unbound changes who can sign in.": "Die Verzeichnisbindung bestimmt, wer sich anmelden kann.",
      "Disk encryption posture.": "Status der Festplattenverschlüsselung.",
      "Static model code.": "Fester Modellcode.",
      "Reassignment is an operational event.": "Eine Neuzuweisung ist für den Betrieb relevant.",
      "HR detail; churns with directory syncs.": "Personaldaten können sich bei der Verzeichnissynchronisierung ändern.",
      "Organisational move.": "Wechsel der Organisationseinheit.",
      "Location move.": "Standortwechsel.",
      "Location detail.": "Detail zum Standort.",
      "Procurement metadata.": "Beschaffungsdaten.",
      "Core OS protection.": "Grundlegender Schutz des Betriebssystems.",
      "What may launch.": "Bestimmt, welche Programme starten dürfen.",
      "Updates fleet-wide weekly; an out-of-date finding is the useful signal.": "Wird flottenweit wöchentlich aktualisiert. Relevant sind veraltete Versionen.",
      "Auto-login bypasses authentication at boot.": "Die automatische Anmeldung umgeht die Authentifizierung beim Start.",
      "Remote access surface.": "Angriffsfläche durch Fernzugriff.",
      "Theft protection.": "Diebstahlschutz.",
      "Recovery-mode protection.": "Schutz des Wiederherstellungsmodus.",
      "Network exposure.": "Erreichbarkeit über das Netzwerk.",
      "Boot chain integrity.": "Integrität der Startkette.",
      "Whether external media can boot the Mac.": "Bestimmt, ob der Mac von externen Medien starten kann.",
      "Secure-token escrow.": "Hinterlegung des Sicherheitstokens.",
      "A failed attestation is a tamper signal.": "Eine fehlgeschlagene Attestierung kann auf Manipulation hindeuten.",
      "Which volume is the boot partition.": "Kennzeichnet das Startvolume.",
      "Encryption state of the boot volume.": "Verschlüsselungsstatus des Startvolumes.",
      "Whether the escrowed key still works.": "Zeigt, ob der hinterlegte Schlüssel noch funktioniert.",
      "Escrow posture.": "Status der Schlüsselhinterlegung.",
      "Which policy applies.": "Zeigt die geltende Richtlinie.",
      "Who can unlock the disk.": "Zeigt, wer die Festplatte entsperren kann.",
      "Informational.": "Dient zur Information."
} as Record<string, string>,
    unique: "Bei Kennungen und persönlichen Attributen erscheinen die Werte nur pro Gerät.", empty: "Kein Mac entspricht diesem Filter.",
    noValue: "Kein Wert", notReported: "Nicht gemeldet", multi: "Ein Mac mit zwei Werten wird bei beiden gezählt.",
    other: (n: number) => "Weitere (" + n + " Werte)", unparsed: "Nicht auswertbar", noExact: "Diese Anzahl lässt sich mit diesem Filter nicht exakt auswählen.",
    departed: "Diese Definition ist entfallen. Prüfen Sie ihre Verbindung.", breakdown: "Wertverteilung",
    off: "Wertdiagramme sind deaktiviert. Bitten Sie einen Administrator, die Diagrammfreigabe für diese Definition und Verbindung zu prüfen.",
    unavailable: "Attribut nicht verfügbar. Prüfen Sie Schlüssel, Verbindung und Quarantäne der Sammlung.",
    failed: "Wertverteilung konnte nicht geladen werden. Prüfen Sie den Gerätefilter und laden Sie die Seite neu.", pie: "Kreisdiagramm anzeigen", bars: "Balken anzeigen",
    range: (from: string | number, to: string | number) => String(from) + " – " + to,
  },
  attributes: {
    fieldLabels: {
      "field:general.name": "Rechnername",
      "field:general.platform": "Plattform",
      "field:general.barcode1": "Barcode 1",
      "field:general.barcode2": "Barcode 2",
      "field:general.assetTag": "Inventarnummer",
      "field:general.distributionPoint": "Verteilungspunkt",
      "field:general.enrollmentMethod.id": "Registrierungsmethode",
      "field:general.enrollmentMethod.objectType": "Typ der Registrierungsmethode",
      "field:general.site.id": "Standort",
      "field:general.managementId": "Verwaltungs-ID",
      "field:general.jamfBinaryVersion": "Jamf-Binärversion",
      "field:general.remoteManagement.managed": "Verwaltet",
      "field:general.supervised": "Beaufsichtigt",
      "field:general.mdmCapable.capable": "MDM-fähig",
      "field:general.itunesStoreAccountActive": "App-Store-Konto aktiv",
      "field:general.enrolledViaAutomatedDeviceEnrollment": "Automatische Geräteregistrierung",
      "field:general.userApprovedMdm": "Vom Benutzer genehmigtes MDM",
      "field:general.declarativeDeviceManagementEnabled": "Deklarative Geräteverwaltung",
      "field:general.lastEnrolledDate": "Letzte Registrierung",
      "field:general.mdmProfileExpiration": "Ablauf des MDM-Profils",
      "field:general.initialEntryDate": "Erster Eintrag",
      "field:hardware.make": "Hersteller",
      "field:hardware.model": "Modell",
      "field:hardware.modelIdentifier": "Modellkennung",
      "field:hardware.serialNumber": "Seriennummer",
      "field:hardware.processorType": "Prozessortyp",
      "field:hardware.processorArchitecture": "Prozessorarchitektur",
      "field:hardware.networkAdapterType": "Primärer Netzwerkadapter",
      "field:hardware.macAddress": "MAC-Adresse",
      "field:hardware.altNetworkAdapterType": "Alternativer Netzwerkadapter",
      "field:hardware.altMacAddress": "Alternative MAC-Adresse",
      "field:hardware.smcVersion": "SMC-Version",
      "field:hardware.bootRom": "Boot-ROM",
      "field:hardware.opticalDrive": "Optisches Laufwerk",
      "field:hardware.provisioningUdid": "Bereitstellungs-UDID",
      "field:hardware.processorSpeedMhz": "Prozessortakt",
      "field:hardware.processorCount": "Prozessoranzahl",
      "field:hardware.coreCount": "Kernanzahl",
      "field:hardware.busSpeedMhz": "Bustakt",
      "field:hardware.cacheSizeKilobytes": "Cache-Größe",
      "field:hardware.totalRamMegabytes": "Arbeitsspeicher",
      "field:hardware.openRamSlots": "Freie RAM-Steckplätze",
      "field:hardware.bleCapable": "Bluetooth LE unterstützt",
      "field:hardware.supportsIosAppInstalls": "Installation von iOS-Apps unterstützt",
      "field:hardware.appleSilicon": "Apple-Chip",
      "field:operating_system.name": "Betriebssystemname",
      "field:operating_system.version": "Betriebssystemversion",
      "field:operating_system.build": "Betriebssystem-Build",
      "field:operating_system.supplementalBuildVersion": "Ergänzende Build-Version",
      "field:operating_system.rapidSecurityResponse": "Schnelle Sicherheitsmaßnahme",
      "field:operating_system.activeDirectoryStatus": "Verzeichnisanbindung",
      "field:operating_system.fileVault2Status": "FileVault-Status",
      "field:operating_system.softwareUpdateDeviceId": "Gerätekennung für Softwareupdates",
      "field:user_and_location.username": "Zugewiesener Benutzer",
      "field:user_and_location.realname": "Name des zugewiesenen Benutzers",
      "field:user_and_location.email": "Zugewiesene E-Mail-Adresse",
      "field:user_and_location.position": "Position",
      "field:user_and_location.phone": "Telefonnummer",
      "field:user_and_location.departmentId": "Abteilung",
      "field:user_and_location.buildingId": "Gebäude",
      "field:user_and_location.room": "Raum",
      "field:purchasing.purchased": "Gekauft",
      "field:purchasing.leased": "Geleast",
      "field:purchasing.poNumber": "Bestellnummer",
      "field:purchasing.vendor": "Lieferant",
      "field:purchasing.appleCareId": "AppleCare-ID",
      "field:purchasing.purchasePrice": "Kaufpreis",
      "field:purchasing.purchasingAccount": "Einkaufskonto",
      "field:purchasing.purchasingContact": "Einkaufskontakt",
      "field:purchasing.poDate": "Bestelldatum",
      "field:purchasing.warrantyDate": "Garantiedatum",
      "field:purchasing.leaseDate": "Leasingdatum",
      "field:purchasing.lifeExpectancy": "Erwartete Nutzungsdauer",
      "field:security.sipStatus": "Systemintegritätsschutz",
      "field:security.gatekeeperStatus": "Gatekeeper",
      "field:security.xprotectVersion": "XProtect-Version",
      "field:security.secureBootLevel": "Sicherheitsstufe beim Start",
      "field:security.externalBootLevel": "Start von externen Medien",
      "field:security.bootstrapTokenEscrowedStatus": "Bootstrap-Token-Hinterlegung",
      "field:security.attestationStatus": "Attestierungsstatus",
      "field:security.autoLoginDisabled": "Automatische Anmeldung deaktiviert",
      "field:security.remoteDesktopEnabled": "Remote Desktop aktiviert",
      "field:security.activationLockEnabled": "Aktivierungssperre aktiviert",
      "field:security.recoveryLockEnabled": "Wiederherstellungssperre aktiviert",
      "field:security.firewallEnabled": "Firewall aktiviert",
      "field:security.bootstrapTokenAllowed": "Bootstrap-Token zulässig",
      "field:disk_encryption.bootPartitionEncryptionDetails.partitionName": "Startpartition",
      "field:disk_encryption.bootPartitionEncryptionDetails.partitionFileVault2State": "Verschlüsselung der Startpartition",
      "field:disk_encryption.individualRecoveryKeyValidityStatus": "Gültigkeit des persönlichen Wiederherstellungsschlüssels",
      "field:disk_encryption.diskEncryptionConfigurationName": "Festplattenverschlüsselungskonfiguration",
      "field:disk_encryption.fileVault2EnabledUserNames": "Für FileVault freigeschaltete Benutzer",
      "field:disk_encryption.fileVault2EligibilityMessage": "FileVault-Eignung",
      "field:disk_encryption.institutionalRecoveryKeyPresent": "Institutioneller Wiederherstellungsschlüssel vorhanden",
      "field:disk_encryption.fileVault2Enabled": "FileVault aktiviert"
    },
    search: "Nach Bezeichnung suchen", origin: "Herkunft", section: "Abschnitt", allOrigins: "Beliebige Herkunft", allSections: "Alle Abschnitte",
    label: "Bezeichnung", type: "Typ", tracking: "Änderungsverfolgung", trackedOnly: "Nur verfolgte Attribute", tracked: "Verfolgt", untracked: "Nicht verfolgt",
    allowCharts: "Wertdiagramme erlauben", chartLabel: (label: string, key: string) => `Wertdiagramme für ${label} (${key}) erlauben`,
    origins: { jamf_group: "Gruppenmitgliedschaft", jamf_inventory: "Inventar", jamf_extension_attribute: "Erweiterungsattribut" },
    types: { date_time: "Datum und Uhrzeit", string: "Text", boolean: "Boolescher Wert", integer: "Ganzzahl", date: "Datum" } as Record<string, string>,
    unknown: "Unbekannt", departed: "Entfallen", empty: "Keine Attribute entsprechen diesen Filtern.",
    loadError: "Attribute konnten nicht geladen werden. Laden Sie die Seite erneut.",
    saveError: (key: string) => `Die Diagrammfreigabe für ${key} konnte nicht bestätigt werden. Laden Sie die Seite erneut, um Einstellung und Verfügbarkeit zu prüfen.`
  },
  groupDetail: {
    ambiguous: "Dieselbe ID kam in beiden Jamf-Gruppenkatalogen vor. Prüfen Sie die Gruppentypen in Jamf und starten Sie die Katalogerfassung erneut.",
    empty: "Der letzte vollständige Katalog enthielt keine Gruppen dieser Art. Hier sehen Sie die gespeicherte Definition.", unreadable: "Der letzte Katalogabruf war unvollständig. Prüfen Sie den Erfassungslauf.",
    jamf: "In Jamf Pro öffnen", manual: "Die Mitgliedschaft in einer statischen Gruppe wird manuell zugewiesen.", policy: "Dies ist eine Addigy-Richtlinie. Ein Mac ist Mitglied, solange Addigy ihm die Richtlinie zuweist.", all: "Alle Macs im Gerätefilter",
    denied: "Jamf hat das Lesen eines Gruppenkatalogs verweigert. Prüfen Sie die API-Rolle dieser Verbindung.",
    policyDenied: "Addigy hat das letzte Lesen seiner Richtlinien verweigert. Prüfen Sie die Berechtigungen des API-Tokens dieser Verbindung.", help: "Fehlersuche zur Gruppenerfassung (§15)",
    unavailable: "Gruppe nicht verfügbar. Prüfen Sie Verbindung und Gruppen-ID.", failed: "Gruppe konnte nicht geladen werden. Laden Sie die Seite neu und prüfen Sie den Gerätefilter.",
    limit: "Dieser Filter erlaubt keine weitere Mitgliedschaftsbedingung. Vereinfachen Sie den Filter, um diese Macs anzuzeigen.",
    join: "Und/oder", noSite: "Kein Standort",
  },
  groupList: {
    list: "Gruppenliste",
    search: "Nach Name suchen",
    kind: "Art",
    smart: "Dynamisch",
    static: "Statisch",
    site: "Standort-ID",
    all: "Alle",
    emptyOnly: "Nur bestätigt leere Gruppen im Filter",
    sort: "Sortieren nach",
    name: "Name",
    members: "Mitglieder",
    notMembers: "Nicht enthalten",
    unknown: "Unbekannt",
    criteria: "Kriterien",
    changed: "Letzte Definitionsänderung",
    rank: "Kostenrang",
    noRows: "Keine Gruppen entsprechen diesen Filtern.",
    loadError: "Gruppen konnten nicht geladen werden. Filter prüfen und Seite neu laden.",
    departed: "Ausgeschieden",
  },
  nav: {
    groups: "Gruppen",
    attributes: "Attribute",
    patchPlans: "Patch-Pläne",
    overview: "Übersicht",
    ask: "Fragen",
    devices: "Geräte",
    applications: "Anwendungen",
    smartGroupCost: "Gruppenkosten",
    posture: "Sicherheitslage",
    osPosture: "macOS-Versionen",
    vulnerabilities: "Schwachstellen",
    compliance: "Nachweise",
    patchPolicy: "Patch-Richtlinie",
    settings: "Einstellungen",
    connections: "Verbindungen",
    featureFlags: "Feature-Flags",
    dataSharing: "Datenfreigabe",
    intelligenceAccess: "Informationszugang",
    ai: "KI",
    aiActivity: "KI-Aktivität",
    apiTokens: "API-Token",
    aiConnections: "KI-Verbindungen",
    accounts: "Konten",
    myAccount: "Mein Konto",
    destinations: "Ziele",
    changes: "Änderungen",
    changeTracking: "Änderungsverfolgung",
    support: "Support"
  },
  navGroups: {
    data: "Flottendaten",
    ai: "KI",
    sharing: "Freigabe",
    access: "Zugriff",
    system: "System"
  },
  destinations: {
    title: "Ziele",
    description:
      "Wohin Inventar-Ereignisse zugestellt werden – ein SIEM, ein Ingestion-Endpunkt für ein Data Warehouse oder ein beliebiger HTTPS-Webhook. Jedes aktivierte Ziel erhält eine Kopie jedes Ereignisses, das es abonniert hat, mit automatischer Wiederholung bei Fehlern.",
    add: "Ziel hinzufügen",
    name: "Name",
    type: "Typ",
    typeGenericWebhook: "Allgemeiner Webhook",
    typeSplunkHec: "Splunk HTTP Event Collector",
    typeElastic: "Elasticsearch",
    typeRunReveal: "RunReveal",
    httpInfoLabel: "Warum HTTP nicht empfohlen wird",
    httpInfo: "HTTP sendet Zugangsdaten und Ereignisse unverschlüsselt. HTTPS wird empfohlen. Hosts mit der Endung .internal, localhost, 127.0.0.1 und IPv6-Loopback ::1 sind erlaubt, HTTP benötigt aber weiterhin eine explizite Freigabe. In Docker verweist Loopback auf den App-Container; host.docker.internal erreicht den Docker-Host.",
    transport: "Transportsicherheit",
    requireHttps: "HTTPS erforderlich",
    allowHttp: "HTTP erlauben (nur Labor)",
    inheritTransport: "Deployment-Standard verwenden (bisheriges Verhalten)",
    httpWarning: "HTTP sendet Zugangsdaten und Ereignisse unverschlüsselt. Nur für ein vertrauenswürdiges Laborziel ohne TLS erlauben.",
    inheritHint: "Verwendet ALLOW_INSECURE_DESTINATION_URL des zustellenden Containers. Eine explizite Auswahl sorgt für einheitliches Verhalten.",
    httpLabel: "HTTP · unverschlüsselt",
    url: "URL",
    urlHintSplunk:
      "Der vollständige HEC-Endpunkt einschließlich des Pfads /services/collector – standardmäßig Port 8088. Das Geheimnis unten ist das HEC-Token, und der Index ist derjenige, in den dieses Token schreibt.",
    urlHintElastic: "Basis-URL des Clusters – Ereignisse werden über die Bulk-API per POST an {url}/{index}/_bulk gesendet.",
    urlHintRunReveal: "Die Ingest-URL der RunReveal-Webhook-Quelle, zu finden unter „Source Details“. Sie ist geheim: Wer sie kennt, kann Ereignisse an Ihre Quelle senden.",
    elasticIndex: "Index",
    elasticIndexHint:
      "Index oder Data Stream, in den geschrieben wird. Leer lassen für den Standard, den Elastics eingebautes logs-*-*-Template ohne weitere Einrichtung akzeptiert.",
    elasticApiKey: "API-Schlüssel",
    elasticApiKeyRotate: "Neuer API-Schlüssel",
    elasticApiKeyHint: "Der Base64-Schlüssel, den Elastic einmalig beim Erstellen anzeigt – gesendet als Authorization: ApiKey.",
    authType: "Authentifizierung",
    authNone: "Keine",
    authBearer: "Bearer-Token",
    authHeader: "Benutzerdefinierter Header",
    authHeaderName: "Header-Name",
    authSecret: "Geheimnis",
    authSecretRotate: "Neues Geheimnis",
    authSecretPlaceholder: "Leer lassen, um das aktuelle Geheimnis beizubehalten",
    enabled: "Aktiviert",
    enabledLabel: "Aktiviert",
    disabledLabel: "Deaktiviert",
    save: "Speichern",
    saving: "Wird gespeichert…",
    cancel: "Abbrechen",
    edit: "Bearbeiten",
    enable: "Aktivieren",
    disable: "Deaktivieren",
    delete: "Löschen",
    deleteConfirm: "Dieses Ziel löschen?",
    confirm: "Bestätigen",
    tableName: "Name",
    tableType: "Typ",
    tableUrl: "URL",
    tableStatus: "Status",
    tableLastActivity: "Letzte Aktivität",
    neverDelivered: "Noch nichts zugestellt",
    lastFailed: (when: string) => `Fehlgeschlagen ${when}`,
    test: "Testen",
    testing: "Test läuft…",
    testDelivered: "Zugestellt — das Ziel hat ein Testereignis angenommen.",
    testRefused: (detail: string) => `Testzustellung abgelehnt: ${detail}`,
    testStatus: (code: number) => `HTTP ${code}`,
    testNoStatus: "Kein HTTP-Status — die Anfrage schlug fehl, bevor das Ziel antwortete.",
    errorTesting: "Test konnte nicht ausgeführt werden. Das Ziel war gar nicht erreichbar.",
    pendingDeliveries: (count: number) => `${count} in Warteschlange`,
    failedDeliveries: (count: number) => `${count} aufgegeben`,
    deadLetterExpiry: (when: string) => `ältestes verfällt am ${when}`,
    redrive: (count: number) => `${count} erneut senden`,
    redriveConfirm: (count: number, name: string, expires: string | null) => {
      const letters = count === 1 ? "1 unzustellbare Zustellung" : `${count} unzustellbare Zustellungen`;
      const deadline = !expires
        ? ""
        : count === 1
          ? ` Sie verfällt am ${expires} – danach ist sie durch erneutes Senden nicht mehr erreichbar.`
          : ` Die älteste verfällt am ${expires} – danach sind sie durch erneutes Senden nicht mehr erreichbar.`;
      return `${letters} an ${name} erneut senden.${deadline} Ereignisse, die das Ziel bereits erhalten hat, kommen erneut an.`;
    },
    redriveQueued: (count: number) => `${count} erneut zur Zustellung eingereiht`,
    errorRedriving: "Das erneute Senden konnte nicht eingereiht werden.",
    heldEvents: (count: number, expires: string) =>
      `${count === 1 ? "1 Ereignis" : `${count} Ereignisse`} zurückgehalten — kein aktives Ziel. Das älteste verfällt am ${expires}.`,
    deadLetters: (count: number, days: number) =>
      `${count} unzustellbar · ältestes verfällt ${days === 0 ? "heute" : `in ${days} ${days === 1 ? "Tag" : "Tagen"}`}`,
    queueUnreadable:
      "Die Warteschlangentiefe konnte nicht gelesen werden — die Zähler für zurückgehaltene und unzustellbare Ereignisse fehlen, sie sind nicht null. Neu laden oder GET /api/outbox direkt aufrufen.",
    loading: "Ziele werden geladen…",
    empty: "Noch keine Ziele konfiguriert.",
    errorLoading: "Die Ziele konnten nicht gelesen werden. Angezeigte Einträge sind möglicherweise veraltet. Prüfen Sie, ob LoonInspect läuft, und versuchen Sie es erneut.",
    retry: "Ziele neu laden",
    errorCreating: "Das Ziel konnte nicht erstellt werden.",
    errorUpdating: "Das Ziel konnte nicht aktualisiert werden.",
    errorDeleting: "Das Ziel konnte nicht gelöscht werden."
  },
  accounts: {
    title: "Konten",
    description: "Personen, die sich bei LoonInspect anmelden können. Nicht zu verwechseln mit den Personen, denen in Jamf Geräte zugeordnet sind.",
    addAccount: "Konto hinzufügen",
    displayName: "Anzeigename",
    email: "E-Mail",
    initialPassword: "Initiales Passwort",
    passwordHint:
      "Mindestens 12 Zeichen. Es gibt keinen E-Mail-Versand – geben Sie es selbst weiter. Es kann unter „Mein Konto“ geändert werden.",
    roles: "Rollen",
    create: "Konto erstellen",
    creating: "Wird erstellt…",
    cancel: "Abbrechen",
    tableName: "Name",
    tableRoles: "Rollen",
    tableStatus: "Status",
    tableLastLogin: "Letzte Anmeldung",
    active: "Aktiv",
    disabled: "Deaktiviert",
    disable: "Deaktivieren",
    enable: "Aktivieren",
    resetPassword: "Passwort zurücksetzen",
    newPassword: "Neues Passwort",
    confirm: "Bestätigen",
    you: "Sie",
    breakGlass: "Notfallzugang",
    breakGlassHint: "Behält die lokale Anmeldung auch dann, wenn einmal ein Identitätsanbieter verpflichtend wird (heute ist keiner konfiguriert). Jede Anmeldung dieses Kontos wird mit hoher Priorität protokolliert.",
    cannotDisableSelf: "Sie können Ihr eigenes Konto nicht deaktivieren.",
    cannotResetSelf: "Ändern Sie Ihr eigenes Passwort unter „Mein Konto“; dort wird das aktuelle abgefragt.",
    disableHint:
      "Beim Deaktivieren werden Sitzungen und API-Token sofort widerrufen. Konten werden nie gelöscht, damit frühere Audit-Einträge zuordenbar bleiben.",
    loading: "Konten werden geladen…",
    errorLoading: "Konten konnten nicht geladen werden.",
    errorCreating: "Das Konto konnte nicht erstellt werden.",
    errorUpdating: "Das Konto konnte nicht aktualisiert werden.",
    errorResetting: "Das Passwort konnte nicht zurückgesetzt werden.",
    removeFactor: "Zweiten Faktor entfernen", errorRemovingFactor: "Der zweite Faktor konnte nicht entfernt werden.",
    removeFactorConfirm: (email: string) => `Den zweiten Faktor von ${email} entfernen? Jede Sitzung dieses Kontos wird abgemeldet.`,
    removePasskeys: (count: number) => (count === 1 ? "Passkey entfernen" : `${count} Passkeys entfernen`),
    errorRemovingPasskeys: "Die Passkeys konnten nicht entfernt werden.",
    removePasskeysConfirm: (email: string) =>
      `Alle Passkeys von ${email} entfernen? Jede Sitzung dieses Kontos wird abgemeldet, und es meldet sich mit seinem Passwort an.`,
    resetRemovesPasskeys: (count: number) =>
      count === 1
        ? "Das Zurücksetzen entfernt auch den Passkey dieses Kontos. Der Inhaber fügt ihn unter „Mein Konto“ erneut hinzu."
        : `Das Zurücksetzen entfernt auch die ${count} Passkeys dieses Kontos. Der Inhaber fügt sie unter „Mein Konto“ erneut hinzu.`,
    mfaPolicy: {
      title: "Richtlinie für die Anmeldung in zwei Schritten", loading: "Richtlinie wird gelesen…", failed: "Die Richtlinie konnte nicht geändert werden.",
      description: "Wer sich mit einem Passkey anmelden oder nach dem Passwort einen sechsstelligen Code aus einer Authenticator-App eingeben muss. Notfallzugänge werden nie gefragt.",
      unreadable: "Die Richtlinie konnte nicht gelesen werden – und unbekannt ist nicht dasselbe wie aus. Laden Sie die Seite neu.",
      names: { off: "Aus", admins: "Administratoren", everyone: "Alle" },
      confirm: {
        off: "Ausschalten? Niemand wird mehr auf „Mein Konto“ festgehalten; Konten mit Anmeldung in zwei Schritten melden sich weiter mit einem Code an.",
        admins: "Für Administratoren verlangen? Ab seiner nächsten Anfrage kann jedes Administratorkonto ohne Anmeldung in zwei Schritten, Ihres eingeschlossen, nur noch „Mein Konto“ öffnen, bis sie eingerichtet ist.",
        everyone: "Für alle verlangen? Ab seiner nächsten Anfrage kann jedes Konto ohne Anmeldung in zwei Schritten, Ihres eingeschlossen, nur noch „Mein Konto“ öffnen, bis sie eingerichtet ist."
      }
    }
  },
  myAccount: {
    title: "Mein Konto",
    description: "Ihr Profil, Ihr Passwort, die Anmeldung in zwei Schritten und Ihre Passkeys.",
    name: "Name",
    email: "E-Mail",
    roles: "Rollen",
    build: "Build",
    changePassword: "Passwort ändern",
    changing: "Wird geändert…",
    currentPassword: "Aktuelles Passwort",
    newPassword: "Neues Passwort",
    confirmPassword: "Neues Passwort bestätigen",
    changed: "Passwort geändert.",
    mismatch: "Die neuen Passwörter stimmen nicht überein.",
    wrongCurrent: "Ihr aktuelles Passwort ist falsch.",
    errorChanging: "Das Passwort konnte nicht geändert werden.",
    sessionsHint:
      "Beim Ändern des Passworts werden Ihre anderen Sitzungen abgemeldet. API-Token bleiben gültig – widerrufen Sie diese bei Bedarf separat.",
    held: "Ihr Administrator verlangt für dieses Konto die Anmeldung in zwei Schritten. Melden Sie sich mit Ihrem vorhandenen Faktor erneut an. Falls dies Ihr erster Faktor ist, richten Sie ihn hier ein.",
    twoStep: {
      title: "Anmeldung in zwei Schritten",
      loading: "Anmeldung in zwei Schritten wird geprüft…",
      unreadable: "Ob die Anmeldung in zwei Schritten für dieses Konto aktiv ist, konnte nicht gelesen werden – und unbekannt ist nicht dasselbe wie aus. Laden Sie die Seite neu; tritt es weiterhin auf, antwortet LoonInspect nicht, und unter Einstellungen › Support steht, wo Sie das melden.",
      off: "Aus. Eingeschaltet fragt die Anmeldung nach dem Passwort einen sechsstelligen Code aus einer Authenticator-App ab, sodass ein gestohlenes Passwort allein dieses Konto nicht öffnet.",
      pending: "Aus: Die Einrichtung wurde begonnen und nicht abgeschlossen. Eine neue Einrichtung zeigt einen neuen QR-Code; löschen Sie einen LoonInspect-Eintrag, den die frühere in Ihrer Authenticator-App hinterlassen hat.",
      onSince: (date: string) => `Aktiv seit ${date}.`,
      codesLeft: (count: number) => (count === 1 ? "1 Wiederherstellungscode übrig." : `${count} Wiederherstellungscodes übrig.`),
      setUp: "Einrichten", starting: "Wird gestartet…", confirm: "Einschalten", confirming: "Wird geprüft…", cancel: "Abbrechen",
      scan: "Scannen Sie diesen QR-Code mit der Authenticator-App auf Ihrem Telefon.",
      qrTitle: "QR-Code für Ihre Authenticator-App",
      manual: "Scannen klappt nicht? Geben Sie stattdessen diesen Schlüssel in der App ein:",
      codeLabel: "Geben Sie dann den sechsstelligen Code ein, den die App anzeigt",
      failed: "Die Antwort von LoonInspect kam nicht an oder war nicht lesbar. Laden Sie die Seite neu, um zu sehen, ob die Anmeldung in zwei Schritten aktiv ist, und versuchen Sie es dann erneut.",
      codesTitle: "Die Anmeldung in zwei Schritten ist aktiv. Speichern Sie jetzt Ihre Wiederherstellungscodes.",
      codesOnce: "Jeder Code meldet Sie einmal ohne Ihr Telefon an. Die Codes werden nur dieses eine Mal angezeigt und nie wieder – bewahren Sie sie sicher auf, etwa in einem Passwortmanager.",
      copy: "Kopieren", copied: "Kopiert", saved: "Ich habe sie gespeichert",
      copyRefused: "Dieser Browser hat das Kopieren verweigert. Markieren Sie die Codes oben und kopieren Sie sie selbst.",
      renew: "Neue Wiederherstellungscodes", renewSubmit: "Meine Codes ersetzen",
      renewLabel: "Zehn neue Codes ersetzen alle bisherigen, benutzt oder nicht. Geben Sie den sechsstelligen Code ein, den Ihre Authenticator-App gerade anzeigt"
    },
    passkeys: {
      title: "Passkeys",
      description:
        "Ein Passkey meldet Sie allein an, mit Ihrem Fingerabdruck, Ihrem Gesicht oder dem Gerätepasswort, wo Sie sonst das Passwort eingeben. Er funktioniert nur an dem Host, an dem er hinzugefügt wurde. Ihr Passwort funktioniert weiter.",
      loading: "Ihre Passkeys werden gelesen…",
      unreadable: "Ihre Passkeys konnten nicht gelesen werden – und unbekannt ist nicht dasselbe wie keine. Laden Sie die Seite neu.",
      none: "Noch keine Passkeys.",
      worksAt: (host: string) => `Funktioniert unter ${host}`,
      notHere: (host: string) => `An dieser Adresse nicht angeboten: Er funktioniert nur unter ${host}.`,
      added: (date: string) => `Hinzugefügt am ${date}`,
      lastUsed: (date: string) => `Zuletzt angemeldet am ${date}`,
      neverUsed: "Noch nicht zur Anmeldung verwendet",
      add: "Passkey hinzufügen",
      adding: "Warten auf Ihr Gerät…",
      cancel: "Abbrechen",
      nameLabel: "Name",
      nameHelp: "Damit Sie sie unterscheiden können, etwa das Gerät oder den Passwortmanager, in dem er liegt.",
      passwordLabel: "Aktuelles Passwort",
      addedNotice: (name: string) => `${name} ist hinzugefügt. Wählen Sie ihn beim nächsten Mal auf der Anmeldeseite.`,
      remove: "Entfernen",
      removeConfirm: (name: string) =>
        `${name} entfernen? Jede Sitzung, die er angemeldet hat, endet, diese eingeschlossen, wenn er sie angemeldet hat. Ihr Passwort funktioniert weiter.`,
      ipAddress: (origin: string, localhost: string) =>
        `Unter ${origin} lässt sich kein Passkey hinzufügen oder verwenden: Das ist eine IP-Adresse, und ein Passkey ist an einen Hostnamen gebunden. Öffnen Sie LoonInspect unter seinem Hostnamen über HTTPS, mit einem Zertifikat, dem dieser Browser vertraut, oder unter ${localhost} auf dem Rechner, auf dem es läuft.`,
      plainHttp: (origin: string, localhost: string) =>
        `Unter ${origin} lässt sich kein Passkey hinzufügen oder verwenden: Browser bieten Passkeys nur über HTTPS an, oder über einfaches HTTP unter localhost. Stellen Sie LoonInspect unter diesem Hostnamen über HTTPS bereit, mit einem Zertifikat, dem dieser Browser vertraut, oder öffnen Sie ${localhost} auf dem Rechner, auf dem es läuft.`,
      browser:
        "Diesem Browser fehlen die benötigten WebAuthn-Funktionen. Aktualisieren Sie den Browser oder melden Sie sich mit Ihrem Passwort an.",
      heldExisting: "Melden Sie sich ab und mit Ihrem vorhandenen Passkey wieder an. Wenn Sie ihn verloren haben, bitten Sie einen anderen Administrator, Ihre Passkeys zurückzusetzen.",
      held: "Wenn Sie bereits einen Authenticator-Code verwenden, melden Sie sich ab und mit dem Code wieder an. Andernfalls können Sie hier Ihren ersten Passkey hinzufügen.",
      failed: "Die Antwort von LoonInspect kam nicht an oder war nicht lesbar. Laden Sie die Seite neu, um Ihre Passkeys zu sehen, und versuchen Sie es dann erneut."
    }
  },
  support: {
    title: "Support",
    description:
      "Zwei Stellen, an denen Sie Hilfe zu LoonInspect bekommen — und eine Sache, die an keine von beiden gehört. Nichts hier erstellt ein Ticket für Sie: LoonInspect wird selbst gehostet, und einen Bericht schreiben und senden Sie selbst.",
    macApp: "LoonInspect.app",
    appVersion: "App-Version",
    appBuild: "App-Build",
    backendBuild: "Backend-Build",
    notRecorded: "Nicht erfasst",
    appIdentityUnavailable: "Dieses Paket enthält keine vollständigen App-Buildangaben. Öffnen Sie LoonInspect → Über LoonInspect und fügen Sie Ihrem Bericht App-Version und App-Build sowie den Backend-Build bei.",
    buildHeading: "Beginnen Sie mit dem laufenden Build",
    buildHelp:
      "Der Build-String dieser Instanz. Fügen Sie ihn in alles ein, was Sie schreiben — er ist das Erste, wonach jede Person fragen muss, die einen Bericht liest, und er entscheidet zwischen einer Antwort und einer Rückfrage.",
    buildUnavailable:
      "Noch nicht gelesen. Prüfen Sie, ob LoonInspect läuft, und öffnen Sie Support erneut. Bleibt die Anzeige leer, geben Sie im Bericht die Version aus Über LoonInspect oder den Tag Ihres Container-Images an.",
    copy: "Kopieren",
    copied: "Kopiert",
    siteHeading: "Website und Field Notes",
    siteBody:
      "Die Produktseite trägt die Field Notes: LoonInspect betreiben, verbinden und einrichten, womit es spricht. Bei Einrichtungsfragen zuerst dort nachlesen, bevor daraus ein Issue wird.",
    siteOpen: "loonsec.io öffnen",
    docsOpen: "Field Notes öffnen",
    githubHeading: "GitHub",
    githubBody: (repo: string) =>
      `Fehler, Fragen und Feature-Wünsche gehören in den Issue-Tracker unter ${repo}. Sehen Sie zuerst die offenen Issues durch — bei einem dokumentierten Problem steht der Workaround oft daneben — und legen Sie dann eines an, wenn Ihres nicht dabei ist.`,
    githubInclude:
      "Ein brauchbarer Bericht besteht aus dem Build-String oben, dem erwarteten Verhalten, dem tatsächlichen Verhalten und dem Weg dorthin. Lassen Sie Gerätenamen, Seriennummern, Hostnamen und E-Mail-Adressen weg. Ein Screenshot von LoonInspect besteht zum großen Teil genau daraus: Die Geräteliste zeigt Hostnamen und Seriennummern, und Ihr eigener Name steht in der Kopfleiste. Schneiden Sie diese Stellen weg oder schwärzen Sie sie, bevor Sie einen Screenshot anhängen.",
    githubBrowse: "Issues durchsehen",
    githubOpen: "Issue anlegen",
    slackHeading: "MacAdmins Slack",
    slackBody: (channel: string) =>
      `${channel} ist der Community-Kanal: wie andere etwas eingerichtet haben, ob ein Verhalten erwartbar ist, und die Fragen, die noch kein Fehlerbericht sind. Ein Gespräch, keine Warteschlange — es hat niemand Bereitschaft.`,
    slackSignupNote: (channel: string) =>
      `MacAdmins Slack ist eine eigenständige Community mit eigener Anmeldung. Sind Sie bereits in diesem Workspace, öffnet der Kanal-Link ${channel} direkt. Falls nicht, treten Sie zuerst bei — allein bringt der Kanal-Link Sie nicht hinein.`,
    slackJoin: "MacAdmins Slack beitreten",
    slackOpenChannel: (channel: string) => `${channel} öffnen`,
    securityHeading: "Eine Schwachstelle gefunden? Melden Sie sie vertraulich.",
    securityBody:
      "Ein Sicherheitsfund gehört nie in ein öffentliches Issue. Melden Sie ihn vertraulich über GitHubs private Vulnerability-Meldung in diesem Repository — Security → Report a vulnerability. Das erreicht die Maintainerin oder den Maintainer direkt und hält die Meldung nicht öffentlich, während ein Fix vorbereitet wird.",
    securityFallback: (email: string, channel: string) =>
      `Steht Ihnen dieses Formular nicht zur Verfügung, schreiben Sie stattdessen an ${email}. Auch nicht an ${channel}: dort kann jede Person im Workspace mitlesen.`,
    securityReport: "Schwachstelle vertraulich melden",
    securityPolicy: "Sicherheitsrichtlinie lesen",
    privacyNote:
      "Diese Seite sendet nichts nach außen. Sie liest den Build-String und die Antwort der Update-Prüfung aus Ihrer eigenen Instanz und zeigt Links nach außen; es gibt keine Telemetrie darauf, und kein Bericht verlässt diesen Browser, sofern Sie ihn nicht selbst schreiben.",
    updates: {
      heading: "Updates",
      help: "Etwa einmal am Tag fragt diese Instanz den Update-Dienst von LoonSec, ob es ein neueres Release gibt. Die Anfrage trägt die unten gezeigten Schlüssel, höchstens fünf, und sonst nichts: keine Kennung der Instanz und kein Inventar. LoonSec führt Zählungen nach release, kind und stage, ohne Aufzeichnung einer einzelnen Prüfung und ohne Adresse. UPDATE_CHECK=false fragt nichts, und eine UPDATE_CHECK_URL, die eine GitHub-artige Adresse nennt, behält den Hinweis und wird nicht gezählt. Aktualisiert wird auf dem Host; hier wird nichts ausgeführt.",
      loading: "Update-Prüfung wird gelesen…",
      errorLoading: "Die Update-Prüfung konnte von dieser Instanz nicht gelesen werden.",
      thisBuild: "Dieser Build",
      latestRelease: "Neuestes Release",
      lastChecked: "Zuletzt geprüft",
      notChecked: "Nicht geprüft",
      noneYet: "Noch keines genannt",
      available: (tag: string) => `${tag} ist verfügbar, und dieser Build enthält es nicht.`,
      availableUntagged: "Ein neueres Release ist verfügbar, und dieser Build enthält es nicht.",
      current: (tag: string) => `Aktuell: Dieser Build enthält ${tag}.`,
      currentUntagged: "Aktuell: Dieser Build enthält das neueste Release.",
      unknownNoReason: "Die Prüfung konnte nicht antworten und hat keinen Grund genannt.",
      reasons: {
        disabled:
          "Die Prüfung ist aus: UPDATE_CHECK=false ist für diesen Container gesetzt, also wird nichts gefragt und kein Hinweis erscheint. Zum Einschalten die Zeile aus der Datei .env neben docker-compose.yml entfernen und docker compose up -d ausführen.",
        dev_build:
          "Dieser Build fragt nichts. Er ist ein Entwicklungs-Build ohne Build-Stempel; oder er ist ein ohne GIT_SHA gebautes Image, und UPDATE_CHECK_URL nennt eine GitHub-artige Adresse, die Commits vergleicht, wo der Update-Dienst von LoonSec keinen braucht. Die Schritte unten bauen mit gestempeltem Commit.",
        not_checked:
          "Für diesen Build lief noch keine Prüfung. Die erste Prüfung einer neuen Instanz, wie auch die erste nach einem Update von einem Release vor v1.2.0, ist zu einem zufällig gezogenen Zeitpunkt innerhalb der folgenden 24 Stunden fällig; nennt UPDATE_CHECK_URL einen GitHub-artigen Anbieter, wartet zudem ein aktualisierter oder neu gebauter Build auf die nächste Prüfung, weniger als einen Tag entfernt. Nur ein Container mit eingeschaltetem Scheduler fragt; ein mit SCHEDULER_ENABLED=false gestarteter fragt nie.",
        unreachable:
          "Die Update-Prüfung bekam keine Antwort, die sie lesen konnte: Ihr Anbieter war nicht erreichbar, oder etwas anderes hat an seiner Stelle geantwortet, etwa ein Proxy oder eine Anmeldeseite, und sie fragt eine Stunde später erneut. Hat der Update-Dienst von LoonSec geantwortet und ließ sich nur das genannte Release nicht lesen, zeigt Neuestes Release diesen Namen, und die nächste tägliche Prüfung fragt erneut. Prüfen Sie, ob dieser Container api.next.loonsec.io über HTTPS erreicht, oder den Host, den UPDATE_CHECK_URL nennt. Eine Ursache ist eine UPDATE_CHECK_URL, die sich nicht als Adresse lesen lässt: Host, unten, nennt dann eine nicht lesbare Adresse, und die Zeile update check on beim Start des Containers UPDATE_CHECK_URL's unreadable address.",
        refused:
          "Der Anbieter hat die Prüfung abgelehnt: der Update-Dienst von LoonSec an seiner Grenze, oder GitHub, dessen Anfragen ohne Anmeldung auf 60 pro Stunde und Adresse begrenzt sind, geteilt von jeder Instanz dahinter. Die Prüfung versucht es eine Stunde später erneut.",
        no_release:
          "Noch kein Release genannt: Der Update-Dienst von LoonSec hat noch kein veröffentlichtes Release gelesen, oder bei einer GitHub-artigen Adresse wurde noch keines veröffentlicht. main ist Staging, und verglichen wird nur mit einem veröffentlichten Release, also gibt es nichts, wohinter man zurückliegen könnte. Die nächste tägliche Prüfung fragt erneut.",
        unknown_commit:
          "GitHub kennt den Commit dieses Builds nicht, also lässt sich nicht sagen, ob er das neueste Release enthält. Ein lokaler oder geforkter Build wird nie verglichen; bauen Sie von einem Release-Tag, um verglichen zu werden.",
        managed:
          "Die Prüfung ist aus: UPDATE_AUTHORITY=mdm besagt, dass eine Organisation die Updates dieser Instanz installiert, also wird nichts gefragt und kein Hinweis erscheint, was auch immer UPDATE_CHECK sagt. Fragen Sie, wer diese Instanz betreibt, nach einem neueren Release."
      },
      sends: {
        heading: "Was die Prüfung sendet",
        host: "Host",
        unreadableHost: "eine nicht lesbare Adresse (UPDATE_CHECK_URL)",
        shape: {
          loonsec: "Im Format des Update-Dienstes von LoonSec: ein POST mit dem nächsten Inhalt unten.",
          github: "Eine GitHub-artige Adresse: zwei GETs ohne Inhalt, wie v1.1.0 fragt. Wird nicht gezählt."
        },
        nextCheck: "Nächste Prüfung",
        owedNow: "Jetzt fällig: Der Scheduler fragt innerhalb einer Minute. Bleibt dies in der Vergangenheit, läuft kein Prozess mit Scheduler, oder das Container-Log sagt update check could not run.",
        lastSent: "Die letzte Prüfung hat gesendet",
        nextSends: "Die nächste Prüfung würde senden",
        none: {
          not_sent: "Noch nichts: Es wurde noch keine Prüfung gesendet.",
          sent_none: "Kein Inhalt: Die letzte Prüfung fragte eine GitHub-artige Adresse, die keinen nimmt.",
          github: "Kein Inhalt: Eine GitHub-artige Adresse nimmt keinen.",
          off: "Nichts: Die Prüfung ist aus (UPDATE_CHECK=false).",
          managed: "Nichts: Eine Organisation installiert die Updates dieser Instanz (UPDATE_AUTHORITY=mdm).",
          dev_build: "Nichts: Dieser Build fragt nichts.",
          not_drawn: "Noch nicht gezogen: Der Scheduler zieht den Zeitpunkt bei seinem nächsten Blick, innerhalb einer Minute. Ein mit SCHEDULER_ENABLED=false gestarteter Container fragt nie."
        }
      },
      stepsHeading: "Eine Docker-Compose-Installation aktualisieren",
      stepsIntro:
        "Auf dem Host, im Verzeichnis mit docker-compose.yml. Die erste Zeile ist die Sicherung: Startet das ältere Image nicht auf der aktualisierten Datenbank, ist dieser Dump ein Weg zurück.",
      tagPlaceholder: "Ersetzen Sie <tag> durch das zu installierende Release aus der Liste der Releases.",
      releasesPage: "Releases",
      rollback:
        "Zurück zu v1.1.0 oder einem späteren Release ist der Weg ein Release zurück ein Image-Tausch: das ältere Release auf demselben Volume starten, ohne Downgrade. Wer weiter zurück will, als das neuere Release zulässt, oder zurück zu v1.0.0, führt zuerst das Downgrade aus dem neueren Image aus.",
      rollbackLink: "Rollback, Schritt für Schritt",
      selfHostedOnly: "Diese Schritte gelten für eine Installation, die Sie selbst mit Docker Compose betreiben.",
      app: {
        help: "Etwa einmal am Tag fragt diese Instanz den Update-Dienst von LoonSec, ob es ein neueres Release gibt. Die Anfrage trägt die unten gezeigten Schlüssel, höchstens fünf, und sonst nichts: keine Kennung der Instanz und kein Inventar. LoonSec führt Zählungen nach release, kind und stage, ohne Aufzeichnung einer einzelnen Prüfung und ohne Adresse. LoonInspect › Check for Updates Daily schaltet die Prüfung aus, und die App fragt nur, solange sie geöffnet und dieser Mac wach ist.",
        here: {
          can: "In diesem Fenster fragt Nach Updates suchen … unten die App, wie LoonInspect › Check for Updates… es tut, und schickt ihr keine Version und keine Adresse: Die App liest ihren signierten Update-Feed, und was dieser Feed anbietet, ist, was installiert werden kann.",
          cannot: "Diese Version kann Updates nicht selbst installieren: Ihr Updater ist aus, und logs/shell.log sagt in der Zeile in-app update: off, warum. Das neuere Disk-Image von Hand nehmen, mit den Schritten unten; eine Version, deren Menü LoonInspect den Eintrag Check for Updates… hat, installiert spätere Releases aus ihrem eigenen Fenster.",
          browser: "Updates werden aus dem eigenen Fenster von LoonInspect installiert. Öffnen Sie die App, oder folgen Sie den Schritten unten."
        },
        notOffered: (tag: string | null) =>
          `Der Update-Dienst von LoonSec nennt ${tag ?? "ein neueres Release"}, und der signierte Feed bietet es für die Mac-App noch nicht an, also gibt es von hier aus nichts zu installieren. Der Feed entscheidet, was diese App installiert.`,
        lastUpdate: {
          installed: (at: string, asked: string, from: string) => `Das Update vom ${at} hat ${asked} anstelle von ${from} installiert.`,
          notInstalled: (at: string, from: string, asked: string, now: string) =>
            `Das Update vom ${at} sollte ${from} durch ${asked} ersetzen, und dies ist ${now}: Es wurde nicht installiert. logs/shell.log sagt in seinen Zeilen in-app update:, warum (troubleshooting.md §51).`,
          none: "Dieser Start folgte keinem Update. LoonInspect sagt dieser Seite einmal, was ein Update getan hat, im Start danach; logs/shell.log behält jede Zeile in-app update:."
        },
        reasons: {
          disabled:
            "Die Prüfung ist aus: LoonInspect › Check for Updates Daily hat kein Häkchen, oder UPDATE_CHECK ist in der Umgebung der App gesetzt, also wird nichts gefragt und kein Hinweis erscheint. Zum Einschalten im Menü LoonInspect den Eintrag Check for Updates Daily wählen; ist der Eintrag abgeblendet, entscheidet die Umgebung. logs/shell.log sagt bei jedem Start, was gilt (troubleshooting.md §25 Schritt 9).",
          dev_build:
            "Dieser Build fragt nichts: Er ist ein Entwicklungs-Build ohne Build-Stempel. macos/scripts/build-app.sh stempelt jede App, die es baut; das Disk-Image des Releases, in den Schritten unten, trägt einen.",
          not_checked:
            "Für diesen Build lief noch keine Prüfung. Die erste Prüfung einer neuen Instanz, wie auch die erste nach einem Update von einem Release vor v1.2.0, ist zu einem zufällig gezogenen Zeitpunkt innerhalb der folgenden 24 Stunden fällig; nennt UPDATE_CHECK_URL einen GitHub-artigen Anbieter, wartet zudem ein aktualisierter oder neu gebauter Build auf die nächste Prüfung, weniger als einen Tag entfernt. Die App fragt nur, solange sie geöffnet und dieser Mac wach ist: Eine Prüfung, die fällig wurde, während sie beendet war oder der Mac schlief, wird gefragt, sobald sie wieder läuft.",
          unreachable:
            "Die Update-Prüfung bekam keine Antwort, die sie lesen konnte: Ihr Anbieter war nicht erreichbar, oder etwas anderes hat an seiner Stelle geantwortet, etwa ein Proxy oder eine Anmeldeseite, und sie fragt eine Stunde später erneut. Hat der Update-Dienst von LoonSec geantwortet und ließ sich nur das genannte Release nicht lesen, zeigt Neuestes Release diesen Namen, und die nächste tägliche Prüfung fragt erneut. Prüfen Sie, ob dieser Mac api.next.loonsec.io über HTTPS erreicht, oder den Host, den UPDATE_CHECK_URL nennt. Eine Ursache ist eine UPDATE_CHECK_URL, die sich nicht als Adresse lesen lässt: Host, unten, nennt dann eine nicht lesbare Adresse, und die Zeile update check on in logs/backend.log beim Start UPDATE_CHECK_URL's unreadable address."
        },
        sends: {
          owedNow: "Jetzt fällig: Der Scheduler fragt innerhalb einer Minute. Bleibt dies in der Vergangenheit, läuft kein Prozess mit Scheduler, oder logs/backend.log sagt update check could not run.",
          none: { not_drawn: "Noch nicht gezogen: Der Scheduler zieht den Zeitpunkt bei seinem nächsten Blick, innerhalb einer Minute." }
        },
        stepsHeading: "LoonInspect.app aktualisieren",
        stepsIntro:
          "Von Hand, auf diesem Mac, mit dem Disk-Image des neueren Releases. Die Sicherung ist eine Kopie von ~/Library/Application Support/LoonInspect/pgdata, angelegt nach Schritt 1, während LoonInspect beendet ist: Startet die ältere App nicht auf der aktualisierten Datenbank, ist diese Kopie ein Weg zurück.",
        steps: [
          "LoonInspect beenden, über das Menü oder mit ⌘Q. Das Fenster zu schließen beendet nichts: Der lokale Server läuft weiter, und die App darf nicht unter ihm ersetzt werden.",
          "Das neuere Disk-Image öffnen und LoonInspect auf Applications ziehen; das ersetzt die alte App.",
          "Die App öffnen. Ihr erster Start führt die Migrationen des neueren Releases aus, bevor das Fenster lädt."
        ],
        releasePage: "Die Seite des Releases, mit seinem Disk-Image",
        inApp:
          "In einer Version, deren Menü LoonInspect den Eintrag Check for Updates… hat, liest dessen Wahl den signierten Update-Feed der App, und Installieren lädt das Update: Anfragen an github.com, das die Dateien von release-assets.githubusercontent.com ausliefert, jede mit User-Agent: LoonInspect/<version> Sparkle/<version> und Accept-Language, ohne Kennung von LoonInspect. Nur wer Check for Updates… wählt, sendet sie, im Menü LoonInspect oder auf dieser Seite im eigenen Fenster der App (Nach Updates suchen …), auch wenn Check for Updates Daily aus ist; nichts in der App sendet sie von selbst. github.com setzt eigene Cookies, zwei davon für ein Jahr, und die App schickt sie mit jeder späteren Anfrage an github.com zurück; die Adresse, an die github.com weiterleitet, trägt GitHubs signierten Query-String. Installiert wird nur, was der Update-Schlüssel von LoonSec bestätigt, und erst, wenn LoonInspect beendet wird.",
        rollback:
          "Der Weg zurück sind dieselben Schritte mit dem älteren Disk-Image. Eine ältere App, die eine von einer neueren migrierte Datenbank findet, startet, wenn das neuere Release festgehalten hat, dass die ältere sie lesen kann, und verweigert sonst den Start und nennt beide Releases: dann die neuere App zurücklegen oder die Kopie von pgdata wiederherstellen.",
        rollbackLink: "Updates und der Weg zurück, im Leitfaden der App",
        selfHostedOnly: "Diese Schritte gelten für LoonInspect.app auf diesem Mac, für jede ihrer Versionen. Die App zu ersetzen behält ihre Daten, ihre Schlüsselbund-Einträge und ihre Einstellungen, die alle außerhalb von ihr liegen.",
        managed: {
          help: "Ihre Organisation verwaltet die Updates von LoonInspect auf diesem Mac mit einem Konfigurationsprofil. Solange das Profil installiert ist, fragt diese Instanz den Update-Dienst von LoonSec nichts, Check for Updates Daily bleibt aus, und LoonInspect sucht, lädt und installiert Updates nicht selbst.",
          reason:
            "Ihre Organisation installiert die Updates von LoonInspect auf diesem Mac, also wird nichts gefragt und kein Hinweis erscheint. Für eine neuere Version fragen Sie Ihr IT-Team, oder suchen Sie LoonInspect in der Self-Service-App Ihrer Organisation.",
          heading: "LoonInspect auf einem verwalteten Mac aktualisieren",
          steps:
            "Ihr IT-Team aktualisiert LoonInspect über die Geräteverwaltung Ihrer Organisation. Die App von Hand zu ersetzen oder eine zweite Kopie zu installieren umgeht das, also fragen Sie zuerst Ihr IT-Team. Ist das Profil entfernt, beenden Sie LoonInspect und öffnen Sie es wieder: Danach funktionieren Check for Updates Daily und Check for Updates… wie zuvor."
        }
      }
    },
    storage: {
      heading: "Speicher",
      help: "Was die Datenbank enthält, Tabelle für Tabelle: wie viel Platz jede belegt, ungefähr wie viele Zeilen, und auf welcher Uhr sie läuft. Der Bestand — Geräte, Apps, das Beobachtungsregister, das Änderungsprotokoll — bleibt für immer, sofern keine Einstellung etwas anderes sagt; die Maschinerie darum herum wird nach einer Uhr bereinigt.",
      loading: "Tabellengrößen werden gelesen…",
      errorLoading: "Die Tabellengrößen dieser Instanz konnten nicht gelesen werden.",
      database: (size: string, when: string) => `Diese Datenbank: ${size}, Stand ${when}.`,
      colTable: "Tabelle",
      colRows: "Zeilen (Schätzung)",
      colSize: "Auf Platte",
      colKept: "Aufbewahrt",
      recordHeading: "Der Bestand",
      recordHelp: "bleibt für immer, sofern Sie nichts anderes festlegen",
      machineryHeading: "Die Maschinerie",
      machineryHelp: "nach einer Uhr bereinigt",
      forever: "Für immer",
      days: (n: number) => `${n} Tage`,
      bySetting: (setting: string) => `gesetzt durch ${setting}`,
      boundBy: (setting: string) => `bis ${setting} gesetzt wird`,
      absent: "Nicht in dieser Datenbank",
      qualifiers: {
        observation_spans: "Der Beleg, aus dem jede Änderung abgeleitet wird; absichtlich ohne Uhr (KNOWN_ISSUES §2).",
        observation_sections: "Teil des Registers; absichtlich ohne Uhr (KNOWN_ISSUES §2).",
        observation_entries: "Teil des Registers; absichtlich ohne Uhr (KNOWN_ISSUES §2).",
        observation_apertures: "Teil des Registers; absichtlich ohne Uhr (KNOWN_ISSUES §2).",
        device_changes: "Etwa 500 Byte je Zeile; KNOWN_ISSUES §1 rechnet ein Jahr für Ihre Flottengröße vor.",
        event_outbox: "30 Tage für ein Ereignis, dessen Zustellung im Dead Letter endete.",
        outbox_deliveries: "Eine Zeile je Ereignis und Ziel; geht mit ihrem Ereignis.",
        alerts: "Nur geschlossene Alarme; ein offener wird nie bereinigt.",
        share_log: "Beim Schreiben bereinigt.",
        inventory_summary_jobs: "Abgeschlossene Aufträge und zwischengespeicherter Text.",
        inventory_summary_metrics: "25 Stunden Zähler.",
        submission_cases: "URL, Text und Kontakt werden 90 Tage nach Abschluss eines Falls gelöscht; die Zeile bleibt.",
        sessions: "Einen Tag nach Ablauf oder Widerruf, stündlich."
      } as Record<string, string>,
      note: "Größen sind die von Postgres — Heap, Indizes und TOAST zusammen — für diese Datenbank und jeden Mandanten darin; Zeilen sind die Schätzung des Planers seit dem letzten VACUUM oder ANALYZE. Eine Bereinigung gibt Seiten zur Wiederverwendung frei, nicht Platz an die Platte zurück (KNOWN_ISSUES §1). Das Audit-Log ist eine Datei auf dem Daten-Volume, keine Tabelle, und wird hier nicht gezählt."
    },
    patchPolicyFeed: {
      heading: "Patch-Policy-Daten von LoonSec",
      help: "Das Patch-Policy-Referenzdokument von LoonSec: eine Datei für jede App, auf die LoonSec verweist, empfangen mit dem täglichen Datenaustausch, den diese Organisation ohnehin führt, oder auf einer Instanz ohne Netzwerk aus PATCH_POLICY_FEED_FILE gelesen, und auf dieser Instanz gehalten. Es kommt nur zu einer Organisation, die Daten teilt, und sein Empfang fügt dem, was der Austausch sendet, nichts hinzu.",
      loading: "Der Stand der Patch-Policy-Daten wird gelesen…",
      errorLoading: "Der Stand der Patch-Policy-Daten konnte von dieser Instanz nicht gelesen werden.",
      states: {
        tier_off: "Diese Organisation teilt keine Daten mit LoonSec und erhält daher keine Patch-Policy-Daten von LoonSec. Einstellungen › Datenfreigabe.",
        never: "Die Patch-Policy-Daten von LoonSec sind auf dieser Instanz noch nicht angekommen. Sie kommen mit dem täglichen Datenaustausch; Einstellungen › Datenfreigabe zeigt den letzten Austausch.",
        neverFile: "Die Patch-Policy-Daten von LoonSec wurden noch nicht aus PATCH_POLICY_FEED_FILE gelesen. Die Datei wird beim Start gelesen und erneut, sobald sie sich ändert; das Container-Log sagt, was gefunden wurde.",
        current: (asOf: string) => `Angezeigt werden die Patch-Policy-Daten von LoonSec vom ${asOf}.`,
        stale: (asOf: string, until: string) => `Angezeigt werden Patch-Policy-Daten vom ${asOf}, mehr als drei Tage alt; der Durchlauf endet am ${until}.`,
        staleRunning: (asOf: string, builtAt: string, until: string) =>
          `Angezeigt werden Patch-Policy-Daten vom ${asOf}, mehr als drei Tage alt: Der Veröffentlichungsdienst von LoonSec lief zuletzt am ${builtAt}, aber seine NVD-Daten stehen seit dem ${asOf} still, und der Durchlauf endet am ${until}.`,
        staleStopped: (asOf: string, builtAt: string, until: string) =>
          `Angezeigt werden Patch-Policy-Daten vom ${asOf}, mehr als drei Tage alt: Der Veröffentlichungsdienst von LoonSec lief zuletzt am ${builtAt}, vor mehr als drei Tagen, und der Durchlauf endet am ${until}.`,
        not_published: "Der letzte Austausch mit LoonSec enthielt keine Patch-Policy-Daten. Auf dieser Instanz ist nichts falsch; melden Sie es, wenn es länger als einen Tag anhält.",
        algorithm_unknown: (reads: string, published: string) => `Dieser Build liest ${reads}; der letzte Austausch mit LoonSec nannte nur ${published}. Nennt der nächste Austausch dasselbe, aktualisieren Sie LoonInspect.`,
        algorithmOlder: (reads: string, published: string) =>
          `Dieser Build liest ${reads}; der letzte Austausch mit LoonSec nannte nur ${published}, was ältere Builds lesen. Auf dieser Instanz muss nichts aktualisiert werden; melden Sie es, wenn es länger als einen Tag anhält.`,
        downloadFailed: (host: string, reason: string) => `Die Patch-Policy-Datei konnte nicht von ${host} heruntergeladen werden: ${reason}.`,
        readFailed: (path: string, reason: string) => `Die Patch-Policy-Datei konnte nicht aus ${path} gelesen werden: ${reason}.`,
        invalid: (reason: string) => `Die Patch-Policy-Daten von LoonSec haben ihre Prüfung nicht bestanden (${reason}) und wurden nicht gespeichert.`
      },
      showingCopy: (asOf: string) => `Angezeigt wird die Kopie vom ${asOf}.`,
      stillUsed: (asOf: string) => `Die Kopie vom ${asOf} wird weiter verwendet.`,
      noCopy: "Diese Instanz hält noch keine Kopie.",
      anotherAlgorithm: "andere Algorithmen",
      exchangeLink: "dem Link des Austauschs",
      held: (docId: string, received: string) => `Dokument ${docId}…, empfangen ${received}.`,
      attempted: (when: string, where: string) => `Letzter Versuch ${when}, über ${where}.`,
      fromExchange: "den Datenaustausch",
      fromFile: "PATCH_POLICY_FEED_FILE"
    }
  },
  apiTokens: {
    aiConnectionsHint: "Erstellen Sie für Codex oder Claude eine Verbindung mit begrenzten Berechtigungen unter",
    title: "API-Token",
    description:
      "Persönliche Token für Clients außerhalb des Browsers – Skripte, CI und native Clients. Ein Token kann nie mehr als Ihr Konto.",
    name: "Name",
    namePlaceholder: "macOS-Client auf meinem Laptop",
    expiry: "Läuft ab in (Tagen)",
    expiryPlaceholder: "Leer lassen für kein Ablaufdatum",
    scopes: "Berechtigungen",
    scopesHint:
      "Nichts auswählen, um die Berechtigungen Ihres Kontos zu übernehmen. Eine Auswahl schränkt das Token darauf ein.",
    create: "Token erstellen",
    creating: "Wird erstellt…",
    createdTitle: "Token erstellt",
    createdWarning: "Kopieren Sie es jetzt – es wird nur dieses eine Mal angezeigt.",
    copy: "Kopieren",
    copied: "Kopiert",
    dismiss: "Fertig",
    tableName: "Name",
    tableScopes: "Berechtigungen",
    tableCreated: "Erstellt",
    tableExpires: "Läuft ab",
    tableLastUsed: "Zuletzt verwendet",
    revoke: "Widerrufen",
    revoking: "Wird widerrufen…",
    inheritAll: "Übernimmt Konto",
    never: "Nie",
    loading: "Token werden geladen…",
    empty: "Noch keine Token.",
    errorLoading: "Token konnten nicht geladen werden.",
    errorCreating: "Das Token konnte nicht erstellt werden.",
    errorRevoking: "Das Token konnte nicht widerrufen werden."
  },
  overview: {
    eyebrow: "LoonInspect",
    title: "Übersicht",

    hygiene: {
      staleTitle: (days: number) => `Kein Check-in seit ${days} Tagen oder länger`,
      staleCount: (n: number) => `${n} ${n === 1 ? "Gerät" : "Geräte"}`,
      staleNone: (days: number) => `Jedes Gerät hat sich innerhalb von ${days} Tagen gemeldet`,
      unmanagedTitle: "Nicht verwaltet",
      unmanagedCount: (n: number) => `${n} nicht ${n === 1 ? "verwaltetes Gerät" : "verwaltete Geräte"}`,
      unmanagedNone: "Keine nicht verwalteten Geräte",
      coverageTitle: "Jamf-Patch-Abdeckung",
      coverageCount: (onLatest: number, total: number, percent: number) =>
        `${onLatest} von ${total} zugeordneten Installationen aktuell (${percent} %)`,
      coverageNone: "Noch keine Installation ist einem Jamf-Patch-Titel zugeordnet",
      failed: "Konnte nicht geladen werden"
    },
    recentRuns: {
      title: "Letzte Läufe",
      empty: "Noch keine Läufe.",
      webhooksToday: (n: number) => `Webhook-Läufe heute: ${n}`,
      webhooksTodayAtLeast: (n: number, of: number) => `Webhook-Läufe heute: mindestens ${n} (von den letzten ${of} Läufen)`,
      colTrigger: "Auslöser",
      colStatus: "Status",
      colWindow: "Fenster (UTC)",
      colDevices: "Geräte",
      colDuration: "Dauer",
      colActor: "Akteur",
      triggerSweep: "Sweep",
      triggerManual: "Manuell",
      triggerWebhook: "Webhook",
      statusRunning: "Läuft",
      statusSucceeded: "Beendet",
      statusFailed: "Fehlgeschlagen",
      statusInterrupted: "Unterbrochen"
    },
    laggards: {
      title: "Patch-Nachzügler",
      help: "Jamf-Patch-Titel mit den meisten Geräten hinter der aktuellen Version.",
      all: "Alle Titel",
      row: (behind: number, devices: number, onLatest: number, latest: string) =>
        `${behind} zurück · ${devices} ${devices === 1 ? "Gerät" : "Geräte"}, ${onLatest} auf aktuell ${latest}`,
      nobodyBehind: "Jedes Gerät mit einem zugeordneten Titel ist auf der aktuellen Version.",
      noCatalog: "Noch kein Jamf-Patch-Katalog — er kommt mit der ersten Katalog-Synchronisation.",
      failed: "Der Patch-Katalog konnte nicht geladen werden."
    },

    setupEyebrow: "Erste Schritte",
    setupTitle: "Bringen Sie Ihre Flotte nach Splunk",
    promise: "Ihr Flotteninventar: 40.000 Geräte in etwa 10 Minuten.",
    stepLabel: (step: number) => `Schritt ${step}`,
    stepOptional: "Optional",
    stepDone: "Erledigt",
    step1Title: "Jamf Pro verbinden",
    step1Body: "Richten Sie LoonInspect auf Ihren Jamf-Pro-Server und hinterlegen Sie API-Zugangsdaten mit Lesezugriff.",
    step1Action: "Verbindung hinzufügen",
    step2Title: "Erste Synchronisierung starten",
    step2Body:
      "Der erste Durchlauf holt alle Geräte, Gruppen und Anwendungen in diesen Pod. Er wird zur Basislinie, an der jede spätere Änderung gemessen wird.",
    step2Action: "Erste Synchronisierung starten",
    step3Title: "An Splunk senden",
    step3Body:
      "Fügen Sie ein Splunk-HEC-Ziel hinzu, dann wird alles, was LoonInspect erfasst, sofort weitergeleitet. Das können Sie auch später tun.",
    step3Action: "Ziel hinzufügen",

    firstSyncTitle: "Erste Synchronisierung läuft",
    syncTitle: "Synchronisierung läuft",
    syncFailedTitle: "Synchronisierung fehlgeschlagen",
    elapsedLabel: "Vergangen",
    devicesLabel: "Geräte",
    groupsLabel: "Gruppen",
    engineLog: "Engine-Protokoll",
    openConnection: "Verbindung öffnen",

    baselineEstablished: (utc: string) => `Basislinie erstellt ${utc}`,
    runPrefix: "Durchlauf",
    baselineCounts: (devices: number, groups: number, duration: string) =>
      `${devices.toLocaleString("de-DE")} Gerät${devices === 1 ? "" : "e"}, ` +
      `${groups.toLocaleString("de-DE")} Gruppe${groups === 1 ? "" : "n"} in ${duration}`,
    seeYourFleet: "Zur Geräteliste",

    // Handlungsbedarf (#106): die Aufgabenliste und die datierte Entwarnungszeile, die
    // die Zusicherung des Produkts ist, wenn nichts darauf steht. Alles hier bleibt eine
    // Vorlage – die grüne Zeile schreibt niemals eine KI (docs/v-never.md).
    attention: {
      title: "Handlungsbedarf",
      loading: "Wird geprüft…",
      allClear: (clock: string) => `Nichts erfordert Ihre Aufmerksamkeit · geprüft ${clock}`,
      checked: (clock: string) => `geprüft ${clock}`,
      // Alle Prüfungen verweigert. Weder Entwarnung noch Fehler — und ohne Uhrzeit: die
      // grüne Zeile trägt einen Zeitstempel, weil sie etwas bezeugt; hier wurde nichts
      // geprüft, also gibt es nichts zu datieren.
      blindTitle: "Nicht geprüft.",
      blindBody:
        "Ihre Rolle hat keinen Zugriff auf Verbindungen, Ziele und Systemstatus — daher wurde keine dieser Prüfungen ausgeführt. Das ist keine Entwarnung. Eine Administratorin oder ein Administrator kann die nötigen Berechtigungen erteilen.",
      kinds: {
        run_failed: "Synchronisierung fehlgeschlagen",
        destination_failing: "Zustellungen schlagen fehl",
        // Nicht „Nie gestartet“: das las sich als Aussage über die gesamte Laufzeit der
        // Sammlung. `next_due_at` wird beim Anfordern weitergestellt — passiert ist
        // also, dass niemand sie abgeholt hat.
        collection_overdue: "Nichts hat sie gestartet",
        inventory_stale: "Inventar ist veraltet",
        update_available: "Ein neueres Release ist verfügbar",
        // #101. „Neue App“ und nicht „nicht genehmigte App“: bekannt ist nur, dass der
        // Mac sie beim letzten Inventar nicht hatte — über eine Genehmigung weiß das
        // Produkt nichts. Name der App und Mac stehen daneben.
        new_app: "Neue App installiert"
      },
      // Der zusammengefasste Eintrag: ein ausgefallener Tick lässt binnen einer Stunde
      // jede aktivierte Sammlung überfällig werden, und fünf Zeilen mit fünf Namen
      // benennen nichts, was man reparieren kann.
      schedulerStalled: (count: number) =>
        `${count} Sammlungen wurden fällig und nichts hat sie gestartet — bitte die Zeitplanung prüfen`,
      // Der zusammengefasste Eintrag für veraltetes Inventar (#106, entschieden am
      // 2026-09-04): Veralten ist bauartbedingt korreliert — eine Zugangsberechtigung,
      // ein Netzwerkpfad, eine Zeitplanung für alle Sammlungen. Fünf Zeilen mit fünf
      // Namen belegten die ganze Liste, um eine einzige Tatsache zu wiederholen. Benannt
      // wird deshalb die Verbindung, nicht die Sammlungen.
      inventoryStalled: (count: number) =>
        `${count} Sammlungen haben die Flotte seit dem Doppelten ihres eigenen Zeitplans nicht gelesen — bitte die Verbindung prüfen`,
      // Der zusammengefasste Eintrag für fehlgeschlagene Durchläufe (#106, entschieden am
      // 2026-09-04). Dritte Anwendung derselben Regel: Auch hier ist die Ursache
      // bauartbedingt geteilt — eine Zugangsberechtigung, ein Netzwerkpfad, eine
      // Zeitplanung. Fünf Namen verdrängten sonst „Zustellungen schlagen fehl“ aus der
      // Liste, denn ein gerade ausgefallenes Ziel ist immer der jüngste Eintrag im
      // Bereich. Benannt wird deshalb die Verbindung, nicht die Sammlungen.
      syncsFailing: (count: number) =>
        `${count} Sammlungen sind bei ihrer letzten Synchronisierung fehlgeschlagen — bitte die Verbindung prüfen`,
      checkNames: {
        run_failed: "letzte Durchläufe",
        destination_failing: "Ziele",
        collection_overdue: "Zeitpläne der Sammlungen",
        inventory_stale: "Aktualität des Inventars",
        update_available: "Aktualisierungen",
        new_app: "neue Anwendungen"
      },
      couldNotCheck: (what: string) => `${what} konnten nicht geprüft werden`,
      // Die Fußzeile einer gekürzten Liste: N *zusätzlich* zu den fünf angezeigten.
      //
      // Nicht mehr „… erfordern Aufmerksamkeit“: das versprach einen Posteingang, den es
      // nicht gibt — in v0 ist keine Alarmseite vorgesehen (#101). Die Zahl mischt zudem
      // gekappte Zeilen aller Art mit ungeladenen Latches, hat also gar kein einzelnes
      // Ziel, auf das sie verweisen könnte.
      andMore: (count: number) =>
        `${count} ${count === 1 ? "weiterer Eintrag" : "weitere Einträge"}, nicht angezeigt`,
      // Die Beschriftung der Kennzahl in der Seitenleiste — bewusst nicht `andMore`:
      // hier ist die Zahl die ganze Liste, nicht deren Rest.
      badge: (count: number) =>
        `${count} ${count === 1 ? "Eintrag erfordert" : "Einträge erfordern"} Aufmerksamkeit`
    },

    // Die Statuszeile (#105). Eine Zeile pro Verbindung, nennt nur Tatsachen und wird
    // nie rot — eine überschrittene Schwelle ist ein Eintrag unter „Handlungsbedarf“
    // (#106), keine Farbe hier. Jede relative und jede Pluralform ist eine Funktion:
    // Deutsch stellt die Relation voran („vor 2 Std.“), eine im Bauteil angehängte
    // Endung ergäbe „2 Std. vor“.
    strip: {
      identity: (name: string, host: string) => `${name} (${host})`,
      devices: (n: number) => `${n.toLocaleString("de-DE")} Gerät${n === 1 ? "" : "e"}`,
      // Nicht „0 Geräte“: eine Verbindung ohne Sync-Status hat nicht null Geräte
      // gemessen, sondern noch gar nichts.
      noInventoryYet: "noch kein Inventar",
      inventoryAsOf: (utc: string, age: string) => `Inventar vom ${utc} (${age})`,
      agoNow: "gerade eben",
      agoMinutes: (n: number) => `vor ${n} Min.`,
      agoHours: (n: number) => `vor ${n} Std.`,
      agoDays: (n: number) => `vor ${n} ${n === 1 ? "Tag" : "Tagen"}`,
      fullSweep: "vollständiger Durchlauf",
      // Der Plural von „Durchlauf“ ist „Durchläufe“, nicht „Durchlaufe“ — eine
      // angehängte Endung reicht hier nicht, das Wort bekommt einen Umlaut.
      webhookSweepsSince: (n: number) => `+${n} Webhook-${n === 1 ? "Durchlauf" : "Durchläufe"} seitdem`,
      noFullSweepYet: "noch kein vollständiger Durchlauf",
      copied: "Job-ID kopiert",
      nextSweep: (when: string) => `nächster Durchlauf ${when}`,
      noScheduledSweep: "kein Durchlauf geplant",
      sweepsPaused: "Durchläufe pausiert",
      destinationOk: (name: string, utc: string) => `${name} OK ${utc}`,
      destinationLastDelivered: (name: string, utc: string) => `${name} zuletzt zugestellt ${utc}`,
      destinationNothingYet: (name: string) => `${name} noch nichts zugestellt`,
      loadError: "Der Verbindungsstatus konnte nicht geladen werden."
    },

    // Der Änderungs-Feed (#107). Der Bezugspunkt ist browser-lokal, der genannte
    // Zeitpunkt jedoch absolut und steht wörtlich in der Kopfzeile und in jedem Link.
    feed: {
      title: "Seit Ihrem letzten Besuch",
      loading: "Änderungen werden geladen\u2026",
      loadError: "Der Änderungs-Feed konnte nicht geladen werden.",
      summary: (changes: number, devices: number, since: string, notable: number) =>
        `${changes} ${changes === 1 ? "Änderung" : "Änderungen"} auf ${devices} ${devices === 1 ? "Gerät" : "Geräten"} seit ${since} (${notable} relevant)`,
      emptyAfterBaseline: "Basislinie erstellt \u2014 Änderungen erscheinen ab dem nächsten Sync.",
      emptyQuiet: "Keine relevanten Änderungen in diesem Zeitraum.",
      seeAll: "Alle Änderungen anzeigen"
    },

    // Der Stempel unter jeder Kachel mit einer Zahl (#117); das Alter liest die Uhr selbst.
    asOfStamp: (utc: string, age: string) => `Stand ${utc} (${age})`,

    // Die Bestandsansicht (#115) — was „/“ einem Konto ohne destination:read sagt.
    // Worte für jede Null, nie eine nackte Ziffer.
    inventory: {
      intro:
        "Ihre Rolle liest die Flotte, nicht die Pipeline, die sie transportiert. Dies ist, was LoonInspect über Ihre Geräte und die Anwendungen darauf aufgezeichnet hat.",
      // Keine leere Ansicht: hier wurde nichts gemessen und als null befunden.
      nothing:
        "Ihre Rolle kann weder Geräte noch Anwendungen lesen, daher hat diese Seite nichts zu zeigen — das ist nicht dasselbe wie eine leere Flotte. Eine Administratorin oder ein Administrator kann den nötigen Zugriff gewähren.",
      fleetTitle: "Geräte im Bestand",
      fleetCount: (n: number) => `${n.toLocaleString("de-DE")} Gerät${n === 1 ? "" : "e"}`,
      fleetNone: "Noch keine Geräte im Bestand",
      catalogTitle: "App-Katalog",
      catalogCounts: (entries: number, matched: number, unmatched: number) =>
        `${entries.toLocaleString("de-DE")} App${entries === 1 ? "" : "s"} · ` +
        `${matched.toLocaleString("de-DE")} einem Jamf-Patch-Titel zugeordnet, ${unmatched.toLocaleString("de-DE")} ohne Zuordnung`,
      catalogNone: "Noch keine Anwendungen im Katalog",
      topAppsTitle: "Am häufigsten installierte Apps",
      topAppsRow: (name: string, devices: number) =>
        `${name} · ${devices.toLocaleString("de-DE")} Gerät${devices === 1 ? "" : "e"}`,
      topAppsNone: "Noch keine Anwendungen erfasst",
      failed: "Konnte nicht geladen werden"
    },

    loading: "Wird geladen…",
    loadError: "Der Einrichtungsstatus konnte nicht geladen werden.",
    setupHiddenForRole: "Die Einrichtung dieses Pods wird von einer Administratorin oder einem Administrator verwaltet."
  },
  devices: {
    inventoryLinks: { attribute: "Attribut öffnen", single: "Andere Macs mit diesem Wert finden", match: "Andere Macs mit allen diesen Werten finden", base: "Attribut im aktuellen Gerätefilter ohne zusätzlichen Wertfilter öffnen", group: "Gruppe öffnen" },
    exportCsv: "CSV exportieren",
    exportCount: (count: number) => `CSV exportieren (${count} Gerät${count === 1 ? "" : "e"})`,
    preparingCsv: "CSV wird vorbereitet…",
    csvStarted: "CSV-Download gestartet.",
    csvFailed: "CSV konnte nicht heruntergeladen werden. Verbindung prüfen und erneut versuchen.",
    eyebrow: "Inventar",
    title: "Geräte",
    searchPlaceholder: "Hostname oder Seriennummer suchen...",
    staleChip: (since: string) => `Kein Check-in seit ${since}`,
    clearFilter: "Diesen Filter entfernen",
    carrierChip: (app: string) => `Läuft ${app}`,
    carrierChipUnnamed: "Läuft eine Anwendung",
    tailChip: "Verlässt die Flotte",
    leftChip: "Flotte verlassen",
    retiredChip: "Verbindung stillgelegt",
    showDeparted: "Ausgeschiedene anzeigen", // nicht "Abgemeldete" — das ist #184s Stilllegung
    // #535: Apps, nie über Apps summierte Funde. Die Unbekannten stehen als eigener String
    // daneben und werden nie ohne die Zahl gedruckt — eine "0" allein wäre der Freispruch,
    // den §4a verweigert.
    tableAppsWithFindings: "Apps mit Funden",
    appsWithFindings: (apps: number, kev: number) => `${apps} (${kev} KEV)`,
    appsOutsideCorpus: (apps: number) => `· ${apps} außerhalb`,
    noAppsRead: "Keine Apps gelesen",
    withFindingsChip: "Mit Funden",
    onKevChip: "Auf KEV",
    detail: {
      back: "Alle Geräte",
      computer: (mdm: string, externalId: string) => `${mdm}-Computer ${externalId}`,
      updateDevice: "Dieses Gerät aktualisieren",
      updating: "Wird aus Jamf aktualisiert…",
      updateHint: "Das zuletzt in Jamf gespeicherte Inventar dieses Computers abrufen.",
      updateSucceeded: "Aus Jamf aktualisiert. Inventar, Verlauf und Änderungen wurden neu geladen.",
      updateStale: "Jamf lieferte älteres Inventar. Das neuere gespeicherte Inventar wurde beibehalten.",
      updateFailed: "Die Geräteaktualisierung konnte nicht bestätigt werden. Seite zur Prüfung neu laden oder erneut versuchen.",
      loading: "Gerät wird geladen…",
      notFound: "Kein Gerät hat diese ID.",
      errorLoading: "Dieses Gerät konnte nicht geladen werden.",
      clocks: {
        inventory: (mdm: string) => `Inventar von ${mdm} gemeldet`,
        inventoryNone: (mdm: string) => `${mdm} hat für diesen Mac kein Inventar gemeldet`,
        checkIn: (mdm: string) => `${mdm} hat den Mac zuletzt gehört`,
        checkInNone: (mdm: string) => `${mdm} hat von diesem Mac noch nichts gehört`,
        seen: "LoonInspect hat ihn zuletzt gelesen",
        seenNone: "LoonInspect hat diesen Mac noch nicht gelesen",
        findings: "Befunde erstmals geprüft",
        findingsNone: "LoonInspect hat die Befunde dieses Macs noch nicht geprüft"
      },
      departure: {
        inTail: (mdm: string, since: string, leaves: string) => `Seit ${since} nicht mehr von ${mdm} zurückgegeben; verlässt die Flotte am ${leaves}.`,
        left: (mdm: string, since: string) => `Hat die Flotte verlassen – seit ${since} nicht mehr von ${mdm} zurückgegeben. Nichts wurde gelöscht: dieser Datensatz, seine Beobachtungen und die gesamte Änderungshistorie bleiben erhalten, und ein Sweep, der diesen Mac wieder nennt, holt ihn sofort zurück.`,
        retired: (when: string) =>
          `Die Verbindung dieses Mac wurde am ${when} stillgelegt, er gehört daher nicht mehr zur Flotte. Diese Seite zeigt, was LoonInspect zuletzt gelesen hat, und wird nicht mehr aktualisiert.`
      },
      lastRecordedChange: (when: string, level: string) => `Letzte aufgezeichnete Änderung: ${when} (${level})`,
      noRecordedChange: "Für diesen Mac wurde noch keine Änderung aufgezeichnet",
      recordedNote:
        "Aufgezeichnet, nicht geändert: die Änderungsverfolgung filtert beim Schreiben, also kann sich auf dem Mac etwas bewegen, ohne dass eine Zeile dahintersteht.",
      placement: {
        heading: "Zuordnung",
        managed: "Verwaltet",
        supervised: "Beaufsichtigt",
        osVersion: "OS-Version",
        site: "Standort",
        building: "Gebäude",
        department: "Abteilung",
        notSet: (mdm: string) => `In ${mdm} nicht gesetzt`,
        notRead: "Nicht gelesen",
        nameNotRead: (id: string) => `${id} (Name noch nicht gelesen)`
      },
      apps: {
        heading: "Anwendungen",
        count: (n: number) => `${n} installiert`,
        colName: "Name",
        colVersion: "Version",
        colJamfPatch: "Jamf Patch",
        colLoonInspect: "LoonInspect",
        colBundleId: "Bundle-ID",
        orderByPatch: "Nach Jamfs Patch-Status ordnen",
        empty: "Für diesen Mac wurden keine Anwendungen gemeldet",
        noTitle: "Kein Jamf-Patch-Titel passt zu dieser App",
        // #535: dieser Mac in Apps, neben dem Banner. Alle drei Zahlen oder keine.
        vulnRollup: (apps: number, kev: number, unknown: number) =>
          `${apps} App${apps === 1 ? "" : "s"} mit Funden · ${kev} auf KEV · ${unknown} außerhalb des Korpus`
      },
      eas: {
        heading: "Erweiterungsattribute",
        count: (n: number) => `${n} gemeldet`,
        colDefinition: "Definition",
        noMatches: "Keine Attribute entsprechen diesem Filter.",
        filter: "Attribute nach Name, ID oder Wert filtern…",
        columns: "Spalten",
        colValues: "Werte",
        colSource: "Quelle",
        colEnabled: (mdm: string) => `In ${mdm} aktiviert`,
        noValue: "Ohne Wert gemeldet",
        noName: "Name noch nicht gelesen",
        enabled: "Aktiviert",
        disabled: (mdm: string) => `In ${mdm} deaktiviert`,
        unknownEnabled: "Nicht gelesen",
        empty: "Für diesen Mac wurden keine Erweiterungsattribute gemeldet"
      },
      changes: {
        heading: "Letzte Änderungen",
        caption:
          "Jede aufgezeichnete Änderung, auch die im Flotten-Feed stummgeschalteten Stufen, datiert nach dem Abruf durch LoonInspect. Die Berichtszeit des Mac steht im Tooltip jeder Zeile und in der Spalte „Beobachtet“ der Änderungsseite.",
        colCollected: "Abgerufen",
        observedTitle: (mdm: string, when: string) => `Beobachtet (Berichtszeit des Mac in ${mdm}): ${when}`,
        all: "Alle Änderungen auf diesem Mac",
        loading: "Änderungen werden geladen…",
        errorLoading: "Die Änderungen dieses Macs konnten nicht geladen werden.",
        empty: "Für diesen Mac wurde noch keine Änderung aufgezeichnet.",
        noConnection: "Dieses Gerät hat keine Verbindung, daher lassen sich seine Änderungen nicht eingrenzen."
      },
      collected: {
        heading: "Erfasst, aber noch nicht auf dieser Seite",
        body: "Diese Abschnitte gehen heute mit device.inventory an Ihr SIEM und haben hier noch keinen Lese-Endpunkt."
      },
      observation: {
        heading: "Was das Ledger hält",
        loading: "Ledger wird gelesen…",
        errorLoading: "Das Ledger konnte für diesen Mac nicht gelesen werden.",
        observedAt: (when: string) => `Die aktuelle Beobachtung vom ${when}, Abschnitt für Abschnitt, wie das Ledger sie hält.`,
        neverObserved: "Das Ledger hat für diesen Mac noch keine Beobachtung aufgezeichnet; jeder Abschnitt unten sagt das.",
        present: "Gelesen",
        entries: (n: number) => `${n} ${n === 1 ? "Eintrag" : "Einträge"}`,
        empty: "Gelesen, und der Mac hat keinen gemeldet",
        notObserved: "Im Sweep, auf diesem Mac noch nicht beobachtet",
        outsideAperture: "Vom Sweep dieser Verbindung nicht gelesen",
        groupsHeading: "Gruppen",
        groupsNone: "Für diesen Mac ist keine Gruppenmitgliedschaft aufgezeichnet.",
        smart: "smart",
        static: "statisch",
        gone: (since: string) => `weg seit ${since}`,
        showAll: (n: number) => `Alle ${n} anzeigen`,
        showFewer: "Weniger anzeigen"
      }
    },
    osVersionPrefix: "Betriebssystemversion",
    osVersionOperators: {
      eq: "ist",
      lt: "älter als",
      lte: "gleich oder älter als",
      gt: "neuer als",
      gte: "gleich oder neuer als",
      regex: "entspricht Regex"
    },
    osVersionPlaceholder: "z. B. 14.5",
    osVersionRegexPlaceholder: "Regex, z. B. ^14\\.",
    sitePlaceholder: "Standort",
    buildingPlaceholder: "Gebäude",
    departmentPlaceholder: "Abteilung",
    managed: "Verwaltet",
    supervised: "Überwacht",
    any: "Alle",
    yes: "Ja",
    no: "Nein",
    tableHostname: "Hostname",
    tableSerial: "Seriennummer",
    tableOsVersion: "Betriebssystemversion",
    tableSite: "Standort",
    tableDepartment: "Abteilung",
    tableManaged: "Verwaltet",
    tableSupervised: "Überwacht",
    tableLastCheckIn: "Letzte Anmeldung",
    loading: "Lädt...",
    errorLoading: "Geräte konnten nicht geladen werden.",
    empty: "Keine Geräte entsprechen diesen Filtern.",
    total: (n: number) => `${n} Gerät${n === 1 ? "" : "e"} insgesamt`,
    pageOf: (page: number, pages: number) => `Seite ${page} von ${pages}`,
    previous: "Zurück",
    next: "Weiter"
  },
  applications: {
    eyebrow: "Geräte",
    title: "Anwendungen",
    description: "Über Ihre Flotte installierte Anwendungen, aggregiert aus dem synchronisierten Geräteinventar.",
    tabPatchPlans: "Patch-Pläne",
    tabInstalled: "Installierte Apps",
    tableName: "Name",
    tableBundleId: "Bundle-ID",
    tableDevices: "Geräte",
    tableVersions: "Versionen",
    tablePatch: "Jamf Patch",
    patchNoTitle: "Nicht in Jamf Patch",
    patchNone: "Kein Patch verfügbar",
    patchAvailableFor: (n: number, of: number) => `${n} von ${of} mit verfügbarem Patch`,
    patchCountHint: "Gezählt über die Geräte, deren Build zu einem Jamf-Patch-Titel passt.",
    searchPlaceholder: "Nach Name oder Bundle-ID filtern…",
    loading: "Anwendungen werden geladen…",
    errorLoading: "Anwendungen konnten nicht geladen werden.",
    empty: "Noch keine Anwendungen erkannt.",
    emptyStates: {
      noConnection: "Noch keine MDM-Verbindung. Legen Sie eine unter Einstellungen › Verbindungen an und starten Sie eine Synchronisierung.",
      noSync: "Noch keine Synchronisierung abgeschlossen. Anwendungen erscheinen nach dem ersten Durchlauf.",
      synced: "Die letzte Synchronisierung hat auf keinem Gerät Anwendungen gemeldet.",
      noMatch: "Keine Anwendung passt zu dieser Suche."
    } as Record<string, string>,
    total: (n: number) => `${n} Anwendung${n === 1 ? "" : "en"} insgesamt`,
    record: {
      back: "Alle Anwendungen",
      loading: "Anwendung wird geladen…",
      notFound: "Keine Anwendung hat diesen Schlüssel.",
      errorLoading: "Diese Anwendung konnte nicht geladen werden.",
      copy: "Kopieren",
      copied: "Kopiert",
      lookupKey: "Suchschlüssel",
      lookupKeyHint: "md5 aus Name und Bundle-ID: die Adresse des Datensatzes, keine Identität, die Jamf kennt.",
      answer: (builds: number, installs: number, patchable: number, lastReported: string) =>
        `${builds} Build${builds === 1 ? "" : "s"} · ${installs} Installation${installs === 1 ? "" : "en"} · ${patchable} mit verfügbarem Patch · zuletzt gemeldet ${lastReported}`,
      answerNone: "Kein Gerät meldet diese App derzeit.",
      allCarriers: "jedes Gerät, auf dem sie läuft",
      spreadHeading: "Versionsverteilung",
      colVersion: "Version",
      colDevices: "Geräte",
      colPatch: "Jamf Patch",
      colLatest: "Aktuell",
      colVuln: "Schwachstellen",
      colFirstSeen: "Zuerst gesehen",
      colLastSeen: "Zuletzt gesehen",
      colJudged: "Beurteilt",
      colCarriers: "Träger",
      colTitle: "Jamf-Titel",
      colReleased: "Veröffentlicht",
      carriers: "→ Geräte",
      notJudged: "Noch nicht beurteilt",
      rememberedHeading: "Ihr Katalog erinnert sich an diese App; kein Gerät meldet sie derzeit",
      rememberedRow: (version: string, lastSeen: string) => `${version} · zuletzt gesehen ${lastSeen}`,
      unlistedHeading: "Jamf listet diese, niemand hier führt sie aus",
      unlistedNone: "Kein Jamf-Patch-Titel passt zu dieser App, also gibt es keine Jamf-Liste zum Vergleichen.",
      unlistedTitleLoading: "Jamfs Liste wird gelesen…",
      unlistedAllCarried: (titles: number) =>
        `Jede Version, die Jamf für ${titles === 1 ? "diesen Titel" : `diese ${titles} Titel`} listet, läuft irgendwo in der Flotte.`,
      unlistedOthersCarried: (titles: number) =>
        `Jede Version, die Jamf für ${titles === 1 ? "den anderen Titel" : `die anderen ${titles} Titel`} listet, läuft irgendwo in der Flotte.`,
      titlesUnread: (n: number) =>
        n === 1
          ? "Dieser Jamf-Titel konnte nicht gelesen werden, daher fehlen seine Versionen in diesem Vergleich:"
          : `${n} Jamf-Titel konnten nicht gelesen werden, daher fehlen ihre Versionen in diesem Vergleich:`,
      titlesUnreadCheck: (n: number) =>
        n === 1
          ? "Öffnen Sie den Titel, um ihn erneut zu lesen. Schlägt das auch dort fehl, folgen Sie troubleshooting.md §6 Schritt 8."
          : "Öffnen Sie jeden Titel, um ihn erneut zu lesen. Schlägt das auch dort fehl, folgen Sie troubleshooting.md §6 Schritt 8."
    }
  },
  catalog: {
    tabLabel: "Katalog",
    description:
      "Jede App und Version, die die Flotte gezeigt hat, wann sie zuerst und zuletzt auf einem Gerät gesehen wurde und was der Jamf-Patch-Katalog dazu sagt.",
    summaryEntries: "Unterschiedliche App-Versionen",
    summaryInstalled: "Aktuell installiert",
    summaryMatched: "Jamf bekannt",
    summaryUnmatched: "Nicht im Jamf-Katalog",
    searchPlaceholder: "Nach Name, Bundle-ID, Version oder Jamf-Titel filtern…",
    filterAll: "Alle",
    filterMatched: "Jamf bekannt",
    filterUnmatched: "Nicht im Jamf-Katalog",
    installedOnly: "Nur aktuell installierte",
    tableName: "Name",
    tableBundleId: "Bundle-ID",
    tableVersion: "Version",
    tableDevices: "Geräte",
    tableFirstSeen: "Zuerst gesehen",
    tableLastSeen: "Zuletzt gesehen",
    tableJamfTitle: "Jamf-Titel",
    tableState: "Status",
    tableLatest: "Neueste",
    tableReleased: "Veröffentlicht",
    stateLatest: "Aktuell",
    stateBehind: "Veraltet",
    stateAhead: "Dem Katalog voraus",
    stateUnknown: "Unbekannter Build",
    behindSince: (since: string, missed: number | null) =>
      missed === null ? `seit ${since}` : `seit ${since} · ${missed} ${missed === 1 ? "Version" : "Versionen"} verpasst`,
    latestVersion: (version: string) => `aktuell ${version}`,
    sentenceSubjectHint: (title: string) => `Datum und Anzahl stammen vom Titel „${title}“.`,
    latestSubjectHint: (title: string) => `Die neueste Version des Titels „${title}“.`,
    titleNameNotRead: "Der Patch-Katalog enthält keinen Namen für diesen Titel; das ist die ID, die Jamf ihm gibt.",
    assumed: "angenommen",
    assumedHint:
      "Die Anforderungen dieses Titels prüfen ein Erweiterungsattribut. Der Katalog beurteilt eine App ohne Gerätefakten, daher wurde diese Prüfung als bestanden gelesen; die Zuordnung beruht auf dieser Annahme.",
    loading: "Katalog wird geladen…",
    errorLoading: "Der Katalog konnte nicht geladen werden.",
    empty: "Noch keine Apps katalogisiert – der Katalog füllt sich, sobald Geräte verarbeitet werden.",
    noMatches: "Keine Zeilen entsprechen diesem Filter.",
    filteredTotal: (shown: number, total: number) =>
      shown === total ? `${total} Zeile${total === 1 ? "" : "n"}` : `${shown} von ${total} Zeilen`,
    tableVuln: "Schwachstellen",
    refresh: "Aktualisieren",
    refreshing: "Wird aktualisiert…",
    refreshHint:
      "Jede App-Version dieser Organisation jetzt gegen den aktuellen Jamf-Katalog und den Schwachstellen-Korpus neu beurteilen, statt auf die stündliche Aktualisierung zu warten. Der Gerätefilter schränkt das nicht ein.",
    refreshed: (n: number) => `${n} ${n === 1 ? "App-Version" : "App-Versionen"} dieser Organisation neu beurteilt.`,
    refreshedNone:
      "Nichts neu zu beurteilen: Der Katalog dieser Organisation enthält noch keine App-Versionen. Er füllt sich, sobald Geräte verarbeitet werden.",
    refreshFailed:
      "Der Katalog konnte nicht neu beurteilt werden, und diese Instanz nannte keinen Grund; die Liste zeigt deshalb weiter die Antworten des letzten Durchlaufs. Prüfen Sie, ob LoonInspect erreichbar ist, und lesen Sie dann in docker compose logs app die Anfrage an /api/catalog/refresh, bevor Sie erneut Aktualisieren drücken."
  },
  // #536 — kein Rahmenwerk wird in diesem Block genannt; `compliance.test.ts` prüft das.
  compliance: {
    title: "Technischer Nachweis",
    connection: "Verbindung",
    start: "Zeitraum ab",
    asOf: "Stand",
    windowHint:
      "Beide Daten leer bedeutet die neunzig Tage vor der letzten Erfassung dieser Verbindung. Kein Datum wird auf die Daten beschnitten: Ein Zeitraum, der über das Beobachtete hinausreicht, wird mit nicht beobachteten Tagen beantwortet, nicht stillschweigend gekürzt.",
    show: "Bericht anzeigen",
    download: "Herunterladen",
    asking: "Beobachtungsjournal wird gelesen …",
    noConnections:
      "Keine Verbindung für einen Bericht: Die Verbindungen wurden gelesen, dieser Mandant hat keine. Eine wird unter Einstellungen › Verbindungen angelegt; der Bericht liest das Beobachtungsjournal, das eine Geräteerfassung darauf schreibt.",
    connectionsDenied:
      "Die Verbindungen konnten nicht gelesen werden: Dieses Konto hat das audit:read, mit dem diese Seite geöffnet wurde, aber nicht das connection:read, das die Liste der Auswahl braucht. Die Rolle Auditor hat beides — Rolle unter Einstellungen › Konten prüfen.",
    connectionsFailed:
      "Die Verbindungen konnten nicht gelesen werden; diese Auswahl ist also aus einem anderen Grund leer als einem leeren Mandanten. Erneut versuchen und, falls es bleibt, mit dem Build aus Einstellungen › Support melden.",
    failed: "Der Bericht konnte nicht gelesen werden. Erneut versuchen und, falls es bleibt, mit dem Build aus Einstellungen › Support melden.",
    headConnection: "Verbindung",
    headSource: "Gelesen aus",
    headWindow: "Zeitraum",
    headCatalogue: "Regelkatalog",
    headContract: "Vertragsversion",
    headClock: "Uhr",
    headNotVisible: "Von hier aus nicht sichtbar",
    catalogueAt: (version: number, rules: number) => `Version ${version}, ${rules} Regel${rules === 1 ? "" : "n"}`,
    readThisFirst: "Zuerst lesen",
    sumSaid:
      "Erfüllt plus nicht erfüllt plus nicht beobachtet ergibt genau den Zeitraum — für einen Mac unter einer Regel. Jede Zeile unten liegt über dieser Körnung, ihre letzte Zahl ist also der Zeitraum mal den darin zusammengefassten Zeilen: einmal je Mac in einer Regelzeile, einmal je Mac und Regel in der Flottenzeile. Es sind Mac-Tage, keine Kalendertage. Nicht beobachtet ist jede Strecke, die dieser Bericht nicht beantworten kann; ihre Teile stehen daneben, statt eingerechnet zu werden. Eine Regel, für die nichts gezählt werden konnte, fehlt hier, statt als Nullzeile zu erscheinen.",
    sumFault: (sum: number, window: number) =>
      `Die Summe geht nicht auf: Erfüllt plus nicht erfüllt plus nicht beobachtet ergibt ${sum} Sekunden gegenüber einem Zeitraum von ${window}. Das ist ein Fehler im Bericht und nicht die Rundung der Tage unten — diese Prüfung liest die exakten Sekunden. Die Zahlen werden trotzdem gezeigt; bitte mit Verbindung und Zeitraum melden (troubleshooting.md §17 Schritt 9).`,
    byRule: "Nach Regel",
    byDevice: "Nach Mac",
    fleet: "Jede Regel, jeder Mac",
    colRule: "Regel",
    colMac: "Mac",
    colMet: "Erfüllt",
    colUnmet: "Nicht erfüllt",
    colNotObserved: "Nicht beobachtet",
    colOfWhich: "davon",
    colTotal: "= Zeitraum × Zeilen",
    underOne: "unter einem Meldeintervall",
    days: (days: number) => `${days} Tag${days === 1 ? "" : "e"}`,
    parts: {
      notReported: "nicht gemeldet",
      noObservation: "keine Beobachtung",
      departed: "abgemeldet"
    }
  },
  vulnerabilities: {
    corpusHeading: (date: string) => `Schwachstellen-Korpus vom ${date}`,
    corpusHeadingNone: "Schwachstellen: nicht geprüft",
    corpusBody: (date: string) =>
      `Diese Apps wurden gegen einen Korpus vom ${date} geprüft. Alles, was seither veröffentlicht wurde, wurde nicht betrachtet; dieses Datum bewegt sich nur, wenn der Korpus aktualisiert wird.`,
    corpusBodyNone: "Für diese Organisation liegt keine Schwachstellenbewertung vor. Für Schwachstellenupdates über die Community ist kein Lizenzschlüssel erforderlich.",
    edge: (date: string) =>
      `Was dieser Korpus nicht abdeckt, wird benannt statt verschwiegen: Eine App, die er nicht kennt, steht auf außerhalb des Korpus, datiert auf den ${date} – nie auf null Schwachstellen.`,
    edgeNone: "Bis Schwachstellendaten vorliegen, ist die Gefährdung unbekannt.",
    stateCoveredClean: "Keine Funde",
    stateUnknownApp: "Außerhalb des Korpus",
    stateOff: "Nicht geprüft",
    stateOffReason: "hier antwortet kein Korpus",
    checkedAgainstCorpusOf: (date: string) => `geprüft gegen den Korpus vom ${date}`,
    notInCorpusOf: (date: string) => `nicht im Korpus vom ${date}`,
    findings: (count: number) => `${count} Fund${count === 1 ? "" : "e"}`,
    kev: (count: number) => `${count} auf der CISA-KEV-Liste`,
    oldestPublished: (days: number) => `ältester Fund vor ${days} Tag${days === 1 ? "" : "en"} veröffentlicht`,
    moreIds: (count: number) => `+${count} weitere`,
    idsCapped: "Liste gekürzt",
    // #482: beide Richtungen, denn die neuere Version kann mehr Funde tragen als die alte.
    updateCloses: (version: string, closes: number, opens: number) =>
      `Update auf ${version} schließt ${closes}, öffnet ${opens}`,
    updateNet: (version: string, net: number) =>
      net === 0
        ? `Update auf ${version} — keine Nettoänderung`
        : `Update auf ${version} — netto ${Math.abs(net)} ${net > 0 ? "weniger" : "mehr"} Fund${Math.abs(net) === 1 ? "" : "e"}`,
    updateNetHint:
      "Mindestens eine der beiden Fundlisten ist gekürzt; dies ist die Differenz der gezählten Gesamtwerte, nicht der Listen.",
    updateUnknown: (version: string, date: string) => `Update auf ${version}: nicht im Korpus vom ${date}`,
    whySummary: "Wie erhalte ich Schwachstellenbewertungen?",
    whyNoCorpus: "Für Community-Updates kann ein Administrator unter Einstellungen › Datenfreigabe die zu übermittelnden Daten prüfen und eine Freigabestufe wählen. Bei ausgeschalteter Freigabe kann die Standardinstallation diese Apps nicht bewerten.",
    whyNoSwitch: "Ist die Freigabe bereits aktiv, prüfen Sie unter Datenfreigabe den letzten Austausch. Bewertungen erscheinen, sobald für diese Organisation ein nutzbarer Schwachstellenkorpus vorliegt. Dann zeigt der Hinweis das Datum der verwendeten Daten.",
    paidAccess: "Diese Installation bietet auch kostenpflichtige Updates ohne Datenfreigabe an. Aktivierung, Aktualisierungsstatus und ausgewählten Korpus finden Sie unter",
    whyLink: "Zugang zu Schwachstellenbewertungen und Fehlerbehebung",
    eyebrow: "Sicherheitslage",
    pageTitle: "Schwachstellen",
    pageDescription:
      "Jeder Build in der Flotte, zu dem der Korpus Funde hat – am stärksten exponiert zuerst: zunächst die auf der CISA-KEV-Liste, dann die auf den meisten Macs. Die Antwort gilt pro Build, nicht pro Mac: Jeder Mac mit diesem Build trägt dessen Funde.",
    searchPlaceholder: "Nach App-Name, Bundle-ID oder Version suchen",
    mostExposed: "Am stärksten exponiert",
    mostExposedHint: "Zuerst CISA KEV, dann die meisten Macs, dann die meisten Funde.",
    seeAll: (total: number) => `Alle ${total} anzeigen`,
    notYetJudged:
      "Ein Korpus ist geladen, und die Apps dieser Organisation werden gerade dagegen geprüft — das geschieht in dem Moment, in dem ein Korpus eintrifft; die stündliche Aktualisierung ist die Rückfallebene. Nach einer Stunde immer noch hier? Geräte › Anwendungen › Katalog › Aktualisieren führt sie jetzt aus.",
    loading: "Wird geladen…",
    errorLoading: "Die Schwachstellenliste konnte nicht geladen werden.",
    noFindings: "Zu keinem Build in der Flotte hat dieser Korpus einen Fund.",
    noMatches: "Kein Build mit Funden passt zu dieser Suche.",
    colBuild: "Build",
    colFindings: "Funde",
    colKev: "KEV",
    colMacs: "Macs",
    // Die Spalte nennt das Veröffentlichungsdatum des ältesten Funds, nicht den Fund selbst —
    // wie `oldestPublished` weiter oben.
    colOldest: "Ältester Fund veröffentlicht",
    colSeenHere: "Hier gesehen seit",  // #591: zwei Uhren — Welt-Uhr oben, Container-Uhr hier.
    colFix: "Behebung",
    bandCritical: "Krit",
    bandHigh: "Hoch",
    bandMedium: "Mittel",
    bandLow: "Niedrig",
    days: (days: number) => `${days} Tag${days === 1 ? "" : "e"}`,
    pageOf: (page: number, pages: number) => `Seite ${page} von ${pages}`,
    previous: "Zurück",
    next: "Weiter",
    noRows: "Kein Build in diesem Katalog passt zu diesem Filter.",
    exploreByApp: "Nach App erkunden",
    popularFilters: "Häufige Filter",
    filterKev: "Auf CISA KEV",
    filterCritical: "Kritisch",
    longestExposed: "Am längsten exponiert",
    longestExposedHint: "Das älteste Veröffentlichungsdatum zuerst: wie lange die Flotte den Fund schon trägt — eine Achse, die eine Mac-Flotte hat und eine Cloud-Umgebung nicht. Immer die Builds mit Funden: Ein Chip unter „Häufige Filter“ schränkt die Rangliste ein, nie diese Liste.",
    longestExposedNone: "Kein Build mit Funden trägt hier ein Veröffentlichungsdatum.",
    longestExposedFailed: "Die Liste der am längsten exponierten Builds ließ sich nicht lesen und wird daher nicht gezeigt. Sie ist eine eigene Abfrage, unabhängig von der Liste darüber; laden Sie die Seite neu.",
    // #532 — kein Gesamtwert über diese Zeilen: Jede Zeile nennt, was ihr eigenes Update
    // schließt (§4g).
    easilyPatchable: "Leicht zu patchen",
    easilyPatchableHint:
      "Updates, die mehr Funde schließen als sie öffnen — zuerst die, die die meisten Macs erreichen. Eine Version, deren Update mehr öffnen als schließen würde, steht hier gar nicht: Ein Update, das mehr kostet als es bringt, ist nicht das nächste, was man ausrollt.",
    easilyPatchableNone:
      "Keine Version hier hat ein Update, das mehr Funde schließt als es öffnet. Entweder wurde noch keine neuere Version gegen diesen Korpus geprüft, oder die neueren Versionen tragen mehr als die Versionen in der Flotte.",
    easilyPatchableFailed: "Die Liste „Leicht zu patchen“ ließ sich nicht lesen und wird daher nicht gezeigt. Sie ist eine eigene Abfrage; laden Sie die Seite neu.",
    colUpdateTo: "Update auf",
    colCloses: "Schließt",
    filterPatchable: "Leicht zu patchen",
    filterNoFixPath: "Kein Jamf-Fixpfad",
    // Leer heißt hier: gute Nachricht. Nicht auf „Zu keinem Build in der Flotte …“ zurückfallen
    // — das ist eine Aussage über die Flotte unter einer Liste, die sie eingeschränkt hat.
    noFixPathNone:
      "Zu jedem Build mit Funden gibt es hier einen passenden Jamf-Patch-Titel, keiner bleibt ohne Fixpfad. Dieser Filter ist leer, nicht die Flotte: Ohne den Chip erscheinen die Builds mit Funden selbst.",
    closesExact: (closes: number, opens: number) => `${closes} · öffnet ${opens}`,
    closesNet: (net: number) => `netto ${net} weniger`,
    byTheNumbers: "In Zahlen",
    numbersAsOf: (date: string) => `Stand der Aufzeichnung vom ${date}`,
    numbersRun: (id: string) => `Vollständiger Durchlauf ${id}`,
    numAppsAffected: "Builds mit Funden",
    numAppsKev: "Builds auf CISA KEV",
    numAppsUnknown: "Builds außerhalb des Korpus",
    numDevicesAffected: "Macs, die einen tragen",
    // #591: Funde und nicht Macs — ein Mac mit einer ID über zwei Apps sind zwei Funde.
    numFindingsOpen: "Offene Funde",
    numFindingsNew: "In 24 h eröffnet",
    numFindingsResolved: "In 24 h geschlossen",
    numbersAbsence: "Ein Schlüssel ohne Zeile galt in jener Nacht nicht und ist nie null: Die vier Build-Zahlen werden erst geschrieben, wenn ein Korpus diese Organisation geprüft hat, die drei Fund-Zahlen erst, wenn ein Mac seit Anlage des Fundregisters erfasst wurde. Ein Strich sagt also, dass die Aufzeichnung nichts zu sagen hatte — nicht, dass die Antwort keine war.",
    numbersFailed: "Die nächtliche Aufzeichnung ließ sich nicht lesen; diese Zahlen werden daher nicht gezeigt.",
    searchIdHint: "Das ist eine Fund-ID. Drücken Sie die Eingabetaste, um sie nachzuschlagen — die Listen unten durchsuchen Namen, Bundle-IDs und Versionen, was keine ID ist.",
    // #534 — der KI-Hebel am Suchfeld. Alles, was er mit der Prompt-Leiste teilt, steht in
    // deren eigenen Worten (`changes.prompt`); hier steht nur, was dieser Seite gehört.
    aiLever: "KI",
    aiLeverName: "der KI-Hebel",
    aiLabel: "Zu diesen Builds fragen",
    aiPlaceholder: "Welche Apps stehen auf der CISA-KEV-Liste?",
    aiHint:
      "Ihre Frage geht an das hier gewählte Modell und setzt die Filter dieser Seite. Nichts über Ihre Macs verlässt den Pod, und jede Zahl unten wird hier gezählt, nicht vom Modell.",
    aiForApp: (q: string) => `Apps, die zu „${q}“ passen`,
    aiShowing: (what: string) => `Zeigt ${what}.`,
    aiWouldShow: (what: string) => `Würde ${what} zeigen.`,
    aiTotal: (total: number) => `${total} Build${total === 1 ? " passt" : "s passen"}.`,
    aiNone: "Kein Build passt.",
    lookupIntro: "Builds auf dieser Flotte, deren Antwort diese ID nennt — eine Zeile pro Build, nicht pro Mac.",
    lookupLoading: "Diese ID wird nachgeschlagen…",
    lookupFailed: "Diese ID konnte nicht nachgeschlagen werden.",
    lookupNvd: "Diese CVE bei der NVD öffnen",
    lookupNvdNotice: "Dieses Produkt nutzt die NVD-API, wird von der NVD aber weder unterstützt noch zertifiziert. Der Link öffnet sich in Ihrem Browser; dieser Container ruft die NVD nie auf.",
    lookupCapped: (builds: number) =>
      builds === 1 ? "1 Build trägt mehr Funde, als seine Liste nennt; eine ID jenseits der Grenze wird dort mitgezählt und hier nicht gefunden."
        : `${builds} Builds tragen mehr Funde, als ihre Listen nennen; eine ID jenseits der Grenze wird dort mitgezählt und hier nicht gefunden.`,
    // #591 — die beiden Uhren des Fundregisters. ZUERST: wann dieser Container die ID erstmals auf einem Mac sah;
    // ZULETZT: Stand der letzten Beobachtung des Macs. `detectedNone` ist die Abwesenheit.
    detected: (first: string, last: string) => `Hier erstmals erfasst am ${first} · zuletzt erfasst am ${last}.`,
    detectedMacs: (open: number, ever: number) =>
      `${open === 1 ? "1 Mac trägt sie noch" : `${open} Macs tragen sie noch`}, von ${ever} jemals — Stand der letzten Beobachtung des jeweiligen Macs, nicht von jetzt.`,
    detectedNone: "Hier nicht per ID nachgehalten. Nichts hat diese ID auf einem Mac erfasst, es gibt also keine erste oder letzte Erfassung zu zeigen — was nicht dasselbe ist wie keine Macs: Ein Mac, der seit Anlage des Fundregisters nicht inventarisiert wurde, hat noch nichts erfasst, und eine ID jenseits der Listengrenze eines Builds wird nie erfasst.",
    lookupNothing: "Keine Antwort eines Builds nennt hier diese ID. Das ist keine Aussage darüber, dass Ihre Flotte frei davon wäre: Eine gekürzte Liste nennt weniger IDs, als ihr Build trägt, und ein Build außerhalb des Korpus wurde nie geprüft."
  },
  submissions: {
    // #623: Abdeckung anfragen und der Dialog beider Arten. „Falsche Zuordnung melden“ hängt seine Schlüssel unten an.
    notAssessed: "Diese installierte Version wird vom aktuellen Feed nicht geprüft.", requestCoverage: "Abdeckung anfragen", title: { coverage: "Abdeckung anfragen", correction: "Falsche Zuordnung melden" },
    urlLabel: "Öffentliche Seite zu dieser Anwendung (optional, nur https)", urlHttps: "Verwenden Sie eine Adresse, die mit https:// beginnt, ohne Leerzeichen und Nicht-ASCII-Zeichen.",
    textLabel: "Was sollte die prüfende Person wissen? (optional)", counter: (used: number, limit: number) => `${used} von ${limit} Zeichen`, contactLabel: "Kontakt für Rückfragen zu diesem Fall (optional)",
    guidance: "Was Sie hier schreiben, verlässt diese Instanz. Lassen Sie Gerätenamen und Seriennummern, Benutzernamen, Dateipfade, Flottenzahlen und Zugangsdaten weg.",
    preview: "Vorschau", previewFirst: "Die Vorschau zeigt genau, was Senden überträgt. Nach jeder Änderung an einem Feld oben ist eine neue Vorschau nötig.",
    caseKey: "Senden fügt ein Feld hinzu, case_key: einen Schlüssel, den diese Instanz für diesen Fall erzeugt und behält. Er wird nie angezeigt.",
    excluded: (bundleId: string, pattern: string) => `${bundleId} passt auf „${pattern}“ unter den ausgeschlossenen Bundle-IDs der Datenfreigabe dieser Organisation.`,
    override: "Diesen einen Fall trotzdem senden: eine einmalige Ausnahme. Die Ausschlussliste bleibt, wie sie ist.",
    permission: "Ich erlaube, nur diesen einen Fall zu senden, zur internen Untersuchung und zur Verbesserung der Sicherheitsinformationen. Für die Veröffentlichung der Identität einer privaten App ist eine gesonderte Erlaubnis nötig. Das ändert keine laufende Einwilligung und begründet keinen Anspruch auf Updates.",
    send: "Senden", close: "Schließen", state: (word: string) => `Stand des Falls: ${word}`, follow: "Diesen Fall unter Einstellungen › Datenfreigabe › Informationszugang verfolgen.",
    failed: "Die Anfrage ist fehlgeschlagen, und diese Instanz nannte keinen Grund. Versuchen Sie es erneut: Ein wiederholtes Senden erreicht denselben offenen Fall, nie einen zweiten. Schlägt es weiter fehl, lesen Sie docker compose logs app.",
    // Falsche Zuordnung melden (#623): ein Fund eines geprüften Builds, gesendet mit dem Release, das ihn ergab.
    reportMatch: "Falsche Zuordnung melden", findingLabel: "Der Fund, der auf diesen Build nicht zutrifft",
    // Die Textregel (#623; Support #17, Entscheidung 6, entschieden am 2026-09-27), vor der Vorschau geprüft.
    hiddenCharacter: (field: string, code: string, at: number) =>
      `${field} enthält an Stelle ${at} das Zeichen ${code}, das ein Fall nicht übertragen kann: kein Formatzeichen außer den Verbindern U+200C und U+200D, ` +
      `kein unpaariges Surrogat, kein Zeilen- oder Absatztrenner und kein Steuerzeichen${field === "text" ? " außer Zeilenumbruch und Tabulator" : ""}. ` +
      (field === "text" || field === "contact" ? "Löschen Sie es, dann öffnen Sie die Vorschau." : "Es stammt aus dem Inventar, daher kann dieser Build nicht gesendet werden.")
  },
  fleetCatalog: {
    tabLabel: "Fleet-Katalog",
    eyebrow: "Geräte › Anwendungen",
    title: "Fleet-Katalog",
    titlesHeading: "Alle Fleet-Titel",
    description:
      "Die Mac-Apps, die Fleet pflegt, mit Fleets neuester Version neben dem, was diese Organisation installiert hat. Einmal täglich aus Fleets Repository auf GitHub gelesen; die Versionsgeschichte der hier installierten Titel wird langsam im Hintergrund gelesen.",
    checkNow: "Jetzt prüfen",
    checking: "Wird geprüft...",
    checkError: "Die Prüfung wurde nicht abgeschlossen. Versuchen Sie es erneut.",
    loading: "Wird geladen...",
    errorLoading: "Fleets Katalog konnte nicht geladen werden.",
    searchPlaceholder: "Name, Bundle-ID, Version suchen...",
    installedOnly: "Nur hier installierte Titel",
    installedOnlyHint:
      "Blendet Fleets Titel aus, die auf keinem der Macs sind, die der Gerätefilter oben auswählt. Ein Titel wird über die exakte Bundle-ID einer installierten App zugeordnet.",
    tableName: "Name",
    tableBundleId: "Bundle-ID",
    tableLatestVersion: "Fleets neueste",
    tableDeviceCount: "Macs mit App",
    tableScopedCount: "Macs im Gerätefilter",
    tableScopedCountHint:
      "Wie viele der Macs, die der Gerätefilter oben auswählt, die Bundle-ID dieses Titels tragen. „Macs mit App“ zählt die ganze Organisation. Titel mit derselben Bundle-ID, etwa eine Version und ihr ESR-Kanal, zählen dieselben Macs.",
    scopedUnknown: "Unbekannt",
    scopedUnknownHint: "Fleet hat diesen Titel aufgenommen, nachdem die Zahlen für diesen Gerätefilter gelesen wurden. Laden Sie die Seite neu, um ihn zu zählen.",
    buildPlan: "Patch-Plan erstellen",
    tableDevicesBehind: "Macs im Rückstand",
    tableVersionChanged: "Version zuletzt geändert",
    notMoved: "Seit dem ersten Lesen nicht",
    notMovedHint:
      "Fleets Version dieses Titels hat sich nicht geändert, seit diese Instanz ihn zum ersten Mal gelesen hat; es gibt daher keine frühere Version zu zeigen.",
    movedFrom: (at: string, previous: string) => `${at}, von ${previous}`,
    sinceFirstListed: (at: string) => `${at}, als Fleet ihn erstmals führte`,
    inCatalogSinceHint:
      "Wann Fleets Katalog diese Version übernommen hat: das Datum des ersten Commits in Fleets Repository, der sie enthielt. Fleet übernimmt Versionen von Homebrew, daher liegt dies meist Stunden bis einen Tag nach der Veröffentlichung durch den Hersteller, nie davor.",
    notDated: "Ohne Datum",
    historyToggleHint: "Versionsgeschichte dieses Titels ein- oder ausblenden",
    historyToggleLabel: (name: string) => `Versionsgeschichte von ${name}`,
    sourceLink: "Fleet-Quelle ↗",
    sourceLabel: (name: string) => `Fleet-Quelle von ${name} auf GitHub öffnen (im Browser)`,
    historyProgress: (read: number, installed: number) =>
      `Versionsgeschichte: ${read} von ${installed} hier installierten ${installed === 1 ? "Titel" : "Titeln"} gelesen. Die übrigen werden im Hintergrund gelesen, etwa einer alle zwei Minuten, die am häufigsten installierten zuerst.`,
    historyFailed: (at: string) => `Das letzte Lesen der Versionsgeschichte, ${at}, wurde nicht abgeschlossen.`,
    historyErrorLoading: "Die Versionsgeschichte dieses Titels konnte nicht geladen werden.",
    historyReadError: "Das Lesen wurde nicht abgeschlossen. Versuchen Sie es erneut.",
    historyNotRead:
      "Noch nicht gelesen. Der Hintergrund liest die Geschichte der hier installierten Titel, einen nach dem anderen; „Geschichte lesen“ liest diesen jetzt.",
    historyReadWhole: (readAt: string, since: string) =>
      `Gelesen ${readAt}, zurück bis ${since}, als Fleet diesen Titel erstmals führte.`,
    historyReadFrom: (readAt: string, since: string) =>
      `Gelesen ${readAt}, zurück bis ${since}. Fleets Geschichte dieses Titels reicht weiter zurück, als dieses Lesen kam.`,
    historyDatesNote:
      "Die Daten zeigen, wann Fleets Katalog jede Version übernommen hat, laut Fleets Commits auf GitHub; es sind nicht die Veröffentlichungsdaten des Herstellers. Jedes verweist auf seinen Commit.",
    historyRead: "Geschichte lesen",
    historyReadAgain: "Erneut lesen",
    historyReading: "Wird gelesen...",
    historyNoVersions: "Das Lesen fand keine Version, die es datieren konnte.",
    historyVersion: "Version",
    historyInCatalog: "In Fleets Katalog",
    historyReplaced: "Ersetzte",
    historyReplacedNone: "keine",
    historyReadNothing: (readAt: string) => `Gelesen ${readAt}.`,
    historyCommitLabel: (at: string, sha: string) => `${at}: Commit ${sha} in Fleets Repository (öffnet in neuem Tab)`,
    historySearch: "Fleet-Version suchen",
    historySearchNone: "Keine datierte Version passt zu dieser Suche.",
    historyManifest: "Manifest zu diesem Commit",
    historyManifestLabel: (version: string) => `Manifest zu diesem Commit für ${version}, Fleets Manifest beim Commit, der diese Version datiert hat`,
    historyCompare: (version: string) => `${version} vergleichen`,
    historyTargetColumn: "Fleet-Ziel",
    cadenceTitle: "Updatehäufigkeit",
    cadenceRecent: (weeks: number) => `Datierte Versionen in den letzten ${weeks} Wochen`,
    cadenceMedianGap: "Medianabstand zwischen datierten Versionen, ganze Geschichte",
    cadenceDays: (days: string, one: boolean) => `${days} ${one ? "Tag" : "Tage"}`,
    cadenceChartLabel: (count: string, weeks: number, through: string) =>
      `Balkendiagramm datierter Fleet-Versionen je Woche: ${count} in den ${weeks} Wochen bis ${through} (UTC). Die Tabelle darunter listet jede Version.`,
    cadenceGaps:
      "Diese Geschichte hat Lücken; die Zahlen umfassen daher nur die Versionen, die sie datieren konnte. Die Statuszeile des Lesens unter diesem Diagramm nennt den Grund.",
    notDatedHint:
      "Die Versionsgeschichte dieses Titels ist gelesen, konnte die neueste Version aber nicht datieren: Das Lesen hat ihr Eintreffen nicht gesehen. Öffnen Sie den Titel für den Grund.",
    statusNever:
      "Fleets Katalog wurde noch nicht gelesen. Die erste Prüfung läuft innerhalb einer Stunde, nachdem das Flag eingeschaltet wurde.",
    statusRead: (at: string, count: number) =>
      `Geprüft ${at}: Fleets Katalog hatte sich geändert und wurde gelesen. Er führt ${count} ${count === 1 ? "Mac-App" : "Mac-Apps"}.`,
    statusUnchanged: (at: string, count: number, changedAt: string) =>
      `Geprüft ${at}: seit ${changedAt} hatte sich nichts geändert. Fleets Katalog führt ${count} ${count === 1 ? "Mac-App" : "Mac-Apps"}.`,
    statusSource: (source: string) => `Quelle: ${source} auf GitHub.`,
    statusFailed: (at: string) => `Die letzte Prüfung, ${at}, hat keine Antwort erhalten.`,
    statusFailedHeld: (count: number, changedAt: string) =>
      count === 1
        ? `Der eine hier gehaltene Titel ist auf dem Stand vom ${changedAt}. Die nächste Prüfung folgt innerhalb einer Stunde.`
        : `Die ${count} hier gehaltenen Titel sind auf dem Stand vom ${changedAt}. Die nächste Prüfung folgt innerhalb einer Stunde.`,
    statusFailedNothingHeld: "Es wurde noch nichts gelesen. Die nächste Prüfung folgt innerhalb einer Stunde.",
    emptyFlagOff: "Der Fleet-Katalog ist für diese Organisation aus.",
    emptyNeverChecked: "Noch nichts aufzulisten: Fleets Katalog wurde noch nicht gelesen.",
    emptyNeverCheckedCanCheck:
      "Noch nichts aufzulisten: Fleets Katalog wurde noch nicht gelesen. „Jetzt prüfen“ liest ihn.",
    emptyNeverRead:
      "Noch nichts aufzulisten: Bisher konnte keine Prüfung Fleets Katalog lesen. Der Grund steht oben.",
    emptyNoneInstalled: (count: number) =>
      `Fleet führt ${count} ${count === 1 ? "Mac-App" : "Mac-Apps"}, und keine ist auf einem Mac, den der Gerätefilter oben auswählt. Erweitern Sie den Filter, oder deaktivieren Sie „Nur hier installierte Titel“, um den ganzen Katalog zu sehen.`,
    emptyNoMatchInstalled:
      "Kein installierter Titel passt zu dieser Suche. Deaktivieren Sie „Nur hier installierte Titel“, um den ganzen Katalog zu durchsuchen.",
    emptyNoMatch: "Kein Titel passt zu dieser Suche.",
    footer: (shown: number, total: number, installed: number) =>
      `${shown} angezeigt · ${total} in Fleets Katalog · ${installed} hier installiert`,
    licenceNote:
      "Fleet veröffentlicht diesen Katalog unter der Lizenz im Ordner ee/ seines Repositorys; sie besagt, dass der Produktiveinsatz ein Fleet-Abonnement erfordert. LoonInspect behält von jedem Titel Name, Bundle-ID und Versionen, mit Datum und Commit jeder Version, und sonst nichts.",
    licenceLink: "Lizenz lesen"
  },
  jamfPatch: {
    tabLabel: "Jamf Patch",
    eyebrow: "Geräte › Anwendungen",
    title: "Jamf Patch",
    description: "Software-Titel aus dem Jamf-Patch-Katalog, stündlich synchronisiert.",
    tableName: "Name",
    appNameDerived: "Name aus der Patch-Definition",
    appNameDerivedHint:
      "Jamf veröffentlicht für diesen Titel keinen App-Namen. LoonInspect hat ihn aus der killApps-Liste der Patch-Definitionen dieses Titels gelesen — der App, die ein Update schließen muss. Nennt ein Titel mehrere Apps zu einer Bundle-ID, wird die erste genommen: das kann daneben liegen, aber nie falsch zuordnen — ein Name, den kein Mac meldet, trifft nichts.",
    appNameUnnamed: "Kein App-Name",
    appNameUnnamedHint:
      "Für diesen Titel nennt nichts eine App — weder Jamfs eigenes Feld noch seine Patch-Definitionen. Seine Versionen werden deshalb nur über Bundle-ID und Version zugeordnet, nie über den App-Namen.",
    tablePublisher: "Herausgeber",
    tableBundleId: "Bundle-ID",
    tableCurrentVersion: "Aktuelle Version",
    tableDeviceCount: "Geräte mit App",
    tableDevicesOnLatest: "Geräte auf neuester Version",
    tableLastModified: "Zuletzt geändert",
    tableSyncedAt: "Zuletzt synchronisiert",
    syncNow: "Jetzt synchronisieren",
    syncing: "Synchronisiert...",
    syncError: "Synchronisierung fehlgeschlagen. Bitte erneut versuchen.",
    searchPlaceholder: "Name, Herausgeber, Bundle-ID, Version suchen...",
    searchModeExact: "Exakt",
    searchModeRegex: "Regex",
    searchModeFuzzy: "Unscharf",
    loading: "Lädt...",
    errorLoading: "Jamf-Patch-Titel konnten nicht geladen werden.",
    empty: "Noch keine Jamf-Patch-Titel synchronisiert.",
    noMatches: "Keine Titel entsprechen dieser Suche.",
    onlyWithDevices: "Nur Titel mit Geräten",
    onlyWithDevicesHint:
      "Blendet Titel aus, deren Spalte „Geräte mit App“ 0 zeigt. Ein Titel zeigt 0, wenn keinem Gerät eine App zugeordnet ist; manche Titel, etwa Mozilla Firefox, werden nie zugeordnet.",
    emptyNoneWithDevices: (hidden: number) =>
      `Noch hat kein Titel ein Gerät. Alle ${hidden} sind durch „Nur Titel mit Geräten“ ausgeblendet.`,
    emptyMatchesOnlyWithoutDevices: (hidden: number) =>
      hidden === 1
        ? "Kein Titel mit Geräten entspricht dieser Suche. 1 Titel ohne Gerät entspricht ihr; entfernen Sie das Häkchen bei „Nur Titel mit Geräten“, um ihn zu sehen."
        : `Kein Titel mit Geräten entspricht dieser Suche. ${hidden} Titel ohne Gerät entsprechen ihr; entfernen Sie das Häkchen bei „Nur Titel mit Geräten“, um sie zu sehen.`,
    hiddenWithoutDevices: (hidden: number) => `${hidden} ohne Gerät ausgeblendet`,
    total: (n: number) => `${n} Titel insgesamt`,
    filteredTotal: (shown: number, total: number) =>
      shown === total ? `${total} Titel insgesamt` : `${shown} von ${total} Titeln`,
    policy: {
      heading: "Erklärte Patch-Richtlinie",
      loading: "Erklärte Richtlinie wird geladen…",
      errorLoading: "Die erklärte Richtlinie konnte nicht geladen werden.",
      none: "Für diese Organisation wurde keine Patch-Richtlinie erklärt.",
      state: "Richtlinie erklären",
      edit: "Bearbeiten",
      save: "Speichern",
      cancel: "Abbrechen",
      saveError: "Die Richtlinie konnte nicht gespeichert werden.",
      placeholder: "z. B. Wir verlangen jedes Update auf die neueste Version innerhalb von zwei Wochen, oder die neueste, die die Hardware unterstützt, wenn sie keine unterstützte Version erreicht.",
      statedBy: (by: string, when: string) => `Erklärt von ${by}, ${when}`,
      unknownAuthor: "einem Administrator",
      boundary:
        "Die Erklärung ist für die Lesenden und setzt keinen Schwellenwert: nichts wird an ihrem Wortlaut gemessen. Nur eine bestätigte Regel urteilt, und nur in den Zahlen unter „Außerhalb der Richtlinie“."
    },
    presets: {
      pick: "Von einer veröffentlichten Anforderung ausgehen:",
      none: "Keine: Grenzen selbst eintragen",
      option: (framework: string, document: string) => `${framework}: ${document}`,
      source: (framework: string, document: string, published: string, section: string) =>
        `${framework}: ${document} (${published}), ${section}.`,
      readSource: "Quelle lesen",
      verifiedOn: (when: string) => `Die Zahlen wurden am ${when} aus dem Text des Herausgebers gelesen.`,
      changed:
        "Die Felder sagen nicht mehr, was diese Anforderung sagt; die Regel wird als eigene bestätigt, ohne Quelle.",
      drawnFrom: "Abgeleitet aus",
      basisIsNotAVerdict:
        "Daher stammen die Zahlen der Regel. Das ist keine Aussage über das Schema oder darüber, ob die Organisation es erfüllt.",
      entries: {
        "cyber-essentials-3.3": {
          requires:
            "Was der Text verlangt: Updates innerhalb von 14 Tagen nach Veröffentlichung, wenn sie Schwachstellen beheben, die der Hersteller als kritisch oder hohes Risiko einstuft, die nach CVSS v3 mit 7 oder höher bewertet sind oder deren Schweregrad der Hersteller nicht nennt. 14 Tage für jedes Update werden empfohlen, aber nicht verlangt.",
          maps: "Wie die Regel das abbildet: jedes Update bekommt 14 Tage. Eine Regel kann ein Update ohne genannten Schweregrad nicht von einem geringfügigen unterscheiden; die engere Lesart nur für kritisch oder hoch ließe Builds unbeurteilt, die der Text erfasst.",
          differs:
            "Wo beide auseinandergehen: der Text verlangt außerdem lizenzierte und unterstützte Software, das Entfernen nicht mehr unterstützter Software und automatische Updates, wo möglich, und er gilt für jedes Gerät und alle Software im Geltungsbereich. Eine Regel beurteilt Jamf-Patch-Titel auf Macs, nach dem Datum, an dem Jamfs Patch-Katalog die neuere Version führt.",
          notAVerdict:
            "Von dieser Anforderung auszugehen ist keine Aussage darüber, ob die Organisation das Schema erfüllt. Es hält fest, woher die Zahl der Regel stammt."
        }
      }
    },
    rules: {
      heading: "Bestätigte Regeln",
      confirm: "Regel bestätigen",
      edit: "Regel bearbeiten",
      save: "Bestätigen",
      saveError: "Die Regel konnte nicht gespeichert werden.",
      none: "Es ist keine Regel bestätigt; nichts auf dieser Seite wird an der Richtlinie gemessen.",
      noneButOverrides: "Es ist keine organisationsweite Regel bestätigt. Nur die Titel unten werden beurteilt.",
      defaultIntro:
        "Ein Gerät ist bei einem Titel außerhalb der Richtlinie, wenn seine installierte Version zurückliegt und:",
      sentenceDays: (days: number, others: boolean) =>
        `Jamf seit mehr als ${days} Tag${days === 1 ? "" : "en"} eine neuere Version führt${others ? ", für jeden anderen Build" : ""}`,
      sentenceSevere: (days: number) =>
        `Jamf seit mehr als ${days} Tag${days === 1 ? "" : "en"} eine neuere Version führt, wenn der installierte Build im Schwachstellen-Korpus einen kritischen oder hohen Befund trägt`,
      sentenceReleases: (releases: number) =>
        `Jamf mehr als ${releases} neuere Version${releases === 1 ? "" : "en"} führt`,
      fieldDaysBefore: "Eine neuere Version ist seit mehr als",
      fieldDaysAfter: "Tagen geführt",
      fieldSevereBefore: "Für Builds mit kritischem oder hohem Befund: seit mehr als",
      fieldSevereAfter: "Tagen",
      fieldReleasesBefore: "Mehr als",
      fieldReleasesAfter: "neuere Versionen sind geführt",
      fieldsHint:
        "Ein leeres Feld bedeutet keine Grenze. Jede überschrittene Grenze ist außerhalb der Richtlinie. Daten und Versionen sind die aus Jamfs Patch-Katalog. Kritische und hohe Befunde sind die Antwort des Schwachstellen-Korpus für den installierten Build; ein Build, den der Korpus nicht bewertet hat, wird nach den gewöhnlichen Tagen beurteilt.",
      problems: {
        days: "Tage müssen eine ganze Zahl von 0 bis 3650 sein, oder leer für keine Grenze.",
        severeDays:
          "Tage für Builds mit kritischem oder hohem Befund müssen eine ganze Zahl von 0 bis 3650 sein, oder leer für keine Grenze.",
        releases: "Versionen müssen eine ganze Zahl von 0 bis 1000 sein, oder leer für keine Grenze.",
        severeLooser:
          "Die Tage für Builds mit kritischem oder hohem Befund sind mehr als die gewöhnlichen Tage. Diese Grenze ersetzt für solche Builds die gewöhnliche und muss daher die kürzere sein."
      },
      severityNotAnswering:
        "Für diese Organisation antwortet kein Schwachstellen-Korpus; die Grenze für kritische und hohe Befunde beurteilt daher nichts. Bis einer antwortet, wird jeder Build nach der gewöhnlichen Grenze beurteilt.",
      problemEmptyOverride:
        "Die eigene Regel eines Titels braucht eine Grenze oder die Ausnahme. Um diesen Titel nach der Regel der Organisation zu beurteilen, abbrechen und stattdessen diese wählen.",
      overridesIntro: (count: number) =>
        count === 1
          ? "1 Titel hat eine eigene Regel, die die obige ersetzt:"
          : `${count} Titel haben eine eigene Regel, die die obige ersetzt:`,
      overrideUnlisted: (id: string) => `Titel ${id} (nicht mehr im Katalog)`,
      exemptShort: "ausgenommen, nicht beurteilt",
      limitsShort: (days: number | null, releases: number | null, severeDays: number | null) =>
        [
          severeDays === null ? null : `${severeDays} Tag${severeDays === 1 ? "" : "e"} bei kritischem oder hohem Befund`,
          days === null ? null : `${days} Tag${days === 1 ? "" : "e"}`,
          releases === null ? null : `${releases} Version${releases === 1 ? "" : "en"} zurück`
        ]
          .filter(Boolean)
          .join(" oder "),
      confirmedBy: (by: string, when: string) => `Regeln zuletzt bestätigt von ${by}, ${when}`,
      tableOutOfPolicy: "Außerhalb der Richtlinie",
      exemptCell: "ausgenommen",
      ownRuleMark: "eigene Regel",
      ownRuleHint: "Dieser Titel hat eine eigene Regel, die die der Organisation ersetzt.",
      titleHeading: "Patch-Richtlinie",
      giveOwn: "Diesem Titel eine eigene Regel geben",
      editOwn: "Regel dieses Titels bearbeiten",
      useDefault: "Regel der Organisation verwenden",
      titleNone:
        "Keine Regel beurteilt diesen Titel: die Organisation hat keine bestätigt, und der Titel hat keine eigene.",
      titleNoneLink: "Die Regel der Organisation wird auf der Seite Jamf Patch bestätigt.",
      titleExempt:
        "Dieser Titel ist ausgenommen. Er wird nicht beurteilt, und seine Geräte zählen auch nicht als innerhalb der Richtlinie.",
      titleDefaultIntro:
        "Beurteilt nach der Regel der Organisation. Ein Gerät ist außerhalb der Richtlinie, wenn seine installierte Version zurückliegt und:",
      titleOwnIntro:
        "Dieser Titel hat eine eigene Regel anstelle der der Organisation. Ein Gerät ist außerhalb der Richtlinie, wenn seine installierte Version zurückliegt und:",
      titleOwnEditIntro: "Die eigene Regel dieses Titels ersetzt die der Organisation nur für diesen Titel.",
      exemptLabel: "Ausnahme: diesen Titel nicht beurteilen",
      titleSummary: (out: number, devices: number) =>
        out === 0
          ? `Kein Gerät ist außerhalb der Richtlinie (${devices} mit diesem Titel).`
          : `${out} von ${devices} Gerät${devices === 1 ? "" : "en"} mit diesem Titel ${out === 1 ? "ist" : "sind"} außerhalb der Richtlinie.`,
      tablePolicy: "Richtlinie",
      verdictWithin: "Innerhalb der Richtlinie",
      verdictNotJudged: "Nicht beurteilt: Jamf führt diese Version nicht",
      verdictOut: "Außerhalb der Richtlinie",
      verdictOutDays: (since: string, days: number, limit: number, severe: boolean) =>
        `Außerhalb der Richtlinie seit ${since}: eine neuere Version ist seit ${days} Tagen geführt (Grenze ${limit}${severe ? ", dieser Build trägt einen kritischen oder hohen Befund" : ""})`,
      verdictSeverityUnknown: "· der Korpus hat diesen Build nicht bewertet; es gilt die gewöhnliche Grenze",
      verdictOutReleases: (behind: number, limit: number) =>
        `Außerhalb der Richtlinie: ${behind} neuere Version${behind === 1 ? "" : "en"} geführt (Grenze ${limit})`,
      legendWithin: "Innerhalb der Richtlinie",
      legendOut: "Außerhalb der Richtlinie",
      legendNotJudged: "Nicht beurteilt",
      chartOut: "außerhalb der Richtlinie",
      draftButton: "Aus der Erklärung entwerfen",
      drafting: "Entwurf läuft…",
      draftHint:
        "Sendet die erklärte Richtlinie an den unter Einstellungen › KI gespeicherten Anbieter und füllt die Felder aus dessen Antwort. Gespeichert wird erst mit „Bestätigen“.",
      draftFailed: "Der Entwurf konnte nicht erstellt werden. Die Grenzen bitte selbst eintragen.",
      draftEndpointFailed: (why: string) =>
        `Der KI-Anbieter hat nicht geantwortet; es wurde nichts entworfen (${why}). Unter Einstellungen › KI gibt es das Testfeld. Die Grenzen lassen sich auch ohne ihn eintragen.`,
      draftedBy: (model: string) =>
        `Aus der Erklärung entworfen vom gespeicherten KI-Anbieter (Modell: ${model}). Felder lesen, Falsches ändern, dann bestätigen. Bis dahin wird nichts gespeichert.`,
      draftEmpty: "Der Entwurf hat alle Felder leer gelassen.",
      draftTruncated: "Die Erklärung ist länger, als der Entwurf liest; nur die ersten 2.000 Zeichen wurden gesendet.",
      cannot: {
        severity:
          "Die Erklärung nennt eine Frist, für die die Regel kein Feld hat: für ausgenutzte, Zero-Day- oder Notfall-Updates, oder verschiedene Fristen für kritische und für hohe Befunde. Dieser Teil ist nicht im Entwurf.",
        hardware:
          "Die Erklärung macht eine Ausnahme für Hardware, die die neueste Version nicht ausführen kann. Eine Regel kann das nicht ausdrücken; solche Macs lesen sich als außerhalb der Richtlinie.",
        os: "Die Erklärung umfasst Betriebssystem-Updates. Diese Regeln beurteilen nur Jamf-Patch-Titel.",
        apps: "Die Erklärung behandelt bestimmte Apps anders. Diesen Titeln auf ihrer Seite eine eigene Regel geben.",
        process: "Die Erklärung enthält Freigabe-, Test- oder Berichtsschritte. Eine Regel beurteilt Versionen, nicht Abläufe.",
        no_number:
          "Die Erklärung nennt keine Zahl von Tagen oder Versionen in Worten, die der Entwurf liest; es gibt keine Grenze zu entwerfen. Die gemeinten Grenzen bitte eintragen."
      }
    },
    detail: {
      back: "← Zurück zu Jamf Patch",
      loading: "Lädt...",
      errorLoading: "Dieser Titel konnte nicht geladen werden.",
      notFound: "Titel nicht gefunden.",
      tableVersion: "Version",
      tableReleaseDate: "Veröffentlichungsdatum",
      empty: "Für diesen Titel ist keine Versionshistorie vorhanden.",
      versionsHeading: "Versionen",
      versionsTitle: "Versionshistorie",
      versionsShown: (shown: number, total: number) =>
        shown === total ? `${total} Version${total === 1 ? "" : "en"}` : `${shown} von ${total} Versionen`,
      hideEmpty: "Versionen mit 0 Geräten ausblenden",
      hideEmptyHint:
        "Blendet im Diagramm und in der Tabelle Versionen aus, auf denen kein Gerät dieser Organisation ist. Beim Öffnen eines Titels angehakt, wenn eine seiner Versionen ein Gerät hat.",
      hiddenWithoutDevices: (hidden: number) => `${hidden} ohne Geräte ausgeblendet`,
      emptyAllHidden: (total: number) =>
        `Keine geführte Version ist auf einem Gerät. ${total === 1 ? "Die 1 Version, die Jamf führt, ist" : `Alle ${total} Versionen, die Jamf führt, sind`} durch „Versionen mit 0 Geräten ausblenden“ ausgeblendet.`,
      chartTitle: "Geräte nach Version",
      chartEmpty:
        "Kein Gerät dieser Organisation hat eine App, die diesem Titel zugeordnet ist; es gibt nichts darzustellen.",
      chartCurrent: "aktuell",
      chartUnlisted: "von Jamf nicht geführt",
      chartAriaLabel: (versions: number, devices: number) =>
        `Balkendiagramm der Geräte nach Version: ${versions} Version${versions === 1 ? "" : "en"}, ${devices} Gerät${devices === 1 ? "" : "e"} mit diesem Titel. Die Tabelle der Versionshistorie darunter führt dieselben Zahlen.`,
      chartTooltip: (version: string, devices: number, released: string | null, listed: boolean) =>
        `${version}: ${devices} Gerät${devices === 1 ? "" : "e"}` +
        (released ? ` · veröffentlicht ${released}` : "") +
        (listed ? "" : " · von Jamf nicht geführt"),
      tableDeviceCount: "Geräte mit Version",
      tableVulnerability: "Schwachstellen",
      vulnerabilityGrain: (date: string) =>
        `Jede Version wird als eigener Build beantwortet, aus dem Korpus vom ${date}, ob ein Gerät hier sie hat oder nicht. Eine Version, für die der Korpus keine Zeile führt, liest sich als außerhalb des Korpus, nie als sauber.`,
      vulnerabilityOff:
        "Keine Schwachstellen-Spalte: für diese Organisation antwortet nichts. Entweder ist in diesem Container kein Korpus geladen, oder das Teilen von Daten ist für diese Organisation aus.",
      deviceSummary: (devices: number, onLatest: number) =>
        devices === 0
          ? "Kein Gerät dieses Mandanten hat eine App, die diesem Titel zugeordnet ist."
          : `${devices} Gerät${devices === 1 ? "" : "e"} mit diesem Titel · ${onLatest} auf der aktuellen Version`,
      unlistedVersions: (n: number) =>
        `${n} Gerät${n === 1 ? "" : "e"} auf einer Version, die Jamf nicht führt (dem Katalog voraus oder ein Build, den Jamf nie erfasst hat).`,
      calendarTitle: "Release-Rhythmus",
      calendarDescription:
        "Jedes Quadrat ist ein Tag, an dem eine Version dieses Titels veröffentlicht wurde — dunkler bedeutet mehr Releases an diesem Tag.",
      calendarMon: "Mo",
      calendarWed: "Mi",
      calendarFri: "Fr",
      calendarLess: "Weniger",
      calendarMore: "Mehr",
      calendarNoReleases: (date: string) => `Keine Releases am ${date}`,
      calendarReleases: (n: number, date: string) => `${n} Release${n === 1 ? "" : "s"} am ${date}`,
      calendarAriaLabel: (n: number) =>
        `Release-Kalender mit ${n} Release${n === 1 ? "" : "s"} in den letzten 12 Monaten. Die vollständige Liste finden Sie in der Versionshistorie-Tabelle unten.`,
      requirementsTitle: "Anforderungen",
      requirementsDescription:
        "Die Erkennungskriterien, die Jamf zur Identifikation dieses Titels verwendet. Gruppen sind ODER-verknüpft; Tests innerhalb einer Gruppe sind UND-verknüpft.",
      requirementsEmpty: "Für diesen Titel sind keine Anforderungen hinterlegt.",
      requirementsOr: "ODER",
      requirementsAnd: "UND",
      testTitle: "Anforderungen testen",
      testDescription:
        "Geben Sie Beispielwerte ein, um zu sehen, ob sie den Anforderungen dieses Titels entsprechen würden — nützlich, wenn eine Bundle-ID von mehreren Titeln geteilt wird (z. B. unterschiedliche Hauptversionen).",
      testAppName: "App-Name",
      testBundleId: "Bundle-ID",
      testShortVersion: "Kurzversion",
      testBundleVersion: "Bundle-Version",
      testEaName: "Name des Extension Attributes",
      testEaValue: "Wert des Extension Attributes",
      testVerdictMatched: "Übereinstimmung — diese Werte erfüllen mindestens eine Anforderungsgruppe",
      testVerdictNotMatched: "Keine Übereinstimmung — diese Werte erfüllen keine Anforderungsgruppe",
      testVerdictInconclusive: "Nicht eindeutig — zu wenige Testwerte, um eine Gruppe auszuwerten"
    }
  },
  smartGroupCost: {
    eyebrow: "Ger\u00e4te",
    title: "Kosten smarter Gruppen",
    description:
      "Ihre smarten Jamf-Gruppen, sortiert danach, wie viel Arbeit ihre Kriterien bei jeder Neuberechnung der Mitgliedschaft bedeuten.",
    advisoryTitle: "Ein Hinweis, keine Messung",
    advisoryBody:
      "Diese Rangfolge leitet sich aus den Kriterien ab, die Ihr Jamf Pro meldet, und zwar danach, was ein Operator mit dem Wert eines einzelnen Ger\u00e4ts tun muss \u2014 eine Regex-Auswertung ist aufwendiger als eine Teilstring-Suche, und die ist aufwendiger als ein einfacher Vergleich. LoonInspect misst Ihren Jamf-Server nicht; nichts hier ist ein Benchmark. Lesen Sie es als \u201ediese Gruppen zuerst ansehen\u201c, niemals als Zahl.",
    bandRegex: "Regex",
    bandRegexHelp: "Mindestens ein Kriterium l\u00e4sst eine Regex \u00fcber den Wert jedes Ger\u00e4ts laufen.",
    bandSubstring: "Teilstring",
    bandSubstringHelp: "Das schwerste Kriterium durchsucht den Wert jedes Ger\u00e4ts nach einem Fragment.",
    bandUnknown: "Unbekannt",
    bandUnknownHelp: "Ein Operator, den LoonInspect nicht kennt. Wird angezeigt statt geraten.",
    bandDependent: "Gruppenmitgliedschaft",
    bandDependentHelp: "Pr\u00fcft die Mitgliedschaft in einer anderen Gruppe und kostet daher, was jene Gruppe kostet.",
    bandExact: "Exakt",
    bandExactHelp: "Jedes Kriterium vergleicht zwei Werte genau einmal.",
    bandNone: "Keine Kriterien",
    bandNoneHelp: "Die beobachtete Definition enth\u00e4lt \u00fcberhaupt keine Kriterien.",
    tableRank: "#",
    tableName: "Gruppe",
    tableBand: "Schwerster Operator",
    tableCriteria: "Kriterien",
    tableDepth: "Verschachtelung",
    tableObserved: "Zuletzt beobachtet",
    unnamed: "Unbenannte Gruppe",
    departed: (date: string) => `weg seit ${date}`,
    unknownOperatorBadge: "unbekannter Operator",
    extensionAttributeBadge: "Erweiterungsattribut",
    criterionOrder: "Reihenfolge",
    criterionField: "Gepr\u00fcftes Feld",
    criterionOperator: "Jamf-Operator",
    criterionClass: "Klasse",
    criterionValue: "Wert",
    criterionDepth: (depth: number) => `Tiefe ${depth}`,
    noCriteria: "Die beobachtete Definition dieser Gruppe hat keine Kriterien.",
    loading: "Smarte Gruppen werden geladen\u2026",
    errorLoading: "Smarte Gruppen konnten nicht geladen werden.",
    empty: "Noch keine Definitionen smarter Gruppen beobachtet. Sie kommen mit der ersten Katalog-Sammlung.",
    total: (n: number) => `${n} smarte Gruppe${n === 1 ? "" : "n"} beobachtet`
  },
  settings: {
    eyebrow: "Einstellungen",
    title: "MDM-Verbindungen",
    addConnection: "Verbindung hinzufügen",
    tableName: "Name",
    tableProvider: "Anbieter",
    tableBaseUrl: "Basis-URL",
    tablePatchMgmt: "Patch-Verwaltung",
    tableStatus: "Status",
    tableLastSync: "Letzte Synchronisierung",
    syncNow: "Jetzt synchronisieren",
    syncRunning: "Wird synchronisiert…",
    syncFailed: "Letzte Synchronisierung fehlgeschlagen",
    syncNever: "Nie synchronisiert",
    syncDeviceCount: (n: number) => `${n} Gerät${n === 1 ? "" : "e"}`,
    syncError: "Die Synchronisierung konnte nicht gestartet werden.",
    credentialProblem: "Handlungsbedarf:",
    organization: (id: string) => `Organisation ${id}`,
    unavailable: "Nicht kontaktiert:",
    preview: "Vorschau",
    reEmit: "Inventar erneut senden",
    reEmitTitle: "Das aktuelle Inventar jedes Geräts erneut senden?",
    reEmitHelp: (mdm: string, devices: number, megabytes: number) =>
      `Sendet den aktuellen Inventar-Snapshot jedes Geräts dieser Verbindung, unabhängig von Änderungen — ${devices} Gerät${devices === 1 ? "" : "e"}, etwa ${megabytes} MB, vom Outbox-Takt dosiert. Für die Ereignisse, die ein Ausfall nach dem Löschen der Dead Letters verloren hat; den Rest deckt Redrive ab. Aus ${mdm} wird nichts gelesen.`,
    reEmitDestination: "Senden an",
    reEmitEveryDestination: "Jedes aktive Ziel",
    destinationsFailed: "Senden ist gesperrt, weil die Ziele nicht gelesen werden konnten. Prüfen Sie Einstellungen › Ziele, brechen Sie ab und öffnen Sie „Inventar erneut senden“ erneut.",
    noEnabledDestinations: "Es gibt keine aktiven Ziele. Aktivieren Sie das gewünschte Ziel unter Einstellungen › Ziele und öffnen Sie „Inventar erneut senden“ erneut.",
    staleConnections: "Die angezeigten Zeilen können veraltet sein. Prüfen Sie, ob LoonInspect läuft, und laden Sie die Seite vor dem Bearbeiten neu.",
    connectionDeleted: (name: string) => `Die Verbindung „${name}“ wurde gelöscht. Kopieren Sie Ihre Änderungen vor dem Abbrechen. Prüfen Sie das Audit-Protokoll, bevor Sie eine neue Verbindung hinzufügen.`,
    reEmitConfirm: "Erneut senden",
    reEmitError: "Das erneute Senden konnte nicht gestartet werden.",
    evidenceReport: "Nachweisbericht",
    runProcessing: "Wird verarbeitet…",
    runJoined: "Läuft bereits — der laufende Durchlauf wird angezeigt.",
    runMoreDetails: "Mehr Details",
    runHideDetails: "Details ausblenden",
    runLogEmpty: "Warten auf die erste Zeile…",
    runSucceeded: "Abgeschlossen",
    runFailed: "Fehlgeschlagen",
    runInterrupted: "Unterbrochen",
    runSummary: (devices: number, groups: number) =>
      `${devices} Gerät${devices === 1 ? "" : "e"}, ${groups} Gruppe${groups === 1 ? "" : "n"}`,
    runDevicesFailed: (n: number) => `${n} fehlgeschlagen`,
    runJobId: "Job-ID",
    loading: "Lädt...",
    empty: "Noch keine Verbindungen.",
    errorLoading: "Verbindungen konnten nicht geladen werden.",
    errorDeleting: "Die Verbindung konnte nicht gelöscht werden.",
    active: "Aktiv",
    inactive: "Inaktiv",
    retired: (when: string) => `Stillgelegt am ${when}`,
    retire: "Stilllegen",
    retiring: "Wird stillgelegt…",
    reconnect: "Neu verbinden",
    errorRetiring: "Die Verbindung konnte nicht stillgelegt werden.",
    retireConfirm: (name: string) =>
      `"${name}" stilllegen? LoonInspect liest sie nicht mehr und entfernt die gespeicherten Zugangsdaten. Die zugehörigen Macs verschwinden aus den aktuellen Listen und Zählungen. Ihr Verlauf bleibt erhalten.`,
    deleteConfirm: (name: string, retired: boolean) =>
      `"${name}" löschen? Die zugehörigen Geräte, deren Apps und deren Verlauf werden mitgelöscht.${retired ? "" : " Um den Verlauf zu behalten, legen Sie sie stattdessen still."}`,
    deleting: "Wird gelöscht...",
    confirm: "Bestätigen",
    cancel: "Abbrechen",
    edit: "Bearbeiten",
    delete: "Löschen"
  },
  collections: {
    heading: "Sammlungen",
    intro: "Was von dieser Verbindung eingesammelt wird, und wann. Die Verbindung hält die Zugangsdaten; jede Sammlung ist ein Abruf mit eigenem Umfang und Zeitplan.",
    add: "Sammlung hinzufügen",
    empty: "Noch keine Sammlungen – die Standardsammlungen entstehen beim Speichern einer Jamf-Pro-Verbindung.",
    loading: "Sammlungen werden geladen…",
    retry: "Sammlungen neu laden",
    collectionDeleted: (name: string) => `Die Sammlung „${name}“ wurde gelöscht. Kopieren Sie Ihre Änderungen vor dem Abbrechen. Prüfen Sie das Audit-Protokoll, bevor Sie eine neue Sammlung hinzufügen.`,
    sectionsFailed: "Speichern ist gesperrt, weil die Jamf-Abschnitte nicht gelesen werden konnten. Prüfen Sie, ob LoonInspect läuft, kopieren Sie Ihre Änderungen und öffnen Sie das Formular erneut.",
    noSections: "LoonInspect meldet keine Jamf-Abschnitte. Diese Art von Sammlung benötigt mindestens einen Abschnitt. Prüfen Sie die Serverversion und öffnen Sie das Formular erneut.",
    errorLoading:
      "Die Sammlungen dieser Verbindung konnten nicht gelesen werden – und unbekannt ist nicht dasselbe wie keine. Prüfen Sie, ob LoonInspect läuft, und laden Sie diese Seite neu. Erscheint der Hinweis wieder, folgen Sie troubleshooting.md §39, Schritt 6.",
    errorRefreshing:
      "Diese Liste wurde nicht aktualisiert, weil ihre Sammlungen nicht erneut gelesen werden konnten. Sichtbar ist weiter, was zuletzt gelesen wurde; eine gerade vorgenommene Änderung kann darin fehlen. Prüfen Sie, ob LoonInspect läuft, und laden Sie diese Seite neu. Kann die Liste auch dann nicht gelesen werden, folgen Sie troubleshooting.md §39, Schritt 6.",
    colName: "Name",
    colKind: "Art",
    colWhat: "Was",
    colWhen: "Wann",
    colLastRun: "Letzter Lauf",
    colNextDue: "Nächster Lauf",
    kinds: {
      recent_activity: "Neue Jamf-Aktivität",
      device_sweep: "Geräte-Durchlauf",
      catalog: "Gruppenkatalog",
      webhook: "Webhook"
    } as Record<string, string>,
    sectionsCount: (n: number) => `${n} Abschnitt${n === 1 ? "" : "e"}`,
    allSections: "Alle Abschnitte",
    selectorLabel: "Filter",
    noSelector: "Alle Geräte",
    addigyIntro: "Ein Durchlauf liest jeden Mac dieser Organisation: seine Fakten, installierten Apps, eigenen Fakten, Richtlinien und Profile. Legen Sie fest, wann er läuft.",
    quarantineCount: (n: number) => `${n} EA${n === 1 ? "" : "s"} in Quarantäne`,
    catalogWhat: "Definitionen smarter und statischer Gruppen, einschließlich der Kriterien smarter Gruppen",
    webhookWhat: "Umfang des Abrufs, den ein Webhook auslöst",
    eventDriven: "Ereignisgesteuert",
    frequency: {
      hourly: "Stündlich",
      daily: "Täglich",
      weekly: "Wöchentlich",
      quarter_hourly: "Alle 15 Minuten",
      every_n_days: "Alle N Tage"
    } as Record<string, string>,
    scheduleHourly: (minute: string) => `Stündlich um :${minute}`,
    scheduleDaily: (time: string, zone: string) => `Täglich um ${time} ${zone}`,
    scheduleWeekly: (day: string, time: string, zone: string) => `Wöchentlich am ${day} um ${time} ${zone}`,
    scheduleEveryN: (n: number, time: string, zone: string) => `Alle ${n} Tage um ${time} ${zone}`,
    weekdays: ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"],
    never: "Nie",
    runOk: "OK",
    runFailed: "Fehlgeschlagen",
    runSkipped: "Übersprungen",
    runSummary: (devices: number, groups: number) => `${devices} Gerät${devices === 1 ? "" : "e"}, ${groups} Gruppe${groups === 1 ? "" : "n"}`,
    disabled: "Deaktiviert",
    enable: "Aktivieren",
    disable: "Deaktivieren",
    runNow: "Jetzt ausführen",
    runQueued: "Eingereiht",
    runError: "Der Lauf konnte nicht gestartet werden.",
    runAlreadyRunning: (jobId: string) =>
      `Auf dieser Verbindung läuft bereits ein Durchlauf — Job ${jobId}. Es wurde nichts dahinter eingereiht; „Letzte Läufe“ auf der Startseite zeigt diesen Job.`,
    edit: "Bearbeiten",
    delete: "Löschen",
    deleteConfirm: (name: string) => `Sammlung „${name}“ löschen?`,
    errorDeleting:
      "LoonInspect hat das Löschen nicht bestätigt und keinen Grund genannt; diese Sammlung ist also möglicherweise noch vorhanden. Laden Sie diese Seite neu und löschen Sie die Sammlung erneut, falls sie noch aufgeführt ist. Schlägt das wieder fehl, folgen Sie troubleshooting.md §39, Schritt 6.",
    setUp: "Einrichten",
    closeSetUp: "Schließen",
    webhookOffWhat: "Aus: Webhooks kommen weiter an und rufen jede Sektion ab",
    webhookSetup: {
      title: "Webhook-Einrichtung · Jamf Pro",
      intro:
        "Alles, was das Webhook-Formular von Jamf Pro verlangt: die Adresse, an die gesendet wird, den Header, der mitgeht, und welche Ereignisse. Jamf Pro ruft diese Adresse auf; für die Einrichtung ruft von hier aus nichts Jamf auf.",
      status: {
        inactive: "Diese Verbindung ist inaktiv, deshalb wird jeder Webhook abgewiesen.",
        off: "Der Empfang ist aus. Jeder Webhook wird abgewiesen, bis er eingeschaltet ist.",
        noSecret: "Der Empfang ist an, aber es ist kein Geheimnis gesetzt, deshalb wird jeder Webhook abgewiesen.",
        receiving: "Webhooks werden empfangen."
      } as Record<string, string>,
      turnOn: "Einschalten",
      turnOff: "Ausschalten",
      turnOnMakesSecret: "Beim Einschalten entsteht auch ein Geheimnis, und sein Header wird einmal angezeigt.",
      lastRun: (when: string, outcome: string) => `Letzter Webhook-Lauf: ${when}, ${outcome}.`,
      runOutcomes: {
        running: "läuft",
        succeeded: "erfolgreich",
        failed: "fehlgeschlagen",
        interrupted: "unterbrochen"
      } as Record<string, string>,
      noRun: "Kein Webhook-Lauf in den letzten 30 Tagen. Ein abgewiesener Webhook hinterlässt keinen: sein Grund steht im Container-Log.",
      lastRunUnreadable: "Der letzte Webhook-Lauf konnte nicht gelesen werden.",
      addressLabel: "1. Die Adresse, an die Jamf Pro sendet",
      addressHint:
        "Jamf Pro muss diese Adresse über HTTPS erreichen. Eine Jamf-Cloud-Instanz erreicht keinen privaten Namen und keinen Laptop.",
      originWarning: {
        localhost:
          "Das ist eine localhost-Adresse: Nur dieser Rechner erreicht sie, Jamf Pro nie. LoonInspect unter dem Namen öffnen, den Jamf Pro verwenden wird – diese Adresse folgt dann.",
        private:
          "Das ist eine private Adresse. Nur ein Jamf Pro im selben Netz erreicht sie; eine Jamf-Cloud-Instanz nicht.",
        http: "Diese Adresse ist reines http. Der Header ist die gesamte Authentifizierung, und über http kann ihn jeder auf dem Weg mitlesen. LoonInspect über HTTPS bereitstellen, bevor Jamf Pro darauf zeigt."
      } as Record<string, string>,
      headerLabel: "2. Der Header, den Jamf Pro sendet",
      headerHint:
        "Die Header Authentication von Jamf Pro erwartet ein JSON-Objekt aus Header-Namen und Werten. Das hier ist dieses Objekt.",
      headerOnce: "LoonInspect kann das nicht noch einmal anzeigen. Jetzt kopieren; geht es verloren, Rotieren.",
      headerDone: "Fertig",
      secretSet:
        "Ein Geheimnis ist gesetzt. LoonInspect kann es nicht noch einmal anzeigen; Rotieren erzeugt ein neues und zeigt seinen Header einmal an.",
      noSecret: "Noch ist kein Geheimnis gesetzt, deshalb wird jeder Webhook abgewiesen.",
      generate: "Geheimnis erzeugen",
      rotate: "Rotieren",
      rotateConfirmTitle: "Das Webhook-Geheimnis rotieren?",
      rotateConfirm:
        "Das aktuelle Geheimnis hört in dem Moment auf zu funktionieren, in dem gespeichert wird. Die Webhooks von Jamf Pro werden abgewiesen, bis der neue Header in jeden von ihnen eingefügt ist.",
      rotateNow: "Jetzt rotieren",
      ownSecret: "Ein eigenes Geheimnis verwenden",
      ownSecretHide: "Abbrechen",
      ownSecretLabel: "Eigenes Geheimnis",
      ownSecretHint: "Alles, was Jamf Pro in einem Header senden kann. Ein erzeugtes Geheimnis ist stärker als ein getipptes.",
      ownSecretSave: "Geheimnis speichern",
      copy: "Kopieren",
      copied: "Kopiert",
      jamfTitle: "3. In Jamf Pro",
      jamfSteps: [
        "Settings › Global › Webhooks › New.",
        "Webhook URL: die Adresse oben.",
        "Authentication Type: Header Authentication. Den Header oben einfügen, genau wie angezeigt.",
        "Content Type: JSON.",
        "Webhook Event: ComputerInventoryCompleted. Speichern, dann einen zweiten Webhook anlegen, gleich bis auf ComputerAdded."
      ],
      guide: "Die Jamf-Pro-Seite, Schritt für Schritt",
      readOnly: "Änderungen hier erfordern die Berechtigung, Verbindungen zu bearbeiten.",
      error: "Konnte nicht speichern. Nichts wurde geändert."
    },
    form: {
      createTitle: "Neue Sammlung",
      editTitle: "Sammlung bearbeiten",
      name: "Name",
      kind: "Art",
      kindHelp: "Ein Geräte-Durchlauf aktualisiert Gruppen und liest das Inventar. Ein Katalog liest smarte und statische Gruppen, Definitionen von Erweiterungsattributen, Abteilungen und Gebäude. Eine Webhook-Sammlung hat keinen Zeitplan und legt fest, was bei einem Jamf-Webhook abgerufen wird.",
      enabled: "Aktiviert",
      enabledWebhookHelp:
        "Eine Webhook-Sammlung legt nur fest, was jeder Webhook abruft. Ausschalten stoppt keine Webhooks: Sie kommen weiter an und rufen stattdessen jede Sektion ab. Der Empfang wird unter Einrichten in der Webhook-Zeile geschaltet.",
      sections: "Abschnitte",
      sectionsHelp: "Nur diese Abschnitte werden von Jamf angefordert und gehasht. Eine Einschränkung wird als Aperturwechsel festgehalten, nicht als Verschwinden der ausgelassenen Abschnitte. Extension Attributes werden innerhalb des Abschnitts gemeldet, unter dem ein Admin sie anzeigt; wer sie anfordert, liest daher auch General, Hardware, Operating System, User and Location und Purchasing.",
      carriesExtensionAttributes: "trägt Extension Attributes",
      selectAll: "Alle auswählen",
      selectNone: "Keine auswählen",
      selector: "Gerätefilter (Jamf RSQL)",
      selectorHelp: "Wird in die Jamf-Abfrage geschoben, nicht ausgewählte Geräte kosten kein API-Budget. Leer lassen für alle Geräte.",
      selectorPresets: {
        all: "Alle Geräte",
        managed: "Nur verwaltete",
        unmanaged: "Nur unverwaltete"
      } as Record<string, string>,
      pageSize: "Seitengröße überschreiben",
      pageSizePlaceholder: "Von der Verbindung erben",
      pageSizeHelp: "Geräte pro Inventarseite, nur für diese Collection. Leer erbt die Einstellung der Verbindung; eine schmale Collection (wenige Sektionen) verträgt größere Seiten als der Worst Case der Verbindung.",
      quarantine: "Erweiterungsattribute in Quarantäne",
      quarantineHelp: "Definitions-IDs von Erweiterungsattributen, die sich bei jedem Recon ändern (Uptime, Akku, freier Speicher). Ihre Werte werden nicht gehasht und können das Ledger nicht aufwirbeln.",
      schedule: "Zeitplan",
      frequency: "Häufigkeit",
      time: "Uhrzeit",
      minute: "Minute",
      weekday: "Wochentag",
      intervalN: "Alle N Tage",
      timezone: "Zeitzone",
      timezoneHelp: "IANA-Name, z. B. Europe/Berlin. Die Uhrzeit bleibt über die Sommerzeit hinweg auf dieser Uhr.",
      save: "Speichern",
      saving: "Wird gespeichert…",
      cancel: "Abbrechen",
      error: "Die Sammlung konnte nicht gespeichert werden."
    }
  },
  changes: {
    historical: {
      subjectKind: "Objekttyp",
      subjectKinds: { computer: "Computer", computer_group: "Computergruppe" } as Record<string, string>,
      title: "Geräteeigenschaften zum Beobachtungszeitpunkt",
      hint: "Diese Filter verwenden die mit jeder Änderung gespeicherten Werte. Fehlende historische Eigenschaften bleiben unbekannt und passen zu keinem Filter; aktuelle Gerätedaten werden nicht eingesetzt.",
      connection: "Verbindungs-ID",
      model: "Modell enthält",
      osVersion: "Beobachtete Betriebssystemversion beginnt mit",
      fileVault: "FileVault-Status",
      site: "Standort-ID",
      department: "Abteilungs-ID",
      managed: "Per MDM verwaltet",
      user: "Zugewiesener Benutzer enthält",
      any: "Alle",
      yes: "Ja",
      no: "Nein",
      field: "Geändertes Feld",
      anyField: "Alle Felder",
      changedTo: "Geändert auf exakt",
      scalarHint: "Abschnitt und einzelnes Feld auswählen. Benannte Einträge wie Apps werden über die Objektsuche oben gefiltert.",
      start: "Beobachtet ab (einschließlich)",
      end: "Beobachtet bis (ausschließlich)",
      zone: "Zeiten verwenden die Browser-Zeitzone:",
      invalidTime: "Dieses Zeitfenster kann nicht angewendet werden. Gültige Ortszeiten eingeben; bei der Zeitumstellung übersprungene Zeiten existieren nicht. Angezeigte Zeitzone prüfen.",
      reversed: "Dieses Zeitfenster kann nicht angewendet werden: Das Ende muss nach dem Anfang liegen. Beobachtungszeitraum anpassen.",
      example: "Beispiel: OS geändert auf 27.2.1",
      exampleHint: "Setzt Betriebssystem → OS-Version → exakt 27.2.1 und behält Zeitfenster und historische Gerätefilter bei. Objekt-, Stufen- und Beobachtungslink-Filter werden entfernt.",
      observationHint: "Gezählt werden beobachtete Übergänge, keine Installationszeitpunkte oder einzelnen Personen. Wiederholte Übergänge zählen in der Gerätezahl einmal je Gerät. Eine erste Beobachtung belegt keine vorherige Änderung; Aufbewahrung und Änderungsrichtlinie begrenzen die Abdeckung.",
      policyError: "Die Feldauswahl konnte nicht geladen werden. Änderungsrichtlinie erneut laden; bestehende Filter gelten weiterhin.",
      retry: "Feldauswahl erneut laden",
      apply: "Feld-, Zeit- und Gerätefilter anwenden",
      resolvedUser: "Zugewiesener Benutzer aus geteiltem Link",
      fieldRequired: "Vor Eingabe eines Zielwertes ein einzelnes Feld im ausgewählten Abschnitt wählen."
    },
    matching: (changes: number, devices: number) => `${changes} passende Änderungen · ${devices} verschiedene Geräte`,
    title: "Änderungen",
    description:
      "Das Änderungsprotokoll jedes Geräts zwischen zwei Beobachtungszeiträumen. Enthalten ist, was Ihre Änderungsverfolgung als relevant eingestuft hat.",
    search: "Gerätesuche",
    searchPlaceholder: "Gerätename, Seriennummer oder MDM-ID",
    artifact: "Objektsuche",
    artifactPlaceholder: "App-Name, Bundle-ID, Benutzername, Gruppe…",
    artifactHint: "App, Konto, Gruppe oder Profil – keine Pfade und nicht die Werte selbst.",
    filterTo: (name: string) => `Auf ${name} filtern`,
    clearFilter: "Filter entfernen",
    level: "Stufe",
    anyLevel: "Alle Stufen",
    section: "Abschnitt",
    anySection: "Alle Abschnitte",
    change: "Änderung",
    anyChange: "Alle Änderungen",
    changeReset: {
      entry: (section: string) =>
        `Änderung auf „Alle Änderungen“ zurückgesetzt: Der Abschnitt ${section} verzeichnet Hinzugefügt, Entfernt und Aktualisiert.`,
      field: (section: string) =>
        `Änderung auf „Alle Änderungen“ zurückgesetzt: Der Abschnitt ${section} verzeichnet nur geänderte Werte.`
    },
    neverMatches: {
      entry: (section: string) => `Der Abschnitt ${section} verzeichnet Hinzugefügt, Entfernt und Aktualisiert – nie Geändert.`,
      field: (section: string) =>
        `Der Abschnitt ${section} verzeichnet nur geänderte Werte – nie Hinzugefügt, Entfernt oder Aktualisiert.`
    },
    apply: "Anwenden",
    clearAll: "Zurücksetzen",
    clearAllTitle: "Alle Filter und das Prompt-Feld zurücksetzen",
    loading: "Änderungen werden geladen…",
    empty: "Noch keine Änderungen – sie erscheinen ab der zweiten Beobachtung eines Geräts.",
    emptyFiltered: "Keine Änderungen entsprechen diesen Filtern.",
    emptyPastEnd: "Keine Änderungen auf dieser Seite – sie liegt hinter der letzten Ergebnisseite.",
    errorLoading: "Änderungen konnten nicht geladen werden.",
    colWhen: "Beobachtet",
    colDevice: "Gerät",
    colWhat: "Was",
    colChange: "Änderung",
    colWhatChanged: "Was sich geändert hat",
    levels: { high: "Hoch", normal: "Normal", low: "Niedrig" } as Record<string, string>,
    recordedAddition: "Zugang protokolliert.",
    recordedRemoval: "Abgang protokolliert.",
    listedBoth: "Beide Inventarmeldungen führten den Mac als Mitglied dieser Gruppe.",
    unidentifiedGroup: "Der Eintrag enthält keine verwendbare Gruppen-ID. Welche Gruppe gemeint ist, ist unbekannt.",
    previousMembershipUnknown: "Der Mac war als Mitglied aufgeführt. Die frühere Mitgliedschaft ist ungeklärt.",
    currentMembershipUnknown: "Der Mac war zuvor als Mitglied aufgeführt. Die Mitgliedschaft zum Zeitpunkt dieser Beobachtung ist ungeklärt.",
    changeKinds: { changed: "Geändert", added: "Hinzugefügt", removed: "Entfernt", updated: "Aktualisiert" } as Record<string, string>,
    entryKinds: {
      application: "Anwendung",
      extension_attribute: "Erweiterungsattribut",
      group_membership: "Gruppe",
      configuration_profile: "Profil",
      local_user_account: "Lokales Konto",
      certificate: "Zertifikat",
      software_update: "Ausstehendes Update"
    } as Record<string, string>,
    sections: {
      general: "Allgemein",
      hardware: "Hardware",
      operating_system: "Betriebssystem",
      user_and_location: "Benutzer und Standort",
      purchasing: "Beschaffung",
      security: "Sicherheit",
      disk_encryption: "Festplattenverschlüsselung",
      definition: "Gruppendefinition",
      applications: "Anwendungen",
      extension_attributes: "Erweiterungsattribute",
      group_memberships: "Gruppenmitgliedschaften",
      configuration_profiles: "Konfigurationsprofile",
      local_user_accounts: "Lokale Konten",
      certificates: "Zertifikate",
      software_updates: "Ausstehende Updates"
    } as Record<string, string>,
    systemAppsUpdated: (n: number) => `${n} Apple-System-App${n === 1 ? "" : "s"} mit dem OS aktualisiert`,
    criteriaMoved: "Kriterien geändert",
    deviceDrifted: "Gerät hat sich verändert",
    subjectChip: (label: string) => `Änderungen auf ${label}`,
    sinceChip: (start: string) => `Beobachtet seit ${start}`,
    hiddenChips: {
      trigger: (found: string) => `Gefunden durch ${found}`,
      span: "Eine Beobachtung",
      version: (value: string) => `Gewechselt auf Version ${value}`,
      model: (value: string) => `Modell mit „${value}“`,
      osVersion: (value: string) => `OS-Version ${value}`,
      fileVault: (state: string) => `FileVault: ${state}`,
      site: (id: string) => `Jamf-Standort ${id}`,
      department: (id: string) => `Jamf-Abteilung ${id}`,
      departmentNamed: (name: string) => `Abteilung „${name}“`,
      managed: "Per MDM verwaltet",
      unmanaged: "Nicht per MDM verwaltet",
      person: {
        named: (name: string) => `Zugewiesene Person ${name}`,
        matching: (value: string) => `Zugewiesene Person mit „${value}“`,
        unresolved: "Zugewiesene Person, die dieser Link nicht mehr benennt"
      }
    },
    triggers: { sweep: "einen Durchlauf", manual: "einen manuellen Lauf", webhook: "einen Webhook" } as Record<string, string>,
    fileVaultStates: {
      BOOT_ENCRYPTED: "Startvolume verschlüsselt",
      NOT_ENCRYPTED: "nicht verschlüsselt",
      ENCRYPTED: "verschlüsselt"
    } as Record<string, string>,
    count: (n: number) => `${n} Änderung${n === 1 ? "" : "en"}`,
    pageOf: (page: number, pages: number) => `Seite ${page} von ${pages}`,
    previous: "Zurück",
    next: "Weiter",
    prompt: {
      label: "Prompt",
      placeholder: "Welche Computer haben Wireshark installiert?",
      model: "Modell",
      ask: "Fragen",
      asking: (provider: string) => `Frage an ${provider}…`,
      unavailable: "KI-Suche nicht verfügbar – die Filter unten funktionieren weiterhin.",
      unparseable: "Das ließ sich nicht deuten – verwenden Sie die Filter direkt.",
      invalid: (bar: string) => `Ungültige Frage – ${bar} kann sie nicht beantworten, daher wurde nichts ausgeführt.`,
      barName: "die Prompt-Leiste",
      closeAsAllowed: "So genau gefiltert, wie diese Bedienelemente es erlauben.",
      askFailed: "Die Frage hat diesen Server nicht erreicht. Prüfen Sie, ob LoonInspect läuft, und laden Sie die Seite neu.",
      askNoReason: (status: number) =>
        `Der Server hat mit ${status} ohne Begründung geantwortet. Den Fehler nennt docker compose logs app.`,
      askUnreadable:
        "Der Server hat geantwortet, aber nicht in einer Form, die diese Seite lesen kann. Den Fehler nennt docker compose logs app.",
      reasonStatus: (status: number) => `der Server hat mit ${status} ohne Begründung geantwortet`,
      reasonNoAnswer: "dieser Server hat nicht geantwortet",
      reasonUnreadable: "die Antwort des Servers ließ sich nicht lesen",
      statusFailed: (bar: string, reason: string) =>
        `${bar.charAt(0).toUpperCase()}${bar.slice(1)} konnte die eigenen Einstellungen nicht prüfen: ${reason}. Prüfen Sie docker compose logs app.`,
      staleReply:
        "Die Antwort kam, nachdem sich die Filter geändert hatten, und wurde deshalb nicht angewendet. Stellen Sie die Frage erneut, um sie anzuwenden.",
      proposalLead: (n: number) =>
        n === 1
          ? "Die Antwort des Modells brauchte eine Korrektur, die die Suche erweitert, und wurde deshalb nicht angewendet."
          : "Die Antwort des Modells brauchte Korrekturen, die die Suche erweitern, und wurde deshalb nicht angewendet.",
      proposalNext: "Prüfen Sie die Filter, die sie setzen würde, und wenden Sie sie dann an – oder formulieren Sie die Frage um.",
      proposalCloseAsAllowed: "Diese Filter wären so genau, wie diese Bedienelemente es erlauben.",
      proposalReadbackNone: "Angezeigt würden alle Änderungen",
      proposalReadbackLead: "Angezeigt würden Änderungen",
      applyProposal: "Diese Filter anwenden",
      readbackNone: "Angezeigt werden alle Änderungen",
      readbackLead: "Angezeigt werden Änderungen",
      readbackDevice: (q: string) => `für ein Gerät, das „${q}“ entspricht`,
      readbackArtifact: (name: string) => `mit dem Namen „${name}“`,
      readbackSection: (section: string) => `im Abschnitt ${section}`,
      readbackLevel: (level: string) => `auf Stufe ${level}`,
      readbackChange: (kind: string) => `die ${kind} wurden`,
      readbackModel: (model: string) => `auf Macs mit Modell „${model}“`,
      readbackOsVersion: (version: string) => `auf Macs, beobachtet mit OS ${version}`,
      readbackDepartment: (id: string) => `auf Macs in Jamf-Abteilung ${id}`,
      readbackDepartmentNamed: (name: string) => `auf Macs in Abteilung „${name}“`,
      readbackManaged: "auf per MDM verwalteten Macs",
      readbackUnmanaged: "auf nicht per MDM verwalteten Macs",
      observedTime: (iso: string) => new Date(iso).toLocaleString("de"),
      readbackSince: (start: string) => `beobachtet seit ${start}`,
      answerNone: "Keine Änderungen gefunden.",
      answerHeadline: (computers: number, changes: number) =>
        `${computers} Computer, ${changes} Änderung${changes === 1 ? "" : "en"}.`,
      answerKinds: { added: "hinzugefügt", removed: "entfernt", updated: "aktualisiert", changed: "geändert" },
      answerWhenOne: (observed: string) => `Beobachtet ${observed}.`,
      answerWhenSpan: (oldest: string, newest: string) => `Beobachtet von ${oldest} bis ${newest}.`,
      answerWindowDevice: (previous: string) =>
        `Die Inventarisierung davor, ${previous}, zeigte diese Änderung nicht, sie geschah also zwischen beiden.`,
      answerWindowOurs: (from: string, to: string) =>
        `Die Inventarzeit blieb gleich, das kam also aus der Kopie des MDM oder aus dem, was LoonInspect liest: hier gesehen zwischen ${from} und ${to}.`,
      answerDeviceId: (id: string) => `Geräte-ID ${id}`,
      answerMore: (n: number) => `+${n} weitere`,
      answerOther: (n: number) => `Dazu ${n} Änderung${n === 1 ? "" : "en"} an Gruppen oder Definitionen.`,
      answerOtherOnly: (n: number) => `${n} Änderung${n === 1 ? "" : "en"} an Gruppen oder Definitionen, keine an Computern.`,
      repairs: (n: number) => `Korrekturen an der Antwort des Modells (${n})`
    }
  },
  changeTracking: {
    title: "Änderungsverfolgung",
    description: "Jedes Feld, das das Ledger beobachtet, trägt eine Stufe – hoch (Sicherheitslage, privilegierte Konten, Verwaltungsstatus, Hardware-Identität), normal (Inventar) oder niedrig (Kosmetik, Asset-Metadaten, flottenweites Rauschen). Die Stufe setzt den Standard; schalten Sie um, was Sie möchten. Nur Ihre Änderungen werden gespeichert, unberührte Zeilen folgen künftigen Standards. Die Historie bleibt unabhängig davon erhalten – später Eingeschaltetes lässt sich nachspielen.",
    loading: "Richtlinie wird geladen…",
    errorLoading: "Die Richtlinie konnte nicht geladen werden.",
    errorSaving: "Die Richtlinie konnte nicht gespeichert werden.",
    saved: "Gespeichert.",
    presetTitle: "Voreinstellung",
    presetHelp: "Welche Stufen eingeschaltet sind, sofern Sie nichts anderes festlegen.",
    presets: { high: "Nur hoch", normal: "Hoch + normal (Standard)", low: "Alles" } as Record<string, string>,
    systemApps: "Apple-System-Apps (/System) einzeln protokollieren",
    systemAppsHelp: "Standardmäßig aus: ein macOS-Update hebt rund sechzig System-Apps auf einmal an, daher werden sie als Zahl im OS-Update zusammengefasst.",
    showLow: "Felder der Stufe niedrig anzeigen",
    entriesTitle: "Listen – Anwendungen, Konten, Gruppen, Profile, Zertifikate",
    added: "hinzugefügt",
    removed: "entfernt",
    fieldsTitle: "Felder",
    sections: {
      general: "Allgemein",
      hardware: "Hardware",
      operating_system: "Betriebssystem",
      user_and_location: "Benutzer und Standort",
      purchasing: "Beschaffung",
      security: "Sicherheit",
      disk_encryption: "Festplattenverschlüsselung",
      definition: "Gruppendefinitionen"
    } as Record<string, string>,
    levels: { high: "hoch", normal: "normal", low: "niedrig" } as Record<string, string>,
    mutedGroups: "Stummgeschaltete Gruppen",
    mutedGroupsHelp: "Beitritt und Austritt bei diesen Gruppen werden nicht protokolliert – für Gruppen, die absichtlich fluktuieren.",
    mutedEas: "Stummgeschaltete Erweiterungsattribute",
    mutedEasHelp: "Wertänderungen dieser Attribute werden nicht protokolliert. Die Quarantäne (in der Sammlung) geht weiter und hält sie ganz aus dem Ledger heraus.",
    noneKnown: "Noch keine beobachtet.",
    save: "Speichern",
    saving: "Wird gespeichert…",
    reset: "Auf Standard zurücksetzen",
    overrideCount: (n: number) => `${n} Abweichung${n === 1 ? "" : "en"}`
  },
  ai: {
    explainSettings: {
      readOnly: "Zum Bearbeiten benötigen Sie die Berechtigung system:write.",
      title: "Erklären",
      enable: "Erklären aktivieren",
      provider: "Gespeicherte Verbindung",
      choose: "Gespeicherte Verbindung auswählen",
      missing: "Ausgewählte Verbindung ist nicht verfügbar",
      sources: "Datenquellen",
      inventory: "Inventar",
      change_log: "Änderungsprotokoll",
      definitions: "Definitionen",
      fields: "Felder, die gesendet werden dürfen",
      empty: "Für die ausgewählten Quellen sind keine Modellfelder registriert.",
      destination: "Ziel",
      pinned: "Festes Modell",
      loaded: "Geladenes Ollama-Modell bevorzugen",
      preferences: "Bevorzugte Modelle in Reihenfolge",
      fallback: "Ersatzmodell",
      windowCheck: "Die Eingabegrenze des gewählten Modells wird bei jeder Anfrage geprüft.",
      savedWindow: "Gespeichertes Ersatzlimit (Token)",
      connectionHelp: "Diese Verbindung unter Endpunkt konfigurieren",
      disclosureHelp: "Die gewählten Quellen bestimmen, welche Fakten für die Erklärung verfügbar sind. Bei einem benutzerdefinierten Attribut bleibt der gemeldete Wert in den bestätigten Fakten. Bei einem skriptbasierten Attribut können Eingabetyp und Skriptstatus an das Modell gehen. Der Skriptinhalt bleibt privat.",
      save: "Einstellungen für Erklären speichern",
      saved: "Einstellungen für Erklären gespeichert.",
      loadError: "Einstellungen für Erklären konnten nicht geladen werden. Laden Sie die Seite erneut.",
      saveError: "Speichern fehlgeschlagen. Prüfen Sie, ob die ausgewählte Verbindung noch gespeichert ist, und versuchen Sie es erneut."
    },
    inventorySummary: {
      readOnly: "Zum Bearbeiten benötigen Sie die Berechtigung system:write.",
      automatic: "Automatisch",
      privateOnly: "„Automatisch“ verwendet nur diesen Rechner oder Ihr privates Netzwerk.",
      bothEligible: "Neue Zusammenfassungen können Apple Foundation Models oder den OpenAI-kompatiblen Dienst verwenden.",
      oneEligible: (name: string) => `Nur ${name} erfüllt derzeit die Voraussetzungen. „Automatisch“ bleibt ausgewählt. Prüfen Sie die andere Verbindung unter „Endpunkt“.`,
      noEligible: "Kein gespeicherter Dienst erfüllt die Voraussetzungen. Ausstehende Zusammenfassungen können bis zu einer Stunde warten. Prüfen Sie die privaten Verbindungen unter „Endpunkt“.",
      consentMissing: "Die Einwilligung zur Inferenz fehlt. Ausstehende Zusammenfassungen werden verworfen. Erteilen Sie oben die Einwilligung für künftige Zusammenfassungen.",
      aiDisabled: "Die KI-Funktionen sind deaktiviert. Ausstehende Zusammenfassungen werden verworfen. Aktivieren Sie die KI-Funktionen für künftige Zusammenfassungen.",
      configureEndpoint: "Diesen Anbieter unter Endpunkt konfigurieren",
      saveEndpointFirst: "Speichern Sie die Verbindung des Anbieters, bevor Sie Zusammenfassungen aktivieren.",
      providerNotOffered: "Dieser Anbieter ist hier nicht verfügbar. Wählen Sie einen anderen Anbieter für Inventar-Zusammenfassungen.",
      checkingConnections: "Gespeicherte Verbindungen werden abgerufen. Laden Sie Einstellungen › KI bei einem Lesefehler erneut.",
      "title": "Inventar-Zusammenfassungen",
      "description": "Nur relevante Änderungen senden eine separate SIEM-Zusammenfassung: Apps und ihre Befunde, Betriebssystemversion und Build, FileVault, SIP, Gatekeeper, Firewall und die Erweiterungsattribute, die das Änderungsprotokoll erfasst. Ohne Änderungen wird lokal „No updates“ gespeichert, ohne KI-Aufruf oder zusätzliches SIEM-Ereignis. Ausstehende Zusammenfassungen verfallen nach einer Stunde.",
      "disclosure": "Der ausgewählte gespeicherte Endpunkt erhält App-Namen, Versionen, Befundzahlen, ausgewählte Sicherheitsänderungen, Namen und Werte geänderter Erweiterungsattribute und Ihre Vorgabe. Stummgeschaltete Definitionen unter Einstellungen → Änderungsverfolgung bleiben dem Endpunkt fern. Geräteidentität und CVE-Listen bleiben in den deterministischen Nachweisen. Aktivieren Sie zuvor oben die KI-Funktion und die Einwilligung.",
      "enable": "Inventar-Zusammenfassungen aktivieren",
      "provider": "Anbieter für Inventar-Zusammenfassungen",
      "compatible": "OpenAI-kompatibel",
      "preference": "Gewünschter Schwerpunkt / Ton",
      "placeholder": "Verschlechterte Verschlüsselung und neue kritische Befunde hervorheben.",
      "preferenceHelp": "/500 Zeichen. Die Vorgabe beeinflusst nur den Text; sie erlaubt keine Aktionen und ändert keine deterministischen Nachweise.",
      "pause": "Apple-FM-Pause zwischen Hintergrundaufrufen (Sekunden)",
      "save": "Inventareinstellungen speichern",
      "saving": "Wird gespeichert…",
      "saved": "Einstellungen für Inventar-Zusammenfassungen gespeichert.",
      "loadError": "Einstellungen für Inventar-Zusammenfassungen konnten nicht geladen werden.",
      "saveError": "Einstellungen konnten nicht gespeichert werden.",
      "metricsTitle": "Inventar-KI",
      "providerUnavailable": "Anbieter nicht verfügbar",
      "unavailable": "Zusammenfassungsmetriken nicht verfügbar. Vorherige Werte können veraltet sein.",
      "window": "Letzte 24 Stunden · Minutenzähler · Betriebsmesswerte, kein Kapazitätsbenchmark",
      "success": "Erfolgreiche Aufträge / Versuche",
      "dropped": "Verworfen oder fehlgeschlagen / empfangen",
      "overloads": "Antworten mit Ratenbegrenzung",
      "latency": "Mittlere Dauer des letzten Versuchs",
      "queued": "Wartend",
      "cached": "Cache-Treffer",
      "noUpdates": "Keine Änderungen",
      "attempts": "Versuche",
      "oldest": "Ältester wartender Auftrag",
      "none": "Keine",
      "asOf": "Stand",
      "diagnostics": "Ergebnisse mit Handlungsbedarf"
    },
    title: "KI",
    description:
      "Verbinden Sie die Modelldienste, auf die LoonInspects KI-Funktionen zugreifen, und richten Sie Inventar-Zusammenfassungen und „Erklären“ ein. Jeder Aufruf geht von diesem Server aus, nie von Ihrem Browser. Ein API-Schlüssel wird verschlüsselt gespeichert und nie wieder angezeigt.",
    onThisPage: "Auf dieser Seite",
    sections: "Abschnitte dieser Seite",
    sectionNoAccess: (section: string) => `Sie haben keinen Zugriff auf ${section}.`,
    parts: {
      "inventory-summaries":
        "Gerätezusammenfassungen: ein kurzer Text dazu, was sich auf einem Mac geändert hat. Er steht im Geräteverlauf und geht an Ihr SIEM. Hier schalten Sie sie ein und wählen den Dienst.",
      "explain-this": "Eine Erklärung zu einer Änderung oder einem Wert, wenn jemand danach fragt. Wählen Sie die Verbindung und die Fakten, die verwendet werden dürfen.",
      "ai-endpoint":
        "Speichern Sie hier einen Modelldienst, oder senden Sie ihm im Testfeld einen Prompt. Auch Funktionen ohne Einstellungen auf dieser Seite verwenden einen gespeicherten Dienst, etwa die Prompt-Leisten und „Fragen“. Jeder Test schreibt eine Zeile ins Freigabeprotokoll mit dem Ziel, dem angefragten Modell und dem einen Feld, das den Pod verlassen hat: dem Prompt."
    },
    on: "An",
    off: "Aus",
    flagLabel: "KI-Funktionen-Flag",
    flagHelp: "Unter Feature-Flags ändern",
    consentLabel: "Einwilligung zur KI-Inferenz",
    consentOn: "Erteilt",
    consentOff: "Nicht erteilt",
    consentToggleOn: "Einwilligung erteilen",
    consentToggleOff: "Einwilligung widerrufen",
    consentGrantedNotice: "Einwilligung erteilt.",
    consentWithdrawnNotice: "Einwilligung widerrufen.",
    consentHelp: "Ob überhaupt ein Byte diesen Pod zur Inferenz verlassen darf. Dieselbe Einwilligungsschiene wie die Community-Datenfreigabe.",
    detectionHeading: "Wo LoonInspect läuft",
    nativeMac: "LoonInspect läuft direkt auf diesem Mac mit Apple-Chip.",
    nativeAppleHelp: "Wählen Sie das integrierte Modell auf diesem Mac oder eine Verbindung zu fm serve.",
    listedModels: "Modelle von diesem Endpunkt",
    chooseListedModel: "Ein aufgeführtes Modell auswählen",
    modelsLoadFailed: "Die Modellliste konnte nicht gelesen werden. Prüfen Sie die Basis-URL, geben Sie bei Bedarf den API-Schlüssel ein und versuchen Sie es erneut.",
    noListedModels: "Der Endpunkt hat keine Modelle geliefert. Prüfen Sie seine Basis-URL und verfügbaren Modelle oder geben Sie einen Modellnamen ein.",
    detectionDockerDesktopMac: "Docker Desktop unter macOS erkannt.",
    detectionDockerDesktop: "Docker Desktop erkannt; das Host-Betriebssystem ließ sich aus dem Container nicht erkennen.",
    detectionUnknown: "Laufzeitumgebung aus dem Container nicht erkannt. Wählen Sie selbst eine Karte.",
    detectionEvidence: "Belege",
    detectionAppleCardOffered: "Die Karte Apple Foundation Models passt zu dieser Umgebung.",
    appleCardWithheld:
      "Die Karte Apple Foundation Models wird hier nicht angeboten: Sie setzt Docker Desktop auf einem Apple-Silicon-Mac voraus, auf dem host.docker.internal aus diesem Container heraus auflösbar ist – die Belege oben zeigen das nicht.",
    appleCardSavedOnly:
      "Diese Karte wird angezeigt, weil auf diesem Server Einstellungen dafür gespeichert sind, nicht weil sie hier funktionieren kann: fm serve läuft auf einem Mac, den dieser Container nicht erreicht, und „Entfernen“ nimmt diese Einstellungen von diesem Server.",
    baseUrlNoLocalDefault:
      "host.docker.internal ist aus diesem Container nicht auflösbar, der lokale Standardwert kann hier also nicht funktionieren. Geben Sie die Adresse eines Endpunkts ein, den dieser Container erreicht.",
    providersHeading: "Endpunkt",
    providerLabels: {
      apple_fm: "Apple Foundation Models",
      openai_compatible: "OpenAI-kompatibel",
      anthropic: "Anthropic"
    },
    providerHelp: {
      apple_fm:
        "Hier klicken, wenn LoonInspect unter Docker Desktop auf diesem Mac läuft und Apples eigener Server `fm serve` läuft (macOS 27.2 oder neuer, M2 oder neuer; Port 1976).",
      openai_compatible:
        "Standardmäßig Ollama auf diesem Mac. Ebenso OpenAI selbst, ein Gateway, LM Studio oder vLLM. Eigene URL und eigener Schlüssel.",
      anthropic: "Die Messages-API. Eigener Schlüssel."
    },
    openaiHelpNoLocalDefault:
      "OpenAI selbst, ein Gateway, LM Studio, vLLM oder ein Ollama, das dieser Container erreicht. Eigene URL und eigener Schlüssel.",
    anthropicCardRetention:
      "Einige Claude-Modelle, etwa Fable 5.2 und Opus 5.6, setzen die 30-tägige Datenaufbewahrung von Anthropic voraus. Gilt für Ihre Organisation Zero Data Retention, wählen Sie ein Modell ohne diese Vorgabe oder schalten Sie in der Claude Console die 30-tägige Aufbewahrung für den Workspace ein.",
    appleGuide: "So richten Sie Apples On-Device-Modell mit Docker Desktop ein",
    otherRuntimes: "OrbStack, Colima oder Podman im Einsatz? Noch nicht unterstützt. Geben Sie stattdessen die URL ein.",
    baseUrl: "Basis-URL",
    model: "Modell",
    apiKey: "API-Schlüssel",
    apiKeyOptional: "optional",
    apiKeyRequired: "erforderlich",
    loadModels: "Modelle laden",
    loadingModels: "Frage an…",
    modelsLoaded: (n: number, ms: number) => `${n} Modell${n === 1 ? "" : "e"} vom Endpunkt gelistet, in ${ms} ms.`,
    modelsListNote: "Eine Modellliste zeigt nicht, dass eine Anfrage beantwortet wird. Senden Sie zur Prüfung einen Test-Prompt.",
    modelNotListed: "Der Endpunkt hat dieses Modell nicht gelistet. Er akzeptiert es möglicherweise trotzdem.",
    appleModelOnly:
      "Die Apple-Karte nutzt nur Apples On-Device-Modell, system: „Senden“ und „Speichern“ lehnen jedes andere ab. pcc ist Private Cloud Compute und läuft auf Apples Servern, nicht auf diesem Mac. Eine Administratorin oder ein Administrator speichert die Karte erneut mit dem Modell system.",
    verifiedContext: "Bestätigtes Kontextlimit (Token)",
    requestTimedOut: "Die Zeit für die Anfrage ist abgelaufen.",
    requestFailed: "Die Anfrage ist fehlgeschlagen.",
    needsWrite: "Für diese Aktion benötigen Sie die Berechtigung system:write.",
    needsFlag: "Aktivieren Sie die Funktion ai_features auf dem Server.",
    needsConsent: "Erteilen Sie oben die Einwilligung für KI-Anfragen.",
    consentUnknown: "Die Einwilligung konnte nicht bestätigt werden. Laden Sie die Seite erneut.",
    needsUrl: "Geben Sie zuerst eine Basis-URL ein.",
    needsModel: "Geben Sie zuerst ein Modell ein.",
    needsPreview: "Prüfen Sie vor dem Senden die Modellauswahl mit „Auswahl prüfen“.",
    invalidLimit: "Geben Sie als Kontextlimit eine ganze Zahl von 1 bis 2147483647 ein oder lassen Sie das Feld leer.",
    verifiedContextHelp: "Geben Sie das aktive Limit an, das Sie für diese Basis-URL, diesen Hostzugriff und dieses Modell geprüft haben. Das Limit gilt, wenn das gewählte Modell keine Kontextgröße meldet.",
    reasoningEffort: "Denkaufwand",
    reasoningDefault: "Standard des Endpunkts",
    reasoningDefaultHelp: "„Standard des Endpunkts“ sendet keine Vorgabe zum Denkaufwand, daher gilt die Standardstufe des Modells. Sie ist je nach Modell verschieden.",
    prompt: "Prompt",
    promptDefault: "Erzähl mir einen Witz.",
    send: "Senden",
    sending: "Sendet…",
    sendBlocked: "Senden setzt das Flag, die Einwilligung, system:write und ausgefüllte Felder voraus.",
    sendFailed: "Die Anfrage konnte nicht gesendet werden.",
    resultBelow: (outcome: string) => `${outcome}. Einzelheiten stehen unten.`,
    resultHeading: "Antwort",
    outcome: {
      answered: "Beantwortet",
      empty: "Leere Antwort",
      budget_exhausted_thinking: "Budget beim Nachdenken aufgebraucht",
      refused: "Vom Anbieter abgelehnt",
      context_window_exceeded: "Kontextfenster überschritten",
      error: "Fehlgeschlagen"
    },
    anthropicEffortHelp:
      "Bei unterstützten Claude-Modellen entsprechen none und minimal der Stufe low. Das Modell kann weiterhin nachdenken. Für Haiku 4.5 hat die Einstellung keine Wirkung.",
    anthropicBudgetHelp:
      "Claude hat das Token-Budget beim Nachdenken aufgebraucht. Grenzen Sie die Frage ein oder stellen Sie bei einem unterstützten Modell den Denkaufwand auf low. Senden Sie die Anfrage erneut.",
    budgetExhaustedHelp:
      "Das Modell hat sein gesamtes Token-Budget mit Nachdenken verbraucht und nie geantwortet. Denkaufwand auf none setzen oder das Budget erhöhen.",
    refusedHelp:
      "Anthropic hat diese Anfrage abgelehnt, und nichts von dem, was das Modell geschrieben hat, wurde übernommen. Sicherheitsangaben über eine Flotte können die Sicherheitsprüfung auslösen. Dieselbe Anfrage erneut an dasselbe Modell zu senden hilft nicht; troubleshooting.md §54 nennt das Modell, das stattdessen zu versuchen ist.",
    contextWindowHelp:
      "Anfrage und Antwort haben das Kontextfenster des Modells gefüllt, bevor das Modell fertig war, daher wurde nichts von dem, was es geschrieben hat, übernommen. Stellen Sie eine kleinere Anfrage oder wählen Sie ein Modell mit größerem Kontextfenster; troubleshooting.md §54 nennt die Schritte.",
    reasoning: "Gedankengang (eingeklappt)",
    destination: "Ziel",
    latency: "Latenz",
    tokens: "Antwort-Token",
    finish: "Abbruchgrund",
    loadFailed: "Die KI-Seite konnte nicht geladen werden.",
    saveFailed: "Die Einwilligung konnte nicht geändert werden.",
    keySaved:
      "Leer lassen, um den gespeicherten Schlüssel zu behalten. Tests und Modellabfragen verwenden ihn nur an der gespeicherten Adresse.",
    unsavedPill: "Ungespeicherte Änderungen",
    testedDraft: "Beim Senden dieses Tests waren die verwendeten Einstellungen noch nicht gespeichert.",
    savedPill: "Gespeichert",
    savedBy: (when: string, who: string | null) => (who ? `Gespeichert am ${when} von ${who}` : `Gespeichert am ${when}`),
    save: "Speichern",
    saving: "Wird gespeichert…",
    saveBlocked: "Speichern setzt das Flag, system:write, eine Basis-URL und ein Modell voraus.",
    saveBlockedUnread:
      "„Speichern“ ist nicht verfügbar: Die gespeicherten Karten konnten nicht gelesen werden, und beim Speichern könnte eine davon durch die hier gezeigten Werte ersetzt werden. Laden Sie diese Seite neu. Erscheint der Hinweis wieder, folgen Sie troubleshooting.md §13, Schritt 7.",
    savedNotice: "Auf diesem Server gespeichert.",
    configSaveFailed: "Die Einstellungen konnten nicht gespeichert werden.",
    remove: "Entfernen",
    removing: "Wird entfernt…",
    removeConfirm: (provider: string) =>
      `Die gespeicherten Einstellungen für ${provider} entfernen? Ein gespeicherter Schlüssel wird mit entfernt.`,
    removedNotice: "Von diesem Server entfernt.",
    configRemoveFailed: "Die gespeicherten Einstellungen konnten nicht entfernt werden.",
    alreadyRemoved: "Diese Einstellungen waren auf diesem Server bereits entfernt.",
    cancel: "Abbrechen",
    configsLoadFailed: (reason: string) =>
      `Die gespeicherten Anbieter konnten nicht gelesen werden: ${reason}. Prüfen Sie docker compose logs app.`,
    promptStatusLoadFailed: (reason: string) =>
      `Ob die Prompt-Leiste unter Änderungen sichtbar ist, ließ sich nicht lesen: ${reason}. Prüfen Sie docker compose logs app.`,
    promptBarShown: (provider: string, saved: number) =>
      saved > 1
        ? `Prompt-Leiste unter Änderungen: sichtbar (nutzt ${provider}, sofern niemand einen anderen wählt; ${saved} Anbieter gespeichert)`
        : `Prompt-Leiste unter Änderungen: sichtbar (nutzt ${provider})`,
    promptBarHidden: (reason: string) => `Prompt-Leiste unter Änderungen: ausgeblendet – ${reason}`,
    promptBarHiddenBare: "Prompt-Leiste unter Änderungen: ausgeblendet",
    promptBarReasons: {
      flag_off: "das KI-Funktionen-Flag ist aus. Schalten Sie es unter Feature-Flags ein.",
      consent_off: "die Einwilligung zur KI-Inferenz ist nicht erteilt. Erteilen Sie sie auf dieser Seite.",
      no_provider: "kein Anbieter ist gespeichert. Füllen Sie eine Karte aus und klicken Sie auf Speichern."
    }
  },
  featureFlags: {
    title: "Feature-Flags",
    description:
      "Erzwingen Sie Funktionen, die normalerweise hinter Verbindungsfähigkeiten oder anderen Bedingungen verborgen sind.",
    loading: "Lädt...",
    empty: "Noch keine Feature-Flags definiert.",
    errorLoading: "Feature-Flags konnten nicht geladen werden.",
    errorUpdating: "Dieses Flag konnte nicht aktualisiert werden. Bitte erneut versuchen.",
    on: "An",
    off: "Aus"
  },
  connectionForm: {
    name: "Name",
    provider: "Anbieter",
    baseUrl: "Basis-URL",
    baseUrlPlaceholder: "https://ihre-org.jamfcloud.com",
    addigy: {
      scope: "Vorschau. Liest die Macs einer Addigy-Organisation; legen Sie für eine weitere Organisation eine weitere Verbindung an. iPhones und iPads werden nicht erfasst.",
      token: "Öffnen Sie in Addigy Account › Integrations und erstellen Sie ein API-Token. „Verbindung testen“ zeigt, zu welcher Organisation das Token gehört, und trägt die Organisations-ID ein.",
      showPermissions: "Welche Addigy-Berechtigungen werden benötigt?",
      hidePermissions: "Berechtigungen ausblenden",
      permissionsIntro: "Das Token braucht diese zwei Berechtigungen und keine, die etwas anlegt, ändert oder löscht. LoonInspect liest nur.",
      testProves: "„Verbindung testen“ fragt Addigy, wem das Token gehört. Die zwei Berechtigungen werden dabei nicht geprüft; das tut der erste Durchlauf, und sein Protokoll nennt eine fehlende.",
      userAgentHint: 'Wird bei jeder Anfrage an Addigy als Produktname im User-Agent-Header gesendet (z. B. "LoonSecIO/0.1.0 sync"). Leer lassen für den Standard dieser Instanz.',
      organizationFixed: "Diese Verbindung liest nur diese Organisation. Legen Sie für eine andere eine neue Verbindung an."
    },
    credentials: "Anmeldedaten",
    pasteJson: "Stattdessen JSON einfügen",
    enterManually: "Felder manuell eingeben",
    jsonPlaceholder: '{"client_id": "...", "client_secret": "...", ...}',
    jsonParsedHint: "Felder aus JSON übernommen.",
    loadingFields: "Felder für diesen Anbieter werden geladen...",
    fieldsLoadFailed:
      "Die Felder für die Anmeldedaten konnten nicht gelesen werden; Anmeldedaten lassen sich hier daher weder eingeben noch einfügen. Prüfen Sie, ob LoonInspect läuft, und laden Sie diese Seite neu. Erscheint der Hinweis wieder, folgen Sie troubleshooting.md §12, Schritt 5.",
    setLeaveBlank: "(gesetzt — leer lassen, um beizubehalten)",
    showPrivileges: "Welche Jamf-Pro-Berechtigungen werden benötigt?",
    hidePrivileges: "Berechtigungen ausblenden",
    privilegesIntro:
      "Die diesem API-Client zugewiesene API-Rolle braucht diese Leseberechtigungen. Alle fünf sind Lesezugriffe; keine schreibt etwas nach Jamf Pro.",
    privilegesExactNames:
      "Genau so eingeben, wie hier geschrieben — das sind Jamfs eigene Bezeichnungen, und der Editor für API-Rollen sucht danach.",
    testProvesOnlyAuth:
      "„Verbindung testen“ tauscht diese Zugangsdaten nur gegen ein Token — der einzige Jamf-Pro-Aufruf, der keine Berechtigung braucht. Die API-Rolle wird dabei nicht geprüft: Eine Rolle ohne jede Berechtigung besteht den Test und synchronisiert danach kein einziges Gerät.",
    signInReuse: {
      label: "Wiederverwendung der Anmeldung",
      intro:
        "Was diese Verbindung zwischen den Läufen von ihrer Jamf-Pro-Anmeldung behält. Die Anmeldung bei Jamf Pro ist kurzlebig (drei Minuten bei den gemessenen Instanzen), und jeder Durchlauf und jeder Webhook braucht eine.",
      modes: {
        no_cache: {
          label: "No cache",
          description: "Jeder Lauf und jeder Webhook meldet sich neu an: je eine Token-Anfrage an Jamf Pro."
        },
        cache_and_hold: {
          label: "Cache and hold",
          description:
            "Behält die Anmeldung und die offene Verbindung, solange die Anmeldung gilt, sodass ein Webhook, der einem anderen folgt, sich nicht neu anmelden muss. Etwa eine Token-Anfrage alle zweieinhalb Minuten, solange etwas passiert; keine, solange die Flotte ruhig ist. Die Voreinstellung."
        },
        perpetual: {
          label: "Perpetual cache",
          description:
            "Wie Cache and hold, erneuert die Anmeldung aber, bevor sie abläuft, sodass auch der erste Webhook nach einer ruhigen Phase eine vorfindet. Eine Token-Anfrage alle zweieinhalb Minuten, immer: etwa 580 am Tag."
        }
      } as Record<string, { label: string; description: string }>
    },
    testConnection: "Verbindung testen",
    testing: "Wird getestet...",
    testRequestFailed: "Testanfrage fehlgeschlagen.",
    viewRawResponse: "Rohantwort anzeigen",
    patchManagement: "Patch-Verwaltung",
    patchProviderLabels: { none: "Keine", jamf: "Jamf", loonsecio: "LoonSecIO" },
    loonsecioComingSoon: "(demnächst)",
    advancedSettings: "Erweiterte Einstellungen",
    hideAdvancedSettings: "Erweiterte Einstellungen ausblenden",
    userAgentOverride: "User-Agent-Override",
    userAgentPlaceholder: "LoonSecIO (Standard)",
    userAgentHint:
      'Wird als Produktname im User-Agent-Header bei jeder Anfrage an Jamf Pro gesendet (z. B. "LoonSecIO/0.1.0 auth"). Leer lassen, um den Instanzstandard zu verwenden.',
    sweepPageSize: "Seitengröße des Sweeps",
    sweepPageSizeDefault: "(Standard)",
    sweepPageSizeHint:
      "Geräte pro Inventarseite, ausgelegt auf einen Sweep mit allen Sektionen. Der begrenzende Faktor sind die Sektionen, nicht die API: je mehr Sektionen die Collections pro Gerät abrufen, desto kleiner sollten die Seiten sein.",
    whatUsedFor: "Wofür diese Verbindung verwendet wird",
    capabilityDevices: "Geräte",
    capabilityUsers: "Benutzer",
    capabilityJamfPro: "Jamf Pro",
    crud: "(CRUD)",
    readOnly: "(lesend)",
    webhooksMoved:
      "Jamf-Pro-Webhooks werden unter Einrichten in der Webhook-Sammlung dieser Verbindung eingerichtet – bei den Sammlungen unter der Verbindungstabelle.",
    reconnectHelp: (when: string) =>
      `Diese Verbindung wurde am ${when} stillgelegt und ihre Zugangsdaten wurden entfernt. Geben Sie sie ein, um sie wieder zu lesen. Ihre Macs kehren in die Flotte zurück. Falls sie Webhooks empfangen hat, setzen Sie danach ein neues Webhook-Geheimnis.`,
    reconnectNeedsCredentials: (fields: string) => `Geben Sie alle Zugangsdaten ein, um neu zu verbinden: ${fields}.`,
    baseUrlChangeNeedsSecret: (fields: string) =>
      `Beim Ändern der URL müssen ${fields} erneut eingegeben werden. Die gespeicherten Anmeldedaten werden nur an die URL gesendet, unter der sie gespeichert wurden.`,
    lastSuccessfulAuth: "Letzte erfolgreiche Authentifizierung:",
    never: "Nie",
    credentialsRotated: "Anmeldedaten zuletzt rotiert:",
    secretFingerprint: (fp: string) => `(Fingerabdruck ${fp})`,
    saveChanges: "Änderungen speichern",
    addConnectionButton: "Verbindung hinzufügen",
    cancel: "Abbrechen",
    saveError: "Verbindung konnte nicht gespeichert werden. Werte prüfen und erneut versuchen.",
    jsonNoMatch: (fields: string) => `Keines der Felder dieses Anbieters (${fields}) wurde in diesem JSON gefunden.`,
    jsonParseError: "JSON konnte nicht geparst werden — Format prüfen."
  }
};
