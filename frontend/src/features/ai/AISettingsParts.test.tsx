// @vitest-environment jsdom
/** Settings › AI names its parts, and a link that names one opens on it and stays there (#1248). API stubbed. */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useNavigate } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AISettingsPage } from "./AISettingsPage";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useAuthStore: () => null, useHasPermission: () => true }));
vi.mock("@/features/settings/flagStore", () => ({ useFeatureFlagStore: () => true }));
vi.mock("./AIActivityEntry", () => ({ AIActivityEntry: () => null }));

const PARTS = ["inventory-summaries", "explain-this", "ai-endpoint"];
/** jsdom lays nothing out. This records each heading brought to the top, and holds the page's observers. */
const brought: string[] = [];
let watching: (() => void)[] = [];
beforeEach(() => {
  brought.length = 0;
  watching = [];
  Element.prototype.scrollIntoView = function (this: Element, how) { brought.push(`${this.id} ${JSON.stringify(how)}`); };
  vi.stubGlobal("ResizeObserver", class {
    call: () => void;
    constructor(call: () => void) { this.call = call; }
    observe() { watching.push(this.call); this.call(); }
    disconnect() { watching = watching.filter(call => call !== this.call); }
  });
  vi.mocked(apiRequest).mockRejectedValue(new Error("nothing is read here"));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); localStorage.removeItem("locale"); });

function Go({ to }: { to: string }) {
  const navigate = useNavigate();
  return <button onClick={() => void navigate(to)}>go to {to}</button>;
}
async function open(address: string) {
  render(<MemoryRouter initialEntries={[address]}><LocaleProvider><AISettingsPage />{PARTS.map(id => <Go key={id} to={`#${id}`} />)}</LocaleProvider></MemoryRouter>);
  await act(async () => {});
}
const top = (id: string) => `${id} {"block":"start"}`;

it.each([["en", en], ["de", de]] as const)("lists its three parts at the top, each a link to a heading that is there, in %s", async (locale, words) => {
  localStorage.setItem("locale", locale);
  await open("/settings/ai");
  const links = within(screen.getByRole("navigation", { name: words.ai.onThisPage })).getAllByRole("link");
  const titles = [words.ai.inventorySummary.title, words.ai.explainSettings.title, words.ai.providersHeading];
  expect(links.map(link => link.textContent)).toEqual(titles);
  expect(links.map(link => document.getElementById(link.getAttribute("href")!.slice(1))?.textContent)).toEqual(titles);
  expect([brought, document.activeElement]).toEqual([[], document.body]); // An address that names no part moves nothing.
});

it.each([
  ["inventory-summaries", () => fireEvent.keyDown(document.activeElement!, { key: "Tab" })],
  ["explain-this", () => fireEvent.wheel(document.body)],
  ["ai-endpoint", () => fireEvent.pointerDown(document.body)]
] as const)("opens on %s, and brings it back when the cards above it fill in, until the person moves", async (id, move) => {
  await open(`/settings/ai#${id}`);
  expect(document.activeElement).toBe(document.getElementById(id));
  expect(brought).toEqual([top(id)]);
  watching.forEach(call => call());
  expect(brought).toEqual([top(id), top(id)]);
  move();
  expect(watching).toHaveLength(0);
});

it("lets go by itself, for a person whose screen reader moves without a key or a pointer", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  await open("/settings/ai#ai-endpoint");
  act(() => { vi.advanceTimersByTime(4999); });
  expect(watching).toHaveLength(1);
  act(() => { vi.advanceTimersByTime(1); });
  expect(watching).toHaveLength(0);
  vi.useRealTimers();
});

it("follows a link to another part, and lets go of the first", async () => {
  await open("/settings/ai#inventory-summaries");
  fireEvent.click(screen.getByRole("button", { name: "go to #ai-endpoint" }));
  expect(document.activeElement?.id).toBe("ai-endpoint");
  expect(brought).toEqual([top("inventory-summaries"), top("ai-endpoint")]);
  expect(watching).toHaveLength(1);
});
