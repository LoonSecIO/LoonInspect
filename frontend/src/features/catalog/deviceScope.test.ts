import { describe, expect, it } from "vitest";
import { changeComparison, changeScope, defaultScope, newRule, readScope, scopeJson, scopeSize, type ScopeNode } from "./deviceScope";

describe("connection-qualified Jamf unit conditions", () => {
  const unit = { ...newRule("department"), value: "7" };
  const read = (rule: object) => readScope(JSON.stringify({ rules: [rule] }));
  it.each(["department", "building"] as const)("keeps a %s ID separate from the root connection and the generic key", field => {
    const rule = { ...unit, field };
    expect(read(rule)?.rules[0]).toEqual(rule);
    for (const operator of ["is", "is_not", "contains"] as const) {
      const qualified = { ...rule, operator, unitConnectionId: 2147483647 };
      const scope = { ...defaultScope, connectionId: 3, rules: [{ match: "any" as const, rules: [qualified, rule] }] };
      expect(readScope(scopeJson(scope))).toEqual(scope);
      expect(read({ ...rule, operator, unit_connection_id: 2147483647 })?.rules).toEqual([qualified]);
      const unknown = changeComparison(qualified, "unknown");
      expect(unknown).toEqual({ ...rule, operator: "unknown", value: "" });
      expect(read(unknown)?.rules).toEqual([unknown]);
    }
  });
  it("refuses ambiguous keys, invalid connections and qualifiers on unsupported comparisons", () => {
    for (const id of [null, false, true, "7", -1, 0, 3.5, 2147483648, {}, []]) {
      expect(read({ ...unit, unitConnectionId: id })).toBeNull();
    }
    for (const other of [
      { key: "7" }, { unitConnectionId: 1, unit_connection_id: 1 }, { field: "site", unitConnectionId: 1 },
      { field: "group", key: "7", unitConnectionId: 1 }, { operator: "unknown", unitConnectionId: 1 }
    ]) expect(read({ ...unit, ...other })).toBeNull();
  });
});

describe("nested device scope JSON", () => {
  it("retains a registry key and rejects missing keys and range comparisons", () => {
    const read = (key: string, operator: string) => readScope(JSON.stringify({ rules: [{ field: "attribute", key, value: "Pilot", operator }] }));
    expect(read("ea:7:19", "is_not")?.rules[0]).toMatchObject({ key: "ea:7:19", operator: "is_not" });
    expect(read("group:7:19", "is")?.rules[0]).toMatchObject({ key: "group:7:19" });
    expect(read("field:general.name", "unknown")).not.toBeNull();
    for (const value of [" ", "🦉".repeat(255)]) {
      expect(readScope(JSON.stringify({ rules: [{ field: "attribute", key: "ea:7:19", value }] }))?.rules[0]).toMatchObject({ value });
    }
    expect(read("", "is")).toBeNull();
    expect(read("ea:7:19", "before")).toBeNull();
  });

  it("round trips old flat scopes and nested AND/OR without losing connection", () => {
    const scope = { connectionId: 7, match: "all" as const, rules: [newRule(), { match: "any" as const, rules: [newRule("contact"), newRule("inventory")] }] };
    expect(readScope(JSON.stringify(scope))).toEqual(scope);
    expect(readScope(JSON.stringify({ match: "all", rules: [{ field: "managed", value: "true" }] }))).toEqual({ ...defaultScope, rules: [newRule()] });
    const next = changeScope(scope, [1, 0], () => null);
    expect(scopeSize(next)).toEqual({ groups: 2, conditions: 2 });
    expect(next.connectionId).toBe(7);
    expect(scopeSize(scope).conditions).toBe(3);
  });
  it("applies omitted defaults at the root, group and rule, and accepts a nullable connection", () => {
    for (const input of [{}, { connectionId: null }, { mode: "advanced_search" }, { match: "any" }]) {
      expect(readScope(JSON.stringify(input))).toEqual({ ...defaultScope, ...("mode" in input ? { mode: input.mode } : {}), match: input.match ?? "all" });
    }
    expect(readScope('{"connection_id":7}')).toEqual({ ...defaultScope, connectionId: 7 });
    expect(readScope('{"rules":[{"rules":[{"field":"site","operator":"unknown"}]}]}')).toEqual({
      ...defaultScope, rules: [{ match: "all", rules: [{ field: "site", operator: "unknown", value: "", key: "" }] }],
    });
  });
  it("bounds Unicode code points and reads only server-supported decimal forms", () => {
    const raw = JSON.stringify({ rules: [{ field: "site", value: "🌲".repeat(255) }] });
    const atLimit = raw + " ".repeat(12000 - Array.from(raw).length);
    expect(readScope(atLimit)).not.toBeNull();
    expect(readScope(atLimit + " ")).toBeNull();
    expect(readScope(raw.replace("🌲", "🌲🌲"))).toBeNull();
    for (const id of [" +2_147_483_647.00 ", 2147483647]) {
      expect(readScope(JSON.stringify({ connectionId: id }))?.connectionId).toBe(2147483647);
    }
    for (const id of [false, [], {}, "0x7", "1e2", "7.01", "7__1", "2147483648"]) {
      expect(readScope(JSON.stringify({ connectionId: id }))).toBeNull();
    }
    for (const days of ["٣٦٥١", "²", "-١", " ١", "١.٠"]) {
      expect(readScope(JSON.stringify({ rules: [{ ...newRule("contact"), value: days }] }))).toBeNull();
    }
  });
  it("rejects explicit nulls outside the nullable connection and missing required children", () => {
    for (const input of [
      null, { mode: null }, { match: null }, { rules: null }, { connection_id: 7, connectionId: 8 },
      { rules: [{ match: "any" }] }, { rules: [{ match: null, rules: [newRule()] }] },
      { rules: [{ value: "true" }] }, ...["field", "key", "value", "operator"].map(key => ({ rules: [{ ...newRule(), [key]: null }] })),
    ]) expect(readScope(JSON.stringify(input))).toBeNull();
  });
  it("rejects malformed imports, empty inner groups, unsupported fields and global limits", () => {
    const bad = ["{", '{"rules":[],"match":"xor"}',
      JSON.stringify({ rules: [{ match: "any", rules: [] }] }),
      JSON.stringify({ rules: [{ field: "script", value: "anything" }] }),
      JSON.stringify({ rules: [newRule("contact"), { field: "managed", value: "perhaps" }] }),
      JSON.stringify({ rules: Array.from({ length: 3 }, () => ({ rules: Array.from({ length: 8 }, () => newRule()) })) })];
    let nested: ScopeNode = newRule();
    for (let i = 0; i < 5; i++) nested = { match: "all", rules: [nested] };
    bad.push(JSON.stringify(nested));
    for (const raw of bad) expect(readScope(raw), raw).toBeNull();
  });
});

describe("Jamf-style scope comparisons", () => {
  it("validates calendar dates and text comparisons without interpreting PostgreSQL regex in JavaScript", () => {
    for (const field of ["contact", "inventory"]) {
      for (const operator of ["before", "after"]) {
        expect(readScope(JSON.stringify({ rules: [{ field, operator, value: "2024-02-29" }] }))).not.toBeNull();
        for (const value of ["2023-02-29", "2024-02-30", "2024-2-29", "0000-01-01", "14"]) {
          expect(readScope(JSON.stringify({ rules: [{ field, operator, value }] }))).toBeNull();
        }
      }
    }
    for (const operator of ["like", "not_like", "matches_regex", "does_not_match_regex"]) {
      expect(readScope(JSON.stringify({ rules: [{ field: "ea", key: "Ring", operator, value: "[[:alpha:]]+" }] }))).not.toBeNull();
    }
  });
  it("preserves smart group mode and refuses explicit Managed conditions at any depth", () => {
    const scope = { mode: "smart_group", match: "all", rules: [newRule("supervised")] };
    expect(readScope(JSON.stringify(scope))).toEqual(scope);
    expect(readScope(JSON.stringify({ ...scope, rules: [{ match: "any", rules: [newRule()] }] }))).toBeNull();
    expect(readScope(JSON.stringify({ ...scope, mode: "guess" }))).toBeNull();
  });
});
