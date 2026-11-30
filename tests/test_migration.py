"""Migration from the former "tvcontrol" plugin: config + pairing keys imported, old service disabled."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "migrate_from_tvcontrol.py")
fails = 0


def check(name, cond, detail=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> %r" % (detail,)))
    fails += 0 if cond else 1


def run(lb):
    return subprocess.run([sys.executable, SCRIPT, lb, "tv2lox"], capture_output=True, text=True).stdout


lb = tempfile.mkdtemp()
for d in ("config/plugins/tvcontrol", "config/plugins/tv2lox", "bin/plugins/tvcontrol"):
    os.makedirs(os.path.join(lb, d))
old = {"http_port": 8077, "api_key": "k", "mqtt": {"enabled": True, "topic": "tvcontrol", "user": "u"},
       "tvs": [{"id": "garaz", "brand": "panasonic", "host": "1.2.3.4", "secrets": {"app_id": "A", "enc_key": "K"}},
               {"id": "loznice", "brand": "samsung", "host": "1.2.3.5", "frame_off_mode": "art", "secrets": {"token": "T"}}]}
json.dump(old, open(os.path.join(lb, "config/plugins/tvcontrol/config.json"), "w"))
json.dump({"http_port": 8077, "mqtt": {"enabled": True, "topic": "tv2lox"}, "tvs": []},
          open(os.path.join(lb, "config/plugins/tv2lox/config.json"), "w"))
ctl = os.path.join(lb, "bin/plugins/tvcontrol/tvcontrol_ctl.sh")
open(ctl, "w").write("#!/bin/bash\necho old\n")
os.chmod(ctl, 0o755)

out = run(lb)
new = json.load(open(os.path.join(lb, "config/plugins/tv2lox/config.json")))
check("TVs imported", [t["id"] for t in new["tvs"]] == ["garaz", "loznice"], new)
check("pairing keys kept", new["tvs"][0]["secrets"] == {"app_id": "A", "enc_key": "K"} and new["tvs"][1]["secrets"] == {"token": "T"})
check("old MQTT topic + settings kept", new["mqtt"]["topic"] == "tvcontrol" and new["mqtt"]["user"] == "u" and new["api_key"] == "k")
check("frame_off_mode dropped", "frame_off_mode" not in new["tvs"][1])
check("config is private (600)", oct(os.stat(os.path.join(lb, "config/plugins/tv2lox/config.json")).st_mode & 0o777) == "0o600")
check("old autostart disabled", "Disabled by tv2lox" in open(ctl).read() and os.path.exists(ctl + ".orig"), out)
new["tvs"][0]["name"] = "changed"
json.dump(new, open(os.path.join(lb, "config/plugins/tv2lox/config.json"), "w"))
out = run(lb)
check("existing tv2lox config never overwritten", json.load(open(os.path.join(lb, "config/plugins/tv2lox/config.json")))["tvs"][0]["name"] == "changed", out)
empty = tempfile.mkdtemp()
check("no TV Control installed -> no-op", run(empty) == "")
sys.exit(1 if fails else 0)
