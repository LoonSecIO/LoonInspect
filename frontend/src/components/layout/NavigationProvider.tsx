import { useEffect, useMemo, type PropsWithChildren } from "react";
import { visibleNavigation } from "@/components/layout/navigation";
import { NavigationContext } from "@/components/layout/useNavigation";
import { useAuthStore } from "@/features/auth/store";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { PERMISSIONS } from "@/features/auth/types";
import { useIntelligenceStore } from "@/features/system/intelligenceStore";
import { useCorpusStore } from "@/features/vulnerabilities/corpusStore";

/**
 * The tree this account may see, resolved once for every surface that draws it — the
 * sidebar at `md` and above, the drawer below it (#141). Resolving it here rather than in
 * each surface is what keeps the two from disagreeing, and keeps the flags read to one
 * request: the flags endpoint needs a session but no permission, and a failure simply
 * hides the flag-gated entries.
 *
 * The flags themselves live in `flagStore` (#402), not here. This is still where they are
 * read — once, when the signed-in layout mounts — but the answer is shared, so the toggle
 * on Settings › Feature Flags reaches this tree without a reload, in both directions.
 *
 * The third input is the data (#529), read the same way into `corpusStore`: one request,
 * shared, and a failure that simply hides the entries that need it.
 *
 * What was read for one account is forgotten when that account leaves, whichever way it does:
 * this layout unmounts on a sign-out and on a 401, and the id changes where another account
 * answers in its place. The stores outlive all three, and the next account may make none of
 * these reads (held) or not all of them (no `system:read`), so nothing of its own would
 * replace the last account's answers. A hold that starts for the account already signed in
 * forgets them too, and they are read again when it ends.
 */
export function NavigationProvider({ children }: PropsWithChildren) {
  const account = useAuthStore((state) => state.user?.id);
  const permissions = useAuthStore((state) => state.user?.permissions);

  const enabledFlags = useFeatureFlagStore((state) => state.enabled);
  const load = useFeatureFlagStore((state) => state.load);
  const forget = useFeatureFlagStore((state) => state.forget);
  const corpus = useCorpusStore((state) => state.answering);
  const loadCorpus = useCorpusStore((state) => state.load);
  const forgetCorpus = useCorpusStore((state) => state.forget);
  const intelligence = useIntelligenceStore((state) => state.answering);
  const loadIntelligence = useIntelligenceStore((state) => state.load);
  const forgetIntelligence = useIntelligenceStore((state) => state.forget);
  // An account the policy holds is refused every read until it enrols (#653); they wait for that.
  const held = useAuthStore((state) => state.user?.mfaEnrolmentRequired ?? false);
  // Only an account that may read the answer asks the question (#622).
  const readsSystem = !held && (permissions?.includes(PERMISSIONS.SYSTEM_READ) ?? false);
  useEffect(() => {
    if (held) return;
    void load();
    void loadCorpus();
    return () => {
      forget();
      forgetCorpus();
    };
  }, [account, held, load, loadCorpus, forget, forgetCorpus]);
  useEffect(() => {
    if (!readsSystem) return;
    void loadIntelligence();
    return forgetIntelligence;
  }, [account, readsSystem, loadIntelligence, forgetIntelligence]);

  const answering = useMemo(() => new Set([...corpus, ...intelligence]), [corpus, intelligence]);
  const items = useMemo(
    () => visibleNavigation(permissions, enabledFlags, answering),
    [permissions, enabledFlags, answering]
  );

  return <NavigationContext.Provider value={items}>{children}</NavigationContext.Provider>;
}
