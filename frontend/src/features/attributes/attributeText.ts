export function attributeText(words: Record<string, string>, key: string, fallback = key): string {
  return Object.hasOwn(words, key) ? words[key] : fallback;
}
