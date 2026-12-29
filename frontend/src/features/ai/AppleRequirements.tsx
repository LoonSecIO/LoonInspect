import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { Locale } from "@/i18n/LocaleContext";
import type { AppleCheck, AppleRequirements } from "./api";
import { appleRequirementsCopy } from "./appleRequirementsCopy";
import { BUSY } from "./pressResult";

// The Apple card's Requirements block (#1185). From 1.8.0 Apple's on-device model is used only
// when the Mac that runs fm serve is on macOS 27.2 or later, has an M2 or newer chip and has a
// context window of at least 8,192 tokens that LoonInspect measured. The server judges all three
// (backend/app/core/apple_requirements.py) and refuses every call to the card while one is not
// met; this block is where an administrator reads which one, and what to do about it.

/** The read, or the sentence for why there is none: one value, so a verdict that was true before
 *  a failed check can never sit beside the failure. `checked` says that what is shown is the
 *  answer to the last press of Check requirements, for the card as it is still saved: the
 *  verdict is then said beside the button (#1326), and a press that failed can be made again. */
export type AppleReading =
  | { requirements: AppleRequirements; checked?: boolean }
  | { failure: string; checked?: boolean }
  | null;

const TONE: Record<AppleCheck["state"], string> = {
  pass: "bg-primary/10 text-primary",
  fail: "bg-destructive/10 text-destructive",
  unverified: "bg-muted text-muted-foreground"
};

/** The block itself: the paragraph that is always shown, one line per requirement, the button. */
export function AppleRequirementsBlock({
  reading,
  checking,
  canCheck,
  onCheck,
  locale,
  builtIn = false,
  automatic = false
}: {
  reading: AppleReading;
  checking: boolean;
  canCheck: boolean;
  onCheck: () => void;
  locale: Locale;
  /** Whether device summaries offer Automatic, which can use another service while this card is unmet. */
  automatic?: boolean;
  builtIn?: boolean;
}) {
  const copy = appleRequirementsCopy(locale, builtIn);
  const requirements = reading && "requirements" in reading ? reading.requirements : null;
  const failure = reading && "failure" in reading ? reading.failure : null;
  // A check that failed can be chosen again, and the button under the keyboard stays a button:
  // the card was saved when it was pressed, and is still that card. That holds while the retry is
  // out as well, when `checked` is gone until its answer comes. A read that failed with no press
  // before it says nothing about the card.
  const retry = failure !== null && (checking || reading?.checked === true);
  const available = canCheck && (requirements?.saved === true || retry);
  // Said only where it is the reason: a read that failed has its own line above the button.
  const unavailable = !canCheck || requirements?.saved === false;
  // What a press came to is said by the block that showed it being measured. A block shown again
  // later starts with nothing to say: a status region made with its words in it is not announced.
  const [watched, setWatched] = useState(checking);
  if (checking && !watched) setWatched(true);
  const verdict = watched && requirements && reading?.checked && !requirements.measurementError
    ? (requirements.met ? copy.checkMet : copy.checkUnmet)
    : null;
  return (
    <div className="space-y-3 rounded-lg border bg-card p-4">
      <h2 className="font-semibold">{copy.heading}</h2>
      <p className="max-w-3xl text-sm text-muted-foreground">{copy.intro(automatic)}</p>
      {requirements && (
        <ul className="space-y-2">
          {requirements.checks.map((check) => (
            <li key={check.name} className="flex items-start gap-3 text-sm">
              <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${TONE[check.state]}`}>
                {copy.state[check.state]}
              </span>
              <span>{copy.lines[check.code](check, check.measuredAt ? new Date(check.measuredAt).toLocaleString(locale) : null)}</span>
            </li>
          ))}
        </ul>
      )}
      {/* Neither alert is on the page while a check is out. An alert is announced as it appears,
          so a second failure with the same words is said again only if the first one has gone. */}
      {!checking && requirements?.measurementError && (
        <p role="alert" className="text-sm text-destructive">
          {copy.measurementError(requirements.measurementError)}
        </p>
      )}
      {!checking && failure && (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" className={BUSY} disabled={!available} aria-disabled={checking || undefined}
          onClick={() => { if (available && !checking) onCheck(); }}>
          {copy.check}
        </Button>
        <span role="status" className="text-sm text-muted-foreground">
          {checking ? copy.checking : verdict}
        </span>
      </div>
      {unavailable && !checking && <p className="text-xs text-muted-foreground">{copy.checkUnavailable}</p>}
    </div>
  );
}
