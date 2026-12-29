// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider, useLocale } from "@/i18n/LocaleContext";
import { CollectionsPanel } from "./CollectionsPanel";
import type { MdmConnection } from "./types";

vi.mock("@/config/api", async (original) => ({
  ...(await original<typeof import("@/config/api")>()), apiRequest: vi.fn(), setUnauthorizedHandler: vi.fn()
}));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));

// A rejection no handler took, as Node reports it one turn of the event loop later.
const unhandled: unknown[] = [];
const note = (reason: unknown) => void unhandled.push(reason);
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve)));
beforeEach(() => { unhandled.length = 0; vi.mocked(apiRequest).mockReset(); process.on("unhandledRejection", note); });
afterEach(() => { cleanup(); vi.useRealTimers(); process.off("unhandledRejection", note); });
const lastRunAt = "2026-10-12T16:30:00Z", nextDueAt = "2026-10-13T16:30:00Z";

it.each([
  ["en", "Add collection", /smart and static group definitions/i, /a catalog reads smart and static groups/i],
  ["de", "Sammlung hinzufügen", /Definitionen smarter und statischer Gruppen/i, /ein Katalog liest smarte und statische Gruppen/i]
] as const)("describes and dates the catalog row and form in %s", async (locale, add, summary, help) => {
  localStorage.setItem("locale", locale);
  vi.mocked(apiRequest).mockResolvedValueOnce([{ id: 1, name: "Catalog", kind: "catalog", enabled: true, lastRunAt, lastRunStatus: "failed", nextDueAt }])
    .mockResolvedValue([]);
  const connection = { id: 1, name: "Jamf", isActive: true } as MdmConnection;
  render(<LocaleProvider><CollectionsPanel connection={connection} onConnectionChanged={vi.fn()} /></LocaleProvider>);
  expect(await screen.findByRole("cell", { name: summary })).toBeTruthy();
  expect(screen.getByText(new Date(lastRunAt).toLocaleString(locale), { exact: false })).toBeTruthy();
  expect(screen.getByText(new Date(nextDueAt).toLocaleString(locale))).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: add }));
  expect(screen.getByText(help)).toBeTruthy();
});

const jamf = { id: 1, name: "Jamf", isActive: true } as MdmConnection;
const groups = { id: 7, name: "Groups", kind: "catalog", enabled: true, frequency: "hourly", quarantinedExtensionAttributes: [], sections: [] };

// What the server answers each kind of request with. A test changes one while the panel is up.
const down = () => { throw new ApiError(500, null); };
let answers: Record<"GET" | "PATCH" | "POST" | "DELETE", () => unknown>;
beforeEach(() => { answers = { GET: () => [groups], PATCH: () => groups, POST: () => ({ jobId: "job-1", started: true }), DELETE: () => undefined }; });

/** The header's language switch, as far as the panel can tell. */
function Deutsch() {
  const { setLocale } = useLocale();
  return <button onClick={() => setLocale("de")}>Deutsch</button>;
}
async function open(locale: "en" | "de" = "en") {
  localStorage.setItem("locale", locale);
  vi.mocked(apiRequest).mockImplementation(async (_path, options) => answers[(options?.method ?? "GET") as keyof typeof answers]());
  render(<LocaleProvider><Deutsch /><CollectionsPanel connection={jamf} onConnectionChanged={vi.fn()} /></LocaleProvider>);
  await settle();
}
const press = async (name: string) => { fireEvent.click(screen.getByRole("button", { name })); await settle(); };
const alerts = () => screen.queryAllByRole("alert").map((line) => line.textContent);
const { collections: words } = en;

it.each([["en", en], ["de", de]] as const)("does not call a list it could not read empty in %s", async (locale, t) => {
  answers.GET = down;
  await open(locale);
  expect.soft(unhandled).toEqual([]);
  expect.soft(screen.queryByText(t.collections.empty)).toBeNull();
  expect.soft(alerts()).toEqual([t.collections.errorLoading]);
});

it("calls a list it read empty, with no alert", async () => {
  answers.GET = () => [];
  await open();
  expect(screen.getByText(words.empty)).toBeTruthy();
  expect(alerts()).toEqual([]);
});

it("words a failed read in the language switched to, without reading again", async () => {
  answers.GET = down;
  await open();
  const reads = vi.mocked(apiRequest).mock.calls.length;
  await press("Deutsch");
  expect(alerts()).toEqual([de.collections.errorLoading]);
  expect(apiRequest).toHaveBeenCalledTimes(reads);
});

it("keeps the rows when a re-read fails, says the list was not refreshed, and takes that back when the next one works", async () => {
  await open();
  answers.GET = down;
  await press(words.disable);
  expect(unhandled).toEqual([]);
  expect(alerts()).toEqual([words.errorRefreshing]);
  expect(screen.getByText("Groups")).toBeTruthy();
  answers.GET = () => [{ ...groups, enabled: false }];
  expect(screen.getByRole<HTMLButtonElement>("button", { name: words.disable }).disabled).toBe(true);
  await press(words.retry);
  expect(patches()).toHaveLength(1);
  expect(alerts()).toEqual([]);
  expect(screen.getByRole("button", { name: words.enable })).toBeTruthy();
});

it("takes a failed read back when the poll after Run now reads the list, and not before", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  await open();
  answers.GET = down;
  await press(words.disable);
  await press(words.runNow);
  expect(alerts()).toEqual([words.errorRefreshing]);
  answers.GET = () => [{ ...groups, name: "Groups, read again" }];
  vi.advanceTimersByTime(3000);
  await settle();
  expect(screen.getByText("Groups, read again")).toBeTruthy();
  expect(alerts()).toEqual([]);
});

it.each([
  ["with the server's sentence when it sent one", new ApiError(404, "Collection not found"), "Collection not found"],
  ["with its own when it did not", new ApiError(500, null), words.errorDeleting],
  ["with its own when no answer came", new TypeError("Failed to fetch"), words.errorDeleting]
])("says a collection was not deleted, %s", async (_what, refusal, said) => {
  answers.DELETE = () => { throw refusal; };
  await open();
  await press(words.delete);
  await press(en.settings.confirm);
  expect(apiRequest).toHaveBeenCalledWith("/mdm/collections/7", { method: "DELETE" });
  expect.soft(unhandled).toEqual([]);
  expect.soft(alerts()).toEqual([said]);
  // The question is still open. Answered again, by a server that deletes it, it leaves no refusal behind.
  answers.DELETE = () => undefined;
  answers.GET = () => [];
  await press(en.settings.confirm);
  expect(alerts()).toEqual([]);
  expect(screen.getByText(words.empty)).toBeTruthy();
});

it("says the list was not refreshed, never that the delete failed, when only the read after a delete fails", async () => {
  await open();
  await press(words.delete);
  answers.GET = down;
  await press(en.settings.confirm);
  expect(apiRequest).toHaveBeenCalledWith("/mdm/collections/7", { method: "DELETE" });
  expect(unhandled).toEqual([]);
  expect(alerts()).toEqual([words.errorRefreshing]);
  expect(screen.getByText("Groups")).toBeTruthy();
  expect(screen.queryByRole("button", { name: en.settings.confirm })).toBeNull();
});

const daily = { id: 7, name: "Daily", kind: "device_sweep", enabled: true, frequency: "daily", atHour: 3, atMinute: 15, timezone: "UTC", pageSize: 100, quarantinedExtensionAttributes: ["Badge"], sections: ["general"] };
const weekly = { ...daily, id: 8, name: "Weekly", enabled: false, selector: "general.site.name==HQ", timezone: "Europe/Berlin", frequency: "weekly", weekday: 4, atHour: 22, atMinute: 45, pageSize: 250, quarantinedExtensionAttributes: [], sections: ["hardware"] };
/** The Edit button of each row, in the rows' order. */
const edits = () => screen.getAllByRole<HTMLButtonElement>("button", { name: words.edit });
const pressEdit = async (at: number) => { fireEvent.click(edits()[at]); await settle(); };
const nameField = () => screen.getByLabelText<HTMLInputElement>(words.form.name);
const patches = () => vi.mocked(apiRequest).mock.calls.filter(([, options]) => options?.method === "PATCH");

// #1348: the form is about the row whose Edit was pressed, whatever it held before that.
it.each([
  ["another row's Edit", () => pressEdit(0)],
  ["a half-filled Add", () => press(words.add)]
])("Edit shows its own row after %s", async (_what, first) => {
  answers.GET = () => [daily, weekly];
  await open();
  await first();
  fireEvent.change(nameField(), { target: { value: "Typed before" } });
  await pressEdit(1);
  expect.soft(nameField().value).toBe("Weekly");
  await press(words.form.save);
  expect(vi.mocked(apiRequest).mock.calls.filter(([, options]) => options?.method === "POST")).toEqual([]);
  expect(patches()).toHaveLength(1);
  const [path, options] = patches()[0];
  expect(path).toBe("/mdm/collections/8");
  expect(options?.json).toMatchObject({
    name: "Weekly", kind: "device_sweep", enabled: false, sections: ["hardware"], selector: "general.site.name==HQ", pageSize: 250,
    quarantinedExtensionAttributes: [], frequency: "weekly", weekday: 4, atHour: 22, atMinute: 45, timezone: "Europe/Berlin"
  });
});

// The server and the list read a missing hour as midnight. Sent as another, a rename would move the schedule.
it.each([
  ["a daily one saved without an hour", { ...daily, atHour: null }, "", 0],
  ["an hourly one, which has none", { ...daily, frequency: "hourly", atHour: null }, "", null],
  ["an hourly one made daily", { ...daily, frequency: "hourly", atHour: null }, "daily", 1]
])("saves the hour of %s", async (_what, row, frequency, atHour) => {
  answers.GET = () => [row];
  await open();
  await pressEdit(0);
  fireEvent.change(nameField(), { target: { value: "Renamed" } });
  if (frequency) fireEvent.change(screen.getByLabelText(words.form.frequency), { target: { value: frequency } });
  await press(words.form.save);
  expect(patches()[0][1]?.json).toMatchObject({ name: "Renamed", atHour });
});

// While a save is on its way no other form can take its place: a late one would close that form over what was
// typed in it, and a refused one would have nowhere to say so.
it.each([
  ["an edit", "saved"], ["an edit", "refused"], ["an add", "saved"], ["an add", "refused"]
])("holds Edit and Cancel until %s is %s", async (what, how) => {
  answers.GET = () => [daily, weekly];
  await open();
  await (what === "an add" ? press(words.add) : pressEdit(0));
  fireEvent.change(nameField(), { target: { value: "Typed name" } });
  let answer = () => {};
  answers.PATCH = answers.POST = () => new Promise((resolve, reject) => {
    answer = () => (how === "saved" ? resolve(daily) : reject(new ApiError(409, "That name is taken")));
  });
  await press(words.form.save);
  const cancel = () => screen.queryByRole<HTMLButtonElement>("button", { name: words.form.cancel });
  expect([...edits(), cancel()!].map((each) => each.disabled)).toEqual([true, true, true]);
  answer();
  await settle();
  expect(edits().map((each) => each.disabled)).toEqual([false, false]);
  expect(screen.queryByText("That name is taken") !== null).toBe(how === "refused");
  expect(cancel()?.disabled).toBe(how === "refused" ? false : undefined);
});

it.each(["success", "failure"])("holds Edit through the read after saving a collection (%s)", async (outcome) => {
  await open();
  await pressEdit(0);
  fireEvent.change(nameField(), { target: { value: "Saved" } });
  let answer = () => {};
  answers.GET = () => new Promise((resolve, reject) => {
    answer = () => outcome === "success" ? resolve([{ ...groups, name: "Saved" }]) : reject(new Error("offline"));
  });
  await press(words.form.save);
  expect(edits()[0].disabled).toBe(true);
  answer();
  await settle();
  if (outcome === "success") {
    await pressEdit(0);
    expect(nameField().value).toBe("Saved");
  } else {
    expect(edits()[0].disabled).toBe(true);
    expect(alerts()).toEqual([words.errorRefreshing]);
  }
});

it("a collection poll from before a save cannot put the old row back", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  await open();
  await press(words.runNow);
  await pressEdit(0);
  fireEvent.change(nameField(), { target: { value: "Saved" } });
  let late = () => {};
  answers.GET = () => new Promise((resolve) => { late = () => resolve([groups]); });
  vi.advanceTimersByTime(3000);
  await settle();
  answers.GET = () => [{ ...groups, name: "Saved" }];
  await press(words.form.save);
  late();
  await settle();
  await pressEdit(0);
  expect(nameField().value).toBe("Saved");
});

it("deleting the collection being edited closes its form", async () => {
  await open();
  await pressEdit(0);
  await press(words.delete);
  answers.GET = () => [];
  await press(en.settings.confirm);
  expect(screen.queryByLabelText(words.form.name)).toBeNull();
  expect(screen.getByRole("button", { name: words.add })).toBeTruthy();
});

it("keeps unsaved text when a poll reports the collection was deleted elsewhere", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  await open();
  await press(words.runNow);
  await pressEdit(0);
  fireEvent.change(nameField(), { target: { value: "Draft" } });
  answers.GET = () => [];
  vi.advanceTimersByTime(3000);
  await settle();
  expect(nameField().value).toBe("Draft");
  const save = screen.getByRole<HTMLButtonElement>("button", { name: words.form.save });
  expect(save.disabled).toBe(true);
  expect(alerts()).toEqual([words.collectionDeleted("Groups")]);
  fireEvent.submit(save.form!);
  expect(patches()).toEqual([]);
  expect(vi.mocked(apiRequest).mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});

it.each([["en", en], ["de", de]] as const)("blocks Add and Edit when Jamf sections cannot be read in %s", async (locale, t) => {
  const c = t.collections;
  answers.GET = () => [daily];
  await open(locale);
  answers.GET = down;
  for (const action of [c.add, c.edit]) {
    await press(action);
    const save = screen.getByRole<HTMLButtonElement>("button", { name: c.form.save });
    expect(save.disabled).toBe(true);
    expect(alerts()).toEqual([c.sectionsFailed]);
    fireEvent.submit(save.form!);
    await press(c.form.cancel);
  }
  expect(vi.mocked(apiRequest).mock.calls.every(([, options]) => !options?.method)).toBe(true);
  answers.GET = () => [];
  await press(c.add);
  expect(alerts()).toEqual([]);
  expect(screen.getByText(c.noSections)).toBeTruthy();
});

it("a pending section read blocks a device sweep but leaves the group catalog available", async () => {
  await open();
  answers.GET = () => new Promise(() => {});
  await press(words.add);
  const save = screen.getByRole<HTMLButtonElement>("button", { name: words.form.save });
  expect(save.disabled).toBe(true);
  fireEvent.change(screen.getByRole("combobox", { name: /^Kind/ }), { target: { value: "catalog" } });
  expect(save.disabled).toBe(false);
});

it("does not open a collection's old enabled value during its toggle, even when another action finishes first", async () => {
  const other = { ...groups, id: 8, name: "Other" };
  answers.GET = () => [groups, other];
  await open();
  let answer = () => {};
  answers.PATCH = () => new Promise(resolve => { answer = () => resolve({ ...groups, enabled: false }); });
  fireEvent.click(screen.getAllByRole("button", { name: words.disable })[0]);
  expect(edits()[0].disabled).toBe(true);
  fireEvent.click(screen.getAllByRole("button", { name: words.runNow })[1]);
  await settle();
  expect(edits()[0].disabled).toBe(true);
  await pressEdit(0);
  expect(screen.queryByLabelText(words.form.name)).toBeNull();
  answers.GET = () => [{ ...groups, enabled: false }, other];
  answer();
  await settle();
  await pressEdit(0);
  expect(screen.getByRole<HTMLInputElement>("checkbox", { name: words.form.enabled }).checked).toBe(false);
  const enable = () => screen.getByRole<HTMLButtonElement>("button", { name: words.enable });
  expect(enable().disabled).toBe(true);
  fireEvent.click(enable());
  expect(patches()).toHaveLength(1);
  await press(words.form.cancel);
  expect(enable().disabled).toBe(false);
});
