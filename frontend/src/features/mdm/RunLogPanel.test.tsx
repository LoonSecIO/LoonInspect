// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { RunLogPanel } from "./RunLogPanel";

const ts = "2026-10-12T18:45:00Z";
vi.mock("@/features/mdm/useRunLog", () => ({ useRunLog: () => ({ run: null, lines: [{ id: 1, ts, level: "info", message: "Start" }] }) }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("shows each log line's clock in %s", locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><RunLogPanel jobId="1" joined={false} /></LocaleProvider>);
  fireEvent.click(screen.getByRole("button"));
  expect(screen.getByText(new Date(ts).toLocaleTimeString(locale))).toBeTruthy();
});
