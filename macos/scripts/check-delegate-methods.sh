#!/usr/bin/env bash
# Refuses a built shell that WebKit, AppKit or Sparkle could not call back (#1165): each method in
# macos/shell/delegate-methods.txt has to be in the program's own Objective-C method lists, which is where they look.
# The compiler's warning is not enough: a build with nothing left to compile does not repeat it.
#
#   macos/scripts/check-delegate-methods.sh macos/build/LoonInspect.app/Contents/MacOS/LoonInspect
set -euo pipefail
list="$(cd "$(dirname "$0")/.." && pwd)/shell/delegate-methods.txt"
die() { echo "check-delegate-methods: $*" >&2; exit 1; }
methods=$(xcrun dyld_info -objc "$1") || die "dyld_info could not read $1. It comes with Xcode: check xcode-select -p."
missing=
while read -r class method || [ -n "$class" ]; do
  case "$class" in ''|'#'*) continue ;; esac
  # A class's own method: -[_TtC11LoonInspect11AppDelegate webView:…]
  grep -F -- "$class $method]" <<<"$methods" | grep -F -- '-[_TtC' >/dev/null || missing="$missing $class.$method"
done < "$list"
[ -z "$missing" ] ||
  die "nothing would call these in this build:$missing. The compiler's note, \"nearly matches\", has the declaration it wanted: remove macos/build/swift and build again to see it (docs/troubleshooting.md §25). Take a method that was removed on purpose out of macos/shell/delegate-methods.txt."
