#!/usr/bin/env bash
# Builds macos/build/LoonInspect.app and its disk image: the backend, the built frontend, a
# relocatable CPython 3.12 and PostgreSQL 17 under a small Swift shell, with Sparkle 2 in
# Contents/Frameworks (#1074), every Mach-O file signed with the hardened runtime. The update feed's
# address and key are stamped from macos/update-feed.conf (stamp-update-feed.sh, #1087); while its
# key is empty the app's updater is off. With a "Developer ID Application" identity in the keychain the build
# is the one a release ships, once macos/scripts/notarize.sh has had Apple notarize it; without
# one it is signed ad-hoc, which checks the build and its signatures and does not run: under the
# hardened runtime a process loads only its own team's libraries, and an ad-hoc signature has no
# team (docs/macos-app.md, Version, signature, release).
#
# Contents/Resources/backend is laid out the way the image lays out /app: app/ with the SPA in
# app/static and build_info.json, migrations/, alembic.ini, docs/baseline-rules.yml. The backend's
# locked runtime dependencies are exported from uv.lock by pinned native uv and installed on this
# host, by the bundled Python, as macOS arm64 wheels checked against the lockfile's hashes.
# Postgres goes to Contents/Resources/postgres. Needs Xcode's swift, uv 0.9.30, node and npm (the
# image and CI use node 22) unless WEB_BUILD is set, and the network for the pinned downloads (the runtimes, and the
# Sparkle release macos/shell/Package.resolved pins, which SwiftPM fetches and checks) and
# the signature timestamps.
#
#   macos/scripts/build-app.sh                       # then: open --env UPDATE_CHECK=false macos/build/LoonInspect.app
#   SIGN_IDENTITY=- macos/scripts/build-app.sh       # ad-hoc on purpose, with a Developer ID in the keychain
#   BUILD_NUMBER=72.1 macos/scripts/build-app.sh     # the workflow's <run number>.<attempt>, for CFBundleVersion
#                                                    # (macos/scripts/build-number.sh); unset, 0 and the UTC minute
#   WEB_BUILD=/path/web macos/scripts/build-app.sh   # a web app web-build.sh already made from this commit, as the
#                                                    # release workflow hands one on; unset, this makes its own
#   SIGN_IDENTITY=- UPDATE_FEED_CONFIG=/path/walk.conf macos/scripts/build-app.sh
#                                                    # another feed and a throwaway key, for a walk: ad-hoc only
set -euo pipefail

started=$(date +%s)
macos=$(cd "$(dirname "$0")/.." && pwd)
repo=$(cd "$macos/.." && pwd)
build="$macos/build"
app="$build/LoonInspect.app"
res="$app/Contents/Resources"
src="$build/src"
# Match the lockfile exporter used by the container build without needing a Docker daemon
# on hosted macOS runners. The workflow installs this exact version with setup-uv.
UV_VERSION=0.9.30

step() { printf '\n== %s  [%ss]\n' "$*" "$(($(date +%s) - started))"; }
die() { echo "build-app: $*" >&2; exit 1; }
is_mach_o() { file -b "$1" | grep Mach-O >/dev/null; }
# The macOS a Mach-O file says it needs: its arm64 slice's LC_BUILD_VERSION minos, or the version of an older
# file's LC_VERSION_MIN_MACOSX. Empty for a file that says neither, or has no arm64 slice. awk reads to the end:
# an early exit would end vtool with SIGPIPE, which pipefail and set -e turn into a build that stops with no words.
needs_macos() {
  { vtool -arch arm64 -show-build "$1" 2>/dev/null || true; } |
    awk '!found && $1 == "minos" { print $2; found = 1 } $2 == "LC_VERSION_MIN_MACOSX" { old = 1 }
         !found && old && $1 == "version" { print $2; found = 1 }'
}
# Whether version $1 is above version $2, number by number: 26.10 is above 26.9, and 26 is 26.0.
version_above() {
  awk -v a="$1" -v b="$2" 'BEGIN { na = split(a, x, "."); nb = split(b, y, "."); n = na > nb ? na : nb
    for (i = 1; i <= n; i++) { if (x[i] + 0 > y[i] + 0) exit 0; if (x[i] + 0 < y[i] + 0) exit 1 }
    exit 1 }'
}
# Universal Mach-O files keep only their arm64 slice. lipo copies that slice, its own signature
# included; the x86_64 slice of a universal2 wheel is often not signed at all.
thin_to_arm64() {
  find "$@" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) | while read -r f; do
    if lipo -archs "$f" 2>/dev/null | grep x86_64 >/dev/null; then lipo "$f" -thin arm64 -output "$f.arm64" && mv "$f.arm64" "$f"; fi
  done
}

[ "$(uname -m)" = arm64 ] || die "this builds for Apple silicon only, and uname -m says $(uname -m)"
for tool in swift swiftc uv codesign lipo shasum git plutil hdiutil ditto otool vtool; do
  command -v "$tool" >/dev/null || die "$tool is not on PATH"
done
[ "$(uv --version | awk '{print $2}')" = "$UV_VERSION" ] ||
  die "uv $UV_VERSION is required to export the locked dependencies; install that version and retry (macos/README.md)."

# The signature. Every Mach-O file in the bundle is signed with the same identity and the
# hardened runtime, inside out, so library validation holds and notarization has nothing to
# refuse; the bundle is sealed last. Ad-hoc keeps the same flags, so a development build fails
# where a release build would.
identity=$("$macos/scripts/sign-identity.sh")
if [ "$identity" = - ]; then
  sign=(codesign --force --sign - --timestamp=none --options runtime)
  signed_as="ad-hoc: a check of the build and its signatures, which does not run and is not for distribution"
else
  sign=(codesign --force --sign "$identity" --timestamp --options runtime)
  signed_as="$identity"
fi
[ -z "${SIGN_KEYCHAIN:-}" ] || sign+=(--keychain "$SIGN_KEYCHAIN")
version=$(plutil -extract CFBundleShortVersionString raw -o - "$macos/shell/Info.plist")
# The oldest macOS the app runs on (#1113: 26 and 27 are supported). Launch Services opens the app from this
# version on, so the shell, the helper and every file in the bundle must run on it (checked after the helper).
minimum=$(plutil -extract LSMinimumSystemVersion raw -o - "$macos/shell/Info.plist" 2>/dev/null) || minimum=
[[ "$minimum" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]] ||
  die "macos/shell/Info.plist has no LSMinimumSystemVersion this script can read ('$minimum'), and the app, its helper and the update feed take the oldest macOS the app runs on from it. Restore the key, a version such as 26.0, with the platform in macos/shell/Package.swift (#1113)."
# The one build number every reader gets: CFBundleVersion, build_info.json and build-manifest.json.
build_number=$("$macos/scripts/build-number.sh" "$version" "${BUILD_NUMBER:-}")
commit=$(git -C "$repo" rev-parse HEAD)
tree=clean
[ -z "$(git -C "$repo" status --porcelain --untracked-files=normal)" ] || tree=modified
[ "${REQUIRE_DEVELOPER_ID:-0}" != 1 ] || [ "$identity" != - ] ||
  die "a release requires a Developer ID Application identity; import the signing certificate and retry (macos/README.md)."
[ "${REQUIRE_CLEAN_TREE:-0}" != 1 ] || [ "$tree" = clean ] ||
  die "a release requires a clean checkout, including untracked files; commit or remove build inputs and retry."
echo "build-app: LoonInspect $version ($build_number) from ${commit:0:7} ($tree tree), signing as $signed_as"
# The Info.plist the bundle gets, with the update feed's settings stamped now, so a refused feed or key
# stops the build before it starts rather than after it.
mkdir -p "$build"
info_plist="$build/Info.plist"
cp "$macos/shell/Info.plist" "$info_plist"
plutil -replace CFBundleVersion -string "$build_number" "$info_plist"
"$macos/scripts/stamp-update-feed.sh" "$info_plist" "$identity"

step "runtimes: pinned by version and sha256"
"$macos/scripts/fetch-runtime.sh"
# shellcheck source=/dev/null
. "$build/downloads/runtime.env"

step "source: what the image copies, from this working tree"
rm -rf "$app" "$src" "$build/requirements.txt"
mkdir -p "$src/backend/docs" "$res" "$app/Contents/MacOS"
shell_source="$macos/shell"
launcher_source="$macos/launcher"
uninstall_source="$macos/uninstall"
if [ "${REQUIRE_CLEAN_TREE:-0}" = 1 ]; then
  # Release inputs come from Git, so ignored local files cannot enter the signed bundle. Through a file, not a
  # pipe: tar stops reading at the archive's end marker, git archive is still writing the padding after it, and
  # now and then it is killed by SIGPIPE, which pipefail turns into a failed build (exit 141) with no words.
  git -C "$repo" archive -o "$build/source.tar" HEAD backend frontend docs/baseline-rules.yml macos
  tar -xf "$build/source.tar" -C "$src"
  rm -f "$build/source.tar"
  cp "$src/docs/baseline-rules.yml" "$src/backend/docs/"
  shell_source="$src/macos/shell"
  launcher_source="$src/macos/launcher"
  uninstall_source="$src/macos/uninstall"
else
# An allowlist rather than the tree, so a local backend/.env never rides along (INSPECT-0175).
(cd "$repo/backend" && tar -cf - --exclude __pycache__ --exclude '*.pyc' app migrations alembic.ini pyproject.toml uv.lock) |
  tar -xf - -C "$src/backend"
rm -rf "$src/backend/app/static" "$src/backend/app/build_info.json"
cp "$repo/docs/baseline-rules.yml" "$src/backend/docs/"
# .env files excluded as .dockerignore excludes them: Vite would read one into the build.
(cd "$repo" && tar -cf - --exclude node_modules --exclude dist --exclude '*.tsbuildinfo' --exclude .env --exclude '.env.*' frontend) |
  tar -xf - -C "$src"
fi
rm -rf "$src/backend/app/static" "$src/backend/app/build_info.json"

web=${WEB_BUILD:-}
if [ -n "$web" ]; then
  step "frontend: the web app already made in $web"
else
  web="$build/web"
  step "frontend: npm ci && npm run build"
  "$macos/scripts/web-build.sh" make "$src/frontend" "$web" "$commit"
fi
"$macos/scripts/web-build.sh" check "$web" "$commit"
web_node=$(sed -n 's/^node //p' "$web/built.txt")
echo "build-app: the web app was built with node $web_node"

step "python: CPython $PYTHON_VERSION ($PYTHON_RELEASE), then the locked runtime dependencies"
tar -xzf "$build/downloads/$PYTHON_ASSET" -C "$res"
py="$res/python/bin/python3"
(cd "$src/backend" && uv export --offline --frozen --no-dev --no-emit-project --format requirements-txt) >"$build/requirements.txt"
# --isolated: no pip.conf or PIP_* variable of this machine's (an index URL, say) applies.
"$py" -m pip install --isolated --quiet --cache-dir "$build/cache/pip" \
  --disable-pip-version-check --no-warn-script-location --no-compile \
  --require-hashes --no-deps --only-binary=:all: -r "$build/requirements.txt"
"$py" -m pip uninstall --isolated --quiet --disable-pip-version-check --yes pip
# What the backend never runs: Tk and IDLE, headers, the embedding library (bin/python3.12 is
# static), pip's bundled wheel, and console scripts whose shebangs name this build directory.
(cd "$res/python" && rm -rf include share lib/pkgconfig lib/libpython3.12.dylib lib/itcl* lib/tcl* lib/tk* lib/thread* lib/libtcl* \
  lib/python3.12/idlelib lib/python3.12/tkinter lib/python3.12/turtledemo lib/python3.12/ensurepip lib/python3.12/lib2to3 \
  lib/python3.12/lib-dynload/_tkinter*)
find "$res/python/bin" -mindepth 1 ! -name python ! -name python3 ! -name python3.12 -delete
thin_to_arm64 "$res/python"

step "backend: laid out as the image's /app"
mkdir -p "$res/backend" "$res/launcher"
cp -R "$src/backend/app" "$src/backend/migrations" "$src/backend/alembic.ini" "$src/backend/docs" "$res/backend/"
cp -R "$web/dist" "$res/backend/app/static"
# Keep the backend stamp for update checks, and identify the bundle with the same values as About LoonInspect.
"$py" -I - "$res/backend/app/build_info.json" "$(date -u +%Y.%m.%d)+${commit:0:7}" "$version" "$build_number" <<'PY'
import json
import sys
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({"version": sys.argv[2], "app_version": sys.argv[3], "app_build": sys.argv[4]}) + "\n")
PY
cp "$launcher_source/loon_backend.py" "$res/launcher/"
cp "$launcher_source/loon_mcp.py" "$res/launcher/"

step "bytecode: compiled now, unchecked-hash, so nothing writes into the signed bundle at run time"
"$py" -m compileall -q -j 0 --invalidation-mode unchecked-hash "$res/python/lib/python3.12" "$res/backend" "$res/launcher" >/dev/null

step "postgres: zonky $POSTGRES_VERSION, arm64 slices only, duplicate libraries linked"
mkdir -p "$res/postgres" "$build/postgres-jar"
unzip -q -o "$build/downloads/$POSTGRES_ASSET" postgres-darwin-arm_64.txz -d "$build/postgres-jar"
tar -xJf "$build/postgres-jar/postgres-darwin-arm_64.txz" -C "$res/postgres"
rm -rf "$build/postgres-jar"
thin_to_arm64 "$res/postgres/bin" "$res/postgres/lib"
# The jar carries each library under every name it answers to, as separate copies.
(cd "$res/postgres/lib" && shasum -a 256 -- *.dylib | sort |
  awk '{ if ($1 == hash) print keep, $2; else { hash = $1; keep = $2 } }' |
  while read -r keep copy; do ln -sf "$keep" "$copy"; done)

step "icon: LoonInspect.icns from the brand mark"
swiftc -O -o "$build/make-icon" "$macos/scripts/make-icon.swift"
"$build/make-icon" "$src/frontend/public/brand/loon-mark-reversed.svg" "$res/LoonInspect.icns" "$build"

step "shell: swift build -c release"
# Sparkle comes at the commit macos/shell/Package.resolved pins, or the build stops: with this flag
# SwiftPM fails on a missing or out-of-date resolved file instead of quietly resolving again.
swift_build=(swift build -c release --package-path "$shell_source" --scratch-path "$build/swift" --only-use-versions-from-resolved-file)
"${swift_build[@]}" 2>&1 | tee "$build/swift.log"
# In the Swift 6 language mode this is only a warning, and WebKit or AppKit then never calls the method. The SDK
# decides whether a method matches, so it is the build that ships that has to be asked (#1165).
! grep "nearly matches" "$build/swift.log" >/dev/null ||
  die "a method in macos/shell nearly matches its protocol's, so nothing would call it in this build (the warning is above). Give it the declaration this SDK has: $(xcrun --show-sdk-path)."
bin=$("${swift_build[@]}" --show-bin-path)
[ -x "$bin/LoonInspect" ] || die "swift build produced no $bin/LoonInspect"
cp "$bin/LoonInspect" "$app/Contents/MacOS/LoonInspect"
cp "$info_plist" "$app/Contents/Info.plist"
printf 'APPL????' >"$app/Contents/PkgInfo"

# SwiftPM leaves the framework beside the executable, as it unpacked it; the bundle wants it in
# Contents/Frameworks, where the shell's run path looks. ditto, because a framework is symlinks
# (Versions/Current, and the top-level names that point through it) and a copy that followed them
# would not seal.
step "sparkle: the framework SwiftPM fetched, into Contents/Frameworks"
framework="$app/Contents/Frameworks/Sparkle.framework"
sparkle_built="$bin/Sparkle.framework"
# A SwiftPM that does not leave it there still holds the same files in the artifact it unpacked.
[ -d "$sparkle_built" ] ||
  sparkle_built=$(find "$build/swift/artifacts" -type d -path '*/Sparkle.xcframework/macos-*/Sparkle.framework' -print -quit 2>/dev/null || true)
[ -d "${sparkle_built:-}" ] ||
  die "swift build left no Sparkle.framework beside the shell in $bin or under $build/swift/artifacts, and the app does not open without it. Check that macos/shell/Package.swift still names the Sparkle package and product; if it does, remove $build/swift and build again."
otool -l "$app/Contents/MacOS/LoonInspect" | grep -A2 LC_RPATH | grep '@executable_path/\.\./Frameworks' >/dev/null ||
  die "the shell has no run path to Contents/Frameworks, so the app would not open: it could not find Sparkle.framework. Restore the linkerSettings line in macos/shell/Package.swift that adds @executable_path/../Frameworks."
mkdir -p "$app/Contents/Frameworks"
ditto "$sparkle_built" "$framework"
# The two XPC services are for sandboxed apps. This app is not sandboxed and Sparkle then does
# their work in process, so they are left out: what is not shipped is not signed or notarized.
rm -rf "$framework/XPCServices" "$framework/Versions/B/XPCServices"
# Sparkle's code, in the order it is signed and checked below: the installer, the progress app,
# and the library itself. A Sparkle release that moves one of them fails here, by name.
sparkle_code=("$framework/Versions/B/Autoupdate" "$framework/Versions/B/Updater.app/Contents/MacOS/Updater" "$framework/Versions/B/Sparkle")
for f in "${sparkle_code[@]}"; do
  [ -f "$f" ] && is_mach_o "$f" ||
    die "Sparkle.framework has no executable at ${f#"$app/"}. This script signs Sparkle's Autoupdate, Updater.app and library by those paths; a Sparkle release that moved them needs the paths here changed with the pin in macos/shell/Package.swift."
done
# And nothing else in it may be code: an executable this script does not know would ship under
# the Sparkle project's signature, not this build's, and pass every check below.
while IFS= read -r -d '' f; do
  is_mach_o "$f" || continue
  known=0
  for k in "${sparkle_code[@]}"; do [ "$f" != "$k" ] || known=1; done
  [ "$known" = 1 ] ||
    die "Sparkle.framework carries an executable this script does not sign: ${f#"$app/"}. A Sparkle release added it; sign it in macos/scripts/build-app.sh before the framework that holds it, in the pull request that moves the pin."
done < <(find "$framework" -type f -print0)
# What was embedded is what the committed pin names: the manifest below records both.
sparkle_version=$(plutil -extract CFBundleShortVersionString raw -o - "$framework/Versions/B/Resources/Info.plist")
sparkle_pin=$("$py" -I -c 'import json, sys
print(*[p["state"]["version"] + " " + p["state"]["revision"] for p in json.load(open(sys.argv[1]))["pins"] if p["identity"] == "sparkle"])' "$shell_source/Package.resolved")
[ "$sparkle_version" = "${sparkle_pin% *}" ] ||
  die "the Sparkle.framework this build found is $sparkle_version, and macos/shell/Package.resolved pins ${sparkle_pin% *}: SwiftPM's scratch directory holds another build's framework. Remove $build/swift and build again."
sparkle_revision=${sparkle_pin#* }
echo "build-app: Sparkle $sparkle_version (${sparkle_revision:0:7}) embedded without its XPC services"
release=$(sed -n 's/^RELEASE = "\(.*\)"$/\1/p' "$repo/backend/app/core/version.py")
cat >"$res/build-manifest.json" <<JSON
{
  "app": "$version",
  "build": "$build_number",
  "built": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "commit": "$commit",
  "tree": "$tree",
  "backend_release": "$release",
  "python": "$PYTHON_VERSION+$PYTHON_RELEASE ($PYTHON_SHA256)",
  "postgres": "zonky $POSTGRES_VERSION ($POSTGRES_SHA256)",
  "sparkle": "$sparkle_version ($sparkle_revision)",
  "requirements": "$(shasum -a 256 "$build/requirements.txt" | cut -d' ' -f1)",
  "node": "$web_node",
  "signed_as": "$signed_as"
}
JSON

step "standalone clean-uninstall helper, for macOS $minimum"
swiftc -O -target "arm64-apple-macosx$minimum" "$uninstall_source/Uninstall.swift" "$uninstall_source/main.swift" -o "$res/LoonInspect-Uninstall"
cp "$uninstall_source/README.txt" "$res/Uninstall-README.txt"

step "minimum macOS: every file runs on macOS $minimum, the LSMinimumSystemVersion in Info.plist (#1113)"
# The shell and the helper are built for exactly that macOS: Package.swift's platform, and the helper's target above.
for f in "$app/Contents/MacOS/LoonInspect" "$res/LoonInspect-Uninstall"; do
  built_for=$(needs_macos "$f")
  [ "$built_for" = "$minimum" ] ||
    die "${f#"$app/"} is built for macOS ${built_for:-(none stated)}, and Info.plist's LSMinimumSystemVersion is $minimum. Launch Services opens the app on any macOS from $minimum on, so the two must agree: change the platform in macos/shell/Package.swift and LSMinimumSystemVersion in macos/shell/Info.plist together (#1113)."
done
# And nothing else needs a newer one: a wheel or a runtime built for a newer macOS installs on the Mac that builds,
# and would fail to load on the oldest macOS the app says it runs on, after Launch Services had let the app open.
too_new=0
while IFS= read -r -d '' f; do
  is_mach_o "$f" || continue
  built_for=$(needs_macos "$f")
  if [ -n "$built_for" ] && version_above "$built_for" "$minimum"; then
    echo "build-app: needs macOS $built_for, newer than $minimum: ${f#"$app/"}" >&2
    too_new=$((too_new + 1))
  fi
done < <(find "$app/Contents" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) ! -name '*.py' -print0)
[ "$too_new" = 0 ] ||
  die "$too_new file(s) in the bundle need a newer macOS than $minimum, the oldest the app runs on (LSMinimumSystemVersion); the lines above name them. Each would fail to load on macOS $minimum. Pin a build of each made for macOS $minimum or older, or raise the minimum in Info.plist and Package.swift together (docs/troubleshooting.md, section 25)."
# The SDK the shell is linked as decides which of AppKit's linked-on-or-after behaviors it gets, its window's design
# among them. SwiftPM's Swift Build engine (Xcode 27) records the platform here; its native one, the SDK it built with.
linked=$({ vtool -arch arm64 -show-build "$app/Contents/MacOS/LoonInspect" 2>/dev/null || true; } | awk '!found && $1 == "sdk" { print $2; found = 1 }')
echo "build-app: the shell and the helper are built for macOS $minimum (the shell is linked as macOS SDK ${linked:-unstated}), and no file in the bundle needs a newer one"

step "sign: every Mach-O file, then the bundle, then the check"
xattr -cr "$app" 2>/dev/null || true
# Regular files only: the duplicate Postgres libraries are symlinks to a copy signed once.
# (grep without -q throughout: under pipefail, -q's early exit would fail the pipeline on codesign's SIGPIPE.)
count=0
while IFS= read -r -d '' f; do
  is_mach_o "$f" || continue
  # Preserve Apple's diagnostic: keychain access and timestamp failures need different fixes.
  if ! signing_output=$("${sign[@]}" "$f" 2>&1); then
    printf '%s\n' "$signing_output" >&2
    die "could not sign $f; read codesign's error above and check the signing keychain and timestamp service (docs/troubleshooting.md, section 25)"
  fi
  count=$((count + 1))
done < <(find "$res" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) ! -name '*.py' -print0)
echo "build-app: signed $count Mach-O files under Contents/Resources"
# Sparkle's code arrives signed ad-hoc by the Sparkle project. Under the hardened runtime the shell
# loads only its own team's libraries, so it is signed again as this build, inside out as Sparkle's
# documentation orders it: the installer, the progress app, then the framework that holds them.
# No entitlement is carried over or added: as delivered Autoupdate holds one naming the Sparkle
# project's own identifier, which is not this app's to claim, and nothing in this bundle needs one.
for nested in "$framework/Versions/B/Autoupdate" "$framework/Versions/B/Updater.app" "$framework"; do
  if ! signing_output=$("${sign[@]}" "$nested" 2>&1); then
    printf '%s\n' "$signing_output" >&2
    die "could not sign Sparkle's ${nested#"$app/Contents/Frameworks/"}; read codesign's error above and check the signing keychain and timestamp service (docs/troubleshooting.md, section 25)"
  fi
done
echo "build-app: signed Sparkle.framework, its Autoupdate and its Updater.app"
"${sign[@]}" "$app"
codesign --verify --strict --deep "$app" ||
  die "the sealed bundle does not verify. codesign's lines above say why, and \"In subcomponent\" names the part of the bundle whose signature does not hold (docs/troubleshooting.md, section 25)"
unsigned=0
while IFS= read -r -d '' f; do
  is_mach_o "$f" || continue
  codesign --verify --strict "$f" 2>/dev/null || { echo "build-app: signature does not verify: $f" >&2; unsigned=$((unsigned + 1)); }
  codesign -d --verbose=1 "$f" 2>&1 | grep 'flags=.*runtime' >/dev/null || { echo "build-app: no hardened runtime: $f" >&2; unsigned=$((unsigned + 1)); }
done < <(find "$res" -type f \( -name '*.so' -o -name '*.dylib' -o -path '*/bin/*' -o -name LoonInspect-Uninstall \) ! -name '*.py' -print0; printf '%s\0' "${sparkle_code[@]}")
[ "$unsigned" = 0 ] || die "$unsigned Mach-O file(s) in the bundle do not verify with the hardened runtime"
echo "build-app: Sparkle's three executables verify with the hardened runtime: ${sparkle_code[*]##*/}"
codesign -dvv "$app" 2>&1 | grep -E '^(Identifier|Authority|TeamIdentifier|Timestamp|Signature)=' | head -6
# What Gatekeeper would say today. A Developer ID build reads "rejected" until notarize.sh has run.
spctl --assess --type execute --verbose=2 "$app" 2>&1 | sed 's/^/build-app: spctl: /' || true

step "disk image"
du -sh "$app" "$res/python" "$res/postgres" "$res/backend" "$app/Contents/Frameworks" "$app/Contents/MacOS"
"$macos/scripts/package-dmg.sh"
echo "build-app: done in $(($(date +%s) - started)) s: $app and $build/LoonInspect-$version-arm64.dmg"
if [ "$identity" = - ]; then
  echo "build-app: signed ad-hoc, so this app does not open: under the hardened runtime macOS refuses a process without a team its own libraries. To run it, put a Developer ID Application identity in the keychain and build again; for a release, then run macos/scripts/notarize.sh (macos/README.md)."
else
  echo "build-app: signed with a Developer ID; Gatekeeper accepts it on other Macs once macos/scripts/notarize.sh has run."
fi
