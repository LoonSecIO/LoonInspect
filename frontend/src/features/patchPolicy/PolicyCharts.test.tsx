// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { PolicyCharts } from "./PolicyCharts";
import { SLIDER_STOPS } from "./replay";

afterEach(() => { cleanup(); window.localStorage.clear(); });

const counts = (days: number, high = 0) => ({
  critical: Array<number>(days).fill(0), high: Array<number>(days).fill(high),
  medium: Array<number>(days).fill(0), low: Array<number>(days).fill(0), unknown: Array<number>(days).fill(0)
});

function draw(series: Record<string, ReturnType<typeof counts>>, multiplier = 1, scaled = false, locale = "en") {
  const onStop = vi.fn();
  window.localStorage.setItem("locale", locale);
  const view = render(<LocaleProvider><PolicyCharts series={series} stop="7d" onStop={onStop} multiplier={multiplier}
    scaled={scaled} since="2024-02-28" /></LocaleProvider>);
  return { ...view, onStop };
}
const plot = () => screen.getByRole("slider");
const read = () => plot().getAttribute("aria-valuetext");
const key = (key: string) => fireEvent.keyDown(plot(), { key });

describe("PolicyCharts", () => {
  it("keeps each band and each calendar day available by pointer and keyboard, including a leap day", () => {
    const data = counts(3);
    data.high[1] = 5;
    data.unknown[1] = 2;
    data.critical[0] = 1;
    draw({ "7d": data });
    expect(read()).toContain("2024-03-01, 0 open");
    key("ArrowLeft");
    expect(read()).toBe("2024-02-29, 7 open, Critical 0, High 5, Medium 0, Low 0, Not scored 2");
    key("Home");
    key("ArrowLeft");
    expect(read()).toContain("2024-02-28, 1 open");
    const target = plot();
    target.getBoundingClientRect = () => new DOMRect(100, 0, 300, 200);
    fireEvent.pointerMove(target, { clientX: 242 });
    expect(read()).toContain("2024-02-29, 7 open");
    key("End");
    expect(read()).toContain("2024-03-01, 0 open");
  });

  it("aligns peak comparisons to the visible days without losing a single day in a three-year window", () => {
    const data = counts(1095, 1);
    data.low[0] = 99;
    data.high[1004] = 10;
    data.critical[1005] = 3;
    const { container } = draw({ "7d": data });
    expect(plot().getAttribute("aria-valuemax")).toBe("90");
    expect(screen.getByRole("button", { name: "7 days, peak 4 open" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Earlier dates" }));
    expect(screen.getByRole("button", { name: "7 days, peak 10 open" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Later dates" }));
    fireEvent.click(screen.getByRole("button", { name: "All dates" }));
    expect(screen.getByRole("button", { name: "7 days, peak 100 open" })).toBeTruthy();
    expect(plot().getAttribute("aria-valuemax")).toBe("1095");
    const paths = Array.from(container.querySelectorAll('[role="slider"] path'), path => path.getAttribute("d") ?? "");
    expect(paths.map(d => d.match(/M/g)?.length ?? 0)).toEqual([1, 1095, 0, 1, 0]);
    key("Home");
    expect(read()).toContain("2024-02-28, 100 open");
    fireEvent.click(screen.getByRole("button", { name: "Show 30 days" }));
    expect(plot().getAttribute("aria-valuemax")).toBe("30");
  });

  it("compares daily totals, never the sum of separate peaks, and changes delay only on a click", () => {
    const series = Object.fromEntries(SLIDER_STOPS.map((stop, i) => [stop, counts(2, i)]));
    series["7d"].low[0] = 6;
    series["7d"].medium[1] = 7;
    const { onStop } = draw(series, 4, true);
    expect(screen.getByText("Projected CVE–device pairs · 4 Macs with this app")).toBeTruthy();
    expect(read()).toContain("40 open, Critical 0, High 12, Medium 28");
    expect(screen.getByRole("button", { name: "7 days, peak 40 open" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getAllByRole("button")).toHaveLength(8);
    expect(onStop).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "30 days, peak 20 open" }));
    expect(onStop).toHaveBeenCalledWith("30d");
  });

  it("preserves measured zeros, omits incomplete series and localizes the reference view", () => {
    const incomplete = counts(2);
    incomplete.medium.pop();
    draw({ "7d": counts(2), "14d": incomplete, never: counts(3) }, 1, false, "de");
    expect(screen.getByText("Offene CVEs · 1 Mac")).toBeTruthy();
    expect(read()).toContain("0 offen, Kritisch 0");
    expect(screen.getByRole("button", { name: "7 Tage, Maximum 0 offen" })).toBeTruthy();
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });

  it("does not turn an absent selection into a zero chart", () => {
    draw({ "0d": counts(3) });
    expect(screen.queryByRole("slider")).toBeNull();
    expect(screen.getByText("Daily counts are unavailable for this selection.")).toBeTruthy();
  });
});
