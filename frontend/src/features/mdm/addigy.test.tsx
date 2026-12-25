// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useAuthStore } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { CompliancePage } from "@/features/compliance/CompliancePage";
import { CollectionsPanel } from "@/features/mdm/CollectionsPanel";
import { ConnectionForm } from "@/features/mdm/ConnectionForm";
import { ConnectionsPage } from "@/features/mdm/ConnectionsPage";
import type { Collection, MdmConnection } from "@/features/mdm/types";
import { LocaleProvider } from "@/i18n/LocaleContext";
import { en } from "@/i18n/en";

// The Addigy preview's screens (#1228): offered only when the server offers it, one organization named, and none of
// Jamf's controls on an Addigy connection.
const organization = "0f0f0f0f-1111-4222-8333-444444444444";
const jamfProvider = { provider: "jamf", requiredPrivileges: ["Read Computers"], credentialFields: [
  { key: "clientId", label: "Client ID", secret: false }, { key: "clientSecret", label: "Client Secret", secret: true }] };
const addigyProvider = { provider: "addigy", requiredPrivileges: ["View Devices", "View Custom Facts"], credentialFields: [
  { key: "organizationId", label: "Organization ID", secret: false }, { key: "apiToken", label: "API token", secret: true }] };
const connection = {
  id: 7, name: "East", provider: "addigy", baseUrl: "https://api.addigy.com", organizationId: organization, unavailableReason: null,
  isActive: true, patchManagementProvider: "none", loonsecioDataSharingEnabled: false, credentialFieldsSet: ["organizationId", "apiToken"],
  hasWebhookSecret: false, hasLoonsecioLicenseKey: false, userAgentOverride: null, sweepPageSize: null, tokenCacheMode: "cache_and_hold",
  capabilityDevices: true, capabilityUsers: false, capabilityWebhooks: false, capabilityJamfPro: false, lastSuccessfulAuthAt: null,
  credentialsRotatedAt: null, credentialsFingerprint: null, credentialProblem: null, createdAt: "", updatedAt: ""
} as unknown as MdmConnection;
const sweep = {
  id: 3, mdmConnectionId: 7, name: "Full device sweep", kind: "device_sweep", enabled: true, sections: ["general"], selector: null,
  pageSize: null, quarantinedExtensionAttributes: [], frequency: "daily", intervalN: null, atHour: 1, atMinute: 0, weekday: null,
  timezone: "UTC", nextDueAt: null, lastRunAt: "2026-12-24T12:00:00Z", lastRunStatus: "ok", lastRunSummary: { jobId: "a-job" }, lastSuccessAt: null
} as unknown as Collection;

let answers: Record<string, unknown>;
let sent: { url: string; method: string; body: Record<string, unknown> }[];

beforeEach(() => {
  sent = [];
  answers = { "/mdm/providers": [jamfProvider, addigyProvider], "/mdm/connections": [connection], "/mdm/status": [], "/collections": [sweep] };
  useAuthStore.setState({ user: { permissions: Object.values(PERMISSIONS) } as never });
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input), method = init?.method ?? "GET";
    if (method !== "GET") sent.push({ url, method, body: JSON.parse(String(init?.body ?? "{}")) });
    if (url.includes("/evidence/report")) return Response.json({ detail: "No report in this test." }, { status: 409 });
    const key = Object.keys(answers).find((part) => url.endsWith(part));
    return Response.json(key ? answers[key] : {});
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const show = (node: React.ReactNode) => render(<LocaleProvider><MemoryRouter>{node}</MemoryRouter></LocaleProvider>);
const words = en.connectionForm;

test("Addigy is offered only while the server offers it", async () => {
  answers["/mdm/providers"] = [jamfProvider];
  show(<ConnectionForm onSaved={vi.fn()} onCancel={vi.fn()} />);
  await screen.findByLabelText("Client ID");
  expect(within(screen.getByLabelText(words.provider)).getAllByRole("option").map((o) => o.textContent)).toEqual(["Jamf"]);
});

test("a new Addigy connection: the address is filled in, Test names the organization, and nothing of Jamf's is asked", async () => {
  answers["/mdm/connections/test"] = { success: true, message: `Connected to Addigy organization ${organization}.`, organizationId: organization };
  const saved = vi.fn();
  show(<ConnectionForm onSaved={saved} onCancel={vi.fn()} />);
  await screen.findByRole("option", { name: "Addigy" });
  fireEvent.change(screen.getByLabelText(words.provider), { target: { value: "addigy" } });
  expect((screen.getByLabelText(words.baseUrl) as HTMLInputElement).value).toBe("https://api.addigy.com");
  for (const absent of [words.signInReuse.label, words.patchManagement, words.pasteJson]) expect(screen.queryByText(absent)).toBeNull();
  expect(screen.getByText(words.addigy.scope)).toBeTruthy();
  fireEvent.click(screen.getByText(words.addigy.showPermissions));
  expect(screen.getByText("View Custom Facts")).toBeTruthy();

  fireEvent.change(screen.getByLabelText(words.name), { target: { value: "East" } });
  fireEvent.change(screen.getByLabelText("API token"), { target: { value: "a-token" } });
  fireEvent.click(screen.getByRole("button", { name: words.testConnection }));
  await screen.findByText(`Connected to Addigy organization ${organization}.`);
  expect((screen.getByLabelText("Organization ID") as HTMLInputElement).value).toBe(organization);
  expect(sent[0].body).toEqual({ provider: "addigy", baseUrl: "https://api.addigy.com", clientId: "", credentials: { apiToken: "a-token" } });

  fireEvent.click(screen.getByRole("button", { name: words.addConnectionButton }));
  await waitFor(() => expect(saved).toHaveBeenCalled());
  expect(sent[1].body).toMatchObject({ provider: "addigy", credentials: { organizationId: organization, apiToken: "a-token" } });
});

test("a retired Addigy connection reconnects with its token alone", async () => {
  const retired = { ...connection, isActive: false, retiredAt: "2026-12-24T12:00:00Z", credentialFieldsSet: ["organizationId"] };
  const saved = vi.fn();
  show(<ConnectionForm connection={retired} onSaved={saved} onCancel={vi.fn()} />);
  await screen.findByText(words.addigy.organizationFixed);
  fireEvent.click(screen.getByRole("button", { name: words.saveChanges }));
  expect(await screen.findByText(words.reconnectNeedsCredentials("API token"))).toBeTruthy();
  expect(sent).toEqual([]);
  fireEvent.change(screen.getByLabelText("API token"), { target: { value: "fresh" } });
  fireEvent.click(screen.getByRole("button", { name: words.saveChanges }));
  await waitFor(() => expect(saved).toHaveBeenCalled());
  expect(sent[0].body).toMatchObject({ credentials: { apiToken: "fresh" } });
});

test("another MDM's test result does not follow the form to this one", async () => {
  answers["/mdm/connections/test"] = { success: false, message: "Refused.", detail: "What Addigy answered", organizationId: null };
  show(<ConnectionForm onSaved={vi.fn()} onCancel={vi.fn()} />);
  await screen.findByRole("option", { name: "Addigy" });
  fireEvent.change(screen.getByLabelText(words.provider), { target: { value: "addigy" } });
  fireEvent.change(screen.getByLabelText("API token"), { target: { value: "a-token" } });
  fireEvent.click(screen.getByRole("button", { name: words.testConnection }));
  await screen.findByText("Refused.");
  fireEvent.click(screen.getByTitle(words.viewRawResponse));
  expect(screen.getByText("What Addigy answered")).toBeTruthy();
  fireEvent.change(screen.getByLabelText(words.provider), { target: { value: "jamf" } });
  for (const gone of ["Refused.", "What Addigy answered"]) expect(screen.queryByText(gone)).toBeNull();
  expect(screen.queryByTitle(words.viewRawResponse)).toBeNull();
});

test("a typed organization that is not the token's is left for the reader to see", async () => {
  answers["/mdm/connections/test"] = { success: false, message: "This API token belongs to another organization.", organizationId: organization };
  show(<ConnectionForm onSaved={vi.fn()} onCancel={vi.fn()} />);
  await screen.findByRole("option", { name: "Addigy" });
  fireEvent.change(screen.getByLabelText(words.provider), { target: { value: "addigy" } });
  fireEvent.change(screen.getByLabelText("Organization ID"), { target: { value: "typed" } });
  fireEvent.change(screen.getByLabelText("API token"), { target: { value: "a-token" } });
  fireEvent.click(screen.getByRole("button", { name: words.testConnection }));
  await screen.findByText("This API token belongs to another organization.");
  expect((screen.getByLabelText("Organization ID") as HTMLInputElement).value).toBe("typed");
});

test("a saved Addigy connection cannot be pointed at another MDM or organization", async () => {
  show(<ConnectionForm connection={connection} onSaved={vi.fn()} onCancel={vi.fn()} />);
  await screen.findByText(words.addigy.organizationFixed);
  expect(screen.getByText(organization)).toBeTruthy();
  expect(screen.queryByLabelText("Organization ID")).toBeNull();
  expect((screen.getByLabelText(words.provider) as HTMLSelectElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: words.testConnection }) as HTMLButtonElement).disabled).toBe(false);
});

test("the connections table names the organization and says when Addigy is not contacted", async () => {
  answers["/mdm/connections"] = [{ ...connection, unavailableReason: "The Addigy preview is off on this server." }];
  show(<ConnectionsPage />);
  await screen.findByText(en.settings.organization(organization));
  expect(screen.getByText("Addigy")).toBeTruthy();
  expect(screen.getByText(/The Addigy preview is off on this server\./)).toBeTruthy();
  expect((screen.getByRole("button", { name: en.settings.syncNow }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByText(en.settings.evidenceReport)).toBeNull(); // its rules describe Jamf's reporting
  expect(screen.getAllByRole("button", { name: en.settings.delete }).length).toBeGreaterThan(0);
});

test("an Addigy connection has one collection, and only its schedule is edited", async () => {
  show(<CollectionsPanel connection={connection} onConnectionChanged={vi.fn()} />);
  await screen.findByText("Full device sweep");
  expect(screen.queryByText("Daily coverage")).toBeNull();
  expect(screen.getByText(en.collections.addigyIntro)).toBeTruthy();
  expect(screen.queryByRole("button", { name: en.collections.add })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: en.collections.edit }));
  for (const absent of [en.collections.form.sections, en.collections.form.selector, en.collections.form.pageSize, en.collections.form.quarantine])
    expect(screen.queryByText(absent)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: en.collections.form.save }));
  await waitFor(() => expect(sent.length).toBe(1));
  expect(sent[0].body).not.toHaveProperty("sections");
  expect(sent[0].body).toMatchObject({ kind: "device_sweep", selector: null, frequency: "daily", atHour: 1 });
});

test("a Jamf choice made before switching to Addigy is not sent with it", async () => {
  const saved = vi.fn();
  show(<ConnectionForm onSaved={saved} onCancel={vi.fn()} />);
  await screen.findByRole("option", { name: "Addigy" });
  fireEvent.click(screen.getByRole("radio", { name: words.patchProviderLabels.jamf }));
  fireEvent.change(screen.getByLabelText(words.provider), { target: { value: "addigy" } });
  fireEvent.change(screen.getByLabelText(words.name), { target: { value: "East" } });
  fireEvent.change(screen.getByLabelText("Organization ID"), { target: { value: organization } });
  fireEvent.change(screen.getByLabelText("API token"), { target: { value: "a-token" } });
  fireEvent.click(screen.getByRole("button", { name: words.addConnectionButton }));
  await waitFor(() => expect(saved).toHaveBeenCalled());
  expect(sent[0].body).toMatchObject({ provider: "addigy", patchManagementProvider: "none", capabilityJamfPro: false });
});

test("the evidence report opens on a Jamf connection and offers no Addigy one", async () => {
  const jamf = { ...connection, id: 8, name: "Main", provider: "jamf", organizationId: null };
  answers["/mdm/connections"] = [connection, jamf];
  show(<CompliancePage />);
  const picker = await screen.findByRole("combobox");
  await waitFor(() => expect(within(picker).getAllByRole("option").map((o) => o.textContent)).toEqual(["Main"]));
  const asked = vi.mocked(fetch).mock.calls.map(([url]) => String(url)).filter((url) => url.includes("/evidence/report"));
  expect(asked.length).toBeGreaterThan(0);
  expect(asked.every((url) => url.includes("connectionID=8"))).toBe(true);
});
