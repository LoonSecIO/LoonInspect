// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ReleaseCalendar } from "./ReleaseCalendar";

afterEach(() => { cleanup(); vi.useRealTimers(); localStorage.removeItem("locale"); });

it("updates the month and day tooltip when switching languages with the same releases", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(2026, 5, 1));
  localStorage.setItem("locale", "en");
  render(<LocaleProvider><LanguageSwitcher /><ReleaseCalendar patches={[]} /></LocaleProvider>);
  expect(screen.getByText("Oct")).toBeTruthy();
  expect(screen.getByText("No releases on Oct 12, 2025")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Language" }));
  fireEvent.click(screen.getByText("Deutsch"));
  expect(screen.getByText("Okt")).toBeTruthy();
  expect(screen.getByText("Keine Releases am 12. Okt. 2025")).toBeTruthy();
});
