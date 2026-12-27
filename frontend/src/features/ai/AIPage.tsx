// Settings › AI (#1396): the AI settings, AI Activity and AI connections on one page.
//
// Each was a page of its own, and each section keeps the rule its page had:
// - the settings need SYSTEM_READ and the `ai_features` switch. With the switch off, the place where
//   they would be says so, and the sections under it are still drawn;
// - AI Activity needs SYSTEM_READ alone, so the history stays readable with inference off;
// - AI connections needs TOKEN_CREATE.
// An account that may see only one section finds that one, and one that may see none is told it has no
// access, in the words every guarded route uses. Nothing here reads or writes for itself: each section
// is the page it was, with its headings drawn one level down.
//
// The addresses the two folded pages had open this page at their section (`routes.tsx`).
import { HeadingsDown } from "@/components/Heading";
import { AIActivityPage } from "@/features/ai/AIActivityPage";
import { AISettingsPage } from "@/features/ai/AISettingsPage";
import { RequireFlag } from "@/features/auth/RequireFlag";
import { RequirePermission } from "@/features/auth/RequirePermission";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { McpSettingsPage } from "@/features/mcp/McpSettingsPage";
import { useFlagGate } from "@/features/settings/flagStore";
import { useHashSection } from "@/hooks/useHashSection";

/** The heading ids of the two folded pages, which their old addresses name. */
export const AI_ACTIVITY = "ai-activity";
export const AI_CONNECTIONS = "ai-connections";
const SECTIONS = [AI_ACTIVITY, AI_CONNECTIONS] as const;

export function AIPage() {
  const canRead = useHasPermission(PERMISSIONS.SYSTEM_READ);
  const canConnect = useHasPermission(PERMISSIONS.TOKEN_CREATE);
  const flag = useFlagGate("ai_features");
  // The settings are drawn once the switch is known to be on, and the sections move down as they are.
  useHashSection(SECTIONS, `${canRead}:${canConnect}:${flag}`);

  // Neither permission: the refusal a guarded route gives. It names no permission, so either will do.
  if (!canRead && !canConnect) return <RequirePermission permission={PERMISSIONS.SYSTEM_READ} />;

  return (
    <div className="space-y-12">
      {/* The settings carry the page's own heading. With the switch off, unread or unreadable, the
          guard's sentence stands where they would be, and it carries the heading. */}
      {canRead && (flag === "on" ? <AISettingsPage /> : <RequireFlag flag="ai_features" />)}
      {canRead && (
        <HeadingsDown>
          <AIActivityPage section={AI_ACTIVITY} />
        </HeadingsDown>
      )}
      {/* Alone on the page, the connections are the page: drawn as the page they were, and an address
          that names their section finds them at the top. */}
      {canConnect && (canRead ? (
        <HeadingsDown>
          <McpSettingsPage section={AI_CONNECTIONS} />
        </HeadingsDown>
      ) : (
        <McpSettingsPage />
      ))}
    </div>
  );
}
