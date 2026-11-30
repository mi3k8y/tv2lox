#!/usr/bin/env python3
"""One-time migration from the former "tvcontrol" plugin (TV Control, <= 0.3.x) to tv2lox.

Run by postinstall.sh while TV Control is still installed:
  * copies TVs, settings and pairing keys (Panasonic app_id/enc_key, Philips user/password,
    Samsung token) into the tv2lox config if tv2lox has no TVs configured yet,
  * keeps the MQTT topic the old plugin used, so Loxone keeps working unchanged,
  * stops the old service and disables its autostart (both use HTTP port 8077).

Usage: migrate_from_tvcontrol.py <LBHOMEDIR> <pluginfolder>
Exit code is always 0 - a failed migration must not abort the installation.
"""
import json
import os
import stat
import subprocess
import sys
import time

OLD = "tvcontrol"

STUB = """#!/bin/bash
# Disabled by tv2lox: TV Control was migrated to TV2Lox (same TVs, same port 8077).
# Uninstall "TV Control" in LoxBerry Plugin Management.
echo "TV Control was migrated to TV2Lox - this plugin is disabled, please uninstall it"
exit 0
"""


def say(level, msg):
    print("<%s> %s" % (level, msg))


def migrate(lbhome, folder):
    old_cfg = os.path.join(lbhome, "config", "plugins", OLD, "config.json")
    new_cfg = os.path.join(lbhome, "config", "plugins", folder, "config.json")
    if not os.path.isfile(old_cfg):
        return False
    try:
        with open(old_cfg) as fh:
            old = json.load(fh)
    except (OSError, ValueError) as exc:
        say("WARNING", "TV Control config found but unreadable (%s) - not migrated" % exc)
        return False
    try:
        with open(new_cfg) as fh:
            new = json.load(fh)
    except (OSError, ValueError):
        new = {}
    if new.get("tvs"):
        say("INFO", "tv2lox already has TVs configured - TV Control config not imported")
        return False

    tvs = []
    for tv in old.get("tvs", []):
        tv = dict(tv)
        tv.pop("frame_off_mode", None)  # replaced by frame_art_off in 0.5.0 (default "off")
        tvs.append(tv)
    merged = dict(new)
    for key in ("http_port", "http_bind", "api_key", "poll_interval", "loglevel"):
        if key in old:
            merged[key] = old[key]
    mqtt = dict(new.get("mqtt", {}))
    mqtt.update(old.get("mqtt", {}))  # keeps the old topic ("tvcontrol") -> Loxone unchanged
    merged["mqtt"] = mqtt
    merged["tvs"] = tvs

    os.makedirs(os.path.dirname(new_cfg), exist_ok=True)
    tmp = new_cfg + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(merged, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, new_cfg)
    os.chmod(new_cfg, stat.S_IRUSR | stat.S_IWUSR)
    paired = sum(1 for t in tvs if t.get("secrets"))
    say("OK", "Imported %d TV(s) from TV Control (%d with pairing keys), MQTT topic '%s' kept"
        % (len(tvs), paired, mqtt.get("topic", "tvcontrol")))
    return True


def disable_old(lbhome):
    """Stop the old service and make its start script a no-op (its daemon would grab port 8077 at boot)."""
    ctl = os.path.join(lbhome, "bin", "plugins", OLD, "tvcontrol_ctl.sh")
    if os.path.isfile(ctl):
        subprocess.run([ctl, "stop"], capture_output=True, timeout=20, env=dict(os.environ, LBHOMEDIR=lbhome))
    subprocess.run(["pkill", "-f", "plugins/%s/tvcontrol_service.py" % OLD], capture_output=True)
    subprocess.run(["pkill", "-f", "tvcontrol_service.py"], capture_output=True)
    time.sleep(1)
    if os.path.isfile(ctl):
        try:
            with open(ctl) as fh:
                current = fh.read()
            if "Disabled by tv2lox" not in current:
                os.replace(ctl, ctl + ".orig")
                with open(ctl, "w") as fh:
                    fh.write(STUB)
                os.chmod(ctl, 0o755)
            say("OK", "TV Control service stopped and its autostart disabled - please uninstall TV Control")
        except OSError as exc:
            say("WARNING", "Could not disable TV Control autostart (%s) - uninstall TV Control to free port 8077" % exc)


def main():
    if len(sys.argv) < 3:
        print("usage: migrate_from_tvcontrol.py <LBHOMEDIR> <pluginfolder>")
        return 0
    lbhome, folder = sys.argv[1], sys.argv[2]
    if folder == OLD or not os.path.isdir(os.path.join(lbhome, "config", "plugins", OLD)):
        return 0
    try:
        migrate(lbhome, folder)
        disable_old(lbhome)
    except Exception as exc:  # never break the installation
        say("WARNING", "Migration from TV Control failed: %s" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
