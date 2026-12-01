import type { ReplayEntry } from "@/features/patchPolicy/replayIndex";

/** What the picker reads off a row of Jamf's patch catalog: the title and its bundle ID, and nothing
 *  about the fleet. The device counts that list also carries are never read here. */
export interface CatalogTitle {
  name: string;
  bundleId: string | null;
}

export interface PickerApp {
  key: string;
  name: string;
  /** The replay to open, or `null`: an app with no reference replay yet, which is listed and cannot
   *  be picked. Never a replay of zeros. */
  replayId: string | null;
  catalogNames: string[];
}

/**
 * The picker's rows: the apps with a replay first, then every other app in Jamf's patch catalog by
 * name. Jamf lists some apps as several titles (Wireshark, Wireshark 4.4, Wireshark 4.6), so titles
 * sharing a bundle ID are one row under the shortest name, and a title that is a replay's app is that
 * replay's row and not a second one. With no catalog to read, the replays are still listed.
 */
export function pickerApps(titles: readonly CatalogTitle[], index: readonly Pick<ReplayEntry, "id" | "name" | "bundleIds">[]): PickerApp[] {
  const namesByBundle = new Map<string, Set<string>>();
  for (const title of titles) {
    const key = title.bundleId?.trim().toLowerCase() || `title:${title.name}`;
    const names = namesByBundle.get(key) ?? new Set<string>();
    names.add(title.name);
    namesByBundle.set(key, names);
  }
  const covered = new Set<string>();
  const known = index.map(entry => {
    const catalogNames = new Set<string>();
    for (const id of entry.bundleIds) {
      const key = id.toLowerCase();
      covered.add(key);
      for (const name of namesByBundle.get(key) ?? []) catalogNames.add(name);
    }
    return { key: entry.id, name: entry.name, replayId: entry.id, catalogNames: [...catalogNames] };
  });
  const others: PickerApp[] = [];
  for (const [key, names] of namesByBundle) {
    if (covered.has(key)) continue;
    const catalogNames = [...names].sort((a, b) => a.length - b.length);
    others.push({ key, name: catalogNames[0], catalogNames, replayId: null });
  }
  return [...known, ...others.sort((a, b) => a.name.localeCompare(b.name))];
}
