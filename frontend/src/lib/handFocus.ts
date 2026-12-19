/** Whether the browser rings this element's focus: it does after the keyboard, and not after a
 *  pointer press. An engine that cannot read `:focus-visible` throws, and is answered as the keyboard. */
function ringed(element: Element): boolean {
  try {
    return element.matches(":focus-visible");
  } catch {
    return true;
  }
}

/**
 * Leave the keyboard's place on a control that stays (#1195). A control that removes itself
 * when pressed (a reset shown only while there is something to reset) drops the focus on
 * `<body>`: nothing is ringed, a screen reader has nothing to read, and where the next Tab
 * starts is each engine's own guess. So in the same press, before it goes, it hands the focus
 * to `to`: the nearest control that will still be there.
 *
 * Only for the keyboard: the focus has to be in `from`, and ringed. A pointer press is left
 * as it was in every engine. Safari does not focus a button pressed with the mouse; Chromium
 * does, with no ring, and handing that focus on could draw one (a select rings however it
 * was focused).
 */
export function handFocus(from: Element | null, to: HTMLElement | null | undefined, options?: FocusOptions) {
  const held = document.activeElement;
  if (held && from?.contains(held) && ringed(held)) to?.focus(options);
}
