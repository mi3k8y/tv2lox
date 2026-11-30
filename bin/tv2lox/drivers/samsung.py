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

    #: consecutive failed status queries before the TV is reported offline / art state is dropped
    FAIL_LIMIT = 3

    def __init__(self, cfg, store_secret):
        super().__init__(cfg, store_secret)
        self.ws_port = int(cfg.get("port", 8002))
        self.rest_port = int(cfg.get("rest_port", 8001))
        self.upnp_url = cfg.get(
            "upnp_url", "http://%s:9197/upnp/control/RenderingControl1" % self.host
        )
        self._ws = None
        self._ws_last_io = 0.0
        # TVs silently drop idle remote-control sockets; reopen before use after this many seconds
        self.ws_idle_reconnect = float(cfg.get("ws_idle_reconnect", 30))
        self._lock = threading.RLock()
        self._apps = {}
        self._http = http_session()
        # --- The Frame / Art Mode
        self._art = None
        self._art_lock = threading.RLock()
        self._art_last_io = 0.0
        self._frame = cfg.get("frame")  # None = autodetect from REST FrameTVSupport
        # The Frame answers slowly on the art channel -> generous websocket timeout
        self.art_timeout = float(cfg.get("art_timeout", 15))
        self.keepalive = float(cfg.get("art_keepalive", 20))
        # art/off: "off" = full power-off (long press, only screen-off state Samsung offers),
        #          "tv"  = leave Art Mode to the normal TV picture (short press equivalent)
        self.art_off_mode = str(cfg.get("frame_art_off", "off")).lower()
        self.hold_seconds = float(cfg.get("power_hold_seconds", 3.5))
        self.wake_timeout = float(cfg.get("wake_timeout", 20))
        self.retry_delay = float(cfg.get("art_retry_delay", 5))
        self._rest_fail = 0
        self._art_fail = 0
        self._stop = threading.Event()
        self._ka_thread = None

    def is_paired(self):
        # Port 8001 (old models) needs no token. 8002 needs the token obtained on first connect.
        return self.ws_port != 8002 or bool(self.secret("token"))

    # ------------------------------------------------------------ websocket
    def _remote(self):
        if SamsungTVWS is None:
            raise DriverError("python package samsungtvws is not installed")
        if self._ws is not None and time.time() - self._ws_last_io > self.ws_idle_reconnect:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None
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
                    self._ws_last_io = time.time()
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
        """One persistent art-channel connection (com.samsung.art-app), reused for every request."""
        from samsungtvws.art import SamsungTVArt

        if self._art is None:
            self._art = SamsungTVArt(
                self.host,
                token=self.secret("token"),
                port=self.ws_port,
                timeout=self.art_timeout,
                name=self.cfg.get("pair_name", "LoxBerry"),
            )
            self._start_keepalive()
        return self._art

    def _drop_art(self):
        try:
            if self._art is not None:
                self._art.close()
        except Exception:
            pass
        self._art = None

    def _art_call(self, fn, *args, retry=True):
        with self._art_lock:
            attempts = (0, 1) if retry else (0,)
            for attempt in attempts:
                try:
                    result = getattr(self._art_remote(), fn)(*args)
                    self._art_last_io = time.time()
                    return result
                except Exception as exc:
                    self._drop_art()  # a timed-out channel is unusable, reconnect next time
                    if attempt == attempts[-1]:
                        raise DriverError("Samsung Art Mode API %s failed: %s" % (fn, exc))
                    LOG.debug("Art API %s failed (%s), reconnecting", fn, exc)
        return None

    def _start_keepalive(self):
        if self.keepalive <= 0 or (self._ka_thread and self._ka_thread.is_alive()):
            return
        self._ka_thread = threading.Thread(target=self._keepalive_loop, name="art-keepalive", daemon=True)
        self._ka_thread.start()

    def _keepalive_loop(self):
        """Websocket ping on the idle art channel so the TV does not drop it between commands."""
        while not self._stop.wait(self.keepalive / 2.0):
            if self._art is None or time.time() - self._art_last_io < self.keepalive:
                continue
            if not self._art_lock.acquire(timeout=1):
                continue
            try:
                conn = getattr(self._art, "connection", None) if self._art else None
                if conn is not None:
                    conn.ping("tv2lox")
                    self._art_last_io = time.time()
            except Exception as exc:
                LOG.debug("Art keep-alive failed (%s) - channel will be reopened", exc)
                self._drop_art()
            finally:
                self._art_lock.release()

    def close(self):
        self._stop.set()
        self._drop_art()

    def get_artmode(self):
        return str(self._art_call("get_artmode")).lower() == "on"

    def set_artmode(self, on):
        self._art_call("set_artmode", "on" if on else "off")

    def hold_power(self):
        """Long press = full power off on The Frame (Samsung: hold Power ~3 s). Never uses the Art API."""
        self._drop_art()
        with self._lock:
            for attempt in (0, 1):
                try:
                    self._remote().hold_key("KEY_POWER", self.hold_seconds)
                    self._ws_last_io = time.time()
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

    # -- reachability / wake-up
    def _rest_state(self):
        """PowerState from REST ('on'/'standby') or None when the TV does not answer."""
        try:
            return str(self.device_info().get("device", {}).get("PowerState", "on")).lower()
        except Exception:
            return None

    def _reachable(self):
        return port_open(self.host, self.ws_port, 1.5) and self._rest_state() is not None

    def wake(self):
        """Wake-on-LAN and wait (max wake_timeout) until the websocket port and REST answer."""
        if self._reachable():
            return True
        LOG.info("[%s] TV not reachable - sending Wake-on-LAN", self.cfg.get("id"))
        self.wol()
        deadline = time.time() + self.wake_timeout
        while time.time() < deadline:
            time.sleep(1)
            if self._reachable():
                time.sleep(float(self.cfg.get("wake_settle", 2)))  # services start after the port
                return True
            if int(deadline - time.time()) % 5 == 0:
                self.wol()  # repeat the magic packet, the NIC may miss the first one
        raise DriverError("TV did not wake up within %ds (check MAC, 'Power On with Mobile')" % self.wake_timeout)

    def _wait_power_on(self, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._rest_state() == "on":
                return True
            time.sleep(1)
        return False

    def _art_on_once(self):
        self.wake()
        state = self._rest_state()
        if state != "on":
            # Screen off but network alive: try the Art API first, then a short Power press.
            try:
                self.set_artmode(True)
            except DriverError as exc:
                LOG.debug("set_artmode from standby failed: %s", exc)
            if not self._wait_power_on(6):
                self._key("KEY_POWER")
                if not self._wait_power_on(10):
                    raise DriverError("TV stays in standby after Power")
        if not self.get_artmode():
            self.set_artmode(True)
            time.sleep(1)
            if not self.get_artmode():
                raise DriverError("TV did not enter Art Mode")
        return True

    def art_on(self):
        try:
            return self._art_on_once()
        except DriverError as exc:
            LOG.warning("[%s] art on failed (%s) - retrying in %ss", self.cfg.get("id"), exc, self.retry_delay)
            time.sleep(self.retry_delay)
            return self._art_on_once()

    def art_off(self):
        state = self._rest_state()
        if state is None or state == "standby":
            return True  # already dark
        if self.art_off_mode == "tv":
            if self.state.get("artmode"):
                self.set_artmode(False)
            return True
        # "off": the only dark state on The Frame is the full power-off (long press)
        return self.hold_power()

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
        prev = dict(self.state)
        st = {"online": False, "power": False, "paired": self.is_paired()}
        try:
            info = self.device_info()
            self._rest_fail = 0
        except Exception as exc:
            self._rest_fail += 1
            if prev.get("online") and self._rest_fail < self.FAIL_LIMIT:
                LOG.debug("Samsung REST failed %d/%d (%s) - keeping last state", self._rest_fail, self.FAIL_LIMIT, exc)
                prev["stale"] = self._rest_fail
                return prev
            self._ws = None
            self._drop_art()
            if self._frame:
                st.update(frame=True, artmode=False, mode="off", mode_num=0)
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
            artmode = False
            if st["power"]:
                try:
                    artmode = self.get_artmode()
                    self._art_fail = 0
                except DriverError as exc:
                    self._art_fail += 1
                    artmode = bool(prev.get("artmode"))
                    if self._art_fail >= self.FAIL_LIMIT:
                        st["error"] = "Art Mode status unavailable: %s" % exc
                    LOG.debug("Samsung art status failed %d/%d: %s", self._art_fail, self.FAIL_LIMIT, exc)
            st["artmode"] = artmode
            if artmode:
                st["power"] = False  # screen shows art, TV content is off
            st["mode"] = "art" if artmode else ("on" if st["power"] else "off")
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
        """Normal TV picture: from Art Mode, network standby or deep sleep (Wake-on-LAN)."""
        if self._frame:
            self.wake()
            state = self._rest_state()
            if state != "on":
                self._key("KEY_POWER")
                if not self._wait_power_on(10):
                    raise DriverError("TV stays in standby after Power")
            try:
                if self.get_artmode():
                    self.set_artmode(False)
            except DriverError:
                if self.state.get("artmode"):
                    self._key("KEY_POWER")  # short press toggles Art -> TV
            return True
        st = self.poll()
        if st.get("power"):
            return True
        if st.get("online"):  # network standby (2019+): KEY_POWER wakes it
            self._key("KEY_POWER")
            return True
        self.wol()
        deadline = time.time() + self.wake_timeout
        while time.time() < deadline:
            time.sleep(1.5)
            if port_open(self.host, self.rest_port, 1):
                return True
        raise DriverError("TV did not wake up (enable 'Power On with Mobile'/WoL and set the MAC)")

    def power_off(self):
        """Full power-off. On The Frame a long press - no Art API call (it times out on a dozing TV)."""
        state = self._rest_state()
        if state is None:
            return True  # already off / unreachable
        if self._frame:
            return self.hold_power()
        if state == "on":
            self._key("KEY_POWER")
        return True

    def cmd_art(self, value):
        """The Frame Art Mode: on = wake if needed and show art; off = see frame_art_off."""
        if not self._frame:
            raise DriverError("This Samsung is not a Frame TV (no Art Mode)")
        target = parse_bool(value if value not in (None, "") else "toggle", self.state.get("artmode"))
        return self.art_on() if target else self.art_off()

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
