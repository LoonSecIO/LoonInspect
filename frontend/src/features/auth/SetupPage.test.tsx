/** First-run setup's claim token. A browser, the container's included, is asked for the token the logs print, exactly
 *  as before; the macOS app's window, whose shell defines this session's token before the page runs, is asked
 *  for nothing it already holds (docs/macos-app.md). Node lane: server rendering, the token a stubbed global.
 *  Then the update check's sentence beside the sharing choice (#819), and the sharing choice's own words, in English
 *  and German. */

import { afterEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { SetupPage } from "@/features/auth/SetupPage";
import { de } from "@/i18n/de";
import { en } from "@/i18n/en";

const locale = vi.hoisted(() => ({ code: "en" as "en" | "de" }));
vi.mock("@/i18n/LocaleContext", async () => {
  const dictionaries = { en: (await import("@/i18n/en")).en, de: (await import("@/i18n/de")).de };
  return { useLocale: () => ({ t: dictionaries[locale.code], locale: locale.code }) };
});
afterEach(() => {
  vi.unstubAllGlobals();
  locale.code = "en";
});

const page = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <SetupPage />
    </MemoryRouter>
  );
const CLAIM_BLOCK = '<div class="space-y-2"><label for="claimToken"';
const NEXT_BLOCK = '<div class="space-y-2"><label for="displayName"';

describe("first-run setup's claim token", () => {
  it("is asked for, with the docker compose logs help, wherever no host hands one over", () => {
    const html = page();
    expect(html).toContain(CLAIM_BLOCK);
    expect(html).toMatch(/<input [^>]*id="claimToken" required="" autofocus=""/);
    expect(html).toContain(`<p class="text-xs text-muted-foreground">${en.auth.claimTokenHelp}</p>`);
    expect(html).toContain("docker compose logs app | grep &quot;claim token&quot;</pre>");
  });

  it("is not asked for in the app's window, which holds it; the rest of the page is the browser's, byte for byte", () => {
    const browser = page();
    vi.stubGlobal("looninspectSetupClaimToken", "a-claim-token");
    const app = page();
    for (const gone of ["claimToken", en.auth.claimTokenHelp, "docker compose", "a-claim-token"]) expect(app).not.toContain(gone);
    // The first field drawn takes the focus the claim field had; that attribute is the only other difference.
    const focused = 'id="displayName" required="" autofocus=""';
    expect(app).toContain(focused);
    expect(browser).not.toContain(focused);
    const [start, end] = [browser.indexOf(CLAIM_BLOCK), browser.indexOf(NEXT_BLOCK)];
    expect(start).toBeGreaterThan(0);
    expect(app.replace(focused, 'id="displayName" required=""')).toBe(browser.slice(0, start) + browser.slice(end));
  });

  it("takes only a non-empty string from the host", () => {
    for (const odd of ["", 42, null, { token: "x" }]) {
      vi.stubGlobal("looninspectSetupClaimToken", odd);
      expect(page()).toContain(CLAIM_BLOCK);
    }
  });
});

// As the markup prints text: React escapes these five.
const escaped = (text: string) =>
  text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;");

describe("first-run setup says what the update check sends (#819)", () => {
  it("in one sentence right after the sharing choice's label, in English and German, with no checkbox of its own", () => {
    for (const [code, t] of [["en", en], ["de", de]] as const) {
      locale.code = code;
      const html = page();
      const said = `<p class="px-1 text-xs text-muted-foreground">${escaped(t.updateCheckNotice.setup)}</p>`;
      expect(html).toContain(`${escaped(t.auth.sharingChoiceDetail)}</span></span></label>${said}`);
      expect(html.match(/type="checkbox"/g)).toHaveLength(1);
    }
    expect(de.updateCheckNotice.setup).not.toBe(en.updateCheckNotice.setup);
  });
});

// Negated, the word is the Settings page's own ("pseudonymous, not anonymous"), so it is taken out before looking.
const unsaid = (text: string) => text.replace(/\bnot anonymous\b|\bnicht anonym\b/gi, "");
// Where the cost of "pseudonymous" starts in the line under the label, by locale.
const COST = { en: "an app name someone can guess", de: "ein App-Name, den jemand erraten kann" } as const;

describe("first-run setup's sharing choice says what Settings › Data Sharing says", () => {
  it("calls the exchange pseudonymous, never anonymous or free of identifying data, inside the pre-ticked box's label", () => {
    for (const [code, t] of [["en", en], ["de", de]] as const) {
      const asked = `${t.auth.sharingChoice} ${t.auth.sharingChoiceDetail}`;
      expect(asked).toMatch(/pseudonym/i);
      expect(unsaid(asked)).not.toMatch(/anonym/i);
      expect(asked).not.toMatch(/identifying|identifizierend/i);
      locale.code = code;
      const html = page();
      // Both sentences sit in the one label, so the line under it is read as part of what the box consents to.
      expect(html).toContain(`${escaped(t.auth.sharingChoice)}<span class="mt-1 block">${escaped(t.auth.sharingChoiceDetail)}</span></span></label>`);
      expect(html).toMatch(/<input type="checkbox" class="mt-0\.5" checked=""/);
    }
  });

  it("names the same cost the Settings page names: guessable app names match back, and exact counts give the fleet's size", () => {
    for (const [code, t] of [["en", en], ["de", de]] as const) {
      const detail = t.auth.sharingChoiceDetail;
      expect(detail.indexOf(COST[code])).toBeGreaterThan(0);
      expect(t.system.sharing.disclosurePseudonym).toContain(detail.slice(detail.indexOf(COST[code])));
    }
    expect(de.auth.sharingChoiceDetail).not.toBe(en.auth.sharingChoiceDetail);
  });
});
