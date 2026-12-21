#!/bin/sh
# Jamf policy example: the script that runs before the LoonInspect package installs.
# It asks the installed management tool whether this Mac is ready and gives the policy log the
# tool's own words, on standard output, and its exit status: 0 ready, 75 not now, anything else a
# fault to read.
# It quits nothing and authorizes nothing. The package makes the same check again when it installs.
mgmt=/Library/LoonInspect/bin/looninspect-mgmt
if [ ! -f "$mgmt" ] || [ ! -x "$mgmt" ]; then
    printf '%s\n' "No LoonInspect management tool at $mgmt: nothing to prepare."
    exit 0
fi
"$mgmt" prepare-update 2>&1
