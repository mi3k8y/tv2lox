"""Samsung Tizen TVs (2016+): WebSocket remote (8001/8002 + token), REST status, UPnP volume."""
import logging
import threading
import time

from . import upnp
from .base import DriverError, TVDriver, http_session, parse_bool, port_open

LOG = logging.getLogger("tv2lox")

try:
    from samsungtvws import SamsungTVWS
except Exception:  # pragma: no cover
    SamsungTVWS = None


def normalize_key(value):
    v = str(value).strip().upper().replace(" ", "_")
    return v if v.startswith("KEY_") else "KEY_" + v


class SamsungTV(TVDriver):
    brand = "samsung"
    commands = (
        "power", "on", "off", "wol", "volume", "volume_up", "volume_down", "mute", "key",
        "input", "app", "channel_up", "channel_down", "art",
    )

    def __init__(self, cfg, store_secret):
        super().__init__(cfg, store_secret)
        self.ws_port = int(cfg.get("port", 8002))
        self.rest_port = int(cfg.get("rest_port", 8001))
        self.upnp_url = cfg.get(
            "upnp_url", "http://%s:9197/upnp/control/RenderingControl1" % self.host
        )
        self._ws = None
        self._lock = threading.Lock()
        self._apps = {}
        self._http = http_session()
        self._art = None
        self._frame = cfg.get("frame")  # None = autodetect from REST FrameTVSupport
        # What "power off" does on The Frame: "off" = full power off (long press), "art" = Art Mode
        self.frame_off = str(cfg.get("frame_off_mode", "off")).lower()
        self.hold_seconds = float(cfg.get("power_hold_seconds", 3.5))

    def is_paired(self):
        # Port 8001 (old models) needs no token. 8002 needs the token obtained on first connect.
        return self.ws_port != 8002 or bool(self.secret("token"))

    # ------------------------------------------------------------ websocket
    def _remote(self):
        if SamsungTVWS is None:
            raise DriverError("python package samsungtvws is not installed")
        if self._ws is None:
            self._ws = SamsungTVWS(
                self.host,
                token=self.secret("token"),
                port=self.ws_port,
                timeout=float(self.cfg.get("timeout", 8)),
                key_press_delay=0.2,
                name=self.cfg.get("pair_name", "LoxBerry"),
            )
        return self._ws

    def _store_token(self):
        token = getattr(self._ws, "token", None)
        if token and token != self.secret("token"):
            self.save_secrets(token=token)
            self.state["paired"] = True

    def _ws_call(self, fn, *args):
        with self._lock:
            for attempt in (0, 1):
                try:
                    remote = self._remote()
                    result = getattr(remote, fn)(*args)
                    self._store_token()
                    return result
                except Exception as exc:
                    try:
                        if self._ws:
                            self._ws.close()
                    except Exception:
                        pass
                    self._ws = None
                    if attempt == 1:
                        name = type(exc).__name__
                        if "Unauthorized" in name:
                            raise DriverError("TV refused the connection - allow 'LoxBerry' on the TV (Settings > General > External Device Manager > Device Connection Manager)")
                        raise DriverError("Samsung %s failed: %s" % (fn, exc))
        return None

    def _key(self, key):
        self._ws_call("send_key", normalize_key(key))

    # ------------------------------------------------------------ The Frame / Art Mode
    def is_frame(self):
        return bool(self._frame)

    def available_commands(self):
        cmds = [c for c in self.commands if c != "art"]
        if self._frame:
            cmds += ["art", "power_hold"]
        return cmds

    def _art_remote(self):
        from samsungtvws.art import SamsungTVArt

        if self._art is None:
            self._art = SamsungTVArt(
                self.host,
                token=self.secret("token"),
                port=self.ws_port,
                timeout=float(self.cfg.get("art_timeout", 5)),
                name=self.cfg.get("pair_name", "LoxBerry"),
            )
        return self._art

    def _art_call(self, fn, *args):
        with self._lock:
            for attempt in (0, 1):
                try:
                    return getattr(self._art_remote(), fn)(*args)
                except Exception as exc:
                    try:
                        if self._art:
                            self._art.close()
                    except Exception:
                        pass
                    self._art = None
                    if attempt == 1:
                        raise DriverError("Samsung Art Mode API %s failed: %s" % (fn, exc))
        return None

    def get_artmode(self):
        return str(self._art_call("get_artmode")).lower() == "on"

    def set_artmode(self, on):
        self._art_call("set_artmode", "on" if on else "off")

    def hold_power(self):
        """Long press = full power off on The Frame (Samsung: hold Power ~3 s)."""
        with self._lock:
            for attempt in (0, 1):
                try:
                    self._remote().hold_key("KEY_POWER", self.hold_seconds)
                    self._store_token()
                    return True
                except Exception as exc:
                    try:
                        if self._ws:
                            self._ws.close()
                    except Exception:
                        pass
                    self._ws = None
                    if attempt == 1:
                        raise DriverError("Samsung hold KEY_POWER failed: %s" % exc)
        return True

    # ------------------------------------------------------------ pairing
    def pair_start(self):
        """Opening the websocket makes the TV show an 'Allow' prompt; the token comes back on accept."""
        with self._lock:
            try:
                if self._ws:
                    self._ws.close()
            except Exception:
                pass
            self._ws = None
            remote = self._remote()
            remote.timeout = 35
            try:
                remote.open()
            except Exception as exc:
                self._ws = None
                raise DriverError("Pairing failed - accept the prompt on the TV within 30 s: %s" % exc)
            remote.timeout = float(self.cfg.get("timeout", 8))
            self._store_token()
        if self.ws_port == 8002 and not self.secret("token"):
            raise DriverError("TV accepted the connection but sent no token")
        return {"status": "paired", "message": "Connection allowed on the TV"}

    def pair_finish(self, pin):
        return self.pair_start()

    # ------------------------------------------------------------ polling
    def device_info(self):
        resp = self._http.get("http://%s:%s/api/v2/" % (self.host, self.rest_port), timeout=3)
        resp.raise_for_status()
        return resp.json()

    def poll(self):
        st = {"online": False, "power": False, "paired": self.is_paired()}
        try:
            info = self.device_info()
        except Exception:
            self._ws = None
            return st
        st["online"] = True
        device = info.get("device", {})
        if self._frame is None:
            self._frame = str(device.get("FrameTVSupport", "false")).lower() == "true"
        power_state = str(device.get("PowerState", "on")).lower()
        st["powerstate"] = power_state
        st["power"] = power_state == "on"
        if self._frame:
            st["frame"] = True
            st["artmode"] = False
            if st["power"]:
                try:
                    st["artmode"] = self.get_artmode()
                except DriverError as exc:
                    LOG.debug("Samsung art status: %s", exc)
                    st["artmode"] = bool(self.state.get("artmode"))
            if st["artmode"]:
                st["power"] = False  # screen shows art, TV content is off
            st["mode"] = "art" if st["artmode"] else ("on" if st["power"] else "off")
            st["mode_num"] = {"off": 0, "art": 1, "on": 2}[st["mode"]]
        if st["power"]:
            try:
                st["volume"] = upnp.get_volume(self.upnp_url)
                st["mute"] = upnp.get_mute(self.upnp_url)
            except Exception as exc:
                LOG.debug("Samsung UPnP: %s", exc)
        return st

    # ------------------------------------------------------------ commands
    def power_on(self):
        st = self.poll()
        if st.get("power"):
            return True
        if st.get("artmode"):  # The Frame showing art -> leave Art Mode = TV content
            try:
                self.set_artmode(False)
            except DriverError:
                self._key("KEY_POWER")  # short press toggles Art -> TV
            return True
        if st.get("online"):  # network standby (2019+): KEY_POWER wakes it
            self._key("KEY_POWER")
            return True
        self.wol()
        deadline = time.time() + 20
        while time.time() < deadline:
            time.sleep(1.5)
            if port_open(self.host, self.rest_port, 1):
                return True
        raise DriverError("TV did not wake up (enable 'Power On with Mobile'/WoL and set the MAC)")

    def power_off(self):
        st = self.poll()
        if not self._frame:
            if st.get("power"):
                self._key("KEY_POWER")
            return True
        # The Frame: short press only toggles TV <-> Art Mode
        if self.frame_off == "art":
            if st.get("power"):
                self.cmd_art("on")
            return True
        if st.get("power") or st.get("artmode"):
            self.hold_power()
        return True

    def cmd_art(self, value):
        """The Frame Art Mode on/off/toggle (Art API, fallback short KEY_POWER)."""
        st = self.state
        if not self._frame:
            raise DriverError("This Samsung is not a Frame TV (no Art Mode)")
        target = parse_bool(value if value not in (None, "") else "toggle", st.get("artmode"))
        if not st.get("online"):
            raise DriverError("TV is off - switch it on first")
        try:
            self.set_artmode(target)
        except DriverError:
            if bool(st.get("artmode")) != target and (st.get("power") or st.get("artmode")):
                self._key("KEY_POWER")
            else:
                raise
        return True

    def cmd_power_hold(self, value=None):
        return self.hold_power()

    def cmd_key(self, value):
        if not value:
            raise DriverError("key needs a value, e.g. KEY_HOME")
        self._key(value)

    def cmd_volume(self, value):
        try:
            upnp.set_volume(self.upnp_url, max(0, min(100, int(round(float(value))))))
        except Exception as exc:
            raise DriverError("Samsung absolute volume (UPnP) failed: %s" % exc)

    def cmd_volume_up(self, value=None):
        self._key("KEY_VOLUP")

    def cmd_volume_down(self, value=None):
        self._key("KEY_VOLDOWN")

    def cmd_channel_up(self, value=None):
        self._key("KEY_CHUP")

    def cmd_channel_down(self, value=None):
        self._key("KEY_CHDOWN")

    def cmd_mute(self, value):
        if value in (None, "", "toggle"):
            return self._key("KEY_MUTE")
        try:
            upnp.set_mute(self.upnp_url, parse_bool(value))
        except Exception:
            current = self.state.get("mute")
            if current is None or current != parse_bool(value):
                self._key("KEY_MUTE")

    def cmd_input(self, value):
        v = str(value).strip().lower().replace(" ", "")
        if v in ("tv", "dtv"):
            return self._key("KEY_TV")
        if v.startswith("hdmi") and v[4:].isdigit():
            return self._key("KEY_HDMI" + v[4:])
        if v.isdigit():
            return self._key("KEY_HDMI" + v)
        if v == "source":
            return self._key("KEY_SOURCE")
        raise DriverError("input must be hdmi1..hdmi4, tv or source")

    def list_apps(self):
        apps = self._ws_call("app_list") or []
        self._apps = {a.get("name", ""): a.get("appId") for a in apps}
        return sorted(self._apps)

    def cmd_app(self, value):
        v = str(value).strip()
        if not self._apps:
            try:
                self.list_apps()
            except DriverError:
                pass
        app_id = next((i for n, i in self._apps.items() if n.lower() == v.lower()), None)
        if app_id is None:
            app_id = next((i for n, i in self._apps.items() if v.lower() in n.lower()), v)
        self._ws_call("run_app", app_id)
