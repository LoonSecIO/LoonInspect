#!/usr/bin/env bash
# Prints one value of macos/update-feed.conf, the Mac app's update feed settings (#1074), or
# nothing when its line is empty.
#
#   macos/scripts/update-feed-conf.sh SUPublicEDKey   # the committed update key, or nothing: no key yet
#   macos/scripts/update-feed-conf.sh SUFeedURL       # the address an installed app asks
#
# An empty SUPublicEDKey is a state, not a fault: until a key is committed no release owes an
# update feed. A missing file is a fault, because then nothing says which state this commit is in.
# UPDATE_FEED_CONFIG names another file to read; the tests use it, and so does a trial of
# make-appcast.sh with a throwaway key.
set -euo pipefail

macos=$(cd "$(dirname "$0")/.." && pwd)
conf=${UPDATE_FEED_CONFIG:-$macos/update-feed.conf}
name=${1:-}
case $name in
  SUPublicEDKey | SUFeedURL) ;;
  *) echo "usage: update-feed-conf.sh SUPublicEDKey|SUFeedURL" >&2; exit 2 ;;
esac
[ -f "$conf" ] || {
  echo "update-feed-conf: there is no $conf, the file that says where the Mac app's update feed is and which key signs it, so it is not known whether a release owes a feed. Restore macos/update-feed.conf from main; with UPDATE_FEED_CONFIG set, check the path it names." >&2
  exit 1
}
# The first line that sets the name; everything after its first "=", without spaces (a base64 key ends in "=").
awk -v name="$name" 'index($0, name "=") == 1 && !seen { seen = 1; value = substr($0, length(name) + 2); gsub(/[[:space:]]/, "", value); print value }' "$conf"
