#!/bin/bash
# Runs as user loxberry after files were copied.
# Args from LoxBerry: $1 tmpfolder, $2 pluginname, $3 pluginfolder, $4 version, $5 lbhomedir
P="${3:-tv2lox}"; LBHOMEDIR="${5:-$LBHOMEDIR}"
[ -n "$LBHOMEDIR" ] || { echo "<FAIL> LBHOMEDIR unknown"; exit 2; }
DATA="$LBHOMEDIR/data/plugins/$P"
BIN="$LBHOMEDIR/bin/plugins/$P"
chmod +x "$BIN/tv2lox_ctl.sh" "$BIN/tv2lox_service.py" "$BIN/migrate_from_tvcontrol.py"
mkdir -p "$LBHOMEDIR/log/plugins/$P" "$DATA"
if [ ! -x "$DATA/venv/bin/python3" ]; then
  echo "<INFO> Creating Python virtual environment in $DATA/venv"
  python3 -m venv "$DATA/venv" || { echo "<FAIL> python3 -m venv failed"; exit 2; }
fi
"$DATA/venv/bin/pip" install -q --upgrade pip >/dev/null 2>&1
echo "<INFO> Installing Python packages (first install can take several minutes on a Raspberry Pi)"
if "$DATA/venv/bin/pip" install -q -r "$BIN/requirements.txt"; then
  echo "<OK> Python packages installed"
else
  echo "<FAIL> pip install failed"; exit 2
fi
# One-time import of TVs + pairing keys from the former "TV Control" plugin (if still installed)
[ -d "/tmp/${P}_upgrade" ] || python3 "$BIN/migrate_from_tvcontrol.py" "$LBHOMEDIR" "$P"
chmod 600 "$LBHOMEDIR/config/plugins/$P/config.json" 2>/dev/null
if [ ! -d "/tmp/${P}_upgrade" ]; then
  "$BIN/tv2lox_ctl.sh" restart
fi
echo "<OK> TV2Lox installed. HTTP API on port 8077."
exit 0
