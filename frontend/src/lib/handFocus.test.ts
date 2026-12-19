// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { handFocus } from "./handFocus";

function page() {
  document.body.innerHTML = '<div id="group"><button id="reset">Reset</button></div><button id="stays">Stays</button>';
  return { group: document.getElementById("group")!, reset: document.getElementById("reset")!, stays: document.getElementById("stays")! };
}
afterEach(() => { document.body.innerHTML = ""; });

it("hands the focus on only from the control that holds it", () => {
  const { group, reset, stays } = page();
  handFocus(reset, stays); // Pressed without taking the focus, as Safari presses a button with the mouse.
  expect(document.activeElement).toBe(document.body);
  reset.focus();
  handFocus(stays, stays); // The focus is somewhere else.
  handFocus(reset, null); // Nowhere to hand it.
  expect(document.activeElement).toBe(reset);
  handFocus(group, stays); // Held by a control inside `from`.
  expect(document.activeElement).toBe(stays);
});

it("moves nothing after a pointer press, which rings no focus", () => {
  const { reset, stays } = page();
  const press = (ring: () => boolean) => { reset.focus(); vi.spyOn(reset, "matches").mockImplementation(ring); handFocus(reset, stays); return document.activeElement; };
  expect(press(() => false)).toBe(reset); // Chromium focuses a pressed button, with no ring: the press is left as it was.
  expect(press(() => { throw new SyntaxError(":focus-visible"); })).toBe(stays); // An engine that cannot say is answered as the keyboard.
});
