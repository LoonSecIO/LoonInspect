import { useLocale } from "@/i18n/LocaleContext";
import type { Result } from "./pressResult";

/** The result of a press, beside the control that was pressed. The status region is on the page before there is
 *  anything in it, because a screen reader announces a change to a region it already knows. An alert is
 *  announced as it appears. */
export function ActionResult({ result }: { result: Result | null }) {
  const { locale } = useLocale();
  const line = result && (
    <p className={`text-sm font-medium ${result.failed ? "text-destructive" : "text-foreground"}`}>
      {result.text}{" "}
      <time className="whitespace-nowrap font-normal" dateTime={result.at.toISOString()}>
        {result.at.toLocaleTimeString(locale)}
      </time>
    </p>
  );
  return (
    <>
      <div role="status">{result?.failed ? null : line}</div>
      {result?.failed && <div role="alert">{line}</div>}
    </>
  );
}
