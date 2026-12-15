import { ChevronDown } from "lucide-react";
import { useLocale } from "@/i18n/LocaleContext";
import type { PatchPlan } from "./patchPlanTypes";
import { recommendations } from "./recommendations";
import { planCopy, word } from "./planCopy";

const label = "block text-xs font-medium text-muted-foreground";
const warning = "bg-[var(--loon-warning-surface)] text-[var(--loon-warning)]";
const success = "bg-[var(--loon-success-surface)] text-[var(--loon-success)]";

export function PatchRecommendations({ plan }: { plan: PatchPlan }) {
  const { locale } = useLocale();
  const c = planCopy[locale];
  const rows = recommendations(plan.snapshot.applications);
  const stamp = (date?: string | null) => date ? new Date(date).toLocaleString(locale) : c.unknown;
  return <section className="space-y-3" aria-labelledby="recommendations">
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h2 id="recommendations" className="text-xl">{c.reviewOrder}</h2>
      <details className="text-sm">
        <summary className="cursor-pointer font-medium text-primary">{c.how}</summary>
        <p className="mt-2 max-w-prose">{c.order}</p>
      </details>
    </div>
    <p className="text-sm text-muted-foreground">{c.limit}</p>
    <ol className="divide-y rounded-lg border bg-card">
      {rows.map(({ app, action, counts, incomplete, unassessed, tier }, index) => {
        const risk = app.vulnerabilities;
        const research = plan.research?.applications?.find(r => r.appHash === app.appHash);
        const priorities = plan.research?.ai?.priorities?.[app.appHash];
        const older = app.versions.filter(v => v.relation === "older");
        const versions = app.versions.map(v => v.shortVersion || v.version);
        const impact = action === "pilot"
          ? older.length === 1 ? c.upgrade(older[0].devices) : c.older(older.length)
          : c.reason[action];
        return <li key={app.appHash} id={`plan-app-${app.appHash}`} className="scroll-mt-24">
          <details className="group" open={rows.length === 1 || undefined}>
            <summary className="flex cursor-pointer list-none items-start gap-3 p-4 hover:bg-muted [&::-webkit-details-marker]:hidden">
              <span className={`grid size-7 shrink-0 place-items-center rounded-full text-sm font-semibold tabular-nums ${index === 0 ? "bg-primary text-primary-foreground" : "bg-muted"}`}>{index+1}</span>
              <span className="grid min-w-0 flex-1 gap-x-4 gap-y-3 text-sm lg:grid-cols-[1.1fr_1fr_1fr_1.1fr]">
                <span>
                  <strong className="block text-base">{app.name}</strong>
                  <span className="text-muted-foreground">{c.macs(app.devices)} · {app.bundleId}</span>
                </span>
                <span>
                  <span className={label}>{c.versions}</span>
                  {versions.slice(0, 2).join(", ") || c.unknown}{versions.length > 2 && ` +${versions.length-2}`}
                  {" → "}<strong>{app.targetVersion || c.unknown}</strong>
                </span>
                <span>
                  <span className={label}>{c.evidence}</span>
                  {counts ? <><strong className={tier < 2 ? "text-destructive" : ""}>{c.findings(counts.total)}</strong>
                    {!!counts.kev && ` · ${counts.kev} KEV`}
                    {!!counts.critical && ` · ${counts.critical} ${c.critical}`}
                    {!!counts.high && ` · ${counts.high} ${c.high}`}</> : unassessed && c.assessment[unassessed]}
                  {counts && incomplete && <span className="block font-medium text-[var(--loon-warning)]">{c.partial}</span>}
                </span>
                <span>
                  <span className={`inline-block rounded-sm px-2 py-1 text-xs font-semibold ${action === "pilot" ? success : action === "clean" ? "bg-muted" : warning}`}>{c.action[action]}</span>
                  <span className="mt-1 block text-muted-foreground">{impact}</span>
                </span>
              </span>
              <ChevronDown className="mt-1 size-4 shrink-0 group-open:rotate-180" aria-hidden />
            </summary>
            <div className="grid gap-5 border-t bg-muted/30 p-4 text-sm lg:grid-cols-2">
              <div className="min-w-0 space-y-3">
                <h3 className="font-semibold">{c.builds}</h3>
                <ul className="divide-y">{app.versions.map((v, i) => <li key={i} className="flex flex-wrap justify-between gap-2 py-1">
                  <span>{v.shortVersion && v.shortVersion !== v.version ? `${v.shortVersion} (${v.version})` : v.version} · {c.macs(v.devices)}</span>
                  <span>{c.relation[v.relation as keyof typeof c.relation] ?? c.unknown}</span>
                </li>)}</ul>
                <p>{unassessed && `${c.assessmentReason[unassessed]} `}
                  {risk && c.coverage(risk.assessedDeviceCount, app.devices, risk.unknownBuildCount)}
                  {counts && ` · ${c.average} ${risk?.averagePerAssessedDevice?.toLocaleString(locale, { maximumFractionDigits: 2 }) ?? c.unknown}`}</p>
                <h3 className="font-semibold">{c.sources}</h3>
                {!app.options.length && <p>{c.noSource}</p>}
                {app.options.map(o => <article key={`${o.source}:${o.reference}`} className="space-y-1 rounded-md border bg-card p-3">
                  <strong>{o.source} · {o.title} → {o.targetVersion || c.unknown}</strong>
                  <p>{o.status === "catalog_match" ? c.match : c.action.identity} · {o.detail}</p>
                  {o.url ? <a className="underline" href={o.url} target="_blank" rel="noreferrer">{c.source}</a> : <p>{c.withheld}</p>}
                  <p className="break-all text-xs text-muted-foreground">{c.sourceRead(o.observedAt && stamp(o.observedAt), o.sourceRevision)}</p>
                </article>)}
                {research && <article className="space-y-1 rounded-md border p-3">
                  <strong>Installomator · {word(c.installomator, research.status)}</strong>
                  <p>{research.detail}</p>{research.url && <a className="underline" href={research.url} target="_blank" rel="noreferrer">
                    {["candidate", "needs_review"].includes(research.status) ? c.installomatorSource : c.checkedPath}</a>}
                  <p className="break-all text-xs text-muted-foreground">{[c.checked(stamp(research.checkedAt)), research.signingTeam && c.signingTeam(research.signingTeam),
                    research.revision && c.commit(research.revision)].filter(Boolean).join(" · ")}</p>
                </article>}
              </div>
              <div className="space-y-3">
                <h3 className="font-semibold">{c.gaps}</h3>
                <ul className="list-disc space-y-1 pl-5">{app.gaps.map((gap,i) => <li key={i}>{gap}</li>)}</ul>
                <h3 className="font-semibold">{c.rollout}</h3>
                <ol className="list-decimal space-y-1 pl-5">{app.steps.map((step,i) => <li key={i}>{step}
                  {priorities?.includes(i+1) && <span className="ml-2 rounded border px-1 text-xs">{c.aiPriority}</span>}</li>)}</ol>
              </div>
            </div>
          </details>
        </li>;
      })}
    </ol>
  </section>;
}
