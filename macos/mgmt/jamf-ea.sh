#!/bin/sh
# Jamf extension attribute template. Choose one of the six inventory queries.
query=busy
ctl=/Library/LoonInspect/bin/looninspectctl
if [ -f "$ctl" ] && [ -x "$ctl" ] && result=$("$ctl" "$query" --ea); then
    printf '%s\n' "$result"
else
    printf '%s\n' '<result>unavailable</result>'
fi
