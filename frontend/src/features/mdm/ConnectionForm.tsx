import { useEffect, useState, type FormEvent } from "react";
import { CheckCircle2, Info, Loader2, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/config/api";
import { createConnection, getProviders, testConnection, updateConnection } from "@/features/mdm/api";
import { mdmName } from "@/features/mdm/provider";
import type {
  MdmConnection,
  MdmConnectionInput,
  MdmProviderType,
  PatchManagementProvider,
  ProviderCredentialField,
  ProviderInfo,
  TokenCacheMode
} from "@/features/mdm/types";
import { TOKEN_CACHE_MODES, tokenCacheModeOf } from "@/features/mdm/signInReuse";
import { useLocale } from "@/i18n/LocaleContext";

interface ConnectionFormProps {
  connection?: MdmConnection;
  deleting?: boolean;
  onSaved: () => void;
  onCancel: () => void;
  /** Told when a save is sent and when it is answered: until then no other form may take this one's place. */
  onSaving?: (saving: boolean) => void;
}

// Addigy's own address, which every organization shares: the organization is a field of its own.
const ADDIGY_BASE_URL = "https://api.addigy.com";

const inputClasses =
  "w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

type TestStatus = "idle" | "testing" | "success" | "failure";

function toCamel(key: string): string {
  return key.replace(/_([a-zA-Z0-9])/g, (_, c: string) => c.toUpperCase());
}

/** Mirrors `_same_base_url` in api/connections.py: only the trailing slash is erased,
 *  because that is the one difference the Jamf client itself erases. Kept as narrow as
 *  the server's rule on purpose — a looser comparison here would let the form promise a
 *  save the server then refuses. */
function sameBaseUrl(supplied: string, stored: string): boolean {
  return supplied.trim().replace(/\/+$/, "") === stored.trim().replace(/\/+$/, "");
}

export function ConnectionForm({ connection: current, deleting, onSaved, onCancel, onSaving }: ConnectionFormProps) {
  const { t, locale } = useLocale();
  const patchProviderLabels = t.connectionForm.patchProviderLabels;
  // Keep the identity of an edit even if the row disappears on a refresh (#1356).
  const [opened] = useState(current);
  const [notFound, setNotFound] = useState(false);
  const connection = current ?? opened;
  const deleted = notFound || Boolean(opened && !current);

  const [name, setName] = useState(connection?.name ?? "");
  const [provider, setProvider] = useState<MdmProviderType>(connection?.provider ?? "jamf");
  const [baseUrl, setBaseUrl] = useState(connection?.baseUrl ?? "");
  const [credentials, setCredentials] = useState<Record<string, string>>({});
  const [patchManagementProvider, setPatchManagementProvider] = useState<PatchManagementProvider>(
    connection?.patchManagementProvider ?? "none"
  );
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [showAdvanced, setShowAdvanced] = useState(false);
  const [userAgentOverride, setUserAgentOverride] = useState(connection?.userAgentOverride ?? "");
  // What the override was when this form opened. `connection` cannot say that at a Save: the page puts a
  // newer row there whenever it reads its connections again, and this form keeps what it opened with.
  const [openedOverride] = useState(userAgentOverride);
  const [sweepPageSize, setSweepPageSize] = useState<number>(connection?.sweepPageSize ?? 400);
  const [tokenCacheMode, setTokenCacheMode] = useState<TokenCacheMode>(tokenCacheModeOf(connection));
  const [capabilityDevices, setCapabilityDevices] = useState(connection?.capabilityDevices ?? true);
  const [capabilityUsers, setCapabilityUsers] = useState(connection?.capabilityUsers ?? false);
  const [capabilityJamfPro, setCapabilityJamfPro] = useState(connection?.capabilityJamfPro ?? false);
  // Webhooks are not set here any more (#406): receiving and the secret live under Set
  // up on the connection's Webhook collection, beside the address and the header Jamf
  // Pro needs. This form neither shows nor sends either, so saving it cannot undo a
  // change made there from a copy of the connection read before it.

  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  // Apart from `error`, which every Save clears. An empty list is an answer and does not set it.
  const [providersFailed, setProvidersFailed] = useState(false);
  const [credentialsJsonMode, setCredentialsJsonMode] = useState(false);
  const [credentialsJson, setCredentialsJson] = useState("");
  const [jsonParseError, setJsonParseError] = useState<string | null>(null);

  const [showPrivileges, setShowPrivileges] = useState(false);

  const [testStatus, setTestStatus] = useState<TestStatus>("idle");
  const [testMessage, setTestMessage] = useState<string | null>(null);
  const [testDetail, setTestDetail] = useState<string | null>(null);
  const [showTestDetail, setShowTestDetail] = useState(false);

  useEffect(() => {
    getProviders()
      .then(setProviders)
      .catch(() => setProvidersFailed(true));
  }, []);

  const credentialFields: ProviderCredentialField[] =
    providers.find((p) => p.provider === provider)?.credentialFields ?? [];
  const requiredPrivileges: string[] =
    providers.find((p) => p.provider === provider)?.requiredPrivileges ?? [];
  // The server lists an MDM only while it will contact it, so a preview that is off is not offered. A saved
  // connection keeps its own: which MDM a connection reads is what it is, and is never changed.
  const providerOptions: MdmProviderType[] = connection
    ? [connection.provider]
    : [...new Set<MdmProviderType>(["jamf", ...providers.map((p) => p.provider)])];
  const addigy = provider === "addigy";
  const wording = addigy
    ? {
        scope: t.connectionForm.addigy.scope, show: t.connectionForm.addigy.showPermissions,
        hide: t.connectionForm.addigy.hidePermissions, intro: t.connectionForm.addigy.permissionsIntro,
        exact: t.connectionForm.addigy.token, proves: t.connectionForm.addigy.testProves,
        userAgent: t.connectionForm.addigy.userAgentHint
      }
    : {
        scope: t.common.computersOnlyScope, show: t.connectionForm.showPrivileges, hide: t.connectionForm.hidePrivileges,
        intro: t.connectionForm.privilegesIntro, exact: t.connectionForm.privilegesExactNames,
        proves: t.connectionForm.testProvesOnlyAuth, userAgent: t.connectionForm.userAgentHint
      };

  function chooseProvider(next: MdmProviderType) {
    setProvider(next);
    setCredentials({});
    // The last test was of the other MDM, and so were its details.
    setTestStatus("idle");
    setTestMessage(null);
    setTestDetail(null);
    setShowTestDetail(false);
    // Jamf's own two, which another MDM's form neither shows nor may save.
    if (next !== "jamf") {
      setPatchManagementProvider("none");
      setCapabilityJamfPro(false);
    }
    // Filled in, and still editable: a typed address is the operator's.
    if (next === "addigy" && !baseUrl) setBaseUrl(ADDIGY_BASE_URL);
    if (next === "jamf" && baseUrl === ADDIGY_BASE_URL) setBaseUrl("");
  }

  function setCredentialField(key: string, value: string) {
    setCredentials((current) => ({ ...current, [key]: value }));
  }

  function handleCredentialsJsonChange(value: string) {
    setCredentialsJson(value);
    setJsonParseError(null);

    if (!value.trim()) return;

    try {
      const parsed = JSON.parse(value);
      let matchedAny = false;

      for (const [rawKey, rawValue] of Object.entries(parsed)) {
        if (typeof rawValue !== "string") continue;
        const camelKey = toCamel(rawKey);
        const field = credentialFields.find((f) => f.key === camelKey || f.key === rawKey);
        if (field) {
          setCredentialField(field.key, rawValue);
          matchedAny = true;
        }
      }

      if (typeof parsed.client_name === "string" && !name) setName(parsed.client_name);
      // Without the fields, "none of them is in that JSON" would blame the JSON.
      if (!matchedAny && !providersFailed) {
        setJsonParseError(t.connectionForm.jsonNoMatch(credentialFields.map((f) => f.key).join(", ")));
      }
    } catch {
      setJsonParseError(t.connectionForm.jsonParseError);
    }
  }

  async function handleTest() {
    setTestStatus("testing");
    setTestMessage(null);
    setTestDetail(null);
    setShowTestDetail(false);

    try {
      const result = await testConnection({
        connectionId: connection?.id,
        provider,
        baseUrl,
        ...(addigy
          ? { clientId: "", credentials: Object.fromEntries(Object.entries(credentials).filter(([, value]) => value)) }
          : { clientId: credentials.clientId ?? "", clientSecret: credentials.clientSecret || undefined }),
        // A cleared override tests the product default. Omission would reuse the saved override.
        userAgentOverride: userAgentOverride || (openedOverride ? null : undefined)
      });
      setTestStatus(result.success ? "success" : "failure");
      setTestMessage(result.message);
      setTestDetail(result.detail ?? null);
      // Addigy says whose token it is, so nobody has to look the ID up. Only into an empty box: an ID that was
      // typed and does not match is the mistake the test exists to show.
      if (result.organizationId && !credentials.organizationId && !connection) {
        setCredentialField("organizationId", result.organizationId);
      }
    } catch {
      setTestStatus("failure");
      setTestMessage(t.connectionForm.testRequestFailed);
    }
  }

  const canTest =
    Boolean(baseUrl) &&
    (addigy
      ? Boolean(credentials.apiToken) || connection?.credentialFieldsSet.includes("apiToken")
      : Boolean(credentials.clientId) &&
        (Boolean(credentials.clientSecret) || connection?.credentialFieldsSet.includes("clientSecret")));

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (deleted || deleting || submitting) return;
    setError(null);

    // The server refuses a URL change that would reuse the stored secret
    // (api/connections.py): moving a connection retargets a credential nothing can read
    // back, so whoever moves it has to prove they hold it. Repeated here because the
    // save path renders one generic message — a 422 the operator can't read leaves them
    // guessing at which field went wrong, and the honest answer is a specific one.
    const unproven =
      connection && !sameBaseUrl(baseUrl, connection.baseUrl)
        ? credentialFields.filter(
            (field) =>
              field.secret && connection.credentialFieldsSet.includes(field.key) && !credentials[field.key]
          )
        : [];
    if (unproven.length > 0) {
      setError(t.connectionForm.baseUrlChangeNeedsSecret(unproven.map((field) => field.label).join(", ")));
      return;
    }

    const filledCredentials = Object.fromEntries(
      Object.entries(credentials).filter(([, value]) => value)
    );
    // Saved without them, a retired connection would stay retired and this form would close as if it had worked. Until
    // this server says which credentials there are, none can have been typed.
    if (connection?.retiredAt && credentialFields.length === 0) {
      setError(providersFailed ? t.connectionForm.fieldsLoadFailed : t.connectionForm.loadingFields);
      return;
    }
    // An Addigy connection keeps which organization it was, so that one is not asked for again.
    const wanted = credentialFields.filter((field) => !connection?.credentialFieldsSet.includes(field.key));
    if (connection?.retiredAt && wanted.some((field) => !filledCredentials[field.key])) {
      setError(t.connectionForm.reconnectNeedsCredentials(wanted.map((field) => field.label).join(", ")));
      return;
    }

    setSubmitting(true);
    onSaving?.(true);

    const input: Partial<MdmConnectionInput> = {
      name,
      provider,
      baseUrl,
      patchManagementProvider,
      capabilityDevices,
      capabilityUsers,
      capabilityJamfPro
    };
    if (Object.keys(filledCredentials).length > 0) input.credentials = filledCredentials;
    // An edit sends it only when it was changed here. The server leaves alone what a save leaves out, so any
    // other save neither names the override in the audit entry nor undoes one saved since this form opened.
    // Emptied goes as null, which removes it: "" would be stored as it came.
    if (userAgentOverride !== (connection ? openedOverride : "")) input.userAgentOverride = userAgentOverride || null;
    // 400 is the default: stored as null so a connection that never deviated (or slid
    // back) keeps following the instance default if it ever moves.
    input.sweepPageSize = sweepPageSize === 400 ? null : sweepPageSize;
    input.tokenCacheMode = tokenCacheMode;

    try {
      if (connection) {
        await updateConnection(connection.id, input);
      } else {
        await createConnection(input as MdmConnectionInput);
      }
      onSaved();
    } catch (caught) {
      if (connection && caught instanceof ApiError && caught.status === 404) setNotFound(true);
      else setError(t.connectionForm.saveError);
    } finally {
      setSubmitting(false);
      onSaving?.(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border bg-card p-6">
      {deleted && connection && <p role="alert" className="text-sm text-destructive">{t.settings.connectionDeleted(connection.name)}</p>}
      {connection?.retiredAt && (
        <p className="text-sm text-muted-foreground">
          {t.connectionForm.reconnectHelp(new Date(connection.retiredAt).toLocaleDateString(locale))}
        </p>
      )}
      <div className="grid grid-cols-2 gap-4">
        <label className="space-y-1 text-sm">
          <span className="font-medium">{t.connectionForm.name}</span>
          <input className={inputClasses} value={name} onChange={(e) => setName(e.target.value)} required />
        </label>

        <label className="space-y-1 text-sm">
          <span className="font-medium">{t.connectionForm.provider}</span>
          <select
            className={inputClasses}
            value={provider}
            disabled={Boolean(connection)}
            onChange={(e) => chooseProvider(e.target.value as MdmProviderType)}
          >
            {providerOptions.map((option) => (
              <option key={option} value={option}>
                {mdmName(option)}
              </option>
            ))}
          </select>
        </label>

        <label className="col-span-2 space-y-1 text-sm">
          <span className="font-medium">{t.connectionForm.baseUrl}</span>
          <input
            className={inputClasses}
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder={addigy ? ADDIGY_BASE_URL : t.connectionForm.baseUrlPlaceholder}
            required
          />
        </label>
      </div>

      <div className="space-y-2 rounded-md border p-3">
        {/* Above the switch, so both ways of entering a credential have it: neither works without the fields. */}
        {providersFailed && (
          <p role="alert" className="text-sm text-destructive">
            {t.connectionForm.fieldsLoadFailed}
          </p>
        )}
        <div className="flex items-center justify-between">
          <span className="text-sm font-medium">{t.connectionForm.credentials}</span>
          {/* Jamf Pro hands out its client as JSON; Addigy shows a token to copy. */}
          {!addigy && (
            <button
              type="button"
              className="text-xs font-medium text-primary underline-offset-2 hover:underline"
              onClick={() => setCredentialsJsonMode((current) => !current)}
            >
              {credentialsJsonMode ? t.connectionForm.enterManually : t.connectionForm.pasteJson}
            </button>
          )}
        </div>

        {credentialsJsonMode && !addigy ? (
          <div className="space-y-1">
            <textarea
              className={`${inputClasses} h-24 font-mono text-xs`}
              placeholder={t.connectionForm.jsonPlaceholder}
              value={credentialsJson}
              onChange={(e) => handleCredentialsJsonChange(e.target.value)}
            />
            {jsonParseError && <p className="text-xs text-destructive">{jsonParseError}</p>}
            {!jsonParseError && Object.keys(credentials).length > 0 && (
              <p className="text-xs text-muted-foreground">{t.connectionForm.jsonParsedHint}</p>
            )}
          </div>
        ) : credentialFields.length === 0 ? (
          !providersFailed && <p className="text-xs text-muted-foreground">{t.connectionForm.loadingFields}</p>
        ) : (
          <div className="grid grid-cols-2 gap-4">
            {credentialFields.map((field) => connection?.organizationId && field.key === "organizationId" ? (
              <div key={field.key} className="space-y-1 text-sm">
                <span className="font-medium">{field.label}</span>
                <p className="break-all font-mono text-xs">{connection.organizationId}</p>
                <p className="text-xs text-muted-foreground">{t.connectionForm.addigy.organizationFixed}</p>
              </div>
            ) : (
              <label key={field.key} className="space-y-1 text-sm">
                <span className="font-medium">
                  {field.label}
                  {connection?.credentialFieldsSet.includes(field.key) && (
                    <span className="ml-1 text-xs text-muted-foreground">{t.connectionForm.setLeaveBlank}</span>
                  )}
                </span>
                <input
                  type={field.secret ? "password" : "text"}
                  className={inputClasses}
                  value={credentials[field.key] ?? ""}
                  onChange={(e) => setCredentialField(field.key, e.target.value)}
                />
              </label>
            ))}
          </div>
        )}

        {/* The scope this connection reads (#232), beside the privilege hint below:
            v0 is computers only, so an admin sees the boundary at the moment they
            are granting access rather than discovering it in a lower device count
            after the first sweep. Always shown, not folded into the toggle below --
            the privileges are setup-time detail; this is the fact that matters
            whether or not that detail is ever opened. */}
        <p className="text-xs text-muted-foreground">{wording.scope}</p>
        {addigy && <p className="text-xs text-muted-foreground">{wording.exact}</p>}

        {/* The privileges the credentials will need on the other side, served by
            /api/mdm/providers rather than written out here: this is the second place an
            operator could read them and the first place they will, and a list kept in
            the form would be free to drift from the endpoints the client calls. Behind
            a toggle because it is setup-time reading; the sentence about what "Test
            connection" actually proves is not, so it stays visible below. */}
        {requiredPrivileges.length > 0 && (
          <div className="space-y-1 pt-1">
            <button
              type="button"
              className="text-xs font-medium text-primary underline-offset-2 hover:underline"
              onClick={() => setShowPrivileges((current) => !current)}
            >
              {showPrivileges ? wording.hide : wording.show}
            </button>
            {showPrivileges && (
              <div className="space-y-2 rounded-md border p-3 text-xs text-muted-foreground">
                <p>{wording.intro}</p>
                <ul className="list-disc space-y-0.5 pl-4 font-mono text-foreground">
                  {requiredPrivileges.map((privilege) => (
                    <li key={privilege}>{privilege}</li>
                  ))}
                </ul>
                {!addigy && <p>{wording.exact}</p>}
              </div>
            )}
          </div>
        )}

        <div className="flex items-center gap-3 pt-1">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={deleted || deleting || !canTest || testStatus === "testing"}
            onClick={handleTest}
          >
            {testStatus === "testing" ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" /> {t.connectionForm.testing}
              </>
            ) : (
              t.connectionForm.testConnection
            )}
          </Button>

          {testStatus === "success" && (
            <span className="flex items-center gap-1 text-sm text-green-600">
              <CheckCircle2 className="h-4 w-4" /> {testMessage}
            </span>
          )}
          {testStatus === "failure" && (
            <span className="flex items-center gap-1 text-sm text-destructive">
              <XCircle className="h-4 w-4" /> {testMessage}
            </span>
          )}

          {testDetail && (
            <button
              type="button"
              title={t.connectionForm.viewRawResponse}
              className="text-muted-foreground hover:text-foreground"
              onClick={() => setShowTestDetail((current) => !current)}
            >
              <Info className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Always shown, never only after a green tick: a role with no read privileges
            passes this test, because the token exchange is the one Jamf call that needs
            no privilege. The empty first sweep is otherwise the first hint. */}
        <p className="text-xs text-muted-foreground">{wording.proves}</p>

        {showTestDetail && testDetail && (
          <pre className="max-h-48 overflow-auto rounded-md bg-muted p-2 text-xs">{testDetail}</pre>
        )}

        {/* Beside the credentials the sign-in is exchanged for, not folded into Advanced
            settings (#412): each option says what it costs Jamf Pro, and that is the
            whole choice. */}
        {!addigy && <fieldset className="space-y-2 pt-2">
          <legend className="text-sm font-medium">{t.connectionForm.signInReuse.label}</legend>
          <p className="text-xs text-muted-foreground">{t.connectionForm.signInReuse.intro}</p>
          {TOKEN_CACHE_MODES.map((mode) => (
            <label key={mode} className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="tokenCacheMode"
                className="mt-1"
                value={mode}
                checked={tokenCacheMode === mode}
                onChange={() => setTokenCacheMode(mode)}
              />
              <span>
                <span className="font-medium">{t.connectionForm.signInReuse.modes[mode].label}</span>
                <span className="block text-xs text-muted-foreground">
                  {t.connectionForm.signInReuse.modes[mode].description}
                </span>
              </span>
            </label>
          ))}
        </fieldset>}
      </div>

      {!addigy && <div className="space-y-2">
        <span className="text-sm font-medium">{t.connectionForm.patchManagement}</span>
        <div className="flex gap-4">
          {(["none", "jamf"] as PatchManagementProvider[]).map((option) => (
            <label key={option} className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                name="patchManagementProvider"
                value={option}
                checked={patchManagementProvider === option}
                onChange={() => setPatchManagementProvider(option)}
              />
              {patchProviderLabels[option]}
            </label>
          ))}
          {/* Named but not selectable: the seam is visible, the service behind it is not
              live yet (#79). A stored value still shows as checked so an old row stays
              legible. */}
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            <input
              type="radio"
              name="patchManagementProvider"
              value="loonsecio"
              checked={patchManagementProvider === "loonsecio"}
              disabled
            />
            {patchProviderLabels.loonsecio}
            <span className="text-xs">{t.connectionForm.loonsecioComingSoon}</span>
          </label>
        </div>
      </div>}

      <div className="space-y-2">
        <button
          type="button"
          className="text-xs font-medium text-primary underline-offset-2 hover:underline"
          onClick={() => setShowAdvanced((current) => !current)}
        >
          {showAdvanced ? t.connectionForm.hideAdvancedSettings : t.connectionForm.advancedSettings}
        </button>

        {showAdvanced && (
          <div className="space-y-4 rounded-md border p-3">
            <label className="space-y-1 text-sm">
              <span className="font-medium">{t.connectionForm.userAgentOverride}</span>
              <input
                className={inputClasses}
                value={userAgentOverride}
                onChange={(e) => setUserAgentOverride(e.target.value)}
                placeholder={t.connectionForm.userAgentPlaceholder}
              />
              <p className="text-xs text-muted-foreground">{wording.userAgent}</p>
            </label>

            {!addigy && <label className="space-y-1 text-sm">
              <span className="font-medium">
                {t.connectionForm.sweepPageSize}: {sweepPageSize}
                {sweepPageSize === 400 ? ` ${t.connectionForm.sweepPageSizeDefault}` : ""}
              </span>
              <input
                type="range"
                min={100}
                max={1000}
                step={50}
                className="w-full"
                value={sweepPageSize}
                onChange={(e) => setSweepPageSize(Number(e.target.value))}
              />
              <p className="text-xs text-muted-foreground">{t.connectionForm.sweepPageSizeHint}</p>
            </label>}

            {!addigy && <div className="space-y-2">
              <span className="text-sm font-medium">{t.connectionForm.whatUsedFor}</span>
              <div className="grid grid-cols-2 gap-2">
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={capabilityDevices}
                    onChange={(e) => setCapabilityDevices(e.target.checked)}
                  />
                  {t.connectionForm.capabilityDevices}{" "}
                  <span className="text-xs text-muted-foreground">{t.connectionForm.crud}</span>
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={capabilityUsers}
                    onChange={(e) => setCapabilityUsers(e.target.checked)}
                  />
                  {t.connectionForm.capabilityUsers}{" "}
                  <span className="text-xs text-muted-foreground">{t.connectionForm.crud}</span>
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={capabilityJamfPro}
                    onChange={(e) => setCapabilityJamfPro(e.target.checked)}
                  />
                  {t.connectionForm.capabilityJamfPro}{" "}
                  <span className="text-xs text-muted-foreground">{t.connectionForm.readOnly}</span>
                </label>
              </div>

              <p className="text-xs text-muted-foreground">{t.connectionForm.webhooksMoved}</p>
            </div>}

            {connection && (
              <div className="space-y-1 text-xs text-muted-foreground">
                <p>
                  {t.connectionForm.lastSuccessfulAuth}{" "}
                  {connection.lastSuccessfulAuthAt
                    ? new Date(connection.lastSuccessfulAuthAt).toLocaleString(locale)
                    : t.connectionForm.never}
                </p>
                <p>
                  {t.connectionForm.credentialsRotated}{" "}
                  {connection.credentialsRotatedAt
                    ? new Date(connection.credentialsRotatedAt).toLocaleString(locale)
                    : t.connectionForm.never}
                  {connection.credentialsFingerprint &&
                    ` ${t.connectionForm.secretFingerprint(connection.credentialsFingerprint)}`}
                </p>
              </div>
            )}
          </div>
        )}
      </div>

      {error && <p className="text-sm text-destructive">{error}</p>}

      <div className="flex gap-2">
        <Button type="submit" disabled={deleted || deleting || submitting}>
          {connection ? t.connectionForm.saveChanges : t.connectionForm.addConnectionButton}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel} disabled={submitting}>
          {t.connectionForm.cancel}
        </Button>
      </div>
    </form>
  );
}
