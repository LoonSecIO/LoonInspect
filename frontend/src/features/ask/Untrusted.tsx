// The one component that draws text from a run (#1169): a question, a record's value, a tool's
// arguments, the model's words, a server's sentence.
//
// Such text comes from outside. A Mac's name, an application's name and an extension attribute's
// value are whatever someone set them to, and the model's words are the model's. So it is drawn as
// text and nothing else:
//
// - a React text node, never markup, and never a link, an image or a style built from it;
// - inside `<bdi>`, so a right-to-left override in it cannot reorder the page's own words around it;
// - with each character that does not show drawn as its code (`U+202E`), so nothing in it is hidden.
//   That is the one place the page changes how a value looks.
import { Fragment } from "react";
import { cn } from "@/lib/utils";

// Characters that draw nothing or steer what is drawn, as ranges of code points: controls (but tab
// and line feed), soft hyphen, the combining grapheme joiner, the direction marks, overrides and
// isolates, zero-width characters, line and paragraph separators, blank fillers (Hangul, Khmer and
// braille among them), the Mongolian and the general variation selectors, interlinear marks, the
// musical format controls and the tag block.
const UNSEEN: readonly (readonly [number, number])[] = [
  [0x0000, 0x0008], [0x000b, 0x001f], [0x007f, 0x009f], [0x00ad, 0x00ad], [0x034f, 0x034f], [0x061c, 0x061c],
  [0x115f, 0x1160], [0x17b4, 0x17b5], [0x180b, 0x180f], [0x200b, 0x200f], [0x2028, 0x202e], [0x2060, 0x206f],
  [0x2800, 0x2800], [0x3164, 0x3164], [0xfe00, 0xfe0f], [0xfeff, 0xfeff], [0xffa0, 0xffa0], [0xfff9, 0xfffb],
  [0x1d173, 0x1d17a], [0xe0000, 0xe007f], [0xe0100, 0xe01ef],
];

// U+FE0F asks for the picture form of the character before it, and many ordinary names hold it: a red
// heart is two characters, the heart and U+FE0F. Straight after a pictograph it is left as it is, since
// there it does only what it is for and a code after every emoji would hide the name it sits in.
// Anywhere else (after a letter or a digit, after another character that does not show, first in a
// text) it draws nothing and would make two different names read the same, so it is shown as its code.
const PICTURE_FORM = 0xfe0f;
const PICTOGRAPH = /^\p{Extended_Pictographic}$/u;

type Shown = string | { code: string };

/** `text` as the page draws it: its visible stretches, and a code for each character that does not show. */
function shown(text: string): Shown[] {
  const parts: Shown[] = [];
  let visible = "";
  let before = "";
  for (const character of text) {
    const point = character.codePointAt(0) ?? 0;
    const asItIs = point === PICTURE_FORM ? PICTOGRAPH.test(before) : !UNSEEN.some(([from, to]) => point >= from && point <= to);
    before = character;
    if (asItIs) {
      visible += character;
      continue;
    }
    if (visible) parts.push(visible);
    visible = "";
    parts.push({ code: `U+${point.toString(16).toUpperCase().padStart(4, "0")}` });
  }
  if (visible) parts.push(visible);
  return parts;
}

interface UntrustedProps {
  text: string;
  /** Fixed-width type: a field path, a value, a call's arguments. */
  mono?: boolean;
  /** A bordered box of its own, so a value that reads like a sentence cannot pass for the page's words. */
  boxed?: boolean;
  /** The language of a server sentence shown in a page of another language. */
  lang?: string;
  className?: string;
}

export function Untrusted({ text, mono = false, boxed = false, lang, className }: UntrustedProps) {
  return (
    <bdi
      lang={lang}
      className={cn(
        "whitespace-pre-wrap [overflow-wrap:anywhere]",
        mono && "font-mono text-[0.9em]",
        boxed && "inline-block max-w-full rounded border bg-muted/40 px-1.5 py-0.5 align-baseline",
        className
      )}
    >
      {shown(text).map((part, index) =>
        typeof part === "string" ? (
          <Fragment key={index}>{part}</Fragment>
        ) : (
          <span key={index} data-unseen className="mx-px rounded bg-amber-500/20 px-0.5 font-mono text-[0.8em] text-foreground">
            {part.code}
          </span>
        )
      )}
    </bdi>
  );
}
