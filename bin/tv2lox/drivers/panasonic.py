"""Panasonic VIERA TVs (SOAP on port 55000, with 2018+ AES encryption + PIN pairing)."""
import logging
import time

from .base import DriverError, PairingRequired, TVDriver, parse_bool, port_open

LOG = logging.getLogger("tv2lox")

try:
    from panasonic_viera import RemoteControl, EncryptionRequired, SOAPError
    from panasonic_viera.constants import TV_TYPE_ENCRYPTED
except Exception:  # pragma: no cover - library missing
    RemoteControl = None
    TV_TYPE_ENCRYPTED = 1

    class EncryptionRequired(Exception):
        pass

    class SOAPError(Exception):
        pass


PORT = 55000

KEY_ALIASES = {
    "power": "NRC_POWER-ONOFF",
    "volup": "NRC_VOLUP-ONOFF",
    "voldown": "NRC_VOLDOWN-ONOFF",
    "mute": "NRC_MUTE-ONOFF",
    "chup": "NRC_CH_UP-ONOFF",
    "chdown": "NRC_CH_DOWN-ONOFF",
    "up": "NRC_UP-ONOFF",
    "down": "NRC_DOWN-ONOFF",
    "left": "NRC_LEFT-ONOFF",
    "right": "NRC_RIGHT-ONOFF",
    "ok": "NRC_ENTER-ONOFF",
    "enter": "NRC_ENTER-ONOFF",
    "back": "NRC_RETURN-ONOFF",
    "return": "NRC_RETURN-ONOFF",
    "exit": "NRC_CANCEL-ONOFF",
    "home": "NRC_HOME-ONOFF",
    "menu": "NRC_MENU-ONOFF",
    "apps": "NRC_APPS-ONOFF",
    "netflix": "NRC_NETFLIX-ONOFF",
    "info": "NRC_INFO-ONOFF",
    "guide": "NRC_EPG-ONOFF",
    "play": "NRC_PLAY-ONOFF",
    "pause": "NRC_PAUSE-ONOFF",
    "stop": "NRC_STOP-ONOFF",
    "red": "NRC_RED-ONOFF",
    "green": "NRC_GREEN-ONOFF",
    "yellow": "NRC_YELLOW-ONOFF",
    "blue": "NRC_BLUE-ONOFF",
    "tv": "NRC_TV-ONOFF",
    "input": "NRC_CHG_INPUT-ONOFF",
    "hdmi1": "NRC_HDMI1-ONOFF",
    "hdmi2": "NRC_HDMI2-ONOFF",
    "hdmi3": "NRC_HDMI3-ONOFF",
    "hdmi4": "NRC_HDMI4-ONOFF",
}
for _d in range(10):
    KEY_ALIASES[str(_d)] = "NRC_D%d-ONOFF" % _d


def normalize_key(value):
    v = str(value).strip()
    if v.upper().startswith("NRC_"):
        return v.upper() if v.upper().endswith("-ONOFF") else v.upper() + "-ONOFF"
    alias = KEY_ALIASES.get(v.lower().replace("_", "").replace(" ", ""))
    if alias:
        return alias
    return "NRC_%s-ONOFF" % v.upper()


class PanasonicTV(TVDriver):
    brand = "panasonic"
    commands = (
        "power", "on", "off", "wol", "volume", "volume_up", "volume_down", "mute", "key",
        "input", "app", "channel_up", "channel_down",
    )

    def __init__(self, cfg, store_secret):
        super().__init__(cfg, store_secret)
        self.port = int(cfg.get("port", PORT))
        self._rc = None
        self._pair_rc = None
        self._encrypted = cfg.get("encrypted")
        self._apps = {}

    # ----------------------------------------------------------- connection
    def is_paired(self):
        if self.cfg.get("encrypted") is False:
            return True
        if self.cfg.get("encrypted") is None:
            return bool(self.secret("app_id"))
        return bool(self.secret("app_id") and self.secret("enc_key"))

    def _remote(self, fresh=False):
        if RemoteControl is None:
            raise DriverError("python package panasonic-viera is not installed")
        if self._rc is not None and not fresh:
            return self._rc
        app_id, key = self.secret("app_id"), self.secret("enc_key")
        try:
            if app_id and key:
                rc = RemoteControl(self.host, self.port, app_id=app_id, encryption_key=key)
                self._encrypted = True
            else:
                rc = RemoteControl(self.host, self.port)
                self._encrypted = rc.type == TV_TYPE_ENCRYPTED
                if self.cfg.get("encrypted") != self._encrypted:
                    self.cfg["encrypted"] = self._encrypted
                    self._store_secret(self.cfg)
                if self._encrypted:
                    self.state["paired"] = False
        except Exception as exc:
            self._rc = None
            raise DriverError("Panasonic connect failed: %s" % exc)
        self._rc = rc
        return rc

    def _call(self, fn, *args, encrypted_cmd=True):
        """Run a RemoteControl method; renew the encrypted session once on failure."""
        for attempt in (0, 1):
            rc = self._remote(fresh=attempt == 1)
            try:
                return getattr(rc, fn)(*args)
            except EncryptionRequired:
                raise PairingRequired("TV uses encryption - pair it with the PIN first")
            except SOAPError as exc:
                raise DriverError("Panasonic: %s" % exc)
            except Exception as exc:  # HTTPError/URLError/timeouts
                if attempt == 1 or not (encrypted_cmd and self._encrypted):
                    raise DriverError("Panasonic %s failed: %s" % (fn, exc))
                LOG.debug("Panasonic %s failed (%s) - renewing session", fn, exc)
        return None

    # ----------------------------------------------------------- pairing
    def pair_start(self):
        if RemoteControl is None:
            raise DriverError("python package panasonic-viera is not installed")
        try:
            rc = RemoteControl(self.host, self.port)
            if rc.type != TV_TYPE_ENCRYPTED:
                self.cfg["encrypted"] = False
                self._store_secret(self.cfg)
                return {"status": "paired", "message": "This TV does not need pairing"}
            rc.request_pin_code(name=self.cfg.get("pair_name", "LoxBerry"))
        except Exception as exc:
            raise DriverError("PIN request failed (TV must be ON): %s" % exc)
        self._pair_rc = rc
        return {"status": "pin_required", "message": "Enter the 4-digit PIN shown on the TV"}

    def pair_finish(self, pin):
        if self._pair_rc is None:
            raise DriverError("Start pairing first")
        try:
            self._pair_rc.authorize_pin_code(pincode=str(pin).strip())
        except Exception as exc:
            raise DriverError("PIN rejected: %s" % exc)
        self.cfg["encrypted"] = True
        self.save_secrets(app_id=self._pair_rc.app_id, enc_key=self._pair_rc.enc_key)
        self._pair_rc = None
        self._rc = None
        self.state["paired"] = True
        return {"status": "paired"}

    # ----------------------------------------------------------- polling
    def poll(self):
        st = {"online": False, "power": False, "paired": self.is_paired()}
        if not port_open(self.host, self.port, 1.5):
            self._rc = None
            return st
        st["online"] = True
        try:
            st["volume"] = int(self._call("get_volume", encrypted_cmd=False))
            st["mute"] = bool(self._call("get_mute", encrypted_cmd=False))
            st["power"] = True
        except PairingRequired as exc:
            st["paired"] = False
            st["error"] = str(exc)
        except DriverError as exc:
            # Port open but renderer not answering -> TV in network standby
            LOG.debug("Panasonic poll: %s", exc)
            self._rc = None
        if self._encrypted and not self.is_paired():
            st["paired"] = False
        return st

    # ----------------------------------------------------------- commands
    def _key(self, key):
        self._call("send_key", normalize_key(key))

    def power_on(self):
        if self.state.get("online") and self.state.get("power"):
            return True
        if not port_open(self.host, self.port, 1.5):
            self.wol()
            deadline = time.time() + 25
            while time.time() < deadline and not port_open(self.host, self.port, 1.5):
                time.sleep(1)
            if not port_open(self.host, self.port, 1.5):
                raise DriverError("TV did not wake up (check MAC, 'Networked Standby' / 'Power on by apps')")
            time.sleep(1)
            st = self.poll()
            if st.get("power"):
                return True
        self._key("power")
        return True

    def power_off(self):
        if not port_open(self.host, self.port, 1.5):
            return True
        self._key("power")
        return True

    def cmd_key(self, value):
        if not value:
            raise DriverError("key needs a value, e.g. NRC_HDMI1-ONOFF or hdmi1")
        self._key(value)

    def cmd_volume(self, value):
        self._call("set_volume", int(round(max(0, min(100, float(value))))), encrypted_cmd=False)

    def cmd_volume_up(self, value=None):
        self._key("volup")

    def cmd_volume_down(self, value=None):
        self._key("voldown")

    def cmd_channel_up(self, value=None):
        self._key("chup")

    def cmd_channel_down(self, value=None):
        self._key("chdown")

    def cmd_mute(self, value):
        current = self.state.get("mute")
        target = parse_bool(value if value not in (None, "") else "toggle", current)
        self._call("set_mute", target, encrypted_cmd=False)

    def cmd_input(self, value):
        v = str(value).strip().lower().replace(" ", "")
        if v in ("tv", "dvb", "antenna"):
            return self._key("tv")
        if v.startswith("hdmi") and v[4:].isdigit():
            return self._key("hdmi" + v[4:])
        if v.isdigit():
            return self._key("hdmi" + v)
        raise DriverError("input must be hdmi1..hdmi4 or tv")

    def _load_apps(self):
        """X_GetAppList, parsed here (the library breaks on non-encrypted byte responses)."""
        import re as _re
        from panasonic_viera.constants import URL_CONTROL_NRC, URN_REMOTE_CONTROL

        res = self._call("soap_request", URL_CONTROL_NRC, URN_REMOTE_CONTROL, "X_GetAppList", None)
        if isinstance(res, bytes):
            res = res.decode("utf-8", "replace")
        apps = {}
        for chunk in res.split("vc_app")[1:]:
            m = _re.search(r"product_id=(\d+)&apos;(.*?)&apos;", chunk)
            if m:
                apps[m.group(2)] = m.group(1)
        self._apps = apps
        return apps

    def list_apps(self):
        if not self._apps:
            self._load_apps()
        return sorted(self._apps.keys())

    def cmd_app(self, value):
        v = str(value).strip()
        if len(v) == 16 and v.isdigit():
            return self._call("launch_app", v)
        if not self._apps:
            self._load_apps()
        app = next((pid for name, pid in self._apps.items() if name.lower() == v.lower()), None)
        if app is None:
            app = next((pid for name, pid in self._apps.items() if v.lower() in name.lower()), None)
        if app is None:
            raise DriverError("App '%s' not found. Available: %s" % (v, ", ".join(sorted(self._apps))))
        self._call("launch_app", app)
