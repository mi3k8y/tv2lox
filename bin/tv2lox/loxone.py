"""Generate Loxone Config import templates (Virtual Output / Virtual HTTP Input)."""
from xml.sax.saxutils import quoteattr

FIELDS = (
    ("online", "Online", False),
    ("power", "Power", False),
    ("volume", "Volume", True),
    ("mute", "Mute", False),
    ("paired", "Paired", False),
    ("ambilight", "Ambilight", False),
    ("artmode", "Art Mode", False),
    ("mode_num", "Mode 0off 1art 2on", True),
)


def _cmd(title, path, analog=False):
    return (
        '\t<VirtualOutCmd Title=%s Comment="" CmdOnMethod="GET" CmdOn=%s CmdOnHTTP="" CmdOnPost="" '
        'CmdOffMethod="GET" CmdOff="" CmdOffHTTP="" CmdOffPost="" Analog="%s" Repeat="0" RepeatRate="0"/>\n'
        % (quoteattr(title), quoteattr(path), "true" if analog else "false")
    )


def virtual_output(tv, base_url, api_key=""):
    tv_id = tv["id"]
    key = ("?key=%s" % api_key) if api_key else ""
    p = "/api/cmd/%s/" % tv_id
    rows = [
        ("%s Power ON" % tv["name"], p + "power/on" + key, False),
        ("%s Power OFF" % tv["name"], p + "power/off" + key, False),
        ("%s Volume" % tv["name"], p + "volume/<v>" + key, True),
        ("%s Volume +" % tv["name"], p + "volume_up" + key, False),
        ("%s Volume -" % tv["name"], p + "volume_down" + key, False),
        ("%s Mute ON" % tv["name"], p + "mute/on" + key, False),
        ("%s Mute OFF" % tv["name"], p + "mute/off" + key, False),
        ("%s Channel +" % tv["name"], p + "channel_up" + key, False),
        ("%s Channel -" % tv["name"], p + "channel_down" + key, False),
    ]
    brand = tv.get("brand")
    if brand in ("panasonic", "samsung"):
        for i in range(1, 5):
            rows.append(("%s HDMI %d" % (tv["name"], i), p + "input/hdmi%d" % i + key, False))
        rows.append(("%s TV" % tv["name"], p + "input/tv" + key, False))
    if brand == "samsung" and tv.get("frame", True):
        rows += [
            ("%s Art Mode ON" % tv["name"], p + "art/on" + key, False),
            ("%s Art Mode OFF" % tv["name"], p + "art/off" + key, False),
        ]
    if brand == "philips":
        rows += [
            ("%s Ambilight ON" % tv["name"], p + "ambilight/on" + key, False),
            ("%s Ambilight OFF" % tv["name"], p + "ambilight/off" + key, False),
            ("%s Ambilight Video" % tv["name"], p + "ambilight_style/FOLLOW_VIDEO:STANDARD" + key, False),
            ("%s Ambilight Colour" % tv["name"], p + "ambilight_color/<v>" + key, True),
        ]
    out = '<?xml version="1.0" encoding="utf-8"?>\n'
    out += '<VirtualOut Title=%s Comment="TV2Lox (LoxBerry)" Address=%s CmdInit="" CloseAfterSend="true" CmdSep="">\n' % (
        quoteattr("TV %s" % tv["name"]),
        quoteattr(base_url),
    )
    for title, path, analog in rows:
        out += _cmd(title, path, analog)
    out += "</VirtualOut>\n"
    return out


def virtual_http_input(tv, base_url, poll=10):
    out = '<?xml version="1.0" encoding="utf-8"?>\n'
    out += '<VirtualInHttp Title=%s Comment="TV2Lox (LoxBerry)" Address=%s PollingTime="%d">\n' % (
        quoteattr("TV %s status" % tv["name"]),
        quoteattr("%s/api/tv/%s" % (base_url, tv["id"])),
        int(poll),
    )
    for field, title, _ in FIELDS:
        out += (
            '\t<VirtualInHttpCmd Title=%s Comment="" Check=%s Signed="true" Analog="true" '
            'SourceValLow="0" DestValLow="0" SourceValHigh="100" DestValHigh="100" DefVal="0" '
            'MinVal="-2147483648" MaxVal="2147483647"/>\n'
            % (quoteattr("%s %s" % (tv["name"], title)), quoteattr('"%s":\\v' % field))
        )
    out += "</VirtualInHttp>\n"
    return out
