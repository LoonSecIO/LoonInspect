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

**Outcome, 2026-12-02: yes, in Chromium and in the Mac app's window; Implementation (§3.1).**
The 2026-12-02 entry amends the 2026-12-01 recommendation in three places: where the opaque
background goes, two properties on the links scroller, and one check dropped.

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

## 2026-12-02: Mac app window (WebKit) pass

**Status: answered.** The layout holds in the Mac app's window as it did in Chromium: the
sidebar runs from the bottom of the pinned stack to the bottom of the window, its footer
stays in view, and the links scroll on their own. The question is answered yes in both
engines, so the outcome is Implementation (§3.1). This file reaches `main` through a
`docs/` branch. What still closes the spike is the maintainer's: the implementation issue
filed from the draft, and the spike branch deleted. `review-date` is left as it was.

### The vehicle

The app's real window, in isolation. `macos/shell/Sources/LoonInspect/AppDelegate.swift`
and the six window sources `macos/tests/window/run.py` compiles with it, from `0aeb5ac0`,
built with the repo's `Fakes.swift` (a Supervisor that starts no backend and touches no
database or Keychain) and a non-persistent web data store. A measuring driver took the
place of the regression runner: it opened the delegate's own window and `WKWebView` on a
loopback port and worked from inside the process, with `callAsyncJavaScript` for
positions, `setContentSize` and `setFrame` for the window, `WKWebView.pageZoom` for zoom,
Tab and scroll-wheel `NSEvent`s handed to that window, and `takeSnapshot` for the PNGs.

It is not the signed `LoonInspect.app` with its bundled backend. The shell has no
data-directory override, so launching the app would have run against the instance in
`~/Library/Application Support/LoonInspect`; that was not touched. "Before" is the built
frontend of a throwaway stack on current main (build `2026.12.02+0aeb5ac`, 2 Macs).
"After" is Vite's dev server on the spike branch (`cc13e279` plus the prototype, plus
`bg-background` on the pinned wrapper) with `/api` proxied to the same stack. The long
list was emulated as before: 150 rows of 40px appended to `<main>`.

macOS 27.3 and the WebKit it ships (the exact build numbers are in the captures' JSON
records), Apple silicon, an 1800×1169
point display at 2x, dark appearance, overlay scrollbars, Keyboard navigation off. The
window opens 1280×932 with a 1280×892 page area. This stack showed no update notice, so
the pinned stack was 72px, not the 113px of the Chromium pass. The window was on screen
and key for every number below. (The Mac was locked for the first run of the layout rows;
that run, with the page `hidden`, gave the same numbers block for block.)

### What each check showed in the Mac window

Rows are "in view" as on 2026-12-01: fully inside the strip between the stack and the
window bottom.

| Check | Before | After |
| --- | --- | --- |
| Default window, page area 1280×892, scroll 0 | footer at 6782 to 6815, off-screen (`aside` 6755 tall) | footer 846.5 to 880, in view; `aside` 72 to 892 |
| Stop halfway (scrollY 2968, Row 058 to Row 077 in view) | no link and no footer in view | footer in view; first link in view (84 to 120) |
| Reach the last link with the page held | the page has to scroll: 2968 to 1019, rows jump to Row 009, and the link lands under the header (0 to 31) | links scroll to their end (`scrollTop` 219): last link 800 to 831 and footer in view, `scrollY` 2968 to 2968, same rows |
| The same by a trackpad gesture over the links | the page scrolls, 2968 to 3343 (Row 058 to Row 067) | links 0 to 219; page 2968 to 2968; Row 058 held |
| Reach the footer | only at the page bottom: rows jump Row 058 to Row 132 | always, with the same rows |
| Footer while the content scrolls, 11 stops from top to bottom | in view at the last stop only | in view at all 11 (`footerBottom` 880 of 892) |
| Keyboard, Option-Tab to the last link | 30 presses; window scrolls 0 to 483; footer at 6299, off-screen | 30 presses; `scrollY` stays 0; last link 800 to 831 and footer 846.5 to 880, both in view; ring whole |
| Keyboard, Shift-Option-Tab back to the first link | 25 presses; two links take focus wholly under the pinned header; first link 70 to 106, its ring cut by the header | 25 presses; first link 84 to 120, below the stack; ring whole |
| The same from halfway down the page | page jumps 2968 to 483 (Row 058 to Row 001) | page held at 2968, Row 058 |
| Tab alone, 12 presses | reaches no link and no header button | the same |
| Short window, 1280×560 (the shortest the window allows) | footer off-screen until the page end | footer in view (514.5 to 548); links scroll (`scrollTop` 551); last link reachable, page held |
| Zoom 150% (853×594) | as above | footer in view (549 to 583); links scroll (517); page held |
| Zoom 200%, default window (640×446) | narrow layout: no sidebar, the drawer | the same |
| Zoom 200%, the largest window this display allows (874×545) | as the first rows | footer in view (499.5 to 533); links scroll (566); page held |
| Window resized, 892 to 742 and back in 17 steps, then animated (52 frames) | n/a | `aside` bottom equals the window height at every step and frame |
| Find in Page bar open (page area 892 to 811) | n/a | `aside` 72 to 811; footer in view (765.5 to 799) |
| 60px notice injected, then removed | not pinned: scrolls away with the page | variable 72px to 132px to 72px; `aside` 132 to 892; no finished frame out of step, 4 frames each way |
| Collapsed rail (64px, 5 links) | footer at 6775, off-screen | footer in view (857 to 880) at top, halfway and bottom; nothing to scroll |
| Narrow drawer, 760×892 and 760×560 | whole drawer scrolls; footer at 1046 to 1079, below the fold | **unchanged** |

Three rows need their terms. The window's content minimum is 760×560 (`AppDelegate`), so
560 is the short window a user can reach; at 1280×500, set from code, the result was the
same (footer 454.5 to 488). 760 wide is 8px under the 768px breakpoint, so the drawer is
reachable in the app only between 760 and 767. And the shell has no zoom command and
pinch zoom is off (`allowsMagnification` read back false): the zoom rows are `pageZoom`
set from the harness, which a user of the app cannot do today.

Frontend lane on the prototype with `bg-background`: `npm test` 114 files / 1,315 tests
pass; `npm run lint` 0 errors (4 existing warnings in files this change does not touch);
`npm run build` passes.

### Where WebKit differs from the Chromium pass

- **The numbers, not the rule.** The page area is 892 high, not 800, and the stack 72px,
  not 113px, so the links overflow by 219px, not 352px. The rule gives the same result.
- **`100dvh`** is the page area's height: `100dvh`, `100vh`, `100svh` and `100lvh` all
  measured 892, and the `100dvh` sidebar followed the resize and the Find in Page bar
  (81px, the Mac window's own strip above the page). A Mac window has no toolbar that
  comes and goes, so the unit has nothing to differ over.
- **`position: sticky` with `self-start` in the flex row** pins as in Chromium: `aside`
  top equal to the stack's bottom at every one of the 11 scroll stops.
- **Tab does not reach links.** In the Mac window, Tab alone moved through the page's text
  fields and selects only; Option-Tab reaches the header buttons and the links. That is
  WebKit's default on macOS (`WKPreferences.tabFocusesLinks` is false in the shell, and
  Keyboard navigation is off on this Mac; not tried with it on). It is the same before
  and after, so it is not the layout's doing. With `tabFocusesLinks` switched on from the
  harness, Tab alone took the same 30 presses forward and 25 back.
- **Elastic overscroll moves the pinned parts with the page, as it already moves the
  header.** WebKit reports a negative `scrollY` in the stretch (-46 at the peak) and lays
  sticky boxes out against the stretched page. Pulled past the top, the header and the
  sidebar ride down together by the stretch; the footer's bottom reaches 926, below the
  892 window edge, and is back at 880 on release. Main's header does the same. Pulled
  past the bottom (47px), the header stays and the sidebar rises with the page's bottom
  edge: its top goes under the header (25) and the footer stays in view (833). Over 110
  frames each way the sidebar was never anywhere but against the header (offset 0) or the
  page's bottom edge (0 to 0.19px). The Chromium pass did not pull past the ends.
- **Scrolling the links past their end scrolls the page.** With the links at their end, a
  second gesture over them moved the page 2968 to 3343; pulling past their top moved it
  2968 to 2308. This is scroll chaining, the default in both engines, and the Chromium
  pass did not try it. `overscroll-behavior: contain` on the links scroller held the page
  (2968 to 2968). Where the links fit and there is nothing to scroll (the collapsed
  rail), a gesture over the rail still scrolled the page with `contain` set (2000 to
  2375), so it does not make the rail dead to the wheel.
- **A focus ring can be cut inside the list.** The first and last links showed a whole
  ring, as in Chromium. A link that already sits wholly inside the scroller, within 6px
  of its edge, takes focus without scrolling, and the scroller cuts the ring: Intelligence
  Access (808 to 839 against the scroller's bottom edge at 842.5; 2.6px of the ring gone)
  and, on the way back, Changes (72.4 to 103.6 against the top edge at 72; 5.6px gone).
  2 of 55 stops. It is geometry, not the engine, and would show in Chromium at a window
  height that puts a link there; the Chromium pass looked at the first and last links.
  With `scroll-padding-block: 12px` on the scroller (its own padding), 0 of 55 were cut.
- **Scrollbars.** Overlay scrollbars take no width from the links (`clientWidth` 239 of
  239), and the links end 12px short of the scroller's right edge. With "Show scroll
  bars: Always" the scroller gives up 17px (222 of 239): links go from 215px to 198px
  wide, no English label wraps or is cut off, and the footer keeps its 215px.

### The pinned strip, re-captured with `bg-background`

A strip with the update banner's own classes was put in the pinned stack and Row 061
scrolled under it (scrollY 3145). In a 130×29px patch of the strip where only row text can
be, the capture without `bg-background` on the wrapper holds 223 different colours (the
row's text shows through at nearly full strength); with it, 1. The loose end of 2026-12-01
is closed: the wrapper's background makes the strip opaque.

It also changes the header. The header is `bg-background/95 backdrop-blur`: on main, rows
show through it faintly (31 colours in a 130×36px patch of the header). With the wrapper
opaque that patch is 1 colour: the header goes flat. Leaving the wrapper clear and putting
`bg-background` on a `<div>` around the two notices only gave both: strip 1 colour,
header 31, as on main. That variant was made by changing the DOM in the harness, not in
the prototype's source, which carries `bg-background` on the wrapper as recommended on
2026-12-01.

### The extra Tab press of 2026-12-01, explained

It was the builds, not the layout. Between the "before" pod's build (`0e24e3a`) and the
prototype's base, the Devices group lost one child and gained two (#1015, #1020): the
navigation tree lists 25 entries against 26. Both counts fit 7 stops ahead of the links,
then every link: 32 and 33 forward, 24 and 25 back from the last link to the first. A scroller that had become a Tab
stop would have added a press forward and none back. Measured on matched builds, the
counts are equal: 30 and 25 in WebKit before and after, and in Chromium (Chrome 156, the
desktop app's browser pane at 1280×800) 30 stops to the last link before and after, none
of them in the sidebar a non-link. The check in the implementation is not needed.

### Not verified

- **What the screen shows, as opposed to what the page lays out.** `takeSnapshot` is
  WebKit's own flat paint of the page: it draws no `backdrop-blur` and no scrollbar,
  overlay or always-on. So the header's blur, how the overlay scrollbar's thumb sits in
  the 12px right of the links, and how the stretch of an overscroll looks were measured
  but not captured. A recording of the screen needs Screen Recording permission, which
  was not asked for. This is a look by eye for whoever ships it.
- **The signed app with its bundled backend**, for the reason given under the vehicle.
- **A user dragging the window's edge.** The resize was stepped and animated from code.
- **Light appearance.** Every capture is dark; the colour counts are for dark.
- **A header that wraps.** At 760 wide, the window's minimum, it is one row (69px).
- **German labels**, which are longer, in the 198px the links get with always-on
  scrollbars. **The drawer's footer** is still not prototyped.

### Follow-up needed to ship it

The 2026-12-01 draft issue body stands, with these changes.

1. **Where the opaque background goes** is a choice to make before building: on the
   pinned wrapper (one class; the header loses its faint see-through) or on a `<div>`
   around `<UpdateBanner />` and `<UpdateCheckNotice />` (the header stays as on main).
   The second changes nothing a user sees today, so it is the one to prefer.
2. **The links scroller gains two properties:** `overscroll-behavior: contain`, so the
   page keeps its place when the links reach their end, and `scroll-padding-block` equal
   to its 12px padding, so a focus ring is never cut. Both were set through the CSSOM in
   the Mac window, not built as classes (`overscroll-contain scroll-py-3`), and neither
   was run in Chromium.
3. **Done when** gains: a link that takes focus anywhere in the list shows its whole
   ring; scrolling the links past their end leaves the page where it was; and the look by
   eye above, in the Mac app, of the overlay scrollbar and an overscroll.
4. The Tab-stop check that the 2026-12-01 entry asked of the implementation is settled
   above and is dropped.

Two things this pass found are the shell's, not this issue's, and are the same before and
after: Tab alone reaches no link or button in the Mac window (one line,
`configuration.preferences.tabFocusesLinks = true` in `AppDelegate.buildWindow`, measured
above), and the app has no zoom command. Each is its own issue if wanted.

For #1074: the footer measured 215px wide expanded and 39px collapsed in WebKit (the 216
and 40 of 2026-12-01, less the sidebar's 1px border). Nothing else there changes.

Captures and raw numbers, outside the repo, in the maintainer's session handoff folder
`handoffs/2026-12-02-open-issues/sidebar-1075/`: `webkit-before-…` and
`webkit-after-…` PNGs for every row above, `…-layout.json`, `…-keyboard.json`,
`…-scrolling.json` and `…-extra.json` with every number, `08-strip-with-` and
`-without-bg-background.png` for the strip, and `harness/` with the driver and scripts.
