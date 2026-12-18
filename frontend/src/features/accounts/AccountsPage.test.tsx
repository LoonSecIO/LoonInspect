// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AccountsPage } from "./AccountsPage";

const lastLoginAt = "2026-10-12T16:30:00Z";
vi.mock("./api", () => ({ listAccounts: async () => [{ id: "1", roles: ["viewer"], lastLoginAt }] }));
vi.mock("./MfaPolicyControl", () => ({ MfaPolicyControl: () => null }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("shows the last login in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><AccountsPage /></LocaleProvider>);
  expect(await screen.findByText(new Date(lastLoginAt).toLocaleString(locale))).toBeTruthy();
});
