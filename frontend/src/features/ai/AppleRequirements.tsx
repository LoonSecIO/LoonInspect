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
 *  a failed check can never sit beside the failure. `checked` says that what is shown answers
 *  the last press of Check requirements: the verdict is then said beside the button (#1326), and
 *  a press that failed can be made again. `n` is its number among the answers the page has had,
 *  by which the block tells what came while it was on the page from what it was put there with. */
export type AppleReading =
  | { requirements: AppleRequirements; checked?: boolean; n?: number }
  | { failure: string; checked?: boolean; n?: number }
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
  automatic = false
}: {
  reading: AppleReading;
  checking: boolean;
  /** Whether a check may be asked for: the switches allow one and this page holds a saved Apple card. */
  canCheck: boolean;
  onCheck: () => void;
  locale: Locale;
  /** Whether device summaries offer Automatic, which can use another service while this card is unmet. */
  automatic?: boolean;
}) {
  const copy = appleRequirementsCopy(locale);
  const requirements = reading && "requirements" in reading ? reading.requirements : null;
  const failure = reading && "failure" in reading ? reading.failure : null;
  // A check that failed can be chosen again, while the page holds a saved card to check
  // (`canCheck`). A read that failed with no press before it says nothing about the card.
  const retry = failure !== null && reading?.checked === true;
  const available = canCheck && (requirements?.saved === true || retry);
  // Said only where it is the reason: a read that failed has its own line above the button.
  const unavailable = !canCheck || requirements?.saved === false;
  // What the block is put on the page with is not news. An alert that is already there when its
  // block appears is read out as if it had just happened, and words put into a status region
  // with the region itself are not reliably read out at all. So a failure and a press's verdict
  // are said only when they came while this block was showing: on a card left and shown again
  // the block starts with neither, and with the three lines if it has them, until the read that
  // showing it starts has landed.
  const [old] = useState(reading?.n);
  const news = reading?.n !== old;
  // A check that counts for nothing because of the card has its own words, and is no verdict.
  const moved = requirements?.cardChanged === true;
  const verdict = news && requirements && reading?.checked && !requirements.measurementError && !moved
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
      {/* No alert is on the page while a check is out. An alert is announced as it appears,
          so a second failure with the same words is said again only if the first one has gone. */}
      {!checking && news && requirements && moved && (
        <p role="alert" className="text-sm text-destructive">
          {requirements.saved ? copy.cardChanged : copy.cardRemoved}
        </p>
      )}
      {!checking && news && requirements?.measurementError && !moved && (
        <p role="alert" className="text-sm text-destructive">
          {copy.measurementError(requirements.measurementError)}
        </p>
      )}
      {!checking && news && failure && (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        {/* While a check is out the button stays a button under the keyboard, whatever else
            changes: it is marked as waiting, and a press does nothing. */}
        <Button variant="outline" className={BUSY} disabled={!available && !checking} aria-disabled={checking || undefined}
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
