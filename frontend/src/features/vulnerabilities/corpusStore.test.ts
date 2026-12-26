import { describe, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { answeringKeys, useCorpusStore } from "./corpusStore";

vi.mock("@/config/api", () => ({ apiRequest: vi.fn() }));

/** The one decision this store makes (#529), held where the node lane can hold it: what the
 *  navigation tree is handed, for each of the three reads. */
describe("answeringKeys", () => {
  it("answers only for a date from a read that landed", () => {
    expect([...answeringKeys("read", "2026-09-17")]).toEqual(["corpus"]);
    expect([...answeringKeys("read", null)]).toEqual([]);
  });

  it("a read that failed, and one still in flight, are empty — never 'off'", () => {
    // Both hide the entry, and neither is evidence that the corpus is silent: `read` keeps
    // them distinguishable from `read`+`null` for anything that ever needs to say why (#150).
    expect([...answeringKeys("failed", null)]).toEqual([]);
    expect([...answeringKeys("loading", null)]).toEqual([]);
    // A date left over from a previous answer cannot list the entry under either of them.
    expect([...answeringKeys("failed", "2026-09-17")]).toEqual([]);
    expect([...answeringKeys("loading", "2026-09-17")]).toEqual([]);
  });
});

describe("forget", () => {
  const store = () => useCorpusStore.getState();
  const FRESH = { read: "loading", corpusAsOf: null, answering: new Set() };

  it("goes back to what a page load gives when the account it was read for leaves", async () => {
    vi.mocked(apiRequest).mockResolvedValue({ corpusAsOf: "2026-09-17" });
    await store().load();
    expect(store()).toMatchObject({ read: "read", corpusAsOf: "2026-09-17", answering: new Set(["corpus"]) });
    store().forget();
    expect(store()).toMatchObject(FRESH);
  });

  it.each(["an answer", "a failure"])("takes nothing from %s that arrives after the next account's own", async (late) => {
    let arrive!: () => void;
    vi.mocked(apiRequest).mockReturnValueOnce(new Promise((resolve, reject) => {
      arrive = () => (late === "an answer" ? resolve({ corpusAsOf: "2026-09-17" }) : reject(new Error("no answer")));
    }));
    const slow = store().load();
    store().forget();
    vi.mocked(apiRequest).mockResolvedValue({ corpusAsOf: null });
    await store().load();
    arrive();
    await slow;
    expect(store()).toMatchObject({ read: "read", corpusAsOf: null, answering: new Set() });
  });
});
