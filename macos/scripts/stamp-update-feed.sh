#!/usr/bin/env bash
# Stamps the Mac app's update settings into the Info.plist a bundle gets, and says what it stamped (#1087).
#
#   macos/scripts/stamp-update-feed.sh <Info.plist> <signing identity, or - for ad-hoc>
#
# Every build gets Sparkle's own schedule off (SUEnableAutomaticChecks, SUAllowsAutomaticUpdates) and the
# three settings without which the EdDSA signature is not the only say over what is installed
# (docs/spikes/macos-in-app-update.md): the feed must be signed (SURequireSignedFeed), the archive is
# verified before it is unpacked (SUVerifyUpdateBeforeExtraction), and a feed whose signature fails is never
# taken in a reduced form, however long it has failed (SUSignedFeedFailureExpirationInterval 0).
#
# The feed's address and the public key come from macos/update-feed.conf, through update-feed-conf.sh, both
# or neither: while the key is empty neither is stamped, and the app's updater stays off and says why in
# shell.log. UPDATE_FEED_CONFIG naming another file gives a build another feed and key, for a walk with a
# throwaway key; that is refused unless the identity is ad-hoc, which is not run and not distributed.
set -euo pipefail

macos=$(cd "$(dirname "$0")/.." && pwd)
usage="usage: stamp-update-feed.sh <Info.plist> <signing identity, or - for ad-hoc>"
plist=${1:?$usage}
identity=${2:?$usage}
die() { echo "build-app: $*" >&2; exit 1; }
[ -f "$plist" ] || die "there is no $plist to stamp the update settings into"

committed="$macos/update-feed.conf"
if [ -z "${UPDATE_FEED_CONFIG:-}" ] || [ "$UPDATE_FEED_CONFIG" -ef "$committed" ]; then
  conf=$committed from="macos/update-feed.conf"
else
  [ "$identity" = - ] ||
    die "UPDATE_FEED_CONFIG names $UPDATE_FEED_CONFIG, a feed address and update key other than the committed ones in macos/update-feed.conf, and this build would be signed as $identity. Only an ad-hoc build (SIGN_IDENTITY=-), which does not run and is not distributed, may carry another feed or key: an installed copy of a signed one would read that feed and trust that key. Unset UPDATE_FEED_CONFIG to build with the committed values."
  conf=$UPDATE_FEED_CONFIG from="$UPDATE_FEED_CONFIG (UPDATE_FEED_CONFIG, an ad-hoc build: not the committed values)"
fi
feed=$(UPDATE_FEED_CONFIG=$conf "$macos/scripts/update-feed-conf.sh" SUFeedURL)
key=$(UPDATE_FEED_CONFIG=$conf "$macos/scripts/update-feed-conf.sh" SUPublicEDKey)

for off in SUEnableAutomaticChecks SUAllowsAutomaticUpdates; do plutil -replace "$off" -bool NO "$plist"; done
plutil -replace SURequireSignedFeed -bool YES "$plist"
plutil -replace SUVerifyUpdateBeforeExtraction -bool YES "$plist"
plutil -replace SUSignedFeedFailureExpirationInterval -float 0 "$plist"
sealed="Sparkle's schedule off, a signed feed required, the archive verified before it is unpacked, and no reduced form for a feed that fails its signature"

if [ -z "$key" ]; then
  # Each is removed only where the plist carries it. Asked to remove a key that is not there, plutil says it could
  # not, on stdout on the hosted runner, and a build without a key then showed two lines that read as errors.
  for absent in SUFeedURL SUPublicEDKey; do
    if plutil -extract "$absent" xml1 -o - "$plist" >/dev/null 2>&1; then plutil -remove "$absent" "$plist"; fi
  done
  echo "build-app: in-app update is off in this build: $from has no update key (SUPublicEDKey is empty), so neither SUFeedURL nor SUPublicEDKey was stamped, and shell.log says so at every launch. Stamped: $sealed."
  exit 0
fi
[[ $key =~ ^[A-Za-z0-9+/]{43}=$ ]] ||
  die "the update key in $from (SUPublicEDKey) is not an Ed25519 public key: it must be the base64 of 32 bytes, 44 characters ending in =, as Sparkle's generate_keys -p prints it. A build carrying it could never verify an update. Correct the line, or empty it to build with the updater off."
[ -n "$feed" ] ||
  die "$from has an update key (SUPublicEDKey) and no feed address (SUFeedURL), and the updater needs both. Restore the SUFeedURL line from main."
if [ "$from" = macos/update-feed.conf ]; then pattern='^https://[^[:space:]]+$'; else pattern='^https?://[^[:space:]]+$'; fi
[[ $feed =~ $pattern ]] ||
  die "the feed address in $from (SUFeedURL) is '$feed', which is not an address this build may read: a committed feed is read over https, and a walk's may also be http. Correct the line."
plutil -replace SUFeedURL -string "$feed" "$plist"
plutil -replace SUPublicEDKey -string "$key" "$plist"
echo "build-app: in-app update is on in this build, stamped from $from: SUFeedURL $feed, SUPublicEDKey $key. Stamped with them: $sealed."
