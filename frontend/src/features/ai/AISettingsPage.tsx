import { previewSelection, type Selection } from "./api";
import { ActionResult } from "./ActionResult";
import { BUSY, came, failed, type Result } from "./pressResult";
import { ExplainSettingsCard } from "./ExplainSettingsCard";
import { AIActivityEntry } from "./AIActivityEntry";
import { InventorySummarySettings } from "@/features/ai/InventorySummaries";
import { AppleRequirementsBlock, type AppleReading } from "@/features/ai/AppleRequirements";
import { appleRequirementsCopy } from "@/features/ai/appleRequirementsCopy";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PERMISSIONS } from "@/features/auth/types";
import { useAuthStore, useHasPermission } from "@/features/auth/store";
import { useFeatureFlagStore } from "@/features/settings/flagStore";
import { getDataSharing, updateDataSharing } from "@/features/system/api";
import {
  checkAppleRequirements,
  deleteConfig,
  getAppleRequirements,
  getHostDetection,
  getProviders,
  listConfigs,
  listModels,
  saveConfig,
  sendTest,
  isAppleRequirements,
  type AppleRequirements,
  type HostDetection,
  type ModelsResponse,
  type Provider,
  type ProviderEntry,
  type SavedConfig,
  type ProvidersResponse,
  type TestError,
  type TestResponse
} from "@/features/ai/api";
import { localDefaultWithheld, offeredProviders, providerDefaults, type DetectionReading } from "@/features/ai/offered";
import {
  appleModelRefused,
  byProvider,
  PROVIDER_ORDER,
  cardAfterOffer,
  cardEffort,
  effortToSend,
  openingCard,
  REMOVED,
  removeAnswer,
  removeLine,
  savedAfterAnswer,
  savedConfigsOf,
  statusAfterAnswer,
  statusLine,
  takesReasoningEffort,
  type RemoveAnswer,
  type SavedByProvider,
  type StatusReading
} from "@/features/ai/savedState";
import { getPromptStatus } from "@/features/changes/api";
import { failureReason, isPromptStatus } from "@/features/changes/prompt";
import { ApiError, sessionMark } from "@/config/api";
import { ExternalLink } from "@/components/ui/external-link";
import { handFocus } from "@/lib/handFocus";
import { APPLE_FM_GUIDE_URL } from "@/features/support/links";
import { useLocale, type Locale } from "@/i18n/LocaleContext";

const AI_FLAG = "ai_features";

/** The page's three parts a link can open on (#1248), in page order. Each id is on that part's heading, whose scroll
 *  margin is the pinned header's height as measured. */
const PARTS = ["inventory-summaries", "explain-this", "ai-endpoint"] as const;
/** How long a link's part is held in place while the page fills in. */
const SETTLE_MS = 5000;

/** What the server said of the Apple card: the three checks, or the sentence for why there are none. */
type AppleSaid = { requirements: AppleRequirements } | { failure: string };
/** An answer as the page holds it: the saved card it is of, whether it answers a press, and its
 *  number among the answers that landed. */
type AppleHeld = { of: string; said: AppleSaid; pressed: boolean; n: number };

/** One saved card as told from the same card saved before or after: the saved time moves with every Save. */
const cardStamp = (card: SavedConfig | null | undefined) => (card ? [card.baseUrl, card.model, card.hostReach, card.updatedAt].join(" ") : "");

const appleUnmeasured = (said: AppleSaid) =>
  "requirements" in said && said.requirements.saved && said.requirements.checks.some((entry) => entry.code === "window_not_measured");

/**
 * The saved Apple card's three requirements (#1185), read when the card comes onto the screen
 * and again whenever what is saved for it changes. `check` asks the server to measure the window.
 *
 * Every answer brings the saved card it is of (`card`): the server reads the card and judges it
 * in one step. The page takes that card as its saved Apple card (`adopt`), so an answer is never
 * shown beside another card than its own, whoever else has saved or removed the card meanwhile.
 * An answer counts only while the page holds that card: once it holds another, nothing of the
 * old answer is shown, nothing reads as met and Send waits for the answer about the new one.
 *
 * A check names the card it is for, and the server measures no other. If the card was saved
 * again or removed elsewhere, fm serve is sent nothing and the answer says so (`cardChanged`):
 * the page then holds the card as it is saved now and the check can be chosen again. One
 * measurement is out at a time, and a press while one is out sends nothing (#1326). Nothing
 * saves or removes the card on this page while one is out. While one is out no read lands,
 * because what the check ends with is newer.
 *
 * `settle` is what Save calls before it lets go of the page. It starts a measurement only for
 * the card that Save wrote, only when that card has no measurement, and only when `mayMeasure`
 * held when Save was pressed and still holds. So a Save that changed nothing about the endpoint
 * sends fm serve nothing, and neither does one whose consent came or went meanwhile, or whose
 * card another administrator has saved again since.
 *
 * A failure replaces the last verdict; nothing reads as met after one. A press's answer is
 * marked as one (`checked`) while its card stays on the screen. Once the card is left it has
 * been said. A card shown again is read again, and Send waits for that read (`fresh`). An
 * answer that came while the card was off the screen has been said to nobody: it is said once
 * that read has landed (`afterAbsence`), so that it comes while the block is on the page. So is
 * the answer of a check during which the page came to hold another card.
 *
 * Work goes on only while it is `live`: the page is still here, and the browser still holds the
 * session the work was begun under (`begin`). Otherwise it sends nothing more.
 */
function useAppleRequirements(
  shown: boolean,
  /** The saved Apple card as the page holds it, and the same for code that runs after an await. */
  card: SavedConfig | undefined,
  cardNow: () => SavedConfig | undefined,
  mayMeasure: boolean,
  /** Makes this the saved Apple card the page holds. Undefined: none is saved. */
  adopt: (card: SavedConfig | undefined, live: () => boolean) => void,
  locale: Locale
) {
  const copy = appleRequirementsCopy(locale);
  const stamp = cardStamp(card);
  const stampNow = () => cardStamp(cardNow());
  const [held, setHeld] = useState<AppleHeld | null>(null);
  const [checking, setChecking] = useState(false);
  const landed = useRef(0);
  // Only the newest read lands: a slow first read must not put back what a newer one replaced.
  const asks = useRef(0);
  // The measurement that is out. While it runs no read lands: what the check ends with is newer.
  const checkRunning = useRef<Promise<void> | null>(null);
  // What the last press came to and the card it was of, when it could not be said as it came:
  // the card was off the screen, or the page had come to hold another card. The next read that
  // lands while the card is on the screen says it (`afterAbsence`).
  const owed = useRef<{ of: string; said: AppleSaid } | null>(null);
  // The card on screen or not, the switches and the page's `adopt` as they stand, for code that
  // runs after an await.
  const now = useRef({ shown, mayMeasure, adopt });
  useLayoutEffect(() => {
    now.current = { shown, mayMeasure, adopt };
  });
  // Whether the page has been left.
  const gone = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
    };
  }, []);

  /** Work begun now may go on while what this returns holds: the page is still here, and the
   *  browser still holds the session it held when the work began. A session replaced in another
   *  tab is seen here too, because every tab reads the same cookie. */
  function begin(): () => boolean {
    const session = sessionMark();
    return () => !gone.current && sessionMark() === session;
  }

  /** One call to the server, as what the page would show for it. It never rejects. */
  async function ask(call: () => Promise<unknown>, fallback: string): Promise<AppleSaid> {
    try {
      const body = await call();
      return isAppleRequirements(body) ? { requirements: body } : { failure: fallback };
    } catch (error) {
      return { failure: error instanceof ApiError && error.detail ? error.detail : fallback };
    }
  }

  /** Holds an answer, for the saved card the page holds now. With an answer from the server
   *  that is the card the answer brought, which `take` has just made the page's. */
  function keep(said: AppleSaid, pressed: boolean): AppleHeld {
    landed.current += 1;
    const next = { of: stampNow(), said, pressed, n: landed.current };
    setHeld(next);
    return next;
  }

  /** The saved card an answer is of becomes the saved Apple card the page holds. */
  function take(said: AppleSaid, live: () => boolean) {
    if ("requirements" in said) now.current.adopt(said.requirements.card ?? undefined, live);
  }

  /** What is said for a press whose answer came while its card was off the screen, once the card
   *  is shown again and has been read (`fresh`). A failure is said as it was. Anything else is
   *  said of the card as it now stands: with the reason the measurement did not finish, when the
   *  card is still the one that answer was of, and otherwise as a check that does not count for
   *  the card as it is saved now. */
  function afterAbsence(fresh: AppleRequirements, due: { of: string; said: AppleSaid }): AppleSaid {
    if ("failure" in due.said) return due.said;
    const then = due.said.requirements;
    const same = cardStamp(fresh.card) === due.of;
    return { requirements: same ? { ...fresh, measurementError: then.measurementError, cardChanged: then.cardChanged } : { ...fresh, cardChanged: true } };
  }

  /** Reads the saved card. The answer lands, and is returned, only when the work is still live,
   *  no newer read was sent, no check is out and the page holds the card it held when it asked.
   *  Otherwise it is null: nothing is shown of it and nothing may be decided from it. A read
   *  that lands is no press's answer, unless one is still owed for a card that was off the screen. */
  async function read(live: () => boolean = begin()): Promise<AppleHeld | null> {
    if (!live()) return null;
    const mine = ++asks.current;
    const asked = stampNow();
    const got = await ask(() => getAppleRequirements(), copy.loadFailed);
    if (!live() || mine !== asks.current || checkRunning.current !== null || asked !== stampNow()) return null;
    take(got, live);
    const due = "requirements" in got && now.current.shown ? owed.current : null;
    if (due === null || !("requirements" in got)) return keep(got, false);
    owed.current = null;
    return keep(afterAbsence(got.requirements, due), true);
  }

  /** One press's measurement, to its answer on the page. */
  async function measure(live: () => boolean, onlyUnmeasured: boolean): Promise<void> {
    setChecking(true);
    // Until this press is answered, nothing on the page is a press's answer, and none is owed.
    setHeld((was) => (was?.pressed ? { ...was, pressed: false } : was));
    owed.current = null;
    const of = cardNow();
    const asked = cardStamp(of);
    const said: AppleSaid = of
      ? await ask(
          () => checkAppleRequirements({ card: { baseUrl: of.baseUrl, model: of.model, hostReach: of.hostReach, updatedAt: of.updatedAt }, onlyUnmeasured }),
          copy.checkFailed
        )
      : { failure: copy.checkFailed };
    checkRunning.current = null;
    if (gone.current) return;
    // A read still in flight was asked before this answer was made, so it is the older one.
    asks.current += 1;
    setChecking(false);
    // Under another session than the press was made in, the answer is not this page's to show.
    const answer = live() ? said : { failure: copy.checkFailed };
    // The page came to hold another card while the check was out. Nothing says which is the newer
    // word on what is saved, this answer or what the page learned meanwhile, so its card is not
    // taken. The card is read as it stands, and that read says what became of the check.
    if ("requirements" in answer && asked !== stampNow()) {
      owed.current = { of: asked, said: answer };
      void read(live);
      return;
    }
    const seen = now.current.shown;
    take(answer, live);
    const kept = keep(answer, seen);
    if (!seen) owed.current = { of: kept.of, said: answer };
  }

  function check(live: () => boolean = begin(), onlyUnmeasured = false): Promise<void> {
    // There is nothing to measure without a saved card, and nothing is begun by work that is no longer live.
    if (!live() || cardNow() === undefined) return Promise.resolve();
    checkRunning.current ??= measure(live, onlyUnmeasured);
    return checkRunning.current;
  }

  /** Returns once it is settled whether the card a Save wrote (`wrote`) is measured, with that
   *  measurement begun: not when it ends, which can be a minute later. `mayCheck` is whether the
   *  switches allowed a measurement when Save was pressed; they must allow it now as well.
   *  `live` is the Save's. The server is told the same: that card, and only if it has no measurement. */
  async function settle(mayCheck: boolean, live: () => boolean, wrote: string): Promise<void> {
    // A read that did not land was replaced by a newer one, or the page came to hold another
    // card while it was out. It says nothing of the card as it stands, so the card is read again.
    let seen = await read(live);
    while (seen === null && live() && !checkRunning.current) seen = await read(live);
    if (seen !== null && mayCheck && now.current.mayMeasure && seen.of === wrote && appleUnmeasured(seen.said)) void check(live, true);
  }

  // What a press came to is said while its card is on the screen. Once the card has left, it has
  // been said, and the mark of the press goes. When the card comes back, the number of the last
  // answer is noted: Send waits for a newer one. (State adjusted while rendering, as React has
  // it for state that follows a prop.)
  const [onScreen, setOnScreen] = useState(shown);
  const [since, setSince] = useState(0);
  if (onScreen !== shown) {
    setOnScreen(shown);
    if (shown) setSince(held?.n ?? 0);
    else setHeld((was) => (was?.pressed ? { ...was, pressed: false } : was));
  }

  // What is held counts for the saved card it is of, and for no other.
  const current = held !== null && held.of === stamp ? held : null;

  useEffect(() => {
    // Read when the card comes onto the screen, and when the page comes to hold another card.
    // Not over a press's answer: that is of the card the page holds, and is still being said.
    if (shown && !current?.pressed) void read();
    // The read follows the card on screen and what is saved for it; `read` is new each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, stamp]);

  const reading: AppleReading = current && { ...current.said, checked: current.pressed, n: current.n };
  const met = current !== null && "requirements" in current.said && current.said.requirements.met;
  // Whether what is held landed since the card was last put on the screen.
  const fresh = current !== null && current.n > since;
  return { reading, met, fresh, checking, check, settle, begin };
}

/** A call's failure as one line. A refusal by the service already starts with its status, so nothing is put before it. */
const errorLine = (error: TestError) => (error.status === null ? `${error.kind}: ${error.message}` : error.message);

/** Why the Ollama preview chose the model it names, or chose none. */
function previewReason(reason: string, de: boolean): string {
  const reasons: Record<string, string> = {
    loaded: de ? "Kompatibles geladenes Modell" : "Compatible model in memory",
    fallback: de ? "Ausgewähltes Ersatzmodell" : "Selected fallback",
    discovery_failed_fallback: de ? "Abfrage fehlgeschlagen, Ersatzmodell gewählt" : "Discovery failed, using selected fallback",
    discovery_failed: de
      ? "Abfrage fehlgeschlagen, kein Ersatzmodell. Prüfen Sie, ob Ollama unter der Basis-URL läuft"
      : "Discovery failed, no fallback selected. Check that Ollama is running at the base URL",
    no_compatible_loaded: de ? "Kein kompatibles geladenes Modell" : "No compatible loaded model"
  };
  return reasons[reason] ?? reason;
}

/** Whether a base URL as typed is the one a card was saved with. The server saves a URL trimmed
 *  and without a trailing slash (`save_provider_config`), and judges a Send the same way. */
const sameUrl = (typed: string, saved: string) => typed.trim().replace(/\/+$/, "") === saved;

/** The host reach a card is saved with when none was chosen for it (`effective_reach`, on the server). */
const savedReach = (saved: SavedConfig) => saved.hostReach ?? (saved.provider === "anthropic" ? "custom" : "docker_desktop");

function endpointReach(entry: ProviderEntry | undefined, seen: DetectionReading, saved: SavedConfig | undefined, base: string) {
  // The saved card's own reach, while the base URL is the saved one as the server would judge it.
  if (seen?.runtime === "mac_app" && saved && sameUrl(base, saved.baseUrl)) return savedReach(saved);
  return entry?.usesHostReach ? "docker_desktop" : "custom";
}

/**
 * Settings › AI: the test box (#319). One prompt to an endpoint the admin names,
 * the reply shown as it came back. One card per entry; the Apple card is offered in the native Mac app,
 * on a supported Docker Desktop host and, since #474, where this
 * server already holds a saved configuration for it — which cards are
 * offered and what an unsaved one fills in are in `offered.ts`, with the reason. Every
 * model call is made by the backend, never from here.
 *
 * Save keeps a card on this server for the Changes Prompt bar, judged the way Send
 * judges it; the key goes in encrypted and never comes back, so the field says one is
 * there instead of showing it. The status line says whether the bar shows, and if not,
 * which of the flag, the consent or a saved card is missing.
 */
function AISettings() {
  const { t, locale } = useLocale();
  const de = locale === "de";
  const canWrite = useHasPermission(PERMISSIONS.SYSTEM_WRITE);

  // A link can name a part of this page. The browser looked for it before the page drew it, so the page
  // goes there itself. The cards above fill in as their reads land, and a notice can join the pinned header,
  // so the heading is brought back each time the window's content changes size. That ends when the person does
  // anything of their own, and after SETTLE_MS for one who moves without a key, a wheel or a pointer, as a
  // screen reader can.
  const { hash } = useLocation();
  useEffect(() => {
    const part = PARTS.find(id => hash === `#${id}`);
    const heading = part && document.getElementById(part);
    if (!heading) return;
    heading.focus({ preventScroll: true });
    const settle = new ResizeObserver(() => heading.scrollIntoView({ block: "start" }));
    settle.observe(document.body); // Its first call comes at once, with the size as it is.
    const stop = () => settle.disconnect();
    const timer = window.setTimeout(stop, SETTLE_MS);
    const moves = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
    for (const move of moves) window.addEventListener(move, stop, { once: true, passive: true });
    return () => {
      stop();
      window.clearTimeout(timer);
      for (const move of moves) window.removeEventListener(move, stop);
    };
  }, [hash]);

  // The one flag state the whole session shares (#402). The route guard in front of this
  // page reads the same value, so a page that renders at all has the flag on.
  const flagOn = useFeatureFlagStore((state) => state.enabled.has(AI_FLAG));
  const [consent, setConsent] = useState<boolean | null>(null);
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);
  const [detection, setDetection] = useState<HostDetection | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [provider, setProvider] = useState<Provider>("apple_fm");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [windowTokens, setWindowTokens] = useState("");
  const [serviceLabel, setServiceLabel] = useState("");
  const [serviceKind, setServiceKind] = useState<"auto" | "openai" | "ollama" | "compatible">("auto");
  const [preferLoaded, setPreferLoaded] = useState(false);
  const [preferences, setPreferences] = useState("");
  const [fallback, setFallback] = useState("");
  const [preview, setPreview] = useState<{ identity: string; result?: Selection; line: Result }>();
  // The settings a preview is out for. An edit makes the button ready again, and the late answer is dropped.
  const [previewing, setPreviewing] = useState<string | null>(null);
  const previewAsked = useRef<string | null>(null);
  const [keyEdits, setKeyEdits] = useState(0);
  const ollamaPolicy =
    provider === "openai_compatible" && preferLoaded
      ? {
          preferences: preferences
            .split(",")
            .map((v) => v.trim())
            .filter(Boolean),
          fallback: fallback.trim() || null
        }
      : null;
  const previewIdentity = JSON.stringify([provider, baseUrl, model, ollamaPolicy, keyEdits]);
  const previewed = preview?.identity === previewIdentity ? preview : undefined;
  const previewBusy = previewing === previewIdentity;
  const [apiKey, setApiKey] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<string>("");
  const [prompt, setPrompt] = useState(t.ai.promptDefault);

  const [sending, setSending] = useState(false);
  const sends = useRef(0);
  const [result, setResult] = useState<TestResponse | null>(null);
  const [loadingModels, setLoadingModels] = useState(false);
  const modelReads = useRef(0);
  const [loaded, setLoaded] = useState<ModelsResponse | null>(null);
  // What the last press of each control came to, shown beside that control (`ActionResult`).
  const [modelsResult, setModelsResult] = useState<Result | null>(null);
  const [sendResult, setSendResult] = useState<Result | null>(null);
  const [consentResult, setConsentResult] = useState<Result | null>(null);
  const [consentBusy, setConsentBusy] = useState(false);

  // The status, or the sentence for why it could not be read — one value, so a line that
  // was true before a Remove can never sit beside the failure to re-read it.
  const [statusReading, setStatusReading] = useState<StatusReading>(null);
  const [savingConfig, setSavingConfig] = useState(false);
  // The Remove question that is open, and what it was asked about: the card the page was on, as
  // that card was saved then. It is that card's question and no other's. When the page moves to
  // another card, or that card is saved again or removed, here or elsewhere, the question is
  // withdrawn, so a press that answers it can only remove the card it named.
  const [removeQuestion, setRemoveQuestion] = useState<{ provider: Provider; of: string } | null>(null);
  const removeQuestionLatest = useRef<{ provider: Provider; of: string } | null>(null);
  const questionRow = useRef<HTMLSpanElement>(null);
  const [saved, setSaved] = useState<SavedByProvider>({});
  const confirmRemove = removeQuestion !== null && removeQuestion.provider === provider && removeQuestion.of === cardStamp(saved[provider]);
  const [configResult, setConfigResult] = useState<Result | null>(null);
  // The buttons' row stays while the buttons in it change, so it holds the keyboard's place between
  // them: Remove gives way to its question, and the question to what is left (#1195).
  const buttons = useRef<HTMLDivElement>(null);
  const saveButton = useRef<HTMLButtonElement>(null);
  const besideSave = useRef<HTMLButtonElement>(null);
  // Set only when the keyboard's place was moved to the row, and used only while it is still there. Safari puts
  // the focus there by itself for a mouse press, and a person can have moved on before a Remove is read back:
  // neither must end on a button, where the next Space would press it.
  const handed = useRef<"beside" | "save" | null>(null);
  function holdPlace(then: "beside" | "save") {
    const before = document.activeElement;
    handFocus(buttons.current, buttons.current);
    if (document.activeElement !== before) handed.current = then;
  }
  useLayoutEffect(() => {
    const to = handed.current;
    handed.current = null;
    if (to && document.activeElement === buttons.current) ((to === "beside" && besideSave.current) || saveButton.current)?.focus();
  }, [confirmRemove]);
  // Which of the card's own fields were typed in since the form was filled or saved: for each,
  // the number of its last edit among all edits, or 0 for none. The Apple card's untouched
  // fields follow the card as it is saved (`followApple`). The number tells an edit made before
  // Save was pressed, which that Save wrote, from one made while it was out.
  const edits = useRef(0);
  const typedIn = useRef({ baseUrl: 0, model: 0, serviceLabel: 0 });
  const typed = (field: "baseUrl" | "model" | "serviceLabel") => {
    typedIn.current[field] = ++edits.current;
  };
  // Whether the form has been filled for a card yet: until then it holds nothing to follow.
  const formFilled = useRef(false);
  // The saved pills' read reports its own failure, in its own line.
  const [configsError, setConfigsError] = useState<string | null>(null);
  // Whether the saved cards have been read at least once. Until then each card shows its defaults, and a Save
  // would write them over a card this page has not seen. The ref is for code that runs after an await.
  const [cardsRead, setCardsRead] = useState(false);
  const cardsReadLatest = useRef(false);
  // Only the newest read of each lands: a slow first read that settles after a Remove's
  // re-read would otherwise put back what the server held before the Remove.
  const savedReads = useRef(0);
  const statusReads = useRef(0);
  // The newest saved map, the card the page is on and the newest reading, for code that runs
  // after an await: the opening selection and `followOffer` read these rather than what their
  // own, possibly older, read said. `keepSaved`, `fillCard` and the opening effect are the
  // only writers, so each stays level with its state.
  const savedLatest = useRef<SavedByProvider>({});
  // The Apple card's three requirements (#1185), read once the page's own reads have settled
  // on that card and again when what is saved for it moves. Send on that card waits for all
  // three; Save, Remove and Load models do not, and no other card reads this.
  const appleSaved = saved.apple_fm;
  const appleShown = providers !== null && provider === "apple_fm" && offeredProviders(detection, saved).includes("apple_fm");
  const apple = useAppleRequirements(
    appleShown,
    appleSaved,
    () => savedLatest.current.apple_fm,
    canWrite && flagOn && consent === true,
    adoptApple,
    locale
  );
  // The Apple card's window is being measured and the page is on that card: its Save and its
  // Remove wait, so the measurement's answer is about the card as it stands when it comes.
  const appleMeasuring = provider === "apple_fm" && apple.checking;
  const [automaticOffered, setAutomaticOffered] = useState(false);
  const providerLatest = useRef<Provider>("apple_fm");
  const detectionLatest = useRef<DetectionReading>(null);
  // Remove is the one control that works before the page's reads settle (it needs only the
  // saved cards); once pressed, the opening selection leaves the card and its lines alone.
  const removeAsked = useRef(false);

  /** A preview counts for the key it was asked with, so emptying the field is an edit like typing in it. */
  function changeKey(next: string) {
    if (next !== apiKey) setKeyEdits((edits) => edits + 1);
    setApiKey(next);
  }

  function clearModelListing() {
    modelReads.current++;
    setLoaded(null);
    setLoadingModels(false);
    setModelsResult(null);
  }

  function setQuestion(next: { provider: Provider; of: string } | null) {
    removeQuestionLatest.current = next;
    setRemoveQuestion(next);
  }

  function keepSaved(next: SavedByProvider) {
    // An open Remove question is about one saved card. Once that card is saved again or gone,
    // the question is closed and the page says why. If the keyboard was on the question, it is
    // left on the row and on no button, so a key already going down presses nothing.
    const asked = removeQuestionLatest.current;
    if (asked && cardStamp(next[asked.provider]) !== asked.of) {
      handFocus(questionRow.current, buttons.current);
      setQuestion(null);
      setConfigResult(came(t.ai.removeWithdrawn));
    }
    savedLatest.current = next;
    setSaved(next);
  }

  /** The Apple card's own fields follow the card as it is saved, when the page comes to hold
   *  another saved Apple card than `before` and the form on screen is that card's: Send goes to
   *  the fields, and the requirements are of the saved card. Each of the base URL, the model and
   *  the service label follows unless it was typed in since the form was filled or saved: what
   *  someone typed is theirs to keep or save. */
  function followApple(before: SavedConfig | undefined) {
    const after = savedLatest.current.apple_fm;
    if (!after || !formFilled.current || providerLatest.current !== "apple_fm" || cardStamp(after) === cardStamp(before)) return;
    if (!typedIn.current.baseUrl) {
      // Another address has other models: what was listed for the old one goes, and so does a listing still out.
      if (after.baseUrl !== before?.baseUrl) clearModelListing();
      setBaseUrl(after.baseUrl);
    }
    if (!typedIn.current.model) setModel(after.model);
    if (!typedIn.current.serviceLabel) setServiceLabel(after.serviceLabel ?? "");
  }

  /** Takes the saved Apple card an answer about its requirements brought (`useAppleRequirements`).
   *  The row of cards, the Remove question and the form follow it as they follow any change to
   *  the saved cards, and whether the Prompt bar shows is read again, since that goes by the
   *  saved cards too. */
  function adoptApple(card: SavedConfig | undefined, live: () => boolean) {
    const before = savedLatest.current.apple_fm;
    if (cardStamp(card) === cardStamp(before)) return;
    const others = PROVIDER_ORDER.flatMap((each) => (each === "apple_fm" ? (card ? [card] : []) : (savedLatest.current[each] ?? [])));
    keepSaved(byProvider(others));
    followApple(before);
    followOffer();
    void readPromptStatus(live);
  }

  // The two reads the Prompt bar added. Loaded apart from the page's own four, so that
  // either failing costs its own line and not the page: in one Promise.all with them, a
  // failed read of the saved cards blanked the test box, the switches and the detection.
  // Both settle rather than throw; a caller never has to catch them. A body that is not
  // the shape the read promises is an answer that could not be read, never an empty list.
  // `live`, when given, is the work the read belongs to (`apple.begin`): an answer that comes
  // once the page was left or another session took this one's place is not shown.
  function readSaved(live?: () => boolean): Promise<SavedByProvider | null> {
    const read = ++savedReads.current;
    const lands = () => read === savedReads.current && (!live || live());
    return listConfigs().then(
      (body: unknown) => {
        const configs = savedConfigsOf(body);
        const savedNow = configs ? byProvider(configs) : null;
        if (lands()) {
          if (savedNow) {
            const before = savedLatest.current.apple_fm;
            keepSaved(savedNow);
            followApple(before);
            // The first read to land after the opening one failed: the card on screen holds defaults. What is saved
            // for it comes in with the read itself, so Save is never ready before the saved values are.
            const current = providerLatest.current;
            if (!cardsReadLatest.current && providers && savedNow[current]) fillCard(providers, detectionLatest.current, current);
            cardsReadLatest.current = true;
            setCardsRead(true);
          }
          setConfigsError(savedNow ? null : t.ai.configsLoadFailed(failureReason(null, t.changes.prompt)));
        }
        return savedNow;
      },
      (error: unknown) => {
        if (lands()) setConfigsError(t.ai.configsLoadFailed(failureReason(error, t.changes.prompt)));
        return null;
      }
    );
  }

  function readPromptStatus(live?: () => boolean): Promise<void> {
    const read = ++statusReads.current;
    const lands = () => read === statusReads.current && (!live || live());
    const failed = (error: unknown): StatusReading => ({
      failure: t.ai.promptStatusLoadFailed(failureReason(error, t.changes.prompt))
    });
    return getPromptStatus().then(
      (status: unknown) => {
        if (lands()) setStatusReading(isPromptStatus(status) ? { status } : failed(null));
      },
      (error: unknown) => {
        if (lands()) setStatusReading(failed(error));
      }
    );
  }

  useEffect(() => {
    let cancelled = false;
    void readPromptStatus();
    const openingRead = readSaved();
    // `readSaved` numbers its read as it starts it; this is the opening read's number.
    const openingReadNumber = savedReads.current;
    Promise.all([getDataSharing(), getProviders(), getHostDetection(), openingRead])
      .then(([sharing, loadedProviders, loadedDetection]) => {
        if (cancelled) return;
        setConsent(sharing.aiInference);
        setProviders(loadedProviders);
        detectionLatest.current = loadedDetection;
        setDetection(loadedDetection);
        // A saved card opens first — the first one is what the Prompt bar uses — as long
        // as this reading offers it. With none saved (or none readable), the hint: the
        // Apple card where it is offered, else the documented default (Ollama, #28). The
        // newest read of the saved cards wins here as it does for the pills: a Remove
        // asked for or made while the slowest of these reads was still out keeps its card
        // and its confirm or its line (`openingCard`). The reading is passed along rather
        // than read from state, which this render has not seen yet — and so is the newest
        // saved map, which is the other half of what is offered (#474).
        const opening = openingCard({
          newerRead: openingReadNumber !== savedReads.current,
          removeAsked: removeAsked.current,
          latest: savedLatest.current,
          current: providerLatest.current,
          offered: offeredProviders(loadedDetection, savedLatest.current)
        });
        if (opening.clearLines) selectCard(loadedProviders, loadedDetection, opening.card);
        else fillCard(loadedProviders, loadedDetection, opening.card);
      })
      .catch(() => {
        if (!cancelled) setLoadError(t.ai.loadFailed);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A saved card comes back as it was saved; an unsaved one starts from its defaults, which
  // the reading can withhold where they name something this container cannot resolve
  // (`providerDefaults`). Either way the key field starts empty — a saved key is never sent
  // to the page — and the Apple card starts with no reasoning effort, whatever a save carried.
  function fillCard(loaded: ProvidersResponse, seen: DetectionReading, next: Provider) {
    const entry = loaded.entries.find((e) => e.provider === next);
    if (!entry) return false;
    const kept = savedLatest.current[next];
    const defaults = providerDefaults(entry, seen);
    clearModelListing();
    providerLatest.current = next;
    formFilled.current = true;
    typedIn.current = { baseUrl: 0, model: 0, serviceLabel: 0 };
    setProvider(next);
    setBaseUrl(kept?.baseUrl ?? defaults.baseUrl);
    setModel(kept?.model ?? defaults.model);
    const reach = endpointReach(entry, seen, kept, kept?.baseUrl ?? defaults.baseUrl);
    const window = kept?.verifiedWindow;
    setWindowTokens(window && (kept.hostReach ?? reach) === reach && (window.hostReach ?? reach) === reach ? String(window.tokens) : "");
    setServiceLabel(kept?.serviceLabel ?? "");
    setServiceKind(kept?.serviceKind ?? "auto");
    setPreferLoaded(Boolean(kept?.ollamaPolicy));
    setPreferences((kept?.ollamaPolicy?.preferences??[]).join(", "));
    setFallback(kept?.ollamaPolicy?.fallback??"");
    setPreview(undefined);
    changeKey("");
    setReasoningEffort(cardEffort(next, kept, entry.reasoningEffort));
    // A reply belongs to the card it was sent from, whether it has landed or is still out.
    sends.current++;
    setSending(false);
    setSendResult(null);
    setResult(null);
    return true;
  }

  // The card the page is on has to be one the row still shows. Since #474 the row follows the
  // saved cards too, so the saved map moving can take the page's own card off it — a Remove
  // of a card offered only because it was saved here removes exactly the card being shown.
  // Called wherever that map moves. The card it moves to is filled, never `selectCard`ed: the
  // line that is up belongs to the Remove or the Save that just landed, and stays.
  function followOffer() {
    const seen = detectionLatest.current;
    const next = cardAfterOffer(providerLatest.current, offeredProviders(seen, savedLatest.current), savedLatest.current);
    if (next !== null && providers) fillCard(providers, seen, next);
  }

  // Picking a card starts it clean: the last card's reply and its lines go with it.
  function selectCard(loaded: ProvidersResponse, seen: DetectionReading, next: Provider) {
    if (!fillCard(loaded, seen, next)) return;
    setConfigResult(null);
    setQuestion(null);
  }

  // After a save or a consent change: what is saved, and whether the Prompt bar now
  // shows. Each read reports its own failure. (A removal re-reads in `handleRemove`.)
  // That read can also be where this page first learns another admin removed a card — this
  // one's, if it was on the row only because that card was saved — so the page follows it.
  async function reloadSaved(live?: () => boolean) {
    if (live && !live()) return;
    await Promise.all([readSaved(live), readPromptStatus(live)]);
    if (!live || live()) followOffer();
  }

  function editEndpoint(setField: (value: string) => void, value: string) {
    setField(value);
    setWindowTokens("");
  }

  async function handleSave() {
    if (!providers || !cardsRead || savingConfig || appleMeasuring) return;
    const entry = providers.entries.find((e) => e.provider === provider);
    setSavingConfig(true);
    setConfigResult(null);
    let wrote: SavedConfig | undefined;
    const pressedAt = edits.current;
    // Everything after the Save's own request goes on only on this page and under the session
    // the Save was pressed in.
    const live = apple.begin();
    try {
      try {
        const hostReach = endpointReach(entry, detection, saved[provider], baseUrl);
        const config = await saveConfig(provider, {
          verifiedWindow: windowTokens && provider !== "apple_fm" ? { baseUrl, model, hostReach, tokens: Number(windowTokens) } : null,
          serviceLabel,
          ...(provider === "openai_compatible" ? { serviceKind } : {}),
          ollamaPolicy,
          hostReach,
          baseUrl,
          model,
          // Left out on the Apple card, which takes none (`effortToSend`).
          reasoningEffort: effortToSend(provider, reasoningEffort),
          // Blank keeps the stored key; the server never sends it back to compare.
          apiKey: apiKey.trim() ? apiKey.trim() : null
        });
        if (!live()) {
          // The card was saved, under the session the Save was pressed in. This browser holds
          // another session now. Nothing of the answer is put on the page, because that would
          // start reads under the other session, and the page says to reload. (On a page that
          // was left this sets nothing.)
          setConfigResult(failed(t.ai.saveSessionChanged));
          return;
        }
        keepSaved({ ...savedLatest.current, [provider]: config });
        // A field that was not typed in after Save was pressed is what is saved now, and no
        // longer typed over the saved card. On the Apple card it also shows the saved value: if
        // the card was saved elsewhere while this Save was out, the field followed that card,
        // and this Save has since written over it.
        for (const field of ["baseUrl", "model", "serviceLabel"] as const) {
          if (typedIn.current[field] > pressedAt) continue;
          typedIn.current[field] = 0;
          if (provider !== "apple_fm") continue;
          if (field === "baseUrl") setBaseUrl(config.baseUrl);
          else if (field === "model") setModel(config.model);
          else setServiceLabel(config.serviceLabel ?? "");
        }
        // The key lives on the server now, encrypted; the page stops holding it.
        if (apiKey) clearModelListing();
        changeKey("");
        setConfigResult(came(t.ai.savedNotice));
        if (provider === "apple_fm") wrote = config;
        await reloadSaved(live);
      } catch (error) {
        // reloadSaved() reports its own failures, so this catch is the save's.
        setConfigResult(failed(error instanceof ApiError && error.detail ? error.detail : t.ai.configSaveFailed));
      }
      // The Save sent fm serve nothing. The window of the card it wrote is measured, when that
      // card has no measurement and the flag and the consent allow a call; the button does the
      // same on request. Whether it is measured is settled before the Save lets go of the page,
      // and the measurement has begun by then, so the page is never between the two: Check
      // requirements waits for the Save, and Save for the measurement, which can take a minute.
      if (wrote) await apple.settle(canWrite && flagOn && consent === true, live, cardStamp(wrote));
    } finally {
      setSavingConfig(false);
    }
  }

  // The transitions live in savedState.ts, where the test lane holds them to the rule:
  // the page follows the server's latest known truth.
  async function handleRemove() {
    if (savingConfig || appleMeasuring) return;
    const target = provider;
    // The question was asked about one saved card. Only that card is removed: if the page holds
    // another by now, the question is closed and nothing is sent.
    const asked = removeQuestionLatest.current;
    if (!asked || asked.provider !== target || asked.of !== cardStamp(savedLatest.current[target])) {
      setQuestion(null);
      return;
    }
    setSavingConfig(true);
    setConfigResult(null);
    try {
      const answer: RemoveAnswer = await deleteConfig(target).then(
        () => REMOVED,
        (error: unknown) => removeAnswer(error, t.ai.configRemoveFailed)
      );
      holdPlace(answer.kind === "failed" ? "beside" : "save");
      // The question has its answer. Closed here, so that what follows is not taken for a card
      // that changed under an open question.
      setQuestion(null);
      // A 204 or a 404 is the server saying the card is gone: its pill and its Remove go
      // now, and a status line naming it with them, whatever the re-reads do.
      keepSaved(savedAfterAnswer(savedLatest.current, target, answer));
      setStatusReading((current) => statusAfterAnswer(current, target, answer));
      // And the card itself, where this server holding settings for it was the only reason
      // it was on the row (#474). The page cannot stay on a card that has left it.
      followOffer();
      // Whatever the removal did, the page shows what the server now holds rather than
      // what it held before. Each read reports its own failure in its own line.
      const [reread] = await Promise.all([readSaved(), readPromptStatus()]);
      // The re-read is the last word on what is saved, so it is the last word on the row:
      // a Remove whose answer failed but whose card the re-read no longer finds lands here.
      followOffer();
      const line = removeLine(target, answer, reread, t.ai);
      setConfigResult(line.error !== null ? failed(line.error) : line.notice !== null ? came(line.notice) : null);
    } finally {
      // Asked once, for this attempt: the next Remove asks again, and a Save never does.
      setQuestion(null);
      setSavingConfig(false);
    }
  }

  async function handleLoadModels() {
    if (!providers || loadingModels) return;
    const entry = providers.entries.find((e) => e.provider === provider);
    clearModelListing();
    const read = modelReads.current;
    setLoadingModels(true);
    try {
      const result = await listModels({
        provider,
        hostReach: endpointReach(entry, detection, saved[provider], baseUrl),
        baseUrl,
        apiKey: apiKey.trim() || undefined
      });
      if (read !== modelReads.current) return;
      setLoaded(result);
      setModelsResult(
        result.error
          ? failed(errorLine(result.error))
          : came(result.models.length ? t.ai.modelsLoaded(result.models.length, result.latencyMs) : t.ai.noListedModels)
      );
    } catch (error) {
      if (read === modelReads.current) setModelsResult(failed(error instanceof ApiError && error.detail ? error.detail : t.ai.modelsLoadFailed));
    } finally {
      if (read === modelReads.current) setLoadingModels(false);
    }
  }

  async function toggleConsent() {
    if (consent === null || consentBusy) return;
    setConsentBusy(true);
    setConsentResult(null);
    try {
      const updated = await updateDataSharing({ aiInference: !consent });
      setConsent(updated.aiInference);
      setConsentResult(came(updated.aiInference ? t.ai.consentGrantedNotice : t.ai.consentWithdrawnNotice));
    } catch {
      setConsentResult(failed(t.ai.saveFailed));
      return;
    } finally {
      setConsentBusy(false);
    }
    // The consent is one of the three things the Prompt bar waits on.
    await reloadSaved();
  }

  async function handlePreview() {
    if (!ollamaPolicy || previewBusy) return;
    const identity = previewIdentity;
    const land = (answer: { result?: Selection; line: Result }) => {
      if (previewAsked.current === identity) setPreview({ identity, ...answer });
    };
    previewAsked.current = identity;
    setPreviewing(identity);
    setPreview(undefined);
    try {
      const found = await previewSelection({ provider, baseUrl, model, ollamaPolicy, apiKey: apiKey.trim() || undefined });
      const text = `${found.model ? `${found.model} · ` : ""}${previewReason(found.reason, de)}.`;
      land({ result: found, line: (found.reason === "discovery_failed" ? failed : came)(text) });
    } catch (e) {
      land({ line: failed(e instanceof Error ? e.message : String(e)) });
    } finally {
      setPreviewing((out) => (out === identity ? null : out));
    }
  }

  async function handleSend() {
    if (!providers || sending) return;
    const entry = providers.entries.find((e) => e.provider === provider);
    const send = ++sends.current;
    setSending(true);
    setSendResult(null);
    setResult(null);
    try {
      const response = await sendTest({
        expectedModel: ollamaPolicy ? previewed?.result?.model ?? undefined : undefined,
        ollamaPolicy,
        provider,
        hostReach: endpointReach(entry, detection, saved[provider], baseUrl),
        baseUrl,
        model,
        apiKey: apiKey.trim() ? apiKey.trim() : undefined,
        prompt,
        reasoningEffort: effortToSend(provider, reasoningEffort)
      });
      if (send !== sends.current) return;
      setResult(response);
      setSendResult((response.outcome === "answered" ? came : failed)(t.ai.resultBelow(t.ai.outcome[response.outcome])));
    } catch (error) {
      if (send === sends.current) setSendResult(failed(error instanceof ApiError && error.detail ? error.detail : t.ai.sendFailed));
    } finally {
      if (send === sends.current) setSending(false);
    }
  }

  const entry = providers?.entries.find((e) => e.provider === provider);
  // The cards this reading and this server's saved settings offer, and whether the card on
  // screen was left empty because its local default cannot work here — the Base URL field
  // then says which and why. `saved` is level with `savedLatest.current` (`keepSaved` writes
  // both), so a Remove's re-read takes a saved-only card off the page as the server says so.
  const offered = offeredProviders(detection, saved);
  const appleOffered = offered.includes("apple_fm");
  // What the reading alone offers. An Apple card on screen that this does not hold is there
  // only because this server holds settings for it (#474): the same card doing a different
  // job — keeping Remove reachable — so it says so, and the detection panel may not call it
  // the one for this setup. Only once the reading has settled: the saved cards land in their
  // own read, and until the host read lands beside it, nothing has said this is not that Mac.
  const appleDefaultWorks = offeredProviders(detection, {}).includes("apple_fm");
  const appleSavedOnly = appleOffered && detection !== null && !appleDefaultWorks;
  const noLocalDefault = entry !== undefined && localDefaultWithheld(entry, detection);
  // The OpenAI-compatible card's help names Ollama on this Mac; where there is no Mac to
  // reach, it names what is left instead of a default the card no longer fills in.
  const openaiAway = providers?.entries.some((e) => e.provider === "openai_compatible" && localDefaultWithheld(e, detection));
  const cardHelp = (candidate: Provider) =>
    candidate === "openai_compatible" && openaiAway === true ? t.ai.openaiHelpNoLocalDefault : t.ai.providerHelp[candidate];
  const switchesOn = canWrite && flagOn && consent === true;
  // Send goes to the fields on this card, and the server judges it against the measurement of
  // the saved card. So on the Apple card the fields must name the card as it is saved: its base
  // URL, its model and its host reach.
  const appleReach = endpointReach(entry, detection, appleSaved, baseUrl);
  const appleAsSaved =
    appleSaved !== undefined && sameUrl(baseUrl, appleSaved.baseUrl) && model === appleSaved.model && savedReach(appleSaved) === appleReach;
  // And the requirements must have been read since the card was last put on the screen.
  const appleUnmet = provider === "apple_fm" && !(apple.met && apple.fresh && appleAsSaved);
  // Everything Send needs except Apple's requirements, which have their own sentence beside it.
  const sendReady =
    (!ollamaPolicy || !!previewed?.result?.model) &&
    switchesOn &&
    baseUrl.trim() !== "" &&
    model.trim() !== "" &&
    prompt.trim() !== "";
  const canSend = sendReady && !appleUnmet;
  // Beside Save and Send, what the Requirements block further up is doing or has just found
  // (#1326): a Save can start a measurement that takes a minute, and the person who pressed it
  // is looking here. Plain text, because the block's own status region and alerts announce it.
  const appleCopy = appleRequirementsCopy(locale);
  const appleNear = !appleShown
    ? null
    : apple.checking
      ? appleCopy.nearMeasuring
      : !apple.reading?.checked
        ? null
        : "failure" in apple.reading
          ? appleCopy.nearNotFinished
          : apple.reading.requirements.cardChanged
            ? appleCopy.nearChanged
            : apple.reading.requirements.measurementError
              ? appleCopy.nearNotMeasured
              : apple.reading.requirements.met
                ? appleCopy.nearMet
                : appleCopy.nearUnmet;
  const canLoadModels = switchesOn && baseUrl.trim() !== "";
  // What the endpoint said it serves, once asked; the card's own suggestions until then.
  const suggestions = loaded && !loaded.error ? loaded.models.map((m) => m.id) : (entry?.models ?? []);
  // On the Apple card a model it does not list is refused, not maybe accepted, and says so (#738).
  const appleModelLine = appleModelRefused(provider, model);
  const modelNotListed =
    !appleModelLine && loaded !== null && !loaded.error && model.trim() !== "" && !suggestions.includes(model.trim());
  // Saving needs the flag but not the consent: nothing leaves the pod on a save. The
  // server judges the URL and the key rule exactly as Send does. What it saves is the card
  // the page is on, and `followOffer` keeps that one of the cards the row shows — so a Save
  // pressed after a Remove cannot quietly write back the settings the Remove took off.
  const stored = saved[provider];
  const validWindow = !windowTokens || (
    /^[0-9]+$/.test(windowTokens) && Number(windowTokens) > 0 && Number(windowTokens) <= 2147483647
  );
  const cardComplete = validWindow && canWrite && flagOn && baseUrl.trim() !== "" && model.trim() !== "";
  const canSave = cardsRead && cardComplete;
  const canRemove = canWrite && !savingConfig && stored !== undefined;
  // A Save's or a Remove's line is about the card it was pressed on, and lands under
  // whichever card is showing; so the cards hold still until it has landed — the operator's
  // hand, at least. A Remove that takes its own card off the row still moves the page
  // (`followOffer`), because there is nowhere on the row left to stand.
  const cardsLocked = !providers || savingConfig;
  const promptBarLine = statusLine(statusReading, t.ai);
  const partTitles = {
    "inventory-summaries": t.ai.inventorySummary.title,
    "explain-this": t.ai.explainSettings.title,
    "ai-endpoint": t.ai.providersHeading
  };

  // Why Send waits on the Apple card, when Apple's requirements are the reason. Where a switch
  // or an empty field is the reason, the line for those says so, and this one says nothing.
  const appleSendLine = !appleUnmet || !sendReady
    ? null
    : !apple.met
      ? appleCopy.sendBlocked
      : !apple.fresh
        ? null
        : appleModelLine
          ? appleCopy.sendNeedsModel
          : appleCopy.sendNeedsSaved;

  function askRemove(asking: boolean) {
    holdPlace("beside");
    setQuestion(asking ? { provider, of: cardStamp(saved[provider]) } : null);
  }

  function openConnection(next: Provider) {
    if (providers && !cardsLocked && provider !== next) selectCard(providers, detection, next);
  }

  return (
    <section className="space-y-6">
      <div>
        <p className="text-sm font-medium text-muted-foreground">{t.settings.eyebrow}</p>
        <h1 className="text-3xl font-bold tracking-tight">{t.ai.title}</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{t.ai.description}</p>
        <nav aria-label={t.ai.onThisPage} className="mt-3 max-w-3xl">
          <ul className="space-y-2 text-sm">
            {PARTS.map(id => (
              <li key={id}>
                <a className="font-medium underline underline-offset-4" href={`#${id}`}>{partTitles[id]}</a>
                <span className="block text-muted-foreground">{t.ai.parts[id]}</span>
              </li>
            ))}
          </ul>
        </nav>
      </div>

      {loadError && <p className="text-sm text-destructive">{loadError}</p>}

      {/* The two switches, both default off. The flag lives on its own page; the
          consent is toggled here because it has no other surface yet. */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border bg-card p-4">
          <p className="text-sm font-medium">{t.ai.flagLabel}</p>
          <p className="mt-1 text-sm text-muted-foreground">
            {flagOn ? t.ai.on : t.ai.off}
            {" · "}
            <Link className="underline" to="/settings/feature-flags">
              {t.ai.flagHelp}
            </Link>
          </p>
        </div>
        <div className="rounded-lg border bg-card p-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-sm font-medium">{t.ai.consentLabel}</p>
              <p className="mt-1 text-sm text-muted-foreground">
                {consent === null ? "…" : consent ? t.ai.consentOn : t.ai.consentOff}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">{t.ai.consentHelp}</p>
              <ActionResult result={consentResult} />
            </div>
            {canWrite && consent !== null && (
              <Button variant={consent ? "outline" : "default"} size="sm" className={BUSY} aria-disabled={consentBusy || undefined} onClick={() => void toggleConsent()}>
                {consent ? t.ai.consentToggleOff : t.ai.consentToggleOn}
              </Button>
            )}
          </div>
        </div>
      </div>

      <AIActivityEntry />
      <InventorySummarySettings saved={providers && !configsError ? saved : null} offered={offered} openConnection={openConnection} appleMet={apple.met} onAutomatic={setAutomaticOffered} />
      <ExplainSettingsCard saved={cardsRead ? saved : null} canWrite={canWrite} openConnection={openConnection} />

      {detection && (
        <div className="rounded-lg border bg-card p-4">
          <p className="text-sm font-medium">{t.ai.detectionHeading}</p>
          <p className="mt-1 text-sm text-muted-foreground">
            {detection.runtime === "mac_app" ? t.ai.nativeMac : detection.dockerDesktopOnMacos
              ? t.ai.detectionDockerDesktopMac
              : detection.runtime === "docker_desktop"
                ? t.ai.detectionDockerDesktop
                : t.ai.detectionUnknown}
            {/* The reading's own verdict: a card offered only because it is saved here is
                not the one for this setup, and says why it is on screen on the card. */}
            {appleDefaultWorks ? ` ${t.ai.detectionAppleCardOffered}` : ""}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            {t.ai.detectionEvidence}: {Object.values(detection.evidence).join(" · ")}
          </p>
          {/* A withheld card must not read as a feature this build lost, so the panel that
              decided it says so, under the evidence the sentence points at. */}
          {!appleOffered && <p className="mt-2 text-sm text-muted-foreground">{t.ai.appleCardWithheld}</p>}
        </div>
      )}

      <div className="space-y-3">
        <h2 id="ai-endpoint" tabIndex={-1} className="scroll-mt-[calc(var(--app-chrome-h,4.25rem)+1.5rem)] outline-none font-semibold">{t.ai.providersHeading}</h2>
        {/* Whether the Changes Prompt bar shows, and if not, which of the three it waits
            on — the page that can fix it is the page that says so. */}
        {promptBarLine &&
          (promptBarLine.failed ? (
            <p className="text-sm text-destructive">{promptBarLine.text}</p>
          ) : (
            <p role="status" className="text-sm text-muted-foreground">
              {promptBarLine.text}
            </p>
          ))}
        {configsError && <p className="text-sm text-destructive">{configsError}</p>}
        <div className={`grid gap-3 ${offered.length > 2 ? "md:grid-cols-3" : "md:grid-cols-2"}`}>
          {offered.map((candidate) => (
            <label
              key={candidate}
              className={`flex flex-col gap-1 rounded-lg border p-4 ${cardsLocked ? "cursor-default" : "cursor-pointer"} ${
                provider === candidate ? "border-primary bg-primary/5" : "border-input"
              }`}
            >
              <input
                type="radio"
                name="ai-provider"
                className="sr-only"
                checked={provider === candidate}
                disabled={cardsLocked}
                onChange={() => providers && selectCard(providers, detection, candidate)}
              />
              <span className="flex items-start justify-between gap-2">
                <span className="text-sm font-medium">{t.ai.providerLabels[candidate]}</span>
                {saved[candidate] && (
                  <span className="shrink-0 rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
                    {t.ai.savedPill}
                  </span>
                )}
              </span>
              <span className="text-xs text-muted-foreground">{candidate === "apple_fm" && detection?.runtime === "mac_app" ? t.ai.nativeAppleHelp : cardHelp(candidate)}</span>
              {saved[candidate]?.updatedAt && (
                <span className="text-xs text-muted-foreground">
                  {t.ai.savedBy(new Date(saved[candidate].updatedAt).toLocaleString(locale), saved[candidate].updatedBy)}
                </span>
              )}
              {/* A card on screen only because this server holds settings for it says which
                  case it is in, and that Remove is here to press (#474). */}
              {candidate === "apple_fm" && appleSavedOnly && (
                <span className="text-xs text-muted-foreground">{t.ai.appleCardSavedOnly}</span>
              )}
              {/* Some models answer an organization under zero data retention with 400 on
                  every request, so the card says so up front (Kyle, 2026-12-15). */}
              {candidate === "anthropic" && (
                <span className="text-xs text-muted-foreground">{t.ai.anthropicCardRetention}</span>
              )}
            </label>
          ))}
        </div>
        {/* Both lines are the Apple card's — how to set it up, which runtimes it does not
            reach — so they go with it, as #404 ruled, and with the reading that says this is
            the setup for it. Not with a card here only to be removed: setting it up is the
            one thing that card is not for, and its own sentence says so. */}
        {appleDefaultWorks && detection?.runtime !== "mac_app" && (
          <p className="flex flex-wrap gap-x-4 text-xs text-muted-foreground">
            <ExternalLink href={APPLE_FM_GUIDE_URL}>{t.ai.appleGuide}</ExternalLink>
            <span>{t.ai.otherRuntimes}</span>
          </p>
        )}
      </div>

      {appleShown && (
        <AppleRequirementsBlock
          reading={apple.reading}
          checking={apple.checking}
          canCheck={switchesOn && !cardsLocked && appleSaved !== undefined}
          onCheck={() => void apple.check()}
          locale={locale}
          automatic={automaticOffered}
        />
      )}

      <div className="grid gap-4 rounded-lg border bg-card p-4 md:grid-cols-2">
        <label className="space-y-1 text-sm"><span className="font-medium">{de ? "Dienstname für KI-Aktivität" : "Service label for AI Activity"}</span>
          <Input value={serviceLabel} maxLength={64} disabled={!canWrite || cardsLocked} placeholder={de ? "Automatischer Name" : "Automatic label"} onChange={event => { typed("serviceLabel"); setServiceLabel(event.target.value); }} />
          <span className="block text-xs text-muted-foreground">{de ? "Optionaler kurzer Name, keine URL. Neue Aufrufe erhalten diesen Namen; ältere behalten ihren bisherigen Namen." : "Optional short name, without a URL. New calls use this label; historical calls keep their recorded label."}</span>
        </label>
        {provider === "openai_compatible" && <label className="space-y-1 text-sm"><span className="block font-medium">{de ? "Art des Dienstes" : "Service type"}</span>
          <select className="rounded-md border bg-background p-2" value={serviceKind} disabled={!canWrite || cardsLocked} onChange={event => setServiceKind(event.target.value as typeof serviceKind)}>
            <option value="auto">{de ? "Automatisch" : "Automatic"}</option><option value="openai">OpenAI</option><option value="ollama">Ollama</option>
            <option value="compatible">{de ? "Anderer kompatibler Dienst" : "Another compatible service"}</option>
          </select><span className="block text-xs text-muted-foreground">{de ? "Ordnet zukünftige Aufrufe zu. Mit Ollama kann Erklären das aktive Kontextlimit eines festen Modells abfragen." : "Identifies the service in AI Activity. Choose Ollama to let Explain check the active context limit of a pinned model."}</span>
        </label>}
      </div>

      <div className="grid gap-4 rounded-lg border bg-card p-4 md:grid-cols-2">
        <label className="space-y-1 text-sm">
          <span className="font-medium">{t.ai.baseUrl}</span>
          <Input value={baseUrl} onChange={(e) => { typed("baseUrl"); clearModelListing(); editEndpoint(setBaseUrl, e.target.value); }} spellCheck={false} />
          {/* Why the field is empty, while it is: the evidence line above said the alias
              does not resolve, and this is what that costs the field. */}
          {noLocalDefault && baseUrl.trim() === "" && (
            <span className="block text-xs text-muted-foreground">{t.ai.baseUrlNoLocalDefault}</span>
          )}
        </label>
        <div className="space-y-1 text-sm">
          <div className="flex items-center justify-between gap-2">
            <label className="font-medium" htmlFor="ai-model">
              {t.ai.model}
            </label>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className={BUSY}
              disabled={!canLoadModels}
              aria-disabled={loadingModels || undefined}
              onClick={() => void handleLoadModels()}
            >
              {loadingModels ? t.ai.loadingModels : t.ai.loadModels}
            </Button>
          </div>
          {provider === "openai_compatible" && (
            <div className="space-y-2">
              <label>
                {de ? "Modellauswahl" : "Model selection"}{" "}
                <select
                  value={preferLoaded ? "loaded" : "pinned"}
                  onChange={(e) => setPreferLoaded(e.target.value === "loaded")}
                >
                  <option value="pinned">{de ? "Festes Modell" : "Pinned model"}</option>
                  <option value="loaded">
                    {de ? "Geladenes kompatibles Ollama-Modell bevorzugen" : "Prefer a loaded compatible Ollama model"}
                  </option>
                </select>
              </label>
              {ollamaPolicy && (
                <>
                  <label className="block">
                    {de ? "Reihenfolge (kommagetrennt)" : "Preference order (comma-separated)"}{" "}
                    <Input value={preferences} onChange={(e) => setPreferences(e.target.value)} />
                  </label>
                  <label className="block">
                    {de ? "Ersatzmodell (optional)" : "Fallback model (optional)"}{" "}
                    <Input value={fallback} onChange={(e) => setFallback(e.target.value)} />
                  </label>
                  <Button type="button" className={BUSY} disabled={!switchesOn || !model || !baseUrl} aria-disabled={previewBusy || undefined}
                    onClick={() => void handlePreview()}>
                    {previewBusy ? t.ai.loadingModels : de ? "Auswahl prüfen" : "Preview model selection"}
                  </Button>
                  <ActionResult result={previewed?.line ?? null} />
                  {previewed?.result && (
                    <div>
                      <p>
                        {de ? "Geladen" : "Loaded"} · {previewed.result.loaded.join(", ") || "—"}
                      </p>
                      <p>
                        {de ? "Installiert" : "Installed"} · {previewed.result.installed.join(", ") || "—"}
                      </p>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
          <Input
            id="ai-model"
            value={model}
            onChange={(e) => { typed("model"); editEndpoint(setModel, e.target.value); }}
            list={loaded ? undefined : "ai-models"}
            spellCheck={false}
          />
          {!loaded && <datalist id="ai-models">
            {suggestions.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>}
          {loaded && !loaded.error && loaded.models.length > 0 && (
            <label className="block space-y-1">
              <span>{t.ai.listedModels}</span>
              <select className="block w-full rounded border bg-background p-2" value={suggestions.includes(model) ? model : ""}
                onChange={event => { typed("model"); editEndpoint(setModel, event.target.value); }}>
                <option value="" disabled>{t.ai.chooseListedModel}</option>
                {loaded.models.map(m => <option key={m.id} value={m.id}>{m.id}</option>)}
              </select>
            </label>
          )}
          <ActionResult result={modelsResult} />
          {loaded && !loaded.error && loaded.models.length > 0 && <p className="text-xs text-muted-foreground">{t.ai.modelsListNote}</p>}
          {appleModelLine && <p className="text-xs text-destructive">{t.ai.appleModelOnly}</p>}
          {modelNotListed && <p className="text-xs text-muted-foreground">{t.ai.modelNotListed}</p>}
        </div>
        {provider !== "apple_fm" && (
          <label className="space-y-1 text-sm">
            <span className="font-medium">{t.ai.verifiedContext}</span>
            <Input type="number" min={1} max={2147483647} step={1} value={windowTokens} aria-invalid={!validWindow}
              disabled={!canWrite || cardsLocked} onChange={(e) => setWindowTokens(e.target.value)} />
            <span className="block text-xs text-muted-foreground">{t.ai.verifiedContextHelp}</span>
          </label>
        )}
        {entry && entry.key !== "none" && (
          <label className="space-y-1 text-sm">
            <span className="font-medium">
              {t.ai.apiKey} ({entry.key === "required" ? t.ai.apiKeyRequired : t.ai.apiKeyOptional})
            </span>
            <Input
              type="password"
              value={apiKey}
              onChange={(e) => {
                clearModelListing();
                changeKey(e.target.value);
              }}
              autoComplete="off"
            />
            {stored?.hasKey && <span className="block text-xs text-muted-foreground">{t.ai.keySaved}</span>}
          </label>
        )}
        {/* Not on the Apple card: fm serve refuses any reasoning effort on its system
            model, so a control there could only set up a call that fails. */}
        {takesReasoningEffort(provider) && (
          <label className="space-y-1 text-sm">
            <span className="font-medium">{t.ai.reasoningEffort}</span>
            <select
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm"
              value={reasoningEffort}
              onChange={(e) => setReasoningEffort(e.target.value)}
            >
              <option value="">{t.ai.reasoningDefault}</option>
              {providers?.reasoningEfforts.map((effort) => (
                <option key={effort} value={effort}>
                  {effort}
                </option>
              ))}
            </select>
            <span className="block text-xs text-muted-foreground">{t.ai.reasoningDefaultHelp}</span>
            {provider === "anthropic" && (
              <span className="block text-xs text-muted-foreground">{t.ai.anthropicEffortHelp}</span>
            )}
          </label>
        )}
        <label className="space-y-1 text-sm md:col-span-2">
          <span className="font-medium">{t.ai.prompt}</span>
          <textarea
            className="flex min-h-20 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            maxLength={4000}
          />
        </label>
        <div ref={buttons} tabIndex={-1} className="flex flex-wrap items-center gap-3 outline-none md:col-span-2">
          <Button className={BUSY} disabled={!canSend} aria-disabled={sending || undefined} onClick={() => void handleSend()}>
            {sending ? t.ai.sending : t.ai.send}
          </Button>
          <Button ref={saveButton} variant="outline" className={BUSY} disabled={!canSave} aria-disabled={savingConfig || appleMeasuring || undefined} onClick={() => void handleSave()}>
            {savingConfig && !confirmRemove ? t.ai.saving : t.ai.save}
          </Button>
          {stored &&
            (confirmRemove ? (
              <span ref={questionRow} className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-muted-foreground">
                  {t.ai.removeConfirm(t.ai.providerLabels[provider])}
                </span>
                <Button variant="destructive" size="sm" className={BUSY} aria-disabled={savingConfig || appleMeasuring || undefined} onClick={() => void handleRemove()}>
                  {savingConfig ? t.ai.removing : t.ai.remove}
                </Button>
                <Button ref={besideSave} variant="outline" size="sm" disabled={savingConfig} onClick={() => askRemove(false)}>
                  {t.ai.cancel}
                </Button>
              </span>
            ) : (
              <Button
                ref={besideSave}
                variant="outline"
                className={BUSY}
                disabled={!canRemove}
                aria-disabled={appleMeasuring || undefined}
                onClick={() => {
                  // It waits for a measurement too, and asks nothing meanwhile: what the page
                  // says of Remove is true of the first press as of the one after the question.
                  if (appleMeasuring) return;
                  removeAsked.current = true;
                  askRemove(true);
                }}
              >
                {t.ai.remove}
              </Button>
            ))}
        </div>
        <div className="-mt-2 space-y-1 md:col-span-2">
          <ActionResult result={configResult} />
          <ActionResult result={sendResult} />
        </div>
        {appleNear && <p className="text-sm text-muted-foreground md:col-span-2">{appleNear}</p>}
        {!sendReady && !sending && <p className="text-xs text-muted-foreground md:col-span-2">{t.ai.sendBlocked}</p>}
        {appleSendLine && !sending && !apple.checking && <p className="text-xs text-muted-foreground md:col-span-2">{appleSendLine}</p>}
        {!canSave && <p className="text-xs text-muted-foreground md:col-span-2">{cardComplete ? t.ai.saveBlockedUnread : t.ai.saveBlocked}</p>}
      </div>

      {result && (
        <div className="space-y-3 rounded-lg border bg-card p-4">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="font-semibold">{t.ai.resultHeading}</h2>
            <span
              className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                result.outcome === "answered" ? "bg-primary/10 text-primary" : "bg-destructive/10 text-destructive"
              }`}
            >
              {t.ai.outcome[result.outcome]}
            </span>
          </div>
          {result.outcome === "budget_exhausted_thinking" && (
            <p className="text-sm text-muted-foreground">
              {result.wire === "anthropic_messages" ? t.ai.anthropicBudgetHelp : t.ai.budgetExhaustedHelp}
            </p>
          )}
          {result.outcome === "refused" && <p className="text-sm text-muted-foreground">{t.ai.refusedHelp}</p>}
          {result.outcome === "context_window_exceeded" && (
            <p className="text-sm text-muted-foreground">{t.ai.contextWindowHelp}</p>
          )}
          {result.error && (
            <p className="text-sm text-destructive">
              {errorLine(result.error)}
            </p>
          )}
          {result.content && <pre className="whitespace-pre-wrap font-sans text-sm">{result.content}</pre>}
          {result.reasoning && (
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground">{t.ai.reasoning}</summary>
              <pre className="mt-2 whitespace-pre-wrap font-sans text-xs text-muted-foreground">{result.reasoning}</pre>
            </details>
          )}
          <p className="text-xs text-muted-foreground">
            {t.ai.destination}: {result.destination}
            {result.model ? ` · ${t.ai.model}: ${result.model}` : ""}
            {` · ${t.ai.latency}: ${result.latencyMs} ms`}
            {result.completionTokens !== null ? ` · ${t.ai.tokens}: ${result.completionTokens}` : ""}
            {result.finishReason ? ` · ${t.ai.finish}: ${result.finishReason}` : ""}
          </p>
        </div>
      )}
    </section>
  );
}

/** The page belongs to the session it was opened in. When another account or organization takes
 *  the session over, it gets a page of its own: nothing the first one typed, was shown or had
 *  begun here, such as a Save that waits to measure the Apple card, carries over to it. */
export function AISettingsPage() {
  const user = useAuthStore((state) => state.user);
  return <AISettings key={`${user?.tenant?.id}:${user?.id}`} />;
}
