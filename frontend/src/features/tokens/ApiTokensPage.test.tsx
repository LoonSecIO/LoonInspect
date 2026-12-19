// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ApiTokensPage } from "./ApiTokensPage";

const createdAt = "2026-10-12T16:30:00Z", expiresAt = "2027-01-10T16:30:00Z", lastUsedAt = "2026-11-19T08:05:00Z";
vi.mock("./api", () => ({ listTokens: async () => [{ id: "1", name: "Export", scopes: [], createdAt, expiresAt, lastUsedAt }] }));
// A signed-in reader: the page reads its own permissions from the store, and one list held still is what it gets there.
vi.mock("@/features/auth/store", () => {
  const state = { user: { permissions: [] as string[] } };
  return { useAuthStore: (select: (held: typeof state) => unknown) => select(state) };
});
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("dates a token's creation, expiry and last use in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<MemoryRouter><LocaleProvider><ApiTokensPage /></LocaleProvider></MemoryRouter>);
  for (const at of [createdAt, expiresAt, lastUsedAt]) expect(await screen.findByText(new Date(at).toLocaleString(locale))).toBeTruthy();
});
