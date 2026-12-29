import { useRef, useState } from "react";

/** Keep feedback with the record that was copied. Never retain the copied value in state. */
export function useCopy(id: string | undefined) {
  const latest = useRef(0);
  const [result, setResult] = useState<{ id: string; copied: boolean } | null>(null);
  async function copy(value: string) {
    if (!id) return;
    const request = ++latest.current;
    setResult(null);
    try {
      await navigator.clipboard.writeText(value);
      if (request === latest.current) setResult({ id, copied: true });
    } catch {
      if (request === latest.current) setResult({ id, copied: false });
    }
  }
  return { copy, copied: result?.id === id && result?.copied, failed: result?.id === id && result?.copied === false };
}
