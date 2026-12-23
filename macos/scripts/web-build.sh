#!/usr/bin/env bash
# The web app the Mac app carries: made here, and checked here before build-app.sh takes it.
#
#   web-build.sh make <frontend folder> <out> <commit>   # npm ci and the Vite build, into <out>/dist
#   web-build.sh check <out> <commit>                    # is it that commit's, whole, and web files only?
#
# build-app.sh makes one for itself. The release workflow makes it once, in a job of its own, and names the
# finished folder to build-app.sh in WEB_BUILD. <out>/built.txt says which commit and which node made it: the
# commit must be the one the app is built from, and build-manifest.json records the node.
set -euo pipefail

die() { echo "web-build: $*" >&2; exit 1; }
usage="usage: web-build.sh make <frontend folder> <out> <commit> | check <out> <commit>"

make() {
  local source=$1 out=$2 commit=$3 log
  [ -f "$source/package-lock.json" ] || die "$source has no package-lock.json; name the frontend folder."
  [[ $commit =~ ^[0-9a-f]{40}$ ]] || die "'$commit' is not a full commit id."
  for tool in node npm; do command -v "$tool" >/dev/null || die "$tool is not on PATH"; done
  [ "$(node -p 'process.versions.node.split(".")[0]')" = 22 ] ||
    echo "web-build: note: node $(node --version) here; the image and CI build the frontend with node 22" >&2
  rm -rf "$out"
  mkdir -p "$out"
  log="$out.log"
  (cd "$source" && rm -rf dist && npm ci --no-audit --no-fund --loglevel=error && npm run build) >"$log" 2>&1 ||
    { tail -n 40 "$log" >&2; die "the frontend build failed; its last lines are above and all of them in $log"; }
  cp -R "$source/dist" "$out/dist"
  printf 'commit %s\nnode %s\n' "$commit" "$(node --version)" >"$out/built.txt"
  check "$out" "$commit"
}

check() {
  local out=$1 commit=$2 made odd
  [ -f "$out/built.txt" ] && [ -s "$out/dist/index.html" ] ||
    die "$out holds no finished web app: it needs built.txt and dist/index.html. Make it with web-build.sh make."
  made=$(sed -n 's/^commit //p' "$out/built.txt")
  [ "$made" = "$commit" ] ||
    die "the web app in $out was made from '$made', and this app is built from $commit. Make it again from this commit."
  [[ $(sed -n 's/^node //p' "$out/built.txt") =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] ||
    die "$out/built.txt does not say which node made it. Make it again with web-build.sh make."
  # The app serves these files and never runs them, and build-app.sh signs every executable the bundle holds.
  odd=$(find "$out/dist" ! -type f ! -type d -print -quit)
  [ -z "$odd" ] || die "the web app holds something that is neither a file nor a folder: ${odd#"$out/"}"
  while IFS= read -r -d '' file; do
    case $(file -b "$file") in
      *Mach-O*) die "the web app holds an executable: ${file#"$out/"}. A web build makes none; find what put it there." ;;
    esac
  done < <(find "$out/dist" -type f -print0)
}

case "${1:-} $#" in
  "make 4") make "$2" "$3" "$4" ;;
  "check 3") check "$2" "$3" ;;
  *) die "$usage" ;;
esac
