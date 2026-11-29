// The first six colors are the current breakdown's pie palette.
const palette = ["#2563eb", "#b45309", "#047857", "#9333ea", "#be123c", "#036973",
  "#6b5c00", "#5045a1", "#9b492c", "#267346", "#a12678", "#335e83"];
export type AttributeValue = string | number | boolean;

export function valueColor(index: number) {
  return palette[index % palette.length];
}
export const coverageColors = { other: "#64748b", unparsed: "#92400e", noValue: "#737373", notReported: "#a8a29e" };
