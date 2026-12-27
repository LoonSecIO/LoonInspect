// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { de } from "@/i18n/de";
import { ApiError } from "@/config/api";
import { createDestination, listDestinations, testDestination, updateDestination } from "./api";
import type { Destination } from "./types";
import { DestinationsPage } from "./DestinationsPage";

// Read at noon UTC with a 30-day retention, so the held events expire on 11 November in every zone.
const NOW = "2026-10-12T12:00:00Z", heldExpire = "2026-11-11T12:00:00Z", lastSuccessAt = "2026-10-12T09:30:00Z", oldestExpiresAt = "2026-11-19T12:00:00Z";
vi.mock("./api", () => ({
  createDestination: vi.fn(),
  updateDestination: vi.fn(),
  testDestination: vi.fn(),
  listDestinations: vi.fn(async () => [{ id: 1, name: "Splunk", type: "splunk_hec", url: "https://splunk.example", enabled: false, lastSuccessAt,
    lastFailureAt: null, lastError: null, pendingCount: 0, failedCount: 2, deadLetterOldestExpiresAt: oldestExpiresAt },
    { id: 2, name: "Warehouse", type: "generic_webhook", authType: "none", url: "https://warehouse.example", enabled: true, pendingCount: 0, failedCount: 0 }]),
  getOutbox: async () => ({ held: { events: 4, oldestAgeSeconds: 0, reason: "no_enabled_destination" }, pending: { deliveries: 0, oldestAgeSeconds: null },
    deadLettered: { deliveries: 0, oldestExpiresAt: null }, retention: { eventRetentionDays: 30, deadLetterRetentionDays: 30, nextPurgeAt: NOW } })
}));
const may = vi.hoisted(() => ({ write: false }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => may.write }));
beforeEach(() => {
  may.write = false;
  vi.clearAllMocks();
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(NOW) });
});
afterEach(() => { cleanup(); vi.useRealTimers(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("dates the last delivery, the dead-letter deadline and the held events' expiry in %s", async locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><DestinationsPage /></LocaleProvider>);
  expect(await screen.findByText(new Date(lastSuccessAt).toLocaleString(locale))).toBeTruthy();
  for (const day of [oldestExpiresAt, heldExpire])
    expect(await screen.findByText(new Date(day).toLocaleDateString(locale), { exact: false })).toBeTruthy();
});

it.each([
  ["edit", "saved"], ["edit", "refused"], ["add", "saved"], ["add", "refused"]
])("keeps the destination editor in place until its %s is %s", async (what, outcome) => {
  may.write = true;
  localStorage.setItem("locale", "en");
  HTMLElement.prototype.scrollIntoView = vi.fn();
  const t = en.destinations;
  const edits = () => screen.getAllByRole<HTMLButtonElement>("button", { name: t.edit });
  const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
  const name = () => screen.getByLabelText<HTMLInputElement>(t.name);
  let answer = () => {};
  const held = () => new Promise<Destination>((resolve, reject) => {
    answer = () => outcome === "saved" ? resolve({} as Destination) : reject(new ApiError(409, "Name already taken"));
  });
  vi.mocked(what === "edit" ? updateDestination : createDestination).mockImplementationOnce(held);
  render(<LocaleProvider><DestinationsPage /></LocaleProvider>);
  await screen.findByText("Warehouse");
  fireEvent.click(what === "edit" ? edits()[0] : button(t.add));
  fireEvent.change(name(), { target: { value: "Draft" } });
  if (what === "add") fireEvent.change(screen.getByLabelText(t.url), { target: { value: "https://draft.example" } });
  fireEvent.click(button(t.save));
  expect([...edits(), button(t.cancel), name()].map((element) => element.disabled)).toEqual([true, true, true, true]);
  fireEvent.click(edits()[1]);
  await act(async () => answer());
  if (outcome === "refused") {
    expect(name().value).toBe("Draft");
    expect(screen.getByRole("alert").textContent).toBe("Name already taken");
  } else {
    expect(screen.queryByLabelText(t.name)).toBeNull();
  }
  fireEvent.click(edits()[1]);
  expect(name().value).toBe("Warehouse");
  expect(screen.queryByRole("alert")).toBeNull();
});

const t = en.destinations;
const edits = () => screen.getAllByRole<HTMLButtonElement>("button", { name: t.edit });
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const enabled = () => screen.getByRole<HTMLInputElement>("checkbox", { name: t.enabled });
const warehouse = { id: 2, name: "Updated", type: "generic_webhook", authType: "none", url: "https://new.example", enabled: false } as Destination;

async function open() {
  may.write = true;
  localStorage.setItem("locale", "en");
  HTMLElement.prototype.scrollIntoView = vi.fn();
  render(<LocaleProvider><DestinationsPage /></LocaleProvider>);
  await screen.findByText("Warehouse");
}

it.each([["en", en], ["de", de]] as const)("distinguishes a failed destinations read from no destinations in %s", async (locale, words) => {
  may.write = true;
  localStorage.setItem("locale", locale);
  vi.mocked(listDestinations).mockRejectedValueOnce(new Error("offline"));
  render(<LocaleProvider><DestinationsPage /></LocaleProvider>);
  expect((await screen.findByRole("alert")).textContent).toBe(words.destinations.errorLoading);
  expect(screen.queryByText(words.destinations.empty)).toBeNull();
  expect(button(words.destinations.add).disabled).toBe(true);
  fireEvent.click(button(words.destinations.retry));
  expect(await screen.findByText("Warehouse")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("keeps stale destinations locked until a successful read after saving", async () => {
  await open();
  fireEvent.click(edits()[1]);
  fireEvent.click(enabled());
  vi.mocked(updateDestination).mockResolvedValueOnce(warehouse);
  vi.mocked(listDestinations).mockRejectedValueOnce(new ApiError(503, "Stored secrets could not be read."));
  fireEvent.click(button(t.save));
  expect((await screen.findByRole("alert")).textContent).toBe("Stored secrets could not be read.");
  expect(edits()[1].disabled).toBe(true);
  expect(button(t.disable).disabled).toBe(true);
  fireEvent.click(edits()[1]);
  expect(screen.queryByLabelText(t.name)).toBeNull();
  expect(screen.getByRole("alert")).toBeTruthy();
  vi.mocked(listDestinations).mockResolvedValueOnce([warehouse]);
  fireEvent.click(button(t.retry));
  await screen.findByText(warehouse.name);
  expect(screen.queryByRole("alert")).toBeNull();
  fireEvent.click(edits()[0]);
  expect(enabled().checked).toBe(false);
  expect(screen.getByLabelText<HTMLInputElement>(t.url).value).toBe(warehouse.url);
});

it.each(["success", "failure"])("ignores a late destination read after a more recent save (%s)", async outcome => {
  await open();
  fireEvent.click(edits()[1]);
  fireEvent.change(screen.getByLabelText(t.name), { target: { value: warehouse.name } });
  let answer = () => {};
  vi.mocked(testDestination).mockResolvedValueOnce({ ok: true, detail: "", statusCode: 202 });
  vi.mocked(listDestinations).mockImplementationOnce(() => new Promise((resolve, reject) => {
    answer = () => outcome === "success" ? resolve([{ ...warehouse, name: "Old" }]) : reject(new Error("offline"));
  })).mockResolvedValueOnce([warehouse]);
  vi.mocked(updateDestination).mockResolvedValueOnce(warehouse);
  fireEvent.click(screen.getAllByRole("button", { name: t.test })[0]);
  await screen.findByText(t.loading);
  expect(edits().every(edit => edit.disabled)).toBe(true);
  fireEvent.click(button(t.save));
  await screen.findByText(warehouse.name);
  await act(async () => answer());
  expect(screen.queryByRole("alert")).toBeNull();
  fireEvent.click(edits()[0]);
  expect(screen.getByLabelText<HTMLInputElement>(t.name).value).toBe(warehouse.name);
});

it("locks the destination being toggled even while a different action finishes", async () => {
  await open();
  let answer = () => {};
  vi.mocked(updateDestination).mockImplementationOnce(() => new Promise(resolve => { answer = () => resolve(warehouse); }));
  fireEvent.click(button(t.disable));
  expect(edits()[1].disabled).toBe(true);
  vi.mocked(testDestination).mockResolvedValueOnce({ ok: true, detail: "", statusCode: 202 });
  fireEvent.click(screen.getAllByRole("button", { name: t.test })[0]);
  await screen.findByText(t.testDelivered);
  expect(edits()[1].disabled).toBe(true);
  vi.mocked(listDestinations).mockResolvedValueOnce([warehouse]);
  await act(async () => answer());
  fireEvent.click(edits()[0]);
  expect(enabled().checked).toBe(false);
  expect(button(t.enable).disabled).toBe(true);
  expect(button(t.delete).disabled).toBe(true);
  fireEvent.click(button(t.cancel));
  expect(button(t.enable).disabled).toBe(false);
});
