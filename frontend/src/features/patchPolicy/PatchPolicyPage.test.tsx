// @vitest-environment jsdom
/** Posture › Patch policy after its reads land (#614): which mode the page draws, what the source
 *  toggle offers and refuses, what the slider and the pager ask for, and every way a walk can fail
 *  to be shown, in English and German. The reads are stubbed (`/apps`, the walk, Jamf's catalog);
 *  the replays the fallback reads are the files that ship with the build, generated from the local ledger under schema 3. */

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { PERMISSIONS, type AuthUser } from "@/features/auth/types";
import { listApplications, type Application } from "@/features/devices/applicationsApi";
import { LegacyPolicyLink } from "./VulnerabilitiesLayout";
import { PatchPolicyPage } from "@/features/patchPolicy/PatchPolicyPage";
import { planningFixture, CHECK_DETAIL, DEFINITIONS_FIXTURE, FLAG_OFF_SENTENCE, NO_TITLE_SENTENCE, appFixture, appsFixture, openApp, walkFixture } from "@/features/patchPolicy/testing/walkFixtures";
import type { PatchPolicyWalk, WalkAnswer, WalkSource } from "@/features/patchPolicy/walk";
import { patchPolicyEnglish, patchPolicyGerman } from "@/features/patchPolicy/copy";
import { POLICY_DEFINITION_IDS } from "@/features/patchPolicy/definitions";
import { SLIDER_STOPS } from "@/features/patchPolicy/replay";
import { walkEnglish, walkGerman } from "@/features/patchPolicy/walkCopy";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";

const locale = vi.hoisted(() => ({ current: "en" as "en" | "de" }));
vi.mock("@/i18n/LocaleContext", async () => {
  const { en: english } = await import("@/i18n/en");
  const { de: german } = await import("@/i18n/de");
  return { useLocale: () => ({ t: locale.current === "de" ? german : english, locale: locale.current }) };
});
const feedApi = vi.hoisted(() => ({ getPatchPolicyApps: vi.fn() }));
vi.mock("@/features/support/patchPolicyFeed", async (actual) => ({ ...(await actual<object>()), ...feedApi }));
const walkApi = vi.hoisted(() => ({ getPatchPolicyWalk: vi.fn() }));
vi.mock("@/features/patchPolicy/walk", async (actual) => ({ ...(await actual<object>()), ...walkApi }));
const jamfApi = vi.hoisted(() => ({ listJamfPatchTitles: vi.fn() }));
vi.mock("@/features/jamfPatch/api", () => jamfApi);
// Inventory is read only by the planning panel, and only for a reader who may see devices and apps.
vi.mock("@/features/devices/applicationsApi", () => ({ listApplications: vi.fn() }));
// The shipped replays load as they are, unless a test hands the fallback a hand-made schema-3 file.


function Address() {
  return <output data-testid="address">{useLocation().search}</output>;
}

async function open(search = "", path = "/posture/patch-policy") {
  render(
    <MemoryRouter initialEntries={[`${path}${search}`]}>
      <Routes>
        <Route path="/posture/patch-policy" element={<LegacyPolicyLink />} />
        <Route path="/posture/vulnerabilities/patch-policy" element={<><PatchPolicyPage /><Address /></>} />
      </Routes>
    </MemoryRouter>
  );
  await settle();
}
/** Lets every stubbed read, and the dynamic import of a replay file, land. */
async function settle() {
  for (let round = 0; round < 6; round += 1) await act(async () => { await new Promise((done) => setTimeout(done, 0)); });
}
/** The page's words with every tag a space, so a sentence matches across the spans that style it. */
const text = () =>
  document.body.innerHTML
    .replace(/<[^>]+>/g, " ")
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/&gt;/g, ">")
    .replace(/&lt;/g, "<")
    .replace(/&amp;/g, "&")
    .replace(/\s+/g, " ")
    .replace(/ ([.,;:)])/g, "$1");
const address = () => new URLSearchParams(screen.getByTestId("address").textContent ?? "");
const asked = () => walkApi.getPatchPolicyWalk.mock.calls.map(([query]) => new URLSearchParams(query as string));
const button = (name: string | RegExp) => screen.getByRole("button", { name });

beforeEach(() => {
  locale.current = "en";
  jamfApi.listJamfPatchTitles.mockResolvedValue({ items: [{ name: "Example", bundleId: "com.example.app" }, { name: "Other App", bundleId: "com.example.other" }] });
  feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture());
  walkApi.getPatchPolicyWalk.mockResolvedValue({ walk: walkFixture() } satisfies WalkAnswer);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe.each(["en", "de"] as const)("title search in %s", language => {
  it.each(["examples", "feed"] as const)("separates available, catalog-only and unknown titles in %s mode", async mode => {
    locale.current = language;
    const copy = language === "en" ? patchPolicyEnglish : patchPolicyGerman;
    jamfApi.listJamfPatchTitles.mockResolvedValue({ items: [
      { name: "Other App", bundleId: "com.example.other" },
      { name: "Other App Enterprise", bundleId: "com.example.other" }
    ] });
    const undated = appFixture({ app: "undated", name: "Undated title", bundleIds: [] });
    undated.sources.public = undated.sources.jamf;
    const examples = mode === "examples";
    feedApi.getPatchPolicyApps.mockResolvedValue(examples
      ? appsFixture(null, { state: "never", docId: null, asOf: null })
      : appsFixture([undated, appFixture()]));
    await open();
    expect(screen.getByText(examples ? copy.exampleCoverage(4) : copy.feedCoverage(1))).toBeTruthy();
    if (examples) {
      expect(screen.getByRole("link", { name: copy.feedStatus }).getAttribute("href")).toBe("/settings/support#patch-policy-data");
    } else {
      expect(screen.getByRole("list", { name: copy.missingDates }).textContent).toContain("Undated title");
    }
    const search = screen.getByRole("searchbox");
    fireEvent.change(search, { target: { value: examples ? " FIREFOX " : "examp" } });
    const available = screen.getByRole("list", { name: copy.availableTitles });
    fireEvent.click(available.querySelector("button")!);
    expect(address().get("app")).toBe(examples ? "firefox" : "example");
    fireEvent.change(search, { target: { value: "enterprise" } });
    const catalog = screen.getByRole("list", { name: copy.catalogOnly });
    expect(catalog.textContent).toContain(copy.matchingTitle("Other App Enterprise"));
    expect(catalog.querySelector("button")).toBeNull();
    expect(screen.getByText(copy.unknownExposure)).toBeTruthy();
    fireEvent.change(search, { target: { value: "no such title" } });
    expect(screen.getByText(copy.appNoMatches)).toBeTruthy();
    expect(screen.queryByText(copy.unknownExposure)).toBeNull();
  });
});

describe("without LoonSec's data, the page falls back to the reference replays", () => {
  it("says the data has not arrived, in the feed's own sentence, and draws the build’s replay", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture(null, { state: "never", docId: null, asOf: null }));
    await open();
    expect(text()).toContain(walkEnglish.fallback(en.support.patchPolicyFeed.states.never));
    await waitFor(() => expect(text()).toContain(patchPolicyEnglish.referenceTitle), { timeout: 5000 });
    expect(text()).toContain("Release dates: The wireshark/wireshark repository's tags on GitLab");
    expect(walkApi.getPatchPolicyWalk).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /Public/ })).toBeNull();
  });

  it.each([
    ["firefox", "en"], ["chrome", "en"], ["thunderbird", "en"], ["chrome", "de"],
  ] as const)("draws the shipped %s replay in %s", async (app, language) => {
    locale.current = language;
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture(null, { state: "never", docId: null, asOf: null }));
    await open(`?app=${app}`);
    const copy = language === "de" ? patchPolicyGerman : patchPolicyEnglish;
    await screen.findByText(copy.referenceTitle, {}, { timeout: 15000 });
    if (app === "chrome") expect(text()).toContain("Google Chrome");
  }, 20000);

  it("says an exchange that named only patch_walk/1 needs no update here, and falls back", async () => {
    // patch_walk/1 is never published (ruled 2026-11-27): a build offered only it says so in words,
    // walks nothing and draws the fallback, which is never a parity refusal.
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture(null, { state: "algorithm_unknown", detail: "patch_walk/1", docId: null, asOf: null }));
    await open();
    const sentence = `${en.support.patchPolicyFeed.states.algorithmOlder("patch_walk/2", "patch_walk/1")} ${en.support.patchPolicyFeed.noCopy}`;
    expect(text()).toContain(walkEnglish.fallback(sentence));
    expect(text()).toContain("Nothing on this instance needs updating");
    expect(text()).not.toContain("update LoonInspect");
    await waitFor(() => expect(text()).toContain(patchPolicyEnglish.referenceTitle), { timeout: 5000 });
    expect(walkApi.getPatchPolicyWalk).not.toHaveBeenCalled();
  });

  it("says this organization shares no data, when that is why", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture(null, { state: "tier_off", docId: null, asOf: null }));
    await open();
    expect(text()).toContain(walkEnglish.fallback(en.support.patchPolicyFeed.states.tier_off));
  });

  it("says a failed read of the data's state is a failed read, not missing data, and still falls back to the replays", async () => {
    feedApi.getPatchPolicyApps.mockRejectedValue(new ApiError(500, null));
    await open();
    expect(text()).toContain(walkEnglish.appsFailed(500));
    await waitFor(() => expect(text()).toContain(patchPolicyEnglish.referenceTitle), { timeout: 5000 });
    feedApi.getPatchPolicyApps.mockRejectedValue(new TypeError("Failed to fetch"));
    cleanup();
    await open();
    expect(text()).toContain("(no answer)");
  });

  it("says a failed Jamf catalog leaves only the replays listed", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture(null, { state: "never", docId: null, asOf: null }));
    jamfApi.listJamfPatchTitles.mockRejectedValue(new ApiError(500, null));
    await open();
    expect(text()).toContain(en.patchPolicy.catalogFailed);
    expect(text()).not.toContain(walkEnglish.catalogFailed);
    await waitFor(() => expect(text()).toContain(patchPolicyEnglish.referenceTitle), { timeout: 5000 });
  });

  it("says it is reading before either answer lands", async () => {
    feedApi.getPatchPolicyApps.mockReturnValue(new Promise(() => {}));
    await open();
    expect(text()).toContain(walkEnglish.appsLoading);
    expect(text()).not.toContain("A reference analysis");
  });
});

describe("with LoonSec's data, the page walks it", () => {
  it("opens on the first app's default track, over Public, for two years, at the first stop, 0 days", async () => {
    await open();
    expect(asked()).toHaveLength(1);
    expect(Object.fromEntries(asked()[0])).toEqual({ app: "example", track: "example/4.4", source: "public", years: "2" });
    expect(button(/^Public/).getAttribute("aria-pressed")).toBe("true");
    expect(text()).toContain("One hypothetical Mac that runs Example 4.4, held on its 4.4 line, walked day by day from 2025-01-01 to 2025-01-10");
    expect(text()).toContain("Release dates: Example release tags (fixture).");
    expect(text()).toContain(walkEnglish.clockLine);
    expect(text()).toContain("2 of 3 vulnerabilities never seen");
    expect(text()).toContain("Open CVEs per day, at 0 days");
    expect(text()).toContain(patchPolicyEnglish.policySaid("0d"));
    expect(text()).toContain("Every release is installed on the date the release-date source above gives it.");
    // The slider's own button, the first of the two (the table of every stop has the other).
    expect(screen.getAllByRole("button", { name: "0 days" })[0].getAttribute("aria-pressed")).toBe("true");
  });

  it("keeps resolving a saved address's stop, which now means the days waited", async () => {
    // ?policy=7d was the 7-day stop before 2026-11-27's ruling and still is: seven days waited now.
    await open("?policy=7d");
    expect(text()).toContain("Open CVEs per day, at 7 days");
    expect(text()).toContain("Every release is installed 7 days after the date the release-date source above gives it.");
    expect(screen.getAllByRole("button", { name: "7 days" })[0].getAttribute("aria-pressed")).toBe("true");
    cleanup();
    // The two new stops are addresses too; a stop the page does not have opens on the first.
    await open("?policy=3d");
    expect(text()).toContain("Open CVEs per day, at 3 days");
    cleanup();
    await open("?policy=2d");
    expect(text()).toContain("Open CVEs per day, at 0 days");
    expect(asked()).toHaveLength(3);
  });

  it("lists the data's apps, and shows another catalog app as no reference yet once it is searched for", async () => {
    await open();
    expect(button(/Example\s*In LoonSec's data/)).toBeTruthy();
    expect(text()).not.toContain("Other App");
    expect(text()).toContain(patchPolicyEnglish.appsSearchHint);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "other" } });
    expect(text()).toContain("Other App");
    expect(text()).toContain(walkEnglish.appNoReference);
  });

  it("draws an unavailable source disabled, with its sentence and the instance's words for a report", async () => {
    await open();
    expect((button(/^Jamf/) as HTMLButtonElement).disabled).toBe(true);
    expect((button(/^Fleet/) as HTMLButtonElement).disabled).toBe(true);
    expect(text()).toContain(`Jamf: ${walkEnglish.reasons.no_title({ app: "Example", track: "Example 4.4", source: "", sourceId: "jamf" })}`);
    expect(text()).toContain(walkEnglish.serverSaid(NO_TITLE_SENTENCE));
    // The Fleet flag's sentence is the instance's own, word for word, so it is printed once.
    expect(text()).toContain(`Fleet: ${FLAG_OFF_SENTENCE}`);
    expect(text()).not.toContain(walkEnglish.serverSaid(FLAG_OFF_SENTENCE));
  });

  it("asks for the Jamf walk when Jamf is picked, and says its dates are read on this instance", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    walkApi.getPatchPolicyWalk.mockImplementation((query: string) =>
      Promise.resolve({ walk: walkFixture({ source: new URLSearchParams(query).get("source") as "public" | "jamf" | "fleet" }) })
    );
    await open();
    fireEvent.click(button(/^Jamf/));
    await settle();
    expect(address().get("source")).toBe("jamf");
    expect(asked().at(-1)?.get("source")).toBe("jamf");
    expect(text()).toContain("Release dates: this instance's copy of Jamf's public patch catalog (Example, Example 4.4).");
    expect(text()).toContain(walkEnglish.readHere);
    fireEvent.click(button(/^Fleet/));
    await settle();
    expect(text()).toContain(walkEnglish.fleetNote);
    expect(text()).toContain("These are Fleet's dates, not the vendor's (fixture note).");
  });

  it("moves along the slider without asking again", async () => {
    await open();
    fireEvent.click(screen.getAllByRole("button", { name: "30 days" })[0]);
    await settle();
    expect(address().get("policy")).toBe("30d");
    expect(text()).toContain("1 of 3 vulnerabilities never seen");
    expect(text()).toContain("Open CVEs per day, at 30 days");
    expect(asked()).toHaveLength(1);
  });

  it("asks for the next page of CVEs, and starts again at the first when the window changes", async () => {
    walkApi.getPatchPolicyWalk.mockImplementation((query: string) => {
      const page = Number(new URLSearchParams(query).get("page") ?? 1);
      return Promise.resolve({ walk: walkFixture({ cves_page: { page, page_size: 200, pages: 3, total: 450 } }) });
    });
    await open();
    expect(text()).toContain("Page 1 of 3 · 450 CVEs");
    fireEvent.click(screen.getAllByRole("button", { name: "Next" })[0]);
    await settle();
    expect(address().get("page")).toBe("2");
    expect(asked().at(-1)?.get("page")).toBe("2");
    expect(text()).toContain("Page 2 of 3 · 450 CVEs");
    fireEvent.click(button("3 years"));
    await settle();
    expect(address().get("page")).toBeNull();
    expect(asked().at(-1)?.get("years")).toBe("3");
    expect(asked().at(-1)?.get("page")).toBeNull();
  });

  it("asks for an aligned window, and names the source left out with its reason", async () => {
    walkApi.getPatchPolicyWalk.mockResolvedValue({
      walk: walkFixture({
        window: {
          requested: { years: 2, since: "2023-01-10", until: "2025-01-10" },
          since: "2025-01-01",
          until: "2025-01-10",
          days: 10,
          shortened_by: [{ reason: "common_window", date: "2025-01-01", sentence: "The view is aligned to the days every compared timeline covers." }],
          aligned: { sources: ["public"], since: "2025-01-01", until: "2025-01-10", left_out: [{ source: "fleet", reason: "flag_off", sentence: FLAG_OFF_SENTENCE }] }
        }
      })
    });
    await open();
    fireEvent.click(screen.getByRole("checkbox"));
    await settle();
    expect(address().get("align")).toBe("common");
    expect(asked().at(-1)?.get("align")).toBe("common");
    expect(text()).toContain("You asked for 2 years; this view covers 2025-01-01 to 2025-01-10 because it is aligned to the days every compared source covers.");
    expect(text()).toContain(`Fleet is left out: ${FLAG_OFF_SENTENCE}`);
  });

  it("names each cut of a shortened window in the reader's words, and the instance's under Evidence", async () => {
    const sentence = "Example 4.4 begins with 4.4.0 on 2024-08-28, and the 60-day stop needs 60 days of it.";
    walkApi.getPatchPolicyWalk.mockResolvedValue({
      walk: walkFixture({
        window: { requested: { years: 3, since: "2022-01-10", until: "2025-01-10" }, since: "2025-01-01", until: "2025-01-10", days: 10, shortened_by: [{ reason: "line_start", date: "2025-01-01", sentence }] }
      })
    });
    await open("?years=3");
    expect(text()).toContain("You asked for 3 years; this view covers 2025-01-01 to 2025-01-10 because the held line begins later");
    expect(text()).toContain(sentence);
  });

  it("says a reason that cuts both ends of the window once, and the instance's sentence for it once, marked as the instance's", async () => {
    const sentence = "The view is aligned to the days every compared timeline covers.";
    walkApi.getPatchPolicyWalk.mockResolvedValue({
      walk: walkFixture({
        window: {
          requested: { years: 2, since: "2023-01-10", until: "2025-01-10" },
          since: "2025-01-01",
          until: "2025-01-09",
          days: 9,
          // align=common cuts the start and the end for one reason, with one sentence each time.
          shortened_by: [
            { reason: "common_window", date: "2025-01-01", sentence },
            { reason: "common_window", date: "2025-01-09", sentence }
          ],
          aligned: { sources: ["public"], since: "2025-01-01", until: "2025-01-09", left_out: [] }
        }
      })
    });
    await open("?align=common");
    expect(text()).toContain("this view covers 2025-01-01 to 2025-01-09 because it is aligned to the days every compared source covers.");
    expect(text().split(walkEnglish.windowReasons.common_window)).toHaveLength(2);
    expect(text()).toContain(walkEnglish.serverSaid(sentence));
    expect(text().split(sentence)).toHaveLength(2);
    cleanup();
    locale.current = "de";
    await open("?align=common");
    expect(text().split(walkGerman.windowReasons.common_window)).toHaveLength(2);
    // The instance's English sentence is marked as the instance's, as a refusal's is.
    expect(text()).toContain(walkGerman.serverSaid(sentence));
    expect(text().split(sentence)).toHaveLength(2);
  });

  it("marks every sentence Evidence prints from the instance as the instance's, in English and German", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk: walkFixture({ source: "fleet" }) } satisfies WalkAnswer);
    await open("?source=fleet");
    expect(text()).toContain(walkEnglish.serverSaid("These are Fleet's dates, not the vendor's (fixture note)."));
    expect(text()).toContain(walkEnglish.serverSaid(CHECK_DETAIL));
    cleanup();
    locale.current = "de";
    await open("?source=fleet");
    expect(text()).toContain(walkGerman.serverSaid("These are Fleet's dates, not the vendor's (fixture note)."));
    expect(text()).toContain(walkGerman.serverSaid(CHECK_DETAIL));
  });

  it("keeps both of two choices made before the page draws again", async () => {
    // E2E wave 4: an app, then a source, clicked quickly left the old app with the new source.
    // useSearchParams hands an updater the address of the last render; the page builds on its own.
    const other = { ...openApp(), app: "other", name: "Other App", bundleIds: ["com.example.other"] };
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp(), other]));
    await open();
    expect(address().get("app")).toBeNull();
    act(() => {
      button(/Other App\s*In LoonSec's data/).click();
      button(/^Fleet/).click();
    });
    await settle();
    expect(address().get("app")).toBe("other");
    expect(address().get("source")).toBe("fleet");
    expect(asked().at(-1)?.get("app")).toBe("other");
    expect(asked().at(-1)?.get("source")).toBe("fleet");
    // And the next choice builds on both.
    fireEvent.click(button("3 years"));
    await settle();
    expect(Object.fromEntries(address())).toEqual({ app: "other", source: "fleet", years: "3", calendar: "reference" });
  });

  it("says a window LoonSec has no check for is shown because another matched", async () => {
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk: walkFixture({ check: { state: "unchecked_window", detail: "LoonSec has no check for a 3-year window of Example; it is shown because the 2-year walk matched." } }) });
    await open("?years=3");
    expect(text()).toContain(walkEnglish.uncheckedWindow(2, "Example"));
    expect(text()).toContain("LoonSec has no check for a 3-year window of Example; it is shown because the 2-year walk matched.");
  });

  it("names the walk it is reading by the track's label alone, which already begins with the app's name", async () => {
    walkApi.getPatchPolicyWalk.mockReturnValue(new Promise(() => {}));
    await open();
    expect(text()).toContain(walkEnglish.walkLoading("Example 4.4", "Public"));
    expect(text()).toContain("Walking Example 4.4 over Public…");
    expect(text()).not.toContain("Example Example");
  });

  it("says with the joined versions how many of a channel LoonSec's data does not walk were set aside", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    const walk = walkFixture({ source: "jamf" });
    walk.inputs.timeline = {
      ...walk.inputs.timeline,
      other_channel: 3,
      other_channels: [{ channel: "esr", label: "Example ESR", source: "https://example.test/esr.json", count: 3, versions: ["128.1.0", "128.2.0", "128.3.0"] }],
      note: null
    };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
    await open("?source=jamf");
    expect(text()).toContain(walkEnglish.channelSetAside(3, "Example ESR", 4));
    expect(text()).toContain("Example ESR, set aside: 128.1.0, 128.2.0, 128.3.0");
    // Said once: the instance counts them and leaves the words to the page.
    expect(text().split("set aside: LoonSec's data does not walk that channel yet")).toHaveLength(2);
    // One version is said in the singular, and an answer from an older instance says nothing of channels.
    walk.inputs.timeline = { ...walk.inputs.timeline, other_channel: 1, other_channels: [{ channel: "esr", label: "Example ESR", source: "", count: 1, versions: ["128.1.0"] }], note: null };
    cleanup();
    await open("?source=jamf");
    expect(text()).toContain("1 version of Example ESR set aside: LoonSec's data does not walk that channel yet, so it is neither walked nor counted as unmatched");
    const older = { ...walk.inputs.timeline };
    delete older.other_channel;
    delete older.other_channels;
    walk.inputs.timeline = older;
    cleanup();
    await open("?source=jamf");
    expect(text()).not.toContain("set aside: LoonSec's data");
  });

  it("splits the never stop's never seen into those already fixed in the version it keeps and those outside every NVD range", async () => {
    const walk = walkFixture();
    walk.policies.never = { ...walk.policies.never, never_seen: 120, never_seen_outside_affected_range: 113 };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
    await open("?policy=never");
    expect(text()).toContain(patchPolicyEnglish.neverStays("4.4.1", 120, 113));
    expect(text()).toContain(
      "A device that never updates stays on 4.4.1. Of the 120 never seen, 7 were already fixed in 4.4.1, so the device never ran a version they affect. The other 113 fall outside every range NVD names: either they affect only other versions, or NVD names no range for 4.4.1's line, since NVD often stops naming a line once it reaches end of life. They do not show the device was safe (troubleshooting.md §33 step 11)."
    );
    // In its place, not beside it: `outside` would say those 113 never affect this Mac.
    expect(text()).not.toContain("Under “Never”");
    cleanup();
    await open("?policy=30d");
    expect(text()).not.toContain("A device that never updates stays on");
    expect(text()).toContain("Under “30 days”, the Mac stayed outside the affected range for 1 CVE (1 never seen in total)");
  });

  it("says how each fix was dated beside the CVE, and counts the fixes so dated under Evidence", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    const walk = walkFixture({ source: "fleet" });
    // Fleet's first dated day is 2024-10-01 (`inputs.timeline.first`): a fix dated by a version Fleet
    // first carried that day is older than Fleet's history, and the page says so.
    const [first, second, third] = walk.cves;
    first.fix_dated_by = [
      { line: "4.4", fix: "4.4.3", named: null, dated_as: "4.4.3", on: "2025-01-09", how: "fix" },
      { line: "4.4", fix: "4.4.3", named: "4.4.2.9", dated_as: "4.4.3", on: "2025-01-09", how: "fix" }
    ];
    // A fix Fleet dates itself on its first day is the fix and its date, with no word about Fleet's
    // history: the note is for a fix older than the history, dated by the first version it holds.
    second.fix_dated_by = [
      { line: "4.4", fix: "4.4.2", named: null, dated_as: "4.4.4", on: "2024-10-01", how: "next_dated" },
      { line: "4.4", fix: "4.4.1", named: null, dated_as: "4.4.1", on: "2024-10-01", how: "fix" }
    ];
    third.fix_dated_by = [
      { line: "4.2", fix: null, named: "4.2.9", dated_as: null, on: null, how: "undated" },
      { line: "4.4", fix: "4.4.2", named: null, dated_as: "4.4.5", on: "2024-12-03", how: "next_dated" },
      { line: "4.4", fix: "4.4.7", named: null, dated_as: null, on: null, how: "undated" },
      // A `how` a later instance may add is printed as the walk spells it, never as one this build knows.
      { line: "4.4", fix: "4.4.9", named: null, dated_as: null, on: null, how: "later_word" as never }
    ];
    walk.counts = { ...walk.counts, fix_dating: { fix: 3, next_dated: 2, undated: 2 } };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
    await open("?source=fleet");
    // Under each CVE, a full-width list with one item per entry, not a seventh column.
    expect(text()).toContain(walkEnglish.fixDatedLead("CVE-2099-0001", 2));
    expect(text()).toContain(walkEnglish.fixDatedLead("CVE-2099-0003", 4));
    expect(screen.getAllByRole("columnheader").map((each) => each.textContent)).not.toContain("Fix, as this source dates it");
    const listed = (cve: string) =>
      Array.from(screen.getByText(walkEnglish.fixDatedLead(cve, cve === "CVE-2099-0003" ? 4 : 2)).parentElement!.querySelectorAll("li")).map((each) => each.textContent);
    // Two entries at one version (the fix, then NVD's bound that lands there) are two items.
    expect(listed("CVE-2099-0001")).toEqual(["4.4.3, dated 2025-01-09", "4.4.3, dated 2025-01-09 (NVD names 4.4.2.9)"]);
    expect(listed("CVE-2099-0003")).toHaveLength(4);
    // A fix the source dates itself: the fix and its date, and nothing more; NVD's own version beside it where it differs.
    expect(text()).toContain("4.4.3, dated 2025-01-09 4.4.3, dated 2025-01-09 (NVD names 4.4.2.9)");
    expect(text()).toContain(`${walkEnglish.fixNextDated("4.4.2", "4.4.4", "2024-10-01")} Fleet's history begins here 4.4.1, dated 2024-10-01`);
    // Dated later than the source's first day: no word about its history.
    expect(text()).toContain(walkEnglish.fixNextDated("4.4.2", "4.4.5", "2024-12-03"));
    expect(text().split("history begins here")).toHaveLength(2);
    expect(text()).toContain(`${walkEnglish.fixNone("4.2")} (NVD names 4.2.9)`);
    expect(text()).toContain(walkEnglish.fixUndated("4.4.7", "4.4"));
    expect(text()).toContain("4.4.9 (later_word)");
    expect(text()).not.toContain(walkEnglish.fixUndated("4.4.9", "4.4"));
    expect(text()).toContain(`Fixes dated ${walkEnglish.fixDating(3, 2, 2)}`);

    // An answer from an instance older than the ruling carries neither: no line under a CVE, and no Evidence row.
    cleanup();
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk: walkFixture({ source: "fleet" }) } satisfies WalkAnswer);
    await open("?source=fleet");
    expect(text()).not.toContain("Fixes dated");
    expect(text()).not.toContain("dated by the fix itself");
    expect(text()).not.toContain("as this source dates");
  });

  it("says a set-aside channel it cannot count nowhere, rather than 'undefined versions'", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    const walk = walkFixture({ source: "jamf" });
    walk.inputs.timeline = {
      ...walk.inputs.timeline,
      other_channels: [{ channel: "esr", label: "Example ESR", source: "https://example.test/esr.json", versions: ["128.1.0"] } as never]
    };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
    await open("?source=jamf");
    expect(text()).not.toContain("undefined");
    expect(text()).not.toContain("set aside: LoonSec's data");
  });

  it("says a failed or empty Jamf catalog leaves only the data's apps listed, not the replays", async () => {
    jamfApi.listJamfPatchTitles.mockRejectedValue(new ApiError(500, null));
    await open();
    expect(text()).toContain(walkEnglish.catalogFailed);
    expect(text()).not.toContain(en.patchPolicy.catalogFailed);
    expect(text()).not.toContain("reference replay");
    cleanup();
    jamfApi.listJamfPatchTitles.mockResolvedValue({ items: [] });
    await open();
    expect(text()).toContain(walkEnglish.catalogEmpty);
    expect(text()).not.toContain(en.patchPolicy.catalogEmpty);
  });

  it("says a page past the end of the CVE list is past it, and offers the last page", async () => {
    let pages = 1;
    walkApi.getPatchPolicyWalk.mockImplementation((query: string) => {
      const page = Number(new URLSearchParams(query).get("page") ?? 1);
      const past = page > pages ? { cves: [] } : {};
      return Promise.resolve({ walk: walkFixture({ ...past, cves_page: { page, page_size: 200, pages, total: pages === 1 ? 3 : 1100 } }) });
    });
    await open("?page=2");
    expect(asked().at(-1)?.get("page")).toBe("2");
    expect(text()).toContain(walkEnglish.pastEnd(2, 1, 3));
    expect(text()).toContain("Page 2 is past the end of this list: it holds 3 CVEs on 1 page.");
    expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
    fireEvent.click(button("Show page 1"));
    await settle();
    expect(address().get("page")).toBeNull();
    expect(asked().at(-1)?.get("page")).toBeNull();
    expect(text()).toContain("CVE-2099-0001");
    expect(text()).not.toContain("past the end");

    cleanup();
    pages = 6;
    await open("?page=7");
    expect(text()).toContain("Page 7 is past the end of this list: it holds 1100 CVEs on 6 pages.");
    // The pager would read "Page 7 of 6"; the sentence and its button stand in for it.
    expect(text()).not.toContain("Page 7 of 6");
    fireEvent.click(button("Show page 6"));
    await settle();
    expect(address().get("page")).toBe("6");
    expect(text()).toContain("Page 6 of 6 · 1100 CVEs");
  });

  it("says under Evidence that only the public, unaligned view is the walk that was checked", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    const alignedWindow: PatchPolicyWalk["window"] = {
      requested: { years: 2, since: "2023-01-10", until: "2025-01-10" },
      since: "2025-01-01",
      until: "2025-01-10",
      days: 10,
      shortened_by: [{ reason: "common_window", date: "2025-01-01", sentence: "The view is aligned to the days every compared timeline covers." }],
      aligned: { sources: ["public", "jamf", "fleet"], since: "2025-01-01", until: "2025-01-10", left_out: [] }
    };
    walkApi.getPatchPolicyWalk.mockImplementation((query: string) => {
      const request = new URLSearchParams(query);
      const aligned = request.get("align") === "common" ? { window: alignedWindow } : {};
      return Promise.resolve({ walk: walkFixture({ source: request.get("source") as WalkSource, ...aligned }) });
    });
    await open();
    expect(text()).toContain(`${walkEnglish.evidenceCheck} ${walkEnglish.checks.matched} ${walkEnglish.serverSaid(CHECK_DETAIL)}`);
    for (const source of [/^Jamf/, /^Fleet/]) {
      fireEvent.click(button(source));
      await settle();
      expect(text()).toContain(`${walkEnglish.evidenceCheck} ${walkEnglish.checkedByPublic} ${walkEnglish.serverSaid(CHECK_DETAIL)}`);
      expect(text()).not.toContain(walkEnglish.checks.matched);
      // The detail beneath names the walk that was checked; the page's own words do not name it again.
      expect(text().split("over 2 years")).toHaveLength(2);
    }
    fireEvent.click(button(/^Public/));
    fireEvent.click(screen.getByRole("checkbox"));
    await settle();
    expect(asked().at(-1)?.get("source")).toBe("public");
    expect(asked().at(-1)?.get("align")).toBe("common");
    expect(text()).toContain(walkEnglish.checkedByPublic);
    expect(text()).not.toContain(walkEnglish.checks.matched);
  });

  it("prints each row's clock, and Evidence counts both clocks", async () => {
    await open();
    expect(text()).toContain("2025-01-06 first detectable");
    expect(text()).toContain("2025-01-02 NVD publication");
    // The KEV cell may wrap beside its date, never inside it (a date breaks at its hyphens).
    expect(text()).toContain("listed 2025-01-08");
    expect(screen.getByText("2025-01-08").className).toContain("whitespace-nowrap");
    expect(screen.getAllByText("2025-01-06").some((each) => each.tagName === "SPAN" && each.className.includes("whitespace-nowrap"))).toBe(true);
    expect(text()).toContain("2 counted from the first day they were detectable, 1 from NVD publication.");
    expect(text()).toContain("fixture-doc-0001");
    expect(text()).toContain("fixture-digest-timeline");
    expect(text()).toContain("fixture-input-0001");
    expect(text()).toContain("fixture-run-0001");
  });

  it("says when the data held is old, above the walk", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([appFixture()], { state: "stale" }));
    await open();
    // The instance judged the fixture's last build (2025-01-11) stopped (`publisherRunning: false`), and the page says so.
    expect(text()).toContain("Showing patch-policy data dated 2025-01-11, more than three days old: LoonSec's publisher last ran on 2025-01-11, more than three days ago");
    expect(asked()).toHaveLength(1);
  });

  it("names the stale copy's cause the instance judged, not the one this browser's clock would", async () => {
    // A build of 2025-01-11 is years old by this browser's clock; the instance says it judged the
    // publisher running, and the page follows the instance, as its own sentence does.
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([appFixture()], { state: "stale", publisherRunning: true }));
    await open();
    expect(text()).toContain("LoonSec's publisher last ran on 2025-01-11, but its NVD data has not advanced since 2025-01-11");
  });

  it("asks nothing for a source the address names and the instance cannot date", async () => {
    await open("?source=fleet");
    expect(walkApi.getPatchPolicyWalk).not.toHaveBeenCalled();
    expect(text()).toContain(walkEnglish.notWalked("Fleet"));
    expect(button(/^Fleet/).getAttribute("aria-pressed")).toBe("true");
  });

  it("keeps Public as the default when it cannot date the track, says why, and walks nothing until a source is picked", async () => {
    const app = openApp();
    jamfApi.listJamfPatchTitles.mockResolvedValue({ items: [
      { name: "Other App", bundleId: "com.example.other" },
      { name: "Other App Enterprise", bundleId: "com.example.other" }
    ] });
    const undated = "LoonSec's patch-policy data lists Example's versions without public release dates.";
    const none = { ...app.sources.public, available: false, state: "no_public_dates", sentence: undated, tracks: app.sources.public.tracks.map((each) => ({ ...each, available: false, state: "no_public_dates", sentence: undated })) };
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([{ ...app, sources: { ...app.sources, public: none } }]));
    await open();
    expect(button(/^Public/).getAttribute("aria-pressed")).toBe("true");
    expect((button(/^Public/) as HTMLButtonElement).disabled).toBe(true);
    expect(text()).toContain(`Public: ${walkEnglish.reasons.no_public_dates({ app: "Example", track: "Example 4.4", source: "", sourceId: "public" })}`);
    expect(text()).toContain(walkEnglish.serverSaid(undated));
    expect(text()).toContain(walkEnglish.notWalked("Public"));
    expect(walkApi.getPatchPolicyWalk).not.toHaveBeenCalled();
    fireEvent.click(button(/^Jamf/));
    await settle();
    expect(asked().at(-1)?.get("source")).toBe("jamf");
  });

  it("says an app or a track the data does not reference is not a count of zero", async () => {
    await open("?app=nothing");
    expect(text()).toContain(walkEnglish.unknownApp("nothing"));
    expect(walkApi.getPatchPolicyWalk).not.toHaveBeenCalled();
    cleanup();
    await open("?track=example/esr");
    expect(text()).toContain(walkEnglish.unknownTrack("Example", "example/esr", "Example 4.4, Example (newest line)"));
    expect(walkApi.getPatchPolicyWalk).not.toHaveBeenCalled();
  });

  it("says an ESR title folded under the app is not walked", async () => {
    jamfApi.listJamfPatchTitles.mockResolvedValue({ items: [{ name: "Example ESR", bundleId: "com.example.app" }] });
    await open();
    expect(text()).toContain(walkEnglish.esrNotInData("Example"));
  });
});

describe("a walk that is not shown says why", () => {
  const refuse = (reason: string, detail: string, facts: Record<string, unknown> = {}, source: string | null = "public") =>
    walkApi.getPatchPolicyWalk.mockResolvedValue({ refusal: { reason, detail, source, facts } } satisfies WalkAnswer);

  it("parity: no view of the app, and the instance's sentence for the report", async () => {
    const detail = "The walk of LoonSec's published dates for Example 4.4 over 2 years does not match the totals LoonSec published with the data (1d: exposed is 2 here and 3 in the data), so no view of Example is shown.";
    refuse("parity", detail, { stop: "1d", key: "exposed", walked: 2, published: 3 });
    await open();
    expect(text()).toContain(walkEnglish.reasons.parity({ app: "Example", track: "Example 4.4", source: "", sourceId: "public" }));
    expect(text()).toContain(walkEnglish.serverSaid(detail));
    // The totals that disagreed, from the refusal's facts, with the stop in the reader's words.
    expect(text()).toContain("At 1 day, exposed: the walk of LoonSec's dates counts 2, and LoonSec published 3.");
    expect(text()).not.toContain("vulnerabilities never seen");
  });

  it("unchecked or no public dates: each window of the app and why it was not matched", async () => {
    const detail = "LoonSec holds no public release dates for Example yet, so no walk of Example can be checked against the totals LoonSec publishes, and no view of it is shown from any source, Jamf and Fleet included: a view is shown only once the walk of LoonSec's own dates for one of the app's windows matches those totals. Nothing on this instance is wrong.";
    refuse("no_public_dates", detail, { windows: { "example/4.4 2y": "no_public_dates", "example/4.4 3y": "no_public_dates" } });
    await open();
    const lead = walkEnglish.reasons.no_public_dates({ app: "Example", track: "Example 4.4", source: "", sourceId: "public" });
    expect(text()).toContain(lead);
    // The page no longer promises Jamf or Fleet for an app none of whose windows can be checked.
    expect(lead).not.toContain("Jamf or Fleet may");
    expect(text()).toContain("Each window: example/4.4 2y: no_public_dates; example/4.4 3y: no_public_dates");
  });

  it("too many unmatched: the versions that matched nothing are listed", async () => {
    refuse("too_many_unmatched", "3 of the 20 versions … match no version.", { in_reach: { unmatched: ["4.5.0rc1", "4.5.0rc2", "4.5.0rc3"] } }, "jamf");
    await open();
    expect(text()).toContain("More than 5% of the versions this instance's copy of Jamf's public patch catalog dates");
    expect(text()).toContain(walkEnglish.reasons.too_many_unmatched({ app: "Example", track: "Example 4.4", source: walkEnglish.sourceWords.jamf, sourceId: "jamf" }));
    expect(text()).toContain("Choose Public (troubleshooting.md §33 step 4).");
    expect(text()).toContain("Unmatched: 4.5.0rc1, 4.5.0rc2, 4.5.0rc3");
  });

  it("too many unmatched with a channel set aside: the set-aside count is said beside the unmatched versions", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    const facts = {
      in_reach: { unmatched: ["147.0b1"] },
      other_channels: [{ channel: "esr", label: "Example ESR", source: "https://example.test/esr.json", count: 12, versions: ["128.1.0"] }]
    };
    refuse("too_many_unmatched", "1 of the 10 versions … match no version.", facts, "fleet");
    await open("?source=fleet");
    expect(text()).toContain("Unmatched: 147.0b1");
    expect(text()).toContain(walkEnglish.channelSetAside(12, "Example ESR", 5));
    expect(text()).toContain("12 versions of Example ESR set aside: LoonSec's data does not walk that channel yet, so they are neither walked nor counted as unmatched (troubleshooting.md §33 step 5).");
  });

  it("too many unmatched, or none matched, over Fleet: the Fleet step, not the Jamf one", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    refuse("too_many_unmatched", "3 of the 20 versions … match no version.", { in_reach: { unmatched: ["128.5.0esr"] } }, "fleet");
    await open("?source=fleet");
    expect(text()).toContain("More than 5% of the versions this instance's Fleet history dates");
    expect(text()).toContain("Choose Public (troubleshooting.md §33 step 5).");
    expect(text()).not.toContain("§33 step 4");
    cleanup();
    refuse("no_matched_versions", "None of the 4 versions … is a version LoonSec's patch-policy data lists.", {}, "fleet");
    await open("?source=fleet");
    expect(text()).toContain(walkEnglish.reasons.no_matched_versions({ app: "Example", track: "Example 4.4", source: walkEnglish.sourceWords.fleet, sourceId: "fleet" }));
    expect(text()).toContain("Choose another source (troubleshooting.md §33 step 5).");
    expect(text()).not.toContain("§33 step 4");
  });

  it("a word this build has no sentence for is still shown, as the instance worded it", async () => {
    refuse("something_new", "A sentence from a newer instance.");
    await open();
    expect(text()).toContain("A sentence from a newer instance.");
  });

  it("a failed read is not a refusal", async () => {
    walkApi.getPatchPolicyWalk.mockResolvedValue({ failed: { status: 502 } } satisfies WalkAnswer);
    await open();
    expect(text()).toContain(walkEnglish.walkFailed(502));
    walkApi.getPatchPolicyWalk.mockResolvedValue({ failed: { status: 200, unreadable: "schema 2" } } satisfies WalkAnswer);
    cleanup();
    await open();
    expect(text()).toContain(walkEnglish.walkUnreadable("schema 2"));
  });
});

describe("in German", () => {
  it("names the sources, the reasons and the instance's English words as English", async () => {
    locale.current = "de";
    const detail = "LoonSec has published no totals this build could match for any window of Example.";
    walkApi.getPatchPolicyWalk.mockResolvedValue({ refusal: { reason: "unchecked", detail, source: "public", facts: {} } } satisfies WalkAnswer);
    await open();
    expect(button(/^Öffentlich/)).toBeTruthy();
    expect(text()).toContain(`Jamf: ${walkGerman.reasons.no_title({ app: "Example", track: "Example 4.4", source: "", sourceId: "jamf" })}`);
    expect(text()).toContain(`Fleet: ${walkGerman.reasons.flag_off({ app: "", track: "", source: "", sourceId: "fleet" })}`);
    expect(text()).toContain(walkGerman.serverSaid(FLAG_OFF_SENTENCE));
    expect(text()).toContain(walkGerman.reasons.unchecked({ app: "Example", track: "Example 4.4", source: "", sourceId: "public" }));
    expect(text()).toContain(walkGerman.serverSaid(detail));
  });

  it("falls back with the feed's German sentence", async () => {
    locale.current = "de";
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture(null, { state: "never", docId: null, asOf: null }));
    await open();
    expect(text()).toContain(walkGerman.fallback(de.support.patchPolicyFeed.states.never));
  });

  it("draws a walk with German words", async () => {
    locale.current = "de";
    await open();
    expect(text()).toContain("Offene CVEs pro Tag, bei 0 Tage");
    expect(text()).toContain("Jedes Release wird an dem Datum installiert, das die oben genannte Quelle der Release-Daten ihm gibt.");
    expect(text()).toContain(walkGerman.clockLine);
    expect(text()).toContain(walkGerman.checks.matched);
  });

  it("says in German that a Jamf view was not checked itself, and a failed catalog lists the data's apps", async () => {
    locale.current = "de";
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    jamfApi.listJamfPatchTitles.mockRejectedValue(new ApiError(500, null));
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk: walkFixture({ source: "jamf" }) });
    await open("?source=jamf");
    expect(text()).toContain(walkGerman.checkedByPublic);
    expect(text()).not.toContain(walkGerman.checks.matched);
    expect(text()).toContain(walkGerman.catalogFailed);
    expect(text()).not.toContain(de.patchPolicy.catalogFailed);
  });

  it("says in German what was set aside, what the never stop means, and why a parity refusal disagreed", async () => {
    locale.current = "de";
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    const walk = walkFixture({ source: "fleet" });
    walk.inputs.timeline = {
      ...walk.inputs.timeline,
      other_channel: 2,
      other_channels: [{ channel: "esr", label: "Example ESR", source: "https://example.test/esr.json", count: 2, versions: ["128.1.0", "128.2.0"] }]
    };
    walk.policies.never = { ...walk.policies.never, never_seen: 3, never_seen_outside_affected_range: 1 };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
    await open("?source=fleet&policy=never");
    expect(text()).toContain(walkGerman.channelSetAside(2, "Example ESR", 5));
    expect(text()).toContain("2 Versionen von Example ESR beiseitegelegt: Die Daten von LoonSec spielen diesen Kanal noch nicht nach");
    expect(text()).toContain(patchPolicyGerman.neverStays("4.4.1", 3, 1));
    expect(text()).toContain(
      "Ein Gerät, das nie aktualisiert, bleibt auf 4.4.1. Von den 3 nie gesehenen waren 2 in 4.4.1 bereits behoben; auf dem Gerät lief also nie eine Version, die sie betreffen. Die übrige liegt außerhalb jedes Bereichs, den NVD nennt: Entweder betrifft sie nur andere Versionen, oder NVD nennt keinen Bereich für die Linie von 4.4.1"
    );
    cleanup();
    walkApi.getPatchPolicyWalk.mockResolvedValue({
      refusal: { reason: "parity", detail: "…", source: "public", facts: { stop: "never", key: "exposed", walked: 4, published: 5 } }
    } satisfies WalkAnswer);
    await open();
    expect(text()).toContain("Bei Nie, exposed: Der Durchlauf über die Daten von LoonSec zählt 4, LoonSec hat 5 veröffentlicht.");
  });

  it("says in German how each fix was dated, and counts them under Evidence", async () => {
    locale.current = "de";
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    const walk = walkFixture({ source: "jamf" });
    walk.cves[0].fix_dated_by = [{ line: "4.4", fix: "4.4.2", named: "4.4.1.5", dated_as: "4.4.3", on: "2024-10-01", how: "next_dated" }];
    walk.counts = { ...walk.counts, fix_dating: { fix: 0, next_dated: 1, undated: 0 } };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
    await open("?source=jamf");
    expect(text()).toContain(walkGerman.fixDatedLead("CVE-2099-0001", 1));
    expect(text()).toContain(`${walkGerman.fixNextDated("4.4.2", "4.4.3", "2024-10-01")} (NVD nennt 4.4.1.5) Hier beginnt Jamfs Historie`);
    expect(text()).toContain(`Datierte Fixes ${walkGerman.fixDating(0, 1, 0)}`);
  });

  it("sends a German reader of a Fleet refusal to the Fleet step, and of a page past the end to step 10", async () => {
    locale.current = "de";
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    walkApi.getPatchPolicyWalk.mockResolvedValue({ refusal: { reason: "too_many_unmatched", detail: "…", source: "fleet", facts: {} } } satisfies WalkAnswer);
    await open("?source=fleet");
    expect(text()).toContain("Wählen Sie Öffentlich (troubleshooting.md §33 Schritt 5).");
    cleanup();
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk: walkFixture({ cves: [], cves_page: { page: 3, page_size: 200, pages: 2, total: 250 } }) });
    await open("?page=3");
    expect(text()).toContain(walkGerman.pastEnd(3, 2, 250));
    expect(text()).toContain("Seite 3 liegt hinter dem Ende dieser Liste: Sie umfasst 250 CVEs auf 2 Seiten.");
    expect(button("Seite 2 zeigen")).toBeTruthy();
  });
});

describe("a built-in policy definition, loaded on the day-walk (#954, ruled 2026-11-28)", () => {
  const group = (words = walkEnglish) => screen.getByRole("group", { name: words.definitionsLegend });
  const definitionButton = (name: string, words = walkEnglish) =>
    Array.from(group(words).querySelectorAll("button")).find((each) => each.querySelector("span")?.textContent === name)!;
  const range = () => document.querySelector("input[type=range]") as HTMLInputElement;
  /** The compare table's rows, by their first cell's words. */
  const compared = () => Array.from(document.querySelectorAll("table")[1].querySelectorAll("tbody tr"));

  it("is listed beside the slider and loads like a stop: its totals beside the stops', its graph, each CVE's outcome, its rule, and what installed each update", async () => {
    await open();
    expect(Array.from(group().querySelectorAll("button")).map((each) => each.textContent)).toEqual(["Patch on a KEV", "Patch only on a critical", "30 days, same day on a KEV"]);
    fireEvent.click(definitionButton("Patch on a KEV"));
    await settle();
    // Carried in the address as a stop is, and drawn from the walk already held: nothing is asked again.
    expect(address().get("policy")).toBe("kev-only");
    expect(asked()).toHaveLength(1);
    expect(text()).toContain("Open CVEs per day, at Patch on a KEV");
    expect(text()).toContain("1 of 3 vulnerabilities never seen");
    expect(text()).toContain("Outcome at Patch on a KEV");
    // Its rule is the one sentence under the slider, from its data.
    const said = walkEnglish.definitionSaid(DEFINITIONS_FIXTURE[0], 0);
    expect(said).toBe(
      "No release is installed except one that fixes a CVE on CISA's KEV list, on the day it is out or the day the CVE was added to the list, whichever is later."
    );
    expect(text()).toContain(said);
    expect(text()).not.toContain(patchPolicyEnglish.policySaid("0d"));
    // Pressed like a stop, and no stop is: the range sits on Never, its otherwise, and names the definition.
    expect(definitionButton("Patch on a KEV").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getAllByRole("button", { name: "Never" })[0].getAttribute("aria-pressed")).toBe("false");
    expect(range().value).toBe(String(SLIDER_STOPS.indexOf("never")));
    expect(range().getAttribute("aria-valuetext")).toBe("Patch on a KEV");
    // Each update names what installed it.
    expect(text()).toContain("4.4.2 · 2025-01-08 · for CVE-2099-0001, on KEV since 2025-01-08");
    // Its totals beside the stops', its row the current one.
    const row = compared().find((each) => each.firstElementChild!.textContent === "Patch on a KEV")!;
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(Array.from(row.querySelectorAll("td")).map((cell) => cell.textContent).slice(1, 5)).toEqual(["1", "1", "2", "11"]);
    expect(screen.getByRole("heading", { name: walkEnglish.compareHeading })).toBeTruthy();
    // Its definition, in the walk's own words, under Definitions.
    expect(text()).toContain("Patch on a KEV, a built-in policy definition (`kev-only`): otherwise never (fixture definition).");
    // A stop again from the slider, by its button or the range.
    fireEvent.click(screen.getAllByRole("button", { name: "7 days" })[0]);
    await settle();
    expect(address().get("policy")).toBe("7d");
    expect(definitionButton("Patch on a KEV").getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(definitionButton("30 days, same day on a KEV"));
    await settle();
    fireEvent.change(range(), { target: { value: "2" } });
    await settle();
    expect(address().get("policy")).toBe("3d");
  });

  it("opens a definition the address names, and says what installed the release it opens the window on", async () => {
    await open("?policy=30d-or-kev");
    expect(text()).toContain("Open CVEs per day, at 30 days, same day on a KEV");
    expect(text()).toContain(walkEnglish.definitionSaid(DEFINITIONS_FIXTURE[2], 0));
    expect(text()).toContain(
      "Every release is installed 30 days after the date the release-date source above gives it, or sooner if it fixes a CVE on CISA's KEV list, on the day it is out or the day the CVE was added to the list, whichever is later."
    );
    expect(range().value).toBe(String(SLIDER_STOPS.indexOf("30d")));
    expect(text()).toContain("The Mac started the window on 4.4.2 because of CVE-2099-0004, on KEV since 2024-12-30.");
    expect(text()).toContain("4.4.3 · 2025-01-10 · 30 days after its date");
  });

  it("says, in its rule and on each CVE row, where a severity trigger read the clock day with today's severity (ruled 2026-11-28)", async () => {
    await open("?policy=critical-only");
    expect(text()).toContain(
      "No release is installed except one that fixes a critical CVE, on the day it is out or the day LoonSec's data says it first scored critical, whichever is later; where LoonSec's data states no first-scored day, the CVE's clock day stands in, with today's severity (1 of the listed CVEs)."
    );
    const row = Array.from(document.querySelectorAll("table")[2].querySelectorAll("tbody tr")).find((each) => each.firstElementChild!.textContent?.startsWith("CVE-2099-0003"))!;
    expect(row.children[4].textContent).toBe("Critical" + "today's severity; its clock day stands in");
    expect(text()).toContain("for CVE-2099-0003, critical today, its clock day 2024-12-20 standing in");
    // Under a definition that reads no severity, and under a stop, the severity stands alone.
    cleanup();
    await open("?policy=kev-only");
    expect(text()).not.toContain("its clock day stands in");
  });

  it("draws a definition the walk did not run on this data disabled, with its sentence, and an address naming it opens the first stop in words", async () => {
    const sentence = "LoonSec's patch-policy data for Example 4.4 cannot say whether a CVE is on CISA's KEV list (it names no source of KEV dates, sources.kev), so the policy definition Patch on a KEV (kev-only) was not walked; every stop was. (fixture)";
    const walk = walkFixture({ policy_refusals: { "kev-only": { reason: "kev_unknown", sentence } } });
    delete (walk.policies as Record<string, unknown>)["kev-only"];
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?policy=kev-only");
    expect(text()).toContain("Open CVEs per day, at 0 days");
    expect(text()).toContain(walkEnglish.definitionRefusedHere("Patch on a KEV", "0 days"));
    const button = definitionButton("Patch on a KEV");
    expect((button as HTMLButtonElement).disabled).toBe(true);
    expect(button.textContent).toContain(walkEnglish.definitionUnavailable);
    expect(document.getElementById(button.getAttribute("aria-describedby")!)!.textContent).toContain(walkEnglish.reasons.kev_unknown({ app: "", track: "", source: "", sourceId: "public" }));
    expect(text()).toContain(walkEnglish.serverSaid(sentence));
    // It has no row among the totals; the two it ran do.
    expect(compared().map((each) => each.firstElementChild!.textContent).slice(SLIDER_STOPS.length)).toEqual(["Patch only on a critical", "30 days, same day on a KEV"]);
  });

  it.each(["en", "de"] as const)("keeps each refusal beside its definition through policy changes (%s)", async (language) => {
    locale.current = language;
    const words = language === "en" ? walkEnglish : walkGerman;
    const copy = language === "en" ? patchPolicyEnglish : patchPolicyGerman;
    const refusals = {
      "critical-only": { reason: "definition_invalid", sentence: "The critical-only definition has a malformed when field." },
      "kev-only": { reason: "branch_ambiguity", sentence: "CVE-2099-0001 has an ambiguous range on the 4.2 line visited by kev-only." }
    };
    const walk = walkFixture({
      policy_definitions: DEFINITIONS_FIXTURE.map((d) => d.id === "critical-only" ? { ...d, when: {} } : d),
      policy_refusals: refusals
    });
    for (const id of Object.keys(refusals)) delete walk.policies[id];
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?policy=critical-only");

    const name = words.definitionNames["critical-only"];
    expect(text()).toContain(words.definitionRefusedHere(name, copy.stops["0d"]));
    expect(text()).not.toContain(words.definitionNotOffered(name, copy.stops["0d"]));
    expect(range().value).toBe("0");
    const available = definitionButton(words.definitionNames["30d-or-kev"], words);
    fireEvent.click(available);
    await settle();
    expect(address().get("policy")).toBe("30d-or-kev");
    expect(available.getAttribute("aria-pressed")).toBe("true");
    for (const [id, { reason, sentence }] of Object.entries(refusals)) {
      const refused = definitionButton(words.definitionNames[id], words);
      expect(refused.disabled).toBe(true);
      const note = document.getElementById(refused.getAttribute("aria-describedby")!)!;
      expect(note.querySelector("code")?.textContent).toBe(reason);
      expect(note.textContent).toContain(words.reasons[reason]({ app: "", track: "", source: "", sourceId: "public" }));
      expect(note.textContent).toContain(sentence);
    }
    expect(compared().slice(SLIDER_STOPS.length).map((row) => row.firstElementChild!.textContent)).toEqual([words.definitionNames["30d-or-kev"]]);
  });

  it.each(["en", "de"] as const)("shows the ledger and the severity refusal when a raw severity is an object (%s)", async (language) => {
    locale.current = language;
    const words = language === "en" ? walkEnglish : walkGerman;
    const sentence = "The critical-only policy cannot read the severity of CVE-2099-0001.";
    const walk = walkFixture({ policy_refusals: { "critical-only": { reason: "severity_unknown", sentence } } });
    delete walk.policies["critical-only"];
    walk.cves[0].severity = { score: 9 };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?policy=kev-only");
    const row = screen.getByRole("cell", { name: name => name.startsWith(walk.cves[0].cve_id) }).closest("tr")!;
    expect(row.children[4].textContent).toBe(language === "en" ? "Unrecognized severity" : "Schweregrad nicht lesbar");
    expect(text()).toContain(sentence);
    expect(definitionButton(words.definitionNames["kev-only"], words).getAttribute("aria-pressed")).toBe("true");
  });

  it.each(["en", "de"] as const)("labels an unreadable KEV date on the selected delay stop (%s)", async (language) => {
    locale.current = language;
    const refusal = { reason: "kev_unknown", sentence: "The KEV date 'not-a-date' cannot be read." };
    const walk = walkFixture({ policy_refusals: { "kev-only": refusal, "30d-or-kev": refusal } });
    delete walk.policies["kev-only"];
    delete walk.policies["30d-or-kev"];
    walk.cves[0].kev_date_added = null;
    walk.cves[0].kev_date_unreadable = true;
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?policy=7d");
    const row = screen.getByRole("cell", { name: name => name.startsWith(walk.cves[0].cve_id) }).closest("tr")!;
    expect(row.children[5].textContent).toBe(language === "en" ? "KEV date unreadable" : "KEV-Datum nicht lesbar");
    expect(text()).toContain(refusal.sentence);
  });

  it.each(["en", "de"] as const)("shows the opening day's first critical rating even after a downgrade (%s)", async (language) => {
    locale.current = language;
    const walk = walkFixture();
    const policy = walk.policies["critical-only"]!;
    const row = walk.cves.find((cve) => cve.cve_id === "CVE-2099-0003")!;
    const day = walk.window.since;
    policy.opening_by = { rule: "critical", basis: "first_scored", on: day, cve_id: row.cve_id };
    policy.initial_version = "4.4.2";
    policy.installs = [];
    policy.update_events = 0;
    row.severity = "medium";
    row.knowable = { critical: { basis: "first_scored", on: day } };
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?policy=critical-only");
    expect(text()).toContain(language === "en"
      ? "The Mac started the window on 4.4.2 because of CVE-2099-0003, first rated critical on 2025-01-01."
      : "Zu Beginn des Zeitfensters lief Version 4.4.2 auf dem Mac. Auslöser war CVE-2099-0003 (am 2025-01-01 erstmals als kritisch eingestuft).");
    const severity = screen.getByRole("cell", { name: name => name.startsWith(row.cve_id) }).closest("tr")!.children[4];
    expect(severity.textContent).toBe(language === "en" ? "Mediumfirst critical 2025-01-01" : "Mittelzuerst kritisch 2025-01-01");
  });

  it.each(["en", "de"] as const)("scopes the outside-range count to the selected policy (%s)", async (language) => {
    locale.current = language;
    await open("?policy=kev-only");
    expect(text()).toContain(language === "en"
      ? "Under “Patch on a KEV”, the Mac stayed outside the affected range for 1 CVE (1 never seen in total)."
      : "Unter „Patchen bei KEV“ blieb der Mac bei 1 CVE außerhalb des betroffenen Versionsbereichs (insgesamt 1 nie gesehen).");
    const words = language === "en" ? walkEnglish : walkGerman;
    fireEvent.click(definitionButton(words.definitionNames["critical-only"], words));
    await settle();
    expect(text()).toContain(language === "en"
      ? "Under “Patch only on a critical”, the Mac stayed outside the affected range for 0 CVEs (0 never seen in total)."
      : "Unter „Nur bei Kritisch patchen“ blieb der Mac bei 0 CVEs außerhalb des betroffenen Versionsbereichs (insgesamt 0 nie gesehen).");
  });

  it("says an address naming a policy this page does not have opens the first stop", async () => {
    await open("?policy=kev-maybe");
    expect(text()).toContain('The address names a patch policy this page does not have ("kev-maybe"), so it opens on the first stop, 0 days (troubleshooting.md §33 step 10).');
    expect(text()).toContain("Open CVEs per day, at 0 days");
  });

  it("offers none from an instance whose walk carries none, and an address naming one opens the first stop in words", async () => {
    const walk = walkFixture({ policy_definitions: undefined, policy_refusals: undefined });
    for (const id of POLICY_DEFINITION_IDS) delete (walk.policies as Record<string, unknown>)[id];
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?policy=critical-only");
    expect(screen.queryByRole("group", { name: walkEnglish.definitionsLegend })).toBeNull();
    expect(text()).toContain(walkEnglish.definitionNotOffered("Patch only on a critical", "0 days"));
    expect(compared()).toHaveLength(SLIDER_STOPS.length);
    expect(screen.getByRole("heading", { name: patchPolicyEnglish.compareHeading })).toBeTruthy();
  });

  it("is not offered on the reference replays: an address naming one says why in one sentence and opens their first stop, in English and German", async () => {
    for (const [language, words, copy] of [["en", walkEnglish, patchPolicyEnglish], ["de", walkGerman, patchPolicyGerman]] as const) {
      locale.current = language;
      feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture(null, { state: "never", docId: null, asOf: null }));
      await open("?policy=kev-only");
      await waitFor(() => expect(text()).toContain(copy.referenceTitle));
      expect(text()).toContain(words.definitionOnFallback(words.definitionNames["kev-only"], copy.stops["0d"]));
      expect(screen.getAllByRole("button", { name: copy.stops["0d"] })[0].getAttribute("aria-pressed")).toBe("true");
      expect(text()).toContain(copy.policySaid("0d"));
      expect(screen.queryByRole("group", { name: words.definitionsLegend })).toBeNull();
      expect(walkApi.getPatchPolicyWalk).not.toHaveBeenCalled();
      cleanup();
    }
    expect(walkGerman.definitionOnFallback("Patchen bei KEV", "0 Tage")).toBe(
      "Patchen bei KEV ist eine Richtliniendefinition, die diese Seite nur über die Patch-Policy-Daten von LoonSec nachspielt, nie über die Referenz-Replays, die sie bis zu deren Ankunft zeigt; sie öffnet daher auf der ersten Stufe, 0 Tage (troubleshooting.md §22 Schritt 11)."
    );
  });

  it("reads in German: the names, the legend, the rule, what installed each update, and a refused one's sentence", async () => {
    locale.current = "de";
    const sentence = "LoonSec's patch-policy data … (fixture)";
    const walk = walkFixture({ policy_refusals: { "30d-or-kev": { reason: "kev_unknown", sentence } } });
    delete (walk.policies as Record<string, unknown>)["30d-or-kev"];
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?policy=kev-only");
    expect(Array.from(group(walkGerman).querySelectorAll("button")).map((each) => each.querySelector("span")!.textContent)).toEqual([
      "Patchen bei KEV",
      "Nur bei Kritisch patchen",
      "30 Tage, bei KEV am selben Tag"
    ]);
    expect(text()).toContain("Offene CVEs pro Tag, bei Patchen bei KEV");
    expect(text()).toContain(
      "Kein Release wird installiert außer einem, das eine CVE auf der KEV-Liste der CISA behebt, an dem Tag, an dem es erscheint, oder an dem Tag, an dem die CVE in die Liste aufgenommen wurde, je nachdem, was später ist."
    );
    expect(text()).toContain("4.4.2 · 2025-01-08 · wegen CVE-2099-0001, seit 2025-01-08 auf der KEV-Liste");
    expect(text()).toContain(walkGerman.reasons.kev_unknown({ app: "", track: "", source: "", sourceId: "public" }));
    expect(text()).toContain(walkGerman.serverSaid(sentence));
    cleanup();
    await open("?policy=critical-only");
    expect(text()).toContain("mit dem heutigen Schweregrad (1 der aufgeführten CVEs).");
    expect(text()).toContain("heutiger Schweregrad; ihr Uhrtag steht dafür");
    expect(text()).toContain("wegen CVE-2099-0003, heute kritisch, ihr Uhrtag 2024-12-20 steht dafür");
  });
});

describe("the walk's tables and dates, as a reader at 1280 px sees them", () => {
  /** A table's markup with every date that cannot wrap taken out: what is left is a date a line could
   *  break at its hyphens ("2026-" above "09-01"). */
  const bareDates = (element: Element) =>
    element.innerHTML.replace(/<(span|td) class="[^"]*whitespace-nowrap[^"]*">\d{4}-\d{2}-\d{2}<\/(span|td)>/g, "").match(/\d{4}-\d{2}-\d{2}/g) ?? [];
  const classes = (element: Element) => element.className.split(" ").filter(Boolean);
  /** The walk view's tables in their order: the day graph's, every stop, each listed CVE, the count of
   *  each reason, and the excluded CVEs. */
  const tables = () => {
    const all = Array.from(document.querySelectorAll("table"));
    expect(all).toHaveLength(5);
    return { stops: all[1], ledger: all[2], reasons: all[3], excluded: all[4] };
  };
  const heads = (table: Element) => Array.from(table.querySelectorAll("thead th")).map(classes);

  it("lets the outcome take the room, and wraps every heading and cell at its spaces, never inside a word", async () => {
    for (const language of ["en", "de"] as const) {
      locale.current = language;
      await open();
      const { stops, ledger, reasons, excluded } = tables();
      for (const table of [stops, ledger, reasons, excluded]) {
        // Hyphenated, a German heading broke mid-word ("Richtli-nie", "Expositi-onstage") while a space
        // was free: no table of the walk hyphenates, and every heading is smaller than its cells.
        expect(classes(table)).not.toContain("hyphens-auto");
        for (const head of heads(table)) expect(head).toEqual(expect.arrayContaining(["text-xs", "hyphens-manual"]));
      }
      // Eight columns at a 1280 px window: tighter cells, so each German heading's longest word fits.
      expect(heads(stops).every((head) => head.includes("px-2"))).toBe(true);
      expect(Array.from(stops.querySelectorAll("tbody td")).every((cell) => classes(cell).includes("px-2"))).toBe(true);
      // And eight rows, one per stop in the slider's order, each label whole on its line in either
      // language ("14 Tage", never "14 / Tage"), so the table's width is still its columns'. Then one
      // row per built-in policy definition (#954), beside the stops: a name wraps at its spaces, never
      // inside a word, and no word of a name is longer than eight letters in either language, a stop's
      // label kept whole give or take one ("60 Tage", "60 days" are seven), so the policy column grows
      // by at most a letter and the row still fits at 1280 px.
      const words = language === "en" ? patchPolicyEnglish : patchPolicyGerman;
      const walkWords = language === "en" ? walkEnglish : walkGerman;
      const rows = Array.from(stops.querySelectorAll("tbody tr"));
      expect(rows).toHaveLength(SLIDER_STOPS.length + POLICY_DEFINITION_IDS.length);
      expect(rows.map((row) => row.firstElementChild!.textContent)).toEqual([
        ...SLIDER_STOPS.map((stop) => words.stops[stop]),
        ...POLICY_DEFINITION_IDS.map((id) => walkWords.definitionNames[id])
      ]);
      const [stopRows, definitionRows] = [rows.slice(0, SLIDER_STOPS.length), rows.slice(SLIDER_STOPS.length)];
      expect(stopRows.every((row) => classes(row.firstElementChild!).includes("whitespace-nowrap"))).toBe(true);
      expect(definitionRows.every((row) => !classes(row.firstElementChild!).includes("whitespace-nowrap"))).toBe(true);
      expect(definitionRows.every((row) => classes(row.firstElementChild!).includes("hyphens-manual"))).toBe(true);
      for (const id of POLICY_DEFINITION_IDS) {
        for (const word of walkWords.definitionNames[id].split(/\s+/)) expect(word.replace(/[,.]$/, "").length, `${language} ${id}: ${word}`).toBeLessThanOrEqual(8);
      }
      expect(classes(stops)).toContain("min-w-[38rem]");
      // The definitions beside the slider: three to a row from 640 px, each name wrapping in its button.
      const control = screen.getByRole("group", { name: walkWords.definitionsLegend });
      expect(classes(control.querySelector("div")!)).toEqual(expect.arrayContaining(["grid", "sm:grid-cols-3"]));
      expect(Array.from(control.querySelectorAll("button")).every((each) => !classes(each).includes("whitespace-nowrap"))).toBe(true);
      // The slider above them: eight equal columns of buttons, and the range input inset by half of
      // one (a sixteenth, less half the thumb), so the thumb sits over the stop it names.
      const range = document.querySelector("input[type=range]")!;
      expect((range as HTMLInputElement).max).toBe(String(SLIDER_STOPS.length - 1));
      expect(classes(range.parentElement!)).toContain("px-[calc(100%/16_-_8px)]");
      const grid = range.parentElement!.nextElementSibling!;
      expect(classes(grid)).toContain("grid-cols-8");
      expect(Array.from(grid.querySelectorAll("button")).map((each) => each.textContent)).toEqual(SLIDER_STOPS.map((stop) => words.stops[stop]));
      // Each listed CVE: every column but the outcome shrinks to its widest word or date, so "Herkunft"
      // is not squeezed to a syllable beside a KEV column holding a dash.
      expect(heads(ledger).map((head) => head.includes("w-[1%]"))).toEqual([true, false, true, true, true, true]);
      const firstRow = ledger.querySelector("tbody tr")!;
      expect(Array.from(firstRow.children).every((cell) => classes(cell).includes("px-1.5"))).toBe(true);
      // The excluded CVEs: the id shrinks to fit, and the clock's word wraps under its whole date.
      expect(heads(excluded).map((head) => head.includes("w-[1%]"))).toEqual([true, false, false, false]);
      cleanup();
    }
  });

  it("keeps every date whole: the updates, the outcome, KEV, each fix line, the window and Evidence, in English and German", async () => {
    for (const language of ["en", "de"] as const) {
      locale.current = language;
      feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
      const walk = walkFixture({ source: "fleet" });
      walk.cves[0].fix_dated_by = [
        { line: "4.4", fix: "4.4.3", named: null, dated_as: "4.4.3", on: "2025-01-09", how: "fix" },
        { line: "4.4", fix: "4.4.2", named: null, dated_as: "4.4.4", on: "2024-10-01", how: "next_dated" }
      ];
      walk.exclusions.cves = [
        { ...walk.exclusions.cves[0], detail: "recorded exception ruled 2026-11-25" },
        // A copy of LoonSec's data can still list this reason, whose words carry a date (2026-11-25).
        { ...walk.exclusions.cves[0], cve_id: "CVE-2099-0002", reason: "fixed_version_not_in_catalog", detail: null }
      ];
      walk.exclusions.by_reason = { ...walk.exclusions.by_reason, fixed_version_not_in_catalog: 1 };
      walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
      await open("?source=fleet");
      const { ledger, reasons, excluded } = tables();
      // The list of updates: as many columns as fit one update a line, each date a span of its own.
      const updates = document.querySelector("details ul")!;
      expect(classes(updates)).toContain("grid-cols-[repeat(auto-fill,minmax(12rem,1fr))]");
      const items = Array.from(updates.querySelectorAll("li"));
      expect(items.length).toBeGreaterThan(0);
      for (const item of items) expect(item.querySelector("span.whitespace-nowrap")?.textContent).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      // Each fix line, in the reader's language: the fix's date and the date a later version gave it.
      const fixes = Array.from(ledger.querySelectorAll("li"));
      expect(fixes.map((each) => each.textContent)).toEqual([
        language === "en" ? "4.4.3, dated 2025-01-09" : "4.4.3, datiert 2025-01-09",
        (language === "en" ? walkEnglish : walkGerman).fixNextDated("4.4.2", "4.4.4", "2024-10-01") +
          (language === "en" ? walkEnglish : walkGerman).historyBegins.fleet
      ]);
      for (const each of fixes) expect(bareDates(each)).toEqual([]);
      expect(fixes[0].innerHTML).toContain('<span class="whitespace-nowrap">2025-01-09</span>');
      expect(fixes[1].innerHTML).toContain('<span class="whitespace-nowrap">2024-10-01</span>');
      // The outcome ("…until 4.4.3 on 2025-01-09"), the clock day, KEV: nothing left to break.
      expect(bareDates(ledger)).toEqual([]);
      // A reason's own words, in the count of reasons and in the excluded list, keep their date whole.
      expect(reasons.textContent).toMatch(/\d{4}-\d{2}-\d{2}/);
      expect(bareDates(reasons)).toEqual([]);
      expect(bareDates(excluded)).toEqual([]);
      // The view's own window line, the dates it reads, and Evidence.
      const view = ledger.closest("div.min-w-0")!;
      expect(bareDates(view.firstElementChild!)).toEqual([]);
      expect(bareDates(view.querySelector("dl")!)).toEqual([]);
      cleanup();
    }
  });

  it("says why a fix sits below the build NVD names: the Mac's build of that release, in English and German", async () => {
    for (const language of ["en", "de"] as const) {
      locale.current = language;
      const words = language === "en" ? walkEnglish : walkGerman;
      const copy = language === "en" ? patchPolicyEnglish : patchPolicyGerman;
      feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
      const walk = walkFixture({ source: "fleet" });
      // Invented four-part builds of one release: the Mac's .41 below NVD's .52, dated itself and, over
      // a source that does not date it, by the next build; a fix above NVD's build (.84, a later
      // release of the same build) and one on another build keep the plain words.
      walk.cves[0].fix_dated_by = [
        { line: "", fix: "131.0.6700.41", named: "131.0.6700.52", dated_as: "131.0.6700.41", on: "2025-01-03", how: "fix" },
        { line: "", fix: "131.0.6700.41", named: "131.0.6700.52", dated_as: "131.0.6700.42", on: "2025-01-05", how: "next_dated" },
        { line: "", fix: "131.0.6700.84", named: "131.0.6700.52", dated_as: "131.0.6700.84", on: "2025-01-08", how: "fix" },
        { line: "", fix: "131.0.6650.90", named: "131.0.6700.52", dated_as: "131.0.6650.90", on: "2025-01-08", how: "fix" }
      ];
      walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
      await open("?source=fleet");
      const lines = Array.from(tables().ledger.querySelectorAll("li")).map((each) => each.textContent);
      expect(lines).toEqual([
        `${copy.fix("131.0.6700.41", "2025-01-03")} (${words.nvdNamedMacBuild("131.0.6700.52")})`,
        `${words.fixNextDated("131.0.6700.41", "131.0.6700.42", "2025-01-05")} (${words.nvdNamedMacBuild("131.0.6700.52")})`,
        `${copy.fix("131.0.6700.84", "2025-01-08")} (${words.nvdNamed("131.0.6700.52")})`,
        `${copy.fix("131.0.6650.90", "2025-01-08")} (${words.nvdNamed("131.0.6700.52")})`
      ]);
      // The reason, and where the step-through is.
      expect(words.nvdNamedMacBuild("131.0.6700.52")).toContain(language === "en" ? "another platform's build of the same release" : "anderen Plattform aus demselben Release");
      expect(words.nvdNamedMacBuild("131.0.6700.52")).toContain(language === "en" ? "troubleshooting.md §33 step 12" : "troubleshooting.md §33 Schritt 12");
      cleanup();
    }
  });

  it("marks an exclusion's detail as LoonSec's English words in German, and one the walk worded as the instance's", async () => {
    for (const language of ["en", "de"] as const) {
      locale.current = language;
      const words = language === "en" ? walkEnglish : walkGerman;
      const walk = walkFixture();
      walk.counts = { ...walk.counts, excluded: 2, in_window: 5 };
      walk.exclusions = {
        ...walk.exclusions,
        by_reason: { rejected: 0, no_configuration_for_pair: 1, branch_ambiguity: 1 },
        cves: [
          { ...walk.exclusions.cves[0], detail: "no configuration names this CPE pair" },
          {
            cve_id: "CVE-2099-0010",
            reason: "branch_ambiguity",
            clock: "detectable_at",
            clock_date: "2025-01-05",
            published: "2025-01-04",
            detail: "the range is ambiguous on '4.2', which the path visits"
          }
        ]
      };
      walkApi.getPatchPolicyWalk.mockResolvedValue({ walk } satisfies WalkAnswer);
      await open();
      const { excluded } = tables();
      // The header says whose words the column holds, in German only: English needs no note.
      expect(Array.from(excluded.querySelectorAll("thead th")).map((each) => each.textContent).at(-1)).toBe(
        language === "en" ? "Detail" : "Detail (Wortlaut von LoonSec, englisch)"
      );
      const details = Array.from(excluded.querySelectorAll("tbody tr")).map((row) => row.lastElementChild!.textContent);
      // LoonSec's detail as it is; the walk's own (LoonSec's data never excludes for a branch ambiguity) marked as the instance's.
      expect(details).toEqual(["no configuration names this CPE pair", words.serverSaid("the range is ambiguous on '4.2', which the path visits")]);
      cleanup();
    }
  });
});

describe("planning on the Vulnerabilities tab", () => {
  const path = "/posture/vulnerabilities/patch-policy";
  beforeEach(() => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp()]));
    walkApi.getPatchPolicyWalk.mockImplementation(async (key: string) => {
      const params = new URLSearchParams(key);
      const source = params.get("source") as WalkSource;
      const calendar = params.get("calendar");
      return { walk: calendar ? planningFixture(source, calendar === "complete" ? "complete" : "published") : walkFixture({ source }) };
    });
  });

  it("opens on Jamf and publication, reuses all eight series and preserves the delay across feeds", async () => {
    await open("?policy=1d&page=2", path);
    expect(asked()[0].get("source")).toBe("jamf");
    expect(asked()[0].get("calendar")).toBe("published");
    expect(text()).toContain(walkEnglish.cutoff(1));
    expect(screen.getByRole("slider", { name: "Open by severity" })).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: "60 days" })[0]);
    expect(asked()).toHaveLength(1);
    expect(text()).toContain(walkEnglish.cutoff(60));
    fireEvent.click(button("Fleet Patch"));
    await settle();
    expect(asked()[1].get("source")).toBe("fleet");
    expect(address().get("policy")).toBe("60d");
    expect(asked()[1].has("page")).toBe(false);
    fireEvent.change(screen.getByRole("combobox", { name: walkEnglish.calendar }), { target: { value: "complete" } });
    await settle();
    expect(asked()[2].get("calendar")).toBe("complete");
    expect(text()).toContain("CVE-2099-0001 Published (NVD) 2025-01-04");
    expect(text()).toContain("CVE-2099-0009 Published (NVD) 2025-01-07");
    expect(text()).toContain(walkEnglish.coverage(3, 1, 2));
    fireEvent.change(screen.getByRole("combobox", { name: walkEnglish.calendar }), { target: { value: "reference" } });
    await settle();
    expect(asked()[3].has("calendar")).toBe(false);
    expect(text()).toContain(walkEnglish.clockLine);
  });

  it("starts on a covered title and keeps it when the release source changes", async () => {
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([{ ...appFixture(), app: "only-public", name: "Another app" }, openApp()]));
    await open("", path);
    expect(asked()[0].get("app")).toBe("example");
    fireEvent.click(button(/^Public/));
    await settle();
    expect(asked()[1].get("app")).toBe("example");
    expect(asked()[1].get("source")).toBe("public");
  });

  it("prefers Fleet when Jamf is unavailable and distinguishes missing coverage from zero", async () => {
    const app = openApp();
    app.sources!.jamf = appFixture().sources!.jamf;
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([app]));
    const walk = planningFixture("fleet", "complete");
    walk.counts.replayed = walk.counts.before_window = 0;
    walk.counts.without_clock = 4;
    walk.cves = [];
    walkApi.getPatchPolicyWalk.mockResolvedValue({ walk });
    await open("?calendar=complete", path);
    expect(asked()[0].get("source")).toBe("fleet");
    expect(text()).toContain(walkEnglish.noDates);
    expect(screen.queryByRole("slider", { name: "Open by severity" })).toBeNull();
  });
});

describe("what a reload of the walk keeps", () => {
  const path = "/posture/vulnerabilities/patch-policy";
  const planner: AuthUser = { id: "planner", email: "planner@example.test", displayName: "Planner", roles: ["admin"],
    permissions: [PERMISSIONS.APP_READ, PERMISSIONS.DEVICE_READ, PERMISSIONS.PATCH_PLAN_WRITE],
    tenant: { id: "org-a", name: "A", slug: "a" }, tenants: [], isBreakGlass: false, mfaEnrolmentRequired: false };
  // Two installed identities of the app's one bundle ID, so the reader has to choose one.
  const first: Application = { name: "Example", bundleId: "com.example.app", appHash: "first", deviceCount: 12,
    versionCount: 4, matchedDeviceCount: 0, patchAvailableDeviceCount: 0 };
  const second: Application = { ...first, name: "Example (second copy)", appHash: "second", deviceCount: 5 };
  const list = vi.mocked(listApplications);
  const picker = () => screen.getByRole<HTMLSelectElement>("combobox", { name: "Choose one installed app" });
  const handoff = () => new URL(screen.getByRole("link", { name: "Review in Patch Plans" }).getAttribute("href")!, "https://example.test").searchParams;
  const bars = () => screen.getByRole("slider", { name: "Open by severity" });
  const signedOut = useAuthStore.getState();

  beforeEach(() => {
    const other = { ...openApp(), app: "other", name: "Other App", bundleIds: ["com.example.other"] };
    feedApi.getPatchPolicyApps.mockResolvedValue(appsFixture([openApp(), other]));
    walkApi.getPatchPolicyWalk.mockImplementation(async (key: string) => {
      const params = new URLSearchParams(key);
      const calendar = params.get("calendar");
      const walk = calendar ? planningFixture(params.get("source") as WalkSource, calendar === "complete" ? "complete" : "published") : walkFixture();
      walk.cves_page = { ...walk.cves_page, page: Number(params.get("page") ?? 1), pages: 3, total: 450 };
      return { walk } satisfies WalkAnswer;
    });
    list.mockResolvedValue({ items: [first, second], page: 1, pageSize: 500, total: 2, corpusAsOf: null, corpusRelease: null });
  });
  afterEach(() => useAuthStore.setState(signedOut, true));

  it("keeps the planning panel, the chosen installed app and the inspected day across a new date rule and a new CVE page", async () => {
    useAuthStore.setState({ status: "authenticated", user: planner });
    await open("?app=example&policy=1d", path);
    fireEvent.click(button("Plan this policy"));
    await screen.findByRole("combobox", { name: "Choose one installed app" });
    fireEvent.change(picker(), { target: { value: "second" } });
    fireEvent.keyDown(bars(), { key: "Home" });
    expect(bars().getAttribute("aria-valuenow")).toBe("1");

    fireEvent.change(screen.getByRole("combobox", { name: walkEnglish.calendar }), { target: { value: "complete" } });
    await settle();
    expect(asked()).toHaveLength(2);
    expect(button("Close planning").getAttribute("aria-expanded")).toBe("true");
    expect(picker().value).toBe("second");
    expect(handoff().get("appHash")).toBe("second");
    expect(handoff().get("policyCalendar")).toBe("complete");
    expect(bars().getAttribute("aria-valuenow")).toBe("1");

    // Scaled to the chosen copy's five Macs, which the next CVE page keeps too.
    fireEvent.click(screen.getByRole("checkbox", { name: "Scale to my environment" }));
    expect(screen.getByRole("region", { name: /5 Macs with this app/ })).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: walkEnglish.next })[0]);
    await settle();
    expect(asked()).toHaveLength(3);
    expect(asked()[2].get("page")).toBe("2");
    expect(picker().value).toBe("second");
    expect(screen.getByRole("region", { name: /5 Macs with this app/ })).toBeTruthy();
    expect(bars().getAttribute("aria-valuenow")).toBe("1");
    // The count for the same app and device filter was read once, not once per walk.
    expect(list).toHaveBeenCalledTimes(1);
  });

  it("starts another app's planning afresh", async () => {
    useAuthStore.setState({ status: "authenticated", user: planner });
    await open("?app=example&policy=1d", path);
    fireEvent.click(button("Plan this policy"));
    await screen.findByRole("combobox", { name: "Choose one installed app" });
    fireEvent.click(screen.getByRole("button", { name: /^Other App/ }));
    await settle();
    expect(address().get("app")).toBe("other");
    expect(button("Plan this policy").getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("combobox", { name: "Choose one installed app" })).toBeNull();
  });

  it("keeps the CVE page when only the stop moves, and starts another walk on its first page", async () => {
    await open("?app=example&calendar=reference&policy=1d&page=2", path);
    expect(asked()[0].get("page")).toBe("2");
    fireEvent.click(screen.getAllByRole("button", { name: "60 days" })[0]);
    await settle();
    expect(address().get("policy")).toBe("60d");
    expect(address().get("page")).toBe("2");
    expect(asked()).toHaveLength(1);

    // Off a named definition onto a stop: still the reference walk, so still the same page.
    cleanup();
    walkApi.getPatchPolicyWalk.mockClear();
    await open(`?app=example&policy=${POLICY_DEFINITION_IDS[0]}&page=2`, path);
    expect(asked()[0].has("calendar")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "60 days" })[0]);
    await settle();
    expect(Object.fromEntries(address())).toEqual({ app: "example", policy: "60d", calendar: "reference", page: "2" });
    expect(asked()).toHaveLength(1);

    // A new date rule is another walk: its CVE list opens on page 1.
    fireEvent.change(screen.getByRole("combobox", { name: walkEnglish.calendar }), { target: { value: "published" } });
    await settle();
    expect(address().has("page")).toBe(false);
    expect(asked()[1].get("calendar")).toBe("published");
    expect(asked()[1].has("page")).toBe(false);
  });
});

it.each(["en", "de"] as const)("gives retry steps for a busy comparison and app list in %s", async (language) => {
  locale.current = language;
  const retry = language === "en" ? "Wait five seconds and reload" : "Warten Sie fünf Sekunden";
  walkApi.getPatchPolicyWalk.mockResolvedValue({ failed: { status: 503 } } satisfies WalkAnswer);
  await open();
  expect(text()).toContain(retry);
  cleanup();
  feedApi.getPatchPolicyApps.mockRejectedValue(new ApiError(503, null));
  await open();
  expect(text()).toContain(retry);
  expect(text()).toContain(language === "en" ? "bundled examples" : "mitgelieferte Beispiele");
});
