import { Heading } from "@/components/Heading";
import { ContributionReceipt } from "@/features/system/ContributionReceipt";
import { IntelligenceAccess } from "@/features/system/IntelligenceAccess";
import { PERMISSIONS } from "@/features/auth/types";
import type { DataSharingSettings } from "@/features/system/api";
import { useHasPermission } from "@/features/auth/store";
import { SubmissionCases } from "@/features/submissions/SubmissionCases";
import { HASH_HEADING } from "@/hooks/useHashSection";
import { useLocale } from "@/i18n/LocaleContext";

/** The id of the section's heading on Settings › Data Sharing, which its old address names (#1396). */
export const INTELLIGENCE_ACCESS_SECTION = "intelligence-access";

/**
 * Intelligence Access (#622): how this instance keeps vulnerability intelligence current. Since
 * #1396 it is a section of Settings › Data Sharing, under that page's own heading, and still apart
 * from the sharing controls above it: paying and contributing are separate decisions and neither
 * may change the other. Paid access is its first panel and the contribution receipt its second;
 * each reads its own route, so neither hides the other.
 *
 * The page draws it while it has something for this reader, as its own Settings entry was listed
 * (`intelligenceStore`), and under `HeadingsDown`, so its title is drawn one level under the page's.
 * `page` is what the Data sharing page knows that the section needs. For the receipt panel: the sharing
 * status the page holds and when it read it. Handed none, that panel reads for itself. For the paid
 * panel: how many exchanges the page has sent, or may have.
 *
 * The paid panel reads its status once, when it is drawn, and takes a new one only from an answer to one
 * of its own operations that holds a status; a request that brings none leaves what it showed. An
 * exchange sent from the controls above it can select another corpus. The panel does not read again for
 * that (ruled 2026-12-27,
 * #1396): it says under its list that the corpus shown may be the one before, until a reload or a status
 * of its own that was asked for after that exchange.
 */
export interface SharingPage {
  sharing: DataSharingSettings | null;
  readAt: number;
  /** Exchanges this page has sent since it was opened, and those whose answer never came. */
  sends: number;
}

export function IntelligenceAccessPage({ page }: { page?: SharingPage } = {}) {
  const { t } = useLocale();
  const canWrite = useHasPermission(PERMISSIONS.SYSTEM_WRITE);
  return (
    <div className="max-w-3xl space-y-8">
      <div>
        <Heading level={1} id={INTELLIGENCE_ACCESS_SECTION} tabIndex={-1} className={`text-xl font-bold tracking-tight ${HASH_HEADING}`}>
          {t.nav.intelligenceAccess}
        </Heading>
        <p className="mt-1 text-sm text-muted-foreground">{t.intelligence.pageDescription}</p>
      </div>
      <IntelligenceAccess canWrite={canWrite} sends={page?.sends} />
      <ContributionReceipt sharing={page?.sharing} readAt={page?.sharing ? page.readAt : undefined} />
      {/* A sibling, never a child: the panel above stops at one line while the preview is off, and
          the case list must not, so a withdrawal is never stranded (#623). Its routes need SYSTEM_WRITE. */}
      {canWrite && <SubmissionCases />}
    </div>
  );
}
