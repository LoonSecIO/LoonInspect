import { beforeEach, describe, expect, it, vi } from "vitest";
import type { FeatureFlag } from "@/features/settings/types";

const listFeatureFlags = vi.fn();
vi.mock("@/features/settings/api", () => ({ listFeatureFlags: () => listFeatureFlags() }));

const { enabledKeys, flagGate, useFeatureFlagStore, withFlag } = await import("@/features/settings/flagStore");

const AI = "ai_features";
const flag = (key: string, enabled: boolean): FeatureFlag => ({ key, label: key, description: key, enabled });
const store = () => useFeatureFlagStore.getState();

beforeEach(() => {
  listFeatureFlags.mockReset();
  useFeatureFlagStore.setState({ read: "loading", enabled: new Set<string>() });
});

describe("the flag set", () => {
  it.each([true, false])("preserves a confirmed toggle to %s over an older listing", async (enabled) => {
    let answer!: (flags: FeatureFlag[]) => void;
    listFeatureFlags.mockReturnValue(new Promise<FeatureFlag[]>((resolve) => { answer = resolve; }));
    const loading = store().load();
    store().apply(flag(AI, enabled));
    answer([flag(AI, !enabled), flag("other", true)]);
    await loading;

    expect(store().read).toBe("read");
    expect(store().enabled.has(AI)).toBe(enabled);
    expect(store().enabled.has("other")).toBe(true);

    // A later listing is authoritative again; patches are only overlaid on older reads.
    listFeatureFlags.mockResolvedValue([flag(AI, !enabled)]);
    await store().load();
    expect(store().enabled.has(AI)).toBe(!enabled);
  });

  it.each([false, true])("ignores a superseded read, including failure: %s", async (fails) => {
    let answer!: (flags: FeatureFlag[]) => void;
    let reject!: (error: Error) => void;
    listFeatureFlags.mockReturnValueOnce(new Promise<FeatureFlag[]>((resolve, fail) => {
      answer = resolve;
      reject = fail;
    }));
    const older = store().load();
    listFeatureFlags.mockResolvedValueOnce([flag(AI, true)]);
    await store().load();
    if (fails) reject(new Error("old session failed"));
    else answer([flag(AI, false)]);
    await older;
    expect(store().read).toBe("read");
    expect(store().enabled.has(AI)).toBe(true);
  });

  it("keeps the latest confirmed toggle for each flag during a read", async () => {
    let answer!: (flags: FeatureFlag[]) => void;
    listFeatureFlags.mockReturnValue(new Promise<FeatureFlag[]>((resolve) => { answer = resolve; }));
    const loading = store().load();
    store().apply(flag(AI, true));
    store().apply(flag("other", true));
    store().apply(flag(AI, false));
    answer([flag(AI, true), flag("other", false)]);
    await loading;
    expect([...store().enabled]).toEqual(["other"]);
  });

  it("a confirmed toggle cannot turn a failed full listing into a successful read", async () => {
    let reject!: (error: Error) => void;
    listFeatureFlags.mockReturnValue(new Promise<FeatureFlag[]>((_, fail) => { reject = fail; }));
    const loading = store().load();
    store().apply(flag(AI, true));
    reject(new Error("listing failed"));
    await loading;
    expect(store().read).toBe("failed");
    expect([...store().enabled]).toEqual([]);
  });

  it("a confirmed toggle lands in the set, in both directions", async () => {
    listFeatureFlags.mockResolvedValue([flag(AI, false), flag("other", true)]);
    await store().load();
    expect([...store().enabled]).toEqual(["other"]);

    // What the PATCH came back saying, not what the button showed when it was pressed.
    store().apply(flag(AI, true));
    expect(store().enabled.has(AI)).toBe(true);
    store().apply(flag(AI, false));
    // A toggle of one switch leaves the others alone.
    expect([...store().enabled]).toEqual(["other"]);
  });

  it("a second read starts at loading, not at the last account's answer", async () => {
    listFeatureFlags.mockResolvedValue([flag(AI, true)]);
    await store().load();
    // A read again within one session: the set stands until the new answer lands, so the
    // sidebar does not empty and refill, but `read` may not. Nothing stands across a
    // sign-out: the layout forgets the set when the account leaves.
    listFeatureFlags.mockReturnValue(new Promise<FeatureFlag[]>(() => {}));
    void store().load();
    expect([store().read, store().enabled.has(AI)]).toEqual(["loading", true]);
  });

  it("forgets the account that left, and takes nothing that was still out for it", async () => {
    listFeatureFlags.mockResolvedValue([flag(AI, true)]);
    await store().load();
    store().forget();
    expect([store().read, store().enabled.size]).toEqual(["loading", 0]);

    // A listing out when the account left, whether it answers or fails.
    for (const last of [Promise.resolve([flag(AI, true)]), Promise.reject(new Error("no answer"))]) {
      listFeatureFlags.mockReturnValue(last);
      const reading = store().load();
      store().forget();
      await reading;
      expect([store().read, store().enabled.size]).toEqual(["loading", 0]);
    }

    // And a toggle the server confirms only after the person who pressed it has signed out.
    store().apply(flag(AI, true));
    expect([store().read, store().enabled.size]).toEqual(["loading", 0]);

    // The next account's own listing is read as on a page load.
    listFeatureFlags.mockResolvedValue([flag("other", true)]);
    await store().load();
    expect([store().read, ...store().enabled]).toEqual(["read", "other"]);
  });

  it("folds in the last account's late toggle once the next account's own read has started", async () => {
    listFeatureFlags.mockResolvedValue([flag(AI, false), flag("other", false)]);
    await store().load();
    store().forget();
    // Confirmed while the next account's listing is out, then after it has answered. Either way
    // it lands: a switch belongs to the organization, not to the account that pressed it.
    const reading = store().load();
    store().apply(flag(AI, true));
    await reading;
    expect([store().read, ...store().enabled]).toEqual(["read", AI]);
    store().apply(flag("other", true));
    expect([...store().enabled]).toEqual([AI, "other"]);
  });

  it("a read that failed is its own state, and holds no keys", async () => {
    listFeatureFlags.mockRejectedValue(new Error("no answer"));
    await store().load();

    // Never throws — the failure is a state — and the empty set keeps every flag-gated
    // nav entry hidden, as it was before this store existed.
    expect(store().read).toBe("failed");
    expect([...store().enabled]).toEqual([]);
  });

  it("keeps only the enabled keys, and never mutates a set in place", () => {
    const read = enabledKeys([flag(AI, true), flag("other", false)]);
    expect([...withFlag(read, flag("other", true))]).toEqual([AI, "other"]);
    // The caller's set is the one the last render read: fold into a new one or React
    // sees no change.
    expect([...read]).toEqual([AI]);
  });
});

describe("the guard's decision", () => {
  const on = new Set([AI]);
  const none = new Set<string>();

  it("says loading while the read is out, so no refusal flashes", () => {
    expect(flagGate("loading", none, AI)).toBe("loading");
    // Even with an older answer still in the set: the read decides, not the leftovers.
    expect(flagGate("loading", on, AI)).toBe("loading");
  });

  it("says on or off once the flags have been read", () => {
    expect(flagGate("read", on, AI)).toBe("on");
    expect(flagGate("read", none, AI)).toBe("off");
  });

  it("says unreadable, never off, when the flags could not be read (#150)", () => {
    expect(flagGate("failed", none, AI)).toBe("unreadable");
    expect(flagGate("failed", on, AI)).toBe("unreadable");
  });
});
