#!/usr/bin/env bash
# Prints the app's build number, CFBundleVersion, for a version and a build of it.
#
#   macos/scripts/build-number.sh 1.6.0 72.1   # 10600.72.1            the macOS release workflow's run 72, attempt 1
#   macos/scripts/build-number.sh 1.6.0        # 10600.0.202612051831  a build off the workflow, at this UTC minute
#
# The form is <major*10000 + minor*100 + patch>.<run number>.<attempt>. The number, not the
# version a person reads, is what Sparkle orders releases by, and its installer refuses to put a
# lower one over a higher one (#1074). So it has to increase with every published build, and this
# form does by construction: a later version's first integer is higher; within a version a later
# workflow run's second integer is higher; a rerun of one run raises the third. A build made off
# the workflow has 0 where the run number goes, and run numbers start at 1, so it sorts below
# every workflow build of its version and no published build is ever stranded behind it.
# macos/tests/test_build_number.py holds that order; docs/macos-app.md says it in prose.
set -euo pipefail

die() { echo "build-number: $*" >&2; exit 1; }
[ $# -ge 1 ] && [ $# -le 2 ] || die "usage: build-number.sh <app version, 1.6.0> [<run number>.<attempt>, 72.1]"
version=$1
run=${2:-}

[[ $version =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] ||
  die "the app version is '$version', and the build number is formed from three integers (1.6.0). Correct CFBundleShortVersionString in macos/shell/Info.plist and build again."
major=${BASH_REMATCH[1]} minor=${BASH_REMATCH[2]} patch=${BASH_REMATCH[3]}
# Two digits each for the minor and the patch. A third digit would carry into the next field and
# put, say, 1.100.0 level with 2.0.0, so it is refused here rather than sorted wrongly later.
[ "${#minor}" -le 2 ] && [ "${#patch}" -le 2 ] ||
  die "version $version has a minor or patch above 99, and the build number gives each of them two digits. Widen the form in macos/scripts/build-number.sh so that it still sorts above every build already published (docs/macos-app.md, Version, signature, release), then build again."
code=$((10#$major * 10000 + 10#$minor * 100 + 10#$patch))
[ "$code" -gt 0 ] || die "version 0.0.0 gives a build number that starts with 0, which macOS does not accept. Set the app's version in macos/shell/Info.plist and build again."

if [ -z "$run" ]; then
  printf '%s.0.%s\n' "$code" "$(date -u +%Y%m%d%H%M)"
  exit 0
fi
[[ $run =~ ^[1-9][0-9]*\.[1-9][0-9]*$ ]] ||
  die "BUILD_NUMBER is '$run', and it must be <run number>.<attempt> as two positive integers (72.1), which is what the macOS release workflow passes. Leave it unset for a build off the workflow, which gets 0 and the UTC minute instead."
printf '%s.%s\n' "$code" "$run"
