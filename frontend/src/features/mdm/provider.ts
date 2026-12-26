/** What a sentence calls each MDM: a product name, so the same in every language. Mirrors `PROVIDER_NAMES` in
 *  backend/app/schemas/payload.py. A value this build does not know is shown as the server spells it. */
const MDM_NAMES: Record<string, string> = { jamf: "Jamf", addigy: "Addigy" };

export function mdmName(provider: string): string {
  return MDM_NAMES[provider] ?? provider;
}
