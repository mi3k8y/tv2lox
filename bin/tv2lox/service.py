"""TV2Lox service: polls TVs, bridges to MQTT and serves a small HTTP API for Loxone."""
import copy
import json
import logging
import os
import queue
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from urllib.parse import parse_qs, unquote, urlparse

from . import commands as cmdref, discovery, loxone
from .drivers import BRANDS, DriverError, PairingRequired, create_driver

LOG = logging.getLogger("tv2lox")
VERSION = "0.5.3"

DEFAULT_CONFIG = {
    "http_port": 8077,
    "http_bind": "0.0.0.0",
    "api_key": "",
    "poll_interval": 10,
    "loglevel": "INFO",
    "mqtt": {"enabled": True, "host": "", "port": 1883, "user": "", "password": "", "topic": "tv2lox"},
    "tvs": [],
}

ID_RE = re.compile(r"^[a-z0-9_]{1,32}$")
#: commands whose answer the caller needs, so they always run in the request itself
SYNC_COMMANDS = ("pair", "pair_start", "pair_finish", "pin", "apps")
TRUE_WORDS = ("1", "true", "yes", "on")


def slugify(text):
    import unicodedata

    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "_", t).strip("_")
    return t[:32] or "tv"


def loxberry_mqtt_credentials(config_path=None):
    """Read broker credentials from LoxBerry general.json (if present).

    Location: $LBSCONFIG, $LBHOMEDIR/config/system, or derived from the plugin config path
    (<LBHOMEDIR>/config/plugins/<folder>/config.json -> <LBHOMEDIR>/config/system).
    """
    candidates = []
    if os.environ.get("LBSCONFIG"):
        candidates.append(os.environ["LBSCONFIG"])
    if os.environ.get("LBHOMEDIR"):
        candidates.append(os.path.join(os.environ["LBHOMEDIR"], "config", "system"))
    if config_path:
        cfg_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(config_path))))
        candidates.append(os.path.join(cfg_root, "system"))
    for path in (os.path.join(c, "general.json") for c in candidates):
        try:
            with open(path) as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        m = data.get("Mqtt") or data.get("mqtt") or {}
        if m:
            return {
                "host": m.get("Brokerhost") or "localhost",
                "port": int(m.get("Brokerport") or 1883),
                "user": m.get("Brokeruser") or "",
                "password": m.get("Brokerpass") or "",
            }
    return {}


class Config:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self):
        try:
            with open(self.path) as fh:
                loaded = json.load(fh)
            merged = copy.deepcopy(DEFAULT_CONFIG)
            merged.update({k: v for k, v in loaded.items() if k != "mqtt"})
            merged["mqtt"].update(loaded.get("mqtt", {}))
            self.data = merged
        except FileNotFoundError:
            self.save()
        except ValueError as exc:
            LOG.error("Config %s is not valid JSON (%s) - using defaults", self.path, exc)

    def save(self):
        with self.lock:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(self.data, fh, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    def public(self):
        """Config without secrets (for the web UI)."""
        d = copy.deepcopy(self.data)
        if d["mqtt"].get("password"):
            d["mqtt"]["password"] = "********"
        for tv in d["tvs"]:
            tv["paired_secrets"] = sorted(tv.pop("secrets", {}).keys())
        return d


class TV:
    """Runtime wrapper: driver + state + poll thread."""

    def __init__(self, manager, cfg):
        self.manager = manager
        self.cfg = cfg
        self.id = cfg["id"]
        self.name = cfg.get("name") or self.id
        self.driver = create_driver(cfg, manager.store_tv_cfg)
        self.state = {"online": False, "power": False, "paired": self.driver.is_paired(), "error": ""}
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self.loop, name="poll-" + self.id, daemon=True)
        self.last_poll = 0.0
        self.last_command = ""
        self.last_error = ""
        self.queue = queue.Queue()
        self.worker = None
        self.worker_lock = threading.Lock()

    def start(self):
        self.thread.start()

    def poll_once(self):
        try:
            with self.lock:
                st = self.driver.poll()
        except Exception as exc:  # never let a driver kill the thread
            LOG.exception("[%s] poll crashed: %s", self.id, exc)
            st = {"online": False, "power": False, "paired": self.driver.is_paired(), "error": str(exc)}
        st["error"] = st.get("error") or ""
        changed = {k: v for k, v in st.items() if self.state.get(k) != v}
        self.state = st
        self.driver.state = st
        self.last_poll = time.time()
        if changed:
            LOG.info("[%s] %s", self.id, ", ".join("%s=%s" % kv for kv in sorted(changed.items())))
        self.manager.publish_state(self, changed)

    def loop(self):
        while not self.stop.is_set():
            self.poll_once()
            interval = float(self.manager.config.data.get("poll_interval", 10))
            self.wake.wait(max(2.0, interval))
            self.wake.clear()

    def poll_soon(self, delay=1.5):
        def later():
            time.sleep(delay)
            self.wake.set()

        threading.Thread(target=later, daemon=True).start()

    def submit(self, command, value=None):
        """Queue a command and return at once. One worker per TV runs the queue in order.

        Loxone gives a Virtual Output only a few seconds for the HTTP answer, while waking a TV
        can take half a minute - so the caller must not wait for the TV.
        """
        command = (command or "").strip().lower().replace("-", "_")
        if not hasattr(self.driver, "cmd_" + command):
            raise DriverError("Unknown command '%s' for %s" % (command, self.cfg.get("brand")))
        self.queue.put((command, value))
        with self.worker_lock:
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._work, name="cmd-" + self.id, daemon=True)
                self.worker.start()
        return {"queued": True}

    def _work(self):
        while not self.stop.is_set():
            try:
                command, value = self.queue.get(timeout=2)
            except queue.Empty:
                continue
            try:
                self.execute(command, value)
            except Exception:
                pass  # execute() has logged it and published the error value

    def execute(self, command, value=None):
        command = (command or "").strip().lower()
        shown = "****" if command in ("pair_finish", "pin") else ("" if value is None else value)
        LOG.info("[%s] command %s %s", self.id, command, shown)
        if command == "pair_start" or command == "pair":
            with self.lock:
                return self.driver.pair_start()
        if command in ("pair_finish", "pin"):
            with self.lock:
                res = self.driver.pair_finish(value)
            self.poll_soon(0.5)
            return res
        if command == "apps":
            with self.lock:
                return {"apps": self.driver.list_apps()} if hasattr(self.driver, "list_apps") else {"apps": []}
        try:
            with self.lock:
                result = self.driver.execute(command, value)
            self.last_command = "%s %s" % (command, value if value is not None else "")
            self.last_error = ""
        except Exception as exc:
            self.last_error = str(exc)
            LOG.warning("[%s] %s failed: %s", self.id, command, exc)
            self.manager.publish_value(self, "error", str(exc))
            raise
        self.poll_soon()
        return result

    def snapshot(self):
        s = dict(self.state)
        s.update(
            id=self.id,
            name=self.name,
            brand=self.cfg.get("brand"),
            host=self.cfg.get("host"),
            last_poll=int(self.last_poll),
            last_command=self.last_command,
            last_error=self.last_error,
            commands=self.driver.available_commands(),
        )
        return s


class MqttBridge:
    def __init__(self, manager):
        self.manager = manager
        self.client = None
        self.connected = False
        self.base = "tv2lox"

    def start(self):
        cfg = self.manager.config.data["mqtt"]
        if not cfg.get("enabled"):
            LOG.info("MQTT disabled")
            return
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            LOG.error("paho-mqtt not installed - MQTT disabled")
            return
        creds = {"host": cfg.get("host"), "port": cfg.get("port"), "user": cfg.get("user"), "password": cfg.get("password")}
        if not creds["host"]:
            creds = loxberry_mqtt_credentials(self.manager.config.path) or {"host": "localhost", "port": 1883, "user": "", "password": ""}
        self.base = (cfg.get("topic") or "tv2lox").strip("/")
        self._write_gateway_subscriptions()
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tv2lox-%d" % os.getpid())
        except AttributeError:  # paho-mqtt < 2.0
            client = mqtt.Client(client_id="tv2lox-%d" % os.getpid())
        if creds.get("user"):
            client.username_pw_set(creds["user"], creds.get("password") or None)
        client.will_set(self.base + "/daemon", "offline", retain=True)
        client.on_connect = self.on_connect
        client.on_disconnect = self.on_disconnect
        client.on_message = self.on_message
        client.reconnect_delay_set(2, 60)
        self.client = client
        LOG.info("MQTT connecting to %s:%s as '%s'", creds["host"], creds["port"], creds.get("user", ""))
        client.connect_async(creds["host"], int(creds["port"]), keepalive=60)
        client.loop_start()

    def _write_gateway_subscriptions(self):
        """mqtt_subscriptions.cfg for the LoxBerry MQTT Gateway, following the configured topic."""
        path = os.path.join(os.path.dirname(os.path.abspath(self.manager.config.path)), "mqtt_subscriptions.cfg")
        content = "%s/+/+\n%s/daemon\n" % (self.base, self.base)
        try:
            with open(path) as fh:
                if fh.read() == content:
                    return
        except OSError:
            pass
        try:
            with open(path, "w") as fh:
                fh.write(content)
        except OSError as exc:
            LOG.debug("Cannot write %s: %s", path, exc)

    def on_connect(self, client, userdata, flags, rc, properties=None):
        code = getattr(rc, "value", rc)
        if code != 0:
            LOG.error("MQTT connect refused: %s", rc)
            return
        self.connected = True
        LOG.info("MQTT connected")
        client.publish(self.base + "/daemon", "online", retain=True)
        client.subscribe(self.base + "/+/cmd")
        client.subscribe(self.base + "/+/cmd/+")
        for tv in list(self.manager.tvs.values()):
            self.manager.publish_state(tv, tv.state, force=True)

    def on_disconnect(self, client, userdata, *args):
        self.connected = False
        LOG.warning("MQTT disconnected")

    def on_message(self, client, userdata, msg):
        parts = msg.topic.split("/")
        payload = msg.payload.decode("utf-8", "replace").strip()
        try:
            tv_id = parts[-3] if parts[-2] == "cmd" else parts[-2]
            if parts[-2] == "cmd":
                command, value = parts[-1], payload
            else:  # .../<id>/cmd with JSON {"command":..,"value":..} or "command value"
                if payload.startswith("{"):
                    data = json.loads(payload)
                    command, value = data.get("command"), data.get("value")
                else:
                    command, _, value = payload.partition(" ")
            tv = self.manager.tvs.get(tv_id)
            if tv is None:
                LOG.warning("MQTT command for unknown TV '%s'", tv_id)
                return
            value = None if value in ("", None) else value
            tv.submit(command, value)
        except Exception as exc:
            LOG.warning("Bad MQTT command %s=%s: %s", msg.topic, payload, exc)

    def publish(self, topic, value, retain=True):
        if self.client and self.connected:
            self.client.publish("%s/%s" % (self.base, topic), value, retain=retain)

    def stop(self):
        if self.client:
            self.publish("daemon", "offline")
            self.client.loop_stop()
            self.client.disconnect()


def mqtt_value(v):
    if isinstance(v, bool):
        return "1" if v else "0"
    if v is None:
        return ""
    return str(v)


class Manager:
    def __init__(self, config_path):
        self.config = Config(config_path)
        self.tvs = {}
        self.mqtt = MqttBridge(self)
        self.lock = threading.RLock()

    # -------------------------------------------------------------- config
    def store_tv_cfg(self, tv_cfg):
        with self.config.lock:
            for i, t in enumerate(self.config.data["tvs"]):
                if t["id"] == tv_cfg["id"]:
                    self.config.data["tvs"][i] = tv_cfg
            self.config.save()

    def build_tvs(self):
        with self.lock:
            for tv in self.tvs.values():
                tv.stop.set()
                tv.wake.set()
                try:
                    tv.driver.close()
                except Exception:
                    pass
            self.tvs = {}
            for cfg in self.config.data["tvs"]:
                if cfg.get("enabled", True) is False:
                    continue
                try:
                    tv = TV(self, cfg)
                except Exception as exc:
                    LOG.error("TV %s not started: %s", cfg.get("id"), exc)
                    continue
                self.tvs[tv.id] = tv
                tv.start()
            LOG.info("Running %d TV(s): %s", len(self.tvs), ", ".join(self.tvs) or "-")

    def update_config(self, new):
        """Apply config posted by the web UI. Secrets of existing TVs are kept."""
        with self.config.lock:
            old_tvs = {t["id"]: t for t in self.config.data["tvs"]}
            data = self.config.data
            for key in ("http_port", "http_bind", "api_key", "poll_interval", "loglevel"):
                if key in new:
                    data[key] = new[key]
            if "mqtt" in new:
                m = dict(new["mqtt"])
                if m.get("password") == "********":
                    m["password"] = data["mqtt"].get("password", "")
                data["mqtt"].update(m)
            if "tvs" in new:
                tvs, seen = [], set()
                for t in new["tvs"]:
                    t = dict(t)
                    t.pop("paired_secrets", None)
                    t["id"] = slugify(t.get("id") or t.get("name") or t.get("host"))
                    if t["id"] in seen:
                        raise ValueError("Duplicate TV id %s" % t["id"])
                    seen.add(t["id"])
                    if t.get("brand") not in BRANDS:
                        raise ValueError("Unsupported brand for %s" % t["id"])
                    if not t.get("host"):
                        raise ValueError("Missing IP address for %s" % t["id"])
                    old = old_tvs.get(t["id"], {})
                    if old.get("host") == t["host"] and old.get("brand") == t["brand"]:
                        t["secrets"] = old.get("secrets", {})
                        for k in ("encrypted",):
                            if k in old and k not in t:
                                t[k] = old[k]
                    else:
                        t["secrets"] = {}
                    tvs.append(t)
                data["tvs"] = tvs
            self.config.save()
        logging.getLogger("tv2lox").setLevel(self.config.data.get("loglevel", "INFO"))
        self.build_tvs()

    # -------------------------------------------------------------- publish
    def publish_state(self, tv, changed, force=False):
        if not self.mqtt.connected:
            return
        values = tv.state if force else changed
        for key, val in values.items():
            if isinstance(val, (dict, list)):
                continue
            self.mqtt.publish("%s/%s" % (tv.id, key), mqtt_value(val))
        self.mqtt.publish("json/%s" % tv.id, json.dumps(tv.snapshot(), ensure_ascii=False))

    def publish_value(self, tv, key, value):
        self.mqtt.publish("%s/%s" % (tv.id, key), mqtt_value(value))

    def start(self):
        self.build_tvs()
        self.mqtt.start()

    def shutdown(self):
        for tv in self.tvs.values():
            tv.stop.set()
            tv.wake.set()
        self.mqtt.stop()


# ---------------------------------------------------------------------------- HTTP API
def make_handler(manager, log_path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "TV2Lox/" + VERSION

        def log_message(self, fmt, *args):
            LOG.debug("HTTP %s - %s", self.address_string(), fmt % args)

        # -- helpers
        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self, query):
            key = manager.config.data.get("api_key") or ""
            if not key:
                return True
            supplied = query.get("key", [""])[0] or self.headers.get("X-Api-Key", "")
            return supplied == key or self.client_address[0] in ("127.0.0.1", "::1")

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            if not raw:
                return {}
            try:
                return json.loads(raw.decode("utf-8"))
            except ValueError:
                return {k: v[0] for k, v in parse_qs(raw.decode("utf-8")).items()}

        def do_POST(self):
            self.do_GET(body=self._body())

        def do_GET(self, body=None):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            parts = [unquote(p) for p in url.path.strip("/").split("/") if p]
            try:
                self.route(parts, query, body or {})
            except PairingRequired as exc:
                self._send(409, {"ok": False, "error": str(exc), "pairing_required": True})
            except (DriverError, ValueError, KeyError) as exc:
                self._send(400, {"ok": False, "error": str(exc)})
            except Exception as exc:  # pragma: no cover
                LOG.exception("HTTP error")
                self._send(500, {"ok": False, "error": str(exc)})

        def route(self, parts, query, body):
            if not parts:
                return self._send(200, {"service": "tv2lox", "version": VERSION, "tvs": list(manager.tvs)})
            if parts[0] != "api":
                return self._send(404, {"ok": False, "error": "not found"})
            p = parts[1:]
            if not p or p[0] == "status":
                return self._send(200, {"version": VERSION, "mqtt": manager.mqtt.connected,
                                        "tvs": [t.snapshot() for t in manager.tvs.values()]})
            if p[0] == "tv" and len(p) >= 2:
                tv = self._tv(p[1])
                snap = tv.snapshot()
                if len(p) == 3:  # plain value for simple Loxone virtual inputs
                    return self._send(200, mqtt_value(snap.get(p[2])), "text/plain; charset=utf-8")
                flat = {k: (int(v) if isinstance(v, bool) else v) for k, v in snap.items()}
                return self._send(200, flat)
            if p[0] in ("cmd", "pair", "config", "discover") and not self._authorized(query):
                return self._send(403, {"ok": False, "error": "invalid api key"})
            if p[0] == "cmd" and len(p) >= 3:
                tv = self._tv(p[1])
                value = "/".join(p[3:]) if len(p) > 3 else (query.get("value", [None])[0] or body.get("value"))
                wait = str(query.get("wait", [None])[0] or body.get("wait") or "").lower() in TRUE_WORDS
                if wait or p[2].strip().lower() in SYNC_COMMANDS:
                    return self._send(200, {"ok": True, "result": tv.execute(p[2], value)})
                # default: answer at once, the TV is handled in the background (see TV.submit)
                tv.submit(p[2], value)
                return self._send(200, {"ok": True, "queued": True})
            if p[0] == "pair" and len(p) >= 3:
                tv = self._tv(p[1])
                if p[2] == "start":
                    return self._send(200, {"ok": True, "result": tv.execute("pair_start")})
                if p[2] == "finish":
                    pin = body.get("pin") or query.get("pin", [""])[0]
                    return self._send(200, {"ok": True, "result": tv.execute("pair_finish", pin)})
            if p[0] == "apps" and len(p) == 2:
                return self._send(200, {"ok": True, "result": self._tv(p[1]).execute("apps")})
            if p[0] == "config":
                if self.command == "POST":
                    manager.update_config(body)
                return self._send(200, manager.config.public())
            if p[0] == "discover":
                return self._send(200, {"ok": True, "result": discovery.discover(query.get("subnet", [None])[0])})
            if p[0] == "commands":
                key = manager.config.data.get("api_key", "")
                topic = (manager.config.data["mqtt"].get("topic") or "tv2lox").strip("/")
                tvs = [self._tv(p[1])] if len(p) == 2 else list(manager.tvs.values())
                return self._send(200, {"ok": True, "result": [cmdref.describe(t, self._base(), topic, key) for t in tvs]})
            if p[0] == "loxone" and len(p) == 3:
                tv = self._tv(p[1])
                base = self._base()
                if p[2] == "vo.xml":
                    xml = loxone.virtual_output(dict(tv.cfg, name=tv.name), base,
                                                manager.config.data.get("api_key", ""))
                else:
                    xml = loxone.virtual_http_input({"id": tv.id, "name": tv.name}, base,
                                                    manager.config.data.get("poll_interval", 10))
                return self._send(200, xml, "application/xml; charset=utf-8")
            if p[0] == "log":
                lines = int(query.get("lines", ["200"])[0])
                try:
                    with open(log_path, encoding="utf-8", errors="replace") as fh:
                        text = "".join(fh.readlines()[-lines:])
                except OSError:
                    text = ""
                return self._send(200, text, "text/plain; charset=utf-8")
            return self._send(404, {"ok": False, "error": "unknown endpoint"})

        def _base(self):
            host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "loxberry"
            return "http://%s:%s" % (host.split(":")[0], manager.config.data.get("http_port", 8077))

        def _tv(self, tv_id):
            tv = manager.tvs.get(tv_id)
            if tv is None:
                raise KeyError("Unknown TV '%s'" % tv_id)
            return tv

    return Handler


def setup_logging(log_path, level):
    logger = logging.getLogger("tv2lox")
    logger.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s")
    if log_path:
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        fh = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)


def run(config_path, log_path=None, port=None):
    manager = Manager(config_path)
    setup_logging(log_path, manager.config.data.get("loglevel", "INFO"))
    LOG.info("TV2Lox %s starting (config %s)", VERSION, config_path)
    manager.start()
    http_port = int(port or manager.config.data.get("http_port", 8077))
    server = ThreadingHTTPServer((manager.config.data.get("http_bind", "0.0.0.0"), http_port),
                                 make_handler(manager, log_path))
    server.daemon_threads = True

    import signal

    def _term(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    try:
        signal.signal(signal.SIGTERM, _term)
    except ValueError:  # not in main thread (tests)
        pass
    LOG.info("HTTP API listening on port %s", http_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        manager.shutdown()
        server.server_close()
