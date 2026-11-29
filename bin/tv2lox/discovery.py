"""Find Panasonic / Philips / Samsung TVs in the local /24 network."""
import ipaddress
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor

from .drivers.base import http_session, port_open

requests = http_session()

PROBES = (("panasonic", 55000), ("philips", 1926), ("philips", 1925), ("samsung", 8001))


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def arp_table():
    table = {}
    try:
        with open("/proc/net/arp") as fh:
            for line in fh.readlines()[1:]:
                parts = line.split()
                if len(parts) >= 4 and parts[3] != "00:00:00:00:00:00":
                    table[parts[0]] = parts[3]
    except OSError:
        try:
            out = subprocess.run(["arp", "-an"], capture_output=True, text=True, timeout=5).stdout
            for ip, mac in re.findall(r"\(([\d.]+)\) at ([0-9a-fA-F:]+)", out):
                table[ip] = ":".join(p.zfill(2) for p in mac.split(":"))
        except Exception:
            pass
    return table


def identify(ip, brand, port):
    info = {"host": ip, "brand": brand, "port": port, "name": "", "model": ""}
    try:
        if brand == "panasonic":
            xml = requests.get("http://%s:55000/nrc/ddd.xml" % ip, timeout=3).text
            m = re.search(r"<modelNumber>(.*?)</modelNumber>", xml)
            n = re.search(r"<friendlyName>(.*?)</friendlyName>", xml)
            info["model"] = m.group(1) if m else ""
            info["name"] = n.group(1) if n else "Panasonic"
        elif brand == "philips":
            proto = "https" if port == 1926 else "http"
            data = requests.get("%s://%s:%s/6/system" % (proto, ip, port), timeout=3).json()
            info["model"] = data.get("name", "")
            info["name"] = data.get("name", "Philips")
            info["api_version"] = data.get("api_version", {}).get("Major", 6)
        elif brand == "samsung":
            data = requests.get("http://%s:8001/api/v2/" % ip, timeout=3).json()
            dev = data.get("device", {})
            info["model"] = dev.get("modelName", "")
            info["name"] = dev.get("name", "Samsung")
            info["mac"] = dev.get("wifiMac", "")
            info["port"] = 8002 if str(dev.get("TokenAuthSupport", "")).lower() == "true" else 8001
    except Exception:
        pass
    return info


def discover(subnet=None):
    if subnet is None:
        subnet = ipaddress.ip_network(local_ip() + "/24", strict=False)
    else:
        subnet = ipaddress.ip_network(subnet, strict=False)
    targets = [(str(ip), b, p) for ip in subnet.hosts() for b, p in PROBES]
    with ThreadPoolExecutor(max_workers=128) as pool:
        hits = [t for t, ok in zip(targets, pool.map(lambda t: port_open(t[0], t[2], 0.8), targets)) if ok]
    found = {}
    for ip, brand, port in hits:
        if ip in found:  # philips 1926 preferred over 1925
            continue
        found[ip] = (brand, port)
    arp = arp_table()
    with ThreadPoolExecutor(max_workers=16) as pool:
        result = list(pool.map(lambda kv: identify(kv[0], kv[1][0], kv[1][1]), found.items()))
    for item in result:
        if not item.get("mac"):
            item["mac"] = arp.get(item["host"], "")
    return sorted(result, key=lambda i: tuple(int(x) for x in i["host"].split(".")))
