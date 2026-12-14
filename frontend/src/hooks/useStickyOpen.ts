import { useState, type SyntheticEvent } from "react";

/**
 * A `<details>` that opens itself when something inside it applies, and is otherwise the
 * operator's. Controlled by the count alone, a disclosure shut under the field being edited
 * the moment its last value was cleared (#1135). So the count only opens it, on arrival and
 * each time it goes from nothing applied to something (Back to a filtered page, a pasted
 * link), and only the operator closes it.
 *
 * Adjusted during render, as React's "adjusting state when a prop changes" has it, so the
 * render that applies a filter is the one that shows it.
 */
export function useStickyOpen(active: boolean) {
  const [open, setOpen] = useState(active);
  const [wasActive, setWasActive] = useState(active);
  if (wasActive !== active) {
    setWasActive(active);
    if (active) setOpen(true);
  }
  return { open, onToggle: (event: SyntheticEvent<HTMLDetailsElement>) => setOpen(event.currentTarget.open) };
}
