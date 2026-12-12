import { useCallback, useEffect, useState } from "react";
import { useLocation } from "react-router";
import { Check, Copy, Globe, MessagesSquare, ShieldAlert, Bug } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ExternalLink } from "@/components/ui/external-link";
import { PERMISSIONS } from "@/features/auth/types";
import { useHasPermission } from "@/features/auth/store";
import { PATCH_POLICY_FEED_ANCHOR } from "@/features/support/patchPolicyFeed";
import { PatchPolicyFeedBlock } from "@/features/support/PatchPolicyFeedBlock";
import { StorageBlock } from "@/features/support/StorageBlock";
import { UpdatesBlock } from "@/features/support/UpdatesBlock";
import { useBuildVersion } from "@/features/system/useBuildVersion";
import { buildRows, copyableBuild, isMacApp } from "@/features/system/buildIdentity";
import { UPDATES_ANCHOR } from "@/features/system/updateStatus";
import {
  NOTES_URL,
  SECURITY_EMAIL,
  SLACK_CHANNEL,
  SUPPORT_LINKS,
  SUPPORT_REPO,
  WEBSITE_URL
} from "@/features/support/links";
import { useLocale } from "@/i18n/LocaleContext";

/** How long "Copied" stands before the button gives the word back. Matches the
 *  Overview status strip, which copies a job ID the same way. */
const COPIED_VISIBLE_MS = 2000;

/** Settings → Support: the security carve-out, the build string a report needs, and
 *  the two channels — in that order on purpose, because the carve-out is the only one
 *  of the three that costs something when it is read second (see the comment on it).
 *
 *  Gated on DEVICE_READ, like the seven other /settings routes that carry a permission
 *  (/settings/my-account is the one that does not; see routes.tsx for why DEVICE_READ
 *  and not a new permission). DEVICE_READ is the floor every authenticated role holds,
 *  so the route table shows a gate without locking a Viewer out of the page they reach
 *  when something is already broken. A reader with no session at all is answered on
 *  the login page instead.
 *
 *  It reads `/system/version` (via useBuildVersion) and, for a reader who holds
 *  SYSTEM_READ, `/system/update-status` for the Updates block (#407), and posts
 *  nothing. No ticketing, no contact form, no telemetry: LoonInspect is self-hosted and
 *  this page keeps that promise the way ErrorBoundary does.
 */
export function SupportPage() {
  const { t } = useLocale();
  const version = useBuildVersion();
  const build = copyableBuild(version, t.support);
  const canSeeUpdates = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const canReadApps = useHasPermission(PERMISSIONS.APP_READ);
  const { hash } = useLocation();

  // The banner's "how to update" and the Needs Attention row land on `#updates`. A
  // client-side navigation does not scroll to a hash by itself, so the page does.
  useEffect(() => {
    const anchor = hash.slice(1);
    if (anchor === UPDATES_ANCHOR || anchor === PATCH_POLICY_FEED_ANCHOR) document.getElementById(anchor)?.scrollIntoView();
  }, [hash, canReadApps, canSeeUpdates]);

  const [copied, setCopied] = useState(false);
  const copy = useCallback(() => {
    if (build === null) return;
    // Best-effort, like the Overview strip: an insecure origin or a browser that
    // refuses clipboard access leaves the string on screen to select by hand.
    void navigator.clipboard?.writeText(build).then(
      () => setCopied(true),
      () => undefined
    );
  }, [build]);

  useEffect(() => {
    if (!copied) return;
    const handle = window.setTimeout(() => setCopied(false), COPIED_VISIBLE_MS);
    return () => window.clearTimeout(handle);
  }, [copied]);

  return (
    <section className="space-y-6">
      <div>
        <p className="text-sm font-medium text-muted-foreground">{t.settings.eyebrow}</p>
        <h1 className="text-3xl font-bold tracking-tight">{t.support.title}</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{t.support.description}</p>
      </div>

      {/* First, above both channels, because reading order here is a safety property.
          Rendered, the old order put this heading below the fold on anything shorter
          than about 900px while "Open an issue" stayed fully visible — 1164px down a
          375x812 phone, and clipped at 800x450 — so the one reader who must not use
          the public tracker met the public tracker first and the carve-out second, or
          never. It fit on a 1440x900 laptop, which is why the order looked fine when
          it was written. On the day the repository goes public the cost of that is a
          vulnerability report sitting in a public issue, so it leads: still not a card
          among cards, still its own tint, just no longer something to scroll for. */}
      <div className="space-y-3 rounded-lg border border-destructive/40 bg-destructive/5 p-4">
        <div className="flex items-center gap-2">
          <ShieldAlert aria-hidden="true" className="h-4 w-4 text-destructive" />
          <h2 className="text-lg font-semibold">{t.support.securityHeading}</h2>
        </div>
        <p className="max-w-3xl text-sm text-muted-foreground">{t.support.securityBody}</p>
        <p className="max-w-3xl text-sm text-muted-foreground">
          {t.support.securityFallback(SECURITY_EMAIL, SLACK_CHANNEL)}
        </p>
        <div className="flex flex-wrap gap-x-6 gap-y-2 pt-1 text-sm">
          <ExternalLink href={SUPPORT_LINKS.privateReport}>
            {t.support.securityReport}
          </ExternalLink>
          <ExternalLink href={SUPPORT_LINKS.securityPolicy}>
            {t.support.securityPolicy}
          </ExternalLink>
        </div>
      </div>

      {/* Before the two channels, because it is the round trip every support
          conversation otherwise starts with: "which build?" */}
      <div className="space-y-3 rounded-lg border bg-card p-4">
        <h2 className="text-lg font-semibold">{t.support.buildHeading}</h2>
        <p className="max-w-3xl text-sm text-muted-foreground">{t.support.buildHelp}</p>
        <div className="flex flex-wrap items-center gap-2">
          <dl className="min-w-0 flex-1 space-y-2 rounded-md border bg-background px-3 py-2 text-sm">
            {version ? buildRows(version, t.support).map(([label, value]) => (
              <div key={label} className="flex flex-wrap justify-between gap-x-4 gap-y-1">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="break-all font-mono text-xs">{value}</dd>
              </div>
            )) : <div>—</div>}
          </dl>
          <Button variant="outline" size="sm" onClick={copy} disabled={build === null}>
            {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
            <span className="ml-2">{copied ? t.support.copied : t.support.copy}</span>
          </Button>
        </div>
        {build === null && (
          <p className="text-xs text-muted-foreground">{t.support.buildUnavailable}</p>
        )}
        {isMacApp(version) && (!version?.appVersion?.trim() || !version.appBuild?.trim()) && (
          <p className="text-xs text-muted-foreground">{t.support.appIdentityUnavailable}</p>
        )}
      </div>

      {/* Right after the build, because it is the next question about it: is this the
          latest release, and if not, how to get there with the dump taken first. */}
      {canSeeUpdates && <UpdatesBlock installed={version} />}

      {/* What the database holds and the clock each table is on (#786): the capacity
          question KNOWN_ISSUES §1–§3 answer with arithmetic, read from the instance. */}
      {canSeeUpdates && <StorageBlock />}

      {/* Whether LoonSec's patch-policy data has arrived and how old it is (#614): the line
          docs/troubleshooting.md §32 starts from. Every role that can open Posture holds APP_READ. */}
      {canReadApps && <PatchPolicyFeedBlock />}

      {/* The site and its docs: where the how-to pages live, so a question that is
          "how do I set this up" has somewhere to go before it becomes an issue. */}
      <div className="space-y-3 rounded-lg border bg-card p-4">
        <div className="flex items-center gap-2">
          <Globe aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
          <h2 className="text-lg font-semibold">{t.support.siteHeading}</h2>
        </div>
        <p className="max-w-3xl text-sm text-muted-foreground">{t.support.siteBody}</p>
        <div className="flex flex-wrap gap-x-6 gap-y-2 pt-1 text-sm">
          <ExternalLink href={WEBSITE_URL}>{t.support.siteOpen}</ExternalLink>
          <ExternalLink href={NOTES_URL}>{t.support.docsOpen}</ExternalLink>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="flex flex-col gap-3 rounded-lg border bg-card p-4">
          <div className="flex items-center gap-2">
            <Bug aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
            <h2 className="text-lg font-semibold">{t.support.githubHeading}</h2>
          </div>
          <p className="text-sm text-muted-foreground">{t.support.githubBody(SUPPORT_REPO)}</p>
          <p className="text-sm text-muted-foreground">{t.support.githubInclude}</p>
          <div className="mt-auto flex flex-wrap gap-x-6 gap-y-2 pt-1 text-sm">
            <ExternalLink href={SUPPORT_LINKS.issues}>{t.support.githubBrowse}</ExternalLink>
            <ExternalLink href={SUPPORT_LINKS.newIssue}>{t.support.githubOpen}</ExternalLink>
          </div>
        </div>

        <div className="flex flex-col gap-3 rounded-lg border bg-card p-4">
          <div className="flex items-center gap-2">
            <MessagesSquare aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
            <h2 className="text-lg font-semibold">{t.support.slackHeading}</h2>
            <code className="rounded border bg-background px-1.5 py-0.5 font-mono text-xs">
              {SLACK_CHANNEL}
            </code>
          </div>
          <p className="text-sm text-muted-foreground">{t.support.slackBody(SLACK_CHANNEL)}</p>
          {/* Stated rather than left to be discovered by clicking a channel link that
              refuses an account the reader does not have. Both links are shown, in
              that order: the workspace first, the channel second. */}
          <p className="text-sm text-muted-foreground">{t.support.slackSignupNote(SLACK_CHANNEL)}</p>
          <div className="mt-auto flex flex-wrap gap-x-6 gap-y-2 pt-1 text-sm">
            <ExternalLink href={SUPPORT_LINKS.slackJoin}>{t.support.slackJoin}</ExternalLink>
            <ExternalLink href={SUPPORT_LINKS.slackChannel}>
              {t.support.slackOpenChannel(SLACK_CHANNEL)}
            </ExternalLink>
          </div>
        </div>
      </div>

      <p className="max-w-3xl text-xs text-muted-foreground">{t.support.privacyNote}</p>
    </section>
  );
}
