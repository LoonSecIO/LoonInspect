// @vitest-environment jsdom
/** What the page reads from LoonInspect.app's shell, and the one message it sends it (#1088). The shell's side, that a
 *  message is read for who sent it and never for what, is macos/tests/window/UpdateHarness.swift's. */

import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ASKED_EVENT, askToUpdate, lastUpdate, NOT_OFFERED_EVENT, updateHere, useFeedOffersNothingNewer } from "@/features/system/inAppUpdate";

/** The window as the shell leaves it: `can` undefined is a browser's, which gets no value. */
function shellSays(can: boolean | undefined, last?: unknown) {
  const postMessage = vi.fn();
  if (can !== undefined) Object.defineProperty(window, "looninspectCanUpdate", { value: can, configurable: true });
  if (last !== undefined) Object.defineProperty(window, "looninspectLastUpdate", { value: last, configurable: true });
  Object.defineProperty(window, "webkit", { value: { messageHandlers: { looninspectUpdate: { postMessage } } }, configurable: true });
  return postMessage;
}
afterEach(() => {
  for (const name of ["looninspectCanUpdate", "looninspectLastUpdate", "webkit"]) Reflect.deleteProperty(window, name);
  window.dispatchEvent(new Event(ASKED_EVENT));
});

describe("what this window can do", () => {
  it.each([
    [true, "can"],
    [false, "cannot"],
    [undefined, "browser"]
  ] as const)("reads %s as %s", (can, here) => {
    shellSays(can);
    expect(updateHere()).toBe(here);
  });

  it("reads anything but true or false as a browser's window", () => {
    Object.defineProperty(window, "looninspectCanUpdate", { value: "true", configurable: true });
    expect(updateHere()).toBe("browser");
  });
});

describe("the one message", () => {
  it("is one post of null: no version, no address, nothing the shell could read", () => {
    const postMessage = shellSays(true);
    askToUpdate();

    expect(postMessage).toHaveBeenCalledTimes(1);
    expect(postMessage.mock.calls[0]).toEqual([null]);
  });

  it.each([false, undefined])("is not sent where the shell said %s, even with a handler to post to", (can) => {
    const postMessage = shellSays(can);
    askToUpdate();

    expect(postMessage).not.toHaveBeenCalled();
  });

  it("does nothing, and does not throw, where WebKit gave the page no handler", () => {
    Object.defineProperty(window, "looninspectCanUpdate", { value: true, configurable: true });
    expect(() => askToUpdate()).not.toThrow();
  });
});

describe("the last update, as the shell hands it in the launch after one", () => {
  const record = { at: "2026-12-10T04:00:00Z", from: "1.6.0", fromBuild: "10600.72.1", asked: "1.6.1", askedBuild: "10601.80.1",
    now: "1.6.1", nowBuild: "10601.80.1", installed: true };

  it("reads the record the shell defines", () => {
    shellSays(true, Object.freeze({ ...record }));
    expect(lastUpdate()).toEqual(record);
  });

  it.each([
    ["none", undefined],
    ["null", null],
    ["a field missing", { ...record, askedBuild: undefined }],
    ["installed not a boolean", { ...record, installed: "yes" }]
  ])("reads %s as no record", (_, last) => {
    shellSays(true, last);
    expect(lastUpdate()).toBeNull();
  });
});

describe("what the shell says a person's check found", () => {
  it("is nothing until the shell says the feed offers nothing newer, and nothing again once a check begins", () => {
    const { result } = renderHook(() => useFeedOffersNothingNewer());
    expect(result.current).toBe(false);

    act(() => void window.dispatchEvent(new Event(NOT_OFFERED_EVENT)));
    expect(result.current).toBe(true);

    act(() => void window.dispatchEvent(new Event(ASKED_EVENT)));
    expect(result.current).toBe(false);
  });
});
