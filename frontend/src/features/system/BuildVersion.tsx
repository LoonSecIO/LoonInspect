import { useEffect, useState } from "react";
import { Info, RefreshCw } from "lucide-react";
import { PERMISSIONS } from "@/features/auth/types";
import { useHasPermission } from "@/features/auth/store";
import { getUpdateStatus } from "@/features/system/api";
import { useBuildVersion } from "@/features/system/useBuildVersion";
import { buildLabel, copyableBuild, isMacApp } from "@/features/system/buildIdentity";
import { askToUpdate, updateHere } from "@/features/system/inAppUpdate";
import { bannerRelease } from "@/features/system/updateStatus";
import { useLocale } from "@/i18n/LocaleContext";

interface BuildVersionProps {
  /** Sidebar is collapsed to icons. A 64px rail cannot hold the string — it renders
   *  as a ~30px stub — so this becomes an icon and the value moves to the tooltip,
   *  which is what the collapsed nav links above already do. */
  collapsed?: boolean;
}

/** The release the update status names when it says a newer one exists, asked only where the icon can show. */
function useNewerRelease(asks: boolean): { tag: string | null } | null {
  const [release, setRelease] = useState<{ tag: string | null } | null>(null);
  useEffect(() => {
    if (!asks) return;
    let cancelled = false;
    getUpdateStatus()
      .then((status) => {
        if (!cancelled) setRelease(bannerRelease(status));
      })
      .catch(() => {
        // As the banner: an unknown never looks like a notice.
      });
    return () => {
      cancelled = true;
    };
  }, [asks]);
  return asks ? release : null;
}

/** The build this instance is running, in the sidebar footer.
 *
 *  Ambient, not authoritative: the sidebar is hidden below 768px and can be switched
 *  off entirely, so Settings → My Account carries the same value as the surface that
 *  cannot disappear. Both exist because #130 took this answer off the sign-in page.
 *
 *  In LoonInspect.app's own window, where its updater started, a circular arrow sits beside it while the update status
 *  says a newer release exists (#1088), in the collapsed sidebar and the drawer too: the action the update notice and
 *  Settings › Support › Updates share, named with the release. Elsewhere, and while the build is current, nothing. */
export function BuildVersion({ collapsed = false }: BuildVersionProps) {
  const { t } = useLocale();
  const version = useBuildVersion();
  const canSeeUpdates = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const release = useNewerRelease(canSeeUpdates && isMacApp(version) && updateHere() === "can");

  if (!version) return null;

  const label = copyableBuild(version, t.support) ?? undefined;
  const name = release ? t.system.updateIcon(release.tag) : undefined;
  const update = release ? (
    <button
      type="button"
      onClick={askToUpdate}
      aria-label={name}
      title={name}
      className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded text-primary hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
    </button>
  ) : null;

  if (collapsed) {
    return (
      <div className="flex flex-col items-center gap-1 border-t pt-2 text-muted-foreground/70">
        <p title={label}>
          <Info aria-hidden="true" className="h-3.5 w-3.5" />
          <span className="sr-only">{label}</span>
        </p>
        {update}
      </div>
    );
  }

  return (
    <div className="flex items-center justify-center gap-1 border-t px-3 py-2">
      <p className="min-w-0 truncate text-center font-mono text-[11px] text-muted-foreground/70" title={label}>
        <span className="sr-only">{t.auth.versionLabel} </span>
        {buildLabel(version, t.support)}
      </p>
      {update}
    </div>
  );
}
