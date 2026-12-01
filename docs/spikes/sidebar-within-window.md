---
question: Can the desktop navigation sidebar and its version footer stay within the window while the page scrolls, with only the links scrolling when they do not fit?
owner: kylepazandak
opened: 2026-12-01
review-date: 2026-12-08
---

# Keep the navigation sidebar and its footer within the window

Spike for [#1075](https://github.com/LoonSecIO/LoonInspect/issues/1075), milestone 1.6.0.

On a long page the desktop navigation panel and its version footer scroll away with
the content, because the sidebar shares a flex row with the page
(`frontend/src/App.tsx`). #1074 will put a Mac update icon beside the version number in
that footer, so the footer has to stay in view first. Related UI work is #1072.

Findings are appended below as dated entries.

## 2026-12-01: desktop-browser pass answered; the Mac app check is owed

**Status: open.** The layout question is answered for Chromium. The issue's other half,
the check in the Mac app (WebKit), is not done: no built `LoonInspect.app` was available
and a build was not started. The spike is renewed to `review-date: 2026-12-08` in the
sense of §3.1: it stays open until that check is made, and it then closes by the
`docs/` exit path. No pull request is opened until then.

### Cause

`frontend/src/App.tsx` puts `<Sidebar />` and `<MainContainer>` in one `flex flex-1` row
that is as tall as the page. The `<aside>` stretches to that height, so its links sit at
the top of a page-tall box and its footer (`mt-auto`) at the bottom of it. Scrolling the
page scrolls the whole panel away. The header is the only sticky element
(`Navbar.tsx`: `sticky top-0`).

### Recommended layout

Pin the header **and the notices under it** as one sticky stack, publish that stack's
height as a CSS variable, and make the sidebar a window-height sticky column whose links
scroll and whose footer does not. Four edits; the prototype is commit `801ae7e0`
and `useChromeHeight.ts` was then changed to a callback ref (the commit after it). The
branch is reference only (§3.1): the implementation is cut fresh from `origin/main`.

1. `App.tsx`: wrap `<Navbar />`, `<UpdateBanner />` and `<UpdateCheckNotice />` in
   `<div ref={chrome} className="sticky top-0 z-40 bg-background">`, with
   `const chrome = useChromeHeight();`. (`bg-background` is the one class not in the
   measured prototype; see "Seen in the capture".)
2. `Navbar.tsx`: drop `sticky top-0 z-40` from the `<header>`; the wrapper carries them.
3. New `components/layout/useChromeHeight.ts`: a callback ref that sets
   `--app-chrome-h` on `document.documentElement` to the element's `offsetHeight` and
   keeps it current with a `ResizeObserver` (guarded for jsdom, which has none).
4. `Sidebar.tsx`: the `<aside>` becomes
   `app-sidebar app-nav-surface sticky top-[var(--app-chrome-h,4.25rem)] hidden
   h-[calc(100dvh-var(--app-chrome-h,4.25rem))] flex-col self-start border-r md:flex`
   (the `p-3` moves off it). Its children become
   `<div className="min-h-0 flex-1 overflow-y-auto p-3"><NavTree/></div>` and
   `<div className="shrink-0 px-3 pb-3 pt-1"><BuildVersion/></div>`.
   The padding lives inside the scroller on purpose: `:focus-visible` draws a 3px outline
   at a 3px offset, and a scroller with no padding clips it.

Why measured and not `calc(100dvh - 72px)`: a notice adds a strip and a wrapping header
changes height with no change to the window, so a hard-coded number is wrong exactly then.
Why not make `<main>` the scroller (a fixed-height shell): `useModal.ts` saves and restores
the page's `window.scrollX/scrollY`, and `PatchPolicyPage.tsx` uses `lg:sticky lg:top-24`
against window scroll; both would have to be re-derived. The sticky layout leaves them
alone.

### What each check showed

Headless Chrome driven over CDP (real rendering, real `Tab` key events), signed in to the
local pod on port 8001 through a forwarding proxy. The local pod has few devices, so the
long list was emulated by appending 150 rows of 40px to `<main>`. "Before" is the running
pod (build `2026.11.25+0e24e3a`, not rebuilt from `cc13e279`); "after" is Vite serving the
prototype against the same pod. A 41px update notice was showing, so the pinned stack was
113px. Rows are "in view" when fully inside the strip between the stack and the window
bottom.

| Check | Before | After |
| --- | --- | --- |
| 1280×800, scroll 0 | footer off-screen (page-tall panel) | footer in view, `aside` 113 to 800 |
| Stop halfway (scrollY ~3000) | no link and no footer in view | footer in view; first link in view |
| Reach last link with the page held | last link off-screen; the page itself has to scroll | links scroll to the end (`scrollTop` 352): last link and footer in view, `scrollY` unchanged (3034 to 3034), same top row (Row 060) |
| Reach the footer | only at the page bottom: rows jump Row 060 to Row 135 | always, with the same rows |
| Footer while the content scrolls | scrolls away | stays (`footerBottom` 788 of 800) |
| Keyboard, Tab to the last link | window scrolls 0 to 429; footer at 6266, off-screen | 33 Tabs; `scrollY` stays 0; last link 708 to 739 and footer 755 to 788, both in view |
| Keyboard, Shift+Tab to the first link | reached (24) | reached (25); first link 125 to 161, below the stack |
| Short window 1280×500 | footer off-screen until the page end | footer in view; links scroll (`scrollTop` 652); last link reachable, page held |
| Zoom 150% (853×533) and 200% of 1920×1080 (960×540) | as above | footer in view; links scroll; page held |
| Window resized live, 800 to 650 high | n/a | `aside` height 687 to 537, always window minus stack |
| 60px notice injected, then removed | n/a | variable 113px to 173px to 113px; `aside` 173 to 800 |
| Collapsed rail (64px) | as expanded | same results as expanded |
| Narrow drawer, 700×800 and 700×420 | whole drawer scrolls; footer at 1046 to 1079, below the fold | **unchanged** (the prototype did not touch it) |

Frontend lane on the prototype: `npm test` 114 files / 1,315 tests pass; `npm run lint`
0 errors (4 existing warnings in files this change does not touch); `npm run build` passes.

Captures, outside the repo, in the session notes folder
`side-session-notes/local_ecb4032c-dfc6-4775-ac48-8406def41d12/sidebar-1075/`:
`before-` and `after-` PNGs for 1280×800 at the top, at the halfway point and with the last
link focused, a 1280×500 halfway, the collapsed rail and the 700px drawer, plus
`before-results.json` and `after-results.json` with every number above.

**Seen in the capture, not yet fixed.** The pinned notice strip is translucent: list rows
show through it while the page scrolls. The strip never stayed in view before. The wrapper
needs an opaque background (the `bg-background` in edit 1); that class was added to this
recommendation after the capture and was not re-captured.

**One unexplained difference.** Tabbing to the last link took 33 presses after and 32
before (and 25 against 24 back). The two runs are different builds, so it is not shown to
be the layout; check it in the implementation (a scroller can become a Tab stop).

### Where #1074's update icon fits

In `BuildVersion.tsx`. The footer is `shrink-0`, so it always has the sidebar's full width
(216px after padding, expanded). Make the expanded `<p>` a row: the version text keeps
`truncate` and `min-w-0 flex-1`, the icon button sits after it with `shrink-0`, so a long
build label shortens and the icon never moves out of view. In the 64px collapsed rail the
footer is 40px wide and already holds one centred `Info` icon; stack the update icon above
or below it (`flex-col items-center gap-1`). The drawer renders the same `BuildVersion`, so
it gets the icon for free. Give the icon button an accessible name and a hit area of at
least 24px.

### Not covered, and owed

- **The Mac app (WebKit).** The issue's "Demonstrate the behavior in the Mac app" is not
  done. To do: build per `macos/README.md`, start with `UPDATE_CHECK=false`, and repeat the
  table's first six rows plus collapsed mode, looking for what differs in WebKit: `dvh`
  units, sticky inside a flex row, focus-ring clipping, and scroll chaining from the links
  scroller to the page. A look in Safari is a stand-in, never a Mac-app pass.
- **A header that wraps.** At 770px the header stayed one row (72px) on this single-tenant
  account, so a wrapped header was not observed; the `ResizeObserver` covers it by
  construction, and the 60px strip showed the mechanism follows a height change.
- **The drawer's footer.** Not prototyped. The same split fits it (drawer `flex flex-col`
  without `overflow-y-auto`; links in a `min-h-0 flex-1 overflow-y-auto` region; footer
  `shrink-0`), padding again inside the scroller.
- **Safari/Firefox, right-to-left, German.** No string changes, so nothing to translate; the
  German nav labels are longer and were not looked at.

### Follow-up needed to ship it (draft issue body, not filed)

> **Title:** Keep the navigation sidebar and its footer within the window
>
> **The problem.** On a long page the desktop sidebar and its version footer scroll away
> with the content, because the sidebar shares a page-tall flex row with the page
> (`frontend/src/App.tsx`). The Mac update icon planned in #1074 will live in that footer,
> so the footer has to stay in view. The spike (#1075) found a layout that does this; its
> finding is `docs/spikes/sidebar-within-window.md`. Cut the branch fresh from
> `origin/main`; the spike branch is reference only.
>
> **The change.**
> 1. `App.tsx`: wrap the navbar and both notices in
>    `<div ref={chrome} className="sticky top-0 z-40 bg-background">`; `Navbar.tsx` drops
>    its own `sticky top-0 z-40`.
> 2. New `components/layout/useChromeHeight.ts`: a callback ref that publishes the wrapper's
>    height as `--app-chrome-h` and follows it with a `ResizeObserver` (guarded when
>    `ResizeObserver` is undefined).
> 3. `Sidebar.tsx`: `sticky top-[var(--app-chrome-h,4.25rem)]`,
>    `h-[calc(100dvh-var(--app-chrome-h,4.25rem))]`, `self-start`; the links in a
>    `min-h-0 flex-1 overflow-y-auto p-3` region, the footer in a `shrink-0 px-3 pb-3 pt-1`
>    region.
> 4. `MobileNav.tsx`: the same split for the drawer, so its footer is not below the fold.
>
> **Done when.**
> - On a long list, stopped halfway, the last navigation link and the version footer are
>   reachable with the same rows in view, and scrolling the content leaves the footer in
>   view.
> - In a short window and at 150% and 200% zoom the same holds; keyboard focus reaches the
>   first and last links with the page held still; expanded, collapsed and drawer modes all
>   hold.
> - A notice appearing or disappearing, and the window being resized, keep the sidebar
>   exactly as tall as the window beneath the pinned header and notices.
> - Checked in the Mac app, not only a browser: the WebKit window can differ in layout and
>   focus.
> - Unit coverage: `useChromeHeight` publishes the variable and tolerates a missing
>   `ResizeObserver`; the sidebar renders the footer outside the scrolling region. Layout
>   itself is not measurable in jsdom, so the check above is run by hand.
> - No new strings, so nothing to translate. No new failure path, so nothing for
>   `docs/troubleshooting.md`.
>
> Related: #1074 (update icon beside the version number), #1072 (Simplify the UI).
>
> posture_snapshot: none
