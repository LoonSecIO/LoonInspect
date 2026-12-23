// The words of standing orders on the Ask page (#1169), in both languages: keeping an answered
// question, the list, an order's findings and the administrator's list.
//
// The server sends a sentence beside each of its words, and in English the page shows that sentence.
// `refusals`, `reasons` and `outcomes` therefore hold German alone, but for two refusals the page
// shows before any press: those two are the server's sentences word for word. A word none of these
// tables knows is shown with the server's own sentence, marked as English in a German page.
// `backend/tests/agent/test_agent_order_page_words.py` holds this file to the server's tables: every
// word it can send has its German here, no sentence outlives its word, and the numbers are the same.

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

export const ordersEnglish = {
  // Under an answer.
  keepTitle: "Ask this every day",
  keepIntro:
    "Keep this question as a standing order. LoonInspect then asks it again every 24 hours, as you, and writes a finding when a checked fact differs from the last answer. Only you can read the findings. An order lasts 30 days, and you can renew it.",
  keep: "Keep as a standing order",
  keeping: "Keeping…",
  kept: (when: string) => `Kept. It is asked again on ${when}.`,
  seeYours: "See your standing orders",
  isKept: "This question is one of your standing orders.",

  // The list.
  title: "Your standing orders",
  intro:
    "Each question here is asked again every 24 hours, as you. A finding says what differs from the last checked answer. The latest 30 findings of each order are kept, and only you can read them.",
  reading: "Reading your standing orders…",
  none: "You have none yet. Ask a question, and keep it once it is answered.",
  unread: "Your standing orders could not be read.",
  untilOn:
    "Until that changes, none of these questions is asked again and none of these orders can be renewed. You can still read and delete them. Their 30 days go on counting.",

  // One order.
  active: "Active.",
  onHold: "On hold.",
  paused: "Paused",
  stopped: "Stopped",
  askedAgain: (when: string) => `Asked again on ${when}.`,
  due: (when: string) => `Due since ${when}.`,
  oneAtATime: "Questions are answered one at a time.",
  overdue: (when: string) =>
    `Due since ${when} and not asked yet. This organization's standing orders may have used their model budget for the last 24 hours. If it is still due after a day, an administrator can check that AI-inference consent is given and that the agent has a model it can use.`,
  lastsUntil: (date: string) => `Lasts until ${date}.`,
  expired: (date: string) => `Expired on ${date}.`,
  expiredNext: "Renew it to start it again. Otherwise it and its findings are deleted 30 days after that date.",
  lastAsked: (when: string) => `Last asked on ${when}.`,
  lastAskedEnded: (when: string) => `Last asked on ${when}:`,
  notAskedAgain: "Not asked again yet.",
  lastChecked: (when: string) => `Last checked answer: ${when}.`,
  stoppedNext: "It cannot be renewed. It and its findings are deleted 30 days after the stop.",

  // Renew and delete.
  renew: "Renew for 30 days",
  renewing: "Renewing…",
  renewed: (date: string) => `Renewed. It lasts until ${date}.`,
  delete: "Delete",
  deleteQuestion: "Delete this standing order and its findings? This cannot be undone.",
  cancel: "Cancel",
  deleting: "Deleting…",
  deleted: "Deleted, with its findings.",

  // Findings.
  findings: "Findings",
  noFindings: "None yet. One is written when a checked answer differs from the one before.",
  readingFindings: "Reading the findings…",
  findingsUnread: "The findings could not be read.",
  changed: (when: string, n: number) => `${when}: ${n} ${plural(n, "value", "values")} changed`,
  before: "Before",
  after: "After",
  readWith: "Read with",
  wholeAnswer: "Show the whole answer",
  answerGone: "The whole answer is no longer here: answers are kept for 30 days.",
  statedDifferently: (n: number) =>
    `Answered differently ${n === 1 ? "once" : `${n} times`}, with no value changed`,
  statedDifferentlyNote:
    "These answers stated facts that the answer before did not, or left some out. A list may have gained or lost a row, or the model may have said more or less about the same Macs.",
  alsoDifferent: (n: number) => `Also answered differently: ${n}`,
  nowStated: "Stated this time, not the time before",
  noLongerStated: "Stated the time before, not this time",
  ambiguous:
    "The values differ, but this name fits more than one record or list, so it is not counted as a change.",
  notCompared: (when: string) => `${when}: not compared`,
  notComparedNote:
    "This answer was read with different permissions than the one before, so a difference could come from that and not from your Macs. The next answer is compared with this one.",
  withheld: (when: string) => `${when}: not shown`,
  withheldNote: "This finding was read with permissions this account no longer holds.",

  // The administrator's list.
  everyTitle: "Every standing order in this organization",
  everyIntro:
    "You see who kept each order, its question, its state and how it last ended. Its answers and findings are for its author alone.",
  keptBy: "Kept by",
  everyNone: "Nobody here has a standing order.",
  everyReading: "Reading the standing orders…",
  everyUnread: "The standing orders could not be read.",
  stopQuestion:
    "Stop this order? Its question is not asked again, and nobody can start it again. Its author can still read and delete it.",
  stopDone: "Stopped.",

  // A press that got no clear answer.
  noReply:
    "LoonInspect did not answer, so this page does not know whether that was done. Read the list again before you try once more.",
  failed:
    "LoonInspect reported an error of its own. Read the list again to see whether that was done. If it keeps happening, Settings › Support says what to send.",
  readAgain: "Read the list again",

  refusals: {
    orders_off:
      "Standing orders are off for this organization. An administrator turns them on under Settings › Feature Flags.",
    too_old: "That answer is more than 15 minutes old. Ask it again, then keep it.",
  } as Record<string, string>,
  reasons: {} as Record<string, string>,
  outcomes: {} as Record<string, string>,
};

export type OrdersCopy = typeof ordersEnglish;

export const ordersGerman: OrdersCopy = {
  keepTitle: "Diese Frage täglich stellen",
  keepIntro:
    "Behalten Sie diese Frage als Dauerauftrag. LoonInspect stellt sie dann alle 24 Stunden erneut, mit Ihren Berechtigungen, und schreibt einen Befund, wenn ein geprüfter Fakt von der letzten Antwort abweicht. Nur Sie können die Befunde lesen. Ein Dauerauftrag gilt 30 Tage, und Sie können ihn verlängern.",
  keep: "Als Dauerauftrag behalten",
  keeping: "Wird behalten…",
  kept: (when) => `Behalten. Die Frage wird am ${when} erneut gestellt.`,
  seeYours: "Ihre Daueraufträge ansehen",
  isKept: "Diese Frage ist einer Ihrer Daueraufträge.",

  title: "Ihre Daueraufträge",
  intro:
    "Jede Frage hier wird alle 24 Stunden erneut gestellt, mit Ihren Berechtigungen. Ein Befund sagt, was von der letzten geprüften Antwort abweicht. Die letzten 30 Befunde je Dauerauftrag werden aufbewahrt, und nur Sie können sie lesen.",
  reading: "Ihre Daueraufträge werden gelesen…",
  none: "Sie haben noch keine. Stellen Sie eine Frage, und behalten Sie sie, sobald sie beantwortet ist.",
  unread: "Ihre Daueraufträge konnten nicht gelesen werden.",
  untilOn:
    "Bis sich das ändert, wird keine dieser Fragen erneut gestellt, und keiner dieser Daueraufträge kann verlängert werden. Lesen und löschen können Sie sie weiterhin. Ihre 30 Tage laufen weiter.",

  active: "Aktiv.",
  onHold: "Ausgesetzt.",
  paused: "Pausiert",
  stopped: "Gestoppt",
  askedAgain: (when) => `Wird am ${when} erneut gestellt.`,
  due: (when) => `Fällig seit ${when}.`,
  oneAtATime: "Fragen werden nacheinander beantwortet.",
  overdue: (when) =>
    `Fällig seit ${when} und noch nicht gestellt. Vielleicht haben die Daueraufträge dieser Organisation ihr Modellbudget für die letzten 24 Stunden aufgebraucht. Ist er nach einem Tag immer noch fällig, kann eine Administratorin oder ein Administrator prüfen, ob die Einwilligung zur KI-Inferenz erteilt ist und der Agent ein nutzbares Modell hat.`,
  lastsUntil: (date) => `Gilt bis ${date}.`,
  expired: (date) => `Abgelaufen am ${date}.`,
  expiredNext:
    "Verlängern Sie ihn, um ihn wieder zu starten. Sonst wird er 30 Tage nach diesem Datum mit seinen Befunden gelöscht.",
  lastAsked: (when) => `Zuletzt gestellt am ${when}.`,
  lastAskedEnded: (when) => `Zuletzt gestellt am ${when}:`,
  notAskedAgain: "Noch nicht erneut gestellt.",
  lastChecked: (when) => `Letzte geprüfte Antwort: ${when}.`,
  stoppedNext: "Er kann nicht verlängert werden. Er wird 30 Tage nach dem Stopp mit seinen Befunden gelöscht.",

  renew: "Um 30 Tage verlängern",
  renewing: "Wird verlängert…",
  renewed: (date) => `Verlängert. Er gilt bis ${date}.`,
  delete: "Löschen",
  deleteQuestion: "Diesen Dauerauftrag und seine Befunde löschen? Das lässt sich nicht rückgängig machen.",
  cancel: "Abbrechen",
  deleting: "Wird gelöscht…",
  deleted: "Gelöscht, mit seinen Befunden.",

  findings: "Befunde",
  noFindings: "Noch keine. Einer wird geschrieben, wenn eine geprüfte Antwort von der vorherigen abweicht.",
  readingFindings: "Die Befunde werden gelesen…",
  findingsUnread: "Die Befunde konnten nicht gelesen werden.",
  changed: (when, n) => `${when}: ${n} ${plural(n, "Wert", "Werte")} geändert`,
  before: "Vorher",
  after: "Nachher",
  readWith: "Gelesen mit",
  wholeAnswer: "Die ganze Antwort anzeigen",
  answerGone: "Die ganze Antwort ist nicht mehr da: Antworten werden 30 Tage aufbewahrt.",
  statedDifferently: (n) => `${n === 1 ? "Einmal" : `${n}-mal`} anders beantwortet, ohne geänderten Wert`,
  statedDifferentlyNote:
    "Diese Antworten nannten Fakten, die in der Antwort davor fehlten, oder ließen welche weg. Vielleicht hat eine Liste eine Zeile gewonnen oder verloren, vielleicht hat das Modell zu denselben Macs mehr oder weniger gesagt.",
  alsoDifferent: (n) => `Außerdem anders beantwortet: ${n}`,
  nowStated: "Diesmal genannt, davor nicht",
  noLongerStated: "Davor genannt, diesmal nicht",
  ambiguous:
    "Die Werte unterscheiden sich, aber dieser Name passt auf mehr als einen Datensatz oder eine Liste. Deshalb zählt das nicht als Änderung.",
  notCompared: (when) => `${when}: nicht verglichen`,
  notComparedNote:
    "Diese Antwort wurde mit anderen Berechtigungen gelesen als die davor. Ein Unterschied könnte daher kommen und nicht von Ihren Macs. Die nächste Antwort wird mit dieser verglichen.",
  withheld: (when) => `${when}: nicht gezeigt`,
  withheldNote: "Dieser Befund wurde mit Berechtigungen gelesen, die dieses Konto nicht mehr hat.",

  everyTitle: "Alle Daueraufträge dieser Organisation",
  everyIntro:
    "Sie sehen, wer jeden Dauerauftrag behalten hat, seine Frage, seinen Zustand und wie er zuletzt endete. Antworten und Befunde liest nur die Person, die ihn behalten hat.",
  keptBy: "Behalten von",
  everyNone: "Hier hat niemand einen Dauerauftrag.",
  everyReading: "Die Daueraufträge werden gelesen…",
  everyUnread: "Die Daueraufträge konnten nicht gelesen werden.",
  stopQuestion:
    "Diesen Dauerauftrag stoppen? Die Frage wird nicht mehr gestellt, und niemand kann ihn wieder starten. Wer ihn behalten hat, kann ihn weiterhin lesen und löschen.",
  stopDone: "Gestoppt.",

  noReply:
    "LoonInspect hat nicht geantwortet. Diese Seite weiß deshalb nicht, ob das erledigt wurde. Lesen Sie die Liste erneut, bevor Sie es noch einmal versuchen.",
  failed:
    "LoonInspect hat einen eigenen Fehler gemeldet. Lesen Sie die Liste erneut, um zu sehen, ob das erledigt wurde. Tritt es weiterhin auf, steht unter Einstellungen › Support, was Sie senden sollten.",
  readAgain: "Liste erneut lesen",

  // `agent_off`, `ai_off` and `permissions_lowered` are the Ask page's own (`askGerman.refusals`).
  refusals: {
    not_a_session: "Nur eine angemeldete Sitzung kann einen Dauerauftrag behalten, lesen oder ändern.",
    organization_changed: "Ihre aktive Organisation hat sich geändert. Laden Sie die Seite neu, und versuchen Sie es dann erneut.",
    not_an_administrator: "Alle Daueraufträge hier aufzulisten oder zu stoppen, erfordert die Berechtigung, Feature-Flags zu ändern.",
    no_order_here: "Kein Dauerauftrag in dieser Organisation hat diese ID.",
    orders_off:
      "Daueraufträge sind für diese Organisation aus. Eine Administratorin oder ein Administrator schaltet sie unter Einstellungen › Feature-Flags ein (dort „Standing orders“).",
    no_run: "Unter dieser ID ist hier kein Lauf von Ihnen aufbewahrt. Stellen Sie die Frage erneut, und behalten Sie sie dann.",
    not_answered:
      "Nur eine gerade beantwortete Frage kann behalten werden, und dieser Lauf endete nicht mit einer geprüften Antwort.",
    too_old: "Diese Antwort ist mehr als 15 Minuten alt. Stellen Sie die Frage erneut, und behalten Sie sie dann.",
    already_kept: "Aus diesem Lauf wurde bereits ein Dauerauftrag behalten.",
    person_limit: "Sie haben hier 3 Daueraufträge, mehr kann eine Person nicht behalten. Löschen Sie zuerst einen.",
    organization_limit:
      "Diese Organisation hat 10 Daueraufträge, mehr kann sie nicht haben. Zuerst muss einer gelöscht werden oder ablaufen.",
    no_order: "Keiner Ihrer Daueraufträge hat diese ID.",
    stopped:
      "Dieser Dauerauftrag wurde gestoppt, von einer Administratorin oder einem Administrator oder weil das zugehörige Konto deaktiviert wurde. Er kann deshalb nicht verlängert werden. Löschen Sie ihn, und behalten Sie die Frage dann erneut.",
    no_read_permissions: "Ihre Rollen hier haben keine der Leseberechtigungen, die der Lauf eines Dauerauftrags braucht.",
  },
  // Why an order is paused or stopped.
  reasons: {
    no_checked_answer:
      "Pausiert: Die letzten Läufe ergaben keine Antwort, die die Prüfung bestand. Verlängern Sie ihn, um es erneut zu versuchen.",
    administrator: "Von einer Administratorin oder einem Administrator gestoppt",
    account_disabled:
      "Gestoppt: Das zugehörige Konto wurde deaktiviert. Wird es wieder aktiviert, kommt der Dauerauftrag nicht zurück. Wer ihn behalten hat, behält die Frage erneut.",
    generation:
      "Pausiert: Seit der Dauerauftrag behalten oder zuletzt verlängert wurde, wurde das Passwort des zugehörigen Kontos geändert oder zurückgesetzt. Wer ihn behalten hat, verlängert ihn aus einer neuen Anmeldung.",
    session_ended:
      "Pausiert: Eine Administratorin oder ein Administrator hat den zweiten Faktor oder die Passkeys des zugehörigen Kontos entfernt. Damit endete die Anmeldung, aus der er behalten oder zuletzt verlängert wurde. Wer ihn behalten hat, verlängert ihn aus einer neuen Anmeldung.",
    second_factor_owed:
      "Pausiert: Diese Organisation verlangt die Anmeldung in zwei Schritten, und die Anmeldung, aus der er behalten oder zuletzt verlängert wurde, erfüllt das nicht. Wer ihn behalten hat, richtet sie unter „Mein Konto“ ein, meldet sich damit an und verlängert ihn.",
    inactive:
      "Pausiert: Das zugehörige Konto ist nicht aktiv. Wer ihn behalten hat, verlängert ihn, sobald das Konto wieder aktiv ist.",
    membership:
      "Pausiert: Das zugehörige Konto ist kein Mitglied dieser Organisation mehr. Wer ihn behalten hat, verlängert ihn, sobald es wieder Mitglied ist.",
    no_permissions:
      "Pausiert: Das zugehörige Konto hat keine der Leseberechtigungen mehr, mit denen er behalten wurde. Wer ihn behalten hat, verlängert ihn, sobald die Rollen des Kontos wieder eine enthalten.",
  },
  // The words of a last outcome that no run wrote. How a run ended is in `askGerman.outcomeWords`.
  outcomes: {
    budget:
      "Nicht ausgeführt: Die Daueraufträge dieser Organisation haben ihr Modellbudget für die letzten 24 Stunden aufgebraucht. Er wird ausgeführt, sobald wieder Platz ist.",
  },
};
