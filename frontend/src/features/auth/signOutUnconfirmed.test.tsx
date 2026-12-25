// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { markSignOut } from "@/features/auth/unconfirmedSignOut";
import { en } from "@/i18n/en";
import { AppProviders } from "@/providers/AppProviders";
import { AppRoutes } from "@/routes";

/**
 * A sign-out the server never confirmed: the sign-in page says so, and no page load goes back into
 * the app until the server has confirmed it or somebody signed in on purpose. The real routes,
 * sign-in page, layout, store and API client over a stand-in `fetch`, which keeps the session
 * cookie as a browser does: only an answer of the server's changes it.
 */
vi.mock("@/features/overview/OverviewPage", () => ({ OverviewPage: () => <p>overview</p> }));

/** Whose live session the browser's cookie names, whether anyone has an account here yet, whether
 *  /auth/status is left unanswered, what answers a sign-out in the server's place, and every request
 *  to /auth/ since the last page load. */
let cookie: string | null;
let claimed: boolean;
let statusStalls: boolean;
let signOutAnswer: (signal?: AbortSignal | null) => Response | Promise<Response>;
let asked: string[];

const organization = { id: "org", slug: "org", name: "Synthetic" };
const answer = (status: number, body: unknown = null) => new Response(body === null ? null : JSON.stringify(body), { status });
const unreachable = () => { throw new TypeError("Failed to fetch"); };
const never = (signal?: AbortSignal | null) =>
  new Promise<Response>((_, reject) => signal?.addEventListener("abort", () => reject(signal.reason)));
const confirmed = () => { cookie = null; return answer(204); };
const account = () => answer(200, {
  id: cookie, email: `${cookie}@example.com`, displayName: cookie, roles: [], permissions: [], isBreakGlass: false,
  tenant: organization, tenants: [{ ...organization, roles: [], current: true }], mfaEnrolmentRequired: false
});
async function server(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const path = String(input).replace(/^\/api/, "");
  if (path.startsWith("/auth/")) asked.push(path);
  if (path === "/auth/logout") return signOutAnswer(init?.signal);
  if (path === "/auth/status" && statusStalls) return never(init?.signal);
  if (path === "/auth/status") return answer(200, { setupRequired: !claimed, authenticated: cookie !== null, version: null });
  if (path === "/auth/me") return account();
  if (path === "/auth/login/passkey/options") return answer(200, { publicKey: {} });
  if (path === "/auth/login") {
    const { email, password } = JSON.parse(String(init?.body));
    if (password !== "synthetic") return answer(401, { detail: "Invalid email or password" });
    if (email.startsWith("two-step")) return answer(202, { challenge: "synthetic", methods: ["totp"] });
  }
  if (["/auth/login", "/auth/login/mfa", "/auth/login/passkey", "/auth/setup"].includes(path)) {
    cookie = "next";
    return account();
  }
  return answer(200, path === "/feature-flags" ? [] : {});
}

const button = (name: string) => screen.queryByRole<HTMLButtonElement>("button", { name });
const notice = () => screen.queryByText(en.auth.signOutUnconfirmed);
const store = () => useAuthStore.getState();

/** A page load in a new tab: nothing is left but the cookie and what the browser keeps for every tab. */
function loadThePage(at = "/") {
  cleanup();
  sessionStorage.clear();
  asked = [];
  useAuthStore.setState(useAuthStore.getInitialState());
  render(<MemoryRouter initialEntries={[at]}><AppProviders><AppRoutes /></AppProviders></MemoryRouter>);
}
/** The signed-in administrator presses Sign out, and this is what comes of the request. */
async function signOut(comesOfIt: typeof signOutAnswer) {
  loadThePage();
  await screen.findByText("overview");
  signOutAnswer = comesOfIt;
  fireEvent.click(await screen.findByRole("button", { name: en.auth.signOut }));
}
async function unconfirmedSignOut() {
  await signOut(unreachable);
  await screen.findByText(en.auth.signOutUnconfirmed);
}
async function signIn(id: string, password = "synthetic") {
  fireEvent.change(await screen.findByLabelText(en.auth.email), { target: { value: `${id}@example.com` } });
  fireEvent.change(screen.getByLabelText(en.auth.password), { target: { value: password } });
  fireEvent.click(await screen.findByRole("button", { name: en.auth.signIn }));
}
/** A browser with passkeys and the conditional form. */
function passkeys(get: (request: CredentialRequestOptions) => Promise<unknown>) {
  const json = (options: unknown) => options;
  vi.stubGlobal("PublicKeyCredential", class {
    static parseRequestOptionsFromJSON = json;
    static parseCreationOptionsFromJSON = json;
    static isConditionalMediationAvailable = async () => true;
    toJSON() { return {}; }
  });
  Object.defineProperty(window, "isSecureContext", { configurable: true, value: true });
  Object.defineProperty(navigator, "credentials", { configurable: true, value: { get, create: vi.fn() } });
}

beforeEach(() => {
  cookie = "admin";
  claimed = true;
  statusStalls = false;
  signOutAnswer = confirmed;
  localStorage.setItem("theme", "light");
  vi.stubGlobal("fetch", vi.fn(server));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  Reflect.deleteProperty(navigator, "credentials");
  useAuthStore.setState(useAuthStore.getInitialState());
});

describe("a sign-out the server did not confirm", () => {
  it.each<[string, () => Response]>([
    ["never reached it", unreachable],
    ["was answered with a 500", () => answer(500, { detail: "Internal Server Error" })],
    // LoonInspect answers no sign-out with a 401: this is a gateway in front, and the session behind it lives on.
    ["was refused with a 401 while the session is live", () => answer(401)],
    ["was answered 200 by a page that is not LoonInspect's", () => new Response("<h1>Welcome to this network</h1>")]
  ])("%s: the sign-in page says so, and no page load signs the same person back in", async (_, instead) => {
    await signOut(instead);
    expect((await screen.findByText(en.auth.signOutUnconfirmed)).closest("[role=alert]")).not.toBeNull();
    for (const at of ["/", "/login"]) {
      loadThePage(at);
      await screen.findByText(en.auth.signOutUnconfirmed);
      expect([store().status, store().user, asked.includes("/auth/me"), cookie]).toEqual(["unauthenticated", null, false, "admin"]);
    }
  });

  it("is asked for again by the next page load, before anything else, and is over once confirmed", async () => {
    await unconfirmedSignOut();
    signOutAnswer = confirmed;
    for (const requests of [["/auth/logout", "/auth/status"], ["/auth/status"]]) {
      loadThePage();
      await waitFor(() => expect(store().status).toBe("unauthenticated"));
      expect([asked, notice(), cookie]).toEqual([requests, null, null]);
    }
  });

  it("can be tried again from the page, which says so for as long as that fails", async () => {
    await unconfirmedSignOut();
    fireEvent.click(button(en.auth.signOutAgain)!);
    await waitFor(() => expect(button(en.auth.signOutAgain)?.disabled).toBe(false));
    let answerNow!: () => void;
    signOutAnswer = () => new Promise((resolve) => { answerNow = () => resolve(confirmed()); });
    fireEvent.click(button(en.auth.signOutAgain)!);
    // While it waits the words stay, and neither they nor the form offer another request.
    const waiting = screen.getAllByRole<HTMLButtonElement>("button", { name: en.auth.signingOut });
    expect([notice() !== null, waiting.map((one) => one.disabled)]).toEqual([true, [true, true]]);
    answerNow();
    await waitFor(() => expect(notice()).toBeNull());
    expect([cookie, store().status, button(en.auth.signIn)?.disabled]).toEqual([null, "unauthenticated", false]);
  });

  it.each(["password", "passkey"])("cannot be tried again while a %s sign-in is under way: its answer would end the session that makes", async (how) => {
    if (how === "passkey") passkeys(() => never());
    await unconfirmedSignOut();
    if (how === "passkey") fireEvent.click(await screen.findByRole("button", { name: en.auth.passkeys.signIn }));
    else {
      vi.mocked(fetch).mockImplementationOnce(() => never());
      await signIn("next");
    }
    await waitFor(() => expect(button(en.auth.signOutAgain)?.disabled).toBe(true));
  });

  it("is not over because another request was refused with a 401", async () => {
    await unconfirmedSignOut();
    vi.mocked(fetch).mockResolvedValueOnce(answer(401));
    await act(() => expect(apiRequest("/devices")).rejects.toThrow());
    expect(notice()).not.toBeNull();
    loadThePage();
    await screen.findByText(en.auth.signOutUnconfirmed);
  });

  it("is remembered before the answer: a page reloaded while it is awaited asks again", async () => {
    await signOut(() => new Promise(() => undefined));
    signOutAnswer = confirmed;
    loadThePage();
    await waitFor(() => expect(store().status).toBe("unauthenticated"));
    expect([asked[0], cookie]).toEqual(["/auth/logout", null]);
  });

  it.each<[string, typeof signOutAnswer]>([
    ["the sign-out itself", never],
    ["the question whether it is over, after a sign-out that failed at once", () => { statusStalls = true; return unreachable(); }]
  ])("is waited for ten seconds and no longer, with the button held and saying so: %s", async (_, comesOfIt) => {
    const limit = new AbortController();
    const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValue(limit.signal);
    await signOut(comesOfIt);
    await waitFor(() => expect(button(en.auth.signingOut)).toMatchObject({ disabled: true, title: en.auth.signingOut }));
    expect(timeout.mock.calls).toEqual([[10_000]]); // one limit for both
    limit.abort();
    await screen.findByText(en.auth.signOutUnconfirmed);
  });

  it.each<[string, () => Response]>([
    ["had already ended, which a 401 may mean", () => answer(401)],
    ["had already ended, and the sign-out failed", () => answer(500)],
    ["was ended, and the answer was lost", unreachable]
  ])("needs no word when the session %s", async (_, instead) => {
    await signOut(() => { cookie = null; return instead(); });
    await screen.findByLabelText(en.auth.password);
    expect([notice(), store().signOutUnconfirmed]).toEqual([null, false]);
    loadThePage();
    await waitFor(() => expect(store().status).toBe("unauthenticated"));
    expect(asked).toEqual(["/auth/status"]);
  });
});

describe("a sign-in on purpose ends the matter, whoever it is", () => {
  /** The next page load is that person's, and asks for no sign-out. */
  async function staysSignedIn() {
    await screen.findByText("overview");
    expect(store().signOutUnconfirmed).toBe(false);
    loadThePage();
    await screen.findByText("overview");
    expect([asked, store().user?.id]).toEqual([["/auth/status", "/auth/me"], "next"]);
  }

  it("with a password, and not before it is accepted", async () => {
    await unconfirmedSignOut();
    await signIn("next", "wrong");
    await screen.findByText(en.auth.invalidCredentials);
    loadThePage();
    await screen.findByText(en.auth.signOutUnconfirmed);
    await signIn("next");
    await staysSignedIn();
  });

  it("with a second step, and not at the password before it", async () => {
    await unconfirmedSignOut();
    await signIn("two-step");
    await screen.findByLabelText(en.auth.codeLabel);
    expect(notice()).toBeNull(); // it waits behind the second step
    loadThePage();
    await screen.findByText(en.auth.signOutUnconfirmed);
    await signIn("two-step");
    fireEvent.change(await screen.findByLabelText(en.auth.codeLabel), { target: { value: "123456" } });
    fireEvent.click(button(en.auth.signIn)!);
    await staysSignedIn();
  });

  it("with a passkey, and not while none is accepted", async () => {
    await unconfirmedSignOut();
    passkeys(() => Promise.reject(new DOMException("Synthetic", "NotAllowedError")));
    loadThePage();
    fireEvent.click(await screen.findByRole("button", { name: en.auth.passkeys.signIn }));
    await screen.findByText(en.auth.passkeys.cancelledSignIn);
    loadThePage();
    await screen.findByText(en.auth.signOutUnconfirmed);
    passkeys(async () => ({ toJSON: () => ({}) }));
    loadThePage();
    await staysSignedIn();
  });

  it("with first-run setup, which a sign-out from before does not stand in the way of", async () => {
    await unconfirmedSignOut();
    // The server was set up afresh meanwhile: nobody has an account to be signed in to, whatever its sign-out answers.
    [claimed, cookie] = [false, null];
    loadThePage();
    await screen.findByLabelText(en.auth.claimToken);
    markSignOut(); // another tab's, since
    claimed = true;
    await act(() => store().completeSetup({ claimToken: "synthetic", email: "next@example.com", displayName: "next", password: "synthetic-pass", shareCommunityData: false }));
    await staysSignedIn();
  });
});

it("starts no sign-in while a sign-out is waiting: its answer would end the session that sign-in made", async () => {
  await unconfirmedSignOut();
  const get = vi.fn(() => new Promise(() => undefined));
  passkeys(get);
  let answerNow!: () => void;
  signOutAnswer = () => new Promise((resolve) => { answerNow = () => resolve(confirmed()); });
  loadThePage("/login");
  const passkey = await screen.findByRole<HTMLButtonElement>("button", { name: en.auth.passkeys.signIn });
  expect([button(en.auth.signingOut)?.disabled, passkey.disabled, get.mock.calls.length]).toEqual([true, true, 0]);
  answerNow();
  await waitFor(() => expect([button(en.auth.signIn)?.disabled, passkey.disabled, get.mock.calls.length]).toEqual([false, false, 1]));
});

it("browser storage that refuses the mark keeps nobody out, and the sign-out and its notice still work", async () => {
  // Only the mark's: the page's other settings are read and written without a guard.
  for (const method of ["getItem", "setItem", "removeItem"] as const) {
    const real = Storage.prototype[method] as (key: string, value?: string) => string | null;
    vi.spyOn(Storage.prototype, method).mockImplementation(function (this: Storage, key: string, value?: string) {
      if (key.startsWith("looninspect.sign-out")) throw new DOMException("refused", "SecurityError");
      return real.call(this, key, value);
    } as () => string);
  }
  await unconfirmedSignOut();
  signOutAnswer = confirmed;
  fireEvent.click(button(en.auth.signOutAgain)!);
  await waitFor(() => expect([notice(), cookie]).toEqual([null, null]));
});
