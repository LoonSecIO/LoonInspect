#!/usr/bin/env bash
# Makes appcast.xml, the Mac app's signed update feed, for one release (#1074).
#
# The feed says which build a release offers and where its archive is, and an installed app
# trusts it only when it is signed by the EdDSA key the app carries. This script makes the feed
# for $TAG from the stapled zip macos/scripts/notarize.sh leaves, signs the zip and the feed, and
# checks both before it hands the feed on:
#
#   printf '%s\n' "$key" | TAG=v1.6.0 GITHUB_REPOSITORY=LoonSecIO/LoonInspect macos/scripts/make-appcast.sh
#
# The private key arrives on standard input, one line: the base64 of 32 bytes that Sparkle's
# `generate_keys -x` writes. It is held in this shell's memory, given to Sparkle's tools on their
# own standard input (--ed-key-file -), and never written to a file, an argument, the environment,
# a log or a keychain. In the macOS release workflow it is the one secret of the environment
# macos-update-feed, in a job that holds nothing else (macos/README.md, The update feed's key).
#
# The tools are Sparkle's own generate_appcast and sign_update, from the release zip that
# macos/shell/Package.resolved pins and SwiftPM checks: the same download the build uses, and no
# other. The archive is the zip, never the disk image: a disk image is signed with the Developer
# ID, and Sparkle would then accept that signature in place of the EdDSA one (docs/spikes/macos-in-app-update.md).
#
# generate_appcast signs the archive only when the app in it carries SUPublicEDKey, and the feed
# only when it carries SURequireSignedFeed. A build carries the key only once one is committed
# (#1087), and a mismatched key gets a warning and no signature. So this script signs both itself,
# whatever the bundle says.
#
# Environment: TAG and GITHUB_REPOSITORY; ASSETS, the directory holding the zip and SHA256SUMS,
# where appcast.xml is written (default macos/build); SPARKLE_BIN, a directory holding the two
# tools, instead of the pinned ones (the tests' fakes); UPDATE_FEED_CONFIG, as update-feed-conf.sh.
# Needs macOS, swift, python3 and shasum.
set -euo pipefail
set +x # never traced: a trace would print the key

macos=$(cd "$(dirname "$0")/.." && pwd)
scripts="$macos/scripts"
feed=appcast.xml
secret="the secret MACOS_UPDATE_FEED_PRIVATE_KEY of the environment macos-update-feed"
readme="macos/README.md, The update feed's key"
fail() { echo "::error::$*"; exit 1; }

[[ ${TAG:-} =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z.-]+)?$ ]] ||
  fail "'${TAG:-}' is not a version tag (vMAJOR.MINOR.PATCH, or a candidate such as v1.2.0-rc.1; docs/BRANCHING.md §1.1), so no update feed was made. Set TAG to the release the feed is for."
: "${GITHUB_REPOSITORY:?Set GITHUB_REPOSITORY to owner/name, the repository whose release carries the feed and its archive.}"
base=${TAG%%-*}
version=${base#v}
zip="LoonInspect-$version-arm64.zip"
assets=${ASSETS:-$macos/build}
command -v python3 >/dev/null || fail "python3 is not on PATH, and the feed is checked with it (macos/scripts/update_feed.py). No update feed was made."

scratch=$(mktemp -d "${TMPDIR:-/tmp}/looninspect-appcast.XXXXXX")
cache=
# shellcheck disable=SC2317  # reached through the trap
cleanup() {
  rm -rf "$scratch"
  # What generate_appcast unpacked: it keeps each archive it reads, by the archive's sha256.
  [ -z "$cache" ] || rm -rf "$cache"
}
trap cleanup EXIT
# A feed left by an earlier run is not this run's: after a refusal there is none to pick up.
rm -f "$assets/$feed"

public=$("$scripts/update-feed-conf.sh" SUPublicEDKey 2>"$scratch/conf-error") || fail "$(cat "$scratch/conf-error") No update feed was made."
feed_url=$("$scripts/update-feed-conf.sh" SUFeedURL)
[ -n "$public" ] ||
  fail "No update key is committed (macos/update-feed.conf, SUPublicEDKey is empty), so a feed made now could not be checked against the key a build carries, and none was made. That is the state before the key exists: a release owes no feed, and macOS release skips this job. To start signing feeds follow $readme; the public key is committed last."

[ -f "$assets/$zip" ] ||
  fail "There is no $zip in $assets, so there is nothing to make an update feed for. It is the stapled zip macos/scripts/notarize.sh leaves, named after the version in macos/shell/Info.plist: check that $TAG is the version this commit builds, and that the notarize job's files reached this job. No update feed was made."
[ -f "$assets/SHA256SUMS" ] && awk -v name="$zip" '$2 == name { listed = 1 } END { exit !listed }' "$assets/SHA256SUMS" ||
  fail "$assets has no SHA256SUMS that lists $zip, so the zip cannot be shown to be the one that was notarized, and no update feed was made. macos/scripts/notarize.sh writes SHA256SUMS beside the zip: check that all of the notarize job's files reached this job."
(cd "$assets" && shasum -a 256 -c SHA256SUMS >"$scratch/sums" 2>&1) || {
  cat "$scratch/sums"
  fail "The files in $assets do not match their SHA256SUMS (the lines above), so no update feed was made: a feed signs the zip it is given, and this is not the zip that was notarized. Run macOS release again from main; if it says so again, the files were damaged between the notarize job and this one."
}

# --- the key: standard input, one line, into this shell's memory and nowhere else --------------
[ ! -t 0 ] ||
  fail "The update signing key is read from standard input, and standard input here is a terminal, where typing it would show it. Pipe it in from where it is kept; the workflow pipes it from its secret ($readme). No update feed was made."
key=
IFS= read -r key || true
key=${key//[[:space:]]/}
[ -n "$key" ] ||
  fail "No update signing key arrived on standard input, so no update feed was made. In the macOS release workflow the key is $secret: the secret is missing or empty, or this run created the environment because it did not exist. Create the environment and store the secret ($readme), then run macOS release again from main."
[[ $key =~ ^[A-Za-z0-9+/]{43}=$ ]] ||
  fail "What arrived on standard input is not a Sparkle signing key, so no update feed was made. The key is one line, the base64 of 32 bytes (44 characters, ending in =), as generate_keys -x writes it; what arrived is ${#key} characters, or has characters base64 does not use. It was not shown or kept. Store the exported line again in $secret ($readme), then run macOS release again from main."
# with_key <command…>: runs it with the key as its standard input. printf is the shell's own, so
# the key is in no process's arguments, and a tool that exits without reading it is not a failure.
with_key() { (trap '' PIPE; printf '%s\n' "$key" 2>/dev/null || true) | "$@"; }
# say <text>: a tool's output, for the log, with the key struck out wherever a tool echoed it.
say() { local text=${1//"$key"/(the signing key, not shown)}; [ -z "$text" ] || printf '%s\n' "$text"; }

# --- Sparkle's tools, at the pinned release ------------------------------------------------------
bin=${SPARKLE_BIN:-}
if [ -z "$bin" ]; then
  # Brings the scratch directory to what Package.resolved pins, or fails; with it already there, it downloads nothing.
  swift package --package-path "$macos/shell" --scratch-path "$macos/build/swift" --only-use-versions-from-resolved-file resolve </dev/null ||
    fail "SwiftPM could not bring Sparkle's tools to the release macos/shell/Package.resolved pins; its lines are above. generate_appcast and sign_update come from that release's checked zip and from nowhere else, so no update feed was made. Check this machine's network and that Package.resolved matches Package.swift; docs/troubleshooting.md §25 has the download that never starts."
  bin="$macos/build/swift/artifacts/sparkle/Sparkle/bin"
fi
for tool in generate_appcast sign_update; do
  [ -x "$bin/$tool" ] ||
    fail "There is no $tool in $bin, where the Sparkle release macos/shell/Package.resolved pins keeps its tools, so no update feed was made. A Sparkle release that moved them needs the path in macos/scripts/make-appcast.sh changed in the pull request that moves the pin."
done

# --- make it ---------------------------------------------------------------------------------------
# Alone in a directory: generate_appcast reads every archive beside the one it is given, the disk image included.
work="$scratch/archive"
mkdir "$work"
cp "$assets/$zip" "$work/$zip"
sum=$(shasum -a 256 "$work/$zip" | cut -d' ' -f1)
[[ $sum =~ ^[0-9a-f]{64}$ ]] && cache="$HOME/Library/Caches/Sparkle_generate_appcast/$sum"
# Unpacked afresh every time, so the app's code signature is checked every time.
[ -z "$cache" ] || rm -rf "$cache"

home="https://github.com/$GITHUB_REPOSITORY"
flags=(--ed-key-file - --download-url-prefix "$home/releases/download/$TAG/" --link "$home/releases/tag/$TAG" --maximum-deltas 0 -o "$scratch/$feed")
[ "$TAG" = "$base" ] || flags+=(--channel candidate)
rc=0
said=$(cd "$work" && with_key "$bin/generate_appcast" "${flags[@]}" "$work" 2>&1) || rc=$?
say "$said"
[ "$rc" = 0 ] && [ -s "$scratch/$feed" ] ||
  fail "Sparkle's generate_appcast wrote no feed for $zip (it exited $rc); its lines are above. 'Skipped' or 'No usable archives' means it could not read the app in the zip, or the app's code signature does not verify: check the zip with ditto -x -k and codesign --verify --strict --deep. 'Private key not decoded' means the key is not the line generate_keys -x writes ($readme). No update feed was handed on."
case $said in *"Warning: SUPublicEDKey in the app"*)
  fail "The app in $zip carries an update key (SUPublicEDKey in its Info.plist) that is not the public half of the key this feed is signed with. An installed copy of this build would refuse every update signed with this key. The build takes its key from macos/update-feed.conf at the commit it was built from, and the signing key is $secret: on the Mac that holds the key, generate_keys -p prints the public half, which says which of the two is wrong ($readme). No update feed was handed on."
  ;;
esac

# sign_update -p prints the signature alone, the base64 of 64 bytes. Its other lines are for the log; nothing it prints goes to a file.
rc=0
said=$(with_key "$bin/sign_update" -p --ed-key-file - "$work/$zip" 2>&1) || rc=$?
signature=$(printf '%s\n' "$said" | grep -E '^[A-Za-z0-9+/]{86}==$' | tail -n 1 || true)
say "$(printf '%s\n' "$said" | grep -vE '^[A-Za-z0-9+/]{86}==$' || true)"
[ "$rc" = 0 ] && [ -n "$signature" ] ||
  fail "Sparkle's sign_update did not sign $zip (it exited $rc); its lines are above. No update feed was handed on. Run macOS release again from main; if it says so again, report the lines (docs/troubleshooting.md §8)."
rc=0
said=$(python3 -I "$scripts/update_feed.py" add-archive-signature --feed "$scratch/$feed" --signature "$signature") || rc=$?
[ "$rc" = 0 ] || { [ "$rc" != 1 ] || fail "$said No update feed was handed on. Read generate_appcast's lines above; if they do not say why, report them (docs/troubleshooting.md §8)."; fail "Writing the archive's signature into the feed failed before it reached an answer (python3 exited $rc; its lines are above). No update feed was handed on."; }

rc=0
said=$(with_key "$bin/sign_update" --ed-key-file - "$scratch/$feed" 2>&1) || rc=$?
say "$said"
[ "$rc" = 0 ] ||
  fail "Sparkle's sign_update did not sign the feed (it exited $rc); its lines are above. No update feed was handed on. Run macOS release again from main; if it says so again, report the lines (docs/troubleshooting.md §8)."

# --- check it: first as Sparkle's own tool does, with the key; then as a build will, with the public half alone ---
# accepted <what, for the error> <file> [<signature>]: sign_update --verify, which takes a feed's signature from the feed itself.
accepted() {
  local what=$1 rc=0
  shift
  said=$(with_key "$bin/sign_update" --verify --ed-key-file - "$@" 2>&1) || rc=$?
  say "$said"
  [ "$rc" = 0 ] ||
    fail "Sparkle's own sign_update --verify does not accept the signature just made for $what (it exited $rc); its lines are above. No update feed was handed on. Run macOS release again from main; if it says so again, report the lines (docs/troubleshooting.md §8)."
}
accepted "the feed" "$scratch/$feed"
accepted "$zip" "$work/$zip" "$signature"
rc=0
report=$(python3 -I "$scripts/update_feed.py" check --stage made --tag "$TAG" --repository "$GITHUB_REPOSITORY" \
  --key "$public" --feed-url "$feed_url" --feed "$scratch/$feed" --archive "$work/$zip") || rc=$?
[ "$rc" = 0 ] || { [ "$rc" != 1 ] || fail "$report"; fail "The check of the update feed against the committed key did not reach an answer (python3 exited $rc; its lines are above). No update feed was handed on."; }
key=

cp "$scratch/$feed" "$assets/$feed"
echo "::notice::$assets/$feed is made for $TAG. Sparkle's sign_update --verify accepts the feed and the archive's signature, and so does the public key committed in macos/update-feed.conf: $report"
