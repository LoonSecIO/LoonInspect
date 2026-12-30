import { useCallback, useEffect, useState, type FormEvent } from "react";
import { KeyRound, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/config/api";
import {
  createAccount,
  listAccounts,
  removeAccountPasskeys,
  removeSecondFactor,
  resetPassword,
  updateAccount
} from "@/features/accounts/api";
import { MfaPolicyControl } from "@/features/accounts/MfaPolicyControl";
import { sentence } from "@/features/accounts/twoStep";
import { ROLES, type Account, type CreateAccountInput } from "@/features/accounts/types";
import { useAuthStore } from "@/features/auth/store";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { useLocale } from "@/i18n/LocaleContext";

export function AccountsPage() {
  const { t, locale } = useLocale();
  const canWrite = useHasPermission(PERMISSIONS.ACCOUNT_WRITE);
  const currentUserId = useAuthStore((state) => state.user?.id);

  const [accounts, setAccounts] = useState<Account[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // The draft lives only as long as the form. Only a refused create keeps it (#1358).
  const [draft, setDraft] = useState<CreateAccountInput | null>(null);
  // Render the fallback in the language on screen, even if it changed during the request.
  const [createError, setCreateError] = useState<{ detail: string | null } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  /** The open reset form: its account, and the password typed for it. One value, so that the text
   *  goes when the form closes or opens on another account (#1338). */
  const [resetFor, setResetFor] = useState<{ id: string; password: string } | null>(null);
  const [removeFor, setRemoveFor] = useState<string | null>(null);
  const [passkeysFor, setPasskeysFor] = useState<string | null>(null);

  /** The one read of the list, as a promise chain rather than `await`: the first read is
   *  started by the effect below, and an effect body is the one place React asks callers
   *  not to set state (#15). `loading` starts true, so only `refresh` turns it back on —
   *  there, a click is what asked for the re-read.
   *
   *  Held against the dictionary — the failure line is written in it — so a language switch
   *  re-reads (#479); `live` is how the effect drops a read that switch superseded, leaving
   *  the language just left unable to write the last word. A click's re-read is not the
   *  effect's, is not what the switch replaces, and passes none. */
  const load = useCallback(
    (live: () => boolean = () => true): Promise<void> =>
      listAccounts()
        .then((rows) => {
          if (live()) setAccounts(rows);
        })
        .catch(() => {
          if (live()) setError(t.accounts.errorLoading);
        })
        .finally(() => {
          if (live()) setLoading(false);
        }),
    [t]
  );

  function refresh(): Promise<void> {
    setLoading(true);
    return load();
  }

  // A language switch re-runs the read below, and the page has to read as asking rather than
  // leave the previous language's answer standing as this one's. Adjusted during the render
  // that moved the locale, keyed on the effect's whole dependency array — the frontend rule
  // in CONTRIBUTING.md, and the reason it is there (#479).
  const [asked, setAsked] = useState({ load });
  if (asked.load !== load) {
    setAsked({ load });
    setLoading(true);
    setError(null);
    if (createError?.detail) setCreateError(null);
  }

  useEffect(() => {
    let cancelled = false;
    void load(() => !cancelled);
    return () => {
      cancelled = true;
    };
  }, [load]);

  /** The server is the authority on every guard here — it refuses self-disable, self
   *  demotion, and removing the last admin regardless of what the UI allows. Surfacing
   *  its message rather than a generic one is what makes those refusals learnable. */
  function conflictDetail(caught: unknown): string | null {
    return caught instanceof ApiError && caught.status === 409 && caught.detail ? caught.detail : null;
  }

  function reportError(caught: unknown, fallback: string) {
    setError(conflictDetail(caught) ?? fallback);
  }

  async function handleCreate(event: FormEvent) {
    event.preventDefault();
    if (!draft || submitting) return;
    setSubmitting(true);
    setCreateError(null);
    try {
      await createAccount(draft);
      setDraft(null);
      setError(null);
      await refresh();
    } catch (caught) {
      setCreateError({ detail: conflictDetail(caught) });
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleRole(account: Account, role: string) {
    const roles = account.roles.includes(role)
      ? account.roles.filter((value) => value !== role)
      : [...account.roles, role];

    setBusyId(account.id);
    setError(null);
    try {
      await updateAccount(account.id, { roles });
      await refresh();
    } catch (caught) {
      reportError(caught, t.accounts.errorUpdating);
    } finally {
      setBusyId(null);
    }
  }

  async function toggleStatus(account: Account) {
    setBusyId(account.id);
    setError(null);
    try {
      await updateAccount(account.id, {
        status: account.status === "active" ? "disabled" : "active"
      });
      await refresh();
    } catch (caught) {
      reportError(caught, t.accounts.errorUpdating);
    } finally {
      setBusyId(null);
    }
  }

  async function handleReset(event: FormEvent, account: Account, newPassword: string) {
    event.preventDefault();
    setBusyId(account.id);
    setError(null);
    try {
      await resetPassword(account.id, newPassword);
      // By now the open form may be another account's: that one stays, with what is typed in it.
      setResetFor((open) => (open?.id === account.id ? null : open));
      await refresh();
    } catch (caught) {
      reportError(caught, t.accounts.errorResetting);
    } finally {
      setBusyId(null);
    }
  }

  async function handleRemoveFactor(account: Account) {
    setBusyId(account.id);
    setError(null);
    try {
      await removeSecondFactor(account.id);
      setRemoveFor(null);
      await refresh();
    } catch (caught) {
      setError(sentence(caught, t.accounts.errorRemovingFactor));
    } finally {
      setBusyId(null);
    }
  }

  /** Every passkey of another account (#955), the way its second factor goes: its sessions end too. */
  async function handleRemovePasskeys(account: Account) {
    setBusyId(account.id);
    setError(null);
    try {
      await removeAccountPasskeys(account.id);
      setPasskeysFor(null);
      await refresh();
    } catch (caught) {
      setError(sentence(caught, t.accounts.errorRemovingPasskeys));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-sm font-medium text-muted-foreground">{t.settings.eyebrow}</p>
          <h1 className="text-3xl font-bold tracking-tight">{t.accounts.title}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{t.accounts.description}</p>
        </div>
        {canWrite && !draft && (
          <Button disabled={submitting} onClick={() => setDraft({ displayName: "", email: "", password: "", roles: ["viewer"] })}>
            {t.accounts.addAccount}
          </Button>
        )}
      </div>

      {error && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}

      {canWrite && draft && (
        <form onSubmit={handleCreate} className="space-y-4 rounded-lg border bg-card p-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <label htmlFor="newDisplayName" className="text-sm font-medium">
                {t.accounts.displayName}
              </label>
              <Input
                id="newDisplayName"
                required
                disabled={submitting}
                value={draft.displayName}
                onChange={(event) => setDraft({ ...draft, displayName: event.target.value })}
              />
            </div>
            <div className="space-y-2">
              <label htmlFor="newEmail" className="text-sm font-medium">
                {t.accounts.email}
              </label>
              <Input
                id="newEmail"
                type="email"
                required
                disabled={submitting}
                value={draft.email}
                onChange={(event) => setDraft({ ...draft, email: event.target.value })}
              />
            </div>
            <div className="space-y-2">
              <label htmlFor="newPassword" className="text-sm font-medium">
                {t.accounts.initialPassword}
              </label>
              <Input
                id="newPassword"
                type="password"
                required
                minLength={12}
                autoComplete="new-password"
                disabled={submitting}
                value={draft.password}
                onChange={(event) => setDraft({ ...draft, password: event.target.value })}
              />
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-sm font-medium">{t.accounts.roles}</p>
            <div className="flex flex-wrap gap-2">
              {ROLES.map((role) => (
                <button
                  key={role}
                  type="button"
                  disabled={submitting}
                  aria-pressed={draft.roles.includes(role)}
                  onClick={() => setDraft({
                    ...draft,
                    roles: draft.roles.includes(role)
                      ? draft.roles.filter((value) => value !== role)
                      : [...draft.roles, role]
                  })}
                  className={
                    draft.roles.includes(role)
                      ? "rounded-md border border-primary bg-primary/10 px-2 py-1 text-xs font-medium"
                      : "rounded-md border border-input px-2 py-1 text-xs text-muted-foreground hover:bg-accent"
                  }
                >
                  {role}
                </button>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">{t.accounts.passwordHint}</p>
          </div>

          {createError && <p role="alert" className="text-sm text-destructive">{createError.detail ?? t.accounts.errorCreating}</p>}
          <div className="flex gap-2">
            <Button type="submit" disabled={submitting}>
              {submitting ? t.accounts.creating : t.accounts.create}
            </Button>
            <Button type="button" variant="outline" disabled={submitting} onClick={() => { setDraft(null); setCreateError(null); }}>
              {t.accounts.cancel}
            </Button>
          </div>
        </form>
      )}

      <MfaPolicyControl />

      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/30 text-left text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">{t.accounts.tableName}</th>
              <th className="px-4 py-2 font-medium">{t.accounts.tableRoles}</th>
              <th className="px-4 py-2 font-medium">{t.accounts.tableStatus}</th>
              <th className="px-4 py-2 font-medium">{t.accounts.tableLastLogin}</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td className="px-4 py-4 text-muted-foreground" colSpan={5}>
                  {t.accounts.loading}
                </td>
              </tr>
            )}
            {accounts.map((account) => {
              const isSelf = account.id === currentUserId;
              return (
                <tr key={account.id} className="border-b align-top last:border-0">
                  <td className="px-4 py-3">
                    <div className="font-medium">
                      {account.displayName}
                      {isSelf && (
                        <span className="ml-2 rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                          {t.accounts.you}
                        </span>
                      )}
                      {account.isBreakGlass && (
                        <span
                          title={t.accounts.breakGlassHint}
                          className="ml-2 inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-xs text-amber-600 dark:text-amber-400"
                        >
                          <ShieldAlert className="h-3 w-3" />
                          {t.accounts.breakGlass}
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-muted-foreground">{account.email}</div>
                  </td>

                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1">
                      {ROLES.map((role) => {
                        const held = account.roles.includes(role);
                        if (!canWrite) {
                          return held ? (
                            <span key={role} className="rounded-md border px-2 py-0.5 text-xs">
                              {role}
                            </span>
                          ) : null;
                        }
                        return (
                          <button
                            key={role}
                            type="button"
                            disabled={busyId === account.id}
                            onClick={() => toggleRole(account, role)}
                            className={
                              held
                                ? "rounded-md border border-primary bg-primary/10 px-2 py-0.5 text-xs font-medium disabled:opacity-50"
                                : "rounded-md border border-input px-2 py-0.5 text-xs text-muted-foreground hover:bg-accent disabled:opacity-50"
                            }
                          >
                            {role}
                          </button>
                        );
                      })}
                    </div>
                  </td>

                  <td className="px-4 py-3">
                    <span
                      className={
                        account.status === "active"
                          ? "rounded bg-emerald-500/15 px-2 py-0.5 text-xs text-emerald-600 dark:text-emerald-400"
                          : "rounded bg-muted px-2 py-0.5 text-xs text-muted-foreground"
                      }
                    >
                      {account.status === "active" ? t.accounts.active : t.accounts.disabled}
                    </span>
                  </td>

                  <td className="px-4 py-3 text-xs">{account.lastLoginAt ? new Date(account.lastLoginAt).toLocaleString(locale) : "—"}</td>

                  <td className="px-4 py-3">
                    {canWrite && (
                      <div className="flex flex-col items-end gap-2">
                        <div className="flex flex-wrap justify-end gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busyId === account.id || isSelf}
                            title={isSelf ? t.accounts.cannotResetSelf : undefined}
                            onClick={() => setResetFor(resetFor?.id === account.id ? null : { id: account.id, password: "" })}
                          >
                            <KeyRound className="mr-1 h-3 w-3" />
                            {t.accounts.resetPassword}
                          </Button>
                          {account.mfaEnrolled && (
                            <Button variant="outline" size="sm" disabled={busyId === account.id} onClick={() => setRemoveFor(removeFor === account.id ? null : account.id)}>
                              {t.accounts.removeFactor}
                            </Button>
                          )}
                          {account.passkeys > 0 && !isSelf && (
                            <Button variant="outline" size="sm" disabled={busyId === account.id} onClick={() => setPasskeysFor(passkeysFor === account.id ? null : account.id)}>
                              {t.accounts.removePasskeys(account.passkeys)}
                            </Button>
                          )}
                          <Button
                            variant={account.status === "active" ? "destructive" : "outline"}
                            size="sm"
                            disabled={busyId === account.id || isSelf}
                            title={isSelf ? t.accounts.cannotDisableSelf : undefined}
                            onClick={() => toggleStatus(account)}
                          >
                            {account.status === "active" ? t.accounts.disable : t.accounts.enable}
                          </Button>
                        </div>

                        {removeFor === account.id && (
                          <div className="flex max-w-md items-center justify-end gap-2">
                            <span className="text-xs text-muted-foreground">{t.accounts.removeFactorConfirm(account.email)}</span>
                            <Button variant="destructive" size="sm" disabled={busyId === account.id} onClick={() => handleRemoveFactor(account)}>
                              {t.accounts.confirm}
                            </Button>
                          </div>
                        )}
                        {passkeysFor === account.id && (
                          <div className="flex max-w-md items-center justify-end gap-2">
                            <span className="text-xs text-muted-foreground">{t.accounts.removePasskeysConfirm(account.email)}</span>
                            <Button variant="destructive" size="sm" disabled={busyId === account.id} onClick={() => handleRemovePasskeys(account)}>
                              {t.accounts.confirm}
                            </Button>
                          </div>
                        )}
                        {resetFor?.id === account.id && (
                          <form
                            onSubmit={(event) => handleReset(event, account, resetFor.password)}
                            className="flex items-center gap-2"
                          >
                            <Input
                              type="password"
                              required
                              minLength={12}
                              autoComplete="new-password"
                              placeholder={t.accounts.newPassword}
                              value={resetFor.password}
                              onChange={(event) => setResetFor({ id: account.id, password: event.target.value })}
                              className="h-9 w-56"
                            />
                            <Button type="submit" size="sm" disabled={busyId === account.id}>
                              {t.accounts.confirm}
                            </Button>
                          </form>
                        )}
                        {resetFor?.id === account.id && account.passkeys > 0 && (
                          <p className="max-w-md text-right text-xs text-muted-foreground">
                            {t.accounts.resetRemovesPasskeys(account.passkeys)}
                          </p>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <p className="text-xs text-muted-foreground">{t.accounts.disableHint}</p>
    </section>
  );
}
