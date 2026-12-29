// What this folder's component tests share: a signed-in person, and a page drawn inside the
// router and the real language provider. Imported by tests only.
import { createElement, type ReactElement } from "react";
import { render, type RenderResult } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import type { AgentRunState, Watch } from "@/features/ask/useAgentRun";
import { useAuthStore } from "@/features/auth/store";
import type { AuthUser } from "@/features/auth/types";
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
