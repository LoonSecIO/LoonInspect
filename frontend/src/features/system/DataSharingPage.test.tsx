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
// What the page's read of the sharing status answers: the status above with these fields over it, or a failure.
const sharingRead = vi.hoisted(() => ({ over: {} as Record<string, unknown>, fails: false }));
vi.mock("./api", async original => ({ ...await original<object>(),
  getDataSharing: async () => { if (sharingRead.fails) throw new Error("503"); return { ...settings, ...sharingRead.over }; },
  getExclusionCandidates: () => new Promise(() => undefined), getExclusionRankingStatus: () => new Promise(() => undefined),
  sendExchangeNow: async () => ({ settings: { ...settings, lastExchangeAt: occurredAt, lastExchangeOutcome: "sent" },
    exchange: { occurredAt, outcome: "sent", endpoint: "https://api.example/exchange", revealsShed: false, error: null } }) }));
vi.mock("./PromotedApps", () => ({ PromotedApps: () => null }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
// The three panels of Intelligence Access read routes of their own. Here each stands in with its name.
vi.mock("./IntelligenceAccess", () => ({ IntelligenceAccess: () => <p>paid panel</p> }));
// The receipt panel says what it was handed: the page's own sharing status, by its last exchange, or nothing.
vi.mock("./ContributionReceipt", () => ({
  ContributionReceipt: ({ sharing }: { sharing?: { lastExchangeOutcome: string | null } | null }) =>
    <p data-testid="receipt">receipt panel: {sharing ? `the page's status, ${sharing.lastExchangeOutcome}` : "reads for itself"}</p>
}));
vi.mock("@/features/submissions/SubmissionCases", () => ({ SubmissionCases: () => <p>case list</p> }));
afterEach(() => {
  cleanup();
  localStorage.removeItem("locale");
  useIntelligenceStore.getState().forget();
  sharingRead.over = {};
  sharingRead.fails = false;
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
  /** The sharing status has been read and drawn: the page's last card of its own is there. */
  const loaded = () => screen.findByRole("heading", { name: en.system.sharing.logHeading });
  const receipt = { enabled: false, receiptPresent: false, state: "none", acceptedAt: null, updatesUntil: null, withdrawalRequestedAt: null,
    lastWithdrawalAttemptAt: null, withdrawnAt: null, lastRedeemedAt: null, retryAfter: null, error: null };

  it("is not drawn, and not pointed at, while it has nothing for this reader", async () => {
    shown();
    await loaded();
    expect(screen.getByRole("heading", { level: 1, name: en.nav.dataSharing })).toBeTruthy();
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
    await loaded();
    // One level under the page's own heading, with the id its old address names.
    const heading = section();
    expect([heading?.tagName, heading?.id]).toEqual(["H2", "intelligence-access"]);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    // Its panels follow it, and it follows the page's last sharing card.
    const order = [en.system.sharing.logHeading, en.nav.intelligenceAccess].map((name) => screen.getByRole("heading", { name }));
    expect(order[0].compareDocumentPosition(order[1]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    for (const panel of [screen.getByText("paid panel"), screen.getByTestId("receipt"), screen.getByText("case list")]) {
      expect(heading!.compareDocumentPosition(panel) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    expect(screen.getByText(en.intelligence.pointer[pointer], { exact: false })).toBeTruthy();
    expect(screen.getByRole("link", { name: en.nav.intelligenceAccess }).getAttribute("href")).toBe("/settings/data-sharing#intelligence-access");
  });

  it("is drawn for a case left to withdraw alone, with no pointer: cases are no part of sharing", async () => {
    useIntelligenceStore.setState({ enabled: false, receipts: false, answering: OFFERED });
    shown();
    await loaded();
    expect(section()).toBeTruthy();
    expect(screen.getByText("case list")).toBeTruthy();
    expect(screen.queryByRole("link", { name: en.nav.intelligenceAccess })).toBeNull();
  });

  it.each([
    ["a withdrawal that still waits", { ...receipt, state: "withdrawal_pending" }, true],
    ["a receipt still held", { ...receipt, receiptPresent: true, state: "contributing" }, true],
    ["neither", receipt, false],
    ["no word of a receipt at all", null, false]
  ])("with the receipt switches off and nothing listed, the sharing status holding %s decides whether it is drawn", async (_name, participation, expected) => {
    // The sentence that says uploads are held sends an operator to this section's Community contribution.
    sharingRead.over = { participation };
    shown();
    await loaded();
    expect(section() !== null).toBe(expected);
    expect(screen.queryByRole("link", { name: en.nav.intelligenceAccess })).toBeNull();
  });

  it("hands the receipt panel the sharing status the page holds, and the next one when the page's changes", async () => {
    useIntelligenceStore.setState({ enabled: false, receipts: true, answering: OFFERED });
    shown();
    await loaded();
    expect(screen.getByTestId("receipt").textContent).toBe("receipt panel: the page's status, skipped_env");
    // Send now changes the status the page holds. The panel under it shows that one, with no read of its own.
    fireEvent.click(screen.getByRole("button", { name: en.system.sharing.sendButton }));
    await screen.findByText(en.system.sharing.resultSent(new Date(occurredAt).toLocaleString("en"), "api.example"));
    expect(screen.getByTestId("receipt").textContent).toBe("receipt panel: the page's status, sent");
  });

  it.each([
    ["it is listed", "/settings/data-sharing", true],
    ["its address names it", "/settings/data-sharing#intelligence-access", false]
  ])("a sharing status that cannot be read does not take the section with it, where %s", async (_name, at, offered) => {
    sharingRead.fails = true;
    if (offered) useIntelligenceStore.setState({ enabled: true, answering: OFFERED });
    shown(at);
    // The page says its own read failed, under its own heading, and draws nothing of sharing.
    expect((await screen.findByRole("alert")).textContent).toBe(en.system.sharing.loadFailed);
    expect(screen.getByRole("heading", { level: 1, name: en.nav.dataSharing })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: en.system.sharing.logHeading })).toBeNull();
    // Paid access, the receipt and the case list are all still there, and the receipt reads for itself.
    expect(section()?.tagName).toBe("H2");
    expect(screen.getByText("paid panel")).toBeTruthy();
    expect(screen.getByText("case list")).toBeTruthy();
    expect(screen.getByTestId("receipt").textContent).toBe("receipt panel: reads for itself");
  });

  it("is there while the sharing status is still being read, so a slow read holds nothing back", () => {
    useIntelligenceStore.setState({ enabled: true, answering: OFFERED });
    shown();
    expect(screen.getByRole("status").textContent).toBe(en.auth.loading);
    expect(section()).toBeTruthy();
    expect(screen.getByTestId("receipt").textContent).toBe("receipt panel: reads for itself");
  });

  it("an address that names the section puts the keyboard on its heading and brings it into view", async () => {
    const broughtIntoView: string[] = [];
    Element.prototype.scrollIntoView = function (this: Element) { broughtIntoView.push(this.id); };
    useIntelligenceStore.setState({ enabled: true, answering: OFFERED });
    shown("/settings/data-sharing#intelligence-access");
    await loaded();
    expect(document.activeElement).toBe(section());
    // As the page opens, and again when the cards above it have been drawn. How often is the page's own
    // timing; that it was this heading, and nothing else, is what holds.
    expect(broughtIntoView.length).toBeGreaterThan(0);
    expect(new Set(broughtIntoView)).toEqual(new Set(["intelligence-access"]));
  });

  it("an address that names the section draws it whatever the store says, as the section's own address always opened its page", async () => {
    // Nothing is offered and no case can be withdrawn: the page alone would leave the section out.
    shown("/settings/data-sharing#intelligence-access");
    await loaded();
    expect(document.activeElement).toBe(section());
    expect(screen.getByText("case list")).toBeTruthy();
    // Nothing at the top points at it: neither route is on.
    expect(screen.queryByRole("link", { name: en.nav.intelligenceAccess })).toBeNull();
  });

  it("an address that names another part of the page does not draw it", async () => {
    shown("/settings/data-sharing#something-else");
    await loaded();
    expect(section()).toBeNull();
  });

  it("says in German that the section is on this page", async () => {
    localStorage.setItem("locale", "de");
    useIntelligenceStore.setState({ enabled: true, receipts: true, answering: OFFERED });
    shown();
    await screen.findByRole("heading", { name: de.system.sharing.logHeading });
    expect(screen.getByText(de.intelligence.pointer.both, { exact: false })).toBeTruthy();
    expect(de.intelligence.pointer.both).toContain("auf dieser Seite");
    expect(screen.getByRole("heading", { level: 2, name: de.nav.intelligenceAccess })).toBeTruthy();
  });
});
