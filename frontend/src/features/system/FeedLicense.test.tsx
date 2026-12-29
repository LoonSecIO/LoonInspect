// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { IntelligenceAccess } from "./IntelligenceAccess";

vi.mock("@/config/api", () => ({ apiRequest: vi.fn() }));
afterEach(() => { cleanup(); vi.clearAllMocks(); localStorage.removeItem("locale"); });

it("sends only the one-time secret from a support handoff and never changes sharing", async () => {
  localStorage.setItem("locale", "en");
  vi.mocked(apiRequest).mockResolvedValueOnce({ enabled: true, state: "not_activated" })
    .mockResolvedValueOnce({ enabled: true, credentialPresent: true, state: "complimentary" });
  render(<LocaleProvider><IntelligenceAccess canWrite /></LocaleProvider>);
  const field = await screen.findByLabelText("One-time activation secret") as HTMLInputElement;
  const button = screen.getByRole("button", { name: "Activate and refresh" });
  fireEvent.change(field, { target: { value: '{"entitlement":"incomplete"}' } });
  fireEvent.click(button);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(apiRequest).toHaveBeenCalledTimes(1);
  const secret = "loon_act_" + "x".repeat(43);
  fireEvent.change(field, { target: { value: JSON.stringify({ activation_secret: secret, entitlement: "private" }) } });
  fireEvent.click(button);
  expect(await screen.findByText("Complimentary")).toBeTruthy();
  expect(field.value).toBe("");
  expect(apiRequest).toHaveBeenCalledTimes(2);
  expect(apiRequest).toHaveBeenLastCalledWith("/system/intelligence/activate", { method: "POST", json: { secret } });
});
