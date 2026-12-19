// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import type { Run } from "@/features/mdm/types";
import { FirstSyncHero } from "./FirstSyncHero";

const ts = "2026-10-12T18:45:00Z";
const run: Run = {
  id: "1", mdmConnectionId: 1, collectionId: null, trigger: "manual", comparison: "baseline", lockClass: "device_sweep",
  status: "running", windowStart: ts, windowEnd: null, startedAt: ts, finishedAt: null, heartbeatAt: ts, deviceCount: 0,
  groupCount: 0, devicesProcessed: 0, devicesFailed: 0, observations: null, error: null, actorLabel: null
};
vi.mock("@/features/mdm/useRunLog", () => ({ useRunLog: () => ({ lines: [{ id: 1, ts, message: "Start" }] }) }));
afterEach(() => { cleanup(); localStorage.removeItem("locale"); });

it.each(["en", "de"])("shows the engine log clock in %s", locale => {
  localStorage.setItem("locale", locale);
  render(<LocaleProvider><FirstSyncHero run={run} onFinished={vi.fn()} /></LocaleProvider>);
  expect(screen.getByText(new Date(ts).toLocaleTimeString(locale))).toBeTruthy();
});
