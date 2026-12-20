import { describe, expect, it } from "vitest";
import { askEnglish, askGerman } from "@/features/ask/copy";
import { ENDED_BY_WORD, REFUSALS } from "@/features/ask/fixtures";

type Words = { [key: string]: string | ((...given: never[]) => string) | Words };

/** Every key's path, with what kind of thing it holds. */
function shape(words: Words, at = ""): string[] {
  return Object.entries(words).flatMap(([key, value]) =>
    typeof value === "object" ? shape(value, `${at}${key}.`) : [`${at}${key}: ${typeof value}`]
  );
}

/** Every sentence, with each function called on numbers that read as plural and as one. */
function sentences(words: Words, at = ""): [string, string][] {
  return Object.entries(words).flatMap(([key, value]): [string, string][] => {
    if (typeof value === "object") return sentences(value, `${at}${key}.`);
    if (typeof value === "string") return [[at + key, value]];
    const call = value as (...given: unknown[]) => string;
    return [
      [`${at}${key}(many)`, call(3, 7)],
      [`${at}${key}(one)`, call(1, 1)],
      [`${at}${key}(text)`, call(2, "get_device")],
    ];
  });
}

describe("the Ask page's words", () => {
  it("are in German key for key, and no sentence is empty in either language", () => {
    const outcomeWords = (line: string) => !line.startsWith("outcomeWords.");
    expect(shape(askGerman as Words).filter(outcomeWords)).toEqual(shape(askEnglish as Words).filter(outcomeWords));
    for (const words of [askEnglish, askGerman]) {
      for (const [where, sentence] of sentences(words as Words)) {
        expect(sentence.trim(), where).not.toBe("");
        expect(sentence, where).not.toMatch(/undefined|NaN|\[object/);
      }
    }
  });

  it("say one thing in the singular and another in the plural where a count is written", () => {
    for (const words of [askEnglish, askGerman]) {
      expect(words.factCount(1)).not.toBe(words.factCount(4).replace("4", "1"));
      expect(words.trailSummary(1, 1)).not.toBe(words.trailSummary(3, 2).replace("3", "1").replace("2", "1"));
      expect(words.omitted(1)).not.toBe(words.omitted(12).replace("12", "1"));
      expect(words.moreNotMade(1)).not.toBe(words.moreNotMade(3).replace("3", "1"));
    }
    for (const words of [askEnglish, askGerman]) expect(words.refused(null)).not.toMatch(/null|\(/);
    expect(askEnglish.refused(403)).toBe("Refused (403)");
    expect(askEnglish.factCount(4)).toBe("4 facts");
    expect(askEnglish.trailSummary(3, 2)).toBe("How it was answered: 3 tool calls in 2 model calls");
    expect(askGerman.trailSummary(1, 1)).toBe("So wurde geantwortet: 1 Werkzeugaufruf in 1 Modellaufruf");
    expect(askEnglish.tokens(18204, 311)).toBe("18,204 input tokens · 311 output tokens");
    expect(askGerman.tokens(18204, 311)).toBe("18.204 Eingabe-Token · 311 Ausgabe-Token");
  });

  it("hold the routes' sentence, word for word, for each refusal the routes word", () => {
    const fromRoutes = Object.keys(REFUSALS) as (keyof typeof REFUSALS)[];
    // Two have none here: the page words "no such question" itself, and an account held for
    // two-step set-up never gets this far.
    const worded = fromRoutes.filter((word) => word !== "not_found" && word !== "second_factor_owed");
    expect(worded).toHaveLength(11);
    for (const word of worded) expect(askEnglish.refusals[word], word).toBe(REFUSALS[word].body.detail);
    expect(Object.keys(askEnglish.refusals).sort()).toEqual([...worded, "not_found", "not_accepted", "failed", "no_reply"].sort());
    // No two states share a sentence.
    for (const words of [askEnglish, askGerman]) {
      expect(new Set(Object.values(words.refusals)).size).toBe(Object.keys(words.refusals).length);
    }
  });

  it("keep a German label for each of the 22 outcome words, and none of its own in English", () => {
    expect(Object.keys(ENDED_BY_WORD)).toHaveLength(22);
    expect(Object.keys(askGerman.outcomeWords).sort()).toEqual(Object.keys(ENDED_BY_WORD).sort());
    expect(askEnglish.outcomeWords).toEqual({});
    expect(new Set(Object.values(askGerman.outcomeWords)).size).toBe(22);
  });

  it("write in each German label the numbers the server's label holds", () => {
    const numbers = (text: string) => text.match(/\d+/g) ?? [];
    for (const [word, run] of Object.entries(ENDED_BY_WORD)) {
      expect(run.outcomeLabel, word).toBeTruthy();
      expect(numbers(askGerman.outcomeWords[word]), word).toEqual(numbers(run.outcomeLabel ?? ""));
    }
    expect(numbers(askGerman.refusals.other_run)).toEqual(numbers(askEnglish.refusals.other_run));
  });
});
