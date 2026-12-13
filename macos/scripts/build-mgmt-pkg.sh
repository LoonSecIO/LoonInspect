#!/usr/bin/env bash
# Build beside the existing DMG, never change the signed app. Test packages are opt-in.
set -euo pipefail
mac=$(cd "$(dirname "$0")/.." && pwd)
build="$mac/build"
app="$build/LoonInspect.app"
die() { echo "build-mgmt-pkg: $*" >&2; exit 1; }
case "${1:-}" in
  --test) test_pkg=1 ;;
  --release) test_pkg=0 ;;
  *) die "Specify --test for an unsigned installer or --release for a signed, notarized installer." ;;
esac
[ "$#" = 1 ] || die "Supply one build mode."
identity=$("$mac/scripts/sign-identity.sh")
[ "$identity" != - ] || die "Build the app with Developer ID Application before packaging."
team=$(codesign -dv --verbose=4 "$app" 2>&1 | sed -n 's/^TeamIdentifier=//p')
[[ "$team" =~ ^[A-Z0-9]{10}$ ]] || die "No signing team on the application. Rebuild with Developer ID Application."
codesign --verify --strict --deep -R '=anchor apple generic and identifier "io.loonsec.looninspect" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists' "$app"
version=$(plutil -extract CFBundleVersion raw -o - "$app/Contents/Info.plist")
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "Unexpected build number. Rebuild with build-app.sh."
output="$build/LoonInspect-$version-arm64"
sign=(--force --sign "$identity" --timestamp --options runtime)
installer=()
if [ "$test_pkg" = 1 ]; then
  output="$output-TEST-UNSIGNED"
else
  [ "$team" = "${EXPECTED_TEAM_ID:-}" ] || die "Confirm the release team and EXPECTED_TEAM_ID."
  [[ "${INSTALLER_IDENTITY:-}" == "Developer ID Installer: "*"($team)" ]] || die "Select the matching organization Developer ID Installer identity."
  [ -n "${NOTARY_PROFILE:-}" ] || die "Set NOTARY_PROFILE before making the release package."
  manifest="$app/Contents/Resources/build-manifest.json"
  [ "$(plutil -extract tree raw -o - "$manifest")" = clean ] &&
    [ "$(plutil -extract commit raw -o - "$manifest")" = "$(git -C "$mac" rev-parse HEAD)" ] &&
    [ -z "$(git -C "$mac" status --porcelain)" ] || die "Rebuild the app from this clean commit before packaging."
  xcrun stapler validate "$app"
  installer=(--sign "$INSTALLER_IDENTITY" --timestamp)
fi
if [ -n "${SIGN_KEYCHAIN:-}" ]; then
  sign+=(--keychain "$SIGN_KEYCHAIN")
  if [ "$test_pkg" = 0 ]; then installer+=(--keychain "$SIGN_KEYCHAIN"); fi
fi
work=$(mktemp -d "$build/mgmt.XXXXXX")
trap 'rm -rf "$work"' EXIT
root="$work/root"
bin="$root/Library/LoonInspect/bin"
scripts="$work/scripts"
mkdir -p "$bin" "$root/Applications" "$scripts"
ditto "$app" "$root/Applications/LoonInspect.app"
printf 'let signingTeam = "%s"\nlet packageBuild = "%s"\n' "$team" "$version" > "$work/Build.swift"
compile() {
  local file=$1 id=$2
  shift 2
  swiftc -O -target arm64-apple-macosx26.0 "$@" -o "$file"
  codesign "${sign[@]}" --identifier "io.loonsec.looninspect.$id" "$file"
  codesign --verify --strict -R "=anchor apple generic and certificate leaf[subject.OU] = \"$team\" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists" "$file"
}
compile "$bin/looninspectctl" ctl "$mac/shell/Sources/LoonInspect/InventorySocket.swift" "$mac/shell/cli/main.swift"
compile "$bin/looninspect-mgmt" mgmt "$mac/mgmt/main.swift" "$mac/mgmt/Platform.swift" "$work/Build.swift"
compile "$scripts/check" pkgcheck -D PACKAGE_SCRIPT "$mac/mgmt/main.swift" "$mac/mgmt/Platform.swift" "$work/Build.swift"
chmod 755 "$root/Library" "$root/Library/LoonInspect" "$bin" "$bin/"*
for script in preinstall postinstall; do
  action=begin
  [ "$script" = preinstall ] || action=finish
  cat > "$scripts/$script" <<EOF
#!/bin/sh
set -eu
[ "\$3" = / ] || { echo "Select the running Mac's startup disk for LoonInspect." >&2; exit 1; }
exec "\$(/usr/bin/dirname "\$0")/check" $action
EOF
  chmod 755 "$scripts/$script"
done
# Only the top-level app is a replaceable bundle. Never relocate to a user's copy.
cat > "$work/component.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><array><dict>
<key>RootRelativeBundlePath</key><string>Applications/LoonInspect.app</string>
<key>BundleIsRelocatable</key><false/>
<key>BundleIsVersionChecked</key><true/>
<key>BundleHasStrictIdentifier</key><true/>
<key>BundleOverwriteAction</key><string>upgrade</string>
</dict></array></plist>
EOF
pkgbuild --root "$root" --install-location / --ownership recommended --component-plist "$work/component.plist" \
  --identifier io.loonsec.looninspect.managed --version "$version" --scripts "$scripts" \
  ${installer[@]+"${installer[@]}"} "$work/managed.pkg"
if [ "$test_pkg" = 0 ]; then
  pkgutil --check-signature "$work/managed.pkg"
  auth=(--keychain-profile "$NOTARY_PROFILE")
  [ -z "${NOTARY_KEYCHAIN:-}" ] || auth+=(--keychain "$NOTARY_KEYCHAIN")
  xcrun notarytool submit "$work/managed.pkg" "${auth[@]}" --wait --timeout 1h
  xcrun stapler staple "$work/managed.pkg"
  xcrun stapler validate "$work/managed.pkg"
  spctl --assess --type install --verbose=2 "$work/managed.pkg"
fi
python3 "$mac/tests/verify_mgmt_pkg.py" "$work/managed.pkg" "$team" "$version"
mv "$work/managed.pkg" "$output.pkg"
(cd "$build" && shasum -a 256 "${output##*/}.pkg" > "${output##*/}.pkg.sha256")
echo "Created $output.pkg and checksum"
