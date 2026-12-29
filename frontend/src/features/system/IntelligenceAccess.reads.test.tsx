// @vitest-environment jsdom
/** When the paid-access panel reads, what it shows when a read or an operation fails, and what it says
 *  once the page it sits on has sent an exchange (#1396). The server is one stubbed request function. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider, useLocale } from "@/i18n/LocaleContext";
import { IntelligenceAccess } from "./IntelligenceAccess";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/config/api", async original => ({ ...await original<object>(), apiRequest: request }));

const status = (over: Record<string, unknown> = {}) => ({ enabled: true, credentialPresent: true, state: "paid", updatesUntil: null,
  lastAttemptAt: null, lastRefreshAt: null, sourceAsOf: null, selectedCorpus: "release-1", error: null, ...over });
const keyOf = (path: string, options?: { method?: string }) => `${options?.method ?? "GET"} ${path}`;
const asked = (key: string) => request.mock.calls.filter(call => keyOf(call[0], call[1]) === key).length;
/** What the stubbed server does for a method and path: an answer, or a refusal to throw. Anything else waits. */
let answers: Record<string, () => unknown>;
let waiting: Array<{ key: string; answer: (value: unknown) => void }>;
const release = (key: string, value: unknown) => act(async () => {
  const due = waiting.filter(each => each.key === key);
  waiting = waiting.filter(each => each.key !== key);
  expect(due.length).toBeGreaterThan(0);
  for (const each of due) each.answer(value);
  await Promise.resolve();
});

function Language() {
  const { setLocale } = useLocale();
  return <><button onClick={() => setLocale("de")}>to German</button><button onClick={() => setLocale("en")}>to English</button></>;
}
const panel = (sends?: number) => <LocaleProvider><Language /><IntelligenceAccess canWrite sends={sends} /></LocaleProvider>;
const row = (label: string) => screen.getByText(label, { selector: "dt" }).nextElementSibling?.textContent;
const press = async (name: string) => { fireEvent.click(screen.getByRole("button", { name })); await act(async () => { await Promise.resolve(); }); };

beforeEach(() => {
  waiting = [];
  answers = { "GET /system/intelligence": () => status() };
  request.mockReset();
  request.mockImplementation((path: string, options?: { method?: string }) => {
    const key = keyOf(path, options);
    if (!(key in answers)) return new Promise(resolve => { waiting.push({ key, answer: resolve }); });
    try { return Promise.resolve(answers[key]()); } catch (refusal) { return Promise.reject(refusal); }
  });
});
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

describe("the paid panel's one read", () => {
  it("is made when the panel is drawn and not again when the language changes, so no late answer can replace an operation's", async () => {
    render(panel());
    await screen.findByText("release-1");
    await press("to German");
    expect(screen.getByRole("heading", { name: de.intelligence.paidTitle })).toBeTruthy();
    expect(asked("GET /system/intelligence")).toBe(1);
    // An operation in the new language. Its answer is the status shown, and nothing was asked beside it.
    answers["POST /system/intelligence/disconnect"] = () => status({ state: "disconnected", credentialPresent: false });
    await press(de.intelligence.disconnect);
    expect(row(de.intelligence.state)).toBe(de.intelligence.states.disconnected);
    expect(row(de.intelligence.credential)).toBe(de.intelligence.none);
    await press("to English");
    expect(row(en.intelligence.state)).toBe(en.intelligence.states.disconnected);
    expect(asked("GET /system/intelligence")).toBe(1);
  });

  it("says so when it fails, in the language the page is in, and is not tried again when the language changes", async () => {
    answers["GET /system/intelligence"] = () => { throw new Error("unreachable"); };
    render(panel());
    expect((await screen.findByRole("alert")).textContent).toBe(en.intelligence.loadFailed);
    await press("to German");
    expect(screen.getByRole("alert").textContent).toBe(de.intelligence.loadFailed);
    expect(screen.queryByText(en.intelligence.loadFailed)).toBeNull();
    expect(asked("GET /system/intelligence")).toBe(1);
    // No panel was drawn over the failure: there is no status to show and nothing to operate.
    expect(screen.queryByRole("heading", { name: de.intelligence.paidTitle })).toBeNull();
  });
});

describe("an operation that fails", () => {
  it("explains an invalid license in the selected language without sending the file", async () => {
    render(panel());
    const field = await screen.findByLabelText(en.intelligence.activation);
    fireEvent.change(field, { target: { value: '{"activation_secret": "invalid"}' } });
    await press(en.intelligence.activate);
    expect(screen.getByRole("alert").textContent).toBe(en.intelligence.invalidFile);
    await press("to German");
    expect(screen.getByRole("alert").textContent).toBe(de.intelligence.invalidFile);
    expect(asked("POST /system/intelligence/activate")).toBe(0);
  });

  it("leaves the status as it was, and is worded in the language the page is in when the server sent no sentence", async () => {
    answers["POST /system/intelligence/refresh"] = () => { throw new Error("no answer"); };
    render(panel());
    await screen.findByText("release-1");
    await press(en.intelligence.refreshNow);
    expect(screen.getByRole("alert").textContent).toBe(en.intelligence.failed);
    expect(row(en.intelligence.selected)).toBe("release-1");
    await press("to German");
    expect(screen.getByRole("alert").textContent).toBe(de.intelligence.failed);
    expect(asked("GET /system/intelligence")).toBe(1);
  });

  it("shows the server's own sentence when it sent one, and the next operation clears it", async () => {
    answers["POST /system/intelligence/refresh"] = () => { throw new ApiError(409, "The publisher refused this credential."); };
    render(panel());
    await screen.findByText("release-1");
    await press(en.intelligence.refreshNow);
    expect(screen.getByRole("alert").textContent).toBe("The publisher refused this credential.");
    answers["POST /system/intelligence/refresh"] = () => status({ selectedCorpus: "release-2" });
    await press(en.intelligence.refreshNow);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(row(en.intelligence.selected)).toBe("release-2");
  });
});

describe("after the page above has sent an exchange", () => {
  const note = () => screen.queryByText(en.intelligence.sentSince);

  it("says beside the corpus that it may be the one before, and reads nothing for it", async () => {
    const drawn = render(panel(0));
    await screen.findByText("release-1");
    expect(note()).toBeNull();
    drawn.rerender(panel(1));
    expect(note()).toBeTruthy();
    expect(row(en.intelligence.selected)).toBe("release-1");
    expect(asked("GET /system/intelligence")).toBe(1);
    await press("to German");
    expect(screen.getByText(de.intelligence.sentSince)).toBeTruthy();
  });

  it("stops saying so once one of its own operations answers with a status, and says so again after the next exchange", async () => {
    answers["POST /system/intelligence/refresh"] = () => status({ selectedCorpus: "release-2" });
    const drawn = render(panel(1));
    await screen.findByText("release-1");
    drawn.rerender(panel(2));
    expect(note()).toBeTruthy();
    await press(en.intelligence.refreshNow);
    expect(row(en.intelligence.selected)).toBe("release-2");
    expect(note()).toBeNull();
    drawn.rerender(panel(3));
    expect(note()).toBeTruthy();
  });

  it("stops saying so when a refresh the publisher refused answers with a status: the panel shows that status and its sentence", async () => {
    // The server answers such a refresh with HTTP 200: the status, the refusal in it, and the state it means.
    answers["POST /system/intelligence/refresh"] = () => status({ state: "revoked", updatesUntil: null, error: "The publisher revoked this credential." });
    const drawn = render(panel(0));
    await screen.findByText("release-1");
    drawn.rerender(panel(1));
    expect(note()).toBeTruthy();
    await press(en.intelligence.refreshNow);
    expect(row(en.intelligence.state)).toBe(en.intelligence.states.revoked);
    expect(screen.getByRole("alert").textContent).toBe("The publisher revoked this credential.");
    expect(note()).toBeNull();
  });

  it("keeps saying so after an operation whose request was refused outright: that one brought no status", async () => {
    answers["POST /system/intelligence/refresh"] = () => { throw new ApiError(409, "Refused."); };
    const drawn = render(panel(0));
    await screen.findByText("release-1");
    drawn.rerender(panel(1));
    await press(en.intelligence.refreshNow);
    expect(screen.getByRole("alert").textContent).toBe("Refused.");
    expect(note()).toBeTruthy();
    expect(row(en.intelligence.selected)).toBe("release-1");
  });

  it("keeps saying so when the status that arrives was asked for before the exchange was sent", async () => {
    const drawn = render(panel(0));
    await screen.findByText("release-1");
    // The operation is still out when the exchange above it is sent.
    fireEvent.click(screen.getByRole("button", { name: en.intelligence.refreshNow }));
    drawn.rerender(panel(1));
    await release("POST /system/intelligence/refresh", status({ selectedCorpus: "release-1" }));
    expect(note()).toBeTruthy();
  });

  it("says nothing on a page that sends no exchange, or where paid access is not enabled", async () => {
    render(<LocaleProvider><IntelligenceAccess canWrite /></LocaleProvider>);
    await screen.findByText("release-1");
    expect(note()).toBeNull();
    cleanup();
    answers["GET /system/intelligence"] = () => status({ enabled: false });
    const drawn = render(panel(0));
    await screen.findByText(en.intelligence.notEnabled);
    drawn.rerender(panel(1));
    expect(note()).toBeNull();
  });
});
