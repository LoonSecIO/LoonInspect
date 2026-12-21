#!/bin/sh
# Jamf policy example: the script that runs after the LoonInspect package installs.
# Parameter 4 is the build the policy installs, as the package's receipt has it: 10701.140.1.
# Exit 0 only when the management tool verifies the installation and both tools report that build.
# With no parameter 4 it refuses: after a failed install the earlier build is intact and would pass.
expected=$4
mgmt=/Library/LoonInspect/bin/looninspect-mgmt
ctl=/Library/LoonInspect/bin/looninspectctl
if [ -z "$expected" ]; then
    printf '%s\n' 'Not verified: set parameter 4 to the build this policy installs.'
    exit 64
fi
for tool in "$mgmt" "$ctl"; do
    if [ ! -f "$tool" ] || [ ! -x "$tool" ]; then
        printf '%s\n' "Not verified: $tool is not installed."
        exit 1
    fi
done
receipt=$("$mgmt" verify 2>&1) || {
    status=$?
    printf '%s\n' "Not verified: looninspect-mgmt verify exited $status: $receipt"
    exit "$status"
}
app=$("$ctl" build) || {
    status=$?
    printf '%s\n' "Not verified: looninspectctl build answered '$app' and exited $status."
    exit "$status"
}
if [ "$receipt" = "installed $expected" ] && [ "$app" = "$expected" ]; then
    printf '%s\n' "verified $expected"
    exit 0
fi
printf '%s\n' "Not verified: this policy installs build $expected, looninspect-mgmt verify answered '$receipt' and looninspectctl build answered '$app'."
exit 1
