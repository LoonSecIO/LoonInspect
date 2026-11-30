import type { PropsWithChildren, ReactNode } from "react";
import { ExplainButton } from "./ExplainMenu";
import { useExplainable, type ExplainTarget } from "./useExplainable";

export function ExplainValue({ target, children }: PropsWithChildren<{ target: ExplainTarget | null }>) {
  const mark = useExplainable(target);
  return mark && target ? <span {...mark}>{children}<ExplainButton target={target} /></span> : children;
}

export function ExplainRow({ target, className, children }: {
  target: ExplainTarget | null; className: string; children: (ask: ReactNode) => ReactNode;
}) {
  const mark = useExplainable(target);
  return <tr {...mark} className={className}>{children(mark && target && <ExplainButton target={target} />)}</tr>;
}
