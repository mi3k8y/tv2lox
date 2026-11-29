"""Philips TVs (JointSpace API v5/v6, Android/Google TV and Saphi).

Pairing and signature scheme follow the community-documented JointSpace v6
protocol (same as the Philips TV Remote app / Home Assistant philips_js).
"""
import base64
import hashlib
import hmac
import logging
import secrets as _secrets
import time

import requests  # noqa: F401
from requests.auth import HTTPDigestAuth

try:
    import urllib3

    urllib3.disable_warnings()
except Exception:  # pragma: no cover
    pass

from .base import DriverError, PairingRequired, TVDriver, http_session, parse_bool, parse_rgb, port_open

LOG = logging.getLogger("tv2lox")

AUTH_SHARED_KEY = base64.b64decode(
    "ZmVay1EQVFOaZhwQ4Kv81ypLAZNczV9sG4KkseXWn1NEk6cXmPKO/MCa9sryslvLCFMnNe4Z4CPXzToowvhHvA=="
)

KEYS = [
    "Standby", "Back", "Find", "RedColour", "GreenColour", "YellowColour", "BlueColour",
    "Home", "VolumeUp", "VolumeDown", "Mute", "Options", "Dot", "Digit0", "Digit1",
    "Digit2", "Digit3", "Digit4", "Digit5", "Digit6", "Digit7", "Digit8", "Digit9",
    "Info", "CursorUp", "CursorDown", "CursorLeft", "CursorRight", "Confirm", "Next",
    "Previous", "Adjust", "WatchTV", "Viewmode", "Teletext", "Subtitle", "ChannelStepUp",
    "ChannelStepDown", "Source", "AmbilightOnOff", "PlayPause", "Pause", "FastForward",
    "Stop", "Rewind", "Record", "Online", "Play",
]


def hmac_signature(key, timestamp, data):
    mac = hmac.new(key, str(timestamp).encode("utf-8") + str(data).encode("utf-8"), hashlib.sha1)
    return base64.b64encode(mac.digest()).decode("utf-8")


def rgb_to_hsv255(r, g, b):
    import colorsys

    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    return int(round(h * 255)), int(round(s * 255)), int(round(v * 255))


class PhilipsTV(TVDriver):
    brand = "philips"
    commands = (
        "power", "on", "off", "wol", "volume", "volume_up", "volume_down", "mute", "key",
        "app", "channel_up", "channel_down", "ambilight", "ambilight_style",
        "ambilight_color",
    )

    def __init__(self, cfg, store_secret):
        super().__init__(cfg, store_secret)
        self.api = int(cfg.get("api_version", 6))
        self.secure = cfg.get("secure")  # None = autodetect
        self.port = cfg.get("port")
        self.timeout = float(cfg.get("timeout", 4))
        self._pairing = None
        self._session = http_session()
        self._apps = {}
        self._apps_ts = 0.0
        self._volume_max = 60
        self._volume_cur = 0
        self._muted = False

    # ---------------------------------------------------------------- transport
    def is_paired(self):
        if self.cfg.get("secure") is False:
            return True
        return bool(self.secret("user") and self.secret("password"))

    def _detect(self):
        if self.port and self.secure is not None:
            return
        if port_open(self.host, 1926, 1.5):
            self.port, self.secure = 1926, True
        elif port_open(self.host, 1925, 1.5):
            self.port, self.secure = 1925, False
            try:
                data = self._session.get(self._url("system", api=1), timeout=self.timeout).json()
                features = data.get("featuring", {}).get("systemfeatures", {})
                if str(features.get("secured_transport", "false")).lower() == "true":
                    self.port, self.secure = 1926, True
            except Exception:
                pass
        else:
            raise DriverError("TV not reachable on 1925/1926")

    def _url(self, path, api=None):
        proto = "https" if self.secure else "http"
        return "%s://%s:%s/%s/%s" % (proto, self.host, self.port or 1925, api or self.api, path)

    def _auth(self):
        if self.secure and self.is_paired():
            return HTTPDigestAuth(self.secret("user"), self.secret("password"))
        return None

    def _req(self, method, path, body=None, auth=True, timeout=None):
        self._detect()
        try:
            resp = self._session.request(
                method,
                self._url(path),
                json=body,
                verify=False,
                auth=self._auth() if auth else None,
                timeout=timeout or self.timeout,
            )
        except requests.RequestException as exc:
            raise DriverError("Philips %s %s: %s" % (method, path, exc))
        if resp.status_code == 401:
            self.state["paired"] = False
            raise PairingRequired("TV rejected credentials - pairing required")
        if resp.status_code >= 400:
            raise DriverError("Philips %s %s -> HTTP %s" % (method, path, resp.status_code))
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            return {"raw": resp.text}

    def get(self, path):
        return self._req("GET", path)

    def post(self, path, body):
        return self._req("POST", path, body)

    # ---------------------------------------------------------------- pairing
    def pair_start(self):
        self._detect()
        if not self.secure:
            raise DriverError("This TV does not use pairing (API without authentication)")
        system = self._session.get(self._url("system"), timeout=self.timeout).json()
        device = {
            "device_name": "LoxBerry",
            "device_os": "Android",
            "app_id": "app.id",
            "app_name": "LoxBerry TV2Lox",
            "type": "native",
            "id": _secrets.token_hex(8),
        }
        data = {"access": {"scope": ["read", "write", "control"]}, "device": device}
        featuring = system.get("featuring")
        if featuring:
            data["access"]["featuring"] = featuring
        resp = self._session.post(self._url("pair/request"), json=data, timeout=self.timeout)
        result = resp.json()
        if result.get("error_id") != "SUCCESS":
            raise DriverError("Pairing request refused: %s" % result)
        self._pairing = {
            "device": device,
            "timestamp": result["timestamp"],
            "auth_key": result["auth_key"],
            "started": time.time(),
        }
        return {"status": "pin_required", "message": "Enter the PIN shown on the TV",
                "timeout": result.get("timeout", 60)}

    def pair_finish(self, pin):
        if not self._pairing:
            raise DriverError("Start pairing first")
        st = self._pairing
        pin = str(pin).strip()
        auth = {
            "auth_appId": "1",
            "pin": pin,
            "auth_timestamp": st["timestamp"],
            "auth_signature": hmac_signature(AUTH_SHARED_KEY, st["timestamp"], pin),
        }
        resp = self._session.post(
            self._url("pair/grant"),
            json={"auth": auth, "device": st["device"]},
            auth=HTTPDigestAuth(st["device"]["id"], st["auth_key"]),
            timeout=self.timeout,
        )
        try:
            result = resp.json()
        except ValueError:
            raise DriverError("Pairing failed: HTTP %s" % resp.status_code)
        if result.get("error_id") != "SUCCESS":
            raise DriverError("Pairing failed: %s" % result)
        self.save_secrets(user=st["device"]["id"], password=st["auth_key"])
        self.state["paired"] = True
        self._pairing = None
        return {"status": "paired"}

    # ---------------------------------------------------------------- polling
    def poll(self):
        st = {"online": False, "power": False, "paired": self.is_paired()}
        try:
            self._detect()
        except DriverError:
            return st
        try:
            ps = self.get("powerstate").get("powerstate", "")
            st["online"] = True
            st["powerstate"] = ps
            st["power"] = ps.lower() == "on"
        except PairingRequired as exc:
            st.update(online=True, paired=False, error=str(exc))
            return st
        except DriverError:
            # 1926 may still be open while the API is asleep
            return st
        if not st["power"]:
            return st
        try:
            vol = self.get("audio/volume")
            self._volume_max = int(vol.get("max", 60)) or 60
            self._volume_cur = int(vol.get("current", 0))
            self._muted = bool(vol.get("muted", False))
            st["volume"] = int(round(self._volume_cur * 100.0 / self._volume_max))
            st["volume_raw"] = self._volume_cur
            st["mute"] = self._muted
        except DriverError:
            pass
        try:
            st["ambilight"] = self.get("ambilight/power").get("power", "").lower() == "on"
        except DriverError:
            pass
        try:
            cur = self.get("activities/current")
            comp = cur.get("component", {})
            st["app"] = comp.get("packageName", "")
        except DriverError:
            pass
        return st

    # ---------------------------------------------------------------- commands
    def power_on(self):
        try:
            self.post("powerstate", {"powerstate": "On"})
            return True
        except PairingRequired:
            raise
        except DriverError:
            pass
        if self.mac:
            self.wol()
        deadline = time.time() + 20
        while time.time() < deadline:
            time.sleep(2)
            try:
                self.secure_reset()
                self.post("powerstate", {"powerstate": "On"})
                return True
            except PairingRequired:
                raise
            except DriverError:
                continue
        raise DriverError("TV did not wake up (enable 'Wake on WLAN/LAN' on the TV and set the MAC)")

    def secure_reset(self):
        if not self.cfg.get("port"):
            self.port = None
            self.secure = self.cfg.get("secure")

    def power_off(self):
        self.post("powerstate", {"powerstate": "Standby"})
        return True

    def cmd_key(self, value):
        if not value:
            raise DriverError("key needs a value, e.g. VolumeUp")
        match = next((k for k in KEYS if k.lower() == str(value).lower()), str(value))
        self.post("input/key", {"key": match})

    def cmd_volume_up(self, value=None):
        self.cmd_key("VolumeUp")

    def cmd_volume_down(self, value=None):
        self.cmd_key("VolumeDown")

    def cmd_channel_up(self, value=None):
        self.cmd_key("ChannelStepUp")

    def cmd_channel_down(self, value=None):
        self.cmd_key("ChannelStepDown")

    def cmd_volume(self, value):
        vol = self.get("audio/volume")
        vmax = int(vol.get("max", 60)) or 60
        pct = max(0.0, min(100.0, float(value)))
        target = int(round(pct * vmax / 100.0))
        self.post("audio/volume", {"muted": False, "current": target})

    def cmd_mute(self, value):
        vol = self.get("audio/volume")
        target = parse_bool(value if value not in (None, "") else "toggle", bool(vol.get("muted")))
        self.post("audio/volume", {"muted": target, "current": int(vol.get("current", 0))})

    def _applications(self):
        if time.time() - self._apps_ts > 3600 or not self._apps:
            data = self.get("applications")
            self._apps = {a.get("label", ""): a for a in data.get("applications", [])}
            self._apps_ts = time.time()
        return self._apps

    def list_apps(self):
        return sorted(k for k in self._applications().keys() if k)

    def cmd_app(self, value):
        apps = self._applications()
        name = str(value).lower()
        app = next((a for label, a in apps.items() if label.lower() == name), None)
        if app is None:
            app = next((a for label, a in apps.items() if name in label.lower()), None)
        if app is None:
            raise DriverError("App '%s' not found. Available: %s" % (value, ", ".join(self.list_apps())))
        self.post("activities/launch", {"intent": app["intent"]})

    def cmd_ambilight(self, value):
        current = self.state.get("ambilight")
        target = parse_bool(value if value not in (None, "") else "toggle", current)
        self.post("ambilight/power", {"power": "On" if target else "Off"})

    def cmd_ambilight_style(self, value):
        """value: STYLE[:SETTING], e.g. FOLLOW_VIDEO:STANDARD, FOLLOW_AUDIO:ENERGY_ADAPTIVE_BRIGHTNESS."""
        style, _, setting = str(value).partition(":")
        body = {"styleName": style.upper(), "isExpert": False}
        if setting:
            body["menuSetting"] = setting.upper()
        self.post("ambilight/currentconfiguration", body)

    def cmd_ambilight_color(self, value):
        r, g, b = parse_rgb(value)
        if (r, g, b) == (0, 0, 0):
            return self.cmd_ambilight("off")
        h, s, v = rgb_to_hsv255(r, g, b)
        self.post("ambilight/power", {"power": "On"})
        self.post(
            "ambilight/currentconfiguration",
            {
                "styleName": "FOLLOW_COLOR",
                "isExpert": True,
                "algorithm": "MANUAL_HUE",
                "colorSettings": {
                    "color": {"hue": h, "saturation": s, "brightness": v},
                    "colorDelta": {"hue": 0, "saturation": 0, "brightness": 0},
                    "speed": 255,
                },
            },
        )
