import { ApiError } from "@/config/api";
import type { Locale } from "@/i18n/LocaleContext";

export function conflictText(error: unknown, locale: Locale): string | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const body = error.body as { detail?: { code?: unknown; updatedAt?: unknown; updatedBy?: unknown } } | null;
  const detail = body?.detail;
  if (detail?.code !== "card_changed") return null;
  const de = locale === "de";
  const at = typeof detail.updatedAt === "string" ? new Date(detail.updatedAt).toLocaleString(locale) : null;
  const who = typeof detail.updatedBy === "string" ? detail.updatedBy : null;
  if (de) {
    const reason = at ? `Diese Karte wurde am ${at}${who ? ` von ${who}` : ""} geändert.` : "Diese Karte wurde entfernt.";
    return `${reason} Ihre Änderung wurde nicht übernommen. Kopieren Sie Ihren Entwurf und laden Sie die Karte neu.`;
  }
  const reason = at ? `This card changed on ${at}${who ? ` (saved by ${who})` : ""}.` : "This card was removed.";
  return `${reason} Your change was not applied. Copy your draft and reload the card.`;
}
