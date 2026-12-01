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
