import { useState, type ReactNode } from "react";
import { KeptStore } from "./useKeptState";

/** One app's store for what the planning views keep while the walk reloads (useKeptState.ts). Key it
 *  by the app, so a new app starts with nothing kept. */
export function KeptState({ children }: { children: ReactNode }) {
  const [values] = useState(() => new Map<string, unknown>());
  return <KeptStore.Provider value={values}>{children}</KeptStore.Provider>;
}
