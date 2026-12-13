// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { listCatalog } from "@/features/catalog/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";
import { findingsCopy } from "./findingsCopy";
import { formatCorpusDate } from "./types";
import { VulnerabilitiesPage } from "./VulnerabilitiesPage";
import { VulnerabilityLookupPage } from "./VulnerabilityLookupPage";

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/catalog/api", () => ({ listCatalog: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); localStorage.removeItem("locale"); });

it.each(["en", "de"] as const)("keeps the date, filters, ID lookup and coverage limits accessible in %s", async locale => {
  localStorage.setItem("locale", locale);
  const copy = (locale === "de" ? de : en).vulnerabilities;
  const short = findingsCopy[locale];
  const corpusAsOf = "2026-12-01";
  const date = formatCorpusDate(corpusAsOf);
  vi.mocked(listCatalog).mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 10, corpusAsOf,
    corpusRelease: null, vulnJudged: true, summary: null });
  vi.mocked(apiRequest).mockResolvedValueOnce({ available: false, providers: [], reason: null })
    .mockResolvedValueOnce({ corpusAsOf, builds: [], detected: null, truncatedBuilds: 2 });
  render(<LocaleProvider><MemoryRouter initialEntries={["/posture/vulnerabilities/findings?vuln=kev"]}>
    <Routes>
      <Route path="/posture/vulnerabilities/findings" element={<VulnerabilitiesPage />} />
      <Route path="/posture/vulnerabilities/:vulnID" element={<VulnerabilityLookupPage />} />
    </Routes>
  </MemoryRouter></LocaleProvider>);

  const box = await screen.findByRole<HTMLInputElement>("textbox", { name: copy.searchPlaceholder });
  expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
  const summary = screen.getByText(copy.corpusHeading(date)).closest("summary")!;
  expect(summary.textContent).toContain(short.cutoff);
  const details = screen.getByText(copy.edge(date)).closest("details")!;
  expect(details.open).toBe(false);
  fireEvent.click(summary);
  expect(details.open).toBe(true);
  expect(screen.getByRole("button", { name: copy.filterKev, pressed: true })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: copy.filterCritical }));
  expect(screen.getByRole("button", { name: copy.filterCritical, pressed: true })).toBeTruthy();
  expect(screen.getByRole("textbox")).toBe(box);

  const id = "CVE-2099-1234";
  fireEvent.change(box, { target: { value: id } });
  fireEvent.submit(box.form!);
  expect(await screen.findByText(short.capped(2))).toBeTruthy();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(id);
  expect(screen.getByRole("link", { name: short.current }).getAttribute("href")).toBe("/posture/vulnerabilities/findings");
  expect(screen.getByText(copy.lookupNvdNotice)).toBeTruthy();
  expect(screen.getByText(short.noHistory).closest("summary")).toBeTruthy();
  expect(screen.getByText(short.empty)).toBeTruthy();
});
