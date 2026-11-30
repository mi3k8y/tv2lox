"""Fake Philips / Panasonic / Samsung TVs for integration tests."""
import asyncio
import base64
import hashlib
import hmac
import json
import re
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PHILIPS_SHARED = base64.b64decode(
    "ZmVay1EQVFOaZhwQ4Kv81ypLAZNczV9sG4KkseXWn1NEk6cXmPKO/MCa9sryslvLCFMnNe4Z4CPXzToowvhHvA=="
)


def _serve(handler_cls, port, tls=None):
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler_cls)
    srv.daemon_threads = True
    if tls:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*tls)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def make_cert(directory):
    crt, key = directory + "/tv.crt", directory + "/tv.key"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", crt,
         "-days", "2", "-subj", "/CN=tv"], check=True, capture_output=True)
    return crt, key


# ------------------------------------------------------------------ Philips
class PhilipsEmu:
    PIN = "4711"

    def __init__(self, port, tls):
        self.calls = []
        self.state = {"powerstate": "On", "volume": 20, "max": 60, "muted": False, "ambilight": "On",
                      "style": None}
        self.users = {}
        self.pending = {}
        emu = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, data):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _unauth(self):
                self.send_response(401)
                self.send_header("WWW-Authenticate",
                                 'Digest realm="XTV", qop="auth", nonce="abc123", opaque="xyz", algorithm=MD5')
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _check_digest(self, users):
                h = self.headers.get("Authorization", "")
                if not h.startswith("Digest "):
                    return None
                f = dict(re.findall(r'(\w+)="?([^",]+)"?', h[7:]))
                user = f.get("username")
                pw = users.get(user)
                if pw is None:
                    return None
                ha1 = hashlib.md5(("%s:%s:%s" % (user, f["realm"], pw)).encode()).hexdigest()
                ha2 = hashlib.md5(("%s:%s" % (self.command, f["uri"])).encode()).hexdigest()
                exp = hashlib.md5(("%s:%s:%s:%s:%s:%s" % (ha1, f["nonce"], f["nc"], f["cnonce"], f["qop"], ha2)).encode()).hexdigest()
                return user if exp == f.get("response") else None

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}")

            def do_GET(self):
                self.handle_req(None)

            def do_POST(self):
                self.handle_req(self._body())

            def handle_req(self, body):
                path = self.path.split("/6/", 1)[-1]
                if path == "system":
                    return self._json(200, {"name": "75PML9506/12", "api_version": {"Major": 6},
                                            "featuring": {"systemfeatures": {"secured_transport": "true"}}})
                if path == "pair/request":
                    emu.pending[body["device"]["id"]] = "authkey-" + body["device"]["id"]
                    return self._json(200, {"error_id": "SUCCESS", "auth_key": emu.pending[body["device"]["id"]],
                                            "timestamp": 1700000000, "timeout": 60})
                if path == "pair/grant":
                    user = self._check_digest(emu.pending)
                    if not user:
                        return self._unauth()
                    a = body["auth"]
                    sig = base64.b64encode(hmac.new(PHILIPS_SHARED, (str(a["auth_timestamp"]) + a["pin"]).encode(),
                                                    hashlib.sha1).digest()).decode()
                    if a["pin"] != emu.PIN or sig != a["auth_signature"]:
                        return self._json(200, {"error_id": "INVALID_PIN"})
                    emu.users[user] = emu.pending.pop(user)
                    return self._json(200, {"error_id": "SUCCESS"})
                if not self._check_digest(emu.users):
                    return self._unauth()
                emu.calls.append((self.command, path, body))
                s = emu.state
                if self.command == "GET":
                    if path == "powerstate":
                        return self._json(200, {"powerstate": s["powerstate"]})
                    if path == "audio/volume":
                        return self._json(200, {"muted": s["muted"], "current": s["volume"], "min": 0, "max": s["max"]})
                    if path == "ambilight/power":
                        return self._json(200, {"power": s["ambilight"]})
                    if path == "activities/current":
                        return self._json(200, {"component": {"packageName": "com.netflix.ninja"}})
                    if path == "applications":
                        return self._json(200, {"applications": [
                            {"label": "Netflix", "intent": {"component": {"packageName": "com.netflix.ninja"}}},
                            {"label": "YouTube", "intent": {"component": {"packageName": "com.google.youtube"}}}]})
                    return self._json(404, {})
                if path == "powerstate":
                    s["powerstate"] = body["powerstate"]
                elif path == "audio/volume":
                    s["volume"], s["muted"] = body["current"], body["muted"]
                elif path == "ambilight/power":
                    s["ambilight"] = body["power"]
                elif path == "ambilight/currentconfiguration":
                    s["style"] = body
                elif path == "input/key":
                    if body["key"] == "VolumeUp":
                        s["volume"] += 1
                elif path == "activities/launch":
                    s["launched"] = body["intent"]["component"]["packageName"]
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.server = _serve(H, port, tls)


# ------------------------------------------------------------------ Panasonic (non-encrypted model)
class PanasonicEmu:
    def __init__(self, port):
        self.keys = []
        self.state = {"volume": 15, "mute": False}
        emu = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _xml(self, text, code=200):
                body = text.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/xml")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.endswith("sdd_0.xml"):
                    return self._xml("<scpd><actionList><action><name>X_SendKey</name></action></actionList></scpd>")
                if self.path.endswith("ddd.xml"):
                    return self._xml("<root><device><friendlyName>55GZ950_Series</friendlyName>"
                                     "<modelNumber>TX-55GZ950E</modelNumber></device></root>")
                self._xml("", 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode()
                action = self.headers.get("SOAPAction", "").strip('"').split("#")[-1]
                s = emu.state
                resp = ""
                if action == "X_SendKey":
                    emu.keys.append(re.search(r"<X_KeyEvent>(.*?)</X_KeyEvent>", body).group(1))
                elif action == "GetVolume":
                    resp = "<CurrentVolume>%d</CurrentVolume>" % s["volume"]
                elif action == "SetVolume":
                    s["volume"] = int(re.search(r"<DesiredVolume>(\d+)<", body).group(1))
                elif action == "GetMute":
                    resp = "<CurrentMute>%d</CurrentMute>" % (1 if s["mute"] else 0)
                elif action == "SetMute":
                    s["mute"] = re.search(r"<DesiredMute>(\w+)<", body).group(1) in ("1", "true", "True")
                elif action == "X_GetAppList":
                    resp = ("vc_app&apos;product_id=0010000200000001&apos;Netflix&apos;x"
                            "vc_app&apos;product_id=0070000200180001&apos;YouTube&apos;x")
                elif action == "X_LaunchApp":
                    emu.keys.append("APP:" + re.search(r"product_id=(\d+)", body).group(1))
                self._xml('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
                          "<s:Body><u:%sResponse xmlns:u=\"urn:x\">%s</u:%sResponse></s:Body></s:Envelope>" % (action, resp, action))

        self.server = _serve(H, port)


# ------------------------------------------------------------------ Samsung
class SamsungEmu:
    """Samsung Tizen TV. frame=True emulates The Frame: short Power = TV<->Art, hold >=3 s = off."""

    def __init__(self, rest_port, ws_port, upnp_port, frame=False, wol_port=None):
        self.keys = []
        self.frame = frame
        self.state = {"PowerState": "on", "volume": 11, "mute": False, "art": False}
        # Frame realism knobs
        self.deep = False          # deep sleep after full power-off: REST 503, websocket refused
        self.deep_sleep = frame    # a full power-off sends the Frame into deep sleep
        self.art_delay = 0.0       # seconds before answering art-channel requests (slow Frame)
        self.fail_rest = 0         # next N REST requests fail
        self.ignore_next_art_set = 0
        self.art_set_calls = 0
        self.wol_packets = 0
        emu = self

        class R(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if emu.deep or emu.fail_rest > 0:
                    if emu.fail_rest > 0:
                        emu.fail_rest -= 1
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = json.dumps({"device": {"PowerState": emu.state["PowerState"],
                                              "modelName": "QE43LS03AAUXXH" if emu.frame else "QE55Q90R",
                                              "FrameTVSupport": "true" if emu.frame else "false",
                                              "name": "[TV] Samsung", "TokenAuthSupport": "true"}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):  # UPnP
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode()
                action = self.headers.get("SOAPACTION", "").strip('"').split("#")[-1]
                resp = ""
                if action == "GetVolume":
                    resp = "<CurrentVolume>%d</CurrentVolume>" % emu.state["volume"]
                elif action == "SetVolume":
                    emu.state["volume"] = int(re.search(r"<DesiredVolume>(\d+)<", body).group(1))
                elif action == "GetMute":
                    resp = "<CurrentMute>%d</CurrentMute>" % (1 if emu.state["mute"] else 0)
                elif action == "SetMute":
                    emu.state["mute"] = re.search(r"<DesiredMute>(\d)<", body).group(1) == "1"
                out = ("<s:Envelope><s:Body><u:%sResponse>%s</u:%sResponse></s:Body></s:Envelope>"
                       % (action, resp, action)).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.rest = _serve(R, rest_port)
        self.upnp = _serve(R, upnp_port)
        threading.Thread(target=self._ws_thread, args=(ws_port,), daemon=True).start()
        if wol_port:
            threading.Thread(target=self._wol_thread, args=(wol_port,), daemon=True).start()

    def _wol_thread(self, port):
        import socket
        import time as _t

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", port))
        while True:
            data, _ = sock.recvfrom(1024)
            if data[:6] == b"\xff" * 6:
                self.wol_packets += 1
                if self.deep:
                    _t.sleep(2)  # NIC/network stack wakes up, screen stays dark
                    self.deep = False
                    self.state["PowerState"] = "standby"

    def _ws_thread(self, port):
        import websockets

        import time as _t

        async def handler(ws):
            path = getattr(getattr(ws, "request", None), "path", None) or getattr(ws, "path", "")
            if self.deep:
                await ws.close()
                return
            await ws.send(json.dumps({"event": "ms.channel.connect", "data": {"token": "98765432"}}))
            if "art-app" in path:
                await ws.send(json.dumps({"event": "ms.channel.ready", "data": {}}))
            pressed = {}
            async for msg in ws:
                data = json.loads(msg)
                if data.get("method") == "ms.channel.emit":
                    req = json.loads(data["params"]["data"])
                    out = {"request_id": req["request_id"], "id": req["id"]}
                    if self.art_delay:
                        await asyncio.sleep(self.art_delay)
                    if req["request"] == "get_artmode_status":
                        out.update(event="artmode_status", value="on" if self.state["art"] else "off")
                    elif req["request"] == "set_artmode_status":
                        self.art_set_calls += 1
                        if self.ignore_next_art_set:
                            self.ignore_next_art_set -= 1
                        else:
                            self.state["art"] = req["value"] == "on"
                            if req["value"] == "on":
                                self.state["PowerState"] = "on"  # art shows -> screen on
                        self.keys.append("ART:" + req["value"])
                        out.update(event="artmode_status", value=req["value"])
                    await ws.send(json.dumps({"event": "d2d_service_message", "data": json.dumps(out)}))
                if data.get("method") == "ms.remote.control":
                    key, cmd = data["params"]["DataOfCmd"], data["params"]["Cmd"]
                    if cmd == "Press":
                        pressed[key] = _t.time()
                        continue
                    held = _t.time() - pressed.pop(key, _t.time()) if cmd == "Release" else 0
                    self.keys.append(key if held < 2.5 else key + ":HOLD")
                    if key == "KEY_POWER":
                        st = self.state
                        if self.frame:
                            if held >= 2.5:
                                st["PowerState"], st["art"] = "standby", False
                                if self.deep_sleep:
                                    self.deep = True
                            elif st["PowerState"] != "on":
                                st["PowerState"], st["art"] = "on", False
                            else:
                                st["art"] = not st["art"]
                        else:
                            st["PowerState"] = "standby" if st["PowerState"] == "on" else "on"

        async def main():
            async with websockets.serve(handler, "127.0.0.1", port):
                await asyncio.Future()

        asyncio.run(main())
