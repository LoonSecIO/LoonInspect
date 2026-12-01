// @vitest-environment jsdom
// Spike harness for #1076 (docs/spikes/explain-ea-to-policy-scope.md): what the panel shows
// before anything is expanded, for each recorded reply of the local replay.
//
// By default it re-renders the recorded prototype replies and compares them with the recorded
// first views. To capture another directory of replies with whatever panel is checked out:
//   EXPLAIN_LAB_IN=<dir of *.answer.json and cases.json> EXPLAIN_LAB_OUT=<dir> npx vitest run src/features/explain/firstView.lab.test.tsx
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "@/config/api";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { ExplainButton } from "./ExplainMenu";
import { ExplainPanelProvider } from "./ExplainPanel";
import type { ExplainTarget } from "./useExplainable";

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useAuthStore: () => 7, useHasPermission: (p: string) => p === "device:read" }));

const recorded = path.resolve(import.meta.dirname, "../../../../docs/spikes/explain-ea-to-policy-scope/results/prototype");
const source = process.env.EXPLAIN_LAB_IN ?? recorded;
const sink = process.env.EXPLAIN_LAB_OUT;
const BLOCKS = new Set(["H2", "H3", "P", "DT", "DD", "LI", "SUMMARY", "BUTTON"]);

/** Text a reader sees without opening anything: a closed <details> contributes its <summary> only. */
function visibleLines(node: Element, lines: string[] = []): string[] {
  for (const child of node.children) {
    if (child.tagName === "DETAILS" && !(child as HTMLDetailsElement).open) {
      const summary = child.querySelector(":scope > summary");
      if (summary) lines.push(summary.textContent.trim());
    } else if (BLOCKS.has(child.tagName)) lines.push(child.textContent.replace(/\s+/g, " ").trim());
    else visibleLines(child, lines);
  }
  return lines.filter(Boolean);
}

type Case = { case: string; status: number; click: { target: ExplainTarget & { deviceScope?: unknown } } };
const cases: Case[] = existsSync(path.join(source, "cases.json"))
  ? (JSON.parse(readFileSync(path.join(source, "cases.json"), "utf8")).cases as Case[]).filter(c => c.status === 200) : [];

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("has recorded replies to render", () => {
  expect(readdirSync(source).filter(name => name.endsWith(".answer.json")).length).toBe(cases.length);
  expect(cases.length).toBeGreaterThan(0);
});

it.each(cases.map(c => [c.case, c] as const))("first view of %s", async (name, recordedCase) => {
  const answer = JSON.parse(readFileSync(path.join(source, name + ".answer.json"), "utf8"));
  vi.mocked(apiRequest).mockImplementation(route => Promise.resolve(route === "/explain/status" ? { available: false } : answer));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  const { kind, subject } = recordedCase.click.target;
  render(<MemoryRouter initialEntries={["/devices"]}><LocaleProvider><ExplainPanelProvider>
    <ExplainButton target={{ kind, subject }} /></ExplainPanelProvider></LocaleProvider></MemoryRouter>);
  fireEvent.click(screen.getByRole("button"));
  const dialog = await screen.findByRole("dialog");
  await screen.findAllByRole("heading", { level: 3 });
  const text = visibleLines(dialog).join("\n") + "\n";
  if (sink) {
    mkdirSync(sink, { recursive: true });
    writeFileSync(path.join(sink, name + ".first-view.txt"), text);
  } else expect(text).toBe(readFileSync(path.join(source, name + ".first-view.txt"), "utf8"));
});
