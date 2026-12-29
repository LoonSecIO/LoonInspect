import { previewSelection, type Selection } from "./api";
import { conflictText } from "./configConcurrency";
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
import { useHasPermission } from "@/features/auth/store";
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
import { ApiError } from "@/config/api";
import { ExternalLink } from "@/components/ui/external-link";
import { handFocus } from "@/lib/handFocus";
import { APPLE_FM_GUIDE_URL } from "@/features/support/links";
import { useLocale, type Locale } from "@/i18n/LocaleContext";

const AI_FLAG = "ai_features";
const BUILTIN_APPLE = "apple-fm://system";
// Match the backend's saved and tested base URL, without changing its origin or path.
const cardUrl = (url: string) => url.trim().replace(/\/+$/, "");

/** The page's three parts a link can open on (#1248), in page order. Each id is on that part's heading, whose scroll
 *  margin is the pinned header's height as measured. */
const PARTS = ["inventory-summaries", "explain-this", "ai-endpoint"] as const;
/** How long a link's part is held in place while the page fills in. */
const SETTLE_MS = 5000;

/**
 * The saved Apple card's three requirements (#1185), read while the card is on screen and again
 * whenever what is saved for it changes (`stamp`; `stampNow` is the same thing for code that runs
 * after an await, read from where the page keeps a Save the moment it lands, not from the last
 * render). `check` asks the server to measure the window.
 * One measurement is out at a time: a press while one is out sends nothing (#1326). And nothing
 * saves or removes the card while one is out, nor is one started while a Save is in flight: the
 * page holds its Save and Remove for the first and Check requirements for the second, so on this
 * page there is no order of the two to get wrong. A card saved elsewhere while a check is out is
 * not this page's to prevent: the answer is then shown as before, and no verdict is said for it.
 * `settle` is what Save calls before it lets go of the page: it reads, and starts a measurement
 * only when the window has no measurement for the card as it now stands and `mayMeasure` held
 * when Save was pressed and still holds, so a Save that changed nothing about the endpoint sends
 * fm serve nothing, and neither does one whose consent came or went meanwhile. A failure replaces
 * the last verdict; nothing reads as met after one. A check's answer is the card as the server
 * held it when the check ended, so it is newer than any read that started while the check ran,
 * and such a read does not put back what it found. The press then has its answer, and the
 * reading says so (`checked`) until the card is next saved or a later read replaces what the
 * check found, as when the card is left and shown again.
 */
function useAppleRequirements(shown: boolean, stamp: string, stampNow: () => string, mayMeasure: boolean, locale: Locale) {
  const copy = appleRequirementsCopy(locale);
  const [reading, setReading] = useState<AppleReading>(null);
  const [checking, setChecking] = useState(false);
  // The saved card, by its stamp, that the last press of Check requirements was answered for.
  const [answeredFor, setAnsweredFor] = useState<string | null>(null);
  // Only the newest answer lands: a slow first read must not put back what a newer one replaced.
  const asks = useRef(0);
  // The measurement that is out. While it runs, a read's answer is older than the check's will
  // be, so it does not land.
  const checkRunning = useRef<Promise<void> | null>(null);
  // The switches as they stand, for code that runs after an await.
  const allowed = useRef(mayMeasure);
  useLayoutEffect(() => {
    allowed.current = mayMeasure;
  });

  function land(lands: boolean, body: unknown, fallback: string): AppleRequirements | null {
    const requirements = isAppleRequirements(body) ? body : null;
    if (lands) setReading(requirements ? { requirements } : { failure: fallback });
    return requirements;
  }

  function fail(lands: boolean, error: unknown, fallback: string) {
    if (lands) setReading({ failure: error instanceof ApiError && error.detail ? error.detail : fallback });
    return null;
  }

  function read(): Promise<AppleRequirements | null> {
    const ask = ++asks.current;
    // What a read shows is no press's answer. So the mark of the last press goes when one lands:
    // its verdict, and a failure's retry, are said of a check's own answer and nothing else.
    const newest = () => {
      const shown = ask === asks.current && !checkRunning.current;
      if (shown) setAnsweredFor(null);
      return shown;
    };
    return getAppleRequirements().then(
      (body) => land(newest(), body, copy.loadFailed),
      (error: unknown) => fail(newest(), error, copy.loadFailed)
    );
  }

  /** One measurement, and its answer on the page. */
  async function measure(): Promise<void> {
    const asked = stampNow();
    setChecking(true);
    setAnsweredFor(null);
    let answer: () => void;
    try {
      const body = await checkAppleRequirements();
      answer = () => void land(true, body, copy.checkFailed);
    } catch (error) {
      answer = () => void fail(true, error, copy.checkFailed);
    }
    checkRunning.current = null;
    // A read still in flight was asked before this answer was made, so it is the older one.
    asks.current += 1;
    answer();
    setChecking(false);
    // The answer is shown, as it always was. It is said as this press's answer only when the
    // saved card is the one the page held when the check began: the card can be saved elsewhere
    // meanwhile, and the page must not say one card's verdict of another.
    if (asked === stampNow()) setAnsweredFor(asked);
  }

  function check(): Promise<void> {
    checkRunning.current ??= measure();
    return checkRunning.current;
  }

  /** Returns once it is settled whether the saved card is measured, with that measurement begun:
   *  not when it ends, which can be a minute later. `mayCheck` is whether the switches allowed a
   *  measurement when Save was pressed; they must allow it now as well. */
  async function settle(mayCheck: boolean): Promise<void> {
    const now = await read();
    const unmeasured = now?.saved && now.checks.some((entry) => entry.code === "window_not_measured");
    if (mayCheck && allowed.current && unmeasured) void check();
  }

  useEffect(() => {
    if (shown) void read();
    // The read follows the card on screen and what is saved for it; `read` is new each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, stamp]);

  const met = reading !== null && "requirements" in reading && reading.requirements.met;
  const checked = answeredFor !== null && answeredFor === stamp;
  return { reading: reading && { ...reading, checked }, met, checking, check, settle };
}

/** A call's failure as one line. A refusal by the service already starts with its status, so nothing is put before it. */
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

function endpointReach(entry: ProviderEntry | undefined, seen: DetectionReading, saved: SavedConfig | undefined, base: string) {
  if (seen?.runtime === "mac_app" && saved?.baseUrl === base) {
    return saved.hostReach ?? (saved.provider === "anthropic" ? "custom" : "docker_desktop");
  }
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
export function AISettingsPage() {
  const { t, locale } = useLocale();
  function errorLine(error: TestError) {
    if (error.status !== null || (error.kind !== "timeout" && error.kind !== "unreachable")) return error.message;
    // A timeout can occur while waiting for a local slot. Keep the server's
    // specific diagnosis without attributing every failure to the provider.
    const summary = error.kind === "timeout" ? t.ai.requestTimedOut : t.ai.requestFailed;
    const detail = error.message.trim();
    if (!detail || detail === summary) return summary;
    const sentence = detail[0].toUpperCase() + detail.slice(1);
    return summary + " " + sentence + (/[.!?]$/.test(sentence) ? "" : ".");
  }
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
  const [serveUrl, setServeUrl] = useState("");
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
  const [askApproval, setAskApproval] = useState<string | null>(null);
  const askPair = JSON.stringify([cardUrl(baseUrl), model]);
  const isRouter = provider === "openai_compatible" && baseUrl.trim().startsWith("https://") && !ollamaPolicy;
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
  const [sentDraft, setSentDraft] = useState(false);
  const [consentResult, setConsentResult] = useState<Result | null>(null);
  const [consentBusy, setConsentBusy] = useState(false);

  const [saved, setSaved] = useState<SavedByProvider>({});
  // The status, or the sentence for why it could not be read — one value, so a line that
  // was true before a Remove can never sit beside the failure to re-read it.
  const [statusReading, setStatusReading] = useState<StatusReading>(null);
  const [savingConfig, setSavingConfig] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  // Background reads can refresh the Saved pill without replacing the draft. Only a fill or our
  // own successful write may advance the revision used by that draft.
  const [draftRevision, setDraftRevision] = useState<string | null>();
  const [reloadingCard, setReloadingCard] = useState(false);
  // A conflict and its reload action belong to the same card. A late opening read can fill
  // that card after a Remove, and a consent read can move the page off it altogether.
  const [configResult, setConfigResult] = useState<(Result & { conflict?: boolean }) | null>(null);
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
  const appleStamp = (card: SavedConfig | undefined) => (card ? [card.baseUrl, card.model, card.hostReach, card.updatedAt].join(" ") : "");
  const appleShown = providers !== null && provider === "apple_fm" && offeredProviders(detection, saved).includes("apple_fm");
  const apple = useAppleRequirements(
    appleShown,
    appleStamp(appleSaved),
    () => appleStamp(savedLatest.current.apple_fm),
    canWrite && flagOn && consent === true,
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

  function keepSaved(next: SavedByProvider) {
    savedLatest.current = next;
    setSaved(next);
  }

  // The two reads the Prompt bar added. Loaded apart from the page's own four, so that
  // either failing costs its own line and not the page: in one Promise.all with them, a
  // failed read of the saved cards blanked the test box, the switches and the detection.
  // Both settle rather than throw; a caller never has to catch them. A body that is not
  // the shape the read promises is an answer that could not be read, never an empty list.
  function readSaved(): Promise<SavedByProvider | null> {
    const read = ++savedReads.current;
    return listConfigs().then(
      (body: unknown) => {
        const configs = savedConfigsOf(body);
        const savedNow = configs ? byProvider(configs) : null;
        if (read === savedReads.current) {
          if (savedNow) {
            keepSaved(savedNow);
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
        if (read === savedReads.current) setConfigsError(t.ai.configsLoadFailed(failureReason(error, t.changes.prompt)));
        return null;
      }
    );
  }

  function readPromptStatus(): Promise<void> {
    const read = ++statusReads.current;
    const failed = (error: unknown): StatusReading => ({
      failure: t.ai.promptStatusLoadFailed(failureReason(error, t.changes.prompt))
    });
    return getPromptStatus().then(
      (status: unknown) => {
        if (read === statusReads.current) setStatusReading(isPromptStatus(status) ? { status } : failed(null));
      },
      (error: unknown) => {
        if (read === statusReads.current) setStatusReading(failed(error));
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
    setDraftRevision(kept?.updatedAt ?? null);
    if (next !== providerLatest.current) setConfigResult(line => line?.conflict ? null : line);
    const defaults = providerDefaults(entry, seen);
    clearModelListing();
    providerLatest.current = next;
    setProvider(next);
    setBaseUrl(kept?.baseUrl ?? defaults.baseUrl);
    setServeUrl("");
    setModel(kept?.model ?? defaults.model);
    const reach = endpointReach(entry, seen, kept, kept?.baseUrl ?? defaults.baseUrl);
    const window = kept?.verifiedWindow;
    setWindowTokens(window && (kept.hostReach ?? reach) === reach && (window.hostReach ?? reach) === reach ? String(window.tokens) : "");
    setServiceLabel(kept?.serviceLabel ?? "");
    setServiceKind(kept?.serviceKind ?? "auto");
    setAskApproval(kept?.allowAsk ? JSON.stringify([cardUrl(kept.baseUrl), kept.model]) : null);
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
    setConfirmRemove(false);
  }

  // After a save or a consent change: what is saved, and whether the Prompt bar now
  // shows. Each read reports its own failure. (A removal re-reads in `handleRemove`.)
  // That read can also be where this page first learns another admin removed a card — this
  // one's, if it was on the row only because that card was saved — so the page follows it.
  async function reloadSaved() {
    await Promise.all([readSaved(), readPromptStatus()]);
    followOffer();
  }

  function editEndpoint(setField: (value: string) => void, value: string) {
    setField(value);
    setWindowTokens("");
  }

  function reportConflict(error: unknown) {
    const message = conflictText(error, locale);
    if (!message) return false;
    if (providerLatest.current === provider) setConfigResult({ ...failed(message), conflict: true });
    return true;
  }

  async function reloadCard() {
    if (!providers || savingConfig) return;
    setSavingConfig(true);
    setReloadingCard(true);
    try {
      const latest = await readSaved();
      if (!latest || latest !== savedLatest.current) return;
      followOffer();
      selectCard(providers, detectionLatest.current, providerLatest.current);
      setConfigResult(came(de ? "Karte neu geladen." : "Card reloaded."));
      saveButton.current?.focus();
    } finally {
      setReloadingCard(false);
      setSavingConfig(false);
    }
  }

  async function handleSave() {
    if (!providers || !cardsRead || savingConfig || appleMeasuring) return;
    const entry = providers.entries.find((e) => e.provider === provider);
    setSavingConfig(true);
    setConfigResult(null);
    let appleSavedNow = false;
    try {
      const hostReach = endpointReach(entry, detection, saved[provider], baseUrl);
      const config = await saveConfig(provider, {
        expectedUpdatedAt: draftRevision ?? null,
        verifiedWindow: windowTokens && provider !== "apple_fm" ? { baseUrl, model, hostReach, tokens: Number(windowTokens) } : null,
        serviceLabel,
        ...(provider === "openai_compatible" ? { serviceKind } : {}),
        ...(isRouter && askApproval === askPair ? { allowAsk: true } : {}),
        ollamaPolicy,
        hostReach,
        baseUrl,
        model,
        // Left out on the Apple card, which takes none (`effortToSend`).
        reasoningEffort: effortToSend(provider, reasoningEffort),
        // Blank keeps the stored key; the server never sends it back to compare.
        apiKey: apiKey.trim() ? apiKey.trim() : null
      });
      setDraftRevision(config.updatedAt);
      keepSaved({ ...savedLatest.current, [provider]: config });
      // The key lives on the server now, encrypted; the page stops holding it.
      if (apiKey) clearModelListing();
      changeKey("");
      setConfigResult(came(t.ai.savedNotice));
      appleSavedNow = provider === "apple_fm";
      await reloadSaved();
    } catch (error) {
      if (reportConflict(error)) {
        setSavingConfig(false);
        return;
      }
      // reloadSaved() reports its own failures, so this catch is the save's.
      setConfigResult(failed(error instanceof ApiError && error.detail ? error.detail : t.ai.configSaveFailed));
    }
    try {
      // The Save sent fm serve nothing. The window is measured for the card as it now stands,
      // when it has no measurement and the flag and the consent allow a call; the button does the
      // same on request. Whether it is measured is settled before the Save lets go of the page,
      // and the measurement has begun by then, so the page is never between the two: Check
      // requirements waits for the Save, and Save for the measurement, which can take a minute.
      if (appleSavedNow) await apple.settle(canWrite && flagOn && consent === true);
    } finally {
      setSavingConfig(false);
    }
  }

  // The transitions live in savedState.ts, where the test lane holds them to the rule:
  // the page follows the server's latest known truth.
  async function handleRemove() {
    if (savingConfig || appleMeasuring) return;
    const target = provider;
    // Remove can be offered while the opening provider read is still pending.
    const revision = draftRevision === undefined ? saved[target]?.updatedAt : draftRevision;
    if (!revision) {
      holdPlace("beside");
      setConfirmRemove(false);
      const message = de
        ? "Die gespeicherte Karte fehlt in Ihrem Entwurf. Kopieren Sie Ihre Änderungen und laden Sie die Karte neu."
        : "Your draft did not include this saved card. Copy your changes and reload the card.";
      setConfigResult({ ...failed(message), conflict: true });
      return;
    }
    setSavingConfig(true);
    setConfigResult(null);
    try {
      let answer: RemoveAnswer;
      try {
        await deleteConfig(target, revision);
        answer = REMOVED;
      } catch (error) {
        if (reportConflict(error)) {
          holdPlace("beside");
          return;
        }
        answer = removeAnswer(error, t.ai.configRemoveFailed);
      }
      if (answer.kind !== "failed") setDraftRevision(null);
      holdPlace(answer.kind === "failed" ? "beside" : "save");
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
      setConfirmRemove(false);
      setSavingConfig(false);
    }
  }

  const stored = saved[provider];
  // A background read can update the Saved pill without replacing the draft.
  const savedKey = stored?.hasKey && cardUrl(stored.baseUrl) === cardUrl(baseUrl) && !apiKey.trim() && provider !== "apple_fm"
    && (!ollamaPolicy || stored.ollamaPolicy)
    ? draftRevision : null;
  const testCredentials = savedKey
    ? { savedKeyUpdatedAt: savedKey, hostReach: stored?.hostReach ?? undefined }
    : { apiKey: apiKey.trim() || undefined };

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
        ...testCredentials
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
      const found = await previewSelection({
        provider, baseUrl, model, ollamaPolicy,
        hostReach: endpointReach(providers?.entries.find(e => e.provider === provider), detection, stored, baseUrl),
        ...testCredentials
      });
      const text = `${found.model ? `${found.model} · ` : ""}${previewReason(found.reason, de)}.`;
      land({ result: found, line: (found.reason === "discovery_failed" ? failed : came)(text) });
    } catch (e) {
      land({ line: failed(e instanceof Error ? e.message : String(e)) });
    } finally {
      setPreviewing((out) => (out === identity ? null : out));
    }
  }

  function capped(reply: TestResponse) {
    return reply.finishReason === "length" && reply.outcome !== "budget_exhausted_thinking";
  }
  const cappedLabel = de ? "Antwortlimit erreicht" : "Reply limit reached";

  async function handleSend() {
    if (!providers || sending) return;
    const entry = providers.entries.find((e) => e.provider === provider);
    const send = ++sends.current;
    // The operator can edit or save while waiting for the answer.
    setSentDraft(!stored || testSettingsChanged);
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
        ...testCredentials,
        prompt,
        reasoningEffort: effortToSend(provider, reasoningEffort)
      });
      if (send !== sends.current) return;
      setResult(response);
      const describe = response.outcome === "answered" && !capped(response) ? came : failed;
      setSendResult(describe(t.ai.resultBelow(capped(response) ? cappedLabel : t.ai.outcome[response.outcome])));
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
  // A database restored into a container must still have an editable fm serve address.
  const builtIn = provider === "apple_fm" && detection?.runtime === "mac_app" && baseUrl === BUILTIN_APPLE;
  const modeChanged = provider === "apple_fm" && builtIn !== ((appleSaved?.baseUrl ?? entry?.baseUrl) === BUILTIN_APPLE);
  const appleUnmet = provider === "apple_fm" && (!apple.met || modeChanged);
  // Everything Send needs except Apple's requirements, which have their own sentence beside it.
  const loadBlock = !canWrite ? t.ai.needsWrite
    : !flagOn ? t.ai.needsFlag
    : consent === null ? t.ai.consentUnknown
    : !consent ? t.ai.needsConsent
    : !baseUrl.trim() ? t.ai.needsUrl : null;
  const previewBlock = loadBlock ?? (!model.trim() ? t.ai.needsModel : null);
  const sendBlock = previewBlock ?? (ollamaPolicy && !previewed?.result?.model ? t.ai.needsPreview
    : !prompt.trim() ? t.ai.sendBlocked : null);
  const canSend = !sendBlock && !appleUnmet;
  // Beside Save and Send, what the Requirements block further up is doing or has just found
  // (#1326): a Save can start a measurement that takes a minute, and the person who pressed it
  // is looking here. Plain text, because the block's own status region and alerts announce it.
  const appleCopy = appleRequirementsCopy(locale, builtIn);
  const appleNear = !appleShown || modeChanged
    ? null
    : apple.checking
      ? appleCopy.nearMeasuring
      : !apple.reading?.checked
        ? null
        : "failure" in apple.reading || apple.reading.requirements.measurementError
          ? appleCopy.nearNotMeasured
          : apple.reading.requirements.met
            ? appleCopy.nearMet
            : appleCopy.nearUnmet;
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
  const validWindow = !windowTokens || (
    /^[0-9]+$/.test(windowTokens) && Number(windowTokens) > 0 && Number(windowTokens) <= 2147483647
  );
  // Compare the fields that Save would write. An empty key keeps the stored secret.
  // The test prompt and Apple's measured window are not editable card settings.
  const policy = stored?.ollamaPolicy;
  const testSettingsChanged = !!stored && (
    cardUrl(baseUrl) !== cardUrl(stored.baseUrl) ||
    model.trim() !== stored.model.trim() || !!apiKey.trim() ||
    reasoningEffort !== cardEffort(provider, stored, null) ||
    !!ollamaPolicy !== !!policy ||
    (ollamaPolicy?.fallback ?? null) !== (policy?.fallback ?? null) ||
    JSON.stringify(ollamaPolicy?.preferences ?? []) !== JSON.stringify(policy?.preferences ?? [])
  );
  // Save also stores these fields, but Send does not transmit them.
  const changed = !!stored && (
    testSettingsChanged ||
    (isRouter && askApproval === askPair) !== !!stored.allowAsk ||
    serviceLabel.trim() !== (stored.serviceLabel ?? "").trim() ||
    (provider === "openai_compatible" && serviceKind !== (stored.serviceKind ?? "auto")) ||
    (provider !== "apple_fm" && (!validWindow ||
      (windowTokens ? Number(windowTokens) : null) !== (stored.verifiedWindow?.tokens ?? null)))
  );
  const cardComplete = validWindow && canWrite && flagOn && baseUrl.trim() !== "" && model.trim() !== "";
  const canSave = cardsRead && cardComplete;
  const canRemove = canWrite && !savingConfig && Boolean(stored?.updatedAt);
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

  function askRemove(asking: boolean) {
    holdPlace("beside");
    setConfirmRemove(asking);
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
              <span className="flex flex-wrap items-start justify-between gap-2">
                <span className="text-sm font-medium">{t.ai.providerLabels[candidate]}</span>
                {saved[candidate] && (
                  <span className="shrink-0 rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
                    {candidate === provider && changed ? t.ai.unsavedPill : t.ai.savedPill}
                  </span>
                )}
              </span>
              <span className="text-xs text-muted-foreground">{candidate === "apple_fm" && detection?.runtime === "mac_app" ? t.ai.nativeAppleHelp : cardHelp(candidate)}</span>
              {/* A newer server revision still identifies the other administrator's save. */}
              {saved[candidate]?.updatedAt && !(candidate === provider && changed && draftRevision === stored?.updatedAt) && (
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

      {appleShown && detection?.runtime === "mac_app" && (
        <fieldset className="space-y-2 rounded-lg border bg-card p-4 text-sm" disabled={!canWrite || cardsLocked || appleMeasuring}>
          <legend className="px-1 font-medium">{de ? "Verbindung zu Apple Foundation Models" : "Apple Foundation Models connection"}</legend>
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            <label className="flex items-center gap-2">
              <input type="radio" name="apple-mode" checked={builtIn} onChange={() => {
                setServeUrl(baseUrl);
                clearModelListing();
                editEndpoint(setBaseUrl, BUILTIN_APPLE);
                setModel("system");
              }} />
              {de ? "Integriert" : "Built-in"}
            </label>
            <label className="flex items-center gap-2">
              <input type="radio" name="apple-mode" checked={!builtIn} onChange={() => {
                clearModelListing();
                editEndpoint(setBaseUrl, serveUrl || "http://127.0.0.1:1976/v1");
              }} />
              fm serve
            </label>
          </div>
          <p className="text-muted-foreground">{builtIn
            ? de ? "Das Modell system läuft direkt auf diesem Mac. Kein Server erforderlich." : "Use the system model directly on this Mac. No server required."
            : de ? "Starten Sie fm serve in diesem Benutzerkonto. Prüfen Sie die Basis-URL unten." : "Start fm serve in this macOS account and check the base URL below."}</p>
        </fieldset>
      )}
      {appleShown && !builtIn && baseUrl === BUILTIN_APPLE && (
        <p role="status" className="text-sm">{de
          ? "Für das integrierte Modell ist die Mac-App erforderlich. Tragen Sie die Basis-URL von fm serve ein und speichern Sie die Verbindung."
          : "The built-in model requires the Mac app. Enter the fm serve base URL below and save the connection."}</p>
      )}
      {appleShown && modeChanged && (builtIn || baseUrl !== BUILTIN_APPLE) && (
        <p role="status" className="text-sm">{de ? "Speichern Sie die Verbindung, um ihre Voraussetzungen zu prüfen." : "Save this connection to check its requirements."}</p>
      )}
      {appleShown && !modeChanged && (
        <AppleRequirementsBlock
          builtIn={builtIn}
          reading={apple.reading}
          checking={apple.checking}
          canCheck={switchesOn && !cardsLocked}
          onCheck={() => void apple.check()}
          locale={locale}
          automatic={automaticOffered}
        />
      )}

      <div className="grid min-w-0 grid-cols-1 gap-4 rounded-lg border bg-card p-4 md:grid-cols-2">
        <label className="space-y-1 text-sm"><span className="font-medium">{de ? "Dienstname für KI-Aktivität" : "Service label for AI Activity"}</span>
          <Input value={serviceLabel} maxLength={64} disabled={!canWrite || cardsLocked} placeholder={de ? "Automatischer Name" : "Automatic label"} onChange={event => setServiceLabel(event.target.value)} />
          <span className="block text-xs text-muted-foreground">{de ? "Optionaler kurzer Name, keine URL. Neue Aufrufe erhalten diesen Namen; ältere behalten ihren bisherigen Namen." : "Optional short name, without a URL. New calls use this label; historical calls keep their recorded label."}</span>
        </label>
        {provider === "openai_compatible" && <label className="space-y-1 text-sm"><span className="block font-medium">{de ? "Art des Dienstes" : "Service type"}</span>
          <select className="block w-full min-w-0 rounded-md border bg-background p-2" value={serviceKind} disabled={!canWrite || cardsLocked} onChange={event => setServiceKind(event.target.value as typeof serviceKind)}>
            <option value="auto">{de ? "Automatisch" : "Automatic"}</option><option value="openai">OpenAI</option><option value="ollama">Ollama</option>
            <option value="compatible">{de ? "Anderer kompatibler Dienst" : "Another compatible service"}</option>
          </select><span className="block text-xs text-muted-foreground">{de ? "Ordnet zukünftige Aufrufe zu. Mit Ollama kann Erklären das aktive Kontextlimit eines festen Modells abfragen." : "Identifies the service in AI Activity. Choose Ollama to let Explain check the active context limit of a pinned model."}</span>
        </label>}
      </div>

      <div className="grid min-w-0 grid-cols-1 gap-4 rounded-lg border bg-card p-4 md:grid-cols-2">
        {builtIn ? (
          <div className="space-y-1 text-sm">
            <p className="font-medium">{de ? "Verbindung" : "Connection"}</p>
            <p className="text-muted-foreground">{de ? "Apple Foundation Models auf diesem Mac" : "Apple Foundation Models on this Mac"}</p>
          </div>
        ) : <label className="space-y-1 text-sm">
          <span className="font-medium">{t.ai.baseUrl}</span>
          <Input value={baseUrl} disabled={reloadingCard} onChange={(e) => { clearModelListing(); editEndpoint(setBaseUrl, e.target.value); }} spellCheck={false} />
          {/* Why the field is empty, while it is: the evidence line above said the alias
              does not resolve, and this is what that costs the field. */}
          {noLocalDefault && baseUrl.trim() === "" && (
            <span className="block text-xs text-muted-foreground">{t.ai.baseUrlNoLocalDefault}</span>
          )}
        </label>}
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
              disabled={!!loadBlock}
              aria-describedby={loadBlock ? "ai-load-block" : undefined}
              aria-disabled={loadingModels || undefined}
              onClick={() => void handleLoadModels()}
            >
              {loadingModels ? t.ai.loadingModels : t.ai.loadModels}
            </Button>
          </div>
          {loadBlock && <p id="ai-load-block" className="text-xs text-muted-foreground">{loadBlock}</p>}
          {provider === "openai_compatible" && (
            <div className="space-y-2">
              <label>
                {de ? "Modellauswahl" : "Model selection"}{" "}
                <select className="block w-full min-w-0 max-w-full rounded-md border bg-background p-2"
                  disabled={reloadingCard} value={preferLoaded ? "loaded" : "pinned"}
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
                    <Input disabled={reloadingCard} value={preferences} onChange={(e) => setPreferences(e.target.value)} />
                  </label>
                  <label className="block">
                    {de ? "Ersatzmodell (optional)" : "Fallback model (optional)"}{" "}
                    <Input disabled={reloadingCard} value={fallback} onChange={(e) => setFallback(e.target.value)} />
                  </label>
                  <Button type="button" className={BUSY} disabled={!!previewBlock}
                    aria-describedby={previewBlock ? "ai-preview-block" : undefined} aria-disabled={previewBusy || undefined}
                    onClick={() => void handlePreview()}>
                    {previewBusy ? t.ai.loadingModels : de ? "Auswahl prüfen" : "Preview model selection"}
                  </Button>
                  {previewBlock && <p id="ai-preview-block" className="text-xs text-muted-foreground">{previewBlock}</p>}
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
            readOnly={builtIn}
            disabled={reloadingCard} value={model}
            onChange={(e) => editEndpoint(setModel, e.target.value)}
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
              <select disabled={reloadingCard} className="block w-full rounded border bg-background p-2" value={suggestions.includes(model) ? model : ""}
                onChange={event => editEndpoint(setModel, event.target.value)}>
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
            <Input type="number" min={1} max={2147483647} step={1} value={windowTokens} aria-invalid={!validWindow} aria-describedby={!validWindow ? "ai-save-block" : undefined}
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
              disabled={reloadingCard} value={apiKey}
              onChange={(e) => {
                clearModelListing();
                changeKey(e.target.value);
              }}
              autoComplete="off"
            />
            {stored?.hasKey && <span className="block text-xs text-muted-foreground">{t.ai.keySaved}</span>}
          </label>
        )}
        {isRouter && (
          <div className="min-w-0 space-y-2 rounded-md border p-3 text-sm md:col-span-2">
            <label className="flex items-center gap-2 font-medium">
              <input type="checkbox" checked={askApproval === askPair} disabled={!canWrite || cardsLocked || (askApproval !== askPair && (!model.trim() || !(savedKey || apiKey.trim())))}
                onChange={event => setAskApproval(event.target.checked ? askPair : null)} />
              {de ? "Diesen HTTPS-Router für Fragen zulassen" : "Allow Ask to use this HTTPS router"}
            </label>
            <p className="break-all font-mono text-xs">{baseUrl} · {model}</p>
            <p className="text-muted-foreground">{de
              ? "API-Schlüssel eintragen oder den gespeicherten verwenden. Nach dem Speichern erhält dieses Modell die Frage und die erlaubten Werkzeugergebnisse. Der Router kann diese Daten weiterleiten. Das Modell muss Werkzeugaufrufe unterstützen."
              : "Enter an API key or use the saved key. Once saved, this model receives the question and permitted tool results. The router may forward this data. Choose a model that supports tool calls."}</p>
            <details><summary className="cursor-pointer">{de ? "Mögliche Datenfelder" : "Fields Ask can send"}</summary>
              <p className="mt-1 text-xs">{providers?.askFields?.join(" · ")}</p>
            </details>
          </div>
        )}
        {/* Not on the Apple card: fm serve refuses any reasoning effort on its system
            model, so a control there could only set up a call that fails. */}
        {takesReasoningEffort(provider) && (
          <label className="space-y-1 text-sm">
            <span className="font-medium">{t.ai.reasoningEffort}</span>
            <select
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm"
              disabled={reloadingCard} value={reasoningEffort}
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
          <Button className={BUSY} disabled={!canSend} aria-describedby={sendBlock && !sending ? "ai-send-block" : undefined} aria-disabled={sending || undefined} onClick={() => void handleSend()}>
            {sending ? t.ai.sending : savedKey ? de ? "Mit gespeichertem Schlüssel testen" : "Test with saved key" : t.ai.send}
          </Button>
          <Button ref={saveButton} variant="outline" className={BUSY} disabled={!canSave} aria-describedby={!canSave ? "ai-save-block" : undefined} aria-disabled={savingConfig || appleMeasuring || undefined} onClick={() => void handleSave()}>
            {savingConfig && !confirmRemove ? t.ai.saving : t.ai.save}
          </Button>
          {stored &&
            (confirmRemove ? (
              <span className="flex flex-wrap items-center gap-2">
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
          {configResult?.conflict && (
            <Button variant="outline" className={BUSY} aria-disabled={cardsLocked || undefined} onClick={() => void reloadCard()}>
              {de ? "Karte neu laden und Entwurf verwerfen" : "Reload card and discard draft"}
            </Button>
          )}
          <ActionResult result={sendResult} />
          {sendResult && sentDraft && <p role="status" className="text-sm">{t.ai.testedDraft}</p>}
        </div>
        {appleNear && <p className="text-sm text-muted-foreground md:col-span-2">{appleNear}</p>}
        {sendBlock && !sending && <p id="ai-send-block" className="text-xs text-muted-foreground md:col-span-2">{sendBlock}</p>}
        {appleUnmet && !sending && !apple.checking && (
          <p className="text-xs text-muted-foreground md:col-span-2">{appleCopy.sendBlocked}</p>
        )}
        {!canSave && <p id="ai-save-block" className="text-xs text-muted-foreground md:col-span-2">
          {!validWindow ? t.ai.invalidLimit : cardComplete ? t.ai.saveBlockedUnread : t.ai.saveBlocked}
        </p>}
      </div>

      {result && (
        <div className="space-y-3 rounded-lg border bg-card p-4">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="font-semibold">{t.ai.resultHeading}</h2>
            <span
              className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                result.outcome === "answered" && !capped(result) ? "bg-primary/10 text-primary" : "bg-destructive/10 text-destructive"
              }`}
            >
              {capped(result) ? cappedLabel : t.ai.outcome[result.outcome]}
            </span>
          </div>
          {capped(result) && (
            <p className="text-sm text-muted-foreground">{de
              ? "Die Antwort hat das Tokenlimit erreicht und kann unvollständig sein. Bitten Sie um eine kürzere Antwort."
              : "The reply reached its token limit and may be incomplete. Ask for a shorter answer."}</p>
          )}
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
