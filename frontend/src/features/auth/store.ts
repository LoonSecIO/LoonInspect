import { create } from "zustand";
import { setUnauthorizedHandler } from "@/config/api";
import * as authApi from "@/features/auth/api";
import { passkeySignInFlow, type PasskeyCopy, type SignInOutcome } from "@/features/auth/passkeys";
import type { AuthStatus, AuthUser, MfaChallenge, PermissionName, SetupInput } from "@/features/auth/types";
import { clearSignOutMark, markSignOut, signOutMarked } from "@/features/auth/unconfirmedSignOut";
import { clearReviewDrafts } from "@/features/catalog/patchPlanDraft";

interface AuthStore {
  status: AuthStatus;
  user: AuthUser | null;
  /** Backend build version from /auth/status; null until the probe returns, and also
   *  null for an anonymous caller on a claimed instance (#130). Only the first-run
   *  setup page reads this — signed-in surfaces use BuildVersion, which asks
   *  /system/version and so is not stale after a login in the same page load. */
  version: string | null;
  /** The last sign-out was not confirmed, so this browser may still hold a live session. The
   *  sign-in page says so and offers to try again. */
  signOutUnconfirmed: boolean;
  /** A sign-out is waiting for its answer, which removes this browser's session cookie whoever
   *  it belongs to by then, so the sign-in page starts no sign-in meanwhile. */
  signingOut: boolean;
  bootstrap: () => Promise<void>;
  /** Resolves null once signed in, or with the challenge an account with a second factor
   *  answers first (#653); the store stays signed out until `loginMfa` redeems it. */
  login: (email: string, password: string) => Promise<MfaChallenge | null>;
  loginMfa: (challenge: string, code: string) => Promise<void>;
  /** One passkey sign-in (#955): signed in when the outcome says so, and otherwise left signed out. */
  signInWithPasskey: (mode: "conditional" | "modal", signal: AbortSignal, copy: PasskeyCopy) => Promise<SignInOutcome>;
  refreshUser: () => Promise<void>;
  completeSetup: (input: SetupInput) => Promise<void>;
  /** Never rejects: a sign-out the server did not confirm is `signOutUnconfirmed`. */
  logout: () => Promise<void>;
}

/** How long a sign-out waits for the server before it counts as unconfirmed. */
const SIGN_OUT_MS = 10_000;

/** Ask the server to end this browser's session. True once the session is known to be over. */
async function endSession(): Promise<boolean> {
  // Before asking, so that a reload or a closed tab while the answer is awaited is covered too.
  markSignOut();
  const signal = AbortSignal.timeout(SIGN_OUT_MS);
  try {
    await authApi.logout(signal);
  } catch {
    // No confirmation, but the session may be over all the same: it had already ended, or it was
    // ended and the answer was lost. /auth/status is what a page load goes by, so it decides.
    const over = await authApi.getAuthStatus(signal).then((status) => status.authenticated === false, () => false);
    if (!over) return false;
  }
  clearSignOutMark();
  return true;
}

/** What every sign-in on purpose ends in. Its session replaced the one in this browser's cookie,
 *  so an earlier sign-out that was never confirmed has nothing left here to end. */
function signedIn(user: AuthUser) {
  clearSignOutMark();
  return { status: "authenticated", user, signOutUnconfirmed: false } as const;
}

export const useAuthStore = create<AuthStore>((set) => ({
  status: "unknown",
  user: null,
  version: null,
  signOutUnconfirmed: false,
  signingOut: false,

  /** Resolves which of the three entry states the app is in, before any route renders.
   *  Called once on mount; /auth/status is public so it works while signed out. */
  async bootstrap() {
    if (signOutMarked()) {
      // Someone signed out here and the server never confirmed it. /auth/status alone would
      // take whoever opens the page now into that account.
      set({ signingOut: true });
      const over = await endSession();
      set({ signingOut: false, signOutUnconfirmed: !over });
      if (!over) return set({ status: "unauthenticated", user: null });
    }

    try {
      const status = await authApi.getAuthStatus();
      set({ version: status.version });

      if (status.setupRequired) {
        set({ status: "setup-required", user: null });
        return;
      }

      if (!status.authenticated) {
        set({ status: "unauthenticated", user: null });
        return;
      }

      set({ status: "authenticated", user: await authApi.getCurrentUser() });
    } catch {
      // Including a network failure: treating an unreachable backend as signed-out
      // shows the login page rather than an app shell whose every panel errors.
      set({ status: "unauthenticated", user: null });
    }
  },

  async login(email, password) {
    const answer = await authApi.login(email, password);
    if ("challenge" in answer) return answer.challenge;
    set(signedIn(answer.user));
    return null;
  },

  async loginMfa(challenge, code) {
    // Exactly what a password-only login sets: the second step ends in the same session.
    set(signedIn(await authApi.loginMfa(challenge, code)));
  },

  async signInWithPasskey(mode, signal, copy) {
    const outcome = await passkeySignInFlow(mode, signal, copy);
    // The same session a password sign-in ends in; no code step follows a passkey (#955, default 1).
    if (outcome.kind === "signed-in") set(signedIn(outcome.user));
    return outcome;
  },

  async refreshUser() {
    set({ user: await authApi.getCurrentUser() });
  },

  async completeSetup(input) {
    // Setup signs the new administrator straight in — the server issues the session
    // with the 201, so there's no reason to make them log in again immediately.
    set(signedIn(await authApi.completeSetup(input)));
  },

  async logout() {
    // Unsaved patch-plan review notes go with the account that typed them: the next person
    // in this tab neither reads them nor gets their prompts. Before the wait too, so that this page
    // keeps none if it is reloaded during it. The 401 handler below keeps them for a returning user.
    clearReviewDrafts(true);
    set({ signingOut: true });
    const over = await endSession();
    clearReviewDrafts(); // whatever was typed during the wait
    // Local state clears even if the request failed, so a user who clicked "sign
    // out" is never left looking at a signed-in UI.
    set({ status: "unauthenticated", user: null, signingOut: false, signOutUnconfirmed: !over });
  }
}));

setUnauthorizedHandler(() => {
  useAuthStore.setState({ status: "unauthenticated", user: null });
});

export const MY_ACCOUNT = "/settings/my-account";
/** While the policy holds this account (#653) the server answers only My Account's set-up, so every other page goes there. */
export function enrolmentRedirect(user: AuthUser | null, pathname: string): string | null {
  return user?.mfaEnrolmentRequired && pathname !== MY_ACCOUNT ? MY_ACCOUNT : null;
}

/** Presentational only. Hiding a control the caller can't use is a courtesy; the
 *  server rejects the request regardless of what the UI chose to render. */
export function useHasPermission(permission: PermissionName): boolean {
  return useAuthStore((state) => state.user?.permissions.includes(permission) ?? false);
}
