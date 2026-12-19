// @vitest-environment jsdom
/** The keyboard's place when AI Activity's filters are cleared (#1195). The reads never answer: the controls are the subject. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { AIActivityPage } from "./AIActivityPage";

vi.mock("./activity", async original => ({ ...await original<typeof import("./activity")>(), getActivity: () => new Promise(() => {}) }));
vi.mock("./LiveActivityPanel", () => ({ LiveActivityPanel: () => null }));
afterEach(cleanup);

const h = en.aiActivity.history;
function open(query: string) {
  render(<MemoryRouter initialEntries={["/settings/ai/activity" + query]}><LocaleProvider><AIActivityPage /></LocaleProvider></MemoryRouter>);
  const summary = screen.getByText(h.filters);
  return { summary, filters: summary.closest("details")!, protocol: screen.getByText(h.protocolFilter).closest("details")! };
}

it("leaves the keyboard on the filters' summary when Clear filters goes, with the filters still open", () => {
  const { summary, filters, protocol } = open("?service=fm-original&provider=anthropic");
  const clear = screen.getByRole("button", { name: h.clearFilters });
  clear.focus();
  fireEvent.click(clear);
  expect(screen.queryByRole("button", { name: h.clearFilters })).toBeNull();
  expect(document.activeElement).toBe(summary);
  expect([filters.open, protocol.open]).toEqual([true, true]);
});

it("keeps both disclosures open around the select that clears the last filter, and closed once the operator closes one", async () => {
  const { summary, filters, protocol } = open("?provider=anthropic");
  const select = screen.getByLabelText(h.protocol);
  select.focus();
  fireEvent.change(select, { target: { value: "" } });
  expect([filters.open, protocol.open, document.activeElement === select]).toEqual([true, true, true]);
  fireEvent.click(summary);
  await act(() => new Promise(resolve => setTimeout(resolve, 0)));
  expect(filters.open).toBe(false);
});
