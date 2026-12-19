// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { MdmConnection } from "@/features/mdm/types";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ConnectionForm } from "./ConnectionForm";

const lastSuccessfulAuthAt = "2026-10-12T16:30:00Z", credentialsRotatedAt = "2026-09-01T09:15:00Z";
vi.mock("@/features/mdm/api", () => ({ getProviders: async () => [] }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each([["en", en], ["de", de]] as const)("dates the last sign-in and the credential rotation in %s", async (locale, t) => {
  localStorage.setItem("locale", locale);
  const connection = { id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example", lastSuccessfulAuthAt, credentialsRotatedAt } as MdmConnection;
  render(<LocaleProvider><ConnectionForm connection={connection} onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>);
  fireEvent.click(await screen.findByRole("button", { name: t.connectionForm.advancedSettings }));
  for (const at of [lastSuccessfulAuthAt, credentialsRotatedAt])
    expect(screen.getByText(new Date(at).toLocaleString(locale), { exact: false })).toBeTruthy();
});
