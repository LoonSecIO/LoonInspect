// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter, MemoryRouter, useNavigate, useSearchParams } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { en } from "@/i18n/en";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { DeviceTable, type DeviceTableAnswer } from "./DevicesPage";
import type { Device, DeviceFilters } from "./types";

vi.mock("@/config/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/config/api")>(),
  apiRequest: vi.fn()
}));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

const device: Device = {
  id: 7, externalId: "7", platform: "macos", mdmProvider: "jamf", mdmConnectionId: null,
  hostname: "Example Mac", serialNumber: "EXAMPLE", osVersion: null, site: null, managed: null,
  supervised: null, building: null, department: null, buildingId: null, departmentId: null,
  lastSeenAt: null, lastInventoryAt: null, lastCheckIn: null, departedAt: "2024-01-01T00:00:00Z"
};
const retired: Device = { ...device, id: 9, externalId: "9", hostname: "Retired Mac", departedAt: null, connectionRetiredAt: "2026-12-24T12:00:00Z" };
const second: Device = { ...device, id: 8, externalId: "8", hostname: "Second Mac", departedAt: null };
const words = en.devices;
const answer = (items: Device[], total = items.length, corpusAsOf: string | null = null) => ({ items, total, corpusAsOf });
const requests = () => vi.mocked(apiRequest).mock.calls.map(([url]) => new URL(url, "https://example.invalid").searchParams);
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const refused = (status: number, sentence: string) => new ApiError(status, sentence, { detail: sentence });
const invalid = (message: string) => new ApiError(422, message, { detail: [{ msg: message }] });

type Props = Partial<Parameters<typeof DeviceTable>[0]>;
const extraColumn = { header: "Value", cell: (row: Device) => row.externalId };
function table(query: DeviceFilters, props: Props = {}) {
  return <MemoryRouter><LocaleProvider><DeviceTable query={query} onPageChange={vi.fn()} {...props} /></LocaleProvider></MemoryRouter>;
}
function watched() {
  const seen: DeviceTableAnswer[] = [];
  return { seen, actions: (state: DeviceTableAnswer) => { seen.push(state); return <button>Example action</button>; } };
}

it("says it is asking before it says there is nothing, across the caller's column", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([]));
  render(table({}, { extraColumn }));
  expect(screen.getByText(words.loading).closest("td")?.colSpan).toBe(9);
  expect(screen.queryByText(words.empty)).toBeNull();
  expect((await screen.findByText(words.empty)).closest("td")?.colSpan).toBe(9);
  expect(screen.queryByText(words.loading)).toBeNull();
});

it("is the Devices page's table when no column and no slot are passed", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([device]));
  render(table({}));
  expect(screen.getByText(words.loading).closest("td")?.colSpan).toBe(8);
  await screen.findByRole("link", { name: device.hostname });
  expect(screen.getAllByRole("columnheader")).toHaveLength(8);
  expect(screen.getAllByRole("cell")).toHaveLength(8);
  expect(screen.getByText(words.leftChip).tagName).toBe("SPAN");
});

it("says a Mac's connection was retired, whatever its own departure says", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([retired, { ...retired, id: 10, departedAt: "2026-12-23T12:00:00Z" }, second]));
  render(table({}));
  await screen.findByRole("link", { name: second.hostname });
  expect(screen.getAllByText(words.retiredChip)).toHaveLength(2);
  expect(screen.queryByText(words.tailChip)).toBeNull();
});

it.each([408, 409, 422])("prints a %i refusal in the API's own words, with no rows, count or pager", async (status) => {
  const { seen, actions } = watched();
  vi.mocked(apiRequest).mockResolvedValueOnce(answer([device], 4));
  const view = render(table({ page: 1 }, { actions }));
  await screen.findByRole("link", { name: device.hostname });
  expect(seen.at(-1)?.total).toBe(4);
  vi.mocked(apiRequest).mockRejectedValueOnce(refused(status, "The API's own sentence."));
  view.rerender(table({ page: 2 }, { actions }));
  await screen.findByText("The API's own sentence.");
  expect(seen.at(-1)?.total).toBeNull();
  expect(screen.queryByRole("link", { name: device.hostname })).toBeNull();
  expect(screen.queryByText(words.empty)).toBeNull();
  expect(screen.queryByText(words.total(4))).toBeNull();
  expect(screen.queryByRole("button", { name: words.next })).toBeNull();
  // The next question takes the refusal's line away while it is being asked (#479).
  vi.mocked(apiRequest).mockResolvedValueOnce(answer([device], 4));
  view.rerender(table({ page: 3 }, { actions }));
  expect(screen.queryByText("The API's own sentence.")).toBeNull();
  expect(screen.getByText(words.loading)).toBeTruthy();
  // Nor do the rows from before the refusal come back while it is asked: they answered an
  // earlier question, not the one on screen.
  expect(screen.queryByRole("link", { name: device.hostname })).toBeNull();
  await screen.findByRole("link", { name: device.hostname });
});

it.each([
  ["a failure that is not a refusal", refused(500, "Internal detail nobody should read.")],
  ["a refusal that came with no sentence", new ApiError(409, null)],
  ["a validation refusal, whose detail is a list", invalid("Input should be greater than or equal to 1")],
])("keeps its own sentence for %s, and drops the rows from before it", async (_name, failure) => {
  vi.mocked(apiRequest).mockResolvedValueOnce(answer([device], 4)).mockRejectedValueOnce(failure).mockResolvedValueOnce(answer([device], 4));
  const view = render(table({ page: 1 }));
  await screen.findByRole("link", { name: device.hostname });
  view.rerender(table({ page: 2 }));
  await screen.findByText(words.errorLoading);
  if (failure.detail) expect(screen.queryByText(failure.detail)).toBeNull();
  expect(screen.queryByText(words.empty)).toBeNull();
  expect(screen.queryByRole("link", { name: device.hostname })).toBeNull();
  // Nor do they come back while the next question is asked, as after a refusal: they
  // answered an earlier question, not the one on screen.
  view.rerender(table({ page: 3 }));
  expect(screen.getByText(words.loading)).toBeTruthy();
  expect(screen.queryByRole("link", { name: device.hostname })).toBeNull();
  await screen.findByRole("link", { name: device.hostname });
});

it("sends a page it cannot read as it was given, never page 1 in its place", async () => {
  vi.mocked(apiRequest).mockRejectedValue(invalid("Input should be a valid integer"));
  render(table({ page: Number("abc") }));
  await screen.findByText(words.errorLoading);
  expect(requests()[0].get("page")).toBe("NaN");
});

it("asks again for a different query and not for an equal one", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([device], 4));
  const scope = { match: "all" as const, rules: [] };
  const view = render(table({ site: "Sample", deviceScope: scope, page: 1 }));
  await screen.findByRole("link", { name: device.hostname });
  view.rerender(table({ site: "Sample", deviceScope: { ...scope }, page: 1 }));
  expect(screen.queryByText(words.loading)).toBeNull();
  await new Promise(resolve => setTimeout(resolve, 400));
  expect(requests()).toHaveLength(1);
  const moved: DeviceFilters[] = [
    { site: "Sample", deviceScope: scope, page: 2 },
    { site: "Other", deviceScope: scope, page: 2 },
    { site: "Other", deviceScope: { match: "any", rules: [] }, page: 2 },
  ];
  for (const [index, query] of moved.entries()) {
    view.rerender(table(query));
    expect(screen.getByText(words.loading)).toBeTruthy();
    await waitFor(() => expect(requests()).toHaveLength(index + 2));
    await waitFor(() => expect(screen.queryByText(words.loading)).toBeNull());
  }
  expect(requests().map(params => [params.get("site"), params.get("deviceScope"), params.get("page")])).toEqual([
    ["Sample", JSON.stringify(scope), "1"],
    ["Sample", JSON.stringify(scope), "2"],
    ["Other", JSON.stringify(scope), "2"],
    ["Other", JSON.stringify({ match: "any", rules: [] }), "2"],
  ]);
});

it("asks once for the last of several quick changes", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([]));
  const view = render(table({ q: "a" }));
  for (const q of ["ab", "abc"]) {
    await new Promise(resolve => setTimeout(resolve, 60));
    view.rerender(table({ q }));
  }
  await screen.findByText(words.empty);
  expect(requests().map(params => params.get("q"))).toEqual(["abc"]);
});

it("does not let a slow answer to the last question replace this one's", async () => {
  let late!: (value: ReturnType<typeof answer>) => void;
  vi.mocked(apiRequest)
    .mockReturnValueOnce(new Promise(resolve => { late = resolve; }))
    .mockResolvedValueOnce(answer([second]));
  const view = render(table({ page: 1 }));
  await waitFor(() => expect(requests()).toHaveLength(1));
  view.rerender(table({ page: 2 }));
  await screen.findByRole("link", { name: second.hostname });
  late(answer([device]));
  await new Promise(resolve => setTimeout(resolve, 50));
  expect(screen.queryByRole("link", { name: device.hostname })).toBeNull();
  expect(screen.getByRole("link", { name: second.hostname })).toBeTruthy();
});

it("hands the slot the answer above the table, and never the last question's count", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([], 3, "2026-01-01T00:00:00Z"));
  const { seen, actions } = watched();
  const view = render(table({ page: 1 }, { actions }));
  expect(seen.at(-1)).toEqual({ corpusAsOf: null, total: null, loading: true });
  await screen.findByText(words.total(3));
  expect(seen.at(-1)).toEqual({ corpusAsOf: "2026-01-01T00:00:00Z", total: 3, loading: false });
  expect(button("Example action").compareDocumentPosition(screen.getByRole("table")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getAllByRole("columnheader")).toHaveLength(9);
  view.rerender(table({ page: 2 }, { actions }));
  expect(seen.at(-1)).toEqual({ corpusAsOf: "2026-01-01T00:00:00Z", total: null, loading: true });
});

it("stops hearing the window when it goes, each listener as it was added", () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([device]));
  const added = vi.spyOn(window, "addEventListener");
  const removed = vi.spyOn(window, "removeEventListener");
  const capture = (options?: boolean | EventListenerOptions) => typeof options === "boolean" ? options : !!options?.capture;
  try {
    const view = render(table({}));
    const heard = added.mock.calls.map(([type, listener, options]) => [type, listener, capture(options)]);
    expect(heard.map(([type]) => type)).toEqual(expect.arrayContaining(["wheel", "touchmove", "pointerdown", "keydown", "popstate"]));
    view.unmount();
    // A listener added in the capture phase is only removed in it: removed without, it stays.
    const gone = removed.mock.calls.map(([type, listener, options]) => [type, listener, capture(options)]);
    for (const listener of heard) expect(gone).toContainEqual(listener);
  } finally {
    added.mockRestore();
    removed.mockRestore();
  }
});

it("renders the caller's column under its header, sends the whole query, and pages both ways", async () => {
  const query: DeviceFilters = { site: "Sample", deviceScope: { match: "all", rules: [] }, page: 2, pageSize: 1 };
  vi.mocked(apiRequest).mockResolvedValue(answer([device], 3));
  const onPageChange = vi.fn();
  const view = render(table(query, { extraColumn, onPageChange }));
  expect((await screen.findByRole("link", { name: device.hostname })).getAttribute("href")).toBe("/devices/7?" + new URLSearchParams({ deviceScope: JSON.stringify(query.deviceScope) }));
  expect((screen.getByRole("columnheader", { name: "Value" }) as HTMLTableCellElement).cellIndex).toBe(8);
  expect((screen.getByRole("cell", { name: "7" }) as HTMLTableCellElement).cellIndex).toBe(8);
  expect(Object.fromEntries(requests()[0])).toEqual({ site: "Sample", deviceScope: JSON.stringify(query.deviceScope), page: "2", pageSize: "1" });
  // The pager stops at both ends of the three pages: the button there says it can go
  // nowhere and ignores a press, but stays a button (see the focus tests below).
  const ends = () => [words.previous, words.next].map(name => button(name).getAttribute("aria-disabled"));
  expect(ends()).toEqual([null, null]);
  fireEvent.click(button(words.next));
  expect(onPageChange.mock.calls).toEqual([[3]]);
  view.rerender(table({ ...query, page: 3 }, { extraColumn, onPageChange }));
  await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
  expect(ends()).toEqual([null, "true"]);
  fireEvent.click(button(words.next));
  fireEvent.click(button(words.previous));
  expect(onPageChange.mock.calls).toEqual([[3], [2]]);
  view.rerender(table({ ...query, page: 1 }, { extraColumn, onPageChange }));
  await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
  expect(ends()).toEqual(["true", null]);
  fireEvent.click(button(words.previous));
  expect(onPageChange.mock.calls).toEqual([[3], [2]]);
  expect(requests()).toHaveLength(3);
});

it("keeps missing inventory distinct from a last read and an earlier check-in", async () => {
  const read = "2026-12-12T12:00:00Z", check = "2026-12-01T12:00:00Z";
  vi.mocked(apiRequest).mockResolvedValue(answer([{ ...second, lastSeenAt: read, lastCheckIn: check }]));
  render(table({}));
  const record = await screen.findByRole("link", { name: second.hostname });
  const inventory = screen.getByText("Not reported").closest("td")!;
  expect(inventory.textContent).toContain(new Date(read).toLocaleString("en"));
  expect(inventory.querySelector("time")).toBeNull();
  expect(screen.getByText(new Date(check).toLocaleString("en")).closest("td")).not.toBe(inventory);
  expect(record.closest("td")?.textContent).toContain(second.serialNumber);
});

it("keeps the pressed page button focused, and the page's height, while the next page loads", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([device, second], 120));
  const onPageChange = vi.fn();
  const view = render(table({ page: 1 }, { onPageChange }));
  await screen.findByRole("link", { name: device.hostname });
  const next = button(words.next);
  const row = () => screen.getByRole("link", { name: device.hostname }).closest("tr")!;
  next.focus();
  fireEvent.click(next);
  expect(onPageChange).toHaveBeenLastCalledWith(2);
  view.rerender(table({ page: 2 }, { onPageChange }));
  // Asking: the table says it is busy, and the last page's rows stay, dimmed under the
  // loading row, so the page keeps its height and the pager its place on screen. The count
  // and page number are gone, and the button that was pressed is still the one holding the
  // focus — it says it is busy instead of unmounting.
  expect(screen.getByRole("table").getAttribute("aria-busy")).toBe("true");
  expect(screen.getByText(words.loading)).toBeTruthy();
  expect(row().className).toContain("opacity-50");
  expect(screen.queryByText(words.total(120))).toBeNull();
  expect(next.isConnected).toBe(true);
  expect(document.activeElement).toBe(next);
  expect(next.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(next);
  // Previous too, though page 2 has a page before it: the pager waits for this answer
  // before it pages again.
  const previous = button(words.previous);
  expect(previous.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(previous);
  expect(onPageChange).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
  expect(row().className).not.toContain("opacity-50");
  expect(document.activeElement).toBe(next);
  expect([next, previous].map(each => each.hasAttribute("aria-disabled"))).toEqual([false, false]);
  expect(screen.getByText(words.pageOf(2, 3))).toBeTruthy();
});

it("brings the page button that kept the focus back into view once the next page is in", async () => {
  // jsdom lays nothing out and has no scrollIntoView, so what is pinned here is the call: on
  // the button that kept the focus, only once the answer is in, and only as far as needed.
  const scrolled = vi.fn();
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { value: scrolled, configurable: true, writable: true });
  try {
    vi.mocked(apiRequest).mockResolvedValue(answer([device, second], 120));
    const onPageChange = vi.fn();
    const view = render(table({ page: 1 }, { onPageChange }));
    await screen.findByRole("link", { name: device.hostname });
    // Nothing in the pager held the focus when the first page arrived, so nothing moved.
    expect(scrolled).not.toHaveBeenCalled();
    const next = button(words.next);
    next.focus();
    fireEvent.click(next);
    view.rerender(table({ page: 2 }, { onPageChange }));
    expect(scrolled).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
    expect(scrolled).toHaveBeenCalledTimes(1);
    expect(scrolled.mock.contexts[0]).toBe(next);
    expect(scrolled).toHaveBeenCalledWith({ block: "nearest" });
  } finally {
    delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  }
});

describe("bringing the page button back only where the page moved it", () => {
  // As above, the call is what is pinned. jsdom's :focus-visible is its :focus, so it rings
  // every focus as a browser rings one the keyboard gave: a test that needs a browser's other
  // answer gives it.
  const scrolled = vi.fn();
  beforeEach(() => { Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { value: scrolled, configurable: true, writable: true }); });
  afterEach(() => { delete (HTMLElement.prototype as { scrollIntoView?: unknown }).scrollIntoView; });
  type Move = [string, (next: HTMLButtonElement) => unknown];
  async function firstPage(props: Props = {}) {
    vi.mocked(apiRequest).mockResolvedValue(answer([device, second], 120));
    const view = render(table({ page: 1 }, props));
    await screen.findByRole("link", { name: device.hostname });
    return view;
  }
  /** Presses the focused Next on page `from`, asks for the next page, and does `meanwhile`
   *  while it loads. */
  async function pageOn(view: ReturnType<typeof render>, from: number, props: Props = {}, meanwhile: Move[1] = () => {}) {
    const next = button(words.next);
    next.focus();
    fireEvent.click(next);
    view.rerender(table({ page: from + 1 }, props));
    meanwhile(next);
    await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
  }

  it.each([
    ["leaves it after a mouse press, whose focus the browser does not ring", () => false, 0],
    ["brings it back after a keyboard press, whose focus the browser rings", () => true, 1],
    ["brings it back after a press where the engine cannot read :focus-visible", () => { throw new DOMException("Unknown pseudo-class", "SyntaxError"); }, 1],
  ])("%s", async (_when, ring, times) => {
    const matches = Element.prototype.matches;
    const asked = vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selectors: string) {
      return selectors === ":focus-visible" ? ring() : matches.call(this, selectors);
    });
    try {
      await pageOn(await firstPage(), 1);
      expect(document.activeElement).toBe(button(words.next));
      expect(scrolled).toHaveBeenCalledTimes(times);
    } finally {
      asked.mockRestore();
    }
  });

  it.each<Move>([
    ["the wheel", () => fireEvent.wheel(document.body)],
    ["a touch drag", () => fireEvent.touchMove(document.body)],
    ["a pointer press, as on a scrollbar", () => fireEvent.pointerDown(document.documentElement)],
    ...["Home", "End", "PageUp", "PageDown", "ArrowUp", "ArrowDown"].map((key): Move =>
      [key + " on the busy button", next => fireEvent.keyDown(next, { key })]),
    ["Space outside a control", () => fireEvent.keyDown(document.body, { key: " " })],
  ])("leaves the view where the operator put it with %s while the page loaded", async (_move, move) => {
    const view = await firstPage();
    await pageOn(view, 1, {}, move);
    expect(scrolled).not.toHaveBeenCalled();
    // The next press starts the count again: its page, asked for without a move, is brought back.
    await pageOn(view, 2);
    expect(scrolled).toHaveBeenCalledTimes(1);
  });

  it.each<Move>([
    ["the wheel", () => fireEvent.wheel(document.body)],
    ["Home on the pressed button", next => fireEvent.keyDown(next, { key: "Home" })],
  ])("leaves the view where the operator put it with %s before the table rendered the press", async (_move, move) => {
    const view = await firstPage();
    const next = button(words.next);
    next.focus();
    fireEvent.click(next);
    // The first frames after a press: the router has not rendered it, so nothing is loading yet.
    move(next);
    view.rerender(table({ page: 2 }));
    await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
    expect(scrolled).not.toHaveBeenCalled();
  });

  it("counts the moves from the press, and not from a press the busy pager ignored", async () => {
    const view = await firstPage();
    // A move before the press is not one made while its page came.
    fireEvent.wheel(document.body);
    await pageOn(view, 1);
    expect(scrolled).toHaveBeenCalledTimes(1);
    // A press the busy pager ignores starts nothing: the move before it still stands.
    await pageOn(view, 2, {}, next => { fireEvent.wheel(document.body); fireEvent.click(next); });
    expect(scrolled).toHaveBeenCalledTimes(1);
  });

  it.each<Move>([
    ["Enter on the busy button, a press it ignores", next => fireEvent.keyDown(next, { key: "Enter" })],
    ["Space on the busy button, a press it ignores", next => fireEvent.keyDown(next, { key: " " })],
    ["an arrow key in a field, which moves the caret", () => fireEvent.keyDown(screen.getByRole("textbox"), { key: "ArrowDown" })],
    ["a key that scrolls nothing", next => fireEvent.keyDown(next, { key: "a" })],
  ])("still brings it back after %s", async (_input, input) => {
    const props: Props = { actions: () => <input aria-label="Example field" /> };
    await pageOn(await firstPage(props), 1, props, input);
    expect(scrolled).toHaveBeenCalledTimes(1);
  });
});

it("asks once for presses that land before the table renders the first, and again once it has", async () => {
  vi.mocked(apiRequest).mockResolvedValue(answer([device, second], 120));
  const onPageChange = vi.fn();
  const view = render(table({ page: 1 }, { onPageChange }));
  await screen.findByRole("link", { name: device.hostname });
  // A Chromium double-click lands both presses before the router renders the page the first
  // asked for, where `idle` would say so: each pushed its own history entry. The pager stays
  // idle until the table renders, not for a set time: here the second press comes 300 ms after
  // the first, as in a slow double-click, and nothing renders in between.
  fireEvent.click(button(words.next));
  await new Promise(resolve => setTimeout(resolve, 300));
  fireEvent.click(button(words.next));
  expect(onPageChange.mock.calls).toEqual([[2]]);
  // Once the page it asked for is in, the pager answers again.
  view.rerender(table({ page: 2 }, { onPageChange }));
  await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
  fireEvent.click(button(words.next));
  expect(onPageChange.mock.calls).toEqual([[2], [3]]);
});

it("pages again when the router renders the page it shows after a press, as Back to a linked page does", async () => {
  const asked: number[] = [];
  function Page() {
    const [params, setParams] = useSearchParams();
    const navigate = useNavigate();
    return <>
      <button onClick={() => navigate("/?page=1")}>Example link</button>
      <button onClick={() => navigate(-1)}>Example back</button>
      <DeviceTable query={{ page: Number(params.get("page") ?? 1) }}
        onPageChange={to => { asked.push(to); setParams({ page: String(to) }); }} />
    </>;
  }
  vi.mocked(apiRequest).mockResolvedValue(answer([device, second], 120));
  render(<MemoryRouter><LocaleProvider><Page /></LocaleProvider></MemoryRouter>);
  await screen.findByText(words.pageOf(1, 3));
  // Page 1 again, reached by a link this time: a push. Back to it before the press renders is a
  // pop of the same place, so the router renders the table again with the question it shows.
  // This history has no window behind it and fires no popstate: that render is what frees it.
  fireEvent.click(button("Example link"));
  act(() => { fireEvent.click(button(words.next)); fireEvent.click(button("Example back")); });
  expect(screen.getByText(words.pageOf(1, 3))).toBeTruthy();
  expect(asked).toEqual([2]);
  fireEvent.click(button(words.next));
  expect(asked).toEqual([2, 2]);
});

describe("paging through the browser's own history", () => {
  // The app's router, whose pushes and pops are the window's history. A press pushes at once,
  // and the router renders that push later, in a transition.
  const asked: number[] = [];
  function Page() {
    const [params, setParams] = useSearchParams();
    return <DeviceTable query={{ page: Number(params.get("page") ?? 1) }}
      onPageChange={to => { asked.push(to); setParams({ page: String(to) }); }} />;
  }
  async function firstPage() {
    asked.length = 0;
    window.history.replaceState(null, "", "/?page=1");
    vi.mocked(apiRequest).mockResolvedValue(answer([device, second], 120));
    render(<BrowserRouter><LocaleProvider><Page /></LocaleProvider></BrowserRouter>);
    await screen.findByText(words.pageOf(1, 3));
  }
  const pageAsked = () => requests().map(params => params.get("page"));

  it("pushes one entry for two presses that land before the router renders the first", async () => {
    await firstPage();
    const entries = window.history.length;
    await act(async () => {
      fireEvent.click(button(words.next));
      await new Promise(resolve => setTimeout(resolve, 0));
      fireEvent.click(button(words.next));
    });
    expect(asked).toEqual([2]);
    expect(window.history.length - entries).toBe(1);
    await screen.findByText(words.pageOf(2, 3));
    expect(pageAsked()).toEqual(["1", "2"]);
  });

  it("pages again after each Back that lands before the router renders the press", async () => {
    await firstPage();
    // The router takes the push and the pop together and arrives where it already is, a page it
    // reached by loading, so nothing below it renders again. Every such Back frees the pager, not
    // only the first: the operator can press and go Back again before anything renders.
    const pressThenBack = () => act(async () => {
      const popped = new Promise(resolve => window.addEventListener("popstate", resolve, { once: true }));
      fireEvent.click(button(words.next));
      window.history.back();
      await popped;
    });
    await pressThenBack();
    expect(window.location.search).toBe("?page=1");
    expect(screen.getByText(words.pageOf(1, 3))).toBeTruthy();
    expect(asked).toEqual([2]);
    await pressThenBack();
    expect(window.location.search).toBe("?page=1");
    expect(screen.getByText(words.pageOf(1, 3))).toBeTruthy();
    expect(asked).toEqual([2, 2]);
    fireEvent.click(button(words.next));
    expect(asked).toEqual([2, 2, 2]);
    await screen.findByText(words.pageOf(2, 3));
    expect(window.location.search).toBe("?page=2");
    expect(pageAsked()).toEqual(["1", "2"]);
  });
});

it.each([
  ["last", words.next, 3],
  ["first", words.previous, 1],
])("keeps the focus on the button that paged onto the %s page, and ignores it there", async (_end, name, to) => {
  vi.mocked(apiRequest).mockResolvedValue(answer([device], 3));
  const onPageChange = vi.fn();
  const query: DeviceFilters = { page: 2, pageSize: 1 };
  const view = render(table(query, { onPageChange }));
  await screen.findByRole("link", { name: device.hostname });
  const pressed = button(name);
  pressed.focus();
  fireEvent.click(pressed);
  expect(onPageChange).toHaveBeenLastCalledWith(to);
  view.rerender(table({ ...query, page: to }, { onPageChange }));
  await waitFor(() => expect(screen.getByRole("table").hasAttribute("aria-busy")).toBe(false));
  // There it can go nowhere and says so, but a `disabled` button would drop the focus to
  // the document: it stays focusable, holds the focus, and a press does nothing.
  expect(document.activeElement).toBe(pressed);
  expect(pressed.disabled).toBe(false);
  expect(pressed.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(pressed);
  expect(onPageChange).toHaveBeenCalledTimes(1);
});
