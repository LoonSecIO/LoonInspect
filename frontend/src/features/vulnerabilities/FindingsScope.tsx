import { useRef, useState } from "react";
import { DeviceScopeBuilder } from "@/features/catalog/DeviceScopeBuilder";
import { defaultScope } from "@/features/catalog/deviceScope";
import type { Locale } from "@/i18n/LocaleContext";
import { appliedScope, type CoverageRead } from "./coverage";
import { findingsCopy } from "./findingsCopy";

/**
 * What Current findings says before its lists, and the one narrowing that is not a list filter.
 *
 * **Coverage.** The lists rank the builds that have findings, and a reader takes a short list for a
 * short problem. It is often a short corpus instead: most installed builds may have no verdict at
 * all. So the page says how many builds were checked and how many were not, above the first row,
 * in builds and never in findings summed across them (`docs/vulnerabilities.md` §4g).
 *
 * **The device filter.** The scope builder Devices › Applications uses, carried in the address as
 * `deviceScope` exactly as that page spells it, so a filtered list is a link somebody can send.
 * `GET /api/catalog` applies it beside the vulnerability filters and counts each row's Macs inside it.
 *
 * The two reads behind them are `coverage.ts`, beside this file.
 */

const chip = (on: boolean) =>
  `rounded-full border px-3 py-1 text-sm ${on ? "border-foreground bg-foreground text-background" : "hover:bg-muted"}`;

export function Coverage({ read, scoped, viewing, onShow, locale }: {
  read: CoverageRead | "failed" | null;
  /** A device filter is applied, so the sentence says whose builds it counted. */
  scoped: boolean;
  /** The list on screen already IS the builds outside the corpus. */
  viewing: boolean;
  onShow: () => void;
  locale: Locale;
}) {
  const copy = findingsCopy[locale];
  if (read === null) return null;
  if (read === "failed") return <p role="status" className="text-sm text-muted-foreground">{copy.coverageFailed}</p>;
  const say = (count: number) => count.toLocaleString(locale);
  const checked = Math.max(0, read.installed - read.outside);
  return (
    <p role="status" className="rounded-lg border bg-card px-4 py-3 text-sm">
      <span className="font-medium">{copy.coverage(say(checked), say(read.installed), scoped)}</span>
      {read.outside > 0 && <> {copy.coverageOutside(read.outside, say(read.outside))}</>}
      {read.outside > 0 && !viewing && <> <button type="button" className="underline underline-offset-4" onClick={onShow}>{copy.coverageShow}</button></>}
    </p>
  );
}

/** The row under *Popular filters*: what the lists are narrowed to, and the builder behind a press.
 *  The builder is mounted only while open, because it reads its options on mount and most visits
 *  never open it. `canEdit` is `device:read`, which the builder's own reads require; without it an
 *  applied filter can still be seen and cleared. */
export function DeviceFilter({ value, canEdit, onChange, locale, reported, retry }: {
  reported: ReadonlySet<string>;
  retry: number;
  value: string | undefined;
  canEdit: boolean;
  onChange: (next: string | undefined) => void;
  locale: Locale;
}) {
  const copy = findingsCopy[locale];
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const applied = value !== undefined;
  const scope = value ?? JSON.stringify(defaultScope);
  if (!canEdit && !applied) return null;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-medium text-muted-foreground">{copy.macs}</h2>
        {canEdit
          ? <button ref={toggle} type="button" aria-expanded={open} className={chip(applied)} onClick={() => setOpen(!open)}>{applied ? copy.macsFiltered : copy.macsAll}</button>
          : <span className="text-sm">{copy.macsFiltered}</span>}
        {applied && <button type="button" className="text-sm underline underline-offset-4" onClick={() => onChange(value)}>{copy.refreshFiltered}</button>}
        {applied && <button type="button" className="text-sm underline underline-offset-4" onClick={() => { toggle.current?.focus(); onChange(undefined); }}>{copy.macsClear}</button>}
      </div>
      {open && canEdit && (
        <DeviceScopeBuilder reported={reported} retry={retry} key={scope} value={scope} onChange={(next) => onChange(appliedScope(new URLSearchParams({ deviceScope: next })))} />
      )}
    </>
  );
}
