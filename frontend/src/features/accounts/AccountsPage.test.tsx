// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { ApiError } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { PERMISSIONS, type AuthUser } from "@/features/auth/types";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AccountsPage } from "./AccountsPage";
import { createAccount, listAccounts, resetPassword } from "./api";
import type { Account } from "./types";

const lastLoginAt = "2026-10-12T16:30:00Z";
vi.mock("./api", () => ({ createAccount: vi.fn(), listAccounts: vi.fn(async () => [{ id: "1", roles: ["viewer"], lastLoginAt }]), resetPassword: vi.fn(async () => undefined) }));
vi.mock("./MfaPolicyControl", () => ({ MfaPolicyControl: () => null }));
afterEach(() => {
  cleanup();
  localStorage.removeItem("locale");
  useAuthStore.setState({ user: null });
  vi.resetAllMocks();
});

it.each(["en", "de"])("shows the last login in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><AccountsPage /></LocaleProvider>);
  expect(await screen.findByText(new Date(lastLoginAt).toLocaleString(locale))).toBeTruthy();
});

/** The page as an administrator sees it, with two other accounts, and each one's row. */
async function twoAccounts() {
  localStorage.setItem("locale", "en");
  useAuthStore.setState({ user: { id: "me", permissions: [PERMISSIONS.ACCOUNT_WRITE] } as unknown as AuthUser });
  vi.mocked(listAccounts).mockResolvedValue(
    ["Ada", "Bob"].map((displayName) => ({ id: displayName, displayName, email: `${displayName}@example.com`, status: "active", roles: [], passkeys: 2 }) as unknown as Account)
  );
  render(<LocaleProvider><LanguageSwitcher /><AccountsPage /></LocaleProvider>);
  await screen.findByText("Ada");
  const row = (name: string) => within(screen.getByText(name).closest("tr") as HTMLElement);
  return {
    toggle: (name: string) => fireEvent.click(row(name).getByRole("button", { name: en.accounts.resetPassword })),
    field: (name: string) => row(name).getByPlaceholderText(en.accounts.newPassword) as HTMLInputElement,
    confirm: (name: string) => fireEvent.click(row(name).getByRole("button", { name: en.accounts.confirm }))
  };
}

// The field is masked, so a password carried over reads as dots nobody can tell apart from their own.
it.each([
  ["opening the other account's form over the first", ["Bob"]],
  ["closing the first form, then opening the other's", ["Ada", "Bob"]]
])("keeps a password typed for one account out of another's reset: %s", async (_how, clicks) => {
  const page = await twoAccounts();
  page.toggle("Ada");
  fireEvent.change(page.field("Ada"), { target: { value: "typed-for-ada" } });
  clicks.forEach(page.toggle);
  expect.soft(page.field("Bob").value).toBe("");
  page.confirm("Bob");
  expect.soft(resetPassword).not.toHaveBeenCalled();
});

it("forgets a typed password when its form is closed", async () => {
  const page = await twoAccounts();
  page.toggle("Ada");
  fireEvent.change(page.field("Ada"), { target: { value: "typed-for-ada" } });
  page.toggle("Ada");
  expect(screen.queryByPlaceholderText(en.accounts.newPassword)).toBeNull();
  page.toggle("Ada");
  expect(page.field("Ada").value).toBe("");
});

it("keeps a refused reset's form open with its text, and closes it once another try goes through", async () => {
  const page = await twoAccounts();
  vi.mocked(resetPassword).mockRejectedValueOnce(new ApiError(500, null));
  page.toggle("Ada");
  fireEvent.change(page.field("Ada"), { target: { value: "typed-for-ada" } });
  page.confirm("Ada");
  expect((await screen.findByRole("alert")).textContent).toBe(en.accounts.errorResetting);
  expect(page.field("Ada").value).toBe("typed-for-ada");
  expect(screen.getAllByText(en.accounts.resetRemovesPasskeys(2))).toHaveLength(1);
  page.confirm("Ada");
  await waitFor(() => expect(screen.queryByPlaceholderText(en.accounts.newPassword)).toBeNull());
  expect(vi.mocked(resetPassword).mock.calls).toEqual([["Ada", "typed-for-ada"], ["Ada", "typed-for-ada"]]);
});

it("leaves another account's form and its text alone when an earlier reset finishes", async () => {
  const page = await twoAccounts();
  let finish = () => {};
  vi.mocked(resetPassword).mockReturnValueOnce(new Promise<void>((resolve) => { finish = resolve; }));
  page.toggle("Ada");
  fireEvent.change(page.field("Ada"), { target: { value: "typed-for-ada" } });
  page.confirm("Ada");
  page.toggle("Bob");
  fireEvent.change(page.field("Bob"), { target: { value: "typed-for-bob" } });
  await act(async () => finish());
  // The second read of the list comes after the finished reset has dealt with the open form.
  expect(listAccounts).toHaveBeenCalledTimes(2);
  expect(page.field("Bob").value).toBe("typed-for-bob");
});

const copy = en.accounts;
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const field = (name: string) => screen.getByLabelText<HTMLInputElement>(name);
const values = () => [field(copy.displayName).value, field(copy.email).value, field(copy.initialPassword).value];
function fill(name: string) {
  fireEvent.change(field(copy.displayName), { target: { value: name } });
  fireEvent.change(field(copy.email), { target: { value: `${name}@example.test` } });
  fireEvent.change(field(copy.initialPassword), { target: { value: `typed-for-${name}` } });
}
async function startAccount() {
  await twoAccounts();
  fireEvent.click(button(copy.addAccount));
  fill("Casey");
  const form = within(field(copy.initialPassword).closest("form")!);
  fireEvent.click(form.getByRole("button", { name: "viewer" }));
  fireEvent.click(form.getByRole("button", { name: "analyst" }));
}

it("discards the initial password, identity and roles on Cancel and starts the next account as viewer", async () => {
  await startAccount();
  fireEvent.click(button(copy.cancel));
  expect(screen.queryByLabelText(copy.initialPassword)).toBeNull();
  expect(createAccount).not.toHaveBeenCalled();
  fireEvent.click(button(copy.addAccount));
  expect.soft(values()).toEqual(["", "", ""]);
  fill("Drew");
  fireEvent.click(button(copy.create));
  await screen.findByRole("button", { name: copy.addAccount });
  expect(createAccount).toHaveBeenCalledExactlyOnceWith({
    displayName: "Drew", email: "Drew@example.test", password: "typed-for-Drew", roles: ["viewer"]
  });
});

it("keeps the refused account's password, identity and roles for a retry and drops them after success", async () => {
  await startAccount();
  vi.mocked(createAccount).mockRejectedValueOnce(new ApiError(409, "Email already in use."));
  fireEvent.click(button(copy.create));
  expect((await screen.findByRole("alert")).textContent).toBe("Email already in use.");
  expect(values()).toEqual(["Casey", "Casey@example.test", "typed-for-Casey"]);
  fireEvent.change(field(copy.email), { target: { value: "other@example.test" } });
  fireEvent.click(button(copy.create));
  fireEvent.click(await screen.findByRole("button", { name: copy.addAccount }));
  expect(createAccount).toHaveBeenLastCalledWith({
    displayName: "Casey", email: "other@example.test", password: "typed-for-Casey", roles: ["analyst"]
  });
  expect(values()).toEqual(["", "", ""]);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("holds the draft during submission and discards a refused create's message on Cancel", async () => {
  await startAccount();
  let rejectCreate = () => {};
  vi.mocked(createAccount).mockImplementationOnce(() => new Promise((_resolve, reject) => {
    rejectCreate = () => reject(new ApiError(500, null));
  }));
  fireEvent.click(button(copy.create));
  const form = field(copy.initialPassword).closest("form")!;
  expect([button(copy.cancel), field(copy.initialPassword), field(copy.email), field(copy.displayName),
    within(form).getByRole<HTMLButtonElement>("button", { name: "analyst", pressed: true })]
    .every(control => control.disabled)).toBe(true);
  fireEvent.submit(form);
  expect(createAccount).toHaveBeenCalledTimes(1);
  await act(async () => rejectCreate());
  expect(screen.getByRole("alert").textContent).toBe(copy.errorCreating);
  fireEvent.click(button(copy.cancel));
  fireEvent.click(button(copy.addAccount));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(values()).toEqual(["", "", ""]);
  expect(within(field(copy.initialPassword).closest("form")!).getByRole("button", { name: "viewer", pressed: true })).toBeTruthy();
});

it("removes an initial list failure after creating an account and reading the list successfully", async () => {
  localStorage.setItem("locale", "en");
  useAuthStore.setState({ user: { id: "me", permissions: [PERMISSIONS.ACCOUNT_WRITE] } as unknown as AuthUser });
  vi.mocked(listAccounts).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce([
    { id: "new", displayName: "Casey", email: "Casey@example.test", status: "active", roles: ["viewer"] } as Account
  ]);
  render(<LocaleProvider><AccountsPage /></LocaleProvider>);
  expect((await screen.findByRole("alert")).textContent).toBe(copy.errorLoading);
  fireEvent.click(button(copy.addAccount));
  fill("Casey");
  fireEvent.click(button(copy.create));
  expect(await screen.findByText("Casey")).toBeTruthy();
  expect(listAccounts).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("alert")).toBeNull();
});

it.each(["before", "after"])("uses the current language when creation fails %s a language switch and keeps the draft", async when => {
  await startAccount();
  let refuse = () => {};
  vi.mocked(createAccount).mockImplementationOnce(() => new Promise((_resolve, reject) => {
    refuse = () => reject(new ApiError(500, null));
  }));
  fireEvent.click(button(copy.create));
  if (when === "before") {
    await act(async () => refuse());
    expect(screen.getByRole("alert").textContent).toBe(copy.errorCreating);
  }
  fireEvent.click(button(en.common.language));
  fireEvent.click(screen.getByText("Deutsch"));
  if (when === "after") await act(async () => refuse());
  await waitFor(() => expect(screen.queryByText(de.accounts.loading)).toBeNull());
  expect(screen.getByRole("alert").textContent).toBe(de.accounts.errorCreating);
  expect(screen.queryByText(copy.errorCreating)).toBeNull();
  expect(field(de.accounts.initialPassword).value).toBe("typed-for-Casey");
  expect(field(de.accounts.displayName).value).toBe("Casey");
  expect(field(de.accounts.email).value).toBe("Casey@example.test");
  expect(within(field(de.accounts.initialPassword).closest("form")!).getByRole("button", { name: "analyst", pressed: true })).toBeTruthy();
});
