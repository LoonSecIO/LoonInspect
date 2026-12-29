// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { listDestinations } from "@/features/destinations/api";
import type { Destination } from "@/features/destinations/types";
import { createConnection, deleteConnection, getProviders, listConnections, reEmitConnection, retireConnection, updateConnection } from "@/features/mdm/api";
import type { MdmConnection, ProviderInfo } from "@/features/mdm/types";
import { en } from "@/i18n/en";
import { de } from "@/i18n/de";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ConnectionsPage } from "./ConnectionsPage";

const lastSyncAt = "2026-10-12T16:30:00Z";
const refusal = 'The Base URL saved for "Jamf" on Settings › Connections cannot be used, so nothing is sent to Jamf Pro.';
const may = vi.hoisted(() => ({ write: false }));
vi.mock("@/features/mdm/api", () => ({
  listConnections: vi.fn(),
  listSyncStatus: async () => [{ mdmConnectionId: 1, status: "idle", lastSyncAt, deviceCount: 3 }],
  getProviders: vi.fn(),
  createConnection: vi.fn(),
  updateConnection: vi.fn(),
  reEmitConnection: vi.fn(),
  retireConnection: vi.fn(),
  deleteConnection: vi.fn()
}));
vi.mock("@/features/destinations/api", () => ({ listDestinations: vi.fn() }));
vi.mock("@/features/mdm/RunLogPanel", () => ({ RunLogPanel: () => null }));
vi.mock("@/features/mdm/CollectionsPanel", () => ({ CollectionsPanel: ({ connection }: { connection: MdmConnection }) => <p>{`Collections of ${connection.name}`}</p> }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => may.write }));
const row = (id: number, name: string) => ({
  id, name, provider: "jamf", baseUrl: `https://${name.toLowerCase()}.example`, isActive: true, credentialFieldsSet: ["clientSecret"], sweepPageSize: id * 100
}) as unknown as MdmConnection;
const providers: ProviderInfo[] = [{ provider: "jamf", credentialFields: [{ key: "clientSecret", label: "Client secret", secret: true }], requiredPrivileges: [] }];
beforeEach(() => { vi.mocked(getProviders).mockResolvedValue(providers); may.write = false; vi.mocked(listConnections).mockResolvedValue([row(1, "Berlin"), row(2, "Chicago")]); });
afterEach(() => { cleanup(); localStorage.removeItem("locale"); vi.mocked(createConnection).mockReset(); vi.mocked(updateConnection).mockReset(); vi.mocked(retireConnection).mockReset(); vi.mocked(deleteConnection).mockReset(); });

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
async function open(locale = "en") {
  may.write = true;
  localStorage.setItem("locale", locale);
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

it.each(["success", "failure"])("holds Edit through the read after saving a connection (%s)", async (outcome) => {
  await open();
  await press(edits()[0]);
  type(field(words.name), "Saved");
  const saved = row(1, "Saved");
  vi.mocked(updateConnection).mockResolvedValueOnce(saved);
  let answer = () => {};
  vi.mocked(listConnections).mockImplementationOnce(() => new Promise((resolve, reject) => {
    answer = () => outcome === "success" ? resolve([saved]) : reject(new Error("offline"));
  }));
  await press(button(words.saveChanges));
  expect(edits()[0].disabled).toBe(true);
  answer();
  await settle();
  if (outcome === "success") {
    await press(edits()[0]);
    expect(field(words.name).value).toBe("Saved");
  } else {
    expect(edits()[0].disabled).toBe(true);
    expect(screen.getByRole("alert").textContent).toContain(settings.staleConnections);
  }
});

it.each([true, false])("deleting a connection closes only its own form (same row %s)", async (same) => {
  await open();
  await press(edits()[0]);
  type(field(words.name), "Draft");
  vi.mocked(listConnections).mockResolvedValueOnce([]);
  await press(screen.getAllByRole("button", { name: settings.delete })[same ? 0 : 1]);
  await press(button(settings.confirm));
  if (same) {
    expect(screen.queryByLabelText(words.name)).toBeNull();
  } else {
    expect(screen.queryByRole("button", { name: words.addConnectionButton })).toBeNull();
    expect(screen.getByRole("alert").textContent).toBe(settings.connectionDeleted("Berlin"));
    expect(field(words.name).value).toBe("Draft");
    expect(button(words.saveChanges).disabled).toBe(true);
  }
});

it.each([["en", en], ["de", de]] as const)("keeps re-emit off for failed and empty destination reads in %s", async (locale, t) => {
  vi.mocked(listDestinations).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce([]);
  await open(locale);
  const start = () => press(screen.getAllByRole("button", { name: t.settings.reEmit })[0]);
  await start();
  expect(screen.getByRole("alert").textContent).toBe(t.settings.destinationsFailed);
  expect(button(t.settings.reEmitConfirm).disabled).toBe(true);
  expect(screen.queryByText(t.settings.reEmitEveryDestination)).toBeNull();
  await press(button(t.settings.cancel));
  await start();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByText(t.settings.noEnabledDestinations)).toBeTruthy();
  expect(button(t.settings.reEmitConfirm).disabled).toBe(true);
  expect(reEmitConnection).not.toHaveBeenCalled();
});

it("ignores an older destination read and sends only to the selected enabled destination", async () => {
  const selected = { id: 44, enabled: true, name: "North" } as Destination;
  let late = () => {};
  vi.mocked(listDestinations)
    .mockImplementationOnce(() => new Promise((resolve) => { late = () => resolve([]); }))
    .mockResolvedValueOnce([selected, { ...selected, id: 77, name: "South", enabled: false }]);
  vi.mocked(reEmitConnection).mockResolvedValueOnce({ connectionId: 2, jobId: "re-emit", status: "syncing", started: true });
  await open();
  const start = screen.getAllByRole("button", { name: settings.reEmit });
  await press(start[0]);
  expect(button(settings.reEmitConfirm).disabled).toBe(true);
  await press(start[1]);
  late();
  await settle();
  expect(screen.queryByText("South")).toBeNull();
  fireEvent.change(screen.getByLabelText(settings.reEmitDestination), { target: { value: "44" } });
  await press(button(settings.reEmitConfirm));
  expect(reEmitConnection).toHaveBeenCalledExactlyOnceWith(2, 44);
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

const retiredAt = "2026-12-24T12:00:00Z";
const retired = { ...row(1, "Berlin"), isActive: false, retiredAt, credentialFieldsSet: [] } as MdmConnection;

it("retires a connection only after saying what goes and what stays", async () => {
  await open();
  expect(screen.getByText("Collections of Berlin")).toBeTruthy();
  await press(screen.getAllByRole("button", { name: settings.retire })[0]);
  expect(retireConnection).not.toHaveBeenCalled();
  const question = screen.getByText(settings.retireConfirm("Berlin"));
  vi.mocked(retireConnection).mockResolvedValue(retired);
  vi.mocked(listConnections).mockResolvedValue([retired, row(2, "Chicago")]);
  await press(within(question.parentElement!).getByRole("button", { name: settings.retire }));
  expect(retireConnection).toHaveBeenCalledExactlyOnceWith(1);
  expect(deleteConnection).not.toHaveBeenCalled();
  // Retired, the row keeps its report, offers the way back, and asks for nothing that would contact the MDM.
  const line = screen.getByText("Berlin").closest("tr")!;
  expect(within(line).getByText(settings.retired(new Date(retiredAt).toLocaleDateString("en")))).toBeTruthy();
  const names = within(line).getAllByRole("button").map((each) => each.textContent);
  expect(names).toEqual([settings.reconnect, settings.delete]);
  expect(within(line).getByRole("link", { name: settings.evidenceReport })).toBeTruthy();
  expect(screen.queryByText("Collections of Berlin")).toBeNull();
});

it.each([
  ["the server's reason when it gave one", new ApiError(409, "A sync is running on this connection."), "A sync is running on this connection."],
  ["its own when it did not", new ApiError(500, null), settings.errorRetiring]
])("says why a connection was not retired: %s", async (_what, refusal, said) => {
  await open();
  await press(screen.getAllByRole("button", { name: settings.retire })[0]);
  vi.mocked(retireConnection).mockRejectedValue(refusal);
  await press(within(screen.getByText(settings.retireConfirm("Berlin")).parentElement!).getByRole("button", { name: settings.retire }));
  expect(screen.getByRole("alert").textContent).toBe(said);
});

it("points at Retire from Delete, except on a connection that already is", async () => {
  vi.mocked(listConnections).mockResolvedValue([retired, row(2, "Chicago")]);
  await open();
  const deletes = () => screen.getAllByRole("button", { name: settings.delete });
  await press(deletes()[1]);
  expect(screen.getByText(settings.deleteConfirm("Chicago", false)).textContent).toContain("retire it instead");
  await press(button(settings.cancel));
  await press(deletes()[0]);
  expect(screen.getByText(settings.deleteConfirm("Berlin", true)).textContent).not.toContain("retire it instead");
});

it("reconnects with every credential and not without", async () => {
  vi.mocked(listConnections).mockResolvedValue([retired]);
  await open();
  await press(button(settings.reconnect));
  expect(screen.getByText(words.reconnectHelp(new Date(retiredAt).toLocaleDateString("en")))).toBeTruthy();
  await press(button(words.saveChanges));
  expect(updateConnection).not.toHaveBeenCalled();
  expect(screen.getByText(words.reconnectNeedsCredentials("Client secret"))).toBeTruthy();
  type(secret(), "fresh");
  vi.mocked(updateConnection).mockResolvedValue(row(1, "Berlin"));
  await press(button(words.saveChanges));
  expect(vi.mocked(updateConnection).mock.calls[0]).toMatchObject([1, { credentials: { clientSecret: "fresh" } }]);
});

it.each([
  ["were refused", () => Promise.reject(new ApiError(500, null)), words.fieldsLoadFailed],
  ["have not come", () => new Promise<ProviderInfo[]>(() => undefined), words.loadingFields]
])("sends no reconnect while the credential fields %s", async (_what, answer, said) => {
  vi.mocked(getProviders).mockImplementation(answer);
  vi.mocked(listConnections).mockResolvedValue([retired]);
  await open();
  await press(button(settings.reconnect));
  const before = screen.getAllByText(said).length;
  await press(button(words.saveChanges));
  expect(updateConnection).not.toHaveBeenCalled();
  expect(screen.getAllByText(said)).toHaveLength(before + 1);
});
