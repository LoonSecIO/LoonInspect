// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { ExplainButton } from "@/features/explain/ExplainMenu";
import { ExplainPanelProvider } from "@/features/explain/ExplainPanel";
import { LocaleProvider, type Locale } from "@/i18n/LocaleContext";
import { AISettingsPage } from "./AISettingsPage";
import { AppleRequirementsBlock, type AppleReading } from "./AppleRequirements";
import { appleRequirementsEnglish, appleRequirementsGerman } from "./appleRequirementsCopy";
import { APPLE_CHECK_CODES, isAppleRequirements, type AppleCheck, type AppleRequirements } from "./api";

vi.mock("@/config/api", async (original) => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
// Who is signed in, as the store would say it. A test changes it to hand the session to another account.
const session = vi.hoisted(() => ({ user: 7 as unknown }));
vi.mock("@/features/auth/store", () => ({ useAuthStore: () => session.user, useHasPermission: () => true }));
vi.mock("@/features/settings/flagStore", () => ({ useFeatureFlagStore: () => true }));
vi.mock("./AIActivityEntry", () => ({ AIActivityEntry: () => null }));
vi.mock("./ExplainSettingsCard", () => ({ ExplainSettingsCard: () => null }));
vi.mock("./InventorySummaries", () => ({ InventorySummarySettings: () => null }));
afterEach(() => {
  cleanup(); vi.clearAllMocks(); localStorage.removeItem("locale"); session.user = 7; theirs = undefined;
  document.cookie = "loon_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});
/** What another administrator has done to the saved Apple card since the page's fixture was made:
 *  nothing (undefined), removed it (null), or saved it with these fields changed. The saved cards
 *  the server lists follow it at once; the page knows only once it has read them again. */
let theirs: Record<string, unknown> | null | undefined;

const MEASURED = "2026-12-19T06:40:00Z";
const check = (name: AppleCheck["name"], state: AppleCheck["state"], code: AppleCheck["code"], more: Partial<AppleCheck> = {}): AppleCheck =>
  ({ name, state, code, value: null, source: null, measuredAt: null, ...more });
const macos = check("macos", "pass", "macos_ok", { value: "27.2", source: "this_mac" });
const chip = check("chip", "pass", "chip_ok", { value: "Apple M2", source: "this_mac" });
const measured = check("window", "pass", "window_ok", { measuredAt: MEASURED });
const unmeasured = check("window", "unverified", "window_not_measured");
// What the server sends for the window while the version or the chip is not met: it is not measured.
const waits = check("window", "unverified", "window_waits");
const reading = (checks: AppleCheck[], more: Partial<AppleRequirements> = {}): AppleRequirements => ({
  saved: true, native: true, met: checks.every((entry) => entry.state === "pass"), checks, measurementError: null, ...more
});
const met = reading([macos, chip, measured]);

/** The block as the page shows a reading: the block is there first, and then the answer comes. */
function block(requirements: AppleRequirements | string | null, locale: Locale = "en", canCheck = true) {
  const onCheck = vi.fn();
  const shown = typeof requirements === "string" ? { failure: requirements, n: 1 } : requirements && { requirements, n: 1 };
  const at = (reading: AppleReading) => <AppleRequirementsBlock reading={reading} checking={false} canCheck={canCheck} onCheck={onCheck} locale={locale} />;
  render(at(null)).rerender(at(shown));
  return onCheck;
}
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;

describe("the Requirements block", () => {
  it("names all three requirements and the choice of another provider whatever the checks say", () => {
    block(null);
    expect(screen.getByRole("heading", { name: "Requirements" })).toBeTruthy();
    const intro = screen.getByText(/^Apple's on-device model needs three things/).textContent;
    expect(intro).toContain("macOS 27.2 or later, an Apple M2 or newer M-series chip, and a context window of at least 8,192 tokens");
    expect(intro).toContain("sends nothing to this card and does not switch to another provider by itself");
    expect(intro).toContain("The other cards work as before: you can choose one of them.");
    cleanup();
    block(null, "de");
    expect(screen.getByRole("heading", { name: "Voraussetzungen" })).toBeTruthy();
    const text = screen.getByText(/^Apples On-Device-Modell setzt/).textContent;
    expect(text).toContain("macOS 27.2 oder neuer, einen Apple M2 oder einen neueren Chip der M-Reihe und ein Kontextfenster von mindestens 8.192 Token");
    expect(text).toContain("wechselt nicht von selbst zu einem anderen Anbieter");
  });

  it("shows a Mac that meets all three, with where each fact came from and when the window was measured", () => {
    const onCheck = block(met);
    expect(screen.getAllByText("Met")).toHaveLength(3);
    expect(screen.getByText("macOS 27.2: 27.2 or later. Read from this Mac.")).toBeTruthy();
    expect(screen.getByText("Apple M2: M2 or newer. Read from this Mac.")).toBeTruthy();
    expect(screen.getByText(`Context window: at least 8,192 tokens. Measured ${new Date(MEASURED).toLocaleString("en")}.`)).toBeTruthy();
    fireEvent.click(button("Check requirements"));
    expect(onCheck).toHaveBeenCalledOnce();
    expect(screen.queryByText(/needs the flag/)).toBeNull();
    cleanup();
    const stated = { source: "statement" as const };
    block(reading([{ ...macos, ...stated, value: "27.3" }, { ...chip, ...stated, value: "Apple M4 Max" }, measured], { native: false }), "de");
    expect(screen.getAllByText("Erfüllt")).toHaveLength(3);
    expect(screen.getByText("macOS 27.3: 27.2 oder neuer. In APPLE_FM_HOST_VERSION angegeben.")).toBeTruthy();
    expect(screen.getByText("Apple M4 Max: M2 oder neuer. In APPLE_FM_HOST_CHIP angegeben.")).toBeTruthy();
    expect(screen.getByText(`Kontextfenster: mindestens 8.192 Token. Gemessen am ${new Date(MEASURED).toLocaleString("de")}.`)).toBeTruthy();
  });

  it.each([
    [check("macos", "fail", "macos_too_old", { value: "27.1" }), /^macOS 27\.1 is older than 27\.2\. Update macOS on the Mac that runs fm serve/, /^macOS 27\.1 ist älter als 27\.2\./],
    [check("macos", "unverified", "macos_unreadable"), /could not read this Mac's macOS version\. Run sw_vers -productVersion/, /Führen Sie im Terminal sw_vers -productVersion aus/],
    [check("macos", "unverified", "macos_not_stated"), /^LoonInspect cannot read the macOS version of the Mac that runs fm serve\..*set APPLE_FM_HOST_VERSION to what it prints and APPLE_FM_HOST_ENDPOINT to this card's base URL\./, /die Ausgabe als APPLE_FM_HOST_VERSION und die Basis-URL dieser Karte als APPLE_FM_HOST_ENDPOINT/],
    [check("chip", "fail", "chip_too_old", { value: "Apple M1 Pro" }), /^Apple M1 Pro is not an M2 or newer M-series chip\. This cannot be changed on this Mac\. Choose another provider/, /^Apple M1 Pro ist kein M2 oder neuerer Chip der M-Reihe\./],
    [check("chip", "unverified", "chip_unreadable"), /Run sysctl -n machdep\.cpu\.brand_string in Terminal/, /Führen Sie im Terminal sysctl -n machdep\.cpu\.brand_string aus/],
    [check("chip", "unverified", "chip_not_stated"), /^LoonInspect cannot read the chip of the Mac that runs fm serve\..*set APPLE_FM_HOST_CHIP to what it prints, for example Apple M2 Pro, and APPLE_FM_HOST_ENDPOINT to this card's base URL\./, /zum Beispiel Apple M2 Pro, als APPLE_FM_HOST_CHIP und die Basis-URL dieser Karte als APPLE_FM_HOST_ENDPOINT/],
    [unmeasured, /has not been measured for this base URL, model, macOS version and chip\. Choose Check requirements\. LoonInspect sends fm serve three made-up requests, the largest of 8,192 tokens, with nothing from your fleet in them, and records whether fm serve accepted the largest\. If fm serve refuses the largest, LoonInspect asks twice more to be sure\. This can take a minute\.$/, /noch nicht gemessen\. Wählen Sie „Voraussetzungen prüfen“\. LoonInspect sendet fm serve drei erfundene Anfragen, die nichts aus Ihrer Flotte enthalten, die größte mit 8\.192 Token, und hält fest, ob fm serve die größte angenommen hat\. Lehnt fm serve die größte ab, fragt LoonInspect zur Sicherheit noch zweimal nach\. Das kann eine Minute dauern\.$/],
    [check("window", "fail", "window_too_small"), /^fm serve refused a made-up request of 8,192 tokens, so its context window is smaller than 8,192 tokens\..*Or choose another provider\.$/, /kleiner als 8\.192 Token\..*Oder wählen Sie einen anderen Anbieter\.$/]
  ])("says which requirement failed and what to do: $0.code", (failed, english, german) => {
    const checks = [macos, chip, measured].map((entry) => (entry.name === failed.name ? failed : entry));
    block(reading(checks));
    expect(screen.getByText(english)).toBeTruthy();
    expect(screen.getAllByText("Met")).toHaveLength(2);
    expect(screen.getByText(failed.state === "fail" ? "Not met" : "Not verified")).toBeTruthy();
    cleanup();
    block(reading(checks), "de");
    expect(screen.getByText(german)).toBeTruthy();
    expect(screen.getByText(failed.state === "fail" ? "Nicht erfüllt" : "Nicht geprüft")).toBeTruthy();
  });

  it("has words in both languages for every code the server can send", () => {
    expect(APPLE_CHECK_CODES).toHaveLength(16);
    expect(Object.keys(appleRequirementsEnglish.lines).sort()).toEqual([...APPLE_CHECK_CODES].sort());
    expect(Object.keys(appleRequirementsGerman.lines).sort()).toEqual([...APPLE_CHECK_CODES].sort());
    for (const code of APPLE_CHECK_CODES) {
      const sample = check("chip", "fail", code, { value: "Apple M1", source: "statement" });
      const english = appleRequirementsEnglish.lines[code](sample, "today");
      expect(english.length).toBeGreaterThan(20);
      expect(appleRequirementsGerman.lines[code](sample, "heute")).not.toBe(english);
    }
  });

  it.each([
    ["en", appleRequirementsEnglish, "Not verified"],
    ["de", appleRequirementsGerman, "Nicht geprüft"]
  ] as const)("says that the window waits for the other two, and why nothing is sent: %s", (locale, copy, state) => {
    block(reading([check("macos", "fail", "macos_too_old", { value: "26.4", source: "statement" }), chip, waits]), locale);
    const line = copy.lines.window_waits(waits, null);
    expect(screen.getByText(line)).toBeTruthy();
    expect(line).toMatch(locale === "en" ? /^Not measured, because another requirement above is not met\./ : /^Nicht gemessen, weil eine andere Voraussetzung oben nicht erfüllt ist\./);
    expect(line).toMatch(/fm serve/);
    // It is no verdict on the window: not "Not met", and no word of a measurement that failed.
    expect(screen.getAllByText(state)).toHaveLength(1);
    expect(line).not.toMatch(/8[.,]192/);
  });

  it.each([
    ["en", appleRequirementsEnglish, "container", /LoonInspect's \.env/],
    ["de", appleRequirementsGerman, "Container", /\.env von LoonInspect/]
  ] as const)("tells a missing statement, one about another endpoint and one it cannot read apart: %s", (_locale, copy, container, env) => {
    const stated = (name: "macos" | "chip", code: AppleCheck["code"], value: string | null = null) =>
      copy.lines[code](check(name, "unverified", code, value === null ? {} : { value, source: "statement" }), null);
    const lines = {
      macosMissing: stated("macos", "macos_not_stated"),
      chipMissing: stated("chip", "chip_not_stated"),
      macosElsewhere: stated("macos", "macos_stated_elsewhere"),
      chipElsewhere: stated("chip", "chip_stated_elsewhere"),
      macosUnreadable: stated("macos", "macos_statement_unreadable", "27.2 beta"),
      chipUnreadable: stated("chip", "chip_statement_unreadable", "M2Pro")
    };
    expect(new Set(Object.values(lines)).size).toBe(6);
    for (const line of Object.values(lines)) {
      // Shown in a container and in the Mac app whose card names another machine: it says where
      // the statement goes for each, and never that LoonInspect runs in a container.
      expect(line).not.toMatch(/runs in a container|läuft in einem Container/);
      expect(line).toMatch(env);
      expect(line).toContain(container);
      expect(line).toContain("~/Library/Application Support/LoonInspect/.env");
      expect(line).toContain("docker compose up -d");
    }
    // Nothing stated: the command to run and both settings to set.
    expect(lines.macosMissing).toContain("sw_vers -productVersion");
    expect(lines.macosMissing).toContain("APPLE_FM_HOST_VERSION");
    expect(lines.macosMissing).toContain("APPLE_FM_HOST_ENDPOINT");
    expect(lines.chipMissing).toContain("sysctl -n machdep.cpu.brand_string");
    expect(lines.chipMissing).toContain("APPLE_FM_HOST_CHIP");
    expect(lines.chipMissing).toContain("APPLE_FM_HOST_ENDPOINT");
    // Stated for another endpoint: the two settings that decide which endpoint a statement is about.
    for (const line of [lines.macosElsewhere, lines.chipElsewhere]) {
      expect(line).toContain("APPLE_FM_HOST_ENDPOINT");
      expect(line).toContain("APPLE_FM_HOST_REACH");
      expect(line).not.toContain("sw_vers");
    }
    // Stated and unreadable: what was typed, and the command that prints the right form.
    expect(lines.macosUnreadable).toContain("27.2 beta");
    expect(lines.macosUnreadable).toContain("sw_vers -productVersion");
    expect(lines.macosUnreadable).toMatch(/27\.2[.,]? /);
    expect(lines.chipUnreadable).toContain("M2Pro");
    expect(lines.chipUnreadable).toContain("sysctl -n machdep.cpu.brand_string");
    expect(lines.chipUnreadable).toContain("Apple M2 Pro");
    // A statement that cannot be read is not a chip that fails.
    expect(lines.chipUnreadable).not.toMatch(/cannot be changed|lässt sich auf diesem Mac nicht ändern/);
  });

  it("gives the server's reason when the window could not be measured, and leaves the last verdict up", () => {
    const reason = "Connection refused. Check that the endpoint is running and its port is reachable.";
    block(reading([macos, chip, unmeasured], { measurementError: reason }));
    expect(screen.getByRole("alert").textContent).toBe(
      `LoonInspect could not measure the context window: ${reason} Check that fm serve is running on the Mac, choose Load models to see whether it answers, then choose Check requirements.`
    );
    expect(screen.getByText(/has not been measured/)).toBeTruthy();
    cleanup();
    block(reading([macos, chip, unmeasured], { measurementError: reason }), "de");
    expect(screen.getByRole("alert").textContent).toContain(`LoonInspect konnte das Kontextfenster nicht messen: ${reason} Prüfen Sie`);
  });

  it("says why Check requirements cannot be chosen, and only when that is the reason", () => {
    const unavailable = "Check requirements needs the flag, the consent, system:write and a saved card.";
    block(met, "en", false);
    expect(button("Check requirements").disabled).toBe(true);
    expect(screen.getByText(unavailable)).toBeTruthy();
    cleanup();
    block(reading([macos, chip, unmeasured], { saved: false }));
    expect(button("Check requirements").disabled).toBe(true);
    expect(screen.getByText(unavailable)).toBeTruthy();
    cleanup();
    block("The requirements could not be read. Reload this page to try again.");
    expect(button("Check requirements").disabled).toBe(true);
    expect(screen.getByRole("alert").textContent).toBe("The requirements could not be read. Reload this page to try again.");
    expect(screen.queryByText(unavailable)).toBeNull();
    cleanup();
    block(met, "de", false);
    expect(screen.getByText("„Voraussetzungen prüfen“ setzt das Flag, die Einwilligung, system:write und eine gespeicherte Karte voraus.")).toBeTruthy();
  });

  it("says what comes while it is shown, and not what it is put on the page with", () => {
    const reason = "Connection refused. Check that the endpoint is running and its port is reachable.";
    const refused = { failure: "AI inference consent is off. Turn it on in Settings › Data Sharing." };
    const down = { requirements: reading([macos, chip, measured], { measurementError: reason }) };
    const passed = { requirements: met };
    const verdict = "All three requirements are met for the saved card.";
    for (const [held, words] of [[refused, refused.failure], [down, appleRequirementsEnglish.measurementError(reason)], [passed, null]] as const) {
      const at = (n: number, checked: boolean) => <AppleRequirementsBlock reading={{ ...held, checked, n }} checking={false} canCheck onCheck={() => undefined} locale="en" />;
      // A card left and shown again: what the page holds was said while the card was last on
      // the screen, so it is no longer a press's answer. Neither its failure nor a verdict is here.
      const view = render(at(4, false));
      expect(screen.queryByRole("alert")).toBeNull();
      expect(screen.getByRole("status").textContent).toBe("");
      if (words) expect(screen.queryByText(words)).toBeNull();
      expect(screen.queryAllByText("Met")).toHaveLength("requirements" in held ? 3 : 0);
      // The next answer comes while the block is on the page, and is said.
      view.rerender(at(5, true));
      expect(screen.queryByRole("alert")?.textContent ?? null).toBe(words);
      expect(screen.getByRole("status").textContent).toBe(words ? "" : verdict);
      cleanup();
      // A press's answer that came while the card was off the screen has been said to nobody:
      // the block it is put on the page with is the one that says it.
      render(at(4, true));
      expect(screen.queryByRole("alert")?.textContent ?? null).toBe(words);
      expect(screen.getByRole("status").textContent).toBe(words ? "" : verdict);
      cleanup();
    }
  });

  it.each([
    null,
    { ...met, checks: [macos, chip] },
    { ...met, checks: [chip, macos, measured] },
    { ...met, checks: [macos, chip, { ...measured, code: "window_probably_fine" }] },
    { ...met, checks: [macos, chip, { ...measured, state: "ok" }] },
    { ...met, met: "yes" },
    { checks: [macos, chip, measured] }
  ])("reads a body that is not the three checks as unreadable, never as met: case %#", (body) => {
    expect(isAppleRequirements(body)).toBe(false);
    expect(isAppleRequirements(met)).toBe(true);
  });
});

const apple = { provider: "apple_fm", baseUrl: "http://127.0.0.1:1976/v1", model: "system", key: "none" };
const ollama = { provider: "openai_compatible", baseUrl: "http://127.0.0.1:11434/v1", model: "qwen", key: "optional" };
const REQUIREMENTS = "/system/ai/apple/requirements";
const CHECK = "/system/ai/apple/requirements/check";
const APPLE_CARD = "/system/ai/configs/apple_fm";
const answered = {
  provider: "openai_compatible", wire: "openai_chat", destination: "http://127.0.0.1:11434", model: "qwen", outcome: "answered",
  content: "pong", reasoning: null, finishReason: "stop", completionTokens: 1, latencyMs: 5, error: null
};

/** The Settings page on a Mac with both cards saved. `requirements` is what the read answers
 *  with; `checked` is what Check requirements answers with (a function may throw or wait). */
function page(requirements: unknown, checked: () => unknown = () => met, appleSaved = true) {
  const savedCard = (entry: typeof apple, at: string) => ({ ...entry, hostReach: "custom", hasKey: false, reasoningEffort: null, updatedAt: at, updatedBy: "admin" });
  const configs: unknown[] = [...(appleSaved ? [savedCard(apple, "2026-12-19T06:00:00Z")] : []), savedCard(ollama, "2026-12-19T06:00:00Z")];
  const current = { requirements };
  let saves = 0;
  const reads: Record<string, unknown> = {
    "/system/data-sharing": { aiInference: true },
    "/system/ai/host": { runtime: "mac_app", hostOs: "macos", appleSilicon: true, evidence: {} },
    "/system/ai/providers": { entries: [apple, ollama].map((entry) => ({ ...entry, models: [entry.model], usesHostReach: false })), reaches: [], reasoningEfforts: [] },
    "/system/ai/configs": { configs }
  };
  vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
    if (path === REQUIREMENTS) return current.requirements;
    if (path === CHECK && opts?.method === "POST") {
      current.requirements = await checked();
      return current.requirements;
    }
    if (path === APPLE_CARD && opts?.method === "PUT") {
      // The card is kept as it was sent, and every Save moves its stamp, as on the server.
      const sent = opts.json as { baseUrl: string; model: string };
      const card = savedCard({ ...apple, baseUrl: sent.baseUrl, model: sent.model }, `2026-12-19T07:0${saves++}:00Z`);
      configs.splice(0, appleSaved ? 1 : 0, card);
      theirs = undefined;
      return card;
    }
    if (path === "/system/ai/configs" && !opts?.method && theirs !== undefined) {
      const change = theirs;
      return { configs: (configs as Array<{ provider: string }>).flatMap((entry) => (entry.provider !== "apple_fm" ? [entry] : change ? [{ ...entry, ...change }] : [])) };
    }
    if (path === "/system/data-sharing" && opts?.method === "PUT") {
      reads[path] = { aiInference: (opts.json as { aiInference: boolean }).aiInference };
    }
    if (path === "/system/ai/test" && opts?.method === "POST") return answered;
    return reads[path];
  });
  view = render(settings());
  return current;
}
const settings = () => <MemoryRouter><LocaleProvider><AISettingsPage /></LocaleProvider></MemoryRouter>;
let view: ReturnType<typeof render>;
const calls = (path: string) => vi.mocked(apiRequest).mock.calls.filter(([asked]) => asked === path);
function requirementsCard(heading: string): HTMLElement {
  const card = screen.getByRole("heading", { name: heading }).parentElement;
  if (!card) throw new Error("Requirements card missing");
  return card;
}
/** A line where Save and Send are: in their part of the page, after the row of buttons, and not
 *  in the Requirements block further up, which may be off the screen. Null when it is not there. */
function besideSave(save: string, line: string, heading: string): HTMLElement | null {
  const row = button(save).parentElement;
  const found = row?.parentElement ? within(row.parentElement).queryByText(line) : null;
  if (!row || !found) return null;
  const after = (row.compareDocumentPosition(found) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
  return after && !requirementsCard(heading).contains(found) ? found : null;
}
/** Each Check requirements waits for its answer from the test, and an answer changes nothing a
 *  read returns: one made before a Save can arrive after it, when the server holds something else. */
function heldChecks() {
  const give: Array<(body: AppleRequirements) => void> = [];
  const waits = [0, 1].map((at) => new Promise<AppleRequirements>((done) => { give[at] = done; }));
  const rest = vi.mocked(apiRequest).getMockImplementation();
  if (!rest) throw new Error("heldChecks comes after page()");
  let asked = 0;
  vi.mocked(apiRequest).mockImplementation(async (path, opts) => (path === CHECK && opts?.method === "POST" ? waits[asked++] : rest(path, opts)));
  return { answer: (at: number, body: AppleRequirements) => act(async () => { give[at](body); await waits[at]; }) };
}
/** From here on each read of the requirements waits for the test to answer it, in the order sent. */
function heldReads() {
  const rest = vi.mocked(apiRequest).getMockImplementation();
  if (!rest) throw new Error("heldReads comes after page()");
  const sent: Array<(body: unknown) => void> = [];
  vi.mocked(apiRequest).mockImplementation(async (path, opts) =>
    (path === REQUIREMENTS ? new Promise((done) => { sent.push(done); }) : rest(path, opts)));
  return { sent, answer: (at: number, body: unknown) => act(async () => { sent[at](body); await new Promise((done) => setTimeout(done, 0)); }) };
}
/** Another administrator saves the Apple card with `change`, or removes it (null), and this page
 *  learns of it: its saved cards are read again when the consent changes, so the consent is
 *  withdrawn and granted. The switches end as they began, unless `consent` is false: then it
 *  stays withdrawn. */
async function savedElsewhere(change: Record<string, unknown> | null, consent = true) {
  theirs = change;
  fireEvent.click(button("Withdraw consent"));
  await screen.findByText("Consent withdrawn.");
  if (consent) {
    fireEvent.click(button("Grant consent"));
    await screen.findByText("Consent granted.");
  }
  await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
}
/** Another card and back. */
async function awayAndBack() {
  fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
  await screen.findByDisplayValue(ollama.baseUrl);
  fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
  await screen.findByDisplayValue(apple.baseUrl);
}
const SAVED_ELSEWHERE = "2026-12-19T08:00:00Z";
const ELSEWHERE = "http://localhost:1976/v1";
const REFUSAL = "AI inference consent is off. Turn it on in Settings › Data Sharing.";
const TOO_OLD = check("macos", "fail", "macos_too_old", { value: "26.4", source: "statement" });

describe("the Apple card in Settings", () => {
  it("does not send while a requirement is unmet, and leaves the other card as it is", async () => {
    const failing = reading([macos, check("chip", "fail", "chip_too_old", { value: "Apple M1" }), waits]);
    page(failing);
    expect(await screen.findByText(/^Apple M1 is not an M2 or newer M-series chip\./)).toBeTruthy();
    expect(screen.getByText(/^Not measured, because another requirement above is not met\./)).toBeTruthy();
    expect(button("Send").disabled).toBe(true);
    expect(screen.getByText("Sending to this card needs all three requirements above to be met.")).toBeTruthy();
    // Save, Remove and Load models are not requirements' business.
    expect(button("Save").disabled).toBe(false);
    expect(button("Remove").disabled).toBe(false);
    expect(button("Load models").disabled).toBe(false);

    // The other provider is chosen by hand, shows no Requirements block and sends under its own rules.
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    expect(screen.queryByRole("heading", { name: "Requirements" })).toBeNull();
    expect(screen.queryByText(/Sending to this card needs/)).toBeNull();
    expect(button("Send").disabled).toBe(false);
    fireEvent.click(button("Send"));
    expect(await screen.findByText("pong")).toBeTruthy();
    expect(calls("/system/ai/test")[0][1]).toMatchObject({ json: { provider: "openai_compatible", baseUrl: ollama.baseUrl } });
    expect(calls(CHECK)).toHaveLength(0);
  });

  it("sends once all three are met, and reads the checks without measuring anything", async () => {
    page(met);
    expect(await screen.findByText("Apple M2: M2 or newer. Read from this Mac.")).toBeTruthy();
    expect(button("Send").disabled).toBe(false);
    expect(screen.queryByText(/Sending to this card needs/)).toBeNull();
    expect(calls(REQUIREMENTS)).toHaveLength(1);
    expect(calls(CHECK)).toHaveLength(0);
  });

  it.each([
    ["en", appleRequirementsEnglish, "All three requirements are met for the saved card.", "Not all requirements are met or verified for the saved card. See the requirements above.", "Send"],
    ["de", appleRequirementsGerman, "Alle drei Voraussetzungen sind für die gespeicherte Karte erfüllt.", "Nicht alle Voraussetzungen sind für die gespeicherte Karte erfüllt oder geprüft. Siehe die Voraussetzungen oben.", "Senden"]
  ] as const)("keeps focus, blocks a second press and announces both verdicts: %s", async (locale, copy, metLine, unmetLine, send) => {
    localStorage.setItem("locale", locale);
    let finish!: (value: AppleRequirements) => void;
    let pending = new Promise<AppleRequirements>((done) => { finish = done; });
    page(reading([macos, chip, unmeasured]), () => pending);
    await screen.findByText(copy.lines.window_not_measured(unmeasured, null));
    const control = button(copy.check);
    const status = within(requirementsCard(copy.heading)).getByRole("status");
    expect(status.textContent).toBe("");
    expect(button(send).disabled).toBe(true);
    control.focus();
    fireEvent.click(control);
    expect(status.textContent).toBe(copy.checking);
    expect(control.disabled).toBe(false);
    expect(control.getAttribute("aria-disabled")).toBe("true");
    expect(document.activeElement).toBe(control);
    fireEvent.click(control);
    expect(calls(CHECK)).toHaveLength(1);
    expect(calls(CHECK)[0][1]).toEqual({ method: "POST" });
    await act(async () => { finish(met); await pending; });
    expect(status.textContent).toBe(metLine);
    expect(control.getAttribute("aria-disabled")).toBeNull();
    expect(document.activeElement).toBe(control);
    expect(button(send).disabled).toBe(false);

    pending = new Promise<AppleRequirements>((done) => { finish = done; });
    fireEvent.click(control);
    expect(status.textContent).toBe(copy.checking);
    const unmet = reading([macos, chip, check("window", "fail", "window_too_small")]);
    await act(async () => { finish(unmet); await pending; });
    expect(status.textContent).toBe(unmetLine);
    expect(button(send).disabled).toBe(true);
    expect(calls(CHECK)).toHaveLength(2);
  });

  it.each([
    ["en", appleRequirementsEnglish], ["de", appleRequirementsGerman]
  ] as const)("announces a failed check as an alert and clears the status: %s", async (locale, copy) => {
    localStorage.setItem("locale", locale);
    let refuse!: (error: unknown) => void;
    const pending = new Promise<AppleRequirements>((_done, failed) => { refuse = failed; });
    page(met, () => pending);
    await screen.findByText(copy.lines.chip_ok(chip, null));
    const card = requirementsCard(copy.heading);
    const status = within(card).getByRole("status");
    fireEvent.click(button(copy.check));
    expect(status.textContent).toBe(copy.checking);
    await act(async () => { refuse(new Error("Not available")); await pending.catch(() => undefined); });
    expect(within(card).getByRole("alert").textContent).toBe(copy.checkFailed);
    expect(status.textContent).toBe("");
    expect(within(card).queryByText(copy.state.pass)).toBeNull();
  });

  it.each([
    ["en", appleRequirementsEnglish, "Send"], ["de", appleRequirementsGerman, "Senden"]
  ] as const)("keeps the keyboard's place when a check is refused, and says each refusal: %s", async (locale, copy, send) => {
    localStorage.setItem("locale", locale);
    const refusal = "AI inference consent is off. Turn it on in Settings › Data Sharing.";
    let refuse!: (error: unknown) => void;
    let pending!: Promise<AppleRequirements>;
    page(reading([macos, chip, unmeasured]), () => pending);
    await screen.findByText(copy.lines.window_not_measured(unmeasured, null));
    const card = requirementsCard(copy.heading);
    const status = within(card).getByRole("status");
    const control = button(copy.check);
    control.focus();
    const said: HTMLElement[] = [];
    for (let press = 0; press < 2; press += 1) {
      pending = new Promise<AppleRequirements>((_done, failed) => { refuse = failed; });
      fireEvent.click(control);
      // While it measures it is busy, not gone: the second press retries a check that failed, with
      // nothing read to stand on, and the button must stay under the keyboard then too. The alert
      // of the press before has left, so the next one is new to a screen reader.
      expect(status.textContent).toBe(copy.checking);
      expect(within(card).queryByRole("alert")).toBeNull();
      expect(control.disabled).toBe(false);
      expect(control.getAttribute("aria-disabled")).toBe("true");
      expect(document.activeElement).toBe(control);
      await act(async () => { refuse(new ApiError(409, refusal)); await pending.catch(() => undefined); });
      const alert = within(card).getByRole("alert");
      expect(said).not.toContain(alert);
      said.push(alert);
      expect(alert.textContent).toBe(refusal);
      expect(status.textContent).toBe("");
      // Still a button under the keyboard, and one that can be chosen again.
      expect(control.disabled).toBe(false);
      expect(control.getAttribute("aria-disabled")).toBeNull();
      expect(document.activeElement).toBe(control);
    }
    expect(calls(CHECK)).toHaveLength(2);
    expect(within(card).queryByText(copy.state.pass)).toBeNull();
    expect(button(send).disabled).toBe(true);
  });

  it.each([
    ["en", appleRequirementsEnglish], ["de", appleRequirementsGerman]
  ] as const)("says a measurement that could not finish each time, and never as met: %s", async (locale, copy) => {
    localStorage.setItem("locale", locale);
    const reason = "Connection refused. Check that the endpoint is running and its port is reachable.";
    // What the server answers when fm serve is down behind a card it measured before: the last
    // verdict stands, and the answer says why this measurement did not finish.
    const down = { ...met, measurementError: reason };
    let finish!: (value: AppleRequirements) => void;
    let pending = new Promise<AppleRequirements>((done) => { finish = done; });
    page(met, () => pending);
    await screen.findByText(copy.lines.chip_ok(chip, null));
    const card = requirementsCard(copy.heading);
    const status = within(card).getByRole("status");
    const control = button(copy.check);
    const said: HTMLElement[] = [];
    for (let press = 0; press < 2; press += 1) {
      pending = new Promise<AppleRequirements>((done) => { finish = done; });
      fireEvent.click(control);
      // While it measures, the failure before is off the page: the next one appears, and is announced.
      expect(within(card).queryByRole("alert")).toBeNull();
      expect(status.textContent).toBe(copy.checking);
      await act(async () => { finish(down); await pending; });
      const alert = within(card).getByRole("alert");
      expect(said).not.toContain(alert);
      said.push(alert);
      expect(alert.textContent).toBe(copy.measurementError(reason));
      // The stored verdict still reads as met above, and nothing says this press found it so.
      expect(status.textContent).toBe("");
      expect(within(card).getAllByText(copy.state.pass)).toHaveLength(3);
      expect(control.disabled).toBe(false);
    }
    expect(calls(CHECK)).toHaveLength(2);
  });

  it("says a check's verdict once, and not again when the card is next shown", async () => {
    page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Check requirements"));
    await screen.findByText("All three requirements are met for the saved card.");
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    // Back on the card, before its read lands: the region is there, with nothing in it.
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    expect(within(requirementsCard("Requirements")).getByRole("status").textContent).toBe("");
    await waitFor(() => expect(calls(REQUIREMENTS)).toHaveLength(2));
    expect(within(requirementsCard("Requirements")).getByRole("status").textContent).toBe("");
    expect(screen.getByText(/^Context window: at least 8,192 tokens\. Measured /)).toBeTruthy();
  });

  it.each([
    ["en", appleRequirementsEnglish, "Save", "Saved on this server.", "Send", "Sending needs the flag on, consent granted, system:write, and every field filled."],
    ["de", appleRequirementsGerman, "Speichern", "Auf diesem Server gespeichert.", "Senden", "Senden setzt das Flag, die Einwilligung, system:write und ausgefüllte Felder voraus."]
  ] as const)("says beside Save that the window is being measured, and what that came to: %s", async (locale, copy, save, saved, send, switches) => {
    localStorage.setItem("locale", locale);
    page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(copy.lines.window_not_measured(unmeasured, null));
    // Only Apple's requirements hold Send back, and only their sentence says so.
    expect(screen.getByText(copy.sendBlocked)).toBeTruthy();
    expect(screen.queryByText(switches)).toBeNull();
    expect(screen.queryByText(copy.nearMeasuring)).toBeNull();

    // The Save starts a measurement. The person who pressed it is told so where they are.
    fireEvent.click(button(save));
    await screen.findByText(saved);
    const near = await screen.findByText(copy.nearMeasuring);
    // Where Save is, not in the Requirements block: that is the reason the line exists.
    expect(besideSave(save, copy.nearMeasuring, copy.heading)).toBe(near);
    // Plain text: the Requirements block's own region is what a screen reader hears, once.
    expect(near.closest("[role=status], [role=alert]")).toBeNull();
    const card = requirementsCard(copy.heading);
    expect(within(card).getByRole("status").textContent).toBe(copy.checking);
    expect(screen.queryByText(copy.sendBlocked)).toBeNull();
    expect(button(send).disabled).toBe(true);

    // It could not finish: said here as well, with where the reason is.
    const reason = "Connection refused. Check that the endpoint is running and its port is reachable.";
    await checks.answer(0, reading([macos, chip, unmeasured], { measurementError: reason }));
    expect(screen.queryByText(copy.nearMeasuring)).toBeNull();
    expect(besideSave(save, copy.nearNotMeasured, copy.heading)).toBeTruthy();
    expect(within(card).getByRole("alert").textContent).toBe(copy.measurementError(reason));
    expect(screen.getByText(copy.sendBlocked)).toBeTruthy();

    // The button's own measurement is said here too, and so is a card that now meets all three.
    fireEvent.click(button(copy.check));
    expect(besideSave(save, copy.nearMeasuring, copy.heading)).toBeTruthy();
    expect(screen.queryByText(copy.nearNotMeasured)).toBeNull();
    await checks.answer(1, met);
    expect(besideSave(save, copy.nearMet, copy.heading)).toBeTruthy();
    expect(screen.queryByText(copy.nearMeasuring)).toBeNull();
    expect(screen.queryByText(copy.sendBlocked)).toBeNull();
    expect(button(send).disabled).toBe(false);
    expect(calls(CHECK)).toHaveLength(2);

    // And the switches' sentence is for when a switch or a field is what is missing.
    fireEvent.change(screen.getByLabelText("Prompt"), { target: { value: "" } });
    expect(button(send).disabled).toBe(true);
    expect(screen.getByText(switches)).toBeTruthy();
  });

  it.each([
    ["en", appleRequirementsEnglish, "Save", "Saved on this server.", "Send"],
    ["de", appleRequirementsGerman, "Speichern", "Auf diesem Server gespeichert.", "Senden"]
  ] as const)("says beside Save that the measurement ended and a requirement is not met: %s", async (locale, copy, save, saved, send) => {
    localStorage.setItem("locale", locale);
    page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(copy.lines.window_not_measured(unmeasured, null));
    fireEvent.click(button(save));
    await screen.findByText(saved);
    await screen.findByText(copy.nearMeasuring);

    // fm serve refused the largest request. That is a finished measurement, not a failed one:
    // no alert, and the line beside Save still says what the measurement came to.
    const small = check("window", "fail", "window_too_small");
    await checks.answer(0, reading([macos, chip, small]));
    expect(besideSave(save, copy.nearUnmet, copy.heading)).toBeTruthy();
    for (const line of [copy.nearMeasuring, copy.nearMet, copy.nearNotMeasured]) expect(screen.queryByText(line)).toBeNull();
    const card = requirementsCard(copy.heading);
    expect(within(card).getByRole("status").textContent).toBe(copy.checkUnmet);
    expect(within(card).queryByRole("alert")).toBeNull();
    expect(within(card).getByText(copy.lines.window_too_small(small, null))).toBeTruthy();
    expect(button(send).disabled).toBe(true);
    expect(calls(CHECK)).toHaveLength(1);
  });

  it("says nothing beside Save about a measurement when the Save starts none", async () => {
    page(met);
    await screen.findByText("Apple M2: M2 or newer. Read from this Mac.");
    fireEvent.click(button("Save"));
    await screen.findByText("Saved on this server.");
    await waitFor(() => expect(calls(REQUIREMENTS).length).toBeGreaterThanOrEqual(2));
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(calls(CHECK)).toHaveLength(0);
    for (const line of [appleRequirementsEnglish.nearMeasuring, appleRequirementsEnglish.nearMet, appleRequirementsEnglish.nearUnmet, appleRequirementsEnglish.nearNotMeasured]) {
      expect(screen.queryByText(line)).toBeNull();
    }
    expect(button("Send").disabled).toBe(false);
  });

  it.each([
    ["en", appleRequirementsEnglish, "Save", "Remove", "Saved on this server."],
    ["de", appleRequirementsGerman, "Speichern", "Entfernen", "Auf diesem Server gespeichert."]
  ] as const)("holds Save and Remove while the window is measured, and says so beside them: %s", async (locale, copy, save, remove, saved) => {
    localStorage.setItem("locale", locale);
    const moved = "http://localhost:1976/v1";
    page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(copy.lines.window_not_measured(unmeasured, null));
    // Remove asks before it removes, and that question is open when the measurement starts.
    fireEvent.click(button(remove));
    fireEvent.click(button(copy.check));
    expect(screen.getByText(copy.nearMeasuring)).toBeTruthy();

    // Both are still buttons under the keyboard, marked as waiting, and a press sends nothing:
    // the measurement that is out is of the card as it stands, and stays so until it ends.
    const saveButton = button(save);
    saveButton.focus();
    for (const waiting of [saveButton, button(remove)]) {
      expect(waiting.disabled).toBe(false);
      expect(waiting.getAttribute("aria-disabled")).toBe("true");
    }
    fireEvent.change(screen.getByDisplayValue(apple.baseUrl), { target: { value: moved } });
    fireEvent.click(saveButton);
    fireEvent.click(button(remove));
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(calls(APPLE_CARD)).toHaveLength(0);
    expect(calls(CHECK)).toHaveLength(1);
    expect(document.activeElement).toBe(saveButton);

    // The measurement ends, and the answer is this card's. Both are available again.
    await checks.answer(0, met);
    expect(within(requirementsCard(copy.heading)).getByRole("status").textContent).toBe(copy.checkMet);
    expect(saveButton.getAttribute("aria-disabled")).toBeNull();
    expect(button(remove).getAttribute("aria-disabled")).toBeNull();
    expect(document.activeElement).toBe(saveButton);

    // Now the Save goes through, and the card at its new address is measured, once.
    fireEvent.click(saveButton);
    await screen.findByText(saved);
    expect(calls(APPLE_CARD)).toHaveLength(1);
    expect(calls(APPLE_CARD)[0][1]).toMatchObject({ method: "PUT", json: { baseUrl: moved } });
    await waitFor(() => expect(calls(CHECK)).toHaveLength(2));
    await checks.answer(1, met);
    expect(calls(CHECK)).toHaveLength(2);
  });

  it.each([
    ["en", appleRequirementsEnglish, "Remove", /^Remove the saved /],
    ["de", appleRequirementsGerman, "Entfernen", /entfernen\?/]
  ] as const)("holds the Remove that asks first as well, when the measurement started before it was pressed: %s", async (locale, copy, remove, question) => {
    localStorage.setItem("locale", locale);
    page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(copy.lines.window_not_measured(unmeasured, null));
    fireEvent.click(button(copy.check));
    expect(screen.getByText(copy.nearMeasuring)).toBeTruthy();

    // Still a button under the keyboard, marked as waiting, and a press asks nothing yet.
    const asks = button(remove);
    asks.focus();
    expect(asks.disabled).toBe(false);
    expect(asks.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(asks);
    expect(screen.queryByText(question)).toBeNull();
    expect(button(remove)).toBe(asks);
    expect(document.activeElement).toBe(asks);
    expect(calls(APPLE_CARD)).toHaveLength(0);

    // The measurement ends, and Remove asks its question as it always did.
    await checks.answer(0, met);
    expect(asks.getAttribute("aria-disabled")).toBeNull();
    fireEvent.click(asks);
    expect(screen.getByText(question)).toBeTruthy();
    expect(calls(APPLE_CARD)).toHaveLength(0);
  });

  it("holds Save and Check requirements from a Save until the measurement it starts has ended", async () => {
    page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(/has not been measured/);
    const status = within(requirementsCard("Requirements")).getByRole("status");
    const saveButton = button("Save");
    const control = button("Check requirements");
    // What the Save button's mark was, each time it changed.
    const marks: Array<string | null> = [];
    new MutationObserver(() => marks.push(saveButton.getAttribute("aria-disabled"))).observe(saveButton, { attributes: true, attributeFilter: ["aria-disabled"] });

    // The Save's own read of the requirements is slow: it has not yet settled whether to measure.
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    let release!: () => void;
    const held = new Promise<void>((done) => { release = done; });
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === REQUIREMENTS) await held;
      return rest(path, opts);
    });
    fireEvent.click(saveButton);
    await screen.findByText("Saved on this server.");
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    // The Save still has the page: a second Save and a check both wait for it.
    expect(saveButton.getAttribute("aria-disabled")).toBe("true");
    expect(control.disabled).toBe(true);
    fireEvent.click(saveButton);
    fireEvent.click(control);
    expect(calls(APPLE_CARD)).toHaveLength(1);
    expect(calls(CHECK)).toHaveLength(0);

    // The read comes in, the card has no measurement, and the measurement begins before the Save
    // lets go: there is no moment between the two in which a Save or a check could be started.
    await act(async () => { release(); await held; });
    await waitFor(() => expect(calls(CHECK)).toHaveLength(1));
    expect(status.textContent).toBe("Measuring the context window…");
    expect(saveButton.getAttribute("aria-disabled")).toBe("true");
    expect(control.disabled).toBe(false);
    expect(control.getAttribute("aria-disabled")).toBe("true");
    expect(marks).not.toContain(null);
    fireEvent.click(saveButton);
    fireEvent.click(control);
    expect(calls(APPLE_CARD)).toHaveLength(1);
    expect(calls(CHECK)).toHaveLength(1);

    await checks.answer(0, met);
    expect(status.textContent).toBe("All three requirements are met for the saved card.");
    expect(saveButton.getAttribute("aria-disabled")).toBeNull();
    expect(control.getAttribute("aria-disabled")).toBeNull();
  });

  it("measures nothing after a Save once the consent was withdrawn before the Save had settled", async () => {
    page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    let release!: () => void;
    const held = new Promise<void>((done) => { release = done; });
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === REQUIREMENTS) await held;
      return rest(path, opts);
    });
    fireEvent.click(button("Save"));
    await screen.findByText("Saved on this server.");
    fireEvent.click(button("Withdraw consent"));
    await screen.findByText("Consent withdrawn.");
    // The Save would now measure the card, and the consent it was pressed under is gone.
    await act(async () => { release(); await held; });
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(calls(CHECK)).toHaveLength(0);
    expect(screen.queryByText("Measuring the context window…")).toBeNull();
    expect(button("Save").getAttribute("aria-disabled")).toBeNull();
    expect(button("Check requirements").disabled).toBe(true);
  });

  it("measures nothing after a Save pressed without consent, though consent is granted before the Save had settled", async () => {
    page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Withdraw consent"));
    await screen.findByText("Consent withdrawn.");
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    let release!: () => void;
    const held = new Promise<void>((done) => { release = done; });
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === REQUIREMENTS) await held;
      return rest(path, opts);
    });
    fireEvent.click(button("Save"));
    await screen.findByText("Saved on this server.");
    fireEvent.click(button("Grant consent"));
    await screen.findByText("Consent granted.");
    // The consent is on now, but this Save was pressed without it: it starts no measurement.
    await act(async () => { release(); await held; });
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(calls(CHECK)).toHaveLength(0);
    expect(screen.queryByText("Measuring the context window…")).toBeNull();
    // The card is still without a measurement, and the button is there to ask for one.
    expect(button("Save").getAttribute("aria-disabled")).toBeNull();
    expect(button("Check requirements").disabled).toBe(false);
  });

  it("keeps the check's answer when the card is left and shown again while it measures", async () => {
    let finish!: (value: AppleRequirements) => void;
    const pending = new Promise<AppleRequirements>((done) => { finish = done; });
    page(reading([macos, chip, unmeasured]), () => pending);
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Check requirements"));
    await screen.findByText("Measuring the context window…");
    expect(calls(REQUIREMENTS)).toHaveLength(1);

    // Another card and back: the Apple card is read again, and the server still has no measurement.
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    await screen.findByDisplayValue(apple.baseUrl);
    await waitFor(() => expect(calls(REQUIREMENTS)).toHaveLength(2));
    expect(await screen.findByText("Measuring the context window…")).toBeTruthy();
    expect(button("Send").disabled).toBe(true);

    // The measurement ends. Its answer is newer than that read and is what the page shows.
    await act(async () => { finish(met); await pending; });
    expect(await screen.findByText(/^Context window: at least 8,192 tokens\. Measured /)).toBeTruthy();
    expect(screen.queryByText(/has not been measured/)).toBeNull();
    expect(screen.queryByText("Measuring the context window…")).toBeNull();
    expect(button("Send").disabled).toBe(false);
    expect(calls(CHECK)).toHaveLength(1);

    // And a read after the check still lands: the card left and shown again reads the server.
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    await waitFor(() => expect(calls(REQUIREMENTS)).toHaveLength(3));
    expect(await screen.findByText(/^Context window: at least 8,192 tokens\. Measured /)).toBeTruthy();
  });

  it("keeps the check's refusal when the card is left and shown again while it measures", async () => {
    let refuse!: (error: unknown) => void;
    const pending = new Promise<AppleRequirements>((_done, failed) => { refuse = failed; });
    const refusal = "AI inference consent is off. Turn it on in Settings › Data Sharing.";
    page(reading([macos, chip, unmeasured]), () => pending);
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Check requirements"));
    await screen.findByText("Measuring the context window…");
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    await waitFor(() => expect(calls(REQUIREMENTS)).toHaveLength(2));
    await act(async () => { refuse(new ApiError(409, refusal)); await pending.catch(() => undefined); });
    expect(await screen.findByText(refusal)).toBeTruthy();
    expect(button("Send").disabled).toBe(true);
  });

  it("shows nothing of a read that was sent while a check ran, during the check or after it", async () => {
    const reason = "Connection refused. Check that the endpoint is running and its port is reachable.";
    const state = page(met);
    const checks = heldChecks();
    await screen.findByText(/^Context window: at least 8,192 tokens\. Measured /);
    fireEvent.click(button("Check requirements"));
    await screen.findByText("Measuring the context window…");
    // Another card and back: the Apple card is read again, while the check is still out.
    const leaveAndReturn = async (reads: number) => {
      fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
      await screen.findByDisplayValue(ollama.baseUrl);
      fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
      await screen.findByDisplayValue(apple.baseUrl);
      await waitFor(() => expect(calls(REQUIREMENTS)).toHaveLength(reads));
      await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    };

    // The first such read answers at once, and differently: as if the card had been removed in
    // another window. The check's answer will be newer, so the page keeps what it shows, and the
    // button under the keyboard stays a button that is busy.
    state.requirements = reading([macos, chip, waits], { saved: false });
    await leaveAndReturn(2);
    expect(screen.getByText(/^Context window: at least 8,192 tokens\. Measured /)).toBeTruthy();
    expect(button("Check requirements").disabled).toBe(false);
    expect(button("Check requirements").getAttribute("aria-disabled")).toBe("true");

    // The second is slow, and will answer with the verdict the server stored before the check.
    state.requirements = met;
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    let release!: () => void;
    const held = new Promise<void>((done) => { release = done; });
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === REQUIREMENTS) await held;
      return rest(path, opts);
    });
    await leaveAndReturn(3);

    // The check could not finish. That is the press's answer, and it is still the answer once the
    // read that was sent before it has come in: the stored verdict is not said as this press's.
    await checks.answer(0, { ...met, measurementError: reason });
    const card = requirementsCard("Requirements");
    const status = within(card).getByRole("status");
    const said: string[] = [];
    new MutationObserver(() => said.push(status.textContent ?? "")).observe(status, { childList: true, characterData: true, subtree: true });
    expect(within(card).getByRole("alert").textContent).toBe(appleRequirementsEnglish.measurementError(reason));
    await act(async () => { release(); await held; });
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(within(card).getByRole("alert").textContent).toBe(appleRequirementsEnglish.measurementError(reason));
    expect(status.textContent).toBe("");
    expect(said).toEqual([]);
    expect(calls(CHECK)).toHaveLength(1);
  });

  it.each([
    // The read on coming back fails: that is no measurement's failure, and no check to try again.
    ["cannot be read", { unreadable: true }, appleRequirementsEnglish.loadFailed],
    // It succeeds: what it shows is the stored verdict, which no press has just found.
    ["is read again", met, null]
  ] as const)("says nothing more of a check's answer once the card was left and, on coming back, %s", async (_case, onReturn, alert) => {
    const state = page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Check requirements"));
    expect(await screen.findByText(appleRequirementsEnglish.nearMet)).toBeTruthy();
    expect(within(requirementsCard("Requirements")).getByRole("status").textContent).toBe("All three requirements are met for the saved card.");

    // Another card and back. The page now shows what this read found, not the check's answer.
    state.requirements = onReturn;
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    await screen.findByDisplayValue(apple.baseUrl);
    await waitFor(() => expect(calls(REQUIREMENTS)).toHaveLength(2));
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });

    const card = requirementsCard("Requirements");
    expect(within(card).queryByRole("alert")?.textContent ?? null).toBe(alert);
    expect(within(card).getByRole("status").textContent).toBe("");
    for (const line of [appleRequirementsEnglish.nearMet, appleRequirementsEnglish.nearNotMeasured, appleRequirementsEnglish.nearMeasuring]) {
      expect(screen.queryByText(line)).toBeNull();
    }
    // With nothing read there is no saved card to check, as on a first read that fails.
    expect(button("Check requirements").disabled).toBe(alert !== null);
    expect(calls(CHECK)).toHaveLength(1);
  });

  it.each([
    ["at another address", { baseUrl: ELSEWHERE, updatedBy: "another" }],
    // The same card, saved again by the same administrator: only the time it was saved moves.
    ["at the same address", { updatedBy: "admin" }]
  ] as const)("drops a check's answer for a card saved elsewhere %s while it ran, and measures the card as it now stands", async (_case, theirs) => {
    const copy = appleRequirementsEnglish;
    // A card that passed: its three lines are up and Send is open.
    const state = page(met);
    const checks = heldChecks();
    await screen.findByText(/^Context window: at least 8,192 tokens\. Measured /);
    expect(button("Send").disabled).toBe(false);
    const card = requirementsCard("Requirements");
    const status = within(card).getByRole("status");
    const said: string[] = [];
    new MutationObserver(() => said.push(status.textContent ?? "")).observe(status, { childList: true, characterData: true, subtree: true });
    const control = button("Check requirements");
    fireEvent.click(control);

    // Another administrator saves the card, and the server holds no measurement for it as saved.
    state.requirements = reading([macos, chip, unmeasured]);
    await savedElsewhere({ ...theirs, updatedAt: SAVED_ELSEWHERE });
    // The page holds their card, and shows when it was saved and by whom.
    expect(screen.getByText(`Saved ${new Date(SAVED_ELSEWHERE).toLocaleString("en")} by ${theirs.updatedBy}`)).toBeTruthy();
    // At once, and for as long as the old check is out, nothing of the card as it was is shown
    // and Send waits. The button under the keyboard is still a button that is busy.
    expect(within(card).queryByText(copy.state.pass)).toBeNull();
    expect(button("Send").disabled).toBe(true);
    expect(status.textContent).toBe(copy.checking);
    expect(control.disabled).toBe(false);
    expect(control.getAttribute("aria-disabled")).toBe("true");
    const reads = calls(REQUIREMENTS).length;

    // The old check answers with a pass. It is of the card as it was, so nothing of it is kept:
    // the page reads the card as it now stands, finds no measurement and measures that one.
    await checks.answer(0, met);
    await waitFor(() => expect(calls(CHECK)).toHaveLength(2));
    expect(calls(REQUIREMENTS)).toHaveLength(reads + 1);
    expect(within(card).queryByText(copy.state.pass)).toBeNull();
    expect(button("Send").disabled).toBe(true);
    expect(status.textContent).toBe(copy.checking);
    expect(screen.queryByText(copy.nearMet)).toBeNull();
    expect(control.disabled).toBe(false);

    // That measurement is the press's answer, and the only verdict that was said.
    await checks.answer(1, met);
    await waitFor(() => expect(status.textContent).toBe(copy.checkMet));
    expect(within(card).getAllByText(copy.state.pass)).toHaveLength(3);
    expect(said.filter((line) => line !== copy.checking && line !== "")).toEqual([copy.checkMet]);
    expect(besideSave("Save", copy.nearMet, copy.heading)).toBeTruthy();
    expect(button("Send").disabled).toBe(false);
    expect(control.getAttribute("aria-disabled")).toBeNull();
    expect(calls(CHECK)).toHaveLength(2);

    // Nothing was typed over the card, so its fields followed the card as it was saved
    // elsewhere, and Send goes to the address that was measured.
    const address = "baseUrl" in theirs ? theirs.baseUrl : apple.baseUrl;
    expect(screen.getByDisplayValue(address)).toBeTruthy();
    fireEvent.click(button("Send"));
    await waitFor(() => expect(calls("/system/ai/test")).toHaveLength(1));
    expect(calls("/system/ai/test")[0][1]).toMatchObject({ json: { provider: "apple_fm", baseUrl: address, model: apple.model, hostReach: "custom" } });
  });

  it.each([
    ["en", appleRequirementsEnglish, "Send"], ["de", appleRequirementsGerman, "Senden"]
  ] as const)("holds Send while the fields differ from the saved card, and says why: %s", async (locale, copy, send) => {
    localStorage.setItem("locale", locale);
    page(met);
    await screen.findByText(copy.lines.chip_ok(chip, null));
    expect(button(send).disabled).toBe(false);
    const typed = "http://192.168.1.20:1976/v1";
    const field = screen.getByDisplayValue(apple.baseUrl);

    // All three are met for the saved card. The fields now name another address, which the
    // server would refuse: it has no measurement for it.
    fireEvent.change(field, { target: { value: typed } });
    expect(button(send).disabled).toBe(true);
    expect(screen.getByText(copy.sendNeedsSaved)).toBeTruthy();
    expect(screen.queryByText(copy.sendBlocked)).toBeNull();
    expect(within(requirementsCard(copy.heading)).getAllByText(copy.state.pass)).toHaveLength(3);
    fireEvent.click(button(send));
    expect(calls("/system/ai/test")).toHaveLength(0);

    // What was typed stays when the card is saved elsewhere, and Send still waits.
    if (locale === "en") {
      await savedElsewhere({ baseUrl: ELSEWHERE, updatedBy: "another", updatedAt: SAVED_ELSEWHERE });
      expect(screen.getByDisplayValue(typed)).toBe(field);
      expect(button(send).disabled).toBe(true);
    } else {
      // The saved address with a slash after it is the same card to the server, and to Send.
      fireEvent.change(field, { target: { value: `${apple.baseUrl}/ ` } });
      expect(button(send).disabled).toBe(false);
      expect(screen.queryByText(copy.sendNeedsSaved)).toBeNull();
      fireEvent.change(screen.getByDisplayValue(apple.model), { target: { value: "system-2" } });
      expect(button(send).disabled).toBe(true);
      expect(screen.getByText(copy.sendNeedsSaved)).toBeTruthy();
    }
  });

  it("holds Send when the host reach it would submit is not the saved card's", async () => {
    const copy = appleRequirementsEnglish;
    page(met);
    await screen.findByText(copy.lines.chip_ok(chip, null));
    // Saved elsewhere with another host reach, at the same address. The fields name the saved
    // card, so Send is open and submits the saved reach.
    await savedElsewhere({ hostReach: "docker_desktop", updatedAt: SAVED_ELSEWHERE });
    await waitFor(() => expect(button("Send").disabled).toBe(false));
    // With a slash typed after the address the page no longer takes the reach from the saved
    // card, and what it would submit is another reach than the one that was measured.
    fireEvent.change(screen.getByDisplayValue(apple.baseUrl), { target: { value: `${apple.baseUrl}/` } });
    expect(button("Send").disabled).toBe(true);
    expect(screen.getByText(copy.sendNeedsSaved)).toBeTruthy();
    fireEvent.change(screen.getByDisplayValue(`${apple.baseUrl}/`), { target: { value: apple.baseUrl } });
    fireEvent.click(button("Send"));
    await waitFor(() => expect(calls("/system/ai/test")).toHaveLength(1));
    expect(calls("/system/ai/test")[0][1]).toMatchObject({ json: { baseUrl: apple.baseUrl, hostReach: "docker_desktop" } });
  });

  it("ends a check as one that did not finish when the saved cards cannot be read after its answer", async () => {
    const copy = appleRequirementsEnglish;
    page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(/has not been measured/);
    const control = button("Check requirements");
    fireEvent.click(control);
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === "/system/ai/configs" && !opts?.method) throw new ApiError(503, "Service unavailable");
      return rest(path, opts);
    });
    // The answer is a pass. Without the saved cards there is no telling which card it is of,
    // so nothing of it is shown and nothing reads as met.
    await checks.answer(0, met);
    const card = requirementsCard("Requirements");
    expect((await within(card).findByRole("alert")).textContent).toBe(copy.checkFailed);
    expect(within(card).queryByText(copy.state.pass)).toBeNull();
    expect(within(card).getByRole("status").textContent).toBe("");
    expect(button("Send").disabled).toBe(true);
    expect(besideSave("Save", copy.nearNotMeasured, copy.heading)).toBeTruthy();
    // The card is still saved on this page, so the check can be chosen again.
    expect(control.disabled).toBe(false);
    expect(calls(CHECK)).toHaveLength(1);
  });

  it("measures the card the page ends up holding when it is saved elsewhere a second time while the first change is being read", async () => {
    const copy = appleRequirementsEnglish;
    const third = { baseUrl: "http://localhost:1977/v1", updatedBy: "a third", updatedAt: "2026-12-19T09:00:00Z" };
    const state = page(met);
    const checks = heldChecks();
    await screen.findByText(/^Context window: at least 8,192 tokens\. Measured /);
    const card = requirementsCard("Requirements");
    const status = within(card).getByRole("status");
    const said: string[] = [];
    new MutationObserver(() => said.push(status.textContent ?? "")).observe(status, { childList: true, characterData: true, subtree: true });
    fireEvent.click(button("Check requirements"));
    state.requirements = reading([macos, chip, unmeasured]);
    await savedElsewhere({ baseUrl: ELSEWHERE, updatedBy: "another", updatedAt: SAVED_ELSEWHERE });

    // A third administrator saves the card just as this page reads the requirements of the
    // second one's: the server answers for the third's card, and the page does not know yet.
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    let reads = 0;
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === REQUIREMENTS && (reads += 1) === 1) theirs = third;
      return rest(path, opts);
    });
    await checks.answer(0, met);

    // The page reads its saved cards after each answer, finds the third's card, and asks again
    // about that one. Only then is anything measured, and nothing was said of the second's card.
    await waitFor(() => expect(calls(CHECK)).toHaveLength(2));
    // Three reads: the check's own two, and the page's read of the card it came to hold.
    expect(reads).toBe(3);
    expect(screen.getByText(`Saved ${new Date(third.updatedAt).toLocaleString("en")} by ${third.updatedBy}`)).toBeTruthy();
    expect(within(card).queryByText(copy.state.pass)).toBeNull();
    expect(said.filter((line) => line !== copy.checking && line !== "")).toEqual([]);
    await checks.answer(1, met);
    await waitFor(() => expect(status.textContent).toBe(copy.checkMet));
    expect(said.filter((line) => line !== copy.checking && line !== "")).toEqual([copy.checkMet]);
    expect(screen.getByDisplayValue(third.baseUrl)).toBeTruthy();
    expect(button("Send").disabled).toBe(false);
    expect(calls(CHECK)).toHaveLength(2);
  });

  it("never opens Send on a late pass for a card that was replaced meanwhile by one that cannot be measured", async () => {
    const copy = appleRequirementsEnglish;
    // A card with no measurement: Send has never been open on it.
    const state = page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(/has not been measured/);
    expect(button("Send").disabled).toBe(true);
    fireEvent.click(button("Check requirements"));
    // The card is saved elsewhere at an address whose Mac is too old, so its window is not measured.
    state.requirements = reading([TOO_OLD, chip, waits]);
    await savedElsewhere({ baseUrl: ELSEWHERE, updatedBy: "another", updatedAt: SAVED_ELSEWHERE });

    // The first card's measurement passes, late. The page shows the card it holds, and that only.
    await checks.answer(0, met);
    const card = requirementsCard("Requirements");
    await within(card).findByText(/^macOS 26\.4 is older than 27\.2\./);
    expect(within(card).getAllByText(copy.state.pass)).toHaveLength(1);
    expect(button("Send").disabled).toBe(true);
    expect(within(card).getByRole("status").textContent).toBe(copy.checkUnmet);
    expect(besideSave("Save", copy.nearUnmet, copy.heading)).toBeTruthy();
    expect(screen.queryByText(copy.nearMet)).toBeNull();
    // Nothing is sent to a Mac whose version is not met, here as anywhere.
    expect(calls(CHECK)).toHaveLength(1);
  });

  it("does not measure the card as it now stands once the consent has been withdrawn", async () => {
    const copy = appleRequirementsEnglish;
    const state = page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(/has not been measured/);
    const control = button("Check requirements");
    fireEvent.click(control);
    // Saved again elsewhere, and the consent this press was made under is withdrawn and stays so.
    await savedElsewhere({ updatedAt: SAVED_ELSEWHERE }, false);
    await checks.answer(0, met);
    const card = requirementsCard("Requirements");
    // The answer is dropped and the card as it stands is read. It has no measurement, and gets
    // none: nothing is sent to fm serve without the consent.
    await waitFor(() => expect(within(card).getByRole("status").textContent).toBe(copy.checkUnmet));
    expect(state.requirements).toEqual(reading([macos, chip, unmeasured]));
    expect(within(card).getByText(copy.lines.window_not_measured(unmeasured, null))).toBeTruthy();
    expect(within(card).getAllByText(copy.state.pass)).toHaveLength(2);
    expect(calls(CHECK)).toHaveLength(1);
    expect(button("Send").disabled).toBe(true);
    expect(control.disabled).toBe(true);
    expect(within(card).getByText(copy.checkUnavailable)).toBeTruthy();
  });

  it("offers the check again after a refusal, though the card was saved again elsewhere at the same address meanwhile", async () => {
    let refuse!: (error: unknown) => void;
    let pending!: Promise<AppleRequirements>;
    const next = () => { pending = new Promise<AppleRequirements>((_done, failed) => { refuse = failed; }); };
    next();
    page(reading([macos, chip, unmeasured]), () => pending);
    await screen.findByText(/has not been measured/);
    const card = requirementsCard("Requirements");
    const control = button("Check requirements");
    fireEvent.click(control);
    await savedElsewhere({ updatedAt: SAVED_ELSEWHERE });

    // The check is refused. It was asked of the card as it was, so the page reads the card as it
    // stands and measures that one, with every switch still on. That is refused as well.
    const [first, refuseFirst] = [pending, refuse];
    next();
    await act(async () => { refuseFirst(new ApiError(409, REFUSAL)); await first.catch(() => undefined); });
    await waitFor(() => expect(calls(CHECK)).toHaveLength(2));
    expect(within(card).queryByRole("alert")).toBeNull();
    const [second, refuseSecond] = [pending, refuse];
    next();
    await act(async () => { refuseSecond(new ApiError(409, REFUSAL)); await second.catch(() => undefined); });
    expect((await within(card).findByRole("alert")).textContent).toBe(REFUSAL);

    // The refusal is of the card the page holds, which is saved: the button is still a button,
    // and the check can be chosen again.
    expect(control.disabled).toBe(false);
    expect(control.getAttribute("aria-disabled")).toBeNull();
    fireEvent.click(control);
    expect(calls(CHECK)).toHaveLength(3);
    expect(within(card).getByRole("status").textContent).toBe("Measuring the context window…");
    expect(control.disabled).toBe(false);
  });

  it("offers no check of a card that was removed elsewhere, whatever a late answer says of it", async () => {
    const copy = appleRequirementsEnglish;
    const state = page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(/has not been measured/);
    const control = button("Check requirements");
    fireEvent.click(control);
    // Removed in another window, and this page's saved cards no longer hold it. The server
    // judges the card's defaults, saved by no one.
    state.requirements = reading([macos, chip, unmeasured], { saved: false });
    await savedElsewhere(null);
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();

    // The check was answered before the removal: it says a card is saved, and that it passes.
    await checks.answer(0, met);
    const card = requirementsCard("Requirements");
    await waitFor(() => expect(within(card).getByRole("status").textContent).toBe(""));
    expect(within(card).getAllByText(copy.state.pass)).toHaveLength(2);
    expect(within(card).getByText(copy.checkUnavailable)).toBeTruthy();
    expect(control.disabled).toBe(true);
    fireEvent.click(control);
    expect(calls(CHECK)).toHaveLength(1);
    expect(button("Send").disabled).toBe(true);
    for (const line of [copy.nearMet, copy.nearUnmet, copy.nearNotMeasured, copy.nearMeasuring]) expect(screen.queryByText(line)).toBeNull();
  });

  it("shows no pass and opens no Send for a removed card while the server's answers still say a card is saved and passes", async () => {
    const copy = appleRequirementsEnglish;
    const state = page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(/has not been measured/);
    const control = button("Check requirements");
    fireEvent.click(control);
    // Removed elsewhere as far as the saved cards go, yet every answer about the requirements
    // says a card is saved and meets all three: the two do not agree, and stay that way.
    state.requirements = met;
    await savedElsewhere(null);
    const reads = calls(REQUIREMENTS).length;
    await checks.answer(0, met);
    const card = requirementsCard("Requirements");
    // The page asks again, three times at most, and then says the check did not finish.
    expect((await within(card).findByRole("alert")).textContent).toBe(copy.checkFailed);
    expect(calls(REQUIREMENTS)).toHaveLength(reads + 3);
    expect(within(card).queryByText(copy.state.pass)).toBeNull();
    expect(within(card).getByRole("status").textContent).toBe("");
    expect(button("Send").disabled).toBe(true);
    expect(control.disabled).toBe(true);
    expect(calls(CHECK)).toHaveLength(1);
    expect(screen.queryByText(copy.nearMet)).toBeNull();
  });

  it("holds the card that replaced a removed one, once the page has read it, and Send until the fields name it", async () => {
    const copy = appleRequirementsEnglish;
    const state = page(reading([macos, chip, unmeasured]));
    const checks = heldChecks();
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Check requirements"));
    state.requirements = reading([macos, chip, unmeasured], { saved: false });
    await savedElsewhere(null);
    // Another administrator then saves a card at another address and measures it. This page
    // has not read its saved cards since the removal.
    theirs = { baseUrl: ELSEWHERE, updatedBy: "another", updatedAt: SAVED_ELSEWHERE };
    state.requirements = met;
    await checks.answer(0, met);

    // The answer says a card is saved, and the page holds none: it reads its saved cards, finds
    // the new card, and what it then shows is of that card.
    const card = requirementsCard("Requirements");
    await waitFor(() => expect(within(card).getAllByText(copy.state.pass)).toHaveLength(3));
    expect(screen.getByText(`Saved ${new Date(SAVED_ELSEWHERE).toLocaleString("en")} by another`)).toBeTruthy();
    expect(calls(CHECK)).toHaveLength(1);
    // The fields were refilled when the card was removed and do not name the new card's address.
    expect(screen.queryByDisplayValue(ELSEWHERE)).toBeNull();
    expect(button("Send").disabled).toBe(true);
    expect(screen.getByText(copy.sendNeedsSaved)).toBeTruthy();
  });

  it.each([
    ["saved elsewhere on a Mac that cannot be measured", { baseUrl: ELSEWHERE, updatedAt: SAVED_ELSEWHERE }, reading([TOO_OLD, chip, waits])],
    ["removed elsewhere", null, reading([macos, chip, unmeasured], { saved: false })]
  ] as const)("starts no measurement after a Save from a read of the card as it was, once it was %s", async (_case, change, now) => {
    page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    const reads = heldReads();
    fireEvent.click(button("Save"));
    await screen.findByText("Saved on this server.");
    // Two reads are out: the one the saved card's change started, and the Save's own, which it
    // will decide from.
    await waitFor(() => expect(reads.sent).toHaveLength(2));
    await savedElsewhere(change);
    // The page holds another card now, or none, and has asked about that. The answer lands.
    await waitFor(() => expect(reads.sent).toHaveLength(3));
    await reads.answer(2, now);

    // The Save's read comes in late and says the card it was asked of has no measurement. It
    // says nothing of the card as it stands, so the Save reads again and decides from that.
    await reads.answer(1, reading([macos, chip, unmeasured]));
    await reads.answer(0, reading([macos, chip, unmeasured]));
    expect(calls(CHECK)).toHaveLength(0);
    await waitFor(() => expect(reads.sent).toHaveLength(4));
    await reads.answer(3, now);
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(calls(CHECK)).toHaveLength(0);
    expect(screen.queryByText("Measuring the context window…")).toBeNull();
    expect(button("Save").getAttribute("aria-disabled")).toBeNull();
    expect(reads.sent).toHaveLength(4);
  });

  it.each([
    // A card was saved elsewhere and this page has not read its saved cards since: it reads
    // them, holds that card, and shows the requirements as that card's.
    ["a card it has not read yet, which it then holds", { ...apple, hostReach: "custom", hasKey: false, reasoningEffort: null, updatedAt: SAVED_ELSEWHERE, updatedBy: "another" }],
    // No card is listed however often the page reads: the two answers disagree, and stay so.
    ["a card the saved cards do not list", null]
  ] as const)("does not show a pass on a page that holds no saved Apple card, when the answer is of %s", async (_case, listed) => {
    const copy = appleRequirementsEnglish;
    const state = page(reading([macos, chip, unmeasured], { saved: false }), undefined, false);
    await screen.findByDisplayValue(ollama.baseUrl);
    // From now on the server says a card is saved and meets all three.
    state.requirements = met;
    if (listed) {
      const rest = vi.mocked(apiRequest).getMockImplementation();
      if (!rest) throw new Error("the page's fixture is missing");
      vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
        const held = await rest(path, opts);
        return path === "/system/ai/configs" && !opts?.method ? { configs: [listed, ...(held as { configs: unknown[] }).configs] } : held;
      });
    }
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    const card = requirementsCard("Requirements");
    if (listed) {
      await waitFor(() => expect(within(card).getAllByText(copy.state.pass)).toHaveLength(3));
      expect(screen.getByText(`Saved ${new Date(SAVED_ELSEWHERE).toLocaleString("en")} by another`)).toBeTruthy();
      expect(within(card).queryByRole("alert")).toBeNull();
      expect(button("Check requirements").disabled).toBe(false);
    } else {
      expect((await within(card).findByRole("alert")).textContent).toBe(copy.loadFailed);
      expect(within(card).queryByText(copy.state.pass)).toBeNull();
      expect(button("Send").disabled).toBe(true);
      expect(button("Check requirements").disabled).toBe(true);
      // Asked twice, with the saved cards read in between, and no more.
      expect(calls(REQUIREMENTS)).toHaveLength(2);
    }
    expect(calls(CHECK)).toHaveLength(0);
  });

  it("reads and measures nothing for a Save that was still being saved when the page was left", async () => {
    page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    let release!: () => void;
    const held = new Promise<void>((done) => { release = done; });
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === APPLE_CARD && opts?.method === "PUT") await held;
      return rest(path, opts);
    });
    // Pressed with every switch on, on a card with no measurement: this Save would read the
    // saved cards again and then measure the card.
    fireEvent.click(button("Save"));
    await waitFor(() => expect(calls(APPLE_CARD)).toHaveLength(1));
    cleanup();
    const before = vi.mocked(apiRequest).mock.calls.length;
    await act(async () => { release(); await held; await new Promise((done) => setTimeout(done, 20)); });
    expect(vi.mocked(apiRequest).mock.calls.slice(before).map(([path]) => path)).toEqual([]);
  });

  it.each([
    ["while the card was being saved", APPLE_CARD],
    ["while the Save was reading the requirements", REQUIREMENTS]
  ] as const)("goes no further with a Save once another session has replaced this one in another tab, %s", async (_case, waitsOn) => {
    document.cookie = "loon_csrf=the-session-save-was-pressed-in";
    page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    const rest = vi.mocked(apiRequest).getMockImplementation();
    if (!rest) throw new Error("the page's fixture is missing");
    let release!: () => void;
    const held = new Promise<void>((done) => { release = done; });
    vi.mocked(apiRequest).mockImplementation(async (path, opts) => {
      if (path === waitsOn && (waitsOn === REQUIREMENTS || opts?.method === "PUT")) await held;
      return rest(path, opts);
    });
    fireEvent.click(button("Save"));
    await waitFor(() => expect(calls(waitsOn).length).toBeGreaterThanOrEqual(waitsOn === REQUIREMENTS ? 3 : 1));
    // Another account signs in in another tab. This tab's page is still up and knows no better;
    // every request it sent from now on would go out under that session.
    document.cookie = "loon_csrf=another-session";
    const before = vi.mocked(apiRequest).mock.calls.length;
    await act(async () => { release(); await held; await new Promise((done) => setTimeout(done, 20)); });
    const after = vi.mocked(apiRequest).mock.calls.slice(before).map(([path, opts]) => `${opts?.method ?? "GET"} ${path}`);
    // The Save neither reads the saved cards again, nor reads the requirements again, nor
    // measures. A Save that had just landed moves the card the page shows, and the page reads
    // that card's requirements once, as it does for any card it comes to hold.
    expect(after.filter((call) => call !== `GET ${REQUIREMENTS}`)).toEqual([]);
    expect(after).toHaveLength(waitsOn === APPLE_CARD ? 1 : 0);
    expect(calls(CHECK)).toHaveLength(0);
    expect(button("Save").getAttribute("aria-disabled")).toBeNull();
    expect(screen.queryByText("Measuring the context window…")).toBeNull();
  });

  it.each([
    ["the page is left", () => cleanup()],
    ["another account takes the session over", () => {
      session.user = { id: "another", tenant: { id: "home" } };
      view.rerender(settings());
    }]
  ] as const)("sends nothing more for a Save that was waiting when %s", async (_case, leave) => {
    page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    const reads = heldReads();
    // Pressed with every switch on, on a card with no measurement: this Save would measure it.
    fireEvent.click(button("Save"));
    await screen.findByText("Saved on this server.");
    await waitFor(() => expect(reads.sent).toHaveLength(2));
    const before = vi.mocked(apiRequest).mock.calls.length;
    act(() => leave());
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    // The page that was left asks nothing: what is sent now is a new page opening, if there is one.
    const opened = vi.mocked(apiRequest).mock.calls.slice(before).map(([path]) => path);
    expect(opened.filter((path) => path === REQUIREMENTS).length).toBeLessThanOrEqual(1);

    // Every read that is out says the card has no measurement.
    for (let at = 0; at < reads.sent.length; at += 1) await reads.answer(at, reading([macos, chip, unmeasured]));
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(calls(CHECK)).toHaveLength(0);
    expect(calls(APPLE_CARD)).toHaveLength(1);
  });

  it.each([
    ["a refusal", reading([macos, chip, unmeasured]), () => { throw new ApiError(409, REFUSAL); }, REFUSAL],
    [
      "a measurement that could not finish on a card that passed before", met,
      () => ({ ...met, measurementError: "Connection refused." }), appleRequirementsEnglish.measurementError("Connection refused.")
    ]
  ] as const)("announces %s once, and not again when the card is left and shown again", async (_case, stored, checked, words) => {
    page(stored, checked);
    await screen.findByText("Apple M2: M2 or newer. Read from this Mac.");
    fireEvent.click(button("Check requirements"));
    expect((await within(requirementsCard("Requirements")).findByRole("alert")).textContent).toBe(words);

    // Another card and back, with the read on coming back still out. The block is new, and what
    // it is put on the page with did not just happen: it is not an alert, and no verdict is said.
    const reads = heldReads();
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    await screen.findByDisplayValue(apple.baseUrl);
    await waitFor(() => expect(reads.sent).toHaveLength(1));
    const card = requirementsCard("Requirements");
    const alerts: number[] = [];
    new MutationObserver(() => alerts.push(within(card).queryAllByRole("alert").length)).observe(card, { childList: true, subtree: true, attributes: true });
    expect(within(card).queryByRole("alert")).toBeNull();
    expect(within(card).queryByText(words)).toBeNull();
    expect(within(card).getByRole("status").textContent).toBe("");
    // And the line beside Save does not point at a reason the block no longer shows.
    for (const line of [appleRequirementsEnglish.nearNotMeasured, appleRequirementsEnglish.nearMet, appleRequirementsEnglish.nearUnmet]) {
      expect(screen.queryByText(line)).toBeNull();
    }

    // The read lands: the card as the server stores it, with no word of that press.
    await reads.answer(0, stored);
    expect(within(card).queryByText(words)).toBeNull();
    expect(within(card).getByRole("status").textContent).toBe("");
    expect(alerts.every((count) => count === 0)).toBe(true);
    expect(calls(CHECK)).toHaveLength(1);
  });

  it.each([
    ["a refusal", reading([macos, chip, unmeasured]), () => Promise.reject(new ApiError(409, REFUSAL)), REFUSAL],
    [
      "a measurement that could not finish", met,
      () => Promise.resolve({ ...met, measurementError: "Connection refused." }), appleRequirementsEnglish.measurementError("Connection refused.")
    ]
  ] as const)("says %s that came while another card was shown, once, when the Apple card is shown again", async (_case, stored, answer, words) => {
    const copy = appleRequirementsEnglish;
    let finish!: () => void;
    const gate = new Promise<void>((done) => { finish = done; });
    page(stored, async () => { await gate; return answer(); });
    await screen.findByText("Apple M2: M2 or newer. Read from this Mac.");
    fireEvent.click(button("Check requirements"));
    // Another card is chosen while the window is measured, and the answer comes while it is shown.
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI-compatible/i }));
    await screen.findByDisplayValue(ollama.baseUrl);
    await act(async () => { finish(); await gate; await new Promise((done) => setTimeout(done, 20)); });
    expect(screen.queryByText(words)).toBeNull();

    // Back on the Apple card: nobody has been told, so it is said now, with the line beside
    // Save that points at it, and no read is made over it.
    const reads = heldReads();
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    await screen.findByDisplayValue(apple.baseUrl);
    const card = requirementsCard("Requirements");
    expect(within(card).getByRole("alert").textContent).toBe(words);
    expect(besideSave("Save", copy.nearNotMeasured, copy.heading)).toBeTruthy();
    await act(async () => { await new Promise((done) => setTimeout(done, 20)); });
    expect(reads.sent).toHaveLength(0);
    expect(within(card).getByRole("alert").textContent).toBe(words);
    expect(button("Check requirements").disabled).toBe(false);

    // Left and shown again: it has been said. The card is read, and nothing of it is shown.
    await awayAndBack();
    await waitFor(() => expect(reads.sent).toHaveLength(1));
    expect(within(requirementsCard("Requirements")).queryByRole("alert")).toBeNull();
    expect(screen.queryByText(words)).toBeNull();
    expect(screen.queryByText(copy.nearNotMeasured)).toBeNull();
    expect(calls(CHECK)).toHaveLength(1);
  });

  it("shows the server's sentence when the check is refused, and nothing reads as met", async () => {
    const refusal = "AI inference consent is off. Turn it on in Settings › Data Sharing.";
    page(reading([macos, chip, unmeasured]), () => { throw new ApiError(409, refusal); });
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Check requirements"));
    expect(await screen.findByText(refusal)).toBeTruthy();
    expect(screen.queryByText("Met")).toBeNull();
    expect(button("Send").disabled).toBe(true);
  });

  it("measures after a Save only when the saved card has no measurement", async () => {
    const current = page(reading([macos, chip, unmeasured]));
    await screen.findByText(/has not been measured/);
    fireEvent.click(button("Save"));
    expect(await screen.findByText(/^Context window: at least 8,192 tokens\. Measured /)).toBeTruthy();
    expect(calls(CHECK)).toHaveLength(1);
    expect(current.requirements).toBe(met);

    // A second Save finds the measurement in place and sends fm serve nothing.
    fireEvent.click(button("Save"));
    await waitFor(() => expect(calls("/system/ai/configs/apple_fm")).toHaveLength(2));
    await waitFor(() => expect(screen.getByText("Saved on this server.")).toBeTruthy());
    await waitFor(() => expect(calls(REQUIREMENTS).length).toBeGreaterThanOrEqual(3));
    expect(calls(CHECK)).toHaveLength(1);
  });

  it("measures nothing after a Save while the version or the chip is not met", async () => {
    page(reading([check("macos", "fail", "macos_too_old", { value: "26.4", source: "statement" }), chip, waits]));
    await screen.findByText(/^Not measured, because another requirement above is not met\./);
    fireEvent.click(button("Save"));
    await waitFor(() => expect(screen.getByText("Saved on this server.")).toBeTruthy());
    await waitFor(() => expect(calls(REQUIREMENTS).length).toBeGreaterThanOrEqual(2));
    expect(calls(CHECK)).toHaveLength(0);
    expect(button("Send").disabled).toBe(true);
  });

  it("reads the checks for an unsaved card and offers no measurement until it is saved", async () => {
    page(reading([macos, chip, unmeasured], { saved: false }), undefined, false);
    // The page opens on the saved card; the Apple card is chosen by hand.
    await screen.findByDisplayValue(ollama.baseUrl);
    expect(calls(REQUIREMENTS)).toHaveLength(0);
    fireEvent.click(screen.getByRole("radio", { name: /Apple Foundation Models/ }));
    expect(await screen.findByText("macOS 27.2: 27.2 or later. Read from this Mac.")).toBeTruthy();
    expect(button("Check requirements").disabled).toBe(true);
    expect(screen.getByText(/needs the flag, the consent, system:write and a saved card/)).toBeTruthy();
    expect(button("Send").disabled).toBe(true);
  });

  it("reads the block in German when the app is in German", async () => {
    localStorage.setItem("locale", "de");
    page(reading([check("macos", "fail", "macos_too_old", { value: "27.1" }), chip, waits]));
    expect(await screen.findByText(/^macOS 27\.1 ist älter als 27\.2\./)).toBeTruthy();
    expect(screen.getByText(/^Nicht gemessen, weil eine andere Voraussetzung oben nicht erfüllt ist\./)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Voraussetzungen" })).toBeTruthy();
    expect(screen.getByText("Senden an diese Karte setzt voraus, dass alle drei Voraussetzungen oben erfüllt sind.")).toBeTruthy();
    expect(button("Senden").disabled).toBe(true);
  });
});

describe("Explain on an Apple card whose requirements are not met", () => {
  it.each([
    ["en", /^Apple's on-device model is not available: one of its three requirements is not met or has not been checked\. An administrator can see which one on the Apple Foundation Models card in Settings → AI, or choose another provider for Explain there\./, "Settings", "Current observation"],
    ["de", /^Apples On-Device-Modell ist nicht verfügbar: Eine seiner drei Voraussetzungen ist nicht erfüllt oder wurde noch nicht geprüft\. Welche, zeigt die Karte Apple Foundation Models unter Einstellungen → KI\. Dort lässt sich für Erklärungen auch ein anderer Anbieter wählen\./, "Einstellungen", "Current observation"]
  ])("says so in its own words and links an administrator to Settings › AI: %s", async (locale, sentence, link, fact) => {
    localStorage.setItem("locale", locale);
    // The verified facts still show: the reason is why there is no summary, not why there is no answer.
    const answer = {
      facts: [{ kind: "scalar", label: "Verified row", value: fact, reference: null }], summary: null, inference: null,
      provider: null, model: null, omittedSources: [], omittedFacts: null, reason: "apple_unavailable"
    };
    vi.mocked(apiRequest).mockImplementation(async (path) => (path === "/explain/status" ? { available: false } : answer));
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    render(
      <MemoryRouter initialEntries={["/devices"]}>
        <LocaleProvider><ExplainPanelProvider><ExplainButton target={{ kind: "change", subject: { changeId: 47 } }} /></ExplainPanelProvider></LocaleProvider>
      </MemoryRouter>
    );
    fireEvent.click(screen.getByRole("button", { name: /What is this|Was ist das/ }));
    expect(await screen.findByText(sentence)).toBeTruthy();
    expect(screen.getByText(fact)).toBeTruthy();
    expect(screen.getByRole("link", { name: link }).getAttribute("href")).toBe("/settings/ai");
    expect(screen.queryByText(/could not answer in time|nicht rechtzeitig antworten/)).toBeNull();
  });
});
