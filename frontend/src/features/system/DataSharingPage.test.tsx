// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { DataSharingPage } from "./DataSharingPage";
import { useIntelligenceStore } from "./intelligenceStore";

// Nothing is sent: the read and the send are stubbed, and the send answers with the row a real one would write.
const skippedAt = "2026-10-12T16:30:00Z", occurredAt = "2026-10-13T09:15:00Z";
const settings = { tier: "keys", submissionUuid: "u", excludeGlobs: [], envDisabled: false, lastExchangeAt: skippedAt,
  lastExchangeOutcome: "skipped_env", lastExchangeRevealsShed: false, lastExchangeError: null, aiInference: false };
vi.mock("./api", async original => ({ ...await original<object>(), getDataSharing: async () => settings,
  getExclusionCandidates: () => new Promise(() => undefined), getExclusionRankingStatus: () => new Promise(() => undefined),
  sendExchangeNow: async () => ({ settings: { ...settings, lastExchangeAt: occurredAt, lastExchangeOutcome: "sent" },
    exchange: { occurredAt, outcome: "sent", endpoint: "https://api.example/exchange", revealsShed: false, error: null } }) }));
vi.mock("./PromotedApps", () => ({ PromotedApps: () => null }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
// The three panels of Intelligence Access read routes of their own. Here each stands in with its name.
vi.mock("./IntelligenceAccess", () => ({ IntelligenceAccess: () => <p>paid panel</p> }));
vi.mock("./ContributionReceipt", () => ({ ContributionReceipt: () => <p>receipt panel</p> }));
vi.mock("@/features/submissions/SubmissionCases", () => ({ SubmissionCases: () => <p>case list</p> }));
afterEach(() => {
  cleanup();
  localStorage.removeItem("locale");
  useIntelligenceStore.getState().forget();
});

it.each([["en", en], ["de", de]] as const)("dates a skipped exchange, a sent one and the last exchange in %s", async (locale, t) => {
  localStorage.setItem("locale", locale);
  const words = t.system.sharing, when = (iso: string) => new Date(iso).toLocaleString(locale);
  render(<MemoryRouter><LocaleProvider><DataSharingPage /></LocaleProvider></MemoryRouter>);
  expect(await screen.findByText(words.skippedEnv(when(skippedAt)), { exact: false })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: words.sendButton }));
  expect(await screen.findByText(words.resultSent(when(occurredAt), "api.example"))).toBeTruthy();
  expect(screen.getByText(`${when(occurredAt)} (${words.outcomeSent})`, { exact: false })).toBeTruthy();
});

describe("Intelligence Access, the page's last section (#1396)", () => {
  const OFFERED = new Set(["intelligenceAccess"]);
  const shown = (at = "/settings/data-sharing") =>
    render(<MemoryRouter initialEntries={[at]}><LocaleProvider><DataSharingPage /></LocaleProvider></MemoryRouter>);
  const section = () => screen.queryByRole("heading", { name: en.nav.intelligenceAccess });

  it("is not drawn, and not pointed at, while it has nothing for this reader", async () => {
    shown();
    expect(await screen.findByRole("heading", { level: 1, name: en.nav.dataSharing })).toBeTruthy();
    expect(section()).toBeNull();
    expect(screen.queryByText("paid panel")).toBeNull();
    expect(screen.queryByRole("link", { name: en.nav.intelligenceAccess })).toBeNull();
  });

  it.each([
    ["the paid preview", { enabled: true, receipts: false }, "paid"],
    ["contribution receipts", { enabled: false, receipts: true }, "receipts"],
    ["both", { enabled: true, receipts: true }, "both"]
  ] as const)("is drawn under the page's heading with %s on, after everything about sharing, and the page points down at it", async (_name, routes, pointer) => {
    useIntelligenceStore.setState({ ...routes, answering: OFFERED });
    shown();
    await screen.findByRole("heading", { level: 1, name: en.nav.dataSharing });
    // One level under the page's own heading, with the id its old address names.
    const heading = section();
    expect([heading?.tagName, heading?.id]).toEqual(["H2", "intelligence-access"]);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    // Its panels follow it, and it follows the page's last sharing card.
    const order = [en.system.sharing.logHeading, en.nav.intelligenceAccess].map((name) => screen.getByRole("heading", { name }));
    expect(order[0].compareDocumentPosition(order[1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    for (const panel of ["paid panel", "receipt panel", "case list"]) {
      expect(heading!.compareDocumentPosition(screen.getByText(panel)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    expect(screen.getByText(en.intelligence.pointer[pointer], { exact: false })).toBeTruthy();
    expect(screen.getByRole("link", { name: en.nav.intelligenceAccess }).getAttribute("href")).toBe("/settings/data-sharing#intelligence-access");
  });

  it("is drawn for a case left to withdraw alone, with no pointer: cases are no part of sharing", async () => {
    useIntelligenceStore.setState({ enabled: false, receipts: false, answering: OFFERED });
    shown();
    await screen.findByRole("heading", { level: 1, name: en.nav.dataSharing });
    expect(section()).toBeTruthy();
    expect(screen.getByText("case list")).toBeTruthy();
    expect(screen.queryByRole("link", { name: en.nav.intelligenceAccess })).toBeNull();
  });

  it("an address that names the section puts the keyboard on its heading and brings it into view, once the page has drawn it", async () => {
    const broughtIntoView: string[] = [];
    Element.prototype.scrollIntoView = function (this: Element) { broughtIntoView.push(this.id); };
    useIntelligenceStore.setState({ enabled: true, answering: OFFERED });
    shown("/settings/data-sharing#intelligence-access");
    await screen.findByRole("heading", { level: 1, name: en.nav.dataSharing });
    expect(document.activeElement).toBe(section());
    expect(broughtIntoView).toEqual(["intelligence-access"]);
  });

  it("an address that names the section draws it whatever the store says, as the section's own address always opened its page", async () => {
    const broughtIntoView: string[] = [];
    Element.prototype.scrollIntoView = function (this: Element) { broughtIntoView.push(this.id); };
    // Nothing is offered and no case can be withdrawn: the page alone would leave the section out.
    shown("/settings/data-sharing#intelligence-access");
    await screen.findByRole("heading", { level: 1, name: en.nav.dataSharing });
    expect(document.activeElement).toBe(section());
    expect(screen.getByText("case list")).toBeTruthy();
    expect(broughtIntoView).toEqual(["intelligence-access"]);
    // Nothing at the top points at it: neither route is on.
    expect(screen.queryByRole("link", { name: en.nav.intelligenceAccess })).toBeNull();
  });

  it("an address that names another part of the page does not draw it", async () => {
    shown("/settings/data-sharing#something-else");
    await screen.findByRole("heading", { level: 1, name: en.nav.dataSharing });
    expect(section()).toBeNull();
  });

  it("says in German that the section is on this page", async () => {
    localStorage.setItem("locale", "de");
    useIntelligenceStore.setState({ enabled: true, receipts: true, answering: OFFERED });
    shown();
    await screen.findByRole("heading", { level: 1, name: de.nav.dataSharing });
    expect(screen.getByText(de.intelligence.pointer.both, { exact: false })).toBeTruthy();
    expect(de.intelligence.pointer.both).toContain("auf dieser Seite");
    expect(screen.getByRole("heading", { level: 2, name: de.nav.intelligenceAccess })).toBeTruthy();
  });
});
