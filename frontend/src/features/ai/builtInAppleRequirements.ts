import type { AppleRequirementsCopy } from "./appleRequirementsCopy";

/** The Mac app checks the local framework, so it needs no server setup or host declarations. */
export function builtInAppleRequirements(copy: AppleRequirementsCopy, de: boolean): AppleRequirementsCopy {
  return {
    ...copy,
    intro: automatic => de
      ? `Integriert erfordert Apple Intelligence, macOS 27.2 oder neuer, einen M2 oder neuer und mindestens 8.192 Token Kontext. ${automatic ? "Automatische Zusammenfassungen können auch den anderen privaten Dienst verwenden." : ""}`
      : `Built-in requires Apple Intelligence, macOS 27.2 or later, an M2 or newer chip and at least 8,192 tokens of context. ${automatic ? "Automatic summaries can also use your other private service." : ""}`,
    lines: {
      ...copy.lines,
      macos_unreadable: () => de ? "Die macOS-Version konnte nicht gelesen werden. Öffnen Sie die App erneut und prüfen Sie die Voraussetzungen." : "Could not read this Mac’s macOS version. Reopen the app and check requirements again.",
      chip_unreadable: () => de ? "Der Chip konnte nicht ermittelt werden. Öffnen Sie die App erneut und prüfen Sie die Voraussetzungen." : "Could not identify this Mac’s chip. Reopen the app and check requirements again.",
      macos_too_old: () => de ? "Aktualisieren Sie diesen Mac auf macOS 27.2 oder neuer." : "Update this Mac to macOS 27.2 or later.",
      chip_too_old: () => de ? "Ein M2 oder neuer ist erforderlich. Wählen Sie einen anderen Anbieter." : "This Mac needs an M2 or newer chip. Choose another provider.",
      window_not_measured: () => de ? "Prüfen Sie das Kontextfenster des integrierten Modells. Dabei werden keine Inventardaten verwendet." : "Check requirements to verify the built-in model’s context window. This uses no inventory data.",
      window_waits: () => de ? "Prüfen Sie zuerst macOS und Chip." : "Check the macOS version and chip first.",
      window_too_small: () => de ? "Das Modell unterstützt weniger als 8.192 Token. Wählen Sie einen anderen Anbieter." : "The built-in model supports fewer than 8,192 tokens. Choose another provider."
    },
    measurementError: reason => de ? `Das Kontextfenster konnte nicht geprüft werden. ${reason}` : `Could not verify the built-in model’s context window. ${reason}`
  };
}
