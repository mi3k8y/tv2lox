"""Common driver interface for all TV brands."""
import logging
import socket
import time

LOG = logging.getLogger("tv2lox")


def http_session():
    """requests session that ignores proxy / CA env variables (TVs are local, self-signed)."""
    import requests

    sess = requests.Session()
    sess.trust_env = False
    sess.verify = False
    return sess


class DriverError(Exception):
    """Raised when a command cannot be executed."""


class PairingRequired(DriverError):
    """Raised when the TV needs pairing before it can be used."""


def port_open(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def send_wol(mac, broadcast="255.255.255.255", port=9, host=None):
    """Send a Wake-on-LAN magic packet (broadcast + optional unicast to the TV's last IP)."""
    if not mac:
        raise DriverError("MAC address not configured - Wake-on-LAN impossible")
    clean = mac.replace(":", "").replace("-", "").replace(".", "").strip()
    if len(clean) != 12:
        raise DriverError("Invalid MAC address: %s" % mac)
    payload = bytes.fromhex("FF" * 6 + clean * 16)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        targets = {broadcast, "255.255.255.255"}
        if host:
            targets.add(host)
        ports = {int(port), 9} if int(port) in (7, 9) else {int(port)}
        for target in targets:
            for p in ports:
                try:
                    sock.sendto(payload, (target, p))
                except OSError as exc:
                    LOG.debug("WOL to %s:%s failed: %s", target, p, exc)
    return True


def parse_bool(value, current=None):
    """Interpret on/off/toggle style values. Returns True/False."""
    if isinstance(value, bool):
        return value
    v = str(value).strip().lower()
    if v in ("1", "on", "true", "yes", "an", "zap", "zapnout"):
        return True
    if v in ("0", "off", "false", "no", "aus", "vyp", "vypnout"):
        return False
    if v in ("toggle", "", "none", "t"):
        if current is None:
            raise DriverError("Toggle impossible - current state unknown")
        return not current
    raise DriverError("Invalid on/off value: %s" % value)


def parse_rgb(value):
    """Accept '#ff8800', 'ff8800', '255,136,0' or a Loxone RGB value (BBBGGGRRR, 0-100 %)."""
    v = str(value).strip().lstrip("#")
    if "," in v:
        parts = [int(float(x)) for x in v.split(",")]
        if len(parts) != 3:
            raise DriverError("RGB needs three values")
        return tuple(max(0, min(255, p)) for p in parts)
    if len(v) == 6 and all(c in "0123456789abcdefABCDEF" for c in v):
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    if v.isdigit():
        # Loxone colour picker output: BBBGGGRRR with each channel 0-100 %
        n = int(v)
        r = n % 1000
        g = (n // 1000) % 1000
        b = (n // 1000000) % 1000
        return tuple(int(round(min(100, c) * 2.55)) for c in (r, g, b))
    raise DriverError("Invalid colour: %s" % value)


class TVDriver:
    """Base class. Each driver implements poll() and the command handlers."""

    brand = "generic"
    #: commands supported by this driver (shown in UI / Loxone template)
    commands = ()

    def __init__(self, cfg, store_secret):
        self.cfg = cfg
        self.host = cfg["host"]
        self.mac = cfg.get("mac", "")
        self._store_secret = store_secret  # callback(dict) to persist pairing data
        self.state = {"online": False, "power": False}
        self.last_error = ""
        self._last_power_cmd = 0.0

    # ------------------------------------------------------------------ helpers
    def is_paired(self):
        return True

    def secret(self, key, default=None):
        return self.cfg.get("secrets", {}).get(key, default)

    def save_secrets(self, **values):
        secrets = dict(self.cfg.get("secrets", {}))
        secrets.update(values)
        self.cfg["secrets"] = secrets
        self._store_secret(self.cfg)

    def available_commands(self):
        return list(self.commands)

    def close(self):
        """Release background resources (connections, threads) when the TV is rebuilt."""

    def wol(self):
        return send_wol(self.mac, self.cfg.get("broadcast", "255.255.255.255"),
                        int(self.cfg.get("wol_port", 9)), self.host)

    # ------------------------------------------------------------------ API
    def poll(self):
        """Return a dict with at least online/power. Must not raise."""
        raise NotImplementedError

    def pair_start(self):
        raise DriverError("Pairing not needed for this TV")

    def pair_finish(self, pin):
        raise DriverError("Pairing not needed for this TV")

    def execute(self, command, value=None):
        command = command.lower().replace("-", "_")
        handler = getattr(self, "cmd_" + command, None)
        if handler is None:
            raise DriverError("Unknown command '%s' for %s" % (command, self.brand))
        result = handler(value)
        return result if result is not None else True

    # Shared power logic -------------------------------------------------
    def cmd_power(self, value):
        current = self.state.get("power") if self.state.get("online") else False
        target = parse_bool(value if value not in (None, "") else "toggle", current)
        self._last_power_cmd = time.time()
        if target:
            return self.power_on()
        return self.power_off()

    def cmd_on(self, value=None):
        return self.cmd_power("on")

    def cmd_off(self, value=None):
        return self.cmd_power("off")

    def cmd_wol(self, value=None):
        return self.wol()

    def power_on(self):
        raise NotImplementedError

    def power_off(self):
        raise NotImplementedError
