// The Apple card's Requirements block (#1185): every word an administrator reads there, in both
// languages, in one place. The server sends each check's verdict as a code
// (backend/app/core/apple_requirements.py) and the page chooses the line. The one piece of server
// text shown is the reason a measurement could not finish, as a failed Send shows its own.
import type { Locale } from "@/i18n/LocaleContext";
import type { AppleCheck } from "./api";

type Line = (check: AppleCheck, measured: string | null) => string;

export interface AppleRequirementsCopy {
  heading: string;
  intro: string;
  check: string;
  checking: string;
  checkUnavailable: string;
  loadFailed: string;
  checkFailed: string;
  sendBlocked: string;
  state: Record<AppleCheck["state"], string>;
  lines: Record<AppleCheck["code"], Line>;
  measurementError: (reason: string) => string;
}

export const appleRequirementsEnglish: AppleRequirementsCopy = {
  heading: "Requirements",
  intro:
    "Apple's on-device model needs three things on the Mac that runs fm serve: macOS 27.2 or later, an Apple M2 or newer M-series chip, and a context window of at least 8,192 tokens that LoonInspect has measured. If one is missing or cannot be checked, LoonInspect sends nothing to this card and does not switch to another provider by itself. The other cards work as before: you can choose one of them.",
  check: "Check requirements",
  checking: "Measuring the context window…",
  checkUnavailable: "Check requirements needs the flag, the consent, system:write and a saved card.",
  loadFailed: "The requirements could not be read. Reload this page to try again.",
  checkFailed: "Check requirements did not finish. Reload this page and try again.",
  sendBlocked: "Sending to this card needs all three requirements above to be met.",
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
      "LoonInspect runs in a container and cannot read the macOS version of the Mac that runs fm serve. On that Mac, run sw_vers -productVersion. In the deployment's .env, set APPLE_FM_HOST_VERSION to the result and APPLE_FM_HOST_ENDPOINT to this card's base URL, then run docker compose up -d.",
    chip_ok: (check) =>
      check.source === "this_mac"
        ? `${check.value}: M2 or newer. Read from this Mac.`
        : `${check.value}: M2 or newer. Stated in APPLE_FM_HOST_CHIP.`,
    chip_too_old: (check) =>
      `${check.value} is not an M2 or newer M-series chip. This cannot be changed on this Mac. Choose another provider, or run fm serve on a Mac with an M2 or newer chip.`,
    chip_unreadable: () =>
      "LoonInspect could not read this Mac's chip. Run sysctl -n machdep.cpu.brand_string in Terminal. If it prints a name such as Apple M2, quit and reopen LoonInspect, then choose Check requirements.",
    chip_not_stated: () =>
      "LoonInspect runs in a container and cannot read the chip of the Mac that runs fm serve. On that Mac, run sysctl -n machdep.cpu.brand_string. In the deployment's .env, set APPLE_FM_HOST_CHIP to the result, for example Apple M2 Pro, then run docker compose up -d.",
    window_ok: (_check, measured) =>
      measured ? `Context window: at least 8,192 tokens. Measured ${measured}.` : "Context window: at least 8,192 tokens.",
    window_not_measured: () =>
      "The context window has not been measured for this base URL, model, macOS version and chip. Choose Check requirements. LoonInspect sends fm serve three made-up requests, the largest of 8,192 tokens, with nothing from your fleet in them, and records whether fm serve accepted the largest. This can take a minute.",
    window_too_small: () =>
      "fm serve refused a made-up request of 8,192 tokens, so its context window is smaller than 8,192 tokens. Apple gives that window to an M2 or newer chip on macOS 27.2 or later: check both on the Mac that runs fm serve, then choose Check requirements. Or choose another provider."
  },
  measurementError: (reason) =>
    `LoonInspect could not measure the context window: ${reason} Check that fm serve is running on the Mac, choose Load models to see whether it answers, then choose Check requirements.`
};

export const appleRequirementsGerman: AppleRequirementsCopy = {
  heading: "Voraussetzungen",
  intro:
    "Apples On-Device-Modell setzt auf dem Mac, auf dem fm serve läuft, drei Dinge voraus: macOS 27.2 oder neuer, einen Apple M2 oder einen neueren Chip der M-Reihe und ein Kontextfenster von mindestens 8.192 Token, das LoonInspect gemessen hat. Fehlt eines davon oder lässt es sich nicht prüfen, sendet LoonInspect nichts an diese Karte und wechselt nicht von selbst zu einem anderen Anbieter. Die anderen Karten funktionieren wie bisher: Sie können eine davon wählen.",
  check: "Voraussetzungen prüfen",
  checking: "Kontextfenster wird gemessen…",
  checkUnavailable: "„Voraussetzungen prüfen“ setzt das Flag, die Einwilligung, system:write und eine gespeicherte Karte voraus.",
  loadFailed: "Die Voraussetzungen konnten nicht gelesen werden. Laden Sie die Seite neu, um es erneut zu versuchen.",
  checkFailed: "„Voraussetzungen prüfen“ wurde nicht abgeschlossen. Laden Sie die Seite neu und versuchen Sie es erneut.",
  sendBlocked: "Senden an diese Karte setzt voraus, dass alle drei Voraussetzungen oben erfüllt sind.",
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
      "LoonInspect läuft in einem Container und kann die macOS-Version des Macs, auf dem fm serve läuft, nicht lesen. Führen Sie auf diesem Mac sw_vers -productVersion aus. Tragen Sie in der .env der Installation das Ergebnis als APPLE_FM_HOST_VERSION und die Basis-URL dieser Karte als APPLE_FM_HOST_ENDPOINT ein und führen Sie dann docker compose up -d aus.",
    chip_ok: (check) =>
      check.source === "this_mac"
        ? `${check.value}: M2 oder neuer. Von diesem Mac gelesen.`
        : `${check.value}: M2 oder neuer. In APPLE_FM_HOST_CHIP angegeben.`,
    chip_too_old: (check) =>
      `${check.value} ist kein M2 oder neuerer Chip der M-Reihe. Das lässt sich auf diesem Mac nicht ändern. Wählen Sie einen anderen Anbieter oder betreiben Sie fm serve auf einem Mac mit M2 oder neuerem Chip.`,
    chip_unreadable: () =>
      "LoonInspect konnte den Chip dieses Macs nicht lesen. Führen Sie im Terminal sysctl -n machdep.cpu.brand_string aus. Wird ein Name wie Apple M2 ausgegeben, beenden und öffnen Sie LoonInspect erneut und wählen Sie dann „Voraussetzungen prüfen“.",
    chip_not_stated: () =>
      "LoonInspect läuft in einem Container und kann den Chip des Macs, auf dem fm serve läuft, nicht lesen. Führen Sie auf diesem Mac sysctl -n machdep.cpu.brand_string aus. Tragen Sie in der .env der Installation das Ergebnis, zum Beispiel Apple M2 Pro, als APPLE_FM_HOST_CHIP ein und führen Sie dann docker compose up -d aus.",
    window_ok: (_check, measured) =>
      measured ? `Kontextfenster: mindestens 8.192 Token. Gemessen am ${measured}.` : "Kontextfenster: mindestens 8.192 Token.",
    window_not_measured: () =>
      "Das Kontextfenster wurde für diese Basis-URL, dieses Modell, diese macOS-Version und diesen Chip noch nicht gemessen. Wählen Sie „Voraussetzungen prüfen“. LoonInspect sendet fm serve drei erfundene Anfragen, die nichts aus Ihrer Flotte enthalten, die größte mit 8.192 Token, und hält fest, ob fm serve die größte angenommen hat. Das kann eine Minute dauern.",
    window_too_small: () =>
      "fm serve hat eine erfundene Anfrage mit 8.192 Token abgelehnt; sein Kontextfenster ist also kleiner als 8.192 Token. Apple stellt dieses Fenster auf einem M2 oder neueren Chip ab macOS 27.2 bereit: Prüfen Sie beides auf dem Mac, auf dem fm serve läuft, und wählen Sie dann „Voraussetzungen prüfen“. Oder wählen Sie einen anderen Anbieter."
  },
  measurementError: (reason) =>
    `LoonInspect konnte das Kontextfenster nicht messen: ${reason} Prüfen Sie, ob fm serve auf dem Mac läuft, wählen Sie „Modelle laden“, um zu sehen, ob es antwortet, und wählen Sie dann „Voraussetzungen prüfen“.`
};

export function appleRequirementsCopy(locale: Locale): AppleRequirementsCopy {
  return locale === "de" ? appleRequirementsGerman : appleRequirementsEnglish;
}
