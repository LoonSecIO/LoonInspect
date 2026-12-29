// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { createConnection, getProviders, testConnection, updateConnection } from "@/features/mdm/api";
import type { MdmConnection, ProviderInfo } from "@/features/mdm/types";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider, useLocale } from "@/i18n/LocaleContext";
import { ConnectionForm } from "./ConnectionForm";

const lastSuccessfulAuthAt = "2026-10-12T16:30:00Z", credentialsRotatedAt = "2026-09-01T09:15:00Z";
vi.mock("@/features/mdm/api", () => ({ getProviders: vi.fn(async () => []), testConnection: vi.fn(), createConnection: vi.fn(), updateConnection: vi.fn() }));
afterEach(() => {
  cleanup();
  localStorage.removeItem("locale");
  vi.mocked(createConnection).mockReset();
  vi.mocked(updateConnection).mockReset();
});

it.each([["en", en], ["de", de]] as const)("dates the last sign-in and the credential rotation in %s", async (locale, t) => {
  localStorage.setItem("locale", locale);
  const connection = { id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example", lastSuccessfulAuthAt, credentialsRotatedAt } as MdmConnection;
  render(<LocaleProvider><ConnectionForm connection={connection} onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>);
  fireEvent.click(await screen.findByRole("button", { name: t.connectionForm.advancedSettings }));
  for (const at of [lastSuccessfulAuthAt, credentialsRotatedAt])
    expect(screen.getByText(new Date(at).toLocaleString(locale), { exact: false })).toBeTruthy();
});

// The server leaves a field the PATCH does not carry as it is, so an emptied override has to be
// sent as null to be removed. The second row is the control: a changed one was always sent.
it.each([
  ["emptied", "", null],
  ["changed", "Other/2.0", "Other/2.0"]
])("saves a User-Agent override that was %s", async (_what, typed, sent) => {
  localStorage.setItem("locale", "en");
  const connection = {
    id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example", credentialFieldsSet: [], userAgentOverride: "CustomAgent/1.0"
  } as unknown as MdmConnection;
  vi.mocked(updateConnection).mockResolvedValue(connection);
  const onSaved = vi.fn();
  render(<LocaleProvider><ConnectionForm connection={connection} onSaved={onSaved} onCancel={vi.fn()} /></LocaleProvider>);
  fireEvent.click(await screen.findByRole("button", { name: en.connectionForm.advancedSettings }));
  fireEvent.change(screen.getByDisplayValue("CustomAgent/1.0"), { target: { value: typed } });
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.saveChanges }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(vi.mocked(updateConnection).mock.calls[0][0]).toBe(1);
  expect(vi.mocked(updateConnection).mock.calls[0][1]).toHaveProperty("userAgentOverride", sent);
});

// `now` is the row the page puts under the open form when it reads its connections again. A save that is
// not about the override must not send it, or it would undo what another administrator saved since.
it.each([
  ["a saved override", "CustomAgent/1.0", "CustomAgent/1.0"],
  ["no override", null, null],
  ["an override saved empty", "", ""],
  ["an override changed since the form opened", "CustomAgent/1.0", "Theirs/3.0"],
  ["an override removed since the form opened", "CustomAgent/1.0", null],
  ["an override added since the form opened", null, "Theirs/3.0"]
])("an unrelated save leaves out %s", async (_what, opened, now) => {
  localStorage.setItem("locale", "en");
  const row = (userAgentOverride: string | null) => ({
    id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example", credentialFieldsSet: [], userAgentOverride
  }) as unknown as MdmConnection;
  vi.mocked(updateConnection).mockResolvedValue(row(now));
  const onSaved = vi.fn();
  const form = (connection: MdmConnection) => <LocaleProvider><ConnectionForm connection={connection} onSaved={onSaved} onCancel={vi.fn()} /></LocaleProvider>;
  const { rerender } = render(form(row(opened)));
  rerender(form(row(now)));
  fireEvent.change(screen.getByLabelText(en.connectionForm.name), { target: { value: "Jamf Pro" } });
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.saveChanges }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  const sent = vi.mocked(updateConnection).mock.calls[0][1];
  expect(sent).toHaveProperty("name", "Jamf Pro");
  expect(sent).not.toHaveProperty("userAgentOverride");
});

it.each([["left empty", ""], ["filled in", "CustomAgent/1.0"]])("adds a connection with the User-Agent override %s", async (_what, typed) => {
  localStorage.setItem("locale", "en");
  const onSaved = vi.fn();
  render(<LocaleProvider><ConnectionForm onSaved={onSaved} onCancel={vi.fn()} /></LocaleProvider>);
  fireEvent.change(screen.getByLabelText(en.connectionForm.name), { target: { value: "Jamf" } });
  fireEvent.change(screen.getByLabelText(en.connectionForm.baseUrl), { target: { value: "https://jamf.example" } });
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.advancedSettings }));
  if (typed) fireEvent.change(screen.getByPlaceholderText(en.connectionForm.userAgentPlaceholder), { target: { value: typed } });
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.addConnectionButton }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  const sent = vi.mocked(createConnection).mock.calls[0][0];
  expect(["userAgentOverride" in sent, sent.userAgentOverride]).toEqual(typed ? [true, typed] : [false, undefined]);
});

it("keeps an edit as an edit when the connection is deleted elsewhere", async () => {
  localStorage.setItem("locale", "en");
  const deleted = {
    id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example", credentialFieldsSet: [], userAgentOverride: "CustomAgent/1.0"
  } as unknown as MdmConnection;
  const form = (connection?: MdmConnection) => <LocaleProvider><ConnectionForm connection={connection} onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>;
  const { rerender } = render(form(deleted));
  fireEvent.change(screen.getByLabelText(en.connectionForm.name), { target: { value: "Draft" } });
  rerender(form());
  expect(screen.queryByRole("button", { name: en.connectionForm.addConnectionButton })).toBeNull();
  expect(await screen.findByText(en.settings.connectionDeleted("Jamf"))).toBeTruthy();
  expect(screen.getByDisplayValue("Draft")).toBeTruthy();
  const save = screen.getByRole<HTMLButtonElement>("button", { name: en.connectionForm.saveChanges });
  expect(save.disabled).toBe(true);
  fireEvent.submit(save.form!);
  expect(createConnection).not.toHaveBeenCalled();
  expect(updateConnection).not.toHaveBeenCalled();
});

it.each([["en", en], ["de", de]] as const)("says the credential fields could not be read in %s", async (locale, t) => {
  localStorage.setItem("locale", locale);
  const unhandled: unknown[] = [];
  const note = (reason: unknown) => void unhandled.push(reason);
  process.on("unhandledRejection", note);
  try {
    vi.mocked(getProviders).mockRejectedValueOnce(new Error("GET /mdm/providers failed"));
    render(<LocaleProvider><ConnectionForm onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>);
    // The read has already failed; one turn of the event loop is when Node reports a rejection nobody took.
    await act(() => new Promise((resolve) => setTimeout(resolve)));
    expect.soft(unhandled).toEqual([]);
    expect.soft(screen.queryByText(t.connectionForm.loadingFields)).toBeNull();
    expect.soft(screen.queryByRole("alert")).not.toBeNull();
    expect.soft(screen.queryByRole("alert")?.textContent).toBe(t.connectionForm.fieldsLoadFailed);
  } finally {
    process.off("unhandledRejection", note);
  }
});

function Language() {
  const { setLocale } = useLocale();
  return <button onClick={() => setLocale("de")}>switch to German</button>;
}

it("keeps saying so with JSON pasted, after a save, and in the language switched to", async () => {
  localStorage.setItem("locale", "en");
  vi.mocked(getProviders).mockRejectedValueOnce(new Error("GET /mdm/providers failed"));
  vi.mocked(updateConnection).mockRejectedValueOnce(new Error("PATCH /mdm/connections/1 failed"));
  const connection = { id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example", credentialFieldsSet: [] } as unknown as MdmConnection;
  render(<LocaleProvider><Language /><ConnectionForm connection={connection} onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>);
  expect((await screen.findByRole("alert")).textContent).toBe(en.connectionForm.fieldsLoadFailed);
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.pasteJson }));
  fireEvent.change(screen.getByPlaceholderText(en.connectionForm.jsonPlaceholder), { target: { value: '{"client_id": "a", "client_secret": "b"}' } });
  expect(screen.getByRole("alert").textContent).toBe(en.connectionForm.fieldsLoadFailed);
  expect(screen.queryByText(en.connectionForm.jsonNoMatch(""))).toBeNull(); // It would blame JSON that is right.
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.saveChanges }));
  expect(await screen.findByText(en.connectionForm.saveError)).toBeTruthy(); // The save's own line, beside it.
  expect(screen.getByRole("alert").textContent).toBe(en.connectionForm.fieldsLoadFailed);
  fireEvent.click(screen.getByRole("button", { name: "switch to German" }));
  expect(screen.getByRole("alert").textContent).toBe(de.connectionForm.fieldsLoadFailed);
});

const jamf: ProviderInfo = { provider: "jamf", credentialFields: [{ key: "clientId", label: "Client ID", secret: false }], requiredPrivileges: [] };
it.each([
  ["no providers", [], en.connectionForm.loadingFields],
  ["the provider's fields", [jamf], "Client ID"]
] as const)("does not call an answer with %s a failure", async (_what, answer, shown) => {
  localStorage.setItem("locale", "en");
  vi.mocked(getProviders).mockResolvedValueOnce([...answer]);
  render(<LocaleProvider><ConnectionForm onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>);
  await act(() => new Promise((resolve) => setTimeout(resolve)));
  expect(screen.getByText(shown)).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("still says when pasted JSON has none of the fields it read", async () => {
  localStorage.setItem("locale", "en");
  vi.mocked(getProviders).mockResolvedValueOnce([jamf]);
  render(<LocaleProvider><ConnectionForm onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>);
  await screen.findByText("Client ID");
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.pasteJson }));
  fireEvent.change(screen.getByPlaceholderText(en.connectionForm.jsonPlaceholder), { target: { value: '{"other": "a"}' } });
  expect(screen.getByText(en.connectionForm.jsonNoMatch("clientId"))).toBeTruthy();
});

it("tests a cleared override as an explicit reset before saving (#1357)", async () => {
  localStorage.setItem("locale", "en");
  vi.mocked(getProviders).mockResolvedValueOnce([jamf]);
  vi.mocked(testConnection).mockResolvedValueOnce({ success: true, message: "OK" });
  const connection = { id: 1, name: "Jamf", provider: "jamf", baseUrl: "https://jamf.example",
    credentialFieldsSet: ["clientSecret"], userAgentOverride: "Saved/1" } as MdmConnection;
  render(<LocaleProvider><ConnectionForm connection={connection} onSaved={vi.fn()} onCancel={vi.fn()} /></LocaleProvider>);
  fireEvent.change(await screen.findByLabelText(/Client ID/), { target: { value: "fixture" } });
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.advancedSettings }));
  fireEvent.change(screen.getByDisplayValue("Saved/1"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: en.connectionForm.testConnection }));
  await screen.findByText("OK");
  expect(testConnection).toHaveBeenCalledWith(expect.objectContaining({ connectionId: 1, userAgentOverride: null }));
  expect(updateConnection).not.toHaveBeenCalled();
});
