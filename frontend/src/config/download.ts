import { apiRequest } from "./api";

/** Download an API attachment with its server-assigned filename. */
export async function downloadAttachment(path: string, signal: AbortSignal) {
  let filename: string | undefined;
  const blob = await apiRequest<Blob>(path, {
    responseType: "blob", signal,
    onResponseHeaders: headers => {
      filename = /(?:^|;)\s*filename="([^"\\/]+)"/i.exec(headers.get("Content-Disposition") ?? "")?.[1];
    }
  });
  if (signal.aborted) return;
  if (!filename) throw new Error("missing_attachment_filename");
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}
