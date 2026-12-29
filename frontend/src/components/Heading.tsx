import { createContext, useContext, type HTMLAttributes, type PropsWithChildren } from "react";

/** How many levels down the headings under this point are drawn. */
const Down = createContext(0);

/**
 * Draws every `Heading` inside it one level further down (#1396).
 *
 * A page that becomes a section of another page keeps its own outline: its title is written as level
 * 1 and its parts as 2 and 3, and under this they are drawn as 2, 3 and 4. So the page's headings stay
 * in order for a reader who moves by heading, wherever the page is drawn.
 */
export function HeadingsDown({ children }: PropsWithChildren) {
  return <Down.Provider value={useContext(Down) + 1}>{children}</Down.Provider>;
}

/** A heading at `level` as its own page counts it, drawn as many levels down as `HeadingsDown` says. */
export function Heading({ level, ...rest }: { level: 1 | 2 | 3 | 4 } & HTMLAttributes<HTMLHeadingElement>) {
  const Tag = `h${Math.min(6, level + useContext(Down))}` as "h1" | "h2" | "h3" | "h4" | "h5" | "h6";
  return <Tag {...rest} />;
}
