// Settings › AI (#1396): the AI settings, AI Activity and AI connections on one page.
//
// Each was a page of its own, and each section keeps the rule its page had:
// - the settings need SYSTEM_READ and the `ai_features` switch. With the switch off, the place where
//   they would be says so, and the sections under it are still drawn;
// - AI Activity needs SYSTEM_READ alone, so the history stays readable with inference off;
// - AI connections needs TOKEN_CREATE.
// An account that may see only one section finds that one, and one that may see none is told it has no
// access, in the words every guarded route uses. An account that follows an address to a section it may
// not see is told so at that section's place, and is not left to guess from the sections it was shown.
// Nothing here reads or writes for itself: each section is the page it was, with its headings drawn one
// level down.
//
// The addresses the two folded pages had open this page at their section (`routes.tsx`).
import { Link, useLocation } from "react-router";
import { Heading, HeadingsDown } from "@/components/Heading";
import { AIActivityPage } from "@/features/ai/AIActivityPage";
import { AISettingsPage } from "@/features/ai/AISettingsPage";
import { RequireFlag } from "@/features/auth/RequireFlag";
import { RequirePermission } from "@/features/auth/RequirePermission";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { McpSettingsPage } from "@/features/mcp/McpSettingsPage";
import { useFlagGate } from "@/features/settings/flagStore";
import { HASH_HEADING, useHashSection } from "@/hooks/useHashSection";
import { useLocale } from "@/i18n/LocaleContext";

/** The heading ids of the two folded pages, which their old addresses name. */
export const AI_ACTIVITY = "ai-activity";
export const AI_CONNECTIONS = "ai-connections";
const SECTIONS = [AI_ACTIVITY, AI_CONNECTIONS] as const;
/** The part of the settings where a provider is set up (`AISettingsPage`'s own id for it). */
const PROVIDER_SETUP = "ai-endpoint";

/** A section this account may not see, at the place an address asked for it. */
function NoAccess({ id, title }: { id: string; title: string }) {
  const { t } = useLocale();
  return (
    <section className="space-y-2 rounded-lg border border-dashed bg-muted/30 px-6 py-8">
      <Heading level={2} id={id} tabIndex={-1} className={`text-lg font-semibold ${HASH_HEADING}`}>
        {title}
      </Heading>
      <p className="text-sm">{t.ai.sectionNoAccess(title)}</p>
      <p className="max-w-md text-sm text-muted-foreground">{t.auth.noAccessDescription}</p>
    </section>
  );
}

export function AIPage() {
  const { t } = useLocale();
  const { hash, search } = useLocation();
  const canRead = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const canConnect = useHasPermission(PERMISSIONS.TOKEN_CREATE);
  const flag = useFlagGate("ai_features");
  // The settings are drawn once the switch is known to be on, and the sections move down as they are.
  useHashSection(SECTIONS, `${canRead}:${canConnect}:${flag}`);

  // Neither permission: the refusal a guarded route gives. It names no permission, so either will do.
  if (!canRead && !canConnect) return <RequirePermission permission={PERMISSIONS.SYSTEM_READ} />;

  return (
    <div className="space-y-12">
      {canRead && (
        <div className="space-y-4">
          {/* The way down the page, for an account that sees more than one section: the two folded
              pages lost their entries in the list, and this is where they are found without reading
              past the settings. It keeps what follows the `?`, which is AI Activity's own filters.
              With the switch off it is still here. */}
          {canConnect && (
            <nav aria-label={t.ai.sections} className="text-sm">
              <ul className="flex flex-wrap gap-x-4 gap-y-1">
                {([[AI_ACTIVITY, t.nav.aiActivity], [AI_CONNECTIONS, t.nav.aiConnections]] as const).map(([id, name]) => (
                  <li key={id}>
                    <Link className="font-medium underline underline-offset-4" to={{ search, hash: `#${id}` }}>
                      {name}
                    </Link>
                  </li>
                ))}
              </ul>
            </nav>
          )}
          {/* The settings carry the page's own heading. With the switch off, unread or unreadable, the
              guard's sentence stands where they would be, and it carries the heading. */}
          {flag === "on" ? <AISettingsPage /> : <RequireFlag flag="ai_features" />}
        </div>
      )}
      {canRead && (
        <HeadingsDown>
          <AIActivityPage section={AI_ACTIVITY} setup={flag === "on" ? PROVIDER_SETUP : undefined} />
        </HeadingsDown>
      )}
      {/* Alone on the page, the connections are the page: drawn as the page they were, under the
          page's first heading, which still carries the id an address names. */}
      {canConnect && (canRead ? (
        <HeadingsDown>
          <McpSettingsPage section={AI_CONNECTIONS} embedded />
        </HeadingsDown>
      ) : (
        <McpSettingsPage section={AI_CONNECTIONS} />
      ))}
      {/* An address asked for a section this account may not see. Said last, under what it was shown. */}
      {!canRead && hash === `#${AI_ACTIVITY}` && <NoAccess id={AI_ACTIVITY} title={t.nav.aiActivity} />}
      {!canConnect && hash === `#${AI_CONNECTIONS}` && <NoAccess id={AI_CONNECTIONS} title={t.nav.aiConnections} />}
    </div>
  );
}
