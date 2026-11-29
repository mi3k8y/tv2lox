"""Minimal UPnP RenderingControl client (absolute volume / mute)."""
import re

from .base import http_session

_SESSION = http_session()

URN = "urn:schemas-upnp-org:service:RenderingControl:1"


def _soap(url, action, args, timeout=4):
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
        '<u:%s xmlns:u="%s">%s</u:%s></s:Body></s:Envelope>' % (action, URN, args, action)
    )
    resp = _SESSION.post(
        url,
        data=body.encode("utf-8"),
        headers={
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": '"%s#%s"' % (URN, action),
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.text


BASE = "<InstanceID>0</InstanceID><Channel>Master</Channel>"


def get_volume(url):
    text = _soap(url, "GetVolume", BASE)
    return int(re.search(r"<CurrentVolume>(\d+)</CurrentVolume>", text).group(1))


def set_volume(url, value):
    _soap(url, "SetVolume", BASE + "<DesiredVolume>%d</DesiredVolume>" % int(value))


def get_mute(url):
    text = _soap(url, "GetMute", BASE)
    return re.search(r"<CurrentMute>(\d)</CurrentMute>", text).group(1) == "1"


def set_mute(url, mute):
    _soap(url, "SetMute", BASE + "<DesiredMute>%d</DesiredMute>" % (1 if mute else 0))
