// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useCopy } from "./useCopy";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it.each(["missing", "denied"])("reports a %s clipboard, allows retry and clears the result on another record", async reason => {
  const writeText = vi.fn().mockRejectedValueOnce(new DOMException("Denied")).mockResolvedValue(undefined);
  vi.stubGlobal("navigator", reason === "missing" ? {} : { clipboard: { writeText } });
  const view = renderHook((id: string) => useCopy(id), { initialProps: "first" });
  await act(() => view.result.current.copy("sample"));
  expect(view.result.current.failed).toBe(true);
  vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
  await act(() => view.result.current.copy("sample"));
  expect(view.result.current.copied).toBe(true);
  expect(view.result.current.failed).toBe(false);
  view.rerender("second");
  expect(view.result.current.copied).toBeFalsy();
});

it("a delayed failure cannot displace a newer success", async () => {
  let reject!: (reason: Error) => void;
  const pending = new Promise<void>((_, fail) => { reject = fail; });
  const writeText = vi.fn().mockReturnValueOnce(pending).mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  const { result } = renderHook(() => useCopy("token-id"));
  await act(async () => {
    const first = result.current.copy("a");
    await result.current.copy("b");
    reject(new Error("denied"));
    await first;
  });
  expect(result.current.copied).toBe(true);
});
