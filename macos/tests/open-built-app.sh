#!/usr/bin/env bash
# Opens the app a build made, on a disposable CI runner only: a first launch and a second one, each without a
# window, answered by its own server and stopped by SIGTERM with nothing left running (#1165). It uses the
# account's real LoonInspect folder and login keychain, as the app does, so it refuses to run anywhere else.
#
#   macos/tests/open-built-app.sh /path/to/LoonInspect.app
set -euo pipefail
die() { echo "open-built-app: $*" >&2; exit 1; }
[ "${GITHUB_ACTIONS:-}" = true ] && [ "${RUNNER_ENVIRONMENT:-}" = github-hosted ] ||
  die "this opens LoonInspect as the logged-in account, with its real data folder and keychain items. Run it on a hosted runner only."
support="$HOME/Library/Application Support/LoonInspect"
[ ! -e "$support" ] || die "$support exists, so this is not a fresh runner. Nothing was opened."
app="$RUNNER_TEMP/open-built-app/LoonInspect.app"
mkdir -p "${app%/*}"
ditto "$1" "$app"

# The build is signed ad-hoc with the hardened runtime, under which a process loads only its own team's libraries,
# and an ad-hoc signature has no team. This copy keeps every byte of code and drops that flag, so that it opens.
find "$app" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' \) -print0 | while IFS= read -r -d '' file; do
  if file -b "$file" | grep Mach-O >/dev/null; then codesign --force --sign - --timestamp=none "$file" 2>/dev/null; fi
done
codesign --force --deep --sign - --timestamp=none "$app" 2>/dev/null
codesign --verify --strict "$app"

sw_vers
for launch in first second; do
  out="$RUNNER_TEMP/$launch.txt"
  UPDATE_CHECK=false "$app/Contents/MacOS/LoonInspect" --headless > "$out" 2> "$out.err" &
  pid=$!
  for _ in $(seq 240); do
    if grep "LoonInspect is up at" "$out" >/dev/null || ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep 1
  done
  url=$(sed -n 's/^LoonInspect is up at \(http[^ ]*\).*/\1/p' "$out")
  [ -n "$url" ] || { tail -40 "$out.err" "$support/logs/backend.log" >&2 || true; die "the $launch launch did not come up"; }
  curl -fsS "${url}api/health" >/dev/null || die "the $launch launch's server did not answer /api/health"
  kill -TERM "$pid"
  status=0
  wait "$pid" || status=$?
  [ "$status" = 0 ] || { tail -20 "$out.err" >&2; die "SIGTERM ended the $launch launch with status $status, and a clean stop is 0"; }
  left=$(ps -axww -o pid=,comm= | grep "$app/Contents/" || true)
  [ -z "$left" ] || die "the $launch launch stopped and left these running: $left"
  if grep -E "killing it|SIGQUIT" "$support/logs/shell.log" >&2; then die "the $launch launch had to end a service by force"; fi
  echo "PASS: the $launch launch came up, answered and stopped cleanly"
done
grep -E "healthy at|stopped$" "$support/logs/shell.log"
