import { expect, it } from "vitest";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { inventoryCopy } from "./inventoryCopy";

it("says not assessed in the words the vulnerability pages use, in both languages", () => {
  expect(inventoryCopy.en.off).toBe(en.vulnerabilities.stateOff);
  expect(inventoryCopy.de.off).toBe(de.vulnerabilities.stateOff);
  // "geprüft" throughout, as there: "bewertet" reads as rated, which a corpus answer is not.
  for (const key of ["off", "assessed", "average", "perDevice", "riskHelp"] as const) {
    expect(inventoryCopy.de[key]).not.toMatch(/bewert/i);
  }
});

it("points the German notes at what the page shows, in full sentences", () => {
  // The record's note names the two columns it means by their own headers.
  for (const column of [de.applications.record.colFirstSeen, de.applications.record.colLastSeen]) {
    expect(inventoryCopy.de.recordScope).toContain(`„${column}“`);
  }
  // Which earlier devices the history covers, and what its date is the date of.
  expect(inventoryCopy.de.changeNote).toBe(
    "Der Verlauf umfasst auch frühere Geräte, die zum Filter passen. Das Datum zeigt, wann die Änderung beobachtet wurde.");
});
