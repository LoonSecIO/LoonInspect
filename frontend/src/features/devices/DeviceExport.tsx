import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/config/api";
import { downloadAttachment } from "@/config/download";
import { useLocale } from "@/i18n/LocaleContext";

export function DeviceExport({ query, total }: { query: string; total: number | null }) {
  const { t } = useLocale();
  const words = t.devices;
  const active = useRef<AbortController | null>(null);
  const [state, setState] = useState<"idle" | "preparing" | "done" | "refused">("idle");
  const [detail, setDetail] = useState<string | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function start() {
    if (active.current || total === null) return;
    const request = new AbortController();
    active.current = request;
    setState("preparing");
    try {
      await downloadAttachment(`/devices/export.csv?${query}`, request.signal);
      if (!request.signal.aborted) setState("done");
    } catch (error) {
      if (!request.signal.aborted) {
        setDetail(error instanceof ApiError ? error.detail : null);
        setState("refused");
      }
    } finally {
      active.current = null;
    }
  }

  return <div className="space-y-1">
    <Button variant="outline" disabled={total === null || state === "preparing"} onClick={() => void start()}>
      {state === "preparing" ? words.preparingCsv : total === null ? words.exportCsv : words.exportCount(total)}
    </Button>
    {state === "done" && <p role="status">{words.csvStarted}</p>}
    {state === "refused" && <p role="alert">{detail ?? words.csvFailed}</p>}
  </div>;
}
