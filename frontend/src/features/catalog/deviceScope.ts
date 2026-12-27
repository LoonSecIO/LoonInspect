export type ScopeField = "managed" | "supervised" | "contact" | "inventory" | "group" | "ea" | "attribute" | "site" | "department" | "building" | "os_version";
export type ScopeOperator = "is" | "is_not" | "contains" | "like" | "not_like" | "matches_regex" | "does_not_match_regex" | "before" | "after" | "within" | "older" | "unknown";
export type ScopeRule = { field: ScopeField; operator: ScopeOperator; value: string; key: string; unitConnectionId?: number };
export type ScopeGroup = { match: "all" | "any"; rules: ScopeNode[] };
export type ScopeNode = ScopeRule | ScopeGroup;
export type ScopeMode = "advanced_search" | "smart_group";
export type DeviceScope = ScopeGroup & { connectionId?: number | null; mode?: ScopeMode };
const scopeDefaults: Record<string, string> = { match: "all", mode: "advanced_search", operator: "is", key: "", value: "" };
// Retain a validated URL's spelling: expanding its omitted defaults can exceed the API limit.
export function scopeJson(scope: DeviceScope | string): string {
  if (typeof scope === "string") return scope;
  const json = JSON.stringify(scope);
  if (boundedText(json, 12000)) return json;
  return JSON.stringify(scope, (key, value) => value === scopeDefaults[key] ? undefined : value);
}
export const defaultScope: DeviceScope = { match: "all", rules: [] };
export const scopeFields: [ScopeField, string][] = [["managed", "Managed"], ["supervised", "Supervised"], ["group", "Group"], ["contact", "Last contact"],
  ["inventory", "Last inventory"], ["ea", "Extension attribute"], ["site", "Site"], ["department", "Department ID"],
  ["building", "Building ID"], ["os_version", "macOS version"], ["attribute", "Attribute"]];
export const comparisonLabels: Record<ScopeOperator, string> = {
  before: "before date", after: "after date", like: "like", not_like: "not like", matches_regex: "matches regex", does_not_match_regex: "does not match regex",
  is: "is", is_not: "is not", contains: "contains", within: "within days", older: "older than days", unknown: "is unknown",
};
export function operators(field: ScopeField): ScopeOperator[] {
  if (field === "contact" || field === "inventory") return ["within", "older", "before", "after", "unknown"];
  if (field === "managed" || field === "supervised") return ["is", "unknown"];
  if (field === "group") return ["is", "is_not"];
  if (field === "ea") return ["is", "is_not", "like", "not_like", "matches_regex", "does_not_match_regex", "unknown"];
  return ["is", "is_not", "contains", "unknown"];
}
export function newRule(field: ScopeField = "managed"): ScopeRule {
  return { field, operator: operators(field)[0], value: field === "managed" || field === "supervised" ? "true" : field === "contact" || field === "inventory" ? "14" : "", key: "" };
}
export function isScopeGroup(node: ScopeNode): node is ScopeGroup { return "rules" in node; }
export function isUnitField(field: unknown): field is "department" | "building" {
  return field === "department" || field === "building";
}
export function isConnectionId(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 2147483647;
}
export function scopeSize(scope: ScopeGroup): { groups: number; conditions: number } {
  return scope.rules.reduce((total, node) => {
    const child = isScopeGroup(node) ? scopeSize(node) : { groups: 0, conditions: 1 };
    return { groups: total.groups + child.groups, conditions: total.conditions + child.conditions };
  }, { groups: 1, conditions: 0 });
}
export function changeScope(scope: DeviceScope, path: number[], change: (node: ScopeNode) => ScopeNode | null): DeviceScope {
  function descend(node: ScopeNode, indices: number[]): ScopeNode | null {
    if (!indices.length) return change(node);
    if (!isScopeGroup(node)) return node;
    const [index, ...rest] = indices;
    return { ...node, rules: node.rules.flatMap((child, i) => {
      const result = i === index ? descend(child, rest) : child;
      return result ? [result] : [];
    }) };
  }
  return descend(scope, path) as DeviceScope;
}

// eslint-disable-next-line no-control-regex -- Python str.strip() includes the four ASCII information separators.
const hasText = /[^\p{White_Space}\u001c-\u001f]/u;

function boundedText(value: unknown, limit: number): value is string {
  return typeof value === "string" && value.length <= 2 * limit && !/\p{Surrogate}/u.test(value)
    && (value.length <= limit || Array.from(value).length <= limit);
}

// Python 3.12's unicodedata.decimal zeroes. Each starts ten consecutive digits;
// int() accepts these in a day count or Jamf group connection key, including mixed scripts.
const decimalZeroes = [
  0x0030, 0x0660, 0x06f0, 0x07c0, 0x0966, 0x09e6, 0x0a66, 0x0ae6, 0x0b66, 0x0be6, 0x0c66, 0x0ce6,
  0x0d66, 0x0de6, 0x0e50, 0x0ed0, 0x0f20, 0x1040, 0x1090, 0x17e0, 0x1810, 0x1946, 0x19d0, 0x1a80,
  0x1a90, 0x1b50, 0x1bb0, 0x1c40, 0x1c50, 0xa620, 0xa8d0, 0xa900, 0xa9d0, 0xa9f0, 0xaa50, 0xabf0,
  0xff10, 0x104a0, 0x10d30, 0x11066, 0x110f0, 0x11136, 0x111d0, 0x112f0, 0x11450, 0x114d0, 0x11650, 0x116c0,
  0x11730, 0x118e0, 0x11950, 0x11c50, 0x11d50, 0x11da0, 0x11f50, 0x16a60, 0x16ac0, 0x16b50, 0x1d7ce, 0x1d7d8,
  0x1d7e2, 0x1d7ec, 0x1d7f6, 0x1e140, 0x1e2f0, 0x1e4f0, 0x1e950, 0x1fbf0,
];
function positiveDigits(text: string, max: number): boolean {
  let number = 0;
  for (const char of text) {
    const point = char.codePointAt(0)!;
    const zero = decimalZeroes.find(start => start <= point && point < start + 10);
    if (zero === undefined) return false;
    number = number * 10 + (point - zero);
    if (number > max) return false;
  }
  return number > 0;
}

/** Match the bounded server vocabulary; invalid JSON never broadens into an applied empty scope. */
export function readScope(raw: string): DeviceScope | null {
  try {
    if (!boundedText(raw, 12000)) return null;
    let groups = 0, conditions = 0;
    const fail = () => { throw new Error("Invalid device scope"); };
    function node(value: unknown, depth: number, root = false): ScopeNode {
      if (!value || typeof value !== "object" || Array.isArray(value)) return fail();
      const item = value as Record<string, unknown>;
      if (root || "rules" in item) {
        const { rules = [], match = "all" } = item;
        if (++groups > 10 || depth > 4 || !Array.isArray(rules) || rules.length > 20 || (!root && !rules.length)) return fail();
        if (Object.keys(item).some(key => !["rules", "match", ...(root ? ["connectionId", "connection_id", "mode"] : [])].includes(key))) return fail();
        if (match !== "all" && match !== "any") return fail();
        return { match, rules: rules.map(child => node(child, depth + 1)) };
      }
      if (++conditions > 20 || Object.keys(item).some(key => !["field", "operator", "value", "key", "unitConnectionId", "unit_connection_id"].includes(key))) return fail();
      const { field, operator = "is", value: ruleValue = "", key = "" } = item;
      if (!scopeFields.some(([name]) => name === field) || !operators(field as ScopeField).includes(operator as ScopeOperator)) return fail();
      if (!boundedText(ruleValue, 255) || !boundedText(key, 255)) return fail();
      // The old server ignored a unit's generic key. Never turn it into a connection.
      if (isUnitField(field) && key !== "") return fail();
      const rule = { field, operator, value: ruleValue, key } as ScopeRule;
      if ("unitConnectionId" in item || "unit_connection_id" in item) {
        if ("unitConnectionId" in item && "unit_connection_id" in item) return fail();
        const id = item.unitConnectionId ?? item.unit_connection_id;
        if (!isUnitField(field) || operator === "unknown" || !isConnectionId(id)) return fail();
        rule.unitConnectionId = id;
      }
      if (field === "attribute" && !/^(field:|ea:|group:)/.test(key)) return fail();
      if (operator !== "unknown" && !(field === "attribute" ? ruleValue.length : hasText.test(ruleValue))) return fail();
      if ((field === "managed" || field === "supervised") && operator !== "unknown" && !["true", "false"].includes(ruleValue)) return fail();
      if ((field === "contact" || field === "inventory") && (operator === "within" || operator === "older")
        && !positiveDigits(ruleValue, 3650)) return fail();
      if ((operator === "before" || operator === "after") && !validDate(ruleValue)) return fail();
      if ((field === "ea" || field === "group") && !hasText.test(key)) return fail();
      if (field === "group" && !positiveDigits(key, 2147483647)) return fail();
      return rule;
    }
    const parsed = JSON.parse(raw);
    const scope = node(parsed, 1, true);
    if (!isScopeGroup(scope)) return null;
    if ("connectionId" in parsed && "connection_id" in parsed) return null;
    let connectionId: unknown = parsed.connectionId ?? parsed.connection_id;
    if (connectionId === true) connectionId = 1;
    if (typeof connectionId === "string") {
      // Pydantic integer strings allow a leading plus, digit separators and a zero fraction.
      const integer = /^\p{White_Space}*\+?(\d+(?:_\d+)*)(?:\.0+)?\p{White_Space}*$/u.exec(connectionId);
      if (!integer) return null;
      connectionId = Number(integer[1].replaceAll("_", ""));
    }
    if (connectionId != null && (typeof connectionId !== "number" || !Number.isSafeInteger(connectionId)
      || connectionId < 1 || connectionId > 2147483647)) return null;
    const mode = parsed.mode;
    if (mode !== undefined && mode !== "advanced_search" && mode !== "smart_group") return null;
    if (mode === "smart_group" && hasManagedRule(scope)) return null;
    return { ...scope, ...(mode ? { mode } : {}), ...(connectionId != null ? { connectionId } : {}) };
  } catch { return null; }
}

export function hasManagedRule(group: ScopeGroup): boolean {
  return group.rules.some(node => isScopeGroup(node) ? hasManagedRule(node) : node.field === "managed");
}
export function isDateOperator(operator: ScopeOperator): boolean { return operator === "before" || operator === "after"; }
function validDate(value: string): boolean {
  if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) || value.startsWith("0000")) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}
export function changeComparison(rule: ScopeRule, operator: ScopeOperator): ScopeRule {
  const changingDateType = isDateOperator(operator) !== isDateOperator(rule.operator);
  const next = { ...rule, operator, value: operator === "unknown" || changingDateType ? "" : rule.value || newRule(rule.field).value };
  if (operator === "unknown") delete next.unitConnectionId;
  return next;
}
