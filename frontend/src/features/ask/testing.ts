// What this folder's component tests share: a signed-in person, and a page drawn inside the
// router and the real language provider. Imported by tests only.
import { createElement, type ReactElement } from "react";
import { act, render, screen, type RenderResult } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, vi } from "vitest";
import type { AgentRunState, Watch } from "@/features/ask/useAgentRun";
import { useAuthStore } from "@/features/auth/store";
import type { AuthUser } from "@/features/auth/types";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { LocaleProvider, type Locale } from "@/i18n/LocaleContext";

export const ORGANIZATION = "0d9f6c1e-1111-4222-8333-444455556666";
export const OTHER_ORGANIZATION = "5a2b7c3d-9999-4888-8777-666655554444";
export const ACCOUNT = "account-1";
/** What every role holds, and what an administrator holds besides. */
export const READER = ["device:read", "app:read", "vuln:read"];
export const ADMINISTRATOR = [...READER, "system:read", "system:write", "feature-flag:write"];

export function signIn(permissions: string[] = READER, organizationId: string = ORGANIZATION, accountId: string = ACCOUNT): AuthUser {
  const user: AuthUser = {
    id: accountId,
    email: "asker@example.test",
    displayName: "Asker",
    roles: ["viewer"],
    permissions,
    tenant: { id: organizationId, name: "An organization", slug: "an-organization" },
    tenants: [],
    isBreakGlass: false,
    mfaEnrolmentRequired: false,
  };
  useAuthStore.setState({ status: "authenticated", user });
  return user;
}

export function show(ui: ReactElement, { at = "/ask", locale = "en" as Locale } = {}): RenderResult {
  window.localStorage.setItem("locale", locale);
  return render(createElement(MemoryRouter, { initialEntries: [at] }, createElement(LocaleProvider, null, ui)));
}

/** A run's state as `useAgentRun` returns it, with nothing going on but `watch`. */
export function watched(watch: Watch, over: Partial<AgentRunState> = {}): AgentRunState {
  return { watch, skew: 0, misses: 0, stopping: false, stopRefused: null, stop: () => {}, checkNow: () => {}, ...over };
}

// --- For the standing orders' tests ------------------------------------------------------------------

/** The switches a kept question needs, all on. */
export const ALL_ON = ["agent", "agent_standing_orders", "ai_features"];
export function switches(on: string[] | "failed"): void {
  if (on === "failed") useFeatureFlagStore.setState({ read: "failed", enabled: new Set() });
  else useFeatureFlagStore.setState({ read: "read", enabled: new Set(on) });
}

export interface Sent {
  method: string;
  path: string;
  organization: string | undefined;
  body: unknown;
}
export interface Reply {
  status: number;
  body?: unknown;
}
/** A request that gets no reply at all, and one that never comes back. */
export const noReply = (): Promise<Reply> => Promise.reject(new TypeError("Failed to fetch"));
export const never = (): Promise<Reply> => new Promise(() => {});

/** Answer each request by its method and path, and keep what was sent. A request the test did not
 *  expect is answered 500, so it shows. `clock` is the server's own, when the test sets one. */
export function serve(routes: Record<string, (request: Sent) => Reply | Promise<Reply>>, clock?: () => number): Sent[] {
  const sent: Sent[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const headers = init.headers as Record<string, string> | undefined;
    const request: Sent = {
      method: init.method ?? "GET",
      path: String(url),
      organization: headers?.["X-Expected-Tenant-ID"],
      body: typeof init.body === "string" ? JSON.parse(init.body) : undefined,
    };
    sent.push(request);
    const answer = routes[`${request.method} ${request.path}`];
    const { status, body } = answer ? await answer(request) : { status: 500, body: { detail: "The test answered nothing here." } };
    const said: Record<string, string> = { "Content-Type": "application/json" };
    if (clock) said.Date = new Date(clock()).toUTCString();
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: said });
  });
  return sent;
}
export const paths = (sent: Sent[]) => sent.map((request) => `${request.method} ${request.path}`);

/** Let every answered request and its rendering land, without moving the clock. */
export const settle = () => act(() => vi.advanceTimersByTimeAsync(0));

/** Text from outside at its worst: markup, an address, a right-to-left override and a zero-width space. */
export const HOSTILE = "<b>bold</b> https://outside.test/x \u202egnihtyna\u200b";
/** One place drew HOSTILE as text and nothing else: whole, in a box of its own direction, with what does
 *  not show written out, and nothing made of it. `places` is how many places were given it. */
export function expectInert(container: HTMLElement, places = 1): void {
  const drawn = [...container.querySelectorAll("bdi")].filter((box) => box.textContent?.includes("https://outside.test/x"));
  expect(drawn).toHaveLength(places);
  for (const box of drawn) {
    expect(box.textContent).toContain("<b>bold</b>");
    expect([...box.querySelectorAll("[data-unseen]")].map((code) => code.textContent)).toEqual(["U+202E", "U+200B"]);
  }
  // Every place that holds it is one of those: no copy stands outside such a box, or in an attribute.
  const outside = container.cloneNode(true) as HTMLElement;
  for (const box of outside.querySelectorAll("bdi")) box.remove();
  expect(outside.innerHTML).not.toMatch(/outside\.test|\u202e|\u200b/);
  expect(container.querySelector("b")).toBeNull();
}

/** The control the keyboard is on, by what it reads. */
export const held = () => document.activeElement?.textContent ?? "";
/** Put the keyboard on a control and press it, as Tab and Enter do. */
export function press(name: string | RegExp, within: HTMLElement = document.body): void {
  const button = [...within.querySelectorAll("button")].find((one) => (typeof name === "string" ? one.textContent === name : name.test(one.textContent ?? "")));
  if (!button) throw new Error(`no button reads ${String(name)}: ${screen.queryAllByRole("button").map((one) => one.textContent).join(" | ")}`);
  act(() => {
    button.focus();
    button.click();
  });
}
