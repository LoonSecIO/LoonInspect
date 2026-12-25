// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createConnection, listConnections, updateConnection } from "@/features/mdm/api";
import type { MdmConnection } from "@/features/mdm/types";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ConnectionsPage } from "./ConnectionsPage";

const lastSyncAt = "2026-10-12T16:30:00Z";
const refusal = 'The Base URL saved for "Jamf" on Settings › Connections cannot be used, so nothing is sent to Jamf Pro.';
const may = vi.hoisted(() => ({ write: false }));
vi.mock("@/features/mdm/api", () => ({
  listConnections: vi.fn(),
  listSyncStatus: async () => [{ mdmConnectionId: 1, status: "idle", lastSyncAt, deviceCount: 3 }],
  getProviders: async () => [{ provider: "jamf", credentialFields: [{ key: "clientSecret", label: "Client secret", secret: true }], requiredPrivileges: [] }],
  createConnection: vi.fn(),
  updateConnection: vi.fn()
}));
vi.mock("@/features/mdm/CollectionsPanel", () => ({ CollectionsPanel: () => null }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => may.write }));
const row = (id: number, name: string) => ({
  id, name, provider: "jamf", baseUrl: `https://${name.toLowerCase()}.example`, isActive: true, credentialFieldsSet: ["clientSecret"], sweepPageSize: id * 100
}) as unknown as MdmConnection;
beforeEach(() => { may.write = false; vi.mocked(listConnections).mockResolvedValue([row(1, "Berlin"), row(2, "Chicago")]); });
afterEach(() => { cleanup(); localStorage.removeItem("locale"); vi.mocked(createConnection).mockReset(); vi.mocked(updateConnection).mockReset(); });

it.each(["en", "de"])("dates a connection's last sync in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<MemoryRouter><LocaleProvider><ConnectionsPage /></LocaleProvider></MemoryRouter>);
  expect(await screen.findByText(new Date(lastSyncAt).toLocaleString(locale), { exact: false })).toBeTruthy();
});

// The sentence is the server's, and is about the credential or the Base URL, so the label over it names neither.
it.each([["en", "Needs attention:"], ["de", "Handlungsbedarf:"]])("shows what a connection needs in %s", async (locale, label) => {
  localStorage.setItem("locale", locale);
  vi.mocked(listConnections).mockResolvedValue([{ ...row(1, "Jamf"), credentialProblem: refusal }]);
  render(<MemoryRouter><LocaleProvider><ConnectionsPage /></LocaleProvider></MemoryRouter>);
  expect((await screen.findByText(label)).parentElement?.textContent).toBe(`${label} ${refusal}`);
});

const { connectionForm: words, settings } = en;
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve)));
const press = async (button: HTMLElement) => { fireEvent.click(button); await settle(); };
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
/** The Edit button of each row, in the rows' order. */
const edits = () => screen.getAllByRole<HTMLButtonElement>("button", { name: settings.edit });
const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const secret = () => screen.getByLabelText<HTMLInputElement>(/^Client secret/);
const type = (input: HTMLInputElement, value: string) => fireEvent.change(input, { target: { value } });
async function open() {
  may.write = true;
  localStorage.setItem("locale", "en");
  render(<MemoryRouter><LocaleProvider><ConnectionsPage /></LocaleProvider></MemoryRouter>);
  await settle();
}

// #1348: the form is about the row whose Edit was pressed, whatever it held before that.
it.each([
  ["another row's Edit", () => edits()[0]],
  ["a half-filled Add", () => button(settings.addConnection)]
])("Edit shows its own row after %s", async (_what, first) => {
  await open();
  await press(first());
  type(field(words.name), "Typed before");
  type(field(words.baseUrl), "https://typed.example");
  type(secret(), "typed-before");
  await press(edits()[1]);
  expect.soft(field(words.name).value).toBe("Chicago");
  expect.soft(field(words.baseUrl).value).toBe("https://chicago.example");
  expect.soft(secret().value).toBe("");
  vi.mocked(updateConnection).mockResolvedValue(row(2, "Chicago"));
  await press(button(words.saveChanges));
  expect(createConnection).not.toHaveBeenCalled();
  expect(updateConnection).toHaveBeenCalledTimes(1);
  const [id, sent] = vi.mocked(updateConnection).mock.calls[0];
  expect(id).toBe(2);
  expect(sent).toMatchObject({ name: "Chicago", baseUrl: "https://chicago.example", sweepPageSize: 200 });
  expect(sent).not.toHaveProperty("credentials");
});

// While a save is on its way no other form can take its place: a late one would close that form over what was
// typed in it, and a refused one would have nowhere to say so.
it.each([
  ["an edit", "saved"], ["an edit", "refused"], ["an add", "saved"], ["an add", "refused"]
])("holds Edit and Cancel until %s is %s", async (what, how) => {
  const add = what === "an add";
  await open();
  await press(add ? button(settings.addConnection) : edits()[0]);
  type(field(words.name), "Typed name");
  let answer = () => {};
  const held = () => new Promise<MdmConnection>((resolve, reject) => {
    answer = () => (how === "saved" ? resolve(row(1, "Typed name")) : reject(new Error("refused")));
  });
  vi.mocked(createConnection).mockImplementation(held);
  vi.mocked(updateConnection).mockImplementation(held);
  const save = add ? words.addConnectionButton : words.saveChanges;
  if (add) { type(field(words.baseUrl), "https://typed.example"); type(secret(), "typed"); }
  await press(button(save));
  expect([...edits(), button(words.cancel)].map((each) => each.disabled)).toEqual([true, true, true]);
  answer();
  await settle();
  expect(edits().map((each) => each.disabled)).toEqual([false, false]);
  if (how === "saved") {
    expect(screen.queryByRole("button", { name: words.cancel })).toBeNull();
  } else {
    expect(screen.getByText(words.saveError)).toBeTruthy();
    expect(field(words.name).value).toBe("Typed name");
    expect(button(words.cancel).disabled).toBe(false);
  }
});

it("leaves Edit free after a save this form refused itself, without asking the server", async () => {
  await open();
  await press(edits()[0]);
  type(field(words.baseUrl), "https://typed.example");
  await press(button(words.saveChanges));
  expect(screen.getByText(words.baseUrlChangeNeedsSecret("Client secret"))).toBeTruthy();
  expect(updateConnection).not.toHaveBeenCalled();
  expect(edits().map((each) => each.disabled)).toEqual([false, false]);
});
