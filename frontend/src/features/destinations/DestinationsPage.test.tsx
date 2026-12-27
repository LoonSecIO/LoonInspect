// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";
import { ApiError } from "@/config/api";
import { createDestination, updateDestination } from "./api";
import type { Destination } from "./types";
import { DestinationsPage } from "./DestinationsPage";

// Read at noon UTC with a 30-day retention, so the held events expire on 11 November in every zone.
const NOW = "2026-10-12T12:00:00Z", heldExpire = "2026-11-11T12:00:00Z", lastSuccessAt = "2026-10-12T09:30:00Z", oldestExpiresAt = "2026-11-19T12:00:00Z";
vi.mock("./api", () => ({
  createDestination: vi.fn(),
  updateDestination: vi.fn(),
  listDestinations: async () => [{ id: 1, name: "Splunk", type: "splunk_hec", url: "https://splunk.example", enabled: false, lastSuccessAt,
    lastFailureAt: null, lastError: null, pendingCount: 0, failedCount: 2, deadLetterOldestExpiresAt: oldestExpiresAt },
    { id: 2, name: "Warehouse", type: "generic_webhook", authType: "none", url: "https://warehouse.example", enabled: true, pendingCount: 0, failedCount: 0 }],
  getOutbox: async () => ({ held: { events: 4, oldestAgeSeconds: 0, reason: "no_enabled_destination" }, pending: { deliveries: 0, oldestAgeSeconds: null },
    deadLettered: { deliveries: 0, oldestExpiresAt: null }, retention: { eventRetentionDays: 30, deadLetterRetentionDays: 30, nextPurgeAt: NOW } })
}));
const may = vi.hoisted(() => ({ write: false }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => may.write }));
beforeEach(() => {
  may.write = false;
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
