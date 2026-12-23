// @vitest-environment jsdom
/** The Ask page through the product's own route table: the guards in front of it, the empty page, a
 *  start and each way it is refused, the way back to a run, a change of organization, and where a
 *  person's standing orders sit on it.
 *
 *  Nothing of the page is stubbed. Requests are answered by a stand-in for `fetch`, so each test
 *  says what the page sent. Each response is from fixtures.ts, which says where each came from. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentRun } from "@/features/ask/api";
import { askEnglish, askGerman } from "@/features/ask/copy";
import { AGENT_OFF_PART_WAY, ANSWERED_COUNT, ENDED_BY_WORD, OWN_RUN_GOING, REFUSALS, RUNNING, SECOND_FACTOR_OWED_AT_SIGN_IN } from "@/features/ask/fixtures";
import { NOW, ORDERS } from "@/features/ask/orderFixtures";
import { ACCOUNT, ADMINISTRATOR, ORGANIZATION, OTHER_ORGANIZATION, READER, signIn } from "@/features/ask/testing";
import { useAuthStore } from "@/features/auth/store";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AppRoutes } from "@/routes";

// The signed-in shell reads the session, the flags and more on its own. Here it is passed through,
// so the only requests are the page's, and the route's own row and guards are the product's.
vi.mock("@/features/auth/RequireAuth", async () => ({ RequireAuth: (await import("react-router")).Outlet }));
vi.mock("@/App", async () => ({ App: (await import("react-router")).Outlet }));
// Whether the build offers standing orders. These tests say it does, except where one says it does not.
const build = vi.hoisted(() => ({ offered: true }));
vi.mock("@/features/ask/offered", () => ({
  get STANDING_ORDERS_OFFERED() {
    return build.offered;
  }
}));

interface Sent {
  method: string;
  path: string;
  headers: Record<string, string>;
  body: unknown;
}
interface Reply {
  status: number;
  body: unknown;
}
const sent: Sent[] = [];
/** What the page asked of the standing orders' routes. Apart from `sent`, which is everything else. */
const ofOrders: Sent[] = [];
/** The person's own orders, and what a keep is answered with. None is kept unless a test says so. */
let orders: Reply | Promise<Reply>;
let server: (request: Sent) => Reply | Promise<Reply>;
const toAgent = () => sent.filter((request) => request.path.startsWith("/api/agent")).map((request) => `${request.method} ${request.path}`);
const noReply = (): Promise<Reply> => Promise.reject(new TypeError("Failed to fetch"));
const never = (): Promise<Reply> => new Promise(() => {});

const KEY = `ask.lastRun:${ACCOUNT}:${ORGANIZATION}`;
const QUESTION = "Which Macs have FileVault turned off?";
const RUN = `/api/agent/runs/${RUNNING.id}`;
/** The started run as a later read shows it: a kept ended run, given the started run's id, question
 *  and time. Nothing else of it is changed. */
const later = (run: AgentRun): AgentRun => ({ ...run, id: RUNNING.id, question: RUNNING.question, askedAt: RUNNING.askedAt });

function Address() {
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <span data-testid="address">{pathname + search}</span>
      <button onClick={() => void navigate("/elsewhere")}>Leave</button>
    </>
  );
}

function open(path: string, { locale = "en", flags = ["agent", "ai_features"] as string[] | "failed" | "loading" } = {}) {
  window.localStorage.setItem("locale", locale);
  if (typeof flags === "string") useFeatureFlagStore.setState({ read: flags, enabled: new Set() });
  else useFeatureFlagStore.setState({ read: "read", enabled: new Set(flags) });
  return render(
    <MemoryRouter initialEntries={[path]}>
      <LocaleProvider>
        <AppRoutes />
        <Address />
      </LocaleProvider>
    </MemoryRouter>
  );
}

const address = () => screen.getByTestId("address").textContent;
const box = () => screen.getByRole("textbox") as HTMLTextAreaElement;
const askButton = (name = "Ask") => screen.getByRole("button", { name }) as HTMLButtonElement;
const type = (text: string) => fireEvent.change(box(), { target: { value: text } });
/** What the page's one status region for a screen reader holds. */
const said = () => document.querySelector("p.sr-only[role='status']")?.textContent;
/** Let every answered request and its rendering land, without moving the clock. */
const settle = () => act(() => vi.advanceTimersByTimeAsync(0));
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse(RUNNING.askedAt) + 1000);
  sent.length = 0;
  ofOrders.length = 0;
  orders = { status: 200, body: { orders: [] } };
  server = () => ({ status: 500, body: { detail: "The test answered nothing here." } });
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const request: Sent = {
      method: init.method ?? "GET",
      path: String(url),
      headers: { ...(init.headers as Record<string, string>) },
      body: typeof init.body === "string" ? JSON.parse(init.body) : undefined,
    };
    const aboutOrders = request.path.startsWith("/api/agent/orders");
    (aboutOrders ? ofOrders : sent).push(request);
    const { status, body } = await (!aboutOrders ? server(request) : request.path.endsWith("/findings") ? { status: 200, body: { findings: [] } } : orders);
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  document.cookie = "loon_csrf=token-1";
  signIn(READER);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  useFeatureFlagStore.setState({ read: "loading", enabled: new Set() });
});

describe("where the page sits", () => {
  it("is the page at /ask while the agent flag is on", async () => {
    open("/ask");
    await settle();
    expect(screen.getByRole("heading", { level: 1, name: "Ask" })).toBeTruthy();
    expect(box()).toBeTruthy();
  });

  it.each(["/ask", `/ask/${RUNNING.id}`])("flag off at %s: says Ask is off, with the ruled sentence, and asks the server nothing of a run", async (path) => {
    open(path, { flags: ["ai_features"] });
    await settle();
    expect(screen.getByRole("heading", { level: 1, name: "Ask is off" })).toBeTruthy();
    expect(screen.getByText(REFUSALS.agent_off.body.detail)).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    expect(sent).toEqual([]);
    // A person's own orders are asked for, and with none kept nothing is said of them.
    expect(ofOrders.map(({ method, path: asked }) => `${method} ${asked}`)).toEqual(["GET /api/agent/orders"]);
    expect(screen.queryByText(askEnglish.orders.title)).toBeNull();
  });

  it.each(["/ask", `/ask/${RUNNING.id}`])("flag off at %s: what a person keeps is under it, to read and to delete", async (path) => {
    orders = { status: 200, body: { orders: [ORDERS.ANSWERED] } };
    open(path, { flags: ["ai_features", "agent_standing_orders"] });
    await settle();
    expect(screen.getAllByRole("heading", { level: 1 }).map((one) => one.textContent)).toEqual(["Ask is off"]);
    expect(screen.getByRole("heading", { level: 2, name: askEnglish.orders.title })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 3, name: ORDERS.ANSWERED.question })).toBeTruthy();
    expect(screen.getByText(askEnglish.orders.untilOn)).toBeTruthy();
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Leave", askEnglish.orders.delete].sort((one) => (one === "Leave" ? 1 : -1)));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    expect(sent).toEqual([]);
  });

  it("flag off: links a person who may change flags to Settings › Feature Flags, and reads in German", async () => {
    signIn(ADMINISTRATOR);
    open("/ask", { flags: [] });
    expect(screen.getByRole("link", { name: en.flagGate.featureFlagsLink }).getAttribute("href")).toBe("/settings/feature-flags");
    cleanup();
    open("/ask", { flags: [], locale: "de" });
    expect(screen.getByRole("heading", { level: 1, name: "Fragen ist aus" })).toBeTruthy();
    expect(screen.getByText(askGerman.refusals.agent_off)).toBeTruthy();
    // Whoever may change flags can still see and stop every order.
    expect(screen.getByText(askGerman.orders.everyTitle)).toBeTruthy();
    await settle();
    expect(sent).toEqual([]);
  });

  it("flags that could not be read are not reported as off, and nothing is asked of a run", async () => {
    orders = { status: 200, body: { orders: [ORDERS.ANSWERED] } };
    open("/ask", { flags: "failed" });
    await settle();
    expect(screen.getByRole("heading", { level: 1, name: en.flagGate.unreadableTitle })).toBeTruthy();
    expect(screen.queryByText("Ask is off")).toBeNull();
    expect(screen.getByRole("heading", { level: 3, name: ORDERS.ANSWERED.question })).toBeTruthy();
    expect(screen.queryByText(askEnglish.orders.untilOn)).toBeNull();
    expect(sent).toEqual([]);
    cleanup();
    ofOrders.length = 0;
    open(`/ask/${RUNNING.id}`, { flags: "loading" });
    await settle();
    expect(screen.getByRole("status").textContent).toBe(en.flagGate.checking);
    expect([...sent, ...ofOrders]).toEqual([]);
  });

  it("an account without device:read is told it has no access, flag or no flag, and nothing is asked", async () => {
    signIn([]);
    for (const path of ["/ask", `/ask/${RUNNING.id}`]) {
      open(path);
      await settle();
      expect(screen.getByRole("heading", { level: 1, name: en.auth.noAccessTitle })).toBeTruthy();
      expect(screen.queryByRole("textbox")).toBeNull();
      cleanup();
    }
    expect([...sent, ...ofOrders]).toEqual([]);
  });
});

describe("the empty page", () => {
  it("shows what Ask is, a labelled question box with its count of 500, and how long an answer is kept", async () => {
    open("/ask");
    await settle();
    expect(screen.getByText(askEnglish.intro)).toBeTruthy();
    expect(screen.getByLabelText("Your question")).toBe(box());
    const described = (box().getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent);
    expect(described).toEqual(["0 of 500 characters", askEnglish.kept]);
    expect(box().value).toBe("");
    expect(box().hasAttribute("maxlength")).toBe(false);
    // Nothing is remembered in this browser, so nothing is asked of the server.
    expect(sent).toEqual([]);
    expect(said()).toBe("");
  });

  it("offers Ask only for a question of 1 to 500 characters, and counts characters as the server does", async () => {
    open("/ask");
    await settle();
    expect(askButton().disabled).toBe(true);
    type("   \n ");
    expect(askButton().disabled).toBe(true);
    type("x".repeat(500));
    expect(askButton().disabled).toBe(false);
    expect(screen.getByText("500 of 500 characters")).toBeTruthy();
    expect(box().getAttribute("aria-invalid")).toBeNull();
    type("x".repeat(501));
    expect(askButton().disabled).toBe(true);
    expect(screen.getByText("501 of 500 characters").className).toContain("text-destructive");
    expect(box().getAttribute("aria-invalid")).toBe("true");
    // The question is not cut to fit: all of it is still in the box.
    expect(box().value).toHaveLength(501);
    // One character outside the basic plane is one character, though this browser stores it as two.
    type("🙂".repeat(500));
    expect(screen.getByText("500 of 500 characters")).toBeTruthy();
    expect(askButton().disabled).toBe(false);
    fireEvent.submit(box().form as HTMLFormElement);
    await settle();
    expect(toAgent()).toEqual(["POST /api/agent/runs"]);
  });

  it("does not ask for a question that is empty or too long, however it is submitted", async () => {
    open("/ask");
    await settle();
    fireEvent.keyDown(box(), { key: "Enter" });
    fireEvent.submit(box().form as HTMLFormElement);
    type("x".repeat(501));
    fireEvent.keyDown(box(), { key: "Enter" });
    fireEvent.submit(box().form as HTMLFormElement);
    await settle();
    expect(sent).toEqual([]);
  });

  it("says a question will not start while the session's flags say AI features are off", async () => {
    open("/ask", { flags: ["agent"] });
    expect(screen.getByText(askEnglish.aiOffNotice)).toBeTruthy();
    cleanup();
    open("/ask");
    expect(screen.queryByText(askEnglish.aiOffNotice)).toBeNull();
    await settle();
  });

  it("reads in German", async () => {
    open("/ask", { locale: "de", flags: ["agent"] });
    await settle();
    expect(screen.getByRole("heading", { level: 1, name: "Fragen" })).toBeTruthy();
    expect(screen.getByText(askGerman.intro)).toBeTruthy();
    expect(screen.getByLabelText("Ihre Frage")).toBe(box());
    expect(screen.getByText("0 von 500 Zeichen")).toBeTruthy();
    expect(screen.getByText(askGerman.kept)).toBeTruthy();
    expect(screen.getByText(askGerman.aiOffNotice)).toBeTruthy();
    expect(askButton("Fragen")).toBeTruthy();
  });
});

describe("asking", () => {
  const started = () => {
    server = (request) => (request.method === "POST" ? { status: 202, body: RUNNING } : never());
  };

  it("sends one POST with the question as typed and the organization the page shows, then moves to the run", async () => {
    started();
    open("/ask");
    await settle();
    type(`  ${QUESTION}\nsecond line `);
    fireEvent.click(askButton());
    await settle();

    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ method: "POST", path: "/api/agent/runs", body: { question: `  ${QUESTION}\nsecond line ` } });
    expect(sent[0].headers).toMatchObject({ "X-Expected-Tenant-ID": ORGANIZATION, "X-CSRF-Token": "token-1" });
    expect(address()).toBe(`/ask/${RUNNING.id}`);
    expect(window.localStorage.getItem(KEY)).toBe(RUNNING.id);
    // The run is on the page from the start's own answer: no read was needed to show it.
    expect(screen.getByText(RUNNING.question)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Answering…" })).toBeTruthy();
    expect(screen.getByText("1 of 120 seconds")).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(said()).toBe("Asking. The answer can take up to 120 seconds.");
  });

  it("asks on Enter, and not on Shift+Enter or an Enter that picks a character being composed", async () => {
    started();
    open("/ask");
    await settle();
    type(QUESTION);
    fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
    fireEvent.keyDown(box(), { key: "Enter", isComposing: true });
    fireEvent.keyDown(box(), { key: "a" });
    await settle();
    expect(sent).toEqual([]);
    fireEvent.keyDown(box(), { key: "Enter" });
    await settle();
    expect(toAgent()).toEqual(["POST /api/agent/runs"]);
    expect(address()).toBe(`/ask/${RUNNING.id}`);
  });

  it("sends one request however often Ask is pressed while it is out, and keeps the button where the keyboard left it", async () => {
    server = never;
    open("/ask");
    await settle();
    type(QUESTION);
    askButton().focus();
    fireEvent.click(askButton());
    fireEvent.click(askButton());
    fireEvent.keyDown(box(), { key: "Enter" });
    fireEvent.submit(box().form as HTMLFormElement);
    await settle();
    expect(toAgent()).toEqual(["POST /api/agent/runs"]);
    // Marked as unavailable, and still in the tab order with the keyboard's place on it.
    expect(askButton().getAttribute("aria-disabled")).toBe("true");
    expect(askButton().disabled).toBe(false);
    expect(document.activeElement).toBe(askButton());
    expect(box().value).toBe(QUESTION);
  });

  it.each([
    ["the question box", () => box()],
    ["the Ask button", () => askButton()],
  ])("hands the keyboard's place from %s to Stop when the run starts", async (_name, held) => {
    started();
    open("/ask");
    await settle();
    type(QUESTION);
    held().focus();
    fireEvent.submit(box().form as HTMLFormElement);
    await settle();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Stop" }));
  });

  it("leaves the keyboard's place alone when it was not in the question's form", async () => {
    started();
    open("/ask");
    await settle();
    type(QUESTION);
    const leave = screen.getByRole("button", { name: "Leave" });
    leave.focus();
    fireEvent.submit(box().form as HTMLFormElement);
    await settle();
    expect(document.activeElement).toBe(leave);
  });

  it("reads the run every two seconds until it has ended, then shows the answer and says so once", async () => {
    let reads = 0;
    server = (request) => {
      if (request.method === "POST") return { status: 202, body: RUNNING };
      reads += 1;
      return { status: 200, body: reads < 3 ? RUNNING : later(ANSWERED_COUNT) };
    };
    open("/ask");
    await settle();
    type(QUESTION);
    box().focus();
    fireEvent.keyDown(box(), { key: "Enter" });
    await settle();
    expect(toAgent()).toEqual(["POST /api/agent/runs"]);
    await pass(1999);
    expect(toAgent()).toHaveLength(1);
    await pass(1);
    expect(toAgent()).toEqual(["POST /api/agent/runs", `GET ${RUN}`]);
    expect(sent[1].headers).toMatchObject({ "X-Expected-Tenant-ID": ORGANIZATION });
    expect(sent[1].headers["X-CSRF-Token"]).toBeUndefined();
    await pass(2000);
    expect(screen.getByRole("heading", { name: "Answering…" })).toBeTruthy();
    expect(said()).toBe("Asking. The answer can take up to 120 seconds.");
    await pass(2000);
    expect(toAgent()).toHaveLength(4);

    const outcome = screen.getByRole("heading", { name: "Answered" });
    expect(screen.queryByRole("heading", { name: "Answering…" })).toBeNull();
    expect(screen.getByText(String(ANSWERED_COUNT.answer?.facts[0].record))).toBeTruthy();
    expect(said()).toBe("Answered. 1 fact");
    // The keyboard's place was on Stop, which is gone: it is on the outcome.
    expect(document.activeElement).toBe(outcome);
    // An ended run is not read again.
    await pass(60_000);
    expect(toAgent()).toHaveLength(4);
  });

  it("stops with one POST for that run, and shows how it ended", async () => {
    server = (request) => {
      if (request.path.endsWith("/stop")) return { status: 200, body: later(ENDED_BY_WORD.stopped) };
      return request.method === "POST" ? { status: 202, body: RUNNING } : never();
    };
    open("/ask");
    await settle();
    type(QUESTION);
    fireEvent.click(askButton());
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await settle();
    expect(toAgent()).toEqual(["POST /api/agent/runs", `POST ${RUN}/stop`]);
    expect(sent[1].headers).toMatchObject({ "X-Expected-Tenant-ID": ORGANIZATION, "X-CSRF-Token": "token-1" });
    expect(sent[1].body).toBeUndefined();
    expect(screen.getByRole("heading", { name: "Stopped by the person who asked" })).toBeTruthy();
    expect(said()).toBe("Stopped by the person who asked");
    await pass(60_000);
    expect(toAgent()).toHaveLength(2);
  });

  it("says the outcome in German, in the page's own word", async () => {
    server = (request) => (request.method === "POST" ? { status: 202, body: RUNNING } : { status: 200, body: later(ANSWERED_COUNT) });
    open("/ask", { locale: "de" });
    await settle();
    type(QUESTION);
    fireEvent.click(askButton("Fragen"));
    await settle();
    expect(said()).toBe("Die Frage wird gestellt. Die Antwort kann bis zu 120 Sekunden dauern.");
    await pass(2000);
    expect(said()).toBe("Beantwortet. 1 Fakt");
  });

  it("never stops a run by leaving, and asks nothing more once the page is left", async () => {
    server = (request) => (request.method === "POST" ? { status: 202, body: RUNNING } : { status: 200, body: RUNNING });
    open("/ask");
    await settle();
    type(QUESTION);
    fireEvent.click(askButton());
    await settle();
    await pass(2000);
    expect(toAgent()).toEqual(["POST /api/agent/runs", `GET ${RUN}`]);
    fireEvent.click(screen.getByRole("button", { name: "Leave" }));
    await pass(60_000);
    expect(address()).toBe("/elsewhere");
    expect(toAgent()).toEqual(["POST /api/agent/runs", `GET ${RUN}`]);
    // And the run is still remembered, for when they come back.
    expect(window.localStorage.getItem(KEY)).toBe(RUNNING.id);
  });
});

describe("a start that is refused", () => {
  const notAccepted: Reply = { status: 422, body: { detail: [{ type: "value_error", loc: ["body", "question"], msg: "Value error, a question is needed" }] } };
  const failed: Reply = { status: 500, body: { detail: "Internal Server Error" } };
  // The reply, the page's English sentence and its German one. A null German is the server's own
  // sentence, which a German page shows as written and marks as English.
  const refusals: [string, () => Reply | Promise<Reply>, string, string | null][] = [
    ["not a session (403)", () => REFUSALS.not_a_session, askEnglish.refusals.not_a_session, askGerman.refusals.not_a_session],
    ["no read permissions (403)", () => REFUSALS.no_read_permissions, askEnglish.refusals.no_read_permissions, askGerman.refusals.no_read_permissions],
    ["held for two-step set-up (403)", () => REFUSALS.second_factor_owed, REFUSALS.second_factor_owed.body.detail, null],
    // The same account as the sign-in check refuses it, before the routes: the sentence with no word beside it.
    ["held for two-step set-up by the sign-in check (403, no word)", () => SECOND_FACTOR_OWED_AT_SIGN_IN, SECOND_FACTOR_OWED_AT_SIGN_IN.body.detail, null],
    ["the organization changed (409)", () => REFUSALS.organization_changed, askEnglish.refusals.organization_changed, askGerman.refusals.organization_changed],
    ["AI turned off (409)", () => REFUSALS.ai_off, askEnglish.refusals.ai_off, askGerman.refusals.ai_off],
    ["no saved card (409)", () => REFUSALS.no_card, askEnglish.refusals.no_card, askGerman.refusals.no_card],
    ["a card that is not local (409)", () => REFUSALS.card_not_local, askEnglish.refusals.card_not_local, askGerman.refusals.card_not_local],
    ["their own question still going (429)", () => REFUSALS.own_run, askEnglish.refusals.own_run, askGerman.refusals.own_run],
    ["someone else's question going (429)", () => REFUSALS.other_run, askEnglish.refusals.other_run, askGerman.refusals.other_run],
    ["a question that was not accepted (422)", () => notAccepted, askEnglish.refusals.not_accepted, askGerman.refusals.not_accepted],
    ["an error of the server's own (500)", () => failed, askEnglish.refusals.failed, askGerman.refusals.failed],
    ["no reply", noReply, askEnglish.refusals.no_reply, askGerman.refusals.no_reply],
  ];

  async function ask(reply: () => Reply | Promise<Reply>, locale: "en" | "de" = "en") {
    server = (request) => (request.method === "POST" ? reply() : { status: 200, body: [] });
    open("/ask", { locale });
    await settle();
    type(QUESTION);
    fireEvent.click(askButton(locale === "en" ? "Ask" : "Fragen"));
    await settle();
  }

  it.each(refusals)("%s: says why as an alert, keeps the question in the box, and stays on the empty page", async (_name, reply, english) => {
    await ask(reply);
    expect(screen.getByRole("alert").textContent).toContain(english);
    expect(box().value).toBe(QUESTION);
    expect(address()).toBe("/ask");
    expect(toAgent()).toEqual(["POST /api/agent/runs"]);
    expect(window.localStorage.getItem(KEY)).toBeNull();
    expect(said()).toBe("");
    // Asking again is one more press.
    expect(askButton().disabled).toBe(false);
    expect(askButton().getAttribute("aria-disabled")).toBeNull();
    fireEvent.click(askButton());
    await settle();
    expect(toAgent()).toEqual(["POST /api/agent/runs", "POST /api/agent/runs"]);
  });

  it.each(refusals)("%s: reads in German", async (_name, reply, english, german) => {
    await ask(reply, "de");
    const alert = screen.getByRole("alert");
    if (german !== null) {
      expect(alert.textContent).toContain(german);
      expect(alert.querySelector("[lang]")).toBeNull();
    } else {
      expect(alert.textContent).toContain(english);
      expect(screen.getByText(english).getAttribute("lang")).toBe("en");
    }
  });

  it("shows only the sentence to a person who can open no settings", async () => {
    for (const reply of [REFUSALS.ai_off, REFUSALS.no_card, REFUSALS.card_not_local, REFUSALS.other_run, REFUSALS.own_run]) {
      await ask(() => reply);
      expect(screen.queryByRole("link"), reply.body.reason).toBeNull();
      cleanup();
    }
  });

  it("links an administrator to the setting that decides it", async () => {
    signIn(ADMINISTRATOR);
    const links = () => screen.getAllByRole("link").map((link) => link.getAttribute("href"));
    await ask(() => REFUSALS.ai_off);
    expect(links()).toEqual(["/settings/feature-flags", "/settings/data-sharing"]);
    cleanup();
    for (const reply of [REFUSALS.no_card, REFUSALS.card_not_local]) {
      await ask(() => reply);
      expect(links(), reply.body.reason).toEqual(["/settings/ai"]);
      cleanup();
    }
  });

  it("links a person's own question that is still going, by the id their refusal names", async () => {
    await ask(() => OWN_RUN_GOING);
    expect(screen.getByRole("alert").textContent).toContain(askEnglish.refusals.own_run);
    expect(screen.getByRole("link", { name: "Show it" }).getAttribute("href")).toBe(`/ask/${RUNNING.id}`);
    // The id is not remembered as this browser's last question: it was not started here.
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });

  it("offers Reload the page, and nothing else, when the organization changed in another tab", async () => {
    const reload = vi.fn();
    vi.stubGlobal("location", { ...window.location, reload });
    await ask(() => REFUSALS.organization_changed);
    fireEvent.click(screen.getByRole("button", { name: "Reload the page" }));
    expect(reload).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("points an error of the server's own at Settings › Support", async () => {
    await ask(() => failed);
    expect(screen.getByRole("link", { name: askEnglish.openSupport }).getAttribute("href")).toBe("/settings/support");
  });

  it("reads the flags again when the server says the agent is off, so the page gives way to the flag's panel", async () => {
    await ask(() => REFUSALS.agent_off);
    expect(sent.map((request) => `${request.method} ${request.path}`)).toEqual(["POST /api/agent/runs", "GET /api/feature-flags"]);
    expect(screen.getByRole("heading", { level: 1, name: "Ask is off" })).toBeTruthy();
    expect(screen.getByText(REFUSALS.agent_off.body.detail)).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("shows nothing of its own when the session has ended: the product's sign-in takes over", async () => {
    await ask(() => ({ status: 401, body: { detail: "Not authenticated" } }));
    expect(screen.queryByRole("alert")).toBeNull();
    // The product's own handler has ended the session in this browser; its sign-in page, which
    // this test passes through, comes back to the same address.
    expect(useAuthStore.getState().user).toBeNull();
    expect(address()).toBe("/ask");
    expect(toAgent()).toEqual(["POST /api/agent/runs"]);
  });
});

describe("coming back", () => {
  it("opening a run's address reads that run once and shows it", async () => {
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open(`/ask/${ANSWERED_COUNT.id}`);
    expect(screen.getByText(askEnglish.reading).getAttribute("role")).toBe("status");
    await settle();
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ method: "GET", path: `/api/agent/runs/${ANSWERED_COUNT.id}` });
    expect(sent[0].headers).toMatchObject({ "X-Expected-Tenant-ID": ORGANIZATION });
    expect(screen.getByText(ANSWERED_COUNT.question)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Answered" })).toBeTruthy();
    expect(said()).toBe("Answered. 1 fact");
    await pass(60_000);
    expect(sent).toHaveLength(1);
    // Opening a run by its address does not make it this browser's last question.
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });

  // The switch went off while the run was being answered. Off, every read and stop of it is refused,
  // so the refusal is what the page meets first; the ending is read once the switch is on again.
  it("says the agent is off when the switch goes off under a run being answered, asks no more, and shows how the run ended once it is on again", async () => {
    let on = true;
    server = (request) => {
      if (request.method === "POST") return { status: 202, body: RUNNING };
      return on ? { status: 200, body: RUNNING } : REFUSALS.agent_off;
    };
    open("/ask");
    await settle();
    type(QUESTION);
    fireEvent.click(askButton());
    await settle();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
    on = false;
    await pass(2000);
    expect(screen.getByRole("alert").textContent).toContain(REFUSALS.agent_off.body.detail);
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Answering…" })).toBeNull();
    const asked = toAgent();
    expect(asked).toEqual(["POST /api/agent/runs", `GET ${RUN}`]);
    await pass(60_000);
    expect(toAgent()).toEqual(asked);
    // The run is still this browser's last question: it reads again when the switch is back on.
    expect(window.localStorage.getItem(KEY)).toBe(RUNNING.id);
    cleanup();

    server = () => ({ status: 200, body: later(AGENT_OFF_PART_WAY) });
    open(`/ask/${RUNNING.id}`);
    await settle();
    expect(screen.getByRole("heading", { name: "Stopped: the agent was turned off for this organization" })).toBeTruthy();
    expect(screen.getByText(askEnglish.refusals.agent_off)).toBeTruthy();
    expect(screen.getByText("What the agent did: 1 tool call in 1 model call")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("opening a run that is still going shows it being answered, with Stop, and goes on reading it", async () => {
    server = () => ({ status: 200, body: RUNNING });
    open(`/ask/${RUNNING.id}`);
    await settle();
    expect(screen.getByRole("heading", { name: "Answering…" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
    // Arriving by an address puts the keyboard's place nowhere in particular.
    expect(document.activeElement).toBe(document.body);
    await pass(4000);
    expect(toAgent()).toEqual([`GET ${RUN}`, `GET ${RUN}`, `GET ${RUN}`]);
  });

  it.each(["not-a-run", "123", "..%2Fdevices", `${RUNNING.id}x`])("an address that is no run id (%s) says no question is kept there, and asks nothing", async (last) => {
    open(`/ask/${last}`);
    await settle();
    expect(screen.getByRole("alert").textContent).toBe(askEnglish.refusals.not_found);
    expect(screen.getByRole("link", { name: "Ask another question" }).getAttribute("href")).toBe("/ask");
    expect(sent).toEqual([]);
  });

  it("a run the server does not give this person says the same, and is forgotten if it was remembered", async () => {
    window.localStorage.setItem(KEY, RUNNING.id);
    server = () => REFUSALS.not_found;
    open(`/ask/${RUNNING.id}`);
    await settle();
    expect(screen.getByRole("alert").textContent).toBe(askEnglish.refusals.not_found);
    expect(window.localStorage.getItem(KEY)).toBeNull();
    await pass(60_000);
    expect(sent).toHaveLength(1);
  });

  it("the empty page moves to this browser's last question while it is still going", async () => {
    window.localStorage.setItem(KEY, RUNNING.id);
    server = () => ({ status: 200, body: RUNNING });
    open("/ask");
    expect(box()).toBeTruthy();
    await settle();
    expect(address()).toBe(`/ask/${RUNNING.id}`);
    expect(screen.getByRole("heading", { name: "Answering…" })).toBeTruthy();
    // The read that found it is the run's first: the next is two seconds on.
    expect(toAgent()).toEqual([`GET ${RUN}`]);
    await pass(2000);
    expect(toAgent()).toEqual([`GET ${RUN}`, `GET ${RUN}`]);
    expect(said()).toBe("");
  });

  it("the empty page shows this browser's last question, once it has ended, as one line that links to it", async () => {
    window.localStorage.setItem(KEY, ANSWERED_COUNT.id);
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open("/ask");
    await settle();
    expect(address()).toBe("/ask");
    expect(screen.getByRole("heading", { level: 2, name: askEnglish.lastQuestion })).toBeTruthy();
    expect(screen.getByText(ANSWERED_COUNT.question)).toBeTruthy();
    expect(screen.getByText("Answered")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Show it" }).getAttribute("href")).toBe(`/ask/${ANSWERED_COUNT.id}`);
    // The line shows the question and how it ended, and nothing of the answer.
    expect(screen.queryByText(String(ANSWERED_COUNT.answer?.facts[0].record))).toBeNull();
    expect(box().value).toBe("");
    await pass(60_000);
    expect(sent).toHaveLength(1);
  });

  it("the last question reads in German, with the page's own word for how it ended", async () => {
    window.localStorage.setItem(KEY, ANSWERED_COUNT.id);
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open("/ask", { locale: "de" });
    await settle();
    expect(screen.getByRole("heading", { level: 2, name: askGerman.lastQuestion })).toBeTruthy();
    expect(screen.getByText("Beantwortet")).toBeTruthy();
    expect(screen.getByRole("link", { name: askGerman.showIt })).toBeTruthy();
  });

  it("forgets a remembered question the server no longer knows, and keeps one it could not ask about", async () => {
    window.localStorage.setItem(KEY, RUNNING.id);
    server = () => REFUSALS.not_found;
    open("/ask");
    await settle();
    expect(window.localStorage.getItem(KEY)).toBeNull();
    expect(screen.queryByText(askEnglish.lastQuestion)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    cleanup();

    window.localStorage.setItem(KEY, RUNNING.id);
    server = noReply;
    open("/ask");
    await settle();
    expect(window.localStorage.getItem(KEY)).toBe(RUNNING.id);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(box()).toBeTruthy();
  });

  it("remembers nothing that is not a run id", async () => {
    window.localStorage.setItem(KEY, "../../settings");
    open("/ask");
    await settle();
    expect(sent).toEqual([]);
  });

  it("another account, or the same person in another organization, starts with nothing remembered", async () => {
    window.localStorage.setItem(KEY, RUNNING.id);
    signIn(READER, ORGANIZATION, "account-2");
    open("/ask");
    await settle();
    cleanup();
    signIn(READER, OTHER_ORGANIZATION);
    open("/ask");
    await settle();
    expect(sent).toEqual([]);
  });

  it("Ask another question goes back to the empty page", async () => {
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open(`/ask/${ANSWERED_COUNT.id}`);
    await settle();
    fireEvent.click(screen.getByRole("link", { name: "Ask another question" }));
    await settle();
    expect(address()).toBe("/ask");
    expect(box().value).toBe("");
    expect(screen.queryByRole("heading", { name: "Answered" })).toBeNull();
  });

  it("does not say of one run what was said of another", async () => {
    // An answered run is open. "Ask another question", and a question from this browser that is still
    // going moves the page on to it.
    server = (request) => ({ status: 200, body: request.path.endsWith(RUNNING.id) ? RUNNING : ANSWERED_COUNT });
    open(`/ask/${ANSWERED_COUNT.id}`);
    await settle();
    expect(said()).toBe("Answered. 1 fact");
    window.localStorage.setItem(KEY, RUNNING.id);
    fireEvent.click(screen.getByRole("link", { name: "Ask another question" }));
    await settle();
    expect(address()).toBe(`/ask/${RUNNING.id}`);
    expect(screen.getByRole("heading", { name: "Answering…" })).toBeTruthy();
    expect(said()).toBe("");
  });

  it("says the server's label for an outcome through the same visible codes as the page shows it", async () => {
    // No kept run ends with a word the page does not know: a kept one, with its word and label replaced.
    const odd: AgentRun = { ...ENDED_BY_WORD.stopped, outcome: "something_new", outcomeLabel: "Ended\u202E oddly\u200B" };
    server = () => ({ status: 200, body: odd });
    open(`/ask/${odd.id}`);
    await settle();
    expect(said()).toBe("EndedU+202E oddlyU+200B");
    expect(document.querySelector("p.sr-only[role='status']")?.innerHTML).not.toMatch(/[\u202E\u200B]/);
  });

  it("draws the last question and how it ended with the characters that do not show as their codes", async () => {
    // No kept run holds such characters: a kept one, with its question, its word and its label replaced.
    const odd: AgentRun = { ...ENDED_BY_WORD.stopped, question: "Which Macs\u202E are new?", outcome: "something_new", outcomeLabel: "Ended\u200B oddly" };
    window.localStorage.setItem(KEY, odd.id);
    server = () => ({ status: 200, body: odd });
    open("/ask");
    await settle();
    const line = screen.getByRole("heading", { level: 2, name: askEnglish.lastQuestion }).parentElement as HTMLElement;
    expect(line.textContent).toBe(`${askEnglish.lastQuestion}Which MacsU+202E are new?EndedU+200B oddly${askEnglish.showIt}`);
    expect(line.innerHTML).not.toMatch(/[\u202E\u200B]/);
    expect(line.querySelectorAll("[data-unseen]")).toHaveLength(2);
  });

  it.each(["__proto__", "constructor"])("shows a last question that ended with the word %s, and then that run", async (word) => {
    const odd = { ...ENDED_BY_WORD.stopped, outcome: word, outcomeLabel: null };
    window.localStorage.setItem(KEY, odd.id);
    server = () => ({ status: 200, body: odd });
    open("/ask");
    await settle();
    expect(screen.getByText(word)).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: "Show it" }));
    await settle();
    expect(document.querySelector("#ask-outcome")?.textContent).toBe(word);
    // No label came with it, so what is said is the word, as the heading shows it.
    expect(said()).toBe(word);
  });

  it("does not leave what was said of the last run standing over the empty page", async () => {
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open(`/ask/${ANSWERED_COUNT.id}`);
    await settle();
    const spoken = () => document.querySelector("p[role='status'].sr-only")?.textContent;
    expect(spoken()).toBe("Answered. 1 fact");
    fireEvent.click(screen.getByRole("link", { name: "Ask another question" }));
    await settle();
    expect(spoken()).toBe("");
  });
});

describe("a change of organization in this tab", () => {
  it("starts the page again empty: the open run is not asked for as the other organization", async () => {
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open(`/ask/${ANSWERED_COUNT.id}`);
    await settle();
    expect(screen.getByRole("heading", { name: "Answered" })).toBeTruthy();

    act(() => void signIn(READER, OTHER_ORGANIZATION));
    await settle();
    expect(address()).toBe("/ask");
    expect(box().value).toBe("");
    expect(screen.queryByRole("heading", { name: "Answered" })).toBeNull();
    expect(screen.queryByText(ANSWERED_COUNT.question)).toBeNull();
    expect(said()).toBe("");
    await pass(60_000);
    // The one request was the first organization's read. Nothing carried the other's name.
    expect(sent).toHaveLength(1);
    expect(sent.filter((request) => request.headers["X-Expected-Tenant-ID"] !== ORGANIZATION)).toEqual([]);
  });

  it("stops watching a run that was going, without stopping the run", async () => {
    server = () => ({ status: 200, body: RUNNING });
    open(`/ask/${RUNNING.id}`);
    await settle();
    act(() => void signIn(READER, OTHER_ORGANIZATION));
    await pass(60_000);
    expect(address()).toBe("/ask");
    expect(toAgent()).toEqual([`GET ${RUN}`]);
  });

  it("does not carry a typed question, or a refusal, over to the other organization", async () => {
    server = () => REFUSALS.other_run;
    open("/ask");
    await settle();
    type(QUESTION);
    fireEvent.click(askButton());
    await settle();
    expect(screen.getByRole("alert")).toBeTruthy();
    act(() => void signIn(READER, OTHER_ORGANIZATION));
    await settle();
    expect(box().value).toBe("");
    expect(screen.queryByRole("alert")).toBeNull();
    // A question asked now names the organization the page now shows.
    type(QUESTION);
    fireEvent.click(askButton());
    await settle();
    expect(sent[sent.length - 1].headers).toMatchObject({ "X-Expected-Tenant-ID": OTHER_ORGANIZATION });
  });

  it("a change of account does the same", async () => {
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open(`/ask/${ANSWERED_COUNT.id}`);
    await settle();
    act(() => void signIn(READER, ORGANIZATION, "account-2"));
    await settle();
    expect(address()).toBe("/ask");
    expect(screen.queryByText(ANSWERED_COUNT.question)).toBeNull();
    expect(sent).toHaveLength(1);
  });
});

describe("German, across the page's states", () => {
  it("keeps to the product's German for the menu entry and the flag's panel", () => {
    expect(de.nav.ask).toBe("Fragen");
    expect(en.nav.ask).toBe("Ask");
    expect(de.flagGate.areas.agent).toEqual({ offTitle: "Fragen ist aus", offDescription: askGerman.refusals.agent_off });
    expect(en.flagGate.areas.agent).toEqual({ offTitle: "Ask is off", offDescription: REFUSALS.agent_off.body.detail });
  });
});

describe("standing orders on the page", () => {
  const ON = ["agent", "ai_features", "agent_standing_orders"];
  const asked = () => ofOrders.map(({ method, path }) => `${method} ${path}`);

  it("sit under the question box on the empty page, and the administrator's list under them", async () => {
    signIn(ADMINISTRATOR);
    orders = { status: 200, body: { orders: [ORDERS.ANSWERED] } };
    open("/ask", { flags: ON });
    await settle();
    const yours = screen.getByRole("heading", { level: 2, name: askEnglish.orders.title });
    expect(box().compareDocumentPosition(yours) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(yours.compareDocumentPosition(screen.getByText(askEnglish.orders.everyTitle)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // The administrator's list is folded, so it was not asked for.
    expect(asked()).toEqual(["GET /api/agent/orders", `GET /api/agent/orders/${ORDERS.ANSWERED.id}/findings`]);
  });

  it("offer to keep a question under its answer and nowhere before it, for the organization shown, and lead back to the list", async () => {
    vi.setSystemTime(Date.parse(NOW));
    const run: AgentRun = { ...ANSWERED_COUNT, id: RUNNING.id, askedAt: "2026-12-22T11:58:00Z", endedAt: "2026-12-22T11:59:00Z" };
    let ended = false;
    server = () => ({ status: 200, body: ended ? run : { ...RUNNING, askedAt: run.askedAt } });
    open(`/ask/${RUNNING.id}`, { flags: ON });
    await settle();
    expect(screen.queryByText(askEnglish.orders.keepTitle)).toBeNull();
    expect(ofOrders).toEqual([]);
    ended = true;
    await pass(2000);
    const offer = screen.getByRole("heading", { name: askEnglish.orders.keepTitle });
    // After the facts, before how it was answered.
    expect(screen.getByRole("heading", { name: askEnglish.facts }).compareDocumentPosition(offer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(offer.compareDocumentPosition(document.querySelector("summary") as Element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    orders = { status: 201, body: { ...ORDERS.FRESH, fromRunId: run.id, question: run.question } };
    fireEvent.click(screen.getByRole("button", { name: askEnglish.orders.keep }));
    await settle();
    expect(ofOrders.at(-1)).toMatchObject({ method: "POST", body: { runId: run.id } });
    expect(ofOrders.at(-1)?.headers["X-Expected-Tenant-ID"]).toBe(ORGANIZATION);
    orders = { status: 200, body: { orders: [ORDERS.FRESH] } };
    fireEvent.click(screen.getByRole("link", { name: askEnglish.orders.seeYours }));
    await settle();
    expect(address()).toBe("/ask");
    expect(document.activeElement?.textContent).toBe(askEnglish.orders.title);
    expect(screen.getByRole("heading", { level: 3, name: ORDERS.FRESH.question })).toBeTruthy();
  });

  it.each([ON, []])("start again empty when the account or the organization changes, with the switches %j", async (...flags) => {
    orders = { status: 200, body: { orders: [ORDERS.ANSWERED] } };
    open("/ask", { flags });
    await settle();
    expect(screen.getByText(ORDERS.ANSWERED.question)).toBeTruthy();
    let answer: (reply: Reply) => void = () => {};
    orders = new Promise<Reply>((resolve) => (answer = resolve));
    act(() => void signIn(READER, OTHER_ORGANIZATION));
    await settle();
    expect(screen.queryByText(ORDERS.ANSWERED.question)).toBeNull();
    expect(ofOrders.at(-1)).toMatchObject({ method: "GET", path: "/api/agent/orders" });
    expect(ofOrders.at(-1)?.headers["X-Expected-Tenant-ID"]).toBe(OTHER_ORGANIZATION);
    const before = ofOrders.length;
    act(() => void signIn(READER, OTHER_ORGANIZATION, "account-2"));
    await settle();
    expect(ofOrders).toHaveLength(before + 1);
    answer({ status: 200, body: { orders: [] } });
    await settle();
    expect(screen.queryByText(ORDERS.ANSWERED.question)).toBeNull();
  });
});

describe("a build that does not offer standing orders", () => {
  beforeEach(() => {
    build.offered = false;
    signIn(ADMINISTRATOR);
    orders = { status: 200, body: { orders: [ORDERS.ANSWERED] } };
  });
  afterEach(() => {
    build.offered = true;
  });
  /** No heading, button or sentence of theirs, and no request for one, whatever the server keeps. */
  function nothingOfThem(): void {
    for (const words of [askEnglish.orders.title, askEnglish.orders.everyTitle, askEnglish.orders.keepTitle, ORDERS.ANSWERED.question])
      expect(screen.queryByText(words)).toBeNull();
    expect(ofOrders).toEqual([]);
  }

  // A development build may have left the switch on, so it is tried on and off.
  it.each([[["agent", "ai_features"]], [["agent", "ai_features", "agent_standing_orders"]]])("shows none on the empty page, with the switches %j", async (flags) => {
    open("/ask", { flags });
    await settle();
    expect(box()).toBeTruthy();
    nothingOfThem();
  });

  it("shows none while Ask is off", async () => {
    open("/ask", { flags: ["ai_features", "agent_standing_orders"] });
    await settle();
    expect(screen.getByText(en.flagGate.areas.agent.offTitle)).toBeTruthy();
    nothingOfThem();
  });

  it("offers no keep under an answer", async () => {
    server = () => ({ status: 200, body: ANSWERED_COUNT });
    open(`/ask/${ANSWERED_COUNT.id}`, { flags: ["agent", "ai_features", "agent_standing_orders"] });
    await settle();
    expect(screen.getByText(ANSWERED_COUNT.question)).toBeTruthy();
    nothingOfThem();
  });
});
