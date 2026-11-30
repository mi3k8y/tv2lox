"""Human readable command reference per TV (used by /api/commands/<id> and the web UI)."""

ONOFF = "on | off | toggle"

# command -> (description, values, example value or None)
COMMON = {
    "power": ("Zapnout / vypnout / přepnout", ONOFF, "on"),
    "on": ("Zapnout (zkratka pro power/on)", "", None),
    "off": ("Vypnout (zkratka pro power/off)", "", None),
    "wol": ("Poslat Wake-on-LAN paket (vyžaduje MAC)", "", None),
    "volume": ("Nastavit hlasitost v % (analogový výstup Loxone)", "0–100", "25"),
    "volume_up": ("Hlasitost +1", "", None),
    "volume_down": ("Hlasitost −1", "", None),
    "mute": ("Ztlumit", ONOFF, "toggle"),
    "channel_up": ("Další kanál", "", None),
    "channel_down": ("Předchozí kanál", "", None),
    "key": ("Libovolná klávesa dálkového ovladače", "viz seznam kláves", None),
    "app": ("Spustit aplikaci podle názvu (stačí část názvu)", "název aplikace", "Netflix"),
    "input": ("Přepnout vstup", "hdmi1 | hdmi2 | hdmi3 | hdmi4 | tv", "hdmi1"),
}

BRAND = {
    "panasonic": {
        "power": ("Zapnout / vypnout (ze sítě vypnuté TV nejdřív Wake-on-LAN)", ONOFF, "on"),
        "key": ("Klávesa: zkratka (níže) nebo kód NRC_…-ONOFF", "zkratka | NRC_…", "home"),
    },
    "philips": {
        "power": ("Zapnout / do pohotovosti (z hlubokého spánku přes Wake-on-LAN)", ONOFF, "on"),
        "key": ("Klávesa JointSpace (bez ohledu na velikost písmen)", "název klávesy", "Home"),
        "ambilight": ("Ambilight zapnout / vypnout", ONOFF, "on"),
        "ambilight_style": ("Styl Ambilightu STYL:NASTAVENÍ", "viz seznam stylů", "FOLLOW_VIDEO:STANDARD"),
        "ambilight_color": ("Pevná barva Ambilightu (experimentální)",
                            "RGB z barevného bloku Loxone | #rrggbb | r,g,b", "#ff8800"),
    },
    "samsung": {
        "power": ("Zapnout / vypnout", ONOFF, "on"),
        "key": ("Klávesa KEY_… (prefix KEY_ lze vynechat)", "KEY_…", "KEY_HOME"),
        "input": ("Přepnout vstup", "hdmi1 | hdmi2 | hdmi3 | hdmi4 | tv | source", "hdmi1"),
        "mute": ("Ztlumit (on/off přes UPnP, toggle klávesou)", ONOFF, "toggle"),
        "volume": ("Hlasitost v % přes UPnP (nemusí umět každý model)", "0–100", "15"),
    },
}

FRAME = {
    "power": ("Zap = TV obraz (z Art Mode, pohotovosti i hlubokého spánku přes WoL); Vyp = vždy úplné "
              "vypnutí (dlouhý stisk Power, bez Art API)", ONOFF, "on"),
    "art": ("Art Mode: on = probudit (WoL, čeká na port 8002) a zobrazit art, 1× opakuje; off = dle "
            "nastavení TV: zhasnout (dlouhý stisk) nebo přepnout na TV obraz", ONOFF, "on"),
    "power_hold": ("Dlouhý stisk Power = úplné vypnutí", "", None),
}

KEYS = {
    "panasonic": [
        "power", "volup", "voldown", "mute", "chup", "chdown", "up", "down", "left", "right", "ok",
        "back", "exit", "home", "menu", "apps", "netflix", "info", "guide", "play", "pause", "stop",
        "red", "green", "yellow", "blue", "tv", "input", "hdmi1", "hdmi2", "hdmi3", "hdmi4",
        "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    ],
    "samsung": [
        "KEY_POWER", "KEY_HOME", "KEY_MENU", "KEY_SOURCE", "KEY_HDMI1", "KEY_HDMI2", "KEY_HDMI3",
        "KEY_HDMI4", "KEY_TV", "KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT", "KEY_ENTER",
        "KEY_RETURN", "KEY_EXIT", "KEY_VOLUP", "KEY_VOLDOWN", "KEY_MUTE", "KEY_CHUP", "KEY_CHDOWN",
        "KEY_PLAY", "KEY_PAUSE", "KEY_STOP", "KEY_FF", "KEY_REWIND", "KEY_INFO", "KEY_GUIDE",
        "KEY_TOOLS", "KEY_RED", "KEY_GREEN", "KEY_YELLOW", "KEY_BLUE", "KEY_0", "KEY_1", "KEY_2",
        "KEY_3", "KEY_4", "KEY_5", "KEY_6", "KEY_7", "KEY_8", "KEY_9", "KEY_AMBIENT",
    ],
}

PHILIPS_STYLES = {
    "FOLLOW_VIDEO": ["STANDARD", "VIVID", "IMMERSIVE", "NATURAL", "GAME"],
    "FOLLOW_AUDIO": ["ENERGY_ADAPTIVE_BRIGHTNESS", "VU_METER", "RANDOM_PIXEL_FLASH"],
    "FOLLOW_COLOR": ["HOT_LAVA", "DEEP_WATER", "FRESH_NATURE", "ISF"],
}


def describe(tv, base_url, topic, api_key=""):
    """Return the command reference for one runtime TV object."""
    driver = tv.driver
    brand = driver.brand
    frame = bool(getattr(driver, "is_frame", lambda: False)())
    docs = dict(COMMON)
    docs.update(BRAND.get(brand, {}))
    if frame:
        docs.update(FRAME)
    key_q = ("?key=%s" % api_key) if api_key else ""
    rows = []
    for cmd in driver.available_commands():
        desc, values, example = docs.get(cmd, (cmd, "", None))
        path = "/api/cmd/%s/%s" % (tv.id, cmd) + ("/%s" % example if example else "")
        rows.append({
            "command": cmd,
            "description": desc,
            "values": values,
            "example": example,
            "url": base_url + path + key_q,
            "loxone": path + key_q,
            "mqtt_topic": "%s/%s/cmd/%s" % (topic, tv.id, cmd),
            "mqtt_payload": example or "",
        })
    keys = list(KEYS.get(brand, []))
    if brand == "philips":
        from .drivers.philips import KEYS as PKEYS

        keys = list(PKEYS)
    extra = {}
    if brand == "philips":
        extra["ambilight_styles"] = ["%s:%s" % (s, m) for s, ms in PHILIPS_STYLES.items() for m in ms]
    status = ["online", "power", "volume", "mute", "paired", "error"]
    if brand == "philips":
        status += ["ambilight", "app"]
    if frame:
        status += ["artmode", "mode_num (0 vyp / 1 art / 2 TV)"]
    return {
        "id": tv.id,
        "name": tv.name,
        "brand": brand,
        "frame": frame,
        "commands": rows,
        "keys": keys,
        "status_topics": ["%s/%s/%s" % (topic, tv.id, s) for s in status],
        "status_url": "%s/api/tv/%s" % (base_url, tv.id),
        **extra,
    }
