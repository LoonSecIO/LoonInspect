#!/usr/bin/env bash
# Puts macos/build/LoonInspect.app on a disk image, LoonInspect-<version>-arm64.dmg beside it, with
# an Applications link, and signs the image with the same identity as the app. Run by
# build-app.sh after the bundle is signed, and again by notarize.sh once the app is stapled, so the
# image always carries the app as it is now.
set -euo pipefail

macos=$(cd "$(dirname "$0")/.." && pwd)
build="$macos/build"
app="$build/LoonInspect.app"
die() { echo "package-dmg: $*" >&2; exit 1; }

[ -d "$app" ] || die "no $app; run macos/scripts/build-app.sh first"
[ -x "$app/Contents/Resources/LoonInspect-Uninstall" ] || die "the standalone uninstall helper is missing; rebuild the app before packaging"
version=$(plutil -extract CFBundleShortVersionString raw -o - "$app/Contents/Info.plist")
identity=$("$macos/scripts/sign-identity.sh")
dmg="$build/LoonInspect-$version-arm64.dmg"
stage="$build/dmg-stage"

rm -rf "$stage" "$dmg"
mkdir -p "$stage"
# ditto, not cp: it keeps the bundle's extended attributes, and with them the signature's seal.
ditto "$app" "$stage/LoonInspect.app"
ditto "$app/Contents/Resources/LoonInspect-Uninstall" "$stage/LoonInspect-Uninstall"
cp "$app/Contents/Resources/Uninstall-README.txt" "$stage/Uninstall-README.txt"
ln -s /Applications "$stage/Applications"
hdiutil create -quiet -volname "LoonInspect $version" -srcfolder "$stage" -fs HFS+ -format UDZO -imagekey zlib-level=9 -ov "$dmg"
rm -rf "$stage"
if [ "$identity" != - ]; then
  sign=(codesign --force --sign "$identity" --timestamp)
  [ -z "${SIGN_KEYCHAIN:-}" ] || sign+=(--keychain "$SIGN_KEYCHAIN")
  "${sign[@]}" "$dmg"
  codesign --verify --strict "$dmg"
else
  echo "package-dmg: the app is signed ad-hoc, so the image is not signed; it checks the build and is not an app to run or to give out" >&2
fi
du -sh "$dmg"
