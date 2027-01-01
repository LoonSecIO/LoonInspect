#!/usr/bin/env bash
# Native shell checks use disposable files and processes, never this Mac's LoonInspect data.
set -euo pipefail
macos=$(cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d "${TMPDIR:-/tmp}/looninspect-native-tests.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
python3 "$macos/tests/test_shell_reliability.py"
python3 "$macos/tests/test_inventory_cli.py"
python3 "$macos/tests/test_mgmt.py"
# What the files above leave open of the managed install (#1116, #1117, #1118, #1122, #1127, #1128): the
# launch refused under the maintenance gate, whom looninspectctl believes, the management tool's
# guards, and what build-mgmt-pkg.sh builds and refuses. Disposable fixtures; nothing is installed.
python3 "$macos/tests/test_maintenance_gate.py"
python3 "$macos/tests/test_inventory_socket_trust.py"
python3 "$macos/tests/test_mgmt_guards.py"
python3 "$macos/tests/test_mgmt_pkg_build.py"
# Who the app hears a managed update's request from, and when the request is over (#1116). Nothing quits.
python3 "$macos/tests/test_managed_quit_socket.py"
# The two Jamf policy examples in macos/mgmt, run in sh and in dash against the same disposable fixtures, and
# the lines and exit statuses docs/macos-jamf-deployment.md shows for them (#1118, #1129).
python3 "$macos/tests/test_jamf_policy_examples.py"
# The app's own main.swift, window and listener in the language mode it is built in: every delegate method is
# one WebKit and AppKit find, and --headless stops its services (#1165). It opens no window.
python3 "$macos/tests/test_shell_language_mode.py"
# The order of the app's build number, which Sparkle orders releases by (#1074).
python3 "$macos/tests/test_build_number.py"
# The web app the Mac app carries, and the one job of the release workflow that makes it.
python3 "$macos/tests/test_web_build.py"
# What build-app.sh stamps into Info.plist for each state of macos/update-feed.conf (#1087).
python3 "$macos/tests/test_update_feed_stamp.py"
# Where the shell wires in-app update, which the window harness shows only on a Mac with a window session (#1087).
python3 "$macos/tests/test_in_app_update_wiring.py"
swiftc -module-cache-path "$scratch/module-cache" \
  "$macos/shell/Sources/LoonInspect/ExportDestination.swift" \
  "$macos/tests/test_exports.swift" -o "$scratch/exports"
"$scratch/exports"

# Which addresses a page may send to the default browser, then the window's own decision about each.
swiftc -module-cache-path "$scratch/module-cache" \
  "$macos/shell/Sources/LoonInspect/ExternalLink.swift" \
  "$macos/tests/test_external_link.swift" -o "$scratch/external-link"
"$scratch/external-link"
python3 "$macos/tests/test_window_links.py"

swiftc -module-cache-path "$scratch/module-cache" \
  "$macos/shell/Sources/LoonInspect/"{Tools,Supervisor,MCPCommand,InAppUpdating,ManagedSettings}.swift \
  "$macos/tests/test_app_copy.swift" -o "$scratch/app-copy"
"$scratch/app-copy"

swiftc -module-cache-path "$scratch/module-cache" \
  "$macos/uninstall/Uninstall.swift" "$macos/tests/test_uninstall.swift" -o "$scratch/uninstall-tests"
"$scratch/uninstall-tests"
# Compile the actual macOS/Security entry point for the oldest macOS the app runs on, as build-app.sh does
# (LSMinimumSystemVersion, #1113), but never run it against the host.
minimum=$(plutil -extract LSMinimumSystemVersion raw -o - "$macos/shell/Info.plist")
swiftc -target "$(uname -m)-apple-macosx$minimum" -module-cache-path "$scratch/module-cache" \
  "$macos/uninstall/Uninstall.swift" "$macos/uninstall/main.swift" -o "$scratch/LoonInspect-Uninstall"
"$scratch/LoonInspect-Uninstall" --help
