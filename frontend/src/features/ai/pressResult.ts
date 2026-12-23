/** What one press on Settings › AI came to: the sentence, whether it failed, and when. The time is what tells
 *  a second Save from the first (#1204). */
export interface Result {
  text: string;
  failed: boolean;
  at: Date;
}

export const came = (text: string): Result => ({ text, failed: false, at: new Date() });
export const failed = (text: string): Result => ({ text, failed: true, at: new Date() });

/** A button whose request is out: marked unavailable, and still in the tab order, so the keyboard keeps its place. */
export const BUSY = "aria-disabled:cursor-not-allowed aria-disabled:opacity-50";
