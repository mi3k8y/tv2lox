#!/bin/bash
# Args from LoxBerry: $1 tmpfolder, $2 pluginname, $3 pluginfolder, $4 version, $5 lbhomedir
P="${3:-tv2lox}"; LBHOMEDIR="${5:-$LBHOMEDIR}"
[ -n "$LBHOMEDIR" ] || { echo "<FAIL> LBHOMEDIR unknown"; exit 2; }
"$LBHOMEDIR/bin/plugins/$P/tv2lox_ctl.sh" stop >/dev/null 2>&1
B="/tmp/${P}_upgrade"; rm -rf "$B" && mkdir -p "$B"
cp -a "$LBHOMEDIR/config/plugins/$P/." "$B/" 2>/dev/null
echo "<OK> Configuration backed up"
exit 0
