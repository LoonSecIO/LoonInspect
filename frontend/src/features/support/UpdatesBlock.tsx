import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { ExternalLink } from "@/components/ui/external-link";
import { SUPPORT_LINKS } from "@/features/support/links";
import { getUpdateStatus, type UpdateReason, type UpdateStatusResponse, type VersionResponse } from "@/features/system/api";
import { askToUpdate, lastUpdate, updateHere, useFeedOffersNothingNewer } from "@/features/system/inAppUpdate";
import { type BodyView, describeSends, describeUpdate, shellSafeTag, type Unsent, UPDATES_ANCHOR, upgradeCommands } from "@/features/system/updateStatus";
import { useLocale } from "@/i18n/LocaleContext";

/** `readAt`: when the status arrived, which a next check already past is judged against. */
type Loaded = { state: "ready"; status: UpdateStatusResponse; readAt: number } | { state: "failed" } | null;

function formatInstant(value: string | null): string | null {
  return value ? new Date(value).toLocaleString() : null;
}

/** One body as the JSON text sent, to read and copy, or the sentence that says why there is none. */
function BodySlot({ label, view, none }: { label: string; view: BodyView; none: Record<Unsent, string> }) {
  return (
    <figure className="min-w-0 space-y-1">
      <figcaption className="text-xs text-muted-foreground">{label}</figcaption>
      {"json" in view ? (
        <pre className="overflow-x-auto rounded-md border bg-background px-3 py-2 font-mono text-xs leading-relaxed">{view.json}</pre>
      ) : (
        <p className="text-sm text-muted-foreground">{none[view.none]}</p>
      )}
    </figure>
  );
}

/**
 * Settings › Support › **Updates** (#407): this build, the latest published release, when
 * the check last ran, what the answer is — and, when it could not answer, why
 * (`docs/diagnosability.md` rule 1). Then what the check sends (#819): to whom, when, and the
 * literal bodies of the last check and the next, so nobody learns them from a traffic capture.
 * The banner and the Needs Attention row both link here, because this is where the upgrade
 * steps are: for a container, the dump first, then the release tag, then the build; for
 * LoonInspect.app (#820), its own, the newer disk image onto Applications, and never a compose
 * command. The read's `kind` says which, and which sentences are true, so the help and the
 * steps wait for it. Updating stays outside the page: nothing here runs anything, and reading
 * the block asks no one.
 *
 * Rendered only for readers who hold SYSTEM_READ, like the banner: whether an instance is
 * behind is the sensitive half of the version question (`backend/app/api/system.py`).
 *
 * In LoonInspect.app (#1088) it says what this page can do about an update, as the shell tells it: in the app's own
 * window, where its updater started, Check for Updates… (the action the icon beside the version and the banner share),
 * what the last update did, and the finding's sentence when the signed feed does not offer the release the update
 * service names; otherwise why the steps by hand are the way. `installed`: the app's version, from Support's read.
 *
 * Where an organization manages LoonInspect's updates with a configuration profile (#1115, reason `managed`), the app's
 * block says so instead: the version installed, who updates it and the next step, and no steps by hand or button that
 * would put a second copy beside the one IT installed.
 */
export function UpdatesBlock({ installed = null }: { installed?: VersionResponse | null }) {
  const { t } = useLocale();
  const tu = t.support.updates;
  const [loaded, setLoaded] = useState<Loaded>(null);
  const notOffered = useFeedOffersNothingNewer();

  useEffect(() => {
    let cancelled = false;
    getUpdateStatus()
      .then((status) => {
        if (!cancelled) setLoaded({ state: "ready", status, readAt: Date.now() });
      })
      .catch(() => {
        if (!cancelled) setLoaded({ state: "failed" });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const status = loaded?.state === "ready" ? loaded.status : null;
  const view = status ? describeUpdate(status) : null;
  const sends = loaded?.state === "ready" ? describeSends(loaded.status, loaded.readAt) : null;
  // From LoonInspect.app, its own words wherever the container's are false for it; the rest are the container's.
  const app = status?.kind === "mac-app";
  const managed = status?.reason === "managed";
  const ta = tu.app;
  const own: Partial<Record<UpdateReason, string>> = app ? ta.reasons : {};
  const ts = app ? { ...tu.sends, ...ta.sends, none: { ...tu.sends.none, ...ta.sends.none } } : tu.sends;
  const tag = view?.tag ?? null;
  const here = updateHere();
  const last = lastUpdate();
  const named = (version: string, build: string) => `${version} (${build})`;
  const attempt = !last
    ? ta.lastUpdate.none
    : last.installed
      ? ta.lastUpdate.installed(formatInstant(last.at) ?? last.at, named(last.asked, last.askedBuild), named(last.from, last.fromBuild))
      : ta.lastUpdate.notInstalled(formatInstant(last.at) ?? last.at, named(last.from, last.fromBuild), named(last.asked, last.askedBuild),
          named(last.now, last.nowBuild));
  const appVersion = app && installed?.appVersion?.trim();
  const thisBuild = appVersion ? `${appVersion}${installed?.appBuild?.trim() ? ` (${installed.appBuild.trim()})` : ""}` : status?.currentVersion;

  return (
    <div id={UPDATES_ANCHOR} className="scroll-mt-[calc(var(--app-chrome-h,4.25rem)+0.5rem)] space-y-3 rounded-lg border bg-card p-4">
      <h2 className="text-lg font-semibold">{tu.heading}</h2>
      {status && <p className="max-w-3xl text-sm text-muted-foreground">{app ? (managed ? ta.managed.help : ta.help) : tu.help}</p>}

      {loaded === null && <p className="text-sm text-muted-foreground">{tu.loading}</p>}
      {loaded?.state === "failed" && <p className="text-sm text-destructive">{tu.errorLoading}</p>}

      {status && view && (
        <>
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-xs text-muted-foreground">{tu.thisBuild}</dt>
              <dd className="font-mono text-xs">{thisBuild}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{tu.latestRelease}</dt>
              <dd>
                {tag && view.releaseUrl ? (
                  <ExternalLink href={view.releaseUrl}>{tag}</ExternalLink>
                ) : (
                  (tag ?? <span className="text-muted-foreground">{view.kind === "unknown" && view.reason === "no_release" ? tu.noneYet : "—"}</span>)
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{tu.lastChecked}</dt>
              <dd>{formatInstant(status.checkedAt) ?? <span className="text-muted-foreground">{tu.notChecked}</span>}</dd>
            </div>
          </dl>

          {/* The answer in one sentence, and for an unknown, its reason and next check. */}
          <p className={`max-w-3xl text-sm ${view.kind === "available" ? "font-medium" : ""}`}>
            {view.kind === "available"
              ? tag
                ? tu.available(tag)
                : tu.availableUntagged
              : view.kind === "current"
                ? tag
                  ? tu.current(tag)
                  : tu.currentUntagged
                : view.reason
                  ? app && managed
                    ? ta.managed.reason
                    : (own[view.reason] ?? tu.reasons[view.reason])
                  : tu.unknownNoReason}
          </p>

          {/* What this page can do about it, as the shell says (#1088); the steps by hand stay below, as before. Under an
              organization's profile (#1115), only what the last update did. */}
          {app && (!managed || last) && (
            <div className="max-w-3xl space-y-2 text-sm">
              {!managed && <p className="text-muted-foreground">{ta.here[here]}</p>}
              {!managed && here === "can" && view.kind === "available" && notOffered && <p className="font-medium">{ta.notOffered(tag)}</p>}
              {!managed && here === "can" && (
                <Button size="sm" onClick={askToUpdate}>
                  {t.system.checkForUpdates}
                </Button>
              )}
              {((!managed && here === "can") || last) && <p className="text-muted-foreground">{attempt}</p>}
            </div>
          )}
        </>
      )}

      {sends && (
        <div className="space-y-3 border-t pt-3">
          <h3 className="text-sm font-semibold">{ts.heading}</h3>
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs text-muted-foreground">{ts.host}</dt>
              <dd className="font-mono text-xs wrap-anywhere">{sends.host ?? ts.unreadableHost}</dd>
              <dd className="text-muted-foreground">{ts.shape[sends.provider]}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">{ts.nextCheck}</dt>
              {"at" in sends.owed ? (
                <>
                  <dd>{formatInstant(sends.owed.at)}</dd>
                  {sends.owed.due && <dd className="text-muted-foreground">{ts.owedNow}</dd>}
                </>
              ) : (
                <dd className="text-muted-foreground">{ts.none[sends.owed.none]}</dd>
              )}
            </div>
          </dl>
          <div className="grid gap-3 lg:grid-cols-2">
            <BodySlot label={ts.lastSent} view={sends.last} none={ts.none} />
            <BodySlot label={ts.nextSends} view={sends.next} none={ts.none} />
          </div>
        </div>
      )}

      {status && app && managed && (
        <div className="space-y-2 pt-1">
          <h3 className="text-sm font-semibold">{ta.managed.heading}</h3>
          <p className="max-w-3xl text-sm text-muted-foreground">{ta.managed.steps}</p>
        </div>
      )}

      {status && app && !managed && (
        <div className="space-y-2 pt-1">
          <h3 className="text-sm font-semibold">{ta.stepsHeading}</h3>
          <p className="max-w-3xl text-sm text-muted-foreground">{ta.stepsIntro}</p>
          <ol className="max-w-3xl list-decimal space-y-1 pl-5 text-sm">
            {ta.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          {/* The release's page, where the disk image is, built by the instance from the tag; the list of releases when the tag is not a release's. */}
          <p className="max-w-3xl text-sm">
            <ExternalLink href={status.releaseUrl ?? SUPPORT_LINKS.releases}>{status.releaseUrl ? ta.releasePage : tu.releasesPage}</ExternalLink>
          </p>
          <p className="max-w-3xl text-sm text-muted-foreground">{ta.inApp}</p>
          <p className="max-w-3xl text-sm text-muted-foreground">
            {ta.rollback} <ExternalLink href={SUPPORT_LINKS.macAppUpdates}>{ta.rollbackLink}</ExternalLink>
          </p>
          <p className="max-w-3xl text-xs text-muted-foreground">{ta.selfHostedOnly}</p>
        </div>
      )}

      {status && !app && (
        <div className="space-y-2 pt-1">
          <h3 className="text-sm font-semibold">{tu.stepsHeading}</h3>
          <p className="max-w-3xl text-sm text-muted-foreground">{tu.stepsIntro}</p>
          <pre className="overflow-x-auto rounded-md border bg-background px-3 py-2 font-mono text-xs leading-relaxed">
            {upgradeCommands(tag).join("\n")}
          </pre>
          {shellSafeTag(tag) === null && (
            <p className="max-w-3xl text-sm text-muted-foreground">
              {tu.tagPlaceholder}{" "}
              <ExternalLink href={SUPPORT_LINKS.releases}>{tu.releasesPage}</ExternalLink>
            </p>
          )}
          <p className="max-w-3xl text-sm text-muted-foreground">
            {tu.rollback} <ExternalLink href={SUPPORT_LINKS.rollbackDocs}>{tu.rollbackLink}</ExternalLink>
          </p>
          <p className="max-w-3xl text-xs text-muted-foreground">{tu.selfHostedOnly}</p>
        </div>
      )}
    </div>
  );
}
