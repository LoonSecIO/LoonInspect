// The Ask page's words (#1169), in both languages.
//
// `refusals` is keyed by the word a route sends beside each refusal's sentence, and by the page's
// own names for what no route words: a question that was not accepted, an error of the server's
// own, and no reply. Where a route has a sentence, the English here is that sentence word for word,
// and `copy.test.ts` holds it to the routes' table.
//
// `outcomeWords` is empty in English on purpose. A run's outcome is shown with the label the
// server sends beside it, so the English can never differ from the backend's. German has no such
// label, so it keeps one for each word; a word it does not know falls back to the server's.

import { ordersEnglish, ordersGerman } from "@/features/ask/ordersCopy";

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

/** A word from a response, looked up in one of the page's tables by the table's own keys only. A word
 *  that names something every object has ("constructor", "__proto__") finds nothing, like any other
 *  word the table does not hold. */
export function ownWord(table: Record<string, string>, word: string | null): string | undefined {
  return word !== null && Object.hasOwn(table, word) ? table[word] : undefined;
}

export const askEnglish = {
  title: "Ask",
  intro:
    "Ask one question about this organization's Macs. A model on this machine or your private network reads the inventory through read-only tools, as you, and LoonInspect writes each fact of the answer from the record it came from. It cannot change anything.",
  kept: "Your question and its answer are kept for 30 days. Only you can read them.",
  questionLabel: "Your question",
  placeholder: "For example: how many Macs are not managed?",
  characters: (used: number, most: number) => `${used} of ${most} characters`,
  ask: "Ask",
  askAnother: "Ask another question",
  aiOffNotice: "AI features are off, so a question will not start.",
  lastQuestion: "Your last question from this browser",
  reading: "Reading the question…",

  answering: "Answering…",
  clock: (used: number, most: number) => `${used} of ${most} seconds`,
  leave: "You can leave this page. The run goes on, and the answer is kept for you here.",
  announceStart: (most: number) => `Asking. The answer can take up to ${most} seconds.`,
  overtime: (most: number) => `The ${most} seconds are over. Waiting for the run to end…`,
  stop: "Stop",
  stopping: "Stopping…",
  notAnswering: "LoonInspect is not answering. The run goes on without this page, and the page keeps asking.",
  notAnsweringYet: "LoonInspect is not answering, so this question cannot be shown yet. The page keeps asking.",
  refusedNoReason: "LoonInspect refused this request and gave no reason.",
  checkAgain: "Check again",

  asked: (when: string) => `Asked ${when}`,
  took: (seconds: number) => `${seconds} s`,

  facts: "Facts",
  factCount: (n: number) => `${n} ${plural(n, "fact", "facts")}`,
  factsNote: "Written by LoonInspect from the records the tools returned. None of these words are the model's.",
  record: "Record",
  field: "Field",
  value: "Value",
  count: "Count",
  none: "None",
  reason: "Reason",
  zeroLeavesOut: "What this zero leaves out",
  fromCall: (call: number) => `From call ${call}`,
  newValue: "New value",
  oldValue: "Old value",
  openChange: (id: string) => `Open change ${id} in Changes`,

  likelyCause: "Likely cause",
  causeNote: "The model's own words. Not checked.",
  causeWithheld:
    "The model also gave a likely cause. It is not shown: it held a number, and every number on this page is written by LoonInspect from a tool result.",

  refusedByCheck: "The model answered, but the answer failed the check, so none of it is shown.",
  stoppedAtFact: (n: number) => `The check stopped at fact ${n}.`,
  why: "Why",
  noAnswer:
    "The tools' results held nothing that answers this, or the question asks for something the agent cannot do. Nothing was written in its place.",
  cap: "The run reached a fixed limit before it had an answer. A narrower question needs fewer steps.",
  internalError: "Settings › Support says what to send.",

  trailSummary: (tools: number, models: number) =>
    `How it was answered: ${tools} ${plural(tools, "tool call", "tool calls")} in ${models} ${plural(models, "model call", "model calls")}`,
  // Over the same list on a run that gave no answer.
  trailSummaryNoAnswer: (tools: number, models: number) =>
    `What the agent did: ${tools} ${plural(tools, "tool call", "tool calls")} in ${models} ${plural(models, "model call", "model calls")}`,
  call: "Call",
  tool: "Tool",
  ranWith: "Ran with",
  result: "Result",
  returned: "Returned a result",
  refused: (status: number | null) => (status === null ? "Refused" : `Refused (${status})`),
  noResult: "No result",
  sameAs: (call: number) => `The same result as call ${call}`,
  omitted: (n: number) => `${n} ${plural(n, "item", "items")} left out of what the model was sent`,
  notMade: "Asked for, not made",
  moreNotMade: (n: number) =>
    `${n} more ${plural(n, "call was", "calls were")} asked for and not made.`,
  asWritten: "As the model wrote it",
  trimmed: "Text around the answer was dropped before the check.",
  tokens: (input: number, output: number) =>
    `${input.toLocaleString("en")} input tokens · ${output.toLocaleString("en")} output tokens`,

  showIt: "Show it",
  openAi: "Open Settings › AI",
  openDataSharing: "Open Settings › Data Sharing",
  openSupport: "Open Settings › Support",

  refusals: {
    agent_off: "The agent is off for this organization. An administrator turns it on under Settings › Feature Flags.",
    organization_changed: "Your active organization changed. Reload the page before you ask again.",
    ai_off: "AI features or AI-inference consent is off",
    no_card:
      "The agent needs a saved OpenAI-compatible card with one of its listed models. An administrator adds it under Settings › AI.",
    card_not_local:
      "The agent runs only on a model on this machine or a private network. The OpenAI-compatible card points somewhere else.",
    own_run: "Your last question is still being answered. Wait for it or stop it, then ask again.",
    other_run:
      "The agent is answering another question. It takes one at a time, and each ends within 120 seconds. Ask again then.",
    not_a_session: "Only a signed-in session can ask the agent.",
    no_read_permissions: "This account holds none of the read permissions the agent's tools need.",
    permissions_lowered: "This answer was read with permissions this account no longer holds.",
    held_elsewhere: "This run is held by another LoonInspect process. It ends on its own within three minutes.",
    not_found:
      "No question of yours is kept at this address. A question and its answer are kept for 30 days, and only the person who asked can read them.",
    not_accepted: "The question was not accepted. It must hold 1 to 500 characters of plain text.",
    failed:
      "LoonInspect reported an error of its own, and the question was not started. Ask again. If it keeps happening, Settings › Support says what to send.",
    no_reply:
      "LoonInspect did not answer, so this page does not know whether the question was started. Check that LoonInspect is running, then ask again.",
  },

  outcomeWords: {} as Record<string, string>,

  // Standing orders, in a file of their own.
  orders: ordersEnglish,
};

export type AskCopy = typeof askEnglish;

export const askGerman: AskCopy = {
  title: "Fragen",
  intro:
    "Stellen Sie eine Frage zu den Macs dieser Organisation. Ein Modell auf diesem Rechner oder in Ihrem privaten Netz liest das Inventar über Nur-Lese-Werkzeuge, mit Ihren Berechtigungen, und LoonInspect schreibt jeden Fakt der Antwort aus dem Datensatz, aus dem er stammt. Ändern kann es nichts.",
  kept: "Ihre Frage und die Antwort werden 30 Tage aufbewahrt. Nur Sie können sie lesen.",
  questionLabel: "Ihre Frage",
  placeholder: "Zum Beispiel: Wie viele Macs werden nicht verwaltet?",
  characters: (used, most) => `${used} von ${most} Zeichen`,
  ask: "Fragen",
  askAnother: "Weitere Frage stellen",
  aiOffNotice: "Die KI-Funktionen sind aus. Eine Frage wird deshalb nicht gestartet.",
  lastQuestion: "Ihre letzte Frage aus diesem Browser",
  reading: "Die Frage wird gelesen…",

  answering: "Antwort wird erarbeitet…",
  clock: (used, most) => `${used} von ${most} Sekunden`,
  leave: "Sie können diese Seite verlassen. Der Lauf geht weiter, und die Antwort wird hier für Sie aufbewahrt.",
  announceStart: (most) => `Die Frage wird gestellt. Die Antwort kann bis zu ${most} Sekunden dauern.`,
  overtime: (most) => `Die ${most} Sekunden sind um. Es wird auf das Ende des Laufs gewartet…`,
  stop: "Stoppen",
  stopping: "Wird gestoppt…",
  notAnswering: "LoonInspect antwortet nicht. Der Lauf geht ohne diese Seite weiter, und die Seite fragt weiter nach.",
  notAnsweringYet: "LoonInspect antwortet nicht, deshalb kann diese Frage noch nicht gezeigt werden. Die Seite fragt weiter nach.",
  refusedNoReason: "LoonInspect hat diese Anfrage abgelehnt und keinen Grund genannt.",
  checkAgain: "Erneut prüfen",

  asked: (when) => `Gefragt: ${when}`,
  took: (seconds) => `${seconds} s`,

  facts: "Fakten",
  factCount: (n) => `${n} ${plural(n, "Fakt", "Fakten")}`,
  factsNote:
    "Von LoonInspect aus den Datensätzen geschrieben, die die Werkzeuge geliefert haben. Kein Wort davon stammt vom Modell.",
  record: "Datensatz",
  field: "Feld",
  value: "Wert",
  count: "Anzahl",
  none: "Keine",
  reason: "Grund",
  zeroLeavesOut: "Was diese Null nicht abdeckt",
  fromCall: (call) => `Aus Aufruf ${call}`,
  newValue: "Neuer Wert",
  oldValue: "Alter Wert",
  openChange: (id) => `Änderung ${id} unter Änderungen öffnen`,

  likelyCause: "Wahrscheinliche Ursache",
  causeNote: "Eigene Worte des Modells. Nicht geprüft.",
  causeWithheld:
    "Das Modell hat auch eine wahrscheinliche Ursache genannt. Sie wird nicht gezeigt: Sie enthielt eine Zahl, und jede Zahl auf dieser Seite schreibt LoonInspect aus einem Werkzeugergebnis.",

  refusedByCheck:
    "Das Modell hat geantwortet, aber die Antwort hat die Prüfung nicht bestanden. Deshalb wird nichts davon gezeigt.",
  stoppedAtFact: (n) => `Die Prüfung endete bei Fakt ${n}.`,
  why: "Grund",
  noAnswer:
    "Die Ergebnisse der Werkzeuge enthielten nichts, was diese Frage beantwortet, oder die Frage verlangt etwas, das der Agent nicht kann. An ihrer Stelle wurde nichts geschrieben.",
  cap: "Der Lauf hat eine feste Grenze erreicht, bevor er eine Antwort hatte. Eine engere Frage braucht weniger Schritte.",
  internalError: "Unter Einstellungen › Support steht, was Sie senden sollten.",

  trailSummary: (tools, models) =>
    `So wurde geantwortet: ${tools} ${plural(tools, "Werkzeugaufruf", "Werkzeugaufrufe")} in ${models} ${plural(models, "Modellaufruf", "Modellaufrufen")}`,
  trailSummaryNoAnswer: (tools, models) =>
    `Das hat der Agent getan: ${tools} ${plural(tools, "Werkzeugaufruf", "Werkzeugaufrufe")} in ${models} ${plural(models, "Modellaufruf", "Modellaufrufen")}`,
  call: "Aufruf",
  tool: "Werkzeug",
  ranWith: "Ausgeführt mit",
  result: "Ergebnis",
  returned: "Ergebnis geliefert",
  refused: (status) => (status === null ? "Abgelehnt" : `Abgelehnt (${status})`),
  noResult: "Kein Ergebnis",
  sameAs: (call) => `Dasselbe Ergebnis wie Aufruf ${call}`,
  omitted: (n) => `${n} ${plural(n, "Eintrag", "Einträge")} nicht an das Modell gesendet`,
  notMade: "Angefordert, nicht ausgeführt",
  moreNotMade: (n) =>
    n === 1
      ? "1 weiterer Aufruf wurde angefordert und nicht ausgeführt."
      : `${n} weitere Aufrufe wurden angefordert und nicht ausgeführt.`,
  asWritten: "Wie das Modell es geschrieben hat",
  trimmed: "Text um die Antwort herum wurde vor der Prüfung verworfen.",
  tokens: (input, output) =>
    `${input.toLocaleString("de")} Eingabe-Token · ${output.toLocaleString("de")} Ausgabe-Token`,

  showIt: "Anzeigen",
  openAi: "Einstellungen › KI öffnen",
  openDataSharing: "Einstellungen › Datenfreigabe öffnen",
  openSupport: "Einstellungen › Support öffnen",

  refusals: {
    agent_off:
      "Der Agent ist für diese Organisation aus. Eine Administratorin oder ein Administrator schaltet ihn unter Einstellungen › Feature-Flags ein.",
    organization_changed: "Ihre aktive Organisation hat sich geändert. Laden Sie die Seite neu, bevor Sie erneut fragen.",
    ai_off: "KI-Funktionen oder die Einwilligung zur KI-Inferenz sind aus",
    no_card:
      "Der Agent braucht eine gespeicherte OpenAI-kompatible Karte mit einem seiner gelisteten Modelle. Eine Administratorin oder ein Administrator fügt sie unter Einstellungen › KI hinzu.",
    card_not_local:
      "Der Agent läuft nur mit einem Modell auf diesem Rechner oder in einem privaten Netz. Die OpenAI-kompatible Karte zeigt auf eine andere Adresse.",
    own_run: "Ihre letzte Frage wird noch beantwortet. Warten Sie darauf oder stoppen Sie sie, und fragen Sie dann erneut.",
    other_run:
      "Der Agent beantwortet gerade eine andere Frage. Er nimmt jeweils nur eine an, und jede endet innerhalb von 120 Sekunden. Fragen Sie danach erneut.",
    not_a_session: "Nur eine angemeldete Sitzung kann den Agenten fragen.",
    no_read_permissions: "Dieses Konto hat keine der Leseberechtigungen, die die Werkzeuge des Agenten brauchen.",
    permissions_lowered: "Diese Antwort wurde mit Berechtigungen gelesen, die dieses Konto nicht mehr hat.",
    held_elsewhere: "Diesen Lauf hält ein anderer LoonInspect-Prozess. Er endet von selbst innerhalb von drei Minuten.",
    not_found:
      "Unter dieser Adresse ist keine Ihrer Fragen aufbewahrt. Eine Frage und ihre Antwort werden 30 Tage aufbewahrt, und nur die Person, die gefragt hat, kann sie lesen.",
    not_accepted: "Die Frage wurde nicht angenommen. Sie muss 1 bis 500 Zeichen reinen Text enthalten.",
    failed:
      "LoonInspect hat einen eigenen Fehler gemeldet, und die Frage wurde nicht gestartet. Fragen Sie erneut. Tritt es weiterhin auf, steht unter Einstellungen › Support, was Sie senden sollten.",
    no_reply:
      "LoonInspect hat nicht geantwortet. Diese Seite weiß deshalb nicht, ob die Frage gestartet wurde. Prüfen Sie, ob LoonInspect läuft, und fragen Sie dann erneut.",
  },

  outcomeWords: {
    answered: "Beantwortet",
    answer_refused: "Antwort zurückgehalten: Sie hat die Prüfung nicht bestanden",
    no_answer: "Keine Antwort: Die Werkzeuge konnten das nicht beantworten",
    model_call_cap: "An der Grenze von 8 Modellaufrufen gestoppt",
    tool_call_cap: "An der Grenze von 16 Werkzeugaufrufen gestoppt",
    token_cap: "An der Grenze für Eingabe-Token gestoppt",
    time_cap: "Nach 120 Sekunden gestoppt",
    call_timeout: "Gestoppt: Das Modell hat nicht rechtzeitig geantwortet",
    model_refused: "Das Modell hat abgelehnt",
    context_window_exceeded: "Das Kontextfenster des Modells war voll",
    reply_cut_off: "Die Antwort des Modells wurde abgeschnitten",
    empty_reply: "Das Modell hat nichts zurückgegeben",
    access_ended: "Gestoppt: Der Lauf konnte nicht mehr als die fragende Person lesen",
    busy: "Eine andere KI-Anfrage dieses Kontos lief gerade",
    model_error: "Fehler beim Modellserver",
    ai_off: "KI-Funktionen oder die Einwilligung zur KI-Inferenz sind aus",
    agent_off: "Gestoppt: Der Agent wurde für diese Organisation ausgeschaltet",
    card_changed: "Gestoppt: Die Modellkarte wurde geändert oder entfernt",
    model_not_listed: "Nicht ausgeführt: Dieses Modell steht nicht auf der Liste des Agenten",
    apple_model: "Nicht ausgeführt: Der Agent verwendet Apples On-Device-Modell nicht",
    anthropic_route: "Nicht ausgeführt: Der Agent ist für die Anthropic-Karte aus",
    internal_error: "Gestoppt: ein unerwarteter Fehler in LoonInspect",
    stopped: "Von der fragenden Person gestoppt",
    interrupted: "Unterbrochen: LoonInspect wurde beendet, bevor der Lauf endete",
  },

  orders: ordersGerman,
};
