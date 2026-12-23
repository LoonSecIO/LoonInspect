#!/usr/bin/env bash
# Opens the app a build made, on a disposable CI runner only: a first launch and a second one, each without a
# window, answered by its own server and stopped by SIGTERM with its shell, server and database gone (#1165). It uses
# the account's real LoonInspect folder and login keychain, as the app does, so it refuses to run anywhere else.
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

# codesign's own words are shown only when it refuses: it says one line for each file it signs.
sign() {
  local said
  said=$(codesign --force --sign - --timestamp=none "$@" 2>&1) || die "codesign refused ${*: -1}: $said"
}
# The build is signed ad-hoc with the hardened runtime, under which a process loads only its own team's libraries,
# and an ad-hoc signature has no team. This copy keeps every byte of code and drops that flag, so that it opens.
find "$app" -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' \) -print0 | while IFS= read -r -d '' file; do
  if file -b "$file" | grep Mach-O >/dev/null; then sign "$file"; fi
done
sign --deep "$app"
codesign --verify --strict "$app"
# What runs from this copy: the shell, its server and its database.
running() { ps -axww -o pid=,comm= | grep "$app/Contents/" || true; }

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
  curl -fsS --max-time 30 "${url}api/health" >/dev/null || die "the $launch launch's server did not answer /api/health"
  # The check for what is left has to be one that sees the services while they run.
  for service in postgres/bin/postgres python/bin/python; do
    running | grep "/Contents/Resources/$service" >/dev/null || die "the $launch launch is up, and ps does not show its $service: $(running)"
  done
  kill -TERM "$pid"
  # LoonInspect's own stop takes 80 s at most, forced ends included.
  for _ in $(seq 100); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  if kill -0 "$pid" 2>/dev/null; then tail -20 "$support/logs/shell.log" >&2; die "the $launch launch was still running 100 s after SIGTERM"; fi
  status=0
  wait "$pid" || status=$?
  [ "$status" = 0 ] || { tail -20 "$out.err" >&2; die "SIGTERM ended the $launch launch with status $status, and a clean stop is 0"; }
  left=$(running)
  [ -z "$left" ] || die "the $launch launch stopped and left these running: $left"
  if grep -E "killing it|SIGQUIT" "$support/logs/shell.log" >&2; then die "the $launch launch had to end a service by force"; fi
  echo "PASS: the $launch launch came up, answered and stopped cleanly"
done
grep -E "healthy at|stopped$" "$support/logs/shell.log"
