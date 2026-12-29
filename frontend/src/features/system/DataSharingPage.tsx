import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { create } from "zustand";
import { Download, RefreshCw, Send } from "lucide-react";
import { HeadingsDown } from "@/components/Heading";
import { Button } from "@/components/ui/button";
import { PERMISSIONS } from "@/features/auth/types";
import { useHasPermission } from "@/features/auth/store";
import {
  getDataSharing,
  getExclusionCandidates,
  getExclusionRankingStatus,
  rankExclusionCandidates,
  type ExclusionRanking,
  type ExclusionRankingStatus,
  type RankingProvider,
  previewExchange,
  resetSubmissionUuid,
  sendExchangeNow,
  updateDataSharing,
  type DataSharingSettings,
  type ExclusionCandidates,
  type ShareLogEntry,
  type SharingTier
} from "@/features/system/api";
import { PromotedApps } from "@/features/system/PromotedApps";
import { endpointHost, sendNowAvailability } from "@/features/system/sendNow";
import { ApiError } from "@/config/api";
import { env } from "@/config/env";
import { handFocus } from "@/lib/handFocus";
import { useHashSection } from "@/hooks/useHashSection";
import { useLocale } from "@/i18n/LocaleContext";
import { INTELLIGENCE_ACCESS_SECTION, IntelligenceAccessPage } from "@/features/system/IntelligenceAccessPage";
import { INTELLIGENCE_ACCESS, sharingPointer, useIntelligenceStore } from "@/features/system/intelligenceStore";
import { receiptShown } from "@/features/system/receiptState";

/** The one section of this page an address can name. */
const SECTIONS = [INTELLIGENCE_ACCESS_SECTION] as const;

const TIERS: SharingTier[] = ["reveal", "keys", "off"];

/** The exclusions a box's text stands for, as the server stores a list: trimmed, no empty lines. */
const globsIn = (text: string): string[] => text.split("\n").map((glob) => glob.trim()).filter(Boolean);
const sameGlobs = (one: string[], other: string[]): boolean =>
  one.length === other.length && one.every((glob, at) => glob === other[at]);

/** The app said no before it did anything: a 4xx. No answer, one that could not be read, or a 5xx (the app's
 *  own, or a proxy's that stopped waiting) leaves open what became of the request. */
const refused = (caught: unknown): boolean =>
  caught instanceof ApiError && caught.status >= 400 && caught.status < 500;

/** A change of tier, of the exclusions, or of both. */
type SharingChange = { tier?: SharingTier; excludeGlobs?: string[] };

/**
 * The changes this tab sent whose answer the page does not have (#1396). A save that failed here can still
 * be at work at the instance and land after a later read, over what that read showed. No read can say that
 * it will not, so the page counts on what it has read only where none of these would alter it.
 *
 * Kept outside the page, so that opening another page and coming back does not forget them. A reload does:
 * the sentence that sends a person to one says to wait first.
 */
// Exported for the tests, which empty it between them.
// eslint-disable-next-line react-refresh/only-export-components
export const useUnansweredChanges = create<{
  changes: SharingChange[];
  /** The latest visit to this page: each time it is opened is one. */
  visit: object | null;
}>(() => ({ changes: [], visit: null }));

const altersTier = (changes: SharingChange[], tier: SharingTier): boolean =>
  changes.some((change) => change.tier !== undefined && change.tier !== tier);
const altersGlobs = (changes: SharingChange[], globs: string[]): boolean =>
  changes.some((change) => change.excludeGlobs !== undefined && !sameGlobs(change.excludeGlobs, globs));

/** Save a change, and hold it as unanswered until its answer is in. */
async function save(change: SharingChange, visit: object): Promise<DataSharingSettings> {
  const { getState, setState } = useUnansweredChanges;
  const settled = () => setState(({ changes }) => ({ changes: changes.filter((each) => each !== change) }));
  setState(({ changes }) => ({ changes: [...changes, change] }));
  try {
    const answer = await updateDataSharing(change);
    // Where the page was left and opened again in the meantime, that visit read the status for itself,
    // maybe before this change landed, and this answer does not reach it. For it the change stays open.
    if (getState().visit === visit) settled();
    return answer;
  } catch (caught) {
    if (refused(caught)) settled();
    throw caught;
  }
}

export function DataSharingPage() {
  const { t, locale } = useLocale();
  const canWrite = useHasPermission(PERMISSIONS.SYSTEM_WRITE);
  const pointer = useIntelligenceStore((state) => sharingPointer(state.enabled, state.receipts));
  // Intelligence Access is this page's last section (#1396). Three things draw it:
  // - it has something for this reader: the paid preview, contribution receipts, or a case to withdraw.
  //   That is the verdict its own Settings entry was listed by (`intelligenceStore`);
  // - the address names it. Its own address always opened its page, listed or not, and that is where an
  //   administrator still reads a case that expired or closed long ago;
  // - the sharing status holds a receipt or a withdrawal that still waits (`receiptShown`), with the
  //   receipt switches off. That withdrawal holds uploads, and the sentence that says so sends the
  //   operator to this section's Community contribution, so the section has to be there to be found.
  // It is drawn whatever became of this page's own read of the sharing status, as its page was: a
  // sharing read that fails does not take paid access, the receipt or the case list with it.
  const intelligenceListed = useIntelligenceStore((state) => state.answering.has(INTELLIGENCE_ACCESS));
  const intelligenceNamed = useLocation().hash === `#${INTELLIGENCE_ACCESS_SECTION}`;

  const [settings, setSettingsAsRead] = useState<DataSharingSettings | null>(null);
  // When the status the page holds was read. It is for the Intelligence Access section under the sharing
  // controls (#1396), whose receipt panel judges a deadline against it.
  const [settingsReadAt, setSettingsReadAt] = useState(0);
  /** Every status the page takes, from its read or from an answer to a change, with the moment it came. */
  function setSettings(read: DataSharingSettings) {
    setSettingsAsRead(read);
    setSettingsReadAt(Date.now());
  }
  // The page could not read what the instance holds after a change whose answer it could not take.
  // Until a status is read the page says so, marks no tier as the one in force, and sends nothing.
  const [unconfirmed, setUnconfirmed] = useState(false);
  // A request whose answer carries the sharing status is out, or the read that follows one is.
  const [statusBusy, setStatusBusy] = useState(false);
  // The requests now out whose answer carries the sharing status, and whether what they answer can be
  // taken as the status: not when two were out together, and not when one failed.
  const statusRequests = useRef({ out: 0, untrusted: false });
  const unanswered = useUnansweredChanges((state) => state.changes);
  const visit = useRef({});
  useEffect(() => useUnansweredChanges.setState({ visit: visit.current }), []);

  const [globsDraft, setGlobsDraft] = useState("");
  // What the exclusions box holds, for the answers that come back while a person is typing in it, and
  // whether it holds an edit of theirs that no status has confirmed. Any change they make is one, also a
  // change back to the list the page shows as saved: a save of the list before it can still be out.
  const box = useRef({ text: "", edited: false });
  function fillBox(text: string, edited: boolean) {
    box.current = { text, edited };
    setGlobsDraft(text);
  }
  const [preview, setPreview] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  // Send now (#408): the row the last send wrote, which replaces the preview in the box,
  // and the server's refusal when a click meets one the page could not foresee.
  const [sent, setSent] = useState<ShareLogEntry | null>(null);
  // How many exchanges this page has sent, or may have: the ones that left and the ones whose answer
  // never came, not the ones refused or failed. For the paid panel in the section below (#1396), since
  // an exchange that was sent can select another corpus.
  const [sends, setSends] = useState(0);
  const [sending, setSending] = useState(false);
  // Why the last Send now gave no row: the server's own sentence, or which of the page's two sentences
  // stands for it. Kept as that fact and worded when drawn, so it reads in the language the page is in.
  const [sendRefusal, setSendRefusal] = useState<{ said: string } | { outcome: "notStarted" | "unknown" } | null>(null);
  // Which of the page's own reads or saves last failed. Kept as that fact and worded when drawn, so it
  // reads in the language the page is in. It says nothing about the status: that is `unconfirmed`.
  const [error, setError] = useState<"load" | "save" | null>(null);
  // What the fleet carries that no public source here knows, and what each pattern
  // matches (#483). Three states, never one: counting, counted, and could-not-count.
  const [candidates, setCandidates] = useState<ExclusionCandidates | null>(null);
  const [candidatesError, setCandidatesError] = useState<string | null>(null);
  const [rankingStatus, setRankingStatus] = useState<ExclusionRankingStatus | null>(null);
  const [rankingStatusError, setRankingStatusError] = useState<string | null>(null);
  const [rankingProvider, setRankingProvider] = useState<RankingProvider | "">("");
  const [ranking, setRanking] = useState<ExclusionRanking | null>(null);
  const [rankingBusy, setRankingBusy] = useState(false);
  const [rankingError, setRankingError] = useState<string | null>(null);
  const candidateRevision = useRef(0);
  // The list the counts are for, on screen or on their way; null once they may be for another one.
  const countsOf = useRef<string[] | null>(null);
  // The person is in the exclusions box, which saves as they leave it: no button to save it is drawn then,
  // or Tab would land on one that goes as the save starts.
  const [inBox, setInBox] = useState(false);
  // Where the keyboard goes from a button that takes itself away when pressed.
  const boxField = useRef<HTMLTextAreaElement>(null);
  const tierHeading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    getExclusionRankingStatus()
      .then((status) => { setRankingStatus(status); setRankingStatusError(null); })
      .catch(() => { setRankingStatus(null); setRankingStatusError(t.system.sharing.rankingStatusFailed); });
  }, [t.system.sharing.rankingStatusFailed]);

  function invalidateRanking() {
    candidateRevision.current += 1;
    countsOf.current = null;
    setRanking(null);
    setRankingError(null);
  }

  async function handleRanking() {
    const provider = rankingProvider || rankingStatus?.providers[0]?.provider;
    if (!provider) return;
    const revision = ++candidateRevision.current;
    setRankingBusy(true);
    setRankingError(null);
    try {
      const result = await rankExclusionCandidates(provider, draftGlobs());
      if (candidateRevision.current !== revision) return;
      setCandidates(result.candidates);
      setCandidatesError(null);
      setRanking(result);
    } catch (caught) {
      if (candidateRevision.current !== revision) return;
      // A count that was still on its way was dropped for this.
      countsOf.current = null;
      setRankingError(caught instanceof ApiError && caught.detail ? caught.detail : t.system.sharing.rankingFailed);
    } finally {
      setRankingBusy(false);
    }
  }

  /** #150's rule, on this panel: a read that failed must not render as a build without a
   *  panel, nor as a first load still in flight. It says so instead — and says it under
   *  the textarea, because the panel is an aid to the box, never a reason to block it. */
  function refreshCandidates(globs: string[]) {
    invalidateRanking();
    countsOf.current = globs;
    const revision = candidateRevision.current;
    setCandidatesError(null);
    getExclusionCandidates(globs)
      .then((result) => { if (candidateRevision.current === revision) setCandidates(result); })
      .catch(() => {
        if (candidateRevision.current !== revision) return;
        // The stale counts go with it. A count of the box as it was two edits ago is a
        // wrong answer where "could not be loaded" is a true one.
        setCandidates(null);
        setCandidatesError(t.system.sharing.candidatesFailed);
      });
  }

  /** A status the server is known to hold: its own answer to one request that was out alone, or a read.
   *  A box nobody has edited follows it. One that holds an edit keeps it until a status holds the same
   *  list, and the page says under it that the list is not the one in force. Where the two agree, the
   *  counts are for that list, whichever was asked for last. */
  function confirmed(status: DataSharingSettings) {
    setSettings(status);
    setUnconfirmed(false);
    const held = status.excludeGlobs;
    const agrees = sameGlobs(globsIn(box.current.text), held);
    if (box.current.edited && !agrees) return;
    // A save with no answer could still put another list over this one. Then the box keeps what it holds
    // now as it keeps an edit, rather than follow that list without a word.
    fillBox(agrees ? box.current.text : held.join("\n"), altersGlobs(useUnansweredChanges.getState().changes, held));
    if (countsOf.current === null || !sameGlobs(countsOf.current, held)) refreshCandidates(held);
  }

  /**
   * Run a request whose answer carries the sharing status, and show that status.
   *
   * One at a time, and answered, the answer is the status. Otherwise it is not taken:
   * - Two that were out together. Leaving the exclusions box for a tier is two saves at once, and their
   *   answers can come back in either order, so the last to arrive is not always the last the server
   *   handled: an exclusion save answered late would put a held receipt back over a withdrawal that
   *   waits, or an older list of exclusions over a newer one.
   * - One that failed. A request whose answer was lost may have been carried out all the same.
   * Once the last of them is back the page reads the status and shows what the server holds. Until
   * then the page keeps the status it had and sends nothing.
   */
  async function taking<T>(request: () => Promise<T>, statusOf: (answer: T) => DataSharingSettings): Promise<T> {
    const requests = statusRequests.current;
    if (requests.out > 0) requests.untrusted = true;
    requests.out += 1;
    setStatusBusy(true);
    let answered = false;
    try {
      const answer = await request();
      answered = true;
      if (!requests.untrusted) confirmed(statusOf(answer));
      return answer;
    } finally {
      if (!answered) requests.untrusted = true;
      requests.out -= 1;
      // Not waited for: what this request came to, a failure included, is said at once.
      void settleStatus();
    }
  }

  /** With nothing out, read the status if the last answers could not be taken. The read is a request
   *  like the others: a change that goes out while it is out makes its answer one that cannot be taken
   *  either, and the last of them to come back reads again. A read that fails leaves the status
   *  unconfirmed, which the page says until one succeeds. */
  async function settleStatus() {
    const requests = statusRequests.current;
    while (requests.untrusted && requests.out === 0) {
      requests.untrusted = false;
      requests.out += 1;
      const read = await getDataSharing().catch(() => null);
      requests.out -= 1;
      if (requests.untrusted) continue;
      if (read) confirmed(read);
      else setUnconfirmed(true);
    }
    if (requests.out === 0) setStatusBusy(false);
  }

  /** The person asks for the status to be read again, after a read that failed. */
  function readStatusAgain() {
    statusRequests.current.untrusted = true;
    setStatusBusy(true);
    void settleStatus();
  }

  useEffect(() => {
    getDataSharing()
      .then((loaded) => confirmed(loaded))
      .catch(() => setError("load"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function draftGlobs(): string[] {
    return globsIn(globsDraft);
  }

  /** Accepting a suggestion is the same audited PUT a hand-typed glob takes — no second
   *  write path, and the audit record cannot tell the two apart. */
  async function addGlob(glob: string) {
    const next = draftGlobs().includes(glob) ? draftGlobs() : [...draftGlobs(), glob];
    fillBox(next.join("\n"), true);
    // Counted now, not once the save is back: the answers to two suggestions can come back in either
    // order, and the counts are for the list accepted last.
    refreshCandidates(next);
    await apply({ excludeGlobs: next });
  }

  async function apply(change: SharingChange) {
    try {
      setError(null);
      await taking(() => save(change, visit.current), (answer) => answer);
    } catch {
      setError("save");
    }
  }

  async function handleResetUuid() {
    try {
      setError(null);
      await taking(resetSubmissionUuid, (answer) => answer);
    } catch {
      setError("save");
    }
  }

  async function handleDownloadLog() {
    try {
      setError(null);
      // Raw fetch rather than apiRequest: the endpoint streams NDJSON, not JSON.
      const response = await fetch(`${env.apiBaseUrl}/system/share-log`, { credentials: "include" });
      if (!response.ok) throw new Error(String(response.status));
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "share-log.ndjson";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch {
      setError("load");
    }
  }

  async function handlePreview() {
    setPreviewLoading(true);
    try {
      setError(null);
      setPreview(JSON.stringify(await previewExchange(), null, 2));
      setSent(null);
      setSendRefusal(null);
    } catch {
      setError("load");
    } finally {
      setPreviewLoading(false);
    }
  }

  async function handleSend() {
    if (!settings) return;
    setSending(true);
    setSendRefusal(null);
    try {
      setError(null);
      const result = await taking(() => sendExchangeNow(settings.tier, draftGlobs()), (answer) => answer.settings);
      setSent(result.exchange);
      if (result.exchange.outcome === "sent") setSends((count) => count + 1);
      setPreview(null);
    } catch (caught) {
      // A refusal comes before anything was attempted, and a 409's detail is the sentence. Anything
      // else leaves it unknown whether the exchange ran: the app records an exchange before it
      // answers, so no answer, one cut off, or a 5xx can follow one that was sent.
      const notStarted = refused(caught);
      if (!notStarted) setSends((count) => count + 1);
      setSendRefusal(
        caught instanceof ApiError && caught.status === 409 && caught.detail
          ? { said: caught.detail }
          : { outcome: notStarted ? "notStarted" : "unknown" }
      );
    } finally {
      setSending(false);
    }
  }

  // The box holds exactly the exclusions of the status the page holds.
  const exclusionsSaved = settings !== null && sameGlobs(globsIn(globsDraft), settings.excludeGlobs);

  const intelligenceDrawn = intelligenceNamed || intelligenceListed || receiptShown(settings?.participation);
  // The section sits under everything the settings draw, so it is looked for again once they have.
  useHashSection(SECTIONS, `${intelligenceDrawn}:${settings !== null}`);
  // Keyed, so it is one section across both of this page's layouts: the one before the sharing status
  // has come and the one after. What a person typed into it, a confirmation they opened and an
  // operation still out all stay when the cards above it arrive.
  const intelligence = intelligenceDrawn && (
    <HeadingsDown key="intelligence-access">
      <IntelligenceAccessPage page={{ sharing: settings, readAt: settingsReadAt, sends }} />
    </HeadingsDown>
  );

  if (!settings) {
    // The sharing status has not come, or will not. The page's heading and that one line stand for
    // everything it would have drawn, and the section that needs none of it is under them.
    return (
      <div className="max-w-3xl space-y-8">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t.nav.dataSharing}</h1>
          <p role={error ? "alert" : "status"} className="mt-1 text-sm text-muted-foreground">{error ? t.system.sharing.loadFailed : t.auth.loading}</p>
        </div>
        {intelligence}
      </div>
    );
  }

  // One reason locks these controls, and it is the permission: changing what this
  // instance shares is a consent decision reserved to administrators
  // (`permissions.py`, SYSTEM_WRITE). The environment override used to lock them too,
  // which contradicted the backend, whose PUT is written to persist a choice made
  // while overridden so it survives the override being lifted (#302). Now the
  // override is explained above and the choice is recorded beneath it.
  const locked = !canWrite;
  const sendAvailability = sendNowAvailability(settings, canWrite);
  // Why a Send now that is shown waits, if it does. An exchange is built from what the server holds, not
  // from what this page shows, so the button is off while a change of tier, exclusions or identity is
  // still out, while the status is unconfirmed, while the box holds exclusions the server does not, and
  // while a change with no answer could still land over what the page has confirmed: any of those could
  // send what the person meant to hold back. An unconfirmed status comes first, and then nothing the old
  // status said is given as a reason: not that sharing is off, and not that the box is unsaved.
  const sendWaits = sendAvailability === "hidden" ? null
    : unconfirmed ? "status"
    : sendAvailability !== "ready" ? null
    : statusBusy ? "status"
    : !exclusionsSaved ? "exclusions"
    : altersTier(unanswered, settings.tier) || altersGlobs(unanswered, settings.excludeGlobs) ? "unanswered" : null;

  function outcomeLabel(outcome: string | null): string {
    switch (outcome) {
      case "sent":
        return t.system.sharing.outcomeSent;
      case "failed":
        return t.system.sharing.outcomeFailed;
      default:
        return outcome ?? "?";
    }
  }
  const tierLabels: Record<SharingTier, { label: string; description: string }> = {
    reveal: { label: t.system.sharing.tierReveal, description: t.system.sharing.tierRevealHelp },
    keys: { label: t.system.sharing.tierKeys, description: t.system.sharing.tierKeysHelp },
    off: { label: t.system.sharing.tierOff, description: t.system.sharing.tierOffHelp }
  };

  return (
    <div className="max-w-3xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t.nav.dataSharing}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{t.system.sharing.pageDescription}</p>
      </div>

      {/* Paid access and the contribution receipt have their own section, last on this page (#622, #706,
          #1396): the controls between here and there describe uploads only. */}
      {pointer && intelligenceListed && (
        <p className="text-sm">
          {t.intelligence.pointer[pointer]}{" "}
          <Link to={`#${INTELLIGENCE_ACCESS_SECTION}`} className="underline underline-offset-4">
            {t.nav.intelligenceAccess}
          </Link>
        </p>
      )}

      {settings.envDisabled && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
          {t.system.sharing.envLocked}
        </p>
      )}

      {!canWrite && (
        <p className="rounded-md border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
          {t.system.sharing.readOnlyRole}
        </p>
      )}

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error === "save" ? t.system.sharing.saveFailed : t.system.sharing.loadFailed}
        </p>
      )}

      {unconfirmed && (
        <div className="space-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
          <p role="alert">{t.system.sharing.statusUnconfirmed}</p>
          <Button type="button" variant="outline" size="sm" disabled={statusBusy}
            onClick={(event) => { handFocus(event.currentTarget, tierHeading.current); readStatusAgain(); }}>
            {t.system.sharing.statusReadAgain}
          </Button>
        </div>
      )}

      <section className="space-y-3 rounded-lg border bg-card p-6">
        <h2 ref={tierHeading} tabIndex={-1} className="font-semibold outline-none">{t.system.sharing.tierHeading}</h2>
        {settings.envDisabled && (
          <p className="text-xs text-muted-foreground">{t.system.sharing.tierRecordedWhileOverridden}</p>
        )}
        {TIERS.map((tier) => (
          <label
            key={tier}
            className={`flex cursor-pointer items-start gap-3 rounded-md border p-3 ${
              !unconfirmed && settings.tier === tier ? "border-primary bg-primary/5" : "border-input"
            } ${locked ? "cursor-not-allowed opacity-60" : ""}`}
          >
            <input
              type="radio"
              name="sharing-tier"
              className="mt-1"
              checked={!unconfirmed && settings.tier === tier}
              disabled={locked}
              onChange={() => void apply({ tier })}
            />
            <span>
              <span className="block text-sm font-medium">{tierLabels[tier].label}</span>
              <span className="block text-xs text-muted-foreground">
                {tierLabels[tier].description}
              </span>
            </span>
          </label>
        ))}
      </section>

      <section className="space-y-3 rounded-lg border bg-card p-6">
        <h2 className="font-semibold">{t.system.sharing.disclosureHeading}</h2>
        <p className="text-sm text-muted-foreground">{t.system.sharing.disclosureShared}</p>
        <p className="text-sm text-muted-foreground">{t.system.sharing.disclosureNever}</p>
        <p className="text-sm text-muted-foreground">{t.system.sharing.disclosureReveals}</p>
        <p className="text-sm text-muted-foreground">{t.system.sharing.disclosurePseudonym}</p>
      </section>

      <section className="space-y-3 rounded-lg border bg-card p-6">
        <h2 className="font-semibold">{t.system.sharing.previewHeading}</h2>
        <p className="text-sm text-muted-foreground">{t.system.sharing.previewHelp}</p>
        {sendAvailability !== "hidden" && (
          <p className="text-sm text-muted-foreground">{t.system.sharing.sendHelp}</p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={handlePreview} disabled={previewLoading || sending}>
            {previewLoading ? t.auth.loading : t.system.sharing.previewButton}
          </Button>
          {sendAvailability !== "hidden" && (
            <Button
              type="button"
              variant="outline"
              onClick={handleSend}
              disabled={sendAvailability !== "ready" || sending || previewLoading || sendWaits !== null}
            >
              <Send aria-hidden="true" className="mr-1.5 h-4 w-4" />
              {sending ? t.system.sharing.sending : t.system.sharing.sendButton}
            </Button>
          )}
        </div>
        {sendAvailability === "blockedEnv" && !unconfirmed && (
          <p className="text-xs text-muted-foreground">{t.system.sharing.sendBlockedEnv}</p>
        )}
        {sendAvailability === "blockedOff" && !unconfirmed && (
          <p className="text-xs text-muted-foreground">{t.system.sharing.sendBlockedOff}</p>
        )}
        {sendWaits === "exclusions" && <p className="text-xs text-muted-foreground">{t.system.sharing.sendWaitsExclusions}</p>}
        {sendWaits === "unanswered" && !sending && <p className="text-xs text-muted-foreground">{t.system.sharing.sendWaitsUnanswered}</p>}
        {sendWaits === "status" && !sending && <p className="text-xs text-muted-foreground">{t.system.sharing.sendWaitsStatus}</p>}
        {sending && <p className="text-xs text-muted-foreground">{t.system.sharing.sendingHelp}</p>}
        {sendRefusal && (
          <p role="alert" className="text-sm text-destructive">
            {"said" in sendRefusal
              ? sendRefusal.said
              : sendRefusal.outcome === "unknown"
                ? t.system.sharing.sendOutcomeUnknown
                : t.system.sharing.sendRequestFailed}
          </p>
        )}
        {sent !== null ? (
          // The past, where the future was: the row the send wrote, never the corpus link
          // the answer may have carried — that is a capability and is never shown.
          <div className="space-y-2">
            <p className="text-sm">
              {/* A row with no payload is an attempt that stopped before it built one: a withdrawal that
                  still waits holds the upload back. Nothing was offered to the collector. */}
              {sent.payload === null
                ? t.system.sharing.resultHeld(new Date(sent.occurredAt).toLocaleString(locale))
                : (sent.outcome === "sent" ? t.system.sharing.resultSent : t.system.sharing.resultFailed)(
                    new Date(sent.occurredAt).toLocaleString(locale),
                    endpointHost(sent.endpoint)
                  )}
            </p>
            {sent.error && <p className="text-sm text-destructive">{sent.error}</p>}
            {sent.revealsShed && <p className="text-xs text-muted-foreground">{t.system.sharing.revealsShed}</p>}
            {sent.promotionsShed && <p className="text-xs text-muted-foreground">{t.system.sharing.promotionsShed}</p>}
            {sent.payload !== null && (
              <pre className="max-h-96 overflow-auto rounded-md border bg-muted/40 p-3 text-xs">
                {JSON.stringify(sent.payload, null, 2)}
              </pre>
            )}
          </div>
        ) : (
          preview !== null && (
            <pre className="max-h-96 overflow-auto rounded-md border bg-muted/40 p-3 text-xs">
              {preview}
            </pre>
          )
        )}
      </section>

      <section className="space-y-3 rounded-lg border bg-card p-6">
        <h2 className="font-semibold">{t.system.sharing.identityHeading}</h2>
        <p className="text-sm text-muted-foreground">{t.system.sharing.identityHelp}</p>
        <p className="flex items-center gap-3 text-sm">
          <code className="rounded bg-muted px-2 py-1 font-mono text-xs">
            {settings.submissionUuid}
          </code>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleResetUuid}
            disabled={locked}
          >
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            {t.system.sharing.resetUuid}
          </Button>
        </p>
      </section>

      <section className="space-y-3 rounded-lg border bg-card p-6">
        <h2 className="font-semibold">{t.system.sharing.excludeHeading}</h2>
        <p className="text-sm text-muted-foreground">{t.system.sharing.excludeHelp}</p>
        <textarea
          className="min-h-24 w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-xs"
          ref={boxField}
          value={globsDraft}
          disabled={locked}
          onChange={(event) => {
            invalidateRanking();
            fillBox(event.target.value, true);
          }}
          onFocus={() => setInBox(true)}
          onBlur={() => {
            setInBox(false);
            void apply({ excludeGlobs: draftGlobs() });
            refreshCandidates(draftGlobs());
          }}
          placeholder="com.acme.*"
        />
        {!exclusionsSaved && !statusBusy && !unconfirmed && (
          <div className="space-y-2 text-sm">
            <p>{t.system.sharing.exclusionsUnsaved}</p>
            {!inBox && (
              <Button type="button" variant="outline" size="sm" disabled={locked}
                onClick={(event) => {
                  handFocus(event.currentTarget, boxField.current);
                  void apply({ excludeGlobs: draftGlobs() });
                  refreshCandidates(draftGlobs());
                }}>
                {t.system.sharing.exclusionsSave}
              </Button>
            )}
          </div>
        )}
        {candidatesError && (
          <p role="alert" className="border-t pt-3 text-xs text-amber-700 dark:text-amber-500">
            {candidatesError}
          </p>
        )}
        {!candidates && !candidatesError && (
          <p className="border-t pt-3 text-xs text-muted-foreground">{t.system.sharing.candidatesLoading}</p>
        )}
        {candidates && (
          <div className="space-y-3 border-t pt-3">
            {candidates.globs.map((count) => (
              <p key={count.glob} className="text-xs">
                <code className="font-mono">{count.glob}</code>{" "}
                {t.system.sharing.globMatches(count.appCount, count.deviceCount)}
                {/* The case trap, said out loud: fnmatch is case-sensitive in the
                    container, so com.acme.* leaves com.Acme.Deploy on the wire. */}
                {count.caseMisses.map((bundleId) => (
                  <span key={bundleId} className="block text-amber-700 dark:text-amber-500">
                    {t.system.sharing.caseMiss(bundleId)}
                  </span>
                ))}
                {count.moreCaseMisses > 0 && (
                  <span className="block text-amber-700 dark:text-amber-500">
                    {t.system.sharing.moreCaseMisses(count.moreCaseMisses)}
                  </span>
                )}
              </p>
            ))}
            {candidates.moreGlobs > 0 && (
              <p className="text-xs text-muted-foreground">{t.system.sharing.moreGlobs(candidates.moreGlobs)}</p>
            )}
            <h3 className="text-sm font-medium">{t.system.sharing.candidatesHeading}</h3>
            <p className="text-xs text-muted-foreground">{t.system.sharing.candidatesHelp}</p>
            {canWrite && rankingStatus?.reason === "local_endpoint_required" && (
              <p className="text-xs text-muted-foreground">{t.system.sharing.rankingLocalRequired}</p>
            )}
            {canWrite && rankingStatus?.available && candidates.groups.length > 0 && (
              <div className="space-y-2">
                <p className="text-xs text-muted-foreground">{t.system.sharing.rankingDisclosure}</p>
                <label className="flex flex-wrap items-center gap-2 text-xs">
                  {t.system.sharing.rankingEndpoint}
                  <select className="rounded border bg-background p-1" value={rankingProvider || rankingStatus.providers[0]?.provider}
                    onChange={(event) => { invalidateRanking(); setRankingProvider(event.target.value as RankingProvider); }} disabled={rankingBusy}>
                    {rankingStatus.providers.map((provider) => (
                      <option key={provider.provider} value={provider.provider}>{provider.model} · {provider.destination}</option>
                    ))}
                  </select>
                  <Button type="button" size="sm" variant="outline" onClick={() => void handleRanking()} disabled={rankingBusy}>
                    {rankingBusy ? t.system.sharing.rankingBusy : t.system.sharing.rankingButton}
                  </Button>
                </label>
              </div>
            )}
            {canWrite && rankingStatusError && <p role="alert" className="text-xs text-destructive">{rankingStatusError}</p>}
            {rankingError && <p role="alert" className="text-xs text-destructive">{rankingError}</p>}
            {ranking && <p className="text-xs text-muted-foreground">{t.system.sharing.rankingResult(ranking.model, ranking.destination)}</p>}
            {candidates.groups.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                {t.system.sharing.candidatesNone(candidates.catalogTitles, candidates.libraryTitles)}
              </p>
            ) : (
              candidates.groups.map((group) => (
                <div key={group.prefix} className="rounded-md border p-3 text-xs">
                  <p className="flex flex-wrap items-center gap-2">
                    <code className="font-mono text-sm">{group.prefix}</code>
                    <span className="text-muted-foreground">
                      {t.system.sharing.groupSummary(group.appCount, group.deviceCount)}
                    </span>
                    {ranking?.assessments.filter((assessment) => assessment.prefix === group.prefix).map((assessment) => (
                      <span key={assessment.prefix} className="text-muted-foreground">{t.system.sharing.rankingLabels[assessment.classification]}</span>
                    ))}
                    {group.excluded && (
                      <span className="text-muted-foreground">{t.system.sharing.groupCovered}</span>
                    )}
                    {group.suggestion !== null && !group.excluded && !locked && (
                      <Button type="button" size="sm" variant="outline" onClick={() => void addGlob(group.suggestion!)}>
                        {t.system.sharing.addGlob(group.suggestion)}
                      </Button>
                    )}
                  </p>
                  <ul className="mt-2 space-y-1 text-muted-foreground">
                    {/* Keyed on both: one bundle ID carries two titles wherever two display
                        names share it, and that is a row each. */}
                    {group.apps.map((app) => (
                      <li key={`${app.bundleId}|${app.name}`}>
                        {t.system.sharing.candidateRow(app.name, app.bundleId, app.deviceCount)}
                      </li>
                    ))}
                  </ul>
                </div>
              ))
            )}
            {candidates.moreGroups > 0 && (
              <p className="text-xs text-muted-foreground">{t.system.sharing.moreGroups(candidates.moreGroups)}</p>
            )}
          </div>
        )}
      </section>

      {/* Promoted applications (#793). After the exclusions, which hold a promotion back. A change
          moves what the next exchange carries, so a preview or a sent row on screen is dropped
          rather than left showing a body that is no longer the next one. */}
      <PromotedApps
        canWrite={canWrite}
        sharingKey={`${settings.tier}|${settings.envDisabled}|${settings.excludeGlobs.join("\n")}`}
        onChanged={() => {
          setPreview(null);
          setSent(null);
        }}
      />

      <section className="space-y-3 rounded-lg border bg-card p-6">
        <h2 className="font-semibold">{t.system.sharing.logHeading}</h2>
        <p className="text-sm text-muted-foreground">
          {t.system.sharing.lastExchange}:{" "}
          {settings.lastExchangeAt === null
            ? // "never" keeps meaning "no exchange has been recorded" — an off-tier instance
              // logs nothing, and that is a different fact from a skipped one.
              t.system.sharing.neverExchanged
            : settings.lastExchangeOutcome === "skipped_env"
              ? // The daily proof the override is biting gets its own sentence, not a code
                // in parentheses.
                t.system.sharing.skippedEnv(new Date(settings.lastExchangeAt).toLocaleString(locale))
              : `${new Date(settings.lastExchangeAt).toLocaleString(locale)} (${outcomeLabel(settings.lastExchangeOutcome)}${
                  settings.lastExchangeRevealsShed ? `, ${t.system.sharing.revealsShed}` : ""
                }${settings.lastExchangePromotionsShed ? `, ${t.system.sharing.promotionsShed}` : ""})`}
        </p>
        {settings.lastExchangeOutcome === "failed" && settings.lastExchangeError && (
          // The row's own sentence (#408): before, "(failed)" was all the page said, and
          // the reason lived only in the download below.
          <p className="text-sm text-destructive">{settings.lastExchangeError}</p>
        )}
        <p className="text-sm text-muted-foreground">{t.system.sharing.logHelp}</p>
        <Button type="button" variant="outline" onClick={handleDownloadLog}>
          <Download aria-hidden="true" className="mr-1.5 h-4 w-4" />
          {t.system.sharing.downloadLog}
        </Button>
      </section>

      {intelligence}
    </div>
  );
}
