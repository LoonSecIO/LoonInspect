import { describe, expect, it } from "vitest";
import { askEnglish, askGerman } from "@/features/ask/copy";
import { ENDED_BY_WORD, REFUSALS } from "@/features/ask/fixtures";
import { ordersEnglish, ordersGerman } from "@/features/ask/ordersCopy";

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
    // Four tables are German alone: in English the page shows the server's own sentence for each word.
    // `backend/tests/agent/test_agent_order_page_words.py` holds the three of the orders to the server's.
    const inBoth = (line: string) => !/^(outcomeWords|orders\.(refusals|reasons|outcomes))\./.test(line);
    expect(shape(askGerman as Words).filter(inBoth)).toEqual(shape(askEnglish as Words).filter(inBoth));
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
      expect(words.trailSummaryNoAnswer(1, 1)).not.toBe(words.trailSummaryNoAnswer(3, 2).replace("3", "1").replace("2", "1"));
      // The two headings differ in their first words alone: the counts read the same under both.
      expect(words.trailSummaryNoAnswer(3, 2).split(": ")[1]).toBe(words.trailSummary(3, 2).split(": ")[1]);
      expect(words.trailSummaryNoAnswer(3, 2).split(": ")[0]).not.toBe(words.trailSummary(3, 2).split(": ")[0]);
      expect(words.omitted(1)).not.toBe(words.omitted(12).replace("12", "1"));
      expect(words.moreNotMade(1)).not.toBe(words.moreNotMade(3).replace("3", "1"));
    }
    for (const words of [askEnglish, askGerman]) expect(words.refused(null)).not.toMatch(/null|\(/);
    expect(askEnglish.refused(403)).toBe("Refused (403)");
    expect(askEnglish.factCount(4)).toBe("4 facts");
    expect(askEnglish.trailSummary(3, 2)).toBe("How it was answered: 3 tool calls in 2 model calls");
    expect(askGerman.trailSummary(1, 1)).toBe("So wurde geantwortet: 1 Werkzeugaufruf in 1 Modellaufruf");
    expect(askEnglish.trailSummaryNoAnswer(3, 2)).toBe("What the agent did: 3 tool calls in 2 model calls");
    expect(askGerman.trailSummaryNoAnswer(1, 1)).toBe("Das hat der Agent getan: 1 Werkzeugaufruf in 1 Modellaufruf");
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

  it("keep a German label for each of the 24 outcome words, and none of its own in English", () => {
    expect(Object.keys(ENDED_BY_WORD)).toHaveLength(24);
    expect(Object.keys(askGerman.outcomeWords).sort()).toEqual(Object.keys(ENDED_BY_WORD).sort());
    expect(askEnglish.outcomeWords).toEqual({});
    expect(new Set(Object.values(askGerman.outcomeWords)).size).toBe(24);
  });

  it("word the two limits and the switch's ending as they were ruled, in the server's label and in German", () => {
    const ruled: [string, string, string][] = [
      ["tool_call_cap", "Stopped at the limit of 16 tool calls", "An der Grenze von 16 Werkzeugaufrufen gestoppt"],
      ["model_call_cap", "Stopped at the limit of 8 model calls", "An der Grenze von 8 Modellaufrufen gestoppt"],
      ["agent_off", "Stopped: the agent was turned off for this organization", "Gestoppt: Der Agent wurde für diese Organisation ausgeschaltet"],
    ];
    for (const [word, english, german] of ruled) {
      expect(ENDED_BY_WORD[word].outcomeLabel, word).toBe(english);
      expect(askGerman.outcomeWords[word], word).toBe(german);
    }
  });

  it("write in each German label the numbers the server's label holds", () => {
    const numbers = (text: string) => text.match(/\d+/g) ?? [];
    for (const [word, run] of Object.entries(ENDED_BY_WORD)) {
      expect(run.outcomeLabel, word).toBeTruthy();
      expect(numbers(askGerman.outcomeWords[word]), word).toEqual(numbers(run.outcomeLabel ?? ""));
    }
    expect(numbers(askGerman.refusals.other_run)).toEqual(numbers(askEnglish.refusals.other_run));
  });

  it("write every sentence of the orders in German apart from its English", () => {
    const german = new Map(sentences(askGerman.orders as Words));
    for (const [where, sentence] of sentences(askEnglish.orders as Words)) expect(german.get(where), where).not.toBe(sentence);
  });

  it("say one value or one answer in the singular, and never call an answer that was put differently a change", () => {
    expect([ordersEnglish.changed("Dec 22", 1), ordersEnglish.changed("Dec 22", 3)]).toEqual(["Dec 22: 1 value changed", "Dec 22: 3 values changed"]);
    expect([ordersGerman.changed("22.12.", 1), ordersGerman.changed("22.12.", 3)]).toEqual(["22.12.: 1 Wert geändert", "22.12.: 3 Werte geändert"]);
    expect([1, 4].map(ordersEnglish.statedDifferently)).toEqual(["Answered differently once, with no value changed", "Answered differently 4 times, with no value changed"]);
    expect([1, 4].map(ordersGerman.statedDifferently)).toEqual(["Einmal anders beantwortet, ohne geänderten Wert", "4-mal anders beantwortet, ohne geänderten Wert"]);
  });
});
