// @vitest-environment jsdom
/** The paid access panel under the sharing controls (#1396): it reads its status again when the page says
 *  that something outside it may have changed what it shows, keeps what is typed in it, and never puts an
 *  older answer over a newer one. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { en } from "@/i18n/en";
import { IntelligenceAccess } from "./IntelligenceAccess";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/config/api", async original => ({ ...await original<object>(), apiRequest: request }));
vi.mock("@/i18n/LocaleContext", async () => {
  const { en: t } = await import("@/i18n/en");
  return { useLocale: () => ({ t, locale: "en" }) };
});

const status = (selectedCorpus: string) => ({ enabled: true, credentialPresent: true, state: "paid", updatesUntil: null, lastAttemptAt: null,
  lastRefreshAt: null, sourceAsOf: null, selectedCorpus, error: null });
/** Answers held until the test lets each go, in the order they were asked. */
let waiting: Array<{ path: string; answer: (value: unknown) => void }>;
const asked = () => request.mock.calls.map(call => `${(call[1] as { method?: string } | undefined)?.method ?? "GET"} ${call[0]}`);
const answer = (index: number, value: unknown) => act(async () => { waiting[index].answer(value); await Promise.resolve(); });
const corpus = () => screen.getByText(en.intelligence.selected).nextElementSibling?.textContent;

beforeEach(() => {
  waiting = [];
  request.mockReset();
  request.mockImplementation((path: string) => new Promise(resolve => waiting.push({ path, answer: resolve })));
});
afterEach(cleanup);

describe("the paid access panel on the Data sharing page", () => {
  it("reads its status once as a panel that is told nothing, however often it is drawn again", async () => {
    const panel = render(<IntelligenceAccess canWrite />);
    await answer(0, status("release-1"));
    panel.rerender(<IntelligenceAccess canWrite />);
    panel.rerender(<IntelligenceAccess canWrite stale={undefined} />);
    expect(asked()).toEqual(["GET /system/intelligence"]);
    expect(corpus()).toBe("release-1");
  });

  it("reads again when the page sends an exchange, which can select another corpus, and keeps what is typed in it", async () => {
    const panel = render(<IntelligenceAccess canWrite stale={0} />);
    await answer(0, status("release-1"));
    fireEvent.change(screen.getByLabelText(en.intelligence.activation), { target: { value: "half-typed" } });
    panel.rerender(<IntelligenceAccess canWrite stale={1} />);
    expect(asked()).toEqual(["GET /system/intelligence", "GET /system/intelligence"]);
    // The old status stays on show until the new one answers, and the field is not touched.
    expect(corpus()).toBe("release-1");
    await answer(1, status("release-2"));
    expect(corpus()).toBe("release-2");
    expect((screen.getByLabelText(en.intelligence.activation) as HTMLInputElement).value).toBe("half-typed");
  });

  it("keeps the newest answer: a read asked before an operation and answered after it does not put the older status back", async () => {
    const panel = render(<IntelligenceAccess canWrite stale={0} />);
    await answer(0, status("release-1"));
    panel.rerender(<IntelligenceAccess canWrite stale={1} />);
    fireEvent.click(screen.getByRole("button", { name: en.intelligence.refreshNow }));
    expect(asked()).toEqual(["GET /system/intelligence", "GET /system/intelligence", "POST /system/intelligence/refresh"]);
    await answer(2, status("release-3"));
    await answer(1, status("release-2"));
    expect(corpus()).toBe("release-3");
  });
});
