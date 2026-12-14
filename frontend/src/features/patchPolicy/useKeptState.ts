import { createContext, useCallback, useContext, useState } from "react";

/**
 * What the views under one app's walk keep while that walk reloads. The page draws no walk while
 * the next one loads (a walk is never drawn under another choice: #15, #479), so a new date rule,
 * window or CVE page unmounts every view inside it; state held by those views alone would start
 * over each time: the planning panel shut, the installed app the reader chose forgotten, the chart
 * back on its last 90 days. The page holds one store per app above the walk (`KeptState`); a view
 * keeps each value there under its own name and reads it back when it is drawn again.
 */
export const KeptStore = createContext<Map<string, unknown> | null>(null);

/** `useState`, kept in the nearest store under `name` across a remount. Outside a store (a view
 *  drawn on its own, as in its tests) it is component state and nothing more. */
export function useKeptState<T>(name: string, initial: T): [T, (next: T) => void] {
  const store = useContext(KeptStore);
  const [value, setValue] = useState<T>(() => (store?.has(name) ? (store.get(name) as T) : initial));
  const keep = useCallback((next: T) => {
    store?.set(name, next);
    setValue(next);
  }, [store, name]);
  return [value, keep];
}
