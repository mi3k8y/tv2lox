#!/bin/bash
P="${3:-tv2lox}"; LBHOMEDIR="${5:-$LBHOMEDIR}"
B="/tmp/${P}_upgrade"
if [ -f "$B/config.json" ]; then
  cp -a "$B/config.json" "$LBHOMEDIR/config/plugins/$P/config.json"
  rm -rf "$B"
  echo "<OK> Configuration restored"
fi
"$LBHOMEDIR/bin/plugins/$P/tv2lox_ctl.sh" restart
exit 0
