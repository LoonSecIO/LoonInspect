// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "@/config/api";
import { LocaleProvider, useLocale, type Locale } from "@/i18n/LocaleContext";
import { DeviceScopeBuilder } from "./DeviceScopeBuilder";
import { defaultScope, newRule } from "./deviceScope";
import { scopeEditorCopy, type ScopeEditorCopy } from "./scopeEditorCopy";

vi.mock("@/config/api", async original => ({ ...await original<typeof import("@/config/api")>(), apiRequest: vi.fn() }));
vi.mock("@/features/auth/store", () => ({ useAuthStore: () => ({ id: "operator", tenant: { id: "org" } }) }));
const request = vi.mocked(apiRequest);
beforeEach(() => {
  localStorage.clear();
  request.mockImplementation(async path => path.includes("scope-options") ? { devices: 42, connections: [{ id: 7, name: "Jamf" }], groups: [], attributes: [] }
    : { available: true, providers: [{ provider: "ollama", model: "qwen3.8:27b-mlx" }] });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });
/** The editor inside the app's own language provider, which reads the stored choice as the app does. */
function setup(locale: Locale = "en") {
  localStorage.setItem("locale", locale);
  const change = vi.fn();
  render(<MemoryRouter><LocaleProvider><Language /><DeviceScopeBuilder value={JSON.stringify(defaultScope)} onChange={change} /></LocaleProvider></MemoryRouter>);
  return change;
}
function Language() {
  const { setLocale } = useLocale();
  return <button onClick={() => setLocale("de")}>switch to German</button>;
}

describe("Jamf departments and buildings", () => {
  const connections = [
    { id: 3, provider: "jamf", name: "London" },
    { id: 8, provider: "jamf", name: "Berlin" },
    { id: 11, provider: "addigy", name: "Preview" },
  ];
  const orgUnits = [
    { connectionId: 3, kind: "department", name: "Sales", id: "7" },
    { connectionId: 8, kind: "department", name: "Finance", id: "7" },
    { connectionId: 8, kind: "building", name: "HQ", id: "28" },
  ];
  function catalogue(extra: object = {}) {
    request.mockImplementation(async path => path.includes("scope-options")
      ? { devices: 42, connections, groups: [], attributes: [], orgUnits, ...extra } : { available: false });
  }
  const choose = (name: string, value: string) => fireEvent.change(screen.getByLabelText(name), { target: { value } });
  const add = async (field: string) => {
    await screen.findByText(/42 current Macs/);
    fireEvent.click(screen.getByRole("button", { name: "Add condition" }));
    choose("Condition 1 field", field);
  };
  it("selects both IDs for the right kind, permits typed values, and forgets the connection for unknown", async () => {
    catalogue();
    const apply = setup();
    await add("department");
    const picker = screen.getByLabelText("Condition 1 Choose by name");
    expect(within(picker).getByText("Sales · London · #7")).toBeTruthy();
    expect(within(picker).queryByText(/HQ/)).toBeNull();
    const finance = within(picker).getByText("Finance · Berlin · #7") as HTMLOptionElement;
    choose("Condition 1 Choose by name", finance.value);
    const servers = screen.getByLabelText("Condition 1 Connection ID") as HTMLSelectElement;
    expect(within(servers).queryByText(/Preview/)).toBeNull();
    expect(servers.value).toBe("8");
    const submit = () => {
      fireEvent.click(screen.getByText("Apply device filter"));
      return JSON.parse(apply.mock.lastCall![0]).rules[0];
    };
    expect(submit()).toEqual({ ...newRule("department"), value: "7", unitConnectionId: 8 });
    choose("Condition 1 comparison", "is_not");
    expect(screen.getByText(/Known IDs on other servers still match/)).toBeTruthy();
    expect(submit()).toEqual({ ...newRule("department"), operator: "is_not", value: "7", unitConnectionId: 8 });
    choose("Condition 1 comparison", "contains");
    choose("Condition 1 value", "07");
    expect(submit()).toEqual({ ...newRule("department"), operator: "contains", value: "07", unitConnectionId: 8 });
    choose("Condition 1 comparison", "unknown");
    expect(submit()).toEqual({ ...newRule("department"), operator: "unknown" });
    expect(screen.queryByLabelText("Condition 1 Connection ID")).toBeNull();
    choose("Condition 1 field", "building");
    expect(screen.getByText("HQ · Berlin · #28")).toBeTruthy();
  });
  it("allows typed building IDs on a named server without a catalog", async () => {
    catalogue({ orgUnits: [] });
    const apply = setup();
    await add("building");
    choose("Condition 1 Connection ID", "3");
    choose("Condition 1 value", "B-14");
    fireEvent.click(screen.getByText("Apply device filter"));
    expect(JSON.parse(apply.mock.calls[0][0]).rules).toEqual([{ ...newRule("building"), value: "B-14", unitConnectionId: 3 }]);
    choose("Condition 1 Connection ID", "");
    fireEvent.click(screen.getByText("Apply device filter"));
    expect(JSON.parse(apply.mock.calls[1][0]).rules).toEqual([{ ...newRule("building"), value: "B-14" }]);
    fireEvent.click(screen.getByText("switch to German"));
    expect(screen.getByLabelText("Bedingung 1 – Verbindungs-ID")).toBeTruthy();
  });
  it("offers only a plain ID and the main connection filter on an older server", async () => {
    const apply = setup();
    await add("department");
    expect(screen.getByText(/This server cannot match a unit ID/)).toBeTruthy();
    expect(screen.queryByLabelText("Condition 1 Connection ID")).toBeNull();
    choose("Condition 1 value", "7");
    fireEvent.click(screen.getByText("Apply device filter"));
    expect(JSON.parse(apply.mock.calls[0][0]).rules[0]).toEqual({ ...newRule("department"), value: "7" });
  });
});
describe("device scope builder", () => {
  it("shows and applies an imported registry condition without replacing its key or comparison", async () => {
    const change = setup();
    await screen.findByText(/42 current Macs/);
    const rule = { field: "attribute", key: "ea:7:19", operator: "is_not", value: "Pilot" };
    fireEvent.change(screen.getByLabelText("Import scope JSON"), { target: { value: JSON.stringify({ rules: [rule] }) } });
    fireEvent.click(screen.getByText("Load JSON into builder"));
    const field = screen.getByLabelText("Condition 1 field") as HTMLSelectElement;
    expect(field.selectedOptions[0].text).toBe(rule.key);
    expect((screen.getByLabelText("Condition 1 comparison") as HTMLSelectElement).value).toBe(rule.operator);
    fireEvent.click(screen.getByText("Apply device filter"));
    expect(JSON.parse(change.mock.calls[0][0]).rules).toEqual([rule]);
  });
  it("edits indented groups and applies only on demand", async () => {
    const change = setup();
    await screen.findByText(/42 current Macs/);
    fireEvent.click(screen.getByRole("button", { name: "Add condition" }));
    fireEvent.click(screen.getByRole("button", { name: "Add group" }));
    fireEvent.change(screen.getByLabelText("Condition 2.1 field"), { target: { value: "contact" } });
    expect((screen.getByLabelText("Group 2 operator") as HTMLSelectElement).value).toBe("any");
    expect(change).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Apply device filter" }));
    expect(JSON.parse(change.mock.calls[0][0])).toEqual({ match: "all", rules: [newRule(), { match: "any", rules: [newRule("contact")] }] });
    fireEvent.change(screen.getByLabelText("Condition 2.1 comparison"), { target: { value: "unknown" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply device filter" }));
    expect(JSON.parse(change.mock.calls[1][0]).rules[1].rules[0]).toEqual({ ...newRule("contact"), operator: "unknown", value: "" });
    fireEvent.click(screen.getByLabelText("Remove condition 2.1"));
    expect((screen.getByRole("button", { name: "Apply device filter" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByLabelText("Remove group 2"));
    expect((screen.getByRole("button", { name: "Apply device filter" }) as HTMLButtonElement).disabled).toBe(false);
  });
  it("keeps imported JSON and named filters as drafts", async () => {
    const change = setup();
    await screen.findByText(/42 current Macs/);
    fireEvent.click(screen.getByText("Save or inspect scope JSON"));
    fireEvent.change(screen.getByLabelText("Import scope JSON"), { target: { value: JSON.stringify({ match: "any", rules: [newRule()] }) } });
    fireEvent.click(screen.getByRole("button", { name: "Load JSON into builder" }));
    expect(change).not.toHaveBeenCalled();
    expect((screen.getByLabelText("Root group operator") as HTMLSelectElement).value).toBe("any");
    fireEvent.change(screen.getByLabelText("Filter name"), { target: { value: "Pilot" } });
    fireEvent.click(screen.getByRole("button", { name: "Save filter" }));
    expect(localStorage.getItem("looninspect.device-scopes.org.operator")).toContain("Pilot");
    fireEvent.change(screen.getByLabelText("Import scope JSON"), { target: { value: '{"rules":[{"field":"script"}]}' } });
    fireEvent.click(screen.getByRole("button", { name: "Load JSON into builder" }));
    expect(screen.getByRole("alert").textContent).toContain("not a valid device filter");
    expect((screen.getByLabelText("Root group operator") as HTMLSelectElement).value).toBe("any");
  });
  it("shows an AI proposal, then requires load and apply separately", async () => {
    const change = setup();
    await screen.findByText(/42 current Macs/);
    fireEvent.click(screen.getByText("Propose a group with AI"));
    const draft = { match: "all", rules: [newRule()] };
    const previous = request.getMockImplementation()!;
    request.mockImplementation((path, options) => path.endsWith("propose-scope") ? Promise.resolve({ outcome: "proposed", scope: draft, detail: "Review proposed scope", matchedDevices: 12, warnings: [], provider: "ollama", model: "Qwen" }) : previous(path, options));
    fireEvent.change(screen.getByLabelText("Describe the proposed device group"), { target: { value: "Managed Macs" } });
    fireEvent.click(screen.getByRole("button", { name: "Propose a group" }));
    const result = await screen.findByLabelText("AI group proposal");
    expect(within(result).getByText(/12 Macs matched/)).toBeTruthy();
    expect(change).not.toHaveBeenCalled();
    fireEvent.click(within(result).getByRole("button", { name: "Load proposal into builder" }));
    expect(change).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Apply device filter" }));
    expect(JSON.parse(change.mock.calls[0][0])).toEqual(draft);
    await waitFor(() => expect(request).toHaveBeenCalledWith("/application-patch-plans/propose-scope", expect.objectContaining({ method: "POST", json: expect.objectContaining({ question: "Managed Macs", provider: "ollama" }) })));
  });
});

it("reviews Managed conditions on mode changes without silently deleting them", async () => {
  const change = setup();
  await screen.findByText(/42 current Macs/);
  fireEvent.click(screen.getByRole("button", { name: "Add group" }));
  fireEvent.click(screen.getByRole("button", { name: "Smart group style" }));
  expect(screen.getByRole("alert").textContent).toContain("Remove Managed conditions");
  expect((screen.getByLabelText("Condition 1.1 field") as HTMLSelectElement).value).toBe("managed");
  expect((screen.getByRole("button", { name: "Apply device filter" }) as HTMLButtonElement).disabled).toBe(true);
  expect(change).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Condition 1.1 field"), { target: { value: "supervised" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply device filter" }));
  expect(JSON.parse(change.mock.calls[0][0])).toEqual({ mode: "smart_group", match: "all", rules: [{ match: "any", rules: [newRule("supervised")] }] });
});

it("switches activity windows to date pickers and preserves only compatible values", async () => {
  setup();
  await screen.findByText(/42 current Macs/);
  fireEvent.click(screen.getByRole("button", { name: "Add condition" }));
  fireEvent.change(screen.getByLabelText("Condition 1 field"), { target: { value: "inventory" } });
  fireEvent.change(screen.getByLabelText("Condition 1 comparison"), { target: { value: "before" } });
  const value = screen.getByLabelText("Condition 1 value") as HTMLInputElement;
  expect(value.type).toBe("date"); expect(value.value).toBe("");
  fireEvent.change(value, { target: { value: "2024-02-29" } });
  fireEvent.change(screen.getByLabelText("Condition 1 comparison"), { target: { value: "after" } });
  expect(value.value).toBe("2024-02-29");
  fireEvent.change(screen.getByLabelText("Condition 1 comparison"), { target: { value: "older" } });
  expect(value.type).toBe("number"); expect(value.value).toBe("");
});

describe("the device filter editor in German (#1163)", () => {
  const button = (name: string) => screen.getByRole("button", { name });
  /** A list's choices, the list found by the name a screen reader says for it. */
  const options = (name: string) => within(screen.getByRole("combobox", { name })).getAllByRole("option").map(option => option.textContent);
  /** Answers the editor's reads; `ai` and `scope` replace the defaults, and a function is called for its answer. */
  function answer(over: { ai?: unknown; scope?: unknown; proposal?: () => Promise<unknown> }) {
    const usual = request.getMockImplementation()!;
    request.mockImplementation((path, init) => path.endsWith("propose-scope") && over.proposal ? over.proposal()
      : path.includes("scope-options") && "scope" in over ? Promise.resolve(over.scope)
      : path.endsWith("ai-status") && "ai" in over ? Promise.resolve(over.ai) : usual(path, init));
  }

  it("reads in German: the heading, the count, both modes, the brackets and every control", async () => {
    setup("de");
    // Before the count arrives.
    expect(screen.getByText("Wählen Sie, welche Geräte installierte Anwendungen und Patch-Pläne beisteuern.")).toBeTruthy();
    await screen.findByText("42 aktuelle Macs entsprechen dem angewendeten Filter.");
    expect(screen.getByRole("region", { name: "Gerätefilter" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Gerätefilter" })).toBeTruthy();
    expect(options("Verbindung")).toEqual(["Alle Verbindungen", "Jamf"]);
    // The words drawn above the list, which are not its first choice.
    expect(screen.getByRole("combobox", { name: "Verbindung" }).closest("label")!.textContent).toMatch(/^Verbindung /);

    const modes = within(screen.getByRole("group", { name: "Suchmodus" })).getAllByRole("button");
    expect(modes.map(mode => [mode.textContent, mode.getAttribute("aria-pressed")])).toEqual([["Erweiterte Suche", "true"], ["Im Stil smarter Gruppen", "false"]]);
    expect(screen.getByText("Die erweiterte Suche schließt verwaltete und nicht verwaltete Geräte ein, solange Sie keine Bedingung „Verwaltet“ hinzufügen.")).toBeTruthy();

    // The root bracket, empty.
    expect(screen.getByRole("group", { name: "Hauptgruppe" })).toBeTruthy();
    expect(options("Hauptgruppe – Verknüpfung")).toEqual(["UND", "ODER"]);
    expect(screen.getByText("Alle in dieser Klammer")).toBeTruthy();
    expect(screen.getByText("Alle aktuellen Macs dieser Verbindung. Fügen Sie eine Bedingung hinzu, um den Filter einzugrenzen.")).toBeTruthy();
    expect(screen.getByText("0/20 Bedingungen · 1/10 Gruppen · angewendet")).toBeTruthy();
    for (const name of ["Bedingung hinzufügen", "Gruppe hinzufügen", "Gerätefilter anwenden", "Filter löschen"]) expect(button(name)).toBeTruthy();

    // Save, copy and import.
    fireEvent.click(screen.getByText("Filter speichern oder als JSON ansehen"));
    expect((screen.getByLabelText("Filtername") as HTMLInputElement).placeholder).toBe("Filter benennen");
    for (const name of ["Filter speichern", "JSON kopieren", "JSON in den Editor laden"]) expect(button(name)).toBeTruthy();
    expect(screen.getByLabelText("JSON des aktuellen Filters")).toBeTruthy();
    expect(screen.getByLabelText("Filter-JSON importieren")).toBeTruthy();
    expect(screen.getByText("Jede Klammer ist eine Gruppe. Ein unbekanntes Kontaktdatum, ein nicht beobachtetes Erweiterungsattribut und eine nicht beobachtete Gruppenmitgliedschaft zählen nicht als „trifft nicht zu“.")).toBeTruthy();

    // A condition, then a group beside it: the draft line, the nested bracket and its own words.
    fireEvent.click(button("Bedingung hinzufügen"));
    fireEvent.click(button("Gruppe hinzufügen"));
    expect(screen.getByText("2/20 Bedingungen · 2/10 Gruppen · Entwurf geändert")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Gruppe 2" })).toBeTruthy();
    expect((screen.getByLabelText("Gruppe 2 – Verknüpfung") as HTMLSelectElement).value).toBe("any");
    expect(screen.getByText("Mindestens eine in dieser Klammer")).toBeTruthy();
    expect(button("Gruppe 2 entfernen").textContent).toBe("Gruppe entfernen");
    fireEvent.click(button("Bedingung 2.1 entfernen"));
    expect(screen.getByText("Fügen Sie eine Bedingung hinzu oder entfernen Sie diese leere Gruppe.")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Vervollständigen Sie jede Bedingung und entfernen Sie leere Untergruppen, bevor Sie den Filter anwenden. Bis zu vier Gruppenebenen sind möglich.");

    // The other mode: its note, and the Managed condition it will not take.
    fireEvent.click(button("Im Stil smarter Gruppen"));
    expect(screen.getByText("Der Stil smarter Gruppen schließt verwaltete Geräte automatisch ein. „Betreut“ bleibt eine eigene Bedingung. Der Filter gilt nur in LoonInspect; in Jamf wird keine Gruppe angelegt.")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("Entfernen Sie die Bedingungen „Verwaltet“ oder wechseln Sie zur erweiterten Suche. Ihre bisherigen Bedingungen bleiben zur Prüfung erhalten.");
    fireEvent.click(button("Filter löschen"));
    fireEvent.click(button("Im Stil smarter Gruppen"));
    expect(screen.getByText("Alle aktuellen verwalteten Jamf-Macs dieser Verbindung. Fügen Sie eine Bedingung hinzu, um den Filter einzugrenzen.")).toBeTruthy();
  });

  it("counts conditions and groups in English as it did, and says which draft it is", async () => {
    setup();
    await screen.findByText("42 current Macs match the applied filter.");
    expect(screen.getByText("0/20 conditions · 1/10 groups · applied")).toBeTruthy();
    expect(options("Connection")).toEqual(["All connections", "Jamf"]);
    expect(screen.getByRole("combobox", { name: "Connection" }).closest("label")!.textContent).toMatch(/^Connection /);
    fireEvent.click(button("Add condition"));
    fireEvent.click(button("Add group"));
    fireEvent.click(button("Remove condition 2.1"));
    expect(screen.getByText("1/20 conditions · 2/10 groups · draft changes")).toBeTruthy();
  });

  it("the rule rows use the page's language", async () => {
    setup("de");
    await screen.findByText(/42 aktuelle Macs/);
    fireEvent.click(screen.getByRole("button", { name: "Bedingung hinzufügen" }));
    expect(options("Bedingung 1 – Feld")).toEqual(["Verwaltet", "Betreut", "Gruppe", "Letzter Kontakt", "Letzte Inventur", "Erweiterungsattribut", "Standort", "Abteilungs-ID", "Gebäude-ID", "macOS-Version"]);
    expect(options("Bedingung 1 – Vergleich")).toEqual(["ist", "ist unbekannt"]);
    expect(options("Bedingung 1 – Wert")).toEqual(["Ja", "Nein"]);
    expect(screen.getByRole("button", { name: "Bedingung 1 entfernen" }).textContent).toBe("Entfernen");
  });

  it("says each message in German and shows a refusal's detail as the server sent it", async () => {
    const saved = [{ name: "Pilot", scope: { match: "any", rules: [newRule()] } }];
    localStorage.setItem("looninspect.device-scopes.org.operator", JSON.stringify(saved));
    setup("de");
    await screen.findByText(/42 aktuelle Macs/);
    const alert = () => screen.getByRole("alert").textContent;
    const status = () => screen.getByRole("status").textContent;
    fireEvent.click(screen.getByText("Filter speichern oder als JSON ansehen"));

    fireEvent.click(button("Filter speichern"));
    expect(alert()).toBe("Benennen Sie den Filter, bevor Sie ihn speichern.");
    fireEvent.change(screen.getByLabelText("Filtername"), { target: { value: "Neu" } });
    const full = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("full"); });
    fireEvent.click(button("Filter speichern"));
    full.mockRestore();
    expect(alert()).toBe("Dieser Browser konnte den Filter nicht speichern. Kopieren Sie das JSON, um ihn zu behalten.");
    fireEvent.click(button("Filter speichern"));
    expect(status()).toBe("Filter in diesem Browser gespeichert. Wenden Sie ihn an, wenn Sie so weit sind.");

    expect(options("Gespeicherte Filter")).toEqual(["In diesem Browser gespeicherte Filter", "Pilot", "Neu"]);
    fireEvent.change(screen.getByLabelText("Gespeicherte Filter"), { target: { value: "0" } });
    expect(status()).toBe("Gespeicherter Filter als Entwurf geladen. Wenden Sie ihn an, wenn Sie so weit sind.");

    fireEvent.change(screen.getByLabelText("Filter-JSON importieren"), { target: { value: '{"rules":[{"field":"script"}]}' } });
    fireEvent.click(button("JSON in den Editor laden"));
    expect(alert()).toBe("Dieses JSON ist kein gültiger Gerätefilter. Prüfen Sie Feldnamen und Werte, verwenden Sie höchstens 20 Bedingungen und vier Gruppenebenen und entfernen Sie leere Untergruppen.");
    fireEvent.change(screen.getByLabelText("Filter-JSON importieren"), { target: { value: JSON.stringify({ rules: [newRule()] }) } });
    fireEvent.click(button("JSON in den Editor laden"));
    expect(status()).toBe("JSON in den Entwurf geladen. Prüfen Sie die Klammern und wenden Sie den Filter an, wenn Sie so weit sind.");

    // jsdom has no clipboard, which is a refusal; then one that takes the text.
    fireEvent.click(button("JSON kopieren"));
    await waitFor(() => expect(alert()).toBe("Der Zugriff auf die Zwischenablage wurde verweigert. Markieren und kopieren Sie den JSON-Text oben."));
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: () => Promise.resolve() } });
    fireEvent.click(button("JSON kopieren"));
    await waitFor(() => expect(status()).toBe("Filter-JSON kopiert."));
    Reflect.deleteProperty(navigator, "clipboard");
  });

  it("says in German that the filter could not be read, and a refusal's detail as the server sent it", async () => {
    answer({ scope: Promise.reject(new Error("offline")) });
    setup("de");
    expect((await screen.findByRole("alert")).textContent).toBe("Der Gerätefilter konnte nicht gelesen werden. Prüfen Sie die Verbindung und laden Sie die Seite neu.");
    cleanup();
    answer({ scope: Promise.reject(new ApiError(422, "Device scope is not valid for this connection.")) });
    setup("de");
    expect((await screen.findByRole("alert")).textContent).toBe("Device scope is not valid for this connection.");
  });

  it("reads the AI proposal in German: the request, the wait, the result and a failure", async () => {
    setup("de");
    await screen.findByText(/42 aktuelle Macs/);
    fireEvent.click(screen.getByText("Gruppe mit KI vorschlagen"));
    expect(screen.getByText("Beschreiben Sie die Macs, die enthalten sein sollen. Die KI entwirft einen lokalen Filter zur Prüfung. Wenn Sie ihn anwenden, filtert er LoonInspect; in Jamf wird keine Gruppe angelegt.")).toBeTruthy();
    const question = await screen.findByLabelText("Vorgeschlagene Gerätegruppe beschreiben") as HTMLTextAreaElement;
    expect(question.placeholder).toBe("Verwaltete Macs mit Kontakt in den letzten 14 Tagen UND (in der Pilotgruppe ODER mit Update Ring „Pilot“).");
    expect(options("KI-Anbieter für den Gruppenvorschlag")).toEqual(["ollama · qwen3.8:27b-mlx"]);
    expect(screen.getByText("Sendet Ihre Anfrage, die Bedingungen des Entwurfs und eine begrenzte Zahl von Namen und IDs von Verbindungen, Gruppen und Erweiterungsattributen an den gewählten Dienst. Gerätenamen, Seriennummern und gespeicherte Zugangsdaten werden nicht gesendet.")).toBeTruthy();

    // A request that fails with nothing to say, one the server refuses in its own words, then one
    // that is held open, then its answer.
    let settle: (value: unknown) => void = () => {};
    let next: () => Promise<unknown> = () => Promise.reject(new Error("timeout"));
    answer({ proposal: () => next() });
    fireEvent.change(question, { target: { value: "Verwaltete Macs" } });
    fireEvent.click(button("Gruppe vorschlagen"));
    expect((await screen.findByRole("alert")).textContent).toBe("Der Gruppenvorschlag konnte nicht gelesen werden. Prüfen Sie den KI-Dienst oder versuchen Sie es mit einer kürzeren Anfrage.");
    next = () => Promise.reject(new ApiError(422, "The request names no Macs."));
    fireEvent.click(button("Gruppe vorschlagen"));
    expect((await screen.findByText("The request names no Macs.")).getAttribute("role")).toBe("alert");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    next = () => new Promise(resolve => { settle = resolve; });
    fireEvent.click(button("Gruppe vorschlagen"));
    expect(button("Gruppe wird vorgeschlagen…")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Der Vorschlag kann bis zu zwei Minuten dauern. Ihr angewendeter Filter bleibt aktiv.");
    settle({ outcome: "proposed", scope: { match: "all", rules: [newRule()] }, detail: "Review proposed scope", matchedDevices: 1234, warnings: ["Group names were matched by name."], provider: "ollama", model: "Qwen" });
    const result = await screen.findByLabelText("KI-Gruppenvorschlag");
    // The proposal's own text and its warnings are the server's, and stay as sent.
    expect(within(result).getByText("Review proposed scope")).toBeTruthy();
    expect(within(result).getByText("Group names were matched by name.")).toBeTruthy();
    expect(within(result).getByText("1.234 Macs entsprachen dem Vorschlag, als er erstellt wurde.")).toBeTruthy();
    expect(within(result).getByText("Vorgeschlagenes JSON")).toBeTruthy();
    expect(within(result).getByText("ollama · Qwen · Prüfung erforderlich")).toBeTruthy();
    const load = within(result).getByRole("button", { name: "Vorschlag in den Editor laden" });
    load.focus();
    fireEvent.click(load);
    expect(document.activeElement).toBe(document.querySelector("[data-device-builder]"));
    expect(screen.getByRole("status").textContent).toBe("KI-Vorschlag als Entwurf geladen. Prüfen Sie den Gerätefilter und wenden Sie ihn an, wenn Sie so weit sind.");
  });

  it.each([
    ["en", "flag_off", "AI features are off. AI settings Check again"],
    ["en", "consent_off", "AI inference is off in Data Sharing. AI settings Check again"],
    ["en", "no_provider", "No AI provider is saved. AI settings Check again"],
    ["en", "rate_limited", "AI unavailable. Check AI settings. AI settings Check again"],
    ["en", null, "AI unavailable. Check AI settings. AI settings Check again"],
    ["de", "flag_off", "Die KI-Funktionen sind ausgeschaltet. KI-Einstellungen Erneut prüfen"],
    ["de", "no_provider", "Es ist kein KI-Anbieter gespeichert. KI-Einstellungen Erneut prüfen"],
    ["de", "rate_limited", "KI nicht verfügbar. Prüfen Sie die KI-Einstellungen. KI-Einstellungen Erneut prüfen"],
  ] as const)("says why AI is unavailable in the plan's own sentence (%s, %s)", async (locale, reason, line) => {
    answer({ ai: { available: false, reason, providers: [] } });
    setup(locale);
    // The settings link is already present while the availability request is pending.
    await waitFor(() => {
      const link = screen.getByRole("link", { name: locale === "de" ? "KI-Einstellungen" : "AI settings" });
      expect(link.getAttribute("href")).toBe("/settings/ai");
      expect(link.parentElement!.textContent).toBe(line);
    });
  });

  it("says it is checking the AI services, and that they could not be reached, in each language", async () => {
    for (const [locale, checking, unreachable] of [["en", "Checking AI services…", "AI availability could not be checked."], ["de", "KI-Dienste werden geprüft…", "KI-Verfügbarkeit konnte nicht geprüft werden."]] as const) {
      let refuse: (reason: unknown) => void = () => {};
      answer({ ai: new Promise((_, reject) => { refuse = reject; }) });
      setup(locale);
      expect((await screen.findByText(checking, { exact: false })).textContent).toContain(checking + " ");
      refuse(new Error("offline"));
      expect((await screen.findByText(unreachable, { exact: false })).textContent).toContain(unreachable + " ");
      cleanup();
    }
  });

  it.each([
    ["en", 1, "1 current Mac matches the applied filter.", "1 Mac matched when proposed."],
    ["en", 12345, "12,345 current Macs match the applied filter.", "12,345 Macs matched when proposed."],
    ["de", 1, "1 aktueller Mac entspricht dem angewendeten Filter.", "1 Mac entsprach dem Vorschlag, als er erstellt wurde."],
    ["de", 12345, "12.345 aktuelle Macs entsprechen dem angewendeten Filter.", "12.345 Macs entsprachen dem Vorschlag, als er erstellt wurde."],
  ] as const)("says one Mac in the singular and groups thousands by the app's language (%s, %i)", async (locale, devices, counted, matched) => {
    answer({ scope: { devices, connections: [], groups: [], attributes: [] },
      proposal: () => Promise.resolve({ outcome: "proposed", scope: defaultScope, detail: "", matchedDevices: devices, warnings: [], provider: "ollama", model: "Qwen" }) });
    setup(locale);
    expect(await screen.findByText(counted)).toBeTruthy();
    const c = scopeEditorCopy[locale].propose;
    fireEvent.change(await screen.findByLabelText(c.describe), { target: { value: "Macs" } });
    fireEvent.click(screen.getByRole("button", { name: c.go }));
    expect(await screen.findByText(matched)).toBeTruthy();
  });

  it("says no count for a proposal the server sent without one", async () => {
    answer({ proposal: () => Promise.resolve({ outcome: "proposed", scope: defaultScope, detail: "Review proposed scope", warnings: [], provider: "ollama", model: "Qwen" }) });
    setup();
    fireEvent.change(await screen.findByLabelText("Describe the proposed device group"), { target: { value: "Macs" } });
    fireEvent.click(screen.getByRole("button", { name: "Propose a group" }));
    const result = await screen.findByLabelText("AI group proposal");
    expect(within(result).getByRole("button", { name: "Load proposal into builder" })).toBeTruthy();
    expect(result.textContent).toBe("Review proposed scopeProposed JSON" + JSON.stringify(defaultScope, null, 2) + "Load proposal into builderollama · Qwen · review required");
  });

  it("says a message it is showing again when the language changes", async () => {
    answer({ proposal: () => Promise.reject(new Error("timeout")) });
    setup();
    await screen.findByText(/42 current Macs/);
    fireEvent.change(await screen.findByLabelText("Describe the proposed device group"), { target: { value: "Macs" } });
    fireEvent.click(screen.getByRole("button", { name: "Propose a group" }));
    await screen.findByText("The group proposal could not be read. Check the AI service or try a shorter request.");
    fireEvent.click(screen.getByRole("button", { name: "Save filter" }));
    expect(screen.getByText("Name this filter before saving it.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "switch to German" }));
    expect(screen.getByText("Der Gruppenvorschlag konnte nicht gelesen werden. Prüfen Sie den KI-Dienst oder versuchen Sie es mit einer kürzeren Anfrage.")).toBeTruthy();
    expect(screen.getByText("Benennen Sie den Filter, bevor Sie ihn speichern.")).toBeTruthy();
    expect(screen.queryByText(/Name this filter before/)).toBeNull();
  });

  it("has no sentence that reads the same in both languages, and the same sentences in each", () => {
    // Every sentence the file holds, by its path; a function is said for one and for several.
    function sentences(copy: object, path = ""): [string, string][] {
      return Object.entries(copy).flatMap(([key, value]): [string, string][] => typeof value === "string" ? [[path + key, value]]
        : typeof value === "function" ? [] : sentences(value, `${path}${key}.`));
    }
    const said = (c: ScopeEditorCopy): [string, string][] => [...sentences(c),
      ["matching(1)", c.matching(1)], ["matching(2)", c.matching(2)], ["size, draft", c.size(3, 2, true)], ["size, applied", c.size(3, 2, false)],
      ["group()", c.group("")], ["group(2)", c.group("2")], ["operator", c.operator("x")], ["removeNamed", c.removeNamed("2")],
      ["matched(1)", c.propose.matched(1)], ["matched(2)", c.propose.matched(2)]];
    const english = said(scopeEditorCopy.en), german = said(scopeEditorCopy.de);
    expect(german.map(([path]) => path)).toEqual(english.map(([path]) => path));
    expect(english.filter(([, text], i) => text === german[i][1]).map(([path]) => path)).toEqual([]);
    expect([...english, ...german].filter(([, text]) => !text.trim()).map(([path]) => path)).toEqual([]);
  });
});

it("keeps focus on the surviving group when a rule or group changes position", async () => {
  setup();
  await screen.findByText(/42 current Macs/);
  const root = document.querySelector("fieldset")!;
  const match = root.querySelector("legend select");
  const press = (name: string) => {
    const button = screen.getByRole("button", { name });
    button.focus();
    fireEvent.click(button);
  };
  press("Add condition");
  press("Add group");
  press("Remove condition 1");
  expect(document.activeElement).toBe(match);
  press("Remove group 1");
  expect(document.activeElement).toBe(match);
});

it("keeps Add focusable at the limit and ignores further presses", async () => {
  const value = JSON.stringify({ ...defaultScope, rules: Array.from({ length: 19 }, () => newRule("managed")) });
  render(<MemoryRouter><LocaleProvider><DeviceScopeBuilder value={value} onChange={vi.fn()} /></LocaleProvider></MemoryRouter>);
  await screen.findByText(/42 current Macs/);
  const add = screen.getByRole("button", { name: "Add condition" });
  add.focus();
  fireEvent.click(add);
  expect(add.getAttribute("aria-disabled")).toBe("true");
  expect(document.activeElement).toBe(add);
  fireEvent.click(add);
  fireEvent.click(screen.getByRole("button", { name: "Add group" }));
  expect(screen.getAllByRole("button", { name: /Remove condition/ })).toHaveLength(20);
});

it.each(["en", "de"] as const)("keeps the keyboard on the editor across URL changes in %s", async locale => {
  localStorage.setItem("locale", locale);
  const copy = scopeEditorCopy[locale];
  const update = vi.fn();
  const page = (value: string) => <MemoryRouter><LocaleProvider>
    <DeviceScopeBuilder value={value} onChange={update} />
  </LocaleProvider></MemoryRouter>;
  const { rerender } = render(page("{}"));
  await screen.findByText(copy.matching(42));
  const box = document.querySelector("[data-device-builder]")!;
  fireEvent.click(screen.getByRole("button", { name: copy.addGroup }));
  for (const name of [copy.apply, copy.clear]) {
    const button = screen.getByRole("button", { name });
    button.focus();
    fireEvent.click(button);
    rerender(page(update.mock.calls.at(-1)![0]));
    await screen.findByText(copy.matching(42));
    expect(document.activeElement).toBe(box);
    expect(box.isConnected).toBe(true);
  }
  expect(update).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", { name: copy.removeNamed("1") })).toBeNull();
});

it("keeps Add group focusable at ten groups without adding an eleventh", async () => {
  const value = JSON.stringify({ ...defaultScope, rules: Array.from({ length: 8 },
    () => ({ match: "any", rules: [newRule("managed")] })) });
  render(<MemoryRouter><LocaleProvider><DeviceScopeBuilder value={value} onChange={vi.fn()} /></LocaleProvider></MemoryRouter>);
  await screen.findByText(/42 current Macs/);
  const add = screen.getAllByRole("button", { name: "Add group" }).at(-1)!;
  add.focus();
  fireEvent.click(add);
  expect(add.getAttribute("aria-disabled")).toBe("true");
  fireEvent.click(add);
  expect(document.activeElement).toBe(add);
  expect(screen.getAllByRole("button", { name: /^Remove group / })).toHaveLength(9);
});
