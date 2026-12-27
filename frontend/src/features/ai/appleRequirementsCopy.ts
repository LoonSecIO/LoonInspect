// The Apple card's Requirements block (#1185): every word an administrator reads there, in both
// languages, in one place. The server sends each check's verdict as a code
// (backend/app/core/apple_requirements.py) and the page chooses the line. The one piece of server
// text shown is the reason a measurement could not finish, as a failed Send shows its own.
import type { Locale } from "@/i18n/LocaleContext";
import type { AppleCheck } from "./api";

type Line = (check: AppleCheck, measured: string | null) => string;

export interface AppleRequirementsCopy {
  heading: string;
  /** `automatic` is whether device summaries offer the Automatic choice here, the one exception to the rule (#1248). */
  intro: (automatic: boolean) => string;
  check: string;
  checking: string;
  checkMet: string;
  checkUnmet: string;
  checkUnavailable: string;
  loadFailed: string;
  checkFailed: string;
  sendBlocked: string;
  /** All three are met for the saved card, and what Send would go to is another: a Save makes it the saved one. */
  sendNeedsSaved: string;
  /** The same, with a model on the card that Save refuses: the model is corrected first. */
  sendNeedsModel: string;
  /** A check that counts for nothing because the card was saved again elsewhere, or removed. */
  cardChanged: string;
  cardRemoved: string;
  /** Beside Save and Send, what the Requirements block further up is doing or has just found. */
  nearMeasuring: string;
  nearMet: string;
  nearUnmet: string;
  nearNotMeasured: string;
  nearNotFinished: string;
  nearChanged: string;
  state: Record<AppleCheck["state"], string>;
  lines: Record<AppleCheck["code"], Line>;
  measurementError: (reason: string) => string;
}

// Where an operator states the Mac's version and chip, and how the statement takes effect. A
// container cannot read its host. The Mac app reads its own Mac, and needs a statement only
// when its card names another machine.
const envEnglish =
  "For a container, that is the deployment's .env, applied with docker compose up -d. For the Mac app, it is ~/Library/Application Support/LoonInspect/.env, applied by quitting and reopening LoonInspect.";
const envGerman =
  "Bei einem Container ist das die .env der Installation, übernommen mit docker compose up -d. Bei der Mac-App ist es ~/Library/Application Support/LoonInspect/.env, übernommen durch Beenden und erneutes Öffnen von LoonInspect.";
const readsOnlyEnglish =
  "It reads it only when LoonInspect runs on that Mac outside a container and this card's base URL is 127.0.0.1 or localhost.";
const readsOnlyGerman =
  "Das geht nur, wenn LoonInspect auf diesem Mac außerhalb eines Containers läuft und die Basis-URL dieser Karte 127.0.0.1 oder localhost ist.";
const countsForEnglish =
  "A statement counts only for the endpoint it names: APPLE_FM_HOST_ENDPOINT must be exactly this card's base URL, and APPLE_FM_HOST_REACH must be this card's host reach (docker_desktop when neither says otherwise). Correct the .env or the card.";
const countsForGerman =
  "Eine Angabe zählt nur für den Endpunkt, den sie nennt: APPLE_FM_HOST_ENDPOINT muss genau die Basis-URL dieser Karte sein und APPLE_FM_HOST_REACH der Hostzugriff dieser Karte (docker_desktop, wenn keines von beiden etwas anderes sagt). Korrigieren Sie die .env oder die Karte.";

export const appleRequirementsEnglish: AppleRequirementsCopy = {
  heading: "Requirements",
  intro: (automatic) =>
    `Apple's on-device model needs three things on the Mac that runs fm serve: macOS 27.2 or later, an Apple M2 or newer M-series chip, and a context window of at least 8,192 tokens that LoonInspect has measured. If one is missing or cannot be checked, LoonInspect sends nothing to this card and does not switch to another provider by itself.${automatic ? " Device summaries set to Automatic are the exception: they can use your other private service." : ""} The other cards work as before: you can choose one of them.`,
  check: "Check requirements",
  checking: "Measuring the context window…",
  checkMet: "All three requirements are met for the saved card.",
  checkUnmet: "Not all requirements are met or verified for the saved card. See the requirements above.",
  checkUnavailable: "Check requirements needs the flag, the consent, system:write and a saved card.",
  loadFailed: "The requirements could not be read. Reload this page to try again.",
  checkFailed: "Check requirements did not finish. Reload this page and try again.",
  sendBlocked: "Sending to this card needs all three requirements above to be met.",
  sendNeedsSaved:
    "The requirements above are for the card as it is saved, and this page would send to another base URL, model or host reach. Choose Save to make the card here the saved one. To go back to the saved card instead, reload this page.",
  sendNeedsModel:
    "The requirements above are for the card as it is saved, and the model here is another. This card takes only the model system: change the model to system to send.",
  cardChanged:
    "The Apple card was saved again somewhere else after this page read it, so this check does not count for it. The requirements above and the fields below are for the card as it is saved now. Choose Check requirements to measure it.",
  cardRemoved:
    "The Apple card was removed somewhere else after this page read it, so there is no saved card to check. Choose Save to save the card again.",
  nearMeasuring: "Measuring the context window for the saved card. This can take a minute. Save and Remove wait until it has ended, and Send until all three requirements above are met.",
  nearMet: "The saved card meets all three requirements above.",
  nearUnmet: "The saved card does not meet all three requirements. Which one, and what to do about it, is under Requirements above.",
  nearNotMeasured: "The context window could not be measured. The reason is under Requirements above.",
  nearNotFinished: "Check requirements did not finish. The reason is under Requirements above.",
  nearChanged: "The check does not count: the Apple card was saved again or removed somewhere else. What to do is under Requirements above.",
  state: { pass: "Met", fail: "Not met", unverified: "Not verified" },
  lines: {
    macos_ok: (check) =>
      check.source === "this_mac"
        ? `macOS ${check.value}: 27.2 or later. Read from this Mac.`
        : `macOS ${check.value}: 27.2 or later. Stated in APPLE_FM_HOST_VERSION.`,
    macos_too_old: (check) =>
      `macOS ${check.value} is older than 27.2. Update macOS on the Mac that runs fm serve, then choose Check requirements. Or choose another provider.`,
    macos_unreadable: () =>
      "LoonInspect could not read this Mac's macOS version. Run sw_vers -productVersion in Terminal. If it prints a version, quit and reopen LoonInspect, then choose Check requirements.",
    macos_not_stated: () =>
      `LoonInspect cannot read the macOS version of the Mac that runs fm serve. ${readsOnlyEnglish} Otherwise the version is stated in LoonInspect's .env: on that Mac, run sw_vers -productVersion, then set APPLE_FM_HOST_VERSION to what it prints and APPLE_FM_HOST_ENDPOINT to this card's base URL. ${envEnglish}`,
    macos_stated_elsewhere: () =>
      `LoonInspect's .env states a macOS version for another endpoint, so it does not count for this card. ${countsForEnglish} ${envEnglish}`,
    macos_statement_unreadable: (check) =>
      `APPLE_FM_HOST_VERSION is set to "${check.value}", which LoonInspect cannot read as a macOS version. On the Mac that runs fm serve, run sw_vers -productVersion and set APPLE_FM_HOST_VERSION in LoonInspect's .env to exactly what it prints, for example 27.2. ${envEnglish}`,
    chip_ok: (check) =>
      check.source === "this_mac"
        ? `${check.value}: M2 or newer. Read from this Mac.`
        : `${check.value}: M2 or newer. Stated in APPLE_FM_HOST_CHIP.`,
    chip_too_old: (check) =>
      `${check.value} is not an M2 or newer M-series chip. This cannot be changed on this Mac. Choose another provider, or run fm serve on a Mac with an M2 or newer chip.`,
    chip_unreadable: () =>
      "LoonInspect could not read this Mac's chip. Run sysctl -n machdep.cpu.brand_string in Terminal. If it prints a name such as Apple M2, quit and reopen LoonInspect, then choose Check requirements.",
    chip_not_stated: () =>
      `LoonInspect cannot read the chip of the Mac that runs fm serve. ${readsOnlyEnglish} Otherwise the chip is stated in LoonInspect's .env: on that Mac, run sysctl -n machdep.cpu.brand_string, then set APPLE_FM_HOST_CHIP to what it prints, for example Apple M2 Pro, and APPLE_FM_HOST_ENDPOINT to this card's base URL. ${envEnglish}`,
    chip_stated_elsewhere: () =>
      `LoonInspect's .env states a chip for another endpoint, so it does not count for this card. ${countsForEnglish} ${envEnglish}`,
    chip_statement_unreadable: (check) =>
      `APPLE_FM_HOST_CHIP is set to "${check.value}", which LoonInspect cannot read as a chip name. On the Mac that runs fm serve, run sysctl -n machdep.cpu.brand_string and set APPLE_FM_HOST_CHIP in LoonInspect's .env to exactly what it prints, for example Apple M2 Pro. ${envEnglish}`,
    window_ok: (_check, measured) =>
      measured ? `Context window: at least 8,192 tokens. Measured ${measured}.` : "Context window: at least 8,192 tokens.",
    window_not_measured: () =>
      "The context window has not been measured for this base URL, model, macOS version and chip. Choose Check requirements. LoonInspect sends fm serve three made-up requests, the largest of 8,192 tokens, with nothing from your fleet in them, and records whether fm serve accepted the largest. If fm serve refuses the largest, LoonInspect asks twice more to be sure. This can take a minute.",
    window_waits: () =>
      "Not measured, because another requirement above is not met. LoonInspect sends fm serve nothing until the macOS version and the chip are both met. Once they are, choose Check requirements.",
    window_too_small: () =>
      "fm serve refused a made-up request of 8,192 tokens, so its context window is smaller than 8,192 tokens. Apple gives that window to an M2 or newer chip on macOS 27.2 or later: check both on the Mac that runs fm serve, then choose Check requirements. Or choose another provider."
  },
  measurementError: (reason) =>
    `LoonInspect could not measure the context window: ${reason} Check that fm serve is running on the Mac, choose Load models to see whether it answers, then choose Check requirements.`
};

export const appleRequirementsGerman: AppleRequirementsCopy = {
  heading: "Voraussetzungen",
  intro: (automatic) =>
    `Apples On-Device-Modell setzt auf dem Mac, auf dem fm serve läuft, drei Dinge voraus: macOS 27.2 oder neuer, einen Apple M2 oder einen neueren Chip der M-Reihe und ein Kontextfenster von mindestens 8.192 Token, das LoonInspect gemessen hat. Fehlt eines davon oder lässt es sich nicht prüfen, sendet LoonInspect nichts an diese Karte und wechselt nicht von selbst zu einem anderen Anbieter.${automatic ? " Eine Ausnahme sind Gerätezusammenfassungen mit der Auswahl „Automatisch“: Sie können Ihren anderen privaten Dienst verwenden." : ""} Die anderen Karten funktionieren wie bisher: Sie können eine davon wählen.`,
  check: "Voraussetzungen prüfen",
  checking: "Kontextfenster wird gemessen…",
  checkMet: "Alle drei Voraussetzungen sind für die gespeicherte Karte erfüllt.",
  checkUnmet: "Nicht alle Voraussetzungen sind für die gespeicherte Karte erfüllt oder geprüft. Siehe die Voraussetzungen oben.",
  checkUnavailable: "„Voraussetzungen prüfen“ setzt das Flag, die Einwilligung, system:write und eine gespeicherte Karte voraus.",
  loadFailed: "Die Voraussetzungen konnten nicht gelesen werden. Laden Sie die Seite neu, um es erneut zu versuchen.",
  checkFailed: "„Voraussetzungen prüfen“ wurde nicht abgeschlossen. Laden Sie die Seite neu und versuchen Sie es erneut.",
  sendBlocked: "Senden an diese Karte setzt voraus, dass alle drei Voraussetzungen oben erfüllt sind.",
  sendNeedsSaved:
    "Die Voraussetzungen oben gelten für die Karte, wie sie gespeichert ist, und diese Seite würde an eine andere Basis-URL, ein anderes Modell oder einen anderen Hostzugriff senden. Wählen Sie „Speichern“, um die Karte hier zur gespeicherten zu machen. Um stattdessen zur gespeicherten Karte zurückzukehren, laden Sie diese Seite neu.",
  sendNeedsModel:
    "Die Voraussetzungen oben gelten für die Karte, wie sie gespeichert ist, und das Modell hier ist ein anderes. Diese Karte nimmt nur das Modell system: Ändern Sie das Modell auf system, um zu senden.",
  cardChanged:
    "Die Apple-Karte wurde an anderer Stelle erneut gespeichert, nachdem diese Seite sie gelesen hatte; diese Prüfung zählt daher nicht für sie. Die Voraussetzungen oben und die Felder unten gelten für die Karte, wie sie jetzt gespeichert ist. Wählen Sie „Voraussetzungen prüfen“, um sie zu messen.",
  cardRemoved:
    "Die Apple-Karte wurde an anderer Stelle entfernt, nachdem diese Seite sie gelesen hatte; es gibt daher keine gespeicherte Karte zu prüfen. Wählen Sie „Speichern“, um die Karte erneut zu speichern.",
  nearMeasuring: "Das Kontextfenster wird für die gespeicherte Karte gemessen. Das kann eine Minute dauern. Speichern und Entfernen warten, bis die Messung beendet ist, und Senden, bis alle drei Voraussetzungen oben erfüllt sind.",
  nearMet: "Die gespeicherte Karte erfüllt alle drei Voraussetzungen oben.",
  nearUnmet: "Die gespeicherte Karte erfüllt nicht alle drei Voraussetzungen. Welche es ist und was zu tun ist, steht oben unter Voraussetzungen.",
  nearNotMeasured: "Das Kontextfenster konnte nicht gemessen werden. Den Grund finden Sie oben unter Voraussetzungen.",
  nearNotFinished: "„Voraussetzungen prüfen“ wurde nicht abgeschlossen. Den Grund finden Sie oben unter Voraussetzungen.",
  nearChanged: "Die Prüfung zählt nicht: Die Apple-Karte wurde an anderer Stelle erneut gespeichert oder entfernt. Was zu tun ist, steht oben unter Voraussetzungen.",
  state: { pass: "Erfüllt", fail: "Nicht erfüllt", unverified: "Nicht geprüft" },
  lines: {
    macos_ok: (check) =>
      check.source === "this_mac"
        ? `macOS ${check.value}: 27.2 oder neuer. Von diesem Mac gelesen.`
        : `macOS ${check.value}: 27.2 oder neuer. In APPLE_FM_HOST_VERSION angegeben.`,
    macos_too_old: (check) =>
      `macOS ${check.value} ist älter als 27.2. Aktualisieren Sie macOS auf dem Mac, auf dem fm serve läuft, und wählen Sie dann „Voraussetzungen prüfen“. Oder wählen Sie einen anderen Anbieter.`,
    macos_unreadable: () =>
      "LoonInspect konnte die macOS-Version dieses Macs nicht lesen. Führen Sie im Terminal sw_vers -productVersion aus. Wird eine Version ausgegeben, beenden und öffnen Sie LoonInspect erneut und wählen Sie dann „Voraussetzungen prüfen“.",
    macos_not_stated: () =>
      `LoonInspect kann die macOS-Version des Macs, auf dem fm serve läuft, nicht lesen. ${readsOnlyGerman} Andernfalls wird die Version in der .env von LoonInspect angegeben: Führen Sie auf diesem Mac sw_vers -productVersion aus und tragen Sie dann die Ausgabe als APPLE_FM_HOST_VERSION und die Basis-URL dieser Karte als APPLE_FM_HOST_ENDPOINT ein. ${envGerman}`,
    macos_stated_elsewhere: () =>
      `Die .env von LoonInspect gibt eine macOS-Version für einen anderen Endpunkt an; für diese Karte zählt sie nicht. ${countsForGerman} ${envGerman}`,
    macos_statement_unreadable: (check) =>
      `APPLE_FM_HOST_VERSION steht auf „${check.value}“; das kann LoonInspect nicht als macOS-Version lesen. Führen Sie auf dem Mac, auf dem fm serve läuft, sw_vers -productVersion aus und tragen Sie in der .env von LoonInspect genau die Ausgabe als APPLE_FM_HOST_VERSION ein, zum Beispiel 27.2. ${envGerman}`,
    chip_ok: (check) =>
      check.source === "this_mac"
        ? `${check.value}: M2 oder neuer. Von diesem Mac gelesen.`
        : `${check.value}: M2 oder neuer. In APPLE_FM_HOST_CHIP angegeben.`,
    chip_too_old: (check) =>
      `${check.value} ist kein M2 oder neuerer Chip der M-Reihe. Das lässt sich auf diesem Mac nicht ändern. Wählen Sie einen anderen Anbieter oder betreiben Sie fm serve auf einem Mac mit M2 oder neuerem Chip.`,
    chip_unreadable: () =>
      "LoonInspect konnte den Chip dieses Macs nicht lesen. Führen Sie im Terminal sysctl -n machdep.cpu.brand_string aus. Wird ein Name wie Apple M2 ausgegeben, beenden und öffnen Sie LoonInspect erneut und wählen Sie dann „Voraussetzungen prüfen“.",
    chip_not_stated: () =>
      `LoonInspect kann den Chip des Macs, auf dem fm serve läuft, nicht lesen. ${readsOnlyGerman} Andernfalls wird der Chip in der .env von LoonInspect angegeben: Führen Sie auf diesem Mac sysctl -n machdep.cpu.brand_string aus und tragen Sie dann die Ausgabe, zum Beispiel Apple M2 Pro, als APPLE_FM_HOST_CHIP und die Basis-URL dieser Karte als APPLE_FM_HOST_ENDPOINT ein. ${envGerman}`,
    chip_stated_elsewhere: () =>
      `Die .env von LoonInspect gibt einen Chip für einen anderen Endpunkt an; für diese Karte zählt er nicht. ${countsForGerman} ${envGerman}`,
    chip_statement_unreadable: (check) =>
      `APPLE_FM_HOST_CHIP steht auf „${check.value}“; das kann LoonInspect nicht als Chipnamen lesen. Führen Sie auf dem Mac, auf dem fm serve läuft, sysctl -n machdep.cpu.brand_string aus und tragen Sie in der .env von LoonInspect genau die Ausgabe als APPLE_FM_HOST_CHIP ein, zum Beispiel Apple M2 Pro. ${envGerman}`,
    window_ok: (_check, measured) =>
      measured ? `Kontextfenster: mindestens 8.192 Token. Gemessen am ${measured}.` : "Kontextfenster: mindestens 8.192 Token.",
    window_not_measured: () =>
      "Das Kontextfenster wurde für diese Basis-URL, dieses Modell, diese macOS-Version und diesen Chip noch nicht gemessen. Wählen Sie „Voraussetzungen prüfen“. LoonInspect sendet fm serve drei erfundene Anfragen, die nichts aus Ihrer Flotte enthalten, die größte mit 8.192 Token, und hält fest, ob fm serve die größte angenommen hat. Lehnt fm serve die größte ab, fragt LoonInspect zur Sicherheit noch zweimal nach. Das kann eine Minute dauern.",
    window_waits: () =>
      "Nicht gemessen, weil eine andere Voraussetzung oben nicht erfüllt ist. LoonInspect sendet nichts an fm serve, solange die macOS-Version und der Chip nicht beide erfüllt sind. Wählen Sie danach „Voraussetzungen prüfen“.",
    window_too_small: () =>
      "fm serve hat eine erfundene Anfrage mit 8.192 Token abgelehnt; sein Kontextfenster ist also kleiner als 8.192 Token. Apple stellt dieses Fenster auf einem M2 oder neueren Chip ab macOS 27.2 bereit: Prüfen Sie beides auf dem Mac, auf dem fm serve läuft, und wählen Sie dann „Voraussetzungen prüfen“. Oder wählen Sie einen anderen Anbieter."
  },
  measurementError: (reason) =>
    `LoonInspect konnte das Kontextfenster nicht messen: ${reason} Prüfen Sie, ob fm serve auf dem Mac läuft, wählen Sie „Modelle laden“, um zu sehen, ob es antwortet, und wählen Sie dann „Voraussetzungen prüfen“.`
};

export function appleRequirementsCopy(locale: Locale): AppleRequirementsCopy {
  return locale === "de" ? appleRequirementsGerman : appleRequirementsEnglish;
}
