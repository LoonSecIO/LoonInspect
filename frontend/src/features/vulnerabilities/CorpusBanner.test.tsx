// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useHasPermission } from "@/features/auth/store";
import { useIntelligenceStore } from "@/features/system/intelligenceStore";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { CorpusBanner } from "./AppAssessment";

vi.mock("@/features/auth/store", () => ({ useHasPermission: vi.fn() }));
afterEach(() => { cleanup(); useIntelligenceStore.setState({ enabled: false, receipts: false }); });

describe.each([en, de])("vulnerability access guidance", t => {
  const locale = t === de ? "de" : "en";
  function show(date: string | null, canReadSettings: boolean) {
    vi.mocked(useHasPermission).mockReturnValue(canReadSettings);
    window.localStorage.setItem("locale", locale);
    render(<MemoryRouter><LocaleProvider><CorpusBanner corpusAsOf={date} t={t} locale={locale} /></LocaleProvider></MemoryRouter>);
    if (!date) fireEvent.click(screen.getByText(t.vulnerabilities.whySummary));
  }

  it("guides a settings reader through sharing off and awaiting delivery, including on a receipts-only installation", () => {
    useIntelligenceStore.setState({ receipts: true });
    show(null, true);
    expect(screen.getByText(t.vulnerabilities.whyNoCorpus)).toBeTruthy();
    expect(screen.getByText(t.vulnerabilities.whyNoSwitch)).toBeTruthy();
    expect(screen.getByRole("link", { name: t.nav.dataSharing }).getAttribute("href")).toBe("/settings/data-sharing");
    expect(screen.queryByRole("link", { name: t.nav.intelligenceAccess })).toBeNull();
  });

  it("shows the paid route to readers with settings access when the preview is enabled", () => {
    useIntelligenceStore.setState({ enabled: true });
    show(null, true);
    expect(screen.getByRole("link", { name: t.nav.intelligenceAccess }).getAttribute("href")).toBe("/settings/data-sharing#intelligence-access");
  });

  it("keeps restricted settings links out of viewer guidance", () => {
    useIntelligenceStore.setState({ enabled: true });
    show(null, false);
    expect(screen.queryByRole("link", { name: t.nav.dataSharing })).toBeNull();
    expect(screen.queryByRole("link", { name: t.nav.intelligenceAccess })).toBeNull();
  });

  it("shows a dated assessment without setup instructions once data is available", () => {
    show("2026-11-28", true);
    expect(screen.getByText(t.vulnerabilities.corpusHeading(locale === "de" ? "28.11.2026" : "11/28/2026"))).toBeTruthy();
    expect(screen.queryByText(t.vulnerabilities.whySummary)).toBeNull();
  });
});
