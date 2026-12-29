// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import {
  InventorySummaryFields,
  InventorySummaryMetricsView,
  InventorySummarySettings,
} from "./InventorySummaries";
import {
  loadSummarySettings,
  saveSummarySettings,
} from "./inventorySummaryApi";
import type { SummaryMetrics } from "./inventorySummaryApi";
import { apiRequest } from "@/config/api";
import { en } from "@/i18n/en";
import { de } from "@/i18n/de";
import { LocaleProvider } from "@/i18n/LocaleContext";
vi.mock("@/config/api", () => ({ apiRequest: vi.fn(), setUnauthorizedHandler: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useHasPermission: () => true }));
afterEach(() => { cleanup(); vi.clearAllMocks(); localStorage.clear(); });
const options = {
  enabled: true,
  provider: "apple_fm" as const,
  preprompt: "<script>untrusted</script>",
  intervalSeconds: 2,
};
const empty: SummaryMetrics = {
  enabled: true,
  provider: "apple_fm",
  counts: {},
  attempts: 0,
  overloadJobs: 0,
  averageLatencyMs: null,
  dropRate: null,
  successRate: null,
  oldestQueuedAt: null,
  asOf: "2026-09-19T12:00:00Z",
  reasons: [],
};
describe("inventory summary presentation and API", () => {
  it("only offers Automatic with two eligible services and keeps manual settings on save", async () => {
    const manual = { ...options, provider: "openai_compatible", automatic: false };
    vi.mocked(apiRequest)
      .mockResolvedValueOnce({ ...manual, eligibleServices: ["apple_fm"] })
      .mockResolvedValueOnce({ ...manual, eligibleServices: ["apple_fm", "openai_compatible"] })
      .mockResolvedValueOnce({ ...manual, automatic: true, eligibleServices: ["apple_fm"] });
    const page = () => <LocaleProvider>
      <InventorySummarySettings saved={{}} offered={["apple_fm", "openai_compatible"]} openConnection={() => {}} />
    </LocaleProvider>;
    const { rerender } = render(page());
    const select = await screen.findByRole("combobox") as HTMLSelectElement;
    expect(screen.queryByRole("option", { name: "Automatic" })).toBeNull();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Shorter" } });
    rerender(page());
    expect(await screen.findByRole("option", { name: "Automatic" })).toBeTruthy();
    expect(select.value).toBe("openai_compatible");
    fireEvent.change(select, { target: { value: "automatic" } });
    expect(screen.getByText(/only this machine or your private network/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save inventory settings" }));
    expect(await screen.findByText(/Only Apple Foundation Models qualifies/)).toBeTruthy();
    expect(select.value).toBe("automatic");
    expect(apiRequest).toHaveBeenLastCalledWith("/inventory-summaries/settings", {
      method: "PUT", json: { ...manual, automatic: true, preprompt: "Shorter" },
    });
    fireEvent.change(select, { target: { value: "openai_compatible" } });
    expect(select.value).toBe("openai_compatible");
    expect(screen.queryByText(/only this machine/)).toBeNull();
    // The saved choice stays on offer with one service left, so a look at Manual can be undone.
    fireEvent.change(select, { target: { value: "automatic" } });
    expect(select.value).toBe("automatic");
  });
  it.each([["en", en], ["de", de]] as const)("with one eligible service, or none, the card says nothing of Automatic and adds nothing in its place, in %s (#1248)", async (locale, words) => {
    const copy = words.ai.inventorySummary;
    localStorage.setItem("locale", locale);
    for (const eligibleServices of [[], ["apple_fm"], ["openai_compatible"]]) {
      vi.mocked(apiRequest).mockResolvedValueOnce({ ...options, preprompt: "", automatic: false, eligibleServices, automaticBlockedBy: null });
      const saved = { apple_fm: { provider: "apple_fm" as const, hostReach: null, baseUrl: "http://a", model: "system", reasoningEffort: null, hasKey: false, updatedAt: null, updatedBy: null } };
      const { container } = render(<LocaleProvider>
        <InventorySummarySettings saved={saved} offered={["apple_fm", "openai_compatible"]} openConnection={() => {}} />
      </LocaleProvider>);
      await screen.findByRole("combobox");
      // The parts of 1.8's card, in its order.
      expect(container.textContent).toBe([
        copy.title, copy.description, copy.disclosure, copy.enable, copy.provider, "Apple Foundation Models", copy.compatible,
        copy.preference, "0", copy.preferenceHelp, copy.pause, copy.save,
      ].join(""));
      cleanup();
    }
  });
  it("tells the page that Automatic is offered, not offered, or could not be read and so may be saved (#1248)", async () => {
    const told = async (answer: Promise<unknown>) => {
      const onAutomatic = vi.fn();
      vi.mocked(apiRequest).mockReturnValueOnce(answer);
      render(<LocaleProvider><InventorySummarySettings saved={{}} offered={["apple_fm"]} openConnection={() => {}} onAutomatic={onAutomatic} /></LocaleProvider>);
      await act(async () => {});
      cleanup();
      return onAutomatic.mock.lastCall;
    };
    expect(await told(Promise.resolve({ ...options, eligibleServices: ["apple_fm"] }))).toEqual([false]);
    expect(await told(Promise.resolve({ ...options, eligibleServices: ["apple_fm", "openai_compatible"] }))).toEqual([true]);
    expect(await told(Promise.reject(new Error("down")))).toEqual([true]);
  });
  it("reads eligibility again when the Apple requirements pass, and drops a load error once a read succeeds", async () => {
    vi.mocked(apiRequest)
      .mockResolvedValueOnce({ ...options, eligibleServices: ["openai_compatible"] })
      .mockRejectedValueOnce(new Error("down"))
      .mockResolvedValueOnce({ ...options, eligibleServices: ["apple_fm", "openai_compatible"] });
    const saved = {};
    const page = (appleMet: boolean) => <LocaleProvider>
      <InventorySummarySettings saved={saved} offered={["apple_fm", "openai_compatible"]} openConnection={() => {}} appleMet={appleMet} />
    </LocaleProvider>;
    const { rerender } = render(page(false));
    await screen.findByRole("combobox");
    rerender(page(true));
    expect(await screen.findByText(/Could not load inventory summary settings/)).toBeTruthy();
    rerender(page(false));
    expect(await screen.findByRole("option", { name: "Automatic" })).toBeTruthy();
    expect(screen.queryByText(/Could not load inventory summary settings/)).toBeNull();
  });
  it("distinguishes withdrawn consent from an outage on refresh without discarding edits", async () => {
    const automatic = { ...options, automatic: true };
    vi.mocked(apiRequest)
      .mockResolvedValueOnce({ ...automatic, eligibleServices: ["apple_fm", "openai_compatible"] })
      .mockResolvedValueOnce({ ...automatic, eligibleServices: [], automaticBlockedBy: "consent_missing" })
      .mockResolvedValueOnce({ ...automatic, eligibleServices: [], automaticBlockedBy: null });
    const page = () => <LocaleProvider>
      <InventorySummarySettings saved={{}} offered={["apple_fm", "openai_compatible"]} openConnection={() => {}} />
    </LocaleProvider>;
    const { rerender } = render(page());
    const field = await screen.findByRole("textbox") as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: "Keep my edits" } });
    rerender(page());
    expect(await screen.findByText(/Inference consent is off/)).toBeTruthy();
    expect(screen.queryByText(/wait up to one hour/)).toBeNull();
    expect(field.value).toBe("Keep my edits");
    rerender(page());
    expect(await screen.findByText(/wait up to one hour/)).toBeTruthy();
    expect(screen.queryByText(/Inference consent is off/)).toBeNull();
  });
  it("explains both policy refusals in German and keeps them out of the save request", async () => {
    for (const automaticBlockedBy of ["ai_disabled", "consent_missing"] as const) {
      const value = { ...options, automatic: true, eligibleServices: [], automaticBlockedBy };
      const html = renderToStaticMarkup(
        <InventorySummaryFields value={value} saved={{}} offered={[]} openConnection={() => {}}
          copy={de.ai.inventorySummary} canWrite busy={false} setValue={() => {}} save={() => {}} />,
      );
      expect(html).toContain(automaticBlockedBy === "ai_disabled" ? "KI-Funktionen sind deaktiviert" : "Einwilligung zur Inferenz fehlt");
      expect(html).not.toContain("einer Stunde");
      vi.mocked(apiRequest).mockResolvedValueOnce(value);
      await saveSummarySettings(value);
      expect(apiRequest).toHaveBeenLastCalledWith("/inventory-summaries/settings", {
        method: "PUT", json: { ...options, automatic: true },
      });
    }
  });
  it("retains the German Automatic choice after all services are removed", () => {
    const html = renderToStaticMarkup(
      <InventorySummaryFields
        value={{ ...options, automatic: true, eligibleServices: [] }}
        saved={{}} offered={[]} openConnection={() => {}} copy={de.ai.inventorySummary}
        canWrite busy={false} setValue={() => {}} save={() => {}}
      />,
    );
    expect(html).toContain('value="automatic" selected="">Automatisch');
    expect(html).toContain("Kein gespeicherter Dienst");
    expect(html).not.toContain(de.ai.inventorySummary.providerNotOffered);
  });
  it("uses the shared client's relative path and saves the explicit provider", async () => {
    vi.mocked(apiRequest).mockResolvedValue(options);
    await loadSummarySettings();
    await saveSummarySettings(options);
    expect(apiRequest).toHaveBeenCalledWith("/inventory-summaries/settings");
    expect(apiRequest).toHaveBeenCalledWith("/inventory-summaries/settings", {
      method: "PUT",
      json: options,
    });
  });
  it.each([en, de])("explains read-only access and escapes customer text in both languages", ({ ai }) => {
    const html = renderToStaticMarkup(
      <InventorySummaryFields
        saved={{}}
        offered={["apple_fm", "openai_compatible"]}
        openConnection={() => {}}
        value={options}
        setValue={() => {}}
        canWrite={false}
        busy={false}
        save={() => {}}
        copy={ai.inventorySummary}
      />,
    );
    expect(html).toContain(ai.inventorySummary.readOnly);
    expect(html).toContain(ai === de.ai ? "Inventar-Zusammenfassungen aktivieren" : "Enable inventory summaries");
    expect(html).toContain('disabled=""');
    expect(html).toContain('maxLength="500"');
    expect(html).toContain('min="1"');
    expect(html).toContain('max="60"');
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
    expect(html).toContain('value="apple_fm" selected=""');
  });
  it("does not turn absent samples into successful percentages", () => {
    const html = renderToStaticMarkup(
      <InventorySummaryMetricsView
        value={empty}
        failed={false}
        copy={en.ai.inventorySummary}
        locale="en"
      />,
    );
    expect(html).toContain("Apple FM");
    expect(html).toContain("—");
    expect(html).not.toContain("0%");
  });
  it("hides stale values on failure and surfaces actionable failure reasons on success", () => {
    const value = {
      ...empty,
      successRate: 0.75,
      reasons: [{ reason: "expired", count: 2, nextCheck: "Check queue age." }],
    };
    const failed = renderToStaticMarkup(
      <InventorySummaryMetricsView
        value={value}
        failed={true}
        copy={de.ai.inventorySummary}
        locale="de"
      />,
    );
    expect(failed).toContain("nicht verfügbar");
    expect(failed).not.toContain("75");
    const good = renderToStaticMarkup(
      <InventorySummaryMetricsView
        value={value}
        failed={false}
        copy={en.ai.inventorySummary}
        locale="en"
      />,
    );
    expect(good).toContain("Check queue age.");
  });
});
