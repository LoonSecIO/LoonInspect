/**
 * The mark a sign-out leaves in this browser until the server has confirmed it.
 *
 * Only the server's answer removes the session cookie, so a sign-out that never got one leaves the
 * browser signed in. While the mark is here, `bootstrap()` in the auth store asks for the sign-out
 * again before it lets a page load back into the app.
 *
 * In localStorage, so every tab has it and it outlasts a closed browser, but only for the address the
 * page was opened at. The cookie belongs to the host, on every port, so the same server opened at
 * another port of it has the cookie and no mark, and lets the browser in. It names nobody. Storage
 * that refuses it costs the memory of it, never the sign-out or the app.
 */
const KEY = "looninspect.sign-out-unconfirmed";

export function markSignOut(): void {
  try {
    window.localStorage.setItem(KEY, "true");
  } catch {
    // The sign-in page still says so, until it is reloaded.
  }
}

export function clearSignOutMark(): void {
  try {
    window.localStorage.removeItem(KEY);
  } catch {
    // Nothing that could be read back either.
  }
}

export function signOutMarked(): boolean {
  try {
    return window.localStorage.getItem(KEY) !== null;
  } catch {
    return false;
  }
}
