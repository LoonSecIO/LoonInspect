// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { changeOwnPassword } from "@/features/accounts/api";
import { MyAccountPage } from "@/features/accounts/MyAccountPage";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";

vi.mock("@/features/accounts/api", () => ({ changeOwnPassword: vi.fn() }));
vi.mock("@/features/accounts/Passkeys", () => ({ Passkeys: () => null }));
vi.mock("@/features/accounts/TwoStepSignIn", () => ({ TwoStepSignIn: () => null }));
vi.mock("@/features/system/useBuildVersion", () => ({ useBuildVersion: () => null }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const copy = en.myAccount;
const signIn = "Sign in again with an existing passkey, then change your password within five minutes.";
const wait = "Too many failed attempts. Try again later.";
const conflict = "Your password was changed elsewhere. Sign in again with the current password.";

it.each([
  [403, signIn, signIn],
  [429, wait, wait],
  [409, conflict, conflict],
  [401, "Current password is incorrect", copy.wrongCurrent],
  [403, null, copy.errorChanging],
  [500, "Unexpected detail", copy.errorChanging]
] as const)("shows the password change guidance for %i (%s)", async (status, detail, expected) => {
  vi.mocked(changeOwnPassword).mockRejectedValueOnce(new ApiError(status, detail));
  render(<LocaleProvider><MyAccountPage /></LocaleProvider>);
  fireEvent.change(screen.getByLabelText(copy.currentPassword), { target: { value: "current password" } });
  for (const label of [copy.newPassword, copy.confirmPassword]) {
    fireEvent.change(screen.getByLabelText(label), { target: { value: "replacement password" } });
  }
  fireEvent.click(screen.getByRole("button", { name: copy.changePassword }));
  expect((await screen.findByRole("alert")).textContent).toBe(expected);
  expect(screen.queryByText(copy.changed)).toBeNull();
});
