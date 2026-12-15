import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { apiRequest } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";

interface ReadProps<T> {
  path: string;
  error: string;
  children: (data: T) => ReactNode;
}

/** Only mount a read while the operator has the relevant panel open. Each path
 * has its own state, so changing objects also drops any revealed script. */
export function TrackingRead<T>(props: ReadProps<T>) {
  return <Read key={props.path} {...props} />;
}

function Read<T>({ path, error, children }: ReadProps<T>) {
  const { t: { tracking: w } } = useLocale();
  const [response, setResponse] = useState<{ data: T } | "error" | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    apiRequest<T>(path, { signal, cache: "no-store" }).then(
      data => { if (!signal.aborted) setResponse({ data }); },
      () => { if (!signal.aborted) setResponse("error"); }
    );
    return () => controller.abort();
  }, [path, attempt]);

  if (!response) return <p role="status" className="text-muted-foreground">{w.loading}</p>;
  if (response === "error") return (
    <div role="alert" className="flex flex-wrap items-center gap-2 text-destructive">
      {error}
      <Button variant="outline" size="sm" onClick={() => { setResponse(null); setAttempt(attempt + 1); }}>{w.retry}</Button>
    </div>
  );
  return children(response.data);
}
