#!/usr/bin/env bash
# Native shell checks use disposable files and processes, never this Mac's LoonInspect data.
set -euo pipefail
macos=$(cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d "${TMPDIR:-/tmp}/looninspect-native-tests.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
python3 "$macos/tests/test_shell_reliability.py"
python3 "$macos/tests/test_inventory_cli.py"
python3 "$macos/tests/test_mgmt.py"
# The order of the app's build number, which Sparkle orders releases by (#1074).
python3 "$macos/tests/test_build_number.py"
# What build-app.sh stamps into Info.plist for each state of macos/update-feed.conf (#1087).
python3 "$macos/tests/test_update_feed_stamp.py"
# Where the shell wires in-app update, which the window harness shows only on a Mac with a window session (#1087).
python3 "$macos/tests/test_in_app_update_wiring.py"
swiftc -module-cache-path "$scratch/module-cache" \
  "$macos/shell/Sources/LoonInspect/ExportDestination.swift" \
  "$macos/tests/test_exports.swift" -o "$scratch/exports"
"$scratch/exports"

swiftc -module-cache-path "$scratch/module-cache" \
  "$macos/uninstall/Uninstall.swift" "$macos/tests/test_uninstall.swift" -o "$scratch/uninstall-tests"
"$scratch/uninstall-tests"
# Compile the actual macOS/Security entry point for the oldest macOS the app runs on, as build-app.sh does
# (LSMinimumSystemVersion, #1113), but never run it against the host.
minimum=$(plutil -extract LSMinimumSystemVersion raw -o - "$macos/shell/Info.plist")
swiftc -target "$(uname -m)-apple-macosx$minimum" -module-cache-path "$scratch/module-cache" \
  "$macos/uninstall/Uninstall.swift" "$macos/uninstall/main.swift" -o "$scratch/LoonInspect-Uninstall"
"$scratch/LoonInspect-Uninstall" --help
