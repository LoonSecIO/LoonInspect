// @vitest-environment jsdom
/** The contribution receipt panel as the Data sharing page mounts it (#1396): one panel that stays on the page
 *  while the status handed to it changes, and that reads for itself only where the page has no status to hand
 *  it. The node lane (`ContributionReceipt.test.tsx`) pins the stateless view; this one runs the panel's effects. */
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { getDataSharing, type DataSharingSettings, type Participation, type SharingTier } from "@/features/system/api";
import { ContributionReceipt } from "@/features/system/ContributionReceipt";
import { en } from "@/i18n/en";

vi.mock("@/features/system/api", async (original) => ({ ...(await original<typeof import("@/features/system/api")>()), getDataSharing: vi.fn() }));
vi.mock("@/i18n/LocaleContext", async () => {
  const { en: t } = await import("@/i18n/en");
  return { useLocale: () => ({ t, locale: "en" }) };
});

const NOW = Date.parse("2026-09-27T12:00:00Z");
const at = (hours: number) => new Date(NOW + hours * 3_600_000).toISOString();
const when = (iso: string) => new Date(iso).toLocaleString("en", { dateStyle: "medium", timeStyle: "short" });
const NONE: Participation = { enabled: true, receiptPresent: false, state: "none", acceptedAt: null, updatesUntil: null,
  withdrawalRequestedAt: null, lastWithdrawalAttemptAt: null, withdrawnAt: null, lastRedeemedAt: null, retryAfter: null, error: null };
const HELD: Participation = { ...NONE, receiptPresent: true, state: "contributing", acceptedAt: at(-5), updatesUntil: at(1), retryAfter: at(0.5) };
const PENDING: Participation = { ...HELD, state: "withdrawal_pending", withdrawalRequestedAt: at(0) };
const status = (participation: Participation, tier: SharingTier = "keys"): DataSharingSettings => ({ tier, submissionUuid: "u", excludeGlobs: [],
  envDisabled: false, lastExchangeAt: null, lastExchangeOutcome: null, lastExchangeRevealsShed: false, lastExchangeError: null, aiInference: false, participation });
const words = en.intelligence.contribution;
/** The value beside one label in the panel's list, as a reader sees it. */
const row = (label: string) => screen.getByText(label, { selector: "dt" }).nextElementSibling?.textContent;
const read = vi.mocked(getDataSharing);

beforeEach(() => vi.setSystemTime(NOW));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.useRealTimers();
});

describe("one receipt panel, mounted once on the Data sharing page (#1396)", () => {
  it("shows each status the page hands it, from no receipt to contributing to a withdrawal that waits, and asks nothing itself", () => {
    const page = render(<ContributionReceipt sharing={status(NONE)} readAt={NOW} />);
    const panel = screen.getByRole("region", { name: words.title });
    expect(row(words.state)).toContain(words.states.none);
    expect(row(words.receipt)).toBe(words.notHeld);

    page.rerender(<ContributionReceipt sharing={status(HELD)} readAt={NOW} />);
    expect(row(words.state)).toContain(words.states.contributing);
    expect(row(words.receipt)).toBe(words.held);
    expect(row(words.nextFetch)).toBe(when(at(0.5)));

    page.rerender(<ContributionReceipt sharing={status(PENDING, "off")} readAt={NOW} />);
    expect(row(words.state)).toContain(words.states.withdrawal_pending);
    expect(row(words.state)).not.toContain(words.states.contributing);
    expect(row(words.nextFetch)).toBe(words.noneScheduled);
    expect(row(words.withdrawalRequested)).toBe(when(at(0)));
    // The same panel throughout, and no read of its own beside the page's.
    expect(screen.getByRole("region", { name: words.title })).toBe(panel);
    expect(read).not.toHaveBeenCalled();
  });

  it("judges each status at the moment the page read it: a receipt that ran out while the page was open stops reading as Contributing", () => {
    const page = render(<ContributionReceipt sharing={status(HELD)} readAt={NOW} />);
    expect(row(words.state)).toContain(words.states.contributing);
    // Two hours on, past the receipt's deadline, the page takes a new answer that stores the same receipt.
    vi.setSystemTime(NOW + 2 * 3_600_000);
    page.rerender(<ContributionReceipt sharing={status({ ...HELD })} readAt={NOW + 2 * 3_600_000} />);
    expect(row(words.state)).toContain(words.states.lapsed);
    expect(row(words.state)).not.toContain(words.states.contributing);
    expect(row(words.nextFetch)).toBe(words.noneScheduled);
  });

  it("with no time handed in, judges the status at the moment the panel was drawn", () => {
    render(<ContributionReceipt sharing={status({ ...HELD, updatesUntil: at(-1) })} />);
    expect(row(words.state)).toContain(words.states.lapsed);
  });
});

describe("the receipt panel where the page has no status to hand it (#1396)", () => {
  it.each([["none", undefined], ["a status that is null", null]])("reads once for itself with %s, and draws what it read", async (_name, handed) => {
    read.mockResolvedValue(status(HELD));
    const page = render(<ContributionReceipt sharing={handed} />);
    // Nothing is drawn while its read is out.
    expect(screen.queryByRole("region", { name: words.title })).toBeNull();
    await act(async () => { await Promise.resolve(); });
    expect(row(words.state)).toContain(words.states.contributing);
    page.rerender(<ContributionReceipt sharing={handed} />);
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("takes the page's status when one comes, over its own read, and reads no more", async () => {
    read.mockResolvedValue(status(HELD));
    const page = render(<ContributionReceipt />);
    await act(async () => { await Promise.resolve(); });
    expect(row(words.state)).toContain(words.states.contributing);
    page.rerender(<ContributionReceipt sharing={status(PENDING)} readAt={NOW} />);
    expect(row(words.state)).toContain(words.states.withdrawal_pending);
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("says its own read failed, in the server's words when it gave some", async () => {
    read.mockRejectedValue(new ApiError(403, "Insufficient permissions"));
    render(<ContributionReceipt />);
    await act(async () => { await Promise.resolve(); });
    expect(screen.getByRole("alert").textContent).toBe("Insufficient permissions");
  });
});
