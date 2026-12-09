import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router";
import { LoonLogo } from "@/components/icons/LoonLogo";
import { VersionBadge } from "@/features/auth/VersionBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/config/api";
import { useAuthStore } from "@/features/auth/store";
import { useLocale } from "@/i18n/LocaleContext";

const MIN_PASSWORD_LENGTH = 12;

/** The claim token the macOS app's shell defines in its own window before the page runs
 *  (docs/macos-app.md), or null: always in a browser, the container's included. */
function hostClaimToken(): string | null {
  const token = (globalThis as typeof globalThis & { looninspectSetupClaimToken?: unknown }).looninspectSetupClaimToken;
  return typeof token === "string" && token !== "" ? token : null;
}

export function SetupPage() {
  const { t } = useLocale();
  const navigate = useNavigate();

  const status = useAuthStore((state) => state.status);
  const bootstrap = useAuthStore((state) => state.bootstrap);
  const completeSetup = useAuthStore((state) => state.completeSetup);

  // A token the host handed over is sent as if typed, and the field is not drawn.
  const [hostToken] = useState(hostClaimToken);
  const [claimToken, setClaimToken] = useState(hostToken ?? "");
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [share, setShare] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (status === "unknown") void bootstrap();
  }, [status, bootstrap]);

  if (status === "authenticated") return <Navigate to="/" replace />;
  // Someone already claimed this instance while this tab was open.
  if (status === "unauthenticated") return <Navigate to="/login" replace />;

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);

    // The password field carries minLength, so the browser normally catches this
    // before submit. Checking here too keeps the specific message available when
    // native validation is bypassed.
    if (password.length < MIN_PASSWORD_LENGTH) {
      setError(t.auth.passwordTooShort);
      setSubmitting(false);
      return;
    }

    try {
      // The checkbox rides along with the account creation. It used to be a second,
      // best-effort PUT fired only when the box was UNchecked — which was sound only
      // while an absent settings row meant "reveal". Consent defaults to off now, so
      // the yes is the answer that has to survive the trip, and a request the page is
      // allowed to swallow the failure of is not a place to put it.
      await completeSetup({ claimToken, email, displayName, password, shareCommunityData: share });
      navigate("/", { replace: true });
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 403) {
        setError(t.auth.invalidClaimToken);
      } else if (caught instanceof ApiError && caught.status === 409) {
        setError(t.auth.setupAlreadyDone);
      } else if (caught instanceof ApiError && caught.status === 422) {
        // Any field can fail server-side validation here, so report what the server
        // actually rejected instead of naming a field at random.
        setError(caught.detail ?? t.auth.validationFailed);
      } else {
        setError(t.auth.genericError);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 py-10 text-foreground">
      <div className="w-full max-w-md space-y-6">
        <div className="flex flex-col items-center gap-2 text-center">
          <LoonLogo className="h-8 w-8 text-foreground" />
          <h1 className="text-2xl font-bold tracking-tight">{t.auth.setupTitle}</h1>
          <p className="text-sm text-muted-foreground">{t.auth.setupDescription}</p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border bg-card p-6">
          {hostToken === null && (
            <div className="space-y-2">
              <label htmlFor="claimToken" className="text-sm font-medium">
                {t.auth.claimToken}
              </label>
              <Input
                id="claimToken"
                required
                autoFocus
                autoComplete="off"
                spellCheck={false}
                value={claimToken}
                onChange={(event) => setClaimToken(event.target.value)}
              />
              <p className="text-xs text-muted-foreground">{t.auth.claimTokenHelp}</p>
              <pre className="overflow-x-auto rounded-md border bg-muted/40 px-3 py-2 text-xs">
                docker compose logs app | grep &quot;claim token&quot;
              </pre>
            </div>
          )}

          <div className="space-y-2">
            <label htmlFor="displayName" className="text-sm font-medium">
              {t.auth.displayName}
            </label>
            <Input
              id="displayName"
              required
              autoFocus={hostToken !== null}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="email" className="text-sm font-medium">
              {t.auth.email}
            </label>
            <Input
              id="email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="password" className="text-sm font-medium">
              {t.auth.password}
            </label>
            <Input
              id="password"
              type="password"
              autoComplete="new-password"
              required
              minLength={MIN_PASSWORD_LENGTH}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <p className="text-xs text-muted-foreground">{t.auth.passwordHelp}</p>
          </div>

          <div className="space-y-2">
            <label className="flex items-start gap-2 rounded-md border border-input p-3">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={share}
                onChange={(event) => setShare(event.target.checked)}
              />
              <span className="text-xs text-muted-foreground">
                {t.auth.sharingChoice}
                {/* What "pseudonymous" costs, inside the label: it is part of what the box consents to. */}
                <span className="mt-1 block">{t.auth.sharingChoiceDetail}</span>
              </span>
            </label>
            {/* The update check (#819), said beside the sharing choice: a statement, not a choice, so outside its label. */}
            <p className="px-1 text-xs text-muted-foreground">{t.updateCheckNotice.setup}</p>
          </div>

          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}

          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting ? t.auth.creating : t.auth.createAdmin}
          </Button>
        </form>

        <VersionBadge />
      </div>
    </div>
  );
}
