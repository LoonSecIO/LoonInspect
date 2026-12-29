// @vitest-environment jsdom
/** `useHashSection` on a small page of its own: where it takes a person, when it takes them again, and when
 *  it leaves them where they are. jsdom lays nothing out, so `scrollIntoView` is a stand-in that records
 *  which heading was brought into view. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter, useNavigate } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { IN_PLACE, SETTLE_MS, useHashSection } from "./useHashSection";

const SECTIONS = ["first", "second"] as const;
/** A heading another part of the page takes a person to when the address comes to name it. */
const OWNED_ELSEWHERE = ["third"] as const;
const broughtIntoView: string[] = [];

/** `late` stands for a part of the page that is drawn after the first paint: the section named "second"
 *  is on the page only once it is true, and the hook is told so. */
function Page({ late = true }: { late?: boolean }) {
  useHashSection(SECTIONS, late, OWNED_ELSEWHERE);
  const navigate = useNavigate();
  return (
    <>
      <Link to="#first">to first</Link>
      <Link to="#first" target="_blank">to first in another tab</Link>
      <Link to="#second">to second</Link>
      <Link to="#third">to third</Link>
      <Link to="#elsewhere">to another part</Link>
      <a href="https://example.test/#first">outside</a>
      <button onClick={() => void navigate({ search: "?filter=1", hash: "#first" }, { state: IN_PLACE })}>a filter that names first</button>
      <button onClick={() => void navigate({ search: "?filter=2", hash: "#first" }, { state: IN_PLACE })}>another filter that names first</button>
      <button onClick={() => void navigate(-1)}>back</button>
      <button onClick={() => void navigate(1)}>forward</button>
      <h2 id="first" tabIndex={-1}>First</h2>
      <input aria-label="a control" />
      {late && <h2 id="second" tabIndex={-1}>Second</h2>}
      <h2 id="third" tabIndex={-1}>Third</h2>
    </>
  );
}

const open = (at: string, late = true) => render(<MemoryRouter initialEntries={[at]}><Page late={late} /></MemoryRouter>);
const heading = (name: string) => screen.getByRole("heading", { name });
const control = () => screen.getByRole("textbox", { name: "a control" });

beforeEach(() => {
  broughtIntoView.length = 0;
  Element.prototype.scrollIntoView = function (this: Element) { broughtIntoView.push(this.id); };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("an address that names a section", () => {
  it("puts the keyboard on the section's heading and brings it into view", () => {
    open("/page#first");
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first"]);
  });

  it("does nothing for no hash, another part's hash, or a section the page has not drawn", () => {
    for (const at of ["/page", "/page#elsewhere"]) {
      open(at);
      expect(document.activeElement).toBe(document.body);
      cleanup();
    }
    open("/page#second", false);
    expect(document.activeElement).toBe(document.body);
    expect(broughtIntoView).toEqual([]);
  });

  it("goes to a section once the page has drawn it", () => {
    const page = open("/page#second", false);
    page.rerender(<MemoryRouter initialEntries={["/page#second"]}><Page late /></MemoryRouter>);
    expect(document.activeElement).toBe(heading("Second"));
    expect(broughtIntoView).toEqual(["second"]);
  });

  it("follows a link to another section of the page", () => {
    open("/page#first");
    fireEvent.click(screen.getByRole("link", { name: "to second" }));
    expect(document.activeElement).toBe(heading("Second"));
    expect(broughtIntoView).toEqual(["first", "second"]);
  });
});

describe("the same link again", () => {
  it("takes a person back to the section after they have moved away from it", () => {
    open("/page#first");
    control().focus();
    fireEvent.keyDown(control(), { key: "a" });
    expect(document.activeElement).toBe(control());
    // The address already names the section, so it does not change. The link still works.
    fireEvent.click(screen.getByRole("link", { name: "to first" }));
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first", "first"]);
  });

  it.each([
    ["with Command held", { metaKey: true }],
    ["with Control held", { ctrlKey: true }],
    ["with Shift held", { shiftKey: true }],
    ["with Option held", { altKey: true }],
    ["with another button", { button: 1 }]
  ])("is a plain press only: %s the link opens somewhere else, and this page stays as it is", (_name, how) => {
    open("/page#first");
    control().focus();
    fireEvent.click(screen.getByRole("link", { name: "to first" }), how);
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual(["first"]);
  });

  it("is a link that opens here: one that opens in another tab moves nothing", () => {
    open("/page#first");
    control().focus();
    fireEvent.click(screen.getByRole("link", { name: "to first in another tab" }));
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual(["first"]);
  });

  it("goes back to a heading another part of the page owns, and leaves the first move to that part", () => {
    open("/page");
    // The address comes to name it: not this hook's move to make.
    fireEvent.click(screen.getByRole("link", { name: "to third" }));
    expect(broughtIntoView).toEqual([]);
    expect(document.activeElement).not.toBe(heading("Third"));
    // Its link chosen once more, with the address unchanged: nothing else on the page would move, so this does.
    fireEvent.click(screen.getByRole("link", { name: "to third" }));
    expect(document.activeElement).toBe(heading("Third"));
    expect(broughtIntoView).toEqual(["third"]);
  });

  it("is only a link to this page's own section: a link elsewhere that ends in the same hash moves nothing", () => {
    open("/page#first");
    control().focus();
    const outside = screen.getByRole("link", { name: "outside" });
    outside.addEventListener("click", (event) => event.preventDefault());
    fireEvent.click(outside);
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual(["first"]);
  });
});

describe("a move the page makes in place", () => {
  it("lets the address come to name a section without taking the person to it, then or when a late part arrives", () => {
    const page = open("/page", false);
    control().focus();
    fireEvent.click(screen.getByRole("button", { name: "a filter that names first" }));
    // The keyboard is where it was. The heading did not take it, and nothing was brought into view.
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual([]);
    page.rerender(<MemoryRouter initialEntries={["/page"]}><Page late /></MemoryRouter>);
    expect(broughtIntoView).toEqual([]);
  });

  it("and the section's own link still takes them there afterwards", () => {
    open("/page");
    fireEvent.click(screen.getByRole("button", { name: "a filter that names first" }));
    fireEvent.click(screen.getByRole("link", { name: "to first" }));
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first"]);
  });

  it("counts for the move that made it only: going back or forward to that entry is a visit, and takes them to the section", () => {
    open("/page");
    control().focus();
    fireEvent.click(screen.getByRole("button", { name: "a filter that names first" }));
    expect(document.activeElement).toBe(control());
    // On to another section, then back to the entry the filter made, which still carries the mark.
    fireEvent.click(screen.getByRole("link", { name: "to second" }));
    expect(document.activeElement).toBe(heading("Second"));
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    expect(document.activeElement).toBe(heading("First"));
    // Back again to the page before the filter, and forward onto the marked entry.
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    control().focus();
    fireEvent.click(screen.getByRole("button", { name: "forward" }));
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["second", "first", "first"]);
  });

  it("makes one entry for each edit, all with one hash: going back or forward between two of them is a visit each time", () => {
    open("/page");
    control().focus();
    fireEvent.click(screen.getByRole("button", { name: "a filter that names first" }));
    fireEvent.click(screen.getByRole("button", { name: "another filter that names first" }));
    // Both edits left the keyboard where it was.
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual([]);
    // Back to the first filtered entry. Its address ends in the hash the one just left ended in.
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first"]);
    control().focus();
    fireEvent.click(screen.getByRole("button", { name: "forward" }));
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first", "first"]);
    // An edit made from an entry come back to is in place like any other.
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    control().focus();
    fireEvent.click(screen.getByRole("button", { name: "another filter that names first" }));
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual(["first", "first", "first"]);
  });

  it("going back to the entry the page was opened at is a visit too, where an edit kept its hash", () => {
    open("/page#first");
    expect(broughtIntoView).toEqual(["first"]);
    control().focus();
    fireEvent.click(screen.getByRole("button", { name: "a filter that names first" }));
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual(["first"]);
    fireEvent.click(screen.getByRole("button", { name: "back" }));
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first", "first"]);
  });

  it("does not count for an entry loaded afresh: a filtered section that is reloaded opens at its heading", () => {
    // What a reload restores: the same address, with the state its history entry was given.
    render(<MemoryRouter initialEntries={[{ pathname: "/page", search: "?filter=1", hash: "#first", state: IN_PLACE }]}><Page /></MemoryRouter>);
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first"]);
  });
});

describe("a part of the page that arrives late", () => {
  const laterPart = (page: ReturnType<typeof open>, at: string) =>
    page.rerender(<MemoryRouter initialEntries={[at]}><Page late /></MemoryRouter>);

  it("brings the heading back for a person who is still on it", () => {
    const page = open("/page#first", false);
    laterPart(page, "/page#first");
    expect(document.activeElement).toBe(heading("First"));
    expect(broughtIntoView).toEqual(["first", "first"]);
  });

  it.each([
    ["pressed a key", () => fireEvent.keyDown(window, { key: "Tab" })],
    ["turned a wheel", () => fireEvent.wheel(window)],
    ["pressed a pointer", () => fireEvent.pointerDown(window)],
    ["touched the screen", () => fireEvent.touchStart(window)]
  ])("moves nothing for a person who has %s since", (_name, move) => {
    const page = open("/page#first", false);
    control().focus();
    move();
    laterPart(page, "/page#first");
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual(["first"]);
  });

  it("moves nothing for a person whose keyboard is somewhere else, with no key or pointer to say so", () => {
    // A screen reader can move the keyboard's place without sending the page an event.
    const page = open("/page#first", false);
    control().focus();
    laterPart(page, "/page#first");
    expect(document.activeElement).toBe(control());
    expect(broughtIntoView).toEqual(["first"]);
  });
});

describe("holding the heading in place while the page fills in", () => {
  /** A stand-in for the browser's observer: the test says when the page changed size. */
  class Observer {
    static live: Observer[] = [];
    constructor(private readonly changed: () => void) { Observer.live.push(this); }
    observe() {}
    disconnect() { Observer.live = Observer.live.filter((one) => one !== this); }
    static pageChangedSize() { for (const one of [...Observer.live]) one.changed(); }
  }
  beforeEach(() => {
    Observer.live = [];
    vi.stubGlobal("ResizeObserver", Observer);
    vi.useFakeTimers();
  });

  it("moves at once without waiting for the observer, then again each time the page changes size", () => {
    open("/page#first");
    expect(broughtIntoView).toEqual(["first"]);
    Observer.pageChangedSize();
    Observer.pageChangedSize();
    expect(broughtIntoView).toEqual(["first", "first", "first"]);
  });

  it("ends when the keyboard is somewhere else, with no key or pointer to say so, and does not take what the person is on out of view", () => {
    open("/page#first");
    // A screen reader, or the page itself, puts the keyboard in a control. No event reaches the window.
    control().focus();
    Observer.pageChangedSize();
    expect(broughtIntoView).toEqual(["first"]);
    expect(Observer.live).toEqual([]);
  });

  it("ends at the person's first move", () => {
    open("/page#first");
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(Observer.live).toEqual([]);
    Observer.pageChangedSize();
    expect(broughtIntoView).toEqual(["first"]);
  });

  it(`ends by itself after ${SETTLE_MS / 1000} seconds, for a person who moves without a key or a pointer`, () => {
    open("/page#first");
    act(() => void vi.advanceTimersByTime(SETTLE_MS - 1));
    expect(Observer.live).toHaveLength(1);
    act(() => void vi.advanceTimersByTime(1));
    expect(Observer.live).toEqual([]);
  });

  it("ends when the address moves on or the page is left, and holds one heading at a time", () => {
    const page = open("/page#first");
    fireEvent.click(screen.getByRole("link", { name: "to second" }));
    expect(Observer.live).toHaveLength(1);
    Observer.pageChangedSize();
    expect(broughtIntoView).toEqual(["first", "second", "second"]);
    page.unmount();
    expect(Observer.live).toEqual([]);
  });
});
