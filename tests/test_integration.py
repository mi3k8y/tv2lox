"""End-to-end test: service + emulated Philips/Panasonic/Samsung + MQTT broker.

Run: python3 tests/test_integration.py  (needs an MQTT broker on 127.0.0.1:18830)
"""
import json
import os
import sys
import tempfile
import threading
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bin"))
sys.path.insert(0, HERE)

import emulators  # noqa: E402
from tv2lox import service  # noqa: E402

API = "http://127.0.0.1:18077/api"
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> %r" % (detail,)))


def wait_for(fn, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def cmd(path, **kw):
    """Command that waits for the TV (wait=1). The default answers at once, see the queued tests."""
    return requests.get(API + "/cmd/" + path, params={"wait": "1"}, **kw)


def main():
    tmp = tempfile.mkdtemp()
    tls = emulators.make_cert(tmp)
    ph = emulators.PhilipsEmu(19260, tls)
    pa = emulators.PanasonicEmu(15500)
    sa = emulators.SamsungEmu(18001, 18002, 19197)
    fr = emulators.SamsungEmu(18011, 18012, 19198, frame=True, wol_port=19009)
    time.sleep(0.5)

    cfg_path = os.path.join(tmp, "config.json")
    with open(cfg_path, "w") as fh:
        json.dump({
            "http_port": 18077, "poll_interval": 3, "loglevel": "DEBUG",
            "mqtt": {"enabled": True, "host": "127.0.0.1", "port": 18830, "topic": "tvtest"},
            "tvs": [
                {"id": "obyvak", "name": "Obývák", "brand": "philips", "host": "127.0.0.1", "port": 19260, "secure": True},
                {"id": "loznice", "name": "Ložnice", "brand": "panasonic", "host": "127.0.0.1", "port": 15500},
                {"id": "kuchyn", "name": "Kuchyň", "brand": "samsung", "host": "127.0.0.1", "port": 18002,
                 "rest_port": 18001, "upnp_url": "http://127.0.0.1:19197/upnp/control/RenderingControl1"},
                {"id": "frame", "name": "Frame", "brand": "samsung", "host": "127.0.0.1", "port": 18012,
                 "rest_port": 18011, "power_hold_seconds": 3, "mac": "aa:bb:cc:dd:ee:ff",
                 "broadcast": "127.0.0.1", "wol_port": 19009, "wake_timeout": 10, "wake_settle": 0.3,
                 "art_retry_delay": 1,
                 "upnp_url": "http://127.0.0.1:19198/upnp/control/RenderingControl1"},
            ],
        }, fh)
    log_path = os.path.join(tmp, "tv2lox.log")
    threading.Thread(target=service.run, args=(cfg_path, log_path), daemon=True).start()
    check("HTTP API up", wait_for(lambda: requests.get(API + "/status", timeout=1).ok))

    import paho.mqtt.client as mqtt

    seen = {}
    sub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    sub.on_message = lambda c, u, m: seen.__setitem__(m.topic, m.payload.decode())
    sub.connect("127.0.0.1", 18830)
    sub.subscribe("tvtest/#")
    sub.loop_start()

    # ---------------- Philips: pairing flow
    st = lambda tv: requests.get(API + "/tv/" + tv).json()  # noqa: E731
    check("Philips unpaired -> paired=0", wait_for(lambda: st("obyvak")["paired"] == 0 and st("obyvak")["online"] == 1),
          st("obyvak"))
    r = cmd("obyvak/power/on")
    check("Philips command without pairing -> 409", r.status_code == 409, r.text)
    r = requests.post(API + "/pair/obyvak/start").json()
    check("Philips pair start -> pin_required", r.get("result", {}).get("status") == "pin_required", r)
    r = requests.post(API + "/pair/obyvak/finish", json={"pin": "0000"})
    check("Philips wrong PIN rejected", r.status_code == 400, r.text)
    requests.post(API + "/pair/obyvak/start")
    r = requests.post(API + "/pair/obyvak/finish", json={"pin": emulators.PhilipsEmu.PIN}).json()
    check("Philips correct PIN paired", r.get("result", {}).get("status") == "paired", r)
    cfg = json.load(open(cfg_path))
    check("Philips credentials persisted", cfg["tvs"][0].get("secrets", {}).get("password", "").startswith("authkey-"))
    check("Philips status power=1 volume%", wait_for(lambda: st("obyvak")["power"] == 1 and st("obyvak")["volume"] == 33),
          st("obyvak"))
    cmd("obyvak/volume/50")
    check("Philips volume 50% -> raw 30", ph.state["volume"] == 30, ph.state)
    cmd("obyvak/mute/on")
    check("Philips mute on", ph.state["muted"] is True)
    cmd("obyvak/ambilight/off")
    check("Philips ambilight off", ph.state["ambilight"] == "Off")
    cmd("obyvak/ambilight_color/255,0,0")
    check("Philips ambilight colour", (ph.state["style"] or {}).get("styleName") == "FOLLOW_COLOR"
          and ph.state["style"]["colorSettings"]["color"]["hue"] == 0, ph.state["style"])
    cmd("obyvak/ambilight_style/FOLLOW_VIDEO:STANDARD")
    check("Philips ambilight style", ph.state["style"] == {"styleName": "FOLLOW_VIDEO", "isExpert": False,
                                                          "menuSetting": "STANDARD"}, ph.state["style"])
    cmd("obyvak/app/youtube")
    check("Philips launch app", ph.state.get("launched") == "com.google.youtube", ph.state)
    cmd("obyvak/power/off")
    check("Philips power off -> Standby", ph.state["powerstate"] == "Standby")
    check("Philips status follows (power=0)", wait_for(lambda: st("obyvak")["power"] == 0), st("obyvak"))

    # ---------------- Panasonic
    check("Panasonic online+power", wait_for(lambda: st("loznice")["power"] == 1 and st("loznice")["volume"] == 15),
          st("loznice"))
    cmd("loznice/volume/27")
    check("Panasonic set volume", pa.state["volume"] == 27, pa.state)
    cmd("loznice/mute/on")
    check("Panasonic mute", pa.state["mute"] is True, pa.state)
    cmd("loznice/input/hdmi2")
    cmd("loznice/key/netflix")
    cmd("loznice/power/off")
    check("Panasonic keys (HDMI2, Netflix, Power)",
          pa.keys[-3:] == ["NRC_HDMI2-ONOFF", "NRC_NETFLIX-ONOFF", "NRC_POWER-ONOFF"], pa.keys)
    cmd("loznice/app/youtube")
    check("Panasonic launch app", pa.keys[-1] == "APP:0070000200180001", pa.keys)

    # ---------------- Samsung
    check("Samsung status", wait_for(lambda: st("kuchyn")["power"] == 1 and st("kuchyn")["volume"] == 11), st("kuchyn"))
    r = requests.post(API + "/pair/kuchyn/start").json()
    check("Samsung pairing stores token", json.load(open(cfg_path))["tvs"][2].get("secrets", {}).get("token") == "98765432", r)
    cmd("kuchyn/volume/40")
    check("Samsung UPnP volume", sa.state["volume"] == 40, sa.state)
    cmd("kuchyn/input/hdmi1")
    cmd("kuchyn/key/home")
    check("Samsung keys", wait_for(lambda: sa.keys[-2:] == ["KEY_HDMI1", "KEY_HOME"]), sa.keys)
    cmd("kuchyn/power/off")
    check("Samsung power off", wait_for(lambda: sa.state["PowerState"] == "standby"), sa.state)

    # ---------------- Samsung The Frame
    check("Frame detected, mode on", wait_for(lambda: st("frame").get("frame") == 1 and st("frame")["mode"] == "on"), st("frame"))
    cmd("frame/art/on", timeout=60)
    check("Frame art on from TV mode via Art API", fr.state["art"] is True and fr.keys[-1] == "ART:on", fr.keys)
    check("Frame status mode=art, power=0, artmode=1", wait_for(lambda: st("frame")["mode"] == "art" and st("frame")["power"] == 0
                                                                and st("frame")["artmode"] == 1 and st("frame")["mode_num"] == 1), st("frame"))
    # slow art channel (6 s per answer) must not time out with the default 15 s art timeout
    fr.art_delay = 6
    time.sleep(8)
    check("Slow Art API (6 s) still reports art", st("frame")["artmode"] == 1 and st("frame")["online"] == 1, st("frame"))
    fr.art_delay = 0
    # REST failures: 2 in a row keep the last state, 3+ report offline
    fr.fail_rest = 2
    samples = []
    for _ in range(14):
        samples.append(st("frame")["online"])
        time.sleep(0.5)
    check("2 failed status queries keep TV online", all(samples) and fr.fail_rest == 0, (samples, fr.fail_rest))
    # power/off = long press, no set_artmode call, TV goes to deep sleep
    sets_before = fr.art_set_calls
    t0 = time.time()
    r = cmd("frame/power/off", timeout=30)
    check("Frame power off = long press, no Art API call", r.ok and fr.keys[-1] == "KEY_POWER:HOLD" and fr.deep
          and fr.art_set_calls == sets_before and time.time() - t0 >= 3, (r.text, fr.keys[-3:], fr.art_set_calls, sets_before))
    check("Frame offline only after 3 failed polls -> mode=off", wait_for(lambda: st("frame")["mode"] == "off" and st("frame")["online"] == 0, 20), st("frame"))
    # art/on from deep sleep: Wake-on-LAN, wait for port/REST, set art
    wol_before = fr.wol_packets
    t0 = time.time()
    r = cmd("frame/art/on", timeout=90)
    check("Frame art on from deep sleep (WoL -> wait -> art)", r.ok and fr.wol_packets > wol_before and not fr.deep and fr.state["art"] is True
          and fr.state["PowerState"] == "on", (r.text, fr.wol_packets, fr.state, round(time.time() - t0, 1)))
    check("Frame status art after wake", wait_for(lambda: st("frame")["mode"] == "art" and st("frame")["online"] == 1, 15), st("frame"))
    # art/off (default frame_art_off=off) -> long press, dark
    cmd("frame/art/off", timeout=30)
    check("Frame art off -> dark (long press)", fr.keys[-1] == "KEY_POWER:HOLD" and fr.state["art"] is False and fr.deep, (fr.keys[-2:], fr.state))
    # art/on retry: first set_artmode is ignored by the TV -> one retry after art_retry_delay
    r = cmd("frame/art/on", timeout=90)
    check("Frame art on again from dark", r.ok and fr.state["art"] is True, (r.text, fr.state))
    cmd("frame/power/on", timeout=60)
    check("Frame power on from art -> TV", fr.state["art"] is False and fr.state["PowerState"] == "on", fr.state)
    check("Frame status mode=on", wait_for(lambda: st("frame")["mode"] == "on"), st("frame"))
    fr.ignore_next_art_set = 1
    t0 = time.time()
    r = cmd("frame/art/on", timeout=90)
    check("Frame art on retries once after a failed attempt", r.ok and fr.state["art"] is True and fr.ignore_next_art_set == 0, (r.text, fr.state))
    cmd("frame/power/on", timeout=60)
    fr.ignore_next_art_set = 4
    r = cmd("frame/art/on", timeout=90)
    tvst = st("frame")
    check("Frame art on failing twice -> HTTP 400 + last_error", r.status_code == 400 and "Art Mode" in tvst.get("last_error", ""), (r.status_code, tvst.get("last_error")))
    fr.ignore_next_art_set = 0
    cmd("frame/power/on", timeout=60)
    vo = requests.get(API + "/loxone/frame/vo.xml").text
    check("Frame VO template has Art Mode", "/api/cmd/frame/art/on" in vo)

    # ---------------- default: answer at once, carry the command out in the background
    # (a Loxone Virtual Output waits only a few seconds; waking a TV takes much longer)
    cmd("frame/power/off", timeout=30)
    t0 = time.time()
    r = requests.get(API + "/cmd/frame/art/on", timeout=10)
    dt = time.time() - t0
    check("Default: slow command answers at once (queued)", r.ok and r.json().get("queued") is True and dt < 1.5, (r.text, round(dt, 2)))
    check("Queued art/on is carried out in the background", wait_for(lambda: fr.state["art"] is True and not fr.deep, 60), fr.state)
    cmd("frame/power/on", timeout=60)
    fr.ignore_next_art_set = 4
    r = requests.get(API + "/cmd/frame/art/on", timeout=10)
    check("Queued command that fails -> HTTP 200, error in last_error",
          r.ok and wait_for(lambda: "Art Mode" in st("frame").get("last_error", ""), 90), (r.status_code, st("frame").get("last_error")))
    fr.ignore_next_art_set = 0
    cmd("frame/power/on", timeout=60)
    nkeys = len(pa.keys)
    for path in ("loznice/input/hdmi1", "loznice/key/netflix", "loznice/input/hdmi2"):
        requests.get(API + "/cmd/" + path)
    check("Queued commands keep their order", wait_for(lambda: pa.keys[nkeys:] == ["NRC_HDMI1-ONOFF", "NRC_NETFLIX-ONOFF", "NRC_HDMI2-ONOFF"]),
          pa.keys[nkeys:])
    r = requests.post(API + "/cmd/loznice/volume", json={"value": 27, "wait": True})
    check("wait in the POST body runs the command in the request", r.ok and "queued" not in r.json() and pa.state["volume"] == 27, (r.text, pa.state))

    # ---------------- command reference
    ref = {t["id"]: t for t in requests.get(API + "/commands").json()["result"]}
    cmds = lambda i: [c["command"] for c in ref[i]["commands"]]  # noqa: E731
    check("Commands: Frame has art, plain Samsung not", "art" in cmds("frame") and "art" not in cmds("kuchyn"), (cmds("frame"), cmds("kuchyn")))
    check("Commands: Philips ambilight, no input", "ambilight_color" in cmds("obyvak") and "input" not in cmds("obyvak"))
    check("Commands: Panasonic input + keys", "input" in cmds("loznice") and "hdmi1" in ref["loznice"]["keys"])
    vol = next(c for c in ref["loznice"]["commands"] if c["command"] == "volume")
    check("Commands: URL + MQTT topic", vol["loxone"] == "/api/cmd/loznice/volume/25" and vol["mqtt_topic"] == "tvtest/loznice/cmd/volume", vol)
    check("Commands: Philips styles + Frame status topics", "FOLLOW_VIDEO:STANDARD" in ref["obyvak"]["ambilight_styles"]
          and any("mode_num" in t for t in ref["frame"]["status_topics"]))
    one = requests.get(API + "/commands/frame").json()["result"]
    check("Commands for single TV", len(one) == 1 and one[0]["frame"] is True)

    # ---------------- MQTT
    check("MQTT state topics", wait_for(lambda: seen.get("tvtest/loznice/volume") == "27"
                                        and seen.get("tvtest/daemon") == "online"), {k: v for k, v in seen.items() if "json" not in k})
    sub.publish("tvtest/loznice/cmd/volume", "33")
    check("MQTT command volume", wait_for(lambda: pa.state["volume"] == 33), pa.state)
    sub.publish("tvtest/kuchyn/cmd", json.dumps({"command": "key", "value": "KEY_MENU"}))
    check("MQTT JSON command", wait_for(lambda: sa.keys[-1] == "KEY_MENU"), sa.keys)
    sub.publish("tvtest/obyvak/cmd", "power on")
    check("MQTT text command (Philips power on)", wait_for(lambda: ph.state["powerstate"] == "On"), ph.state)

    # ---------------- Misc endpoints
    check("Plain value endpoint", requests.get(API + "/tv/obyvak/paired").text == "1")
    vo = requests.get(API + "/loxone/obyvak/vo.xml").text
    check("Loxone VO template", "<VirtualOut" in vo and "/api/cmd/obyvak/volume/&lt;v&gt;" in vo, vo[:300])
    vi = requests.get(API + "/loxone/loznice/vi.xml").text
    check("Loxone VI template", "VirtualInHttp" in vi and '"power":\\v' in vi.replace("&quot;", '"'), vi[:300])
    r = requests.get(API + "/cmd/nope/power/on")
    check("Unknown TV -> 400", r.status_code == 400)
    r = requests.get(API + "/cmd/loznice/fly")
    check("Unknown command -> 400", r.status_code == 400 and "Unknown command" in r.text, r.text)
    pub = requests.get(API + "/config").json()
    check("Config API hides secrets", '"secrets"' not in json.dumps(pub) and "authkey" not in json.dumps(pub) and pub["tvs"][0]["paired_secrets"] == ["password", "user"], pub)
    # update config keeps secrets
    pub["tvs"][1]["name"] = "Ložnice 2"
    requests.post(API + "/config", json=pub)
    newcfg = json.load(open(cfg_path))
    check("Config update keeps Philips pairing", newcfg["tvs"][0]["secrets"].get("user"), newcfg["tvs"][0])
    check("Config update renamed TV", newcfg["tvs"][1]["name"] == "Ložnice 2")
    check("Rebuilt TVs still answer", wait_for(lambda: st("obyvak")["paired"] == 1 and st("loznice")["name"] == "Ložnice 2"))
    # api key
    pub["api_key"] = "s3cret"
    requests.post(API + "/config", json=pub)
    check("Local requests bypass api key", requests.get(API + "/cmd/loznice/volume/20").ok)
    log = requests.get(API + "/log?lines=5").text
    check("Log endpoint", len(log) > 0)

    failed = [n for n, ok in RESULTS if not ok]
    print("\n%d/%d passed" % (len(RESULTS) - len(failed), len(RESULTS)))
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
