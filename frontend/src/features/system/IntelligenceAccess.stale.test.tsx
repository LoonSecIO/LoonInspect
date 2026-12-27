// @vitest-environment jsdom
/** The paid access panel under the sharing controls (#1396): it reads its status again when the page says
 *  that something outside it may have changed what it shows, keeps what is typed in it, and never puts an
 *  older answer over a newer one. A read waits for an operation that is out, and neither loses the other's
 *  answer or its failure. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { de } from "@/i18n/de";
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
let waiting: Array<{ path: string; answer: (value: unknown) => void; refuse: (why: unknown) => void }>;
const asked = () => request.mock.calls.map(call => `${(call[1] as { method?: string } | undefined)?.method ?? "GET"} ${call[0]}`);
const answer = (index: number, value: unknown) => act(async () => { waiting[index].answer(value); await Promise.resolve(); });
const refuse = (index: number, why: unknown) => act(async () => { waiting[index].refuse(why); await Promise.resolve(); });
const alerts = () => screen.queryAllByRole("alert").map(each => each.textContent);
const typed = (value: string) => fireEvent.change(screen.getByLabelText(en.intelligence.activation), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const corpus = () => screen.getByText(en.intelligence.selected).nextElementSibling?.textContent;

beforeEach(() => {
  waiting = [];
  request.mockReset();
  request.mockImplementation((path: string) => new Promise((resolve, reject) => waiting.push({ path, answer: resolve, refuse: reject })));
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

  it("waits for an operation that is out: the read the page asks for is made once the operation has answered, and that answer is shown first", async () => {
    const panel = render(<IntelligenceAccess canWrite stale={0} />);
    await answer(0, status("release-1"));
    // Send now is still out above when Activate is pressed here, and then it lands.
    typed("one-time");
    press(en.intelligence.activate);
    panel.rerender(<IntelligenceAccess canWrite stale={1} />);
    // No read yet: asked now, it could be answered from before the activation and be taken for the newer.
    expect(asked()).toEqual(["GET /system/intelligence", "POST /system/intelligence/activate"]);
    await answer(1, status("release-activated"));
    expect(corpus()).toBe("release-activated");
    // Now the read the exchange called for, and what it says is the newest.
    expect(asked()).toEqual(["GET /system/intelligence", "POST /system/intelligence/activate", "GET /system/intelligence"]);
    await answer(2, status("release-2"));
    expect(corpus()).toBe("release-2");
    expect(alerts()).toEqual([]);
  });

  it("keeps an operation's refusal through the read that follows it", async () => {
    const said = "The activation secret was not accepted. Request a new one from support.";
    const panel = render(<IntelligenceAccess canWrite stale={0} />);
    await answer(0, status("release-1"));
    typed("one-time");
    press(en.intelligence.activate);
    panel.rerender(<IntelligenceAccess canWrite stale={1} />);
    await refuse(1, new ApiError(400, said));
    expect(alerts()).toEqual([said]);
    // The read still happens, shows the corpus the exchange selected, and says nothing about the refusal.
    expect(asked()).toEqual(["GET /system/intelligence", "POST /system/intelligence/activate", "GET /system/intelligence"]);
    await answer(2, status("release-2"));
    expect(corpus()).toBe("release-2");
    expect(alerts()).toEqual([said]);
    // The next operation is what clears it.
    press(en.intelligence.refreshNow);
    expect(alerts()).toEqual([]);
  });

  it("makes no read after an operation that none was asked for during", async () => {
    render(<IntelligenceAccess canWrite stale={0} />);
    await answer(0, status("release-1"));
    press(en.intelligence.refreshNow);
    await answer(1, status("release-2"));
    expect(asked()).toEqual(["GET /system/intelligence", "POST /system/intelligence/refresh"]);
    expect(corpus()).toBe("release-2");
  });

  it("takes back a read that failed once a later read succeeds: before the panel was ever drawn, and beside a status already shown", async () => {
    const panel = render(<IntelligenceAccess canWrite stale={0} />);
    await refuse(0, new Error("503"));
    expect(alerts()).toEqual([en.intelligence.loadFailed]);
    expect(screen.queryByText(en.intelligence.selected)).toBeNull();
    panel.rerender(<IntelligenceAccess canWrite stale={1} />);
    await answer(1, status("release-1"));
    expect(corpus()).toBe("release-1");
    expect(alerts()).toEqual([]);
    // A later read fails: the status already shown stays, under a sentence that says it is the last
    // one read and may be out of date. It is not the sentence for a panel that never read anything.
    panel.rerender(<IntelligenceAccess canWrite stale={2} />);
    await refuse(2, new Error("503"));
    expect(corpus()).toBe("release-1");
    expect(alerts()).toEqual([en.intelligence.statusNotRefreshed]);
    expect(en.intelligence.statusNotRefreshed).toContain("may be out of date");
    expect(de.intelligence.statusNotRefreshed).toContain("kann veraltet sein");
    // And the next one that succeeds takes the sentence away.
    panel.rerender(<IntelligenceAccess canWrite stale={3} />);
    await answer(3, status("release-2"));
    expect(corpus()).toBe("release-2");
    expect(alerts()).toEqual([]);
  });
});
