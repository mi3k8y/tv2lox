#!/bin/bash
# Start/stop the TV2Lox service. Runs as user loxberry.
# Paths are derived from this script's location: <LBHOMEDIR>/bin/plugins/<pluginfolder>/
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
P="$(basename "$SELF_DIR")"
LBHOMEDIR="${LBHOMEDIR:-$(cd "$SELF_DIR/../../.." && pwd)}"
BIN="$SELF_DIR"
CFG="$LBHOMEDIR/config/plugins/$P/config.json"
DATA="$LBHOMEDIR/data/plugins/$P"
LOGDIR="$LBHOMEDIR/log/plugins/$P"
LOG="$LOGDIR/tv2lox.log"
PIDF="$DATA/tv2lox.pid"
PY="$DATA/venv/bin/python3"
[ -x "$PY" ] || PY=python3
export LBHOMEDIR

running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }

case "$1" in
  start)
    if running; then echo "already running (pid $(cat "$PIDF"))"; exit 0; fi
    # TV Control migrated to TV2Lox: make sure its old service does not hold port 8077
    if grep -qs "Disabled by tv2lox" "$LBHOMEDIR/bin/plugins/tvcontrol/tvcontrol_ctl.sh"; then
      pkill -f "plugins/tvcontrol/tvcontrol_service.py" 2>/dev/null && sleep 1
    fi
    mkdir -p "$LOGDIR" "$DATA"
    nohup "$PY" "$BIN/tv2lox_service.py" --config "$CFG" --log "$LOG" >/dev/null 2>>"$LOGDIR/tv2lox_stderr.log" &
    echo $! > "$PIDF"
    sleep 1
    running && echo "started (pid $(cat "$PIDF"))" || { echo "start failed - see $LOG"; exit 1; }
    ;;
  stop)
    if running; then kill "$(cat "$PIDF")"; sleep 1; running && kill -9 "$(cat "$PIDF")"; fi
    pkill -f "$BIN/tv2lox_service.py" 2>/dev/null
    rm -f "$PIDF"; echo "stopped"
    ;;
  restart) "$0" stop; "$0" start ;;
  status) running && echo "running (pid $(cat "$PIDF"))" || { echo "stopped"; exit 1; } ;;
  *) echo "usage: $0 start|stop|restart|status"; exit 2 ;;
esac
