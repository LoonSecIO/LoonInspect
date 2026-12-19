// @vitest-environment jsdom
/** Settings › Support › Updates once its read lands (#819): what the last check sent, the answer, and what the next would
 *  send, for statuses as the wire carries them; `updateStatus.test.ts` holds the decisions. Then how the instance is
 *  updated (#820): LoonInspect.app's steps and words from a `mac-app` read, the container's from any other. Nothing is fetched. */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UpdatesBlock } from "@/features/support/UpdatesBlock";
import { SUPPORT_LINKS } from "@/features/support/links";
import { UPDATE_REASONS, type UpdateStatusResponse, type VersionResponse } from "@/features/system/api";
import { ASKED_EVENT, NOT_OFFERED_EVENT } from "@/features/system/inAppUpdate";
import { upgradeCommands } from "@/features/system/updateStatus";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";

const page = vi.hoisted(() => ({ t: null as unknown }));
vi.mock("@/i18n/LocaleContext", () => ({ useLocale: () => ({ t: page.t, locale: page.t === de ? "de" : "en" }) }));
const api = vi.hoisted(() => ({ getUpdateStatus: vi.fn() }));
vi.mock("@/features/system/api", async (actual) => ({ ...(await actual<object>()), ...api }));

const words = en.support.updates;
const PAGE = "https://github.com/LoonSecIO/LoonInspect/releases/tag/v1.2.1";
// The route's answer after a check like the one backend/tests/test_update_status_route_db.py drives: made on day
// 20776 by an instance last answered on day 20775, and answered with v1.2.1. Its bodies' keys in the order sent.
const WIRE = `{"enabled": true, "currentVersion": "2026.11.19+0123abc", "updateAvailable": true, "latestSha": null,
  "checkedAt": "2026-11-19T10:00:00Z", "latestTag": "v1.2.1", "releaseUrl": "${PAGE}", "reason": null,
  "provider": "loonsec", "providerHost": "api.next.loonsec.io", "kind": "container",
  "lastBody": {"contract": "v1", "release": "v1.2.0", "kind": "container", "stage": "collecting", "last": 20775},
  "nextBody": {"contract": "v1", "release": "v1.2.0", "kind": "container", "stage": "collecting", "last": 20776},
  "nextCheckAt": "2026-11-20T07:41:00Z", "noticePending": false}`;
const AFTER: UpdateStatusResponse = JSON.parse(WIRE);

async function open(status: UpdateStatusResponse, installed?: VersionResponse) {
  api.getUpdateStatus.mockResolvedValue(status);
  await act(async () => {
    render(<UpdatesBlock installed={installed} />);
  });
}
/** The JSON text a slot prints, or null when it prints why it has none. */
const printed = (label: string) => screen.getByText(label).closest("figure")?.querySelector("pre")?.textContent ?? null;
const keys = (label: string) => Object.keys(JSON.parse(printed(label) ?? "{}"));

beforeEach(() => {
  page.t = en;
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-11-19T10:00:30Z"));
  api.getUpdateStatus.mockReset();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  for (const name of ["looninspectCanUpdate", "looninspectLastUpdate", "webkit"]) Reflect.deleteProperty(window, name);
  window.dispatchEvent(new Event(ASKED_EVENT));
});

describe("the Updates block says what the check sends", () => {
  it("shows the body the last check sent, as sent, the answer to it, and the next body carrying the day given", async () => {
    await open(AFTER);

    expect(printed(words.sends.lastSent)).toBe(JSON.stringify(JSON.parse(WIRE).lastBody, null, 2));
    expect(keys(words.sends.lastSent)).toEqual(["contract", "release", "kind", "stage", "last"]);
    expect(screen.getByText(words.available("v1.2.1"))).toBeTruthy();
    expect(screen.getByRole("link", { name: /v1\.2\.1/ }).getAttribute("href")).toBe(PAGE);
    expect(printed(words.sends.nextSends)).toContain('"last": 20776');
    expect(screen.getByText("api.next.loonsec.io")).toBeTruthy();
    expect(screen.getByText(words.sends.shape.loonsec)).toBeTruthy();
    expect(screen.queryByText(words.sends.owedNow)).toBeNull();
  });

  it("before the first answer, says nothing was sent and shows a next body with no last", async () => {
    const nextBody = { contract: "v1", release: "v1.2.0", kind: "container", stage: "unclaimed" };
    await open({ ...AFTER, updateAvailable: null, reason: "not_checked", checkedAt: null, lastBody: null, nextBody });

    expect(printed(words.sends.lastSent)).toBeNull();
    expect(screen.getByText(words.sends.none.not_sent)).toBeTruthy();
    expect(keys(words.sends.nextSends)).toEqual(["contract", "release", "kind", "stage"]);
  });

  it("asking a GitHub-shaped address, shows no body on either side and says why", async () => {
    await open({ ...AFTER, provider: "github", providerHost: "api.github.com", lastBody: null, nextBody: null });

    expect([printed(words.sends.lastSent), printed(words.sends.nextSends)]).toEqual([null, null]);
    expect(screen.getAllByText(words.sends.none.github)).toHaveLength(2);
    expect(screen.getByText(words.sends.shape.github)).toBeTruthy();
  });

  it("with the check off, still shows what the last check sent, and that nothing is sent next", async () => {
    await open({ ...AFTER, reason: "disabled", updateAvailable: null, checkedAt: null, nextBody: null, nextCheckAt: null });

    expect(keys(words.sends.lastSent)).toEqual(["contract", "release", "kind", "stage", "last"]);
    expect(printed(words.sends.nextSends)).toBeNull();
    expect(screen.getAllByText(words.sends.none.off)).toHaveLength(2); // the next body, and the next check
  });
});

// LoonInspect.app's answer (#820): the same check, sent with kind mac-app.
const APP: UpdateStatusResponse = { ...AFTER, kind: "mac-app", lastBody: { ...AFTER.lastBody, kind: "mac-app" },
  nextBody: { ...AFTER.nextBody, kind: "mac-app" } };
const CONTAINERS = /docker|compose|\.env|container/i;
const drawn = () => document.body.textContent ?? "";
const linked = (name: string) => screen.getByRole("link", { name: new RegExp(name) }).getAttribute("href");

describe("from LoonInspect.app, the block says how the app is updated (#820)", () => {
  it("with an update available, prints the app's steps and links the release's page, and nothing of the container's", async () => {
    await open(APP);

    expect([...document.querySelectorAll("ol > li")].map((step) => step.textContent)).toEqual(words.app.steps);
    expect(linked(words.app.releasePage)).toBe(PAGE);
    expect(linked(words.app.rollbackLink)).toBe(SUPPORT_LINKS.macAppUpdates);
    for (const sentence of [words.app.help, words.app.stepsIntro, words.app.selfHostedOnly]) expect(screen.getByText(sentence)).toBeTruthy();
    expect(drawn()).not.toMatch(CONTAINERS);
    expect(document.querySelectorAll("pre")).toHaveLength(2); // the two bodies, and no commands
  });

  const states: [string, Partial<UpdateStatusResponse>][] = [
    ...UPDATE_REASONS.map((reason): [string, Partial<UpdateStatusResponse>] => [reason, { updateAvailable: null, reason }]),
    ["a check owed now", { nextCheckAt: "2026-11-19T09:59:00Z" }],
    ["no moment drawn yet", { nextCheckAt: null }],
    ["no release page named", { releaseUrl: null }]
  ];
  it.each(states)("reads without docker, compose, .env or container: %s", async (_, over) => {
    await open({ ...APP, ...over });

    expect(drawn()).not.toMatch(CONTAINERS);
  });

  it.each(Object.keys(words.app.reasons) as (keyof typeof words.app.reasons)[])("says the app's own sentence for %s", async (reason) => {
    await open({ ...APP, updateAvailable: null, reason });

    expect(screen.getByText(words.app.reasons[reason])).toBeTruthy();
  });

  it("says the check is off by the menu item, or the app's environment, and that shell.log says which", () => {
    // Its opening is the container's, which troubleshooting.md §10 and §25 step 9 both quote.
    expect(words.app.reasons.disabled).toMatch(/^Checking is off: LoonInspect › Check for Updates Daily .*the app's environment.*shell\.log/);
  });

  it("with no release page named, links the list of releases", async () => {
    await open({ ...APP, releaseUrl: null });

    expect(linked(words.releasesPage)).toBe(SUPPORT_LINKS.releases);
  });

  it("says what Check for Updates… sends and to whom, and that only a person sends it, before it is sent (#1087)", async () => {
    await open(APP);

    expect(screen.getByText(words.app.inApp)).toBeTruthy();
    for (const said of [en.support.updates.app.inApp, de.support.updates.app.inApp]) {
      expect(said).toMatch(/github\.com.*release-assets\.githubusercontent\.com/);
      expect(said).toContain("User-Agent: LoonInspect/<version> Sparkle/<version>");
      expect(said).toContain("Accept-Language");
      expect(said).toContain("Check for Updates Daily");
      // github.com's first answer sets its own cookies, and Sparkle's downloader sends them back: none may be denied.
      expect(said).not.toMatch(/no cookie|ohne Cookie/i);
    }
    expect(en.support.updates.app.inApp).toContain("Only a person choosing Check for Updates… sends them");
    expect(de.support.updates.app.inApp).toContain("Nur wer Check for Updates… wählt, sendet sie");
    expect(en.support.updates.app.inApp).toContain("github.com sets cookies of its own, two of them for a year");
    expect(de.support.updates.app.inApp).toContain("github.com setzt eigene Cookies, zwei davon für ein Jahr");
  });

  it("has every one of its words in both languages, as many steps in each, and none of the container's", () => {
    for (const t of [en, de]) expect(JSON.stringify([t.support.updates.app, t.system.updateAppSteps, t.system.updateAppRelease])).not.toMatch(CONTAINERS);
    expect(de.support.updates.app.steps).toHaveLength(words.app.steps.length);
  });
});

it("draws neither kind's steps when the read fails, since only the read says which kind this is", async () => {
  api.getUpdateStatus.mockRejectedValue(new Error("unreachable"));
  await act(async () => {
    render(<UpdatesBlock />);
  });

  expect(screen.getByText(words.errorLoading)).toBeTruthy();
  expect(screen.queryByText(words.stepsHeading) ?? screen.queryByText(words.app.stepsHeading)).toBeNull();
});

describe("from a container, the block reads as it did before (#820)", () => {
  it("prints the compose steps, dump first, and the container's rollback, and none of the app's words", async () => {
    await open(AFTER);

    expect([...document.querySelectorAll("pre")].at(-1)?.textContent).toBe(upgradeCommands("v1.2.1").join("\n"));
    for (const sentence of [words.help, words.stepsHeading, words.stepsIntro, words.selfHostedOnly]) expect(screen.getByText(sentence)).toBeTruthy();
    expect(linked(words.rollbackLink)).toBe(SUPPORT_LINKS.rollbackDocs);
    expect(document.querySelector("ol")).toBeNull();
    expect(drawn()).not.toContain(words.app.stepsHeading);
    expect(drawn()).not.toContain(words.app.inApp);
  });

  it.each(UPDATE_REASONS)("says the container's own sentence for %s", async (reason) => {
    await open({ ...AFTER, updateAvailable: null, reason });

    expect(screen.getByText(words.reasons[reason])).toBeTruthy();
  });

  it("keeps the disabled sentence word for word", async () => {
    await open({ ...AFTER, updateAvailable: null, reason: "disabled", nextBody: null, nextCheckAt: null });

    expect(screen.getByText("Checking is off: UPDATE_CHECK=false is set for this container, so nothing is asked and no notice " +
      "appears. To turn it on, remove that line from the .env file beside docker-compose.yml and run docker compose up -d.")).toBeTruthy();
  });
});

/** The window as LoonInspect.app's shell leaves it (#1088): `can` undefined is a browser's, which gets no value. */
function shellSays(can: boolean | undefined, last?: object) {
  const postMessage = vi.fn();
  if (can !== undefined) Object.defineProperty(window, "looninspectCanUpdate", { value: can, configurable: true });
  if (last) Object.defineProperty(window, "looninspectLastUpdate", { value: Object.freeze(last), configurable: true });
  Object.defineProperty(window, "webkit", { value: { messageHandlers: { looninspectUpdate: { postMessage } } }, configurable: true });
  return postMessage;
}
const RECORD = { at: "2026-12-10T04:00:00Z", from: "1.6.0", fromBuild: "10600.72.1", asked: "1.6.1", askedBuild: "10601.80.1" };
const at = new Date(RECORD.at).toLocaleString("en");
const said = (sentence: string) => drawn().includes(sentence);
const showsFeedSentence = () => act(() => void window.dispatchEvent(new Event(NOT_OFFERED_EVENT)));

describe("in LoonInspect.app's own window, the block asks the app (#1088)", () => {
  it("where its updater started: says so, shows the installed version, and Check for Updates… sends the one message", async () => {
    const postMessage = shellSays(true);
    await open(APP, { version: "2026.11.19+0123abc", kind: "mac-app", appVersion: "1.6.0", appBuild: "10600.72.1" });

    expect(screen.getByText(words.app.here.can)).toBeTruthy();
    expect(screen.getByText("1.6.0 (10600.72.1)")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: en.system.checkForUpdates }));
    expect(postMessage.mock.calls).toEqual([[null]]);
    expect([...document.querySelectorAll("ol > li")].map((step) => step.textContent)).toEqual(words.app.steps); // by hand, still
  });

  it("says the finding's sentence once the app says its check found nothing newer, until the next check begins", async () => {
    shellSays(true);
    await open(APP);
    const sentence = "LoonSec's update service names v1.2.1, and the signed feed does not offer it for the Mac app yet, so there is " +
      "nothing to install from here. The feed decides what this app installs.";
    expect(said(sentence)).toBe(false);

    showsFeedSentence();
    expect(screen.getByText(sentence)).toBeTruthy();
    act(() => void window.dispatchEvent(new Event(ASKED_EVENT)));
    expect(said(sentence)).toBe(false);
  });

  it("says nothing of the feed when the update service names nothing newer", async () => {
    shellSays(true);
    await open({ ...APP, updateAvailable: false });
    showsFeedSentence();

    expect(said("the signed feed does not offer it")).toBe(false);
  });

  it.each([
    ["installed", { ...RECORD, now: "1.6.1", nowBuild: "10601.80.1", installed: true },
      `The update of ${at} installed 1.6.1 (10601.80.1) in place of 1.6.0 (10600.72.1).`],
    ["not installed", { ...RECORD, now: "1.6.0", nowBuild: "10600.72.1", installed: false },
      `The update of ${at} set out to replace 1.6.0 (10600.72.1) with 1.6.1 (10601.80.1), and this is 1.6.0 (10600.72.1): it was not ` +
      "installed. logs/shell.log says why in its in-app update: lines (troubleshooting.md §51)."],
    ["no update before this launch", undefined, words.app.lastUpdate.none]
  ])("says what the last update did: %s", async (_, last, sentence) => {
    shellSays(true, last);
    await open(APP);

    expect(screen.getByText(sentence)).toBeTruthy();
  });

  it.each([
    [false, words.app.here.cannot],
    [undefined, words.app.here.browser]
  ])("where the shell said %s, says why and keeps the three steps, with no button", async (can, why) => {
    shellSays(can);
    await open(APP);

    expect(screen.getByText(why)).toBeTruthy();
    expect(document.querySelectorAll("ol > li")).toHaveLength(3);
    expect(screen.queryByRole("button")).toBeNull();
    expect(said(words.app.lastUpdate.none)).toBe(false);
  });

  it.each([true, false, undefined])("under an organization's profile (#1115), where the shell said %s: who updates the app, the version installed and the next step, and nothing that installs a second copy", async (can) => {
    shellSays(can);
    await open({ ...APP, enabled: false, updateAvailable: null, reason: "managed", nextBody: null, nextCheckAt: null },
      { version: "2026.11.19+0123abc", kind: "mac-app", appVersion: "1.7.0", appBuild: "10700.90.1" });

    for (const sentence of [words.app.managed.help, words.app.managed.reason, words.app.managed.heading, words.app.managed.steps])
      expect(screen.getByText(sentence)).toBeTruthy();
    expect(screen.getByText("1.7.0 (10700.90.1)")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    expect(document.querySelectorAll("ol > li")).toHaveLength(0);
    expect(screen.queryByRole("link", { name: new RegExp(words.app.releasePage) })).toBeNull();
    for (const sentence of [words.app.help, words.app.stepsHeading, words.app.inApp, words.app.reasons.disabled, words.reasons.managed,
      ...Object.values(words.app.here)]) expect(said(sentence)).toBe(false);
    expect(drawn()).not.toMatch(CONTAINERS);
    expect(screen.getAllByText(words.sends.none.managed)).toHaveLength(2); // the next body and the next check
  });

  it("under an organization's profile, still says what the last update did", async () => {
    shellSays(false, { ...RECORD, now: "1.6.1", nowBuild: "10601.80.1", installed: true });
    await open({ ...APP, enabled: false, updateAvailable: null, reason: "managed", nextBody: null, nextCheckAt: null });

    expect(screen.getByText(`The update of ${at} installed 1.6.1 (10601.80.1) in place of 1.6.0 (10600.72.1).`)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("under an organization's profile, says it in German on a German page, and none of it in English", async () => {
    page.t = de;
    const dm = de.support.updates.app.managed;
    shellSays(false);
    await open({ ...APP, enabled: false, updateAvailable: null, reason: "managed", nextBody: null, nextCheckAt: null });

    for (const sentence of [dm.help, dm.reason, dm.heading, dm.steps]) expect(screen.getByText(sentence)).toBeTruthy();
    for (const sentence of Object.values(words.app.managed)) expect(said(sentence)).toBe(false);
    const [e, d] = [en.support.updates, de.support.updates];
    for (const [english, german] of [...Object.keys(e.app.managed).map((k) => [e.app.managed[k as keyof typeof e.app.managed],
      d.app.managed[k as keyof typeof d.app.managed]]), [e.reasons.managed, d.reasons.managed], [e.sends.none.managed, d.sends.none.managed]])
      expect(Boolean(german) && german !== english).toBe(true);
  });

  it("from a container, says nothing of the app's window", async () => {
    shellSays(true);
    await open(AFTER);

    expect(screen.queryByRole("button")).toBeNull();
    for (const why of Object.values(words.app.here)) expect(said(why)).toBe(false);
  });

  it("says each of these in German on a German page, and none of them in English", async () => {
    page.t = de;
    const dw = de.support.updates.app;
    shellSays(true, { ...RECORD, now: "1.6.0", nowBuild: "10600.72.1", installed: false });
    await open(APP);
    showsFeedSentence();

    for (const sentence of [dw.here.can, dw.notOffered("v1.2.1"),
      dw.lastUpdate.notInstalled(new Date(RECORD.at).toLocaleString("de"), "1.6.0 (10600.72.1)", "1.6.1 (10601.80.1)", "1.6.0 (10600.72.1)")]) expect(screen.getByText(sentence)).toBeTruthy();
    // The German sentences name the menu's item in English, as the menu is; the button is German.
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Nach Updates suchen …"]);
    for (const sentence of [words.app.here.can, words.app.notOffered("v1.2.1")]) expect(said(sentence)).toBe(false);
  });

  it("has each new sentence in German, and not the English one, so no German page falls back to English", () => {
    const [e, d] = [en.support.updates.app, de.support.updates.app];
    const pairs = [...(["can", "cannot", "browser"] as const).map((k) => [e.here[k], d.here[k]]), [e.notOffered("v1"), d.notOffered("v1")],
      [e.notOffered(null), d.notOffered(null)], [e.lastUpdate.installed("t", "a", "b"), d.lastUpdate.installed("t", "a", "b")],
      [e.lastUpdate.notInstalled("t", "a", "b", "c"), d.lastUpdate.notInstalled("t", "a", "b", "c")], [e.lastUpdate.none, d.lastUpdate.none],
      [en.system.checkForUpdates, de.system.checkForUpdates], [en.system.updateIcon("v1"), de.system.updateIcon("v1")],
      [en.system.updateIcon(null), de.system.updateIcon(null)]];
    for (const [english, german] of pairs) expect(Boolean(german) && german !== english).toBe(true);
  });
});
