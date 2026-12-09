#!/usr/bin/env bash
# The Mac app's files and the GitHub release they ship on.
#
# This repository's releases are immutable: a published release takes no more files (GitHub
# answers "Cannot upload assets to an immutable release"). So the files go onto a draft, and
# publishing the draft is the release.
#
#   release-assets.sh draft   make the draft release for $TAG at $SHA from the files in $ASSETS,
#                             or refill the draft an earlier run of the same commit made; then say
#                             what it still owes: lines of its notes to fill, and $SHA's images
#   release-assets.sh check   after publication: $TAG carries the files and they match their sums,
#                             and no line of its notes is still marked to be filled in
#
# The update feed (#1074). Once an update key is committed in macos/update-feed.conf (SUPublicEDKey),
# a release owes appcast.xml as well: the signed feed macos/scripts/make-appcast.sh makes, which an
# installed app reads to update itself. Then draft carries four files and refuses to make a draft
# without a feed that holds, and check refuses a release published without one. "Holds" is the
# same in both, and needs the public key only (macos/scripts/update_feed.py): the feed is signed
# by the committed key, it describes this release and names its zip, its signature for the zip
# verifies, and its build number is higher than the feed of the release before it, in version
# order, or no earlier release carries one. Until a key is committed nothing here asks for a feed.
#
# A line of the notes filled in at the tag carries the marker *(filled in at the tag)*
# (docs/releases/README.md). The draft writes $SHA over it on the "Release commit:" line; every
# other marked line is a person's to fill, and is named until it is.
#
# Needs gh (signed in, or GH_TOKEN) and jq, and python3 once an update key is committed.
# Environment: TAG and GITHUB_REPOSITORY; for draft also SHA (the full commit the files were built
# from), ASSETS (the directory holding the disk image, the zip, SHA256SUMS and, when one is owed,
# appcast.xml) and, optionally, NOTES_ROOT (a checkout whose docs/releases/<tag>.md becomes the
# draft's notes; default: the current directory).
set -euo pipefail

scripts=$(cd "$(dirname "$0")" && pwd)
nl=$'\n'
fail() { echo "::error::$*"; exit 1; }
# annotate <level> <message>: one workflow command, escaped so a message quoting lines keeps them.
annotate() { local text=${2//%/%25}; text=${text//$'\r'/%0D}; echo "::$1::${text//$'\n'/%0A}"; }
sums() { if command -v sha256sum >/dev/null 2>&1; then sha256sum --check SHA256SUMS; else shasum -a 256 -c SHA256SUMS; fi; }
# The marker is written *(filled in at the tag)*; any *(filled in …)* is read as one.
marker='\*\([Ff]illed in[^)]*\)\*'
# marked <file>: each line of the notes in <file> that still carries the marker, as "    line N: …".
marked() { tr -d '\r' <"$1" | grep -anE "$marker" | sed 's/^\([0-9]*\):/    line \1: /' || true; }
counted() { local n; n=$(grep -c . <<<"$1"); if [ "$n" = 1 ]; then echo "1 line"; else echo "$n lines"; fi; }

mode=${1:-}
case $mode in draft | check) ;; *) echo "usage: release-assets.sh draft|check (see the comment at the top of this file)" >&2; exit 2 ;; esac
: "${GITHUB_REPOSITORY:?Set GITHUB_REPOSITORY to owner/name, the repository whose release this is.}"
[[ ${TAG:-} =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z.-]+)?$ ]] ||
  fail "'${TAG:-}' is not a version tag (vMAJOR.MINOR.PATCH, or a candidate such as v1.2.0-rc.1; docs/BRANCHING.md §1.1), so no release was touched."
base=${TAG%%-*}
version=${base#v}
files=("LoonInspect-$version-arm64.dmg" "LoonInspect-$version-arm64.zip" SHA256SUMS)

scratch=$(mktemp -d "${TMPDIR:-/tmp}/looninspect-release-assets.XXXXXX")
trap 'rm -rf "$scratch"' EXIT

# try_ask <gh api arguments>: leaves the answer in $answer, empty for a 404, and fails after showing
# GitHub's error for any other failure: the question went unanswered, which is never "there is none".
answer=
try_ask() {
  if answer=$(gh api "$@" 2>"$scratch/gh-error"); then return 0; fi
  answer=
  if grep -q 'HTTP 404' "$scratch/gh-error"; then return 0; fi
  cat "$scratch/gh-error"
  return 1
}
# ask <what, for the error> <gh api arguments>: try_ask, and an unanswered question stops the run.
ask() {
  local what=$1
  shift
  try_ask "$@" ||
    fail "Asking GitHub for $what failed. That is not the same as there being none: the question went unanswered (see the line above). Check that this job's token may read this repository's releases (contents: write for the draft job, contents: read for the check), then run it again. Nothing was uploaded."
}

# The update feed: owed once an update key is committed, and not before.
feed=appcast.xml
update_key=$("$scripts/update-feed-conf.sh" SUPublicEDKey 2>"$scratch/conf-error") || fail "$(cat "$scratch/conf-error") No release was touched."
feed_url=$("$scripts/update-feed-conf.sh" SUFeedURL)
carried=("${files[@]}")
holds="${files[0]}, ${files[1]} and SHA256SUMS"
number=three
feed_line="No update key is committed (macos/update-feed.conf), so this release owes no update feed and carries none."
if [ -n "$update_key" ]; then
  carried+=("$feed")
  holds="${files[0]}, ${files[1]}, SHA256SUMS and $feed"
  number=four
  command -v python3 >/dev/null || fail "python3 is not on PATH, and an update key is committed, so the update feed has to be checked with it (macos/scripts/update_feed.py). No release was touched."
fi
# previous_feed <the releases GitHub listed> <what to do when its feed cannot be fetched>: the published
# release before $TAG, in version order, that carries a feed. Leaves its tag in $previous, empty when
# there is none, and its feed in $scratch/previous.
previous=
previous_feed() {
  local rc=0
  previous=$(jq -r --arg feed "$feed" '.[] | select(.draft == false and any(.assets[]?; .name == $feed)) | .tag_name' <<<"$1" |
    python3 -I "$scripts/update_feed.py" previous --tag "$TAG") || rc=$?
  [ "$rc" = 0 ] || fail "Finding the release before $TAG did not reach an answer (exit $rc; the lines above say why), so its build number could not be compared. $2"
  [ -n "$previous" ] || return 0
  gh release download "$previous" --repo "$GITHUB_REPOSITORY" --dir "$scratch/previous" --pattern "$feed" ||
    fail "Could not download $feed from $previous, the release before $TAG, so whether $TAG's build number is higher went unanswered; the lines above say why. That is not the same as it being higher. $2"
}
# check_feed <made|draft|published> <the directory holding the feed and the zip>: leaves one sentence
# about a feed that holds in $feed_line, or refuses with the sentence update_feed.py gives for that stage.
check_feed() {
  local rc=0 before=(--previous-tag "$previous" --previous-feed "$scratch/previous/$feed")
  feed_line=$(python3 -I "$scripts/update_feed.py" check --stage "$1" --tag "$TAG" --repository "$GITHUB_REPOSITORY" \
    --key "$update_key" --feed-url "$feed_url" --feed "$2/$feed" --archive "$2/${files[1]}" "${before[@]}") || rc=$?
  [ "$rc" = 0 ] || { [ "$rc" != 1 ] || fail "$feed_line"; fail "The check of the update feed did not reach an answer (python3 exited $rc; the lines above say why), which is not the same as the feed holding. Run it again; if it says so again, report the lines (docs/troubleshooting.md §8)."; }
}

if [ "$mode" = check ]; then
  ask "the published release $TAG" "repos/$GITHUB_REPOSITORY/releases/tags/$TAG"
  [ -n "$answer" ] || fail "GitHub has no published release named $TAG, so there is nothing to check. This check runs when a release is published; if you ran it by hand, name a published tag."
  release=$answer
  jq -r '.body // ""' <<<"$release" >"$scratch/published.md"
  owed=$(marked "$scratch/published.md")
  # Said before the files are checked, so a release short of both hears of both.
  [ -z "$owed" ] ||
    annotate error "$TAG was published with $(counted "$owed") of its notes still marked to be filled in at the tag, and its release page shows the marker. A published release here takes no more files, but the body of an immutable release can still be edited: under Releases, edit $TAG, fill in each line below, save, and re-run this job, which reads the notes again.$nl$owed"
  missing=
  for file in "${files[@]}"; do
    jq -e --arg name "$file" 'any(.assets[]; .name == $name)' <<<"$release" >/dev/null || missing="$missing $file"
  done
  [ -z "$missing" ] || fail "$TAG was published without$missing, so this release does not carry the Mac app, and a published release here takes no more files (this repository's releases are immutable). The container images are not affected. To ship the Mac app, publish the next version from a draft: Actions › macOS release › Run workflow, on main, with the next tag (after a candidate, the next -rc.N), then publish the draft it makes (macos/README.md, Release)."
  if [ -n "$update_key" ] && ! jq -e --arg name "$feed" 'any(.assets[]; .name == $name)' <<<"$release" >/dev/null; then
    if [ "$TAG" = "$base" ]; then
      asked="$TAG is not a prerelease, so once it is the latest release it is the one the address installed apps ask leads to ($feed_url), and that address answers Not Found until a later release carries a feed: Check for Updates fails in every installed app until then."
    else
      asked="$TAG is a prerelease, so the address installed apps ask ($feed_url) is not affected."
    fi
    fail "$TAG was published without $feed, the signed update feed a release owes once an update key is committed (macos/update-feed.conf), so no installed app is offered $TAG from inside the app, and a published release here takes no more files (this repository's releases are immutable). $asked The disk image on $TAG still installs by hand. This happens when a release is created directly, or a draft is published that the workflow did not make. Publish the next version from a draft the workflow makes: Actions › macOS release › Run workflow, on main, with the next tag (after a candidate, the next -rc.N), then publish that draft (macos/README.md, Release)."
  fi
  patterns=()
  for file in "${carried[@]}"; do patterns+=(--pattern "$file"); done
  gh release download "$TAG" --repo "$GITHUB_REPOSITORY" --dir "$scratch/published" "${patterns[@]}" ||
    fail "Could not download the files published on $TAG; the lines above say why. Re-run this job: the release is not changed by it."
  (cd "$scratch/published" && sums) ||
    fail "The files published on $TAG do not match the SHA256SUMS published beside them, so the Mac app should not be installed from this release. Nothing can replace a published file here: publish the next version from a fresh draft (macos/README.md, Release)."
  if [ -n "$update_key" ]; then
    ask "this repository's releases" --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100"
    previous_feed "$answer" "Re-run this job: the release is not changed by it."
    check_feed published "$scratch/published"
  fi
  [ -z "$owed" ] || exit 1
  echo "::notice::$TAG carries $holds, and both files match their sums. $feed_line"
  exit 0
fi

# --- draft ---------------------------------------------------------------------------------
[[ ${SHA:-} =~ ^[0-9a-f]{40}$ ]] || fail "SHA must be the full commit the files were built from; '${SHA:-}' is not one. No release was touched."
: "${ASSETS:?Set ASSETS to the directory that holds the disk image, the zip and SHA256SUMS.}"
notes_root=$(cd "${NOTES_ROOT:-.}" && pwd)
cd "$ASSETS"
for file in "${files[@]}"; do
  [ -f "$file" ] || fail "There is no $file among the built files, so there is nothing to put on a draft for $TAG. The build names its files after the version in macos/shell/Info.plist: check that $TAG is the version this commit builds. No release was touched."
done
sums >/dev/null || fail "The built files do not match their SHA256SUMS, so nothing was uploaded. Run the workflow again; if it says so again, the files were damaged between the build job and this one."
[ -z "$update_key" ] || [ -f "$feed" ] ||
  fail "An update key is committed (macos/update-feed.conf), so a release owes its signed update feed, and there is no $feed among the built files. Nothing was uploaded, and no draft was made for $TAG. The workflow's update feed job makes the feed between the notarize job and this one: open it in this run. If it failed, its own error says why; if it was skipped or is not there, run macOS release again from main (docs/troubleshooting.md §25)."

ask "the tag $TAG" "repos/$GITHUB_REPOSITORY/git/ref/tags/$TAG"
tagged=
if [ -n "$answer" ]; then
  tagged=$(jq -r '.object.sha' <<<"$answer")
  if [ "$(jq -r '.object.type' <<<"$answer")" = tag ]; then # an annotated tag: one more step to its commit
    ask "the commit the tag $TAG names" "repos/$GITHUB_REPOSITORY/git/tags/$tagged"
    tagged=$(jq -r '.object.sha // empty' <<<"$answer")
  fi
fi
ask "this repository's releases" --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100"
releases=$answer
matches=$(jq -c --arg tag "$TAG" '.[] | select(.tag_name == $tag) | {draft, target: .target_commitish, url: .html_url}' <<<"$releases")

published=$(jq -r 'select(.draft == false) | .url' <<<"$matches" | head -n 1)
[ -z "$published" ] || fail "$TAG is already published ($published), and a published release here takes no more files: this repository's releases are immutable. Nothing was uploaded. Run the workflow again with the next version (after a candidate, the next -rc.N)."
[ -z "$tagged" ] || [ "$tagged" = "$SHA" ] ||
  fail "The tag $TAG already names $tagged, not $SHA, the commit these files were built from, and a published tag never moves. Nothing was uploaded. Run the workflow again with the next version."

# The feed is checked before anything is uploaded: a draft is a publication waiting to happen.
if [ -n "$update_key" ]; then
  previous_feed "$releases" "Nothing was uploaded. Run the workflow again."
  check_feed draft .
fi

drafts=$(jq -c 'select(.draft == true)' <<<"$matches")
count=$(grep -c . <<<"$drafts" || true)
if [ "$count" -gt 1 ]; then
  fail "There are $count drafts named $TAG, so it is not clear which one to fill. Nothing was uploaded. Delete the stale ones under Releases, leave one or none, and run the workflow again."
elif [ "$count" -eq 1 ]; then
  target=$(jq -r '.target' <<<"$drafts")
  [ "$target" = "$SHA" ] ||
    fail "The draft for $TAG ($(jq -r '.url' <<<"$drafts")) was made from $target, not from $SHA, the commit this run built. Nothing was uploaded. If that draft is stale, delete it under Releases and run the workflow again; if it is the one you mean to release, publish it instead."
  gh release upload "$TAG" --repo "$GITHUB_REPOSITORY" --clobber "${carried[@]}" ||
    fail "GitHub refused the files for the draft of $TAG; the lines above say why. The draft is still a draft: run the workflow again, and a second run replaces its files."
  did="An earlier run's draft for this commit was found, and its $number files were replaced; its title and notes were left as they were."
else
  if [ "$TAG" != "$base" ]; then
    echo "Release candidate for $base. It exists to prove the release workflows at a publication; use $base when it is published." >"$scratch/body.md"
    body="a one-line candidate note"
  elif [ -f "$notes_root/docs/releases/$TAG.md" ]; then
    if grep -qx -- '---' "$notes_root/docs/releases/$TAG.md"; then # the notes are what follows the file's first rule
      awk 'seen; /^---$/ { seen = 1 }' "$notes_root/docs/releases/$TAG.md" >"$scratch/notes.md"
    else
      cp "$notes_root/docs/releases/$TAG.md" "$scratch/notes.md"
    fi
    # The one marked line this script can fill: the commit it built.
    sed -E "s/Release commit: $marker/Release commit: \`$SHA\`/" "$scratch/notes.md" >"$scratch/body.md"
    body="docs/releases/$TAG.md"
    cmp -s "$scratch/notes.md" "$scratch/body.md" || body="$body, with the commit written on its Release commit: line"
  else
    echo "Release notes: *(filled in at the tag)*. docs/releases/$TAG.md was not found at $SHA, so this draft has none yet: write them here before publishing." >"$scratch/body.md"
    body="a placeholder, because docs/releases/$TAG.md was not found"
  fi
  flags=(--draft --target "$SHA" --title "LoonInspect $TAG" --notes-file "$scratch/body.md")
  [ "$TAG" = "$base" ] || flags+=(--prerelease)
  gh release create "$TAG" --repo "$GITHUB_REPOSITORY" "${flags[@]}" "${carried[@]}" ||
    fail "GitHub refused the draft release for $TAG; the lines above say why. If a draft named $TAG now exists under Releases without its $number files, run the workflow again: a second run of the same commit fills it. Nothing is published."
  did="A draft was made with its notes from $body."
fi

# Read the draft back: the files are on it, whole.
ask "the draft just written" --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100"
draft=$(jq -c --arg tag "$TAG" '.[] | select(.tag_name == $tag and .draft == true)' <<<"$answer" | head -n 1)
[ -n "$draft" ] || fail "GitHub took the files and then listed no draft named $TAG. Look under Releases: if a draft is there, check that it holds ${carried[*]}; if none is, run the workflow again."
for file in "${carried[@]}"; do
  size=$(wc -c <"$file" | tr -d ' ')
  held=$(jq -r --arg name "$file" '.assets[] | select(.name == $name and .state == "uploaded") | .size' <<<"$draft")
  [ "$held" = "$size" ] ||
    fail "The draft for $TAG does not hold $file whole (GitHub reports '${held:-no such file}', the built file is $size bytes). Run the workflow again: the draft is still a draft, and a second run replaces its files."
done
url=$(jq -r '.html_url' <<<"$draft")
message="Draft release $TAG is ready: $url. It holds $holds, built from $SHA. $did Nothing is published: read the draft, then publish it. Publishing creates the tag at that commit and starts Release, which tags and copies the container images."

# What the draft still owes before a publication that cannot be taken back. First, the lines only a
# person can fill, read from the draft itself, so a refilled draft's notes count as they now stand.
jq -r '.body // ""' <<<"$draft" >"$scratch/drafted.md"
owed=$(marked "$scratch/drafted.md")
owes="Its notes carry no line marked to be filled in at the tag."
[ -z "$owed" ] ||
  owes="Its notes still carry $(counted "$owed") marked to be filled in at the tag, which only a person can fill: edit the draft and fill in each before publishing."
# Then the images. Release tags the ones Publish images pushed for this commit, which it builds only
# for a commit that changes what an image is made from. Asked here, never started: starting it would
# need actions: write in a job that holds contents: write.
if try_ask "repos/$GITHUB_REPOSITORY/actions/workflows/publish-images.yml/runs?head_sha=$SHA&status=success&per_page=1"; then
  run=$(jq -r '.workflow_runs[0].html_url // empty' <<<"$answer")
  if [ -n "$run" ]; then
    images="Publish images succeeded for $SHA ($run), so Release has this commit's images to tag."
  else
    images="No Publish images run for $SHA has succeeded, so this commit has no images yet, and Release would stop at publication (ECR has no looninspect:…). Before publishing, and while this commit is still main's head, run gh workflow run \"Publish images\" --ref main (it builds main's head) and wait for it to succeed."
  fi
else
  images="Asking GitHub for a successful Publish images run of $SHA failed. That is not the same as there being none: the question went unanswered (see the line above), and the draft is ready all the same. Check that this job may read Actions (actions: read on the draft job), and before publishing look under Actions › Publish images for a successful run of $SHA; if there is none, run gh workflow run \"Publish images\" --ref main."
fi

report="$message$nl$feed_line$nl$owes"
[ -z "$owed" ] || report="$report$nl$owed"
annotate notice "$report$nl$images"
[ -z "${GITHUB_STEP_SUMMARY:-}" ] || {
  printf '%s\n\n%s\n\n%s\n\n' "$message" "$feed_line" "$owes"
  [ -z "$owed" ] || printf '%s\n\n' "$owed"
  printf '%s\n' "$images"
} >>"$GITHUB_STEP_SUMMARY"
